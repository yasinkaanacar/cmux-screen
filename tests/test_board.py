"""python3 tests/test_board.py: which chats wait for a word, what goes into the log, and turns in the right order."""
import json, os, sys, tempfile
from pathlib import Path
tmp = Path(tempfile.mkdtemp())
os.environ["CMUXSCREEN_STATE"] = str(tmp / "state")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import board

assert board.question("Done, all tests pass.\n\nShall I write the ticket?") == "Shall I write the ticket?"
assert board.question("Why did it fail? The key was old.") == ""      # asked and answered
assert board.question("Is it live?\n\nYes, since 09:00.") == ""
assert board.question("") == ""

board.LOG = tmp / "log.jsonl"
chat = {"id": "a", "name": "A", "place": "repo", "ask": "do it", "said": "Done.", "state": "idle", "background": False}
seen = board.note(None, [chat])                                          # the first look is no event
seen = board.note(seen, [{**chat, "state": "works", "ask": "and this"}])
seen = board.note(seen, [{**chat, "state": "works", "background": True, "ask": "and this"}])
seen = board.note(seen, [{**chat, "state": "works", "ask": "and this"}])  # same request: nobody typed
board.note(seen, [])
assert [e["what"] for e in board.events(0)] == ["started", "answered", "woke up by itself", "closed"]

def entry(kind, uuid, at, text, **more):
    return json.dumps({"type": kind, "uuid": uuid, "timestamp": f"2026-12-23T{at}:00Z", "message": {"content": [{"type": "text", "text": text}]}, **more})
log = tmp / "chat.jsonl"
log.write_text("\n".join([entry("user", "1", "08:00", "first"), entry("assistant", "2", "08:01", "one"), entry("user", "3", "09:00", "second"),
                          entry("user", "9", "08:30", "summary", isCompactSummary=True), entry("user", "3", "09:00", "second"),
                          entry("assistant", "4", "09:01", "token: abcdef123456")]))
last = board.turns(log, 1)
assert [x.split()[0] for x in last] == ["REQUEST", "ANSWER"] and "second" in last[0] and "abcdef" not in last[1]

# the helper is for someone who uses the board: a new chat alone starts nothing
os.environ["CMUX_SOCKET_CAPABILITY"] = "test"
started = []
board.start = lambda: started.append(1)
board.main(["session-start"])
assert not started
board.main(["start"])
board.main(["session-start"])
assert len(started) == 2
board.main(["stop"])
board.main(["session-start"])
assert len(started) == 2

# an uninstalled plugin stops reading chats, although its files are still there
copy = tmp / "copy"
assert not board.installed(copy)
copy.mkdir()
assert board.installed(copy) and board.installed()
(copy / ".orphaned_at").touch()
assert not board.installed(copy)
print("ok")
