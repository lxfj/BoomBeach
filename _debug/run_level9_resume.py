"""实机修复 9 号海域：按修正后的探测记录继续找剩余 2 格潜艇并自动点击通关。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main

LEVEL = 9
GRID = 10
# 用户运行 main.py 时 9 号海域 44 次探测的日志结果（index -> hit）。
# 其中 idx 7=(1,8)、idx 17=(2,8) 是右上方亮水区被误判的命中（实际为空），已修正为未命中；
# 之后自愈过程中已完成：idx 6 未击中、idx 32 击中、idx 42 未击中。
PROBE_RESULTS = [
    (44, True), (45, True), (46, True), (43, False), (47, True), (48, True), (62, True),
    (63, False), (52, False), (72, True), (82, True), (92, False), (22, False), (77, False),
    (86, True), (87, True), (85, True), (84, True), (15, False), (11, False), (26, False),
    (4, False), (40, False), (66, True), (67, True), (65, True), (64, False), (68, True),
    (17, True), (18, False), (27, False), (16, False), (7, True), (3, False), (30, False),
    (60, False), (0, False), (24, False), (12, False), (21, False), (90, False), (9, True),
    (19, True), (29, True),
]
RESUME_RESULTS = [(6, False), (32, True), (42, False)]


def run():
    main.adb.ensure_root_shell()
    main.cleanup_reject_network("9号海域修复启动")
    print("weak before:", main.adb.is_weak_network_enabled(main.GAME_PACKAGE_NAME), flush=True)

    shots = {(idx // GRID, idx % GRID): hit for idx, hit in PROBE_RESULTS + RESUME_RESULTS}
    shots[(0, 7)] = False
    shots[(1, 7)] = False
    main._explore_shots.clear()
    main._explore_shots.update(shots)

    miss = main.auto_click.MissedTargetError(LEVEL, 1, 7, 17)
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
    print("LEVEL 9 VICTORY CONFIRMED", flush=True)


if __name__ == "__main__":
    try:
        run()
    finally:
        main.cleanup_weak_network("9号海域修复结束")
        main.cleanup_reject_network("9号海域修复结束")
