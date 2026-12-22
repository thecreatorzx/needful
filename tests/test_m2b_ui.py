import pytest
from fastapi.testclient import TestClient

from needful import config, db
from needful.api.main import create_app

TS = "laptop.tail1234.ts.net"


def make(tmp_path, extra=None):
    s = config.load()
    s.root = tmp_path
    if extra is not None:
        s.cfg["server"]["extra_hosts"] = extra
    return TestClient(create_app(s, conn=db.connect(":memory:")), base_url="http://127.0.0.1:8765")


@pytest.mark.parametrize("path", ["/", "/journal", "/timeline", "/week"])
def test_pages_are_mobile_and_installable(tmp_path, path):
    t = make(tmp_path).get(path).text
    assert 'name="viewport"' in t and "viewport-fit=cover" in t
    assert 'rel="manifest"' in t and "/static/app.css" in t
    assert 'aria-current="page"' in t


def test_manifest_and_icons_served(tmp_path):
    c = make(tmp_path)
    m = c.get("/static/manifest.webmanifest")
    assert m.status_code == 200
    j = m.json()
    assert j["name"] == "Needful" and j["display"] == "standalone"
    for icon in j["icons"]:
        r = c.get(icon["src"])
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert c.get("/static/icon-180.png").status_code == 200


def test_tailnet_host_allowed_only_when_listed(tmp_path):
    assert make(tmp_path).get("/health", headers={"host": TS}).status_code == 400
    c = make(tmp_path, [TS])
    assert c.get("/health", headers={"host": TS}).status_code == 200
    assert c.get("/health", headers={"host": "evil.example.com"}).status_code == 400


def test_origin_check_uses_extra_hosts(tmp_path):
    c = make(tmp_path, [TS])
    ok = c.post("/journal", data={"date": "2026-12-01", "text": " "}, headers={"host": TS, "origin": f"https://{TS}"},
                follow_redirects=False)
    assert ok.status_code == 303
    bad = c.post("/journal", data={"date": "2026-12-01", "text": " "}, headers={"host": TS, "origin": "https://evil.example.com"})
    assert bad.status_code == 403


@pytest.mark.parametrize("bad", ["*", "0.0.0.0", "0.0.0.0:8765", "Evil Host", "a/b", "", 5])
def test_extra_hosts_validation(tmp_path, bad):
    (tmp_path / "config.yaml").write_text(
        f"server: {{host: 127.0.0.1, port: 8765, extra_hosts: [{bad!r}]}}\n".replace("'", '"'))
    (tmp_path / "areas.yaml").write_text("areas: {}\n")
    with pytest.raises(ValueError):
        config.load(tmp_path)


def test_local_override_merges_and_is_not_packed(tmp_path):
    (tmp_path / "config.yaml").write_text("server: {host: 127.0.0.1, port: 8765}\nactivitywatch: {enabled: false, url: x}\n")
    (tmp_path / "areas.yaml").write_text("areas: {}\n")
    (tmp_path / "config.local.yaml").write_text(f"activitywatch: {{enabled: true}}\nserver: {{extra_hosts: [{TS}]}}\n")
    s = config.load(tmp_path)
    assert s.cfg["activitywatch"] == {"enabled": True, "url": "x"}
    assert s.cfg["server"]["port"] == 8765 and s.cfg["server"]["extra_hosts"] == [TS]
    assert "config.local.yaml" in open("scripts/pack.py").read()


def test_startup_jobs_are_exposed_for_background_start(tmp_path):
    from fastapi import FastAPI  # noqa: F401
    c = make(tmp_path)
    assert callable(c.app.state.run_jobs)


def test_journal_over_the_limit_is_not_saved_and_the_text_is_kept():
    from needful import config, db
    s = config.load()
    s.cfg["journal"] = {"max_chars": 5000, "max_words": 10}
    app = create_app(s, conn=db.connect(":memory:"))
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    long = "word " * 20  # 20 words, over the 10-word limit
    r = c.post("/journal", data={"date": "2026-12-06", "text": long}, headers={"origin": "http://127.0.0.1:8765"})
    assert r.status_code == 400 and "Too long" in r.text and "word word word" in r.text  # text kept in the box
    assert app.state.conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 0
    crlf = "a\r\nb"  # a CRLF counts once, so this is far under the limit
    r = c.post("/journal", data={"date": "2026-12-06", "text": crlf}, headers={"origin": "http://127.0.0.1:8765"}, follow_redirects=False)
    assert r.status_code == 303
    assert app.state.conn.execute("SELECT text FROM journal").fetchone()[0] == "a\nb"
    page = c.get("/journal").text
    assert 'data-max="5000"' in page and 'data-max-words="10"' in page and 'id="wc"' in page and 'id="clear"' in page and 'id="copy"' not in page


def test_text_stays_in_the_box_after_saving_and_after_an_empty_submit():
    from needful import config, db
    app = create_app(config.load(), conn=db.connect(":memory:"), llm=None)
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    r = c.post("/journal", data={"date": "2026-12-06", "text": "KEEP ME"}, headers=h, follow_redirects=True)
    assert "KEEP ME" in r.text  # still in the box after the save (extraction may fail here: no Ollama)
    r = c.post("/journal", data={"date": "2026-12-06", "text": "  "}, headers=h, follow_redirects=True)
    assert "KEEP ME" in r.text  # an empty submit (after Clear) does not delete the saved entry


def test_journal_page_blocks_a_second_save_while_analysing():
    from needful import config, db
    app = create_app(config.load(), conn=db.connect(":memory:"), llm=None)
    page = TestClient(app, base_url="http://127.0.0.1:8765").get("/journal").text
    assert "Analysing..." in page and "dataset.busy" in page and "up to a minute" in page


def _replace_app(replies):
    """An app whose model returns the next reply in `replies` on each journal save."""
    from datetime import datetime
    from needful import config, db
    from needful.llm import FakeLLM

    class Seq(FakeLLM):
        def chat_json(self, system, user, schema, purpose):
            self.calls.append(purpose)
            return replies[min(len(self.calls), len(replies)) - 1]

    return create_app(config.load(), conn=db.connect(":memory:"), llm=Seq("x"), now=lambda: datetime(2026, 12, 6, 21, 0))


def _reply(activity):
    return {"day": {}, "episodes": [{"start": "10:00", "end": "11:00", "stated_text": None, "activity": activity,
                                     "icatus_division": 6, "feeling": 0, "energy": None, "inferred_fields": [],
                                     "evidence_quote": activity}], "commitments": []}


def test_saving_again_replaces_the_day_and_the_page_asks_first():
    app = _replace_app([_reply("first idea"), _reply("second idea")])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    first = c.get("/journal?date=2026-12-06").text
    assert "Save and extract" in first and "REPLACE" in first and "window.confirm" in first
    c.post("/journal", data={"date": "2026-12-06", "text": "first idea"}, headers=h)
    page = c.get("/journal?date=2026-12-06").text
    assert "Replace and re-analyse" in page and '"2026-12-06": "2026-12-06 21:00"' in page  # the saved day the popup reads
    r = c.post("/journal", data={"date": "2026-12-06", "text": "second idea"}, headers=h, follow_redirects=True)
    assert "Replaced the earlier entry" in r.text
    acts = [x[0] for x in app.state.conn.execute("SELECT activity FROM episode")]
    assert acts == ["second idea"]  # the first extraction is gone, not added to
    assert app.state.conn.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 1


def test_unchanged_text_and_a_save_during_analysis_are_not_analysed_again():
    app = _replace_app([_reply("same")])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    c.post("/journal", data={"date": "2026-12-06", "text": "same"}, headers=h)
    r = c.post("/journal", data={"date": "2026-12-06", "text": "same"}, headers=h, follow_redirects=True)
    assert "Nothing changed" in r.text
    app.state.journal_inflight.add("2026-12-06")  # an analysis for this day is running
    r = c.post("/journal", data={"date": "2026-12-06", "text": "different"}, headers=h, follow_redirects=True)
    assert "already being analysed" in r.text
    assert app.state.conn.execute("SELECT text FROM journal").fetchone()[0] == "same"  # refused before anything was written
    app.state.journal_inflight.clear()
    r = c.post("/journal", data={"date": "2026-12-06", "text": "different"}, headers=h, follow_redirects=True)
    assert "Replaced the earlier entry" in r.text


def test_a_failed_analysis_can_be_retried_with_the_same_text():
    from datetime import datetime
    from needful import config, db
    from needful.llm import FakeLLM
    app = create_app(config.load(), conn=db.connect(":memory:"), llm=FakeLLM("x"), now=lambda: datetime(2026, 12, 6, 21, 0))
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    for _ in range(2):  # no recorded reply: extraction fails, so the retry must not be skipped as "unchanged"
        r = c.post("/journal", data={"date": "2026-12-06", "text": "retry me"}, headers=h, follow_redirects=True)
        assert "extraction failed" in r.text and "Nothing changed" not in r.text


def test_same_text_is_analysed_again_after_the_double_tap_window():
    from datetime import datetime, timedelta
    from needful import config, db
    from needful.llm import FakeLLM
    clock = {"t": datetime(2026, 12, 6, 21, 0)}
    llm = FakeLLM("x", {"journal_extract": _reply("again")})
    app = create_app(config.load(), conn=db.connect(":memory:"), llm=llm, now=lambda: clock["t"])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    c.post("/journal", data={"date": "2026-12-06", "text": "same"}, headers=h)
    clock["t"] += timedelta(minutes=10)  # e.g. the user added areas since the first run
    r = c.post("/journal", data={"date": "2026-12-06", "text": "same"}, headers=h, follow_redirects=True)
    assert "Replaced the earlier entry" in r.text and len(llm.calls) == 2


def test_journal_status_reports_a_running_analysis_for_that_day_only():
    app = _replace_app([_reply("x")])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    assert c.get("/journal/status?date=2026-12-06").json() == {"analysing": False}
    app.state.journal_inflight.add("2026-12-06")
    assert c.get("/journal/status?date=2026-12-06").json() == {"analysing": True}
    assert c.get("/journal/status?date=2026-12-05").json() == {"analysing": False}
    assert "/journal/status" in c.get("/journal?date=2026-12-06").text  # the page asks the server on load


def test_each_day_opens_with_its_own_journal_and_breakdown_and_the_date_field_navigates():
    app = _replace_app([_reply("alpha idea"), _reply("beta idea")])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    c.post("/journal", data={"date": "2026-12-05", "text": "alpha text"}, headers=h)
    c.post("/journal", data={"date": "2026-12-06", "text": "beta text"}, headers=h)
    a, b, none = (c.get(f"/journal?date=2026-12-0{d}").text for d in (5, 6, 4))
    assert "alpha text" in a and "alpha idea" in a and "beta text" not in a and "beta idea" not in a
    assert "beta text" in b and "beta idea" in b and "alpha text" not in b and "alpha idea" not in b
    assert "alpha" not in none and "beta" not in none and "Save and extract" in none  # a day with no entry opens empty
    assert 'dateEl.addEventListener("change"' in a and '/journal?date=' in a  # picking a day opens it
    # the date is locked while a day is analysed, and every progress check is about the submitted day
    assert "dateEl.readOnly = on" in a and "dateEl.value = curDay" in a and "var day = curDay;" in a
    t = c.get("/timeline?date=2026-12-05").text
    assert "alpha idea" in t and "beta idea" not in t  # timeline and week have their own Show button


def test_an_analysis_that_finds_nothing_keeps_the_earlier_one():
    empty = {"day": {}, "episodes": [], "commitments": []}
    app = _replace_app([_reply("first idea"), empty])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    long_text = "I studied graph problems this morning and then I went for a long walk and after that I read a book " * 2
    c.post("/journal", data={"date": "2026-12-06", "text": long_text}, headers=h)
    r = c.post("/journal", data={"date": "2026-12-06", "text": long_text + " again"}, headers=h, follow_redirects=True)
    assert "found no activities" in r.text and "first idea" in r.text  # the earlier rows are still there


def test_status_buttons_report_live_progress_and_the_finish_time(tmp_path):
    c = make(tmp_path)
    assert c.get("/status/progress").json() == {"running": False, "task": None, "line": "", "elapsed": 0}
    page = c.get("/status").text
    assert 'id="live"' in page and "/status/progress" in page and page.count('class="job"') == 1
    r = c.post("/status/check", headers={"origin": "http://127.0.0.1:8765"})
    assert r.status_code == 200 and "finished in" in r.text
    j = c.get("/status/progress").json()
    assert j["running"] is False and j["line"].startswith("Checking")  # the last step it reported stays readable


def test_a_model_miss_is_retried_once_and_an_empty_result_never_replaces_a_good_analysis():
    # laptop log: episodes=0 on an entry that gave 7-8 on other runs, while its plan for tomorrow still counted as a commitment
    miss = {"day": {}, "episodes": [], "commitments": [{"text": "do some dsa", "due_date": None}]}
    text = "I studied graph problems this morning and then I went for a long walk and after that I read a book " * 2
    h = {"origin": "http://127.0.0.1:8765"}
    app = _replace_app([_reply("first idea"), miss, _reply("retry idea")])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    c.post("/journal", data={"date": "2026-12-06", "text": text}, headers=h)
    r = c.post("/journal", data={"date": "2026-12-06", "text": text + " again"}, headers=h, follow_redirects=True)
    assert "retry idea" in r.text and "first idea" not in r.text and "Replaced the earlier entry" in r.text
    app = _replace_app([_reply("first idea"), miss, miss])
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    c.post("/journal", data={"date": "2026-12-06", "text": text}, headers=h)
    r = c.post("/journal", data={"date": "2026-12-06", "text": text + " again"}, headers=h, follow_redirects=True)
    assert "found no activities" in r.text and "first idea" in r.text  # asked twice, then the earlier rows were kept
