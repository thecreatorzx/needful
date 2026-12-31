import copy
import os
import time
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from needful import config, db
from needful.api.main import create_app
from needful.jobs import runner
from needful.journal import store
from needful.needs import calc

TODAY = date(2026, 12, 10)  # window = Dec 3 to Dec 9
NOW = datetime(2026, 12, 10, 21, 0)
AREAS = copy.deepcopy(config.load().areas)
AREAS["dsa"]["weekly_hours_target"] = 7  # 420 min a week
AREAS["interview_prep"]["weekly_hours_target"] = 3.5  # 210 min a week
CFG = config.load().cfg


def new_db():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def add_day(c, d: date, **eps):
    """One journaled day; eps maps area -> minutes (a single verified episode each)."""
    jid = store.save_journal(c, d, "x", NOW)
    c.execute("INSERT INTO day(date, journal_id) VALUES (?,?)", (d.isoformat(), jid))
    for area, m in eps.items():
        add_ep(c, jid, d, area, m)


def add_ep(c, jid, d, area, minutes, status="auto", feeling=None):
    c.execute(
        "INSERT INTO episode(date, activity, area, minutes, status, source, journal_id, feeling) "
        "VALUES (?,?,?,?,?,'journal',?,?)",
        (d.isoformat(), "x", area, minutes, status, jid, feeling),
    )


def test_gap_scales_the_target_by_days_actually_journaled():
    c = new_db()
    for i in (1, 2, 3, 4):  # four journaled days, the other three are missing (not zero)
        add_day(c, TODAY - timedelta(days=i), dsa=30)
    r = calc.compute(c, TODAY, AREAS, CFG)
    dsa = r["rows"]["dsa"]
    assert r["coverage_days"] == 4 and r["enough"]
    assert dsa["actual"] == 120 and dsa["target_scaled"] == 240  # 420 * 4 / 7
    assert dsa["gap"] == 120 and dsa["gap_norm"] == 0.5
    assert r["rows"]["interview_prep"]["gap_norm"] == 1.0  # nothing done at all
    assert abs(sum(x["weight"] for x in r["rows"].values()) - 1.0) < 1e-9
    assert r["rows"]["office_work"]["gap"] is None and r["rows"]["office_work"]["target_week"] is None


def test_not_enough_days_gives_no_gaps_and_ignores_unverified_and_out_of_window():
    c = new_db()
    for i in (1, 2, 3):
        add_day(c, TODAY - timedelta(days=i), dsa=60)
    add_day(c, TODAY - timedelta(days=8), dsa=999)  # before the window
    add_day(c, TODAY, dsa=999)  # today is shown separately
    jid = c.execute("SELECT journal_id FROM day WHERE date=?", ((TODAY - timedelta(days=1)).isoformat(),)).fetchone()[0]
    add_ep(c, jid, TODAY - timedelta(days=1), "dsa", 500, status="needs_review")
    r = calc.compute(c, TODAY, AREAS, CFG)
    assert not r["enough"] and r["coverage_days"] == 3
    assert r["rows"]["dsa"]["actual"] == 180 and r["rows"]["dsa"]["gap"] is None
    assert all(x["weight"] == 0 for x in r["rows"].values())
    assert r["today"] == {"dsa": 999}


def test_save_is_idempotent():
    c = new_db()
    for i in (1, 2, 3, 4, 5):
        add_day(c, TODAY - timedelta(days=i), dsa=60)
    for _ in range(2):
        calc.save(c, TODAY, calc.compute(c, TODAY, AREAS, CFG), NOW)
    assert c.execute("SELECT COUNT(*) FROM need").fetchone()[0] == len(AREAS)
    row = c.execute("SELECT * FROM need WHERE area='dsa'").fetchone()
    assert row["actual_minutes_7d"] == 300 and row["coverage_days"] == 5 and row["target_minutes_7d"] == 420


def test_frustrations_and_commitments():
    c = new_db()
    add_day(c, TODAY - timedelta(days=1))
    jid = c.execute("SELECT id FROM journal").fetchone()[0]
    d = TODAY - timedelta(days=1)
    add_ep(c, jid, d, "dsa", 30, feeling=-2)
    add_ep(c, jid, d, "dsa", 30, feeling=-1)
    add_ep(c, jid, d, "interview_prep", 30, feeling=-2)  # only once: not recurring
    add_ep(c, jid, d, "dsa", 30, status="needs_review", feeling=-2)  # unverified: ignored
    f = calc.frustrations(c, TODAY)
    assert [(x["area"], x["c"], x["m"]) for x in f] == [("dsa", 2, 60)]
    for text, due in [
        ("Send resume", "2026-12-12"),
        ("Send resume", "2026-12-12"),
        ("Pay rent", "2026-12-01"),
        ("Call back", None),
        ("Far off", "2027-03-01"),
    ]:
        c.execute(
            "INSERT INTO commitment(journal_id, date, text, due_date) VALUES (?,?,?,?)", (jid, d.isoformat(), text, due)
        )
    cm = calc.commitments(c, TODAY)
    assert [x["text"] for x in cm["upcoming"]] == ["Send resume"]  # shown once
    assert [x["text"] for x in cm["overdue"]] == ["Pay rent"]
    assert [x["text"] for x in cm["undated"]] == ["Call back"]


ENV_OK = runner.Env(on_battery=lambda: False, gpu_busy=lambda: False)


def test_runner_runs_due_jobs_and_records_state(tmp_path):
    c = new_db()
    calls = []
    jobs = [
        runner.Job("a", lambda ctx: calls.append("a"), 60),
        runner.Job("b", lambda ctx: (_ for _ in ()).throw(RuntimeError("boom")), 60),
        runner.Job("g", lambda ctx: calls.append("g"), 60, gpu=True),
    ]
    lock = tmp_path / "jobs.lock"
    res = runner.run_due(c, jobs, NOW, ENV_OK, lock, {})
    assert res == {"a": "ran", "b": "failed", "g": "ran"} and calls == ["a", "g"]
    assert c.execute("SELECT last_error FROM job_state WHERE name='b'").fetchone()[0].startswith("RuntimeError")
    assert c.execute("SELECT last_success FROM job_state WHERE name='b'").fetchone()[0] is None
    assert not lock.exists()  # released
    later = NOW + timedelta(minutes=30)  # a and g are fresh, the failed b is retried
    assert runner.run_due(c, jobs, later, ENV_OK, lock, {}) == {"a": "fresh", "b": "failed", "g": "fresh"}
    much_later = NOW + timedelta(minutes=61)
    assert runner.run_due(c, jobs, much_later, ENV_OK, lock, {})["a"] == "ran"


def test_gpu_jobs_wait_on_battery_or_busy_gpu(tmp_path):
    c = new_db()
    job = [runner.Job("g", lambda ctx: None, 10, gpu=True), runner.Job("cpu", lambda ctx: None, 10)]
    lock = tmp_path / "l"
    res = runner.run_due(c, job, NOW, runner.Env(lambda: True, lambda: False), lock, {})
    assert res == {"g": "skipped_battery", "cpu": "ran"}
    res = runner.run_due(c, job, NOW, runner.Env(lambda: False, lambda: True), lock, {})
    assert res == {"g": "skipped_gpu", "cpu": "fresh"}
    assert c.execute("SELECT * FROM job_state WHERE name='g'").fetchone() is None  # nothing recorded as run


def test_lock_blocks_a_second_runner_and_stale_lock_is_cleared(tmp_path):
    c = new_db()
    jobs = [runner.Job("a", lambda ctx: None, 10)]
    lock = tmp_path / "jobs.lock"
    lock.write_text("x")
    assert runner.run_due(c, jobs, NOW, ENV_OK, lock, {}) == {"a": "locked"}
    old = time.time() - runner.STALE_LOCK_SECONDS - 60
    os.utime(lock, (old, old))
    assert runner.run_due(c, jobs, NOW, ENV_OK, lock, {}) == {"a": "ran"}


def make_app(tmp_path, **kw):
    s = config.load()
    s.root = tmp_path  # lock file goes to tmp, not the repo
    s.cfg["android"] = {**s.cfg.get("android", {}), "sync_command": None}  # tests never launch the real aw-sync
    app = create_app(s, conn=db.connect(":memory:"), now=lambda: NOW, job_env=ENV_OK, **kw)
    return app, TestClient(app, base_url="http://127.0.0.1:8765")


H = {"origin": "http://127.0.0.1:8765"}


def test_missed_jobs_run_when_the_app_opens(tmp_path):
    app, _ = make_app(tmp_path, run_jobs_on_start=True)
    rows = {r["name"]: r["last_success"] for r in app.state.conn.execute("SELECT * FROM job_state")}
    assert set(rows) == {
        "aw_sync",
        "ingest_tracker",
        "label_unknown",
        "fuse_recent",
        "compute_needs",
        "fetch_content",
        "library_pull",
        "check_claims",
        "sync_cloud",
    } and all(rows.values())
    assert app.state.conn.execute("SELECT COUNT(*) FROM need").fetchone()[0] == len(app.state.settings.areas)


def test_run_due_endpoint_needs_origin_and_reports(tmp_path):
    app, c = make_app(tmp_path)
    assert c.post("/jobs/run-due").status_code == 403
    r = c.post("/jobs/run-due", headers=H)
    assert r.status_code == 200 and r.json() == {
        "aw_sync": "ran",
        "ingest_tracker": "ran",
        "label_unknown": "ran",
        "fuse_recent": "ran",
        "compute_needs": "ran",
        "fetch_content": "ran",
        "library_pull": "ran",
        "check_claims": "ran",
        "sync_cloud": "ran",
    }
    assert c.post("/jobs/run-due", headers=H).json() == {
        "aw_sync": "fresh",
        "ingest_tracker": "fresh",
        "label_unknown": "fresh",
        "fuse_recent": "fresh",
        "compute_needs": "fresh",
        "fetch_content": "fresh",
        "library_pull": "fresh",
        "check_claims": "fresh",
        "sync_cloud": "fresh",
    }


def test_week_page_and_rating(tmp_path):
    app, c = make_app(tmp_path)
    for i in (1, 2, 3, 4):
        add_day(app.state.conn, TODAY - timedelta(days=i), dsa=45)
    page = c.get("/week")
    assert (
        page.status_code == 200
        and "4 of 7 days have a journal" in page.text
        and "Weekly rating (2026-W50)" in page.text
    )
    assert c.post("/week/rating", data={"week": "2026-W50", "area": "dsa", "rating": 4}).status_code == 403
    r = c.post("/week/rating", data={"week": "2026-W50", "area": "dsa", "rating": 4}, headers=H, follow_redirects=True)
    assert r.status_code == 200
    c.post("/week/rating", data={"week": "2026-W50", "area": "dsa", "rating": 2}, headers=H)  # replaces
    assert [tuple(x) for x in app.state.conn.execute("SELECT week, area, rating FROM weekly_rating")] == [
        ("2026-W50", "dsa", 2)
    ]
    for bad in (
        {"week": "x", "area": "dsa", "rating": 3},
        {"week": "2026-W50", "area": "nope", "rating": 3},
        {"week": "2026-W50", "area": "dsa", "rating": 9},
    ):
        assert c.post("/week/rating", data=bad, headers=H).status_code == 400


def test_a_lock_left_by_a_dead_process_is_freed_but_a_live_one_is_respected(tmp_path):
    import os

    lock = tmp_path / "jobs.lock"
    lock.write_text("999999999")  # no such process: a killed run left it behind
    with runner.file_lock(lock) as got:
        assert got is True and lock.read_text() == str(os.getpid())
        with runner.file_lock(lock) as second:
            assert second is False  # this very process is alive: a second run must wait
        assert runner.lock_holder(lock)[0] == os.getpid()
    assert not lock.exists() and runner.lock_holder(lock) is None


def test_a_success_in_the_future_does_not_block_the_job():
    """The clock moved back (timezone change, clock fix): a last_success after `now` must not count as fresh."""
    from datetime import datetime
    from needful.jobs import runner

    now = datetime(2026, 12, 16, 12, 0)
    assert runner.is_due({"last_success": "2026-12-31T12:00:00"}, now, 3)
    assert not runner.is_due({"last_success": "2026-12-16T11:59:00"}, now, 3)
    assert runner.is_due({"last_success": "2026-12-16T11:00:00"}, now, 3)
