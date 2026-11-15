"""G6b local probe: authenticated request to the local gfserver (127.0.0.1:80).

Only whitelisted mission/daily endpoints; no host parameter. Mirrors the
sign/encryption used by the real client and by tools/_probe_daily_r14.py.

Usage:
  python -I tools/_g6b_probe.py Mission/startMission '<json>'
"""
import http.client
import json
import sys
import time
import urllib.parse

sys.path.insert(0, r"D:\claude\gf\gfserver\server")
import gfserver  # noqa: E402  （uid/openid/sign 的唯一事实源）
import gfcrypto  # noqa: E402

HOST = "127.0.0.1"
PORT = 80
UID = gfserver.account_uid()          # 跟随当前存档 uid
OPENID = "loc_openid_" + UID
SIGN = gfserver.sign_for(OPENID)
ALLOWED = {
    "Mission/startMission",
    "Mission/battleFinish",
    "Mission/simu",
    "Mission/combinationInfo",
    "Daily/index",
    "Daily/getExmissionLog",
    "test/dailyMapRouteList",
}


def main():
    path = sys.argv[1]
    if path not in ALLOWED:
        raise SystemExit("path not allowed: %r" % path)
    body = sys.argv[2] if len(sys.argv) > 2 else "{}"
    enc = gfcrypto.encode_bytes(body.encode("utf-8"), SIGN)
    data = urllib.parse.urlencode({
        "uid": UID, "outdatacode": enc,
        "req_id": "%d00001" % int(time.time()),
    })
    print("URL", "/index.php/1000" + path, "body", len(data), flush=True)
    conn = http.client.HTTPConnection(HOST, PORT, timeout=60)
    conn.request("POST", "/index.php/1000" + path, body=data,
                 headers={"Content-Type": "application/x-www-form-urlencoded",
                          "Connection": "close"})
    print("sent", flush=True)
    resp = conn.getresponse()
    raw = resp.read()
    print("HTTP", resp.status, "bytes", len(raw))
    text = raw.decode("utf-8", "replace")
    if text.startswith("#"):
        text = text[1:]
    plain = gfcrypto.decode(text, SIGN)
    print(plain.decode("utf-8", "replace"))


if __name__ == "__main__":
    main()
