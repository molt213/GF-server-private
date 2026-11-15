"""_round3 侦察工具：从运行中的客户端 /proc/<pid>/mem dump 指定文件偏移区间，
再用 capstone 反汇编（体被反作弊加密的方法用这个；VA==文件偏移，见 /proc/maps）。

用法:
  python rtdis.py dump --pid 11364 --off 0x37af000 --pages 16 --out _round3/_blob.bin
  python rtdis.py dis --blob _round3/_blob.bin --base 0x37af000 --va 0x37b0cd4:0x444,0x37b1508:0x98

低内存：一次只读要用的页，literal 用 reloc 静态解析（不读运行时内存）。
"""
import os
import struct
import subprocess
import sys
from pathlib import Path

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
OUT = Path(r"D:\claude\gf\gfport\port\out")
META = OUT / ("metadata.memfix.dat" if os.environ.get("GF_META") == "memfix"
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


def cmd_dump(argv):
    pid = argv[argv.index("--pid") + 1]
    off = int(argv[argv.index("--off") + 1], 0)
    pages = int(argv[argv.index("--pages") + 1])
    out = Path(argv[argv.index("--out") + 1])
    serial = os.environ.get("GF_SERIAL", "127.0.0.1:16384")
    start = (USAGE_BASE := 0x400023A00000) + off
    if start & 0xFFF:
        raise SystemExit("off must be page aligned")
    skip = start >> 12
    tmp = "/data/local/tmp/_rtd.bin"
    r = subprocess.run([ADB, "-s", serial, "shell",
                        "dd if=/proc/%s/mem of=%s bs=4096 skip=%d count=%d 2>&1"
                        % (pid, tmp, skip, pages)], capture_output=True, text=True)
    print(r.stdout.strip()[-300:])
    host = Path(os.environ.get("TEMP", r"C:\Windows\Temp")) / "_rtd.bin"
    p = subprocess.run([ADB, "-s", serial, "pull", tmp, str(host)],
                       capture_output=True, text=True)
    print(p.stdout.strip()[-200:])
    data = host.read_bytes()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print("wrote %s (%d bytes) for file-off %#x" % (out, len(data), off))


def cmd_dis(argv):
    blob_path = Path(argv[argv.index("--blob") + 1])
    base = int(argv[argv.index("--base") + 1], 0)
    specs = argv[argv.index("--va") + 1]
    blob = blob_path.read_bytes()

    import numpy as np
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

    D = np.load(OUT / "symmap.npz")
    VA = D["va"]
    good = VA > 0
    vmap = {int(VA[i]): int(i) for i in np.nonzero(good)[0]}

    mf = open(META, "rb")
    mf.seek(8)
    pairs_raw = struct.unpack("<66I", mf.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs_raw[2 * i], pairs_raw[2 * i + 1]
    mf.seek(off["string"])
    strtab = mf.read(cnt["string"])

    def s(i):
        if i <= 0 or i >= len(strtab):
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

    # literal 静态解析（reloc addend -> metadataUsagePairs -> stringLiteral）
    roff = np.load(OUT / "cg_roff.npy")
    radd = np.load(OUT / "cg_radd.npy")
    m = (radd >= USAGE_BASE) & (radd < USAGE_BASE + 8 * 200000)
    REL = dict(zip(roff[m].tolist(), radd[m].tolist()))
    del roff, radd
    npairs = cnt["metadataUsagePairs"] // 8
    mf.seek(off["metadataUsagePairs"])
    pr = np.frombuffer(mf.read(cnt["metadataUsagePairs"]), dtype="<u4").reshape(-1, 2)
    dst2enc = dict(zip(pr[:, 0].tolist(), pr[:, 1].tolist()))
    del pr
    mf.seek(off["stringLiteralData"])
    ldata = mf.read(cnt["stringLiteralData"])
    mf.seek(off["stringLiteral"])
    ltbl = mf.read(cnt["stringLiteral"])

    def lit(i):
        ln, di = struct.unpack_from("<II", ltbl, i * 8)
        return ldata[di:di + ln].decode("utf-8", "replace")

    def cell2str(cell):
        a = REL.get(cell)
        if a is None:
            return None
        dst = (a - USAGE_BASE) // 8
        enc = dst2enc.get(dst)
        if enc is None or (enc >> 29) != 5:
            return None
        return lit(enc & 0x1FFFFFFF)

    def cell2any(cell):
        """任意 metadata usage 槽 -> 可读描述（字面量/方法/TYPE/FIELD）。"""
        a = REL.get(cell)
        if a is None:
            return None
        dst = (a - USAGE_BASE) // 8
        enc = dst2enc.get(dst)
        if enc is None:
            return None
        kind, idx = enc >> 29, enc & 0x1FFFFFFF
        if kind == 5:
            return "LIT %r" % lit(idx)
        if kind == 3:                      # MethodDef
            f2 = open(META, "rb")
            f2.seek(off["methods"] + idx * 52)
            nidx, decl = struct.unpack("<ii", f2.read(8))
            f2.seek(off["typeDefinitions"] + decl * 100)
            tn, ns = struct.unpack_from("<ii", f2.read(100), 0)
            f2.close()
            return "METHOD %s::%s (midx=%d)" % (s(tn), s(nidx), idx)
        if kind == 6:                      # MethodRef
            f2 = open(META, "rb")
            f2.seek(off["fieldRefs"])
            return "METHODREF idx=%d" % idx
        if kind == 1:
            f2 = open(META, "rb")
            f2.seek(off["typeDefinitions"] + idx * 100)
            tn, ns = struct.unpack_from("<ii", f2.read(100), 0)
            f2.close()
            return "TYPE %s.%s (tidx=%d)" % (s(ns), s(tn), idx)
        if kind in (2, 4, 7):
            return "KIND%d idx=%d" % (kind, idx)
        return "KIND%d idx=%d" % (kind, idx)

    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = True
    for tok in specs.split(","):
        va_s, sz_s = tok.split(":")
        va, sz = int(va_s, 0), int(sz_s, 0)
        print("== method %#x (size %#x) %s ==" % (
            va, sz, method_name(vmap[va]) if va in vmap else "?"))
        data = blob[va - base: va - base + sz]
        pages = {}
        for ins in md.disasm(data, va):
            line = "  %#010x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
            if ins.mnemonic in ("bl", "b") and ins.operands:
                t = ins.operands[0].imm
                if t in vmap:
                    line += "   ; %s" % method_name(vmap[t])
            if ins.mnemonic == "adrp" and len(ins.operands) == 2:
                pages[ins.operands[0].reg] = ins.operands[1].imm
                line += "   ; page %#x" % ins.operands[1].imm
            if ins.mnemonic in ("ldr", "str"):
                mem = None
                for op in ins.operands[1:]:
                    if op.type == 3:      # ARM64_OP_MEM
                        mem = op
                        break
                if os.environ.get("RTD_DEBUG"):
                    line += "   ; DBG mem=%r" % (
                        None if mem is None else (mem.mem.base, mem.mem.index,
                                                  mem.mem.disp),)
                try:
                    if mem is not None and mem.mem.base != 0 and mem.mem.index == 0:
                        pg = pages.get(mem.mem.base)
                        if pg is not None:
                            cell = pg + mem.mem.disp
                            txt = (cell2any if os.environ.get("RTD_ALL")
                                   else cell2str)(cell)
                            if txt is not None and txt != "":
                                line += "   ; LIT %r" % txt
                            else:
                                line += "   ; slot %#x" % cell
                except Exception as _e:
                    if os.environ.get("RTD_DEBUG"):
                        line += "   ; ERRLIT %r" % (_e,)
            print(line)


if __name__ == "__main__":
    if sys.argv[1] == "dump":
        cmd_dump(sys.argv[1:])
    else:
        cmd_dis(sys.argv[1:])
