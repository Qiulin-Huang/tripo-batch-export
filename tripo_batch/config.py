"""Application files stay outside the repository and the export directory."""
from __future__ import annotations

import json
import locale
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

from .models import Settings

SITES = {"cn": "https://studio.tripo3d.com", "global": "https://studio.tripo3d.ai"}
BROWSERS = ("auto", "msedge", "chrome", "chromium")


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "TripoBatchExport"


def read_settings(base: Path) -> Settings:
    try:
        values = json.loads((base / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        values = {}
    if not isinstance(values, dict):
        values = {}
    try:
        zh = (locale.getlocale()[0] or "").lower().startswith(("zh", "chinese"))
    except ValueError:
        zh = False
    if sys.platform == "win32":
        import ctypes

        zh = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 4
    lang = values.get("language")
    if lang not in ("zh", "en"):
        lang = "zh" if zh else "en"
    site = values.get("site")
    if site not in tuple(SITES):
        site = "cn" if lang == "zh" else "global"
    browser = values.get("browser")
    dest = values.get("directory")
    directory = Path.home() / "Downloads" / "Tripo"
    if isinstance(dest, str) and "\0" not in dest and Path(dest).is_absolute():
        directory = Path(dest)
    return Settings(site, browser if browser in BROWSERS else "auto", directory, lang)


def save_settings(base: Path, prefs: Settings) -> None:
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    record = {**asdict(prefs), "directory": str(prefs.directory)}
    with tempfile.NamedTemporaryFile(
        "w", dir=base, encoding="utf-8", delete=False, prefix="settings-"
    ) as tmp:
        stage = Path(tmp.name)
        try:
            json.dump(record, tmp, ensure_ascii=False, indent=2)
            tmp.close()
            stage.replace(base / "config.json")
        finally:
            tmp.close()
            stage.unlink(missing_ok=True)
