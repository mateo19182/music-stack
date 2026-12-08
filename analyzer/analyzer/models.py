"""The models, loaded once per model process (see process.py). Imports torch, so only the child loads this.

- Genre: MAEST-30s (Discogs 400 styles), ONNX.
- Mood and danceability: Discogs-EffNet embeddings and their heads, ONNX.
- BPM: beat-this on the GPU. Key: Essentia KeyExtractor, EDM profile.
- Similarity and text search: CLAP2 audio and text embeddings.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

SECONDS = 180          # analyse at most the first three minutes
MOODS = {'mood_happy': 'Happy', 'mood_sad': 'Sad', 'mood_aggressive': 'Aggressive',
         'mood_relaxed': 'Relaxed', 'mood_party': 'Party', 'danceability': 'Danceable'}
MOOD_THRESHOLD = 0.65
THRESHOLDS = {'danceability': 0.85}   # most hip hop and funk pass 0.65; tag only the clear cases
MAEST_FRAMES = 1876                   # 30 s of 16 kHz mel frames at a 256-sample hop
MAEST_MEAN, MAEST_STD = 2.06755686098554, 1.268292820667291   # Essentia's TensorflowPredictMAEST normalisation
CLAP = 'hf-hub:laion/clap2-large-audioxl-s1B'
CLAP_SECONDS = 30
KEYS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


def decode(path, rate, start=0.0, seconds=SECONDS):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(start), '-i', str(path), '-t', str(seconds),
                          '-ac', '1', '-ar', str(rate), '-f', 'f32le', '-'],
                         capture_output=True, check=True, timeout=240).stdout
    return np.frombuffer(raw, dtype='<f4').copy()


def camelot(pitch, minor):
    """Camelot from a pitch class: A minor is 8A, C major is 8B."""
    index = KEYS.index(pitch.replace('Db', 'C#').replace('Eb', 'D#').replace('Gb', 'F#').replace('Ab', 'G#').replace('Bb', 'A#'))
    return f'{7 * (index - 8) % 12 + 1}A' if minor else f'{7 * (index - 11) % 12 + 1}B'


class Models:
    def __init__(self, root):
        import essentia
        import essentia.standard as es
        import onnxruntime as ort
        import open_clip
        import torch
        from beat_this.inference import Audio2Beats

        ort.preload_dlls()   # CUDA libraries from the torch wheels
        essentia.log.infoActive = essentia.log.warningActive = False
        root = Path(root)
        providers = ['CUDAExecutionProvider', 'CPUExecutionProvider']
        session = lambda name: ort.InferenceSession(str(root / f'{name}.onnx'), providers=providers)
        self.es, self.torch = es, torch
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        self.effnet = session('discogs-effnet-bsdynamic-1')
        self.maest = session('discogs-maest-30s-pw-2')
        self.styles = json.loads((root / 'discogs-maest-30s-pw-2.json').read_text())['classes']
        self.heads = {}
        for name in MOODS:
            model = f'{name}-discogs-effnet-1'
            classes = json.loads((root / f'{model}.json').read_text())['classes']
            positive = next(i for i, c in enumerate(classes) if not c.startswith(('non_', 'not_')))
            self.heads[name] = (session(model), positive)
        self.mel = es.TensorflowInputMusiCNN()
        self.key = es.KeyExtractor(sampleRate=44100, profileType='edma')
        self.beats = Audio2Beats(checkpoint_path='final0', device=self.device, dbn=False)
        self.clap, preprocess = open_clip.create_model_from_pretrained(CLAP)
        self.clap = self.clap.to(self.device).eval()
        self.clap_input = preprocess()
        self.tokenizer = open_clip.get_tokenizer(CLAP)

    def _frames(self, audio):
        return np.array([self.mel(f) for f in self.es.FrameGenerator(audio, frameSize=512, hopSize=256, startFromZero=True)],
                        dtype=np.float32)

    def _genres(self, frames):
        if len(frames) < MAEST_FRAMES // 4:
            return []
        patches = [frames[i:i + MAEST_FRAMES] for i in range(0, max(1, len(frames) - MAEST_FRAMES + 1), MAEST_FRAMES)]
        scores = []
        for patch in patches[:6]:
            if len(patch) < MAEST_FRAMES:
                patch = np.pad(patch, ((0, MAEST_FRAMES - len(patch)), (0, 0)))
            x = ((patch - MAEST_MEAN) / (MAEST_STD * 2))[None].astype(np.float32)
            scores.append(self.maest.run(['activations'], {'melspectrogram': x})[0][0])
        mean = np.mean(scores, axis=0)
        ranked = np.argsort(mean)[::-1]
        top = float(mean[ranked[0]])
        # Labels read "Electronic---Ambient"; the style after the dashes is the useful part.
        return [self.styles[i].split('---')[-1] for i in ranked[:2] if float(mean[i]) >= 0.1 and float(mean[i]) >= top / 2]

    def _moods(self, frames):
        patches = np.array([frames[i:i + 128] for i in range(0, len(frames) - 127, 62)], dtype=np.float32)
        if not len(patches):
            return []
        embeddings = self.effnet.run(['embeddings'], {'melspectrogram': patches})[0]
        moods = []
        for name, (head, positive) in self.heads.items():
            if float(head.run(None, {'embeddings': embeddings})[0].mean(axis=0)[positive]) >= THRESHOLDS.get(name, MOOD_THRESHOLD):
                moods.append(MOODS[name])
        return moods

    def _bpm_key(self, path):
        audio = decode(path, 44100)
        if len(audio) < 44100 or float(np.max(np.abs(audio))) < 1e-6:
            return None, None
        beats, _ = self.beats(audio, 44100)
        bpm = round(60 / float(np.median(np.diff(beats))), 2) if len(beats) > 8 else None
        pitch, scale, strength = self.key(audio)
        return bpm, camelot(pitch, scale == 'minor') if strength >= 0.4 else None

    def audio_embedding(self, path, duration):
        """Mean CLAP2 embedding of up to three 30 s segments across the first three minutes."""
        span = min(duration or SECONDS, SECONDS)
        starts = [0.0] if span <= CLAP_SECONDS * 1.5 else [span * f - CLAP_SECONDS / 2 for f in (0.2, 0.5, 0.8)]
        vectors = []
        for start in starts:
            audio = decode(path, 32000, max(0.0, start), CLAP_SECONDS)
            if len(audio) < 32000:
                continue
            x = self.clap_input((self.torch.from_numpy(audio)[None], 32000))
            with self.torch.no_grad():
                vectors.append(self.clap.encode_audio({k: v[None].to(self.device) for k, v in x.items()}, normalize=True)[0].cpu().numpy())
        if not vectors:
            return None
        mean = np.mean(vectors, axis=0)
        return (mean / np.linalg.norm(mean)).astype(np.float32)

    def analyze(self, path, duration=None):
        """Descriptors for one file and its CLAP2 embedding."""
        frames = self._frames(decode(path, 16000))
        bpm, key = self._bpm_key(path)
        descriptors = {'bpm': bpm, 'key': key, 'genre': self._genres(frames), 'mood': self._moods(frames)}
        return descriptors, self.audio_embedding(path, duration)

    def text_embedding(self, text):
        with self.torch.no_grad():
            vector = self.clap.encode_text(self.tokenizer([text]).to(self.device), normalize=True)[0].cpu().numpy()
        return vector.astype(np.float32)
