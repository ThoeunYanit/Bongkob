import io
import math
import struct
import wave

import numpy as np
import pytest
from PIL import Image

from bongkob import crypto

PASSWORD = "cadt-2026"


def _png(width=200, height=150, mode="RGB") -> bytes:
    channels = 4 if mode == "RGBA" else 3
    rng = np.random.default_rng(1)
    pixels = rng.integers(0, 256, (height, width, channels), dtype=np.uint8)
    out = io.BytesIO()
    Image.fromarray(pixels, mode).save(out, format="PNG")
    return out.getvalue()


@pytest.fixture
def png_cover() -> bytes:
    return _png()


@pytest.fixture
def make_png():
    return _png


@pytest.fixture
def jpeg_cover() -> bytes:
    out = io.BytesIO()
    Image.open(io.BytesIO(_png())).save(out, format="JPEG", quality=85)
    return out.getvalue()


@pytest.fixture
def wav_cover() -> bytes:
    rate = 44_100
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        samples = (int(8000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(rate))
        wav.writeframes(b"".join(struct.pack("<hh", s, s) for s in samples))  # 1 s, 440 Hz tone
    return out.getvalue()


@pytest.fixture
def text_payload() -> bytes:
    return crypto.encrypt(crypto.Secret.from_text("Meet at CADT library, 3pm"), PASSWORD)


@pytest.fixture
def file_secret() -> crypto.Secret:
    return crypto.Secret.from_file(b"%PDF-1.4 example report " * 40, "report.pdf")
