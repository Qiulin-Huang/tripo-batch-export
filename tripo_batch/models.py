"""Messages passed between the UI and its single browser worker."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Asset:
    id: str
    name: str
    url: str
    thumbnail: bytes | None = None


@dataclass(frozen=True)
class Settings:
    site: str
    browser: str
    directory: Path
    language: str


@dataclass(frozen=True)
class Request:
    kind: str
    settings: Settings
    assets: tuple[Asset, ...] = ()


@dataclass(frozen=True)
class Event:
    kind: str
    message: str = ""
    asset: Asset | None = None
    state: str = ""
    path: str = ""
