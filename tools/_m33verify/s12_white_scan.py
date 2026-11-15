# S12 复核：全部融合势力单位包内每一张贴图体检 —— 找「接近纯白/纯色」的图（白图嫌疑）。
import json
import re
import sys
from pathlib import Path

import numpy as np
import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
STC = Path(r"D:\claude\gf\gfport\port\out\stc\tables2\5094.json")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main():
    rows = json.load(open(STC, encoding="utf-8"))["rows"]
    names = sorted({r[3] for r in rows})
    files = [(norm(fn.name[:-3]), fn.name) for fn in ANDROID.iterdir()
             if fn.name.endswith(".ab")]
    suspects = []
    seen = set()
    for n in names:
        key = norm("character" + n)
        cands = [fn for nk, fn in files if nk.endswith(key)]
        if not cands:
            key2 = norm("character_" + n)
            cands = [fn for nk, fn in files if nk.endswith(key2)]
        if not cands:
            continue
        f = ANDROID / cands[0]
        if f.name in seen:
            continue
        seen.add(f.name)
        env = UnityPy.load(str(f))
        for o in env.objects:
            if o.type.name != "Texture2D":
                continue
            try:
                d = o.read()
                nm = getattr(d, "m_Name", "") or ""
                img = d.image.convert("RGBA")
                a = np.asarray(img, dtype=np.float32)
                alpha = a[..., 3] / 255.0
                cov = float((alpha > 0.05).mean())
                if cov > 0:
                    rgb = (a[..., :3] * alpha[..., None]).reshape(-1, 3).sum(0)
                    w = alpha.reshape(-1).sum()
                    mean = rgb / w
                else:
                    mean = np.zeros(3)
                if cov < 0.01 or mean.min() > 225:
                    suspects.append((n, f.name[:30], nm, mean.round(0).tolist(), round(cov, 3)))
            except Exception as e:
                suspects.append((n, f.name[:30], "<%s ERR %s>" % (o.type.name, e), [], 0))
        del env
    print("扫描包 %d 个；可疑（近白/近全透明）贴图 %d 张" % (len(seen), len(suspects)))
    for s in suspects:
        print("   ", s)


main()
