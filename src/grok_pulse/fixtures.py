"""Bundled sample Responses API payloads for dry-run and demo mode.

Known topics (``AI agents``, ``HBM memory``) load a canned body. Any other
topic gets a clearly labeled generic sample so the CLI still renders a
full briefing with zero network calls.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any

from grok_pulse.config import TopicSpec


def topic_key(name: str) -> str:
    return " ".join(name.casefold().split())


@lru_cache(maxsize=1)
def _catalog() -> dict[str, Any]:
    raw = files("grok_pulse").joinpath("data/fixtures.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise RuntimeError("fixtures.json is not an object")
    return data


def known_topics() -> list[str]:
    return sorted(_catalog())


def fixture_payload(spec: TopicSpec) -> dict[str, Any]:
    """Return a Responses-API-shaped payload for ``spec``."""
    entry = _catalog().get(topic_key(spec.name))
    if entry is None:
        entry = _generic_entry(spec)
    return wrap_fixture(entry)


def wrap_fixture(entry: dict[str, Any]) -> dict[str, Any]:
    """Wrap a fixture entry in the response shape the parser expects."""
    topic = entry["topic"]
    text = json.dumps(topic, ensure_ascii=False)
    annotations = [
        {
            "type": "url_citation",
            "url": item["url"],
            "title": item.get("title") or "",
            "start_index": 0,
            "end_index": 0,
        }
        for item in entry.get("annotations") or []
    ]
    sources = [
        {"type": "url", "url": item["url"], "title": item.get("title") or ""}
        for item in entry.get("search_sources") or []
    ]
    return {
        "id": "resp_fixture",
        "object": "response",
        "status": "completed",
        "model": "grok-4.7",
        "output": [
            {
                "type": "web_search_call",
                "status": "completed",
                "action": {
                    "type": "search",
                    "query": "fixture",
                    "sources": sources,
                },
            },
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": text,
                        "annotations": annotations,
                    }
                ],
            },
        ],
        "citations": list(entry.get("citations") or []),
        "usage": {
            "input_tokens": 800,
            "output_tokens": 400,
            "server_side_tool_usage_details": {
                "web_search_calls": 1,
                "x_search_calls": 1,
                "x_posts_fetched": 6,
                "x_users_fetched": 0,
            },
        },
    }


def _generic_entry(spec: TopicSpec) -> dict[str, Any]:
    handle = spec.x_handles[0] if spec.x_handles else "grok"
    keyword = spec.keywords[0] if spec.keywords else spec.name
    post_url = f"https://x.com/{handle}"
    page_url = "https://x.ai/news"
    return {
        "topic": {
            "headline": f"{spec.name}: illustrative sample, not a live search",
            "summary": (
                f"This dry-run entry for {spec.name} is bundled sample data. "
                f"It shows the briefing shape grok-pulse fills from Grok when "
                f"XAI_API_KEY is set. Keyword in view: {keyword}. "
                "Nothing here was fetched from X or the web."
            ),
            "key_developments": [
                {
                    "title": f"What a live run would research about {spec.name}",
                    "detail": (
                        "A live run calls the xAI Responses API with web_search and "
                        "x_search, then replaces this paragraph with sourced developments "
                        f"for {spec.name}. This sentence is a placeholder."
                    ),
                    "source_urls": [page_url],
                }
            ],
            "x_discussion": {
                "sentiment": "neutral",
                "summary": (
                    f"Sample discussion only. A live run would summarize recent posts "
                    f"about {spec.name}" + (f", preferring @{handle}." if spec.x_handles else ".")
                ),
                "notable_posts": [
                    {
                        "author": handle,
                        "summary": "Placeholder post included so the dry-run has a complete X section.",
                        "url": post_url,
                        "engagement": "sample",
                    }
                ],
            },
            "market_signals": [
                {
                    "signal": "No live market read in demo mode",
                    "detail": (
                        f"Set XAI_API_KEY and rerun without --dry-run for a sourced take on {spec.name}."
                    ),
                    "direction": "unclear",
                }
            ],
            "sources": [
                {"url": page_url, "title": "xAI news", "kind": "web"},
                {"url": post_url, "title": f"@{handle} on X", "kind": "x"},
            ],
        },
        "citations": [page_url, post_url],
        "annotations": [{"url": post_url, "title": "1"}],
        "search_sources": [{"url": page_url, "title": "xAI news"}],
    }
