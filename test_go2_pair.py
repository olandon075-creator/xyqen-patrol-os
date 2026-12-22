import asyncio, os, stat, tempfile, unittest
from go2_pair import protocol as P
from go2_pair.provision import Session, ProvisionError, handoff_plan
from go2_pair.secrets import load_ble_key_iv
from go2_pair.transport import MockTransport
from go2_pair.cli import main

class Xor:
    def encrypt(self, d): return bytes(b ^ 0xA5 for b in d)
    decrypt = encrypt

class TestProtocol(unittest.TestCase):
    def test_packet_framing_checksum(self):
        pkt = P.build_plaintext(1, bytes([0,0])+b"unitree")
        self.assertEqual(pkt[0], 0x52); self.assertEqual(len(pkt), pkt[1])
        self.assertEqual(P.checksum(pkt[:-1]), pkt[-1])
    def test_response_ok_and_bad(self):
        body = bytes([0x51,5,4,1]); pkt = body+bytes([P.checksum(body)])
        self.assertTrue(P.response_ok(pkt,4)); self.assertFalse(P.response_ok(pkt,5))
        self.assertFalse(P.response_ok(pkt[:-1]+b"\x00",4))
    def test_chunking_14(self):
        parts = P.chunk_payloads(b"x"*30)
        self.assertEqual([p[:2] for p in parts], [bytes([1,3]),bytes([2,3]),bytes([3,3])])
        self.assertEqual(b"".join(p[2:] for p in parts), b"x"*30)
    def test_injection_rejected(self):
        for bad in ['a;reboot','a$(x)','a"b',"a'b",'a`x`','a\nb','']:
            with self.assertRaises(ValueError): P.validate_credential(bad,"ssid",32)
    def test_country(self):
        self.assertEqual(P.validate_country("US"), b"US")
        for bad in ["us","USA","U1",""]:
            with self.assertRaises(ValueError): P.validate_country(bad)
    def test_serial_manuf(self):
        manuf = {0x3242: b"TESTSERIAL12"}  # 'B2' LE + payload
        self.assertEqual(P.serial_from_manufacturer(manuf), "B2TESTSERIAL12")
        self.assertIsNone(P.serial_from_manufacturer(None))
        self.assertIsNone(P.serial_from_manufacturer({1: b"\xff\xfe"}))

class TestFlow(unittest.TestCase):
    def test_mock_provision_sequence(self):
        cipher = Xor(); t = MockTransport(cipher)
        async def go():
            await t.connect("AA"); return await Session(t,cipher).provision_sta(
                "HomeNet","correct horse battery","US",settle_s=0)
        r = asyncio.run(go())
        self.assertTrue(r["provisioned"]); self.assertEqual(r["serial"],"MOCKSERIAL")
        self.assertFalse(r["cloud_binding"])
        insts = [cipher.decrypt(w)[2] for w in t.writes]
        self.assertEqual(insts[:4], [1,2,3,4]); self.assertEqual(insts[-1], 6)
        # plaintext password never in writes (xor mock) / no shell payload path
        self.assertNotIn(b"correct", b"".join(t.writes))
    def test_bad_ssid_no_writes(self):
        cipher = Xor(); t = MockTransport(cipher)
        with self.assertRaises(ValueError):
            asyncio.run(Session(t,cipher).provision_sta("x;reboot","pw",settle_s=0))
        self.assertEqual(t.writes, [])
    def test_handoff_lan_only_caps(self):
        h = handoff_plan("192.168.1.50")
        self.assertEqual(h["governor_caps"], {"max_speed":0.6,"max_turn":0.8})
        with self.assertRaises(ValueError): handoff_plan("8.8.8.8")
    def test_cli_mock(self):
        os.environ["GO2_WIFI_PASSWORD"] = "testpass123"
        self.assertEqual(main(["discover","--mock"]), 0)
        self.assertEqual(main(["connect-wifi","--mock","--ssid","TestNet"]), 0)

class TestSecrets(unittest.TestCase):
    def _file(self, mode, body):
        fd, path = tempfile.mkstemp(); os.write(fd, body.encode()); os.close(fd)
        os.chmod(path, mode); return path
    def test_load_0600(self):
        p = self._file(0o600, "GO2_BLE_AES_KEY_HEX="+"00"*16+"\nGO2_BLE_AES_IV_HEX="+"11"*16+"\n")
        k, iv = load_ble_key_iv(p); self.assertEqual((len(k),len(iv)),(16,16)); os.unlink(p)
    def test_refuse_loose_perms_and_bad_len(self):
        p = self._file(0o644, "GO2_BLE_AES_KEY_HEX="+"00"*16+"\nGO2_BLE_AES_IV_HEX="+"11"*16+"\n")
        with self.assertRaises(PermissionError): load_ble_key_iv(p); os.unlink(p)
        p = self._file(0o600, "GO2_BLE_AES_KEY_HEX=00\nGO2_BLE_AES_IV_HEX="+"11"*16+"\n")
        with self.assertRaises(ValueError): load_ble_key_iv(p); os.unlink(p)

if __name__ == "__main__": unittest.main()
