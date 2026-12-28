"""Make docs/demo.gif from the real output of `ck demo`.

Needs Pillow and a monospace font (pass --font, or it tries Consolas, Menlo, DejaVu Sans Mono).
Run from the repo root:  python scripts/demo_gif.py
The command text and all output come from `ck demo` itself; only the timing is added.
"""

from __future__ import annotations

import argparse
import itertools
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = (13, 17, 23)
FG = (201, 209, 217)
DIM = (139, 148, 158)
GREEN = (126, 231, 135)
YELLOW = (227, 179, 65)
FONTS = [
    "C:/Windows/Fonts/consola.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]


def color(line: str):
    if line.startswith("$"):
        return GREEN
    if "DRY RUN" in line:
        return YELLOW
    if line.startswith(("DEMO:", "gap =", "Next:")):
        return DIM
    return FG


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font")
    ap.add_argument("--out", default="docs/demo.gif")
    ap.add_argument("--size", type=int, default=15)
    args = ap.parse_args()

    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"), PYTHONIOENCODING="utf-8")
    out = subprocess.run(
        [sys.executable, "-m", "compkeeper", "demo"], capture_output=True, text=True, check=True, env=env
    ).stdout.rstrip("\n")
    lines = out.splitlines()

    font_path = args.font or next(p for p in FONTS if Path(p).exists())
    font = ImageFont.truetype(font_path, args.size)
    cw = font.getbbox("M")[2]
    lh = int(args.size * 1.35)
    pad = 16
    cols = max(len(s) for s in lines) + 2
    rows = len(lines) + 2
    w, h = cols * cw + 2 * pad, rows * lh + 2 * pad

    def frame(shown: list[str], typing: str | None = None) -> Image.Image:
        im = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(im)
        y = pad
        if typing is not None:
            d.text((pad, y), "$ " + typing, font=font, fill=GREEN)
            y += lh
        for s in shown:
            d.text((pad, y), s, font=font, fill=color(s))
            y += lh
        return im.quantize(colors=16)

    frames, times = [], []
    cmd = "ck demo"
    for i in range(len(cmd) + 1):
        frames.append(frame([], cmd[:i]))
        times.append(500 if i == 0 else 90)
    times[-1] = 600

    # reveal one block at a time: a block starts at the header line or at each "$ ..." line
    starts = [0] + [i for i, s in enumerate(lines) if s.startswith("$")] + [len(lines)]
    for a, b in itertools.pairwise(starts):
        if a == b:
            continue
        frames.append(frame(lines[:b], cmd))
        times.append(2600 if b < len(lines) else 5000)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(args.out, save_all=True, append_images=frames[1:], duration=times, loop=0, optimize=True)
    total = sum(times) / 1000
    print(f"{args.out}: {len(frames)} frames, {total:.1f} s, {Path(args.out).stat().st_size / 1024:.0f} KB, {w}x{h}")


if __name__ == "__main__":
    main()
