"""S8 补充：转储 resource_profiles 里 MapData 预制体的层级/坐标，与 listPosData 对照。

只读。用法：python s8_prefab_dump.py [--bak]
"""
import argparse
import struct
import sys
from pathlib import Path

import UnityPy

ANDROID = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060")
BAK = Path(r"D:\claude\gf\gfserver\server\data\cdn\_bak_android")


def find_pptr(raw, off):
    fid, pid = struct.unpack_from("<iq", raw, off)
    return fid, pid


def dump(path, label):
    env = UnityPy.load(str(path))
    print("=== %s: %s (%d objects) ===" % (label, path.name, len(list(env.objects))))
    # 先建立 path_id -> GameObject 名
    objs = {}
    for o in env.objects:
        objs[o.path_id] = o
    names = {}
    for pid, o in objs.items():
        if o.type.name == "GameObject":
            try:
                names[pid] = o.read().m_Name
            except Exception:
                names[pid] = "?"
    # 找 MonoBehaviour 名字含 MapData 的
    print("-- MonoBehaviour 名 --")
    for pid, o in objs.items():
        if o.type.name == "MonoBehaviour":
            raw = o.get_raw_data()
            if len(raw) < 40:
                continue
            nlen = struct.unpack_from("<i", raw, 28)[0]
            if 0 < nlen <= 64:
                try:
                    nm = raw[32:32 + nlen].decode("utf-8")
                except Exception:
                    nm = ""
                if nm:
                    print("   pid=%d name=%r" % (pid, nm))
    print("-- GameObject 名（前 60）--")
    for pid, nm in list(names.items())[:60]:
        print("   pid=%d %r" % (pid, nm))
    print("-- Transform 树（RectTransform anchoredPosition/sizeDelta）--")
    trs = {}
    for pid, o in objs.items():
        if o.type.name not in ("Transform", "RectTransform"):
            continue
        try:
            tt = o.read_typetree()
        except Exception as e:
            print("   pid=%d %s 读树失败 %r" % (pid, o.type.name, e))
            continue
        trs[pid] = tt
    # 父指针：m_Father {m_FileID, m_PathID}
    children = {}
    for pid, tt in trs.items():
        f = tt.get("m_Father") or {}
        fpid = f.get("m_PathID")
        children.setdefault(fpid, []).append(pid)

    def show(pid, depth, maxdepth=4):
        tt = trs[pid]
        go = tt.get("m_GameObject") or {}
        gopid = go.get("m_PathID")
        nm = names.get(gopid, "?")
        pos = tt.get("m_AnchoredPosition") or tt.get("m_LocalPosition") or {}
        size = tt.get("m_SizeDelta") or {}
        print("   %s%s  pos=(%s,%s) size=(%s,%s) scale=%s" % (
            "  " * depth, nm, pos.get("x"), pos.get("y"),
            size.get("x"), size.get("y"),
            (tt.get("m_LocalScale") or {}).get("x")))
        if depth >= maxdepth:
            return
        for c in children.get(pid, []):
            show(c, depth + 1, maxdepth)

    roots = children.get(0, [])
    print("   根对象数: %d" % len(roots))
    for r in roots:
        show(r, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bak", action="store_true")
    a = ap.parse_args()
    hits = [p for p in ANDROID.iterdir()
            if p.suffix == ".ab" and "resourceprofiles" in p.name.lower().replace("_", "")]
    cur = hits[0]
    if a.bak:
        dump(BAK / (cur.name + ".pre_chipmappos.bak"), "修复前")
    else:
        dump(cur, "当前")


if __name__ == "__main__":
    main()
