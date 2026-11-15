import os, re, sys, time, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trim_manifest as tm
from dump_manifest import load_resdata
import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
BUNDLES = os.path.join(ROOT, "server", "data", "cdn", "android3060")
MANIFEST = os.path.join(ROOT, "server", "data", "cdn", "ResConfigLocal")


def norm(n):
    return tm.norm(n)


files = {}
for fn in os.listdir(BUNDLES):
    if fn.endswith(".ab"):
        files.setdefault(norm(fn[:-3]), fn)


def find_file(key):
    hits = [fn for nk, fn in files.items() if nk.endswith(norm(key))]
    if len(hits) != 1:
        raise SystemExit("bundle %r: %d disk hits" % (key, len(hits)))
    return os.path.join(BUNDLES, hits[0])


_dep_cache = {}


def dep_info(dep):
    """(cab_names_lower, {pid: (type,name)}) for a dependency bundle."""
    if dep in _dep_cache:
        return _dep_cache[dep]
    p = find_file(dep)
    env = UnityPy.load(p)
    cabs = set()
    try:
        for k in (env.file.files or {}):
            if not k.endswith(".resS"):
                cabs.add(k.lower())
    except Exception:
        pass
    pidmap = {}
    for o in env.objects:
        try:
            d = o.read()
        except Exception:
            continue
        pidmap.setdefault(o.path_id, (o.type.name, getattr(d, "m_Name", "")))
    del env
    _dep_cache[dep] = (cabs, pidmap)
    return _dep_cache[dep]


def bundle_scan(path):
    env = UnityPy.load(path)
    deps = []
    externals = None
    local = {}
    gos = {}
    mbs_raw = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            try:
                deps = list(o.read().m_Dependencies)
            except Exception:
                deps = []
        if o.type.name == "GameObject":
            try:
                gos[o.path_id] = o.read().m_Name
            except Exception:
                pass
        try:
            d = o.read()
        except Exception:
            continue
        if o.type.name in ("Sprite", "Texture2D"):
            local[o.path_id] = (o.type.name, getattr(d, "m_Name", ""))
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        if externals is None:
            try:
                externals = [str(x).lower() for x in o.assets_file.externals]
            except Exception:
                externals = []
        try:
            td = o.read_typetree()
        except Exception:
            continue
        if isinstance(td, dict) and "pic" in td:
            gid = (td.get("m_GameObject") or {}).get("m_PathID")
            mbs_raw.append((gos.get(gid), list(td["pic"])))
    del env
    return deps, externals or [], local, mbs_raw


def main():
    t0 = time.time()
    raw = load_resdata(MANIFEST)
    head, sc, lists, enc, tail = tm.parse(raw)
    row_lookup = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            bn = norm(it.get("assetBundleName") or "")
            for r in it.get("assetAllRes") or []:
                stem = os.path.splitext(r.get("resName") or "")[0].lower()
                if stem:
                    row_lookup.setdefault(stem, []).append((bn, r))
    results = []
    stats = {"bundles": 0, "prefabs": 0, "empty": 0, "already": 0,
             "full": 0, "partial": 0, "unresolvable": 0, "no_mb": 0}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            ab = it.get("assetBundleName") or ""
            if "avgpicprefabs" not in ab.lower():
                continue
            stats["bundles"] += 1
            rows = [r for r in (it.get("assetAllRes") or [])
                    if (r.get("resName") or "").endswith(".prefab")]
            stats["prefabs"] += len(rows)
            empty = [r for r in rows if not r.get("hasCodes")]
            stats["already"] += len(rows) - len(empty)
            stats["empty"] += len(empty)
            if not empty:
                continue
            path = find_file(norm(ab))
            deps, externals, local, mbs = bundle_scan(path)
            cab2dep = {}
            for d in deps:
                try:
                    cabs, _ = dep_info(d)
                except SystemExit:
                    continue
                for c in cabs:
                    cab2dep[c] = d
            mb_by_name = {}
            for gname, pics in mbs:
                if gname:
                    mb_by_name.setdefault(gname, []).extend(pics)
            for r in empty:
                stem = os.path.splitext(r["resName"])[0]
                pics = mb_by_name.get(stem)
                if not pics:
                    stats["no_mb"] += 1
                    results.append({"bundle": ab, "prefab": stem, "status": "no_mb"})
                    continue
                codes = []
                unresolved = []
                names = []
                for pp in pics:
                    fid = pp.get("m_FileID", 0)
                    pid = pp.get("m_PathID", 0)
                    hit = None
                    via = None
                    if fid and fid - 1 < len(externals):
                        m = re.search(r"archive:/(cab-[0-9a-f]+)/", externals[fid - 1])
                        cab = m.group(1) if m else None
                        dep = cab2dep.get(cab) if cab else None
                        if dep:
                            _, pm = dep_info(dep)
                            if pid in pm and pm[pid][0] == "Sprite":
                                hit = (pm[pid][1], dep)
                                via = "ext"
                    if hit is None:
                        for d in deps:
                            try:
                                _, pm = dep_info(d)
                            except SystemExit:
                                continue
                            if pid in pm and pm[pid][0] == "Sprite":
                                hit = (pm[pid][1], d)
                                via = "scan"
                                break
                    if hit is None and pid in local and local[pid][0] == "Sprite":
                        hit = (local[pid][1], None)
                        via = "local"
                    if hit is None:
                        unresolved.append((fid, pid))
                        continue
                    sname, dep = hit
                    names.append((sname, dep, via))
                    cand = [r2 for bn, r2 in row_lookup.get(sname.lower(), [])
                            if dep and bn == norm(dep)]
                    if not cand:
                        cand = [r2 for bn, r2 in row_lookup.get(sname.lower(), [])]
                    if len(cand) != 1:
                        unresolved.append((sname, dep, "rows=%d" % len(cand)))
                        continue
                    c = int(cand[0].get("hashCode") or 0)
                    if c not in codes:
                        codes.append(c)
                if codes and not unresolved:
                    stats["full"] += 1
                    st = "full"
                elif codes:
                    stats["partial"] += 1
                    st = "partial"
                else:
                    stats["unresolvable"] += 1
                    st = "unresolvable"
                results.append({"bundle": ab, "prefab": stem, "status": st,
                                "codes": codes, "pics": names,
                                "unresolved": unresolved})
    print(json.dumps(stats, ensure_ascii=False))
    print("elapsed %.1fs" % (time.time() - t0))
    for r in results:
        if r["status"] != "full":
            print(r["status"], r["bundle"], r["prefab"],
                  "resolved", r.get("codes"), "unres", r.get("unresolved"))
    print("DETAIL " + json.dumps(results, ensure_ascii=False))


if __name__ == "__main__":
    main()
