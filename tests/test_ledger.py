import json
from datetime import date, timedelta

from fastapi.testclient import TestClient

from needful import config, db, profile
from needful.api.main import create_app
from needful.needs import calc, ledger

TODAY = date(2026, 12, 6)
H = {"origin": "http://127.0.0.1:8765"}
AREAS = {"dsa": {"label": "DSA", "weekly_hours_target": 5}, "reels": {"label": "Reels", "weekly_hours_target": None},
         "gym": {"label": "Gym", "weekly_hours_target": None}, "other": {"label": "Other", "weekly_hours_target": None}}
VALS = {"area.dsa.class": "invest", "area.gym.class": "rest", "area.reels.class": "drain"}


def fresh():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def day(conn, d, mood=4, journal=True):
    jid = None
    if journal:
        jid = conn.execute("INSERT INTO journal(date, text, saved_at) VALUES (?, 'x', ?)", (d, d)).lastrowid
    conn.execute("INSERT OR REPLACE INTO day(date, journal_id, mood) VALUES (?, ?, ?)", (d, jid, mood))


def ep(conn, d, minutes, area, source="journal", blocks=None, status="auto"):
    return conn.execute("INSERT INTO episode(date, minutes, area, source, status, tracker_block_ids) VALUES (?,?,?,?,?,?)",
                        (d, minutes, area, source, status, json.dumps(blocks) if blocks is not None else None)).lastrowid


def block(conn, d, app, minutes=30, device="laptop", n=[0]):
    n[0] += 1
    return conn.execute("INSERT INTO tracker_block(date, start, end, minutes, device, app) VALUES (?,?,?,?,?,?)",
                        (d, f"{d}T10:{n[0]:02d}", f"{d}T11:{n[0]:02d}", minutes, device, app)).lastrowid


def run(conn, vals=VALS):
    return ledger.compute(conn, TODAY, AREAS, vals)


def test_class_precedence_app_over_area_over_default():
    c = fresh()
    d = "2026-12-05"
    day(c, d)
    b1 = block(c, d, "instagram")
    ep(c, d, 60, "other", "tracker", [b1])      # app class drain beats area class (other has none)
    b2 = block(c, d, "code")
    ep(c, d, 30, "dsa", "both", [b2])           # no app class: area class invest
    ep(c, d, 20, "gym")                         # journal only: area rest
    ep(c, d, 10, "other")                       # nothing set: maintain
    r = run(c, {**VALS, "appclass.laptop.instagram": "drain"})
    assert r["by_class"] == {"invest": 30, "maintain": 10, "rest": 20, "drain": 60}
    assert r["total"] == 120


def test_app_class_beats_an_area_class_that_says_otherwise():
    c = fresh()
    day(c, "2026-12-05")
    ep(c, "2026-12-05", 40, "dsa", "tracker", [block(c, "2026-12-05", "reddit")])
    assert run(c, {**VALS, "appclass.laptop.reddit": "drain"})["by_class"]["drain"] == 40


def test_tie_between_apps_falls_back_to_area_class():
    c = fresh()
    d = "2026-12-05"
    day(c, d)
    ids = [block(c, d, "a", 30), block(c, d, "b", 30)]
    ep(c, d, 60, "dsa", "tracker", ids)
    r = run(c, {**VALS, "appclass.laptop.a": "drain", "appclass.laptop.b": "rest"})
    assert r["by_class"]["invest"] == 60 and r["by_class"]["drain"] == 0
    # the app with the most minutes wins when there is no tie
    c.execute("UPDATE tracker_block SET minutes=50 WHERE app='a'")
    assert run(c, {**VALS, "appclass.laptop.a": "drain"})["by_class"]["drain"] == 60


def test_only_counted_episodes_on_journaled_days_and_coverage_text():
    c = fresh()
    day(c, "2026-12-05")
    day(c, "2026-12-04", journal=False)         # tracker day with no journal
    ep(c, "2026-12-05", 30, "dsa")
    ep(c, "2026-12-05", 99, "dsa", status="needs_review")
    ep(c, "2026-12-05", 99, "dsa", status="rejected")
    ep(c, "2026-12-04", 99, "dsa")              # not journaled: not counted, never zero-filled either
    block(c, "2026-12-05", "x")
    r = run(c)
    assert r["by_class"]["invest"] == 30
    assert r["covered_days"] == ["2026-12-05"] and len(r["unrecorded_days"]) == 6 and r["tracker_days"] == 1


def test_drain_cost_and_repeat_are_plain_arithmetic():
    c = fresh()
    for i in (1, 2):
        day(c, (TODAY - timedelta(days=i)).isoformat())
    d = "2026-12-05"
    ep(c, d, 60, "reels")
    ep(c, d, 30, "dsa")
    r = run(c)
    # target 300 min/week scaled to 2 of 7 journaled days = 85.714 min; 60 drain min
    assert round(r["drain_cost"][0]["share"], 3) == round(60 / (300 * 2 / 7), 3)
    # 30 min over 2 days -> 105 min/week -> x12 = 21 h; target 5 h x12 = 60 h
    assert r["repeat"][0]["hours"] == 30 / 2 * 7 * 12 / 60 and r["repeat"][0]["target_hours"] == 60


def test_low_mood_hides_drain_framing_and_rest_is_not_a_warning(tmp_path):
    c = fresh()
    day(c, "2026-12-04", mood=4)
    day(c, "2026-12-05", mood=2)
    ep(c, "2026-12-05", 60, "reels")
    ep(c, "2026-12-05", 90, "gym")
    r = run(c)
    assert r["hide_drain"] and r["drain_cost"] == [] and r["by_class"]["rest"] == 90


def test_empty_database_and_no_journals():
    c = fresh()
    r = run(c)
    assert r["total"] == 0 and r["covered_days"] == [] and r["drain_cost"] == [] and r["repeat"] == []


def make(tmp_path):
    s = config.load()
    s.root = tmp_path
    app = create_app(s, conn=db.connect(":memory:"))
    return app, TestClient(app, base_url="http://127.0.0.1:8765")


def test_week_page_shows_ledger_and_unrecorded(tmp_path):
    app, c = make(tmp_path)
    t = c.get("/week?date=2026-12-06").text
    assert "Where the time went" in t and "Not recorded: 7 day(s)" in t


def test_tap_to_assign_counts_the_minutes(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    areas = profile.store.areas(con)
    target = next(k for k in areas if k != "other")
    day(con, "2026-12-05")
    eid = ep(con, "2026-12-05", 45, None, status="needs_review")
    con.commit()
    page = c.get("/week?date=2026-12-06").text
    assert "Needs an area" in page and "45 min" in page
    before = calc.compute(con, TODAY, areas, config.load().cfg)["rows"][target]["actual"]
    r = c.post("/review/assign", data={"episode_id": eid, "area": target}, headers=H, follow_redirects=False)
    assert r.status_code == 303
    after = calc.compute(con, TODAY, areas, config.load().cfg)["rows"][target]["actual"]
    assert after - before == 45
    assert "Needs an area" not in c.get("/week?date=2026-12-06").text
    # already assigned, unknown area, unknown episode, no Origin: all refused
    def refused(data):
        r = c.post("/review/assign", data=data, headers=H, follow_redirects=False)
        return r.status_code == 303 and r.headers["location"] == "/week?msg=assign_failed"
    assert refused({"episode_id": eid, "area": target})
    e2 = ep(con, "2026-12-05", 5, None, status="needs_review")
    con.commit()
    assert refused({"episode_id": e2, "area": "nope"})
    assert refused({"episode_id": 9999, "area": target})
    assert "changed since the page loaded" in c.get("/week?msg=assign_failed").text
    assert c.post("/review/assign", data={"episode_id": e2, "area": target}).status_code == 403
