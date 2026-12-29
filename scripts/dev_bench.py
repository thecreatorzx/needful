"""Dev bench (Linux box, no Ollama): boots the REAL laptop app in an isolated home with a stand-in for the local model (it reads the times
out of the journal text and takes about 14 s, like the real one). Use with `node cloud/devserver.mjs 8799` and the phone app served by it
(http://127.0.0.1:8799, token dev-owner-token-0123456789abcdef, any passphrase equal to the one below). Everything the owner types is
entered through the apps; only automatic sources (model, routine items, tracker) are stand-ins.
Usage: python scripts/dev_bench.py <empty home dir>   (the home needs copies of config.yaml, areas.yaml, category_rules.yaml, feeds.yaml,
android_rules.yaml and a config.local.yaml with server.port 8790, cloud.url http://127.0.0.1:8799, activitywatch.enabled false,
android: {sync_dir: null, sync_command: null}). Never shipped to the laptop's real data."""

import os, re, sys, time

HOME = sys.argv[1]
os.environ.update(
    NEEDFUL_HOME=HOME,
    NEEDFUL_CLOUD_TOKEN="dev-owner-token-0123456789abcdef",
    NEEDFUL_SYNC_PASSPHRASE="bench passphrase one two",
)
from needful import config, db, profile
from needful.api import main


class StubLLM:
    def __init__(self, *a, **k):
        pass

    def chat_json(self, system, user, schema, purpose):
        if purpose == "journal_extract":
            time.sleep(14)
            m = re.search(r"(\d{1,2}:\d{2}) to (\d{1,2}:\d{2})", user)
            a, b = (m.group(1), m.group(2)) if m else ("09:00", "10:00")
            quote = re.search(r"[^.\n]*" + re.escape(a) + r"[^.\n]*", user)
            return {
                "day": {"wake": None, "sleep": None, "energy": 3, "mood": 3, "note": None},
                "episodes": [
                    {
                        "start": a.zfill(5),
                        "end": b.zfill(5),
                        "stated_text": None,
                        "activity": "studied DSA graph problems",
                        "icatus_division": 6,
                        "feeling": 1,
                        "energy": 3,
                        "inferred_fields": [],
                        "evidence_quote": quote.group(0).strip() if quote else "x",
                    }
                ],
                "commitments": [],
            }
        return {}

    def __getattr__(self, name):
        raise AttributeError(name)


main.OllamaLLM = StubLLM

# Fake clock: the app's "now" is the real time plus the number of days written in <home>/clock_days (default 0; fractions allowed).
# Change the file while the app runs to test things that happen days later (recall due in 2 days, a stale snapshot) through the real screens.
_real_create_app = main.create_app


def _create_app(*a, **k):
    from datetime import datetime, timedelta

    def clock():
        try:
            days = float(open(HOME + "/clock_days").read().strip() or 0)
        except (OSError, ValueError):
            days = 0.0
        return datetime.now() + timedelta(days=days)

    k.setdefault("now", clock)
    return _real_create_app(*a, **k)


main.create_app = _create_app
# no seeding: the profile, journals and everything else are entered through the app itself
sys.argv = ["needful"]
main.run()
