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
    bad = [
        {"t": t, "ev": "script error", "d": SECRET + " <b>"},
        {"t": "x", "ev": "queued", "d": ""},
        {"t": t, "ev": "Bad Event!", "d": ""},
        {"t": t, "ev": "queued", "d": "x" * 200},
        "junk",
        None,
    ]
    ctx = {"cfg": {}, "now": datetime(2026, 12, 11, 20, 1), "actions": {}}
    assert commands.run(ctx, {"type": "phone.log", "args": {"entries": good + bad}}) == ("done", "ok")
    out = text(logfile)
    assert (
        "phone.sync_fail timer offline" in out and "phone.queued journal_submit" in out and "2026-12-11 20:00:00" in out
    )
    assert "SECRET" not in out and "<b>" not in out and out.count("phone.") == 2  # only the two good ones got through
    assert commands.run(ctx, {"type": "phone.log", "args": {"entries": [{}] * 101}}) == ("rejected", "bad_args")
    assert commands.run(ctx, {"type": "phone.log", "args": {"entries": "no"}}) == ("rejected", "bad_args")


def test_counts_logs_numbers_only_and_text_becomes_a_question_mark(logfile):
    claude_log.counts(
        "library_pulled",
        {"new": 3, "known": 0, "restarted": False, "title": SECRET, "url": "https://x.example/a"},
        via="page",
    )
    out = text(logfile)
    assert "app.library_pulled" in out and "new=3" in out and "known=0" in out and "via=page" in out
    assert "SECRET" not in out and "x.example" not in out


def test_skipped_and_locked_runs_are_logged(logfile, tmp_path):
    c = db.connect(":memory:")
    db.migrate(c)
    job = runner.Job("label_unknown", lambda ctx: None, 30, gpu=True)
    now = datetime(2026, 12, 11, 12, 0)
    runner.run_due(c, [job], now, runner.Env(lambda: True, lambda: False), tmp_path / "jobs.lock", {})
    runner.run_due(
        c, [job], now + timedelta(minutes=40), runner.Env(lambda: False, lambda: True), tmp_path / "jobs.lock", {}
    )
    with runner.file_lock(tmp_path / "jobs.lock") as got:
        assert got
        assert runner.run_due(c, [job], now, runner.Env(lambda: False, lambda: False), tmp_path / "jobs.lock", {}) == {
            "label_unknown": "locked"
        }
    out = text(logfile)
    assert (
        "job_skipped name=label_unknown reason=battery" in out
        and "job_skipped name=label_unknown reason=gpu_busy" in out
        and "app.jobs_locked" in out
    )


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
    assert "SECRET" not in out  # the exception message is never written


def test_system_check_logs_seconds_per_step(tmp_path, logfile):
    # a slow Check system can be traced to its step: one line, numbers only
    from needful import config, status
    from needful.api.main import create_app

    s = config.load()
    s.root = tmp_path
    s.cfg["ollama"]["url"] = "http://127.0.0.1:9"
    app = create_app(s)
    status.run_checks(s, app.state.conn)
    line = [x for x in text(logfile).splitlines() if "app.status_steps" in x]
    assert len(line) == 1
    for step in ("db=", "jobs=", "log=", "ollama=", "aw=", "learn=", "phone="):
        assert step in line[0]


def test_slow_job_is_followed_by_a_phone_pass_but_a_quick_one_is_not(tmp_path, monkeypatch):
    from needful.jobs import runner

    monkeypatch.setattr(runner, "SLOW_JOB_SECONDS", 0.05)
    seen = []
    jobs = [
        runner.Job("sync_cloud", lambda ctx: seen.append("sync"), 3),
        runner.Job("slow", lambda ctx: (seen.append("slow"), time.sleep(0.1)), 3),
        runner.Job("quick", lambda ctx: seen.append("quick"), 3),
    ]
    c = db.connect(":memory:")
    db.migrate(c)
    now = datetime(2026, 12, 15, 12, 0)
    runner.run_due(c, jobs, now, runner.Env(lambda: False, lambda: False), tmp_path / "j.lock", {"conn": c}, {})
    assert seen == [
        "sync",
        "slow",
        "sync",
        "quick",
    ]  # one extra pass right after the slow job, none after the quick one


def test_laptop_page_opens_are_logged_by_name_only_and_counted_by_the_report(tmp_path, logfile):
    import sys
    from fastapi.testclient import TestClient
    from needful import config
    from needful.api.main import create_app

    s = config.load()
    s.root = tmp_path
    s.cfg["ollama"]["url"] = "http://127.0.0.1:9"
    c = TestClient(create_app(s), base_url="http://127.0.0.1:8765")
    for path in ("/", "/week", "/week?x=SECRET", "/journal", "/nope", "/static/app.css"):
        c.get(path)
    c.post("/jobs/run-due", headers={"origin": "http://127.0.0.1:8765"})
    t = text(logfile)
    assert t.count("app.page name=week") == 2 and "app.page name=do" in t and "app.page name=journal" in t
    assert (
        "SECRET" not in t
        and "nope" not in t
        and "static" not in t
        and "run" not in "".join(x for x in t.splitlines() if "app.page" in x)
    )
    sys.path.insert(0, "scripts")
    import claude_report

    logfile.write_text(
        t
        + f"{datetime.now():%Y-%m-%d %H:%M:%S} phone.page learn\n" * 3
        + f"{datetime.now():%Y-%m-%d %H:%M:%S} phone.page status\n",
        encoding="utf-8",
    )
    rows = claude_report.page_rows(logfile)
    assert any(r.startswith("laptop: week=2") for r in rows) and any(
        r.startswith("phone: learn=3, status=1") for r in rows
    )


def test_ollama_think_flag_is_sent_only_when_set_and_the_compare_script_helpers_work(monkeypatch, tmp_path):
    import io
    import json as _json
    import sys
    from needful.llm import OllamaLLM

    sent = []

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(req, timeout=0):
        if req.full_url.endswith("/api/chat"):
            sent.append(_json.loads(req.data))
            return R(_json.dumps({"message": {"content": '{"x": 1}'}}).encode())
        return R(b'{"models": []}')

    monkeypatch.setattr("urllib.request.urlopen", fake)
    OllamaLLM("http://h:1", "m").chat_json("s", "u", {"type": "object"}, "t")
    OllamaLLM("http://h:1", "m", think=False).chat_json("s", "u", {"type": "object"}, "t")
    assert "think" not in sent[0] and sent[1]["think"] is False
    sys.path.insert(0, "scripts")
    import compare_models
    from needful import db

    c = db.connect(":memory:")
    db.migrate(c)
    for i, (app, dom, d, src) in enumerate(
        [
            ("Code", None, 6, "rule"),
            ("Chrome", "news.example", 8, "rule"),
            ("X", None, None, "rule"),
            ("Y", None, 6, "llm"),
        ]
    ):
        c.execute(
            "INSERT INTO tracker_block(date, start, end, minutes, device, app, domain, icatus_division, label_source) VALUES (?,?,?,?,?,?,?,?,?)",
            ("2026-12-01", f"2026-12-01T0{i}:00", f"2026-12-01T0{i}:30", 30, "pc", app, dom, d, src),
        )
    assert {p[:2] for p in compare_models.label_pairs(c, 10)} == {
        ("Code", None),
        ("Chrome", "news.example"),
    }  # only rule labels with a division


def test_the_report_infers_which_checklist_steps_were_done_since_the_current_build_started(tmp_path):
    import sqlite3, sys
    from datetime import date, timedelta

    sys.path.insert(0, "scripts")
    import claude_report

    now = datetime.now()
    f = lambda m: (now - timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    import re

    shell = re.search(r'SHELL = "([^"]+)"', (claude_report.ROOT / "cloud" / "app" / "version.js").read_text()).group(1)
    log = tmp_path / "claude_logs.txt"
    log.write_text(
        "\n".join(
            [
                f"{f(300)} app.app_start ",
                f"{f(299)} app.app_config build=b20261215_1000 blocked_domains=200",  # an OLDER build: must not count
                f"{f(298)} app.status_steps db=0.0 aw=44.0",
                f"{f(297)} phone.app_opened online shell=v8",
                f"{f(31)} app.app_start ",
                f"{f(30)} app.app_config build=b20261216_1930 blocked_domains=200",
                f"{f(29)} phone.app_opened online shell={shell}",
                f"{f(28)} phone.connection offline",
                f"{f(27)} phone.queued journal.submit",
                f"{f(26)} phone.connection online",
                f"{f(25)} app.phone_command type=journal_submit status=done code=ok seconds=9.3",
                f"{f(24)} app.ollama_ok purpose=journal_extract model=qwen3_5_4b seconds=9.3 num_ctx=4096 load_ms=0 prompt_tok=300 out_tok=80 thinking=False gpu_pct=100",
                f"{f(23)} app.labelled pairs=20 batch=8 calls=3 fallback=0",
                f"{f(22)} app.claims_checked confirmed=0 open_claims=41 with_link=0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    db = tmp_path / "n.db"
    c = sqlite3.connect(db)
    c.executescript(
        "CREATE TABLE command_log(type TEXT, status TEXT, code TEXT, at TEXT);"
        "CREATE TABLE tracker_block(date TEXT, device TEXT);"
        "CREATE TABLE item_claim(status TEXT, cited_url TEXT);"
        "INSERT INTO command_log VALUES ('week.rate','done','ok','2000-01-01T10:00:00');"  # before the build started: must not count
        "INSERT INTO command_log VALUES ('status.check','done','ok','2000-01-01T10:00:00');"
        "INSERT INTO item_claim VALUES ('unchecked', NULL);"
    )
    c.execute(
        "INSERT INTO command_log VALUES ('learn.more','done','ok',?)",
        ((now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S"),),
    )
    c.execute(
        "INSERT INTO command_log VALUES ('journal.submit','done','replaced',?)",
        ((now - timedelta(minutes=12)).strftime("%Y-%m-%dT%H:%M:%S"),),
    )
    c.execute("INSERT INTO tracker_block VALUES (?, 'phone')", ((date.today() - timedelta(days=5)).isoformat(),))
    c.commit()
    c.close()
    rows = claude_report.evidence_rows(db, log)
    by = {r[:34].strip(): r for r in rows}
    assert "build=b20261216_1930" in rows[0] and f"{f(31)}" in rows[0]  # counted from the new build's first start
    assert "SEEN" in by["phone app is the new version"] and "NOT SEEN" not in by["phone app is the new version"]
    assert (
        "SEEN" in by["5 repeated Save"] and "NOT SEEN" not in by["5 repeated Save"] and "SEEN" in by["6 airplane mode"]
    )
    assert "NOT SEEN" in by["12 Check system timings"]  # the old build's status_steps is ignored
    assert (
        "learn.more=1" in by["8 new phone screens"] and "week.rate" not in by["8 new phone screens"]
    )  # the old command is ignored
    assert "NOT SEEN" in by["15 phone tracking data fresh"] and "5 days ago" in by["15 phone tracking data fresh"]
    assert "model=qwen3_5_4b 9.3 s gpu=100%" in by["model: journal analysis speed"]
    assert "batch=8 calls=3 fallback=0" in by["16 labelling speed (batched)"] and "open=1 with_link=0" in by["claims"]
    assert any("CANT TELL" in r for r in rows if r.startswith("13 GitHub"))


def test_the_model_name_reaches_the_log_through_the_real_writer_and_ollamas_own_numbers_are_logged(
    tmp_path, monkeypatch
):
    import io, json as _j
    from needful import llm as llmmod

    assert llmmod.model_tag("qwen3.5:4b") == "qwen3_5_4b" and llmmod.model_tag(
        "hf.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB:Q4_K_M"
    ).startswith("nvidia_nemotron")
    assert len(llmmod.model_tag("a" * 90)) == 32 and llmmod.model_tag("3.5:4b").isidentifier()
    body = _j.dumps(
        {
            "message": {"content": _j.dumps({"division": 6}), "thinking": ""},
            "load_duration": 2_500_000_000,
            "prompt_eval_count": 311,
            "eval_count": 9,
        }
    ).encode()

    class R(io.BytesIO):
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *a: False  # noqa: E731

    monkeypatch.setattr(llmmod.urllib.request, "urlopen", lambda *a, **k: R(body))
    claude_log.configure(tmp_path)
    try:
        assert llmmod.OllamaLLM("http://x", "qwen3.5:4b").chat_json("s", "u", {}, "tracker_label") == {"division": 6}
        line = [ln for ln in (tmp_path / "data" / "claude_logs.txt").read_text().splitlines() if "app.ollama_ok" in ln][
            0
        ]
    finally:
        claude_log.configure(None)
    assert (
        "model=qwen3_5_4b" in line
        and "load_ms=2500" in line
        and "prompt_tok=311" in line
        and "out_tok=9" in line
        and "thinking=False" in line
    )


def test_debug_log_false_in_config_turns_the_log_file_off(tmp_path, monkeypatch):
    from needful import config
    from needful.api import main

    seen = {}
    monkeypatch.setattr(claude_log, "configure", lambda root: seen.setdefault("root", root))
    monkeypatch.setattr(config, "load", lambda *a, **k: type("S", (), {"cfg": {"debug_log": False}})())
    monkeypatch.setattr(main, "create_app", lambda s: (_ for _ in ()).throw(RuntimeError("stop here")))
    with pytest.raises(RuntimeError):
        main.run()
    assert seen["root"] is None


def test_the_build_stamp_survives_the_real_log_writer(tmp_path, monkeypatch):
    from needful import config
    from needful.api import main

    (tmp_path / "BUILD").write_text("packed 2026-12-16 19:33\nfiles 205\n", encoding="utf-8")
    monkeypatch.setattr(config, "project_root", lambda: tmp_path)
    assert main._build_stamp() == "b20261216_1933"
    claude_log.configure(tmp_path)
    try:
        claude_log.note("app_config", build=main._build_stamp())
        assert "build=b20261216_1933" in (tmp_path / "data" / "claude_logs.txt").read_text()
    finally:
        claude_log.configure(None)
    (tmp_path / "BUILD").unlink()
    assert main._build_stamp() == "dev"


def test_failing_and_warning_status_rows_are_named_in_the_log_and_repeated_phone_lines_are_written_once(tmp_path):
    from needful import status

    claude_log.configure(tmp_path)
    try:
        status.log_problems(
            [
                ("PASS", "app_health", ""),
                ("FAIL", "phone sync folder", "x"),
                ("WARN", "2nd check", "y"),
                ("INFO", "learn library", "z"),
            ]
        )
        entries = [{"t": 1_700_000_000_000 + i, "ev": "queued", "d": "journal.submit"} for i in range(3)]
        assert (
            claude_log.phone(entries) == 3
            and claude_log.phone(entries + [{"t": 1_700_000_009_000, "ev": "page", "d": "do"}]) == 1
        )  # only the new one
        t = (tmp_path / "data" / "claude_logs.txt").read_text()
    finally:
        claude_log.configure(None)
    assert (
        "app.status_row level=fail name=phone_sync_folder" in t
        and "level=warn name=r_2nd_check" in t
        and "app_health" not in t
        and "learn_library" not in t
    )
    assert t.count("phone.queued journal.submit") == 3 and t.count("phone.page do") == 1
