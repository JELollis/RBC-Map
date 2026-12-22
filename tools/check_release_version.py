"""Release-workflow version checks (AUD-060/061).

The release version lives in one place, ``RELEASE_VERSION`` in the GitHub
Actions workflow ``release-build.yml``. Everything else derives from it, so a
version bump changes that line, the entry-point filename and ``VERSION_NUMBER``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from entry_point import main_path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "release-build.yml"
VALIDATION = ROOT / ".github" / "workflows" / "python-validation.yml"
# The publishing workflow derives its version from release-build.yml at the built
# commit; a literal version in it would silently drift from RELEASE_VERSION.
PUBLISH = ROOT / ".github" / "workflows" / "publish_release.yaml"
SPEC = ROOT / "tools" / "packaging" / "rbc-map.spec"
NSIS = ROOT / "tools" / "packaging" / "RBC Community Map.nsi"
# Three- or four-part versions (1.0.5, 1.0.5.0), not two-part ones like 3.13 or 22.04.
VERSION_LITERAL = re.compile(r"(?<![\d.])\d+\.\d+\.\d+(?:\.\d+)?(?!\d)")
ENTRY_POINT_LITERAL = re.compile(r"main_\d+\.\d+\.\d+")
RELEASE_LINE = re.compile(
    r'^ {2}RELEASE_VERSION: "(?P<version>\d+\.\d+\.\d+)"$', re.MULTILINE
)
# Tool and action versions are not the app version, so a patch pin there is fine.
TOOL_VERSION_LINE = re.compile(
    r"^\s*(?:-\s*)?(?:uses:|python-version:|PYTHON_VERSION:)"
)


def release_version(text: str) -> str:
    """Read the version declared by the release workflow."""
    matches = RELEASE_LINE.findall(text)
    assert len(matches) == 1, (
        "release-build.yml must define RELEASE_VERSION exactly once"
    )
    return matches[0]


def stray_versions(path: Path, text: str) -> list[str]:
    """Find duplicated release values outside the authoritative declaration."""
    return [
        f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}"
        for number, line in enumerate(text.splitlines(), start=1)
        if VERSION_LITERAL.search(line)
           and not RELEASE_LINE.match(line)
           and not TOOL_VERSION_LINE.match(line)
    ]


def check_single_version_literal() -> str:
    """Ensure the release workflow has one authoritative version."""
    text = WORKFLOW.read_text(encoding="utf-8")
    version = release_version(text)
    strays = stray_versions(WORKFLOW, text)
    for path in (VALIDATION, PUBLISH, SPEC, NSIS):
        strays += stray_versions(
            path, path.read_text(encoding="utf-8", errors="replace")
        )
    # Check scripts may mention historical versions; they must not hard-code the entry
    # point.
    for path in sorted((ROOT / "tools").glob("*.py")):
        if path.name == Path(__file__).name:
            continue
        strays += [
            f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}"
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1
            )
            if ENTRY_POINT_LITERAL.search(line)
        ]
    assert not strays, (
            "use ${{ env.RELEASE_VERSION }} (workflows) or "
            "tools/entry_point.py (checks) "
            "instead of literal versions:\n" + "\n".join(strays)
    )
    return version


def check_version_matches_app(version: str) -> None:
    """Compare the workflow version with the entry point and app constant."""
    entry_point = main_path()
    assert entry_point.name == f"main_{version}.py", (
        f"RELEASE_VERSION {version} must match the "
        f"entry point, found {entry_point.name}"
    )
    match = re.search(
        r'^VERSION_NUMBER = "(?P<version>[^"]+)"$',
        entry_point.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert match and match.group("version") == version, (
        f"VERSION_NUMBER must equal RELEASE_VERSION {version}"
    )


def windows_checksum_script(version: str) -> str:
    """
    Return the workflow's checksum-writing lines with Actions expressions resolved.
    """
    text = WORKFLOW.read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines()]
    start = lines.index('$line = "$hash  $(Split-Path $installer -Leaf)`n"')
    end = lines.index("Pop-Location", start + 1)
    writer = "\n".join(lines[start + 1: end])
    assert (
            writer.startswith(
                "[System.IO.File]::WriteAllText("
            ) and ".exe.sha256" in writer
    ), writer
    assert not any(
        ".exe.sha256" in line and ("Out-File" in line or "Set-Content" in line)
            for line in lines
    ), "Out-File/Set-Content write CRLF; write the Windows checksum with WriteAllText"
    return "\n".join(lines[start: end]).replace(
        "${{ env.RELEASE_VERSION }}", version
    )


def check_windows_checksum_bytes(version: str) -> bool:
    """Run the checksum lines and check their bytes; return False if skipped locally."""
    script = windows_checksum_script(version)
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        message = "Windows checksum byte test skipped: PowerShell (pwsh) not found"
        if os.environ.get("CI"):
            raise SystemExit(
                f"{message} (CI requires it; GitHub-hosted runners include pwsh)"
            )
        print(message)
        return False
    with tempfile.TemporaryDirectory() as tmp:
        prelude = (
            "$ErrorActionPreference = 'Stop'\n"
            f"Set-Location -LiteralPath '{tmp}'\n"
            "$hash = 'ab' * 32\n"
            f"$installer = 'tools/packaging/RBC-Map-Installer-{version}.exe'\n"
        )
        subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", prelude + script],
            check=True,
        )
        written = (Path(tmp) / f"RBC-Map-Installer-{version}.exe.sha256").read_bytes()
    expected = f"{'ab' * 32}  RBC-Map-Installer-{version}.exe\n".encode("ascii")
    assert written == expected, (
        f"checksum file must be ASCII with one LF and no BOM, got {written!r}"
    )
    return True


def check_detector_self_test() -> None:
    """Ensure the detector catches a deliberately duplicated version."""
    for flagged in (
            "name: RBC-Map-deb-2.1.0",
            "main_2.1.0.py",
            "VIProductVersion 2.1.0.0",
            "main_2.1.0.dist",
    ):
        assert stray_versions(ROOT / "x", flagged), flagged
    for allowed in (
            "runs-on: ubuntu-22.04",
            "python-version: 3.13.1",
            '  PYTHON_VERSION: "3.13.1"',
            "- uses: actions/checkout@v4.1.0",
            "libglib2.0-0",
    ):
        assert not stray_versions(ROOT / "x", allowed), allowed
    assert ENTRY_POINT_LITERAL.search('MAIN = ROOT / "main_2.1.0.py"')
    assert not ENTRY_POINT_LITERAL.search("main_<version>.py")


def main() -> None:
    """Run the release version regression checks."""
    check_detector_self_test()
    version = check_single_version_literal()
    check_version_matches_app(version)
    tested_bytes = check_windows_checksum_bytes(version)
    note = "" if tested_bytes else "; checksum bytes not tested"
    print(f"release-version checks passed ({version}{note})")


if __name__ == "__main__":
    main()
