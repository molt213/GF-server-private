# S12 复核：贴图压缩格式体检 —— PC 来源包 vs APK 来源包 的 Texture2D m_TextureFormat。
# 移动端 GLES 需要 ETC2/ASTC；若包内是 BC/DXT(PC) 格式，移动端解不出来 → 显示异常。
# 只读。用法: python s12_texformat.py <bundle-file-name-substr> [...]
import re
import sys
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
APK = ROOT / "apk_cn" / "assets" / "bin" / "Data"

FMT = {1: "Alpha8", 2: "ARGB4444", 3: "RGB24", 4: "RGBA32", 5: "ARGB32",
       7: "RGB565", 10: "DXT1", 12: "DXT5", 13: "RGBA4444", 14: "BGRA32",
       30: "BC4", 31: "BC5", 32: "BC6H", 33: "BC7", 34: "ETC_RGB4",
       41: "ETC2_RGB", 44: "ETC2_RGBA1", 45: "ETC2_RGBA8", 46: "ASTC_RGB_4x4",
       47: "ASTC_RGB_5x5", 48: "ASTC_RGB_6x6", 49: "ASTC_RGB_8x8",
       50: "ASTC_RGB_10x10", 51: "ASTC_RGB_12x12", 52: "ASTC_RGBA_4x4",
       53: "ASTC_RGBA_5x5", 54: "ASTC_RGBA_6x6", 55: "ASTC_RGBA_8x8",
       56: "ASTC_RGBA_10x10", 57: "ASTC_RGBA_12x12"}


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def show(p, label):
    env = UnityPy.load(str(p))
    print("== %s %s" % (label, p.name[:50]))
    for o in env.objects:
        if o.type.name != "Texture2D":
            continue
        tt = o.read_typetree()
        fmt = tt.get("m_TextureFormat")
        print("   %-34s fmt=%-3s %-12s w=%s h=%s size=%s"
              % (str(tt.get("m_Name"))[:34], fmt, FMT.get(fmt, "?"),
                 tt.get("m_Width"), tt.get("m_Height"), tt.get("m_CompleteImageSize")))
    del env


def find(base, key):
    hits = [p for p in base.iterdir()
            if p.name.endswith(".ab") and norm(p.name[:-3]).endswith(norm(key))]
    return hits


for key in sys.argv[1:]:
    for p in find(ANDROID, key):
        show(p, "CDN")
    for p in find(APK, key):
        show(p, "APK")
