"""YouTube, whichever backend reaches it.

With TREG_TOKEN set, video details and transcripts come from ScrapeCreators
through treg, because YouTube IP-blocks yt-dlp from datacenter hosts. Without
it, yt-dlp reads YouTube directly. Playlists, channels and avatars always go
through yt-dlp: they aren't behind the block.

With MONID_API_KEY set, Monid's free tools back both up (see sft.py for what
they can't give): they supply the text of a track ScrapeCreators listed, and
read the video when the main backend refuses.
"""

import logging

from app.core.config import settings
from app.sources.models import Transcript, VideoMeta
from app.sources import transcript_cache
from app.sources.youtube import scrapecreators, sft, ytdlp
from app.sources.youtube.common import (
    VIDEO_ID_RE,
    YouTubeUnavailable,
    video_id,
    watch_url,
)
from app.sources.youtube.ytdlp import fetch_channel_avatar_url, list_videos

logger = logging.getLogger(__name__)

__all__ = [
    "VIDEO_ID_RE",
    "YouTubeUnavailable",
    "fetch_channel_avatar_url",
    "fetch_video_meta",
    "list_videos",
    "load_transcript",
    "paid_backend",
    "video_id",
    "watch_url",
]


def paid_backend() -> bool:
    return bool(settings.treg_token)


def fetch_video_meta(url: str) -> VideoMeta:
    backend = scrapecreators if paid_backend() else ytdlp
    vid = video_id(url)
    try:
        return backend.fetch_video_meta(watch_url(vid))
    except YouTubeUnavailable:
        if not sft.available():
            raise
        return sft.fetch_video_meta(vid)


def load_transcript(vid: str, language: str | None = None) -> Transcript | None:
    """The video's transcript, fetched once: its default track, or the one in
    `language` that the reader chose at review (cached apart, as "<id>#<lang>").
    A refusal (YouTubeUnavailable) is raised, never stored as "no subtitles".

    When the main backend refuses, the free backup's transcript is returned but
    not stored: it has no chapters and no language choice, and this cache is for
    good. The next ask tries the main backend again, and the gateway cache makes
    the backup's answer free to reuse until then."""
    key = f"{vid}#{language}" if language else vid
    cached = transcript_cache.get(key)
    if cached is not None:
        return cached
    backend = scrapecreators if paid_backend() else ytdlp
    try:
        transcript = backend.fetch_transcript(vid, language)
    except YouTubeUnavailable as exc:
        transcript = sft.fetch_transcript(vid, language)
        if transcript is None:
            raise
        logger.warning("Read %s through the free backup, without chapters: %s", vid, exc)
        # Its own key, so its AI polish never passes for the full transcript's.
        transcript.video_id = f"{key}~free"
        return transcript
    if transcript is not None:
        transcript.video_id = key
        transcript_cache.put(key, transcript)
    return transcript
