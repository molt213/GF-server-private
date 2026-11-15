"""M4: index the mobile assets inside the frozen APK's data files.

Scans the extracted APK copy  gfserver/apk_cn/assets/bin/Data/<md5>  and records
name -> (file, path_id) for every Shader / Texture2D / Sprite object, so the
PC->Android repack pipeline can pull mobile payloads without rescanning the APK
for every bundle (the M8 proof scripts rescanned; that does not scale).

The index JSON goes to STDOUT; progress goes to STDERR. 落盘由 Bash 重定向完成
(工具不写文件, 与仓库里其它 tools 一致).

  python tools/build_mobile_index.py > tools/mobile_asset_index.json 2> tools/_idx.log

Shape:
  {"shaders": {name: {"f": datafile, "p": path_id}},
   "textures": {...}, "sprites": {...}}
"""
import json
import os
import re
import sys
import time

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
APK_DATA = os.path.join(os.path.dirname(BASE), "apk_cn", "assets", "bin", "Data")
ASSET_MAP = os.path.join(os.path.dirname(os.path.dirname(BASE)),
                         "gfport", "port", "out", "mobile_assetmap.json")
WANT = ("Shader", "Texture2D", "Sprite")
# every data file is a 32-char lowercase hex name
SAFE_FILE = re.compile(r"^[0-9a-f]{32}$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def shader_name(obj):
    try:
        d = obj.read().export()
    except Exception:
        return None
    if isinstance(d, str):
        d = d.encode("utf-8", "replace")
    m = re.search(rb'Shader "([^"]+)"', d)
    return m.group(1).decode("utf-8", "replace") if m else None


def obj_name(obj):
    try:
        return obj.peek_name() or None
    except Exception:
        pass
    try:
        return obj.read().m_Name or None
    except Exception:
        return None


def main():
    if not os.path.isdir(APK_DATA):
        sys.exit("missing extracted APK data dir: " + APK_DATA)
    with open(ASSET_MAP, encoding="utf-8") as f:
        amap = json.load(f)
    files = sorted(os.listdir(APK_DATA))
    log("data files: %d, assetmap: %d" % (len(files), len(amap)))

    idx = {"shaders": {}, "textures": {}, "sprites": {}}
    bucket = {"Shader": "shaders", "Texture2D": "textures", "Sprite": "sprites"}
    t0 = time.time()
    scanned = skipped = failed = bad = 0
    for i, fn in enumerate(files):
        if not SAFE_FILE.match(fn):
            bad += 1
            continue
        types = set(amap.get(fn) or ())
        if not (types & set(WANT)):
            skipped += 1
            continue
        try:
            env = UnityPy.load(os.path.join(APK_DATA, fn))
            for o in env.objects:
                t = o.type.name
                if t not in bucket:
                    continue
                nm = shader_name(o) if t == "Shader" else obj_name(o)
                if nm and nm not in idx[bucket[t]]:
                    idx[bucket[t]][nm] = {"f": fn, "p": o.path_id}
            del env
            scanned += 1
        except Exception:
            failed += 1
        if (i + 1) % 1000 == 0:
            log("  %d/%d scanned=%d skipped=%d failed=%d bad=%d (%.0fs)"
                % (i + 1, len(files), scanned, skipped, failed, bad,
                   time.time() - t0))
    json.dump(idx, sys.stdout, ensure_ascii=False)
    log("index: shaders=%d textures=%d sprites=%d (%.1fs)"
        % (len(idx["shaders"]), len(idx["textures"]), len(idx["sprites"]),
           time.time() - t0))


if __name__ == "__main__":
    main()
