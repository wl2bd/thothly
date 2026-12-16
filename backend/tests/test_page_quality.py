"""Fixtures trimmed from real answers (2026-12-16) unless said otherwise."""

import pytest

from app.sources.page_quality import is_bot_wall, is_bot_wall_page, junk_reason

URL = "https://example.com/articles/the-piece"
PROSE = "<p>" + "A sentence that makes this page an article. " * 30 + "</p>"

# A journal archive's wall, fetched directly: it used to compile as a chapter.
CHALLENGE = (
    "<html><head><title>Client Challenge</title></head><body>"
    "<noscript>Please enable JavaScript to proceed.</noscript>"
    "<p>A required part of this site couldn’t load. This may be due to a browser extension, network "
    "issues, or browser settings. Please check your connection, disable any ad blockers, or try using "
    "a different browser.</p></body></html>"
)


@pytest.mark.parametrize("html", [
    CHALLENGE,
    # Cloudflare's interstitial: the message sits in <noscript>, the title gives it away.
    "<title>Just a moment...</title><noscript>Enable JavaScript and cookies to continue</noscript>",
    "<title>Attention Required! | Cloudflare</title><h1>Sorry, you have been blocked</h1>",
    "<title>Access Denied</title><h1>Access Denied</h1><p>You don't have permission to access this.</p>",
    "<title>403 Forbidden</title><center><h1>403 Forbidden</h1></center><hr>nginx",
    "<title>shop.example</title><p>Verify you are human by completing the action below.</p>",
    "<title>Vercel Security Checkpoint</title><p>We're verifying your browser</p>",
])
def test_challenge_and_refusal_pages_are_walls(html):
    assert is_bot_wall_page(html)


@pytest.mark.parametrize("title, body", [
    ("Access Denied: a history of locked doors", PROSE * 2),
    ("Just a moment", PROSE * 2),  # an essay may bear the title
    ("How CAPTCHAs work", "<p>You must solve the captcha to verify you are human.</p>" + PROSE),
    ("A short post", "<p>Four lines, and that is all.</p><p>Please enable JavaScript to view the comments.</p>"),
    ("My web app", "<div id=root></div><noscript>You need to enable JavaScript to run this app.</noscript>"),
    ("403 days at sea", PROSE * 2),
])
def test_articles_and_app_shells_are_not_walls(title, body):
    assert not is_bot_wall_page(f"<html><head><title>{title}</title></head><body>{body}</body></html>")


def test_a_wall_read_through_a_renderer_is_still_a_wall():
    # TinyFish reads a challenge page as text and reports no error.
    text = "A required part of this site couldn’t load. This may be due to a browser extension."
    assert is_bot_wall("Client Challenge", text)
    assert is_bot_wall(None, text)


def test_real_content_passes():
    assert junk_reason(PROSE, url=URL, title="The piece") is None
    assert junk_reason("<p>A short post can be four lines long, as long as it says something to whoever "
                       "came to read it today.</p>", url=URL) is None
    assert junk_reason('<img src="a.png"/><p>One photo.</p>', url=URL) is None
    assert junk_reason("<p>" + "活字印刷术是中国古代的一项重要发明对世界文明的发展产生了深远影响" + "</p>", url=URL) is None


@pytest.mark.parametrize("content, reason", [
    ("", "nothing to read"),
    ("<p> </p>", "nothing to read"),
    # A web app: the extractor kept the <noscript> line.
    ("<p>You need to enable JavaScript to run this app.</p>", "a bot challenge or refusal page"),
    ("<p>Sign in</p><p>Purchase</p>", "too little text"),
    ("<ul>" + "<li><a href='/x'>About our company</a></li>" * 12 + "</ul>", "only navigation"),
])
def test_junk_is_named(content, reason):
    assert junk_reason(content, url=URL, title="Page") == reason


def test_an_article_url_that_lands_on_another_companys_homepage_is_junk():
    # A magazine that geo-redirects to its owner: 450 words of corporate prose, so length can't tell.
    assert junk_reason(
        PROSE * 2, url="https://www.magazine.example/topics/rivers/the-long-river",
        title="Acme Media Group", landed_url="https://www.acmemedia.test/homepage",
    ) == "redirected to another site's homepage"


def test_a_site_whose_every_page_claims_to_be_its_home_keeps_its_articles():
    # A common template mistake: the canonical link is the home on every page.
    assert junk_reason(PROSE, url=URL, landed_url="https://www.example.com/") is None


def test_a_homepage_needs_a_real_paragraph():
    tiles = "<p>Solutions for teams of every size</p>" * 12
    assert junk_reason(tiles, url="https://corp.example/") == "a homepage, not an article"
    assert junk_reason(tiles, url=URL) is None
    assert junk_reason(PROSE, url="https://essay.example/") is None
