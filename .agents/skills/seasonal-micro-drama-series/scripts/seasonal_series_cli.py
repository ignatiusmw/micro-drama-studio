#!/usr/bin/env python3
"""Seasonal Micro-Drama Series Factory CLI.

Generates, validates, and indexes seasonal 10-episode 9:16 micro-drama series
with two-batch generation, rate limiting, and multi-provider LLM fallback.
"""

# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib import error as urllib_error
from urllib import request as urllib_request

REQUIRED_SCENE_KEYS = (
    "id",
    "duration_sec",
    "image_refs",
    "voice_refs",
    "prompt",
    "dialogue_windows",
)


class RateLimitError(Exception):
    """Raised when an API rate limit is exceeded after retries."""


class LLMFallbackClient:
    """Multi-provider LLM JSON client with monotonic pacing and 429/5xx backoff."""

    REQUESTS_PER_SECOND = 0.5

    def __init__(self, provider: str = "auto"):
        self.provider = provider
        self.delay = 1.0 / self.REQUESTS_PER_SECOND
        self.last_request_time = 0.0

    def _wait_for_rate_limit(self) -> None:
        elapsed = time.monotonic() - self.last_request_time
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)

    def _post_json(
        self, url: str, payload: dict, headers: dict, timeout: int = 120, retries: int = 3
    ) -> dict:
        body_bytes = json.dumps(payload).encode("utf-8")
        for attempt in range(retries):
            self._wait_for_rate_limit()
            req = urllib_request.Request(
                url,
                data=body_bytes,
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "micro-drama-studio/1.0",
                    **headers,
                },
                method="POST",
            )
            try:
                with urllib_request.urlopen(req, timeout=timeout) as resp:
                    self.last_request_time = time.monotonic()
                    return json.loads(resp.read().decode("utf-8"))
            except urllib_error.HTTPError as exc:
                self.last_request_time = time.monotonic()
                if exc.code == 429:
                    wait = 8 * (2**attempt)
                    print(
                        f"Rate limited (429) on {url}, retrying in {wait}s "
                        f"(attempt {attempt + 1}/{retries})...",
                        file=sys.stderr,
                    )
                    if attempt == retries - 1:
                        raise RateLimitError(
                            f"HTTP 429 Too Many Requests from {url} "
                            f"(limit {self.REQUESTS_PER_SECOND} req/s)."
                        ) from exc
                    time.sleep(wait)
                    continue
                if exc.code >= 500:
                    wait = 2**attempt
                    print(
                        f"Server error {exc.code} on {url}, retrying in {wait}s...",
                        file=sys.stderr,
                    )
                    if attempt == retries - 1:
                        raise RuntimeError(
                            f"Server error {exc.code} from {url} after {retries} retries."
                        ) from exc
                    time.sleep(wait)
                    continue
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:1000]
                except OSError:
                    err_body = str(exc.reason)
                raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc
            except urllib_error.URLError as exc:
                if attempt == retries - 1:
                    raise RuntimeError(
                        f"Failed to connect to {url} after {retries} attempts: {exc}"
                    ) from exc
                time.sleep(2**attempt)
        raise RuntimeError(f"Exhausted retries for {url}")

    @staticmethod
    def _extract_json(raw: str) -> dict:
        text = raw.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
        try:
            return json.loads(text, strict=False)
        except json.JSONDecodeError:
            start, end = text.find("{"), text.rfind("}")
            if start != -1 and end > start:
                candidate = re.sub(r",\s*([}\]])", r"\1", text[start : end + 1])
                return json.loads(candidate, strict=False)
            raise

    def _call_groq(self, prompt: str) -> tuple[dict, str, str]:
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if not key:
            raise RuntimeError("GROQ_API_KEY not set")
        model = "openai/gpt-oss-120b"
        res = self._post_json(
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
                "max_completion_tokens": 8192,
                "response_format": {"type": "json_object"},
            },
            {"Authorization": f"Bearer {key}"},
            retries=4,
        )
        return self._extract_json(res["choices"][0]["message"]["content"]), "groq", model

    def _call_huggingface(self, prompt: str) -> tuple[dict, str, str]:
        token = os.environ.get("HF_TOKEN", "").strip()
        if not token:
            raise RuntimeError("HF_TOKEN not set")
        model = "Qwen/Qwen2.5-72B-Instruct"
        res = self._post_json(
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
            {"Authorization": f"Bearer {token}"},
            retries=2,
        )
        return self._extract_json(res["choices"][0]["message"]["content"]), "huggingface", model

    def _call_gemini(self, prompt: str) -> tuple[dict, str, str]:
        key = (
            os.environ.get("PAID_GEMINI_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or ""
        ).strip()
        if not key:
            raise RuntimeError("GEMINI_API_KEY not set")
        last_exc: Exception | None = None
        for model in ("gemini-helium", "gemini-3.5-flash-lite"):
            try:
                res = self._post_json(
                    f"https://generativelanguage.googleapis.com/v1/interactions?key={key}",
                    {"model": model, "input": prompt},
                    {},
                    timeout=180,
                    retries=3,
                )
                raw = ""
                for step in res.get("steps", []):
                    if step.get("type") == "model_output":
                        for item in step.get("content", []):
                            if item.get("type") == "text" and item.get("text"):
                                raw += item["text"]
                return self._extract_json(raw), "gemini", model
            except Exception as exc:
                last_exc = exc
        raise RuntimeError(f"All Gemini models failed: {last_exc}")

    def generate_json(self, prompt: str) -> tuple[dict, str, str]:
        order = {
            "auto": ("groq", "huggingface", "gemini"),
            "groq": ("groq",),
            "huggingface": ("huggingface",),
            "gemini": ("gemini",),
        }.get(self.provider, ("groq", "huggingface", "gemini"))
        errors = []
        for prov in order:
            try:
                if prov == "groq":
                    return self._call_groq(prompt)
                if prov == "huggingface":
                    return self._call_huggingface(prompt)
                if prov == "gemini":
                    return self._call_gemini(prompt)
            except Exception as exc:
                errors.append(f"{prov}: {exc}")
                print(f"[fallback] {prov} failed: {exc}", file=sys.stderr)
        raise RuntimeError("All LLM providers failed: " + " | ".join(errors))


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def validate_manifest(m: dict) -> list[str]:
    errs = []
    if m.get("aspect") != "9:16":
        errs.append(f"Invalid aspect: {m.get('aspect')}")
    assets = set((m.get("assets") or {}).keys())
    if not assets:
        errs.append("Manifest must define at least one asset")
    scenes = m.get("scenes") or []
    if len(scenes) < 2:
        errs.append("Episode must have at least 2 scenes")
    for s in scenes:
        if not isinstance(s, dict):
            errs.append(f"Scene entry must be object, got {type(s).__name__}")
            continue
        sid = s.get("id", "unknown")
        for k in REQUIRED_SCENE_KEYS:
            if k not in s:
                errs.append(f"Scene {sid} missing key '{k}'")
        refs = (
            list(s.get("image_refs") or [])
            + list(s.get("voice_refs") or [])
            + re.findall(r"@[a-zA-Z0-9_]+", s.get("prompt", ""))
        )
        for ref in refs:
            if isinstance(ref, str) and ref.startswith("@") and ref not in assets:
                errs.append(f"Scene {sid} references undefined asset '{ref}'")
    return errs


def cmd_seasonal_brief(args: argparse.Namespace) -> dict:
    target_date = date.fromisoformat(args.date) if args.date else date.today()
    month = target_date.month
    if month in (12, 1):
        season = "Winter / Holiday / New Year"
        templates = [
            (
                "Winter Solstice & Alpine Holiday Mystery",
                "During a blizzard at an Alpine winter chalet, a snowbound heiress discovers a frost-locked brass locket that reveals her late grandfather's hidden will—and the rival guest plotting to steal it before Boxing Day.",
            ),
            (
                "New Year's Eve Midnight Countdown Thriller",
                "On New Year's Eve aboard a luxury snowbound sleeper train racing toward the Midnight Alps, a watchmaker's daughter discovers a golden countdown pocket watch that proves one passenger is planning a midnight vault switch before the ball drops.",
            ),
            (
                "January Deep-Freeze Tech Heist",
                "Trapped in a sub-zero Arctic glass observatory during a geomagnetic storm, a security engineer finds an encrypted ice-core capsule that exposes her co-founder's sabotage.",
            ),
        ]
    elif month in (2,):
        season = "Late Winter / Valentine's & Lunar New Year"
        templates = [
            (
                "Valentine's Masquerade Noir",
                "At a candlelit rooftop masquerade on Valentine's Eve, a forensic jeweler spots a stolen ruby brooch on her estranged fiancé—and a countdown timer hidden inside the clasp.",
            ),
            (
                "Lantern Festival Secret",
                "During a rain-slicked Lantern Festival night market, a calligrapher's apprentice decodes a crimson silk lantern message that links her family's vanished heirloom to a rival syndicate.",
            ),
        ]
    elif month in (3, 4, 5):
        season = "Spring / Renewal & Blossom"
        templates = [
            (
                "Cherry Blossom Estate Mystery",
                "At a spring botanical auction, a conservator finds a pressed-blossom cipher inside a greenhouse glasshouse key that unlocks a decades-old disappearance.",
            ),
            (
                "Spring Gala Insider",
                "Hours before a rain-soaked spring fashion gala, a patternmaker uncovers a micro-chip sewn into the flagship gown that proves the creative director faked her own identity.",
            ),
        ]
    elif month in (6, 7, 8):
        season = "Summer / Solstice & Coastal Heat"
        templates = [
            (
                "Mediterranean Yacht Conspiracy",
                "Aboard a sun-bleached superyacht off Amalfi during the summer solstice, a marine archivist retrieves a salt-crusted brass compass that points to a sunken ledger.",
            ),
            (
                "Midnight Heatwave Blackout",
                "During a record summer blackout in a neon coastal high-rise, an elevator technician intercepts a burner phone whose voicemail reveals the penthouse host never left the building.",
            ),
        ]
    else:
        season = "Autumn / Harvest & Midnight Masquerade"
        templates = [
            (
                "Autumn Vineyard Inheritance",
                "At a misty autumn harvest dinner in a hillside estate, a sommelier uncorks a vintage bottle whose waxed cork conceals the true deed to the vineyard.",
            ),
            (
                "October Midnight Archive",
                "On a fog-drenched Halloween eve inside a private rare-books library, an archivist unlocks a silver-clasped folio that predicts the exact guest who will vanish at midnight.",
            ),
        ]

    ideas = [
        {"season_theme": theme, "premise": prem}
        for theme, prem in templates[: args.count]
    ]
    return {
        "date": target_date.isoformat(),
        "season": season,
        "count": len(ideas),
        "ideas": ideas,
    }


def cmd_generate(args: argparse.Namespace) -> dict:
    manifests_dir = Path(args.manifests_dir)
    manifests_dir.mkdir(parents=True, exist_ok=True)
    client = LLMFallbackClient(provider=args.provider)

    prompt_p1 = f"""
You are an award-winning vertical 9:16 micro-drama showrunner AND frontier AI systems educator.
Season Theme: {args.season_theme}
Premise: {args.premise}

Create Part 1 (Episodes ep01 through ep05) of a 10-episode Season 1 micro-drama JSON object.
STORYTELLING & EDUCATIONAL CRAFT:
- Every episode MUST feel like a gripping thriller: personal stakes, betrayal, ticking clock, and sharp subtext—NEVER dry technical exposition or robotic status updates.
- Each episode MUST weave ONE distinct, lesser-known, high-impact Q4 2026 AI/agent concept or engineering skill ("concept_taught" + actionable "takeaway_skill") into a human conflict where using (or failing to use) that technique decides who survives or wins.
- Dialogue MUST feature tense back-and-forth between @char_a and @char_b (not one character narrating to themselves), with contractions, urgency, and subtext.
- Each episode MUST have 3 tight scenes ("s01", "s02", "s03") forming a complete 24-second mini-arc:
  * s01 (Cold Open Hook): Immediate peril, confrontation, or shock in the first 2 seconds.
  * s02 (Perspective Shift): @char_a or @char_b weaponizes the episode's lesser-known AI/agent skill to flip the power dynamic.
  * s03 (Reversal & Cliffhanger): A visceral betrayal or revelation that forces the viewer into the next episode.

JSON Schema:
1. "series_title": catchy 2-4 word title.
2. "premise": 1-line high-stakes logline.
3. "assets": object with EXACTLY keys "@char_a", "@char_b", "@prop_1". Each has:
   - "name", "role", "type" ("character" or "prop"), "sheet_path" ("assets/char_a_sheet.png", "assets/char_b_sheet.png", "assets/prop_1.png"), "prompt" (detailed Nano Banana 3-view turnaround or prop prompt with wardrobe/material/lighting).
4. "episodes": array of EXACTLY 5 episode objects ("ep01" through "ep05").
   - Episodes 1-3 are free hooks ("free": true); Episodes 4-5 are gated ("free": false).
   - Each episode MUST have non-empty strings for ALL of: "episode" ("ep01".."ep05"), "episode_title", "logline", "concept_taught" (concise name + 1-line explanation), "takeaway_skill" (1 concrete action), "cliffhanger" (1-sentence hook ending), "free" (bool), and "scenes" (array of EXACTLY 3 scenes: "s01", "s02", "s03").
   - Each scene MUST have ALL 6 keys: "id" ("s01", "s02", "s03"), "title", "duration_sec": 8, "image_refs" (only "@char_a", "@char_b", "@prop_1", or "continuity/epXX_char_a_kf_001.png"), "voice_refs" ([] for s01, ["continuity/epXX_char_a_voice.mp4"] for s02/s03), "prompt" (vivid 9:16 Veo cinematography prompt specifying lens/camera move/lighting/color/blocking using ONLY @char_a, @char_b, @prop_1), and "dialogue_windows" (2 punchy lines per scene, each <= 14 words, alternating speakers where appropriate, with "speaker", "start_sec", "end_sec", "line").
Return ONLY valid JSON.
"""
    part1, prov1, mod1 = client.generate_json(prompt_p1)
    summary = "\n".join(
        f"- {ep.get('episode', f'ep{i+1:02d}')}: {ep.get('episode_title', ep.get('title', ''))} [{ep.get('concept_taught', '')}] — {ep.get('logline', '')} (Cliffhanger: {ep.get('cliffhanger', '')})"
        for i, ep in enumerate(part1["episodes"])
    )

    prompt_p2 = f"""
Continue the 10-episode Season 1 vertical 9:16 micro-drama "{part1['series_title']}".
Season Theme: {args.season_theme}
Premise: {part1.get('premise', args.premise)}
Assets (MUST use ONLY these keys): {json.dumps(part1['assets'])}

Episodes 1-5 so far:
{summary}

Generate Part 2: "episodes" array containing EXACTLY 5 episode objects ("ep06" through "ep10"), escalating emotional stakes and betrayals to the Season 1 finale in ep10 with a Season 2 hook.
CRITICAL RULES FOR EVERY EPISODE (ep06..ep10):
- Every episode MUST have non-empty strings for ALL of: "episode" ("ep06".."ep10"), "episode_title", "logline" (1-sentence dramatic summary), "concept_taught" (NEW distinct Q4 2026 AI/agent concept), "takeaway_skill" (concrete actionable pattern), "cliffhanger" (1-sentence twist ending; ep10 plants Season 2 hook), and "free": false.
- Dialogue MUST be tense human drama with subtext and back-and-forth between @char_a and @char_b—never dry status reports.
- Each episode MUST have 3 scenes ("s01", "s02", "s03") with ALL 6 keys: "id", "title", "duration_sec": 8, "image_refs" (only "@char_a", "@char_b", "@prop_1", or "continuity/epXX_char_a_kf_001.png"), "voice_refs" ([] for s01, ["continuity/epXX_char_a_voice.mp4"] for s02/s03), "prompt" (vivid 9:16 Veo cinematography prompt specifying lens/camera move/lighting/color/blocking using ONLY @char_a, @char_b, @prop_1), and "dialogue_windows" (2 punchy lines per scene, each <= 14 words, with "speaker", "start_sec", "end_sec", "line").
Return ONLY valid JSON with key "episodes".
"""
    part2, _, _ = client.generate_json(prompt_p2)
    all_eps = part1["episodes"] + part2["episodes"]
    if len(all_eps) != 10:
        raise RuntimeError(f"Expected 10 episodes, got {len(all_eps)}")

    slug = slugify(part1["series_title"])
    dest = manifests_dir / "series" / slug
    dest.mkdir(parents=True, exist_ok=True)
    repo_slug = os.environ.get("GITHUB_REPOSITORY", "ignatiusmw/micro-drama-studio")

    catalog = {
        "series_title": part1["series_title"],
        "premise": part1.get("premise", args.premise),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "aspect": "9:16",
        "provider_used": prov1,
        "model_used": mod1,
        "season_theme": args.season_theme,
        "episodes": [],
    }

    for idx, ep in enumerate(all_eps):
        raw_id = ep.get("episode") or ep.get("id") or f"ep{idx + 1:02d}"
        ep_id = f"ep{int(raw_id):02d}" if str(raw_id).isdigit() else str(raw_id)
        ep_title = ep.get("episode_title") or ep.get("title") or f"Episode {idx + 1}"
        raw_scenes = ep.get("scenes") or ep.get("scene_list") or ep.get("clips") or []
        if isinstance(raw_scenes, dict):
            raw_scenes = [
                {"id": k, **v} if isinstance(v, dict) and "id" not in v else v
                for k, v in raw_scenes.items()
            ]
        manifest = {
            "series_title": part1["series_title"],
            "episode": ep_id,
            "episode_title": ep_title,
            "aspect": "9:16",
            "concept_taught": ep.get("concept_taught", ""),
            "takeaway_skill": ep.get("takeaway_skill", ""),
            "assets": part1["assets"],
            "scenes": raw_scenes,
        }
        errs = validate_manifest(manifest)
        if errs:
            raise RuntimeError(f"Validation failed for {ep_id}: {errs}")
        (dest / f"{ep_id}.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        if args.set_default:
            (manifests_dir / f"{ep_id}.json").write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
            )
        ep_num = int(ep_id.replace("ep", ""))
        release_url = f"https://github.com/{repo_slug}/releases/download/render-{ep_id}/{ep_id}_final.mp4"
        catalog["episodes"].append(
            {
                "ep": ep_num,
                "episode": ep_id,
                "title": ep_title,
                "free": bool(ep.get("free", ep_num <= 3)),
                "logline": ep.get("logline", "") or f"{ep_title} escalates the stakes in {part1['series_title']}.",
                "concept_taught": ep.get("concept_taught", ""),
                "takeaway_skill": ep.get("takeaway_skill", ""),
                "cliffhanger": ep.get("cliffhanger", "") or (raw_scenes[-1].get("dialogue_windows", [{}])[-1].get("line", "") if raw_scenes else ""),
                "youtube_url": "",
                "release_url": release_url,
            }
        )

    catalog["episodes"].sort(key=lambda x: x["ep"])
    (dest / "series_catalog.json").write_text(
        json.dumps(catalog, indent=2) + "\n", encoding="utf-8"
    )
    if args.set_default:
        (manifests_dir / "series_catalog.json").write_text(
            json.dumps(catalog, indent=2) + "\n", encoding="utf-8"
        )

    return {
        "slug": slug,
        "series_title": catalog["series_title"],
        "season_theme": args.season_theme,
        "episode_count": len(catalog["episodes"]),
        "series_dir": str(dest),
        "provider_used": prov1,
        "model_used": mod1,
    }


def cmd_validate(args: argparse.Namespace) -> dict:
    manifests_dir = Path(args.manifests_dir)
    files = sorted(manifests_dir.glob("ep*.json")) + sorted(
        (manifests_dir / "series").glob("*/ep*.json")
    )
    failures = {}
    for p in files:
        m = json.loads(p.read_text(encoding="utf-8"))
        errs = validate_manifest(m)
        if errs:
            failures[str(p)] = errs

    series_counts = {}
    series_root = manifests_dir / "series"
    if series_root.exists():
        for d in sorted(series_root.iterdir()):
            if d.is_dir():
                ep_files = sorted(d.glob("ep*.json"))
                count = len(ep_files)
                series_counts[d.name] = count
                if args.require_ten and count != 10:
                    failures[str(d)] = [f"Expected 10 episodes, found {count}"]
                titles = {
                    json.loads(f.read_text(encoding="utf-8")).get("series_title", "")
                    for f in ep_files
                }
                if len(titles) > 1:
                    failures.setdefault(str(d), []).append(
                        f"Inconsistent series_title across episodes: {sorted(titles)}"
                    )

    report = {
        "validated_files": len(files),
        "series_episode_counts": series_counts,
        "failures": failures,
        "ok": len(failures) == 0,
    }
    if not report["ok"]:
        write_output(report, args.output)
        sys.exit(1)
    return report


def cmd_index(args: argparse.Namespace) -> dict:
    manifests_dir = Path(args.manifests_dir)
    series_root = manifests_dir / "series"
    existing_path = Path(args.output)
    existing_map: dict[str, dict] = {}
    existing_bundle: dict | None = None
    if existing_path.exists():
        try:
            old = json.loads(existing_path.read_text(encoding="utf-8"))
            existing_map = {e["slug"]: e for e in old.get("series", []) if "slug" in e}
            existing_bundle = old.get("bundle")
        except (OSError, json.JSONDecodeError):
            pass

    entries = []
    if series_root.exists():
        for d in sorted(series_root.iterdir()):
            cat_path = d / "series_catalog.json"
            if d.is_dir() and cat_path.exists():
                cat = json.loads(cat_path.read_text(encoding="utf-8"))
                prev = existing_map.get(d.name, {})
                webp_poster = f"assets/posters/{d.name}.webp"
                png_poster = f"assets/posters/{d.name}.png"
                default_poster = (
                    webp_poster
                    if Path(webp_poster).exists()
                    else (png_poster if Path(png_poster).exists() else prev.get("poster_path", "assets/ep01_s01.png"))
                )
                ep_count = len(cat.get("episodes", []))
                entry = {
                    "slug": d.name,
                    "series_title": cat.get("series_title", d.name),
                    "premise": cat.get("premise", ""),
                    "season_theme": cat.get("season_theme", "Seasonal"),
                    "episode_count": ep_count,
                    "generated_at": cat.get("generated_at", ""),
                    "catalog_path": f"manifests/series/{d.name}/series_catalog.json",
                    "base_path": f"manifests/series/{d.name}",
                    "poster_path": prev.get("poster_path") if prev.get("poster_path") and Path(prev["poster_path"]).exists() else default_poster,
                    "price_usd": prev.get("price_usd", 4.99),
                    "stripe_link": prev.get("stripe_link", ""),
                    "runtime": prev.get("runtime", f"{ep_count} Episodes · ~15 min"),
                    "badge": prev.get("badge", cat.get("season_theme", "9:16 Original")),
                }
                if not entry["stripe_link"]:
                    entry.pop("stripe_link")
                entries.append(entry)
    entries.sort(key=lambda e: e.get("generated_at", ""), reverse=True)
    default_slug = args.default_slug or (entries[0]["slug"] if entries else "")
    result = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "default_slug": default_slug,
        "series": entries,
    }
    if existing_bundle:
        total_eps = sum(e["episode_count"] for e in entries)
        existing_bundle["subtitle"] = (
            f"Unlock all {len(entries)} vertical series ({total_eps} episodes) + upcoming weekly drops"
        )
        existing_bundle["compare_at_usd"] = round(len(entries) * 4.99, 2)
        result["bundle"] = existing_bundle
    return result


def write_output(data: dict, output_file: str) -> None:
    try:
        out = Path(output_file)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"Success! Data written to: {output_file}")
    except (OSError, TypeError) as exc:
        print(f"Error writing to file {output_file}: {exc}", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seasonal Micro-Drama Series Factory CLI"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_brief = subparsers.add_parser(
        "seasonal-brief", help="Generate calendar-aware seasonal series premises"
    )
    p_brief.add_argument("--count", type=int, required=True, help="Number of premises")
    p_brief.add_argument("--date", default="", help="Optional ISO date YYYY-MM-DD")
    p_brief.add_argument("--output", required=True, help="Output JSON file path")

    p_gen = subparsers.add_parser(
        "generate", help="Generate a 10-episode 9:16 series in two batches"
    )
    p_gen.add_argument("--premise", required=True, help="1-line series premise")
    p_gen.add_argument("--season-theme", required=True, help="Seasonal theme label")
    p_gen.add_argument("--manifests-dir", required=True, help="Manifests directory")
    p_gen.add_argument(
        "--provider",
        default="auto",
        choices=("auto", "groq", "huggingface", "gemini"),
        help="LLM provider",
    )
    p_gen.add_argument(
        "--set-default",
        action="store_true",
        help="Also copy ep01..ep10 and catalog to manifests root",
    )
    p_gen.add_argument("--output", required=True, help="Summary report JSON path")

    p_val = subparsers.add_parser(
        "validate", help="Validate all manifests against AGENTS.md pre-commit rules"
    )
    p_val.add_argument("--manifests-dir", required=True, help="Manifests directory")
    p_val.add_argument(
        "--require-ten",
        action="store_true",
        help="Fail if any series under manifests/series/ does not have 10 episodes",
    )
    p_val.add_argument("--output", required=True, help="Validation report JSON path")

    p_idx = subparsers.add_parser(
        "index", help="Build manifests/series_index.json from manifests/series/"
    )
    p_idx.add_argument("--manifests-dir", required=True, help="Manifests directory")
    p_idx.add_argument("--default-slug", default="", help="Default series slug")
    p_idx.add_argument("--output", required=True, help="Output JSON file path")

    args = parser.parse_args()
    if args.command == "seasonal-brief":
        data = cmd_seasonal_brief(args)
    elif args.command == "generate":
        data = cmd_generate(args)
    elif args.command == "validate":
        data = cmd_validate(args)
    elif args.command == "index":
        data = cmd_index(args)
    else:
        print(f"Unknown command: {args.command}", file=sys.stderr)
        sys.exit(1)

    write_output(data, args.output)


if __name__ == "__main__":
    main()
