"""声呐图片识别。所有几何计算使用 1280 × 720 坐标，行列从零开始。"""
from dataclasses import dataclass
from itertools import combinations

import cv2
import numpy as np

from config import LEVEL_GRID_SIZES, SUBMARINES
from detect_level import detect_level
from save_points.points import read_level_entry


def read_title(image: np.ndarray) -> int | None:
    """整屏沿用原识别器。单独截取的标题仅用于离线读数。"""
    h, w = image.shape[:2]
    if w < 2.5 * h:
        return detect_level(image)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    # 去掉两侧留白和零星浪花，将字形按原识别器的参考高度居中。
    stats = cv2.connectedComponentsWithStats((gray >= gray.max() * .85).astype('uint8'))[2][1:]
    if not len(stats):
        return None
    text = stats[(stats[:, 4] >= stats[:, 4].max() * .075)
                 & (stats[:, 3] >= stats[:, 3].max() * .16)]
    if not len(text):
        return None
    x, y = text[:, :2].min(axis=0)
    width, height = (text[:, :2] + text[:, 2:4]).max(axis=0) - [x, y]
    if height < 16 or not 2.5 <= width / height <= 5.3:
        return None
    for size in (42, 41, 43, 40):
        length = round(width * size / height)
        sample = np.zeros((720, 1280), np.uint8)
        left = 640 - length // 2
        sample[16:16 + size, left:left + length] = cv2.resize(
            gray[y:y + height, x:x + width], (length, size), interpolation=cv2.INTER_AREA)
        level = detect_level(sample)
        if level is not None:
            return level
    return None


def normalize(image: np.ndarray) -> np.ndarray:
    h, w = image.shape[:2]
    if h < 540 or abs(w / h - 16 / 9) > .01:
        raise ValueError('请使用 16:9 横屏完整截图，建议 1280 × 720。')
    return cv2.resize(image, (1280, 720), interpolation=cv2.INTER_AREA)


def _grid(n):
    # 与 hit_map.py 保持相同的顺序。第一个格在顶端，列向右下，行向左下。
    return np.indices((n, n))[::-1].reshape(2, -1).T.astype(np.float32) + .5


def _project(matrix, points):
    projected = cv2.perspectiveTransform(points.reshape(-1, 1, 2), matrix)
    if not np.isfinite(projected).all() or np.any(projected < 0) or np.any(projected >= (1279, 719)):
        raise ValueError('网格超出屏幕，请完整显示棋盘。')
    return np.rint(projected).astype(int).reshape(points.shape)


def _edges(matrix, n, radius):
    # 每格四条边各取 12 个采样点，避开四角的共用顶点。
    t = np.linspace(-.36, .36, 12)
    offsets = np.vstack([np.column_stack((np.full_like(t, side), t))[:, ::direction]
                         for side in (-radius, radius) for direction in (1, -1)])
    samples = _project(matrix, _grid(n)[:, None] + offsets)
    return samples[:, :, 1], samples[:, :, 0]


@dataclass
class HitMap:
    level: int
    n: int
    targets: tuple[int, ...]
    reference: np.ndarray

    def ships(self):
        """把相连的红格归为一艘潜艇，单独标出上浮后会自动翻开的外围一圈。"""
        red = np.zeros(self.n ** 2, np.uint8)
        red[list(self.targets)] = 1
        red = red.reshape(self.n, self.n)
        count, labels = cv2.connectedComponents(red, connectivity=4)
        for label in range(1, count):
            ship = labels == label
            area = cv2.dilate(ship.astype(np.uint8), np.ones((3, 3), np.uint8))
            ring = (area != 0) & (red == 0)
            yield ship.ravel(), ring.ravel()


def parse_map(image: np.ndarray, level: int) -> HitMap:
    """只按绘图时的投影读取红格。输出图坐标不直接发送到设备。"""
    image = normalize(image)
    if detect_level(image) != level:
        raise ValueError(f'结果图标题与当前 {level} 号海域不符或无法辨认。')
    n = LEVEL_GRID_SIZES[level]
    entry = read_level_entry(level)
    if not entry or entry['n'] != n:
        raise ValueError(f'缺少 {level} 号海域的网格校准数据。')
    quad = np.float32(entry['quad']) * (np.array([1280, 720]) / entry['image_size'])
    matrix = cv2.getPerspectiveTransform(
        np.float32([[0, 0], [n, 0], [n, n], [0, n]]), quad.astype(np.float32))
    centers = _project(matrix, _grid(n))
    edges = _edges(matrix, n, .5)
    red = cv2.inRange(image, (0, 0, 215), (50, 50, 255))
    white = cv2.inRange(image, (200, 200, 200), (255, 255, 255))
    kernel = np.ones((5, 5), np.uint8)
    if (cv2.dilate(white | red, kernel)[edges] > 0).mean(axis=1).min() < .80:
        raise ValueError('结果图网格与校准点位不匹配，无法确定红格行列。')
    outlines = (cv2.dilate(red, kernel)[edges] > 0).mean(axis=1)
    # 相邻格可能共用红边，必须同时看到格内的半透明红色填充。
    b, g, r = cv2.split(image)
    fill = cv2.subtract(r, cv2.max(b, g)) > 40
    targets = tuple(i for i, (x, y) in enumerate(centers)
                    if outlines[i] > .8 and fill[y-7:y+8, x-10:x+11].mean() > .8)
    expected = sum(SUBMARINES[level])
    if len(targets) != expected:
        raise ValueError(f'读到 {len(targets)} 个红格，预期 {expected} 个，请检查结果图是否完整。')
    return HitMap(level, n, targets, centers)


def _closed_centers(image):
    """未翻开的菱形有明亮闭合的白边。过滤浪花、按钮和同一格的内外轮廓。"""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    contours, _ = cv2.findContours(cv2.inRange(gray, 165, 255), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    centers = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if not (160 < x and x + w < 1120 and 44 < w < 114 and 28 < h < 92 and 1.08 < w / h < 1.9):
            continue
        if not .4 < cv2.contourArea(contour) / (w * h) < .59:
            continue
        corners = cv2.approxPolyDP(contour, .05 * cv2.arcLength(contour, True), True)
        if len(corners) != 4 or not cv2.isContourConvex(corners):
            continue
        cx, cy = x + w / 2, y + h / 2
        if all(abs(cx - px) + abs(cy - py) > 12 for px, py in centers):
            centers.append((cx, cy))
    return np.asarray(centers)


@dataclass
class Board:
    centers: np.ndarray
    edges: tuple[np.ndarray, np.ndarray]

    def covered(self, image: np.ndarray) -> np.ndarray:
        """只统计窄白边，滤掉上浮艇身和水花形成的大片反光。"""
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        kernel = np.ones((5, 5), np.uint8)
        thin = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
        lines = ((gray >= 175) & (thin >= 55)).astype(np.uint8)
        edges = cv2.dilate(lines, kernel)[self.edges]
        return edges.mean(axis=1) >= .72


def ship_icons(image, level):
    """左侧每艘潜艇上浮后，对应的白色图标会变暗。只采样各型号共有的艇身。"""
    gray = cv2.cvtColor(image[:, 27:90], cv2.COLOR_BGR2GRAY)
    return np.array([(gray[y:y+18] > 190).mean() > .5
                     for y in range(268, 268 + 36 * len(SUBMARINES[level]), 36)])


def _fit_board(observed, hits, candidates):
    """以白格相对校准图的位移投票确定行列，再拟合实时透视投影。"""
    delta = observed[:, None] - hits.reference[candidates]
    dx, dy = np.rint(delta).reshape(-1, 2).astype(int).T
    votes = np.zeros((361, 481), np.float32)
    valid = (abs(dx) <= 240) & (abs(dy) <= 180)
    np.add.at(votes, (dy[valid] + 180, dx[valid] + 240), 1)
    # 允许透视变化引起的小幅偏差。若相差一行或一列的两个解同样可信就停止。
    votes = cv2.boxFilter(votes, -1, (33, 33), borderType=cv2.BORDER_CONSTANT)
    votes = cv2.GaussianBlur(votes, (21, 21), 4)
    _, peak, _, (x, y) = cv2.minMaxLoc(votes)
    cv2.circle(votes, (x, y), 28, 0, -1)
    if votes.max() >= peak * .98:
        raise ValueError('棋盘行列存在多个可能的位置，请完整显示网格。')
    distance = np.linalg.norm(delta - [x - 240, y - 180], axis=2)
    good = distance.min(axis=1) < 22
    ids = candidates[distance[good].argmin(axis=1)]
    if len(ids) < 4 or good.sum() < len(observed) - max(1, int(len(observed) * .06)):
        raise ValueError('实时格子与结果图无法一一对应。')
    matches = observed[good]
    grid = _grid(hits.n)
    if len(ids) >= 6:
        matrix, mask = cv2.findHomography(grid[ids], matches, cv2.RANSAC, 4)
        if matrix is None or mask.mean() < .90:
            raise ValueError('实时棋盘投影不稳定。')
        # 艇身反光偶尔形成额外的菱形轮廓。投影拟合剔除的点不再参与中心校验。
        inliers = mask.ravel().astype(bool)
        ids, matches = ids[inliers], matches[inliers]
    else:
        shift = np.median(matches - hits.reference[ids], axis=0)
        matrix, _ = cv2.findHomography(grid, hits.reference + shift)
    if len(set(ids)) != len(ids):
        raise ValueError('多个轮廓对应同一格，请等待动画结束。')
    centers = _project(matrix, grid)
    if np.any(np.linalg.norm(centers[ids] - matches, axis=1) > 7):
        raise ValueError('格子中心与实测位置偏差过大。')
    return Board(centers, _edges(matrix, hits.n, .43))


def locate_board(image: np.ndarray, hits: HitMap) -> Board:
    """残局按剩余潜艇长度排除已上浮区域，避免用整盘白格数量判断能否续跑。"""
    observed = _closed_centers(image)
    if len(observed) < 4:
        raise ValueError('可见白格不足，无法定位棋盘。')
    if len(observed) >= hits.n**2 // 2:
        return _fit_board(observed, hits, np.arange(hits.n**2))

    icons = ship_icons(image, hits.level)
    sizes = np.array(sorted(SUBMARINES[hits.level], reverse=True))
    sunk = sorted(sizes[~icons])
    ships = list(hits.ships())
    if not sunk or not icons.any():
        raise ValueError('剩余白格与左侧潜艇图标不符，请检查棋盘是否被遮挡。')
    solutions = []
    # 同长度的潜艇可能有多艘。逐一验证各布局，只有唯一解才允许点击。
    for done in combinations(range(len(ships)), len(sunk)):
        if sorted(ships[i][0].sum() for i in done) != sunk:
            continue
        available = np.ones(hits.n**2, dtype=bool)
        for i in done:
            hull, ring = ships[i]
            available &= ~(hull | ring)
        if available.sum() < len(observed) - max(1, int(len(observed) * .06)):
            continue
        try:
            board = _fit_board(observed, hits, np.flatnonzero(available))
        except ValueError:
            continue
        covered = board.covered(image)
        if (covered & ~available).any():
            continue
        # 已翻开的浅水格可能因白色浪花被 covered 误判为闭合，不能直接用 covered 总数比对；
        # 只要求实测到的闭合白格都被 covered 认可（允许极少数边缘误差）。
        distances = np.linalg.norm(
            observed[:, None, :].astype(np.float32) - board.centers[None, :, :].astype(np.float32),
            axis=2,
        )
        nearest = distances.argmin(axis=1)
        matched = distances.min(axis=1) <= 8
        if matched.mean() < 0.94 or not covered[nearest[matched]].all():
            continue
        if all(covered[hull].any() == (i not in done) for i, (hull, _) in enumerate(ships)):
            solutions.append(board)
    if len(solutions) != 1:
        raise ValueError('无法根据剩余白格和潜艇图标唯一定位，请完整显示棋盘。')
    return solutions[0]
