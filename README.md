# Tripo Batch Export

[简体中文](README.zh-CN.md)

Download your own models from Tripo Studio with their original workspace names. Pick models by thumbnail, search by name, and resume a batch without overwriting existing files.

This independent, community-built desktop tool automates the visible Studio export dialog. It is not affiliated with Tripo.

![Desktop app processing an example selection of eight models](docs/desktop-en.png)

*Example data. Screenshots use fictional models.*

## Quick start

1. Download the Windows x64 zip from [Releases](https://github.com/Qiulin-Huang/tripo-batch-export/releases/latest) and extract the entire folder. Keep the executable next to its `_internal` folder.
2. Run `TripoBatchExport.exe`. Select your Studio region. Sign in via **Open browser** in the separate Edge or Chrome profile.
3. Return to the desktop app, click **Scan workspace** and wait for the list to stop growing.
4. Select a few models. Choose an output folder and click **Export selected**. Start with two to check the settings and names.
5. Open the folder to see the GLBs, an offline gallery and the local manifest.

The portable app includes its own Python runtime and Playwright driver. It requires a desktop browser. The Windows build is unsigned. The release also includes a SHA-256 file for the zip.

## Selecting and exporting

- Choose the site that hosts your models, either [China](https://studio.tripo3d.com/workspace/generate) or [Global](https://studio.tripo3d.ai/workspace/generate). Complete authentication yourself. If prompted for verification, finish it in that window before scanning.
- Click a row or press Space to toggle it. Shift-click selects a range. Ctrl+F focuses search. **Select visible** includes all matching rows, even those below the fold. Changing filters keeps previous selections. The app asks before exporting hidden selections.
- Keep Studio on the workspace and let the app finish scrolling. Each screen gets a short wait for thumbnail loading. Models without previews are still selectable by name. Each export opens its own model tab and closes it afterward. Avoid operating that browser during the batch.
- **Stop** ends the local job. Already submitted server work may finish. Previously saved files remain. Re-scan and select the same items to resume at the file level. The **Failed** filter helps with retries.

## What is saved

| File | Contents |
| --- | --- |
| `007-Lamp.glb` | The original download bytes. Invalid filesystem characters are replaced. Duplicate names receive ` (2)`, ` (3)`, and so on. |
| `tripo-manifest.json` | Map from Studio model ID to the original title, local filename, byte size, triangle count, SHA-256 and conversion ID when available. |
| `Tripo-*.html` | Per-batch local gallery, including available thumbnails and status. No external resources. |
| `.tripo.lock` | Small local lock used to coordinate writers. Leave it in place. |

The exporter reads the names in **Workspace → Assets → My assets**. It checks the current model ID, the file name shown in the export dialog and the GLB format. The download event is matched to that tab. It never assigns names by timestamp, file order or the conversion ID inside the GLB.

Only a matching source ID and a structurally valid file with a matching checksum are skipped. If you edited a model in Studio without changing its ID, choose a fresh folder to export the new revision. Back up the manifest with the models. Without it, previous files are preserved and a new download may receive a suffix.

## Scope, privacy and limits

- Use only your own eligible models. The app uses Studio's normal export controls. It does not generate, publish, delete or rename online assets. It stops for recognized charge or upgrade prompts. Your plan, account limits and Studio terms still apply.
- The visible browser stores its session under the local app data folder. No API key, cookie import, private endpoint or external service is required. The exporter keeps preferences, profiles and reports locally. Keep your profile and export folder private. Sign out through Studio before sharing a computer.
- The default folder is `~/Downloads/Tripo`. Windows settings and dedicated profiles live in `%LOCALAPPDATA%\TripoBatchExport`. On macOS look under `~/Library/Application Support/TripoBatchExport`, on Linux under `$XDG_DATA_HOME/TripoBatchExport` (usually `~/.local/share/TripoBatchExport`).
- Version 1 supports Simplified Chinese and English Studio controls, current model cards linked from the generation workspace, and self-contained GLB 2.0 downloads. Other formats, collections, private API access, mesh repair and assigning names to previously downloaded anonymous files are outside this release. File checks validate the container and geometry references, not rendering quality.
- Very slow pages can stop adding items before the scan reaches the oldest models. Re-scan if you see fewer results than expected. A page load can be retried once. A submitted export is never automatically repeated. The batch stops after three consecutive errors. Check login, site, blocking dialogs and free disk space. If the interface changes, please open an issue with the UI language, browser version and a redacted description.

## Run from source

Use Python 3.10+ with Tk. Create and activate a virtual environment, then run the following from the repository root.

```sh
python -m pip install .
python -m tripo_batch --language en --site global
```

If neither Edge nor Chrome is installed, run `python -m playwright install chromium` and select Chromium. The source is cross-platform. Windows x64 with Edge is the tested desktop target. On other systems use a local filesystem that supports hard links.

## Test and build

The browser tests serve synthetic Studio pages locally. No credentials or real models are needed. We also verified a live scan, two sequential exports, name preservation and verified reuse in Edge on Windows x64 with the China site. The global site has only been tested with the offline fixture.

```sh
python -m playwright install chromium
python -m unittest discover -v
python -m tripo_batch --check
```

Set `TRIPO_TEST_CHANNEL=msedge` or `chrome` to run browser tests with an installed browser instead. The optional `--check` requires a graphical desktop. It checks Tk, browser startup, scrolling, two offline downloads and verified reuse in a temporary folder. A zero exit code means success.

For a Windows x64 build, use a clean Python 3.12 environment. Keep user files out of `build/` and `dist/` because the build replaces generated output.

```sh
python -m pip install -r requirements-build.txt
python tools/build_windows.py
```

## License

[MIT](LICENSE) covers the source of this tool. Model rights stay with their respective owners. The portable distribution includes third-party license notices.

Created by [Qiulin-Huang](https://github.com/Qiulin-Huang) with help from OpenAI Codex.
