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
LLM_SCHEMA = {"type": "object", "properties": {"division": {"type": "integer", "enum": list(sj.DIVISIONS)}},
              "required": ["division"]}
SYSTEM = ("You classify computer activity into one ICATUS 2016 division from an application name and a website "
          "host. Use only what is given. If it tells you little, choose the most likely division.\n"
          + "\n".join(f"{k}: {v}" for k, v in sj.DIVISIONS.items()))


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
        if domain == blocklist.HIDDEN:   # a hidden site: neutral area, never sent to the local model
            return None, "other", "rule"
        hit = rule_label(rules, app, domain)
        if hit:
            return hit[0], hit[1], "rule"
        row = conn.execute("SELECT icatus_division, area FROM label_cache WHERE key=?", (key(app, domain),)).fetchone()
        return (row["icatus_division"], row["area"], "llm") if row else None
    return label


def label_unknown(conn, llm, areas: dict, now: datetime, limit: int = 20) -> int:
    """Ask the local model once per unlabelled (app, site) and cache it. Returns pairs labelled."""
    pairs = conn.execute("SELECT DISTINCT app, domain FROM tracker_block WHERE label_source IS NULL "
                         "AND area IS NULL LIMIT ?", (limit,)).fetchall()
    for p in pairs:
        app, domain = p["app"], p["domain"]
        out = llm.chat_json(SYSTEM, f"app: {app}\nwebsite: {domain or 'none'}", LLM_SCHEMA, "tracker_label")
        div = out.get("division") if isinstance(out.get("division"), int) and out["division"] in sj.DIVISIONS else None
        area = assign_area(div, re.sub(r"[._-]", " ", f"{app} {domain or ''}"), areas)[0] if div else None
        conn.execute("INSERT OR REPLACE INTO label_cache(key, icatus_division, area, source, created_at) "
                     "VALUES (?,?,?,?,?)", (key(app, domain), div, area, "llm", now.isoformat(timespec="seconds")))
        conn.execute("UPDATE tracker_block SET icatus_division=?, area=?, label_source='llm' "
                     "WHERE app=? AND domain IS ? AND label_source IS NULL", (div, area, app, domain))
        conn.commit()
    return len(pairs)
