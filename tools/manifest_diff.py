"""M17: diff two ResConfigLocal manifests -- gate for append-only evolution.

The client re-verifies its whole cache against the manifest whenever it
adopts a new one; any kept entry whose (contentKey -> fileHash/resname)
changes, or any REMOVED entry, risks triggering re-downloads (every full
sweep in the logs coincided with a manifest swap).  This tool gates that:

  * entries removed            -> CRITICAL (client may purge/re-download)
  * entries kept but fileHash / resname / size changed -> CRITICAL (re-download)
  * entries added              -> expected (one-time delta download)
  * pathKey hashCode changed for an existing row -> WARN (lookup key drift)
  * pathKey removed / remapped to another bundle -> WARN

Usage:
  python tools/manifest_diff.py --inspect server/data/cdn/ResConfigLocal
  python tools/manifest_diff.py --old A --new B            (exit 1 on CRITICAL)
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trim_manifest as tm  # noqa: E402

FAMILIES = (
    ("live2d", r"live2d"),
    ("icon_item", r"resource_?icon_?item"),
    ("icon_other", r"resource_?icon"),
    ("medal", r"medal"),
    ("dorm", r"dorm"),
    ("adjutant", r"adjutant"),
    ("card", r"card"),
    ("mod", r"mod"),
    ("spine", r"spine"),
    ("big_he", r"_he$|_he_"),
    ("avgpic", r"avgpic"),
)


def family_of(name):
    for tag, pat in FAMILIES:
        if re.search(pat, name):
            return tag
    return "other"


def load(path):
    with open(path, "rb") as f:
        raw = f.read()
    sc, lists = parse_file(path, raw)
    entries, pathkeys, collisions = {}, {}, []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            abn = it["assetBundleName"]
            key = tm.norm(abn)
            if key in entries:
                print("!! duplicate content key in %s: %s" % (path, key))
            entries[key] = {"ab": abn, "lst": lst, "resname": it["resname"],
                            "fileHash": it["fileHash"],
                            "size": int(it["sizeCompress"])}
            for r in it.get("assetAllRes") or []:
                pk = r["pathKey"].lower()
                prev = pathkeys.get(pk)
                if prev and prev[0] != abn:
                    collisions.append((pk, prev[0], abn))
                pathkeys[pk] = (abn, int(r.get("hashCode") or 0))
    return sc, entries, pathkeys, collisions


def parse_file(path, raw):
    # trim_manifest.parse works on the RAW serialized block; ResConfigLocal
    # bundles carry it inside a MonoBehaviour -- use trim's own splicer
    # knowledge: the file on disk is a UnityFS bundle, so extract first.
    if raw[:7] == b"UnityFS":
        import UnityPy
        env = UnityPy.load(path)
        monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
        for o in monos:
            try:
                d = o.read()
            except Exception:
                continue
            if getattr(d, "m_Name", "") == "ResData":
                raw = o.get_raw_data()
                break
        else:
            # shells rebuilt by trim_manifest.py have no TypeTree, so the
            # typed read above fails; such a shell holds exactly one
            # MonoBehaviour (ResData) -- same fallback as dump_manifest.py
            if len(monos) == 1:
                raw = monos[0].get_raw_data()
            else:
                sys.exit("no ResData MonoBehaviour in " + path)
    head, sc, lists, enc, tail = tm.parse(raw)
    return sc, lists


def by_family(entries):
    out = {}
    for k, v in entries.items():
        out.setdefault(family_of(v["ab"].lower()), []).append(k)
    return out


def inspect(path):
    sc, entries, pathkeys, collisions = load(path)
    print("file: %s (%d bytes)" % (path, os.path.getsize(path)))
    print("resVison: %s   clientVison: %s" % (sc["resVison"], sc["clientVison"]))
    print("entries: %d   pathKeys: %d   pathKey collisions: %d"
          % (len(entries), len(pathkeys), len(collisions)))
    fam = by_family(entries)
    for tag in sorted(fam, key=lambda t: -len(fam[t])):
        print("  entry family %-10s %5d" % (tag, len(fam[tag])))
    pkfam = {}
    for pk in pathkeys:
        pkfam[family_of(pk)] = pkfam.get(family_of(pk), 0) + 1
    for tag in sorted(pkfam, key=lambda t: -pkfam[t])[:12]:
        print("  path  family %-10s %5d" % (tag, pkfam[tag]))
    for probe in ("pics/icons/item/", "live2dnew/", "pics/cardbg/",
                  "pics/title/chapter14", "pics/guns/scarh"):
        n = sum(1 for pk in pathkeys if probe in pk)
        print("  probe %-28s %5d pathKeys" % (probe, n))
    if collisions:
        print("  collision samples:")
        for pk, a, b in collisions[:8]:
            print("    %s -> %s AND %s" % (pk, a, b))


def diff(old_p, new_p):
    sco, eo, po, _ = load(old_p)
    scn, en, pn, _ = load(new_p)
    removed = sorted(set(eo) - set(en))
    added = sorted(set(en) - set(eo))
    both = set(eo) & set(en)
    hash_chg = [k for k in both if eo[k]["fileHash"] != en[k]["fileHash"]]
    res_chg = [k for k in both if eo[k]["resname"] != en[k]["resname"]]
    size_chg = [k for k in both if eo[k]["size"] != en[k]["size"]]
    pk_removed = sorted(set(po) - set(pn))
    pk_added_n = len(set(pn) - set(po))
    pk_code_chg = [(pk, po[pk][1], pn[pk][1])
                   for pk in (set(po) & set(pn)) if po[pk][1] != pn[pk][1]]
    pk_remap = [(pk, po[pk][0], pn[pk][0])
                for pk in (set(po) & set(pn))
                if tm.norm(po[pk][0]) != tm.norm(pn[pk][0])]

    print("resVison: %s -> %s" % (sco["resVison"], scn["resVison"]))
    print("entries: %d -> %d   (+%d added, -%d removed)"
          % (len(eo), len(en), len(added), len(removed)))
    add_fam = {}
    add_bytes = 0
    for k in added:
        add_fam[family_of(en[k]["ab"].lower())] = \
            add_fam.get(family_of(en[k]["ab"].lower()), 0) + 1
        add_bytes += en[k]["size"]
    for tag in sorted(add_fam, key=lambda t: -add_fam[t]):
        print("  +%-10s %5d entries" % (tag, add_fam[tag]))
    print("  added download (sizeCompress sum): %.1f MB"
          % (add_bytes / 1048576.0))

    critical = []
    if removed:
        critical.append("%d REMOVED entries (e.g. %s)"
                        % (len(removed), ", ".join(removed[:8])))
    if hash_chg:
        critical.append("%d fileHash changed (e.g. %s)"
                        % (len(hash_chg), ", ".join(hash_chg[:8])))
    if res_chg:
        critical.append("%d resname changed (e.g. %s)"
                        % (len(res_chg), ", ".join(res_chg[:8])))
    warn = []
    if size_chg:
        warn.append("%d size changed (e.g. %s)"
                    % (len(size_chg), ", ".join(size_chg[:5])))
    if pk_removed:
        warn.append("%d pathKeys removed (e.g. %s)"
                    % (len(pk_removed), ", ".join(pk_removed[:5])))
    if pk_code_chg:
        warn.append("%d pathKey hashCodes changed (e.g. %s)"
                    % (len(pk_code_chg),
                       ", ".join("%s:%d->%d" % c for c in pk_code_chg[:5])))
    if pk_remap:
        warn.append("%d pathKeys remapped to another bundle (e.g. %s)"
                    % (len(pk_remap),
                       ", ".join("%s:%s->%s" % c for c in pk_remap[:5])))

    for w in warn:
        print("WARN: " + w)
    for c in critical:
        print("CRITICAL: " + c)
    if critical:
        print("VERDICT: FAIL -- do not serve this manifest")
        sys.exit(1)
    print("VERDICT: OK -- append-only evolution, client will delta-download "
          "only the %d new entries" % len(added))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspect", help="dump stats for one manifest")
    ap.add_argument("--old", help="currently served manifest")
    ap.add_argument("--new", help="candidate manifest")
    a = ap.parse_args()
    if a.inspect:
        inspect(a.inspect)
    elif a.old and a.new:
        diff(a.old, a.new)
    else:
        ap.error("need --inspect, or --old + --new")


if __name__ == "__main__":
    main()
