# S12 复核：融合势力相关包（boss* / sangvis* / 有 DaBao Guns 立绘的单位包）——
# 清单条目 vs 磁盘 fileHash 逐条核对（局部，非全量）。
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


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main():
    import json
    rows = json.load(open(STC, encoding="utf-8"))["rows"]
    names = sorted({r[3] for r in rows})
    want_bundles = set()
    _h, sc, lists, _e, _t = load_manifest(MAN)
    entries = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            entries.append((lst, it))
    # 1) 所有 boss / sangvis 包
    picked = [(l, it) for l, it in entries
              if re.search(r"boss", norm(it.get("assetBundleName") or ""))
              or "sangvis" in norm(it.get("assetBundleName") or "")]
    # 2) 有 DaBao/Pics/Guns/<name>/ 立绘的单位包
    for l, it in entries:
        for a in it.get("assetAllRes") or []:
            pk = a["pathKey"]
            m = re.match(r"Assets/Resources/DaBao/Pics/Guns/([^/]+)/\1_(big|small)\.prefab$", pk)
            if m and m.group(1) in names:
                picked.append((l, it))
                break
    seen = set()
    uniq = []
    for l, it in picked:
        ab = it.get("assetBundleName") or ""
        if ab in seen:
            continue
        seen.add(ab)
        uniq.append((l, it))
    files = []
    for fn in ANDROID.iterdir():
        if fn.name.endswith(".ab"):
            files.append((norm(fn.name[:-3]), fn.name))
    bad = 0
    for l, it in uniq:
        ab = it.get("assetBundleName") or ""
        cands = [fn for nk, fn in files if nk.endswith(norm(ab))]
        if len(cands) != 1:
            print("FILEHIT %d  %s" % (len(cands), ab))
            bad += 1
            continue
        fp = ANDROID / cands[0]
        h = tm.sha1_dashed(str(fp))
        if h != it.get("fileHash"):
            print("HASH  %s  manifest=%s disk=%s" % (ab, it.get("fileHash"), h))
            bad += 1
    print("核对 %d 个融合势力相关包：问题 %d 个" % (len(uniq), bad))


main()
