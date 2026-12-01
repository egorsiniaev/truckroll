"""Cut the four day-part clips into one short video for a post. Run: python -I site/cut.py [--dir DIR]

Takes the newest clip per phase from site/clip.py, keeps the best seconds of each, adds a caption per part, a title
card and an end card, and joins them with short cross-fades. Output: truckroll-day-<date>.mp4 (1920x1080, H.264).
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

FONT = "/System/Library/Fonts/HelveticaNeue.ttc"
FADE = 0.5
CARD_S = 3.0
# Per clip: the spans kept (start s, end s, caption) and an optional crop (x, y, w, h) zoomed to full frame.
REPORT_PANE = (410, 70, 1500, 844)  # the report on the reports page, about 1.3x so its text reads in a feed
PLAN = {
    "morning": ([(4, 14, "Morning · 50 chargers on real OCPP, real Dutch power prices")], None),
    "day": ([(1, 11, "Day · faults injected every few minutes, the incident engine responds")], None),
    "evening": ([(3, 13, "Evening rush · queues, grid caps and the price peak")], None),
    "night": ([(3, 12, "Night · fleet vans charge, the battery fills on cheap power")], None),
    "reports": ([(2, 13, "Every incident gets a post-mortem, drafted by AI and approved by a person"),
                 (16, 26, "NIS2: early warning, notification and final report, pre-filled from our records"),
                 (29, 38, "CRA: the exploited vulnerability, the fix rollout and the advisory to users"),
                 (40, 50, "A daily NIS2 and CRA report, with a PDF for the audit file")], REPORT_PANE),
}
TITLE = ("Truckroll", "An EV charging network that breaks on purpose")
END = ("truckroll.siniaev.dev", "Live, open, and every bad number stays in")


def newest(folder: Path, phase: str) -> Path | None:
    """Newest clip of a phase; the sharp .mp4 recordings win over older .webm ones from the same minute or before."""
    clips = sorted(folder.glob(f"{phase}-*.mp4")) or sorted(folder.glob(f"{phase}-*.webm"))
    return clips[-1] if clips else None


def width_of(path: Path) -> int:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


def text_file(tmp: Path, name: str, text: str) -> str:
    p = tmp / f"{name}.txt"
    p.write_text(text)
    return str(p).replace(":", "\\:")


def card(tmp: Path, name: str, big: str, small: str) -> str:
    return (f"color=c=0x111827:s=1920x1080:r=30:d={CARD_S},"
            f"drawtext=fontfile={FONT}:textfile={text_file(tmp, name + '1', big)}:fontcolor=white:fontsize=96:"
            f"x=(w-text_w)/2:y=(h-text_h)/2-50,"
            f"drawtext=fontfile={FONT}:textfile={text_file(tmp, name + '2', small)}:fontcolor=0xd1d5db:fontsize=40:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+60,format=yuv420p")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=Path.home() / "Movies" / "truckroll-clips")
    args = ap.parse_args()
    found = {ph: newest(args.dir, ph) for ph in PLAN}
    missing = [ph for ph, f in found.items() if f is None]
    if missing:
        sys.exit(f"missing clips: {', '.join(missing)}")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        inputs, chains, lengths = [], [], []
        chains.append(f"{card(tmp, 'title', *TITLE)}[v0]")
        lengths.append(CARD_S)
        n = 1
        for phase, (spans, crop) in PLAN.items():
            k = width_of(found[phase]) / 1920  # crops are in page pixels; sharp clips are recorded at 2x
            zoom = f"crop={round(crop[2] * k)}:{round(crop[3] * k)}:{round(crop[0] * k)}:{round(crop[1] * k)}," if crop else ""
            for k, (a, b, caption) in enumerate(spans):
                cap = text_file(tmp, f"{phase}{k}", caption)
                inputs += ["-ss", str(a), "-t", str(b - a), "-i", str(found[phase])]
                idx = len(inputs) // 6 - 1
                chains.append(
                    f"[{idx}:v]fps=30,{zoom}scale=1920:1080:flags=lanczos,setsar=1,setpts=PTS-STARTPTS,"
                    f"drawbox=x=0:y=ih-110:w=iw:h=110:color=black@0.55:t=fill,"
                    f"drawtext=fontfile={FONT}:textfile={cap}:fontcolor=white:fontsize=44:x=60:y=h-78,"
                    f"format=yuv420p[v{n}]")
                lengths.append(b - a)
                n += 1
        chains.append(f"{card(tmp, 'end', *END)}[v{n}]")
        lengths.append(CARD_S)
        # Cross-fade everything in order; each fade starts FADE before the running end.
        prev, total = "v0", lengths[0]
        for i in range(1, n + 1):
            total -= FADE
            chains.append(f"[{prev}][v{i}]xfade=transition=fade:duration={FADE}:offset={total:.2f}[x{i}]")
            total += lengths[i]
            prev = f"x{i}"
        day = found["morning"].stem.split("-")[1]
        out = args.dir / f"truckroll-day-{day}.mp4"
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-stats", *inputs, "-filter_complex", ";".join(chains),
               "-map", f"[{prev}]", "-c:v", "libx264", "-crf", "18", "-preset", "slow", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(out)]
        subprocess.run(cmd, check=True)
    print(f"{out}: {total:.0f} s")


if __name__ == "__main__":
    main()
