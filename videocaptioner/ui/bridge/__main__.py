import os
import sys
import traceback

from .protocol import ProtocolWriter


def main() -> None:
    writer = ProtocolWriter.install()
    try:
        from .service import run_service

        code = run_service(writer)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        code = 1
    try:
        sys.stderr.flush()
    except Exception:
        pass
    # The stdin reader thread may still be blocked on the pipe; skip Python
    # finalization so Windows does not abort while tearing down buffered stdin.
    os._exit(code)


if __name__ == "__main__":
    main()
