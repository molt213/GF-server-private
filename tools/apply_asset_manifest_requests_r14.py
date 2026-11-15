"""R14: apply the three asset manifest requests (maps / avg / index) to ResConfigLocal.

Inputs are fixed paths (no user-supplied file arguments):
  docs/asset_manifest_requests_maps.json   60 map bundles: refresh fileHash/size,
                                           add 60 `_N` asset rows (hashCode 590001..590060)
  docs/asset_manifest_requests_avg.json    2 bundle updates (resource_icon_ops,
                                           asset_textlpatch), 4 hasCodes row updates,
                                           26 new Pics/Title rows (585578..585603),
                                           resVison -> 190219
  docs/asset_manifest_requests_index.json  11 bytesData rows (voice .acb)

Every value is re-verified against the files on disk before writing:
  * bundle fileHash/size -> SHA-1 of the single android3060 file whose
    normalized name ends with the normalized assetBundleName
  * new asset row pathKey -> must exist as a Sprite container in that bundle
    (case-insensitive), and its hashCode must be unused in the whole manifest
  * hasCodes targets -> must already exist as assetAllRes hashCodes
  * bytes rows -> the staged basename must be a file already listed in
    android3060, and its SHA-1 must equal fileHash

The serialized manifest goes to STDOUT (diagnostics to STDERR), same contract
as trim_manifest.py / refresh_manifest_entry.py. Redirect it over the manifest:

  python tools/apply_asset_manifest_requests_r14.py > server/data/cdn/ResConfigLocal.new

Idempotent: an already-applied hash/row is accepted only if it matches the
request; the script never rewrites unrelated fields.

Usage:
  python tools/apply_asset_manifest_requests_r14.py            # emit manifest
  python tools/apply_asset_manifest_requests_r14.py --dry-run  # validate only
"""
import argparse
import json
import os
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = os.path.join(ROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
MANIFEST = os.path.join(CDN, "ResConfigLocal")
REQ_MAPS = os.path.join(ROOT, "docs", "asset_manifest_requests_maps.json")
REQ_AVG = os.path.join(ROOT, "docs", "asset_manifest_requests_avg.json")
REQ_INDEX = os.path.join(ROOT, "docs", "asset_manifest_requests_index.json")
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402
from dump_manifest import load_resdata  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def dir_files():
    """basename -> absolute path, for every regular file in android3060."""
    out = {}
    with os.scandir(BUNDLES) as it:
        for entry in it:
            if entry.is_file():
                out[entry.name] = entry.path
    return out


def bundle_index(files):
    out = []
    for fn in sorted(files):
        if fn.endswith(".ab"):
            out.append((tm.norm(fn[:-3]), files[fn]))
    return out


def find_disk_file(bundles, content_key):
    hits = [p for k, p in bundles if k.endswith(content_key)]
    if len(hits) != 1:
        raise SystemExit("bundle %r: %d disk hits" % (content_key, len(hits)))
    return hits[0]


def verify_disk(fp, want_hash, want_size):
    got_size = os.path.getsize(fp)
    got_hash = tm.sha1_dashed(fp)
    if got_size != int(want_size) or got_hash != want_hash:
        raise SystemExit("disk mismatch %s: size %d/%s hash %s/%s"
                         % (os.path.basename(fp), got_size, want_size,
                            got_hash, want_hash))
    return got_hash, got_size


def staged_file(files, rel):
    """Map a request-staged name to an existing android3060 file by basename.

    Request data never participates in path construction: only a basename
    already present in our own directory listing is accepted.
    """
    name = rel.replace("\\", "/").rsplit("/", 1)[-1]
    fp = files.get(name)
    if fp is None:
        raise SystemExit("staged file not in android3060: " + name)
    return fp


def entry_index(lists):
    idx = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            k = tm.norm(it["assetBundleName"])
            if k in idx:
                raise SystemExit("duplicate manifest entry: " + it["assetBundleName"])
            idx[k] = (lst, it)
    return idx


def all_asset_rows(lists):
    rows = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for a in it.get("assetAllRes") or []:
                rows.append((lst, it, a))
    return rows


def check_container(env, want_path, allowed_names):
    low = want_path.lower()
    keys = [k for k in env.container.keys() if k.lower() == low]
    if len(keys) != 1:
        raise SystemExit("container missing in bundle: " + want_path)
    obj = env.container[keys[0]].read()
    if type(obj).__name__ != "Sprite":
        raise SystemExit("container is not a Sprite: %s (%s)"
                         % (want_path, type(obj).__name__))
    if getattr(obj, "m_Name", None) not in allowed_names:
        raise SystemExit("object name mismatch: %s -> %r (want one of %r)"
                         % (want_path, getattr(obj, "m_Name", None),
                            sorted(allowed_names)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--metadata-only", action="store_true",
                    help="only refresh bundle fileHash/size (row additions skipped); "
                         "used to build the append-only diff baseline")
    a = ap.parse_args()

    raw = load_resdata(MANIFEST)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    files = dir_files()
    bundles = bundle_index(files)
    idx = entry_index(lists)

    used_codes = {int(ar.get("hashCode") or 0)
                  for _l, _i, ar in all_asset_rows(lists)}
    used_paths = {ar["pathKey"].lower()
                  for _l, _i, ar in all_asset_rows(lists)}
    changed_bundles = {}
    added_rows = []
    updated_hascodes = []

    # ---------------- maps ----------------
    maps = json.load(open(REQ_MAPS, encoding="utf-8"))
    for e in maps["entries"]:
        key = tm.norm(e["bundle"])
        if key not in idx:
            raise SystemExit("maps: manifest entry not found: " + e["bundle"])
        _lst, it = idx[key]
        fp = find_disk_file(bundles, key)
        h = e["fileHash"].upper()
        size = int(e["size"])
        verify_disk(fp, h, size)
        it["fileHash"] = h
        it["fileHashs"] = [h]
        it["sizeOriginal"] = size
        it["sizeCompress"] = size
        it["crc"] = 0
        changed_bundles[e["bundle"]] = h
        env = None
        if a.metadata_only:
            continue
        for ar in e["addAssetRows"]:
            code = int(ar["hashCode"])
            pk = ar["pathKey"]
            if pk.lower() in used_paths:
                log("maps: row already present (idempotent): " + pk)
                continue
            if code in used_codes:
                raise SystemExit("maps: hashCode already used: %d (%s)" % (code, pk))
            if env is None:
                env = UnityPy.load(fp)
            stem = ar["resName"].rsplit(".", 1)[0]
            allowed = {stem}
            if stem.endswith("_N"):        # alias shares the _Y Sprite object
                allowed.add(stem[:-2] + "_Y")
            check_container(env, pk, allowed)
            it["assetAllRes"].append({
                "pathKey": pk, "resName": ar["resName"],
                "abName": ar["abName"], "prefabName": "",
                "hashCode": code, "packing": False,
                "hasCodes": list(ar.get("hasCodes") or []),
            })
            used_codes.add(code)
            used_paths.add(pk.lower())
            added_rows.append(("maps", it["assetBundleName"], pk, code))
    log("maps: %d bundles, %d rows added"
        % (len(maps["entries"]), sum(1 for r in added_rows if r[0] == "maps")))

    # ---------------- avg ----------------
    avg = json.load(open(REQ_AVG, encoding="utf-8"))
    for b in avg["bundle_updates"]:
        key = tm.norm(b["assetBundleName"])
        if key not in idx:
            raise SystemExit("avg: manifest entry not found: " + b["assetBundleName"])
        _lst, it = idx[key]
        fp = find_disk_file(bundles, key)
        h = b["fileHash"].upper()
        size = int(b["sizeCompress"])
        verify_disk(fp, h, size)
        it["fileHash"] = h
        it["fileHashs"] = [x.upper() for x in (b.get("fileHashs") or [h])]
        it["sizeOriginal"] = int(b.get("sizeOriginal") or size)
        it["sizeCompress"] = size
        it["crc"] = int(b.get("crc") or 0)
        changed_bundles[b["assetBundleName"]] = h

    code_owner = {}
    for _lst, it, ar in all_asset_rows(lists):
        code_owner[int(ar.get("hashCode") or 0)] = (it["assetBundleName"],
                                                    ar["pathKey"])

    for u in ([] if a.metadata_only else avg["asset_row_updates"]):
        key = tm.norm(u["assetBundleName"])
        if key not in idx:
            raise SystemExit("avg: entry not found: " + u["assetBundleName"])
        _lst, it = idx[key]
        hit = None
        for ar in it.get("assetAllRes") or []:
            if ar["pathKey"].lower() == u["pathKey"].lower():
                hit = ar
                break
        if hit is None:
            raise SystemExit("avg: asset row not found: " + u["pathKey"])
        if hit["pathKey"] != u["pathKey"]:
            raise SystemExit("avg: pathKey case mismatch: %r vs %r"
                             % (hit["pathKey"], u["pathKey"]))
        if int(hit.get("hashCode") or 0) != int(u["hashCode"]):
            raise SystemExit("avg: hashCode mismatch on " + u["pathKey"])
        want = [int(c) for c in u["set_hasCodes"]]
        for c in want:
            if c not in code_owner:
                raise SystemExit("avg: hasCodes target %d does not exist" % c)
        hit["hasCodes"] = want
        updated_hascodes.append((it["assetBundleName"], u["pathKey"], len(want)))

    for grp in ([] if a.metadata_only else avg["asset_row_additions"]):
        key = tm.norm(grp["assetBundleName"])
        if key not in idx:
            raise SystemExit("avg: entry not found: " + grp["assetBundleName"])
        _lst, it = idx[key]
        fp = find_disk_file(bundles, key)
        env = UnityPy.load(fp)
        for ar in grp["rows"]:
            code = int(ar["hashCode"])
            pk = ar["pathKey"]
            if pk.lower() in used_paths:
                have = next(a for _l, _i, a in all_asset_rows(lists)
                            if a["pathKey"].lower() == pk.lower())
                if int(have["hashCode"]) == code and have["resName"] == ar["resName"]:
                    log("avg: row already present (idempotent): " + pk)
                    continue
                raise SystemExit("avg: pathKey present with different data: " + pk)
            if code in used_codes:
                raise SystemExit("avg: hashCode already used: %d (%s)" % (code, pk))
            check_container(env, pk, {ar["resName"].rsplit(".", 1)[0]})
            it["assetAllRes"].append({
                "pathKey": pk, "resName": ar["resName"],
                "abName": ar["abName"], "prefabName": "",
                "hashCode": code, "packing": bool(ar.get("packing", False)),
                "hasCodes": list(ar.get("hasCodes") or []),
            })
            used_codes.add(code)
            used_paths.add(pk.lower())
            added_rows.append(("avg", it["assetBundleName"], pk, code))
    log("avg: %d bundles, %d hasCodes rows, %d rows added"
        % (len(avg["bundle_updates"]), len(updated_hascodes),
           sum(1 for r in added_rows if r[0] == "avg")))

    # ---------------- index (bytesData) ----------------
    index = json.load(open(REQ_INDEX, encoding="utf-8"))
    existing = {r["resname"]: r for r in lists["bytes"]}
    added_bytes = 0
    for b in ([] if a.metadata_only else index["requests"]["bytes_files"]):
        h = b["fileHash"].upper()
        size = int(b["sizeOriginal"])
        for rel in b["stagedAs"]:
            verify_disk(staged_file(files, rel), h, size)
        if b["resName"] in existing:
            if existing[b["resName"]]["fileHash"] != h:
                raise SystemExit("index: existing bytes row hash mismatch: "
                                 + b["resName"])
            log("index: bytes row already present (idempotent): " + b["fileName"])
            continue
        lists["bytes"].append({
            "fileName": b["fileName"],
            "resname": b["resName"],
            "fileInABC": int(b["fileInABC"]),
            "fileHash": h,
            "fileHashs": [x.upper() for x in (b.get("fileHashs") or [h])],
            "sizeOriginal": size,
            "sizeCompress": int(b["sizeCompress"]),
        })
        added_bytes += 1
    log("index: %d bytesData rows added" % added_bytes)

    # ---------------- resVison ----------------
    cur_v = int(sc["resVison"])
    req_v = int(avg["manifest"]["requested_res_vison"])
    if req_v <= cur_v:
        req_v = cur_v              # idempotent re-run: never bump twice
    sc["resVison"] = str(req_v)
    log("resVison: %s -> %s" % (cur_v, sc["resVison"]))

    # ---------------- final integrity ----------------
    codes = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for ar in it.get("assetAllRes") or []:
                c = int(ar.get("hashCode") or 0)
                if c in codes:
                    raise SystemExit("hashCode collision after apply: %d" % c)
                codes[c] = ar["pathKey"]
    for _key, (_lst, it) in idx.items():
        if it["assetBundleName"] not in changed_bundles:
            continue
        if not it["fileHash"] or it["fileHash"] != it["fileHash"].upper():
            raise SystemExit("fileHash not uppercase: " + it["assetBundleName"])

    log("summary: bundles=%d rows_added=%d hasCodes=%d bytes=%d"
        % (len(changed_bundles), len(added_rows), len(updated_hascodes),
           added_bytes))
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
        target = monos[0]          # rebuild shell without TypeTree
    if target is None:
        raise SystemExit("shell has no ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    log("emitted: %d bytes" % len(out))


if __name__ == "__main__":
    main()
