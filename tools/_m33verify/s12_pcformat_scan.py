# S12 复核：融合势力相关包（boss/sangvis/单位立绘/单位spine）里仍为 PC 专有贴图格式
# （DXT/BC 系）的清单 —— repack_bundle.py 明确说这些格式移动 GLES 运行时"可能没有"，
# 给了 --mode rgba32/etc2 重编码开关。
import json
import re
import sys
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
STC = Path(r"D:\claude\gf\gfport\port\out\stc\tables2\5094.json")

PC_FMT = {10: "DXT1", 12: "DXT5", 21: "DXT1c", 22: "DXT3", 23: "DXT5c",
          24: "BC4", 25: "BC5", 32: "BC6H", 33: "BC7"}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main():
    rows = json.load(open(STC, encoding="utf-8"))["rows"]
    names = sorted({r[3] for r in rows})
    files = [(norm(fn.name[:-3]), fn.name) for fn in ANDROID.iterdir()
             if fn.name.endswith(".ab")]
    targets = set()
    for nk, fn in files:
        if "boss" in nk or "sangvis" in nk:
            targets.add(fn)
    for n in names:
        for sfx in ("", "_spine"):
            key = norm("character" + n + sfx)
            for nk, fn in files:
                if nk.endswith(key):
                    targets.add(fn)
    tot = 0
    hit = 0
    out = []
    for fn in sorted(targets):
        env = UnityPy.load(str(ANDROID / fn))
        bad = []
        tex = 0
        for o in env.objects:
            if o.type.name != "Texture2D":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            tex += 1
            f = tt.get("m_TextureFormat")
            if f in PC_FMT:
                bad.append("%s:%s" % (tt.get("m_Name"), PC_FMT[f]))
        del env
        tot += tex
        if bad:
            hit += 1
            out.append((fn, tex, bad))
    print("融合势力相关包 %d 个，贴图 %d 张；含 PC 专有格式的包 %d 个"
          % (len(targets), tot, hit))
    for fn, tex, bad in out:
        print("%-52s tex=%-3d PC格式=%d  %s" % (fn[:52], tex, len(bad),
                                                ",".join(bad[:6])))


main()
