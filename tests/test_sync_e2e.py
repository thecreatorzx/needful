"""The REAL pieces together: the phone's JavaScript (cloud/app), the real Worker code and SQL (cloud/devserver.mjs) and the
laptop's Python worker. No fakes between them. Skipped when node (with node:sqlite) is not available."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime
from pathlib import Path

import pytest

from needful import db
from needful.sync import worker

CLOUD = Path(__file__).resolve().parents[1] / "cloud"
TOKEN = "dev-owner-token-0123456789abcdef"  # the dev server's throwaway local value
PASS = "e2e passphrase one"
SECRET = "SECRET journal words 4 till now"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def dev():
    port = _port()
    proc = subprocess.Popen(
        ["node", "devserver.mjs", str(port)], cwd=CLOUD, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/", timeout=1)
            break
        except Exception:
            if proc.poll() is not None:
                pytest.skip("node cannot run the dev server here: " + proc.stderr.read()[:200])
            time.sleep(0.1)
    yield base
    proc.terminate()
    proc.wait(5)


def test_phone_command_laptop_worker_result_and_snapshots_round_trip(dev, monkeypatch, tmp_path):
    from needful import claude_log

    claude_log.configure(tmp_path)
    monkeypatch.setenv("NEEDFUL_CLOUD_TOKEN", TOKEN)
    monkeypatch.setenv("NEEDFUL_SYNC_PASSPHRASE", PASS)
    worker._KEYS.clear()
    conn = db.connect(":memory:")
    db.migrate(conn)
    calls = []
    ctx = {
        "conn": conn,
        "cfg": {"do": {}, "needs": {"window_days": 7, "min_journal_days": 4}, "cloud": {"url": dev}},
        "areas": {"dsa": {"label": "DSA", "keywords": []}},
        "now": datetime(2026, 12, 8, 12, 0),
        "hour": 4,
        "root": None,
        "actions": {
            "submit_journal": lambda d, t, n: (calls.append((d, t)), "ok")[1],
            "do_feedback": lambda d, k, a: True,
        },
    }
    assert worker.run(ctx) is not None  # the laptop is first: it creates the salt and the check value
    phone = subprocess.Popen(
        ["node", "e2e_phone.mjs", dev, TOKEN, PASS, SECRET],
        cwd=CLOUD,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        sent = json.loads(phone.stdout.readline())
        assert sent["first"]["ok"] and sent["first"]["sent"] == 2
        ctx["now"] = datetime(2026, 12, 8, 12, 5)
        stats = worker.run(ctx)
        assert stats["commands"] == 2 and calls == [(date(2026, 12, 7), SECRET)]
        phone.stdin.write("GO\n")
        phone.stdin.flush()
        out = json.loads(phone.stdout.readline())
    finally:
        phone.kill()
    assert out["second"]["ok"] and out["status"] and out["do"]
    logged = (tmp_path / "data" / "claude_logs.txt").read_text(encoding="utf-8")
    claude_log.configure(None)
    assert (
        "app.phone_command type=journal_submit status=done" in logged
        and "type=do_feedback" in logged
        and "SECRET" not in logged
    )
    assert out["states"] == ["do.feedback:done:ok", "journal.submit:done:ok"]
    # the cloud database never held the plaintext
    with urllib.request.urlopen(
        urllib.request.Request(dev + "/v1/pull?since=0", headers={"Authorization": "Bearer " + TOKEN})
    ) as r:
        body = r.read().decode()
    assert SECRET not in body and "journal words" not in body and "area:dsa" not in body


def test_phone_reads_learn_week_timeline_answers_a_quiz_and_the_laptop_records_it(dev, monkeypatch):
    from needful import profile
    from needful.content import learn, library, quiz
    from test_library import AREAS, FakeCloud, item

    monkeypatch.setenv("NEEDFUL_CLOUD_TOKEN", TOKEN)
    monkeypatch.setenv("NEEDFUL_SYNC_PASSPHRASE", PASS)
    worker._KEYS.clear()
    now = datetime(2026, 12, 11, 10, 0)
    conn = db.connect(":memory:")
    db.migrate(conn)
    profile.store.seed_if_empty(conn, {"dsa": {"label": "DSA", "keywords": ["graph"]}})
    library.pull(
        conn,
        FakeCloud(
            [item(1, claims=[{"text": "Latency fell by 40 percent", "figure": "40", "cited_url": None}]), item(2)],
            page=5,
        ),
        AREAS,
        now,
    )
    conn.execute(
        "INSERT INTO episode(date,start,end,minutes,area,activity,source,status) VALUES ('2026-12-10','2026-12-10T22:00','2026-12-10T23:00',60,'dsa','Practice','journal','auto')"
    )
    conn.commit()
    acts = {
        "submit_journal": lambda d, t, n: "ok",
        "do_feedback": lambda d, k, a: True,
        "learn_quiz": lambda p, q, c: quiz.answer(conn, q, p, c, now) is not None,
        "learn_feedback": lambda p, a: learn.answer(conn, p, a, now),
        "learn_state": lambda p, s: quiz.set_state(conn, p, s, now),
    }
    ctx = {
        "conn": conn,
        "cfg": {
            "do": {},
            "needs": {"window_days": 7, "min_journal_days": 4},
            "cloud": {"url": dev},
            "fetch": {"batch_size": 10},
        },
        "areas": profile.store.areas(conn),
        "now": now,
        "hour": 4,
        "root": None,
        "actions": acts,
    }
    assert worker.run(ctx)["snapshots"] >= 4
    phone = subprocess.Popen(
        ["node", "e2e_phone_learn.mjs", dev, TOKEN, PASS, "2026-12-11"],
        cwd=CLOUD,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        first = json.loads(phone.stdout.readline())
        assert first["first"]["ok"] and first["sent"]["sent"] == 2, first
        assert (
            first["learn"] == {"total": 2, "done": 0, "claims": 1, "hasCorrect": True}
            and first["week"]["state"] == "ok"
            and first["week"]["classes"] == 4
        )
        assert first["timeline"]["days"][0] == "2026-12-10" and first["timeline"]["rows"] == 1
        ctx["now"] = datetime(2026, 12, 11, 10, 5)
        stats = worker.run(ctx)
        assert stats["commands"] == 2
        assert (
            conn.execute("SELECT COUNT(*) FROM quiz_answer").fetchone()[0] == 1
            and conn.execute("SELECT COUNT(*) FROM outcome").fetchone()[0] == 1
        )
        phone.stdin.write("GO\n")
        phone.stdin.flush()
        out = json.loads(phone.stdout.readline())
    finally:
        phone.kill()
    assert out["states"] == ["learn.feedback:done:ok", "learn.quiz:done:ok"] and out["done"] == 1
    assert out["first_state"] == "done" and out["helped"] == "helped"  # the next snapshot shows the card done
