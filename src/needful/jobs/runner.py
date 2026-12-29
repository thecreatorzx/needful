"""Job runner: each job records last_success and runs when older than its max age.

One file lock keeps two runners (app start plus the Task Scheduler ping) from overlapping.
GPU jobs wait while on battery or while the GPU is busy with the user's own work.
"""

import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from needful import claude_log
from needful.jobs import system
from . import system
from needful.logs import describe

log = logging.getLogger("needful.jobs")
STALE_LOCK_SECONDS = 30 * 60


@dataclass
class Job:
    name: str
    fn: Callable  # fn(ctx: dict)
    max_age_minutes: int
    gpu: bool | Callable[[dict], bool] = (
        False  # heavy: waits on battery or a busy GPU; a function of ctx decides per run (e.g. only when a local model is on)
    )


@dataclass
class Env:
    on_battery: Callable[[], bool]
    gpu_busy: Callable[[], bool]


def _pid_alive(pid: int) -> bool:
    """Is that process still running? (os.kill(pid, 0) would TERMINATE it on Windows, so ask the OS instead.)"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def lock_holder(path: Path) -> tuple[int | None, int] | None:
    """(pid, seconds since it was taken) of whoever holds the jobs lock, or None when nobody does."""
    try:
        age = int(time.time() - path.stat().st_mtime)
        txt = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return (int(txt) if txt.isdigit() else None, age)


@contextmanager
def file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        held = lock_holder(path)
        # a run that was killed (app closed or restarted mid-run) leaves the file behind: free it as soon as its owner
        # process is gone, instead of making every later run wait for the 30-minute timeout
        if held and ((held[0] is not None and not _pid_alive(held[0])) or held[1] > STALE_LOCK_SECONDS):
            path.unlink()
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
    except (FileExistsError, PermissionError):
        yield False
        return
    try:
        yield True
    finally:
        os.close(fd)
        path.unlink(missing_ok=True)


def is_due(state, now: datetime, max_age: int) -> bool:
    if state is None or not state["last_success"]:
        return True
    age = now - datetime.fromisoformat(state["last_success"])
    # A success stamped in the FUTURE (the clock or timezone moved back: travel, a clock fix) is not fresh: the job runs now and restamps itself.
    return age < timedelta(0) or age >= timedelta(minutes=max_age)


JOB_LINES = {
    "aw_sync": "Importing the phone's ActivityWatch data (aw-sync)",
    "ingest_tracker": "Reading ActivityWatch",
    "label_unknown": "Labelling new apps and sites with the local model (several per request)",
    "fuse_recent": "Placing your journal against the tracker",
    "compute_needs": "Recomputing needs",
    "fetch_content": "Reading your approved feeds",
    "library_pull": "Downloading new Learn items from your cloud",
    "check_claims": "Checking the claims in Learn articles",
    "sync_cloud": "Syncing with your phone through your cloud",
}


SLOW_JOB_SECONDS = 20


def _phone_pass(jobs: list[Job], ctx: dict, conn=None) -> None:
    """Runs the phone-command job once more (it is quick when nothing is waiting). Never raises."""
    for j in jobs:
        if j.name == "sync_cloud":
            try:
                j.fn(ctx)
                claude_log.note("between_jobs_sync")
            except Exception as e:  # noqa: BLE001
                if conn is not None:
                    conn.rollback()  # drop what the failed pass left half-written, as the main loop does
                claude_log.error("between_jobs_sync_failed", e)
            return


def run_due(
    conn: sqlite3.Connection,
    jobs: list[Job],
    now: datetime,
    env: Env,
    lock_path: Path,
    ctx: dict,
    overrides: dict | None = None,
) -> dict[str, str]:
    with system.background_priority():  # the jobs' own CPU work yields to whatever the user is doing in the foreground
        return _run_due(conn, jobs, now, env, lock_path, ctx, overrides)


def _run_due(
    conn: sqlite3.Connection,
    jobs: list[Job],
    now: datetime,
    env: Env,
    lock_path: Path,
    ctx: dict,
    overrides: dict | None = None,
) -> dict[str, str]:
    """Returns {job: ran | fresh | skipped_battery | skipped_gpu | failed | locked}."""
    result: dict[str, str] = {}
    with file_lock(lock_path) as got:
        if not got:
            claude_log.note("jobs_locked")  # another run is working: this one did nothing
            return {j.name: "locked" for j in jobs}
        for j in jobs:
            max_age = int((overrides or {}).get(j.name, j.max_age_minutes))
            state = conn.execute("SELECT * FROM job_state WHERE name=?", (j.name,)).fetchone()
            if not is_due(state, now, max_age):
                result[j.name] = "fresh"
                continue
            heavy = j.gpu(ctx) if callable(j.gpu) else j.gpu
            if heavy and env.on_battery():
                result[j.name] = "skipped_battery"
                log.info("job %s skipped: on battery", j.name)
                claude_log.note("job_skipped", name=j.name, reason="battery")
                continue
            if heavy and env.gpu_busy():
                result[j.name] = "skipped_gpu"
                log.info("job %s skipped: gpu busy", j.name)
                claude_log.note("job_skipped", name=j.name, reason="gpu_busy")
                continue
            ctx.get("progress", lambda line: None)(JOB_LINES.get(j.name, f"Running {j.name}"))
            stamp = now.isoformat(timespec="seconds")
            conn.execute(
                "INSERT INTO job_state(name, last_attempt, max_age_minutes) VALUES (?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET last_attempt=excluded.last_attempt, "
                "max_age_minutes=excluded.max_age_minutes",
                (j.name, stamp, max_age),
            )
            conn.commit()  # never keep a write transaction open across the job: it may call the model or the network
            t0 = time.time()
            try:
                j.fn(ctx)
                conn.execute("UPDATE job_state SET last_success=?, last_error=NULL WHERE name=?", (stamp, j.name))
                result[j.name] = "ran"
                log.info("job %s ran in %.1fs", j.name, time.time() - t0)
                claude_log.note("job_ran", name=j.name, seconds=time.time() - t0)
            except Exception as e:  # noqa: BLE001  one failing job must not stop the others
                conn.rollback()  # drop whatever the failed job left half-written
                conn.execute(
                    "UPDATE job_state SET last_error=? WHERE name=?", (describe(e)[:200], j.name)
                )  # no message: it can quote the journal
                result[j.name] = "failed"
                log.error("job %s failed after %.1fs: %s", j.name, time.time() - t0, describe(e))
                claude_log.note("job_failed", name=j.name, seconds=time.time() - t0)
                claude_log.error("job_failed", e)
            conn.commit()
            if j.name != "sync_cloud" and time.time() - t0 > SLOW_JOB_SECONDS:
                _phone_pass(jobs, ctx, conn)  # a slow job must not hold a phone action until the whole run is over
    return result
