"""识别当前海域，按 outputs 中同一海域的命中图逐格点击。默认只预览。"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import gettempdir
from threading import Event
from time import monotonic

import cv2
import numpy as np

from config import ADB_EXECUTABLE, ADB_SERIAL, OUTPUT_DIR, SUBMARINES, TEMPLATE_DIR
from detect_level import capture_screen, detect_level
from utils.diamond_hit import is_diamond_hit
from utils.image_io import read_image, write_image
from utils.image_match import find_template
from utils.sonar_board import Board, HitMap, locate_board, normalize, parse_map, read_title, ship_icons


def check_screen(image, level):
    if detect_level(image) != level:
        raise ValueError('海域已切换或标题无法辨认。')
    # 单发蓝色道具选中时有白色矩形边框。弹窗会使背景和边框一起变暗。
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = (gray[618:625, 1085:1155], gray[694:701, 1085:1155],
             gray[625:692, 1078:1086], gray[625:692, 1156:1164])
    if min((edge > 190).mean() for edge in edges) < .18:
        raise ValueError('请关闭弹窗，确认右下角选中了蓝色单发道具。')


def _victory_badge(image):
    """只在 1280 × 720 画面的中央区域匹配胜利徽章。"""
    return find_template(image[144:480, 320:960], TEMPLATE_DIR / 'win.png', threshold=.90)


def has_victory(image):
    """判断整屏是否停留在“胜利 / 点击任意位置以继续”画面。"""
    return _victory_badge(normalize(image)) is not None


def victory_continue_point(image):
    """返回胜利画面“点击任意位置以继续”所在的坐标。"""
    height, width = image.shape[:2]
    return round(width * .5), round(height * .75)


@dataclass
class Plan:
    image: np.ndarray
    size: tuple[int, int]
    hits: HitMap
    board: Board
    covered: np.ndarray

    @property
    def pending(self):
        return [i for i in self.hits.targets if self.covered[i]]

    def point(self, index):
        x, y = self.board.centers[index]
        return round(int(x) * self.size[0] / 1280), round(int(y) * self.size[1] / 720)

    def preview(self):
        out = self.image.copy()
        for number, index in enumerate(self.pending, 1):
            x, y = self.board.centers[index]
            cv2.circle(out, (x, y), 15, (20, 32, 42), -1, cv2.LINE_AA)
            cv2.circle(out, (x, y), 14, (74, 227, 255), 2, cv2.LINE_AA)
            label = str(number)
            (w, h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, .52, 2)
            cv2.putText(out, label, (x - w // 2, y + h // 2),
                        cv2.FONT_HERSHEY_SIMPLEX, .52, (255, 255, 255), 2, cv2.LINE_AA)
        return out


def make_plan(screen, map_path=None):
    image = normalize(screen)
    level = detect_level(image)
    if level is None:
        raise ValueError('请打开声呐活动，完整显示顶部的“X号海域”。')
    path = map_path or OUTPUT_DIR / f'hit_map_level_{level}.png'
    if not path.is_file():
        raise ValueError(f'识别到 {level} 号海域，尚未找到 {path.name}。')
    hits = parse_map(read_image(path), level)
    check_screen(image, level)
    board = locate_board(image, hits)
    return Plan(image, screen.shape[1::-1], hits, board, board.covered(image))


def tap_device(serial, x, y):
    result = subprocess.run([ADB_EXECUTABLE, '-s', serial, 'shell', 'input', 'tap', str(x), str(y)],
                            capture_output=True, timeout=8)
    if result.returncode:
        raise RuntimeError('ADB 点击失败。' + result.stderr.decode('utf-8', 'replace'))


class MissedTargetError(RuntimeError):
    """自动点击确认红格实际为空（未命中），需要修正命中图后继续。"""

    def __init__(self, level, row, col, index):
        self.level = level
        self.row = row
        self.col = col
        self.index = index
        super().__init__(f'第 {row+1} 行第 {col+1} 列实际未命中，需要修正命中图。')


def execute_plan(plan, capture, tap, pause, log=print):
    """每次点击前复核整盘，点击后等待命中反馈。失败时不重发点击。"""
    expected = plan.covered.copy()
    pending = plan.pending
    level = plan.hits.level
    ships = list(plan.hits.ships())
    settled = np.zeros_like(expected)
    for ship, ring in ships:
        if not expected[ship].any():
            settled |= ship | ring

    def frame():
        raw = capture()
        if raw.shape[1::-1] != plan.size:
            raise RuntimeError('模拟器分辨率已变更。')
        return normalize(raw)

    for number, index in enumerate(pending, 1):
        # 上浮动画可能延迟一帧，已经整艘翻开的区域不再参与后续校验。
        for retry in range(4):
            if retry:
                pause(.4)
            before = frame()
            try:
                check_screen(before, level)
            except ValueError:
                if retry == 3:
                    raise
                continue
            if not np.any((plan.board.covered(before) != expected) & ~settled):
                break
        else:
            raise RuntimeError('棋盘位置或格子状态已变化，请重新识别。')
        row, col = divmod(index, plan.hits.n)
        x, y = plan.point(index)
        ship, ring = next(group for group in ships if group[0][index])
        last_piece = expected[ship].sum() == 1
        # 只有本艇最后一格允许周围空格连带翻开。其他红格始终需要逐一核对。
        ignore = settled | ship | ring if last_piece else settled
        fresh_ring = ring & expected & ~settled
        icons = ship_icons(before, level)
        log(f'[{number}/{len(pending)}] 第 {row+1} 行第 {col+1} 列  ({x}, {y})')
        pause(0)
        tap(x, y)
        expected[index] = False
        hit_streak = 0
        for attempt in range(8):
            pause(1.4 if attempt == 0 else .5)
            after = frame()
            if _victory_badge(after):
                return f'{level} 号海域胜利，已停止点击。'
            try:
                check_screen(after, level)
            except ValueError:
                # 命中/上浮动画可能短暂遮挡标题或道具边框，下一帧再复核。
                if attempt >= 7:
                    raise
                continue
            actual = plan.board.covered(after)
            if np.any((actual != expected) & ~ignore):
                hit_streak = 0
                continue
            # 最后一击会直接显示整艘潜艇，原来的单格残骸分类器可能看不到残骸。
            if last_piece:
                dimmed = icons & ~ship_icons(after, level)
                lengths = sorted(SUBMARINES[level], reverse=True)
                icon_changed = dimmed.sum() == 1 and lengths[dimmed.argmax()] == ship.sum()
                ring_open = fresh_ring.any() and not actual[fresh_ring].any()
                if (icon_changed and (ring_open or not actual[index])) or (
                        ring_open and not actual[index] and fresh_ring.sum() >= 2):
                    log(f'{int(ship.sum())} 格潜艇已上浮，继续处理剩余红格。')
                    break
            if actual[index] or (last_piece and attempt < 2):
                hit_streak = 0
                continue
            # 炸弹落水的水花会短暂呈现灰白色，等动画过去并连续两帧都识别到残骸才算命中。
            if attempt >= 2 and is_diamond_hit(before, after, tuple(plan.board.centers[index])):
                hit_streak += 1
                if hit_streak >= 2:
                    break
                continue
            hit_streak = 0
            # 格子已翻开且连续看不到残骸/上浮反馈：说明命中图把空格标成了红格。
            if not actual[index] and attempt >= (5 if last_piece else 3):
                raise MissedTargetError(level, row, col, index)
        else:
            raise RuntimeError(f'未确认第 {row+1} 行第 {col+1} 列命中，请核对结果图。')
        if last_piece:
            settled |= ship | ring
    return f'{level} 号海域已确认 {len(pending)} 次命中。'


def wait_for_map(pause, directory=OUTPUT_DIR):
    """只接收启动后新建或重写的一张图，等文件稳定再读取。"""
    def snapshot():
        files = {}
        for path in directory.glob('hit_map_level_*.png'):
            if path.stem.removeprefix('hit_map_level_').isdigit():
                stat = path.stat()
                files[path] = (stat.st_mtime_ns, stat.st_size)
        return files

    initial = snapshot()
    while True:
        pause(1)
        now = snapshot()
        new = [p for p in now if initial.get(p) != now[p]]
        if len(new) > 1:
            raise RuntimeError('同时发现多张新图，请选择当前海域重新预览。')
        if new:
            path = new[0]
            pause(3)
            if snapshot() == now and now[path][1]:
                return path


def run_task(serial=ADB_SERIAL, *, screen=None, map_path=None, execute=False, wait_new=False,
             stop=None, log=print, on_plan=None):
    if screen is not None and (execute or wait_new):
        raise ValueError('离线截图只支持预览。')
    if wait_new and map_path is not None:
        raise ValueError('等待新图时不能指定已有结果图。')
    stop = stop or Event()
    if execute:
        # 同一地址只允许一个窗口或命令行负责点击。任务退出时 QLockFile 自动解锁。
        from PyQt6.QtCore import QLockFile
        device = sha256(serial.encode()).hexdigest()[:16]
        lock = QLockFile(str(Path(gettempdir()) / f'sonar-click-{device}.lock'))
        if not lock.tryLock(0):
            raise RuntimeError('该设备已有自动点击任务，请先停止另一个窗口的任务。')

    def pause(seconds):
        if stop.wait(seconds):
            raise InterruptedError('不再发送点击。')

    if wait_new:
        log('正在等待 outputs 中下一张新命中图，忽略已存在的文件。')
        map_path = wait_for_map(pause)
        log(f'收到 {map_path.name}，正在等待棋盘显示。')
    # 残局中潜艇反光偶尔会形成额外轮廓。只补读画面，不会重复发送点击。
    retry_seconds = 30 if wait_new else (0 if screen is not None else 2)
    deadline = monotonic() + retry_seconds
    first = True
    while True:
        pause(0)
        raw = read_image(screen) if screen is not None else capture_screen(serial, connect=first)
        if first:
            level = detect_level(raw)
            if level:
                log(f'识别到 {level} 号海域。')
        first = False
        try:
            plan = make_plan(raw, map_path)
            break
        except ValueError:
            if monotonic() >= deadline:
                raise
            pause(.7)
    count = len(plan.hits.targets)
    log(f'{plan.hits.level} 号海域 · {count} 个红格 · 跳过 {count-len(plan.pending)} 格 · 待点击 {len(plan.pending)} 格')
    if on_plan:
        on_plan(plan)
    if not plan.pending:
        return '没有可点击的红格。'
    if not execute:
        return '预览完成，未发送点击。'
    return execute_plan(plan, lambda: capture_screen(serial, connect=False),
                        lambda x, y: tap_device(serial, x, y), pause, log)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', default=ADB_SERIAL, help='设备地址')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--detect', type=Path, help='只读取本地截图或标题小图的编号')
    source.add_argument('--screen', type=Path, help='使用本地棋盘截图离线预览')
    source.add_argument('--wait-new', action='store_true', help='只处理启动后出现的下一张命中图')
    parser.add_argument('--map', type=Path, help='指定命中图，默认按海域编号读取')
    parser.add_argument('--preview', type=Path, help='另存带点击顺序的预览图')
    parser.add_argument('--execute', action='store_true', help='实际点击游戏，会消耗道具')
    args = parser.parse_args()
    if (args.screen or args.detect) and args.execute:
        parser.error('离线图片不能与 --execute 同用')
    if args.wait_new and args.map:
        parser.error('--wait-new 不能与 --map 同用')

    def preview(plan):
        print('点击坐标', [plan.point(i) for i in plan.pending])
        if args.preview:
            if args.preview.exists():
                raise ValueError('预览文件已存在，请使用新文件名。')
            write_image(args.preview, plan.preview())

    try:
        if args.detect:
            level = read_title(read_image(args.detect))
            if not level:
                raise ValueError('未识别到完整海域标题。')
            print(level)
            return 0
        print(run_task(args.serial.strip(), screen=args.screen, map_path=args.map,
                       execute=args.execute, wait_new=args.wait_new, on_plan=preview))
        return 0
    except KeyboardInterrupt:
        print('已停止。')
        return 130
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, cv2.error) as exc:
        print(f'已停止，{exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
