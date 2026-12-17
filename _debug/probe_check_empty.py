"""实机诊断：对若干已知空格执行探测，复现并保存误判命中的截图。"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main

# 1-based (row, col)：这些格子在 4 号海域已知是空格且仍处于闭合状态。
CELLS_1BASED = [(1, 6), (2, 5), (3, 3), (5, 1), (6, 6)]


def main_run():
    print("weak before:", main.adb.is_weak_network_enabled(main.GAME_PACKAGE_NAME), flush=True)
    main.enable_weak_network(0.2)
    points, _quad = main.get_click_points(4, main.adb.read_screenshot())
    try:
        for row1, col1 in CELLS_1BASED:
            cell = (row1 - 1, col1 - 1)
            index = cell[0] * 6 + cell[1]
            hit_map = [[0] * 6 for _ in range(6)]
            hit = main._probe_cell(4, hit_map, cell, points[index], index)
            for name in ("debug_before.png", "debug_after.png", "debug_quit1.png"):
                src = Path("_debug/screenshots/run_debug") / name
                if src.exists():
                    shutil.copyfile(src, Path("_debug/screenshots") / f"probe_empty_{index:02d}_{name}")
            print(f"PROBE cell=({row1},{col1}) index={index} point={points[index]} hit={hit}", flush=True)
    finally:
        try:
            main.disable_weak_network()
        except Exception as exc:
            print("disable weak failed:", exc, flush=True)


if __name__ == "__main__":
    main_run()
