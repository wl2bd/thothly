from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = Path("/data")
    pandoc_binary: str = "pandoc"
    scrape_timeout_s: int = 30
    max_items_per_source: int = 250
    # YouTube discovery probes each listed video's transcript to fill the review
    # screen (has subtitles? language? reading time?) — one live yt-dlp fetch per
    # video, run sequentially. A large playlist/channel would mean hundreds of
    # calls and a real risk of tripping YouTube's rate limit (HTTP 429) mid-run.
    # We list up to max_items_per_source but probe only the first N here; the
    # rest are listed with unknown transcript info (compile fetches them anyway).
    youtube_discovery_probe_limit: int = 50

    # ── Web article search ───────────────────────────────────────────────────
    # No setting picks the engine: with TREG_TOKEN or MONID_API_KEY set, web
    # search goes to TinyFish (free) with Exa as its fallback, through the data
    # gateway. With neither key, it falls back to Marginalia, which is keyless
    # and indexes the independent "small web". Its free keys carry a
    # non-commercial data licence (CC-BY-NC-SA).

    # Marginalia: the "public" key works with no signup but shares one tight rate
    # limit across every caller — request a free personal key (email
    # contact@marginalia-search.com) for headroom, or a commercial key to drop
    # the non-commercial restriction. https://about.marginalia-search.com/article/api/
    marginalia_api_key: str = "public"
    marginalia_base_url: str = "https://api.marginalia.nu"

    # treg token (https://treg.to). When set, YouTube transcripts come from
    # ScrapeCreators through treg instead of yt-dlp, which YouTube IP-blocks from
    # datacenter hosts. Use a capped agent token (`treg org agent-new`), not a
    # personal one.
    treg_token: str | None = None
    treg_base_url: str = "https://treg.to/call"

    # Monid key (https://monid.ai): the fallback gateway for the same vendor
    # calls when treg is down, out of balance or rate limited (app/core/gateway.py).
    monid_api_key: str | None = None
    monid_base_url: str = "https://api.monid.ai"
    # With a Monid key, take a YouTube transcript's text from Monid's free tools
    # before buying it (half the price of a video), and read the video through
    # them when the main backend refuses. Free but slower (3 to 17 s a call) and
    # capped (50 calls an hour, 200 a day per workspace). Off → never asked.
    youtube_free_transcripts: bool = True

    # Decision model: search triage (one call per search judges every result,
    # compilable? relevant? level, freshness, and re-orders the list) and the
    # audit judge. It answers closed questions directly and returns a probability
    # per answer, instead of writing JSON a word at a time. It runs on OpenRouter
    # with the LLM key, so it has no key of its own: it switches on when
    # LLM_BASE_URL points at OpenRouter (see `openrouter_api_key`), and is off
    # otherwise. Perplexity Decider v1.2 ranked best of ten on five test searches
    # (2026-11-05), ~1 s for 24 results; Jev was faster (0.3 s) but kept
    # self-help hits on top. Drex Max and Clef cap a call at 64 questions,
    # under the ~100 a full search sends.
    typesafe_model: str = "perplexity/pplx-decider-v1.2"
    # USD per million input tokens (output is free), for the paid_call event:
    # the SDK drops the cost OpenRouter returns.
    typesafe_price_per_mtok_in: float = 0.02

    # Preferred content language(s), highest priority first. Drives YouTube
    # metadata localization (title, chapters) and is a hint for transcript track
    # choice — though the track picker always prefers the video's ORIGINAL track
    # over a translation, so the body stays faithful to the source language
    # regardless. English-first keeps metadata in English (the app default)
    # instead of pulling a French localization for an English video; YouTube
    # falls back to the original when no English localization exists. Multilingual
    # is deferred — set this to your content's language if it isn't English.
    preferred_languages: list[str] = ["en"]

    # Optional LLM layer (transcript cleanup / multi-role passes). Left empty by
    # default — Thothly stays zero-LLM. One OpenAI-compatible endpoint covers
    # Ollama (local, no key), Mistral, OpenAI, OpenRouter, etc.: set base_url +
    # model (+ api_key when the provider requires one).
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    # OpenRouter only, server key only: models tried in order when `llm_model`
    # fails or is rate-limited (a JSON list in the env). Lets the default be
    # a free `:free` model with a paid one behind it, so a busy free tier never
    # leaves a transcript rough. A visitor's own key never gets this list.
    llm_fallback_models: list[str] = []
    llm_timeout_s: int = 60
    llm_chunk_words: int = 1200  # words per LLM call — small enough to verify & not truncate
    llm_max_concurrency: int = 4  # chunks cleaned in parallel (big win on hosted APIs)

    # Optional speech-to-text layer (podcast episodes -> transcript). Same
    # OpenAI-compatible shape as the LLM layer above: point base_url + model at
    # Mistral's Voxtral (audio/transcriptions), a local vLLM/whisper.cpp server
    # (no key), OpenRouter, or OpenAI. Unset -> podcast episodes are skipped, exactly like a
    # YouTube video with no subtitles. Mistral default model: voxtral-mini-latest.
    stt_base_url: str | None = None
    stt_api_key: str | None = None
    stt_model: str | None = None
    stt_timeout_s: int = 600  # a single request can be a whole ~1 h episode
    # Hard cap on a downloaded episode (MB). Audio is streamed to disk, so this
    # stops a runaway or malicious enclosure from filling the disk; a larger
    # episode is skipped rather than downloaded.
    stt_max_download_mb: int = 500
    # Speaker diarization: ask the provider to label who is speaking (Mistral
    # Voxtral). Requested via the transcription call; a provider that doesn't
    # support it (whisper.cpp, OpenAI) falls back to a plain transcription, so
    # this is safe to leave on. Off → never request it.
    stt_diarize: bool = True
    # Per-request audio length cap. The whole episode goes in a single request
    # when it fits under this — diarization speaker ids are only consistent
    # within one request, so we avoid chunking when we can. Mistral's general
    # transcription limit is 60 min; we stay just under it and only split
    # longer episodes (each chunk then diarized independently). Needs ffmpeg.
    # OpenRouter and OpenAI have tighter limits, applied on top of this one
    # (`request_limits` in app/pipeline/transcribe.py).
    stt_max_chunk_minutes: int = 55
    stt_max_concurrency: int = 4  # chunks transcribed in parallel
    # Podcasts render as diarized dialogue with speaker labels. On (and an LLM
    # configured) → a cheap LLM pass maps the speaker ids to real names when it
    # can infer them from the dialogue (introductions, "welcome X…"), falling
    # back to a role (Host, Guest) or "Speaker N" per speaker. This only renames
    # the labels — it never re-edits the (already clean) Voxtral text. Off, or no
    # LLM → plain "Speaker N" titles.
    podcast_speaker_naming: bool = True

    # Approximate provider pricing (USD), used ONLY to show a pre-compile cost
    # estimate in the review screen — we never bill anything. Defaults track
    # Mistral (Voxtral $0.003/min; Mistral Small ~$0.20/$0.60 per 1M tokens).
    # Override to match your provider so the estimate stays meaningful.
    stt_price_per_minute: float = 0.003
    llm_price_per_mtok_in: float = 0.20
    llm_price_per_mtok_out: float = 0.60
    # Per-call prices of the metered search and transcript providers, sent with
    # each `paid_call` analytics event. ScrapeCreators is treg's rate card
    # (1 credit).
    scrapecreators_price_per_call: float = 0.00188
    # Exa: $0.007 per search of up to 10 results, the same through treg or Monid.
    exa_price_per_call: float = 0.007

    # Bring your own LLM: visitors pick a provider from the allowlist in
    # app/pipeline/providers.py and the server calls that provider's fixed URL.
    # On → a visitor may also enter any http(s) base URL. Only for a self-hosted
    # instance whose users you trust: the server fetches whatever they type.
    byok_allow_custom_base_url: bool = False

    # A public demo's cap: compilations one visitor (by IP address) can start in
    # an hour. 0 → no limit, the right setting for a private instance.
    demo_rate_limit_per_hour: int = 0
    # Shared with the frontend (same variable there), which then vouches for the
    # visitor's address. Without it, everyone coming through the frontend counts
    # as one visitor: the frontend.
    demo_proxy_secret: str | None = None

    # PostHog product analytics. Optional: unset means nothing is sent.
    posthog_project_token: str | None = None
    posthog_host: str | None = None

    @property
    def openrouter_api_key(self) -> str | None:
        """The LLM key when the LLM is served by OpenRouter, which also serves
        the decision model; None otherwise, and the decision model stays off."""
        if self.llm_api_key and self.llm_base_url and "openrouter.ai" in self.llm_base_url:
            return self.llm_api_key
        return None


settings = Settings()
