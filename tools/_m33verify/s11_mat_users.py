# S11 复核：对 assetparticlesother / assetmotherbase 里「引用 PC shader 的材质」
# 做通用 PPtr 反向引用（谁在用它），确认是否有渲染器/预制体真正走这条路径。
import json
from collections import Counter, defaultdict
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"

SPEC = {
    "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab": [
        "building", "terrain",
    ],
    "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab": [
        "LTCX_curve01", "SM_snow_xd", "DP12_ditan02", "PA15_xb_water",
        "LTCX_curve02", "DP12_ditan", "MH_ka",
    ],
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


def main():
    for fn, matnames in SPEC.items():
        print("=" * 100)
        print("## %s" % fn)
        env = UnityPy.load(str(ANDROID / fn))
        objs = []
        for o in env.objects:
            try:
                tt = o.read_typetree()
            except Exception:
                tt = {}
            objs.append((o, tt))
        # 目标材质 pathID
        want = {}
        for o, tt in objs:
            if o.type.name == "Material" and tt.get("m_Name") in matnames:
                want[o.path_id] = tt.get("m_Name")
        print("-- 目标材质: %s" % json.dumps(want, ensure_ascii=False))
        rev = defaultdict(list)
        for o, tt in objs:
            refs = []
            walk_pptrs(tt, refs)
            for fid, pid in refs:
                if pid in want:
                    nm = tt.get("m_Name") or "?"
                    rev[pid].append((o.type.name, nm))
        for pid, nm in want.items():
            who = rev.get(pid, [])
            c = Counter(who)
            print("-- 材质 %-16s 反向引用 %d 处: %s" % (nm, len(who), c.most_common(8)))
        del env


if __name__ == "__main__":
    main()
