"""Label (app, site) pairs: category_rules.yaml first, then a cached local-model answer, else unknown."""

import logging
import re
from datetime import datetime
from pathlib import Path

import yaml

from needful import blocklist
from needful.journal import schema_json as sj
from needful.journal.extract import assign_area

log = logging.getLogger("needful.app")
LLM_SCHEMA = {
    "type": "object",
    "properties": {"division": {"type": "integer", "enum": list(sj.DIVISIONS)}},
    "required": ["division"],
}
SYSTEM = (
    "You classify computer activity into one ICATUS 2016 division from an application name and a website "
    "host. Use only what is given. If it tells you little, choose the most likely division.\n"
    + "\n".join(f"{k}: {v}" for k, v in sj.DIVISIONS.items())
)


BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "labels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"n": {"type": "integer"}, "division": {"type": "integer", "enum": list(sj.DIVISIONS)}},
                "required": ["n", "division"],
            },
        }
    },
    "required": ["labels"],
}
BATCH_SYSTEM = (
    SYSTEM
    + '\nYou get several numbered lines. Answer EVERY line exactly once as {"n": its number, "division": the id}.'
)


def label_batch(llm, pairs: list) -> dict[int, int]:
    """One request for several (app, site) pairs: {index: division} for the answers that are valid. A missing, repeated or
    out-of-range answer is simply absent, so the caller asks about that pair on its own."""
    user = "\n".join(f"{i + 1}. app: {a} | website: {d or 'none'}" for i, (a, d) in enumerate(pairs))
    out = llm.chat_json(BATCH_SYSTEM, user, BATCH_SCHEMA, "tracker_label_batch")
    got: dict[int, int] = {}
    for it in out.get("labels") if isinstance(out, dict) and isinstance(out.get("labels"), list) else []:
        n, div = (it.get("n"), it.get("division")) if isinstance(it, dict) else (None, None)
        if (
            isinstance(n, int)
            and not isinstance(n, bool)
            and 1 <= n <= len(pairs)
            and (n - 1) not in got
            and div in sj.DIVISIONS
        ):
            got[n - 1] = div
    return got


def key(app: str, domain: str | None) -> str:
    return f"{app}|{domain or ''}"


def load_rules(path: Path, areas: dict) -> list[dict]:
    rules = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("rules", []) if path.exists() else []
    kept = [r for r in rules if r.get("area") in areas]  # an archived or removed area just stops matching
    if len(kept) < len(rules):
        log.info("rules: skipped %d rule(s) naming an area that is no longer active", len(rules) - len(kept))
    return kept


def rule_label(rules: list[dict], app: str, domain: str | None) -> tuple[int, str] | None:
    if domain:  # a site is more specific than the browser around it
        for r in rules:
            if any(domain == d or domain.endswith("." + d) for d in r.get("domains", [])):
                return r["division"], r["area"]
    for r in rules:
        if app in r.get("apps", []):
            return r["division"], r["area"]
    return None


def make_labeler(conn, rules: list[dict]):
    def label(app: str, domain: str | None):
        if domain == blocklist.HIDDEN:  # a hidden site: neutral area, never sent to the local model
            return None, "other", "rule"
        hit = rule_label(rules, app, domain)
        if hit:
            return hit[0], hit[1], "rule"
        row = conn.execute("SELECT icatus_division, area FROM label_cache WHERE key=?", (key(app, domain),)).fetchone()
        return (row["icatus_division"], row["area"], "llm") if row else None

    return label


def _store(conn, app, domain, div, areas, now, source: str = "llm") -> None:
    area = assign_area(div, re.sub(r"[._-]", " ", f"{app} {domain or ''}"), areas)[0] if div else None
    conn.execute(
        "INSERT OR REPLACE INTO label_cache(key, icatus_division, area, source, created_at) VALUES (?,?,?,?,?)",
        (key(app, domain), div, area, source, now.isoformat(timespec="seconds")),
    )
    conn.execute(
        "UPDATE tracker_block SET icatus_division=?, area=?, label_source='llm' "
        "WHERE app=? AND domain IS ? AND label_source IS NULL",
        (div, area, app, domain),
    )
    conn.commit()


def label_unknown(
    conn, llm, areas: dict, now: datetime, limit: int = 20, batch: int = 1, stats: dict | None = None
) -> int:
    """Ask the local model about every unlabelled (app, site) and cache the answer. batch > 1 sends that many pairs in one request
    (a pair the batch answer misses is asked on its own, as before). Returns pairs labelled."""
    pairs = conn.execute(
        "SELECT DISTINCT app, domain FROM tracker_block WHERE label_source IS NULL AND area IS NULL LIMIT ?", (limit,)
    ).fetchall()
    st = stats if stats is not None else {}
    st.update(calls=0, fallback=0)
    for i in range(0, len(pairs), max(1, batch)):
        chunk = pairs[i : i + max(1, batch)]
        got: dict[int, int] = {}
        if batch > 1 and len(chunk) > 1:
            st["calls"] += 1
            got = label_batch(llm, [(p["app"], p["domain"]) for p in chunk])
        for j, p in enumerate(chunk):
            app, domain = p["app"], p["domain"]
            if j in got:
                _store(
                    conn, app, domain, got[j], areas, now, "llm_batch"
                )  # marked, so forget_batch_labels can undo exactly these
                continue
            st["calls"] += 1
            st["fallback"] += batch > 1 and len(chunk) > 1
            out = llm.chat_json(SYSTEM, f"app: {app}\nwebsite: {domain or 'none'}", LLM_SCHEMA, "tracker_label")
            div = (
                out.get("division")
                if isinstance(out.get("division"), int) and out["division"] in sj.DIVISIONS
                else None
            )
            _store(conn, app, domain, div, areas, now)
    return len(pairs)


def forget_batch_labels(conn) -> int:
    """Undo for batching: drops every label the batched request produced (cache and the blocks that took it) so they are asked again
    one by one. Used when ollama.label_batch is set back to 1. Returns pairs forgotten."""
    rows = conn.execute("SELECT key FROM label_cache WHERE source='llm_batch'").fetchall()
    for r in rows:
        app, _, dom = r["key"].partition("|")
        conn.execute(
            "UPDATE tracker_block SET icatus_division=NULL, area=NULL, label_source=NULL WHERE app=? AND domain IS ? AND label_source='llm'",
            (app, dom or None),
        )
    conn.execute("DELETE FROM label_cache WHERE source='llm_batch'")
    conn.commit()
    return len(rows)
