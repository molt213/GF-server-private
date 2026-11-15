"""生成 docs/asset_manifest_requests_avg.json（给清单代理的请求，不改清单本身）。

输入：
  - server/data/cdn/ResConfigLocal（只读，取当前 bundle/asset 行）
  - tools/_iconops_alias_report.json（add_iconops_title_aliases.py 输出）
  - tools/_missionbar_skip_report.json（append_missionbar_skip.py 输出）

输出：
  - docs/asset_manifest_requests_avg.json

用法：python tools/gen_asset_manifest_requests_avg.py
"""
import json
import os
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
DOCS = os.path.join(ROOT, "docs")
MANIFEST = os.path.join(ROOT, "server", "data", "cdn", "ResConfigLocal")
OUT = os.path.join(DOCS, "asset_manifest_requests_avg.json")

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def assert_under(base_dir, target):
    base_r = os.path.realpath(base_dir)
    target_r = os.path.realpath(target)
    if os.path.commonpath([base_r, target_r]) != base_r:
        raise SystemExit("拒绝写到允许目录之外: %r" % target)
    if ".." in os.path.normpath(target).split(os.sep):
        raise SystemExit("路径含 ..: %r" % target)
    return target_r


def raw_mono_name(o):
    raw = o.get_raw_data()
    if len(raw) < 32:
        return None
    n = int.from_bytes(raw[28:32], "little", signed=True)
    if not (0 < n <= 64) or 32 + n > len(raw):
        return None
    try:
        return raw[32:32 + n].decode("utf-8")
    except UnicodeDecodeError:
        return None


def load_manifest():
    env = UnityPy.load(MANIFEST)
    target = None
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        name = None
        try:
            name = o.read().m_Name
        except Exception:
            name = None
        if name is None:
            name = raw_mono_name(o)
        if name == "ResData":
            target = o
            break
    if target is None:
        raise SystemExit("ResConfigLocal 里没有 ResData")
    head, sc, lists, enc, tail_off = tm.parse(target.get_raw_data())
    return sc, lists


def bundle_entry(lists, name):
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if tm.norm(it["assetBundleName"]) == tm.norm(name):
                return lst, it
    raise SystemExit("清单里没有 bundle: %s" % name)


def asset_row(entry, path_key):
    for a in entry["assetAllRes"]:
        if a["pathKey"].lower() == path_key.lower():
            return a
    raise SystemExit("bundle %s 里没有 asset: %s"
                     % (entry["assetBundleName"], path_key))


def main():
    sc, lists = load_manifest()
    icon = json.loads(Path(os.path.join(BASE, "_iconops_alias_report.json"))
                      .read_text(encoding="utf-8"))
    lua = json.loads(Path(os.path.join(BASE, "_missionbar_skip_report.json"))
                     .read_text(encoding="utf-8"))

    gunfi_layer, gunfi = bundle_entry(lists, "avgpicprefabs_gunfi")
    gungo_layer, gungo = bundle_entry(lists, "avgpicprefabs_gungo")
    amap_layer, amap = bundle_entry(lists, "resource_activitymap")

    gunfi_codes = [415318, 415320, 415322, 415324, 415326, 415328]
    gungo_codes = [447126, 447128]
    ops202507_codes = [583795, 583797, 583799, 583801, 583803,
                       583805, 583807, 583809, 583811, 583813,
                       583815, 583817, 583819, 583821, 583823,
                       583825, 583827, 583829, 583831, 583833]

    row_updates = []
    for pk in ("Assets/Resources/DaBao/AVGPicPrefabs/Fixguide.prefab",
               "Assets/Resources/DaBao/AVGPicPrefabs/Fixguide2.prefab"):
        a = asset_row(gunfi, pk)
        row_updates.append({
            "assetBundleName": "avgpicprefabs_gunfi",
            "pathKey": a["pathKey"],
            "hashCode": a["hashCode"],
            "set_hasCodes": gunfi_codes,
        })
    a = asset_row(gungo, "Assets/Resources/DaBao/AVGPicPrefabs/Golyat.prefab")
    row_updates.append({
        "assetBundleName": "avgpicprefabs_gungo",
        "pathKey": a["pathKey"],
        "hashCode": a["hashCode"],
        "set_hasCodes": gungo_codes,
    })
    a = asset_row(amap, "Assets/Resources/DaBao/Pics/ActivityMap/202507Activity_Left.prefab")
    row_updates.append({
        "assetBundleName": "resource_activitymap",
        "pathKey": a["pathKey"],
        "hashCode": a["hashCode"],
        "set_hasCodes": ops202507_codes,
    })

    req = {
        "schema_version": 1,
        "agent": "AVG标题员",
        "generated_at": "2026-10-28",
        "scope": [
            "avgpicprefabs_gunfi / avgpicprefabs_gungo 的 Sprite 依赖 hasCodes",
            "resource_icon_ops 的 Pics/Title/missionselect_* 别名",
            "OPS 左背景 202410/202412/202507 预加载",
            "assetactivity 缺失兜底（Lua 热修）",
        ],
        "manifest": {
            "path": "server/data/cdn/ResConfigLocal",
            "observed_clientVison": sc.get("clientVison"),
            "observed_resVison": sc.get("resVison"),
            "requested_res_vison": str(int(sc.get("resVison")) + 1),
            "note": ("本代理未改 ResConfigLocal；请清单代理按本文件应用。"
                     "resVison 至少 +1；若与其他代理的改动合并，"
                     "取合并后最大值再 +1。"),
        },
        "bundle_updates": [
            {
                "assetBundleName": "resource_icon_ops",
                "layer": icon["layer"],
                "file": icon["file"],
                "reason": "追加 26 个 Pics/Title 容器别名（13 个 missionselect_* 及其 _base）",
                "sizeOriginal": icon["size_after"],
                "sizeCompress": icon["size_after"],
                "fileHash": icon["fileHash"],
                "fileHashs": [icon["fileHash"]],
                "crc": 0,
                "container_entries_added": len(icon["aliases"]) * 2,
            },
            {
                "assetBundleName": "asset_textlpatch",
                "layer": "Base",
                "file": lua["file"],
                "reason": ("3060/MissionSelectionActivityBar 追加 missionbar-skip "
                           "Lua 热修（CreateMissionBar pcall 兜底）"),
                "sizeOriginal": lua["size_after"],
                "sizeCompress": lua["size_after"],
                "fileHash": lua["fileHash"],
                "fileHashs": [lua["fileHash"]],
                "crc": 0,
            },
        ],
        "asset_row_updates": row_updates,
        "asset_row_additions": [
            {
                "assetBundleName": "resource_icon_ops",
                "rows": icon["new_asset_rows"],
            },
        ],
        "verified_no_change": [
            {
                "item": "active_*logo",
                "conclusion": "23/23 已存在，无需改资产",
                "evidence": ("5233 第 23-63 行 scene_name 非空的 23 个 logo 全部在 "
                             "resource_title 的 assets/resources/dabao/pics/title/"
                             "<name>.png 容器里，且清单 resource_title 有对应 "
                             "Pics/Title/<name>.png 行（本代理用 UnityPy + "
                             "trim_manifest 逐项核对，BAD=[]）。"),
            },
            {
                "item": "202410Activity_Left.prefab",
                "conclusion": "hasCodes 已覆盖，无变更",
                "evidence": ("UnityPy 遍历该 prefab 层级得到 18 个 ops_202410 Sprite "
                             "引用，全部 18 个 hashCode 都在现有 hasCodes 里"
                             "（缺失码 []）。"),
            },
            {
                "item": "202412Activity_Left.prefab",
                "conclusion": "hasCodes 已覆盖，无变更",
                "evidence": ("UnityPy 遍历得到 19 个 ops_202412 Sprite 引用，全部 19 个 "
                             "hashCode 都在现有 hasCodes 里（缺失码 []）。"),
            },
            {
                "item": "avgpicprefabs_gunfi/gungo 的 PPtr",
                "conclusion": "不改 prefab/bundle，只加 hasCodes",
                "evidence": ("两个 prefab 的 Image.m_Sprite 都是 {FileID:0,PathID:0}，"
                             "不是跨包 PPtr；真正贴图在 character_apc556/"
                             "character_golyat 的 Sprite 行（415318..415328 / "
                             "447126,447128）。"),
            },
        ],
        "blocked": [
            {
                "item": "assetactivity / MissionBarActivity",
                "status": "无法从 PC/Android/官方清单取得资源包",
                "evidence": ("PC Res/Pc 无 assetactivity/ MissionBarActivity；"
                             "Android manifest 6321 条无 assetactivity；"
                             "requests.log:173035/173265 为 404，"
                             "crashlog:12935 起为 bundle 缺失/不兼容。"),
                "fallback": ("已在 asset_textlpatch 的 "
                             "luapatch/3060/missionselectionactivitybar.lua.txt 追加 "
                             "missionbar-skip：hotfix MissionSelectionController."
                             "CreateMissionBar，pcall 包裹原方法，缺失时静默跳过；"
                             "源文件 tools/_lua_new/missionbar_skip.lua。"),
            },
        ],
        "deployment_notes": [
            "应用本文件后重启服务端，并让客户端重新拉 ResConfigLocal（resVison +1）。",
            "asset_row_updates 只改 hasCodes，不改对应 bundle 文件；只有 bundle_updates 里的两条需要同步 sizeOriginal/sizeCompress/fileHash/fileHashs。",
            "resource_icon_ops 新 asset 行 hashCode 585578..585603，已在全清单范围内唯一。",
            "asset_textlpatch 的 PatchList 已有 patch3060/MissionSelectionActivityBar 条目，未改 PatchList。",
            "本文件不包含实机验收；需在 MuMu 上按 5233 第 23-63 行逐个活动复核。",
        ],
    }

    out = Path(assert_under(DOCS, OUT))
    out.write_text(json.dumps(req, ensure_ascii=False, indent=1), encoding="utf-8")
    log("written %s (%d B)" % (out, out.stat().st_size))
    log("row_updates=%d row_additions=%d bundle_updates=%d"
        % (len(row_updates), len(icon["new_asset_rows"]), len(req["bundle_updates"])))


if __name__ == "__main__":
    main()
