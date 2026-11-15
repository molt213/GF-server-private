"""解析 RequestUrls::.cctor 反汇编 v2：提取 (static_field_offset, 字符串)。

关键点：编译器把「取下一个槽」流水化了——`str xN, [static_base, #off]` 的源寄存器
是上一轮 adrp+ldr 槽位 deref 的结果，不是本轮。所以跟踪每个寄存器最近一次
`ldr xN, [xN]` 解引用对应的槽位。
"""
import re
import struct

import numpy as np

OUT = r"D:\claude\gf\gfport\port\out"
USAGE_BASE = 0x7E5F368
SECTIONS = ['stringLiteral', 'stringLiteralData', 'string', 'events', 'properties',
            'methods', 'parameterDefaultValues', 'fieldDefaultValues',
            'fieldAndParameterDefaultValueData', 'fieldMarshaledSizes', 'parameters',
            'fields', 'genericParameters', 'genericParameterConstraints',
            'genericContainers', 'nestedTypes', 'interfaces', 'vtableMethods',
            'interfaceOffsets', 'typeDefinitions', 'rgctxEntries', 'images',
            'assemblies', 'metadataUsageLists', 'metadataUsagePairs', 'fieldRefs',
            'referencedAssemblies', 'attributesInfo', 'attributeTypes',
            'unresolvedVirtualCallParameterTypes', 'unresolvedVirtualCallParameterRanges',
            'windowsRuntimeTypeNames', 'windowsRuntimeStrings']

roff = np.load(OUT + r"\cg_roff.npy")
radd = np.load(OUT + r"\cg_radd.npy")
rel = dict(zip(roff.tolist(), radd.tolist()))
mf = open(OUT + r"\metadata.final.dat", "rb")
mf.seek(8)
pairs = struct.unpack("<66I", mf.read(66 * 4))
off = {n: pairs[2 * i] for i, n in enumerate(SECTIONS)}
cnt = {n: pairs[2 * i + 1] for i, n in enumerate(SECTIONS)}
mf.seek(off["metadataUsagePairs"])
pr = np.frombuffer(mf.read(cnt["metadataUsagePairs"]), dtype="<u4").reshape(-1, 2)
dst2enc = dict(zip(pr[:, 0].tolist(), pr[:, 1].tolist()))
mf.seek(off["stringLiteral"])
ltbl = mf.read(cnt["stringLiteral"])
mf.seek(off["stringLiteralData"])
ldata = mf.read(cnt["stringLiteralData"])


def lit(i):
    ln, di = struct.unpack_from("<II", ltbl, i * 8)
    return ldata[di:di + ln].decode("utf-8", "replace")


def cell2str(cell):
    a = rel.get(cell)
    if a is None:
        return None
    dst = (a - USAGE_BASE) // 8
    enc = dst2enc.get(dst)
    if enc is None:
        return None
    if (enc >> 29) != 5:
        return None
    return lit(enc & 0x1FFFFFFF)


def main():
    pat_adrp = re.compile(r"adrp\s+(x\d+), #(0x[0-9a-f]+)")
    pat_ldr = re.compile(r"ldr\s+(x\d+), \[(x\d+)(?:, #(0x[0-9a-f]+))?\]")
    pat_str = re.compile(r"str\s+(x\d+), \[(x\d+), #(0x[0-9a-f]+)\]")
    page = {}
    newslot = {}   # reg -> slot it points at (after ldr xN,[page,disp])
    deref = {}     # reg -> slot whose *content* the reg now holds (after ldr xN,[xN])
    rows = []
    with open(r"D:\claude\gf\gfserver\tools\_simrecon_requrls.txt") as fh:
        for line in fh:
            m = pat_adrp.search(line)
            if m:
                page[m.group(1)] = int(m.group(2), 16)
                continue
            m = pat_ldr.search(line)
            if m:
                rd, rb, disp = m.group(1), m.group(2), m.group(3)
                if disp is not None and rb in page:
                    newslot[rd] = page[rb] + int(disp, 16)   # rd = *(slot) — a pointer
                elif disp is None and rb in newslot:
                    deref[rd] = newslot[rb]                  # rd = *newslot[rb]
                continue
            m = pat_str.search(line)
            if m:
                rs = m.group(1)
                soff = int(m.group(3), 16)
                slot = deref.get(rs)
                if slot is None:
                    continue
                s = cell2str(slot)
                if s is not None:
                    rows.append((soff, slot, s))
    rows.sort()
    for soff, slot, s in rows:
        print("static+0x%-5x slot=%#x  %r" % (soff, slot, s))
    print("total %d rows" % len(rows))


main()
