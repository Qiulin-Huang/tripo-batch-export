"""Local storage for self-contained, binary glTF 2.0 model exports."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import struct
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterator
from uuid import UUID

from .models import Asset


class LibraryError(Exception):
    """A model or its destination could not be used safely."""


_DEVICES = re.compile(r"CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", re.I)
_MAX_STEM_BYTES = 180
_MAX_JSON_BYTES = 32 * 1024 * 1024


def _clip(text: str, limit: int) -> str:
    return text.encode("utf-8")[:limit].decode("utf-8", "ignore").rstrip(" .")


def safe_stem(name: str, fallback: str = "model") -> str:
    """Return one portable filename component, leaving room for a collision suffix."""
    for value in (name, fallback, "model"):
        value = unicodedata.normalize("NFC", value)
        value = "".join(
            "_" if c in r'<>:"/\|?*' or unicodedata.category(c) in {"Cc", "Cf", "Cs"} else c
            for c in value
        )
        value = re.sub(r"\s+", " ", value).strip().rstrip(" .")
        if value.lower().endswith(".glb"):
            value = value[:-4].rstrip(" .")
        value = value.lstrip(" .")
        if _DEVICES.fullmatch(value.partition(".")[0].rstrip()):
            value = "_" + value
        value = _clip(value, _MAX_STEM_BYTES)
        # Clipping can expose another extension at the new end of the name.
        while value.lower().endswith(".glb"):
            value = value[:-4].rstrip(" .")
        if value.strip("._ "):
            return value
    raise AssertionError("Missing default filename")


def _uuid(value: object) -> str:
    try:
        return str(UUID(value)) if isinstance(value, str) else ""
    except ValueError:
        return ""


def _export_id(doc: dict) -> str:
    """Conversion IDs are provenance only. They are not the Studio asset IDs."""
    extras = doc["asset"].get("extras")
    aigc = extras.get("AIGC") if isinstance(extras, dict) else None
    if isinstance(aigc, str):
        try:
            aigc = json.loads(aigc)
        except (ValueError, RecursionError):
            aigc = None
    if isinstance(aigc, dict):
        found = _uuid(aigc.get("ProduceID")) or _uuid(aigc.get("PropagateID"))
        if found:
            return found
    for key, prefix in (("nodes", "tripo_node_"), ("meshes", "tripo_mesh_")):
        for item in doc.get(key, []):
            name = item.get("name")
            if isinstance(name, str) and name.startswith(prefix):
                found = _uuid(name[len(prefix):])
                if found:
                    return found
    return ""


def _check(ok: object) -> None:
    if not ok:
        raise LibraryError("Invalid or incomplete GLB model.")


def _uint(value: object) -> int:
    if type(value) is not int or value < 0:
        raise LibraryError("Invalid GLB geometry reference.")
    return value


def _triangles(doc: dict, size: int) -> int | None:
    """Check geometry layout without decoding vertices, textures or compressed meshes."""
    views = doc["bufferViews"]
    accessors = doc["accessors"]
    _check(isinstance(views, list) and isinstance(accessors, list))
    for view in views:
        length = _uint(view["byteLength"])
        _check(_uint(view["buffer"]) == 0 and length > 0)
        _check(_uint(view.get("byteOffset", 0)) + length <= size)
    for image in doc.get("images", []):
        if "uri" in image:
            _check(image["uri"].startswith("data:image/"))
        else:
            _check(_uint(image["bufferView"]) < len(views))

    def count(index: int, kind: str, compressed: bool) -> int:
        accessor = accessors[_uint(index)]
        n = _uint(accessor["count"])
        _check(n > 0 and accessor["type"] == kind)
        component = _uint(accessor["componentType"])
        if kind == "SCALAR":
            _check(component in (5121, 5123, 5125))
        else:
            _check(component != 5125)
        width = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}[component]
        width *= 3 if kind == "VEC3" else 1
        if compressed and "bufferView" not in accessor:
            return n
        view = views[_uint(accessor["bufferView"])]
        stride = _uint(view.get("byteStride", width))
        end = _uint(accessor.get("byteOffset", 0)) + (n - 1) * stride + width
        _check(stride >= width and end <= view["byteLength"])
        return n

    meshes = doc["meshes"]
    _check(isinstance(meshes, list) and meshes)
    total = 0
    for mesh in meshes:
        primitives = mesh["primitives"]
        _check(isinstance(primitives, list) and primitives)
        for primitive in primitives:
            draco = primitive.get("extensions", {}).get("KHR_draco_mesh_compression")
            if draco is not None:
                _check(_uint(draco["bufferView"]) < len(views))
            n = count(primitive["attributes"]["POSITION"], "VEC3", draco is not None)
            if "indices" in primitive:
                n = count(primitive["indices"], "SCALAR", draco is not None)
            mode = _uint(primitive.get("mode", 4))
            _check(mode <= 6)
            if mode == 4:
                _check(n % 3 == 0)
                total += n // 3
            elif mode in (5, 6):
                _check(n >= 3)
                total += n - 2
    return total or None


def _plain_file(path: Path) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or _reparse_point(info):
        raise LibraryError("Only regular files are supported.")
    return info


def _reparse_point(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


@contextmanager
def _open_file(path: Path, *, lock: bool = False) -> Iterator[BinaryIO]:
    try:
        _plain_file(path)
    except FileNotFoundError:
        if not lock:
            raise
    flags = os.O_RDWR | os.O_CREAT if lock else os.O_RDONLY
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b" if lock else "rb") as stream:
        if not os.path.samestat(_plain_file(path), os.fstat(stream.fileno())):
            raise LibraryError("File changed while opening it.")
        yield stream


def inspect_glb(path: Path) -> dict:
    """Validate the GLB container and geometry references, and hash the complete file."""
    try:
        with _open_file(Path(path)) as stream:
            before = os.fstat(stream.fileno())
            magic, version, length = struct.unpack("<4sII", stream.read(12))
            _check(magic == b"glTF" and version == 2 and length == before.st_size)
            size, kind = struct.unpack("<I4s", stream.read(8))
            _check(kind == b"JSON" and 0 < size <= _MAX_JSON_BYTES and size % 4 == 0)
            _check(28 + size < length)
            doc = json.loads(stream.read(size).decode("utf-8"))
            _check(doc["asset"]["version"] == "2.0")
            size, kind = struct.unpack("<I4s", stream.read(8))
            _check(kind == b"BIN\x00" and size % 4 == 0 and stream.tell() + size == length)
            buffers = doc["buffers"]
            _check(len(buffers) == 1 and "uri" not in buffers[0])
            used = _uint(buffers[0]["byteLength"])
            _check(used > 0 and 0 <= size - used <= 3)
            if size > used:
                stream.seek(used, os.SEEK_CUR)
                _check(stream.read(size - used) == bytes(size - used))
            triangles = _triangles(doc, used)
            export_id = _export_id(doc)
            stream.seek(0)
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
            after = os.fstat(stream.fileno())
            _check(after.st_size == stream.tell() == length and after.st_mtime_ns == before.st_mtime_ns)
            return {
                "triangles": triangles, "bytes": length,
                "sha256": digest.hexdigest(), "export_id": export_id,
            }
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, RecursionError, struct.error) as exc:
        raise LibraryError("Invalid or incomplete GLB model.") from exc
    except OSError as exc:
        raise LibraryError("Cannot read the GLB file.") from exc


class Library:
    """Keep downloads and the manifest in a single user-selected folder."""

    def __init__(self, directory: Path):
        try:
            directory = Path(directory).expanduser()
            directory.mkdir(parents=True, exist_ok=True)
            self._identity = directory.lstat()
            if not stat.S_ISDIR(self._identity.st_mode) or _reparse_point(self._identity):
                raise LibraryError("Choose a folder that is not a link.")
            self.directory = directory.resolve(strict=True)
        except (OSError, ValueError, RuntimeError) as exc:
            raise LibraryError("Cannot open the destination folder.") from exc
        self.manifest = self.directory / "tripo-manifest.json"
        self._pending: dict[Path, str] = {}

    def _check_folder(self) -> None:
        if not os.path.samestat(self._identity, self.directory.lstat()):
            raise LibraryError("The destination folder changed.")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        # Never unlink this file. All processes must lock the same inode.
        self._check_folder()
        with _open_file(self.directory / ".tripo.lock", lock=True) as lock:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            yield  # Closing the descriptor releases the OS lock, also on exceptions.

    def _read_records(self) -> dict:
        try:
            with _open_file(self.manifest) as stream:
                doc = json.load(stream)
            if doc["version"] != 1 or not isinstance(doc["assets"], dict):
                raise ValueError
            return doc["assets"]
        except FileNotFoundError:
            return {}
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise LibraryError("Invalid tripo-manifest.json. Repair it or choose another folder.") from exc

    def _write_records(self, records: dict) -> None:
        fd, name = tempfile.mkstemp(dir=self.directory, prefix=".tripo-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump({"version": 1, "assets": records}, stream,
                          ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.manifest)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise

    def _verified(self, record: object) -> Path | None:
        if not isinstance(record, dict):
            return None
        filename = record.get("filename")
        if not isinstance(filename, str) or filename != safe_stem(filename) + ".glb":
            return None
        path = self.directory / filename
        try:
            if _plain_file(path).st_size != record.get("bytes"):
                return None
            if inspect_glb(path)["sha256"] == record.get("sha256"):
                return path
        except (OSError, LibraryError):
            pass  # A removed, replaced or corrupt model is not a cache hit.
        return None

    def lookup(self, asset: Asset) -> Path | None:
        """Return a known good file for this source only, even after a source rename."""
        try:
            with self._locked():
                record = self._read_records().get(asset.id)
            return self._verified(record)
        except OSError as exc:
            raise LibraryError("Cannot read the export library.") from exc

    @contextmanager
    def reserve(self, asset: Asset) -> Iterator[Path]:
        """Yield a unique download path. Call commit before leaving the context."""
        if not asset.id or _uuid(asset.id) != asset.id:
            raise LibraryError("Invalid source asset ID.")
        try:
            self._check_folder()
            fd, name = tempfile.mkstemp(dir=self.directory, prefix=".tripo-", suffix=".part")
            os.close(fd)
        except OSError as exc:
            raise LibraryError("Cannot create a download in the destination folder.") from exc
        path = Path(name)
        self._pending[path] = asset.id
        try:
            yield path
        finally:
            self._pending.pop(path, None)
            try:
                self._check_folder()
                path.unlink(missing_ok=True)
            except OSError as exc:
                raise LibraryError("Cannot remove the temporary download.") from exc

    def _publish(self, name: str, staged: Path) -> Path:
        stem = safe_stem(name)
        number = 1
        while True:
            suffix = "" if number == 1 else f" ({number})"
            path = self.directory / (_clip(stem, _MAX_STEM_BYTES - len(suffix)) + suffix + ".glb")
            try:
                if os.name == "nt":
                    os.rename(staged, path)  # Windows rename always refuses an existing target.
                else:
                    os.link(staged, path, follow_symlinks=False)
                return path
            except FileExistsError:
                number += 1

    def commit(self, asset: Asset, staged: Path) -> tuple[Path, dict]:
        """Publish validated bytes without clobbering existing files or losing other records."""
        if self._pending.get(staged) != asset.id:
            raise LibraryError("This download was not reserved for the selected asset.")
        try:
            self._check_folder()
            original = _plain_file(staged)
            if original.st_nlink != 1:
                raise LibraryError("The download must be an independent file.")
            info = inspect_glb(staged)
            with self._locked():
                records = self._read_records()
                old = records.get(asset.id)
                if isinstance(old, dict) and old.get("sha256") == info["sha256"]:
                    existing = self._verified(old)
                    if existing is not None:
                        return existing, info
                current = _plain_file(staged)
                if (not os.path.samestat(original, current) or current.st_nlink != 1
                        or original.st_mtime_ns != current.st_mtime_ns or current.st_size != info["bytes"]):
                    raise LibraryError("Download changed during validation.")
                path = self._publish(asset.name, staged)
                try:
                    if os.name != "nt":
                        staged.unlink()
                    records[asset.id] = {"source_name": asset.name, "filename": path.name, **info}
                    self._write_records(records)
                except BaseException:
                    if os.path.samestat(original, path.lstat()):
                        path.unlink()
                    raise
                return path, info
        except (OSError, ValueError) as exc:
            raise LibraryError("Cannot save the model or update tripo-manifest.json.") from exc
