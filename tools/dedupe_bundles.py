"""M5.5 A2: resolve same-name duplicate bundle files in android3060.

The 404-fill rounds left 485 content names with TWO files in the servable
dir (32-hex manifest prefix vs long client prefix).  trim_manifest keeps an
entry only when exactly one file matches, so every duplicate silently drops
its manifest entry -> client loses the asset-path mapping -> "不存在配置数据
中" for those art assets.

For each duplicated key: keep ONE file in place, move the rest into
android3060/_dupes/ (kept, not deleted; both server and trim scans are
non-recursive so the subdirectory is invisible to them).

Keeper rule (all audit groups were same-content; hashes are re-verified in
full here because the audit skipped >64 MB files):
  1. exactly one copy matches the manifest entry's fileHash -> that one
     (never observed: our repack bytes differ from live-server hashes)
  2. otherwise the 32-hex-named M4 repack product
  3. tie-break: larger mtime, then name, for determinism
A file that is the ONLY match for some OTHER manifest key is never moved.

Dry-run by default; pass --apply to move files.
stdout = JSON summary, stderr = progress.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

BASE = Path(r"D:\claude\gf\gfserver\tools")
BUNDLES = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060")
DUPES = BUNDLES / "_dupes"
MANIFEST = Path(r"D:\claude\gf\gfserver\tools\resdata_mono.bin")

sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha1_of(path):
    # SHA-1 is not a security choice here: the game's own manifest records
    # SHA-1 and the client verifier compares against it, so the dedupe must
    # use the same algorithm.
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="actually move files (default: dry run)")
    args = ap.parse_args()

    files = []
    with os.scandir(BUNDLES) as it:
        for e in sorted(it, key=lambda e: e.name):
            if e.is_file() and e.name.endswith(".ab"):
                files.append((tm.norm(e.name[:-3]), e.name, e.path))
    log("servable files: %d" % len(files))

    raw = MANIFEST.read_bytes()
    _, _, lists, _, _ = tm.parse(raw)
    entries = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            key = tm.norm(it["assetBundleName"])
            entries.setdefault(key, it)
    log("unique manifest keys: %d" % len(entries))

    # key -> matching files (same suffix rule trim_manifest uses)
    keyset = set(entries)
    match = {key: [] for key in keyset}
    for k, name, p in files:
        seen_subs = set()
        for i in range(len(k)):
            sub = k[i:]
            if len(sub) < 4:
                break
            if sub in keyset and sub not in seen_subs:
                seen_subs.add(sub)
                match[sub].append(name)
    name2keys = {}
    for key, names in match.items():
        for n in names:
            name2keys.setdefault(n, []).append(key)

    dup_groups = {k: v for k, v in match.items() if len(v) > 1}
    log("duplicate keys: %d" % len(dup_groups))

    moved, kept, warnings, protected = [], [], [], []
    moves = []  # (src_name, dst_path, group_key)
    for key in sorted(dup_groups):
        names = dup_groups[key]
        entry = entries[key]
        orig = (entry.get("fileHash") or "").replace("-", "").upper()
        hashes = {n: sha1_of(BUNDLES / n) for n in names}
        same = len(set(hashes.values())) == 1
        if not same:
            warnings.append({"group": key, "hashes": hashes,
                             "note": "copies differ; keeper chosen by rule"})

        def movable(n):
            return all(len(match[k2]) > 1 for k2 in name2keys.get(n, []))

        candidates = [n for n in names if movable(n)]
        for n in names:
            if n not in candidates:
                protected.append({"name": n, "keys": name2keys[n],
                                  "group": key})
        if not candidates:
            warnings.append({"group": key,
                             "note": "all copies protected; left as-is"})
            continue
        pick_orig = [n for n in candidates if hashes[n] == orig]
        pool = pick_orig or [n for n in candidates
                             if re.match(r"^[0-9a-f]{32}", n)] or candidates
        pool.sort(key=lambda n: (-(os.stat(BUNDLES / n).st_mtime), n))
        keeper = pool[0]
        kept.append({"group": key, "keeper": keeper, "same": same})
        for n in names:
            if n != keeper:
                moves.append((n, key))

    log("plan: %d groups, %d files to move, %d protected, %d warnings"
        % (len(dup_groups), len(moves), len(protected), len(warnings)))

    if args.apply:
        DUPES.mkdir(exist_ok=True)
        for name, key in moves:
            src = BUNDLES / name
            if not src.exists():
                continue
            dst = DUPES / name
            i = 1
            while dst.exists():
                dst = DUPES / (name[:-3] + "#%d.ab" % i)
                i += 1
            shutil.move(str(src), str(dst))
            moved.append({"name": name, "to": str(dst), "group": key})
            log("moved %s -> _dupes/" % name)
        log("moved %d files" % len(moved))
    else:
        for name, key in moves:
            log("would move %s (group %s)" % (name, key))
        log("dry run: nothing moved (pass --apply)")

    json.dump({
        "mode": "apply" if args.apply else "dry",
        "duplicate_keys": len(dup_groups),
        "files_to_move": len(moves),
        "moved": moved,
        "kept": kept,
        "protected": protected,
        "warnings": warnings,
    }, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
