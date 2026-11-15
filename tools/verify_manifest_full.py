"""全量清单自检：逐条核对 ResData(Base+Add) 的 fileHash 与磁盘文件是否一致。

背景：tools/verify_manifest_hashes.py 名字像校验器，实际只检查「abName 在磁盘上唯一命中」
并打印磁盘 SHA-1，**从未与清单里的 fileHash 比对**，且默认 --filter 只覆盖一个包名。
作为「客户端不会反复重下 / 校验失败」的硬门槛它是失效的。本工具补上真正的逐条比对。

客户端口径（trim_manifest.sha1_dashed 注释）：下载完成后客户端用清单 fileHash
（SHA-1，连字符大写）核对本地文件 → 不一致就反复重下（M33 实录）。

条目 → 磁盘文件：norm(文件名去 .ab) 以 norm(assetBundleName) 结尾且命中恰好 1 个
（与 trim_manifest.find_bundle_file / batch_swap_pc_shaders 的清单更新同一口径）。

分类：
  ok        命中 1 个文件，fileHash 一致
  mismatch  fileHash 与磁盘不符（客户端会重下/校验失败）
  miss      磁盘 0 命中（客户端请求会 404）
  ambig     磁盘多个命中（trim 规则会丢弃该条目）
  err       读文件失败（被占用/名字非法等）
sizeOriginal/sizeCompress 只统计不判定（官方条目 sizeOriginal 可能是解压后大小）。

用法：
  python tools/verify_manifest_full.py                  # 全量
  python tools/verify_manifest_full.py --filter spine   # 只查 abName 含该子串的条目
  python tools/verify_manifest_full.py --json out.json  # 明细落盘
退出码：ok 之外有任何一类时 1，否则 0。
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
CDN = ROOT / "server" / "data" / "cdn"
BUNDLES = CDN / "android3060"
SHELL = CDN / "ResConfigLocal"

sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402


def load_manifest(path):
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("清单壳里没有 MonoBehaviour(ResData)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(SHELL))
    ap.add_argument("--filter", default="")
    ap.add_argument("--json")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    _head, sc, lists, _enc, _tail = load_manifest(a.manifest)
    print("resVison=%s" % sc.get("resVison"), flush=True)

    files = {}
    for fn in os.listdir(str(BUNDLES)):
        if fn.endswith(".ab"):
            files.setdefault(tm.norm(fn[:-3]), fn)
    print("磁盘包 %d 个" % len(files), flush=True)

    items = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            items.append((lst, it))
    if a.filter:
        f = tm.norm(a.filter)
        items = [(l, it) for l, it in items if f in tm.norm(it.get("assetBundleName") or "")]
    print("待查条目 %d" % len(items), flush=True)

    t0 = time.time()
    ok, mismatch, miss, ambig, err = 0, [], [], [], []
    sz_orig, sz_comp = 0, 0
    for i, (lst, it) in enumerate(items, 1):
        ab = it.get("assetBundleName") or ""
        k = tm.norm(ab)
        if not k:
            miss.append({"list": lst, "ab": ab, "why": "空名"})
            continue
        cands = [fn for nk, fn in files.items() if nk.endswith(k)]
        if len(cands) == 0:
            miss.append({"list": lst, "ab": ab, "why": "0 命中"})
            continue
        if len(cands) > 1:
            ambig.append({"list": lst, "ab": ab, "hits": sorted(cands)[:5]})
            continue
        fp = os.path.join(str(BUNDLES), cands[0])
        try:
            sz = os.path.getsize(fp)
            fh = tm.sha1_dashed(fp)
        except OSError as e:
            err.append({"list": lst, "ab": ab, "file": cands[0], "why": repr(e)})
            continue
        if str(it.get("sizeOriginal")) == str(sz):
            sz_orig += 1
        if str(it.get("sizeCompress")) == str(sz):
            sz_comp += 1
        if it.get("fileHash") != fh:
            mismatch.append({"list": lst, "ab": ab, "file": cands[0],
                             "manifest": it.get("fileHash"), "disk": fh})
            continue
        ok += 1
        if not a.quiet and i % 1000 == 0:
            print("... %d/%d (%.0fs)" % (i, len(items), time.time() - t0), flush=True)

    dt = time.time() - t0
    print("== 查完 %d 条：ok=%d mismatch=%d miss=%d ambig=%d err=%d (%.0fs)"
          % (len(items), ok, len(mismatch), len(miss), len(ambig), len(err), dt))
    print("sizeOriginal==磁盘 %d 条；sizeCompress==磁盘 %d 条（仅统计）" % (sz_orig, sz_comp))
    for m in mismatch[:50]:
        print("MISMATCH [%s] %s\n   清单=%s\n   磁盘=%s (%s)"
              % (m["list"], m["ab"][:70], m["manifest"], m["disk"], m["file"][:50]))
    for m in miss[:50]:
        print("MISS     [%s] %s (%s)" % (m["list"], m["ab"][:70], m["why"]))
    for m in ambig[:50]:
        print("AMBIG    [%s] %s hits=%d %s" % (m["list"], m["ab"][:70], len(m["hits"]), m["hits"]))
    for m in err[:50]:
        print("ERR      [%s] %s %s" % (m["list"], m["ab"][:70], m["why"]))

    if a.json:
        Path(a.json).write_text(json.dumps(
            {"resVison": sc.get("resVison"), "checked": len(items), "ok": ok,
             "mismatch": mismatch, "miss": miss, "ambig": ambig, "err": err},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print("明细 -> %s" % a.json)

    bad = len(mismatch) + len(miss) + len(ambig) + len(err)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
