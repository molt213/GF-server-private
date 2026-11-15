# S12 复核：查询清单里是否存在给定 pathKey（大小写不敏感），并报告所属 bundle /
# 该 bundle 的文件是否在磁盘。只读。
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

MAN = Path(r"D:\claude\gf\gfserver\server\data\cdn\ResConfigLocal")
ANDROID = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060")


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
    _h, sc, lists, _e, _t = load_manifest(MAN)
    print("resVison=%s" % sc.get("resVison"), flush=True)
    files = []
    for fn in ANDROID.iterdir():
        if fn.name.endswith(".ab"):
            files.append((tm.norm(fn.name[:-3]), fn.name))

    def find_file(key):
        hits = [fn for nk, fn in files if nk.endswith(key)]
        return hits
    idx = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for a in it.get("assetAllRes") or []:
                idx.setdefault(a["pathKey"].lower(), (lst, it, a))
    for q in sys.argv[1:]:
        hit = idx.get(q.lower())
        if not hit:
            print("MISS  %s  (清单无此 pathKey)" % q)
            continue
        lst, it, a = hit
        ab = it.get("assetBundleName") or ""
        fname = find_file(tm.norm(ab))
        print("OK    %s\n      [%s] bundle=%s on_disk=%s size=%s hash=%s"
              % (a["pathKey"], lst, ab, fname, it.get("sizeOriginal"),
                 str(it.get("fileHash"))[:18]))


main()
