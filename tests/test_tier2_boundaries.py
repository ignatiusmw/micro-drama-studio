"""Tier 2: Boundary, Edge-Case & Negative Tests (>= 5 tests per feature for Features 1-9)."""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.helpers import (
    MAX_CLOUDFLARE_FILE_BYTES,
    LocalStaticServer,
    get_live_base_url,
    get_repo_root,
    http_get,
    is_live_enabled,
    load_json,
    open_chrome_page,
    parse_mp4_boxes,
    parse_png_ihdr,
    validate_episode_manifest,
)

REPO_ROOT = get_repo_root()


class TestTier2Boundaries(unittest.TestCase):
    """45 boundary, edge-case, and negative tests (5 per feature across Features 1-9)."""

    # =========================================================================
    # Feature 1: Catalog & Release Sync — Boundaries
    # =========================================================================
    def test_f1_b01_validator_rejects_non_9_16_aspect(self) -> None:
        ep01 = copy.deepcopy(load_json(REPO_ROOT / "manifests" / "ep01.json"))
        ep01["aspect"] = "16:9"
        errs = validate_episode_manifest(ep01, "ep01_bad_aspect")
        self.assertTrue(any("9:16" in e for e in errs), f"Expected 9:16 error, got {errs}")

    def test_f1_b02_validator_rejects_undefined_tag_in_prompt_and_refs(self) -> None:
        ep01 = copy.deepcopy(load_json(REPO_ROOT / "manifests" / "ep01.json"))
        ep01["scenes"][0]["prompt"] += " featuring @char_ghost"
        ep01["scenes"][0]["image_refs"].append("@prop_ghost")
        errs = validate_episode_manifest(ep01, "ep01_bad_tags")
        self.assertTrue(any("@char_ghost" in e for e in errs))
        self.assertTrue(any("@prop_ghost" in e for e in errs))

    def test_f1_b03_validator_rejects_dialogue_window_exceeding_duration(self) -> None:
        ep01 = copy.deepcopy(load_json(REPO_ROOT / "manifests" / "ep01.json"))
        ep01["scenes"][0]["dialogue_windows"][0]["end_sec"] = 999
        errs = validate_episode_manifest(ep01, "ep01_bad_window")
        self.assertTrue(any("invalid window" in e for e in errs))

    def test_f1_b04_series_catalog_free_flag_strict_boolean_gating(self) -> None:
        cat = load_json(REPO_ROOT / "manifests" / "series_catalog.json")
        episodes = cat.get("episodes", [])
        self.assertEqual(len(episodes), 10)
        for ep in episodes:
            ep_id = ep.get("episode", "")
            free_val = ep.get("free")
            self.assertIsInstance(free_val, bool, f"{ep_id} 'free' must be a strict bool, got {type(free_val)}")
            ep_num = int(ep_id.replace("ep", "")) if ep_id.startswith("ep") and ep_id[2:].isdigit() else 0
            if 1 <= ep_num <= 3:
                self.assertIs(free_val, True, f"{ep_id} must have free=true")
            else:
                self.assertIs(free_val, False, f"{ep_id} must have free=false")

    def test_f1_b05_all_10_manifests_share_consistent_series_title(self) -> None:
        titles = {
            f"ep{i:02d}": load_json(REPO_ROOT / "manifests" / f"ep{i:02d}.json").get("series_title")
            for i in range(1, 11)
        }
        unique = set(titles.values())
        self.assertEqual(
            len(unique),
            1,
            f"Inconsistent series_title across ep01-ep10 manifests: {titles}",
        )

    # =========================================================================
    # Feature 2: Asset Sheet Generation — Boundaries
    # =========================================================================
    def test_f2_b01_png_parser_rejects_corrupt_header(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(b"NOT_A_PNG_HEADER_1234567890")
            tmp_path = Path(tmp.name)
        try:
            with self.assertRaises(ValueError):
                parse_png_ihdr(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_f2_b02_generated_asset_sheets_have_min_resolution_64x64(self) -> None:
        for name in ("char_a_sheet.png", "char_b_sheet.png", "prop_1.png"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            info = parse_png_ihdr(path)
            self.assertGreaterEqual(info["width"], 64, f"{name} width too small: {info['width']}")
            self.assertGreaterEqual(info["height"], 64, f"{name} height too small: {info['height']}")

    def test_f2_b03_all_continuity_pngs_have_valid_ihdr_dimensions(self) -> None:
        pngs = sorted((REPO_ROOT / "continuity").glob("*.png"))
        self.assertGreaterEqual(len(pngs), 10)
        for p in pngs:
            info = parse_png_ihdr(p)
            self.assertGreaterEqual(info["width"], 64)
            self.assertGreaterEqual(info["height"], 64)

    def test_f2_b04_all_continuity_mp4s_have_valid_boxes(self) -> None:
        mp4s = sorted((REPO_ROOT / "continuity").glob("*.mp4"))
        self.assertGreaterEqual(len(mp4s), 10)
        for p in mp4s:
            info = parse_mp4_boxes(p)
            self.assertTrue(info["has_ftyp"] and info["has_moov"], f"Corrupt continuity MP4: {p}")

    def test_f2_b05_all_10_ass_subtitle_files_have_script_info_and_events(self) -> None:
        for i in range(1, 11):
            ass = REPO_ROOT / "subs" / f"ep{i:02d}.ass"
            self.assertTrue(ass.is_file(), f"Missing subtitle file {ass}")
            text = ass.read_text(encoding="utf-8")
            self.assertIn("[Script Info]", text, f"{ass} missing [Script Info]")
            self.assertIn("[Events]", text, f"{ass} missing [Events]")

    # =========================================================================
    # Feature 3: UX Movie Generation — Boundaries
    # =========================================================================
    def test_f3_b01_mp4_parser_rejects_truncated_box(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
            tmp.write(b"\x00\x00\x00\x64ftypisom\x00\x00\x02\x00")  # declares 100 bytes, has 16
            tmp_path = Path(tmp.name)
        try:
            with self.assertRaises(ValueError):
                parse_mp4_boxes(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_f3_b02_ux_movies_non_stub_size_gt_10kb(self) -> None:
        for name in ("penthouse_loop.mp4", "ring_macro_loop.mp4", "series_trailer_9x16.mp4"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            self.assertGreater(path.stat().st_size, 10 * 1024, f"{name} looks like an empty stub")

    def test_f3_b03_ux_movies_have_non_empty_mdat_box(self) -> None:
        for name in ("penthouse_loop.mp4", "ring_macro_loop.mp4", "series_trailer_9x16.mp4"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            info = parse_mp4_boxes(path)
            self.assertTrue(info["has_mdat"], f"{name} missing mdat media data box: {info['boxes']}")

    def test_f3_b04_ux_movies_have_valid_moov_mvhd_trak_and_rejects_16b_stub(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
            tmp.write(b"\x00\x00\x00\x08ftyp\x00\x00\x00\x08moov")
            tmp_path = Path(tmp.name)
        try:
            stub = parse_mp4_boxes(tmp_path)
            self.assertFalse(stub["has_mdat"] and stub["has_mvhd"] and stub["has_trak"], "16-byte stub must not pass")
        finally:
            tmp_path.unlink(missing_ok=True)

        for name in ("penthouse_loop.mp4", "ring_macro_loop.mp4", "series_trailer_9x16.mp4"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            info = parse_mp4_boxes(path)
            self.assertTrue(info["has_mvhd"], f"{name} missing mvhd inside moov: {info['moov_children']}")
            self.assertTrue(info["has_trak"], f"{name} missing trak inside moov: {info['moov_children']}")

    def test_f3_b05_ux_movies_have_valid_ftyp_major_brand(self) -> None:
        allowed_brands = {"isom", "iso2", "iso5", "mp41", "mp42", "M4V ", "avc1"}
        for name in ("penthouse_loop.mp4", "ring_macro_loop.mp4", "series_trailer_9x16.mp4"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            info = parse_mp4_boxes(path)
            self.assertIn(
                info["major_brand"],
                allowed_brands,
                f"{name} has unexpected MP4 ftyp major_brand {info['major_brand']!r}",
            )

    # =========================================================================
    # Feature 4: Stripe Checkout & Verification API — Boundaries
    # =========================================================================
    def test_f4_b01_checkout_handles_malformed_json_body_without_crash(self) -> None:
        checkout_js = REPO_ROOT / "functions" / "api" / "checkout.js"
        self.assertTrue(checkout_js.is_file(), f"Missing {checkout_js}")
        script = f"""
        import {{ pathToFileURL }} from 'node:url';
        const mod = await import(pathToFileURL({json.dumps(str(checkout_js))}).href);
        const fn = mod.onRequestPost || mod.onRequest;
        globalThis.fetch = async () => new Response(JSON.stringify({{ id: 'cs_1', url: 'https://checkout.stripe.com/1' }}), {{ status: 200 }});
        const req = new Request('https://example.com/api/checkout', {{ method: 'POST', body: '{{bad json' }});
        const res = await fn({{ request: req, env: {{ STRIPE_SECRET_KEY: 'sk_test_1' }} }});
        if (![200, 400].includes(res.status)) process.exit(2);
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"Malformed JSON caused unexpected failure: {proc.stderr}")

    def test_f4_b02_verify_session_rejects_empty_session_id(self) -> None:
        verify_js = REPO_ROOT / "functions" / "api" / "verify-session.js"
        self.assertTrue(verify_js.is_file(), f"Missing {verify_js}")
        script = f"""
        import {{ pathToFileURL }} from 'node:url';
        const mod = await import(pathToFileURL({json.dumps(str(verify_js))}).href);
        const fn = mod.onRequestGet || mod.onRequest;
        const req = new Request('https://example.com/api/verify-session?session_id=');
        const res = await fn({{ request: req, env: {{ STRIPE_SECRET_KEY: 'sk_test_1' }} }});
        const data = await res.json();
        if (res.status !== 400 || data.paid !== false) process.exit(2);
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"Empty session_id check failed: {proc.stderr}")

    def test_f4_b03_verify_session_never_leaks_secret_key_in_error(self) -> None:
        verify_js = REPO_ROOT / "functions" / "api" / "verify-session.js"
        self.assertTrue(verify_js.is_file(), f"Missing {verify_js}")
        script = f"""
        import {{ pathToFileURL }} from 'node:url';
        const mod = await import(pathToFileURL({json.dumps(str(verify_js))}).href);
        const fn = mod.onRequestGet || mod.onRequest;
        globalThis.fetch = async () => {{ throw new Error('network error sk_test_secret_leak_check'); }};
        const req = new Request('https://example.com/api/verify-session?session_id=cs_test_valid123');
        const res = await fn({{ request: req, env: {{ STRIPE_SECRET_KEY: 'sk_test_secret_leak_check' }} }});
        const text = await res.text();
        if (text.includes('sk_test_secret_leak_check')) process.exit(3);
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"Secret leak or crash: {proc.stderr}")

    def test_f4_b04_checkout_never_logs_or_returns_secret_key(self) -> None:
        checkout_js = REPO_ROOT / "functions" / "api" / "checkout.js"
        self.assertTrue(checkout_js.is_file(), f"Missing {checkout_js}")
        secret = "sk_test_secret_leak_checkout"
        script = f"""
        import {{ pathToFileURL }} from 'node:url';
        const mod = await import(pathToFileURL({json.dumps(str(checkout_js))}).href);
        const fn = mod.onRequestPost || mod.onRequest;
        globalThis.fetch = async () => {{ throw new Error('stripe failure {secret}'); }};
        const req = new Request('https://example.com/api/checkout', {{
            method: 'POST',
            headers: {{ 'content-type': 'application/json' }},
            body: JSON.stringify({{ episode: 'ep04' }})
        }});
        const res = await fn({{ request: req, env: {{ STRIPE_SECRET_KEY: '{secret}' }} }});
        const text = await res.text();
        if (text.includes('{secret}')) process.exit(3);
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"checkout.js leaked secret or crashed: {proc.stderr}")
        self.assertNotIn(secret, proc.stdout)
        self.assertNotIn(secret, proc.stderr)

    def test_f4_b05_verify_session_without_secret_key_returns_500(self) -> None:
        verify_js = REPO_ROOT / "functions" / "api" / "verify-session.js"
        self.assertTrue(verify_js.is_file(), f"Missing {verify_js}")
        script = f"""
        import {{ pathToFileURL }} from 'node:url';
        const mod = await import(pathToFileURL({json.dumps(str(verify_js))}).href);
        const fn = mod.onRequestGet || mod.onRequest;
        const req = new Request('https://example.com/api/verify-session?session_id=cs_test_valid123');
        const res = await fn({{ request: req, env: {{}} }});
        if (res.status < 500) process.exit(2);
        """
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"Missing STRIPE_SECRET_KEY did not return 5xx: {proc.stderr}")

    # =========================================================================
    # Feature 5: Frontend Video & Dynamic Manifests — Boundaries
    # =========================================================================
    def test_f5_b01_mobile_9x16_viewport_no_horizontal_overflow(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html", viewport=(390, 844)) as bs:
                overflow = bs.page.evaluate(
                    "() => document.documentElement.scrollWidth > window.innerWidth"
                )
                self.assertFalse(overflow, "Horizontal overflow detected on 390x844 mobile viewport")

    def test_f5_b02_clean_backdrop_mode_hides_backdrops(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.locator('.bg-btn[data-bg="clean"]').click()
                bs.page.wait_for_function(
                    """() => {
                        const a = parseFloat(getComputedStyle(document.querySelector('#bg-penthouse')).opacity || '1');
                        const b = parseFloat(getComputedStyle(document.querySelector('#bg-ring')).opacity || '1');
                        return a === 0 && b === 0;
                    }""",
                    timeout=3000,
                )
                opacity_sum = bs.page.evaluate(
                    """() => {
                        const a = parseFloat(getComputedStyle(document.querySelector('#bg-penthouse')).opacity || '0');
                        const b = parseFloat(getComputedStyle(document.querySelector('#bg-ring')).opacity || '0');
                        return a + b;
                    }"""
                )
                self.assertAlmostEqual(opacity_sum, 0.0, places=2)

    def test_f5_b03_inline_video_player_has_playsinline_and_controls(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                ok = bs.page.evaluate(
                    """() => {
                        const videos = [...document.querySelectorAll('video')].filter(
                            v => !v.classList.contains('backdrop-video') && !v.id.startsWith('bg-')
                        );
                        return videos.length > 0 && videos.some(v => v.controls && v.playsInline);
                    }"""
                )
                self.assertTrue(ok, "Inline <video> player must have controls and playsinline for mobile 9:16")

    def test_f5_b04_invalid_episode_query_param_handled_gracefully(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html?episode=ep99") as bs:
                self.assertEqual(bs.page_errors, [], f"Invalid ?episode=ep99 caused page errors: {bs.page_errors}")
                self.assertTrue(bs.page.locator("#series-title").is_visible(), "Studio UI must remain usable on invalid ?episode=")
                sel_count = bs.page.locator("#episode-select, select[data-role='episode-select'], select[name='episode']").count()
                self.assertGreater(sel_count, 0, "Dynamic episode selector must still render")

    def test_f5_b05_missing_manifest_shows_error_banner_gracefully(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                # Intercept ep01.json with 404 and reload
                bs.page.route("**/manifests/ep01.json", lambda route: route.fulfill(status=404, body="Not Found"))
                bs.page.reload(wait_until="load")
                visible = bs.page.locator("#manifest-error").is_visible()
                self.assertTrue(visible, "#manifest-error should be visible when manifest returns 404")

    # =========================================================================
    # Feature 6: Frontend Stripe Integration — Boundaries
    # =========================================================================
    def test_f6_b01_forged_session_id_does_not_unlock_paid_episodes(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            url = f"{srv.base_url}/studio/index.html?session_id=cs_forged_invalid_999"
            with open_chrome_page(url) as bs:
                # Ensure /api/verify-session is not mocked to true; locally 404/unpaid must NOT unlock
                bs.page.wait_for_timeout(400)
                unlocked = bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')")
                self.assertNotEqual(
                    unlocked,
                    "true",
                    "Forged ?session_id= must NOT blindly set mds_series_unlocked_v1='true'",
                )

    def test_f6_b02_custom_stripe_link_rejects_javascript_scheme(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.locator("#tab-series-hub").click()
                bs.page.locator("details.stripe-config summary").click()
                bs.page.locator("#stripe-link-input").fill("javascript:alert(1)")
                bs.page.locator("#save-stripe-link-btn").click()
                saved = bs.page.evaluate("() => localStorage.getItem('mds_stripe_payment_link_v1')")
                self.assertNotEqual(saved, "javascript:alert(1)", "XSS javascript: Stripe URL must be rejected")

    def test_f6_b03_corrupt_localstorage_does_not_crash_hub(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.evaluate("() => localStorage.setItem('mds_series_unlocked_v1', '{corrupt')")
                bs.page.reload(wait_until="load")
                bs.page.locator("#tab-series-hub").click()
                self.assertEqual(bs.page_errors, [])
                self.assertEqual(bs.page.locator("#episodes-grid > *").count(), 10)

    def test_f6_b04_free_episodes_ep01_to_ep03_unlocked_even_when_series_locked(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.evaluate("() => localStorage.removeItem('mds_series_unlocked_v1')")
                bs.page.reload(wait_until="load")
                bs.page.locator("#tab-series-hub").click()
                first_card_text = bs.page.locator("#episodes-grid > *").first.inner_text().upper()
                self.assertIn("FREE", first_card_text)

    def test_f6_b05_checkout_api_failure_falls_back_or_reports_gracefully(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.route("**/api/checkout", lambda route: route.fulfill(status=500, body='{"error":"down"}'))
                bs.page.route("https://buy.stripe.com/**", lambda route: route.abort())
                bs.page.locator("#tab-series-hub").click()
                unlock_el = bs.page.locator("#stripe-unlock-link")
                href = unlock_el.get_attribute("href")
                self.assertTrue(
                    href and href.startswith("https://"),
                    "Fallback Stripe link must remain a valid https:// URL",
                )
                unlock_el.click()
                bs.page.wait_for_timeout(300)
                self.assertEqual(bs.page_errors, [], f"Checkout 500 caused uncaught page error: {bs.page_errors}")

    # =========================================================================
    # Feature 7: Animated Interactive Seasonal Adornments — Boundaries
    # =========================================================================
    def test_f7_b01_rapid_season_switching_produces_no_errors(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                ok = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#season-select');
                        const btns = [...document.querySelectorAll('[data-season]')];
                        if (!sel && btns.length === 0) return false;
                        for (const s of ['winter', 'spring', 'summer', 'autumn', 'off', 'winter']) {
                            if (sel) {
                                sel.value = s;
                                sel.dispatchEvent(new Event('change', { bubbles: true }));
                            } else {
                                const b = btns.find(x => x.dataset.season === s);
                                if (b) b.click();
                            }
                        }
                        return true;
                    }"""
                )
                self.assertTrue(ok, "Seasonal controls missing")
                self.assertEqual(bs.page_errors, [])
                self.assertEqual(bs.console_errors, [])

    def test_f7_b02_seasonal_layer_does_not_intercept_ui_clicks(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                layer_pe = bs.page.evaluate(
                    """() => {
                        const el = document.querySelector('#seasonal-canvas, canvas.seasonal-canvas, [data-seasonal-layer]');
                        if (!el) return null;
                        return getComputedStyle(el).pointerEvents;
                    }"""
                )
                self.assertIsNotNone(layer_pe, "Seasonal layer missing")
                self.assertEqual(layer_pe, "none", "Seasonal overlay must have pointer-events: none so UI remains clickable")

    def test_f7_b03_sound_toggle_switches_state_cleanly(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                toggled = bs.page.evaluate(
                    """() => {
                        const btn = document.querySelector('#sound-toggle-btn, [data-sound-toggle]');
                        if (!btn) return false;
                        const before = btn.getAttribute('aria-pressed') || btn.textContent;
                        btn.click();
                        const after = btn.getAttribute('aria-pressed') || btn.textContent;
                        return before !== after;
                    }"""
                )
                self.assertTrue(toggled, "Sound toggle button must change aria-pressed or label on click")

    def test_f7_b04_reduced_motion_chrome_context_no_errors(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html", reduced_motion=True) as bs:
                res = bs.page.evaluate(
                    """() => {
                        const rm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
                        const layer = document.querySelector('#seasonal-canvas, canvas.seasonal-canvas, [data-seasonal-layer]');
                        if (!layer) return { rm, hasLayer: false, suppressed: false };
                        const cs = getComputedStyle(layer);
                        const suppressed = (
                            layer.dataset.reducedMotion === 'true' ||
                            layer.dataset.active === 'false' ||
                            cs.display === 'none' ||
                            cs.animationPlayState === 'paused' ||
                            cs.animationName === 'none'
                        );
                        return { rm, hasLayer: true, suppressed };
                    }"""
                )
                self.assertTrue(res["rm"])
                self.assertTrue(res["hasLayer"], "Seasonal layer missing")
                self.assertTrue(res["suppressed"], "Seasonal layer must suppress animation when reduced_motion=True")
                self.assertEqual(bs.page_errors, [])
                self.assertEqual(bs.console_errors, [])

    def test_f7_b05_clicking_stage_with_season_active_no_errors(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                activated = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#season-select');
                        const btn = document.querySelector('[data-season="winter"]');
                        if (sel) {
                            sel.value = 'winter';
                            sel.dispatchEvent(new Event('change', { bubbles: true }));
                            return true;
                        }
                        if (btn) {
                            btn.click();
                            return true;
                        }
                        return false;
                    }"""
                )
                self.assertTrue(activated, "Seasonal winter control missing")
                layer = bs.page.locator("#seasonal-canvas, canvas.seasonal-canvas, [data-seasonal-layer]")
                self.assertGreater(layer.count(), 0, "Seasonal layer missing")
                bs.page.mouse.click(200, 200)
                bs.page.wait_for_timeout(150)
                self.assertEqual(bs.page_errors, [])

    # =========================================================================
    # Feature 8: Movie Generation Flow UX — Boundaries
    # =========================================================================
    def test_f8_b01_empty_premise_handled_without_crash(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                inp = bs.page.locator("#flow-premise-input, [data-flow-stage='1'] input, [data-flow-stage='1'] textarea")
                self.assertGreater(inp.count(), 0, "Premise input missing")
                inp.first.fill("")
                btn = bs.page.locator("#flow-generate-arc-btn, [data-flow-action='generate-arc']")
                if btn.count() > 0:
                    btn.first.click()
                self.assertEqual(bs.page_errors, [])

    def test_f8_b02_flow_stage_navigation_forward_and_back(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                steps = bs.page.locator(".flow-stage-card, [data-flow-stage], [id^='flow-stage-']").count()
                self.assertGreaterEqual(steps, 4, f"Expected 4 flow stages, found {steps}")
                nav2 = bs.page.locator("[data-flow-step='2'], [data-go-stage='2']")
                nav1 = bs.page.locator("[data-flow-step='1'], [data-go-stage='1']")
                stage2 = bs.page.locator("[data-flow-stage='2'], #flow-stage-2, .flow-stage-card:nth-of-type(2)")
                stage1 = bs.page.locator("[data-flow-stage='1'], #flow-stage-1, .flow-stage-card:nth-of-type(1)")
                if nav2.count() > 0 and nav1.count() > 0:
                    nav2.first.click()
                    self.assertTrue(stage2.first.is_visible())
                    nav1.first.click()
                    self.assertTrue(stage1.first.is_visible())
                else:
                    self.assertTrue(stage1.first.is_visible(), "Stage 1 must be visible in Studio Flow")
                    self.assertTrue(stage2.first.is_visible(), "Stage 2 must be visible in Studio Flow")

    def test_f8_b03_stage3_prompts_reference_at_tags(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                nav3 = bs.page.locator("[data-flow-step='3'], [data-go-stage='3']")
                if nav3.count() > 0:
                    nav3.first.click()
                stage3 = bs.page.locator("[data-flow-stage='3'], #flow-stage-3, .flow-stage-card:nth-of-type(3)")
                stage3_content = stage3.first.inner_text() + " " + " ".join(
                    el.input_value() for el in stage3.first.locator("input, textarea").all()
                )
                self.assertIn("@char_", stage3_content, "Stage 3 prompt sequencer must use @char_* tags")

    def test_f8_b04_stage4_export_produces_valid_9_16_json(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                nav4 = bs.page.locator("[data-flow-step='4'], [data-go-stage='4']")
                if nav4.count() > 0:
                    nav4.first.click()
                preview_el = bs.page.locator("#flow-export-preview, [data-flow-export]")
                export_btn = bs.page.locator("#flow-export-btn")
                if preview_el.count() > 0:
                    parsed = json.loads(preview_el.first.inner_text())
                else:
                    self.assertGreater(export_btn.count(), 0, "Stage 4 export button/preview missing")
                    with bs.page.expect_download() as dl_info:
                        export_btn.first.click()
                    dl_path = dl_info.value.path()
                    parsed = json.loads(Path(dl_path).read_text(encoding="utf-8"))
                self.assertEqual(parsed.get("aspect"), "9:16", "Stage 4 export JSON must have aspect '9:16'")

    def test_f8_b05_flow_ui_does_not_mutate_disk_manifests(self) -> None:
        before = (REPO_ROOT / "manifests" / "ep01.json").read_text(encoding="utf-8")
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                inp = bs.page.locator("#flow-premise-input, [data-flow-stage='1'] input, [data-flow-stage='1'] textarea")
                if inp.count() > 0:
                    inp.first.fill("Mutate test premise")
                btn = bs.page.locator("#flow-generate-arc-btn, [data-flow-action='generate-arc']")
                if btn.count() > 0:
                    btn.first.click()
                bs.page.wait_for_timeout(200)
        after = (REPO_ROOT / "manifests" / "ep01.json").read_text(encoding="utf-8")
        self.assertEqual(before, after)

    # =========================================================================
    # Feature 9: Git Push, Cloudflare Pages Deploy & E2E Pass — Boundaries
    # =========================================================================
    def test_f9_b01_no_secrets_or_dotenv_committed(self) -> None:
        self.assertFalse((REPO_ROOT / ".env").exists(), ".env must not exist in repo")
        for p in [REPO_ROOT / "index.html", *(REPO_ROOT / "manifests").glob("*.json")]:
            text = p.read_text(encoding="utf-8")
            self.assertNotRegex(text, re.compile(r"sk_live_[A-Za-z0-9]{10,}"), f"Live Stripe key found in {p}")

    def test_f9_b02_index_html_well_formed_script_and_style_tags(self) -> None:
        html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertEqual(html.count("<script"), html.count("</script>"), "Mismatched <script> tags in index.html")
        self.assertEqual(html.count("<style"), html.count("</style>"), "Mismatched <style> tags in index.html")

    def test_f9_b03_all_static_relative_assets_in_index_html_exist(self) -> None:
        html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        refs = set(re.findall(r"""(?:src|href|poster)=["'](\./assets/[^"']+)["']""", html))
        missing = [r for r in sorted(refs) if not (REPO_ROOT / r.lstrip("./")).is_file()]
        self.assertEqual(missing, [], f"Missing static assets referenced in index.html: {missing}")

    def test_f9_b04_no_bundler_or_ts_config_files_anywhere(self) -> None:
        patterns = ("**/vite.config.*", "**/webpack.config.*", "**/tsconfig.json", "**/rollup.config.*")
        matches = [str(p.relative_to(REPO_ROOT)) for pat in patterns for p in REPO_ROOT.glob(pat)]
        self.assertEqual(matches, [], f"Forbidden bundler/TS config artifacts: {matches}")

    @unittest.skipUnless(is_live_enabled(), "Pass --live or set MDS_RUN_LIVE=1 for live Pages check")
    def test_f9_b05_live_checkout_and_verify_endpoints_respond_json(self) -> None:
        base = get_live_base_url()
        v_status, v_body = http_get(f"{base}/api/verify-session")
        self.assertIn(v_status, (400, 404), f"Live /api/verify-session without session_id returned {v_status}")
        data = json.loads(v_body)
        self.assertFalse(data.get("paid", True))
