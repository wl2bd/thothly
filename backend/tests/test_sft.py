"""Monid's free YouTube tools: half the price of a video, and its backup."""

from unittest.mock import patch

import pytest

from app.core import gateway
from app.core.gateway import GatewayError, GatewayResponse
from app.sources import transcript_cache
from app.sources.models import Transcript, TranscriptSegment
from app.sources.youtube import YouTubeUnavailable, fetch_video_meta, load_transcript, scrapecreators, sft

VID = "jNQXAC9IVRw"
# Shapes of real answers (2026-12-16).
FREE = {
    "videoId": VID, "language": "en", "text": "here we are in front of the elephants",
    "segments": [
        {"startMs": 1200, "durationMs": 2160, "text": "here we are"},
        {"startMs": 5318, "durationMs": 2656, "text": " "},
        {"startMs": 7974, "durationMs": 4642, "text": "in front of the elephants"},
    ],
}
VIDEO = {"id": VID, "title": "Me at the zoo", "durationSeconds": 19, "channel": {"id": "UC4Q", "name": "jawed"}}
DETAIL = {
    "id": VID, "title": "Me at the zoo", "durationMs": 19000,
    "channel": {"title": "jawed", "url": "https://www.youtube.com/@jawed"},
    "chapters": [{"title": "Intro", "startSeconds": 0}, {"title": "Trunks", "startSeconds": 5}],
    "captionTracks": [{"languageCode": "en"}, {"languageCode": "de"}],
    "audioTracks": [{"id": "en-US.4", "audioIsDefault": True}],
}
PAID = {"transcript": [{"text": "bought", "startMs": "0", "endMs": "1000"}]}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(sft, "_paused_until", 0.0)
    sft._recent.clear()


@pytest.fixture
def free(monkeypatch):
    """Monid configured, answering both free endpoints. Change `.answers`."""
    monkeypatch.setattr(gateway.settings, "monid_api_key", "m")
    answers = {"/free/youtube/transcript": (200, FREE), "/free/youtube/video": (200, VIDEO)}

    def call(provider, endpoint, params, body, timeout):
        status, data = answers[endpoint]
        return GatewayResponse(status, data, "monid")

    with patch.object(gateway, "_call_monid", side_effect=call) as mock:
        mock.answers = answers
        yield mock


@pytest.fixture
def paid(monkeypatch):
    """treg configured: ScrapeCreators answers, and the endpoints it billed."""
    monkeypatch.setattr(gateway.settings, "treg_token", "t")
    bought = []

    def call(endpoint, params, body, timeout):
        bought.append(endpoint.split(".")[-1])
        return GatewayResponse(200, DETAIL if endpoint.endswith("detail") else PAID, "treg")

    monkeypatch.setattr(gateway, "_call_treg", call)
    return bought


def test_the_free_text_replaces_the_second_paid_call_and_nothing_else_changes(free, paid):
    t = load_transcript(VID)
    assert paid == ["detail"]
    assert free.call_args.args[3] == {"video": VID, "language": "en"}
    assert [(s.text, s.start_s, s.duration_s) for s in t.segments] == [
        ("here we are", 1.2, 2.16), ("in front of the elephants", 7.974, 4.642),
    ]
    # Chapters and the language choice still come from the paid detail.
    assert [(c.title, c.start_s, c.end_s) for c in t.chapters] == [("Intro", 0, 5), ("Trunks", 5, 19)]
    assert [o.language for o in t.tracks] == ["en", "de"]
    assert t.uploader == "jawed"


def test_a_full_transcript_is_fetched_once(free, paid):
    load_transcript(VID)
    load_transcript(VID)
    assert paid == ["detail"] and free.call_count == 1
    assert transcript_cache.get(VID) is not None


def test_the_language_chosen_at_review_is_the_one_asked_for(free, paid):
    free.answers["/free/youtube/transcript"] = (200, {**FREE, "language": "de"})
    assert load_transcript(VID, "de").language == "de"
    assert free.call_args.args[3]["language"] == "de"


@pytest.mark.parametrize("answer", [
    (404, {"error": {"code": "not_found"}}),
    (429, None),
    (503, None),
    (200, {**FREE, "segments": []}),
    (200, {**FREE, "language": "fr"}),  # not the track asked for
    (200, None),
])
def test_the_text_is_bought_when_the_free_one_wont_do(free, paid, answer):
    free.answers["/free/youtube/transcript"] = answer
    t = load_transcript(VID)
    assert [s.text for s in t.segments] == ["bought"]
    assert paid == ["detail", "v1-youtube-video-transcript"]
    assert t.chapters


def test_two_tracks_of_one_language_are_not_left_to_chance():
    with patch.object(sft, "available", return_value=True), patch.object(sft, "_call") as call:
        assert sft.free_segments(VID, "en-GB", ["en-GB", "en"]) is None
        call.assert_not_called()


def test_a_rate_limit_pauses_the_free_route(free, paid, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(sft.time, "monotonic", lambda: clock[0])
    free.answers["/free/youtube/transcript"] = (429, None)
    assert sft.free_segments("video-one-1", "en", ["en"]) is None
    assert sft.free_segments("video-two-2", "en", ["en"]) is None
    assert free.call_count == 1
    clock[0] += 901
    sft.free_segments("video-two-2", "en", ["en"])
    assert free.call_count == 2


def test_a_long_playlist_stops_waiting_on_the_free_route(free):
    read = [sft.free_segments(f"video-{i:05}", "en", ["en"]) for i in range(12)]
    assert sum(r is not None for r in read) == sft._CALLS_PER_WINDOW


@pytest.mark.parametrize("off", ["key", "setting"])
def test_off_without_a_monid_key_or_by_setting(free, paid, monkeypatch, off):
    if off == "key":
        monkeypatch.setattr(gateway.settings, "monid_api_key", None)
    else:
        monkeypatch.setattr(gateway.settings, "youtube_free_transcripts", False)
    assert [s.text for s in load_transcript(VID).segments] == ["bought"]
    free.assert_not_called()


# --- The main backend refuses ---------------------------------------------------

def _refuse(*_args):
    raise YouTubeUnavailable("HTTP 429")


def test_a_refused_video_is_read_free_but_not_kept_for_good(free):
    with patch("app.sources.youtube.ytdlp.fetch_transcript", side_effect=_refuse):
        t = load_transcript(VID)
    assert [s.text for s in t.segments] == ["here we are", "in front of the elephants"]
    assert (t.language, t.chapters, t.tracks) == ("en", [], [])
    assert (t.uploader, t.channel_url) == ("jawed", "https://www.youtube.com/channel/UC4Q")
    assert t.video_id == f"{VID}~free"  # its AI polish is cached apart
    # YouTube answers again: the full transcript takes over.
    full = Transcript(video_id=VID, language="en", segments=[TranscriptSegment(text="full", start_s=0, duration_s=1)])
    with patch("app.sources.youtube.ytdlp.fetch_transcript", return_value=full):
        assert load_transcript(VID).full_text == "full"


def test_the_backup_answer_is_reused_while_youtube_still_refuses(free):
    with patch("app.sources.youtube.ytdlp.fetch_transcript", side_effect=_refuse):
        load_transcript(VID)
        load_transcript(VID)
    assert free.call_count == 2  # one transcript, one video: then the gateway cache


def test_a_refusal_the_backup_cannot_cover_stays_a_refusal(free):
    # sft's 404 can mean "no captions" or "can't see this video": not proof of
    # a video without subtitles.
    free.answers["/free/youtube/transcript"] = (404, {"error": {}})
    with patch("app.sources.youtube.ytdlp.fetch_transcript", side_effect=_refuse), \
         pytest.raises(YouTubeUnavailable):
        load_transcript(VID)


def test_no_subtitles_is_an_answer_not_a_refusal(free):
    with patch("app.sources.youtube.ytdlp.fetch_transcript", return_value=None):
        assert load_transcript(VID) is None
    free.assert_not_called()


def test_video_details_come_from_the_backup_when_refused(free):
    with patch("app.sources.youtube.ytdlp.fetch_video_meta", side_effect=_refuse):
        meta = fetch_video_meta(f"https://youtu.be/{VID}")
        assert (meta.id, meta.title, meta.duration_s) == (VID, "Me at the zoo", 19)
        free.answers["/free/youtube/video"] = (404, {"error": {}})
        with pytest.raises(YouTubeUnavailable):
            fetch_video_meta("https://youtu.be/aaaaaaaaaaa")


def test_scrapecreators_out_of_balance_falls_back_to_the_free_read(free, monkeypatch):
    monkeypatch.setattr(gateway.settings, "treg_token", "t")
    with patch.object(scrapecreators, "_call", side_effect=YouTubeUnavailable("402")):
        assert load_transcript(VID).video_id.endswith("~free")


def test_gateway_error_never_escapes(free):
    free.side_effect = GatewayError("down")
    assert sft.fetch_transcript(VID) is None
