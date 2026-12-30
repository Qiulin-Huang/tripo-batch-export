import json
import tempfile
import unittest
from pathlib import Path

from tripo_batch.config import SITES, read_settings, save_settings
from tripo_batch.models import Asset, Event, Settings
from tripo_batch.report import write_index
from tripo_batch.rules import COST, from_studio, model_asset, same_title

UID = "11111111-2222-4333-8444-555555555555"
ROUTE = "/workspace/generate/low-poly-lamp-" + UID


class Rules(unittest.TestCase):
    def test_identification(self):
        a = model_asset("cn", ROUTE + "?transient=1#more", " 01-星形灯 ")
        self.assertEqual(a, Asset(UID, "01-星形灯", SITES["cn"] + ROUTE))
        self.assertEqual(model_asset("global", "/workspace/generate/" + UID, "lamp").id, UID)
        self.assertTrue(same_title("Café", "Cafe\u0301.glb"))
        self.assertFalse(same_title("A", "a"))
        self.assertFalse(same_title("011-paper", "012-paper"))
        self.assertFalse(same_title(" ", ".glb"))

    def test_untrusted_links(self):
        for bad in ("https://other.invalid", "http://studio.tripo3d.com",
                    "//studio.tripo3d.com.evil.invalid", "//studio.tripo3d.com@other.invalid",
                    "https://studio.tripo3d.ai", "//bad.invalid\\", "//bad.invalid\n"):
            self.assertIsNone(model_asset("cn", bad + ROUTE, "lamp"))
        for bad in ("/assets/", ROUTE + "/edit", "/workspace/generate/no-id"):
            self.assertIsNone(model_asset("cn", bad, "lamp"))
        self.assertIsNone(model_asset("cn", ROUTE, ""))
        self.assertTrue(from_studio("cn", "blob:https://studio.tripo3d.com/x"))
        self.assertTrue(from_studio("global", "https://studio.cdn.tripo3d.ai/model"))
        for bad in ("https://nottripo3d.com", "https://tripo3d.com@other.invalid",
                    "https://other.invalid@studio.tripo3d.com", "file:///foo.glb",
                    "https://studio.tripo3d.com:4000", "blob:null/123"):
            self.assertFalse(from_studio("cn", bad))

    def test_cost_prompts(self):
        for text in ("消耗 20 积分", "Upgrade", "5 credits", "$1.00", "订阅专享"):
            self.assertTrue(COST.search(text))
        self.assertFalse(COST.search("文件名 格式 GLB 大小 底部中心轴点 发送至 导出"))

    def test_report_no_remote_state(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            a = Asset(UID, "<script>alert('example')</script>", "https://example.invalid/secret")
            event = Event("result", asset=a, state="saved", path=str(path / "?#test.glb"))
            report = write_index(path, [event], "zh")
            body = report.read_text(encoding="utf-8")
            self.assertIn("&lt;script&gt;", body)
            self.assertIn("%3F%23test.glb", body)
            for bad in ("secret", "<script>", str(path)):
                self.assertNotIn(bad, body)

    def test_settings(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            original = Settings("cn", "msedge", base / "下载", "zh")
            save_settings(base, original)
            self.assertEqual(read_settings(base), original)
            cfg = base / "config.json"
            for invalid in ("not json", json.dumps({"site": [], "browser": "../../p", "directory": 3})):
                cfg.write_text(invalid)
                self.assertIn(read_settings(base).site, SITES)
                self.assertEqual(read_settings(base).browser, "auto")
