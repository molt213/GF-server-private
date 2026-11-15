"""去掉 ResData 清单里**同一包内完全重复**的资产行（pathKey 相同、abName 相同）。

背景：2026-10-09 客户端日志出现 `[Error]重复添加assets/sprites/_nospritepacker/
activityops_202602/雨2.png`——自补的精灵包（activityops_202507/202509/202602 等）被
重复追加过同名行（341 条）。重复行本身不致命（客户端去重后继续），但会一直刷错误，
且行表是「按路径找包」的唯一索引，留着是隐患。

本工具只删「同一条 assetBundleName 下 pathKey 完全一致」的多余行（保留第一条），
不动 fileHash / 不删包条目 → 客户端不会重下任何包。

用法：
  python dedupe_asset_rows.py --in-raw tmp.raw --out-bundle tmp.bundle [--out-raw tmp2.raw] [--dry]
"""
import argparse
import os
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)
WORK_ROOT = Path(os.path.dirname(ROOT))
SHELL = os.path.join(ROOT, "server", "data", "cdn", "ResConfigLocal")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def work_file(name):
    if not name or name != os.path.basename(name):
        raise SystemExit("只接受纯文件名: %r" % name)
    if name in (".", "..") or "/" in name or "\\" in name:
        raise SystemExit("非法文件名: %r" % name)
    return WORK_ROOT / name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-raw", required=True)
    ap.add_argument("--out-bundle", required=True)
    ap.add_argument("--out-raw")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    raw = work_file(a.in_raw).read_bytes()
    head, sc, lists, enc, tail_off = tm.parse(raw)

    removed = 0
    per_bundle = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            rows = it.get("assetAllRes") or []
            # 保留**最后**一条重复行：manifest_diff 的口径也是「后出现的为准」，
            # 这样 hasCodes 里引用到的那条仍然有效（不会出现悬空依赖码）。
            last = {}
            for i, r in enumerate(rows):
                last[(r.get("pathKey") or "").lower()] = i
            keep = []
            for i, r in enumerate(rows):
                k = (r.get("pathKey") or "").lower()
                if last[k] != i:
                    removed += 1
                    per_bundle[it.get("assetBundleName")] = per_bundle.get(
                        it.get("assetBundleName"), 0) + 1
                    continue
                keep.append(r)
            if len(keep) != len(rows):
                it["assetAllRes"] = keep

    log("删除重复行 %d 条，涉及包 %d 个" % (removed, len(per_bundle)))
    for b, n in sorted(per_bundle.items(), key=lambda x: -x[1])[:10]:
        log("   %-46s %d" % (b, n))
    if a.dry or not removed:
        log("dry/无改动：未写文件")
        return

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    env = UnityPy.load(SHELL)
    target = None
    for o in env.objects:
        if o.type.name == "MonoBehaviour":
            try:
                if o.read().m_Name == "ResData":
                    target = o
                    break
            except Exception:
                continue
    if target is None:
        raise SystemExit("shell 里没有 ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out_p = work_file(a.out_bundle)
    out_p.write_bytes(env.file.save(packer="lz4"))
    log("-> %s" % out_p)
    if a.out_raw:
        p = work_file(a.out_raw)
        p.write_bytes(new_raw)
        log("new raw -> %s" % p)


if __name__ == "__main__":
    main()
