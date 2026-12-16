"""The PDF edition, and how the three formats leave the app. Tests that render
for real need Pandoc and are skipped without it."""

import shutil
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from PIL import Image

from app.jobs import repository
from app.jobs.outputs import output_file
from app.pipeline.models import CompiledBook, CompiledChapter
from app.render import book as book_module
from app.render import pdf
from app.render.book import render_book
from app.render.epub import Layout, RenderError, laid_out, package_epub
from tests.conftest import confirmed_job

needs_pandoc = pytest.mark.skipif(shutil.which("pandoc") is None, reason="Pandoc isn't installed")

HOSTILE = r"""
Write to @someone, see [below](#nowhere) and [there](/relative), pay $5 or \$6, #hashtag, *stars*_.

A formula $x^2 + \frac{1}{2}$ and a note.[^fn1]

[^fn1]: The note, with [a link](https://example.com/a_b).

```{=typst}
#panic("a source ran code")
```

`#panic("inline")`{=typst}

## Twice

---

## Twice

> A quote

| a | b |
|---|---|
| 1 | 2 |

```python
print("#not-typst")
```
"""


def _book(content: str = HOSTILE, title: str = 'A "quoted" #title \\ 😀') -> CompiledBook:
    return CompiledBook(
        title=title, generated_at=datetime(2026, 6, 29, tzinfo=timezone.utc), language="en",
        chapters=[
            CompiledChapter(
                title=name, source_type="blog", source_url="https://example.com/x",
                author="Ana", language=language, content_md=content,
            )
            for name, language in (("One", "en"), ("Deux #2 @x", "fr"))
        ],
    )


def _is_pdf(path) -> bool:
    data = path.read_bytes()
    return data.startswith(b"%PDF-")


@needs_pandoc
def test_text_from_the_web_cannot_break_or_drive_the_compiler(tmp_path):
    attempts = []
    real = pdf._typeset
    with (
        patch.object(pdf, "_typeset", side_effect=lambda *a: (attempts.append(a[2]), real(*a))),
        laid_out(_book()) as layout,
    ):
        out = pdf.render_pdf(_book(), tmp_path / "out" / "b.pdf", layout)
    assert _is_pdf(out)
    assert attempts == [pdf._READER]  # at the first try, formulas included


@needs_pandoc
def test_images_the_compiler_cannot_open_are_converted_or_left_out(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    Image.new("RGB", (900, 500), (90, 90, 90)).save(media / "a.webp")
    Image.new("RGB", (300, 3000), (90, 90, 90)).save(media / "b.png")
    (media / "c.img").write_bytes(b"not an image")
    text = "\n\n".join(f"![A \"cap\"]({media.as_posix()}/{n})" for n in ("a.webp", "b.png", "c.img"))
    layout = Layout(markdown=f"# One\n\n{text}", media_dir=media, cover_path=None)
    work = tmp_path / "work"
    work.mkdir()
    markdown = pdf._bring_images(layout, work)
    assert "(img-a.png)" in markdown and "(img-b.png)" in markdown
    assert sorted(f.name for f in work.iterdir()) == ["img-a.png", "img-b.png"]
    assert _is_pdf(pdf.render_pdf(_book(), tmp_path / "b.pdf", layout))


@needs_pandoc
def test_an_image_that_stops_the_compiler_costs_the_images_not_the_book(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    (media / "bad.svg").write_text("<svg", encoding="utf-8")
    layout = Layout(f"# One\n\n![x]({media.as_posix()}/bad.svg)\n\nText.", media, None)
    assert _is_pdf(pdf.render_pdf(_book(), tmp_path / "b.pdf", layout))


def test_without_the_compiler_the_pdf_says_so(tmp_path):
    with patch.object(pdf, "find_spec", return_value=None), pytest.raises(RenderError, match="typst"):
        pdf.render_pdf(_book(), tmp_path / "b.pdf", Layout("x", tmp_path, None))


def test_without_pandoc_the_pdf_fails_cleanly(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf.settings, "pandoc_binary", "no-such-pandoc")
    with pytest.raises(RenderError, match="couldn't run"):
        pdf.render_pdf(_book(), tmp_path / "b.pdf", Layout("x", tmp_path, None))


def test_a_book_ships_without_its_pdf_rather_than_not_at_all(tmp_path):
    with (
        patch.object(book_module, "package_epub") as epub,
        patch.object(book_module, "render_pdf", side_effect=RenderError("no")),
    ):
        render_book(_book(), tmp_path / "b.epub", tmp_path / "b.pdf")
    epub.assert_called_once()


@needs_pandoc
def test_the_epub_carries_its_title_typeface(tmp_path):
    import zipfile

    with laid_out(_book()) as layout:
        out = package_epub(_book(), tmp_path / "b.epub", layout)
    with zipfile.ZipFile(out) as archive:
        names = archive.namelist()
        css = next(archive.read(n).decode() for n in names if n.endswith(".css"))
    assert any(n.endswith("fonts/Prociono.otf") for n in names)
    assert "../fonts/Prociono.otf" in css


# --- Leaving the app ---------------------------------------------------------
def _finished() -> str:
    from tests.test_runner import _video

    job_id = confirmed_job(_video(0))
    repository.update_job_status(job_id, "completed", book_title="My Book")
    output_file(job_id, "epub").parent.mkdir(parents=True, exist_ok=True)
    output_file(job_id, "epub").write_bytes(b"epub")
    return job_id


def test_the_pdf_is_downloaded_under_the_books_name(client):
    job_id = _finished()
    output_file(job_id, "pdf").write_bytes(b"%PDF-")

    response = client.get(f"/jobs/{job_id}/download?format=pdf")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "my-book.pdf" in response.headers["content-disposition"]
    assert client.get(f"/jobs/{job_id}").json()["pdf_bytes"] == 5


def test_a_book_without_a_pdf_says_so(client):
    job_id = _finished()
    assert client.get(f"/jobs/{job_id}").json()["pdf_bytes"] is None
    response = client.get(f"/jobs/{job_id}/download?format=pdf")
    assert response.status_code == 404
    assert "PDF" in response.json()["detail"]


def test_the_command_line_offers_the_pdf():
    from app.cli import build_parser

    args = build_parser("thothly").parse_args(["compile", "https://example.com", "-f", "pdf"])
    assert args.format == "pdf"
