"""Optional OpenAI-compatible speech-to-text layer.

The audio twin of `pipeline/llm.py`: point `STT_BASE_URL`/`STT_MODEL` (+ an
optional `STT_API_KEY`) at any OpenAI-compatible `audio/transcriptions`
endpoint — Mistral's Voxtral (`voxtral-mini-latest`), a local vLLM or
whisper.cpp server (no key), OpenRouter, or OpenAI. When unconfigured, `stt_available()`
is False and podcast episodes are skipped, exactly like a YouTube video that
has no subtitles.

We ask for segment timestamps and (Mistral) speaker diarization so the caller
can build natural, dialogue-aware paragraphs instead of one flat block. A
provider that rejects those extras (a 4xx) is retried with a plain request, so
the layer stays provider-agnostic: richer output when available, plain text
otherwise.

This module transcribes a single audio file that already fits under the
provider's per-request length cap; splitting long episodes into such chunks is
the caller's job (see `app/sources/podcast.py`).
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.core.config import settings
from app.pipeline.providers import (
    ELEVENLABS_BASE_URL,
    Endpoint,
    KeyRefused,
    describe_error,
    openai_client,
    with_retries,
)

logger = logging.getLogger(__name__)


class TranscribeError(Exception):
    """A transcription call failed (after retries). Callers skip the episode."""


class _HTTPStatus(Exception):
    """A non-2xx answer from a provider called without an SDK. Carries only the
    status, never the body, so `describe_error` stays key-safe."""

    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class _UnsupportedParams(Exception):
    """The endpoint rejected the request params (4xx) — retry without the extras."""


@dataclass
class STTSegment:
    """One timestamped (and, when diarized, speaker-labelled) transcript span."""

    text: str
    start: float
    end: float
    speaker: str | None = None


@dataclass
class STTResult:
    """A transcription: the flat text plus, when the provider returns them,
    timestamped segments (with speaker labels when diarization was honoured)."""

    text: str
    segments: list[STTSegment] = field(default_factory=list)


def stt_endpoint(endpoint: Endpoint | None = None) -> Endpoint | None:
    """The visitor's endpoint when supplied, else the server's config, else None."""
    if endpoint is not None:
        return endpoint
    if settings.stt_base_url and settings.stt_model:
        return Endpoint(settings.stt_base_url, settings.stt_model, settings.stt_api_key)
    return None


def stt_available(endpoint: Endpoint | None = None) -> bool:
    """True when a transcription would have an endpoint to go to."""
    return stt_endpoint(endpoint) is not None


# An upload past 25 MB is refused by OpenAI and OpenRouter (a 413).
_MAX_UPLOAD_BYTES = 24 * 1000 * 1000
# OpenRouter gives the model behind it 60 s to answer, so a chunk must be short
# enough for a slow one. https://openrouter.ai/docs/guides/overview/multimodal/stt
_OPENROUTER_MAX_MINUTES = 10


def _host(ep: Endpoint) -> str:
    return (urlsplit(ep.base_url).hostname or "").lower()


def _is_openrouter(ep: Endpoint) -> bool:
    return _host(ep) == "openrouter.ai"


def request_limits(ep: Endpoint) -> tuple[int, int | None]:
    """(minutes, bytes) one request to this endpoint may carry; None = no cap."""
    minutes = settings.stt_max_chunk_minutes
    if _is_openrouter(ep):
        return min(minutes, _OPENROUTER_MAX_MINUTES), _MAX_UPLOAD_BYTES
    if _host(ep) == "api.openai.com":
        return minutes, _MAX_UPLOAD_BYTES
    return minutes, None


def _param_sets(ep: Endpoint) -> list[dict]:
    """What to ask for, richest first. A 4xx on one (a provider or model that
    doesn't know `diarize` or timestamps) drops to the next."""
    timestamps: dict = {"timestamp_granularities": ["segment"]}
    diarize: dict = {"extra_body": {"diarize": True}}
    if _is_openrouter(ep):
        # Without verbose_json it ignores the timestamps and refuses `diarize`.
        # Models differ: some have both, some timestamps only, some neither.
        timestamps["response_format"] = "verbose_json"
        rich = [{**timestamps, **diarize}] if settings.stt_diarize else []
        return [*rich, timestamps, {}]
    return [{**timestamps, **diarize}, {}] if settings.stt_diarize else [{}]


def transcribe_file(
    path: Path,
    *,
    endpoint: Endpoint | None = None,
) -> STTResult:
    """Transcribe one audio file into an STTResult.

    `path` must already be under the provider's per-request length cap. We first
    ask for segment timestamps + diarization; if the endpoint rejects those, we
    fall back to a plain request. Transient errors are retried with backoff;
    TranscribeError is raised only when nothing works, so the caller can skip
    the episode gracefully.
    """
    ep = stt_endpoint(endpoint)
    if ep is None:
        raise TranscribeError("Speech-to-text is not configured")

    last_exc: Exception | None = None
    for params in _param_sets(ep):
        try:
            data = _request_with_retries(path, ep, params)
        except _UnsupportedParams as exc:
            logger.info("STT endpoint rejected extras %s; retrying simpler", list(params))
            last_exc = exc
            continue
        return _parse_response(data)

    raise TranscribeError(f"Transcription failed: {last_exc}")


def _request_with_retries(path: Path, ep: Endpoint, params: dict) -> dict:
    """One transcription call (raw JSON), retried on transient errors.

    Uses `with_raw_response` so we read the provider's full JSON body — the
    typed SDK model drops provider extras like `speaker_id`. A 4xx is raised as
    `_UnsupportedParams` (don't retry; the caller drops the extras instead)."""
    def call() -> dict:
        with open(path, "rb") as audio:
            if _is_elevenlabs(ep):
                return _elevenlabs_transcribe(audio, ep, params)
            raw = openai_client(ep, settings.stt_timeout_s).audio.transcriptions.with_raw_response.create(
                model=ep.model, file=audio, **params
            )
        return json.loads(raw.text)

    try:
        return with_retries(call, "Transcription", fatal=_is_bad_request)
    except Exception as exc:  # noqa: BLE001 — provider SDKs raise many types
        if _is_bad_request(exc):
            raise _UnsupportedParams(describe_error(exc)) from exc
        raise TranscribeError(f"Transcription failed after retries: {describe_error(exc)}") from exc


def _is_bad_request(exc: Exception) -> bool:
    """A client-side 4xx (bad/unsupported params), as opposed to a transient 5xx
    or network error worth retrying."""
    code = getattr(exc, "status_code", None)
    return code in (400, 422)


def _parse_response(data: dict) -> STTResult:
    text = (data.get("text") or "").strip()
    words = data.get("words") or []
    if words and "word" in words[0]:  # OpenRouter's shape, beside its segments
        words = [
            {**w, "text": f"{(w.get('word') or '').strip()} ", "speaker_id": _speaker(w)} for w in words
        ]
        # Its words are only worth regrouping when they alone say who speaks.
        labelled = any(_speaker(seg) for seg in data.get("segments") or [])
        if data.get("segments") and (labelled or not any(w["speaker_id"] for w in words)):
            words = []
    if words or ("words" in data and not data.get("segments")):
        return STTResult(text=text, segments=_segments_from_words(words))
    segments: list[STTSegment] = []
    for seg in data.get("segments") or []:
        start = seg.get("start")
        end = seg.get("end")
        seg_text = (seg.get("text") or "").strip()
        if start is None or end is None or not seg_text:
            continue
        segments.append(
            STTSegment(
                text=seg_text,
                start=float(start),
                end=float(end),
                speaker=_speaker(seg),
            )
        )
    return STTResult(text=text, segments=segments)


def _speaker(span: dict) -> str | None:
    """Mistral's `speaker_id` ("speaker_1"), or OpenRouter's `speaker`, a number.
    Absent on plain runs."""
    speaker = span.get("speaker_id", span.get("speaker"))
    if speaker is None or speaker == "":
        return None
    return speaker if isinstance(speaker, str) else f"speaker_{speaker}"


# ── ElevenLabs Scribe ────────────────────────────────────────────────────────
# Not OpenAI-compatible: its own route, `xi-api-key` header and form fields, and
# word-level output that we group back into sentence segments.

ELEVENLABS_MODELS = ["scribe_v2", "scribe_v1"]
_SENTENCE_END = (".", "?", "!", "…")


def _is_elevenlabs(ep: Endpoint) -> bool:
    return ep.base_url.rstrip("/") == ELEVENLABS_BASE_URL


def _elevenlabs_transcribe(audio, ep: Endpoint, params: dict) -> dict:
    """One Scribe call, taking the same params as the OpenAI path."""
    data = {"model_id": ep.model}
    if params.get("extra_body", {}).get("diarize"):
        data["diarize"] = "true"
    response = httpx.post(
        f"{ELEVENLABS_BASE_URL}/speech-to-text",
        headers={"xi-api-key": ep.api_key or ""},
        data=data,
        files={"file": audio},
        timeout=settings.stt_timeout_s,
    )
    if response.status_code >= 400:
        raise _HTTPStatus(response.status_code)
    return json.loads(response.text)


def _segments_from_words(words: list[dict]) -> list[STTSegment]:
    """Scribe's words and spacings, cut at each sentence end and speaker change.
    Audio events like "(laughter)" are dropped: they aren't speech."""
    segments: list[STTSegment] = []
    parts: list[str] = []
    start = end = 0.0
    speaker = None

    def flush():
        text = "".join(parts).strip()
        if text:
            segments.append(STTSegment(text=text, start=start, end=end, speaker=speaker))
        parts.clear()

    for w in words:
        kind = w.get("type", "word")
        if kind == "audio_event":
            continue
        if kind == "word":
            if parts and w.get("speaker_id") != speaker:
                flush()
            if not "".join(parts).strip():
                start, speaker = float(w.get("start") or 0.0), w.get("speaker_id")
            end = float(w.get("end") or end)
        parts.append(w.get("text") or "")
        if kind == "word" and parts[-1].rstrip().endswith(_SENTENCE_END):
            flush()
    flush()
    return segments


def elevenlabs_models(endpoint: Endpoint) -> list[str]:
    """Check an ElevenLabs key and return its transcription models.

    Scribe has no model listing, so the key is checked against `GET /models`; a
    key scoped to transcription only is refused there with `missing_permissions`
    and still counts as valid. Raises KeyRefused for a rejected key."""
    response = httpx.get(
        f"{ELEVENLABS_BASE_URL}/models",
        headers={"xi-api-key": endpoint.api_key or ""},
        timeout=15,
    )
    if response.status_code in (401, 403) and "missing_permissions" not in response.text:
        raise KeyRefused(f"HTTP {response.status_code}")
    if response.status_code >= 400 and response.status_code not in (401, 403):
        raise _HTTPStatus(response.status_code)
    return list(ELEVENLABS_MODELS)
