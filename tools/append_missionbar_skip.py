"""把 missionbar_skip.lua 追加进 assettextlpatch 的 3060/MissionSelectionActivityBar。

背景：assetactivity.ab 在 PC/Android/官方 CDN 都不存在，MissionSelectionController.
CreateMissionBar 每次 RefreshUI 抛 NRE。Lua 侧用 xLua hotfix 包一层 pcall 跳过。
本工具只改 assettextlpatch.ab 里**一个** TextAsset（按容器路径精确定位），
不动 PatchList（patch3060 已有 "3060/MissionSelectionActivityBar" 条目），
也不改 ResConfigLocal；清单改动写入 docs/asset_manifest_requests_avg.json。

用法：
  python tools/append_missionbar_skip.py --dry
  python tools/append_missionbar_skip.py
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
sys.path.insert(0, BASE)
import patch_cdn_lua as pcl  # noqa: E402
import trim_manifest as tm  # noqa: E402

TARGET_CONTAINER = ("assets/resources/dabao/luapatch/3060/"
                    "missionselectionactivitybar.lua.txt")
LUA_FILE = os.path.join(BASE, "_lua_new", "missionbar_skip.lua")
MARKER = "missionbar-skip"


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    bundle = assert_under(os.path.join(ROOT, "server", "data", "cdn", "android3060"),
                          str(pcl.LUA_BUNDLE))
    snippet = Path(LUA_FILE).read_text(encoding="utf-8")
    size_before = os.path.getsize(bundle)
    log("bundle: %s (%d B)" % (os.path.basename(bundle), size_before))

    env = UnityPy.load(bundle)
    ab_o = None
    for o in env.objects:
        if o.type.name == "AssetBundle":
            ab_o = o
            break
    if ab_o is None:
        raise SystemExit("lpatch 包里没有 AssetBundle")
    cont = {cp: ci.asset.m_PathID for cp, ci in ab_o.read().m_Container}
    pid = cont.get(TARGET_CONTAINER)
    if pid is None:
        raise SystemExit("容器不存在: %s" % TARGET_CONTAINER)

    target = None
    for o in env.objects:
        if o.path_id == pid and o.type.name == "TextAsset":
            target = o
            break
    if target is None:
        raise SystemExit("TextAsset 不存在: pathID=%s" % pid)

    d = target.read()
    cur = d.m_Script
    if isinstance(cur, str):
        cur = cur.encode("utf-8", "ignore")
    plain = pcl.xor_stream(bytes(cur)).decode("utf-8", "replace")
    if MARKER in plain:
        log("已含 %s，跳过（幂等）" % MARKER)
        return

    new_plain = plain.rstrip("\n") + "\n\n" + snippet
    log("append %d -> %d bytes" % (len(plain.encode("utf-8")),
                                   len(new_plain.encode("utf-8"))))
    if a.dry:
        log("[dry] 不落盘")
        return

    bak = assert_under(os.path.dirname(bundle), bundle + ".pre_missionbarskip.bak")
    if not os.path.exists(bak):
        shutil.copy2(bundle, bak)
        log("backup -> %s" % bak)

    new = pcl.xor_stream(new_plain.encode("utf-8")).decode("utf-8", "surrogateescape")
    try:
        d.m_Script = new
        d.save()
    except Exception:
        tt = target.read_typetree()
        tt["m_Script"] = new
        target.save_typetree(tt)
    data = env.file.save(packer="lz4")
    out = Path(assert_under(os.path.dirname(bundle), bundle))
    out.write_bytes(data)
    log("written %d -> %d B, hash=%s" % (size_before, out.stat().st_size,
                                         tm.sha1_dashed(str(out))))
    print(json.dumps({
        "bundle": "asset_textlpatch",
        "file": out.name,
        "size_before": size_before,
        "size_after": out.stat().st_size,
        "fileHash": tm.sha1_dashed(str(out)),
        "patched_container": TARGET_CONTAINER,
        "lua_source": "tools/_lua_new/missionbar_skip.lua",
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
