import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np

from utils.diamond_hit import WIN_TEMPLATE, classify_diamond_hit, is_diamond_hit
from utils.image_io import read_image


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


class RealTileClassificationTests(unittest.TestCase):
    def test_grey_submarine_wreckage_is_hit(self):
        before = read_image(FIXTURES_DIR / "hit_cell_before.png")
        after = read_image(FIXTURES_DIR / "hit_cell_after.png")

        result = classify_diamond_hit(before, after, (75, 65))

        self.assertEqual(result.state, "hit")
        self.assertGreaterEqual(result.score, 0.85)
        self.assertGreater(result.edge_density, 0.2)

    def test_empty_water_with_small_glint_is_not_hit(self):
        before = read_image(FIXTURES_DIR / "glint_false_hit_before.png")
        after = read_image(FIXTURES_DIR / "glint_false_hit_after.png")

        result = classify_diamond_hit(before, after, (75, 65))

        self.assertEqual(result.state, "miss")
        self.assertFalse(is_diamond_hit(before, after, (75, 65)))

    def test_dimmed_preview_empty_water_in_bright_region_is_miss(self):
        before = read_image(FIXTURES_DIR / "dim_preview_empty_before.png")
        after = read_image(FIXTURES_DIR / "dim_preview_empty_after.png")

        result = classify_diamond_hit(before, after, (75, 65))

        self.assertEqual(result.state, "miss")
        self.assertLess(result.score, 0.3)

    def test_dimmed_preview_debris_is_still_hit(self):
        before = read_image(FIXTURES_DIR / "dim_preview_hit_before.png")
        after = read_image(FIXTURES_DIR / "dim_preview_hit_after.png")

        result = classify_diamond_hit(before, after, (75, 65))

        self.assertEqual(result.state, "hit")
        self.assertGreater(result.score, 0.85)

    def test_dark_empty_water_hole_is_miss(self):
        before = read_image(FIXTURES_DIR / "miss_cell_before.png")
        after = read_image(FIXTURES_DIR / "miss_cell_after.png")

        result = classify_diamond_hit(before, after, (75, 65))

        self.assertEqual(result.state, "miss")
        self.assertFalse(is_diamond_hit(before, after, (75, 65)))
        self.assertEqual(result.center_gray_ratio, 0.0)


class VictoryFrameTests(unittest.TestCase):
    def setUp(self):
        self.board = np.full((720, 1280, 3), (42, 40, 23), dtype=np.uint8)
        self.victory = self.board.copy()
        badge = read_image(WIN_TEMPLATE)
        h, w = badge.shape[:2]
        self.victory[249:249+h, 528:528+w] = badge
        self.center = (583, 327)

    def test_new_victory_badge_confirms_last_hit(self):
        result = classify_diamond_hit(self.board, self.victory, self.center)
        self.assertEqual(result.state, "hit")
        self.assertGreater(result.confidence, 0.99)
        self.assertTrue(is_diamond_hit(self.board, self.victory, self.center))

    def test_already_visible_badge_is_not_counted_twice(self):
        later = self.victory.copy()
        later[334:380, 500:750] = 220
        result = classify_diamond_hit(self.victory, later, self.center)
        self.assertEqual(result.state, "unknown")

    def test_missing_badge_template_keeps_normal_classification(self):
        with patch("utils.diamond_hit.WIN_TEMPLATE", WIN_TEMPLATE.with_name("missing.png")):
            result = classify_diamond_hit(self.board, self.board, self.center)
        self.assertEqual(result.state, "unknown")
