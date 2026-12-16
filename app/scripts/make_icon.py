#!/usr/bin/env python3
"""Draw Work For Me's AppIcon.icns: a sheet from an order pad with a
ballpoint loop around the job. Needs Pillow (pip install pillow).

Usage: python3 app/scripts/make_icon.py [output.icns] [--png preview.png]
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

PAPER = (247, 248, 249)
RULE = (196, 206, 232)
MARGIN = (242, 167, 184)  # carbon-copy pink margin rule
BALLPOINT = (33, 64, 184)
CANARY = (245, 217, 74)
EDGE = (28, 32, 48)

S = 1024  # master size; every size is downsampled from it


def loop_points(cx: float, cy: float, rx: float, ry: float, turns: float = 1.12, n: int = 400):
    """Same curve as InkLoop.path in the app: a loop that overshoots its start."""
    pts = []
    for i in range(n + 1):
        u = i / n
        a = -2.0 + u * turns * 2 * math.pi
        wobble = 1 + 0.05 * math.sin(3 * a + 0.7) + 0.03 * math.sin(5 * a)
        drift = 1 + 0.07 * u
        pts.append((cx + rx * math.cos(a) * wobble * drift, cy + ry * math.sin(a) * wobble * drift))
    return pts


def stroke(draw: ImageDraw.ImageDraw, pts, width: float, fill) -> None:
    """A round-capped polyline (Pillow's joints are square, so dot each vertex)."""
    r = width / 2
    draw.line(pts, fill=fill, width=round(width))
    for x, y in pts:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def master() -> Image.Image:
    k = 4  # supersample for clean edges
    s = S * k
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    inset = s * 100 / 1024
    box = (inset, inset, s - inset, s - inset)
    radius = (box[2] - box[0]) * 0.225

    # Short, crisp shadow under the sheet.
    shadow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (box[0], box[1] + s * 0.012, box[2], box[3] + s * 0.012), radius, fill=(0, 0, 0, 70)
    )
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(s * 0.014)))

    sheet = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(sheet)
    d.rounded_rectangle(box, radius, fill=PAPER + (255,))

    # Ruled lines and the pink margin, like an order pad.
    top, bottom = box[1] + s * 0.20, box[3] - s * 0.12
    rows = 6
    for i in range(rows):
        y = top + (bottom - top) * i / (rows - 1)
        d.line((box[0], y, box[2], y), fill=RULE + (255,), width=round(s * 0.006))
    mx = box[0] + s * 0.16
    d.line((mx, box[1], mx, box[3]), fill=MARGIN + (255,), width=round(s * 0.008))

    # The job: a canary tag on one line, circled in ballpoint.
    cx, cy = s * 0.54, s * 0.53
    tag_w, tag_h = s * 0.26, s * 0.085
    d.rounded_rectangle(
        (cx - tag_w / 2, cy - tag_h / 2, cx + tag_w / 2, cy + tag_h / 2), s * 0.018, fill=CANARY + (255,)
    )
    stroke(d, loop_points(cx, cy, s * 0.255, s * 0.185), s * 0.052, BALLPOINT + (255,))

    # Clip everything to the sheet, then a hairline edge.
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius, fill=255)
    clipped = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    clipped.paste(sheet, (0, 0), mask)
    img.alpha_composite(clipped)
    ImageDraw.Draw(img).rounded_rectangle(box, radius, outline=EDGE + (40,), width=round(s * 0.003))

    return img.resize((S, S), Image.LANCZOS)


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else Path(__file__).resolve().parents[1] / "Resources" / "AppIcon.icns"
    m = master()
    if "--png" in argv:
        m.save(argv[argv.index("--png") + 1])
    sizes = [(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)]
    m.save(out, format="ICNS", sizes=sizes)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
