import pytest

from bongkob import crypto
from tests.conftest import PASSWORD


def test_text_round_trip():
    payload = crypto.encrypt(crypto.Secret.from_text("hello 🔒"), PASSWORD)
    assert crypto.decrypt(payload, PASSWORD).text == "hello 🔒"


def test_file_round_trip_keeps_name(file_secret):
    out = crypto.decrypt(crypto.encrypt(file_secret, PASSWORD), PASSWORD)
    assert out.kind == crypto.KIND_FILE
    assert out.name == "report.pdf"
    assert out.data == file_secret.data


def test_same_input_gives_different_ciphertext():
    secret = crypto.Secret.from_text("same message")
    assert crypto.encrypt(secret, PASSWORD) != crypto.encrypt(secret, PASSWORD)


def test_filename_is_not_visible_in_payload(file_secret):
    assert b"report.pdf" not in crypto.encrypt(file_secret, PASSWORD)


def test_wrong_password_rejected(text_payload):
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(text_payload, "wrong-password-1")


def test_tampered_ciphertext_rejected(text_payload):
    tampered = bytearray(text_payload)
    tampered[-5] ^= 0x01
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt(bytes(tampered), PASSWORD)


def test_tampered_header_rejected(text_payload):
    with pytest.raises(crypto.NotBongkobPayload):
        crypto.decrypt(b"X" + text_payload[1:], PASSWORD)


@pytest.mark.parametrize("password", ["short1", "12345678", "onlyletters"])
def test_weak_passwords_rejected(password):
    assert crypto.check_password(password) is not None


def test_good_password_accepted():
    assert crypto.check_password("library-3pm") is None
