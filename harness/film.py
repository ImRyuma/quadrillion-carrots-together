"""Pictures of the animations, drawn without the game (harness/avatarcheck --film).

    python harness/film.py sheet out.png clip[:model[:view]]...   a strip of 10 moments per clip
    python harness/film.py movie out.webp columns clip...         all side by side, moving
"""
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
DOTNET = HERE.parent / "tools" / "dotnet" / "dotnet.exe"


def film(clips):
    with tempfile.TemporaryDirectory() as folder:
        raw = os.path.join(folder, "film.raw")
        subprocess.run([str(DOTNET), "run", "-c", "Release", "--project", str(HERE / "avatarcheck"), "--", "--film", raw, *clips], check=True)
        with open(raw, "rb") as f:
            w, h, rate, n = struct.unpack("4i", f.read(16))
            all_ = {}
            for _ in range(n):
                name = f.read(f.read(1)[0]).decode()
                count = struct.unpack("i", f.read(4))[0]
                all_[name] = np.frombuffer(f.read(count * w * h * 3), np.uint8).reshape(count, h, w, 3)
            return all_, rate


def main():
    kind, out, *rest = sys.argv[1:]
    if kind == "sheet":
        clips, _ = film(rest)
        rows = []
        for name, frames in clips.items():
            row = Image.fromarray(np.concatenate([frames[i] for i in np.linspace(0, len(frames) - 1, 10).astype(int)], 1))
            ImageDraw.Draw(row).text((6, 4), name, fill=(20, 20, 20), font_size=20)
            rows.append(np.array(row))
        Image.fromarray(np.concatenate(rows)).save(out)
    else:
        columns = int(rest[0])
        clips, rate = film(rest[1:])
        seconds = 8
        pictures = []
        for i in range(0, seconds * rate, 2):
            cells = []
            for name, frames in clips.items():
                cell = Image.fromarray(frames[i % len(frames)])
                ImageDraw.Draw(cell).text((8, 6), name.split(":")[0], fill=(20, 20, 20), font_size=18)
                cells.append(np.array(cell))
            while len(cells) % columns:
                cells.append(np.full_like(cells[0], 255))
            pictures.append(Image.fromarray(np.concatenate([np.concatenate(cells[r:r + columns], 1) for r in range(0, len(cells), columns)])))
        pictures[0].save(out, save_all=True, append_images=pictures[1:], duration=2000 // rate, loop=0, quality=70, method=2)


if __name__ == "__main__":
    main()
