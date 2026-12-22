"""Transports: Mock (tests/demo) and lazy Bleak (real, untested)."""
from __future__ import annotations
from dataclasses import dataclass
from . import protocol as P

@dataclass
class Device:
    name: str
    address: str
    serial: str | None = None  # display only; do not persist/log

class MockTransport:
    """Simulates robot replies using injected cipher. No radio."""
    def __init__(self, cipher, serial_chunks=(b"MOCK", b"SERIAL")):
        self.cipher, self.writes, self.notify_cb = cipher, [], None
        self._serial_chunks = serial_chunks
    async def scan(self, timeout=5.0):
        return [Device("Go2_MOCK", "AA:BB:CC:DD:EE:FF", None)]
    async def connect(self, address): self.address = address
    async def disconnect(self): pass
    async def start_notify(self, cb): self.notify_cb = cb
    def _reply(self, inst, payload=b"\x01"):
        body = bytes([P.RX, len(payload) + 4, inst]) + payload
        pkt = body + bytes([P.checksum(body)])
        if self.notify_cb: self.notify_cb(self.cipher.encrypt(pkt))
    async def write(self, data: bytes):
        self.writes.append(data)
        plain = self.cipher.decrypt(data)
        inst, payload = plain[2], plain[3:-1]
        if inst == P.INST_SERIAL:
            total = len(self._serial_chunks)
            for i, c in enumerate(self._serial_chunks):
                self._reply(inst, bytes([i, total]) + c)
        elif inst in (P.INST_SSID, P.INST_PASSWORD):
            if payload[0] == payload[1]:  # last chunk
                self._reply(inst)
        else:
            self._reply(inst)

class BleakTransport:
    """Real BLE via optional bleak. UNTESTED on Landon's Air."""
    def __init__(self):
        self._client = None
    async def scan(self, timeout=7.0):
        from bleak import BleakScanner
        found = []
        def cb(device, adv):
            if device.name and device.name.startswith(P.NAME_PREFIXES):
                found.append(Device(device.name, device.address,
                    P.serial_from_manufacturer(getattr(adv, "manufacturer_data", None))))
        async with BleakScanner(detection_callback=cb):
            import asyncio; await asyncio.sleep(timeout)
        return list({d.address: d for d in found}.values())
    async def connect(self, address):
        from bleak import BleakClient
        self._client = BleakClient(address, timeout=30.0)
        await self._client.connect()
    async def disconnect(self):
        if self._client: await self._client.disconnect()
    async def start_notify(self, cb):
        try:
            await self._client.start_notify(P.NOTIFY_UUID, lambda _s, d: cb(bytes(d)))
        except Exception:
            await self._client.start_notify(13, lambda _s, d: cb(bytes(d)))
    async def write(self, data: bytes):
        await self._client.write_gatt_char(P.WRITE_UUID, data, response=True)
