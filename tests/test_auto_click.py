"""离线回放。所有点击都记录到内存，不使用设备或 outputs 中的私人数据。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from auto_click import (MissedTargetError, execute_plan, has_victory, make_plan, run_task,
                        tap_device, victory_continue_point, wait_for_map)
from config import BASE_DIR, TEMPLATE_DIR
from save_points.points import read_saved_quad
from utils.hit_map import _build_cell_polygons, save_hit_map_image
from utils.image_io import read_image
from utils.sonar_board import parse_map, read_title


def board(level):
    return read_image(BASE_DIR / f'save_points/imgs/{level}.png')


class AutoClickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.path = Path(folder.name) / '命中图.png'
        cls.screen = board(7)
        cls.ids = [11, 13, 14, 15, 20, 35, 38, 39, 40, 44, 53, 54, 62, 63, 65, 66, 67, 68, 69]
        matrix = np.zeros(81, dtype=int)
        matrix[cls.ids] = 1
        save_hit_map_image(cls.screen, read_saved_quad(7), matrix.reshape(9, 9).tolist(), cls.path)

    def test_title_crop_and_full_screen(self):
        for level in (1, 7, 10, 12):
            screen = board(level)
            self.assertEqual(read_title(screen), level)
            self.assertEqual(read_title(screen[14:61, 504:721]), level)
        self.assertIsNone(read_title(np.zeros((49, 244, 3), np.uint8)))

    def test_real_map_and_adjacent_cells(self):
        example = read_image(BASE_DIR / 'docs/images/hit_map_level_18.png')
        self.assertEqual(parse_map(example, 18).targets, (
            19, 29, 31, 32, 33, 34, 36, 37, 66, 67, 68, 83, 84, 85, 86, 87))
        self.assertEqual(make_plan(self.screen, self.path).pending, self.ids)

    def test_incomplete_map_and_mismatched_level(self):
        with self.assertRaisesRegex(ValueError, '标题'):
            make_plan(board(6), self.path)
        image = read_image(self.path)
        x, y = parse_map(image, 7).reference[self.ids[0]]
        image[y-10:y+10, x-15:x+15] = 0
        with self.assertRaisesRegex(ValueError, '18 个红格'):
            parse_map(image, 7)

    def test_registration_after_camera_shift_and_resolution_change(self):
        dest = np.float32([[647, 128], [1030, 367], [652, 694], [268, 369]])
        transform = cv2.getPerspectiveTransform(read_saved_quad(7), dest)
        shifted = cv2.warpPerspective(self.screen, transform, (1280, 720))
        shifted[:85] = self.screen[:85]
        shifted[:, 1075:] = self.screen[:, 1075:]
        for width, height in ((1280, 720), (960, 540), (1920, 1080)):
            plan = make_plan(cv2.resize(shifted, (width, height)), self.path)
            self.assertEqual(plan.pending, self.ids)
            self.assertEqual(len(set(map(plan.point, self.ids))), len(self.ids))
            np.testing.assert_allclose(plan.point(0), np.array([648, 150]) * height/720, atol=5)
            np.testing.assert_allclose(plan.point(80), np.array([650, 654]) * height/720, atol=7)

    def test_skips_open_cell(self):
        screen = self.screen.copy()
        x, y = make_plan(screen, self.path).board.centers[63]
        cv2.fillConvexPoly(screen, np.int32([[x, y-26], [x+40, y], [x, y+26], [x-40, y]]), (36, 31, 25))
        self.assertEqual(make_plan(screen, self.path).pending, [i for i in self.ids if i != 63])

    @patch('auto_click.tap_device')
    @patch('auto_click.capture_screen')
    def test_preview_never_taps(self, capture, tap):
        capture.return_value = self.screen
        result = run_task(map_path=self.path, log=Mock())
        self.assertIn('未发送点击', result)
        tap.assert_not_called()
        with self.assertRaises(ValueError):
            run_task(screen=self.path, execute=True)
        self.assertEqual(capture.call_count, 1)

    def test_popup_level_change_and_weapon_change_block_clicks(self):
        plan = make_plan(self.screen, self.path)
        unselected = self.screen.copy()
        unselected[615:705, 1075:1165] = 0
        for invalid in (self.screen // 2, board(6), unselected):
            tap = Mock()
            with self.assertRaises(ValueError):
                execute_plan(plan, lambda: invalid, tap, Mock(), Mock())
            tap.assert_not_called()

    def test_no_feedback_never_repeats_tap(self):
        plan = make_plan(self.screen, self.path)
        tap = Mock()
        with self.assertRaisesRegex(RuntimeError, '未确认'):
            execute_plan(plan, lambda: self.screen, tap, Mock(), Mock())
        tap.assert_called_once_with(*plan.point(self.ids[0]))

    def surfaced_frames(self):
        # 用现场截图中的灰度棋盘局部复现第 4 次命中。将校准图挪至相同视角。
        src = np.float32([[661, 90], [1038, 318], [668, 628], [290, 318]])
        dst = np.float32([[649, 110], [1029, 345], [652, 666], [270, 345]])
        before = cv2.warpPerspective(self.screen, cv2.getPerspectiveTransform(src, dst), (1280, 720))
        before[:95] = self.screen[:95]
        before[:, :165] = self.screen[:, :165]
        before[:, 1075:] = self.screen[:, 1075:]
        cells = _build_cell_polygons(dst, 9)
        for i in (11, 13, 14):
            row, col = divmod(i, 9)
            cv2.fillConvexPoly(before, cells[row][col], (36, 30, 28))
        after = before.copy()
        after[164:435, 632:1001] = read_image(BASE_DIR / 'tests/fixtures/sonar_surface_7.png')
        after[366:394, 24:112] //= 4
        return before, after

    def test_surfaced_submarine_is_skipped_on_resume(self):
        _, after = self.surfaced_frames()
        plan = make_plan(after, self.path)
        self.assertEqual(plan.pending, self.ids[4:])
        self.assertEqual(plan.covered.sum(), 65)
        np.testing.assert_allclose(plan.point(plan.pending[0]), (649, 232), atol=2)

    def last_ship_frame(self):
        image = self.screen.copy()
        cells = _build_cell_polygons(read_saved_quad(7), 9)
        # 五艘已上浮，最后一艘位于第 8 行。保留左侧第一艘的白色图标。
        for r, c, height, width in ((0, 1, 4, 3), (0, 3, 3, 5), (2, 7, 6, 2),
                                    (3, 1, 3, 5), (5, 0, 4, 2)):
            for row in range(r, r+height):
                for col in range(c, c+width):
                    cv2.fillConvexPoly(image, cells[row][col], (40, 32, 25))
        image[294:473, 20:142] //= 4
        return image, cells

    def test_resume_last_ship_with_four_to_one_remaining_cells(self):
        image, cells = self.last_ship_frame()
        for i in range(65, 69):
            cv2.fillConvexPoly(image, cells[7][i % 9], (40, 32, 25))
            plan = make_plan(image, self.path)
            self.assertEqual(plan.pending, list(range(i + 1, 70)))
            self.assertEqual(plan.covered.sum(), 26 - (i - 65))
            for target in plan.pending:
                polygon = cells[7][target % 9]
                self.assertGreater(cv2.pointPolygonTest(polygon, plan.point(target), True), 12)

    def test_sparse_board_requires_consistent_ship_icons(self):
        image, _ = self.last_ship_frame()
        image[:, :155] = self.screen[:, :155]
        with self.assertRaisesRegex(ValueError, '图标'):
            make_plan(image, self.path)

    def test_surfacing_clears_neighbors_and_continues_without_wreck(self):
        before, after = self.surfaced_frames()
        plan = make_plan(before, self.path)
        tap = Mock()
        log = Mock()
        # 第二次点击后退出回放，确认没有重发潜艇最后一格。
        capture = Mock(side_effect=[before, after, after, InterruptedError()])
        with patch('auto_click.is_diamond_hit', return_value=False), self.assertRaises(InterruptedError):
            execute_plan(plan, capture, tap, Mock(), log)
        self.assertEqual([call.args for call in tap.call_args_list], [plan.point(15), plan.point(20)])
        self.assertTrue(any('已上浮' in call.args[0] for call in log.call_args_list))

    def test_transient_title_obscured_after_tap_is_retried(self):
        plan = make_plan(self.screen, self.path)
        victory = self.screen // 3
        badge = read_image(TEMPLATE_DIR / 'win.png')
        h, w = badge.shape[:2]
        victory[249:249+h, 528:528+w] = badge
        invalid = np.zeros_like(self.screen)
        tap = Mock()
        result = execute_plan(plan, Mock(side_effect=[self.screen, invalid, victory]), tap, Mock(), Mock())
        self.assertIn('胜利', result)
        tap.assert_called_once()

    def test_single_transient_splash_like_hit_is_not_confirmed(self):
        plan = make_plan(self.screen, self.path)
        opened = self.screen.copy()
        x, y = plan.board.centers[self.ids[0]]
        cv2.fillConvexPoly(opened, np.int32([[x, y-26], [x+40, y], [x, y+26], [x-40, y]]), (36, 31, 25))
        tap = Mock()
        # 第 2、3 次检查（水花阶段）先返回一次假命中，随后恢复未命中；不能因此确认命中。
        with (
            patch('auto_click.is_diamond_hit', side_effect=[True, False, False, False, False]),
            self.assertRaises(MissedTargetError),
        ):
            execute_plan(plan, Mock(side_effect=[self.screen] + [opened] * 10), tap, Mock(), Mock())
        tap.assert_called_once_with(*plan.point(self.ids[0]))

    def test_empty_target_raises_missed_target_without_repeating_tap(self):
        plan = make_plan(self.screen, self.path)
        opened = self.screen.copy()
        x, y = plan.board.centers[self.ids[0]]
        cv2.fillConvexPoly(opened, np.int32([[x, y-26], [x+40, y], [x, y+26], [x-40, y]]), (36, 31, 25))
        tap = Mock()
        with (
            patch('auto_click.is_diamond_hit', return_value=False),
            self.assertRaises(MissedTargetError) as ctx,
        ):
            execute_plan(plan, Mock(side_effect=[self.screen] + [opened] * 10), tap, Mock(), Mock())
        self.assertEqual((ctx.exception.row, ctx.exception.col), (1, 2))
        tap.assert_called_once_with(*plan.point(self.ids[0]))

    def test_surfacing_does_not_allow_unrelated_changes(self):
        before, after = self.surfaced_frames()
        plan = make_plan(before, self.path)
        x, y = plan.board.centers[35]
        after[y-36:y+36, x-48:x+48] = 0
        tap = Mock()
        with self.assertRaisesRegex(RuntimeError, '未确认'):
            execute_plan(plan, Mock(side_effect=[before] + [after] * 8), tap, Mock(), Mock())
        tap.assert_called_once_with(*plan.point(15))

    def test_full_playback_from_new_map_with_real_hit_texture(self):
        game = self.screen.copy()
        tile = read_image(BASE_DIR / 'tests/fixtures/hit_cell_after.png')
        corners = np.float32([[72, 37], [113, 65], [72, 95], [31, 65]])
        cells = _build_cell_polygons(read_saved_quad(7), 9)
        clicked = []

        def tap(serial, x, y):
            self.assertEqual(serial, 'offline-7')
            row, col = divmod(self.ids[len(clicked)], 9)
            poly = cells[row][col]
            self.assertGreater(cv2.pointPolygonTest(poly, (x, y), True), 12)
            transform = cv2.getPerspectiveTransform(corners, np.float32(poly))
            mask = np.zeros(game.shape[:2], np.uint8)
            cv2.fillConvexPoly(mask, poly, 255)
            opened = cv2.warpPerspective(tile, transform, (1280, 720))
            game[mask > 0] = opened[mask > 0]
            clicked.append((x, y))

        with (patch('auto_click.wait_for_map', return_value=self.path),
              patch('auto_click.capture_screen', side_effect=lambda *a, **kw: game.copy()),
              patch('auto_click.tap_device', side_effect=tap)):
            result = run_task('offline-7', execute=True, wait_new=True,
                              stop=Mock(wait=Mock(return_value=False)), log=Mock())
        self.assertIn('19 次命中', result)
        self.assertEqual(len(set(clicked)), 19)

    def test_ends_on_victory(self):
        plan = make_plan(self.screen, self.path)
        victory = self.screen // 3
        badge = read_image(TEMPLATE_DIR / 'win.png')
        h, w = badge.shape[:2]
        victory[249:249+h, 528:528+w] = badge
        self.assertTrue(has_victory(victory))
        self.assertFalse(has_victory(self.screen))
        self.assertEqual(victory_continue_point(victory), (640, 540))
        tap = Mock()
        result = execute_plan(plan, Mock(side_effect=[self.screen, victory]), tap, Mock(), Mock())
        self.assertIn('胜利', result)
        tap.assert_called_once()

    @patch('auto_click.tap_device')
    @patch('auto_click.capture_screen')
    def test_stop_before_tapping(self, capture, tap):
        capture.return_value = self.screen
        stop = Event()
        with self.assertRaises(InterruptedError):
            run_task('test-device', map_path=self.path, execute=True, stop=stop,
                     on_plan=lambda plan: stop.set(), log=Mock())
        tap.assert_not_called()

    def test_watch_waits_for_a_new_stable_file(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / 'hit_map_level_7.png'
            path.write_bytes(b'old')
            pauses = []

            def advance(seconds):
                pauses.append(seconds)
                self.assertLess(len(pauses), 7)
                if len(pauses) == 2:
                    path.write_bytes(b'partial')
                if len(pauses) == 3:
                    path.write_bytes(b'complete')

            self.assertEqual(wait_for_map(advance, directory), path)
            self.assertEqual(pauses, [1, 1, 3, 1, 3])

    @patch('auto_click.subprocess.run')
    def test_adb_taps_only_the_selected_device(self, command):
        command.return_value.returncode = 0
        tap_device('emulator-5554', 700, 183)
        self.assertEqual(command.call_args.args[0][1:],
                         ['-s', 'emulator-5554', 'shell', 'input', 'tap', '700', '183'])
