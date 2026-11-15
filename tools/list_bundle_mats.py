"""列出一个包里 Material -> Shader 的对应关系（找紫色/失效 shader 的落点）。

用法： python list_bundle_mats.py <bundle 文件名>
低内存：只加载这一个包。
"""
import os
import re
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
BUNDLES = os.path.join(os.path.dirname(BASE), "server", "data", "cdn", "android3060")
INDEX = os.path.join(BASE, "mobile_asset_index.json")


def main():
    name = sys.argv[1]
    path = name if os.path.isabs(name) else os.path.join(BUNDLES, name)
    import json
    mob = set(json.load(open(INDEX, encoding="utf-8"))["shaders"].keys())
    env = UnityPy.load(path)
    mats = {}
    shaders = {}
    for o in env.objects:
        t = o.type.name
        if t == "Material":
            try:
                d = o.read()
                nm = d.m_Name
                sh = None
                for k, v in (d.m_SavedProperties.m_Shader if hasattr(d, "m_SavedProperties") else []):
                    pass
                sh = getattr(d, "m_Shader", None)
                shn = None
                if sh is not None:
                    try:
                        shn = sh.read().m_Name
                    except Exception:
                        shn = None
                mats[nm] = shn
            except Exception as e:
                mats[o.peek_name() or "?"] = "<err %s>" % e
        elif t == "Shader":
            try:
                dd = o.read().export()
                if isinstance(dd, str):
                    dd = dd.encode("utf-8", "replace")
                m = re.search(rb'Shader "([^"]+)"', dd)
                if m:
                    shaders[m.group(1).decode("utf-8", "replace")] = len(o.get_raw_data())
            except Exception:
                pass
    print("== %s" % os.path.basename(path))
    print("-- shaders (%d)" % len(shaders))
    for n, sz in sorted(shaders.items()):
        flag = "OK-mobile" if n in mob else "**NO-MOBILE**"
        print("   %-45s raw=%-7d %s" % (n, sz, flag))
    print("-- materials (%d)" % len(mats))
    for n, s in sorted(mats.items())[:80]:
        bad = "" if (s in mob or s is None) else "   <== shader 不在移动索引"
        print("   %-40s -> %s%s" % (n, s, bad))


main()
