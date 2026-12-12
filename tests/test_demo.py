import sqlite3
from datetime import date

from fastapi.testclient import TestClient

from needful import config, demo
from needful.api.main import create_app

TODAY = date(2026, 12, 11)


def test_demo_builds_a_full_made_up_profile_in_its_own_folder_and_every_page_renders(tmp_path, monkeypatch):
    for n in demo.SHIPPED:
        src = config.project_root() / n
        if src.exists():
            (tmp_path / n).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    home = demo.prepare(tmp_path, TODAY)
    assert home == tmp_path / "data-demo" and (home / "data" / "needful.db").exists()
    assert not (tmp_path / "data").exists()                                  # never touches the real data folder
    s = config.load(home)
    assert s.cfg["server"]["port"] == demo.PORT and not (s.cfg.get("cloud") or {}).get("url")
    app = create_app(s, now=lambda: __import__("datetime").datetime(2026, 12, 11, 10, 0))
    c = TestClient(app, base_url=f"http://127.0.0.1:{demo.PORT}")
    c.get("/")                                                                # Do
    for path in ("/", "/journal", "/week", "/learn", "/about", "/status", "/timeline"):
        r = c.get(path)
        assert r.status_code == 200, path
    for _ in range(3):                                                        # "load more" until every demo article is shown
        c.post("/learn/more", headers={"origin": f"http://127.0.0.1:{demo.PORT}"})
    feed = c.get("/learn/feed.json").json()["posts"]
    assert len(feed) == 6 and any(p["trust"]["claims"]["good"] for p in feed) and any(p["trust"]["claims"]["bad"] for p in feed)
    do = c.get("/").text
    assert "finish" not in do.lower() or "Finish setup" not in do
    db = sqlite3.connect(home / "data" / "needful.db")
    assert db.execute("SELECT COUNT(*) FROM journal").fetchone()[0] == 8


def test_demo_is_rebuilt_from_scratch_each_time(tmp_path):
    for n in demo.SHIPPED:
        src = config.project_root() / n
        if src.exists():
            (tmp_path / n).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    home = demo.prepare(tmp_path, TODAY)
    (home / "data" / "leftover.txt").write_text("x")
    demo.prepare(tmp_path, TODAY)
    assert not (home / "data" / "leftover.txt").exists()
