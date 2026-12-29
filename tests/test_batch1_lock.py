"""Save never waits: a journal POST finishes while a job is stuck inside a slow model call."""

import threading
import time
from datetime import date

from fastapi.testclient import TestClient

from needful import config, db
from needful.api.main import create_app
from needful.jobs import runner

H = {"origin": "http://127.0.0.1:8765"}


class SlowLabelLLM:
    """The labelling call blocks until released; the journal extraction call fails fast (not what is tested)."""

    def __init__(self):
        self.in_label, self.release = threading.Event(), threading.Event()

    def chat_json(self, system, user, schema, purpose):
        if purpose == "tracker_label":
            self.in_label.set()
            assert self.release.wait(15), "test never released the label call"
            return {"division": 6}
        raise OSError("no model for extraction in this test")


def test_journal_save_completes_while_the_labelling_job_is_inside_a_slow_model_call(tmp_path):
    s = config.load()
    s.root = tmp_path
    llm = SlowLabelLLM()
    app = create_app(s, llm=llm, job_env=runner.Env(lambda: False, lambda: False))
    app.state.conn.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,domain) "
        "VALUES ('2026-12-06','2026-12-06T10:00:00','2026-12-06T10:30:00',30,'laptop','someapp.exe',NULL)"
    )
    app.state.conn.commit()
    job = threading.Thread(target=app.state.run_jobs)
    job.start()
    try:
        assert llm.in_label.wait(10), "labelling job never reached the model"
        c = TestClient(app, base_url="http://127.0.0.1:8765")
        t0 = time.time()
        r = c.post(
            "/journal", data={"date": "2026-12-06", "text": "read about graphs"}, headers=H, follow_redirects=False
        )
        took = time.time() - t0
        assert r.status_code == 303 and took < 4, f"save waited {took:.1f}s"
        assert app.state.conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 1
        assert job.is_alive()  # the job really was still stuck in the model call
    finally:
        llm.release.set()
        job.join(20)
    st = app.state.conn.execute("SELECT last_success, last_error FROM job_state WHERE name='label_unknown'").fetchone()
    assert st["last_success"] and st["last_error"] is None
    assert app.state.conn.execute("SELECT label_source FROM tracker_block").fetchone()[0] == "llm"


def test_runner_commits_job_state_before_the_job_runs(tmp_path):
    path = tmp_path / "d.db"
    a, b = db.connect(path), db.connect(path)
    db.migrate(a)
    seen = []
    job = runner.Job(
        "slow", lambda ctx: seen.append(b.execute("SELECT last_attempt FROM job_state WHERE name='slow'").fetchone()), 5
    )
    runner.run_due(
        a,
        [job],
        __import__("datetime").datetime(2026, 12, 6, 12),
        runner.Env(lambda: False, lambda: False),
        tmp_path / "l",
        {},
    )
    assert seen[0] is not None  # another connection could already see the attempt: nothing was left open


def test_db_connections_have_a_busy_timeout(tmp_path):
    c = db.connect(tmp_path / "x.db")
    assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert db.file_path(c) and db.file_path(db.connect(":memory:")) is None
