# S12 复核：按子串 grep 清单（ResConfigLocal）的 assetBundleName / pathKey。
# 只读。用法: python s12_manifest_grep.py <substr> [--keys] [--limit N]
import argparse
import sys
from pathlib import Path

BASE = Path(r"D:\claude\gf\gfserver\tools")
sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

MAN = Path(r"D:\claude\gf\gfserver\server\data\cdn\ResConfigLocal")


def load_manifest(path):
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("no ResData")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("substr")
    ap.add_argument("--keys", action="store_true", help="也打印 pathKey 命中")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--manifest", default=str(MAN))
    a = ap.parse_args()

    _head, sc, lists, _enc, _tail = load_manifest(a.manifest)
    print("resVison=%s Base=%d Add=%d" % (sc.get("resVison"),
                                          len(lists["Base"]), len(lists["Add"])))
    needle = a.substr.lower()
    n = 0
    seen = set()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            ab = it.get("assetBundleName") or ""
            hit = needle in ab.lower()
            keys = [x.get("pathKey", "") for x in (it.get("assetAllRes") or [])]
            if a.keys:
                kh = [k for k in keys if needle in k.lower()]
                if kh:
                    hit = True
            if not hit:
                continue
            if ab in seen:
                continue
            seen.add(ab)
            n += 1
            if n > a.limit:
                continue
            print("[%s] %s  size=%s hash=%s" % (lst, ab, it.get("sizeOriginal"),
                                                str(it.get("fileHash"))[:16]))
            if a.keys:
                for k in keys:
                    if needle in k.lower():
                        print("      key: %s" % k)
    print("== 命中 %d 条（去重后）" % n)


main()
