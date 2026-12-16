"""How the polish guard and the audit measure whether a text kept its words.

Case and punctuation are ignored: adding them is exactly what the polish roles
are for, so it must not register as a change in content. The audit measures with
the same functions the guard enforces with.

Editorial prose is the one role allowed to change the words, so word order says
nothing about it. `editorial_fault` checks what must survive a rewrite instead:
the substance of every passage, the figures, the links, who is speaking, and
the language.
"""

import re
from collections import Counter
from difflib import SequenceMatcher

from app.pipeline.i18n import detect_language
from app.pipeline.numerals import spoken_figures

_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)


def norm_words(text: str) -> list[str]:
    return _NON_WORD.sub(" ", text.lower()).split()


def similarity(a: list[str], b: list[str]) -> float:
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


# A model that starts answering instead of transforming. Anchored at the start
# of the text, where a preamble lands; the same words mid-chapter are the
# author's own.
META_TEXT = re.compile(
    r"\A\s*(here(?: is|['’]s)|voici|certainly|bien sûr|sure[,!]|as requested|"
    r"the (?:corrected|edited|cleaned)|le texte (?:corrigé|édité))\b",
    re.I,
)

# Asking for likes and subscriptions: the channel's business, not the subject.
CHANNEL_TALK = re.compile(
    r"\b(link in the description|lien (?:en|dans la) description|"
    r"(?:don'?t forget to )?subscribe\b|"
    r"abonnez[- ]vous|abonne[- ]toi|(?:vous |t')?abonner à (?:la |ma |cette )?chaîne|"
    r"like (?:and|et) subscribe|smash that like|lâchez un like|"
    r"hit the bell|cliquez sur la cloche)",
    re.I,
)

# Sponsor reads announce themselves: the segment is almost always introduced by
# a thank-you or a discount code.
SPONSOR_HINT = re.compile(
    r"\b(sponsor(?:ed|s|ise|isé)?\s+(?:by|par)|this (?:video|episode) is sponsored|"
    r"merci à .{0,40} de sponsoriser|promo ?code|code promo|use (?:my|the) code|"
    r"avec le code|% ?off (?:your|with)|premier(?:s)? (?:mois|abonnement) offert)\b",
    re.I,
)


def looks_promotional(text: str) -> bool:
    return bool(CHANNEL_TALK.search(text) or SPONSOR_HINT.search(text))


# --- Editorial prose ---------------------------------------------------------
# Spoken text loses a good part of its length once written down: false starts,
# repetitions, "you know". Half is already a lot; less is a summary.
_MIN_LENGTH = 0.45
_MAX_LENGTH = 1.15
_LENGTH_SLACK = 60  # letters, so a one-line passage isn't held to the percent
# A window of the source whose own content words are mostly absent is missing.
_WINDOW_WORDS = 100
_WINDOW_KEPT = 0.3
# Dropping one aside is editing; this many words in a row is a hole (what an
# answer cut short looks like), and so is this share of the whole.
_MAX_HOLE_WORDS = 200
_MAX_MISSING = 0.3
_MIN_RECALL = 0.5
_MAX_NOVELTY = 0.35
_MIN_STEMS = 20  # too few content words to read a proportion from
_MAX_LIST_SHARE = 0.2

SPEAKER_LABEL = re.compile(r"(?m)^\*\*([^*\n]{1,80}?)\s*:\*\*")
_LINK = re.compile(r"https?://[^\s)\]>\"]+|\[\^[\w-]+\]")
_LIST_LINE = re.compile(r"(?m)^\s*(?:[-*+]|\d{1,3}[.)])\s+(.*)$")
# Scripts written without spaces: compared by pairs of characters.
_UNSPACED = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\u0e00-\u0e7f]")


def editorial_fault(
    src: str,
    out: str,
    *,
    cuts: list[str] | None = None,
    labels: frozenset[str] = frozenset(),
    known: str = "",
) -> str | None:
    """Why `out` can't stand as the written edition of `src`, or None when it can.

    `cuts` are the paragraphs of `src` that may go (sponsor reads, outros),
    `labels` the speakers known from the rest of the chapter, `known` the names
    the editor was given beside the passage.
    """
    out = out.strip()
    if not out:
        return "empty"
    if META_TEXT.search(out) and not _opens_like(src, out):
        return "opens with a preamble"

    may_go = set(cuts or ())
    paragraphs = [p for p in src.split("\n\n") if p.strip()]
    kept = [p for p in paragraphs if p not in may_go and not looks_promotional(p)]
    kept_text = "\n\n".join(kept)

    length = _letters(out)
    if length > _MAX_LENGTH * _letters(src) + _LENGTH_SLACK:
        return "longer than the source"
    if length < _MIN_LENGTH * _letters(kept_text) - _LENGTH_SLACK:
        return "much shorter than the source"
    if _cut_short(out) and norm_words(out)[-1:] != norm_words(src)[-1:]:
        return "stops mid-sentence"

    src_language, out_language = detect_language(src), detect_language(out)
    if src_language and out_language and src_language != out_language:
        return "changed language"

    return (
        _speaker_fault(src, kept, out, labels)
        or _link_fault(src, kept_text, out)
        or _figure_fault(f"{src}\n{known}", out)
        or _list_fault(src, out)
        or _substance_fault(src, kept, out, known)
    )


def _letters(text: str) -> int:
    return sum(len(word) for word in norm_words(text))


def _opens_like(src: str, out: str) -> bool:
    """The speaker's own "So, here's the thing", once its "so" is gone."""
    said, written = (
        " ".join(norm_words(re.sub(r"['’]s\b", " is", text))) for text in (src, out)
    )
    return f" {' '.join(written.split()[:4])} " in f" {said} "


def _cut_short(out: str) -> bool:
    """Ends on a letter or a comma although the text is otherwise punctuated. A
    passage can end that way itself: the caller checks they end on the same word."""
    return (out[-1].isalnum() or out[-1] in ",;") and bool(re.search(r"[.!?…]\s", out))


def _stems(text: str) -> set[str]:
    """Content words, shortened so an inflection change still matches."""
    stems: set[str] = set()
    for word in norm_words(text):
        if _UNSPACED.search(word):
            stems.update(word[i : i + 2] for i in range(len(word) - 1))
        elif len(word) >= 5:
            stems.add(word[:5])
    return stems


def _substance_fault(src: str, kept: list[str], out: str, known: str) -> str | None:
    out_stems = _stems(out)
    if len(out_stems) >= _MIN_STEMS:
        new = out_stems - _stems(src) - _stems(known)
        if len(new) / len(out_stems) > _MAX_NOVELTY:
            return "too many words the source doesn't have"

    wanted = _stems("\n".join(kept))
    if len(wanted) >= _MIN_STEMS and len(wanted & out_stems) / len(wanted) < _MIN_RECALL:
        return "too little of the source left"

    # A missing passage shows in the words only it uses: the vocabulary a whole
    # talk shares is found everywhere and says nothing.
    windows = []
    for paragraph in kept:
        words = paragraph.split()
        for i in range(0, len(words), _WINDOW_WORDS):
            window = words[i : i + _WINDOW_WORDS]
            windows.append((len(window), _stems(" ".join(window))))
    seen_in = Counter(stem for _, stems in windows for stem in stems)
    missing = hole = 0
    for size, stems in windows:
        own = {stem for stem in stems if seen_in[stem] <= 2}
        if len(own) >= 3 and len(own & out_stems) / len(own) < _WINDOW_KEPT:
            missing += size
            hole += size
            if hole >= _MAX_HOLE_WORDS:
                return "a whole passage is missing"
        else:
            hole = 0
    if missing >= _WINDOW_WORDS and missing > _MAX_MISSING * sum(size for size, _ in windows):
        return "a whole passage is missing"
    return None


_FIGURE = re.compile(r"\d(?:[\d.,  ']*\d)?")


def _figure_fault(src: str, out: str) -> str | None:
    """A figure the source never gives. Separators don't count ("1 500", "1,500"
    and "1500" are one figure), nor does the writing ("fifteen" and "15"), and a
    lone digit is too common to tell."""
    said: set[str] = set()
    for figure in _FIGURE.findall(src):
        # A run may be two figures side by side ("in 2020, 300 people").
        said.update((re.sub(r"\D", "", figure), *re.findall(r"\d+", figure)))
    said |= spoken_figures(src, detect_language(src))
    for figure in _FIGURE.findall(_LIST_LINE.sub(r"\1", out)):
        if re.sub(r"\D", "", figure) in said:
            continue
        if any(part not in said for part in re.findall(r"\d{2,}", figure)):
            return f"figure not in the source: {figure}"
    return None


def _link_fault(src: str, kept: str, out: str) -> str | None:
    links = set(_LINK.findall(out))
    if links - set(_LINK.findall(src)):
        return "link not in the source"
    if set(_LINK.findall(kept)) - links:
        return "lost a link or a footnote"
    return None


def _list_fault(src: str, out: str) -> str | None:
    def listed(text: str) -> int:
        return sum(len(line.split()) for line in _LIST_LINE.findall(text))

    if listed(out) - listed(src) > _MAX_LIST_SHARE * len(out.split()):
        return "turned into a list"
    return None


# Someone else's words as captions put them in the running text: "(student
# speaks - why?)". A bare "(student speaks)" reports a turn nobody wrote down:
# what follows it is the main speaker again, and takes no label.
_ASIDE = re.compile(r"[(\[]\s*([^()\[\]:–—-]{2,40}?)\s*[:–—-]+\s*(\w[^()\[\]]*)")
_MIN_ASIDE_SHARE = 0.6


def _label_fault(src: str, out: str, labels: set[str]) -> bool:
    """Whether a label the source doesn't use names someone it never quotes, or
    is put on words the source gives to somebody else."""
    asides = [
        (set(norm_words(who)), set(norm_words(words))) for who, words in _ASIDE.findall(src)
    ]
    for paragraph in out.split("\n\n"):
        label = SPEAKER_LABEL.match(paragraph.strip())
        if not label or label.group(1) not in labels:
            continue
        name = set(norm_words(label.group(1)))
        said: set[str] = set().union(*(words for who, words in asides if name <= who))
        written = set(norm_words(paragraph.strip()[label.end() :]))
        if not said or len(written & said) < _MIN_ASIDE_SHARE * len(written):
            return True
    return False


def _speaker_fault(
    src: str, kept: list[str], out: str, labels: frozenset[str]
) -> str | None:
    """Who says what is a fact: no new speaker, and none who carries a real
    share of the passage may vanish."""
    spoken = set(SPEAKER_LABEL.findall(out))
    new = spoken - set(SPEAKER_LABEL.findall(src)) - labels
    if new and _label_fault(src, out, new):
        return "speaker not in the source"

    words: dict[str, int] = {}
    current: str | None = None
    for paragraph in kept:
        label = SPEAKER_LABEL.match(paragraph)
        current = label.group(1) if label else current
        if current:
            words[current] = words.get(current, 0) + len(paragraph.split())
    floor = max(40, 0.15 * sum(words.values()))
    if any(count >= floor and name not in spoken for name, count in words.items()):
        return "lost a speaker"
    return None
