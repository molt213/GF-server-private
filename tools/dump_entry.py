# -*- coding: utf-8 -*-
"""打印热更清单里某条 bundle 条目的全部字段（含 assetAllRes 明细）。

用法：python tools/dump_entry.py <bundle.ab> name1 [name2 ...]
只读；bundle 用 ResConfigLocal.fulltrimmed.bak 或 tools/resdata_mono.bin。
"""
import json
import sys
from pathlib import Path

import UnityPy

BASE = Path(r"D:\claude\gf\gfserver\tools")
sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402


def load_resdata(bundle):
    env = UnityPy.load(bundle)
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            if o.read().m_Name == "ResData":
                return o.get_raw_data()
        except Exception:
            continue
    raise SystemExit("no ResData in %s" % bundle)


def main():
    bundle = sys.argv[1]
    names = set(n.lower() for n in sys.argv[2:])
    raw = load_resdata(bundle)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    print("Base=%d Add=%d" % (len(lists["Base"]), len(lists["Add"])))
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if it["assetBundleName"].lower() in names:
                print("=" * 70)
                print("[%s] %s" % (lst, it["assetBundleName"]))
                for k, v in it.items():
                    if k == "assetAllRes":
                        continue
                    print("   %s = %s" % (k, v))
                for a in it.get("assetAllRes") or []:
                    print("   ASSET %s" % json.dumps(a, ensure_ascii=False))


if __name__ == "__main__":
    main()
