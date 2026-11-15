"""M18: 给「官方清单里没有 HE 条目」的皮肤补合成 HE 包。

背景（2026-10-08 实机定案）：客户端点开一只装扮时走
  Live2D 表（5014）命中 -> 用 Live2D
  否则 <path>_HE 包命中 -> 用 HE 立绘
  两者都无 -> LoadBigPic 返回 null -> GashaSkinDisplayController.UpdateSkin
              的 sharedMaterial 空检查抛 NRE（0x348e9dc）-> 点击回调中断 ->
              「设置兑换目标」那步没跑 -> 兑换按钮 RequestExchange(null) 再 NRE。
实测：Vector_1901（有 Live2D 无 HE）与 ART556_1803（无 Live2D 有 HE）都正常；
Type64-AR_11701 / UKM2000_11702（两样都没有）必炸。

synth_he.py 只能补「官方清单里声明了 _he 行」的包；本脚本补官方清单里
压根没有 _he 行的（如 2025 年的 11701..11705）。合出来的是**正常包改名**的
HE 包（贴图仍是未和谐原图），三条硬约束与 synth_he.py 完全一致，因此直接复用
它的 rename_in_bundle。

  python tools/synth_he_extra.py character_ukm2000_11702_he [more...]
  python tools/synth_he_extra.py --dry character_ukm2000_11702_he

产出写到 android3060/<32hex 前缀><he 包名>.ab —— 前缀 = hashString，随后
index_containers.py + trim_manifest.py --backfill --inject-all --fix-hashcodes
就会给它建清单条目（同 M16 流程）。
"""
import argparse
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import synth_he  # noqa: E402  复用 rename_in_bundle / write_bundle / local_files


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def rename_map(src):
    """从源包的真实 GameObject 名推 rename（大小写不能靠猜：包里是
    `Type64-AR_11701_big` 而不是 `TYPE64-AR_11701_big`）。"""
    import UnityPy
    env = UnityPy.load(str(src))
    out = {}
    for o in env.objects:
        if o.type.name != "GameObject":
            continue
        try:
            nm = getattr(o.read(), "m_Name", "") or ""
        except Exception:
            continue
        if nm.lower().endswith("_big") or nm.lower().endswith("_small"):
            out[nm] = nm + "_HE"
    return out


def build_entry(he_name):
    """按 M16 的形态手搓一份 entry（synth_he 只用到 assetAllRes 的 resName/pathKey）。"""
    assert he_name.endswith("_he"), he_name
    base = he_name[:-3]                      # character_ukm2000_11702
    code = base[len("character_"):]           # ukm2000_11702
    up = code.upper()
    assets = []
    for kind in ("big", "small"):
        assets.append({"resName": "%s_%s_HE.prefab" % (up, kind),
                       "pathKey": "Assets/Resources/DaBao/Pics/Guns/%s/%s_%s_HE.prefab"
                                  % (up, up, kind)})
    for nm in ("pic_%s.png" % up, "pic_%s_D.png" % up, "pic_%s_N.jpg" % up):
        assets.append({"resName": nm,
                       "pathKey": "Assets/Characters/%s/Pic_HE/%s" % (up, nm)})
    return {"assetBundleName": he_name, "hashString": "", "assetAllRes": assets}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="+", help="HE 包名，如 character_ukm2000_11702_he")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    files = synth_he.local_files()
    for he_name in a.names:
        it = build_entry(he_name)
        base = he_name[:-3]
        # 正常包：优先 <base>_nom，其次 <base>
        src = None
        for cand in (base + "_nom", base):
            k = norm(cand)
            if k in files:
                src = files[k]
                break
            hits = [p for kk, p in files.items() if kk.endswith(k)]
            if len(hits) == 1:
                src = hits[0]
                break
        if src is None:
            print("  %-40s 正常包不在盘上 -> skip" % he_name)
            continue
        renames = rename_map(src)
        # 容器路径由 rename_in_bundle 自己按 he_path_of 变换；不额外要补路径
        want_paths = []
        hs = hashlib.sha256(he_name.encode("utf-8")).hexdigest()[:32]
        out_name = "%s%s.ab" % (hs, he_name)
        if a.dry:
            print("  DRY %-40s <- %s renames=%s want=%d"
                  % (he_name, os.path.basename(src), renames, len(want_paths)))
            continue
        missing, lack, fixed, added = synth_he.rename_in_bundle(
            src, he_name, renames, out_name, want_paths)
        note = ""
        if missing:
            note += "  MISSING OBJ %s" % missing
        if lack:
            note += "  MISSING PATH %s" % lack
        if not fixed:
            note += "  NO STREAM PATH FIXED"
        print("  %-40s <- %s  streams=%d added_paths=%d%s"
              % (out_name, os.path.basename(src), fixed, added, note))


if __name__ == "__main__":
    main()
