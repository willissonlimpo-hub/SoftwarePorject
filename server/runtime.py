"""Shared startup for the standalone and desktop-managed account services."""

import os
from multiprocessing.connection import Connection
from pathlib import Path
from threading import Thread


def create_service(host: str, port: int):
    from waitress import create_server

    from .api import MAX_BODY, application
    from .store import Database

    path = os.getenv("ZHIMU_DATABASE", str(Path.home() / ".zhimu-server" / "accounts.sqlite3"))
    db = Database(path)
    return create_server(
        application(db), host=host, port=port, max_request_body_size=MAX_BODY, threads=6
    )


def serve_desktop(control: Connection):
    """Only the child opens SQLite. Never expose a desktop database on the LAN."""
    with control:
        try:
            service = create_service("127.0.0.1", 0)
        except ImportError:
            control.send((None, "账户服务依赖不完整，请在项目目录运行 uv sync。"))
            return
        except Exception as error:
            control.send((None, f"无法启动本机账户服务：{error}"))
            return

        Thread(target=service.run, daemon=True).start()
        try:
            control.send((service.effective_port, None))
            # The pipe also closes if the desktop process crashes.
            control.recv()
        except (EOFError, OSError):
            pass
        finally:
            service.task_dispatcher.shutdown(timeout=2)
