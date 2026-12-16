# CloakBrowser Skill — AI 专用浏览器

一个给 AI Agent 用的本地隐身浏览器技能：打开 / 预览网页、截图、抓取、登录、填表，
统一走本地 **CloakBrowser**（stealth Chromium + Playwright），不依赖系统默认浏览器。

适用于任何会读取 `SKILL.md` 的 Agent：Claude Code、Codex、Cursor、Gemini、Trae、Qoder、
Kiro、DeepSeek、Hermes、OpenCode、豆包工作模式等。

## 核心规则（技能内已写死）

- **一个用途只开一个窗口**：同一站点 / 同一批预览只保留一个 CloakBrowser 窗口，多个 URL 在同一窗口里加标签页。
- **禁止开了关、关了开**：刷新用 `Page.reload`，换页用 `Page.navigate` 或新标签页；只有用户明确说关闭才关。
- **每次打开都全屏**：启动参数带 `--start-maximized`（无边框全屏用 `--start-fullscreen`）；
  Playwright 启动用 `args=["--start-maximized"]` + `no_viewport=True`。
- **profile 跟用途走**：同一用途固定同一个 `--user-data-dir`，复用窗口和登录态。
- **优先于内置浏览器工具**：与 browser-use / computer-use / agent-browser 冲突时以本技能为准。

## 目录

```
SKILL.md                        技能正文与全部规则（Agent 入口）
scripts/
  cloak-open.py                 打开 URL（headless 或 --no-headless），默认带 --start-maximized
  cloak-shoot.py                打开并截图（支持 --full-page）
  cloak-fill.py                 启动并打印 CDP endpoint，供逐步登录 / 填表
  cloak-launch-detached.py      通过 Windows 计划任务脱离父进程启动，跨会话存活
  cloak-cdp-capture.py          附加到运行中的 CDP，导出标签页 / cookies / 截图
```

## 安装

1. 把本目录放到 Agent 的技能目录，例如 `~/.agents/skills/cloak-browser/`；
   其他 Agent（`~/.claude/skills`、`~/.codex/skills`、`~/.cursor/skills`、`~/.gemini/skills`、`~/.trae/skills` 等）
   可以建目录联接（Windows `mklink /J`）或软链接指到同一份目录。
2. 安装依赖（建议单独虚拟环境）：

   ```bash
   pip install playwright cloakbrowser
   python -m cloakbrowser install     # 下载 stealth Chromium 二进制
   ```

   > 注意：`cloakbrowser` 0.7.3 起需要 license key。想用免费版请装 0.5.x。
3. 把 `SKILL.md` 里的占位路径换成你机器上的真实路径：
   - `<PATH_TO_VENV>\Scripts\python.exe`：带 playwright 的 Python；
   - `%USERPROFILE%\.cloak-py`：`cloakbrowser` 模块所在目录（用 `PYTHONPATH` 指向它）；
   - 浏览器二进制：`D:\Program Files (x86)\CloakBrowser\chrome.exe` 或 `~/.cloakbrowser/chromium-*/chrome.exe`。

## 用法示例（PowerShell）

```powershell
$env:PYTHONPATH = "$env:USERPROFILE\.cloak-py"
$py = "<PATH_TO_VENV>\Scripts\python.exe"

# 打开（可见窗口、全屏）
& $py scripts\cloak-open.py "https://example.com" --no-headless

# 截图
& $py scripts\cloak-shoot.py "https://example.com" out.png --full-page

# 直接启 chrome.exe，多 URL 同一窗口多标签页
Start-Process 'D:\Program Files (x86)\CloakBrowser\chrome.exe' -ArgumentList `
  "--user-data-dir=$env:USERPROFILE\.cloak-work-profile","--no-first-run","--start-maximized","--new-window","<url1>","<url2>"
```

## 合规说明

- 本仓库不包含任何账号、Cookie、令牌或私钥；脚本只驱动你本机安装的浏览器。
- 使用时请遵守目标网站的服务条款和所在地法律法规。