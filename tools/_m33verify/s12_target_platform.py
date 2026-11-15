# S12 复核：融合势力相关包的 SerializedFile target_platform + 贴图格式。
# 依据 repack_bundle.py：target_platform 必须 =13(Android)，否则 Android 运行时
# 直接拒绝加载整包；BC/DXT 贴图需重编码（--mode rgba32/etc2）。
import re
import sys
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"

PC_FMT = {10: "DXT1", 12: "DXT5", 21: "DXT1c", 22: "DXT3", 23: "DXT5c",
          24: "BC4", 25: "BC5", 30: "BC4", 31: "BC5", 32: "BC6H", 33: "BC7"}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main():
    for key in sys.argv[1:]:
        cands = [p for p in ANDROID.iterdir()
                 if p.name.endswith(".ab") and norm(p.name[:-3]).endswith(norm(key))]
        for p in cands:
            env = UnityPy.load(str(p))
            tp = None
            for o in env.objects:
                try:
                    tp = o.assets_file.target_platform
                except Exception:
                    pass
                break
            bad = []
            ntex = 0
            for o in env.objects:
                if o.type.name != "Texture2D":
                    continue
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                ntex += 1
                f = tt.get("m_TextureFormat")
                if f in PC_FMT:
                    bad.append((str(tt.get("m_Name")), PC_FMT[f]))
            del env
            print("%-46s target_platform=%-4s tex=%d  PC格式=%d %s"
                  % (p.name[:46], tp, ntex, len(bad),
                     ",".join("%s:%s" % b for b in bad[:4])))


main()
