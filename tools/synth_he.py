"""M16: synthesize the missing *_HE (harmonised-art) bundles.

Why: the live manifest declares ~375 `_he` bundles (a parallel, censored art
set).  Our trim pipeline drops every entry whose file is missing locally, so
~290 of them never reach the client.  The client asks for `<gun>_<skin>_big_HE`
when the art has a harmonised variant; when the lookup fails the detail screen
keeps whatever texture was already in the image slot (the user sees another
doll's illustration until the skin is re-selected).

What this tool does (read-only on the source bundles, writes only new files):

  1. read the ORIGINAL manifest (ResConfigLocal.full.bak) for its `_he` entries
  2. for each one we have no file for, find the matching normal bundle
     (`character_9a91_8304_he` <- `character_9a91_8304_nom`)
  3. copy that bundle and make it look like a real HE bundle:
       - GameObject  9A91_8304_big        -> 9A91_8304_big_HE
       - AssetBundle m_Name               -> character_9a91_8304_he
       - container paths                  -> lowercase(pathKey) of the HE entry
         (`assets/characters/9a91_8304/pic_he/pic_9a91_8304.png`,
          `assets/resources/dabao/pics/guns/9a91_8304/9a91_8304_big_he.prefab`)
       - internal CAB node name           -> fresh id
         (Unity refuses to load two bundles with the same internal files:
          "can't be loaded because another AssetBundle with the same files is
          already loaded" - observed on device when the CAB name was kept)
  4. write `<hashString from the original entry><he bundle name>.ab` into the
     served dir, so a plain trim_manifest rerun restores the manifest entries

  python tools/synth_he.py [--only character_9a91_he,...] [--dry] [--limit N]

The textures inside stay the uncensored ones (the CDN is dead and the PC
install only ships 62 HE bundles), which is the intended fallback: the client
gets a correct doll instead of a stale one.
"""
import argparse
import hashlib
import os
import pathlib
import re
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
CDN = os.path.join(os.path.dirname(BASE), "server", "data", "cdn")
ANDROID = pathlib.Path(CDN, "android3060").resolve()
ORIG = os.path.join(CDN, "ResConfigLocal.full.bak")
CUR = os.path.join(CDN, "ResConfigLocal.fulltrimmed.bak")

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

# bundle names come from the manifest (external data): allow only this shape.
# Spaces are legal in official names (`character_m4 sopmod ii_4507_he`): the
# client %20-encodes them and the server unquotes (serve_android_file), so they
# must pass here; `/` `\` and `..` stay rejected, and write_bundle() re-checks
# the resolved parent.
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\- ]{1,120}$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def parse_manifest(path):
    env = UnityPy.load(path)
    raw = None
    for o in env.objects:
        if o.type.name == "MonoBehaviour":
            raw = o.get_raw_data()
            break
    if raw is None:
        raise SystemExit("no ResData MonoBehaviour in " + path)
    return tm.parse(raw)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def bundle_entries(parsed):
    head, sc, lists, enc, tail = parsed
    out = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            out[it["assetBundleName"]] = it
    return out


def local_files():
    """norm(bundle name without .ab) -> path"""
    out = {}
    for fn in os.listdir(ANDROID):
        if not fn.endswith(".ab"):
            continue
        p = os.path.join(ANDROID, fn)
        if not os.path.isfile(p):
            continue
        out[norm(fn[:-3])] = p
    return out


def write_bundle(data, name):
    """Write `data` to ANDROID/<name>; the name shape is checked here."""
    if not SAFE_NAME.fullmatch(name):
        raise ValueError("unsafe output name: %r" % name)
    target = (ANDROID / name).resolve()
    if target.parent != ANDROID:
        raise ValueError("refusing to write outside the served dir: %r" % target)
    target.write_bytes(data)
    return target


def he_path_of(low_path):
    """normal container path -> the HE path the manifest declares for it."""
    p = low_path
    p = p.replace("/pic/", "/pic_he/")
    if p.endswith(".prefab"):
        p = p[:-len(".prefab")] + "_he.prefab"
    return p


def rename_in_bundle(src_path, bundle_name, renames, out_name, want_paths):
    """renames: {source GameObject name: target name}.

    Returns (missing GameObjects, container paths produced).
    """
    env = UnityPy.load(src_path)

    # fresh internal CAB name: Unity keys loaded archives by it, and a copy of
    # the normal bundle must not collide with it.  The name is just an opaque
    # id (Unity's own are CAB-<32 hex>), so a hash prefix is enough - no
    # integrity role here.
    cab = "CAB-" + hashlib.sha256(out_name.encode("utf-8")).hexdigest()[:32]
    old_cab = None
    for node in env.file.files:
        if not node.endswith(".resS"):
            old_cab = node
            break
    if old_cab is None:
        raise ValueError("no CAB node found in %s" % src_path)

    done = set()
    got_paths = []
    fixed_streams = 0
    added_paths = 0
    # pre-pass: object name -> path id, so container entries can be added for
    # pic paths the source bundle never listed (see below)
    pid_by_name = {}
    for o in env.objects:
        if o.type.name in ("Texture2D", "Sprite"):
            tt = o.read_typetree()
            pid_by_name.setdefault((tt.get("m_Name") or "").lower(), o.path_id)

    for o in env.objects:
        if o.type.name == "GameObject":
            try:
                d = o.read()
            except Exception:
                continue
            nm = getattr(d, "m_Name", "")
            if nm in renames:
                d.m_Name = renames[nm]
                d.save()
                done.add(nm)
        elif o.type.name == "Texture2D":
            # the texture payload lives in the .resS node and is addressed by
            # the archive name recorded at build time - renaming the CAB
            # without rewriting this makes every texture load fail at runtime
            # ("Could not open file archive:/CAB-<old>...resS for read").
            tt = o.read_typetree()
            sd = tt.get("m_StreamData") or {}
            p = sd.get("path") or ""
            if old_cab in p:
                sd["path"] = p.replace(old_cab, cab)
                o.save_typetree(tt)
                fixed_streams += 1
        elif o.type.name == "AssetBundle":
            tt = o.read_typetree()
            tt["m_Name"] = bundle_name
            cont = tt.get("m_Container", [])
            for i, e in enumerate(cont):
                if isinstance(e, (list, tuple)):
                    path = e[0]
                else:
                    path = e["first"]
                new = he_path_of(path.lower())
                got_paths.append(new)
                if isinstance(e, tuple):
                    cont[i] = (new, e[1])
                elif isinstance(e, list):
                    e[0] = new
                else:
                    e["first"] = new
            # some HE entries name pic paths the normal bundle never listed in
            # its container (its textures are there, just not addressable by
            # path).  Add the entry so the client's Pic_HE lookup succeeds.
            for want in sorted(set(want_paths) - set(got_paths)):
                stem = want.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
                pid = pid_by_name.get(stem)
                if pid is None:
                    continue
                cont.append([want, {"preloadIndex": 0, "preloadSize": 0,
                                    "asset": {"m_FileID": 0, "m_PathID": pid}}])
                got_paths.append(want)
                added_paths += 1
            o.save_typetree(tt)

    files = env.file.files
    renamed = {}
    for node, f in files.items():
        new_node = cab + ".resS" if node.endswith(".resS") else cab
        renamed[new_node] = f
    files.clear()
    files.update(renamed)

    missing = [s for s in renames if s not in done]
    lack = sorted(set(want_paths) - set(got_paths))
    data = env.file.save(packer="lz4")
    write_bundle(data, out_name)
    return missing, lack, fixed_streams, added_paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated HE bundle names")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="re-synthesize even if the entry is already in the manifest")
    ap.add_argument("--limit", type=int, default=0, help="stop after N written")
    a = ap.parse_args()

    orig = bundle_entries(parse_manifest(ORIG))
    cur = bundle_entries(parse_manifest(CUR))
    files = local_files()
    cur_keys = {norm(n) for n in cur}

    todo = []
    for name, it in sorted(orig.items()):
        if not name.endswith("_he"):
            continue
        if not a.force and norm(name) in cur_keys:
            continue
        if a.only and name not in {x.strip() for x in a.only.split(",")}:
            continue
        todo.append((name, it))
    log("HE bundles missing from the current manifest: %d" % len(todo))

    made = skipped = 0
    for name, it in todo:
        base = name[:-3]                      # strip "_he"
        normal = None
        for cand in (base + "_nom", base):
            if cand in cur:
                normal = cand
                break
        if normal is None:
            log("  %-40s no normal bundle in manifest -> skip" % name)
            skipped += 1
            continue
        nkey = norm(normal)
        src = files.get(nkey)
        if src is None:
            hits = [p for k, p in files.items() if k.endswith(nkey)]
            src = hits[0] if len(hits) == 1 else None
        if src is None:
            log("  %-40s normal file not on disk -> skip" % name)
            skipped += 1
            continue

        renames = {}
        for asset in it["assetAllRes"]:
            res = asset["resName"]
            if not res.endswith(".prefab"):
                continue
            target = res[:-7]
            if target.endswith("_HE"):
                source = target[:-3]
            else:
                continue
            renames[source] = target
        # pic-only HE entries (no prefab, e.g. character_rmb93_1705_he) still
        # need the bundle: the client asks for the Pic_HE texture paths.

        want_paths = [a_["pathKey"].lower() for a_ in it["assetAllRes"]]
        out_name = "%s%s.ab" % (it["hashString"], name)
        if a.dry:
            log("  DRY %-40s <- %s  renames=%s" % (name, os.path.basename(src), renames))
            made += 1
            continue
        try:
            missing, lack, fixed, added = rename_in_bundle(
                src, name, renames, out_name, want_paths)
        except ValueError as exc:
            log("  %-40s %s" % (name, exc))
            skipped += 1
            continue
        note = ""
        if missing:
            note += "  MISSING OBJ %s" % missing
        if lack:
            note += "  MISSING PATH %s" % lack
        if not fixed:
            note += "  NO STREAM PATH FIXED"
        if added:
            note += "  +%d paths" % added
        log("  %-40s <- %-34s %d bytes%s"
            % (name, os.path.basename(src)[-34:],
               (ANDROID / out_name).stat().st_size, note))
        made += 1
        if a.limit and made >= a.limit:
            log("limit %d reached" % a.limit)
            break
    log("synthesized %d, skipped %d" % (made, skipped))


if __name__ == "__main__":
    main()
