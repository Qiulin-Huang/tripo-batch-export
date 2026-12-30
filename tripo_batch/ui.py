"""Tk desktop client. Only the controller and worker interact with Tripo."""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tkinter as tk
from collections import Counter
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, font, messagebox, ttk
from typing import Callable

from PIL import Image, ImageDraw, ImageTk

from .models import Asset, Event, Request, Settings
from .translations import TEXT


SITES = ("global", "cn")
BROWSERS = ("auto", "msedge", "chrome", "chromium")
FILTERS = ("all", "checked", "pending", "failed", "saved", "skipped", "running")
INK, MUTED, BLUE = "#182a42", "#516580", "#235dc6"
PAPER, BG, EDGE = "#ffffff", "#f5f7fb", "#d5deea"
ERROR = "#af3439"


def _cube(size: int, colors: tuple[str, str, str]) -> Image.Image:
    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.polygon([(2, 16), (32, 1), (62, 16), (32, 31)], fill=colors[0])
    draw.polygon([(2, 19), (31, 34), (31, 63), (2, 48)], fill=colors[1])
    draw.polygon([(33, 34), (62, 19), (62, 48), (33, 63)], fill=colors[2])
    return image.resize((size, size), Image.Resampling.LANCZOS)


class App:
    def __init__(
        self,
        root: tk.Tk,
        settings: Settings,
        submit: Callable[[Request], None],
        stop: Callable[[], None],
        close: Callable[[], None],
    ):
        self.root, self.settings = root, settings
        self._submit, self._stop, self._close = submit, stop, close
        self.assets: dict[str, Asset] = {}
        self.results: dict[str, Event] = {}
        self.checked: set[str] = set()
        self.visible: set[str] = set()
        self._anchor = ""
        self._busy = ""
        self._stopping = self._closing = self._error = False
        self._total = 0
        self._counts: Counter[str] = Counter()
        self._finished: set[str] = set()
        self._photos: dict[str, tuple] = {}
        self._thumbnail_job = self._search_job = None
        self._static = {}
        self._scale = max(1.0, root.winfo_fpixels("1i") / 96)
        self._style()
        self._build()
        self._translate()
        root.protocol("WM_DELETE_WINDOW", self._quit)
        root.bind("<Control-f>", self._focus_search)
        if sys.platform == "darwin":
            root.bind("<Command-f>", self._focus_search)
        w = min(self._px(1050), root.winfo_screenwidth() - self._px(40))
        h = min(self._px(708), root.winfo_screenheight() - self._px(94))
        root.minsize(min(self._px(895), w), min(self._px(520), h))
        root.geometry(f"{w}x{h}")

    def _px(self, value: int) -> int:
        return round(value * self._scale)

    def _t(self, key: str, **values) -> str:
        return TEXT[key][self.settings.language == "zh"].format(**values)

    def _style(self):
        p = self._px
        style = ttk.Style(self.root)
        style.theme_use("clam")
        family = font.nametofont("TkDefaultFont").actual("family")
        normal, bold = (family, 10), (family, 10, "bold")
        style.configure(".", background=BG, foreground=INK, font=normal)
        style.configure("Panel.TFrame", background=PAPER)
        style.configure("Panel.TLabel", background=PAPER)
        style.configure("Title.TLabel", font=(family, 15, "bold"), background=PAPER)
        style.configure("Bold.TLabel", font=bold)
        style.configure("Hint.TLabel", foreground=MUTED)
        style.configure("Empty.TLabel", font=(family, 13, "bold"), background=PAPER)
        style.configure("TButton", width=0, padding=(p(11), p(6)), background=PAPER,
                        bordercolor=EDGE, lightcolor=PAPER, darkcolor=PAPER, relief="flat")
        style.map("TButton", foreground=[("disabled", "#8493a9")],
                  background=[("disabled", BG), ("pressed", "#d9e7ff"), ("active", "#ebf2ff")],
                  bordercolor=[("focus", BLUE), ("active", BLUE)])
        style.configure("Primary.TButton", font=bold, padding=(p(18), p(7)))
        for option in ("background", "bordercolor", "lightcolor", "darkcolor"):
            style.map("Primary.TButton", **{option: [
                ("disabled", "#cad6e6"), ("pressed", "#153c84"), ("active", "#184da9"), ("!disabled", BLUE)
            ]})
        style.map("Primary.TButton", foreground=[("disabled", MUTED), ("!disabled", PAPER)])
        for field in ("TCombobox", "TEntry"):
            style.configure(field, padding=(p(7), p(6)), bordercolor=EDGE, arrowcolor=MUTED,
                            fieldbackground=PAPER, background=PAPER, lightcolor=PAPER, darkcolor=PAPER)
            style.map(field, fieldbackground=[("readonly", PAPER)], bordercolor=[("focus", BLUE)],
                      selectbackground=[("!focus", PAPER)], selectforeground=[("!focus", INK)])
        self._row_height = p(49)
        style.configure("Treeview", font=normal, background=PAPER, fieldbackground=PAPER,
                        rowheight=self._row_height, bordercolor=EDGE, lightcolor=PAPER, darkcolor=PAPER)
        style.map("Treeview", background=[("selected", "#e1edff")],
                  foreground=[("selected", "#173f85")])
        # No expansion handle on this flat list. Each row has one checkbox / preview image.
        style.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.image", {"side": "left", "sticky": ""}),
            ("Treeitem.text", {"side": "left", "sticky": "nswe"}),
        ]})])
        style.configure("Treeview.Heading", font=bold, foreground=MUTED, padding=(p(7), p(7)),
                        background="#eef3f9", bordercolor=EDGE, relief="flat")
        style.configure("Horizontal.TProgressbar", background=BLUE, borderwidth=0, troughcolor=EDGE,
                        lightcolor=BLUE, darkcolor=BLUE, bordercolor=EDGE)

    def _label(self, parent, key, style="TLabel"):
        label = ttk.Label(parent, style=style)
        self._static[label] = key
        return label

    def _button(self, parent, key, command, style="TButton"):
        button = ttk.Button(parent, command=command, style=style)
        self._static[button] = key
        return button

    def _build(self):
        p = self._px
        margin = p(22)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        header = ttk.Frame(self.root, style="Panel.TFrame", padding=(margin, p(14)))
        header.grid(row=0, column=0, sticky="ew")
        self._logo = ImageTk.PhotoImage(_cube(p(32), ("#62cee6", "#367bf2", "#224baf")), master=self.root)
        self.root.iconphoto(True, self._logo)
        ttk.Label(header, image=self._logo, style="Panel.TLabel").pack(side="left", padx=(0, p(10)))
        self._label(header, "title", "Title.TLabel").pack(side="left")
        self.language = ttk.Combobox(header, width=9, state="readonly", values=("English", "简体中文"))
        self.language.pack(side="right", padx=(p(20), 0))
        self.language.bind("<<ComboboxSelected>>", self._change_language)
        self.browser = ttk.Combobox(header, width=15, state="readonly")
        self.site = ttk.Combobox(header, width=15, state="readonly")
        for box, key in ((self.browser, "browser"), (self.site, "site")):
            box.pack(side="right")
            self._label(header, key, "Panel.TLabel").pack(side="right", padx=(p(18), p(7)))
            box.bind("<<ComboboxSelected>>", self._change_source)
            # A stray scroll over the toolbar must not switch accounts and clear the list.
            box.bind("<MouseWheel>", lambda _e: "break")
            if self.root.tk.call("tk", "windowingsystem") == "x11":
                box.bind("<Button-4>", lambda _e: "break")
                box.bind("<Button-5>", lambda _e: "break")

        body = ttk.Frame(self.root, padding=(margin, p(14), margin, p(14)))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        actions = ttk.Frame(body)
        actions.grid(row=0, column=0, sticky="ew")
        self.open_button = self._button(actions, "open", lambda: self._start("open"))
        self.scan_button = self._button(actions, "scan", lambda: self._start("scan"))
        self.open_button.pack(side="left", padx=(0, p(8)))
        self.scan_button.pack(side="left")
        self._label(actions, "login_hint", "Hint.TLabel").pack(side="left", padx=(p(16), 0))

        tools = ttk.Frame(body)
        tools.grid(row=1, column=0, sticky="ew", pady=(p(19), p(9)))
        self.model_count = ttk.Label(tools, style="Bold.TLabel")
        self.model_count.pack(side="left")
        self.clear_button = self._button(tools, "clear", lambda: self._bulk_check(False))
        self.select_button = self._button(tools, "select", lambda: self._bulk_check(True))
        self.clear_button.pack(side="right", padx=(p(7), 0))
        self.select_button.pack(side="right")
        self.filter = ttk.Combobox(tools, width=12, state="readonly")
        self.filter.pack(side="right", padx=(p(8), p(14)))
        self.filter.bind("<<ComboboxSelected>>", self._filter)
        self.query = tk.StringVar(self.root)
        self.search = ttk.Entry(tools, width=22, textvariable=self.query)
        self.search.pack(side="right")
        self.query.trace_add("write", self._search_changed)
        self.search.bind("<Escape>", lambda e: self.query.set(""))
        self.search.bind("<Return>", self._filter)
        self._label(tools, "search", "Hint.TLabel").pack(side="right", padx=(0, p(7)))

        table = ttk.Frame(body)
        table.grid(row=2, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("state", "detail"), selectmode="none", height=4)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.scroll = ttk.Scrollbar(table, command=self.tree.yview, orient="vertical")
        self.scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=self._scrolled)
        self.tree.column("#0", width=p(385), minwidth=p(205))
        self.tree.column("state", width=p(124), minwidth=p(92), stretch=False)
        self.tree.column("detail", width=p(280), minwidth=p(130))
        self.tree.tag_configure("failed", foreground=ERROR)
        self.tree.tag_configure("saved", foreground="#15735a")
        self.tree.tag_configure("running", foreground=BLUE)
        self._placeholder = self._preview(None)
        self.tree.bind("<Button-1>", self._row_click)
        self.tree.bind("<space>", self._toggle)
        self.tree.bind("<Return>", self._details)
        self.tree.bind("<Button-3>", self._details)
        self.tree.bind("<Control-a>", lambda _e: self._bulk_check(True))
        if sys.platform == "darwin":
            self.tree.bind("<Command-a>", lambda _e: self._bulk_check(True))
            self.tree.bind("<Button-2>", self._details)
        self.empty = ttk.Frame(self.tree, style="Panel.TFrame")
        self.empty_title = ttk.Label(self.empty, style="Empty.TLabel")
        self.empty_title.pack(pady=(0, p(6)))
        self.empty_hint = ttk.Label(self.empty, style="Panel.TLabel", foreground=MUTED)
        self.empty_hint.pack()

        output = ttk.Frame(body)
        output.grid(row=3, column=0, sticky="ew", pady=(p(14), 0))
        self._label(output, "destination").pack(side="left", padx=(0, p(10)))
        self.directory = tk.StringVar(self.root, str(self.settings.directory))
        self.path = ttk.Entry(output, textvariable=self.directory, state="readonly")
        self.path.pack(side="left", fill="x", expand=True)
        self.choose_button = self._button(output, "choose", self._choose_folder)
        self.choose_button.pack(side="left", padx=p(8))
        self._button(output, "open_folder", self._open_folder).pack(side="left")

        track = ttk.Frame(self.root, height=p(8))
        track.grid(row=2, column=0, sticky="ew")
        self.progress = ttk.Progressbar(track, mode="determinate", maximum=1)
        self.progress.place(relwidth=1, relheight=1)
        footer = ttk.Frame(self.root, style="Panel.TFrame", padding=(margin, p(13)))
        footer.grid(row=3, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.status = ttk.Label(footer, style="Panel.TLabel", width=1, font="TkHeadingFont")
        self.status.grid(row=0, column=0, sticky="ew")
        self.status.bind("<Configure>", lambda e: self.status.configure(wraplength=max(180, e.width - 5)))
        self.summary = ttk.Label(footer, style="Panel.TLabel", width=1, foreground=MUTED)
        self.summary.grid(row=1, column=0, sticky="ew", pady=(p(4), 0))
        self.selection = ttk.Label(footer, style="Panel.TLabel", foreground=MUTED)
        self.selection.grid(row=0, column=1, rowspan=2, padx=p(16))
        self.stop_button = self._button(footer, "stop", self._request_stop)
        self.stop_button.grid(row=0, column=2, rowspan=2, padx=(0, p(8)))
        self.export_button = self._button(footer, "export", lambda: self._start("export"), "Primary.TButton")
        self.export_button.grid(row=0, column=3, rowspan=2)

    def _translate(self):
        self.root.title(self._t("title"))
        self.language.current(int(self.settings.language == "zh"))
        for widget, key in self._static.items():
            widget.configure(text=self._t(key))
        for box, labels, index in (
            (self.site, SITES, SITES.index(self.settings.site)),
            (self.browser, BROWSERS, BROWSERS.index(self.settings.browser)),
            (self.filter, FILTERS, max(self.filter.current(), 0)),
        ):
            box.configure(values=[self._t(label) for label in labels])
            box.current(index)
        for column, key in (("#0", "name"), ("state", "state"), ("detail", "detail")):
            self.tree.heading(column, text=self._t(key), anchor="w")
        for key in self.assets:
            self._render_result(key)
        self._message(self._t("ready"))
        self._refresh()

    def _change_language(self, _event):
        self.settings = replace(self.settings, language=("en", "zh")[self.language.current()])
        self._translate()

    def _change_source(self, _event):
        new = replace(self.settings, site=SITES[self.site.current()], browser=BROWSERS[self.browser.current()])
        if self.settings != new:
            self.settings = new
            self._reset()
            self._message(self._t("ready"))

    def _choose_folder(self):
        folder = filedialog.askdirectory(parent=self.root, initialdir=self.settings.directory,
                                         title=self._t("folder_title"))
        if folder:
            self.settings = replace(self.settings, directory=Path(folder))
            self.directory.set(folder)
            self.path.xview_moveto(1)

    def _open_folder(self):
        path = self.settings.directory
        try:
            path.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(path)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
        except OSError as exc:
            messagebox.showerror(self._t("folder_error"), str(exc), parent=self.root)

    def _preview(self, data: bytes | None):
        """Use ttk's selected image state so checking thousands of rows is a single call."""
        p = self._px
        size = p(36)
        base = Image.new("RGBA", (p(82), size))
        icon = _cube(p(22), ("#d4dfed", "#afc0d4", "#93a8c0"))
        if data:
            try:
                with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as src:
                    if src.width * src.height <= 16_000_000:
                        src.thumbnail((size, size), Image.Resampling.LANCZOS)
                        icon = src.convert("RGBA")
            except (OSError, ValueError, Image.DecompressionBombError):
                pass
        base.alpha_composite(icon, (p(35) + (size - icon.width) // 2, (size - icon.height) // 2))
        photos = []
        for checked in (False, True):
            mark = Image.new("RGBA", (64, 64))
            draw = ImageDraw.Draw(mark)
            draw.rounded_rectangle((2, 2, 61, 61), 12, fill=BLUE if checked else PAPER,
                                   outline=BLUE if checked else "#8296b1", width=5)
            if checked:
                draw.line([(15, 32), (26, 43), (49, 19)], fill=PAPER, width=7, joint="curve")
            row = base.copy()
            row.alpha_composite(mark.resize((p(16), p(16)), Image.Resampling.LANCZOS), (p(10), p(10)))
            photos.append(ImageTk.PhotoImage(row, master=self.root))
        return photos[0], "selected", photos[1]

    def _scrolled(self, first, last):
        self.scroll.set(first, last)
        self._schedule_thumbnails()

    def _schedule_thumbnails(self):
        if self._thumbnail_job is None:
            self._thumbnail_job = self.root.after_idle(self._load_thumbnails)

    def _load_thumbnails(self):
        """Keep Tk pixels only for the viewport. The original bytes live on the assets."""
        self._thumbnail_job = None
        height = self.tree.winfo_height()
        viewport = {self.tree.identify_row(y) for y in range(0, height, self._row_height // 2)}
        viewport.add(self.tree.identify_row(height - 2))
        for key in self._photos.keys() - viewport:
            self.tree.item(key, image=self._placeholder)
            del self._photos[key]
        for key in viewport - self._photos.keys():
            if key in self.assets and self.assets[key].thumbnail:
                self._photos[key] = self._preview(self.assets[key].thumbnail)
                self.tree.item(key, image=self._photos[key])

    def _focus_search(self, _event):
        self.search.focus_set()
        self.search.selection_range(0, "end")
        return "break"

    def _search_changed(self, *_):
        if self._search_job:
            self.root.after_cancel(self._search_job)
        self._search_job = self.root.after(100, self._filter)

    def _state(self, key):
        return self.results[key].state if key in self.results else "pending"

    def _matches(self, asset, query, mode):
        return (not query or query in asset.name.casefold()) and (
            mode == "all" or (mode == "checked" and asset.id in self.checked) or mode == self._state(asset.id)
        )

    def _filter(self, event=None):
        restart = event is not None or self._search_job is not None
        if self._search_job:
            self.root.after_cancel(self._search_job)
            self._search_job = None
        query = self.query.get().strip().casefold()
        mode = FILTERS[self.filter.current()]
        rows = [a.id for a in self.assets.values() if self._matches(a, query, mode)]
        self.visible = set(rows)
        self.tree.set_children("", *rows)
        if restart:
            self.tree.yview_moveto(0)
        if rows and self.tree.focus() not in self.visible:
            self.tree.focus(rows[0])
        self._schedule_thumbnails()
        self._refresh()

    def _row_click(self, event):
        key = self.tree.identify_row(event.y)
        if key:
            self.tree.focus_set()
            self.tree.focus(key)
            return self._toggle(event)

    def _toggle(self, event):
        key = self.tree.focus()
        if key in self.visible:
            if event.state & 1 and self._anchor in self.visible:
                rows = self.tree.get_children()
                start, end = sorted((rows.index(self._anchor), rows.index(key)))
                self._check(rows[start:end + 1], self._anchor in self.checked)
            else:
                self._anchor = key
                self._check((key,), key not in self.checked)
        return "break"

    def _bulk_check(self, value):
        if self._search_job:
            self._filter()
        self._check(self.visible, value)
        return "break"

    def _check(self, keys, value):
        if self._busy == "export":
            return
        if value:
            self.checked.update(keys)
            self.tree.selection_add(*keys)
        else:
            self.checked.difference_update(keys)
            self.tree.selection_remove(*keys)
        if FILTERS[self.filter.current()] == "checked":
            self._filter()
        else:
            self._refresh()

    def _details(self, event):
        key = self.tree.focus() if event.keysym == "Return" else self.tree.identify_row(event.y)
        if key in self.visible:
            result = self.results.get(key)
            lines = [self.assets[key].name, self._t(self._state(key))]
            if result:
                lines.extend([result.message, result.path])
            messagebox.showinfo(self._t("detail"), "\n\n".join(filter(None, lines)), parent=self.root)
        return "break"

    def _reset(self):
        if self.assets:
            self.tree.delete(*self.assets)
        self.assets.clear()
        self.results.clear()
        self._photos.clear()
        self.checked.clear()
        self.visible.clear()
        self._anchor = ""
        self.query.set("")
        self.filter.current(0)
        self._clear_counts()
        self._filter()

    def _add(self, asset: Asset):
        key = asset.id
        if not key:
            return
        previous = self.assets.get(key)
        self.assets[key] = asset
        matches = self._matches(asset, self.query.get().strip().casefold(), FILTERS[self.filter.current()])
        if previous is None:
            self.tree.insert("", "end", iid=key, text=asset.name, image=self._placeholder,
                             values=(self._t("pending"), ""))
            if matches:
                self.visible.add(key)
                if len(self.visible) == 1:
                    self.tree.focus(key)
            else:
                self.tree.detach(key)
        else:
            self.tree.item(key, text=asset.name)
            if previous.thumbnail != asset.thumbnail:
                self.tree.item(key, image=self._placeholder)
                self._photos.pop(key, None)
            if matches != (key in self.visible):
                self._filter()
        self._schedule_thumbnails()
        self._refresh()

    def _render_result(self, key):
        result = self.results.get(key)
        state = self._state(key)
        detail = ""
        if result:
            detail = result.message or Path(result.path).name
        self.tree.item(key, values=(self._t(state), detail), tags=(state,))

    def _result(self, event: Event):
        key = event.asset.id
        if key not in self.assets:
            return
        self.results[key] = event
        self._render_result(key)
        if event.state != "running" and key not in self._finished:
            self._finished.add(key)
            self._counts[event.state] += 1
            self.progress.configure(value=len(self._finished))
        if event.state in ("saved", "skipped"):
            self.checked.discard(key)
            self.tree.selection_remove(key)
        if self.filter.current() != 0:
            mode = FILTERS[self.filter.current()]
            matches = self._matches(self.assets[key], self.query.get().strip().casefold(), mode)
            if key in self.visible and not matches:
                self.visible.remove(key)
                self.tree.detach(key)
            elif key not in self.visible and matches:
                self._filter()
                return
        self._refresh()

    def _clear_counts(self):
        self._total = 0
        self._finished.clear()
        self._counts.clear()
        self.progress.configure(value=0)

    def _message(self, text, error=False):
        self._error = error
        # A status may contain a long, user-defined model title. Keep controls visible.
        text = " ".join(text.splitlines())
        if len(text) > 180:
            text = text[:179] + "…"
        self.status.configure(text=text, foreground=ERROR if error else INK)

    def _refresh(self):
        count = len(self.visible)
        total = len(self.assets)
        self.model_count.configure(text=self._t("models", n=total if count == total else f"{count}/{total}"))
        hidden = len(self.checked - self.visible)
        text = self._t("selected", n=len(self.checked))
        if hidden:
            text += self._t("hidden", n=hidden)
        self.selection.configure(text=text, foreground="#985618" if hidden else MUTED)
        if count:
            self.empty.place_forget()
        else:
            title = "no_match" if total else "searching" if self._busy == "scan" else "empty"
            self.empty_title.configure(text=self._t(title))
            self.empty_hint.configure(text=self._t("reset_hint" if total else "empty_hint"))
            self.empty.place(relx=.5, rely=.55, anchor="center")
        if self._total:
            self.summary.configure(text=self._t(
                "summary", done=len(self._finished), total=self._total, saved=self._counts["saved"],
                skipped=self._counts["skipped"], failed=self._counts["failed"]
            ))
        else:
            self.summary.configure(text=self._t("shortcuts"))
        idle = not self._busy and not self._closing
        self.open_button.configure(style="Primary.TButton" if not total and idle else "TButton")
        for widget in (self.site, self.browser, self.language, self.open_button, self.scan_button, self.choose_button):
            widget.state(["!disabled" if idle else "disabled"])
        selectable = self._busy != "export" and not self._closing
        for widget, enabled in (
            (self.select_button, selectable and not self.visible.issubset(self.checked)),
            (self.clear_button, selectable and not self.checked.isdisjoint(self.visible)),
            (self.export_button, idle and self.checked),
            (self.stop_button, self._busy and not self._stopping and not self._closing),
        ):
            widget.state(["!disabled" if enabled else "disabled"])

    def _start(self, kind: str):
        if self._busy or self._closing:
            return
        selected = ()
        if kind == "export":
            if not self.checked:
                return
            self._filter()
            hidden = len(self.checked - self.visible)
            if hidden and not messagebox.askokcancel(
                self._t("export"), self._t("hidden_confirm", total=len(self.checked), hidden=hidden),
                parent=self.root, default="cancel",
            ):
                return
            selected = tuple(asset for key, asset in self.assets.items() if key in self.checked)
        self._busy = kind
        self._clear_counts()
        self._total = len(selected)
        self.progress.configure(mode="determinate" if selected else "indeterminate", maximum=self._total or 100)
        if not selected:
            self.progress.start(20)
        self._message(self._t({"open": "opening", "scan": "searching", "export": "exporting"}[kind]))
        self._refresh()
        try:
            self._submit(Request(kind=kind, settings=self.settings, assets=selected))
        except Exception as exc:
            self._message(str(exc), error=True)
            self._done("")

    def _done(self, message):
        self.progress.stop()
        self.progress.configure(mode="determinate", value=len(self._finished))
        self._busy = ""
        self._stopping = False
        for key in [key for key, val in self.results.items() if val.state == "running"]:
            del self.results[key]
            self._render_result(key)
        if not self._error:
            self._message(message or self._t("ready"))
        self._filter()

    def _request_stop(self):
        if self._busy and not self._stopping:
            self._stopping = True
            self._message(self._t("stopping"))
            self._refresh()
            self._stop()

    def _quit(self):
        if not self._closing:
            self._closing = True
            self._refresh()
            self._close()

    def on_event(self, event: Event):
        """Consume a worker event on the Tk thread."""
        if event.kind == "reset":
            self._reset()
        elif event.kind == "asset" and event.asset:
            self._add(event.asset)
        elif event.kind == "result" and event.asset:
            self._result(event)
        elif event.kind == "status" and not self._stopping:
            self._message(event.message)
        elif event.kind == "error":
            self._message(event.message, error=True)
        elif event.kind == "done":
            self._done(event.message)
