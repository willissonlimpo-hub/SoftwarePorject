#!/usr/bin/env python3
"""Build and stage the pinned rust-glass renderer (Rust >= 1.90 required)."""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(destination=None):
    cargo = os.environ.get("CARGO") or shutil.which("cargo")
    if not cargo:
        raise RuntimeError("缺少 Rust 工具链。请安装 Rust 1.90 或更新版本，再运行此脚本。")
    manifest = ROOT / "native" / "rust-glass-bridge" / "Cargo.toml"
    subprocess.run([cargo, "build", "--locked", "--release", "--manifest-path", str(manifest)], check=True)
    name = "zhimu-glass.exe" if sys.platform == "win32" else "zhimu-glass"
    target = Path(os.environ.get("CARGO_TARGET_DIR", manifest.parent / "target"))
    source = target / "release" / name
    destination = Path(destination) if destination else ROOT / "resource" / "bin"
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination / name)
    print(f"rust-glass renderer: {destination / name}")
    return destination / name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path)
    args = parser.parse_args()
    build(args.destination)
