"""AC.AuthCode 信封（Discuz authcode 变体）——服务端侧实现。

算法出自手机 libil2cpp 的 AC.AuthCode（AuthCode.dll），与 gfport/port/proto/authcode.py
同源；本模块额外支持 **bytes 载荷**（响应体是 gzip 后的 JSON，明文段就是 gzip 字节）。

定案证据（M2 反汇编 SDKAdapter::RequestGetUIDWithTokenHandle）：
    if (www.text.StartsWith("#"))
        json = AC.AuthCode.DecodeWithGzip(www.text.Substring(1), "yundoudou");
    else
        json = AC.AuthCode.Decode(www.text, "yundoudou");
    var o = LitJson.JsonMapper.ToObject(json);   // o["uid"] / o["sign"] / o["is_username_exist"]
——登录前的队列响应固定用 "yundoudou" 作密钥（与 M3 观测"登录前响应跨会话共享
12 字节"一致）；登录后的业务响应改用会话 sign。

Encode(source, key, op=0, expiry=3600):
    md5key   = md5_hex(key)
    keyb     = md5_hex(md5key[16:32])
    keya     = md5_hex(md5key[0:16])
    cryptkey = keyb + md5_hex(keyb)
    exp10    = str(now + expiry)
    sign16   = md5_hex(body + keya)[0:16]      # 覆盖 26 字节前缀之后的原始字节
    return base64(RC4(exp10 + sign16 + body))
"""
import base64
import gzip
import hashlib
import time

import state  # 单一时钟源（GF_CLIENT_NOW 测试钩子，默认关闭）

QUEUE_KEY = "yundoudou"  # 登录前队列响应的固定密钥


def md5_hex(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.md5(s).hexdigest()


def _ksa(key_bytes, n=256):
    s = list(range(n))
    j = 0
    klen = len(key_bytes)
    for i in range(n):
        j = (j + s[i] + key_bytes[i % klen]) % n
        s[i], s[j] = s[j], s[i]
    return s


def _prga(s, data):
    out = bytearray(len(data))
    i = j = 0
    for k, b in enumerate(data):
        i = (i + 1) % 256
        a = s[i]
        j = (j + a) % 256
        s[i], s[j] = s[j], s[i]
        out[k] = b ^ s[(s[i] + s[j]) % 256]
    return bytes(out)


def rc4(data, key):
    if isinstance(key, str):
        key = key.encode("utf-8")
    return _prga(_ksa(key), data)


def _keys(key):
    md5key = md5_hex(key)
    keyb = md5_hex(md5key[16:32])
    keya = md5_hex(md5key[0:16])
    return keya, keyb + md5_hex(keyb)


def decode(source, key, now=None):
    """解信封，返回载荷 bytes（载荷若是 gzip 则自动解压）。失败返回 b""。"""
    if now is None:
        # 客户端 AC.AuthCode 用「服务端派生时钟」（version 响应 now + 本地
        # 已过秒数）判 exp；服务端必须用同一时钟封/解信封，否则 GF_CLIENT_NOW
        # 开启后 exp 与客户端时钟错位（未来 → 客户端立即判过期）。
        now = state.now()
    keya, cryptkey = _keys(key)
    raw = base64.b64decode(source + "=" * ((-len(source)) % 4))
    inner = rc4(raw, cryptkey)
    if len(inner) < 26:
        return b""
    try:
        exp = int(inner[0:10])
    except ValueError:
        return b""
    if exp != 0 and exp - now < 1:
        return b""
    if inner[10:26] != md5_hex(inner[26:] + keya.encode()).encode()[0:16]:
        return b""
    body = inner[26:]
    if body[:2] == b"\x1f\x8b":
        try:
            body = gzip.decompress(body)
        except OSError:
            return b""
    return body


def encode_bytes(body, key, expiry=3600, now=None):
    """把 bytes 载荷封进信封，返回 base64 str（不含前导 '#'）。"""
    if now is None:
        # 客户端 AC.AuthCode 用「服务端派生时钟」（version 响应 now + 本地
        # 已过秒数）判 exp；服务端必须用同一时钟封/解信封，否则 GF_CLIENT_NOW
        # 开启后 exp 与客户端时钟错位（未来 → 客户端立即判过期）。
        now = state.now()
    if isinstance(body, str):
        body = body.encode("utf-8")
    keya, cryptkey = _keys(key)
    exp10 = str(now + expiry) if expiry else "0000000000"
    sign16 = md5_hex(body + keya.encode())[0:16]
    plain = exp10.encode() + sign16.encode() + body
    return base64.b64encode(rc4(plain, cryptkey)).decode()


def encode_json_text(text, key, expiry=3600, now=None):
    """把 JSON 文本 gzip 后封进信封（客户端 DecodeWithGzip 路径）。"""
    return encode_bytes(gzip.compress(text.encode("utf-8")), key, expiry, now)
