"""python3 tests/test_place.py: where a new chat goes."""
import os, sys
from pathlib import Path
os.environ.setdefault("CMUX_WORKSPACE_ID", "w"); os.environ.setdefault("CMUX_SURFACE_ID", "s")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from session import place

assert place({"c": (197, 61)}, "c", []) == ("c", "right")                      # chat alone: side by side
assert place({"c": (98, 61)}, "c", []) == ("c", "down")                        # side pane open: below the chat
assert place({"c": (98, 30), "a": (98, 61)}, "c", ["a"]) == ("a", "down")      # chat already split: split the newest
assert place({"c": (98, 30), "a": (98, 30)}, "c", ["a"]) is None               # no room: a tab
print("ok")
