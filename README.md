# BoomBeachSonarAuto · 海岛奇兵声呐助手

用 ADB 读取安卓模拟器画面，用 OpenCV 识别海域和棋盘。支持《海岛奇兵》**国际服中文界面**（`com.supercell.boombeach`）的 1 至 50 号海域，暂不支持国服。

[下载当前版本 ZIP](https://github.com/lxfj/BoomBeach/archive/refs/heads/main.zip) · [独立点击教程](AUTO_CLICK.md) · [配置、校准和调试](docs/REFERENCE.md) · [非商业许可](LICENSE)

| 你想做什么 | 从哪里开始 | 会操作游戏吗 |
| --- | --- | --- |
| 检查安装、看预览效果 | [离线试跑](#离线试跑) | 不连接设备 |
| 读取当前海域编号 | `detect_level.py` 或控制台的「自动识别」 | 只截图 |
| 先跑一关 | `main.py --no-next` | 会探索和点击，胜利后停止 |
| 连续处理多个海域 | 双击 `start_gui.cmd` | 点「保存并开始探索」后连续运行 |
| 已经有本局的命中图 | 双击 `start_auto.cmd` | 先预览，确认后点击 |

> **第一次建议先离线试跑。** 完整流程会临时改变游戏的网络状态，并实际消耗道具。`--no-next` 只限制关数。完整流程已经包含点击步骤，请勿同时运行独立点击任务。

## 安装

1. 在 Windows 上安装 [Python 3.10 或更高版本](https://www.python.org/downloads/windows/)。本教程使用 Python 3.13。安装后重新打开 PowerShell，输入 `python --version` 确认版本。
2. 下载并解压上面的 ZIP。打开能看到 `requirements.txt` 和 `main.py` 的文件夹，在资源管理器地址栏输入 `powershell` 并回车。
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

第一条应输出 `7`。第二条应显示「19 个红格 · 跳过 0 格 · 待点击 19 格」和「预览完成，未发送点击」。打开项目目录中的 `preview-7.png`，黄圈数字就是点击顺序。重复运行时换个输出文件名，或省略 `--preview preview-7.png`。

| [示例命中图](docs/images/demo-map-7.png) | [独立窗口预览](docs/images/preview.png) |
| --- | --- |
| ![7 号海域测试命中图，红格表示目标位置](docs/images/demo-map-7.png) | ![独立点击窗口在棋盘上标出 19 个黄圈](docs/images/preview.png) |

示例使用离线测试数据。不同场次的同一海域可能有不同布局，**不要把示例图或旧图用于实机点击**。

## 连接模拟器

1. 开启模拟器的 ADB 调试，记下当前实例的端口。建议将游戏设为中文、横屏 **1280 × 720**，重启后以实际截图尺寸为准。
2. 如果命令行找不到 `adb`，下载 [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools?hl=zh-cn)，解压后将含 `adb.exe` 的文件夹加入用户环境变量 `Path`，重新打开 PowerShell。
3. 以下命令使用项目默认地址 `127.0.0.1:5559`。如果端口不同，将示例和控制台「设备地址」一起改成实际值，点「保存配置」。命令行主程序也会读取 [config.py](config.py) 中的 `ADB_SERIAL`。

```powershell
adb version
adb connect 127.0.0.1:5559
adb devices
adb -s 127.0.0.1:5559 shell id -u
```

- `adb devices` 中，目标地址右侧应显示 `device`。
- `id -u` 返回 `0` 表示当前 ADB shell 已有 root 权限。返回 `2000` 仍可截图和识别。完整探索需要 root 和兼容的网络控制功能，启动时会尝试 `adb root`，失败就停止。
- 进入声呐活动，等顶部显示完整的「X号海域」。用下面的命令核对设备和画面，输出应与游戏中的数字一致。

```powershell
.\.venv\Scripts\python.exe detect_level.py --serial 127.0.0.1:5559
```

## 开始探索

先关闭弹窗和调试窗口，保持完整棋盘与左侧潜艇图标可见，选中右下角**蓝色单发道具**，确认它带有白色边框。运行期间不要拖动棋盘、切换分辨率或手动点击。

### 先跑一关

在当前海域棋盘上启动。程序会识别编号、探索并保存命中图，恢复普通网络后按图点击，确认胜利后停止。

```powershell
.\.venv\Scripts\python.exe main.py --no-next
```

**单关模式也会消耗道具。** 如果起始画面已经显示胜利，程序可能先进入下一海域。首次运行请从尚未结算的棋盘开始。

### 用控制台连续运行

1. 双击 `start_gui.cmd`。核对「设备地址」和「当前海域」。切换设备或关卡后，点「自动识别」。若识别失败，先检查标题，也可以手动填入当前编号。
2. 核对编号后，可以停留在棋盘上，也可以返回[能看到活动入口的游戏主界面](docs/images/home.png)。关闭调试工具，点「保存并开始探索」。
3. 在「运行日志」和底部进度条查看进展。每关胜利后程序会点击继续，直到 50 号海域或发生错误。完成后在「结果预览」查看最后一关，点「打开结果目录」查看各关图片。

![控制台示例，识别出 7 号海域后可以开始探索](docs/images/console.png)

如果只想保存设备地址和日志级别，点「保存配置」。控制台的「保存并开始探索」默认连续运行，单关请使用上面的命令。

<details>
<summary>用命令行连续运行或核对指定编号</summary>

以下命令任选一条。`--level 7` 会核对起始编号，无法跳关。如果显示的编号与指定值不同，程序会停止并提示核对。

```powershell
# 从自动识别到的当前海域连续运行
.\.venv\Scripts\python.exe main.py

# 确认当前为 7 号海域后连续运行
.\.venv\Scripts\python.exe main.py --level 7

# 只处理当前的 7 号海域
.\.venv\Scripts\python.exe main.py --level 7 --no-next
```

</details>

### 已有本局命中图

确认主流程已经退出、游戏联网正常。双击 `start_auto.cmd`，窗口会按屏幕编号查找 `outputs/hit_map_level_7.png` 这样的文件。核对黄圈和本局命中图后，点「按预览自动点击」。独立窗口只处理当前一张图，不会探索或自动进入下一关。详见[预览、等待新图和中断后继续](AUTO_CLICK.md)。

## 停止和恢复

- **命令行**可按 `Ctrl+C` 中止，等待清理结束。**控制台**关闭时会等待正在执行的任务结束，关窗口不会立即停止点击。
- **独立点击窗口**点「停止」即可取消等待或阻止后续点击。已发出的点击无法撤销。
- 如果提示「人工恢复网络」，先核对游戏状态。选择「是」会尝试清理网络规则并复查，恢复联网可能提交尚未完成的操作并消耗道具。选择「否」可能保留弱网。若游戏仍无法联网，结束任务后用控制台「网络诊断工具」检查状态，见[网络恢复](docs/REFERENCE.md#网络恢复)。

## 常见问题

| 现象 | 优先检查 |
| --- | --- |
| 双击窗口闪退、缺少 `cv2` 或 `PyQt6` | 在项目目录重新执行安装步骤。运行 `.\.venv\Scripts\python.exe gui.py` 可直接看到报错。 |
| 设备显示 `offline` 或连接超时 | 确认模拟器实例、调试开关和端口，重新执行 `adb connect` 和 `adb devices`。 |
| 海域未识别、开始按钮呈灰色 | 保持中文标题完整，等动画结束再点「自动识别」。编号须在 1 至 50 之间。 |
| 提示找不到命中图 | 新下载的项目没有本局结果。先用离线示例，或运行主流程。独立窗口不会生成命中图。 |
| 网格不匹配、点击位置偏移 | 恢复 1280 × 720 横屏，检查视角和遮挡，再按[校准说明](docs/REFERENCE.md#点位校准)检查四角。 |
| 中断或提示未确认命中 | 查看 `_debug/logs/bbma.log` 和 `_debug/screenshots/run_debug/`。先核对已翻开的格子，避免重复点击。 |

每关结果保存在 `outputs/hit_map_level_<编号>.png`。同号结果可能被覆盖，需要保留时请先另存。分享日志或截图前请检查其中的设备和账号信息。

## 许可与说明

Copyright (c) 2026 GameMainKH。项目仅允许非商业用途，完整版权声明、许可条件和免责声明见 [LICENSE](LICENSE)。

> 本项目仅用于图像识别、自动化流程和个人学习研究。使用前请确认不会违反目标应用的用户协议或平台规则。请自觉在24小时后删除。
> 建议有 Python 或自动化工具开发基础的人员使用，使用本软件的风险完全由用户自行承担，作者不对任何直接或间接损失承担责任。
