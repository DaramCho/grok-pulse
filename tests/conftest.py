"""Shared builders for Responses API payloads."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from grok_pulse.config import RunOptions, TopicSpec


def topic_body() -> dict:
    return {
        "headline": "Agents get a review step",
        "summary": "Teams want a checkpoint. See [the note](https://example.com/from-text).",
        "key_developments": [
            {
                "title": "Review before merge",
                "detail": "The sample development stops for a human.",
                "source_urls": ["https://example.com/dev"],
            }
        ],
        "x_discussion": {
            "sentiment": "mixed",
            "summary": "Builders are split on unattended runs.",
            "notable_posts": [
                {
                    "author": "someone",
                    "summary": "A short post about review gates.",
                    "url": "https://x.com/someone/status/1",
                    "engagement": "10 replies",
                }
            ],
        },
        "market_signals": [
            {
                "signal": "Usage budgets",
                "detail": "Seats are no longer the whole story.",
                "direction": "up",
            }
        ],
        "sources": [
            {"url": "https://example.com/dev", "title": "Dev page", "kind": "web"},
            {"url": "https://twitter.com/someone", "title": "Thread", "kind": "web"},
        ],
    }


def response_payload(
    text: str | None = None,
    *,
    annotations: list[dict] | None = None,
    citations: list | None = None,
    search_sources: list[dict] | None = None,
    usage: dict | None = None,
    status: str = "completed",
    include_output_text: bool = False,
) -> dict:
    if text is None:
        text = json.dumps(topic_body())
    payload: dict = {
        "id": "resp_test",
        "object": "response",
        "status": status,
        "model": "grok-4.7",
        "output": [
            {
                "type": "web_search_call",
                "status": "completed",
                "action": {"type": "search", "query": "agents", "sources": search_sources or []},
            },
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": text,
                        "annotations": annotations
                        or [
                            {
                                "type": "url_citation",
                                "url": "https://x.com/OpenAI/status/99",
                                "title": "1",
                                "start_index": 0,
                                "end_index": 10,
                            }
                        ],
                    }
                ],
            },
        ],
        "citations": citations
        if citations is not None
        else ["https://example.com/cited", {"url": "https://docs.x.ai/", "title": "xAI docs"}],
    }
    if include_output_text:
        payload["output_text"] = text
    if usage is not None:
        payload["usage"] = usage
    return payload


def sample_usage(**overrides: int) -> dict:
    details = {
        "web_search_calls": 1,
        "x_search_calls": 2,
        "x_posts_fetched": 8,
        "x_users_fetched": 1,
    }
    details.update(overrides)
    return {
        "input_tokens": 100,
        "output_tokens": 40,
        "server_side_tool_usage_details": details,
    }


def make_options(tmp_path: Path, **overrides: object) -> RunOptions:
    base = dict(
        topics=(TopicSpec(name="AI agents", keywords=("coding agents",), x_handles=("OpenAI",)),),
        model="grok-4.7",
        lookback_days=7,
        output_dir=tmp_path,
        output_format="both",
        briefing_date=date(2026, 12, 8),
        mode="dry-run",
        demo_notice=None,
        timeout_seconds=30,
        retries=0,
        max_turns=4,
        base_url="https://api.x.ai/v1",
        api_key=None,
    )
    base.update(overrides)
    return RunOptions(**base)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep CLI snapshots free of ANSI codes."""
    monkeypatch.setenv("NO_COLOR", "1")


@pytest.fixture
def runner():
    from typer.testing import CliRunner

    return CliRunner()
