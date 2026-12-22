"""Keeps the app's due jobs running while it stays open. Before this, jobs ran only when the app started and when the scheduled task
called /jobs/run-due (every few hours), so a journal sent from the phone waited until the app was restarted. Each tick only runs jobs
that are due (the cloud sync every 5 minutes, the others on their own longer intervals), skips while another run is working, and one
failure never stops the loop."""
import logging
import threading
import time

from needful import claude_log

log = logging.getLogger("needful.jobs")
BEAT_SECONDS = 1800   # one "still alive" line per half hour: proof in the debug file that the loop kept running


def start(fn, minutes: float) -> threading.Event | None:
    """Calls fn() every `minutes` minutes on a daemon thread until the returned event is set. 0 or less switches it off."""
    if not minutes or minutes <= 0:
        return None
    stop = threading.Event()
    claude_log.note("background_started", minutes=minutes)

    def loop():
        ticks = ran_total = failed = 0
        beat = time.time()
        while not stop.wait(minutes * 60):
            ticks += 1
            try:
                res = fn()
                ran_total += sum(1 for v in res.values() if v == "ran") if isinstance(res, dict) else 0
            except Exception as e:  # noqa: BLE001 - a failed tick is logged by type; the next tick tries again
                failed += 1
                log.error("background jobs failed: %s", type(e).__name__)
                claude_log.error("background_tick_failed", e)
            if time.time() - beat >= BEAT_SECONDS:
                claude_log.note("background_alive", ticks=ticks, jobs_ran=ran_total, failed=failed)
                ticks = ran_total = failed = 0
                beat = time.time()

    threading.Thread(target=loop, daemon=True, name="needful-background-jobs").start()
    return stop


def start_poller(peek, fire, seconds: float) -> threading.Event | None:
    """Every `seconds` seconds asks peek() (one tiny cloud request: is a phone action waiting?) and calls fire() (the real cloud sync) only
    when it says yes. This is what makes a journal saved on the phone reach the laptop in seconds instead of minutes. 0 switches it off.
    A failed peek (offline, no cloud) is logged by type at the first failure and then every 40th, so a long outage is not a wall of lines."""
    if not seconds or seconds <= 0:
        return None
    stop = threading.Event()
    claude_log.note("fast_poll_started", seconds=int(seconds))

    def loop():
        failed = 0
        while not stop.wait(seconds):
            try:
                if peek():
                    claude_log.note("fast_sync")
                    fire()
                failed = 0
            except Exception as e:  # noqa: BLE001
                failed += 1
                if failed == 1 or failed % 40 == 0:
                    claude_log.error("fast_poll_failed", e)
                    claude_log.note("fast_poll_failures", count=failed)

    threading.Thread(target=loop, daemon=True, name="needful-fast-poll").start()
    return stop
