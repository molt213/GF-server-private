# S11 复核：确认 resourceeffecteffect.ab 里 fileID=1 到底指向哪个包
# （UnityPy 的 externals 读取路径多试几种），并把引用 PC-shader 材质的 renderer 列全。
import json
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"

FILES = [
    "b72766cb4c26df34a3ba8177f43db256resourceeffecteffect.ab",
    "34a41b4786edbd8c1f9686fd542d5a66resourceactivitymap.ab",
    "vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage.ab",
]
MATS = {
    -7317457644835062360: "LTCX_curve01",
    -7071473756142234959: "SM_snow_xd",
    -3919604777682671276: "MH_ka",
    -386839761203627713: "DP12_ditan02",
    425860962017809987: "PA15_xb_water",
    4733161651387407330: "LTCX_curve02",
    8670634500909733988: "DP12_ditan",
}


def main():
    for fn in FILES:
        p = ANDROID / fn
        print("=" * 100)
        print("## %s" % fn)
        env = UnityPy.load(str(p))
        # 多路尝试 externals
        for attr in ("externals", "files", "assets_file"):
            try:
                v = getattr(env.file, attr, None)
                if v is None:
                    continue
                if attr == "externals":
                    print("-- env.file.externals = %s"
                          % [(getattr(e, "path", None), getattr(e, "name", None)) for e in v])
                elif attr == "files":
                    print("-- env.file.files keys = %s" % list(v.keys())[:10])
            except Exception as e:
                print("-- %s 读取失败 %r" % (attr, e))
        # AssetBundle 名 + 依赖
        for o in env.objects:
            if o.type.name == "AssetBundle":
                tt = o.read_typetree()
                print("-- AssetBundle m_Name=%r deps=%s"
                      % (tt.get("m_Name"), (tt.get("m_Dependencies") or [])[:12]))
        # 列出引用目标材质的 renderer 及其 GameObject
        objs = []
        for o in env.objects:
            try:
                tt = o.read_typetree()
            except Exception:
                tt = {}
            objs.append((o, tt))
        go_name = {}
        for o, tt in objs:
            if o.type.name == "GameObject":
                go_name[o.path_id] = tt.get("m_Name")
        # 每个 renderer 的 m_GameObject -> 名字
        for o, tt in objs:
            if o.type.name not in ("ParticleSystemRenderer", "MeshRenderer",
                                   "SkinnedMeshRenderer"):
                continue
            ms = tt.get("m_Materials") or []
            hit = [(m.get("m_FileID"), m.get("m_PathID")) for m in ms
                   if m.get("m_PathID") in MATS]
            if hit:
                g = (tt.get("m_GameObject") or {}).get("m_PathID")
                print("-- %-22s GameObject=%-28s -> %s"
                      % (o.type.name, go_name.get(g, "?"),
                         [MATS[p] for _f, p in hit]))
        del env


if __name__ == "__main__":
    main()
