"""The models live in a child process that starts on demand and exits when idle, freeing RAM and VRAM."""
from __future__ import annotations

import multiprocessing
import threading
import traceback


class ModelError(RuntimeError):
    pass


def _serve(conn, factory, idle_seconds):
    models = factory()
    while conn.poll(idle_seconds):
        try:
            method, args = conn.recv()
        except EOFError:   # the service went away
            break
        try:
            conn.send(('ok', getattr(models, method)(*args)))
        except Exception as exc:
            conn.send(('error', f'{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}'))
    conn.close()


class ModelProcess:
    """Calls go one at a time to the child; it is started again after it exits."""

    def __init__(self, factory, idle_seconds=300, timeout=600):
        self.factory, self.idle_seconds, self.timeout = factory, idle_seconds, timeout
        self.lock = threading.Lock()
        self.child = self.conn = None

    @property
    def running(self):
        return bool(self.child and self.child.is_alive())

    def call(self, method, *args):
        with self.lock:
            for attempt in (1, 2):
                if not self.running:
                    self._start()
                try:
                    self.conn.send((method, args))
                    if not self.conn.poll(self.timeout):
                        self._stop()
                        raise ModelError(f'{method} took longer than {self.timeout} s')
                    status, value = self.conn.recv()
                except (EOFError, BrokenPipeError, ConnectionResetError, OSError):
                    # It exited while idle between our check and the send, or crashed: start it again once.
                    self._stop()
                    if attempt == 2:
                        raise ModelError('the model process stopped') from None
                    continue
                if status == 'error':
                    raise ModelError(value)
                return value

    def _start(self):
        context = multiprocessing.get_context('spawn')
        parent, child = context.Pipe()
        self.child = context.Process(target=_serve, args=(child, self.factory, self.idle_seconds), daemon=True)
        self.child.start()
        child.close()
        self.conn = parent

    def _stop(self):
        if self.child:
            self.child.kill()
            self.child.join(5)
        self.child = self.conn = None
