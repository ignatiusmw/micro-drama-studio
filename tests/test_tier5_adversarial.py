"""Tier 5: Adversarial Security, Edge-Case & Invariant Hardening Tests."""

from __future__ import annotations

import copy
import json
import re
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tests.helpers import (
    CHROME_PATH,
    LocalStaticServer,
    get_live_base_url,
    get_repo_root,
    is_live_enabled,
    load_json,
    open_chrome_page,
    validate_episode_manifest,
)

REPO_ROOT = get_repo_root()


def _http_post_json(url: str, payload: dict, timeout: float = 12.0) -> tuple[int, dict[str, str], str]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "micro-drama-studio-e2e-t5/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, headers, exc.read().decode("utf-8", errors="replace")


def _http_get_with_headers(url: str, timeout: float = 12.0) -> tuple[int, dict[str, str], str]:
    req = urllib.request.Request(url, headers={"User-Agent": "micro-drama-studio-e2e-t5/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, headers, exc.read().decode("utf-8", errors="replace")


class Tier5AdversarialTests(unittest.TestCase):
    def test_t5_01_xss_injection_via_mocked_catalog_and_manifest(self) -> None:
        xss_img = '<img src=x onerror="window.__xss=1">'
        xss_script = '<script>window.__xss=2</script>'
        js_url = "javascript:alert(1)"

        catalog = load_json(REPO_ROOT / "manifests" / "series_catalog.json")
        catalog["episodes"][0]["title"] = xss_img
        catalog["episodes"][0]["logline"] = xss_script
        catalog["episodes"][0]["cliffhanger"] = xss_img
        catalog["episodes"][0]["youtube_url"] = js_url
        catalog["episodes"][0]["release_url"] = js_url

        ep01 = load_json(REPO_ROOT / "manifests" / "ep01.json")
        ep01["assets"]["@char_a"]["prompt"] = xss_img
        ep01["assets"]["@char_a"]["sheet_path"] = "../../etc/passwd"
        ep01["scenes"][0]["prompt"] = f"@char_a @prop_1 {xss_script}"
        ep01["scenes"][0]["dialogue_windows"][0]["line"] = xss_img

        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                dialogs: list[str] = []
                bs.page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
                bs.page.route(
                    "**/manifests/series_catalog.json",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(catalog),
                    ),
                )
                bs.page.route(
                    "**/manifests/ep01.json",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(ep01),
                    ),
                )
                bs.page.reload(wait_until="load")
                bs.page.wait_for_timeout(300)
                bs.page.locator("#tab-series-hub").click()
                bs.page.wait_for_timeout(150)

                self.assertIsNone(bs.page.evaluate("() => window.__xss ?? null"))
                self.assertEqual(dialogs, [])
                js_hrefs = bs.page.evaluate(
                    "() => [...document.querySelectorAll('a[href]')].filter(a => a.getAttribute('href').trim().toLowerCase().startsWith('javascript:')).length"
                )
                self.assertEqual(js_hrefs, 0, "javascript: hrefs must never be rendered")
                bad_imgs = bs.page.evaluate(
                    "() => [...document.querySelectorAll('img[src]')].filter(i => i.getAttribute('src').includes('..')).length"
                )
                self.assertEqual(bad_imgs, 0, "Path traversal img src must be sanitized")

    def test_t5_02_xss_injection_via_studio_flow_inputs(self) -> None:
        payload_svg = '<svg onload="window.__flowXss=1">'
        payload_attr = '"><img src=x onerror="window.__flowXss=2">'
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.locator("#tab-studio-flow").click()
                bs.page.locator("#flow-premise-input").fill(payload_svg)
                bs.page.locator("#flow-generate-arc-btn").click()
                bs.page.locator(".beat-title-in").first.fill(payload_attr)
                bs.page.locator(".flow-asset-prompt").first.fill(payload_svg)
                bs.page.locator(".sc-prompt-in").first.fill(f"9:16 @char_a {payload_attr}")
                bs.page.locator(".sc-add-dw-btn").first.click()
                bs.page.locator(".dw-line-in").first.fill(payload_svg)
                bs.page.locator("#flow-add-scene-btn").click()
                bs.page.wait_for_timeout(150)

                self.assertIsNone(bs.page.evaluate("() => window.__flowXss ?? null"))
                self.assertEqual(bs.page_errors, [])

    def test_t5_03_stripe_verify_session_failure_modes_and_url_cleanup(self) -> None:
        cases = [
            ("500_json", {"status": 500, "content_type": "application/json", "body": '{"paid":false,"error":"Server error"}'}),
            ("200_unpaid", {"status": 200, "content_type": "application/json", "body": '{"paid":false}'}),
            ("200_html", {"status": 200, "content_type": "text/html", "body": "<html>502 Upstream</html>"}),
            ("abort", None),
        ]
        with LocalStaticServer(REPO_ROOT) as srv:
            for name, spec in cases:
                with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                    def make_handler(s):
                        def _handler(route):
                            if s is None:
                                route.abort("failed")
                            else:
                                route.fulfill(**s)
                        return _handler

                    bs.page.route("**/api/verify-session*", make_handler(spec))
                    bs.page.goto(f"{srv.base_url}/studio/index.html?session_id=cs_test_fail_{name}", wait_until="load")
                    bs.page.wait_for_timeout(350)

                    self.assertNotEqual(
                        bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"),
                        "true",
                        f"Case {name} must not unlock series",
                    )
                    self.assertEqual(
                        bs.page.evaluate("() => window.location.search"),
                        "",
                        f"Case {name} must strip session_id from URL",
                    )
                    self.assertEqual(bs.page_errors, [], f"Case {name} produced pageerrors: {bs.page_errors}")

    def test_t5_04_stripe_reset_clears_verify_banner_and_relocks(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.route(
                    "**/api/verify-session*",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="application/json",
                        body='{"paid":true,"status":"complete","payment_status":"paid","session_id":"cs_test_ok123"}',
                    ),
                )
                bs.page.goto(f"{srv.base_url}/studio/index.html?session_id=cs_test_ok123", wait_until="load")
                bs.page.wait_for_timeout(350)
                bs.page.locator("#tab-series-hub").click()

                self.assertEqual(bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"), "true")
                self.assertFalse(bs.page.locator("#hub-verify-status").is_hidden())

                bs.page.locator("#reset-unlock-btn").click()
                bs.page.wait_for_timeout(150)

                self.assertIsNone(bs.page.evaluate("() => localStorage.getItem('mds_series_unlocked_v1')"))
                self.assertTrue(bs.page.locator("#hub-verify-status").is_hidden())
                self.assertEqual(bs.page.locator("#hub-verify-status").inner_text().strip(), "")
                self.assertFalse(bs.page.locator("#stripe-unlock-link").is_hidden())

    def test_t5_05_stripe_link_double_click_guard_and_domain_restriction(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                checkout_calls = 0

                def handle_checkout(route):
                    nonlocal checkout_calls
                    checkout_calls += 1
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps({"id": "cs_test_dbl", "url": f"{srv.base_url}/studio/index.html#ok"}),
                    )

                bs.page.route("**/api/checkout", handle_checkout)
                bs.page.locator("#tab-series-hub").click()

                # Rapid double click in same tick while checkout is in flight
                bs.page.evaluate(
                    "() => { const el = document.getElementById('stripe-unlock-link'); el.click(); el.click(); }"
                )
                bs.page.wait_for_timeout(400)
                self.assertEqual(checkout_calls, 1, "Double-clicking #stripe-unlock-link must only fire 1 checkout POST")

                # Custom Stripe link domain restriction
                bs.page.locator("details.stripe-config summary").click()
                for bad_link in ("https://evil.com/phish", "javascript:alert(1)"):
                    bs.page.locator("#stripe-link-input").fill(bad_link)
                    bs.page.locator("#save-stripe-link-btn").click()
                    saved = bs.page.evaluate("() => localStorage.getItem('mds_stripe_payment_link_v1')")
                    self.assertNotEqual(saved, bad_link, f"Non-Stripe domain {bad_link} must be rejected")

                valid_link = "https://buy.stripe.com/test_custom123"
                bs.page.locator("#stripe-link-input").fill(valid_link)
                bs.page.locator("#save-stripe-link-btn").click()
                self.assertEqual(
                    bs.page.evaluate("() => localStorage.getItem('mds_stripe_payment_link_v1')"),
                    valid_link,
                )
                self.assertEqual(bs.page_errors, [])

    def test_t5_06_webaudio_unavailable_and_throwing_audiocontext(self) -> None:
        from playwright.sync_api import sync_playwright

        with LocalStaticServer(REPO_ROOT) as srv:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=CHROME_PATH,
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage"],
                )
                try:
                    for mode in ("missing", "throwing"):
                        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
                        if mode == "missing":
                            ctx.add_init_script("delete window.AudioContext; delete window.webkitAudioContext;")
                        else:
                            ctx.add_init_script(
                                "window.AudioContext = function() { throw new DOMException('Blocked', 'NotAllowedError'); };"
                                "window.webkitAudioContext = window.AudioContext;"
                            )
                        page = ctx.new_page()
                        page_errors: list[str] = []
                        page.on("pageerror", lambda err: page_errors.append(str(err)))
                        page.goto(f"{srv.base_url}/studio/index.html", wait_until="load")
                        page.wait_for_timeout(200)

                        page.locator("#sound-toggle-btn").click()
                        page.locator("#season-select").select_option("summer")
                        page.locator("body").click()
                        page.wait_for_timeout(150)

                        self.assertEqual(page_errors, [], f"Mode {mode} raised pageerrors: {page_errors}")
                        self.assertEqual(page.locator("#sound-toggle-btn").get_attribute("aria-pressed"), "false")
                        self.assertTrue(page.locator("#ambient-toggle-btn").is_hidden())
                        ctx.close()
                finally:
                    browser.close()

    def test_t5_07_canvas_resize_fractional_dpr_and_hidden_timeline_click(self) -> None:
        from playwright.sync_api import sync_playwright

        with LocalStaticServer(REPO_ROOT) as srv:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=CHROME_PATH,
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage"],
                )
                try:
                    ctx = browser.new_context(
                        viewport={"width": 1280, "height": 900},
                        device_scale_factor=1.5,
                    )
                    ctx.add_init_script("localStorage.setItem('mds_season_theme_v1', 'invalid_season');")
                    page = ctx.new_page()
                    page_errors: list[str] = []
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.goto(f"{srv.base_url}/studio/index.html", wait_until="load")
                    page.wait_for_timeout(200)

                    sel_val = page.locator("#season-select").input_value()
                    self.assertIn(sel_val, ("winter", "spring", "summer", "autumn", "off"))

                    for w, h in ((391, 844), (800, 600), (1280, 900)):
                        page.set_viewport_size({"width": w, "height": h})
                        page.wait_for_timeout(100)

                    # Click hidden #timeline-canvas (width === 0) while on Series Hub tab
                    page.locator("#tab-series-hub").click()
                    page.evaluate(
                        "() => document.getElementById('timeline-canvas').dispatchEvent(new MouseEvent('click', {bubbles:true, clientX: 50}))"
                    )
                    clock_text = page.locator("#timeline-clock").inner_text()
                    self.assertNotIn("NaN", clock_text)
                    self.assertEqual(page_errors, [])
                    ctx.close()
                finally:
                    browser.close()

    def test_t5_08_flow_stage3_validation_bounds_and_unique_scene_ids(self) -> None:
        with LocalStaticServer(REPO_ROOT) as srv:
            with open_chrome_page(f"{srv.base_url}/studio/index.html") as bs:
                bs.page.locator("#tab-studio-flow").click()
                bs.page.wait_for_timeout(200)

                # (a) Undefined @tag blocks validation
                orig_prompt = bs.page.locator(".sc-prompt-in").first.input_value()
                bs.page.locator(".sc-prompt-in").first.fill("9:16 @char_a holds @ghost_prop")
                self.assertFalse(bs.page.locator("#flow-validation-banner").is_hidden())
                self.assertIn("Issue", bs.page.locator("#flow-validation-badge").inner_text())

                # Restore valid prompt
                bs.page.locator(".sc-prompt-in").first.fill(orig_prompt)
                self.assertTrue(bs.page.locator("#flow-validation-banner").is_hidden())

                # (b) Negative duration, whitespace prompt, out-of-bounds dialogue
                bs.page.locator(".sc-dur-in").first.fill("-5")
                self.assertFalse(bs.page.locator("#flow-validation-banner").is_hidden())
                bs.page.locator(".sc-dur-in").first.fill("8")
                self.assertTrue(bs.page.locator("#flow-validation-banner").is_hidden())

                bs.page.locator(".sc-prompt-in").first.fill("   ")
                self.assertFalse(bs.page.locator("#flow-validation-banner").is_hidden())
                bs.page.locator(".sc-prompt-in").first.fill(orig_prompt)

                bs.page.locator(".dw-end-in").first.fill("99")
                self.assertFalse(bs.page.locator("#flow-validation-banner").is_hidden())
                bs.page.locator(".dw-end-in").first.fill("3.5")
                self.assertTrue(bs.page.locator("#flow-validation-banner").is_hidden())

                # (c) Delete s01 then + Add Scene -> unique IDs [s02, s03]
                bs.page.locator(".sc-remove-btn").first.click()
                bs.page.locator("#flow-add-scene-btn").click()
                ids = bs.page.evaluate(
                    "() => [...document.querySelectorAll('#flow-scenes-editor .scene-id')].map(e => e.textContent.trim())"
                )
                self.assertEqual(len(ids), len(set(ids)), f"Duplicate scene IDs generated: {ids}")
                self.assertEqual(ids, ["s02", "s03"])

    def test_t5_09_manifest_catalog_title_alignment_and_strict_helper_validation(self) -> None:
        catalog = load_json(REPO_ROOT / "manifests" / "series_catalog.json")
        for ep_entry in catalog["episodes"]:
            ep = ep_entry["episode"]
            expected_url = f"https://github.com/ignatiusmw/micro-drama-studio/releases/download/render-{ep}/{ep}_final.mp4"
            self.assertEqual(ep_entry.get("release_url"), expected_url)

            ep_data = load_json(REPO_ROOT / "manifests" / f"{ep}.json")
            self.assertEqual(
                ep_data.get("episode_title"),
                ep_entry.get("title"),
                f"{ep}.json episode_title does not match series_catalog.json",
            )
            for key, asset in ep_data.get("assets", {}).items():
                sheet_path = asset.get("sheet_path", "")
                self.assertTrue(
                    (REPO_ROOT / sheet_path).is_file(),
                    f"{ep}.json asset {key} sheet_path missing on disk: {sheet_path}",
                )

        # Strict helper checks
        base = load_json(REPO_ROOT / "manifests" / "ep01.json")
        dup_id = copy.deepcopy(base)
        dup_id["scenes"][1]["id"] = dup_id["scenes"][0]["id"]
        self.assertTrue(any("duplicate" in e.lower() for e in validate_episode_manifest(dup_id)))

        zero_dw = copy.deepcopy(base)
        zero_dw["scenes"][0]["dialogue_windows"][0]["end_sec"] = zero_dw["scenes"][0]["dialogue_windows"][0]["start_sec"]
        self.assertTrue(validate_episode_manifest(zero_dw))

        non_num_dw = copy.deepcopy(base)
        non_num_dw["scenes"][0]["dialogue_windows"][0]["start_sec"] = "0"
        self.assertTrue(validate_episode_manifest(non_num_dw))

    @unittest.skipUnless(is_live_enabled(), "Live checks require --live / MDS_RUN_LIVE=1")
    def test_t5_10_live_adversarial_api_and_security_headers(self) -> None:
        base = get_live_base_url()

        st_chk, hdr_chk, _ = _http_post_json(f"{base}/api/checkout", {"episode": "ep99"})
        self.assertEqual(st_chk, 400, f"Expected 400 for invalid episode on live checkout, got {st_chk}")
        self.assertEqual(hdr_chk.get("cache-control"), "no-store")
        self.assertEqual(hdr_chk.get("access-control-allow-origin"), "*")

        st_short, hdr_short, _ = _http_get_with_headers(f"{base}/api/verify-session?session_id=cs_test_a")
        self.assertEqual(st_short, 400, f"Expected 400 for short session_id on live verify-session, got {st_short}")
        self.assertEqual(hdr_short.get("cache-control"), "no-store")
        self.assertEqual(hdr_short.get("access-control-allow-origin"), "*")

        st_dup, _, _ = _http_get_with_headers(
            f"{base}/api/verify-session?session_id=cs_test_valid123&session_id=cs_test_valid456"
        )
        self.assertEqual(st_dup, 400, f"Expected 400 for duplicate session_id on live verify-session, got {st_dup}")
