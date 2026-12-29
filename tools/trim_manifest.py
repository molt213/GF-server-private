"""M4: build a trimmed ResConfigLocal (hot-update manifest) from the real one.

The real server manifest (tools/resdata_mono.bin, 3443 Base + 2472 Add) lists
every bundle the live client could download.  We can only serve the bundles we
repacked, so this tool rebuilds the AssetBundleDataObject keeping ONLY the
entries whose bundle file exists in server/data/cdn/android3060, and rewrites
each kept entry's metadata (SHA-1 fileHash, sizes) from OUR file -- so the
client's download verification (if any) sees consistent values.

Layout is the one parse_resdata.py validated: the head (header + scalars + the
six lists + encryptABNames) is re-serialized, then everything from `tips` on
(prefabVision etc., whose item layout is still unknown) is copied verbatim.

Bundle bytes go to STDOUT (Bash redirects into server/data/cdn/), diagnostics
to STDERR.

Usage:
  python tools/trim_manifest.py --from-dir --emit bundle > server/data/cdn/ResConfigLocal.trimmed
  python tools/trim_manifest.py --only characternpcgrig,assetshader --emit raw > /tmp/x.raw
  python tools/trim_manifest.py --selftest        # rebuild unchanged, compare

The standalone CLI requires its own manifest, not supplied by the offline
copy. The offline regression imports the parser/serializer, not this CLI.
"""
import argparse
import hashlib
import json
import os
import re
import struct
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(BASE, "resdata_mono.bin")
BUNDLES = os.path.join(os.path.dirname(BASE), "server", "data", "cdn", "android3060")
SHELL = os.path.join(os.path.dirname(BASE), "server", "data", "cdn",
                     "ResConfigLocal.cleared.bak")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


# ------------------------------------------------------------------ reader
class R:
    def __init__(self, b):
        self.b = b
        self.o = 0

    def align(self):
        self.o = (self.o + 3) & ~3

    def i32(self, _r=None):
        self.align()
        v = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        return v

    def i64(self, _r=None):
        self.align()
        v = struct.unpack_from("<q", self.b, self.o)[0]
        self.o += 8
        return v

    def u32(self, _r=None):
        self.align()
        v = struct.unpack_from("<I", self.b, self.o)[0]
        self.o += 4
        return v

    def boolean(self, _r=None):
        v = self.b[self.o]
        self.o += 1
        self.align()
        return bool(v)

    def string(self, _r=None):
        n = self.i32()
        v = self.b[self.o:self.o + n].decode("utf-8", "replace")
        self.o += n
        self.align()
        return v

    def pptr(self):
        fid = self.i32()
        pid = struct.unpack_from("<q", self.b, self.o)[0]
        self.o += 8
        return (fid, pid)

    def list_of(self, fn):
        n = self.i32()
        return [fn(self) for _ in range(n)]


# ------------------------------------------------------------------ writer
class W:
    def __init__(self):
        self.b = bytearray()

    def align(self):
        while len(self.b) % 4:
            self.b.append(0)

    def i32(self, v):
        self.align()
        self.b += struct.pack("<i", v)

    def i64(self, v):
        self.align()
        self.b += struct.pack("<q", v)

    def u32(self, v):
        self.align()
        self.b += struct.pack("<I", v)

    def boolean(self, v):
        self.b.append(1 if v else 0)
        self.align()

    def string(self, v):
        data = v.encode("utf-8")
        self.i32(len(data))
        self.b += data
        self.align()

    def pptr(self, fid, pid):
        self.i32(fid)
        self.b += struct.pack("<q", pid)


SCALAR_I64 = ("compressDataSize", "originalDataSize", "compressDataSizeHE",
              "originalDataSizeHE", "compressAddDataSize", "originalAddDataSize",
              "compressAddDataSizeHE", "originalAddDataSizeHE",
              "compressJPVoiceDataSize", "originalJPVoiceDataSize",
              "compressCNVoiceDataSize", "originalCNVoiceDataSize")
SCALAR_I32 = ("allDataFilesCount", "allDataFilesCountHE", "addDataFilesCount",
              "addDataFilesCountHE", "voiceFilesCount", "downloadCount")
SCALAR_STR = ("AllDataFileName", "AllDataFileNameHE", "AddDataFileName",
              "AddDataFileNameHE", "JPVoiceFileName", "checkFileFlag")


def parse(raw):
    r = R(raw)
    head = {}
    head["go"] = (r.i32(), struct.unpack_from("<q", raw, r.o)[0])
    r.o += 8
    head["enabled"] = r.boolean()
    head["script"] = (r.i32(), struct.unpack_from("<q", raw, r.o)[0])
    r.o += 8
    head["name"] = r.string()
    sc = {}
    sc["clientVison"] = r.i32()
    sc["resVison"] = r.string()
    sc["resUrl"] = r.string()
    sc["resHttpsUrl"] = r.string()
    sc["appUrl"] = r.string()
    for k in SCALAR_I64:
        sc[k] = r.i64()
    for k in SCALAR_I32:
        sc[k] = r.i32()
    sc["daBaoTime"] = r.string()
    sc["unityVision"] = r.i32()
    sc["hexie"] = r.boolean()
    sc["downloadCheck"] = r.boolean()
    sc["beginFullSourceCheck"] = r.boolean()
    for k in SCALAR_STR:
        sc[k] = r.string()
    lists = {}
    for nm, fn in (("passivity", ab_item), ("Base", ab_item), ("Add", ab_item),
                   ("bytes", bytes_item), ("JP", ab_item), ("CN", ab_item)):
        r.align()
        lists[nm] = r.list_of(fn)
    r.align()
    enc = r.list_of(r.string)
    tail_off = r.o
    return head, sc, lists, enc, tail_off


def resdata_item(r):
    return {"pathKey": r.string(), "resName": r.string(), "abName": r.string(),
            "prefabName": r.string(), "hashCode": r.i32(),
            "packing": r.boolean(), "hasCodes": r.list_of(r.i32)}


def ab_item(r):
    return {"assetBundleName": r.string(), "resname": r.string(),
            "hashString": r.string(), "fileHash": r.string(),
            "fileHashs": r.list_of(r.string), "crc": r.u32(),
            "sizeOriginal": r.i64(), "sizeCompress": r.i64(),
            "assetAllRes": r.list_of(resdata_item)}


def bytes_item(r):
    return {"fileName": r.string(), "resname": r.string(), "fileInABC": r.i32(),
            "fileHash": r.string(), "fileHashs": r.list_of(r.string),
            "sizeOriginal": r.i64(), "sizeCompress": r.i64()}


def write_resdata_item(w, d):
    w.string(d["pathKey"])
    w.string(d["resName"])
    w.string(d["abName"])
    w.string(d["prefabName"])
    w.i32(d["hashCode"])
    w.boolean(d["packing"])
    w.i32(len(d["hasCodes"]))
    for v in d["hasCodes"]:
        w.i32(v)


def write_ab_item(w, d):
    w.string(d["assetBundleName"])
    w.string(d["resname"])
    w.string(d["hashString"])
    w.string(d["fileHash"])
    w.i32(len(d["fileHashs"]))
    for s in d["fileHashs"]:
        w.string(s)
    w.u32(d["crc"])
    w.i64(d["sizeOriginal"])
    w.i64(d["sizeCompress"])
    w.i32(len(d["assetAllRes"]))
    for it in d["assetAllRes"]:
        write_resdata_item(w, it)


def write_bytes_item(w, d):
    w.string(d["fileName"])
    w.string(d["resname"])
    w.i32(d["fileInABC"])
    w.string(d["fileHash"])
    w.i32(len(d["fileHashs"]))
    for s in d["fileHashs"]:
        w.string(s)
    w.i64(d["sizeOriginal"])
    w.i64(d["sizeCompress"])


def serialize(head, sc, lists, enc):
    w = W()
    w.i32(head["go"][0])
    w.b += struct.pack("<q", head["go"][1])
    w.boolean(head["enabled"])
    w.i32(head["script"][0])
    w.b += struct.pack("<q", head["script"][1])
    w.string(head["name"])
    w.i32(sc["clientVison"])
    w.string(sc["resVison"])
    w.string(sc["resUrl"])
    w.string(sc["resHttpsUrl"])
    w.string(sc["appUrl"])
    for k in SCALAR_I64:
        w.i64(sc[k])
    for k in SCALAR_I32:
        w.i32(sc[k])
    w.string(sc["daBaoTime"])
    w.i32(sc["unityVision"])
    w.boolean(sc["hexie"])
    w.boolean(sc["downloadCheck"])
    w.boolean(sc["beginFullSourceCheck"])
    for k in SCALAR_STR:
        w.string(sc[k])
    for nm, fn in (("passivity", write_ab_item), ("Base", write_ab_item),
                   ("Add", write_ab_item), ("bytes", write_bytes_item),
                   ("JP", write_ab_item), ("CN", write_ab_item)):
        w.align()
        w.i32(len(lists[nm]))
        for it in lists[nm]:
            fn(w, it)
    w.align()
    w.i32(len(enc))
    for s in enc:
        w.string(s)
    return bytes(w.b)


def sha1_dashed(path):
    """SHA-1 of the bundle, formatted XX-XX-... -- the game's manifest format.

    SHA-1 is not a security choice here: the client-side verifier compares
    this field against the downloaded file, so it must be the same algorithm
    the real server used.
    """
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    d = h.hexdigest().upper()
    return "-".join(d[i:i + 2] for i in range(0, 40, 2))


def find_bundle_file(name_key, files, orig_hash=None):
    """Pick the file serving bundle `name_key`.

    Exactly one hit -> it.  Several hits (404-fill rounds can recreate
    duplicates) used to mean None, which silently dropped the whole manifest
    entry; now: same SHA-1 -> any (prefer the 32-hex repack name), else a
    copy matching the entry's original fileHash, else warn and skip loudly.
    """
    hits = [p for k, p in files if k.endswith(name_key)]
    if not hits:
        return None
    if len(hits) == 1:
        return hits[0]
    shas = {}
    for p in hits:
        shas[p] = sha1_plain(p)
    if len(set(shas.values())) == 1:
        hexnamed = [p for p in hits
                    if re.match(r"^[0-9a-f]{32}", os.path.basename(p))]
        return (hexnamed or hits)[0]
    if orig_hash:
        for p in hits:
            if shas[p] == orig_hash.replace("-", "").upper():
                return p
    log("WARN: %d files match %r with DIFFERENT content; entry skipped"
        % (len(hits), name_key))
    return None


def sha1_plain(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def load_container_index(path):
    """JSONL from index_containers.py: {f, ab, g:[[container, gname]]}."""
    idx = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                d = json.loads(line)
                idx[d["f"]] = d
    return idx


def backfill(lists, kept, files, cidx, inject_all=False):
    """Add DaBao prefab mappings the served bundles carry but the manifest
    doesn't declare, and synthesize entries for served bundles with no
    manifest entry (PC-era bundles like resource_spine_add).

    The client looks pathKeys up case-sensitively, so reconstructed keys
    reuse the manifest's own CamelCase parent directories and the GameObject
    name for the stem.  Paths already mapped in any KEPT entry are never
    touched (no shadowing).  Returns (added_paths, synthetic, skipped_nocase).
    """
    mapped = {}
    parent_map = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            abn = it.get("assetBundleName", "")
            for a in it.get("assetAllRes") or []:
                pk = a["pathKey"]
                parent = pk.rsplit("/", 1)
                mapped.setdefault(pk.lower(), abn)
                parent_map.setdefault(parent[0].lower(), parent[0])

    key2entry = {}
    for _lst, it, _path in kept:
        key2entry.setdefault(norm(it["assetBundleName"]), it)
    path_of = {k: p for k, p in files}
    keys_long = sorted(key2entry, key=len, reverse=True)

    # per-segment CamelCase learned from every declared pathKey
    seg_map = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for a in it.get("assetAllRes") or []:
                for seg in a["pathKey"].split("/"):
                    seg_map.setdefault(seg.lower(), seg)

    def entry_for_file(fkey):
        # a file's normalized name is <hash-prefix><content>; the entry is
        # the manifest key the name ends with (same rule find_bundle_file
        # uses -- exact key equality would miss every manifest-named file)
        for k in keys_long:
            if len(k) >= 6 and fkey.endswith(k):
                return key2entry[k]
        return None

    STEM_SUFFIXES = ("_big_he", "_small_he", "_big", "_small", "_he",
                     "_mod", "_spine", "_nom")

    def stem_of(gname):
        for suf in STEM_SUFFIXES:
            if gname.lower().endswith(suf):
                return gname[:-len(suf)]
        return gname

    def resolve_prefix(parent_low):
        segs = parent_low.split("/") if parent_low else []
        parts = []
        for i, s in enumerate(segs):
            pre = "/".join(segs[:i + 1])
            if pre in parent_map:
                parts.append(parent_map[pre].rsplit("/", 1)[1])
            elif s in seg_map:
                parts.append(seg_map[s])
            else:
                parts.append(s[:1].upper() + s[1:])
        return "/".join(parts)

    def resolve_dirs(dirs, gnames_of_dir):
        """CamelCase for container dirs: manifest-known first, then the
        file's own GameObject stems for the leaf (the client builds these
        paths from the same gun/skin codes), then per-segment case."""
        out = {}
        for d in dirs:
            if d in parent_map:
                out[d] = parent_map[d]
                continue
            parent_low, _, leaf = d.rpartition("/")
            leaf_case = None
            for g in gnames_of_dir[d]:
                st = stem_of(g)
                if st.lower() == leaf:
                    leaf_case = st
                    break
            if leaf_case is None:
                leaf_case = seg_map.get(leaf) or (leaf[:1].upper()
                                                  + leaf[1:])
            pre = resolve_prefix(parent_low)
            out[d] = "%s/%s" % (pre, leaf_case) if pre else leaf_case
        return out

    def prefab_item(path_key, abn, leaf):
        return {"pathKey": path_key, "resName": leaf,
                "abName": abn, "prefabName": "", "hashCode": 0,
                "packing": False, "hasCodes": []}

    added = skipped = synth = 0
    for fname, d in sorted(cidx.items()):
        g = d.get("g") or []
        # prefabs: pathKey stem comes from the GameObject name; other assets
        # (chapter title pngs, spine json...) from the object's own name --
        # the client queries both through the 配置数据 dictionary
        prefabs = [(c, n) for c, n in g
                   if c.lower().endswith(".prefab") and n]
        others = [(c, n) for c, n in g
                  if not c.lower().endswith(".prefab") and n]
        if not prefabs and not others:
            continue
        gnames_of_dir = {}
        for c, n in g:
            gnames_of_dir.setdefault(c.lower().rsplit("/", 1)[0],
                                     []).append(n)
        dcase = resolve_dirs(gnames_of_dir, gnames_of_dir)

        def mk_items(pairs, abn):
            items = []
            for c, n in pairs:
                low = c.lower()
                if low in mapped:
                    continue
                dir_c = dcase[low.rsplit("/", 1)[0]]
                ext = low.rsplit(".", 1)[-1]
                leaf = n + "." + ext if not low.endswith(".prefab") \
                    else n + ".prefab"
                pk = "%s/%s" % (dir_c, leaf)
                if pk.lower() in mapped:
                    continue
                mapped[pk.lower()] = abn
                items.append(prefab_item(pk, abn, leaf))
            return items

        key = norm(fname[:-3])
        entry = entry_for_file(key)
        abn = d.get("ab") or ""
        if entry is not None:
            new_items = mk_items(prefabs, entry["assetBundleName"]) \
                + mk_items(others, entry["assetBundleName"])
            if new_items:
                entry["assetAllRes"] = (entry.get("assetAllRes") or []) + new_items
                added += len(new_items)
        elif abn and (inject_all or norm(abn).startswith("resource")) \
                and key in path_of:
            items = mk_items(prefabs, abn) + mk_items(others, abn)
            if not items:
                continue
            m = re.match(r"^([0-9a-f]{32})", fname)
            if m:
                hs = m.group(1)
            else:
                # name filler only (not integrity): any stable 32-hex string
                hs = hashlib.sha1(abn.encode()).hexdigest()
            path = path_of[key]
            size = os.path.getsize(path)
            sha = sha1_dashed(path)
            synth += 1
            lists["Add"].append({
                "assetBundleName": abn,
                "resname": hs + abn,
                "hashString": hs,
                "fileHash": sha,
                "fileHashs": [sha],
                "crc": 0,
                "sizeOriginal": size,
                "sizeCompress": size,
                "assetAllRes": items,
            })
    return added, synth, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=MANIFEST)
    ap.add_argument("--bundles", default=BUNDLES)
    ap.add_argument("--shell", default=SHELL)
    ap.add_argument("--only", help="comma-separated content names to keep")
    ap.add_argument("--from-dir", action="store_true",
                    help="keep every entry whose file is in --bundles")
    ap.add_argument("--keep-bytes", action="store_true",
                    help="keep bytesData entries (default: drop)")
    ap.add_argument("--emit", default="bundle", choices=["raw", "bundle", "keys"])
    ap.add_argument("--backfill",
                    help="container index JSONL (index_containers.py): add "
                         "undeclared DaBao prefab path mappings + synthetic "
                         "entries for served bundles with no manifest entry")
    ap.add_argument("--inject-all", action="store_true",
                    help="synthesize entries for ALL unmatched served bundles "
                         "(default: resource* only)")
    ap.add_argument("--res-vison",
                    help="override resVison in the output manifest (the "
                         "client silently discards a pulled manifest whose "
                         "resVison equals its local copy; bump to force "
                         "adoption of path-only changes)")
    ap.add_argument("--fix-hashcodes", action="store_true",
                    help="reassign hashCode==0 assetAllRes rows to fresh "
                         "sequential codes (max+1..). The client silently "
                         "drops zero-hash rows, so backfilled/synthetic "
                         "paths never resolve without this (M5.5 finding)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    try:
        with open(a.manifest, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        ap.exit(1, '输入缺失，未运行：需提供 --manifest；离线门禁只导入解析器，不运行此 CLI。\n')
    head, sc, lists, enc, tail_off = parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison
    log("parsed: Base=%d Add=%d bytes=%d tail_off=%d/%d"
        % (len(lists["Base"]), len(lists["Add"]), len(lists["bytes"]),
           tail_off, len(raw)))

    if a.emit == "keys" and not a.backfill:
        # 内容名清单：服务端 /android3060 兜底匹配用（请求名 = <前缀><内容名>.ab）
        keys = sorted({norm(it["assetBundleName"])
                       for lst in ("Base", "Add") for it in lists[lst]})
        json.dump(keys, sys.stdout, ensure_ascii=False)
        log("emitted %d content keys" % len(keys))
        return

    if a.selftest:
        out = serialize(head, sc, lists, enc) + raw[tail_off:]
        ok = out == raw
        log("selftest: rebuilt=%d original=%d identical=%s"
            % (len(out), len(raw), ok))
        sys.exit(0 if ok else 1)

    files = []
    for fn in sorted(os.listdir(a.bundles)):
        if fn.endswith(".ab"):
            files.append((norm(fn[:-3]), os.path.join(a.bundles, fn)))
    log("servable bundles in dir: %d" % len(files))

    if a.only:
        keep = {norm(x) for x in a.only.split(",") if x.strip()}
    else:
        keep = None

    kept, dropped, missing = [], 0, []
    seen_keys = set()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            key = norm(it["assetBundleName"])
            if keep is not None and key not in keep:
                dropped += 1
                continue
            if key in seen_keys:
                dropped += 1          # duplicate entry for the same content
                continue
            path = find_bundle_file(key, files, it.get("fileHash"))
            if path is None:
                missing.append(it["assetBundleName"])
                dropped += 1
                continue
            seen_keys.add(key)
            size = os.path.getsize(path)
            sha = sha1_dashed(path)
            it["fileHash"] = sha
            it["fileHashs"] = [sha]
            it["sizeOriginal"] = size
            it["sizeCompress"] = size
            it["crc"] = 0
            kept.append((lst, it, path))
    log("kept=%d dropped=%d (no local file: %d)"
        % (len(kept), dropped, len(missing)))
    for nm in missing[:10]:
        log("   no file for: %s" % nm)
    lists["Base"] = [it for _lst, it, _p in kept if _lst == "Base"]
    lists["Add"] = [it for _lst, it, _p in kept if _lst == "Add"]
    if not a.keep_bytes:
        lists["bytes"] = []

    if a.backfill:
        cidx = load_container_index(a.backfill)
        added, synth, skipped = backfill(lists, kept, files, cidx,
                                         inject_all=a.inject_all)
        log("backfill: +%d paths, %d synthetic entries, %d skipped (no case)"
            % (added, synth, skipped))
        if a.emit == "keys":
            keys = sorted({norm(it["assetBundleName"])
                           for lst in ("Base", "Add") for it in lists[lst]})
            json.dump(keys, sys.stdout, ensure_ascii=False)
            log("emitted %d content keys (incl. %d synthetic)"
                % (len(keys), synth))
            return

    if a.fix_hashcodes:
        # 客户端解析 assetAllRes 时静默丢弃 hashCode==0 的行（M5.5 实证），
        # backfill/synth 建的条目全是 0 → 这些路径永远查不到。从原表 max+1
        # 起顺延重排（与 M5.5 内联跑法同口径）。
        mx, n0 = 0, 0
        for lst in ("Base", "Add"):
            for it in lists[lst]:
                for res in it.get("assetAllRes") or []:
                    h = int(res.get("hashCode") or 0)
                    if h > mx:
                        mx = h
                    if h == 0:
                        n0 += 1
        nxt = mx + 1
        for lst in ("Base", "Add"):
            for it in lists[lst]:
                for res in it.get("assetAllRes") or []:
                    if int(res.get("hashCode") or 0) == 0:
                        res["hashCode"] = nxt
                        nxt += 1
        log("fix-hashcodes: reassigned %d zero rows -> %d..%d"
            % (n0, mx + 1, nxt - 1))

    new_raw = serialize(head, sc, lists, enc) + raw[tail_off:]
    log("rebuilt raw: %d bytes" % len(new_raw))
    if a.emit == "raw":
        sys.stdout.buffer.write(new_raw)
        sys.stdout.buffer.flush()
        return

    import UnityPy
    env = UnityPy.load(a.shell)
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
        sys.exit("shell has no ResData MonoBehaviour: " + a.shell)
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    log("spliced into shell -> %d bytes" % len(out))
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
