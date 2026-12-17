#!/usr/bin/env python3
"""recap — "where were we?" for a Claude Code session.

Reads a session transcript, asks Haiku for a branch tree of what was done,
left open or dropped, and prints it in the terminal (or as HTML).

  recap.py                 # the focused Herdr pane's session
  recap.py <session-id>    # any session
  recap.py --pane w3:p4    # a given Herdr pane
  recap.py --html out.html # also write an HTML view
  recap.py --fresh         # full re-read instead of an incremental update

Watching: the first recap of a session is a full read. After that the session is
"watched": a Claude Code Stop hook (recap.py --hook) adds the new turns to the
tree in the background, so the popup opens instantly.
"""
import argparse, glob, json, os, re, subprocess, sys, textwrap, time

# ~/.claude-personal holds sessions started with CLAUDE_CONFIG_DIR=~/.claude-personal (Mac alias claude-me)
PROJECTS_DIRS = [os.path.expanduser(p) for p in ("~/.claude/projects", "~/.claude-personal/projects")]
CACHE = os.path.expanduser("~/.cache/session-recap")
MAX_CHARS = 140_000
MIN_GAP = 90  # seconds between background updates of one session
# non-interactive shells (ssh, Herdr popups) often lack ~/.local/bin in PATH
os.environ["PATH"] = os.pathsep.join([os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin", ""]) + os.environ.get("PATH", "")

PROMPT = """You are reading a condensed transcript of a working session between a user and a coding agent.
The user left it days ago and needs to remember where it stood in ten seconds.

Split the session into THREADS (topics). A thread forks from another when the conversation
jumps to a new topic. Give every thread a status and list its items, each a few words (max ~10).

Statuses:
- done: finished and confirmed
- open: started or promised, not finished (the user may have jumped away)
- dropped: abandoned or decided against
- blocked: waiting on the user or something external
- active: the thread the session ended on

Reply with ONLY this JSON, no prose, no code fences:
{
  "title": "3-6 words",
  "one_liner": "one sentence: what this session is about",
  "threads": [
    {"id": "t1", "parent": null, "forked_because": "few words, or null",
     "title": "few words", "status": "done|open|dropped|blocked|active",
     "items": [{"text": "few words", "status": "done|open|dropped|blocked"}]}
  ],
  "left_off": "one short sentence, max 20 words, third person (the user / the agent): the exact last point",
  "next": "one short sentence, max 20 words: the most useful thing to say to the agent to resume"
}
Threads in chronological order. Keep items to the facts that matter; at most 6 per thread.

TRANSCRIPT:
"""


UPDATE_PROMPT = """You keep a recap of a working session between a user and a coding agent, as JSON.
Below is the CURRENT RECAP, then the NEW PART of the session since it was written.
Return the updated recap in the same JSON shape: tick items that are now done, add new items,
add a new thread (with parent and forked_because) when the conversation jumped to a new topic,
mark threads dropped when abandoned, move "active" to the thread the session is now on
(exactly one thread is active, usually the last), and rewrite left_off and next as one
short sentence each, max 20 words. Keep existing ids. Keep items a few words, at most 6 per thread.
Reply with ONLY the JSON, no prose, no code fences.

CURRENT RECAP:
"""


def find_transcript(session_id):
    hits = [h for d in PROJECTS_DIRS for h in glob.glob(f"{d}/*/{session_id}*.jsonl")]
    if not hits:
        sys.exit(f"no transcript for session {session_id}")
    return max(hits, key=os.path.getsize)


def herdr_session(pane=None):
    out = subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True).stdout
    agents = json.loads(out)["result"]["agents"]
    for a in agents:
        if (pane and a["pane_id"] == pane) or (not pane and a.get("focused")):
            return a["agent_session"]["value"], a.get("terminal_title_stripped", "")
    sys.exit("no matching Herdr agent pane")


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content if b.get("type") == "text")


def condense(path, start=0):
    """Condense the transcript from byte offset `start`. Returns (text, end_offset)."""
    lines, tools = [], []

    def flush_tools():
        if tools:
            lines.append("  [tools] " + "; ".join(tools[:8]) + (" …" if len(tools) > 8 else ""))
            tools.clear()

    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    cut = data.rfind(b"\n") + 1  # ignore a half-written last line
    end = start + cut
    for raw in data[:cut].decode("utf-8", "replace").splitlines():
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        if r.get("isSidechain") or r.get("isMeta"):
            continue
        msg = r.get("message") or {}
        ts = (r.get("timestamp") or "")[:16].replace("T", " ")
        if r.get("type") == "user":
            t = text_of(msg.get("content", "")).strip()
            if not t or t.startswith("<local-command") or t.startswith("<command-name>/clear"):
                continue
            t = re.sub(r"<system-reminder>.*?</system-reminder>", "", t, flags=re.S).strip()
            if not t:
                continue
            flush_tools()
            lines.append(f"\n[{ts}] USER: {t[:1500]}")
        elif r.get("type") == "assistant":
            for b in msg.get("content", []):
                if b.get("type") == "text" and b["text"].strip():
                    flush_tools()
                    lines.append(f"  AGENT: {b['text'].strip()[:700]}")
                elif b.get("type") == "tool_use":
                    inp = b.get("input", {})
                    hint = inp.get("description") or inp.get("file_path") or inp.get("query") or ""
                    tools.append(f"{b['name']}({str(hint)[:60]})" if hint else b["name"])
    flush_tools()
    out = "\n".join(lines)
    if len(out) > MAX_CHARS:  # keep the start and, above all, the end
        out = out[: MAX_CHARS // 4] + "\n\n[… middle of session omitted …]\n\n" + out[-3 * MAX_CHARS // 4 :]
    return out, end


SYNONYMS = {"paused": "blocked", "waiting": "blocked", "on_hold": "blocked", "pending": "open",
            "in_progress": "open", "in progress": "open", "todo": "open", "started": "open",
            "completed": "done", "complete": "done", "finished": "done", "resolved": "done",
            "abandoned": "dropped", "cancelled": "dropped", "canceled": "dropped", "current": "active"}


def normalize(r):
    """Haiku sometimes invents statuses ("paused"…): map them onto the five we draw."""
    def fix(s, allowed):
        s = str(s or "open").strip().lower()
        s = SYNONYMS.get(s, s)
        return s if s in allowed else "open"
    for t in r.get("threads", []):
        t["status"] = fix(t.get("status"), ICON)
        t.setdefault("title", "?")
        t["items"] = [i for i in t.get("items", []) if isinstance(i, dict)]
        for i in t["items"]:
            i["status"] = fix(i.get("status"), ("done", "open", "dropped", "blocked"))
            i.setdefault("text", "?")
    r.setdefault("threads", [])
    act = [t for t in r["threads"] if t["status"] == "active"]
    for t in act[:-1]:  # only the latest active thread keeps the ▶
        t["status"] = "open"
    for k in ("title", "one_liner", "left_off", "next"):
        r.setdefault(k, "")
    return r


def ask_haiku(prompt):
    res = subprocess.run(
        ["claude", "-p", "--model", "haiku", "--output-format", "text",
         "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands"],
        input=prompt, capture_output=True, text=True,
    )
    raw = res.stdout.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        sys.exit(f"Haiku gave no JSON:\n{raw[:500]}\n{res.stderr[:500]}")
    return normalize(json.loads(m.group(0)))


ICON = {"done": "✔", "open": "○", "dropped": "✖", "blocked": "⏸", "active": "▶"}
COLOR = {"done": "32", "open": "33", "dropped": "90", "blocked": "35", "active": "36;1"}


def c(code, s):
    return f"\033[{code}m{s}\033[0m" if sys.stdout.isatty() or os.environ.get("FORCE_COLOR") else s


def render_tty(r):
    import shutil
    w = min(shutil.get_terminal_size((100, 40)).columns, 110)
    print(c("1", f"\n  {r['title']}"))
    print(c("90", textwrap.fill(r["one_liner"], w - 4, initial_indent="  ", subsequent_indent="  ")))
    kids = {}
    for t in r["threads"]:
        kids.setdefault(t.get("parent"), []).append(t)

    def walk(t, prefix, last):
        st = t["status"]
        branch = "" if t.get("parent") is None else ("└─ " if last else "├─ ")
        print(prefix.rstrip() if t.get("parent") else "")
        print(f"{prefix}{branch}{c(COLOR[st], ICON[st] + ' ' + t['title'])}  {c('90', st)}")
        if t.get("forked_because"):
            print(f"{prefix}{'   ' if last or t.get('parent') is None else '│  '}{c('90', '↳ ' + t['forked_because'])}")
        inner = prefix + ("" if t.get("parent") is None else ("   " if last else "│  "))
        for it in t["items"]:
            s = it["status"]
            print(f"{inner}  {c(COLOR[s], ICON[s])} {c('90' if s == 'dropped' else '0', it['text'])}")
        ch = kids.get(t["id"], [])
        for i, k in enumerate(ch):
            walk(k, inner, i == len(ch) - 1)

    for root in kids.get(None, []):
        walk(root, "  ", True)
    for label, code, text in (("▶ Left off: ", "36;1", r["left_off"]), ("→ Next: ", "1", r["next"])):
        body = textwrap.fill(text, w - 4, initial_indent=" " * (2 + len(label)), subsequent_indent="    ")
        print(("\n" if code != "1" else "") + "  " + c(code, label) + body.lstrip())
    print()


def render_flat(r):
    """Compact panel view: one line per topic, items only for the active one."""
    import shutil
    w = min(shutil.get_terminal_size((80, 40)).columns, 110)
    cut = lambda t, n: t if len(t) <= n else t[: n - 1] + "…"
    print(c("1", "  " + cut(r["title"], w - 4)) + "\n")
    threads = r["threads"]
    active = next((t for t in threads if t["status"] == "active"), threads[-1] if threads else None)
    for t in threads:
        st = t["status"]
        n_open = sum(i["status"] in ("open", "blocked") for i in t["items"])
        tail = f"  {n_open} open" if n_open and t is not active else ""
        title = cut(t["title"], w - 6 - len(tail))
        dim = "90" if st in ("done", "dropped") else COLOR[st]
        print(f"  {c(COLOR[st], ICON[st])} {c(dim, title)}{c('33', tail)}")
        if t is active:
            for it in t["items"]:
                s = it["status"]
                print(f"      {c(COLOR[s], ICON[s])} {c('90' if s in ('done', 'dropped') else '0', cut(it['text'], w - 10))}")
    print()
    for label, code, text in (("▶ Left off: ", "36;1", r["left_off"]), ("→ Next: ", "1", r["next"])):
        body = textwrap.fill(text, w - 4, initial_indent=" " * (2 + len(label)), subsequent_indent="    ")
        print("  " + c(code, label) + body.lstrip())


def state_path(sid):
    return f"{CACHE}/{sid}.json"


def load(sid):
    try:
        return normalize(json.load(open(state_path(sid))))
    except (OSError, ValueError):
        return None


def save(sid, r):
    os.makedirs(CACHE, exist_ok=True)
    tmp = state_path(sid) + ".tmp"
    json.dump(r, open(tmp, "w"), indent=1)
    os.replace(tmp, state_path(sid))


def recap(sid, fresh=False, quiet=False, opened=False):
    """Return an up-to-date recap: full read the first time, then only the new turns.
    opened=True means the user opened it (popup or panel): from then on the session is
    tracked by the Stop hook. Recaps made for the board alone are never tracked."""
    path = find_transcript(sid)
    size = os.path.getsize(path)
    r = None if fresh else load(sid)
    if r and r.get("_offset", 0) >= size:
        if opened and not r.get("_opened"):
            r["_opened"] = True
            save(sid, r)
        return r
    if not quiet:
        print(c("90", f"  {'updating' if r else 'reading'} session {sid[:8]}…"), file=sys.stderr)
    if r:
        new, end = condense(path, r["_offset"])
        if new.strip():  # only tool noise since last time: nothing to ask
            prev = {k: v for k, v in r.items() if not k.startswith("_") and k not in ("session_id", "updated")}
            r2 = ask_haiku(UPDATE_PROMPT + json.dumps(prev) + "\n\nNEW PART:\n" + new)
            r = {**r, **r2}
    else:
        text, end = condense(path)
        if len(text) < 300:
            sys.exit(f"session {sid[:8]} has no conversation yet")
        r = ask_haiku(PROMPT + text)
    r.update(session_id=sid, updated=os.path.getmtime(path), _offset=end, _at=time.time(),
             _opened=bool(opened or r.get("_opened")))
    save(sid, r)
    return r


def hook():
    """Claude Code Stop hook: refresh a watched session in the background, never block."""
    try:
        sid = json.load(sys.stdin).get("session_id", "")
    except ValueError:
        return
    r = load(sid) if sid else None
    if not r or not r.get("_opened") or time.time() - r.get("_at", 0) < MIN_GAP:
        return  # never opened by the user, or updated a moment ago
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), sid, "--update-only"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True)


def locked_update(sid):
    """Incremental update unless another process (hook or panel) is already on it."""
    lock = state_path(sid) + ".lock"
    try:
        if time.time() - os.path.getmtime(lock) < 300:
            return False
    except OSError:
        pass
    open(lock, "w").close()
    try:
        recap(sid, quiet=True)
    finally:
        if os.path.exists(lock):
            os.remove(lock)
    return True


def follow(sid, quiet_for=4):
    """Side-panel mode: keep the tree on screen and redraw whenever it changes."""
    import signal
    path = find_transcript(sid)
    shown, last_size, last_change, status = None, -1, time.time(), ""
    resized = [False]
    signal.signal(signal.SIGWINCH, lambda *_: resized.__setitem__(0, True))
    if not load(sid):
        print(c("90", "  first read of this session, ~25 s…"))
    recap(sid, quiet=True, opened=True)
    while True:
        try:
            shown, last_size, last_change, status = follow_tick(
                sid, path, shown, last_size, last_change, status, resized, quiet_for)
        except (Exception, SystemExit) as e:  # keep the panel alive; show what went wrong
            sys.stdout.write("\033[H\033[2J")
            print(c("31", f"  recap error: {e}"), c("90", "\n  retrying…"))
            shown = None
            time.sleep(10)
        time.sleep(1.5)


def follow_tick(sid, path, shown, last_size, last_change, status, resized, quiet_for):
    if True:
        size = os.path.getsize(path)
        if size != last_size:
            last_size, last_change = size, time.time()
        r = load(sid) or {}
        behind = size > r.get("_offset", 0)
        # update once the session has been quiet a few seconds (a reply has finished)
        if behind and time.time() - last_change > quiet_for:
            status = "updating…"
            draw(r, status)
            locked_update(sid)
            r, status = load(sid) or r, ""
            shown = None
        mtime = r.get("_at")
        if mtime != shown or resized[0]:
            draw(r, "new turns pending" if behind else status)
            shown, resized[0] = mtime, False
        return shown, last_size, last_change, status


def draw(r, status=""):
    sys.stdout.write("\033[H\033[2J")
    if r:
        render_flat(r)
        age = int(time.time() - r.get("_at", time.time()))
        stamp = f"updated {age // 60} min ago" if age >= 60 else "updated just now"
        print(c("90", f"\n  {stamp}{' · ' + status if status else ''} · Ctrl+B A closes"))
    sys.stdout.flush()


def side():
    """Toggle a live recap panel to the right of the focused agent pane."""
    sid, _ = herdr_session()
    agents = json.loads(subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True).stdout)["result"]["agents"]
    pane = next(a["pane_id"] for a in agents if a.get("focused"))
    mark = f"{CACHE}/side-{pane.replace(':', '_')}"
    try:
        old = open(mark).read().strip()
        os.remove(mark)
        if subprocess.run(["herdr", "pane", "close", old], capture_output=True).returncode == 0:
            return  # it was open: toggled off
    except OSError:
        pass
    out = subprocess.run(["herdr", "pane", "split", pane, "--direction", "right", "--ratio", "0.65", "--no-focus"],
                         capture_output=True, text=True).stdout
    new = json.loads(out)["result"]["pane"]["pane_id"]
    os.makedirs(CACHE, exist_ok=True)
    open(mark, "w").write(new)
    cmd = f"clear; exec env FORCE_COLOR=1 {sys.executable} {os.path.abspath(__file__)} {sid} --follow"
    subprocess.run(["herdr", "pane", "send-text", new, cmd + "\n"], capture_output=True)


def board(a):
    from concurrent.futures import ThreadPoolExecutor
    agents = json.loads(subprocess.run(["herdr", "agent", "list"], capture_output=True, text=True).stdout)["result"]["agents"]
    agents = [x for x in agents if x.get("agent_session") and x.get("agent") == "claude"]
    agents = [x for x in agents if not x.get("focused")]

    def one(x):
        try:
            r = recap(x["agent_session"]["value"], a.fresh, quiet=True)
        except SystemExit as e:
            return None
        r["pane"] = x["pane_id"]
        r["herdr_title"] = x.get("terminal_title_stripped", "")
        r["cwd"] = x.get("cwd", "").replace(os.path.expanduser("~"), "~")
        r["agent_status"] = x.get("agent_status")
        return r

    with ThreadPoolExecutor(6) as ex:
        rs = [r for r in ex.map(one, agents) if r]
    from render_html import write
    out = a.html or os.path.join(CACHE, "board.html")
    write(rs, out)
    print(f"{len(rs)} sessions -> {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("session", nargs="?")
    ap.add_argument("--pane")
    ap.add_argument("--html")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--all", action="store_true", help="every Herdr agent pane -> --html board")
    ap.add_argument("--hook", action="store_true", help="Claude Code Stop hook entry point")
    ap.add_argument("--follow", action="store_true", help="live view that redraws as the session moves")
    ap.add_argument("--side", action="store_true", help="toggle a live --follow panel beside the focused Herdr pane")
    ap.add_argument("--update-only", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--lock", help=argparse.SUPPRESS)
    a = ap.parse_args()

    if a.hook:
        return hook()
    if a.update_only:
        return locked_update(a.session)
    if a.all:
        return board(a)
    if a.side:
        return side()
    sid = a.session or herdr_session(a.pane)[0]
    if a.follow:
        return follow(sid)
    r = recap(sid, a.fresh, opened=True)
    if a.json:
        print(json.dumps(r, indent=1))
    else:
        render_tty(r)
    if a.html:
        from render_html import write
        write([r], a.html)


if __name__ == "__main__":
    main()
