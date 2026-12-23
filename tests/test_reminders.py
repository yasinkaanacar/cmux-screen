"""python3 tests/test_reminders.py: times, the list, and what rings. A stand-in for cmux takes the notifications."""
import os, subprocess, sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["CMUXSCREEN_STATE"] = str(tmp / "state")
os.environ.pop("CMUX_SOCKET_CAPABILITY", None)  # so nothing here starts the real helper
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import reminders

SCRIPT = reminders.__file__


def cli(*args, **env):
    r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env={**os.environ, **env})
    return r.stdout + r.stderr


# times
now = datetime.now()
assert timedelta(minutes=19) < reminders.when("+20m") - now < timedelta(minutes=21)
assert now < reminders.when("00:00") <= now + timedelta(days=1)
for bad in ("tomorrow", "25:00", "2020-01-01 09:00"):
    try:
        reminders.when(bad)
    except SystemExit:
        continue
    raise AssertionError(bad)

# the list
assert cli("list").strip() == "no open reminders"
assert "[1]" in cli("remind", "+1h", "Call", "the", "bank")
assert "will not ring yet" in cli("remind", "+2h", "Water the plants")
assert "Call the bank" in cli("list") and "Water the plants" in cli("list")
assert "dropped [2]" in cli("done", "2") and "no open reminder" in cli("done", "2")

# a new chat hears what is open, a script's run and a shell outside cmux do not
assert "Call the bank" in cli("session-start", CMUX_WORKSPACE_ID="w", CLAUDE_CODE_ENTRYPOINT="cli")
assert cli("session-start", CMUX_WORKSPACE_ID="w", CLAUDE_CODE_ENTRYPOINT="sdk-cli") == ""
assert cli("session-start", CMUX_WORKSPACE_ID="") == ""

# ringing
rung, works = [], True


def cmux(*args):
    if args[0] == "notify":
        rung.append(args[2])
        if len(rung) == 2:  # a chat adds one while the helper is busy: it must survive
            cli("remind", "+3h", "Added meanwhile")
    return subprocess.CompletedProcess(args, 0 if works else 1, "", "")


reminders.cmux = cmux
with reminders.change() as items:
    items.append({"id": 9, "at": (now - timedelta(hours=1)).isoformat(timespec="minutes"), "text": "Overdue"})
works = False
reminders.fire()
assert rung == ["Overdue"] and "Overdue" in cli("list")  # cmux did not take it: it stays
works = True
reminders.fire()
reminders.fire()
assert rung == ["Overdue", "Overdue"]
assert "Overdue" not in cli("list") and "Added meanwhile" in cli("list") and "Call the bank" in cli("list")
assert (tmp / "state").stat().st_mode & 0o077 == 0
print("ok")
