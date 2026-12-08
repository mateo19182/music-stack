"""Client for music-analyze (../analyzer): BPM, key, genre and mood estimates and library embeddings."""
from __future__ import annotations

import httpx


class AnalyzerUnavailable(RuntimeError):
    pass


class Analyzer:
    def __init__(self, config):
        self.url = (config.get('analyzer_url') or 'http://music-analyze:4535').rstrip('/')

    def _post(self, route, body, timeout):
        try:
            response = httpx.post(self.url + route, json=body, timeout=timeout)
        except httpx.HTTPError as exc:
            raise AnalyzerUnavailable(f'music-analyze unreachable: {exc}') from None
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise AnalyzerUnavailable(f'music-analyze {route}: {response.status_code} {response.text[:200]}')
        return response.json()

    def version(self):
        try:
            return httpx.get(self.url + '/health', timeout=10).json()['version']
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise AnalyzerUnavailable(f'music-analyze unreachable: {exc}') from None

    def analyze(self, path, duration=None):
        """{'bpm', 'key', 'genre', 'mood', 'version'}; also stores the file's embedding."""
        found = self._post('/analyze', {'path': str(path), 'duration': duration}, timeout=900)
        if found is None:
            raise AnalyzerUnavailable(f'music-analyze cannot read {path}')
        return found

    def similar(self, path, limit=20):
        """[(path, score)], or None when the file has not been analysed yet."""
        found = self._post('/similar', {'path': str(path), 'limit': limit}, timeout=30)
        return None if found is None else [(r['path'], r['score']) for r in found['results']]

    def search(self, text, limit=50):
        found = self._post('/search', {'text': text, 'limit': limit}, timeout=900)
        return [(r['path'], r['score']) for r in (found or {}).get('results', [])]
