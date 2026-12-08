import json
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from analyzer.process import ModelError, ModelProcess
from analyzer.service import Service, Store, handler
from fake_models import FakeModels


@pytest.fixture
def api(tmp_path):
    library = tmp_path / 'library'
    library.mkdir()
    for name in ('a.flac', 'b.flac', 'c.flac'):
        (library / name).write_bytes(b'audio')
    calls = []

    class Inline:
        running = False

        def call(self, method, *args):
            calls.append(method)
            return getattr(FakeModels(), method)(*args)

    server = ThreadingHTTPServer(('127.0.0.1', 0), handler(Service(Store(tmp_path / 'analysis.db'), Inline(), library)))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def request(route, body=None):
        data = None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{server.server_address[1]}{route}', data) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    yield request, library, calls
    server.shutdown()


def test_analyze_caches_by_file_and_similar_finds_the_others(api):
    request, library, calls = api
    for name in ('a.flac', 'b.flac', 'c.flac'):
        assert request('/analyze', {'path': str(library / name)}) == (200, {'bpm': 120.0, 'key': '8A', 'genre': ['Techno'], 'mood': [], 'version': 1})
    request('/analyze', {'path': str(library / 'a.flac')})
    assert calls.count('analyze') == 3
    status, data = request('/similar', {'path': str(library / 'a.flac'), 'limit': 5})
    assert status == 200 and sorted(r['path'] for r in data['results']) == [str(library / 'b.flac'), str(library / 'c.flac')]
    status, data = request('/search', {'text': 'b.flac', 'limit': 1})
    assert data['results'][0]['path'] == str(library / 'b.flac')
    assert request('/health')[1]['embeddings'] == 3


def test_changed_file_is_analysed_again_and_paths_outside_the_library_are_refused(api, tmp_path):
    request, library, calls = api
    request('/analyze', {'path': str(library / 'a.flac')})
    time.sleep(0.01)
    (library / 'a.flac').write_bytes(b'new audio')
    request('/analyze', {'path': str(library / 'a.flac')})
    assert calls.count('analyze') == 2
    (tmp_path / 'secret.flac').write_bytes(b'x')
    assert request('/analyze', {'path': str(tmp_path / 'secret.flac')})[0] == 404
    assert request('/analyze', {'path': str(library / '../secret.flac')})[0] == 404
    assert request('/similar', {'path': str(library / 'b.flac')})[0] == 404   # not analysed yet
    assert request('/search', {'text': ' '})[0] == 400


def test_model_process_starts_on_demand_exits_when_idle_and_reports_errors():
    models = ModelProcess(FakeModels, idle_seconds=0.5, timeout=60)
    assert not models.running
    first = models.call('pid')
    assert models.running and models.call('pid') == first
    with pytest.raises(ModelError, match='broken model'):
        models.call('fail')
    time.sleep(1.5)
    assert not models.running
    assert models.call('pid') != first   # started again
