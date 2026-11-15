# S11 复核：对比 5 个 PC shader 与 APK 里候选替代 shader 的属性名/关键字，
# 为「换装替代」给出可行性依据（属性名对不上 = 材质贴图会丢）。
import io
import json
import re
from pathlib import Path

import UnityPy
import UnityPy.classes

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
SRC = ROOT / "tools" / "_shader_src"
IDX = json.loads((ROOT / "tools" / "shader_src_index.json").read_text(encoding="utf-8"))

PC = {
    "Unity Shaders Book/Chapter 9/Shadow": ("7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab", -6805756891089543772),
    "Legacy Shaders/Specular": ("7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab", -3023897234468618708),
    "SharpShader/sfx/mask": ("DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab", -4216411127749862037),
    "SharpShader/sfx/all": ("DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab", None),
    "Particles/Standard Surface": ("xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab", 5322771326729961123),
}

CAND = [
    # (候选名, 归属说明)
    ("Particles/Alpha Blended", "同族无光照粒子（asset_particlesother 内已有 [5]）"),
    ("Particles/Alpha Blended (EffectMask)", "带 mask 关键字"),
    ("Particles/Alpha Blended MaskMove", "带 mask + 位移"),
    ("Particles/Alpha Blended MaskMoveModify", "带 mask + 位移/叠加"),
    ("LXL/MasK_add_UV", "mask+add"),
    ("LXL/Mask_Alpha_UV", "mask+alpha"),
    ("Mobile/Particles/VertexLit Blended", "移动端顶点光照混合粒子"),
    ("Legacy Shaders/Lightmapped/MotherBase", "据点专用（motherbase）"),
    ("Legacy Shaders/Lightmapped/MotherBaseReflection", "据点专用+反射"),
    ("Legacy Shaders/Lightmapped/Diffuse", "lightmap diffuse"),
    ("Legacy Shaders/Reflective/VertexLit", "反射顶点光照"),
    ("Custom/DifSpecPoint", "漫反射+高光（assetshader 内已有 [5]）"),
    ("Mobile/Diffuse", "移动端漫反射"),
    ("Standard", "标准 PBR"),
    ("Hidden/MobileShadow", "移动端阴影"),
    ("Hidden/ShadowMap", "阴影图"),
]


def props_from_typetree(tt):
    pf = tt.get("m_ParsedForm") or {}
    p = pf.get("m_PropInfo") or {}
    names = []
    for k in ("m_Props", "m_PropGenTextures"):
        for e in (p.get(k) or []):
            n = e.get("m_Name")
            if isinstance(n, str):
                names.append(n)
    return sorted(set(names))


def main():
    print("### PC 侧 5 个 shader 的属性名")
    pcprops = {}
    for nm, (bundle, pid) in PC.items():
        env = UnityPy.load(str(ANDROID / bundle))
        try:
            for o in env.objects:
                if o.type.name != "Shader":
                    continue
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                sh = (tt.get("m_ParsedForm") or {}).get("m_Name")
                if sh == nm and (pid is None or o.path_id == pid):
                    pr = props_from_typetree(tt)
                    pcprops[nm] = pr
                    print("  %-42s props(%d)=%s" % (nm, len(pr), pr))
                    break
        finally:
            del env
    print()
    print("### 候选替代（APK/_shader_src 里的 [5] 源）")
    candprops = {}
    for nm, why in CAND:
        rec = IDX.get(nm)
        if not rec:
            print("  %-42s <索引里没有>" % nm)
            continue
        raw = (SRC / rec["file"]).read_bytes()
        # 从索引里记录的来源包加载同名 shader 读属性（raw 无法直接构造 Shader 对象）
        src = rec.get("from_bundle") or ""
        if src.startswith("apk:"):
            bp = ROOT / "apk_cn" / "assets" / "bin" / "Data" / src[4:]
        else:
            bp = ANDROID / src
        pr = []
        try:
            env2 = UnityPy.load(str(bp))
            try:
                for o in env2.objects:
                    if o.type.name != "Shader":
                        continue
                    try:
                        tt2 = o.read_typetree()
                    except Exception:
                        continue
                    if (tt2.get("m_ParsedForm") or {}).get("m_Name") == nm:
                        pr = props_from_typetree(tt2)
                        break
            finally:
                del env2
        except Exception as e:
            pr = ["<加载失败 %r>" % e]
        candprops[nm] = pr
        print("  %-42s props(%d)=%s   [%s]" % (nm, len(pr), pr, why))
    print()
    print("### 重叠度（候选属性名 ⊇ PC 属性名的比例）")
    for pnm, pr in pcprops.items():
        if not pr:
            continue
        print("  PC %s (%d props)" % (pnm, len(pr)))
        for cnm, cr in candprops.items():
            inter = set(pr) & set(cr)
            print("     %-42s 交集 %2d/%d" % (cnm, len(inter), len(pr)))
    (Path(__file__).resolve().parent / "s11_props.json").write_text(
        json.dumps({"pc": pcprops, "cand": candprops}, ensure_ascii=False, indent=1),
        encoding="utf-8")


if __name__ == "__main__":
    main()
