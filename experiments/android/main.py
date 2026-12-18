"""Isolated Android compatibility probe; does not access RBC accounts."""
import sys
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, QStandardPaths
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QLabel, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QPushButton, QMenu, QStackedWidget,
)


class MapProbe(QWidget):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#20252d"))
        step = max(20, min(self.width(), self.height()) // 10)
        painter.setPen(QPen(QColor("#526070"), 1))
        for x in range(0, self.width(), step):
            painter.drawLine(x, 0, x, self.height())
        for y in range(0, self.height(), step):
            painter.drawLine(0, y, self.width(), y)
        painter.setPen(QPen(QColor("#e8bc59"), 4))
        x, y = self.width() // 2, self.height() // 2
        painter.drawLine(x, y, x, y - step * 2)
        painter.drawLine(x, y - step * 2, x + step * 2, y - step * 2)
        painter.setBrush(QColor("#70baff"))
        painter.drawEllipse(x - 5, y - 5, 10, 10)
        painter.setPen(QColor("white"))
        painter.drawText(self.rect().adjusted(0, 12, -12, 0),
                         Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, "N ↑")


class Probe(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RBC Map Android compatibility probe")
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)
        self.menu_button = QPushButton("Menu")
        menu = QMenu(self.menu_button)
        menu.addAction("Show navigation", self.toggle_navigation)
        self.menu_button.setMenu(menu)
        toolbar.addWidget(self.menu_button)
        self.status = QLabel()
        toolbar.addWidget(self.status, 1)
        self.body = QHBoxLayout()
        layout.addLayout(self.body, 1)
        self.sidebar = QLabel("Navigation probe\nDestination: sample\nAP: 12")
        self.sidebar.setMinimumWidth(150)
        self.body.addWidget(self.sidebar)
        self.map = MapProbe()
        self.body.addWidget(self.map, 1)
        self.info = QLabel(self.storage_check())
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.compact = None

    def storage_check(self):
        try:
            root = Path(QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.AppLocalDataLocation))
            root.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(root / "probe.sqlite") as db:
                db.execute("CREATE TABLE IF NOT EXISTS probe (value INTEGER)")
                db.execute("INSERT INTO probe VALUES (1)")
                db.execute("DELETE FROM probe")
            return "App-local storage and SQLite: OK"
        except Exception as exc:
            return f"Storage check failed: {type(exc).__name__}"

    def toggle_navigation(self):
        self.sidebar.setVisible(not self.sidebar.isVisible())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 600
        if compact != self.compact:
            self.compact = compact
            self.sidebar.setVisible(not compact)
            self.status.setText("Compact probe" if compact else "Wide probe")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setOrganizationName("RBCMap")
    app.setApplicationName("AndroidCompatibilityProbe")
    window = Probe()
    if sys.platform == "android":
        window.showMaximized()
    else:
        window.resize(900, 600)
        window.show()
    sys.exit(app.exec())
