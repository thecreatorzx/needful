import logging
from datetime import date, datetime

from fastapi.testclient import TestClient

from needful import config, db, profile
from needful.api.main import create_app
from needful.capture import categorize
from needful.journal import extract
from needful.llm import FakeLLM
from needful.needs import calc

SEED = config.load().areas
H = {"origin": "http://127.0.0.1:8765"}


def conn():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def ep(c, area, minutes=60, status="auto", day="2026-12-03"):
    c.execute(
        "INSERT INTO episode(date, minutes, activity, area, source, status) VALUES (?,?,?,?,?,?)",
        (day, minutes, "x", area, "journal", status),
    )


def test_seed_keeps_ids_labels_and_episodes_and_adds_keys_found_in_data():
    c = conn()
    ep(c, "dsa")
    ep(c, "old_hobby")  # an area key that is not in the shipped list
    c.execute("INSERT INTO bandit(area, alpha, beta) VALUES ('gym', 2, 2)")
    assert profile.store.seed_if_empty(c, SEED) is True
    a = profile.store.areas(c)
    assert {"office_work", "dsa", "interview_prep", "other", "old_hobby", "gym"} <= set(a)
    assert a["dsa"]["label"] == SEED["dsa"]["label"] and a["dsa"]["icatus_divisions"] == [6]
    assert a["old_hobby"]["icatus_divisions"] == [] and a["old_hobby"]["label"] == "Old hobby"
    assert c.execute("SELECT COUNT(*) FROM episode WHERE area='dsa'").fetchone()[0] == 1
    assert profile.store.seed_if_empty(c, SEED) is False  # idempotent
    assert c.execute("SELECT onboarding_state FROM profile_meta").fetchone()[0] == "not_started"


def test_empty_database_still_gets_other_and_the_starting_list():
    c = conn()
    profile.store.seed_if_empty(c, {"x": {"label": "X", "keywords": ["a"], "icatus_divisions": [1]}})
    a = profile.store.areas(c)
    assert set(a) == {"x", "other"} and a["x"]["keywords"] == ["a"] and a["other"]["weekly_hours_target"] is None


def test_target_comes_from_a_profile_value_and_other_never_has_one():
    c = conn()
    profile.store.seed_if_empty(c, SEED)
    profile.store.set_value(c, "area.dsa.weekly_hours", "5")
    profile.store.set_value(c, "area.other.weekly_hours", "9")
    a = profile.store.areas(c)
    assert a["dsa"]["weekly_hours_target"] == 5.0 and a["other"]["weekly_hours_target"] is None


def test_rename_changes_the_label_only_and_rows_stay_reachable():
    c = conn()
    profile.store.seed_if_empty(c, SEED)
    ep(c, "dsa")
    profile.store.rename_area(c, "dsa", "Algorithms")
    assert profile.store.areas(c)["dsa"]["label"] == "Algorithms"
    assert c.execute("SELECT COUNT(*) FROM episode WHERE area='dsa'").fetchone()[0] == 1


def test_archive_hides_the_area_from_needs_and_keeps_old_rows_but_other_cannot_go():
    c = conn()
    profile.store.seed_if_empty(c, SEED)
    profile.store.set_value(c, "area.dsa.weekly_hours", "5")
    ep(c, "dsa")
    assert profile.store.archive_area(c, "dsa") is True
    assert profile.store.archive_area(c, "other") is False
    a = profile.store.areas(c)
    assert "dsa" not in a and "other" in a
    n = calc.compute(c, date(2026, 12, 4), a, config.load().cfg)
    assert "dsa" not in n["rows"]
    assert c.execute("SELECT COUNT(*) FROM episode WHERE area='dsa'").fetchone()[0] == 1
    assert "dsa" in profile.store.areas(c, include_archived=True)


def test_merge_moves_rows_everywhere_and_survives_key_clashes():
    c = conn()
    profile.store.seed_if_empty(c, SEED)
    ep(c, "dsa")
    c.execute(
        "INSERT INTO tracker_block(date,start,end,minutes,device,app,area) VALUES "
        "('2026-12-03','a','b',5,'pc','x','dsa')"
    )
    c.execute("INSERT INTO label_cache(key, area) VALUES ('k','dsa')")
    c.execute("INSERT INTO weekly_rating(week, area, rating) VALUES ('2026-W49','dsa',2)")
    c.execute("INSERT INTO weekly_rating(week, area, rating) VALUES ('2026-W49','interview_prep',4)")  # clash
    c.execute("INSERT INTO bandit(area, alpha, beta) VALUES ('dsa', 2, 2)")
    c.commit()
    assert profile.store.merge_area(c, "dsa", "interview_prep") is True
    for t in ("episode", "tracker_block", "label_cache", "weekly_rating", "bandit"):
        assert c.execute(f"SELECT COUNT(*) FROM {t} WHERE area='dsa'").fetchone()[0] == 0, t
    assert c.execute("SELECT COUNT(*) FROM episode WHERE area='interview_prep'").fetchone()[0] == 1
    assert c.execute("SELECT rating FROM weekly_rating WHERE area='interview_prep'").fetchone()[0] == 4
    assert "dsa" not in profile.store.areas(c)
    assert profile.store.merge_area(c, "other", "interview_prep") is False  # the catch-all stays


def test_label_only_area_is_a_wildcard_but_does_not_break_existing_areas():
    mine = dict(SEED, guitar={"label": "Guitar", "keywords": ["guitar"], "icatus_divisions": []})
    assert extract.assign_area(2, "cleaned the flat", mine) == ("other", "division")  # unchanged: one explicit area
    assert extract.assign_area(6, "guitar practice", mine) == ("guitar", "keyword")  # a keyword hit wins
    assert extract.assign_area(6, "something vague", mine) == (None, "ambiguous")  # still the user's call
    assert extract.assign_area(1, "paperwork", mine) == ("office_work", "division")
    only = {"x": {"label": "X", "keywords": [], "icatus_divisions": []}}
    assert extract.assign_area(5, "anything", only) == ("x", "division")  # sole candidate: counted


def test_label_only_area_extracts_without_crashing_and_lands_auto_when_alone():
    text = "Practised guitar from 18:00 to 19:00 and felt calm."
    reply = {
        "day": {"wake": None, "sleep": None, "energy": None, "mood": None, "note": None},
        "commitments": [],
        "episodes": [
            {
                "start": "18:00",
                "end": "19:00",
                "stated_text": None,
                "activity": "guitar practice",
                "icatus_division": 6,
                "feeling": 1,
                "energy": None,
                "inferred_fields": [],
                "evidence_quote": "Practised guitar from 18:00 to 19:00",
            }
        ],
    }
    mine = dict(SEED, guitar={"label": "Guitar", "keywords": ["guitar"], "icatus_divisions": []})
    r = extract.extract_journal(FakeLLM(".", {"journal_extract": reply}), text, date(2026, 12, 3), mine)
    assert r["episodes"][0]["area"] == "guitar" and r["episodes"][0]["status"] == "auto"
    amb = dict(SEED, guitar={"label": "Guitar", "keywords": [], "icatus_divisions": []})
    r = extract.extract_journal(FakeLLM(".", {"journal_extract": reply}), text, date(2026, 12, 3), amb)
    assert r["episodes"][0]["area"] is None and r["episodes"][0]["status"] == "needs_review"


def test_load_rules_skips_an_inactive_area_and_logs_only_a_count(tmp_path, caplog):
    f = tmp_path / "r.yaml"
    f.write_text(
        "rules:\n  - {domains: [a.com], division: 6, area: SECRETAREA}\n"
        "  - {domains: [b.com], division: 6, area: dsa}\n"
    )
    with caplog.at_level(logging.INFO, logger="needful.app"):
        kept = categorize.load_rules(f, SEED)
    assert [r["area"] for r in kept] == ["dsa"]
    assert "skipped 1 rule" in caplog.text and "SECRETAREA" not in caplog.text


def test_app_reads_the_profile_per_request_and_an_archived_area_leaves_the_week_page(tmp_path):
    s = config.load()
    s.root = tmp_path
    app = create_app(s, conn=db.connect(":memory:"))
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    assert "DSA" in c.get("/week").text or "dsa" in c.get("/week").text.lower()
    with app.state.lock:
        profile.store.rename_area(app.state.conn, "dsa", "Zebra studies")
        app.state.conn.commit()
    assert "Zebra studies" in c.get("/week").text
    with app.state.lock:
        profile.store.archive_area(app.state.conn, "dsa")
        app.state.conn.commit()
    assert "Zebra studies" not in c.get("/week").text


def test_setup_step_one_can_restore_an_archived_area(tmp_path):
    s = config.load()
    s.root = tmp_path
    app = create_app(s, conn=db.connect(":memory:"))
    c = TestClient(app, base_url="http://127.0.0.1:8765")
    h = {"origin": "http://127.0.0.1:8765"}
    with app.state.lock:
        profile.store.archive_area(app.state.conn, "dsa")
        app.state.conn.commit()
    page = c.get("/setup?step=1").text
    assert 'name="restore" value="dsa"' in page
    c.post("/setup", data={"step": "1", "act": "save", "restore": "dsa"}, headers=h)
    assert "dsa" in profile.store.areas(app.state.conn)
    assert 'name="restore"' not in c.get("/setup?step=1").text
