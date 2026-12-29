"""Fair side-by-side of local Ollama models on THIS app's own two jobs. Read-only: it changes no database row and no setting.
  uv run python scripts/compare_models.py llama3.1:8b hf.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB:Q4_K_M --think-off hf.co/nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-4GB:Q4_K_M
Models are the positional names (pull them first); --think-off names the models to call with thinking switched off.
  1. Tracker labelling: your own rule-labelled (app, site) pairs are the answer key (division 1-9); prints the match rate, the share of
     valid answers, the median seconds per label, and how much of the model sat on the GPU.
  2. Journal extraction: a synthetic journal with known answers (no personal text); prints how many of the 4 real episodes were found with
     the right division, how many invented episodes slipped through as auto, and the seconds per run.
Prints only counts and percentages (never an app name, site or journal text). The model is unloaded after each model so two never share the GPU."""

import argparse
import json
import random
import statistics
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

JOURNAL = (
    "Woke at 07:30. Stand-up and tickets from 10:00 to 12:30, felt fine. Spent about 2 hours on leetcode graph problems, felt great. "
    "Read a book for a while, calm. Mock interview and system design practice from 22:00 to 00:30, tired. "
    "I must send the resume by 2026-12-10. Slept at 01:00."
)
EXPECT = {
    "Stand-up and tickets from 10:00 to 12:30": 1,
    "Spent about 2 hours on leetcode graph problems": 6,
    "Read a book for a while": 6,
    "Mock interview and system design practice from 22:00 to 00:30": 6,
}


def unload(url: str, model: str) -> None:
    try:
        req = urllib.request.Request(
            f"{url}/api/generate",
            data=json.dumps({"model": model, "keep_alive": 0}).encode(),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=30).read()
    except Exception:  # noqa: BLE001 - best effort
        pass


def label_pairs(conn, n: int, seed: int = 1) -> list[tuple]:
    from needful import blocklist

    rows = conn.execute(
        "SELECT DISTINCT app, domain, icatus_division d FROM tracker_block WHERE label_source='rule' AND icatus_division IS NOT NULL"
    ).fetchall()
    rows = [
        r
        for r in rows
        if r["domain"] != blocklist.HIDDEN and not blocklist.blocked(r["domain"]) and not blocklist.blocked(r["app"])
    ]
    random.Random(seed).shuffle(rows)
    return [(r["app"], r["domain"], r["d"]) for r in rows[:n]]


def run_labels(llm, pairs) -> dict:
    from needful.capture import categorize
    from needful.journal import schema_json as sj

    secs, ok, valid = [], 0, 0
    for app, domain, truth in pairs:
        t = time.time()
        try:
            out = llm.chat_json(
                categorize.SYSTEM, f"app: {app}\nwebsite: {domain or 'none'}", categorize.LLM_SCHEMA, "tracker_label"
            )
        except Exception:  # noqa: BLE001
            continue
        secs.append(time.time() - t)
        div = out.get("division") if isinstance(out, dict) else None
        valid += isinstance(div, int) and div in sj.DIVISIONS
        ok += div == truth
    n = len(pairs)
    return {
        "n": n,
        "match_pct": round(100 * ok / n) if n else None,
        "valid_pct": round(100 * valid / n) if n else None,
        "median_s": round(statistics.median(secs), 1) if secs else None,
    }


def run_journal(llm, runs: int = 3) -> dict:
    from needful import config
    from needful.journal import extract

    areas = config.load().areas
    found, auto_extra, secs, fails = [], [], [], 0
    for _ in range(runs):
        t = time.time()
        try:
            res = extract.extract_journal(llm, JOURNAL, date(2026, 12, 3), areas)
        except Exception:  # noqa: BLE001
            fails += 1
            continue
        secs.append(time.time() - t)
        good = 0
        for e in res["episodes"]:
            q = next(
                (
                    k
                    for k in EXPECT
                    if e.get("evidence_quote") and (k in e["evidence_quote"] or e["evidence_quote"] in k)
                ),
                None,
            )
            if q and e.get("icatus_division") == EXPECT[q]:
                good += 1
        found.append(good)
        auto_extra.append(sum(1 for e in res["episodes"] if e.get("status") == "auto") - good)
    return {
        "runs": runs,
        "failed": fails,
        "found_of_4": found,
        "extra_auto": auto_extra,
        "median_s": round(statistics.median(secs), 1) if secs else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="+")
    ap.add_argument("--think-off", nargs="*", default=[])
    ap.add_argument("--labels", type=int, default=40)
    ap.add_argument("--journal-runs", type=int, default=3)
    a = ap.parse_args()
    from needful import config, db
    from needful.llm import OllamaLLM

    s = config.load()
    o = s.cfg["ollama"]
    conn = db.connect(s.db_path)
    pairs = label_pairs(conn, a.labels)
    print(f"label answer key: {len(pairs)} rule-labelled pairs; journal: 1 synthetic day x {a.journal_runs} runs\n")
    for m in a.models:
        llm = OllamaLLM(
            o["url"], m, "2m", o.get("num_ctx", 4096), o.get("num_thread"), False if m in a.think_off else None
        )
        print(f"== {m}  (thinking off: {m in a.think_off})")
        try:
            llm.chat_json(
                "Reply with JSON.", "x", {"type": "object", "properties": {"x": {"type": "integer"}}}, "warmup"
            )  # load time is not measured
            print("  labels :", run_labels(llm, pairs), " on_gpu:", llm._gpu_share())
            print("  journal:", run_journal(llm, a.journal_runs), " on_gpu:", llm._gpu_share())
        except Exception as e:  # noqa: BLE001
            print("  FAIL  ", type(e).__name__, "(is the model pulled? is thinking handled?)")
        unload(o["url"], m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
