"""Generate the <resname>.dat payloads for audio rows of the hot-update manifest.

Client mechanism (disassembled, tools/_ddfb_dis.txt:284-309): only rows with
fileInABC==0 enter the download queue, and the URL is <resname>.dat.  The
unpack layer requires a zip (bare CRI data raises
SharpZipLib "Cannot find central directory"), so each .dat is a two-entry zip:

    <fileName>          real content (SHA-1 == manifest fileHash)
    <fileName>.bytes    the same real content (SHA-1 == manifest fileHash)

Android CommonAudioController opens the .bytes name for playback.  A former
zero-filled placeholder passed size/login checks but played silence
(2026-12-19 device logcat); both entries must carry the real CRI bytes.

Both <resname> (raw copy) and <resname>.dat are served from android3060;
serve_android_file/lookup_android matches exact basenames only
(server/gfserver.py:1396), so the names must be the manifest strings verbatim.

Usage:
  python -I tools/gen_audio_dat.py --names Battle.acb,P90.acb
  python -I tools/gen_audio_dat.py --all        # every selected audio row
  python -I tools/gen_audio_dat.py --all --dry-run
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)

import dump_manifest as dm  # noqa: E402
import trim_manifest as tm  # noqa: E402

CDN = os.path.join(ROOT, "server", "data", "cdn")
LIVE = os.path.join(CDN, "ResConfigLocal")
FULL = os.path.join(CDN, "ResConfigLocal.full.bak")
OUT = os.path.join(CDN, "android3060")
SRC = os.path.join("D:/steam/steamapps/common/GIRLS' FRONTLINE",
                   "GrilsFrontLine_Data", "StreamingAssets", "Res", "Pc")

# These PC banks were excluded for size and digest mismatches. Only the
# registered 6P62 and AVG replacements can override the legacy exclusion.
SRC_MISMATCH = {"AVG.acb", "6P62.acb", "NPC_Deele.acb"}


def skip_mismatch(row):
    name = row["fileName"]
    if name not in SRC_MISMATCH:
        return False
    if name not in ("6P62.acb", "AVG.acb"):
        return True
    with open(os.path.join(BASE, "audio_seed_rows.json"), encoding="utf-8") as f:
        seed = json.load(f)
    return not any(all(entry[key] == row[key] for key in
                       ("fileName", "resname", "fileHash", "sizeOriginal"))
                   for entry in seed)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha1_dashed(path):
    # SHA-1 is the game's manifest digest format (fileHash = XX-XX-...), not a
    # security primitive: the client compares this value byte-for-byte, so it
    # cannot be swapped for SHA-256 without breaking verification.
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    d = h.hexdigest().upper()
    return "-".join(d[i:i + 2] for i in range(0, 40, 2))


def audio_rows(manifest):
    """Rows from a manifest that belong to the audio target set.

    取证口径（R1）：989 条 = acb 957（普通 929 + buhuo_acb 28）+ buhuo_usm 30
    + GLN_GC_usm 2。buhuo 系列文件名是 <名字>_buhuo.acb / <名字>_buhuo.usm
    （Agent_buhuo / WhiteSummer_buhuo / Scarecrow_buhuo…），不能只按 Agent_
    前缀筛。
    """
    raw = dm.load_resdata(manifest)
    _h, _sc, lists, _e, _t = tm.parse(raw)
    sel = []
    for it in lists["bytes"]:
        fn = it["fileName"]
        if fn.endswith(".acb"):
            sel.append(it)
        elif fn.endswith(".usm") and ("_buhuo" in fn or fn.startswith("GLN_GC_")):
            sel.append(it)
    return sel


def build_one(row, dry_run=False):
    fn = row["fileName"]
    resname = row["resname"]
    size_orig = row["sizeOriginal"]
    src = os.path.join(SRC, fn + ".bytes")
    bare = os.path.join(OUT, resname)
    dat = os.path.join(OUT, resname + ".dat")

    if not os.path.exists(src):
        return ("miss-src", fn, 0)
    src_size = os.path.getsize(src)
    src_hash = sha1_dashed(src)
    if src_size != size_orig or src_hash != row["fileHash"]:
        return ("src-mismatch", fn, src_size)

    if dry_run:
        return ("would-write", fn, os.path.getsize(dat) if os.path.exists(dat) else 0)

    # 1. bare copy (client may also fetch the exact resname)
    if not os.path.exists(bare) or os.path.getsize(bare) != src_size:
        shutil.copyfile(src, bare)

    # 2. two-entry zip
    tmp = dat + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        for arcname in (fn, fn + ".bytes"):
            zi = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zi.external_attr = 0o644 << 16
            with z.open(zi, "w") as w, open(src, "rb") as r:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    w.write(chunk)
    os.replace(tmp, dat)
    return ("ok", fn, os.path.getsize(dat))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=FULL)
    ap.add_argument("--names", default="")
    ap.add_argument("--exclude", default="",
                    help="comma-separated fileNames to skip (already-seeded rows)")
    ap.add_argument("--kind", choices=("acb", "usm"), default="",
                    help="restrict to one extension batch (bulk runs acb then usm)")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    rows = audio_rows(a.manifest)
    if a.names:
        want = {n.strip() for n in a.names.split(",") if n.strip()}
        rows = [r for r in rows if r["fileName"] in want]
        missing = want - {r["fileName"] for r in rows}
        if missing:
            log("ERROR: not in manifest: %s" % sorted(missing))
            return 2
    elif not a.all:
        log("ERROR: pass --names or --all")
        return 2
    if a.exclude:
        skip = {n.strip() for n in a.exclude.split(",") if n.strip()}
        before = len(rows)
        rows = [r for r in rows if r["fileName"] not in skip]
        log("excluded %d row(s): %s" % (before - len(rows), sorted(skip)))
    if a.kind:
        rows = [r for r in rows if r["fileName"].endswith("." + a.kind)]
        log("--kind %s: %d row(s)" % (a.kind, len(rows)))

    log("rows: %d (manifest %s)" % (len(rows), os.path.basename(a.manifest)))
    stats = {}
    total = 0
    for r in rows:
        if skip_mismatch(r):
            log("SKIP src-mismatch-list %s" % r["fileName"])
            stats["skip-known"] = stats.get("skip-known", 0) + 1
            continue
        status, fn, nbytes = build_one(r, a.dry_run)
        stats[status] = stats.get(status, 0) + 1
        if status in ("ok", "would-write"):
            total += nbytes
            if status == "ok":
                log("%-9s %-28s sizeOrig=%d dat=%d" % (status, fn, r["sizeOriginal"], nbytes))
        else:
            log("%-12s %-28s" % (status, fn))
    log("stats: %s  bytes=%d" % (stats, total))
    return 0 if not stats.get("src-mismatch") else 1


if __name__ == "__main__":
    sys.exit(main())
