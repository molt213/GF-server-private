#!/usr/bin/env python3
"""R14b: add the `_N` (day) container alias to map bundles that already have
a Sprite but were skipped by tools/fix_map_sprites.py.

Background (device evidence, round 14):
  * round_i3 logcat: `不存在 "Maps/OPS62_S" 资源` / `不存在 "Maps/OPS62_N" 资源`
    while `assetmapops62.ab` only carries `OPS62_Y`.
  * tools/fix_map_sprites.py rebuilt the Sprite for the 60 bundles that had
    only a Texture2D and appended an `_N` container alias.  The other 80
    bundles already had a Sprite, were reported `skip-has-sprite`, and never
    received the `_N` alias -- so day battles still miss the map art.
  * PC `StreamingAssets/Res/Pc` has the same object graph (no `_N` texture),
    so the only source is the in-bundle `_Y` object (PLAN_9 section 8).

What this tool does per bundle (one bundle in memory at a time):
  1. reads the AssetBundle container + the single `_Y` Texture2D/Sprite pair;
  2. appends `..._n.png` container rows that point at the SAME texture/sprite
     objects (no new serialized objects, no PPtr changes);
  3. optionally appends `..._s.png` for bundles named on the command line
     (`--with-s`): those maps are requested as `_S` by the client even though
     no `_S` art exists anywhere, and the client has no `_Y` fallback for the
     background (round_i3 black screen);
  4. saves with the same lz4 packer, reloads the produced bytes and verifies
     the four container rows / object types / texture payload hash / platform;
  5. writes `<file>.pre_mapn_r14.bak` once, then atomically replaces the file.

The manifest is NOT touched here: the emitted JSON records are consumed by
tools/apply_map_n_alias_r14.py.

Usage:
  python tools/add_map_n_alias.py --all [--dry-run]
  python tools/add_map_n_alias.py --only ops62,ops20
  python tools/add_map_n_alias.py --all --with-s ops62
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile

BASE = os.path.dirname(os.path.abspath(__file__))
GFROOT = os.path.dirname(BASE)
BUNDLES = os.path.join(GFROOT, "server", "data", "cdn", "android3060")
BACKUP_SUFFIX = ".pre_mapn_r14.bak"
ANDROID = 13

sys.path.insert(0, BASE)
import fix_map_sprites as fm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def write_atomic(path, data):
    parent = os.path.dirname(path)
    with tempfile.NamedTemporaryFile(dir=parent, prefix=".r14b_",
                                     delete=False) as fh:
        fh.write(data)
        tmp = fh.name
    os.replace(tmp, path)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def texture_payload_bytes(sf, tid, tdict):
    """Raw texture payload hash (inline bytes or the .resS cab)."""
    stream = tdict.get("m_StreamData") or {}
    path = stream.get("path") or ""
    if not path:
        return "inline", sha256_bytes(sf.objects[tid].get_raw_data())
    cab = path.rsplit("/", 1)[-1]
    f = sf.parent.files[cab]
    return "resS:" + cab, sha256_bytes(bytes(f.bytes))


def alias_one(path, add_s=False, dry_run=False, backup_suffix=BACKUP_SUFFIX):
    with open(path, "rb") as f:
        original = f.read()
    env, sf, ab_reader, ab, textures, sprites = fm.read_bundle(
        original, os.path.basename(path))
    content = ab["m_Name"]
    rec = {"file": os.path.basename(path), "bundle": content}

    pairs = []
    for tid, tdict in textures:
        tname = tdict["m_Name"]
        if not tname.endswith("_Y"):
            continue
        smatch = [(sid, sd) for sid, sd in sprites if sd["m_Name"] == tname]
        if len(smatch) != 1:
            rec.update(status="skip-bad-pptr", texture=tname,
                       sprite_matches=len(smatch))
            return rec
        spid, sdict = smatch[0]
        sp_tex = (sdict.get("m_RD") or {}).get("texture") or {}
        if sp_tex.get("m_FileID") != 0 or sp_tex.get("m_PathID") != tid:
            rec.update(status="skip-bad-pptr", texture=tname)
            return rec
        pairs.append((tid, tdict, spid, sdict))
    if not pairs:
        rec.update(status="skip-shape", textures=len(textures),
                   sprites=len(sprites))
        return rec

    orig = ab["m_Container"]
    paths = [p for p, _v in orig]
    new_cont = [[p, dict(v)] for p, v in orig]
    added = []
    aliases = []
    for tid, tdict, spid, sdict in pairs:
        tname = tdict["m_Name"]
        base = "assets/resources/dabao/maps/%s" % tname[:-2].lower()
        y_path = base + "_y.png"
        if y_path not in paths:
            raise RuntimeError("%s: container has no %s: %r" % (
                content, y_path, paths))
        tags = []
        if base + "_n.png" not in paths:
            tags.append("N")
        if add_s and len(pairs) == 1 and base + "_s.png" not in paths:
            tags.append("S")
        for tag in tags:
            ap = base + "_%s.png" % tag.lower()
            new_cont.append([ap, {"preloadIndex": 0, "preloadSize": 2,
                                  "asset": {"m_FileID": 0, "m_PathID": tid}}])
            new_cont.append([ap, {"preloadIndex": 0, "preloadSize": 2,
                                  "asset": {"m_FileID": 0, "m_PathID": spid}}])
            added.append(ap)
        aliases.append({"texture": tname, "texture_pid": tid,
                        "sprite_pid": spid, "base": base,
                        "added": [base + "_%s.png" % t.lower()
                                  for t in tags]})
    if not added:
        rec.update(status="skip-has-alias",
                   textures=[a["texture"] for a in aliases])
        return rec
    ab["m_Container"] = new_cont
    ab_reader.save_typetree(ab, nodes=ab_reader.serialized_type.node)
    payloads = dict((tid, texture_payload_bytes(sf, tid, tdict))
                    for tid, tdict, _s, _d in pairs)
    out = env.file.save(packer="lz4")

    # --- verify from the produced bytes
    env2, sf2, _abr2, ab2, tex2, spr2 = fm.read_bundle(
        out, content + " [out]")
    p2 = {(p, a) for p, i, s, a in fm.container_paths(ab2)}
    for a in aliases:
        for ap in a["added"]:
            for pid in (a["texture_pid"], a["sprite_pid"]):
                if (ap, pid) not in p2:
                    raise RuntimeError("%s: missing container row %s/%s"
                                       % (content, ap, pid))
    texmap = dict((d["m_Name"], (pid, d)) for pid, d in tex2)
    sprmap = dict((d["m_Name"], (pid, d)) for pid, d in spr2)
    for tid, tdict, spid, sdict in pairs:
        tname = tdict["m_Name"]
        if tname not in texmap or tname not in sprmap:
            raise RuntimeError("%s: output lost %s" % (content, tname))
        tid2, td2 = texmap[tname]
        spid2, sd2 = sprmap[tname]
        if (tid2, spid2) != (tid, spid):
            raise RuntimeError("%s: path_ids changed for %s"
                               % (content, tname))
        pp = (sd2.get("m_RD") or {}).get("texture") or {}
        if pp.get("m_FileID") != 0 or pp.get("m_PathID") != tid2:
            raise RuntimeError("%s: sprite PPtr broken for %s"
                               % (content, tname))
        if texture_payload_bytes(sf2, tid2, td2) != payloads[tid]:
            raise RuntimeError("%s: texture payload changed for %s"
                               % (content, tname))
    plats = set()
    for _cab, f in env2.file.files.items():
        if hasattr(f, "_m_target_platform"):
            plats.add(f._m_target_platform)
    if plats != {ANDROID}:
        raise RuntimeError("%s: output platforms %r" % (content, plats))

    first = pairs[0]
    rec.update(status="aliased", old_size=len(original),
               new_size=len(out),
               texture={"name": first[1]["m_Name"], "pid": first[0],
                        "w": first[1]["m_Width"], "h": first[1]["m_Height"]},
               sprite={"name": first[1]["m_Name"], "pid": first[2]},
               aliases=aliases,
               added_paths=added,
               verified=True,
               backup=os.path.basename(path) + BACKUP_SUFFIX)
    if not dry_run:
        bak = path + backup_suffix
        if not os.path.exists(bak):
            write_atomic(bak, original)
        write_atomic(path, out)
        rec["new_fileHash"] = fm.manifest_tm().sha1_dashed(path)
        rec["written"] = True
    else:
        rec["written"] = False
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--with-s", default="",
                    help="comma-separated bundle/content substrings that also "
                         "get an _S alias (no official _S art exists)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not a.all and not a.only:
        ap.error("need --all or --only")
    paths = fm.map_bundles(a.only)
    only_keys = [norm(x) for x in (a.only or "").split(",") if x.strip()]
    s_keys = [norm(x) for x in a.with_s.split(",") if x.strip()]

    def want_s(p):
        k = norm(os.path.basename(p))
        if s_keys:
            return any(x in k for x in s_keys)
        return any(x in k for x in only_keys) and bool(only_keys)

    records = []
    for i, p in enumerate(paths, 1):
        try:
            rec = alias_one(p, add_s=want_s(p), dry_run=a.dry_run)
        except Exception as e:
            rec = {"file": os.path.basename(p), "status": "error",
                   "error": repr(e)}
            log("ERROR %s: %r" % (os.path.basename(p), e))
        records.append(rec)
        st = rec.get("status")
        if st == "aliased":
            log("[%d/%d] %s ok %d->%d %s"
                % (i, len(paths), rec["bundle"], rec["old_size"],
                   rec["new_size"], rec["added_paths"]))
        elif st != "error":
            log("[%d/%d] %s %s" % (i, len(paths), rec.get("bundle"), st))
    json.dump(records, sys.stdout, ensure_ascii=False, indent=1)
    print()
    log("done: %d aliased, %d skipped, %d errors"
        % (sum(1 for r in records if r.get("status") == "aliased"),
           sum(1 for r in records if r.get("status", "").startswith("skip")),
           sum(1 for r in records if r.get("status") == "error")))
    return 1 if any(r.get("status") == "error" for r in records) else 0


if __name__ == "__main__":
    sys.exit(main())
