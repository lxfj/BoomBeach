import unittest
from unittest.mock import patch

import numpy as np

from utils.diamond_hit import WIN_TEMPLATE, classify_diamond_hit, is_diamond_hit
from utils.image_io import read_image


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
