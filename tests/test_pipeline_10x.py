"""Regression tests for 10x improvements across covers, video rendering, and weekly series."""

import importlib.util
import io
import json
import unittest
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parent.parent


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPipeline10x(unittest.TestCase):
    def test_all_series_continuity_and_optimized_covers(self):
        idx = json.loads((REPO / "manifests/series_index.json").read_text(encoding="utf-8"))
        series = idx.get("series", [])
        self.assertGreaterEqual(len(series), 21)

        total_poster_bytes = 0
        for entry in series:
            slug = entry["slug"]
            poster_rel = entry.get("poster_path", "")
            self.assertTrue(poster_rel.endswith(".webp"), f"{slug} poster should be .webp: {poster_rel}")
            poster = REPO / poster_rel
            self.assertTrue(poster.exists(), f"Missing poster for {slug}: {poster}")
            sz = poster.stat().st_size
            total_poster_bytes += sz
            self.assertLess(sz, 300 * 1024, f"Poster {poster_rel} too large: {sz} bytes")

            ep_dir = REPO / entry["base_path"]
            ep_files = sorted(ep_dir.glob("ep*.json"))
            self.assertEqual(len(ep_files), 10, f"{slug} should have 10 episodes")
            titles = {
                json.loads(f.read_text(encoding="utf-8")).get("series_title")
                for f in ep_files
            }
            self.assertEqual(len(titles), 1, f"{slug} has mixed series_title: {titles}")

        self.assertLess(total_poster_bytes, 4 * 1024 * 1024, "Total poster payload should be < 4 MB")

    def test_render_episode_multivoice_and_camera_choreography(self):
        re_mod = _load_module("render_episode", REPO / ".github/scripts/render_episode.py")
        self.assertNotEqual(
            re_mod.VOICE_MAP["@char_a"]["groq"],
            re_mod.VOICE_MAP["@char_b"]["groq"],
        )
        filters = {re_mod._camera_filter(i, 240) for i in range(4)}
        self.assertEqual(len(filters), 4, "Expected 4 distinct camera choreography filters")
        self.assertEqual(re_mod.slugify("Quantum Breach"), "quantum-breach")

    def test_generate_cover_webp_conversion(self):
        gc_mod = _load_module("generate_cover", REPO / ".github/scripts/generate_cover.py")
        buf = io.BytesIO()
        Image.new("RGB", (400, 700), (20, 40, 80)).save(buf, format="PNG")
        webp = gc_mod._to_webp_bytes(buf.getvalue())
        self.assertTrue(webp.startswith(b"RIFF"))
        self.assertIn(b"WEBP", webp[:16])


if __name__ == "__main__":
    unittest.main()
