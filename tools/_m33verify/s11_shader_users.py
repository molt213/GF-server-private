# S11 复核：在依赖 asset_shader / asset_particlesother 的包里，
# 查所有对 5 个 PC shader 的跨包 PPtr 引用（材料级），得到完整「谁在用」清单。
import json
from collections import defaultdict
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
HERE = Path(__file__).resolve().parent

SHADERS = {
    -4216411127749862037: "SharpShader/sfx/mask",
    1823407461062204748: "SharpShader/sfx/all",
    -6805756891089543772: "Unity Shaders Book/Chapter 9/Shadow",
    -3023897234468618708: "Legacy Shaders/Specular",
    5322771326729961123: "Particles/Standard Surface",
}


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


def main():
    deps = json.loads((HERE / "s11_deps.json").read_text(encoding="utf-8"))
    files = sorted(set(deps["hit"].get("asset_shader", []))
                   | set(deps["hit"].get("asset_particlesother", [])))
    # 加上 3 个目标包自身
    files = sorted(set(files) | {
        "DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab",
        "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab",
        "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
    })
    print("待查 %d 个包（依赖 asset_shader/asset_particlesother + 3 目标包）" % len(files),
          flush=True)
    found = defaultdict(list)
    for i, fn in enumerate(files, 1):
        try:
            env = UnityPy.load(str(ANDROID / fn))
        except Exception as e:
            print("!! %s %r" % (fn, e), flush=True)
            continue
        try:
            for o in env.objects:
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                refs = []
                walk(tt, refs)
                for fid, pid in refs:
                    if pid in SHADERS:
                        found[SHADERS[pid]].append(
                            (fn[:44], o.type.name, tt.get("m_Name") or "?", fid))
        finally:
            del env
        if i % 25 == 0:
            print("... %d/%d" % (i, len(files)), flush=True)
    print("== 谁在用这 5 个 PC shader ==")
    for k in SHADERS.values():
        v = found.get(k, [])
        print("  %-40s 引用 %d 处" % (k, len(v)))
        seen = set()
        for fn, tp, nm, fid in v:
            key = (fn, tp, nm)
            if key in seen:
                continue
            seen.add(key)
            print("      %-46s %-22s %-22s fileID=%s" % (fn, tp, str(nm)[:22], fid))
    (HERE / "s11_shader_users.json").write_text(
        json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
