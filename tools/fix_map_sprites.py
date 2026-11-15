#!/usr/bin/env python3
"""R14: rebuild the missing Sprite objects in the GF map asset bundles.

Background (docs/ASSET_DIFF.md sections 3.2 / 7 / 8.1):
  * 140 `*assetmap*.ab` bundles exist; 80 already carry the official
    two-entry (Texture2D + Sprite) form, 60 carry only a Texture2D.
  * PC `StreamingAssets/Res/Pc` has the same 140 bundles with the SAME
    object graph: it has no extra Sprite and no `_N` texture.  The
    `spritesnospritepacker*` bundles carry no map art either (checked
    separately), so the Sprite can only be synthesized from the `_Y`
    Texture2D already inside each bundle.
  * The client also asks for `<Map>_N.png` (day variant), e.g.
    `Assets/Resources/DaBao/Maps/OPS20_N.png` in crashlog 13409.  No map
    bundle has an `_N` texture, so `_N` is added as a container alias of
    the same `_Y` Texture2D/Sprite (night-art fallback, PLAN_9 section 8).

What this tool does per bundle (strictly one bundle in memory at a time):
  1. compares with the PC original (texture name/size/format, no Sprite);
  2. builds a Sprite from the official OPS1 layout (rect/ppu/uvTransform/
     vertex data/physics shape/renderDataKey);
  3. appends a Sprite SerializedType + object and updates
     AssetBundle.m_PreloadTable / m_Container (`_Y` pair + `_N` pair);
  4. saves the bundle, reloads it from the produced bytes and verifies
     object names, Sprite -> Texture PPtr, texture payload hashes
     (inline bytes and the .resS cab), platform and container;
  5. writes `<file>.pre_fix9.bak` once, then atomically replaces the file.

The manifest is NOT modified.  `request` mode reads the fix records from
stdin and emits the requested `docs/asset_manifest_requests_maps.json`
from them plus the current ResConfigLocal (resName/pathKey/hasCodes/
fileHash/size).  The fileHash is produced by the repository's own
manifest hasher (`trim_manifest.sha1_dashed`) at fix time, because the
client verifier requires that exact game format; no new weak-hash use is
introduced here.

Usage:
  python tools/fix_map_sprites.py fix --all [--dry-run]
  python tools/fix_map_sprites.py fix --only assetmapops20
  python tools/fix_map_sprites.py verify --all
  python tools/fix_map_sprites.py request < tools/_map_fix_r14.json
"""
import argparse
import hashlib
import json
import os
import re
import struct
import sys
import tempfile

import UnityPy
from UnityPy.enums import ClassIDType
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.files.SerializedFile import SerializedType

BASE = os.path.dirname(os.path.abspath(__file__))
GFROOT = os.path.dirname(BASE)
BUNDLES = os.path.join(GFROOT, "server", "data", "cdn", "android3060")
MANIFEST = os.path.join(GFROOT, "server", "data", "cdn", "ResConfigLocal")
PC_DIR = (r"D:\steam\steamapps\common\GIRLS' FRONTLINE"
          r"\GrilsFrontLine_Data\StreamingAssets\Res\Pc")
TEMPLATE_SUFFIX = "assetmapops1.ab"
BACKUP_SUFFIX = ".pre_fix9.bak"
ANDROID = 13
SPRITE_CLASS_ID = 213
NEW_HASHCODE_BASE = 590001  # proposed; manifest owner may reallocate


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def digest16(seed):
    """Deterministic 128-bit key material (non-security identifier)."""
    return hashlib.sha256(seed.encode("utf-8")).digest()[:16]


def manifest_tm():
    sys.path.insert(0, BASE)
    import trim_manifest as tm
    return tm


def write_atomic(path, data):
    """Write bytes next to `path` through a generated temp name, then swap."""
    parent = os.path.dirname(path)
    with tempfile.NamedTemporaryFile(dir=parent, prefix=".r14_",
                                     delete=False) as fh:
        fh.write(data)
        tmp = fh.name
    os.replace(tmp, path)


def map_bundles(only=None):
    hits = sorted(f for f in os.listdir(BUNDLES)
                  if "assetmap" in f.lower() and f.endswith(".ab"))
    hits = [f for f in hits if os.path.basename(f) == f]
    if only:
        keys = [norm(x) for x in only.split(",") if x.strip()]
        hits = [f for f in hits if any(k in norm(f) for k in keys)]
    return [os.path.join(BUNDLES, f) for f in hits]


def find_one(options, needle, kind):
    stem = needle[:-3] if needle.lower().endswith(".ab") else needle
    hits = [f for f in options if f.lower().endswith(stem.lower() + ".ab")]
    if len(hits) != 1:
        raise RuntimeError("%s match for %r: %d hits %r"
                           % (kind, needle, len(hits), hits[:5]))
    return hits[0]


# --------------------------------------------------------------- template
class Template:
    """Official OPS1 Sprite: dict + SerializedType (typetree) to copy."""

    def __init__(self):
        self.env = UnityPy.load(
            os.path.join(BUNDLES,
                         find_one(os.listdir(BUNDLES), TEMPLATE_SUFFIX,
                                  "template")))
        self.sprite = None
        self.stype = None
        self.raw_len = None
        for _cab, sf in self.env.file.files.items():
            if not hasattr(sf, "objects"):
                continue
            for _pid, o in sf.objects.items():
                if o.type.name == "Sprite":
                    self.sprite = o.parse_as_dict()
                    self.raw_len = len(o.get_raw_data())
                    for t in sf.types:
                        if t.class_id == SPRITE_CLASS_ID:
                            self.stype = t
                    break
            if self.sprite:
                break
        if self.sprite is None or self.stype is None:
            raise RuntimeError("template package has no Sprite type/object")


def new_serialized_type(tpl):
    """Copy the official Sprite SerializedType without pickling its node."""
    st = object.__new__(SerializedType)
    st.class_id = SPRITE_CLASS_ID
    st.is_stripped_type = False
    st.script_type_index = -1
    st.script_id = None
    st.old_type_hash = tpl.old_type_hash
    st.node = tpl.node  # read-only for dump_blob
    st.m_ClassName = None
    st.m_NameSpace = None
    st.m_AssemblyName = None
    st.type_dependencies = None
    return st


def build_sprite_dict(tpl_dict, tex_name, tex_pid, width, height, seed):
    import copy
    d = copy.deepcopy(tpl_dict)
    w, h = float(width), float(height)
    # docs/ASSET_DIFF.md 8.1 item 1: 100 for 2048-class maps, 50 for 1024.
    ppu = 100.0 if max(w, h) >= 2048.0 else 50.0
    hx, hy = w / ppu / 2.0, h / ppu / 2.0
    d["m_Name"] = tex_name
    d["m_Rect"] = {"x": 0.0, "y": 0.0, "width": w, "height": h}
    d["m_Offset"] = {"x": 0.0, "y": 0.0}
    d["m_Border"] = {"x": 0.0, "y": 0.0, "z": 0.0, "w": 0.0}
    d["m_PixelsToUnits"] = ppu
    d["m_Pivot"] = {"x": 0.5, "y": 0.5}
    d["m_Extrude"] = 1
    d["m_IsPolygon"] = False
    raw_key = digest16(seed)
    d["m_RenderDataKey"] = [
        {"data[0]": struct.unpack("<4I", raw_key)[0],
         "data[1]": struct.unpack("<4I", raw_key)[1],
         "data[2]": struct.unpack("<4I", raw_key)[2],
         "data[3]": struct.unpack("<4I", raw_key)[3]},
        21300000,
    ]
    d["m_AtlasTags"] = []
    d["m_SpriteAtlas"] = {"m_FileID": 0, "m_PathID": 0}
    rd = d["m_RD"]
    rd["texture"] = {"m_FileID": 0, "m_PathID": tex_pid}
    rd["alphaTexture"] = {"m_FileID": 0, "m_PathID": 0}
    rd["m_Bindpose"] = []
    rd["textureRect"] = {"x": 0.0, "y": 0.0, "width": w, "height": h}
    rd["textureRectOffset"] = {"x": 0.0, "y": 0.0}
    rd["atlasRectOffset"] = {"x": -1.0, "y": -1.0}
    rd["settingsRaw"] = 64
    rd["uvTransform"] = {"x": ppu, "y": w / 2.0, "z": ppu, "w": h / 2.0}
    rd["downscaleMultiplier"] = 1.0
    rd["m_VertexData"]["m_DataSize"] = struct.pack(
        "<12f", -hx, hy, 0.0, hx, -hy, 0.0, hx, hy, 0.0, -hx, -hy, 0.0) \
        + b"\x00" * 32
    d["m_PhysicsShape"] = [[{"x": -hx, "y": hy}, {"x": -hx, "y": -hy},
                            {"x": hx, "y": -hy}, {"x": hx, "y": hy}]]
    d["m_Bones"] = []
    return d, ppu


def stable_path_id(seed, taken):
    pid = struct.unpack("<q", digest16(seed)[:8])[0]
    if pid == 0:
        pid = 1
    while pid in taken:
        pid += 1
    return pid


# --------------------------------------------------------------- read side
def read_bundle(data, label):
    """Return (env, sf, ab_reader, ab_dict, textures[(pid,dict)], sprites)."""
    env = UnityPy.load(data)
    sf = None
    for _cab, f in env.file.files.items():
        if hasattr(f, "objects"):
            if sf is not None:
                raise RuntimeError("%s: more than one SerializedFile" % label)
            sf = f
    if sf is None:
        raise RuntimeError("%s: no SerializedFile" % label)
    ab_reader = ab = None
    textures = []
    sprites = []
    for pid, o in sf.objects.items():
        d = o.parse_as_dict()
        if o.type.name == "AssetBundle":
            ab_reader, ab = o, d
        elif o.type.name == "Texture2D":
            textures.append((pid, d))
        elif o.type.name == "Sprite":
            sprites.append((pid, d))
    return env, sf, ab_reader, ab, textures, sprites


def texture_payload(sf, tid, tdict):
    """Hash of the texture bytes (inline object data or the .resS cab)."""
    stream = tdict.get("m_StreamData") or {}
    path = stream.get("path") or ""
    if not path:
        o = sf.objects[tid]
        return "inline", hashlib.sha256(o.get_raw_data()).hexdigest()
    cab = path.rsplit("/", 1)[-1]
    f = sf.parent.files[cab]
    return "resS:" + cab, hashlib.sha256(bytes(f.bytes)).hexdigest()


def container_paths(ab):
    return [(k, v.get("preloadIndex"), v.get("preloadSize"),
             v.get("asset", {}).get("m_PathID")) for k, v in ab["m_Container"]]


def find_pc(content_name):
    hits = [f for f in os.listdir(PC_DIR)
            if norm(f[:-3]).endswith(norm(content_name))
            and os.path.basename(f) == f and f.endswith(".ab")]
    if len(hits) != 1:
        raise RuntimeError("PC match for %r: %d hits %r"
                           % (content_name, len(hits), hits[:5]))
    return os.path.join(PC_DIR, hits[0])


# --------------------------------------------------------------- fix one
def fix_one(path, tpl, dry_run=False):
    with open(path, "rb") as f:
        original = f.read()
    env, sf, ab_reader, ab, textures, sprites = read_bundle(
        original, os.path.basename(path))
    content = ab["m_Name"]
    rec = {"file": os.path.basename(path), "bundle": content}
    if sprites:
        rec.update(status="skip-has-sprite", sprites=len(sprites))
        return rec
    if len(textures) != 1:
        raise RuntimeError("%s: expected 1 texture, got %d" % (content, len(textures)))
    tid, tdict = textures[0]
    tname = tdict["m_Name"]
    if not tname.endswith("_Y"):
        raise RuntimeError("%s: unexpected texture name %r" % (content, tname))

    # --- PC comparison (docs/ASSET_DIFF.md 7.4: PC has no Sprite either)
    pcp = find_pc(content)
    penv = UnityPy.load(pcp)
    psf = None
    for _cab, f in penv.file.files.items():
        if hasattr(f, "objects"):
            psf = f
            break
    ptex = [(pid, o.parse_as_dict()) for pid, o in psf.objects.items()
            if o.type.name == "Texture2D"]
    pspr = [pid for pid, o in psf.objects.items() if o.type.name == "Sprite"]
    if len(ptex) != 1:
        raise RuntimeError("%s: PC textures %d" % (content, len(ptex)))
    pd = ptex[0][1]
    if (pd["m_Name"], pd["m_Width"], pd["m_Height"], pd["m_TextureFormat"]) != \
            (tname, tdict["m_Width"], tdict["m_Height"], tdict["m_TextureFormat"]):
        raise RuntimeError("%s: PC texture mismatch %r vs %r" % (
            content, (pd["m_Name"], pd["m_Width"], pd["m_Height"],
                      pd["m_TextureFormat"]),
            (tname, tdict["m_Width"], tdict["m_Height"], tdict["m_TextureFormat"])))
    if pspr:
        raise RuntimeError("%s: PC already has Sprite; copy path not implemented"
                           % content)
    rec["pc"] = {"file": os.path.basename(pcp), "has_sprite": False,
                 "texture_match": True}
    del penv

    # --- record pre-fix texture payload + platform/types
    payload_kind, payload_hash = texture_payload(sf, tid, tdict)
    rec["texture"] = {
        "name": tname, "pid": tid, "w": tdict["m_Width"],
        "h": tdict["m_Height"], "fmt": tdict["m_TextureFormat"],
        "complete_image_size": tdict.get("m_CompleteImageSize"),
        "streamed": bool((tdict.get("m_StreamData") or {}).get("path")),
        "payload": payload_kind, "payload_sha256": payload_hash,
    }
    rec["old_size"] = len(original)

    # --- build Sprite, append type + object
    spr, ppu = build_sprite_dict(tpl.sprite, tname, tid,
                                 tdict["m_Width"], tdict["m_Height"],
                                 "render:%s:%s:%d" % (content, tname, tid))
    stype = new_serialized_type(tpl.stype)
    type_id = len(sf.types)
    sf.types.append(stype)
    spid = stable_path_id("sprite:%s:%s" % (content, tname), set(sf.objects))
    robj = ObjectReader(assets_file=sf, reader=sf.reader, path_id=spid,
                        type_id=type_id, serialized_type=stype,
                        class_id=SPRITE_CLASS_ID, type=ClassIDType.Sprite,
                        byte_start=0, byte_size=0, is_destroyed=None,
                        is_stripped=None)
    raw = robj.save_typetree(spr, nodes=stype.node)
    sf.objects[spid] = robj

    # --- AssetBundle: official OPS1 is [texture, sprite]; _N aliases the pair
    y_path = "assets/resources/dabao/maps/%s.png" % tname.lower()
    n_name = tname[:-2] + "_N"
    n_path = "assets/resources/dabao/maps/%s.png" % n_name.lower()
    tex_pptr = {"m_FileID": 0, "m_PathID": tid}
    spr_pptr = {"m_FileID": 0, "m_PathID": spid}
    ab["m_PreloadTable"] = [tex_pptr, spr_pptr]
    ab["m_Container"] = [
        [y_path, {"preloadIndex": 0, "preloadSize": 2, "asset": dict(tex_pptr)}],
        [y_path, {"preloadIndex": 0, "preloadSize": 2, "asset": dict(spr_pptr)}],
        [n_path, {"preloadIndex": 0, "preloadSize": 2, "asset": dict(tex_pptr)}],
        [n_path, {"preloadIndex": 0, "preloadSize": 2, "asset": dict(spr_pptr)}],
    ]
    ab_reader.save_typetree(ab, nodes=ab_reader.serialized_type.node)
    out = env.file.save(packer="lz4")

    # --- verify from the produced bytes
    rec.update(verify_payload(out, content, tname, tid, spid, ppu,
                              payload_kind, payload_hash, raw))
    rec["sprite"] = {"name": tname, "pid": spid, "ppu": ppu,
                     "type_id": type_id, "raw_len": len(raw),
                     "rect": spr["m_Rect"],
                     "uvTransform": spr["m_RD"]["uvTransform"]}
    rec["container"] = [[p, i, s, a] for p, i, s, a in container_paths(ab)]
    rec["preload"] = [tex_pptr, spr_pptr]
    rec["new_size"] = len(out)
    rec["backup"] = os.path.basename(path) + BACKUP_SUFFIX

    if not dry_run:
        bak = path + BACKUP_SUFFIX
        if not os.path.exists(bak):
            write_atomic(bak, original)
        write_atomic(path, out)
        rec["new_fileHash"] = manifest_tm().sha1_dashed(path)
    rec["written"] = not dry_run
    return rec


def verify_payload(data, content, tname, tid, spid, ppu, payload_kind,
                   payload_hash, sprite_raw):
    env, sf, ab_r, ab, textures, sprites = read_bundle(data, content + " [out]")
    out = {"status": "fixed", "verified": True}
    # platform
    plats = set()
    for _cab, f in env.file.files.items():
        if hasattr(f, "_m_target_platform"):
            plats.add(f._m_target_platform)
    if plats != {ANDROID}:
        raise RuntimeError("%s: output platforms %r" % (content, plats))
    # types / objects
    tids = [t.class_id for t in sf.types]
    if SPRITE_CLASS_ID not in tids:
        raise RuntimeError("%s: no Sprite type in output" % content)
    if len(textures) != 1 or len(sprites) != 1:
        raise RuntimeError("%s: output tex/spr %d/%d" % (
            content, len(textures), len(sprites)))
    otid, otd = textures[0]
    ospid, osd = sprites[0]
    if otid != tid or ospid != spid:
        raise RuntimeError("%s: path_id changed %r -> %r" % (
            content, (tid, spid), (otid, ospid)))
    if osd["m_Name"] != tname:
        raise RuntimeError("%s: sprite name %r != %r" % (
            content, osd["m_Name"], tname))
    pp = osd["m_RD"]["texture"]
    if pp["m_FileID"] != 0 or pp["m_PathID"] != tid:
        raise RuntimeError("%s: sprite PPtr %r != (0,%d)" % (
            content, pp, tid))
    rect = osd["m_Rect"]
    if (rect["x"], rect["y"], rect["width"], rect["height"]) != \
            (0.0, 0.0, float(otd["m_Width"]), float(otd["m_Height"])):
        raise RuntimeError("%s: sprite rect %r" % (content, rect))
    if float(osd["m_PixelsToUnits"]) != ppu:
        raise RuntimeError("%s: ppu %r != %r" % (
            content, osd["m_PixelsToUnits"], ppu))
    # sprite raw round-trip (same length as the official form for this name)
    if len(sf.objects[spid].get_raw_data()) != len(sprite_raw):
        raise RuntimeError("%s: sprite raw length drift" % content)
    # texture payload unchanged
    kind, h = texture_payload(sf, otid, otd)
    if (kind, h) != (payload_kind, payload_hash):
        raise RuntimeError("%s: texture payload changed %r -> %r" % (
            content, payload_kind, kind))
    # container / preload
    paths = container_paths(ab)
    y_path = "assets/resources/dabao/maps/%s.png" % tname.lower()
    n_path = "assets/resources/dabao/maps/%s.png" % (tname[:-2] + "_N").lower()
    want = [(y_path, 0, 2, tid), (y_path, 0, 2, spid),
            (n_path, 0, 2, tid), (n_path, 0, 2, spid)]
    if paths != want:
        raise RuntimeError("%s: container %r != %r" % (content, paths, want))
    if [x["m_PathID"] for x in ab["m_PreloadTable"]] != [tid, spid]:
        raise RuntimeError("%s: preload %r" % (content, ab["m_PreloadTable"]))
    if ab["m_Name"] != content:
        raise RuntimeError("%s: bundle name %r" % (content, ab["m_Name"]))
    out["platforms"] = sorted(plats)
    out["sprite_pptr"] = [pp["m_FileID"], pp["m_PathID"]]
    out["container_paths"] = [p for p, _i, _s, _a in paths]
    return out


# --------------------------------------------------------------- verify all
def verify_all():
    rows = []
    counts = {"bundles": 0, "with_sprite": 0, "without_sprite": 0,
              "with_n_alias": 0, "bad_pptr": 0, "not_android": 0,
              "formats": {}, "dims": {}, "streamed": 0,
              "shader_or_material": 0}
    for path in map_bundles():
        with open(path, "rb") as f:
            data = f.read()
        env, sf, ab, abd, textures, sprites = read_bundle(
            data, os.path.basename(path))
        counts["bundles"] += 1
        for tid, td in textures:
            counts["formats"][str(td["m_TextureFormat"])] = \
                counts["formats"].get(str(td["m_TextureFormat"]), 0) + 1
            k = "%dx%d" % (td["m_Width"], td["m_Height"])
            counts["dims"][k] = counts["dims"].get(k, 0) + 1
            if (td.get("m_StreamData") or {}).get("path"):
                counts["streamed"] += 1
        for _pid, o in sf.objects.items():
            if o.type.name in ("Shader", "Material"):
                counts["shader_or_material"] += 1
        if any(f._m_target_platform != ANDROID
               for _c, f in env.file.files.items() if hasattr(f, "_m_target_platform")):
            counts["not_android"] += 1
        n_alias = sum(1 for p, _i, _s, _a in container_paths(abd)
                      if p.endswith("_n.png"))
        tids = [t for t, _d in textures]
        bad_pptr = 0
        for spid, sd in sprites:
            p = sd["m_RD"]["texture"]
            if p["m_FileID"] != 0 or p["m_PathID"] not in tids:
                bad_pptr += 1
        if sprites:
            counts["with_sprite"] += 1
        else:
            counts["without_sprite"] += 1
        if n_alias:
            counts["with_n_alias"] += 1
        counts["bad_pptr"] += bad_pptr
        rows.append({"file": os.path.basename(path),
                     "bundle": abd["m_Name"],
                     "textures": [td["m_Name"] for _t, td in textures],
                     "sprites": [sd["m_Name"] for _s, sd in sprites],
                     "n_alias_entries": n_alias,
                     "bad_pptr": bad_pptr})
        del env
    return counts, rows


# --------------------------------------------------------------- request
def load_manifest():
    tm = manifest_tm()
    env = UnityPy.load(MANIFEST)
    raw = None
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            nm = o.peek_name()
        except Exception:
            nm = None
        if nm == "ResData":
            raw = o.get_raw_data()
            break
    if raw is None:
        raise RuntimeError("no ResData MonoBehaviour in " + MANIFEST)
    head, sc, lists, enc, tail = tm.parse(raw)
    entries = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            entries[tm.norm(it["assetBundleName"])] = (lst, it)
    return sc, entries, tm


def build_request(records):
    records = [r for r in records if r.get("status") == "fixed"]
    sc, entries, tm = load_manifest()
    next_code = NEW_HASHCODE_BASE
    out = []
    for r in sorted(records, key=lambda x: x["bundle"]):
        key = tm.norm(r["bundle"])
        if key not in entries:
            raise RuntimeError("manifest has no entry for %r" % r["bundle"])
        lst, it = entries[key]
        assets = it.get("assetAllRes") or []
        if len(assets) != 1:
            raise RuntimeError("%r has %d asset rows (expected 1)"
                               % (r["bundle"], len(assets)))
        a = assets[0]
        pk = a["pathKey"]
        if not pk.endswith("_Y.png"):
            raise RuntimeError("%r unexpected pathKey %r" % (r["bundle"], pk))
        npk = pk[:-len("_Y.png")] + "_N.png"
        nres = npk.rsplit("/", 1)[-1]
        add = {"pathKey": npk, "resName": nres, "abName": it["assetBundleName"],
               "prefabName": "", "hashCode": next_code, "packing": False,
               "hasCodes": []}
        next_code += 1
        if not r.get("new_fileHash"):
            raise RuntimeError("record %r has no new_fileHash (dry-run?)"
                               % r.get("bundle"))
        out.append({
            "bundle": r["bundle"],
            "file": r["file"],
            "layer": lst,
            "resName": it["resname"],
            "pathKey": pk,
            "hasCodes": list(a.get("hasCodes") or []),
            "fileHash": r["new_fileHash"],
            "size": r["new_size"],
            "sizeOriginal": r["new_size"],
            "sizeCompress": r["new_size"],
            "oldFileHash": it["fileHash"],
            "oldSize": int(it["sizeCompress"]),
            "hashString": it["hashString"],
            "assetRows": [{
                "pathKey": a["pathKey"], "resName": a["resName"],
                "abName": a["abName"], "prefabName": a.get("prefabName", ""),
                "hashCode": a["hashCode"], "packing": a.get("packing", False),
                "hasCodes": list(a.get("hasCodes") or []),
            }],
            "addAssetRows": [add],
            "sprite": r.get("sprite"),
            "texture": r.get("texture"),
            "pc": r.get("pc"),
            "verified": r.get("verified", False),
        })
    return {
        "schema": "asset_manifest_request/maps/v1",
        "tool": "tools/fix_map_sprites.py",
        "manifest": "server/data/cdn/ResConfigLocal",
        "resVison_at_read": sc.get("resVison"),
        "scope": ("60 map bundles lacking Sprite: rebuild Sprite from the "
                  "in-bundle _Y Texture2D, add _N container alias, refresh "
                  "fileHash/size, add one _N manifest row per bundle"),
        "hashCodeProposal": {
            "start": NEW_HASHCODE_BASE,
            "end": next_code - 1,
            "note": ("proposed only; manifest owner must ensure uniqueness "
                     "(ASSET_DIFF 8.3 proposes 585578+ for iconops)"),
        },
        "counts": {"bundles": len(out),
                   "new_asset_rows": sum(len(x["addAssetRows"]) for x in out)},
        "shaderNote": ("the 140 map bundles contain 0 Shader/Material objects, so "
                       "'shader platform 5' is not applicable here; assetshader.ab "
                       "is 142/144 platforms=[5] with 2 [4] blobs "
                       "(SharpShader/sfx/mask, SharpShader/sfx/all) that have no "
                       "mobile counterpart (M33 needs-decision, not modified)"),
        "entries": out,
    }


# --------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["fix", "verify", "request"])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.command == "fix":
        if not a.all and not a.only:
            ap.error("fix needs --all or --only")
        tpl = Template()
        paths = map_bundles(a.only)
        log("fix: %d candidate bundle(s)" % len(paths))
        records = []
        for i, p in enumerate(paths, 1):
            try:
                rec = fix_one(p, tpl, dry_run=a.dry_run)
            except Exception as e:
                rec = {"file": os.path.basename(p), "status": "error",
                       "error": repr(e)}
                log("ERROR %s: %r" % (os.path.basename(p), e))
            records.append(rec)
            if rec.get("status") == "fixed":
                log("[%d/%d] %s ok %d->%d bytes sprite=%d"
                    % (i, len(paths), rec["bundle"], rec["old_size"],
                       rec["new_size"], rec["sprite"]["pid"]))
            elif rec.get("status") != "error":
                log("[%d/%d] %s %s" % (i, len(paths), rec.get("bundle"),
                                       rec.get("status")))
        json.dump(records, sys.stdout, ensure_ascii=False, indent=1)
        print()
        bad = [r for r in records if r.get("status") == "error"]
        log("fix done: %d fixed, %d skipped, %d errors"
            % (sum(1 for r in records if r.get("status") == "fixed"),
               sum(1 for r in records if r.get("status") == "skip-has-sprite"),
               len(bad)))
        return 1 if bad else 0

    if a.command == "verify":
        counts, rows = verify_all()
        json.dump({"counts": counts, "rows": rows}, sys.stdout,
                  ensure_ascii=False, indent=1)
        print()
        log("verify: %s" % json.dumps(counts, ensure_ascii=False))
        bad = counts["without_sprite"] or counts["bad_pptr"] or counts["not_android"]
        return 1 if bad else 0

    if a.command == "request":
        records = json.load(sys.stdin)
        req = build_request(records)
        json.dump(req, sys.stdout, ensure_ascii=False, indent=1)
        print()
        log("request: %d bundles, %d new rows"
            % (req["counts"]["bundles"], req["counts"]["new_asset_rows"]))
        return 0


if __name__ == "__main__":
    sys.exit(main())
