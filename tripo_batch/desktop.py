"""Keep Tk on the main thread and Playwright on an independent asyncio loop."""
from __future__ import annotations

import argparse
import asyncio
import queue
import sys
import threading
from dataclasses import replace
from pathlib import Path

from . import __version__
from .config import BROWSERS, SITES, data_dir, read_settings, save_settings
from .jobs import Jobs
from .models import Event, Request


class Worker:
    def __init__(self, base: Path):
        self.base = base
        self.events: queue.SimpleQueue[Event] = queue.SimpleQueue()
        self.requests: queue.SimpleQueue[Request] = queue.SimpleQueue()
        self.abort = threading.Event()
        self.closing = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="studio")
        self.thread.start()

    def submit(self, req: Request) -> None:
        self.abort.clear()
        self.requests.put(req)

    def stop(self) -> None:
        self.abort.set()

    def close(self) -> None:
        self.closing.set()
        self.stop()

    def _run(self) -> None:
        asyncio.run(self._loop())

    async def _loop(self) -> None:
        jobs = Jobs(self.base, self.events.put)
        try:
            while not self.closing.is_set():
                try:
                    req = self.requests.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.09)
                    continue
                action = asyncio.create_task(jobs.run(req))
                while not action.done():
                    await asyncio.wait([action], timeout=0.10)
                    if not action.done() and self.abort.is_set():
                        action.cancel()
                        break
                await action
        finally:
            await jobs.session.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(prog="tripo-batch-export", description="Tripo Batch Export")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--site", choices=SITES)
    parser.add_argument("--language", choices=("zh", "en"))
    parser.add_argument("--browser", choices=BROWSERS)
    parser.add_argument("--check", action="store_true",
                        help="Run an offline smoke test in a temporary profile, then exit.")
    args = parser.parse_args()

    if args.check:
        from .selfcheck import check_installation
        raise SystemExit(check_installation(args.browser or "auto"))

    import tkinter as tk
    from .ui import App

    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TripoBatchExport.Desktop")

    base = data_dir()
    settings = read_settings(base)
    settings = replace(settings, **{key: val for key, val in vars(args).items() if val and key != "check"})
    root = tk.Tk()
    worker = Worker(base)

    def remember() -> None:
        try:
            save_settings(base, app.settings)
        except OSError:
            pass  # Read-only settings must not block access to downloads.

    def submit(request: Request) -> None:
        remember()
        worker.submit(request)

    def close() -> None:
        remember()
        worker.close()

    app = App(root, settings, submit, worker.stop, close)
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        try:
            root.iconbitmap(default=sys.executable)
        except tk.TclError:
            pass  # Tk can still use the in-memory application icon.

    def pump() -> None:
        for _ in range(64):
            try:
                event = worker.events.get_nowait()
            except queue.Empty:
                break
            app.on_event(event)
        if worker.closing.is_set() and not worker.thread.is_alive():
            root.destroy()
        else:
            root.after(40, pump)

    root.after(40, pump)
    root.mainloop()
