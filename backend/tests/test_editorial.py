"""Editorial prose: the plan, the passages, the guard, and the compile around
them. Every model answer is faked."""

import json
import re
from unittest.mock import patch

import pytest

import app.core.database as db
from app.jobs import repository, runner
from app.jobs.models import DiscoveredItemResponse
from app.jobs.outputs import output_file
from app.pipeline import cleanup, editorial
from app.pipeline.cleanup import CompileStopped
from app.pipeline.editorial import EditionPlan, edit_chapter, edit_edition, plan_edition, reading_order
from app.pipeline.fidelity import editorial_fault
from app.pipeline.llm import LLMError
from app.pipeline.models import CompiledBook, CompiledChapter
from app.pipeline.providers import Endpoint
from app.pipeline.roles import AI_POLISH, COPYEDIT, EDITORIAL, NOTHING_LEFT, PUNCTUATE, ROLES, SECTIONS, get_role
from app.sources.models import Article, Transcript, TranscriptSegment
from tests.conftest import confirmed_job

INTRO = (
    "Hey guys, welcome back to the channel. Uh, before we start, don't forget to subscribe "
    "and hit the bell, it really helps us out, you know."
)
BODY = (
    "So, uh, today I want to talk about how, you know, espresso extraction actually works, because "
    "honestly, most people they get this wrong. So basically when you, when you push hot water through "
    "ground coffee, the acids come out first, right, and then the sugars, and then the bitter compounds. "
    "And so if you stop too early, you get something sour."
)
MORE = (
    "And I remember, like, back in 2014, I was working in this tiny bar in Trieste, and the owner, "
    "Marco, he would throw away the first 3 shots every single morning. Every morning! And I thought he "
    "was crazy, right? But what he was doing, he was, uh, he was seasoning the grinder, because the "
    "burrs were cold and the dose was, was drifting by almost 15 percent."
)
SPONSOR = (
    "This video is sponsored by BeanBox. They ship fresh beans to your door every month, and if you "
    "use my code TRIESTE you get 20% off your first order, so check them out."
)
OUTRO = "Alright, so that's it for today guys, like and subscribe, and I'll see you in the next one. Bye!"

EDITED = (
    "Most people get espresso extraction wrong. When you push hot water through ground coffee, the acids "
    "come out first, then the sugars, then the bitter compounds. If you stop too early, you get something "
    "sour.\n\n"
    "Back in 2014, I was working in a tiny bar in Trieste. The owner, Marco, would throw away the first 3 "
    "shots every single morning. I thought he was crazy, but he was seasoning the grinder: the burrs were "
    "cold, and the dose was drifting by almost 15 percent."
)
TALK = "\n\n".join([INTRO, BODY, MORE, SPONSOR, OUTRO])


def _chapter(text: str = TALK, kind: str = "youtube", title: str = "Espresso", **extra) -> CompiledChapter:
    return CompiledChapter(
        title=title, source_type=kind, source_url="https://example.com/x",
        content_md=text, language="en", **extra,
    )


def _passage(user: str) -> str:
    return re.search(r"<passage>\n(.*?)\n</passage>", user, re.S).group(1)


def _answers(monkeypatch, *, plan="{}", edit=lambda passage: passage):
    """Answer the plan with `plan`, and each passage with `edit(passage)`.
    An LLMError in place of an answer is raised. Returns the calls made."""
    calls: list[tuple[str, str]] = []

    def fake(system, user, **_kw):
        planning = "<passage>" not in user
        calls.append(("plan" if planning else "edit", user))
        answer = plan if planning else edit(_passage(user))
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    monkeypatch.setattr(cleanup, "complete", fake)
    return calls


def _cached_rows() -> int:
    with db.get_connection() as conn:
        return conn.execute("SELECT COUNT(*) c FROM transcript_llm_cache").fetchone()["c"]


# --- The role ----------------------------------------------------------------
def test_the_role_is_opt_in_and_says_that_it_rewrites():
    role = get_role(EDITORIAL)
    assert role.tier == "extra" and role.scope == "item"
    assert EDITORIAL not in AI_POLISH
    assert "Rewrites" in role.description


def test_no_role_shows_the_reader_its_machinery():
    for role in ROLES:
        shown = f"{role.label} {role.description}".lower()
        assert "llm" not in shown and "cleanup" not in shown


def test_the_prompt_names_the_language():
    assert "French" in get_role(EDITORIAL).prompt("fr-FR")
    assert "the language of the passage" in get_role(EDITORIAL).prompt(None)


# --- The guard ---------------------------------------------------------------
def test_an_honest_edit_stands():
    assert editorial_fault(TALK, EDITED) is None


def test_an_honest_french_edit_stands():
    src = (
        "Alors du coup, euh, ce que je voulais vous dire c'est que, voilà, la mémoire elle fonctionne "
        "pas du tout comme un disque dur, hein. En fait à chaque fois que vous vous rappelez un souvenir, "
        "et bah vous le reconstruisez, vous le modifiez un petit peu, voilà. Et donc Elizabeth Loftus, "
        "elle a montré ça dans les années 1970 avec des accidents de voiture, elle changeait juste un "
        "verbe dans la question et les gens ils se souvenaient d'une vitesse différente."
    )
    out = (
        "La mémoire ne fonctionne pas du tout comme un disque dur. Chaque fois que vous vous rappelez un "
        "souvenir, vous le reconstruisez et vous le modifiez un peu. Elizabeth Loftus l'a montré dans les "
        "années 1970 avec des accidents de voiture : il suffisait de changer un verbe dans la question "
        "pour que les gens se souviennent d'une vitesse différente."
    )
    assert editorial_fault(src, out) is None


LONG = "\n\n".join(
    f"Paragraph about {a} explains carefully why {b} matters whenever {c} changes, and the {a} example "
    f"returns twice because {b} surprises everybody who studies {c} without preparation or patience. " * 3
    for a, b, c in [
        ("glaciers", "pressure", "temperature"), ("bridges", "tension", "loading"),
        ("orchids", "pollination", "humidity"), ("violins", "resonance", "varnish"),
        ("markets", "liquidity", "confidence"), ("volcanoes", "viscosity", "silica"),
        ("languages", "grammar", "migration"), ("harbours", "dredging", "sediment"),
    ]
)


@pytest.mark.parametrize(
    ("src", "out", "fault"),
    [
        (TALK, "", "empty"),
        (TALK, "Here is the edited passage: " + EDITED, "preamble"),
        (TALK, "Espresso needs the right extraction time, says a barista from Trieste.", "shorter"),
        (TALK, EDITED + "\n\n" + EDITED + "\n\n" + EDITED, "longer"),
        (TALK, EDITED.replace("15 percent", "45 percent"), "figure"),
        (TALK, EDITED.replace("2014", "1998"), "figure"),
        # Made of the source's digits across two of its figures (2014, 3, 15).
        (TALK, EDITED.replace("15 percent", "31 percent"), "figure"),
        (TALK, EDITED.removesuffix(" by almost 15 percent."), "mid-sentence"),
        (TALK, EDITED + " See [the study](https://invented.example/study).", "link"),
        (LONG, "\n\n".join(LONG.split("\n\n")[:5]), "missing"),
        (LONG, "\n\n".join(LONG.split("\n\n")[:2] + LONG.split("\n\n")[5:]), "missing"),
        (LONG, "\n".join(f"- {p}" for p in LONG.split("\n\n")), "list"),
    ],
)
def test_a_bad_edit_is_refused(src, out, fault):
    assert fault in editorial_fault(src, out)


def test_a_translation_is_refused():
    french = (
        "La plupart des gens se trompent sur l'extraction de l'espresso. Quand on pousse de l'eau chaude à "
        "travers le café moulu, les acides sortent les premiers, puis les sucres, puis les composés amers. "
        "Si on s'arrête trop tôt, le café est acide.\n\nEn 2014, je travaillais dans un petit bar de Trieste. "
        "Le patron, Marco, jetait les 3 premiers cafés tous les matins. Il préparait le moulin, car les "
        "meules étaient froides et la dose variait de presque 15 pour cent."
    )
    assert editorial_fault(TALK, french) is not None


def test_invented_prose_of_the_right_length_is_refused():
    invented = (
        "Specialty roasters worldwide increasingly recommend lighter profiles, citing laboratory measurements "
        "published by university chemists. Customers appreciate floral aromatics, while competition judges "
        "reward transparency, balance and persistent sweetness. Experienced trainers therefore calibrate "
        "refractometers weekly, documenting every adjustment inside shared notebooks. Importers negotiate "
        "directly with Ethiopian cooperatives, guaranteeing premium prices and traceable harvests."
    )
    assert editorial_fault(f"{BODY}\n\n{MORE}", invented) is not None


def test_links_and_footnotes_must_survive():
    src = f"{BODY} He wrote [a book](https://example.com/book) about it.[^fn1]"
    out = EDITED.split("\n\n")[0]
    assert editorial_fault(src, out) == "lost a link or a footnote"
    kept = f"{out} He wrote [a book](https://example.com/book) about it.[^fn1]"
    assert editorial_fault(src, kept) is None


def test_figures_may_change_their_separators():
    src = BODY + " It costs 1 500 euros and 2,300 dollars in 2020."
    out = EDITED.split("\n\n")[0] + " It costs 1,500 euros and 2300 dollars in 2020."
    assert editorial_fault(src, out) is None


# What follows comes from real transcripts edited by real models.
def test_a_figure_said_in_words_may_be_written_in_digits():
    src = BODY + " He was fifteen, in nineteen forty-five, and it sold fifteen million copies."
    edited = EDITED.split("\n\n")[0]
    for tail in (" He was 15, in 1945, and it sold 15 million copies.",
                 " He was 15, in 1945, and it sold 15,000,000 copies."):
        assert editorial_fault(src, edited + tail) is None
    for wrong in ("50", "1954", "15,000"):
        assert editorial_fault(src, f"{edited} He was {wrong}.") == f"figure not in the source: {wrong}"


def test_french_figures_are_read_in_french():
    src = (
        "Alors euh, en mille neuf cent quarante-cinq, mon grand-père avait quatre-vingt-douze "
        "francs en poche, voilà, et il est parti à pied avec ses deux frères vers la mer."
    )
    out = (
        "En 1945, mon grand-père avait 92 francs en poche, et il est parti à pied avec ses deux "
        "frères vers la mer."
    )
    assert editorial_fault(src, out) is None
    assert editorial_fault(src, out.replace("92", "82")) == "figure not in the source: 82"


def test_a_passage_cut_mid_sentence_may_end_where_it_was_cut():
    src = BODY + " And my first book,"
    edited = EDITED.split("\n\n")[0]
    assert editorial_fault(src, f"{edited} And my first book,") is None
    assert editorial_fault(src, f"{edited} And my") == "stops mid-sentence"


@pytest.mark.parametrize("opening", ["Here's a bunch of advice.", "So, here's a bunch of advice."])
def test_the_speakers_own_here_is_isnt_a_preamble(opening):
    edited = EDITED.split("\n\n")[0]
    assert editorial_fault(f"{opening} {BODY}", f"Here is a bunch of advice. {edited}") is None
    for preamble in ("Here is the edited passage.", "Here's the edited passage."):
        assert editorial_fault(f"{opening} {BODY}", f"{preamble} {edited}") == "opens with a preamble"


QUESTION = "was travel a particularly common pastime for Romans, or did only the rich go?"


@pytest.mark.parametrize("aside", [
    f"(student speak - so like {QUESTION})", f"(a student speaks: {QUESTION})", f"[Student: {QUESTION}]",
])
def test_a_turn_quoted_in_an_aside_may_take_its_label(aside):
    edited = EDITED.split("\n\n")[0]
    question = "Was travel a particularly common pastime for Romans, or did only the rich go?"
    out = f"{edited}\n\n**Student:** {question}"
    assert editorial_fault(f"{BODY} {aside}", out) is None
    assert editorial_fault(f"{BODY} {aside}", out.replace("Student", "Marco")) == "speaker not in the source"


def test_a_label_never_lands_on_the_main_speakers_words():
    """"(student speak)" alone says a student spoke, not what: the answer after
    it is the lecturer's."""
    src = f"{BODY} Any questions? (student speak) Wisdom is a good, and it's always good."
    edited = EDITED.split("\n\n")[0]
    out = f"{edited} Any questions?\n\n**Student:** Wisdom is a good, and it's always good."
    assert editorial_fault(src, out) == "speaker not in the source"
    quoted = src.replace("(student speak)", "(student speak - what about joy?)")
    assert editorial_fault(quoted, out) == "speaker not in the source"


DIALOGUE = f"**Ana:** {BODY}\n\n**Marco:** {MORE}\n\n**Ana:** Right."


def test_an_interview_keeps_its_speakers():
    first, second = EDITED.split("\n\n")
    assert editorial_fault(DIALOGUE, f"**Ana:** {first}\n\n**Marco:** {second}") is None
    assert editorial_fault(DIALOGUE, f"**Ana:** {first}\n\n{second}") == "lost a speaker"
    assert editorial_fault(DIALOGUE, f"**Ana:** {first}\n\n**Luca:** {second}") == "speaker not in the source"


def test_a_marked_paragraph_may_go_and_an_unmarked_one_may_not():
    ad = " ".join(LONG.split("\n\n")[2:4])
    src = "\n\n".join([LONG.split("\n\n")[0], ad, LONG.split("\n\n")[5]])
    out = "\n\n".join([LONG.split("\n\n")[0], LONG.split("\n\n")[5]])
    assert editorial_fault(src, out) is not None
    assert editorial_fault(src, out, cuts=[ad]) is None


# --- The plan ----------------------------------------------------------------
def _pair() -> list[CompiledChapter]:
    return [_chapter(), _chapter(BODY + " The grinder is a Mahlkonik, or mal conic.", title="Grinders")]


def test_a_single_short_chapter_needs_no_plan(monkeypatch):
    calls = _answers(monkeypatch)
    assert plan_edition([_chapter()]) == EditionPlan()
    assert calls == []


def test_the_plan_is_read_by_id(monkeypatch):
    calls = _answers(monkeypatch, plan={
        "order": ["C2", "C1"],
        "names": [{"name": "Mahlkönig", "heard_as": ["mal conic", "never said"]}, {"name": "Marco"}],
        "cut": ["C1.P4-C1.P5"],
    })
    plan = plan_edition(_pair())
    assert plan.order == (1, 0)
    assert plan.cuts == {0: frozenset({3, 4})}
    assert plan.names_sheet() == "- Mahlkönig (heard as: mal conic)\n- Marco"
    assert "C1.P4: This video is sponsored" in calls[0][1]


def test_the_plan_marks_paragraphs(monkeypatch):
    _answers(monkeypatch, plan={"cut": ["C1.P1", "C1.P5"]})
    assert plan_edition(_pair()).cuts == {0: frozenset({0, 4})}


@pytest.mark.parametrize("order", [["C1"], ["C1", "C1"], ["C1", "C2", "C3"], "C2,C1", [2, 1], None])
def test_an_order_that_is_not_the_whole_book_is_ignored(monkeypatch, order):
    _answers(monkeypatch, plan={"order": order, "cut": []})
    assert plan_edition(_pair()).order == ()


def test_invented_names_and_ids_are_dropped(monkeypatch):
    _answers(monkeypatch, plan={
        "names": [{"name": "Giovanni Illy"}, {"name": "Trieste", "heard_as": "no"}, "Marco", {"name": 3}],
        "cut": ["C1.P99", "C9.P1", "C1", "P1", 4, "C1.P5"],
    })
    plan = plan_edition(_pair())
    assert plan.names_sheet() == "- Trieste"
    assert plan.cuts == {0: frozenset({4})}


def test_a_plan_that_marks_most_of_a_chapter_is_not_followed(monkeypatch):
    _answers(monkeypatch, plan={"cut": ["C1.P1-P5", "C2.P1"]})
    assert plan_edition(_pair()).cuts == {}


def test_an_article_is_never_marked(monkeypatch):
    _answers(monkeypatch, plan={"cut": ["C2.P2"]})
    assert plan_edition([_chapter(), _chapter(kind="blog")]).cuts == {}


@pytest.mark.parametrize("answer", [LLMError("down"), "I can't do that.", "{broken", "[]"])
def test_a_failed_plan_is_empty_and_tried_again_next_time(monkeypatch, answer):
    _answers(monkeypatch, plan=answer)
    assert plan_edition(_pair()) == EditionPlan()
    assert _cached_rows() == 0


def test_the_plan_is_cached(monkeypatch):
    calls = _answers(monkeypatch, plan={"order": ["C2", "C1"]})
    assert plan_edition(_pair()) == plan_edition(_pair())
    assert len(calls) == 1


def test_the_plan_reads_a_bounded_digest(monkeypatch):
    calls = _answers(monkeypatch)
    long = "\n\n".join(f"Paragraph {i} " + "word " * 120 for i in range(800))
    plan_edition([_chapter(long), _chapter(long)])
    digest = calls[0][1]
    assert len(digest.split()) < 1.5 * editorial._DIGEST_WORDS
    assert "C1.P1:" in digest and "C2.P800:" in digest  # where intros and outros are


def test_sources_move_as_a_whole():
    # Two videos of one playlist (source 0) around an article (source 1).
    assert reading_order(EditionPlan(order=(2, 1, 0)), [0, 0, 1]) == [2, 0, 1]
    assert reading_order(EditionPlan(), [0, 0, 1]) == [0, 1, 2]


# --- The passages ------------------------------------------------------------
def test_speech_becomes_prose(monkeypatch):
    calls = _answers(monkeypatch, edit=lambda _: f"<passage>\n# Espresso\n\n{EDITED}\n</passage>")
    out = edit_chapter(_chapter(), frozenset({3}), "- Trieste")
    assert out.content_md == EDITED  # the echoed tag and the added title are gone
    assert out.edited
    user = calls[0][1]
    assert "- Trieste" in user
    assert "<promotion>\n- This video is sponsored by BeanBox." in user


def test_a_refused_passage_keeps_its_own_words(monkeypatch):
    _answers(monkeypatch, edit=lambda _: "A short summary about coffee.")
    out = edit_chapter(_chapter())
    assert out.content_md == TALK
    assert not out.edited


def test_a_refused_passage_still_gets_the_faithful_passes(monkeypatch):
    raw = " ".join(f"mot{i}" for i in range(60))

    def fake(system, user, **_kw):
        return "non" if "<passage>" in user else user.capitalize() + "."

    monkeypatch.setattr(cleanup, "complete", fake)
    out = edit_chapter(_chapter(raw), roles=[EDITORIAL, PUNCTUATE, COPYEDIT])
    assert out.content_md.startswith("Mot0 mot1") and out.content_md.endswith(".")
    assert not out.edited


def test_a_failed_call_keeps_the_text_and_is_not_cached(monkeypatch):
    calls = _answers(monkeypatch, edit=lambda _: LLMError("down"))
    out = edit_chapter(_chapter(), roles=[EDITORIAL, PUNCTUATE, COPYEDIT])
    assert out.content_md == TALK
    assert len(calls) == 1  # no further pass on a provider that is down
    assert _cached_rows() == 0


def test_one_bad_passage_does_not_cost_the_others(monkeypatch):
    monkeypatch.setattr(cleanup.settings, "llm_chunk_words", 90)
    _answers(monkeypatch, edit=lambda p: "Nope." if "Trieste" in p else p.replace("So, uh, today", "Today"))
    out = edit_chapter(_chapter("\n\n".join([BODY, MORE])))
    assert out.content_md.startswith("Today I want") and MORE in out.content_md
    assert out.edited


def test_passages_see_what_surrounds_them(monkeypatch):
    monkeypatch.setattr(cleanup.settings, "llm_chunk_words", 90)
    calls = _answers(monkeypatch)
    edit_chapter(_chapter("\n\n".join([BODY, MORE])))
    first, second = sorted((user for _, user in calls), key=lambda u: "<before>" in u)
    assert "<before>" not in first and "back in 2014" in first.split("<after>")[1]
    assert "something sour." in second.split("<passage>")[0] and "<after>" not in second


def _edit_first(monkeypatch, answer):
    """BODY then MORE as two passages; `answer` edits the first of them."""
    monkeypatch.setattr(cleanup.settings, "llm_chunk_words", 90)
    _answers(monkeypatch, edit=lambda p: p if "Trieste" in p else answer(p))
    return edit_chapter(_chapter("\n\n".join([BODY, MORE]))).content_md


def test_an_answer_that_runs_on_into_the_next_passage_is_trimmed(monkeypatch):
    first = EDITED.split("\n\n")[0]
    echo = " ".join(MORE.split()[:40])
    assert _edit_first(monkeypatch, lambda _: f"{first}\n\n{echo}") == f"{first}\n\n{MORE}"


def test_an_answer_that_repeats_the_passage_before_is_trimmed(monkeypatch):
    monkeypatch.setattr(cleanup.settings, "llm_chunk_words", 90)
    tail = " ".join(BODY.split()[-20:])
    _answers(monkeypatch, edit=lambda p: f"{tail}\n\n{p}" if "Trieste" in p else p)
    assert edit_chapter(_chapter("\n\n".join([BODY, MORE]))).content_md == f"{BODY}\n\n{MORE}"


def test_words_the_passage_says_itself_are_no_echo(monkeypatch):
    refrain = "And that is why you never touch the grinder before noon."
    monkeypatch.setattr(cleanup.settings, "llm_chunk_words", 90)
    _answers(monkeypatch, edit=lambda p: p)
    text = f"{BODY} {refrain}\n\n{refrain} {MORE}"
    assert edit_chapter(_chapter(text)).content_md == text


def test_a_section_of_pure_promotion_goes_with_its_title(monkeypatch):
    text = f"## Extraction\n\n{BODY}\n\n## Our sponsor\n\n{SPONSOR}\n\n## Trieste\n\n{MORE}"
    _answers(monkeypatch, edit=lambda p: NOTHING_LEFT if "BeanBox" in p else p)
    out = edit_chapter(_chapter(text))
    assert out.content_md == f"## Extraction\n\n{BODY}\n\n## Trieste\n\n{MORE}"


def test_real_content_is_never_dropped_as_nothing(monkeypatch):
    _answers(monkeypatch, edit=lambda _: NOTHING_LEFT)
    assert edit_chapter(_chapter(MORE)).content_md == MORE


def test_a_chapter_that_is_all_promotion_is_kept(monkeypatch):
    _answers(monkeypatch, edit=lambda _: NOTHING_LEFT)
    out = edit_chapter(_chapter(SPONSOR))
    assert out.content_md == SPONSOR and not out.edited


def test_an_edited_chapter_is_cached_for_the_same_plan_only(monkeypatch):
    calls = _answers(monkeypatch, edit=lambda _: EDITED)
    first = edit_chapter(_chapter(), frozenset({3}), "- Trieste")
    assert edit_chapter(_chapter(), frozenset({3}), "- Trieste") == first
    assert len(calls) == 1
    edit_chapter(_chapter(), frozenset({3}), "- Marco")
    assert len(calls) == 2


def test_sections_come_after_the_edit(monkeypatch):
    monkeypatch.setattr(
        cleanup, "complete",
        lambda _s, user, **_k: EDITED if "<passage>" in user else f"## Coffee\n\n{user}",
    )
    out = edit_chapter(_chapter(), roles=[EDITORIAL, SECTIONS])
    assert out.content_md == f"## Coffee\n\n{EDITED}"


# --- The edition -------------------------------------------------------------
def test_without_the_role_nothing_is_called(monkeypatch):
    calls = _answers(monkeypatch)
    chapters = _pair()
    assert edit_edition(chapters, [PUNCTUATE]) is chapters
    assert calls == []


def test_prose_is_edited_even_when_the_plan_fails(monkeypatch):
    _answers(monkeypatch, plan=LLMError("down"), edit=lambda p: EDITED if "BeanBox" in p else p)
    out = edit_edition(_pair(), [EDITORIAL], sources=[0, 1])
    assert [c.title for c in out] == ["Espresso", "Grinders"]
    assert out[0].content_md == EDITED


def test_the_order_is_the_plans_only_when_the_visitor_left_it_open(monkeypatch):
    _answers(monkeypatch, plan={"order": ["C2", "C1"]})
    assert [c.title for c in edit_edition(_pair(), [EDITORIAL], sources=[0, 1])] == ["Grinders", "Espresso"]
    assert [c.title for c in edit_edition(_pair(), [EDITORIAL])] == ["Espresso", "Grinders"]


def test_an_article_keeps_its_wording(monkeypatch):
    _answers(monkeypatch, edit=lambda _: EDITED)
    article = _chapter(kind="blog", title="Article")
    out = edit_edition([_chapter(), article], [EDITORIAL])
    assert out[1] == article


def test_a_crash_in_one_chapter_keeps_it(monkeypatch):
    _answers(monkeypatch)
    with patch.object(editorial, "edit_chapter", side_effect=RuntimeError("boom")):
        assert edit_edition(_pair(), [EDITORIAL]) == _pair()


def test_a_stop_keeps_every_chapter(monkeypatch):
    _answers(monkeypatch)
    edited = _chapter(EDITED)
    with patch.object(editorial, "edit_chapter", side_effect=[edited, CompileStopped()]):
        assert edit_edition(_pair(), [EDITORIAL]) == [edited, _pair()[1]]


def test_the_book_says_which_chapters_were_edited():
    from datetime import datetime, timezone

    book = CompiledBook(
        title="B", generated_at=datetime.now(timezone.utc), language="en",
        chapters=[_chapter(edited=True), _chapter(title="Verbatim")],
    )
    assert book.to_markdown().count("*Edited from speech*") == 1


# --- The compile -------------------------------------------------------------
def _item(n: int, kind: str, url: str, source: int = 0) -> DiscoveredItemResponse:
    return DiscoveredItemResponse(
        id=f"i{n}", source_index=source, item_index=n, item_type=kind, title=f"Item {n}", url=url,
    )


def test_the_compile_edits_videos_and_episodes_and_leaves_articles(monkeypatch, fake_pandoc):
    _answers(monkeypatch, edit=lambda _: EDITED)
    monkeypatch.setattr(runner, "llm_endpoint", lambda *_: Endpoint("https://llm.test", "m"))
    talk = Transcript(
        video_id="v", language="en",
        segments=[TranscriptSegment(text=t, start_s=float(i), duration_s=1.0) for i, t in enumerate(TALK.split("\n\n"))],
    )
    article = Article(url="https://b.example/a", title="Item 2", content_html=f"<p>{BODY}</p>")
    job_id = confirmed_job(
        _item(0, "youtube", "https://www.youtube.com/watch?v=vid0xyz1234"),
        _item(1, "podcast", "https://cdn.example/ep.mp3"),
        _item(2, "blog", "https://b.example/a"),
        roles=[EDITORIAL],
    )
    states = []
    real = runner.set_item_compile_state
    monkeypatch.setattr(
        runner, "set_item_compile_state",
        lambda job, item, state, note=None: (states.append((item, state, note)), real(job, item, state, note)),
    )
    with (
        patch("app.jobs.chapters.youtube.load_transcript", return_value=talk),
        patch("app.jobs.chapters.load_episode_transcript", return_value=talk),
        patch("app.jobs.chapters.scrape_article", return_value=article),
    ):
        runner.run_compilation(job_id)

    assert repository.get_job(job_id).status == "completed"
    md = output_file(job_id, "md").read_text(encoding="utf-8")
    assert md.count("Most people get espresso extraction wrong.") == 2
    assert md.count("So, uh, today I want to talk") == 1  # the article, as written
    assert ("i0", "pending", None) in states and ("i0", "compiling", "Editing the prose") in states
    assert [i.compile_state for i in repository.get_selected_items(job_id)] == ["done"] * 3
