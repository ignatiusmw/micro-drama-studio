#!/usr/bin/env python3
"""Daily 60+ Shorts Factory (+20/day every week) for Flow Arc Micro-Dramas.

Launch baseline (2026-12-27): 60 Shorts/day.
Weekly ramp: +20 Shorts/day every 7 days (Week 0: 60, Week 1: 80, Week 2: 100, ...).
"""

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

LAUNCH_DATE = dt.date(2026, 12, 27)
BASE_DAILY_TARGET = 60
WEEKLY_INCREMENT = 20

PILLARS = [
    (
        "Human Body Science",
        "Everyday human-body curiosity with a surprising biological or nervous-system twist (e.g., yawning, hiccups, goosebumps, brain freeze, pupil dilation).",
    ),
    (
        "Engineering Mysteries",
        "High-stakes real-world engineering failures, near-misses, or hidden design breakthroughs told with ticking-clock tension.",
    ),
    (
        "Retail & Consumer Psychology",
        "Hidden behavioral economics, sensory design, and pricing psychology tricks viewers walk past every week.",
    ),
    (
        "Micro-Drama Suspense",
        "Character-driven 45-second mystery with a tangible physical clue in Scene 1 and an identity or motive twist in Scene 3.",
    ),
]


def compute_daily_target(target_date: dt.date) -> int:
    weeks = max(0, (target_date - LAUNCH_DATE).days // 7)
    return BASE_DAILY_TARGET + WEEKLY_INCREMENT * weeks


def _post_json(url: str, payload: dict, headers: dict, timeout: int = 120) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "micro-drama-studio/1.0", **headers},
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                wait = 8 * (2**attempt)
                print(f"[llm] HTTP {exc.code} on {url}, retrying in {wait}s...", file=sys.stderr, flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {exc.code} from {url}: {exc.read().decode('utf-8', errors='replace')[:500]}") from exc
    raise RuntimeError(f"Exhausted retries for {url}")


def _extract_json(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", text[start : end + 1]), strict=False)
        raise


def generate_batch_manifests(pillar_name: str, pillar_desc: str, count: int, seed_offset: int) -> list[dict]:
    prompt = f"""Generate {count} distinct, high-retention 9:16 YouTube Shorts manifests for "Flow Arc Shorts".
Pillar: {pillar_name} — {pillar_desc}
Batch seed offset: {seed_offset}. Every title MUST be a compelling curiosity-driven question or high-stakes hook.

Return ONLY valid JSON with key "shorts" (array of {count} objects). Each object MUST have:
- "episode_title": string (curiosity-first title, max 85 chars)
- "concept_taught": string (the surprising mechanism or concept)
- "takeaway_skill": string (1 practical observation or takeaway)
- "char_prompt": string (photorealistic 9:16 subject visual prompt, no text)
- "prop_prompt": string (photorealistic 9:16 key object/diagram visual prompt, no text)
- "scenes": array of exactly 3 scenes with id "s01", "s02", "s03":
  Each scene has:
  - "id": "s01" | "s02" | "s03"
  - "duration_sec": 14 (for s01), 16 (for s02), 15 (for s03)
  - "prompt": detailed 9:16 cinematic visual prompt (photorealistic, no text)
  - "dialogue_windows": array of 2 objects with "speaker" ("Narrator"), "start_sec" (0.3 and 7.2), "end_sec" (6.9 and 14.0), and "line" (12-20 punchy spoken words).
"""
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key:
        try:
            res = _post_json(
                "https://api.groq.com/openai/v1/chat/completions",
                {
                    "model": "openai/gpt-oss-120b",
                    "messages": [
                        {"role": "system", "content": "You are a viral YouTube Shorts showrunner. Return ONLY valid JSON."},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.8,
                    "max_completion_tokens": 8192,
                    "response_format": {"type": "json_object"},
                },
                {"Authorization": f"Bearer {groq_key}"},
            )
            data = _extract_json(res["choices"][0]["message"]["content"])
            if isinstance(data.get("shorts"), list) and data["shorts"]:
                return data["shorts"][:count]
        except Exception as exc:
            print(f"[plan] Groq fallback: {exc}", file=sys.stderr, flush=True)

    gem_key = (os.environ.get("PAID_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if gem_key:
        res = _post_json(
            f"https://generativelanguage.googleapis.com/v1/interactions?key={gem_key}",
            {"model": "gemini-3.5-flash-lite", "input": prompt},
            {},
            timeout=180,
        )
        raw = "".join(
            item.get("text", "")
            for step in res.get("steps", [])
            if step.get("type") == "model_output"
            for item in step.get("content", [])
            if item.get("type") == "text"
        )
        data = _extract_json(raw)
        if isinstance(data.get("shorts"), list) and data["shorts"]:
            return data["shorts"][:count]

    raise RuntimeError("No LLM provider succeeded for batch generation.")


def to_manifest(item: dict) -> dict:
    scenes = []
    for idx, s in enumerate((item.get("scenes") or [])[:3]):
        sid = s.get("id") or f"s0{idx + 1}"
        scenes.append({
            "id": sid,
            "duration_sec": int(s.get("duration_sec", 15)),
            "image_refs": ["@char_a"] if idx == 0 else (["@prop_1"] if idx == 1 else ["@char_a", "@prop_1"]),
            "voice_refs": ["@char_a"],
            "prompt": s.get("prompt", "Vertical 9:16 cinematic scene, photorealistic, no text."),
            "dialogue_windows": s.get("dialogue_windows") or [
                {"speaker": "Narrator", "start_sec": 0.3, "end_sec": 13.5, "line": item.get("episode_title", "")}
            ],
        })
    return {
        "aspect": "9:16",
        "series_title": "Flow Arc Shorts",
        "episode_title": item.get("episode_title", "Curiosity Short"),
        "concept_taught": item.get("concept_taught", ""),
        "takeaway_skill": item.get("takeaway_skill", ""),
        "assets": {
            "@char_a": {
                "name": "Narrator",
                "role": "Host",
                "sheet_path": "assets/series/flow-arc-shorts/char_a_sheet.png",
                "prompt": item.get("char_prompt", "Vertical 9:16 cinematic host frame, no text."),
            },
            "@prop_1": {
                "name": "Key Visual",
                "role": "Evidence Prop",
                "sheet_path": "assets/series/flow-arc-shorts/prop_1.png",
                "prompt": item.get("prop_prompt", "Vertical 9:16 detailed close-up, no text."),
            },
        },
        "scenes": scenes,
    }


def cmd_plan(args: argparse.Namespace) -> None:
    target_date = dt.date.fromisoformat(args.date)
    count = args.count if args.count > 0 else compute_daily_target(target_date)
    date_tag = target_date.strftime("%Y%m%d")
    out_dir = Path(f"manifests/shorts/{args.date}")
    out_dir.mkdir(parents=True, exist_ok=True)

    generated_ids: list[str] = []
    idx = 0
    batch_num = 0
    while len(generated_ids) < count:
        chunk = min(10, count - len(generated_ids))
        pillar_name, pillar_desc = PILLARS[batch_num % len(PILLARS)]
        items = generate_batch_manifests(pillar_name, pillar_desc, chunk, batch_num * 100)
        for item in items:
            idx += 1
            short_id = f"short_{date_tag}_{idx:03d}"
            manifest_path = out_dir / f"{short_id}.json"
            manifest_path.write_text(json.dumps(to_manifest(item), indent=2) + "\n", encoding="utf-8")
            generated_ids.append(short_id)
        batch_num += 1
        time.sleep(2)

    batch_meta = {
        "date": args.date,
        "daily_target": count,
        "weeks_since_launch": max(0, (target_date - LAUNCH_DATE).days // 7),
        "short_ids": generated_ids,
    }
    (out_dir / "batch.json").write_text(json.dumps(batch_meta, indent=2) + "\n", encoding="utf-8")
    print(f"Planned {len(generated_ids)} Shorts for {args.date} in {out_dir}")


def cmd_run_shard(args: argparse.Namespace) -> None:
    batch_path = Path(f"manifests/shorts/{args.date}/batch.json")
    batch = json.loads(batch_path.read_text(encoding="utf-8"))
    all_ids = batch["short_ids"]
    my_ids = [sid for i, sid in enumerate(all_ids) if i % args.total_shards == args.shard]
    print(f"Shard {args.shard}/{args.total_shards}: processing {len(my_ids)} Shorts")

    for sid in my_ids:
        manifest_file = f"manifests/shorts/{args.date}/{sid}.json"
        env = {**os.environ, "MANIFEST_PATH": manifest_file, "VIDEO_ENGINE": "ffmpeg_kenburns"}
        subprocess.run(["python3", ".github/scripts/render_episode.py", sid, "--assemble"], env=env, check=True)
        subprocess.run(["python3", ".github/scripts/upload_youtube.py", sid], env=env, check=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily 60+ Shorts Factory (+20/week)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--date", default=dt.date.today().isoformat())
    p_plan.add_argument("--count", type=int, default=0)

    p_shard = sub.add_parser("run-shard")
    p_shard.add_argument("--date", default=dt.date.today().isoformat())
    p_shard.add_argument("--shard", type=int, required=True)
    p_shard.add_argument("--total-shards", type=int, default=10)

    args = parser.parse_args()
    if args.cmd == "plan":
        cmd_plan(args)
    elif args.cmd == "run-shard":
        cmd_run_shard(args)


if __name__ == "__main__":
    main()
