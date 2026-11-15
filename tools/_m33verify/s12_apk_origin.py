# S12 复核：判断某个包在 APK(移动原包) 中是否存在 —— 用清单 hashString 直接找
# apk_cn/assets/bin/Data 下的同名文件（APK 内置包按 hashString 命名）。只读。
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfserver\tools")
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

ROOT = Path(r"D:\claude\gf\gfserver")
MAN = ROOT / "server" / "data" / "cdn" / "ResConfigLocal"
APK = ROOT / "apk_cn" / "assets" / "bin" / "Data"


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
    _h, sc, lists, _e, _t = load_manifest(MAN)
    names = [a.strip() for a in sys.argv[1:]]
    apk_files = set(os.listdir(APK))
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            ab = it.get("assetBundleName") or ""
            if names and ab.lower() not in [n.lower() for n in names]:
                continue
            if not names and not re.search(r"sangvis|boss|scarecrow|isc|golyat|vespid|sword",
                                           ab, re.I):
                continue
            hs = it.get("hashString") or ""
            hit = hs in apk_files
            print("%-42s hashString=%s apk=%s size=%s" %
                  (ab, hs[:12], "YES" if hit else "no", it.get("sizeOriginal")))


main()
