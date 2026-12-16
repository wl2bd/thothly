"""Blocked and empty pages: refused, or read again through TinyFish."""

from unittest.mock import patch

import pytest

from app.core import gateway
from app.core.gateway import GatewayResponse
from app.core.net import BlockedURLError
from app.pipeline.html_md import html_to_markdown
from app.sources import blog, discovery
from app.sources.blog import Paywalled, ScrapeUnavailable, scrape_article, scrape_rendered
from app.sources.models import SourceSpec
from tests.test_page_quality import CHALLENGE

URL = "https://press.example.com/topics/rivers/the-long-river"
TEXT = "A sentence that makes this page an article. " * 30
ARTICLE = f"<html><head><title>T</title></head><body><article><h1>T</h1><p>{TEXT}</p></article></body></html>"


def _answer(text=f"<html><body><h1>The Long River</h1><p>{TEXT}</p></body></html>", **page):
    row = {
        "url": URL, "final_url": URL, "title": "The Long River | PRESS", "language": "en",
        "author": "A. Writer", "published_date": "2023-07-14T19:57:54+00:00", "text": text, **page,
    }
    return GatewayResponse(200, {"results": [row], "errors": []}, "monid")


def _refused(code):
    return GatewayResponse(200, {"results": [], "errors": [{"url": URL, "error": code}]}, "monid")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(blog, "assert_public_url", lambda url: None)


@pytest.fixture
def monid(monkeypatch):
    """Monid configured; set `.return_value` to what TinyFish answers."""
    monkeypatch.setattr(gateway.settings, "monid_api_key", "m")
    with patch.object(gateway, "_call_monid", return_value=_answer()) as call:
        yield call


@pytest.mark.parametrize("page", [
    None,  # 403, 429, unreachable
    "<html><head><title>App</title></head><body><div id=root></div><noscript>You need to enable "
    "JavaScript to run this app.</noscript></body></html>",
    CHALLENGE,
])
def test_a_page_we_cannot_read_is_read_rendered(monid, page):
    with patch.object(blog, "fetch_page", return_value=page):
        article = scrape_article(URL)
    assert monid.call_args.args[:2] == ("tinyfish", "/free/fetch")
    assert monid.call_args.args[3] == {"urls": [URL], "format": "html"}
    assert article.title == "The Long River"
    assert article.author == "A. Writer" and article.language == "en"
    assert article.published_at.date().isoformat() == "2023-07-14"
    assert TEXT.strip() in html_to_markdown(article.content_html)


def test_a_page_redirected_to_a_corporate_homepage_is_read_rendered(monid):
    home = ARTICLE.replace("</head>", '<link rel="canonical" href="https://corp.example/"></head>')
    with patch.object(blog, "fetch_page", return_value=home):
        assert scrape_article(URL).title == "The Long River"


def test_a_readable_page_never_leaves_for_the_renderer(monid):
    with patch.object(blog, "fetch_page", return_value=ARTICLE):
        scrape_article(URL)
    monid.assert_not_called()


def test_a_paywalled_page_never_leaves_for_the_renderer(monid):
    paid = ARTICLE.replace("<h1>", '<div class="paywall">Subscribe</div><h1>')
    with patch.object(blog, "fetch_page", return_value=paid), pytest.raises(Paywalled):
        scrape_article(URL)
    monid.assert_not_called()


def test_without_a_key_junk_is_refused_and_nothing_is_called():
    with patch.object(blog, "fetch_page", return_value=CHALLENGE), \
         patch.object(gateway, "_call_monid") as call, pytest.raises(ScrapeUnavailable):
        scrape_article(URL)
    call.assert_not_called()


@pytest.mark.parametrize("answer", [
    # As TinyFish really answers on some walls: the wall's text, and no error.
    _answer("<p>A required part of this site couldn’t load. Please check your connection.</p>",
            title="Client Challenge"),
    _answer(final_url="https://corp.example/"),
    _answer("<html><body></body></html>"),
    _refused("bot_blocked"),
    GatewayResponse(429, None, "monid"),
    GatewayResponse(400, {"error": "bad"}, "monid"),
])
def test_what_the_renderer_returns_is_held_to_the_same_checks(monid, answer):
    monid.return_value = answer
    with pytest.raises(ScrapeUnavailable):
        scrape_rendered(URL)


@pytest.mark.parametrize("text", [
    f"<p>{TEXT * 4}</p><p>This post is for paid subscribers</p>",
    # The abstract page of an article sold as a PDF.
    "<h1>A Study of River Trade</h1><p>Get access</p><p>This content is only available "
    "as a PDF.</p><p>You do not currently have access to this article.</p><h2>Sign in</h2>" + "<p>Purchase</p>" * 200,
])
def test_a_paid_page_read_rendered_is_still_paid(monid, text):
    monid.return_value = _answer(text)
    with pytest.raises(Paywalled):
        scrape_rendered(URL)


def test_what_sits_above_the_title_is_left_out(monid):
    monid.return_value = _answer(f"<p>By: Editors</p><div><p>Science</p><h1>The Long River</h1></div><p>{TEXT}</p>")
    md = html_to_markdown(scrape_rendered(URL).content_html)
    assert md.startswith("# The Long River")


def test_a_rendered_page_is_fetched_once_but_a_refusal_is_asked_again(monid):
    monid.return_value = _refused("timeout")
    for _ in range(2):
        with pytest.raises(ScrapeUnavailable):
            scrape_rendered(URL)
    assert monid.call_count == 2
    monid.return_value = _answer()
    assert scrape_rendered(URL).content_html == scrape_rendered(URL).content_html
    assert monid.call_count == 3


def test_an_internal_address_is_never_sent_to_the_renderer(monid, monkeypatch):
    def refuse(url):
        raise BlockedURLError("internal")

    monkeypatch.setattr(blog, "assert_public_url", refuse)
    with pytest.raises(ScrapeUnavailable):
        scrape_article("http://192.168.1.4/admin/page")
    monid.assert_not_called()


def test_fetch_page_treats_a_wall_as_no_page():
    with patch.object(blog.trafilatura, "fetch_url", return_value=CHALLENGE), \
         patch.object(blog, "_browser_fetch", return_value=ARTICLE):
        assert blog.fetch_page(URL, 5) == ARTICLE  # the browser UA got through
    with patch.object(blog.trafilatura, "fetch_url", return_value=CHALLENGE), \
         patch.object(blog, "_browser_fetch", return_value=CHALLENGE):
        assert blog.fetch_page(URL, 5) is None


def test_discovery_reads_a_blocked_page_rendered_without_downloading_it_twice(monid):
    with patch.object(discovery, "fetch_page", return_value=None), \
         patch.object(blog, "fetch_page") as again:
        _, [item] = discovery.discover_source(SourceSpec(url=URL, query="q", title="From search"), 0)
    assert (item.title, item.unreadable) == ("The Long River", False)
    again.assert_not_called()


def test_discovery_leaves_out_a_page_nobody_can_read(monid):
    monid.return_value = _refused("bot_blocked")
    with patch.object(discovery, "fetch_page", return_value=None):
        _, [item] = discovery.discover_source(SourceSpec(url=URL, query="q", title="From search"), 0)
    assert (item.title, item.unreadable) == ("From search", True)
