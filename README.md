<h1 align="center">Bitácora</h1>

<p align="center"><b>"Where were we?" for Claude Code sessions in <a href="https://herdr.dev">Herdr</a>.</b><br>
One key shows any session as a map of topics: what got done, what's still open, and where you left off.</p>

<p align="center">
  <img src="docs/popup.svg" alt="Popup: a session as a branch tree of topics marked done, open, blocked or dropped" width="62%">
  &nbsp;
  <img src="docs/panel.svg" alt="Live side panel: one line per topic, the line that just changed glowing" width="34%">
</p>

If you keep many Claude Code sessions open and come back to them days later, Bitácora (Spanish for a ship's
logbook) shows you where each one stands. It lists the topics the conversation went through, each marked
✔ done, ○ open, ⏸ blocked or ✖ dropped, with ▶ on the one it ended on. It also says where you left off and
suggests what to say next. Claude Haiku writes the summary.

> Not affiliated with Herdr. `herdr-bitacora` is a community add-on that uses Herdr's CLI and key bindings.

## What you get

- **Popup** (`Ctrl+B a`): the full branch tree of the focused pane's session.
- **Live side panel** (`Ctrl+B Shift+A`, toggle): a flat list, one line per topic, that updates a few
  seconds after each reply. Changed lines glow briefly, so you can see what's new.
- **Board** (`bitacora --all --html board.html`): one card per open session in an HTML page.

A session is tracked only after you open it once. The first open reads the whole transcript: a short
session goes to Haiku (about 20 s), a long one to Opus, in several parts when it does not fit in one
call (a few minutes for a session that ran for weeks). After that, Haiku gets only the new turns and
returns only what changed (about 15 s).

Updates happen only for sessions you are looking at: an open panel keeps its session current, and any
other session catches up when you open its popup. A short exchange with no tool use does not trigger
an update on its own; it goes in with the next one (the panel says "new turns pending" meanwhile).

The models judge the items. The status of a topic is then worked out from its items: a topic is done
when nothing in it is open or blocked.

## Requirements

- Herdr, with Claude Code running in its panes
- Python 3.9+
- The `claude` CLI, logged in (Bitácora calls `claude -p` with Opus and Haiku, so it uses your own plan)

## Install

```sh
git clone https://github.com/javimey/herdr-bitacora ~/Projects/herdr-bitacora
ln -s ~/Projects/herdr-bitacora/bitacora.py ~/.local/bin/bitacora
```

Add the keys to `~/.config/herdr/config.toml`, then run `herdr server reload-config`:

```toml
[[keys.command]]
key = "prefix+a"
type = "popup"
command = "python3 ~/Projects/herdr-bitacora/bitacora.py --pager"
width = "85%"
height = "85%"

[[keys.command]]
key = "prefix+shift+a"
type = "shell"
command = "python3 ~/Projects/herdr-bitacora/bitacora.py --side"
```

Optional: to have every tracked session updated after every turn, so the popup always opens instantly,
add this hook to `~/.claude/settings.json` (merge it with any hooks you already have). It costs one
Haiku call per turn per tracked session, so it is off unless the command sets `BITACORA_EAGER=1`:

```json
{ "hooks": { "Stop": [ { "hooks": [
  { "type": "command", "command": "BITACORA_EAGER=1 python3 ~/Projects/herdr-bitacora/bitacora.py --hook", "timeout": 10 }
] } ] } }
```

If you attach with `herdr --remote`, add `--remote-keybindings server`. In remote mode Herdr ignores the
client's custom command keys, so the keys must live on the server.

## Command line

```
bitacora                  recap of the focused Herdr pane's session
bitacora <session-id>     any session
bitacora --side           toggle the live panel
bitacora --all            HTML board of every open session
bitacora --fresh          full re-read instead of an incremental update
RECAP_NO_ANIM=1           turn animations off
BITACORA_FULL_MODEL       model for the full read of a long session (default: opus)
BITACORA_UPDATE_MODEL     model for short sessions and per-turn updates (default: haiku)
```

After an upgrade that changes how recaps are written, run `bitacora <session-id> --fresh` on the
sessions you care about: existing recaps keep working, but only a fresh read rebuilds them.

Recaps are stored in `~/.cache/bitacora/<session-id>.json`. Panel errors are logged to `errors.log` in the
same folder.

## Screenshots

The images above are drawn from a made-up session (`docs/demo.json`). To redraw them, run
`python3 docs/make_screenshots.py` (needs `rich`).

## Caveats

- It's a summary by a small model, and it can be wrong. Check the session before you rely on a ✔.
- The transcript format is Claude Code's internal JSONL, which can change between versions.
