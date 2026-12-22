"""Ordered self-test runner for the Android compatibility probe.

The runner runs phases one at a time and keeps a combined pass/fail count.
A phase is a callable that either returns ``(passed, failed)`` (a synchronous
phase) or accepts a ``done(passed, failed)`` callback and calls it later (an
asynchronous phase). An exception or a timeout counts as one failed check and
the runner continues with the next phase.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal


class SelfTestRunner(QObject):
    """Run ordered checks and report combined results."""

    phase_started = Signal(str)
    phase_finished = Signal(str, int, int)
    line = Signal(str, bool, str)
    finished = Signal(int, int)

    def __init__(self, steps, phase_timeout_ms=120000, parent=None):
        super().__init__(parent)
        self._steps = list(steps)
        self._timeout_ms = int(phase_timeout_ms)
        self._index = 0
        self._passed = 0
        self._failed = 0
        self._phase_done = False
        self._current_name = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)
        self.running = False

    def start(self):
        """Start the first phase."""
        if self.running:
            return
        if not self._steps:
            self.finished.emit(0, 0)
            return
        self.running = True
        self._index = 0
        self._passed = 0
        self._failed = 0
        self._run_next()

    def _run_next(self):
        if self._index >= len(self._steps):
            self.running = False
            self.finished.emit(self._passed, self._failed)
            return
        name, func = self._steps[self._index]
        self._current_name = name
        self._phase_done = False
        self.phase_started.emit(name)
        self._timer.start(self._timeout_ms)
        try:
            result = func(self._phase_complete)
        except Exception as exc:
            self._phase_complete_error(f"{type(exc).__name__}: {exc}")
            return
        if (
            not self._phase_done
            and isinstance(result, tuple)
            and len(result) == 2
        ):
            self._phase_complete(int(result[0]), int(result[1]))

    def _next_phase(self):
        self._index += 1
        QTimer.singleShot(0, self._run_next)

    def _phase_complete(self, passed, failed):
        if self._phase_done:
            return
        self._phase_done = True
        self._timer.stop()
        self._passed += int(passed)
        self._failed += int(failed)
        self.phase_finished.emit(
            self._current_name, int(passed), int(failed)
        )
        self._next_phase()

    def _phase_complete_error(self, detail):
        if self._phase_done:
            return
        self._phase_done = True
        self._timer.stop()
        self.line.emit(self._current_name, False, detail)
        self._failed += 1
        self.phase_finished.emit(self._current_name, 0, 1)
        self._next_phase()

    def _on_timeout(self):
        if not self.running or self._phase_done:
            return
        self._phase_complete_error(
            f"timed out after {self._timeout_ms} ms"
        )
