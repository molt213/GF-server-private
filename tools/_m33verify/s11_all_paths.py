# S11 复核：完整版「PC shader 材质 -> 跨包使用者」映射。
#  1) 在 asset_particlesother / assetmotherbase 内收集「shader 是 5 个 PC 之一」的材质
#  2) 在依赖 asset_particlesother 的 128 个包里找引用这些材质的 renderer/GameObject
import json
from collections import defaultdict
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
HERE = Path(__file__).resolve().parent

PC_SHADER_PIDS = {
    -4216411127749862037: "SharpShader/sfx/mask(ext)",
    1823407461062204748: "SharpShader/sfx/all(ext)",
    -6805756891089543772: "UnityShadersBook/Chapter9/Shadow",
    -3023897234468618708: "Legacy Shaders/Specular",
    5322771326729961123: "Particles/Standard Surface",
}
SRC_BUNDLES = [
    "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab",
    "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
]


def walk(node, out, depth=0):
    if depth > 12:
        return
    if isinstance(node, dict):
        if "m_PathID" in node and "m_FileID" in node and len(node) <= 3:
            out.append((node.get("m_FileID"), node.get("m_PathID")))
            return
        for v in node.values():
            walk(v, out, depth + 1)
    elif isinstance(node, list):
        for v in node:
            walk(v, out, depth + 1)


def collect_pc_materials():
    mats = {}   # pathID -> (name, shader, bundle)
    for fn in SRC_BUNDLES:
        env = UnityPy.load(str(ANDROID / fn))
        try:
            local_sh = {}
            for o in env.objects:
                if o.type.name == "Shader":
                    try:
                        tt = o.read_typetree()
                        local_sh[o.path_id] = (tt.get("m_ParsedForm") or {}).get("m_Name")
                    except Exception:
                        pass
            for o in env.objects:
                if o.type.name != "Material":
                    continue
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                ms = tt.get("m_Shader") or {}
                fid = ms.get("m_FileID") or 0
                pid = ms.get("m_PathID")
                if fid == 0:
                    sn = local_sh.get(pid)
                    if sn not in ("Unity Shaders Book/Chapter 9/Shadow",
                                  "Legacy Shaders/Specular",
                                  "Particles/Standard Surface"):
                        continue
                else:
                    if pid not in PC_SHADER_PIDS:
                        continue
                    sn = PC_SHADER_PIDS[pid]
                mats[o.path_id] = (tt.get("m_Name"), sn, fn[:44])
        finally:
            del env
    return mats


def main():
    mats = collect_pc_materials()
    print("== 引用 PC shader 的材质 %d 个 ==" % len(mats))
    for pid, (nm, sn, bd) in sorted(mats.items(), key=lambda x: x[1][1]):
        print("   %-16s shader=%-36s pathID=%s" % (nm, sn, pid))
    deps = json.loads((HERE / "s11_deps.json").read_text(encoding="utf-8"))
    files = deps["hit"]["asset_particlesother"]
    print("\n== 在 %d 个依赖包里找使用者 ==" % len(files))
    found = defaultdict(list)
    for i, fn in enumerate(files, 1):
        try:
            env = UnityPy.load(str(ANDROID / fn))
        except Exception:
            continue
        try:
            objs = []
            for o in env.objects:
                try:
                    tt = o.read_typetree()
                except Exception:
                    tt = {}
                objs.append((o, tt))
            go = {o.path_id: tt.get("m_Name") for o, tt in objs
                  if o.type.name == "GameObject"}
            for o, tt in objs:
                if o.type.name not in ("ParticleSystemRenderer", "MeshRenderer",
                                       "SkinnedMeshRenderer"):
                    continue
                hits = [m.get("m_PathID") for m in (tt.get("m_Materials") or [])
                        if m.get("m_PathID") in mats]
                if hits:
                    g = (tt.get("m_GameObject") or {}).get("m_PathID")
                    for h in hits:
                        found[mats[h][0]].append(
                            (fn[:46], go.get(g), mats[h][1]))
        finally:
            del env
    print("\n== 结果：被跨包 renderer 引用的 PC-shader 材质 ==")
    for k in sorted(found):
        print("   %-16s <- %s" % (k, sorted(set(found[k]))[:4]))
    print("\n== 未被任何 renderer 引用的 ==")
    for pid, (nm, sn, bd) in mats.items():
        if nm not in found:
            print("   %-16s shader=%s" % (nm, sn))
    (HERE / "s11_pc_mat_users.json").write_text(
        json.dumps({"mats": {str(k): v for k, v in mats.items()},
                    "users": found}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
