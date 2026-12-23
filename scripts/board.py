#!/usr/bin/env python3
"""All running Claude sessions on one page, a pinned cmux workspace: where the work stands, what it made, one click to go there.

cmux gives the live status and the jump, its Vault the closed chats. This script adds what cmux does not have:
the last answer, the outputs, and the chats in the Claude app.

  board.py show                 make the pinned workspace "Sessions" if it is not there, without going to it
  board.py list                 the same as text
  board.py start | stop         the small helper that keeps it fresh; nothing runs before the first show or start
  board.py status
  board.py read <chat> [turns]  the last turns of a chat: requests, steps, answers. <chat> is an id or part of the name
  board.py log [hours]          what happened in all chats: started, answered, asked, closed
  board.py go <chat>            go to that chat. This takes the keyboard: only when the user asks to go there
"""
import fcntl, json, os, re, signal, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

HOME = Path.home()
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
ROOT = Path(os.environ.get("CMUXSCREEN_STATE") or Path.home() / ".local/state/cmux-screen")  # everything this plugin remembers
DIR = ROOT / "board"
ON, LOCK, PID = DIR / "on", DIR / "watch.lock", DIR / "watch.pid"
NOW, LOG = DIR / "now.json", DIR / "log.jsonl"
STAGE = ROOT / "stage"
NAME = "claude-sessions"  # of the custom sidebar in cmux
VIEW = HOME / f".config/cmux/sidebars/{NAME}.js"
TEMPLATE = Path(__file__).with_name("board.js")
TAIL = 6_000_000   # transcripts grow to hundreds of MB, the end is enough
SLOW = 45          # seconds between redraws when only a working chat moved on
LINKS = re.compile(r"claude\.ai/(?:code/)?artifact/|github\.com/[^/]+/[^/]+/pull/\d+|atlassian\.net/browse/|posthog\.com/project/|docs\.google\.com/|notion\.so/")
NOT_OUTPUT = re.compile(r"^/(?:private/)?(?:tmp|var)/|/\.claude/projects/|/\.local/state/|/\.cmuxterm/|/node_modules/")
SECRET = re.compile(r"(?i)\b(?:sk|pk|ghp|gho|xox[a-z]|phx|phc|AKIA|eyJ)[-_A-Za-z0-9.]{12,}|\b[A-Fa-f0-9]{32,}\b|(?<=://)[^/\s:@]+:[^@\s]+(?=@)|(?:password|passwd|secret|token|api[_ ]?key)\s*[:=]\s*\S+")
tails = {}  # session id -> what was read so far


def read(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def cmux(*args):
    try:
        return subprocess.run(["cmux", *args], capture_output=True, text=True, timeout=20, env={**os.environ, "CMUX_QUIET": "1"})
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(args, 1, "", str(e))


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, TypeError):
        return False


def short(text, n):
    text = re.sub(r"<([a-z-]+)[^>]*>.*?</\1>|<[^>]{1,200}>", " ", text or "", flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = SECRET.sub("•••", re.sub(r"[*`#]+", "", text))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def opening(text):
    """The answer comes first in Claude's replies, so the first sentences say where the work stands."""
    lines = [x.strip() for x in re.sub(r"```.*?```", " ", text or "", flags=re.S).splitlines()]
    flat = short(" ".join(x for x in lines if x and not x.startswith(("|", "---", "#"))), 2000)
    if len(flat) <= 170:
        return flat
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s)", flat[:171]) if m.end() > 40]
    return flat[:ends[-1]] if ends else short(flat, 170)


def question(text):
    """The question an answer ends with, if it does."""
    last = [x.strip() for x in re.sub(r"```.*?```", " ", text or "", flags=re.S).strip().split("\n") if x.strip()][-1:]
    end = re.split(r"(?<=[.!?])\s+", short(last[0], 600))[-1] if last else ""
    return short(end, 220) if end.endswith("?") else ""


def transcript(s):
    """Last request, last answer, current step and the files and links named in the answers."""
    sid = s["sessionId"]
    t = tails.setdefault(sid, {"path": None, "at": 0, "ask": "", "said": "", "doing": "", "asks_you": False, "ends": "", "named": {}})
    if not t["path"] or not os.path.exists(t["path"]):
        t["path"] = next((str(p) for p in (CLAUDE / "projects").glob(f"*/{sid}.jsonl")), None)
        if not t["path"]:
            return t
    size = os.path.getsize(t["path"])
    if size < t["at"]:
        t["at"] = 0
    if size == t["at"]:
        return t
    start = max(t["at"], size - TAIL)
    with open(t["path"], "rb") as f:
        f.seek(start)
        data = f.read(size - start)
    if start and start != t["at"]:
        data = data[data.find(b"\n") + 1:]  # began in the middle of a line
    end = data.rfind(b"\n") + 1
    t["at"] = size - (len(data) - end)
    for line in data[:end].split(b"\n"):
        if not any(k in line for k in (b'"type":"assistant"', b'"type":"last-prompt"', b'"type":"user"')):
            continue
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("isSidechain"):
            continue
        if e.get("type") == "last-prompt":
            t["ask"] = short(e.get("lastPrompt"), 150) or t["ask"]
        elif e.get("type") == "user":
            t["asks_you"] = False
        elif e.get("type") == "assistant":
            for b in e["message"].get("content") or []:
                if b.get("type") == "text" and b["text"].strip():
                    t["said"] = opening(b["text"]) or t["said"]
                    t["ends"] = question(b["text"])
                    name_outputs(t["named"], b["text"])
                elif b.get("type") == "tool_use":
                    i = b.get("input") or {}
                    t["asks_you"] = b["name"] in ("AskUserQuestion", "ExitPlanMode")
                    t["doing"] = short(str(i.get("description") or i.get("title") or b["name"].split("__")[-1].replace("_", " ")), 90)
    return t


def name_outputs(named, text):
    # in backticks a path may hold spaces, elsewhere it ends at the first one
    titles = {u: t for t, u in re.findall(r"\[([^\]\n]+)\]\((https://[^)\s]+)\)", text)}
    found = re.findall(r"`((?:~|/Users/)[^`\n]+)`", text)
    found += re.findall(r"(?<![\w`])((?:~|/Users)/[^\s`)\]\"'*|<>,;]+)", text)
    found += [u for u in re.findall(r"https://[^\s`)\]\"'*|<>]+", text) if LINKS.search(u)]
    for x in found:
        x = x.rstrip(".,:;")
        old = named.pop(x, "")
        named[x] = re.sub(r"(?i)^open (the )?", "", titles.get(x, "")) or old  # the latest mention goes last


def label(target, title=""):
    if "://" not in target:
        return Path(target).name
    if title:
        return short(title[0].upper() + title[1:], 60)
    if "artifact/" in target:
        return "Artifact"
    if m := re.search(r"/pull/(\d+)", target):
        return f"PR #{m[1]}"
    if m := re.search(r"/browse/([A-Z]+-\d+)", target):
        return m[1]
    if "posthog.com" in target:
        m = re.search(r"/project/\d+/([a-z_]+)", target)
        return "PostHog " + (m[1].rstrip("s").replace("_", " ") if m else "project")
    return "Google file" if "docs.google" in target else "Notion page"


def outputs(s, t, shown):
    """Newest first: what the chat put on screen, then what its answers name. A file counts if it changed since the chat began."""
    out, since = {}, s.get("startedAt", 0) / 1000 - 3600
    for target, tab, title in shown:
        path = unquote(re.sub(r"[?#].*", "", target[7:])) if target.startswith("file://") else target
        path = path.split("#")[0] if "://" in path else path
        out[path] = {"t": path, "n": label(path, "" if title.startswith("http") else title), "tab": tab}
    for x in reversed(t["named"]):
        if "://" in x:
            out.setdefault(x.split("#")[0], {"t": x, "n": label(x, t["named"][x])})
            continue
        p = Path(x).expanduser()
        try:
            if NOT_OUTPUT.search(str(p)) or not p.is_file() or p.stat().st_mtime < since:
                continue
        except OSError:
            continue
        out.setdefault(str(p), {"t": str(p), "n": p.name})
    return list(out.values())[:8]


def helpers(sid, path):
    """Subagents of this chat that wrote something in the last minute and a half."""
    names = []
    for m in (Path(path).with_suffix("") / "subagents").glob("*.meta.json") if path else []:
        log = m.with_name(m.name.replace(".meta.json", ".jsonl"))
        try:
            if time.time() - log.stat().st_mtime < 90:
                names.append(short(read(m, {}).get("description") or "helper", 60))
        except OSError:
            pass
    return names


def tabs():
    """cmux: which tab holds which chat, the other terminals, and a side pane per workspace."""
    chats = {}
    for r in (json.loads(cmux("sessions", "list", "--json").stdout or "{}")).get("sessions", []):
        if r.get("stored_pid_exists") and r.get("active_for_surface"):
            chats[r["session_id"]] = r["surface_id"]
    where, titles, terminals, side = {}, {}, [], {}
    for w in json.loads(cmux("tree", "--all", "--json", "--id-format", "both").stdout or "{}").get("windows", []):
        for ws in w["workspaces"]:
            for p in ws["panes"]:
                if all(x["type"] != "terminal" for x in p["surfaces"]):
                    side.setdefault(ws["id"], p["id"])
                for x in p["surfaces"]:
                    where[x["id"]], titles[x["id"]] = ws["id"], x["title"]
                    if x["type"] == "terminal" and x["id"] not in chats.values():
                        terminals.append({"id": x["id"], "ws": ws["id"], "name": short(x["title"], 60)})
    shown = {}
    for f in STAGE.glob("*.json"):
        mine = read(f, {})
        for tab, v in mine.items() if isinstance(mine, dict) else []:  # session.py keeps its list of panes here too
            if tab in where and isinstance(v, list):
                shown.setdefault(v[1], []).insert(0, (v[0], tab, titles[tab]))
    for f in (STAGE / "forks").glob("*.json"):
        if (tab := read(f, {}).get("surface")) in where:
            chats[f.stem] = tab
    terminals = [t for t in terminals if t["id"] not in chats.values()]
    return {"chats": chats, "where": where, "terminals": terminals, "side": side, "shown": shown}


def last_title(path):
    """The name of a closed chat, from the end of its transcript. Runs by scripts have none."""
    with open(path, "rb") as f:
        head = f.read(200_000)
        f.seek(max(0, os.path.getsize(path) - 300_000))
        end = f.read().decode("utf8", "replace")
    if b'"entrypoint":"sdk' in head:
        return ""
    names = re.findall(r'"(?:customTitle|aiTitle)":"((?:[^"\\\\]|\\\\.)*)"', end)
    return json.loads(f'"{names[-1]}"') if names else ""


def earlier():
    """Closed chats of the last three days from cmux's own index (Vault), and Claude's background sessions."""
    out = []
    try:
        found = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        for x in json.loads(found.stdout or "[]"):
            if x.get("kind") == "background" and re.fullmatch(r"[\w-]+", x.get("id", "")):
                out.append({"id": x["sessionId"], "n": short(x.get("name"), 60), "at": int(x.get("startedAt", 0) / 1000), "cwd": x.get("cwd"),
                            "cmd": f"claude attach {x['id']}", "note": "in the background, waits for you" if x.get("state") == "blocked" else "in the background"})
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    for x in json.loads(cmux("vault", "sessions", "--limit", "80", "--json").stdout or "{}").get("sessions", []):
        at = datetime.fromisoformat(x["modified"].replace("Z", "+00:00")).timestamp()
        if x["agent"] != "claude" or "/subagents/" in x["file"] or time.time() - at > 3 * 86400:
            continue
        try:
            name = last_title(x["file"])
        except (OSError, ValueError):
            continue
        if name:
            out.append({"id": x["session_id"], "n": short(name, 60), "at": int(at), "cwd": x["cwd"], "cmd": x["resume_command"], "note": Path(x["cwd"]).name})
    return out


def collect(cm):
    live = [d for f in (CLAUDE / "sessions").glob("*.json") if (d := read(f, {})).get("sessionId") and alive(d.get("pid"))]
    cm = {**cm, "chats": {**cm["chats"], **{d["sessionId"]: cm["chats"][d["sessionId"][:8]] for d in live if d["sessionId"][:8] in cm["chats"]}}}
    in_cmux = [d for d in live if d["sessionId"] in cm["chats"] and d.get("entrypoint") != "claude-desktop"]
    twice = {d["sessionId"] for d in live if d.get("entrypoint") == "claude-desktop"}
    rows = in_cmux + [d for d in live if d["sessionId"] not in {x["sessionId"] for x in in_cmux}]
    with ThreadPoolExecutor(6) as pool:
        texts = list(pool.map(transcript, rows))
    out = []
    for d, t in zip(rows, texts):
        tab = cm["chats"].get(d["sessionId"]) if d in in_cmux else None
        helping, status = helpers(d["sessionId"], t["path"]), d.get("status")
        out.append({
            "id": d["sessionId"], "name": short(d.get("name") or "Claude", 70), "tab": tab, "ws": cm["where"].get(tab),
            "side": cm["side"].get(cm["where"].get(tab)),
            "app": d.get("hostSessionId"), "home": "" if tab else "in the background" if d.get("kind") == "bg" else "in the Claude app", "twice": bool(tab) and d["sessionId"] in twice,
            "state": "asks" if t["asks_you"] or status == "waiting" else "works" if status in ("busy", "shell") or helping else "idle",
            "background": status == "shell", "folder": d.get("cwd", ""), "since": int((d.get("statusUpdatedAt") or d.get("startedAt") or 0) / 1000),
            "place": short(Path(d.get("cwd", "")).name if Path(d.get("cwd", "")) != HOME else "home", 40),
            "ask": t["ask"], "said": t["said"], "ends": t["ends"], "doing": t["doing"], "helpers": helping,
            "outputs": outputs(d, t, cm["shown"].get(tab, [])),
        })
    out.sort(key=lambda r: -r["since"])
    open_now = {r["id"] for r in out}
    return {"rows": out, "terminals": cm["terminals"],
            "earlier": [x for x in cm.get("earlier", []) if x["id"] not in open_now][:8]}


def calm(data):
    """What is worth a redraw at once. The rest of a working chat changes every few seconds and can wait."""
    return json.dumps([{k: v for k, v in r.items() if k not in ("doing", "helpers", "since") and not (k == "said" and r["state"] == "works")}
                       for r in data["rows"]] + data["terminals"] + data["earlier"])


def private(path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.chmod(0o600)
    tmp.replace(path)


def phase(r):
    """A chat that has answered and only left something running in the background is not at work any more."""
    return "asks" if r["state"] == "asks" else "works" if r["state"] == "works" and not r["background"] else "rests"


def note(before, rows):
    """Writes down what changed since the last look, one line per event. Returns what the next look compares with."""
    after = {r["id"]: {"phase": phase(r), "name": r["name"], "place": r["place"], "ask": r["ask"]} for r in rows}
    if before is None:
        return after
    events = []
    for r in rows:
        old, new = before.get(r["id"], {}).get("phase"), phase(r)
        what = "opened" if old is None else "" if old == new else {"asks": "asks", "works": "started", "rests": "answered"}[new]
        if old == "asks" and new == "works":
            what = "goes on"
        if what == "started" and before[r["id"]]["ask"] == r["ask"]:
            what = "woke up by itself"  # a background job or a message from another chat, not a new request
        if what:
            events.append({"id": r["id"], "name": r["name"], "place": r["place"], "what": what,
                           "text": r["ask"] if what in ("started", "opened") else r["said"] if what == "answered" else ""})
    events += [{"id": k, **{x: v[x] for x in ("name", "place")}, "what": "closed", "text": ""} for k, v in before.items() if k not in after]
    if events:
        with open(LOG, "a") as f:
            f.writelines(json.dumps({"at": int(time.time()), **e}, ensure_ascii=False) + "\n" for e in events)
        LOG.chmod(0o600)
        if LOG.stat().st_size > 2_000_000:
            private(LOG, "".join(LOG.read_text().splitlines(keepends=True)[-3000:]))
    return after


def events(since):
    out = []
    for line in LOG.read_text().splitlines() if LOG.exists() else []:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e["at"] >= since:
            out.append(e)
    return out


def build(data):
    VIEW.parent.mkdir(parents=True, exist_ok=True)
    js = TEMPLATE.read_text().replace("/*DATA*/null", json.dumps({**data, "at": int(time.time())}, ensure_ascii=False).replace("\u2028", " ").replace("\u2029", " "))
    tmp = DIR / "view.tmp"
    tmp.write_text(js)
    tmp.chmod(0o600)
    tmp.replace(VIEW)


def installed(root=Path(__file__).parents[1]):
    """After an uninstall or an update the old copy stays for days, with a mark. It must not go on reading chats."""
    return root.exists() and not (root / ".orphaned_at").exists()


def watch():
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    PID.write_text(str(os.getpid()))
    cm, old, looked, dug, last, steady, drawn, misses = None, [], 0, 0, "", "", 0, 0
    seen, told = None, ""
    while ON.exists() and installed():
        try:
            if time.time() - looked > 12:
                misses = 0 if cmux("ping").returncode == 0 else misses + 1
                if misses >= 5:
                    break
                if not misses:
                    if time.time() - dug > 300:
                        old, dug = earlier(), time.time()
                    cm, looked = {**tabs(), "earlier": old}, time.time()
            if cm:
                data = collect(cm)
                full = json.dumps(data)
                seen = note(seen, data["rows"])
                if full != told:
                    private(NOW, full)
                    told = full
                else:
                    os.utime(NOW)  # its age says whether this helper still looks
                if calm(data) != steady or time.time() - drawn > (SLOW if full != last else 300):
                    build(data)
                    last, steady, drawn = full, calm(data), time.time()
        except Exception as e:  # one bad round must not end the board
            (DIR / "error.txt").write_text(f"{time.ctime()} {type(e).__name__} {e}\n")
        time.sleep(4)
    PID.unlink(missing_ok=True)


def page():
    """The pinned workspace with the board. Makes it when it is missing and returns its id."""
    for w in json.loads(cmux("tree", "--all", "--json", "--id-format", "both").stdout or "{}").get("windows", []):
        for ws in w["workspaces"]:
            if any(x["type"] == "customSidebar" and x["title"] == NAME for p in ws["panes"] for x in p["surfaces"]):
                return ws["id"]
    new = json.loads(cmux("rpc", "workspace.create", json.dumps({"title": "Sessions", "cwd": str(HOME), "focus": False})).stdout)
    ws, shell = new["workspace_id"], new["surface_id"]
    r = cmux("rpc", "sidebar.custom.open", json.dumps({"name": NAME, "workspace_id": ws, "focus": False}))
    if r.returncode:
        sys.exit(f"board: {r.stderr.strip()}")
    cmux("close-surface", "--workspace", ws, "--surface", shell)  # the empty terminal that every new workspace starts with
    cmux("workspace-action", "--action", "pin", "--workspace", ws)
    cmux("workspace-action", "--action", "move-top", "--workspace", ws)
    return ws


def current():
    """What the helper saw a few seconds ago, or a new look if it does not run."""
    if NOW.exists() and time.time() - NOW.stat().st_mtime < 30 and (data := read(NOW, None)):
        return data
    if ON.exists():
        start()
    return collect({**tabs(), "earlier": earlier()})


def find(rows, want):
    """One chat by id or name. Names are not unique, so more than one hit is an answer too."""
    want = want.lower()
    hits = [r for r in rows if r["id"].startswith(want)] or [r for r in rows if r["name"].lower() == want] or [r for r in rows if want in r["name"].lower()]
    if len(hits) != 1:
        print("no such chat" if not hits else "more than one chat has that name, use the id:")
        for r in hits or rows:
            print(f"  {r['id'][:8]}  {r['name']}  ({r['place']})")
        sys.exit(2)
    return hits[0]


def ago(at):
    m = max(0, int((time.time() - at) / 60))
    return "now" if m < 1 else f"{m} min ago" if m < 60 else f"{m // 60} h ago" if m < 1440 else f"{m // 1440} d ago"


WORDS = {"asks": "waits for the user", "works": "working", "rests": "quiet"}


def history(hours):
    found = events(time.time() - hours * 3600)
    if not found:
        print("nothing written down" + ("" if ON.exists() else ": the board is off, and only its helper keeps this log"))
    for e in found:
        print(f"{datetime.fromtimestamp(e['at']):%d %b %H:%M} {e['id'][:8]} \"{e['name']}\" ({e['place']}) {e['what']}{': ' + e['text'] if e['text'] else ''}")


def asker(text):
    """Who a user entry comes from. Only what the user typed starts a turn."""
    head = text.lstrip()[:200]
    if head.startswith(("<command-", "<local-command", "[Request interrupted")):
        return ""
    if head.startswith("<task-notification"):
        return "NOTICE"
    return "FROM ANOTHER CHAT" if "<cross-session-message" in head or "<agent-message" in head or "[cmux agent message]" in head else "REQUEST"


def clean(text, n):
    text = SECRET.sub("•••", re.sub(r"<(system-reminder|local-command-[a-z]+)[^>]*>.*?</\1>", "", text, flags=re.S)).strip()
    return text if len(text) <= n else text[:n] + f" … ({len(text) - n} more characters)"


def turns(path, count):
    """The last turns of a transcript as text. Tool results stay out: they are long, and the answer says what counted."""
    out, steps, entries = [], [], {}
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - TAIL))
        lines = f.read().split(b"\n")
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") in ("user", "assistant") and not any(e.get(k) for k in ("isSidechain", "isMeta", "isCompactSummary")):
            entries.setdefault(e.get("uuid") or len(entries), e)
    # when a chat is compacted, older entries are written again after newer ones
    for e in sorted(entries.values(), key=lambda e: e.get("timestamp") or ""):
        body = (e.get("message") or {}).get("content") or []
        body = [{"type": "text", "text": body}] if isinstance(body, str) else body
        for b in body:
            who = "ANSWER" if e["type"] == "assistant" else asker(b.get("text") or "")
            if b.get("type") == "text" and who and clean(b["text"], 9):
                if steps:
                    out[-1:] = [*out[-1:], "  steps: " + " · ".join(steps[-12:]) + (f" ({len(steps)} in all)" if len(steps) > 12 else "")]
                    steps = []
                at = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).astimezone() if e.get("timestamp") else None
                out.append(f"{who} {at:%d %b %H:%M}\n" * bool(at) + clean(b["text"], {"ANSWER": 4000, "NOTICE": 200}.get(who, 1500)))
            elif b.get("type") == "tool_use":
                i = b.get("input") or {}
                steps.append(short(str(i.get("description") or i.get("title") or i.get("file_path") or b["name"].split("__")[-1]), 80))
                if b["name"] in ("AskUserQuestion", "ExitPlanMode"):
                    out.append("ASKS THE USER\n" + clean(json.dumps(i, ensure_ascii=False), 3000))
    if steps:
        out.append("  steps: " + " · ".join(steps[-12:]))
    starts = [i for i, x in enumerate(out) if x.startswith("REQUEST")]
    return out[starts[-count] if len(starts) >= count else 0:]


def show_turns(want, count):
    r = find(current()["rows"], want)
    print(f"{r['name']}  {r['id']}\nfolder: {r['folder']}   state: {WORDS[phase(r)]}, since {ago(r['since'])}")
    for o in r["outputs"]:
        print("made:", o["t"])
    path = transcript({"sessionId": r["id"]})["path"]
    print("\n" + "\n\n".join(turns(path, count)) if path else "this chat has no transcript yet")


def go(want):
    r = find(current()["rows"], want)
    if r["tab"]:
        cmux("rpc", "workspace.select", json.dumps({"workspace_id": r["ws"]}))
        cmux("rpc", "surface.focus", json.dumps({"surface_id": r["tab"], "workspace_id": r["ws"]}))
    elif r["app"]:
        subprocess.run(["open", "claude://code/continue?session=" + r["app"]])
    else:
        sys.exit("board: this chat has no tab. `claude attach " + r["id"][:8] + "` opens it if it runs in the background")
    print("on screen now:", r["name"])


def running():
    with open(LOCK, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except OSError:
            return True


def start():
    if os.environ.get("CMUX_SOCKET_CAPABILITY") and not running():
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "watch"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, cwd=DIR)


def listing():
    data, now = collect({**tabs(), "earlier": earlier()}), time.time()
    for r in data["rows"]:
        m = int((now - r["since"]) / 60)
        print(f"[{r['state']}] {r['name']}  ({r['place']}, {m} min{', ' + r['home'] if r['home'] else ''})")
        for k, v in (("asked", r["ask"]), ("now", r["doing"] if r["state"] == "works" else ""), ("said", r["said"]),
                     ("helpers", ", ".join(r["helpers"])), ("made", ", ".join(o["n"] for o in r["outputs"]))):
            if v:
                print(f"    {k}: {v}")
    for t in data["terminals"]:
        print(f"[terminal] {t['name']}")
    for x in data["earlier"]:
        print(f"[earlier] {x['n']}  ({x['note']}, {datetime.fromtimestamp(x['at']):%d %b %H:%M})")


def main(a):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    DIR.mkdir(exist_ok=True)
    if a == ["show"]:
        build(collect({**tabs(), "earlier": earlier()}))
        ON.touch()
        start()
        print("the board is the pinned workspace Sessions,", page())
    elif a == ["list"]:
        listing()
    elif a == ["build"]:
        build(collect({**tabs(), "earlier": earlier()}))
    elif a == ["start"]:
        ON.touch()
        start()
    elif a == ["session-start"]:  # from the hook: only for someone who uses the board
        if ON.exists():
            start()
    elif a == ["stop"]:
        ON.unlink(missing_ok=True)
        if running() and PID.exists():
            os.kill(int(PID.read_text()), signal.SIGTERM)
            PID.unlink(missing_ok=True)
    elif a == ["status"]:
        print("running" if running() else "not running", "" if ON.exists() else "(switched off)")
        if (DIR / "error.txt").exists():
            print("last error:", (DIR / "error.txt").read_text().strip())
    elif a == ["watch"]:
        watch()
    elif a[:1] == ["read"] and len(a) in (2, 3):
        show_turns(a[1], int(a[2]) if a[2:] else 2)
    elif a[:1] == ["log"] and len(a) < 3:
        history(float(a[1]) if a[1:] else 12)
    elif a[:1] == ["go"] and len(a) == 2:
        go(a[1])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
