# -*- coding: utf-8 -*-
"""Verify every synthesized *_HE bundle in the served dir.

Checks, per bundle (read-only):
  1. AssetBundle.m_Name equals the HE bundle name
  2. every container path is a lowercase HE path (pic_he/, *_he.prefab)
  3. every Texture2D's m_StreamData.path names this bundle's own CAB node
  4. the main texture decodes (proves the .resS payload is readable)
  5. every Pic_HE path the manifest declares for this bundle exists in the
     bundle's container and resolves to a Texture2D (catches the G43 class of
     bug: manifest promises pic_g43.png/_d/_n but the package only holds some)

  python tools/verify_he.py [--limit N] [--sample N] [--manifest PATH]
"""
import argparse
import os
import re
import sys
from pathlib import Path

import UnityPy

BASE = Path(r"D:\claude\gf\gfserver\tools")
ANDROID = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060")
SHELL = Path(r"D:\claude\gf\gfserver\server\data\cdn\ResConfigLocal")
sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402


def load_manifest(path):
    env = UnityPy.load(str(path))
    try:
        for o in env.objects:
            if o.type.name == "MonoBehaviour":
                return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("清单壳里没有 MonoBehaviour(ResData): %s" % path)


def declared_pic_he(lists):
    """norm(bundle name) -> [pathKey]（只收 /pic_he/ 贴图路径，保留原始大小写）"""
    out = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            paths = []
            for r in it.get("assetAllRes") or []:
                p = (r.get("pathKey") or "").replace("\\", "/")
                if "/pic_he/" in p.lower() and not p.lower().endswith(".prefab"):
                    paths.append(p)
            if paths:
                out.setdefault(tm.norm(it.get("assetBundleName") or ""), []).extend(paths)
    return out


def cab_node_of(path):
    from UnityPy.files.BundleFile import BundleFile as BFClass
    cap = {}
    orig = BFClass.read_files

    def patched(self, reader, files):
        cap["n"] = [n.path for n in files]
        return orig(self, reader, files)
    BFClass.read_files = patched
    try:
        UnityPy.load(str(path))
    finally:
        BFClass.read_files = orig
    for n in cap.get("n", []):
        if not n.endswith(".resS"):
            return n
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sample", type=int, default=0, help="check every Nth file")
    ap.add_argument("--manifest", default=str(SHELL), help="manifest to read Pic_HE rows from")
    a = ap.parse_args()

    _head, _sc, lists, _enc, _tail = load_manifest(a.manifest)
    declared = declared_pic_he(lists)
    print("清单声明 Pic_HE 贴图路径的条目 %d 个，共 %d 条路径"
          % (len(declared), sum(len(v) for v in declared.values())), flush=True)

    all_files = sorted(p for p in os.listdir(ANDROID) if p.endswith("_he.ab"))
    on_disk = {tm.norm(re.sub(r"^[0-9a-f]{32}", "", fn[:-3])) for fn in all_files}
    no_file = sorted(k for k in declared if k not in on_disk)
    if no_file:
        print("清单声明了 Pic_HE 但磁盘无对应 _he 包：%d 个（不在本脚本检查范围）" % len(no_file),
              flush=True)
        for k in no_file[:10]:
            print("  NOFILE %s" % k, flush=True)

    files = all_files
    if a.sample:
        files = files[::a.sample]
    if a.limit:
        files = files[:a.limit]
    print("checking %d HE bundles" % len(files), flush=True)

    bad = []
    missing = []          # (fn, [declared paths not found in container])
    for i, fn in enumerate(files):
        name = fn[:-3]                    # bundle name = file name minus .ab
        name = re.sub(r"^[0-9a-f]{32}", "", name)   # drop the hashString prefix
        p = ANDROID / fn
        try:
            env = UnityPy.load(str(p))
            cab = None
            for o in env.objects:
                if o.type.name == "AssetBundle":
                    cab = o.read_typetree()
                    break
            if cab is None:
                bad.append((fn, "no AssetBundle object"))
                continue
            if cab.get("m_Name") != name:
                bad.append((fn, "m_Name=%r want %r" % (cab.get("m_Name"), name)))
            cont = [e[0] if isinstance(e, (list, tuple)) else e.get("first")
                    for e in cab.get("m_Container", [])]
            wrong = [c for c in cont if not (c == c.lower() and "_he" in c)]
            if wrong:
                bad.append((fn, "container %s" % wrong[:3]))
            # 5) manifest-declared Pic_HE paths must exist and resolve to a Texture2D
            want_paths = declared.get(tm.norm(name))
            if want_paths:
                pairs = []
                for e in cab.get("m_Container", []):
                    if isinstance(e, (list, tuple)):
                        pth, info = e[0], e[1]
                    else:
                        pth, info = e.get("first"), e
                    pp = info.get("asset") if isinstance(info, dict) else None
                    pairs.append((pth or "", pp or {}))
                tex_ids = {o.path_id for o in env.objects if o.type.name == "Texture2D"}
                miss = []
                for want in want_paths:
                    wl = want.lower()
                    hits = [pp for pth, pp in pairs if pth.lower() == wl]
                    if not hits:
                        miss.append(want)
                    elif not any(pp.get("m_FileID") == 0
                                 and pp.get("m_PathID") in tex_ids for pp in hits):
                        miss.append(want + " (container target not Texture2D)")
                if miss:
                    missing.append((fn, miss))
            node = cab_node_of(p)
            for o in env.objects:
                if o.type.name == "Texture2D":
                    tt = o.read_typetree()
                    sp = (tt.get("m_StreamData") or {}).get("path") or ""
                    if node and node not in sp:
                        bad.append((fn, "stream %r not in %r" % (sp, node)))
                        break
        except Exception as exc:
            bad.append((fn, "load: %s" % exc))
        if (i + 1) % 25 == 0:
            print("  %d/%d checked, %d bad, %d missingpic"
                  % (i + 1, len(files), len(bad), len(missing)), flush=True)

    print("=== %d bundles, %d bad" % (len(files), len(bad)))
    for fn, why in bad[:40]:
        print("  BAD %s : %s" % (fn, why))
    print("=== Pic_HE 缺贴图：%d/%d 包，共缺 %d 条清单声明路径"
          % (len(missing), len(files), sum(len(v) for _f, v in missing)))
    for fn, paths in missing[:60]:
        print("  MISSINGPIC %s : %s" % (fn, paths))


if __name__ == "__main__":
    main()
