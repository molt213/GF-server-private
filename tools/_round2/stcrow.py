"""从 stc_package.zip 里直接解析一张表（默认 5028 StcExplore_mall），打印原始行。

.stc： [u16 表号][u32 payload=size-6][u32 行数][u8 列数][列类型×N][行块目录 (u32 首行ID,u32 偏移)×M][行数据]
      行区起点 = 目录第一项的偏移；列型 05=int32 01=bool 08=int32变体 09=float32 0B=字符串
      字符串 = [enc u8][len u16][utf8]
"""
import struct
import sys
import zipfile
from pathlib import Path

ZIP = Path(r"D:\claude\gf\gfport\port\out\stc\stc_package.zip")
want = int(sys.argv[1]) if len(sys.argv) > 1 else 5028

z = zipfile.ZipFile(ZIP)
name = None
for n in z.namelist():
    if n.endswith("%d.stc" % want) or n == "%d.stc" % want:
        name = n
        break
if name is None:
    cands = [n for n in z.namelist() if str(want) in n]
    print("not found; candidates:", cands[:10])
    raise SystemExit
b = z.read(name)
tno, payload, nrows, ncols = struct.unpack_from("<HIIB", b, 0)
types = list(b[11:11 + ncols])
print("file=%s table=%d payload=%d rows=%d cols=%d types=%s"
      % (name, tno, payload, nrows, ncols,
         " ".join("%02X" % t for t in types)))
p = 11 + ncols
first_rowid, first_off = struct.unpack_from("<II", b, p)
print("dir[0]: rowid=%d off=%d" % (first_rowid, first_off))
ndir = (first_off - p) // 8
print("dir entries=%d" % ndir)


def read_str(off):
    enc, ln = struct.unpack_from("<BH", b, off)
    return b[off + 3:off + 3 + ln].decode("utf-8", "replace"), off + 3 + ln


def read_val(t, off):
    if t == 0x0B:
        return read_str(off)
    if t == 0x01:
        return bool(b[off]), off + 1
    if t in (0x05, 0x08):
        return struct.unpack_from("<i", b, off)[0], off + 4
    if t == 0x09:
        return struct.unpack_from("<f", b, off)[0], off + 4
    raise ValueError("unknown col type %02X" % t)


for blk in range(ndir):
    rid, off = struct.unpack_from("<II", b, p + blk * 8)
    end = struct.unpack_from("<I", b, p + (blk + 1) * 8 + 4)[0] if blk + 1 < ndir else len(b)
    print("== block %d first_row_id=%d off=%d..%d ==" % (blk, rid, off, end))
    o = off
    n = 0
    while o < end and n < 60:
        vals = []
        try:
            for t in types:
                v, o = read_val(t, o)
                vals.append(v)
        except Exception as e:
            print("   stop at %d: %s" % (o, e))
            break
        print("   %s" % vals)
        n += 1
    if n >= 60:
        print("   ... (60 rows shown)")
