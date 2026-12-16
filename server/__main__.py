"""Run separately from the GUI with python -m server."""

import os
from pathlib import Path

from waitress import serve

from .api import MAX_BODY, application
from .store import Database


def main():
    path = os.getenv("ZHIMU_DATABASE", str(Path.home() / ".zhimu-server" / "accounts.sqlite3"))
    db = Database(path)
    host = os.getenv("ZHIMU_HOST", "127.0.0.1")
    port = int(os.getenv("ZHIMU_PORT", "8765"))
    print(f"智幕账户服务已启动 · {host}:{port}", flush=True)
    serve(application(db), host=host, port=port, max_request_body_size=MAX_BODY, threads=6)


if __name__ == "__main__":
    main()
