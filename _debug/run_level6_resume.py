"""实机修复 6 号海域：用修正后的探测记录继续探测剩余 2 格潜艇并自动点击。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main

LEVEL = 6
GRID = 8
# 用户运行 main.py 时 6 号海域 30 次探测的真实日志结果（index -> hit）。
# 其中 5、6 为水面反光造成的误判命中，已按实际点击结果修正为未命中。
PROBE_RESULTS = [
    (27, False), (36, False), (18, True), (19, False), (26, False), (10, True), (2, True),
    (45, True), (37, False), (44, False), (46, True), (47, True), (32, True), (24, True),
    (16, False), (40, True), (48, True), (56, True), (13, False), (22, False), (20, False),
    (29, False), (43, False), (50, False), (59, True), (51, False), (60, True), (6, True),
    (14, False), (5, True),
]


def run():
    main.adb.ensure_root_shell()
    main.cleanup_reject_network("6号海域修复启动")
    print("weak before:", main.adb.is_weak_network_enabled(main.GAME_PACKAGE_NAME), flush=True)

    shots = {(idx // GRID, idx % GRID): hit for idx, hit in PROBE_RESULTS}
    shots[(0, 5)] = False
    shots[(0, 6)] = False
    main._explore_shots.clear()
    main._explore_shots.update(shots)

    miss = main.auto_click.MissedTargetError(LEVEL, 0, 5, 5)
    main.enable_weak_network(0.2)
    out = main.correct_miss_and_resume_exploration(LEVEL, miss)
    print("RESUMED, new map:", out, flush=True)
    main.restore_network_before_auto_click()
    main.sleep(main.AUTO_CLICK_SETTLE_SECONDS)

    while True:
        try:
            result = main.auto_click_current_level(LEVEL)
            print("AUTO CLICK OK:", result, flush=True)
            break
        except main.auto_click.MissedTargetError as exc:
            print("MISSED TARGET AGAIN:", exc, flush=True)
            main.enable_weak_network(0.2)
            out = main.correct_miss_and_resume_exploration(LEVEL, exc)
            print("RESUMED, new map:", out, flush=True)
            main.restore_network_before_auto_click()
            main.sleep(main.AUTO_CLICK_SETTLE_SECONDS)
    print("LEVEL 6 VICTORY CONFIRMED", flush=True)


if __name__ == "__main__":
    try:
        run()
    finally:
        main.cleanup_weak_network("6号海域修复结束")
        main.cleanup_reject_network("6号海域修复结束")
