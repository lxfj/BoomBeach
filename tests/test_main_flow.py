import importlib
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import call, patch

import cv2
import numpy as np

from config import BASE_DIR, TEMPLATE_DIR
from utils.image_io import read_image


class FakeAdb:
    instances = []

    def __init__(self, *args, **kwargs):
        self.calls = []
        self.screens = []
        self.weak_network_enabled = False
        self.reject_network_enabled = False
        FakeAdb.instances.append(self)

    def delay(self, seconds):
        self.calls.append(("delay", seconds))
        return self

    def close_app(self, package_name):
        self.calls.append(("close_app", package_name))

    def open_app(self, package_name):
        self.calls.append(("open_app", package_name))
        return self

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def read_screenshot(self, output_path=None):
        self.calls.append(("read_screenshot", output_path))
        return self.screens.pop(0) if self.screens else object()

    def swipe(self, start_x, start_y, end_x, end_y):
        self.calls.append(("swipe", start_x, start_y, end_x, end_y))
        return self

    def enable_weak_network(self, package_name):
        self.calls.append(("enable_weak_network", package_name))
        self.weak_network_enabled = True

    def disable_weak_network(self, package_name):
        self.calls.append(("disable_weak_network", package_name))
        self.weak_network_enabled = False

    def enable_reject_network(self, package_name):
        self.calls.append(("enable_reject_network", package_name))
        self.reject_network_enabled = True

    def disable_reject_network(self, package_name):
        self.calls.append(("disable_reject_network", package_name))
        self.reject_network_enabled = False

    def is_weak_network_enabled(self, package_name):
        self.calls.append(("is_weak_network_enabled", package_name))
        return self.weak_network_enabled

    def is_reject_network_enabled(self, package_name):
        self.calls.append(("is_reject_network_enabled", package_name))
        return self.reject_network_enabled

    def ensure_root_shell(self):
        self.calls.append(("ensure_root_shell",))


class DummyMatch:
    def __init__(self, center, template_path=None):
        self.center = center
        self.template_path = template_path


class MainFlowTest(unittest.TestCase):
    def setUp(self):
        FakeAdb.instances.clear()
        self.utils = importlib.import_module("utils")
        self.original_adb_controller = self.utils.AdbController
        self.utils.AdbController = FakeAdb
        sys.modules.pop("main", None)
        self.main = importlib.import_module("main")
        self.adb = self.main.adb

    def tearDown(self):
        sys.modules.pop("main", None)
        self.utils.AdbController = self.original_adb_controller
        FakeAdb.instances.clear()

    def level_screen(self, level):
        return read_image(BASE_DIR / f"save_points/imgs/{level}.png")

    def victory_screen(self, level):
        frame = self.level_screen(level) // 3
        badge = read_image(TEMPLATE_DIR / "win.png")
        h, w = badge.shape[:2]
        frame[249:249 + h, 528:528 + w] = badge
        return frame

    def test_auto_flow_detects_explores_clicks_and_advances_to_next_level(self):
        level2 = self.level_screen(2)
        victory2 = self.victory_screen(2)
        level3 = self.level_screen(3)
        victory3 = self.victory_screen(3)
        # 起始画面、点击后胜利确认、胜利画面取继续点、点击继续后的下一关、下一关胜利确认。
        self.adb.screens = [level2, victory2, victory2, level3, victory3]
        package_name = self.main.GAME_PACKAGE_NAME
        explored = []
        saved = []

        def handle(level, hit_map, run_started_at=None):
            explored.append(level)
            return level2, object()

        def save(base, quad, hit_map, path):
            saved.append(path)

        with (
            TemporaryDirectory() as tmp,
            patch.object(self.main, "OUTPUT_DIR", Path(tmp)),
            patch.object(self.main, "MAX_LEVEL", 3),
            patch.object(self.main, "handle_game_level", side_effect=handle),
            patch.object(self.main, "save_hit_map_image", side_effect=save),
            patch.object(
                self.main.auto_click,
                "run_task",
                side_effect=["2 号海域胜利，已停止点击。", "3 号海域胜利，已停止点击。"],
            ) as run_task,
            patch.object(self.main, "sleep") as wait,
        ):
            result = self.main.main(None)

        wait.assert_any_call(self.main.NEXT_LEVEL_SETTLE_SECONDS)
        wait.assert_any_call(self.main.AUTO_CLICK_SETTLE_SECONDS)
        self.assertEqual(explored, [2, 3])
        self.assertEqual([path.name for path in saved], ["hit_map_level_2.png", "hit_map_level_3.png"])
        self.assertEqual(result, Path(tmp) / "hit_map_level_3.png")
        self.assertEqual(run_task.call_count, 2)
        for call in run_task.call_args_list:
            self.assertEqual(call.kwargs["execute"], True)
            self.assertTrue(callable(call.kwargs["log"]))
        self.assertEqual(self.adb.calls.count(("click", 640, 540)), 1)
        self.assertEqual(self.adb.calls.count(("enable_weak_network", package_name)), 2)
        # 启动清残留 + 两次探索后恢复普通网络（第二次恢复依赖开启弱网时重置清理标记）。
        self.assertEqual(self.adb.calls.count(("disable_weak_network", package_name)), 3)
        first_enable = self.adb.calls.index(("enable_weak_network", package_name))
        first_disable = self.adb.calls.index(("disable_weak_network", package_name), first_enable)
        next_enable = self.adb.calls.index(("enable_weak_network", package_name), first_disable)
        self.assertLess(first_enable, first_disable)
        self.assertLess(first_disable, self.adb.calls.index(("click", 640, 540)))
        self.assertLess(self.adb.calls.index(("click", 640, 540)), next_enable)

    def test_home_screen_enters_activity_then_detects_level(self):
        self.adb.screens = [np.zeros((720, 1280, 3), np.uint8), self.level_screen(2)]

        def enter():
            self.main.enable_weak_network()

        with (
            patch.object(self.main, "find_template", return_value=DummyMatch((10, 20))),
            patch.object(self.main, "enter_activity", side_effect=enter) as enter_activity,
            patch.object(self.main, "sleep"),
        ):
            level = self.main.resolve_start_level(None)

        self.assertEqual(level, 2)
        enter_activity.assert_called_once_with()
        self.assertIn(("enable_weak_network", self.main.GAME_PACKAGE_NAME), self.adb.calls)

    def test_explicit_level_mismatch_stops_before_touching_network_or_exploring(self):
        self.adb.screens = [self.level_screen(7)]
        with self.assertRaisesRegex(RuntimeError, "当前画面显示 7 号海域.*指定 2 号海域"):
            self.main.resolve_start_level(2)
        self.assertFalse(any(call[0].startswith("enable_") for call in self.adb.calls))

    def test_title_detection_failure_in_run_restores_network_and_reports_error(self):
        zeros = np.zeros((720, 1280, 3), np.uint8)
        self.adb.screens = [zeros, zeros, zeros]

        def enter():
            self.main.enable_weak_network()

        with (
            patch.object(self.main, "register_exit_cleanup") as register,
            patch.object(self.main, "find_template", return_value=DummyMatch((10, 20))),
            patch.object(self.main, "enter_activity", side_effect=enter),
            patch.object(self.main, "sleep") as wait,
        ):
            with self.assertRaisesRegex(RuntimeError, "未识别到顶部“X号海域”标题"):
                self.main.run(None)

        register.assert_called_once_with()
        wait.assert_called_once_with(self.main.TITLE_DETECT_RETRY_SECONDS)
        self.assertFalse(self.adb.weak_network_enabled)
        self.assertFalse(self.adb.reject_network_enabled)
        self.assertIn(("ensure_root_shell",), self.adb.calls)

    def test_next_level_requires_expected_title(self):
        self.adb.screens = [self.victory_screen(2), self.level_screen(5)]
        with self.assertRaisesRegex(RuntimeError, "识别到 5 号海域.*预期 3 号海域"):
            self.main.advance_to_next_level(2, timeout=5)
        self.assertIn(("click", 640, 540), self.adb.calls)

    def test_next_level_timeout_is_explicit(self):
        self.adb.screens = [self.victory_screen(2), self.level_screen(2)]
        with self.assertRaisesRegex(RuntimeError, "未识别到 3 号海域"):
            self.main.advance_to_next_level(2, timeout=0)

    def test_max_level_stops_after_victory_without_clicking_continue(self):
        level2 = self.level_screen(2)
        self.adb.screens = [level2, self.victory_screen(2)]
        with (
            TemporaryDirectory() as tmp,
            patch.object(self.main, "OUTPUT_DIR", Path(tmp)),
            patch.object(self.main, "MAX_LEVEL", 2),
            patch.object(self.main, "handle_game_level", return_value=(level2, object())),
            patch.object(self.main, "save_hit_map_image"),
            patch.object(
                self.main.auto_click,
                "run_task",
                return_value="2 号海域胜利，已停止点击。",
            ) as run_task,
            patch.object(self.main, "sleep"),
        ):
            result = self.main.main(None)

        self.assertEqual(result, Path(tmp) / "hit_map_level_2.png")
        run_task.assert_called_once()
        self.assertNotIn(("click", 640, 540), self.adb.calls)

    def test_single_level_mode_stops_after_victory(self):
        level2 = self.level_screen(2)
        self.adb.screens = [level2, self.victory_screen(2)]
        with (
            TemporaryDirectory() as tmp,
            patch.object(self.main, "OUTPUT_DIR", Path(tmp)),
            patch.object(self.main, "handle_game_level", return_value=(level2, object())),
            patch.object(self.main, "save_hit_map_image"),
            patch.object(
                self.main.auto_click,
                "run_task",
                return_value="2 号海域胜利，已停止点击。",
            ),
            patch.object(self.main, "sleep"),
        ):
            result = self.main.main(None, auto_next=False)

        self.assertEqual(result, Path(tmp) / "hit_map_level_2.png")
        self.assertNotIn(("click", 640, 540), self.adb.calls)

    def test_main_resumes_exploration_when_auto_click_finds_empty_target(self):
        level2 = self.level_screen(2)
        self.adb.screens = [level2]
        miss = self.main.auto_click.MissedTargetError(2, 0, 3, 3)
        with (
            TemporaryDirectory() as tmp,
            patch.object(self.main, "OUTPUT_DIR", Path(tmp)),
            patch.object(self.main, "explore_current_level", return_value=Path(tmp) / "hit_map_level_2.png") as explore,
            patch.object(self.main, "correct_miss_and_resume_exploration", return_value=Path(tmp) / "hit_map_level_2.png") as resume,
            patch.object(self.main, "auto_click_current_level", side_effect=[miss, "2 号海域胜利"]) as click,
            patch.object(self.main, "restore_network_before_auto_click") as restore,
            patch.object(self.main, "sleep"),
        ):
            result = self.main.main(None, auto_next=False)

        self.assertEqual(result, Path(tmp) / "hit_map_level_2.png")
        explore.assert_called_once()
        resume.assert_called_once_with(2, miss)
        self.assertEqual(click.call_count, 2)
        self.assertEqual(restore.call_count, 2)

    def test_confirmed_hit_map_excludes_extra_false_positive_cell(self):
        strategy = self.main.SubmarineStrategy(7, [2, 3, 3, 4])
        results = [
            (24, True), (17, False), (23, True), (25, True), (22, False), (26, True), (10, False),
            (38, True), (39, True), (37, False), (40, True), (2, False), (4, True), (5, True),
            (3, True), (8, True), (1, False), (7, False), (36, False), (28, False), (42, True), (43, True),
        ]
        for index, hit in results:
            strategy.report_result((index // 7, index % 7), hit)

        self.assertTrue(strategy.done)
        hit_map = self.main._confirmed_hit_map(7, strategy)
        self.assertEqual(sum(map(sum, hit_map)), 12)
        self.assertEqual(hit_map[1][1], 0)
        self.assertEqual(hit_map[0][3:6], [1, 1, 1])
        self.assertEqual(hit_map[3][2:6], [1, 1, 1, 1])
        self.assertEqual(hit_map[5][3:6], [1, 1, 1])
        self.assertEqual(hit_map[6][0:2], [1, 1])

    def test_resume_exploration_after_missed_target_updates_map(self):
        self.main._explore_shots = {(0, 2): True, (0, 3): True, (2, 3): True, (3, 3): True}
        miss = self.main.auto_click.MissedTargetError(2, 0, 3, 3)
        level2 = self.level_screen(2)
        centers = self.main._probe_closed_centers(level2)
        points = [(int(round(x)), int(round(y))) for x, y in centers]

        def fake_probe(level, hit_map, cell, point, index):
            hit_map[cell[0]][cell[1]] = 1
            return True

        with (
            TemporaryDirectory() as tmp,
            patch.object(self.main, "OUTPUT_DIR", Path(tmp)),
            patch.object(self.adb, "read_screenshot", return_value=level2),
            patch.object(self.main, "get_click_points", return_value=(points, object())),
            patch.object(self.main, "capture_settled_probe_board", return_value=(level2, centers)),
            patch.object(self.main, "save_hit_map_image") as save,
            patch.object(self.main, "_probe_cell", side_effect=fake_probe) as probe,
        ):
            out = self.main.correct_miss_and_resume_exploration(2, miss)

        self.assertEqual(out, Path(tmp) / "hit_map_level_2.png")
        probe.assert_called_once()
        self.assertIn(probe.call_args.args[2], [(0, 1), (1, 2)])
        saved_map = save.call_args.args[2]
        self.assertEqual(saved_map[0][3], 0)
        self.assertEqual(sum(map(sum, saved_map)), 4)
        self.assertFalse(self.main._explore_shots[(0, 3)])

    def test_auto_click_without_victory_screen_raises(self):
        self.adb.screens = [self.level_screen(2)]
        with patch.object(
            self.main.auto_click,
            "run_task",
            return_value="没有可点击的红格。",
        ):
            with self.assertRaisesRegex(RuntimeError, "未识别到胜利画面.*没有可点击的红格"):
                self.main.auto_click_current_level(2, victory_timeout=0)

    def test_auto_click_waits_for_delayed_victory_animation(self):
        self.adb.screens = [self.level_screen(2), self.victory_screen(2)]
        with (
            patch.object(self.main.auto_click, "run_task", return_value="2 号海域已确认 3 次命中。"),
            patch.object(self.main, "sleep") as wait,
        ):
            result = self.main.auto_click_current_level(2, victory_timeout=5)
        self.assertEqual(result, "2 号海域已确认 3 次命中。")
        wait.assert_called_once_with(self.main.VICTORY_POLL_SECONDS)

    def test_start_on_victory_screen_advances_to_next_level(self):
        victory2 = self.victory_screen(2)
        self.adb.screens = [victory2, victory2, self.level_screen(3)]
        with patch.object(self.main, "sleep") as wait:
            level = self.main.resolve_start_level(None)
        wait.assert_any_call(self.main.NEXT_LEVEL_SETTLE_SECONDS)
        self.assertEqual(level, 3)
        self.assertIn(("click", 640, 540), self.adb.calls)
        self.assertTrue(self.adb.weak_network_enabled)

    def test_restore_network_refuses_when_probe_request_may_be_pending(self):
        transaction = self.main.ProbeTransaction(level=1, cell=(0, 0), index=0)
        transaction.advance(self.main.ProbePhase.REQUEST_PENDING)
        self.main._active_probe = transaction
        self.adb.weak_network_enabled = True
        with self.assertRaisesRegex(self.main.ProbeProtocolError, "待发送探测请求"):
            self.main.restore_network_before_auto_click()
        self.assertTrue(self.adb.weak_network_enabled)
        self.assertNotIn(("disable_weak_network", self.main.GAME_PACKAGE_NAME), self.adb.calls)

    def test_root_failure_stops_before_registering_or_running_cleanup(self):
        with (
            patch.object(self.adb, "ensure_root_shell", side_effect=RuntimeError("root unavailable")),
            patch.object(self.main, "register_exit_cleanup") as register_cleanup,
            self.assertRaisesRegex(RuntimeError, "root unavailable"),
        ):
            self.main.run(1)
        register_cleanup.assert_not_called()
        self.assertEqual(self.adb.calls, [])

    def test_manual_recovery_offer_cancel_keeps_network_rules_untouched(self):
        self.adb.weak_network_enabled = True
        self.adb.reject_network_enabled = True

        result = self.main.offer_manual_network_recovery(lambda: False)

        self.assertFalse(result)
        self.assertTrue(self.adb.weak_network_enabled)
        self.assertTrue(self.adb.reject_network_enabled)
        self.assertEqual(self.adb.calls, [])

    def test_manual_recovery_offer_clears_rules_without_clicking_game(self):
        package_name = self.main.GAME_PACKAGE_NAME
        self.adb.weak_network_enabled = True
        self.adb.reject_network_enabled = True

        result = self.main.offer_manual_network_recovery(lambda: True)

        self.assertTrue(result)
        self.assertFalse(self.adb.weak_network_enabled)
        self.assertFalse(self.adb.reject_network_enabled)
        self.assertNotIn("click", [call[0] for call in self.adb.calls])
        disable_reject = self.adb.calls.index(("disable_reject_network", package_name))
        disable_drop = self.adb.calls.index(("disable_weak_network", package_name))
        self.assertLess(disable_reject, disable_drop)

    def test_manual_recovery_offer_reports_failure_when_drop_remains(self):
        self.adb.weak_network_enabled = True

        def leave_drop_enabled(package_name):
            self.adb.calls.append(("disable_weak_network", package_name))

        self.adb.disable_weak_network = leave_drop_enabled
        result = self.main.offer_manual_network_recovery(lambda: True)

        self.assertFalse(result)
        self.assertTrue(self.adb.weak_network_enabled)

    def test_enter_activity_recovers_after_activity_button_missing(self):
        self.main.SONAR_ENTRY_USE_IMAGE = False
        waits = iter(
            [
                None,
                DummyMatch((10, 20), self.main.LOGIN_TEMPLATE),
                DummyMatch((30, 40)),
                DummyMatch((50, 60)),
            ]
        )

        with patch.object(
            self.main,
            "wait_until_occur",
            side_effect=lambda *args, **kwargs: next(waits),
        ):
            self.main.enter_activity(max_retries=2)

        package_name = self.main.GAME_PACKAGE_NAME
        self.assertEqual(self.adb.calls.count(("close_app", package_name)), 1)
        self.assertEqual(self.adb.calls.count(("open_app", package_name)), 1)
        self.assertIn(("click", 10, 20), self.adb.calls)
        self.assertIn(("click", 30, 40), self.adb.calls)
        self.assertIn(("click", 1205, 644), self.adb.calls)
        self.assertEqual(self.adb.calls.count(("enable_weak_network", package_name)), 1)
        self.assertEqual(
            [
                call
                for call in self.adb.calls
                if call[0] == "swipe"
            ],
            [
                ("swipe", 1000, 660, 1000, 180),
                ("swipe", 1000, 660, 1000, 180),
            ],
        )

    def test_image_entry_searches_both_directions_and_uses_offset(self):
        self.main.ACTIVITY_SCROLL_MAX_SWIPES = 1
        self.main.SONAR_ENTRY_CLICK_OFFSET = (10, 20)
        with patch.object(self.adb, "read_screenshot", return_value=SimpleNamespace(shape=(720, 1280, 3))), patch.object(
            self.main, "find_template", side_effect=[None, None, DummyMatch((1100, 400))]
        ):
            self.assertTrue(self.main.click_sonar_entry())
        self.assertEqual(
            [call for call in self.adb.calls if call[0] == "swipe"],
            [("swipe", 1000, 660, 1000, 510), ("swipe", 1000, 510, 1000, 660)],
        )
        self.assertIn(("click", 1110, 420), self.adb.calls)

    def test_visible_image_entry_does_not_scroll(self):
        with patch.object(self.adb, "read_screenshot", return_value=SimpleNamespace(shape=(720, 1280, 3))), patch.object(
            self.main, "find_template", return_value=DummyMatch((1100, 400))
        ):
            self.assertTrue(self.main.click_sonar_entry())
        self.assertFalse(any(call[0] == "swipe" for call in self.adb.calls))

    def test_hidden_button_scrolls_then_clicks_new_position(self):
        with patch.object(self.adb, "read_screenshot", return_value=SimpleNamespace(shape=(720, 1280, 3))), patch.object(
            self.main, "find_template", side_effect=[DummyMatch((1100, 620)), DummyMatch((1100, 560))]
        ):
            self.assertTrue(self.main.click_sonar_entry())
        self.assertIn(("swipe", 1000, 660, 1000, 600), self.adb.calls)
        self.assertIn(("click", 1210, 655), self.adb.calls)
        self.assertNotIn(("click", 1210, 715), self.adb.calls)

    def test_image_lost_after_alignment_never_clicks_stale_position(self):
        self.main.ACTIVITY_SCROLL_MAX_SWIPES = 0
        with patch.object(self.adb, "read_screenshot", return_value=SimpleNamespace(shape=(720, 1280, 3))), patch.object(
            self.main, "find_template", side_effect=[DummyMatch((1100, 620)), None]
        ):
            self.assertFalse(self.main.click_sonar_entry())
        self.assertFalse(any(call[0] == "click" for call in self.adb.calls))

    def test_missing_image_during_reentry_preserves_pending_request(self):
        with patch.object(self.main, "wait_until_occur", return_value=DummyMatch((30, 40))), patch.object(
            self.main, "click_sonar_entry", return_value=False
        ):
            with self.assertRaises(self.main.ProbeProtocolError):
                self.main.enter_activity(re_enter=True)
        self.assertNotIn(("disable_weak_network", self.main.GAME_PACKAGE_NAME), self.adb.calls)
        self.assertNotIn(("click", *self.main.ACTIVITY_DETAIL_POINT), self.adb.calls)

    def test_image_search_is_bounded_and_does_not_click_on_failure(self):
        self.main.ACTIVITY_SCROLL_MAX_SWIPES = 1
        with patch.object(self.main, "find_template", return_value=None) as match:
            self.assertFalse(self.main.click_sonar_entry())
        self.assertEqual(match.call_count, 4)
        self.assertEqual(sum(call[0] == "swipe" for call in self.adb.calls), 3)
        self.assertFalse(any(call[0] == "click" for call in self.adb.calls))

    def test_enter_activity_stops_after_max_retries(self):
        with patch.object(self.main, "wait_until_occur", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "最大重试次数 2"):
                self.main.enter_activity(max_retries=2)

        package_name = self.main.GAME_PACKAGE_NAME
        self.assertEqual(self.adb.calls.count(("close_app", package_name)), 2)
        self.assertEqual(self.adb.calls.count(("open_app", package_name)), 2)

    def test_re_enter_skips_first_enter_only_actions(self):
        self.main.SONAR_ENTRY_USE_IMAGE = False
        waits = iter(
            [
                DummyMatch((30, 40)),
                DummyMatch((50, 60)),
            ]
        )

        with patch.object(
            self.main,
            "wait_until_occur",
            side_effect=lambda *args, **kwargs: next(waits),
        ):
            self.main.enter_activity(re_enter=True, max_retries=1)

        package_name = self.main.GAME_PACKAGE_NAME
        self.assertNotIn(("enable_weak_network", package_name), self.adb.calls)
        self.assertFalse(any(call[0] == "swipe" for call in self.adb.calls))
        self.assertIn(("click", 30, 40), self.adb.calls)
        self.assertIn(("click", 1205, 644), self.adb.calls)

    def test_re_enter_failure_does_not_use_normal_restart_recovery(self):
        with patch.object(self.main, "wait_until_occur", return_value=None):
            with self.assertRaisesRegex(
                self.main.ProbeProtocolError,
                "第二次进入活动",
            ):
                self.main.enter_activity(re_enter=True, max_retries=1)

        package_name = self.main.GAME_PACKAGE_NAME
        self.assertNotIn(("close_app", package_name), self.adb.calls)
        self.assertNotIn(("open_app", package_name), self.adb.calls)
        self.assertNotIn(("disable_weak_network", package_name), self.adb.calls)

    def test_cleanup_keeps_drop_when_probe_request_may_be_pending(self):
        transaction = self.main.ProbeTransaction(level=1, cell=(0, 0), index=0)
        transaction.advance(self.main.ProbePhase.REQUEST_PENDING)
        self.main._active_probe = transaction

        self.main.cleanup_weak_network("测试清理")

        package_name = self.main.GAME_PACKAGE_NAME
        self.assertNotIn(("disable_weak_network", package_name), self.adb.calls)
        self.assertFalse(self.main._weak_network_cleanup_done)

    def test_wait_until_occur_checks_all_retry_templates(self):
        templates = self.main.RETRY_TEMPLATES
        with (
            patch.object(self.adb, "read_screenshot", return_value=object()),
            patch.object(
                self.main,
                "find_template",
                side_effect=[None, DummyMatch((50, 60))],
            ) as match,
        ):
            result = self.main.wait_until_occur(templates, timeout=5)

        self.assertEqual(result.center, (50, 60))
        self.assertEqual(
            [call.args[1] for call in match.call_args_list],
            list(templates),
        )

    def _opened_level3_screen(self):
        screen = self.level_screen(3).copy()
        centers = self.main._probe_closed_centers(screen)
        opened_x, opened_y = (int(round(v)) for v in centers[0])
        # 真实翻开的格子只替换自身菱形；矩形遮罩会同时擦掉相邻格共用的白边。
        cv2.fillConvexPoly(
            screen,
            np.int32([
                [opened_x, opened_y - 28],
                [opened_x + 41, opened_y],
                [opened_x, opened_y + 28],
                [opened_x - 41, opened_y],
            ]),
            (36, 30, 25),
        )
        return screen, centers, (opened_x, opened_y)

    def test_probe_capture_waits_for_two_consecutive_stable_frames(self):
        level3 = self.level_screen(3)
        self.adb.screens = [object(), level3, level3]

        with patch.object(self.main, "sleep") as wait:
            image, centers = self.main.capture_settled_probe_board(3)

        self.assertIs(image, level3)
        self.assertEqual(len(centers), 25)
        self.assertEqual(wait.call_args_list, [call(self.main.PROBE_BOARD_SETTLE_POLL_SECONDS)] * 2)

    def test_probe_capture_accepts_partially_opened_board_as_baseline(self):
        opened, _, _ = self._opened_level3_screen()
        self.adb.screens = [opened, opened]

        with patch.object(self.main, "sleep"):
            image, centers = self.main.capture_settled_probe_board(3)

        self.assertIs(image, opened)
        self.assertEqual(len(centers), 24)

    def test_probe_capture_requires_clicked_cell_to_be_open(self):
        opened, original_centers, opened_point = self._opened_level3_screen()
        other = max(original_centers, key=lambda p: np.linalg.norm(p - opened_point))
        other_point = (int(round(other[0])), int(round(other[1])))

        self.adb.screens = [opened, opened]
        with patch.object(self.main, "sleep") as wait:
            image, centers = self.main.capture_settled_probe_board(
                3, expected_closed=24, clicked_point=opened_point
            )
        self.assertIs(image, opened)
        self.assertEqual(len(centers), 24)
        self.assertEqual(wait.call_count, 1)

        self.adb.screens = [opened]
        with (
            patch.object(self.main, "sleep") as wait,
            patch.object(self.main, "monotonic", side_effect=[0.0, 1.0]),
        ):
            image, _ = self.main.capture_settled_probe_board(
                3, expected_closed=24, clicked_point=other_point, timeout=0.5
            )
        self.assertIs(image, opened)
        wait.assert_not_called()

    def test_closed_centers_stable_tolerates_single_spurious_contour(self):
        grid = np.float32([[100 + 40 * (i % 5), 100 + 30 * (i // 5)] for i in range(20)])
        spurious = np.vstack([grid, [[650, 500]]])
        self.assertTrue(self.main._closed_centers_stable(grid, spurious))
        self.assertTrue(self.main._closed_centers_stable(spurious, grid))
        two_spurious = np.vstack([grid, [[650, 500], [600, 450]]])
        self.assertFalse(self.main._closed_centers_stable(grid, two_spurious))

    def test_probe_capture_returns_last_frame_after_timeout(self):
        level3 = self.level_screen(3)
        self.adb.screens = [level3]

        with (
            patch.object(self.main, "sleep") as wait,
            patch.object(self.main, "monotonic", side_effect=[0.0, 1.0]),
        ):
            image, centers = self.main.capture_settled_probe_board(3, expected_closed=25, timeout=0.5)

        self.assertIs(image, level3)
        self.assertEqual(len(centers), 25)
        wait.assert_not_called()

    def test_probe_transaction_preserves_network_order(self):
        waits = iter(
            [
                DummyMatch((1, 1)),  # 点击前已在详情页
                DummyMatch((10, 20)),  # 第二次进入：活动按钮
                DummyMatch((30, 40)),  # 第二次进入：详情页
                DummyMatch((50, 60)),  # REJECT 后的重试按钮
                DummyMatch((70, 80)),  # 登录后下一轮：活动按钮
                DummyMatch((90, 100)),  # 登录后下一轮：详情页
            ]
        )
        hit_map = [[0, 0], [0, 0]]

        with (
            patch.object(
                self.main,
                "wait_until_occur",
                side_effect=lambda *args, **kwargs: next(waits),
            ),
            patch.object(self.main, "click_template", return_value=True),
            patch.object(self.main, "click_sonar_entry", return_value=True) as click_sonar_entry,
            patch.object(self.main, "capture_settled_probe_board", side_effect=lambda *a, **k: (object(), np.float32([[10, 10], [20, 20], [30, 30], [40, 40]]))),
            patch.object(self.main, "is_diamond_hit", return_value=True),
        ):
            result = self.main._probe_cell(
                level=1,
                hit_map=hit_map,
                cell=(0, 1),
                point=(400, 300),
                index=1,
            )

        package_name = self.main.GAME_PACKAGE_NAME
        network_calls = [
            call
            for call in self.adb.calls
            if call[0]
            in {
                "enable_reject_network",
                "disable_reject_network",
                "disable_weak_network",
                "enable_weak_network",
            }
        ]
        self.assertTrue(result)
        self.assertEqual(click_sonar_entry.call_count, 2)
        self.assertEqual(hit_map[0][1], 1)
        self.assertIsNone(self.main._active_probe)
        self.assertLess(
            self.adb.calls.index(("disable_weak_network", package_name)),
            self.adb.calls.index(("click", 50, 60)),
        )
        self.assertEqual(
            network_calls,
            [
                ("enable_reject_network", package_name),
                ("disable_reject_network", package_name),
                ("disable_weak_network", package_name),
                ("enable_weak_network", package_name),
            ],
        )

    def test_missing_retry_keeps_probe_pending_and_does_not_restore_drop(self):
        waits = iter(
            [
                DummyMatch((1, 1)),  # 点击前已在详情页
                DummyMatch((10, 20)),  # 第二次进入：活动按钮
                DummyMatch((30, 40)),  # 第二次进入：详情页
                None,  # 等待超时，不能据此断定按钮未显示
            ]
        )
        hit_map = [[0, 0], [0, 0]]

        with (
            patch.object(
                self.main,
                "wait_until_occur",
                side_effect=lambda *args, **kwargs: next(waits),
            ),
            patch.object(self.main, "click_template", return_value=True),
            patch.object(self.main, "click_sonar_entry", return_value=True),
            patch.object(self.main, "capture_settled_probe_board", side_effect=lambda *a, **k: (object(), np.float32([[10, 10], [20, 20], [30, 30], [40, 40]]))),
            patch.object(self.main, "is_diamond_hit", return_value=False),
        ):
            with self.assertRaisesRegex(
                self.main.ProbeProtocolError,
                "脚本未识别到“重试”按钮.*无法确认上次操作是否已提交.*可能补发上次操作并消耗道具",
            ):
                self.main._probe_cell(
                    level=1,
                    hit_map=hit_map,
                    cell=(0, 1),
                    point=(400, 300),
                    index=1,
                )

        package_name = self.main.GAME_PACKAGE_NAME
        self.assertIsNotNone(self.main._active_probe)
        self.assertTrue(self.main._active_probe.request_may_be_pending)
        self.assertIn(("enable_reject_network", package_name), self.adb.calls)
        self.assertNotIn(("disable_weak_network", package_name), self.adb.calls)

    def test_preflight_failure_retries_the_same_cell(self):
        hit_map = [[0, 0], [0, 0]]

        with (
            patch.object(
                self.main,
                "_execute_probe_transaction",
                side_effect=[
                    self.main.ProbeNotReadyError("页面未准备好"),
                    False,
                ],
            ) as execute,
            patch.object(self.main, "enter_activity") as recover,
        ):
            result = self.main._probe_cell(
                level=1,
                hit_map=hit_map,
                cell=(0, 1),
                point=(400, 300),
                index=1,
            )

        self.assertFalse(result)
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(execute.call_args_list[0], execute.call_args_list[1])
        recover.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
