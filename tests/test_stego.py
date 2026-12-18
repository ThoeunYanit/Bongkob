import io

import numpy as np
import pytest
from PIL import Image

from bongkob import crypto, stego_audio, stego_image, stego_text
from bongkob.bits import CapacityError, NothingHidden
from tests.conftest import PASSWORD

COVER = "See you tomorrow at the coffee shop near school"


# ---------------------------------------------------------------- text

def test_text_looks_identical_to_cover(text_payload):
    assert stego_text.visible(stego_text.hide(COVER, text_payload)) == COVER


def test_text_round_trip(text_payload):
    stego = stego_text.hide(COVER, text_payload)
    assert crypto.decrypt(stego_text.extract(stego), PASSWORD).text == "Meet at CADT library, 3pm"


def test_text_short_cover_works(text_payload):
    for cover in ("Hi there", "Hello"):
        assert stego_text.extract(stego_text.hide(cover, text_payload)) == text_payload


def test_plain_text_has_nothing_hidden():
    with pytest.raises(NothingHidden):
        stego_text.extract(COVER)


# ---------------------------------------------------------------- image

@pytest.mark.parametrize("cover_name", ["png_cover", "jpeg_cover"])
def test_image_hides_a_file(request, cover_name, file_secret):
    cover = request.getfixturevalue(cover_name)
    png = stego_image.hide(cover, crypto.encrypt(file_secret, PASSWORD))
    out = crypto.decrypt(stego_image.extract(png), PASSWORD)
    assert (out.name, out.data) == ("report.pdf", file_secret.data)


def test_image_output_is_png(png_cover, text_payload):
    assert stego_image.hide(png_cover, text_payload).startswith(b"\x89PNG")


def test_image_changes_are_invisible(png_cover, text_payload):
    before = np.array(Image.open(io.BytesIO(png_cover))).astype(int)
    after = np.array(Image.open(io.BytesIO(stego_image.hide(png_cover, text_payload)))).astype(int)
    assert np.abs(before - after).max() <= 1


def test_image_keeps_transparency(make_png, text_payload):
    rgba = make_png(mode="RGBA")
    stego = stego_image.hide(rgba, text_payload)
    assert Image.open(io.BytesIO(stego)).mode == "RGBA"
    assert stego_image.extract(stego) == text_payload


def test_jpeg_compression_destroys_hidden_data(png_cover, text_payload):
    """Why stego images must be sent as a File, not as a Telegram photo."""
    out = io.BytesIO()
    Image.open(io.BytesIO(stego_image.hide(png_cover, text_payload))).save(out, format="JPEG", quality=87)
    with pytest.raises(Exception):
        crypto.decrypt(stego_image.extract(out.getvalue()), PASSWORD)


def test_image_too_small(make_png, file_secret):
    with pytest.raises(CapacityError):
        stego_image.hide(make_png(10, 10), crypto.encrypt(file_secret, PASSWORD))


def test_image_capacity(make_png):
    assert stego_image.capacity(make_png(200, 150)) == (200 * 150 * 3 - 32) // 8


# ---------------------------------------------------------------- audio

def test_audio_round_trip(wav_cover, text_payload):
    assert stego_audio.extract(stego_audio.hide(wav_cover, text_payload)) == text_payload


def test_audio_keeps_length_and_format(wav_cover, text_payload):
    stego = stego_audio.hide(wav_cover, text_payload)
    assert len(stego) == len(wav_cover)
    assert stego[:4] == b"RIFF"


def test_audio_too_small(wav_cover):
    with pytest.raises(CapacityError):
        stego_audio.hide(wav_cover, b"x" * 20_000)


# ---------------------------------------------------------------- Telegram message limit

def test_text_result_fits_in_one_telegram_message(text_payload):
    stego = stego_text.hide(COVER, text_payload)
    assert stego_text.message_length(stego) <= stego_text.MESSAGE_LIMIT


def test_text_too_big_for_one_message():
    big = crypto.encrypt(crypto.Secret.from_text("x" * 600), PASSWORD)
    with pytest.raises(CapacityError):
        stego_text.hide(COVER, big)


def test_payload_size_matches_encrypt(file_secret):
    assert crypto.payload_size(file_secret) == len(crypto.encrypt(file_secret, PASSWORD))