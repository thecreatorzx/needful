import logging

import pytest
from fastapi.testclient import TestClient

from needful import config, db, logs, profile
from needful.api.main import create_app

H = {"origin": "http://127.0.0.1:8765"}
SECRET = "SECRET journal words"
PAGES = ["/", "/journal", "/timeline", "/week", "/status", "/setup", "/about"] + [
    f"/setup?step={n}" for n in range(1, 7)
]
PROFILE_TABLES = {"profile_area", "profile_value", "profile_anchor", "profile_topic", "profile_meta"}


def make(tmp_path, seed=None):
    s = config.load()
    s.root = tmp_path
    if seed is not None:
        s.areas = seed
    app = create_app(s, conn=db.connect(":memory:"))
    return app, TestClient(app, base_url="http://127.0.0.1:8765")


def counts(conn):
    return {
        t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    }


def test_empty_profile_renders_every_page(tmp_path):
    app, c = make(tmp_path, seed={})  # no starting list at all: only the built-in catch-all exists
    for p in PAGES:
        r = c.get(p, follow_redirects=True)
        assert r.status_code == 200, p
    assert "Finish setup" in c.get("/").text
    assert "Do</a>" in c.get("/").text


def test_wizard_writes_only_to_profile_tables_and_resumes(tmp_path):
    app, c = make(tmp_path)
    before = counts(app.state.conn)
    assert profile.onboarding.state(app.state.conn) == ("not_started", 1)
    r = c.post(
        "/setup",
        data={"step": "1", "act": "save", "new_areas": "Piano\nGarden", "chip_area": "Reading"},
        headers=H,
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/setup?step=2"
    labels = {a["label"] for a in profile.store.areas(app.state.conn).values()}
    assert {"Piano", "Garden", "Reading"} <= labels
    assert profile.onboarding.state(app.state.conn) == ("step", 2)
    # "closing the app": a fresh GET with no step resumes at step 2
    assert "Step 2 of 6" in c.get("/setup").text
    after = counts(app.state.conn)
    changed = {t for t in after if after[t] != before[t]}
    assert changed <= PROFILE_TABLES, changed


def test_target_and_anchor_unlock_do_and_skip_leaves_fields_empty(tmp_path):
    app, c = make(tmp_path)
    conn = app.state.conn
    assert [m[2] for m in profile.onboarding.missing(conn)] == [2, 3]
    c.post("/setup", data={"step": "2", "act": "skip"}, headers=H)
    assert profile.store.values(conn) == {}  # skipping invents nothing
    c.post(
        "/setup",
        data={"step": "2", "act": "save", "hours_dsa": "5", "class_dsa": "invest", "short_run_dsa": "keeps me sharp"},
        headers=H,
    )
    c.post(
        "/setup",
        data={
            "step": "3",
            "act": "save",
            "chip_anchor": "lunch",
            "new_name_0": "evening",
            "new_time_0": "20:30",
            "quiet_start": "23:00",
            "quiet_end": "06:30",
        },
        headers=H,
    )
    v = profile.store.values(conn)
    assert v["area.dsa.weekly_hours"] == "5" and v["area.dsa.class"] == "invest" and v["routine.quiet_start"] == "23:00"
    assert profile.store.areas(conn)["dsa"]["weekly_hours_target"] == 5
    # lunch has no time yet, evening has: that is enough for Do
    assert profile.onboarding.missing(conn) == [] and profile.onboarding.ready(conn)
    assert "Finish setup" not in c.get("/").text.split("<main", 1)[1]  # the card is gone (the banner is outside <main>)
    assert "Finish setup" in c.get("/").text  # banner stays until the last step is done


def test_finishing_the_last_step_hides_the_banner_and_about_reruns_a_step(tmp_path):
    app, c = make(tmp_path)
    for n in range(1, 7):
        c.post("/setup", data={"step": str(n), "act": "skip"}, headers=H)
    assert profile.onboarding.state(app.state.conn)[0] == "done"
    assert "Finish setup" not in c.get("/").text
    assert c.get("/setup", follow_redirects=False).headers["location"] == "/about"
    r = c.post(
        "/setup",
        data={"step": "5", "act": "save", "goal": "ship it", "from_about": "1"},
        headers=H,
        follow_redirects=False,
    )
    assert r.headers["location"] == "/about" and "ship it" in c.get("/about").text
    assert profile.onboarding.state(app.state.conn)[0] == "done"


def test_bad_input_is_ignored_not_stored(tmp_path):
    app, c = make(tmp_path)
    assert c.post("/setup", data={"step": "9", "act": "save"}, headers=H).status_code == 400
    c.post("/setup", data={"step": "2", "act": "save", "hours_dsa": "-3", "class_dsa": "bogus"}, headers=H)
    c.post("/setup", data={"step": "3", "act": "save", "new_name_0": "x", "new_time_0": "25:99"}, headers=H)
    v = profile.store.values(app.state.conn)
    assert "area.dsa.weekly_hours" not in v and "area.dsa.class" not in v
    assert profile.store.anchors(app.state.conn)[0]["time"] == ""
    assert c.post("/setup", data={"step": "1", "act": "save"}).status_code == 403  # Origin guard


def test_app_class_is_the_users_own_choice_and_needs_a_week_of_data(tmp_path):
    app, c = make(tmp_path)
    conn = app.state.conn
    assert profile.onboarding.top_apps(conn) == []
    for d in range(1, 8):
        conn.execute(
            "INSERT INTO tracker_block(date, start, end, minutes, device, app) VALUES (?,?,?,?,?,?)",
            (f"2026-12-0{d}", f"2026-12-0{d}T10:00", f"2026-12-0{d}T10:30", 30, "laptop", "reels"),
        )
    assert profile.onboarding.top_apps(conn)[0]["minutes"] == 210
    assert c.post(
        "/about/appclass", data={"device": "laptop", "app": "reels", "cls": "drain"}, headers=H
    ).status_code in (200, 303)
    assert profile.store.values(conn)["appclass.laptop.reels"] == "drain"
    assert (
        c.post("/about/appclass", data={"device": "laptop", "app": "reels", "cls": "nope"}, headers=H).status_code
        == 400
    )


@pytest.fixture
def logfile(tmp_path):
    path = logs.setup(tmp_path)
    yield path
    for n in logs.NAMES:
        lg = logging.getLogger(n)
        for h in list(lg.handlers):
            h.close()
        lg.handlers = []
        lg.propagate = True


def test_no_profile_text_in_logs_or_debug_report(tmp_path, logfile):
    import sys

    sys.path.insert(0, str(config.project_root() / "scripts"))
    import debug_report

    app, c = make(tmp_path)
    c.post("/setup", data={"step": "1", "act": "save", "new_areas": SECRET}, headers=H)
    c.post("/setup", data={"step": "5", "act": "save", "goal": SECRET}, headers=H)
    c.post("/setup", data={"step": "4", "act": "save", "topics": SECRET, "region": SECRET}, headers=H)
    for h in logging.getLogger("needful").handlers:
        h.flush()
    assert SECRET not in logfile.read_text(encoding="utf-8")
    s = config.load()
    s.root = tmp_path
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(s.db_path)
    db.migrate(conn)
    profile.store.add_area(conn, SECRET)
    profile.store.set_value(conn, "goal.sentence", SECRET)
    conn.commit()
    conn.close()
    assert SECRET not in debug_report.build(s)
