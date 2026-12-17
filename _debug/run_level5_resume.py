"""实机验证：用 5 号海域真实探测记录生成修正命中图并自动点击，必要时触发误判自愈。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main

# live_run7.log 中 5 号海域 22 次探测的真实结果（index -> hit）。
PROBE_RESULTS = [
    (24, True), (17, False), (23, True), (25, True), (22, False), (26, True), (10, False),
    (38, True), (39, True), (37, False), (40, True), (2, False), (4, True), (5, True),
    (3, True), (8, True), (1, False), (7, False), (36, False), (28, False), (42, True), (43, True),
]
LEVEL = 5
GRID = 7


def run():
    main.adb.ensure_root_shell()
    main.cleanup_reject_network("验证脚本启动")
    print("weak before:", main.adb.is_weak_network_enabled(main.GAME_PACKAGE_NAME), flush=True)

    shots = {(idx // GRID, idx % GRID): hit for idx, hit in PROBE_RESULTS}
    main._explore_shots.clear()
    main._explore_shots.update(shots)

    strategy = main.SubmarineStrategy(GRID, main.SUBMARINES[LEVEL])
    for cell, hit in shots.items():
        strategy.report_result(cell, hit)
    hit_map = main._confirmed_hit_map(GRID, strategy)
    print("confirmed map hits:", sum(map(sum, hit_map)), flush=True)

    img = main.adb.read_screenshot()
    _points, quad = main.get_click_points(LEVEL, img)
    out = main.OUTPUT_DIR / f"hit_map_level_{LEVEL}.png"
    main.save_hit_map_image(img, quad, hit_map, out)
    print("saved corrected hit map:", out, flush=True)

    main.restore_network_before_auto_click()
    main.sleep(main.AUTO_CLICK_SETTLE_SECONDS)
    while True:
        try:
            result = main.auto_click_current_level(LEVEL)
            print("AUTO CLICK OK:", result, flush=True)
            break
        except main.auto_click.MissedTargetError as exc:
            print("MISSED TARGET:", exc, flush=True)
            main.enable_weak_network(0.2)
            out = main.correct_miss_and_resume_exploration(LEVEL, exc)
            print("RESUMED, new map:", out, flush=True)
            main.restore_network_before_auto_click()
            main.sleep(main.AUTO_CLICK_SETTLE_SECONDS)
    print("LEVEL 5 VICTORY CONFIRMED", flush=True)


if __name__ == "__main__":
    try:
        run()
    finally:
        main.cleanup_weak_network("验证脚本结束")
        main.cleanup_reject_network("验证脚本结束")
