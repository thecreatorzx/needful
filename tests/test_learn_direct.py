"""learn.direct: random library cards the phone showed on its own; the laptop records them when they arrive. Synthetic items only."""

import json
from datetime import date, datetime

from needful import db
from needful.content import learn, rank
from needful.sync import commands

NOW = datetime(2026, 12, 11, 12, 0)
D = date(2026, 12, 11)
URL = "https://p.example/1"
CFG = {"bandit": {"mc_samples": 100}, "learn": {"reserve": 0}, "fetch": {"batch_size": 10}}
AREAS = {"dsa": {"label": "DSA", "keywords": ["graph"]}}


def world(slides=True):
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute("INSERT INTO source(name, kind, url) VALUES ('Pub','feed','https://p.example')")
    for i in (1, 2):
        c.execute(
            "INSERT INTO item(source_id, url, title, published, fetched, area, status) VALUES (1,?,?,?,?, 'dsa','new')",
            (f"https://p.example/{i}", f"T{i}", "2026-12-10", NOW.isoformat()),
        )
    if slides:
        c.execute(
            "INSERT INTO item_slide(item_id, idx, type, payload) VALUES (1,0,'text',?)",
            (json.dumps({"title": "t", "body": "b"}),),
        )
    for n in range(2):
        c.execute(
            "INSERT INTO quiz_question(item_id, q, options, correct) VALUES (1,?,?,?)",
            (f"q{n}", json.dumps(["x", "y", "z"]), n),
        )
    c.commit()
    return c


def count(c, table="pick"):
    return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_adopt_creates_one_pick_for_the_date_and_is_idempotent():
    c = world()
    pid = learn.adopt(c, URL, "2026-12-11", NOW)
    assert pid and learn.adopt(c, URL, D, NOW) == pid and count(c) == 1
    r = c.execute("SELECT date, slot, reason, prob, rank_scores FROM pick").fetchone()
    assert (
        tuple(r) == ("2026-12-11", 3, "Picked at random from the library", None, None) and count(c, "pick_reserve") == 0
    )
    assert learn.adopt(c, "https://nope.example/x", D, NOW) is None
    assert learn.adopt(c, "https://p.example/2", D, NOW) is None  # a plain item without slides is not a library card


def test_an_adopted_card_is_an_ordinary_post_of_that_date_and_leaves_the_pool():
    c = world()
    learn.adopt(c, URL, "2026-12-11", NOW)
    assert [p["url"] for p in learn.posts(c, D)] == [URL] and learn.posts(c, date(2026, 12, 12)) == []
    assert learn.add_batch(c, D, NOW, AREAS, set(), mc_samples=20) == 1  # only item 2 is left to offer
    assert {r[0] for r in c.execute("SELECT item_id FROM pick")} == {1, 2}


def test_quiz_by_index_records_the_answer_marks_done_and_plans_recall():
    c = world()
    assert learn.direct(c, URL, "2026-12-11", "quiz", qi=1, chosen=1, now=NOW) == "ok"
    q = c.execute("SELECT question_id, correct, chosen FROM quiz_answer").fetchone()
    assert tuple(q) == (2, 1, 1) and c.execute("SELECT state FROM learn_state").fetchone()[0] == "done"
    assert [r[0] for r in c.execute("SELECT step FROM recall ORDER BY step")] == [1, 2]
    assert (
        learn.direct(c, URL, "2026-12-11", "quiz", qi=1, chosen=1, now=NOW) == "ok"
        and count(c, "quiz_answer") == 1
        and count(c) == 1
    )


def test_feedback_moves_the_bandit_and_state_marks_done_or_skipped():
    c = world()
    assert learn.direct(c, URL, D, "feedback", answer="helped", now=NOW) == "ok"
    assert rank.load(c)[("source", "Pub")] == (3, 2)
    assert (
        learn.direct(c, URL, D, "state", state="skipped", now=NOW) == "ok"
        and c.execute("SELECT state FROM learn_state").fetchone()[0] == "skipped"
    )
    assert count(c, "recall") == 0 and count(c) == 1


def test_shown_only_adopts_and_an_unknown_url_is_item_not_here():
    c = world()
    assert learn.direct(c, URL, D, "shown", now=NOW) == "ok" and count(c) == 1 and count(c, "quiz_answer") == 0
    c2 = world()
    for action in ("shown", "quiz", "feedback", "state"):
        assert (
            learn.direct(
                c2, "https://nope.example/x", D, action, qi=0, chosen=0, answer="helped", state="done", now=NOW
            )
            == "item_not_here"
        )
    assert count(c2) == 0


def test_a_refused_call_leaves_nothing_behind():
    c = world()
    for kw in (
        {"action": "quiz", "qi": 5, "chosen": 0},
        {"action": "quiz", "qi": 0, "chosen": None},
        {"action": "feedback", "answer": "great"},
        {"action": "state", "state": "paused"},
        {"action": "bogus"},
    ):
        assert learn.direct(c, URL, D, now=NOW, **kw) in ("bad_question", "bad_feedback", "bad_state", "bad_action")
    assert count(c) == 0 and count(c, "quiz_answer") == 0


def run_cmd(c, args, calls=None):
    cx = {
        "conn": c,
        "cfg": {},
        "now": NOW,
        "actions": {
            "learn_direct": lambda *a: (
                (calls.append(a) if calls is not None else None)
                or learn.direct(c, *a[:2], a[2], a[3], a[4], a[5], a[6], NOW)
            )
        },
    }
    return commands.run(cx, {"type": "learn.direct", "args": args})


def test_the_command_validates_and_maps_the_codes():
    c, calls = world(), []
    assert run_cmd(c, {"url": URL, "date": "2026-12-11", "action": "shown"}, calls) == ("done", "ok") and calls == [
        (URL, "2026-12-11", "shown", None, None, None, None)
    ]
    assert run_cmd(c, {"url": URL, "date": "2026-12-12", "action": "quiz", "qi": 0, "chosen": 0}) == ("done", "ok")
    assert run_cmd(c, {"url": "https://nope.example/x", "date": "2026-12-11", "action": "shown"}) == (
        "failed",
        "item_not_here",
    )
    assert run_cmd(c, {"url": URL, "date": "2026-12-11", "action": "quiz", "qi": 9, "chosen": 0}) == (
        "rejected",
        "bad_question",
    )
    ok = {"url": URL, "date": "2026-12-11"}
    for bad in (
        {**ok, "action": "x"},
        {**ok, "action": "quiz", "qi": True, "chosen": 0},
        {**ok, "action": "quiz", "qi": 0},
        {**ok, "action": "quiz", "qi": -1, "chosen": 0},
        {**ok, "action": "feedback"},
        {**ok, "action": "state", "state": 3},
        {"url": "ftp://x/y", "date": "2026-12-11", "action": "shown"},
        {"url": "https://x.example/" + "a" * 2000, "date": "2026-12-11", "action": "shown"},
        {"url": URL, "date": "2026-11-10", "action": "shown"},
        {"url": 5, "date": "2026-12-11", "action": "shown"},
        {"url": URL, "action": "shown"},
    ):
        assert run_cmd(c, bad) == ("rejected", "bad_args"), bad
