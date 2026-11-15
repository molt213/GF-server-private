"""检查一个 android3060 包里的 Shader 是否已换成 APK 的移动版（按名字比 raw 长度）。

用法：
  python check_bundle_shaders.py <bundle 文件名或路径>
低内存：只加载这一个包 + 按需加载 APK 里对应的那个文件。
"""
import json
import os
import re
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
APK_DATA = os.path.join(os.path.dirname(BASE), "apk_cn", "assets", "bin", "Data")
INDEX = os.path.join(BASE, "mobile_asset_index.json")


def shader_name(obj):
    try:
        d = obj.read().export()
    except Exception:
        return None
    if isinstance(d, str):
        d = d.encode("utf-8", "replace")
    m = re.search(rb'Shader "([^"]+)"', d)
    return m.group(1).decode("utf-8", "replace") if m else None


def main():
    path = sys.argv[1]
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(BASE), "server", "data", "cdn",
                            "android3060", path)
    idx = json.load(open(INDEX, encoding="utf-8"))
    mob = idx["shaders"]
    env = UnityPy.load(path)
    print("== %s" % os.path.basename(path))
    for o in env.objects:
        if o.type.name != "Shader":
            continue
        nm = shader_name(o)
        raw = o.get_raw_data()
        line = "  shader %-40s raw=%d" % (nm, len(raw))
        rec = mob.get(nm) if nm else None
        if rec is None:
            line += "   <-- 移动索引里没有（未换装）"
        else:
            menv = UnityPy.load(os.path.join(APK_DATA, rec["f"]))
            mobj = {x.path_id: x for x in menv.objects}.get(rec["p"])
            if mobj is None:
                line += "   <-- 移动索引命中但对象缺失"
            else:
                mraw = mobj.get_raw_data()
                same = (mraw == raw)
                line += "   移动=%d %s" % (len(mraw), "已换装" if same else "**不同**")
        print(line)


main()
