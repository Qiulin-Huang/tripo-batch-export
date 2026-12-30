"""Offline checks for the public GitHub Pages site, served under a project path."""

from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unittest
from urllib.parse import urldefrag, urljoin
from xml.etree import ElementTree

from PIL import Image

DOCS = Path(__file__).resolve().parents[1] / "docs"
ROOT = "https://qiulin-huang.github.io/tripo-batch-export/"
REPO = "https://github.com/Qiulin-Huang/tripo-batch-export"


class Page(HTMLParser):
    def __init__(self, file):
        super().__init__()
        self.tags = []
        self.schema = ""
        self.in_schema = False
        self.feed(file.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self.in_schema = tag == "script" and dict(attrs).get("type") == "application/ld+json"

    def handle_data(self, data):
        if self.in_schema:
            self.schema += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_schema = False

    def matching(self, tag, **filters):
        return [a for t, a in self.tags
                if t == tag and all(a.get(k) == v for k, v in filters.items())]

    def one(self, tag, **filters):
        match, = self.matching(tag, **filters)
        return match


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {
            ROOT + file.relative_to(DOCS).as_posix().removesuffix("index.html"): Page(file)
            for file in DOCS.rglob("index.html")
        }

    def test_index_coverage(self):
        sitemap = ElementTree.parse(DOCS / "sitemap.xml")
        urls = [loc.text for loc in sitemap.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertCountEqual(urls, self.pages)
        text = (DOCS / "llms.txt").read_text(encoding="utf-8")
        self.assertIn(f"({REPO})", text)
        for url in self.pages:
            self.assertIn(f"({url})", text)

    def test_local_links_and_fragments(self):
        for url, page in self.pages.items():
            for _, attrs in page.tags:
                href = attrs.get("href") or attrs.get("src")
                if not href:
                    continue
                with self.subTest(source=url, link=href):
                    dest, fragment = urldefrag(urljoin(url, href))
                    if not dest.startswith(ROOT):
                        self.assertTrue(href.startswith("https://"))
                        self.assertFalse(dest.startswith("https://qiulin-huang.github.io/"))
                    elif dest in self.pages:
                        if fragment:
                            ids = [a.get("id") for _, a in self.pages[dest].tags]
                            self.assertEqual(ids.count(fragment), 1)
                    else:
                        self.assertTrue((DOCS / dest.removeprefix(ROOT)).is_file())

    def test_languages_and_metadata(self):
        for url, page in self.pages.items():
            with self.subTest(url=url):
                page.one("h1")
                self.assertNotIn("noindex", page.one("meta", name="robots")["content"])
                self.assertEqual(page.one("link", rel="canonical")["href"], url)
                self.assertEqual(page.one("meta", property="og:url")["content"], url)
                lang = page.one("html")["lang"]
                targets = {a["hreflang"]: a["href"] for a in page.matching("link", rel="alternate")}
                self.assertEqual(set(targets), {"en", "zh-CN", "x-default"})
                self.assertEqual(targets["x-default"], targets["en"])
                self.assertEqual(targets[lang], url)
                for language in ("en", "zh-CN"):
                    other = self.pages[targets[language]]
                    self.assertEqual(other.one("html")["lang"], language)
                    self.assertEqual(other.one("link", hreflang=lang)["href"], url)
                schema = json.loads(page.schema)
                self.assertEqual(schema["url"], url)
                self.assertEqual(schema["inLanguage"], lang)
                self.assertEqual(schema["description"], page.one("meta", name="description")["content"])
                code = schema.get("mainEntity") or schema.get("about")
                self.assertEqual(code["codeRepository"], REPO)
                self.assertTrue(page.matching("a", href=REPO))

    def test_preview_sizes_and_download_targets(self):
        downloads = set()
        for url, page in self.pages.items():
            with self.subTest(url=url):
                meta = lambda key: page.one("meta", property="og:image" + key)["content"]
                self.assertTrue(meta("").startswith(ROOT))
                with Image.open(DOCS / meta("").removeprefix(ROOT)) as image:
                    self.assertEqual(image.size, (int(meta(":width")), int(meta(":height"))))
                urls = [a["href"] for a in page.matching("a") if "/releases/download/" in a["href"]]
                self.assertTrue(urls)
                downloads.update(urls)
        self.assertEqual(len(downloads), 1)
        self.assertRegex(downloads.pop(), re.escape(REPO) + r"/releases/download/(v[0-9.]+)/TripoBatchExport-\1-windows-x64\.zip$")
