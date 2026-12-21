"""Persistencia de configuracion en ~/.config/imagewatcher/config.json."""
from datetime import datetime
import json
import os
from pathlib import Path

from . import __app_id__
from .actions import HOTKEY_DEFAULTS

if os.name == "nt":
    _config_base = Path(
        os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")
    )
    CONFIG_DIR = _config_base / __app_id__
else:
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / __app_id__
CONFIG_FILE = CONFIG_DIR / "config.json"

SAVE_FOLDER_PRESETS = {
    "none": "",
    "day": "%Y-%m-%d",
    "month": "%Y-%m",
    "year_month_day": "%Y/%m/%d",
}
DEFAULT_SAVE_FILENAME_PATTERN = "captura_%Y%m%d_%H%M%S"

DEFAULTS = {
    "save_dir": str(Path.home() / "Pictures" / "imageWatcher"),
    "save_format": "png",
    "jpeg_quality": 90,
    "auto_save": False,
    "save_folder_preset": "none",
    "save_folder_pattern": "%Y/%m/%d",
    "save_filename_pattern": DEFAULT_SAVE_FILENAME_PATTERN,
    "copy_to_clipboard": True,
    "open_editor": True,
    "capture_cursor": False,
    "capture_panel": True,
    "scrolling_trim_header": True,
    "show_capture_bar": True,
    "snap_enabled": True,
    "delay_seconds": 3,
    "last_region": None,
    "fixed_region_size": [360, 360],
    "hotkeys": dict(HOTKEY_DEFAULTS),
    "hotkeys_enabled": True,
    "favorite_tools": ["color", "magnifier", "ruler", "whiteboard"],
    "color_format": "hex",
    "color_zoom": 11,
    "color_history": [],
    "record_fps": 25,
    "record_audio": False,
    "record_cursor": True,
    "record_countdown": 3,
    "record_format": "mp4",
    "theme": "system",
    "show_welcome": True,
}


class Config:
    def __init__(self):
        self.data = json.loads(json.dumps(DEFAULTS))
        self.load()

    def load(self):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            self._merge(self.data, stored)
        except FileNotFoundError:
            pass
        except (ValueError, OSError):
            pass

    def _merge(self, base, extra):
        for key, value in extra.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                self._merge(base[key], value)
            else:
                base[key] = value

    def save(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = json.dumps(self.data, indent=2, ensure_ascii=False)
        temp_file = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
        descriptor = os.open(
            temp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp_file, CONFIG_FILE)
        finally:
            try:
                if temp_file.exists():
                    temp_file.unlink()
            except OSError:
                pass

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def get(self, key, default=None):
        return self.data.get(key, default)

    def ensure_save_dir(self):
        path = Path(self.data["save_dir"]).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path


def _safe_relative_parts(pattern, now, max_depth=8):
    """Expande una plantilla de subcarpeta sin permitir salir de save_dir."""
    if not isinstance(pattern, str) or not pattern.strip():
        return []
    try:
        expanded = now.strftime(pattern)
    except ValueError:
        return []
    parts = []
    for raw in expanded.replace("\\", "/").split("/"):
        part = raw.strip()
        if not part or part in (".", "..") or "\x00" in part:
            continue
        parts.append(part)
        if len(parts) >= max_depth:
            break
    return parts


def _render_filename(pattern, now):
    """Expande la plantilla de nombre y elimina separadores de ruta."""
    default = now.strftime(DEFAULT_SAVE_FILENAME_PATTERN)
    if not isinstance(pattern, str) or not pattern.strip():
        return default
    try:
        expanded = now.strftime(pattern)
    except ValueError:
        return default
    name = expanded.replace("\\", "/").split("/")[-1].strip()
    if not name or name in (".", ".."):
        return default
    return name


def _safe_extension(value):
    ext = str(value or "png").strip().lower().lstrip(".")
    if ext == "jpeg":
        ext = "jpg"
    if not ext or not all(ch.isalnum() for ch in ext):
        return "png"
    return ext


def build_auto_save_path(config, now=None, create=True):
    """Construye la ruta de autoguardado segun carpeta, fecha y plantilla."""
    now = now or datetime.now()
    base = Path(config.ensure_save_dir()).expanduser()
    preset = config.get("save_folder_preset", "none") or "none"
    if preset == "custom":
        folder_pattern = config.get("save_folder_pattern", "")
    else:
        folder_pattern = SAVE_FOLDER_PRESETS.get(preset, "")
    parts = _safe_relative_parts(folder_pattern, now)
    folder = base.joinpath(*parts) if parts else base
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    filename = _render_filename(
        config.get("save_filename_pattern", DEFAULT_SAVE_FILENAME_PATTERN),
        now,
    )
    ext = _safe_extension(config.get("save_format", "png"))
    candidate = folder / f"{filename}.{ext}"
    if create:
        counter = 1
        while candidate.exists():
            candidate = folder / f"{filename}_{counter}.{ext}"
            counter += 1
    return candidate
