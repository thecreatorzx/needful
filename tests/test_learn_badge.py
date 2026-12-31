"""M8: the per-card badge and the fact gate, with synthetic items and claims."""

import json
from datetime import date, datetime

from needful import db
from needful.content import learn

TODAY, NOW = date(2026, 12, 11), datetime(2026, 12, 11, 12, 0)
AREAS = {"dsa": {"label": "DSA", "keywords": ["graph"]}}


def world():
    c = db.connect(":memory:")
    db.migrate(c)
    c.execute("INSERT INTO source(name, kind, url) VALUES ('Pub','feed','https://p.example')")
    return c


def add(c, n, statuses=(), host="blog.example", slides=True, area="dsa"):
    c.execute(
        "INSERT INTO item(source_id, url, domain, title, published, fetched, area, status) VALUES (1,?,?,?,?,?,?, 'new')",
        (f"https://{host}/{n}", host, f"T{n}", "2026-12-10", NOW.isoformat(), area),
    )
    for i, st in enumerate(statuses):
        c.execute(
            "INSERT INTO item_claim(item_id, idx, claim, figure, status) VALUES (?,?,?,?,?)",
            (n, i, f"claim {i}", f"{i}%", st),
        )
    if slides:
        c.execute(
            "INSERT INTO item_slide(item_id, idx, type, payload) VALUES (?,0,'text',?)",
            (n, json.dumps({"title": "t", "body": "b"})),
        )
        c.execute(
            "INSERT INTO item_slide(item_id, idx, type, payload) VALUES (?,1,'fact',?)",
            (n, json.dumps({"text": "x is 5%"})),
        )
    c.commit()


def pick(c, n):
    c.execute("INSERT INTO pick(date, item_id, area, slot) VALUES (?,?,?,1)", (TODAY.isoformat(), n, "dsa"))
    c.commit()


def post(c, primary=()):
    return learn.posts(c, TODAY, primary)[0]


def test_each_badge_state_and_its_sentence():
    cases = {
        "supported": ["confirmed", "unchecked"],
        "contradicted": ["not_found", "unchecked"],
        "not_checkable": ["unchecked"],
    }
    for want, st in cases.items():
        c = world()
        add(c, 1, st)
        pick(c, 1)
        p = post(c)
        assert p["badge"] == want and p["badge_text"] == learn.BADGE_TEXT[want] and p["badge_text"].endswith(".")
    c = world()
    add(c, 1, [], host="rbi.org.in")
    pick(c, 1)
    p = post(c, ["rbi.org.in"])
    assert p["badge"] == "primary" and p["badge_text"] == "From the source itself."


def test_priority_contradicted_over_supported_over_primary():
    c = world()
    add(c, 1, ["confirmed"], host="rbi.org.in")  # supported beats primary
    pick(c, 1)
    assert post(c, ["rbi.org.in"])["badge"] == "supported"
    c = world()
    add(c, 1, ["not_found"], host="rbi.org.in")  # contradicted beats primary
    pick(c, 1)
    assert post(c, ["rbi.org.in"])["badge"] == "contradicted"
    c = world()
    add(c, 1, ["confirmed", "not_found"])  # one of each: neither rule applies
    pick(c, 1)
    assert post(c)["badge"] == "not_checkable"


def test_fact_slides_need_supported_or_primary_but_the_card_stays():
    for st, host, kept in (
        ([], "blog.example", False),
        (["not_found"], "blog.example", False),
        (["confirmed"], "blog.example", True),
        ([], "rbi.org.in", True),
    ):
        c = world()
        add(c, 1, st, host=host)
        pick(c, 1)
        p = post(c, ["rbi.org.in"])
        types = [s["type"] for s in p["slides"]]
        assert ("fact" in types) is kept and "text" in types, (st, host)
    c = world()
    add(c, 1, [], slides=False)
    c.execute("INSERT INTO item_slide(item_id, idx, type, payload) VALUES (1,0,'fact','{\"text\":\"x\"}')")
    pick(c, 1)
    assert [s["type"] for s in post(c)["slides"]] == [
        "text"
    ]  # only a gated fact left: the plain text slide, never an empty card


def test_contradicted_items_start_no_new_batch_but_a_picked_card_stays_visible():
    c = world()
    add(c, 1, ["not_found"])
    add(c, 2, ["not_found", "confirmed"])
    add(c, 3, ["unchecked"])
    assert learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"}, mc_samples=50) == 2
    assert {r[0] for r in c.execute("SELECT item_id FROM pick")} == {2, 3}
    assert (
        learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"}, hide_contradicted=False, mc_samples=50) == 1
    )  # the switch off: item 1 is offered
    c.execute("UPDATE item_claim SET status='not_found' WHERE item_id=3")  # contradicted after it was picked today
    c.commit()
    posts = learn.posts(c, TODAY)
    assert {p["title"]: p["badge"] for p in posts}["T3"] == "contradicted"
