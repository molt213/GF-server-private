"""M5.5 A1: audit the hot-update manifest against the servable bundle dir.

Read-only.  Answers, in one pass:

  1. Which manifest entries does the CURRENT trim rule drop, and why?
     (rule in trim_manifest.find_bundle_file: an entry survives only when
      EXACTLY ONE file in android3060 matches its normalized bundle name;
      two files -> None -> the whole entry is dropped -> the client loses the
      asset-path -> bundle mapping and reports "不存在配置数据中")
  2. Which content names have duplicate files on disk (size + sha1 + mtime)?
  3. Which bundles does today's client crashlog say are missing, and what is
     the status of their manifest entry?

stdout = JSON report; stderr = progress.  Nothing is written.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

BASE = Path(r"D:\claude\gf\gfserver\tools")
BUNDLES = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060")
MANIFEST = Path(r"D:\claude\gf\gfserver\tools\resdata_mono.bin")
CRASHLOG = Path(r"D:\claude\gf\gfserver\server\logs\crashlog.txt")
REQUESTS = Path(r"D:\claude\gf\gfserver\server\logs\requests.log")

sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha1_of(path):
    # SHA-1 is not a security choice here: the game's own manifest records
    # SHA-1 and the client verifier compares against it, so the audit must
    # use the same algorithm.
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def scan_dir():
    out = []
    with os.scandir(BUNDLES) as it:
        for e in it:
            if e.is_file() and e.name.endswith(".ab"):
                out.append((tm.norm(e.name[:-3]), e.name, e.path))
    out.sort()
    return out


def main():
    files = scan_dir()
    log("servable files: %d" % len(files))

    raw = MANIFEST.read_bytes()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    log("manifest: Base=%d Add=%d bytes=%d"
        % (len(lists["Base"]), len(lists["Add"]), len(lists["bytes"])))

    # entry order exactly like trim_manifest.main()
    entries = []
    seen = set()
    dup_keys = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            key = tm.norm(it["assetBundleName"])
            if key in seen:
                dup_keys.append(it["assetBundleName"])
                continue
            seen.add(key)
            entries.append((lst, key, it))
    log("unique bundle entries: %d (dup-key skipped: %d)"
        % (len(entries), len(dup_keys)))

    # key -> matching files: a file matches when its normalized name ENDS WITH
    # the key (same test trim_manifest.find_bundle_file uses).
    keyset = {key for _, key, _ in entries}
    match = {key: [] for key in keyset}
    for k, name, p in files:
        seen_subs = set()
        for i in range(len(k)):
            sub = k[i:]
            if len(sub) < 4:
                break
            if sub in keyset and sub not in seen_subs:
                seen_subs.add(sub)
                match[sub].append((name, p))

    def assets_of(it, n=3):
        return [a["pathKey"] for a in (it.get("assetAllRes") or [])[:n]]

    ok = no_file = ambiguous = 0
    dropped_no_file, dropped_ambiguous = [], []
    for lst, key, it in entries:
        hits = match.get(key) or []
        if len(hits) == 1:
            ok += 1
        elif not hits:
            no_file += 1
            dropped_no_file.append({
                "bundle": it["assetBundleName"],
                "list": lst,
                "hashString": it.get("hashString", ""),
                "assets": assets_of(it),
                "nassets": len(it.get("assetAllRes") or []),
            })
        else:
            ambiguous += 1
            info = []
            for name, p in hits:
                try:
                    st = os.stat(p)
                    size, mt = st.st_size, st.st_mtime
                except OSError:
                    size, mt = -1, 0
                info.append({
                    "name": name,
                    "size": size,
                    "mtime": int(mt),
                    # 64 MB cap: a handful of shared asset bundles are ~90 MB and
                    # hashing every candidate pair would dominate the audit run.
                    "sha1": sha1_of(p) if 0 <= size <= 64 << 20 else "",
                    "repack_named": bool(re.match(r"^[0-9a-f]{32}", name)),
                })
            same = len({i["sha1"] for i in info}) == 1
            orig = (it.get("fileHash") or "").replace("-", "").upper()
            matches_orig = any(i["sha1"] == orig for i in info)
            dropped_ambiguous.append({
                "bundle": it["assetBundleName"],
                "list": lst,
                "assets": assets_of(it),
                "nassets": len(it.get("assetAllRes") or []),
                "files": info,
                "same_content": same,
                "matches_original_hash": matches_orig,
            })
    log("entries: ok=%d no_file=%d ambiguous=%d" % (ok, no_file, ambiguous))

    # orphan files: match no manifest key at all
    matched_names = set()
    for key, hits in match.items():
        for name, _ in hits:
            matched_names.add(name)
    orphans = sorted(name for _, name, _ in files if name not in matched_names)
    log("orphan files (no manifest key): %d" % len(orphans))

    # crashlog: asset paths the client could not resolve
    missing_paths = []
    if CRASHLOG.exists():
        text = CRASHLOG.read_text(encoding="utf-8", errors="replace")
        missing_paths = sorted(set(re.findall(r"Assets/Resources/[^\s\"]*?\.prefab", text)))
    log("crashlog unresolved prefab paths: %d" % len(missing_paths))

    # path -> bundle, from the manifest
    path2bundle = {}
    for lst, key, it in entries:
        for a in it.get("assetAllRes") or []:
            path2bundle[a["pathKey"]] = it["assetBundleName"]
    status = {}
    for lst, key, it in entries:
        status[it["assetBundleName"]] = (
            "ok" if len(match.get(key) or []) == 1
            else ("no_file" if not (match.get(key) or []) else "ambiguous"))
    missing_report = []
    for p in missing_paths:
        b = path2bundle.get(p)
        missing_report.append({
            "path": p,
            "bundle": b,
            "entry_status": status.get(b, "not_in_manifest") if b else "not_in_manifest",
        })

    # requests.log: 404'd names that still have no file on disk
    unfilled = []
    if REQUESTS.exists():
        names = set()
        with REQUESTS.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.search(r"404 android3060 miss (\S+)", line)
                if m:
                    s = m.group(1)
                    names.add(tm.norm(s[:-3] if s.endswith(".ab") else s))
        for n in sorted(names):
            hits = [name for k, name, _ in files if k.endswith(n)] if len(n) >= 6 else []
            if not hits:
                unfilled.append(n)
        log("requests.log 404 names: %d, still unfilled: %d" % (len(names), len(unfilled)))

    report = {
        "servable_files": len(files),
        "entries": {"total": len(entries), "ok": ok,
                    "no_file": no_file, "ambiguous": ambiguous,
                    "dup_key": len(dup_keys)},
        "dropped_ambiguous": dropped_ambiguous,
        "dropped_no_file": dropped_no_file,
        "orphan_files": orphans,
        "crashlog_missing": missing_report,
        "requests_404_unfilled": unfilled,
    }
    json.dump(report, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    log("report written to stdout")


if __name__ == "__main__":
    main()
