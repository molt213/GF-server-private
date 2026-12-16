"""本地探针：用确定性会话 sign 向本机服务端发灰度业务请求并解码响应。

目标固定为 127.0.0.1:80（本机本地移植），不接受 host 参数；
路径限定在白名单端点内，避免任意目标。
用法：
  python -I tools/_probe_daily_r14.py test/dailyMapRouteList '{}'
"""
import http.client
import json
import sys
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
    "test/dailyMapRouteList",
    "Daily/index",
    "Daily/eventOption",
}


def main():
    path = sys.argv[1]
    if path not in ALLOWED:
        raise SystemExit("path not allowed: %r" % path)
    body = sys.argv[2] if len(sys.argv) > 2 else "{}"
    enc = gfcrypto.encode_bytes(body.encode("utf-8"), SIGN)
    data = urllib.parse.urlencode({
        "uid": UID, "outdatacode": enc, "req_id": "179300000000099",
    })
    conn = http.client.HTTPConnection(HOST, PORT, timeout=30)
    conn.request("POST", "/index.php/1000" + path, body=data,
                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    resp = conn.getresponse()
    raw = resp.read()
    print("HTTP", resp.status, "bytes", len(raw))
    text = raw.decode("utf-8", "replace")
    if text.startswith("#"):
        text = text[1:]
    plain = gfcrypto.decode(text, SIGN)
    print(plain.decode("utf-8", "replace")[:4000])


if __name__ == "__main__":
    main()
