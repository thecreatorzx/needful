import threading
import time

from needful import config
from needful.jobs import background


def test_the_loop_calls_the_job_repeatedly_survives_a_failure_and_stops_on_request():
    calls = []

    def job():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("first tick fails")

    stop = background.start(job, 0.0005)        # 30 ms
    assert isinstance(stop, threading.Event)
    for _ in range(100):
        if len(calls) >= 3:
            break
        time.sleep(0.02)
    stop.set()
    n = len(calls)
    time.sleep(0.15)
    assert n >= 3 and len(calls) <= n + 1     # kept going after the failure, stopped after the event


def test_zero_minutes_switches_it_off_and_the_default_is_on():
    assert background.start(lambda: None, 0) is None and background.start(lambda: None, -1) is None
    assert config.load().cfg["background_jobs_minutes"] == 2
