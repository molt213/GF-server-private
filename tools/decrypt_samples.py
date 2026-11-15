"""解密 gfport 抓包里的业务响应样本（M3 Phase A，只读参照用）。

背景：`gfport/port/out/proto/session_blobs.bin` 是早期 PC 侧抓包的原始 body 拼接，
`session_index.json` 给出 artifacts 偏移表与 txns 的 endpoint 对应。会话 sign 按会话
发放、不能跨会话复用（M4 结论），但 `Index/getUidPC` 的响应是用登录前固定密钥
`yundoudou` 加密的（M2 在手机链 `getUidEnMicaQueue` 上定案同一机制），所以可以从抓包
里现解出该会话的 sign，再解其余响应——无需任何硬编码凭据。

本工具**不写任何文件**，只输出到 stdout：
    python tools/decrypt_samples.py            # 摘要表（endpoint/字节数/顶层键）
    python tools/decrypt_samples.py --emit     # 完整 JSON（{meta,responses,requests}）
    python tools/decrypt_samples.py --show Friend/dormInfo   # 单个样本
落盘由调用方重定向完成，例如：
    python tools/decrypt_samples.py --emit > server/samples/samples.json
"""
import base64
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # gfserver/
sys.path.insert(0, os.path.join(BASE, "server"))
import gfcrypto  # noqa: E402

SRC = os.environ.get("GF_SAMPLES_SRC", r"D:\claude\gf\gfport\port\out\proto")


def load_capture():
    with open(os.path.join(SRC, "session_index.json"), encoding="utf-8") as f:
        idx = json.load(f)
    with open(os.path.join(SRC, "session_blobs.bin"), "rb") as f:
        blob = f.read()
    return idx["artifacts"], idx["txns"], blob


def ep_of(by_i, name):
    """artifact 名前缀是 txn 号；resp 的 endpoint 要顺着 req_i 找请求 txn。"""
    t = by_i.get(int(name[:4]), {})
    if t.get("dir") == "resp" and "req_i" in t:
        return by_i.get(t["req_i"], {}).get("path", "?")
    return t.get("path", "?")


def decrypt_all():
    """返回 (data, report)。data = {meta,responses,requests}；report 是摘要行。"""
    arts, txns, blob = load_capture()
    by_i = {t["i"]: t for t in txns}

    def dec(name, key):
        o = arts[name]
        raw = blob[o["off"]:o["off"] + o["len"]]
        return gfcrypto.decode(base64.b64encode(raw).decode(), key, now=0)

    sign = None
    for name in sorted(arts):
        if not name.endswith(".respcode"):
            continue
        body = dec(name, gfcrypto.QUEUE_KEY)
        if not body:
            continue
        try:
            j = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(j, dict) and j.get("sign"):
            sign = j["sign"]
            break
    if not sign:
        raise SystemExit("!! 未能从抓包解出会话 sign（固定密钥失效？）")

    responses, report = {}, []
    for name in sorted(arts):
        if not name.endswith(".respcode"):
            continue
        path = ep_of(by_i, name)
        body = dec(name, sign)
        if not body:
            report.append((path, 0, "解码失败"))
            continue
        text = body.decode("utf-8", "replace")
        try:
            responses[path] = json.loads(text)
            keys = list(responses[path].keys()) if isinstance(responses[path], dict) \
                else type(responses[path]).__name__
        except ValueError:
            responses[path] = text
            keys = "非 JSON"
        report.append((path, len(body), keys))

    requests = []
    for name in sorted(arts):
        if not (name.endswith(".outdatacode") or name.endswith(".signcode")):
            continue
        body = dec(name, sign)
        requests.append({"path": ep_of(by_i, name),
                         "plain": body.decode("utf-8", "replace") if body else None})

    data = {"meta": {"source": "gfport session_blobs.bin (gf_cap.pcapng)",
                     "sign_prefix": sign[:8]},
            "responses": responses, "requests": requests}
    return data, report


def main(argv):
    if "--show" in argv:
        data, _ = decrypt_all()
        key = argv[argv.index("--show") + 1]
        hit = [v for k, v in data["responses"].items() if k.endswith(key)]
        print(json.dumps(hit[0] if hit else data["responses"].get(key),
                         ensure_ascii=False, indent=1)[:20000])
        return 0

    data, report = decrypt_all()
    if "--emit" in argv:
        json.dump(data, sys.stdout, ensure_ascii=False, indent=1)
        return 0

    print("== 响应样本 ==")
    for path, n, keys in report:
        print("%-44s %8d B  %s" % (path, n, keys))
    print("\n== 请求明文 ==")
    for r in data["requests"]:
        print("%-44s %s" % (r["path"], (r["plain"] or "<解码失败>")[:110]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
