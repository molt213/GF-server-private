# -*- coding: utf-8 -*-
"""S9 复核：读 spine 包内部容器路径（AssetBundle.m_Container），只读。

对照：清单 pathKey 大小写 vs 包内容器路径大小写。
"""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOOLS = BASE.parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

BUNDLES = ROOT / "server" / "data" / "cdn" / "android3060"


def containers(fp):
    env = UnityPy.load(str(fp))
    out = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            raw = o.get_raw_data()
            break
    else:
        return out
    # 用 AssetBundle 的 m_Container 直读（同 index_containers.py 口径）
    try:
        ab = o.read()
        cont = ab.m_Container
        for e in cont:
            k = e[0] if isinstance(e, (list, tuple)) else e.first
            out.append(k)
    except Exception as ex:
        out.append("ERR %r" % (ex,))
    return out


def find(pattern):
    for fn in os.listdir(str(BUNDLES)):
        if fn.endswith(".ab") and tm.norm(fn[:-3]).endswith(tm.norm(pattern)):
            return os.path.join(str(BUNDLES), fn)
    return None


def main():
    names = sys.argv[1:] or [
        "character_m1895_11407_spine",
        "character_m500_11308_spine",
        "character_m887_spine",
        "character_93r_spine",
    ]
    for n in names:
        fp = find(n)
        print("\n=== %s -> %s ===" % (n, os.path.basename(fp) if fp else "<未找到>"))
        if not fp:
            continue
        cs = containers(fp)
        print("  容器项 %d 条" % len(cs))
        for c in sorted(cs)[:20]:
            print("    %s" % c)


if __name__ == "__main__":
    main()
