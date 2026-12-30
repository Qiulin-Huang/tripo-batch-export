"""Offline packaged-app acceptance check. Never open an existing user profile."""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

from playwright.async_api import Error, async_playwright

from .config import SITES
from .library import Library
from .models import Settings
from .rules import WORKSPACE
from .session import channels
from .studio import download_asset, scan_cards


async def _exercise(temp: Path, browser: str) -> None:
    fixture = Path(__file__).with_name("offline.html").read_text(encoding="utf-8")
    async with async_playwright() as p:
        for channel in channels(browser):
            try:
                client = await p.chromium.launch(
                    channel=None if channel == "chromium" else channel, headless=True,
                    chromium_sandbox=True, timeout=25_000,
                )
                break
            except Error:
                continue
        else:
            raise RuntimeError("No compatible browser")
        try:
            ctx = await client.new_context(accept_downloads=True, service_workers="block")
            await ctx.route("**/*", lambda route: route.fulfill(body=fixture, content_type="text/html"))
            page = await ctx.new_page()
            await page.goto(SITES["cn"] + WORKSPACE)
            assets = {}
            async for model in scan_cards(page, "cn", settle=0.7, wait=6):
                assets[model.id] = model
            if len(assets) != 6:
                raise RuntimeError("Offline list mismatch")
            lib = Library(temp)
            for item in list(assets.values())[:2]:
                with lib.reserve(item) as target:
                    await download_asset(ctx, "cn", item, target, wait=6, download_wait=15)
                    path, meta = lib.commit(item, target)
                if path.stem != item.name or meta["triangles"] != 1 or lib.lookup(item) != path:
                    raise RuntimeError("Offline file mismatch")
        finally:
            await client.close()


def check_installation(browser: str) -> int:
    """Exit 0 on success, 2 for a missing desktop runtime, 3 for a browser/IO error."""
    import tkinter as tk
    from .ui import App

    with tempfile.TemporaryDirectory(prefix="tripo-selfcheck-") as d:
        temp = Path(d)
        try:
            window = tk.Tk()
            window.withdraw()
            settings = Settings("cn", browser, temp, "zh")
            App(window, settings, lambda req: None, lambda: None, lambda: None)
            window.update_idletasks()
            window.destroy()
        except Exception as error:
            if sys.stderr:
                print(f"Desktop check failed: {error}", file=sys.stderr)
            return 2
        try:
            asyncio.run(_exercise(temp, browser))
        except Exception as error:
            if sys.stderr:
                print(f"Browser check failed: {error}", file=sys.stderr)
            return 3
    if sys.stdout:
        print("Offline desktop, browser, naming and GLB checks passed.")
    return 0
