"""Tier 3: Cross-Feature Pairwise Combination Tests (>= 12 tests)."""

from __future__ import annotations

import json
import unittest

from tests.helpers import (
    MAX_CLOUDFLARE_FILE_BYTES,
    LocalStaticServer,
    get_repo_root,
    load_json,
    open_chrome_page,
    parse_mp4_boxes,
)

REPO_ROOT = get_repo_root()


class TestTier3Pairwise(unittest.TestCase):
    """12 cross-feature pairwise tests verifying real integration between features."""

    def test_p01_f1_f5_catalog_drives_frontend_episode_selector(self) -> None:
        cat = load_json(REPO_ROOT / "manifests" / "series_catalog.json")
        cat_eps = [ep.get("episode") for ep in cat.get("episodes", [])]
        self.assertEqual(len(cat_eps), 10, "Catalog must have 10 episodes first")
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                dom_eps = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#episode-select, select[data-role="episode-select"], select[name="episode"]');
                        if (!sel) return [];
                        return [...sel.querySelectorAll('option')].map(o => o.value);
                    }"""
                )
                self.assertEqual(dom_eps, cat_eps, "Frontend episode selector must match series_catalog.json")

    def test_p02_f1_f2_manifest_assets_render_without_broken_images(self) -> None:
        for name in ("char_a_sheet.png", "char_b_sheet.png", "prop_1.png"):
            self.assertTrue((REPO_ROOT / "assets" / name).is_file(), f"Missing assets/{name}")
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                info = bs.page.evaluate(
                    """() => {
                        const imgs = [...document.querySelectorAll('#assets-grid img')];
                        const broken = imgs
                            .filter(img => !img.complete || img.naturalWidth === 0)
                            .map(img => img.getAttribute('src'));
                        return { count: imgs.length, broken };
                    }"""
                )
                self.assertGreaterEqual(info["count"], 3, f"Expected >= 3 <img> elements in #assets-grid, got {info['count']}")
                self.assertEqual(info["broken"], [], f"Broken asset images in #assets-grid: {info['broken']}")

    def test_p03_f3_f5_ux_mp4_loops_exist_under_25mib_and_wired_to_backdrops(self) -> None:
        for name in ("penthouse_loop.mp4", "ring_macro_loop.mp4"):
            path = REPO_ROOT / "assets" / name
            self.assertTrue(path.is_file(), f"Missing assets/{name}")
            info = parse_mp4_boxes(path)
            self.assertTrue(info["has_ftyp"] and info["has_moov"] and info["has_mdat"])
            self.assertLess(info["size_bytes"], MAX_CLOUDFLARE_FILE_BYTES)
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bg = bs.page.evaluate(
                    """() => {
                        const vids = [...document.querySelectorAll('video')].filter(
                            v => v.loop && v.muted && v.playsInline
                        );
                        const srcs = vids.map(v => [
                            v.getAttribute('src') || '',
                            ...[...v.querySelectorAll('source')].map(s => s.getAttribute('src') || '')
                        ].join(' ')).join(' ');
                        const errs = vids.filter(v => v.error !== null).map(v => v.id || v.src);
                        return {
                            count: vids.length,
                            hasPenthouse: srcs.includes('penthouse_loop.mp4'),
                            hasRing: srcs.includes('ring_macro_loop.mp4'),
                            errs,
                        };
                    }"""
                )
                self.assertGreaterEqual(bg["count"], 2, "Expected >= 2 loop+muted+playsinline backdrop <video> elements")
                self.assertTrue(bg["hasPenthouse"], "penthouse_loop.mp4 must be wired to a backdrop <video>")
                self.assertTrue(bg["hasRing"], "ring_macro_loop.mp4 must be wired to a backdrop <video>")
                self.assertEqual(bg["errs"], [], f"Backdrop <video> media errors: {bg['errs']}")

    def test_p04_f4_f6_checkout_api_contract_matches_frontend_client(self) -> None:
        checkout_js = REPO_ROOT / "functions" / "api" / "checkout.js"
        self.assertTrue(checkout_js.is_file(), f"Missing {checkout_js}")
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                reqs: list[str] = []

                def on_checkout(route):
                    reqs.append(route.request.method)
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body='{"id":"cs_test_p04","url":"#checkout-ok"}',
                    )

                bs.page.route("**/api/checkout", on_checkout)
                bs.page.locator("#tab-series-hub").click()
                bs.page.locator("#stripe-unlock-link").click()
                bs.page.wait_for_timeout(400)
                self.assertIn("POST", reqs, "Frontend unlock action must POST to /api/checkout")
                self.assertEqual(bs.page_errors, [])

    def test_p05_f4_f6_verify_session_api_contract_matches_frontend_client(self) -> None:
        verify_js = REPO_ROOT / "functions" / "api" / "verify-session.js"
        self.assertTrue(verify_js.is_file(), f"Missing {verify_js}")
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                reqs: list[tuple[str, str]] = []

                def on_verify(route):
                    reqs.append((route.request.method, route.request.url))
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body='{"paid":true,"status":"complete","payment_status":"paid","session_id":"cs_test_p05_ok"}',
                    )

                bs.page.route("**/api/verify-session*", on_verify)
                bs.page.goto(f"{srv.base_url}/studio/index.html?session_id=cs_test_p05_ok", wait_until="load")
                bs.page.wait_for_timeout(400)
                self.assertTrue(
                    any(m == "GET" and "cs_test_p05_ok" in u for m, u in reqs),
                    "Frontend must GET /api/verify-session?session_id=...",
                )
                self.assertEqual(
                    bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"),
                    "true",
                )

    def test_p06_f5_f6_free_episodes_playable_while_paid_episodes_gated(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.locator("#tab-series-hub").click()
                cards = bs.page.locator("#episodes-grid > *")
                self.assertEqual(cards.count(), 10)
                ep1_text = cards.nth(0).inner_text().upper()
                ep4_text = cards.nth(3).inner_text().upper()
                self.assertIn("FREE", ep1_text)
                self.assertTrue("LOCKED" in ep4_text or "UNLOCK" in ep4_text)

    def test_p07_f5_f7_episode_switch_with_active_season_no_errors(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                initial_sub = bs.page.locator("#episode-subtitle").inner_text()
                season_ok = bs.page.evaluate(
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
                self.assertTrue(season_ok, "Seasonal selector missing")
                sel_ok = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#episode-select, select[data-role="episode-select"]');
                        if (!sel) return false;
                        sel.value = 'ep03';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                        return true;
                    }"""
                )
                self.assertTrue(sel_ok, "Episode selector missing")
                bs.page.wait_for_timeout(400)
                updated_sub = bs.page.locator("#episode-subtitle").inner_text()
                self.assertNotEqual(updated_sub, initial_sub, "Switching to ep03 must update #episode-subtitle DOM")
                self.assertEqual(bs.page_errors, [])
                self.assertEqual(bs.console_errors, [])

    def test_p08_f6_f7_toggling_sound_in_series_hub_preserves_unlock_state(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.evaluate("() => localStorage.setItem('mds_series_unlocked_v1', 'true')")
                bs.page.reload(wait_until="load")
                bs.page.locator("#tab-series-hub").click()
                toggle = bs.page.locator("#sound-toggle-btn, [data-sound-toggle]")
                self.assertGreater(toggle.count(), 0, "Sound toggle missing")
                toggle.first.click()
                val = bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')")
                self.assertEqual(val, "true")

    def test_p09_f5_f8_switching_between_storyboard_and_movie_flow_preserves_state(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                switched = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#episode-select, select[data-role="episode-select"]');
                        if (!sel) return false;
                        sel.value = 'ep02';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                        return true;
                    }"""
                )
                self.assertTrue(switched, "Episode selector missing")
                bs.page.wait_for_timeout(300)
                flow_tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(flow_tab.count(), 0, "Studio/Movie Flow tab missing")
                flow_tab.first.click()
                inp = bs.page.locator("#flow-premise-input, [data-flow-stage='1'] input, [data-flow-stage='1'] textarea")
                self.assertGreater(inp.count(), 0, "Stage 1 premise input missing")
                inp.first.fill("Preserved premise text")
                bs.page.locator("#tab-storyboard").click()
                self.assertTrue(bs.page.locator("#panel-storyboard").is_visible())
                ep_val = bs.page.evaluate(
                    "() => document.querySelector('#episode-select, select[data-role=\"episode-select\"]')?.value"
                )
                self.assertEqual(ep_val, "ep02", "Selected episode ep02 must be preserved after tab switch")
                flow_tab.first.click()
                self.assertEqual(inp.first.input_value(), "Preserved premise text", "Movie Flow premise must be preserved")
                self.assertEqual(bs.page_errors, [])

    def test_p10_f2_f8_movie_flow_stage2_references_nano_banana_turnaround(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                flow_tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(flow_tab.count(), 0, "Studio/Movie Flow tab missing")
                flow_tab.first.click()
                stage2 = bs.page.locator("[data-flow-stage='2'], #flow-stage-2, .flow-stage-card:nth-of-type(2)").first
                stage2_text = (stage2.inner_text() + " " + " ".join(
                    el.input_value() for el in stage2.locator("input, textarea").all()
                )).lower()
                self.assertTrue(
                    "turnaround" in stage2_text or "nano banana" in stage2_text or "char_a" in stage2_text,
                    "Stage 2 must align with Nano Banana asset sheet conventions",
                )

    def test_p11_f1_f9_all_repo_files_under_cloudflare_25mib_limit(self) -> None:
        oversized = []
        for p in REPO_ROOT.rglob("*"):
            if ".git" in p.parts or ".wrangler" in p.parts:
                continue
            if p.is_file() and p.stat().st_size >= MAX_CLOUDFLARE_FILE_BYTES:
                oversized.append((str(p.relative_to(REPO_ROOT)), p.stat().st_size))
        self.assertEqual(oversized, [], f"Files >= 25 MiB break Cloudflare Pages deploy: {oversized}")

    def test_p12_f7_f8_movie_flow_usable_with_reduced_motion_enabled(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html", reduced_motion=True) as bs:
                flow_tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(flow_tab.count(), 0, "Studio/Movie Flow tab missing")
                flow_tab.first.click()
                self.assertEqual(bs.page_errors, [])
