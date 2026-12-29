"""Setup / About me on the phone. The phone gets a `snap-profile` snapshot and sends `profile.save` commands that reuse the laptop's own
step savers (onboarding.save_step), so there is ONE set of rules for what a field may hold.

Why a revision per step: the savers REPLACE whole sections (every area's numbers, the whole routine, the whole topic list). A save made
from a phone that has not yet seen a laptop edit would silently wipe that edit. So each step has a revision (a hash of exactly the data
that step writes); the phone sends the revision it was looking at, and the laptop refuses (`stale`) when it no longer matches."""

import hashlib
import json
import re

from needful import blocklist

from . import onboarding as ob
from . import store

MAX_KEYS, MAX_TEXT, MAX_LONG, MAX_LIST = 200, 300, 2000, 20
LONG_KEYS = {"new_areas", "topics"}
KEY = re.compile(r"[A-Za-z0-9_]{1,60}")


def _area_rows(conn) -> list[dict]:
    out = []
    for aid, a in store.areas(conn).items():
        if aid == store.CATCH_ALL:
            continue
        g = lambda k: store.get_value(conn, f"area.{aid}.{k}") or ""  # noqa: E731
        row = conn.execute("SELECT description, keywords FROM profile_area WHERE area_id=?", (aid,)).fetchone()
        out.append(
            {
                "id": aid,
                "label": a["label"],
                "hours": g("weekly_hours"),
                "class": g("class"),
                "better_3m": g("better_3m"),
                "short_run": g("short_run"),
                "long_run": g("long_run"),
                "description": (row["description"] or "") if row else "",
                "keywords": (row["keywords"] or "") if row else "",
            }
        )
    return out


def step_data(conn, step: int) -> dict:
    """Exactly what `step` writes (so its revision changes only when that step's data changes)."""
    v = store.values(conn)
    if step == 1:
        return {
            "areas": [[k, a["label"], 0] for k, a in store.areas(conn).items()]
            + [
                [k, a["label"], 1]
                for k, a in store.areas(conn, include_archived=True).items()
                if k not in store.areas(conn)
            ]
        }
    if step == 2:
        return {"areas": _area_rows(conn)}
    if step == 3:
        return {
            "anchors": [[a["name"], a["time"] or ""] for a in store.anchors(conn)],
            "quiet": [v.get("routine.quiet_start", ""), v.get("routine.quiet_end", "")],
        }
    if step == 4:
        return {"topics": store.topics(conn), "region": v.get("pulse.region", "")}
    if step == 5:
        return {"goal": v.get("goal.sentence", "")}
    return {"llm": v.get("device.llm_mode", ""), "phone": v.get("device.phone_tracking", "")}


def revision(conn, step: int) -> str:
    return hashlib.sha1(json.dumps(step_data(conn, step), sort_keys=True, separators=(",", ":")).encode()).hexdigest()[
        :12
    ]


def _apps(conn) -> list[dict]:
    """Apps for the drain-class list, with any blocked name left out (hidden names must not reach the phone through here either)."""
    return [
        a
        for a in ob.top_apps(conn, limit=30)
        if not blocklist.blocked(a["app"]) and blocklist.scrub(a["app"]) == a["app"]
    ]


def snapshot(conn) -> dict:
    st, step = ob.state(conn)
    v = store.values(conn)
    return {
        "state": st,
        "step": step,
        "steps": ob.STEPS,
        "missing": [list(m) for m in ob.missing(conn)],
        "class_help": ob.CLASS_HELP,
        "classes": list(store.CLASSES),
        "ex_areas": ob.EXAMPLE_AREAS,
        "ex_anchors": ob.EXAMPLE_ANCHORS,
        "areas": _area_rows(conn),
        "archived": [
            {"id": k, "label": a["label"]}
            for k, a in store.areas(conn, include_archived=True).items()
            if k not in store.areas(conn)
        ],
        "anchors": [{"id": a["id"], "name": a["name"], "time": a["time"] or ""} for a in store.anchors(conn)],
        "quiet_start": v.get("routine.quiet_start", ""),
        "quiet_end": v.get("routine.quiet_end", ""),
        "topics": store.topics(conn),
        "region": v.get("pulse.region", ""),
        "goal": v.get("goal.sentence", ""),
        "llm_mode": v.get("device.llm_mode", ""),
        "phone_tracking": v.get("device.phone_tracking", ""),
        "apps": _apps(conn),
        "rev": {str(n): revision(conn, n) for n in ob.STEPS},
    }


def clean_form(form) -> dict | None:
    """The posted form, or None when it is not a small dict of short strings / short lists of strings."""
    if not isinstance(form, dict) or len(form) > MAX_KEYS:
        return None
    out = {}
    for k, v in form.items():
        if not isinstance(k, str) or not KEY.fullmatch(k):
            return None
        cap = MAX_LONG if k in LONG_KEYS else MAX_TEXT
        if isinstance(v, str):
            if len(v) > cap:
                return None
            out[k] = v
        elif isinstance(v, list) and len(v) <= MAX_LIST and all(isinstance(x, str) and len(x) <= 100 for x in v):
            out[k] = v
        else:
            return None
    return out


def apply(conn, step, base, form) -> str:
    """Runs one step's saver for the phone. Codes: ok | stale | bad_args. The caller holds the app lock and commits."""
    if isinstance(step, bool) or not isinstance(step, int) or step not in ob.STEPS or not isinstance(base, str):
        return "bad_args"
    f = clean_form(form)
    if f is None:
        return "bad_args"
    if base != revision(conn, step):
        return "stale"  # the laptop's data for this step changed since the phone drew it
    ob.save_step(conn, step, f)
    st, cur = ob.state(conn)
    if st != "done" and step == cur:  # first-run flow moves on; re-editing an earlier step never moves it back
        ob.advance(conn, step)
    return "ok"


def set_app_class(conn, device, app, cls) -> str:
    if not all(isinstance(x, str) for x in (device, app, cls)):
        return "bad_args"
    if (device, app) not in {(a["device"], a["app"]) for a in _apps(conn)}:
        return "unknown_app"  # only apps the list shows can be classified from the phone
    return "ok" if ob.set_app_class(conn, device[:40], app[:120], cls) else "bad_class"
