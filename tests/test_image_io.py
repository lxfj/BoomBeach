import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from _debug.debug_gui import DebugMainWindow
from utils.adb_control import AdbController
from utils.image_io import read_image, write_image
from utils.image_match import _read_template, find_template


class ImagePathTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name) / "海岛奇兵"
        self.directory.mkdir()

    def test_screenshot_and_template_in_chinese_directory(self):
        screenshot = self.directory / "截图.png"
        template = self.directory / "模板" / "按钮.png"
        pixels = np.random.default_rng(13).integers(0, 256, (60, 80, 3), dtype=np.uint8)
        write_image(screenshot, pixels)
        self.assertTrue(DebugMainWindow._write_png(template, pixels[15:30, 23:46]))
        adb = AdbController(auto_connect=False)
        with patch.object(adb, "take_screenshot", return_value=screenshot):
            frame = adb.read_screenshot()
        np.testing.assert_array_equal(frame, pixels)
        self.assertEqual(find_template(frame, template).top_left, (23, 15))

    def test_transparent_template_retains_mask(self):
        path = self.directory / "透明.png"
        pixels = np.zeros((12, 14, 4), dtype=np.uint8)
        pixels[2:8, 4:11] = (1, 2, 3, 255)
        pixels[3, 6, 3] = 100
        write_image(path, pixels)
        image, mask = _read_template(path)
        np.testing.assert_array_equal(image, pixels[2:8, 4:11, :3])
        np.testing.assert_array_equal(mask, pixels[2:8, 4:11, 3])
        self.assertEqual(read_image(path).shape, (12, 14, 3))

    def test_empty_or_invalid_capture_reports_path(self):
        path = self.directory / "损坏.png"
        adb = AdbController(auto_connect=False)
        for data in (b"", b"invalid image"):
            with self.subTest(data=data), patch.object(adb, "take_screenshot", return_value=path):
                path.write_bytes(data)
                with self.assertRaisesRegex(RuntimeError, "损坏.png"):
                    adb.read_screenshot()

    def test_gui_reports_invalid_destination(self):
        invalid = self.directory / "非目录"
        invalid.write_bytes(b"file")
        self.assertFalse(DebugMainWindow._write_png(invalid / "截图.png", np.zeros((1, 1), np.uint8)))
