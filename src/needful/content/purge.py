"""Removes library items from this laptop cleanly: every row that depends on an item goes in one transaction, in the order the
foreign keys need. Used by scripts/reset_library.py now, and by a takedown request later."""

DEPENDENT = (  # (table, how to find its rows for the items being removed)
    (
        "quiz_answer",
        "question_id IN (SELECT id FROM quiz_question WHERE item_id IN ({ids})) OR pick_id IN (SELECT id FROM pick WHERE item_id IN ({ids}))",
    ),
    ("learn_state", "pick_id IN (SELECT id FROM pick WHERE item_id IN ({ids}))"),
    ("outcome", "pick_id IN (SELECT id FROM pick WHERE item_id IN ({ids}))"),
    ("pick", "item_id IN ({ids})"),
    ("quiz_question", "item_id IN ({ids})"),
    ("item_slide", "item_id IN ({ids})"),
    ("item_digest", "item_id IN ({ids})"),
    ("item_trust", "item_id IN ({ids})"),
    ("item_claim", "item_id IN ({ids})"),
    ("validation", "item_id IN ({ids})"),
    ("triage", "item_id IN ({ids})"),
)


def library_item_ids(conn) -> list[int]:
    return [r[0] for r in conn.execute("SELECT id FROM item WHERE type='digest'")]


def remove_items(conn, item_ids: list[int]) -> dict:
    """Deletes the items and everything that points at them; returns row counts per table. Other items are untouched."""
    ids = [int(i) for i in item_ids]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    counts = {}
    with conn:
        for table, where in DEPENDENT:
            n = where.count("{ids}")
            cur = conn.execute(f"DELETE FROM {table} WHERE {where.format(ids=marks)}", ids * n)
            counts[table] = cur.rowcount
        conn.execute(f"UPDATE item SET duplicate_of=NULL WHERE duplicate_of IN ({marks})", ids)
        counts["item"] = conn.execute(f"DELETE FROM item WHERE id IN ({marks})", ids).rowcount
    return counts
