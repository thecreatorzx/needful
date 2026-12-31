"""M10 My model: the quotas (validated, stored in profile_value), the learned-preference summary, the reset, the laptop page, the phone
commands and the snapshot. Synthetic data only."""

import json
from datetime import datetime

from fastapi.testclient import TestClient

from needful import config, db, mymodel, profile
from needful.api.main import create_app
from needful.sync import commands, snapshots

NOW = datetime(2026, 12, 16, 10, 0)
H = {"origin": "http://127.0.0.1:8765"}


def make(tmp_path):
    s = config.load()
    s.root = tmp_path
    app = create_app(s, conn=db.connect(":memory:"), now=lambda: NOW)
    return app, TestClient(app, base_url="http://127.0.0.1:8765")


def bandit(conn, kind, key, alpha, beta):
    conn.execute(
        "INSERT INTO learn_bandit(kind, key, alpha, beta, updated_at) VALUES (?,?,?,?,'2026-12-16')",
        (kind, key, alpha, beta),
    )


def test_quota_defaults_and_validation(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    assert mymodel.quotas(con) == {1: 4, 2: 3, 3: 3}
    good = [(4, 3, 3), (0, 4, 2), (10, 2, 2), (3, 3, 0 + 2), (6, 0, 8)]
    bad = [
        (4, 3, 1),
        (0, 0, 5),
        (5, 5, 5),
        (11, 1, 2),
        (-1, 5, 3),
        (4, 3, 8),
        (2, 2, 1),
        (True, 3, 3),
        (4.0, 3, 3),
        ("4", 3, 3),
        (None, 3, 3),
        (4, 3, False),
    ]
    for q in good:
        assert mymodel.check_quotas(*q), q
    for q in bad:
        assert not mymodel.check_quotas(*q), q
        assert mymodel.set_quotas(con, *q) == "bad_quotas"
    assert mymodel.quotas(con) == {1: 4, 2: 3, 3: 3}  # nothing was stored by a refused save
    assert mymodel.set_quotas(con, 5, 2, 4) == "ok" and mymodel.quotas(con) == {1: 5, 2: 2, 3: 4}
    assert [profile.store.get_value(con, f"learn.quota.{i}") for i in (1, 2, 3)] == ["5", "2", "4"]
    assert mymodel.set_quotas(con, 0, 4, 2) == "ok" and mymodel.quotas(con)[1] == 0  # zero is a real value, not "unset"


def test_learned_preferences_top_and_bottom_with_plain_words(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    for i, (a, b) in enumerate(
        [(9, 2), (8, 3), (2, 9), (5, 6), (2.5, 2.5), (7, 2), (3, 8), (2, 9)]
    ):  # alpha+beta-4: 7, 7, 7, 7, 1, 5, 7, 7
        bandit(con, "source", f"Source {i}", a, b)
    bandit(con, "area", "dsa", 6, 3)
    bandit(con, "area", "gym", 2, 5)
    bandit(con, "area", "gone_area", 4, 4)
    con.commit()
    m = mymodel.summary(
        con, {"tiers": {"primary": ["a.org"]}, "do": {"min_minutes": 10, "flag": True}}, profile.store.areas(con)
    )
    names = lambda g: [x["name"] for x in g]  # noqa: E731
    assert names(m["sources"]["help"]) == ["Source 0", "Source 5", "Source 1"]
    assert "Source 4" not in names(m["sources"]["help"]) + names(m["sources"]["not"])  # count 1: too few answers
    assert sorted(names(m["sources"]["not"])) == ["Source 2", "Source 3", "Source 6", "Source 7"]
    assert not set(names(m["sources"]["help"])) & set(names(m["sources"]["not"]))
    assert all(x["words"] == "tends to help" for x in m["sources"]["help"]) and all(
        x["words"] == "tends not to" for x in m["sources"]["not"]
    )
    top = m["sources"]["help"][0]
    assert top["mean"] == round(9 / 11, 2) and top["count"] == 7
    A = profile.store.areas(con)
    assert names(m["areas"]["help"]) == [(A.get("dsa") or {}).get("label", "dsa")] and names(m["areas"]["not"]) == [
        (A.get("gym") or {}).get("label", "gym")
    ]  # "gone_area" is 50/50: in neither list
    assert m["tiers"]["primary"] == ["a.org"] and m["tiers"]["established"] == [] and m["do"] == {"min_minutes": 10}
    assert [q["value"] for q in m["quotas"]] == [4, 3, 3] and m["learned_rows"] == 11


def test_only_five_each_way_and_a_small_list_never_repeats_an_entry(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    for i in range(14):
        bandit(con, "source", f"S{i:02d}", 8 - (i % 7) * 0.9 if i < 7 else 2 + (i % 7) * 0.2, 2 + (i % 5))
    con.commit()
    m = mymodel.summary(con, {}, {})
    assert len(m["sources"]["help"]) <= 5 and len(m["sources"]["not"]) <= 5
    assert not {x["name"] for x in m["sources"]["help"]} & {x["name"] for x in m["sources"]["not"]}


def test_reset_deletes_every_learned_row(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    bandit(con, "source", "A", 5, 3)
    bandit(con, "area", "dsa", 5, 3)
    con.commit()
    assert mymodel.reset_learned(con) == 2 and con.execute("SELECT COUNT(*) FROM learn_bandit").fetchone()[0] == 0
    assert mymodel.reset_learned(con) == 0  # a second reset is harmless


def test_laptop_page_quota_form_and_reset_checkbox(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    bandit(con, "source", "Src A", 9, 2)
    con.commit()
    page = c.get("/model").text
    assert (
        "Learn settings" in page
        and "tends to help" in page
        and "Src A" in page
        and 'name="q3"' in page
        and "min_minutes" in page
        and "rbi.org.in" in page
    )
    go = lambda path, data, hdr=H: c.post(path, data=data, headers=hdr, follow_redirects=False)  # noqa: E731
    assert go("/model/quotas", {"q1": "5", "q2": "3", "q3": "3"}, {}).status_code == 403  # the Origin guard
    assert go("/model/quotas", {"q1": "5", "q2": "3", "q3": "3"}).headers[
        "location"
    ] == "/model?msg=saved" and mymodel.quotas(con) == {1: 5, 2: 3, 3: 3}
    for bad in (
        {"q1": "5", "q2": "3", "q3": "1"},
        {"q1": "x", "q2": "3", "q3": "3"},
        {"q1": "-1", "q2": "5", "q3": "3"},
        {"q1": "5", "q2": "3"},
        {"q1": "5", "q2": "3", "q3": "100"},
        {"q1": "5.5", "q2": "3", "q3": "3"},
    ):
        assert go("/model/quotas", bad).headers["location"] == "/model?msg=bad", bad
    assert mymodel.quotas(con) == {1: 5, 2: 3, 3: 3}
    assert "Not saved" in c.get("/model?msg=bad").text
    assert (
        go("/model/reset", {}).headers["location"] == "/model?msg=noconfirm"
        and con.execute("SELECT COUNT(*) FROM learn_bandit").fetchone()[0] == 1
    )  # no tick: nothing reset
    assert go("/model/reset", {"confirm": "on"}).headers["location"] == "/model?msg=noconfirm"
    assert (
        go("/model/reset", {"confirm": "yes"}).headers["location"] == "/model?msg=reset"
        and con.execute("SELECT COUNT(*) FROM learn_bandit").fetchone()[0] == 0
    )
    assert c.post("/model/reset", data={"confirm": "yes"}).status_code == 403
    assert "Learn settings" in c.get("/week").text and "Learn settings" in c.get("/status").text


def test_phone_commands_validate_and_apply(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    bandit(con, "source", "A", 5, 3)
    con.commit()
    ctx = {"cfg": {}, "now": NOW, "actions": app.state.actions()}
    run = lambda t, a: commands.run(ctx, {"type": t, "args": a})  # noqa: E731
    for bad in (
        {},
        {"q1": 4, "q2": 3},
        {"q1": True, "q2": 3, "q3": 3},
        {"q1": "4", "q2": 3, "q3": 3},
        {"q1": 4.0, "q2": 3, "q3": 3},
        {"q1": 4, "q2": 3, "q3": 3, "extra": 1},
    ):
        assert run("model.quotas", bad) == ("rejected", "bad_args"), bad
    for out_of_range in (
        {"q1": 4, "q2": 3, "q3": 1},
        {"q1": 11, "q2": 1, "q3": 2},
        {"q1": 1, "q2": 1, "q3": 2},
        {"q1": 9, "q2": 9, "q3": 9},
    ):
        assert run("model.quotas", out_of_range) == ("rejected", "bad_quotas"), out_of_range
    assert mymodel.quotas(con) == {1: 4, 2: 3, 3: 3}
    assert run("model.quotas", {"q1": 6, "q2": 2, "q3": 3}) == ("done", "ok") and mymodel.quotas(con) == {
        1: 6,
        2: 2,
        3: 3,
    }
    assert (
        run("model.reset", {"x": 1}) == ("rejected", "bad_args")
        and con.execute("SELECT COUNT(*) FROM learn_bandit").fetchone()[0] == 1
    )
    assert (
        run("model.reset", {}) == ("done", "ok") and con.execute("SELECT COUNT(*) FROM learn_bandit").fetchone()[0] == 0
    )
    assert run("model.reset", {}) == ("done", "ok")  # repeatable
    assert {"model.quotas", "model.reset"} <= set(commands.ALLOWED)


def test_snapshot_carries_the_summary_and_stays_small(tmp_path):
    app, c = make(tmp_path)
    con = app.state.conn
    for i in range(60):
        bandit(con, "source", f"Source {i}", 2 + i % 9, 2 + i % 4)
    con.commit()
    cfg = config.load().cfg
    snap = snapshots.build({"conn": con, "cfg": cfg, "areas": profile.store.areas(con), "now": NOW, "hour": 4})[
        "snap-model"
    ]
    assert {"quotas", "limits", "sources", "areas", "learned_rows", "tiers", "do"} <= set(snap) and snap[
        "learned_rows"
    ] == 60
    assert (
        len(json.dumps(snap)) < 20_000
        and len(snap["sources"]["help"]) <= 5
        and snap["tiers"]["primary"] == cfg["tiers"]["primary"]
        and snap["do"]["max_actions"] == 3
    )
