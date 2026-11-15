"""反汇编**运行中**客户端进程里的方法体（磁盘加密的方法也能看），并注解：
  - BL/B 目标 -> symmap 精确方法名（例如 ProtoMsg.S_SetTeamInfo::get_Uid）
  - adrp+ldr/str 槽 -> metadata 字符串字面量（JSON 键名）
用法:
  python dis_live.py <va_hex> [size=0x400]
  python dis_live.py <va_hex> --midx <metadata方法下标>   # 自动算 size
数据: /proc/<pid>/mem 按页 dd（需 root adb；本机 adb shell 已是 uid 0）。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_MEM

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "11364")
BASE = 0x400023a00000
OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
USAGE_BASE = 0x7E5F368

META_FILE = OUT / ("metadata.memfix.dat" if os.environ.get("GF_META", "memfix") == "memfix"
                   else "metadata.final.dat")

_cp = {}


def page(pg):
    if pg not in _cp:
        r = subprocess.run([ADB, "-s", SERIAL, "exec-out",
                            "dd", "if=/proc/%s/mem" % PID, "bs=4096",
                            "skip=%d" % pg, "count=1"], capture_output=True)
        _cp[pg] = r.stdout
    return _cp[pg]


def mem(va, n):
    out = b""
    a = BASE + va
    while len(out) < n:
        cur = a + len(out)
        b = page(cur >> 12)
        off = cur & 0xFFF
        chunk = b[off:off + (n - len(out))] if b else b""
        if not chunk:
            out += b"\x00" * min(4096 - off, n - len(out))
            continue
        out += chunk
    return out


M = Meta()
D = np.load(OUT / "symmap.npz")
VA = D["va"]
GOOD = VA > 0
IDX = np.nonzero(GOOD)[0]
VMAP = {int(VA[i]): int(i) for i in IDX}
VSET = np.sort(VA[GOOD])


def method_name(midx):
    ms = M.off["methods"]
    nidx, decl = struct.unpack_from("<ii", M.raw, ms + midx * 52)
    d = M.td(decl) if 0 <= decl < M.n_types else None
    tn = (M.s(d["name"]) if d else None) or "?"
    return "%s::%s" % (tn, M.s(nidx) or "?")


# --- 字面量（lit_slot 的 cell2str，用最终版 metadata 的 usage pairs）
_ROFF = np.load(OUT / "cg_roff.npy")
_RADD = np.load(OUT / "cg_radd.npy")
_m = (_RADD >= USAGE_BASE) & (_RADD < USAGE_BASE + 8 * 200000)
REL = dict(zip(_ROFF[_m].tolist(), _RADD[_m].tolist()))
_po, _pc = M.off["metadataUsagePairs"], M.cnt["metadataUsagePairs"]
_PAIRS = np.frombuffer(M.raw, dtype="<u4", count=(_pc // 8) * 2, offset=_po).reshape(-1, 2)
DST2ENC = {int(a): int(b) for a, b in _PAIRS}
_lo, _lc = M.off["stringLiteralData"], M.cnt["stringLiteralData"]
LDATA = M.raw[_lo:_lo + _lc]
_to, _tc = M.off["stringLiteral"], M.cnt["stringLiteral"]
LTBL = M.raw[_to:_to + _tc]


def lit(i):
    ln, di = struct.unpack_from("<II", LTBL, i * 8)
    return LDATA[di:di + ln].decode("utf-8", "replace")


def cell2str(cell):
    a = REL.get(cell)
    if a is None:
        return None
    dst = (a - USAGE_BASE) // 8
    enc = DST2ENC.get(dst)
    if enc is None or (enc >> 29) != 5:
        return None
    return lit(enc & 0x1FFFFFFF)


def main():
    va = int(sys.argv[1], 0)
    size = 0x400
    if "--midx" in sys.argv:
        midx = int(sys.argv[sys.argv.index("--midx") + 1])
        va = int(VA[midx])
        nxt = int(np.sort(VA[VA > va])[0])
        size = min(nxt - va, 0x4000)
        print("# method %d %s va=%#x size=%#x" % (midx, method_name(midx), va, size))
    if "--size" in sys.argv:
        size = int(sys.argv[sys.argv.index("--size") + 1], 0)
    code = mem(va, size)
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    page_reg = {}
    for ins in md.disasm(code, va):
        line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        note = ""
        if ins.mnemonic == "adrp":
            page_reg[ins.reg_name(ins.operands[0].reg)] = ins.operands[1].imm
        elif ins.mnemonic in ("ldr", "str") and len(ins.operands) == 2 \
                and ins.operands[1].type == ARM64_OP_MEM:
            base = ins.reg_name(ins.operands[1].mem.base)
            if base in page_reg and ins.operands[1].mem.index == 0:
                cell = page_reg[base] + ins.operands[1].mem.disp
                s = cell2str(cell)
                if s is not None:
                    note = "   ; %r" % s
        if ins.mnemonic in ("bl", "b") and ins.operands and \
                ins.operands[0].type == ARM64_OP_IMM:
            t = ins.operands[0].imm
            if t in VMAP:
                note += "   -> %s" % method_name(VMAP[t])
            else:
                import bisect
                i = bisect.bisect_right(VSET, t) - 1
                if i >= 0:
                    note += "   -> %s+%#x" % (method_name(VMAP[int(VSET[i])]),
                                              t - int(VSET[i]))
        print(line + note)


main()
