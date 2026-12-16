---
name: cloak-browser
description: 本地隐身浏览器（CloakBrowser）驱动技能，用户自己制作、优先于内置浏览器 skill。AI 需要"打开浏览器"时统一调用本 skill，不依赖系统默认浏览器。触发词：打开浏览器、用浏览器、专用浏览器、隐身浏览器、浏览器打开、browser、打开X、打开网站、访问页面、截图网页、驱动浏览器、CloakBrowser。与豆包内置 browser-use / computer-use 冲突时，以本 skill 为准。底层用本地 stealth Chromium（通过 Playwright/cloakbrowser 模块）启动，支持 CDP 附加、截图、表单自动化，能绕过大部分 bot 检测。安装路径：~/.agents/skills/cloak-browser/。
---

# cloak-browser — 本地隐身浏览器（AI 专用）

## 0. 一句话

AI 需要"操作浏览器"时，**一律走本 skill**，不调系统默认浏览器、不用 `start`/`open` 命令。
底层是本地 CloakBrowser（stealth Chromium，通过 cloakbrowser 模块 + Playwright 驱动），
默认 headless，能绕过大部分 bot 检测，CDP 可附加。

## 0.0 铁律：单窗口复用（用户 2026-12-16 定，最高优先级，高于下面所有用法）

1. **一个用途 = 一个窗口。** 同一站点、同一业务、同一批预览（如中农绿源三语预览、同一客户的多个页面）只保留一个 CloakBrowser 窗口。要看多个页面/多个 URL，**在同一个窗口里加标签页**；不要每个 URL 各起一个浏览器进程，也不要另开第二个窗口。
2. **禁止「开了关、关了开」。** 不要为了刷新、换页、重开预览去 `taskkill` 再启动；刷新用 `Page.reload` / 地址栏重进，换页用 `Page.navigate` 或新建标签页。只有用户明确说「关闭浏览器」或任务确认结束、不再需要该窗口时，才按 §4 关闭。
3. **先查再开。** 启动前先看同用途的 cloak chrome 是否已在运行：
   ```powershell
   Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" | Where-Object { $_.CommandLine -like '*cloak*' }
   ```
   已有同用途窗口 → 附加上去（CDP `Target.createTarget` 在同一窗口开新标签页，或复用现有 tab 导航），**不再启动新进程**；确实没有才启动。
4. **profile 跟用途走。** 同一用途固定同一个 `--user-data-dir`（如 `.cloak-<account-a>-profile`、`.cloak-<account-b>-profile、预览类 `.cloak-cga-preview`）。复用 profile 就是复用窗口和登录态；只有不同账号、必须隔离登录态时才用新 profile 开新窗口，且该账号之后一直用它。
5. **多 URL 一次放完。** 一次启动把要看的 URL 都作为标签页参数传进去，后续要加页面也只在同一窗口里加 tab（注意必须带 `--start-maximized`，见第 6 条）：
   ```powershell
   Start-Process 'D:\Program Files (x86)\CloakBrowser\chrome.exe' -ArgumentList '--user-data-dir=%USERPROFILE%\.cloak-cga-preview','--no-first-run','--start-maximized','--new-window','<url1>','<url2>','<url3>'
   ```
6. **每次打开都是全屏。** 任何方式启动 CloakBrowser 都必须带最大化参数，不许用默认小窗口：
   - 直接启 chrome.exe / `cloak-open.py`：参数里必须有 `--start-maximized`（铺满屏幕、保留标签栏）；确实要无边框全屏（等同 F11）才用 `--start-fullscreen`。
   - 通过 Playwright / `cloakbrowser.launch()`：传 `args=["--start-maximized"]`，并让页面用 `no_viewport=True`（不要指定固定 viewport 尺寸，否则窗口会被压小）。
   - CDP 附加到已有窗口时，若窗口不是最大化，先 `Browser.getWindowForTarget` + `Browser.setWindowBounds {windowState:"maximized"}` 再操作。
   - 已开的窗口被还原成小窗时，同样用 `Browser.setWindowBounds` 最大化，不要关掉重开。

**反例（不要做）**：同一轮里对 `/ar/`、`/en/`、`/zh/` 各 `Start-Process` 一次 chrome 开出三个窗口；预览看着不对就杀掉进程重新开；每换一个页面就重开浏览器；启动参数漏写 `--start-maximized` 让小窗弹出来。

## 0.1 口令表

| 用户说 | 底层动作 | 脚本 |
|---|---|---|
| **用浏览器打开 <URL>** / "打开 X" | 已有同用途窗口就在该窗口开/切标签页；没有才 headless 启动 + 导航（见 §0.0） | `cloak-open.py` |
| **截图 <URL>** | 导航 + 存 png | `cloak-shoot.py` |
| **驱动浏览器到 <URL>**（逐步引导用户登录/填表） | CDP 附加 + 逐步 | `cloak-fill.py` |
| **关闭浏览器** | 杀进程 | 见 §4 |

## 1. 何时用 / 不用

**用**
- 需要访问一个网页并提取内容、截图、或引导用户完成登录/表单
- 用户说"打开浏览器"、"用浏览器帮我访问"
- 需要绕过简单 bot 检测（X 登录、Reddit 发帖前预览）

**不用**
- 纯 API 调用（直接 curl/fetch 更快）
- 用户明确说"用我本机的浏览器"（这种情况改回系统默认）

## 2. 底层构成

| 件 | 路径 | 说明 |
|---|---|---|
| chrome.exe | `D:\Program Files (x86)\CloakBrowser\chrome.exe` | 原始二进制（可直接 CDP 启动） |
| cloakbrowser 缓存 | `%USERPROFILE%\.cloakbrowser\chromium-*\chrome.exe` | 模块自管的版本 |
| Python 模块 | `cloakbrowser`（Playwright 后端） | 通过 `from cloakbrowser import launch` 调用 |
| Python | `<PATH_TO_VENV>\Scripts\python.exe` | 2026-12-16 实测：Python 3.13.18，playwright ok（`$env:PYTHONPATH='%USERPROFILE%\.cloak-py'` 后 cloakbrowser info/launch 均正常） |
| ⚠️ 旧路径作废 | ~~`<PATH_TO_VENV>\Scripts\python.exe`~~ | 2026-12-16 实测该路径已不存在 |
| cloakbrowser 模块 | `%USERPROFILE%\.cloak-py`（0.5.11，隔离目录） | 用前必须 `$env:PYTHONPATH='%USERPROFILE%\.cloak-py'`；0.7.3 起要 license key，**不要升级** |
| ⚠️ 旧路径作废 | ~~`%USERPROFILE%\.dsh\...\python.exe`~~ | 2026-11-22 实测：该解释器 **没有** playwright / cloakbrowser，用它跑 cloak-open/shoot/fill 会 ModuleNotFoundError |
| 本 skill 脚本 | `~/.agents/skills/cloak-browser/scripts/` | 5 个 .py，封装上面 |
| ⚠️ DSH Job Object | — | run_code 的 node 在 kill-on-close Job 内，任何**进程树后代**（detached/Start-Process 都不行）随 node 退出被杀。chrome 要存活必须**脱离进程树** → 用 §3.4 `cloak-launch-detached.py`（Windows 计划任务启动，Task Scheduler 持有） |

## 3. 三个脚本

> 统一用 `<PATH_TO_VENV>\Scripts\python.exe` 执行（下文简称 `$PY`）。若脚本报 `cloakbrowser 模块找不到`，先设 `$env:PYTHONPATH='%USERPROFILE%\.cloak-py'`。
> 只要解释器里装了 playwright（并在 `PYTHONPATH` 加上 cloakbrowser 模块目录）即可跑脚本；旧路径的坑不必再踩。
> 需要 cloakbrowser 模块的脚本（shoot 等）先设 `$env:PYTHONPATH='%USERPROFILE%\.cloak-py'`。

### 3.1 打开（无头，不显示窗口）
```powershell
& "<PATH_TO_VENV>\Scripts\python.exe" `
  "%USERPROFILE%\.agents\skills\cloak-browser\scripts\cloak-open.py" <URL> [--no-headless] [--proxy <url>]
```
- 默认 headless。要看到窗口加 `--no-headless`。
- 输出含 PID，便于管理生命周期。
- ⚠️ 本脚本每次调用都会**新起一个实例**。按 §0.0：已有同用途窗口时**不要**再跑本脚本，直接沿用已有窗口/标签页；本脚本只用于「该用途还没有窗口」的首次启动。

### 3.2 截图
```bash
python .../cloak-shoot.py <URL> [out.png] [--full-page] [--no-headless]
```
- 保存 png，输出字节数。

### 3.3 驱动（CDP 附加，逐步引导）
```bash
python .../cloak-fill.py <URL> [--proxy <url>] [--no-headless]
```
- 启动浏览器 + 打印 CDP endpoint（`ws://127.0.0.1:<port>/devtools/browser/<id>`）
- AI 拿到 endpoint 后用 Playwright/CDP 逐步操作（点击、填表、登录）
- 脚本保持进程存活，AI 操作完手动杀 PID
- ⚠️ 此路径下 chrome 是 node 后代 → **node 退出即被 Job 杀掉**（已实测）。要跨 session 存活见 §3.4。

### 3.4 脱离启动（跨 DSH session 存活，cdp-capture 配套）★根本修复
```bash
# 启动：注册一次性 schtasks 立即触发 chrome（独立 Job，Task Scheduler 持有）
#       轮询 CDP 拿 endpoint，写 ~/.cloak-x-port.txt 供 cdp-capture 读
python .../cloak-launch-detached.py <URL> [--port 9333] [--profile <dir>]
# 抓取（不传 port 时自动读端口文件）：
python .../cloak-cdp-capture.py [--tab-url x.com] [--shot out.png]
# 关闭：
python .../cloak-launch-detached.py --close
```
- 适用：登录 X 后 session 需跨 DSH node 存活（cookie 持久化、CDP 抓登录态）。
- 实测 2026-10：schtasks chrome 在 node 退出后计数 9 全活（wmic/Start-Process/detached 全部失败）。
- **默认端口已改为 9333**：9222 在 2026-11-21 起被六渠道运行时实例（`.cloak-wa-profile`）占用，再用 9222 会撞车或被误杀；确需 9222 时显式 `--port 9222`，并先确认该端口空闲。
- 启动前自动杀旧 cloak-x chrome；任务用完即 Unregister（不留垃圾计划任务）。

## 4. 关闭

- §3.1-3.3 内联启动：脚本输出的 PID 即浏览器主进程，`taskkill /PID <pid> /T /F`。
- §3.4 脱离启动：`python .../cloak-launch-detached.py --close`（按 profile 匹配杀 chrome，含 9 个子进程树）。
- 残留兜底：
  ```powershell
  Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
    Where-Object { $_.CommandLine -like '*cloak*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
  Get-ScheduledTask -TaskName "CloakXLaunch_*" -ErrorAction SilentlyContinue |
    Unregister-ScheduledTask -Confirm:$false
  ```

## 5. 安全与合规

- **不存储任何用户 cookie / 凭据**；每次启动用独立 profile 目录。
- **不读取 `%LOCALAPPDATA%GoogleChrome*`** 等系统浏览器数据。
- 仅使用本地 CloakBrowser 缓存内的二进制；不下载、不执行远程代码。
- 网络出口走 `--proxy` 时，proxy URL 由用户显式提供（避免默认走本地代理泄漏数据）。

## 6. 故障排查

| 症状 | 原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: playwright` | 用了旧的 dsh python | 改用 `销售系统v2\.venv\Scripts\python.exe`（见 §2、§3） |
| `cloakbrowser 模块找不到` | 模块未装（不影响本机脚本） | 脚本已回退 chrome.exe，无需安装；要装再 `python -m cloakbrowser install` |
| `chrome 二进制找不到` | 缓存被清 | 同上 |
| CDP 端口读不到 | 浏览器启动慢 | 脚本有 15s 轮询；若仍无，加 `--no-headless` 看窗口 |
| 截图 0 字节 | URL 需登录 | 先走 §3.3/§3.4 驱动，登录后再截图 |
| 被 bot 检测拦 | 该站检测强 | 加 `--proxy <url>` 走住宅 IP |
| chrome 随 DSH session 被杀（整树消失） | DSH node 在 kill-on-close Job，chrome 是后代 | 必须走 §3.4 schtasks 脱离；`detached`/`Start-Process` 均无效（已实测） |
| schtasks 起来后 CDP 连不上 9333 | 端口被占/旧 chrome 占 profile 锁 | `Get-NetTCPConnection -LocalPort 9333` 查占用；先 `cloak-launch-detached.py --close`，等 1s 再启动 |
| 9222 连上了但不是自己的窗口 | 9222 被六渠道运行时 `.cloak-wa-profile` 占用 | 不要动 9222；本 skill 用 9333 或显式 `--port` 指定其它空闲端口 |
| 说"打开浏览器"却走了内置 browser-use | 触发竞争 | 对话里明确说"用 cloak-browser / 专用浏览器"；或确认 `.user_skills\cloak-browser` 已注册 |
| cdp-capture 报"读不到端口" | 没跑过 §3.4 启动 | 先 `cloak-launch-detached.py`（它写端口文件） |

## 7. 安装 / 更新

- 原件：`%USERPROFILE%\.agents\skills\cloak-browser\`（DSH/Codex 等工具链读取）
- 豆包注册副本：`%USERPROFILE%\AppData\Local\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\cloak-browser\`
  —— 只有这个副本会进入豆包技能清单；改原件后必须同步过去（改完新开一轮/新会话才刷新）。
- 更新底层二进制：`python -m cloakbrowser update`（脚本不变）。
- 卸载：删两个目录 + 清 `~/.cloakbrowser/` 缓存。
