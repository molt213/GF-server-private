# -*- coding: utf-8 -*-
"""S9 复核：① M1895 spine 包重打包痕迹（pre_resave vs 现役）② 全清单 fileHash 大写/带连字符统计。只读。"""
import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOOLS = BASE.parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

CDN = ROOT / "server" / "data" / "cdn"
BUNDLES = CDN / "android3060"
BAK = CDN / "_bak_android"


def load(path):
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("no ResData in %s" % path)


def sha1(p):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest().upper()


def main():
    cur = BUNDLES / "3042930f749cf2474b225593007ab953characterm1895spine.ab"
    pre = BAK / "3042930f749cf2474b225593007ab953characterm1895spine.ab.pre_resave.bak"
    print("== characterm1895spine 重打包痕迹 ==")
    for tag, p in (("现役", cur), ("pre_resave", pre)):
        if p.exists():
            print("  %-12s %d bytes  sha1=%s  mtime=%s"
                  % (tag, p.stat().st_size, sha1(p),
                     __import__("time").strftime("%Y-%m-%d %H:%M", __import__("time").localtime(p.stat().st_mtime))))
        else:
            print("  %-12s <不存在> %s" % (tag, p))
    if cur.exists() and pre.exists():
        print("  文件内容不同 = %s（重打包生效）" % (sha1(cur) != sha1(pre)))

    print("\n== 全清单 fileHash 形态统计 ==")
    _h, sc, lists, _e, _t = load(CDN / "ResConfigLocal")
    n = 0
    not_upper = []
    no_dash = []
    empty = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            n += 1
            fh = it.get("fileHash") or ""
            if not fh:
                empty.append(it.get("assetBundleName"))
            elif fh != fh.upper():
                not_upper.append((it.get("assetBundleName"), fh))
            if fh and "-" not in fh:
                no_dash.append((it.get("assetBundleName"), fh))
    print("  条目总数=%d 空 fileHash=%d 非全大写=%d 无连字符=%d"
          % (n, len(empty), len(not_upper), len(no_dash)))
    for b, fh in not_upper[:10]:
        print("    非大写 [%s] %s" % (b, fh))
    for b, fh in no_dash[:10]:
        print("    无连字符 [%s] %s" % (b, fh))


if __name__ == "__main__":
    main()
