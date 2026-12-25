"""Makes build/examples/EmotesExample.zip: four more emotes for the wheel, without any code. Only needs Python 3.
The emotes are the .json files in emotes/; their sounds are made here, yours come from a sound editor."""

import io
import math
import random
import struct
import wave
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
RATE = 44100


def wav(seconds, sample) -> bytes:
    """sample(t) from -1 to 1, t in seconds."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(16000 * sample(i / RATE))) for i in range(int(seconds * RATE))))
    return out.getvalue()


def make(target: Path, files: dict[str, bytes] = {}) -> None:
    """files: more of them, for the tests."""
    noise = random.Random(1)
    turn = 2 * math.pi
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / "manifest.json", "manifest.json")
        for emote in sorted((HERE / "emotes").glob("*.json")):
            z.write(emote, f"emotes/{emote.name}")
        # As long as the emote (0.8 s), so that they stay together: a loop repeats its sound without a gap.
        z.writestr("emotes/cheer.wav", wav(0.8, lambda t: 0.5 * abs(math.sin(turn * t / 0.8)) * math.sin(turn * (523 if t < 0.4 else 659) * t)))
        z.writestr("emotes/boop.wav", wav(0.18, lambda t: (1 - t / 0.18) * math.sin(turn * (900 - 2500 * t) * t)))
        z.writestr("emotes/bump.wav", wav(0.15, lambda t: (1 - t / 0.15) ** 2 * (0.7 * math.sin(turn * 110 * t) + 0.3 * noise.uniform(-1, 1))))
        for name, data in files.items():
            z.writestr(name, data)
    print("built", target)


if __name__ == "__main__":
    make(HERE.parents[1] / "build" / "examples" / "EmotesExample.zip")
