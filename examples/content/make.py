"""Makes build/examples/ContentExample.zip, a mod without any code: a golden, square-headed fork, square
carrots, and a "boing" for the menu's buttons. Only needs Python 3. A real mod's files come from an image editor, Blender
(File > Export > Wavefront) and a sound editor instead."""

import io
import math
import struct
import wave
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).parent
ORANGE, GREEN = (0.163, 0.142), (0.68, 0.992)  # on the picture the game's plants share, TFP_Atlas_1A


def png(width, height, pixel) -> bytes:
    rows = b"".join(b"\0" + b"".join(bytes(pixel(x, y)) for x in range(width)) for y in range(height))
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def boxes(*boxes) -> str:
    """An OBJ of boxes, each (centre, size, spot on the picture or None for all of it, how much the wind moves it)."""
    lines, points, spots = [], 0, 0
    corners = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (-0.5, 0.5)]
    faces = [(1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4)]
    for centre, size, spot, wind in boxes:
        lines += ["v " + " ".join(f"{c + s * k:.4f}" for c, s, k in zip(centre, size, corner)) + f" {wind} {wind} {wind}" for corner in corners]
        lines += [f"vt {u} {v}" for u, v in ([spot] * 4 if spot else [(0, 0), (1, 0), (1, 1), (0, 1)])]
        lines += ["f " + " ".join(f"{points + i}/{spots + t + 1}" for t, i in enumerate(face)) for face in faces]
        points += 8
        spots += 4
    return "\n".join(lines) + "\n"


def boing(seconds=0.35, rate=44100) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        n = int(seconds * rate)
        w.writeframes(b"".join(struct.pack("<h", int(12000 * (1 - i / n) ** 2 * math.sin(2 * math.pi * (300 + 500 * i / n) * i / rate))) for i in range(n)))
    return out.getvalue()


def make(target: Path, files: dict[str, bytes] = {}) -> None:
    """files: more of them, for the tests."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / "manifest.json", "manifest.json")
        z.writestr("textures/SM_Fork_M_Fork_BaseMap.png", png(64, 64, lambda x, y: (255, 190 + (x * y) % 40, 30)))
        z.writestr("models/SM_Fork.obj", boxes(((0, 0.05, 0), (0.05, 1.9, 0.05), None, 0), ((0, -0.9, 0), (0.05, 0.25, 0.35), None, 0)))
        carrot = boxes(((0, -0.05, 0), (0.22, 0.6, 0.22), ORANGE, 0), ((0, 0.38, 0), (0.1, 0.26, 0.1), GREEN, 1))
        z.writestr("models/Carrot_LOD0.obj", carrot)
        z.writestr("models/Carrot_LOD1.obj", carrot)
        z.writestr("sounds/UI SFX_MENU_Hover.wav", boing())
        for name, data in files.items():
            z.writestr(name, data)
    print("built", target)


if __name__ == "__main__":
    make(HERE.parents[1] / "build" / "examples" / "ContentExample.zip")
