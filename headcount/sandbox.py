"""Runs code written by a model. Assume it is hostile.

No network, no capabilities, no root, read-only disk, capped memory, CPU, process
count and time. The code sees a copy of its own files and nothing of the host.
"""
from __future__ import annotations

import io
import json
import subprocess
import tarfile
import uuid
from pathlib import PurePosixPath

APP_BOX = r'''
# Process 1 of the app's own container, so nothing the app does can kill it. It starts the app fresh
# on request and shows its output. It never holds the tests, and nothing it says decides a result.
import hmac, http.server, json, os, shutil, signal, subprocess, sys, threading

app, key, lock = None, None, threading.Lock()
threading.Timer(float(sys.argv[1]), os._exit, [0]).start()  # if whoever started this box dies, it still ends

def fresh(job):
    global app
    try: os.kill(-1, signal.SIGKILL)  # whatever the last app left running
    except ProcessLookupError: pass
    try:
        while True: os.waitpid(-1, 0)
    except ChildProcessError: pass
    for d in ("/app", "/tmp", "/dev/shm", "/dev/mqueue"):  # everywhere an app can write
        for f in os.scandir(d):
            if f.is_dir(follow_symlinks=False):
                subprocess.run(["chmod", "-R", "u+rwx", f.path], capture_output=True); shutil.rmtree(f.path)
            else: os.remove(f.path)
    subprocess.run(["ipcrm", "-a"], capture_output=True)
    for path, text in job["files"].items():
        os.makedirs(os.path.dirname(f"/app/{path}"), exist_ok=True)
        with open(f"/app/{path}", "w", encoding="utf-8", newline="") as f: f.write(text)
    with open("/tmp/app.txt", "w") as out:
        app = subprocess.Popen(job["entry"], cwd="/app", stdout=out, stderr=out, start_new_session=True,
                               env={**os.environ, "APP_SECRET": "sandbox-secret"})

class Desk(http.server.BaseHTTPRequestHandler):
    timeout = 10  # an app that calls here and says nothing blocks only itself
    def do_POST(self):
        global key
        body, sent = self.rfile.read(int(self.headers["Content-Length"])), self.headers.get("X-Key", "")
        with lock:
            key = key or sent  # set by the first call, before any app has run
            if not hmac.compare_digest(sent.encode(), key.encode()): return self.answer({"error": "wrong key"})
            try: fresh(json.loads(body)); error = ""
            except OSError as e: error = repr(e)
        self.answer({"error": error})
    def do_GET(self):
        try:
            with open("/tmp/app.txt", "rb") as f:
                f.seek(max(0, os.path.getsize("/tmp/app.txt") - 1500)); tail = f.read(1500).decode("utf-8", "replace")
        except OSError: tail = ""
        self.answer({"alive": app is not None and app.poll() is None, "output": tail})
    def answer(self, data):
        body = json.dumps(data).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *_): pass

http.server.ThreadingHTTPServer(("127.0.0.1", 47001), Desk).serve_forever()
'''

RUNNER = r'''
import http.client, importlib.util, json, os, signal, time, traceback
import client

JOB, KEY = open("/tmp/src/app.json").read(), open("/tmp/src/key").read()
report_to = os.fdopen(os.dup(1), "w")
os.environ["APP_SECRET"] = "sandbox-secret"  # the tests act for a client who was given it
os.dup2(os.open("/dev/null", os.O_WRONLY), 1)  # what a test prints may be the app's words, so it goes nowhere

def desk(method, body=None):
    c = http.client.HTTPConnection("127.0.0.1", 47001, timeout=20)
    c.request(method, "/", body, {"X-Key": KEY}); return json.loads(c.getresponse().read())

def output():
    try: return str(desk("GET")["output"])
    except Exception: return "the app's container stopped answering"

def start():
    try:
        if desk("POST", JOB)["error"]: return False
        for _ in range(100):
            if not desk("GET")["alive"]: return False
            try: client.call("GET", "/"); return True
            except (OSError, http.client.HTTPException): time.sleep(0.1)
    except Exception: pass
    return False

for _ in range(100):
    try: desk("GET"); break
    except OSError: time.sleep(0.1)
def run():  # the results live in here, not in the module, so that one test cannot rewrite what another one got
    up = start(); report = {"boots": up, "tests": {}, "app_output": output()}
    if up and os.path.exists("/tmp/src/test_app.py"):
        try:
            spec = importlib.util.spec_from_file_location("test_app", "/tmp/src/test_app.py")
            mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
            tests = [(n, f) for n, f in vars(mod).items() if n.startswith("test") and callable(f)]
        except BaseException as e:
            tests = []; report["test_file_error"] = repr(e)[:500]
        report["tests"].update({name: "not run: only the first 25 tests of a file run" for name, _ in tests[25:]})
        for name, fn in tests[:25]:
            try:
                client.last = None
                assert start(), "the app did not start again for this test"  # a fresh server and an empty database each time
                signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("test took over 15s")))
                signal.alarm(15); assert fn() is None, "a test must be a plain function that returns nothing"; report["tests"][name] = None
            except BaseException as e:
                tb = [f for f in traceback.extract_tb(e.__traceback__) if f.filename.endswith("test_app.py")]
                where = f" at: {tb[-1].line}" if tb else ""
                said = f" | the app's last answer: {client.last.status} {client.last.text[:200]!r}" if client.last else ""
                report["tests"][name] = f"{type(e).__name__}: {e}{where}"[:400] + said
            finally: signal.alarm(0)
            if report["tests"][name] and "Traceback" in (tail := output()): report["app_output"] = tail
    return report

report = run()
report_to.write(f"\n@@{KEY}@@" + json.dumps(report)); report_to.flush()
'''

CLIENT = r'''
"""call(method, path, json=, data=, headers=, files=) -> r.status, r.text, r.body, r.headers, r.json()"""
import json as _json, uuid, http.client
from urllib.parse import quote, urlencode

class Headers(dict):  # names in any case, as in HTTP
    def __getitem__(self, k): return super().__getitem__(k.lower())
    def __contains__(self, k): return super().__contains__(k.lower())
    def get(self, k, d=None): return super().get(k.lower(), d)

class Response:
    def __init__(self, r):
        self.status, self.body, self.headers = r.status, r.read(), Headers({k.lower(): v for k, v in r.getheaders()})
        self.cookies = "; ".join(v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie")
    @property
    def text(self): return self.body.decode("utf-8", "replace")
    def json(self): return _json.loads(self.body)

last = None  # the newest answer, so a failed test can say what the app really said

def call(method, path, json=None, data=None, headers=None, files=None):
    headers = dict(headers or {})
    if isinstance(data, (dict, list)) and files is not None:  # form fields next to a file travel in the same body
        fields = [(k, x) for k, v in (data.items() if isinstance(data, dict) else data) for x in (v if isinstance(v, (list, tuple)) else [v])]
        files = [(k, v if isinstance(v, str) else v.decode() if isinstance(v, bytes) else str(v)) for k, v in fields] + list(files.items() if isinstance(files, dict) else files)
    elif isinstance(data, (dict, list)):
        data = urlencode(data, doseq=True); headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif data is not None and files is not None: raise TypeError("with files=, data= must be a dict of form fields")
    body = data.encode() if isinstance(data, str) else data
    if json is not None:
        body = _json.dumps(json).encode(); headers.setdefault("Content-Type", "application/json")
    if files is not None:  # {"field": ("name.txt", b"bytes")} or a list of such pairs; plain str values are form fields
        b = uuid.uuid4().hex; body = b""
        for k, v in (files.items() if isinstance(files, dict) else files):
            if isinstance(v, str): body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            else: body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{v[0]}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + v[1] + b"\r\n"
        body += f"--{b}--\r\n".encode(); headers["Content-Type"] = f"multipart/form-data; boundary={b}"
    c = http.client.HTTPConnection("127.0.0.1", 5000, timeout=10)
    c.request(method, quote(path, safe="/?&=%:+,;@~.-_!$'()*[]"), body, headers)
    global last
    last = Response(c.getresponse())
    return last
'''


class Sandbox:
    def __init__(self, image: str, entry: list[str] | None = None, timeout: int = 240):
        self.image, self.entry, self.timeout = image, entry or ["python3", "app.py"], timeout

    def command(self, name: str, network: str, *how: str) -> list[str]:
        return ["docker", "run", "--rm", "--name", name, "--network", network, "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--user", "1000:1000", "--read-only",
                "--tmpfs", "/app:mode=1777,size=128m", "--tmpfs", "/tmp:mode=1777,size=128m",
                "--memory", "768m", "--memory-swap", "768m", "--cpus", "1", "--pids-limit", "128",
                "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", *how]

    def run(self, files: dict[str, str], tests: str | None) -> dict:
        """Returns {"boots": bool, "tests": {name: None if passed else error}, "app_output": str}.

        The app and the tests get a container each. They share a loopback with no way out and nothing else,
        so an app can answer the tests but cannot read them, change them or write the report.
        """
        name = f"headcount-{uuid.uuid4().hex[:12]}"
        key = uuid.uuid4().hex  # the app never sees it
        job = json.dumps({"files": {safe(p): c for p, c in files.items()}, "entry": self.entry})
        bundle = {"app.json": job, "runner.py": RUNNER, "client.py": CLIENT, "key": key, **({"test_app.py": tests} if tests else {})}
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w") as t:
            for path, text in bundle.items():
                info = tarfile.TarInfo(path)
                info.size, info.mode = len(data := text.encode()), 0o644
                t.addfile(info, io.BytesIO(data))
        try:
            app = subprocess.run(self.command(name, "none", "-d", "--entrypoint", "python3", self.image, "-c", APP_BOX, str(self.timeout + 60)), capture_output=True)
            if app.returncode:  # docker itself failed: never blame the agents for that
                raise RuntimeError(app.stderr.decode(errors="replace")[-500:])
            p = subprocess.run(self.command(f"{name}-tests", f"container:{name}", "-i", "--entrypoint", "sh", self.image, "-c",
                                            "mkdir /tmp/src && tar x -C /tmp/src && python3 /tmp/src/runner.py"),  # nothing of the host is mounted
                               input=tar.getvalue(), capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return {"boots": False, "tests": {}, "app_output": f"sandbox killed after {self.timeout}s"}
        finally:
            subprocess.run(["docker", "rm", "-f", name, f"{name}-tests"], capture_output=True)
        stdout, stderr = p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
        if p.returncode == 125:
            raise RuntimeError(stderr[-500:])
        _, mark, report = stdout.rpartition(f"\n@@{key}@@")
        if not mark:  # the runner died before it could report, so nothing passed
            return {"boots": False, "tests": {}, "app_output": f"the test runner died. {stderr[-1500:]}"}
        return json.loads(report)


def safe(path: str) -> str:
    """Paths come from a model, so refuse anything that would land outside the app folder."""
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or not p.name or "\\" in path or ":" in path:  # the last two escape on Windows
        raise ValueError(f"unsafe path from model: {path!r}")
    return str(p)
