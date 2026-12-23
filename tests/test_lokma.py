"""python3 tests/test_lokma.py: a form from the first page to the answers, and who may not read it."""
import json, os, re, subprocess, sys, tempfile
from http.client import HTTPConnection
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
env = {**os.environ, "CMUXSCREEN_STATE": str(tmp / "state"), "PYTHONDONTWRITEBYTECODE": "1"}
SCRIPT = str(Path(__file__).parents[1] / "scripts/lokma.py")
form = tmp / "form.json"
form.write_text(json.dumps({"title": "Monthly report", "lang": "en", "questions": [
    {"id": "period", "ask": "Which month?", "options": ["November", "October"], "default": "October"},
    {"id": "why", "ask": "What for?", "type": "long", "if": {"period": "November"}},
    {"id": "tone", "ask": "Which tone?", "type": "text", "default": "plain"},
    {"id": "logo", "ask": "A new logo?", "type": "files"}]}))


def cli(*args):
    r = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env)
    return r.stdout + r.stderr


assert "ok, 4 questions" in cli("check", str(form))
broken = tmp / "broken.json"
broken.write_text('{"title": "x", "lang": "en", "questions": [{"ask": "One?", "type": "one", "options": ["only"]}]}')
assert "at least two options" in cli("check", str(broken))

# the language of the user: always named, and the buttons of a new one are translated once
english = json.loads(Path(SCRIPT).with_name("form-labels.json").read_text())
assert english["en"].keys() == english["tr"].keys()
german = {"title": "Bericht", "questions": [{"ask": "Welcher Monat?"}]}


def check(**more):
    path = tmp / "german.json"
    path.write_text(json.dumps({**german, **more}))
    return cli("check", str(path))


texts = {k: "ü " + v for k, v in english["en"].items()}
assert "lang is missing" in check() and "lang is missing" in check(lang="../de")
assert 'no button texts in "de"' in check(lang="de") and '"Send to Claude"' in check(lang="de")
assert "lost their {n} or {i}: q" in check(lang="de", labels={**texts, "q": "Frage"})
assert "ok" in check(lang="de", labels=texts) and "ok" in check(lang="de")
assert "ok" in check(lang="tr-TR") and "no button texts" in check(lang="fr")

run = subprocess.Popen([sys.executable, SCRIPT, "ask", str(form), "--no-open"], stdout=subprocess.PIPE, text=True, env=env)
port, token = re.search(r"127\.0\.0\.1:(\d+)/([\w-]+)/", run.stdout.readline()).groups()


def call(method, path, body=None, **headers):
    c = HTTPConnection("127.0.0.1", int(port), timeout=5)
    c.request(method, path, body, headers)
    r = c.getresponse()
    return r.status, r.read()


# only the page itself gets in: the secret in the address, the right host, no other site
assert call("GET", f"/{token}/")[0] == 200
assert call("GET", "/")[0] == call("GET", "/wrong/form")[0] == 404
assert call("GET", f"/{token}/form", Host="evil.example")[0] == 404
assert call("POST", f"/{token}/send", "{}", Origin="https://evil.example")[0] == 404
page = json.loads(call("GET", f"/{token}/form")[1])
assert page["form"]["title"] == "Monthly report" and page["labels"]["send"] == "Send to Claude"

# a file stays inside the folder of its form, whatever its name says
path = Path(json.loads(call("POST", f"/{token}/file/..%2F..%2Fevil.png", b"png")[1])["path"])
assert path.read_bytes() == b"png" and (tmp / "state/forms").resolve() in path.resolve().parents

answers = {"period": {"value": "November", "note": "Two days are missing"}, "tone": {"you_choose": True}, "logo": {"value": [str(path)]}}
assert call("POST", f"/{token}/save", json.dumps({"answers": answers}))[0] == 200
assert "draft" in cli("list")
assert call("POST", f"/{token}/send", json.dumps({"answers": answers, "extra": "Thanks"}))[0] == 200
out, _ = run.communicate(timeout=10)
assert run.returncode == 0
for part in ("November", "Note: Two days are missing", "What for?", "no answer", "YOU CHOOSE (your suggestion was: plain)", str(path), "Anything else: Thanks"):
    assert part in out, part
assert "sent" in cli("list") and (tmp / "state").stat().st_mode & 0o077 == 0
print("ok")
