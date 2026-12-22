# go2_pair
BLE WiFi provisioning (STA/LAN only) for Go2 Air, Patrol OS.
Research/mismatches: `docs/GO2-PAIR-RESEARCH.md`. NOT tested on real
robot; pairing not claimed working until T0-T5, Landon present.

Mock: `python3 -m go2_pair discover --mock`
Mock provision: `GO2_WIFI_PASSWORD=test python3 -m go2_pair connect-wifi --mock --ssid TestNet`
Real (after pinning bleak+cryptography, secret.env 0600 with
GO2_BLE_AES_KEY_HEX/IV_HEX): `python3 -m go2_pair connect-wifi --ssid <lan-ssid>`
No cloud binding, decline OTA, password prompt/env only, SN not stored.
