import unittest
from unittest.mock import patch

import cv2
import numpy as np

from utils.diamond_centers import (
    detect_diamond_centers,
    estimate_grid_angles,
    make_white_mask,
    quad_geometry_score,
)


class DiamondCentersTests(unittest.TestCase):
    def test_hough_line_shapes(self):
        image = np.zeros((120, 160, 3), dtype=np.uint8)
        lines = np.array([[0, 0, 50, 50], [0, 50, 50, 0]] * 3, dtype=np.int32)
        for result in (lines, lines[:, None, :]):
            with self.subTest(shape=result.shape), patch.object(cv2, "HoughLinesP", return_value=result):
                self.assertEqual(estimate_grid_angles(image, image[:, :, 0]), (45.0, -45.0))

    def test_dark_grid_without_white_border(self):
        image = np.zeros((480, 640, 3), dtype=np.uint8)
        quad = np.array([[320, 120], [480, 230], [320, 340], [160, 230]], dtype=np.int32)
        cv2.polylines(image, [quad], True, (80, 80, 80), 3)
        self.assertFalse(make_white_mask(image, "strict").any())
        result = detect_diamond_centers(image, 3)
        self.assertEqual(len(result.points), 9)
        np.testing.assert_allclose(result.points[4], (320, 230), atol=4)
        np.testing.assert_allclose(result.global_quad, quad, atol=6)

    def test_reject_skewed_component(self):
        quad = np.array([[320, 120], [480, 230], [240, 340], [160, 230]], dtype=np.float32)
        self.assertIsNone(quad_geometry_score(quad, (480, 640)))

    def test_empty_image_has_no_grid(self):
        with self.assertRaisesRegex(RuntimeError, "没有找到稳定"):
            detect_diamond_centers(np.zeros((240, 320, 3), dtype=np.uint8), 3)
