#!/usr/bin/env python3
"""Twin CLI for the XYQEN Go v3.0 phone relay (https://go.xyqen.com/relay).

The phone (on the dog's Wi-Fi) shows a 6-digit code. Join with it once, then
check status / queue commands; the phone polls the relay and executes them.

  twin-relay.py join <code>                 # store operator token (0600, never printed)
  twin-relay.py status                      # phone seen-ago, telemetry, pending, last acks
  twin-relay.py command <type> [x y z]      # status|stop|arm|disarm|explore|patrol|perimeter|stand|sit|damp|move
                                            # arm = ARM + autonomous explore (Twin connected);
                                            # move/stand/sit/damp/explore need ARMED on the phone
                                            # move caps: |x|,|y| <= 0.6, |z| <= 0.8

Token file: ~/workspace/private/go2-relay.json (override XYQEN_RELAY_TOKEN_FILE).
Relay base: https://go.xyqen.com/relay (override XYQEN_RELAY_BASE).
The operator token is sent as an Authorization header, never printed.
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("XYQEN_RELAY_BASE", "https://go.xyqen.com/relay").rstrip("/")
TOKEN_FILE = os.environ.get(
    "XYQEN_RELAY_TOKEN_FILE",
    os.path.expanduser("~/workspace/private/go2-relay.json"),
)
TYPES = ("status", "stop", "arm", "disarm", "explore", "patrol", "perimeter", "stand", "sit", "damp", "move")
CAP_XY, CAP_Z = 0.6, 0.8


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method)
    # Cloudflare BIC 403s the default Python-urllib UA (error 1010); identify properly.
    req.add_header("User-Agent", "XYQEN-Go-Relay-CLI/3.0")
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, data=data, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {"ok": False, "error": "http_error", "message": str(e)}
    except urllib.error.URLError as e:
        return 0, {"ok": False, "error": "network", "message": str(e.reason)}
    except OSError as e:  # e.g. RemoteDisconnected mid-response
        return 0, {"ok": False, "error": "network", "message": str(e)}


def fail(status, payload):
    print(json.dumps({"http": status, **payload}, indent=2), file=sys.stderr)
    return 1


def load_token():
    try:
        with open(TOKEN_FILE) as f:
            token = json.load(f).get("operatorToken")
    except (OSError, ValueError):
        token = None
    if not token:
        print("no operator token stored; run: twin-relay.py join <code>", file=sys.stderr)
    return token


def cmd_join(code):
    if not (len(code) == 6 and code.isdigit()):
        print("code must be 6 digits", file=sys.stderr)
        return 2
    status, payload = call("POST", "/join", {"code": code})
    if not payload.get("ok") or not payload.get("operatorToken"):
        return fail(status, {k: v for k, v in payload.items() if k != "operatorToken"})
    os.makedirs(os.path.dirname(TOKEN_FILE), mode=0o700, exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"operatorToken": payload["operatorToken"], "base": BASE,
                   "expiresAt": payload.get("expiresAt")}, f)
    os.chmod(TOKEN_FILE, 0o600)
    print(json.dumps({"ok": True, "joined": True, "expiresAt": payload.get("expiresAt"),
                      "tokenFile": TOKEN_FILE}, indent=2))
    return 0


def cmd_status():
    token = load_token()
    if not token:
        return 1
    status, payload = call("GET", "/status", token=token)
    if not payload.get("ok"):
        return fail(status, payload)
    print(json.dumps(payload, indent=2))
    return 0


def cmd_command(args):
    if not args or args[0] not in TYPES:
        print(f"type must be one of {', '.join(TYPES)}", file=sys.stderr)
        return 2
    ctype = args[0]
    x = y = z = 0.0
    if ctype == "move":
        if len(args) > 4:
            print("usage: command move [x y z]", file=sys.stderr)
            return 2
        try:
            vals = [float(v) for v in args[1:]] + [0.0] * (3 - len(args[1:]))
        except ValueError:
            print("x y z must be numbers", file=sys.stderr)
            return 2
        x = max(-CAP_XY, min(CAP_XY, vals[0]))
        y = max(-CAP_XY, min(CAP_XY, vals[1]))
        z = max(-CAP_Z, min(CAP_Z, vals[2]))
        if (x, y, z) != tuple(vals):
            print(f"clamped to caps: x={x} y={y} z={z}", file=sys.stderr)
    elif len(args) > 1:
        print(f"usage: command {ctype}   (x y z only for move)", file=sys.stderr)
        return 2
    token = load_token()
    if not token:
        return 1
    status, payload = call("POST", "/command",
                           {"type": ctype, "x": x, "y": y, "z": z}, token=token)
    if not payload.get("ok"):
        return fail(status, payload)
    print(json.dumps(payload, indent=2))
    return 0


def main(argv):
    if len(argv) >= 2 and argv[1] == "join" and len(argv) == 3:
        return cmd_join(argv[2])
    if len(argv) == 2 and argv[1] == "status":
        return cmd_status()
    if len(argv) >= 2 and argv[1] == "command":
        return cmd_command(argv[2:])
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
