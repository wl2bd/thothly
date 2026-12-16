import re
from datetime import datetime

from pydantic import BaseModel

from app.pipeline.footnotes import number_book_footnotes
from app.pipeline.i18n import FALLBACK, chrome
from app.sources.models import ItemType


# A "<" that could open a tag or an autolink.
_TAG_OPEN = re.compile(r"<(?=[A-Za-z/!?])")


def escape_tags(text: str) -> str:
    """Keep a literal "<div>" text in Markdown: unescaped, Pandoc, GitHub and
    Obsidian read it as raw HTML, and an unclosed one breaks the EPUB."""
    return _TAG_OPEN.sub(r"\\<", text)


class CompiledChapter(BaseModel):
    title: str
    source_type: ItemType
    source_url: str
    author: str | None = None
    published_at: datetime | None = None
    content_md: str
    # YouTube only: the channel page URL, used to source the cover avatar emblem
    # when every chapter comes from one channel.
    channel_url: str | None = None
    # The language the chapter's text is in ("fr"), None when unknown.
    language: str | None = None
    # The text was rewritten from speech (the `editorial` role). Said under the
    # chapter's title: a reader must know when the words aren't verbatim.
    edited: bool = False


class CompiledBook(BaseModel):
    title: str
    generated_at: datetime
    chapters: list[CompiledChapter]
    # Optional LLM-generated opening preface (the `preface` role). Front matter,
    # so it is rendered before the chapters and carries no source attribution.
    preface: str | None = None
    # The dominant content language: the EPUB's declared language, and the
    # language of the chrome written here (Sources, Preface, labels).
    language: str = FALLBACK
    # Images for the cover emblem, best first; none = the bundled emblem.
    emblem_urls: list[str] = []
    # Set at review: a subtitle (cover + title page), and the authors to credit
    # in place of the ones read off the sources. None = read off the sources.
    subtitle: str | None = None
    authors: list[str] | None = None

    @property
    def credited_authors(self) -> list[str]:
        """Who the book names: the visitor's line, else each source's author,
        unique and in order."""
        if self.authors is not None:
            return self.authors
        seen: dict[str, None] = {}
        for chapter in self.chapters:
            if chapter.author and chapter.author.strip():
                seen.setdefault(chapter.author.strip(), None)
        return list(seen)

    def to_markdown(self) -> str:
        # No book-level heading: Pandoc already builds a title page from the
        # EPUB metadata, so emitting the title here too would show it twice
        # (title page + a redundant TOC root). Chapters are the top-level
        # headings (H1); their inner sections are H2/H3 beneath them.
        # Front matter is marked by a class, not recognised by its (now
        # localized) heading, so readers of this Markdown can skip it in any
        # language; each chapter heading carries its own language.
        labels = chrome(self.language)
        parts: list[str] = []

        # An opening "Sources" page: a clickable index of every source, so the
        # whole reading list is reachable from one place at the front.
        if self.chapters:
            parts.append(f"# {labels['sources']} {{.front-matter}}")
            parts.append("")
            for chapter in self.chapters:
                parts.append(f"- [{escape_tags(chapter.title)}]({chapter.source_url})")
            parts.append("")

        # The generated preface opens the book, as its own front-matter heading.
        if self.preface and self.preface.strip():
            parts.append(f"# {labels['preface']} {{.front-matter}}")
            parts.append("")
            parts.append(self.preface.strip())
            parts.append("")

        for number, chapter in enumerate(self.chapters, 1):
            lang = f" {{lang={chapter.language}}}" if chapter.language else ""
            parts.append(f"# {escape_tags(chapter.title)}{lang}")

            # Show the actual source URL as a clickable link so each chapter is
            # traceable back to (and re-openable from) its origin.
            meta_parts = [f"*{labels['source']}: [{chapter.source_url}]({chapter.source_url})*"]
            if chapter.author:
                meta_parts.append(f"*{labels['author']}: {escape_tags(chapter.author)}*")
            if chapter.published_at:
                meta_parts.append(f"*{labels['date']}: {chapter.published_at.strftime('%Y-%m-%d')}*")
            if chapter.edited:
                meta_parts.append(f"*{labels['edited']}*")

            # The labels are the book's chrome: inside a chapter in another
            # language they keep the book's, so they're read in the right voice.
            attribution_lang = (
                f" lang={self.language}"
                if chapter.language and chapter.language != self.language
                else ""
            )
            parts.append(f"::: {{.source-attribution{attribution_lang}}}")
            parts.append(" | ".join(meta_parts))
            parts.append(":::")
            parts.append("")
            parts.append(number_book_footnotes(chapter.content_md, number))
            parts.append("")
        return "\n".join(parts)
