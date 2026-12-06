# PyInstaller onedir specification for the Linux and macOS release jobs.
# Windows uses Nuitka because the project has historically produced fewer
# Defender false positives with that toolchain.

import sys
import os
from fnmatch import fnmatchcase
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata


ROOT = Path(SPECPATH).parent.parent
# Release builds set RELEASE_VERSION; local builds may set RBC_MAP_VERSION or
# fall back to the single main_<version>.py entry point.
VERSION = os.environ.get("RELEASE_VERSION") or os.environ.get("RBC_MAP_VERSION")
if not VERSION:
    entry_points = sorted(ROOT.glob("main_*.py"))
    if len(entry_points) != 1:
        raise SystemExit(f"Set RELEASE_VERSION; expected one main_<version>.py, found {len(entry_points)}")
    VERSION = entry_points[0].stem.removeprefix("main_")
ENTRY_POINT = ROOT / f"main_{VERSION}.py"
if not ENTRY_POINT.is_file():
    raise SystemExit(f"Entry point for version {VERSION} not found: {ENTRY_POINT.name}")
datas = [
    (str(ROOT / "images"), "images"),
    (str(ROOT / "css"), "css"),
    (str(ROOT / "docs" / "help"), "docs/help"),
]
datas += copy_metadata("keyring")

hiddenimports = [
    "keyring.backends.chainer",
    "keyring.backends.SecretService",
    "keyring.backends.libsecret",
    "keyring.backends.kwallet",
    "keyring.backends.macOS",
    "secretstorage",
    "jeepney",
]

a = Analysis(
    [str(ENTRY_POINT)],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
if sys.platform.startswith("linux"):
    # Host graphics drivers and GIO modules must use the host runtimes.
    host_runtime_patterns = (
        "libstdc++.so*", "libgcc_s.so*", "libglib-2.0.so*",
        "libgio-2.0.so*", "libgobject-2.0.so*", "libgmodule-2.0.so*",
        "libgthread-2.0.so*", "libgbm.so*",
    )
    a.binaries = [
        binary for binary in a.binaries
        if not any(fnmatchcase(Path(binary[0]).name, pattern) for pattern in host_runtime_patterns)
    ]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    [],
    name="RBC Community Map",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    contents_directory=".",
    exclude_binaries=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="RBC-Map",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="RBC Community Map.app",
        icon=str(ROOT / "tools" / "packaging" / "macos" / "icon.icns"),
        bundle_identifier="com.jelollis.rbcommunitymap",
        info_plist={
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
        },
    )
