"""Windows DPAPI credential serialization, scoped to the OS user and app profile."""

import base64
import ctypes
import os
from ctypes import wintypes

from qfluentwidgets import ConfigSerializer

PREFIX = "dpapi:v1:"


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data):
    buffer = ctypes.create_string_buffer(data)
    blob = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    return blob, buffer


def protect(data, decrypt=False):
    from videocaptioner.config import APPDATA_PATH

    incoming, incoming_buffer = _blob(data)
    entropy, entropy_buffer = _blob(str(APPDATA_PATH.resolve()).encode("utf-8"))
    outgoing = Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    func = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    func.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    func.restype = wintypes.BOOL
    if not func(
        ctypes.byref(incoming), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(outgoing)
    ):
        raise OSError("无法访问本机凭据存储，请重新填写 API 密钥。")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        kernel32.LocalFree(outgoing.data)


class CredentialSerializer(ConfigSerializer):
    def serialize(self, value):
        if not value:
            return ""
        if os.name != "nt":
            # Do not persist unprotected credentials on unsupported platforms.
            return ""
        return PREFIX + base64.b64encode(protect(str(value).encode("utf-8"))).decode("ascii")

    def deserialize(self, value):
        if not isinstance(value, str):
            return ""
        if not value.startswith(PREFIX):
            # Read legacy plaintext once; Config.save immediately migrates it.
            return value
        if os.name != "nt":
            return ""
        try:
            return protect(
                base64.b64decode(value[len(PREFIX) :], validate=True), decrypt=True
            ).decode("utf-8")
        except (ValueError, OSError, UnicodeError):
            return ""
