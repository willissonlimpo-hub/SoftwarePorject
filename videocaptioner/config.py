import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

try:
    from videocaptioner._version import __version__ as _raw_version
    # Strip dev suffix (e.g. "1.5.0.dev103+g38544177c" → "1.5.0")
    VERSION = _raw_version.split(".dev")[0]
except Exception:
    VERSION = "0.0.0-dev"
APP_NAME = "VideoCaptioner"
APP_DISPLAY_NAME = "智幕"

# Detect whether running from source tree or pip-installed
_PACKAGE_DIR = Path(__file__).parent
_PROJECT_ROOT = _PACKAGE_DIR.parent
_IS_FROZEN = getattr(sys, "frozen", False)
_PACKAGE_RESOURCE_PATH = _PACKAGE_DIR / "resources"

# Development mode: resource/ exists next to the package
_IS_DEV = (_PROJECT_ROOT / "resource").is_dir() and not _IS_FROZEN


def _first_writable_directory(candidates):
    """Return the first directory that can actually be created and written."""
    for candidate in candidates:
        path = Path(candidate)
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".write-test"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return path
        except OSError:
            continue
    raise RuntimeError("No writable application data directory is available.")


if _IS_FROZEN:
    from platformdirs import user_data_path

    ROOT_PATH = Path(sys.executable).resolve().parent
    RESOURCE_PATH = Path(getattr(sys, "_MEIPASS")) / "resource"
    local_app_data = os.environ.get("LOCALAPPDATA")
    local_low_path = (
        Path(local_app_data).parent / "LocalLow" / APP_NAME
        if local_app_data
        else Path.home() / "AppData" / "LocalLow" / APP_NAME
    )
    APPDATA_PATH = _first_writable_directory(
        (
            user_data_path(APP_NAME),
            local_low_path,
            ROOT_PATH / "AppData",
            Path(tempfile.gettempdir()) / APP_NAME,
        )
    )
    WORK_PATH = _first_writable_directory(
        (
            Path.home() / APP_NAME,
            APPDATA_PATH / "work",
            Path(tempfile.gettempdir()) / APP_NAME / "work",
        )
    )
elif _IS_DEV:
    ROOT_PATH = _PROJECT_ROOT
    RESOURCE_PATH = ROOT_PATH / "resource"
    APPDATA_PATH = ROOT_PATH / "AppData"
    WORK_PATH = ROOT_PATH / "work-dir"
else:
    # Installed via pip — use platform-appropriate directories
    from platformdirs import user_data_path

    ROOT_PATH = user_data_path(APP_NAME)
    RESOURCE_PATH = _PACKAGE_RESOURCE_PATH if _PACKAGE_RESOURCE_PATH.exists() else ROOT_PATH / "resource"
    APPDATA_PATH = ROOT_PATH
    WORK_PATH = Path.home() / APP_NAME

# Optional override supports isolated tests and portable data locations.
if os.environ.get("VIDEOCAPTIONER_DATA_HOME"):
    APPDATA_PATH = Path(os.environ["VIDEOCAPTIONER_DATA_HOME"]).expanduser().resolve()
GLOBAL_APPDATA_PATH = APPDATA_PATH
_session_dir = None

ASSETS_PATH = RESOURCE_PATH / "assets"
TRANSLATIONS_PATH = RESOURCE_PATH / "translations"

# Writable user data. Keep generated/downloaded files out of frozen bundles and
# package directories so app upgrades are just replacing the program files.
if _IS_DEV:
    BIN_PATH = RESOURCE_PATH / "bin"
    SUBTITLE_STYLE_PATH = RESOURCE_PATH / "subtitle_style"
    FONTS_PATH = RESOURCE_PATH / "fonts"
else:
    BIN_PATH = APPDATA_PATH / "bin"
    SUBTITLE_STYLE_PATH = APPDATA_PATH / "resource" / "subtitle_style"
    FONTS_PATH = APPDATA_PATH / "resource" / "fonts"

BUNDLED_BIN_PATH = RESOURCE_PATH / "bin"

LOG_PATH = APPDATA_PATH / "logs"
LLM_LOG_FILE = LOG_PATH / "llm_requests.jsonl"
SETTINGS_PATH = APPDATA_PATH / "settings.json"
CACHE_PATH = APPDATA_PATH / "cache"
MODEL_PATH = APPDATA_PATH / "models"

FASTER_WHISPER_PATH = BIN_PATH / "Faster-Whisper-XXL"

# Logging
LOG_LEVEL = logging.INFO
LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"

def _copy_missing_tree(src: Path, dst: Path) -> None:
    """Copy bundled default files into the writable user directory."""
    if not src.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            _copy_missing_tree(item, target)
        elif not target.exists():
            shutil.copy2(item, target)


# Create data directories
for p in [APPDATA_PATH, CACHE_PATH, LOG_PATH, WORK_PATH, MODEL_PATH, BIN_PATH]:
    p.mkdir(parents=True, exist_ok=True)

if not _IS_DEV:
    _copy_missing_tree(RESOURCE_PATH / "subtitle_style", SUBTITLE_STYLE_PATH)
    _copy_missing_tree(RESOURCE_PATH / "fonts", FONTS_PATH)

# Add bin paths to PATH. User-downloaded binaries take precedence over bundled
# tools, while packaged ffmpeg/ffprobe still work out of the box.
for _path in [FASTER_WHISPER_PATH, BIN_PATH, BUNDLED_BIN_PATH]:
    if _path.exists():
        os.environ["PATH"] = str(_path) + os.pathsep + os.environ["PATH"]

for _vlc_path in (BIN_PATH / "vlc", BUNDLED_BIN_PATH / "vlc"):
    if (_vlc_path / "libvlc.dll").exists():
        os.environ["PYTHON_VLC_MODULE_PATH"] = str(_vlc_path)
        os.environ["VLC_PLUGIN_PATH"] = str(_vlc_path / "plugins")
        break


def activate_profile(user_id):
    """Select private paths before importing GUI settings, caches or workers."""
    global APPDATA_PATH, WORK_PATH, LOG_PATH, LLM_LOG_FILE, SETTINGS_PATH
    global CACHE_PATH, SUBTITLE_STYLE_PATH, FONTS_PATH
    if len(user_id) != 32 or any(c not in "0123456789abcdef" for c in user_id):
        raise ValueError("Invalid user profile identifier")
    import tempfile
    global _session_dir
    _session_dir = tempfile.TemporaryDirectory(prefix="zhimu-session-",ignore_cleanup_errors=True)
    APPDATA_PATH = Path(_session_dir.name)
    WORK_PATH = GLOBAL_APPDATA_PATH / "users" / user_id / "work"
    LOG_PATH = APPDATA_PATH / "logs"
    LLM_LOG_FILE = LOG_PATH / "llm_requests.jsonl"
    SETTINGS_PATH = APPDATA_PATH / "settings.json"
    CACHE_PATH = APPDATA_PATH / "cache"
    SUBTITLE_STYLE_PATH = WORK_PATH.parent / "resource" / "subtitle_style"
    FONTS_PATH = WORK_PATH.parent / "resource" / "fonts"
    for path in (APPDATA_PATH, WORK_PATH, LOG_PATH, CACHE_PATH):
        path.mkdir(parents=True, exist_ok=True)
    _copy_missing_tree(RESOURCE_PATH / "subtitle_style", SUBTITLE_STYLE_PATH)
    _copy_missing_tree(RESOURCE_PATH / "fonts", FONTS_PATH)
