"""全 CDN 建立 shader 名 → 移动版([5]) raw 的源索引。

扫描 android3060 所有包，收集每个 Shader 对象的 (名, platforms, raw)。
凡是 platforms 含 5 的，按名字存一份 raw 到 tools/_shader_src/<安全名>.bin，
并写 tools/shader_src_index.json：{name: {platforms, size, from_bundle, file}}。
低内存：一次只加载一个包；raw 按名字去重（同名同长度只留一份）。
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
ANDROID = BASE.parent / "server" / "data" / "cdn" / "android3060"
OUTDIR = BASE / "_shader_src"
INDEX = BASE / "shader_src_index.json"


def safe(nm):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", nm)[:80]


def main():
    OUTDIR.mkdir(exist_ok=True)
    files = sorted(fn for fn in os.listdir(ANDROID) if fn.endswith(".ab"))
    index = {}
    if INDEX.exists():
        index = json.loads(INDEX.read_text(encoding="utf-8"))
    t0 = time.time()
    for i, fn in enumerate(files, 1):
        try:
            env = UnityPy.load(str(ANDROID / fn))
        except Exception as e:
            print("!! %s: %s" % (fn, e), file=sys.stderr, flush=True)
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
                # 已有更短/更早的版本就不覆盖（同名的 [5] blob 内容应一致）
                if rec and rec.get("size") == len(raw):
                    continue
                h = hashlib.sha256(raw).hexdigest()[:12]
                fname = "%s.%s.bin" % (safe(nm), h)
                (OUTDIR / fname).write_bytes(raw)
                index[nm] = {"platforms": list(pl), "size": len(raw),
                             "from_bundle": fn, "file": fname}
                print("+ %-46s size=%-7d <- %s" % (nm, len(raw), fn[:40]), flush=True)
        finally:
            del env
        if i % 500 == 0:
            print("... %d/%d (%.0fs)" % (i, len(files), time.time() - t0),
                  file=sys.stderr, flush=True)
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print("== 共 %d 个 [5] shader 源 -> %s" % (len(index), INDEX))


if __name__ == "__main__":
    main()
