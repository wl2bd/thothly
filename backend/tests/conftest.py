import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _hermetic_external_services(monkeypatch):
    """Never inherit the developer's local .env for external endpoints, so the
    suite stays hermetic and can't accidentally call Mistral/OpenAI. Tests that
    exercise an endpoint configure it explicitly (and patch the client)."""
    import app.core.config as cfg

    for attr in (
        "stt_base_url", "stt_api_key", "stt_model",
        "llm_base_url", "llm_api_key", "llm_model",
        "treg_token", "monid_api_key",
    ):
        monkeypatch.setattr(cfg.settings, attr, None)
    monkeypatch.setattr(cfg.settings, "demo_rate_limit_per_hour", 0)


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    """Give every test its own empty database and data dir, so no test can
    write into the developer's real one (C:\\data on Windows) or pass only
    because that one already has the tables."""
    import app.core.config as cfg
    import app.core.database as db

    monkeypatch.setattr(cfg.settings, "data_dir", tmp_path)
    db.init_db()


@pytest.fixture
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


def confirmed_job(*items, roles: list[str] | None = None) -> str:
    """A job in the database, its items confirmed and ready to compile."""
    from app.jobs import repository
    from app.jobs.models import JobCreate, Source

    job = repository.create_job(JobCreate(sources=[Source(url="https://example.com")]))
    repository.save_discovered_items(job.id, list(items))
    repository.confirm_items(job.id, [i.id for i in items])
    repository.set_job_llm_roles(job.id, roles or [])
    repository.update_job_status(job.id, "processing", book_title="My Book")
    return job.id


@pytest.fixture
def fake_pandoc():
    """Pandoc writes a stand-in EPUB; the mock keeps the book it was handed."""
    from unittest.mock import patch

    def render(book, path, pdf_path=None, design=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("epub")

    with patch("app.jobs.runner.render_book", side_effect=render) as mock:
        yield mock


@pytest.fixture
def web(monkeypatch):
    """Answer outbound fetches made through app.core.net with `handler(request)`,
    every host treated as public. Call it with the handler."""
    import httpx

    import app.core.net as net

    real_client = httpx.Client
    monkeypatch.setattr(net, "assert_public_url", lambda url: None)

    def serve(handler):
        monkeypatch.setattr(
            net.httpx, "Client",
            lambda *a, **kw: real_client(*a, **{**kw, "transport": httpx.MockTransport(handler)}),
        )

    return serve
