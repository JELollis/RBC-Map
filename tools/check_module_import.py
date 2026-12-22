"""Load the whole main module, exactly as at app startup, and fail on any error.

Loading the module evaluates base classes, decorators, default values and
annotations. It also runs startup database initialization. Using a name
before its import or definition raises the same NameError as in the app.
The other
regression checks load selected functions on their own and cannot see this.

The module runs under a name other than "__main__", so the app's window is
never started. Its data folder points at a throwaway directory and keyring
uses its null backend, so no real database or stored credentials are touched.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from entry_point import main_path

LOADER = "import runpy, sys; runpy.run_path(sys.argv[1], run_name='rbc_import_check')"


# noinspection PyMissingOrEmptyDocstring
def load_module(path: Path) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data_dir:
        env = dict(os.environ)
        env.update(
            LOCALAPPDATA=data_dir,  # Windows data folder
            XDG_DATA_HOME=data_dir,  # Linux/macOS data folder
            QT_QPA_PLATFORM="offscreen",
            PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
        )
        return subprocess.run(
            [sys.executable, "-c", LOADER, str(path)],
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )


def check_detects_load_errors() -> None:
    """The check must fail for a module that uses a name before defining it."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        broken = Path(tmp) / "broken.py"
        broken.write_text(
            "class Page(Base):\n    pass\n\nclass Base:\n    pass\n", encoding="utf-8"
        )
        result = load_module(broken)
        assert result.returncode != 0 and "NameError" in result.stderr, result.stderr


def main() -> None:
    """Run the module import regression checks."""
    check_detects_load_errors()
    result = load_module(main_path())
    if result.returncode != 0:
        print("loading the main module failed:\n" + result.stderr[-4000:])
        sys.exit(1)
    print("module import check passed")


if __name__ == "__main__":
    main()
