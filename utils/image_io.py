"""由 Python 处理文件路径，避免 Windows 上 OpenCV 无法打开中文文件名。"""
from pathlib import Path

import cv2
import numpy as np


def read_image(path: str | Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    data = np.frombuffer(Path(path).read_bytes(), dtype=np.uint8)
    img = cv2.imdecode(data, flags) if data.size else None
    if img is None:
        raise ValueError(f"无法解码图片：{path}")
    return img


def write_image(path: str | Path, img: np.ndarray) -> None:
    path = Path(path)
    ok, buf = cv2.imencode(path.suffix or ".png", img)
    if not ok:
        raise RuntimeError(f"无法保存图片：{path}")
    path.write_bytes(buf.tobytes())
