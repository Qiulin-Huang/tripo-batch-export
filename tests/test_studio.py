"""Browser-level regression tests. Every request is served from a local fixture."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path

from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright

from tripo_batch.config import SITES
from tripo_batch.library import Library, LibraryError
from tripo_batch.models import Asset, Request, Settings
from tripo_batch.jobs import Jobs
from tripo_batch.rules import WORKSPACE
from tripo_batch.studio import StudioError, download_asset, scan_cards

DOCUMENT = (Path(__file__).resolve().parents[1] / "tripo_batch" / "offline.html").read_text(encoding="utf-8")
ID = "00000000-0000-4000-8000-000000000001"
SAMPLE = Asset(ID, "007-纸风车", SITES["cn"] + WORKSPACE + "/pinwheel-" + ID)


class StudioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.pw = await async_playwright().start()
        self.addAsyncCleanup(self.pw.stop)
        browser = await self.pw.chromium.launch(
            channel=os.environ.get("TRIPO_TEST_CHANNEL") or None, headless=True
        )
        self.addAsyncCleanup(browser.close)
        self.ctx = await browser.new_context(accept_downloads=True, service_workers="block")
        self.addAsyncCleanup(self.ctx.close)
        self.events = []
        self.ctx.on("console", lambda m: self.events.append(m.text))
        await self.ctx.route("**/*", lambda r: r.fulfill(content_type="text/html", body=DOCUMENT))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)

    async def mode(self, flags):
        await self.ctx.add_init_script("window.mockMode=" + json.dumps(flags))

    async def scan(self, site="cn"):
        page = await self.ctx.new_page()
        await page.goto(SITES[site] + WORKSPACE)
        seen = {}
        async for item in scan_cards(page, site, settle=0.45, wait=3):
            seen[item.id] = item
        return list(seen.values())

    async def test_scan_and_save(self):
        await self.mode("collected")
        items = await self.scan()
        self.assertEqual(len(items), 6)
        self.assertEqual(items[0].name, SAMPLE.name)
        self.assertTrue(any(i.thumbnail for i in items))
        self.assertEqual(items[-1].name, "012-台灯")
        lib = Library(self.out)
        for asset in [items[0], items[-1]]:
            with lib.reserve(asset) as tmp:
                await download_asset(self.ctx, "cn", asset, tmp, wait=5, download_wait=3)
                path, stats = lib.commit(asset, tmp)
            self.assertEqual(path.name, asset.name + ".glb")
            self.assertEqual(lib.lookup(asset), path)
            self.assertEqual(stats["triangles"], 1)
        self.assertEqual(self.events.count("mock:confirm"), 2)
        self.assertIn("mock:load-more", self.events)
        self.assertFalse({"mock:generate", "mock:decoy", "mock:share", "mock:send"} & set(self.events))

    async def test_english_and_glb_format(self):
        await self.mode("english fbx")
        asset = (await self.scan("global"))[0]
        path = self.out / "sample.glb"
        await download_asset(self.ctx, "global", asset, path, wait=5, download_wait=3)
        self.assertTrue(path.read_bytes().startswith(b"glTF"))
        self.assertIn("mock:format:GLB", self.events)

    async def test_stop_on_charge(self):
        await self.mode("paid")
        with self.assertRaises(StudioError) as error:
            await download_asset(self.ctx, "cn", SAMPLE, self.out / "sample.glb", wait=3)
        self.assertTrue(error.exception.halt)
        self.assertNotIn("mock:confirm", self.events)

    async def test_dynamic_dialog(self):
        await self.mode("late-paid")
        with self.assertRaises(StudioError) as error:
            await download_asset(self.ctx, "cn", SAMPLE, self.out / "sample.glb", wait=5)
        self.assertTrue(error.exception.halt)
        self.assertNotIn("mock:confirm", self.events)

    async def test_late_title(self):
        await self.mode("late-title")
        with self.assertRaises(StudioError):
            await download_asset(self.ctx, "cn", SAMPLE, self.out / "sample.glb", wait=5)
        self.assertNotIn("mock:confirm", self.events)

    async def test_late_format_change(self):
        await self.mode("late-format")
        with self.assertRaises(StudioError) as failure:
            await download_asset(self.ctx, "cn", SAMPLE, self.out / "sample.glb", wait=5, download_wait=1)
        self.assertTrue(failure.exception.halt)
        self.assertNotIn("mock:confirm", self.events)

    async def test_session_hydration_and_hidden_rows(self):
        await self.mode("hydrate hidden slow")
        items = await self.scan()
        self.assertEqual([x.id[-1] for x in items], list("123456"))

    async def test_previews_loaded_after_scrolling(self):
        await self.mode("lazy-images")
        items = await self.scan()
        self.assertEqual(len(items), 6)
        self.assertEqual([i.name for i in items if not i.thumbnail], [])

    async def test_return_for_missing_first_preview(self):
        await self.mode("return-preview")
        items = await self.scan()
        self.assertEqual(len(items), 6)
        self.assertTrue(items[0].thumbnail)
        self.assertEqual(await self.ctx.pages[0].locator("#scroller").evaluate("e => e.scrollTop"), 0)

    async def test_mismatched_name(self):
        await self.mode("wrong-title")
        with self.assertRaises(StudioError):
            await download_asset(self.ctx, "cn", SAMPLE, self.out / "sample.glb", wait=3)
        self.assertNotIn("mock:confirm", self.events)

    async def test_expired(self):
        await self.mode("expired")
        with self.assertRaises(StudioError) as error:
            await self.scan()
        self.assertTrue(error.exception.halt)
        self.assertNotIn("mock:open", self.events)

    async def test_bad_file(self):
        await self.mode("malformed")
        lib = Library(self.out)
        with self.assertRaises(LibraryError), lib.reserve(SAMPLE) as tmp:
            await download_asset(self.ctx, "cn", SAMPLE, tmp, wait=5, download_wait=3)
            lib.commit(SAMPLE, tmp)
        self.assertIsNone(lib.lookup(SAMPLE))
        self.assertFalse(list(self.out.glob("*.part")))

    async def test_no_resubmit_on_timeout(self):
        await self.mode("no-download")
        with self.assertRaises(BrowserTimeout):
            await download_asset(self.ctx, "cn", SAMPLE, self.out / "sample.glb",
                                 wait=4, download_wait=0.6)
        self.assertEqual(self.events.count("mock:confirm"), 1)
        self.assertEqual(self.ctx.pages, [])

    async def test_workflow_and_resume(self):
        """Drive exactly the requests emitted by the GUI against a persistent local profile."""
        profile = self.out / "browser"
        context = await self.pw.chromium.launch_persistent_context(
            profile, headless=True, accept_downloads=True, service_workers="block",
            channel=os.environ.get("TRIPO_TEST_CHANNEL") or None,
        )
        self.addAsyncCleanup(context.close)
        await context.route("**/*", lambda r: r.fulfill(content_type="text/html", body=DOCUMENT))
        events = []
        settings = Settings("cn", "auto", self.out / "models", "zh")
        jobs = Jobs(self.out, events.append)
        jobs.session.ctx = context
        jobs.session.key = ("cn", "auto")
        self.assertIsNotNone(context.browser)
        await jobs.run(Request("open", settings))
        await jobs.run(Request("scan", settings))
        self.assertEqual(len(jobs.assets), 6, events[-2:])
        batch = Request("export", settings, tuple(jobs.assets.values())[:2])
        await jobs.run(batch)
        await jobs.run(batch)
        self.assertIs(jobs.session.ctx, context)
        self.assertFalse([e for e in events if e.kind == "error"])
        self.assertEqual([e.state for e in events if e.kind == "result" and e.state != "running"],
                         ["saved", "saved", "skipped", "skipped"])
        self.assertEqual(len(list(settings.directory.glob("*.glb"))), 2)
        self.assertEqual(len(list(settings.directory.glob("Tripo-*.html"))), 2)
        await context.add_init_script("window.mockMode='expired'")
        await jobs.session.home.reload()
        await jobs.run(Request("scan", settings))
        self.assertEqual(jobs.assets, {})
        self.assertEqual([e.kind for e in events[-3:]], ["reset", "error", "done"])

    async def test_stop_mid_download(self):
        await self.mode("no-download")
        lib = Library(self.out)
        async def operation():
            with lib.reserve(SAMPLE) as tmp:
                await download_asset(self.ctx, "cn", SAMPLE, tmp, wait=6, download_wait=30)
                lib.commit(SAMPLE, tmp)
        task = asyncio.create_task(operation())
        for _ in range(200):
            if "mock:confirm" in self.events:
                break
            await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.events.count("mock:confirm"), 1)
        self.assertFalse(list(self.out.glob("*.part")))
        self.assertFalse(list(self.out.glob("*.glb")))
        self.assertEqual(self.ctx.pages, [])
