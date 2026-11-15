"""扫描 android3060 包里的 PC shader blob（platforms 不含 5=GLES/Android）。

判据（确定性，不依赖与 APK 逐字节比对）：
  读 Shader 对象的 typetree，取 `platforms` 数组。
  4=D3D11(PC) / 5=GLES(Android)。不含 5 → 客户端加载时报
  "Desired shader compiler platform 5 is not available in shader blob"。

用法：
  python scan_pc_shaders.py --one <包文件名>            # 只看一个包
  python scan_pc_shaders.py --grep spine               # 只扫文件名含 spine 的包
  python scan_pc_shaders.py --all                      # 全量（慢，约 6300 包）
  python scan_pc_shaders.py --all --out pc_shaders.json
低内存：一次只加载一个包，读完即释放。
"""
import argparse
import io
import json
import os
import sys
import time
from pathlib import Path

import UnityPy

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"


def scan_one(path):
    """返回 [(shader名, platforms列表, raw长度), ...]（只含缺 5 的）。"""
    env = UnityPy.load(str(path))
    bad = []
    try:
        for o in env.objects:
            if o.type.name != "Shader":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            plats = tt.get("platforms") or []
            name = (tt.get("m_ParsedForm") or {}).get("m_Name") or "?"
            if 5 not in plats:
                bad.append((name, list(plats), len(o.get_raw_data())))
    finally:
        del env
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--one")
    ap.add_argument("--grep", help="只扫文件名（不含 hash 前缀也算）含该子串的包")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    if a.one:
        p = Path(a.one)
        if not p.is_absolute():
            p = ANDROID / a.one
        bad = scan_one(p)
        print("== %s" % p.name)
        for n, pl, ln in bad:
            print("   PC-BLOB %-40s platforms=%s raw=%d" % (n, pl, ln))
        if not bad:
            print("   OK（没有缺 5 的 shader）")
        return

    files = sorted(fn for fn in os.listdir(ANDROID) if fn.endswith(".ab"))
    if a.grep:
        g = a.grep.lower()
        files = [f for f in files if g in f.lower()]
    elif not a.all:
        ap.error("要么 --one，要么 --grep，要么 --all")
    if a.limit:
        files = files[:a.limit]

    t0 = time.time()
    results = {}
    n_shader_pkgs = 0
    for i, fn in enumerate(files, 1):
        try:
            bad = scan_one(ANDROID / fn)
        except Exception as e:
            print("!! %s 读取失败: %s" % (fn, e), file=sys.stderr, flush=True)
            continue
        if bad:
            n_shader_pkgs += 1
            results[fn] = bad
            print("%s" % fn, flush=True)
            for n, pl, ln in bad:
                print("    PC-BLOB %-40s platforms=%s raw=%d" % (n, pl, ln), flush=True)
        if i % 200 == 0:
            el = time.time() - t0
            print("... %d/%d  (%.1fs, %.2fs/包, 命中 %d)"
                  % (i, len(files), el, el / i, n_shader_pkgs),
                  file=sys.stderr, flush=True)

    print("== 扫完 %d 包，含 PC shader 的包 %d 个" % (len(files), n_shader_pkgs))
    if a.out:
        io.open(a.out, "w", encoding="utf-8").write(
            json.dumps(results, ensure_ascii=False, indent=1))
        print("清单 -> %s" % a.out)


if __name__ == "__main__":
    main()
