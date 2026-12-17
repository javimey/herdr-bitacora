"""Render one or more session recaps as a single self-contained HTML page."""
import html, json, time

ICON = {"done": "✔", "open": "○", "dropped": "✖", "blocked": "⏸", "active": "▶"}


def ago(ts):
    if not ts:
        return ""
    d = time.time() - ts
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    return f"{int(d // 86400)} d ago"


def tree(r):
    kids = {}
    for t in r["threads"]:
        kids.setdefault(t.get("parent"), []).append(t)

    def node(t):
        e = html.escape
        items = "".join(
            f'<li class="it {i["status"]}"><span class="ic">{ICON[i["status"]]}</span>{e(i["text"])}</li>'
            for i in t["items"])
        fork = f'<div class="fork">↳ {e(t["forked_because"])}</div>' if t.get("forked_because") else ""
        sub = "".join(node(k) for k in kids.get(t["id"], []))
        return (f'<div class="th {t["status"]}"><div class="tt"><span class="dot"></span>{e(t["title"])}'
                f'<span class="st">{t["status"]}</span></div>{fork}<ul>{items}</ul>'
                f'{f"<div class=sub>{sub}</div>" if sub else ""}</div>')

    return "".join(node(t) for t in kids.get(None, []))


def card(r):
    e = html.escape
    items = [i for t in r["threads"] for i in t["items"]]
    n = lambda s: sum(i["status"] == s for i in items)
    meta = " · ".join(x for x in [r.get("pane", ""), r.get("cwd", ""), ago(r.get("updated"))] if x)
    return f'''<article class="card" data-open="{n('open') + n('blocked')}" data-t="{r.get('updated', 0)}">
<header><div><h2>{e(r["title"])}</h2><div class="meta">{e(meta)}</div></div>
<div class="counts"><b class="open">{n('open')} open</b><b class="blocked">{n('blocked')} blocked</b><b class="done">{n('done')} done</b></div></header>
<p class="one">{e(r["one_liner"])}</p>
<div class="left"><span>▶ Left off</span>{e(r["left_off"])}</div>
<div class="next"><span>→ Say next</span><q>{e(r["next"])}</q><button onclick="navigator.clipboard.writeText(this.previousElementSibling.textContent);this.textContent='copied'">copy</button></div>
<details{" open" if len(r.get("_all", [])) < 2 else ""}><summary>Branches ({len(r["threads"])})</summary><div class="tree">{tree(r)}</div></details>
</article>'''


CSS = """
:root{--bg:#0f1115;--card:#171a21;--line:#2a2f3a;--fg:#e6e8ee;--mut:#8a91a0;
--done:#4cc38a;--open:#f0b429;--dropped:#5c6370;--blocked:#c678dd;--active:#4fb6ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 ui-sans-serif,system-ui,sans-serif}
.top{padding:22px 28px 8px;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
.top h1{font-size:20px;margin:0}.top .mut{color:var(--mut)}
.top select{background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:4px 8px}
.legend{display:flex;gap:14px;color:var(--mut);font-size:12px}.legend i{font-style:normal}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(440px,1fr));gap:16px;padding:12px 28px 40px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
header{display:flex;justify-content:space-between;gap:10px}
h2{font-size:16px;margin:0 0 2px}.meta{color:var(--mut);font-size:12px;font-family:ui-monospace,monospace}
.counts{display:flex;flex-direction:column;align-items:flex-end;gap:1px;font-size:11px;white-space:nowrap}
.counts b{font-weight:600}.counts .open{color:var(--open)}.counts .blocked{color:var(--blocked)}.counts .done{color:var(--done)}
.one{color:var(--mut);margin:8px 0 10px}
.left,.next{border-radius:8px;padding:8px 10px;margin:6px 0;display:flex;gap:8px;align-items:baseline}
.left{background:#122233}.left span{color:var(--active);font-weight:600;white-space:nowrap}
.next{background:#1c1a12}.next span{color:var(--open);font-weight:600;white-space:nowrap}
.next q{flex:1;quotes:none}.next button{background:none;border:1px solid var(--line);color:var(--mut);border-radius:5px;cursor:pointer;font-size:11px}
details summary{cursor:pointer;color:var(--mut);margin:10px 0 4px;font-size:12px}
.tree{padding-left:4px}
.th{position:relative;padding-left:18px;margin:8px 0}
.sub{border-left:2px solid var(--line);margin-left:2px;padding-left:6px}
.sub>.th::before{content:"";position:absolute;left:-8px;top:10px;width:18px;border-top:2px solid var(--line)}
.tt{font-weight:600;display:flex;align-items:center;gap:8px}
.dot{width:10px;height:10px;border-radius:50%;position:absolute;left:0;top:5px;background:var(--c)}
.st{font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--c);border:1px solid var(--c);border-radius:4px;padding:0 4px}
.th.done{--c:var(--done)}.th.open{--c:var(--open)}.th.dropped{--c:var(--dropped)}.th.blocked{--c:var(--blocked)}
.th.active{--c:var(--active)}.th.active>.tt .dot{box-shadow:0 0 0 4px #4fb6ff33}
.th.dropped>.tt{color:var(--mut);text-decoration:line-through}
.fork{color:var(--mut);font-size:12px;font-style:italic}
ul{list-style:none;margin:4px 0 0;padding:0}
.it{display:flex;gap:7px;font-size:13px;padding:1px 0}.ic{width:14px;text-align:center}
.it.done .ic{color:var(--done)}.it.open .ic{color:var(--open)}.it.blocked .ic{color:var(--blocked)}
.it.dropped{color:var(--dropped);text-decoration:line-through}.it.open{color:#fff}
"""

JS = """
const m=document.querySelector('main'),s=document.querySelector('select');
s.onchange=()=>{const c=[...m.children];c.sort((a,b)=>s.value=='open'?b.dataset.open-a.dataset.open:b.dataset.t-a.dataset.t);c.forEach(x=>m.append(x))};
s.onchange();
"""


def write(recaps, path):
    for r in recaps:
        r["_all"] = recaps
    cards = "".join(card(r) for r in recaps)
    for r in recaps:
        del r["_all"]
    opens = sum(i["status"] in ("open", "blocked") for r in recaps for t in r["threads"] for i in t["items"])
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Where were we?</title><meta name="claude:search" content="A board of open coding-agent sessions, each summarised as a branch tree of topics marked done, open, blocked or dropped. Each card shows where the session left off and a suggested next prompt to copy. Like a git branch graph for conversations."><style>{CSS}</style></head><body>
<div class="top"><h1>Where were we?</h1><span class="mut">{len(recaps)} sessions · {opens} loose ends</span>
<label class="mut">sort <select><option value="open">most loose ends</option><option value="t">most recent</option></select></label>
<div class="legend"><i style="color:var(--done)">✔ done</i><i style="color:var(--open)">○ open</i><i style="color:var(--blocked)">⏸ blocked</i><i style="color:var(--dropped)">✖ dropped</i><i style="color:var(--active)">▶ where it ended</i></div></div>
<main>{cards}</main><script>{JS}</script></body></html>"""
    open(path, "w", encoding="utf-8").write(page)
