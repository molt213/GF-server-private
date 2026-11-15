# S11 复核：全量扫描 apk_cn/assets/bin/Data（移动原包）里的 Shader 名集合，
# 判定 5 个残留 shader 是否真的「在 APK 里完全不存在」，并收集可替代的近似 shader。
# 只读。输出 JSON 到 _m33verify/s11_apk_shaders.json
import io
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
APK_DATA = ROOT / "apk_cn" / "assets" / "bin" / "Data"
OUT = Path(__file__).resolve().parent / "s11_apk_shaders.json"

WANT = [
    "Unity Shaders Book/Chapter 9/Shadow",
    "Legacy Shaders/Specular",
    "SharpShader/sfx/mask",
    "SharpShader/sfx/all",
    "Particles/Standard Surface",
]


def main():
    files = sorted(fn for fn in os.listdir(APK_DATA) if (APK_DATA / fn).is_file())
    print("APK Data 文件数 %d" % len(files), flush=True)
    allsh = {}       # name -> {platforms:[...], bundles:[...]}
    hits = {w: [] for w in WANT}
    t0 = time.time()
    nread = 0
    for i, fn in enumerate(files, 1):
        p = APK_DATA / fn
        try:
            env = UnityPy.load(str(p))
        except Exception:
            continue
        try:
            for o in env.objects:
                if o.type.name != "Shader":
                    continue
                try:
                    tt = o.read_typetree()
                except Exception:
                    continue
                nm = (tt.get("m_ParsedForm") or {}).get("m_Name")
                if not nm:
                    continue
                pl = list(tt.get("platforms") or [])
                rec = allsh.setdefault(nm, {"platforms": set(), "bundles": []})
                rec["platforms"].update(pl)
                if len(rec["bundles"]) < 4:
                    rec["bundles"].append(fn)
                if nm in hits and len(hits[nm]) < 8:
                    hits[nm].append({"bundle": fn, "platforms": pl})
            nread += 1
        finally:
            del env
        if i % 2000 == 0:
            print("... %d/%d (%.0fs, 已见 shader 名 %d)"
                  % (i, len(files), time.time() - t0, len(allsh)), flush=True)

    out = {
        "apk_files": len(files),
        "apk_files_read": nread,
        "shader_names_total": len(allsh),
        "wanted": {w: hits[w] for w in WANT},
        "all_names": {k: {"platforms": sorted(v["platforms"]),
                          "bundles": v["bundles"]}
                      for k, v in sorted(allsh.items())},
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("== 扫完 %d 文件（成功读 %d），APK 内 shader 名共 %d 个 -> %s"
          % (len(files), nread, len(allsh), OUT), flush=True)
    for w in WANT:
        print("   [%s] APK 命中 %d 处: %s" % (w, len(hits[w]), hits[w][:3]))


if __name__ == "__main__":
    main()
