#!/usr/bin/env python3
"""
cloak-fill.py - open a URL in CloakBrowser, optionally fill fields, and stop.

For AI-driven guided workflows: the script opens the page, reports the CDP
endpoint (so the AI can attach via CDP / Playwright and drive it step by
step), then waits.

Usage:
    python cloak-fill.py <url> [--proxy <url>] [--no-headless]

Output (parse these):
    [cloak-fill] cdp=ws://127.0.0.1:<port>/devtools/browser/<id>
"""
import argparse, os, re, subprocess, sys, time

CHROME_BIN = r"D:\Program Files (x86)\CloakBrowser\chrome.exe"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("--proxy", default=None)
    p.add_argument("--no-headless", action="store_true")
    p.add_argument("--user-data-dir", default=None,
                   help="independent profile dir; strongly recommended to avoid the default profile lock collision that causes the window to close immediately")
    a = p.parse_args()

    if not os.path.exists(CHROME_BIN):
        sys.exit("[cloak-fill] binary missing: " + CHROME_BIN)

    args = [CHROME_BIN, "--remote-debugging-port=0", "--no-first-run",
            "--no-default-browser-check", "--start-maximized"]
    if a.user_data_dir:
        os.makedirs(a.user_data_dir, exist_ok=True)
        args += [f"--user-data-dir={a.user_data_dir}"]
    args += [a.url]
    if a.proxy:
        args += [f"--proxy-server={a.proxy}"]
    if not a.no_headless:
        args.append("--headless=new")

    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    print(f"[cloak-fill] pid={proc.pid}", flush=True)

    deadline = time.time() + 20
    while time.time() < deadline:
        line = proc.stdout.readline().decode("utf-8", "replace")
        if "DevTools listening on" in line:
            m = re.search(r"(ws://[^\s]+)", line)
            ep = m.group(1) if m else line.strip()
            print(f"[cloak-fill] cdp={ep}", flush=True)
            break

    # keep process alive; caller kills pid when done
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()


if __name__ == "__main__":
    main()
