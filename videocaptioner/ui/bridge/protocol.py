import json
import os
import sys
import threading
import traceback

PROTOCOL_VERSION = 1


class BridgeError(Exception):
    def __init__(self, code: str, message: str, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class ProtocolWriter:
    """Owns the only handle allowed to write protocol JSON to stdout."""

    def __init__(self, stream):
        self._stream = stream
        self._lock = threading.Lock()

    @classmethod
    def install(cls) -> "ProtocolWriter":
        protocol_fd = os.dup(1)
        os.dup2(2, 1)
        sys.stdout = sys.stderr
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
        except Exception:
            pass
        stream = os.fdopen(protocol_fd, "wb", buffering=0)
        return cls(stream)

    def send(self, message: dict) -> None:
        try:
            line = json.dumps(
                message, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            )
            data = (line + "\n").encode("utf-8")
        except Exception:
            traceback.print_exc(file=sys.stderr)
            return
        with self._lock:
            try:
                self._stream.write(data)
                self._stream.flush()
            except Exception:
                traceback.print_exc(file=sys.stderr)

    def response(self, req_id, result=None) -> None:
        self.send(
            {
                "v": PROTOCOL_VERSION,
                "type": "res",
                "id": req_id,
                "ok": True,
                "result": result if isinstance(result, dict) else {},
            }
        )

    def error(self, req_id, code: str, message: str, details=None) -> None:
        error = {"code": code, "message": message}
        if details is not None:
            error["details"] = details
        self.send(
            {
                "v": PROTOCOL_VERSION,
                "type": "res",
                "id": req_id,
                "ok": False,
                "error": error,
            }
        )

    def event(self, event: str, data: dict) -> None:
        self.send(
            {
                "v": PROTOCOL_VERSION,
                "type": "evt",
                "event": event,
                "data": data,
            }
        )
