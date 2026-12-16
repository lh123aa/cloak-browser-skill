#!/usr/bin/env python3
"""
cloak-open.py - open a URL in CloakBrowser (stealth Chromium).

Usage:
    python cloak-open.py <url> [--no-headless] [--proxy <url>] [--wait <seconds>]

Behavior:
    - Uses the cloakbrowser Python module if available (Playwright backend,
      passes bot detection).
    - Falls back to the raw chrome.exe binary with --remote-debugging-port=0
      (CDP attachable) if the module is missing.
    - Prints the browser PID to stdout so the caller can manage lifecycle.
"""
import argparse, os, shutil, signal, subprocess, sys, time

CHROME_BIN = r"D:\Program Files (x86)\CloakBrowser\chrome.exe"
CACHE_DIR  = os.path.expanduser("~/.cloakbrowser")


def find_chrome():
    if os.path.exists(CHROME_BIN):
        return CHROME_BIN
    # locate via cloakbrowser cache
    for root, _, files in os.walk(CACHE_DIR):
        for f in files:
            if f in ("chrome.exe", "chrome"):
                return os.path.join(root, f)
    sys.exit("[cloak-open] chrome binary not found. "
             "Run: pip install cloakbrowser && python -m cloakbrowser install")


def via_playwright(url, proxy, wait, headless):
    """Preferred path: cloakbrowser (Playwright + fingerprint patches)."""
    try:
        from cloakbrowser import launch
    except ImportError:
        return None
    # cloakbrowser.launch() returns a Playwright browser context.
    browser = launch(headless=headless, proxy=proxy, args=["--start-maximized"])
    page = browser.new_page()
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    pid = os.getpid()
    print(f"[cloak-open] playwright: url={url} pid={pid}", flush=True)
    if not wait:
        return browser, page, pid
    # wait>0 时阻塞到被 taskkill；否则 main() 返回后 Python 一退出，
    # Playwright driver 回收 browser 实例 -> 窗口闪关。
    try:
        while True:
            time.sleep(wait)   # 常驻循环，保持窗口
    except KeyboardInterrupt:
        browser.close()
    return browser, page, pid


def via_cdp(url, proxy, wait, headless):
    """Fallback: raw chrome.exe with CDP enabled on a random port."""
    exe = find_chrome()
    args = [exe, "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", "--start-maximized"]
    if proxy:
        args += [f"--proxy-server={proxy}"]
    if headless:
        args += ["--headless=new"]
    args += [url]
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    # read CDP port from stderr line "DevTools listening on ws://127.0.0.1:PORT/devtools/browser/..."
    port = None
    deadline = time.time() + 15
    while time.time() < deadline:
        line = proc.stdout.readline().decode("utf-8", "replace")
        if "DevTools listening on" in line:
            import re
            m = re.search(r"127\.0\.0\.1:(\d+)", line)
            port = m.group(1) if m else None
            break
    print(f"[cloak-open] cdp: url={url} pid={proc.pid} cdp_port={port}")
    if port:
        print(f"[cloak-open] attach: ws://127.0.0.1:{port}/devtools/browser/")
    if wait:
        time.sleep(wait)
    return proc


def main():
    p = argparse.ArgumentParser(description="Open a URL in CloakBrowser")
    p.add_argument("url")
    p.add_argument("--no-headless", action="store_true", help="show browser window")
    p.add_argument("--proxy", default=None)
    p.add_argument("--wait", type=int, default=0, help="seconds to keep browser alive")
    a = p.parse_args()

    headless = not a.no_headless
    # 铁律 2/6：可见窗口默认常驻，避免 main() 返回后进程退出把窗口闪关
    wait = a.wait
    if not headless and wait == 0:
        wait = 3600 * 24
        print("[cloak-open] visible window stays open (kill pid to close)", flush=True)
    handle = None
    try:
        handle = via_playwright(a.url, a.proxy, wait, headless)
    except Exception as e:
        print(f"[cloak-open] playwright branch failed ({type(e).__name__}: {e}); falling back to CDP", flush=True)
        handle = None
    if handle is None:
        via_cdp(a.url, a.proxy, wait, headless)


if __name__ == "__main__":
    main()
