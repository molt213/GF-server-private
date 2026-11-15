"""按页 dump 客户端进程内存的一个 VA 区间（低内存：一次 dd 一段），
直接交给 capstone 反汇编并打印（不落盘，避免任何路径处理）。

用法:
  python dump_dis_va.py <fileVA> <nbytes> [--abs] [--str]
基址默认 0x400023a00000（libil2cpp 首段），可用 GF_BASE 覆盖；PID 用 GF_PID。
"""
import os
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "")
BASE = int(os.environ.get("GF_BASE", "0x400023a00000"), 0)

va = int(sys.argv[1], 0)
nbytes = int(sys.argv[2], 0)
ABS = ("--abs" in sys.argv) or va > 0x1000000000

if not PID:
    r = subprocess.run([ADB, "-s", SERIAL, "shell",
                        "pidof com.sunborn.girlsfrontline.cn"], capture_output=True)
    PID = r.stdout.decode().strip().split()[0]

addr = va if ABS else BASE + va
start_page = addr >> 12
off = addr & 0xFFF
npages = (off + nbytes + 4095) // 4096
print("pid=%s addr=%#x page=%d off=%#x npages=%d"
      % (PID, addr, start_page, off, npages))

r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                    "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                    "skip=%d" % start_page, "count=%d" % npages],
                   capture_output=True)
data = r.stdout
print("got %d bytes (stderr=%r)" % (len(data), r.stderr[-120:]))
code = data[off:off + nbytes]

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
n = 0
for ins in md.disasm(code, va):
    print("  0x%08x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str))
    n += 1
print("== %d instructions" % n)
