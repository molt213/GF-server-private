"""Round-2 侦察小工具（低内存，全部流式/按需读）。

子命令：
  types <substr> [substr2 ...]   列类型：idx / 名字 / parent / 字段数 / 方法数
  fld <substr>                   列类型字段（含字段类型名）
  litidx <substr>                列 stringLiteral 段里含子串的字面量（下标 + 内容）
  cells <literalIdx> [<idx2>]    字面量 -> 所有引用它的 usage 单元地址
  revlit <substr>                字面量 -> 单元 -> 扫 .so 找 adrp+ldr/add 引用点（含所属方法）
  slot <celladdr>                解 usage 单元：kind + 指向（字符串/类型名/方法名）
"""
import os
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta as _GfMeta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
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

TD = {"name": 0, "ns": 4, "byval": 8, "byref": 12, "declaring": 16, "parent": 20,
      "element": 24, "genericContainer": 28, "flags": 32,
      "fieldStart": 36, "methodStart": 40, "eventStart": 44,
      "propertyStart": 48, "nestedStart": 52, "interfacesStart": 56,
      "vtableStart": 60, "interfaceOffsetsStart": 64,
      "method_count": 68, "property_count": 70, "field_count": 72,
      "event_count": 74, "nested_count": 76, "vtable_count": 78,
      "interfaces_count": 80, "interface_offsets_count": 82,
      "bitfield": 84, "token": 88}
TD_RS = 100
METH_RS = 52


class M:
    """类型/字段/方法用 gfmeta（TD 列已定案）；字面量用 memfix 版 metadata。"""

    def __init__(self):
        self.g = _GfMeta()
        self.raw = META.read_bytes()
        self.off, self.cnt = {}, {}
        for i, nm in enumerate(SECTIONS):
            o, c = struct.unpack_from("<ii", self.raw, 8 + 8 * i)
            self.off[nm], self.cnt[nm] = o, c
        self._s = {}

    def s(self, i):
        return self.g.s(i)

    def td_i32(self, k, name):
        return self.g.td(k)[name]

    def td_u16(self, k, name):
        return int(self.g.td_u16(name)[k])

    @property
    def n_types(self):
        return self.g.n_types

    def tname(self, k):
        if k < 0 or k >= self.n_types:
            return "<none#%d>" % k
        return self.g.type_name(k)

    def fields(self, k):
        fs = self.td_i32(k, "fieldStart")
        fc = self.td_u16(k, "field_count")
        out = []
        for j in range(fs, fs + fc):
            ni, ti, tok = struct.unpack_from(
                "<iii", self.g.raw, self.g.off["fields"] + j * 12)
            out.append((self.g.s(ni), ti, tok))
        return out

    def methods(self, k):
        ms = self.td_i32(k, "methodStart")
        mc = self.td_u16(k, "method_count")
        out = []
        for j in range(ms, ms + mc):
            base = self.g.off["methods"] + j * 52
            ni, decl, ret, pstart, gc, midx = struct.unpack_from(
                "<iiiiii", self.g.raw, base)
            pc = struct.unpack_from("<H", self.g.raw, base + 50)[0]
            out.append((j, self.g.s(ni), midx, pc))
        return out

    def find_type(self, sub):
        sub = sub.lower()
        return [k for k in range(self.n_types) if sub in self.tname(k).lower()]

    def literal(self, i):
        ln, di = struct.unpack_from(
            "<II", self.raw, self.off["stringLiteral"] + i * 8)
        d = self.raw[self.off["stringLiteralData"] + di:
                     self.off["stringLiteralData"] + di + ln]
        return d.decode("utf-8", "replace")

    def n_literals(self):
        return self.cnt["stringLiteral"] // 8

    def usage_pairs(self):
        pr = np.frombuffer(self.raw[self.off["metadataUsagePairs"]:
                                    self.off["metadataUsagePairs"] +
                                    self.cnt["metadataUsagePairs"]],
                           dtype="<u4").reshape(-1, 2)
        return pr

    def type_of_typeref(self, ti):
        """Il2CppType 记录（12B: data@0(ptr/idx), bits@8）。低 5 位 = type enum，21..22 位 = valuetype 等。"""
        base = self.off.get("typeDefinitions")
        # Il2CppType 段没有独立 section；用 byval/byref 指向的记录（byval 是 typeIndex）
        # 这里只做近似：把 ti 当作 Il2CppType 下标无法直接定位，改为返回 None。
        return None


def symmap():
    idx = {}
    p = OUT / "symmap.tsv"
    with p.open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        c = {n: i for i, n in enumerate(head)}
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < len(head):
                continue
            try:
                va = int(parts[c["va"]], 0)
            except ValueError:
                continue
            if va > 0:
                idx[va] = parts[c["type"]] + "::" + parts[c["method"]]
    return idx


def cells_for_literal(m, litidx, kinds=(5,)):
    pr = m.usage_pairs()
    want = [((k << 29) | litidx) for k in kinds]
    hits = []
    for dst, enc in zip(pr[:, 0].tolist(), pr[:, 1].tolist()):
        if enc in want:
            hits.append(USAGE_BASE + 8 * dst)
    return hits


def scan_refs(cells, sym, maxout=80):
    cellset = {}
    for c in cells:
        cellset[c] = None
    n = 0
    CHUNK = 1 << 20
    size = SO.stat().st_size
    with SO.open("rb") as f:
        base = 0
        while base < size:
            buf = f.read(CHUNK)
            if not buf:
                break
            buf = buf + f.read(8)  # 允许跨块
            k = 0
            while k + 8 <= len(buf):
                w = struct.unpack_from("<I", buf, k)[0]
                # adrp: bits 31..24 = 1 0 0 1 0 0 0 0 (0x90)
                if (w & 0x9F000000) == 0x90000000:
                    rd = w & 0x1F
                    immlo = (w >> 29) & 3
                    immhi = (w >> 5) & 0x7FFFF
                    imm = ((immhi << 2) | immlo) << 12
                    if imm & (1 << 32):
                        imm -= (1 << 33)
                    page = ((base + k) & ~0xFFF) + imm
                    # 下一条（允许中间隔着 mov 等，这里只看紧邻 + 下 3 条）
                    for d in range(1, 5):
                        if k + 4 * d + 4 > len(buf):
                            break
                        w2 = struct.unpack_from("<I", buf, k + 4 * d)[0]
                        # ldr Xt,[Xn,#imm12] (64bit unsigned offset)
                        if (w2 & 0xFFC00000) == 0xF9400000:
                            rn = (w2 >> 5) & 0x1F
                            disp = ((w2 >> 10) & 0xFFF) * 8
                            if rn == rd:
                                cell = page + disp
                                if cell in cellset:
                                    va = base + k
                                    owner = sym.get(va)
                                    if owner is None:
                                        owner = nearest(sym, va)
                                    print("  ref %#010x  cell %#x  %s"
                                          % (va, cell, owner))
                                    n += 1
                k += 4
            base += CHUNK
            if n >= maxout:
                print("  ... (maxout)")
                break
    if n == 0:
        print("  (no refs found)")


def cell_str_map(m):
    """cell 地址 -> 字面量字符串（只有 kind=5 的单元）。"""
    pr = m.usage_pairs()
    out = {}
    for dst, enc in zip(pr[:, 0].tolist(), pr[:, 1].tolist()):
        if (enc >> 29) == 5:
            try:
                out[USAGE_BASE + 8 * dst] = m.literal(enc & 0x1FFFFFFF)
            except Exception:
                pass
    return out


def litstores(m, mid, cap=4000):
    """反汇编方法：跟踪 字面量槽 -> 寄存器，然后报告随后的 str（静态字段偏移）。"""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_MEM, ARM64_OP_IMM, ARM64_OP_REG

    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    va = int(VA[mid])
    if va <= 0:
        print("# method %d has no VA" % mid)
        return
    bigger = VA[VA > va]
    size = int(np.sort(bigger)[0]) - va if bigger.size else 0x400
    size = min(size, 0x20000)
    with SO.open("rb") as f:
        f.seek(va)
        code = f.read(size)
    cmap = cell_str_map(m)
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    page = {}
    reg = {}
    for ins in md.disasm(code, va):
        if ins.mnemonic == "adrp":
            page[ins.reg_name(ins.operands[0].reg)] = ins.operands[1].imm
        elif ins.mnemonic == "ldr" and len(ins.operands) == 2:
            if ins.operands[1].type == ARM64_OP_MEM:
                base = ins.reg_name(ins.operands[1].mem.base)
                disp = ins.operands[1].mem.disp
                if base in page:
                    cell = page[base] + disp
                    s = cmap.get(cell)
                    if s is not None:
                        rd = ins.reg_name(ins.operands[0].reg)
                        reg[rd] = s
                        print("  load %#010x  %s <- %r  (cell %#x)"
                              % (ins.address, rd, s, cell))
                        continue
            rd = ins.reg_name(ins.operands[0].reg)
            reg.pop(rd, None)
        elif ins.mnemonic == "str" and len(ins.operands) == 2:
            src = ins.reg_name(ins.operands[0].reg)
            if src in reg and ins.operands[1].type == ARM64_OP_MEM:
                base = ins.reg_name(ins.operands[1].mem.base)
                disp = ins.operands[1].mem.disp
                print("  store %#010x  [%s+#%#x] <- %r  ** FIELD OFF %#x **"
                      % (ins.address, base, disp, reg[src], disp))
                reg.pop(src, None)
        else:
            for op in ins.operands:
                if op.type == ARM64_OP_REG:
                    reg.pop(ins.reg_name(op.reg), None)
        cap -= 1
        if cap <= 0:
            break



def requrl(m, mid, cap=4000):
    """找方法里 "取 RequestUrls 静态字段" 的模式：statics = [klass+0xb8] 后的 [statics+#disp]。"""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    from capstone.arm64 import ARM64_OP_MEM

    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    va = int(VA[mid])
    bigger = VA[VA > va]
    size = min(int(np.sort(bigger)[0]) - va if bigger.size else 0x400, 0x20000)
    with SO.open("rb") as f:
        f.seek(va)
        code = f.read(size)
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    rstat = set()      # 持有 static_fields 指针的寄存器
    rslot = set()      # 持有 RequestUrls usage 单元地址的寄存器
    hits = []
    for ins in md.disasm(code, va):
        if ins.mnemonic == "ldr" and len(ins.operands) == 2 and \
                ins.operands[1].type == ARM64_OP_MEM:
            base = ins.reg_name(ins.operands[1].mem.base)
            disp = ins.operands[1].mem.disp
            dst = ins.reg_name(ins.operands[0].reg)
            if disp == 0x918 and base in ("x8", "x9", "x10", "x20", "x24"):
                rslot.add(dst)
            elif disp == 0xB8 and base in rslot | {"x0", "x8", "x9"}:
                rstat.add(dst)
            elif base in rstat:
                hits.append((ins.address, disp))
                rstat.discard(dst)
            else:
                rstat.discard(dst)
        elif ins.mnemonic in ("str",):
            continue
        elif not ins.mnemonic.startswith("ldr"):
            for op in ins.operands:
                if op.type == 1:  # ARM64_OP_REG
                    r = ins.reg_name(op.reg)
                    rstat.discard(r)
                    rslot.discard(r)
    for a, d in hits:
        print("  %#010x  RequestUrls+#%#x" % (a, d))
    if not hits:
        print("  (no RequestUrls static load found)")


def urldisp(m, disp, maxout=60):
    """全库扫 `ldr xN,[xM,#disp]`（静态字段读取），打印所属方法。"""
    sym_va, sym_name = [], {}
    with (OUT / "symmap.tsv").open("r", encoding="utf-8", errors="replace") as fh:
        head = fh.readline().rstrip("\n").split("\t")
        c = {n: i for i, n in enumerate(head)}
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < len(head):
                continue
            try:
                va = int(parts[c["va"]], 0)
            except ValueError:
                continue
            if va > 0:
                sym_va.append(va)
                sym_name[va] = parts[c["type"]] + "::" + parts[c["method"]]
    order = sorted(sym_va)
    import bisect as _b

    def owner(va):
        i = _b.bisect_right(order, va) - 1
        return sym_name[order[i]] if i >= 0 else "?"

    imm12 = disp // 8
    if disp % 8:
        print("# disp %#x not 8-aligned" % disp)
        return
    CHUNK = 1 << 21
    size = SO.stat().st_size
    n = 0
    with SO.open("rb") as f:
        base = 0
        while base < size:
            buf = f.read(CHUNK)
            if not buf:
                break
            for k in range(0, len(buf) - 4, 4):
                w = struct.unpack_from("<I", buf, k)[0]
                if (w & 0xFFC00000) == 0xF9400000 and ((w >> 10) & 0xFFF) == imm12:
                    va = base + k
                    print("  %#010x  ldr x%d,[x%d,#%#x]  %s"
                          % (va, w & 0x1F, (w >> 5) & 0x1F, disp, owner(va)))
                    n += 1
                    if n >= maxout:
                        print("  ... (maxout)")
                        return
            base += CHUNK
    print("# hits %d" % n)


def nearest(sym, va):
    best = None
    for v in sym:
        if v <= va and (best is None or v > best):
            best = v
    return sym[best] if best is not None else "?"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    args = sys.argv[2:]
    m = M()
    if cmd == "types":
        for sub in args:
            for k in m.find_type(sub):
                p = m.td_i32(k, "parent")
                print("[%d] %s  parent=%s  fields=%d methods=%d"
                      % (k, m.tname(k), m.tname(p) if p >= 0 else "-",
                         m.td_u16(k, "field_count"), m.td_u16(k, "method_count")))
    elif cmd == "fld":
        for sub in args:
            for k in m.find_type(sub):
                print("=== [%d] %s" % (k, m.tname(k)))
                for nm, ti, tok in m.fields(k):
                    print("    %-32s typeref=%d" % (nm, ti))
    elif cmd == "mth":
        for sub in args:
            for k in m.find_type(sub):
                print("=== [%d] %s" % (k, m.tname(k)))
                for j, nm, midx, pc in m.methods(k):
                    print("    meta=%-7d midx=%-7d params=%d %s" % (j, midx, pc, nm))
    elif cmd == "litidx":
        sub = args[0].lower()
        for i in range(m.n_literals()):
            try:
                v = m.literal(i)
            except Exception:
                continue
            if sub in v.lower():
                print("%d\t%r" % (i, v))
    elif cmd == "cells":
        for a in args:
            i = int(a)
            cs = cells_for_literal(m, i)
            print("lit %d %r -> cells %s" % (i, m.literal(i), [hex(c) for c in cs]))
    elif cmd == "slot":
        pr = m.usage_pairs()
        d = {}
        for dst, enc in zip(pr[:, 0].tolist(), pr[:, 1].tolist()):
            d[USAGE_BASE + 8 * dst] = enc
        for a in args:
            cell = int(a, 0)
            enc = d.get(cell)
            if enc is None:
                print("%#x: not a usage cell" % cell)
                continue
            kind = enc >> 29
            idx = enc & 0x1FFFFFFF
            desc = ""
            if kind == 5:
                desc = "stringLiteral %r" % m.literal(idx)
            else:
                desc = "idx=%d" % idx
            print("%#x: enc=%#010x kind=%d %s" % (cell, enc, kind, desc))
    elif cmd == "urldisp":
        for a in args:
            print("== disp %s ==" % a)
            urldisp(m, int(a, 0))
    elif cmd == "requrl":
        for a in args:
            mid = int(a, 16) if a.startswith("0x") else int(a)
            print("== meta %d ==" % mid)
            requrl(m, mid)
    elif cmd == "litstores":
        for a in args:
            if a.startswith("0x"):
                mid = int(a, 16)
            else:
                mid = int(a)
            print("== meta %d ==" % mid)
            litstores(m, mid)
    elif cmd == "revlit":
        sym = symmap()
        for sub in args:
            hits = []
            for i in range(m.n_literals()):
                try:
                    v = m.literal(i)
                except Exception:
                    continue
                if sub.lower() in v.lower():
                    hits.append((i, v))
            for i, v in hits:
                cs = cells_for_literal(m, i)
                print("lit %d %r -> %d cell(s)" % (i, v, len(cs)))
                if cs:
                    scan_refs(cs, sym)
    else:
        print(__doc__)


main()
