#!/usr/bin/env python3
"""Generate and optimize 9:16 WebP cover posters for Micro-Drama Studio series."""

import argparse
import base64
import io
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

POSTERS_DIR = Path("assets/posters")
TARGET_W = 720
TARGET_H = 1280
WEBP_QUALITY = 82


def _to_webp_bytes(raw_bytes: bytes, width: int = TARGET_W, height: int = TARGET_H, quality: int = WEBP_QUALITY) -> bytes:
    """Resize/crop to 9:16 and encode as optimized WebP using Pillow (or ffmpeg fallback)."""
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            fitted = ImageOps.fit(rgb, (width, height), method=Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            fitted.save(buf, format="WEBP", quality=quality, method=6)
            return buf.getvalue()
    except ImportError:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in.img"
            dst = Path(tmp) / "out.webp"
            src.write_bytes(raw_bytes)
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(src),
                    "-vf",
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
                    "-c:v",
                    "libwebp",
                    "-quality",
                    str(quality),
                    str(dst),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return dst.read_bytes()


def _generate_image_bytes(prompt: str, provider_mode: str = "auto") -> bytes | None:
    order = (
        ["huggingface", "gemini"]
        if provider_mode == "auto"
        else [provider_mode]
    )
    for provider in order:
        if provider == "huggingface":
            hf_token = os.environ.get("HF_TOKEN", "").strip()
            if not hf_token:
                continue
            for model in ("black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"):
                try:
                    req = urllib.request.Request(
                        f"https://router.huggingface.co/hf-inference/models/{model}",
                        data=json.dumps(
                            {"inputs": prompt, "parameters": {"width": 576, "height": 1024}}
                        ).encode("utf-8"),
                        headers={
                            "Authorization": f"Bearer {hf_token}",
                            "Content-Type": "application/json",
                            "User-Agent": "micro-drama-studio/1.0",
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=90) as resp:
                        raw = resp.read()
                    if raw and len(raw) > 1024:
                        print(f"[cover] Generated key art via HF ({model})", flush=True)
                        return raw
                except Exception as exc:
                    print(f"[cover] HF ({model}) fallback: {exc}", flush=True)

        elif provider == "gemini":
            api_key = (os.environ.get("PAID_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
            if not api_key:
                continue
            for model in ("gemini-3.1-flash-lite-image", "gemini-nano-banana-2.1", "gemini-nano-banana-3"):
                for attempt in range(2):
                    try:
                        req = urllib.request.Request(
                            f"https://generativelanguage.googleapis.com/v1beta/interactions?key={api_key}",
                            data=json.dumps(
                                {
                                    "model": model,
                                    "input": prompt,
                                    "response_modalities": ["image"],
                                    "response_format": {
                                        "type": "image",
                                        "aspect_ratio": "9:16",
                                        "image_size": "1K",
                                    },
                                }
                            ).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req, timeout=30) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                        for step in data.get("steps", []):
                            if step.get("type") == "model_output":
                                for item in step.get("content", []):
                                    if item.get("type") == "image" and item.get("data"):
                                        print(f"[cover] Generated key art via Gemini ({model})", flush=True)
                                        return base64.b64decode(item["data"])
                    except Exception as exc:
                        print(f"[cover] Gemini ({model}) attempt {attempt + 1}: {exc}", flush=True)
                        if "429" in str(exc) and attempt == 0:
                            time.sleep(5)
                            continue
                        break
    return None


def generate_cover_for_series(
    slug: str,
    title: str,
    premise: str,
    season_theme: str = "",
    provider: str = "auto",
    force: bool = False,
) -> Path:
    POSTERS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = POSTERS_DIR / f"{slug}.webp"
    if out_path.exists() and out_path.stat().st_size > 1024 and not force:
        return out_path

    prompt = (
        f"Vertical 9:16 cinematic streaming series key-art movie poster for '{title}'. "
        f"Theme: {season_theme or 'Modern Thriller'}. Premise: {premise}. "
        "Dramatic chiaroscuro rim lighting, ultra-sharp editorial photography, rich teal and amber contrast, "
        "no text, no watermarks, no borders."
    )
    raw = _generate_image_bytes(prompt, provider_mode=provider)
    if not raw:
        fallback = Path("assets/ep01_s01.png")
        if fallback.exists():
            raw = fallback.read_bytes()
        else:
            raise RuntimeError(f"Unable to generate or fallback cover for {slug}")

    webp_bytes = _to_webp_bytes(raw)
    out_path.write_bytes(webp_bytes)
    print(f"[cover] Saved {out_path} ({len(webp_bytes) / 1024:.1f} KB)", flush=True)
    return out_path


def optimize_existing_posters(remove_png: bool = True) -> dict:
    POSTERS_DIR.mkdir(parents=True, exist_ok=True)
    converted = []
    before_bytes = 0
    after_bytes = 0

    for png in sorted(POSTERS_DIR.glob("*.png")):
        raw = png.read_bytes()
        before_bytes += len(raw)
        webp_path = png.with_suffix(".webp")
        webp_bytes = _to_webp_bytes(raw)
        webp_path.write_bytes(webp_bytes)
        after_bytes += len(webp_bytes)
        converted.append(
            {
                "slug": png.stem,
                "before_kb": round(len(raw) / 1024, 1),
                "after_kb": round(len(webp_bytes) / 1024, 1),
            }
        )
        if remove_png:
            png.unlink()

    idx_path = Path("manifests/series_index.json")
    if idx_path.exists():
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
        for entry in idx.get("series", []):
            slug = entry.get("slug", "")
            webp_rel = f"assets/posters/{slug}.webp"
            if (POSTERS_DIR / f"{slug}.webp").exists():
                entry["poster_path"] = webp_rel
        idx_path.write_text(json.dumps(idx, indent=2) + "\n", encoding="utf-8")

    return {
        "converted_count": len(converted),
        "before_mb": round(before_bytes / (1024 * 1024), 2),
        "after_mb": round(after_bytes / (1024 * 1024), 2),
        "items": converted,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate or optimize 9:16 series cover posters.")
    parser.add_argument("--optimize-existing", action="store_true", help="Convert existing PNG posters to WebP")
    parser.add_argument("--keep-png", action="store_true", help="Keep original PNGs when optimizing")
    parser.add_argument("--slug", default="", help="Series slug")
    parser.add_argument("--title", default="", help="Series title")
    parser.add_argument("--premise", default="", help="Series premise")
    parser.add_argument("--season-theme", default="", help="Season theme")
    parser.add_argument("--provider", default="auto", choices=("auto", "huggingface", "gemini"))
    parser.add_argument("--force", action="store_true", help="Overwrite existing WebP")
    args = parser.parse_args()

    if args.optimize_existing:
        report = optimize_existing_posters(remove_png=not args.keep_png)
        print(json.dumps(report, indent=2))
        return

    if not args.slug or not args.title:
        parser.error("--slug and --title are required unless --optimize-existing is set")

    generate_cover_for_series(
        slug=args.slug,
        title=args.title,
        premise=args.premise or args.title,
        season_theme=args.season_theme,
        provider=args.provider,
        force=args.force,
    )


if __name__ == "__main__":
    main()
