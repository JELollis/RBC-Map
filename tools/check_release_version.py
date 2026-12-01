"""Release-workflow version checks (AUD-060/061).

The release version lives in one place, ``RELEASE_VERSION`` in
``.github/workflows/release-build.yml``. Everything else derives from it, so a
version bump changes that line, the entry-point filename and ``VERSION_NUMBER``.
"""

from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "release-build.yml"
SPEC = ROOT / "tools" / "packaging" / "rbc-map.spec"
NSIS = ROOT / "tools" / "packaging" / "RBC Community Map.nsi"
VERSION_LITERAL = re.compile(r"(?<![\d.])\d+\.\d+\.\d+(?!\.?\d)")
RELEASE_LINE = re.compile(r'^  RELEASE_VERSION: "(\d+\.\d+\.\d+)"$', re.MULTILINE)


def release_version(text: str) -> str:
    matches = RELEASE_LINE.findall(text)
    assert len(matches) == 1, "release-build.yml must define RELEASE_VERSION exactly once"
    return matches[0]


def check_single_version_literal() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    version = release_version(text)
    strays = [
        f"release-build.yml:{number}: {line.strip()}"
        for number, line in enumerate(text.splitlines(), start=1)
        if VERSION_LITERAL.search(line) and not RELEASE_LINE.match(line)
    ]
    for path in (SPEC, NSIS):
        strays += [
            f"{path.name}:{number}: {line.strip()}"
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1)
            if VERSION_LITERAL.search(line)
        ]
    assert not strays, "use ${{ env.RELEASE_VERSION }} instead of literal versions:\n" + "\n".join(strays)
    return version


def check_version_matches_app(version: str) -> None:
    entry_points = sorted(ROOT.glob("main_*.py"))
    assert [path.name for path in entry_points] == [f"main_{version}.py"], (
        f"RELEASE_VERSION {version} must match the only entry point, found {[p.name for p in entry_points]}"
    )
    source = entry_points[0].read_text(encoding="utf-8")
    match = re.search(r'^VERSION_NUMBER = "([^"]+)"$', source, re.MULTILINE)
    assert match and match.group(1) == version, f"VERSION_NUMBER must equal RELEASE_VERSION {version}"


def check_windows_checksum_uses_lf() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    sha_writers = [line.strip() for line in text.splitlines() if ".exe.sha256" in line]
    assert sha_writers, "the Windows job must write an installer checksum"
    assert not any("Out-File" in line or "Set-Content" in line for line in sha_writers), (
        "Out-File/Set-Content write CRLF; write the Windows checksum with WriteAllText and an LF ending"
    )
    assert any("WriteAllText" in line for line in sha_writers)
    assert '$line = "$hash  $(Split-Path $installer -Leaf)`n"' in text, "the checksum line must end with LF"


def check_detector_self_test() -> None:
    assert VERSION_LITERAL.search("name: RBC-Map-deb-2.1.0")
    assert VERSION_LITERAL.search("main_2.1.0.py")
    for allowed in ("runs-on: ubuntu-22.04", "python-version: 3.13", "libglib2.0-0", "uses: actions/checkout@v4"):
        assert not VERSION_LITERAL.search(allowed), allowed


def main() -> None:
    check_detector_self_test()
    version = check_single_version_literal()
    check_version_matches_app(version)
    check_windows_checksum_uses_lf()
    print(f"release-version checks passed ({version})")


if __name__ == "__main__":
    main()
