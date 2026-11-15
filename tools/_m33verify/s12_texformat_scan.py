# S12 复核：融合势力相关包的贴图格式体检（PC-only DXT/BC vs 移动 ETC/ASTC/RGBA32）。
# 依据：APK 移动原包的格式分布抽样为 ETC_RGB4 / ETC2_RGBA8 / ASTC / RGBA32。
import json
import re
import sys
from collections import Counter
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
STC = Path(r"D:\claude\gf\gfport\port\out\stc\tables2\5094.json")

PC_FMT = {10: "DXT1", 12: "DXT5", 30: "BC4", 31: "BC5", 32: "BC6H", 33: "BC7",
          1: "Alpha8"}
FMT = {3: "RGB24", 4: "RGBA32", 5: "ARGB32", 7: "RGB565", 13: "RGBA4444",
       14: "BGRA32", 34: "ETC_RGB4", 41: "ETC2_RGB", 44: "ETC2_RGBA1",
       45: "ETC2_RGBA8", 46: "ASTC_4x4", 47: "ASTC_5x5", 48: "ASTC_6x6",
       49: "ASTC_8x8", 50: "ASTC_10x10", 51: "ASTC_12x12", 52: "ASTC_RGBA4x4",
       53: "ASTC_RGBA5x5", 54: "ASTC_RGBA6x6", 55: "ASTC_RGBA8x8",
       56: "ASTC_RGBA10x10", 57: "ASTC_RGBA12x12", 63: "ETC2_RGBA8Crunched",
       64: "ASTC_RGB_4x4_HDR"}
FMT.update(PC_FMT)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main():
    rows = json.load(open(STC, encoding="utf-8"))["rows"]
    names = sorted({r[3] for r in rows})
    files = []
    for fn in ANDROID.iterdir():
        if fn.name.endswith(".ab"):
            files.append((norm(fn.name[:-3]), fn.name))

    def bundle(key):
        cands = [fn for nk, fn in files if nk.endswith(norm(key))]
        return ANDROID / cands[0] if len(cands) == 1 else None

    tot = Counter()
    for n in names:
        p = bundle("character" + n) or bundle("character_" + n)
        if p is None:
            continue
        env = UnityPy.load(str(p))
        bad = []
        for o in env.objects:
            if o.type.name != "Texture2D":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            fmt = tt.get("m_TextureFormat")
            tot[fmt] += 1
            if fmt in PC_FMT:
                bad.append((str(tt.get("m_Name")), PC_FMT[fmt],
                            "%sx%s" % (tt.get("m_Width"), tt.get("m_Height"))))
        del env
        if bad:
            print("%-24s %s" % (n, p.name[:34]))
            for b in bad:
                print("      PC-format: %-28s %-6s %s" % b)
    print("=== 全部格式计数:", tot.most_common())


main()
