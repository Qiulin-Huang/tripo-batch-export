"""Sequential jobs. A model is considered saved only after validation and publication."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable

from playwright.async_api import Error as BrowserError, TimeoutError as BrowserTimeout

from .library import Library, LibraryError
from .models import Asset, Event, Request, Settings
from .report import write_index
from .session import Session
from .studio import StudioError, download_asset, scan_cards


class Jobs:
    def __init__(self, base: Path, emit: Callable[[Event], None]):
        self.emit = emit
        self.session = Session(base)
        self.assets: dict[str, Asset] = {}
        self.language = "en"

    def t(self, zh: str, en: str) -> str:
        return zh if self.language == "zh" else en

    def error(self, exc: Exception) -> str:
        if isinstance(exc, StudioError):
            return exc.text(self.language)
        if isinstance(exc, (BrowserTimeout, asyncio.TimeoutError)):
            return self.t(
                "网页或下载超时。请检查网络、登录状态和导出提示后再试。",
                "Studio or the download timed out. Check your connection, login and export settings.",
            )
        if isinstance(exc, BrowserError):
            return self.t(
                "未找到预期控件或浏览器已关闭。请重新打开工作台并检查登录状态。",
                "Studio is unavailable or its controls changed. Reopen the workspace and check sign-in.",
            )
        if isinstance(exc, LibraryError):
            if self.language == "en":
                return str(exc)
            if "manifest" in str(exc):
                return "清单损坏或写入失败，请保留原目录，改用其他目录重试。"
            if "GLB" in str(exc):
                return "文件未通过 GLB 完整性检查，已保留原有文件。"
            return "无法安全读写目标文件，请检查目录、权限和剩余空间。"
        if isinstance(exc, OSError):
            return self.t("读写失败，请检查目录权限和剩余空间。", "Check the destination and available space.")
        # Browser errors can include signed URLs and user data. Do not log their contents.
        return self.t("操作未完成，请重新打开工作台后重试。", "Operation failed. Reopen Studio and try again.")

    async def run(self, request: Request) -> None:
        s = request.settings
        self.language = s.language
        done = ""
        try:
            if request.kind in ("open", "scan"):
                self.assets.clear()
                self.emit(Event("reset"))
            if request.kind == "open":
                await self.session.workspace(s, reopen=True)
                done = self.t(
                    "在新浏览器中完成登录后，回到这里扫描工作区。",
                    "Sign in, then return here to scan the workspace.",
                )
            elif request.kind == "scan":
                page = await self.session.workspace(s)
                async for asset in scan_cards(page, s.site):
                    self.assets[asset.id] = asset
                    self.emit(Event("asset", asset=asset))
                n = len(self.assets)
                done = self.t(f"已读取 {n} 个模型，请勾选要导出的项目。",
                              f"Found {n} models. Select the ones to export.")
            elif request.kind == "export":
                done = await self.export(s, request.assets)
            else:
                raise ValueError("Unknown action")
        except asyncio.CancelledError:
            done = self.t("已停止。已保存的模型不受影响。", "Stopped. Saved models are intact.")
        except Exception as error:
            self.emit(Event("error", self.error(error)))
        finally:
            self.emit(Event("done", done))

    async def export(self, settings: Settings, selected: tuple[Asset, ...]) -> str:
        if not selected or any(self.assets.get(a.id) != a for a in selected):
            raise StudioError("请重新扫描后勾选模型。", "Rescan and select models first.")
        lib = Library(settings.directory)
        results: list[Event] = []
        count = len(selected)
        failures = 0
        index: Path | None = None
        try:
            for i, a in enumerate(selected, start=1):
                status = f"{i}/{count}  ·  {a.name}"
                self.emit(Event("status", status))
                self.emit(Event("result", asset=a, state="running"))
                try:
                    prior = await asyncio.to_thread(lib.lookup, a)
                    if prior:
                        result = Event("result", asset=a, state="skipped", path=str(prior))
                    else:
                        ctx = await self.session.browser(settings)
                        with lib.reserve(a) as temp:
                            def retry() -> None:
                                self.emit(Event("status", self.t(
                                    "正在重试打开模型…", "Retrying model page…"
                                )))
                            await download_asset(ctx, settings.site, a, temp, retry=retry)
                            # No await during publication: a stop cannot race the file rename.
                            path, _ = lib.commit(a, temp)
                        result = Event("result", asset=a, state="saved", path=str(path))
                    failures = 0
                except (StudioError, BrowserError, asyncio.TimeoutError, LibraryError, OSError) as exc:
                    result = Event("result", self.error(exc), a, "failed")
                    failures += 1
                    fatal = (
                        isinstance(exc, StudioError) and exc.halt
                        or isinstance(exc, LibraryError) and "GLB" not in str(exc)
                        or isinstance(exc, OSError) and not isinstance(exc, asyncio.TimeoutError)
                    )
                    if fatal or failures >= 3:
                        self.emit(result)
                        results.append(result)
                        if fatal:
                            raise
                        raise StudioError("连续 3 个模型失败，已停止。请检查浏览器后重试。",
                                          "Three consecutive failures. Check Studio before retrying.") from exc
                self.emit(result)
                results.append(result)
                if i < count and result.state != "skipped":
                    await asyncio.sleep(0.8)
        finally:
            if results:
                try:
                    index = write_index(lib.directory, results, settings.language)
                except OSError:
                    self.emit(Event("error", self.t(
                        "预览清单写入失败，已保存的模型不受影响。",
                        "Could not write the preview index. Saved models are intact.",
                    )))
        if index:
            return self.t(f"已处理所选模型，清单见 {index.name}", f"Selection processed. See {index.name}")
        return ""
