"""Tier 1: Feature Inventory E2E tests (>= 5 tests per feature for Features 1-9)."""

from __future__ import annotations

import os
import re
import subprocess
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


class TestTier1Features(unittest.TestCase):
    """45 requirement-driven feature tests (5 per feature across Features 1-9)."""

    # =========================================================================
    # Feature 1: Catalog & Release Sync (M1)
    # =========================================================================
    def test_f1_01_series_catalog_exists_and_valid_json(self) -> None:
        catalog_path = REPO_ROOT / "manifests" / "series_catalog.json"
        self.assertTrue(catalog_path.is_file(), f"Missing {catalog_path}")
        data = load_json(catalog_path)
        self.assertIsInstance(data, dict)
        self.assertIn("series_title", data)
        self.assertIsInstance(data.get("episodes"), list)

    def test_f1_02_series_catalog_has_all_10_episodes(self) -> None:
        data = load_json(REPO_ROOT / "manifests" / "series_catalog.json")
        episodes = [ep.get("episode") for ep in data.get("episodes", [])]
        expected = [f"ep{i:02d}" for i in range(1, 11)]
        self.assertEqual(
            episodes,
            expected,
            f"series_catalog.json must list all 10 episodes {expected}, got {episodes}",
        )

    def test_f1_03_series_catalog_free_gating_ep01_03_free_ep04_10_paid(self) -> None:
        data = load_json(REPO_ROOT / "manifests" / "series_catalog.json")
        by_id = {ep.get("episode"): ep for ep in data.get("episodes", [])}
        for i in range(1, 11):
            ep_id = f"ep{i:02d}"
            self.assertIn(ep_id, by_id, f"Missing {ep_id} in series_catalog.json")
            expected_free = i <= 3
            self.assertIs(
                by_id[ep_id].get("free"),
                expected_free,
                f"{ep_id} free flag must be {expected_free}",
            )

    def test_f1_04_series_catalog_release_urls_match_pattern(self) -> None:
        data = load_json(REPO_ROOT / "manifests" / "series_catalog.json")
        episodes = data.get("episodes", [])
        self.assertEqual(len(episodes), 10, "Expected 10 episodes in series_catalog.json")
        for ep in episodes:
            ep_id = ep.get("episode", "")
            expected_url = (
                f"https://github.com/ignatiusmw/micro-drama-studio/releases/download/"
                f"render-{ep_id}/{ep_id}_final.mp4"
            )
            self.assertEqual(
                ep.get("release_url"),
                expected_url,
                f"{ep_id} release_url mismatch",
            )

    def test_f1_05_all_episode_manifests_pass_agents_validation(self) -> None:
        all_errors: list[str] = []
        for i in range(1, 11):
            ep_path = REPO_ROOT / "manifests" / f"ep{i:02d}.json"
            self.assertTrue(ep_path.is_file(), f"Missing manifest {ep_path}")
            manifest = load_json(ep_path)
            all_errors.extend(validate_episode_manifest(manifest, label=ep_path.name))
        self.assertEqual(all_errors, [], f"Manifest validation errors: {all_errors}")

    # =========================================================================
    # Feature 2: Asset Sheet Generation (M1)
    # =========================================================================
    def test_f2_01_char_a_sheet_exists_and_valid_png(self) -> None:
        path = REPO_ROOT / "assets" / "char_a_sheet.png"
        self.assertTrue(path.is_file(), f"Missing character sheet {path}")
        info = parse_png_ihdr(path)
        self.assertGreater(info["width"], 0)
        self.assertGreater(info["height"], 0)

    def test_f2_02_char_b_sheet_exists_and_valid_png(self) -> None:
        path = REPO_ROOT / "assets" / "char_b_sheet.png"
        self.assertTrue(path.is_file(), f"Missing character sheet {path}")
        info = parse_png_ihdr(path)
        self.assertGreater(info["width"], 0)
        self.assertGreater(info["height"], 0)

    def test_f2_03_prop_1_sheet_exists_and_valid_png(self) -> None:
        path = REPO_ROOT / "assets" / "prop_1.png"
        self.assertTrue(path.is_file(), f"Missing prop sheet {path}")
        info = parse_png_ihdr(path)
        self.assertGreater(info["width"], 0)
        self.assertGreater(info["height"], 0)

    def test_f2_04_manifest_sheet_paths_resolve_on_disk(self) -> None:
        missing: list[str] = []
        for i in range(1, 11):
            manifest = load_json(REPO_ROOT / "manifests" / f"ep{i:02d}.json")
            for tag, asset in manifest.get("assets", {}).items():
                sheet_path = asset.get("sheet_path")
                if not sheet_path or not (REPO_ROOT / sheet_path).is_file():
                    missing.append(f"ep{i:02d}:{tag}->{sheet_path}")
        self.assertEqual(missing, [], f"Unresolved manifest sheet_path files: {missing}")

    def test_f2_05_continuity_keyframes_and_voice_stems_valid(self) -> None:
        for i in range(1, 11):
            kf = REPO_ROOT / "continuity" / f"ep{i:02d}_char_a_kf_001.png"
            voice = REPO_ROOT / "continuity" / f"ep{i:02d}_char_a_voice.mp4"
            self.assertTrue(kf.is_file(), f"Missing continuity keyframe {kf}")
            info = parse_png_ihdr(kf)
            self.assertGreater(info["width"], 0)
            self.assertTrue(voice.is_file(), f"Missing continuity voice stem {voice}")
            mp4 = parse_mp4_boxes(voice)
            self.assertTrue(mp4["has_ftyp"] and mp4["has_moov"], f"Invalid MP4 {voice}")

    # =========================================================================
    # Feature 3: UX Movie Generation (M1)
    # =========================================================================
    def test_f3_01_penthouse_loop_mp4_exists_and_valid(self) -> None:
        path = REPO_ROOT / "assets" / "penthouse_loop.mp4"
        self.assertTrue(path.is_file(), f"Missing UX movie {path}")
        mp4 = parse_mp4_boxes(path)
        self.assertTrue(mp4["has_ftyp"], f"{path} missing ftyp box")
        self.assertTrue(mp4["has_moov"], f"{path} missing moov box")

    def test_f3_02_ring_macro_loop_mp4_exists_and_valid(self) -> None:
        path = REPO_ROOT / "assets" / "ring_macro_loop.mp4"
        self.assertTrue(path.is_file(), f"Missing UX movie {path}")
        mp4 = parse_mp4_boxes(path)
        self.assertTrue(mp4["has_ftyp"], f"{path} missing ftyp box")
        self.assertTrue(mp4["has_moov"], f"{path} missing moov box")

    def test_f3_03_series_trailer_9x16_mp4_exists_and_valid(self) -> None:
        path = REPO_ROOT / "assets" / "series_trailer_9x16.mp4"
        self.assertTrue(path.is_file(), f"Missing UX trailer {path}")
        mp4 = parse_mp4_boxes(path)
        self.assertTrue(mp4["has_ftyp"], f"{path} missing ftyp box")
        self.assertTrue(mp4["has_moov"], f"{path} missing moov box")

    def test_f3_04_ux_movies_under_25_mib_cloudflare_limit(self) -> None:
        for name in ("penthouse_loop.mp4", "ring_macro_loop.mp4", "series_trailer_9x16.mp4"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing UX movie {path}")
            size = path.stat().st_size
            self.assertGreater(size, 0, f"{path} must not be empty")
            self.assertLess(
                size,
                MAX_CLOUDFLARE_FILE_BYTES,
                f"{path} ({size} bytes) exceeds Cloudflare Pages 25 MiB limit",
            )

    def test_f3_05_existing_backdrop_poster_images_present(self) -> None:
        for name in ("vault_penthouse_bg.jpg", "titanium_ring_macro.jpg"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing poster fallback {path}")
            self.assertGreater(path.stat().st_size, 1024, f"Poster {path} unexpectedly small")

    # =========================================================================
    # Feature 4: Stripe Checkout & Verification API (M2)
    # =========================================================================
    def test_f4_01_checkout_function_exists(self) -> None:
        path = REPO_ROOT / "functions" / "api" / "checkout.js"
        self.assertTrue(path.is_file(), f"Missing {path}")
        self.assertGreater(path.stat().st_size, 50)

    def test_f4_02_verify_session_function_exists(self) -> None:
        path = REPO_ROOT / "functions" / "api" / "verify-session.js"
        self.assertTrue(path.is_file(), f"Missing {path}")
        self.assertGreater(path.stat().st_size, 50)

    def test_f4_03_functions_zero_build_esm_no_npm_imports(self) -> None:
        import_re = re.compile(r"""^\s*import\s+.*?\s+from\s+['"]([^'"]+)['"]""", re.MULTILINE)
        for rel in ("functions/api/checkout.js", "functions/api/verify-session.js"):
            path = REPO_ROOT / rel
            self.assertTrue(path.is_file(), f"Missing {path}")
            src = path.read_text(encoding="utf-8")
            self.assertNotIn("require(", src, f"{rel} must not use CommonJS require()")
            self.assertNotIn("module.exports", src, f"{rel} must not use module.exports")
            for spec in import_re.findall(src):
                self.assertTrue(
                    spec.startswith(".") or spec.startswith("/") or spec.startswith("node:"),
                    f"{rel} has forbidden bare/npm import: {spec}",
                )

    def test_f4_04_functions_use_stripe_rest_api_and_secret_env(self) -> None:
        for rel in ("functions/api/checkout.js", "functions/api/verify-session.js"):
            path = REPO_ROOT / rel
            self.assertTrue(path.is_file(), f"Missing {path}")
            src = path.read_text(encoding="utf-8")
            self.assertIn("api.stripe.com/v1/checkout/sessions", src, f"{rel} must call Stripe Checkout Sessions API")
            self.assertIn("STRIPE_SECRET_KEY", src, f"{rel} must read env.STRIPE_SECRET_KEY")

    def test_f4_05_node_contract_suite_passes(self) -> None:
        proc = subprocess.run(
            ["node", "--test", str(REPO_ROOT / "tests" / "functions_contract.test.mjs")],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"node --test functions_contract.test.mjs failed (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}",
        )

    # =========================================================================
    # Feature 5: Frontend Video & Dynamic Manifests (M3)
    # =========================================================================
    def test_f5_01_episode_selector_present_and_lists_10_episodes(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                # Look for an episode selector (<select> or episode switcher buttons) covering ep01..ep10
                count = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#episode-select, select[data-role="episode-select"], select[name="episode"]');
                        if (sel) return sel.querySelectorAll('option').length;
                        const btns = document.querySelectorAll('[data-episode-select], .ep-select-btn');
                        return btns.length;
                    }"""
                )
                self.assertGreaterEqual(
                    count,
                    10,
                    f"Expected dynamic episode selector with >= 10 episodes in index.html, found {count}",
                )

    def test_f5_02_switching_episode_loads_manifest_dynamically(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                initial_sub = bs.page.locator("#episode-subtitle").inner_text()
                changed = bs.page.evaluate(
                    """async () => {
                        const sel = document.querySelector('#episode-select, select[data-role="episode-select"], select[name="episode"]');
                        if (!sel) return false;
                        sel.value = 'ep02';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                        return true;
                    }"""
                )
                self.assertTrue(changed, "No #episode-select found to switch from ep01 to ep02")
                bs.page.wait_for_timeout(400)
                updated_sub = bs.page.locator("#episode-subtitle").inner_text()
                self.assertNotEqual(
                    updated_sub,
                    initial_sub,
                    "Switching episode selector to ep02 did not update #episode-subtitle dynamically",
                )

    def test_f5_03_inline_9x16_video_player_present(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                has_player = bs.page.evaluate(
                    """() => {
                        const videos = [...document.querySelectorAll('video')].filter(
                            v => !v.classList.contains('backdrop-video') && !v.id.startsWith('bg-')
                        );
                        return videos.some(v => {
                            const srcAttr = v.getAttribute('src') || '';
                            const sourceEl = v.querySelector('source[src]');
                            const hasSrc = srcAttr.trim().length > 0 || (sourceEl && (sourceEl.getAttribute('src') || '').trim().length > 0);
                            return Boolean(v.controls && hasSrc);
                        });
                    }"""
                )
                self.assertTrue(
                    has_player,
                    "Expected an inline <video> episode/trailer player with controls and non-empty src/<source> in index.html",
                )

    def test_f5_04_backdrop_video_loops_with_poster_fallback(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                info = bs.page.evaluate(
                    """() => {
                        const videos = [...document.querySelectorAll('video')];
                        const bgVideos = videos.filter(v => v.loop && v.muted && Boolean(v.getAttribute('poster')));
                        const sources = bgVideos.map(v => {
                            const s = v.getAttribute('src') || '';
                            const childSources = [...v.querySelectorAll('source')].map(el => el.getAttribute('src') || '');
                            return [s, ...childSources].join(' ');
                        }).join(' ');
                        return {
                            count: bgVideos.length,
                            hasPenthouse: sources.includes('penthouse_loop.mp4'),
                            hasRing: sources.includes('ring_macro_loop.mp4'),
                        };
                    }"""
                )
                self.assertGreaterEqual(info["count"], 2, "Expected >= 2 muted+looping backdrop <video> elements with poster")
                self.assertTrue(info["hasPenthouse"], "Backdrop <video> must wire assets/penthouse_loop.mp4")
                self.assertTrue(info["hasRing"], "Backdrop <video> must wire assets/ring_macro_loop.mp4")

    def test_f5_05_no_console_or_page_errors_on_load(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                self.assertEqual(bs.page_errors, [], f"Uncaught page errors: {bs.page_errors}")
                self.assertEqual(bs.console_errors, [], f"Console errors: {bs.console_errors}")

    # =========================================================================
    # Feature 6: Frontend Stripe Integration (M3)
    # =========================================================================
    def test_f6_01_series_hub_renders_10_episode_cards(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.locator("#tab-series-hub").click()
                bs.page.wait_for_timeout(200)
                cards = bs.page.locator("#episodes-grid > *").count()
                self.assertEqual(cards, 10, f"Expected 10 episode cards in Series Hub, got {cards}")

    def test_f6_02_free_vs_locked_gating_visual_state(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.locator("#tab-series-hub").click()
                bs.page.wait_for_timeout(200)
                text_upper = bs.page.locator("#episodes-grid").inner_text().upper()
                self.assertRegex(text_upper, r"EP(?:ISODE\s*)?01")
                self.assertRegex(text_upper, r"EP(?:ISODE\s*)?04")
                self.assertIn("FREE", text_upper)
                self.assertTrue(
                    "LOCKED" in text_upper or "UNLOCK" in text_upper,
                    "Expected locked/unlock gating indicator on paid episodes ep04-ep10",
                )

    def test_f6_03_unlock_action_calls_api_checkout(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                checkout_reqs: list[str] = []

                def handle_checkout(route):
                    checkout_reqs.append(route.request.method)
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body='{"id":"cs_test_t1","url":"#checkout-redirected"}',
                    )

                bs.page.route("**/api/checkout", handle_checkout)
                bs.page.locator("#tab-series-hub").click()
                bs.page.locator("#stripe-unlock-link").click()
                bs.page.wait_for_timeout(400)
                self.assertIn(
                    "POST",
                    checkout_reqs,
                    "Clicking #stripe-unlock-link must send a POST request to /api/checkout",
                )

    def test_f6_04_session_id_query_verifies_via_api_verify_session(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                verify_reqs: list[tuple[str, str]] = []

                def handle_verify(route):
                    verify_reqs.append((route.request.method, route.request.url))
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body='{"paid":true,"status":"complete","payment_status":"paid","session_id":"cs_test_t1_ok"}',
                    )

                bs.page.route("**/api/verify-session*", handle_verify)
                bs.page.goto(f"{srv.base_url}/studio/index.html?session_id=cs_test_t1_ok", wait_until="load")
                bs.page.wait_for_timeout(400)
                self.assertTrue(
                    any(m == "GET" and "cs_test_t1_ok" in u for m, u in verify_reqs),
                    "Loading ?session_id= must call GET /api/verify-session",
                )
                self.assertEqual(
                    bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"),
                    "true",
                    "Verified /api/verify-session response must unlock full series",
                )

    def test_f6_05_reset_unlock_button_clears_unlocked_state(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.evaluate("() => localStorage.setItem('mds_series_unlocked_v1', 'true')")
                bs.page.reload(wait_until="load")
                bs.page.locator("#tab-series-hub").click()
                bs.page.locator("#reset-unlock-btn").click()
                val = bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')")
                self.assertNotEqual(val, "true", "#reset-unlock-btn must clear unlocked state")

    # =========================================================================
    # Feature 7: Animated Interactive Seasonal Adornments with Sound (M3)
    # =========================================================================
    def test_f7_01_seasonal_theme_selector_supports_all_5_modes(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                body_html = bs.page.content().lower()
                for mode in ("winter", "spring", "summer", "autumn"):
                    self.assertIn(mode, body_html, f"Missing seasonal mode '{mode}' in index.html")
                has_control = bs.page.evaluate(
                    """() => Boolean(
                        document.querySelector('[data-season], #season-select, .season-btn, [aria-label*="season" i]')
                    )"""
                )
                self.assertTrue(has_control, "Missing interactive seasonal theme selector control in DOM")

    def test_f7_02_seasonal_canvas_or_layer_renders_when_active(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                has_layer = bs.page.evaluate(
                    """() => Boolean(
                        document.querySelector('#seasonal-canvas, canvas.seasonal-canvas, [data-seasonal-layer]')
                    )"""
                )
                self.assertTrue(has_layer, "Missing seasonal adornment canvas/layer element in DOM")

    def test_f7_03_sound_toggle_control_present_and_interactive(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.evaluate(
                    """() => {
                        window.__audioCtxCreated = 0;
                        const OrigAC = window.AudioContext || window.webkitAudioContext;
                        if (OrigAC) {
                            const Wrapped = function(...args) {
                                window.__audioCtxCreated += 1;
                                return new OrigAC(...args);
                            };
                            Wrapped.prototype = OrigAC.prototype;
                            window.AudioContext = Wrapped;
                            window.webkitAudioContext = Wrapped;
                        }
                    }"""
                )
                toggle = bs.page.locator("#sound-toggle-btn, [data-sound-toggle], button[aria-label*='sound' i]")
                self.assertGreater(toggle.count(), 0, "Missing Sound On/Off toggle control in DOM")
                before = toggle.first.get_attribute("aria-pressed") or toggle.first.inner_text()
                toggle.first.click()
                bs.page.wait_for_timeout(150)
                after = toggle.first.get_attribute("aria-pressed") or toggle.first.inner_text()
                self.assertNotEqual(before, after, "Clicking sound toggle must update aria-pressed or button state")
                self.assertEqual(bs.page_errors, [], f"Sound toggle caused page errors: {bs.page_errors}")

    def test_f7_04_seasonal_off_mode_disables_adornment_layer(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                off_ok = bs.page.evaluate(
                    """() => {
                        const offBtn = document.querySelector('[data-season="off"], #season-select option[value="off"]');
                        if (!offBtn) return false;
                        if (offBtn.tagName === 'OPTION') {
                            offBtn.parentElement.value = 'off';
                            offBtn.parentElement.dispatchEvent(new Event('change', { bubbles: true }));
                        } else {
                            offBtn.click();
                        }
                        const layer = document.querySelector('#seasonal-canvas, canvas.seasonal-canvas, [data-seasonal-layer]');
                        if (!layer) return false;
                        const cs = getComputedStyle(layer);
                        const hiddenOrInactive = (
                            cs.display === 'none' ||
                            cs.opacity === '0' ||
                            layer.dataset.active === 'false' ||
                            layer.hidden
                        );
                        let canvasCleared = false;
                        if (layer.tagName === 'CANVAS' && layer.width > 0 && layer.height > 0) {
                            const ctx = layer.getContext('2d');
                            if (ctx) {
                                const px = ctx.getImageData(0, 0, Math.min(layer.width, 64), Math.min(layer.height, 64)).data;
                                canvasCleared = !px.some(v => v !== 0);
                            }
                        }
                        return hiddenOrInactive || (document.body.dataset.season === 'off' && canvasCleared);
                    }"""
                )
                self.assertTrue(off_ok, "Seasonal 'off' mode must exist and stop/clear the seasonal adornment layer")

    def test_f7_05_prefers_reduced_motion_respected(self) -> None:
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
                self.assertTrue(res["rm"], "Browser context must report prefers-reduced-motion: reduce")
                self.assertTrue(res["hasLayer"], "Seasonal adornment layer must exist in DOM")
                self.assertTrue(res["suppressed"], "Seasonal animations must be paused/suppressed under prefers-reduced-motion: reduce")

    # =========================================================================
    # Feature 8: Movie Generation Flow UX (M3)
    # =========================================================================
    def test_f8_01_studio_flow_tab_or_section_present(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                has_flow = bs.page.locator(
                    "#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow'), "
                    "#panel-studio-flow, #panel-movie-flow, [data-movie-flow]"
                ).count()
                self.assertGreater(has_flow, 0, "Missing 4-stage Studio/Movie Flow tab/panel in index.html")

    def test_f8_02_stage_1_story_arc_premise_input(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                inp = bs.page.locator("#flow-premise-input, [data-flow-stage='1'] input, [data-flow-stage='1'] textarea")
                self.assertGreater(inp.count(), 0, "Missing Stage 1 Story Arc premise input in Studio/Movie Flow")
                inp.first.fill("A rogue archivist uncovers a hidden ledger.")
                self.assertIn("archivist", inp.first.input_value())
                gen_btn = bs.page.locator("#flow-generate-arc-btn, [data-flow-action='generate-arc']")
                if gen_btn.count() > 0:
                    gen_btn.first.click()
                    stage1 = bs.page.locator("[data-flow-stage='1'], #flow-stage-1, .flow-stage-card:nth-of-type(1)").first
                    stage1_content = (stage1.inner_text() + " " + " ".join(
                        el.input_value() for el in stage1.locator("input, textarea").all()
                    )).lower()
                    self.assertIn("archivist", stage1_content)

    def test_f8_03_stage_2_asset_sheets_turnaround_prompts(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                stage2 = bs.page.locator("[data-flow-stage='2'], #flow-stage-2, .flow-stage-card:nth-of-type(2)")
                self.assertGreater(stage2.count(), 0, "Missing Stage 2 Asset Sheets step in Studio/Movie Flow")
                nav2 = bs.page.locator("[data-flow-step='2'], [data-go-stage='2']")
                if nav2.count() > 0:
                    nav2.first.click()
                text = stage2.first.inner_text().strip()
                self.assertGreater(len(text), 10, "Stage 2 Asset Sheets must render non-empty turnaround prompt content")

    def test_f8_04_stage_3_9x16_prompt_sequencer(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                stage3 = bs.page.locator("[data-flow-stage='3'], #flow-stage-3, .flow-stage-card:nth-of-type(3)")
                self.assertGreater(stage3.count(), 0, "Missing Stage 3 9:16 Prompt Sequencer step in Studio/Movie Flow")
                nav3 = bs.page.locator("[data-flow-step='3'], [data-go-stage='3']")
                if nav3.count() > 0:
                    nav3.first.click()
                text = stage3.first.inner_text().strip()
                self.assertIn("9:16", text, "Stage 3 Prompt Sequencer must reference 9:16 vertical framing")

    def test_f8_05_stage_4_render_export_preview_manifest_json(self) -> None:
        import json

        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(tab.count(), 0, "Studio/Movie Flow tab missing")
                tab.first.click()
                stage4 = bs.page.locator("[data-flow-stage='4'], #flow-stage-4, .flow-stage-card:nth-of-type(4)")
                self.assertGreater(stage4.count(), 0, "Missing Stage 4 Render/Export/Preview step")
                nav4 = bs.page.locator("[data-flow-step='4'], [data-go-stage='4']")
                if nav4.count() > 0:
                    nav4.first.click()
                preview_el = bs.page.locator("#flow-export-preview, [data-flow-export]")
                export_btn = bs.page.locator("#flow-export-btn")
                if preview_el.count() > 0:
                    parsed = json.loads(preview_el.first.inner_text())
                else:
                    self.assertGreater(export_btn.count(), 0, "Missing Stage 4 export button/preview")
                    with bs.page.expect_download() as dl_info:
                        export_btn.first.click()
                    dl_path = dl_info.value.path()
                    parsed = json.loads(Path(dl_path).read_text(encoding="utf-8"))
                self.assertEqual(parsed.get("aspect"), "9:16", "Stage 4 exported manifest JSON must have aspect '9:16'")

    # =========================================================================
    # Feature 9: Git Push, Cloudflare Pages Deploy & E2E Pass (M4)
    # =========================================================================
    def test_f9_01_zero_build_compliance_no_package_json_or_node_modules(self) -> None:
        forbidden = (
            "package.json",
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "node_modules",
            "vite.config.js",
            "vite.config.ts",
            "webpack.config.js",
        )
        found = [name for name in forbidden if (REPO_ROOT / name).exists()]
        self.assertEqual(found, [], f"Zero-build violation! Forbidden artifacts found: {found}")

    def test_f9_02_index_html_uses_relative_paths_only(self) -> None:
        html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("file://", html)
        self.assertNotIn("/home/antigravity", html)
        self.assertNotRegex(html, re.compile(r"""(?:src|href)\s*=\s*["']http://localhost"""))

    def test_f9_03_github_workflows_exist_and_reference_render(self) -> None:
        wf = REPO_ROOT / ".github" / "workflows" / "render-episode.yml"
        self.assertTrue(wf.is_file(), f"Missing {wf}")
        text = wf.read_text(encoding="utf-8")
        self.assertIn("extract_continuity", text)
        self.assertIn("assemble_final", text)

    def test_f9_04_repo_ready_for_cloudflare_pages_deploy(self) -> None:
        # All core static + serverless files must be present and < 25 MiB
        self.assertTrue((REPO_ROOT / "index.html").is_file())
        self.assertTrue((REPO_ROOT / "manifests" / "series_catalog.json").is_file())
        self.assertTrue((REPO_ROOT / "functions" / "api" / "checkout.js").is_file(), "M2 checkout.js missing for deploy")
        self.assertTrue(
            (REPO_ROOT / "functions" / "api" / "verify-session.js").is_file(),
            "M2 verify-session.js missing for deploy",
        )

    @unittest.skipUnless(is_live_enabled(), "Pass --live or set MDS_RUN_LIVE=1 for live Pages check")
    def test_f9_05_live_site_returns_200_and_serves_10_episode_catalog(self) -> None:
        base = get_live_base_url()
        status, body = http_get(f"{base}/")
        self.assertEqual(status, 200, f"Live site {base} returned {status}")
        self.assertIn("Micro-Drama", body)
        s_status, s_body = http_get(f"{base}/studio/")
        self.assertEqual(s_status, 200, f"Live studio {base}/studio/ returned {s_status}")
        self.assertIn("Micro-Drama Studio", s_body)
        c_status, c_body = http_get(f"{base}/manifests/series_catalog.json")
        self.assertEqual(c_status, 200, f"Live catalog returned {c_status}")
        import json

        cat = json.loads(c_body)
        self.assertEqual(len(cat.get("episodes", [])), 10, "Live series_catalog.json must have 10 episodes")

    def test_f9_06_storefront_and_studio_subdirectory_separation(self) -> None:
        self.assertTrue((REPO_ROOT / "studio" / "index.html").is_file(), "Missing studio/index.html")
        with LocalStaticServer(REPO_ROOT) as srv:
            # Verify Storefront at /
            with open_chrome_page(f"{srv.base_url}/index.html") as bs:
                self.assertGreater(bs.page.locator("#hero-spotlight .store-hero").count(), 0)
                self.assertGreater(bs.page.locator("#store-catalog-grid .movie-card").count(), 0)
                self.assertEqual(bs.page.locator("#tab-storyboard").count(), 0, "Storefront must not contain studio tabs")
                self.assertEqual(bs.page.locator("#tab-studio-flow").count(), 0, "Storefront must not contain studio flow")
                self.assertGreater(bs.page.locator('a[href="./studio/"]').count(), 0, "Storefront must link to ./studio/")
                self.assertEqual(bs.console_errors, [])
                self.assertEqual(bs.page_errors, [])

            # Verify Studio at /studio/
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                self.assertGreater(bs.page.locator("#tab-storyboard").count(), 0)
                self.assertGreater(bs.page.locator("#tab-studio-flow").count(), 0)
                self.assertEqual(bs.page.locator("#tab-storefront").count(), 0, "Studio must not contain storefront tab")
                self.assertGreater(bs.page.locator('a[href="../"]').count(), 0, "Studio must link back to ../")
                self.assertEqual(bs.console_errors, [])
                self.assertEqual(bs.page_errors, [])

    def test_f9_07_storefront_theater_and_three_tier_paywall(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/index.html") as bs:
                bs.page.locator("#hero-watch-btn").click()
                bs.page.wait_for_selector("#theater-dialog[open]")
                self.assertGreater(bs.page.locator("#theater-ep-rail .ep-chip").count(), 9)
                # Clicking locked EP04 reveals the 3-tier cliffhanger paywall
                bs.page.locator('#theater-ep-rail .ep-chip[data-ep="4"]').click()
                bs.page.wait_for_selector("#theater-paywall:not([hidden])")
                self.assertTrue(bs.page.locator("#tier-btn-episode").is_visible())
                self.assertTrue(bs.page.locator("#tier-btn-season").is_visible())
                self.assertTrue(bs.page.locator("#tier-btn-bundle").is_visible())
                self.assertEqual(bs.console_errors, [])
                self.assertEqual(bs.page_errors, [])

    def test_f9_08_render_episode_pipeline_integrity(self) -> None:
        render_py = (REPO_ROOT / ".github" / "scripts" / "render_episode.py").read_text(encoding="utf-8")
        self.assertNotIn("has_audio", render_py, "Stale undefined has_audio must not exist in render_episode.py")
        self.assertIn("adelay=", render_py, "render_episode.py must mix timed TTS clips via adelay")
        self.assertIn("scale=2160:3840", render_py, "render_episode.py must 2x-supersample before zoompan")
        proc = subprocess.run(
            ["python3", "-m", "py_compile", str(REPO_ROOT / ".github" / "scripts" / "render_episode.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

