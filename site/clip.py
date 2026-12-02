"""Record a 60 s screen video of the live site with a visible cursor clicking through it. Never answers questions or
changes settings; the day story starts one scenario, the way a visitor can. Run:
python -I site/clip.py <morning|day|evening|night|reports> [--at HH:MM] [--out DIR]

--at waits until that local (Amsterdam) time first, so clips for later in the day can be queued now.
Videos are 3840x2160 .mp4 files in --out (default ~/Movies/truckroll-clips), named by phase; frames stay in frames/.
"""

import argparse
import base64
import json
import subprocess
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

URL = "https://truckroll.siniaev.dev"
TZ = ZoneInfo("Europe/Amsterdam")
LOCALE = "en-GB"
W, H = 1920, 1080
SCALE = 2  # capture at 3840x2160 so text stays sharp after cropping and downscaling
CLIP_S = 60
CLIP_LONGER = {"day": 105}  # the day story waits for detection, the question and its default answer
DAY_SCENARIO = "auth-slow"  # detected in about 40 s, then asks a person with a 45 s default
INCIDENT_WAIT_S = 90
QUIET_VISIT = "localStorage.setItem('lastVisit', new Date().toISOString())"
# A visible cursor and a ring on every click; headless recordings have neither.
CURSOR = """
addEventListener('DOMContentLoaded', () => {
  const c = document.createElement('div');
  c.style.cssText = 'position:fixed;z-index:99999;width:22px;height:22px;margin:-3px 0 0 -3px;pointer-events:none;'
    + 'background:url("data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 24 24%22>'
    + '<path d=%22M3 2l7 18 2.5-7.5L20 10z%22 fill=%22black%22 stroke=%22white%22 stroke-width=%221.5%22/></svg>") no-repeat;'
    + 'left:-50px;top:-50px;transition:left .05s linear, top .05s linear';
  document.body.appendChild(c);
  addEventListener('mousemove', (e) => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
  addEventListener('mousedown', (e) => {
    const r = document.createElement('div');
    r.style.cssText = `position:fixed;z-index:99998;left:${e.clientX - 18}px;top:${e.clientY - 18}px;width:36px;height:36px;`
      + 'border-radius:50%;border:3px solid #f59e0b;pointer-events:none;transition:transform .5s ease-out, opacity .5s';
    document.body.appendChild(r);
    requestAnimationFrame(() => { r.style.transform = 'scale(1.8)'; r.style.opacity = '0'; });
    setTimeout(() => r.remove(), 600);
  }, true);
});
"""


class Director:
    def __init__(self, pg):
        self.pg = pg
        self.x, self.y = W / 2, H / 2

    def move(self, x, y, s=0.8):
        steps = max(8, int(s * 40))
        for i in range(1, steps + 1):  # ease in-out, like a hand
            t = i / steps
            k = t * t * (3 - 2 * t)
            self.pg.mouse.move(self.x + (x - self.x) * k, self.y + (y - self.y) * k)
            self.pg.wait_for_timeout(s * 1000 / steps)
        self.x, self.y = x, y

    def to(self, selector, nth=0, dx=0.5, dy=0.5):
        box = self.pg.locator(selector).nth(nth).bounding_box()
        if not box:
            return None
        self.move(box["x"] + box["width"] * dx, box["y"] + box["height"] * dy)
        return box

    def click(self, selector, nth=0, dx=0.5, dy=0.5, wait=1.5):
        if self.to(selector, nth, dx, dy) is None:
            return False
        self.pg.wait_for_timeout(250)
        self.pg.mouse.down()
        self.pg.mouse.up()
        self.pg.wait_for_timeout(wait * 1000)
        return True

    def hold(self, s):
        self.pg.wait_for_timeout(s * 1000)

    def glide(self, target_js: str, px: float, s: float):
        """Animated scroll of an element (or the page) by px over s seconds; headless wheel ticks jump instead."""
        self.pg.evaluate("""([sel, px, ms]) => new Promise((done) => {
          const el = sel ? document.querySelector(sel) : document.scrollingElement;
          const from = el.scrollTop, t0 = performance.now();
          const step = (t) => { const k = Math.min(1, (t - t0) / ms), e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
            el.scrollTop = from + px * e; k < 1 ? requestAnimationFrame(step) : done(); };
          requestAnimationFrame(step);
        })""", [target_js, px, s * 1000])

    def scroll_panel(self, px, s=1.5):
        box = self.pg.locator("#panel").bounding_box()
        self.move(box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.6, 0.5)
        self.glide("#panel .tab-body:not([hidden])", px, s)

    def home(self):
        self.click("#zoom-home", wait=1)


def station_of_state(pg, state):
    """Index of a charger on the map in that state, else the first one."""
    n = pg.evaluate(f"""[...document.querySelectorAll('#scene .station')].findIndex(e => e.classList.contains('{state}'))""")
    return max(0, n)


def zoom_on(d: Director, selector, nth=0, ticks=4):
    """Wheel-zoom toward a spot on the map, the way a person would."""
    if d.to(selector, nth) is None:
        return
    for _ in range(ticks):
        d.pg.mouse.wheel(0, -120)
        d.pg.wait_for_timeout(350)


def drift(d: Director, s=3):
    """Slow look around the map while nothing is clicked."""
    d.move(W * 0.32, H * 0.5, s / 3); d.move(W * 0.55, H * 0.42, s / 3); d.move(W * 0.45, H * 0.65, s / 3)


def morning(d: Director):
    drift(d, 4)
    d.click("g.label-card", 0, wait=3)  # AMS-DEPOT: grid cap, drivers today, battery
    d.scroll_panel(450, 2); d.hold(3)
    zoom_on(d, "g.label-card", 0); d.hold(2)
    d.click("#scene .station", station_of_state(d.pg, "charging"), wait=4)  # one charger: connectors, ETA, firmware
    d.home()
    d.click('[data-kpi="margin"]', wait=4)  # why the margin is what it is
    d.scroll_panel(700, 3); d.hold(3)
    d.click('[data-kpi="availability"]', wait=4)
    d.click("g.label-card", 3, wait=4)  # EHV-OFFICE: staff arriving


def day(d: Director):
    """Start a fault from the control panel, watch it get detected, open its timeline and let the default answer run."""
    d.hold(1)
    d.click('button[data-tab="controls"]', wait=1.5)
    start = f'[data-scenario="{DAY_SCENARIO}"]'
    d.pg.evaluate(f"document.querySelector('{start}').scrollIntoView({{block: 'center', behavior: 'smooth'}})")
    d.hold(1.5)
    d.click(start, wait=2)
    d.click('button[data-tab="details"]', wait=1)
    if d.pg.get_attribute("#feed-toggle", "aria-expanded") != "true":
        d.click("#feed-toggle", wait=1.5)
    row = '#incidents .inc-row.open:has-text("RFID auth") > .line'  # open status, not an older recovered one
    deadline = time.time() + INCIDENT_WAIT_S
    while not d.pg.locator(row).count() and time.time() < deadline:
        drift(d, 3)
    if not d.pg.locator(row).count():
        return
    # Filing reminders fill the short list: bring the incident into view before clicking it.
    d.pg.locator(row).first.evaluate("el => el.scrollIntoView({block: 'nearest', behavior: 'smooth'})")
    d.hold(1)
    d.click(row, wait=4)  # the timeline opens and the list grows to fit it
    d.to(".callout .question, .callout"); d.hold(5)  # the question on the map, with its countdown to the default
    d.to(row); d.hold(30)  # the default goes ahead (free vend), then the agent's own suggestion


def evening(d: Director):
    drift(d, 3)
    d.click("g.label-card", 2, wait=4)  # A2-HUB: evening rush on the highway
    zoom_on(d, "g.label-card", 2, 5); d.hold(3); d.home()
    d.click('[data-kpi="queue"]', wait=4)
    d.click('[data-kpi="power"]', wait=4)
    d.click('[data-kpi="price"]', wait=5)  # evening price peak
    d.click('[data-kpi="margin"]', wait=4)
    d.click("g.label-card", 0, wait=4)  # depot: vans returning


def night(d: Director):
    drift(d, 4)
    d.click("g.label-card", 0, wait=4)  # AMS-DEPOT: overnight fleet charging, battery
    zoom_on(d, "g.label-card", 0); d.hold(4); d.home()
    d.click('[data-kpi="price"]', wait=4)  # cheap night power
    d.click("g.label-card", 2, wait=4)  # A2-HUB: night traffic
    zoom_on(d, "g.label-card", 2); d.hold(3); d.home()
    d.click('[data-kpi="incidents"]', wait=4)
    d.click('[data-kpi="margin"]', wait=4)


def scroll_detail(d: Director, ticks, px=120, pause=300):
    d.move(1100, 650, 0.8)
    d.glide("", ticks * px, ticks * pause / 1000)


def to_top(d: Director):
    d.glide("", -d.pg.evaluate("document.scrollingElement.scrollTop"), 0.8)


def reports(d: Director):
    """Incident report with its AI post-mortem, then the NIS2 and CRA filing packs, then the daily report."""
    d.hold(3)  # the incident: response times, NIS2 reportable, deadlines
    d.to("#draft"); d.hold(2)
    scroll_detail(d, 14, pause=450)  # post-mortem, then the timeline
    to_top(d)
    d.click(f'#filing-list [data-pack="nis2-{REPORT_INCIDENT}"]', wait=3)  # NIS2: three stages, fields, status
    d.to(".copy", 0); d.hold(1.5)
    scroll_detail(d, 12, pause=400)
    to_top(d)
    d.click('#filing-list [data-pack^="cra-"]', wait=3)  # CRA: early warning, notification, final, user advisory
    scroll_detail(d, 14, pause=350)
    to_top(d)
    d.click("#daily-list [data-day]", 0, wait=3)  # daily: verdicts, what is due when
    d.to("#pdf"); d.hold(1.5)
    scroll_detail(d, 8, pause=400)


STORIES = {"morning": morning, "day": day, "evening": evening, "night": night, "reports": reports}
REPORT_INCIDENT = "INC-4505"
START = {"reports": f"{URL}/reports.html?incident={REPORT_INCIDENT}"}


def clear_scenario() -> None:
    """The Start buttons are disabled while any scenario runs: stop the autopilot's before recording."""
    with urllib.request.urlopen(f"{URL}/api/state", timeout=20) as res:
        running = json.load(res).get("scenario", {}).get("running")
    if running:
        req = urllib.request.Request(f"{URL}/api/scenarios/stop", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).close()
        time.sleep(3)


def wait_until(hhmm: str) -> None:
    now = datetime.now(TZ)
    h, m = (int(x) for x in hhmm.split(":"))
    at = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if at < now:
        at += timedelta(days=1)
    print(f"waiting until {at:%a %H:%M}", flush=True)
    while datetime.now(TZ) < at:
        time.sleep(20)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=list(STORIES))
    ap.add_argument("--at", help="local time HH:MM to start")
    ap.add_argument("--out", type=Path, default=Path.home() / "Movies" / "truckroll-clips")
    args = ap.parse_args()
    if args.at:
        wait_until(args.at)
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        # Dates and times as a visitor in Amsterdam sees them; headless Chromium defaults to US English.
        ctx = browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=SCALE, locale=LOCALE,
                                  timezone_id="Europe/Amsterdam")
        ctx.add_init_script(QUIET_VISIT)
        ctx.add_init_script(CURSOR)
        pg = ctx.new_page()
        pg.goto(START.get(args.phase, URL), timeout=60000)
        if args.phase == "reports":
            pg.wait_for_selector("#detail h3", timeout=60000)
        else:
            pg.wait_for_function("document.querySelectorAll('#scene .station').length > 0", timeout=60000)
        if args.phase != "reports" and pg.get_attribute("#feed-toggle", "aria-expanded") == "true":
            pg.click("#feed-toggle")  # start with the map clear; the day story opens the list itself
        pg.wait_for_timeout(1500)
        if args.phase == "day":
            clear_scenario()
        stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M")
        rec = Screencast(pg, args.out / "frames" / f"{args.phase}-{stamp}")
        start = time.time()
        try:
            STORIES[args.phase](Director(pg))
            pg.wait_for_timeout(max(0, CLIP_LONGER.get(args.phase, CLIP_S) - (time.time() - start)) * 1000)
        finally:
            rec.stop()
            browser.close()
        dest = rec.encode(args.out / f"{args.phase}-{stamp}.mp4")
        print(dest, flush=True)


class Screencast:
    """The browser's own frames at device resolution (2x), each kept as long as it was on screen. Sharper than the
    built-in recorder, which encodes a soft low-bitrate VP8."""

    def __init__(self, pg, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.frames: list[tuple[Path, float]] = []
        self.cdp = pg.context.new_cdp_session(pg)
        self.cdp.on("Page.screencastFrame", self._frame)
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": W * SCALE,
                                               "maxHeight": H * SCALE, "everyNthFrame": 1})

    def _frame(self, ev):
        path = self.folder / f"{len(self.frames):05d}.jpg"
        path.write_bytes(base64.b64decode(ev["data"]))
        self.frames.append((path, ev["metadata"]["timestamp"]))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})

    def stop(self):
        try:
            self.cdp.send("Page.stopScreencast")
        except Exception as exc:  # noqa: BLE001 - the page may already be closing
            print(f"screencast stop: {exc}", flush=True)
        self.end = time.time()

    def encode(self, dest: Path) -> Path:
        if not self.frames:
            raise SystemExit("no frames captured")
        lines = []
        # Frames only arrive when the screen changes: hold the last one until the recording stopped.
        last = max(self.frames[-1][1] + 0.04, getattr(self, "end", 0.0))
        for (path, t), (_, t_next) in zip(self.frames, [*self.frames[1:], (None, last)], strict=True):
            lines += [f"file '{path}'", f"duration {max(0.001, t_next - t):.4f}"]
        lines.append(f"file '{self.frames[-1][0]}'")
        listing = self.folder / "frames.txt"
        listing.write_text("\n".join(lines) + "\n")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                        "-vf", f"fps=30,scale={W * SCALE}:{H * SCALE}", "-c:v", "libx264", "-crf", "14", "-preset", "slow",
                        "-pix_fmt", "yuv420p", str(dest)], check=True)
        return dest


if __name__ == "__main__":
    main()
