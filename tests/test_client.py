"""Request building and HTTP behavior. Nothing here touches the network."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
import respx

from grok_pulse.client import XAIClient, build_responses_payload, x_search_window
from grok_pulse.config import TopicSpec
from grok_pulse.errors import PulseAPIError, PulseParseError, PulseTimeoutError, PulseTransportError
from tests.conftest import response_payload

SPEC = TopicSpec(name="HBM memory", keywords=("HBM",), x_handles=("SKHynix",))
WHEN = date(2026, 12, 8)


def test_search_window_is_inclusive_and_crosses_months():
    start, end = x_search_window(WHEN, 7)
    assert start == date(2026, 12, 2)
    assert end == date(2026, 12, 9)
    start, end = x_search_window(WHEN, 1)
    assert (start, end) == (WHEN, date(2026, 12, 9))
    start, end = x_search_window(WHEN, 14)
    assert start == date(2026, 11, 25)
    assert end == date(2026, 12, 9)


def test_payload_uses_responses_tools_not_retired_live_search():
    payload = build_responses_payload(
        SPEC,
        model="grok-4.7",
        briefing_date=WHEN,
        lookback_days=7,
        max_turns=3,
    )
    assert "search_parameters" not in payload
    assert payload["model"] == "grok-4.7"
    assert payload["max_turns"] == 3
    assert payload["tool_choice"] == "auto"
    assert payload["include"] == ["web_search_call.action.sources"]
    assert payload["tools"][0] == {"type": "web_search"}
    x_tool = payload["tools"][1]
    assert x_tool["type"] == "x_search"
    assert x_tool["allowed_x_handles"] == ["SKHynix"]
    assert x_tool["from_date"] == "2026-12-02"
    assert x_tool["to_date"] == "2026-12-09"
    assert payload["text"]["format"]["type"] == "json_schema"
    assert payload["text"]["format"]["name"] == "grok_pulse_topic"
    assert payload["text"]["format"]["strict"] is True
    assert "headline" in payload["text"]["format"]["schema"]["required"]
    roles = [item["role"] for item in payload["input"]]
    assert roles == ["system", "user"]
    user = payload["input"][1]["content"]
    assert "HBM memory" in user
    assert "HBM" in user
    assert "@SKHynix" in user
    assert "2026-12-02 through 2026-12-08" in user


def test_payload_omits_handle_filter_when_empty():
    payload = build_responses_payload(
        TopicSpec(name="AI agents"),
        briefing_date=WHEN,
        lookback_days=7,
        max_turns=4,
    )
    assert "allowed_x_handles" not in payload["tools"][1]
    assert "No handle filter" in payload["input"][1]["content"]
    assert "(none)" in payload["input"][1]["content"]


def test_mock_transport_posts_the_built_payload():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=response_payload())

    client = XAIClient("secret-key", transport=httpx.MockTransport(handler), retries=0)
    brief, _usage = client.research(
        SPEC,
        model="grok-4.7",
        briefing_date=WHEN,
        lookback_days=7,
        max_turns=4,
    )
    client.close()
    assert seen["url"] == "https://api.x.ai/v1/responses"
    assert seen["auth"] == "Bearer secret-key"
    assert seen["body"]["tools"][1]["allowed_x_handles"] == ["SKHynix"]
    assert "search_parameters" not in seen["body"]
    assert brief.topic == "HBM memory"
    assert brief.x_handles == ["SKHynix"]


@respx.mock
def test_retries_on_429_then_succeeds_and_honors_retry_after():
    route = respx.post("https://api.x.ai/v1/responses").mock(
        side_effect=[
            httpx.Response(
                429, json={"error": {"message": "slow down"}}, headers={"Retry-After": "1"}
            ),
            httpx.Response(500, text="upstream blew up"),
            httpx.Response(200, json=response_payload(usage={"input_tokens": 3})),
        ]
    )
    slept: list[float] = []
    retries: list[tuple[int, float]] = []
    client = XAIClient(
        "k",
        retries=2,
        sleep=slept.append,
        on_retry=lambda attempt, delay, _exc: retries.append((attempt, delay)),
    )
    _brief, usage = client.research(
        TopicSpec("AI agents"),
        model="grok-4.1",
        briefing_date=WHEN,
        lookback_days=1,
        max_turns=2,
    )
    client.close()
    assert route.call_count == 3
    assert slept == [1.0, 1.0]
    assert [item[0] for item in retries] == [1, 2]
    assert usage is not None
    assert usage.input_tokens == 3
    posted = json.loads(route.calls[0].request.content)
    assert posted["model"] == "grok-4.1"
    assert posted["tools"][1]["from_date"] == "2026-12-08"
    assert posted["tools"][1]["to_date"] == "2026-12-09"


@respx.mock
def test_auth_and_client_errors_are_not_retried():
    route = respx.post("https://api.x.ai/v1/responses").mock(
        return_value=httpx.Response(401, json={"error": {"message": "invalid key"}})
    )
    client = XAIClient("bad", retries=3, sleep=lambda _s: pytest.fail("slept"))
    with pytest.raises(PulseAPIError, match="401") as caught:
        client.post_responses({"model": "grok-4.7"})
    client.close()
    assert route.call_count == 1
    assert caught.value.status_code == 401
    assert "XAI_API_KEY" in str(caught.value)


@respx.mock
def test_410_mentions_the_retired_live_search_path():
    respx.post("https://api.x.ai/v1/responses").mock(
        return_value=httpx.Response(
            410,
            json={"error": {"message": "Live search is deprecated"}},
        )
    )
    client = XAIClient("k", retries=1, sleep=lambda _s: pytest.fail("slept"))
    with pytest.raises(PulseAPIError, match="web_search") as caught:
        client.post_responses({})
    client.close()
    assert "search_parameters" in str(caught.value)


@respx.mock
def test_timeout_retries_then_raises():
    respx.post("https://api.x.ai/v1/responses").mock(side_effect=httpx.ReadTimeout("timed out"))
    slept: list[float] = []
    client = XAIClient("k", retries=1, sleep=slept.append)
    with pytest.raises(PulseTimeoutError):
        client.post_responses({})
    client.close()
    assert slept == [0.5]


@respx.mock
def test_connect_error_is_not_retried_when_retries_are_zero():
    respx.post("https://api.x.ai/v1/responses").mock(side_effect=httpx.ConnectError("refused"))
    client = XAIClient("k", retries=0)
    with pytest.raises(PulseTransportError, match="refused"):
        client.post_responses({})
    client.close()


@respx.mock
def test_retry_budget_exhausted_on_500():
    route = respx.post("https://api.x.ai/v1/responses").mock(
        return_value=httpx.Response(503, json={"message": "unavailable"})
    )
    client = XAIClient("k", retries=1, sleep=lambda _s: None)
    with pytest.raises(PulseAPIError, match="503") as caught:
        client.post_responses({})
    client.close()
    assert route.call_count == 2
    assert "unavailable" in str(caught.value)


@respx.mock
def test_non_json_success_and_unparseable_briefing():
    respx.post("https://api.x.ai/v1/responses").mock(
        return_value=httpx.Response(200, text="<html>")
    )
    client = XAIClient("k", retries=0)
    with pytest.raises(PulseParseError, match="not JSON"):
        client.post_responses({})
    client.close()

    respx.post("https://api.x.ai/v1/responses").mock(
        return_value=httpx.Response(200, json={"status": "completed", "output": []})
    )
    client = XAIClient("k", retries=0)
    with pytest.raises(PulseParseError, match="did not include"):
        client.research(
            TopicSpec("AI agents"),
            model="grok-4.7",
            briefing_date=WHEN,
            lookback_days=7,
            max_turns=1,
        )
    client.close()


def test_empty_api_key_is_rejected():
    with pytest.raises(PulseAPIError, match="empty"):
        XAIClient("  ")


def test_context_manager_closes():
    client = XAIClient("k", transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})))
    with client:
        assert client._http.is_closed is False
    assert client._http.is_closed is True
