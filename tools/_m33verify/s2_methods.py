# -*- coding: utf-8 -*-
"""S2 复核：按类型名列出 IL2CPP 方法真址。

**2026-10-12 订正**：原版用 `MP_OFF = 0x766d400` 直接当文件偏移、按「方法表行号」
索引，两点都错 —— 真正的方法指针表在 VA 0x76BD3B8（文件偏移要先经 ELF v2o，
= 0x76AD3B8），且要按方法记录 +20 的 **methodIndex** 索引（见
gfport/port/proto/build_symmap.py 的定案：count 143140，100% exec 覆盖）。
原版会把方法指向 DailyExploreUI* 等无关函数。校验：RequestSquadUpSkill::
SuccessJsonHandleData(row 95379) 必须得 0x263bfec（dis_one 同源）。

用法: python s2_methods.py <TypeName> [<TypeName> ...]
"""
import struct
import sys

import numpy as np
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

SO = Path(r"D:\claude\gf\gfport\port\out\arm64-v8a_libil2cpp.so")
MP_VA = 0x76BD3B8            # CodeRegistration.methodPointers（build_symmap.py 定案）
MP_COUNT = 143140

m = Meta()
raw = SO.read_bytes()

# ELF program headers：VA -> 文件偏移（数据段 vaddr != fileoff）
SEG = []
e_phoff, = struct.unpack_from("<Q", raw, 0x20)
e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 0x36)
for i in range(e_phnum):
    o = e_phoff + i * e_phentsize
    t, fl = struct.unpack_from("<II", raw, o)
    po, pv, pa, pf, pm, al = struct.unpack_from("<QQQQQQ", raw, o + 8)
    if t == 1:
        SEG.append((po, pv, pf, fl))


def v2o(v):
    for po, pv, pf, fl in SEG:
        if pv <= v < pv + pf:
            return po + (v - pv)
    return None


NM, MOFF = m.n_methods, m.off["methods"]
mp = np.frombuffer(raw, dtype="<u8", count=MP_COUNT, offset=v2o(MP_VA))
W = np.frombuffer(m.raw, dtype="<u4", count=NM * 13, offset=MOFF)
mi = W[5::13]                      # method 记录 +20 = methodIndex
mname = [m.s(int(struct.unpack_from("<i", m.raw, MOFF + i * 52)[0])) or ""
         for i in range(NM)]

want = set(sys.argv[1:])
MST, MCN = m.td_col("methodStart"), m.td_u16("method_count")
for k in range(m.n_types):
    nm = m.type_name(k)
    if nm not in want:
        continue
    st, cn = int(MST[k]), int(MCN[k])
    print("== type %s (idx %d) methods %d" % (nm, k, cn))
    for i in range(st, st + cn):
        idx = int(mi[i])
        va = int(mp[idx]) if 0 <= idx < MP_COUNT else 0
        print("   %-28s mi=%d va=%#x" % (mname[i], idx, va))
