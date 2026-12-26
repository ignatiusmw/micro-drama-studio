---
name: seasonal-micro-drama-series
description: >-
  Generates, validates, and indexes seasonal 10-episode 9:16 micro-drama series
  with calendar-aware theming, two-batch episode generation, multi-provider LLM
  fallback (Groq, Hugging Face, Gemini), rate-limit handling, and multi-series
  catalog indexing.
---

# Seasonal Micro-Drama Series Factory

## Overview
Distills and improves the weekly seasonal micro-drama production workflow into
a repeatable, rate-limit-safe pipeline. Given the current date (or a target
season), it derives seasonal premises, generates complete 10-episode `9:16`
series in two continuity-linked batches (`ep01`–`ep05`, `ep06`–`ep10`) so LLMs
never truncate early, validates every manifest against `AGENTS.md` pre-commit
rules, and registers multiple series into `manifests/series_index.json` for the
studio UI.

## Dependencies
- **micro-drama**: Defines the 4-stage vertical `9:16` pipeline, `@char_*` /
  `@prop_*` asset sheet rules, Veo scene prompt format, and GitHub Actions
  continuity & assembly workflow.

## Quick Start
1. Generate a seasonal brief for today's date:
   ```bash
   uv run .agents/skills/seasonal-micro-drama-series/scripts/seasonal_series_cli.py \
     seasonal-brief --count 2 --output /tmp/seasonal_brief.json
   ```
2. Generate a complete 10-episode seasonal series:
   ```bash
   uv run .agents/skills/seasonal-micro-drama-series/scripts/seasonal_series_cli.py \
     generate \
     --premise "On New Year's Eve aboard a snowbound sleeper train..." \
     --season-theme "New Year's Eve Midnight Countdown Thriller" \
     --manifests-dir manifests \
     --output /tmp/series_report.json
   ```
3. Validate all manifests:
   ```bash
   uv run .agents/skills/seasonal-micro-drama-series/scripts/seasonal_series_cli.py \
     validate --manifests-dir manifests --output /tmp/validation_report.json
   ```
4. Rebuild `manifests/series_index.json`:
   ```bash
   uv run .agents/skills/seasonal-micro-drama-series/scripts/seasonal_series_cli.py \
     index --manifests-dir manifests --output manifests/series_index.json
   ```

## Utility Scripts

### `scripts/seasonal_series_cli.py`
Stdlib-only Python CLI (`uv run`, never `python` or `python3`). All subcommands
write structured JSON to `--output` and print a short status line to stdout.

- `seasonal-brief`:
  - `--count` (required `int`): Number of seasonal premise ideas to return.
  - `--date` (optional `YYYY-MM-DD`): Override today's date.
  - `--output` (required): Output JSON file path.
- `generate`:
  - `--premise` (required): 1-line series premise.
  - `--season-theme` (required): Short seasonal label (e.g. `"Winter Solstice Mystery"`).
  - `--manifests-dir` (required): Path to `manifests/` directory.
  - `--provider` (optional: `auto`, `groq`, `huggingface`, `gemini`; default `auto`).
  - `--set-default` (flag): Also copy generated `ep01.json`–`ep10.json` and `series_catalog.json` to `manifests/` root.
  - `--output` (required): Summary report JSON path.
- `validate`:
  - `--manifests-dir` (required): Path to `manifests/` directory.
  - `--require-ten` (flag): Fail if any series under `manifests/series/` has fewer than 10 episodes.
  - `--output` (required): Validation report JSON path.
- `index`:
  - `--manifests-dir` (required): Path to `manifests/` directory.
  - `--default-slug` (optional): Slug to mark as `default_slug` in `series_index.json`.
  - `--output` (required): Output path for `series_index.json`.

## Rate Limiting
- Enforces `time.monotonic()` pacing (`0.5 req/s` default) between LLM calls.
- Retries HTTP `429` and `5xx` with exponential backoff (`4s`, `8s`, `16s`) and
  raises `RateLimitError` before falling back across providers:
  `Groq (openai/gpt-oss-120b)` → `Hugging Face (Qwen/Qwen2.5-72B-Instruct)` →
  `Gemini (v1/interactions: gemini-helium, gemini-3.5-flash-lite)`.
- Reads `GROQ_API_KEY`, `HF_TOKEN`, and `PAID_GEMINI_API_KEY` / `GEMINI_API_KEY`
  from environment variables.

## Common Mistakes
1. **Generating 10 episodes in a single LLM call**: Large JSON outputs often
   truncate at 6–7 episodes. Always use the two-batch (`ep01`–`ep05` + `ep06`–`ep10`)
   flow in `generate`.
2. **Leaving stale episodes in `manifests/` root**: When switching default
   series, copy all 10 `ep01.json`–`ep10.json` files cleanly so `ep07`–`ep10`
   from a prior series don't mix with a new series.
3. **Hardcoding deprecated Gemini endpoints**: Use `v1/interactions` with
   `gemini-helium` / `gemini-3.5-flash-lite` as implemented in the CLI script.
