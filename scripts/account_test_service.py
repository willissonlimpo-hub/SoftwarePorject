"""Real loopback HTTP service with an isolated database for tests only."""

import threading
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from server.api import application
from server.store import Database
from videocaptioner.core.data.client import AccountAPI


class ThreadedServer(ThreadingMixIn, WSGIServer):
    request_queue_size = 32


class SilentHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def start_service(path):
    db = Database(path)
    http = make_server("127.0.0.1", 0, application(db), ThreadedServer, SilentHandler)
    threading.Thread(target=http.serve_forever, args=(0.025,), daemon=True).start()
    return http, db, AccountAPI(f"http://127.0.0.1:{http.server_port}")
