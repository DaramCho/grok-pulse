"""Turn a Responses API payload into a topic briefing and citation list."""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from pydantic import ValidationError

from grok_pulse.errors import PulseParseError
from grok_pulse.models import Source, ToolUsage, TopicBrief, TopicDraft

_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_LINK_RE = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
_X_HOSTS = {"x.com", "twitter.com", "mobile.twitter.com"}


def parse_topic_response(
    payload: dict, *, topic: str, keywords: list[str], x_handles: list[str]
) -> tuple[TopicBrief, ToolUsage | None]:
    """Parse one Responses API body into a :class:`TopicBrief`.

    Citations are collected from the model's ``sources``, from
    ``output_text`` annotations, from a top-level ``citations`` array,
    from ``web_search_call`` sources, and from markdown links in the text.
    URLs are de-duplicated. The host decides ``kind``: ``x.com`` and
    ``twitter.com`` are ``x``, everything else with a host is ``web``.
    """
    if not isinstance(payload, dict):
        raise PulseParseError("xAI response was not a JSON object.")
    if payload.get("error"):
        message = _error_message(payload["error"]) or "xAI returned an error payload."
        raise PulseParseError(message)
    text = extract_output_text(payload)
    if not text.strip():
        status = payload.get("status") or "unknown"
        raise PulseParseError(f"xAI response did not include briefing text (status {status}).")
    try:
        raw = parse_json_object(text)
    except (json.JSONDecodeError, ValueError) as exc:
        snippet = text.strip().replace("\n", " ")[:180]
        raise PulseParseError(f"Model did not return JSON ({exc}). Snippet: {snippet}") from exc
    try:
        draft = TopicDraft.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(part) for part in first["loc"]) or "topic"
        raise PulseParseError(f"Briefing JSON failed validation at {loc}: {first['msg']}") from exc
    citations = extract_citations(payload, text)
    sources = merge_sources(_clean_sources(draft.sources), citations)
    brief = TopicBrief(
        topic=topic,
        keywords=list(keywords),
        x_handles=list(x_handles),
        headline=draft.headline.strip(),
        summary=draft.summary.strip(),
        key_developments=draft.key_developments,
        x_discussion=draft.x_discussion,
        market_signals=draft.market_signals,
        sources=sources,
    )
    return brief, extract_tool_usage(payload)


def extract_output_text(payload: dict) -> str:
    """Prefer the convenience ``output_text`` field, then message content."""
    convenience = payload.get("output_text")
    if isinstance(convenience, str) and convenience.strip():
        return convenience
    chunks: list[str] = []
    for item in payload.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for content in item.get("content") or []:
            if isinstance(content, dict) and content.get("type") == "output_text":
                text = content.get("text")
                if isinstance(text, str) and text.strip():
                    chunks.append(text)
    return "\n".join(chunks)


def parse_json_object(text: str) -> dict:
    """Parse a JSON object, tolerating a markdown fence or a short preamble."""
    stripped = text.strip()
    fence = _FENCE_RE.search(stripped)
    candidate = fence.group(1) if fence else stripped
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end <= start:
            raise
        value = json.loads(candidate[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("briefing JSON must be an object")
    return value


def extract_citations(payload: dict, text: str) -> list[Source]:
    """Collect citation URLs from the places the Responses API documents."""
    found: list[Source] = []
    for item in payload.get("citations") or []:
        found.extend(_sources_from_citation(item))
    for item in payload.get("output") or []:
        if not isinstance(item, dict):
            continue
        item_type = item.get("type")
        if item_type == "message":
            for content in item.get("content") or []:
                if not isinstance(content, dict):
                    continue
                for annotation in content.get("annotations") or []:
                    found.extend(_sources_from_annotation(annotation))
        elif item_type == "web_search_call":
            action = item.get("action") if isinstance(item.get("action"), dict) else {}
            for source in action.get("sources") or item.get("sources") or []:
                found.extend(_sources_from_citation(source))
    for match in _LINK_RE.finditer(text):
        found.append(Source(url=match.group(1), title=None, kind=classify_url(match.group(1))))
    return found


def merge_sources(primary: list[Source], extra: list[Source]) -> list[Source]:
    """Keep the first occurrence of each URL and fill a missing title later."""
    order: list[str] = []
    by_url: dict[str, Source] = {}
    for source in [*primary, *extra]:
        url = source.url.strip()
        if not url.startswith(("http://", "https://")):
            continue
        key = _url_key(url)
        kind = classify_url(url)
        title = _clean_title(source.title)
        if key not in by_url:
            order.append(key)
            by_url[key] = Source(url=url, title=title, kind=kind)
            continue
        current = by_url[key]
        if current.title is None and title:
            by_url[key] = current.model_copy(update={"title": title})
    return [by_url[key] for key in order]


def extract_tool_usage(payload: dict) -> ToolUsage | None:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    details = usage.get("server_side_tool_usage_details")
    if not isinstance(details, dict):
        details = {}
    tool_usage = ToolUsage(
        input_tokens=_as_int(usage.get("input_tokens", usage.get("prompt_tokens"))),
        output_tokens=_as_int(usage.get("output_tokens", usage.get("completion_tokens"))),
        web_search_calls=_as_int(details.get("web_search_calls")),
        x_search_calls=_as_int(details.get("x_search_calls")),
        x_posts_fetched=_as_int(details.get("x_posts_fetched")),
        x_users_fetched=_as_int(details.get("x_users_fetched")),
    )
    if all(value is None for value in tool_usage.model_dump().values()):
        return None
    return tool_usage


def sum_tool_usage(parts: list[ToolUsage | None]) -> ToolUsage | None:
    present = [part for part in parts if part is not None]
    if not present:
        return None
    totals: dict[str, int | None] = {}
    for field in ToolUsage.model_fields:
        values = [getattr(part, field) for part in present if getattr(part, field) is not None]
        totals[field] = sum(values) if values else None
    return ToolUsage.model_validate(totals)


def classify_url(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host in _X_HOSTS or host.endswith(".x.com"):
        return "x"
    if host:
        return "web"
    return "unknown"


def _clean_sources(sources: list[Source]) -> list[Source]:
    cleaned: list[Source] = []
    for source in sources:
        url = source.url.strip()
        if not url:
            continue
        cleaned.append(Source(url=url, title=_clean_title(source.title), kind=classify_url(url)))
    return cleaned


def _sources_from_citation(item: object) -> list[Source]:
    if isinstance(item, str):
        url = item.strip()
        if url.startswith(("http://", "https://")):
            return [Source(url=url, title=None, kind=classify_url(url))]
        return []
    if isinstance(item, dict):
        url = item.get("url") or item.get("link")
        if not isinstance(url, str):
            return []
        title = item.get("title")
        return [
            Source(
                url=url.strip(),
                title=title if isinstance(title, str) else None,
                kind=classify_url(url),
            )
        ]
    return []


def _sources_from_annotation(annotation: object) -> list[Source]:
    if not isinstance(annotation, dict):
        return []
    if annotation.get("type") not in {None, "url_citation"}:
        return []
    return _sources_from_citation(annotation)


def _clean_title(title: str | None) -> str | None:
    if title is None:
        return None
    cleaned = " ".join(title.split())
    if not cleaned or cleaned.isdigit():
        return None
    return cleaned


def _url_key(url: str) -> str:
    return url.strip().rstrip("/")


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _error_message(error: object) -> str | None:
    if isinstance(error, str) and error.strip():
        return error.strip()
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    return None
