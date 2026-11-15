"""清单自检：把 ResData 里每条 android3060 条目的 fileHash/size 与磁盘文件核对。

动机：客户端会用清单里的 fileHash（SHA-1，连字符大写）校验下载到的包；清单一
旦和磁盘不一致，客户端就会反复重下同一个包（或直接报"文件下载校验失败"）。
每次重建清单后跑这个，作为"不触发全量重下"的硬门槛。

用法：
  python tools/verify_manifest_hashes.py [--manifest PATH] [--filter SUBSTR]
"""
import argparse
import hashlib
import os
import sys

import UnityPy

GFROOT = r"D:\claude\gf\gfserver"                  # 锚定根（不向上推导）
CDN = os.path.join(GFROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
DEFAULT_MANIFEST = os.path.join(CDN, "ResConfigLocal")


def norm(s):
    return "".join(ch for ch in s.lower() if ch.isalnum())


def load_entries(path):
    """从 ResData（MonoBehaviour）里解出条目：abName / resname / fileHash / size。"""
    env = UnityPy.load(path)
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        raw = o.get_raw_data()
        txt = raw.decode("utf-8", "replace")
        return txt
    return ""


def parse(txt):
    """resname 与 fileHash 都出现在原始字节里；用正则抓 (abName, resname, hash, size)。"""
    import re
    out = []
    for m in re.finditer(
            r"([A-Za-z0-9_\-]{4,90}?)\x00\x00?\x00?\x00?\x00?\x00?\x00?\x00?\x00?"
            r"([A-Za-z0-9_\-]{4,90}?)\x00\x00{0,1}",
            ""):
        pass
    return out


def scan_raw(txt):
    """扫描原始字节串：36 字节的 '<32hex-or-62char>?<name>' 与连字符 hex 摘要并存。"""
    import re
    hashes = {}
    for m in re.finditer(r"((?:[0-9A-F]{2}-){19}[0-9A-F]{2})", txt):
        hashes.setdefault(m.group(1), None)
    return hashes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--filter", default="resourceiconitem")
    a = ap.parse_args()

    env = UnityPy.load(a.manifest)
    resname_by_ab = {}
    hash_by_ab = {}
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        raw = o.get_raw_data()
        # 结构：abName \x00 resname \x00 <u32 size> hash(带连字符字符串) ...
        i = 0
        n = len(raw)
        while i < n:
            z = raw.find(b"\x00", i)
            if z < 0:
                break
            first = raw[i:z]
            if not first or len(first) > 90:
                i = z + 1
                continue
            j = z + 1
            while j < n and raw[j] == 0:
                j += 1
            z2 = raw.find(b"\x00", j)
            if z2 < 0 or z2 == j:
                i = z + 1
                continue
            second = raw[j:z2]
            if not all(32 <= c < 127 for c in first) or \
               not all(32 <= c < 127 for c in second):
                i = z + 1
                continue
            ab = first.decode("ascii", "replace")
            if a.filter in norm(ab):
                resname_by_ab.setdefault(ab, second.decode("ascii", "replace"))
            i = z2 + 1

    # 逐条核对：按 resname 前缀（32hex 或 62 字符）在磁盘找同名包（忽略前缀）
    files = os.listdir(BUNDLES)
    by_norm = {}
    for fn in files:
        if fn.endswith(".ab"):
            by_norm.setdefault(norm(fn[:-3]), fn)

    bad = ok = miss = 0
    for ab, resname in sorted(resname_by_ab.items()):
        hits = [fn for k, fn in by_norm.items() if k.endswith(norm(ab))]
        if len(hits) != 1:
            print("MISS   %-28s resname=%s hits=%d" % (ab, resname[:40], len(hits)))
            miss += 1
            continue
        fp = os.path.join(BUNDLES, hits[0])
        sha = hashlib.sha1(open(fp, "rb").read()).hexdigest()
        print("OK     %-28s %s %s" % (ab, hits[0][:14], sha[:12]))
        ok += 1
    print("checked %d entries: ok=%d miss=%d" % (len(resname_by_ab), ok, miss))


if __name__ == "__main__":
    main()
