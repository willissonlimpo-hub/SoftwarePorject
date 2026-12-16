#!/usr/bin/env python3
"""Build a desktop bundle for the current platform with PyInstaller."""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC_FILE = ROOT / "VideoCaptioner.spec"
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"
ARTIFACT_DIR = ROOT / "artifacts"
RUNTIME_DIR = BUILD_DIR / "desktop-runtime"


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    print("+ " + " ".join(cmd))
    return subprocess.run(cmd, cwd=str(ROOT), check=True, **kwargs)


def _version() -> str:
    try:
        import importlib.metadata

        return importlib.metadata.version("videocaptioner").lstrip("v")
    except Exception:
        pass
    try:
        result = subprocess.run(
            [sys.executable, "-m", "hatchling", "version"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip().lstrip("v")
    except Exception:
        result = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip().lstrip("v")
    return "0.0.0-dev"


def ensure_version_file(version: str) -> None:
    version_file = ROOT / "videocaptioner" / "_version.py"
    if version_file.exists():
        return
    version_file.write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    print(f"Generated {version_file.relative_to(ROOT)} ({version})")


def clean() -> None:
    for path in [BUILD_DIR, DIST_DIR, ARTIFACT_DIR]:
        if path.exists():
            print(f"Removing {path.relative_to(ROOT)}")
            shutil.rmtree(path)


def prepare_ffmpeg() -> None:
    """Resolve ffmpeg/ffprobe into the desktop runtime resource directory."""
    runtime_bin = RUNTIME_DIR / "resource" / "bin"
    runtime_bin.mkdir(parents=True, exist_ok=True)

    sources: dict[str, Path] = {}
    try:
        from static_ffmpeg.run import (
            get_or_fetch_platform_executables_else_raise,
            get_platform_key,
        )
    except ImportError as exc:
        # Release builds normally use static-ffmpeg, while development
        # machines can reuse an already installed FFmpeg without network.
        for name in ("ffmpeg", "ffprobe"):
            location = shutil.which(name)
            if not location:
                raise RuntimeError(
                    f"static-ffmpeg is not installed and {name} was not found on PATH. "
                    "Install static-ffmpeg or FFmpeg before building."
                ) from exc
            sources[name] = Path(location)
    else:
        cache_dir = BUILD_DIR / "static-ffmpeg" / get_platform_key()
        ffmpeg, ffprobe = get_or_fetch_platform_executables_else_raise(
            download_dir=str(cache_dir)
        )
        sources = {"ffmpeg": Path(ffmpeg), "ffprobe": Path(ffprobe)}

    for name, src in sources.items():
        filename = f"{name}.exe" if platform.system() == "Windows" else name
        dst = runtime_bin / filename
        if dst.exists():
            dst.chmod(dst.stat().st_mode | stat.S_IWUSR)
        shutil.copy2(src, dst)
        if platform.system() != "Windows":
            mode = dst.stat().st_mode
            dst.chmod(mode | stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print(f"Bundled {dst.relative_to(ROOT)}")



def prepare_vlc(source: str | None = None) -> None:
    """Ship the native Windows player together with its plugins and licenses."""
    if platform.system() != "Windows":
        return
    configured = source or os.environ.get("VIDEOCAPTIONER_VLC_DIR")
    candidates = [Path(configured)] if configured else []
    candidates.append(ROOT / "resource" / "bin" / "vlc")
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(variable):
            candidates.append(Path(os.environ[variable]) / "VideoLAN" / "VLC")
    for candidate in candidates:
        if all((candidate / name).exists() for name in ("libvlc.dll", "libvlccore.dll", "plugins")):
            target = RUNTIME_DIR / "resource" / "bin" / "vlc"
            shutil.copytree(candidate, target, dirs_exist_ok=True)
            print(f"Bundled VLC runtime from {candidate}")
            return
    raise RuntimeError(
        "A 64-bit VLC runtime is required for Windows video preview. "
        "Install VLC or pass --vlc-dir PATH (libvlc.dll, libvlccore.dll and plugins)."
    )


def prepare_application_icon() -> None:
    """Use the current vector app mark for the Windows executable icon."""
    if platform.system() != "Windows":
        return
    from PIL import Image
    from PyQt5.QtCore import QRectF, Qt
    from PyQt5.QtGui import QImage, QPainter
    from PyQt5.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(ROOT / "resource" / "assets" / "logo.svg"))
    if not renderer.isValid():
        raise RuntimeError("The application SVG icon is invalid")
    image = QImage(256, 256, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, 256, 256))
    painter.end()
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    png = RUNTIME_DIR / "app-icon.png"
    image.save(str(png))
    with Image.open(png) as icon:
        icon.save(RUNTIME_DIR / "app-icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def build_pyinstaller() -> None:
    env = os.environ.copy()
    env["VIDEOCAPTIONER_DESKTOP_RUNTIME_DIR"] = str(RUNTIME_DIR)
    _run([
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC_FILE),
        "--noconfirm",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / "pyinstaller"),
    ], env=env)


def _platform_tag() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower().replace("amd64", "x64").replace("x86_64", "x64")
    if system == "darwin":
        system = "macos"
    return f"{system}-{machine}"


def _archive_dir(source: Path, archive: Path) -> None:
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file in sorted(source.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(source.parent))
    print(f"Created {archive.relative_to(ROOT)}")


def verify_bundle() -> None:
    bundle = DIST_DIR / "VideoCaptioner"
    if platform.system() == "Windows":
        exe = bundle / "VideoCaptioner.exe"
    else:
        exe = bundle / "VideoCaptioner"
    if not exe.exists():
        raise RuntimeError(f"Executable not found: {exe}")

    data_root = bundle / "_internal"
    required = [
        data_root / "resource" / "assets" / "logo.png",
        data_root / "resource" / "assets" / "logo.svg",
        data_root / "resource" / "fonts" / "NotoSansSC-Regular.ttf",
        data_root / "resource" / "gui_fonts" / "HarmonyOS_Sans_SC" / "HarmonyOS_Sans_SC_Regular.ttf",
        data_root / "resource" / "gui_fonts" / "HarmonyOS_Sans_SC" / "HarmonyOS_Sans_SC_Medium.ttf",
        data_root / "resource" / "gui_fonts" / "HarmonyOS_Sans_SC" / "HarmonyOS_Sans_SC_Bold.ttf",
        data_root / "resource" / "gui_fonts" / "HarmonyOS_Sans_SC" / "LICENSE.txt",
        data_root / "resource" / "subtitle_style" / "ass-default.json",
        data_root / "resource" / "bin" / ("ffmpeg.exe" if platform.system() == "Windows" else "ffmpeg"),
        data_root / "resource" / "bin" / ("ffprobe.exe" if platform.system() == "Windows" else "ffprobe"),
    ]
    if platform.system() == "Windows":
        required.extend([
            bundle / "VideoCaptioner-CLI.exe",
            data_root / "resource" / "bin" / "vlc" / "libvlc.dll",
            data_root / "resource" / "bin" / "vlc" / "libvlccore.dll",
            data_root / "resource" / "bin" / "vlc" / "plugins",
        ])
    missing = [str(path.relative_to(ROOT)) for path in required if not path.exists()]
    if missing:
        raise RuntimeError("Missing bundled resources:\n  - " + "\n  - ".join(missing))
    print(f"Verified desktop bundle: {bundle.relative_to(ROOT)}")


def archive(version: str) -> None:
    bundle = DIST_DIR / "VideoCaptioner"
    tag = _platform_tag()
    _archive_dir(bundle, ARTIFACT_DIR / f"VideoCaptioner-{version}-{tag}.zip")
    app = DIST_DIR / "VideoCaptioner.app"
    if app.exists():
        _archive_dir(app, ARTIFACT_DIR / f"VideoCaptioner-{version}-{tag}-app.zip")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vlc-dir", help="Windows VLC runtime directory to bundle")
    parser.add_argument("--clean", action="store_true", help="Remove build/dist/artifacts first")
    parser.add_argument("--no-archive", action="store_true", help="Build and verify without creating zip archives")
    args = parser.parse_args()

    version = _version()
    if args.clean:
        clean()
    ensure_version_file(version)
    prepare_ffmpeg()
    prepare_vlc(args.vlc_dir)
    prepare_application_icon()
    build_pyinstaller()
    verify_bundle()
    if not args.no_archive:
        archive(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
