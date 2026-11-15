#!/usr/bin/env python3
"""R14b: apply the map `_N` aliases and the avgpic `hasCodes` fix to ResConfigLocal.

Inputs (fixed local paths, no user-supplied file arguments):
  tools/_mapn_alias_r14.json   76 bundles aliased by tools/add_map_n_alias.py
  tools/_mapn_alias_r14b.json  3 multi-texture bundles (re-run after verify fix)
  tools/_mapn_alias_r14c.json  asset_mapchapter0 (two `_Y` pairs)

For each aliased record:
  * refresh the bundle entry fileHash / sizeOriginal / sizeCompress from disk;
  * append one assetAllRes row per added `_N`/`_S` alias path, with a fresh
    unique hashCode (591001+).  The row is accepted only if the bundle
    container really resolves to a Sprite whose m_Name is the `_Y` object.

avgpic fix (round_i4 AVG black portrait):
  * avgpicprefabs_gunnp prefabs hold cross-bundle Sprite PPtrs.  The prefab
    rows had hasCodes=[], so the client never preloaded the character bundle
    and DialoguePicHolder.SetSprite got a null Sprite (logcat 13:10:40.990
    NRE, 0x... CommonController.AsyncLoadPngCreateSprite).  The script maps
    each prefab's external PPtr CAB -> dependency bundle (AssetBundle
    m_Dependencies), then fills hasCodes with the dependency's `/pic/` asset
    hashCodes.  Same mechanism already used by avgpicprefabs_gunfi/gungo.

resVison is bumped to 190220 so the client adopts the new manifest.

The serialized manifest goes to STDOUT:

  python tools/apply_map_n_alias_r14.py > server/data/cdn/ResConfigLocal.new

Idempotent: an already-present path/hashCode is accepted only when it matches.
Usage: ... [--dry-run]
"""
import argparse
import json
import os
import re
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = os.path.join(ROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
MANIFEST = os.path.join(CDN, "ResConfigLocal")
FIX_FILES = [os.path.join(BASE, "_mapn_alias_r14.json"),
             os.path.join(BASE, "_mapn_alias_r14b.json"),
             os.path.join(BASE, "_mapn_alias_r14c.json")]
AVGPIC_BUNDLE = "avgpicprefabs_gunnp"
NEW_RESVISON = 190220
HASHCODE_START = 591001
PATH_PREFIX = "assets/resources/dabao/maps/"

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402
from dump_manifest import load_resdata  # noqa: E402
import apply_asset_manifest_requests_r14 as ap14  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def merge_records():
    by_file = {}
    for fp in FIX_FILES:
        if not os.path.isfile(fp):
            continue
        for r in json.load(open(fp, encoding="utf-8")):
            if r.get("status") == "aliased":
                by_file[r["file"]] = r
    return sorted(by_file.values(), key=lambda r: r["bundle"])


def check_alias_container(env, want_path, tname):
    low = want_path.lower()
    keys = [k for k in env.container.keys() if k.lower() == low]
    if len(keys) != 1:
        raise SystemExit("alias container missing: " + want_path)
    obj = env.container[keys[0]].read()
    if type(obj).__name__ != "Sprite":
        raise SystemExit("alias container is not a Sprite: %s (%s)"
                         % (want_path, type(obj).__name__))
    if getattr(obj, "m_Name", None) != tname:
        raise SystemExit("alias container name %r != %r"
                         % (getattr(obj, "m_Name", None), tname))


# ---------------------------------------------------------------- avgpic
def load_bundle_dependencies(fp):
    """content_name -> dependency content names (AssetBundle.m_Dependencies)."""
    env = UnityPy.load(fp)
    out = {}
    for o in env.objects:
        if o.type.name == "AssetBundle":
            d = o.read()
            out[d.m_Name] = list(d.m_Dependencies)
    del env
    return out


def external_cab_names(fp):
    env = UnityPy.load(fp)
    cabs = []
    for _cab, f in env.file.files.items():
        if hasattr(f, "externals") and f.externals:
            cabs = [getattr(e, "name", "").lower() for e in f.externals]
            break
    del env
    return cabs


def bundle_cab_name(fp):
    env = UnityPy.load(fp)
    name = None
    for cab, f in env.file.files.items():
        if hasattr(f, "objects"):
            name = cab.lower()
            break
    del env
    return name


def avgpic_hascodes(files, bundles, idx, lists):
    key = norm(AVGPIC_BUNDLE)
    if key not in idx:
        raise SystemExit("avgpic: manifest entry not found: " + AVGPIC_BUNDLE)
    _lst, it = idx[key]
    fp = ap14.find_disk_file(bundles, key)
    deps = load_bundle_dependencies(fp)
    if AVGPIC_BUNDLE not in deps:
        raise SystemExit("avgpic: bundle has no m_Dependencies")
    dep_names = deps[AVGPIC_BUNDLE]

    # map dependency content name -> its bundle's internal CAB name
    cab_of = {}
    for dep in dep_names:
        dfp = ap14.find_disk_file(bundles, norm(dep))
        cab_of[bundle_cab_name(dfp)] = dep

    env = UnityPy.load(fp)
    objs = {o.path_id: o for o in env.objects}
    ext = external_cab_names(fp)
    # dependency content name -> pic row hashCodes
    dep_codes = {}
    for dep in dep_names:
        e = idx.get(norm(dep))
        if not e:
            log("avgpic: dependency not in manifest: " + dep)
            continue
        codes = [int(r["hashCode"]) for r in (e[1].get("assetAllRes") or [])
                 if "/pic/" in (r.get("pathKey") or "").lower()]
        dep_codes[dep] = sorted(codes)

    updates = []
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        d = o.read()
        if not hasattr(d, "pic"):
            continue
        go = objs.get(getattr(d.m_GameObject, "m_PathID", 0))
        if go is None:
            continue
        gname = getattr(go.read(), "m_Name", "")
        wanted = set()
        for pp in list(getattr(d, "pic", []) or []):
            fid = pp.m_FileID
            if fid <= 0 or fid - 1 >= len(ext):
                continue
            dep = cab_of.get(ext[fid - 1])
            if dep:
                wanted.add(dep)
        # Image.m_Sprite on the same GameObject
        for oo in env.objects:
            if oo.type.name != "MonoBehaviour":
                continue
            dd = oo.read()
            g = getattr(dd, "m_GameObject", None)
            if g is None or g.m_PathID != getattr(d.m_GameObject, "m_PathID", -1):
                continue
            pp = getattr(dd, "m_Sprite", None)
            fid = getattr(pp, "m_FileID", 0) if pp is not None else 0
            if fid > 0 and fid - 1 < len(ext):
                dep = cab_of.get(ext[fid - 1])
                if dep:
                    wanted.add(dep)
        if not wanted:
            continue
        codes = sorted({c for dep in wanted for c in dep_codes.get(dep, [])})
        if not codes:
            continue
        rows = [r for r in (it.get("assetAllRes") or [])
                if (r.get("pathKey") or "").lower().endswith(
                    "/%s.prefab" % gname.lower())]
        if len(rows) != 1:
            log("avgpic: prefab row for %r: %d hits" % (gname, len(rows)))
            continue
        updates.append((gname, rows[0]["pathKey"], codes, wanted))
    del env
    return it, updates


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", help="write the manifest to this path instead of stdout")
    a = ap.parse_args()

    raw = load_resdata(MANIFEST)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    files = ap14.dir_files()
    bundles = ap14.bundle_index(files)
    idx = ap14.entry_index(lists)
    used_codes = {int(ar.get("hashCode") or 0)
                  for _l, _i, ar in ap14.all_asset_rows(lists)}
    used_paths = {ar["pathKey"].lower()
                  for _l, _i, ar in ap14.all_asset_rows(lists)}

    records = merge_records()
    changed = {}
    added = []
    next_code = HASHCODE_START
    for rec in records:
        key = norm(rec["bundle"])
        if key not in idx:
            raise SystemExit("maps: manifest entry not found: " + rec["bundle"])
        _lst, it = idx[key]
        fp = ap14.find_disk_file(bundles, key)
        h = rec["new_fileHash"].upper()
        size = int(rec["new_size"])
        ap14.verify_disk(fp, h, size)
        it["fileHash"] = h
        it["fileHashs"] = [h]
        it["sizeOriginal"] = size
        it["sizeCompress"] = size
        it["crc"] = 0
        changed[rec["bundle"]] = h
        # map alias path -> _Y object name
        alias_owner = {}
        for al in rec.get("aliases") or []:
            for p in al.get("added") or []:
                alias_owner[p.lower()] = al["texture"]
        if not alias_owner:
            # records written by the first (single-pair) run carry only
            # texture.name + added_paths
            t = (rec.get("texture") or {}).get("name")
            if t:
                alias_owner = {p.lower(): t
                               for p in rec.get("added_paths") or []}
        env = None
        for apath in rec.get("added_paths") or []:
            owner = alias_owner.get(apath.lower())
            if owner is None:
                raise SystemExit("maps: no texture owner for " + apath)
            if apath.lower() in used_paths:
                log("maps: row already present (idempotent): " + apath)
                continue
            while next_code in used_codes:
                next_code += 1
            code = next_code
            next_code += 1
            if env is None:
                env = UnityPy.load(fp)
            check_alias_container(env, apath, owner)
            resname = apath.rsplit("/", 1)[-1]
            it["assetAllRes"].append({
                "pathKey": apath, "resName": resname,
                "abName": it["assetBundleName"], "prefabName": "",
                "hashCode": code, "packing": False, "hasCodes": [],
            })
            used_codes.add(code)
            used_paths.add(apath.lower())
            added.append((it["assetBundleName"], apath, code))
        if env is not None:
            del env
    log("maps: %d bundles, %d rows added" % (len(records), len(added)))

    # ---------------- avgpic hasCodes ----------------
    it, updates = avgpic_hascodes(files, bundles, idx, lists)
    code_owner = {}
    for _l, i2, ar in ap14.all_asset_rows(lists):
        code_owner[int(ar.get("hashCode") or 0)] = (i2["assetBundleName"],
                                                    ar["pathKey"])
    for gname, pk, codes, deps in updates:
        row = None
        for ar in it.get("assetAllRes") or []:
            if ar["pathKey"] == pk:
                row = ar
                break
        if row is None:
            raise SystemExit("avgpic: row vanished: " + pk)
        for c in codes:
            if c not in code_owner:
                raise SystemExit("avgpic: hasCodes target %d missing" % c)
        row["hasCodes"] = codes
        log("avgpic: %s <- %d codes (%s)"
            % (gname, len(codes), ",".join(sorted(deps))))
    log("avgpic: %d prefab rows updated" % len(updates))

    # ---------------- resVison ----------------
    cur = int(sc["resVison"])
    sc["resVison"] = str(max(cur, NEW_RESVISON))
    log("resVison: %s -> %s" % (cur, sc["resVison"]))

    # ---------------- integrity ----------------
    seen = {}
    for lst in ("Base", "Add"):
        for i2 in lists[lst]:
            for ar in i2.get("assetAllRes") or []:
                c = int(ar.get("hashCode") or 0)
                if c in seen:
                    raise SystemExit("hashCode collision after apply: %d" % c)
                seen[c] = ar["pathKey"]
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
        except Exception:
            continue
    if target is None and len(monos) == 1:
        target = monos[0]
    if target is None:
        raise SystemExit("shell has no ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    if a.out:
        with open(a.out, "wb") as f:
            f.write(out)
        log("wrote: %s (%d bytes)" % (a.out, len(out)))
    else:
        sys.stdout.buffer.write(out)
        sys.stdout.buffer.flush()
        log("emitted: %d bytes" % len(out))


if __name__ == "__main__":
    main()
