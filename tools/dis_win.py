"""dis_ann 的窗口参数化版：对任意 /proc/mem dump 窗口做带注解反汇编。

用法:
  python dis_win.py <window.bin> <window_base_va_hex> <start_va_hex> [count]

window_base_va = 窗口第 0 字节对应的 libil2cpp VA。
start/count 同 dis_ann。注解来源与 dis_ann 相同:
  bl/b 目标 -> symmap 符号反查; adrp+ldr -> meta_mem2.bin 字面量; adrp+add -> rodata C 字符串。
"""
import re
import struct
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
from capstone.arm64 import ARM64_OP_IMM

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool  # noqa: E402

META = Path(r"D:\claude\gf\gfserver\tools\meta_mem2.bin").read_bytes()
SO_OFF = 272        # stringLiteral table offset
DATA_OFF = 307464   # stringLiteralData offset


def lit_mem(k):
    length, sidx = struct.unpack_from("<Ii", META, SO_OFF + k * 8)
    if length <= 0 or length > 2048 or sidx < 0 or sidx + length > len(META) - DATA_OFF:
        return "<bad-lit %d>" % k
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
    win = Path(sys.argv[1]).read_bytes()
    base = int(sys.argv[2], 16)
    start = int(sys.argv[3], 16)
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 300
    off = start - base
    if off < 0 or off + count * 4 > len(win):
        raise SystemExit("outside window: off=%#x size=%#x" % (off, len(win)))
    insns = list(md.disasm(win[off:off + count * 4], start))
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
