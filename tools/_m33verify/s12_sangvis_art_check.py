# S12 复核：融合势力(铁血)全 67 个单位 —— 立绘路径闭环检查。
#   对每个 sangvis 单位名 N（stc 5094 第 4 列）：
#     a) 清单里是否有 DaBao/Pics/Guns/N/N_{big,small}.prefab
#     b) 所属 bundle 文件是否在磁盘（且是否唯一命中）
#     c) 该 bundle 的容器表里是否真的有这条路径
# 只读。
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

ROOT = Path(r"D:\claude\gf\gfserver")
MAN = ROOT / "server" / "data" / "cdn" / "ResConfigLocal"
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
STC = Path(r"D:\claude\gf\gfport\port\out\stc\tables2\5094.json")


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
    rows = json.load(open(STC, encoding="utf-8"))["rows"]
    _h, sc, lists, _e, _t = load_manifest(MAN)
    files = []
    for fn in ANDROID.iterdir():
        if fn.name.endswith(".ab"):
            files.append((tm.norm(fn.name[:-3]), fn.name))

    def find_file(key):
        return [fn for nk, fn in files if nk.endswith(key)]

    idx = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for a in it.get("assetAllRes") or []:
                idx.setdefault(a["pathKey"].lower(), (lst, it, a))

    cont_cache = {}
    bad = []
    n_checked = 0
    for r in rows:
        sid, name = r[0], r[3]
        for suffix in ("_big", "_small"):
            pk = "Assets/Resources/DaBao/Pics/Guns/%s/%s%s.prefab" % (name, name, suffix)
            hit = idx.get(pk.lower())
            n_checked += 1
            if not hit:
                bad.append((sid, name, suffix, "PATHKEY_MISSING", "", "", ""))
                continue
            lst, it, a = hit
            ab = it.get("assetBundleName") or ""
            cands = find_file(tm.norm(ab))
            if len(cands) != 1:
                bad.append((sid, name, suffix, "FILE_HIT_%d" % len(cands), ab,
                            ",".join(cands[:3]), ""))
                continue
            f = ANDROID / cands[0]
            if f.name not in cont_cache:
                try:
                    env = UnityPy.load(str(f))
                    cs = set()
                    try:
                        for c in env.container:
                            cs.add(str(c).lower())
                    except Exception:
                        pass
                    if not cs:
                        for o in env.objects:
                            if o.type.name == "AssetBundle":
                                d = o.read()
                                for c in (getattr(d, "m_Container", None) or []):
                                    k = c[0] if isinstance(c, (list, tuple)) else c
                                    cs.add(str(k).lower())
                    cont_cache[f.name] = cs
                    del env
                except Exception as e:
                    cont_cache[f.name] = set()
            cs = cont_cache[f.name]
            if pk.lower() not in cs:
                bad.append((sid, name, suffix, "NOT_IN_CONTAINER", ab, f.name, ""))
    print("检查路径数 %d，问题 %d" % (n_checked, len(bad)))
    for b in bad:
        print("BAD  id=%-6s %-22s %-7s %-16s bundle=%-28s file=%s"
              % (b[0], b[1], b[2], b[3], b[4], b[5]))


main()
