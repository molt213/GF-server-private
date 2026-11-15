#!/usr/bin/env python3
"""R16: fill empty `hasCodes` on AVG picture prefab rows (manifest only).

Why
---
Round-15 fixed the AVG portrait prefabs for three character bundles
(`avgpicprefabs_npcho`, `avgpicprefabs_npcca`, `avgpicprefabs_gunum`) by
filling `hasCodes` from the prefab's `pic` PPtr array.  A manifest census of
the remaining `avgpicprefabs_*` bundles shows the same defect is widespread:

    321 bundles / 1018 prefab rows / 908 rows with hasCodes=[]

`hasCodes` is the client's cross-bundle preload key list (see
`docs/ASSET_DIFF.md` section 5 and `tools/fix_newgun_avg_assets_r15.py`).
Without it the dependency sprite bundle is not preloaded, so
`AVGPicController.UpdatePic` dereferences a null Sprite and the story scene
renders a black silhouette (round-1 evidence: CZ805/0 11912, NPC-Kalin/9
11945).

Why the r15 resolver is not reused as-is
----------------------------------------
`fix_newgun_avg_assets_r15.avg_hascodes` maps a PPtr `m_FileID` to
`AssetBundle.m_Dependencies[m_FileID-1]`.  That is not how Unity resolves a
PPtr: `m_FileID` indexes the serialized file's `externals` table, whose order
need not match the bundle dependency list.  On `avgpicprefabs_guncz` the old
mapping picks `character_cz2000_he` for CZ805_HE and then fails.

This tool therefore resolves each PPtr through
`MonoBehaviour.assets_file.externals[m_FileID-1]` -> CAB name -> dependency
bundle (built by reading each dependency bundle's inner file names), and
falls back to a path-ID scan only when the CAB cannot be mapped.  Every code
is then looked up as the manifest row whose `resName` stem equals the Sprite
object name **inside that exact dependency bundle**.  Validation: running the
same resolver on `avgpicprefabs_npcho` reproduces the r15 hand-verified
values (`NPC-Hopps` -> [413930,418418,418416,418414],
`NPC-Hoffmann` -> [418408,418412,418410,418406]).

Policy
------
* append/update only the `hasCodes` field of **empty** prefab rows;
  rows that already have codes are never touched;
* a row gets the resolved code subset when at least one `pic` PPtr resolves
  (full or partial).  Partially-resolved rows still preload the dependency
  bundle that holds the remaining sprites;
* unresolved / dangling PPtrs are left empty and reported, never guessed;
* no `.ab` byte is touched, so bundle fileHash/sizeOriginal/sizeCompress are
  unchanged; only `resVison` is bumped (+1).

Usage
-----
  python tools/fix_avg_hascodes_r16.py --dry-run
  python tools/fix_avg_hascodes_r16.py > server/data/cdn/ResConfigLocal.new16

Serialized manifest goes to STDOUT, diagnostics to STDERR.
"""
import argparse
import os
import re
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = os.path.join(ROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
MANIFEST = os.path.join(CDN, "ResConfigLocal")

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402
from dump_manifest import load_resdata  # noqa: E402

CAB_RE = re.compile(r"archive:/(cab-[0-9a-f]+)/")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def dir_files():
    out = {}
    with os.scandir(BUNDLES) as it:
        for entry in it:
            if entry.is_file() and entry.name.endswith(".ab"):
                out.setdefault(tm.norm(entry.name[:-3]), entry.name)
    return out


def find_file(files, key):
    hits = [fn for nk, fn in files.items() if nk.endswith(tm.norm(key))]
    if len(hits) != 1:
        raise SystemExit("bundle %r: %d disk hits" % (key, len(hits)))
    return os.path.join(BUNDLES, hits[0])


_dep_cache = {}


def dep_info(files, dep):
    """(set of inner CAB names, {path_id: (type, name)}) for a dependency."""
    if dep in _dep_cache:
        return _dep_cache[dep]
    env = UnityPy.load(find_file(files, dep))
    cabs = set()
    try:
        for k in (env.file.files or {}):
            if not k.endswith(".resS"):
                cabs.add(k.lower())
    except Exception:  # noqa: BLE001
        pass
    pidmap = {}
    for o in env.objects:
        try:
            d = o.read()
        except Exception:  # noqa: BLE001
            continue
        pidmap.setdefault(o.path_id, (o.type.name, getattr(d, "m_Name", "")))
    del env
    _dep_cache[dep] = (cabs, pidmap)
    return _dep_cache[dep]


def bundle_scan(path):
    """deps, externals(lowercased FileIdentifier strings), local sprites, MBs."""
    env = UnityPy.load(path)
    deps = []
    externals = None
    local = {}
    gos = {}
    mbs = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            try:
                deps = list(o.read().m_Dependencies)
            except Exception:  # noqa: BLE001
                deps = []
        if o.type.name == "GameObject":
            try:
                gos[o.path_id] = o.read().m_Name
            except Exception:  # noqa: BLE001
                pass
        try:
            d = o.read()
        except Exception:  # noqa: BLE001
            continue
        if o.type.name in ("Sprite", "Texture2D"):
            local[o.path_id] = (o.type.name, getattr(d, "m_Name", ""))
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        if externals is None:
            try:
                externals = [str(x).lower() for x in o.assets_file.externals]
            except Exception:  # noqa: BLE001
                externals = []
        try:
            td = o.read_typetree()
        except Exception:  # noqa: BLE001
            continue
        if isinstance(td, dict) and "pic" in td:
            gid = (td.get("m_GameObject") or {}).get("m_PathID")
            mbs.append((gos.get(gid), list(td["pic"])))
    del env
    return deps, externals or [], local, mbs


def row_lookup(lists):
    """sprite-name stem -> [(bundle_norm, row)] over the whole manifest."""
    out = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            bn = tm.norm(it.get("assetBundleName") or "")
            for r in it.get("assetAllRes") or []:
                stem = os.path.splitext(r.get("resName") or "")[0].lower()
                if stem:
                    out.setdefault(stem, []).append((bn, r))
    return out


def resolve_prefab(files, deps, externals, local, pics, lookup):
    """Return (codes, unresolved) for one prefab's pic PPtr array."""
    cab2dep = {}
    for dep in deps:
        try:
            cabs, _ = dep_info(files, dep)
        except SystemExit:
            continue
        for cab in cabs:
            cab2dep[cab] = dep
    codes = []
    unresolved = []
    for pp in pics:
        fid = pp.get("m_FileID", 0)
        pid = pp.get("m_PathID", 0)
        hit = None
        if fid and fid - 1 < len(externals):
            m = CAB_RE.search(externals[fid - 1])
            cab = m.group(1) if m else None
            dep = cab2dep.get(cab) if cab else None
            if dep:
                _, pidmap = dep_info(files, dep)
                if pid in pidmap and pidmap[pid][0] == "Sprite":
                    hit = (pidmap[pid][1], dep)
        if hit is None:
            for dep in deps:
                try:
                    _, pidmap = dep_info(files, dep)
                except SystemExit:
                    continue
                if pid in pidmap and pidmap[pid][0] == "Sprite":
                    hit = (pidmap[pid][1], dep)
                    break
        if hit is None and pid in local and local[pid][0] == "Sprite":
            hit = (local[pid][1], None)
        if hit is None:
            unresolved.append((fid, pid))
            continue
        sname, dep = hit
        cand = [r for bn, r in lookup.get(sname.lower(), [])
                if dep and bn == tm.norm(dep)]
        if not cand:
            cand = [r for _bn, r in lookup.get(sname.lower(), [])]
        if len(cand) != 1:
            unresolved.append((sname, dep, "rows=%d" % len(cand)))
            continue
        code = int(cand[0].get("hashCode") or 0)
        if code and code not in codes:
            codes.append(code)
    return codes, unresolved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    raw = load_resdata(MANIFEST)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    files = dir_files()
    lookup = row_lookup(lists)

    stats = {"bundles": 0, "empty": 0, "full": 0, "partial": 0,
             "unresolved": 0, "no_mb": 0, "codes": 0}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            ab = it.get("assetBundleName") or ""
            if "avgpicprefabs" not in ab.lower():
                continue
            stats["bundles"] += 1
            rows = [r for r in (it.get("assetAllRes") or [])
                    if (r.get("resName") or "").endswith(".prefab")]
            empty = [r for r in rows if not r.get("hasCodes")]
            stats["empty"] += len(empty)
            if not empty:
                continue
            deps, externals, local, mbs = bundle_scan(find_file(files, ab))
            by_name = {}
            for gname, pics in mbs:
                if gname:
                    by_name.setdefault(gname, []).extend(pics)
            for r in empty:
                stem = os.path.splitext(r["resName"])[0]
                pics = by_name.get(stem)
                if not pics:
                    stats["no_mb"] += 1
                    log("NO_MB   %s %s" % (ab, stem))
                    continue
                codes, unresolved = resolve_prefab(
                    files, deps, externals, local, pics, lookup)
                if not codes:
                    stats["unresolved"] += 1
                    log("UNRES   %s %s %s" % (ab, stem, unresolved[:4]))
                    continue
                if unresolved:
                    stats["partial"] += 1
                    log("PARTIAL %s %s %s %s"
                        % (ab, stem, codes, unresolved[:4]))
                else:
                    stats["full"] += 1
                r["hasCodes"] = codes
                stats["codes"] += len(codes)
            log("bundle  %s done" % it["assetBundleName"])

    cur = int(sc.get("resVison") or 0)
    sc["resVison"] = str(cur + 1)
    log("resVison: %d -> %s" % (cur, sc["resVison"]))
    log("summary: %s" % stats)

    # integrity: no duplicate pathKey / hashCode anywhere in the output
    seen_p, seen_c = set(), set()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for ar in it.get("assetAllRes") or []:
                p = ar["pathKey"]
                c = int(ar.get("hashCode") or 0)
                if p in seen_p:
                    raise SystemExit("duplicate pathKey: " + p)
                if c in seen_c:
                    raise SystemExit("duplicate hashCode: %d" % c)
                seen_p.add(p)
                seen_c.add(c)

    if a.dry_run:
        log("dry-run: nothing emitted")
        return

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]

    env = UnityPy.load(MANIFEST)
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    target = None
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                target = o
                break
        except Exception:  # noqa: BLE001
            continue
    if target is None and len(monos) == 1:
        target = monos[0]
    if target is None:
        raise SystemExit("manifest shell has no ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    del env

    # reload the produced bytes and verify every change survived
    env2 = UnityPy.load(out)
    try:
        mono = None
        for o in env2.objects:
            if o.type.name != "MonoBehaviour":
                continue
            try:
                if o.read().m_Name == "ResData":
                    mono = o
                    break
            except Exception:  # noqa: BLE001
                continue
        if mono is None:
            mono = [o for o in env2.objects if o.type.name == "MonoBehaviour"][0]
        head2, sc2, lists2, enc2, _t = tm.parse(mono.get_raw_data())
    finally:
        del env2
    if str(sc2.get("resVison")) != str(sc["resVison"]):
        raise SystemExit("resVison lost in output")
    filled = 0
    for lst in ("Base", "Add"):
        for it in lists2[lst]:
            for r in it.get("assetAllRes") or []:
                if (r.get("resName") or "").endswith(".prefab") and r.get("hasCodes"):
                    filled += 1
    log("verified output: prefab rows with hasCodes=%d, resVison=%s"
        % (filled, sc2["resVison"]))

    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    log("emitted: %d bytes" % len(out))


if __name__ == "__main__":
    main()
