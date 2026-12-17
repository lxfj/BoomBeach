import io
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from gui_worker import check_device, run_worker


class DeviceCheckTests(unittest.TestCase):
    @patch("gui_worker.subprocess.run")
    def test_ready(self, run):
        run.side_effect = [subprocess.CompletedProcess([], 0, "connected", ""),
                           subprocess.CompletedProcess([], 0, "device\n", "")]
        with patch("config.ADB_SERIAL", "127.0.0.1:5555"):
            check_device()
        self.assertEqual(run.call_args.kwargs["timeout"], 15)

    @patch("gui_worker.subprocess.run", side_effect=FileNotFoundError)
    def test_missing_adb(self, run):
        with self.assertRaisesRegex(RuntimeError, "找不到 adb"):
            check_device()

    @patch("gui_worker.subprocess.run", side_effect=subprocess.TimeoutExpired("adb", 15))
    def test_timeout(self, run):
        with self.assertRaisesRegex(RuntimeError, "15 秒"):
            check_device()

    @patch("gui_worker.subprocess.run")
    def test_offline(self, run):
        run.return_value = subprocess.CompletedProcess([], 1, "", "device offline")
        with self.assertRaisesRegex(RuntimeError, "设备未就绪"):
            check_device()


class WorkerRunTests(unittest.TestCase):
    @patch("gui_worker.load_main")
    @patch("gui_worker.check_device")
    def test_worker_auto_detects_when_level_omitted(self, check_device_mock, load_main):
        fake = SimpleNamespace(run=Mock(return_value=Path("outputs") / "hit_map_level_3.png"))
        load_main.return_value = fake
        output = io.StringIO()
        with redirect_stdout(output):
            code = run_worker()
        self.assertEqual(code, 0)
        fake.run.assert_called_once_with()
        self.assertIn("@@BBMA_RESULT@@" + str(Path("outputs") / "hit_map_level_3.png"),
                      output.getvalue())

    @patch("gui_worker.load_main")
    @patch("gui_worker.check_device")
    def test_worker_passes_manual_level(self, check_device_mock, load_main):
        fake = SimpleNamespace(run=Mock(return_value=Path("outputs") / "hit_map_level_2.png"))
        load_main.return_value = fake
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run_worker(2), 0)
        fake.run.assert_called_once_with(2)
