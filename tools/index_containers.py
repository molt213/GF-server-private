"""M5.5 A5': index the DaBao prefab container paths of every served bundle.

The served android3060 bundles carry container paths the live manifest's
assetAllRes doesn't always declare (PC-era bundles gained new prefabs, and
whole bundles like resource_spine_add have no manifest entry at all).
This index lets trim_manifest --backfill add those mappings, so the client's
配置数据 lookup resolves them instead of falling back.

Reads the AssetBundle object's own m_Container (env.container trips over
PPtr iteration in this UnityPy version) and resolves each prefab path to its
GameObject name for pathKey reconstruction.

Checkpointed JSONL: one line per file {"f": name, "ab": bundle name,
"g": [[container, gname]]}.  state file = done names.  Read-only.
"""
import argparse
import json
import sys
import time
from pathlib import Path

BUNDLES = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060")
OUT = Path(r"D:\claude\gf\gfserver\tools\_container_index.jsonl")
STATE = Path(r"D:\claude\gf\gfserver\tools\_container_index_state.txt")

PREFIX = "assets/resources/dabao/"


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def index_file(p):
    import UnityPy
    env = UnityPy.load(str(p))
    ab_name = ""
    cont = None
    gnames = {}
    for obj in env.objects:
        if obj.type.name == "AssetBundle" and cont is None:
            try:
                ab = obj.read()
                ab_name = ab.m_Name or ""
                cont = list(getattr(ab, "m_Container", None) or [])
            except Exception:
                cont = None
    gnames = {}
    for obj in env.objects:
        if obj.type.name == "GameObject":
            try:
                gnames[(id(obj.assets_file), obj.path_id)] = \
                    obj.read().m_Name or ""
            except Exception:
                continue
    # object names for ALL types (textures/sprites carry the authored stem)
    allnames = dict(gnames)
    for obj in env.objects:
        if obj.type.name == "GameObject":
            continue
        try:
            allnames.setdefault((id(obj.assets_file), obj.path_id),
                                 obj.read().m_Name or "")
        except Exception:
            continue
    rec = []
    if cont:
        for path, info in cont:
            pl = path.lower()
            if not pl.startswith(PREFIX):
                continue
            pptr = getattr(info, "asset", None)
            if pptr is None:
                continue
            pid = getattr(pptr, "m_PathID", None)
            af = getattr(pptr, "assetsfile", None)
            name = allnames.get((id(af), pid)) if af is not None else None
            if name is None:
                name = allnames.get((None, pid), "")
            rec.append([path, name])
    return ab_name, rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    done = set()
    if STATE.exists():
        done = {l.strip() for l in STATE.open(encoding="utf-8") if l.strip()}
    files = sorted(p for p in BUNDLES.iterdir()
                   if p.is_file() and p.name.endswith(".ab")
                   and p.name not in done)
    if args.limit:
        files = files[:args.limit]
    log("todo %d (done %d)" % (len(files), len(done)))

    t0 = time.time()
    n_paths = 0
    with OUT.open("a", encoding="utf-8") as out, \
            STATE.open("a", encoding="utf-8") as st:
        for i, p in enumerate(files, 1):
            try:
                ab_name, rec = index_file(p)
            except Exception as e:
                log("ERR %s %s" % (p.name[:12], e))
                ab_name, rec = "", []
            if rec or ab_name:
                out.write(json.dumps({"f": p.name, "ab": ab_name, "g": rec},
                                     ensure_ascii=False) + "\n")
                n_paths += len(rec)
            st.write(p.name + "\n")
            if i % 200 == 0:
                out.flush()
                st.flush()
                log("... %d/%d (%.0fs, %d paths)"
                    % (i, len(files), time.time() - t0, n_paths))
    log("done: %d files, %d dabao prefab paths" % (len(files), n_paths))
    print(json.dumps({"files": len(files), "paths": n_paths}))


if __name__ == "__main__":
    main()
