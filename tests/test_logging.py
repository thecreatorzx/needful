import importlib.util
import logging
import sys
import threading
import urllib.error
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from needful import config, db, logs
from needful.api.main import create_app
from needful.jobs import runner
from needful.journal import store

H = {"origin": "http://127.0.0.1:8765"}
SECRET = "SECRET journal words"


@pytest.fixture
def logfile(tmp_path):
    """Real log setup in tmp_path; handlers are closed and removed afterwards even if the test fails."""
    path = logs.setup(tmp_path)
    yield path
    for n in logs.NAMES:
        lg = logging.getLogger(n)
        for h in list(lg.handlers):
            h.close()
        lg.handlers = []
        lg.propagate = True


def flush():
    for h in logging.getLogger("needful").handlers:
        h.flush()


def boom():
    raise ValueError(SECRET)


def test_describe_has_type_and_place_but_no_message():
    try:
        boom()
    except ValueError as e:
        d = logs.describe(e)
    assert "ValueError" in d and "boom" in d and "SECRET" not in d


def test_failed_job_stores_no_message(tmp_path):
    c = db.connect(":memory:")
    db.migrate(c)
    env = runner.Env(lambda: False, lambda: False)
    res = runner.run_due(
        c, [runner.Job("a", lambda ctx: boom(), 5)], datetime(2026, 12, 6, 12), env, tmp_path / "l", {}
    )
    assert res == {"a": "failed"}
    err = c.execute("SELECT last_error FROM job_state WHERE name='a'").fetchone()[0]
    assert err.startswith("ValueError") and "SECRET" not in err


def test_setup_writes_the_log_file(logfile):
    logging.getLogger("needful.app").info("hello %s", "log")
    flush()
    assert "hello log" in logfile.read_text(encoding="utf-8")


class Down:
    def chat_json(self, *a, **k):
        raise urllib.error.URLError(ConnectionRefusedError(111, SECRET))  # what urlopen really raises


def test_failed_extraction_is_logged_without_the_journal(tmp_path, caplog):
    s = config.load()
    s.root = tmp_path
    c = TestClient(create_app(s, conn=db.connect(":memory:"), llm=Down()), base_url="http://127.0.0.1:8765")
    with caplog.at_level(logging.INFO, logger="needful.app"):
        r = c.post("/journal", data={"date": "2026-12-06", "text": SECRET}, headers=H, follow_redirects=False)
    assert r.status_code == 303 and "msg=failed" in r.headers["location"]
    text = caplog.text
    assert (
        "journal saved day=2026-12-06" in text
        and "extraction failed" in text
        and "URLError <- ConnectionRefusedError(errno=111)" in text
    )
    assert "SECRET" not in text


def test_bad_host_is_logged(tmp_path, caplog):
    s = config.load()
    s.root = tmp_path
    c = TestClient(create_app(s, conn=db.connect(":memory:")), base_url="http://127.0.0.1:8765")
    with caplog.at_level(logging.WARNING, logger="needful.app"):
        assert c.get("/health", headers={"host": "x.ts.net"}).status_code == 400
    assert "rejected bad host" in caplog.text and "x.ts.net" in caplog.text


def test_gpu_share_unknown_when_ollama_is_down():
    from needful.llm import OllamaLLM

    assert OllamaLLM("http://127.0.0.1:9", "m")._gpu_share() == "unknown"


def test_debug_report_has_counts_not_journal_text(tmp_path):
    s = config.load()
    s.root = tmp_path
    (tmp_path / "data").mkdir()
    c = db.connect(s.db_path)
    db.migrate(c)
    store.save_journal(c, date(2026, 12, 6), SECRET, datetime(2026, 12, 6, 12))
    c.commit()
    c.close()
    spec = importlib.util.spec_from_file_location("debug_report", Path("scripts/debug_report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rep = mod.build(s)
    assert "journal" in rep and "count=1" in rep and "never_extracted=1" in rep
    assert "SECRET" not in rep and "(no log file yet)" in rep


def test_library_traceback_in_the_log_has_no_message(logfile):
    try:
        boom()
    except ValueError:
        logging.getLogger("uvicorn.error").error("Exception in ASGI application", exc_info=True)
    logging.getLogger("uvicorn.error").error("with stack", stack_info=True)
    flush()
    text = logfile.read_text(encoding="utf-8")
    assert "Exception in ASGI application" in text and "ValueError" in text and "SECRET" not in text
    assert "Traceback" not in text and "Stack (most recent" not in text


def test_describe_never_prints_a_string_errno_but_keeps_zero():
    assert "SECRET" not in logs.describe(OSError(SECRET, "x"))
    assert "errno=0" in logs.describe(OSError(0, "x"))


def test_describe_chains_urlerror_and_http_code():
    d = logs.describe(urllib.error.URLError(ConnectionRefusedError(111, SECRET)))
    assert d.startswith("URLError <- ConnectionRefusedError(errno=111)") and "SECRET" not in d
    h = logs.describe(urllib.error.HTTPError("http://x/SECRET", 404, SECRET, {}, None))
    assert "HTTPError(code=404)" in h and "SECRET" not in h


def test_malformed_origin_is_403_not_500(tmp_path):
    s = config.load()
    s.root = tmp_path
    c = TestClient(create_app(s, conn=db.connect(":memory:")), base_url="http://127.0.0.1:8765")
    r = c.post("/journal", data={"date": "2026-12-06", "text": "x"}, headers={"origin": "http://["})
    assert r.status_code == 403


def test_request_log_has_no_query_and_no_line_breaks(tmp_path, caplog):
    s = config.load()
    s.root = tmp_path
    c = TestClient(create_app(s, conn=db.connect(":memory:")), base_url="http://127.0.0.1:8765")
    with caplog.at_level(logging.INFO, logger="needful.app"):
        c.get("/journal?date=2026-12-06&text=SECRETQUERY")
        c.get("/a%E2%80%A8b")  # U+2028 in the path
    assert "GET '/journal' -> 200" in caplog.text and "SECRETQUERY" not in caplog.text
    fmt = logs.SafeFormatter("%(message)s")
    for r in caplog.records:
        assert "\u2028" not in fmt.format(r)


def test_rollover_permission_error_keeps_logging(logfile, monkeypatch):
    from logging.handlers import RotatingFileHandler

    monkeypatch.setattr(RotatingFileHandler, "doRollover", lambda self: (_ for _ in ()).throw(PermissionError()))
    fh = logging.getLogger("needful").handlers[0]
    fh.maxBytes = 10
    for i in range(5):
        logging.getLogger("needful.app").info("line %d", i)
    flush()
    assert "line 4" in logfile.read_text(encoding="utf-8")


def _report_module():
    spec = importlib.util.spec_from_file_location("debug_report", Path("scripts/debug_report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_debug_report_hides_old_errors_and_escapes_log_oddities(tmp_path):
    s = config.load()
    s.root = tmp_path
    (tmp_path / "data" / "logs").mkdir(parents=True)
    c = db.connect(s.db_path)
    db.migrate(c)
    c.execute("INSERT INTO job_state(name, last_attempt, last_error) VALUES ('old','t',?)", ("ValueError: " + SECRET,))
    c.execute(
        "INSERT INTO job_state(name, last_attempt, last_error) VALUES ('new','t',?)",
        ("URLError <- ConnectionRefusedError(errno=111) at x.py:3 in f",),
    )
    c.commit()
    c.close()
    (tmp_path / "data" / "logs" / "needful.log").write_text("ok line\nodd \x1b[31m\u2028 line\n", encoding="utf-8")
    rep = _report_module().build(s)
    assert "SECRET" not in rep and "(old format, hidden)" in rep
    assert "ConnectionRefusedError(errno=111) at x.py:3 in f" in rep
    assert "\x1b" not in rep and "\u2028" not in rep and "\\x1b" in rep


def test_hooks_log_a_thread_crash_without_the_message(logfile):
    old = sys.excepthook, threading.excepthook
    try:
        logs.install_hooks()
        logging.getLogger("needful.crash").handlers = logging.getLogger("needful").handlers
        t = threading.Thread(target=boom, name="worker")
        t.start()
        t.join()
    finally:
        sys.excepthook, threading.excepthook = old
    flush()
    text = logfile.read_text(encoding="utf-8")
    assert "uncaught in thread worker" in text and "ValueError" in text and "SECRET" not in text


def test_run_logs_a_startup_failure_and_reraises(tmp_path, monkeypatch):
    from needful.api import main

    monkeypatch.setattr(config, "project_root", lambda: tmp_path)

    def bad():
        raise ValueError(SECRET)

    monkeypatch.setattr(config, "load", bad)
    old = sys.excepthook, threading.excepthook
    try:
        with pytest.raises(ValueError):
            main.run()
        for n in logs.NAMES:
            for h in logging.getLogger(n).handlers:
                h.flush()
        text = (tmp_path / "data" / "logs" / "needful.log").read_text(encoding="utf-8")
    finally:
        sys.excepthook, threading.excepthook = old
        for n in logs.NAMES:
            lg = logging.getLogger(n)
            for h in list(lg.handlers):
                h.close()
            lg.handlers = []
            lg.propagate = True
    assert "startup failed" in text and "ValueError" in text and "SECRET" not in text


def test_debug_report_journal_part_is_opt_in(tmp_path):
    s = config.load()
    s.root = tmp_path
    (tmp_path / "data").mkdir()
    c = db.connect(s.db_path)
    db.migrate(c)
    jid = store.save_journal(c, date(2026, 12, 6), SECRET + "\nsecond line", datetime(2026, 12, 6, 12))
    c.execute(
        "INSERT INTO episode(date, minutes, activity, area, source, status, journal_id) "
        "VALUES ('2026-12-06', 30, 'EPISODE ACTIVITY', 'dsa', 'journal', 'auto', ?)",
        (jid,),
    )
    c.commit()
    c.close()
    mod = _report_module()
    assert "SECRET" not in mod.build(s) and "EPISODE ACTIVITY" not in mod.build(s)
    rep = mod.build(s, with_journal=True)
    assert (
        "SECRET journal words" in rep
        and "    second line" in rep
        and "min=30.0 area=dsa" in rep
        and "| EPISODE ACTIVITY" in rep
    )


def test_num_thread_is_sent_only_when_set(monkeypatch):
    from needful import llm as L

    sent = []

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return b'{"message": {"content": "{}"}}'

    monkeypatch.setattr(L.urllib.request, "urlopen", lambda req, timeout=0: (sent.append(req.data), R())[1])
    for n in (None, 4):
        L.OllamaLLM("http://x", "m", num_thread=n).chat_json("s", "u", {"type": "object"}, "t")
    assert b"num_thread" not in sent[0] and b'"num_thread": 4' in sent[1]


def test_claude_log_is_a_noop_until_configured_and_never_writes_text(tmp_path):
    from needful import claude_log

    claude_log.configure(None)
    claude_log.note("anything", n=1)  # not configured: nothing happens, nothing raises
    assert not (tmp_path / "data").exists()
    claude_log.configure(tmp_path)
    try:
        claude_log.note(
            "probe",
            n=3,
            secs=1.26,
            ok=True,
            none=None,
            code="not_needs_review",
            text=SECRET,
            url="https://x.test/a?q=1",
            area="Sentinel Area Slug",
            mixed="Has Capitals",
        )
        try:
            raise ValueError(SECRET)
        except ValueError as e:
            claude_log.error("probe_failed", e)
        body = (tmp_path / "data" / "claude_logs.txt").read_text(encoding="utf-8")
    finally:
        claude_log.configure(None)
    assert "n=3 secs=1.3 ok=True none=None code=not_needs_review" in body
    assert "text=? url=? area=? mixed=?" in body
    assert "ValueError at" in body and "test_logging.py" in body
    assert SECRET not in body and "Sentinel" not in body and "x.test" not in body


def test_claude_log_caps_its_size_and_keeps_the_newest(tmp_path):
    from needful import claude_log

    claude_log.configure(tmp_path)
    try:
        monkey = claude_log.MAX_BYTES
        claude_log.MAX_BYTES = 2000
        for i in range(200):
            claude_log.note("fill", i=i)
        body = (tmp_path / "data" / "claude_logs.txt").read_text(encoding="utf-8")
    finally:
        claude_log.MAX_BYTES = monkey
        claude_log.configure(None)
    assert len(body) < 4000 and "i=199" in body and "i=0 " not in body


def test_app_hooks_write_reason_codes_not_content(tmp_path):
    from fastapi.testclient import TestClient
    from needful import claude_log, config, db
    from needful.api.main import create_app
    from needful.llm import FakeLLM

    claude_log.configure(tmp_path)
    try:
        app = create_app(
            config.load(),
            conn=db.connect(":memory:"),
            llm=FakeLLM("x", {"journal_extract": {"day": {}, "episodes": [], "commitments": []}}),
        )
        c = TestClient(app, base_url="http://127.0.0.1:8765")
        h = {"origin": "http://127.0.0.1:8765"}
        c.post("/journal", data={"date": "2026-12-06", "text": SECRET}, headers=h, follow_redirects=False)
        c.post("/review/assign", data={"episode_id": 9999, "area": "Sentinel Area Slug"}, headers=h)
        c.post("/review/assign", data={"episode_id": 9999, "area": "other"}, headers=h)
        body = (tmp_path / "data" / "claude_logs.txt").read_text(encoding="utf-8")
    finally:
        claude_log.configure(None)
    assert "app.journal_save chars=" in body and "app.review_assign reason=bad_area" in body
    assert "app.review_assign reason=unknown_id" in body
    assert SECRET not in body and "Sentinel" not in body


def test_claude_report_scrubs_addresses_and_secrets(monkeypatch):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "claude_report.py"
    spec = importlib.util.spec_from_file_location("claude_report", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setenv("USERNAME", "janedoe")
    out = m.scrub("C:\\Users\\JaneDoe\\x a@b.com 100.64.1.2 pc.tail1234.ts.net")
    assert "JaneDoe" not in out and "a@b.com" not in out and "100.64.1.2" not in out and ".ts.net" not in out
    key = "sk-ant-api03-AbCdEf1234567890XyZ"
    out = m.scrub(f"key {key} token=hunter2 password: abc ghp_1234567890abcdefghij aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3g")
    assert key not in out and "hunter2" not in out and "ghp_1234" not in out and "aB3dE6gH9jK2" not in out
    assert m.scrub("leetcode.com chrome.exe 30min") == "leetcode.com chrome.exe 30min"  # usage names pass through


def test_claude_report_usage_and_data_rows(tmp_path):
    import importlib.util
    import sqlite3
    from pathlib import Path
    from needful import db

    path = Path(__file__).resolve().parents[1] / "scripts" / "claude_report.py"
    spec = importlib.util.spec_from_file_location("claude_report2", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.usage_rows(tmp_path / "none.db") == ["(no database yet)"]
    con = db.connect(tmp_path / "u.db")
    db.migrate(con)
    con.execute(
        "INSERT INTO tracker_block (date,start,end,minutes,device,app,domain,area,label_source) "
        "VALUES ('2026-12-01','2026-12-01T10:00','2026-12-01T10:30',30,'laptop','chrome.exe','leetcode.com','dsa','rule')"
    )
    con.commit()
    con.close()
    out = "\n".join(m.usage_rows(tmp_path / "u.db"))
    assert "chrome.exe [laptop] 30min area=dsa label=rule" in out and "leetcode.com" in out
    con = db.connect(tmp_path / "u.db")
    con.execute("INSERT INTO profile_area (area_id, label) VALUES ('dsa', 'DSA practice')")
    con.commit()
    con.close()
    data = "\n".join(m.data_rows(tmp_path / "u.db"))
    assert "dsa | DSA practice" in data and "--- episodes" in data
