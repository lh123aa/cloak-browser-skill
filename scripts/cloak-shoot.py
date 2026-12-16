#!/usr/bin/env python3
"""
cloak-shoot.py - navigate a URL in CloakBrowser and save a screenshot.

Usage:
    python cloak-shoot.py <url> [out.png] [--full-page] [--no-headless] [--wait <seconds>]

Note: uses domcontentloaded + optional settle wait (networkidle is too strict
on SPAs like x.com / reddit.com and times out on 60s).
"""
import argparse, os, sys, time

CHROME_BIN = r"D:\Program Files (x86)\CloakBrowser\chrome.exe"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("out", nargs="?", default=None, help="output png path")
    p.add_argument("--full-page", action="store_true")
    p.add_argument("--no-headless", action="store_true")
    p.add_argument("--wait", type=int, default=3, help="settle seconds after DOM load")
    a = p.parse_args()
    out = a.out or time.strftime("%Y%m%d-%H%M%S") + ".png"

    try:
        from cloakbrowser import launch
    except ImportError:
        sys.exit("[cloak-shoot] needs cloakbrowser module: pip install cloakbrowser")

    browser = launch(headless=not a.no_headless)
    try:
        page = browser.new_page()
        page.goto(a.url, wait_until="domcontentloaded", timeout=60_000)
        if a.wait:
            time.sleep(a.wait)
        page.screenshot(path=out, full_page=a.full_page)
        print(f"[cloak-shoot] saved {out} ({os.path.getsize(out)} bytes)")
    finally:
        browser.close()


if __name__ == "__main__":
    main()
