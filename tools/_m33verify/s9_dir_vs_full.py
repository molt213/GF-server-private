# -*- coding: utf-8 -*-
"""S9 复核④：61 个被改包的目录段大小写，是否与官方 full.bak 中出现的写法一致。只读。

口径：被改后的 dir（如 M500_11308）→ 在 full.bak 的行里搜「忽略大小写匹配的写法」，
      统计出现的写法集合；若官方只有一种写法且与现役一致 → 通过。
"""
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
TOOLS = BASE.parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import trim_manifest as tm  # noqa: E402
import UnityPy  # noqa: E402

CDN = ROOT / "server" / "data" / "cdn"


def load(path):
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("no ResData in %s" % path)


def rows(lists):
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                yield lst, it.get("assetBundleName") or "", r


def main():
    _h, sc, lc, _e, _t = load(CDN / "ResConfigLocal")
    _h, sf, lf, _e, _t = load(CDN / "ResConfigLocal.full.bak")
    _h, sp, lp, _e, _t = load(CDN / "ResConfigLocal.pre_recase_spine.bak")

    # 被改包及其新 dir
    pre = defaultdict(dict)
    for lst, b, r in rows(lp):
        pre[tm.norm(b)][str(r.get("hashCode") or "")] = r.get("pathKey") or ""
    fixed_dirs = {}
    for lst, b, r in rows(lc):
        n = tm.norm(b)
        h = str(r.get("hashCode") or "")
        if n in pre and h in pre[n] and pre[n][h] != (r.get("pathKey") or ""):
            m = re.search(r"/Characters/([^/]+)/", r.get("pathKey") or "", re.I)
            if m:
                fixed_dirs[n] = m.group(1)

    full_text = []
    for lst, b, r in rows(lf):
        full_text.append(r.get("pathKey") or "")
    print("full.bak 行 %d 条；被改包 %d 个" % (len(full_text), len(fixed_dirs)))

    ok = 0
    mismatch = []
    nohit = []
    for n, d in sorted(fixed_dirs.items()):
        found = Counter()
        for pk in full_text:
            for m in re.finditer(re.escape(d), pk, re.I):
                found[m.group(0)] += 1
        if not found:
            nohit.append((n, d))
        elif set(found) == {d}:
            ok += 1
        else:
            mismatch.append((n, d, dict(found)))
    print("== 官方 full.bak 中该 dir 的写法与现役完全一致：%d 个 ==" % ok)
    print("== 官方有写法但与现役不一致：%d 个 ==" % len(mismatch))
    for n, d, f in mismatch[:30]:
        print("   %-42s 现役=%s 官方=%s" % (n[:42], d, f))
    print("== 官方 full.bak 里搜不到该 dir（无官方模板可依）：%d 个 ==" % len(nohit))
    for n, d in nohit[:40]:
        print("   %-42s dir=%s" % (n[:42], d))


if __name__ == "__main__":
    main()
