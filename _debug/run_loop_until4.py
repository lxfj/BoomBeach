"""实机临时验证脚本：自动循环 3、4 号海域，到 4 号海域胜利后停止。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main

main.MAX_LEVEL = 4
print("自动验证结束，命中图：", main.run())
