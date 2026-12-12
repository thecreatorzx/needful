"""data/claude_logs.txt really receives the lines the assistant needs, and never journal text."""
import time
from datetime import datetime, timedelta

import pytest

from needful import claude_log, db
from needful.jobs import background, runner
from needful.sync import commands

SECRET = "SECRET journal words about my day"


@pytest.fixture
def logfile(tmp_path):
    claude_log.configure(tmp_path)
    yield tmp_path / "data" / "claude_logs.txt"
    claude_log.configure(None)


def text(f):
    return f.read_text(encoding="utf-8") if f.exists() else ""


def test_phone_log_command_writes_phone_lines_and_drops_odd_entries(logfile):
    t = int(datetime(2026, 12, 11, 20, 0).timestamp() * 1000)
    good = [{"t": t, "ev": "sync fail", "d": "timer offline"}, {"t": t + 1000, "ev": "queued", "d": "journal_submit"}]
    bad = [{"t": t, "ev": "script error", "d": SECRET + " <b>"}, {"t": "x", "ev": "queued", "d": ""}, {"t": t, "ev": "Bad Event!", "d": ""},
           {"t": t, "ev": "queued", "d": "x" * 200}, "junk", None]
    ctx = {"cfg": {}, "now": datetime(2026, 12, 11, 20, 1), "actions": {}}
    assert commands.run(ctx, {"type": "phone.log", "args": {"entries": good + bad}}) == ("done", "ok")
    out = text(logfile)
    assert "phone.sync_fail timer offline" in out and "phone.queued journal_submit" in out and "2026-12-11 20:00:00" in out
    assert "SECRET" not in out and "<b>" not in out and out.count("phone.") == 2           # only the two good ones got through
    assert commands.run(ctx, {"type": "phone.log", "args": {"entries": [{}] * 101}}) == ("rejected", "bad_args")
    assert commands.run(ctx, {"type": "phone.log", "args": {"entries": "no"}}) == ("rejected", "bad_args")


def test_counts_logs_numbers_only_and_text_becomes_a_question_mark(logfile):
    claude_log.counts("library_pulled", {"new": 3, "known": 0, "restarted": False, "title": SECRET, "url": "https://x.example/a"}, via="page")
    out = text(logfile)
    assert "app.library_pulled" in out and "new=3" in out and "known=0" in out and "via=page" in out
    assert "SECRET" not in out and "x.example" not in out


def test_skipped_and_locked_runs_are_logged(logfile, tmp_path):
    c = db.connect(":memory:")
    db.migrate(c)
    job = runner.Job("label_unknown", lambda ctx: None, 30, gpu=True)
    now = datetime(2026, 12, 11, 12, 0)
    runner.run_due(c, [job], now, runner.Env(lambda: True, lambda: False), tmp_path / "jobs.lock", {})
    runner.run_due(c, [job], now + timedelta(minutes=40), runner.Env(lambda: False, lambda: True), tmp_path / "jobs.lock", {})
    with runner.file_lock(tmp_path / "jobs.lock") as got:
        assert got
        assert runner.run_due(c, [job], now, runner.Env(lambda: False, lambda: False), tmp_path / "jobs.lock", {}) == {"label_unknown": "locked"}
    out = text(logfile)
    assert "job_skipped name=label_unknown reason=battery" in out and "job_skipped name=label_unknown reason=gpu_busy" in out and "app.jobs_locked" in out


def test_background_loop_logs_start_heartbeat_and_a_failed_tick(logfile, monkeypatch):
    monkeypatch.setattr(background, "BEAT_SECONDS", 0)
    n = []

    def tick():
        n.append(1)
        if len(n) == 1:
            raise RuntimeError(SECRET)
        return {"sync_cloud": "ran", "aw_sync": "fresh"}

    stop = background.start(tick, 0.0005)
    for _ in range(100):
        if len(n) >= 3:
            break
        time.sleep(0.02)
    stop.set()
    time.sleep(0.1)
    out = text(logfile)
    assert "app.background_started" in out and "app.background_tick_failed" in out and "app.background_alive" in out
    assert "jobs_ran=1" in out or "jobs_ran=2" in out
    assert "SECRET" not in out                                                              # the exception message is never written
