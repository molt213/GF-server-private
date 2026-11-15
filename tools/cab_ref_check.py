# -*- coding: utf-8 -*-
"""核对 prefab 的骨架 PPtr 外部引用 CAB 名 vs 目标包内实际 CAB 名。

背景（M1895 探查，2026-10-11）：resourcespine.ab 里 R_M1895.prefab 的
skeletonDataAsset PPtr 指向 external cab-2e42158ba2cf5221c247c9c05ac8fad8，
但 characterm1895spine.ab 里实际 CAB 名是别的 → 客户端解析不到 → 加载失败。

用法:
  python cab_ref_check.py
"""
import glob
import os

import UnityPy

CDN = r"D:\claude\gf\gfserver\server\data\cdn\android3060"


def find_one(pat):
    c = glob.glob(os.path.join(CDN, pat))
    if not c:
        raise SystemExit("not found: " + pat)
    return c[0]


def bundle_cabs(path):
    env = UnityPy.load(path)
    bf = env.file
    out = []
    for name in bf.files.keys():
        out.append(name)
    return out


def prefab_ext_refs(bundle_path, want_suffixes):
    """返回 {container_path: {field_path: (external_name)}} 对指定 prefab。"""
    env = UnityPy.load(bundle_path)
    bf = env.file
    sfs = list(bf.files.values())
    sf = sfs[0]
    exts = sf.externals
    res = {}
    for key, info in env.container.items():
        kl = key.lower()
        if not any(kl.endswith(s) for s in want_suffixes):
            continue
        ptr = info if hasattr(info, "m_PathID") else info.asset
        obj = ptr.read()
        refs = {}
        for c in obj.m_Component:
            comp = c.component if hasattr(c, "component") else c[1]
            if comp.type.name != "MonoBehaviour":
                continue
            tn = comp.read_typetree()
            for field in ("skeletonDataAsset", "m_SkeletonDataAsset"):
                v = tn.get(field)
                if isinstance(v, dict) and v.get("m_FileID"):
                    fid = v["m_FileID"]
                    e = exts[fid]
                    refs[field] = (fid, e.path, getattr(e, "name", None))
        res[key] = refs
    return res


def main():
    res_spine = find_one("*resourcespine.ab")
    print("resourcespine:", os.path.basename(res_spine))
    refs = prefab_ext_refs(res_spine, ("spine/r_m1895.prefab", "spine/r_g11.prefab",
                                       "spine/g11.prefab", "spine/m1895.prefab"))
    for k, v in refs.items():
        print("  ", k)
        for f, (fid, path, name) in v.items():
            print("     %s fileID=%d -> %s" % (f, fid, path))

    for pat, label in (("*characterm1895spine.ab", "M1895"), ("*characterg11spine.ab", "G11")):
        p = find_one(pat)
        print("%s bundle: %s" % (label, os.path.basename(p)))
        for cab in bundle_cabs(p):
            print("     CAB:", cab)


if __name__ == "__main__":
    main()
