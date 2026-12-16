"""YouTube through Monid's free tools (provider `sft`), the third backend.

What it returns, checked on real videos (2026-12-16):

- `/free/youtube/transcript`: one track's text and timings, in the video's own
  language or in a two-letter `language`. 404 when that track doesn't exist.
- `/free/youtube/video`: title, channel, length, and a description cut short.

What it never returns: chapters, the list of caption tracks, or which language
was spoken. (The cut description rules out reading chapters from it.) Those make
a video's sections and the language choice at review, so sft never stands in for
ScrapeCreators' detail call. It is used in two places:

1. `free_segments`: the track is already chosen from ScrapeCreators' detail, and
   sft supplies that track's text instead of the second paid call. The result is
   the same for half the price.
2. `fetch_transcript` / `fetch_video_meta`: the main backend refused. A
   transcript without chapters beats a video that can't be read.

The free quota is small (50 calls an hour, 200 a day, for the whole Monid
workspace) and a call takes 3 to 17 s, so case 1 is capped to a few calls per
window: a long playlist is mostly read through the paid, faster route rather
than making the reader wait minutes to save cents.
"""

import logging
import time
from collections import deque
from threading import Lock

from app.core import gateway
from app.core.config import settings
from app.sources.models import Transcript, TranscriptSegment, VideoMeta
from app.sources.youtube.common import YouTubeUnavailable, base_language, watch_url

logger = logging.getLogger(__name__)

TRANSCRIPT = gateway.Route(
    monid_provider="sft", monid_endpoint="/free/youtube/transcript",
    cache_ttl_s=gateway.TRANSCRIPT_TTL_S,
)
VIDEO = gateway.Route(
    monid_provider="sft", monid_endpoint="/free/youtube/video", cache_ttl_s=gateway.DETAIL_TTL_S,
)
_TIMEOUT_S = 25.0
_WINDOW_S = 600.0
_CALLS_PER_WINDOW = 8
# After a refusal, how long to leave it alone: the quota is hourly, an outage
# usually isn't.
_PAUSE_RATE_LIMITED_S = 900.0
_PAUSE_DOWN_S = 120.0

_lock = Lock()
_recent: deque[float] = deque()
_paused_until = 0.0


def available() -> bool:
    return (
        settings.youtube_free_transcripts
        and gateway.available(TRANSCRIPT)
        and time.monotonic() >= _paused_until
    )


def free_segments(video_id: str, language: str, codes: list[str]) -> list[TranscriptSegment] | None:
    """The text of the track `language`, or None to buy it instead.

    `codes` are the video's tracks. sft names a track by two letters only, so
    it is asked only when those letters can't mean another one ("en-GB"
    subtitles beside an "en" auto-caption), and its answer must be in them."""
    base = base_language(language)
    if not available() or len(base) != 2:
        return None
    if {code for code in codes if base_language(code) == base} != {language}:
        return None
    if not _take_slot():
        return None
    data = _call(TRANSCRIPT, video=video_id, language=base)
    if data is None or base_language(data.get("language")) != base:
        return None
    return _segments(data) or None


def fetch_transcript(video_id: str, want: str | None = None) -> Transcript | None:
    """The video's own-language track (or the one in `want`), with no chapters
    and no other language to switch to. None when sft can't supply it."""
    if not available():
        return None
    request = {"video": video_id}
    if want:
        request["language"] = base_language(want)
        if len(request["language"]) != 2:
            return None
    data = _call(TRANSCRIPT, **request)
    if data is None or (want and base_language(data.get("language")) != request["language"]):
        return None
    segments = _segments(data)
    if not segments:
        return None
    # Only for the author's name: not worth the quota while a playlist is read.
    video = _call(VIDEO, video=video_id) if _take_slot() else None
    channel = (video or {}).get("channel") or {}
    return Transcript(
        video_id=video_id,
        language=data.get("language") or "",
        segments=segments,
        uploader=channel.get("name"),
        channel_url=f"https://www.youtube.com/channel/{channel['id']}" if channel.get("id") else None,
    )


def fetch_video_meta(video_id: str) -> VideoMeta:
    data = _call(VIDEO, video=video_id) if available() else None
    if not data or not data.get("id"):
        raise YouTubeUnavailable(f"sft has no video {video_id}")
    return VideoMeta(
        id=data["id"],
        title=data.get("title") or "",
        url=watch_url(data["id"]),
        duration_s=data.get("durationSeconds"),
    )


def _call(route: gateway.Route, **body: str) -> dict | None:
    """The answer's data, or None. Never raises: there is always another route."""
    global _paused_until
    try:
        response = gateway.call(route, body=body, timeout=_TIMEOUT_S)
    except gateway.GatewayError as exc:
        pause = _PAUSE_RATE_LIMITED_S if exc.status == 429 else _PAUSE_DOWN_S
        _paused_until = time.monotonic() + pause
        logger.info("sft %s failed (%s), leaving it for %ds", route.monid_endpoint, exc, pause)
        return None
    if response.status != 200 or not isinstance(response.data, dict):
        return None
    return response.data


def _take_slot() -> bool:
    now = time.monotonic()
    with _lock:
        while _recent and now - _recent[0] >= _WINDOW_S:
            _recent.popleft()
        if len(_recent) >= _CALLS_PER_WINDOW:
            return False
        _recent.append(now)
        return True


def _segments(data: dict) -> list[TranscriptSegment]:
    return [
        TranscriptSegment(
            text=row["text"].strip(),
            start_s=(row.get("startMs") or 0) / 1000,
            duration_s=max(row.get("durationMs") or 0, 0) / 1000,
        )
        for row in data.get("segments") or []
        if (row.get("text") or "").strip()
    ]
