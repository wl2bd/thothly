# syntax=docker/dockerfile:1.7

# The Debian release is pinned: its Pandoc writes Typst the way edition.typ expects (3.1.11).
FROM python:3.12-slim-trixie

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /usr/local/bin/

# Pandoc is required at runtime to render EPUBs and PDFs from Markdown. The PDF
# compiler, Typst, is a Python dependency (uv.lock) and brings its Latin, Greek
# and Cyrillic fonts; the two font packages add Arabic and Chinese, Japanese and
# Korean, without which those books would print as empty boxes. ffmpeg cuts long
# podcast episodes into what a transcription endpoint accepts (10 minutes on
# OpenRouter).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        pandoc ffmpeg fonts-hosny-amiri fonts-droid-fallback \
    && rm -rf /var/lib/apt/lists/*

ENV UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

COPY app ./app

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
