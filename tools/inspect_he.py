# -*- coding: utf-8 -*-
"""对比真实 _he 包与 nom 包的内部结构（CAB 名 / AssetBundle 对象名 / 容器路径 / 对象名）。

用法：python tools/inspect_he.py <he.ab> [<nom.ab>]
只读，逐个 UnityPy.load，单文件级别，内存占用小。
"""
import sys
import pathlib

import UnityPy


def dump(path):
    p = pathlib.Path(path)
    env = UnityPy.load(str(p))
    print("=" * 78)
    print("FILE  :", p.name, "(%d bytes)" % p.stat().st_size)
    print("CAB   :", env.file.name)
    print("FILES :", list(env.files.keys())[:5])
    for o in env.objects:
        if o.type.name == "AssetBundle":
            tt = o.read_typetree()
            print("AssetBundle.m_Name =", tt.get("m_Name"))
            cont = tt.get("m_Container", [])
            print("Container (%d):" % len(cont))
            for e in cont:
                path_s = e[0] if isinstance(e, (list, tuple)) else e.get("first")
                print("   ", path_s)
        elif o.type.name == "GameObject":
            d = o.read()
            print("GameObject:", getattr(d, "m_Name", "?"))
        elif o.type.name in ("Texture2D", "Sprite"):
            d = o.read()
            print("%s: %s" % (o.type.name, getattr(d, "m_Name", "?")))


for a in sys.argv[1:]:
    dump(a)
