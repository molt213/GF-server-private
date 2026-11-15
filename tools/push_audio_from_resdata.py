#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Push the audio bundles listed in tools/resdata_mono.bin into New/.

Why this script exists
----------------------
tools/push_audio_all.py depended on .tmp/audio_fix (manifest + voice_plan +
audio_stage), which has been deleted.  The only surviving authoritative list
is tools/resdata_mono.bin -- the raw ResData object (15,467,448 bytes) whose
bytesData list carries, per entry:

    fileName      e.g. "BGM_ev2412_tranquility.acb", "Ezaki.acb"
    resname       e.g. "<hash>BGMev2412tranquilityacb3060"
    fileHash      SHA-1 content hash, dashed upper-case
    sizeOriginal  plain byte size

Source files live at server/data/cdn/android3060/<resname>.  The target name
on the device is ALWAYS fileName -- the client looks New/<fileName> up by the
manifest name, so resname must never leak into the device directory name.

Hard rule: this tool never produces a *.acb.bytes (or any *.bytes) file.
Sources are streamed straight from server/data/cdn into the tar batch under
their fileName, so no derived file is ever written locally or on device.  The
same defence-in-depth guards as push_audio_all.py:485-486 are applied: a
target whose name ends in .bytes is rejected during validation and again
immediately before it is packed/pushed.

Integrity
---------
Every entry is checked before it is queued: size == sizeOriginal and
SHA-1 == fileHash (dashes stripped, upper-case).  The check is repeated right
before the file enters a tar batch, so a source that changed mid-run is
dropped instead of pushed.  Mismatching entries are recorded, never pushed.

NOTE ON THE DIGEST: the manifest's fileHash is the game's own SHA-1
content-hash protocol value, not a security primitive.  Reproducing it is the
only thing that makes the client's verification agree with us; substituting
SHA-256 would reject every file.  hashlib.new(HASH_NAME) below is used solely
for that compatibility check.

Push skeleton (same shape as push_audio_all.py:270-340 / :559-667)
------------------------------------------------------------------
1. `adb shell ls -l <root>` once; files already present at the expected size
   are skipped (a small deterministic sample is SHA-1-checked on device).
2. Everything else is packed into tar batches, pushed to /data/local/tmp,
   extracted in <root> with tar, and the tar is deleted.
3. The whole directory is listed again and every size re-verified; an entry
   only reaches push_ok.log after that post-check.  A failed batch falls back
   to per-file `adb push`.

Usage
-----
    python -I tools/push_audio_from_resdata.py --dry-run
    python -I tools/push_audio_from_resdata.py --dry-run --limit 5
    python -I tools/push_audio_from_resdata.py --serial a414a916
    python -I tools/push_audio_from_resdata.py --serial a414a916 --limit 20

--dry-run validates everything locally (full SHA-1) and never starts adb.
--limit N pushes at most N files (after validation and same-size skips), in
manifest order -- a trial run before the full 2.9 GB.

Exit status: 0 when no entry failed (missing sources are reported separately
and do not fail the run), 1 when at least one present source failed
validation or post-verify, 2 on a structural input error.
"""

import argparse
import collections
import hashlib
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

DEFAULT_TOOLS = r"D:\claude\gf\gfserver\tools"
DEFAULT_RESDATA = os.path.join(DEFAULT_TOOLS, "resdata_mono.bin")
DEFAULT_CDN = r"D:\claude\gf\gfserver\server\data\cdn\android3060"
DEFAULT_ADB = r"D:\android-sdk\platform-tools\adb.exe"
DEFAULT_ROOT = ("/sdcard/Android/data/com.sunborn.girlsfrontline.cn/"
                "files/Android/New")

# Explicit absolute log paths: no ".." and no untrusted component is ever
# composed into a log path.
LOG_ROOT = r"D:\claude\gf\gfserver\.tmp\r22\logs"
LOG_PATHS = {
    "ok": pathlib.Path(
        r"D:\claude\gf\gfserver\.tmp\r22\logs\push_ok.log"),
    "skip": pathlib.Path(
        r"D:\claude\gf\gfserver\.tmp\r22\logs\push_skip.log"),
    "fail": pathlib.Path(
        r"D:\claude\gf\gfserver\.tmp\r22\logs\push_fail.log"),
    "missing": pathlib.Path(
        r"D:\claude\gf\gfserver\.tmp\r22\logs\push_missing.log"),
}

EXPECTED_TOTAL = 1063

# The manifest's content hash is SHA-1; see the module docstring.
HASH_NAME = "sha1"

# Same character contract push_audio_all.py:74 enforces.  Verified against
# all 1063 manifest fileNames: 0 rejects, max length 45.
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()&-]*$")
RESNAME_RE = re.compile(r"^[A-Za-z0-9]+$")
BATCH_FILE_RE = re.compile(r"^batch_\d{3}\.tar$")
LS_RE = re.compile(
    r"^\S+\s+.*?(?P<size>\d+)\s+"
    r"(?:\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?"
    r"|\w{3}\s+\d+\s+\d{2}:\d{2})\s+"
    r"(?P<name>.+?)\s*$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def fatal(msg):
    print("FATAL: %s" % msg, file=sys.stderr, flush=True)
    raise SystemExit(2)


def normalize_hash(value):
    return (value or "").replace("-", "").replace(" ", "").upper()


def sha1_file(path, chunk=1 << 20):
    """SHA-1 of a file; matches the manifest's fileHash protocol field."""
    h = hashlib.new(HASH_NAME)
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest().upper()


# ------------------------------------------------------------- names/paths
def safe_name(name):
    """Validate a single file name; no separators, no dot components."""
    if not name or name in (".", ".."):
        raise ValueError("empty or dot path component: %r" % name)
    if "/" in name or "\\" in name:
        raise ValueError("path separator in name: %r" % name)
    if not SAFE_NAME_RE.match(name):
        raise ValueError("unsupported character in name: %r" % name)
    return name


def assert_not_bytes(name):
    """Never create a *.bytes target (push_audio_all.py:485-486 rule)."""
    if name.lower().endswith(".bytes"):
        raise ValueError("refusing to create a .bytes target: %r" % name)
    return name


def safe_source_path(cdn, resname):
    """Join a validated resname under cdn and prove the result stays inside."""
    if not RESNAME_RE.match(resname or ""):
        raise ValueError("unexpected resname: %r" % resname)
    base = os.path.abspath(cdn)
    path = os.path.abspath(os.path.join(base, resname))
    if os.path.commonpath([base, path]) != base:
        raise ValueError("source path escapes cdn: %r" % resname)
    return path


def safe_device_path(root, name):
    safe_name(name)
    if not root.startswith("/"):
        raise ValueError("device root must be absolute: %r" % root)
    if ".." in root.split("/"):
        raise ValueError("device root contains '..': %r" % root)
    return root.rstrip("/") + "/" + name


def batch_tar_path(workdir, number):
    """Resolve batch_<nnn>.tar under workdir; reject anything else."""
    name = "batch_%03d.tar" % number
    if not BATCH_FILE_RE.match(name):
        raise ValueError("bad batch name: %r" % name)
    base = os.path.abspath(workdir)
    path = os.path.abspath(os.path.join(base, name))
    if os.path.commonpath([base, path]) != base:
        raise ValueError("batch path escapes workdir: %r" % path)
    return path


# ----------------------------------------------------------------- ResData
def load_bytes_list(path, tools_dir):
    """Parse tools/resdata_mono.bin exactly like trim_manifest.parse().

    The file is an uncompressed raw ResData object, head layout validated by
    trim_manifest.py:143-177 -- no UnityPy unwrapping is needed here.
    """
    if os.path.isdir(tools_dir) and tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    try:
        import trim_manifest as tm
    except Exception as exc:
        fatal("cannot import trim_manifest from %s: %s" % (tools_dir, exc))
    if not os.path.isfile(path):
        fatal("resdata not found: %s" % path)
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as exc:
        fatal("cannot read %s: %s" % (path, exc))
    try:
        _head, sc, lists, _enc, tail_off = tm.parse(raw)
    except Exception as exc:
        fatal("trim_manifest.parse failed on %s: %s" % (path, exc))
    if not (0 < tail_off <= len(raw)):
        fatal("implausible tail offset %d/%d" % (tail_off, len(raw)))
    bytes_list = lists.get("bytes") or []
    log("resdata %s: %d bytes, resVison=%r, bytesData=%d, tail_off=%d"
        % (path, len(raw), sc.get("resVison"), len(bytes_list), tail_off))
    if not bytes_list:
        fatal("resdata has an empty bytesData list")
    if len(bytes_list) != EXPECTED_TOTAL:
        log("WARN: bytesData has %d entries, expected %d"
            % (len(bytes_list), EXPECTED_TOTAL))
    return sc, bytes_list, tm


def build_items(bytes_list, cdn):
    by_name = {}
    items = []
    for idx, raw in enumerate(bytes_list):
        name = raw.get("fileName") or ""
        resname = raw.get("resname") or ""
        if not name:
            fatal("manifest entry #%d has empty fileName" % idx)
        if name in by_name:
            fatal("manifest duplicates fileName %r" % name)
        by_name[name] = raw
        items.append({
            "idx": idx,
            "name": name,
            "resname": resname,
            "size": int(raw.get("sizeOriginal") or 0),
            "sha1": normalize_hash(raw.get("fileHash")),
            "ext": (os.path.splitext(name)[1].lower() or "(none)"),
            "src": None,
        })
    if not os.path.isdir(cdn):
        fatal("cdn directory not found: %s" % cdn)
    return items


def verify_item(it):
    """Re-check size and SHA-1 of one source; return error string or None."""
    src = it["src"]
    try:
        actual_size = os.path.getsize(src)
    except OSError as exc:
        return "source-unreadable:%s" % exc
    if actual_size != it["size"]:
        return "size-mismatch expected=%d actual=%d" % (it["size"],
                                                        actual_size)
    actual_sha1 = sha1_file(src)
    if actual_sha1 != it["sha1"]:
        return "sha1-mismatch expected=%s actual=%s" % (it["sha1"],
                                                        actual_sha1)
    return None


def validate_all(items, cdn):
    """Return (validated, missing, invalid) after full local validation."""
    validated, missing, invalid = [], [], {}
    for pos, it in enumerate(items, 1):
        name = it["name"]
        err = None
        try:
            safe_name(name)
            # Mirrors push_audio_all.py:485-486: no *.bytes target, ever.
            assert_not_bytes(name)
        except ValueError as exc:
            err = "illegal-target-name:%s" % exc
        src = None
        if err is None:
            try:
                src = safe_source_path(cdn, it["resname"])
            except ValueError as exc:
                err = "bad-resname:%s" % exc
        if err is None and not os.path.isfile(src):
            it["reason"] = "source-missing:%s" % it["resname"]
            missing.append(it)
            continue
        if err is None:
            it["src"] = src
            err = verify_item(it)
        if err:
            invalid[name] = err
        else:
            validated.append(it)
        if pos % 200 == 0:
            log("verify %d/%d (ok=%d missing=%d invalid=%d)"
                % (pos, len(items), len(validated), len(missing), len(invalid)))
    return validated, missing, invalid


# ------------------------------------------------------------------- adb
class Adb:
    def __init__(self, path, serial):
        self.path = path
        self.serial = serial

    def run(self, args, timeout=1800):
        cmd = [self.path]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += list(args)
        try:
            return subprocess.run(cmd, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, encoding="utf-8",
                                  errors="replace", timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return subprocess.CompletedProcess(cmd, 255, "", str(exc))

    def shell(self, command, timeout=1800):
        return self.run(["shell", command], timeout)


def parse_ls(out):
    remote = {}
    for line in (out or "").splitlines():
        m = LS_RE.match(line)
        if m:
            remote[m.group("name")] = int(m.group("size"))
    return remote


def pick_samples(count, sample):
    if sample <= 0 or count <= 0:
        return []
    if sample >= count:
        return list(range(count))
    if sample == 1:
        return [0]
    return sorted({int(round(i * (count - 1) / (sample - 1)))
                   for i in range(sample)})


def make_batches(items, max_bytes, max_count):
    batch, size = [], 0
    for it in items:
        if batch and (size + it["size"] > max_bytes
                      or len(batch) >= max_count):
            yield batch
            batch, size = [], 0
        batch.append(it)
        size += it["size"]
    if batch:
        yield batch


def push_batch(adb, root, batch, workdir, number, timeout, cdn):
    """tar -> adb push -> on-device extract, source read straight from cdn."""
    tarpath = batch_tar_path(workdir, number)
    remote_tar = "/data/local/tmp/gf_audio_resdata_%d_%03d.tar" % (
        os.getpid(), number)
    cdn_abs = os.path.abspath(cdn)
    try:
        try:
            with tarfile.open(tarpath, "w", format=tarfile.USTAR_FORMAT) as tf:
                for it in batch:
                    src = os.path.abspath(it["src"])
                    if os.path.commonpath([cdn_abs, src]) != cdn_abs:
                        raise ValueError("source escapes cdn: %r" % src)
                    # Belt and braces: no derived name is used for the tar
                    # member, and a .bytes name can never be packed.
                    arcname = assert_not_bytes(safe_name(it["name"]))
                    tf.add(src, arcname=arcname, recursive=False)
        except Exception as exc:
            return False, "tar build failed: %s" % exc
        r = adb.run(["push", tarpath, remote_tar], timeout)
        if r.returncode != 0:
            return False, "adb push tar failed: %s" % (
                (r.stderr or r.stdout).strip()[:300])
        r = adb.shell("cd %s && tar -xf %s"
                      % (shlex.quote(root), shlex.quote(remote_tar)), timeout)
        adb.shell("rm -f %s" % shlex.quote(remote_tar), 60)
        if r.returncode != 0:
            return False, "on-device tar failed: %s" % (
                (r.stderr or r.stdout).strip()[:300])
        return True, None
    finally:
        try:
            os.unlink(tarpath)
        except OSError:
            pass


def push_individually(adb, root, batch, timeout, errors, cdn):
    cdn_abs = os.path.abspath(cdn)
    for it in batch:
        try:
            src = os.path.abspath(it["src"])
            if os.path.commonpath([cdn_abs, src]) != cdn_abs:
                raise ValueError("source escapes cdn: %r" % src)
            dest = safe_device_path(root, assert_not_bytes(it["name"]))
        except ValueError as exc:
            errors[it["name"]] = str(exc)
            continue
        r = adb.run(["push", src, dest], timeout)
        if r.returncode != 0:
            errors[it["name"]] = "adb push failed: %s" % (
                (r.stderr or r.stdout).strip()[:300])


# ------------------------------------------------------------------ logs
def render_log(head, columns, rows):
    out = [head.rstrip("\n"), "# " + "\t".join(columns)]
    out.extend("\t".join(str(x) for x in row) for row in rows)
    return "\n".join(out) + "\n"


def write_logs(items, state, reason, mode, root, missing):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    head = "# push_audio_from_resdata mode=%s time=%s root=%s\n" % (
        mode, stamp, root)
    missing_names = {it["name"] for it in missing}

    ok_rows, skip_rows, fail_rows = [], [], []
    for it in items:
        if it["name"] in missing_names:
            continue
        st = state.get(it["name"])
        if st == "ok":
            ok_rows.append((it["name"], it["ext"], it["size"],
                            it["sha1"], it["src"]))
        elif st == "skip":
            skip_rows.append((it["name"], it["ext"], it["size"],
                              reason.get(it["name"], "")))
        else:
            fail_rows.append((it["name"], it["ext"], it["size"],
                              reason.get(it["name"], "unknown")))
    missing_rows = [(it["name"], it["ext"], it["size"],
                     reason.get(it["name"], it["reason"]))
                    for it in missing]

    os.makedirs(LOG_ROOT, exist_ok=True)
    paths = []
    for kind, cols, rows in (
            ("ok", ("name", "ext", "size", "sha1", "source"), ok_rows),
            ("skip", ("name", "ext", "size", "reason"), skip_rows),
            ("fail", ("name", "ext", "size", "reason"), fail_rows),
            ("missing", ("name", "ext", "size", "reason"), missing_rows)):
        path = LOG_PATHS[kind]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_log(head, cols, rows), encoding="utf-8",
                        newline="\n")
        paths.append(str(path))
    return paths


def print_summary(mode, items, state, missing, invalid, validated,
                  total_bytes):
    classes = collections.Counter(it["ext"] for it in items)
    print("[%s] entries=%d classes=%s" % (
        mode, len(items),
        ",".join("%s:%d" % kv for kv in sorted(classes.items()))),
        flush=True)
    missing_names = {it["name"] for it in missing}
    ok = sum(1 for it in items if state.get(it["name"]) == "ok")
    skip = sum(1 for it in items if state.get(it["name"]) == "skip")
    fail = sum(1 for it in items
               if it["name"] not in missing_names
               and state.get(it["name"]) not in ("ok", "skip"))
    print("[%s] matched=%d missing=%d invalid=%d totalBytes=%d "
          "ok=%d skip=%d fail=%d"
          % (mode, len(validated), len(missing), len(invalid),
             total_bytes, ok, skip, fail), flush=True)
    return fail


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Push the audio bundles listed in tools/resdata_mono.bin "
                    "into the client's persist New/ directory, naming every "
                    "target after its manifest fileName.  Never creates "
                    "*.acb.bytes.")
    ap.add_argument("--resdata", default=DEFAULT_RESDATA,
                    help="raw ResData object (tools/resdata_mono.bin)")
    ap.add_argument("--tools", default=DEFAULT_TOOLS,
                    help="directory containing trim_manifest.py")
    ap.add_argument("--cdn", default=DEFAULT_CDN,
                    help="directory holding <resname> source files")
    ap.add_argument("--root", default=DEFAULT_ROOT,
                    help="device-side New/ directory")
    ap.add_argument("--serial", help="adb serial, e.g. a414a916")
    ap.add_argument("--adb", default=DEFAULT_ADB)
    ap.add_argument("--dry-run", action="store_true",
                    help="validate locally only; never starts adb")
    ap.add_argument("--limit", type=int, default=None,
                    help="push at most N files (after validation and "
                         "same-size skips), in manifest order")
    ap.add_argument("--batch-bytes", type=int, default=256 * 1024 * 1024)
    ap.add_argument("--batch-count", type=int, default=200)
    ap.add_argument("--sha1-sample", type=int, default=8,
                    help="number of same-size skips to hash-check on device "
                         "(0 disables)")
    a = ap.parse_args(argv)

    if not a.dry_run and not a.serial:
        ap.error("--serial is required unless --dry-run is used")
    if a.batch_bytes <= 0 or a.batch_count <= 0:
        ap.error("--batch-bytes and --batch-count must be positive")
    if a.limit is not None and a.limit < 0:
        ap.error("--limit must be >= 0")
    try:
        safe_name("probe.acb")
        if not a.root.startswith("/") or ".." in a.root.split("/"):
            raise ValueError("device root must be absolute without '..'")
    except ValueError as exc:
        ap.error(str(exc))

    os.makedirs(LOG_ROOT, exist_ok=True)

    _sc, bytes_list, _tm = load_bytes_list(a.resdata, a.tools)
    items = build_items(bytes_list, a.cdn)
    log("target names: all %d come from bytesData.fileName; resname is only "
        "the local source name" % len(items))

    validated, missing, invalid = validate_all(items, a.cdn)
    total_bytes = sum(it["size"] for it in validated)
    log("local validation: matched=%d missing=%d invalid=%d totalBytes=%d "
        "(%.3f GB)" % (len(validated), len(missing), len(invalid),
                       total_bytes, total_bytes / float(1024 ** 3)))
    for it in missing:
        log("  missing: %s (resname=%s)" % (it["name"], it["resname"]))
    for name, err in list(invalid.items())[:10]:
        log("  invalid: %s: %s" % (name, err))

    state, reason = {}, {}
    for name, err in invalid.items():
        state[name] = "fail"
        reason[name] = err

    if a.dry_run:
        for it in validated:
            state[it["name"]] = "ok"
            reason[it["name"]] = "dry-run:size+sha1-ok"
        would = len(validated) if a.limit is None else min(len(validated),
                                                          a.limit)
        ok = print_summary("dry-run", items, state, missing, invalid,
                           validated, total_bytes)
        dry_ok = (ok == 0)
        print("[dry-run] would-push=%d limit=%s dryRunOk=%s"
              % (would, a.limit, str(dry_ok).lower()), flush=True)
        paths = write_logs(items, state, reason, "dry-run", a.root, missing)
        log("logs: %s" % ", ".join(paths))
        return 0 if dry_ok else 1

    # ---------------------------------------------------------- real run
    adb_path = a.adb
    if not os.path.isfile(adb_path):
        alt = shutil.which("adb")
        if not alt:
            fatal("adb not found: %s" % adb_path)
        adb_path = alt
    adb = Adb(adb_path, a.serial)
    r = adb.run(["get-state"], 30)
    if r.returncode != 0 or r.stdout.strip() != "device":
        fatal("device not ready (serial=%s): %s"
              % (a.serial, (r.stderr or r.stdout).strip()))
    log("device ready: %s" % a.serial)

    quoted_root = shlex.quote(a.root)
    r = adb.shell("ls -l %s" % quoted_root, 180)
    if r.returncode != 0:
        log("target listing failed, creating dir: %s"
            % (r.stderr or r.stdout).strip()[:200])
        adb.shell("mkdir -p %s" % quoted_root, 60)
        r = adb.shell("ls -l %s" % quoted_root, 180)
        if r.returncode != 0:
            fatal("cannot list target root %s: %s"
                  % (a.root, (r.stderr or r.stdout).strip()[:300]))
    remote = parse_ls(r.stdout)
    log("device listing: %d files under %s" % (len(remote), a.root))

    pending = []
    for it in validated:
        rsize = remote.get(it["name"])
        if rsize is not None and rsize == it["size"]:
            state[it["name"]] = "skip"
            reason[it["name"]] = "already-present-same-size"
        else:
            pending.append(it)

    skips = [it for it in validated if state.get(it["name"]) == "skip"]
    if a.sha1_sample and skips:
        sample_items = [skips[i] for i in pick_samples(len(skips),
                                                       a.sha1_sample)]
        cmd = "sha1sum " + " ".join(
            shlex.quote(safe_device_path(a.root, it["name"]))
            for it in sample_items)
        r = adb.shell(cmd, 600)
        if r.returncode != 0:
            log("WARN: device sha1sum failed; skip spot-check kept: %s"
                % (r.stderr or r.stdout).strip()[:200])
        else:
            got = {}
            for line in r.stdout.splitlines():
                parts = line.split(None, 1)
                if len(parts) == 2:
                    got[os.path.basename(parts[1].strip())] = parts[0].upper()
            for it in sample_items:
                name = it["name"]
                h = got.get(name)
                if h is None:
                    log("WARN: sha1sum missing %r; will re-push" % name)
                    state.pop(name, None)
                    reason.pop(name, None)
                    pending.append(it)
                elif h != it["sha1"]:
                    log("sha1 mismatch on device, will re-push: %s" % name)
                    state.pop(name, None)
                    reason.pop(name, None)
                    pending.append(it)
                else:
                    reason[name] = "already-present-same-size+sha1-ok"
        log("device sha1 spot-check: %d sampled" % len(sample_items))

    pending.sort(key=lambda x: x["idx"])
    not_pushed = set()
    if a.limit is not None and len(pending) > a.limit:
        for it in pending[a.limit:]:
            state[it["name"]] = "skip"
            reason[it["name"]] = "limit:%d-not-pushed" % a.limit
            not_pushed.add(it["name"])
        log("limit=%d: %d validated files left unpushed"
            % (a.limit, len(pending) - a.limit))
        pending = pending[:a.limit]

    # Re-verify every file immediately before it is packed: a source that
    # changed after the first pass is dropped, not pushed.
    good = []
    for it in pending:
        err = verify_item(it)
        if err:
            state[it["name"]] = "fail"
            reason[it["name"]] = "pre-push-" + err
        else:
            good.append(it)
    pending = good

    errors = {}
    if pending:
        workdir = tempfile.mkdtemp(prefix=".tarwork_", dir=LOG_ROOT)
        try:
            batches = list(make_batches(pending, a.batch_bytes,
                                        a.batch_count))
            log("pushing %d files in %d batch(es)" % (len(pending),
                                                      len(batches)))
            for bn, batch in enumerate(batches, 1):
                nbytes = sum(it["size"] for it in batch)
                log("batch %d/%d: %d files, %d bytes"
                    % (bn, len(batches), len(batch), nbytes))
                ok, err = push_batch(adb, a.root, batch, workdir, bn, 3600,
                                     a.cdn)
                if ok:
                    log("batch %d extracted" % bn)
                else:
                    log("WARN batch %d failed (%s); per-file fallback"
                        % (bn, err))
                    push_individually(adb, a.root, batch, 1800, errors,
                                      a.cdn)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    else:
        log("nothing to push: all validated files already present")

    r = adb.shell("ls -l %s" % quoted_root, 300)
    remote_after = parse_ls(r.stdout) if r.returncode == 0 else None
    for it in validated:
        name = it["name"]
        if name in not_pushed:
            continue
        if state.get(name) == "fail":
            continue
        if remote_after is None:
            state[name] = "fail"
            reason[name] = "post-verify listing failed"
            continue
        rsize = remote_after.get(name)
        if rsize == it["size"]:
            if state.get(name) == "skip":
                pass
            else:
                state[name] = "ok"
                reason[name] = "pushed+verified"
        else:
            state[name] = "fail"
            reason[name] = errors.get(
                name, "post-verify size=%s expected=%d"
                % (rsize, it["size"]))

    ok = print_summary("push", items, state, missing, invalid, validated,
                       total_bytes)
    paths = write_logs(items, state, reason, "push", a.root, missing)
    log("logs: %s" % ", ".join(paths))
    if ok:
        log("first failures:")
        shown = 0
        for it in items:
            if state.get(it["name"]) == "fail":
                log("  %s: %s" % (it["name"], reason.get(it["name"])))
                shown += 1
                if shown >= 10:
                    break
    return 0 if ok == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
