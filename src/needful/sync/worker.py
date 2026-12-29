"""The laptop side of Trip B. Each run: (1) read the key salt and passphrase check from the cloud (or create them), (2) pull
the phone's commands and run them oldest first through a fixed allowlist, pushing a result for each, (3) push the changed
snapshots. The passphrase comes from the environment or the laptop's .env file and is never logged or sent."""

import time
import hashlib
import json
import logging
import re

from urllib.parse import urlsplit

from needful import claude_log, privacy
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


def _stamp(conn, now) -> int:
    """The `updated_at` of a pushed record: the clock, but never lower than the last one sent. The cloud refuses a write older than what it
    holds, so a clock that moved back (a clock fix) would leave the phone on old data until the clock caught up."""
    row = conn.execute("SELECT value FROM app_kv WHERE name='push_high_ms'").fetchone()
    ms = max(_ms(now), int(row["value"]) + 1 if row else 0)
    conn.execute(
        "INSERT INTO app_kv(name, value, at) VALUES ('push_high_ms', ?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value, at=excluded.at",
        (str(ms), now.isoformat(timespec="seconds")),
    )
    conn.commit()
    return ms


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


def _push(
    cloud, key, conn, items: list[tuple[str, str, dict]], now, refused: list | None = None, host: str | None = None
) -> int:
    """items: (id, kind, payload). Encrypted and sent in batches of 100. The Worker answers 400 for the WHOLE batch if one record breaks
    its rules (e.g. over 64 KB): then the records go one by one, the offender is logged and skipped (its id is added to `refused`, so
    the caller does not mark it as sent and it is tried again), and the rest still arrive. Returns the number of records the Worker took."""
    stamp = _stamp(conn, now) if items else 0
    recs = [crypto.encrypt_record(key, {"id": i, "kind": k, "v": 1, "updated_at": stamp}, p) for i, k, p in items]
    if recs and any(
        k == "snapshot" for _, k, _ in items
    ):  # the size the Worker measures (limit 64 KB), for the biggest record
        big = max(recs, key=lambda r: len(json.dumps(r)))
        claude_log.note("snap_largest", name=_slug(big["id"]), kb=len(json.dumps(big)) // 1024)
    took, sent = 0, []  # `sent`: the records the Worker took (the privacy ledger counts exactly these)
    try:
        for n in range(0, len(recs), 100):
            chunk = recs[n : n + 100]
            try:
                cloud.request("POST", "/v1/push", {"records": chunk})
                took += len(chunk)
                sent += chunk
            except CloudError as e:
                if str(e) != "http_400":
                    raise
                for r in chunk:
                    try:
                        cloud.request("POST", "/v1/push", {"records": [r]})
                        took += 1
                        sent.append(r)
                    except CloudError as e2:
                        if str(e2) != "http_400":
                            raise
                        if refused is not None:
                            refused.append(r["id"])
                        claude_log.note(
                            "push_rejected",
                            kind=str(r.get("kind", "?"))[:20],
                            name=_slug(r.get("id", "")),
                            kb=len(json.dumps(r)) // 1024,
                            why=_slug(e2.reason) or "unknown",
                        )
    finally:
        if host and sent:
            try:
                privacy.record_push(conn, host, sent, now)  # kinds, counts, sizes and a hash only: never content
            except Exception as e:  # noqa: BLE001  the ledger never stops a sync
                log.warning("privacy ledger write failed: %s", type(e).__name__)
    return took


def _slug(text) -> str:
    """A log-safe word: [a-z][a-z0-9_]{0,29}."""
    t = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")[:30]
    return t if t[:1].isalpha() else ("r_" + t if t else "")


def _host(ctx) -> str | None:
    """The cloud's host name from config (no scheme, path or port), for the privacy ledger."""
    try:
        return urlsplit(str((ctx["cfg"].get("cloud") or {}).get("url") or "")).hostname
    except ValueError:
        return None


def _pull_library(ctx) -> None:
    from needful.jobs import registry  # not at the top: the registry imports this module

    try:
        registry._library_pull(ctx)
    except Exception as e:  # noqa: BLE001  a failed pull leaves the item unknown
        log.warning("library pull for a phone command failed: %s", type(e).__name__)


def pull_commands(ctx, cloud, key, stats) -> None:
    conn, now = ctx["conn"], ctx["now"]
    pulled = False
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
            if (
                not commands.ID_RE.fullmatch(cid)
                or conn.execute("SELECT 1 FROM command_log WHERE id=?", (cid,)).fetchone()
            ):
                stats["ignored"] += 1
                continue
            t0 = time.time()
            status, code = commands.run(ctx, payload)
            if (status, code) == (
                "failed",
                "item_not_here",
            ):  # the phone showed a card the laptop has not pulled yet: pull once, then apply
                if not pulled:
                    pulled = True
                    _pull_library(ctx)
                    status, code = commands.run(ctx, payload)
                if (status, code) == ("failed", "item_not_here"):
                    status, code = "rejected", "item_unknown"  # still unknown: final, so the queue moves on
            ctype = (
                payload.get("type")
                if isinstance(payload, dict) and payload.get("type") in commands.ALLOWED
                else "unknown"
            )
            claude_log.note(
                "phone_command", type=str(ctype).replace(".", "_"), status=status, code=code, seconds=time.time() - t0
            )
            conn.execute(
                "INSERT INTO command_log(id, type, status, code, at) VALUES (?,?,?,?,?)",
                (
                    cid,
                    str(payload.get("type"))[:40] if isinstance(payload, dict) else None,
                    status,
                    code,
                    now.isoformat(timespec="seconds"),
                ),
            )
            conn.commit()
            log.info("cloud command %s -> %s", status, code)  # the type and text are never logged
            results.append(
                (f"res-{cid}", "result", {"status": status, "code": code, "at": now.isoformat(timespec="seconds")})
            )
            stats["commands"] += 1
        if results:
            _push(cloud, key, conn, results, now, host=_host(ctx))
        if isinstance(data.get("cursor"), int):
            since = data["cursor"]
        conn.execute(
            "INSERT INTO sync_cursor(name, cursor, updated_at) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
            "cursor=excluded.cursor, updated_at=excluded.updated_at",
            (CURSOR, since, now.isoformat(timespec="seconds")),
        )
        conn.commit()
        if not data.get("more"):
            return


def peek(root, cfg, conn, cloud=None) -> bool:
    """One tiny request: is there a command from the phone that this laptop has not run yet? Reads nothing into the database and does
    not move the cursor (the real sync does that), so asking often is cheap. False when the cloud is not set up or on any doubt."""
    if cloud is None:
        url = (cfg.get("cloud") or {}).get("url")
        tok = ccloud.token(root)
        if not (url and tok):
            return False
        cloud = ccloud.Cloud(url, tok)
    data = cloud.get(f"/v1/pull?since={_cursor(conn)}&limit={PAGE}")
    for r in data.get("records") or []:
        cid = r.get("id", "")
        if r.get("deleted") or r.get("kind") != "command" or not commands.ID_RE.fullmatch(cid):
            continue
        if not conn.execute("SELECT 1 FROM command_log WHERE id=?", (cid,)).fetchone():
            return True
    return False


def push_snapshots(ctx, cloud, key, stats) -> None:
    conn, now = ctx["conn"], ctx["now"]
    todo = snapshots.changed(conn, snapshots.build(ctx))
    refused: list = []
    if todo:
        _push(cloud, key, conn, [(sid, "snapshot", p) for sid, p in todo.items()], now, refused, host=_host(ctx))
        snapshots.mark_pushed(
            conn, {k: v for k, v in todo.items() if k not in refused}, now
        )  # a refused one is tried again next run
    conn.execute(
        "INSERT INTO app_kv(name, value, at) VALUES ('last_push_refused', ?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value, at=excluded.at",
        (",".join(refused), now.isoformat(timespec="seconds")),
    )
    conn.commit()
    stats["snapshots"] = len(todo) - len(refused)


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
