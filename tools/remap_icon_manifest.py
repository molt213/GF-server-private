"""M17: remap icon pathKeys to their TRUE bucket bundles (stdout emitter).

The 29 resource_icon_item* bundles are name-hash BUCKETS: core.png lives in
resource_icon_itemc, iop_contract.png in resource_icon_itemi, ...  The
manifest backfill wrongly attached every icon pathKey row to the main
`resource_icon_item` entry, so the client loads the main bundle and misses
("resource_icon_item包无...对象") even though the icon bundles are cached.

This tool rebuilds the manifest: every assetAllRes row whose pathKey is an
item icon is MOVED into the entry of the bundle that actually contains it
(per tools/_container_index.jsonl) and its abName rewritten.  Everything
else is byte-preserved.  Prints the rebuilt bundle to STDOUT.

Usage:
  python tools/remap_icon_manifest.py --res-vison 190115 > ResConfigLocal.m18
"""
import argparse
import json
import os
import sys

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trim_manifest as tm  # noqa: E402

GFROOT = r"D:\claude\gf\gfserver"
MANIFEST = os.path.join(GFROOT, "server", "data", "cdn", "ResConfigLocal")
IDX = os.path.join(GFROOT, "tools", "_container_index.jsonl")
MARK = "/pics/icons/item/"


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def load_true_owner():
    """lower(container path) -> assetBundleName 真实归属。"""
    owner = {}
    with open(IDX, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            ab = d.get("ab") or ""
            if not ab.startswith("resource_icon_item"):
                continue
            for c, _n in d.get("g") or []:
                low = c.lower()
                if MARK in low:
                    owner.setdefault(low, ab)
    return owner


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=MANIFEST)
    ap.add_argument("--res-vison", default=None)
    ap.add_argument("--refresh-substr", default="resourceiconitem",
                    help="逗号分隔：这些子串命中的条目按磁盘刷新 fileHash/size")
    a = ap.parse_args()
    refresh_keys = [s.strip() for s in a.refresh_substr.split(",") if s.strip()]

    owner = load_true_owner()
    log("true owners: %d icon paths" % len(owner))

    with open(a.manifest, "rb") as f:
        raw_file = f.read()
    if raw_file[:7] == b"UnityFS":
        env0 = UnityPy.load(a.manifest)
        blk = None
        for o in env0.objects:
            if o.type.name == "MonoBehaviour":
                try:
                    if o.read().m_Name == "ResData":
                        blk = o.get_raw_data()
                        break
                except Exception:
                    continue
        if blk is None:
            sys.exit("no ResData in " + a.manifest)
        raw = blk
    else:
        raw = raw_file
    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison

    # entry index by exact assetBundleName
    by_ab = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            by_ab.setdefault(it["assetBundleName"], it)

    moved = 0
    unmoved = 0
    created = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            rows = it.get("assetAllRes") or []
            keep = []
            for r in rows:
                low = r["pathKey"].lower()
                if MARK not in low:
                    keep.append(r)
                    continue
                true_ab = owner.get(low)
                if not true_ab:
                    keep.append(r)
                    unmoved += 1
                    continue
                if true_ab == it["assetBundleName"]:
                    keep.append(r)
                    continue
                target = by_ab.get(true_ab)
                if target is None:
                    # 桶包不在清单里（原版是单大包、磁盘是 PC 分桶包）→ 合成条目
                    import hashlib
                    import re as _re
                    bdir = os.path.join(GFROOT, "server", "data", "cdn",
                                        "android3060")
                    fn = None
                    for x in os.listdir(bdir):
                        if x.endswith(".ab") and tm.norm(x[:-3]).endswith(
                                tm.norm(true_ab)):
                            fn = x
                            break
                    if fn is None:
                        keep.append(r)
                        unmoved += 1
                        continue
                    fpath = os.path.join(bdir, fn)
                    m = _re.match(r"^([0-9a-f]{32})", fn)
                    hs = m.group(1) if m else hashlib.sha1(
                        true_ab.encode()).hexdigest()
                    h = hashlib.sha1()
                    with open(fpath, "rb") as f2:
                        for chunk in iter(lambda: f2.read(1 << 20), b""):
                            h.update(chunk)
                    sha = "-".join(h.hexdigest().upper()[i:i + 2]
                                   for i in range(0, 40, 2))
                    size = os.path.getsize(fpath)
                    target = {"assetBundleName": true_ab,
                              "resname": hs + true_ab,
                              "hashString": hs,
                              "fileHash": sha,
                              "fileHashs": [sha],
                              "crc": 0,
                              "sizeOriginal": size,
                              "sizeCompress": size,
                              "assetAllRes": []}
                    lists["Add"].append(target)
                    by_ab[true_ab] = target
                    created += 1
                r["abName"] = true_ab
                target.setdefault("assetAllRes", []).append(r)
                moved += 1
            it["assetAllRes"] = keep

    log("moved rows: %d  (kept-in-place: %d)  entries created: %d"
        % (moved, unmoved, created))

    # 图标族条目的 fileHash/size 一律按磁盘现值刷新（去重/重排后文件已变）
    import hashlib
    bdir = os.path.join(GFROOT, "server", "data", "cdn", "android3060")
    files_by_key = {}
    for x in os.listdir(bdir):
        if x.endswith(".ab"):
            files_by_key[tm.norm(x[:-3])] = os.path.join(bdir, x)
    refreshed = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            key = tm.norm(it["assetBundleName"])
            if not any(k in key for k in refresh_keys):
                continue
            fp = None
            for fkey, fpath in files_by_key.items():
                if fkey.endswith(key):
                    fp = fpath
                    break
            if not fp:
                continue
            h = hashlib.sha1()
            with open(fp, "rb") as f2:
                for chunk in iter(lambda: f2.read(1 << 20), b""):
                    h.update(chunk)
            sha = "-".join(h.hexdigest().upper()[i:i + 2]
                           for i in range(0, 40, 2))
            size = os.path.getsize(fp)
            if it["fileHash"] != sha or it["sizeCompress"] != size:
                it["fileHash"] = sha
                it["fileHashs"] = [sha]
                it["sizeOriginal"] = size
                it["sizeCompress"] = size
                refreshed += 1
    log("icon entries hash-refreshed: %d" % refreshed)

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    log("rebuilt raw: %d bytes" % len(new_raw))

    env = UnityPy.load(a.manifest)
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
        sys.exit("no ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    log("spliced -> %d bytes" % len(out))
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
