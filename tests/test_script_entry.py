"""Regression: `python src/app.py` must serve uploads, not 500.

The upload handler once did `from . import prompts`, a relative
import that works when the app is imported (tests, gunicorn) but
raises ImportError when the file runs as __main__ — the exact command
the README tells the user to run. A bad-strategy upload reaches the
import before any model work, so it proves the route without ffmpeg
or Whisper.
"""

import io
import os
import socket
import subprocess
import sys
import time

import pytest
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("server")
    port = _free_port()
    env = dict(os.environ)
    env.update(
        {
            "UPLOAD_DIR": str(tmp / "uploads"),
            "JOB_DIR": str(tmp / "jobs"),
            "LLM_BACKEND": "mock",
            "PORT": str(port),
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "src/app.py"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                if requests.get(f"{base}/healthz", timeout=1).ok:
                    break
            except requests.RequestException:
                time.sleep(0.5)
        else:
            pytest.fail("server did not come up")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_script_server_rejects_bad_strategy_with_400(server):
    resp = requests.post(
        f"{server}/api/jobs",
        files={"file": ("clip.mp4", io.BytesIO(b"fake-video-bytes"))},
        data={"strategy": "nope"},
        timeout=10,
    )
    assert resp.status_code == 400
    assert "strategy" in resp.json()["error"]


def test_script_server_health(server):
    body = requests.get(f"{server}/health", timeout=10).json()
    assert body["ok"] is True
    assert body["service"] == "video-summarizer"
    assert body["version"] == "0.1.0"
