"""Prints the phone (Android) ActivityWatch bucket layout: bucket count, event counts and FIELD NAMES only, never values.
Run on the laptop:  uv run python scripts\\windows\\aw_android_probe.py
If it says none of android.app_fields exist, put the right field name in config.local.yaml under android.app_fields.
"""

from datetime import datetime

from needful import config
from needful.capture import android
from needful.capture.aw_client import AWClient

s = config.load()
aw = s.cfg.get("activitywatch", {})
try:
    client = AWClient(aw["url"])
    p = android.probe(client, s.cfg, datetime.now())
except Exception as e:  # noqa: BLE001 - the type only
    raise SystemExit(
        f"FAIL  ActivityWatch not reachable ({type(e).__name__}). Is it running, and activitywatch.enabled true?"
    )
print("\n".join(android.format_probe(p)))
print("\n".join(f"{lvl:<5} {txt}" for lvl, txt in android.format_audit(android.audit(client, s.cfg, datetime.now()))))
