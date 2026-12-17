# 配置、校准和调试

[返回使用教程](../README.md) · [独立点击教程](../AUTO_CLICK.md)

下文的路径均以项目根目录为起点。通常只需要在控制台里保存设备地址和日志级别。需要编辑 [config.py](../config.py) 时，先关闭正在运行的任务，修改后重新打开窗口。

## 常用配置

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `ADB_SERIAL` | `127.0.0.1:5559` | ADB 设备序列号或模拟器连接地址 |
| `ADB_EXECUTABLE` | `adb` | ADB 命令或可执行文件路径 |
| `GAME_PACKAGE_NAME` | `com.supercell.boombeach` | 国际服游戏包名 |
| `TEMPLATE_DIR` | `template/` | 模板图片目录 |
| `SCREENSHOT_DIR` | `_debug/screenshots/` | 截图和运行调试图保存目录 |
| `LOG_FILE` | `_debug/logs/bbma.log` | 主流程日志文件路径 |
| `OUTPUT_DIR` | `outputs/` | 命中可视化图片输出目录 |
| `LEVEL_GRID_SIZES` | `1: 3` 到 `50: 10` | 各海域对应的菱形网格边长 |
| `SUBMARINES` | `1` 到 `50` | 各海域潜艇长度列表 |
| `USE_SAVED_POINTS` | `True` | 是否优先使用 `save_points/points.json` 中的人工点位 |
| `SAVED_POINTS_FILE` | `save_points/points.json` | 固定点位 JSON 文件 |
| `DEFAULT_MATCH_THRESHOLD` | `0.85` | 默认模板匹配阈值 |
| `DEFAULT_TEMPLATE_SHAPE_WEIGHT` | `0.9` | 模板形状相似度权重 |
| `DEFAULT_TEMPLATE_SHAPE_POWER` | `3.0` | 模板形状相似度放大系数 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

### 启动器与环境

- `start_gui.cmd` 优先使用项目内的 `.venv`，否则调用系统的 `python`。
- `start_auto.cmd` 依次检查项目内、上一级目录的 `.venv` 和系统的 `python`。若两个窗口的依赖不一致，在项目内按[安装步骤](../README.md#安装)统一环境。
- 如果无法把 `adb.exe` 加入 `Path`，可在 `config.py` 将 `ADB_EXECUTABLE` 改为实际路径，例如 `r"C:\platform-tools\adb.exe"`。在 PowerShell 中单独检查时也应使用对应的完整路径。
- macOS 和 Linux 可用 `python3 -m venv .venv` 创建环境，执行 `source .venv/bin/activate` 后使用 `python -m pip install -r requirements.txt`。将教程中的 `.\.venv\Scripts\python.exe` 换成 `python`。批处理启动器和命令行的原生恢复对话框仅适用于 Windows。

## 截图与模板

1. 在控制台点「截图与模板工具」，然后点「连接/刷新截图」。使用「保存完整截图」先确认截图尺寸。部分模拟器报告的显示尺寸与横屏截图宽高相反。
2. 左键单击可标点，也可以输入 X、Y 坐标定位。拖选目标区域后点「保存 ROI」保存选区。右键点标记可移除标记，右键点空白处可清除选区。
3. 备份原始模板。替换时保持同一分辨率，选稳定的图案，避开倒计时、动画和动态文字。

| `template/` 中的图片 | 用途 |
| --- | --- |
| `activity_button.png` | 游戏主界面的活动入口 |
| `sonar_pic_alive.png` | 活动列表中的声呐卡片 |
| `login.png`、`quit_activity.png` | 登录按钮和活动退出按钮 |
| `retry.png`、`retry_legacy.png` | 不同样式的重试按钮 |
| `win.png` | 胜利徽章，帮助判断是否可以继续 |
| `ship.png`、`qnet_button_off.png` | 保留的旧模板，当前主流程不依赖它们 |

声呐卡片在列表中的位置会变化。`SONAR_ENTRY_USE_IMAGE = True` 时，程序按 `SONAR_ENTRY_THRESHOLD` 匹配图案，按 `SONAR_ENTRY_CLICK_OFFSET = (110, 95)` 从图案中心向右和向下定位箭头。若只露出部分按钮，会微调列表并重新识别。

`ACTIVITY_SCROLL_DISTANCE` 控制单次滑动距离，`ACTIVITY_SCROLL_MAX_SWIPES` 限制向下寻找的次数，反向最多两倍。滚动后用 `ACTIVITY_SCROLL_SETTLE_SECONDS` 等待画面稳定。需要恢复固定坐标时，设置 `SONAR_ENTRY_USE_IMAGE = False` 并核对 `ACTIVITY_LIST_SWIPE` 和 `ACTIVITY_DETAIL_POINT`。

## 点位校准

当点击位置整体偏移或外框不准时，先恢复默认视角、1280 × 720 和原版基地皮肤。排除遮挡后仍有偏差，再调整点位。

1. 备份 `save_points/points.json` 和目标截图。打开对应海域，保持默认视角，用截图工具将完整画面保存到 `save_points/imgs/<编号>.png`。特别注意，`take_screenshot.py` 原始保存目标固定为 `14.png`，直接运行可能覆盖该文件。
2. 打开控制台的「人工点位校准」，选中海域，检查四角是否落在最外层菱形的顶、右、底、左四个顶点。
3. 拖动四角后点「按四角重算」，再调整偏离格子中心的点。点「保存当前图」，关闭调试窗口。
4. 用新截图运行 `detect_level.py --image` 核对标题。已有同局结果图时，按[离线预览步骤](../AUTO_CLICK.md#先看一遍离线示例)检查黄圈是否准确。

标题识别使用 `save_points/imgs/1.png` 至 `10.png` 中的字形，替换时要保留完整的中文标题。部分高编号图片复用了 14 号海域的网格，识别器读取画面中的标题，输出可能和文件名不同。

默认探索优先读取人工点位，缺失或数量不匹配时尝试识别网格。独立点击解析命中图仍需要 `points.json` 中对应海域的校准数据。

### 海域范围

[config.py](../config.py) 用 `MAX_LEVEL` 限制编号，用 `LEVEL_GRID_SIZES` 保存网格边长。前 10 关使用 `SPECIAL_SUBMARINES`，第 11 至 50 关使用 `DEFAULT_SUBMARINES`。若扩展范围，需同时核对编号上限、网格边长、潜艇长度、标题识别与点位数据。现有标题识别器最多读取两位数字。

## 网络恢复

完整探索依赖模拟器支持的 root ADB shell 和网络控制功能。缺少 `owner` 支持时，项目会尝试 x86_64 模拟器的 UID eBPF 兼容模式。不兼容时请查看日志，离线预览不需要这些条件。

正常结束时程序会尝试清理游戏网络规则。如果任务异常中断并提示仍有待处理请求，重新联网可能消耗道具。核对游戏状态后再决定是否恢复。

- 控制台或 Windows 命令行出现恢复对话框时，选择「是」会尝试清除并检查规则，不会启动或点击游戏。选择「否」时弱网可能仍然存在。
- 如果主任务已经退出，且确认需要恢复普通网络，在控制台打开「网络诊断工具」，核对设备地址。按需勾选「记录完整规则诊断（较慢）」，依次点「关闭断网(REJECT)」和「关闭弱网(DROP)」，等待每一步完成。检查窗口提示和 `_debug/logs/weak_network_gui.log`。
- 如提示清理失败，确认连接状态、设备地址和 root 权限。恢复前不要重复启动任务。

## 脚本与输出

| 文件或目录 | 用途 |
| --- | --- |
| `gui.py`、`gui_worker.py`、`main.py` | 控制台、独立任务进程和主流程 |
| `detect_level.py`、`auto_gui.py`、`auto_click.py` | 海域识别、独立窗口和预览点击 |
| `utils/sonar_board.py`、`utils/diamond_centers.py` | 棋盘定位、红格解析和菱形网格中心 |
| `utils/diamond_hit.py`、`utils/hit_map.py` | 比较点击前后画面、生成[结果图](images/hit_map_level_18.png) |
| `utils/submarine_strategy.py`、`utils/probe_protocol.py` | 潜艇搜索策略和单次探测状态 |
| `utils/adb_control.py`、`utils/uid_network.py` | 设备操作和游戏网络状态管理 |
| `outputs/` | 按海域编号保存的命中图 |
| `_debug/screenshots/run_debug/` | 点击前后截图、匹配调试图 |
| `_debug/logs/bbma.log` | 主流程日志 |

控制台中的三个工具也可以分别从 PowerShell 启动。使用后先退出工具，再启动主流程。

```powershell
.\.venv\Scripts\python.exe _debug/debug_gui.py
.\.venv\Scripts\python.exe _debug/point_editor.py
.\.venv\Scripts\python.exe _debug/weak_network_gui.py
```

**注意**，`_debug/probe_check_empty.py`、`_debug/run_level5_resume.py`、`_debug/run_level6_resume.py`、`_debug/run_level9_resume.py` 和 `_debug/run_loop_until4.py` 用于特定场次的实机验证。它们含固定格子、历史记录或关卡上限，不能作为通用续跑入口。`run_loop_until4.py` 在导入时也会启动任务。日常使用请从[主教程](../README.md)选择入口。

## 离线回归测试

以下命令使用仓库里的样本和模拟设备，不需要连接游戏。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
```

测试会模拟连接失败、超时和命中误判等情况。以末尾的 `OK` 或 `FAILED` 判断结果。测试通过不代表当前游戏版本的模板和模拟器权限已经过实机验证。
