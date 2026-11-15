"""从 APK（apk_cn/assets/bin/Data，11537 个移动原包）建 shader 源索引。

与 build_shader_src_index.py 同一格式（tools/_shader_src/ + shader_src_index.json），
已存在的条目跳过（同名同长度）。低内存：一次一个文件。
"""
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import UnityPy

BASE = Path(__file__).resolve().parent
APK_DATA = BASE.parent / "apk_cn" / "assets" / "bin" / "Data"
OUTDIR = BASE / "_shader_src"
INDEX = BASE / "shader_src_index.json"


def safe(nm):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", nm)[:80]


def main():
    OUTDIR.mkdir(exist_ok=True)
    index = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}
    files = sorted(os.listdir(APK_DATA))
    t0 = time.time()
    for i, fn in enumerate(files, 1):
        p = APK_DATA / fn
        if not p.is_file():
            continue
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
                pl = tt.get("platforms") or []
                if not nm or 5 not in pl:
                    continue
                raw = o.get_raw_data()
                rec = index.get(nm)
                if rec and rec.get("size") == len(raw):
                    continue
                h = hashlib.sha256(raw).hexdigest()[:12]
                fname = "%s.%s.bin" % (safe(nm), h)
                (OUTDIR / fname).write_bytes(raw)
                index[nm] = {"platforms": list(pl), "size": len(raw),
                             "from_bundle": "apk:" + fn, "file": fname}
                print("+ %-46s size=%-7d <- apk:%s" % (nm, len(raw), fn[:16]), flush=True)
        finally:
            del env
        if i % 1000 == 0:
            print("... %d/%d (%.0fs, 已有 %d)" % (i, len(files), time.time() - t0, len(index)),
                  file=sys.stderr, flush=True)
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print("== 合计 %d 个 [5] shader 源" % len(index))


if __name__ == "__main__":
    main()
