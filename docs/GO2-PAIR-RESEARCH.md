# go2_pair research (2026-12-21) — before coding

Sources read: dimos PR #1990 (merged, head 745e829) `ble.py`+`go2tool.py`
via GitHub; UniPwn README (Bin4ry, 2025-09-20, CVE-2025-35027);
arXiv:2512.06387v1 "Ten Deadly Sins" §5.1 S1-S3; local audits
`docs/research/webrtc-audit.md`, `ros2-sdk-audit.md`, CLAIMS.md.
No APK decompiled: no gap remained that justified it, and no copy of
Landon's installed APK is on this VM. Nothing downloaded from
third-party APK sites. No Unitree code/assets copied; protocol facts
only, original implementation.

## Agreed across sources
- GATT service `0000ffe0-0000-1000-8000-00805f9b34fb`;
  notify `...ffe1...`, write `...ffe2...` (same suffix).
- AES-CFB128 (CFB, 128-bit segment), fixed firmware key+IV, same on
  all units (UniPwn + paper Listing 1 + dimos all identical values).
  Values are NOT reproduced in this repo: operator puts them in
  `secret.env` (0600) as GO2_BLE_AES_KEY_HEX / GO2_BLE_AES_IV_HEX.
  They are public/fixed, so this is hygiene, not secrecy — treat BLE
  provisioning traffic as readable by anyone in radio range.
- Opcodes: 0x01 handshake (payload marker bytes + literal "unitree"),
  0x02 serial, 0x03 init WiFi mode (subcommand 1=AP, 2=STA),
  0x04 SSID, 0x05 password, 0x06 country code (trigger: starts WiFi
  config thread). dimos implements STA (2); AP mode exists per
  UniPwn but is NOT implemented here (LAN-only STA is our use).
- Post-pairing: WebRTC LAN (LocalSTA; :9991/con_notify, :8081/offer
  per local audit), single client, fw>=1.1.15 needs per-device AES
  key from bound account (separate secret, UNITREE_AES_128_KEY).
  go2_ros2_sdk = reference only (unclamped, no stop-on-zero).

## Mismatches / gaps flagged
1. Paper §S1 describes packet as "opcode + encrypted payload" and
   omits 0x03; UniPwn+dimos agree whole packet is encrypted:
   Encrypted([0x52 TX / 0x51 RX, length, instruction, payload,
   checksum]), length = payload+4, checksum = (-sum(body)) & 0xFF.
   We follow UniPwn+dimos (two independent implementations).
2. Paper says success notify "typically 0xFF"; dimos validates RX
   instruction echo + payload[0]==0x01 + checksum. We follow dimos;
   0xFF treated as unknown, not success.
3. Chunking only in dimos: SSID/password split 14-byte chunks, each
   payload prefixed [index+1, total]; handshake payload [0,0]+token;
   serial request [0], serial RX chunks [idx,total,data...];
   country payload [1]+code+NUL. Paper/UniPwn silent. CLAIMED.
4. Serial in advertisement manufacturer data (company-ID LE bytes =
   first 2 ASCII chars + payload) is dimos-only. CLAIMED.
5. ~350 ms post-connect delay (paper) vs none (dimos). We wait
   350 ms — harmless either way.
6. Notify fallback to raw handle 13 (dimos, some firmware). Kept as
   fallback, CLAIMED.
7. Firmware variance UNKNOWN: shipped fw on Landon's Air unknown;
   UniPwn (Sep 2025) says all then-current fw affected; a patched
   fw may change/reject this flow. Decline OTA; verify at T0-T5.

## Safety consequences baked into design
- SSID/password are shell-injection vectors on the robot
  (UniPwn: unsanitized into restart scripts). go2_pair REJECTS
  shell metacharacters/control chars in SSID/password/country
  before sending — protects our own robot, no payload support.
- No cloud binding, no account login, no OTA, LAN-only handoff.
- Plaintext SSID/password/key never logged; CLI takes password via
  prompt or env var, never argv.
- Real motion still refused (RealWebRTCAdapter); pairing success
  does not enable control. Caps 0.6/0.8 unchanged.

## Proven / claimed / unknown
- Proven (source): GATT UUIDs, opcodes 1-6, AES-CFB128 fixed
  key/IV existence, packet framing (UniPwn+dimos agree).
- Claimed: chunking, manuf-data serial, handle-13 fallback,
  dimos flow working on Air/Pro stock fw (go2tool README).
- Unknown: everything on Landon's actual Air until T0-T5 with him
  present. Pairing NOT claimed working.
