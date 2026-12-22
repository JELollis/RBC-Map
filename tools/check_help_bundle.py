"""Check the help sources and the exported help files stay consistent.

The help ships in four compiled forms beside its two HTML sources.  A stale or
half-rebuilt export is invisible to the application until a user opens it, and
a link that points at a topic which no longer exists only shows up as a dead
click.  This check keeps those failures in CI:

* every image and in-page anchor the sources reference exists, matched with the
  exact case (a Windows checkout hides case mistakes that break the CHM);
* the ``[FILES]`` list in the .hhp and the topic targets in the .hhc describe
  files and anchors that exist;
* the exports exist, carry the current version, and their internal links
  resolve (DOCX bookmarks, EPUB entries, EPUB mimetype placement).
"""

from __future__ import annotations

import posixpath
from html.parser import HTMLParser
import re
import sys
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
HELP = ROOT / "docs" / "help"
SOURCES = ("RBC_Map_Help.html", "Linux_Installation.html")
EXPORTS = (
    "RBC Community Map Help.chm",
    "RBC Community Map Help.docx",
    "RBC Community Map Help.pdf",
    "RBC Community Map Help.epub",
)
HHP = "RBC Community Map Help.hhp"
HHC = "RBC Community Map Help.hhc"


class PageScan(HTMLParser):
    """Fragment targets, images and in-page links from a page's start tags.

    Reading tags instead of scanning text keeps a commented-out element or a
    literal ``id="x"`` in page text from counting as a target, and accepts
    attribute values in either quote style.
    """

    def __init__(self) -> None:
        # noinspection PyArgumentEqualDefault
        super().__init__(convert_charrefs=True)
        self.targets: set[str] = set()
        self.images: set[str] = set()
        self.links: set[str] = set()

    # noinspection PyMissingOrEmptyDocstring
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if values.get("id"):
            self.targets.add(values["id"])
        if tag == "a":
            if values.get("name"):
                self.targets.add(values["name"])
            if values.get("href", "").startswith("#"):
                self.links.add(values["href"])
        elif tag == "img" and values.get("src"):
            self.images.add(values["src"])


def scan_page(html: str) -> PageScan:
    """Collect links and anchors from a help page."""
    scan = PageScan()
    scan.feed(html)
    scan.close()
    return scan


def epub_entry(page: str, target: str) -> str:
    """The EPUB entry a relative link points at, resolved from the linking page."""

    return posixpath.normpath(posixpath.join(posixpath.dirname(page), target))


def epub_rootfile(container: bytes, names: list[str]) -> str | None:
    """The package entry META-INF/container.xml points at, or None."""

    try:
        document = ElementTree.fromstring(container)
    except ElementTree.ParseError:
        return None
    for element in document.iter():
        if element.tag.rsplit("}", 1)[-1] == "rootfile":
            path = unquote(element.get("full-path") or "")
            return path if path in names else None
    return None


def exact_exists(path: Path) -> bool:
    """True when every path component matches the on-disk case."""

    if not path.exists():
        return False
    current = path
    while current != current.parent:
        try:
            if current.name not in {child.name for child in current.parent.iterdir()}:
                return False
        except OSError:
            return False
        current = current.parent
    return True


def read_text(path: Path) -> str:
    """Decode a help asset for validation."""
    return path.read_text(encoding="utf-8", errors="replace")


def source_ids(html: str) -> set[str]:
    """Collect the identifiers available as help link targets."""
    return scan_page(html).targets


def check_sources(errors: list[str]) -> tuple[dict[str, str], str]:
    """Validate source pages and their cross-references."""
    documents: dict[str, str] = {}
    for name in SOURCES:
        path = HELP / name
        if not path.is_file():
            errors.append(f"{name}: missing help source")
            continue
        documents[name] = read_text(path)

    scans = {name: scan_page(html) for name, html in documents.items()}
    for name, scan in scans.items():
        for src in sorted(scan.images):
            target = HELP / src
            if not exact_exists(target):
                errors.append(f"{name}: image not found with that case: {src}")

    anchors_by_document = {name: scan.targets for name, scan in scans.items()}
    for name, scan in scans.items():
        for href in sorted(scan.links):
            anchor = href[1:]
            if anchor and anchor not in anchors_by_document.get(name, set()):
                errors.append(f"{name}: link target does not exist: {href}")

    # noinspection PyTypeChecker
    return anchors_by_document, documents.get(SOURCES[0], "")


def check_project_files(errors: list[str], anchors: dict[str, set[str]]) -> None:
    """Check the files used to build the help bundle."""
    hhp = HELP / HHP
    if not hhp.is_file():
        errors.append(f"{HHP}: missing project file")
    else:
        in_files = False
        for line in read_text(hhp).splitlines():
            stripped = line.strip()
            if stripped.startswith("["):
                in_files = stripped.lower() == "[files]"
                continue
            if not in_files or not stripped:
                continue
            if not exact_exists(HELP / stripped):
                errors.append(f"{HHP}: listed file does not exist: {stripped}")

    hhc = HELP / HHC
    if not hhc.is_file():
        errors.append(f"{HHC}: missing contents file")
        return
    topics = re.findall(
        r'<param name="Local" value="(?P<topic>[^"]+)"', read_text(hhc)
    )
    for value in topics:
        page, _, anchor = value.partition("#")
        if page == "":
            errors.append(f"{HHC}: empty topic target: {value}")
            continue
        if not exact_exists(HELP / page):
            errors.append(f"{HHC}: topic page does not exist: {page}")
            continue
        if anchor and anchor not in anchors.get(page, set()):
            errors.append(f"{HHC}: topic anchor does not exist: {value}")


def current_version() -> str | None:
    """Read the application version used to verify bundled help."""
    entries = sorted(ROOT.glob("main_*.py"))
    if len(entries) != 1:
        return None
    return entries[0].stem.removeprefix("main_")


def check_exports(errors: list[str], version: str | None) -> None:
    """Verify the packaged help exports against the current sources."""
    for name in EXPORTS:
        path = HELP / name
        if not path.is_file():
            errors.append(f"{name}: missing export")
        elif path.stat().st_size < 100_000:
            errors.append(
                f"{name}: export looks truncated ({path.stat().st_size} bytes)"
            )
        elif name == EXPORTS[0] and path.read_bytes()[:8] != b"ITSF\x03\x00\x00\x00":
            # The compiled topics are compressed, so their text and version can
            # only be read by a CHM decompressor that CI does not have. The
            # header still has to say this is a version 3 compiled help file.
            errors.append(f"{name}: not a compiled HTML Help file")

    docx = HELP / EXPORTS[1]
    if docx.is_file():
        try:
            with zipfile.ZipFile(docx) as archive:
                # noinspection PyArgumentEqualDefault
                document = archive.read("word/document.xml").decode("utf-8", "replace")
                anchors = set(
                    re.findall(
                        r'<w:hyperlink[^>]*w:anchor="(?P<anchor>[^"]+)"', document
                    )
                )
                bookmarks = set(
                    re.findall(
                        r'w:bookmarkStart [^>]*w:name="(?P<name>[^"]+)"', document
                    )
                )
                for anchor in sorted(anchors - bookmarks):
                    errors.append(f"{EXPORTS[1]}: link to missing bookmark: {anchor}")
                media = [n for n in archive.namelist() if n.startswith("word/media/")]
                if not media:
                    errors.append(f"{EXPORTS[1]}: no images embedded")
                if version and version not in document:
                    errors.append(f"{EXPORTS[1]}: does not carry version {version}")
        except zipfile.BadZipFile:
            errors.append(f"{EXPORTS[1]}: not a readable DOCX archive")

    epub = HELP / EXPORTS[3]
    if epub.is_file():
        try:
            with zipfile.ZipFile(epub) as archive:
                names = archive.namelist()
                if not names or names[0] != "mimetype":
                    errors.append(f"{EXPORTS[3]}: mimetype is not the first entry")
                elif archive.getinfo("mimetype").compress_type != zipfile.ZIP_STORED:
                    errors.append(f"{EXPORTS[3]}: mimetype is compressed")
                container = (
                    archive.read("META-INF/container.xml")
                    if "META-INF/container.xml" in names
                    else b""
                )
                if epub_rootfile(container, names) is None:
                    errors.append(
                        f"{EXPORTS[3]}: package document is missing or unreadable"
                    )
                pages = [n for n in names if n.endswith((".html", ".xhtml"))]
                # noinspection PyArgumentEqualDefault
                bodies = {
                    page: archive.read(page).decode("utf-8", "replace")
                    for page in pages
                }
                anchors = {page: source_ids(body) for page, body in bodies.items()}
                text = "".join(bodies.values())
                for page, body in bodies.items():
                    for target in re.findall(r'(?:href|src)="(?P<target>[^"]+)"', body):
                        if re.match(r"[a-z]+:", target):
                            continue
                        # Resolve from the linking page's directory and compare the
                        # whole entry: endswith() would accept "map.xhtml" whenever
                        # "community-map.xhtml" exists, and skip fragments entirely.
                        wanted, _, fragment = target.partition("#")
                        entry = (
                            page if not wanted else epub_entry(page, unquote(wanted))
                        )
                        if entry not in names:
                            errors.append(
                                f"{EXPORTS[3]}: link to missing entry: {target}"
                            )
                            continue
                        if (
                                fragment
                                and entry in anchors
                                and unquote(fragment) not in anchors[entry]
                        ):
                            errors.append(
                                f"{EXPORTS[3]}: link to missing anchor: {target}"
                            )
                if version and version not in text:
                    errors.append(f"{EXPORTS[3]}: does not carry version {version}")
        except zipfile.BadZipFile:
            errors.append(f"{EXPORTS[3]}: not a readable EPUB archive")

    pdf = HELP / EXPORTS[2]
    if pdf.is_file() and version:
        raw = pdf.read_bytes()
        text = b""
        for match in re.finditer(rb"stream\r?\n(?P<data>.*?)endstream", raw, re.S):
            try:
                text += zlib.decompress(match.group("data"))
            except zlib.error:
                continue
        if version.encode() not in text:
            errors.append(f"{EXPORTS[2]}: does not carry version {version}")


def main() -> int:
    """Run the help bundle regression checks."""
    errors: list[str] = []
    anchors, _ = check_sources(errors)
    # noinspection PyTypeChecker
    check_project_files(errors, anchors)
    check_exports(errors, current_version())

    for error in errors:
        print(error)
    if errors:
        print(f"{len(errors)} help-bundle problem(s)")
        return 1
    print("help-bundle checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
