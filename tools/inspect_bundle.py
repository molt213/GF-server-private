"""M5.5: list the objects inside an asset bundle (or a whole directory).

Read-only helper for the resource audit: prints object type + name + container
path for every object in the given bundle(s), and can grep names/paths.

  python tools/inspect_bundle.py <bundle.ab> [more.ab ...] [--grep TEXT]

UnityPy is used only as a reader here; the repack pipeline in
repack_bundle.py is what writes bundles.
"""
import argparse
import os
import sys

import UnityPy


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def containers(env):
    """path_id -> container path, from the bundle's directory listing."""
    out = {}
    try:
        f = env.file
        for p, obj in (getattr(f, "container", None) or {}).items():
            out[getattr(obj, "path_id", None)] = p
    except Exception:
        pass
    return out


def dump(path, grep):
    env = UnityPy.load(path)
    cont = containers(env)
    rows = []
    for o in env.objects:
        t = o.type.name
        name = ""
        try:
            d = o.read()
            name = getattr(d, "m_Name", "") or ""
        except Exception as exc:
            name = "<unreadable: %s>" % exc.__class__.__name__
        c = cont.get(o.path_id, "")
        if grep and grep.lower() not in (name + " " + c).lower():
            continue
        rows.append((t, name, c, o.path_id))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundles", nargs="+")
    ap.add_argument("--grep", default="")
    ap.add_argument("--all", action="store_true", help="also print non-matching types summary")
    a = ap.parse_args()

    targets = []
    for b in a.bundles:
        if os.path.isdir(b):
            for fn in sorted(os.listdir(b)):
                if fn.endswith(".ab"):
                    targets.append(os.path.join(b, fn))
        else:
            targets.append(b)

    for path in targets:
        log("=== %s (%d bytes)" % (os.path.basename(path), os.path.getsize(path)))
        try:
            rows = dump(path, a.grep)
        except Exception as exc:
            log("   FAILED: %s: %s" % (exc.__class__.__name__, exc))
            continue
        types = {}
        for t, name, c, pid in rows:
            types[t] = types.get(t, 0) + 1
        log("   objects: %s" % ", ".join("%s=%d" % kv for kv in sorted(types.items())))
        for t, name, c, pid in rows:
            print("%s\t%s\t%s\t%s" % (os.path.basename(path), t, name, c))


if __name__ == "__main__":
    main()
