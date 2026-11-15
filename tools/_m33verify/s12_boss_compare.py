# S12 复核：融合势力(boss/sangvis)立绘包 —— 我方 CDN 版 vs 官方 PC 版 逐包对照。
# 输出：容器路径集合差异 + 对象类型统计 + shader platforms。只读。
import json
import re
import sys
from collections import Counter
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
PC = Path(r"D:\steam\steamapps\common\GIRLS' FRONTLINE"
          r"\GrilsFrontLine_Data\StreamingAssets\Res\Pc")


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def find(where, key):
    hits = []
    for p in where.iterdir():
        if not p.is_file() or not p.name.endswith(".ab"):
            continue
        if norm(p.name[:-3]).endswith(key):
            hits.append(p)
    return hits


def describe(path):
    env = UnityPy.load(str(path))
    containers = []
    types = Counter()
    names = []
    try:
        for o in env.objects:
            types[o.type.name] += 1
        try:
            for c in env.container:
                containers.append(c)
        except Exception:
            containers = []
        if not containers:
            try:
                for o in env.objects:
                    if o.type.name == "AssetBundle":
                        d = o.read()
                        for c in (getattr(d, "m_Container", None) or []):
                            containers.append(c[0] if isinstance(c, (list, tuple)) else c)
            except Exception:
                pass
        for o in env.objects:
            try:
                d = o.read()
                n = getattr(d, "m_Name", None)
                if n:
                    names.append((o.type.name, n))
            except Exception:
                pass
    finally:
        del env
    return sorted(set(containers)), types, names


def main():
    keys = sys.argv[1:]
    for key in keys:
        k = norm(key)
        mine = find(ANDROID, k)
        theirs = find(PC, k)
        print("### %s" % key)
        print("  CDN: %s" % [p.name for p in mine])
        print("  PC : %s" % [p.name for p in theirs])
        if not mine or not theirs:
            continue
        mc, mt, mn = describe(mine[0])
        pc, pt, pn = describe(theirs[0])
        print("  CDN size=%d types=%s" % (mine[0].stat().st_size, dict(mt)))
        print("  PC  size=%d types=%s" % (theirs[0].stat().st_size, dict(pt)))
        only_pc = sorted(set(pc) - set(mc))
        only_mine = sorted(set(mc) - set(pc))
        if only_pc:
            print("  仅 PC 有 (%d):" % len(only_pc))
            for c in only_pc:
                print("     ", c)
        if only_mine:
            print("  仅 CDN 有 (%d):" % len(only_mine))
            for c in only_mine:
                print("     ", c)
        # object-name level diff (container may be absent)
        mnset = set(n for t, n in mn)
        pnset = set(n for t, n in pn)
        npc = sorted(pnset - mnset)
        nmine = sorted(mnset - pnset)
        if npc:
            print("  对象名仅 PC 有 (%d): %s" % (len(npc), npc[:40]))
        if nmine:
            print("  对象名仅 CDN 有 (%d): %s" % (len(nmine), nmine[:40]))


main()
