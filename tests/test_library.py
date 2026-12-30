"""Use tiny generated models and temporary folders only."""

from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from tripo_batch.library import Library, LibraryError, inspect_glb, safe_stem
from tripo_batch.models import Asset


SOURCE = Asset("10000000-0000-4000-8000-000000000001", "Sample",
               "https://example.invalid/?key=private", b"private-image")
SECOND = replace(SOURCE, id="10000000-0000-4000-8000-000000000002")
EXPORT_ID = "20000000-0000-4000-8000-000000000001"
GEOMETRY = struct.pack("<9f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 2)


def model_json() -> dict:
    return {
        "asset": {"version": "2.0", "extras": {"AIGC": json.dumps({"ProduceID": EXPORT_ID})}},
        "buffers": [{"byteLength": len(GEOMETRY)}],
        "bufferViews": [{"buffer": 0, "byteLength": 36},
                        {"buffer": 0, "byteLength": 6, "byteOffset": 36}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                       "min": [0, 0, 0], "max": [1, 1, 0]},
                      {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }


def make_glb(doc: dict | None = None, geometry: bytes = GEOMETRY) -> bytes:
    raw = json.dumps(model_json() if doc is None else doc).encode()
    raw += b" " * (-len(raw) % 4)
    geometry += b"\0" * (-len(geometry) % 4)
    chunks = (struct.pack("<I4s", len(raw), b"JSON") + raw
              + struct.pack("<I4s", len(geometry), b"BIN\0") + geometry)
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def save(library: Library, source: Asset = SOURCE, data: bytes | None = None) -> Path:
    with library.reserve(source) as path:
        path.write_bytes(make_glb() if data is None else data)
        return library.commit(source, path)[0]


class FilenameTests(unittest.TestCase):
    def test_portable_stems(self):
        self.assertEqual("模型 🚀", safe_stem("  模型  🚀.GLB  "))
        self.assertEqual("Café", safe_stem("Cafe\u0301"))
        self.assertEqual("custom", safe_stem("...", "custom"))
        self.assertEqual("model", safe_stem(".glb", "***"))
        self.assertEqual("sample", safe_stem("sample. "))
        self.assertEqual("sample", safe_stem("sample.glb..."))
        self.assertEqual("a" * 176, safe_stem("a" * 176 + ".glbClipped"))
        for length in range(175, 181):
            self.assertEqual("a" * length, safe_stem("a" * length + ".glb"))
        for name in ("CON", "con.txt", "lpt1.glb", "aux", "NUL", "Com³", "prn .txt", "CONOUT$"):
            with self.subTest(name=name):
                self.assertTrue(safe_stem(name).startswith("_"))
        cleaned = safe_stem('../a\x00:b|c"d<e>f\\g*h?i\u202ej')
        self.assertNotRegex(cleaned, r'[/\\<>:"|?*\x00\u202e]')
        self.assertFalse(cleaned.startswith("."))
        self.assertLessEqual(len(safe_stem("模型🌲" * 500).encode()), 180)


class FolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.directory = self.root / "models"
        self.library = Library(self.directory)

    def records(self):
        return json.loads(self.library.manifest.read_text(encoding="utf-8"))["assets"]

    def test_inspection_and_metadata_fallbacks(self):
        path = self.directory / "sample.glb"
        data = make_glb()
        path.write_bytes(data)
        self.assertEqual(inspect_glb(path), {
            "bytes": len(data), "triangles": 1,
            "sha256": hashlib.sha256(data).hexdigest(), "export_id": EXPORT_ID,
        })
        doc = model_json()
        doc["asset"]["extras"]["AIGC"] = {"PropagateID": EXPORT_ID}
        path.write_bytes(make_glb(doc))
        self.assertEqual(inspect_glb(path)["export_id"], EXPORT_ID)
        doc["asset"]["extras"]["AIGC"] = "broken metadata"
        path.write_bytes(make_glb(doc))
        self.assertEqual(inspect_glb(path)["export_id"], "")
        for section, prefix in (("nodes", "tripo_node_"), ("meshes", "tripo_mesh_")):
            doc[section][0]["name"] = prefix + EXPORT_ID
            path.write_bytes(make_glb(doc))
            self.assertEqual(inspect_glb(path)["export_id"], EXPORT_ID)
            del doc[section][0]["name"]

    def test_primitive_modes_and_nonindexed_counts(self):
        doc = model_json()
        primitives = doc["meshes"][0]["primitives"]
        for mode in (4, 5, 6):
            primitives.append({"attributes": {"POSITION": 0}, "mode": mode})
        path = save(self.library, data=make_glb(doc))
        self.assertEqual(inspect_glb(path)["triangles"], 4)
        doc["meshes"][0]["primitives"] = [{"attributes": {"POSITION": 0}, "mode": 0}]
        path.write_bytes(make_glb(doc))
        self.assertIsNone(inspect_glb(path)["triangles"])

    def test_corrupt_containers_are_not_published(self):
        good = make_glb()
        bad = (b"", b"<html>authentication required</html>", good[:-4], good + b"extra",
               b"fake" + good[4:], good[:4] + struct.pack("<I", 1) + good[8:],
               good.replace(b"JSON", b"FAKE"), good.replace(b"BIN\0", b"FAKE"),
               good[:20] + b"\xff" + good[21:], good[:-1] + b"x",
               make_glb({}), make_glb(geometry=b"\0" * 12))
        for index, data in enumerate(bad):
            with self.subTest(index=index), self.assertRaises(LibraryError):
                save(self.library, data=data)
        self.assertFalse(list(self.directory.iterdir()))

    def test_invalid_geometry_is_rejected(self):
        for section, key, value in (
            ("buffers", "uri", "https://example.invalid/remote.bin"),
            ("bufferViews", "byteLength", 9999),
            ("bufferViews", "byteStride", 2),
            ("accessors", "bufferView", -1),
            ("accessors", "count", True),
            ("accessors", "count", 9999),
            ("accessors", "type", "SCALAR"),
            ("meshes", "primitives", []),
        ):
            doc = model_json()
            doc[section][0][key] = value
            with self.subTest(section=section, key=key), self.assertRaises(LibraryError):
                save(self.library, data=make_glb(doc))

    def test_external_texture_references_are_rejected(self):
        doc = model_json()
        for uri in ("../missing.png", "https://example.invalid/texture.png"):
            doc["images"] = [{"uri": uri}]
            with self.subTest(uri=uri), self.assertRaises(LibraryError):
                save(self.library, data=make_glb(doc))

    def test_round_trip_has_no_credentials_or_absolute_paths(self):
        self.assertIsNone(self.library.lookup(SOURCE))
        output = save(self.library)
        self.assertEqual(output.name, "Sample.glb")
        self.assertEqual(output.read_bytes(), make_glb())
        reopened = Library(self.directory)
        self.assertEqual(reopened.lookup(replace(SOURCE, name="Changed")), output)
        self.assertIsNone(reopened.lookup(replace(SOURCE, id=EXPORT_ID)))
        self.assertEqual(save(reopened), output)
        self.assertEqual(list(self.directory.glob("*.glb")), [output])
        self.assertEqual(self.records(), {
            SOURCE.id: {"source_name": SOURCE.name, "filename": output.name, **inspect_glb(output)}
        })
        manifest = self.library.manifest.read_text(encoding="utf-8")
        for token in ("private", "https", self.root.name):
            self.assertNotIn(token, manifest)

    def test_original_name_survives_filesystem_collisions(self):
        a, b = replace(SOURCE, name="01/圆灯"), replace(SECOND, name="01:圆灯")
        self.assertEqual(save(self.library, a).name, "01_圆灯.glb")
        self.assertEqual(save(self.library, b).name, "01_圆灯 (2).glb")
        self.assertEqual(self.records()[a.id]["source_name"], a.name)
        self.assertEqual(self.records()[b.id]["source_name"], b.name)

    def test_modified_same_size_and_missing_files_are_not_reused(self):
        first = save(self.library)
        original = first.read_bytes()
        changed = make_glb(geometry=b"\x01" + GEOMETRY[1:])
        self.assertEqual(len(original), len(changed))
        first.write_bytes(changed)
        self.assertIsNone(self.library.lookup(SOURCE))
        replacement = save(self.library)
        self.assertNotEqual(first, replacement)
        self.assertEqual(first.read_bytes(), changed)
        replacement.unlink()
        self.assertIsNone(self.library.lookup(SOURCE))
        self.assertEqual(save(self.library), replacement)

    def test_collision_and_new_export_keep_earlier_versions(self):
        external = self.directory / "Sample.glb"
        external.write_bytes(b"existing user file")
        first = save(self.library)
        second = save(self.library, SECOND)
        new_data = make_glb(geometry=b"\x01" + GEOMETRY[1:])
        latest = save(self.library, SOURCE, new_data)
        self.assertEqual(len({external, first, second, latest}), 4)
        self.assertEqual(external.read_bytes(), b"existing user file")
        self.assertEqual(first.read_bytes(), make_glb())
        self.assertEqual(self.library.lookup(SOURCE), latest)
        self.assertEqual(self.library.lookup(SECOND), second)

    def test_unicode_and_long_names_still_resolve_after_collisions(self):
        folder = self.directory / ("a" * 100) / ("b" * 60)
        library = Library(folder)
        for source in (SOURCE, SECOND):
            path = save(library, replace(source, name="模型🚀" * 300))
            self.assertEqual(library.lookup(source), path)
            self.assertTrue(path.name.startswith("模型🚀"))
            self.assertLessEqual(len(path.name.encode()), 255)

    def test_reservations_are_scoped_and_clean_on_error(self):
        other = Library(self.directory)
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            with self.library.reserve(SOURCE) as first, other.reserve(SOURCE) as second:
                self.assertNotEqual(first, second)
                first.write_bytes(make_glb())
                with self.assertRaises(LibraryError):
                    other.commit(SOURCE, first)
                with self.assertRaises(LibraryError):
                    self.library.commit(SECOND, first)
                raise RuntimeError("cancelled")
        self.assertFalse(list(self.directory.iterdir()))
        with self.assertRaises(LibraryError):
            save(self.library, replace(SOURCE, id="../../invalid"))

    def test_bad_manifest_is_preserved(self):
        self.library.manifest.write_bytes(b"{")
        with self.assertRaises(LibraryError):
            save(self.library)
        self.assertEqual(self.library.manifest.read_bytes(), b"{")
        self.assertFalse(list(self.directory.glob("*.glb")))

    def test_manifest_traversal_rejected_even_with_valid_checksum(self):
        external = self.root / "external.glb"
        external.write_bytes(make_glb())
        for name in ("../external.glb", "..\\external.glb", str(external), "file:stream.glb"):
            record = {"filename": name, **inspect_glb(external)}
            self.library.manifest.write_text(
                json.dumps({"version": 1, "assets": {SOURCE.id: record}}), encoding="utf-8")
            with self.subTest(name=name):
                self.assertIsNone(self.library.lookup(SOURCE))
        self.assertEqual(save(self.library).parent, self.directory)
        self.assertEqual(external.read_bytes(), make_glb())

    def test_links_are_not_followed(self):
        external = self.root / "external.glb"
        external.write_bytes(make_glb())
        original = save(self.library)
        original.unlink()
        try:
            original.symlink_to(external)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Windows restricts file symlinks. Still test a genuine NTFS directory
            # junction at both the destination root and a recorded filename.
            import _winapi
            target = self.root / "target"
            target.mkdir()
            _winapi.CreateJunction(str(target), str(original))
            try:
                with self.assertRaises(LibraryError):
                    Library(original)
                self.assertIsNone(self.library.lookup(SOURCE))
                self.assertNotEqual(save(self.library), original)
            finally:
                original.rmdir()
            return
        self.assertIsNone(self.library.lookup(SOURCE))
        self.assertNotEqual(save(self.library), original)
        with self.library.reserve(SECOND) as staged:
            staged.unlink()
            staged.symlink_to(external)
            with self.assertRaises(LibraryError):
                self.library.commit(SECOND, staged)
        self.library.manifest.unlink()
        self.library.manifest.symlink_to(external)
        with self.assertRaises(LibraryError):
            save(self.library)
        self.assertEqual(external.read_bytes(), make_glb())

    def test_staged_hard_link_cannot_publish_an_external_file(self):
        external = self.root / "external.glb"
        external.write_bytes(make_glb())
        with self.library.reserve(SOURCE) as staged:
            staged.unlink()
            staged.hardlink_to(external)
            with self.assertRaises(LibraryError):
                self.library.commit(SOURCE, staged)
        self.assertEqual(external.read_bytes(), make_glb())
        self.assertFalse(list(self.directory.iterdir()))

    def test_failed_manifest_replacement_rolls_back_new_model_only(self):
        first = save(self.library)
        old = self.library.manifest.read_bytes()
        with patch("tripo_batch.library.os.replace", side_effect=OSError("no space")):
            with self.assertRaises(LibraryError):
                save(self.library, SECOND)
        self.assertEqual(self.library.manifest.read_bytes(), old)
        self.assertEqual(list(self.directory.glob("*.glb")), [first])
        self.assertFalse(list(self.directory.glob(".tripo-*")))

    def test_simultaneous_writers_recheck_under_lock(self):
        for pair in ((SOURCE, SECOND), (SOURCE, SOURCE)):
            library = Library(self.root / pair[1].id)
            barrier = Barrier(2)

            def write(source):
                instance = Library(library.directory)
                with instance.reserve(source) as path:
                    path.write_bytes(make_glb())
                    barrier.wait(timeout=10)
                    return instance.commit(source, path)[0]

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(write, pair))
            self.assertEqual(len(set(results)), len(set(pair)))
            self.assertEqual([library.lookup(item) for item in pair], results)
            self.assertEqual(set(library.directory.glob("*.glb")), set(results))


if __name__ == "__main__":
    unittest.main()
