"""Fill missing genre and year from catalogs, and rewrite genre spellings."""
from __future__ import annotations

from .tags import genres, set_tag


def fill_descriptors(media, catalog):
    """Fill missing values on an open MediaFile. Existing values are kept.

    Returns (changes, sources); a change without a source only normalized the
    spelling of an existing genre.
    """
    changes, sources = {}, {}
    raw = [g for g in (media.genres or []) if g]
    current = genres(raw)
    if raw and current != raw:
        # Empty when every value was junk ("Music", "Other"): remove it so a lookup can replace it.
        changes['genre'] = current
    need_genre, need_year = not current, not media.year
    if (need_genre or need_year) and catalog is not None:
        found = catalog.lookup(media.artist, media.title, need_genre, need_year)
        for field in ('genre', 'year'):
            if found.get(field):
                changes[field], sources[field] = found[field], found['sources'][field]
    for field, value in changes.items():
        set_tag(media, field, value)
    return changes, sources
