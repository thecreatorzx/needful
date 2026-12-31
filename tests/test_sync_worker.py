import json
from datetime import date, datetime

import pytest

from needful import db
from needful.content.cloud import CloudError
from needful.sync import commands, crypto, snapshots, worker

NOW = datetime(2026, 12, 8, 12, 0)
PASS = "correct horse battery staple"
SECRET = "SECRET journal words"


class FakeCloud:
    """The cloud contract in memory: meta set once, push with last-write-wins, pull by cursor."""

    def __init__(self):
        self.meta, self.rows, self.seq, self.log = None, {}, 0, []

    def get(self, path):
        return self.request("GET", path)

    def request(self, method, path, obj=None):
        self.log.append((method, path.split("?")[0]))
        if path == "/v1/meta":
            if method == "GET":
                if not self.meta:
                    raise CloudError("http_404")
                return self.meta
            if self.meta:
                raise CloudError("http_409")
            self.meta = obj
            return {"ok": True}
        if path == "/v1/push":
            for r in obj["records"]:
                old = self.rows.get(r["id"])
                if old and old["updated_at"] > r["updated_at"]:
                    continue
                self.seq += 1
                self.rows[r["id"]] = {**r, "seq": self.seq}
            return {"ok": True}
        since = int(path.split("since=")[1].split("&")[0])
        rows = sorted((r for r in self.rows.values() if r["seq"] > since), key=lambda r: r["seq"])
        return {
            "records": [{k: v for k, v in r.items() if k != "seq"} for r in rows],
            "cursor": rows[-1]["seq"] if rows else since,
            "more": False,
        }

    def phone_send(self, key, cid, payload, t=1):
        self.seq += 1
        rec = crypto.encrypt_record(key, {"id": cid, "kind": "command", "v": 1, "updated_at": t}, payload)
        self.rows[cid] = {**rec, "seq": self.seq}


def mem():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def ctx(c, cloud, actions=None, cfg=None):
    calls = []
    acts = actions or {
        "submit_journal": lambda d, t, n: (calls.append((d, t)), "ok")[1],
        "do_feedback": lambda d, k, a: a in ("done", "not_now", "not_relevant"),
    }
    return {
        "conn": c,
        "cfg": {"do": {}, "needs": {"window_days": 7, "min_journal_days": 4}, **(cfg or {})},
        "areas": {"dsa": {"label": "DSA", "keywords": []}},
        "now": NOW,
        "hour": 4,
        "cloud": cloud,
        "actions": acts,
        "root": None,
        "_calls": calls,
    }


@pytest.fixture(autouse=True)
def secrets(tmp_path, monkeypatch):
    worker._KEYS.clear()
    monkeypatch.setenv("NEEDFUL_CLOUD_TOKEN", "owner-token")
    monkeypatch.setenv("NEEDFUL_SYNC_PASSPHRASE", PASS)
    return tmp_path


def run(c, cloud, **kw):
    now = kw.pop("now", None)
    x = ctx(c, cloud, **kw)
    if now:
        x["now"] = now
    x["root"] = kw.get("root") or None
    x["cfg"]["cloud"] = {"url": "https://w.example"}
    return worker.run(x), x


def test_first_run_creates_the_salt_and_check_then_a_wrong_passphrase_is_refused(monkeypatch):
    cloud = FakeCloud()
    run(mem(), cloud)
    assert cloud.meta["iterations"] == crypto.ITERATIONS and len(cloud.meta["salt"]) == 24
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    assert crypto.decrypt_text(key, cloud.meta["check"]) == worker.CHECK
    monkeypatch.setenv("NEEDFUL_SYNC_PASSPHRASE", "wrong one")
    worker._KEYS.clear()
    with pytest.raises(worker.SyncError, match="wrong_passphrase"):
        run(mem(), cloud)


def test_quiet_no_op_until_url_token_and_passphrase_are_all_set(monkeypatch):
    cloud = FakeCloud()
    monkeypatch.delenv("NEEDFUL_SYNC_PASSPHRASE")
    assert run(mem(), cloud)[0] is None and not cloud.log
    c = ctx(mem(), cloud)
    c["cfg"]["cloud"] = {"url": None}
    assert worker.run(c) is None and not cloud.log


def test_a_journal_command_runs_and_a_result_goes_back_encrypted():
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    cloud.phone_send(key, "cmd-1", {"type": "journal.submit", "args": {"date": "2026-12-07", "text": SECRET}})
    st, x = run(c, cloud)
    assert st["commands"] == 1 and x["_calls"] == [(date(2026, 12, 7), SECRET)]
    res = crypto.decrypt_record(key, cloud.rows["res-cmd-1"])
    assert res["status"] == "done" and res["code"] == "ok"
    assert SECRET not in json.dumps(list(cloud.rows.values()))  # nothing in the cloud is plaintext
    st2, x2 = run(c, cloud)  # the same command is never run twice
    assert st2["commands"] == 0 and not x2["_calls"]


def test_allowlist_bad_args_unknown_commands_and_the_off_switch():
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    cases = {
        "cmd-a": {"type": "shell.run", "args": {"cmd": "calc"}},
        "cmd-b": {"type": "journal.submit", "args": {"date": "2030-01-01", "text": "x"}},
        "cmd-c": {"type": "journal.submit", "args": {"date": "2026-12-07", "text": 5}},
        "cmd-d": {"type": "do.feedback", "args": {"date": "2026-12-08", "action_key": "area:dsa", "answer": "maybe"}},
        "cmd-e": "not a dict",
        "cmd-f": {"type": "journal.submit", "args": {"date": "2026-12-07", "text": "x" * 20001}},
    }
    for cid, p in cases.items():
        cloud.phone_send(key, cid, p)
    st, x = run(c, cloud)
    got = {cid: crypto.decrypt_record(key, cloud.rows[f"res-{cid}"]) for cid in cases}
    assert [got[k]["status"] for k in cases] == ["rejected"] * 6
    assert (
        got["cmd-a"]["code"] == "unknown_command"
        and got["cmd-e"]["code"] == "bad_command"
        and got["cmd-d"]["code"] == "bad_feedback"
    )
    assert not x["_calls"]
    cloud.phone_send(key, "cmd-g", {"type": "journal.submit", "args": {"date": "2026-12-07", "text": "fine"}})
    run(c, cloud, cfg={"sync": {"remote_commands": False}})
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-g"])["code"] == "commands_off"


def test_busy_and_failed_can_be_retried_and_a_crashing_action_does_not_stop_the_queue():
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    boom = {"submit_journal": lambda d, t, n: 1 / 0, "do_feedback": lambda d, k, a: True}
    cloud.phone_send(key, "cmd-1", {"type": "journal.submit", "args": {"date": "2026-12-07", "text": "a"}})
    cloud.phone_send(
        key,
        "cmd-2",
        {"type": "do.feedback", "args": {"date": "2026-12-08", "action_key": "area:dsa", "answer": "done"}},
    )
    run(c, cloud, actions=boom)
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-1"])["status"] == "failed"
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-2"])["status"] == "done"
    assert commands.run(
        {"cfg": {}, "now": NOW, "actions": {"submit_journal": lambda d, t, n: "busy"}},
        {"type": "journal.submit", "args": {"date": "2026-12-08", "text": "x"}},
    ) == ("failed", "busy")


def test_forged_or_foreign_records_and_bad_ids_are_ignored():
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    other = crypto.derive_key("someone elses pass", cloud.meta["salt"], cloud.meta["iterations"])
    cloud.phone_send(other, "cmd-forged", {"type": "journal.submit", "args": {"date": "2026-12-07", "text": "x"}})
    cloud.phone_send(key, "evil id!", {"type": "journal.submit", "args": {"date": "2026-12-07", "text": "x"}})
    st, x = run(c, cloud)
    assert st["commands"] == 0 and st["ignored"] == 2 and not x["_calls"]


def test_snapshots_are_pushed_encrypted_decryptable_and_only_when_changed():
    cloud, c = FakeCloud(), mem()
    c.execute("INSERT INTO journal(date, text, saved_at) VALUES ('2026-12-07', ?, '2026-12-07T20:00:00')", (SECRET,))
    c.commit()
    st, _ = run(c, cloud)
    assert st["snapshots"] >= 3
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    do = crypto.decrypt_record(key, cloud.rows["snap-do"])
    assert {"inputs", "cfg"} <= set(do) and "areas" in do["inputs"] and "hidden" in do["inputs"]
    assert crypto.decrypt_record(key, cloud.rows["snap-journal-2026-12-07"])["text"] == SECRET
    assert SECRET not in json.dumps(list(cloud.rows.values()))
    cloud.log.clear()
    assert run(c, cloud)[0]["snapshots"] == 0  # nothing changed, nothing is sent
    st3, _ = run(c, cloud, now=datetime(2026, 12, 8, 12, 5))
    assert st3["snapshots"] == 1  # only the status snapshot carries the time
    assert crypto.decrypt_record(key, cloud.rows["snap-status"])["laptop_seen"].startswith("2026-12-08T12:05")


def test_snapshot_change_detection_unit():
    c = mem()
    s = {"a": {"x": 1}}
    assert snapshots.changed(c, s) == s
    snapshots.mark_pushed(c, s, NOW)
    assert snapshots.changed(c, s) == {} and snapshots.changed(c, {"a": {"x": 2}}) == {"a": {"x": 2}}


def test_status_row_for_phone_sync_counts_only(tmp_path, monkeypatch):
    from needful import config, status

    monkeypatch.delenv("NEEDFUL_CLOUD_TOKEN", raising=False)
    monkeypatch.delenv("NEEDFUL_SYNC_PASSPHRASE", raising=False)
    s = config.load()
    s.root = tmp_path
    c = mem()
    row = status._phone_sync(s, c)[0]
    assert row[0] == "INFO" and "NEEDFUL_SYNC_PASSPHRASE" in row[2] and "cloud.url" in row[2]
    (tmp_path / ".env").write_text("NEEDFUL_CLOUD_TOKEN=SECRET-T\nNEEDFUL_SYNC_PASSPHRASE=SECRET-P\n")
    s.cfg["cloud"] = {"url": "http://evil.example"}
    assert status._phone_sync(s, c)[0][0] == "FAIL"
    s.cfg["cloud"] = {"url": "https://w.example"}
    c.execute("INSERT INTO command_log VALUES ('cmd-1','journal.submit','done','ok','2026-12-08T12:00:00')")
    c.execute(
        "INSERT INTO job_state(name, last_success, last_error) VALUES ('sync_cloud','2026-12-08T12:05:00','CloudError')"
    )
    row = status._phone_sync(s, c)[0]
    assert row[0] == "WARN" and "1 done" in row[2] and "last error: CloudError" in row[2] and "SECRET" not in str(row)


def test_do_answers_queued_for_weeks_are_still_accepted_and_a_wrong_passphrase_has_its_own_type(monkeypatch):
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    cloud.phone_send(
        key,
        "cmd-old",
        {"type": "do.feedback", "args": {"date": "2026-11-20", "action_key": "area:dsa", "answer": "done"}},
    )
    run(c, cloud)
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-old"])["status"] == "done"
    monkeypatch.setenv("NEEDFUL_SYNC_PASSPHRASE", "other")
    worker._KEYS.clear()
    with pytest.raises(worker.WrongPassphrase):
        run(mem(), cloud)


def _key():
    return crypto.derive_key(PASS, "AAAAAAAAAAAAAAAAAAAAAA==", crypto.ITERATIONS)


class PickyCloud(FakeCloud):
    """Answers 400 for any push that contains an oversized record, like the real Worker (64 KB limit)."""

    def request(self, method, path, obj=None):
        if path == "/v1/push" and any(len(json.dumps(r)) > 2000 for r in obj["records"]):
            self.log.append((method, path))
            raise CloudError("http_400")
        return super().request(method, path, obj)


def test_one_oversized_record_is_skipped_and_logged_and_the_rest_of_the_batch_still_arrives(tmp_path):
    from needful import claude_log

    cloud = PickyCloud()
    key = _key()
    conn = db.connect(":memory:")
    db.migrate(conn)
    claude_log.configure(tmp_path)
    try:
        items = [
            ("snap-do", "snapshot", {"a": 1}),
            ("snap-learn", "snapshot", {"big": "x" * 5000}),
            ("snap-week", "snapshot", {"b": 2}),
        ]
        refused = []
        took = worker._push(cloud, key, conn, items, NOW, refused)
        text = (tmp_path / "data" / "claude_logs.txt").read_text()
    finally:
        claude_log.configure(None)
    assert took == 2 and set(cloud.rows) == {"snap-do", "snap-week"} and refused == ["snap-learn"]
    assert "app.snap_largest name=snap_learn kb=" in text
    assert "app.push_rejected kind=snapshot name=snap_learn kb=" in text


def test_other_cloud_errors_still_stop_the_push():
    class Down(FakeCloud):
        def request(self, method, path, obj=None):
            raise CloudError("http_500")

    with pytest.raises(CloudError):
        conn = db.connect(":memory:")
        db.migrate(conn)
        worker._push(Down(), _key(), conn, [("snap-do", "snapshot", {"a": 1})], NOW)


def test_the_learn_snapshot_is_trimmed_to_the_record_limit_done_cards_first_and_the_counts_stay_true():
    posts = [{"id": i, "state": "done" if i < 3 else "new", "slides": [{"text": "x" * 1500}]} for i in range(60)]
    snap = snapshots.fit_learn({"date": "2026-12-16", "posts": [dict(p) for p in posts], "done": 3, "total": 60})
    size = len(json.dumps(snap, separators=(",", ":")).encode())
    assert size <= snapshots.LEARN_BUDGET and snap["trimmed"] > 3 and snap["total"] == 60 and snap["done"] == 3
    assert [p["id"] for p in snap["posts"]][:1] == [3] and snap["posts"][-1]["id"] == 3 + len(
        snap["posts"]
    ) - 1  # the 3 done cards went first, the newest last
    small = snapshots.fit_learn({"date": "d", "posts": [dict(p) for p in posts[:2]], "done": 0, "total": 2})
    assert small["trimmed"] == 0 and len(small["posts"]) == 2


def test_a_refused_snapshot_is_not_marked_sent_so_it_is_tried_again_and_the_worker_reason_is_logged(tmp_path):
    from needful import claude_log

    conn = db.connect(":memory:")
    db.migrate(conn)
    snaps = {"snap-do": {"a": 1}, "snap-learn": {"big": "x" * 5000}}
    cloud, refused = PickyCloud(), []
    worker._push(cloud, _key(), conn, [(k, "snapshot", v) for k, v in snaps.items()], NOW, refused)
    snapshots.mark_pushed(conn, {k: v for k, v in snaps.items() if k not in refused}, NOW)
    assert set(snapshots.changed(conn, snaps)) == {"snap-learn"}  # only the refused one is still "changed"


def test_the_learn_budget_keeps_the_real_encrypted_record_under_the_worker_limit_even_with_non_ascii_text():
    posts = [{"id": i, "state": "new", "slides": [{"text": "भारत न्याय रिपोर्ट ünï " * 60}]} for i in range(80)]
    snap = snapshots.fit_learn({"date": "2026-12-16", "posts": posts, "done": 0, "total": 80})
    rec = crypto.encrypt_record(_key(), {"id": "snap-learn", "kind": "snapshot", "v": 1, "updated_at": 1}, snap)
    assert len(json.dumps(rec)) < 64 * 1024


def test_the_workers_short_error_text_is_kept_as_a_reason_and_anything_else_is_dropped():
    import io
    import urllib.error
    from needful.content.cloud import Cloud

    def failing(body):
        def opener(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(body))

        return Cloud("https://x.example", "tok", opener=opener)

    with pytest.raises(CloudError) as e:
        failing(b'{"error": "record too large"}').request("POST", "/v1/push", {"records": []})
    assert str(e.value) == "http_400" and e.value.reason == "record too large"
    with pytest.raises(CloudError) as e2:
        failing(b'{"error": "SECRET <script>"}').request("POST", "/v1/push", {"records": []})
    assert e2.value.reason == ""


def test_peek_sees_a_waiting_command_without_running_it_and_ignores_known_ones_and_other_records():
    cloud, c = FakeCloud(), mem()
    run(c, cloud)  # sets the salt and pushes the laptop's own snapshots
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    assert worker.peek(None, {}, c, cloud=cloud) is False  # only the laptop's own records are there
    cloud.phone_send(key, "cmd-9", {"type": "journal.submit", "args": {"date": "2026-12-07", "text": "x"}})
    assert worker.peek(None, {}, c, cloud=cloud) is True  # a command is waiting
    assert worker.peek(None, {}, c, cloud=cloud) is True  # peeking runs and moves nothing
    run(c, cloud)  # the real sync runs it
    assert worker.peek(None, {}, c, cloud=cloud) is False


def test_the_poller_runs_the_sync_only_when_peek_says_yes_and_survives_failures(monkeypatch):
    import threading
    from needful.jobs import background

    calls = {"peek": 0, "fire": 0}
    answers = iter([False, RuntimeError("offline"), True, False])
    done = threading.Event()

    def peek():
        calls["peek"] += 1
        a = next(answers, False)
        if isinstance(a, Exception):
            raise a
        return a

    def fire():
        calls["fire"] += 1
        done.set()

    stop = background.start_poller(peek, fire, 0.01)
    assert done.wait(3)
    stop.set()
    assert calls["fire"] == 1 and calls["peek"] >= 3
    assert background.start_poller(peek, fire, 0) is None


def test_pushed_updated_at_never_goes_back_when_the_clock_does():
    """The Worker refuses a write older than the stored one, so the stamp is monotonic across a clock that moved back."""
    import sqlite3
    from datetime import datetime
    from needful import db
    from needful.sync import worker

    c = db.connect(":memory:")
    db.migrate(c)
    a = worker._stamp(c, datetime(2026, 12, 31, 12, 0))
    b = worker._stamp(c, datetime(2026, 12, 16, 12, 0))  # the clock went back 15 days
    d = worker._stamp(c, datetime(2026, 12, 16, 12, 0))
    assert b == a + 1 and d == b + 1
