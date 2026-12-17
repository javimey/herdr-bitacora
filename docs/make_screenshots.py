#!/usr/bin/env python3
"""Render README screenshots from docs/demo.json (a made-up session) with rich.

    python3 docs/make_screenshots.py      -> docs/popup.svg, docs/panel.svg
"""
import contextlib, io, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["FORCE_COLOR"] = "1"

import bitacora  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.text import Text  # noqa: E402


def svg(ansi, cols, title, out):
    con = Console(record=True, width=cols, force_terminal=True, color_system="256", file=io.StringIO())
    con.print(Text.from_ansi(ansi.rstrip("\n")))
    con.save_svg(os.path.join(HERE, out), title=title)


r = bitacora.normalize(json.load(open(os.path.join(HERE, "demo.json"))))

# popup: the full branch tree
os.environ["COLUMNS"] = "86"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bitacora.render_tty(r)
svg(buf.getvalue(), 86, "bitacora — Ctrl+B a", "popup.svg")

# panel: flat view; the line that just changed is late in its glow (the real fade lasts ~1 s)
os.environ["COLUMNS"] = "54"
now = time.time()
r["_at"] = now
act = next(t for t in r["threads"] if t["status"] == "active")
fx = {("i", act["title"], "Conversion dashboard"): (now - 0.95, "open")}
lines = bitacora.flat_lines(r, fx, now)
foot = bitacora.c("90", "  bitácora · updated just now · Ctrl+B A closes")
svg("\n".join(lines + ["", foot]), 54, "bitacora — Ctrl+B Shift+A", "panel.svg")
print("wrote docs/popup.svg docs/panel.svg")
