"""AES-256-GCM records, byte-compatible with cloud/shared/crypto.js (WebCrypto): PBKDF2-SHA256 key, a fresh 12-byte iv per
record, and the record's own id, kind and version bound in as additional data, so a record cannot be moved to another id.
The passphrase never leaves the devices; the cloud only ever holds the {iv, ct} strings."""

import base64
import hashlib
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ITERATIONS = 600000  # same figure as the phone; the real value is stored with the salt in the cloud


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def new_salt() -> str:
    return b64(os.urandom(16))


def derive_key(passphrase: str, salt_b64: str, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), base64.b64decode(salt_b64), iterations, dklen=32)


def _aad(r: dict) -> bytes:
    return f"{r['id']}|{r['kind']}|{r['v']}".encode("utf-8")


def encrypt_record(key: bytes, meta: dict, payload) -> dict:
    """meta: {id, kind, v, updated_at} -> the record to push."""
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(
        iv, json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), _aad(meta)
    )
    return {
        "id": meta["id"],
        "kind": meta["kind"],
        "v": meta["v"],
        "updated_at": meta["updated_at"],
        "iv": b64(iv),
        "ct": b64(ct),
    }


def decrypt_record(key: bytes, rec: dict):
    """Raises on a wrong key, changed data, or a record moved to another id, kind or version."""
    pt = AESGCM(key).decrypt(base64.b64decode(rec["iv"]), base64.b64decode(rec["ct"]), _aad(rec))
    return json.loads(pt.decode("utf-8"))


def encrypt_text(key: bytes, text: str) -> dict:
    """Plain {iv, ct} with no additional data: the passphrase check value (JS encrypt())."""
    iv = os.urandom(12)
    return {"iv": b64(iv), "ct": b64(AESGCM(key).encrypt(iv, text.encode("utf-8"), None))}


def decrypt_text(key: bytes, rec: dict) -> str:
    return AESGCM(key).decrypt(base64.b64decode(rec["iv"]), base64.b64decode(rec["ct"]), None).decode("utf-8")
