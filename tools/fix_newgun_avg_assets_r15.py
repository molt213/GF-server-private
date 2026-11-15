#!/usr/bin/env python3
"""R15: repair manifest rows for the new-gun portrait bundles and the AVG
character prefabs that still render blank / silhouette.

Two independent, evidence-backed defects are fixed here.  Neither touches a
`.ab` byte; only `ResConfigLocal` asset rows/hasCodes change.

A) New guns 407..425 (HTI .. Type53)
   Manifest census: every `character_<code>` bundle added for ids 407-425
   exposes only the two prefab rows in the manifest -- the three sprite
   objects that live in the same bundle (`pic_<code>.png`,
   `pic_<code>_D.png`, `pic_<code>_N.jpg`) have no asset row, and the two
   prefab rows carry `hasCodes=[]`.
   The official rows for ids 395..406 (FM24 .. XM556) all have exactly this
   shape: 3 sprite rows + `*_big.prefab hasCodes=[pic, pic_D]` +
   `*_small.prefab hasCodes=[pic_N]`.  Without the rows/hasCodes the client
   cannot preload the sprite when it instantiates `Pics/Guns/<code>/<code>_big`
   -> blank big portrait (round-14 gallery screenshot round1_i6_1).

B) AVG character prefabs NPC-Hopps / NPC-Carter / UMP9Mod
   The prefab's custom AVG component stores its pictures in an external PPtr
   array (`pic` -> Sprite in a `character_*` dependency bundle).  The prefab
   rows have `hasCodes=[]`, so the dependency sprites are never preloaded and
   `AVGPicController.UpdatePic` dereferences null (round-14 logcat
   NullReferenceException at UpdatePic <- InstantiatePicController).  The
   same class of defect was fixed for avgpicprefabs_gunfi/gungo in round 14
   (`docs/asset_manifest_requests_avg.json`); this tool applies it to the
   character bundles used by the 溯源回归 / 虚粒子对 story points.

Evidence for the row shape / hasCodes mechanism:
  * manifest census in this repo (official 395..406 rows vs private 407..425)
  * docs/ASSET_DIFF.md section 5 (hasCodes = cross-bundle preload codes)
  * tools/fix_guns_hascodes.py docstring (same mechanism, Teal/Beluga)

Usage:
  python tools/fix_newgun_avg_assets_r15.py --dry-run
  python tools/fix_newgun_avg_assets_r15.py > server/data/cdn/ResConfigLocal.r15new
The serialized manifest goes to STDOUT (diagnostics to STDERR), same contract
as trim_manifest.py / apply_asset_manifest_requests_r14.py.  The input
manifest is never modified in place; the caller verifies the emitted file
and then replaces ResConfigLocal.
"""
import argparse
import json
import os
import re
import sys
import zipfile

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = os.path.join(ROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
MANIFEST = os.path.join(CDN, "ResConfigLocal")
STC_ZIP = os.path.join(CDN, "stc_package.zip")
COLUMNS = os.path.join(ROOT, "server", "data", "stc", "_5005_columns.json")

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402
import stc_table_extract as ste  # noqa: E402
from dump_manifest import load_resdata  # noqa: E402

AVG_BUNDLES = ("avgpicprefabs_npcho", "avgpicprefabs_npcca",
               "avgpicprefabs_gunum")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def dir_files():
    out = {}
    with os.scandir(BUNDLES) as it:
        for entry in it:
            if entry.is_file():
                out[entry.name] = entry.path
    return out


def find_disk_file(files, content_key):
    hits = [p for fn, p in files.items()
            if fn.endswith(".ab") and tm.norm(fn[:-3]).endswith(content_key)]
    if len(hits) != 1:
        raise SystemExit("bundle %r: %d disk hits" % (content_key, len(hits)))
    return hits[0]


def new_gun_targets(lists, files):
    """[(bundle_entry, code, dir, bundle_path)] for 5005 ids 407..425."""
    idx = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            idx[tm.norm(it.get("assetBundleName") or "")] = (lst, it)
    z = zipfile.ZipFile(STC_ZIP)
    table = ste.parse_stc(z, "5005.stc")
    cols = json.load(open(COLUMNS, encoding="utf-8"))
    ci = {c: i for i, c in enumerate(cols)}
    out = []
    for row in table["rows"]:
        gid = row[ci["id"]]
        if not (407 <= gid <= 425):
            continue
        code = row[ci["code"]]
        key = "character_" + re.sub(r"[^a-z0-9]", "", code.lower())
        nk = tm.norm(key)
        if nk not in idx:
            log("newgun: %d %s -> no manifest bundle %s (skip)" % (gid, code, key))
            continue
        lst, it = idx[nk]
        if lst != "Add":
            log("newgun: %d %s in %s layer (skip)" % (gid, code, lst))
            continue
        rows = it.get("assetAllRes") or []
        pics = [r for r in rows if "/Pic/" in (r.get("pathKey") or "")]
        prefs = [r for r in rows if (r.get("resName") or "").endswith(".prefab")]
        if pics:
            log("newgun: %s already has %d pic rows (skip)" % (key, len(pics)))
            continue
        if not prefs:
            raise SystemExit("newgun: %s has no prefab rows" % key)
        seg = re.search(r"Pics/Guns/([^/]+)/", prefs[0]["pathKey"])
        if not seg:
            raise SystemExit("newgun: cannot derive dir from " + prefs[0]["pathKey"])
        out.append((it, code, seg.group(1), find_disk_file(files, nk)))
    return out


def sprite_container(env, name, ext):
    """(container_path, object_name) for the Sprite `name` with that ext."""
    want = (name + ext).lower()
    hits = []
    for k, v in env.container.items():
        if not k.lower().endswith("/" + want):
            continue
        o = v.read()
        if type(o).__name__ == "Sprite":
            hits.append((k, o))
    if len(hits) != 1:
        raise SystemExit("sprite container %s%s: %d sprites" % (name, ext, len(hits)))
    path, o = hits[0]
    if o.m_Name != name:
        raise SystemExit("container %s holds Sprite %r, want %r"
                         % (path, o.m_Name, name))
    return path, o.m_Name


def add_new_gun_rows(targets, used_codes, used_paths, next_code):
    added = 0
    for it, code, gun_dir, path in targets:
        env = UnityPy.load(path)
        specs = ["pic_%s" % code, "pic_%s_D" % code, "pic_%s_N" % code]
        exts = [".png", ".png", ".jpg"]
        codes = {}
        for sprite, ext in zip(specs, exts):
            _cpath, oname = sprite_container(env, sprite, ext)
            pk = "Assets/Characters/%s/Pic/%s%s" % (gun_dir, oname, ext)
            if pk.lower() in used_paths:
                have = next(r for r in (it.get("assetAllRes") or [])
                            if r["pathKey"].lower() == pk.lower())
                codes[sprite] = int(have["hashCode"])
                continue
            if next_code in used_codes:
                raise SystemExit("hashCode collision %d" % next_code)
            it.setdefault("assetAllRes", []).append({
                "pathKey": pk,
                "resName": oname + ext,
                "abName": it["assetBundleName"],
                "prefabName": "",
                "hashCode": next_code,
                "packing": False,
                "hasCodes": [],
            })
            used_codes.add(next_code)
            used_paths.add(pk.lower())
            codes[sprite] = next_code
            next_code += 1
            added += 1
        base = codes["pic_%s" % code]
        dmg = codes["pic_%s_D" % code]
        nrm = codes["pic_%s_N" % code]
        for row in it["assetAllRes"]:
            rn = (row.get("resName") or "").lower()
            if rn.endswith("_big.prefab"):
                row["hasCodes"] = [base, dmg]
            elif rn.endswith("_small.prefab"):
                row["hasCodes"] = [nrm]
        log("newgun: %s dir=%s rows+3 big=%s small=%s"
            % (it["assetBundleName"], gun_dir, [base, dmg], [nrm]))
        del env
    return added, next_code


def _dep_maps(deps, files):
    """dep bundle name -> {path_id: (type, name)} loaded from android3060."""
    out = {}
    for dep in deps:
        key = tm.norm(dep)
        try:
            p = find_disk_file(files, key)
        except SystemExit:
            out[dep] = None
            continue
        m = {}
        env = UnityPy.load(p)
        for o in env.objects:
            try:
                oo = o.read()
                m[o.path_id] = (type(oo).__name__, getattr(oo, "m_Name", ""))
            except Exception:  # noqa: BLE001
                continue
        del env
        out[dep] = m
    return out


def sprite_row_lookup(lists):
    """sprite name (lower) -> [(bundle_norm, asset_row)] over the whole manifest."""
    out = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            bn = tm.norm(it.get("assetBundleName") or "")
            for r in it.get("assetAllRes") or []:
                stem = os.path.splitext(r.get("resName") or "")[0].lower()
                if stem:
                    out.setdefault(stem, []).append((bn, r))
    return out


def avg_hascodes(entry, bundle_path, files, row_lookup):
    """Resolve each prefab's pic PPtrs to manifest hashCodes, per prefab."""
    env = UnityPy.load(bundle_path)
    deps = None
    go_names = {}
    mbs = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            deps = list(o.read().m_Dependencies)
        elif o.type.name == "GameObject":
            try:
                go_names[o.path_id] = o.read().m_Name
            except Exception:  # noqa: BLE001
                pass
        elif o.type.name == "MonoBehaviour":
            td = o.read_typetree()
            if isinstance(td, dict) and td.get("pic"):
                mbs.append(td)
    if deps is None:
        raise SystemExit("no AssetBundle object in " + bundle_path)
    dep_maps = _dep_maps(deps, files)
    by_prefab = {}  # GameObject name -> [codes]
    for td in mbs:
        gid = (td.get("m_GameObject") or {}).get("m_PathID")
        gname = go_names.get(gid)
        if not gname:
            raise SystemExit("MB without GameObject name in " + bundle_path)
        codes = by_prefab.setdefault(gname, [])
        for pp in td["pic"]:
            pid = pp["m_PathID"]
            fid = pp["m_FileID"]
            hit = None
            if fid:
                dep = deps[fid - 1]
                m = dep_maps.get(dep) or {}
                if pid in m and m[pid][0] == "Sprite":
                    hit = (m[pid][1], dep)
            if hit is None:
                for dep, m in dep_maps.items():
                    if m and pid in m and m[pid][0] == "Sprite":
                        hit = (m[pid][1], dep)
                        break
            if hit is None:
                raise SystemExit("unresolved pic PPtr %d (fileID %d) in %s"
                                 % (pid, fid, bundle_path))
            name, dep = hit
            hits = row_lookup.get(name.lower()) or []
            in_dep = [(bn, r) for bn, r in hits if bn == tm.norm(dep)]
            pick = in_dep or hits
            if len(pick) != 1:
                raise SystemExit("sprite %r (dep %s) in %s: %d manifest rows"
                                 % (name, dep, entry["assetBundleName"], len(pick)))
            c = int(pick[0][1]["hashCode"])
            if c not in codes:
                codes.append(c)
    rows = entry.get("assetAllRes") or []
    out = []
    for r in rows:
        if not (r.get("resName") or "").endswith(".prefab"):
            continue
        stem = os.path.splitext(r["resName"])[0]
        if stem not in by_prefab:
            raise SystemExit("prefab %r has no pic MB in %s"
                             % (stem, entry["assetBundleName"]))
        out.append((r, by_prefab[stem]))
    return out


def add_avg_hascodes(lists, files):
    idx = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            idx[tm.norm(it.get("assetBundleName") or "")] = (lst, it)
    changed = 0
    row_lookup = sprite_row_lookup(lists)
    for name in AVG_BUNDLES:
        key = tm.norm(name)
        if key not in idx:
            raise SystemExit("avg: manifest entry missing: " + name)
        _lst, it = idx[key]
        path = find_disk_file(files, key)
        pairs = avg_hascodes(it, path, files, row_lookup)
        for row, codes in pairs:
            if row.get("hasCodes"):
                log("avg: %s %s already hasCodes=%s (skip)"
                    % (name, row.get("resName"), row["hasCodes"]))
                continue
            row["hasCodes"] = list(codes)
            changed += 1
        log("avg: %s prefabs=%d %s"
            % (name, len(pairs),
               [(r.get("resName"), len(c)) for r, c in pairs]))
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-newguns", action="store_true")
    ap.add_argument("--no-avg", action="store_true")
    a = ap.parse_args()

    raw = load_resdata(MANIFEST)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    files = dir_files()

    used_codes = set()
    used_paths = set()
    max_code = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                c = int(r.get("hashCode") or 0)
                used_codes.add(c)
                used_paths.add(r["pathKey"].lower())
                max_code = max(max_code, c)
    next_code = max_code + 1

    added = 0
    if not a.no_newguns:
        targets = new_gun_targets(lists, files)
        log("newgun: %d bundles to fix" % len(targets))
        added, next_code = add_new_gun_rows(targets, used_codes,
                                           used_paths, next_code)

    avg_changed = 0
    if not a.no_avg:
        avg_changed = add_avg_hascodes(lists, files)

    cur_v = int(sc["resVison"])
    sc["resVison"] = str(cur_v + 1)
    log("resVison: %s -> %s" % (cur_v, sc["resVison"]))

    codes = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                c = int(r.get("hashCode") or 0)
                if c in codes:
                    raise SystemExit("hashCode collision after fix: %d" % c)
                codes[c] = r["pathKey"]
    log("summary: newgun_rows=+%d avg_hascodes=%d total_codes=%d"
        % (added, avg_changed, len(codes)))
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
        raise SystemExit("shell has no ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    log("emitted: %d bytes" % len(out))


if __name__ == "__main__":
    main()
