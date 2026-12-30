"""Drive Studio through the rendered workspace in a dedicated browser profile."""
from __future__ import annotations

import asyncio
import io
import re
from dataclasses import replace
from pathlib import Path
from typing import AsyncIterator, Callable

from PIL import Image
from playwright.async_api import (
    BrowserContext,
    Error as BrowserError,
    Locator,
    Page,
    TimeoutError as BrowserTimeout,
)

from .config import SITES
from .models import Asset
from .rules import COST, EXPORT, WORKSPACE, from_studio, model_asset, same_title

PANEL = '[role="tabpanel"][id$="-content-assets"]:visible'
MINE = '[role="tab"][id$="-trigger-mine"]'
CARD = 'a[href*="/workspace/generate/"] img[alt]'
LOGIN = re.compile(r"^(?:登[录入]|登录\/注册|Log in|Sign in|Login)$", re.I)
GLB = re.compile(r"^\.?GLB(?:\s*\(\.glb\))?$", re.I)


class StudioError(Exception):
    """A message safe to present to the user, without URLs or browser traces."""

    def __init__(self, zh: str, en: str, *, halt: bool = False):
        super().__init__(en)
        self.zh, self.en, self.halt = zh, en, halt

    def text(self, language: str) -> str:
        return self.zh if language == "zh" else self.en


def signed_out() -> StudioError:
    return StudioError(
        "请在专用浏览器中登录，切换到工作台的「我的资产」，再扫描。",
        "Sign in, open My assets in the workspace, then scan.",
        halt=True,
    )


def changed() -> StudioError:
    return StudioError(
        "网页已变化或被弹窗遮挡。请检查工作台、关闭提示后重试。",
        "Studio changed or a dialog is in the way. Check the workspace before retrying.",
        halt=True,
    )


def check_model(page: Page, site: str, expected: Asset) -> None:
    observed = model_asset(site, page.url, expected.name)
    if not observed or observed.id != expected.id:
        raise StudioError(
            "当前网页与选中的模型编号不一致，已停止。",
            "The open page does not match the selected model ID. Stopped.",
            halt=True,
        )


# Only the visible workspace tab and its own scroll viewport are inspected.
# Never read app state, network responses, tokens, local storage or cookies.
_READ_CARDS = """
(panel, direction) => {
  const mine = panel.querySelector('[role="tab"][id$="-trigger-mine"]');
  if (!mine || mine.getAttribute('aria-selected') !== 'true') return null;
  const scopeId = mine.getAttribute('aria-controls');
  const scope = (scopeId && document.getElementById(scopeId)) || panel;
  if (!panel.contains(scope)) return null;
  const imgs = [...scope.querySelectorAll('a[href*="/workspace/generate/"] img[alt]')]
    .filter(img => img.getClientRects().length &&
      !img.closest('[hidden],[aria-hidden="true"],[id$="-content-collected"]') &&
      getComputedStyle(img).visibility === 'visible');
  let scroller = imgs[0]?.parentElement;
  while (scroller && scroller !== panel) {
    if (/^(auto|scroll|overlay)$/.test(getComputedStyle(scroller).overflowY)) break;
    scroller = scroller.parentElement;
  }
  scroller = scroller || panel;
  if (direction === 'start') scroller.scrollTop = 0;
  if (typeof direction === 'number') scroller.scrollTop = direction;
  if (direction === 'next') {
    // Leave at least one whole row of overlap, even in a short browser window.
    const height = scroller.clientHeight;
    const row = imgs[0]?.getBoundingClientRect().height || 0;
    scroller.scrollTop += Math.max(24, Math.min(height * .74, Math.max(height / 3, height - row - 8)));
  }
  const r = scroller.getBoundingClientRect();
  const cards = [];
  for (const img of imgs) {
    const link = img.closest('a');
    const box = img.getBoundingClientRect();
    const x = box.x + box.width / 2, y = box.y + box.height / 2;
    if (box.width < 1 || box.height < 1) continue;
    const shown = x >= r.left && x < r.right && y >= r.top && y < r.bottom;
    const inside = shown && link.contains(document.elementFromPoint(x,y))
      && box.top >= Math.max(0, r.top)-1 && box.bottom <= Math.min(innerHeight, r.bottom)+1
      && box.left >= 0 && box.right <= innerWidth;
    const ready = img.complete && img.naturalWidth > 0 && Number(getComputedStyle(img).opacity) >= .95;
    const rect = inside && ready ? [box.left,box.top,box.right,box.bottom].map(Math.round) : null;
    cards.push({href:link.getAttribute('href'), name:img.alt, rect, loading:inside && !ready});
  }
  const busy = !!scope.querySelector('[aria-busy="true"],[role="progressbar"]');
  return {cards, busy, top:scroller.scrollTop, height:scroller.scrollHeight,
          end:scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 2};
}
"""


async def _thumbnails(page: Page, boxes: dict[str, list[int]]) -> dict[str, bytes]:
    """Keep only small crops of fully visible model images. Never save a page capture."""
    if not boxes:
        return {}
    lefts, tops, rights, bottoms = zip(*boxes.values())
    x, y, right, bottom = min(lefts), min(tops), max(rights), max(bottoms)
    if right <= x or bottom <= y or (right - x) * (bottom - y) > 8_000_000:
        return {}
    try:
        shot = await page.screenshot(
            clip={"x": x, "y": y, "width": right - x, "height": bottom - y},
            scale="css", timeout=3600,
        )
        result = {}
        with Image.open(io.BytesIO(shot)) as strip:
            for key, (a, b, c, d) in boxes.items():
                tile = strip.crop((a - x, b - y, c - x, d - y)).convert("RGB")
                tile.thumbnail((96, 96), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                tile.save(buf, "JPEG", quality=85)
                result[key] = buf.getvalue()
        return result
    except (BrowserError, OSError, ValueError):
        return {}  # A missing preview must not prevent an export.


async def _wait_visible(page: Page, control: Locator, timeout: float) -> None:
    """Short polls allow a login redirect to stop the entire batch early."""
    clock = asyncio.get_running_loop().time
    deadline = clock() + timeout
    login_since = None
    while True:
        if await control.is_visible():
            return
        if await page.get_by_role("button", name=LOGIN).first.is_visible():
            login_since = login_since or clock()
            if clock() - login_since > 2.5:
                raise signed_out()
        else:
            login_since = None
        if clock() > deadline:
            raise BrowserTimeout("Studio control unavailable")
        await asyncio.sleep(0.35)


async def scan_cards(
    page: Page, site: str, *, settle: float = 6, wait: float = 25
) -> AsyncIterator[Asset]:
    """Walk the user's lazy-loaded grid, yielding each ID and late preview updates."""
    panel = page.locator(PANEL)
    try:
        await _wait_visible(page, panel, wait)
        mine = panel.locator(MINE)
        await _wait_visible(page, mine, wait)
        if await mine.get_attribute("aria-selected") != "true":
            await mine.click(timeout=4000)
            await panel.locator(MINE + '[aria-selected="true"]').wait_for(timeout=5000)
        await panel.locator(CARD + ":visible").first.wait_for(timeout=int(wait * 1000))
    except BrowserTimeout as exc:
        raise signed_out() from exc

    seen: dict[str, Asset] = {}
    loop = asyncio.get_running_loop()
    stable_since = loop.time()
    last = None
    move: str | int = "start"
    preview_at: dict[str, int] = {}
    returning: list[int] | None = None
    for _ in range(4000):
        if not page.url.startswith(SITES[site] + WORKSPACE) or (
            await mine.get_attribute("aria-selected", timeout=3000) != "true"
        ):
            raise signed_out()
        block = await panel.evaluate(_READ_CARDS, move, timeout=4000)
        # The grid can mount new rows after scrolling and decode their images
        # even later. Give visible rows time to paint before advancing. A broken
        # or blocked thumbnail must never hold up the rest of the workspace.
        if move != "stay":
            until = loop.time() + 1.6
            await asyncio.sleep(0.12)
            while block:
                block = await panel.evaluate(_READ_CARDS, "stay", timeout=4000)
                if (not block or not any(c["loading"] for c in block["cards"])
                        or loop.time() >= until):
                    break
                await asyncio.sleep(0.12)
        if block is None:
            raise changed()
        rows: dict[str, Asset] = {}
        boxes = {}
        for card in block["cards"]:
            asset = model_asset(site, card["href"], card["name"])
            if not asset:
                continue
            old = seen.get(asset.id)
            if old and old.name != asset.name:
                raise changed()
            if not old:
                rows[asset.id] = asset
            if card["rect"] or card["loading"]:
                preview_at[asset.id] = round(block["top"])
            if card["rect"] and (not old or not old.thumbnail):
                boxes[asset.id] = card["rect"]
                rows[asset.id] = asset
        photos = await _thumbnails(page, boxes)
        if photos:
            # Layout shifts while lazy images load. Discard any mismatched crop.
            again = await panel.evaluate(_READ_CARDS, "stay", timeout=4000)
            if not again or not page.url.startswith(SITES[site] + WORKSPACE):
                raise changed()
            for card in again["cards"]:
                a = model_asset(site, card["href"], card["name"])
                if a and a.id in photos and card["rect"] == boxes[a.id] and a == rows[a.id]:
                    rows[a.id] = replace(a, thumbnail=photos.pop(a.id))
        for key, item in rows.items():
            if seen.get(key) != item:
                seen[key] = item
                yield item
        if returning is not None:
            if not returning:
                return
            move = returning.pop()
            continue
        marker = (block["height"], block["top"], len(seen))
        if marker != last:
            last, stable_since = marker, loop.time()
        elif block["busy"] and loop.time() - stable_since < wait:
            pass
        elif loop.time() - stable_since >= settle:
            if block["end"] and seen:
                # Give slow images one bounded second chance on the way back.
                # Return the original tab to its first row even for cached grids.
                gaps = {y for key, y in preview_at.items() if y > 0 and not seen[key].thumbnail}
                returning = [0, *sorted(gaps)[-5:]]
                move = returning.pop()
                continue
            raise changed()
        move = "stay" if block["end"] else "next"
        await asyncio.sleep(0.38 if block["end"] else 0.05)
    raise changed()


async def _prepare_dialog(page: Page, site: str, asset: Asset, wait: float) -> Locator:
    await page.goto(asset.url, wait_until="domcontentloaded", timeout=int(min(wait, 65) * 1000))
    opener = page.get_by_role("button", name=EXPORT).filter(visible=True)
    await _wait_visible(page, opener, wait)
    check_model(page, site, asset)
    dialog = page.get_by_role("dialog", name=EXPORT).filter(visible=True)
    await opener.click(timeout=int(min(wait, 15) * 1000))
    await dialog.wait_for(state="visible", timeout=8000)
    return dialog


async def _validate_dialog(page: Page, site: str, asset: Asset, dialog: Locator) -> Locator:
    check_model(page, site, asset)
    # Only touch the format switch. In particular never click a generation,
    # sharing, upsell or "Send to" button.
    if COST.search(await dialog.inner_text()):
        raise StudioError(
            "导出窗口提示费用或升级要求，已停止，请手动核对。",
            "The export dialog mentions a charge or upgrade. Review it manually.",
            halt=True,
        )
    combo = dialog.get_by_role("combobox").first
    if not GLB.fullmatch((await combo.inner_text()).strip()):
        await combo.click(timeout=5000)
        option = page.get_by_role("option", name=GLB)
        await option.click(timeout=5000)
        await asyncio.sleep(0.15)
    if not GLB.fullmatch((await combo.inner_text()).strip()):
        raise changed()
    confirm = dialog.get_by_role("button", name=EXPORT)
    await confirm.click(trial=True, timeout=8000)
    if not GLB.fullmatch((await combo.inner_text()).strip()):
        raise changed()
    if COST.search(await dialog.inner_text()):
        raise StudioError("当前导出可能收费，已停止。", "Possible export charge. Stopped.", halt=True)
    name = await dialog.get_by_role("textbox").input_value(timeout=4000)
    if not same_title(asset.name, name):
        raise StudioError(
            "卡片名与导出框的文件名不一致，已跳过。请核对后重新扫描。",
            "Card and export names differ. Check the name and rescan.",
        )
    check_model(page, site, asset)
    return confirm


async def download_asset(
    context: BrowserContext, site: str, asset: Asset, target: Path, *,
    wait: float = 150, download_wait: float = 180,
    retry: Callable[[], None] | None = None,
) -> None:
    """One fresh tab and one download event per model. Never retry a submitted export."""
    if model_asset(site, asset.url, asset.name) != replace(asset, thumbnail=None):
        raise changed()
    for attempt in range(2):
        opening = asyncio.create_task(context.new_page())
        try:
            page = await asyncio.shield(opening)
        except asyncio.CancelledError:
            pending_page = await opening
            await pending_page.close()
            raise
        page.set_default_timeout(8000)
        try:
            try:
                dialog = await _prepare_dialog(page, site, asset, wait)
            except BrowserError:
                if attempt:
                    raise
                if retry:
                    retry()
                await asyncio.sleep(1.25)
                continue
            confirm = await _validate_dialog(page, site, asset, dialog)
            async with page.expect_download(timeout=int(download_wait * 1000)) as pending:
                await confirm.click(timeout=1800)
            download = await pending.value
            if not from_studio(site, download.url):
                await download.cancel()
                raise StudioError(
                    "下载来自未识别的域名，已停止。", "Unexpected download origin. Stopped.", halt=True
                )
            try:
                await asyncio.wait_for(download.save_as(target), timeout=600)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                try:
                    await download.cancel()
                except BrowserError:
                    pass
                raise
            finally:
                try:
                    await asyncio.wait_for(download.delete(), timeout=6)
                except (BrowserError, asyncio.TimeoutError):
                    pass
            return
        finally:
            try:
                await page.close()
            except BrowserError:
                pass
