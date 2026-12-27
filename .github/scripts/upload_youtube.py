#!/usr/bin/env python3
"""Upload rendered 9:16 micro-drama episodes to YouTube Shorts via YouTube Data API v3."""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

STUDIO_URL = "https://micro-drama-studio.pages.dev"
STRIPE_LINK = "https://buy.stripe.com/bJe3cuadZgrybhNaTa4sR0q"


def get_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    body = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def upload_video(access_token: str, video_path: Path, title: str, description: str, publish_at: str | None) -> str:
    status = {"privacyStatus": "private" if publish_at else "public", "selfDeclaredMadeForKids": False}
    if publish_at:
        status["publishAt"] = publish_at

    metadata = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": ["Shorts", "MicroDrama", "AIDrama", "VerticalSeries"],
            "categoryId": "24",
        },
        "status": status,
    }

    init_req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=json.dumps(metadata).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(video_path.stat().st_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        method="POST",
    )
    with urllib.request.urlopen(init_req, timeout=30) as resp:
        upload_url = resp.headers["Location"]

    video_bytes = video_path.read_bytes()
    put_req = urllib.request.Request(
        upload_url,
        data=video_bytes,
        headers={"Content-Type": "video/mp4", "Content-Length": str(len(video_bytes))},
        method="PUT",
    )
    with urllib.request.urlopen(put_req, timeout=300) as resp:
        result = json.loads(resp.read().decode("utf-8"))
        return f"https://youtube.com/shorts/{result['id']}"


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: upload_youtube.py <epXX>", file=sys.stderr)
        sys.exit(1)

    ep_id = sys.argv[1]
    video_path = Path(f"{ep_id}_final.mp4")
    if not video_path.exists():
        print(f"Skipping YouTube upload: {video_path} not found.")
        return
    if Path(f"clips/{ep_id}.no_image").exists() and os.environ.get("ALLOW_BLANK_YOUTUBE", "") != "1":
        print(f"Skipping YouTube upload for {ep_id}: rendered without visual assets (clips/{ep_id}.no_image present).")
        return

    client_id = os.environ.get("YT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YT_REFRESH_TOKEN_V2", "").strip()

    if not (client_id and client_secret and refresh_token):
        print("Skipping YouTube upload: set YT_CLIENT_ID, YT_CLIENT_SECRET, and YT_REFRESH_TOKEN_V2 secrets to enable.")
        return

    manifest_file = Path(os.environ.get("MANIFEST_PATH") or f"manifests/{ep_id}.json")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    series_title = manifest.get("series_title", "Micro-Drama")
    ep_title = manifest.get("episode_title", ep_id.upper())
    is_short = ep_id.startswith("short_")
    ep_num = 1 if is_short else int(ep_id.replace("ep", ""))

    stripe_link = STRIPE_LINK
    idx_path = Path("manifests/series_index.json")
    if idx_path.exists():
        try:
            idx = json.loads(idx_path.read_text(encoding="utf-8"))
            for entry in idx.get("series", []):
                if entry.get("series_title") == series_title and entry.get("stripe_link"):
                    stripe_link = entry["stripe_link"]
                    break
        except (OSError, json.JSONDecodeError):
            pass

    if is_short:
        title = f"{ep_title} #Shorts"
        description = (
            f"{ep_title}\n\n"
            f"Concept: {manifest.get('concept_taught', 'Curiosity Short')}\n"
            f"Explore more 9:16 micro-dramas: {STUDIO_URL}\n\n"
            f"#Shorts #MicroDrama #Curiosity #Storytelling"
        )
        publish_at = None
    else:
        title = f"{series_title} | Ep {ep_num}: {ep_title} #Shorts"
        description = (
            f"{series_title} — Episode {ep_num}: {ep_title}\n\n"
            f"Watch Episodes 1–3 free & explore the storyboard: {STUDIO_URL}\n"
            f"Unlock Full Season (Episodes 4–10): {stripe_link}\n\n"
            f"#Shorts #MicroDrama #VerticalDrama"
        )

        # Ep 1-3 publish immediately; Ep 4-10 stagger across the week (12h intervals)
        publish_at = None
        if ep_num > 3:
            dt = datetime.now(timezone.utc) + timedelta(hours=12 * (ep_num - 3))
            publish_at = dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    catalog_path = Path("manifests/series_catalog.json")
    repo_slug = os.environ.get("GITHUB_REPOSITORY", "ignatiusmw/micro-drama-studio")
    release_url = f"https://github.com/{repo_slug}/releases/download/render-{ep_id}/{ep_id}_final.mp4"

    def update_catalog(yt_url: str = "", pending: bool = False) -> None:
        if not catalog_path.exists():
            return
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        for item in catalog.get("episodes", []):
            if item.get("episode") == ep_id:
                item["release_url"] = release_url
                if yt_url:
                    item["youtube_url"] = yt_url
                item["youtube_pending"] = pending
        catalog_path.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")

    try:
        token = get_access_token(client_id, client_secret, refresh_token)
        yt_url = upload_video(token, video_path, title, description, publish_at)
        print(f"Uploaded {ep_id} to YouTube Shorts: {yt_url}", flush=True)
        update_catalog(yt_url=yt_url, pending=False)
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="ignore")
        if "uploadLimitExceeded" in body or "quotaExceeded" in body:
            print(f"YouTube upload limit reached for {ep_id}; queued in GitHub Releases ({release_url}).", flush=True)
            update_catalog(pending=True)
            return
        print(f"YouTube upload failed ({err.code}): {body}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
