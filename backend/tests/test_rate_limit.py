import pytest

from app.core.config import settings
from app.jobs import rate_limit, router

BODY = {"sources": [{"url": "https://example.com/post"}]}
SECRET = {"x-thothly-proxy-secret": "s3cret"}


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    rate_limit.reset()
    monkeypatch.setattr(router, "run_discovery", lambda *a, **k: None)
    monkeypatch.setattr(settings, "demo_proxy_secret", None)
    monkeypatch.delenv("FLY_APP_NAME", raising=False)
    yield
    rate_limit.reset()


def _limit(monkeypatch, n: int) -> None:
    monkeypatch.setattr(settings, "demo_rate_limit_per_hour", n)


def _post(client, **headers) -> int:
    return client.post("/jobs", json=BODY, headers=headers).status_code


def _clock(monkeypatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    return now


def test_off_by_default(client):
    assert type(settings).model_fields["demo_rate_limit_per_hour"].default == 0
    assert [_post(client) for _ in range(30)] == [201] * 30


def test_the_limit_is_said_in_words(client, monkeypatch):
    _limit(monkeypatch, 2)
    now = _clock(monkeypatch)
    assert [_post(client), _post(client)] == [201, 201]
    now[0] += 600
    refused = client.post("/jobs", json=BODY)
    assert refused.status_code == 429
    assert refused.json()["detail"] == (
        "This demo allows 2 compilations an hour. Try again in 51 minutes, or run Thothly "
        "on your own machine."
    )
    assert refused.headers["retry-after"] == "3001"


def test_the_hour_slides(client, monkeypatch):
    _limit(monkeypatch, 1)
    now = _clock(monkeypatch)
    assert [_post(client), _post(client)] == [201, 429]
    now[0] += 3601
    assert _post(client) == 201


def test_a_refused_try_doesnt_push_the_hour_back(client, monkeypatch):
    _limit(monkeypatch, 1)
    now = _clock(monkeypatch)
    _post(client)
    now[0] += 3000
    assert _post(client) == 429
    now[0] += 601
    assert _post(client) == 201


def test_our_frontend_vouches_for_each_visitor(client, monkeypatch):
    _limit(monkeypatch, 1)
    monkeypatch.setattr(settings, "demo_proxy_secret", "s3cret")
    assert _post(client, **SECRET, **{"x-thothly-visitor": "203.0.113.1"}) == 201
    assert _post(client, **SECRET, **{"x-thothly-visitor": "203.0.113.1"}) == 429
    assert _post(client, **SECRET, **{"x-thothly-visitor": "203.0.113.2"}) == 201


@pytest.mark.parametrize("secret", [None, "s3cret"])
def test_a_visitor_cant_pick_their_own_address(client, monkeypatch, secret):
    _limit(monkeypatch, 1)
    monkeypatch.setattr(settings, "demo_proxy_secret", secret)
    codes = [
        _post(client, **{
            "x-thothly-visitor": f"203.0.113.{i}", "x-forwarded-for": f"203.0.113.{i}",
            "fly-client-ip": f"203.0.113.{i}", "x-thothly-proxy-secret": "wröng".encode(),
        })
        for i in range(3)
    ]
    assert codes == [201, 429, 429]


def test_on_fly_a_direct_caller_is_known_by_flys_header(client, monkeypatch):
    _limit(monkeypatch, 1)
    monkeypatch.setenv("FLY_APP_NAME", "demo")
    assert _post(client, **{"fly-client-ip": "203.0.113.1"}) == 201
    assert _post(client, **{"fly-client-ip": "203.0.113.2"}) == 201
    assert _post(client, **{"fly-client-ip": "203.0.113.2"}) == 429


def test_an_ipv6_home_is_one_visitor():
    assert rate_limit._network("2001:db8:1:2::1") == rate_limit._network("2001:db8:1:2:ffff::9")
    assert rate_limit._network("2001:db8:1:2::1") != rate_limit._network("2001:db8:1:3::1")
    assert rate_limit._network("::ffff:203.0.113.1") == "203.0.113.1"


def test_compiling_has_its_own_count(client, monkeypatch):
    """One compilation is a create then a confirm: a limit of one allows both.
    A confirm that has nothing to run doesn't count."""
    from app.jobs import repository
    from app.jobs.models import DiscoveredItemResponse

    ran = []
    monkeypatch.setattr(router, "run_compilation", ran.append)
    item = DiscoveredItemResponse(
        id="i1", title="A", url="https://example.com/post", item_type="blog", source_index=0, item_index=0
    )

    def reviewing() -> str:
        _limit(monkeypatch, 0)
        job_id = client.post("/jobs", json=BODY).json()["id"]
        repository.save_discovered_items(job_id, [item.model_copy(update={"id": f"{job_id}-i"})])
        repository.update_job_status(job_id, "reviewing")
        _limit(monkeypatch, 1)
        return job_id

    def confirm(job_id: str) -> int:
        return client.post(f"/jobs/{job_id}/confirm", json={"selected_ids": [f"{job_id}-i"]}).status_code

    first, second = reviewing(), reviewing()
    assert _post(client) == 201
    assert confirm("unknown") == 404
    assert [confirm(first), confirm(second)] == [200, 429]
    assert ran == [first]
    assert repository.get_job(second).status == "reviewing"
