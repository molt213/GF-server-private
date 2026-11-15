# S12 复核：融合势力单位的 CardAvatar 头像覆盖情况（resource_cardavatar*）。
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
    name_of = {str(r[0]): r[3] for r in rows}
    _h, sc, lists, _e, _t = load_manifest(MAN)
    keys = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for a in it.get("assetAllRes") or []:
                keys[a["pathKey"].lower()] = (lst, it.get("assetBundleName"))
    l1 = json.load(open(ROOT / "server" / "content" / "player" / "l1.json",
                        encoding="utf-8"))
    owned = sorted({str(s["sangvis_id"]) for s in l1.get("sangvis_with_user_info") or []},
                   key=lambda x: int(x))
    miss = []
    for sid in owned:
        n = name_of.get(sid)
        if not n:
            continue
        pk = "Assets/Resources/DaBao/Pics/CardAvatar/profilePic_sangvis_%s.png" % n
        if pk.lower() in keys:
            continue
        # 试 profilePic_<n> / 其它大小写组合
        alt = [k for k in keys if k.endswith("profilepic_sangvis_%s.png" % n.lower())]
        if alt:
            continue
        miss.append((sid, n))
    print("拥有 %d 单位，CardAvatar 缺失 %d 个" % (len(owned), len(miss)))
    for sid, n in miss:
        print("   MISS", sid, n)
    # 顺带看看 resource_cardavatar_s 里 sangvis 头像总数
    allk = [k for k in keys if "profilepic_sangvis_" in k]
    print("清单里 profilePic_sangvis_* 共 %d 条" % len(allk))
    for k in sorted(allk)[:40]:
        print("   ", keys[k], k)


main()
