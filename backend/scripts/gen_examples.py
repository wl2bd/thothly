"""Rebuild the home page's example compilations (frontend/public/examples).

    uv run python scripts/gen_examples.py            # every example
    uv run python scripts/gen_examples.py on-anger   # only this one

Run from backend/. Each is written as EPUB and Markdown, and "On Anger" as PDF
too: the Wikipedia ones are full of pictures, megabytes of PDF to keep in git.
Two are Wikipedia articles compiled with AI polish off. "On Anger"
mixes a filmed lecture, edited into prose by the `editorial` role, with two
essays: it needs LLM_BASE_URL and LLM_MODEL (and LLM_API_KEY), and its answers
are cached in DATA_DIR.

Only sources free to republish belong here: Wikipedia (CC BY-SA), a lecture its
author published under CC BY, and public-domain texts.
"""

import re
import sys
from pathlib import Path
from urllib.parse import quote

from app.core.config import settings
from app.core.database import init_db
from app.core.net import BOT_UA, fetch_public_text
from app.jobs.chapters import draft
from app.pipeline.compiler import compile_book
from app.pipeline.editorial import edit_edition
from app.pipeline.html_md import html_to_markdown
from app.pipeline.llm import llm_available
from app.pipeline.models import CompiledBook, CompiledChapter
from app.pipeline.roles import EDITORIAL
from app.render.book import render_book
from app.render.epub import render_epub
from app.sources.models import DiscoveredItem
from app.sources.wikipedia import article_title, clean_wikipedia_html

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "examples"


def _wikipedia(title: str, *pages: str) -> CompiledBook:
    chapters = []
    for i, page in enumerate(pages):
        url = f"https://en.wikipedia.org/wiki/{page}"
        item = DiscoveredItem(
            title=article_title(url), url=url, item_type="blog", source_index=0, item_index=i
        )
        chapters.append(draft(item, transcribe=False).chapter)
    return compile_book(chapters, title)


def _wikisource(page: str, title: str, author: str, opening: str) -> CompiledChapter:
    """A text from Wikisource, from its `opening` words: what comes before is
    the page's own header and the scanned title page."""
    url = f"https://en.wikisource.org/wiki/{page}"
    html = fetch_public_text(
        f"https://en.wikisource.org/w/rest.php/v1/page/{quote(page, safe='')}/html",
        timeout=settings.scrape_timeout_s, max_bytes=5 * 1024 * 1024,
        headers={"User-Agent": BOT_UA},
    )
    if html is None:
        raise SystemExit(f"Wikisource didn't answer for {page}")
    # Zero-width marks show where the printed pages broke.
    text = html_to_markdown(clean_wikipedia_html(html, url)).replace("\u200b", "")
    return CompiledChapter(
        title=title, source_type="blog", source_url=url, author=author, language="en",
        content_md=text[text.index(opening) :],
    )


# Where the lecture ends and the questions from the room begin. The captions
# leave the questions out, and the answers don't stand without them.
LECTURE_END = "Let me pause there"

# Slips in the lecture's captions, read against what the sentence is about:
# "apatheia" is the freedom from the very thing these passages define.
CAPTION_FIXES = {
    "we call 'Apatheia' in Greek": "we call 'patheia' in Greek",
    "Stoic theories of 'Apatheia' and emotions": "Stoic theories of 'patheia' and emotions",
    "The word 'apatheia' means something like": "The word 'patheia' means something like",
    "same goddess, the anger of Peleus. Peleus' son": "Sing, goddess, the anger of Peleus' son",
    "in the form of emotion or advice": "in the form of emotion or a vice",
    "this sort of ocean of advice": "this sort of ocean of vice",
    "the greatest spices": "the greatest vices",
    "how I should raise or two children": "how I should raise our two children",
    "going to last its course": "going to run its course",
    # Chapter marks that hold a whole slide: their title only.
    "## Extirpation of Anger - The Stoics do not accept that there is an irrational part of "
    "the soul": "## Extirpation of anger",
}

ON_ANGER_NOTE = """\
Three voices on one question: what is anger for, and can we do without it? A \
university lecture sets out the ancient debate. Then Seneca makes the case \
against anger in his own words, and Francis Bacon, sixteen centuries later, \
answers that putting it out entirely is "but a bravery of the Stoics."

*Seneca on Anger* is a lecture by Monte Johnson, published on YouTube under the \
[Creative Commons Attribution license](https://creativecommons.org/licenses/by/3.0/). \
Its captions were corrected, the questions at the end were left out, and it was \
edited here from speech into prose, so its words are not verbatim. Seneca's \
*Of Anger*, translated by Aubrey Stewart, and Bacon's essay of 1625 are in the \
public domain and keep their wording."""


def _on_anger() -> CompiledBook:
    if not llm_available():
        raise SystemExit("on-anger needs a model. Set LLM_BASE_URL and LLM_MODEL.")
    lecture = draft(
        DiscoveredItem(
            title="Seneca on Anger", url="https://www.youtube.com/watch?v=gie_ttnMkcg",
            item_type="youtube", source_index=0, item_index=0,
        ),
        transcribe=False,
    ).chapter
    # The captions break their lines mid-sentence.
    content = re.sub(r"(?<!\n)\n(?!\n)", " ", lecture.content_md)
    content = content[: content.index(LECTURE_END)].rstrip()
    content = re.sub(r"(?m)^(## Stages of Emotional Reaction)\b.*$", r"\1", content)
    for slip, fixed in CAPTION_FIXES.items():
        if slip not in content:
            raise SystemExit(f"The captions changed, look at this fix again: {slip}")
        content = content.replace(slip, fixed)
    chapters = [
        lecture.model_copy(update={"content_md": content}),
        _wikisource(
            "Of_Anger/Book_I", "Of Anger, Book I", "Seneca, translated by Aubrey Stewart", "## I."
        ),
        _wikisource(
            "Essays,_civil_and_moral_(Harvard_Classics)/Of_Anger", "Of Anger", "Francis Bacon",
            "To seek to extinguish anger",
        ),
    ]
    chapters = edit_edition(chapters, [EDITORIAL])
    if not chapters[0].edited:
        raise SystemExit("The model didn't answer, so the lecture wasn't edited. Try again.")
    book = compile_book(chapters, "On Anger")
    book.subtitle = "A lecture, a dialogue and an essay"
    book.preface = ON_ANGER_NOTE
    return book


EXAMPLES = {
    "on-anger": _on_anger,
    "stoicism": lambda: _wikipedia("Stoicism", "Stoicism", "Epictetus", "Marcus_Aurelius"),
    "how-transformers-work": lambda: _wikipedia(
        "How transformers work",
        "Transformer_(deep_learning_architecture)",
        "Attention_(machine_learning)",
        "Large_language_model",
    ),
}


def main() -> None:
    init_db()
    for slug in sys.argv[1:] or EXAMPLES:
        book = EXAMPLES[slug]()
        if slug == "on-anger":
            render_book(book, OUT / f"{slug}.epub", OUT / f"{slug}.pdf")
        else:
            render_epub(book, OUT / f"{slug}.epub")
        (OUT / f"{slug}.md").write_text(book.to_markdown(), encoding="utf-8")
        print(slug, "ok")


if __name__ == "__main__":
    main()
