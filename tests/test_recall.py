"""M10: spaced recall. Dates are passed in; synthetic items and questions only."""

import json
from datetime import date, datetime, timedelta

from needful import db
from needful.content import learn, quiz, rank, recall
from needful.sync import commands, snapshots

D0 = date(2026, 12, 11)
NOW = datetime(2026, 12, 11, 12, 0)
AREAS = {"dsa": {"label": "DSA", "keywords": ["graph"]}}


def world(questions=2):
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute("INSERT INTO source(name, kind, url) VALUES ('Pub','feed','https://p.example')")
    c.execute(
        "INSERT INTO item(source_id, url, title, published, fetched, area, status) VALUES (1,'https://p.example/a','T','2026-12-10',?, 'dsa','new')",
        (NOW.isoformat(),),
    )
    for n in range(questions):
        c.execute(
            "INSERT INTO quiz_question(item_id, q, options, correct, explanation) VALUES (1,?,?,?,?)",
            (f"q{n}", json.dumps(["x", "y", "z"]), 1, f"because {n}"),
        )
    c.execute("INSERT INTO pick(date, item_id, area, slot) VALUES (?,1,'dsa',1)", (D0.isoformat(),))
    c.commit()
    return c


def rows(c):
    return [tuple(r) for r in c.execute("SELECT step, due, correct FROM recall ORDER BY step")]


def test_a_done_card_plans_two_recalls_and_skipped_or_question_less_ones_do_not():
    c = world()
    quiz.set_state(c, 1, "skipped", NOW)
    assert rows(c) == []
    quiz.answer(c, 1, 1, 1, NOW)
    assert rows(c) == [(1, "2026-12-13", None), (2, "2026-12-21", None)]
    quiz.set_state(c, 1, "done", NOW + timedelta(days=1))  # done again later: nothing is planned twice
    assert len(rows(c)) == 2
    c2 = world(0)
    quiz.set_state(c2, 1, "done", NOW)
    assert rows(c2) == []  # no active question: nothing to recall
    c3 = world()
    quiz.set_state(c3, 1, "done", NOW, recall_days=(1, 3))
    assert [r[1] for r in rows(c3)] == ["2026-12-12", "2026-12-14"]


def test_due_lists_only_unanswered_recalls_on_or_after_the_day_with_the_question_fields():
    c = world()
    quiz.answer(c, 1, 1, 1, NOW)
    assert recall.due(c, date(2026, 12, 12)) == []
    got = recall.due(c, date(2026, 12, 13))
    assert len(got) == 1 and {"recall_id", "pick_id", "item_id", "title", "publisher", "url", "question"} <= set(got[0])
    q = got[0]["question"]
    assert (
        q["id"] == 2
        and {"id", "q", "options", "correct", "explanation"} <= set(q)
        and sorted(o["i"] for o in q["options"]) == [0, 1, 2]
    )  # question 1 was already asked
    assert len(recall.due(c, date(2027, 1, 1))) == 2 and len(recall.due(c, date(2027, 1, 1), limit=1)) == 1


def test_a_single_question_bank_repeats_its_question():
    c = world(1)
    quiz.answer(c, 1, 1, 1, NOW)
    assert recall.due(c, date(2026, 12, 13))[0]["question"]["id"] == 1


def test_a_right_answer_is_recorded_once_and_nudges_the_bandit():
    c = world()
    quiz.answer(c, 1, 1, 1, NOW)
    r = recall.due(c, date(2026, 12, 13))[0]
    res = recall.answer(c, r["recall_id"], 2, 1, datetime(2026, 12, 13, 9))
    assert res == {"correct": True, "right": 1, "explanation": "because 1"}
    assert rank.load(c)[("source", "Pub")] == (2.25, 2.0) and rank.load(c)[("area", "dsa")] == (2.25, 2.0)
    before = rows(c)
    assert (
        recall.answer(c, r["recall_id"], 2, 0, datetime(2026, 12, 14))["unchanged"] is True
    )  # second answer: nothing changes
    assert rows(c) == before and rank.load(c)[("source", "Pub")] == (2.25, 2.0)
    assert recall.due(c, date(2026, 12, 13)) == []


def test_a_wrong_answer_gets_one_retry_the_next_day_and_no_bandit_change():
    c = world()
    quiz.answer(c, 1, 1, 1, NOW)
    r = recall.due(c, date(2026, 12, 13))[0]
    recall.answer(c, r["recall_id"], 2, 0, datetime(2026, 12, 13, 9))
    assert rows(c) == [(1, "2026-12-13", 0), (2, "2026-12-21", None), (11, "2026-12-14", None)] and rank.load(c) == {}
    retry = [x for x in recall.due(c, date(2026, 12, 14)) if x["recall_id"] != r["recall_id"]][0]
    recall.answer(c, retry["recall_id"], 2, 2, datetime(2026, 12, 14, 9))  # wrong again
    assert [x[0] for x in rows(c)] == [1, 2, 11]  # never a second retry


def test_junk_answers_are_refused():
    c = world()
    quiz.answer(c, 1, 1, 1, NOW)
    c.execute("INSERT INTO item(source_id, url, title, status) VALUES (1,'https://p.example/b','U','new')")
    c.execute(
        "INSERT INTO quiz_question(item_id, q, options, correct) VALUES (2,'other',?,0)", (json.dumps(["a", "b"]),)
    )
    c.commit()
    rid = recall.due(c, date(2026, 12, 13))[0]["recall_id"]
    for args in (
        (999, 2, 1),
        (rid, 3, 0),
        (rid, 2, 3),
        (rid, 2, -1),
        (rid, 2, True),
        (rid, 999, 1),
    ):  # no recall, another item's question, bad option, bool
        assert recall.answer(c, *args, NOW) is None
    assert rows(c)[0][2] is None


def ctx(c, now, actions=None, cfg=None):
    return {
        "conn": c,
        "cfg": cfg or {"do": {}, "needs": {"window_days": 7, "min_journal_days": 4}, "fetch": {"batch_size": 10}},
        "areas": AREAS,
        "now": now,
        "hour": 4,
        "actions": actions or {},
    }


def test_the_snapshot_carries_todays_recalls_and_stays_the_same_when_nothing_changes():
    c = world()
    quiz.answer(c, 1, 1, 1, NOW)
    early = snapshots.learn_snapshot(ctx(c, NOW), D0)["recalls"]
    assert [r["due"] for r in early] == [
        "2026-12-13"
    ]  # due within 3 days: the phone shows it only from its own day 12-13
    assert snapshots.learn_snapshot(ctx(c, NOW), date(2026, 12, 9))["recalls"] == []
    later = date(2026, 12, 13)
    a, b = snapshots.learn_snapshot(ctx(c, NOW), later), snapshots.learn_snapshot(ctx(c, NOW), later)
    assert a == b and len(a["recalls"]) == 1 and {"correct", "explanation"} <= set(a["recalls"][0]["question"])
    json.dumps(a)
    assert [r["due"] for r in recall.due(c, date(2026, 12, 11), horizon_days=3)] == ["2026-12-13"] and recall.due(
        c, date(2026, 12, 11)
    ) == []


def test_the_recall_command_validates_and_calls_the_action():
    calls = []
    c = world()
    cx = ctx(c, NOW, {"learn_recall": lambda r, q, ch: calls.append((r, q, ch)) or ch == 1})
    run = lambda args: commands.run(cx, {"type": "learn.recall", "args": args})  # noqa: E731
    assert run({"recall_id": 1, "question_id": 2, "chosen": 1}) == ("done", "ok") and calls == [(1, 2, 1)]
    assert run({"recall_id": 1, "question_id": 2, "chosen": 0}) == ("rejected", "bad_answer")
    for bad in (
        {"recall_id": True, "question_id": 2, "chosen": 1},
        {"recall_id": "1", "question_id": 2, "chosen": 1},
        {"recall_id": 1, "question_id": 2},
    ):
        assert run(bad) == ("rejected", "bad_args")
    assert len(calls) == 2


# ---- the Learn snapshot is split into records instead of trimmed ----
def cards(n, size, states=None):
    return [
        {"pick_id": i, "state": (states or {}).get(i, "open"), "slides": [{"type": "text", "body": "x" * size}]}
        for i in range(n)
    ]


def snap_of(posts, **kw):
    return {
        "date": "2026-12-16",
        "done": 0,
        "total": len(posts),
        "trimmed": 0,
        "chunks": 1,
        "more": None,
        "recalls": [],
        "posts": posts,
        **kw,
    }


def merged(recs):
    h = recs["snap-learn"]
    return [p for i in range(h["chunks"]) for p in (h["posts"] if i == 0 else recs[f"snap-learn-{i}"]["posts"])]


def test_twenty_big_unread_cards_all_survive_across_chunks_in_order():
    posts = cards(20, 3000)
    recs = snapshots.split_learn(snap_of(posts, more={"added": 8, "at": "2026-12-16T10:00:00"}))
    h = recs["snap-learn"]
    assert (
        1 < h["chunks"] <= 8
        and len(recs) == h["chunks"]
        and h["trimmed"] == 0
        and h["total"] == 20
        and h["more"]["added"] == 8
    )
    assert [p["pick_id"] for p in merged(recs)] == list(range(20))
    assert all(len(json.dumps(r, separators=(",", ":")).encode()) <= 36000 for r in recs.values())
    assert recs["snap-learn-1"]["date"] == "2026-12-16" and set(recs["snap-learn-1"]) == {"date", "posts"}


def test_a_small_day_is_the_header_alone():
    recs = snapshots.split_learn(snap_of(cards(3, 100)))
    assert list(recs) == ["snap-learn"] and recs["snap-learn"]["chunks"] == 1 and len(recs["snap-learn"]["posts"]) == 3
    assert list(snapshots.split_learn(snap_of([]))) == ["snap-learn"]


def test_a_hundred_and_twenty_big_cards_are_trimmed_only_beyond_eight_chunks_and_trimmed_counts_them():
    posts = cards(120, 3000, {0: "done", 1: "skipped"})
    recs = snapshots.split_learn(snap_of(posts, done=2, recalls=[{"recall_id": 1}]))
    h, kept = recs["snap-learn"], merged(recs)
    assert (
        h["chunks"] == 8
        and h["trimmed"] == 120 - len(kept) > 0
        and h["total"] == 120
        and h["done"] == 2
        and h["recalls"] == [{"recall_id": 1}]
    )
    assert [p["pick_id"] for p in kept][:1] == [2] and [p["pick_id"] for p in kept] == list(
        range(2, 2 + len(kept))
    )  # done ones went first, then the newest
    assert all(len(json.dumps(r, separators=(",", ":")).encode()) <= 36000 for r in recs.values())
    assert len(kept) >= 8 * 10  # about 11 cards of 3 KB fit per record


def test_the_learn_snapshot_reads_last_more_and_build_puts_every_record_in_the_map():
    c = world()
    c.execute(
        "INSERT INTO app_kv(name, value) VALUES ('last_more', ?)",
        (json.dumps({"added": 5, "at": "2026-12-11T10:00:00"}),),
    )
    c.commit()
    L = snapshots.learn_snapshot(ctx(c, NOW), D0)
    assert L["more"] == {"added": 5, "at": "2026-12-11T10:00:00"} and L["chunks"] == 1
    c.execute("UPDATE app_kv SET value='junk'")
    assert snapshots.learn_snapshot(ctx(c, NOW), D0)["more"] is None
