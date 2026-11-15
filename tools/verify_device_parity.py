#!/usr/bin/env python3
"""发布前闸门：清单要的字节 vs 真机上真能拿到的字节。

为什么需要这道闸：`server/`（宿主）和真机
`/sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/` 是两套独立数据。
2026-11-12 的事故就是宿主换了包、真机没换，清单又跟着宿主改，于是客户端
每次下载都拿旧字节 → 校验失败 → 无限重下，进度条来回跑。

`verify_manifest_full.py` 只比对宿主磁盘，看不出真机与清单不一致；这个脚本
补的就是那一半。改完清单、推包前后都该跑它。

它复刻服务端 `lookup_android` 的匹配规则（`server/gfserver.py`）：
  1. 先按「hashString + assetBundleName + .ab」精确匹配；
  2. 否则用 android_keys.json 里的内容键做后缀兜底，唯一命中才算数。
请求名的拼法来自客户端实际行为（真机 requests.log 里可见）。

本脚本不执行任何命令：真机文件清单由调用方事先导出成文本，脚本只做比对。
这样既没有命令注入面，也能在离线状态下复核历史数据。

先取真机清单（Git Bash 里跑，注意 MSYS2_ARG_CONV_EXCL）：
    export MSYS2_ARG_CONV_EXCL='*'
    adb -s a414a916 shell ls -l \\
      /sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/data/cdn/android3060 \\
      > .tmp/device_ls.txt

再比对：
    python -I tools/verify_device_parity.py --device-ls .tmp/device_ls.txt
    python -I tools/verify_device_parity.py --device-ls .tmp/device_ls.txt --verbose

退出码：0 全一致；1 有不一致/缺失；2 环境或解析失败。
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

DEFAULT_MANIFEST = ROOT / "server" / "data" / "cdn" / "ResConfigLocal"
DEFAULT_KEYS = ROOT / "server" / "data" / "android_keys.json"


def norm(s):
    """与服务端 _norm_key 完全一致。"""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def load_manifest(manifest):
    import UnityPy
    import trim_manifest as tm

    env = UnityPy.load(str(manifest))
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    target = None
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                target = o
                break
        except Exception:
            continue
    if target is None:
        if len(monos) == 1:
            target = monos[0]
        else:
            raise SystemExit("no ResData MonoBehaviour in %s" % manifest)
    head, sc, lists, enc, tail = tm.parse(target.get_raw_data())
    rows = []
    for name in ("Base", "Add"):
        rows.extend(lists[name])
    return sc, rows


def parse_device_ls(path):
    """解析 `adb shell ls -l <dir>` 的输出，返回 {文件名: 字节数}。

    文件名可能带空格（例如 `character_m4 sopmod ii_4507_he.ab`），所以不能取
    最后一个字段，要按「权限 链接 属主 属组 字节数 日期 时间 名字」整行切。
    日期两种写法都见过：
      真机  -rw-rw---- 1 u0_a22 sdcard_rw 1219939 2026-10-29 09:06 NAME
      宿主  -rw-r--r-- 2 molt   197121    1222122 Nov 10 12:01     NAME
    """
    line_re = re.compile(
        r"^\S+\s+\d+\s+\S+\s+\S+\s+(?P<size>\d+)\s+"
        r"(?:\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}|\w{3}\s+\d{1,2}\s+[\d:]{4,5})\s+"
        r"(?P<name>.+?)\s*$"
    )
    files = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = line_re.match(line.rstrip("\n"))
            if not m:
                continue
            name = m.group("name")
            if not name.endswith(".ab"):
                continue
            try:
                files[name] = int(m.group("size"))
            except ValueError:
                continue
    if not files:
        raise SystemExit("从 %s 里没解析出任何 .ab，确认导出的确实是 ls -l 输出" % path)
    return files


def find_hit(req_name, files, content_keys, normed):
    """复刻服务端 lookup_android：精确名 → 内容键后缀兜底。"""
    if req_name in files:
        return req_name
    req = norm(req_name[:-3] if req_name.endswith(".ab") else req_name)
    for key in content_keys:
        if len(key) < 6 or not req.endswith(key):
            continue
        hits = [fn for nk, fn in normed if nk.endswith(key)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            sizes = {files[h] for h in hits}
            if len(sizes) == 1:
                return hits[0]
        return None
    return None


def main():
    ap = argparse.ArgumentParser(description="清单 vs 真机包一致性闸门")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--keys", default=str(DEFAULT_KEYS))
    ap.add_argument("--device-ls", required=True,
                    help="adb shell ls -l <真机 android3060> 的输出文件")
    ap.add_argument("--verbose", action="store_true", help="逐条打印不一致项")
    args = ap.parse_args()

    for p, what in ((args.manifest, "清单"), (args.keys, "android_keys")):
        if not os.path.isfile(p):
            raise SystemExit("缺少%s：%s" % (what, p))
    if not os.path.isfile(args.device_ls):
        raise SystemExit("缺少真机清单：%s" % args.device_ls)

    sc, rows = load_manifest(args.manifest)
    print("清单 resVison=%s  条目=%d" % (sc.get("resVison"), len(rows)))

    with open(args.keys, encoding="utf-8") as f:
        content_keys = sorted({norm(k) for k in json.load(f) if k}, key=len, reverse=True)
    print("android_keys 内容键=%d" % len(content_keys))

    files = parse_device_ls(args.device_ls)
    print("真机 .ab=%d" % len(files))
    normed = sorted(((norm(fn[:-3]), fn) for fn in files), key=lambda it: -len(it[0]))

    ok = 0
    bad = []
    seen = set()
    for row in rows:
        abn = row.get("assetBundleName") or ""
        hs = row.get("hashString") or ""
        want = row.get("sizeOriginal") or row.get("size") or 0
        if not abn or not hs or not want:
            continue
        if abn in seen:                      # Base/Add 里同名只算一次
            continue
        seen.add(abn)

        req = "%s%s.ab" % (hs, abn)
        hit = find_hit(req, files, content_keys, normed)
        if hit is None:
            bad.append(("MISSING", abn, int(want), None, None))
            continue
        if files[hit] != int(want):
            bad.append(("MISMATCH", abn, int(want), files[hit], hit))
        else:
            ok += 1

    missing = sum(1 for b in bad if b[0] == "MISSING")
    mismatch = sum(1 for b in bad if b[0] != "MISSING")
    print("")
    print("== 查完 %d 条：ok=%d mismatch=%d missing=%d" % (
        ok + mismatch + missing, ok, mismatch, missing))

    limit = len(bad) if args.verbose else 40
    for kind, abn, want, got, fn in bad[:limit]:
        if kind == "MISSING":
            print("  MISSING   %-40s 清单=%d  真机没有可匹配的文件" % (abn, want))
        else:
            print("  %-9s %-40s 清单=%d  真机=%s  文件=%s" % (kind, abn, want, got, fn))
    if len(bad) > limit:
        print("  ...还有 %d 条，加 --verbose 看全" % (len(bad) - limit))

    if bad:
        print("")
        print("VERDICT: FAIL -- 清单与真机不一致，别发这份清单")
        print("修法：把宿主 server/data/cdn/android3060/ 下的新包推到真机，")
        print("      不要反过来改清单去迁就宿主 —— 真机才是客户端实际拿包的地方。")
        return 1
    print("")
    print("VERDICT: OK -- 清单与真机一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
