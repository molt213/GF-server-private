"""M5.5 A5: locate the APK-embedded hot-update config (ResData MonoBehaviour).

The live-server manifest (resdata_mono.bin) has no assetAllRes entry for the
DaBao prefab paths the client still resolves (P90_big_HE.prefab, chapter14,
...), so the client must be merging the APK-embedded config with the
downloaded one.  If the embedded config exists and carries those mappings,
our served manifest must be a UNION of both.

Scan: every file under apk_cn/assets/bin/Data (plus globalgamemanagers*),
prefilter on the b"ResData" name string in the first bytes, then validate
with trim_manifest.parse (same C# layout) + sane scalars.

Read-only.  stdout = JSON hits; stderr = progress.
"""
import json
import os
import sys
from pathlib import Path

BASE = Path(r"D:\claude\gf\gfserver\tools")
DATA = Path(r"D:\claude\gf\gfserver\apk_cn\assets\bin\Data")

sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def try_parse(path):
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"ResData" not in raw[:1024]:
        return None
    try:
        head, sc, lists, enc, tail = tm.parse(raw)
    except Exception:
        return None
    if head.get("name") != "ResData":
        return None
    cv = sc.get("clientVison", 0)
    if not (2000 <= cv <= 9999):
        return None
    return {
        "file": str(path),
        "size": len(raw),
        "clientVison": cv,
        "resVison": sc.get("resVison", ""),
        "resUrl": sc.get("resUrl", ""),
        "daBaoTime": sc.get("daBaoTime", ""),
        "lists": {k: len(v) for k, v in lists.items()},
        "tail_off": tail,
    }


def main():
    files = []
    for root, _dirs, fns in os.walk(DATA):
        for fn in fns:
            p = Path(root) / fn
            try:
                sz = p.stat().st_size
            except OSError:
                continue
            if 1024 <= sz <= 60 << 20:
                files.append(p)
    log("scanning %d files" % len(files))
    hits = []
    for i, p in enumerate(files, 1):
        r = try_parse(p)
        if r:
            hits.append(r)
            log("HIT %s clientVison=%s lists=%s"
                % (p.name, r["clientVison"], r["lists"]))
        if i % 2000 == 0:
            log("... %d/%d" % (i, len(files)))
    log("hits: %d" % len(hits))
    json.dump(hits, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
