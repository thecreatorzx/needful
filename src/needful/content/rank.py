"""Ranking inside a Learn slot: Thompson sampling. Each source and each area is an arm with a Beta(alpha, beta) belief that its cards
help (table learn_bandit; no row means the prior). One draw per arm per round, so a source that keeps helping tends to come first
but a new one still gets its turn. An item's score is the mean of its source draw and its area draw plus a small recency bonus."""

import random
from datetime import date, timedelta

PRIOR = (2.0, 2.0)
DELTA = {"helped": (1.0, 0.0), "meh": (0.0, 0.5), "no": (0.0, 1.0)}  # (alpha, beta) added by an answer
RECALL_ALPHA = 0.25  # a correct spaced recall: a weak positive
RECENCY_BONUS, DIGEST_BONUS, MAX_AGE = 0.1, 0.05, 30
POOL_CAP = 200  # newest candidates per slot that take part in the draw


def load(conn) -> dict:
    return {
        (r["kind"], r["key"]): (r["alpha"], r["beta"])
        for r in conn.execute("SELECT kind, key, alpha, beta FROM learn_bandit")
    }


def update(conn, source: str | None, area: str | None, d_alpha: float, d_beta: float, now, prior=PRIOR) -> None:
    """Adds to the source's and the area's belief (an unseen arm starts from the prior). Does not commit."""
    for kind, key in (("source", source), ("area", area)):
        if key:
            conn.execute(
                "INSERT INTO learn_bandit(kind, key, alpha, beta, updated_at) VALUES (?,?,?,?,?) ON CONFLICT(kind, key) DO UPDATE SET "
                "alpha=MAX(0.01, alpha+?), beta=MAX(0.01, beta+?), updated_at=excluded.updated_at",
                (
                    kind,
                    key,
                    max(0.01, prior[0] + d_alpha),
                    max(0.01, prior[1] + d_beta),
                    now.isoformat(timespec="seconds"),
                    d_alpha,
                    d_beta,
                ),
            )


def _arms(state: dict, rows: list, rng, prior) -> dict:
    """One draw for every source and area that appears among the rows."""
    arms = {}
    for r in rows:
        for arm in (("source", r["source"]), ("area", r["area"])):
            if arm[1] and arm not in arms:
                a, b = state.get(arm, prior)
                arms[arm] = rng.betavariate(a, b)
    return arms


def _bonus(r, today: date) -> float:
    try:
        age = (today - date.fromisoformat(str(r["day"])[:10])).days
    except (TypeError, ValueError):
        age = MAX_AGE
    return RECENCY_BONUS * (1 - min(max(age, 0), MAX_AGE) / MAX_AGE) + (DIGEST_BONUS if r["digested"] else 0.0)


def _mean(r, arms: dict) -> float:
    draws = [arms[a] for a in (("source", r["source"]), ("area", r["area"])) if a in arms]
    return sum(draws) / len(draws) if draws else 0.5


def _score(r, arms: dict, today: date) -> dict:
    rec = _bonus(r, today)
    return {
        "source": round(arms.get(("source", r["source"]), 0.5), 4),
        "area": round(arms.get(("area", r["area"]), 0.5), 4),
        "recency": round(rec, 4),
        "score": _mean(r, arms) + rec,
    }


def order(state: dict, rows: list, today: date, rng, prior=PRIOR) -> list[tuple]:
    """rows best first, each with its score parts: [(row, {source, area, recency, score}), ...]."""
    arms = _arms(state, rows, rng, prior)
    scored = [(r, _score(r, arms, today)) for r in rows]
    return sorted(scored, key=lambda x: -x[1]["score"])


def probabilities(state: dict, rows: list, k: int, today: date, rng, samples: int, prior=PRIOR) -> dict:
    """Monte Carlo: item id -> share of `samples` rounds in which it is among the k best. Never 0 for an item (floor 1/samples)."""
    wins = {r["id"]: 0 for r in rows}
    bonus = {r["id"]: _bonus(r, today) for r in rows}
    for _ in range(samples):
        arms = _arms(state, rows, rng, prior)
        for r in sorted(rows, key=lambda r: -(_mean(r, arms) + bonus[r["id"]]))[:k]:
            wins[r["id"]] += 1
    return {i: max(w, 1) / samples for i, w in wins.items()}


def reshow(conn, today: date, days: int = 14, max_shown: int = 3) -> list[dict]:
    """Cards worth another look, best first: shown before, last one answered 'helped', never answered 'no', last shown at least `days` ago,
    shown fewer than max_shown+1 times, still a digest card, not queued, not picked today. Priority = (3 + 0.5 per correct quiz or recall
    answer) / (1 + times shown); ties go to the one shown longest ago, which makes it round robin. No randomness."""
    cut = (today - timedelta(days=days)).isoformat()
    out = []
    for r in conn.execute(
        "SELECT i.id, i.area, i.url, s.name source, COUNT(p.id) shown, MAX(p.date) last FROM item i JOIN source s ON s.id=i.source_id "
        "JOIN pick p ON p.item_id=i.id WHERE TRIM(COALESCE(s.name,''))<>'' AND i.url LIKE 'http%' "
        "AND EXISTS (SELECT 1 FROM item_slide WHERE item_id=i.id) "
        "AND i.id NOT IN (SELECT q.item_id FROM pick q JOIN pick_reserve r ON r.pick_id=q.id) "
        "GROUP BY i.id HAVING MAX(p.date) <= ? AND COUNT(p.id) < ?",
        (cut, max_shown + 1),
    ).fetchall():
        said = [
            x[0]
            for x in conn.execute(
                "SELECT o.helped FROM outcome o JOIN pick p ON p.id=o.pick_id WHERE p.item_id=? AND o.helped IS NOT NULL "
                "ORDER BY p.id, o.id",
                (r["id"],),
            )
        ]
        if not said or said[-1] != "helped" or "no" in said:
            continue
        right = conn.execute(
            "SELECT (SELECT COUNT(*) FROM quiz_answer a JOIN pick p ON p.id=a.pick_id WHERE p.item_id=? AND a.correct=1) + "
            "(SELECT COUNT(*) FROM recall c JOIN pick p ON p.id=c.pick_id WHERE p.item_id=? AND c.correct=1)",
            (r["id"], r["id"]),
        ).fetchone()[0]
        out.append({**dict(r), "priority": (3 + 0.5 * right) / (1 + r["shown"])})
    return sorted(out, key=lambda x: (-x["priority"], x["last"], x["id"]))


def history(conn, item_id: int) -> dict:
    """How often an item was shown and how it did: {times_shown, first, last (dates), helped_count}."""
    r = conn.execute(
        "SELECT COUNT(*) n, MIN(date) first, MAX(date) last FROM pick WHERE item_id=?", (item_id,)
    ).fetchone()
    helped = conn.execute(
        "SELECT COUNT(*) FROM outcome o JOIN pick p ON p.id=o.pick_id WHERE p.item_id=? AND o.helped='helped'",
        (item_id,),
    ).fetchone()[0]
    return {"times_shown": r["n"], "first": r["first"], "last": r["last"], "helped_count": helped}
