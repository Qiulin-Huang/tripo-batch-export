"""Build an unsigned Windows x64 portable distribution, including dependency notices."""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tripo_batch import __version__  # noqa: E402
from tripo_batch.ui import _cube  # noqa: E402

APP = "TripoBatchExport"


def copy_notices(folder: Path) -> None:
    notices = folder / "licenses"
    notices.mkdir(exist_ok=True)
    for name in ("greenlet", "pillow", "playwright", "pyee", "typing_extensions"):
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        for member in dist.files or ():
            if ".dist-info" in str(member) and member.name.lower().startswith(("license", "notice")):
                shutil.copyfile(dist.locate_file(member), notices / f"{name}-{member.name}")
    base = Path(sys.base_prefix)
    candidates = {
        "Python.txt": base / "LICENSE.txt",
        "Tcl.txt": base / "tcl/tcl8.6/license.terms",
        "Tk.txt": base / "tcl/tk8.6/license.terms",
    }
    for dest, source in candidates.items():
        if source.is_file():
            shutil.copyfile(source, notices / dest)
    # The bundled Playwright driver contains separate licenses for Node.js and JS packages.
    driver = folder / "_internal/playwright/driver"
    for file in ("node.exe", "package/cli.js", "package/LICENSE", "LICENSE"):
        if not (driver / file).is_file():
            raise RuntimeError(f"Missing Playwright file: {file}")


def build() -> None:
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("Build this target with 64-bit Python on Windows.")
    temp = ROOT / "build"
    temp.mkdir(exist_ok=True)
    icon = temp / "cube.ico"
    _cube(128, ("#62cee6", "#367bf2", "#224baf")).save(icon, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128)])
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--noupx", "--windowed", "--onedir", "--name", APP, "--icon", str(icon),
        "--add-data", str(ROOT / "tripo_batch" / "offline.html") + ";tripo_batch",
        "--specpath", str(temp), "--workpath", str(temp / "cache"),
        "--distpath", str(ROOT / "dist"), str(ROOT / "launch.py"),
    ]
    subprocess.run(cmd, cwd=ROOT, check=True)
    folder = ROOT / "dist" / APP
    copy_notices(folder)
    for name in ("LICENSE", "README.md", "README.zh-CN.md"):
        shutil.copyfile(ROOT / name, folder / name)
    (folder / "docs").mkdir(exist_ok=True)
    for name in ("desktop-en.png", "desktop-zh.png"):
        shutil.copyfile(ROOT / "docs" / name, folder / "docs" / name)
    # Keep the command ASCII, even when launched on a non-Chinese Windows installation.
    (folder / "启动中文版.cmd").write_bytes(
        b'@echo off\r\nstart "" "%~dp0TripoBatchExport.exe" --site cn --language zh\r\n'
    )
    artifact = ROOT / "dist" / f"{APP}-v{__version__}-windows-x64.zip"
    with ZipFile(artifact, "w", compression=ZIP_DEFLATED, compresslevel=7) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(folder.parent))
    checksum = hashlib.sha256(artifact.read_bytes()).hexdigest()
    artifact.with_suffix(".zip.sha256").write_text(
        f"{checksum}  {artifact.name}\n", encoding="ascii", newline="\n"
    )
    print(artifact.name, checksum)


if __name__ == "__main__":
    build()
