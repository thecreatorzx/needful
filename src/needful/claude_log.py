"""data/claude_logs.txt: ONE file for the assistant, separate from the app log (logs.py). Delete this module and its
`claude_log.` calls after development; nothing else depends on it.

Counts, timings, reason codes and code locations only. A value is written only if it is a number, a bool, None, or a
short lowercase code (e.g. `not_needs_review`); anything else (journal text, titles, URLs, area names, messages) becomes
`?`. A no-op until configure() is called, so tests and imports never touch the real project folder.
"""

import re
import threading
from datetime import datetime
from pathlib import Path

from needful.logs import describe

MAX_BYTES = 2_000_000
_CODE = re.compile(r"[a-z][a-z0-9_]{0,31}")
_EVENT = re.compile(r"[a-z][a-z0-9_.]{0,47}")
_lock = threading.Lock()
_path: Path | None = None


def configure(root: Path | None) -> None:
    global _path
    _path = None if root is None else Path(root) / "data" / "claude_logs.txt"


def _val(v) -> str:
    if v is None or isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return f"{v:.1f}"
    return v if isinstance(v, str) and _CODE.fullmatch(v) else "?"


def _append(line: str) -> None:
    if _path is None:
        return
    try:
        with _lock:
            _path.parent.mkdir(parents=True, exist_ok=True)
            with open(_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            if _path.stat().st_size > MAX_BYTES:  # keep the newest half
                lines = _path.read_text(encoding="utf-8", errors="replace").splitlines()
                _path.write_text("\n".join(lines[len(lines) // 2 :]) + "\n", encoding="utf-8")
    except OSError:
        pass  # a debugging aid must never break the app


def note(event: str, **kv) -> None:
    ev = event if _EVENT.fullmatch(event) else "bad_event_name"
    _append(f"{datetime.now():%Y-%m-%d %H:%M:%S} app.{ev} " + " ".join(f"{k}={_val(v)}" for k, v in kv.items()))


def error(event: str, exc: BaseException) -> None:
    """Error type chain and code location (logs.describe): never the message."""
    note(event, kind="error")
    _append(
        f"{datetime.now():%Y-%m-%d %H:%M:%S} app.{event if _EVENT.fullmatch(event) else 'bad_event_name'}.where "
        + describe(exc)
    )


def counts(event: str, stats, **kv) -> None:
    """Logs the numeric / boolean values of a stats dict (and any extra codes): the usual way to record what a job did."""
    note(event, **{**{k: v for k, v in (stats or {}).items() if isinstance(v, (int, float, bool))}, **kv})


_PHONE_EV = re.compile(r"[a-z][a-z ]{0,29}")
_PHONE_D = re.compile(r"[A-Za-z0-9_=.:\- ]{0,80}")


_seen_phone: dict = {}  # (t, ev, d) of recent phone lines: a batch the phone sent twice must not be written twice


def phone(entries) -> int:
    """The phone's own event log (event names and codes only, never text), written next to the laptop's lines. Anything odd is dropped."""
    n = 0
    for e in entries[-100:] if isinstance(entries, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("t"), (int, float)) or isinstance(e.get("t"), bool):
            continue
        ev, d = e.get("ev"), e.get("d", "")
        if (
            not isinstance(ev, str)
            or not _PHONE_EV.fullmatch(ev)
            or not isinstance(d, str)
            or not _PHONE_D.fullmatch(d)
        ):
            continue
        k = (e["t"], ev, d)
        if k in _seen_phone:
            continue
        _seen_phone[k] = True
        if len(_seen_phone) > 3000:
            for old in list(_seen_phone)[:1000]:
                del _seen_phone[old]
        try:
            when = datetime.fromtimestamp(e["t"] / 1000)
        except (OverflowError, OSError, ValueError):
            continue
        _append(f"{when:%Y-%m-%d %H:%M:%S} phone.{ev.replace(' ', '_')} {d}".rstrip())
        n += 1
    return n
