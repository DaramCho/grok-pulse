# Changelog

All notable changes to grok-pulse are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-08

### Added

- CLI that writes a daily technology and market briefing as Markdown and JSON.
- Live research through the xAI Responses API (`POST /v1/responses`) using the `web_search` and `x_search` tools on `grok-4.7`.
- `--dry-run` / `--mock`, and automatic demo mode when `XAI_API_KEY` is missing, both with bundled fixtures and no network calls.
- TOML and YAML config, repeatable topics, X handles, keywords, and a lookback window.
- Retries with exponential backoff for timeouts, rate limits, and 5xx responses.
- Tests that mock the HTTP layer, plus a GitHub Actions workflow for ruff and pytest.

[0.1.0]: https://github.com/DaramCho/grok-pulse/releases/tag/v0.1.0
