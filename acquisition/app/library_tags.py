"""Tag analysis and provenance for files already in the library."""
from __future__ import annotations

import json
from pathlib import Path

from mediafile import MediaFile

from .descriptors import fill_descriptors
from .ingestion import _hash, _json
from .keys import camelot
from .tags import FIELDS, genres, read_tags, set_tag, split_values, unique, write_tags  # noqa: F401  re-exported for the API


def update_sidecar(path, tags, analysis_source):
    """Keep a published file's provenance in step with its rewritten tags."""
    sidecar = Path(path).with_name(Path(path).name + '.provenance.json')
    if not sidecar.is_file():
        return
    record = json.loads(sidecar.read_text())
    record.update({field: tags.get(field) for field in FIELDS}, sha256=_hash(path),
                  analysis_source=analysis_source)
    _json(sidecar, record)


# DJ mixes and live sets have no single tempo or key worth tagging.
BPM_KEY_MAX_SECONDS = 10 * 60
# A full album, live set or mix in one file has no single genre or mood either.
MAX_ANALYSIS_SECONDS = 20 * 60
SOURCES = {'bpm': 'beat-this-estimate', 'key': 'essentia-edma-key-estimate',
           'genre': 'maest-discogs400-estimate', 'mood': 'discogs-effnet-mood-estimate'}


def needs_analysis(record, version):
    """Not analysed by this analyzer version yet (which also gives it an embedding), or written in a
    form that should be rewritten."""
    return record.get('analysis_version') != version or spelling_outdated(record)


def spelling_outdated(record):
    """Tags indexed under older spelling rules that the current rules would rewrite."""
    raw = record.get('genre_tag') or record.get('genres') or []
    tag = record.get('key_tag')
    return (bool(raw) and genres(raw) != raw) or bool(tag and camelot(tag) and camelot(tag) != tag)


def analyze_file(path, catalog=None, analyzer=None):
    """Fill missing BPM, key, genre, year and mood, and rewrite key and genre spellings.

    Values already present are never replaced; catalogs come before audio estimates for
    genre, and a key tag that is not a key is left alone. Returns (changes, sources, note, version).
    """
    media = MediaFile(str(path))
    raw = (media.initial_key or '').strip()
    changes, sources = {}, {}
    if raw and camelot(raw) and camelot(raw) != raw:
        changes['key'] = media.initial_key = camelot(raw)
    found, found_sources = fill_descriptors(media, catalog)
    changes.update(found)
    sources.update(found_sources)
    note = version = None
    if analyzer is not None:
        estimate = analyzer.analyze(path, media.length)
        version = estimate.get('version')
        length = media.length or 0
        if length > BPM_KEY_MAX_SECONDS and (not media.bpm_precise or not raw):
            note = 'long-recording'
        else:
            if not media.bpm_precise and estimate.get('bpm'):
                changes['bpm'] = media.bpm_precise = estimate['bpm']
                sources['bpm'] = SOURCES['bpm']
            if not raw and estimate.get('key'):
                changes['key'] = media.initial_key = estimate['key']
                sources['key'] = SOURCES['key']
            if (not media.bpm_precise or not media.initial_key) and not ({'bpm', 'key'} & set(sources)):
                note = 'no-confident-estimate'
        if length <= MAX_ANALYSIS_SECONDS:
            if not genres(media.genres or []) and estimate.get('genre'):
                set_tag(media, 'genre', estimate['genre'])
                changes['genre'], sources['genre'] = genres(estimate['genre']), SOURCES['genre']
            if not unique(split_values(media.mood or [])) and estimate.get('mood'):
                set_tag(media, 'mood', estimate['mood'])
                changes['mood'], sources['mood'] = estimate['mood'], SOURCES['mood']
    if changes:
        media.save()
    return changes, sources, note, version
