"""A compilation in every format that has to be rendered."""

import logging
from pathlib import Path

from app.pipeline.models import CompiledBook
from app.render.cover import CoverDesign
from app.render.epub import laid_out, package_epub
from app.render.pdf import render_pdf

logger = logging.getLogger(__name__)


def render_book(
    book: CompiledBook, epub_path: Path, pdf_path: Path, design: CoverDesign | None = None
) -> None:
    """The EPUB must come out, or this raises. The PDF is a second edition of
    it: when it can't be made, the book ships without one."""
    with laid_out(book, design) as layout:
        package_epub(book, epub_path, layout)
        try:
            render_pdf(book, pdf_path, layout)
        except Exception:
            logger.exception("No PDF for %r", book.title)
