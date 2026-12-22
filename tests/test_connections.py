import json
import os
import subprocess
from datetime import datetime, timedelta

from needful import connections, db

NOW = datetime(2026, 12, 16, 21, 0)


def _conn():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def _ts(phone_online=True, state="Running", self_online=True):
    body = {"BackendState": state, "Self": {"Online": self_online, "OS": "windows"},
            "Peer": {"k1": {"OS": "android", "Online": phone_online, "LastSeen": "2026-12-16T12:00:00Z"}}}

    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, json.dumps(body), "")
    return run


def _cfg(tmp_path, with_file=True, age_h=1.0):
    d = tmp_path / "sync" / "phone" / "id1"
    d.mkdir(parents=True)
    f = d / "test.db"
    f.write_bytes(b"x")
    t = (NOW - timedelta(hours=age_h)).timestamp()
    os.utime(f, (t, t))
    return {"android": {"sync_dir": str(tmp_path / "sync")}, "cloud": {"url": "https://x.example"}}


def _by(links):
    return {l["id"]: l for l in links}


def _sync_ok(c, minutes_ago=1, error=None):
    c.execute("INSERT INTO job_state(name, last_success, last_error) VALUES ('sync_cloud', ?, ?)",
              ((NOW - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds"), error))
    c.commit()


def test_everything_fine_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: "tailscale")
    c = _conn()
    _sync_ok(c)
    cfg = _cfg(tmp_path)
    links = connections.collect(cfg, c, NOW, fresh=True, run=_ts(), syncthing=lambda u: True)
    assert {l["state"] for l in links} == {"ok"} and connections.where(links) == "All connections look fine."


def test_tailscale_off_on_the_phone_is_named_with_its_fix(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: "tailscale")
    c = _conn()
    _sync_ok(c)
    cfg = _cfg(tmp_path, age_h=120)
    links = connections.collect(cfg, c, NOW, fresh=True, run=_ts(phone_online=False), syncthing=lambda u: True)
    b = _by(links)
    assert b["tailscale_phone"]["state"] == "bad" and "OFF" in b["tailscale_phone"]["text"]
    assert b["phone_file"]["state"] == "bad"
    assert connections.where(links).startswith("Tailscale on the phone")


def test_syncthing_not_running_and_laptop_sync_failure_are_separate_findings(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: "tailscale")
    c = _conn()
    _sync_ok(c, minutes_ago=3, error="CloudError <- HTTPError(code=400)")
    cfg = _cfg(tmp_path)
    links = connections.collect(cfg, c, NOW, fresh=True, run=_ts(), syncthing=lambda u: False)
    b = _by(links)
    assert b["syncthing_laptop"]["state"] == "bad" and b["laptop_cloud"]["state"] == "bad"
    assert connections.where(links).startswith("Laptop to cloud")   # the data path order: cloud first


def test_refused_snapshot_is_shown_and_a_new_phone_file_asks_for_import(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: "tailscale")
    c = _conn()
    _sync_ok(c)
    c.execute("INSERT INTO app_kv(name, value) VALUES ('last_push_refused', 'snap-learn')")
    c.execute("INSERT INTO sync_cursor(name, cursor) VALUES ('aw_sync_seen_mtime', 1)")
    c.commit()
    links = connections.collect(_cfg(tmp_path), c, NOW, fresh=True, run=_ts(), syncthing=lambda u: True)
    b = _by(links)
    assert b["laptop_cloud"]["state"] == "warn" and "snap-learn" in b["laptop_cloud"]["text"]
    assert b["phone_file"]["state"] == "warn" and "Sync now" in b["phone_file"]["fix"]


def test_no_tailscale_command_and_a_stale_cloud_sync_never_raise(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: None)
    monkeypatch.setattr("pathlib.Path.is_file", lambda self: False)
    c = _conn()
    _sync_ok(c, minutes_ago=45)
    links = connections.collect({"android": {}, "cloud": {"url": "https://x.example"}}, c, NOW, fresh=True)
    b = _by(links)
    assert b["tailscale_laptop"]["state"] == "unknown" and b["laptop_cloud"]["state"] == "warn"
    assert all(r[0] in ("PASS", "WARN", "FAIL", "INFO") for r in connections.rows(links))


def test_no_secret_or_path_text_in_the_log_lines(tmp_path, monkeypatch):
    from needful import claude_log
    monkeypatch.setattr("shutil.which", lambda n: "tailscale")
    claude_log.configure(tmp_path)
    try:
        c = _conn()
        links = connections.collect(_cfg(tmp_path, age_h=100), c, NOW, fresh=True, run=_ts(phone_online=False), syncthing=lambda u: False)
        connections.log_problems(links)
        text = (tmp_path / "data" / "claude_logs.txt").read_text()
    finally:
        claude_log.configure(None)
    assert "app.link name=tailscale_phone state=bad" in text and str(tmp_path) not in text


def test_unreadable_tailscale_is_unknown_not_off_and_a_snapshot_ignores_the_previous_runs_error(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda n: "tailscale")

    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 4)
    c = _conn()
    _sync_ok(c, error="CloudError <- HTTPError(code=400)")
    cfg = _cfg(tmp_path)
    links = _by(connections.collect(cfg, c, NOW, fresh=True, run=boom, syncthing=lambda u: True, snapshot=True))
    assert links["tailscale_laptop"]["state"] == "unknown"
    assert links["laptop_cloud"]["state"] == "ok"   # this run's push has not happened yet
    assert _by(connections.collect(cfg, c, NOW, fresh=True, run=boom, syncthing=lambda u: True))["laptop_cloud"]["state"] == "bad"


def test_syncthing_probe_is_a_plain_tcp_connect_on_any_port(tmp_path):
    import socket
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    try:
        assert connections._syncthing_up(f"https://127.0.0.1:{port}") is True
    finally:
        srv.close()
    assert connections._syncthing_up(f"http://127.0.0.1:{port}") is False


def test_the_laptop_status_page_shows_the_connections_block_without_pressing_a_button(tmp_path):
    from fastapi.testclient import TestClient
    from needful import config
    from needful.api.main import create_app
    s = config.load()
    app = create_app(s, conn=_conn())
    r = TestClient(app, base_url="http://127.0.0.1:8765").get("/status")
    assert r.status_code == 200 and "Connections" in r.text
