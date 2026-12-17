import os
import json
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from PyQt6.QtCore import QProcess
from PyQt6.QtWidgets import QApplication
from gui import MainWindow
from utils.gui_config import load_config, save_config


class GuiTests(unittest.TestCase):
    def test_level_recognition_does_not_save_settings_or_start_game(self):
        window = MainWindow()
        self.addCleanup(window.close)
        proc = Mock()
        proc.readAllStandardOutput.return_value = b"18\n"
        proc.readAllStandardError.return_value = b""
        with patch.object(window, "new_process", return_value=proc), patch.object(window, "save_settings") as save:
            window.detect_button.click()
            self.assertFalse(window.detect_button.isEnabled())
            self.assertIn("detect_level.py", proc.start.call_args.args[1][1])
            window.level_detected(0, QProcess.ExitStatus.NormalExit)
            save.assert_not_called()
        self.assertEqual(window.level.value(), 18)
        self.assertTrue(window.start_button.isEnabled())
        self.assertIsNone(window.process)

    def test_level_recognition_preserves_manual_input(self):
        for code, value, changed in [(2, b"", False), (0, b"51", False), (0, b"2", True)]:
            with self.subTest(code=code, value=value, changed=changed):
                window = MainWindow()
                self.addCleanup(window.close)
                window.level.setValue(9)
                proc = Mock()
                proc.readAllStandardOutput.return_value = value
                proc.readAllStandardError.return_value = b""
                with patch.object(window, "new_process", return_value=proc):
                    window.detect_level()
                    if changed:
                        window.level.setValue(8)
                    window.level_detected(code, QProcess.ExitStatus.NormalExit)
                self.assertEqual(window.level.value(), 8 if changed else 9)
                self.assertTrue(window.detect_button.isEnabled())
                self.assertTrue(window.start_button.isEnabled())

    def test_progress_footer_updates_without_log_noise(self):
        window = MainWindow()
        window.show_progress(json.dumps({"description": "第 11 关探索", "current": 4,
            "total": 16, "postfix": "确认 1/5 | 探测 12/100 | 最坏剩余 88 | 总运行 00:01:05"}))
        self.assertEqual(window.progress_bar.value(), 4)
        self.assertEqual(window.progress_bar.maximum(), 16)
        self.assertIn("已找到潜艇格", window.progress_bar.format())
        self.assertIn("最坏剩余 88", window.progress_details.text())
        self.assertEqual(window.logs.toPlainText(), "")
        window.show_progress(json.dumps({"description": "第 11 关逐格扫描", "current": 1,
            "total": 8, "postfix": "还需 7 次 | 总运行 00:01:08"}))
        self.assertIn("已扫描", window.progress_bar.format())
        window.close()

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_settings_loaded_and_idle(self):
        window = MainWindow()
        self.assertEqual(window.serial.text(), window.config["ADB_SERIAL"])
        self.assertFalse(window.start_button.isEnabled())
        with patch.object(window, "save_settings") as save_settings:
            window.start_run()
            save_settings.assert_not_called()
        window.level.setValue(1)
        self.assertTrue(window.start_button.isEnabled())
        window.level.setValue(0)
        self.assertFalse(window.start_button.isEnabled())
        window.close()

    def test_failed_launch_restores_controls(self):
        window = MainWindow()
        window.level.setValue(2)
        with patch.object(window, "save_settings", return_value=True), patch.object(QProcess, "start"):
            window.start_run()
        self.assertFalse(window.start_button.isEnabled())
        window.process_error(QProcess.ProcessError.FailedToStart)
        self.assertTrue(window.start_button.isEnabled())
        self.assertIsNone(window.process)
        window.close()

    def test_result_marker_updates_preview_path(self):
        window = MainWindow()
        self.addCleanup(window.close)
        window.process = Mock()
        window.process.isOpen.return_value = True
        window.process.readAllStandardOutput.return_value = b"@@BBMA_RESULT@@C:/results/hit_map_level_5.png\n"
        window.read_output()
        self.assertEqual(window.result_path, "C:/results/hit_map_level_5.png")
        window.process = None

    def test_save_config_preserves_other_expressions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.py"
            path.write_text("# comment\nVALUE = 'old'\nOTHER = 2 * 3\n", encoding="utf-8")
            save_config(path, {"VALUE": "new'quoted"})
            self.assertEqual(load_config(path)["VALUE"], "new'quoted")
            self.assertIn("OTHER = 2 * 3", path.read_text())
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                save_config(path, {"UNKNOWN": 1})
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
