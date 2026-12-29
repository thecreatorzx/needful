"""M9: Thompson sampling inside Learn slots (synthetic items; the rng is seeded by the day)."""

import json
from collections import Counter
from datetime import date, datetime

from needful import db
from needful.content import learn, rank

TODAY, NOW = date(2026, 12, 11), datetime(2026, 12, 11, 12, 0)
AREAS = {"dsa": {"label": "DSA", "keywords": ["graph"]}, "reading": {"label": "Reading", "keywords": ["novel"]}}


def world(per_source=10, sources=("Good", "Other"), area="travel"):
    c = db.connect(":memory:")
    db.migrate(c)
    n = 0
    for s in sources:
        c.execute("INSERT INTO source(name, kind, url) VALUES (?,'feed','https://p.example')", (s,))
        sid = c.execute("SELECT id FROM source WHERE name=?", (s,)).fetchone()[0]
        for _ in range(per_source):
            n += 1
            c.execute(
                "INSERT INTO item(source_id, url, domain, title, published, fetched, area, status) VALUES (?,?,?,?,?,?,?, 'new')",
                (sid, f"https://x.example/{n}", "x.example", f"T{n}", "2026-12-10", NOW.isoformat(), area),
            )
    c.commit()
    return c


def batch(c, **kw):
    return learn.add_batch(c, TODAY, NOW, AREAS, set(), mc_samples=200, **kw)


def sources_picked(c):
    return Counter(
        r[0]
        for r in c.execute("SELECT s.name FROM pick p JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id")
    )


def test_answers_move_the_source_and_area_belief_and_a_changed_answer_does_not_count_twice():
    c = world(1, ("A",))
    batch(c)
    pid = c.execute("SELECT id FROM pick").fetchone()[0]
    st = lambda: rank.load(c)  # noqa: E731
    assert (
        learn.answer(c, pid, "helped", NOW) and st()[("source", "A")] == (3, 2) and st()[("area", "travel")] == (3, 2)
    )
    assert learn.answer(c, pid, "helped", NOW) and st()[("source", "A")] == (3, 2)  # the same answer again: no change
    assert learn.answer(c, pid, "meh", NOW) and st()[("source", "A")] == (
        2,
        2.5,
    )  # changed: the old effect is taken back
    assert learn.answer(c, pid, "no", NOW) and st()[("area", "travel")] == (2, 3)


def test_area_none_only_moves_the_source():
    c = world(1, ("A",), area=None)
    c.execute("UPDATE item SET area=NULL")
    batch(c)
    learn.answer(c, c.execute("SELECT id FROM pick").fetchone()[0], "helped", NOW)
    assert [k[0] for k in rank.load(c)] == ["source"]


def test_a_source_marked_helped_many_times_is_chosen_more_often():
    wins = 0
    for day in range(20):
        c = world(10)
        c.execute("INSERT INTO learn_bandit VALUES ('source','Good',12,2,NULL), ('source','Other',2,12,NULL)")
        c.commit()
        d = date(2026, 12, 1 + day)
        learn.add_batch(c, d, NOW, AREAS, set(), mc_samples=50)
        got = sources_picked(c)
        wins += got["Good"] > got["Other"]
    assert wins >= 18  # a 6-to-1 belief: nearly every day takes more from the trusted source


def test_slot_3_keeps_its_quota_and_probabilities_are_in_range():
    c = world(8, area="travel")  # slot 3 pool
    for s in ("Mine",):
        c.execute("INSERT INTO source(name, kind, url) VALUES (?,'feed','https://p.example')", (s,))
        for k in range(8):
            c.execute(
                "INSERT INTO item(source_id, url, title, published, fetched, area, status) VALUES (?,?,?,?,?,?, 'new')",
                (
                    c.execute("SELECT id FROM source WHERE name=?", (s,)).fetchone()[0],
                    f"https://y.example/{k}",
                    f"Y{k}",
                    "2026-12-10",
                    NOW.isoformat(),
                    "dsa",
                ),
            )
    c.execute(
        "INSERT INTO learn_bandit VALUES ('area','dsa',30,1,NULL), ('area','travel',1,30,NULL)"
    )  # a strong pull to your own area
    c.commit()
    assert batch(c) == 10
    slots = Counter(r[0] for r in c.execute("SELECT slot FROM pick"))
    assert slots[3] == 3 and slots[2] + slots[1] == 7
    for r in c.execute("SELECT prob, rank_scores FROM pick"):
        assert 0 < r["prob"] <= 1
        assert {"source", "area", "recency", "score"} <= set(json.loads(r["rank_scores"]))


def test_same_day_same_state_gives_the_same_batch_and_other_days_differ():
    def picks(d):
        c = world(10)
        learn.add_batch(c, d, NOW, AREAS, set(), mc_samples=100)
        return [(r[0], r[1]) for r in c.execute("SELECT item_id, prob FROM pick ORDER BY id")]

    assert picks(TODAY) == picks(TODAY)
    assert {tuple(i for i, _ in picks(date(2026, 12, d))) for d in range(1, 8)} != {tuple(i for i, _ in picks(TODAY))}


def test_a_small_pool_has_probability_one_and_unseen_arms_use_the_prior():
    c = world(1, ("A",))
    batch(c)
    assert c.execute("SELECT prob FROM pick").fetchone()[0] == 1.0
    assert rank.load(c) == {}  # picking alone never writes belief


def test_sample_count_never_changes_which_cards_are_picked_and_the_probability_is_accurate():
    """mc_samples only fills the logged pick.prob; the choice uses its own generator. Speed (fewer samples) costs no ranking accuracy,
    and the logged chance stays within 0.05 of a 50,000-sample reference."""

    def run(samples):
        c = world(12, ("Good", "Other", "Third"))
        learn.add_batch(c, TODAY, NOW, AREAS, set(), mc_samples=samples)
        return [
            (r["item_id"], r["slot"], r["prob"]) for r in c.execute("SELECT item_id, slot, prob FROM pick ORDER BY id")
        ]

    low, high = run(1000), run(50000)
    assert [(i, s) for i, s, _ in low] == [(i, s) for i, s, _ in high]  # identical cards, identical slots
    assert max(abs(a[2] - b[2]) for a, b in zip(low, high)) < 0.05
