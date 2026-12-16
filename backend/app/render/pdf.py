"""The PDF edition, calibrated for e-ink tablets.

Pandoc turns the book's Markdown into Typst markup, `edition.typ` sets the page
around it, and the Typst compiler (a Python wheel, nothing to install) makes the
PDF. It shares the EPUB's layout: the same text, the same embedded images, the
same cover.
"""

import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
from importlib.util import find_spec
from pathlib import Path

from PIL import Image

from app.core.config import settings
from app.pipeline.i18n import chrome
from app.pipeline.models import CompiledBook
from app.render.epub import Layout, RenderError

logger = logging.getLogger(__name__)

_HERE = Path(__file__).parent
_TEMPLATE = _HERE / "edition.typ"
_FILTER = _HERE / "edition.lua"
_TYPESET = _HERE / "typeset.py"
_FONTS = _HERE / "assets"
_TIMEOUT_S = 180

# The book's Markdown as Pandoc reads it here. Raw blocks would let a source
# write Typst code; "@name" is a handle on the web, never a citation.
_READER = "markdown-yaml_metadata_block-raw_attribute-raw_tex-citations"
_PLAIN_READER = f"{_READER}-tex_math_dollars"


def render_pdf(book: CompiledBook, output_path: Path, layout: Layout) -> Path:
    """Typeset the book at `output_path`. Raises RenderError."""
    if find_spec("typst") is None:
        raise RenderError("The typst package isn't installed, so there is no PDF")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="thothly-pdf-"))
    try:
        markdown = _bring_images(layout, work)
        _write_book_data(book, layout.cover_path, work)
        try:
            _typeset(book, markdown, _READER, work)
        except RenderError as exc:
            # One image or one formula from the web can stop the compiler. The
            # text is the book: set it without them rather than not at all.
            logger.warning("PDF failed, trying without images and formulas: %s", exc)
            for image in work.glob("img-*"):
                image.unlink()
            _typeset(book, markdown, _PLAIN_READER, work)
        shutil.move(work / "book.pdf", output_path)
        logger.info("PDF generated: %s", output_path)
        return output_path
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _typeset(book: CompiledBook, markdown: str, reader: str, work: Path) -> None:
    (work / "book.md").write_text(markdown, encoding="utf-8")
    _run(
        [
            settings.pandoc_binary, "book.md", f"--from={reader}", "--to=typst",
            "--wrap=none", f"--lua-filter={_FILTER}",
            f"--metadata=book-language:{book.language}", "--output=body.typ",
        ],
        work, "Pandoc",
    )
    body = (work / "body.typ").read_text(encoding="utf-8")
    template = _TEMPLATE.read_text(encoding="utf-8")
    (work / "main.typ").write_text(f"{template}\n{body}", encoding="utf-8")
    # -I: the worker sees the installed packages, not this folder's modules.
    _run(
        [sys.executable, "-I", str(_TYPESET), str(work / "main.typ"), str(work / "book.pdf"), str(_FONTS)],
        work, "Typst",
    )
    if not (work / "book.pdf").exists():
        raise RenderError("Typst produced no output")


def _run(cmd: list[str], cwd: Path, name: str) -> None:
    try:
        result = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RenderError(f"{name} couldn't run: {exc}") from exc
    if result.returncode != 0:
        raise RenderError(f"{name} exited with code {result.returncode}: {result.stderr.strip()[-800:]}")


def _bring_images(layout: Layout, work: Path) -> str:
    """Copy the layout's images under names the compiler can open, and return
    the Markdown pointing at them. One that can't be read is left out: the
    filter drops the images whose file isn't there."""
    prefix = f"{layout.media_dir.as_posix()}/"
    names: dict[str, str] = {}

    def local(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in names:
            names[name] = _readable_copy(layout.media_dir / name, work)
        return names[name]

    return re.sub(re.escape(prefix) + r"([\w.-]+)", local, layout.markdown)


def _readable_copy(source: Path, work: Path) -> str:
    target = f"img-{source.name}"
    if source.suffix == ".svg":
        shutil.copyfile(source, work / target)
        return target
    try:
        with Image.open(source) as image:
            image.load()
            if image.format in ("JPEG", "PNG"):
                target = f"img-{source.stem}.{'jpg' if image.format == 'JPEG' else 'png'}"
                shutil.copyfile(source, work / target)
            else:  # the first frame of a GIF, a WebP, an unnamed format
                target = f"img-{source.stem}.png"
                image.convert("RGBA").save(work / target, format="PNG")
    except Exception as exc:  # noqa: BLE001 — Pillow raises many types
        logger.warning("Image left out of the PDF (%s): %s", source.name, exc)
    return target


def _write_book_data(book: CompiledBook, cover_path: Path | None, work: Path) -> None:
    cover = ground = None
    if cover_path is not None and cover_path.exists():
        cover = f"cover{cover_path.suffix}"
        shutil.copyfile(cover_path, work / cover)
        # The cover is narrower than the page: its own ground fills the sides.
        with Image.open(cover_path) as image:
            edge = image.convert("RGB").crop((0, 0, 8, image.height)).resize((1, 1), Image.Resampling.BOX)
            ground = "#{:02x}{:02x}{:02x}".format(*edge.getpixel((0, 0)))
    date = book.generated_at
    data = {
        "title": book.title,
        "subtitle": book.subtitle,
        "authors": book.credited_authors or ["Thothly"],
        "date": [date.year, date.month, date.day],
        "language": book.language,
        "toc": chrome(book.language)["toc"],
        "cover": cover,
        "ground": ground,
    }
    (work / "book.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
