"""Markdown, JSON, and the files the CLI writes."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from grok_pulse.models import SCHEMA_VERSION, Briefing
from grok_pulse.render import render_json, render_markdown
from grok_pulse.service import run_briefing
from tests.conftest import make_options


def _briefing(tmp_path):
    from grok_pulse.config import TopicSpec

    options = make_options(
        tmp_path,
        topics=(
            TopicSpec("AI agents", keywords=("coding agents",), x_handles=("OpenAI",)),
            TopicSpec("quantum widgets", keywords=("qubits",), x_handles=("grok",)),
        ),
    )
    fixed = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    briefing, paths = run_briefing(options, now=fixed)
    return briefing, paths


def test_dry_run_writes_markdown_and_json(tmp_path):
    briefing, paths = _briefing(tmp_path)
    assert briefing.mode == "dry-run"
    assert briefing.schema_version == SCHEMA_VERSION
    assert briefing.tool_usage is None
    assert briefing.generated_at == datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    assert [path.name for path in paths] == ["2026-12-08.md", "2026-12-08.json"]
    markdown = paths[0].read_text(encoding="utf-8")
    assert "# Grok Pulse — 2026-12-08" in markdown
    assert "Demo data" in markdown
    assert "## AI agents" in markdown
    assert "Coding agents are being bought as workflow" in markdown
    assert "Keywords: coding agents" in markdown
    assert "@OpenAI" in markdown
    assert "## quantum widgets" in markdown
    assert "qubits" in markdown
    assert "@grok" in markdown
    assert "### Sources" in markdown
    document = json.loads(paths[1].read_text(encoding="utf-8"))
    assert document["schema_version"] == "1.0"
    assert document["tool_usage"] is None
    assert document["topics"][0]["x_discussion"]["sentiment"] == "mixed"
    assert document["topics"][1]["headline"].startswith("quantum widgets")
    Briefing.model_validate(document)
    assert render_markdown(briefing) == markdown
    assert json.loads(render_json(briefing)) == document


def test_format_md_only_skips_json(tmp_path):
    from grok_pulse.config import TopicSpec

    options = make_options(tmp_path, output_format="md", topics=(TopicSpec("HBM memory"),))
    _briefing, paths = run_briefing(options)
    assert len(paths) == 1
    text = paths[0].read_text(encoding="utf-8")
    assert "HBM supply stays the constraint" in text
    assert "Sentiment: **cautious**" in text
    assert not (tmp_path / "2026-12-08.json").exists()


def test_committed_sample_matches_the_schema():
    root = Path(__file__).resolve().parents[1]
    document = json.loads((root / "examples" / "sample-briefing.json").read_text(encoding="utf-8"))
    briefing = Briefing.model_validate(document)
    assert briefing.mode == "dry-run"
    assert briefing.briefing_date.isoformat() == "2026-12-08"
    assert [topic.topic for topic in briefing.topics] == ["AI agents", "HBM memory"]
    markdown = (root / "examples" / "sample-briefing.md").read_text(encoding="utf-8")
    assert "Demo data" in markdown
    assert briefing.topics[0].headline in markdown


def test_public_schema_lists_the_document_fields():
    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / "docs" / "briefing.schema.json").read_text(encoding="utf-8"))
    assert set(schema["required"]) == set(Briefing.model_fields)
    topic = schema["$defs"]["topic"]
    assert "headline" in topic["required"]
    assert "sources" in topic["required"]
    assert schema["properties"]["mode"]["enum"] == ["live", "dry-run"]
    assert schema["properties"]["schema_version"]["const"] == "1.0"


def test_fixture_package_data_parses_known_topics():
    from grok_pulse.fixtures import fixture_payload, known_topics
    from grok_pulse.parsing import parse_topic_response

    assert known_topics() == ["ai agents", "hbm memory"]
    for name in ("AI agents", "HBM memory"):
        payload = fixture_payload(
            __import__("grok_pulse.config", fromlist=["TopicSpec"]).TopicSpec(name)
        )
        brief, usage = parse_topic_response(payload, topic=name, keywords=[], x_handles=[])
        assert brief.headline
        assert brief.sources
        assert usage is not None
        assert usage.web_search_calls == 1
