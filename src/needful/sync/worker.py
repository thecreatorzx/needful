"""The laptop side of Trip B. Each run: (1) read the key salt and passphrase check from the cloud (or create them), (2) pull
the phone's commands and run them oldest first through a fixed allowlist, pushing a result for each, (3) push the changed
snapshots. The passphrase comes from the environment or the laptop's .env file and is never logged or sent."""
import time
import hashlib
import json
import logging

from needful import claude_log
from needful.content import cloud as ccloud
from needful.content.cloud import CloudError
from . import commands, crypto, snapshots

log = logging.getLogger("needful.sync")
CHECK = "needful-check"
CURSOR = "sync"
PAGE = 200
_KEYS: dict = {}


class SyncError(Exception):
    """A short code only: wrong_passphrase, ..."""


class WrongPassphrase(SyncError):
    """Its own type so the Status row (which shows the error type, never the message) can say what is wrong."""


def _ms(now) -> int:
    return int(now.timestamp() * 1000)


def key_for(cloud, passphrase: str) -> bytes:
    """Derive the key from the cloud's salt. The first device to run creates the salt and the passphrase check."""
    try:
        meta = cloud.get("/v1/meta")
    except CloudError as e:
        if str(e) != "http_404":
            raise
        salt = crypto.new_salt()
        key = crypto.derive_key(passphrase, salt, crypto.ITERATIONS)
        meta = {"salt": salt, "iterations": crypto.ITERATIONS, "check": crypto.encrypt_text(key, CHECK)}
        try:
            cloud.request("PUT", "/v1/meta", meta)
        except CloudError as e2:
            if str(e2) != "http_409":  # another device set it first: use theirs
                raise
            meta = cloud.get("/v1/meta")
    ck = (meta["salt"], meta["iterations"], hashlib.sha256(passphrase.encode()).hexdigest())
    if ck not in _KEYS:
        _KEYS[ck] = crypto.derive_key(passphrase, meta["salt"], meta["iterations"])
    key = _KEYS[ck]
    try:
        ok = crypto.decrypt_text(key, meta["check"]) == CHECK
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        raise WrongPassphrase("wrong_passphrase")
    return key


def _cursor(conn) -> int:
    r = conn.execute("SELECT cursor FROM sync_cursor WHERE name=?", (CURSOR,)).fetchone()
    return r["cursor"] if r else 0


def _push(cloud, key, conn, items: list[tuple[str, str, dict]], now) -> int:
    """items: (id, kind, payload). Encrypted and sent in batches of 100."""
    recs = [crypto.encrypt_record(key, {"id": i, "kind": k, "v": 1, "updated_at": _ms(now)}, p) for i, k, p in items]
    for n in range(0, len(recs), 100):
        cloud.request("POST", "/v1/push", {"records": recs[n:n + 100]})
    return len(recs)


def pull_commands(ctx, cloud, key, stats) -> None:
    conn, now = ctx["conn"], ctx["now"]
    since = _cursor(conn)
    while True:
        data = cloud.get(f"/v1/pull?since={since}&limit={PAGE}")
        results = []
        for r in data.get("records") or []:
            if r.get("deleted") or r.get("kind") != "command":
                continue
            try:
                payload = crypto.decrypt_record(key, r)
            except Exception:  # noqa: BLE001  a record that does not decrypt was not made with your key: ignored
                stats["ignored"] += 1
                continue
            cid = r.get("id", "")
            if not commands.ID_RE.fullmatch(cid) or conn.execute("SELECT 1 FROM command_log WHERE id=?", (cid,)).fetchone():
                stats["ignored"] += 1
                continue
            t0 = time.time()
            status, code = commands.run(ctx, payload)
            ctype = payload.get("type") if isinstance(payload, dict) and payload.get("type") in commands.ALLOWED else "unknown"
            claude_log.note("phone_command", type=str(ctype).replace(".", "_"), status=status, code=code, seconds=time.time() - t0)
            conn.execute("INSERT INTO command_log(id, type, status, code, at) VALUES (?,?,?,?,?)",
                         (cid, str(payload.get("type"))[:40] if isinstance(payload, dict) else None, status, code, now.isoformat(timespec="seconds")))
            conn.commit()
            log.info("cloud command %s -> %s", status, code)  # the type and text are never logged
            results.append((f"res-{cid}", "result", {"status": status, "code": code, "at": now.isoformat(timespec="seconds")}))
            stats["commands"] += 1
        if results:
            _push(cloud, key, conn, results, now)
        if isinstance(data.get("cursor"), int):
            since = data["cursor"]
        conn.execute("INSERT INTO sync_cursor(name, cursor, updated_at) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
                     "cursor=excluded.cursor, updated_at=excluded.updated_at", (CURSOR, since, now.isoformat(timespec="seconds")))
        conn.commit()
        if not data.get("more"):
            return


def push_snapshots(ctx, cloud, key, stats) -> None:
    conn, now = ctx["conn"], ctx["now"]
    todo = snapshots.changed(conn, snapshots.build(ctx))
    if todo:
        _push(cloud, key, conn, [(sid, "snapshot", p) for sid, p in todo.items()], now)
        snapshots.mark_pushed(conn, todo, now)
    stats["snapshots"] = len(todo)


def run(ctx: dict):
    """The job. Quietly does nothing until cloud.url, the owner token and NEEDFUL_SYNC_PASSPHRASE are all set."""
    root = ctx["root"]
    url = (ctx["cfg"].get("cloud") or {}).get("url")
    tok, pw = ccloud.token(root), ccloud.token(root, "NEEDFUL_SYNC_PASSPHRASE")
    if not (url and tok and pw):
        return None
    cloud = ctx.get("cloud") or ccloud.Cloud(url, tok)
    stats = {"commands": 0, "ignored": 0, "snapshots": 0}
    key = key_for(cloud, pw)
    progress = ctx.get("progress") or (lambda line: None)
    progress("Reading commands from your phone")
    pull_commands(ctx, cloud, key, stats)
    progress("Sending the latest snapshots to your phone")
    push_snapshots(ctx, cloud, key, stats)
    return stats
