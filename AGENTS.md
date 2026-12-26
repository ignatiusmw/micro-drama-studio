# AGENTS.md — Micro-Drama Studio

## Architecture Constraints
- **Zero-build only**: Pure vanilla HTML5, CSS3, and ES6+ JavaScript.
- **No build tools or frameworks**: Never add `package.json`, `npm`, `node_modules`, React, Vite, Tailwind, or bundlers.
- **Single-file frontend**: Keep the studio UI in `index.html` using relative paths so it deploys directly to Cloudflare Pages.

## Production & Continuity Rules
- Read and follow `.agents/skills/micro-drama/SKILL.md` for all 4 pipeline stages:
  1. Story Arc (10-episode arc with cliffhangers)
  2. Asset Sheets (Nano Banana character & chained prop prompts)
  3. Video Prompts (9:16 Veo prompts with `@character` / `@prop` tags)
  4. Continuity & Assembly (GitHub Actions keyframe/voice extraction & final render)

## Pre-Commit Validation
Every `manifests/ep*.json` file MUST pass these checks before committing:
1. `"aspect"` is strictly `"9:16"`.
2. Every `@character` and `@prop` tag used in `scenes[].prompt`, `scenes[].image_refs`, or `scenes[].voice_refs` is defined in `assets`.
3. Every scene specifies `id`, `duration_sec`, `image_refs`, `voice_refs`, `prompt`, and `dialogue_windows`.
