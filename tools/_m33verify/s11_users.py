# S11 复核：通用 PPtr 反向引用查找。
# 给定包 + 目标 pathID 集合，遍历包里每个对象的 typetree（递归），
# 找出所有 {m_FileID,m_PathID} 指向目标的 (对象类型, 对象名)。
# 附：包里 renderer 类对象的本地材质引用统计（自检，证明扫描有效）。
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"

TARGETS = {
    "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab": {
        "mat:building": -3881981000000000000,   # 占位，下面动态填
    },
}
# 用显式清单（来自 s11_refs.py / s11_mats.py 的实测 pathID）
SPEC = {
    "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab": {
        "shader:Unity Shaders Book/Chapter 9/Shadow": -6805756891089543772,
        "shader:Legacy Shaders/Specular": -3023897234468618708,
    },
    "DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab": {
        "shader:SharpShader/sfx/mask": -4216411127749862037,
        "shader:SharpShader/sfx/all": None,   # 下面动态找
    },
    "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab": {
        "shader:Particles/Standard Surface": 5322771326729961123,
    },
}


def walk_pptrs(node, out, depth=0):
    if depth > 12:
        return
    if isinstance(node, dict):
        if "m_PathID" in node and "m_FileID" in node and len(node) <= 3:
            out.append((node.get("m_FileID"), node.get("m_PathID")))
            return
        for v in node.values():
            walk_pptrs(v, out, depth + 1)
    elif isinstance(node, list):
        for v in node:
            walk_pptrs(v, out, depth + 1)


def name_of(o, tt):
    for k in ("m_Name", "m_Name "):
        v = tt.get(k)
        if isinstance(v, str):
            return v
    return "?"


def main():
    for fn, spec in SPEC.items():
        p = ANDROID / fn
        print("=" * 100)
        print("## %s" % fn)
        env = UnityPy.load(str(p))
        objs = list(env.objects)
        # 动态补 pathID
        dyn = {}
        for o in objs:
            if o.type.name == "Shader":
                try:
                    tt = o.read_typetree()
                    nm = (tt.get("m_ParsedForm") or {}).get("m_Name")
                except Exception:
                    continue
                if nm == "SharpShader/sfx/all":
                    dyn["shader:SharpShader/sfx/all"] = o.path_id
        spec2 = dict(spec)
        spec2.update(dyn)
        want = {v: k for k, v in spec2.items() if v is not None}
        print("-- 目标 pathID: %s" % json.dumps(spec2, ensure_ascii=False))

        # 收集所有对象的 typetree + 名称，供反向查找
        tts = []
        for o in objs:
            try:
                tt = o.read_typetree()
            except Exception:
                tt = {}
            tts.append((o, tt))

        rev = defaultdict(list)
        mat_refcount = Counter()
        n_renderer = 0
        n_renderer_with_local_mat = 0
        for o, tt in tts:
            refs = []
            walk_pptrs(tt, refs)
            for fid, pid in refs:
                if pid in want:
                    rev[pid].append((o.type.name, name_of(o, tt)))
            if o.type.name in ("MeshRenderer", "SkinnedMeshRenderer",
                               "ParticleSystemRenderer"):
                n_renderer += 1
                for m in tt.get("m_Materials") or []:
                    if (m.get("m_FileID") or 0) == 0:
                        mat_refcount[m.get("m_PathID")] += 1
                if any((m.get("m_FileID") or 0) == 0 for m in (tt.get("m_Materials") or [])):
                    n_renderer_with_local_mat += 1

        print("-- 自检：renderer 对象 %d 个，其中引用本地材质(fileID=0) 的 %d 个，"
              "本地材质被引用总次数 %d" % (n_renderer, n_renderer_with_local_mat,
                                       sum(mat_refcount.values())))
        for pid, who in rev.items():
            c = Counter(who)
            print("-- 反向引用 %s (pathID=%s): %d 处" % (want[pid], pid, len(who)))
            for (t, nm), n in c.most_common(12):
                print("     %-24s %-40s x%d" % (t, str(nm)[:40], n))
        for k, v in spec2.items():
            if v is None or v not in rev:
                print("-- 反向引用 %s: 0 处（包内无任何对象指向它）" % k)
        del env


if __name__ == "__main__":
    main()
