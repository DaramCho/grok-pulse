"""Briefing documents and the JSON the model is asked to return.

The file written to disk is a :class:`Briefing`. The model returns one
:class:`TopicDraft` per topic; grok-pulse fills in the topic name, the
run metadata, and any citation URLs the Responses API attached.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1.0"

Sentiment = Literal["positive", "negative", "mixed", "neutral", "cautious"]
Direction = Literal["up", "down", "flat", "unclear"]
SourceKind = Literal["web", "x", "unknown"]
OutputFormat = Literal["md", "json", "both"]
RunMode = Literal["live", "dry-run"]


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class Development(BaseModel):
    """One concrete development inside a topic briefing."""

    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    source_urls: list[str] = Field(default_factory=list)

    @field_validator("source_urls")
    @classmethod
    def drop_blank_urls(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]


class NotablePost(BaseModel):
    """A post on X that the briefing calls out."""

    model_config = ConfigDict(extra="ignore")

    author: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    url: str | None = None
    engagement: str | None = None

    @field_validator("url", "engagement")
    @classmethod
    def blank_optional(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class XDiscussion(BaseModel):
    """Sentiment and notable posts from X for one topic."""

    model_config = ConfigDict(extra="ignore")

    sentiment: Sentiment
    summary: str = Field(min_length=1)
    notable_posts: list[NotablePost] = Field(default_factory=list)


class MarketSignal(BaseModel):
    """A market or industry signal tied to the topic."""

    model_config = ConfigDict(extra="ignore")

    signal: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    direction: Direction = "unclear"


class Source(BaseModel):
    """A citation URL, from the model or from API annotations."""

    model_config = ConfigDict(extra="ignore")

    url: str = ""
    title: str | None = None
    kind: SourceKind = "unknown"

    @field_validator("title")
    @classmethod
    def blank_title(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @field_validator("url")
    @classmethod
    def strip_url(cls, value: str) -> str:
        return value.strip()


class TopicBrief(BaseModel):
    """One topic inside the daily briefing file."""

    model_config = ConfigDict(extra="ignore")

    topic: str
    keywords: list[str] = Field(default_factory=list)
    x_handles: list[str] = Field(default_factory=list)
    headline: str
    summary: str
    key_developments: list[Development]
    x_discussion: XDiscussion
    market_signals: list[MarketSignal]
    sources: list[Source]


class ToolUsage(BaseModel):
    """Token and server-side tool counts reported by the Responses API."""

    model_config = ConfigDict(extra="ignore")

    input_tokens: int | None = None
    output_tokens: int | None = None
    web_search_calls: int | None = None
    x_search_calls: int | None = None
    x_posts_fetched: int | None = None
    x_users_fetched: int | None = None


class Briefing(BaseModel):
    """The document written to ``briefings/YYYY-MM-DD.json``."""

    model_config = ConfigDict(extra="ignore")

    schema_version: str = SCHEMA_VERSION
    generated_at: datetime
    briefing_date: date
    model: str
    mode: RunMode
    lookback_days: int
    topics: list[TopicBrief]
    tool_usage: ToolUsage | None = None


class TopicDraft(BaseModel):
    """Structured object the model returns for a single topic.

    Nullable strings are accepted because models sometimes emit ``null``
    even when the request schema asks for a string. Empty strings are
    treated as missing.
    """

    model_config = ConfigDict(extra="ignore")

    headline: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    key_developments: list[Development] = Field(min_length=1)
    x_discussion: XDiscussion
    market_signals: list[MarketSignal] = Field(min_length=1)
    sources: list[Source] = Field(default_factory=list)


# Sent as ``text.format.schema`` on ``POST /v1/responses``.
# additionalProperties is false and every property is required so strict
# structured outputs stay within the subset xAI documents.
TOPIC_RESPONSE_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "headline",
        "summary",
        "key_developments",
        "x_discussion",
        "market_signals",
        "sources",
    ],
    "properties": {
        "headline": {"type": "string", "minLength": 1},
        "summary": {"type": "string", "minLength": 1},
        "key_developments": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "detail", "source_urls"],
                "properties": {
                    "title": {"type": "string", "minLength": 1},
                    "detail": {"type": "string", "minLength": 1},
                    "source_urls": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "x_discussion": {
            "type": "object",
            "additionalProperties": False,
            "required": ["sentiment", "summary", "notable_posts"],
            "properties": {
                "sentiment": {
                    "type": "string",
                    "enum": ["positive", "negative", "mixed", "neutral", "cautious"],
                },
                "summary": {"type": "string", "minLength": 1},
                "notable_posts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["author", "summary", "url", "engagement"],
                        "properties": {
                            "author": {"type": "string", "minLength": 1},
                            "summary": {"type": "string", "minLength": 1},
                            "url": {"type": "string"},
                            "engagement": {"type": "string"},
                        },
                    },
                },
            },
        },
        "market_signals": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["signal", "detail", "direction"],
                "properties": {
                    "signal": {"type": "string", "minLength": 1},
                    "detail": {"type": "string", "minLength": 1},
                    "direction": {
                        "type": "string",
                        "enum": ["up", "down", "flat", "unclear"],
                    },
                },
            },
        },
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["url", "title", "kind"],
                "properties": {
                    "url": {"type": "string"},
                    "title": {"type": "string"},
                    "kind": {"type": "string", "enum": ["web", "x", "unknown"]},
                },
            },
        },
    },
}
