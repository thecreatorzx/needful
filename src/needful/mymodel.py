"""My model: what Needful has learned about you, in plain words. Read-only summary plus two edits: the Learn slot quotas and a reset of the
learned preferences. Quotas are stored in profile_value (learn.quota.1/2/3); the Learn code reads them, this module only writes them."""

from needful import profile
from needful.content import learn

SLOT_NAMES = {1: "Near a gap in your week", 2: "From your own areas", 3: "Outside your areas"}
DEFAULT_QUOTA = {1: 4, 2: 3, 3: 3}
MIN_COUNT = 3  # a source or area needs this many answers before it is ranked
PRIOR = 4  # alpha + beta start at 2 + 2 (config bandit.prior)
MAX_EACH, MIN_TOTAL, MAX_TOTAL, MIN_SLOT3 = 10, 6, 14, 2


def quotas(conn) -> dict:
    base = {**DEFAULT_QUOTA, **{k: v for k, v in (getattr(learn, "QUOTA", None) or {}).items() if k in (1, 2, 3)}}
    out = {}
    for s in (1, 2, 3):
        v = profile.store.get_value(conn, f"learn.quota.{s}")
        out[s] = int(v) if v is not None and str(v).isdigit() and 0 <= int(v) <= MAX_EACH else base[s]
    return out


def check_quotas(q1, q2, q3) -> bool:
    """Three whole numbers (a bool is not one), each 0..10, together 6..14, and slot 3 (outside your areas) at least 2."""
    vals = (q1, q2, q3)
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
        return False
    return all(0 <= v <= MAX_EACH for v in vals) and MIN_TOTAL <= sum(vals) <= MAX_TOTAL and q3 >= MIN_SLOT3


def set_quotas(conn, q1, q2, q3) -> str:
    """ "ok" or "bad_quotas". Caller holds the app lock."""
    if not check_quotas(q1, q2, q3):
        return "bad_quotas"
    for s, v in ((1, q1), (2, q2), (3, q3)):
        profile.store.set_value(conn, f"learn.quota.{s}", v, "model")
    conn.commit()
    return "ok"


def reset_learned(conn) -> int:
    """Forgets every learned source and area preference (the Learn draw starts even again). Returns rows removed."""
    n = conn.execute("DELETE FROM learn_bandit").rowcount
    conn.commit()
    return n


def _ranked(conn, kind: str, label) -> list[dict]:
    out = []
    for r in conn.execute("SELECT key, alpha, beta FROM learn_bandit WHERE kind=?", (kind,)):
        n = r["alpha"] + r["beta"] - PRIOR
        if n >= MIN_COUNT - 1e-9:
            out.append(
                {"name": label(r["key"]), "mean": round(r["alpha"] / (r["alpha"] + r["beta"]), 2), "count": round(n)}
            )
    return sorted(out, key=lambda x: (-x["mean"], -x["count"], x["name"]))


def _split(rows: list[dict]) -> dict:
    """Top 5 'tends to help' and bottom 5 'tends not to', never the same entry in both lists."""
    top = [x for x in rows if x["mean"] > 0.5][:5]
    bottom = [x for x in reversed(rows) if x["mean"] < 0.5][:5]
    for x in top:
        x["words"] = "tends to help"
    for x in bottom:
        x["words"] = "tends not to"
    return {"help": top, "not": bottom}


def summary(conn, cfg: dict, areas: dict) -> dict:
    q = quotas(conn)
    tiers = cfg.get("tiers") or {}
    return {
        "quotas": [{"slot": s, "name": SLOT_NAMES[s], "value": q[s]} for s in (1, 2, 3)],
        "limits": {"each_max": MAX_EACH, "total_min": MIN_TOTAL, "total_max": MAX_TOTAL, "slot3_min": MIN_SLOT3},
        "sources": _split(_ranked(conn, "source", lambda k: str(k)[:80])),
        "areas": _split(_ranked(conn, "area", lambda k: (areas.get(k) or {}).get("label") or str(k))),
        "learned_rows": conn.execute("SELECT COUNT(*) FROM learn_bandit").fetchone()[0],
        "tiers": {
            name: [str(x) for x in (tiers.get(name) or [])] for name in ("primary", "established", "independent")
        },
        "do": {
            k: v
            for k, v in (cfg.get("do") or {}).items()
            if isinstance(v, (int, float, str)) and not isinstance(v, bool)
        },
    }
