#!/usr/bin/env python3
"""Generate a 10-episode 9:16 micro-drama series with multi-provider fallback (Groq -> Hugging Face -> Gemini)."""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MANIFESTS_DIR = Path("manifests")
REQUIRED_SCENE_KEYS = ("id", "duration_sec", "image_refs", "voice_refs", "prompt", "dialogue_windows")

PROVIDER_ORDER = {
    "auto": ["groq", "huggingface", "gemini"],
    "groq": ["groq"],
    "huggingface": ["huggingface"],
    "gemini": ["gemini"],
}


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


def _extract_json_text(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


def _http_post_json(url: str, payload: dict, headers: dict, timeout: int = 120) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "micro-drama-studio/1.0", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _call_groq(prompt: str, api_key: str) -> tuple[dict, str]:
    models = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b")
    last_exc = None
    for attempt, model in enumerate(models, start=1):
        try:
            res = _http_post_json(
                "https://api.groq.com/openai/v1/chat/completions",
                {
                    "model": model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a vertical 9:16 micro-drama showrunner. Return ONLY valid JSON.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.7,
                    "response_format": {"type": "json_object"},
                },
                {"Authorization": f"Bearer {api_key}"},
                timeout=90,
            )
            raw = res["choices"][0]["message"]["content"]
            return _extract_json_text(raw), model
        except Exception as exc:
            last_exc = exc
            print(f"[groq] Attempt {attempt} ({model}) failed: {exc}", flush=True)
            time.sleep(2 * attempt)
    raise RuntimeError(f"All Groq models failed: {last_exc}")


def _call_huggingface(prompt: str, hf_token: str) -> tuple[dict, str]:
    models = ("Qwen/Qwen2.5-72B-Instruct", "meta-llama/Llama-3.3-70B-Instruct")
    last_exc = None
    for attempt, model in enumerate(models, start=1):
        try:
            res = _http_post_json(
                "https://router.huggingface.co/v1/chat/completions",
                {
                    "model": model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a vertical 9:16 micro-drama showrunner. Return ONLY valid JSON.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.7,
                    "max_tokens": 8192,
                },
                {"Authorization": f"Bearer {hf_token}"},
                timeout=120,
            )
            raw = res["choices"][0]["message"]["content"]
            return _extract_json_text(raw), model
        except Exception as exc:
            last_exc = exc
            print(f"[huggingface] Attempt {attempt} ({model}) failed: {exc}", flush=True)
            time.sleep(3 * attempt)
    raise RuntimeError(f"All Hugging Face models failed: {last_exc}")


def _call_gemini(prompt: str, api_key: str) -> tuple[dict, str]:
    models = ("gemini-helium", "gemini-3.5-flash-lite")
    last_exc = None
    for attempt, model in enumerate(models, start=1):
        try:
            res_json = _http_post_json(
                f"https://generativelanguage.googleapis.com/v1/interactions?key={api_key}",
                {"model": model, "input": prompt},
                {},
                timeout=180,
            )
            raw = ""
            for step in res_json.get("steps", []):
                if step.get("type") == "model_output":
                    for item in step.get("content", []):
                        if item.get("type") == "text" and item.get("text"):
                            raw += item["text"]
            return _extract_json_text(raw), model
        except Exception as exc:
            last_exc = exc
            print(f"[gemini] Attempt {attempt} ({model}) failed: {exc}", flush=True)
            time.sleep(5 * attempt)
    raise RuntimeError(f"All Gemini models failed: {last_exc}")


def generate_with_fallback(prompt: str, provider_mode: str = "auto") -> tuple[dict, str, str]:
    order = PROVIDER_ORDER.get(provider_mode, PROVIDER_ORDER["auto"])
    errors = []
    for provider in order:
        if provider == "groq":
            key = os.environ.get("GROQ_API_KEY", "").strip()
            if not key:
                errors.append("groq: GROQ_API_KEY not set")
                continue
            try:
                data, model = _call_groq(prompt, key)
                return data, "groq", model
            except Exception as exc:
                errors.append(f"groq: {exc}")
        elif provider == "huggingface":
            token = os.environ.get("HF_TOKEN", "").strip()
            if not token:
                errors.append("huggingface: HF_TOKEN not set")
                continue
            try:
                data, model = _call_huggingface(prompt, token)
                return data, "huggingface", model
            except Exception as exc:
                errors.append(f"huggingface: {exc}")
        elif provider == "gemini":
            key = os.environ.get("GEMINI_API_KEY", "").strip()
            if not key:
                errors.append("gemini: GEMINI_API_KEY not set")
                continue
            try:
                data, model = _call_gemini(prompt, key)
                return data, "gemini", model
            except Exception as exc:
                errors.append(f"gemini: {exc}")

    raise RuntimeError("All LLM providers failed: " + " | ".join(errors))


def main() -> None:
    premise = os.environ.get("SERIES_PREMISE", "").strip()
    if not premise:
        premise = (
            "Generate an original, high-stakes modern thriller or mystery micro-drama "
            "premise set in a sleek contemporary location with 2 core characters and 1 signature prop."
        )

    provider_mode = os.environ.get("LLM_PROVIDER", "auto").strip().lower() or "auto"

    prompt = f"""
You are a vertical 9:16 micro-drama showrunner.
Premise: {premise}

Create a complete 10-episode Season 1 micro-drama JSON object with:
1. "series_title": catchy 2-5 word title.
2. "premise": 1-line logline.
3. "assets": object with EXACTLY keys "@char_a", "@char_b", "@prop_1". Each has:
   - "name", "role", "type" ("character" or "prop"), "sheet_path" ("assets/char_a_sheet.png", "assets/char_b_sheet.png", "assets/prop_1.png"), "prompt" (Nano Banana turnaround/prop prompt).
4. "episodes": array of EXACTLY 10 episode objects ("ep01" through "ep10").
   - Episodes 1-3 are free hooks ("free": true); Episodes 4-10 are gated ("free": false).
   - Each episode has: "episode" ("ep01".."ep10"), "episode_title", "logline", "cliffhanger", "free" (bool), and "scenes" (array of 2 scenes: "s01", "s02").
   - Each scene MUST have ALL 6 keys: "id" ("s01" or "s02"), "title", "duration_sec": 8, "image_refs" (only using "@char_a", "@char_b", "@prop_1", or "continuity/epXX_char_a_kf_001.png"), "voice_refs" (array, e.g. ["continuity/epXX_char_a_voice.mp4"] for s02, [] for s01), "prompt" (vivid 9:16 Veo cinematography prompt referencing ONLY @char_a, @char_b, @prop_1), and "dialogue_windows" (1-2 objects with "speaker", "start_sec", "end_sec", "line" under 14 words).

Return ONLY valid JSON. No markdown fences.
"""

    data, provider_used, model_used = generate_with_fallback(prompt, provider_mode)
    print(f"Generated raw series via {provider_used} ({model_used})", flush=True)

    MANIFESTS_DIR.mkdir(parents=True, exist_ok=True)
    catalog = {
        "series_title": data["series_title"],
        "premise": data.get("premise", premise),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "aspect": "9:16",
        "provider_used": provider_used,
        "model_used": model_used,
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
        repo_slug = os.environ.get("GITHUB_REPOSITORY", "ignatiusmw/micro-drama-studio")
        catalog["episodes"].append({
            "ep": ep_num,
            "episode": ep_id,
            "title": ep["episode_title"],
            "free": bool(ep.get("free", ep_num <= 3)),
            "logline": ep.get("logline", ""),
            "cliffhanger": ep.get("cliffhanger", ""),
            "youtube_url": "",
            "release_url": f"https://github.com/{repo_slug}/releases/download/render-{ep_id}/{ep_id}_final.mp4",
        })

    (MANIFESTS_DIR / "series_catalog.json").write_text(
        json.dumps(catalog, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Generated series '{data['series_title']}' with {len(catalog['episodes'])} validated episodes via {provider_used}/{model_used}.")


if __name__ == "__main__":
    main()
