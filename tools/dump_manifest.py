"""M5.5: read a hot-update manifest bundle (ResConfigLocal) and report/query it.

Read-only counterpart of trim_manifest.py: loads the UnityFS bundle, pulls the
ResData MonoBehaviour's raw bytes, parses them with trim_manifest.parse and
prints stats, or greps for asset paths / bundle names.

  python tools/dump_manifest.py <bundle> [--grep TEXT] [--limit N]
"""
import argparse
import os
import sys
from pathlib import Path

import UnityPy

BASE = Path(r"D:\claude\gf\gfserver\tools")
sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def load_resdata(bundle):
    env = UnityPy.load(bundle)
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                return o.get_raw_data()
        except Exception:
            continue
    # trim_manifest 重建过的壳没有 TypeTree，类型化读取会失败；该壳只有一个
    # MonoBehaviour（ResData），直接取裸数据（与 fix_spine_hascodes 同口径）。
    if len(monos) == 1:
        return monos[0].get_raw_data()
    raise SystemExit("no ResData MonoBehaviour in %s" % bundle)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--grep", default="")
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()

    raw = load_resdata(a.bundle)
    log("ResData raw: %d bytes" % len(raw))
    head, sc, lists, enc, tail_off = tm.parse(raw)
    log("Base=%d Add=%d bytes=%d passivity=%d JP=%d CN=%d enc=%d"
        % (len(lists["Base"]), len(lists["Add"]), len(lists["bytes"]),
           len(lists["passivity"]), len(lists["JP"]), len(lists["CN"]), len(enc)))
    log("clientVison=%s resVison=%s resUrl=%s hexie=%s downloadCheck=%s"
        % (sc.get("clientVison"), sc.get("resVison"), sc.get("resUrl"),
           sc.get("hexie"), sc.get("downloadCheck")))

    total_assets = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            total_assets += len(it.get("assetAllRes") or [])
    log("bundle entries=%d asset entries=%d"
        % (len(lists["Base"]) + len(lists["Add"]), total_assets))

    if a.grep:
        g = a.grep.lower()
        hits = 0
        for lst in ("Base", "Add"):
            for it in lists[lst]:
                if g in it["assetBundleName"].lower():
                    hits += 1
                    print("BUNDLE\t%s\t%s\t%s\t%d assets"
                          % (lst, it["assetBundleName"], it.get("fileHash", "")[:20],
                             len(it.get("assetAllRes") or [])))
                for a_ in it.get("assetAllRes") or []:
                    if g in a_["pathKey"].lower():
                        hits += 1
                        if hits <= a.limit:
                            print("ASSET\t%s\t%s\t%s"
                                  % (lst, a_["pathKey"], it["assetBundleName"]))
        log("grep %r hits=%d" % (a.grep, hits))


if __name__ == "__main__":
    main()
