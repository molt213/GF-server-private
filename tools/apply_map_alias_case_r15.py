#!/usr/bin/env python3
"""R15: give the r14b map `_N`/`_S` aliases their correct-case manifest rows.

Why
---
R14b (tools/add_map_n_alias.py + tools/apply_map_n_alias_r14.py) appended
`_N` container aliases to the 80 map bundles that already carried a Sprite,
but wrote the new manifest rows with the *container* spelling, i.e.

    assets/resources/dabao/maps/ops62_n.png

The client resolves art paths against the manifest's `assetAllRes.pathKey`
with a **case-sensitive** dictionary lookup (docs/M5.5_resource_fix.md:8,
case rule confirmed on device; docs/M16_he_synth.md:31 says the *container*
key is the lowercase form of the manifest pathKey and is looked up
case-sensitively).  The path the client actually asks for is the original
`Assets/Resources/DaBao/Maps/<NAME>_N.png` spelling (round_i3 logcat:
`不存在"Maps/OPS62_S"资源` / `不存在"Maps/OPS62_N"资源`; crashlog OPS20_N:
`Assets/Resources/DaBao/Maps/OPS20_N.png对象即不存在配置数据中`).

The other 60 map bundles (rebuilt by tools/fix_map_sprites.py) already got
**uppercase** `Assets/Resources/DaBao/Maps/<NAME>_N.png` rows (hashCode
590001..590060).  So the manifest is asymmetric: 70 correct-case `_N`/`_S`
rows vs 82 lowercase-only rows (current manifest: 466 rows total).

What this tool does
-------------------
For every existing lowercase alias row (`assets/resources/dabao/maps/*_[ns].png`)
whose owner texture is recorded in tools/_mapn_alias_r14{,b,c}.json:

  1. derive the canonical pathKey `Assets/Resources/DaBao/Maps/<TEXTURE_BASE>_<N|S>.png`
     from the bundle's own Sprite/Texture name (e.g. OPS62_Y -> OPS62_N / OPS62_S,
     Chapter0_1_Y -> Chapter0_1_N);
  2. reopen that bundle (one at a time) and verify its container really has the
     lowercase alias key resolving to a Sprite whose m_Name is the `_Y` texture;
  3. append the uppercase row to the same bundle entry with a fresh unique
     hashCode (no existing row/field is touched: append-only);
  4. bump resVison by one so the client adopts the new manifest;
  5. serialize, reload the produced bytes, re-parse and verify.

`fileHash`/`size` of the bundles are NOT touched (bundles are unchanged), so
the client does not re-download any package.

The manifest is written to stdout, same contract as trim_manifest.py /
apply_map_n_alias_r14.py:

  python tools/apply_map_alias_case_r15.py --dry-run
  python tools/apply_map_alias_case_r15.py > server/data/cdn/ResConfigLocal.new

Exit code 0 on success; any verification failure aborts before writing.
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
ALIAS_FILES = [os.path.join(BASE, "_mapn_alias_r14.json"),
               os.path.join(BASE, "_mapn_alias_r14b.json"),
               os.path.join(BASE, "_mapn_alias_r14c.json")]
LOWER_PREFIX = "assets/resources/dabao/maps/"
UPPER_PREFIX = "Assets/Resources/DaBao/Maps/"
HASHCODE_START = 592001
RESVISON_MIN = 190223

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402
from dump_manifest import load_resdata  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def load_alias_map():
    """lowercase alias path -> owning `_Y` texture name (e.g. OPS62_Y)."""
    out = {}
    for fp in ALIAS_FILES:
        if not os.path.isfile(fp):
            raise SystemExit("missing alias record: " + fp)
        for rec in json.load(open(fp, encoding="utf-8")):
            if rec.get("status") != "aliased":
                continue
            pairs = {}
            for al in rec.get("aliases") or []:
                pairs[al["texture"]] = list(al.get("added") or [])
            if not pairs and rec.get("texture"):
                pairs[rec["texture"]["name"]] = list(rec.get("added_paths") or [])
            for tex, paths in pairs.items():
                for p in paths:
                    out[p] = tex
    return out


def find_bundle(name):
    hits = []
    with os.scandir(BUNDLES) as it:
        for entry in it:
            if not entry.is_file() or not entry.name.endswith(".ab"):
                continue
            if norm(entry.name[:-3]).endswith(norm(name)):
                hits.append(entry.path)
    if len(hits) != 1:
        raise SystemExit("bundle %r: %d disk hits" % (name, len(hits)))
    return hits[0]


def container_sprite_check(fp, lower_path, texture_name):
    """The bundle must expose lower_path twice (texture + sprite); one of the
    two PPtrs must read back as a Sprite named texture_name."""
    target = lower_path.lower()
    env = UnityPy.load(fp)
    try:
        ab = None
        for obj in env.objects:
            if obj.type.name == "AssetBundle":
                ab = obj.read()
                break
        if ab is None:
            raise SystemExit("%s: no AssetBundle object" % os.path.basename(fp))
        hits = 0
        for key, info in ab.m_Container:
            if key.lower() != target:
                continue
            asset = info.asset.read()
            if type(asset).__name__ == "Sprite" and getattr(
                    asset, "m_Name", None) == texture_name:
                hits += 1
        if hits == 0:
            raise SystemExit("%s: alias key %s does not resolve to Sprite %r"
                             % (os.path.basename(fp), lower_path, texture_name))
    finally:
        del env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    alias_map = load_alias_map()
    log("alias records: %d lowercase paths" % len(alias_map))

    raw = load_resdata(MANIFEST)
    head, sc, lists, enc, tail_off = tm.parse(raw)

    exact_paths = set()
    used_codes = set()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for ar in it.get("assetAllRes") or []:
                exact_paths.add(ar["pathKey"])
                try:
                    used_codes.add(int(ar.get("hashCode") or 0))
                except (TypeError, ValueError):
                    pass

    next_code = HASHCODE_START
    planned = []          # (bundle item, lower_path, new_path, resname, code, tex)
    seen_lower = set()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for ar in it.get("assetAllRes") or []:
                pk = ar.get("pathKey") or ""
                if not pk.startswith(LOWER_PREFIX):
                    continue
                m = re.match(r"^(.*)_([ns])\.png$", pk)
                if not m:
                    continue
                tex = alias_map.get(pk)
                if not tex:
                    raise SystemExit("alias path without record: " + pk)
                if not tex.endswith("_Y"):
                    raise SystemExit("owner texture is not _Y: %s -> %s" % (pk, tex))
                suffix = m.group(2).upper()
                stem = tex[:-2]
                new_path = "%s%s_%s.png" % (UPPER_PREFIX, stem, suffix)
                if new_path in exact_paths:
                    log("skip (already present): " + new_path)
                    continue
                key = pk.lower()
                if key in seen_lower:
                    raise SystemExit("duplicate lowercase alias row: " + pk)
                seen_lower.add(key)
                while next_code in used_codes:
                    next_code += 1
                code = next_code
                next_code += 1
                used_codes.add(code)
                planned.append((it, pk, new_path, os.path.basename(new_path),
                                code, tex))

    log("planned rows: %d" % len(planned))

    # verify every bundle once (case-insensitive, one bundle in memory at a time)
    by_bundle = {}
    for it, pk, new_path, resname, code, tex in planned:
        by_bundle.setdefault(it["assetBundleName"], []).append((pk, tex))
    for bundle, items in sorted(by_bundle.items()):
        fp = find_bundle(bundle)
        for pk, tex in items:
            container_sprite_check(fp, pk, tex)
        log("verified %s (%d alias keys)" % (bundle, len(items)))

    if a.dry_run:
        for it, pk, new_path, resname, code, tex in planned:
            log("DRY %s %s -> %s code=%d tex=%s"
                % (it["assetBundleName"], pk, new_path, code, tex))
        log("dry-run: nothing emitted")
        return

    # append rows
    for it, pk, new_path, resname, code, tex in planned:
        it["assetAllRes"].append({
            "pathKey": new_path,
            "resName": resname,
            "abName": it["assetBundleName"],
            "prefabName": "",
            "hashCode": code,
            "packing": False,
            "hasCodes": [],
        })

    cur = 0
    try:
        cur = int(sc.get("resVison") or 0)
    except (TypeError, ValueError):
        cur = 0
    sc["resVison"] = str(max(cur + 1, RESVISON_MIN))
    log("resVison: %d -> %s" % (cur, sc["resVison"]))

    # integrity: no duplicate pathKey / hashCode in the output
    checked_paths = set()
    checked_codes = set()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for ar in it.get("assetAllRes") or []:
                p = ar["pathKey"]
                c = int(ar.get("hashCode") or 0)
                if p in checked_paths:
                    raise SystemExit("duplicate pathKey after apply: " + p)
                if c in checked_codes:
                    raise SystemExit("duplicate hashCode after apply: %d" % c)
                checked_paths.add(p)
                checked_codes.add(c)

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
        raise SystemExit("manifest shell has no ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    del env

    # reload from produced bytes and verify the new rows survived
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
            except Exception:
                continue
        if mono is None:
            mono = [o for o in env2.objects if o.type.name == "MonoBehaviour"][0]
        head2, sc2, lists2, enc2, _t = tm.parse(mono.get_raw_data())
    finally:
        del env2
    if str(sc2.get("resVison")) != str(sc["resVison"]):
        raise SystemExit("resVison lost in output")
    out_paths = set()
    for lst in ("Base", "Add"):
        for it in lists2[lst]:
            for ar in it.get("assetAllRes") or []:
                out_paths.add(ar["pathKey"])
    missing = [p for _i, _p, p, _r, _c, _t in planned if p not in out_paths]
    if missing:
        raise SystemExit("output lost %d rows, first: %s" % (len(missing), missing[0]))
    log("verified output: %d new rows, resVison=%s" % (len(planned), sc2["resVison"]))

    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    log("emitted: %d bytes" % len(out))


if __name__ == "__main__":
    main()
