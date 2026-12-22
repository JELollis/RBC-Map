"""Regression checks for the opt-in reporter credit (chosen in the reporting opt-in
dialog).

Reports carry a ``credit`` name only while the user opted in, the name is the
one they chose (a saved character or a typed main), and it stays within the
API's 64-character field limit.
"""

from __future__ import annotations

from typing import Any
import ast
import logging
import os
import pathlib
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, Signal  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from entry_point import main_path, module_assignments  # noqa: E402

MAIN = main_path()
TREE = ast.parse(MAIN.read_text(encoding="utf-8"))
MODULE_NAMES = {"clean_report_credit"}
MODULE_CONSTANTS = {
    "REPORT_CREDIT_MAX_LEN",
    "REPORT_CREDIT_EXPLANATION",
    "REPORTING_CONSENT_TEXT",
    "REPORT_LOCATION_URL",
    "REPORT_TIMEOUT",
}
METHODS = (
    "_load_report_credit",
    "save_report_credit",
    "_save_report_credit_locked",
    "_finish_report_credit_save",
    "_report_credit_off_marker",
    "_write_report_credit_off_marker",
    "_set_report_credit_choice",
    "_start_report_credit_save",
    "_on_report_credit_saved",
    "_shown_report_credit",
    "_ask_reporting_consent",
    "_apply_consent_credit",
    "_save_credit_off_now",
    "_flush_reports",
    "_release_reports",
)


def _namespace(conn: sqlite3.Connection, dialog_cls=QDialog) -> dict[str, Any]:
    # noinspection DuplicatedCode
    nodes: list[ast.stmt] = [
        n
        for n in TREE.body
        if isinstance(n, ast.FunctionDef) and n.name in MODULE_NAMES
    ]
    nodes.extend(module_assignments(TREE, MODULE_CONSTANTS))
    assert len(nodes) == len(MODULE_NAMES) + len(MODULE_CONSTANTS), (
        "report credit helpers missing"
    )
    # noinspection DuplicatedCode
    cls = next(
        n
            for n in TREE.body
            if isinstance(n, ast.ClassDef) and n.name == "RBCCommunityMap"
    )
    methods = [
        n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in METHODS
    ]
    missing = set(METHODS) - {m.name for m in methods if isinstance(m, ast.FunctionDef)}
    assert len(methods) == len(METHODS), f"missing methods: {missing}"
    posts = []
    queued = []  # report threads started but not yet run

    def _thread(target, **_kwargs):
        return SimpleNamespace(start=lambda: queued.append(target))

    namespace: dict[str, Any] = {
        "logging": logging,
        "os": os,
        "datetime": datetime,
        "timezone": timezone,
        "DB_PATH": None,
        "VERSION_NUMBER": "test",
        "sqlite3": SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error),
        "requests": SimpleNamespace(
            post=lambda url, json, timeout: (
                    posts.append(json)
                    or SimpleNamespace(status_code=200, raise_for_status=lambda: None)
            ),
            HTTPError=type("HTTPError", (Exception,), {}),
            RequestException=Exception,
        ),
        "threading": SimpleNamespace(Thread=_thread, Lock=threading.Lock),
        "Qt": Qt,
        "QDialog": dialog_cls,
        "QVBoxLayout": QVBoxLayout,
        "QHBoxLayout": QHBoxLayout,
        "QLabel": QLabel,
        "QCheckBox": QCheckBox,
        "QComboBox": QComboBox,
        "QPushButton": QPushButton,
        "QMessageBox": Mock(),
        "QWidget": QWidget,
        "QScrollArea": QScrollArea,
        "QFrame": QFrame,
        "QStyle": QStyle,
        "posts": posts,
        "queued": queued,
    }
    exec(
        compile(ast.Module(body=nodes + methods, type_ignores=[]), str(MAIN), "exec"),
        namespace,
    )
    return namespace


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute(
        "CREATE TABLE settings (setting_name TEXT PRIMARY KEY, setting_value TEXT)"
    )
    return conn


# noinspection PyUnusedParameter
def _window(namespace: dict, conn: sqlite3.Connection):
    attrs = {name: namespace[name] for name in METHODS}
    attrs["report_credit_saved"] = Signal(bool, bool, int)
    window = type("Window", (QDialog,), attrs)()
    window.location_reporting_enabled = True
    window.client_id = "client"
    window.characters = [
        {"name": "Thrall One"},
        {"name": "Main Vamp"},
        {"name": "Thrall One"},
    ]
    window.selected_character = {"name": "Thrall One"}
    window._report_send_lock = threading.Lock()
    window._credit_save_lock = threading.Lock()
    window._credit_db_lock = threading.Lock()
    window._credit_save_seq = 0
    window._credit_applied_seq = 0
    window._credit_commit = (0, False)
    window._credit_failed_activation_seq = 0
    window._credit_marker_lock = threading.Lock()
    window._credit_opt_out_held = False
    window._credit_pending_choice = (False, "")
    # noinspection PyProtectedMember
    window.report_credit_choice = window._load_report_credit()
    window._seen_buildings = set()
    return window


@contextmanager
def _expect_no_credit_writes(window):
    """A committed opt-out must not retry either persistence path."""
    marker_write = Mock(return_value=False)
    db_write = Mock(return_value=False)
    with patch.multiple(
            window,
            _write_report_credit_off_marker=marker_write,
            _save_credit_off_now=db_write,
    ):
        yield
        marker_write.assert_not_called()
        db_write.assert_not_called()


def _settings(conn: sqlite3.Connection) -> dict:
    return dict(
        conn.execute("SELECT setting_name, setting_value FROM settings").fetchall()
    )


def check_defaults_and_cleaning() -> None:
    """Verify default credit preferences and character name normalization."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.report_credit_choice == (False, ""), "credit must start off"

    # A stored name alone is not an opt-in.
    conn.execute("INSERT INTO settings VALUES ('report_credit', 'Main Vamp')")
    # noinspection PyProtectedMember
    assert window._load_report_credit() == (False, "Main Vamp")

    clean = ns["clean_report_credit"]
    assert clean("  Main   Vamp \n") == "Main Vamp"
    assert clean(None) == "" and clean(5) == ""
    assert len(clean("x" * 200)) == ns["REPORT_CREDIT_MAX_LEN"] == 64

    consent = ns["REPORTING_CONSENT_TEXT"]
    assert (
            "credit your reports below" in consent
            and "never includes your character" not in consent
    )
    assert "published" in ns["REPORT_CREDIT_EXPLANATION"]


def _opt_in(window) -> None:
    """Settings → Contribute Discovered Locations: the consent dialog's credit part."""
    # noinspection PyProtectedMember
    agreed, enabled, name = window._ask_reporting_consent(
        "Contribute Discovered Locations",
        "Agree?",
        "I Agree",
        "Cancel",
        agree_is_default=False,
    )
    if agreed:
        # noinspection PyProtectedMember
        window._apply_consent_credit(enabled, name)


def _send_all(ns: dict) -> None:
    while ns["queued"]:
        ns["queued"].pop(0)()


def check_payload_carries_credit_only_when_opted_in() -> None:
    """Omit the character name unless the player explicitly enables credit."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    # noinspection PyProtectedMember
    real_flush = window._flush_reports

    # noinspection PyMissingOrEmptyDocstring
    def flush_and_send(reports):
        real_flush(reports)
        _send_all(ns)

    window._flush_reports = flush_and_send
    report = [
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ]

    # noinspection PyProtectedMember
    window._flush_reports(report)
    assert "credit" not in ns["posts"][-1]["reports"][0], "no credit before opting in"

    assert window.save_report_credit(True, "  Main  Vamp ")
    assert _settings(conn) == {
        "report_credit_enabled": "1",
        "report_credit": "Main Vamp",
    }
    # noinspection PyProtectedMember
    window._flush_reports(report)
    assert ns["posts"][-1]["reports"][0]["credit"] == "Main Vamp"

    # Turning it off keeps the name for next time but stops sending it.
    assert window.save_report_credit(False, "Main Vamp")
    assert _settings(conn) == {
        "report_credit_enabled": "0",
        "report_credit": "Main Vamp",
    }
    # noinspection PyProtectedMember
    window._flush_reports(report)
    assert "credit" not in ns["posts"][-1]["reports"][0]
    # noinspection PyProtectedMember
    assert window._load_report_credit() == (False, "Main Vamp")

    # Opting in without a name is not an opt-in.
    assert window.save_report_credit(True, "   ")
    assert window.report_credit_choice == (False, "")

    # Reporting off still sends nothing at all.
    window.save_report_credit(True, "Main Vamp")
    window.location_reporting_enabled = False
    count = len(ns["posts"])
    # noinspection PyProtectedMember
    window._flush_reports(report)
    assert len(ns["posts"]) == count


def check_settings_read_at_send_time() -> None:
    """CWE-367: a batch built before the user changes a setting is sent with
    the setting as it is when the request goes out."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    report = [
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ]
    window.save_report_credit(True, "Main Vamp")

    # noinspection PyProtectedMember
    window._flush_reports(report)  # batch built while credit is on
    window.save_report_credit(False, "Main Vamp")
    _send_all(ns)
    assert "credit" not in ns["posts"][-1]["reports"][0], (
        "credit turned off before send must not be sent"
    )

    # noinspection PyProtectedMember
    window._flush_reports(report)  # batch built while credit is off
    window.save_report_credit(True, "Other Main")
    _send_all(ns)
    assert "credit" not in ns["posts"][-1]["reports"][0], (
        "a sighting batched with credit off stays uncredited"
    )

    # noinspection PyProtectedMember
    window._flush_reports(report)  # batched for "Other Main", renamed before send
    window.save_report_credit(True, "Third Main")
    _send_all(ns)
    assert "credit" not in ns["posts"][-1]["reports"][0], (
        "a renamed credit never lands on an older batch"
    )

    # noinspection PyProtectedMember
    window._flush_reports(report)  # unchanged choice is sent
    _send_all(ns)
    assert ns["posts"][-1]["reports"][0]["credit"] == "Third Main"

    count = len(ns["posts"])
    # noinspection PyProtectedMember
    window._flush_reports(report)  # reporting turned off before send
    window.location_reporting_enabled = False
    _send_all(ns)
    assert len(ns["posts"]) == count, "nothing is sent once reporting is off"


def check_save_waits_for_send_in_flight() -> None:
    """CWE-367/362: a credit save waits for a request already being sent, and
    once it returns no later request carries the old choice."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    report = [
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ]
    window.save_report_credit(True, "Main Vamp")

    started, release = threading.Event(), threading.Event()
    sent = []

    # noinspection PyMissingOrEmptyDocstring,PyUnusedParameter
    def slow_post(url, json, timeout):
        sent.append(json)
        started.set()
        assert release.wait(5), "test timed out"
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None)

    ns["requests"].post = slow_post
    # noinspection PyProtectedMember
    window._flush_reports(report)
    sender = threading.Thread(target=lambda: _send_all(ns))
    sender.start()
    assert started.wait(5), "the send never started"

    saver = threading.Thread(
        target=lambda: window.save_report_credit(False, "Other Main")
    )
    saver.start()
    saver.join(0.3)
    assert saver.is_alive(), "the save must wait for the request in flight"
    release.set()
    sender.join(5)
    saver.join(5)
    assert not saver.is_alive() and window.report_credit_choice == (False, "Other Main")
    assert sent[0]["reports"][0]["credit"] == "Main Vamp", (
        "the request in flight began before the save"
    )

    # noinspection PyProtectedMember
    window._flush_reports(report)  # after the save returned
    _send_all(ns)
    assert "credit" not in sent[-1]["reports"][0], (
        "no request after the save carries a name"
    )
    assert "Other Main" not in str(sent), "a disabled name is never sent"


def check_failed_opt_out_still_stops_credit() -> None:
    """Turning credit off takes effect even when the database can't save it."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        window = _window(ns, conn)
        assert window.save_report_credit(True, "Main Vamp")
        marker = Path(tmp) / "report_credit_off"
        report = [
            {
                "cls": "shop",
                "name": "Interesting Times",
                "col": "Buzzard",
                "row": "76th",
            }
        ]

        good_sqlite = ns["sqlite3"]
        ns["sqlite3"] = SimpleNamespace(
            connect=Mock(side_effect=sqlite3.Error("database is locked")),
            Error=sqlite3.Error,
        )
        assert window.save_report_credit(True, "Other Main") is False
        assert window.report_credit_choice == (True, "Main Vamp"), (
            "a failed opt-in or rename changes nothing"
        )
        assert window.save_report_credit(False, "Main Vamp") is False
        assert window.report_credit_choice == (False, "Main Vamp"), (
            "a failed opt-out still applies now"
        )
        assert marker.exists(), "and is recorded beside the database"
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert "credit" not in ns["posts"][-1]["reports"][0]

        ns["sqlite3"] = (
            good_sqlite  # the database still says on: the marker wins at restart
        )
        # noinspection PyProtectedMember
        assert window._load_report_credit() == (False, "Main Vamp")
        assert window.save_report_credit(True, "Main Vamp")  # a saved choice clears it
        # noinspection PyProtectedMember
        assert not marker.exists() and window._load_report_credit() == (
            True,
            "Main Vamp",
        )


def check_saves_apply_in_order_and_opt_out_is_durable() -> None:
    """Codex on #69: overlapping saves keep the user's order, and an opt-out
    is on disk before its worker runs, so closing the app can't lose it."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        window = _window(ns, conn)
        marker = Path(tmp) / "report_credit_off"

        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main Vamp")  # earlier: opt in
        # noinspection PyProtectedMember
        window._start_report_credit_save(False, "Main Vamp")  # later: opt out
        assert marker.exists(), "the opt-out is recorded before any worker runs"
        later, earlier = ns["queued"].pop(), ns["queued"].pop()
        later()
        assert (
                window.report_credit_choice == (
            False,
            "Main Vamp"
        ) and not marker.exists()
        )
        earlier()  # the superseded opt-in arrives last and must be skipped
        assert window.report_credit_choice == (False, "Main Vamp")
        assert _settings(conn)["report_credit_enabled"] in (0, "0")

        # Codex on #69: an older save already past its sequence check must not
        # clear the marker a newer opt-out wrote.
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main Vamp")
        older = ns["queued"].pop()
        # noinspection PyProtectedMember
        real_set = window._set_report_credit_choice

        # noinspection PyMissingOrEmptyDocstring
        def opt_out_meanwhile(enabled, name):
            real_set(enabled, name)
            if not ns["queued"]:
                # noinspection PyProtectedMember
                window._start_report_credit_save(False, "Main Vamp")

        window._set_report_credit_choice = opt_out_meanwhile
        older()
        window._set_report_credit_choice = real_set
        assert marker.exists(), "the newer opt-out's marker survives the older save"
        # noinspection PyProtectedMember
        assert window._load_report_credit()[0] is False
        _send_all(ns)
        assert (
                window.report_credit_choice == (
            False,
            "Main Vamp"
        ) and not marker.exists()
        )

        # CodeRabbit on #69: opt out, then an opt-in whose save fails; the
        # skipped opt-out must still keep live reports uncredited.
        window.save_report_credit(True, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(False, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        ns["sqlite3"] = SimpleNamespace(
            connect=Mock(side_effect=sqlite3.Error("database is locked")),
            Error=sqlite3.Error,
        )
        _send_all(ns)
        ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
        report = [
            {
                "cls": "shop",
                "name": "Interesting Times",
                "col": "Buzzard",
                "row": "76th",
            }
        ]
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert "credit" not in ns["posts"][-1]["reports"][0], (
            "the opt-out holds for live reports"
        )
        # noinspection PyProtectedMember
        assert marker.exists() and window._load_report_credit()[0] is False
        warn = ns["QMessageBox"].warning
        warn.reset_mock()
        # noinspection PyProtectedMember
        window._on_report_credit_saved(False, True, window._credit_save_seq)
        assert (
                "stays off" in warn.call_args[0][2]
                and "restart" not in warn.call_args[0][2]
        )
        assert "shared without a name" in warn.call_args[0][2]
        window.location_reporting_enabled = False  # CodeRabbit on #85: sharing is off
        warn.reset_mock()
        # noinspection PyProtectedMember
        window._on_report_credit_saved(False, True, window._credit_save_seq)
        assert (
                "stays off" in warn.call_args[0][2] and "shared" not in warn.call_args[
            0
        ][2]
        )
        window.location_reporting_enabled = True
        marker.unlink()  # CodeRabbit: the opt-out was never recorded anywhere
        warn.reset_mock()
        # noinspection PyProtectedMember
        window._on_report_credit_saved(False, True, window._credit_save_seq)
        assert "after a restart" in warn.call_args[0][2]
        # noinspection PyProtectedMember
        window._write_report_credit_off_marker()
        warn.reset_mock()
        # noinspection PyProtectedMember
        window._on_report_credit_saved(False, False, window._credit_save_seq - 1)
        warn.assert_not_called()  # a superseded failure says nothing
        assert window.save_report_credit(True, "Main B")  # a saved opt-in lifts it
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert ns["posts"][-1]["reports"][0]["credit"] == "Main B"

        # CodeRabbit on #69: a superseded opt-out still reaches the database,
        # so a later failed opt-in can't leave the old opt-in saved.
        window.save_report_credit(True, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(False, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        marker.unlink()  # as if the opt-out marker couldn't be written
        ns["queued"].pop(0)()  # the superseded opt-out
        assert _settings(conn)["report_credit_enabled"] in (0, "0")
        ns["sqlite3"] = SimpleNamespace(
            connect=Mock(side_effect=sqlite3.Error("database is locked")),
            Error=sqlite3.Error,
        )
        ns["queued"].pop(0)()  # the opt-in fails
        ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
        if marker.exists():
            marker.unlink()
        # noinspection PyProtectedMember
        assert window._load_report_credit()[0] is False, (
            "off at restart from the database alone"
        )
        assert window.save_report_credit(True, "Main A")

        # Codex on #69: same, but the failing opt-in runs first.
        # noinspection PyProtectedMember
        window._start_report_credit_save(False, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        marker.unlink()
        older, newer = ns["queued"].pop(0), ns["queued"].pop(0)
        ns["sqlite3"] = SimpleNamespace(
            connect=Mock(side_effect=sqlite3.Error("database is locked")),
            Error=sqlite3.Error,
        )
        newer()
        ns["sqlite3"] = SimpleNamespace(connect=lambda _: conn, Error=sqlite3.Error)
        older()
        if marker.exists():
            marker.unlink()
        # noinspection PyProtectedMember
        assert window._load_report_credit()[0] is False, (
            "the opt-out still reaches the database"
        )
        assert window.save_report_credit(True, "Main A")

        # Devin on #69: no credit while a save is pending, and a reopened
        # dialog shows the pending choice, not the old one.
        window.save_report_credit(True, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        report = [
            {
                "cls": "shop",
                "name": "Interesting Times",
                "col": "Buzzard",
                "row": "76th",
            }
        ]
        # noinspection PyProtectedMember
        window._flush_reports(report)
        ns["queued"].pop()()  # the report sends before the save applies
        assert "credit" not in ns["posts"][-1]["reports"][0], (
            "no credit while a save is pending"
        )
        # noinspection PyProtectedMember
        assert window._credit_pending_choice == (True, "Main B")
        ns["queued"].pop()()  # the rename applies
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert ns["posts"][-1]["reports"][0]["credit"] == "Main B"

        # Closed mid-save: the worker never runs, but the opt-out holds at restart.
        window.save_report_credit(True, "Main Vamp")
        # noinspection PyProtectedMember
        window._start_report_credit_save(False, "Main Vamp")
        ns["queued"].clear()
        # noinspection PyProtectedMember
        assert window._load_report_credit() == (False, "Main Vamp")


def check_reopened_dialog_shows_pending_choice() -> None:
    """Devin on #69: reopening during a pending rename starts from the new name."""
    conn = _db()
    seen = {}

    # noinspection PyMissingOrEmptyDocstring
    class Peek(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            # noinspection PyUnresolvedReferences
            seen["name"] = self.findChild(QComboBox).currentText()
            # noinspection PyUnresolvedReferences
            seen["on"] = self.findChild(QCheckBox).isChecked()
            return QDialog.DialogCode.Rejected

    ns = _namespace(conn, Peek)
    window = _window(ns, conn)
    window.save_report_credit(True, "Main A")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main B")  # still pending
    _opt_in(window)
    assert seen == {"name": "Main B", "on": True}, seen
    _send_all(ns)

    # CodeRabbit on #69: after an opt-out and a failed opt-in, the dialog
    # shows credit off, so pressing Save can't quietly turn it back on.
    # noinspection PyProtectedMember
    window._start_report_credit_save(False, "Main B")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main C")
    good_sqlite = ns["sqlite3"]
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.Error("database is locked")),
        Error=sqlite3.Error,
    )
    _send_all(ns)
    ns["sqlite3"] = good_sqlite
    # noinspection PyProtectedMember
    assert window._credit_opt_out_held
    _opt_in(window)
    assert seen["on"] is False, seen

    # Devin on #69: a pending opt-in after a held opt-out shows as on.
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main C")
    _opt_in(window)
    assert seen == {"name": "Main C", "on": True}, seen
    _send_all(ns)


def check_dialog_save_does_not_block_ui() -> None:
    """Devin: Save must not freeze the map while a report is mid-send."""
    conn = _db()

    # noinspection PyMissingOrEmptyDocstring
    class TurnOff(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            # noinspection PyUnresolvedReferences
            self.findChild(QCheckBox).setChecked(False)
            return QDialog.DialogCode.Accepted

    ns = _namespace(conn, TurnOff)
    ns["threading"] = threading  # real threads for this check
    window = _window(ns, conn)
    window.save_report_credit(True, "Main Vamp")
    started, release = threading.Event(), threading.Event()

    # noinspection PyMissingOrEmptyDocstring,PyUnusedParameter
    def slow_post(url, json, timeout):
        started.set()
        assert release.wait(5), "test timed out"
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None)

    ns["requests"].post = slow_post
    # noinspection PyProtectedMember
    window._flush_reports([
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ])
    assert started.wait(5)
    began = time.monotonic()
    _opt_in(window)  # Save while the report is in flight
    assert time.monotonic() - began < 0.5, "Save returned to the event loop at once"
    # noinspection PyProtectedMember
    assert window._credit_save_thread.is_alive(), "the save waits off the Qt thread"
    release.set()
    # noinspection PyProtectedMember
    window._credit_save_thread.join(5)
    assert window.report_credit_choice == (False, "Main Vamp")


def check_worker_exception_settles_save() -> None:
    """AUD-073: an unexpected error in the save worker still settles the save,
    warns the user and keeps the name out of the log, so later saves work."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    # noinspection PyProtectedMember
    real_save = window._save_report_credit_locked

    # noinspection PyMissingOrEmptyDocstring
    def boom(*_args, **_kwargs):
        raise TypeError("Main Vamp")  # the message must not reach the log

    window._save_report_credit_locked = boom
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main Vamp")
    records = []
    handler = logging.Handler()
    handler.emit = records.append
    logging.getLogger().addHandler(handler)
    try:
        _send_all(ns)
    finally:
        logging.getLogger().removeHandler(handler)
    # noinspection PyProtectedMember
    assert window._credit_applied_seq == window._credit_save_seq, (
        "the failed save is settled"
    )
    assert window.report_credit_choice == (False, "")
    assert records and all("Main Vamp" not in r.getMessage() for r in records), (
        "name kept out of the log"
    )
    QApplication.processEvents()
    ns["QMessageBox"].warning.assert_called_once()

    # A superseded opt-out whose write raises is logged, not fatal.
    # noinspection PyProtectedMember
    window._start_report_credit_save(False, "Main Vamp")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main Vamp")
    window._save_report_credit_locked = real_save
    superseded = ns["queued"].pop(0)
    window._save_report_credit_locked = boom
    superseded()
    window._save_report_credit_locked = real_save
    _send_all(ns)
    assert window.report_credit_choice == (True, "Main Vamp"), (
        "the next save credits again"
    )
    # noinspection PyProtectedMember
    window._flush_reports([
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ])
    _send_all(ns)
    assert ns["posts"][-1]["reports"][0].get("credit") == "Main Vamp", ns["posts"][-1]

    # CodeRabbit on #70: an error after the new choice was applied is not
    # reported as "not changed", since reports already carry the new name.
    ns["QMessageBox"].warning.reset_mock()
    # noinspection PyProtectedMember
    real_set = window._set_report_credit_choice

    failures = [TypeError("late")]

    # noinspection PyMissingOrEmptyDocstring
    def apply_then_fail(enabled, name):
        real_set(enabled, name)
        if failures:
            raise failures.pop()

    window._set_report_credit_choice = apply_then_fail
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main Two")
    _send_all(ns)
    window._set_report_credit_choice = real_set
    assert window.report_credit_choice == (True, "Main Two")
    QApplication.processEvents()
    ns["QMessageBox"].warning.assert_not_called()

    # Codex on #70: an opt-out then an opt-in to the same name whose save
    # fails before the commit must warn, not count as saved because the old
    # in-memory choice happens to match.
    # noinspection PyProtectedMember
    window._start_report_credit_save(False, "Main Two")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main Two")
    good_sqlite = ns["sqlite3"]
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=TypeError("early")), Error=sqlite3.Error
    )
    _send_all(ns)
    ns["sqlite3"] = good_sqlite
    # noinspection PyProtectedMember
    assert window._credit_opt_out_held, "the opt-out still holds"
    QApplication.processEvents()
    ns["QMessageBox"].warning.assert_called_once()


def check_consent_dialog_fits_short_screen() -> None:
    """Devin on #71: with a short screen the text scrolls and the buttons stay
    visible; Buffy: on a narrow screen the dialog fits the width too."""
    seen = {}

    # noinspection PyMissingOrEmptyDocstring
    class ShortScreen(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def screen(self):
            geometry = SimpleNamespace(height=lambda: 360, width=lambda: 360)
            # noinspection PyTypeChecker
            return SimpleNamespace(availableGeometry=lambda: geometry)

        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            self.show()
            QApplication.processEvents()
            scroll = self.findChild(QScrollArea)
            agree = next(
                b for b in self.findChildren(QPushButton) if b.text() == "I Agree"
            )
            seen["dialog"] = self.height()
            seen["width"] = self.width()
            # noinspection PyUnresolvedReferences
            seen["scrolls"] = scroll.widget().height() > scroll.viewport().height()
            seen["agree_bottom"] = agree.mapTo(self, agree.rect().bottomLeft()).y()
            return QDialog.DialogCode.Rejected

    conn = _db()
    ns = _namespace(conn, ShortScreen)
    window = _window(ns, conn)
    _opt_in(window)
    assert seen["dialog"] <= 360 - 40, seen
    assert seen["width"] <= 360 - 40, seen
    assert seen["scrolls"], "the terms scroll instead of pushing the buttons off screen"
    assert seen["agree_bottom"] < seen["dialog"], seen


def check_consent_baseline_is_what_was_shown() -> None:
    """CodeRabbit on #71: a pending rename that fails while the dialog is open
    leaves the older name settled, so agreeing to the name the dialog showed
    saves it (Codex); an opt-out held only in memory is retried."""
    conn = _db()
    state = {}

    # noinspection PyMissingOrEmptyDocstring
    class SettleWhileOpen(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            # noinspection PyUnresolvedReferences
            state["shown"] = self.findChild(QComboBox).currentText()
            _send_all(state["ns"])  # the pending rename finishes (and fails) meanwhile
            return QDialog.DialogCode.Accepted

    ns = state["ns"] = _namespace(conn, SettleWhileOpen)
    window = _window(ns, conn)
    window.save_report_credit(True, "Main A")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main B")  # pending
    good_sqlite = ns["sqlite3"]
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.Error("locked")), Error=sqlite3.Error
    )
    _opt_in(window)
    ns["sqlite3"] = good_sqlite
    assert state["shown"] == "Main B"
    # Codex on #71: the failed rename left Main A settled, so agreeing to what
    # the dialog showed saves Main B instead of resuming with Main A.
    assert len(ns["queued"]) == 1, "the shown name is saved, not skipped"
    _send_all(ns)
    assert window.report_credit_choice == (True, "Main B")

    # Opt-out held only in memory (database and marker both failed): agreeing
    # with credit still unchecked retries it.
    window._credit_opt_out_held = True
    window.report_credit_choice = (False, "Main A")

    # noinspection PyMissingOrEmptyDocstring
    class AgreeAsShown(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            return QDialog.DialogCode.Accepted

    ns2 = _namespace(conn, AgreeAsShown)
    for name in (
            "_shown_report_credit",
            "_ask_reporting_consent",
            "_apply_consent_credit",
    ):
        setattr(window, name, ns2[name].__get__(window))
    ns2["queued"] = ns["queued"]
    _opt_in(window)
    assert ns["queued"], "an unsaved opt-out is saved again"
    _send_all(ns)
    assert _settings(conn)["report_credit_enabled"] in (0, "0")


def check_consent_opt_out_saved_before_sharing() -> None:
    """CodeRabbit on #71: with no marker on disk, an opt-out chosen in the
    consent dialog reaches the database before sharing is turned on, even if
    the worker cannot save (the app is killed first)."""
    conn = _db()

    # noinspection PyMissingOrEmptyDocstring
    class UncheckCredit(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            # noinspection PyUnresolvedReferences
            self.findChild(QCheckBox).setChecked(False)
            return QDialog.DialogCode.Accepted

    ns = _namespace(conn, UncheckCredit)
    window = _window(ns, conn)
    window.save_report_credit(True, "Main A")
    window._write_report_credit_off_marker = lambda: False  # marker can't be written
    _opt_in(window)
    assert ns["queued"], "the full save still runs on the worker"
    stored = _settings(conn)
    assert stored["report_credit_enabled"] in (0, "0"), (
        "opt-out stored before the worker runs"
    )
    assert stored["report_credit"] == "Main A", "the name is kept for next time"

    # Buffy on #71: an unexpected error in that save must not stop sharing
    # from turning on (the caller turns it on right after).
    _send_all(ns)
    window.save_report_credit(True, "Main A")
    window._save_credit_off_now = Mock(side_effect=RuntimeError("boom"))
    _opt_in(window)
    # noinspection PyProtectedMember
    assert window._save_credit_off_now.called and ns["queued"]


def check_old_save_cannot_undo_opt_out() -> None:
    """CodeRabbit on #71: a save already past its sequence check must not write
    the old enabled name after the fallback opt-out row, or a restart could
    share again with the credit the user just turned off."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    assert _settings(conn) == {"report_credit_enabled": "1", "report_credit": "Main A"}

    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main B")  # a rename, still unsaved
    # noinspection PyProtectedMember
    older_seq = window._credit_save_seq
    # noinspection PyProtectedMember
    window._apply_consent_credit(False, "Main A")  # what the dialog's opt-out does
    assert _settings(conn)["report_credit_enabled"] in (0, "0"), (
        "the opt-out row is written"
    )

    # The older rename was already past its check when the opt-out arrived.
    # noinspection PyProtectedMember
    assert window._save_report_credit_locked(True, "Main B", older_seq) is False
    assert _settings(conn)["report_credit_enabled"] in (0, "0"), (
        "the opt-out is not undone"
    )
    _send_all(ns)
    # noinspection PyProtectedMember
    assert window._load_report_credit()[0] is False, (
        "off at restart from the database alone"
    )
    assert window.report_credit_choice[0] is False


def check_opt_out_without_storage_keeps_sharing_off() -> None:
    """CodeRabbit on #71: sharing does not start when the credit opt-out could
    be stored neither in the marker file nor in the database, or a restart
    would share again with the credit the user just unchecked."""
    import tempfile

    # noinspection DuplicatedCode
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    good = ns["sqlite3"]
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.Error("database is locked")),
        Error=sqlite3.Error,
    )

    # DB_PATH is None, so the marker cannot be written either.
    # noinspection PyProtectedMember
    assert window._apply_consent_credit(False, "Main A") is False
    assert _settings(conn)["report_credit_enabled"] == "1", (
        "nothing durable was written"
    )

    # A writable marker makes the same opt-out durable without the row.
    with tempfile.TemporaryDirectory() as tmp:
        ns["DB_PATH"] = pathlib.Path(tmp) / "rbc_map_data.db"
        # noinspection PyProtectedMember
        assert window._apply_consent_credit(False, "Main A") is True
        assert (pathlib.Path(tmp) / "report_credit_off").exists()
        # noinspection PyProtectedMember
        assert window._apply_consent_credit(True, "Main A") is True

    ns["sqlite3"] = good
    _send_all(ns)


def check_stale_dialog_name_is_saved(tmp: str) -> None:
    """Codex on #71: a rename that fails while the dialog is open leaves the
    older name settled, so accepting the name the dialog showed saves it again
    instead of resuming sharing that credits the older name."""
    conn = _db()
    ns = _namespace(conn)
    ns["DB_PATH"] = pathlib.Path(tmp) / "rbc_map_data.db"
    window = _window(ns, conn)
    report = [
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ]
    assert window.save_report_credit(True, "Main A")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main B")  # the dialog shows Main B
    good = ns["sqlite3"]
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.Error("database is locked")),
        Error=sqlite3.Error,
    )
    _send_all(ns)  # the rename fails
    ns["sqlite3"] = good
    assert window.report_credit_choice == (True, "Main A"), "the older name is settled"
    # noinspection PyProtectedMember
    assert window._credit_save_seq == window._credit_applied_seq

    window._consent_dialog_credit = (True, "Main B")  # what the dialog showed
    # noinspection PyProtectedMember
    assert window._apply_consent_credit(True, "Main B") is True
    assert len(ns["queued"]) == 1, "the shown name is saved again, not skipped"
    # noinspection PyProtectedMember
    assert window._load_report_credit()[0] is False, (
        "a restart before the save cannot load Main A"
    )

    # noinspection PyProtectedMember
    window._flush_reports(report)
    ns["queued"].pop()()  # the report goes out while the rename is pending
    assert "credit" not in ns["posts"][-1]["reports"][0], "the older name is never sent"
    ns["queued"].pop(0)()  # the rename applies
    # noinspection PyProtectedMember
    assert window._load_report_credit() == (True, "Main B")
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    assert ns["posts"][-1]["reports"][0]["credit"] == "Main B"


def check_consent_does_not_rearm_marker_after_commit() -> None:
    """Accept a committed rename while a report still delays the live choice."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main B")
    # noinspection PyProtectedMember
    apply_live_choice = window._set_report_credit_choice
    write_marker = Mock(return_value=False)
    window._write_report_credit_off_marker = write_marker

    # noinspection PyMissingOrEmptyDocstring
    def accept_before_live_choice_changes(enabled, name):
        assert window.report_credit_choice == (True, "Main A")
        # noinspection PyProtectedMember
        assert window._load_report_credit() == (True, "Main B")
        # noinspection PyProtectedMember
        assert window._apply_consent_credit(True, "Main B") is True
        apply_live_choice(enabled, name)

    window._set_report_credit_choice = accept_before_live_choice_changes
    _send_all(ns)
    write_marker.assert_not_called()
    assert window.report_credit_choice == (True, "Main B")


def check_failed_credit_rename_holds_credit_off() -> None:
    """CodeRabbit on #82: agreeing to share with a renamed credit must not
    leave reports going out under the older stored name when the rename
    can't be saved. Credit is held off (in memory and in the marker) instead;
    sharing itself is left alone, so no other writer can race the rollback."""
    import tempfile
    from pathlib import Path

    report = [
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ]
    locked = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.Error("database is locked")),
        Error=sqlite3.Error,
    )
    with tempfile.TemporaryDirectory() as tmp:
        # noinspection DuplicatedCode
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        marker = Path(tmp) / "report_credit_off"
        window = _window(ns, conn)
        good = ns["sqlite3"]
        assert window.save_report_credit(True, "Main A")

        # Consent accepted with Main B; the caller turns sharing on; the save fails.
        window.location_reporting_enabled = False
        window._consent_dialog_credit = (True, "Main B")
        # noinspection PyProtectedMember
        window.location_reporting_enabled = window._apply_consent_credit(True, "Main B")
        assert len(ns["queued"]) == 1
        ns["sqlite3"] = locked
        _send_all(ns)
        ns["sqlite3"] = good
        assert window.report_credit_choice == (True, "Main A"), (
            "the older name is still settled"
        )
        # noinspection PyProtectedMember
        assert window._credit_opt_out_held and marker.exists(), (
            "credit is held off, durably"
        )
        assert window.location_reporting_enabled is True, "sharing is not touched"
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert "credit" not in ns["posts"][-1]["reports"][0], "Main A is never sent"
        # noinspection PyProtectedMember
        assert window._load_report_credit()[0] is False, "and stays off after a restart"
        # noinspection PyProtectedMember
        assert window._shown_report_credit() == (False, "Main A"), (
            "the next dialog shows it off"
        )

        # A later successful save lifts the hold and the marker.
        # noinspection PyProtectedMember
        window._consent_dialog_credit = window._shown_report_credit()
        # noinspection PyProtectedMember
        assert window._apply_consent_credit(True, "Main B") is True
        _send_all(ns)
        # noinspection PyProtectedMember
        assert not window._credit_opt_out_held and not marker.exists()
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert ns["posts"][-1]["reports"][0]["credit"] == "Main B"

    # Re-accepting a still-pending name starts no new save; if that pending
    # save then fails, credit is still held off (no consent seq to re-arm).
    with tempfile.TemporaryDirectory() as tmp:
        # noinspection DuplicatedCode
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        marker = Path(tmp) / "report_credit_off"
        window = _window(ns, conn)
        good = ns["sqlite3"]
        assert window.save_report_credit(True, "Main A")
        window._consent_dialog_credit = (True, "Main B")
        # noinspection PyProtectedMember
        assert window._apply_consent_credit(True, "Main B") is True
        assert len(ns["queued"]) == 1
        # noinspection PyProtectedMember
        window._consent_dialog_credit = window._shown_report_credit()  # pending Main B
        # noinspection PyProtectedMember
        assert window._apply_consent_credit(True, "Main B") is True
        assert len(ns["queued"]) == 1, "the pending save is reused"
        ns["sqlite3"] = locked
        _send_all(ns)
        ns["sqlite3"] = good
        # noinspection PyProtectedMember
        assert window._credit_opt_out_held and marker.exists()
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert "credit" not in ns["posts"][-1]["reports"][0]

    # The marker can't be written: credit is held off in memory only, and
    # the warning says it may come back after a restart.
    with tempfile.TemporaryDirectory() as tmp:
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        window = _window(ns, conn)
        good = ns["sqlite3"]
        assert window.save_report_credit(True, "Main A")
        window._write_report_credit_off_marker = lambda: False
        window._consent_dialog_credit = (True, "Main B")
        window.location_reporting_enabled = False
        # noinspection PyProtectedMember
        if window._apply_consent_credit(True, "Main B"):
            window.location_reporting_enabled = True
        assert len(ns["queued"]) == 1
        # noinspection PyProtectedMember
        seq = window._credit_save_seq
        ns["sqlite3"] = locked
        _send_all(ns)
        ns["sqlite3"] = good
        # noinspection PyProtectedMember
        assert window._credit_opt_out_held
        warn = Mock()
        ns["QMessageBox"] = SimpleNamespace(warning=warn)
        # noinspection PyProtectedMember
        window._on_report_credit_saved(False, True, seq)
        message = warn.call_args[0][2]
        assert "stays off" in message and "restart" in message, message
        assert window.location_reporting_enabled is False
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert not ns["posts"], (
            "a failed rename without a durable guard must not start sharing"
        )

    # A failure that a newer save already superseded changes nothing: the
    # newer save decides.
    with tempfile.TemporaryDirectory() as tmp:
        # noinspection DuplicatedCode
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        marker = Path(tmp) / "report_credit_off"
        window = _window(ns, conn)
        good = ns["sqlite3"]
        assert window.save_report_credit(True, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        # noinspection PyProtectedMember
        old_seq = window._credit_save_seq
        failing_run = ns["queued"].pop(0)
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main C")
        ns["sqlite3"] = locked
        failing_run()  # superseded: skipped before it writes
        ns["sqlite3"] = good
        # noinspection PyProtectedMember
        assert old_seq < window._credit_save_seq
        # noinspection PyProtectedMember
        assert not window._credit_opt_out_held and not marker.exists()
        _send_all(ns)
        assert window.report_credit_choice == (True, "Main C")


def check_failed_rename_hold_waits_for_report_in_flight() -> None:
    """A failed rename settles only after a report already in flight finishes.

    Marker writes do not hold the send lock, so they don't wait for the POST.
    """
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    post_started, release_post = threading.Event(), threading.Event()
    real_post = ns["requests"].post

    # noinspection PyMissingOrEmptyDocstring
    def paused_post(url, json, timeout):
        post_started.set()
        release_post.wait(10)
        return real_post(url, json, timeout)

    emitted = []
    window.report_credit_saved.connect(
        lambda *a: emitted.append(a), Qt.ConnectionType.DirectConnection
    )
    marker_writes = []
    window._write_report_credit_off_marker = lambda: marker_writes.append(True) or True
    good = ns["sqlite3"]
    workers = []
    try:
        ns["requests"].post = paused_post
        # noinspection PyProtectedMember
        window._flush_reports([
            {
                "cls": "shop",
                "name": "Interesting Times",
                "col": "Buzzard",
                "row": "76th",
            }
        ])
        workers.append(threading.Thread(target=ns["queued"].pop(), daemon=True))
        workers[-1].start()
        assert post_started.wait(5), "the report never reached its POST"
        # noinspection PyProtectedMember
        assert window._report_send_lock.locked()
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        ns["sqlite3"] = SimpleNamespace(
            connect=Mock(side_effect=sqlite3.Error("database is locked")),
            Error=sqlite3.Error,
        )
        workers.append(threading.Thread(target=ns["queued"].pop(), daemon=True))
        workers[-1].start()
        deadline = time.monotonic() + 5
        while not marker_writes and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker_writes, "the hold's marker write waited for the POST"
        time.sleep(0.2)  # room for a save that doesn't wait to settle early
        # noinspection PyProtectedMember
        assert window._report_send_lock.locked()
        # noinspection PyProtectedMember
        assert window._credit_applied_seq != window._credit_save_seq, (
            "save settled during the POST"
        )
        assert not emitted, "save reported back during the POST"
        release_post.set()
        for worker in workers:
            worker.join(5)
        assert not any(worker.is_alive() for worker in workers)
        # noinspection PyProtectedMember
        assert window._credit_applied_seq == window._credit_save_seq
        assert emitted and emitted[-1][0] is False, emitted
        # noinspection PyProtectedMember
        assert window._credit_opt_out_held
    finally:
        release_post.set()
        ns["sqlite3"] = good
        ns["requests"].post = real_post


def check_batch_built_during_hold_stays_uncredited() -> None:
    """A batch made while credit is held off is not credited by a later save.

    CodeRabbit on #85: the batch must record the credit in effect, not the
    raw choice, or a successful save of the old name would credit it.
    """
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main B")
    good = ns["sqlite3"]
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.Error("database is locked")),
        Error=sqlite3.Error,
    )
    window._write_report_credit_off_marker = lambda: True
    ns["queued"].pop()()  # the rename fails: credit is held off
    ns["sqlite3"] = good
    # noinspection PyProtectedMember
    assert window._credit_opt_out_held and window.report_credit_choice == (
        True,
        "Main A",
    )
    report = [
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ]
    # noinspection PyProtectedMember
    window._flush_reports(report)
    held_batch = ns["queued"].pop()
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main A")
    # noinspection PyProtectedMember
    window._flush_reports(report)
    pending_batch = ns["queued"].pop()  # batched while that save is pending
    ns["queued"].pop()()  # the old name saves and lifts the hold
    # noinspection PyProtectedMember
    assert not window._credit_opt_out_held and window.report_credit_choice == (
        True,
        "Main A",
    )
    held_batch()
    assert "credit" not in ns["posts"][-1]["reports"][0], (
        "a batch made while held off got credit"
    )
    pending_batch()
    assert "credit" not in ns["posts"][-1]["reports"][0], (
        "a batch made during a pending save got credit"
    )
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    assert ns["posts"][-1]["reports"][0]["credit"] == "Main A"


def check_failed_rename_does_not_block_send_during_newer_opt_out() -> None:
    """A report can go out uncredited while a newer opt-out writes its marker."""
    from contextlib import contextmanager

    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    # noinspection PyProtectedMember
    window._start_report_credit_save(True, "Main B")
    failed_rename = ns["queued"].pop()
    window._save_report_credit_locked = Mock(return_value=False)
    # noinspection PyProtectedMember
    real_marker_lock = window._credit_marker_lock

    # noinspection PyMissingOrEmptyDocstring
    def write_marker():
        # noinspection PyProtectedMember
        assert not window._report_send_lock.locked(), (
            "rename stalls sends during the opt-out write"
        )
        report = [
            {
                "cls": "shop",
                "name": "Interesting Times",
                "col": "Buzzard",
                "row": "76th",
            }
        ]
        # noinspection PyProtectedMember
        window._flush_reports(report)
        ns["queued"].pop()()
        assert "credit" not in ns["posts"][-1]["reports"][0]
        return True

    # noinspection PyMissingOrEmptyDocstring
    @contextmanager
    def opt_out_before_marker_acquisition():
        # Let the newer opt-out take the marker lock before the failed rename.
        window._credit_marker_lock = real_marker_lock
        # noinspection PyProtectedMember
        window._start_report_credit_save(False, "Main A")
        with real_marker_lock:
            yield

    window._write_report_credit_off_marker = Mock(side_effect=write_marker)
    window._credit_marker_lock = opt_out_before_marker_acquisition()
    failed_rename()
    # noinspection PyProtectedMember
    window._write_report_credit_off_marker.assert_called_once_with()


def check_superseded_failed_save_does_not_hold_credit_off() -> None:
    """A save that was replaced while it waited for the database returns False,
    but that is not a failure of the user's current choice: only the latest
    save may hold credit off."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        marker = Path(tmp) / "report_credit_off"
        window = _window(ns, conn)
        ns["posts"].clear()
        assert window.save_report_credit(True, "Main A")
        assert not marker.exists()

        # noinspection PyUnusedParameter
        def _replaced_while_waiting(enabled, name, seq=None):
            # A newer Save landed between the worker's first sequence check and
            # the re-check under the settings lock, so this one is skipped.
            # noinspection PyProtectedMember
            window._credit_save_seq += 1
            return False

        # noinspection PyProtectedMember
        real_save = window._save_report_credit_locked
        window._save_report_credit_locked = _replaced_while_waiting
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        _send_all(ns)
        # noinspection PyProtectedMember
        assert window._credit_opt_out_held is False, "a replaced save is not a failure"
        assert not marker.exists(), "and writes no opt-out marker"

        # The newer save the sequence stands for is what settles the choice.
        window._save_report_credit_locked = real_save
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main A")
        _send_all(ns)
        # noinspection PyProtectedMember
        assert window._credit_applied_seq == window._credit_save_seq

        # Reports carry the settled credit, not the abandoned rename.
        report = [
            {
                "cls": "shop",
                "name": "Interesting Times",
                "col": "Buzzard",
                "row": "76th",
            }
        ]
        # noinspection PyProtectedMember
        window._seen_buildings.add(("shop", "Interesting Times", "Buzzard|76th"))
        # noinspection PyProtectedMember
        window._flush_reports(report)
        _send_all(ns)
        assert ns["posts"][-1]["reports"][0]["credit"] == "Main A"


def check_stuck_marker_fails_enable_save() -> None:
    """CodeRabbit on #85: a save that enables credit but cannot remove the
    credit-off marker must not report success — the marker would turn credit
    off at the next start while this session credited reports."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        window = _window(ns, conn)
        marker = Path(tmp) / "report_credit_off"
        marker.mkdir()  # os.remove on a directory fails: the marker cannot be cleared
        assert window.save_report_credit(True, "Main A") is False
        # noinspection PyProtectedMember
        assert window._credit_opt_out_held is True
        marker.rmdir()
        assert _window(ns, conn).report_credit_choice == (False, "Main A"), (
            "marker removal alone cannot enable credit"
        )
        assert window.save_report_credit(True, "Main A") is True
        # noinspection PyProtectedMember
        assert window._load_report_credit() == (True, "Main A")
        marker.mkdir()
        assert (
                window.save_report_credit(False, "Main A") is True
        )  # SQLite alone can store an opt-out


def check_delayed_opt_out_preserves_committed_name() -> None:
    """Prevent a delayed opt-out from overwriting a newer saved name."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        conn = _db()
        ns = _namespace(conn)
        ns["DB_PATH"] = Path(tmp) / "rbc_map_data.db"
        window = _window(ns, conn)
        # noinspection PyProtectedMember
        window._start_report_credit_save(False, "Main A")
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        older, newer = ns["queued"].pop(0), ns["queued"].pop(0)
        marker = Path(tmp) / "report_credit_off"
        marker.unlink()
        marker.mkdir()  # SQLite can commit, but os.remove cannot clear this marker.
        results = []
        window.report_credit_saved.connect(lambda *args: results.append(args))

        newer()
        # noinspection PyProtectedMember
        assert results == [(False, True, window._credit_save_seq)]
        # noinspection PyProtectedMember
        assert window._load_report_credit() == (False, "Main B")
        older()
        # noinspection PyProtectedMember
        assert window._load_report_credit() == (False, "Main B"), (
            "the committed name survives restart"
        )
        # noinspection PyProtectedMember
        assert window._shown_report_credit() == (False, "Main B"), (
            "the dialog keeps the newer name"
        )
        assert marker.is_dir()
        marker.rmdir()
        assert _window(ns, conn).report_credit_choice == (False, "Main B")
        QApplication.processEvents()
        warning = ns["QMessageBox"].warning.call_args.args[2]
        assert "until it is saved" in warning and "restart" not in warning

        # A retry that clears the marker but cannot activate credit must also
        # leave the stored name disabled.
        # noinspection PyProtectedMember
        window._write_report_credit_off_marker()
        conn.executescript(
            """
                        CREATE TRIGGER reject_credit_enable BEFORE UPDATE ON settings
                        WHEN NEW.setting_name = 'report_credit_enabled' AND
                        NEW.setting_value = '1'
                        BEGIN SELECT RAISE(ABORT, 'could not enable credit'); END;
                    """
        )
        assert window.save_report_credit(True, "Main B") is False
        assert not marker.exists()
        assert _window(ns, conn).report_credit_choice == (False, "Main B")
        # Exercise the consent worker too. Its failed activation has already
        # recorded credit off, even if neither fallback write is available.
        # noinspection PyProtectedMember
        assert window._write_report_credit_off_marker()
        # noinspection PyProtectedMember
        window._start_report_credit_save(True, "Main B")
        # noinspection PyProtectedMember
        seq = window._credit_save_seq
        # noinspection PyProtectedMember
        finish = window._finish_report_credit_save

        consent_results = []

        # noinspection PyMissingOrEmptyDocstring
        def consent_before_ack(*args, **kwargs):
            assert not marker.exists()
            # noinspection PyProtectedMember
            assert window._credit_applied_seq != seq
            with _expect_no_credit_writes(window):
                # noinspection PyProtectedMember
                consent_results.append(window._apply_consent_credit(False, "Main B"))
            # noinspection PyProtectedMember
            assert window._shown_report_credit() == (False, "Main B"), (
                "the dialog keeps the unchecked answer"
            )
            return finish(*args, **kwargs)

        with patch.multiple(window, _finish_report_credit_save=consent_before_ack):
            ns["queued"].pop()()
        assert consent_results == [True]
        # noinspection PyProtectedMember
        assert window._credit_save_seq == seq and results[-1] == (False, True, seq)
        assert not marker.exists()
        # noinspection PyProtectedMember
        assert window._credit_opt_out_held
        assert _window(ns, conn).report_credit_choice == (False, "Main B")
        with _expect_no_credit_writes(window):
            # noinspection PyProtectedMember
            assert window._apply_consent_credit(False, "Main B")
        assert not ns["queued"], "a committed opt-out needs no new save"
        # noinspection PyProtectedMember
        assert window._shown_report_credit() == (False, "Main B")

        conn.execute("DROP TRIGGER reject_credit_enable")
        assert window.save_report_credit(True, "Main B") is True
        assert _window(ns, conn).report_credit_choice == (True, "Main B")
        # That direct save replaced the failed activation's stored opt-out, so
        # an unchecked answer now has to save credit off again.
        # noinspection PyProtectedMember
        assert window._apply_consent_credit(False, "Main B")
        ns["queued"].pop()()
        assert _window(ns, conn).report_credit_choice == (False, "Main B")


def check_unchecked_credit_saves_no_name() -> None:
    """Devin on #71: with credit unchecked the name box is only a prefill, so
    agreeing must not store that character and offer it next time."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.report_credit_choice == (False, ""), "nothing stored yet"
    window._consent_dialog_credit = (False, "Thrall One")  # prefilled, shown off
    # noinspection PyProtectedMember
    assert window._apply_consent_credit(False, "Thrall One") is True
    assert not ns["queued"], "an unchecked credit starts no save"
    assert _settings(conn) == {}, "no character name was stored"


def check_db_lock_serializes_overlapping_writes() -> None:
    """CodeRabbit on #71: the settings lock, not only the sequence guard, keeps
    a save and the fallback opt-out from interleaving. Records the database
    writes themselves, so a correct save may still return after the opt-out."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    # noinspection PyProtectedMember
    seq = window._credit_save_seq  # still current, so the guard will not skip

    writes: list[int] = []
    entered, release = threading.Event(), threading.Event()
    paused = []

    # noinspection PyMissingOrEmptyDocstring
    class RecordingConn:
        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
        def execute(self, sql, params=()):
            value = None
            if params and len(params) >= 2 and params[0] == "report_credit_enabled":
                value = params[1]  # the parameterized settings write
            elif not params and "report_credit_enabled" in sql:
                value = 0  # the literal opt-out row
            if value is not None:
                writes.append(value)
                if value == 1 and not paused:
                    paused.append(True)  # pause the save inside its own write
                    entered.set()
                    assert release.wait(5), "test timed out"
            return conn.execute(sql, params)

        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
        def commit(self):
            conn.commit()

        # noinspection PyMethodMayBeStatic,PyMissingOrEmptyDocstring
        def cursor(self):
            return conn.cursor()

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    ns["sqlite3"] = SimpleNamespace(
        connect=lambda _: RecordingConn(), Error=sqlite3.Error
    )

    # noinspection PyMissingOrEmptyDocstring
    def older() -> None:
        # noinspection PyProtectedMember
        window._save_report_credit_locked(True, "Main B", seq)

    saver = threading.Thread(target=older)
    saver.start()
    assert entered.wait(5), "the save never reached its write"

    # noinspection PyProtectedMember
    writer = threading.Thread(target=window._save_credit_off_now)
    writer.start()
    writer.join(0.2)
    assert writer.is_alive(), "the opt-out waits for the lock, not the report send"
    assert writes == [1], "the opt-out must not write while the save holds the lock"

    release.set()
    saver.join(5)
    writer.join(5)
    assert writes == [1, 0], writes
    assert _settings(conn)["report_credit_enabled"] in (0, "0"), (
        "the opt-out is the last word"
    )


def check_failed_credit_read_saves_the_off_it_shows() -> None:
    """CodeRabbit on #71: when the credit read fails the dialog shows off as a
    fallback, so agreeing stores that opt-out instead of treating it as
    unchanged and letting an older enabled name come back at restart."""
    # noinspection DuplicatedCode
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    assert window.save_report_credit(True, "Main A")
    good = ns["sqlite3"]
    ns["sqlite3"] = SimpleNamespace(
        connect=Mock(side_effect=sqlite3.Error("database is locked")),
        Error=sqlite3.Error,
    )
    # noinspection PyProtectedMember
    assert window._load_report_credit() == (False, ""), "a failed read shows off"
    # noinspection PyProtectedMember
    assert window._credit_read_failed is True
    ns["sqlite3"] = good
    window.report_credit_choice = (False, "")  # what the failed read left in effect

    # noinspection PyProtectedMember
    assert window._apply_consent_credit(False, "") is True
    assert len(ns["queued"]) == 1, "the off that was shown is saved, not skipped"
    _send_all(ns)
    assert _settings(conn)["report_credit_enabled"] in (0, "0")


# noinspection PyMissingOrEmptyDocstring
def check_dialog() -> None:
    seen = {}

    # noinspection PyMissingOrEmptyDocstring
    class ScriptedDialog(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            combo = self.findChild(QComboBox)
            box = self.findChild(QCheckBox)
            save = next(
                b for b in self.findChildren(QPushButton) if b.text() == "I Agree"
            )
            seen["labels"] = [label.text() for label in self.findChildren(QLabel)]
            # noinspection PyUnresolvedReferences
            seen["items"] = [combo.itemText(i) for i in range(combo.count())]
            # noinspection PyUnresolvedReferences
            seen["initial"] = combo.currentText()
            # noinspection PyUnresolvedReferences
            seen["name_enabled_when_off"] = combo.isEnabled()
            # noinspection PyUnresolvedReferences
            box.setChecked(True)
            # noinspection PyUnresolvedReferences
            combo.setCurrentText("")
            seen["save_enabled_without_name"] = save.isEnabled()
            # noinspection PyUnresolvedReferences
            combo.setCurrentText("Main Vamp")
            seen["save_enabled_with_name"] = save.isEnabled()
            return QDialog.DialogCode.Accepted

    conn = _db()
    ns = _namespace(conn, ScriptedDialog)
    window = _window(ns, conn)
    _opt_in(window)
    assert window.report_credit_choice == (False, ""), "the save runs off the Qt thread"
    _send_all(ns)  # the queued credit-save thread
    QApplication.processEvents()
    ns["QMessageBox"].warning.assert_not_called()
    assert seen["items"] == ["Thrall One", "Main Vamp"], seen
    assert seen["initial"] == "Thrall One", "defaults to the active character"
    assert seen["name_enabled_when_off"] is False
    assert seen["save_enabled_without_name"] is False
    assert seen["save_enabled_with_name"] is True
    assert ns["REPORTING_CONSENT_TEXT"] in seen["labels"], (
        "the terms are in the same dialog"
    )
    assert ns["REPORT_CREDIT_EXPLANATION"] in seen["labels"]
    assert window.report_credit_choice == (True, "Main Vamp")
    assert _settings(conn)["report_credit"] == "Main Vamp"

    # noinspection PyMissingOrEmptyDocstring
    class CancelledDialog(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            # noinspection PyUnresolvedReferences
            self.findChild(QCheckBox).setChecked(False)
            return QDialog.DialogCode.Rejected

    ns = _namespace(conn, CancelledDialog)
    window = _window(ns, conn)
    _opt_in(window)
    assert window.report_credit_choice == (True, "Main Vamp"), "cancel changes nothing"
    assert not ns["queued"], "and starts no save"

    # noinspection PyMissingOrEmptyDocstring
    class AgreeUnchanged(QDialog):
        # noinspection PyMissingOrEmptyDocstring
        def exec(self):
            return QDialog.DialogCode.Accepted

    ns = _namespace(conn, AgreeUnchanged)
    window = _window(ns, conn)
    _opt_in(window)
    assert not ns["queued"], "agreeing without changing credit saves nothing"
    conn.execute(
        "UPDATE settings SET setting_value = '0' WHERE setting_name = "
        "'report_credit_enabled'"
    )
    window = _window(ns, conn)
    _opt_in(window)
    assert not ns["queued"], "credit left off stays off without a save"


def check_failed_sends_are_retried() -> None:
    """A sighting counts as sent only after a 2xx; failed and gated-off sends
    release it so the next eligible sighting retries (audit A1 / finding 3)."""
    conn = _db()
    ns = _namespace(conn)
    window = _window(ns, conn)
    report = [
        {"cls": "shop", "name": "Interesting Times", "col": "Buzzard", "row": "76th"}
    ]
    sig = ("shop", "Interesting Times", "Buzzard|76th")

    # Delivered: the signature stays seen, so it is not sent twice.
    # noinspection PyProtectedMember
    window._seen_buildings.add(sig)
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    # noinspection PyProtectedMember
    assert sig in window._seen_buildings, "an acknowledged sighting stays suppressed"
    assert len(ns["posts"]) == 1

    # HTTP error status: raise_for_status must turn it into a failed send.
    # A 5xx is transient, so the sighting is released for retry.
    # noinspection PyMissingOrEmptyDocstring
    def http_error_post(status):
        # noinspection PyMissingOrEmptyDocstring,PyUnusedParameter
        def post(url, json, timeout):
            ns["posts"].append(json)
            err = ns["requests"].HTTPError(f"HTTP {status}")
            err.response = SimpleNamespace(status_code=status)
            return SimpleNamespace(
                status_code=status, raise_for_status=Mock(side_effect=err)
            )

        return post

    ns["requests"].post = http_error_post(500)
    # noinspection PyProtectedMember
    window._seen_buildings.add(sig)
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    # noinspection PyProtectedMember
    assert sig not in window._seen_buildings, "a 5xx releases the sighting for retry"
    assert len(ns["posts"]) == 2

    # A permanent 4xx rejection keeps the signature seen: retrying it on
    # every page would re-POST a report the server can never accept.
    ns["requests"].post = http_error_post(422)
    # noinspection PyProtectedMember
    window._seen_buildings.add(sig)
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    # noinspection PyProtectedMember
    assert sig in window._seen_buildings, "a 4xx rejection stays suppressed"
    assert len(ns["posts"]) == 3

    # 429 is transient like 5xx: released for retry.
    ns["requests"].post = http_error_post(429)
    # noinspection PyProtectedMember
    window._seen_buildings.add(sig)
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    # noinspection PyProtectedMember
    assert sig not in window._seen_buildings, "a 429 releases the sighting for retry"
    assert len(ns["posts"]) == 4

    # Transport failure: same release.
    # noinspection PyMissingOrEmptyDocstring,PyUnusedParameter
    def down_post(url, json, timeout):
        raise Exception("connection refused")

    ns["requests"].post = down_post
    # noinspection PyProtectedMember
    window._seen_buildings.add(sig)
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    # noinspection PyProtectedMember
    assert sig not in window._seen_buildings, (
        "a transport failure releases the sighting"
    )

    # Reporting gated off: nothing is sent and the sighting stays reportable.
    ns["requests"].post = lambda url, json, timeout: (
            ns["posts"].append(json)
            or SimpleNamespace(status_code=200, raise_for_status=lambda: None)
    )
    window.location_reporting_enabled = False
    # noinspection PyProtectedMember
    window._seen_buildings.add(sig)
    # noinspection PyProtectedMember
    window._flush_reports(report)
    # noinspection PyProtectedMember
    assert sig not in window._seen_buildings, "a gated-off send releases the sighting"
    assert len(ns["posts"]) == 4, "still nothing posted while reporting is off"

    # Once eligible again, a fresh sighting of it reports normally.
    window.location_reporting_enabled = True
    # noinspection PyProtectedMember
    window._seen_buildings.add(sig)
    # noinspection PyProtectedMember
    window._flush_reports(report)
    _send_all(ns)
    assert len(ns["posts"]) == 5
    # noinspection PyProtectedMember
    assert sig in window._seen_buildings


def main() -> None:
    """Run the report credit regression checks."""
    app = QApplication.instance() or QApplication([])
    check_defaults_and_cleaning()
    check_payload_carries_credit_only_when_opted_in()
    check_settings_read_at_send_time()
    check_save_waits_for_send_in_flight()
    check_failed_opt_out_still_stops_credit()
    check_saves_apply_in_order_and_opt_out_is_durable()
    check_reopened_dialog_shows_pending_choice()
    check_dialog_save_does_not_block_ui()
    check_worker_exception_settles_save()
    check_dialog()
    check_consent_baseline_is_what_was_shown()
    check_consent_opt_out_saved_before_sharing()
    check_old_save_cannot_undo_opt_out()
    with tempfile.TemporaryDirectory() as tmp:
        check_stale_dialog_name_is_saved(tmp)
    check_consent_does_not_rearm_marker_after_commit()
    check_failed_credit_rename_holds_credit_off()
    check_superseded_failed_save_does_not_hold_credit_off()
    check_failed_rename_hold_waits_for_report_in_flight()
    check_batch_built_during_hold_stays_uncredited()
    check_failed_rename_does_not_block_send_during_newer_opt_out()
    check_stuck_marker_fails_enable_save()
    check_delayed_opt_out_preserves_committed_name()
    check_unchecked_credit_saves_no_name()
    check_failed_credit_read_saves_the_off_it_shows()
    check_opt_out_without_storage_keeps_sharing_off()
    check_db_lock_serializes_overlapping_writes()
    check_consent_dialog_fits_short_screen()
    check_failed_sends_are_retried()
    del app
    print("Report credit checks passed.")


if __name__ == "__main__":
    main()
