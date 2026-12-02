"""Cut the day-part clips into one short video for a post. Run: python -I site/cut.py [--dir DIR] [--music FILE]

Takes the newest clip per phase from site/clip.py, keeps the best seconds of each, puts captions on them (the title
over the opening map, no static title card), slowly zooms the report pages, ends on a card, and joins everything with
short cross-fades. Output: truckroll-day-<date>.mp4 (1920x1080, H.264); --music adds the track, trimmed to length
with fades and normalised loudness. The video has to work muted: LinkedIn autoplays without sound.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

FONT = "/System/Library/Fonts/HelveticaNeue.ttc"
FADE = 0.5
CARD_S = 3.0
CAPTION_PX = 66  # readable in a phone feed; keep captions to 45 characters
CAPTION_BAR = 140
MAX_CAPTION = 45
ZOOM_PER_S = 0.016  # slow push-in on report pages instead of a still, anchored top left so headings stay in frame
MUSIC_FADE_IN, MUSIC_FADE_OUT = 1.0, 2.0
MUSIC_LUFS, MUSIC_PEAK = -14, -1.0
REPORT_PANE = (410, 70, 1500, 844)  # the report on the reports page, about 1.3x so its text reads in a feed
INCIDENT_BOX = (16, 70, 1280, 720)  # the incident list with an opened timeline, 1.5x


@dataclass(frozen=True)
class Seg:
    phase: str
    start: float
    end: float
    captions: tuple[tuple[float, float, str], ...]  # (from s, to s) within the segment
    crop: tuple[int, int, int, int] | None = None  # page pixels (x, y, w, h), zoomed to full frame
    zoom: bool = False
    title: bool = False  # the video's title over the first seconds


PLAN = [
    Seg("morning", 4, 13, ((3.5, 9, "50 chargers on real OCPP, real power prices"),), title=True),
    Seg("day", 3.5, 9.5, ((0, 6, "A fault starts: card checks take 35 s"),)),
    Seg("day", 38, 47, ((0, 4.5, "Detected at once; the AI agent triages it"),
                        (4.5, 9, "A person decides; no answer means the default")), INCIDENT_BOX, zoom=True),
    Seg("evening", 1063.6, 1070.6, ((0, 7, "Evening rush: queues, grid caps, price peak"),)),  # 1 Dec clip: only its end moves
    Seg("night", 3, 9, ((0, 6, "Night: batteries fill up on cheap power"),)),
    Seg("reports", 0.5, 5.5, ((0, 5, "AI drafts the post-mortem, a person approves"),), REPORT_PANE, zoom=True),
    Seg("reports", 14.5, 19.5, ((0, 5, "NIS2 filing pack, pre-filled from our records"),), REPORT_PANE, zoom=True),
    Seg("reports", 41.5, 46.5, ((0, 5, "Daily NIS2 and CRA report, with a PDF"),), REPORT_PANE),  # zoom hides the PDF button
]
TITLE = ("Truckroll", "An EV charging network that breaks on purpose")
TITLE_S = 3.5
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
            f"drawtext=fontfile={FONT}:textfile={text_file(tmp, name + '2', small)}:fontcolor=0xd1d5db:fontsize=48:"
            f"x=(w-text_w)/2:y=(h-text_h)/2+60,format=yuv420p")


def overlays(tmp: Path, seg: Seg, n: int) -> str:
    """Caption bar per caption, shown only during its own seconds; the title is a centred box."""
    parts = []
    for i, (a, b, text) in enumerate(seg.captions):
        on = f"enable='between(t,{a},{b})'"
        parts.append(f"drawbox=x=0:y=ih-{CAPTION_BAR}:w=iw:h={CAPTION_BAR}:color=black@0.6:t=fill:{on}")
        parts.append(f"drawtext=fontfile={FONT}:textfile={text_file(tmp, f'c{n}_{i}', text)}:fontcolor=white:"
                     f"fontsize={CAPTION_PX}:x=60:y=h-{CAPTION_BAR}+(({CAPTION_BAR}-text_h)/2):{on}")
    if seg.title:
        on = f"enable='lt(t,{TITLE_S})'"
        parts.append(f"drawbox=x=0:y=ih/2-170:w=iw:h=300:color=0x111827@0.82:t=fill:{on}")
        parts.append(f"drawtext=fontfile={FONT}:textfile={text_file(tmp, 'title1', TITLE[0])}:fontcolor=white:"
                     f"fontsize=110:x=(w-text_w)/2:y=h/2-130:{on}")
        parts.append(f"drawtext=fontfile={FONT}:textfile={text_file(tmp, 'title2', TITLE[1])}:fontcolor=0xd1d5db:"
                     f"fontsize=60:x=(w-text_w)/2:y=h/2+20:{on}")
    return ",".join(parts)


def music_filter(path: Path, total: float) -> str:
    """Trim and fade the track, then normalise in two passes: one-pass loudnorm misses by 1-2 LU on a short cut."""
    shape = (f"atrim=0:{total:.2f},asetpts=PTS-STARTPTS,afade=t=in:d={MUSIC_FADE_IN},"
             f"afade=t=out:st={total - MUSIC_FADE_OUT:.2f}:d={MUSIC_FADE_OUT}")
    target = f"loudnorm=I={MUSIC_LUFS}:TP={MUSIC_PEAK}:LRA=11"
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                            f"{shape},{target}:print_format=json", "-f", "null", "-"],
                           capture_output=True, text=True, check=True).stderr
    m = json.loads(probe[probe.rindex("{"):probe.rindex("}") + 1])
    return (f"{shape},{target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:"
            f"measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")


def check_plan() -> None:
    long = [text for seg in PLAN for _, _, text in seg.captions if len(text) > MAX_CAPTION]
    if long:
        sys.exit(f"captions over {MAX_CAPTION} characters: {long}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=Path.home() / "Movies" / "truckroll-clips")
    ap.add_argument("--music", type=Path, help="audio file to lay under the cut")
    args = ap.parse_args()
    check_plan()
    found = {seg.phase: newest(args.dir, seg.phase) for seg in PLAN}
    missing = [ph for ph, f in found.items() if f is None]
    if missing:
        sys.exit(f"missing clips: {', '.join(missing)}")
    if args.music and not args.music.is_file():
        sys.exit(f"music file not found: {args.music}")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        inputs, chains, lengths = [], [], []
        for n, seg in enumerate(PLAN):
            k = width_of(found[seg.phase]) / 1920  # crops are in page pixels; sharp clips are recorded at 2x
            c = seg.crop
            crop = f"crop={round(c[2] * k)}:{round(c[3] * k)}:{round(c[0] * k)}:{round(c[1] * k)}," if c else ""
            zoom = (f"zoompan=z='1+{ZOOM_PER_S}*in/30':x=0:y=0:d=1:s=1920x1080:fps=30,"
                    if seg.zoom else "")
            inputs += ["-ss", str(seg.start), "-t", str(seg.end - seg.start), "-i", str(found[seg.phase])]
            chains.append(f"[{n}:v]fps=30,{crop}scale=1920:1080:flags=lanczos,{zoom}setsar=1,setpts=PTS-STARTPTS,"
                          f"{overlays(tmp, seg, n)},format=yuv420p[v{n}]")
            lengths.append(seg.end - seg.start)
        last = len(PLAN)
        chains.append(f"{card(tmp, 'end', *END)}[v{last}]")
        lengths.append(CARD_S)
        # Cross-fade everything in order; each fade starts FADE before the running end.
        prev, total = "v0", lengths[0]
        for i in range(1, last + 1):
            total -= FADE
            chains.append(f"[{prev}][v{i}]xfade=transition=fade:duration={FADE}:offset={total:.2f}[x{i}]")
            total += lengths[i]
            prev = f"x{i}"
        audio = []
        if args.music:
            inputs += ["-i", str(args.music)]
            chains.append(f"[{last}:a]{music_filter(args.music, total)},aresample=48000[aout]")
            audio = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest"]
        day = found["morning"].stem.split("-")[1]
        out = args.dir / f"truckroll-day-{day}.mp4"
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-stats", *inputs, "-filter_complex", ";".join(chains),
               "-map", f"[{prev}]", *audio, "-c:v", "libx264", "-crf", "18", "-preset", "slow", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(out)]
        subprocess.run(cmd, check=True)
    print(f"{out}: {total:.0f} s")


if __name__ == "__main__":
    main()
