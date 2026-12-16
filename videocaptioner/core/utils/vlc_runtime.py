"""Locate an existing VLC runtime and configure python-vlc to use it."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def vlc_library_names() -> tuple[str, ...]:
    if sys.platform == "win32":
        return ("libvlc.dll",)
    if sys.platform == "darwin":
        return ("libvlc.dylib",)
    return ("libvlc.so", "libvlc.so.5")


def _windows_install_candidates(environ) -> list[Path]:
    candidates = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = environ.get(variable)
        if not base:
            continue
        candidates.extend(
            (
                Path(base) / "VideoLAN" / "VLC",
                Path(base) / "Programs" / "VideoLAN" / "VLC",
            )
        )
    if sys.platform != "win32":
        return candidates
    try:
        import winreg
    except ImportError:
        return candidates
    for hive, subkey in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\VideoLAN\VLC"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\VideoLAN\VLC"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\VideoLAN\VLC"),
    ):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                install_dir, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        if install_dir:
            candidates.append(Path(install_dir))
    return candidates


def find_vlc_directory(
    extra_candidates=(),
    environ=None,
    include_system: bool = True,
):
    environment = os.environ if environ is None else environ
    candidates: list[Path] = []
    for variable in ("VLC_HOME", "VLC_DIR", "PYTHON_VLC_MODULE_PATH"):
        value = (environment.get(variable) or "").strip()
        if value:
            candidates.append(Path(value).expanduser())
    candidates.extend(Path(value).expanduser() for value in extra_candidates if value)

    if include_system:
        for executable in ("vlc", "vlc.exe", *vlc_library_names()):
            located = shutil.which(executable, path=environment.get("PATH"))
            if located:
                candidates.append(Path(located).resolve().parent)
        if sys.platform == "win32":
            candidates.extend(_windows_install_candidates(environment))

    names = vlc_library_names()
    seen = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if any((resolved / name).is_file() for name in names):
            return resolved
    return None


def configure_vlc_environment(
    extra_candidates=(),
    environ=None,
    include_system: bool = True,
):
    environment = os.environ if environ is None else environ
    runtime = find_vlc_directory(extra_candidates, environment, include_system)
    if runtime is None:
        return None
    environment["PYTHON_VLC_MODULE_PATH"] = str(runtime)
    plugins = runtime / "plugins"
    if plugins.is_dir():
        environment["VLC_PLUGIN_PATH"] = str(plugins)
    return runtime
