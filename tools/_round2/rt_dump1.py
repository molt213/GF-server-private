"""从运行中客户端 /proc/<pid>/mem 按页 dump 一段 libil2cpp 文件 VA 区间到本地文件。

用法: python rt_dump1.py <meta_idx> [--out f.bin] [--pad 0x100]
输出可直接喂给 rtdis.py 的参数行。

运行态基址实测 0x400023a00000（libil2cpp 首个 r--p 段 offset 0 = 文件 VA 0）。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
ADB = os.environ.get("GF_ADB", r"E:\Program Files\Netease\MuMu\nx_main\adb.exe")
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "17009")
BASE = int(os.environ.get("GF_BASE", "0x400023a00000"), 0)

args = [a for a in sys.argv[1:] if not a.startswith("--")]
mid = int(args[0])
pad = int(sys.argv[sys.argv.index("--pad") + 1], 0) if "--pad" in sys.argv else 0x100

D = np.load(OUT / "symmap.npz")
VA = D["va"]
va = int(VA[mid])
nxt = int(np.sort(VA[VA > va])[0])
size = min(nxt - va, 0x4000) + pad

start_va = va & ~0xFFF
end_va = (va + size + 0xFFF) & ~0xFFF
buf = b""
pg = (BASE + start_va) >> 12
npg = (end_va - start_va) // 4096
for k in range(npg):
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd if=/proc/%s/mem bs=4096 skip=%d count=1 2>/dev/null"
                        % (PID, pg + k)], capture_output=True)
    if len(r.stdout) < 4096:
        raise SystemExit("short read page %d (%d bytes): %r"
                         % (pg + k, len(r.stdout), r.stderr[-200:]))
    buf += r.stdout

outp = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "rt_%d.bin" % mid
Path(outp).write_bytes(buf)
print("wrote %s  %d bytes  file-va %#x .. %#x" % (outp, len(buf), start_va, end_va))
print("python rtdis.py --page %s --off %#x --va %#x --size %#x"
      % (outp, start_va, va, size))
