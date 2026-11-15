# S11 复核：列出 3 个残留包的 对象类型分布 + Material -> Shader 引用关系
# 只读，不写任何包。
import io
import json
import sys
from collections import Counter, OrderedDict
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"

TARGETS = [
    "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab",
    "DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab",
    "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
]


def shader_name_of(obj):
    try:
        tt = obj.read_typetree()
    except Exception as e:
        return "?read_err:%s" % e
    return (tt.get("m_ParsedForm") or {}).get("m_Name") or "?"


def main():
    for fn in TARGETS:
        p = ANDROID / fn
        print("=" * 100)
        print("== %s  (%d bytes)" % (fn, p.stat().st_size))
        env = UnityPy.load(str(p))
        types = Counter()
        mats = []          # (material_name, shader_ptr_pathid, fileid)
        shaders = {}       # pathid -> name
        objs_by_id = {}
        for o in env.objects:
            types[o.type.name] += 1
            objs_by_id[o.path_id] = o
        print("-- 类型分布:", dict(types.most_common(40)))

        for o in env.objects:
            if o.type.name == "Shader":
                try:
                    tt = o.read_typetree()
                    nm = (tt.get("m_ParsedForm") or {}).get("m_Name") or "?"
                    plats = tt.get("platforms") or []
                    shaders[o.path_id] = (nm, plats)
                except Exception as e:
                    shaders[o.path_id] = ("?read_err:%s" % e, None)
            elif o.type.name == "Material":
                try:
                    tt = o.read_typetree()
                except Exception as e:
                    mats.append(("<read_err %s>" % e, None, None))
                    continue
                msh = tt.get("m_Shader") or {}
                mats.append((tt.get("m_Name"), msh.get("m_PathID"), msh.get("m_FileID")))

        print("-- Shader 对象 %d 个:" % len(shaders))
        for pid, (nm, plats) in shaders.items():
            print("     pathID=%s  %-45s platforms=%s" % (pid, nm, plats))
        print("-- Material 对象 %d 个:" % len(mats))
        c = Counter()
        for name, pid, fid in mats:
            if fid:
                key = ("EXTERNAL_fileID=%s" % fid, pid)
            else:
                key = shaders.get(pid, ("<未在本包内找到>", None))
            c[(key[0] if isinstance(key, tuple) else key, str(pid))] += 1
        for (sn, pid), n in c.most_common(50):
            print("     shader=%-45s x%-4d (pathID=%s)" % (sn, n, pid))
        # 逐条材质 -> shader（截断）
        print("-- 材质明细（前 60 条）:")
        for name, pid, fid in mats[:60]:
            if fid:
                sn = "EXTERNAL(fileID=%s)" % fid
            else:
                sn = shaders.get(pid, ("<未找到>", None))[0]
            print("     %-50s -> %s" % (str(name)[:50], sn))
        del env


if __name__ == "__main__":
    main()
