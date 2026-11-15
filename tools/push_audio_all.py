#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Idempotently push the 1059 audio bundles into the client's persist New/ dir.

Inputs
------
manifest : ResConfigLocal.190246 -- a UnityFS bundle whose ResData
           MonoBehaviour carries the hot-update manifest.  The bytesData list
           is parsed with trim_manifest.parse() (same reader the build tooling
           uses), so field names/semantics stay identical.
plan     : voice_plan.tsv -- 604 lines "source-path<TAB>targetName".
stage    : audio_stage/ -- one <resname>.dat (or bare <resname>) per entry.

Entry classes
-------------
voice    : the 604 entries named by voice_plan.tsv.
nonvoice : the remaining 455 entries (350 .acb + 104 .usm + 1 .acf).
Both are written to New/<fileName>; the script never creates *.acb.bytes.

Integrity
---------
The manifest's fileHash is the game's SHA-1 content hash (dashed upper-case).
It is a protocol compatibility value, not a security primitive, so the check
reuses trim_manifest.sha1_plain() -- the project's single implementation --
instead of introducing a second hash routine.

Every source is checked before use: size == sizeOriginal and
SHA-1 == fileHash (dashes stripped, upper-case).

Idempotency / self-proof
------------------------
* Before pushing, the target directory is listed once with `adb shell ls -l`.
  A file already present with the expected byte size is skipped (a small
  deterministic sample is additionally SHA-1-checked on device).
* Everything else is packed into tar batches, pushed to /data/local/tmp,
  extracted on device with tar, and afterwards the whole directory is listed
  again and every size re-verified -- an entry only reaches push_ok.log after
  that post-check.
* push_ok.log / push_skip.log / push_fail.log are rewritten on every run.
* --dry-run validates everything locally (including full SHA-1) and never
  starts adb.

Exit status: 0 when no entry failed (and, on a real run, nothing is left
unverified); 1 when at least one entry failed; 2 on a structural input error.
"""

import argparse
import os
import pathlib
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

DEFAULT_TOOLS = r"D:\claude\gf\gfserver\tools"
DEFAULT_MANIFEST = r"D:\claude\gf\.tmp\audio_fix\ResConfigLocal.190246"
DEFAULT_PLAN = r"D:\claude\gf\.tmp\audio_fix\voice_plan.tsv"
DEFAULT_STAGE = r"D:\claude\gf\.tmp\audio_stage"
DEFAULT_ADB = r"D:\claude\通用目录\.tools\platform-tools\adb.exe"
DEFAULT_ROOT = ("/sdcard/Android/data/com.sunborn.girlsfrontline.cn/"
                "files/Android/New")
LOG_ROOT = pathlib.Path(r"D:\claude\gf\.tmp\audio9")

EXPECTED_TOTAL = 1059
EXPECTED_VOICE = 604
EXPECTED_NONVOICE = 455

# Every target name in the manifest is covered by this exact character set.
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()&-]*$")
RESNAME_RE = re.compile(r"^[A-Za-z0-9]+$")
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


def safe_name(name):
    """Validate a single file name; no separators, no dot components."""
    if not name or name in (".", ".."):
        raise ValueError("empty or dot path component: %r" % name)
    if "/" in name or "\\" in name:
        raise ValueError("path separator in name: %r" % name)
    if not SAFE_NAME_RE.match(name):
        raise ValueError("unsupported character in name: %r" % name)
    return name


def safe_stage_path(stage, name):
    """Join a validated name under stage and prove the result stays inside."""
    safe_name(name)
    base = os.path.abspath(stage)
    path = os.path.abspath(os.path.join(base, name))
    if os.path.commonpath([base, path]) != base:
        raise ValueError("path escapes stage: %r" % name)
    return path


def safe_device_path(root, name):
    """Join a validated name under an absolute device directory."""
    safe_name(name)
    if not root.startswith("/"):
        raise ValueError("device root must be absolute: %r" % root)
    if ".." in root.split("/"):
        raise ValueError("device root contains '..': %r" % root)
    return root.rstrip("/") + "/" + name


# --------------------------------------------------------------- manifest
def load_manifest_bytes(path, tools_dir):
    if os.path.isdir(tools_dir) and tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    try:
        import trim_manifest as tm
    except Exception as exc:
        fatal("cannot import trim_manifest from %s: %s" % (tools_dir, exc))
    try:
        import UnityPy
    except Exception as exc:
        fatal("cannot import UnityPy: %s" % exc)
    if not os.path.isfile(path):
        fatal("manifest not found: %s" % path)
    try:
        env = UnityPy.load(path)
    except Exception as exc:
        fatal("UnityPy failed on %s: %s" % (path, exc))
    picked = [o for o in env.objects
              if o.type.name == "MonoBehaviour" and o.byte_size > 1_000_000]
    if len(picked) != 1:
        fatal("expected exactly 1 large MonoBehaviour in %s, got %d"
              % (path, len(picked)))
    raw = picked[0].get_raw_data()
    try:
        _head, sc, lists, _enc, tail_off = tm.parse(raw)
    except Exception as exc:
        fatal("trim_manifest.parse failed on ResData: %s" % exc)
    if not (0 < tail_off <= len(raw)):
        fatal("implausible tail offset %d/%d" % (tail_off, len(raw)))
    return sc, lists, tm


def load_plan(path):
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for lineno, line in enumerate(f, 1):
            line = line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) != 2:
                fatal("%s:%d expected 2 tab-separated fields, got %d"
                      % (path, lineno, len(parts)))
            src, dst = parts[0].strip(), parts[1].strip()
            if not src or not dst:
                fatal("%s:%d empty source or target" % (path, lineno))
            rows.append((lineno, src, dst))
    return rows


def build_items(bytes_list, plan_rows):
    if len(bytes_list) != EXPECTED_TOTAL:
        fatal("manifest bytesData has %d entries, expected %d"
              % (len(bytes_list), EXPECTED_TOTAL))
    if len(plan_rows) != EXPECTED_VOICE:
        fatal("voice plan has %d rows, expected %d"
              % (len(plan_rows), EXPECTED_VOICE))

    voice_src = {}
    for lineno, src, dst in plan_rows:
        if dst in voice_src:
            fatal("voice plan line %d duplicates target %r" % (lineno, dst))
        voice_src[dst] = src

    by_name = {}
    for raw in bytes_list:
        name = raw["fileName"]
        if not name:
            fatal("manifest entry with empty fileName")
        if name in by_name:
            fatal("manifest duplicates fileName %r" % name)
        if not RESNAME_RE.match(raw["resname"] or ""):
            fatal("manifest entry %r has unexpected resname %r"
                  % (name, raw["resname"]))
        by_name[name] = raw

    missing = [dst for dst in voice_src if dst not in by_name]
    if missing:
        fatal("%d voice-plan targets are absent from the manifest: %s"
              % (len(missing), ", ".join(missing[:5])))

    items = []
    for idx, raw in enumerate(bytes_list):
        name = raw["fileName"]
        items.append({
            "idx": idx,
            "name": name,
            "resname": raw["resname"],
            "size": int(raw["sizeOriginal"]),
            "sha1": normalize_hash(raw["fileHash"]),
            "group": "voice" if name in voice_src else "nonvoice",
        })
    n_voice = sum(1 for it in items if it["group"] == "voice")
    n_nonvoice = len(items) - n_voice
    if n_voice != EXPECTED_VOICE or n_nonvoice != EXPECTED_NONVOICE:
        fatal("split mismatch: voice=%d nonvoice=%d (expected %d/%d)"
              % (n_voice, n_nonvoice, EXPECTED_VOICE, EXPECTED_NONVOICE))
    return items, voice_src


def resolve_source(item, voice_src, stage):
    """Return (source path, error).  Sources only ever come from `stage`."""
    resname = item["resname"]
    candidates = [resname + ".dat", resname]
    if item["group"] == "voice":
        plan_src = voice_src[item["name"]]
        plan_base = os.path.basename(plan_src)
        if plan_base not in (resname, resname + ".dat"):
            return None, "plan-src-name-mismatch:%s" % plan_base
        plan_dir = os.path.normcase(os.path.realpath(os.path.dirname(plan_src)))
        stage_dir = os.path.normcase(os.path.realpath(stage))
        if plan_dir != stage_dir:
            return None, "plan-src-outside-stage:%s" % plan_src
        if plan_base == resname:
            candidates.reverse()
    for cand in candidates:
        try:
            path = safe_stage_path(stage, cand)
        except ValueError as exc:
            return None, "bad-source-name:%s" % exc
        if os.path.isfile(path):
            return path, None
    return None, "source-missing:%s.dat" % resname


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


def push_batch(adb, root, batch, workdir, number, timeout, stage):
    tarpath = safe_stage_path(workdir, "batch_%03d.tar" % number)
    remote_tar = "/data/local/tmp/gf_audio_push_%d_%03d.tar" % (os.getpid(),
                                                                number)
    stage_abs = os.path.abspath(stage)
    try:
        try:
            with tarfile.open(tarpath, "w", format=tarfile.USTAR_FORMAT) as tf:
                for it in batch:
                    src = os.path.abspath(it["src"])
                    if os.path.commonpath([stage_abs, src]) != stage_abs:
                        raise ValueError("source escapes stage: %r" % src)
                    arcname = os.path.basename(safe_name(it["name"]))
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


def push_individually(adb, root, batch, timeout, errors, stage):
    stage_abs = os.path.abspath(stage)
    for it in batch:
        src = os.path.abspath(it["src"])
        if os.path.commonpath([stage_abs, src]) != stage_abs:
            errors[it["name"]] = "source escapes stage"
            continue
        dest = safe_device_path(root, it["name"])
        r = adb.run(["push", src, dest], timeout)
        if r.returncode != 0:
            errors[it["name"]] = "adb push failed: %s" % (
                (r.stderr or r.stdout).strip()[:300])


# ------------------------------------------------------------------ logs
def render_log(head, columns, rows):
    out = [head.rstrip("\n"), "# " + "\t".join(columns)]
    out.extend("\t".join(str(x) for x in row) for row in rows)
    return "\n".join(out) + "\n"


def write_logs(items, state, reason, mode, root):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    head = "# push_audio_all mode=%s time=%s root=%s\n" % (mode, stamp, root)

    ok_rows, skip_rows, fail_rows = [], [], []
    for it in items:
        st = state.get(it["name"])
        if st == "ok":
            ok_rows.append((it["name"], it["group"], it["size"],
                            it["sha1"], it["src"]))
        elif st == "skip":
            skip_rows.append((it["name"], it["group"], it["size"],
                              reason.get(it["name"], "")))
        else:
            fail_rows.append((it["name"], it["group"], it["size"],
                              reason.get(it["name"], "unknown")))

    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    ok_text = render_log(head, ("name", "group", "size", "sha1", "source"),
                         ok_rows)
    skip_text = render_log(head, ("name", "group", "size", "reason"),
                           skip_rows)
    fail_text = render_log(head, ("name", "group", "size", "reason"),
                           fail_rows)
    LOG_ROOT.joinpath("push_ok.log").write_text(ok_text, encoding="utf-8",
                                                newline="\n")
    LOG_ROOT.joinpath("push_skip.log").write_text(skip_text,
                                                  encoding="utf-8",
                                                  newline="\n")
    LOG_ROOT.joinpath("push_fail.log").write_text(fail_text,
                                                  encoding="utf-8",
                                                  newline="\n")

    paths = [LOG_ROOT.joinpath("push_ok.log"),
             LOG_ROOT.joinpath("push_skip.log"),
             LOG_ROOT.joinpath("push_fail.log")]
    return paths, len(ok_rows), len(skip_rows), len(fail_rows)


def print_summary(mode, items, state):
    fail_total = 0
    for group in ("nonvoice", "voice"):
        sel = [it for it in items if it["group"] == group]
        ok = sum(1 for it in sel if state.get(it["name"]) == "ok")
        skip = sum(1 for it in sel if state.get(it["name"]) == "skip")
        fail = len(sel) - ok - skip
        fail_total += fail
        ok_bytes = sum(it["size"] for it in sel
                       if state.get(it["name"]) == "ok")
        skip_bytes = sum(it["size"] for it in sel
                         if state.get(it["name"]) == "skip")
        manifest_bytes = sum(it["size"] for it in sel)
        print("[%s] group=%s: total=%d ok=%d skip=%d fail=%d "
              "ok_bytes=%d skip_bytes=%d manifest_bytes=%d"
              % (mode, group, len(sel), ok, skip, fail, ok_bytes,
                 skip_bytes, manifest_bytes), flush=True)
    all_ok = sum(1 for it in items if state.get(it["name"]) == "ok")
    all_skip = sum(1 for it in items if state.get(it["name"]) == "skip")
    all_fail = len(items) - all_ok - all_skip
    all_bytes = sum(it["size"] for it in items
                    if state.get(it["name"]) == "ok")
    print("[%s] ALL: total=%d ok=%d skip=%d fail=%d ok_bytes=%d"
          % (mode, len(items), all_ok, all_skip, all_fail, all_bytes),
          flush=True)
    return fail_total


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Push the audio bundles listed in ResConfigLocal.190246 "
                    "into the client's persist New/ directory.")
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--plan", default=DEFAULT_PLAN)
    ap.add_argument("--stage", default=DEFAULT_STAGE)
    ap.add_argument("--tools", default=DEFAULT_TOOLS,
                    help="directory containing trim_manifest.py")
    ap.add_argument("--root", default=DEFAULT_ROOT,
                    help="device-side New/ directory")
    ap.add_argument("--serial", help="adb serial, e.g. 127.0.0.1:16384")
    ap.add_argument("--adb", default=DEFAULT_ADB)
    ap.add_argument("--dry-run", action="store_true",
                    help="validate locally only; never starts adb")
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
    try:
        safe_name("probe.acb")
        if not a.root.startswith("/") or ".." in a.root.split("/"):
            raise ValueError("device root must be absolute without '..'")
    except ValueError as exc:
        ap.error(str(exc))

    LOG_ROOT.mkdir(parents=True, exist_ok=True)

    sc, lists, tm = load_manifest_bytes(a.manifest, a.tools)
    bytes_list = lists.get("bytes") or []
    log("manifest resVison=%r bytesData=%d" % (sc.get("resVison"),
                                               len(bytes_list)))
    plan_rows = load_plan(a.plan)
    log("voice plan rows=%d" % len(plan_rows))
    items, voice_src = build_items(bytes_list, plan_rows)
    log("split: voice=%d nonvoice=%d"
        % (EXPECTED_VOICE, EXPECTED_NONVOICE))

    state, reason = {}, {}
    validated = []
    for pos, it in enumerate(items, 1):
        name = it["name"]
        err = None
        try:
            safe_name(name)
        except ValueError as exc:
            err = "illegal-target-name:%s" % exc
        if err is None and name.lower().endswith(".bytes"):
            err = "target-name-is-bytes"
        src = None
        if err is None:
            src, err = resolve_source(it, voice_src, a.stage)
        if err is None and not os.path.isfile(src):
            err = "source-missing:%s" % src
        if err is None:
            actual_size = os.path.getsize(src)
            if actual_size != it["size"]:
                err = "size-mismatch expected=%d actual=%d" % (
                    it["size"], actual_size)
        if err is None:
            actual_sha1 = tm.sha1_plain(src)
            if actual_sha1 != it["sha1"]:
                err = "sha1-mismatch expected=%s actual=%s" % (
                    it["sha1"], actual_sha1)
        if err:
            state[name] = "fail"
            reason[name] = err
        else:
            it["src"] = src
            validated.append(it)
        if pos % 200 == 0:
            log("verify %d/%d (ok=%d fail=%d)"
                % (pos, len(items), len(validated),
                   pos - len(validated)))

    log("local validation: ok=%d fail=%d" % (len(validated),
                                             len(items) - len(validated)))

    if a.dry_run:
        for it in validated:
            state[it["name"]] = "ok"
            reason[it["name"]] = "dry-run:size+sha1-ok"
        paths, _, _, _ = write_logs(items, state, reason, "dry-run", a.root)
        fail_total = print_summary("dry-run", items, state)
        log("logs: %s" % ", ".join(str(p) for p in paths))
        return 0 if fail_total == 0 else 1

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
        name = it["name"]
        rsize = remote.get(name)
        if rsize is not None and rsize == it["size"]:
            state[name] = "skip"
            reason[name] = "already-present-same-size"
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
                    got[posixpath.basename(parts[1].strip())] = \
                        parts[0].upper()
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
    errors = {}
    if pending:
        workdir = tempfile.mkdtemp(prefix=".tarwork_", dir=str(LOG_ROOT))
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
                                     a.stage)
                if ok:
                    log("batch %d extracted" % bn)
                else:
                    log("WARN batch %d failed (%s); per-file fallback"
                        % (bn, err))
                    push_individually(adb, a.root, batch, 1800, errors,
                                      a.stage)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
    else:
        log("nothing to push: all validated files already present")

    r = adb.shell("ls -l %s" % quoted_root, 300)
    if r.returncode != 0:
        remote_after = None
    else:
        remote_after = parse_ls(r.stdout)
    for it in validated:
        name = it["name"]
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

    for it in items:
        if state.get(it["name"]) is None:
            state[it["name"]] = "fail"
            reason[it["name"]] = "not-processed"

    paths, _, _, _ = write_logs(items, state, reason, "push", a.root)
    fail_total = print_summary("push", items, state)
    log("logs: %s" % ", ".join(str(p) for p in paths))
    if fail_total:
        log("first failures:")
        shown = 0
        for it in items:
            if state.get(it["name"]) == "fail":
                log("  %s: %s" % (it["name"], reason.get(it["name"])))
                shown += 1
                if shown >= 10:
                    break
    return 0 if fail_total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
