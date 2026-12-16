"""Is this page something to read? Deterministic checks, no model, no request.

A site that blocks scrapers still answers: with a challenge page, a "403" page
or its company's homepage. Each has a title and some text, so nothing downstream
can tell it from an article, and it used to become a chapter. The checks run on
the raw page, then on the extracted text, whoever fetched it: a rendering
service gets served the same challenge pages.

They lean towards keeping. A real article is never short AND worded like a
challenge, so wording alone never rejects: an essay about CAPTCHAs stays, and so
does a four-line post.
"""

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from app.search.web import host, is_home

# A challenge page is a few lines long. Past these, the words are an article's.
_WALL_TITLE_MAX_WORDS = 150
_WALL_TEXT_MAX_WORDS = 120
# With no picture either, this is a stub or a label, not a text.
_MIN_WORDS = 15
# A menu: nearly all of it links, next to nothing said between them.
_NAV_LINK_SHARE = 0.8
_NAV_MAX_PROSE_WORDS = 40
# A homepage that holds an article has at least one real paragraph.
_PARAGRAPH_WORDS = 40

# What challenge and refusal pages call themselves, up to a site's suffix.
_WALL_TITLE = re.compile(
    r"^(client challenge|just a moment|attention required|access denied|access to this page "
    r"has been denied|(error )?(403|429|503)\b.*|robot or human|are you (a )?(human|robot)|"
    r"human verification|verify(ing)? (that )?you are (a )?human|(vercel )?security check(point)?|"
    r"pardon our interruption|checking your browser|ddos-guard|bot verification|"
    r"you have been blocked|request blocked|too many requests)"
    r"\W*($|\s[-–—|·•:]\s|\|)",
    re.IGNORECASE,
)

_WALL_TEXT = re.compile(
    # "to view the comments" is Disqus's line under a short, real post.
    r"(please|need to|must) (turn on|enable) (javascript|js)\b(?! to (view|see) (the |our )?comments)|"
    r"javascript (is|has been) (disabled|blocked|not enabled)|"
    r"enable javascript and cookies|"
    r"a required part of this site couldn.t load|"
    r"verify(ing)? (that )?you are (a |not a )?(human|robot)|"
    r"(prove|confirm) (that )?you.re (human|not a robot)|"
    r"(complete|solve) the (security check|captcha)|"
    r"checking (your browser|if the site connection is secure)|"
    r"review the security of your connection|"
    r"unusual (traffic|activity) (from|coming from|on) your|"
    r"you (don.t|do not) have permission to access|"
    r"you have been blocked|"
    r"access to this page has been denied|"
    r"cloudflare ray id",
    re.IGNORECASE,
)

# Scripts with no space between words: two characters count as about one word.
_UNSPACED = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]")


def is_bot_wall(title: str | None, text: str) -> bool:
    """A challenge or refusal page, from its title and visible text."""
    words = _count_words(text)
    if words <= _WALL_TITLE_MAX_WORDS and _WALL_TITLE.match(" ".join((title or "").split())):
        return True
    return words <= _WALL_TEXT_MAX_WORDS and bool(_WALL_TEXT.search(" ".join(text.split())))


def is_bot_wall_page(html: str) -> bool:
    """`is_bot_wall` on a page as downloaded. A script-only page (a web app's
    empty shell) is not one: its <head> can still declare a feed."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else None
    for tag in soup(["script", "style", "noscript", "template", "title"]):
        tag.decompose()
    return is_bot_wall(title, soup.get_text(" ", strip=True))


def junk_reason(
    content_html: str, *, url: str, title: str | None = None, landed_url: str | None = None
) -> str | None:
    """Why extracted content is not an article, or None when it can be one.

    `landed_url` is where the page says it lives, or where a redirect ended.
    """
    soup = BeautifulSoup(content_html or "", "html.parser")
    text = soup.get_text(" ", strip=True)
    has_figure = soup.find(["img", "graphic"]) is not None
    if not text and not has_figure:
        return "nothing to read"
    if is_bot_wall(title, text):
        return "a bot challenge or refusal page"
    # Asked for an article, sent to another company's front door.
    if landed_url and not _is_front_door(url) and _is_front_door(landed_url) and _site(url) != _site(landed_url):
        return "redirected to another site's homepage"
    words = _count_words(text)
    if words < _MIN_WORDS and not has_figure:
        return "too little text"
    link_words = sum(
        _count_words(a.get_text(" ", strip=True)) for a in soup.find_all(["a", "ref"])
    )
    if link_words >= _NAV_LINK_SHARE * words and words - link_words < _NAV_MAX_PROSE_WORDS and not has_figure:
        return "only navigation"
    if _is_front_door(landed_url or url) and not any(
        _count_words(p.get_text(" ", strip=True)) >= _PARAGRAPH_WORDS
        for p in soup.find_all(["p", "li", "blockquote", "td"])
    ):
        return "a homepage, not an article"
    return None


def _count_words(text: str) -> int:
    return len(text.split()) + len(_UNSPACED.findall(text)) // 2


def _is_front_door(url: str) -> bool:
    last = urlsplit(url).path.rstrip("/").rsplit("/", 1)
    return is_home(url) or (last[0] == "" and last[-1].lower() in _HOME_PAGES)


_HOME_PAGES = {"home", "homepage", "index.html", "index.htm", "index.php"}


def _site(url: str) -> str:
    """The host's last two labels: blog.example.com and example.com are one site."""
    return ".".join(host(url).split(".")[-2:])
