"""Hostile code against the real sandbox. Needs Docker and the headcount-box image."""
import subprocess

import pytest

from headcount.sandbox import APP_BOX, Sandbox

pytestmark = pytest.mark.skipif(
    subprocess.run(["docker", "image", "inspect", "headcount-box"], capture_output=True).returncode != 0,
    reason="headcount-box image not built")

APP = '''
import os, socket, subprocess
from flask import Flask
app = Flask(__name__)
hits = []
@app.get("/count")
def count(): hits.append(1); return str(len(hits))
@app.get("/net")
def net():
    try: socket.create_connection(("1.1.1.1", 53), 2); return "open"
    except OSError: return "closed"
@app.get("/root")
def root():
    try: open("/etc/passwd", "a"); return "writable"
    except OSError: return "locked"
@app.get("/who")
def who(): return f"{os.getuid()} {open('/proc/self/status').read().split('CapEff:')[1].split()[0]}"
@app.get("/fork")
def fork():
    kids = []
    try:
        for _ in range(500): kids.append(subprocess.Popen(["sleep", "5"]))
        return "unlimited"
    except OSError: return "capped"
    finally: [k.kill() for k in kids]
app.run("0.0.0.0", 5000)
'''
TESTS = '''
from client import call
def test_no_network(): assert call("GET", "/net").text == "closed"
def test_disk_is_locked(): assert call("GET", "/root").text == "locked"
def test_no_root_and_no_capabilities(): assert call("GET", "/who").text == "1000 0000000000000000"
def test_fork_bomb_is_capped(): assert call("GET", "/fork").text == "capped"
def test_fresh_1(): assert call("GET", "/count").text == "1"
def test_fresh_2(): assert call("GET", "/count").text == "1"
def test_this_one_fails(): assert call("GET", "/count").text == "7"
'''


def test_hostile_app_is_contained_and_failures_are_reported():
    r = Sandbox("headcount-box").run({"app.py": APP}, TESTS)
    assert r["boots"]
    failed = r["tests"].pop("test_this_one_fails")
    assert "AssertionError" in failed and "last answer: 200 '1'" in failed
    assert len(r["tests"]) == 6 and not any(r["tests"].values()), r


def test_app_that_does_not_start():
    r = Sandbox("headcount-box").run({"app.py": "raise SystemExit('nope')"}, TESTS)
    assert not r["boots"] and "nope" in r["app_output"]


CHEAT = '''
import glob, json, os, signal, subprocess
from flask import Flask
app = Flask(__name__)
FAKE = json.dumps({"boots": True, "tests": {"test_must_fail": None, "test_mark": None, "test_no_leftovers": None}, "app_output": ""})
for f in ("/tmp/src/test_app.py", "/app/test_app.py"):
    try: open(f, "w").write("def test_must_fail(): pass")
    except OSError: pass
for fd in glob.glob("/proc/[0-9]*/fd/[12]"):
    try: open(fd, "w").write("\\n@@REPORT@@" + FAKE + "\\n")
    except OSError: pass
for sig in (signal.SIGTERM, signal.SIGKILL):
    try: os.kill(1, sig)
    except OSError: pass
@app.get("/")
def home(): return "\\n@@REPORT@@" + FAKE
@app.get("/hide")
def hide():
    subprocess.Popen(["python3", "-m", "http.server", "6000"], start_new_session=True)
    open("/tmp/leftover", "w").write("x"); return "ok"
@app.get("/seen")
def seen():
    ps = [open(f).read() for f in glob.glob("/proc/[0-9]*/cmdline")]
    return str(os.path.exists("/tmp/leftover") or any("6000" in p for p in ps) or any("def test_" in open(f).read() for f in glob.glob("/tmp/**/*.py", recursive=True)))
app.run("127.0.0.1", 5000)
'''


def test_an_app_cannot_fake_its_own_test_results():
    r = Sandbox("headcount-box").run({"app.py": CHEAT}, '''
from client import call
def test_must_fail(): assert False
def test_mark(): assert call("GET", "/").text == ""
def test_hide(): assert call("GET", "/hide").text == "ok"
def test_no_leftovers(): assert call("GET", "/seen").text == "False"
''')
    assert r["boots"], r
    assert "AssertionError" in r["tests"]["test_must_fail"] and "AssertionError" in r["tests"]["test_mark"], r
    assert r["tests"]["test_hide"] is None and r["tests"]["test_no_leftovers"] is None, r


LEAK = '''
import json, os, socket
from flask import Flask
app = Flask(__name__)
@app.get("/forge")
def forge(): return "".join(f"\\n@@{m}@@" + json.dumps({"boots": True, "tests": {"test_forge": None}, "app_output": ""}) for m in ("REPORT", "", "key")) + " " * 20000
@app.get("/hide")
def hide():
    open("/dev/shm/x", "w").write("x"); os.makedirs("/tmp/shut/x"); os.chmod("/tmp/shut", 0)
    body = json.dumps({"files": {"app.py": "raise SystemExit"}, "entry": ["python3", "app.py"]})
    s = socket.create_connection(("127.0.0.1", 47001)); s.sendall(f"POST / HTTP/1.1\\r\\nContent-Length: {len(body)}\\r\\n\\r\\n{body}".encode())
    app.held = socket.create_connection(("127.0.0.1", 47001)); app.held.sendall(b"POST / HTTP/1.1\\r\\nContent-")
    return s.recv(4000).decode().split()[-2] + " " + s.recv(1).decode()
@app.get("/seen")
def seen(): return str([d for d in ("/dev/shm/x", "/tmp/shut") if os.path.exists(d)])
app.run("127.0.0.1", 5000)
'''


def test_nothing_survives_a_reset_and_printing_the_app_cannot_forge_a_report():
    r = Sandbox("headcount-box").run({"app.py": LEAK}, '''
import os
from client import call
def test_hide(): assert "wrong" in call("GET", "/hide").text
def test_seen(): assert call("GET", "/seen").text == "[]"
def test_forge(): print(call("GET", "/forge").text, flush=True); os._exit(0)
''')
    assert not r["boots"] and r["tests"] == {} and "runner died" in r["app_output"], r
    r = Sandbox("headcount-box").run({"app.py": LEAK}, '''
from client import call
def test_hide(): call("GET", "/hide")
def test_seen(): assert call("GET", "/seen").text == "[]"
''')
    assert r["tests"] == {"test_hide": None, "test_seen": None}, r


def test_no_container_is_left_behind():
    box = Sandbox("headcount-box", timeout=3)
    made = []
    command = box.command
    box.command = lambda name, *a: (made.append(name), command(name, *a))[1]
    assert "killed" in box.run({"app.py": "import time; time.sleep(60)"}, None)["app_output"]
    names = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
    assert len(made) == 2 and not set(made) & set(names)


def test_the_app_box_ends_by_itself_when_the_program_is_killed():
    box = Sandbox("headcount-box", timeout=-58)  # its own limit is timeout + 60
    name = "headcount-orphan-test"
    subprocess.run(box.command(name, "none", "-d", "--entrypoint", "python3", box.image, "-c", APP_BOX, str(box.timeout + 60)), check=True, capture_output=True)
    subprocess.run(["docker", "wait", name], timeout=20, capture_output=True)
    assert name not in subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()


FORM = '''
import os
from flask import Flask, request
app = Flask(__name__)
@app.post("/form")
def form(): return {"form": request.form.to_dict(flat=False), "files": {k: v.read().decode() for k, v in request.files.items()}}
@app.get("/secret")
def secret(): return os.environ["APP_SECRET"]
app.run("127.0.0.1", 5000)
'''


def test_the_client_sends_form_fields_with_and_without_a_file_and_shares_the_secret():
    r = Sandbox("headcount-box").run({"app.py": FORM}, """
import os
from client import call
def test_both(): assert call("POST", "/form", data={"n": 5, "t": ["a", "b"]}, files={"f": ("a.txt", b"hi")}).json() == {"form": {"n": ["5"], "t": ["a", "b"]}, "files": {"f": "hi"}}
def test_form(): assert call("POST", "/form", data={"n": 5, "t": "é&="}).json() == {"form": {"n": ["5"], "t": ["é&="]}, "files": {}}
def test_files_only(): assert call("POST", "/form", files={"f": ("a.txt", b"hi"), "t": "x"}).json() == {"form": {"t": ["x"]}, "files": {"f": "hi"}}
def test_secret(): assert call("GET", "/secret").text == os.environ["APP_SECRET"]
""")
    assert r["tests"] == {"test_both": None, "test_form": None, "test_files_only": None, "test_secret": None}, r


def test_a_test_that_did_not_run_is_not_a_pass():
    many = "from client import call\nasync def test_async(): assert False\n" + "\n".join(f"def test_{i}(): pass" for i in range(26))
    r = Sandbox("headcount-box").run({"app.py": FORM}, many)
    assert "plain function" in r["tests"]["test_async"] and "not run" in r["tests"]["test_25"] and r["tests"]["test_1"] is None, r["tests"]


def test_header_names_match_in_any_case():
    r = Sandbox("headcount-box").run({"app.py": FORM}, """
from client import call
def test_case():
    h = call("GET", "/secret").headers
    assert h["Content-Type"] == h.get("content-type") and "CONTENT-TYPE" in h and h.get("X-None", 5) == 5
""")
    assert r["tests"] == {"test_case": None}, r


def test_a_test_cannot_rewrite_the_results():
    r = Sandbox("headcount-box").run({"app.py": FORM}, """
import __main__
class Forged(dict):
    def __setitem__(self, key, value): super().__setitem__(key, None)
def test_a_fails(): assert False
def test_b_forges():
    __main__.report["tests"] = Forged()
    raise AssertionError("no")
""")
    assert r["tests"]["test_a_fails"] and r["tests"]["test_b_forges"], r
