"""Memory disassembler with FULL annotations.

= dis_mem.py (works on decrypted in-memory method bodies from so_tail_mem.bin)
+ dis_tool.resolve_adrp_seq (slot annotations: literals / type handles)
+ meta_mem2.bin fallback (masked string literals read from the decrypted
  in-memory global-metadata dump; disk metadata has garbage lengths)
"""
import re
import struct
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
from capstone.arm64 import ARM64_OP_IMM

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool  # noqa: E402

MEM = Path(r"D:\claude\gf\gfserver\tools\so_tail_mem.bin")
MEM_BASE = 0x37F8000
MEMRAW = MEM.read_bytes()

# decrypted in-memory global-metadata (same layout as disk metadata.final.dat)
META = Path(r"D:\claude\gf\gfserver\tools\meta_mem2.bin").read_bytes()
SO_OFF = 272        # stringLiteral table offset
DATA_OFF = 307464   # stringLiteralData offset
DATA_CNT = struct.unpack_from("<i", META, 264)[0] if len(META) > 268 else 0


def lit_mem(k):
    length, sidx = struct.unpack_from("<Ii", META, SO_OFF + k * 8)
    if length <= 0 or length > 2048 or sidx < 0 or sidx + length > len(META) - DATA_OFF:
        return "<bad-lit %d even-in-mem>" % k
    return META[DATA_OFF + sidx: DATA_OFF + sidx + length].decode("utf-8", "replace")


rev = {}
for g in range(dis_tool.NM):
    v = int(dis_tool.VA[g])
    if v >= 0:
        rev.setdefault(v, "%s::%s" % (dis_tool.full[int(dis_tool.mtype[g])], dis_tool.mname[g]))

md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = True


def fix_badlit(note):
    if "<bad-lit" not in note:
        return note
    m = re.search(r"<bad-lit (\d+)", note)
    if not m:
        return note
    s = lit_mem(int(m.group(1)))
    if s.startswith("<bad-lit"):
        return note
    esc = s.replace("\\", "\\\\").replace('"', '\\"')
    note = re.sub(r'"<bad-lit[^"]*>"', '"%s"' % esc, note)
    return re.sub(r"<bad-lit \d+[^>]*>", esc, note)


def main():
    start = int(sys.argv[1], 16)
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    off = start - MEM_BASE
    if off < 0 or off + count * 4 > len(MEMRAW):
        raise SystemExit("outside memory window")
    insns = list(md.disasm(MEMRAW[off:off + count * 4], start))
    for ins, note in dis_tool.resolve_adrp_seq(insns):
        note = fix_badlit(note)
        txt = "%#x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
        if ins.mnemonic in ("bl", "b", "cbz", "cbnz", "tbz", "tbnz") and ins.operands:
            last = ins.operands[-1]
            if last.type == ARM64_OP_IMM:
                sym = rev.get(last.imm)
                if sym:
                    txt += "   ; -> " + sym
        print(txt + note)


if __name__ == "__main__":
    main()
