"""流式查 metadata 字面量/方法名（低内存版，替代 litfind/litxref 的全量索引）。

用法：
  python find_lit_stream.py lit  getAllBonus        # 列含该子串的字符串字面量下标
  python find_lit_stream.py lit  getAllBonus --full # 打印完整字面量
  python find_lit_stream.py meth Bonus              # 列方法名含该子串的 (方法下标, 类名::方法名)
  python find_lit_stream.py meth Bonus --class PassOrder

只读 metadata.final.dat：stringLiteralData 段一次性读进内存（约 10MB），
其余全部按需 seek；不加载 .so、不建大字典，峰值内存 < 100MB。
"""
import struct
import sys
from pathlib import Path

META = Path(r"D:\claude\gf\gfport\port\out\metadata.final.dat")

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

METHOD_RS = 52
TD_RS = 100
TD_NAME, TD_NS, TD_MSTART, TD_MCOUNT = 0, 4, 48, 76


def header(f):
    f.seek(0)
    sanity, version = struct.unpack("<II", f.read(8))
    if sanity != 0xFAB11BAF:
        raise SystemExit("bad magic %08x" % sanity)
    pairs = struct.unpack("<66I", f.read(66 * 4))
    off, cnt = {}, {}
    for i, name in enumerate(SECTIONS):
        off[name], cnt[name] = pairs[2 * i], pairs[2 * i + 1]
    return version, off, cnt


def read_cstr(f, at):
    f.seek(at)
    buf = bytearray()
    while True:
        chunk = f.read(64)
        if not chunk:
            break
        z = chunk.find(b"\x00")
        if z >= 0:
            buf += chunk[:z]
            break
        buf += chunk
    return buf.decode("utf-8", "replace")


def main():
    mode = sys.argv[1]
    needle = sys.argv[2]
    full = "--full" in sys.argv
    cls_filter = ""
    if "--class" in sys.argv:
        cls_filter = sys.argv[sys.argv.index("--class") + 1]

    with open(META, "rb") as f:
        version, off, cnt = header(f)
        if mode == "lit":
            # stringLiteralData 段一次读入（小），逐项 (len, offset) 索引
            f.seek(off["stringLiteralData"])
            data = f.read(cnt["stringLiteralData"])
            n = cnt["stringLiteral"] // 8
            f.seek(off["stringLiteral"])
            tbl = f.read(n * 8)
            hits = 0
            for i in range(n):
                ln, di = struct.unpack_from("<II", tbl, i * 8)
                if ln == 0 or ln > 4096:
                    continue
                s = data[di:di + ln].decode("utf-8", "replace")
                if needle in s:
                    print(i, repr(s) if full else repr(s[:120]))
                    hits += 1
            print("== %d hit(s)" % hits)
        elif mode == "meth":
            nm = cnt["methods"] // METHOD_RS
            nt = cnt["typeDefinitions"] // TD_RS
            # 类型名/命名空间表：只读需要的字段（按需 seek，小缓存）
            td = bytearray()
            f.seek(off["typeDefinitions"])
            td = f.read(nt * TD_RS)
            mname_off = off["methods"]
            hits = 0
            for g in range(nm):
                f.seek(mname_off + g * METHOD_RS)
                rec = f.read(METHOD_RS)
                nidx, decl, _ = struct.unpack_from("<iii", rec, 0)
                if nidx <= 0:
                    continue
                name = read_cstr(f, off["string"] + nidx)
                if needle not in name:
                    continue
                t = decl
                tname = tns = "?"
                while 0 <= t < nt:
                    tn = struct.unpack_from("<i", td, t * TD_RS + TD_NAME)[0]
                    ns = struct.unpack_from("<i", td, t * TD_RS + TD_NS)[0]
                    tname = read_cstr(f, off["string"] + tn) if tn > 0 else ""
                    tns = read_cstr(f, off["string"] + ns) if ns > 0 else ""
                    if cls_filter and cls_filter not in (tname + "." + tns):
                        # 嵌套类型：继续往声明类型走
                        decl2 = struct.unpack_from(
                            "<i", td, t * TD_RS + 16)[0]
                        if decl2 >= 0 and decl2 != t:
                            t = decl2
                            continue
                    break
                if cls_filter and cls_filter not in (tns + "." + tname):
                    continue
                print(g, "%s.%s" % (tns, tname), name)
                hits += 1
            print("== %d hit(s)" % hits)
        else:
            raise SystemExit(__doc__)


main()
