"""Keep the short-lived login screen separate from the redacted diagnostic image."""
import base64
import re
import struct
import time

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.hpke import AEAD, KDF, KEM, Suite

SUITE = Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)
SIZE = (960, 660)
LIMIT = 1_800_000


def generate():
    private = X25519PrivateKey.generate()
    return private, base64.urlsafe_b64encode(private.public_key().public_bytes_raw()).decode("ascii")


def public_key(encoded):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}=", encoded):
        raise ValueError("bad public key")
    return X25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(encoded))


def binding(run_id, sha, purpose):
    if purpose not in ("login", "diagnostic"):
        raise ValueError("unexpected screen type")
    if not re.fullmatch("[0-9]{1,24}", run_id) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("invalid run")
    return f"Su-Drachen/douyin_auto/v4-display/{run_id}/{sha}/{purpose}".encode("ascii")


def validate(png):
    if not 32 < len(png) < LIMIT or not png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
        raise ValueError("invalid image")
    if struct.unpack(">II", png[16:24]) != SIZE:
        raise ValueError("unexpected dimensions")


def seal_frame(viewer, png, run_id, sha, *, purpose="login"):
    validate(png)
    return SUITE.encrypt(struct.pack(">Q", int(time.time())) + png,
                         public_key(viewer), binding(run_id, sha, purpose))


def open_frame(private, encrypted, run_id, sha, *, purpose="login"):
    if len(encrypted) > LIMIT + 128:
        raise ValueError("image too large")
    raw = SUITE.decrypt(encrypted, private, binding(run_id, sha, purpose))
    age = time.time() - struct.unpack(">Q", raw[:8])[0]
    if not -30 < age < (360 if purpose == "diagnostic" else 95):
        raise ValueError("expired")
    validate(raw[8:])
    return raw[8:]
