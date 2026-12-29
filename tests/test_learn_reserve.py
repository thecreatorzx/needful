"""The queue (table pick_reserve): ranked cards prepared but hidden, so Load more and a new day work with the laptop off. Synthetic items only."""

import json
from datetime import date, datetime, timedelta

from needful import db
from needful.content import learn, quiz
from needful.sync import commands, snapshots

D0 = date(2026, 12, 11)
NOW = datetime(2026, 12, 11, 12, 0)
AREAS = {"dsa": {"label": "DSA", "keywords": ["graph"]}}
CFG = {
    "bandit": {"mc_samples": 200},
    "learn": {"reserve": 10},
    "do": {},
    "needs": {"window_days": 7, "min_journal_days": 4},
    "fetch": {"batch_size": 10},
}


def world(n=30):
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute("INSERT INTO source(name, kind, url) VALUES ('Pub','feed','https://p.example')")
    for i in range(1, n + 1):
        c.execute(
            "INSERT INTO item(source_id, url, title, published, fetched, area, status) VALUES (1,?,?,?,?, 'dsa','new')",
            (f"https://p.example/{i}", f"T{i}", "2026-12-10", NOW.isoformat()),
        )
        c.execute(
            "INSERT INTO quiz_question(item_id, q, options, correct) VALUES (?,?,?,1)", (i, "q", json.dumps(["x", "y"]))
        )
    c.commit()
    return c


def ctx(c, cfg=None, now=NOW):
    return {"conn": c, "cfg": cfg or CFG, "areas": AREAS, "now": now, "hour": 4, "actions": {}}


def reserve(c):
    return [r[0] for r in c.execute("SELECT pick_id FROM pick_reserve ORDER BY pick_id")]


def more(c, through=None, cfg=None, day=None):
    return learn.more(c, D0, NOW, AREAS, {"dsa"}, cfg or CFG, through, day)


def test_the_first_snapshot_prepares_the_reserve_and_the_page_never_sees_it():
    c = world()
    snap = snapshots.learn_snapshot(ctx(c), D0)
    assert len(reserve(c)) == 10 and c.execute("SELECT COUNT(*) FROM pick").fetchone()[0] == 20
    assert (
        len(learn.todays(c, D0)) == 10
        and len(learn.posts(c, D0)) == 10
        and len(learn.todays(c, D0, with_reserve=True)) == 20
    )
    assert snap["total"] == 10 and snap["done"] == 0 and snap["reserve"] == 10 and len(snap["posts"]) == 20
    assert [bool(p.get("reserve")) for p in snap["posts"]] == [False] * 10 + [True] * 10  # prepared cards come last
    assert (
        learn.ensure_today(c, D0, NOW, AREAS, CFG) is False and len(reserve(c)) == 10
    )  # a second visit changes nothing
    snapshots.learn_snapshot(ctx(c), D0)
    assert c.execute("SELECT COUNT(*) FROM pick").fetchone()[0] == 20


def test_revealing_without_through_shows_the_next_batch_in_id_order_and_refills_the_reserve():
    c = world()
    learn.ensure_today(c, D0, NOW, AREAS, CFG)
    first = reserve(c)
    assert (
        more(c) == 10 and len(learn.todays(c, D0)) == 20 and not set(first) & set(reserve(c)) and len(reserve(c)) == 10
    )
    assert [p["pick_id"] for p in learn.posts(c, D0)][10:] == first  # the revealed ones, oldest id first
    assert json.loads(c.execute("SELECT value FROM app_kv WHERE name='last_more'").fetchone()[0]) == {
        "added": 10,
        "at": "2026-12-11T12:00:00",
    }
    assert snapshots.learn_snapshot(ctx(c), D0)["more"]["added"] == 10


def test_revealing_through_an_id_is_exact_and_a_repeat_adds_nothing():
    c = world()
    learn.ensure_today(c, D0, NOW, AREAS, CFG)
    ids = reserve(c)
    assert more(c, through=ids[3]) == 4 and len(learn.todays(c, D0)) == 14 and reserve(c)[:6] == ids[4:]
    before = (reserve(c), c.execute("SELECT COUNT(*) FROM pick").fetchone()[0])
    assert more(c, through=ids[3]) == 0  # the same reveal again: nothing new, no new batch
    assert (reserve(c), c.execute("SELECT COUNT(*) FROM pick").fetchone()[0]) == before and len(
        learn.todays(c, D0)
    ) == 14
    assert (
        json.loads(c.execute("SELECT value FROM app_kv WHERE name='last_more'").fetchone()[0])["added"] == 4
    )  # a no-op does not overwrite it


def test_with_nothing_prepared_load_more_makes_a_new_visible_batch():
    c = world(25)
    cfg = {**CFG, "learn": {"reserve": 0}}
    learn.ensure_today(c, D0, NOW, AREAS, cfg)
    assert reserve(c) == [] and len(learn.todays(c, D0)) == 10
    assert more(c, cfg=cfg) == 10 and len(learn.todays(c, D0)) == 20 and reserve(c) == []
    assert more(c, cfg=cfg) == 5 and more(c, cfg=cfg) == 0


def test_the_queue_survives_to_the_next_day_and_the_new_days_batch_comes_from_it_dated_today():
    c = world(40)
    learn.ensure_today(c, D0, NOW, AREAS, CFG)
    queued = reserve(c)
    nxt = D0 + timedelta(days=1)
    learn.ensure_today(c, nxt, NOW + timedelta(days=1), AREAS, CFG)
    assert [p["pick_id"] for p in learn.posts(c, nxt)] == queued  # the whole queue became the new day
    assert {r[0] for r in c.execute("SELECT date FROM pick WHERE id IN (%s)" % ",".join(map(str, queued)))} == {
        nxt.isoformat()
    }
    assert len(learn.todays(c, D0)) == 10 and len(reserve(c)) == 10  # day 1 stays; the queue was topped up again
    assert (
        c.execute("SELECT COUNT(*) FROM pick WHERE date=?", (nxt.isoformat(),)).fetchone()[0] == 20
    )  # the new queue picks keep their creation date (today)


def test_an_empty_queue_falls_back_to_a_fresh_batch_on_a_new_day():
    c = world(25)
    cfg = {**CFG, "learn": {"reserve": 0}}
    learn.ensure_today(c, D0, NOW, AREAS, cfg)
    nxt = D0 + timedelta(days=1)
    learn.ensure_today(c, nxt, NOW, AREAS, cfg)
    assert len(learn.todays(c, nxt)) == 10 and reserve(c) == []


def test_more_with_a_date_sets_that_date_on_the_revealed_cards():
    c = world(40)
    learn.ensure_today(c, D0, NOW, AREAS, CFG)
    ids = reserve(c)
    assert more(c, through=ids[1], day="2026-12-12") == 2
    assert [r[0] for r in c.execute("SELECT date FROM pick WHERE id IN (?,?)", ids[:2])] == ["2026-12-12"] * 2
    assert len(learn.todays(c, D0)) == 10 and len(learn.todays(c, date(2026, 12, 12))) == 2
    assert more(c, day="2026-12-12") == 10 and len(learn.todays(c, date(2026, 12, 12))) == 12


def test_queue_picks_older_than_seven_days_are_dropped_and_their_items_return_to_the_pool():
    c = world(25)
    learn.ensure_today(c, D0, NOW, AREAS, CFG)
    old = reserve(c)
    c.execute("UPDATE pick SET date='2026-12-04' WHERE id=?", (old[0],))  # 7 days old: kept
    c.execute("UPDATE pick SET date='2026-12-03' WHERE id=?", (old[1],))  # 8 days old: dropped
    c.commit()
    learn.drop_old_reserve(c, D0, days=7)
    assert (
        reserve(c) == [i for i in old if i != old[1]]
        and c.execute("SELECT COUNT(*) FROM pick WHERE id=?", (old[1],)).fetchone()[0] == 0
    )
    learn.ensure_today(c, D0, NOW, AREAS, CFG)  # the queue is topped up; the freed item may come back
    assert len(reserve(c)) == 10


def test_snapshot_trimming_drops_queue_cards_from_the_end_first_then_done_then_newest_unread():
    posts = [
        {"pick_id": i, "state": "done" if i == 0 else "open", "reserve": i >= 6, "slides": [{"b": "x" * 3000}]}
        for i in range(120)
    ]
    snap = {
        "date": "d",
        "done": 1,
        "total": 6,
        "trimmed": 0,
        "chunks": 1,
        "more": None,
        "reserve": 114,
        "recalls": [],
        "posts": posts,
    }
    recs = snapshots.split_learn(snap)
    kept = [
        p
        for i in range(recs["snap-learn"]["chunks"])
        for p in (recs["snap-learn"]["posts"] if i == 0 else recs[f"snap-learn-{i}"]["posts"])
    ]
    h = recs["snap-learn"]
    assert (
        [p["pick_id"] for p in kept[:6]] == [0, 1, 2, 3, 4, 5]
        and h["reserve"] == len(kept) - 6
        and h["trimmed"] == 120 - len(kept) > 0
    )
    assert all(p["reserve"] for p in kept[6:]) and [p["pick_id"] for p in kept] == list(
        range(len(kept))
    )  # reserve lost from its tail
    few = [{"pick_id": i, "state": "done" if i == 0 else "open", "slides": [{"b": "x" * 3000}]} for i in range(120)]
    k2 = snapshots.split_learn({**snap, "posts": few})
    assert 0 not in [p["pick_id"] for r in k2.values() for p in r["posts"]]  # no reserve: the done card goes first


def test_quiz_and_feedback_on_a_prepared_card_still_work_on_the_laptop():
    c = world()
    learn.ensure_today(c, D0, NOW, AREAS, CFG)
    rid = reserve(c)[0]
    assert learn.todays(c, D0, with_reserve=True)[10]["pick_id"] == rid
    item = c.execute("SELECT item_id FROM pick WHERE id=?", (rid,)).fetchone()[0]
    qid = c.execute("SELECT id FROM quiz_question WHERE item_id=?", (item,)).fetchone()[0]
    assert quiz.answer(c, qid, rid, 1, NOW)["correct"] is True and learn.answer(c, rid, "helped", NOW)
    assert more(c, through=rid) >= 1 and rid in [p["pick_id"] for p in learn.posts(c, D0)]
    assert [p for p in learn.posts(c, D0) if p["pick_id"] == rid][0]["state"] == "done"


def test_the_more_command_takes_optional_through_and_date_and_rejects_junk():
    calls = []
    cx = {**ctx(world(1)), "actions": {"learn_more": lambda *a: calls.append(a)}}
    run = lambda args: commands.run(cx, {"type": "learn.more", "args": args})  # noqa: E731
    assert (
        run({}) == ("done", "ok")
        and run({"through": 7}) == ("done", "ok")
        and run({"through": 0, "date": "2026-12-10"}) == ("done", "ok")
    )
    assert run({"date": "2026-12-12"}) == ("done", "ok") and calls == [
        (),
        (7, None),
        (0, "2026-12-10"),
        (None, "2026-12-12"),
    ]
    for bad in (
        {"through": True},
        {"through": -1},
        {"through": "7"},
        {"through": 1.5},
        {"date": "2026-11-10"},
        {"date": "2026-12-13"},
        {"date": "junk"},
        {"date": 5},
    ):
        assert run(bad) == ("rejected", "bad_args"), bad
    assert len(calls) == 4
