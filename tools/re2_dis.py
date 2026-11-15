"""Read-only ARM64 disassembler for libil2cpp (file on disk).

Usage: python re2_dis.py <va_hex> [n_insn] [--bytes]
Resolves adrp/add and adrp/ldr pairs to C strings in the loaded segments,
and annotates BL/B targets with symmap.tsv names.

Only reads D:\\claude\\gf\\gfport\\port\\out\\{arm64-v8a_libil2cpp.so,symmap.tsv}.
"""
import os
import struct
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_MEM, ARM64_OP_REG

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
SYM = OUT / "symmap.tsv"
RTDIR = Path(r"D:\claude\gf\gfserver\tools")
RT_SEGS = sorted(RTDIR.glob("_seg_*.bin"))
RT_CHUNK = 0x800000
META = OUT / ("metadata.memfix.dat" if os.environ.get("GF_META", "memfix") == "memfix"
              else "metadata.final.dat")
USAGE_BASE = 0x7E5F368

SECTIONS = ["stringLiteral", "stringLiteralData", "string", "events", "properties",
            "methods", "parameterDefaultValues", "fieldDefaultValues",
            "fieldAndParameterDefaultValueData", "fieldMarshaledSizes", "parameters",
            "fields", "genericParameters", "genericParameterConstraints",
            "genericContainers", "nestedTypes", "interfaces", "vtableMethods",
            "interfaceOffsets", "typeDefinitions", "rgctxEntries", "images",
            "assemblies", "metadataUsageLists", "metadataUsagePairs", "fieldRefs",
            "referencedAssemblies", "attributesInfo", "attributeTypes",
            "unresolvedVirtualCallParameterTypes", "unresolvedVirtualCallParameterRanges",
            "windowsRuntimeTypeNames", "windowsRuntimeStrings"]


def build_slot_resolver():
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    m = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
    rel = dict(zip(roff[m].tolist(), radd[m].tolist()))
    mf = open(META, "rb")
    mf.seek(8)
    pairs_raw = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs_raw[2 * i], pairs_raw[2 * i + 1]
    mf.seek(off["metadataUsagePairs"])
    pr = np.frombuffer(mf.read(cnt["metadataUsagePairs"]), dtype="<u4").reshape(-1, 2)
    dst2enc = dict(zip(pr[:, 0].tolist(), pr[:, 1].tolist()))
    mf.seek(off["stringLiteralData"])
    ldata = mf.read(cnt["stringLiteralData"])
    mf.seek(off["stringLiteral"])
    ltbl = mf.read(cnt["stringLiteral"])

    def lit(i):
        ln, di = struct.unpack_from("<II", ltbl, i * 8)
        return ldata[di:di + ln].decode("utf-8", "replace")

    def cell2str(cell):
        a = rel.get(cell)
        if a is None:
            return None
        enc = dst2enc.get((a - USAGE_BASE) // 8)
        if enc is None:
            return None
        kind = enc >> 29
        if kind != 5:
            return "<usage kind %d>" % kind
        return lit(enc & 0x1FFFFFFF)
    return cell2str


SLOT = build_slot_resolver()


def load_sym():
    rev = {}
    with SYM.open("r", encoding="utf-8", errors="replace") as fh:
        next(fh, None)
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if len(p) < 5:
                continue
            try:
                va = int(p[4], 16)
            except ValueError:
                continue
            if va > 0:
                rev.setdefault(va, p[0])
    return rev


def segments(f):
    f.seek(0)
    hdr = f.read(64)
    e_phoff, = struct.unpack_from("<Q", hdr, 0x20)
    e_phentsize, e_phnum = struct.unpack_from("<HH", hdr, 0x36)
    f.seek(e_phoff)
    ph = f.read(e_phentsize * e_phnum)
    segs = []
    for i in range(e_phnum):
        o = i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", ph, o)
        p_off, p_va, p_pa, p_fsz, p_msz = struct.unpack_from("<QQQQQ", ph, o + 8)
        if p_type == 1 and p_fsz:
            segs.append((p_va, p_fsz, p_off, p_flags))
    return segs


def va2off(segs, va):
    for va0, fsz, off, fl in segs:
        if va0 <= va < va0 + fsz:
            return off + (va - va0)
    return None


def cstr(raw, off, limit=160):
    if off is None or off < 0 or off >= len(raw):
        return None
    end = raw.find(b"\x00", off, off + limit)
    if end < 0:
        return None
    b = raw[off:end]
    try:
        s = b.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not s or sum(32 <= ord(c) < 127 or ord(c) > 127 for c in s) < len(s) * 0.8:
        return None
    return s


def main():
    va = int(sys.argv[1], 0)
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    show_bytes = "--bytes" in sys.argv
    rev = load_sym()
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    with SO.open("rb") as f:
        raw = f.read()
        segs = segments(f)

    # Runtime page dump (decrypted method bodies) preferred when available:
    # _seg_<i>.bin is the image chunk starting at VA i*0x800000.
    def rt_read(addr, size):
        idx = addr // RT_CHUNK
        p = RTDIR / ("_seg_%d.bin" % idx)
        if not p.exists():
            return None
        off = addr % RT_CHUNK
        d = p.read_bytes()
        return d[off:off + size] if off + size <= len(d) else None

    code = rt_read(va, n * 4)
    if code is None:
        off = va2off(segs, va)
        if off is None:
            raise SystemExit("VA not in a file-backed segment: %#x" % va)
        code = raw[off:off + n * 4]
    insns = list(md.disasm(code, va))
    pages = {}
    for ins in insns:
        line = "%#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if show_bytes:
            line = "%#010x  %-8s %-32s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic == "adrp" and len(ins.operands) == 2 and ins.operands[1].type == ARM64_OP_IMM:
            pages[ins.operands[0].reg] = ins.operands[1].imm
        elif ins.mnemonic == "add" and len(ins.operands) == 3 and ins.operands[2].type == ARM64_OP_IMM \
                and ins.operands[1].reg in pages:
            tgt = pages[ins.operands[1].reg] + ins.operands[2].imm
            s = cstr(raw, va2off(segs, tgt))
            if s:
                line += '   ; "%s"' % s.replace("\\", "\\\\").replace('"', '\\"')
            sym = rev.get(tgt)
            if sym:
                line += "   ; -> " + sym
        elif ins.mnemonic == "ldr" and len(ins.operands) == 2 and ins.operands[1].type == ARM64_OP_MEM \
                and ins.operands[1].mem.base in pages:
            tgt = pages[ins.operands[1].mem.base] + ins.operands[1].mem.disp
            s = SLOT(tgt)
            if s is not None:
                line += '   ; slot %#x = "%s"' % (tgt, s.replace("\\", "\\\\").replace('"', '\\"'))
        elif ins.mnemonic == "ldr" and len(ins.operands) == 3 and ins.operands[2].type == ARM64_OP_MEM \
                and ins.operands[2].mem.base == ins.operands[1].reg and ins.operands[1].reg in pages:
            tgt = pages[ins.operands[1].reg] + ins.operands[2].mem.disp
            s = cstr(raw, va2off(segs, tgt))
            if s:
                line += '   ; *"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')
        if ins.mnemonic in ("bl", "b", "cbz", "cbnz", "tbz", "tbnz") and ins.operands:
            last = ins.operands[-1]
            if last.type == ARM64_OP_IMM:
                sym = rev.get(last.imm)
                if sym:
                    line += "   ; -> " + sym
        if ins.mnemonic.startswith("ret") or ins.mnemonic in ("br", "blr"):
            print(line)
            if ins.mnemonic.startswith("ret"):
                break
            continue
        print(line)


if __name__ == "__main__":
    main()
