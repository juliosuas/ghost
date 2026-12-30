"""Render docs/screenshots/demo.gif from real Ghost CLI output.

Every frame shows stdout of the commands below, run against the synthetic
sample case. The script does not call investigate and does not open sockets
beyond the local CLI process.

Requires pyte and pillow::

    python3 scripts/render_demo_gif.py
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pyte
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots" / "demo.gif"
COLS, ROWS = 84, 28
PAD, TOP, LINE_H = 16, 34, 18
BG, FG = (22, 24, 33), (220, 223, 228)

COMMANDS = [
    ("python3 -m ghost import examples/sample-username-case.json", 1400),
    ("python3 -m ghost list", 2200),
    ("python3 -m ghost show a1b2c3d4", 2600),
    ("python3 -m ghost export a1b2c3d4 -o /tmp/ghost-demo-case.json", 1200),
]


def load_font():
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    if os.path.exists(path):
        return ImageFont.truetype(path, 14)
    return ImageFont.load_default()


class Recorder:
    def __init__(self):
        self.font = load_font()
        self.cell_w = 8
        self.width = COLS * self.cell_w + 2 * PAD
        self.height = ROWS * LINE_H + PAD + TOP
        self.screen = pyte.Screen(COLS, ROWS)
        self.stream = pyte.ByteStream(self.screen)
        self.frames: list[tuple[Image.Image, int]] = []

    def snap(self, ms: int) -> None:
        img = Image.new("RGB", (self.width, self.height), BG)
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 0, self.width, TOP - 10], fill=(34, 36, 48))
        draw.text((PAD, 8), "ghost 1.0 synthetic case-file demo", font=self.font, fill=(150, 155, 170))
        for y in range(ROWS):
            row = self.screen.buffer[y]
            for x in range(COLS):
                cell = row[x]
                if cell.data == " ":
                    continue
                px, py = PAD + x * self.cell_w, TOP + y * LINE_H
                draw.text((px, py), cell.data, font=self.font, fill=FG)
        self.frames.append((img, ms))

    def feed(self, data: bytes) -> None:
        self.stream.feed(data)

    def run(self, cmd: str, hold: int, env: dict[str, str]) -> None:
        self.feed(b"$ ")
        self.snap(300)
        self.feed(cmd.encode() + b"\r\n")
        self.snap(250)
        out = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=ROOT)
        self.feed(out.stdout.replace(b"\n", b"\r\n"))
        self.snap(hold)

    def save(self) -> None:
        images = [frame for frame, _ in self.frames]
        durations = [ms for _, ms in self.frames]
        images[0].save(OUT, save_all=True, append_images=images[1:], duration=durations, loop=0, optimize=True)


def main() -> None:
    rec = Recorder()
    rec.feed(b"Ghost: synthetic case file with provenance\r\n\r\n")
    rec.snap(800)
    env = dict(os.environ, GHOST_HOME="/tmp/ghost-demo-home", COLUMNS=str(COLS), TERM="xterm-256color")
    env.pop("DATABASE_URL", None)
    for cmd, hold in COMMANDS:
        rec.run(cmd, hold, env)
    rec.save()
    Path("/tmp/ghost-demo-case.json").unlink(missing_ok=True)
    print(f"wrote {OUT} ({len(rec.frames)} frames)")


if __name__ == "__main__":
    main()
