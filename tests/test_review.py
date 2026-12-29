"""M10 review queue: the list, confirm / assign / reject, the laptop page, the phone commands and the snapshot. Synthetic data only."""

import json
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from needful import config, db, profile, review
from needful.api.main import create_app
from needful.needs import calc
from needful.sync import commands, snapshots

TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 10, 0)
H = {"origin": "http://127.0.0.1:8765"}


def ep(conn, d, area=None, status="needs_review", activity="Study graphs", minutes=30, start=None):
    return conn.execute(
        "INSERT INTO episode(date, start, end, minutes, area, activity, source, status) VALUES (?,?,?,?,?,?,?,?)",
        (d, start, None, minutes, area, activity, "journal", status),
    ).lastrowid


def make(tmp_path):
    s = config.load()
    s.root = tmp_path
    app = create_app(s, conn=db.connect(":memory:"), now=lambda: NOW)
    areas = [k for k in profile.store.areas(app.state.conn) if k != "other"]
    return app, TestClient(app, base_url="http://127.0.0.1:8765"), areas


def test_queue_lists_the_last_14_days_with_reasons_and_scrubbed_text(tmp_path):
    app, c, areas = make(tmp_path)
    con = app.state.conn
    a = areas[0]
    old = ep(con, "2026-12-01")  # 15 days back: out
    edge = ep(con, "2026-12-02", a)  # exactly 14 days back: in
    none_ = ep(con, "2026-12-15", None, activity="Watched pornhub.com for an hour")
    ep(con, "2026-12-15", a, status="confirmed")
    ep(con, "2026-12-14", a, status="rejected")
    con.commit()
    q = review.queue(con, TODAY, profile.store.areas(con))
    assert [e["id"] for e in q] == [none_, edge] and old not in [e["id"] for e in q]
    assert (
        q[0]["reason"] == "no area"
        and q[0]["area_label"] is None
        and "pornhub" not in q[0]["activity"]
        and "hidden site" in q[0]["activity"]
    )
    assert q[1]["reason"] == "area unsure" and q[1]["area_label"] == profile.store.areas(con)[a]["label"]
    assert len(review.queue(con, TODAY, {}, limit=1)) == 1


def test_confirm_assign_reject_rules(tmp_path):
    app, c, areas = make(tmp_path)
    con, A = app.state.conn, profile.store.areas(app.state.conn)
    a, b = areas[0], areas[1]
    jid = con.execute("INSERT INTO journal(date, text, saved_at) VALUES ('2026-12-15', 'x', '2026-12-15')").lastrowid
    con.execute("INSERT INTO day(date, journal_id, mood) VALUES ('2026-12-15', ?, 4)", (jid,))
    noarea, sure = ep(con, "2026-12-15"), ep(con, "2026-12-15", a)
    con.commit()
    assert review.confirm(con, noarea, A) == "no_area"  # only when an area is set
    assert review.confirm(con, sure, A) == "ok" and con.execute(
        "SELECT status, area FROM episode WHERE id=?", (sure,)
    ).fetchone()[:] == ("confirmed", a)
    assert review.confirm(con, sure, A) == "not_needs_review" and review.confirm(con, 9999, A) == "unknown_id"
    assert review.assign(con, noarea, "nope", A) == "bad_area"
    before = calc.compute(con, TODAY, A, config.load().cfg)["rows"][b]["actual"]
    assert review.assign(con, noarea, b, A) == "ok"
    assert calc.compute(con, TODAY, A, config.load().cfg)["rows"][b]["actual"] - before == 30
    unsure = ep(con, "2026-12-15", a)
    con.commit()
    assert (
        review.assign(con, unsure, b, A) == "ok"
        and con.execute("SELECT area FROM episode WHERE id=?", (unsure,)).fetchone()[0] == b
    )  # an unsure area can be changed
    gone = ep(con, "2026-12-15", a)
    con.commit()
    assert (
        review.reject(con, gone) == "ok"
        and con.execute("SELECT status FROM episode WHERE id=?", (gone,)).fetchone()[0] == "rejected"
    )
    assert review.reject(con, gone) == "not_needs_review" and review.assign(con, gone, a, A) == "not_needs_review"
    assert "rejected" not in calc.COUNTED  # never counted
    archived = ep(con, "2026-12-15", "no_such_area")
    con.commit()
    assert review.confirm(con, archived, A) == "bad_area"


def test_laptop_page_and_post_routes(tmp_path):
    app, c, areas = make(tmp_path)
    con = app.state.conn
    a, b = areas[0], areas[1]
    e1, e2, e3 = ep(con, "2026-12-15", a), ep(con, "2026-12-15"), ep(con, "2026-12-14", a)
    con.commit()
    page = c.get("/review").text
    assert (
        "Review queue" in page
        and "Study graphs" in page
        and "Unsure" not in page
        and f'value="{e1}"' in page
        and "Confirm" in page
    )
    assert c.post("/review/confirm", data={"episode_id": e1}).status_code == 403  # the Origin guard
    r = c.post("/review/confirm", data={"episode_id": e1}, headers=H, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/review?msg=done"
    assert (
        c.post("/review/confirm", data={"episode_id": e2}, headers=H, follow_redirects=False).headers["location"]
        == "/review?msg=failed"
    )  # no area
    assert (
        c.post("/review/reject", data={"episode_id": e3}, headers=H, follow_redirects=False).headers["location"]
        == "/review?msg=done"
    )
    r = c.post(
        "/review/assign", data={"episode_id": e2, "area": b, "back": "review"}, headers=H, follow_redirects=False
    )
    assert r.headers["location"] == "/review?msg=done"
    assert [r[0] for r in con.execute("SELECT status FROM episode WHERE id IN (?,?,?) ORDER BY id", (e1, e2, e3))] == [
        "confirmed",
        "confirmed",
        "rejected",
    ]
    assert "Nothing to review" in c.get("/review").text and "Saved." in c.get("/review?msg=done").text
    # the old route still works and still goes to Week; "back" accepts only the fixed word
    e4 = ep(con, "2026-12-15")
    con.commit()
    assert (
        c.post(
            "/review/assign",
            data={"episode_id": e4, "area": b, "back": "https://evil.example"},
            headers=H,
            follow_redirects=False,
        ).headers["location"]
        == "/week"
    )
    assert (
        c.post("/review/assign", data={"episode_id": 9999, "area": b}, headers=H, follow_redirects=False).headers[
            "location"
        ]
        == "/week?msg=assign_failed"
    )
    assert "Review queue" in c.get("/week").text and "Review queue" in c.get("/status").text  # linked from both


def test_phone_commands_validate_and_call_the_same_actions(tmp_path):
    app, c, areas = make(tmp_path)
    con = app.state.conn
    sure, bare = ep(con, "2026-12-15", areas[0]), ep(con, "2026-12-15")
    con.commit()
    ctx = {"cfg": {}, "now": NOW, "actions": app.state.actions()}
    run = lambda t, args: commands.run(ctx, {"type": t, "args": args})  # noqa: E731
    for t in ("episode.confirm", "episode.reject"):
        for bad in ({}, {"episode_id": True}, {"episode_id": "7"}, {"episode_id": 1.0}, {"episode_id": None}):
            assert run(t, bad) == ("rejected", "bad_args"), (t, bad)
    assert run("episode.confirm", {"episode_id": bare}) == ("rejected", "no_area")
    assert run("episode.confirm", {"episode_id": sure}) == ("done", "ok")
    assert run("episode.confirm", {"episode_id": sure}) == ("done", "not_needs_review") and run(
        "episode.reject", {"episode_id": 9999}
    ) == ("done", "unknown_id")
    assert run("episode.reject", {"episode_id": bare}) == ("done", "ok")
    assert con.execute("SELECT status FROM episode WHERE id=?", (bare,)).fetchone()[0] == "rejected"
    again = ep(con, "2026-12-15", areas[0])
    con.commit()
    assert run("episode.assign", {"episode_id": again, "area": areas[1]}) == (
        "done",
        "ok",
    )  # the old command also changes an unsure area now
    assert {"episode.confirm", "episode.reject"} <= set(commands.ALLOWED)


def test_snapshot_is_small_json_with_at_most_30_items(tmp_path):
    app, c, areas = make(tmp_path)
    con = app.state.conn
    for i in range(40):
        ep(con, "2026-12-15", areas[0] if i % 2 else None, activity="x" * 400)
    con.commit()
    snap = snapshots.build(
        {"conn": con, "cfg": config.load().cfg, "areas": profile.store.areas(con), "now": NOW, "hour": 4}
    )["snap-review"]
    assert snap["total"] == 40 and len(snap["items"]) == 30 and len(snap["items"][0]["activity"]) <= review.TEXT_MAX
    assert len(json.dumps(snap)) < 30_000 and {
        "id",
        "date",
        "start",
        "end",
        "minutes",
        "activity",
        "area",
        "area_label",
        "reason",
    } == set(snap["items"][0])
    assert [a["id"] for a in snap["areas"]] == list(profile.store.areas(con))


def test_a_command_from_the_phone_goes_through_the_worker_and_the_next_snapshot_drops_the_item(tmp_path, monkeypatch):
    from needful.sync import crypto, worker
    from test_sync_worker import PASS, FakeCloud

    monkeypatch.setenv("NEEDFUL_CLOUD_TOKEN", "owner-token")
    monkeypatch.setenv("NEEDFUL_SYNC_PASSPHRASE", PASS)
    worker._KEYS.clear()
    app, c, areas = make(tmp_path)
    con = app.state.conn
    sure, bare = ep(con, "2026-12-15", areas[0]), ep(con, "2026-12-15")
    con.commit()
    cloud = FakeCloud()
    ctx = {
        "conn": con,
        "cfg": {**config.load().cfg, "cloud": {"url": "https://w.example"}},
        "areas": profile.store.areas(con),
        "now": NOW,
        "hour": 4,
        "cloud": cloud,
        "root": None,
        "actions": app.state.actions(),
    }
    worker.run(ctx)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    assert len(crypto.decrypt_record(key, cloud.rows["snap-review"])["items"]) == 2
    cloud.phone_send(key, "cmd-1", {"type": "episode.confirm", "args": {"episode_id": sure}})
    cloud.phone_send(key, "cmd-2", {"type": "episode.reject", "args": {"episode_id": bare}}, t=2)
    ctx["now"] = NOW + timedelta(minutes=5)
    assert worker.run(ctx)["commands"] == 2
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-1"]) == {
        "status": "done",
        "code": "ok",
        "at": "2026-12-16T10:05:00",
    }
    assert crypto.decrypt_record(key, cloud.rows["snap-review"])["items"] == []
    assert [r[0] for r in con.execute("SELECT status FROM episode ORDER BY id")] == ["confirmed", "rejected"]
