"""python3 tests/test_session.py: a new chat and a fork get a pane. A stand-in for cmux keeps the panes."""
import json, os, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update(CMUXSCREEN_STATE=str(tmp / "state"), CLAUDE_CONFIG_DIR=str(tmp / "claude"), CMUX_WORKSPACE_ID="w", CMUX_SURFACE_ID="me")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import session, stage

surfaces, commands = ["me"], []


def cmux(*args):
    if args[0] == "tree":
        panes = [{"id": f"p-{k}", "ref": f"pane:{k}", "surfaces": [{"id": k, "ref": f"surface:{k}", "type": "terminal", "title": k}]} for k in surfaces]
        return json.dumps({"windows": [{"workspaces": [{"id": "w", "ref": "workspace:1", "panes": panes}]}]})
    if args[0] == "list-panes":
        return json.dumps({"panes": [{"id": f"p-{k}", "columns": 200, "rows": 60, "surface_ids": [k]} for k in surfaces]})
    assert args[args.index("--focus") + 1] == "false"  # the user is typing
    commands.append(args[args.index("--command") + 1])
    surfaces.append(f"new{len(surfaces)}")
    return ""


session.cmux = stage.cmux = cmux

# a fresh chat: its prompt travels in a private file, not on the command line
session.new("My  chat", str(tmp), "a long prompt")
assert "a long prompt" not in commands[0]
file = Path(commands[0].split()[-1])
assert json.loads(file.read_text()) == {"cwd": str(tmp.resolve()), "title": "My chat", "prompt": "a long prompt"}
assert file.stat().st_mode & 0o077 == 0 and (tmp / "state").stat().st_mode & 0o077 == 0

# in the new pane it becomes that chat, and the file is gone
became = []
session.os.execvp = lambda name, argv: became.append(argv)
session.run(str(file))
assert became == [["claude", "--name", "My chat", "--", "a long prompt"]] and not file.exists()

# the fork of this chat, once, with the time as Claude Code writes it
job = tmp / "claude/jobs/0123abcd"
job.mkdir(parents=True)
at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
(job / "state.json").write_text(json.dumps({"createdAt": at, "forkParentSessionId": "parent"}))
session.fork("parent")
assert commands[1] == "claude attach 0123abcd"
assert json.loads(session.note("0123abcd").read_text()) == {"surface": "new2", "workspace": "w"}
session.time.sleep = lambda s: None
session.fork("parent")
assert len(commands) == 2
print("ok")
