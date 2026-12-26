#!/usr/bin/env python3
"""Render 9:16 episode scene clips with multi-provider fallback (HF FLUX/TTS, Colab GPU, Gemini, FFmpeg Ken Burns)."""

import base64
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ASSETS_DIR = Path("assets")
CLIPS_DIR = Path("clips")
SUBS_DIR = Path("subs")

IMAGE_PROVIDER_ORDER = {
    "auto": ["huggingface", "gemini"],
    "huggingface": ["huggingface"],
    "gemini": ["gemini"],
}

TTS_PROVIDER_ORDER = {
    "auto": ["groq", "huggingface", "gemini"],
    "groq": ["groq"],
    "huggingface": ["huggingface"],
    "gemini": ["gemini"],
}


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def fmt_ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def write_ass_subtitles(manifest: dict, ep_id: str) -> Path:
    SUBS_DIR.mkdir(parents=True, exist_ok=True)
    ass_path = SUBS_DIR / f"{ep_id}.ass"
    lines = [
        "[Script Info]",
        f"Title: {manifest.get('series_title', 'Micro-Drama')} - {ep_id}",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,DejaVu Sans,54,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,3,1,2,60,60,260,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    offset = 0.0
    for idx, scene in enumerate(manifest.get("scenes", [])):
        dur = float(scene.get("duration_sec", 8))
        for dw in scene.get("dialogue_windows", []):
            start = offset + float(dw.get("start_sec", 0))
            end = offset + float(dw.get("end_sec", 3))
            text = dw.get("line", "").replace("\n", " ")
            speaker = dw.get("speaker", "")
            lines.append(
                f"Dialogue: 0,{fmt_ass_time(start)},{fmt_ass_time(end)},Default,{speaker},0,0,0,,{text}"
            )
        offset += max(0.0, dur - 0.5) if idx == 0 else dur

    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ass_path


def _v1beta_interaction(api_key: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/interactions?key={api_key}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _extract_media_b64(resp: dict, media_type: str) -> str | None:
    for step in resp.get("steps", []):
        if step.get("type") != "model_output":
            continue
        for item in step.get("content", []):
            if item.get("type") == media_type and item.get("data"):
                return item["data"]
    return None


def _hf_inference_bytes(hf_token: str, model: str, payload: dict, timeout: int = 60) -> bytes:
    req = urllib.request.Request(
        f"https://router.huggingface.co/hf-inference/models/{model}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {hf_token}",
            "Content-Type": "application/json",
            "User-Agent": "micro-drama-studio/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def generate_still(prompt: str, out_path: Path, provider_mode: str = "auto") -> bool:
    if out_path.exists() and out_path.stat().st_size > 0:
        return True

    order = IMAGE_PROVIDER_ORDER.get(provider_mode, IMAGE_PROVIDER_ORDER["auto"])
    for provider in order:
        if provider == "huggingface":
            hf_token = os.environ.get("HF_TOKEN", "").strip()
            if not hf_token:
                continue
            for model in ("black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"):
                try:
                    raw = _hf_inference_bytes(
                        hf_token,
                        model,
                        {"inputs": prompt, "parameters": {"width": 576, "height": 1024}},
                        timeout=90,
                    )
                    if raw and len(raw) > 1024:
                        out_path.parent.mkdir(parents=True, exist_ok=True)
                        out_path.write_bytes(raw)
                        print(f"[image] Generated {out_path} via HF ({model})", flush=True)
                        return True
                except Exception as exc:
                    print(f"[image] HF ({model}) fallback for {out_path}: {exc}", flush=True)

        elif provider == "gemini":
            api_key = (os.environ.get("PAID_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
            if not api_key:
                continue
            for model in ("gemini-3.1-flash-lite-image", "gemini-nano-banana-2.1", "gemini-nano-banana-3"):
                for attempt in range(2):
                    try:
                        resp = _v1beta_interaction(
                            api_key,
                            {
                                "model": model,
                                "input": prompt,
                                "response_modalities": ["image"],
                                "response_format": {"type": "image", "aspect_ratio": "9:16", "image_size": "1K"},
                            },
                        )
                        b64 = _extract_media_b64(resp, "image")
                        if b64:
                            out_path.parent.mkdir(parents=True, exist_ok=True)
                            out_path.write_bytes(base64.b64decode(b64))
                            print(f"[image] Generated {out_path} via Gemini ({model})", flush=True)
                            return True
                    except Exception as exc:
                        print(f"[image] Gemini ({model}) attempt {attempt + 1} for {out_path}: {exc}", flush=True)
                        if "429" in str(exc) and attempt == 0:
                            time.sleep(5)
                            continue
                        break

    return False


def generate_tts(text: str, out_audio: Path, provider_mode: str = "auto") -> bool:
    if not text.strip():
        return False

    order = TTS_PROVIDER_ORDER.get(provider_mode, TTS_PROVIDER_ORDER["auto"])
    for provider in order:
        if provider == "groq":
            groq_key = os.environ.get("GROQ_API_KEY", "").strip()
            if not groq_key:
                continue
            try:
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/audio/speech",
                    data=json.dumps({
                        "model": "canopylabs/orpheus-v1-english",
                        "voice": "tara",
                        "input": text,
                        "response_format": "wav",
                    }).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {groq_key}",
                        "Content-Type": "application/json",
                        "User-Agent": "micro-drama-studio/1.0",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw = resp.read()
                if raw and len(raw) > 256:
                    out_audio.write_bytes(raw)
                    print(f"[tts] Generated {out_audio} via Groq (orpheus-v1-english)", flush=True)
                    return True
            except Exception as exc:
                print(f"[tts] Groq fallback for {out_audio}: {exc}", flush=True)

        elif provider == "huggingface":
            hf_token = os.environ.get("HF_TOKEN", "").strip()
            if not hf_token:
                continue
            for model in ("facebook/mms-tts-eng",):
                try:
                    raw = _hf_inference_bytes(hf_token, model, {"inputs": text}, timeout=45)
                    if raw and len(raw) > 256:
                        out_audio.write_bytes(raw)
                        print(f"[tts] Generated {out_audio} via HF ({model})", flush=True)
                        return True
                except Exception as exc:
                    print(f"[tts] HF ({model}) fallback for {out_audio}: {exc}", flush=True)

        elif provider == "gemini":
            api_key = (os.environ.get("PAID_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
            if not api_key:
                continue
            try:
                resp = _v1beta_interaction(
                    api_key,
                    {
                        "model": "gemini-3.8-flash-lite-tts",
                        "input": text,
                        "response_modalities": ["audio"],
                    },
                )
                b64 = _extract_media_b64(resp, "audio")
                if b64:
                    out_audio.write_bytes(base64.b64decode(b64))
                    print(f"[tts] Generated {out_audio} via Gemini", flush=True)
                    return True
            except Exception as exc:
                print(f"[tts] Gemini fallback for {out_audio}: {exc}", flush=True)

    return False


def render_kenburns_scene(
    ep_id: str,
    scene: dict,
    out_mp4: Path,
    image_provider: str = "auto",
    tts_provider: str = "auto",
) -> None:
    sid = scene["id"]
    dur = int(scene.get("duration_sec", 8))
    still_path = ASSETS_DIR / f"{ep_id}_{sid}.png"
    has_still = generate_still(
        f"9:16 vertical cinematic still frame: {scene['prompt']}",
        still_path,
        provider_mode=image_provider,
    )
    if not has_still:
        for fallback_name in ("char_a_sheet.png", "char_b_sheet.png", "prop_1.png"):
            candidate = ASSETS_DIR / fallback_name
            if candidate.exists() and candidate.stat().st_size > 1024:
                still_path = candidate
                has_still = True
                print(f"[image] Using asset sheet fallback {candidate} for {ep_id}_{sid}", flush=True)
                break

    dialogue_text = " ".join(dw.get("line", "") for dw in scene.get("dialogue_windows", []))
    wav_path = Path(f"/tmp/{ep_id}_{sid}.audio")
    has_audio = generate_tts(dialogue_text, wav_path, provider_mode=tts_provider)

    if has_still:
        video_in = ["-i", str(still_path)]
        vf = f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.0012,1.10)':d={dur * 30}:s=1080x1920:fps=30,format=yuv420p"
    else:
        print(f"[warn] No visual asset available for {ep_id}_{sid}; rendering placeholder card", file=sys.stderr, flush=True)
        (CLIPS_DIR / f"{ep_id}.no_image").write_text("missing_still\n", encoding="utf-8")
        scene_title = (scene.get("title") or sid).replace("'", "").replace(":", " -")
        video_in = ["-f", "lavfi", "-i", f"color=c=#1e293b:s=1080x1920:r=30:d={dur}"]
        vf = (
            "vignette=PI/3,"
            "drawbox=x=54:y=96:w=972:h=1728:color=white@0.18:t=3,"
            f"drawtext=text='{scene_title}':fontcolor=white@0.95:fontsize=52:x=(w-text_w)/2:y=(h-text_h)/2,"
            "format=yuv420p"
        )

    if has_audio and wav_path.exists():
        cmd = [
            "ffmpeg", "-y", *video_in,
            "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur}",
            "-i", str(wav_path),
            "-filter_complex", f"[0:v]{vf}[v];[1:a][2:a]amix=inputs=2:duration=first:normalize=0[a]",
            "-map", "[v]", "-map", "[a]",
            "-t", str(dur), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(out_mp4),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", *video_in,
            "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur}",
            "-vf", vf,
            "-t", str(dur), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(out_mp4),
        ]
    run(cmd)


def render_colab_gpu_scene(
    ep_id: str,
    manifest: dict,
    scene: dict,
    out_mp4: Path,
    image_provider: str = "auto",
    tts_provider: str = "auto",
) -> None:
    if out_mp4.exists() and out_mp4.stat().st_size > 10240:
        print(f"[colab_gpu] Using pre-rendered clip {out_mp4}", flush=True)
        return

    colab_url = os.environ.get("COLAB_GPU_URL", "").strip().rstrip("/")
    colab_token = os.environ.get("COLAB_WORKER_TOKEN", "").strip()
    if colab_url:
        try:
            headers = {"Content-Type": "application/json", "User-Agent": "micro-drama-studio/1.0"}
            if colab_token:
                headers["Authorization"] = f"Bearer {colab_token}"
            payload = json.dumps({
                "episode": ep_id,
                "scene": scene,
                "assets": manifest.get("assets", {}),
                "aspect": "9:16",
            }).encode("utf-8")
            req = urllib.request.Request(f"{colab_url}/render_scene", data=payload, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=300) as resp:
                video_bytes = resp.read()
            if video_bytes and len(video_bytes) > 10240:
                out_mp4.write_bytes(video_bytes)
                print(f"[colab_gpu] Rendered {out_mp4} via Colab GPU worker", flush=True)
                return
        except Exception as exc:
            print(f"[colab_gpu] Worker unavailable ({exc}), falling back to Ken Burns", flush=True)

    render_kenburns_scene(ep_id, scene, out_mp4, image_provider=image_provider, tts_provider=tts_provider)


def render_omni_scene(
    ep_id: str,
    scene: dict,
    out_mp4: Path,
    image_provider: str = "auto",
    tts_provider: str = "auto",
) -> None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print(f"[omni_flash] GEMINI_API_KEY unset, falling back to Ken Burns for {ep_id}_{scene['id']}", flush=True)
        render_kenburns_scene(ep_id, scene, out_mp4, image_provider=image_provider, tts_provider=tts_provider)
        return

    try:
        from google import genai
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "timeout": 45_000})
        dur = min(15, max(3, int(scene.get("duration_sec", 8))))
        resp = client.interactions.create(
            model="gemini-omni-1.2-flash",
            input=scene["prompt"],
            generation_config={
                "video_config": {
                    "aspect_ratio": "9:16",
                    "resolution": "720p",
                    "duration_seconds": dur,
                }
            },
            background=True,
        )
        while resp.status not in ("completed", "failed", "cancelled"):
            time.sleep(10)
            resp = client.interactions.get(resp.id)

        if resp.status == "completed" and getattr(resp, "output_video", None) and resp.output_video.data:
            out_mp4.write_bytes(base64.b64decode(resp.output_video.data))
            return
        print(f"[omni_flash] Fallback to Ken Burns for {ep_id}_{scene['id']} (status={resp.status})", flush=True)
    except Exception as exc:
        print(f"[omni_flash] Error ({exc}), falling back to Ken Burns", flush=True)

    render_kenburns_scene(ep_id, scene, out_mp4, image_provider=image_provider, tts_provider=tts_provider)


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: render_episode.py <epXX>", file=sys.stderr)
        sys.exit(1)

    ep_id = sys.argv[1]
    engine = os.environ.get("VIDEO_ENGINE", "ffmpeg_kenburns").strip().lower() or "ffmpeg_kenburns"
    image_provider = os.environ.get("IMAGE_PROVIDER", "auto").strip().lower() or "auto"
    tts_provider = os.environ.get("TTS_PROVIDER", "auto").strip().lower() or "auto"

    manifest = json.loads(Path(f"manifests/{ep_id}.json").read_text(encoding="utf-8"))

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)

    # Generate character & prop sheets once if missing
    for key, asset in (manifest.get("assets") or {}).items():
        sheet = Path(asset.get("sheet_path", f"assets/{key.lstrip('@')}.png"))
        generate_still(asset.get("prompt", ""), sheet, provider_mode=image_provider)

    write_ass_subtitles(manifest, ep_id)

    for scene in manifest.get("scenes", [])[:2]:
        out_mp4 = CLIPS_DIR / f"{ep_id}_{scene['id']}.mp4"
        if engine == "omni_flash":
            render_omni_scene(ep_id, scene, out_mp4, image_provider=image_provider, tts_provider=tts_provider)
        elif engine == "colab_gpu":
            render_colab_gpu_scene(ep_id, manifest, scene, out_mp4, image_provider=image_provider, tts_provider=tts_provider)
        else:
            render_kenburns_scene(ep_id, scene, out_mp4, image_provider=image_provider, tts_provider=tts_provider)
        print(f"Rendered {out_mp4} using {engine} (image={image_provider}, tts={tts_provider})", flush=True)


if __name__ == "__main__":
    main()
