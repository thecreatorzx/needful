import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from needful import config, db, profile
from needful.api.main import create_app
from needful.do import adapter, rules
from needful.journal import store as jstore

FIX = sorted((Path(__file__).parent / "fixtures" / "do").glob("*.json"))
H = {"origin": "http://127.0.0.1:8765"}


@pytest.mark.parametrize("path", FIX, ids=lambda p: p.stem)
def test_golden_fixture(path):
    f = json.loads(path.read_text())
    assert rules.plan_day(f["input"], f.get("cfg")) == f["expected"]


def test_there_are_fixtures_for_every_required_scenario():
    names = {p.stem for p in FIX}
    for need in (
        "finish_setup",
        "low_mood_by_mood_run",
        "low_mood_by_feeling_mean",
        "not_enough_data",
        "one_invest_gap",
        "three_gaps_capped_at_3",
        "commitment_overdue_first",
        "quiet_hours_push_an_anchor",
        "stale_snapshot_one_action",
        "rest_and_drain_never_nagged",
    ):
        assert need in names


def test_engine_is_pure():
    f = json.loads(FIX[0].read_text())
    before = json.dumps(f["input"], sort_keys=True)
    rules.plan_day(f["input"], f.get("cfg"))
    assert json.dumps(f["input"], sort_keys=True) == before


def make(tmp_path):
    s = config.load()
    s.root = tmp_path
    app = create_app(s, conn=db.connect(":memory:"))
    return app, TestClient(app, base_url="http://127.0.0.1:8765")


def set_up(app, today, hours="5"):
    c = app.state.conn
    profile.store.set_value(c, "area.dsa.weekly_hours", hours)
    profile.store.set_value(c, "area.dsa.class", "invest")
    c.execute("INSERT INTO profile_anchor(name, time, sort) VALUES ('lunch', '13:00', 1)")
    c.commit()


def test_adapter_builds_plan_inputs_from_profile(tmp_path):
    app, _ = make(tmp_path)
    set_up(app, date(2026, 12, 6))
    inp = adapter.build_inputs(
        app.state.conn, date(2026, 12, 6), profile.store.areas(app.state.conn), config.load().cfg
    )
    assert inp["areas"]["dsa"] == {"label": inp["areas"]["dsa"]["label"], "class": "invest", "target_min": 300}
    assert inp["anchors"][0]["time"] == "13:00"
    assert rules.plan_day(inp)["state"] in ("not_enough_data", "plan")  # no journals yet: not enough data


def test_page_shows_finish_setup_then_plan_state(tmp_path):
    app, c = make(tmp_path)
    assert "Finish setup" in c.get("/").text
    set_up(app, date.today())
    r = c.get("/")
    assert r.status_code == 200 and "Not enough journaled days" in r.text


def test_feedback_stores_last_answer_and_rejects_bad_input(tmp_path):
    app, c = make(tmp_path)
    r = c.post("/do/feedback", data={"action_key": "area:dsa", "answer": "not_now"}, headers=H, follow_redirects=False)
    assert r.status_code == 303
    c.post("/do/feedback", data={"action_key": "area:dsa", "answer": "done"}, headers=H)
    rows = app.state.conn.execute("SELECT action_key, answer, area FROM do_feedback").fetchall()
    assert [tuple(x) for x in rows] == [("area:dsa", "done", "dsa")]
    assert c.post("/do/feedback", data={"action_key": "area:dsa", "answer": "maybe"}, headers=H).status_code == 400
    assert c.post("/do/feedback", data={"action_key": "x;drop", "answer": "done"}, headers=H).status_code == 400
    assert c.post("/do/feedback", data={"action_key": "area:dsa", "answer": "done"}).status_code == 403


def test_page_renders_actions_and_answers(tmp_path):
    app, c = make(tmp_path)
    set_up(app, date.today())
    today = jstore.journal_day(datetime.now(), 4)
    con = app.state.conn
    for i in range(1, 6):  # five journaled days with no logged DSA: a 300 min gap, enough data
        d = (today - timedelta(days=i)).isoformat()
        con.execute("INSERT INTO journal(date, text, saved_at) VALUES (?, 'x', ?)", (d, d))
        con.execute("INSERT OR REPLACE INTO day(date, journal_id, mood) VALUES (?, last_insert_rowid(), 4)", (d,))
    con.commit()
    t = c.get("/").text
    assert "13:00" in t and "lunch" in t and "min" in t and "behind your target" in t
    c.post("/do/feedback", data={"action_key": "area:dsa", "answer": "done"}, headers=H)
    t = c.get("/").text
    assert "Answered today: 1" in t and "behind your target" not in t  # the answered action steps aside


def test_answered_actions_step_aside_for_the_next_best_one():
    f = json.loads((Path(__file__).parent / "fixtures" / "do" / "three_gaps_capped_at_3.json").read_text())
    base = rules.plan_day(f["input"], f.get("cfg"))
    first = base["actions"][0]["key"]
    plan = rules.plan_day({**f["input"], "hidden": [first]}, f.get("cfg"))
    assert first not in [a["key"] for a in plan["actions"]]
    assert len(plan["actions"]) == min(len(base["actions"]), 3)  # the next best fills the gap, still capped at 3
    allkeys = [f"area:{k}" for k in f["input"]["areas"]] + [
        f"commitment:{x['id']}" for x in f["input"].get("commitments") or []
    ]
    assert rules.plan_day({**f["input"], "hidden": allkeys}, f.get("cfg"))["actions"] == []


def test_hidden_keys_follow_the_answer_and_its_age():
    c = db.connect(":memory:") if hasattr(db, "connect") else None
    assert c is not None
    db.migrate(c) if hasattr(db, "migrate") else None
    today = date(2026, 12, 8)
    rows = [
        ("2026-12-08", "done", "area:dsa"),
        ("2026-12-08", "not_now", "area:fitness"),
        ("2026-12-07", "done", "area:reading"),
        ("2026-12-05", "not_relevant", "commitment:3"),
        ("2026-11-20", "not_relevant", "area:old"),
    ]
    for d, ans, key in rows:
        c.execute(
            "INSERT INTO do_feedback(date, area, action_key, answer, at) VALUES (?,?,?,?,?)", (d, None, key, ans, d)
        )
    # done/not now count only for today; not relevant lasts a week
    assert adapter.hidden_keys(c, today) == ["area:dsa", "area:fitness", "commitment:3"]
