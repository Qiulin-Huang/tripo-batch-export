"""One visible browser profile per Studio region and browser channel."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from playwright.async_api import BrowserContext, Error, Page, Playwright, async_playwright

from .config import BROWSERS, SITES
from .models import Settings
from .rules import WORKSPACE
from .studio import StudioError


def channels(browser: str) -> tuple[str, ...]:
    if browser not in BROWSERS:
        raise ValueError("Unknown browser")
    if browser == "auto":
        if sys.platform == "win32":
            return "msedge", "chrome", "chromium"
        return "chrome", "msedge", "chromium"
    return (browser,)


class Session:
    def __init__(self, base: Path):
        self.base = base
        self.driver: Playwright | None = None
        self.ctx: BrowserContext | None = None
        self.home: Page | None = None
        self.key: tuple[str, str] | None = None

    async def close_profile(self) -> None:
        ctx, self.ctx = self.ctx, None
        self.key = self.home = None
        if ctx:
            try:
                await asyncio.wait_for(ctx.close(), timeout=12)
            except (Error, asyncio.TimeoutError):
                pass

    async def shutdown(self) -> None:
        await self.close_profile()
        if self.driver:
            await self.driver.stop()
            self.driver = None

    async def browser(self, prefs: Settings) -> BrowserContext:
        if prefs.site not in SITES:
            raise ValueError("Unknown site")
        key = (prefs.site, prefs.browser)
        if (key == self.key and self.ctx and self.ctx.browser
                and self.ctx.browser.is_connected() and self.ctx.pages):
            return self.ctx
        await self.close_profile()
        if not self.driver:
            startup = asyncio.create_task(async_playwright().start())
            try:
                self.driver = await asyncio.shield(startup)
            except asyncio.CancelledError:
                driver = await startup
                await driver.stop()
                raise
        for channel in channels(prefs.browser):
            profile = self.base / "profiles" / prefs.site / channel
            profile.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                launch = asyncio.create_task(self.driver.chromium.launch_persistent_context(
                    profile, channel=channel if channel != "chromium" else None,
                    headless=False, no_viewport=True, accept_downloads=True,
                    chromium_sandbox=True, timeout=35_000,
                    args=["--window-size=1380,900", "--no-default-browser-check"],
                ))
                self.ctx = await asyncio.shield(launch)
            except asyncio.CancelledError:
                try:
                    self.ctx = await launch
                    await self.close_profile()
                except Error:
                    pass
                raise
            except Error as error:
                # Never open another browser just because this profile is busy.
                if "executable doesn't exist" in str(error).lower() or (
                    "distribution" in str(error).lower() and "not found" in str(error).lower()
                ):
                    continue
                raise StudioError(
                    "浏览器启动失败。请关闭其他导出工具窗口，或选择另一浏览器。",
                    "Cannot open the browser. Close other exporter windows or select another browser.",
                    halt=True,
                ) from error
            self.ctx.set_default_timeout(9000)
            self.key = key
            return self.ctx
        raise StudioError(
            "找不到浏览器。请安装 Edge 或 Chrome，再重新打开。",
            "No browser found. Install Microsoft Edge or Google Chrome and try again.",
            halt=True,
        )

    async def workspace(self, prefs: Settings, *, reopen: bool = False) -> Page:
        ctx = await self.browser(prefs)
        if not self.home or self.home.is_closed():
            self.home = ctx.pages[0] if ctx.pages else await ctx.new_page()
        page = self.home
        await page.bring_to_front()
        address = SITES[prefs.site] + WORKSPACE
        if (not page.url.startswith(address) or
                (not reopen and page.url.rstrip("/") != address)):
            await page.goto(address, wait_until="domcontentloaded", timeout=60_000)
        return page
