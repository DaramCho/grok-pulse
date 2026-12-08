# grok-pulse

[![CI](https://github.com/DaramCho/grok-pulse/actions/workflows/ci.yml/badge.svg)](https://github.com/DaramCho/grok-pulse/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

Daily technology and market briefings from Grok, grounded in live X and web search.

Give it a topic. It asks Grok to search the web and X for a recent window, then writes a structured briefing: a headline, what changed, what people on X are saying, market signals, and the URLs behind them.

```bash
pip install git+https://github.com/DaramCho/grok-pulse
grok-pulse --dry-run --topic "AI agents" --topic "HBM memory"
```

No API key is required for that. Dry-run (and a missing key) uses bundled sample data and does not touch the network.

## Features

- Live research through the xAI Responses API: `web_search` and `x_search` on `grok-4.7` (the model is a flag or env var).
- One Markdown file and one JSON file per day, `briefings/YYYY-MM-DD.md` and `.json`, with a documented [JSON schema](docs/briefing.schema.json).
- Topics from repeatable `--topic` flags or a TOML/YAML config, with optional X handles, keywords, and a lookback window.
- `--dry-run` / `--mock`, and automatic demo mode when `XAI_API_KEY` is unset, both offline.
- Timeouts, and retries with exponential backoff for rate limits and 5xx responses.
- A short terminal summary (via [Rich](https://github.com/Textualize/rich)) plus the full briefing on disk.

## Quick start

```bash
pip install git+https://github.com/DaramCho/grok-pulse
grok-pulse --dry-run --topic "AI agents" --topic "HBM memory"
```

With [uv](https://docs.astral.sh/uv/):

```bash
uvx --from git+https://github.com/DaramCho/grok-pulse grok-pulse --dry-run
```

From a clone, `uv run` installs the project and runs the console script:

```bash
git clone https://github.com/DaramCho/grok-pulse
cd grok-pulse
uv run grok-pulse --dry-run --topic "AI agents" --topic "HBM memory"
```

`pip install .` from a clone works the same way. The console script is `grok-pulse`. `python -m grok_pulse` also works.

A live run needs a key from [console.x.ai](https://console.x.ai/):

```bash
export XAI_API_KEY="xai-..."   # or put it in a .env file; see .env.example
grok-pulse --topic "AI agents" --topic "HBM memory" --lookback 7
```

If the key is missing, grok-pulse says so and writes the demo briefing anyway.

### Terminal output

This is the real stdout of:

```bash
grok-pulse --dry-run --topic "AI agents" --topic "HBM memory" --date 2026-12-08
```

```text
sample AI agents (1/2)
sample HBM memory (2/2)
╭─────────────────────────────────── notice ───────────────────────────────────╮
│ Dry run: using bundled sample data. No network calls were made.              │
╰──────────────────────────────────────────────────────────────────────────────╯

╭───────────────────────────────── grok pulse ─────────────────────────────────╮
│ Date      2026-12-08                                                         │
│ Model     grok-4.7                                                           │
│ Lookback  7 days                                                             │
│ Mode      dry-run                                                            │
│ Topics    2                                                                  │
╰──────────────────────────────────────────────────────────────────────────────╯

╭───────────────────────────────── AI agents ──────────────────────────────────╮
│ Coding agents are being bought as workflow, not as a demo                    │
│                                                                              │
│ Illustrative fixture, not a live search. Over this window the sample         │
│ narrative is that tool-using coding agents moved from chat sidebars into     │
│ ticket-to-pull-request loops. Teams are comparing how long an agent can work │
│ before a human has to take the diff, and the spend conversation has shifted  │
│ from seat price to tokens per merged change. Evidence outside this fixture   │
│ should be treated as unknown.                                                │
│                                                                              │
│ mixed sentiment  ·  5 sources                                                │
│                                                                              │
│ •  Agent runtimes grow a review step                                         │
│ •  Eval talk moves to task completion                                        │
│                                                                              │
│ up         Budget line moving from seats to usage                            │
│ unclear    Services firms packaging agent ops                                │
╰──────────────────────────────────────────────────────────────────────────────╯

╭───────────────────────────────── HBM memory ─────────────────────────────────╮
│ HBM supply stays the constraint behind accelerator shipments                 │
│                                                                              │
│ Illustrative fixture, not a live search. The sample story for this window is │
│ familiar and still the one buyers ask about: high-bandwidth memory is        │
│ allocated before the accelerator that uses it is booked, and the argument on │
│ X is about who is sold out rather than about a new architecture. No price or │
│ shipment figure in this fixture should be quoted as fact.                    │
│                                                                              │
│ cautious sentiment  ·  3 sources                                             │
│                                                                              │
│ •  Allocation talk stays ahead of the roadmap                                │
│ •  Packaging, not wafer starts, is the quoted bottleneck                     │
│                                                                              │
│ up         Accelerator schedules follow memory                               │
│ unclear    No clean read on spot pricing                                     │
╰──────────────────────────────────────────────────────────────────────────────╯

wrote briefings/2026-12-08.md
wrote briefings/2026-12-08.json
```

![grok-pulse dry-run](docs/dry-run.svg)

The same run's files are checked in as [examples/sample-briefing.md](examples/sample-briefing.md) and [examples/sample-briefing.json](examples/sample-briefing.json). Dry-run copy is labeled as fixture data. A live run replaces it with whatever Grok returns from search.

### Markdown

Opening of `briefings/2026-12-08.md` from that command (the rest of the file is the checked-in sample):

```markdown
# Grok Pulse — 2026-12-08

_Model `grok-4.7` · lookback 7 days · mode `dry-run` · schema 1.0_

> **Demo data.** Rendered from bundled fixtures. No xAI request was sent.

## AI agents

**Coding agents are being bought as workflow, not as a demo**

Illustrative fixture, not a live search. Over this window the sample narrative is that tool-using coding agents moved from chat sidebars into ticket-to-pull-request loops. Teams are comparing how long an agent can work before a human has to take the diff, and the spend conversation has shifted from seat price to tokens per merged change. Evidence outside this fixture should be treated as unknown.

### Key developments

- **Agent runtimes grow a review step.** Sample development: product notes in the fixture describe coding agents that open a branch, run the test suite, and stop for a human review instead of pushing straight to main. The interesting change is the checkpoint, not the model name. https://openai.com/index/ https://www.anthropic.com/news
```

### JSON

`schema_version` is `1.0`. Field meanings live in [docs/briefing.schema.json](docs/briefing.schema.json). Opening of [examples/sample-briefing.json](examples/sample-briefing.json), copied from that run. The file continues with developments, posts, signals, and sources, and ends with `"tool_usage": null`.

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-12-08T22:51:55Z",
  "briefing_date": "2026-12-08",
  "model": "grok-4.7",
  "mode": "dry-run",
  "lookback_days": 7,
  "topics": [
    {
      "topic": "AI agents",
      "keywords": [],
      "x_handles": [],
      "headline": "Coding agents are being bought as workflow, not as a demo",
      "summary": "Illustrative fixture, not a live search. Over this window the sample narrative is that tool-using coding agents moved from chat sidebars into ticket-to-pull-request loops. Teams are comparing how long an agent can work before a human has to take the diff, and the spend conversation has shifted from seat price to tokens per merged change. Evidence outside this fixture should be treated as unknown.",
      "key_developments": [
        {
          "title": "Agent runtimes grow a review step",
          "detail": "Sample development: product notes in the fixture describe coding agents that open a branch, run the test suite, and stop for a human review instead of pushing straight to main. The interesting change is the checkpoint, not the model name.",
          "source_urls": [
            "https://openai.com/index/",
            "https://www.anthropic.com/news"
          ]
        }
      ]
    }
  ]
}
```

Each topic also has `x_discussion` (`sentiment` plus `notable_posts`), `market_signals` (`direction` is `up`, `down`, `flat`, or `unclear`), and `sources` (`kind` is `web`, `x`, or `unknown`). On a live run `tool_usage` sums token counts and the Responses API tool counters (`web_search_calls`, `x_search_calls`, `x_posts_fetched`, `x_users_fetched`) across topics. The excerpt above stops inside the first topic; it is not a second schema.

Running again on the same date overwrites that day's files.

## Why Grok?

The briefing is only useful if it knows what happened this week.

Grok's API searches X and the web inside the request, as server-side tools, and returns the URLs it used. That is a different loop from calling a model with a frozen cutoff and hoping the prompt mentioned the right headline. A lookback window becomes `from_date` / `to_date` on X search, handles become `allowed_x_handles`, and citations come back as annotations and markdown links (`[[1]](https://...)`) that grok-pulse keeps even when the model forgets to copy a URL into its JSON.

Trend awareness falls out of that. The same call can weigh a supplier's post, a trade-press page, and the tone of the replies, then put a direction on a market signal instead of a timeless summary. The citations are the check: every source in the file is a URL from the model or from the API's citation list.

xAI retired Live Search. `search_parameters` on chat completions now fails (HTTP 410). grok-pulse calls `POST https://api.x.ai/v1/responses` with the tools documented in the [web search](https://docs.x.ai/developers/tools/web-search) and [X search](https://docs.x.ai/developers/tools/x-search) guides. The recommended model in those docs, as of December 2026, is `grok-4.7`.

A live request looks like this:

```json
{
  "model": "grok-4.7",
  "input": [
    {"role": "system", "content": "…research editor instructions…"},
    {"role": "user", "content": "Topic: AI agents\nInclusive window: 2026-12-02 through 2026-12-08 (UTC)."}
  ],
  "tools": [
    {"type": "web_search"},
    {
      "type": "x_search",
      "allowed_x_handles": ["OpenAI", "AnthropicAI"],
      "from_date": "2026-12-02",
      "to_date": "2026-12-09"
    }
  ],
  "max_turns": 4,
  "include": ["web_search_call.action.sources"],
  "text": {
    "format": {
      "type": "json_schema",
      "name": "grok_pulse_topic",
      "strict": true,
      "schema": {"type": "object"}
    }
  }
}
```

`to_date` is exclusive. xAI reads posts from 00:00 UTC on `from_date` up to, but not including, `to_date`. A 7-day lookback ending 2026-12-08 is `from_date=2026-12-02` and `to_date=2026-12-09`. The prompt states the inclusive dates so the prose matches the tool window.

X search is billed per post fetched, not per call. Narrow handles and a short lookback if you care about cost. `max_turns` caps how many tool rounds the model may take (default 4).

## Configuration

Flags override the config file. The config file overrides built-in defaults. The model is the exception: `--model`, then `GROK_PULSE_MODEL`, then `XAI_MODEL`, then the file, then `grok-4.7`.

| Flag | Env | Default | Meaning |
| --- | --- | --- | --- |
| `--topic`, `-t` | | | Topic to research. Repeatable. Replaces topics in the config file. |
| `--config`, `-c` | | | TOML or YAML file. See [examples/pulse.toml](examples/pulse.toml) and [examples/pulse.yaml](examples/pulse.yaml). |
| `--handles` | | | X handles, without `@`. Repeatable. Replaces handles from the config. At most 20. |
| `--keywords` | | | Extra keywords added to every selected topic. Repeatable. |
| `--lookback` | | `7` | Calendar days ending on the briefing date, including that date. Max 90. |
| `--date` | | today, UTC | `YYYY-MM-DD`. Also the output filename. |
| `--output-dir`, `-o` | | `briefings` | Where the files are written. |
| `--format` | | `both` | `md`, `json`, or `both`. |
| `--model` | `GROK_PULSE_MODEL`, `XAI_MODEL` | `grok-4.7` | Model id sent to the API. |
| `--base-url` | `XAI_BASE_URL` | `https://api.x.ai/v1` | API origin. |
| `--timeout` | | `180` | Seconds. Agentic search is slow. |
| `--retries` | | `2` | Extra attempts after the first, for timeouts, HTTP 408/429/500/502/503/504. |
| `--max-turns` | | `4` | Cap on server-side tool rounds per topic. |
| `--dry-run`, `--mock` | | off | Fixtures only. No network, even if a key is set. |
| `--version`, `-V` | | | Print `grok-pulse 0.1.0` and exit. |

`XAI_API_KEY` is read from the environment. A `.env` file in the working directory is loaded only for variables that are not already set, so an exported key wins. There is no `--api-key` flag.

```bash
grok-pulse --config examples/pulse.toml --dry-run
grok-pulse --topic "AI agents" --handles OpenAI --handles AnthropicAI --keywords "coding agents" --lookback 3
```

Backoff starts at 0.5s and doubles, capped at 8s. A numeric `Retry-After` header is honored up to that cap. HTTP 401, 403, 400, and 410 are not retried. Exit codes: `0` wrote a briefing, `1` the API or the response failed, `2` the flags or the config file were invalid.

## Development

Python 3.10 or newer.

```bash
pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest
```

Tests mock HTTP with `respx` and `httpx.MockTransport`. They do not call xAI. CI runs the same checks on Python 3.10–3.13.

Layout:

```text
src/grok_pulse/    CLI, xAI client, parsers, renderers, fixtures
tests/             request building, parsing, errors, CLI, config
examples/          sample config and a real dry-run briefing
docs/              JSON schema and the dry-run SVG
```

## Roadmap

- Stream tool progress while a live search is still running.
- A diff against the previous day's briefing.
- `allowed_domains` / `excluded_domains` on web search.
- A cost hint from `x_posts_fetched` before the call, not only after.
- A way to deliver the Markdown somewhere other than a local directory.

## Contributing

Issues and pull requests are welcome. Please keep changes focused, run `ruff` and `pytest`, and do not add a test that needs a network or a real `XAI_API_KEY`. New briefing fields need a `schema_version` bump and an update to `docs/briefing.schema.json`.

The dry-run fixtures in `src/grok_pulse/data/fixtures.json` are illustrative. They are labeled as such in the output. Please do not replace them with unsourced claims presented as live news.

## License

[MIT](LICENSE) © 2026 DaramCho.
