"""打印一个包里指定名字前缀的 Material 的属性值（找紫色来自哪）。

用法： python dump_mat_props.py <bundle> <name 前缀> [条数]
"""
import os
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
BUNDLES = os.path.join(os.path.dirname(BASE), "server", "data", "cdn", "android3060")


def main():
    name = sys.argv[1]
    pref = sys.argv[2] if len(sys.argv) > 2 else ""
    lim = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    path = name if os.path.isabs(name) else os.path.join(BUNDLES, name)
    env = UnityPy.load(path)
    n = 0
    for o in env.objects:
        if o.type.name != "Material":
            continue
        d = o.read()
        nm = getattr(d, "m_Name", None) or ""
        if pref and pref not in nm:
            continue
        print("== %s" % nm)
        sp = d.m_SavedProperties
        for k, v in (sp.m_Floats or []):
            print("   float  %-28s = %s" % (k, v))
        for k, v in (sp.m_Colors or []):
            try:
                col = v.export() if hasattr(v, "export") else v
            except Exception:
                col = v
            print("   color  %-28s = %s" % (k, col))
        for k, v in (sp.m_TexEnvs or []):
            t = None
            try:
                t = v.m_Texture.read().m_Name
            except Exception:
                t = "<unresolved>"
            print("   tex    %-28s = %s" % (k, t))
        n += 1
        if n >= lim:
            break


main()
