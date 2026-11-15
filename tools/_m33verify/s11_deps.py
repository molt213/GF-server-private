# S11 复核：全 CDN 依赖图扫描（只读 AssetBundle 对象）——
# 找出哪些包把 asset_shader / asset_particlesother / asset_motherbase 列为依赖，
# 即哪些包的预制体/材质有可能通过外部 PPtr 用到那 5 个 PC shader。
# 只读。结果落 _m33verify/s11_deps.json
import json
import os
import sys
import time
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
OUT = Path(__file__).resolve().parent / "s11_deps.json"
TARGETS = {"asset_shader", "asset_particlesother", "asset_motherbase"}


def main():
    files = sorted(fn for fn in os.listdir(ANDROID) if fn.endswith(".ab"))
    print("待扫 %d 个包" % len(files), flush=True)
    deps = {}          # 包文件名 -> 依赖列表
    hit = {}           # 目标 -> [依赖它的包]
    t0 = time.time()
    for i, fn in enumerate(files, 1):
        try:
            env = UnityPy.load(str(ANDROID / fn))
        except Exception as e:
            print("!! %s 读失败 %r" % (fn, e), file=sys.stderr, flush=True)
            continue
        try:
            for o in env.objects:
                if o.type.name != "AssetBundle":
                    continue
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                dl = list(tt.get("m_Dependencies") or [])
                if dl:
                    deps[fn] = dl
                for d in dl:
                    if d in TARGETS:
                        hit.setdefault(d, []).append(fn)
                break
        finally:
            del env
        if i % 250 == 0:
            el = time.time() - t0
            print("... %d/%d (%.0fs, %.2fs/包, 有依赖的包 %d)"
                  % (i, len(files), el, el / i, len(deps)), flush=True)
    OUT.write_text(json.dumps({"hit": hit, "deps": deps}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print("== 扫完 %d 包，带依赖的 %d 个 (%.0fs)" % (len(files), len(deps), time.time() - t0))
    for t in sorted(hit):
        print("   %-24s 被 %d 个包依赖: %s" % (t, len(hit[t]), hit[t][:8]))


if __name__ == "__main__":
    main()
