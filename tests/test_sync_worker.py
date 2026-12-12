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
        return {"records": [{k: v for k, v in r.items() if k != "seq"} for r in rows],
                "cursor": rows[-1]["seq"] if rows else since, "more": False}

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
    acts = actions or {"submit_journal": lambda d, t, n: (calls.append((d, t)), "ok")[1],
                       "do_feedback": lambda d, k, a: a in ("done", "not_now", "not_relevant")}
    return {"conn": c, "cfg": {"do": {}, "needs": {"window_days": 7, "min_journal_days": 4}, **(cfg or {})}, "areas": {"dsa": {"label": "DSA", "keywords": []}},
            "now": NOW, "hour": 4, "cloud": cloud, "actions": acts, "root": None, "_calls": calls}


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
    cases = {"cmd-a": {"type": "shell.run", "args": {"cmd": "calc"}}, "cmd-b": {"type": "journal.submit", "args": {"date": "2030-01-01", "text": "x"}},
             "cmd-c": {"type": "journal.submit", "args": {"date": "2026-12-07", "text": 5}}, "cmd-d": {"type": "do.feedback", "args": {"date": "2026-12-08", "action_key": "area:dsa", "answer": "maybe"}},
             "cmd-e": "not a dict", "cmd-f": {"type": "journal.submit", "args": {"date": "2026-12-07", "text": "x" * 20001}}}
    for cid, p in cases.items():
        cloud.phone_send(key, cid, p)
    st, x = run(c, cloud)
    got = {cid: crypto.decrypt_record(key, cloud.rows[f"res-{cid}"]) for cid in cases}
    assert [got[k]["status"] for k in cases] == ["rejected"] * 6
    assert got["cmd-a"]["code"] == "unknown_command" and got["cmd-e"]["code"] == "bad_command" and got["cmd-d"]["code"] == "bad_feedback"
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
    cloud.phone_send(key, "cmd-2", {"type": "do.feedback", "args": {"date": "2026-12-08", "action_key": "area:dsa", "answer": "done"}})
    run(c, cloud, actions=boom)
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-1"]) ["status"] == "failed"
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-2"])["status"] == "done"
    assert commands.run({"cfg": {}, "now": NOW, "actions": {"submit_journal": lambda d, t, n: "busy"}},
                        {"type": "journal.submit", "args": {"date": "2026-12-08", "text": "x"}}) == ("failed", "busy")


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
    c.execute("INSERT INTO job_state(name, last_success, last_error) VALUES ('sync_cloud','2026-12-08T12:05:00','CloudError')")
    row = status._phone_sync(s, c)[0]
    assert row[0] == "WARN" and "1 done" in row[2] and "last error: CloudError" in row[2] and "SECRET" not in str(row)


def test_do_answers_queued_for_weeks_are_still_accepted_and_a_wrong_passphrase_has_its_own_type(monkeypatch):
    cloud, c = FakeCloud(), mem()
    run(c, cloud)
    key = crypto.derive_key(PASS, cloud.meta["salt"], cloud.meta["iterations"])
    cloud.phone_send(key, "cmd-old", {"type": "do.feedback", "args": {"date": "2026-11-20", "action_key": "area:dsa", "answer": "done"}})
    run(c, cloud)
    assert crypto.decrypt_record(key, cloud.rows["res-cmd-old"])["status"] == "done"
    monkeypatch.setenv("NEEDFUL_SYNC_PASSPHRASE", "other")
    worker._KEYS.clear()
    with pytest.raises(worker.WrongPassphrase):
        run(mem(), cloud)
