"""S10 复核：换装后 shader 对象的名字/平台/raw 长度抽查（只读）。

用途：核实计划声称的「Spine/SkeletonGhost→SkeletonGhostShadow 共 2255」这一
机制描述与实际产物是否一致（产物名是 Spine/SkeletonGhost[5] 还是 SkeletonGhostShadow[5]）。
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent          # tools/
ROOT = BASE.parent
sys.path.insert(0, str(BASE))
import UnityPy                                          # noqa: E402

ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
IDX = json.loads((BASE / "shader_src_index.json").read_text(encoding="utf-8"))


def shaders(path):
    env = UnityPy.load(str(path))
    out = []
    try:
        for o in env.objects:
            if o.type.name != "Shader":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            out.append((((tt.get("m_ParsedForm") or {}).get("m_Name")),
                        tt.get("platforms"), len(o.get_raw_data())))
    finally:
        del env
    return out


def main():
    pc = json.loads((BASE / "pc_shaders.json").read_text(encoding="utf-8"))
    spine = sorted(f for f, l in pc.items()
                   if [n for n, _p, _l in l] == ["Spine/SkeletonGhost"])
    # 均匀抽 60 个 + 载具/重装相关全查
    step = max(1, len(spine) // 60)
    sample = spine[::step][:60]
    extra = [f for f in pc if any(k in f.lower() for k in
             ("vehicledorm", "warjack", "supersass", "88type", "tankm110001"))]
    for f in extra:
        if f not in sample:
            sample.append(f)
    # 二.6 的 6 包（不在 pc 里，单独列）
    six = ["0f35bd45566c0ac74b2818790440adcdcharactertankm110001spine.ab",
           "974ef5c2690b76afbd115bdd5af36996characterwarjack10049part1spine.ab",
           "ae4cac52f49076a3c30b8ef71520fd29characterwarjack10049part2spine.ab",
           "0f5405d91ffe52e4f066a793b0957159characterwarjack10049part3spine.ab",
           "fe164f2bbb05551a333a3585a0072d16charactersupersassspine.ab",
           "a718d77c00f14de6553e786ae9e70894character88typespine.ab"]

    print("== 索引里的源（名字 -> platforms/size/来源）==")
    for n in ("Spine/SkeletonGhost", "Spine/SkeletonGhostShadow", "Spine/SkeletonGhostBack"):
        print("   ", n, IDX.get(n))
    print()
    print("== 抽样 %d 个 spine 包 + 载具/重装相关包 ==" % len(sample))
    tally = {}
    for f in sample:
        names = [(n, tuple(pl), ln) for n, pl, ln in shaders(ANDROID / f)]
        key = tuple(sorted((n, ln) for n, _pl, ln in names))
        tally[key] = tally.get(key, 0) + 1
        if len(tally) <= 0:
            pass
    for k, v in sorted(tally.items(), key=lambda kv: -kv[1]):
        print("   x%d  %s" % (v, k))
    print()
    print("== 二.6 的 6 包（10-11 19:11 备份组）==")
    for f in six:
        print("   ", f[:58], shaders(ANDROID / f))


if __name__ == "__main__":
    main()
