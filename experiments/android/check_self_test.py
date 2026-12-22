"""Host check for the ordered self-test runner.

Run with the host build venv:

    /home/jonathan/rbc-android/env/bin/python \
        experiments/android/check_self_test.py

It uses fake phases to check ordering, async completion, failure counting,
exception and timeout handling. It does not open the map or any device data.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402

from self_test import SelfTestRunner  # noqa: E402


def wait_for(predicate, timeout_ms: int = 5000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting for self-test runner")
        QCoreApplication.processEvents(
            QEventLoop.ProcessEventsFlag.AllEvents, 50
        )
        time.sleep(0.005)


def main() -> int:
    app = QCoreApplication.instance() or QCoreApplication([])
    assert app is not None

    events: list[tuple] = []
    finished: list[tuple[int, int]] = []

    def async_ok(done):
        QTimer.singleShot(40, lambda: done(1, 1))

    def never(done):
        pass

    def raises(done):
        raise RuntimeError("boom")

    runner = SelfTestRunner(
        [
            ("storage", lambda done: (2, 0)),
            ("async", async_ok),
            ("error", raises),
            ("fail", lambda done: (1, 2)),
            ("timeout", never),
            ("last", lambda done: (1, 0)),
        ],
        phase_timeout_ms=150,
    )
    runner.phase_started.connect(
        lambda name: events.append(("start", name))
    )
    runner.phase_finished.connect(
        lambda name, passed, failed: events.append(
            ("done", name, passed, failed)
        )
    )
    runner.line.connect(
        lambda name, ok, detail: events.append(("line", name, ok))
    )
    runner.finished.connect(
        lambda passed, failed: finished.append((passed, failed))
    )
    runner.start()
    wait_for(lambda: finished)

    starts = [item[1] for item in events if item[0] == "start"]
    assert starts == [
        "storage",
        "async",
        "error",
        "fail",
        "timeout",
        "last",
    ], starts
    dones = [item for item in events if item[0] == "done"]
    assert dones == [
        ("done", "storage", 2, 0),
        ("done", "async", 1, 1),
        ("done", "error", 0, 1),
        ("done", "fail", 1, 2),
        ("done", "timeout", 0, 1),
        ("done", "last", 1, 0),
    ], dones
    # Exceptions and timeouts emit one FAIL line each.
    fail_lines = [
        item[1] for item in events if item[0] == "line" and item[2] is False
    ]
    assert fail_lines == ["error", "timeout"], fail_lines
    # 2 + 1 + 0 + 1 + 0 + 1 passed, 0 + 1 + 1 + 2 + 1 + 0 failed.
    assert finished == [(5, 5)], finished
    assert runner.running is False

    # A second run must start cleanly with the same order.
    events.clear()
    finished.clear()
    runner.start()
    wait_for(lambda: finished)
    assert finished == [(5, 5)], finished
    print("self-test runner checks passed")
    return 0


if __name__ == "__main__":
    exit_code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # Avoid PySide6 offscreen finalization issues after Qt object use.
    os._exit(exit_code)
