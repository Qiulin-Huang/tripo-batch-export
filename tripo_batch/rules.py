"""Small, testable boundaries between Studio labels, URLs and local files."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urljoin, urlsplit

from .config import SITES
from .models import Asset

WORKSPACE = "/workspace/generate"
UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
# Studio uses both bare project ids and descriptive slugs ending in an id.
MODEL_ROUTE = re.compile(rf"{WORKSPACE}/(?:[\w.-]+-)?({UUID})/?", re.I)
EXPORT = re.compile(r"^(?:导出|匯出|Export)$", re.I)
COST = re.compile(
    r"积分|點數|扣除|付费|收费|订阅|升級|升级|充值|购买|购买额度|[¥￥$€£]"
    r"|\b(?:credits?|subscribe|upgrade|purchase|top up|payment|pay|tokens?)\b",
    re.I,
)


def model_asset(site: str, href: str, title: str) -> Asset | None:
    """Discard unrelated anchors, foreign hosts, query strings and fragments."""
    if site not in SITES or not title.strip() or any(c in href for c in "\\\n\r\t"):
        return None
    origin = SITES[site]
    try:
        parts = urlsplit(urljoin(origin, href))
    except ValueError:
        return None
    if parts.scheme != "https" or parts.netloc != urlsplit(origin).netloc:
        return None
    match = MODEL_ROUTE.fullmatch(parts.path)
    if not match:
        return None
    return Asset(match.group(1).lower(), title.strip(), origin + parts.path)


def same_title(card: str, field: str) -> bool:
    """Permit only Unicode composition, whitespace and an optional GLB extension."""
    def clean(s: str) -> str:
        return re.sub(r"\.glb$", "", unicodedata.normalize("NFC", s.strip()), flags=re.I).strip()

    return bool(clean(card)) and clean(card) == clean(field)


def from_studio(site: str, download_url: str) -> bool:
    """A page's blob or Tripo CDN download, never an arbitrary external link."""
    try:
        address = urlsplit(download_url.removeprefix("blob:"))
        base = urlsplit(SITES[site]).netloc.removeprefix("studio.")
        return (
            address.scheme == "https" and address.port in (None, 443)
            and address.username is None and address.password is None
            and address.hostname is not None and "\\" not in address.netloc
            and (address.hostname == base or address.hostname.endswith("." + base))
        )
    except (KeyError, ValueError):
        return False
