#!/usr/bin/env python3
"""
cloak-launch-detached.py - 启动 CloakBrowser chrome 到独立 Windows Job（脱离 DSH Job Object）。

背景（2026-10 诊断）：
  DSH run_code 的 node 子进程被放入带 KILL_ON_JOB_CLOSE 的 Windows Job Object，
  node 退出时进程树内所有后代被连带杀掉。
  唯一真正脱离 = schtasks（计划任务由 Task Scheduler 服务启动，新 Job）。

用法:
    python cloak-launch-detached.py [URL] [--profile <dir>] [--port <n>] [--wait <seconds>]
    python cloak-launch-detached.py --close
    默认: URL=https://x.com/i/flow/signup, profile=~/.cloak-x-profile, port=9333
    （9222 自 2026-11 起被六渠道运行时 .cloak-wa-profile 占用，默认改 9333 避免撞车）
退出后 chrome 仍存活（独立 Job）。
"""
import argparse, datetime, json, os, re, subprocess, sys, time, urllib.request

DEFAULT_CHROME = r"D:\Program Files (x86)\CloakBrowser\chrome.exe"
DEFAULT_URL = "https://x.com/i/flow/signup"
DEFAULT_PROFILE = os.path.expanduser("~/.cloak-x-profile")
DEFAULT_PORT = 9333
PORT_FILE = os.path.expanduser("~/.cloak-x-port.txt")
ENDPOINT_FILE = os.path.expanduser("~/.cloak-x-cdp-endpoint.txt")
PID_FILE = os.path.expanduser("~/.cloak-x-chrome-pid.txt")


def find_chrome():
    if os.path.exists(DEFAULT_CHROME):
        return DEFAULT_CHROME
    cache = os.path.expanduser("~/.cloakbrowser")
    for root, _, files in os.walk(cache):
        for fn in files:
            if fn in ("chrome.exe", "chrome"):
                return os.path.join(root, fn)
    sys.exit("[cloak-launch-detached] chrome 二进制未找到，先 python -m cloakbrowser install")


def run_ps(script, timeout=60):
    return subprocess.run(["powershell", "-NoProfile", "-Command", script],
                          capture_output=True, text=True, timeout=timeout)


def profile_key(profile):
    """用 profile 目录名作为进程匹配关键字（不再写死 cloak-x-profile）。"""
    return os.path.basename(os.path.normpath(profile))


def close_previous(profile):
    """只杀同一个 profile 的旧 chrome 进程。"""
    key = profile_key(profile)
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" "
        "| Where-Object { $_.CommandLine -like '*" + key + "*' } "
        "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
    run_ps(ps, timeout=25)


def cleanup_profile(profile):
    """清掉 dirty-session 标记 + 写 SessionRestoreEnabled=0，避免下次启动弹"要恢复页面吗"。"""
    import json as _json
    # 删 Default/Sessions/ 下所有脏标记文件（上次被强杀留下的）
    sessions_dir = os.path.join(profile, "Default", "Sessions")
    if os.path.isdir(sessions_dir):
        for fn in os.listdir(sessions_dir):
            fp = os.path.join(sessions_dir, fn)
            if os.path.isfile(fp):
                os.remove(fp)
    # 写 SessionRestoreEnabled=0 到 Default/Preferences
    pref = os.path.join(profile, "Default", "Preferences")
    data = {}
    if os.path.exists(pref):
        with open(pref, "r") as f:
            try:
                data = _json.load(f)
            except Exception:
                data = {}
    data["session"] = data.get("session", {})
    data["session"]["restore_on_startup"] = 4  # 4 = open new tab
    data["session"]["session_restore_enabled"] = False
    os.makedirs(os.path.dirname(pref), exist_ok=True)
    with open(pref, "w") as f:
        _json.dump(data, f)


def register_schtasks(chrome, url, profile, port):
    """注册一次性计划任务立即执行 chrome。Task Scheduler 持有 → node 退出 chrome 存活。"""
    import tempfile
    DQ = chr(34)
    ts = datetime.datetime.now().strftime("%H%M%S")
    task_name = "CloakXLaunch_" + ts

    # 构建 chrome 启动参数（§0.0 铁律 6：每次打开都必须最大化）
    args = ("--remote-debugging-port=" + str(port) +
            " --no-first-run --no-default-browser-check --start-maximized")
    args += " --user-data-dir=" + DQ + profile + DQ
    args += " " + DQ + url + DQ

    # .ps1 里 -Argument 的值是 PowerShell 双引号字符串，内部 " 须写成 ""
    args_ps = args.replace(DQ, DQ + DQ)
    chrome_ps = chrome.replace(DQ, DQ + DQ)

    ps_lines = [
        "$ts = " + DQ + task_name + DQ,
        "$action = New-ScheduledTaskAction -Execute " + DQ + chrome_ps + DQ + " -Argument " + DQ + args_ps + DQ,
        "$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddSeconds(1)",
        "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        "$reg = Register-ScheduledTask -TaskName $ts -Action $action -Trigger $trigger -Settings $settings -Force",
        "if ($reg) { Start-ScheduledTask -TaskName $ts; Write-Host ('task:' + $ts) } else { Write-Host 'register failed' }",
        "Unregister-ScheduledTask -TaskName $ts -Confirm:$false",
    ]

    fd, ps1 = tempfile.mkstemp(suffix=".ps1", prefix="cloak-launch-")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(ps_lines) + "\n")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1],
                      capture_output=True, text=True, timeout=90)
    os.unlink(ps1)
    out = r.stdout or ""
    if r.returncode != 0 or "task:" not in out:
        return False, "schtasks 失败 rc=%s out=%s err=%s" % (r.returncode, out[:300], (r.stderr or "")[:300])
    return True, "task=%s 已触发并清理" % task_name


def wait_cdp(port, deadline=25):
    """轮询 CDP /json/version，成功返回 (version_dict, endpoint_url)。"""
    end = time.time() + deadline
    while time.time() < end:
        try:
            ver = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=3).read().decode())
            ws = ver.get("webSocketDebuggerUrl", "")
            m = re.match("ws://[^:]+:([0-9]+)/devtools/browser/([A-Za-z0-9]+)", ws)
            endpoint = ("ws://127.0.0.1:%d/devtools/browser/%s" % (port, m.group(2))) if m else ws
            return ver, endpoint
        except Exception:
            pass
        time.sleep(0.8)
    return None, None


def get_main_chrome_pid(profile):
    """取该 profile 的主 chrome PID（无 --type= 参数的进程）。"""
    key = profile_key(profile)
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" "
        "| Where-Object { $_.CommandLine -like '*" + key + "*' -and "
        "  (-not ($_.CommandLine -match '--type=')) } "
        "| Select-Object -First 1 -ExpandProperty ProcessId")
    r = run_ps(ps, timeout=25)
    return (r.stdout or "").strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?", default=DEFAULT_URL)
    ap.add_argument("--profile", default=DEFAULT_PROFILE)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--wait", type=int, default=0, help="wait seconds before returning (0=立即返回，chrome 独立存活)")
    ap.add_argument("--close", action="store_true", help="关闭已有 cloak-x chrome 后退出")
    ap.add_argument("--no-kill-prev", action="store_true", help="不杀上一个 chrome（保留旧会话）")
    a = ap.parse_args()

    if a.close:
        close_previous(a.profile)
        print("[cloak-launch-detached] 已关闭 %s 的 chrome" % profile_key(a.profile))
        return

    if not a.no_kill_prev:
        close_previous(a.profile)
    time.sleep(0.8)

    chrome = find_chrome()
    os.makedirs(a.profile, exist_ok=True)
    cleanup_profile(a.profile)

    print("[cloak-launch-detached] chrome=%s profile=%s port=%d url=%s" % (chrome, a.profile, a.port, a.url))

    ok, msg = register_schtasks(chrome, a.url, a.profile, a.port)
    if not ok:
        sys.exit("[cloak-launch-detached] schtasks 失败: " + msg)
    print("[cloak-launch-detached] " + msg)

    time.sleep(2.0)
    ver, endpoint = wait_cdp(a.port, deadline=25)
    if ver:
        with open(PORT_FILE, "w") as f:
            f.write(str(a.port))
        with open(ENDPOINT_FILE, "w") as f:
            f.write(endpoint)
        pid = get_main_chrome_pid(a.profile)
        if pid:
            with open(PID_FILE, "w") as f:
                f.write(pid)
        print("[cloak-launch-detached] cdp port=%d endpoint=%s pid=%s" % (a.port, endpoint, pid or "(unknown)"))
        print("[cloak-launch-detached] attach: python .../cloak-cdp-capture.py（自动读端口文件）")
        print("[cloak-launch-detached] close:  python .../cloak-launch-detached.py --close")
        if a.wait:
            print("[cloak-launch-detached] keepalive %ds（chrome 独立 Job，node 退出仍活）" % a.wait)
            time.sleep(a.wait)
    else:
        sys.exit("[cloak-launch-detached] 25s 未拿到 CDP，chrome 可能未起来。检查: powershell Get-CimInstance Win32_Process -Filter Name='chrome.exe'")


if __name__ == "__main__":
    main()
