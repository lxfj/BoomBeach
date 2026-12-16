from pathlib import Path
import unittest

from utils.image_io import read_image
from utils.image_match import find_template


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


class RetryTemplateTests(unittest.TestCase):
    def test_detects_light_retry_button_on_disconnect_dialog(self):
        screenshot = read_image(FIXTURES_DIR / "retry_disconnect_base.png")

        match = find_template(screenshot, PROJECT_ROOT / "template" / "retry.png")

        self.assertIsNotNone(match)
        self.assertGreaterEqual(match.score, 0.85)
        self.assertEqual(match.top_left, (37, 146))
        self.assertEqual(match.center, (58, 159))

    def test_detects_light_retry_button_on_connection_error_dialog(self):
        screenshot = read_image(FIXTURES_DIR / "retry_error_loading.png")

        match = find_template(screenshot, PROJECT_ROOT / "template" / "retry.png")

        self.assertIsNotNone(match)
        self.assertGreaterEqual(match.score, 0.85)
        self.assertEqual(match.top_left, (37, 146))
        self.assertEqual(match.center, (58, 159))

    def test_legacy_retry_template_is_preserved_for_old_ui(self):
        self.assertTrue((PROJECT_ROOT / "template" / "retry_legacy.png").is_file())


if __name__ == "__main__":
    unittest.main()
