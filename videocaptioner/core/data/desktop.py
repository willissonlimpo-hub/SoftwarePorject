"""Select a configured account service or manage one for this desktop window."""

import multiprocessing
import os
from contextlib import contextmanager
from multiprocessing.connection import Connection

from .client import AccountAPI
from .common import DataError


def _wait_for_service(parent: Connection) -> AccountAPI:
    try:
        if not parent.poll(15):
            raise DataError("本机账户服务启动超时，请重新打开智幕。")
        port, error = parent.recv()
    except (EOFError, OSError) as exc:
        raise DataError("本机账户服务启动失败，请检查安装是否完整。") from exc
    if error:
        raise DataError(error)
    return AccountAPI(f"http://127.0.0.1:{port}")


@contextmanager
def desktop_account_service():
    # An unavailable shared server must never silently switch users to a local database.
    if os.environ.get("ZHIMU_SERVER"):
        yield AccountAPI()
        return

    from server.runtime import serve_desktop

    # Spawn even on Unix: forking a running Qt application is unsafe. Let the OS
    # choose the port so simultaneous windows can close independently of each other.
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=serve_desktop, args=(child,), daemon=True, name="ZhimuAccounts")
    with parent, child:
        try:
            process.start()
        except OSError as error:
            raise DataError(f"无法启动本机账户服务：{error}") from error
        child.close()
        try:
            yield _wait_for_service(parent)
        finally:
            parent.close()
            process.join(timeout=3)
            if process.is_alive():
                process.terminate()
                process.join(timeout=1)
            process.close()
