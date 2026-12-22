"""CLI: discover / connect-wifi. Password via prompt/env, never argv/log."""
from __future__ import annotations
import argparse, asyncio, getpass, os, sys
from .provision import Session, handoff_plan
from .secrets import load_ble_key_iv, AesCfbCipher
from .transport import BleakTransport, MockTransport

class _Xor:
    def encrypt(self, d): return bytes(b ^ 0xA5 for b in d)
    decrypt = encrypt

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="go2_pair")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("discover"); d.add_argument("--mock", action="store_true")
    d.add_argument("--timeout", type=float, default=7.0)
    c = sub.add_parser("connect-wifi")
    c.add_argument("--ssid", required=True); c.add_argument("--country", default="US")
    c.add_argument("--address"); c.add_argument("--mock", action="store_true")
    c.add_argument("--secret-env", default="secret.env")
    c.add_argument("--password-env", default="GO2_WIFI_PASSWORD")
    c.add_argument("--robot-ip", help="LAN IP for handoff plan after provisioning")
    a = ap.parse_args(argv)
    async def run():
        if a.cmd == "discover":
            t = MockTransport(_Xor()) if a.mock else BleakTransport()
            for dev in await t.scan(a.timeout):
                print(f"BLE {dev.name} {dev.address} serial={'present' if dev.serial else '?'}")
            return 0
        password = os.environ.get(a.password_env) or getpass.getpass("Wi-Fi password: ")
        if a.mock:
            t, cipher = MockTransport(_Xor()), _Xor()
            address = a.address or "AA:BB:CC:DD:EE:FF"
        else:
            key, iv = load_ble_key_iv(a.secret_env)
            t, cipher = BleakTransport(), AesCfbCipher(key, iv)
            if not a.address:
                devs = await t.scan()
                if len(devs) != 1:
                    print(f"found {len(devs)} robots; pass --address", file=sys.stderr); return 2
                address = devs[0].address
            else: address = a.address
        await t.connect(address)
        try:
            result = await Session(t, cipher).provision_sta(a.ssid, password, a.country)
        finally:
            await t.disconnect()
        print(f"provisioned mode={result['mode']} serial={'present' if result['serial'] else '?'} "
              f"cloud_binding=False ota=declined ({result['claim']})")
        if a.robot_ip: print(handoff_plan(a.robot_ip))
        return 0
    return asyncio.run(run())

if __name__ == "__main__":
    raise SystemExit(main())
