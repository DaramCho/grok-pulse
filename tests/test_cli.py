"""CLI behavior, including the guarantee that demo mode stays offline."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
import respx

from grok_pulse.cli import app
from grok_pulse.client import XAIClient
from tests.conftest import response_payload, sample_usage

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(text: str) -> str:
    """Drop ANSI color codes. Typer styles each segment of ``--dry-run`` separately."""
    return _ANSI.sub("", text)


def test_version_and_help(runner):
    version = runner.invoke(app, ["--version"])
    assert version.exit_code == 0
    assert version.stdout.strip() == "grok-pulse 0.1.0"
    short = runner.invoke(app, ["-V"])
    assert short.exit_code == 0
    help_result = runner.invoke(app, ["--help"])
    assert help_result.exit_code == 0
    text = _plain(help_result.stdout)
    assert "--dry-run" in text
    assert "--mock" in text
    assert "--topic" in text
    assert "XAI_API_KEY" in text
    assert "web_search" in text
    dash_h = runner.invoke(app, ["-h"])
    assert dash_h.exit_code == 0
    assert "--config" in _plain(dash_h.stdout)


def test_dry_run_never_constructs_a_client(runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def forbid(*_args, **_kwargs):
        raise AssertionError("dry-run constructed an HTTP client")

    monkeypatch.setattr("grok_pulse.service.XAIClient", forbid)
    monkeypatch.setenv("XAI_API_KEY", "should-not-be-used")
    result = runner.invoke(
        app,
        [
            "--mock",
            "--topic",
            "AI agents",
            "--topic",
            "HBM memory",
            "--date",
            "2026-12-08",
            "--output-dir",
            str(tmp_path),
            "--handles",
            "@OpenAI",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "Dry run" in result.stdout
    assert "sample AI agents" in result.stdout
    assert "wrote" in result.stdout
    markdown = (tmp_path / "2026-12-08.md").read_text(encoding="utf-8")
    assert "AI agents" in markdown and "HBM memory" in markdown
    assert "@OpenAI" in markdown
    document = json.loads((tmp_path / "2026-12-08.json").read_text(encoding="utf-8"))
    assert document["mode"] == "dry-run"
    assert document["model"] == "grok-4.7"


def test_missing_key_is_demo_mode_and_stays_offline(
    runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.setattr(
        "grok_pulse.service.XAIClient",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("demo mode used HTTP")),
    )
    result = runner.invoke(
        app,
        [
            "--topic",
            "quantum widgets",
            "--date",
            "2026-12-08",
            "--output-dir",
            str(tmp_path),
            "--format",
            "md",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "demo mode" in result.stdout
    assert "No XAI_API_KEY" in result.stdout
    text = (tmp_path / "2026-12-08.md").read_text(encoding="utf-8")
    assert "quantum widgets" in text
    assert not (tmp_path / "2026-12-08.json").exists()


def test_config_file_dry_run(runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("grok_pulse.service.XAIClient", lambda *_a, **_k: pytest.fail("http"))
    root = Path(__file__).resolve().parents[1]
    result = runner.invoke(
        app,
        [
            "--config",
            str(root / "examples" / "pulse.toml"),
            "--dry-run",
            "--date",
            "2026-12-08",
            "--output-dir",
            str(tmp_path),
            "--model",
            "grok-4.7",
        ],
    )
    assert result.exit_code == 0, result.output
    document = json.loads((tmp_path / "2026-12-08.json").read_text(encoding="utf-8"))
    assert [item["topic"] for item in document["topics"]] == ["AI agents", "HBM memory"]
    assert document["topics"][0]["keywords"] == ["coding agents", "computer use"]
    assert document["topics"][0]["x_handles"] == ["OpenAI", "AnthropicAI"]
    assert document["lookback_days"] == 7


def test_usage_errors_exit_2(runner, tmp_path: Path):
    missing = runner.invoke(app, ["--dry-run"])
    assert missing.exit_code == 2
    assert "topic" in (missing.stderr + missing.stdout).lower()
    bad_date = runner.invoke(app, ["--topic", "AI agents", "--date", "yesterday"])
    assert bad_date.exit_code == 2
    absent = runner.invoke(
        app, ["--config", str(tmp_path / "missing.toml"), "--topic", "AI agents"]
    )
    assert absent.exit_code == 2
    assert "not found" in (absent.stderr + absent.stdout)


def test_dotenv_enables_live_path(runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    (tmp_path / ".env").write_text('XAI_API_KEY="from-dotenv"\n', encoding="utf-8")
    payload = response_payload(usage=sample_usage())
    with respx.mock(assert_all_called=True) as router:
        route = router.post("https://api.x.ai/v1/responses").mock(
            return_value=httpx.Response(200, json=payload)
        )
        result = runner.invoke(
            app,
            ["--topic", "AI agents", "--date", "2026-12-08", "--output-dir", str(tmp_path / "out")],
        )
    assert result.exit_code == 0, result.output
    assert result.stdout.count("researching") >= 1
    assert "demo mode" not in result.stdout
    assert route.calls[0].request.headers["authorization"] == "Bearer from-dotenv"
    document = json.loads((tmp_path / "out" / "2026-12-08.json").read_text(encoding="utf-8"))
    assert document["mode"] == "live"
    assert document["tool_usage"]["web_search_calls"] == 1
    assert document["tool_usage"]["x_posts_fetched"] == 8


def test_live_http_error_exits_1(runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XAI_API_KEY", "live-key")
    with respx.mock:
        respx.post("https://api.x.ai/v1/responses").mock(
            return_value=httpx.Response(400, json={"error": {"message": "schema rejected"}})
        )
        result = runner.invoke(
            app,
            [
                "--topic",
                "AI agents",
                "--date",
                "2026-12-08",
                "--output-dir",
                str(tmp_path),
                "--retries",
                "0",
            ],
        )
    assert result.exit_code == 1
    assert "schema rejected" in (result.stderr + result.stdout)
    assert not (tmp_path / "2026-12-08.md").exists()


def test_second_topic_failure_writes_nothing(tmp_path: Path):
    from datetime import date

    from grok_pulse.config import RunOptions, TopicSpec
    from grok_pulse.service import run_briefing

    class Flaky:
        def __init__(self) -> None:
            self.closed = False
            self.calls = 0

        def research(self, spec, **_kwargs):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("second topic failed")
            from grok_pulse.parsing import parse_topic_response
            from tests.conftest import response_payload as payload

            return parse_topic_response(
                payload(),
                topic=spec.name,
                keywords=list(spec.keywords),
                x_handles=list(spec.x_handles),
            )

        def close(self) -> None:
            self.closed = True

    client = Flaky()
    options = RunOptions(
        topics=(TopicSpec("one"), TopicSpec("two")),
        model="grok-4.7",
        lookback_days=7,
        output_dir=tmp_path,
        output_format="both",
        briefing_date=date(2026, 12, 8),
        mode="live",
        demo_notice=None,
        timeout_seconds=5,
        retries=0,
        max_turns=2,
        base_url="https://api.x.ai/v1",
        api_key="k",
    )
    with pytest.raises(RuntimeError, match="second"):
        run_briefing(options, client=client)  # type: ignore[arg-type]
    assert client.closed is False
    assert list(tmp_path.iterdir()) == []


def test_owned_client_is_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    closed = {"value": False}
    real = XAIClient

    def factory(*args, **kwargs):
        client = real(
            *args,
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(200, json=response_payload())
            ),
            **kwargs,
        )
        original = client.close

        def close() -> None:
            closed["value"] = True
            original()

        client.close = close  # type: ignore[method-assign]
        return client

    monkeypatch.setattr("grok_pulse.service.XAIClient", factory)
    from datetime import date

    from grok_pulse.config import RunOptions, TopicSpec
    from grok_pulse.service import run_briefing

    options = RunOptions(
        topics=(TopicSpec("AI agents"),),
        model="grok-4.7",
        lookback_days=2,
        output_dir=tmp_path,
        output_format="json",
        briefing_date=date(2026, 12, 8),
        mode="live",
        demo_notice=None,
        timeout_seconds=5,
        retries=0,
        max_turns=1,
        base_url="https://api.x.ai/v1",
        api_key="k",
    )
    briefing, paths = run_briefing(options)
    assert closed["value"] is True
    assert paths[0].suffix == ".json"
    assert briefing.mode == "live"
    assert briefing.tool_usage is None
