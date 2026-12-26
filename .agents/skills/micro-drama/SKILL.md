---
name: micro-drama
description: 4-stage AI micro-drama production pipeline for vertical 9:16 episodic series (Story Arc, Nano Banana Asset Sheets, Veo Video Prompts, and GitHub Actions Continuity & Assembly).
---

# Micro-Drama Production Pipeline

All episodes in this studio are vertical (`9:16`, `1080x1920`) and tracked via `manifests/epXX.json`. Follow these 4 stages in order.

---

## Stage 1: Story Arc (1-Line Premise -> 10 Episodes)
Transform a 1-line premise into a tight 10-episode micro-drama season (60–90 seconds per episode, 2–4 scenes per episode):
1. **Episodes 1–3 (Free Hook)**: Establish the central conflict, core cast (`@char_a`, `@char_b`), and signature prop (`@prop_1`). End Episode 3 on a major reversal.
2. **Episodes 4–9 (Escalation)**: Each episode must open by resolving or reframing the prior cliffhanger within 5 seconds and end on a sharp twist cliffhanger.
3. **Episode 10 (Season Finale)**: Pay off the central mystery while planting a Season 2 hook.

---

## Stage 2: Asset Sheets (Nano Banana)
Generate consistent visual anchors before writing video prompts:
- **Multi-Angle Character Sheets (`@char_*`)**:
  - Produce a 3-view turnaround prompt (front, 3/4 profile, side) on a neutral studio backdrop, specifying exact wardrobe, hair, lighting, and facial features.
  - Save reference sheets under `assets/char_a_sheet.png`, `assets/char_b_sheet.png`, etc.
- **Chained Prop Prompts (`@prop_*`)**:
  - Chain prop generation from the primary character/environment style (same color temperature, lens, and material finish) so props match scene lighting.
  - Save prop references under `assets/prop_1.png`, etc.
- Register every asset in `manifests/epXX.json` under `"assets"` with keys starting with `@` (e.g., `"@char_a"`, `"@char_b"`, `"@prop_1"`).

---

## Stage 3: Video Prompts (9:16 Veo Scene Prompts)
Author each scene in `manifests/epXX.json` under `"scenes"` with:
- `id`: Scene identifier (e.g., `"s01"`, `"s02"`).
- `duration_sec`: Clip length (typically `8` seconds per Veo generation).
- `image_refs`: Array of asset keys or continuity keyframe paths (`assets/...` or `continuity/...`).
- `voice_refs`: Array of blank-video voice stem paths (`continuity/epXX_char_a_voice.mp4`) for vocal continuity.
- `prompt`: Vertical `9:16` cinematography prompt referencing `@char_*` and `@prop_*` tags, camera movement, lighting, and blocking.
- `dialogue_windows`: Array of `{ "speaker": "@char_a", "start_sec": 0, "end_sec": 3.5, "line": "..." }` entries.

### Manifest Validation Rules
Before committing any `manifests/ep*.json`:
- `"aspect"` MUST equal `"9:16"`.
- Every `@char_*` or `@prop_*` tag referenced in `scenes` MUST exist in `"assets"`.

---

## Stage 4: Continuity & Assembly (GitHub Actions)
Use `.github/workflows/render-episode.yml` via `workflow_dispatch`:
1. **Extract Continuity (`mode: extract_continuity`)**:
   - Inputs: `episode` (e.g. `ep01`), `scene_file` (e.g. `clips/ep01_s01.mp4`), `voice_start`, `voice_end`, `character`.
   - Extracts blocking keyframes (`fps=1/8,scale=1080:1920`) and a blank `1080x1920` black-video + isolated audio `.mp4` voice stem into `continuity/`, then commits and pushes them back to `main`.
   - Feed these `continuity/` outputs into subsequent scenes' `image_refs` and `voice_refs` to lock character appearance and voice timbre.
2. **Assemble Final (`mode: assemble_final`)**:
   - Stitches `clips/${episode}_s01.mp4` + `clips/${episode}_s02.mp4` using `xfade` + `acrossfade`.
   - Burns in `subs/${episode}.ass` if present.
   - Appends a `0.15s` white flash + B&W zoom freeze-frame cliffhanger.
   - Uploads `${episode}_final.mp4` to GitHub Releases.
