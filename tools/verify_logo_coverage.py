"""Read-only check: PlayerReturn.prefab hasCodes coverage per activityops bundle.

Prints, for each of 2022summer..202509, how many of the sprites that
PlayerReturn.prefab actually references are covered by hasCodes.
Requires every target bundle coverage > 0.

usage: python verify_logo_coverage.py
Exit 0 = all target bundles > 0 coverage, 1 = some bundle at 0, 2 = input error.
"""
import sys
import os
import io
import json
import collections

sys.path.insert(0, r"D:/claude/gf/gfserver/tools")
import UnityPy
import trim_manifest as tm
import check_pv_icons as cp

CDN = r"D:/claude/gf/gfserver/server/data/cdn"
ANDROID = os.path.join(CDN, "android3060")
AVG = os.path.join(
    ANDROID,
    "vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4"
    "resourceavglanguage.ab")
SCOPE = "Canvas_front/activity_logo"

TARGETS = ["2022summer", "2023spring", "202404", "202406", "202407", "202408",
           "202410", "202412", "202505", "202507", "202509"]
KNOWN_GOOD = ["2021winter", "2022winter"]


def main():
    if not os.path.isfile(os.path.join(CDN, "ResConfigLocal")):
        print("manifest missing")
        return 2
    if not os.path.isfile(AVG):
        print("resourceavglanguage.ab missing")
        return 2

    env = UnityPy.load(os.path.join(CDN, "ResConfigLocal"))
    raw = [o for o in env.objects if o.type.name == "MonoBehaviour"][0].get_raw_data()
    head, sc, lists, enc, tail = tm.parse(raw)
    res_vison = sc["resVison"]

    entries = {}
    prefab_has = set()
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            entries[tm.norm(it["assetBundleName"])] = it
            if tm.norm(it["assetBundleName"]) == "resourceavglanguage":
                for a in it["assetAllRes"]:
                    if a["resName"] == "PlayerReturn.prefab":
                        prefab_has = set(a["hasCodes"])

    def entry_for_file(fp):
        base = tm.norm(os.path.basename(fp))
        if base.endswith("ab"):
            base = base[:-2]
        best = None
        for k, it in entries.items():
            if base.endswith(k) and len(base) - len(k) >= 32:
                if best is None or len(k) > len(best[0]):
                    best = (k, it)
        return best[1] if best else None

    def row_for_sprite(it, sname):
        want = tm.norm(sname)
        cands = []
        for a in it["assetAllRes"]:
            rn = a["resName"]
            stem = rn.rsplit(".", 1)[0] if "." in rn else rn
            if tm.norm(stem) == want:
                cands.append(a)
        if not cands:
            return None
        for a in cands:
            if "/logo/" in a["pathKey"].lower():
                return a
        return cands[0]

    b = cp.Bundle(AVG)
    root_pid, root_path = cp.find_prefab_root(b)
    tree = cp.PrefabTree(b, root_pid)
    resolver = cp.DepResolver(b, ANDROID)
    resolver._build_cab_map()

    fid_file = {}
    for fid in sorted({cp.pptr(d.get("m_Sprite"))[0] for d in b.objs.values()
                       if d["_type"] == "MonoBehaviour" and "m_Sprite" in d}):
        if fid <= 0:
            continue
        ext = b.externals[fid - 1]
        cab = ext.split("/")[-1]
        if cab.lower().startswith("cab-"):
            cab = cab[4:].lower()
        fid_file[fid] = resolver._cab2file.get(cab)

    stats = collections.OrderedDict()
    unresolved = []
    for go_pid, rel in tree.walk():
        for cp_pid, comp in tree.images(go_pid):
            fid, pid = cp.pptr(comp.get("m_Sprite"))
            if fid is None:
                continue
            if SCOPE.lower() not in rel.lower():
                continue
            if fid == 0:
                o = b.objs.get(pid)
                if not (o and o["_type"] == "Sprite"):
                    unresolved.append((rel, "LOCAL", pid))
                    continue
                sname = o.get("m_Name")
                it = entries.get("resourceavglanguage")
                row = row_for_sprite(it, sname) if sname else None
                src = "LOCAL"
            else:
                fp = fid_file.get(fid)
                if not fp:
                    unresolved.append((rel, "NO_DEP_FILE", pid))
                    continue
                e = UnityPy.load(fp)
                o = next((x for x in e.objects if x.path_id == pid), None)
                sname = o.peek_name() if o else None
                if not (o and o.type.name == "Sprite"):
                    unresolved.append((rel, "DEP_UNRESOLVED", pid))
                    continue
                it = entry_for_file(fp)
                src = tm.norm(it["assetBundleName"]) if it else "?"
                row = row_for_sprite(it, sname) if (it and sname) else None
            s = stats.setdefault(src, {"n": 0, "hash": 0, "in": 0})
            s["n"] += 1
            if row is not None:
                s["hash"] += 1
                if row["hashCode"] in prefab_has:
                    s["in"] += 1

    print("manifest resVison = %s" % res_vison)
    print("PlayerReturn hasCodes = %d" % len(prefab_has))
    print("activity_logo images = %d, unresolved = %d" % (
        sum(s["n"] for s in stats.values()), len(unresolved)))
    print("")
    print("%-46s %5s %6s %6s %8s" % ("bundle", "refs", "hashRow", "inHas", "coverage"))
    fails = []
    for t in KNOWN_GOOD + TARGETS:
        key = "spritesnospritepackeractivityops" + t
        s = stats.get(key, {"n": 0, "hash": 0, "in": 0})
        cov = (s["in"] / s["n"]) if s["n"] else 0.0
        flag = ""
        if t in TARGETS and cov <= 0:
            flag = "  <-- FAIL"
            fails.append(t)
        print("%-46s %5d %6d %6d %7.0f%%%s" % (
            "activityops_" + t, s["n"], s["hash"], s["in"], cov * 100, flag))

    print("")
    for rel, why, pid in unresolved[:10]:
        print("UNRESOLVED %-24s %s pid=%s" % (why, rel, pid))
    if unresolved:
        print("note: %d unresolved nodes (see check_pv_icons.py)" % len(unresolved))

    print("")
    if fails:
        print("RESULT: FAIL, bundles with zero coverage: %s" % fails)
        return 1
    print("RESULT: PASS, all %d target bundles have >0 coverage" % len(TARGETS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
