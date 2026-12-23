#!/usr/bin/env python3
"""Open another Claude chat in its own cmux pane, next to this chat, without taking the keyboard focus.

  session.py new "<title>" [--cwd <folder>] [--prompt-file <file>|-]   a fresh chat, - reads the prompt from stdin
  session.py attach <id>                                               a background chat, by its session id
  session.py fork <session id of the parent>                           the /fork that chat has just made

Side by side if both chats stay wide enough to read, else one above the other. When the panes would get too small,
the chat becomes a tab beside the last one this script opened. From the workspace that holds the board of all sessions
a chat gets a workspace of its own, because the board needs the room.
"""
import argparse, json, os, re, shlex, sys, tempfile, time
from datetime import datetime
from pathlib import Path

import stage
from stage import ME, WS, cmux, die, panes, ready, tabs

COLS, ROWS = 80, 18  # the least a chat needs
DIR = stage.STATE.parent
OPENED = DIR / f"{WS}.sessions.json"
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def opened(ps):
    """Surfaces this script made that still exist, oldest first."""
    try:
        mine = json.loads(OPENED.read_text())
    except (OSError, ValueError):
        return []
    return [k for k in mine if k in tabs(ps)]


def place(sizes, chat, others):
    """(what to split, direction) or None. sizes: {pane id: (columns, rows)}. The chat's own pane goes first, then the newest."""
    for p in [chat, *reversed(others)]:
        cols, rows = sizes.get(p) or (0, 0)
        if cols // 2 >= COLS:
            return p, "right"
        if rows // 2 >= ROWS:
            return p, "down"
    return None


def open_apart(command, title):
    new = json.loads(cmux("rpc", "workspace.create", json.dumps({"title": title, "cwd": os.getcwd(), "initial_command": command, "focus": False})))
    print(f"opened: its own workspace, {title}")
    return {"id": new["surface_id"], "workspace": new["workspace_id"]}


def open_pane(command, title="Claude"):
    ps = panes()
    if any(s["type"] == "customSidebar" for p in ps for s in p["surfaces"]):
        return open_apart(command, title)
    mine, before = opened(ps), set(tabs(ps))
    home = {s["id"]: p for p in ps for s in p["surfaces"]}
    if ME not in home:
        die("this chat is not on screen any more")
    listed = json.loads(cmux("list-panes", "--workspace", WS, "--json", "--id-format", "both"))["panes"]
    sizes = {p["id"]: (p["columns"], p["rows"]) for p in listed if p.get("columns") and p.get("rows")}
    chat = home[ME]["id"]
    others = list(dict.fromkeys(home[k]["id"] for k in mine if home[k]["id"] != chat))
    # a workspace in the background has no sizes yet: below the chat is always readable
    spot = place(sizes, chat, others) if chat in sizes else (chat, "down")
    if spot:
        pane, direction = spot
        base = ME if pane == chat else next(k for k in reversed(mine) if home[k]["id"] == pane)
        cmux("new-split", direction, "--workspace", WS, "--surface", base, "--command", command, "--focus", "false")
        where = "beside" if direction == "right" else "below"
        where += " this chat" if pane == chat else " the last chat opened here"
    else:
        pane = others[-1] if others else chat
        cmux("new-surface", "--type", "terminal", "--workspace", WS, "--pane", pane, "--command", command, "--focus", "false")
        where = "as a tab, because the panes would get too small"
    for _ in range(30):
        new = [s for k, s in tabs(panes()).items() if k not in before and s["type"] == "terminal"]
        if new:
            break
        time.sleep(0.15)
    else:
        die("cmux opened no terminal")
    s = new[0]
    ready()
    OPENED.write_text(json.dumps([*mine, s["id"]]))
    print(f"opened: {s['ref']} {where}")
    return {**s, "workspace": WS}


def note(job):
    """A background chat keeps the screen identity of the chat it came from. The plugin in that chat reads this and corrects it."""
    return DIR / "forks" / f"{job}.json"


def attach(job):
    if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f-]{27})?", job):
        die(f"not a session id: {job}")
    job = job[:8]
    ready()
    note(job).parent.mkdir(exist_ok=True)
    note(job).touch()  # taken: two calls for one fork must not make two panes
    try:
        s = open_pane(f"claude attach {job}")
    except BaseException:
        note(job).unlink()
        raise
    note(job).write_text(json.dumps({"surface": s["id"], "workspace": s["workspace"]}))


def fork(parent):
    """Claude Code keeps a record per background chat, with the chat it was forked from."""
    for _ in range(15):
        for f in sorted((CLAUDE / "jobs").glob("*/state.json"), key=lambda f: f.parent.stat().st_ctime, reverse=True)[:10]:
            try:
                d = json.loads(f.read_text())
                age = time.time() - datetime.fromisoformat(d["createdAt"].replace("Z", "+00:00")).timestamp()
            except (OSError, ValueError, KeyError):
                continue
            if d.get("forkParentSessionId") == parent and age < 60 and not note(f.parent.name).exists():
                return attach(f.parent.name)
        time.sleep(0.2)
    print("no new fork")  # /fork made a subagent, or was cancelled


def new(title, cwd, prompt):
    folder = Path(cwd or os.getcwd()).expanduser().resolve()
    if not folder.is_dir():
        die(f"no such folder: {folder}")
    ready()
    fd, path = tempfile.mkstemp(prefix="new-", dir=DIR)  # private, and a long prompt does not survive a command line
    with os.fdopen(fd, "w") as f:
        json.dump({"cwd": str(folder), "title": " ".join(title.split()), "prompt": prompt}, f)
    open_pane(shlex.join(["python3", str(Path(__file__).resolve()), "run", path]), " ".join(title.split()))
    try:
        config = CLAUDE if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home()
        known = json.loads((config / ".claude.json").read_text())["projects"][str(folder)]["hasTrustDialogAccepted"]
    except (OSError, ValueError, KeyError):
        known = False
    if not known:
        print("Claude may first ask in that pane whether to trust the folder. That is the user's answer to give.")


def run(path):
    """In the new pane: become that chat."""
    file = Path(path)
    d = json.loads(file.read_text())
    file.unlink()
    os.chdir(d["cwd"])
    os.execvp("claude", ["claude", "--name", d["title"], *(["--", d["prompt"]] if d["prompt"].strip() else [])])


if __name__ == "__main__":
    if not (WS and ME):
        die("not inside cmux, so there is no screen to change")
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = a.add_subparsers(dest="do", required=True)
    n = sub.add_parser("new")
    n.add_argument("title")
    n.add_argument("--cwd")
    n.add_argument("--prompt-file")
    sub.add_parser("attach").add_argument("id")
    sub.add_parser("fork").add_argument("id")
    sub.add_parser("run").add_argument("id")  # what the new pane starts with
    o = a.parse_args()
    if o.do != "new":
        {"attach": attach, "fork": fork, "run": run}[o.do](o.id)
    else:
        new(o.title, o.cwd, sys.stdin.read() if o.prompt_file == "-" else Path(o.prompt_file).read_text() if o.prompt_file else "")
