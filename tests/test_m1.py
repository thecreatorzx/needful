import pytest
from fastapi.testclient import TestClient

from needful import config, db
from needful.api.main import create_app
from needful.llm import FakeLLM


@pytest.fixture()
def client(tmp_path):
    s = config.load()
    s.root = tmp_path  # db goes to tmp
    app = create_app(s, conn=db.connect(":memory:"))
    return TestClient(app, base_url="http://127.0.0.1:8765")


def test_migrate_from_empty_creates_all_tables():
    conn = db.connect(":memory:")
    db.migrate(conn)
    db.migrate(conn)  # idempotent
    names = set(db.tables(conn))
    for t in [
        "journal",
        "day",
        "tracker_block",
        "episode",
        "need",
        "item",
        "validation",
        "batch",
        "triage",
        "pick",
        "outcome",
        "bandit",
        "egress_log",
        "fetch_log",
        "job_state",
        "weekly_rating",
    ]:
        assert t in names


def test_today_page_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "<h1>Do</h1>" in r.text


def test_bad_host_rejected(client):
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_post_needs_local_origin(client):
    assert client.post("/health").status_code == 403
    assert client.post("/health", headers={"origin": "http://evil.example"}).status_code == 403
    # allowed origin passes the guard (route is GET-only, so 405 not 403)
    assert client.post("/health", headers={"origin": "http://127.0.0.1:8765"}).status_code == 405


def test_docs_routes_off(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_server_host_must_be_loopback(tmp_path):
    (tmp_path / "areas.yaml").write_text("areas: {}")
    (tmp_path / "config.yaml").write_text("server: {host: 0.0.0.0, port: 1}")
    with pytest.raises(ValueError):
        config.load(tmp_path)


def test_fake_llm_default_and_missing(tmp_path):
    f = FakeLLM(tmp_path, defaults={"x": {"a": 1}})
    assert f.chat_json("s", "u", {}, "x") == {"a": 1}
    with pytest.raises(KeyError):
        f.chat_json("s", "u", {}, "y")
