"""解析 metadata 字段记录的 typeIndex -> C# 类型名（走 .so 里的 Il2CppType 表）。

用法: python fieldtypes.py <类型精确名> [...]

Il2CppType (16B): data(u64)@0 | attrs:16, type:8 @8
Il2CppGenericClass (v21): typeDefinitionIndex@0 (i32, 4B pad) | class_inst@8 | method_inst@16 | cached_class@24
Il2CppGenericInst: type_argc(u32)@0 | type_argv(Il2CppType**)@8
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\meta")
from gfmeta import Meta  # noqa: E402

OUT = Path(r"D:\claude\gf\gfport\port\out")
SO = OUT / "arm64-v8a_libil2cpp.so"
TYPES_VA = 0x7479040

m = Meta()
FO = m.off["fields"]
RS = 12

# ELF 段（VA -> 文件偏移）
with open(SO, "rb") as f:
    hdr = f.read(64)
    e_phoff, = struct.unpack_from("<Q", hdr, 0x20)
    e_phentsize, e_phnum = struct.unpack_from("<HH", hdr, 0x36)
    f.seek(e_phoff)
    ph = f.read(e_phentsize * e_phnum)
SEG = []
for i in range(e_phnum):
    o = i * e_phentsize
    p_type, p_flags = struct.unpack_from("<II", ph, o)
    p_off, p_va, p_pa, p_fsz, p_msz = struct.unpack_from("<QQQQQ", ph, o + 8)
    if p_type == 1:
        SEG.append((p_va, p_fsz, p_off))
RAW = open(SO, "rb").read()


def v2o(v):
    for va0, fsz, o in SEG:
        if va0 <= v < va0 + fsz:
            return o + (v - va0)
    return None


def u64(va):
    o = v2o(va)
    return struct.unpack_from("<Q", RAW, o)[0] if o is not None else None


def u32(va):
    o = v2o(va)
    return struct.unpack_from("<I", RAW, o)[0] if o is not None else None


IL2CPP_TYPE = {
    0x01: "void", 0x02: "bool", 0x03: "char", 0x04: "sbyte", 0x05: "byte",
    0x06: "short", 0x07: "ushort", 0x08: "int", 0x09: "uint", 0x0A: "long",
    0x0B: "ulong", 0x0C: "float", 0x0D: "double", 0x0E: "string",
    0x0F: "ptr", 0x10: "byref", 0x11: "valuetype", 0x12: "class",
    0x13: "var", 0x14: "array", 0x15: "genericinst", 0x16: "typedbyref",
    0x18: "intptr", 0x19: "uintptr", 0x1B: "fnptr", 0x1C: "object",
    0x1D: "szarray", 0x1E: "mvar", 0x1F: "cmod_reqd", 0x20: "cmod_opt",
    0x21: "internal", 0x40: "modifier", 0x41: "sentinel", 0x45: "pinned",
}


def type_at(tidx, depth=0):
    p = u64(TYPES_VA + 8 * tidx)
    if p is None:
        return "<no type#%d>" % tidx
    return type_at_ptr(p, depth)


def type_at_ptr(p, depth=0):
    data = u64(p)
    bits = u32(p + 8)
    t = (bits >> 16) & 0xFF
    if t in (0x11, 0x12):
        try:
            return m.type_name(data)
        except Exception:
            return "typedef #%d" % data
    if t == 0x15:
        # Il2CppGenericClass
        gtd = u32(data)
        class_inst = u64(data + 8)
        args = []
        if class_inst:
            argc = u32(class_inst)
            argv = u64(class_inst + 8)
            if argc is not None and argc < 8 and argv:
                for i in range(argc):
                    pa = u64(argv + 8 * i)
                    if pa and depth < 3:
                        args.append(type_at_ptr(pa, depth + 1))
                    else:
                        args.append("?")
        try:
            base = m.type_name(gtd)
        except Exception:
            base = "gtd#%d" % gtd
        return "%s<%s>" % (base, ",".join(args))
    if t in (0x1D, 0x14):
        elem = u64(data)
        return "%s[]" % (type_at_ptr(elem, depth + 1) if elem else "?")
    if t == 0x0F:
        elem = u64(data)
        return "%s*" % (type_at_ptr(elem, depth + 1) if elem else "?")
    return IL2CPP_TYPE.get(t, "t%d" % t)


for name in (sys.argv[1:] if __name__ == "__main__" else []):
    tgt = None
    for k in range(m.n_types):
        if m.type_name(k) == name:
            tgt = k
            break
    if tgt is None:
        print("!! not found: %s" % name)
        continue
    d = m.td(tgt)
    fs, fc = d["fieldStart"], m.td_u16("field_count")[tgt]
    print("=== [%d] %s" % (tgt, name))
    for i in range(fs, fs + fc):
        ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + i * RS)
        nm = m.s(ni)
        try:
            ty = type_at(ti)
        except Exception as e:  # noqa: BLE001
            ty = "<err %r>" % e
        print("    %-36s : %s" % (nm, ty))
