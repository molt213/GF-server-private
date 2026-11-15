"""Locate the JPVoice/CNVoice list counts and the object tail.

parse_resdata.py dies inside bytesData (its item layout doesn't self-validate),
but the rebuild only needs the byte offsets of every list count and the tail.
Scan offsets after the bytesData count; at each candidate try:
  JPVoice count -> N x AssetBundleData -> CNVoice count -> M x AssetBundleData
  -> encryptABNames(list<string>) -> tips(list<string>) -> prefabVision count(0)
  -> trailing PPtr, and require the parse to land exactly at end-of-object.
"""
import struct

raw = open(r"D:\claude\gf\gfserver\tools\resdata_mono.bin", "rb").read()
END = len(raw)


class Fail(Exception):
    pass


def i32(o):
    o = (o + 3) & ~3
    if o + 4 > END:
        raise Fail()
    return o, struct.unpack_from("<i", raw, o)[0]


def string(o):
    o, n = i32(o)
    if n < 0 or n > 100000 or o + n > END:
        raise Fail()
    s = raw[o:o + n]
    o += n
    return (o + 3) & ~3, s


def good_str(o):
    o2, s = string(o)
    return s if all(32 <= c < 127 or c > 127 for c in s) else None


def ab_item(o):
    o, s1 = string(o)
    if not s1 or len(s1) > 120:
        raise Fail()
    o, s2 = string(o)
    if s2 is None or len(s2) > 200:
        raise Fail()
    o, s3 = string(o)          # hashString (32 hex chars)
    if len(s3) != 32:
        raise Fail()
    o, s4 = string(o)          # fileHash
    if len(s4) not in (59, 0):
        raise Fail()
    o, cnt = i32(o)            # fileHashs
    if cnt < 0 or cnt > 8:
        raise Fail()
    for _ in range(cnt):
        o, s = string(o)
        if len(s) not in (59, 0):
            raise Fail()
    o = (o + 3) & ~3
    o += 4                     # crc
    o += 16                    # two longs
    o, n_res = i32(o)          # assetAllRes
    if n_res != 0:
        raise Fail()
    return o


def try_tail(start):
    o, jp_cnt = i32(start)
    if not (0 <= jp_cnt <= 2000):
        raise Fail()
    for _ in range(jp_cnt):
        o = ab_item(o)
    o, cn_cnt = i32(o)
    if not (0 <= cn_cnt <= 2000):
        raise Fail()
    for _ in range(cn_cnt):
        o = ab_item(o)
    o, enc_cnt = i32(o)
    enc = []
    for _ in range(enc_cnt):
        o, s = string(o)
        enc.append(s)
    o, tip_cnt = i32(o)
    tips = []
    for _ in range(tip_cnt):
        o, s = string(o)
        tips.append(s)
    o, pv = i32(o)
    if pv != 0:
        raise Fail()
    o = (o + 3) & ~3
    if o + 12 > END:
        raise Fail()
    fid, pid = struct.unpack_from("<iq", raw, o)
    o += 12
    if o != END:
        raise Fail()
    return jp_cnt, cn_cnt, enc, tips, (fid, pid)


start = 15108928
hits = []
for off in range(start, min(END, start + 2_500_000) - 64, 4):
    try:
        res = try_tail(off)
    except Fail:
        continue
    except struct.error:
        continue
    print("HIT at", off, "jp_cnt", res[0], "cn_cnt", res[1],
          "enc", res[2][:4], "tips", res[3][:3], "pptr", res[4])
    hits.append((off, res))
    if len(hits) >= 3:
        break
if not hits:
    print("no tail found")
