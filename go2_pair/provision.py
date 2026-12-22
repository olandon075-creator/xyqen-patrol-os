"""Provisioning flow + LAN handoff. No cloud, no OTA, no motion."""
from __future__ import annotations
import asyncio, ipaddress
from . import protocol as P

class ProvisionError(RuntimeError): pass

class Session:
    def __init__(self, transport, cipher):
        self.t, self.cipher = transport, cipher
        self._event, self._last = asyncio.Event(), None
        self._serial_chunks, self._serial_total = {}, 0
    def on_notify(self, data: bytes):
        try: pkt = P.parse_plaintext(self.cipher.decrypt(data))
        except ValueError: return
        if pkt.instruction == P.INST_SERIAL and len(pkt.payload) >= 2:
            idx, total = pkt.payload[0], pkt.payload[1]
            # dimos RX serial idx is 0-based in its assembly; accept both
            self._serial_chunks[idx] = pkt.payload[2:]
            self._serial_total = total
            if len(self._serial_chunks) >= total: self._event.set()
        else:
            self._last, _ = pkt, self._event.set()
    async def _send(self, inst, payload=b""):
        await self.t.write(self.cipher.encrypt(P.build_plaintext(inst, payload)))
    async def _validated(self, inst, payload=b"", timeout=10.0):
        self._event.clear(); self._last = None
        await self._send(inst, payload)
        try: await asyncio.wait_for(self._event.wait(), timeout)
        except asyncio.TimeoutError:
            raise ProvisionError(f"timeout waiting instruction {inst}") from None
        if not self._last or self._last.instruction != inst or self._last.payload[:1] != b"\x01":
            raise ProvisionError(f"invalid response instruction {inst}")
    async def _chunked(self, inst, data: bytes):
        parts = P.chunk_payloads(data)
        for part in parts[:-1]:
            await self._send(inst, part); await asyncio.sleep(0.1)
        await self._validated(inst, parts[-1])
    async def provision_sta(self, ssid: str, password: str, country="US",
                            settle_s=0.35, read_serial=True) -> dict:
        ssid_b = P.validate_credential(ssid, "ssid", 32)
        pass_b = P.validate_credential(password, "password", 63)
        country_b = P.validate_country(country)
        await self.t.start_notify(self.on_notify)
        await asyncio.sleep(settle_s)
        await self._validated(P.INST_HANDSHAKE, bytes([0, 0]) + P.HANDSHAKE_TOKEN)
        serial = None
        if read_serial:
            self._event.clear()
            await self._send(P.INST_SERIAL, bytes([0]))
            try: await asyncio.wait_for(self._event.wait(), 2.0)
            except asyncio.TimeoutError: pass
            # normalize possible 1-based chunk indexes
            chunks = self._serial_chunks
            if chunks and min(chunks) == 1:
                chunks = {k - 1: v for k, v in chunks.items()}
            serial = P.assemble_serial(chunks, self._serial_total)
        await self._validated(P.INST_INIT_WIFI, bytes([P.MODE_STA]))
        await self._chunked(P.INST_SSID, ssid_b)
        await self._chunked(P.INST_PASSWORD, pass_b)
        await self._validated(P.INST_COUNTRY, bytes([1]) + country_b + b"\x00")
        return {"provisioned": True, "mode": "STA", "serial": serial,
                "cloud_binding": False, "ota": "declined",
                "claim": "mock/claimed only until tested on real Air"}

def handoff_plan(robot_ip: str) -> dict:
    """LAN-only handoff into Patrol OS governor. Motion still refused."""
    ip = ipaddress.ip_address(robot_ip)
    if not (ip.is_private or ip.is_loopback):
        raise ValueError("robot IP must be LAN/private (no cloud/remote)")
    return {"transport": "unitree_webrtc_connect LocalSTA (claimed)",
            "robot_ip": str(ip), "signaling": [9991, 8081],
            "governor_caps": {"max_speed": 0.6, "max_turn": 0.8},
            "real_adapter": "RealWebRTCAdapter refuses motion until T0-T11",
            "cloud_binding": False, "ota": "declined"}
