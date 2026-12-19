"""Static gate for the audio download seed (re-runnable, no device needed).

Checks, in order:
  1. the live manifest carries exactly --expect `bytes` rows, and every one of
     them has fileInABC == 0 (only those rows enter the client download queue,
     tools/_ddfb_dis.txt:284-309);
  2. for every row, <cdn>/android3060/<resname>.dat is a zip with exactly two
     entries [<fileName>, <fileName>.bytes]; both are real raw audio payloads
     with length == sizeOriginal (the 190307 recipe replaced the client's
     historical zero-filled `.bytes` placeholder);
  3. the real entry's size/SHA-1 match the row's fileHash (unpacked-content
     digest), and the bare <resname> file matches fileHash too;
  4. R2 (2026-11-17 实机定案): fileHashs[0] == SHA-1 of the .dat FILE ITSELF
     and sizeCompress == .dat byte count.  The client hashes the downloaded
     file and requires a fileHashs[] hit (hit-any,
     tools/_cfee_dis.txt ResCenter::CompareFileExEx) before unpacking.
  5. duplicate fileName / resname guard.

Exit code 0 = all rows pass; 1 = at least one failure.

Usage:
  python -I tools/verify_audio_seed.py --expect 4
  python -I tools/verify_audio_seed.py --expect 4 --manifest server/data/cdn/ResConfigLocal
"""
import argparse
import hashlib
import os
import sys
import zipfile

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
sys.path.insert(0, BASE)

import dump_manifest as dm  # noqa: E402
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha1_dashed_bytes(path):
    """SHA-1 of a file, manifest format XX-XX-... (protocol value)."""
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    d = h.hexdigest().upper()
    return "-".join(d[i:i + 2] for i in range(0, 40, 2))


def check_row(row, cdn_dir, errs):
    fn = row["fileName"]
    resname = row["resname"]
    size_orig = row["sizeOriginal"]
    want_hash = row["fileHash"]
    bare = os.path.join(cdn_dir, resname)
    dat = os.path.join(cdn_dir, resname + ".dat")
    tag = fn

    if row["fileInABC"] != 0:
        errs.append("%s: fileInABC=%d (must be 0)" % (tag, row["fileInABC"]))

    if not os.path.exists(bare):
        errs.append("%s: bare file missing (%s)" % (tag, resname))
    else:
        if os.path.getsize(bare) != size_orig:
            errs.append("%s: bare size %d != sizeOriginal %d"
                        % (tag, os.path.getsize(bare), size_orig))
        got = sha1_dashed_bytes(bare)
        if got != want_hash:
            errs.append("%s: bare sha1 %s != manifest fileHash %s"
                        % (tag, got, want_hash))

    if not os.path.exists(dat):
        errs.append("%s: .dat missing (%s.dat)" % (tag, resname))
        return

    # R2: the client hashes the .dat FILE ITSELF against the fileHashs[]
    # whitelist (hit-any) and uses sizeCompress as the download size, so both
    # must match the on-disk zip exactly.
    dat_sha = sha1_dashed_bytes(dat)
    dat_size = os.path.getsize(dat)
    if not row.get("fileHashs"):
        errs.append("%s: fileHashs empty" % tag)
    elif row["fileHashs"][0] != dat_sha:
        errs.append("%s: fileHashs[0] %s != .dat sha1 %s"
                    % (tag, row["fileHashs"][0], dat_sha))
    if row["sizeCompress"] != dat_size:
        errs.append("%s: sizeCompress %d != .dat bytes %d"
                    % (tag, row["sizeCompress"], dat_size))
    if dat_sha not in row.get("fileHashs", []):
        errs.append("%s: .dat sha1 not in fileHashs whitelist" % tag)

    try:
        with zipfile.ZipFile(dat) as z:
            names = z.namelist()
            if names != [fn, fn + ".bytes"]:
                errs.append("%s: .dat entries %r != expected 2 entries"
                            % (tag, names))
                return
            info_real = z.getinfo(fn)
            info_bytes = z.getinfo(fn + ".bytes")
            if info_real.file_size != size_orig:
                errs.append("%s: zip real entry size %d != sizeOriginal %d"
                            % (tag, info_real.file_size, size_orig))
            with z.open(fn) as f:
                h = hashlib.sha1()
                n = 0
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
                    n += len(chunk)
            got = "-".join(h.hexdigest().upper()[i:i + 2] for i in range(0, 40, 2))
            if got != want_hash:
                errs.append("%s: zip real entry sha1 %s != manifest fileHash %s"
                            % (tag, got, want_hash))
            if n != size_orig:
                errs.append("%s: zip real entry read %d bytes != %d"
                            % (tag, n, size_orig))
            if info_bytes.file_size != size_orig:
                errs.append("%s: .bytes entry size %d != sizeOriginal %d"
                            % (tag, info_bytes.file_size, size_orig))
            with z.open(fn + ".bytes") as f:
                h = hashlib.sha1()
                n = 0
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
                    n += len(chunk)
            got = "-".join(h.hexdigest().upper()[i:i + 2] for i in range(0, 40, 2))
            if got != want_hash:
                errs.append("%s: .bytes entry sha1 %s != manifest fileHash %s"
                            % (tag, got, want_hash))
            if n != size_orig:
                errs.append("%s: .bytes entry read %d bytes != %d"
                            % (tag, n, size_orig))
    except zipfile.BadZipFile as e:
        errs.append("%s: .dat is not a valid zip (%s)" % (tag, e))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", type=int, required=True)
    ap.add_argument("--manifest", default=os.path.join(ROOT, "server", "data",
                                                       "cdn", "ResConfigLocal"))
    ap.add_argument("--cdn-dir", default=os.path.join(ROOT, "server", "data",
                                                      "cdn", "android3060"))
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    raw = dm.load_resdata(a.manifest)
    _h, sc, lists, _e, tail = tm.parse(raw)
    rows = lists["bytes"]
    errs = []

    log("manifest %s: resVison=%s Base=%d Add=%d bytes=%d"
        % (os.path.basename(a.manifest), sc["resVison"], len(lists["Base"]),
           len(lists["Add"]), len(rows)))
    if len(rows) != a.expect:
        errs.append("bytes row count %d != --expect %d" % (len(rows), a.expect))

    seen_fn, seen_res = set(), set()
    for r in rows:
        if r["fileName"] in seen_fn:
            errs.append("duplicate fileName %s" % r["fileName"])
        if r["resname"] in seen_res:
            errs.append("duplicate resname %s" % r["resname"])
        seen_fn.add(r["fileName"])
        seen_res.add(r["resname"])
        if a.verbose:
            log("  check %s (%d B, fileHashs=%d, sizeCompress=%d)"
                % (r["fileName"], r["sizeOriginal"], len(r.get("fileHashs") or []),
                   r["sizeCompress"]))
        check_row(r, a.cdn_dir, errs)

    for e in errs:
        print("FAIL " + e)
    if errs:
        log("%d failure(s) over %d row(s)" % (len(errs), len(rows)))
        return 1
    log("OK: %d row(s) verified (bytes rows=%d, fileInABC=0, fileHashs[0]==zip "
        "sha1, sizeCompress==zip bytes, zip 2-entry, both entries are raw audio "
        "with sha1/size == manifest fileHash/sizeOriginal)" % (len(rows), len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
