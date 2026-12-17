# BoomBeachSonarAuto · 海岛奇兵声呐助手

用 ADB 读取安卓模拟器画面，用 OpenCV 识别海域和棋盘。支持《海岛奇兵》**国际服中文界面**（`com.supercell.boombeach`）的 1 至 50 号海域，暂不支持国服。

程序可以自动识别当前海域编号、在弱网下探索潜艇位置、生成带红格的命中可视化图片，再恢复普通网络按图自动点击，等待胜利后点击继续进入下一关，循环执行。另附桌面控制台、独立点击窗口、离线预览以及模板/点位/网络调试工具。

[下载当前版本 ZIP](https://github.com/lxfj/BoomBeach/archive/refs/heads/main.zip) · [独立点击教程](AUTO_CLICK.md) · [配置、校准和调试](docs/REFERENCE.md) · [非商业许可](LICENSE)

> 本项目仅用于图像识别、自动化流程和个人学习研究。使用前请确认不会违反目标应用的用户协议或平台规则。完整流程会临时改变游戏的网络状态并实际消耗声呐道具，请先用离线试跑确认环境，并自行承担使用风险。

## 功能特性

- **自动识别海域**：读取画面顶部的「X号海域」标题，无需手动修改 `main.py` 的关卡编号。
- **支持 1–50 号海域**：前 10 关使用各自的网格边长与潜艇长度配置，第 11–50 关复用默认配置，可在 `config.py` 中扩展。
- **弱网探索**：通过 root ADB 按游戏 UID 控制 DROP 弱网 / REJECT 断网，结合潜艇搜索策略减少探测次数，并回退逐格扫描兜底。
- **命中可视化**：探索完成后在 `outputs/hit_map_level_<N>.png` 输出红格命中图。
- **自动点击与胜利循环**：恢复普通网络后按红格逐格点击，自动处理潜艇上浮、等待胜利徽章，并点击继续进入下一关，直到 50 号海域或出错停止。
- **误判自愈**：探测结果被误判时，自动点击会发现实际为空的格子，随后修正命中图、继续补探剩余格子并重新点击，无需人工介入。
- **多种入口**：命令行 `main.py`、桌面控制台 `gui.py`（连续运行 + 进度条/日志/结果预览）、独立点击窗口 `auto_gui.py`。
- **离线试跑与测试**：无需连接设备即可预览识别与点击顺序，附带离线回放与单元测试。

## 界面预览

| 游戏主界面（活动入口） | 桌面控制台 |
| --- | --- |
| ![游戏主界面，右侧可见活动入口](docs/images/home.png) | ![控制台识别出 7 号海域后可以开始探索](docs/images/console.png) |

## 运行前提

- Windows 10/11（`.cmd` 启动器与原生恢复对话框仅支持 Windows；其他系统可直接使用命令行）。
- Python 3.10 或更高版本（教程使用 Python 3.13）。
- 命令行可用的 `adb`（Android SDK Platform-Tools）。
- 安卓模拟器已开启 ADB 调试，建议分辨率 **1280 × 720**、横屏、游戏为**中文界面**。
- 已安装《海岛奇兵》**国际服**客户端（`com.supercell.boombeach`）。
- 完整探索需要设备支持 `adb root` 以及兼容的网络控制能力（iptables `owner` 或 x86_64 UID eBPF 兼容模式）；不兼容时程序会报错并停止。
- 首次使用请先完成[离线试跑](#离线试跑)，确认安装无误。

## 安装

1. 在 Windows 上安装 [Python 3.10 或更高版本](https://www.python.org/downloads/windows/)。安装后重新打开 PowerShell，输入 `python --version` 确认版本。
2. 下载并解压上面的 ZIP（或使用下面的 Git 命令）。打开能看到 `requirements.txt` 和 `main.py` 的文件夹，在资源管理器地址栏输入 `powershell` 并回车。
3. 依次运行下面的命令。它们会在项目内创建独立环境，两个启动器都能找到它，无需手动激活。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

<details>
<summary>已安装 Git，也可以用命令下载</summary>

```powershell
git clone https://github.com/lxfj/BoomBeach.git
Set-Location BoomBeach
```

然后从上面的第 3 步继续。下文命令都在项目根目录运行。

</details>

## 离线试跑

不需要安装 ADB 或启动模拟器。先识别随项目附带的棋盘，再用配套的测试命中图生成点击预览。

```powershell
.\.venv\Scripts\python.exe detect_level.py --image save_points/imgs/7.png
.\.venv\Scripts\python.exe auto_click.py --screen save_points/imgs/7.png --map docs/images/demo-map-7.png --preview preview-7.png
```

- 第一条应输出 `7`。
- 第二条应显示「7 号海域 · 19 个红格 · 跳过 0 格 · 待点击 19 格」和「预览完成，未发送点击。」。
- 打开项目目录中新生成的 `preview-7.png`，黄圈数字就是点击顺序。重复运行时请换一个输出文件名，或省略 `--preview preview-7.png`。

| [示例命中图](docs/images/demo-map-7.png) | [独立窗口预览](docs/images/preview.png) |
| --- | --- |
| ![7 号海域测试命中图，红格表示目标位置](docs/images/demo-map-7.png) | ![独立点击窗口在棋盘上标出 19 个黄圈](docs/images/preview.png) |

示例使用离线测试数据。不同场次的同一海域可能有不同布局，**不要把示例图或旧图用于实机点击**。

## 连接模拟器

1. 开启模拟器的 ADB 调试，记下当前实例的端口。建议将游戏设为中文、横屏 **1280 × 720**，重启后以实际截图尺寸为准。
2. 如果命令行找不到 `adb`，下载 [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools?hl=zh-cn)，解压后将含 `adb.exe` 的文件夹加入用户环境变量 `Path`，重新打开 PowerShell。
3. 以下命令使用项目默认地址 `127.0.0.1:5559`。如果端口不同，将示例和控制台「设备地址」一起改成实际值，点「保存配置」；命令行主程序读取 `config.py` 中的 `ADB_SERIAL`。

```powershell
adb version
adb connect 127.0.0.1:5559
adb devices
adb -s 127.0.0.1:5559 shell id -u
```

- `adb devices` 中，目标地址右侧应显示 `device`。
- `id -u` 返回 `0` 表示当前 ADB shell 已有 root 权限；返回 `2000` 仍可截图和识别。完整探索启动时会尝试 `adb root`，失败就停止。
- 进入声呐活动，等顶部显示完整的「X号海域」，用下面的命令核对设备和画面，输出应与游戏中的数字一致。

```powershell
.\.venv\Scripts\python.exe detect_level.py --serial 127.0.0.1:5559
```

## 使用教程

### 开始前检查

- 关闭游戏内弹窗和项目自带的调试工具窗口。
- 保持顶部完整标题、左侧潜艇图标和整个棋盘同时可见。
- 选中右下角**蓝色单发道具**，确认它带有白色边框。
- 运行期间不要拖动棋盘、切换分辨率或手动点击游戏。

### 方式一：命令行主流程（推荐先跑单关）

在当前海域棋盘上启动。程序会识别编号、弱网探索并保存命中图，恢复普通网络后按图点击，确认胜利后停止：

```powershell
.\.venv\Scripts\python.exe main.py --no-next
```

确认单关运行正常后，可以连续处理多个海域。每关胜利后程序会自动点击继续进入下一号海域，直到 50 号海域或出错停止：

```powershell
.\.venv\Scripts\python.exe main.py
```

<details>
<summary>用命令行核对指定编号</summary>

以下命令任选一条。`--level 7` 会核对起始编号，无法跳关；如果画面编号与指定值不同，程序会停止并提示核对。

```powershell
# 确认当前为 7 号海域后连续运行
.\.venv\Scripts\python.exe main.py --level 7

# 只处理当前的 7 号海域
.\.venv\Scripts\python.exe main.py --level 7 --no-next
```

</details>

> **提示**
> - 单关模式（`--no-next`）同样会执行自动点击并消耗道具；如果起始画面已经显示胜利，程序可能先进入下一海域。首次运行请从尚未结算的棋盘开始。
> - 弱网探测阶段游戏可能弹出「连接中断 / 重试」对话框，这是探测流程的正常现象，脚本会自动点击重试并继续，**请勿手动操作模拟器**。
> - 运行日志写入 `_debug/logs/bbma.log`，命中图保存在 `outputs/hit_map_level_<编号>.png`。

### 方式二：用控制台连续运行（`start_gui.cmd`）

1. 双击 `start_gui.cmd` 打开控制台。核对「设备地址」，在声呐活动界面点「自动识别」读取「当前海域」；识别失败时先检查顶部中文标题，也可以手动填写编号（1–50）。切换设备或关卡后需要重新识别或确认编号。
2. 核对编号后，可以停留在棋盘上，也可以返回[能看到活动入口的游戏主界面](docs/images/home.png)。确保调试工具已关闭，点「保存并开始探索」。
3. 在「运行日志」标签页查看进展，底部进度条显示已确认潜艇、探测次数、最坏剩余和总运行时间。每关胜利后程序会点击继续，连续运行直到 50 号海域或出错。
4. 完成后切到「结果预览」查看最后一关结果，点「打开结果目录」查看各关命中图，点「打开日志目录」查看日志。

控制台里的「保存配置」会把设备地址和日志级别写入 `config.py`。如果只想保存配置而不开始探索，点「保存配置」即可；「保存并开始探索」默认连续运行，单关请使用上面的命令行。

控制台还提供三个调试/校准入口：「截图与模板工具」「人工点位校准」「网络诊断工具」。使用前请先关闭它们，再启动探索，避免多个程序同时操作模拟器。

### 方式三：已有本局命中图，只预览或点击（`start_auto.cmd`）

确认主流程已经退出、游戏联网正常。双击 `start_auto.cmd`，独立窗口会按屏幕编号查找 `outputs/hit_map_level_7.png` 这样的文件。核对黄圈和本局命中图后，点「按预览自动点击」。独立窗口只处理当前一张图，不会探索、不修改网络设置，也不会自动进入下一关。详见 [AUTO_CLICK.md](AUTO_CLICK.md)。

### 工作流程说明

1. **识别海域**：读取顶部「X号海域」标题，必要时自动从主界面或胜利画面进入活动详情页。
2. **弱网探索**：开启 DROP 弱网后点击候选格，借助客户端预览观察该格反馈，再通过 REJECT 断网触发重试并丢弃暂存请求；策略根据命中/未命中逐步确认全部潜艇位置。
3. **生成命中图**：探索完成后保存 `outputs/hit_map_level_<N>.png`。
4. **自动点击**：恢复普通网络，按红格逐格点击（自动跳过已翻开的格子），等待并确认胜利画面；如果某个红格实际是空格，会自动修正命中图并补探剩余格子。
5. **进入下一关**：点击胜利画面继续，等待下一号海域标题出现后进入下一轮循环。

### 停止和恢复

- **命令行**可按 `Ctrl+C` 中止，等待清理结束。**控制台**关闭时会等待正在执行的任务结束，关窗口不会立即停止点击。
- **独立点击窗口**点「停止」即可取消等待或阻止后续点击；已发出的点击无法撤销。
- 如果提示「人工恢复网络」，先核对游戏状态。选择「是」会尝试清理网络规则并复查，恢复联网可能提交尚未完成的操作并消耗道具；选择「否」可能保留弱网。若游戏仍无法联网，结束任务后用控制台「网络诊断工具」检查状态，见[网络恢复](docs/REFERENCE.md#网络恢复)。

## 常见问题

| 现象 | 优先检查 |
| --- | --- |
| 双击窗口闪退、缺少 `cv2` 或 `PyQt6` | 在项目目录重新执行安装步骤。运行 `.\.venv\Scripts\python.exe gui.py` 可直接看到报错。 |
| 设备显示 `offline` 或连接超时 | 确认模拟器实例、调试开关和端口，重新执行 `adb connect` 和 `adb devices`。 |
| 海域未识别、开始按钮呈灰色 | 保持中文标题完整，等动画结束再点「自动识别」。编号须在 1 至 50 之间。 |
| 提示找不到命中图 | 新下载的项目没有本局结果。先用离线示例，或运行主流程。独立窗口不会生成命中图。 |
| 网格不匹配、点击位置偏移 | 恢复 1280 × 720 横屏，检查视角和遮挡，再按[校准说明](docs/REFERENCE.md#点位校准)检查四角。 |
| 出现「连接中断 / 重试」弹窗 | 弱网探测阶段的正常现象，脚本会自动点击重试；运行期间不要手动干预。 |
| 自动点击提示实际未命中 / 未确认命中 | 程序会尽量自动修正命中图并补探；若仍失败，查看 `_debug/logs/bbma.log` 和 `_debug/screenshots/run_debug/`，核对已翻开的格子，避免重复点击。 |
| 提示需要人工恢复网络 | 核对游戏状态后按上文「停止和恢复」处理，或使用控制台「网络诊断工具」。 |

每关结果保存在 `outputs/hit_map_level_<编号>.png`。同号结果可能被覆盖，需要保留时请先另存。分享日志或截图前请检查其中的设备和账号信息。

## 项目结构

```text
.
├── main.py                    # 主流程：自动识别、弱网探索、自动点击并循环下一关
├── auto_click.py              # 命中图解析、预览与自动点击执行
├── auto_gui.py                # 独立点击窗口（start_auto.cmd 启动）
├── gui.py / gui_worker.py     # 桌面控制台及其独立任务进程（start_gui.cmd 启动）
├── detect_level.py            # 读取「X号海域」标题
├── config.py                  # ADB、包名、路径、海域网格与潜艇配置
├── take_screenshot.py         # 截图小工具（默认保存为 save_points/imgs/14.png）
├── start_auto.cmd             # 启动独立点击窗口
├── start_gui.cmd              # 启动桌面控制台
├── requirements.txt           # Python 依赖
├── template/                  # 模板匹配所需图片
├── save_points/
│   ├── points.py / points.json# 点位读写与人工校准点位数据
│   └── imgs/                  # 海域截图（标题识别与校准用）
├── utils/
│   ├── adb_control.py         # ADB 封装、手势、应用启动与网络控制
│   ├── uid_network.py / uid_bpf.py / native/  # UID 规则与 eBPF 兼容模式
│   ├── sonar_board.py         # 棋盘定位、红格解析与格子覆盖判断
│   ├── diamond_hit.py         # 点击前后画面比较与命中判断
│   ├── hit_map.py             # 命中矩阵绘制为结果图
│   ├── submarine_strategy.py  # 潜艇搜索策略
│   ├── probe_protocol.py      # 单次弱网探测状态机
│   └── 其他工具模块（图像读写、模板匹配、日志、进度等）
├── _debug/                    # 调试工具与运行日志/截图
│   ├── debug_gui.py           # 截图与模板工具
│   ├── point_editor.py        # 人工点位校准工具
│   ├── weak_network_gui.py    # 网络诊断工具
│   ├── logs/                  # 运行日志（bbma.log 等）
│   └── screenshots/           # 调试图与点击前后截图
├── tests/                     # 离线单元测试与测试夹具
├── docs/                      # 参考文档与图片
├── outputs/                   # 各海域命中可视化结果图
├── AUTO_CLICK.md              # 独立点击窗口使用说明
├── README.md                  # 本教程
└── LICENSE                    # 非商业许可
```

## 更多文档与测试

- [AUTO_CLICK.md](AUTO_CLICK.md)：独立点击窗口、离线预览、等待新图与命令行点击。
- [docs/REFERENCE.md](docs/REFERENCE.md)：常用配置、模板与点位校准、网络恢复和调试工具。
- 离线回归测试（不需要连接设备）：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
```

测试会模拟连接失败、超时和命中误判等情况，以末尾的 `OK` 或 `FAILED` 判断结果。测试通过不代表当前游戏版本的模板和模拟器权限已经过实机验证。

## 许可与说明

Copyright (c) 2026 GameMainKH。项目仅允许非商业用途，完整版权声明、许可条件和免责声明见 [LICENSE](LICENSE)。

> 本项目仅用于图像识别、自动化流程和个人学习研究。使用前请确认不会违反目标应用的用户协议或平台规则。请自觉在24小时后删除。
> 建议有 Python 或自动化工具开发基础的人员使用，使用本软件的风险完全由用户自行承担，作者不对任何直接或间接损失承担责任。
