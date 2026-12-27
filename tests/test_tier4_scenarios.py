"""Tier 4: Real-World End-to-End User Scenarios via Headless Google Chrome."""

from __future__ import annotations

import json
import unittest

from tests.helpers import (
    LocalStaticServer,
    get_live_base_url,
    get_repo_root,
    is_live_enabled,
    open_chrome_page,
)

REPO_ROOT = get_repo_root()


class TestTier4Scenarios(unittest.TestCase):
    """5 full end-to-end user journeys in headless Google Chrome."""

    def test_s01_first_time_viewer_browses_storyboard_switches_episode_and_plays_free_video(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                # 1. Verify Storyboard loads ep01
                self.assertTrue(bs.page.locator("#series-title").is_visible())
                ep1_sub = bs.page.locator("#episode-subtitle").inner_text()

                # 2. Switch dynamically to ep02
                switched = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#episode-select, select[data-role="episode-select"]');
                        if (!sel) return false;
                        sel.value = 'ep02';
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                        return true;
                    }"""
                )
                self.assertTrue(switched, "Dynamic episode selector missing for viewer journey")
                bs.page.wait_for_timeout(400)
                self.assertNotEqual(bs.page.locator("#episode-subtitle").inner_text(), ep1_sub)

                # 3. Navigate to Series Hub and verify inline 9:16 video player exists
                bs.page.locator("#tab-series-hub").click()
                self.assertEqual(bs.page.locator("#episodes-grid > *").count(), 10)
                video_info = bs.page.evaluate(
                    """async () => {
                        const vids = [...document.querySelectorAll('video')].filter(
                            v => !v.classList.contains('backdrop-video') && !v.id.startsWith('bg-')
                        );
                        if (vids.length === 0) return { found: false };
                        const v = vids[0];
                        const srcAttr = v.getAttribute('src') || '';
                        const sourceEl = v.querySelector('source[src]');
                        const hasSrc = srcAttr.trim().length > 0 || (sourceEl && (sourceEl.getAttribute('src') || '').trim().length > 0);
                        try { await v.play(); } catch (_) {}
                        return {
                            found: true,
                            hasSrc,
                            errorNull: v.error === null,
                            readyState: v.readyState,
                            controls: v.controls,
                        };
                    }"""
                )
                self.assertTrue(video_info["found"], "Inline <video> player missing in viewer journey")
                self.assertTrue(video_info["hasSrc"], "Inline <video> player must have non-empty src/<source>")
                self.assertTrue(video_info["errorNull"], "Inline <video> player reported a media error")
                self.assertGreaterEqual(video_info["readyState"], 1, "Inline <video> player did not load metadata (readyState < 1)")
                self.assertEqual(bs.page_errors, [])
                self.assertEqual(bs.console_errors, [])

    def test_s02_viewer_forged_session_rejected_then_verified_unlock_and_reset(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            # 1. Forged session_id must NOT unlock
            with open_chrome_page(f"{srv.base_url}/studio/index.html?session_id=cs_forged_attacker") as bs:
                bs.page.wait_for_timeout(400)
                self.assertNotEqual(
                    bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"),
                    "true",
                    "Forged session_id must not unlock paid episodes",
                )

            # 2. Verified paid session_id from /api/verify-session unlocks, then reset locks again
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.route(
                    "**/api/verify-session**",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "paid": True,
                                "status": "complete",
                                "payment_status": "paid",
                                "session_id": "cs_test_verifiedok",
                            }
                        ),
                    ),
                )
                bs.page.goto(f"{srv.base_url}/studio/index.html?session_id=cs_test_verifiedok", wait_until="load")
                bs.page.wait_for_timeout(400)
                self.assertEqual(
                    bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"),
                    "true",
                    "Verified paid session_id must unlock full series",
                )
                bs.page.locator("#tab-series-hub").click()
                bs.page.locator("#reset-unlock-btn").click()
                self.assertNotEqual(
                    bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"),
                    "true",
                )

    def test_s03_creator_completes_4_stage_movie_generation_flow(self) -> None:
        from pathlib import Path

        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                flow_tab = bs.page.locator("#tab-studio-flow, #tab-movie-flow, [data-movie-flow-tab], [role='tab']:has-text('Flow')")
                self.assertGreater(flow_tab.count(), 0, "Studio/Movie Flow tab missing")
                flow_tab.first.click()

                premise = bs.page.locator("#flow-premise-input, [data-flow-stage='1'] input, [data-flow-stage='1'] textarea")
                self.assertGreater(premise.count(), 0, "Stage 1 premise input missing")
                premise.first.fill("A rogue archivist steals a quantum key inside a submerged vault.")

                gen_btn = bs.page.locator("#flow-generate-arc-btn, [data-flow-action='generate-arc']")
                self.assertGreater(gen_btn.count(), 0, "Stage 1 generate button missing")
                gen_btn.first.click()
                bs.page.wait_for_timeout(200)

                stage1_el = bs.page.locator("[data-flow-stage='1'], #flow-stage-1, .flow-stage-card:nth-of-type(1)").first
                stage1_content = (stage1_el.inner_text() + " " + " ".join(
                    el.input_value() for el in stage1_el.locator("input, textarea").all()
                )).lower()
                self.assertIn(
                    "archivist",
                    stage1_content,
                    "Entered Stage 1 premise must propagate into Stage 1 story arc",
                )

                for stage_num in (2, 3, 4):
                    nav = bs.page.locator(f"[data-flow-step='{stage_num}'], [data-go-stage='{stage_num}']")
                    if nav.count() > 0:
                        nav.first.click()
                        bs.page.wait_for_timeout(150)
                    stage_el = bs.page.locator(f"[data-flow-stage='{stage_num}'], #flow-stage-{stage_num}, .flow-stage-card:nth-of-type({stage_num})")
                    self.assertGreater(stage_el.count(), 0, f"Stage {stage_num} missing")
                    self.assertGreater(len(stage_el.first.inner_text().strip()), 0, f"Stage {stage_num} empty")

                preview_el = bs.page.locator("#flow-export-preview, [data-flow-export]")
                export_btn = bs.page.locator("#flow-export-btn")
                if preview_el.count() > 0:
                    export_text = preview_el.first.inner_text()
                else:
                    self.assertGreater(export_btn.count(), 0, "Stage 4 export button/preview missing")
                    with bs.page.expect_download() as dl_info:
                        export_btn.first.click()
                    export_text = Path(dl_info.value.path()).read_text(encoding="utf-8")

                parsed = json.loads(export_text)
                self.assertEqual(parsed.get("aspect"), "9:16", "Exported manifest JSON must specify 9:16 aspect")
                self.assertTrue(parsed.get("scenes"), "Exported manifest JSON must include scenes")
                self.assertTrue(parsed.get("assets"), "Exported manifest JSON must include assets")
                self.assertEqual(bs.page_errors, [])

    def test_s04_seasonal_adornments_sound_toggle_and_reduced_motion_journey(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                switched = bs.page.evaluate(
                    """() => {
                        const sel = document.querySelector('#season-select');
                        const winterBtn = document.querySelector('[data-season="winter"]');
                        const autumnBtn = document.querySelector('[data-season="autumn"]');
                        if (sel) {
                            sel.value = 'winter';
                            sel.dispatchEvent(new Event('change', { bubbles: true }));
                            sel.value = 'autumn';
                            sel.dispatchEvent(new Event('change', { bubbles: true }));
                            return true;
                        }
                        if (winterBtn && autumnBtn) {
                            winterBtn.click();
                            autumnBtn.click();
                            return true;
                        }
                        return false;
                    }"""
                )
                self.assertTrue(switched, "Seasonal controls for winter/autumn missing")
                layer_active = bs.page.evaluate(
                    """() => {
                        const layer = document.querySelector('#seasonal-canvas, canvas.seasonal-canvas, [data-seasonal-layer]');
                        if (!layer) return false;
                        const cs = getComputedStyle(layer);
                        return cs.display !== 'none' && layer.dataset.active !== 'false';
                    }"""
                )
                self.assertTrue(layer_active, "Seasonal adornment layer must be active after selecting autumn")

                sound_btn = bs.page.locator("#sound-toggle-btn, [data-sound-toggle]")
                self.assertGreater(sound_btn.count(), 0, "Sound toggle missing")
                before = sound_btn.first.get_attribute("aria-pressed") or sound_btn.first.inner_text()
                sound_btn.first.click()
                after = sound_btn.first.get_attribute("aria-pressed") or sound_btn.first.inner_text()
                self.assertNotEqual(before, after, "Sound toggle must change state on click")
                bs.page.mouse.click(300, 300)
                self.assertEqual(bs.page_errors, [])
                self.assertEqual(bs.console_errors, [])

            with open_chrome_page(f"{srv.base_url}/studio/index.html", reduced_motion=True) as bs:
                rm_ok = bs.page.evaluate(
                    """() => {
                        const rm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
                        const layer = document.querySelector('#seasonal-canvas, canvas.seasonal-canvas, [data-seasonal-layer]');
                        if (!layer) return false;
                        const cs = getComputedStyle(layer);
                        return rm && (
                            layer.dataset.reducedMotion === 'true' ||
                            layer.dataset.active === 'false' ||
                            cs.display === 'none' ||
                            cs.animationPlayState === 'paused' ||
                            cs.animationName === 'none'
                        );
                    }"""
                )
                self.assertTrue(rm_ok, "Reduced motion mode must suppress seasonal animations")
                self.assertEqual(bs.page_errors, [])
                self.assertEqual(bs.console_errors, [])

    def test_s05_mobile_9x16_viewport_and_optional_live_smoke(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            for path in ("/index.html", "/studio/index.html"):
                with open_chrome_page(f"{srv.base_url}{path}", viewport=(390, 844)) as bs:
                    overflow = bs.page.evaluate(
                        "() => document.documentElement.scrollWidth > window.innerWidth"
                    )
                    self.assertFalse(overflow, f"Mobile 9:16 viewport must not overflow horizontally on {path}")
                    self.assertEqual(bs.page_errors, [])

        if is_live_enabled():
            live_url = get_live_base_url().rstrip("/")
            with open_chrome_page(f"{live_url}/", viewport=(1280, 900)) as bs:
                self.assertIn("Micro-Drama", bs.page.title())
                self.assertEqual(bs.page_errors, [], f"Live storefront page errors: {bs.page_errors}")
                self.assertEqual(bs.console_errors, [], f"Live storefront console errors: {bs.console_errors}")
            with open_chrome_page(f"{live_url}/studio/", viewport=(1280, 900)) as bs:
                self.assertIn("Micro-Drama Studio", bs.page.title())
                self.assertEqual(bs.page_errors, [], f"Live studio page errors: {bs.page_errors}")
                self.assertEqual(bs.console_errors, [], f"Live studio console errors: {bs.console_errors}")
