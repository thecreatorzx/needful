"""Review fixes: commands for unpulled cards, saved quotas, the date window, pick ids, qtext, queue adoption. Synthetic data only."""

import json
from collections import Counter
from datetime import date, datetime, timedelta

from needful import db
from needful.content import learn, quiz
from needful.jobs import registry
from needful.profile import store
from needful.sync import commands, crypto, snapshots
from test_sync_worker import FakeCloud, PASS, mem, run, secrets  # noqa: F401  (secrets: the autouse fixture)

NOW = datetime(2026, 12, 8, 12, 0)
TODAY = NOW.date()
CFG = {"bandit": {"mc_samples": 20}, "learn": {"reserve": 0}, "fetch": {"batch_size": 10}}
AREAS = {"dsa": {"label": "D", "keywords": []}, "reading": {"label": "R", "keywords": []}}


def add_item(c, i, area="dsa", slides=True, q=("What?",)):
    c.execute("INSERT OR IGNORE INTO source(id, name, kind, url) VALUES (1,'Pub','feed','https://p.example')")
    c.execute(
        "INSERT INTO item(id, source_id, url, title, published, fetched, area, status) VALUES (?,1,?,?,?,?,?, 'new')",
        (i, f"https://p.example/{i}", f"T{i}", "2026-12-07", NOW.isoformat(), area),
    )
    if slides:
        c.execute("INSERT INTO item_slide(item_id, idx, type, payload) VALUES (?,0,'text','{}')", (i,))
    for t in q:
        c.execute(
            "INSERT INTO quiz_question(item_id, q, options, correct) VALUES (?,?,?,1)", (i, t, json.dumps(["a", "b"]))
        )
    c.commit()


# ---- 1: a command for a card the laptop has not pulled yet ----
def phone_cmds(cloud, key, items):
    for cid, args in items.items():
        cloud.phone_send(key, cid, {"type": "learn.direct", "args": args})


def test_an_unknown_card_triggers_one_library_pull_then_applies_and_a_still_unknown_one_is_final(monkeypatch):
    cloud, c, pulls = FakeCloud(), mem(), []
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    monkeypatch.setattr(registry, "_library_pull", lambda ctx: (pulls.append(1), add_item(c, 1)))
    acts = {
        "learn_direct": lambda url, day, action, qi, chosen, ans, state, *q: learn.direct(
            c, url, day, action, qi, chosen, ans, state, NOW, *q
        )
    }
    phone_cmds(
        cloud,
        key,
        {
            "cmd-1": {"url": "https://p.example/1", "date": "2026-12-08", "action": "feedback", "answer": "helped"},
            "cmd-2": {"url": "https://p.example/1", "date": "2026-12-08", "action": "shown"},
            "cmd-3": {"url": "https://gone.example/9", "date": "2026-12-08", "action": "shown"},
        },
    )
    run(c, cloud, actions=acts)
    got = {k: crypto.decrypt_record(key, cloud.rows[f"res-{k}"]) for k in ("cmd-1", "cmd-2", "cmd-3")}
    assert pulls == [1]  # once for the whole batch, not per command
    assert (got["cmd-1"]["status"], got["cmd-1"]["code"]) == ("done", "ok") and got["cmd-2"]["status"] == "done"
    assert (got["cmd-3"]["status"], got["cmd-3"]["code"]) == ("rejected", "item_unknown")
    assert c.execute("SELECT helped FROM outcome").fetchone()[0] == "helped"
    assert c.execute("SELECT status FROM command_log WHERE id='cmd-3'").fetchone()[0] == "rejected"


def test_a_failing_library_pull_does_not_stop_the_queue(monkeypatch):
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    monkeypatch.setattr(registry, "_library_pull", lambda ctx: 1 / 0)
    phone_cmds(cloud, key, {"cmd-1": {"url": "https://p.example/1", "date": "2026-12-08", "action": "shown"}})
    run(c, cloud, actions={"learn_direct": lambda *a: "item_not_here"})
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-1"])["code"] == "item_unknown"


# ---- 3: saved quotas ----
def slot_counts(c, day=TODAY):
    return Counter(r[0] for r in c.execute("SELECT slot FROM pick WHERE date=?", (day.isoformat(),)))


def quota_world():
    c = mem()
    i = 0
    for area, n in (("dsa", 20), ("reading", 20), ("travel", 20)):
        for _ in range(n):
            i += 1
            add_item(c, i, area=area, slides=False, q=())
    return c


def test_saved_quotas_change_the_next_batch_and_always_add_up_to_the_size():
    c = quota_world()
    learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"}, 10, mc_samples=20, reshow=(14, 3, 0))
    assert slot_counts(c) == Counter({1: 4, 2: 3, 3: 3})  # the default
    c = quota_world()
    for s, v in ((1, 2), (2, 2), (3, 6)):
        store.set_value(c, f"learn.quota.{s}", v)
    learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"}, 10, mc_samples=20, reshow=(14, 3, 0))
    assert slot_counts(c) == Counter({1: 2, 2: 2, 3: 6})
    for size in range(1, 31):
        q = learn.quotas(c, size)
        assert sum(q.values()) == size and q[3] >= 1
    store.set_value(c, "learn.quota.3", 0)
    assert learn.quotas(c, 10)[3] >= 1
    store.set_value(c, "learn.quota.1", "junk")
    assert sum(learn.quotas(c, 10).values()) == 10  # junk falls back to the default share


# ---- 5: date window and queue age ----
def test_the_phone_may_name_a_day_up_to_thirty_days_back_and_one_ahead():
    seen = []
    cx = {
        "conn": mem(),
        "cfg": {},
        "now": NOW,
        "actions": {"learn_more": lambda *a: seen.append(a), "learn_direct": lambda *a: "ok"},
    }
    day = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731
    more = lambda d: commands.run(cx, {"type": "learn.more", "args": {"date": d}})  # noqa: E731
    direct = lambda d: commands.run(
        cx, {"type": "learn.direct", "args": {"url": "https://p.example/1", "date": d, "action": "shown"}}
    )  # noqa: E731
    for f in (more, direct):
        assert f(day(-30)) == ("done", "ok") and f(day(1)) == ("done", "ok")
        assert f(day(-31)) == ("rejected", "bad_args") and f(day(2)) == ("rejected", "bad_args")


def test_the_queue_age_cap_defaults_to_thirty_days_and_comes_from_config():
    c = mem()
    for i in range(1, 5):
        add_item(c, i, slides=False, q=())
    cfg = {**CFG, "fetch": {"batch_size": 1}, "learn": {"reserve": 3}}
    learn.ensure_today(c, TODAY, NOW, AREAS, cfg)
    ids = [r[0] for r in c.execute("SELECT pick_id FROM pick_reserve ORDER BY pick_id")]
    c.execute("UPDATE pick SET date='2026-11-20' WHERE id=?", (ids[0],))  # 18 days old
    c.execute("UPDATE pick SET date='2026-11-01' WHERE id=?", (ids[1],))  # 37 days old
    c.commit()
    learn.drop_old_reserve(c, TODAY)
    assert [r[0] for r in c.execute("SELECT pick_id FROM pick_reserve ORDER BY pick_id")] == [ids[0], ids[2]] and cfg[
        "learn"
    ].get("queue_days") is None
    learn.ensure_today(c, TODAY, NOW, AREAS, {**cfg, "learn": {"reserve": 3, "queue_days": 10, "reshow_share": 0}})
    assert ids[0] not in [r[0] for r in c.execute("SELECT id FROM pick")]


# ---- 7: pick ids are never reused ----
def test_dropping_old_queue_picks_never_frees_the_highest_pick_id():
    c = mem()
    for i in range(1, 4):
        add_item(c, i, slides=False, q=())
    learn.ensure_today(
        c, TODAY, NOW, AREAS, {**CFG, "learn": {"reserve": 3}}
    )  # 3 visible picks (ids 1-3), then nothing left for a queue
    c.execute("INSERT INTO pick_reserve(pick_id) VALUES (3)")
    c.execute("UPDATE pick SET date='2026-01-01' WHERE id=3")
    c.commit()
    learn.drop_old_reserve(c, TODAY)
    assert [r[0] for r in c.execute("SELECT id FROM pick ORDER BY id")] == [
        1,
        2,
        3,
    ]  # the newest pick stays even though it is old
    add_item(c, 4, slides=False, q=())
    new = c.execute("INSERT INTO pick(date, item_id, slot) VALUES (?,4,3)", (TODAY.isoformat(),)).lastrowid
    assert new == 4
    c.execute("UPDATE pick SET date='2026-01-01' WHERE id=3")
    c.commit()
    learn.drop_old_reserve(c, TODAY)
    assert (
        c.execute("SELECT COUNT(*) FROM pick WHERE id=3").fetchone()[0] == 0
        and c.execute("SELECT MAX(id) FROM pick").fetchone()[0] == 4
    )  # ids only go up
    assert c.execute("INSERT INTO pick(date, item_id, slot) VALUES (?,4,3)", (TODAY.isoformat(),)).lastrowid == 5


# ---- 6: posts carry their date; the snapshot spans three days ----
def test_posts_have_a_date_and_the_snapshot_spans_yesterday_to_tomorrow_but_counts_only_today():
    c = mem()
    for i, d in enumerate(("2026-12-06", "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"), 1):
        add_item(c, i, slides=False, q=())
        c.execute("INSERT INTO pick(date, item_id, area, slot) VALUES (?,?, 'dsa', 3)", (d, i))
    c.commit()
    cx = {"conn": c, "cfg": {**CFG, "learn": {"reserve": 0}}, "areas": AREAS, "now": NOW, "hour": 4, "actions": {}}
    snap = snapshots.learn_snapshot(cx, TODAY)
    assert [(p["date"], p["title"]) for p in snap["posts"]] == [
        ("2026-12-07", "T2"),
        ("2026-12-08", "T3"),
        ("2026-12-09", "T4"),
    ]
    assert snap["date"] == "2026-12-08" and snap["total"] == 1 and snap["done"] == 0 and snap["reserve"] == 0
    assert [p["date"] for p in learn.posts(c, TODAY)] == ["2026-12-08"]  # the page itself shows its own day only


# ---- 8: qtext ----
def test_qtext_picks_the_question_by_its_text_before_the_index():
    c = mem()
    add_item(c, 1, q=("First question?", "Second question?"))
    qid = lambda n: c.execute("SELECT id FROM quiz_question WHERE q=?", (n,)).fetchone()[0]  # noqa: E731
    assert (
        learn.direct(
            c, "https://p.example/1", "2026-12-08", "quiz", qi=0, chosen=1, now=NOW, qtext="  Second question? "
        )
        == "ok"
    )
    assert c.execute("SELECT question_id FROM quiz_answer").fetchone()[0] == qid("Second question?")
    c2 = mem()
    add_item(c2, 1, q=("First question?", "Second question?"))
    assert (
        learn.direct(c2, "https://p.example/1", "2026-12-08", "quiz", qi=1, chosen=1, now=NOW, qtext="gone") == "ok"
    )  # no text match: the index decides
    assert c2.execute("SELECT question_id FROM quiz_answer").fetchone()[0] == 2
    c3 = mem()
    add_item(c3, 1, q=("First question?",))
    assert (
        learn.direct(c3, "https://p.example/1", "2026-12-08", "quiz", qi=7, chosen=1, now=NOW, qtext="gone")
        == "bad_question"
    )
    assert (
        learn.direct(c3, "https://p.example/1", "2026-12-08", "quiz", chosen=1, now=NOW) == "bad_question"
        and c3.execute("SELECT COUNT(*) FROM pick").fetchone()[0] == 0
    )


def test_the_command_carries_qtext_only_when_given_and_validates_it():
    calls = []
    cx = {"conn": mem(), "cfg": {}, "now": NOW, "actions": {"learn_direct": lambda *a: calls.append(a) or "ok"}}
    run_ = lambda **kw: commands.run(
        cx,
        {
            "type": "learn.direct",
            "args": {"url": "https://p.example/1", "date": "2026-12-08", "action": "quiz", "chosen": 1, **kw},
        },
    )  # noqa: E731
    assert (
        run_(qi=0) == ("done", "ok") and run_(qtext="Q?") == ("done", "ok") and run_(qi=2, qtext="Q?") == ("done", "ok")
    )
    assert [len(a) for a in calls] == [7, 8, 8] and calls[1][7] == "Q?"
    for bad in ({"qtext": 5}, {"qtext": "x" * 401}, {"qi": True}, {}):
        assert run_(**bad) == ("rejected", "bad_args"), bad


# ---- minor: a card in the queue is revealed when the phone adopts it ----
def test_adopting_a_queued_card_reveals_it():
    c = mem()
    for i in range(1, 6):
        add_item(c, i)
    learn.ensure_today(
        c, TODAY, NOW, AREAS, {**CFG, "fetch": {"batch_size": 3}, "learn": {"reserve": 2, "reshow_share": 0}}
    )
    queued = [r[0] for r in c.execute("SELECT pick_id FROM pick_reserve")]
    url = c.execute("SELECT i.url FROM pick p JOIN item i ON i.id=p.item_id WHERE p.id=?", (queued[0],)).fetchone()[0]
    assert learn.adopt(c, url, "2026-12-09", NOW) == queued[0]
    assert queued[0] not in [r[0] for r in c.execute("SELECT pick_id FROM pick_reserve")]
    assert (
        c.execute("SELECT date FROM pick WHERE id=?", (queued[0],)).fetchone()[0] == "2026-12-09"
        and c.execute("SELECT COUNT(*) FROM pick").fetchone()[0] == 5
    )
