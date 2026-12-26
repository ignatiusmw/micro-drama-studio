#!/usr/bin/env python3
"""Render 9:16 episode scene clips (ffmpeg_kenburns free/cheapest or omni_flash) and ASS subtitles."""

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from google import genai

ASSETS_DIR = Path("assets")
CLIPS_DIR = Path("clips")
SUBS_DIR = Path("subs")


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
    import urllib.request
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/interactions?key={api_key}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _extract_media_b64(resp: dict, media_type: str) -> str | None:
    for step in resp.get("steps", []):
        if step.get("type") != "model_output":
            continue
        for item in step.get("content", []):
            if item.get("type") == media_type and item.get("data"):
                return item["data"]
    return None


def generate_still(api_key: str, prompt: str, out_path: Path) -> bool:
    if out_path.exists():
        return True
    try:
        resp = _v1beta_interaction(api_key, {
            "model": "gemini-3.1-flash-lite-image",
            "input": prompt,
            "response_modalities": ["image"],
            "response_format": {"type": "image", "aspect_ratio": "9:16", "image_size": "1K"},
        })
        b64 = _extract_media_b64(resp, "image")
        if b64:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(base64.b64decode(b64))
            return True
    except Exception as exc:
        print(f"Image generation fallback for {out_path}: {exc}", flush=True)
    return False


def generate_tts(api_key: str, text: str, out_wav: Path) -> bool:
    if not text.strip():
        return False
    try:
        resp = _v1beta_interaction(api_key, {
            "model": "gemini-3.8-flash-lite-tts",
            "input": text,
            "response_modalities": ["audio"],
        })
        b64 = _extract_media_b64(resp, "audio")
        if b64:
            out_wav.write_bytes(base64.b64decode(b64))
            return True
    except Exception as exc:
        print(f"TTS fallback for {out_wav}: {exc}", flush=True)
    return False


def render_kenburns_scene(api_key: str, ep_id: str, scene: dict, out_mp4: Path) -> None:
    sid = scene["id"]
    dur = int(scene.get("duration_sec", 8))
    still_path = ASSETS_DIR / f"{ep_id}_{sid}.png"
    has_still = generate_still(api_key, f"9:16 vertical cinematic still frame: {scene['prompt']}", still_path)

    dialogue_text = " ".join(dw.get("line", "") for dw in scene.get("dialogue_windows", []))
    wav_path = Path(f"/tmp/{ep_id}_{sid}.wav")
    has_audio = generate_tts(api_key, dialogue_text, wav_path)

    if has_still:
        video_in = ["-i", str(still_path)]
        vf = f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,zoompan=z='min(zoom+0.0012,1.10)':d={dur * 30}:s=1080x1920:fps=30,format=yuv420p"
    else:
        scene_title = (scene.get("title") or sid).replace("'", "").replace(":", " -")
        video_in = ["-f", "lavfi", "-i", f"color=c=#0b1220:s=1080x1920:r=30:d={dur}"]
        vf = (
            "vignette=PI/3,"
            "drawbox=x=54:y=96:w=972:h=1728:color=white@0.12:t=2,"
            f"drawtext=text='{scene_title}':fontcolor=white@0.9:fontsize=48:x=(w-text_w)/2:y=220,"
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


def render_omni_scene(client: genai.Client, api_key: str, ep_id: str, scene: dict, out_mp4: Path) -> None:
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
    else:
        print(f"Omni Flash fallback to Ken Burns for {ep_id}_{scene['id']} (status={resp.status})", flush=True)
        render_kenburns_scene(api_key, ep_id, scene, out_mp4)


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: render_episode.py <epXX>", file=sys.stderr)
        sys.exit(1)

    ep_id = sys.argv[1]
    engine = os.environ.get("VIDEO_ENGINE", "ffmpeg_kenburns")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY is required.", file=sys.stderr)
        sys.exit(1)

    manifest = json.loads(Path(f"manifests/{ep_id}.json").read_text(encoding="utf-8"))
    client = genai.Client(
        api_key=api_key,
        http_options={"api_version": "v1beta", "timeout": 45_000},
    )

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)

    # Generate character & prop sheets once if missing
    for key, asset in (manifest.get("assets") or {}).items():
        sheet = Path(asset.get("sheet_path", f"assets/{key.lstrip('@')}.png"))
        generate_still(api_key, asset.get("prompt", ""), sheet)

    write_ass_subtitles(manifest, ep_id)

    for scene in manifest.get("scenes", [])[:2]:
        out_mp4 = CLIPS_DIR / f"{ep_id}_{scene['id']}.mp4"
        if engine == "omni_flash":
            render_omni_scene(client, api_key, ep_id, scene, out_mp4)
        else:
            render_kenburns_scene(api_key, ep_id, scene, out_mp4)
        print(f"Rendered {out_mp4} using {engine}", flush=True)


if __name__ == "__main__":
    main()
