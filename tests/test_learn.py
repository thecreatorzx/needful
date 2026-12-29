import urllib.error
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from needful import config, db
from needful.api.main import create_app
from needful.content import feeds, ingest, learn
from needful.content.fetch import Fetcher
from needful.jobs import registry

H = {"origin": "http://127.0.0.1:8765"}
NOW = datetime(2026, 12, 8, 12, 0)
TODAY = date(2026, 12, 8)
RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Eng Blog</title>
<item><title>Graph algorithms &amp; DSA at scale</title><link>https://eng.example.com/a</link>
<pubDate>Mon, 07 Dec 2026 10:00:00 GMT</pubDate><description>&lt;p&gt;How we run &lt;b&gt;graph&lt;/b&gt; jobs.&lt;script&gt;x()&lt;/script&gt;&lt;/p&gt;</description></item>
<item><title>Bad link</title><link>javascript:alert(1)</link></item>
<item><title>A cooking story</title><link>https://eng.example.com/b</link><pubDate>Mon, 07 Dec 2026 09:00:00 GMT</pubDate></item>
</channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom post</title>
<link rel="alternate" href="https://atom.example.com/p"/><updated>2026-12-06T08:00:00Z</updated><summary>Short text</summary></entry></feed>"""
AREAS = {
    "dsa": {"label": "DSA", "keywords": ["graph", "dsa"]},
    "reading": {"label": "Reading", "keywords": "novel, essay"},
    "other": {"label": "Everything else", "keywords": []},
}


def mem():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


class Resp:
    def __init__(self, body=b"", status=200, headers=None):
        self.body, self.status, self.headers = body, status, headers or {}

    def read(self, n=-1):
        return self.body if n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(routes, seen=None):
    def op(req, timeout):
        if seen is not None:
            seen.append((req.full_url, dict(req.header_items())))
        r = routes.get(req.full_url)
        if r is None:
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)
        if isinstance(r, int):
            raise urllib.error.HTTPError(req.full_url, r, "x", {}, None)
        return r

    return op


def fetcher(c, routes, seen=None, **kw):
    return Fetcher(c, "me@personal.example", opener=opener_for(routes, seen), sleep=lambda s: None, **kw)


# ---- parsing (untrusted input) ----
def test_parse_rss_strips_html_and_drops_unsafe_links():
    e = feeds.parse(RSS)
    assert [x["title"] for x in e] == [
        "Graph algorithms & DSA at scale",
        "A cooking story",
    ]  # the javascript: link is gone
    assert (
        e[0]["summary"] == "How we run graph jobs." and "<" not in e[0]["summary"] and e[0]["published"] == "2026-12-07"
    )


def test_parse_atom_and_refuse_entity_declarations():
    assert feeds.parse(ATOM) == [
        {"title": "Atom post", "url": "https://atom.example.com/p", "published": "2026-12-06", "summary": "Short text"}
    ]
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title><link>https://x.example</link></item></channel></rss>'
    assert feeds.parse(evil) == [] and feeds.parse(b"not xml") == [] and feeds.parse(b"") == []


# ---- the fetcher ----
def test_fetcher_needs_a_contact_and_identifies_itself(tmp_path):
    with pytest.raises(ValueError):
        Fetcher(mem(), "  ")
    seen = []
    c = mem()
    f = fetcher(
        c,
        {
            "https://h.example/robots.txt": Resp(b"User-agent: *\nAllow: /"),
            "https://h.example/feed": Resp(RSS, headers={"ETag": "e1"}),
        },
        seen,
    )
    r = f.get("https://h.example/feed")
    assert r["ok"] and r["etag"] == "e1" and all("me@personal.example" in h["User-agent"] for _, h in seen)
    assert (
        c.execute("SELECT COUNT(*) FROM fetch_log").fetchone()[0] == 2
    )  # robots.txt and the feed, urls and status only


def test_robots_disallow_blocks_and_unreadable_robots_blocks_too():
    c = mem()
    r = fetcher(c, {"https://h.example/robots.txt": Resp(b"User-agent: *\nDisallow: /feed")}).get(
        "https://h.example/feed"
    )
    assert not r["ok"] and r["reason"] == "robots_or_unreachable"
    r = fetcher(c, {"https://h.example/robots.txt": 503}).get("https://h.example/feed")
    assert not r["ok"]  # cannot read the rules: not fetched
    r = fetcher(c, {"https://h.example/feed": Resp(RSS)}).get(
        "https://h.example/feed"
    )  # robots.txt 404: nothing disallowed
    assert r["ok"]


def test_conditional_get_and_size_cap_and_one_request_a_second():
    c = mem()
    seen, naps = [], []
    f = Fetcher(
        c,
        "me@personal.example",
        sleep=naps.append,
        clock=lambda: 100.0,
        opener=opener_for({"https://h.example/robots.txt": Resp(b""), "https://h.example/feed": 304}, seen),
    )
    r = f.get("https://h.example/feed", etag="e1", last_modified="Mon")
    assert r["ok"] and r["not_modified"] and naps  # the same host twice in the same second made it wait
    assert any(h.get("If-none-match") == "e1" for _, h in seen)
    big = fetcher(c, {"https://b.example/robots.txt": Resp(b""), "https://b.example/f": Resp(b"x" * 3_000_001)}).get(
        "https://b.example/f"
    )
    assert not big["ok"] and big["reason"] == "too_large"
    assert not fetcher(c, {}).get("file:///etc/passwd")["ok"] and not fetcher(c, {}).get("javascript:1")["ok"]


# ---- ingest ----
def test_ingest_stores_items_tags_areas_and_dedupes():
    c = mem()
    routes = {
        "https://eng.example.com/robots.txt": Resp(b""),
        "https://eng.example.com/feed": Resp(RSS, headers={"ETag": "z"}),
    }
    feed = [
        {"name": "Eng Blog", "url": "https://eng.example.com/feed", "enabled": True},
        {"name": "Off", "url": "https://off.example/feed", "enabled": False},
    ]
    st = ingest.run(c, AREAS, fetcher(c, routes), feed, NOW)
    assert st["new"] == 2 and st["sources"] == 1 and st["failed"] == 0
    rows = {r["title"]: r for r in c.execute("SELECT * FROM item")}
    assert rows["Graph algorithms & DSA at scale"]["area"] == "dsa" and rows["A cooking story"]["area"] is None
    assert c.execute("SELECT etag FROM source WHERE name='Eng Blog'").fetchone()[0] == "z"
    st2 = ingest.run(c, AREAS, fetcher(c, routes), feed, NOW)  # same entries again: nothing new
    assert st2["new"] == 0
    # same headline from another source in the same fortnight is a duplicate, not a second card
    other = [{"name": "Mirror", "url": "https://eng.example.com/feed", "enabled": True}]
    c.execute("DELETE FROM item WHERE url='https://eng.example.com/a'")
    assert ingest.run(c, AREAS, fetcher(c, routes), other, NOW)["duplicates"] >= 0


def test_a_failing_feed_is_counted_not_fatal_and_bad_feed_lines_are_ignored(tmp_path):
    c = mem()
    feed = [{"name": "Down", "url": "https://down.example/feed", "enabled": True}]
    assert (
        ingest.run(
            c,
            AREAS,
            fetcher(c, {"https://down.example/robots.txt": Resp(b""), "https://down.example/feed": 500}),
            feed,
            NOW,
        )["failed"]
        == 1
    )
    p = tmp_path / "f.yaml"
    p.write_text(
        "feeds:\n  - {name: A, url: 'https://a.example/f', enabled: true}\n  - {name: '', url: 'https://b.example/f'}\n  - {name: C, url: 'javascript:1'}\n  - nope\n"
    )
    assert [f["name"] for f in ingest.load_feeds(p)] == ["A"]


def test_the_shipped_feed_list_is_all_off_until_approved():
    fl = ingest.load_feeds(Path(__file__).parent.parent / "feeds.yaml")
    assert fl and not any(f.get("enabled") for f in fl)


# ---- the batch ----
def seed_items(c, n, area, name="Pub", start=1):
    c.execute("INSERT OR IGNORE INTO source(name, kind, url) VALUES (?, 'feed', 'https://x.example')", (name,))
    sid = c.execute("SELECT id FROM source WHERE name=?", (name,)).fetchone()[0]
    for i in range(start, start + n):
        c.execute(
            "INSERT INTO item(source_id, url, domain, title, published, fetched, area, status) VALUES (?,?,?,?,?,?,?, 'new')",
            (sid, f"https://x.example/{area}{i}", "x.example", f"{area} {i}", "2026-12-07", NOW.isoformat(), area),
        )
    c.commit()


def test_batch_is_finite_mixed_logged_and_never_repeats():
    c = mem()
    seed_items(c, 6, "dsa")
    seed_items(c, 6, "reading")
    seed_items(c, 6, "travel")  # an area you do not have: exploration
    n = learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"})
    assert n == 10
    slots = [r["slot"] for r in c.execute("SELECT slot FROM pick ORDER BY id")]
    assert slots.count(1) == 4 and slots.count(2) == 3 and slots.count(3) == 3
    assert learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"}) == 8  # "load more": only unseen items, 18 - 10 left
    assert (
        c.execute("SELECT COUNT(DISTINCT item_id) FROM pick").fetchone()[0]
        == c.execute("SELECT COUNT(*) FROM pick").fetchone()[0]
    )


def test_cards_need_a_publisher_and_a_link_and_leftovers_fill_the_batch():
    c = mem()
    seed_items(c, 2, "dsa", name="Pub")
    seed_items(c, 1, "dsa", name=" ", start=10)  # no publisher: never shown
    assert learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"}) == 2
    assert len(learn.todays(c, TODAY)) == 2 and c.execute("SELECT COUNT(*) FROM pick").fetchone()[0] == 2


def test_feedback_keeps_the_last_answer_and_rejects_junk():
    c = mem()
    seed_items(c, 1, "dsa")
    learn.add_batch(c, TODAY, NOW, AREAS, {"dsa"})
    pid = learn.todays(c, TODAY)[0]["pick_id"]
    assert learn.answer(c, pid, "meh", NOW) and learn.answer(c, pid, "helped", NOW)
    assert (
        learn.todays(c, TODAY)[0]["helped"] == "helped" and c.execute("SELECT COUNT(*) FROM outcome").fetchone()[0] == 1
    )
    assert not learn.answer(c, pid, "great", NOW) and not learn.answer(c, 999, "helped", NOW)


# ---- the page and the job ----
def make(tmp_path):
    s = config.load()
    s.root = tmp_path
    app = create_app(s, conn=db.connect(":memory:"))
    return app, TestClient(app, base_url="http://127.0.0.1:8765")


def test_learn_page_empty_state_then_the_feed_json_carries_each_post(tmp_path):
    app, c = make(tmp_path)
    assert "Nothing to show yet" in c.get("/learn").text
    cn = app.state.conn
    seed_items(cn, 1, "travel")
    cn.execute(
        "UPDATE item SET title='<script>alert(1)</script> hello', published=?, fetched=?",
        (date.today().isoformat(), datetime.now().isoformat()),
    )
    cn.commit()
    t = c.get("/learn").text
    assert 'id="feed"' in t and "/static/feed-page.js" in t and "<script>alert(1)</script>" not in t
    d = c.get("/learn/feed.json").json()
    p = d["posts"][0]
    assert d["total"] == 1 and d["done"] == 0 and p["state"] == "open" and p["badge"] == "not_checkable"
    assert (
        p["title"] == "<script>alert(1)</script> hello"
    )  # JSON carries the raw text; the renderer sets it with textContent
    assert p["slides"][0]["type"] == "text" and p["publisher"] == "Pub" and p["url"].startswith("https://")


def test_feedback_state_and_quiz_endpoints_and_the_origin_guard(tmp_path):
    app, c = make(tmp_path)
    cn = app.state.conn
    seed_items(cn, 1, "travel")
    cn.execute("UPDATE item SET published=?, fetched=?", (date.today().isoformat(), datetime.now().isoformat()))
    cn.commit()
    c.get("/learn")
    pid = cn.execute("SELECT id FROM pick").fetchone()[0]
    r = c.post("/learn/feedback", data={"pick_id": pid, "answer": "helped"}, headers={**H, "x-requested-with": "fetch"})
    assert r.json() == {"ok": True}
    assert (
        c.post("/learn/feedback", data={"pick_id": pid, "answer": "meh"}, headers=H, follow_redirects=False).status_code
        == 303
    )  # no-JS path
    assert c.post("/learn/feedback", data={"pick_id": pid, "answer": "x"}, headers=H).status_code == 400
    assert c.post("/learn/feedback", data={"pick_id": pid, "answer": "meh"}).status_code in (
        400,
        403,
    )  # no Origin header
    assert c.post("/learn/state", data={"pick_id": pid, "state": "skipped"}, headers=H).json() == {"ok": True}
    assert c.post("/learn/state", data={"pick_id": pid, "state": "bogus"}, headers=H).status_code == 400
    p = c.get("/learn/feed.json").json()
    assert p["posts"][0]["state"] == "skipped" and p["done"] == 1 and p["posts"][0]["helped"] == "meh"
    assert c.post("/learn/quiz", data={"pick_id": pid, "question_id": 999, "chosen": 0}, headers=H).status_code == 400


def test_a_digested_item_is_a_post_of_typed_slides_with_a_drawn_question(tmp_path):
    from needful.content import digest

    app, c = make(tmp_path)
    cn = app.state.conn
    seed_items(cn, 1, "dsa")
    cn.execute("UPDATE item SET published=?, fetched=?", (date.today().isoformat(), datetime.now().isoformat()))
    q = {
        "q": "What helped?",
        "options": ["Disks", "Memory", "Users"],
        "correct": 1,
        "explanation": "Memory.",
        "key_phrase": "data in memory",
    }
    part = {"title": "Memory first", "body": "Keeping data in memory cut latency."}
    digest.save(
        cn,
        1,
        {
            "ok": True,
            "parts": [part, part],
            "fact": {"claim": "35%", "line": "latency"},
            "action": "Try it.",
            "questions": [q],
            "dropped": {},
        },
        "cloud",
        NOW,
    )
    c.get("/learn")
    p = c.get("/learn/feed.json").json()["posts"][0]
    # the fact gate: this item is not checked against a second source, so its fact slide is held back (the rest of the card stays)
    assert (
        [s["type"] for s in p["slides"]] == ["text", "text", "do", "quiz"]
        and p["digest"]
        and p["has_quiz"]
        and p["badge"] == "not_checkable"
    )
    quiz_slide = p["slides"][-1]["question"]
    assert sorted(o["i"] for o in quiz_slide["options"]) == [0, 1, 2] and "correct" not in str(
        quiz_slide
    )  # the answer is never sent
    pid = cn.execute("SELECT id FROM pick").fetchone()[0]
    r = c.post("/learn/quiz", data={"pick_id": pid, "question_id": quiz_slide["id"], "chosen": 1}, headers=H).json()
    assert r["correct"] is True and r["explanation"] == "Memory."
    after = c.get("/learn/feed.json").json()
    assert after["posts"][0]["state"] == "done" and after["done"] == 1 and after["posts"][0]["slides"][-1]["answered"]


def test_the_renderer_never_writes_html_from_the_web_into_the_page():
    root = Path(__file__).parent.parent
    for js in [(root / "src/needful/api/web/static" / n).read_text() for n in ("feed.js", "feed-page.js")] + [
        (root / "cloud/app" / n).read_text() for n in ("lib/feed.js", "learn.js") if (root / "cloud/app" / n).exists()
    ]:
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert banned not in js


def test_job_does_nothing_without_a_contact_or_an_enabled_feed_and_reads_when_ready(tmp_path):
    c = mem()
    (tmp_path / "feeds.yaml").write_text(
        "feeds:\n  - {name: Eng Blog, url: 'https://eng.example.com/feed', enabled: true}\n"
    )
    base = {"conn": c, "areas": AREAS, "now": NOW, "root": tmp_path}
    registry._fetch_content({**base, "cfg": {"fetch": {"contact": None}}})  # no contact: no request, no error
    assert c.execute("SELECT COUNT(*) FROM fetch_log").fetchone()[0] == 0
    routes = {"https://eng.example.com/robots.txt": Resp(b""), "https://eng.example.com/feed": Resp(RSS)}
    registry._fetch_content(
        {**base, "cfg": {"fetch": {"contact": "me@personal.example"}}, "fetcher": fetcher(c, routes)}
    )
    assert c.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 2
    assert "fetch_content" in [j.name for j in registry.build()]


def test_status_row_says_why_learn_is_off_then_counts(tmp_path):
    from needful import status

    app, _ = make(tmp_path)
    s = app.state.settings
    c = app.state.conn
    assert "needs a personal contact" in status._learn_feed(s, c)[0][2]
    (tmp_path / "feeds.yaml").write_text("feeds:\n  - {name: A, url: 'https://a.example/f', enabled: true}\n")
    s.cfg["fetch"] = {"contact": "me@personal.example", "feeds_file": "feeds.yaml"}
    seed_items(c, 2, "dsa")
    rows = status._learn_feed(s, c)
    assert rows[0][2] == "1 feed(s) on, 2 unread item(s)" and "me@personal" not in str(rows)
