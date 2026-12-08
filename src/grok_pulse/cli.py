"""Command-line interface for grok-pulse."""

from __future__ import annotations

import os
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from grok_pulse import __version__
from grok_pulse.config import (
    DEFAULT_BASE_URL,
    DEFAULT_LOOKBACK_DAYS,
    DEFAULT_MAX_TURNS,
    DEFAULT_MODEL,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    FileConfig,
    RunOptions,
    TopicSpec,
    load_config,
    load_dotenv,
    normalize_handles,
    normalize_keywords,
    parse_briefing_date,
    resolve_base_url,
    resolve_model,
)
from grok_pulse.errors import ConfigError, PulseError
from grok_pulse.models import OutputFormat
from grok_pulse.service import run_briefing

app = typer.Typer(
    add_completion=False,
    invoke_without_command=True,
    no_args_is_help=False,
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
)


def _version(value: bool) -> None:
    if value:
        typer.echo(f"grok-pulse {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    topic: list[str] | None = typer.Option(
        None,
        "--topic",
        "-t",
        help="Topic to research. Repeat for more than one. Overrides topics in the config file.",
    ),
    config: Path | None = typer.Option(
        None,
        "--config",
        "-c",
        help="TOML or YAML file with topics, handles, lookback, and output settings.",
        exists=False,
    ),
    handles: list[str] | None = typer.Option(
        None,
        "--handles",
        help="X handles to pass as x_search allowed_x_handles, without @. Repeatable. Replaces handles from the config.",
    ),
    keywords: list[str] | None = typer.Option(
        None,
        "--keywords",
        help="Extra keywords folded into every selected topic. Repeatable.",
    ),
    lookback: int | None = typer.Option(
        None,
        "--lookback",
        min=1,
        help=f"How many calendar days to cover, including the briefing date. Default {DEFAULT_LOOKBACK_DAYS}.",
    ),
    output_dir: Path | None = typer.Option(
        None,
        "--output-dir",
        "-o",
        help=f"Directory for YYYY-MM-DD.md and .json. Default ./{DEFAULT_OUTPUT_DIR}.",
    ),
    output_format: str | None = typer.Option(
        None,
        "--format",
        help="md, json, or both. Default both.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help=f"xAI model id. Env GROK_PULSE_MODEL, then XAI_MODEL. Default {DEFAULT_MODEL}.",
    ),
    base_url: str | None = typer.Option(
        None,
        "--base-url",
        help=f"API origin. Env XAI_BASE_URL. Default {DEFAULT_BASE_URL}.",
    ),
    briefing_date: str | None = typer.Option(
        None,
        "--date",
        help="Briefing date YYYY-MM-DD. Default is today in UTC.",
    ),
    timeout: float | None = typer.Option(
        None,
        "--timeout",
        help=f"HTTP timeout in seconds. Default {DEFAULT_TIMEOUT_SECONDS:.0f}. Search calls are slow.",
    ),
    retries: int | None = typer.Option(
        None,
        "--retries",
        min=0,
        help=f"Retries after the first attempt for timeouts, 429, and 5xx. Default {DEFAULT_RETRIES}.",
    ),
    max_turns: int | None = typer.Option(
        None,
        "--max-turns",
        min=1,
        help=f"Cap on agent tool turns per topic. Default {DEFAULT_MAX_TURNS}.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "--mock",
        help="Write a briefing from bundled fixtures. No network calls.",
    ),
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version,
        is_eager=True,
        help="Print the version and exit.",
    ),
) -> None:
    """Daily technology and market briefings from Grok, with live X and web context.

    Reads XAI_API_KEY from the environment (or from a local .env file, without
    overriding variables you already exported). When the key is missing,
    grok-pulse runs in demo mode and says so.

    Live search uses the xAI Responses API: POST /v1/responses with the
    web_search and x_search tools. The old chat-completions search_parameters
    field is retired.
    """
    if ctx.invoked_subcommand is not None:
        return
    load_dotenv()
    out = Console()
    err = Console(stderr=True)
    try:
        options = build_options(
            topics=topic,
            config_path=config,
            handles=handles,
            keywords=keywords,
            lookback=lookback,
            output_dir=output_dir,
            output_format=output_format,
            model=model,
            base_url=base_url,
            briefing_date=briefing_date,
            timeout=timeout,
            retries=retries,
            max_turns=max_turns,
            dry_run=dry_run,
        )
        briefing, paths = run_briefing(options, on_topic=_progress(options.mode, out))
    except ConfigError as exc:
        err.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=2) from exc
    except PulseError as exc:
        err.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    from grok_pulse.render import render_terminal

    render_terminal(out, briefing, paths, notice=options.demo_notice)


def build_options(
    *,
    topics: list[str] | None,
    config_path: Path | None,
    handles: list[str] | None,
    keywords: list[str] | None,
    lookback: int | None,
    output_dir: Path | None,
    output_format: str | None,
    model: str | None,
    base_url: str | None,
    briefing_date: str | None,
    timeout: float | None,
    retries: int | None,
    max_turns: int | None,
    dry_run: bool,
) -> RunOptions:
    """Merge the config file, the environment, and flags. Flags win."""
    file_config = load_config(config_path) if config_path else FileConfig()
    selected = _select_topics(topics, file_config, handles, keywords)
    if not selected:
        raise ConfigError("Pass at least one --topic or a config file with topics. Try --help.")
    fmt = _coerce_format(output_format if output_format is not None else file_config.format)
    api_key = os.environ.get("XAI_API_KEY", "").strip() or None
    if dry_run:
        mode = "dry-run"
        notice = "Dry run: using bundled sample data. No network calls were made."
    elif api_key is None:
        mode = "dry-run"
        notice = (
            "No XAI_API_KEY is set, so this is demo mode: bundled sample data, "
            "no network calls. Export XAI_API_KEY to generate a live briefing. "
            "Pass --dry-run (or --mock) to choose this mode on purpose."
        )
    else:
        mode = "live"
        notice = None
    lookback_days = lookback if lookback is not None else file_config.lookback_days
    if lookback_days > 90:
        raise ConfigError("Lookback cannot be more than 90 days.")
    return RunOptions(
        topics=tuple(selected),
        model=resolve_model(model, file_config.model),
        lookback_days=lookback_days,
        output_dir=output_dir or Path(file_config.output_dir or DEFAULT_OUTPUT_DIR),
        output_format=fmt,
        briefing_date=parse_briefing_date(briefing_date),
        mode=mode,
        demo_notice=notice,
        timeout_seconds=timeout if timeout is not None else file_config.timeout_seconds,
        retries=retries if retries is not None else file_config.retries,
        max_turns=max_turns if max_turns is not None else file_config.max_turns,
        base_url=resolve_base_url(base_url),
        api_key=api_key,
    )


def _select_topics(
    topics: list[str] | None,
    file_config: FileConfig,
    handles: list[str] | None,
    keywords: list[str] | None,
) -> list[TopicSpec]:
    cli_handles = normalize_handles(handles) if handles else None
    cli_keywords = normalize_keywords(keywords or [])
    if topics:
        names = [" ".join(name.split()) for name in topics]
        names = [name for name in names if name]
        if not names:
            raise ConfigError("Pass at least one non-empty --topic.")
        specs = [
            TopicSpec(
                name=name,
                keywords=tuple(normalize_keywords([*file_config.keywords, *cli_keywords])),
                x_handles=tuple(cli_handles if cli_handles is not None else file_config.x_handles),
            )
            for name in names
        ]
        return specs
    specs = []
    for topic in file_config.topics:
        topic_handles = (
            cli_handles if cli_handles is not None else (topic.x_handles or file_config.x_handles)
        )
        topic_keywords = normalize_keywords([*topic.keywords, *file_config.keywords, *cli_keywords])
        specs.append(
            TopicSpec(
                name=topic.name,
                keywords=tuple(topic_keywords),
                x_handles=tuple(topic_handles),
            )
        )
    return specs


def _coerce_format(value: str) -> OutputFormat:
    cleaned = value.strip().lower()
    if cleaned not in {"md", "json", "both"}:
        raise ConfigError("Format must be md, json, or both.")
    return cleaned  # type: ignore[return-value]


def _progress(mode: str, out: Console):
    verb = "sample" if mode == "dry-run" else "researching"

    def hook(index: int, total: int, spec: TopicSpec) -> None:
        out.print(f"[dim]{verb}[/dim] {escape(spec.name)} [dim]({index}/{total})[/dim]")

    return hook
