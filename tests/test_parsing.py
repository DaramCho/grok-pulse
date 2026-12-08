"""Response parsing, citation merge, and usage extraction."""

from __future__ import annotations

import json

import pytest

from grok_pulse.errors import PulseParseError
from grok_pulse.models import Source, ToolUsage
from grok_pulse.parsing import (
    classify_url,
    extract_output_text,
    extract_tool_usage,
    merge_sources,
    parse_json_object,
    parse_topic_response,
    sum_tool_usage,
)
from tests.conftest import response_payload, sample_usage, topic_body


def _parse(payload: dict):
    return parse_topic_response(
        payload,
        topic="AI agents",
        keywords=["coding agents"],
        x_handles=["OpenAI"],
    )


def test_output_array_json_merges_citations_and_overrides_kind():
    brief, usage = _parse(response_payload())
    assert usage is None
    assert brief.topic == "AI agents"
    assert brief.keywords == ["coding agents"]
    assert brief.x_handles == ["OpenAI"]
    urls = [source.url for source in brief.sources]
    assert "https://example.com/dev" in urls
    assert "https://example.com/from-text" in urls
    assert "https://example.com/cited" in urls
    assert "https://docs.x.ai/" in urls
    assert "https://x.com/OpenAI/status/99" in urls
    by_url = {source.url: source for source in brief.sources}
    assert by_url["https://twitter.com/someone"].kind == "x"
    assert by_url["https://x.com/OpenAI/status/99"].kind == "x"
    assert by_url["https://x.com/OpenAI/status/99"].title is None
    assert by_url["https://docs.x.ai/"].title == "xAI docs"
    assert by_url["https://example.com/dev"].title == "Dev page"
    assert brief.key_developments[0].source_urls == ["https://example.com/dev"]


def test_output_text_field_is_preferred_and_search_sources_are_kept():
    text = json.dumps(topic_body())
    payload = response_payload(
        "not the body",
        include_output_text=True,
        search_sources=[{"url": "https://www.anthropic.com/news", "title": "Anthropic News"}],
    )
    payload["output_text"] = text
    brief, _usage = _parse(payload)
    assert brief.headline.startswith("Agents")
    urls = {source.url for source in brief.sources}
    assert "https://www.anthropic.com/news" in urls


def test_fenced_json_and_preamble():
    raw = topic_body()
    fenced = "```json\n" + json.dumps(raw) + "\n```"
    assert parse_json_object(fenced)["headline"] == raw["headline"]
    preamble = "Here is the briefing:\n" + json.dumps(raw)
    assert parse_json_object(preamble)["summary"] == raw["summary"]
    brief, _usage = _parse(response_payload(fenced, citations=[], annotations=[]))
    assert brief.headline == raw["headline"]


def test_duplicate_urls_collapse_and_trailing_slash_matches():
    primary = [Source(url="https://example.com/a/", title=None, kind="web")]
    extra = [Source(url="https://example.com/a", title="Kept", kind="web")]
    merged = merge_sources(primary, extra)
    assert len(merged) == 1
    assert merged[0].title == "Kept"
    assert merged[0].url == "https://example.com/a/"


def test_non_http_and_blank_sources_are_dropped():
    body = topic_body()
    body["sources"] = [
        {"url": "", "title": "", "kind": "unknown"},
        {"url": "not-a-url", "title": "nope", "kind": "web"},
        {"url": "https://example.com/ok", "title": "   ", "kind": "web"},
    ]
    brief, _usage = _parse(response_payload(json.dumps(body), citations=[], annotations=[]))
    urls = [source.url for source in brief.sources]
    assert "https://example.com/ok" in urls
    assert all(url.startswith("http") for url in urls)


def test_empty_optional_post_fields_become_null():
    body = topic_body()
    body["x_discussion"]["notable_posts"][0]["url"] = ""
    body["x_discussion"]["notable_posts"][0]["engagement"] = "  "
    brief, _usage = _parse(response_payload(json.dumps(body), citations=[], annotations=[]))
    post = brief.x_discussion.notable_posts[0]
    assert post.url is None
    assert post.engagement is None


def test_malformed_json_and_schema_errors():
    with pytest.raises(PulseParseError, match="not return JSON"):
        _parse(response_payload("hello there", citations=[], annotations=[]))
    body = topic_body()
    body["x_discussion"]["sentiment"] = "thrilled"
    with pytest.raises(PulseParseError, match="sentiment"):
        _parse(response_payload(json.dumps(body), citations=[], annotations=[]))


def test_missing_text_and_api_error_object():
    with pytest.raises(PulseParseError, match="did not include"):
        _parse({"status": "incomplete", "output": []})
    with pytest.raises(PulseParseError, match="overloaded"):
        _parse({"error": {"message": "overloaded"}})


def test_usage_aliases_and_sum():
    payload = response_payload(
        usage={
            "prompt_tokens": 15,
            "completion_tokens": 5,
            "server_side_tool_usage_details": {"x_posts_fetched": 3},
        }
    )
    usage = extract_tool_usage(payload)
    assert usage is not None
    assert usage.input_tokens == 15
    assert usage.output_tokens == 5
    assert usage.x_posts_fetched == 3
    assert usage.web_search_calls is None
    other = ToolUsage.model_validate(
        {
            "input_tokens": 5,
            "output_tokens": None,
            "web_search_calls": 2,
            "x_search_calls": None,
            "x_posts_fetched": 1,
            "x_users_fetched": None,
        }
    )
    total = sum_tool_usage([usage, other, None])
    assert total is not None
    assert total.input_tokens == 20
    assert total.output_tokens == 5
    assert total.web_search_calls == 2
    assert total.x_posts_fetched == 4
    assert sum_tool_usage([None, None]) is None
    assert extract_tool_usage({"usage": {}}) is None


def test_classify_url_hosts():
    assert classify_url("https://x.com/OpenAI") == "x"
    assert classify_url("https://mobile.twitter.com/OpenAI") == "x"
    assert classify_url("https://www.example.com/a") == "web"
    assert classify_url("not a url") == "unknown"


def test_extract_output_text_joins_message_chunks():
    payload = {
        "output": [
            {"type": "web_search_call", "action": {}},
            {
                "type": "message",
                "content": [
                    {"type": "output_text", "text": " { "},
                    {"type": "reasoning", "text": "skip"},
                    {"type": "output_text", "text": "} "},
                ],
            },
        ]
    }
    assert extract_output_text(payload) == " { \n} "
    assert extract_output_text({"output_text": "  ready  "}) == "  ready  "


def test_sample_usage_shape_is_parsed_on_the_full_payload():
    _brief, usage = _parse(response_payload(usage=sample_usage()))
    assert usage is not None
    assert usage.x_search_calls == 2
    assert usage.x_users_fetched == 1
