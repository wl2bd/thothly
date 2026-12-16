from unittest.mock import patch

import pytest

import app.sources.podcast as podcast
from app.jobs.models import DiscoveredItemResponse
from app.sources import transcript_cache
from app.sources.models import DiscoveredItem, SourceSpec
from app.pipeline.transcribe import STTResult, STTSegment
from app.sources.discovery import detect_kind, discover_source
from app.sources.podcast import load_episode_transcript

AUDIO_URL = "https://cdn.example/show/ep1.mp3"


def _episode(**fields) -> DiscoveredItem:
    return DiscoveredItem(
        **{"title": "Ep 1", "url": AUDIO_URL, "item_type": "podcast",
           "source_index": 0, "item_index": 0, **fields}
    )


@pytest.fixture
def db(monkeypatch):
    """An STT endpoint configured (Voxtral via Mistral, say)."""
    monkeypatch.setattr(podcast.settings, "stt_base_url", "https://api.mistral.ai/v1")
    monkeypatch.setattr(podcast.settings, "stt_model", "voxtral-mini-latest")


@pytest.fixture(autouse=True)
def no_live_exa(monkeypatch):
    """Discovery now looks up published transcripts; never hit Exa from tests."""
    monkeypatch.setattr(podcast.exa_podcast, "available", lambda: False)


# ── discovery ─────────────────────────────────────────────────────────────────

def test_detect_kind_audio_url_is_podcast():
    assert detect_kind(AUDIO_URL) == "podcast"
    assert detect_kind("https://example.com/article") == "blog"


def test_discover_podcast_uses_title_hint():
    name, items = discover_source(SourceSpec(url=AUDIO_URL, kind="podcast", title="Ep 1: Origins"), 0)

    assert name == "Ep 1: Origins"
    assert len(items) == 1
    assert items[0].item_type == "podcast"
    assert items[0].url == AUDIO_URL
    assert items[0].title == "Ep 1: Origins"


def test_discover_podcast_falls_back_to_url_slug():
    _, items = discover_source(SourceSpec(url=AUDIO_URL, kind="podcast"), 0)
    assert items[0].title == "Ep1"  # derived from the .mp3 slug


def test_discover_podcast_carries_duration_for_cost_estimate():
    # The episode length (from the search result) must reach the discovered item,
    # or the review screen's transcription cost estimate reads as $0.
    _, items = discover_source(SourceSpec(url=AUDIO_URL, kind="podcast", duration_s=1470), 0)
    assert items[0].estimated_duration_s == 1470


def test_discover_picked_episode_carries_its_published_transcript(db):
    from app.jobs.preview import build_item_preview
    from app.sources.models import Transcript, TranscriptSegment

    found = Transcript(video_id=AUDIO_URL, language="en", segments=[
        TranscriptSegment(text="Hello there, and welcome to the show.", start_s=0, duration_s=3, speaker="Ann"),
    ])
    with patch.object(podcast.exa_podcast, "available", return_value=True),          patch.object(podcast.exa_podcast, "find_transcript", return_value=found) as find:
        _, items = discover_source(SourceSpec(url=AUDIO_URL, kind="podcast", title="Ep 1: Origins", duration_s=60), 0)
        # the compile reuses the cached hit instead of paying again
        assert load_episode_transcript(items[0]).segments[0].speaker == "Ann"
    find.assert_called_once()
    item = items[0]
    assert (item.has_transcript, item.word_count) == (True, 7)
    preview = build_item_preview(DiscoveredItemResponse(id="x", **item.model_dump()))
    assert preview.available and "welcome to the show" in preview.content_md


def test_discover_episode_without_published_transcript_stays_from_audio(db):
    with patch.object(podcast.exa_podcast, "available", return_value=True),          patch.object(podcast.exa_podcast, "find_transcript", return_value=None),          patch.object(podcast, "_transcribe_episode") as stt:
        _, items = discover_source(SourceSpec(url=AUDIO_URL, kind="podcast", title="Ep 1: Origins"), 0)
    assert items[0].has_transcript is None
    stt.assert_not_called()


# ── transcript assembly + cache ───────────────────────────────────────────────

def test_transcribe_episode_assembles_transcript(db):
    # ffmpeg is absent in CI, so _split yields the whole file as one chunk.
    def fake_download(url, workdir):
        path = workdir / "episode.mp3"
        path.write_bytes(b"audio")
        return path

    with patch.object(podcast, "_download", side_effect=fake_download), patch.object(
        podcast,
        "transcribe_file",
        return_value=STTResult(text="Hello world. This is the show.", segments=[]),
    ) as mock_tx:
        transcript = load_episode_transcript(_episode())

    assert transcript is not None
    assert transcript.video_id == AUDIO_URL
    assert transcript.full_text == "Hello world. This is the show."
    assert mock_tx.call_count == 1


def test_transcribe_episode_keeps_segments_and_speakers(db):
    """A diarized single-request result becomes timed, speaker-labelled segments."""
    def fake_download(url, workdir):
        path = workdir / "episode.mp3"
        path.write_bytes(b"audio")
        return path

    result = STTResult(
        text="Hi. Hello back.",
        segments=[
            STTSegment(text="Hi.", start=0.0, end=1.0, speaker="speaker_1"),
            STTSegment(text="Hello back.", start=1.2, end=2.5, speaker="speaker_2"),
        ],
    )
    with patch.object(podcast, "_download", side_effect=fake_download), patch.object(
        podcast, "transcribe_file", return_value=result
    ):
        transcript = load_episode_transcript(_episode())

    assert [s.speaker for s in transcript.segments] == ["speaker_1", "speaker_2"]
    assert transcript.segments[1].start_s == 1.2  # single chunk → no offset


def test_transcribe_episode_is_cached(db):
    def fake_download(url, workdir):
        path = workdir / "episode.mp3"
        path.write_bytes(b"audio")
        return path

    with patch.object(podcast, "_download", side_effect=fake_download), patch.object(
        podcast,
        "transcribe_file",
        return_value=STTResult(text="cached text", segments=[]),
    ) as mock_tx:
        first = load_episode_transcript(_episode())
        second = load_episode_transcript(_episode())  # served from the DB cache

    assert first.full_text == second.full_text == "cached text"
    assert mock_tx.call_count == 1  # transcribed once, never re-paid


def test_transcribe_episode_skips_when_unconfigured(monkeypatch):
    monkeypatch.setattr(podcast.settings, "stt_base_url", None)  # no STT endpoint

    assert load_episode_transcript(_episode()) is None


def test_transcribe_episode_skips_on_download_failure(db):
    with patch.object(podcast, "_download", return_value=None):
        assert load_episode_transcript(_episode()) is None


def test_split_without_ffmpeg_returns_whole_file(tmp_path):
    audio = tmp_path / "episode.mp3"
    audio.write_bytes(b"audio")
    with patch.object(podcast.shutil, "which", return_value=None):
        assert podcast._split(audio, 25) == [audio]


# ── download: size cap ────────────────────────────────────────────────────────

def test_download_enforces_size_cap(tmp_path, monkeypatch, web):
    import httpx

    monkeypatch.setattr(podcast.settings, "stt_max_download_mb", 1)  # 1 MB cap
    web(lambda req: httpx.Response(200, content=b"x" * (2 * 1024 * 1024)))

    assert podcast._download("https://cdn.example/show/ep.mp3", tmp_path) is None


def test_published_transcript_is_used_before_transcribing(db):
    from app.sources.models import Transcript, TranscriptSegment

    found = Transcript(video_id=AUDIO_URL, language="en",
                       segments=[TranscriptSegment(text="Hi.", start_s=0, duration_s=1, speaker="Ann")])
    with patch.object(podcast.exa_podcast, "available", return_value=True), \
         patch.object(podcast.exa_podcast, "find_transcript", return_value=found) as find, \
         patch.object(podcast, "_transcribe_episode") as stt:
        assert load_episode_transcript(_episode(title="Ep 1", estimated_duration_s=60)) is found
        # cached: a second load pays for neither
        assert load_episode_transcript(_episode(title="Ep 1", estimated_duration_s=60)).segments[0].speaker == "Ann"
    find.assert_called_once_with(AUDIO_URL, "Ep 1", 60)
    stt.assert_not_called()


def test_no_published_transcript_falls_back_to_transcribing(db):
    with patch.object(podcast.exa_podcast, "available", return_value=True), \
         patch.object(podcast.exa_podcast, "find_transcript", return_value=None), \
         patch.object(podcast, "_transcribe_episode", return_value=None) as stt:
        assert load_episode_transcript(_episode(title="Ep 1")) is None
    stt.assert_called_once()


def test_discovery_reads_the_feeds_own_transcript_before_exa(db, monkeypatch):
    from app.sources.models import Transcript, TranscriptSegment

    seen = {}

    def fake_rss(feed_url, audio_url, title):
        seen["args"] = (feed_url, audio_url, title)
        return Transcript(
            video_id=audio_url,
            language="fr",
            segments=[TranscriptSegment(text="Bonjour et bienvenue.", start_s=0, duration_s=2)],
        )

    monkeypatch.setattr(podcast.rss_transcript, "find_transcript", fake_rss)
    _, items = discover_source(SourceSpec(url=AUDIO_URL, kind="podcast", title="Ep 1", feed_url="https://feed.example/rss"), 0)
    assert seen["args"] == ("https://feed.example/rss", AUDIO_URL, "Ep 1")
    assert items[0].has_transcript
    # Cached: the compile reuses it without another lookup.
    assert transcript_cache.get(AUDIO_URL).language == "fr"


MB = 1024 * 1024


@pytest.mark.parametrize("duration_s, size, minutes, max_bytes, expected", [
    (50 * 60, 48 * MB, 55, None, None),  # fits: one request keeps the speaker ids consistent
    (70 * 60, 60 * MB, 55, None, 55 * 60),  # too long
    (9 * 60, 8 * MB, 10, 24 * MB, None),
    (60 * 60, 57 * MB, 10, 24 * MB, 10 * 60),  # 128 kbps: ten minutes is 9.5 MB, the length decides
    (30 * 60, 48 * MB, 55, 24 * MB, 810),  # too heavy: half the length, less a tenth of margin
])
def test_chunk_length_respects_both_limits(duration_s, size, minutes, max_bytes, expected):
    assert podcast._chunk_seconds(duration_s, size, minutes, max_bytes) == expected


def test_an_episode_is_split_for_the_endpoint_that_transcribes_it(db):
    from app.pipeline.providers import Endpoint

    with patch.object(podcast, "_download", side_effect=lambda url, d: d / "e.mp3"), \
         patch.object(podcast, "_split", side_effect=lambda path, *limits: [path]) as split, \
         patch.object(podcast, "transcribe_file", return_value=STTResult(text="Hello.")):
        load_episode_transcript(_episode(), Endpoint("https://openrouter.ai/api/v1", "m", "k"))
    assert split.call_args.args[1:] == (10, 24 * 1000 * 1000)


def test_a_chunk_without_timestamps_still_moves_the_next_one_along(db):
    # Its length comes from the file, which is gone once the episode is cleaned up.
    def split(path, *limits):
        chunks = [path.with_name("chunk000.mp3"), path.with_name("chunk001.mp3")]
        for chunk in chunks:
            chunk.write_bytes(b"audio")
        return chunks

    results = [STTResult(text="First part."), STTResult(text="Second.", segments=[STTSegment("Second.", 1.0, 2.0)])]
    with patch.object(podcast, "_download", side_effect=lambda url, d: d / "e.mp3"), \
         patch.object(podcast, "_split", side_effect=split), \
         patch.object(podcast, "_probe_duration", side_effect=lambda p: 600.0 if p.exists() else None), \
         patch.object(podcast, "transcribe_file", side_effect=results):
        transcript = load_episode_transcript(_episode())
    assert [s.start_s for s in transcript.segments] == [0.0, 601.0]


def test_a_chunk_refused_beside_the_others_is_tried_again_alone(tmp_path):
    # A pay-as-you-go account near its balance takes one request at a time and
    # refuses the rest (402): one refusal used to lose the whole episode.
    chunks = [tmp_path / f"chunk{i}.mp3" for i in range(3)]
    asked = []

    def transcribe(path, endpoint):
        asked.append(path)
        if path != chunks[0] and asked.count(path) == 1:
            raise podcast.TranscribeError("402")
        return STTResult(text=path.stem)

    with patch.object(podcast, "transcribe_file", side_effect=transcribe):
        assert [r.text for r in podcast._transcribe_chunks(chunks, None)] == ["chunk0", "chunk1", "chunk2"]


def test_an_endpoint_that_refuses_every_chunk_is_not_asked_again(tmp_path):
    with patch.object(podcast, "transcribe_file", side_effect=podcast.TranscribeError("down")) as ask:
        with pytest.raises(podcast.TranscribeError):
            podcast._transcribe_chunks([tmp_path / "a", tmp_path / "b"], None)
    assert ask.call_count == 2
