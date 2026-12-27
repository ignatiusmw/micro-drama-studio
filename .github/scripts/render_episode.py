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
    "none": [],
}

TTS_PROVIDER_ORDER = {
    "auto": ["groq", "huggingface", "gemini", "edge"],
    "groq": ["groq"],
    "huggingface": ["huggingface"],
    "gemini": ["gemini"],
    "edge": ["edge"],
    "none": [],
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
        "Style: Default,DejaVu Sans,54,&H00FFFFFF,&H000000FF,&H00000000,&HB0000000,1,0,0,0,100,100,0,0,1,4,2,2,64,64,340,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    offset = 0.0
    scenes = manifest.get("scenes", [])
    for idx, scene in enumerate(scenes):
        dur = float(scene.get("duration_sec", 8))
        for dw in scene.get("dialogue_windows", []):
            start = offset + float(dw.get("start_sec", 0))
            end = offset + float(dw.get("end_sec", 3.5))
            text = str(dw.get("line", "")).replace("\n", " ").strip()
            speaker = str(dw.get("speaker", "")).strip()
            styled = f"{{\\c&H00FBBF24&}}{speaker}:{{\\c&H00FFFFFF&}} {text}" if speaker else text
            lines.append(
                f"Dialogue: 0,{fmt_ass_time(start)},{fmt_ass_time(end)},Default,{speaker},0,0,0,,{styled}"
            )
        offset += max(0.0, dur - 0.5) if idx < len(scenes) - 1 else dur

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


def slugify(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "default"


VOICE_MAP = {
    "@char_a": {"groq": "tara", "gemini": "Kore", "edge": "en-US-AriaNeural"},
    "@char_b": {"groq": "leo", "gemini": "Fenrir", "edge": "en-US-GuyNeural"},
    "narrator": {"groq": "mia", "gemini": "Aoede", "edge": "en-US-JennyNeural"},
}


def generate_tts(text: str, out_audio: Path, provider_mode: str = "auto", speaker: str = "@char_a") -> bool:
    if not text.strip():
        return False

    voice_cfg = VOICE_MAP.get(speaker, VOICE_MAP["narrator"])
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
                        "voice": voice_cfg["groq"],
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
                    print(f"[tts] Generated {out_audio} via Groq ({voice_cfg['groq']})", flush=True)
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

        elif provider == "edge":
            try:
                mp3_tmp = out_audio.with_suffix(".mp3")
                subprocess.run(
                    ["edge-tts", "--voice", voice_cfg["edge"], "--text", text, "--write-media", str(mp3_tmp)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if mp3_tmp.exists() and mp3_tmp.stat().st_size > 256:
                    mp3_tmp.replace(out_audio)
                    print(f"[tts] Generated {out_audio} via Edge-TTS ({voice_cfg['edge']})", flush=True)
                    return True
            except Exception as exc:
                print(f"[tts] Edge-TTS fallback for {out_audio}: {exc}", flush=True)

    return False


def _camera_filter(scene_idx: int, frames: int) -> str:
    """Return varied 2x-supersampled cinematic Ken Burns motion + color grade per scene."""
    moves = [
        f"zoompan=z='min(zoom+0.0014,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30",
        f"zoompan=z='if(lte(zoom,1.0),1.12,max(1.0,zoom-0.0012))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30",
        f"zoompan=z='1.08':x='min(iw-iw/zoom,on*0.85)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps=30",
        f"zoompan=z='1.08':x='iw/2-(iw/zoom/2)':y='max(0,(ih-ih/zoom)-on*1.05)':d={frames}:s=1080x1920:fps=30",
    ]
    zp = moves[scene_idx % len(moves)]
    return f"scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,{zp},eq=contrast=1.08:saturation=1.12,vignette=PI/4,format=yuv420p"


def _resolve_speaker_key(speaker: str, assets: dict | None) -> str:
    if speaker in VOICE_MAP:
        return speaker
    s_low = (speaker or "").strip().lower()
    if assets:
        for key, meta in assets.items():
            name = (meta.get("name") or "").strip().lower()
            if name and (name == s_low or s_low in name or name in s_low):
                return key if key in VOICE_MAP else "@char_a"
    return "@char_b" if any(w in s_low for w in ("kade", "julian", "agent", "he", "mr.")) else "@char_a"


def render_kenburns_scene(
    ep_id: str,
    scene: dict,
    out_mp4: Path,
    image_provider: str = "auto",
    tts_provider: str = "auto",
    series_slug: str = "",
    assets: dict | None = None,
    scene_idx: int = 0,
) -> None:
    sid = scene["id"]
    dur = int(scene.get("duration_sec", 8))
    series_assets = ASSETS_DIR / "series" / series_slug if series_slug else ASSETS_DIR
    still_path = series_assets / f"{ep_id}_{sid}.png"
    has_still = generate_still(
        f"9:16 vertical cinematic still frame, anamorphic film grain, dramatic rim lighting: {scene['prompt']}",
        still_path,
        provider_mode=image_provider,
    )
    if not has_still:
        ep_num = int(ep_id.replace("ep", "")) if ep_id.startswith("ep") else 1
        candidates = [
            ASSETS_DIR / "posters" / f"{series_slug}.webp" if series_slug else None,
            ASSETS_DIR / "posters" / f"{series_slug}.png" if series_slug else None,
            series_assets / "char_a_sheet.png",
            series_assets / "char_b_sheet.png",
            series_assets / "prop_1.png",
            ASSETS_DIR / "ep01_s01.png",
            ASSETS_DIR / "ep01_s02.png",
            ASSETS_DIR / "char_a_sheet.png",
            ASSETS_DIR / "char_b_sheet.png",
            ASSETS_DIR / "prop_1.png",
        ]
        valid = [c for c in candidates if c is not None and c.exists() and c.stat().st_size > 1024]
        if valid:
            still_path = valid[(ep_num + scene_idx) % len(valid)]
            has_still = True
            print(f"[image] Using varied fallback {still_path} for {ep_id}_{sid}", flush=True)

    # Generate per-window timed multi-voice TTS clips
    tts_clips: list[tuple[float, Path]] = []
    for w_idx, dw in enumerate(scene.get("dialogue_windows", [])):
        line = (dw.get("line") or "").strip()
        if not line:
            continue
        speaker = _resolve_speaker_key(dw.get("speaker") or "@char_a", assets)
        start_sec = max(0.0, float(dw.get("start_sec", 0.0)))
        wav_path = Path(f"/tmp/{ep_id}_{sid}_w{w_idx}.audio")
        if generate_tts(line, wav_path, provider_mode=tts_provider, speaker=speaker) and wav_path.exists():
            tts_clips.append((start_sec, wav_path))

    if has_still:
        video_in = ["-i", str(still_path)]
        frames = dur * 30
        vf = _camera_filter(scene_idx, frames)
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

    # Subtle low-volume cinematic tension bed + timed multi-voice TTS mix
    bed_input = ["-f", "lavfi", "-i", f"aevalsrc=0.025*sin(2*PI*65*t)+0.015*sin(2*PI*97.5*t):s=48000:c=stereo:d={dur}"]
    if tts_clips:
        tts_inputs: list[str] = []
        filter_parts = [f"[0:v]{vf}[v]"]
        mix_labels = ["[1:a]"]
        for c_idx, (start_sec, clip_path) in enumerate(tts_clips):
            tts_inputs.extend(["-i", str(clip_path)])
            in_idx = c_idx + 2
            delay_ms = max(0, int(round(start_sec * 1000)))
            lbl = f"[t{c_idx}]"
            filter_parts.append(f"[{in_idx}:a]adelay={delay_ms}|{delay_ms},loudnorm=I=-16:TP=-1.5:LRA=11{lbl}")
            mix_labels.append(lbl)
        filter_parts.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,alimiter=limit=0.95[a]")
        cmd = [
            "ffmpeg", "-y", *video_in, *bed_input, *tts_inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", "[v]", "-map", "[a]",
            "-t", str(dur), "-c:v", "libx264", "-crf", "22", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(out_mp4),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", *video_in, *bed_input,
            "-vf", vf,
            "-map", "0:v", "-map", "1:a",
            "-t", str(dur), "-c:v", "libx264", "-crf", "22", "-preset", "medium", "-pix_fmt", "yuv420p",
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
    series_slug: str = "",
    scene_idx: int = 0,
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

    render_kenburns_scene(
        ep_id, scene, out_mp4,
        image_provider=image_provider, tts_provider=tts_provider,
        series_slug=series_slug, assets=manifest.get("assets"), scene_idx=scene_idx,
    )


def render_omni_scene(
    ep_id: str,
    manifest: dict,
    scene: dict,
    out_mp4: Path,
    image_provider: str = "auto",
    tts_provider: str = "auto",
    series_slug: str = "",
    scene_idx: int = 0,
) -> None:
    api_key = (os.environ.get("PAID_GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        print(f"[omni_flash] GEMINI_API_KEY unset, falling back to Ken Burns for {ep_id}_{scene['id']}", flush=True)
        render_kenburns_scene(
            ep_id, scene, out_mp4,
            image_provider=image_provider, tts_provider=tts_provider,
            series_slug=series_slug, assets=manifest.get("assets"), scene_idx=scene_idx,
        )
        return

    try:
        from google import genai
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta", "timeout": 45_000})
        dur = min(15, max(3, int(scene.get("duration_sec", 8))))
        assets = manifest.get("assets") or {}
        ref_notes = "; ".join(
            f"{k}: {assets[k].get('name', '')} ({assets[k].get('role', '')})"
            for k in (scene.get("image_refs") or [])
            if isinstance(k, str) and k in assets
        )
        enriched_prompt = f"{scene['prompt']} [Continuity refs: {ref_notes}]" if ref_notes else scene["prompt"]
        resp = client.interactions.create(
            model="gemini-omni-1.2-flash",
            input=enriched_prompt,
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

    render_kenburns_scene(
        ep_id, scene, out_mp4,
        image_provider=image_provider, tts_provider=tts_provider,
        series_slug=series_slug, assets=manifest.get("assets"), scene_idx=scene_idx,
    )


def _probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        text=True,
    ).strip()
    return float(out)


def assemble_episode(manifest: dict, ep_id: str) -> Path:
    scenes = manifest.get("scenes", [])
    clips = [CLIPS_DIR / f"{ep_id}_{s['id']}.mp4" for s in scenes if (CLIPS_DIR / f"{ep_id}_{s['id']}.mp4").exists()]
    if not clips:
        raise RuntimeError(f"No scene clips found for {ep_id}")

    stitched = Path(f"/tmp/{ep_id}_stitched.mp4")
    if len(clips) == 1:
        stitched.write_bytes(clips[0].read_bytes())
    else:
        transitions = ("fade", "smoothleft", "wipeup")
        inputs = []
        for c in clips:
            inputs.extend(["-i", str(c)])
        durs = [_probe_duration(c) for c in clips]
        vf_parts = []
        af_parts = []
        v_prev = "[0:v]"
        a_prev = "[0:a]"
        acc_dur = durs[0]
        for idx in range(1, len(clips)):
            offset = max(0.0, acc_dur - 0.5)
            v_out = f"[v{idx}]" if idx < len(clips) - 1 else "[v]"
            a_out = f"[a{idx}]" if idx < len(clips) - 1 else "[a]"
            tr = transitions[(idx - 1) % len(transitions)]
            vf_parts.append(f"{v_prev}[{idx}:v]xfade=transition={tr}:duration=0.5:offset={offset:.3f}{v_out}")
            af_parts.append(f"{a_prev}[{idx}:a]acrossfade=d=0.5{a_out}")
            v_prev, a_prev = v_out, a_out
            acc_dur = offset + durs[idx]
        run([
            "ffmpeg", "-y", *inputs,
            "-filter_complex", ";".join(vf_parts + af_parts),
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-crf", "22", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(stitched),
        ])

    subs = SUBS_DIR / f"{ep_id}.ass"
    subbed = Path(f"/tmp/{ep_id}_subbed.mp4")
    if subs.exists():
        run(["ffmpeg", "-y", "-i", str(stitched), "-vf", f"ass={subs}", "-c:v", "libx264", "-crf", "22", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "copy", str(subbed)])
    else:
        subbed.write_bytes(stitched.read_bytes())

    last_frame = Path(f"/tmp/{ep_id}_last.png")
    flash = Path(f"/tmp/{ep_id}_flash.mp4")
    cliff = Path(f"/tmp/{ep_id}_cliff.mp4")
    final_out = Path(f"{ep_id}_final.mp4")
    run(["ffmpeg", "-y", "-sseof", "-0.1", "-i", str(subbed), "-update", "1", "-frames:v", "1", str(last_frame)])
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=white:s=1080x1920:r=30:d=0.15", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.15", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(flash)])
    run(["ffmpeg", "-y", "-i", str(last_frame), "-f", "lavfi", "-i", "aevalsrc=0.14*sin(2*PI*55*t)*exp(-1.8*t):s=48000:c=stereo:d=1.5", "-filter_complex", "[0:v]scale=2160:3840,hue=s=0,zoompan=z='min(zoom+0.0025,1.12)':d=45:s=1080x1920:fps=30,format=yuv420p[v]", "-map", "[v]", "-map", "1:a:0", "-c:v", "libx264", "-preset", "medium", "-c:a", "aac", "-t", "1.5", str(cliff)])
    run(["ffmpeg", "-y", "-i", str(subbed), "-i", str(flash), "-i", str(cliff), "-filter_complex", "[0:v][0:a][1:v][1:a][2:v][2:a]concat=n=3:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "22", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(final_out)])
    print(f"Assembled {final_out} ({len(clips)} scenes)", flush=True)
    return final_out


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: render_episode.py <epXX> [--assemble]", file=sys.stderr)
        sys.exit(1)

    ep_id = sys.argv[1]
    do_assemble = "--assemble" in sys.argv[2:]
    engine = os.environ.get("VIDEO_ENGINE", "ffmpeg_kenburns").strip().lower() or "ffmpeg_kenburns"
    image_provider = os.environ.get("IMAGE_PROVIDER", "auto").strip().lower() or "auto"
    tts_provider = os.environ.get("TTS_PROVIDER", "auto").strip().lower() or "auto"

    manifest = json.loads(Path(f"manifests/{ep_id}.json").read_text(encoding="utf-8"))
    series_slug = slugify(manifest.get("series_title", "default"))

    series_assets_dir = ASSETS_DIR / "series" / series_slug
    series_assets_dir.mkdir(parents=True, exist_ok=True)
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)

    # Generate per-series character & prop sheets once if missing
    for key, asset in (manifest.get("assets") or {}).items():
        sheet_name = Path(asset.get("sheet_path", f"{key.lstrip('@')}.png")).name
        sheet = series_assets_dir / sheet_name
        generate_still(asset.get("prompt", ""), sheet, provider_mode=image_provider)

    write_ass_subtitles(manifest, ep_id)

    for idx, scene in enumerate(manifest.get("scenes", [])):
        out_mp4 = CLIPS_DIR / f"{ep_id}_{scene['id']}.mp4"
        if engine == "omni_flash":
            render_omni_scene(
                ep_id, manifest, scene, out_mp4,
                image_provider=image_provider, tts_provider=tts_provider,
                series_slug=series_slug, scene_idx=idx,
            )
        elif engine == "colab_gpu":
            render_colab_gpu_scene(
                ep_id, manifest, scene, out_mp4,
                image_provider=image_provider, tts_provider=tts_provider,
                series_slug=series_slug, scene_idx=idx,
            )
        else:
            render_kenburns_scene(
                ep_id, scene, out_mp4,
                image_provider=image_provider, tts_provider=tts_provider,
                series_slug=series_slug, assets=manifest.get("assets"), scene_idx=idx,
            )
        print(f"Rendered {out_mp4} using {engine} (image={image_provider}, tts={tts_provider})", flush=True)

    if do_assemble:
        assemble_episode(manifest, ep_id)


if __name__ == "__main__":
    main()
