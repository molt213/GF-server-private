"""Dump manifest entries (hash fields) for a set of content names.

Read-only helper for the download-loop diagnosis: given a manifest (raw
ResData block or a UnityFS shell containing ResData) print, for every entry
whose normalized assetBundleName matches one of the requested names, the
fields the client could use for verification:

  assetBundleName / resname / hashString / fileHash / fileHashs / crc /
  sizeOriginal / sizeCompress

Usage:
  python tools/dump_entry_hashes.py <manifest> name1,name2,...
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402


def load_raw(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:7] == b"UnityFS":
        import UnityPy
        env = UnityPy.load(path)
        try:
            for o in env.objects:
                if o.type.name != "MonoBehaviour":
                    continue
                try:
                    if o.read().m_Name == "ResData":
                        return o.get_raw_data()
                except Exception:
                    continue
            monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
            if len(monos) == 1:
                return monos[0].get_raw_data()
        finally:
            del env
        raise SystemExit("no ResData in %s" % path)
    return raw


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    path = sys.argv[1]
    targets = {tm.norm(x) for x in sys.argv[2].split(",") if x.strip()}
    head, sc, lists, enc, tail = tm.parse(load_raw(path))
    print(json.dumps({
        "file": path,
        "size": os.path.getsize(path),
        "resVison": sc.get("resVison"),
        "clientVison": sc.get("clientVison"),
        "downloadCheck": sc.get("downloadCheck"),
        "beginFullSourceCheck": sc.get("beginFullSourceCheck"),
        "entries": len(lists["Base"]) + len(lists["Add"]),
    }, ensure_ascii=False))
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            k = tm.norm(it.get("assetBundleName") or "")
            if k not in targets:
                continue
            print(json.dumps({
                "list": lst,
                "assetBundleName": it.get("assetBundleName"),
                "resname": it.get("resname"),
                "hashString": it.get("hashString"),
                "fileHash": it.get("fileHash"),
                "fileHashs": it.get("fileHashs"),
                "crc": it.get("crc"),
                "sizeOriginal": it.get("sizeOriginal"),
                "sizeCompress": it.get("sizeCompress"),
            }, ensure_ascii=False))


if __name__ == "__main__":
    main()
