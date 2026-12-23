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

RUNNER = r'''
import importlib.util, json, os, shutil, signal, subprocess, sys, time, traceback, urllib.request
import client

def start():
    shutil.rmtree("/app/run", ignore_errors=True)
    shutil.copytree("/tmp/src/app", "/app/run")
    out = open("/tmp/app.txt", "w")
    p = subprocess.Popen(ENTRY, cwd="/app/run", stdout=out, stderr=out, start_new_session=True,
                         env={**os.environ, "APP_SECRET": "sandbox-secret"})
    for _ in range(100):
        if p.poll() is not None: break
        try: client.call("GET", "/"); return p, True
        except OSError: time.sleep(0.1)
    return p, False

def stop(p):
    try: os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError: pass
    p.wait()

ENTRY = json.load(open("/tmp/src/entry.json"))
p, up = start(); stop(p)
report = {"boots": up, "tests": {}, "app_output": open("/tmp/app.txt").read()[-1500:]}
if up and os.path.exists("/tmp/src/test_app.py"):
    try:
        spec = importlib.util.spec_from_file_location("test_app", "/tmp/src/test_app.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        tests = [(n, f) for n, f in vars(mod).items() if n.startswith("test") and callable(f)]
    except BaseException as e:
        tests = []; report["test_file_error"] = repr(e)[:500]
    for name, fn in tests[:25]:
        p, ok = start()  # every test gets a fresh server and an empty database
        try:
            signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("test took over 15s")))
            signal.alarm(15); fn(); report["tests"][name] = None
        except BaseException as e:
            tb = [f for f in traceback.extract_tb(e.__traceback__) if f.filename.endswith("test_app.py")]
            where = f" at: {tb[-1].line}" if tb else ""
            report["tests"][name] = f"{type(e).__name__}: {e}{where}"[:400]
        finally:
            signal.alarm(0); stop(p)
            tail = open("/tmp/app.txt").read()
            if report["tests"].get(name) and "Traceback" in tail: report["app_output"] = tail[-1500:]
print("\n@@REPORT@@" + json.dumps(report))
'''

CLIENT = r'''
"""call(method, path, json=, data=, headers=, files=) -> r.status, r.text, r.body, r.headers, r.json()"""
import json as _json, uuid, http.client
from urllib.parse import quote

class Response:
    def __init__(self, r):
        self.status, self.body, self.headers = r.status, r.read(), {k.lower(): v for k, v in r.getheaders()}
        self.cookies = "; ".join(v.split(";")[0] for k, v in r.getheaders() if k.lower() == "set-cookie")
    @property
    def text(self): return self.body.decode("utf-8", "replace")
    def json(self): return _json.loads(self.body)

def call(method, path, json=None, data=None, headers=None, files=None):
    headers = dict(headers or {})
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
    return Response(c.getresponse())
'''


class Sandbox:
    def __init__(self, image: str, entry: list[str] | None = None, timeout: int = 240):
        self.image, self.entry, self.timeout = image, entry or ["python3", "app.py"], timeout

    def command(self, name: str) -> list[str]:
        return ["docker", "run", "--rm", "--name", name, "--network", "none", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--user", "1000:1000", "--read-only",
                "--tmpfs", "/app:mode=1777,size=128m", "--tmpfs", "/tmp:mode=1777,size=128m",
                "--memory", "768m", "--memory-swap", "768m", "--cpus", "1", "--pids-limit", "128",
                "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
                "-i", "--entrypoint", "sh", self.image, "-c",  # files arrive on stdin: nothing of the host is mounted
                "mkdir /tmp/src && tar x -C /tmp/src && python3 /tmp/src/runner.py"]

    def run(self, files: dict[str, str], tests: str | None) -> dict:
        """Returns {"boots": bool, "tests": {name: None if passed else error}, "app_output": str}."""
        name = f"headcount-{uuid.uuid4().hex[:12]}"
        bundle = {**{f"app/{safe(p)}": c for p, c in files.items()}, "runner.py": RUNNER, "client.py": CLIENT,
                  "entry.json": json.dumps(self.entry), **({"test_app.py": tests} if tests else {})}
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w") as t:
            for path, text in bundle.items():
                info = tarfile.TarInfo(path)
                info.size, info.mode = len(data := text.encode()), 0o644
                t.addfile(info, io.BytesIO(data))
        try:
            p = subprocess.run(self.command(name), input=tar.getvalue(), capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            return {"boots": False, "tests": {}, "app_output": f"sandbox killed after {self.timeout}s"}
        stdout, stderr = p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
        if p.returncode == 125:  # docker itself failed: never blame the agents for that
            raise RuntimeError(stderr[-500:])
        _, mark, report = stdout.rpartition("@@REPORT@@")
        if not mark:
            return {"boots": False, "tests": {}, "app_output": (stdout + stderr)[-1500:]}
        return json.loads(report)


def safe(path: str) -> str:
    """Paths come from a model, so refuse anything that would land outside the app folder."""
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or not p.name or "\\" in path or ":" in path:  # the last two escape on Windows
        raise ValueError(f"unsafe path from model: {path!r}")
    return str(p)
