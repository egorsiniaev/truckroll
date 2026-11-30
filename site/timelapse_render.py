"""Turn time-lapse frames into a video. Run: python -I site/timelapse_render.py [--crop map] [--fps 30]

Crops come from layout.json, written while capturing:
  full        the whole page (default)
  map         only the isometric map
  map-header  the map with the KPI header above it, no side panel
  incidents   the incidents list
--from / --to pick a period by UTC time (YYYYMMDDTHHMM), e.g. one interesting afternoon.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def box_for(crop: str, lay: dict) -> tuple[int, int, int, int] | None:
    if crop == "full":
        return None
    if crop == "map-header":
        m, h = lay["map"], lay["header"]
        x0, y0 = min(m["x"], h["x"]), h["y"]
        x1 = max(m["x"] + m["width"], h["x"] + h["width"]) if h["width"] < lay["size"][0] * 0.95 else m["x"] + m["width"]
        return x0, y0, x1 - x0, m["y"] + m["height"] - y0
    b = lay[crop]
    return b["x"], b["y"], b["width"], b["height"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=Path.home() / "Movies" / "truckroll-timelapse")
    ap.add_argument("--crop", choices=["full", "map", "map-header", "incidents"], default="full")
    ap.add_argument("--fps", type=int, default=30, help="frames per second of video (30 fps = 15 min of real time per s)")
    ap.add_argument("--from", dest="start", default="", help="UTC, e.g. 20261201T0800")
    ap.add_argument("--to", dest="end", default="", help="UTC, e.g. 20261201T2000")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg not found")
    frames = sorted(f for f in (args.dir / "frames").glob("*.jpg")
                    if (not args.start or f.stem >= args.start) and (not args.end or f.stem <= args.end))
    if not frames:
        sys.exit("no frames in that period")
    lay = json.loads((args.dir / "layout.json").read_text())
    box = box_for(args.crop, lay)
    listing = args.dir / "frames.txt"
    listing.write_text("".join(f"file '{f.resolve()}'\nduration {1 / args.fps:.6f}\n" for f in frames)
                       + f"file '{frames[-1].resolve()}'\n")
    filters = [f"crop={box[2] // 2 * 2}:{box[3] // 2 * 2}:{box[0]}:{box[1]}"] if box else []
    filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
    out = args.out or args.dir / f"truckroll-{args.crop}-{frames[0].stem[:13]}-{frames[-1].stem[:13]}.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-stats", "-f", "concat", "-safe", "0", "-i", str(listing),
           "-vf", ",".join(filters), "-r", str(args.fps), "-c:v", "libx264", "-crf", "20", "-preset", "slow",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    print(f"{out}: {len(frames)} frames, {len(frames) / args.fps:.0f} s of video")


if __name__ == "__main__":
    main()
