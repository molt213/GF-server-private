"""R14 在线诊断：仅用于设备内服务端经 adb forward 映射的回环端口。
禁止对宿主服务端使用；没有默认目标。
用法：python -B -X utf8 -I tools/_probe_daily_r14.py --live HOST:PORT <path> [body]
"""
import http.client
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy
from test_live_probe import parse_live_probe

ALLOWED = {
    "test/dailyMapRouteList",
    "Daily/index",
    "Daily/eventOption",
}


def main():
    root = require_isolated_root(ROOT)
    host, port, path, body = parse_live_probe(sys.argv[1:], ALLOWED)
    enter_copy(root)
    import gfserver
    import gfcrypto

    uid = gfserver.account_uid()
    sign = gfserver.sign_for("loc_openid_" + uid)
    enc = gfcrypto.encode_bytes(body.encode("utf-8"), sign)
    data = urllib.parse.urlencode({
        "uid": uid, "outdatacode": enc, "req_id": "179300000000099",
    })
    conn = http.client.HTTPConnection(host, port, timeout=30)
    conn.request("POST", "/index.php/1000" + path, body=data,
                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    resp = conn.getresponse()
    raw = resp.read()
    print("HTTP", resp.status, "bytes", len(raw))
    text = raw.decode("utf-8", "replace")
    if text.startswith("#"):
        text = text[1:]
    plain = gfcrypto.decode(text, sign)
    print(plain.decode("utf-8", "replace")[:4000])


if __name__ == "__main__":
    main()
