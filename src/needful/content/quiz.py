"""Quiz bank draw and answers. Each item has a bank; a draw picks one question at random (preferring ones not seen
before), and the options are shuffled for display. The client sends back the ORIGINAL option index, so the shuffle
leaks nothing. Answer stats are plain counts (no user id): the weekly review that reads them stays idle until there is
enough data."""

import json
import random

from . import recall


def draw(conn, item_id: int, rng=random, extra_seen=()) -> dict | None:
    rows = conn.execute(
        "SELECT id, q, options FROM quiz_question WHERE item_id=? AND status='active'", (item_id,)
    ).fetchall()
    if not rows:
        return None
    seen = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT question_id FROM quiz_answer WHERE question_id IN "
            "(SELECT id FROM quiz_question WHERE item_id=?)",
            (item_id,),
        )
    }
    seen |= set(extra_seen)
    pool = [r for r in rows if r["id"] not in seen] or list(rows)
    r = rng.choice(pool)
    opts = list(enumerate(json.loads(r["options"])))
    rng.shuffle(opts)
    return {"id": r["id"], "q": r["q"], "options": [{"i": i, "text": t} for i, t in opts]}


def answer(conn, question_id: int, pick_id: int, chosen: int, now, recall_days=recall.DAYS) -> dict | None:
    """Records the answer, marks the post done (and plans its spaced recalls), and returns {correct, right, explanation}; None for junk input."""
    q = conn.execute(
        "SELECT correct, options, explanation, item_id FROM quiz_question WHERE id=?", (question_id,)
    ).fetchone()
    p = conn.execute("SELECT item_id FROM pick WHERE id=?", (pick_id,)).fetchone()
    if (
        not q
        or not p
        or q["item_id"] != p["item_id"]
        or not isinstance(chosen, int)
        or not 0 <= chosen < len(json.loads(q["options"]))
    ):
        return None  # a question that belongs to a different article than the card is refused (the phone sends these through the cloud)
    ok = int(chosen == q["correct"])
    if conn.execute("SELECT 1 FROM quiz_answer WHERE pick_id=? AND question_id=?", (pick_id, question_id)).fetchone():
        # this card's question was already answered (a retry, or answered on the other device): record nothing twice
        return {"correct": bool(ok), "right": q["correct"], "explanation": q["explanation"] or "", "unchanged": True}
    stamp = now.isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO quiz_answer(question_id, pick_id, chosen, correct, at) VALUES (?,?,?,?,?)",
        (question_id, pick_id, chosen, ok, stamp),
    )
    conn.execute(
        "INSERT INTO learn_state(pick_id, state, at) VALUES (?, 'done', ?) "
        "ON CONFLICT(pick_id) DO UPDATE SET state='done', at=excluded.at",
        (pick_id, stamp),
    )
    recall.schedule(conn, pick_id, now.date(), recall_days)
    conn.commit()
    return {"correct": bool(ok), "right": q["correct"], "explanation": q["explanation"] or ""}


def set_state(conn, pick_id: int, state: str, now, recall_days=recall.DAYS) -> bool:
    """done without a question (an item with no valid quiz) or skipped."""
    if state not in ("done", "skipped") or not conn.execute("SELECT 1 FROM pick WHERE id=?", (pick_id,)).fetchone():
        return False
    conn.execute(
        "INSERT INTO learn_state(pick_id, state, at) VALUES (?,?,?) ON CONFLICT(pick_id) DO UPDATE SET "
        "state=excluded.state, at=excluded.at",
        (pick_id, state, now.isoformat(timespec="seconds")),
    )
    if state == "done":
        recall.schedule(conn, pick_id, now.date(), recall_days)
    conn.commit()
    return True
