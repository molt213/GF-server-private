"""批量：把 ProtoMsg 里所有 Chess 相关消息的字段（名字/类型）一次性 dump，
并对每个字段附上 FieldNumber 常量值（= protobuf 字段号）。

用法: python dumpall.py Chess            # 类型名含 Chess 的
      python dumpall.py . --out x.txt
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
DVO, DVC = m.off["fieldDefaultValues"], m.cnt["fieldDefaultValues"]
DDAT, DDATN = m.off["fieldAndParameterDefaultValueData"], m.cnt["fieldAndParameterDefaultValueData"]

_DEF = {}
for k in range(DVC // 12):
    fi, ti, di = struct.unpack_from("<iii", m.raw, DVO + k * 12)
    if DDAT + di + 4 <= DDAT + DDATN:
        _DEF[fi] = struct.unpack_from("<i", m.raw, DDAT + di)[0]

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
    0x11: "valuetype", 0x12: "class", 0x15: "genericinst", 0x1D: "szarray",
    0x14: "array", 0x0F: "ptr", 0x1C: "object",
}


def type_at(tidx, depth=0):
    p = u64(TYPES_VA + 8 * tidx)
    return type_at_ptr(p, depth) if p else "<no#%d>" % tidx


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
        gtd = u32(data)
        ci = u64(data + 8)
        args = []
        if ci:
            argc = u32(ci)
            argv = u64(ci + 8)
            if argc is not None and argc < 8 and argv:
                for i in range(argc):
                    pa = u64(argv + 8 * i)
                    args.append(type_at_ptr(pa, depth + 1) if (pa and depth < 3) else "?")
        try:
            base = m.type_name(gtd)
        except Exception:
            base = "gtd#%d" % gtd
        return "%s<%s>" % (base, ",".join(args))
    if t in (0x1D, 0x14, 0x0F):
        elem = u64(data)
        suf = "[]" if t in (0x1D, 0x14) else "*"
        return (type_at_ptr(elem, depth + 1) if elem else "?") + suf
    return IL2CPP_TYPE.get(t, "t%d" % t)


needle = sys.argv[1] if len(sys.argv) > 1 else ".Chess"
out = []
for k in range(m.n_types):
    tn = m.type_name(k)
    if needle.lower() not in tn.lower():
        continue
    d = m.td(k)
    fs, fc = d["fieldStart"], m.td_u16("field_count")[k]
    if fc == 0 or fc > 400:
        continue
    names = []
    is_msg = False
    for i in range(fs, fs + fc):
        ni = struct.unpack_from("<i", m.raw, FO + i * RS)[0]
        nm = m.s(ni)
        names.append((i, nm))
        if nm == "_parser":
            is_msg = True
    if not is_msg:
        continue
    out.append("=== [%d] %s  fields=%d" % (k, tn, fc))
    for i, nm in names:
        if nm == "_parser":
            continue
        ty = ""
        try:
            ni, ti, tok = struct.unpack_from("<iii", m.raw, FO + i * RS)
            ty = type_at(ti)
        except Exception as e:  # noqa: BLE001
            ty = "<err>"
        dv = _DEF.get(i)
        if nm.endswith("FieldNumber"):
            out.append("    #%-3s %-34s : %s" % (dv, nm, ty))
        else:
            out.append("         %-34s : %s" % (nm, ty))

txt = "\n".join(out)
if "--out" in sys.argv:
    p = sys.argv[sys.argv.index("--out") + 1]
    Path(p).write_text(txt, encoding="utf-8")
    print("wrote %s (%d lines)" % (p, len(out)))
else:
    print(txt)
