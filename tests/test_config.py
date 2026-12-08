"""Config files, handle checks, and option precedence."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from grok_pulse.cli import build_options
from grok_pulse.config import (
    load_config,
    load_dotenv,
    normalize_handle,
    normalize_handles,
    resolve_model,
)
from grok_pulse.errors import ConfigError


def test_example_toml_and_yaml_agree():
    root = Path(__file__).resolve().parents[1]
    toml_cfg = load_config(root / "examples" / "pulse.toml")
    yaml_cfg = load_config(root / "examples" / "pulse.yaml")
    assert [topic.name for topic in toml_cfg.topics] == ["AI agents", "HBM memory"]
    assert [topic.name for topic in yaml_cfg.topics] == ["AI agents", "HBM memory"]
    assert toml_cfg.topics[0].x_handles == ["OpenAI", "AnthropicAI"]
    assert toml_cfg.topics[1].keywords == ["HBM", "high bandwidth memory"]
    assert toml_cfg.model == "grok-4.7"
    assert toml_cfg.lookback_days == yaml_cfg.lookback_days == 7
    assert toml_cfg.format == "both"


def test_handle_normalization_and_limits(tmp_path: Path):
    assert normalize_handle(" @OpenAI ") == "OpenAI"
    with pytest.raises(ConfigError, match="Invalid X handle"):
        normalize_handle("has space")
    with pytest.raises(ConfigError, match="at most"):
        normalize_handles([f"user{index:02d}" for index in range(21)])
    too_many = tmp_path / "handles.toml"
    handles = ", ".join(f'"user{index:02d}"' for index in range(21))
    too_many.write_text(f"x_handles = [{handles}]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="at most"):
        load_config(too_many)


def test_bad_config_files(tmp_path: Path):
    missing = tmp_path / "nope.toml"
    with pytest.raises(ConfigError, match="not found"):
        load_config(missing)
    weird = tmp_path / "notes.txt"
    weird.write_text("hello", encoding="utf-8")
    with pytest.raises(ConfigError, match="Unsupported"):
        load_config(weird)
    broken = tmp_path / "broken.yaml"
    broken.write_text("topics: [\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="Could not parse"):
        load_config(broken)
    bad = tmp_path / "bad.toml"
    bad.write_text("lookback_days = 0\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="lookback_days"):
        load_config(bad)
    listed = tmp_path / "list.yaml"
    listed.write_text("- just\n- a\n- list\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_config(listed)


def test_dotenv_does_not_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XAI_API_KEY", "already")
    (tmp_path / ".env").write_text(
        "# comment\nexport XAI_API_KEY=\"from-file\"\nGROK_PULSE_MODEL='grok-custom'\n\nNOEQUALS\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GROK_PULSE_MODEL", raising=False)
    load_dotenv()
    assert os.environ["XAI_API_KEY"] == "already"
    assert os.environ["GROK_PULSE_MODEL"] == "grok-custom"


def test_model_precedence(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("GROK_PULSE_MODEL", raising=False)
    monkeypatch.delenv("XAI_MODEL", raising=False)
    assert resolve_model(None, None) == "grok-4.7"
    assert resolve_model(None, "from-file") == "from-file"
    monkeypatch.setenv("XAI_MODEL", "from-xai")
    assert resolve_model(None, "from-file") == "from-xai"
    monkeypatch.setenv("GROK_PULSE_MODEL", "from-pulse")
    assert resolve_model(None, "from-file") == "from-pulse"
    assert resolve_model(" from-flag ", "from-file") == "from-flag"


def test_build_options_merges_config_and_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("GROK_PULSE_MODEL", raising=False)
    monkeypatch.delenv("XAI_MODEL", raising=False)
    monkeypatch.delenv("XAI_BASE_URL", raising=False)
    config = tmp_path / "pulse.toml"
    config.write_text(
        "\n".join(
            [
                'model = "grok-from-file"',
                "lookback_days = 3",
                'output_dir = "from-file"',
                'format = "md"',
                'keywords = ["global"]',
                'x_handles = ["FileHandle"]',
                "",
                "[[topics]]",
                'name = "From file"',
                'keywords = ["local"]',
                'x_handles = ["TopicHandle"]',
            ]
        ),
        encoding="utf-8",
    )
    options = build_options(
        topics=["  AI agents  "],
        config_path=config,
        handles=["@OpenAI", "OpenAI"],
        keywords=["extra"],
        lookback=9,
        output_dir=tmp_path / "out",
        output_format="json",
        model="grok-flag",
        base_url="https://example.test/v1/",
        briefing_date="2026-12-08",
        timeout=12,
        retries=1,
        max_turns=2,
        dry_run=True,
    )
    assert options.model == "grok-flag"
    assert options.lookback_days == 9
    assert options.output_format == "json"
    assert options.base_url == "https://example.test/v1"
    assert options.briefing_date.isoformat() == "2026-12-08"
    assert options.mode == "dry-run"
    assert options.demo_notice and "Dry run" in options.demo_notice
    assert len(options.topics) == 1
    assert options.topics[0].name == "AI agents"
    assert options.topics[0].x_handles == ("OpenAI",)
    assert options.topics[0].keywords == ("global", "extra")


def test_config_topics_keep_their_handles_until_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("GROK_PULSE_MODEL", raising=False)
    monkeypatch.delenv("XAI_MODEL", raising=False)
    config = tmp_path / "pulse.yaml"
    config.write_text(
        "topics:\n  - name: HBM memory\n    keywords: [HBM]\n    x_handles: [SKHynix]\n",
        encoding="utf-8",
    )
    options = build_options(
        topics=None,
        config_path=config,
        handles=None,
        keywords=["supply"],
        lookback=None,
        output_dir=None,
        output_format=None,
        model=None,
        base_url=None,
        briefing_date=None,
        timeout=None,
        retries=None,
        max_turns=None,
        dry_run=False,
    )
    assert options.mode == "dry-run"
    assert options.demo_notice and "demo mode" in options.demo_notice
    assert options.topics[0].x_handles == ("SKHynix",)
    assert options.topics[0].keywords == ("HBM", "supply")
    assert options.model == "grok-4.7"


def test_usage_errors():
    with pytest.raises(ConfigError, match="--topic"):
        build_options(
            topics=None,
            config_path=None,
            handles=None,
            keywords=None,
            lookback=None,
            output_dir=None,
            output_format=None,
            model=None,
            base_url=None,
            briefing_date=None,
            timeout=None,
            retries=None,
            max_turns=None,
            dry_run=True,
        )
    with pytest.raises(ConfigError, match="Format"):
        build_options(
            topics=["AI agents"],
            config_path=None,
            handles=None,
            keywords=None,
            lookback=None,
            output_dir=None,
            output_format="pdf",
            model=None,
            base_url=None,
            briefing_date="2026-12-08",
            timeout=None,
            retries=None,
            max_turns=None,
            dry_run=True,
        )
    with pytest.raises(ConfigError, match="YYYY-MM-DD"):
        build_options(
            topics=["AI agents"],
            config_path=None,
            handles=None,
            keywords=None,
            lookback=None,
            output_dir=None,
            output_format=None,
            model=None,
            base_url=None,
            briefing_date="12/08/2026",
            timeout=None,
            retries=None,
            max_turns=None,
            dry_run=True,
        )
    with pytest.raises(ConfigError, match="90"):
        build_options(
            topics=["AI agents"],
            config_path=None,
            handles=None,
            keywords=None,
            lookback=91,
            output_dir=None,
            output_format=None,
            model=None,
            base_url=None,
            briefing_date="2026-12-08",
            timeout=None,
            retries=None,
            max_turns=None,
            dry_run=True,
        )
    with pytest.raises(ConfigError, match="http"):
        build_options(
            topics=["AI agents"],
            config_path=None,
            handles=None,
            keywords=None,
            lookback=None,
            output_dir=None,
            output_format=None,
            model=None,
            base_url="api.x.ai",
            briefing_date="2026-12-08",
            timeout=None,
            retries=None,
            max_turns=None,
            dry_run=True,
        )
