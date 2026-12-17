import subprocess
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from config import BASE_DIR
from detect_level import capture_screen, detect_device_level, detect_level
from utils.image_io import read_image


class LevelDetectionTests(unittest.TestCase):
    def test_titles_in_reference_images(self):
        for level in range(1, 13):
            with self.subTest(level=level):
                frame = read_image(BASE_DIR / f"save_points/imgs/{level}.png")
                self.assertEqual(detect_level(frame), level)

    def test_uses_title_not_filename_or_grid_size(self):
        # 项目内的 13.png、50.png 都显示「14号海域」。
        for number in (13, 50):
            frame = read_image(BASE_DIR / f"save_points/imgs/{number}.png")
            self.assertEqual(detect_level(frame), 14)
        frame = read_image(BASE_DIR / "docs/images/hit_map_level_18.png")
        self.assertEqual(detect_level(frame), 18)

    def test_dimmed_and_scaled_frames(self):
        frame = read_image(BASE_DIR / "save_points/imgs/2.png")
        for size in [(960, 540), (1920, 1080)]:
            dim = cv2.resize(frame, size) // 3
            self.assertEqual(detect_level(dim), 2)

    def test_no_guess_on_missing_title_or_missing_tens_digit(self):
        self.assertIsNone(detect_level(np.zeros((720, 1280, 3), np.uint8)))
        self.assertIsNone(detect_level(read_image(BASE_DIR / "docs/images/home.png")))
        frame = read_image(BASE_DIR / "save_points/imgs/11.png")
        frame[15:60, 548:570] = 0
        self.assertIsNone(detect_level(frame))

    @patch("detect_level.subprocess.run")
    def test_capture_only_connects_and_reads_screen(self, run):
        payload = (BASE_DIR / "save_points/imgs/2.png").read_bytes()
        run.return_value = subprocess.CompletedProcess([], 0, payload, b"")
        serial = "127.0.0.1:5559"
        self.assertEqual(detect_level(capture_screen(serial)), 2)
        self.assertEqual([call.args[0][1:] for call in run.call_args_list], [
            ["connect", serial], ["-s", serial, "exec-out", "screencap", "-p"],
        ])
        self.assertTrue(all(call.kwargs["timeout"] > 0 for call in run.call_args_list))

    @patch("detect_level.subprocess.run")
    def test_device_error_is_not_a_number(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, b"", b"device offline")
        with self.assertRaisesRegex(RuntimeError, "无法获取截图"):
            capture_screen("emulator-5554")

    @patch("detect_level.sleep")
    @patch("detect_level.capture_screen")
    def test_animation_retries_once_without_reconnecting(self, capture, wait):
        hidden = np.zeros((720, 1280, 3), np.uint8)
        capture.side_effect = [hidden, read_image(BASE_DIR / "save_points/imgs/10.png")]
        self.assertEqual(detect_device_level("emulator-5554"), 10)
        wait.assert_called_once_with(0.5)
        capture.assert_called_with("emulator-5554", connect=False)
        self.assertEqual(capture.call_count, 2)

    @patch("detect_level.capture_screen")
    def test_clear_title_only_needs_one_capture(self, capture):
        capture.return_value = read_image(BASE_DIR / "save_points/imgs/5.png")
        self.assertEqual(detect_device_level("emulator-5554"), 5)
        capture.assert_called_once_with("emulator-5554")
