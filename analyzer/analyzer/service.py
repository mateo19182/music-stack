"""music-analyze: descriptors and embeddings for library files, over a small JSON HTTP API.

POST /analyze {path, duration?}  -> {bpm, key, genre, mood, version}; stores the file's embedding
POST /similar {path, limit?}     -> {results: [{path, score}]}, nearest stored embeddings
POST /search  {text, limit?}     -> {results: [{path, score}]}, by a text description
GET  /health

This process holds only numpy and SQLite; models run in a child process (process.py).
"""
from __future__ import annotations

import functools
import json
import logging
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from .process import ModelError, ModelProcess

log = logging.getLogger('music-analyze')
VERSION = 1   # bump when the models or their settings change, so the library is analysed again


class Store:
    """Embeddings by path, and an in-memory matrix rebuilt after writes."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self._matrix = None
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS tracks (path TEXT PRIMARY KEY, mtime_ns INTEGER, version INTEGER, '
                       'descriptors TEXT, embedding BLOB, analyzed_at REAL)')

    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.execute('PRAGMA journal_mode=WAL')
        return db

    def get(self, path, mtime_ns):
        with self._db() as db:
            row = db.execute('SELECT descriptors FROM tracks WHERE path=? AND mtime_ns=? AND version=?',
                             (path, mtime_ns, VERSION)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, path, mtime_ns, descriptors, embedding):
        blob = None if embedding is None else np.asarray(embedding, dtype=np.float16).tobytes()
        with self.lock, self._db() as db:
            db.execute('INSERT OR REPLACE INTO tracks VALUES (?,?,?,?,?,?)',
                       (path, mtime_ns, VERSION, json.dumps(descriptors), blob, time.time()))
            self._matrix = None

    def matrix(self):
        with self.lock:
            if self._matrix is None:
                with self._db() as db:
                    rows = db.execute('SELECT path, embedding FROM tracks WHERE embedding IS NOT NULL').fetchall()
                paths = [r[0] for r in rows]
                vectors = np.array([np.frombuffer(r[1], dtype=np.float16) for r in rows], dtype=np.float32)
                self._matrix = (paths, vectors)
            return self._matrix

    def nearest(self, vector, limit, exclude=None):
        paths, vectors = self.matrix()
        if not paths:
            return []
        scores = vectors @ np.asarray(vector, dtype=np.float32)
        results = []
        for i in np.argsort(scores)[::-1]:
            if paths[i] == exclude or not os.path.isfile(paths[i]):
                continue
            results.append({'path': paths[i], 'score': round(float(scores[i]), 4)})
            if len(results) >= limit:
                break
        return results

    def vector(self, path):
        paths, vectors = self.matrix()
        try:
            return vectors[paths.index(path)]
        except ValueError:
            return None


class Service:
    def __init__(self, store, models, library):
        self.store, self.models, self.library = store, models, Path(library).resolve()

    def _file(self, path):
        resolved = Path(str(path or '')).resolve()
        if not resolved.is_relative_to(self.library) or not resolved.is_file():
            raise LookupError('not a library file')
        return resolved

    def analyze(self, body):
        path = self._file(body.get('path'))
        mtime = path.stat().st_mtime_ns
        descriptors = self.store.get(str(path), mtime)
        if descriptors is None:
            descriptors, embedding = self.models.call('analyze', str(path), body.get('duration'))
            self.store.put(str(path), mtime, descriptors, embedding)
        return {**descriptors, 'version': VERSION}

    def similar(self, body):
        path = str(self._file(body.get('path')))
        vector = self.store.vector(path)
        if vector is None:
            raise LookupError('not analysed yet')
        return {'results': self.store.nearest(vector, _limit(body), exclude=path)}

    def search(self, body):
        text = str(body.get('text') or '').strip()[:300]
        if not text:
            raise ValueError('text is required')
        return {'results': self.store.nearest(self.models.call('text_embedding', text), _limit(body))}

    def health(self, _=None):
        paths, _vectors = self.store.matrix()
        return {'ok': True, 'embeddings': len(paths), 'models_loaded': self.models.running, 'version': VERSION}


def _limit(body):
    return max(1, min(int(body.get('limit') or 20), 200))


def handler(service):
    routes = {('GET', '/health'): service.health, ('POST', '/analyze'): service.analyze,
              ('POST', '/similar'): service.similar, ('POST', '/search'): service.search}

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _route(self, method):
            route = routes.get((method, self.path))
            if not route:
                return self._answer(404, {'error': 'not found'})
            try:
                length = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(length) or b'{}') if method == 'POST' else {}
                self._answer(200, route(body))
            except LookupError as exc:
                self._answer(404, {'error': str(exc)})
            except (ValueError, TypeError) as exc:
                self._answer(400, {'error': str(exc)})
            except ModelError as exc:
                log.error('Model failure: %s', exc)
                self._answer(502, {'error': str(exc).splitlines()[0]})

        def do_GET(self):
            self._route('GET')

        def do_POST(self):
            self._route('POST')

        def log_message(self, *args):
            pass

    return Handler


def main():
    from .models import Models
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    state = Path(os.environ.get('ANALYZER_STATE', '/state'))
    models = ModelProcess(functools.partial(Models, state / 'models'),
                          idle_seconds=int(os.environ.get('ANALYZER_IDLE_SECONDS', '300')))
    service = Service(Store(state / 'analysis.db'), models, os.environ.get('LIBRARY_ROOT', '/library'))
    server = ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '4535'))), handler(service))
    log.info('Listening on %s', server.server_address)
    server.serve_forever()


if __name__ == '__main__':
    main()
