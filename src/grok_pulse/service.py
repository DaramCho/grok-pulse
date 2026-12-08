"""Run a live briefing or a fixture-backed dry run and write the files."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from grok_pulse.client import XAIClient
from grok_pulse.config import RunOptions, TopicSpec
from grok_pulse.errors import ConfigError
from grok_pulse.fixtures import fixture_payload
from grok_pulse.models import SCHEMA_VERSION, Briefing
from grok_pulse.parsing import parse_topic_response, sum_tool_usage
from grok_pulse.render import write_briefing

TopicHook = Callable[[int, int, TopicSpec], None]


def run_briefing(
    options: RunOptions,
    *,
    client: XAIClient | None = None,
    now: datetime | None = None,
    on_topic: TopicHook | None = None,
) -> tuple[Briefing, list[Path]]:
    """Research every topic, then write the briefing.

    Dry-run mode never constructs an HTTP client. Live mode requires an
    API key and uses ``client`` when a test passes one in.
    """
    generated_at = (
        (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    )
    topics = []
    usages = []
    total = len(options.topics)
    if options.mode == "dry-run":
        for index, spec in enumerate(options.topics, start=1):
            if on_topic is not None:
                on_topic(index, total, spec)
            brief, usage = parse_topic_response(
                fixture_payload(spec),
                topic=spec.name,
                keywords=list(spec.keywords),
                x_handles=list(spec.x_handles),
            )
            topics.append(brief)
            usages.append(usage)
        tool_usage = None
    else:
        if not options.api_key:
            raise ConfigError("Live mode requires XAI_API_KEY.")
        owns_client = client is None
        live = client or XAIClient(
            options.api_key,
            base_url=options.base_url,
            timeout=options.timeout_seconds,
            retries=options.retries,
        )
        try:
            for index, spec in enumerate(options.topics, start=1):
                if on_topic is not None:
                    on_topic(index, total, spec)
                brief, usage = live.research(
                    spec,
                    model=options.model,
                    briefing_date=options.briefing_date,
                    lookback_days=options.lookback_days,
                    max_turns=options.max_turns,
                )
                topics.append(brief)
                usages.append(usage)
        finally:
            if owns_client:
                live.close()
        tool_usage = sum_tool_usage(usages)
    briefing = Briefing(
        schema_version=SCHEMA_VERSION,
        generated_at=generated_at,
        briefing_date=options.briefing_date,
        model=options.model,
        mode="dry-run" if options.mode == "dry-run" else "live",
        lookback_days=options.lookback_days,
        topics=topics,
        tool_usage=tool_usage,
    )
    paths = write_briefing(briefing, options.output_dir, options.output_format)
    return briefing, paths
