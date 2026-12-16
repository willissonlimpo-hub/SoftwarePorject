"""Bundled loopback account service used when no remote server is configured."""

from __future__ import annotations

import os
import socket
import threading
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


class _QuietRequestHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        return


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        return


class LocalAccountService:
    """Own the in-process HTTP server and its background thread."""

    def __init__(self, httpd):
        self._httpd = httpd
        self._thread = None
        host, port = httpd.server_address[:2]
        self.url = f"http://{host}:{port}"

    def start(self):
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="zhimu-local-account",
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self):
        httpd, thread = self._httpd, self._thread
        self._httpd = None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
            finally:
                httpd.server_close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop()


def configured_server_url():
    """Return an explicitly configured remote URL, or None for local mode."""
    return (os.getenv("ZHIMU_SERVER") or "").strip() or None


def default_database_path():
    override = (os.getenv("ZHIMU_DATABASE") or "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".zhimu-server" / "accounts.sqlite3"


def _port_is_open(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.2)
        return probe.connect_ex((host, port)) == 0


def _make_local_server(host, port, app):
    # Avoid binding a second listener to a port already owned by another app
    # instance or by the standalone account service.
    if port and _port_is_open(host, port):
        port = 0
    try:
        return make_server(
            host,
            port,
            app,
            server_class=_ThreadingWSGIServer,
            handler_class=_QuietRequestHandler,
        )
    except OSError:
        if not port:
            raise
        return make_server(
            host,
            0,
            app,
            server_class=_ThreadingWSGIServer,
            handler_class=_QuietRequestHandler,
        )


def start_local_account_service(
    database_path=None,
    host=DEFAULT_HOST,
    port=DEFAULT_PORT,
):
    """Start the bundled account API unless ZHIMU_SERVER selects a remote one."""
    if configured_server_url():
        return None

    from server.api import application
    from server.store import Database

    path = Path(database_path) if database_path is not None else default_database_path()
    app = application(Database(path))
    return LocalAccountService(_make_local_server(host, port, app)).start()
