"""从运行中客户端 dump 指定 VA 附近的页（方法体被反作弊加密时用）并反汇编。

用法：
  python dumpva.py <va> [npages] [--dis N]
  va 是 libil2cpp 文件 VA（运行时地址 = 0x400023a00000 + va，与 .so 段一致）。
  不落盘：只按页读内存 + 反汇编打印。
"""
import os
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "17009")
BASE = 0x400023a00000


def cur_pid():
    r = subprocess.run([ADB, "-s", SERIAL, "shell", "pidof",
                        "com.sunborn.girlsfrontline.cn"],
                       capture_output=True, text=True)
    parts = (r.stdout or "").strip().split()
    return parts[0] if parts else PID


def read_pages(pg, cnt):
    r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                        "dd", "if=/proc/%s/mem" % cur_pid(), "bs=4096",
                        "skip=%d" % pg, "count=%d" % cnt],
                       capture_output=True)
    return r.stdout


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    va = int(args[0], 0)
    npages = int(args[1]) if len(args) > 1 else 1
    start_page = (BASE + va) >> 12
    data = read_pages(start_page, npages)
    off = (BASE + va) & 0xFFF
    print("va %#x -> %d bytes, start_page=%d, off=%#x" % (va, len(data), start_page, off))
    ndis = int(sys.argv[sys.argv.index("--dis") + 1]) if "--dis" in sys.argv else 80
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    n = 0
    for ins in md.disasm(data[off:off + 4 * ndis], va):
        print("  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str))
        n += 1
    print("  # %d instructions" % n)


main()
