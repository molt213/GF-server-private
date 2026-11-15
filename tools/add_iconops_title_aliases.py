"""给 resource_icon_ops 追加 Pics/Title/missionselect_* 容器别名。

背景（ASSET_DIFF §6.2/§8.3，report 8 已对 202602 做过同样处理）：
5233 第 23-63 行里 13 个活动用 `missionselect_*` 作为 OPS 标题图 code，
但 resource_icon_ops 只把图标挂在 `Pics/Icons/OPS/<name>.png` 下，
`Pics/Title/<name>.png` 只有 202602 两条。客户端按 Title 路径取图时找不到
→ 活动标题白框。图标本体（Sprite+Texture2D）就在同一个包里，所以本工具
只追加容器别名，不新增/不复制对象。

做法（与 report 8 的 202602 别名同构）：
  - 每个名字追加两条容器项：Texture2D 一条、Sprite 一条；
  - path = assets/resources/dabao/pics/title/<name 小写>.png；
  - preloadIndex=0、preloadSize=0、m_FileID=0；
  - m_PathID 指向同包已有的 Icons/OPS 对象。

同时输出清单请求片段（assetAllRes 新行），hashCode 从 585578 起顺延。
本工具**不改** ResConfigLocal；清单改动由 docs/asset_manifest_requests_avg.json
交给清单代理应用。

用法：
  python tools/add_iconops_title_aliases.py --dry
  python tools/add_iconops_title_aliases.py
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
BUNDLES = os.path.join(ROOT, "server", "data", "cdn", "android3060")
ICONOPS_SUFFIX = "resourceiconops.ab"
FIRST_NEW_CODE = 585578
TITLE_PREFIX = "assets/resources/dabao/pics/title/"
ICONOPS_PREFIX = "assets/resources/dabao/pics/icons/ops/"

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402  （复用清单协议要求的 SHA-1 摘要格式）

# 5233 第 23-63 行里 bg_code 以 missionselect_ 开头、且 Pics/Title 缺失的 13 个。
# 202602activity 已在 report 8 补过，不在此列表。
TARGETS = [
    "missionselect_Sing_RE",
    "missionselect_ContinuumTurbulenceRemake",
    "missionselect_PolarizedLight_RE",
    "missionselect_Reversible_RE",
    "missionselect_Labyrinthine Defense_RE",
    "missionselect_DualRandomness_RE",
    "missionselect_MirrorStage_RE",
    "missionselect_PoincareRecurrenceRemake",
    "missionselect_FixedPoint_RE",
    "missionselect_2022SummerExt",
    "missionselect_SlowshockExt",
    "missionselect_202412activityExt",
    "missionselect_202509rabbit",
]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def assert_under(base_dir, target):
    """规范化后必须落在 base_dir 内，拒绝 ../ 与目录逃逸。"""
    base_r = os.path.realpath(base_dir)
    target_r = os.path.realpath(target)
    if os.path.commonpath([base_r, target_r]) != base_r:
        raise SystemExit("拒绝写到允许目录之外: %r" % target)
    if ".." in os.path.normpath(target).split(os.sep):
        raise SystemExit("路径含 ..: %r" % target)
    return target_r


def find_bundle():
    hits = [os.path.join(BUNDLES, fn) for fn in os.listdir(BUNDLES)
            if fn.endswith(".ab") and fn.lower().endswith(ICONOPS_SUFFIX)]
    if len(hits) != 1:
        raise SystemExit("resource_icon_ops bundle 不唯一: %r" % hits)
    return hits[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--first-code", type=int, default=FIRST_NEW_CODE)
    a = ap.parse_args()

    path = assert_under(BUNDLES, find_bundle())
    size_before = os.path.getsize(path)
    log("bundle: %s (%d B)" % (os.path.basename(path), size_before))

    env = UnityPy.load(path)
    ab_o = None
    for o in env.objects:
        if o.type.name == "AssetBundle":
            ab_o = o
            break
    if ab_o is None:
        raise SystemExit("包里没有 AssetBundle 对象")
    tt = ab_o.read_typetree()
    cont = tt["m_Container"]
    existing_paths = set(cp for cp, _ in cont)

    # PathID -> (type, name)
    obj_info = {}
    for o in env.objects:
        if o.type.name in ("Sprite", "Texture2D"):
            try:
                obj_info[o.path_id] = (o.type.name, o.read().m_Name)
            except Exception:
                obj_info[o.path_id] = (o.type.name, "")

    # Icons/OPS path -> {type: pathid}
    icon = {}
    for cp, ci in cont:
        if cp.startswith(ICONOPS_PREFIX):
            pid = ci["asset"]["m_PathID"]
            typ, _nm = obj_info.get(pid, ("", ""))
            icon.setdefault(cp, {})[typ] = pid

    aliases = []
    new_rows = []
    code = a.first_code
    for name in TARGETS:
        for suffix in ("", "_base"):
            src_name = name + suffix
            src_path = ICONOPS_PREFIX + src_name.lower() + ".png"
            hit = icon.get(src_path)
            if not hit or "Sprite" not in hit or "Texture2D" not in hit:
                raise SystemExit("Icons/OPS 缺对象: %s (%r)" % (src_name, hit))
            title_path = TITLE_PREFIX + src_name.lower() + ".png"
            if title_path in existing_paths:
                log("  已存在，跳过: %s" % title_path)
                continue
            if not a.dry:
                # 与 202602 现有别名一致：先 Texture2D 再 Sprite。
                cont.append((title_path, {
                    "preloadIndex": 0, "preloadSize": 0,
                    "asset": {"m_FileID": 0, "m_PathID": hit["Texture2D"]},
                }))
                cont.append((title_path, {
                    "preloadIndex": 0, "preloadSize": 0,
                    "asset": {"m_FileID": 0, "m_PathID": hit["Sprite"]},
                }))
            existing_paths.add(title_path)
            aliases.append({
                "title_path": title_path,
                "icon_path": src_path,
                "sprite_path_id": hit["Sprite"],
                "texture_path_id": hit["Texture2D"],
            })
            new_rows.append({
                "pathKey": "Assets/Resources/DaBao/Pics/Title/%s.png" % src_name,
                "resName": "%s.png" % src_name,
                "abName": "resource_icon_ops",
                "prefabName": "",
                "hashCode": code,
                "packing": False,
                "hasCodes": [],
            })
            code += 1

    log("aliases=%d (paths=%d), new asset rows=%d, code range=%d..%d"
        % (len(aliases), len(aliases), len(new_rows),
           a.first_code, code - 1))
    if a.dry:
        print(json.dumps({"dry": True, "aliases": aliases,
                          "new_asset_rows": new_rows}, ensure_ascii=False, indent=1))
        return

    if not aliases:
        log("没有新增别名，bundle 不变")
        return

    bak = assert_under(BUNDLES, path + ".pre_avgfix.bak")
    if not os.path.exists(bak):
        shutil.copy2(path, bak)
        log("backup -> %s" % bak)

    ab_o.save_typetree(tt)
    data = env.file.save(packer="lz4")
    out = Path(assert_under(BUNDLES, path))
    out.write_bytes(data)
    size_after = out.stat().st_size
    log("written %d -> %d B, hash=%s" % (size_before, size_after, tm.sha1_dashed(str(out))))

    print(json.dumps({
        "bundle": "resource_icon_ops",
        "file": out.name,
        "layer": "Base",
        "size_before": size_before,
        "size_after": size_after,
        "fileHash": tm.sha1_dashed(str(out)),
        "aliases": aliases,
        "new_asset_rows": new_rows,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
