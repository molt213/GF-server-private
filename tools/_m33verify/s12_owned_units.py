# S12 复核：用户实际拥有的融合势力单位(存档 l1.json)逐个体检立绘可用性。
# 对每个 sangvis_id：查 stc 5094 拿 pic 名 N，再查清单：
#   Big  = DaBao/Pics/Guns/N/N_big.prefab
#   Small= DaBao/Pics/Guns/N/N_small.prefab
#   LL   = Assets/Characters/*/Pic/pic_N_LL.png   （同 bundle 里任意大小写匹配）
# 只读。
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

ROOT = Path(r"D:\claude\gf\gfserver")
MAN = ROOT / "server" / "data" / "cdn" / "ResConfigLocal"
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
L1 = ROOT / "server" / "content" / "player" / "l1.json"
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
    name_of = {str(r[0]): r[3] for r in rows}
    _h, sc, lists, _e, _t = load_manifest(MAN)
    idx = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for a in it.get("assetAllRes") or []:
                idx.setdefault(a["pathKey"].lower(), (lst, it, a))
    files = []
    for fn in ANDROID.iterdir():
        if fn.name.endswith(".ab"):
            files.append((tm.norm(fn.name[:-3]), fn.name))

    def find_file(key):
        return [fn for nk, fn in files if nk.endswith(key)]

    def probe(pk):
        hit = idx.get(pk.lower())
        if not hit:
            return None
        lst, it, a = hit
        ab = it.get("assetBundleName") or ""
        cands = find_file(tm.norm(ab))
        return (a["pathKey"], ab, cands)

    l1 = json.load(open(L1, encoding="utf-8"))
    owned = sorted({str(s["sangvis_id"]) for s in l1.get("sangvis_with_user_info") or []},
                   key=lambda x: int(x))
    print("存档拥有 sangvis 单位 %d 个: %s" % (len(owned), ",".join(owned)))
    nb_missing = []
    for sid in owned:
        name = name_of.get(sid)
        if not name:
            print("??  id=%s 不在 stc 5094" % sid)
            continue
        big = probe("Assets/Resources/DaBao/Pics/Guns/%s/%s_big.prefab" % (name, name))
        small = probe("Assets/Resources/DaBao/Pics/Guns/%s/%s_small.prefab" % (name, name))
        ll = probe("Assets/Characters/%s/Pic/pic_%s_LL.png" % (name, name))
        flags = "big=%s small=%s LL=%s" % (
            "OK" if big else "MISS", "OK" if small else "MISS", "OK" if ll else "MISS")
        mark = "" if big else "   <<< 无立绘"
        print("%-6s %-22s %s%s" % (sid, name, flags, mark))
        if not big:
            nb_missing.append((sid, name))
    print("无 _big 立绘的已拥有单位: %d 个" % len(nb_missing))
    for sid, name in nb_missing:
        print("   ", sid, name)


main()
