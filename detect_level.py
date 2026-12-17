"""读取声呐界面顶部的中文海域编号。支持本地图片或只读 ADB 截图。"""
import argparse
from functools import lru_cache
from pathlib import Path
import subprocess
import sys
from time import sleep

import cv2
import numpy as np

from config import ADB_EXECUTABLE, ADB_SERIAL, BASE_DIR, MAX_LEVEL
from utils.image_io import read_image


def _title_strip(screen):
    """按参考画面 1280 × 720 的比例，仅缩放顶部中央区域。"""
    h, w = screen.shape[:2]
    if w < 480 or h < 270 or w <= h:
        return None
    width = round(140 * h / 720)
    top = screen[:round(h / 10), w // 2 - width:w // 2 + width]
    gray = cv2.cvtColor(top, cv2.COLOR_BGR2GRAY) if top.ndim == 3 else top
    return cv2.resize(gray, (280, 72), interpolation=cv2.INTER_AREA)


def _digit_shapes(strip, x, y):
    # 弹窗会使整屏变暗，按同一标题中文字的亮度分割数字。
    white = np.percentile(strip[y:y + 42, x:x + 136], 85)
    if white < 32:
        return []
    mask = (strip[y:y + 42, x - 70:x] > white * 0.67).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    digits = []
    for label, (left, top, w, h, area) in enumerate(stats[1:], 1):
        if not (10 <= w <= 30 and 28 <= h <= 39 and area >= 150):
            continue
        glyph = labels[top:top + h, left:left + w] == label
        shape = cv2.resize(glyph.astype(np.float32), (24, 34), interpolation=cv2.INTER_AREA)
        digits.append((int(left), int(left + w), shape))
    return sorted(digits, key=lambda digit: digit[0])


@lru_cache(maxsize=1)
def _references():
    # 复用 1 至 10 号校准图的个位数字，无需额外 OCR 模型。
    shapes = {}
    for level in range(1, 11):
        strip = _title_strip(read_image(BASE_DIR / 'save_points' / 'imgs' / f'{level}.png'))
        if strip is None:
            raise ValueError(f'第 {level} 号海域校准图尺寸无效')
        if level == 1:
            # “号海域”三个字，位置相对于 280 × 72 的标题区域。
            anchor = cv2.GaussianBlur(strip[16:58, 81:217].copy(), (7, 7), 1.3)
        label = _find_label(strip, anchor)
        digits = _digit_shapes(strip, *label) if label is not None else []
        if len(digits) != len(str(level)):
            raise ValueError(f'无法从第 {level} 号海域校准图提取数字')
        shapes[level % 10] = digits[-1][2]
    return anchor, shapes


def _find_label(strip, anchor):
    smooth = cv2.GaussianBlur(strip, (7, 7), 1.3)
    scores = cv2.matchTemplate(smooth, anchor, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < 0.72 or not 70 <= x <= 112:
        return None
    return x, y


def detect_level(screen: np.ndarray) -> int | None:
    """从画面顶部识别 1–50 号海域，标题不完整或结果不可靠时返回 None。"""
    strip = _title_strip(screen)
    if strip is None:
        return None
    anchor, references = _references()
    label = _find_label(strip, anchor)
    if label is None:
        return None
    x, y = label
    digits = _digit_shapes(strip, x, y)
    if not 1 <= len(digits) <= 2 or digits[-1][1] < 62:
        return None
    # 标题整体居中。若十位被遮住，不能把孤立的个位当成完整编号。
    title_center = (x - 70 + digits[0][0] + x + anchor.shape[1]) / 2
    if abs(title_center - 140) > 6:
        return None
    level = 0
    for _, _, glyph in digits:
        scores = sorted(
            (float(cv2.matchTemplate(glyph, ref, cv2.TM_CCOEFF_NORMED)[0, 0]), digit)
            for digit, ref in references.items()
        )
        best, digit = scores[-1]
        if best < 0.75 or best - scores[-2][0] < 0.055 or (not level and digit == 0):
            return None
        level = level * 10 + digit
    return level if 1 <= level <= MAX_LEVEL else None


def capture_screen(serial: str, *, connect: bool = True) -> np.ndarray:
    """用当前设备地址获取一帧图像，不写入设备或本地截图文件。"""
    if not serial or serial.startswith('-'):
        raise ValueError('请填写有效的设备地址')

    def adb(*args):
        return subprocess.run([ADB_EXECUTABLE, *args], capture_output=True, timeout=8)

    if connect and ':' in serial:
        adb('connect', serial)
    result = adb('-s', serial, 'exec-out', 'screencap', '-p')
    if result.returncode or not result.stdout.startswith(b'\x89PNG'):
        raise RuntimeError('无法获取截图，请检查模拟器和设备地址')
    frame = cv2.imdecode(np.frombuffer(result.stdout, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise RuntimeError('无法读取模拟器截图')
    return frame


def detect_device_level(serial: str) -> int | None:
    """若动画短暂遮住标题，仅补读一帧，不重复连接。"""
    level = detect_level(capture_screen(serial))
    if level is None:
        sleep(0.5)
        level = detect_level(capture_screen(serial, connect=False))
    return level


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--image', type=Path, help='读取已有截图，不连接设备')
    source.add_argument('--serial', default=ADB_SERIAL, help='ADB 设备地址')
    args = parser.parse_args()
    try:
        if args.image:
            level = detect_level(read_image(args.image))
        else:
            level = detect_device_level(args.serial.strip())
    except subprocess.TimeoutExpired:
        print('获取截图超时，请检查模拟器连接', file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, cv2.error) as exc:
        print(f'识别失败，{exc}', file=sys.stderr)
        return 1
    if level is None:
        print('未识别到海域编号，请显示完整的“X号海域”标题或手动填写', file=sys.stderr)
        return 2
    print(level)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
