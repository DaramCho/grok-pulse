"""Flags, environment variables, and TOML/YAML config files."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from grok_pulse.errors import ConfigError
from grok_pulse.models import OutputFormat

DEFAULT_MODEL = "grok-4.7"
DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_LOOKBACK_DAYS = 7
DEFAULT_OUTPUT_DIR = "briefings"
DEFAULT_FORMAT: OutputFormat = "both"
DEFAULT_TIMEOUT_SECONDS = 180.0
DEFAULT_RETRIES = 2
DEFAULT_MAX_TURNS = 4
MAX_HANDLES = 20
MAX_LOOKBACK_DAYS = 90

_HANDLE_RE = re.compile(r"[A-Za-z0-9_]{1,15}")


def normalize_handle(raw: str) -> str:
    """Strip a leading ``@`` and reject handles X would not accept."""
    handle = raw.strip()
    if handle.startswith("@"):
        handle = handle[1:]
    if not _HANDLE_RE.fullmatch(handle):
        raise ConfigError(
            f"Invalid X handle {raw!r}. Use 1–15 letters, numbers, or underscores, without the @."
        )
    return handle


def normalize_handles(values: list[str]) -> list[str]:
    handles = [normalize_handle(value) for value in values if value.strip()]
    if len(handles) > MAX_HANDLES:
        raise ConfigError(
            f"xAI allows at most {MAX_HANDLES} X handles on x_search; got {len(handles)}."
        )
    # Preserve order, drop duplicates.
    seen: set[str] = set()
    unique: list[str] = []
    for handle in handles:
        key = handle.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(handle)
    return unique


def normalize_keywords(values: list[str]) -> list[str]:
    seen: set[str] = set()
    keywords: list[str] = []
    for value in values:
        keyword = " ".join(value.split())
        if not keyword:
            continue
        key = keyword.casefold()
        if key in seen:
            continue
        seen.add(key)
        keywords.append(keyword)
    return keywords


class TopicConfig(BaseModel):
    """One topic entry inside a config file."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)
    keywords: list[str] = Field(default_factory=list)
    x_handles: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        name = " ".join(value.split())
        if not name:
            raise ValueError("topic name is empty")
        return name

    @field_validator("keywords")
    @classmethod
    def clean_keywords(cls, value: list[str]) -> list[str]:
        return normalize_keywords(value)

    @field_validator("x_handles")
    @classmethod
    def clean_handles(cls, value: list[str]) -> list[str]:
        return normalize_handles(value)


class FileConfig(BaseModel):
    """A ``pulse.toml`` or ``pulse.yaml`` document."""

    model_config = ConfigDict(extra="ignore")

    model: str | None = None
    lookback_days: int = Field(default=DEFAULT_LOOKBACK_DAYS, ge=1, le=MAX_LOOKBACK_DAYS)
    output_dir: str = DEFAULT_OUTPUT_DIR
    format: OutputFormat = DEFAULT_FORMAT
    timeout_seconds: float = Field(default=DEFAULT_TIMEOUT_SECONDS, gt=0, le=600)
    retries: int = Field(default=DEFAULT_RETRIES, ge=0, le=8)
    max_turns: int = Field(default=DEFAULT_MAX_TURNS, ge=1, le=12)
    keywords: list[str] = Field(default_factory=list)
    x_handles: list[str] = Field(default_factory=list)
    topics: list[TopicConfig] = Field(default_factory=list)

    @field_validator("model")
    @classmethod
    def clean_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        model = value.strip()
        return model or None

    @field_validator("keywords")
    @classmethod
    def clean_keywords(cls, value: list[str]) -> list[str]:
        return normalize_keywords(value)

    @field_validator("x_handles")
    @classmethod
    def clean_handles(cls, value: list[str]) -> list[str]:
        return normalize_handles(value)

    @field_validator("output_dir")
    @classmethod
    def clean_output_dir(cls, value: str) -> str:
        path = value.strip()
        if not path:
            raise ValueError("output_dir is empty")
        return path


@dataclass(frozen=True)
class TopicSpec:
    """A topic selected for this run, after flags and config are merged."""

    name: str
    keywords: tuple[str, ...] = ()
    x_handles: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunOptions:
    """Everything the runner needs after the CLI has resolved inputs."""

    topics: tuple[TopicSpec, ...]
    model: str
    lookback_days: int
    output_dir: Path
    output_format: OutputFormat
    briefing_date: date
    mode: str
    demo_notice: str | None
    timeout_seconds: float
    retries: int
    max_turns: int
    base_url: str
    api_key: str | None


def load_dotenv(path: Path | None = None) -> None:
    """Load ``KEY=value`` lines from ``.env`` without overriding the environment.

    This is intentionally tiny so the tool does not depend on python-dotenv.
    Existing variables win, which keeps CI and exported secrets stable.
    """
    env_path = path or Path(".env")
    if not env_path.is_file():
        return
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Could not read {env_path}: {exc}") from exc
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def load_config(path: Path) -> FileConfig:
    """Read a TOML or YAML config file."""
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Could not read {path}: {exc}") from exc
    suffix = path.suffix.lower()
    try:
        data = _parse_config_text(text, suffix, path)
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"Could not parse {path}: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must be a mapping of settings, not {type(data).__name__}.")
    try:
        return FileConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"Invalid config {path}: {_short_validation(exc)}") from exc
    except ConfigError:
        raise


def _parse_config_text(text: str, suffix: str, path: Path) -> object:
    if suffix == ".toml":
        return _load_toml(text)
    if suffix in {".yaml", ".yml"}:
        return _load_yaml(text)
    raise ConfigError(
        f"Unsupported config type {suffix or '(none)'} for {path}. Use .toml or .yaml."
    )


def _load_toml(text: str) -> object:
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        import tomli as tomllib  # type: ignore[no-redef]
    return tomllib.loads(text)


def _load_yaml(text: str) -> object:
    import yaml

    return yaml.safe_load(text)


def _short_validation(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        loc = ".".join(str(item) for item in error["loc"]) or "config"
        parts.append(f"{loc}: {error['msg']}")
    return "; ".join(parts)


def parse_briefing_date(value: str | None) -> date:
    """Return ``value`` as a date, or today's date in UTC when it is omitted."""
    if value is None or not value.strip():
        return datetime.now(timezone.utc).date()
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ConfigError(f"Invalid --date {value!r}. Use YYYY-MM-DD.") from exc


def resolve_model(flag: str | None, file_model: str | None) -> str:
    """Flag, then ``GROK_PULSE_MODEL``, then ``XAI_MODEL``, then the config, then the default."""
    if flag and flag.strip():
        return flag.strip()
    for env_name in ("GROK_PULSE_MODEL", "XAI_MODEL"):
        env_value = os.environ.get(env_name, "").strip()
        if env_value:
            return env_value
    if file_model:
        return file_model
    return DEFAULT_MODEL


def resolve_base_url(flag: str | None) -> str:
    raw = (flag or os.environ.get("XAI_BASE_URL") or DEFAULT_BASE_URL).strip()
    if not raw:
        raw = DEFAULT_BASE_URL
    if not raw.startswith("https://") and not raw.startswith("http://"):
        raise ConfigError(f"API base URL must be http(s): {raw}")
    return raw.rstrip("/")


def formats_for(name: OutputFormat) -> frozenset[str]:
    if name == "both":
        return frozenset({"md", "json"})
    return frozenset({name})
