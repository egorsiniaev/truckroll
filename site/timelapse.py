"""Time-lapse of the live map: one frame every N seconds, for days. Run: python -I site/timelapse.py [--every 30] [--hours 96] [--feed closed|open]

Frames are JPEGs named by UTC time in the output folder, plus layout.json with where the map, header and incidents
sit on the frame (for cropping). Stop any time with Ctrl-C or `touch <out>/STOP`; it also stops after --hours.
Render with site/timelapse_render.py. Keep the Mac awake: run it under `caffeinate -ims`.
"""

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

UTC = timezone.utc  # noqa: UP017 - runs on the system Python too (3.10)


URL = "https://truckroll.siniaev.dev"
RELOAD_EVERY_S = 3600  # a fresh page every hour: a tab open for days slowly grows
QUIET_VISIT = "localStorage.setItem('lastVisit', new Date().toISOString())"  # no "while you were away" card
PARTS = {"map": ".map-wrap", "header": "header.top", "incidents": "#feed-box", "panel": "#panel"}

stop = False


def on_signal(*_):
    global stop
    stop = True


def open_page(browser, width, height, feed):
    ctx = browser.new_context(viewport={"width": width, "height": height})
    ctx.add_init_script(QUIET_VISIT)
    pg = ctx.new_page()
    pg.goto(URL, timeout=60000)
    pg.wait_for_function("document.querySelectorAll('#scene .station').length > 0", timeout=60000)
    pg.wait_for_timeout(2000)
    if feed == "closed" and pg.get_attribute("#feed-toggle", "aria-expanded") == "true":
        pg.click("#feed-toggle")  # the open list covers the two top sites
        pg.wait_for_timeout(500)
    return ctx, pg


def layout(pg) -> dict:
    out = {}
    for name, sel in PARTS.items():
        box = pg.locator(sel).first.bounding_box()
        if box:
            out[name] = {k: round(v) for k, v in box.items()}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--every", type=float, default=30, help="seconds between frames")
    ap.add_argument("--hours", type=float, default=96, help="stop after this long")
    ap.add_argument("--out", type=Path, default=Path.home() / "Movies" / "truckroll-timelapse")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--feed", choices=["closed", "open"], default="closed", help="incident list collapsed or open")
    args = ap.parse_args()
    width, height = (int(x) for x in args.size.split("x"))
    frames = args.out / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    (args.out / "STOP").unlink(missing_ok=True)
    (args.out / "pid").write_text(str(os.getpid()))
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    end = time.time() + args.hours * 3600
    taken = 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = pg = None
        opened = 0.0
        while not stop and time.time() < end and not (args.out / "STOP").exists():
            started = time.time()
            try:
                if pg is None or started - opened > RELOAD_EVERY_S:
                    if ctx:
                        ctx.close()
                    ctx, pg = open_page(browser, width, height, args.feed)
                    opened = started
                    (args.out / "layout.json").write_text(json.dumps(
                        {"size": [width, height], "every_s": args.every, **layout(pg)}, indent=1))
                name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
                pg.screenshot(path=frames / f"{name}.jpg", type="jpeg", quality=85)
                taken += 1
                if taken % 120 == 1:
                    print(f"{name}: {taken} frames", flush=True)
            except PlaywrightError as exc:  # site briefly down, network blip: try again next frame
                print(f"{datetime.now(UTC):%H:%M:%S} frame skipped: {str(exc).splitlines()[0]}", file=sys.stderr, flush=True)
                pg = None
            while not stop and time.time() - started < args.every:
                time.sleep(0.5)
        browser.close()
    (args.out / "pid").unlink(missing_ok=True)
    print(f"stopped after {taken} frames in {frames}")


if __name__ == "__main__":
    main()
