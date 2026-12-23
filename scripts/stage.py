#!/usr/bin/env python3
"""Show things beside the chat in cmux, in one side pane ("the stage").

  stage.py show <file-or-url>...   open in the stage pane, without taking the keyboard focus
  stage.py only <file-or-url>...   the same, then close the other tabs this chat opened there
  stage.py width <percent>         make the stage pane this share of the workspace width (20-80)
  stage.py list                    panes and tabs here; * = opened by this script
  stage.py close [<file-or-url>]   close what this script opened (all of it, or one)

It never closes a tab that it did not open, and never a terminal.
"""
import json, os, subprocess, sys, time
from pathlib import Path

WS, ME = os.environ.get("CMUX_WORKSPACE_ID"), os.environ.get("CMUX_SURFACE_ID")
ROOT = Path(os.environ.get("CMUXSCREEN_STATE") or Path.home() / ".local/state/cmux-screen")  # everything this plugin remembers
STATE = ROOT / "stage" / f"{WS}.json"


def die(msg):
    sys.exit(f"stage: {msg}")


def ready():
    """Paths of the user's files are kept here, so nobody else may look in."""
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    STATE.parent.mkdir(exist_ok=True)


def cmux(*args):
    r = subprocess.run(["cmux", *args], capture_output=True, text=True, timeout=20,
                       env={**os.environ, "CMUX_QUIET": "1"})
    if r.returncode:
        die(f"cmux {args[0]} failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout


def panes():
    tree = json.loads(cmux("tree", "--workspace", WS, "--json", "--id-format", "both"))
    for w in tree["windows"]:
        for ws in w["workspaces"]:
            if WS in (ws["id"], ws["ref"]):
                return [p for p in ws["panes"] if not p.get("dock_scope")]  # the right sidebar is no side pane
    die("this workspace is not on screen any more")


def tabs(ps):
    return {s["id"]: s for p in ps for s in p["surfaces"]}


def load(ps):
    """Tabs this script opened that still exist: {surface id: [target, chat that opened it]}."""
    try:
        mine = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}
    live = tabs(ps)
    return {k: v if isinstance(v, list) else [v, None] for k, v in mine.items() if k in live and live[k]["type"] != "terminal"}


def save(mine):
    ready()
    STATE.write_text(json.dumps(mine))


def stage_pane(ps, mine):
    """The pane that holds our tabs, else a side pane without terminals."""
    others = [p for p in ps if ME not in {s["id"] for s in p["surfaces"]}]
    ours = [p for p in others if any(s["id"] in mine for s in p["surfaces"])]
    free = [p for p in others if all(s["type"] != "terminal" for s in p["surfaces"])]
    return (ours or free or [None])[0]


def side():
    """Where a first side pane goes: beside the chat, or below it if that would leave the chat too narrow."""
    listed = json.loads(cmux("list-panes", "--workspace", WS, "--json", "--id-format", "both"))["panes"]
    columns = next((p.get("columns") for p in listed if ME in p["surface_ids"]), None)
    return "down" if columns and columns < 120 else "right"


def normal(target):
    if "://" in target:
        return target
    p = Path(target).expanduser().resolve()
    if not p.exists():
        die(f"no such file: {p}")
    return p.as_uri() if p.suffix.lower() in (".html", ".htm") else str(p)


def show(targets):
    wanted = list(map(normal, targets))
    for t in wanted:
        ps = panes()
        mine = load(ps)
        is_url = "://" in t
        same = [s for s in tabs(ps).values()
                if mine.get(s["id"], [None])[0] == t or (is_url and (s["url"] or "").split("#")[0] == t.split("#")[0])]
        shown = next((s for s in same if s["selected_in_pane"]), None)
        if shown:
            if is_url and shown["id"] in mine:
                cmux("browser", "--surface", shown["id"], "reload")
            cmux("trigger-flash", "--workspace", WS, "--surface", shown["id"])
            print(f"already on screen: {shown['ref']} {t}")
            continue
        before, pane = set(tabs(ps)), stage_pane(ps, mine)
        if is_url and pane:
            cmux("new-surface", "--type", "browser", "--workspace", WS, "--pane", pane["id"], "--url", t, "--focus", "false")
        elif is_url:
            cmux("new-pane", "--type", "browser", "--direction", side(), "--workspace", WS, "--url", t, "--focus", "false")
        else:
            cmux("open", t, "--workspace", WS, "--no-focus", *(["--pane", pane["id"]] if pane else ["--surface", ME]))
        new = []
        for _ in range(20):
            new = [s for k, s in tabs(panes()).items() if k not in before]
            if new:
                break
            time.sleep(0.15)
        if not new:
            die(f"cmux opened nothing for {t}")
        s = new[0]
        if not is_url and not pane:  # a file opens as a tab over the chat: move it to the side
            cmux("split-off", "--surface", s["id"], side(), "--workspace", WS, "--focus", "false")
        for old in same:  # a hidden older copy of ours
            if old["id"] in mine:
                cmux("close-surface", "--surface", old["id"], "--workspace", WS)
                mine.pop(old["id"])
        mine[s["id"]] = [t, ME]
        save(mine)
        print(f"opened: {s['ref']} {t}")
    return wanted


def only(targets):
    wanted = show(targets)
    drop([k for k, (t, chat) in load(panes()).items() if chat == ME and t not in wanted])


def close(target):
    t = normal(target) if target else None
    drop([k for k, (v, _) in load(panes()).items() if t in (None, v)])


def drop(gone):
    mine = load(panes())
    for k in gone:
        cmux("close-surface", "--surface", k, "--workspace", WS)
        mine.pop(k)
        save(mine)
    print(f"closed {len(gone)} tab(s)")


def width(percent):
    goal = float(percent.rstrip("%"))
    if not 20 <= goal <= 80:
        die("width must be between 20 and 80")
    ps = panes()
    pane = stage_pane(ps, load(ps)) or die("there is no side pane to resize")

    def look():
        """Share of the width, total width, on the right?, and the pane next to the stage."""
        d = json.loads(cmux("list-panes", "--workspace", WS, "--json", "--id-format", "both"))
        total = d["container_frame"]["width"]
        if not total:
            die("this workspace is in the background, so it has no width yet")
        frames = {p["id"]: p["pixel_frame"] for p in d["panes"] if "pixel_frame" in p}  # the dock has none
        f = frames.pop(pane["id"])
        right = [k for k, o in frames.items() if abs(o["x"] - f["x"] - f["width"]) < 12]
        left = [k for k, o in frames.items() if abs(o["x"] + o["width"] - f["x"]) < 12]
        if not (left or right):
            die("the side pane is above or below the chat, not beside it")
        return 100 * f["width"] / total, total, bool(left), (left or right)[0]

    now, total, on_right, neighbour = look()
    for _ in range(6):
        gap = goal - now
        if abs(gap) < 1:
            break
        # cmux only lets a pane grow, so shrinking the stage means growing the pane next to it
        grow = gap > 0
        cmux("resize-pane", "--workspace", WS, "--pane", pane["id"] if grow else neighbour,
             "-L" if grow == on_right else "-R", "--amount", str(max(1, round(abs(gap) / 100 * total))))
        time.sleep(0.25)
        last, now = now, look()[0]
        if abs(now - last) < 0.2:
            break
    print(f"side pane is {now:.0f}% wide")


def listing():
    ps = panes()
    mine = load(ps)
    for p in ps:
        print(p["ref"])
        for s in p["surfaces"]:
            note = "  <- this chat" if s["id"] == ME else ""
            print(f"  {'*' if s['id'] in mine else ' '} {s['ref']} [{s['type']}]{' (visible)' if s['selected_in_pane'] else ''} {s['title']}{note}")


if __name__ == "__main__":
    if not (WS and ME):
        die("not inside cmux, so there is no screen to change")
    a = sys.argv[1:]
    if a[:1] == ["show"] and a[1:]:
        show(a[1:])
    elif a[:1] == ["only"] and a[1:]:
        only(a[1:])
    elif a[:1] == ["width"] and len(a) == 2:
        width(a[1])
    elif a == ["list"]:
        listing()
    elif a[:1] == ["close"] and len(a) <= 2:
        close(a[1] if a[1:] else None)
    else:
        sys.exit(__doc__)
