# -*- coding: utf-8 -*-
"""给「自动补出来的清单条目」补 resName（官方条目都有，我们生成的没有）。

背景（2026-10-09 实机定案）：客户端解析一条资源路径时除了 pathKey 还要用
`resName`（真正喂给 `AssetBundle.LoadAsset` 的对象名）。官方条目形如

    {"pathKey":"Assets/Resources/DaBao/Pics/Guns/KP31_310/KP31_310_big_HE.prefab",
     "resName":"KP31_310_big_HE.prefab", ...}

而 add_bundle_entries.py 生成的条目 resName 是空串 → 客户端查得到包、拿不到对象名
→ logcat 报 `Assets/.../SP9_8102_big_HE.prefab对象即不存在配置数据中`（实测）。

本工具按包内真实对象名回填 resName：读每个包的 AssetBundle.m_Container，
把 (容器路径 -> 对象名) 与条目里 pathKey 的叶子（大小写无关）对齐后写回。

    python fix_entry_resname.py --in-raw tmp_resdata4.raw \
        --out-bundle tmp_new_manifest5.bundle --bundles character_sp9_8102_he ...
    python fix_entry_resname.py --in-raw x.raw --out-bundle y.bundle --auto-all

--auto-all: 处理清单里**所有** resName 为空的条目（含上一轮补的 spine/HE 包）。
只读源包，产物写到 WORK_ROOT。
"""
import argparse
import os
import re
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)
WORK_ROOT = Path(os.path.dirname(ROOT))
CDN = os.path.join(ROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
SHELL = os.path.join(CDN, "ResConfigLocal")

norm = tm.norm


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def work_file(name):
    if not name or name != os.path.basename(name) or name in (".", ".."):
        raise SystemExit("只接受纯文件名: %r" % name)
    return WORK_ROOT / name


def find_bundle_file(bundle_name):
    n = norm(bundle_name)
    hits = []
    for fn in os.listdir(BUNDLES):
        if fn.endswith(".ab") and norm(fn[:-3]).endswith(n):
            hits.append(os.path.join(BUNDLES, fn))
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        sizes = {os.path.getsize(p) for p in hits}
        if len(sizes) == 1:
            return hits[0]
    return None


def objnames_of(path):
    """容器路径(小写) -> 对象名（原大小写）。"""
    env = UnityPy.load(str(path))
    ids = {}
    cont = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            try:
                d = o.read()
                cont = [(p, i) for p, i in (getattr(d, "m_Container", None) or [])]
            except Exception:
                pass
        else:
            try:
                ids[o.path_id] = getattr(o.read(), "m_Name", "") or ""
            except Exception:
                continue
    out = {}
    for p, info in cont:
        pid = getattr(getattr(info, "asset", None), "m_PathID", None)
        nm = ids.get(pid, "")
        if nm:
            out[p.lower()] = nm
    return out


def leaf(pathkey):
    return pathkey.rsplit("/", 1)[-1].lower()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-raw", required=True)
    ap.add_argument("--out-bundle", required=True)
    ap.add_argument("--bundles", nargs="*", default=[])
    ap.add_argument("--auto-all", action="store_true")
    ap.add_argument("--res-vison", help="顺带改清单版本号（客户端据此判断清单变了）")
    a = ap.parse_args()

    raw = work_file(a.in_raw).read_bytes()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison

    want = {norm(x) for x in a.bundles}
    fixed_rows = 0
    fixed_bundles = 0
    skipped = []
    cache = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            rows = it.get("assetAllRes") or []
            if not rows or all((r.get("resName") or "") for r in rows):
                continue
            bn = it["assetBundleName"]
            if not a.auto_all and norm(bn) not in want:
                continue
            if norm(bn) not in cache:
                p = find_bundle_file(bn)
                cache[norm(bn)] = objnames_of(p) if p else None
            names = cache[norm(bn)]
            if not names:
                skipped.append(bn)
                continue
            n_fixed = 0
            for r in rows:
                if r.get("resName"):
                    continue
                nm = names.get((r.get("pathKey") or "").lower())
                if not nm:
                    # 容器路径与 pathKey 的目录部分不一致时，按叶子兜底
                    lf = leaf(r.get("pathKey") or "")
                    cands = [v for k, v in names.items() if k.rsplit("/", 1)[-1] == lf]
                    nm = cands[0] if len(set(cands)) == 1 else ""
                if nm:
                    ext = (r.get("pathKey") or "").rsplit(".", 1)[-1]
                    r["resName"] = nm if nm.lower().endswith("." + ext.lower()) \
                        else "%s.%s" % (nm, ext)
                    n_fixed += 1
            if n_fixed:
                fixed_bundles += 1
                fixed_rows += n_fixed
                log("  %-44s +resName x%d" % (bn, n_fixed))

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
        sys.exit("shell 里没有 ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out_p = work_file(a.out_bundle)
    out_p.write_bytes(env.file.save(packer="lz4"))
    log("fixed %d rows in %d bundles -> %s" % (fixed_rows, fixed_bundles, out_p))
    if skipped:
        log("skipped (no bundle file): %s" % ", ".join(skipped[:10]))


if __name__ == "__main__":
    main()
