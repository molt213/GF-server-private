"""按 VA（symmap.tsv）反汇编运行时内存里的方法体。

dump_rt_dis.py 用 symmap.npz 的 va（10-07 旧版），与本轮 tsv（10-19）不一致；
这个变体直接吃 VA：GF_VA=0x3807f68 GF_PID=10004 python _dis_va.py [--max 1200]

分支名反查用 symmap.tsv（va -> name）。只 dd 目标地址附近的页（低内存）。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
ADB = r"E:\Program Files\Netease\MuMu\nx_device\15.0\shell\adb.exe"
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
        # MuMu 的 exec-out 会把 dd 的统计行（stderr，~75B "1.00 s, 3.9 M/s"）
        # 混进 stdout 尾部 —— 必须截回整页，否则后续页全部错位。
        data = data[:PAGE] if len(data) >= PAGE else data.ljust(PAGE, b"\0")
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


def tsv_vmap():
    """symmap.tsv -> {va: name}（一行一方法，流式解析）。"""
    m = {}
    with open(OUT / "symmap.tsv", encoding="utf-8", errors="replace") as f:
        next(f)
        for line in f:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 6:
                continue
            try:
                va = int(parts[4], 16)
            except ValueError:
                continue
            if va:
                m[va] = parts[0]
    return m


def main():
    va = int(os.environ["GF_VA"], 0)
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 400
    base = maps_base() or BASE
    code = read_mem(base + va, 0x2000)
    segs = segments()
    vmap = tsv_vmap()

    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_REG

    def ro_bytes(vaddr, n=96):
        for s_va, fsz, s_off, fl in segs:
            if s_va <= vaddr < s_va + fsz and not (fl & 1):
                with open(SO, "rb") as f2:
                    f2.seek(s_off + (vaddr - s_va))
                    return f2.read(n)
        return None

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    print("va=%#x base=%#x real=%#x" % (va, base, base + va))
    pending_page = None

    def _iter_words(code, va):
        """逐 4 字节解码：单条坏指令跳过，不让整个流断掉。"""
        a = va
        for i in range(0, len(code) - 3, 4):
            word = code[i:i + 4]
            got = next(iter(md.disasm(word, a)), None)
            if got is None:
                print("  %#010x  .byte  0x%02x%02x%02x%02x   ; bad"
                      % (a, word[3], word[2], word[1], word[0]))
            else:
                yield got
            a += 4

    for ins in _iter_words(code, va):
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic in ("bl", "b") and ins.operands:
            tgt = ins.operands[0].imm
            if tgt in vmap:
                line += "   ; -> %s" % vmap[tgt]
        if ins.mnemonic == "adrp" and len(ins.operands) == 2:
            pending_page = ins.operands[1].imm
            line += "   ; page %#x" % pending_page
        elif ins.mnemonic in ("add", "ldr") and len(ins.operands) == 3 \
                and ins.operands[1].type == ARM64_OP_REG \
                and isinstance(ins.operands[2].imm, int):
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
