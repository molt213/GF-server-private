"""把 _round2/irlparse.py 抽出的 MethodInfo 单元解成方法 VA（读运行内存），
再用 symmap.npz 反查名字。

用法: python cellresolve.py <id> <cell_va> [<id> <cell_va> ...]
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
SERIAL = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
PID = os.environ.get("GF_PID", "")
PKG = "com.sunborn.girlsfrontline.cn"
BASE = 0x400023a00000
OUT = Path(r"D:\claude\gf\gfport\port\out")
META = OUT / "metadata.memfix.dat"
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


def device(args):
    return subprocess.run([ADB, "-s", SERIAL] + list(args),
                          capture_output=True, shell=False, check=False)


def cur_pid():
    if PID:
        return PID
    r = device(["exec-out", "pidof", PKG])
    return r.stdout.decode().strip().split("\n")[0].strip()


_pg = {}


def read_u64(addr):
    pg = addr >> 12
    off = addr & 0xFFF
    if pg not in _pg:
        r = device(["exec-out", "dd", "if=/proc/%s/mem" % cur_pid(), "bs=4096",
                    "skip=%d" % pg, "count=1"])
        _pg.clear()          # 只缓存一页，省内存
        _pg[pg] = r.stdout
    b = _pg[pg]
    if len(b) < off + 8:
        return None
    return struct.unpack_from("<Q", b, off)[0]


def namemap():
    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    mf = open(META, "rb")
    mf.seek(8)
    pr = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, nm in enumerate(SECTIONS):
        off[nm], cnt[nm] = pr[2 * i], pr[2 * i + 1]
    mf.seek(off["string"])
    strtab = mf.read(cnt["string"])

    def s(i):
        if i <= 0:
            return ""
        e = strtab.find(b"\x00", i)
        return strtab[i:e].decode("utf-8", "replace")

    def method_name(g):
        mf.seek(off["methods"] + g * 52)
        nidx, decl = struct.unpack_from("<ii", mf.read(8))
        mf.seek(off["typeDefinitions"] + decl * 100)
        rec = mf.read(100)
        tn, ns = struct.unpack_from("<ii", rec, 0)
        return "%s::%s" % (s(tn), s(nidx))

    good = np.nonzero(VA > 0)[0]
    return {int(VA[i]): method_name(int(i)) for i in good}, np.sort(VA[VA > 0])


names, sorted_va = namemap()
args = sys.argv[1:]
for i in range(0, len(args), 2):
    mid = args[i]
    cell = int(args[i + 1], 0)
    mi = read_u64(BASE + cell)
    if mi is None:
        print("%-8s cell=%#x  READ FAIL" % (mid, cell))
        continue
    ptr = read_u64(mi)
    if ptr is None:
        print("%-8s cell=%#x mi=%#x  READ FAIL" % (mid, cell, mi))
        continue
    fva = ptr - BASE if ptr > BASE else ptr
    nm = names.get(fva)
    if nm is None:
        idx = int(np.searchsorted(sorted_va, fva))
        near = sorted_va[max(0, idx - 1)]
        nm = "? (nearest %#x = %s)" % (near, names.get(int(near), "?"))
    print("%-8s cell=%#x mi=%#x fn=%#x  %s" % (mid, cell, mi, fva, nm))
