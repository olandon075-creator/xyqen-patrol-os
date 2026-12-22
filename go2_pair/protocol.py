"""BLE provisioning protocol facts (see docs/GO2-PAIR-RESEARCH.md).

Original implementation from published protocol descriptions.
No exploit payload support: SSID/password are validated to reject
shell metacharacters because robot firmware mishandles them.
"""
from __future__ import annotations
import re
from dataclasses import dataclass

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000ffe2-0000-1000-8000-00805f9b34fb"
NAME_PREFIXES = ("Go2_",)
CHUNK = 14
TX, RX = 0x52, 0x51
INST_HANDSHAKE, INST_SERIAL, INST_INIT_WIFI = 1, 2, 3
INST_SSID, INST_PASSWORD, INST_COUNTRY = 4, 5, 6
MODE_AP, MODE_STA = 1, 2
HANDSHAKE_TOKEN = b"unitree"  # fixed protocol token, not a secret

_FORBIDDEN = set(';$`\\"\'|&<>(){}\n\r\t\x00')
def validate_credential(value: str, field: str, max_len: int) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} required")
    if any(c in _FORBIDDEN or ord(c) < 0x20 for c in value):
        raise ValueError(f"{field} contains forbidden characters")
    raw = value.encode("utf-8")
    if len(raw) > max_len:
        raise ValueError(f"{field} too long (>{max_len} bytes)")
    return raw

def validate_country(code: str) -> bytes:
    if not re.fullmatch(r"[A-Z]{2}", code or ""):
        raise ValueError("country must be two uppercase letters")
    return code.encode()

def checksum(body: bytes) -> int:
    return (-sum(body)) & 0xFF

def build_plaintext(instruction: int, payload: bytes = b"") -> bytes:
    if not 1 <= instruction <= 6:
        raise ValueError("unknown instruction")
    if len(payload) + 4 > 255:
        raise ValueError("payload too long")
    body = bytes([TX, len(payload) + 4, instruction]) + payload
    return body + bytes([checksum(body)])

@dataclass(frozen=True)
class Packet:
    instruction: int
    payload: bytes

def parse_plaintext(data: bytes) -> Packet:
    if len(data) < 5 or data[0] != RX:
        raise ValueError("bad response header")
    if len(data) != data[1]:
        raise ValueError("bad response length")
    if checksum(data[:-1]) != data[-1]:
        raise ValueError("bad response checksum")
    return Packet(data[2], data[3:-1])

def response_ok(data: bytes, expected: int) -> bool:
    try:
        p = parse_plaintext(data)
    except ValueError:
        return False
    return p.instruction == expected and p.payload[:1] == b"\x01"

def chunk_payloads(data: bytes) -> list[bytes]:
    total = max(1, (len(data) + CHUNK - 1) // CHUNK)
    return [bytes([i + 1, total]) + data[i*CHUNK:(i+1)*CHUNK]
            for i in range(total)]

def serial_from_manufacturer(manuf: dict | None) -> str | None:
    """CLAIMED (dimos): company-ID LE bytes + payload spell serial.
    Caller must not log/store SN beyond operator display."""
    if not manuf:
        return None
    cid, payload = next(iter(manuf.items()))
    try:
        s = (bytes([cid & 0xFF, (cid >> 8) & 0xFF]) + bytes(payload)).decode("ascii")
    except (UnicodeDecodeError, TypeError, ValueError):
        return None
    return s if re.fullmatch(r"[A-Za-z0-9]{8,32}", s) else None

def assemble_serial(chunks: dict[int, bytes], total: int) -> str | None:
    if total < 1 or len(chunks) < total:
        return None
    try:
        s = b"".join(chunks[i] for i in range(total)).decode("utf-8")
    except (KeyError, UnicodeDecodeError):
        return None
    return s.rstrip("\x00") or None
