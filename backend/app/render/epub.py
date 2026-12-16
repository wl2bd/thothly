import json
import logging
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from app.core.config import settings
from app.pipeline.i18n import chrome
from app.pipeline.models import CompiledBook
from app.render.cover import CoverDesign, generate_cover
from app.render.images import fetch_remote_icon, localize_images

logger = logging.getLogger(__name__)

_CSS_PATH = Path(__file__).parent / "epub.css"
# The titles' typeface, as on the cover (OFL, 35 KB).
_TITLE_FONT = Path(__file__).parent / "assets" / "Prociono.otf"


class RenderError(Exception):
    pass


@dataclass(frozen=True)
class Layout:
    """What every format is made from: the text with its images downloaded
    beside it, and the cover. The files live as long as `laid_out`'s block."""

    markdown: str
    media_dir: Path
    cover_path: Path | None


@contextmanager
def laid_out(book: CompiledBook, design: CoverDesign | None = None) -> Iterator[Layout]:
    """Fetch the book's images and draw its cover, once for all formats."""
    # Remote images are downloaded and embedded so the book is self-contained;
    # the media dir holds those files (and the generated cover) on disk while
    # the formats are built.
    media_dir = Path(tempfile.mkdtemp(prefix="thothly-media-"))
    try:
        yield Layout(
            markdown=localize_images(book.to_markdown(), media_dir, settings.scrape_timeout_s),
            media_dir=media_dir,
            cover_path=make_cover(book, media_dir / "cover.png", design or CoverDesign()),
        )
    finally:
        shutil.rmtree(media_dir, ignore_errors=True)


def render_epub(
    book: CompiledBook, output_path: Path, design: CoverDesign | None = None
) -> Path:
    with laid_out(book, design) as layout:
        return package_epub(book, output_path, layout)


def package_epub(book: CompiledBook, output_path: Path, layout: Layout) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path = _write_temp(layout.markdown, suffix=".md")
    metadata_path = _write_temp(_metadata_yaml(book), suffix=".yaml")
    try:
        cmd = _build_command(markdown_path, output_path, metadata_path, layout.cover_path)
        logger.info("Running pandoc: %s", " ".join(cmd))
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

        if result.returncode != 0:
            raise RenderError(
                f"Pandoc exited with code {result.returncode}: {result.stderr.strip()}"
            )
        if not output_path.exists():
            raise RenderError(f"Pandoc produced no output at {output_path}")

        _add_bodymatter_landmark(output_path, chrome(book.language)["start"])
        logger.info("EPUB generated: %s", output_path)
        return output_path
    finally:
        markdown_path.unlink(missing_ok=True)
        metadata_path.unlink(missing_ok=True)


def make_cover(book: CompiledBook, output_path: Path, design: CoverDesign) -> Path | None:
    """Render the editorial cover; None (no cover) if generation fails.

    The source's emblem is fetched only when the design shows it."""
    try:
        if design.subtitle is None and book.subtitle:
            design = replace(design, subtitle=book.subtitle)
        if design.background is not None:
            output_path = output_path.with_suffix(".jpg")
        emblem = None
        if design.emblem == "source":
            dest = output_path.with_name("emblem_source.png")
            emblem = next(
                (path for url in book.emblem_urls if (path := fetch_remote_icon(url, dest))),
                None,
            )
        return generate_cover(book.title, book.credited_authors, output_path, emblem, design)
    except Exception as exc:  # never let a cover problem block the EPUB
        logger.warning("Cover generation failed; rendering without a cover: %s", exc)
        return None


def _metadata_yaml(book: CompiledBook) -> str:
    # dc:creator should name the people who wrote the sources, not the tool.
    # Fall back to "Thothly" only when no source carries an author.
    authors = book.credited_authors or ["Thothly"]

    # json.dumps gives a double-quoted scalar whose escapes (\", \\, \n, control
    # chars) YAML also accepts — but ONLY with ensure_ascii=False. The default
    # ensure_ascii=True escapes every non-ASCII char as \uXXXX, and a character
    # outside the BMP (an emoji in a title, say) becomes a surrogate PAIR of two
    # \uXXXX escapes, which Pandoc's YAML parser rejects as an invalid escape.
    # With ensure_ascii=False the char stays literal UTF-8, which the utf-8 temp
    # file carries fine, so non-ASCII / emoji titles compile instead of crash.
    def q(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    lines = [f"title: {q(book.title)}"]
    if book.subtitle:
        lines.append(f"subtitle: {q(book.subtitle)}")
    lines.append("author:")
    lines += [f"  - {q(name)}" for name in authors]
    lines += [
        f"lang: {q(book.language)}",
        f"toc-title: {q(chrome(book.language)['toc'])}",
        f'date: "{book.generated_at.strftime("%Y-%m-%d")}"',
    ]
    return "\n".join(lines) + "\n"


def _build_command(
    input_path: Path,
    output_path: Path,
    metadata_path: Path,
    cover_path: Path | None = None,
) -> list[str]:
    cmd = [
        settings.pandoc_binary,
        str(input_path),
        # Disable YAML-metadata-block parsing in the *body*: a thematic break
        # (`---`, e.g. an article's <hr>) immediately followed by a `key: value`
        # line makes Pandoc parse the body as YAML and crash on the first markup
        # it can't read (a `* ` bullet looks like a YAML alias). The book's real
        # metadata comes from --metadata-file, which is unaffected by this.
        "--from=markdown-yaml_metadata_block",
        "-o",
        str(output_path),
        "--toc",
        "--toc-depth=2",
        "--split-level=1",
        f"--metadata-file={metadata_path}",
    ]
    if cover_path is not None and cover_path.exists():
        cmd.append(f"--epub-cover-image={cover_path}")
    if _CSS_PATH.exists():
        cmd.append(f"--css={_CSS_PATH}")
        cmd.append(f"--epub-embed-font={_TITLE_FONT}")
    return cmd


def _add_bodymatter_landmark(epub_path: Path, label: str = "Start of content") -> None:
    """Add a "start of text" (bodymatter) landmark to nav.xhtml.

    Pandoc only emits titlepage + toc landmarks and offers no flag for the
    start-of-reading landmark, so we add one ourselves, pointing at the first
    content location (the first TOC link). Best-effort: any failure leaves the
    valid EPUB pandoc already produced untouched.
    """
    try:
        with zipfile.ZipFile(epub_path) as archive:
            names = archive.namelist()
            nav_name = next((n for n in names if n.endswith("nav.xhtml")), None)
            if nav_name is None:
                return
            nav = archive.read(nav_name).decode("utf-8")
            entries = [(n, archive.read(n)) for n in names]

        patched = _inject_bodymatter(nav, label)
        if patched == nav:
            return  # nothing to add (already present, or structure unexpected)

        tmp = epub_path.with_suffix(".tmp.epub")
        with zipfile.ZipFile(tmp, "w") as out:
            # OCF requires "mimetype" to be the first entry and uncompressed.
            for name, data in entries:
                if name == "mimetype":
                    out.writestr(
                        zipfile.ZipInfo("mimetype"), data, compress_type=zipfile.ZIP_STORED
                    )
            for name, data in entries:
                if name == "mimetype":
                    continue
                content = patched.encode("utf-8") if name == nav_name else data
                out.writestr(name, content, compress_type=zipfile.ZIP_DEFLATED)
        tmp.replace(epub_path)
    except (OSError, zipfile.BadZipFile) as exc:
        logger.warning("Could not add bodymatter landmark: %s", exc)


def _inject_bodymatter(nav: str, label: str = "Start of content") -> str:
    toc = re.search(r'epub:type="toc".*?</nav>', nav, re.DOTALL)
    if not toc:
        return nav
    first_link = re.search(r'href="([^"]+)"', toc.group(0))
    landmarks = re.search(
        r'(<nav epub:type="landmarks".*?<ol>)(.*?)(\s*</ol>)', nav, re.DOTALL
    )
    if not first_link or not landmarks or 'epub:type="bodymatter"' in landmarks.group(0):
        return nav

    item = (
        f'\n    <li>\n      <a href="{first_link.group(1)}" '
        f'epub:type="bodymatter">{label}</a>\n    </li>'
    )
    block = landmarks.group(1) + landmarks.group(2) + item + landmarks.group(3)
    return nav[: landmarks.start()] + block + nav[landmarks.end() :]


def _write_temp(content: str, suffix: str) -> Path:
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=suffix, delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(content)
        return Path(tmp.name)
