"""Audio carrier: least significant bit of every PCM sample in a WAV file.

WAV stores samples little-endian, so the first byte of each sample is its
lowest byte. Flipping its last bit changes the sound by 1/32768 of full scale
for 16-bit audio, which is inaudible. Only uncompressed WAV is supported:
MP3, OGG and voice notes are lossy and would erase the bits.
"""

import io
import wave

import numpy as np

from .bits import CapacityError, capacity_bytes, frame, unframe


def _read(data: bytes) -> tuple:
    """Return (WAV parameters, raw frame bytes as a writable uint8 array)."""
    with wave.open(io.BytesIO(data)) as wav:
        params = wav.getparams()
        frames = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.uint8).copy()
    return params, frames


def capacity(cover: bytes) -> int:
    params, frames = _read(cover)
    return capacity_bytes(frames.size // params.sampwidth)


def hide(cover: bytes, payload: bytes) -> bytes:
    params, frames = _read(cover)
    low_bytes = frames[::params.sampwidth]   # a view: writing to it changes frames

    bits = frame(payload)
    if bits.size > low_bytes.size:
        raise CapacityError(
            f"This audio holds {capacity_bytes(low_bytes.size)} bytes; the secret needs {len(payload)}."
        )
    low_bytes[:bits.size] = (low_bytes[:bits.size] & 0xFE) | bits

    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setparams(params)
        wav.writeframes(frames.tobytes())
    return out.getvalue()


def extract(stego: bytes) -> bytes:
    params, frames = _read(stego)
    return unframe(frames[::params.sampwidth] & 1)
