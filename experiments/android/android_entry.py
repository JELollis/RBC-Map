"""Android entry point for the real RBC Map app (prototype build).

Copied to the build directory as ``main.py``.  It must call
``QtWebView.initialize()`` before the QApplication exists, and it creates the
QApplication before importing ``main_1.0.6.py`` so the module can resolve its
app-local data directory with ``QStandardPaths`` at import time.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from PySide6.QtWebView import QtWebView
from PySide6.QtWidgets import QApplication


def _load_app_module():
    path = Path(__file__).resolve().with_name("main_1.0.6.py")
    spec = importlib.util.spec_from_file_location("rbc_main", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["rbc_main"] = module
    spec.loader.exec_module(module)
    return module


def main() -> None:
    QtWebView.initialize()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setOrganizationName("RBCMap")
    app.setApplicationName("RBCMap")
    module = _load_app_module()
    module.main()


if __name__ == "__main__":
    main()
