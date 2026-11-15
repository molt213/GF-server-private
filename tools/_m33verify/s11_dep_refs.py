# S11 复核：在依赖 asset_particlesother 的 128 个包里，查找对那 7 个
# 「引用 PC shader 的材质」的跨包 PPtr 引用（判断移动端加载路径是否真会碰到它们）。
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
HERE = Path(__file__).resolve().parent

MATS = {
    -7317457644835062360: "LTCX_curve01",
    -7071473756142234959: "SM_snow_xd",
    -3919604777682671276: "MH_ka",
    -386839761203627713: "DP12_ditan02",
    425860962017809987: "PA15_xb_water",
    4733161651387407330: "LTCX_curve02",
    8670634500909733988: "DP12_ditan",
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
    files = deps["hit"]["asset_particlesother"]
    print("依赖 asset_particlesother 的包 %d 个" % len(files), flush=True)
    found = defaultdict(list)
    ext_map = {}
    for i, fn in enumerate(files, 1):
        p = ANDROID / fn
        try:
            env = UnityPy.load(str(p))
        except Exception as e:
            print("!! %s %r" % (fn, e), flush=True)
            continue
        try:
            # externals: fileID -> path/name
            ext = []
            try:
                for e in getattr(env.file, "externals", []) or []:
                    ext.append(getattr(e, "path", None) or getattr(e, "name", None))
            except Exception:
                pass
            ext_map[fn] = ext
            pid_fileid = {}
            for o in env.objects:
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                refs = []
                walk(tt, refs)
                for fid, pid in refs:
                    if pid in MATS:
                        found[MATS[pid]].append((fn, o.type.name,
                                                 tt.get("m_Name") or "?", fid))
        finally:
            del env
        if i % 20 == 0:
            print("... %d/%d 命中材质 %d 种" % (i, len(files), len(found)), flush=True)
    print("== 结果 ==")
    for k in MATS.values():
        v = found.get(k, [])
        print("  %-16s 被跨包引用 %d 处 %s" % (k, len(v), v[:6]))
    print("== 抽样 externals（前 5 个包） ==")
    for fn in files[:5]:
        print("   %s -> %s" % (fn[:50], ext_map.get(fn)))
    (HERE / "s11_dep_refs.json").write_text(
        json.dumps({k: v for k, v in found.items()}, ensure_ascii=False, indent=1),
        encoding="utf-8")


if __name__ == "__main__":
    main()
