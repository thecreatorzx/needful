import re
import logging
from datetime import datetime

from fastapi.testclient import TestClient

from needful import config, db, status
from needful.api.main import create_app

H = {"origin": "http://127.0.0.1:8765"}
SECRET = "SECRET journal words"


def make(tmp_path, **kw):
    s = config.load()
    s.root = tmp_path
    s.cfg["ollama"]["url"] = "http://127.0.0.1:9"  # nothing listens: checks must fail soft
    app = create_app(s, **kw)
    return s, app, TestClient(app, base_url="http://127.0.0.1:8765")


def test_status_page_runs_checks_through_the_origin_guard_and_leaks_nothing(tmp_path):
    s, app, c = make(tmp_path)
    app.state.conn.execute(
        "INSERT INTO journal(date,text,saved_at) VALUES ('2026-12-06',?,'2026-12-06T10:00:00')", (SECRET,)
    )
    app.state.conn.execute(
        "INSERT INTO job_state(name,last_attempt,last_error) VALUES ('x','t','ValueError at a.py:3 in f')"
    )
    app.state.conn.commit()
    assert c.post("/status/check", headers={"origin": "http://evil.example"}).status_code == 403
    r = c.post("/status/check", headers=H)
    assert r.status_code == 200 and "Sync and check now" in r.text
    assert "1 journals saved" in r.text and "ValueError at a.py:3 in f" in r.text
    assert "ollama" in r.text and "not reachable (URLError)" in r.text  # fails soft, error TYPE only
    assert "SECRET" not in r.text


def test_status_never_calls_the_model(tmp_path):
    class Boom:
        def chat_json(self, *a, **k):
            raise AssertionError("status must not call the model")

    s, app, c = make(tmp_path, llm=Boom())
    assert c.post("/status/check", headers=H).status_code == 200


def test_job_rows_flag_errors_stale_and_never_run(tmp_path):
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute(
        "INSERT INTO job_state(name,last_attempt,last_success,max_age_minutes) VALUES ('fresh','t','2026-12-06T11:50:00',30)"
    )
    c.execute(
        "INSERT INTO job_state(name,last_attempt,last_success,max_age_minutes) VALUES ('stale','t','2026-12-06T01:00:00',30)"
    )
    c.execute("INSERT INTO job_state(name,last_attempt,max_age_minutes) VALUES ('never','t',30)")
    c.execute("INSERT INTO job_state(name,last_attempt,last_error) VALUES ('old','t','ValueError: SECRET words')")
    rows = {r[1]: r for r in status._jobs(c, datetime(2026, 12, 6, 12, 0))}
    assert rows["job fresh"][0] == "PASS" and rows["job stale"][0] == "FAIL" and rows["job never"][0] == "INFO"
    assert rows["job old"][0] == "FAIL" and "SECRET" not in rows["job old"][2]


def test_gpu_share_comes_from_the_log_and_the_summary_counts_failures():
    assert status.GPU_RE.findall("a model on gpu=68% b\n c model on gpu=100% d") == ["68%", "100%"]
    assert status.summary([("PASS", "a", ""), ("FAIL", "b", "")]) == "1 problem"
    assert status.summary([("PASS", "a", "")]) == "all checks passed"


def test_service_worker_route_and_offline_page(tmp_path):
    s, app, c = make(tmp_path)
    r = c.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["service-worker-allowed"] == "/" and r.headers["cache-control"] == "no-cache"
    assert re.search(r"r\.method !== ['\"]GET['\"]", r.text)  # a journal POST is never intercepted
    assert "/api/" not in r.text and "journal" not in r.text.replace("journal, timeline", "")  # caches no app data
    off = c.get("/static/offline.html")
    assert off.status_code == 200 and "needful.lastSeen" in off.text and "needful.lastCheck" in off.text
    assert "serviceWorker.register('/sw.js')" in c.get("/").text


def test_smoke_report_has_no_journal_text_and_flags_a_down_app(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("smoke", Path("scripts/smoke.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    s = config.load()
    s.root = tmp_path
    s.cfg["ollama"]["url"] = "http://127.0.0.1:9"
    (tmp_path / "data").mkdir()
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute("INSERT INTO journal(date,text,saved_at) VALUES ('2026-12-06',?,'2026-12-06T10:00:00')", (SECRET,))
    c.commit()
    lines = mod.build(s, c, "http://127.0.0.1:9", started=False, up=False, now=datetime(2026, 12, 6, 12))
    text = "\n".join(lines)
    assert "FAIL  app_health" in text and "page /" not in text and "SECRET" not in text
    assert "1 journals saved" in text and lines[-1] == "=== end ==="


def test_android_probe_script_imports_cleanly_and_prints_names_only():
    import ast
    from pathlib import Path

    src = Path("scripts/windows/aw_android_probe.py").read_text(encoding="utf-8")
    ast.parse(src)
    assert "format_probe" in src and "events" not in src.replace("event counts", "")


def test_one_odd_job_row_becomes_a_fail_row_not_a_500():
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute(
        "INSERT INTO job_state(name,last_attempt,last_success,max_age_minutes) VALUES ('tz','t','2026-12-06T11:00:00+05:30',30)"
    )
    c.execute(
        "INSERT INTO job_state(name,last_attempt,last_success,max_age_minutes) VALUES ('ok','t','2026-12-06T11:50:00',30)"
    )
    rows = {r[1]: r for r in status._jobs(c, datetime(2026, 12, 6, 12, 0))}
    assert rows["job tz"][0] == "FAIL" and "TypeError" in rows["job tz"][2] and rows["job ok"][0] == "PASS"


def test_no_jobs_env_var_stops_startup_jobs(tmp_path, monkeypatch):
    from needful.api import main

    started = []
    real = config.load()
    real.root = tmp_path
    monkeypatch.setattr(config, "project_root", lambda: tmp_path)
    monkeypatch.setattr(config, "load", lambda: real)
    monkeypatch.setenv("NEEDFUL_NO_JOBS", "1")
    monkeypatch.setattr(main.threading.Thread, "start", lambda self: started.append(self))
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    main.run()
    for n in main.logs.NAMES:
        lg = logging.getLogger(n)
        for h in list(lg.handlers):
            h.close()
        lg.handlers = []
        lg.propagate = True
    assert started == []


def test_smoke_checks_loopback_only_and_starts_the_app_without_jobs():
    from pathlib import Path

    src = Path("scripts/smoke.py").read_text(encoding="utf-8")
    assert "binds_127.0.0.1_only" in src and '"NEEDFUL_NO_JOBS": "1"' in src and "mkdir(parents=True" in src


def test_offline_page_does_not_promise_that_unsaved_text_is_safe(tmp_path):
    s, app, c = make(tmp_path)
    t = c.get("/static/offline.html").text
    assert "Nothing you wrote is lost" not in t and "Copy your text" in t


def test_the_last_result_is_still_there_after_leaving_the_page_and_coming_back(tmp_path):
    s, app, c = make(tmp_path)
    assert "last check or sync" not in c.get("/status").text  # nothing yet: the plain page
    c.post("/status/check", headers=H)
    back = c.get("/status")  # as after Week and back to Status
    assert "last check or sync" in back.text and "database" in back.text and "ollama" in back.text


def test_learn_library_row_counts_versioned_items_and_claims(tmp_path):
    from needful.content import library

    s, app, c = make(tmp_path)
    s.cfg["cloud"] = {"url": "https://x.example"}
    (tmp_path / ".env").write_text("NEEDFUL_CLOUD_TOKEN=t\n")
    conn = app.state.conn
    it = {
        "url": "https://b.example/1",
        "title": "T",
        "publisher": "P",
        "published": "2026-12-07",
        "action": None,
        "fact": None,
        "parts": [{"title": "a", "body": "b"}],
        "questions": [],
        "signals": {"v": 2, "rules": 1},
        "claims": [{"text": "c", "figure": "4", "cited_url": None}, {"text": "d", "figure": "5", "cited_url": None}],
    }
    library.pull(
        conn,
        type("C", (), {"get": lambda self, p: {"items": [it], "cursor": 1, "more": False, "epoch": 1}})(),
        {"other": {"label": "o", "keywords": []}},
        datetime(2026, 12, 11, 12),
    )
    conn.commit()
    row = [r for r in status._library(s, conn) if r[1] == "learn library"][0]
    assert "1 with versioned checks, 1 with claims (2 claims: none checked yet)" in row[2] and "fetch.contact" in row[2]


def test_phone_file_warning_clears_after_an_import_even_though_aw_sync_touches_the_file(tmp_path):
    import os
    from needful.capture import android

    sync = tmp_path / "sync"
    (sync / "phone").mkdir(parents=True)
    f = sync / "phone" / "sync.db"
    f.write_bytes(b"x")
    cfg = {"android": {"sync_dir": str(sync)}}
    conn = db.connect(":memory:")
    db.migrate(conn)
    conn.execute("INSERT INTO job_state(name,last_attempt,last_success) VALUES ('aw_sync','t','2026-12-11T04:03:58')")
    warn = lambda: any("changed after the last aw-sync" in r[2] for r in status._sync_folder(cfg, conn))
    os.utime(f, (1797000000, 1797000000))  # the phone file: written after the job stamp below
    conn.execute("UPDATE job_state SET last_success='2026-12-11T00:00:00'")
    assert warn()  # never imported through this code yet: warns, as before
    android.remember_seen(conn, cfg, datetime(2026, 12, 11, 4, 4))  # an import finished: file time noted
    assert not warn()  # same file time even though it is newer than the job's start stamp
    os.utime(f, (1797000600, 1797000600))  # Syncthing delivers a newer phone file
    assert warn()


def test_navigation_has_three_main_items_and_a_more_menu_on_the_laptop_pages_and_the_phone_shell(tmp_path):
    import re
    from pathlib import Path

    s, app, c = make(tmp_path)
    main = ["Do", "Learn", "Journal"]
    for path, lit_more in (
        ("/", False),
        ("/journal", False),
        ("/week", True),
        ("/timeline", True),
        ("/status", True),
        ("/about", True),
    ):
        html = c.get(path).text
        nav = re.search(r'<nav class="tabs">(.*?)</nav>', html, re.S).group(1)
        top = re.findall(r"<a [^>]*>([^<]+)</a>", nav.split("<details")[0])
        menu = re.findall(r"<a [^>]*>([^<]+)</a>", nav.split("<details")[1])
        assert top == main and menu == [
            "Week",
            "Timeline",
            "Review queue",
            "Setup and About me",
            "Learn settings",
            "App settings",
            "Status",
            "Privacy ledger",
        ], path
        assert ("data-active" in nav) is lit_more, path
    shell = Path("cloud/app/index.html").read_text(encoding="utf-8")
    nav = re.search(r'<nav class="tabs".*?</nav>', shell, re.S).group(0)
    assert re.findall(r'data-tab="(\w+)"', nav.split("<details")[0]) == ["do", "learn", "journal"]
    assert re.findall(r'data-tab="(\w+)"', nav.split("<details")[1]) == [
        "week",
        "timeline",
        "review",
        "about",
        "model",
        "appearance",
        "status",
        "privacy",
    ]
