"""Phone stage (b): the laptop builds Learn, Week and Timeline snapshots; the phone's Learn answers come back as commands."""

import json
from datetime import datetime, timedelta

from needful import db, profile
from needful.content import library, quiz
from needful.sync import commands, snapshots
from test_library import AREAS, FakeCloud, item

NOW = datetime(2026, 12, 11, 10, 0)
CFG = {"do": {}, "needs": {"window_days": 7, "min_journal_days": 4}, "fetch": {"batch_size": 10}}


def world():
    c = db.connect(":memory:")
    db.migrate(c)
    profile.store.seed_if_empty(c, {"dsa": {"label": "DSA", "keywords": ["graph"]}})
    q2 = {"q": "Second?", "options": ["a", "b", "c"], "correct": 2, "explanation": "Because c.", "key_phrase": "x"}
    library.pull(c, FakeCloud([item(1, questions=[item(1)["questions"][0], q2]), item(2)], page=5), AREAS, NOW)
    return c


def ctx(c, now=NOW, actions=None):
    return {"conn": c, "cfg": CFG, "areas": profile.store.areas(c), "now": now, "hour": 4, "actions": actions or {}}


def test_learn_snapshot_makes_todays_batch_is_json_and_carries_answers_for_offline_quizzes():
    c = world()
    snap = snapshots.build(ctx(c))
    L = snap["snap-learn"]
    assert L["total"] == 2 and L["done"] == 0 and L["date"] == "2026-12-11"
    json.dumps(snap)  # everything pushed must be plain JSON
    qs = [sl["question"] for p in L["posts"] for sl in p["slides"] if sl["type"] == "quiz"]
    assert len(qs) == 2 and all({"id", "q", "options", "correct", "explanation"} <= set(q) for q in qs)
    row = c.execute("SELECT correct FROM quiz_question WHERE id=?", (qs[0]["id"],)).fetchone()
    assert qs[0]["correct"] == row[0]
    assert any(k.startswith("snap-week") for k in snap) and "claims" in L["posts"][0]["trust"]


def test_an_unchanged_day_pushes_nothing_even_with_a_later_clock():
    c = world()
    first = snapshots.build(ctx(c))
    snapshots.mark_pushed(c, first, NOW)
    later = snapshots.build(ctx(c, NOW + timedelta(hours=3)))
    changed = snapshots.changed(c, {k: v for k, v in later.items() if k not in ("snap-status",)})
    assert changed == {}  # quiz draw is seeded by the day; no wall-clock in these payloads


def test_two_builds_do_not_make_two_batches():
    c = world()
    snapshots.build(ctx(c))
    snapshots.build(ctx(c))
    assert c.execute("SELECT COUNT(*) FROM pick").fetchone()[0] == 2


def test_timeline_snapshots_cover_tracker_only_days_too():
    c = world()
    c.execute(
        "INSERT INTO episode(date, start, end, minutes, area, activity, source, status) VALUES "
        "('2026-12-10','2026-12-10T22:00','2026-12-10T23:00',60,'dsa','Phone reels','tracker','auto')"
    )
    c.commit()
    snap = snapshots.build(ctx(c))
    t = snap["snap-timeline-2026-12-10"]
    assert t["placed"][0]["activity"] == "Phone reels" and t["placed"][0]["area"] == "DSA"
    assert "snap-timeline-2026-12-09" not in snap  # empty days make no snapshot


def acts(c):
    return {
        "learn_quiz": lambda p, q, ch: quiz.answer(c, q, p, ch, NOW) is not None,
        "learn_feedback": lambda p, a: __import__("needful.content.learn", fromlist=["x"]).answer(c, p, a, NOW),
        "learn_state": lambda p, s: quiz.set_state(c, p, s, NOW),
    }


def run(c, type_, args):
    return commands.run({"cfg": CFG, "now": NOW, "actions": acts(c)}, {"type": type_, "args": args})


def test_commands_answer_a_quiz_once_and_a_retry_changes_nothing():
    c = world()
    snapshots.build(ctx(c))
    pick = c.execute("SELECT id, item_id FROM pick ORDER BY id").fetchone()
    qid = c.execute("SELECT id FROM quiz_question WHERE item_id=? LIMIT 1", (pick["item_id"],)).fetchone()[0]
    assert run(c, "learn.quiz", {"pick_id": pick["id"], "question_id": qid, "chosen": 1}) == ("done", "ok")
    assert run(c, "learn.quiz", {"pick_id": pick["id"], "question_id": qid, "chosen": 0}) == (
        "done",
        "ok",
    )  # phone retry: accepted, not recorded twice
    assert c.execute("SELECT COUNT(*) FROM quiz_answer").fetchone()[0] == 1
    assert c.execute("SELECT state FROM learn_state WHERE pick_id=?", (pick["id"],)).fetchone()[0] == "done"


def test_a_question_from_another_article_is_refused():
    c = world()
    snapshots.build(ctx(c))
    p1, p2 = c.execute("SELECT id, item_id FROM pick ORDER BY id").fetchall()
    other_q = c.execute("SELECT id FROM quiz_question WHERE item_id=? LIMIT 1", (p2["item_id"],)).fetchone()[0]
    assert run(c, "learn.quiz", {"pick_id": p1["id"], "question_id": other_q, "chosen": 0}) == (
        "rejected",
        "bad_answer",
    )
    assert c.execute("SELECT COUNT(*) FROM quiz_answer").fetchone()[0] == 0


def test_learn_feedback_state_and_bad_arguments():
    c = world()
    snapshots.build(ctx(c))
    pid = c.execute("SELECT id FROM pick LIMIT 1").fetchone()[0]
    assert run(c, "learn.feedback", {"pick_id": pid, "answer": "helped"}) == ("done", "ok")
    assert run(c, "learn.feedback", {"pick_id": pid, "answer": "loved"}) == ("rejected", "bad_feedback")
    assert run(c, "learn.state", {"pick_id": pid, "state": "skipped"}) == ("done", "ok")
    assert run(c, "learn.state", {"pick_id": 9999, "state": "done"}) == ("rejected", "bad_state")
    for bad in ({"pick_id": "1", "answer": "helped"}, {"pick_id": True, "answer": "helped"}, {"answer": "helped"}):
        assert run(c, "learn.feedback", bad) == ("rejected", "bad_args")
    assert run(c, "learn.quiz", {"pick_id": pid, "question_id": 1.5, "chosen": 0}) == ("rejected", "bad_args")


# ---- stage c commands: load more, weekly rating, assign an area, system check (the REAL app actions, not fakes)
def real_app(tmp_path):
    from fastapi.testclient import TestClient
    from needful import config
    from needful.api.main import create_app

    s = config.load()
    s.root = tmp_path
    s.cfg["ollama"]["url"] = "http://127.0.0.1:9"
    app = create_app(s, now=lambda: NOW)
    c = app.state.conn
    library.pull(c, FakeCloud([item(1), item(2), item(3)], page=5), AREAS, NOW)
    return app, c, TestClient(app, base_url="http://127.0.0.1:8765")


def real_run(app, type_, args):
    return commands.run({"cfg": CFG, "now": NOW, "actions": app.state.actions()}, {"type": type_, "args": args})


def test_week_rating_command_stores_a_rating_and_refuses_bad_ones(tmp_path):
    app, c, _ = real_app(tmp_path)
    area = next(a for a in profile.store.areas(c) if a != "other")
    assert real_run(app, "week.rate", {"week": "2026-W50", "area": area, "rating": 4}) == ("done", "ok")
    assert real_run(app, "week.rate", {"week": "2026-W50", "area": area, "rating": 2}) == (
        "done",
        "ok",
    )  # a later rating replaces it
    assert c.execute("SELECT rating FROM weekly_rating WHERE week='2026-W50' AND area=?", (area,)).fetchall()[0][0] == 2
    assert c.execute("SELECT COUNT(*) FROM weekly_rating").fetchone()[0] == 1
    for bad in (
        {"week": "x", "area": area, "rating": 3},
        {"week": "2026-W50", "area": "nope", "rating": 3},
        {"week": "2026-W50", "area": area, "rating": 9},
        {"week": "2026-W50", "area": "other", "rating": 3},
    ):
        assert real_run(app, "week.rate", bad)[0] == "rejected"
    assert (
        real_run(app, "week.rate", {"week": "2026-W50", "area": area, "rating": True})[0] == "rejected"
    )  # a bool is not a number
    assert real_run(app, "week.rate", {"week": 5, "area": area, "rating": 3}) == ("rejected", "bad_args")


def test_episode_assign_command_gives_an_area_once_and_repeats_are_harmless(tmp_path):
    app, c, _ = real_app(tmp_path)
    area = next(a for a in profile.store.areas(c) if a != "other")
    c.execute(
        "INSERT INTO episode(date,start,end,minutes,area,activity,source,status) VALUES ('2026-12-10',NULL,NULL,30,NULL,'x','journal','needs_review')"
    )
    c.commit()
    eid = c.execute("SELECT id FROM episode").fetchone()[0]
    assert real_run(app, "episode.assign", {"episode_id": eid, "area": area}) == ("done", "ok")
    assert c.execute("SELECT area, status FROM episode WHERE id=?", (eid,)).fetchone()[:] == (area, "confirmed")
    assert real_run(app, "episode.assign", {"episode_id": eid, "area": area}) == (
        "done",
        "not_needs_review",
    )  # a retry changes nothing
    assert real_run(app, "episode.assign", {"episode_id": 99999, "area": area}) == (
        "done",
        "unknown_id",
    )  # a stale phone list
    assert real_run(app, "episode.assign", {"episode_id": eid, "area": "nope"})[0] == "rejected"
    assert real_run(app, "episode.assign", {"episode_id": "1", "area": area}) == ("rejected", "bad_args")


def test_learn_more_command_adds_a_batch_and_status_check_saves_a_snapshot(tmp_path):
    app, c, _ = real_app(tmp_path)
    assert real_run(app, "learn.more", {}) == ("done", "ok")
    assert c.execute("SELECT COUNT(*) FROM pick").fetchone()[0] >= 1
    assert real_run(app, "status.check", {}) == ("done", "ok")
    snap = snapshots.build({**ctx(c), "actions": {}})
    assert "snap-check" in snap and snap["snap-check"]["summary"] and snap["snap-check"]["rows"]
    json.dumps(snap)
    assert "SECRET" not in json.dumps(snap["snap-check"])


def test_phonedata_sync_command_asks_for_a_forced_import_once(tmp_path):
    app, c, _ = real_app(tmp_path)
    assert real_run(app, "phonedata.sync", {}) == ("done", "ok")
    assert app.state.force_phone_sync is True  # taken by the next job run, which re-reads ActivityWatch
