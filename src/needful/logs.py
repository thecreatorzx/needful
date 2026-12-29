"""One rotating log file (data/logs/needful.log) plus the console.

Rule: never log journal text, window titles, URLs or exception messages (they can quote the journal).
The user pastes this file back when debugging, so it holds events, counts, timings and error locations only.
Tracebacks are reduced to type + place by SafeFormatter, so even a library's own error log cannot leak a message.
"""

import logging
import re
import sys
import threading
import traceback
import urllib.error
from logging.handlers import RotatingFileHandler
from pathlib import Path

NAMES = ("needful", "uvicorn", "uvicorn.error")  # uvicorn.access is off: it would write query strings
_ODD_BREAKS = str.maketrans({c: " " for c in "\r\x0b\x0c\x1c\x1d\x1e\x85  "})  # keep one record on one line


def _name(e: BaseException) -> str:
    s = type(e).__name__
    errno = getattr(e, "errno", None)
    if isinstance(errno, int) and not isinstance(errno, bool):  # a string errno could be journal text
        s += f"(errno={errno})"
    if isinstance(e, urllib.error.HTTPError):
        s += f"(code={e.code})"
    return s


SAFE_ERR = re.compile(r"^[\w()=<\- ]*(?: at [\w.]+:\d+ in [\w<>.]+)?$")  # what describe() produces


def safe_err(v):
    """A stored error string if it has the describe() shape, else a placeholder (rows from before describe())."""
    return v if v is None or SAFE_ERR.fullmatch(str(v)) else "(old format, hidden)"


def describe(e: BaseException) -> str:
    """Error type chain (e.g. URLError <- ConnectionRefusedError(errno=111)) and where it came from; never the message."""
    parts, cur = [_name(e)], e
    for _ in range(3):
        reason = getattr(cur, "reason", None)
        nxt = reason if isinstance(reason, BaseException) else (cur.__cause__ or cur.__context__)
        if nxt is None:
            break
        parts.append(_name(nxt))
        cur = nxt
    tb = traceback.extract_tb(e.__traceback__)
    mine = [f for f in tb if "src/needful/" in f.filename.replace("\\", "/")]
    f = (mine or tb or [None])[-1]
    where = f" at {Path(f.filename).name}:{f.lineno} in {f.name}" if f else ""
    return " <- ".join(parts) + where


class SafeFormatter(logging.Formatter):
    def formatException(self, ei) -> str:
        return "  " + describe(ei[1]) if ei and ei[1] else ""

    def formatStack(self, stack_info: str) -> str:
        return ""

    def format(self, record: logging.LogRecord) -> str:
        record.exc_text = None  # never reuse a cached full traceback from another formatter
        return super().format(record).translate(_ODD_BREAKS)


class SafeRotatingFileHandler(RotatingFileHandler):
    def doRollover(self) -> None:
        try:
            super().doRollover()
        except OSError:  # Windows refuses to rename a file another process holds open: keep writing to it
            if self.stream is None:
                self.stream = self._open()


def setup(root: Path) -> Path:
    d = root / "data" / "logs"
    d.mkdir(parents=True, exist_ok=True)
    path = d / "needful.log"
    fmt = SafeFormatter("%(asctime)s %(levelname)s [%(process)d] %(name)s %(message)s")
    fh = SafeRotatingFileHandler(path, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    for n in NAMES:
        lg = logging.getLogger(n)
        lg.handlers = [fh, sh]  # replaces uvicorn's own handlers (run() passes log_config=None)
        lg.setLevel(logging.INFO)
        lg.propagate = False
    return path


def _claude(event: str, exc) -> None:
    try:
        from needful import claude_log  # imported late: claude_log imports this module

        claude_log.error(event, exc)
    except Exception:  # noqa: BLE001 - a debugging aid must never raise inside a crash handler
        pass


def install_hooks() -> None:
    """Crashes outside the web request path (startup, threads) go to the log too, as type + place only."""
    log = logging.getLogger("needful.crash")
    default = sys.excepthook

    def on_main(t, v, tb):
        if issubclass(t, KeyboardInterrupt):
            return default(t, v, tb)
        log.critical("uncaught: %s", describe(v))
        _claude("crash", v)

    def on_thread(a):
        log.critical("uncaught in thread %s: %s", a.thread.name if a.thread else "?", describe(a.exc_value))
        _claude("thread_crash", a.exc_value)

    sys.excepthook = on_main
    threading.excepthook = on_thread
