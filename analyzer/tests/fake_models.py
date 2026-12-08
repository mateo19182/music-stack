import os

import numpy as np


class FakeModels:
    def analyze(self, path, duration=None):
        seed = sum(map(ord, os.path.basename(path)))
        vector = np.random.default_rng(seed).normal(size=8).astype(np.float32)
        return {'bpm': 120.0, 'key': '8A', 'genre': ['Techno'], 'mood': []}, vector / np.linalg.norm(vector)

    def text_embedding(self, text):
        return self.analyze(text)[1]

    def pid(self):
        return os.getpid()

    def fail(self):
        raise RuntimeError('broken model')
