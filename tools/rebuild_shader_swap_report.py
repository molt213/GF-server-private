# -*- coding: utf-8 -*-
"""按现有产物重建「PC shader 全量换装」的逐包报告（2026-10-12 G-S10 复核要求）。

背景：全量运行写的是单文件 tools/shader_swap_report.json，被后来的单包运行覆盖
（现在只剩 97B / 1 个包）；本工具用仍存在的产物（tools/pc_shaders.json 的 2326 名单、
server/data/cdn/_bak_android/*.pre_shaderswap.bak 备份、现役 android3060 包）重建逐包
状态，落成带时间戳的报告，供事后审计。

用法: python tools/rebuild_shader_swap_report.py [--limit N]
输出: tools/shader_swap_report.rebuilt.<yyyymmdd-HHMMSS>.json
"""
import argparse
import json
import time
from pathlib import Path

import UnityPy

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"
BACKUP = ROOT / "server" / "data" / "cdn" / "_bak_android"
LIST = BASE / "pc_shaders.json"


def shaders_of(path):
    """返回 [(名字, platforms, raw长度), ...]（全部 Shader 对象）。"""
    env = UnityPy.load(str(path))
    out = []
    try:
        for o in env.objects:
            if o.type.name != "Shader":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                out.append(("<typetree 读不出>", [], len(o.get_raw_data())))
                continue
            plats = tt.get("platforms") or []
            name = (tt.get("m_ParsedForm") or {}).get("m_Name") or "?"
            out.append((name, list(plats), len(o.get_raw_data())))
    finally:
        del env
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    listing = json.loads(LIST.read_text(encoding="utf-8"))
    names = sorted(listing.keys())
    if a.limit:
        names = names[:a.limit]

    entries = []
    n_ok = n_still = n_missing = n_nobak = 0
    t0 = time.time()
    for i, fn in enumerate(names, 1):
        p = ANDROID / fn
        e = {"bundle": fn, "in_2326_list": True}
        bak = BACKUP / (fn + ".pre_shaderswap.bak")
        e["backup"] = bak.name if bak.exists() else None
        if not bak.exists():
            n_nobak += 1
        if not p.exists():
            e["state"] = "missing"
            n_missing += 1
        else:
            sh = shaders_of(p)
            e["shaders"] = [{"name": s[0], "platforms": s[1], "size": s[2]}
                            for s in sh]
            bad = [s for s in sh if 5 not in s[1]]
            if bad:
                e["state"] = "still-pc-blob"
                e["bad"] = [s[0] for s in bad]
                n_still += 1
            else:
                e["state"] = "ok"
                n_ok += 1
        entries.append(e)
        if i % 200 == 0:
            el = time.time() - t0
            print("... %d/%d (%.0fs)" % (i, len(names), el), flush=True)

    out = {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source_list": "tools/pc_shaders.json",
        "note": ("按现有产物重建：全量运行写单文件报告被后续单包运行覆盖，"
                 "此文件用 2326 名单 + .pre_shaderswap.bak 备份 + 现役包重建"),
        "counts": {"total": len(names), "ok": n_ok, "still_pc_blob": n_still,
                   "missing": n_missing, "no_backup": n_nobak},
        "entries": entries,
    }
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = BASE / ("shader_swap_report.rebuilt.%s.json" % stamp)
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print("counts:", out["counts"])
    print("仍缺 [5] 的包:", [e["bundle"] for e in entries
                            if e["state"] == "still-pc-blob"])
    print("已写", dst)


main()
