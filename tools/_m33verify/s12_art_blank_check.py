# S12 复核：融合势力单位的立绘贴图体检 —— 对已拥有单位，取 bundle 里的
# 立绘贴图（名字含 LL / _big 的 Sprite 对应 Texture2D），算均值/是否接近纯白。
# 只读。
import json
import re
import sys
from pathlib import Path

import numpy as np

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
                idx.setdefault(a["pathKey"].lower(), (lst, it))
    files = []
    for fn in ANDROID.iterdir():
        if fn.name.endswith(".ab"):
            files.append((tm.norm(fn.name[:-3]), fn.name))

    def bundle_of(pk):
        hit = idx.get(pk.lower())
        if not hit:
            return None
        ab = hit[1].get("assetBundleName") or ""
        cands = [fn for nk, fn in files if nk.endswith(tm.norm(ab))]
        return ANDROID / cands[0] if len(cands) == 1 else None

    l1 = json.load(open(L1, encoding="utf-8"))
    owned = sorted({str(s["sangvis_id"]) for s in l1.get("sangvis_with_user_info") or []},
                   key=lambda x: int(x))
    for sid in owned:
        name = name_of.get(sid)
        if not name:
            continue
        p = bundle_of("Assets/Resources/DaBao/Pics/Guns/%s/%s_big.prefab" % (name, name))
        if p is None:
            print("%-6s %-22s NO_BUNDLE" % (sid, name))
            continue
        env = UnityPy.load(str(p))
        info = []
        for o in env.objects:
            if o.type.name != "Texture2D":
                continue
            try:
                d = o.read()
                nm = getattr(d, "m_Name", "")
                if not re.search(r"LL|big|_N$|_D$", nm or ""):
                    continue
                img = d.image.convert("RGBA")
                a = np.asarray(img, dtype=np.float32)
                alpha = a[..., 3] / 255.0
                cov = float((alpha > 0.05).mean())
                if cov > 0:
                    rgb = (a[..., :3] * alpha[..., None]).reshape(-1, 3).sum(0)
                    w = alpha.reshape(-1).sum()
                    mean = (rgb / w) if w > 0 else np.zeros(3)
                else:
                    mean = np.zeros(3)
                info.append("%s mean=(%.0f,%.0f,%.0f) cov=%.2f" %
                            (nm, mean[0], mean[1], mean[2], cov))
            except Exception as e:
                info.append("%s ERR %s" % (o.type.name, e))
        del env
        print("%-6s %-22s %s | %s" % (sid, name, p.name[:36], " ; ".join(info) or "(无 LL/big 贴图)"))


main()
