# -*- coding: utf-8 -*-
"""S9 复核：--filter m1895 的 21 条清单条目逐条对照磁盘（只读）。"""
import hashlib
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOOLS = BASE.parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

CDN = ROOT / "server" / "data" / "cdn"
BUNDLES = CDN / "android3060"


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
    return h.hexdigest()


def main():
    _h, sc, lists, _e, _t = load(CDN / "ResConfigLocal")
    files = {}
    for fn in os.listdir(str(BUNDLES)):
        if fn.endswith(".ab"):
            files.setdefault(tm.norm(fn[:-3]), fn)
    print("resVison=%s" % sc.get("resVison"))
    n = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            ab = it.get("assetBundleName") or ""
            if "m1895" not in tm.norm(ab):
                continue
            n += 1
            k = tm.norm(ab)
            cands = [fn for nk, fn in files.items() if nk.endswith(k)]
            print("\n[%s] %s  (清单条目行数=%d)" % (lst, ab, len(it.get("assetAllRes") or [])))
            print("  磁盘命中 %d 个：%s" % (len(cands), cands))
            for fn in cands:
                fp = os.path.join(str(BUNDLES), fn)
                sz = os.path.getsize(fp)
                fh = sha1(fp).upper()
                mfh = (it.get("fileHash") or "")
                print("    %s\n      size=%d (清单 sizeOriginal=%s sizeCompress=%s)"
                      % (fn, sz, it.get("sizeOriginal"), it.get("sizeCompress")))
                mfh_norm = mfh.replace("-", "").upper()
                print("      diskSHA1=%s\n      清单SHA1=%s  一致=%s  大小写=%s  带连字符=%s"
                      % (fh, mfh, fh == mfh_norm,
                         "大写" if mfh and mfh == mfh.upper() else "非大写",
                         "-" in mfh))
    print("\n== 命中条目 %d 条 ==" % n)


if __name__ == "__main__":
    main()
