"""xAI Responses API client.

Live search on ``POST /v1/chat/completions`` (``search_parameters``) was
removed and now fails. grok-pulse calls ``POST /v1/responses`` with the
server-side tools documented at
https://docs.x.ai/developers/tools/web-search and
https://docs.x.ai/developers/tools/x-search:

* ``web_search`` for the open web
* ``x_search`` for posts on X, with ``from_date`` / ``to_date`` and
  optional ``allowed_x_handles``

``to_date`` is exclusive: xAI applies posts from 00:00 UTC on
``from_date`` up to, but not including, ``to_date``. The structured
briefing is requested with ``text.format`` ``json_schema``, which the
structured-outputs guide allows together with agent tools.

The recommended model as of the December 2026 docs is ``grok-4.7``.
Override it with ``--model``, ``GROK_PULSE_MODEL``, or ``XAI_MODEL``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import httpx

from grok_pulse.config import DEFAULT_BASE_URL, DEFAULT_MODEL, TopicSpec
from grok_pulse.errors import PulseAPIError, PulseParseError, PulseTimeoutError, PulseTransportError
from grok_pulse.models import TOPIC_RESPONSE_SCHEMA, ToolUsage, TopicBrief
from grok_pulse.parsing import parse_topic_response

RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})
_BACKOFF_BASE_SECONDS = 0.5
_BACKOFF_CAP_SECONDS = 8.0

Sleep = Callable[[float], None]
RetryHook = Callable[[int, float, Exception], None]


def x_search_window(briefing_date: date, lookback_days: int) -> tuple[date, date]:
    """Inclusive briefing window mapped onto xAI's exclusive ``to_date``.

    A lookback of 7 on 2026-12-08 covers 2026-12-02 through 2026-12-08.
    The tool parameters are ``from_date=2026-12-02`` and
    ``to_date=2026-12-09`` because ``to_date`` is not included.
    """
    if lookback_days < 1:
        raise ValueError("lookback_days must be >= 1")
    start = briefing_date - timedelta(days=lookback_days - 1)
    end_exclusive = briefing_date + timedelta(days=1)
    return start, end_exclusive


def build_responses_payload(
    spec: TopicSpec,
    *,
    model: str = DEFAULT_MODEL,
    briefing_date: date,
    lookback_days: int,
    max_turns: int,
) -> dict[str, Any]:
    """Build the JSON body for ``POST /v1/responses``."""
    start, end_exclusive = x_search_window(briefing_date, lookback_days)
    x_tool: dict[str, Any] = {
        "type": "x_search",
        "from_date": start.isoformat(),
        "to_date": end_exclusive.isoformat(),
    }
    if spec.x_handles:
        x_tool["allowed_x_handles"] = list(spec.x_handles)
    return {
        "model": model,
        "input": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _user_prompt(
                    spec,
                    start=start,
                    end_inclusive=briefing_date,
                ),
            },
        ],
        "tools": [{"type": "web_search"}, x_tool],
        "tool_choice": "auto",
        "max_turns": max_turns,
        "include": ["web_search_call.action.sources"],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "grok_pulse_topic",
                "strict": True,
                "schema": TOPIC_RESPONSE_SCHEMA,
            }
        },
    }


class XAIClient:
    """Synchronous client. Pass ``transport`` or rely on respx in tests.

    ``retries`` is the number of retries after the first attempt. A 429
    or a timeout waits ``0.5 * 2**attempt`` seconds, capped at 8, or the
    ``Retry-After`` header when it is a small integer. Auth and schema
    errors are not retried.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 180.0,
        retries: int = 2,
        transport: httpx.BaseTransport | None = None,
        sleep: Sleep = time.sleep,
        on_retry: RetryHook | None = None,
    ) -> None:
        if not api_key.strip():
            raise PulseAPIError("XAI_API_KEY is empty.")
        self.retries = retries
        self._sleep = sleep
        self._on_retry = on_retry
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(timeout),
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> XAIClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def research(
        self,
        spec: TopicSpec,
        *,
        model: str,
        briefing_date: date,
        lookback_days: int,
        max_turns: int,
    ) -> tuple[TopicBrief, ToolUsage | None]:
        payload = build_responses_payload(
            spec,
            model=model,
            briefing_date=briefing_date,
            lookback_days=lookback_days,
            max_turns=max_turns,
        )
        body = self.post_responses(payload)
        try:
            return parse_topic_response(
                body,
                topic=spec.name,
                keywords=list(spec.keywords),
                x_handles=list(spec.x_handles),
            )
        except PulseParseError:
            raise

    def post_responses(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST ``/responses`` and return the decoded JSON object."""
        attempts = self.retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            response: httpx.Response | None = None
            try:
                response = self._http.post("/responses", json=payload)
            except httpx.TimeoutException as exc:
                last_error = PulseTimeoutError(f"xAI request timed out ({exc.__class__.__name__}).")
            except httpx.TransportError as exc:
                last_error = PulseTransportError(f"Could not reach the xAI API: {exc}")
            else:
                if response.status_code < 400:
                    return _decode_json(response)
                error = _api_error(response)
                if response.status_code not in RETRYABLE_STATUS:
                    raise error
                last_error = error
            if attempt < attempts - 1:
                delay = _retry_delay(attempt, _retry_after(response))
                if self._on_retry is not None:
                    assert last_error is not None
                    self._on_retry(attempt + 1, delay, last_error)
                self._sleep(delay)
        assert last_error is not None
        raise last_error


def _decode_json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except json.JSONDecodeError as exc:
        raise PulseParseError("xAI returned a 200 response that was not JSON.") from exc
    if not isinstance(body, dict):
        raise PulseParseError("xAI returned JSON that was not an object.")
    return body


def _api_error(response: httpx.Response) -> PulseAPIError:
    text = response.text[:500]
    message = _message_from_body(text) or f"HTTP {response.status_code}"
    hint = _status_hint(response.status_code, message)
    return PulseAPIError(
        f"xAI API error (HTTP {response.status_code}): {message}.{hint}",
        status_code=response.status_code,
        body=text,
    )


def _message_from_body(text: str) -> str | None:
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        stripped = " ".join(text.split())
        return stripped or None
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"].strip()
        if isinstance(error, str):
            return error.strip()
        if isinstance(body.get("message"), str):
            return body["message"].strip()
    return None


def _status_hint(status: int, message: str) -> str:
    if status in {401, 403}:
        return " Check that XAI_API_KEY is a valid xAI key."
    lowered = message.lower()
    if status == 410 or "live search" in lowered or "search_parameters" in lowered:
        return (
            " Live search via search_parameters is retired; grok-pulse uses "
            "POST /v1/responses with web_search and x_search."
        )
    if status == 429:
        return " The request was rate limited."
    return ""


def _retry_after(response: httpx.Response | None) -> float | None:
    if response is None:
        return None
    raw = response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        return None
    if seconds < 0:
        return None
    return min(seconds, _BACKOFF_CAP_SECONDS)


def _retry_delay(attempt: int, retry_after: float | None) -> float:
    backoff = min(_BACKOFF_CAP_SECONDS, _BACKOFF_BASE_SECONDS * (2**attempt))
    if retry_after is None:
        return backoff
    return min(_BACKOFF_CAP_SECONDS, max(backoff, retry_after))


_SYSTEM_PROMPT = """You are the research editor for grok-pulse, a daily technology and market briefing.

Before you answer, use the web_search and x_search tools. Ground every claim in what those tools return. If the tools are thin on a point, say the evidence is thin. Never invent URLs, prices, dates, quotes, or engagement counts.

The user message names the topic and the inclusive date window. Stay inside that window.

Respond with a single JSON object matching the schema. No markdown, no prose outside the JSON.
- headline: one sentence a busy reader can skim.
- summary: 2-4 sentences on what changed and why it matters.
- key_developments: the few developments that actually moved the story. Put tool URLs in source_urls.
- x_discussion.sentiment: one of positive, negative, mixed, neutral, cautious.
- notable_posts: real posts from the tool results. Use an empty string for url or engagement when you do not have one. author is the handle without @.
- market_signals.direction: one of up, down, flat, unclear.
- sources: pages and posts you relied on. kind is "x" for x.com or twitter.com URLs and "web" otherwise. title may be an empty string.
"""


def _user_prompt(spec: TopicSpec, *, start: date, end_inclusive: date) -> str:
    keywords = ", ".join(spec.keywords) if spec.keywords else "(none)"
    if spec.x_handles:
        handles = ", ".join(f"@{handle}" for handle in spec.x_handles)
        handle_line = f"X handles to prefer, already passed as allowed_x_handles: {handles}."
    else:
        handle_line = "No handle filter. Search X broadly for this topic."
    return (
        f"Topic: {spec.name}\n"
        f"Extra keywords: {keywords}\n"
        f"{handle_line}\n"
        f"Inclusive window: {start.isoformat()} through {end_inclusive.isoformat()} (UTC).\n"
        "Write today's briefing for this topic only."
    )
