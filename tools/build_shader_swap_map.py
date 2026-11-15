"""为批处理换 shader 准备映射表：
1) 从 assetshader.ab 取所有 [5] shader 的 raw（同名替换源）。
2) 从 APK mobile_asset_index.json 补充 APK 内的 [5] shader。
3) 对 pc_shaders.json 里的每个 PC shader 名，给出可替换来源或标记需人工。
"""
import json
import os
import re
import sys
from pathlib import Path

import UnityPy

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
CDN = ROOT / "server" / "data" / "cdn"
ANDROID = CDN / "android3060"
APK_DATA = ROOT / "apk_cn" / "assets" / "bin" / "Data"
INDEX = BASE / "mobile_asset_index.json"

SRC_BUNDLE = "assetshader"


def shader_name(env, o):
    try:
        tt = o.read_typetree()
    except Exception:
        return None, None
    return (tt.get("m_ParsedForm") or {}).get("m_Name"), tt.get("platforms")


def main():
    # --- 源 1：assetshader.ab ---
    srcs = {}
    hit = [fn for fn in os.listdir(ANDROID)
           if fn.endswith(".ab") and re.sub(r"[^a-z0-9]", "", fn[:-3].lower()).endswith(SRC_BUNDLE)]
    env = UnityPy.load(str(ANDROID / hit[0]))
    for o in env.objects:
        if o.type.name != "Shader":
            continue
        nm, pl = shader_name(env, o)
        if nm and pl and 5 in pl:
            srcs[nm] = {"raw": o.get_raw_data(), "from": "assetshader"}
    print("assetshader [5] shader: %d" % len(srcs))

    # --- 源 2：APK 索引 ---
    idx = json.load(open(INDEX, encoding="utf-8"))
    apk_env_cache = {}
    n_apk = 0
    for nm, rec in idx["shaders"].items():
        if nm in srcs:
            continue
        f = rec["f"]
        if f not in apk_env_cache:
            p = APK_DATA / f
            if not p.exists():
                apk_env_cache[f] = None
                continue
            apk_env_cache[f] = UnityPy.load(str(p))
        env2 = apk_env_cache[f]
        if env2 is None:
            continue
        for o in env2.objects:
            if o.type.name != "Shader" or o.path_id != rec["p"]:
                continue
            _nm, pl = shader_name(env2, o)
            if pl and 5 in pl:
                srcs[nm] = {"raw": o.get_raw_data(), "from": "apk:" + f}
                n_apk += 1
            break
    print("APK 补充 [5] shader: %d（合计 %d）" % (n_apk, len(srcs)))

    # --- 目标：pc_shaders.json 里的 PC shader 名 ---
    pc = json.load(open(BASE / "pc_shaders.json", encoding="utf-8"))
    need = {}
    for fn, lst in pc.items():
        for nm, pl, ln in lst:
            need.setdefault(nm, set()).add(tuple(pl))
    print("\n--- PC shader 名 → 可用源 ---")
    mapping = {}
    missing = []
    for nm in sorted(need):
        if nm in srcs:
            mapping[nm] = nm
            print("  同名可换  %-46s -> %s" % (nm, srcs[nm]["from"]))
        elif nm == "Spine/SkeletonGhost":
            mapping[nm] = "Spine/SkeletonGhostShadow"
            print("  映射替换  %-46s -> Spine/SkeletonGhostShadow (assetshader)" % nm)
        else:
            missing.append(nm)
            print("  !! 无移动源 %s" % nm)
    out = {"mapping": mapping, "missing": missing,
           "src_from": {k: v["from"] for k, v in srcs.items()}}
    (BASE / "shader_swap_map.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n映射表 -> tools/shader_swap_map.json（缺 %d 个）" % len(missing))


if __name__ == "__main__":
    main()
