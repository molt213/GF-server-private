# S11 复核：在「移动端可用的 240 个 shader 源」里，为 5 个 PC shader
# 找属性名重叠度最高的替代候选（数据驱动，供修复员选型）。
import json
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
APKDATA = ROOT / "apk_cn" / "assets" / "bin" / "Data"
HERE = Path(__file__).resolve().parent
IDX = json.loads((ROOT / "tools" / "shader_src_index.json").read_text(encoding="utf-8"))

PC = {
    "Unity Shaders Book/Chapter 9/Shadow": ("7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab", None),
    "Legacy Shaders/Specular": ("7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab", None),
    "SharpShader/sfx/mask": ("DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab", None),
    "SharpShader/sfx/all": ("DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab", None),
    "Particles/Standard Surface": ("xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab", None),
}


def props(tt):
    p = (tt.get("m_ParsedForm") or {}).get("m_PropInfo") or {}
    names = []
    for k in ("m_Props", "m_PropGenTextures"):
        for e in (p.get(k) or []):
            n = e.get("m_Name")
            if isinstance(n, str):
                names.append(n)
    return sorted(set(names))


def kw(tt):
    p = (tt.get("m_ParsedForm") or {})
    return sorted(set(p.get("m_ShaderKeywords") or []))


def load_bundle_shaders(path):
    out = {}
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name != "Shader":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            nm = (tt.get("m_ParsedForm") or {}).get("m_Name")
            if nm:
                out[nm] = (props(tt), kw(tt))
    finally:
        del env
    return out


def main():
    pcprops = {}
    for nm, (bundle, _) in PC.items():
        for k, v in load_bundle_shaders(ANDROID / bundle).items():
            if k == nm:
                pcprops[nm] = v
    # 移动端全部 shader（去重：按索引来源包）
    bundles = {}
    for nm, rec in IDX.items():
        src = rec.get("from_bundle") or ""
        if src.startswith("apk:"):
            p = APKDATA / src[4:]
        else:
            p = ANDROID / src
        bundles.setdefault(str(p), []).append(nm)
    print("移动端源包 %d 个，shader 名 %d 个" % (len(bundles), len(IDX)), flush=True)
    mob = {}
    for i, (p, names) in enumerate(sorted(bundles.items()), 1):
        try:
            got = load_bundle_shaders(Path(p))
        except Exception as e:
            print("!! %s %r" % (p, e))
            continue
        for n in names:
            if n in got:
                mob[n] = got[n]
        if i % 5 == 0:
            print("... %d/%d" % (i, len(bundles)), flush=True)
    print("已取到属性表的移动 shader %d 个" % len(mob))
    result = {}
    for pnm, (pp, pk) in pcprops.items():
        scored = []
        for mnm, (mp, mk) in mob.items():
            if mnm == pnm:
                continue
            inter = len(set(pp) & set(mp))
            scored.append((inter, inter / max(1, len(pp)), mnm, len(mp)))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        result[pnm] = scored[:10]
        print("\n== PC %s  (props=%d, kw=%s)" % (pnm, len(pp), pk))
        for inter, ratio, mnm, np_ in scored[:10]:
            print("   交集 %2d/%2d (%.0f%%)  %-44s props=%d"
                  % (inter, len(pp), ratio * 100, mnm, np_))
    (HERE / "s11_subst.json").write_text(
        json.dumps({"pc": {k: v for k, v in pcprops.items()},
                    "best": {k: v for k, v in result.items()}},
                   ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
