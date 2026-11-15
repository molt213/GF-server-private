"""按运行时内存反汇编被反作弊加密的方法体（低内存：只 dd 目标方法的页）。

用法:
  python dump_rt_dis.py 69508 [--max 300] [--raw]
  GF_PID=11018 GF_SERIAL=127.0.0.1:16384 python dump_rt_dis.py 69508

VA 来源 symmap.npz（按 metadata 方法下标取 va/size）；运行时地址 = BASE + VA
（BASE 由 /proc/pid/maps 里 libil2cpp.so 的映射起点得出，默认 0x400023a00000）。
反汇编用 capstone，bl/b 目标按 symmap 反查名字，adrp+add/ldr 的字面量从磁盘
.so 的只读段读（字面量没有加密）。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11018")
BASE = int(os.environ.get("GF_BASE", "0x400023a00000"), 0)
PAGE = 4096


def maps_base():
    r = subprocess.run([ADB, "-s", SERIAL, "shell",
                        "grep libil2cpp /proc/%s/maps" % PID],
                       capture_output=True, text=True)
    for line in (r.stdout or "").splitlines():
        if "r-xp" in line or "r--p" in line:
            return int(line.split("-")[0], 16)
    return None


def read_mem(addr, n):
    start = addr & ~(PAGE - 1)
    end = addr + n
    chunks = []
    pg = start
    while pg < end:
        r = subprocess.run(
            [ADB, "-s", SERIAL, "exec-out", "dd",
             "if=/proc/%s/mem" % PID, "bs=%d" % PAGE,
             "skip=%d" % (pg // PAGE), "count=1"],
            capture_output=True)
        data = r.stdout or b""
        if len(data) < PAGE:
            data = data.ljust(PAGE, b"\0")
        chunks.append(data)
        pg += PAGE
    blob = b"".join(chunks)
    off = addr - start
    return blob[off:off + n]


def segments():
    with open(SO, "rb") as f:
        hdr = f.read(64)
        e_phoff, = struct.unpack_from("<Q", hdr, 0x20)
        e_phentsize, e_phnum = struct.unpack_from("<HH", hdr, 0x36)
        f.seek(e_phoff)
        ph = f.read(e_phentsize * e_phnum)
    segs = []
    for i in range(e_phnum):
        o = i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", ph, o)
        p_off, p_va, _pa, p_fsz, _msz = struct.unpack_from("<QQQQQ", ph, o + 8)
        if p_type == 1:
            segs.append((p_va, p_fsz, p_off, p_flags))
    return segs


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        raise SystemExit
    mid = int(sys.argv[1])
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 400

    d = np.load(OUT / "symmap.npz")
    VA = d["va"]
    va = int(VA[mid])
    if va <= 0:
        raise SystemExit("method %d has no VA" % mid)
    nxt = np.sort(VA[VA > va])
    size = min(int(nxt[0]) - va, 0x4000) if len(nxt) else 0x1000

    base = maps_base() or BASE
    raw_addr = base + va
    code = read_mem(raw_addr, size)

    segs = segments()
    vmap = {}
    good = np.nonzero(VA > 0)[0]
    for i in good:
        vmap[int(VA[i])] = int(i)

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_REG

    with open(SO, "rb") as f:
        strtab_probe = f.read(0)

    def ro_bytes(vaddr, n=96):
        for s_va, fsz, s_off, fl in segs:
            if s_va <= vaddr < s_va + fsz and not (fl & 1):
                with open(SO, "rb") as f2:
                    f2.seek(s_off + (vaddr - s_va))
                    return f2.read(n)
        return None

    def sname(i):
        # 方法名从 symmap.tsv 读代价高；这里只打印 va，名字由调用方用 findmethod 查
        return ""

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    print("method %d va=%#x size=%#x base=%#x real=%#x" %
          (mid, va, size, base, raw_addr))
    pending_page = None
    for ins in md.disasm(code, va):
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            if tgt in vmap:
                line += "   ; -> method#%d" % vmap[tgt]
        if ins.mnemonic == "adrp" and len(ins.operands) == 2:
            pending_page = ins.operands[1].imm
            line += "   ; page %#x" % pending_page
        elif ins.mnemonic in ("add", "ldr") and len(ins.operands) == 3 \
                and ins.operands[1].type == ARM64_OP_REG \
                and ins.operands[2].type == ARM64_OP_IMM:
            target = ins.operands[2].imm
            if ins.mnemonic == "add" and pending_page is not None:
                target = pending_page + target
            b = ro_bytes(target)
            if b:
                z = b.find(b"\0")
                if 2 < z < 90:
                    try:
                        txt = b[:z].decode("utf-8")
                        if all(32 <= ord(c) < 127 for c in txt):
                            line += "   ; %r" % txt
                    except UnicodeDecodeError:
                        pass
        print(line)
        if ins.mnemonic in ("add", "ldr"):
            pending_page = None
        cap -= 1
        if cap <= 0:
            print("  ... (truncated)")
            break


main()
