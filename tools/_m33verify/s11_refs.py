# S11 复核：3 个残留包的
#   (a) AssetBundle 名 / 依赖表 / SerializedFile 外部引用表（fileID -> bundle）
#   (b) 引用 5 个 PC shader 的 Material 明细 + 该 Material 被哪些 GameObject/MeshRenderer 用
#   (c) 关键材质属性（贴图/关键字）以便选替代
# 只读。
import json
from collections import defaultdict
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"

TARGETS = [
    "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab",
    "DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab",
    "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
]
PCNAMES = {
    "Unity Shaders Book/Chapter 9/Shadow",
    "Legacy Shaders/Specular",
    "SharpShader/sfx/mask",
    "SharpShader/sfx/all",
    "Particles/Standard Surface",
}


def main():
    report = {}
    for fn in TARGETS:
        p = ANDROID / fn
        print("=" * 100)
        print("## %s" % fn)
        env = UnityPy.load(str(p))
        # --- 外部引用表
        sf = None
        try:
            sf = env.file
        except Exception:
            pass
        ext = []
        try:
            for e in getattr(sf, "externals", []) or []:
                ext.append({"path": getattr(e, "path", None),
                            "name": getattr(e, "name", None)})
        except Exception as ex:
            ext = ["<读 externals 失败: %r>" % ex]
        print("-- externals: %s" % json.dumps(ext, ensure_ascii=False))

        # --- AssetBundle 对象
        for o in env.objects:
            if o.type.name == "AssetBundle":
                try:
                    tt = o.read_typetree()
                    print("-- AssetBundle m_Name=%r" % tt.get("m_Name"))
                    deps = tt.get("m_Dependencies") or []
                    print("-- m_Dependencies(%d): %s" % (len(deps), deps[:20]))
                except Exception as ex:
                    print("-- AssetBundle 读失败: %r" % ex)

        # --- 收集对象
        by_id = {}
        for o in env.objects:
            by_id[o.path_id] = o
        shaders = {}
        mats = {}
        for o in env.objects:
            if o.type.name == "Shader":
                try:
                    tt = o.read_typetree()
                    shaders[o.path_id] = (tt.get("m_ParsedForm") or {}).get("m_Name")
                except Exception:
                    pass
            elif o.type.name == "Material":
                try:
                    mats[o.path_id] = o.read_typetree()
                except Exception as ex:
                    print("   !! Material %s 读失败 %r" % (o.path_id, ex))

        # --- 找引用 PC shader 的材质
        hot = []
        for pid, tt in mats.items():
            msh = tt.get("m_Shader") or {}
            fid = msh.get("m_FileID") or 0
            spid = msh.get("m_PathID")
            if fid:
                if spid == -4216411127749862037:
                    nm = "SharpShader/sfx/mask(ext)"
                elif spid == -6805756891089543772:
                    nm = "Unity Shaders Book/Chapter 9/Shadow(ext)"
                elif spid == -3023897234468618708:
                    nm = "Legacy Shaders/Specular(ext)"
                elif spid == 5322771326729961123:
                    nm = "Particles/Standard Surface(ext)"
                else:
                    continue
            else:
                nm = shaders.get(spid)
                if nm not in PCNAMES:
                    continue
            hot.append((pid, tt.get("m_Name"), nm, fid, spid))

        print("-- 引用 PC shader 的本地材质 %d 个:" % len(hot))
        for pid, nm, sn, fid, spid in hot:
            print("     mat=%-40s shader=%-40s fileID=%s pathID=%s" % (nm, sn, fid, spid))

        # --- 谁在用这些材质：MeshRenderer / SkinnedMeshRenderer / ParticleSystemRenderer
        users = defaultdict(list)
        for o in env.objects:
            if o.type.name not in ("MeshRenderer", "SkinnedMeshRenderer",
                                   "ParticleSystemRenderer", "Renderer"):
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            for m in tt.get("m_Materials") or []:
                if (m.get("m_FileID") or 0) == 0 and m.get("m_PathID") in [h[0] for h in hot]:
                    users[m["m_PathID"]].append((o.type.name, o.path_id))
        print("-- 上述材质的 Renderer 使用者:")
        for h in hot:
            us = users.get(h[0], [])
            print("     mat=%-40s -> %d 个 renderer %s"
                  % (h[1], len(us), us[:6]))

        # --- 材质属性摘要（贴图 + 关键字）
        for pid, nm, sn, fid, spid in hot:
            tt = mats[pid]
            texs = []
            for k, v in (tt.get("m_SavedProperties") or {}).get("m_TexEnvs") or []:
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    if (v[0].get("m_Texture") or {}).get("m_PathID"):
                        texs.append(k)
            kws = tt.get("m_ShaderKeywords")
            print("     [%s] tex=%s kw=%s" % (nm, texs[:12], kws))
        del env


if __name__ == "__main__":
    main()
