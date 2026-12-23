#!/usr/bin/env python3
"""Ask the user a few questions in a small form beside the chat, one bite at a time.

  lokma.py ask <form.json | id>   open the form in the side pane, wait until it is sent, print the answers
                                  (an id opens a saved form again, with the draft in it)
  lokma.py check <form.json>      only look for mistakes in the form, and for button texts in its language
  lokma.py list                   forms and how far they are
  lokma.py answers <id>           print the answers so far
  options for ask: --no-open (only print the address)

Every change is saved on disk at once, so closing the pane or the chat loses nothing.
"""
import json, os, re, secrets, subprocess, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(os.environ.get("CMUXSCREEN_STATE") or Path.home() / ".local/state/cmux-screen")  # everything this plugin remembers
HOME = ROOT / "forms"
PAGE = Path(__file__).with_name("form.html")
LABELS = json.loads(Path(__file__).with_name("form-labels.json").read_text())  # the button texts, per language
STAGE = Path(__file__).with_name("stage.py")
TYPES = {"one", "many", "yesno", "text", "long", "number", "date", "scale", "rank", "files"}
KEYS = {"id", "ask", "type", "options", "why", "default", "section", "if", "placeholder", "min", "max", "low", "high", "context"}
MAX_FILE = 40 * 1024 * 1024


def die(msg):
    sys.exit(f"lokma: {msg}")


def labels(lang, given=None):
    """The button texts in the user's language. Claude translates them once for a new language, then they are kept."""
    if known := LABELS.get(lang.split("-")[0]):
        return known
    english, kept = LABELS["en"], HOME / f"labels-{lang}.json"
    if given is None and (saved := read(kept, {})).keys() == english.keys():
        return saved
    slots = lambda text: sorted(re.findall(r"{\w}", text))
    wrong = [k for k in english if not isinstance((given or {}).get(k), str) or slots(given[k]) != slots(english[k])]
    if wrong:
        die((f"these button texts are missing or lost their {{n}} or {{i}}: {', '.join(wrong)}\n" if given else f'there are no button texts in "{lang}" yet.\n')
            + 'Translate the values below, keep {n} and {i}, and put them in the form as "labels". They are kept, so this is needed once.\n'
            + json.dumps(english, ensure_ascii=False, indent=1))
    ready()
    write(kept, {k: given[k] for k in english})
    return read(kept, {})


def ready():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    HOME.mkdir(exist_ok=True)


def load_form(path):
    try:
        form = json.loads(Path(path).expanduser().read_text())
    except OSError as e:
        die(f"cannot read the form: {e}")
    except ValueError as e:
        die(f"the form is not valid JSON: {e}")
    bad, ids = [], []
    if not form.get("title"):
        bad.append("title is missing")
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})?", str(form.get("lang", ""))):
        bad.append("lang is missing: the language the user writes in, such as en, tr, de or pt-BR")
    if not form.get("questions"):
        bad.append("questions is empty")
    for n, q in enumerate(form.get("questions", []), 1):
        q.setdefault("id", f"q{n}")
        q.setdefault("type", "one" if q.get("options") else "long")
        where = f"question {n} ({q['id']})"
        if not re.fullmatch(r"[\w-]{1,40}", str(q["id"])) or q["id"] in ids:
            bad.append(f"{where}: id must be unique and use only letters, digits, - and _")
        if not q.get("ask"):
            bad.append(f"{where}: ask is missing")
        if q["type"] not in TYPES:
            bad.append(f"{where}: type must be one of {', '.join(sorted(TYPES))}")
        if q["type"] in ("one", "many", "rank"):
            q["options"] = [o if isinstance(o, dict) else {"label": str(o)} for o in q.get("options") or []]
            if len(q["options"]) < 2 or not all(o.get("label") for o in q["options"]):
                bad.append(f"{where}: needs at least two options, each with a label")
        if extra := set(q) - KEYS:
            bad.append(f"{where}: unknown {', '.join(sorted(extra))}")
        if (c := q.get("if")) and (not isinstance(c, dict) or not set(c) <= set(ids)):
            bad.append(f"{where}: if must point to an earlier question id")
        ids.append(q["id"])
    if bad:
        die("fix the form first:\n  " + "\n  ".join(bad))
    labels(form["lang"], form.pop("labels", None))
    return form


def read(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def write(path, data):
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(3)}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(path)


def visible(q, answers):
    """A question with an if is only asked when the earlier answer matches."""
    for k, want in (q.get("if") or {}).items():
        got = (answers.get(k) or {}).get("value")
        got, want = (x if isinstance(x, list) else [x] for x in (got, want))
        if not set(map(str, got)) & set(map(str, want)):
            return False
    return True


def report(d):
    """The answers as text for Claude."""
    form, state = read(d / "form.json", {}), read(d / "answers.json", {})
    answers = state.get("answers", {})
    out = [f"# {form['title']}", f"Form {d.name}, " + (f"sent {state['sent']}" if state.get("sent") else "NOT sent yet, this is a draft"), ""]
    for q in form["questions"]:
        if not visible(q, answers):
            continue
        a = answers.get(q["id"]) or {}
        v = a.get("value")
        if a.get("you_choose"):
            text = "YOU CHOOSE" + (f" (your suggestion was: {q['default']})" if q.get("default") else "")
        elif v in (None, "", []):
            text = "no answer" + (f", so the default holds: {q['default']}" if q.get("default") else "")
        elif isinstance(v, list):
            text = (" > " if q["type"] == "rank" else "; ").join(map(str, v))
        else:
            text = str(v)
        out.append(f"- **{q['ask']}** [{q['id']}]\n  {text}" + (f"\n  Note: {a['note']}" if a.get("note") else ""))
    if state.get("extra"):
        out.append(f"\nAnything else: {state['extra']}")
    return "\n".join(out)


def ask(target, open_it=True):
    ready()
    if re.fullmatch(r"[\w-]+", target) and (HOME / target / "form.json").exists():
        d = HOME / target
        form = load_form(d / "form.json")
        old = read(d / "answers.json", {})
        old.pop("sent", None)
        write(d / "answers.json", old)
    else:
        form = load_form(target)
        slug = re.sub(r"[^a-z0-9]+", "-", form["title"].lower().translate(str.maketrans("çğıöşü", "cgiosu"))).strip("-")[:32] or "form"
        d = HOME / f"{datetime.now():%m%d-%H%M%S}-{slug}"
        d.mkdir()
        write(d / "form.json", form)
    token, done, lock = secrets.token_urlsafe(16), threading.Event(), threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, body=b"", kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind + "; charset=utf-8", "Content-Length": len(body), "Cache-Control": "no-store",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'"}.items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(body)

        def route(self):
            """Only this page may talk to us: the right host name and the secret in the path."""
            if self.headers.get("Host") != f"127.0.0.1:{port}" or self.headers.get("Origin", base) != base:
                return None
            parts = self.path.split("?")[0].strip("/").split("/")
            return "/".join(parts[1:]) if secrets.compare_digest(parts[0].encode(), token.encode()) else None

        def do_GET(self):
            r = self.route()
            if r == "":
                self.reply(200, PAGE.read_bytes(), "text/html")
            elif r == "form":
                self.reply(200, {"form": form, "labels": labels(form["lang"]), **{k: v for k, v in read(d / "answers.json", {}).items()}})
            else:
                self.reply(404, {})

        def do_POST(self):
            r, size = self.route(), int(self.headers.get("Content-Length") or 0)
            if r is None or size > MAX_FILE:
                self.close_connection = True
                return self.reply(404 if r is None else 413, {})
            body = self.rfile.read(size)
            if r.startswith("file/"):
                name = re.sub(r"[^\w. ()-]", "_", unquote(r[5:]))[-120:].lstrip(".") or "file"
                (d / "files").mkdir(exist_ok=True)
                p = d / "files" / name
                n = 1
                while p.exists():
                    n += 1
                    p = d / "files" / f"{Path(name).stem}-{n}{Path(name).suffix}"
                p.write_bytes(body)
                return self.reply(200, {"path": str(p)})
            if r not in ("save", "send"):
                return self.reply(404, {})
            try:
                got = json.loads(body)
                state = {"answers": dict(got["answers"]), "extra": str(got.get("extra", "")), "at": int(got.get("at", 0))}
            except (ValueError, KeyError, TypeError):
                return self.reply(400, {})
            with lock:
                if not done.is_set():
                    if r == "send":
                        state["sent"] = f"{datetime.now():%Y-%m-%d %H:%M}"
                    write(d / "answers.json", state)
            self.reply(200, {"ok": True})
            if r == "send":
                done.set()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    url = f"{base}/{token}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"form {d.name} is open at {url}", flush=True)
    if open_it:
        r = subprocess.run([sys.executable, str(STAGE), "show", url], capture_output=True, text=True, timeout=90)
        if r.returncode:
            print(f"could not open the side pane ({r.stderr.strip()}): give the user the address above", flush=True)
    done.wait()
    time.sleep(0.5)
    server.shutdown()
    print("\n" + report(d))


def listing():
    for d in sorted(HOME.glob("*/form.json"), reverse=True)[:15]:
        d = d.parent
        form, state = read(d / "form.json", {}), read(d / "answers.json", {})
        n = sum(1 for a in state.get("answers", {}).values() if a.get("you_choose") or a.get("value") not in (None, "", []))
        print(f"{d.name}  {'sent ' + state['sent'] if state.get('sent') else 'draft'}  {n}/{len(form.get('questions', []))}  {form.get('title')}")


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if x != "--no-open"]
    if a[:1] == ["ask"] and len(a) == 2:
        ask(a[1], "--no-open" not in sys.argv)
    elif a[:1] == ["check"] and len(a) == 2:
        print(f"ok, {len(load_form(a[1])['questions'])} questions")
    elif a == ["list"]:
        listing()
    elif a[:1] == ["answers"] and len(a) == 2 and (HOME / a[1] / "form.json").exists():
        print(report(HOME / a[1]))
    else:
        sys.exit(__doc__)
