import atexit
import argparse
import signal
from pathlib import Path
from time import monotonic, sleep

import numpy as np

import auto_click
from config import (
    ACTIVITY_ALIGN_DISTANCE,
    ACTIVITY_ALIGN_MAX_SWIPES,
    ACTIVITY_BUTTON_MARGIN,
    ACTIVITY_DETAIL_POINT,
    ACTIVITY_LIST_SWIPE,
    ACTIVITY_LIST_VISIBLE_Y,
    ACTIVITY_SCROLL_DISTANCE,
    ACTIVITY_SCROLL_MAX_SWIPES,
    ACTIVITY_SCROLL_SETTLE_SECONDS,
    ACTIVITY_SCROLL_START,
    ADB_SERIAL,
    GAME_PACKAGE_NAME,
    LEVEL_GRID_SIZES,
    MAX_LEVEL,
    OUTPUT_DIR,
    SCREENSHOT_DIR,
    SONAR_ENTRY_CLICK_OFFSET,
    SONAR_ENTRY_TEMPLATE,
    SONAR_ENTRY_THRESHOLD,
    SONAR_ENTRY_USE_IMAGE,
    SUBMARINES,
    TEMPLATE_DIR,
    USE_SAVED_POINTS,
)
from detect_level import detect_level
from save_points.points import read_saved_points, read_saved_quad
from utils import AdbController, MatchResult, find_template, get_logger, is_diamond_hit
from utils.diamond_centers import detect_diamond_centers
from utils.hit_map import save_hit_map_image
from utils.progress import (
    SearchProgress,
    fixed_progress_bar,
    format_elapsed,
    update_fixed_progress,
)
from utils.probe_protocol import (
    ProbeNotReadyError,
    ProbePhase,
    ProbeProtocolError,
    ProbeTransaction,
)
from utils.sonar_board import _closed_centers, normalize
from utils.submarine_strategy import Cell, SubmarineStrategy, get_configured_submarines

logger = get_logger(__name__)
adb = AdbController()

ACTIVITY_BUTTON_TEMPLATE = TEMPLATE_DIR / "activity_button.png"
LOGIN_TEMPLATE = TEMPLATE_DIR / "login.png"
QUIT_ACTIVITY_TEMPLATE = TEMPLATE_DIR / "quit_activity.png"
RETRY_TEMPLATE = TEMPLATE_DIR / "retry.png"
RETRY_LEGACY_TEMPLATE = TEMPLATE_DIR / "retry_legacy.png"
RETRY_TEMPLATES = (RETRY_TEMPLATE, RETRY_LEGACY_TEMPLATE)

RUN_DEBUG_DIR = SCREENSHOT_DIR / "run_debug"

NEXT_LEVEL_TIMEOUT = 20.0
NEXT_LEVEL_POLL_SECONDS = 0.5
# 标题可能先于服务器确认“进入下一关”出现；先保持普通网络片刻再开 DROP 弱网。
NEXT_LEVEL_SETTLE_SECONDS = 2.0
# 探索最后一轮会重新进入活动详情；先等界面稳定再截图生成点击计划，避免读到入场动画。
AUTO_CLICK_SETTLE_SECONDS = 1.5
# 详情页棋盘逐格渲染：探测前和重进后都等闭合格数量连续两帧正确再判定命中。
PROBE_BOARD_SETTLE_TIMEOUT = 8.0
PROBE_BOARD_SETTLE_POLL_SECONDS = 0.4
PROBE_OPEN_CHECK_TOLERANCE = 18.0
# 重进活动详情时画面会从暗到亮淡入；亮度仍在变化说明还没稳定。
PROBE_BRIGHTNESS_STABLE_DELTA = 2.0
VICTORY_TIMEOUT = 10.0
VICTORY_POLL_SECONDS = 0.5
TITLE_DETECT_RETRIES = 2
TITLE_DETECT_RETRY_SECONDS = 0.5

_weak_network_cleanup_done = False
_active_probe: "ProbeTransaction | None" = None
# 本轮探索中每个已探测格子的真实反馈；自动点击发现误判时用它修正并继续探测。
_explore_shots: dict[Cell, bool] = {}


class ManualNetworkRecoveryError(RuntimeError):
    """人工核验后仍无法完整清除断网规则。"""


def _has_pending_probe_request() -> bool:
    return _active_probe is not None and _active_probe.request_may_be_pending


def enable_weak_network(second: float = 0) -> None:
    """开启游戏弱网，并按需等待网络状态生效。"""
    global _weak_network_cleanup_done
    adb.enable_weak_network(GAME_PACKAGE_NAME)
    _weak_network_cleanup_done = False
    if second > 0:
        sleep(second)


def disable_weak_network(second: float = 0) -> None:
    """安全关闭游戏弱网；存在待丢弃请求时拒绝恢复网络。"""
    if _has_pending_probe_request():
        transaction = _active_probe
        raise ProbeProtocolError(
            "客户端仍可能保存待发送请求，拒绝关闭 DROP 弱网："
            f"cell={transaction.cell if transaction else None} "
            f"phase={transaction.phase.name if transaction else None}"
        )
    adb.disable_weak_network(GAME_PACKAGE_NAME)
    if second > 0:
        sleep(second)


def cleanup_weak_network(reason: str = "脚本退出") -> None:
    """仅在不存在待发送探测请求时关闭 DROP 弱网。"""
    global _weak_network_cleanup_done
    if _weak_network_cleanup_done:
        return

    if _has_pending_probe_request():
        transaction = _active_probe
        logger.critical(
            "%s，但格子 %s 的探测处于 %s；为避免暂存请求补发，保留 DROP 弱网",
            reason,
            transaction.cell if transaction else None,
            transaction.phase.name if transaction else None,
        )
        return

    try:
        logger.info("%s，正在关闭弱网", reason)
        disable_weak_network()
    except Exception as exc:
        logger.error("关闭弱网失败: %s", exc)
    else:
        _weak_network_cleanup_done = True


def cleanup_reject_network(reason: str = "脚本退出") -> None:
    """关闭游戏 REJECT 断网残留，避免影响本次或下次运行。"""
    try:
        logger.info("%s，正在清理 REJECT 断网", reason)
        adb.disable_reject_network(GAME_PACKAGE_NAME)
    except Exception as exc:
        logger.error("清理 REJECT 断网失败: %s", exc)


def handle_exit_signal(signum: int, _frame) -> None:
    """收到退出信号时先关闭弱网再退出。"""
    cleanup_weak_network(f"收到退出信号 {signum}")
    raise SystemExit(128 + signum)


def register_exit_cleanup() -> None:
    """注册脚本退出清理，尽量避免弱网规则残留。"""
    atexit.register(cleanup_weak_network)
    for signame in ("SIGINT", "SIGTERM", "SIGBREAK"):
        signum = getattr(signal, signame, None)
        if signum is not None:
            signal.signal(signum, handle_exit_signal)


def click_sonar_entry() -> bool:
    """从当前滚动位置寻找声呐卡片；先向下翻，再反向搜索，次数有界。"""
    x, bottom = ACTIVITY_SCROLL_START
    distance = ACTIVITY_SCROLL_DISTANCE
    if distance <= 0 or distance >= bottom or ACTIVITY_SCROLL_MAX_SWIPES < 0:
        raise ValueError("活动栏滚动距离必须大于 0 且小于起点 y，次数不能为负")

    if not (0 < ACTIVITY_ALIGN_DISTANCE < bottom) or ACTIVITY_ALIGN_MAX_SWIPES < 0:
        raise ValueError("活动栏微调距离或次数无效")
    if ACTIVITY_BUTTON_MARGIN < 0 or ACTIVITY_LIST_VISIBLE_Y[1] - ACTIVITY_LIST_VISIBLE_Y[0] <= 2 * ACTIVITY_BUTTON_MARGIN:
        raise ValueError("活动栏可见范围或按钮边距无效")

    def locate_and_click() -> bool:
        for adjustment in range(ACTIVITY_ALIGN_MAX_SWIPES + 1):
            adb.delay(ACTIVITY_SCROLL_SETTLE_SECONDS)
            screenshot = adb.read_screenshot()
            match = find_template(screenshot, SONAR_ENTRY_TEMPLATE, threshold=SONAR_ENTRY_THRESHOLD)
            if match is None:
                return False
            dx, dy = SONAR_ENTRY_CLICK_OFFSET
            target = (match.center[0] + dx, match.center[1] + dy)
            height, width = screenshot.shape[:2]
            top = max(0, ACTIVITY_LIST_VISIBLE_Y[0]) + ACTIVITY_BUTTON_MARGIN
            lower = min(height, ACTIVITY_LIST_VISIBLE_Y[1]) - ACTIVITY_BUTTON_MARGIN
            if not (0 <= target[0] < width):
                raise ValueError(f"声呐入口横向点击偏移超出截图范围: {target}")
            if top <= target[1] < lower:
                logger.info("识别到声呐活动入口，点击 %s", target)
                adb.click(*target)
                return True
            if adjustment == ACTIVITY_ALIGN_MAX_SWIPES:
                logger.warning("声呐按钮仍在列表可见区域之外，跳过点击")
                return False
            # 图片已找到但箭头未完整露出；小幅滚动后必须重新截图定位。
            logger.info("声呐按钮预计位于 %s，微调滚动后重新识别", target)
            if target[1] >= lower:
                adb.swipe(x, bottom, x, bottom - ACTIVITY_ALIGN_DISTANCE)
            else:
                adb.swipe(x, bottom - ACTIVITY_ALIGN_DISTANCE, x, bottom)
        return False

    if locate_and_click():
        return True
    # 列表可能记住上次位置，因此也反向搜索；反向覆盖去程和原位置上方。
    for start_y, end_y, count in (
        (bottom, bottom - distance, ACTIVITY_SCROLL_MAX_SWIPES),
        (bottom - distance, bottom, ACTIVITY_SCROLL_MAX_SWIPES * 2),
    ):
        for _ in range(count):
            adb.swipe(x, start_y, x, end_y)
            if locate_and_click():
                return True
    logger.warning("滚动搜索后仍未识别到声呐活动入口，请检查模板与分辨率")
    return False


def enter_activity(re_enter: bool = False, max_retries: int = 5) -> None:
    """进入活动详情页。

    ``re_enter=False`` 用于没有待验证请求的普通进入，允许重启恢复；
    ``re_enter=True`` 用于点击后的第二次进入，此时 DROP 下可能仍有暂存请求，
    任何失败都必须立即中止，不能复用会关闭弱网的普通恢复流程。
    """
    if max_retries <= 0:
        raise ValueError(f"max_retries 必须大于 0: {max_retries}")

    last_failure = "进入活动失败"
    for attempt in range(1, max_retries + 1):
        adb.delay(0.5)
        res = wait_until_occur(ACTIVITY_BUTTON_TEMPLATE, timeout=30)
        if res is None:
            last_failure = "未找到活动按钮"
            if re_enter:
                raise ProbeProtocolError(
                    f"第二次进入活动时{last_failure}；保留 DROP 弱网并中止探测"
                )
            logger.warning(
                "%s，无法进入活动界面，正在重试 (%s/%s)",
                last_failure,
                attempt,
                max_retries,
            )
            _restart_game_for_activity_retry()
            continue

        adb.click(*res.center)  # 点击活动按钮进入活动界面
        if not re_enter:
            enable_weak_network(0.2)
        if SONAR_ENTRY_USE_IMAGE:
            entry_clicked = click_sonar_entry()
        else:
            if not re_enter:
                adb.delay(0.4).swipe(*ACTIVITY_LIST_SWIPE)  # 首次进入需要展示全部选项
                adb.delay(0.2).swipe(*ACTIVITY_LIST_SWIPE)
            adb.delay(0.7).click(*ACTIVITY_DETAIL_POINT)
            entry_clicked = True
        if entry_clicked and wait_until_occur(QUIT_ACTIVITY_TEMPLATE, timeout=15) is not None:
            return

        last_failure = "进入活动详情界面失败"
        if re_enter:
            raise ProbeProtocolError(
                f"第二次进入活动时{last_failure}；保留 DROP 弱网并中止探测"
            )
        logger.warning(
            "%s，正在重试进入活动 (%s/%s)",
            last_failure,
            attempt,
            max_retries,
        )
        _restart_game_for_activity_retry()

    message = f"{last_failure}，已达到最大重试次数 {max_retries}"
    logger.error(message)
    raise RuntimeError(message)


def _restart_game_for_activity_retry() -> None:
    """在没有待验证请求的普通进入阶段重启游戏。"""
    if _has_pending_probe_request():
        raise ProbeProtocolError("存在待发送探测请求，禁止通过重启游戏恢复活动入口")

    adb.close_app(GAME_PACKAGE_NAME)
    adb.disable_reject_network(GAME_PACKAGE_NAME)
    disable_weak_network()
    adb.delay(1.5).open_app(GAME_PACKAGE_NAME)
    # 慢设备加载阶段可能超过 30 秒；部分账号会跳过登录按钮直接回主界面。
    entry = wait_until_occur(
        (LOGIN_TEMPLATE, ACTIVITY_BUTTON_TEMPLATE),
        timeout=45,
    )
    if entry is None:
        logger.warning("重新启动游戏后未找到登录或主界面按钮，继续下一次进入尝试")
        return
    if entry.template_path == Path(LOGIN_TEMPLATE):
        adb.click(*entry.center)  # 点击登录按钮


def get_level_grid_size(level: int) -> int:
    """读取指定关卡的菱形网格边长。"""
    if level not in LEVEL_GRID_SIZES:
        raise ValueError(f"未配置第 {level} 关的网格边长")
    return LEVEL_GRID_SIZES[level]


def get_click_points(
    level: int, grid_img: np.ndarray
) -> tuple[list[tuple[int, int]], np.ndarray]:
    """按配置读取人工点位，失败时回退到自动识别。"""
    grid_size = get_level_grid_size(level)

    if USE_SAVED_POINTS:
        try:
            saved_points = read_saved_points(level, expected_n=grid_size)
            saved_quad = read_saved_quad(level)
        except Exception as exc:
            logger.warning("读取第 %s 关人工点位失败，回退自动识别：%s", level, exc)
        else:
            if saved_points is not None and saved_quad is not None:
                logger.info("第 %s 关使用人工校准点位：%s 个", level, len(saved_points))
                return saved_points, saved_quad
            logger.warning("第 %s 关人工点位不存在或数量不正确，回退自动识别", level)

    grid_result = detect_diamond_centers(grid_img, grid_size)
    logger.info("第 %s 关使用自动识别点位：%s 个", level, len(grid_result.points))
    return grid_result.points, grid_result.global_quad


def handle_game_level(
    level: int,
    hit_map: list[list[int]],
    run_started_at: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """处理单个关卡：有潜艇配置时策略选点，缺少配置时回退逐格扫描。"""
    _explore_shots.clear()
    adb.delay(1.5)
    grid_img = adb.read_screenshot()
    click_points, grid_quad = get_click_points(level, grid_img)

    submarines = get_configured_submarines(level, SUBMARINES)
    if submarines is None:
        message = f"第 {level} 关缺少潜艇长度配置，回退逐格扫描"
        logger.warning(message)
        _scan_level_by_grid_order(
            level,
            hit_map,
            click_points,
            run_started_at=run_started_at,
        )
    else:
        _scan_level_by_strategy(
            level,
            hit_map,
            click_points,
            submarines,
            run_started_at=run_started_at,
        )

    return grid_img, grid_quad


def _confirmed_hit_map(grid_size: int, strategy: SubmarineStrategy) -> list[list[int]]:
    """按策略确认的潜艇格生成命中矩阵，避免把额外误判的命中格画进结果图。"""
    hit_map = [[0] * grid_size for _ in range(grid_size)]
    for ship in strategy.get_confirmed_ships():
        for row, col in ship.cells:
            hit_map[row][col] = 1
    return hit_map


def _scan_level_by_grid_order(
    level: int,
    hit_map: list[list[int]],
    click_points: list[tuple[int, int]],
    skip_cells: set[Cell] | None = None,
    run_started_at: float | None = None,
) -> None:
    """按行优先顺序逐格探测，可跳过策略阶段已获得真实反馈的格子。"""
    grid_size = get_level_grid_size(level)
    skip_cells = skip_cells or set()
    targets = [
        (index, point, (index // grid_size, index % grid_size))
        for index, point in enumerate(click_points)
        if (index // grid_size, index % grid_size) not in skip_cells
    ]
    if not targets:
        logger.info("第 %s 关逐格扫描没有剩余目标", level)
        return

    progress = SearchProgress(
        level=level,
        max_probes=len(targets),
        started_at=run_started_at if run_started_at is not None else monotonic(),
    )
    with fixed_progress_bar(
        total=len(targets),
        description=f"第 {level} 关逐格扫描",
        unit="格",
    ) as bar:
        update_fixed_progress(
            bar,
            0,
            progress.grid_postfix(
                completed=0,
                total=len(targets),
                now=monotonic(),
            ),
        )
        for completed, (index, point, cell) in enumerate(targets, start=1):
            hit = _probe_cell(level, hit_map, cell, point, index)
            _explore_shots[cell] = hit
            update_fixed_progress(
                bar,
                current=completed,
                postfix=progress.grid_postfix(
                    completed=completed,
                    total=len(targets),
                    now=monotonic(),
                ),
            )


def _scan_level_by_strategy(
    level: int,
    hit_map: list[list[int]],
    click_points: list[tuple[int, int]],
    submarines: list[int],
    run_started_at: float | None = None,
) -> None:
    """使用潜艇策略选择探测格；策略无法完成时回退扫描剩余未探测格。"""
    grid_size = get_level_grid_size(level)
    strategy = SubmarineStrategy(grid_size, submarines)
    max_attempts = grid_size * grid_size
    attempts = 0
    progress = SearchProgress(
        level=level,
        max_probes=max_attempts,
        total_ship_cells=sum(submarines),
        total_ships=len(submarines),
        started_at=run_started_at if run_started_at is not None else monotonic(),
    )

    with fixed_progress_bar(
        total=sum(submarines),
        description=f"第 {level} 关探索",
        unit="格",
    ) as bar:
        logger.info(
            "第 %s 关启用潜艇策略：grid=%s submarines=%s",
            level,
            grid_size,
            submarines,
        )
        update_fixed_progress(
            bar,
            0,
            progress.strategy_postfix(
                attempts=0,
                confirmed_lengths=[],
                remaining_lengths=list(submarines),
                now=monotonic(),
            ),
        )

        while not strategy.done and attempts < max_attempts:
            cell = strategy.choose_next_cell()
            if cell is None:
                logger.warning("第 %s 关策略已无可选方格，提前结束", level)
                break

            row, col = cell
            index = row * grid_size + col
            hit = _probe_cell(level, hit_map, cell, click_points[index], index)
            attempts += 1
            _explore_shots[cell] = hit
            strategy.report_result(cell, hit)
            confirmed_lengths = [
                ship.length for ship in strategy.get_confirmed_ships()
            ]
            hit_cells = sum(1 for shot_hit in strategy.shots.values() if shot_hit)
            update_fixed_progress(
                bar,
                hit_cells,
                progress.strategy_postfix(
                    attempts=attempts,
                    confirmed_lengths=confirmed_lengths,
                    remaining_lengths=list(strategy.remaining.elements()),
                    now=monotonic(),
                ),
            )

        if strategy.done:
            # 只保留策略确认的潜艇格，剔除误判的额外红格（总数必须等于潜艇总长度）。
            hit_map[:] = _confirmed_hit_map(grid_size, strategy)
            logger.info("第 %s 关策略已确认全部潜艇，探测次数：%s", level, attempts)
        else:
            logger.warning(
                "第 %s 关策略未能确认全部潜艇，回退逐格扫描未探测方格",
                level,
            )

    if not strategy.done:
        known_cells = set(strategy.shots) | strategy.blocked_cells
        _scan_level_by_grid_order(
            level,
            hit_map,
            click_points,
            skip_cells=known_cells,
            run_started_at=run_started_at,
        )


def _probe_cell(
    level: int,
    hit_map: list[list[int]],
    cell: Cell,
    point: tuple[int, int],
    index: int,
) -> bool:
    """准备页面并执行一次完整探测；点击前异常只重试当前格。"""
    max_preflight_retries = 3
    for attempt in range(1, max_preflight_retries + 1):
        try:
            return _execute_probe_transaction(level, hit_map, cell, point, index)
        except ProbeNotReadyError as exc:
            if attempt >= max_preflight_retries:
                raise ProbeProtocolError(
                    f"格子 {cell} 在点击前连续 {max_preflight_retries} 次未准备好"
                ) from exc
            logger.warning(
                "格子 %s 点击前页面未准备好，恢复后重试同一格 (%s/%s)：%s",
                cell,
                attempt,
                max_preflight_retries,
                exc,
            )
            enter_activity()

    raise AssertionError("探测重试循环意外结束")


def _probe_closed_centers(image) -> np.ndarray | None:
    """读取详情页中仍闭合的白色格子中心；图像不可用时返回 None。"""
    if not isinstance(image, np.ndarray) or image.ndim != 3:
        return None
    try:
        return _closed_centers(normalize(image))
    except ValueError:
        return None


def _closed_centers_stable(
    previous,
    current,
    tolerance: float = 3.0,
    max_unmatched: int = 1,
) -> bool:
    """两帧闭合格中心基本一致；允许水花/上浮潜艇烟雾偶发多出一个伪轮廓。"""
    if previous is None or current is None or not len(previous) or not len(current):
        return False
    if abs(len(previous) - len(current)) > max_unmatched:
        return False
    distances = np.linalg.norm(
        current[:, None, :].astype(np.float32) - previous[None, :, :].astype(np.float32),
        axis=2,
    )
    unmatched_current = int((distances.min(axis=1) > tolerance).sum())
    unmatched_previous = int((distances.min(axis=0) > tolerance).sum())
    return max(unmatched_current, unmatched_previous) <= max_unmatched


def _closed_cell_near(
    centers,
    point: tuple[int, int],
    tolerance: float = PROBE_OPEN_CHECK_TOLERANCE,
) -> bool:
    if centers is None or not len(centers):
        return False
    distances = np.linalg.norm(
        centers.astype(np.float32) - np.asarray(point, dtype=np.float32),
        axis=1,
    )
    return bool(distances.min() <= tolerance)


def capture_settled_probe_board(
    level: int,
    *,
    expected_closed: int | None = None,
    clicked_point: tuple[int, int] | None = None,
    output_path: Path | None = None,
    timeout: float | None = None,
) -> tuple[np.ndarray, np.ndarray | None]:
    """等详情页棋盘连续两帧稳定后再截图。

    未指定 expected_closed 时用于探测前取基线：关卡可能已有先前翻开的格子，
    只要求闭合格数量稳定。指定后还要求数量与点击格已翻开状态同时满足，
    用于确认重进后的预览结果已完整渲染，避免半渲染画面被误判为命中。
    """
    timeout = PROBE_BOARD_SETTLE_TIMEOUT if timeout is None else timeout
    deadline = monotonic() + timeout
    previous_centers = None
    previous_brightness = None
    previous_ready = False
    while True:
        image = adb.read_screenshot(output_path)
        centers = _probe_closed_centers(image)
        brightness = (
            float(image.mean())
            if isinstance(image, np.ndarray) and image.ndim == 3
            else None
        )
        ready = centers is not None and len(centers) >= 4
        if ready and expected_closed is not None:
            # 上浮潜艇的烟雾/水花偶尔会产生一个额外伪轮廓，允许 ±1 的计数误差。
            ready = abs(len(centers) - expected_closed) <= 1
        if ready and clicked_point is not None:
            # 点击的格子应已翻开；若它仍显示为闭合白格说明读到的不是本轮预览。
            ready = not _closed_cell_near(centers, clicked_point)
        brightness_stable = (
            brightness is not None
            and previous_brightness is not None
            and abs(brightness - previous_brightness) <= PROBE_BRIGHTNESS_STABLE_DELTA
        )
        if (
            ready
            and previous_ready
            and brightness_stable
            and _closed_centers_stable(previous_centers, centers)
        ):
            return image, centers
        previous_ready = ready
        previous_centers = centers if ready else None
        previous_brightness = brightness if ready else None
        if monotonic() >= deadline:
            logger.warning(
                "第 %s 关详情页棋盘未在 %.1f 秒内稳定（闭合格 %s，预期 %s）",
                level,
                timeout,
                None if centers is None else len(centers),
                "任意" if expected_closed is None else expected_closed,
            )
            return image, centers
        sleep(PROBE_BOARD_SETTLE_POLL_SECONDS)


def _execute_probe_transaction(
    level: int,
    hit_map: list[list[int]],
    cell: Cell,
    point: tuple[int, int],
    index: int,
) -> bool:
    """按固定 DROP/二次进入/REJECT/登录顺序执行单格探测事务。"""
    global _active_probe

    if _active_probe is not None:
        raise ProbeProtocolError(
            f"上一轮探测尚未结束，禁止开始格子 {cell}: "
            f"cell={_active_probe.cell} phase={_active_probe.phase.name}"
        )

    if wait_until_occur(QUIT_ACTIVITY_TEMPLATE, timeout=6) is None:
        raise ProbeNotReadyError("当前不在活动详情界面")

    transaction = ProbeTransaction(level=level, cell=cell, index=index)
    _active_probe = transaction
    x, y = point

    try:
        before_img, before_centers = capture_settled_probe_board(
            level,
            output_path=RUN_DEBUG_DIR / "debug_before.png",
        )
        if before_centers is None or len(before_centers) < 4:
            raise ProbeNotReadyError("活动详情页棋盘尚未完整显示")
        clicked_was_open = not _closed_cell_near(before_centers, (x, y))
        transaction.advance(ProbePhase.REQUEST_PENDING)
        adb.click(x, y)
        adb.delay(0.3)

        if not click_template(
            QUIT_ACTIVITY_TEMPLATE,
            RUN_DEBUG_DIR / "debug_quit1.png",
        ):
            raise ProbeProtocolError(
                "点击格子后未找到退出按钮；待发送请求状态未知，保留 DROP 弱网"
            )

        enter_activity(re_enter=True, max_retries=1)
        expected_closed = len(before_centers) if clicked_was_open else len(before_centers) - 1
        after_img, _ = capture_settled_probe_board(
            level,
            expected_closed=expected_closed,
            clicked_point=(x, y),
            output_path=RUN_DEBUG_DIR / "debug_after.png",
        )
        transaction.advance(ProbePhase.RESULT_VISIBLE)

        hit = is_diamond_hit(before_img, after_img, (x, y))
        transaction.hit = hit
        transaction.advance(ProbePhase.RESULT_RECORDED)

        if hit:
            row, col = cell
            hit_map[row][col] = 1
            logger.info("第 %s 关，点击方格 %s 结果：击中！", level, index)
        else:
            logger.info("第 %s 关，点击方格 %s 结果：未击中", level, index)

        _discard_pending_request_and_prepare_next_probe(transaction)
        return hit
    finally:
        if transaction.phase in {ProbePhase.PREPARING, ProbePhase.COMPLETE}:
            _active_probe = None
        elif transaction.request_may_be_pending:
            logger.critical(
                "格子 %s 的探测中断于 %s；客户端可能仍有暂存请求，"
                "退出清理将保留 DROP 弱网",
                transaction.cell,
                transaction.phase.name,
            )


def _discard_pending_request_and_prepare_next_probe(
    transaction: ProbeTransaction,
) -> None:
    """通过 REJECT 丢弃暂存请求，恢复登录并准备下一轮。"""
    adb.enable_reject_network(GAME_PACKAGE_NAME)
    # 不同版本/主题下的“重试”按钮颜色不同：新版为浅色文字，旧版为青色文字。
    retry = wait_until_occur(RETRY_TEMPLATES, timeout=20)
    if retry is None:
        raise ProbeProtocolError(
            "REJECT 后等待超时，脚本未识别到“重试”按钮。"
            "无法确认上次操作是否已提交。探测已停止，当前仍保留网络阻断。"
            "恢复联网后，游戏可能补发上次操作并消耗道具。"
        )

    # retry 出现表示客户端已确认网络失败并丢弃本轮暂存请求。
    transaction.advance(ProbePhase.REQUEST_DISCARDED)
    adb.disable_reject_network(GAME_PACKAGE_NAME)
    transaction.advance(ProbePhase.LOGIN_RECOVERING)

    restart_process(retry)
    transaction.advance(ProbePhase.COMPLETE)


def restart_process(retry: MatchResult) -> None:
    """在请求确认丢弃后恢复网络登录，并进入下一轮探测页面。"""
    # 先解除 DROP，再点击“重试”；否则重试请求本身会再次被 DROP 丢包，
    # 客户端可能卡在加载界面直到超时。
    disable_weak_network()
    adb.delay(0.8).click(*retry.center)
    enter_activity()


def restore_network_after_manual_verification() -> bool:
    """信任用户的现场核验，只清除断网规则，不点击或启动游戏。

    返回调用前是否检测到 DROP。该函数不得从正常探测异常处理里自动调用，
    因为关闭 DROP 可能补发客户端仍保存的请求。
    """
    global _active_probe, _weak_network_cleanup_done

    adb.ensure_root_shell()
    handled_drop = adb.is_weak_network_enabled(GAME_PACKAGE_NAME)

    adb.disable_reject_network(GAME_PACKAGE_NAME)
    if adb.is_reject_network_enabled(GAME_PACKAGE_NAME):
        raise ManualNetworkRecoveryError("REJECT 规则仍然残留，网络恢复未完成")

    adb.disable_weak_network(GAME_PACKAGE_NAME)
    if adb.is_weak_network_enabled(GAME_PACKAGE_NAME):
        raise ManualNetworkRecoveryError("DROP 规则仍然残留，网络恢复未完成")

    _active_probe = None
    _weak_network_cleanup_done = True
    logger.info("人工核验后的网络恢复完成；未点击或启动游戏")
    return handled_drop


def _show_manual_network_recovery_dialog() -> bool:
    """使用 Windows 原生对话框询问人工判断，默认选择否。"""
    try:
        import ctypes

        message_box = ctypes.windll.user32.MessageBoxW
    except (AttributeError, ImportError):
        logger.error("当前系统无法显示人工恢复对话框；继续保留 DROP/REJECT")
        return False

    # MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_SYSTEMMODAL
    result = message_box(
        None,
        "探测异常中断，DROP 当前仍被保留。\n\n"
        "如果你已人工核验游戏状态，可选择“是”直接恢复普通网络。\n"
        "程序只会清除 REJECT/DROP，不会点击、启动或登录游戏。\n\n"
        "是否按你的人工判断恢复网络？",
        "BoomBeachSonarAuto - 人工处理",
        0x00000004 | 0x00000030 | 0x00000100 | 0x00001000,
    )
    return result == 6  # IDYES


def offer_manual_network_recovery(confirm_func=None) -> bool:
    """异常现场给用户一次宽松选择；取消时不修改任何网络规则。"""
    confirm = confirm_func or _show_manual_network_recovery_dialog
    if not confirm():
        logger.warning("用户取消人工网络恢复；继续保留 DROP/REJECT")
        return False

    try:
        handled_drop = restore_network_after_manual_verification()
    except Exception as exc:
        logger.error("人工核验后的网络恢复失败: %s", exc)
        return False

    logger.info(
        "普通网络已恢复；%s",
        "原先检测到 DROP" if handled_drop else "原先未检测到 DROP",
    )
    return True


def wait_until_occur(
    template_path: str | Path | tuple[str | Path, ...],
    timeout: float = 30.0,
) -> MatchResult | None:
    """等待直到指定模板出现，返回匹配结果或 None（超时）。"""
    template_paths = (
        tuple(Path(path) for path in template_path)
        if isinstance(template_path, (tuple, list))
        else (Path(template_path),)
    )
    logger.info(
        "正在等待模板 '%s' 出现，超时时间 %s 秒...",
        " / ".join(str(path) for path in template_paths),
        timeout,
    )
    start_time = monotonic()
    while monotonic() - start_time < timeout:
        screenshot = adb.read_screenshot()
        for path in template_paths:
            match_result = find_template(screenshot, path)
            if match_result is not None:
                return match_result
        sleep(0.5)  # 每隔 0.5 秒检查一次
    logger.warning(
        "等待模板 '%s' 超时 (%s 秒)",
        " / ".join(str(path) for path in template_paths),
        timeout,
    )
    return None


def click_template(
    template_path: str | Path,
    screenshot_path: str | Path | None = None,
    threshold: float = 0.85,
) -> bool:
    """查找模板并点击中心点，找不到时返回 False。"""
    img = adb.read_screenshot(screenshot_path)
    match_result = find_template(img, template_path, threshold=threshold)
    if match_result is None:
        return False

    adb.delay(0.5).click(*match_result.center)
    return True


def validate_level(level: int) -> int:
    if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= MAX_LEVEL:
        raise ValueError(f"海域编号必须是 1 到 {MAX_LEVEL} 的整数：{level!r}")
    return level


def detect_current_level() -> int | None:
    """读取当前画面顶部的海域标题，短暂遮挡时按配置补读一帧。"""
    for attempt in range(TITLE_DETECT_RETRIES):
        level = detect_level(adb.read_screenshot())
        if level is not None:
            return level
        if attempt + 1 < TITLE_DETECT_RETRIES:
            sleep(TITLE_DETECT_RETRY_SECONDS)
    return None


def resolve_start_level(requested_level: int | None) -> int:
    """定位到活动详情页并确定起始海域；保留显式编号的手动入口。"""
    screen = adb.read_screenshot()
    detected = detect_level(screen)
    if detected is not None and auto_click.has_victory(screen):
        if detected >= MAX_LEVEL:
            raise RuntimeError(f"当前停留在最高海域 {detected} 号海域胜利画面，流程已经结束。")
        next_level = advance_to_next_level(detected)
        if requested_level is not None and requested_level != next_level:
            raise RuntimeError(
                f"当前胜利画面为 {detected} 号海域，已进入 {next_level} 号海域，"
                f"与指定 {requested_level} 号海域不一致；请使用自动识别或修正 --level。"
            )
        enable_weak_network(0.2)
        return next_level

    if detected is not None:
        if requested_level is not None and requested_level != detected:
            raise RuntimeError(
                f"当前画面显示 {detected} 号海域，与指定 {requested_level} 号海域不一致；"
                "请使用自动识别或修正 --level。"
            )
        # 已经在活动详情页，后续直接弱网探测；这里与 enter_activity 一致先开启弱网。
        enable_weak_network(0.2)
        return detected if requested_level is None else requested_level

    if find_template(screen, ACTIVITY_BUTTON_TEMPLATE) is not None:
        enter_activity()
        detected = detect_current_level()
        if detected is None:
            raise RuntimeError(
                "已进入声呐活动，但未识别到顶部“X号海域”标题；"
                "请确认棋盘完整显示且标题未被弹窗遮挡后重试。"
            )
        if requested_level is not None and requested_level != detected:
            raise RuntimeError(
                f"当前画面显示 {detected} 号海域，与指定 {requested_level} 号海域不一致；"
                "请使用自动识别或修正 --level。"
            )
        return detected if requested_level is None else requested_level

    raise RuntimeError(
        "未识别到海域标题，且画面中没有活动入口按钮；"
        "请进入声呐活动详情页或返回游戏主界面后重试。"
    )


def explore_current_level(level: int, run_started_at: float) -> Path:
    """执行单关弱网探索并保存命中可视化图片。"""
    grid_size = get_level_grid_size(level)
    hit_map = [[0] * grid_size for _ in range(grid_size)]
    base_img, quad = handle_game_level(
        level,
        hit_map,
        run_started_at=run_started_at,
    )
    out_path = OUTPUT_DIR / f"hit_map_level_{level}.png"
    save_hit_map_image(base_img, quad, hit_map, out_path)
    logger.info("命中矩阵：%s", hit_map)
    logger.info("命中可视化图片已保存：%s", out_path)
    return out_path


def correct_miss_and_resume_exploration(level: int, miss: "auto_click.MissedTargetError") -> Path:
    """自动点击确认某红格实际为空：修正探测结果并继续探测直到重新确认全部潜艇。"""
    grid_size = get_level_grid_size(level)
    miss_cell = (miss.row, miss.col)
    _explore_shots[miss_cell] = False
    logger.warning(
        "自动点击确认第 %s 行第 %s 列实际未命中，修正命中图并继续探测。",
        miss.row + 1,
        miss.col + 1,
    )

    submarines = get_configured_submarines(level, SUBMARINES)
    if submarines is None:
        raise RuntimeError(f"{level} 号海域缺少潜艇配置，无法在命中误判后继续探测。")

    strategy = SubmarineStrategy(grid_size, submarines)
    for shot_cell, shot_hit in list(_explore_shots.items()):
        strategy.report_result(shot_cell, shot_hit)

    grid_img = adb.read_screenshot()
    click_points, grid_quad = get_click_points(level, grid_img)
    hit_map = [[0] * grid_size for _ in range(grid_size)]
    for (row, col), shot_hit in _explore_shots.items():
        if shot_hit:
            hit_map[row][col] = 1

    max_attempts = grid_size * grid_size
    attempts = 0
    while not strategy.done and attempts < max_attempts:
        cell = strategy.choose_next_cell()
        if cell is None:
            break
        attempts += 1
        row, col = cell
        index = row * grid_size + col
        point = click_points[index]
        if cell in _explore_shots:
            strategy.report_result(cell, _explore_shots[cell])
            continue
        _, centers = capture_settled_probe_board(level)
        if centers is None or len(centers) < 4:
            # 活动详情可能已自动关闭，重新进入后再继续判断。
            enter_activity()
            _, centers = capture_settled_probe_board(level)
        if centers is None or len(centers) < 4:
            raise ProbeNotReadyError("活动详情页棋盘未显示，无法继续探测。")
        if not _closed_cell_near(centers, point):
            # 该格已经被真实翻开：只能按现有命中图判断，不能再用探测预览。
            hit = hit_map[row][col] == 1
            logger.info(
                "第 %s 关格子 %s 已处于翻开状态，按命中图记为%s。",
                level,
                cell,
                "击中" if hit else "未击中",
            )
        else:
            hit = _probe_cell(level, hit_map, cell, point, index)
        _explore_shots[cell] = hit
        strategy.report_result(cell, hit)

    if not strategy.done:
        raise RuntimeError(f"{level} 号海域修正命中图后仍未能确认全部潜艇。")

    hit_map = _confirmed_hit_map(grid_size, strategy)
    out_path = OUTPUT_DIR / f"hit_map_level_{level}.png"
    save_hit_map_image(grid_img, grid_quad, hit_map, out_path)
    logger.info("修正后的命中矩阵：%s", hit_map)
    logger.info("修正后的命中可视化图片已保存：%s", out_path)
    return out_path


def restore_network_before_auto_click() -> None:
    """探索正常结束后关闭 DROP，确保自动点击的伤害请求能正常提交。"""
    if _has_pending_probe_request():
        transaction = _active_probe
        raise ProbeProtocolError(
            "仍存在待发送探测请求，禁止关闭弱网进行自动点击："
            f"cell={transaction.cell if transaction else None} "
            f"phase={transaction.phase.name if transaction else None}"
        )
    cleanup_weak_network("探索完成，准备自动点击")
    if not _weak_network_cleanup_done:
        raise RuntimeError("恢复普通网络失败，已取消自动点击。")


def wait_for_victory(timeout: float | None = None):
    """点击完最后一格后等待胜利动画与徽章出现；超时返回 None。"""
    timeout = VICTORY_TIMEOUT if timeout is None else timeout
    deadline = monotonic() + timeout
    while True:
        screen = adb.read_screenshot()
        if auto_click.has_victory(screen):
            return screen
        if monotonic() >= deadline:
            return None
        sleep(VICTORY_POLL_SECONDS)


def auto_click_current_level(level: int, victory_timeout: float | None = None) -> str:
    """按已保存的命中图点击当前海域，并确认最终出现胜利画面。"""
    serial = getattr(adb, "serial", ADB_SERIAL)

    def log(message: str) -> None:
        logger.info("自动点击 | %s", message)

    result = auto_click.run_task(serial, execute=True, log=log)
    logger.info("自动点击结束：%s", result)
    if wait_for_victory(victory_timeout) is None:
        raise RuntimeError(f"{level} 号海域自动点击结束，但未识别到胜利画面：{result}")
    return result


def advance_to_next_level(current_level: int, timeout: float = NEXT_LEVEL_TIMEOUT) -> int:
    """点击胜利画面继续，等待下一号海域的棋盘标题出现。"""
    if current_level >= MAX_LEVEL:
        raise ValueError(f"{current_level} 号海域已是最高海域，没有下一关。")
    next_level = current_level + 1
    screen = adb.read_screenshot()
    if not auto_click.has_victory(screen):
        raise RuntimeError(f"未识别到 {current_level} 号海域胜利画面，无法进入下一关。")
    x, y = auto_click.victory_continue_point(screen)
    logger.info("识别到 %s 号海域胜利，点击继续 (%s, %s)，等待 %s 号海域", current_level, x, y, next_level)
    adb.click(x, y)

    deadline = monotonic() + timeout
    while True:
        frame = adb.read_screenshot()
        detected = detect_level(frame)
        if detected == next_level:
            # 进入下一关的界面切换是本地先完成，服务器同步仍在普通网络下进行；
            # 若立刻开启 DROP 弱网，同步请求会丢失，重试后回退到上一关胜利画面。
            sleep(NEXT_LEVEL_SETTLE_SECONDS)
            logger.info("已进入 %s 号海域。", next_level)
            return next_level
        if detected is not None and detected not in (current_level, next_level):
            raise RuntimeError(
                f"点击胜利画面继续后识别到 {detected} 号海域，与预期 {next_level} 号海域不符。"
            )
        if monotonic() >= deadline:
            raise RuntimeError(
                f"点击胜利画面继续后，在 {timeout:g} 秒内未识别到 {next_level} 号海域。"
            )
        sleep(NEXT_LEVEL_POLL_SECONDS)


def main(level: int | None = None, *, auto_next: bool = True) -> Path:
    """自动识别当前海域，弱网探索、保存命中图并自动点击；默认连续进入下一关。"""
    if level is not None:
        validate_level(level)
    run_started_at = monotonic()
    last_output: Path | None = None
    try:
        disable_weak_network()
        current_level = resolve_start_level(level)

        while True:
            logger.info("开始处理 %s 号海域。", current_level)
            last_output = explore_current_level(current_level, run_started_at)
            restore_network_before_auto_click()
            sleep(AUTO_CLICK_SETTLE_SECONDS)
            while True:
                try:
                    auto_click_current_level(current_level)
                    break
                except auto_click.MissedTargetError as exc:
                    logger.warning("自动点击：%s", exc)
                    enable_weak_network(0.2)
                    last_output = correct_miss_and_resume_exploration(current_level, exc)
                    restore_network_before_auto_click()
                    sleep(AUTO_CLICK_SETTLE_SECONDS)

            if not auto_next:
                logger.info("%s 号海域胜利，单关模式停止。", current_level)
                break
            if current_level >= MAX_LEVEL:
                logger.info("%s 号海域胜利，已达到最高海域 %s，流程结束。", current_level, MAX_LEVEL)
                break

            next_level = advance_to_next_level(current_level)
            enable_weak_network(0.2)
            current_level = next_level

        return last_output
    finally:
        logger.info("脚本总运行时间：%s", format_elapsed(monotonic() - run_started_at))


def run(level: int | None = None, *, auto_next: bool = True) -> Path:
    """命令行与 GUI 共用的入口，负责权限检查和退出清理。"""
    # 权限检查失败时尚未修改网络，避免退出清理再次触发权限检查。
    adb.ensure_root_shell()
    register_exit_cleanup()
    try:
        cleanup_reject_network("主流程启动")
        return main(level, auto_next=auto_next)
    except BaseException:
        if _has_pending_probe_request():
            offer_manual_network_recovery()
        raise
    finally:
        cleanup_weak_network("主流程结束")
        cleanup_reject_network("主流程结束")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="自动识别当前海域，执行弱网探索与自动点击；胜利后自动进入下一关。"
    )
    parser.add_argument("--level", type=int, help="手动指定起始海域；默认自动识别当前画面标题")
    parser.add_argument("--no-next", action="store_true", help="只处理当前海域，胜利后不再进入下一关")
    args = parser.parse_args()
    try:
        result = run(args.level, auto_next=not args.no_next)
    except (ValueError, RuntimeError, OSError) as exc:
        logger.error("运行失败：%s", exc)
        raise SystemExit(1) from exc
    raise SystemExit(0 if result is not None else 1)
