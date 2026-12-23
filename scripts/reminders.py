#!/usr/bin/env python3
"""Reminders as cmux notifications.

  reminders.py remind <when> <text>   when: 14:30, "2027-01-31 09:00", +20m or +2h
  reminders.py list                   open reminders
  reminders.py done <id>              drop a reminder
  reminders.py start | stop | status  the background helper; stop also keeps it off until start

The helper starts with the first reminder, or with a new chat while reminders are open. It ends when cmux quits.
"""
import fcntl, json, os, re, signal, subprocess, sys, time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(os.environ.get("CMUXSCREEN_STATE") or Path.home() / ".local/state/cmux-screen")  # everything this plugin remembers
DIR = ROOT / "reminders"
REMINDERS, OFF, LOCK, PID, LOG = (DIR / n for n in ("reminders.json", "off", "watch.lock", "watch.pid", "log.txt"))
told = set()  # what macOS had to say because cmux would not


def read():
    try:
        return json.loads(REMINDERS.read_text())
    except (OSError, ValueError):
        return []


@contextmanager
def change():
    """The list, to change in place. The helper and several chats write it, so one at a time."""
    with open(DIR / "write.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        items = read()
        yield items
        tmp = REMINDERS.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1))
        tmp.replace(REMINDERS)


def log(msg):
    old = LOG.read_text().splitlines()[-300:] if LOG.exists() else []
    LOG.write_text("\n".join([*old, f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"]) + "\n")


def cmux(*args):
    """As nobody in particular: the chat that started the helper may be closed long before the helper ends,
    and cmux would still answer for that chat's workspace."""
    env = {k: v for k, v in os.environ.items() if k not in ("CMUX_WORKSPACE_ID", "CMUX_TAB_ID", "CMUX_SURFACE_ID", "CMUX_PANEL_ID")}
    try:
        return subprocess.run(["cmux", *args], capture_output=True, text=True, timeout=20, env={**env, "CMUX_QUIET": "1"})
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(args, 1, "", str(e))


def notify(title, body):
    here = re.search(r"workspace:\d+|[0-9A-F-]{36}", cmux("current-workspace").stdout)
    r = cmux("notify", "--title", title, "--body", body, *(["--workspace", here[0]] if here else []))
    log(f"notify {'ok' if r.returncode == 0 else 'FAILED ' + r.stderr.strip()}: {title}")
    if r.returncode and title not in told:  # once by way of macOS, which may have it muted: so the reminder stays open
        told.add(title)
        subprocess.run(["osascript", "-e", "on run a", "-e", "display notification (item 2 of a) with title (item 1 of a)", "-e", "end run", title, body],
                       capture_output=True, timeout=20)
    return r.returncode == 0


def when(text):
    now = datetime.now()
    if m := re.fullmatch(r"\+(\d+)([mh])", text):
        return now + timedelta(**{"minutes" if m[2] == "m" else "hours": int(m[1])})
    if re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", text):
        t = datetime.strptime(text, "%H:%M")
        at = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        return at if at > now else at + timedelta(days=1)
    try:
        at = datetime.strptime(text, "%Y-%m-%d %H:%M")
    except ValueError:
        sys.exit('reminders: write the time as 14:30, "2027-01-31 09:00", +20m or +2h')
    if at <= now:
        sys.exit(f"reminders: {text} is in the past")
    return at


def due(r):
    """The helper looks every 20 seconds, so after five minutes something is wrong or cmux was closed."""
    late = (datetime.now() - datetime.fromisoformat(r["at"])).total_seconds() > 300
    return r["at"].replace("T", " ") + (" OVERDUE, it did not ring" if late else "")


def line(r):
    return f"[{r['id']}] {due(r)}  {r['text']}"


def fire():
    """Rings what is due. A reminder leaves the list only when cmux took the notification."""
    now = datetime.now()
    for r in read():
        at = datetime.fromisoformat(r["at"])
        if at <= now and notify(r["text"], f"Was due at {at:%H:%M}, {at:%Y-%m-%d}" if (now - at).total_seconds() > 300 else "Reminder"):
            with change() as items:
                items[:] = [x for x in items if x["id"] != r["id"]]


def watch():
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    PID.write_text(str(os.getpid()))
    log("helper started")
    misses = 0
    while not OFF.exists() and os.path.exists(__file__):  # an update keeps the old copy for days, so nothing is missed
        misses = 0 if cmux("ping").returncode == 0 else misses + 1
        if misses >= 5:
            log("cmux is gone, helper stops")
            break
        if not misses:
            try:
                fire()
            except Exception as e:  # one bad round must not end the reminders
                log(f"round FAILED: {type(e).__name__} {e}")
        time.sleep(20)
    PID.unlink(missing_ok=True)


def running():
    with open(LOCK, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except OSError:
            return True


def start():
    """True if the helper runs. cmux talks only to processes that were started inside it."""
    if running():
        return True
    if not os.environ.get("CMUX_SOCKET_CAPABILITY"):
        return False
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "watch"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, cwd=DIR)
    return True


def main(a):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    DIR.mkdir(exist_ok=True)
    if a[:1] == ["remind"] and len(a) > 2:
        at = when(a[1]).isoformat(timespec="minutes")
        with change() as items:
            r = {"id": max([x["id"] for x in items], default=0) + 1, "at": at, "text": " ".join(a[2:])}
            items.append(r)
        print(line(r))
        if OFF.exists():
            print("It will not ring: the helper is switched off. `start` switches it on.")
        elif not start():
            print("It will not ring yet: this shell is not inside cmux. A new Claude chat in cmux starts the helper.")
    elif a == ["list"]:
        print("\n".join(line(r) for r in sorted(read(), key=lambda r: r["at"])) or "no open reminders")
    elif a[:1] == ["done"] and len(a) == 2:
        with change() as items:
            gone = [r for r in items if str(r["id"]) == a[1]]
            items[:] = [r for r in items if r not in gone]
        print("dropped " + line(gone[0]) if gone else f"no open reminder has the id {a[1]}")
    elif a == ["start"]:
        OFF.unlink(missing_ok=True)
        print("running" if start() else "not running: start it from a shell inside cmux")
    elif a == ["session-start"]:  # from the hook: respects stop, tells Claude what is open
        open_ones = sorted(read(), key=lambda r: r["at"])
        if os.environ.get("CMUX_WORKSPACE_ID") and open_ones and not OFF.exists():
            start()
            if not os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk"):  # a script's run has no use for them
                print("The user's open reminders (cmux-screen plugin): " + "; ".join(f"{due(r)} {r['text']}" for r in open_ones[:5]))
    elif a == ["stop"]:
        OFF.touch()
        if running() and PID.exists():
            os.kill(int(PID.read_text()), signal.SIGTERM)
            PID.unlink(missing_ok=True)
    elif a == ["status"]:
        print("running" if running() else "not running", "(switched off)" if OFF.exists() else "")
        print("\n".join(LOG.read_text().splitlines()[-5:]) if LOG.exists() else "")
    elif a == ["watch"]:
        watch()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
