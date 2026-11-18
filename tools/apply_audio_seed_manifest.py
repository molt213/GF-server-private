"""Write the audio seed rows into the live ResConfigLocal manifest.

Client verification semantics (R1 实机定案, 2026-11-17): the download layer
hashes the downloaded <resname>.dat FILE ITSELF (SHA-1, uppercase dashed via
BitConverter.ToString, tools/_cfee_dis.txt ResCenter::CompareFileExEx) and
requires a hit against the row's fileHashs[] whitelist before it will
unpack.  A self-built zip's own SHA-1 is therefore NOT covered by the
official fileHashs values -> "本地文件B8-…/记录文件85-…/文件校验失败" and an
infinite re-download loop.  Fix: put the built zip's own SHA-1 at
fileHashs[0] (official values kept after it) and set sizeCompress to the
zip's real byte count; fileHash stays the official unpacked-content digest.

So each seeded row ends up as:
    fileInABC    = 0                      (enters download queue)
    fileHash     = official unpacked SHA-1 (unchanged)
    fileHashs    = [zip_sha1, official... ] (download whitelist, hit-any)
    sizeOriginal = official unpacked size (login re-check length)
    sizeCompress = real .dat byte count   (download progress size)

Rows come from the official full backup (ResConfigLocal.full.bak, resVison
190110) unless the live manifest already carries the row, in which case the
existing row is updated in place.  resVison is bumped by one on any change.

The raw ResData is re-serialized with trim_manifest.serialize and spliced back
into the UnityFS shell (same contract as
tools/apply_asset_manifest_requests_r14.py:346-357).

Contract is the same as trim_manifest.py / apply_asset_manifest_requests_r14.py:
the new bundle goes to STDOUT, diagnostics to STDERR.  No file paths are taken
as arguments, so the caller controls the destination with a shell redirect:

  python -I tools/apply_audio_seed_manifest.py --names Battle.acb,P90.acb \
      > .tmp/ResConfigLocal.new2

Usage:
  python -I tools/apply_audio_seed_manifest.py --names a.acb --dry-run
"""
import argparse
import hashlib
import os
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)

import trim_manifest as tm  # noqa: E402
from dump_manifest import load_resdata  # noqa: E402

CDN = os.path.join(ROOT, "server", "data", "cdn")
LIVE = os.path.join(CDN, "ResConfigLocal")
FULL = os.path.join(CDN, "ResConfigLocal.full.bak")
SEED_DIR = os.path.join(CDN, "android3060")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha1_dashed_file(path):
    """SHA-1 of a file on disk, manifest format XX-XX-... (protocol value)."""
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    d = h.hexdigest().upper()
    return "-".join(d[i:i + 2] for i in range(0, 40, 2))


def get_resdata_object(bundle):
    env = UnityPy.load(bundle)
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                return env, o
        except Exception:
            continue
    if len(monos) == 1:
        return env, monos[0]      # rebuilt shell without TypeTree
    raise SystemExit("shell has no ResData MonoBehaviour")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", default="",
                    help="comma-separated fileNames; omit when --all")
    ap.add_argument("--all", action="store_true",
                    help="seed every audio row of the full backup (same filter "
                         "as gen_audio_dat.audio_rows), minus SRC_MISMATCH rows")
    ap.add_argument("--exclude", default="",
                    help="comma-separated fileNames to skip")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.all:
        sys.path.insert(0, BASE)
        from gen_audio_dat import SRC_MISMATCH, audio_rows
        rows = audio_rows(FULL)
        want = [r["fileName"] for r in rows if r["fileName"] not in SRC_MISMATCH]
        skipped = [r["fileName"] for r in rows if r["fileName"] in SRC_MISMATCH]
        log("--all: %d candidate row(s), skipping %d source-mismatch row(s): %s"
            % (len(want), len(skipped), sorted(skipped)))
    elif a.names:
        want = [n.strip() for n in a.names.split(",") if n.strip()]
    else:
        raise SystemExit("pass --names or --all")
    if any(os.sep in n or "/" in n or "\\" in n or n in (".", "..") for n in want):
        raise SystemExit("--names takes bare file names only")
    if a.exclude:
        skip = {n.strip() for n in a.exclude.split(",") if n.strip()}
        before = len(want)
        want = [n for n in want if n not in skip]
        log("--exclude: dropped %d row(s)" % (before - len(want)))

    live_raw = load_resdata(LIVE)
    head, sc, lists, enc, tail_off = tm.parse(live_raw)
    full_raw = load_resdata(FULL)
    _fh, _fsc, flists, _fe, _ft = tm.parse(full_raw)

    by_name = {r["fileName"]: r for r in flists["bytes"]}
    missing = [n for n in want if n not in by_name]
    if missing:
        raise SystemExit("not in full backup: %s" % missing)

    existing = {r["fileName"]: r for r in lists["bytes"]}
    log("live: resVison=%s Base=%d Add=%d bytes=%d"
        % (sc["resVison"], len(lists["Base"]), len(lists["Add"]), len(lists["bytes"])))

    added = 0
    updated = 0
    for n in want:
        src_zip = os.path.join(SEED_DIR, by_name[n]["resname"] + ".dat")
        if not os.path.exists(src_zip):
            raise SystemExit("seed .dat missing (run gen_audio_dat.py first): %s" % src_zip)
        zip_sha = sha1_dashed_file(src_zip)
        zip_size = os.path.getsize(src_zip)
        row = existing.get(n)
        if row is None:
            row = dict(by_name[n])
            row["fileInABC"] = 0
            row["fileHashs"] = [zip_sha] + list(row["fileHashs"])
            row["sizeCompress"] = zip_size
            lists["bytes"].append(row)
            added += 1
            log("add bytes row %-24s zip_sha1=%s zip_size=%d"
                % (n, zip_sha, zip_size))
            continue
        if row.get("fileHashs") and row["fileHashs"][0] == zip_sha \
                and row["sizeCompress"] == zip_size:
            log("already seeded, skip: %s" % n)
            continue
        row["fileHashs"] = [zip_sha] + [h for h in row["fileHashs"] if h != zip_sha]
        row["sizeCompress"] = zip_size
        row["fileInABC"] = 0
        updated += 1
        log("update bytes row %-24s zip_sha1=%s zip_size=%d"
            % (n, zip_sha, zip_size))

    if added == 0 and updated == 0:
        log("nothing changed; resVison unchanged (%s)" % sc["resVison"])
    else:
        old_v = int(sc["resVison"])
        sc["resVison"] = str(old_v + 1)
        log("resVison: %d -> %s" % (old_v, sc["resVison"]))

    new_raw = tm.serialize(head, sc, lists, enc) + live_raw[tail_off:]
    log("resdata: %d -> %d bytes (tail %d)"
        % (len(live_raw), len(new_raw), len(live_raw) - tail_off))

    # re-parse what we just built, before touching the shell
    _h2, sc2, l2, _e2, t2 = tm.parse(new_raw)
    if sc2["resVison"] != sc["resVison"]:
        raise SystemExit("resVison roundtrip mismatch")
    if len(l2["bytes"]) != len(lists["bytes"]):
        raise SystemExit("bytes row count roundtrip mismatch")
    bad = [r["fileName"] for r in l2["bytes"] if r["fileInABC"] != 0]
    if bad:
        raise SystemExit("fileInABC not 0: %s" % bad)
    if t2 != len(new_raw):
        raise SystemExit("trailing bytes after re-serialize: %d" % (len(new_raw) - t2))
    log("roundtrip ok: Base=%d Add=%d bytes=%d fileInABC all 0"
        % (len(l2["Base"]), len(l2["Add"]), len(l2["bytes"])))

    if a.dry_run:
        log("dry-run: nothing emitted")
        return 0

    env, target = get_resdata_object(LIVE)
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    log("emitted: %d bytes" % len(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
