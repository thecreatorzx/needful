"""M2 check. Prints PASS/FAIL/INFO lines with counts and minutes only: no app names, titles or URLs."""

import sys
from datetime import datetime, timedelta

from needful import config
from needful.capture import aw_blocks, categorize, ingest
from needful.capture.aw_client import AWClient
from needful.journal.store import journal_day


def show(status: str, name: str, detail: str = "") -> None:
    print(f"{status:<5} {name:<28} {detail}", flush=True)


s = config.load()
hour = s.cfg.get("day_start_hour", 4)
try:
    client = AWClient(s.cfg["activitywatch"]["url"])
    buckets = client.buckets()
except Exception as e:  # noqa: BLE001
    show("INFO", "aw_reachable", f"ActivityWatch not reachable ({type(e).__name__}); skipped")
    sys.exit(0)
kinds = {
    t: sum(1 for b in buckets.values() if b.get("type") == t) for t in ("currentwindow", "afkstatus", "web.tab.current")
}
show("PASS", "aw_reachable", f"buckets={len(buckets)}")
show("PASS" if kinds["currentwindow"] else "FAIL", "aw_window_bucket", f"count={kinds['currentwindow']}")
show("PASS" if kinds["afkstatus"] else "FAIL", "aw_afk_bucket", f"count={kinds['afkstatus']}")
show("INFO", "aw_web_bucket", f"count={kinds['web.tab.current']} (needed only for per-site labels)")
enabled = s.cfg["activitywatch"].get("enabled")
show("PASS" if enabled else "FAIL", "aw_enabled_in_config", f"enabled={enabled}")

rules = categorize.load_rules(s.root / "category_rules.yaml", s.areas)
label = lambda app, dom: (lambda h: (h[0], h[1], "rule") if h else None)(categorize.rule_label(rules, app, dom))  # noqa: E731
today = journal_day(datetime.now(), hour)
bl = s.cfg.get("blocks", {})
for day in (today - timedelta(days=1), today):
    for dev, segs in ingest.day_segments(client, buckets, day, hour).items():
        raw = aw_blocks.active_minutes(segs)
        blocks = aw_blocks.build_blocks(segs, label, bl.get("max_gap_minutes", 5), bl.get("min_minutes", 5))
        by: dict[str, float] = {}
        for b in blocks:
            by[b["area"] or "unlabeled_yet"] = by.get(b["area"] or "unlabeled_yet", 0) + b["minutes"]
        total = sum(by.values())
        show("INFO", f"aw_raw_active {day}", f"minutes={raw:.0f}  (compare with ActivityWatch dashboard Active time)")
        show(
            "PASS" if total <= raw + 0.5 else "FAIL",
            f"aw_blocks {day}",
            f"blocks={len(blocks)} minutes={total:.0f} " + " ".join(f"{k}={v:.0f}" for k, v in sorted(by.items())),
        )
