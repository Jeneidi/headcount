"""Hostile code against the real sandbox. Needs Docker and the headcount-box image."""
import subprocess

import pytest

from headcount.sandbox import Sandbox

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
    assert "AssertionError" in r["tests"].pop("test_this_one_fails")
    assert len(r["tests"]) == 6 and not any(r["tests"].values()), r


def test_app_that_does_not_start():
    r = Sandbox("headcount-box").run({"app.py": "raise SystemExit('nope')"}, TESTS)
    assert not r["boots"] and "nope" in r["app_output"]
