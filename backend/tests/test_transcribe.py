import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import app.pipeline.transcribe as transcribe
from app.pipeline.transcribe import TranscribeError, stt_available, transcribe_file


@pytest.fixture
def configured(monkeypatch):
    """An STT endpoint is configured (Voxtral via Mistral, say)."""
    monkeypatch.setattr(transcribe.settings, "stt_base_url", "https://api.mistral.ai/v1")
    monkeypatch.setattr(transcribe.settings, "stt_model", "voxtral-mini-latest")
    monkeypatch.setattr(transcribe.settings, "stt_api_key", "key")


def _audio(tmp_path):
    path = tmp_path / "chunk.mp3"
    path.write_bytes(b"ID3 fake audio bytes")
    return path


def _raw(payload: dict):
    """Mimic the SDK's raw-response wrapper: a `.text` carrying the JSON body."""
    return SimpleNamespace(text=json.dumps(payload))


def test_stt_unavailable_by_default():
    # No endpoint configured in the test env.
    assert stt_available() is False


def test_transcribe_raises_when_unconfigured(tmp_path):
    with pytest.raises(TranscribeError):
        transcribe_file(_audio(tmp_path))


def test_transcribe_returns_text(configured, tmp_path):
    fake = MagicMock()
    fake.audio.transcriptions.with_raw_response.create.return_value = _raw(
        {"text": "  hello world  "}
    )

    with patch.object(transcribe, "openai_client", return_value=fake):
        result = transcribe_file(_audio(tmp_path))

    assert result.text == "hello world"
    # The model comes from settings.
    _, kwargs = fake.audio.transcriptions.with_raw_response.create.call_args
    assert kwargs["model"] == "voxtral-mini-latest"


def test_transcribe_parses_diarized_segments(configured, tmp_path):
    fake = MagicMock()
    fake.audio.transcriptions.with_raw_response.create.return_value = _raw(
        {
            "text": "Hi there. Welcome.",
            "segments": [
                {"text": "Hi there.", "start": 0.0, "end": 1.5, "speaker_id": "speaker_1"},
                {"text": "Welcome.", "start": 1.6, "end": 2.4, "speaker_id": "speaker_2"},
            ],
        }
    )

    with patch.object(transcribe, "openai_client", return_value=fake):
        result = transcribe_file(_audio(tmp_path))

    assert [s.speaker for s in result.segments] == ["speaker_1", "speaker_2"]
    assert result.segments[0].start == 0.0 and result.segments[0].end == 1.5
    # Diarization + segment timestamps were requested.
    _, kwargs = fake.audio.transcriptions.with_raw_response.create.call_args
    assert kwargs["extra_body"] == {"diarize": True}
    assert kwargs["timestamp_granularities"] == ["segment"]


def test_transcribe_falls_back_when_diarize_unsupported(configured, tmp_path):
    """A provider that 400s on the extras is retried plainly, not skipped."""

    class BadRequest(Exception):
        status_code = 400

    fake = MagicMock()
    create = fake.audio.transcriptions.with_raw_response.create
    create.side_effect = [BadRequest("unknown param: diarize"), _raw({"text": "plain text"})]

    with patch.object(transcribe, "openai_client", return_value=fake):
        result = transcribe_file(_audio(tmp_path))

    assert result.text == "plain text"
    assert result.segments == []
    assert create.call_count == 2  # rich attempt 4xx'd, plain attempt succeeded


def test_transcribe_omits_language_when_none(configured, tmp_path):
    fake = MagicMock()
    fake.audio.transcriptions.with_raw_response.create.return_value = _raw({"text": "x"})

    with patch.object(transcribe, "openai_client", return_value=fake):
        transcribe_file(_audio(tmp_path))

    _, kwargs = fake.audio.transcriptions.with_raw_response.create.call_args
    assert "language" not in kwargs


def test_transcribe_retries_then_raises(configured, tmp_path, monkeypatch):
    monkeypatch.setattr("app.pipeline.providers.time.sleep", lambda _: None)  # no real backoff
    fake = MagicMock()
    fake.audio.transcriptions.with_raw_response.create.side_effect = RuntimeError("503")

    with patch.object(transcribe, "openai_client", return_value=fake):
        with pytest.raises(TranscribeError):
            transcribe_file(_audio(tmp_path))

    # 3 retries on the (diarized) attempt before giving up; the plain fallback is
    # only tried after a 4xx, not a transient error.
    assert fake.audio.transcriptions.with_raw_response.create.call_count == 3


# ── ElevenLabs Scribe: not OpenAI-compatible, its own small adapter ──────────

ELEVENLABS = transcribe.Endpoint("https://api.elevenlabs.io/v1", "scribe_v2", "xi-key")


def _http(status: int, payload: dict | None = None):
    return SimpleNamespace(status_code=status, text=json.dumps(payload or {}))


def test_elevenlabs_posts_its_own_request(tmp_path):
    words = {"text": "Hi.", "words": [{"text": "Hi.", "start": 0.0, "end": 0.4, "type": "word"}]}
    with patch.object(transcribe.httpx, "post", return_value=_http(200, words)) as post, \
         patch.object(transcribe, "openai_client") as openai_client:
        result = transcribe_file(_audio(tmp_path), endpoint=ELEVENLABS)

    openai_client.assert_not_called()
    assert result.text == "Hi."
    args, kwargs = post.call_args
    assert args[0] == "https://api.elevenlabs.io/v1/speech-to-text"
    assert kwargs["headers"] == {"xi-api-key": "xi-key"}
    assert kwargs["data"] == {"model_id": "scribe_v2", "diarize": "true"}
    assert "file" in kwargs["files"]


def test_elevenlabs_words_become_speaker_and_sentence_segments(tmp_path):
    payload = {
        "text": "Hello there. How are you? Fine.",
        "words": [
            {"text": "Hello", "start": 0.0, "end": 0.4, "type": "word", "speaker_id": "speaker_0"},
            {"text": " ", "start": 0.4, "end": 0.5, "type": "spacing", "speaker_id": "speaker_0"},
            {"text": "there.", "start": 0.5, "end": 0.9, "type": "word", "speaker_id": "speaker_0"},
            {"text": " ", "start": 0.9, "end": 1.0, "type": "spacing", "speaker_id": "speaker_0"},
            {"text": "(laughs)", "start": 1.0, "end": 1.2, "type": "audio_event", "speaker_id": "speaker_0"},
            {"text": "How", "start": 1.2, "end": 1.4, "type": "word", "speaker_id": "speaker_0"},
            {"text": " ", "start": 1.4, "end": 1.5, "type": "spacing", "speaker_id": "speaker_0"},
            {"text": "are", "start": 1.5, "end": 1.6, "type": "word", "speaker_id": "speaker_0"},
            {"text": " ", "start": 1.6, "end": 1.7, "type": "spacing", "speaker_id": "speaker_0"},
            {"text": "you?", "start": 1.7, "end": 2.0, "type": "word", "speaker_id": "speaker_0"},
            {"text": "Fine.", "start": 2.2, "end": 2.6, "type": "word", "speaker_id": "speaker_1"},
        ],
    }
    with patch.object(transcribe.httpx, "post", return_value=_http(200, payload)):
        result = transcribe_file(_audio(tmp_path), endpoint=ELEVENLABS)

    assert [(s.text, s.speaker) for s in result.segments] == [
        ("Hello there.", "speaker_0"),
        ("How are you?", "speaker_0"),
        ("Fine.", "speaker_1"),
    ]
    assert (result.segments[1].start, result.segments[1].end) == (1.2, 2.0)


def test_elevenlabs_retries_plainly_when_diarize_is_refused(tmp_path):
    responses = [_http(422, {"detail": "bad"}), _http(200, {"text": "plain"})]
    with patch.object(transcribe.httpx, "post", side_effect=responses) as post:
        result = transcribe_file(_audio(tmp_path), endpoint=ELEVENLABS)

    assert result.text == "plain"
    assert "diarize" not in post.call_args.kwargs["data"]


def test_elevenlabs_key_check_lists_the_scribe_models():
    with patch.object(transcribe.httpx, "get", return_value=_http(200, [])) as get:
        assert transcribe.elevenlabs_models(ELEVENLABS) == ["scribe_v2", "scribe_v1"]
    assert get.call_args.kwargs["headers"] == {"xi-api-key": "xi-key"}


def test_elevenlabs_key_check_accepts_a_key_scoped_to_transcription():
    # A restricted key may lack the models permission yet transcribe fine.
    scoped = _http(401, {"detail": {"status": "missing_permissions"}})
    with patch.object(transcribe.httpx, "get", return_value=scoped):
        assert transcribe.elevenlabs_models(ELEVENLABS) == ["scribe_v2", "scribe_v1"]


def test_elevenlabs_key_check_refuses_a_bad_key():
    from app.pipeline.llm import KeyRefused

    bad = _http(401, {"detail": {"status": "invalid_api_key"}})
    with patch.object(transcribe.httpx, "get", return_value=bad):
        with pytest.raises(KeyRefused):
            transcribe.elevenlabs_models(ELEVENLABS)


# ── OpenRouter: OpenAI-compatible, with its own rules ────────────────────────

@pytest.fixture
def openrouter(monkeypatch):
    monkeypatch.setattr(transcribe.settings, "stt_base_url", "https://openrouter.ai/api/v1")
    monkeypatch.setattr(transcribe.settings, "stt_model", "nvidia/nemotron-3.5-transcribe")
    monkeypatch.setattr(transcribe.settings, "stt_api_key", "key")


class _BadRequest(Exception):
    status_code = 400


def _sent(create):
    return [
        (c.kwargs.get("response_format"), c.kwargs.get("timestamp_granularities"), c.kwargs.get("extra_body"))
        for c in create.call_args_list
    ]


def test_openrouter_is_asked_for_verbose_json(openrouter, tmp_path):
    # It ignores timestamps and refuses `diarize` without it.
    fake = MagicMock()
    create = fake.audio.transcriptions.with_raw_response.create
    create.return_value = _raw({"text": "Hi.", "segments": [{"text": "Hi.", "start": 0, "end": 1, "speaker": 0}]})
    with patch.object(transcribe, "openai_client", return_value=fake):
        result = transcribe_file(_audio(tmp_path))
    assert _sent(create) == [("verbose_json", ["segment"], {"diarize": True})]
    assert [(s.text, s.speaker) for s in result.segments] == [("Hi.", "speaker_0")]


def test_openrouter_model_without_diarization_keeps_its_timestamps(openrouter, tmp_path):
    fake = MagicMock()
    create = fake.audio.transcriptions.with_raw_response.create
    create.side_effect = [
        _BadRequest("cannot diarize"),
        _raw({"text": "Hi.", "segments": [{"text": "Hi.", "start": 0, "end": 1}]}),
    ]
    with patch.object(transcribe, "openai_client", return_value=fake):
        result = transcribe_file(_audio(tmp_path))
    assert _sent(create)[1] == ("verbose_json", ["segment"], None)
    assert [(s.end, s.speaker) for s in result.segments] == [(1.0, None)]


def test_openrouter_model_without_timestamps_still_gives_its_text(openrouter, tmp_path):
    fake = MagicMock()
    create = fake.audio.transcriptions.with_raw_response.create
    create.side_effect = [_BadRequest(), _BadRequest(), _raw({"text": "plain"})]
    with patch.object(transcribe, "openai_client", return_value=fake):
        assert transcribe_file(_audio(tmp_path)).text == "plain"
    assert _sent(create)[2] == (None, None, None)


def test_speakers_given_on_words_only_are_kept():
    # `diarize` labels the words; some providers leave the segments unlabelled.
    result = transcribe._parse_response({
        "text": "Hello there. Hi, you?",
        "segments": [{"text": "Hello there. Hi, you?", "start": 0, "end": 3}],
        "words": [
            {"word": "Hello", "start": 0.0, "end": 0.4, "speaker": 0},
            {"word": "there.", "start": 0.4, "end": 1.2, "speaker": 0},
            {"word": "Hi,", "start": 1.5, "end": 1.8, "speaker": 1},
            {"word": "you?", "start": 1.9, "end": 3.0, "speaker": 1},
        ],
    })
    assert [(s.text, s.start, s.end, s.speaker) for s in result.segments] == [
        ("Hello there.", 0.0, 1.2, "speaker_0"), ("Hi, you?", 1.5, 3.0, "speaker_1"),
    ]


def test_words_without_speakers_do_not_replace_the_segments():
    result = transcribe._parse_response({
        "text": "One. Two.",
        "segments": [{"text": "One. Two.", "start": 0, "end": 2}],
        "words": [{"word": "One.", "start": 0, "end": 1}, {"word": "Two.", "start": 1, "end": 2}],
    })
    assert [s.text for s in result.segments] == ["One. Two."]


@pytest.mark.parametrize("base_url, minutes, capped", [
    ("https://openrouter.ai/api/v1", 10, True),
    ("https://api.openai.com/v1", 55, True),
    ("https://api.mistral.ai/v1", 55, False),
    ("http://localhost:8000/v1", 55, False),
])
def test_request_limits_follow_the_provider(base_url, minutes, capped):
    limits = transcribe.request_limits(transcribe.Endpoint(base_url, "m"))
    assert limits[0] == minutes and (limits[1] is not None) == capped


def test_a_shorter_chunk_setting_wins_over_the_provider_cap(monkeypatch):
    monkeypatch.setattr(transcribe.settings, "stt_max_chunk_minutes", 5)
    assert transcribe.request_limits(transcribe.Endpoint("https://openrouter.ai/api/v1", "m"))[0] == 5
