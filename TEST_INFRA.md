# TEST_INFRA.md — Micro-Drama Studio E2E Test Infrastructure

## 1. Dual-Track Opaque-Box E2E Architecture

`micro-drama-studio` is a **zero-build** project (vanilla HTML5/CSS3/ES6+ `index.html` + Cloudflare Pages Functions in `functions/api/` + static JSON/media in `manifests/`, `assets/`, `continuity/`, `subs/`). In strict compliance with `AGENTS.md`, this test suite introduces **zero** `package.json`, `npm`, `node_modules`, or external `pip` dependencies.

The E2E harness operates on two complementary tracks:

1. **Python Stdlib + Headless Chrome Track (`python3 -m unittest` / `tests/run_e2e.py`)**:
   - **Local Static Server (`tests/helpers.py: LocalStaticServer`)**: Ephemeral `http.server.ThreadingHTTPServer` bound to `127.0.0.1:0` serving the repository root cleanly over HTTP.
   - **Pure-Stdlib Binary Parsers (`tests/helpers.py`)**:
     - `parse_png_ihdr`: Validates PNG magic bytes and `IHDR` chunk dimensions (`width`, `height`, `bit_depth`, `color_type`).
     - `parse_mp4_boxes`: Walks ISO BMFF top-level boxes (`ftyp`, `moov`, `mdat`, etc.) and enforces Cloudflare Pages' `< 25 MiB` (`26,214,400` bytes) per-file limit.
     - `validate_episode_manifest`: Enforces `AGENTS.md` + `SKILL.md` pre-commit rules (`"aspect": "9:16"`, `@` asset tag closure across `prompt`/`image_refs`/`voice_refs`, required scene fields, and `dialogue_windows` bounds).
   - **Headless Browser UI Runner (`tests/helpers.py: open_chrome_page`)**: Launches `/usr/bin/google-chrome` via preinstalled Playwright (`--no-sandbox --disable-dev-shm-usage`), capturing all `console.error` and `pageerror` events, supporting mobile `9:16` (`390x844`) and desktop (`1280x900`) viewports and `prefers-reduced-motion: reduce`.
   - **Live Deployment Checks**: When `MDS_RUN_LIVE=1` (or `--live`), verifies `https://micro-drama-studio.pages.dev` (overridable via `MDS_BASE_URL`) over HTTPS and headless Chrome.

2. **Node Built-in Serverless Contract Track (`node --test tests/functions_contract.test.mjs`)**:
   - Uses Node.js v22 `node:test` and `node:assert/strict` with zero external packages.
   - Imports `functions/api/checkout.js` and `functions/api/verify-session.js` directly as ESM modules, verifies zero-build compliance (no `require()`, no `module.exports`, no npm imports), and exercises `onRequestPost` / `onRequestGet` against Web `Request`/`Response` objects and an external Stripe API boundary stub on `globalThis.fetch`.

---

## 2. Feature-to-Test Matrix (`PROJECT.md § Feature Inventory`)

| # | Feature | Milestone | Tier 1 (Features, 5/feat) | Tier 2 (Boundaries, 5/feat) | Tier 3 (Pairwise) | Tier 4 (Scenarios) |
|---|---------|-----------|---------------------------|-----------------------------|-------------------|--------------------|
| 1 | Catalog & Release Sync | M1 | `test_f1_01` – `test_f1_05` | `test_f1_b01` – `test_f1_b05` | `test_p01_f1_f5`, `test_p02_f1_f2`, `test_p11_f1_f9` | `test_s01` |
| 2 | Asset Sheet Generation | M1 | `test_f2_01` – `test_f2_05` | `test_f2_b01` – `test_f2_b05` | `test_p02_f1_f2`, `test_p10_f2_f8` | `test_s01` |
| 3 | UX Movie Generation | M1 | `test_f3_01` – `test_f3_05` | `test_f3_b01` – `test_f3_b05` | `test_p03_f3_f5` | `test_s01` |
| 4 | Stripe Checkout & Verification API | M2 | `test_f4_01` – `test_f4_05` + `functions_contract.test.mjs` (19 tests) | `test_f4_b01` – `test_f4_b05` | `test_p04_f4_f6`, `test_p05_f4_f6` | `test_s02` |
| 5 | Frontend Video & Dynamic Manifests | M3 | `test_f5_01` – `test_f5_05` | `test_f5_b01` – `test_f5_b05` | `test_p01_f1_f5`, `test_p03_f3_f5`, `test_p06_f5_f6`, `test_p07_f5_f7`, `test_p09_f5_f8` | `test_s01`, `test_s05` |
| 6 | Frontend Stripe Integration | M3 | `test_f6_01` – `test_f6_05` | `test_f6_b01` – `test_f6_b05` | `test_p04_f4_f6`, `test_p05_f4_f6`, `test_p06_f5_f6`, `test_p08_f6_f7` | `test_s02` |
| 7 | Animated Interactive Seasonal Adornments with Sound | M3 | `test_f7_01` – `test_f7_05` | `test_f7_b01` – `test_f7_b05` | `test_p07_f5_f7`, `test_p08_f6_f7`, `test_p12_f7_f8` | `test_s04` |
| 8 | Movie Generation Flow UX | M3 | `test_f8_01` – `test_f8_05` | `test_f8_b01` – `test_f8_b05` | `test_p09_f5_f8`, `test_p10_f2_f8`, `test_p12_f7_f8` | `test_s03` |
| 9 | Git Push, Cloudflare Pages Deploy & E2E Pass | M4 | `test_f9_01` – `test_f9_05` | `test_f9_b01` – `test_f9_b05` | `test_p11_f1_f9` | `test_s05` |

### Test Counts Summary
- **Tier 1 (`tests/test_tier1_features.py`)**: 45 tests (5 per feature × 9 features)
- **Tier 2 (`tests/test_tier2_boundaries.py`)**: 45 tests (5 per feature × 9 features)
- **Tier 3 (`tests/test_tier3_pairwise.py`)**: 12 cross-feature pairwise tests
- **Tier 4 (`tests/test_tier4_scenarios.py`)**: 5 real-world Chrome E2E scenario tests
- **Node Contract Suite (`tests/functions_contract.test.mjs`)**: 19 Cloudflare Pages Function contract tests
- **Total**: **107** Python tests + **19** Node tests = **126** E2E tests

---

## 3. Run Commands & Environment Variables

```bash
# Run all E2E tiers + Node contract suite
python3 tests/run_e2e.py

# Run a single tier (1, 2, 3, or 4)
python3 tests/run_e2e.py --tier 1

# Output structured JSON report
python3 tests/run_e2e.py --json

# Run including live Cloudflare Pages checks
python3 tests/run_e2e.py --live

# Run Node serverless contract suite directly
node --test tests/functions_contract.test.mjs

# Run unittest directly
python3 -m unittest discover -s tests -p "test_tier*.py" -v
```

### Environment Variables
- `MDS_RUN_LIVE`: Set to `1` (or pass `--live`) to enable live HTTPS/Chrome checks against the deployed Cloudflare Pages site.
- `MDS_BASE_URL`: Override the live deployment URL (default: `https://micro-drama-studio.pages.dev`).

---

## 4. Intermediate-Track Expected Status (M1–M4 In-Progress)

While Milestones **M1–M4** are in-progress/planned:
- **Existing deliverables PASS honestly**: zero-build compliance, `ep01`–`ep10` manifest `AGENTS.md` validation, `continuity/` PNG/MP4 checks, `subs/*.ass` checks, existing backdrop poster images, Series Hub 10-card rendering, `#reset-unlock-btn`, mobile `9:16` viewport no-overflow, and zero console/page errors on load.
- **Unimplemented M1–M4 deliverables FAIL honestly with clear diagnostics**:
  - **M1**: `series_catalog.json` currently has 7/10 episodes (`ep08`–`ep10` missing) and `ep08`–`ep10` manifests use `"The Sunken Zero"`; `assets/char_a_sheet.png`, `assets/char_b_sheet.png`, `assets/prop_1.png`, and UX `.mp4` loops (`penthouse_loop.mp4`, `ring_macro_loop.mp4`, `series_trailer_9x16.mp4`) are not yet generated.
  - **M2**: `functions/api/checkout.js` and `functions/api/verify-session.js` do not exist yet (`functions_contract.test.mjs` and `test_f4_*` fail).
  - **M3**: `index.html` does not yet implement dynamic episode switching (`#episode-select`), inline `<video>` player/backdrops, `/api/checkout` & `/api/verify-session` wiring, seasonal adornments + WebAudio sound, or the 4-stage Movie Generation Flow.
  - **M4**: Live deployment checks (`--live`) will reflect the deployed state once M1–M3 are pushed and deployed.
