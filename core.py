"""Level Down Launcher core logic (no Qt imports, unit-testable)."""
import hashlib
import json
import os
import sys
import tempfile

VERSION = "3.0.0"
WIKI_URL = "https://ffxileveldown.fandom.com/wiki/FFXILevelDown_Wiki"
FEED_URL = "https://raw.githubusercontent.com/Dcannady03/discord-update-bot/main/update_notification.txt"
XI_MANIFEST_URL = "https://raw.githubusercontent.com/Dcannady03/Level-Down-updates/main/manifest.json"
XI_BASE_URL = "https://raw.githubusercontent.com/Dcannady03/Level-Down-updates/main/update/FINAL%20FANTASY%20XI/"
LAUNCHER_MANIFEST_URL = "https://raw.githubusercontent.com/Dcannady03/Level-Down-Launcher-2.0/main/manifest.json"
RELEASES_URL = "https://github.com/Dcannady03/Level-Down-Launcher-2.0/releases/latest"

DEFAULT_SETTINGS = {
    "close_after_launch": False,
    "ashita_exe": "",
    "ashita_dir": "",
    "windower_exe": "",
    "windower_dir": "",
    "ffxi_dir": "",
}


def resource_path(relative_path):
    """Absolute path to a bundled resource; works dev and PyInstaller-frozen."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative_path)


def appdata_dir():
    root = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    path = os.path.join(root, "LevelDownLauncher")
    os.makedirs(path, exist_ok=True)
    return path


def settings_path():
    return os.path.join(appdata_dir(), "settings.json")


def log_path():
    return os.path.join(appdata_dir(), "launcher.log")


def load_settings(path=None):
    """Load settings merged over defaults; migrate legacy beside-exe file once."""
    path = path or settings_path()
    settings = dict(DEFAULT_SETTINGS)
    if not os.path.exists(path):
        legacy_candidates = [
            os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "settings.json"),
            os.path.join(os.getcwd(), "settings.json"),
        ]
        for legacy in legacy_candidates:
            if os.path.exists(legacy) and os.path.abspath(legacy) != os.path.abspath(path):
                try:
                    with open(legacy, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        settings.update(data)
                        save_settings(settings, path)
                        break
                except (OSError, ValueError):
                    pass
        return settings
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            settings.update(data)
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings, path=None):
    """Merge-preserve all keys, atomic write. Never clobbers unrelated keys."""
    path = path or settings_path()
    merged = dict(DEFAULT_SETTINGS)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                existing = json.load(f)
            if isinstance(existing, dict):
                merged.update(existing)
        except (OSError, ValueError):
            pass
    merged.update(settings)
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(merged, f, indent=4)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return merged


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_join(base, relative):
    """Join relative under base, refusing traversal/absolute paths."""
    rel = relative.replace("\\", "/").lstrip("/")
    if not rel or rel in (".", ".."):
        raise ValueError(f"unsafe path: {relative!r}")
    base_abs = os.path.abspath(base)
    target = os.path.abspath(os.path.join(base_abs, *rel.split("/")))
    if target != base_abs and not target.startswith(base_abs + os.sep):
        raise ValueError(f"path escapes target directory: {relative!r}")
    return target


def parse_version(v):
    parts = []
    for piece in str(v).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(remote, current=VERSION):
    r, c = parse_version(remote), parse_version(current)
    n = max(len(r), len(c))
    return r + (0,) * (n - len(r)) > c + (0,) * (n - len(c))


def files_needing_update(manifest, local_dir):
    """Return manifest entries whose local file is missing or hash differs."""
    entries = manifest.get("manifest", []) if isinstance(manifest, dict) else []
    needed = []
    for entry in entries:
        name = entry.get("filename", "")
        try:
            local = safe_join(local_dir, name)
        except ValueError:
            continue
        if not os.path.exists(local) or sha256_file(local) != entry.get("sha256"):
            needed.append(entry)
    return needed
