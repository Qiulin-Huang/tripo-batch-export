"""Self-contained offline receipts. No signed links, remote images or scripts."""
from __future__ import annotations

from base64 import b64encode
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

from .models import Event


def write_index(folder: Path, results: list[Event], language: str) -> Path:
    """Use exclusive creation so user files and previous reports always survive."""
    now = datetime.now()
    label = "模型导出清单" if language == "zh" else "Model exports"
    labels = {
        "saved": "已保存" if language == "zh" else "Saved",
        "failed": "失败" if language == "zh" else "Failed",
        "skipped": "已存在" if language == "zh" else "Existing",
    }
    rows = []
    for result in results:
        a = result.asset
        if a is None:
            continue
        visual = ""
        if a.thumbnail:
            encoded = b64encode(a.thumbnail).decode("ascii")
            visual = f'<img width="76" height="76" alt="" src="data:image/jpeg;base64,{encoded}">'
        target = escape(result.message)
        if result.path:
            fn = Path(result.path).name
            target = f'<a href="./{quote(fn, safe="")}" download>{escape(fn)}</a>'
        rows.append(
            f'<tr><td>{visual}</td><td><bdi>{escape(a.name)}</bdi><br>'
            f'<small>{escape(a.id)}</small></td><td>{labels[result.state]}</td><td>{target}</td></tr>'
        )
    report = f"""<!doctype html>
<html lang="{('zh-CN' if language == 'zh' else 'en')}"><meta charset=utf-8>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'">
<title>{label}</title><style>
body{{max-width:960px;margin:3vw auto;padding:0 1rem;font:15px/1.55 system-ui,sans-serif;color:#172941}}
h1{{font-size:1.5rem;margin-bottom:2px}}table{{width:100%;border-collapse:collapse;margin-top:1rem}}
td{{border-top:1px solid #d2dee4;padding:.6rem;overflow-wrap:anywhere}}
td:nth-child(3){{white-space:nowrap}}img{{object-fit:contain;vertical-align:middle;border-radius:10px}}
a{{color:#006a72}}small{{color:#5a6980}}@media(max-width:540px){{td:first-child,small{{display:none}}}}
</style><h1>{label}</h1>Tripo Batch Export · {now:%Y-%m-%d %H:%M}
<table><tbody>{''.join(rows)}</tbody></table></html>"""
    path = folder / f"Tripo-{now:%Y%m%d-%H%M%S-%f}.html"
    with path.open("x", encoding="utf-8") as out:
        out.write(report)
    return path
