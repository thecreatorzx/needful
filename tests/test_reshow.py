"""Slot 4, 'Worth another look': cards that helped may come back, round robin by priority. Synthetic items only."""
import json
from collections import Counter
from datetime import date, datetime

from needful import db
from needful.content import learn, quiz, rank

TODAY, NOW = date(2026, 12, 31), datetime(2026, 12, 31, 12, 0)
AREAS = {"dsa": {"label": "DSA", "keywords": ["graph"]}}


def world(n_old=0, n_new=0):
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute("INSERT INTO source(name, kind, url) VALUES ('Pub','feed','https://p.example')")
    for i in range(1, n_old + 1):
        item(c, i)
    for i in range(n_old + 1, n_old + n_new + 1):
        item(c, i, area="travel" if i % 2 else "dsa")
    c.commit()
    return c


def item(c, i, area="dsa", slides=True):
    c.execute("INSERT INTO item(id, source_id, url, title, published, fetched, area, status) VALUES (?,1,?,?,?,?,?, 'new')",
              (i, f"https://p.example/{i}", f"T{i}", "2026-12-30", NOW.isoformat(), area))
    if slides:
        c.execute("INSERT INTO item_slide(item_id, idx, type, payload) VALUES (?,0,'text','{}')", (i,))
    c.execute("INSERT INTO quiz_question(item_id, q, options, correct) VALUES (?,'q','[\"a\",\"b\"]',1)", (i,))


def saw(c, i, day, helped="helped", right=0):
    pid = c.execute("INSERT INTO pick(date, item_id, area, slot) VALUES (?,?, 'dsa', 3)", (day, i)).lastrowid
    if helped:
        c.execute("INSERT INTO outcome(pick_id, helped, helped_at) VALUES (?,?,?)", (pid, helped, NOW.isoformat()))
    for _ in range(right):
        c.execute("INSERT INTO quiz_answer(question_id, pick_id, chosen, correct) VALUES (?,?,1,1)", (i, pid))
    c.commit()
    return pid


def ids(c, **kw):
    return [r["id"] for r in rank.reshow(c, TODAY, **kw)]


def test_eligibility_cooldown_max_no_unhelped_and_slides():
    c = world(10)
    saw(c, 1, "2026-12-17")                                  # exactly 14 days ago: eligible
    saw(c, 2, "2026-12-18")                                  # 13 days: cooling down
    for d in ("2026-10-01", "2026-10-02", "2026-10-03"):     # 3 picks: eligible (fewer than max + 1)
        saw(c, 3, d, helped=None)
    saw(c, 3, "2026-10-04")
    assert 3 not in ids(c)                                   # 4 picks is one too many
    saw(c, 4, "2026-11-01", helped="no")
    saw(c, 5, "2026-11-01", helped="meh")
    saw(c, 6, "2026-10-01", helped="no")
    saw(c, 6, "2026-11-01")                                  # a 'no' ever blocks, even if the latest said helped
    saw(c, 7, "2026-10-01")
    saw(c, 7, "2026-11-01", helped="meh")                    # the latest answer must be helped
    saw(c, 8, "2026-10-01", helped=None)                     # never answered
    c.execute("DELETE FROM item_slide WHERE item_id=9")
    saw(c, 9, "2026-11-01")
    p = saw(c, 10, "2026-11-01")
    c.execute("INSERT INTO pick_reserve(pick_id) VALUES (?)", (p,))                    # waiting in the queue
    saw(c, 2, "2026-12-31")                                   # shown today
    c.commit()
    assert ids(c) == [1] and ids(c, days=13) == [1]           # item 2: last shown today now
    assert 3 in ids(c, max_shown=4)                           # the cap comes from config


def test_priority_prefers_fewer_showings_then_correct_answers_and_ties_go_to_the_oldest():
    c = world(5)
    saw(c, 1, "2026-11-01")                                   # 3 / 2 = 1.5
    saw(c, 2, "2026-10-01"); saw(c, 2, "2026-10-15")          # 3 / 3 = 1.0
    saw(c, 3, "2026-09-01", right=2); saw(c, 3, "2026-09-02")  # (3 + 1) / 3 = 1.33
    saw(c, 4, "2026-09-01")                                   # ties with item 1 at 1.5; shown longer ago
    got = rank.reshow(c, TODAY)
    assert [r["id"] for r in got] == [4, 1, 3, 2] and round(got[0]["priority"], 2) == 1.5 and round(got[2]["priority"], 2) == 1.33
    saw(c, 4, "2026-11-20")                                   # shown again: its priority falls and the others come round
    assert [r["id"] for r in rank.reshow(c, TODAY)][0] == 1


def reshow_count(c, size, share):
    d = db.connect(":memory:")
    c.backup(d)
    learn.add_batch(d, TODAY, NOW, AREAS, set(), size, mc_samples=20, reshow=(14, 3, share))
    return d.execute("SELECT COUNT(*) FROM pick WHERE slot=4").fetchone()[0]


def test_share_rounding_and_only_as_many_as_are_eligible():
    c = world(20)
    for i in range(1, 4):
        saw(c, i, "2026-11-01")
    assert [reshow_count(c, 10, 0.1), reshow_count(c, 15, 0.1), reshow_count(c, 4, 0.1), reshow_count(c, 10, 0.0), reshow_count(c, 30, 0.5)] == [1, 2, 0, 0, 3]   # half up; at most the 3 eligible
    assert reshow_count(world(20), 10, 0.1) == 0                                                                                                                  # nothing eligible, nothing replaced


def slots(c, where="date=?", arg=TODAY.isoformat()):
    return Counter(r[0] for r in c.execute(f"SELECT slot FROM pick WHERE {where}", (arg,)))


def test_reshow_takes_slot_3_places_only_and_logs_no_probability():
    c = world(1)
    for i in range(2, 32):
        item(c, i, area="dsa" if i % 3 else "reading")
    for i in range(32, 42):
        item(c, i, area="travel")
    c.commit()
    saw(c, 1, "2026-11-01")
    areas = {"dsa": {"label": "D"}, "reading": {"label": "R"}}
    base = db.connect(":memory:")
    c.backup(base)
    learn.add_batch(base, TODAY, NOW, areas, {"dsa"}, 10, mc_samples=20, reshow=(14, 3, 0.0))
    learn.add_batch(c, TODAY, NOW, areas, {"dsa"}, 10, mc_samples=20, reshow=(14, 3, 0.1))
    a, b = slots(base), slots(c)
    assert a == Counter({1: 4, 2: 3, 3: 3}) and b == Counter({1: 4, 2: 3, 3: 2, 4: 1})                    # slots 1 and 2 untouched; slot 3 gave one place
    r = c.execute("SELECT prob, reason, rank_scores, item_id FROM pick WHERE slot=4").fetchone()
    assert r["prob"] is None and r["reason"] == "Worth another look" and r["item_id"] == 1 and json.loads(r["rank_scores"]) == {"reshow": 1.5}


def test_the_queue_gets_reshow_cards_in_the_same_proportion():
    c = world(4, 60)
    for i in range(1, 5):
        saw(c, i, "2026-11-01")
    cfg = {"bandit": {"mc_samples": 20}, "learn": {"reserve": 20}, "fetch": {"batch_size": 10}}
    learn.ensure_today(c, TODAY, NOW, AREAS, cfg)
    queue = Counter(r[0] for r in c.execute("SELECT p.slot FROM pick p JOIN pick_reserve r ON r.pick_id=p.id"))
    assert sum(queue.values()) == 20 and queue[4] == 2 and slots(c, "date=? AND id NOT IN (SELECT pick_id FROM pick_reserve)")[4] == 1


def test_adopt_makes_one_pick_per_item_and_day_and_a_repeat_sighting_is_slot_4():
    c = world(1)
    a = learn.adopt(c, "https://p.example/1", "2026-12-20", NOW)
    assert learn.adopt(c, "https://p.example/1", "2026-12-20", NOW) == a
    b = learn.adopt(c, "https://p.example/1", "2026-12-21", NOW)
    assert b != a
    rows = c.execute("SELECT date, slot, reason FROM pick ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("2026-12-20", 3, "Picked at random from the library"), ("2026-12-21", 4, "Worth another look")]
    assert learn.direct(c, "https://p.example/1", "2026-12-21", "shown", now=NOW) == "ok" and c.execute("SELECT COUNT(*) FROM pick").fetchone()[0] == 2


def test_answers_on_a_reshow_pick_do_not_touch_the_old_pick():
    c = world(1)
    old = saw(c, 1, "2026-11-01", helped="helped")
    new = learn.adopt(c, "https://p.example/1", "2026-12-31", NOW)
    assert learn.answer(c, new, "meh", NOW) and quiz.answer(c, 1, new, 1, NOW)["correct"]
    assert c.execute("SELECT helped FROM outcome WHERE pick_id=?", (old,)).fetchone()[0] == "helped"
    assert c.execute("SELECT COUNT(*) FROM quiz_answer WHERE pick_id=?", (old,)).fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM learn_state WHERE pick_id=?", (old,)).fetchone()[0] == 0 and c.execute("SELECT COUNT(*) FROM recall WHERE pick_id=?", (old,)).fetchone()[0] == 0


def test_history_and_the_unseen_pool_still_excludes_anything_with_a_pick():
    c = world(2, 3)
    saw(c, 1, "2026-10-01"); saw(c, 1, "2026-11-01", helped="meh"); saw(c, 2, "2026-11-01", helped=None)
    assert rank.history(c, 1) == {"times_shown": 2, "first": "2026-10-01", "last": "2026-11-01", "helped_count": 1}
    assert rank.history(c, 4) == {"times_shown": 0, "first": None, "last": None, "helped_count": 0}
    assert {r["id"] for r in learn._candidates(c, TODAY, 400)} == {3, 4, 5}
