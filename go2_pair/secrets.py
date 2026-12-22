"""Load BLE AES key/IV from secret.env (0600). Never hardcode/log."""
from __future__ import annotations
import os, stat

def load_ble_key_iv(path: str = "secret.env") -> tuple[bytes, bytes]:
    st = os.stat(path)
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise PermissionError("secret.env must be chmod 600")
    vals = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    try:
        key = bytes.fromhex(vals["GO2_BLE_AES_KEY_HEX"])
        iv = bytes.fromhex(vals["GO2_BLE_AES_IV_HEX"])
    except (KeyError, ValueError):
        raise ValueError("GO2_BLE_AES_KEY_HEX/IV_HEX missing or not hex") from None
    if len(key) != 16 or len(iv) != 16:
        raise ValueError("BLE AES key/IV must be 16 bytes each")
    return key, iv

class AesCfbCipher:
    """AES-CFB128 via optional `cryptography` (pin before live use)."""
    def __init__(self, key: bytes, iv: bytes):
        try:
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        except ImportError:
            raise RuntimeError("install pinned `cryptography` for real BLE; mock needs none") from None
        self._make = lambda: Cipher(algorithms.AES(key), modes.CFB(iv))
    def encrypt(self, data: bytes) -> bytes:
        e = self._make().encryptor(); return e.update(data) + e.finalize()
    def decrypt(self, data: bytes) -> bytes:
        d = self._make().decryptor(); return d.update(data) + d.finalize()
