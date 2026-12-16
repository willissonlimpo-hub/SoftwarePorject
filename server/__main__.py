"""Run separately from the GUI with python -m server."""

import os

from .runtime import create_service


def main():
    host = os.getenv("ZHIMU_HOST", "127.0.0.1")
    port = int(os.getenv("ZHIMU_PORT", "8765"))
    service = create_service(host, port)
    print(f"智幕账户服务已启动 · {host}:{port}", flush=True)
    service.run()


if __name__ == "__main__":
    main()
