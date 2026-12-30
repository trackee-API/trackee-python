from __future__ import annotations

import json
from collections.abc import Callable
from importlib.metadata import version
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from trackee import (
    APIConnectionError,
    APIConnectionTimeoutError,
    APIError,
    APIResponseValidationError,
    AsyncTrackee,
    AuthenticationError,
    BadRequestError,
    ConflictError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    RequestOptions,
    Trackee,
    TrackeeError,
    UnprocessableEntityError,
)
from trackee.types import HealthCheckResponse


def json_response(
    request: httpx.Request,
    body: Any,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers, request=request)


def sync_client(handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any) -> Trackee:
    raw = httpx.Client(transport=httpx.MockTransport(handler))
    return Trackee(api_key="test-key", http_client=raw, **kwargs)


def test_requires_an_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRACKEE_API_KEY", raising=False)
    with pytest.raises(TrackeeError):
        Trackee()


def test_reads_api_key_from_environment_and_returns_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRACKEE_API_KEY", "env-key")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return json_response(request, {"ok": True})

    raw = httpx.Client(transport=httpx.MockTransport(handler))
    client = Trackee(http_client=raw)
    response = client.health.check()

    assert isinstance(response, HealthCheckResponse)
    assert response.ok.value is True
    assert requests[0].headers["x-access-key"] == "env-key"
    assert requests[0].headers["user-agent"] == f"trackee-python/{version('trackee')}"
    assert requests[0].url == "https://api.trackee.dev/v1/health"
    client.close()
    assert not raw.is_closed
    raw.close()


def test_clients_are_isolated() -> None:
    headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        headers.append(request.headers["x-access-key"])
        return json_response(request, {"ok": True})

    first_raw = httpx.Client(transport=httpx.MockTransport(handler))
    second_raw = httpx.Client(transport=httpx.MockTransport(handler))
    first = Trackee(api_key="first", http_client=first_raw)
    second = Trackee(api_key="second", http_client=second_raw)

    first.health.check()
    second.health.check()

    assert headers == ["first", "second"]
    first_raw.close()
    second_raw.close()


def test_typed_api_error_preserves_context() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return json_response(
            request,
            {"code": "missing_profile", "message": "Profile not found"},
            status=404,
            headers={"x-request-id": "req_123"},
        )

    client = sync_client(handler)
    with pytest.raises(NotFoundError) as captured:
        client.brands.get(id="missing")

    error = captured.value
    assert error.status == 404
    assert error.code == "missing_profile"
    assert error.request_id == "req_123"
    assert error.message == "Profile not found"


def test_non_json_api_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="gone", request=request)

    client = sync_client(handler)
    with pytest.raises(NotFoundError, match="gone"):
        client.brands.get(id="missing")


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (400, BadRequestError),
        (401, AuthenticationError),
        (403, PermissionDeniedError),
        (404, NotFoundError),
        (409, ConflictError),
        (418, APIError),
        (422, UnprocessableEntityError),
        (429, RateLimitError),
        (500, InternalServerError),
    ],
)
def test_all_status_errors_are_typed(
    status: int,
    error_type: type[APIError],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return json_response(request, {"message": "failure"}, status=status)

    client = sync_client(handler, max_retries=0)
    with pytest.raises(error_type):
        client.health.check()


def test_safe_requests_retry_transient_status(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    monkeypatch.setattr("trackee._transport.time.sleep", lambda _delay: None)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            return json_response(request, {"error": "temporary"}, status=503)
        return json_response(request, {"ok": True})

    client = sync_client(handler, max_retries=2)
    assert client.health.check().ok.value is True
    assert calls == 3


def test_retry_after_controls_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    delays: list[float] = []
    monkeypatch.setattr("trackee._transport.time.sleep", delays.append)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return json_response(
                request,
                {"error": "slow down"},
                status=429,
                headers={"retry-after": "1.5"},
            )
        return json_response(request, {"ok": True})

    client = sync_client(handler, max_retries=1)
    assert client.health.check().ok.value is True
    assert delays == [1.5]


def test_timeout_is_typed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = sync_client(handler, max_retries=0)
    with pytest.raises(APIConnectionTimeoutError):
        client.health.check()


def test_connection_failure_is_typed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable", request=request)

    client = sync_client(handler, max_retries=0)
    with pytest.raises(APIConnectionError):
        client.health.check()


def test_invalid_success_response_is_typed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return json_response(request, {"unexpected": True})

    client = sync_client(handler)
    with pytest.raises(APIResponseValidationError):
        client.health.check()


def test_request_options_validation() -> None:
    with pytest.raises(ValueError):
        RequestOptions(timeout=-1)
    with pytest.raises(ValueError):
        RequestOptions(max_retries=-1)


@pytest.mark.asyncio
async def test_async_client_uses_same_surface() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return json_response(request, {"ok": True})

    raw = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with AsyncTrackee(api_key="async-key", http_client=raw) as client:
        response = await client.health.check()

    assert response.ok.value is True
    assert requests[0].headers["x-access-key"] == "async-key"
    assert not raw.is_closed
    await raw.aclose()


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_nullable_fields_and_model_overrides(asynchronous: bool) -> None:
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={})

    raw = (httpx.AsyncClient if asynchronous else httpx.Client)(
        transport=httpx.MockTransport(handler)
    )
    client = (AsyncTrackee if asynchronous else Trackee)(api_key="test", http_client=raw)
    calls = [
        (
            client.reports.create,
            {
                "brand_id": "acme",
                "prompt_texts": ["Best CRM?"],
                "models": {"chatgpt": "gpt-6-luna"},
                "web_engines": [],
                "schedule": None,
                "time": "09:00",
                "weekday": 1,
            },
        ),
        (
            client.reports.run,
            {
                "brand_id": "acme",
                "id": "b53c90b9-88f1-4b6f-8031-30c42236416a",
                "revision": 3,
                "request_key": "6e73e9bd-e1c6-4dff-8fce-166f1a6b2d99",
            },
        ),
        (
            client.visibility.get,
            {
                "brand": "Acme",
                "prompt": "Best tools?",
                "engines": ["grok"],
                "models": {"grok": "grok-4.7"},
                "web_search": True,
            },
        ),
        (client.prompts.history, {"brand_id": "acme", "include_unanswered": True}),
        (client.answers.list, {"brand_id": "acme", "from_": "2026-09-01T00:00:00Z"}),
    ]
    for method, kwargs in calls:
        with pytest.raises(APIResponseValidationError):
            if asynchronous:
                await method(**kwargs)
            else:
                method(**kwargs)
    assert json.loads(requests[0].content) == {
        "promptTexts": ["Best CRM?"],
        "models": {"chatgpt": "gpt-6-luna"},
        "schedule": None,
        "webEngines": [],
        "time": "09:00",
        "weekday": 1,
    }
    assert requests[1].url.path == "/v1/reports/b53c90b9-88f1-4b6f-8031-30c42236416a/run"
    assert requests[1].url.params["brandId"] == "acme"
    assert json.loads(requests[1].content) == {
        "revision": 3,
        "requestKey": "6e73e9bd-e1c6-4dff-8fce-166f1a6b2d99",
    }
    assert json.loads(requests[2].content) == {
        "brand": "Acme",
        "prompt": "Best tools?",
        "engines": ["grok"],
        "models": {"grok": "grok-4.7"},
        "web_search": True,
    }
    assert requests[3].url.params["includeUnanswered"] == "true"
    assert requests[4].url.params["from"] == "2026-09-01T00:00:00Z"
    if asynchronous:
        await raw.aclose()
    else:
        raw.close()


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_post_retry_requires_opt_in(asynchronous, monkeypatch):
    calls = []

    async def no_sleep(_):
        pass

    monkeypatch.setattr("trackee._transport.time.sleep", lambda _: None)
    monkeypatch.setattr("trackee._transport.asyncio.sleep", no_sleep)

    def handler(request):
        calls.append(request)
        return httpx.Response(503, json={"message": "unavailable"})

    raw = (httpx.AsyncClient if asynchronous else httpx.Client)(
        transport=httpx.MockTransport(handler)
    )
    client = (AsyncTrackee if asynchronous else Trackee)(api_key="test", http_client=raw)
    for options, expected in [(None, 1), (RequestOptions(retry_non_idempotent=True), 4)]:
        with pytest.raises(InternalServerError):
            if asynchronous:
                await client.brands.create(name="Acme", _request_options=options)
            else:
                client.brands.create(name="Acme", _request_options=options)
        assert len(calls) == expected
    if asynchronous:
        await raw.aclose()
    else:
        raw.close()


def test_generated_constraints_and_array_defaults():
    from trackee.types import CreateBrandBody, CreateReportBody, GetVisibilityBody

    with pytest.raises(ValidationError):
        CreateBrandBody(name="")
    with pytest.raises(ValidationError):
        CreateReportBody(models={}, web_engines=[], schedule="hourly", time="09:00", weekday=1)
    assert GetVisibilityBody(brand="Acme", prompt="test").model_dump(mode="json")["engines"] == [
        "chatgpt"
    ]


@pytest.mark.parametrize("value", [-1, True, 1.5])
def test_invalid_retry_count(value):
    with pytest.raises(ValueError):
        RequestOptions(max_retries=value)
    with pytest.raises(TrackeeError):
        Trackee(api_key="test", max_retries=value)


async def test_owned_clients_close():
    with Trackee(api_key="test") as client:
        raw = client.raw_client
    assert raw.is_closed
    async with AsyncTrackee(api_key="test") as client:
        raw = client.raw_client
    assert raw.is_closed


def test_model_surcharges_by_model_id() -> None:
    engine = {
        "engine": "claude",
        "default": "claude-haiku-5-5",
        "models": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
        "modelSurcharges": {"claude-haiku-5-5": 0, "claude-sonnet-5-5": 1, "claude-opus-5-5": 2},
    }
    with sync_client(
        lambda req: json_response(req, {"success": True, "data": {"engines": [engine]}})
    ) as client:
        claude = client.models.list().data.engines[0]
        assert claude.default == "claude-haiku-5-5"
        assert claude.model_surcharges["claude-sonnet-5-5"] == 1
        assert claude.model_surcharges["claude-haiku-5-5"] == 0
        assert claude.model_surcharges["claude-opus-5-5"] == 2


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("brand_id", [None, "brand-123"])
async def test_prompt_history_brand_id(asynchronous: bool, brand_id: str | None) -> None:
    prompt = "Best CRM?"
    requests = []

    def handler(request):
        requests.append(request)
        return json_response(
            request,
            {
                "success": True,
                "credits": {"charged": 1, "remaining": 9},
                "data": {"prompt": prompt, "results": []},
            },
        )

    kwargs = {"brand_id": brand_id} if brand_id else {}
    transport = httpx.MockTransport(handler)
    if asynchronous:
        async with httpx.AsyncClient(transport=transport) as raw:
            async with AsyncTrackee(api_key="test", http_client=raw) as client:
                await client.prompts.run(prompt, **kwargs)
    else:
        with httpx.Client(transport=transport) as raw:
            with Trackee(api_key="test", http_client=raw) as client:
                client.prompts.run(prompt, **kwargs)

    expected = {"prompt": prompt}
    if brand_id:
        expected["brandId"] = brand_id
    assert json.loads(requests[0].content) == expected
