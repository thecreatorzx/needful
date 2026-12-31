"""M10 privacy ledger: one egress_log row per snapshot kind per push (counts, sizes, a hash: never content), the ledger page, the phone
snapshot, and the guarantee that no journal text and no URL path can appear in any ledger row or snapshot. Synthetic data only."""

import json
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from needful import config, db, privacy
from needful.api.main import create_app
from needful.sync import crypto, snapshots, worker
from test_sync_worker import NOW, PASS, FakeCloud, PickyCloud, _key, mem, run, secrets  # noqa: F401  (secrets: the autouse env fixture)

SECRET = "SECRET journal words about my day"
LEAK_PATH = "/private/path/leak-token-42"
LEAK_QUERY = "q=secret-query-9"


def rows(c):
    return [dict(r) for r in c.execute("SELECT * FROM egress_log ORDER BY id")]


def test_a_push_writes_one_row_per_kind_with_counts_only():
    cloud, c = FakeCloud(), mem()
    for d in ("2026-12-06", "2026-12-07"):
        c.execute("INSERT INTO journal(date, text, saved_at) VALUES (?, ?, ?)", (d, SECRET, d + "T20:00:00"))
    c.commit()
    st, _ = run(c, cloud)
    r = rows(c)
    purposes = [x["purpose"] for x in r]
    assert (
        purposes.count("snap-journal") == 1
        and "snap-do" in purposes
        and "snap-week" in purposes
        and len(set(purposes)) == len(purposes)
    )  # one per kind, no dates
    assert all(
        x["host"] == "w.example" and x["endpoint"] == "/v1/push" and x["model"] is None and x["item_ids"] is None
        for x in r
    )
    j = next(x for x in r if x["purpose"] == "snap-journal")
    assert json.loads(j["payload_json"]) == {"records": 2} and j["payload_json"] == '{"records": 2}'
    sent = [cloud.rows["snap-journal-2026-12-06"], cloud.rows["snap-journal-2026-12-07"]]
    assert j["payload_bytes"] == sum(len(json.dumps({k: v for k, v in s.items() if k != "seq"})) for s in sent)
    assert len(j["payload_sha256"]) == 64
    assert sum(json.loads(x["payload_json"])["records"] for x in r) == st["snapshots"]
    assert SECRET not in json.dumps(r) and "2026-12" not in json.dumps([x["purpose"] for x in r])


def test_command_results_are_logged_as_one_word_and_refused_records_are_not_counted():
    c = mem()
    privacy.record_push(
        c,
        "h.example",
        [
            {"id": "res-cmd-1", "kind": "result", "ct": "aa"},
            {"id": "res-cmd-2", "kind": "result", "ct": "bb"},
            {"id": "snap-timeline-2026-12-10", "kind": "snapshot", "ct": "cc"},
        ],
        NOW,
    )
    got = {x["purpose"]: json.loads(x["payload_json"])["records"] for x in rows(c)}
    assert got == {"result": 2, "snap-timeline": 1}
    cloud, c2 = PickyCloud(), mem()
    took = worker._push(
        cloud,
        _key(),
        c2,
        [("snap-do", "snapshot", {"a": 1}), ("snap-learn", "snapshot", {"big": "x" * 5000})],
        NOW,
        [],
        host="h.example",
    )
    assert took == 1 and [x["purpose"] for x in rows(c2)] == ["snap-do"]  # the refused one never left
    worker._push(
        cloud, _key(), c2, [("snap-do", "snapshot", {"a": 2})], NOW
    )  # no host given: nothing is logged (old callers)
    assert len(rows(c2)) == 1


def test_rows_older_than_90_days_are_pruned_when_writing():
    c = mem()
    for days, tag in ((100, "old"), (89, "keep")):
        c.execute(
            "INSERT INTO egress_log(ts, host, endpoint, purpose, payload_json) VALUES (?, 'h', '/v1/push', ?, '{\"records\": 1}')",
            ((NOW - timedelta(days=days)).isoformat(timespec="seconds"), tag),
        )
    privacy.record_push(c, "h", [{"id": "snap-do", "kind": "snapshot", "ct": "x"}], NOW)
    assert sorted(x["purpose"] for x in rows(c)) == ["keep", "snap-do"]


def seed_ledger(c):
    c.execute(
        "INSERT INTO egress_log(ts, host, endpoint, purpose, payload_json, payload_bytes) VALUES ('2026-12-15T10:00:00','w.example','/v1/push','snap-do','{\"records\": 1}', 2048)"
    )
    c.execute(
        "INSERT INTO egress_log(ts, host, endpoint, purpose, payload_json, payload_bytes) VALUES ('2026-12-15T10:05:00','w.example','/v1/push','snap-do','{\"records\": 1}', 1024)"
    )
    c.execute(
        "INSERT INTO egress_log(ts, host, endpoint, purpose, payload_json, payload_bytes) VALUES ('2026-12-08T10:00:00','w.example','/v1/push','snap-week','{\"records\": 1}', 512)"
    )
    for url in (
        f"https://Feeds.Example.org{LEAK_PATH}?{LEAK_QUERY}",
        f"https://feeds.example.org/other/{LEAK_PATH}",
        "https://blog.example.net/post/1",
        "not a url",
        "https://feeds.example.org/robots.txt",
    ):
        c.execute(
            "INSERT INTO fetch_log(ts, url, status, robots_ok, etag_hit) VALUES ('2026-12-15T09:00:00', ?, 200, 1, 0)",
            (url,),
        )
    c.execute(
        "INSERT INTO fetch_log(ts, url, status, robots_ok, etag_hit) VALUES ('2026-11-01T09:00:00', 'https://too-old.example/x', 200, 1, 0)"
    )
    c.commit()


def test_ledger_groups_by_day_host_and_purpose_and_never_keeps_a_path():
    c = mem()
    seed_ledger(c)
    led = privacy.ledger(c, date(2026, 12, 16))
    assert len(led["days"]) == 14 and led["days"][0]["date"] == "2026-12-16" and led["days"][-1]["date"] == "2026-12-03"
    d15 = next(d for d in led["days"] if d["date"] == "2026-12-15")
    assert d15["sent"] == [{"host": "w.example", "purpose": "snap-do", "count": 2, "kb": 3.0}]
    assert d15["fetched"] == [
        {"host": "feeds.example.org", "count": 3},
        {"host": "blog.example.net", "count": 1},
        {"host": "unknown", "count": 1},
    ]
    assert next(d for d in led["days"] if d["date"] == "2026-12-08")["sent"][0]["purpose"] == "snap-week"
    assert "too-old" not in json.dumps(led)  # outside the 14 days
    assert "What never leaves your laptop unencrypted: journals, tracker data, profile." in led["never"]
    assert (
        "private" not in json.dumps(led)
        and "secret-query" not in json.dumps(led)
        and "robots.txt" not in json.dumps(led)
    )


def test_phone_snapshot_is_seven_days_small_and_lags_the_newest_send_so_it_stays_stable():
    c = mem()
    seed_ledger(c)
    snap = privacy.snapshot(c, date(2026, 12, 16))
    assert [d["date"] for d in snap["days"]] == ["2026-12-15"]  # 12-08 is 8 days back; empty days are left out
    assert snap["days"][0]["sent"] == [
        {"host": "w.example", "purpose": "snap-do", "count": 1, "kb": 2.0}
    ]  # the 10:05 send (the newest) is left out
    assert len(json.dumps(snap)) < 5000
    assert privacy.snapshot(c, date(2026, 12, 16)) == snap


def test_nothing_personal_can_reach_a_ledger_row_or_a_snapshot():
    cloud, c = FakeCloud(), mem()
    c.execute("INSERT INTO journal(date, text, saved_at) VALUES ('2026-12-07', ?, '2026-12-07T20:00:00')", (SECRET,))
    c.execute(
        "INSERT INTO episode(date, start, end, minutes, area, activity, source, status) VALUES ('2026-12-07', NULL, NULL, 20, NULL, ?, 'journal', 'needs_review')",
        (SECRET,),
    )
    seed_ledger(c)
    for url in (f"https://feeds.example.org{LEAK_PATH}?{LEAK_QUERY}", "https://blog.example.net/post/1"):
        c.execute(
            "INSERT INTO fetch_log(ts, url, status, robots_ok, etag_hit) VALUES ('2026-12-07T09:00:00', ?, 200, 1, 0)",
            (url,),
        )
    c.commit()
    run(c, cloud)
    run(c, cloud, now=datetime(2026, 12, 8, 12, 5))  # a second push: the ledger now has rows to show
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    phone_copy = json.dumps(crypto.decrypt_record(key, cloud.rows["snap-privacy"]))
    everything = (
        json.dumps(rows(c))
        + json.dumps(privacy.ledger(c, date(2026, 12, 8)))
        + json.dumps(privacy.snapshot(c, date(2026, 12, 8)))
        + phone_copy
    )
    built = json.dumps(
        snapshots.build({"conn": c, "cfg": {"do": {}}, "areas": {}, "now": NOW, "hour": 4})["snap-privacy"]
    )
    assert (
        "feeds.example.org" in phone_copy and "w.example" in phone_copy
    )  # the rows are really there; only hosts, never paths
    for text in (SECRET, "journal words", LEAK_PATH, "leak-token", LEAK_QUERY, "secret-query", "/private", "/post/1"):
        assert text not in everything + built, text
    assert all(x["payload_json"].startswith('{"records": ') and x["payload_json"].endswith("}") for x in rows(c))


def test_second_push_with_nothing_changed_sends_nothing_even_with_the_privacy_snapshot():
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    assert run(c, cloud)[0]["snapshots"] == 0


def test_laptop_page_shows_hosts_and_counts_and_no_path(tmp_path):
    s = config.load()
    s.root = tmp_path
    conn = db.connect(":memory:")
    app = create_app(s, conn=conn, now=lambda: datetime(2026, 12, 16, 10, 0))
    seed_ledger(app.state.conn)
    page = TestClient(app, base_url="http://127.0.0.1:8765").get("/privacy").text
    assert "Privacy ledger" in page and "w.example" in page and "snap-do" in page and "feeds.example.org" in page
    assert (
        "What never leaves your laptop unencrypted" in page and "leak-token" not in page and "secret-query" not in page
    )
    assert "Privacy ledger" in TestClient(app, base_url="http://127.0.0.1:8765").get("/status").text
