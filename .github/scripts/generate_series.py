#!/usr/bin/env python3
"""Generate a 10-episode 9:16 micro-drama series using Gemini (gemini-helium)."""

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from google import genai

MANIFESTS_DIR = Path("manifests")
REQUIRED_SCENE_KEYS = ("id", "duration_sec", "image_refs", "voice_refs", "prompt", "dialogue_windows")


def validate_manifest(m: dict) -> None:
    assert m.get("aspect") == "9:16", f"Invalid aspect: {m.get('aspect')}"
    assets = set((m.get("assets") or {}).keys())
    assert assets, "Manifest must define at least one asset"
    scenes = m.get("scenes") or []
    assert len(scenes) >= 2, "Episode must have at least 2 scenes"
    for s in scenes:
        for k in REQUIRED_SCENE_KEYS:
            assert k in s, f"Scene {s.get('id')} missing key '{k}'"
        refs = list(s.get("image_refs") or []) + re.findall(r"@[a-zA-Z0-9_]+", s.get("prompt", ""))
        for ref in refs:
            if ref.startswith("@"):
                assert ref in assets, f"Scene {s['id']} references undefined asset '{ref}'"


def main() -> None:
    premise = os.environ.get("SERIES_PREMISE", "").strip()
    if not premise:
        premise = (
            "Generate an original, high-stakes modern thriller or mystery micro-drama "
            "premise set in a sleek contemporary location with 2 core characters and 1 signature prop."
        )

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY is required.", file=sys.stderr)
        sys.exit(1)

    import urllib.request

    prompt = f"""
You are a vertical 9:16 micro-drama showrunner.
Premise: {premise}

Create a complete 10-episode Season 1 micro-drama JSON object with:
1. "series_title": catchy 2-5 word title.
2. "premise": 1-line logline.
3. "assets": object with "@char_a", "@char_b", "@prop_1". Each has:
   - "name", "role", "type" ("character" or "prop"), "sheet_path" ("assets/char_a_sheet.png", "assets/char_b_sheet.png", "assets/prop_1.png"), "prompt" (Nano Banana turnaround/prop prompt).
4. "episodes": array of 10 episode objects ("ep01" through "ep10").
   - Episodes 1-3 are free hooks ("free": true); Episodes 4-10 are gated ("free": false).
   - Each episode has: "episode" ("ep01".."ep10"), "episode_title", "logline", "cliffhanger", "free" (bool), and "scenes" (array of 2 scenes: "s01", "s02").
   - Each scene has: "id" ("s01" or "s02"), "title", "duration_sec": 8, "image_refs" (only using "@char_a", "@char_b", "@prop_1", or "continuity/epXX_char_a_kf_001.png"), "voice_refs" (array, e.g. ["continuity/epXX_char_a_voice.mp4"] for s02), "prompt" (vivid 9:16 Veo cinematography prompt referencing @char_a/@char_b/@prop_1), and "dialogue_windows" (1-2 objects with "speaker", "start_sec", "end_sec", "line" under 14 words).

Return ONLY valid JSON. No markdown fences.
"""

    import time
    import urllib.error

    res_json = None
    for attempt, model in enumerate(("gemini-helium", "gemini-helium", "gemini-3.5-flash-lite"), start=1):
        payload = json.dumps({"model": model, "input": prompt}).encode("utf-8")
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1/interactions?key={api_key}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                res_json = json.loads(resp.read().decode("utf-8"))
                break
        except (urllib.error.HTTPError, TimeoutError) as exc:
            print(f"Attempt {attempt} ({model}) failed: {exc}", flush=True)
            if attempt == 3:
                raise
            time.sleep(5 * attempt)

    raw = ""
    for step in res_json.get("steps", []):
        if step.get("type") == "model_output":
            for item in step.get("content", []):
                if item.get("type") == "text" and item.get("text"):
                    raw += item["text"]
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
    data = json.loads(raw)

    MANIFESTS_DIR.mkdir(parents=True, exist_ok=True)
    catalog = {
        "series_title": data["series_title"],
        "premise": data.get("premise", premise),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "aspect": "9:16",
        "episodes": [],
    }

    for ep in data["episodes"]:
        ep_id = ep["episode"]
        manifest = {
            "series_title": data["series_title"],
            "episode": ep_id,
            "episode_title": ep["episode_title"],
            "aspect": "9:16",
            "assets": data["assets"],
            "scenes": ep["scenes"],
        }
        validate_manifest(manifest)
        out_path = MANIFESTS_DIR / f"{ep_id}.json"
        out_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        ep_num = int(ep_id.replace("ep", ""))
        catalog["episodes"].append({
            "ep": ep_num,
            "episode": ep_id,
            "title": ep["episode_title"],
            "free": bool(ep.get("free", ep_num <= 3)),
            "logline": ep.get("logline", ""),
            "cliffhanger": ep.get("cliffhanger", ""),
            "youtube_url": "",
        })

    (MANIFESTS_DIR / "series_catalog.json").write_text(
        json.dumps(catalog, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Generated series '{data['series_title']}' with {len(catalog['episodes'])} validated episodes.")


if __name__ == "__main__":
    main()
