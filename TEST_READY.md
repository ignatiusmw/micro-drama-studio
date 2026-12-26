# TEST_READY — E2E Testing Track Ready for M4

The zero-build, opaque-box 4-tier E2E test infrastructure for `/home/antigravity/ignatiusmw/micro-drama-studio` is complete, verified, and audited (`CLEAN`).

## Deliverables
- **`TEST_INFRA.md`**: Full test architecture, Feature 1–9 coverage matrix (Tiers 1–4), and execution guide.
- **`tests/`** (zero external npm/pip dependencies):
  - `tests/run_e2e.py` — Main Python 3.12 stdlib runner (`--tier 1|2|3|4`, `--live`, `--json`)
  - `tests/helpers.py` — Local `ThreadingHTTPServer`, pure-stdlib PNG `IHDR` & MP4 `ftyp`/`moov`/`mdat` parsers, `AGENTS.md` manifest validator, Playwright + `/usr/bin/google-chrome` fixture
  - `tests/functions_contract.test.mjs` — **19** `node:test` contract tests for `functions/api/checkout.js` and `functions/api/verify-session.js`
  - `tests/test_tier1_features.py` — **45** Tier 1 Feature Coverage tests (5 per feature across Features 1–9)
  - `tests/test_tier2_boundaries.py` — **45** Tier 2 Boundary & Corner Case tests (5 per feature across Features 1–9)
  - `tests/test_tier3_pairwise.py` — **12** Tier 3 Cross-Feature Pairwise tests
  - `tests/test_tier4_scenarios.py` — **5** Tier 4 Real-World End-to-End Chrome Scenario tests

## How to Run (M4 Final Gate)
```bash
# 1. Cloudflare Pages Functions contract suite (19 tests)
node --test tests/functions_contract.test.mjs

# 2. Full 4-tier E2E suite (local + live Cloudflare Pages after deploy)
python3 tests/run_e2e.py --live --json
```

## Baseline Status at Handoff (126 Total Tests)
- **Node Contract Suite**: `19/19` passed (`rc=0`)
- **Python E2E Suite** (local mode): `104/107` passed, `1` failed, `0` errored, `2` skipped (`--live`)
  - **Open Finding for M4**: `test_f1_b05_all_10_manifests_share_consistent_series_title` fails because `manifests/ep08.json`–`ep10.json` currently have `"series_title": "The Sunken Zero"` instead of `"Silent Vault"`.
  - **Live Deployment Checks**: `test_f9_05` and `test_f9_b05` run when `--live` (or `MDS_RUN_LIVE=1`) is passed after `M4_deploy_push_final` deploys to `https://micro-drama-studio.pages.dev`.
