"""
Authenticated Encryption Utility for Player Hands.
Ensures cards are stored encrypted at rest in the database and cannot be tampered with.
"""
import base64
import hashlib
import hmac
import json
import secrets
from django.conf import settings


def _derive_keys() -> tuple[bytes, bytes]:
    secret = settings.SECRET_KEY.encode('utf-8')
    enc_key = hashlib.sha256(b'teenpatti-enc-' + secret).digest()
    mac_key = hashlib.sha256(b'teenpatti-mac-' + secret).digest()
    return enc_key, mac_key


def encrypt_cards(cards: list) -> str:
    """Encrypts a list of 3 card dicts with nonce + HMAC-SHA256 integrity tag."""
    enc_key, mac_key = _derive_keys()
    plaintext = json.dumps(cards, separators=(',', ':')).encode('utf-8')
    nonce = secrets.token_bytes(16)

    # Keystream XOR via SHA-256 counter blocks
    keystream = bytearray()
    counter = 0
    while len(keystream) < len(plaintext):
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, 'big')).digest()
        keystream.extend(block)
        counter += 1

    ciphertext = bytes(p ^ k for p, k in zip(plaintext, keystream[:len(plaintext)]))
    tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    payload = nonce + tag + ciphertext
    return base64.urlsafe_b64encode(payload).decode('ascii')


def decrypt_cards(token: str) -> list:
    """Verifies HMAC and decrypts stored card list."""
    enc_key, mac_key = _derive_keys()
    raw = base64.urlsafe_b64decode(token.encode('ascii'))
    nonce = raw[:16]
    tag = raw[16:48]
    ciphertext = raw[48:]

    expected_tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Encrypted hand integrity check failed.")

    keystream = bytearray()
    counter = 0
    while len(keystream) < len(ciphertext):
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, 'big')).digest()
        keystream.extend(block)
        counter += 1

    plaintext = bytes(c ^ k for c, k in zip(ciphertext, keystream[:len(ciphertext)]))
    return json.loads(plaintext.decode('utf-8'))

