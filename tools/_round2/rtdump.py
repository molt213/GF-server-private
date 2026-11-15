"""从运行中客户端 /proc/<pid>/mem 按页 dump 指定 VA 区间（低内存，一次 dd 一段）。

用法:
  python rtdump.py <out_dir> <va>:<size> [<va>:<size> ...]
例:
  python rtdump.py D:/claude/gf/gfserver/tools/_round2 0x37b0cd4:0x444

输出: <out_dir>/<alg_va_hex>.bin（页对齐），stdout 每段打印
      PDUMP <file> <off> <va> <size>
其中 off 是该段在 .so 内的文件偏移（= 页对齐 VA，首段 vaddr==offset）。

环境变量: GF_SERIAL（默认 127.0.0.1:16384）、GF_PID（默认自动查）。
基址: libil2cpp.so 第一个 r--p 段的 base（实测 0x400023a00000）。
"""
import os
import subprocess
import sys
from pathlib import Path

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PKG = "com.sunborn.girlsfrontline.cn"
BASE = 0x400023a00000


def run_on_device(args):
    """按参数列表调 adb（不拼接命令字符串）。"""
    return subprocess.run([ADB, "-s", SERIAL] + list(args),
                          capture_output=True, shell=False, check=False)


def find_pid():
    p = os.environ.get("GF_PID")
    if p:
        return p
    r = run_on_device(["exec-out", "pidof", PKG])
    return r.stdout.decode().strip().split("\n")[0].strip()


def main():
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    P = find_pid()
    print("# pid=%s base=%#x" % (P, BASE))
    for spec in sys.argv[2:]:
        va_s, sz_s = spec.split(":")
        va = int(va_s, 0)
        size = int(sz_s, 0)
        alg = va & ~0xFFF
        end = (va + size + 0xFFF) & ~0xFFF
        npages = (end - alg) >> 12
        rva = BASE + alg
        if alg < 0x1000000:
            rva = alg  # 堆/绝对地址
        args = ["exec-out", "dd", "if=/proc/%s/mem" % P, "bs=4096",
                "skip=%d" % (rva >> 12), "count=%d" % npages]
        r = run_on_device(args)
        data = r.stdout
        want = npages * 4096
        f = out_dir / ("%x.bin" % alg)
        if len(data) > want:
            # adb exec-out 会把设备端 dd 的 stderr 统计一起塞进同一条流；
            # 它是进程退出时才打印的，故多出来的字节在尾部。
            print("  note: %d extra bytes (dd stderr merged), tail=%r"
                  % (len(data) - want, data[want:want + 80]))
            data = data[:want]
        f.write_bytes(data)
        print("PDUMP %s %#x %#x %#x   (got %d bytes, want %d)"
              % (f, alg, va, size, len(data), want))
        if len(data) != want:
            print("  WARN short read stderr=%r" % r.stderr[-200:])


main()
