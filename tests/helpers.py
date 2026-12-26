"""Pure-stdlib E2E test utilities for micro-drama-studio.

No external pip/npm dependencies. Uses Python 3.12 stdlib plus the preinstalled
Playwright Python package + /usr/bin/google-chrome for headless browser checks.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import json
import os
import re
import socketserver
import struct
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

CHROME_PATH = "/usr/bin/google-chrome"
DEFAULT_LIVE_URL = "https://micro-drama-studio.pages.dev"
MAX_CLOUDFLARE_FILE_BYTES = 25 * 1024 * 1024  # 25 MiB Cloudflare Pages limit
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
TAG_PATTERN = re.compile(r"@(?:char|prop)_[A-Za-z0-9_]+|@[A-Za-z0-9_]+")


def get_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def http_get(url: str, timeout: float = 10.0) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "micro-drama-studio-e2e/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LocalStaticServer:
    """Context manager serving repo_root over 127.0.0.1:<ephemeral_port>."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = str(directory or get_repo_root())
        self._server: _ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url: str = ""

    def __enter__(self) -> "LocalStaticServer":
        handler = functools.partial(_QuietHandler, directory=self.directory)
        self._server = _ThreadingHTTPServer(("127.0.0.1", 0), handler)
        host, port = self._server.server_address
        self.base_url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)


def parse_png_ihdr(path: Path) -> dict[str, int]:
    """Validate PNG signature and parse IHDR chunk using pure stdlib."""
    if not path.is_file():
        raise ValueError(f"PNG file not found: {path}")
    data = path.read_bytes()
    if len(data) < 26:
        raise ValueError(f"PNG file too small ({len(data)} bytes): {path}")
    if data[:8] != PNG_SIGNATURE:
        raise ValueError(f"Invalid PNG signature in {path}")
    length, chunk_type = struct.unpack(">I4s", data[8:16])
    if chunk_type != b"IHDR" or length != 13:
        raise ValueError(f"Invalid PNG IHDR chunk ({chunk_type!r}, len={length}) in {path}")
    width, height, bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid PNG dimensions {width}x{height} in {path}")
    return {
        "width": width,
        "height": height,
        "bit_depth": bit_depth,
        "color_type": color_type,
        "size_bytes": len(data),
    }


def parse_mp4_boxes(path: Path) -> dict[str, Any]:
    """Walk top-level ISO BMFF / MP4 boxes using pure stdlib."""
    if not path.is_file():
        raise ValueError(f"MP4 file not found: {path}")
    size = path.stat().st_size
    if size < 16:
        raise ValueError(f"MP4 file too small ({size} bytes): {path}")

    boxes: list[str] = []
    moov_children: list[str] = []
    major_brand: str | None = None
    with path.open("rb") as fh:
        offset = 0
        while offset + 8 <= size:
            fh.seek(offset)
            header = fh.read(8)
            if len(header) < 8:
                break
            box_size, box_type_bytes = struct.unpack(">I4s", header)
            box_type = box_type_bytes.decode("latin1", errors="replace")
            header_size = 8
            if box_size == 1:
                ext = fh.read(8)
                if len(ext) < 8:
                    raise ValueError(f"Truncated 64-bit box size in {path}")
                box_size = struct.unpack(">Q", ext)[0]
                header_size = 16
            elif box_size == 0:
                box_size = size - offset
            if box_size < header_size or offset + box_size > size:
                raise ValueError(
                    f"Corrupt MP4 box '{box_type}' size={box_size} at offset={offset} (file_size={size}) in {path}"
                )
            if box_type == "ftyp" and box_size >= header_size + 4:
                major_brand = fh.read(4).decode("latin1", errors="replace")
            elif box_type == "moov":
                child_off = offset + header_size
                moov_end = offset + box_size
                while child_off + 8 <= moov_end:
                    fh.seek(child_off)
                    cheader = fh.read(8)
                    if len(cheader) < 8:
                        break
                    csize, ctype_bytes = struct.unpack(">I4s", cheader)
                    ctype = ctype_bytes.decode("latin1", errors="replace")
                    chead = 8
                    if csize == 1:
                        cext = fh.read(8)
                        if len(cext) < 8:
                            break
                        csize = struct.unpack(">Q", cext)[0]
                        chead = 16
                    elif csize == 0:
                        csize = moov_end - child_off
                    if csize < chead or child_off + csize > moov_end:
                        break
                    moov_children.append(ctype)
                    child_off += csize
            boxes.append(box_type)
            offset += box_size

    return {
        "size_bytes": size,
        "size_mib": size / (1024 * 1024),
        "boxes": boxes,
        "moov_children": moov_children,
        "has_ftyp": "ftyp" in boxes,
        "has_moov": "moov" in boxes,
        "has_mdat": "mdat" in boxes,
        "has_mvhd": "mvhd" in moov_children,
        "has_trak": "trak" in moov_children,
        "major_brand": major_brand,
    }


def validate_episode_manifest(manifest: Any, label: str = "manifest") -> list[str]:
    """Validate an episode manifest dict against AGENTS.md & SKILL.md rules."""
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return [f"{label}: root must be a JSON object"]

    if manifest.get("aspect") != "9:16":
        errors.append(f"{label}: aspect must be '9:16', got {manifest.get('aspect')!r}")

    assets = manifest.get("assets")
    if not isinstance(assets, dict) or not assets:
        errors.append(f"{label}: 'assets' must be a non-empty object")
        assets = {}
    else:
        for key in assets:
            if not isinstance(key, str) or not key.startswith("@"):
                errors.append(f"{label}: asset key {key!r} must start with '@'")

    scenes = manifest.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        errors.append(f"{label}: 'scenes' must be a non-empty array")
        return errors

    required_scene_fields = ("id", "duration_sec", "image_refs", "voice_refs", "prompt", "dialogue_windows")
    seen_scene_ids: set[str] = set()
    for idx, scene in enumerate(scenes):
        s_label = f"{label}.scenes[{idx}]"
        if not isinstance(scene, dict):
            errors.append(f"{s_label}: must be an object")
            continue
        for field in required_scene_fields:
            if field not in scene:
                errors.append(f"{s_label}: missing required field '{field}'")

        sid = scene.get("id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(f"{s_label}: id must be a non-empty string")
        elif sid in seen_scene_ids:
            errors.append(f"{s_label}: duplicate scene id {sid!r}")
        else:
            seen_scene_ids.add(sid)

        duration = scene.get("duration_sec")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
            errors.append(f"{s_label}: duration_sec must be > 0, got {duration!r}")

        prompt = scene.get("prompt", "")
        if not isinstance(prompt, str) or not prompt.strip():
            errors.append(f"{s_label}: prompt must be a non-empty string")
        else:
            for tag in TAG_PATTERN.findall(prompt):
                if tag not in assets:
                    errors.append(f"{s_label}: tag {tag!r} in prompt is not defined in assets")

        for ref_field in ("image_refs", "voice_refs"):
            refs = scene.get(ref_field)
            if not isinstance(refs, list):
                errors.append(f"{s_label}: {ref_field} must be a list")
                continue
            for ref in refs:
                if isinstance(ref, str):
                    for tag in TAG_PATTERN.findall(ref):
                        if tag not in assets:
                            errors.append(f"{s_label}: tag {tag!r} in {ref_field} is not defined in assets")

        windows = scene.get("dialogue_windows")
        if not isinstance(windows, list):
            errors.append(f"{s_label}: dialogue_windows must be a list")
        else:
            for w_idx, win in enumerate(windows):
                if not isinstance(win, dict):
                    errors.append(f"{s_label}.dialogue_windows[{w_idx}]: must be an object")
                    continue
                for wf in ("speaker", "start_sec", "end_sec", "line"):
                    if wf not in win:
                        errors.append(f"{s_label}.dialogue_windows[{w_idx}]: missing '{wf}'")
                st = win.get("start_sec")
                en = win.get("end_sec")
                if (
                    isinstance(st, bool)
                    or isinstance(en, bool)
                    or not isinstance(st, (int, float))
                    or not isinstance(en, (int, float))
                ):
                    errors.append(
                        f"{s_label}.dialogue_windows[{w_idx}]: start_sec and end_sec must be numbers, got [{st!r}, {en!r}]"
                    )
                else:
                    valid_dur = not isinstance(duration, bool) and isinstance(duration, (int, float))
                    if st < 0 or en <= st or (valid_dur and en > duration):
                        errors.append(
                            f"{s_label}.dialogue_windows[{w_idx}]: invalid window [{st}, {en}] for duration {duration}"
                        )

    return errors


class BrowserSession:
    """Wrapper holding Playwright page and captured console/page errors."""

    def __init__(self, page: Any, console_errors: list[str], page_errors: list[str]) -> None:
        self.page = page
        self.console_errors = console_errors
        self.page_errors = page_errors


@contextlib.contextmanager
def open_chrome_page(
    url: str,
    *,
    reduced_motion: bool = False,
    viewport: tuple[int, int] = (1280, 900),
    wait_until: str = "load",
) -> Iterator[BrowserSession]:
    """Open a headless Google Chrome page via Playwright."""
    from playwright.sync_api import sync_playwright  # preinstalled in VM

    if not Path(CHROME_PATH).exists():
        raise RuntimeError(f"Google Chrome binary not found at {CHROME_PATH}")

    console_errors: list[str] = []
    page_errors: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=CHROME_PATH,
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            context = browser.new_context(
                viewport={"width": viewport[0], "height": viewport[1]},
                reduced_motion="reduce" if reduced_motion else "no-preference",
            )
            page = context.new_page()
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(url, wait_until=wait_until, timeout=20000)
            page.wait_for_timeout(250)
            yield BrowserSession(page=page, console_errors=console_errors, page_errors=page_errors)
        finally:
            browser.close()


def is_live_enabled() -> bool:
    return os.environ.get("MDS_RUN_LIVE", "").strip() in ("1", "true", "TRUE", "yes")


def get_live_base_url() -> str:
    return os.environ.get("MDS_BASE_URL", DEFAULT_LIVE_URL).rstrip("/")
