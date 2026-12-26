# Project: micro-drama-studio

## Architecture
- **Frontend (`index.html`)**: Zero-build single-file studio UI (vanilla HTML5, CSS3, ES6+ JS, relative paths) deployed to Cloudflare Pages (`https://micro-drama-studio.pages.dev`).
- **Serverless API (`functions/api/`)**: Zero-build Cloudflare Pages Functions (`checkout.js`, `verify-session.js`) using native Web `fetch` to Stripe REST API (`https://api.stripe.com/v1/checkout/sessions`).
- **Data & Media (`manifests/`, `assets/`, `continuity/`, `subs/`)**: Episode manifests (`ep01.json`–`ep10.json`), `series_catalog.json`, generated asset sheets and UX-enhancement `.mp4` loops (`assets/`), continuity keyframes/voice stems (`continuity/`), and GitHub Releases (`render-ep01`–`render-ep10`) for full episode `.mp4`s.

## Code Layout
- `/home/antigravity/ignatiusmw/micro-drama-studio/index.html` — Single-file studio UI (3D deck, storyboard, series hub, inline video player, seasonal adornments + WebAudio sound, 4-stage Movie Generation Flow, Stripe checkout client).
- `/home/antigravity/ignatiusmw/micro-drama-studio/functions/api/checkout.js` — Cloudflare Pages Function creating a Stripe Checkout Session.
- `/home/antigravity/ignatiusmw/micro-drama-studio/functions/api/verify-session.js` — Cloudflare Pages Function verifying Stripe Checkout Session payment status.
- `/home/antigravity/ignatiusmw/micro-drama-studio/manifests/series_catalog.json` — Master catalog of all 10 episodes (`ep01`–`ep10`) with GitHub Release URLs.
- `/home/antigravity/ignatiusmw/micro-drama-studio/manifests/ep01.json` .. `ep10.json` — Episode manifests (9:16, assets, scenes, dialogue_windows).
- `/home/antigravity/ignatiusmw/micro-drama-studio/assets/` — Character/prop sheets (`char_a_sheet.png`, `char_b_sheet.png`, `prop_1.png`), backdrops, and UX-enhancement `.mp4` loops (`penthouse_loop.mp4`, `ring_macro_loop.mp4`, `series_trailer_9x16.mp4`).

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| 1 | Catalog & Release Sync | Sync `manifests/series_catalog.json` for all 10 episodes (`ep01`–`ep10`) with `render-ep01`..`render-ep10` GitHub Release URLs and manifest validation | M1 | ORIGINAL_REQUEST / Survey 1 |
| 2 | Asset Sheet Generation | Generate missing `assets/char_a_sheet.png`, `assets/char_b_sheet.png`, `assets/prop_1.png` matching manifest definitions | M1 | ORIGINAL_REQUEST / Survey 1 |
| 3 | UX Movie Generation | Generate lightweight `<25 MiB` `.mp4` UX-enhancement movies (`penthouse_loop.mp4`, `ring_macro_loop.mp4`, `series_trailer_9x16.mp4`) via Gemini Omni Flash | M1 | ORIGINAL_REQUEST / Survey 3 |
| 4 | Stripe Checkout & Verification API | Zero-build Cloudflare Pages Functions `functions/api/checkout.js` and `functions/api/verify-session.js` + Cloudflare Pages `STRIPE_SECRET_KEY` secret | M2 | ORIGINAL_REQUEST / Survey 2 |
| 5 | Frontend Video & Dynamic Manifests | Dynamic `ep01`–`ep10` manifest loading, inline 9:16 `<video>` episode/trailer player, and `<video>` backdrop loops with poster fallback | M3 | ORIGINAL_REQUEST / Survey 2,3 |
| 6 | Frontend Stripe Integration | Wire unlock flow to `/api/checkout` and `/api/verify-session?session_id=...` with `DEFAULT_STRIPE_LINK` static fallback | M3 | ORIGINAL_REQUEST / Survey 2 |
| 7 | Animated Interactive Seasonal Adornments with Sound | Canvas/CSS interactive seasonal theme layer (Winter, Spring, Summer, Autumn, Off) with click/hover physics, WebAudio API procedural chimes/SFX, Sound On/Off toggle, and `prefers-reduced-motion` support | M3 | ORIGINAL_REQUEST / Survey 3 |
| 8 | Movie Generation Flow UX | Interactive 4-stage Studio Flow UI in `index.html` (Story Arc -> Asset Sheets -> 9:16 Prompt Sequencer -> Render/Export/Preview) | M3 | ORIGINAL_REQUEST / Survey 3 |
| 9 | Git Push, Cloudflare Pages Deploy & E2E Pass | Commit, push to `origin/main`, deploy to `micro-drama-studio.pages.dev`, and pass 100% E2E tests (Tiers 1–4) + Tier 5 adversarial hardening | M4 | ORIGINAL_REQUEST / Project Pattern |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | `M1_catalog_assets_movies` | Update `manifests/series_catalog.json` (`ep01`–`ep10`), validate `manifests/ep*.json`, generate `assets/char_a_sheet.png`, `assets/char_b_sheet.png`, `assets/prop_1.png`, and generate UX `.mp4` movies (`assets/penthouse_loop.mp4`, `assets/ring_macro_loop.mp4`, `assets/series_trailer_9x16.mp4`) | none | DONE |
| M2 | `M2_stripe_functions` | Create `functions/api/checkout.js` and `functions/api/verify-session.js` (zero-build, native `fetch`), configure `STRIPE_SECRET_KEY` on Cloudflare Pages | none | DONE |
| M3 | `M3_frontend_ux_flow` | Upgrade `index.html`: dynamic episode loading, inline `<video>` player & video backdrops, Stripe API client, interactive seasonal adornments + WebAudio sound, and 4-stage Movie Generation Flow | M1, M2 | DONE |
| M4 | `M4_deploy_push_final` | Git commit & push to `main`, Cloudflare Pages deploy (`micro-drama-studio.pages.dev`), and Final Milestone E2E pass (Phase 1: Tiers 1–4; Phase 2: Tier 5 adversarial hardening) | M1, M2, M3, E2E Track | IN_PROGRESS |

## Interface Contracts

### `index.html` ↔ `functions/api/checkout.js`
- `POST /api/checkout`
  - Request JSON (optional): `{ "episode": "ep04", "success_url": "...", "cancel_url": "..." }`
  - Response `200 OK`: `{ "id": "cs_...", "url": "https://checkout.stripe.com/..." }`
  - Error `4xx/5xx`: `{ "error": "..." }`

### `index.html` ↔ `functions/api/verify-session.js`
- `GET /api/verify-session?session_id={cs_...}`
  - Response `200 OK` (paid): `{ "paid": true, "status": "complete", "payment_status": "paid", "session_id": "cs_..." }`
  - Response `200 OK` / `400` / `404` (unpaid or invalid): `{ "paid": false, "error": "..." }`

### `index.html` ↔ `manifests/series_catalog.json`
- Schema:
  ```json
  {
    "series_title": "Silent Vault",
    "generated_at": "<ISO8601>",
    "episodes": [
      {
        "episode": "ep01",
        "title": "...",
        "logline": "...",
        "free": true,
        "youtube_url": "",
        "youtube_pending": true,
        "release_url": "https://github.com/ignatiusmw/micro-drama-studio/releases/download/render-ep01/ep01_final.mp4"
      }
    ]
  }
  ```
- All 10 episodes (`ep01`–`ep10`) present; `ep01`–`ep03` have `"free": true`, `ep04`–`ep10` have `"free": false`.
