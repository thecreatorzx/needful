"""Spaced recall: a card you finished comes back once after a few days and once after about ten, as one question from its quiz bank.
`schedule` is called when a card becomes done; `due` lists what is waiting today; `answer` records it. A wrong answer brings the same
step back once, the next day (steps 11 and 12, never retried again). A correct recall is a weak positive for the card's source and area.
Days are passed in; nothing here reads the clock."""

import json
import random
from datetime import timedelta

from . import rank

DAYS = (2, 10)  # step 1 and step 2, days after the card was finished
RETRY = 10  # a retry of step n is step n+RETRY


def schedule(conn, pick_id: int, day, days=DAYS) -> None:
    """Plans steps 1 and 2 for a done card that has at least one active question. Idempotent; does not commit."""
    row = conn.execute("SELECT item_id FROM pick WHERE id=?", (pick_id,)).fetchone()
    if (
        not row
        or not conn.execute(
            "SELECT 1 FROM quiz_question WHERE item_id=? AND status='active'", (row["item_id"],)
        ).fetchone()
    ):
        return
    for step, n in enumerate(days[:2], 1):
        conn.execute(
            "INSERT OR IGNORE INTO recall(pick_id, step, due) VALUES (?,?,?)",
            (pick_id, step, (day + timedelta(days=int(n))).isoformat()),
        )


def due(conn, today, limit: int = 3, rng=random, horizon_days: int = 0) -> list[dict]:
    """Unanswered recalls due on or before `today` + horizon_days (the phone gets a few days ahead to work offline), oldest first,
    each with its `due` date. The question prefers one this item has not asked before."""
    from . import quiz  # not at the top: quiz imports this module

    out = []
    for r in conn.execute(
        "SELECT r.id recall_id, r.due, r.pick_id, p.item_id, i.title, i.url, s.name publisher FROM recall r JOIN pick p ON p.id=r.pick_id "
        "JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id WHERE r.due<=? AND r.answered_at IS NULL "
        "ORDER BY r.due, r.id LIMIT ?",
        ((today + timedelta(days=horizon_days)).isoformat(), int(limit)),
    ).fetchall():
        asked = [
            x[0]
            for x in conn.execute(
                "SELECT r.question_id FROM recall r JOIN pick p ON p.id=r.pick_id WHERE p.item_id=? AND r.question_id IS NOT NULL",
                (r["item_id"],),
            )
        ]
        q = quiz.draw(conn, r["item_id"], rng, asked)
        if q:
            row = conn.execute("SELECT correct, explanation FROM quiz_question WHERE id=?", (q["id"],)).fetchone()
            out.append(
                {**dict(r), "question": {**q, "correct": row["correct"], "explanation": row["explanation"] or ""}}
            )
    return out


def answer(conn, recall_id: int, question_id: int, chosen: int, now, prior=rank.PRIOR) -> dict | None:
    """-> {correct, right, explanation}, or None when the recall, the question (it must belong to the recall's item) or the option is wrong.
    The first answer is final: a second one changes nothing."""
    r = conn.execute(
        "SELECT r.pick_id, r.step, r.answered_at, p.item_id, i.area, s.name source FROM recall r JOIN pick p ON p.id=r.pick_id "
        "JOIN item i ON i.id=p.item_id JOIN source s ON s.id=i.source_id WHERE r.id=?",
        (recall_id,),
    ).fetchone()
    q = (
        conn.execute(
            "SELECT correct, options, explanation, item_id FROM quiz_question WHERE id=?", (question_id,)
        ).fetchone()
        if isinstance(question_id, int) and not isinstance(question_id, bool)
        else None
    )
    if (
        not r
        or not q
        or q["item_id"] != r["item_id"]
        or not isinstance(chosen, int)
        or isinstance(chosen, bool)
        or not 0 <= chosen < len(json.loads(q["options"]))
    ):
        return None
    ok = chosen == q["correct"]
    res = {"correct": ok, "right": q["correct"], "explanation": q["explanation"] or ""}
    if r["answered_at"]:
        return {**res, "unchanged": True}
    stamp = now.isoformat(timespec="seconds")
    conn.execute(
        "UPDATE recall SET question_id=?, correct=?, answered_at=? WHERE id=?", (question_id, int(ok), stamp, recall_id)
    )
    if ok:
        rank.update(conn, r["source"], r["area"], rank.RECALL_ALPHA, 0.0, now, prior)
    elif r["step"] < RETRY:  # one retry, the next day
        conn.execute(
            "INSERT OR IGNORE INTO recall(pick_id, step, due) VALUES (?,?,?)",
            (r["pick_id"], r["step"] + RETRY, (now.date() + timedelta(days=1)).isoformat()),
        )
    conn.commit()
    return res
