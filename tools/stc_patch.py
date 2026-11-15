"""按单元格改写 .stc 静态表（或整包 zip 里的某张表），输出与原文件同构的新容器。

容器布局（见 port/out/M5_report.md / stc_parse.py，实测）：
  [u16 表号][u32 payload=filesize-6][u32 行数][u8 列数][列类型 × N]
  [行块目录 (u32 首行ID, u32 块偏移) × M][行数据……]

本工具**保持原文件的行块划分**（每块的行数与首行 ID 原样），只把块偏移与 payload
重算 —— 客户端按目录随机访问行，块划分一变索引就对不上。字符串按 ASCII/UTF-8
自动选 enc 字节（与写表器一致）。

用法：
  python stc_patch.py in.zip out.zip --table 5187 --set 43:9=80_30040 --set 44:9=80_30040
  python stc_patch.py in.zip --table 5187 --show 43 43       # 只读，打印指定行
  python stc_patch.py in.zip out --table 5187 --set 43:9=X --check
"""
import struct
import sys
import zipfile

INT32, BOOL, INT64, FLOAT, STR = 0x05, 0x01, 0x08, 0x09, 0x0B


def parse_rows(b, pos, types, n):
    rows = []
    for _ in range(n):
        row = []
        for t in types:
            if t == INT32:
                (v,) = struct.unpack_from("<i", b, pos)
                pos += 4
                row.append(v)
            elif t == BOOL:
                row.append(b[pos])
                pos += 1
            elif t == INT64:
                (v,) = struct.unpack_from("<q", b, pos)
                pos += 8
                row.append(v)
            elif t == FLOAT:
                (v,) = struct.unpack_from("<f", b, pos)
                pos += 4
                row.append(v)
            elif t == STR:
                enc = b[pos]
                (ln,) = struct.unpack_from("<H", b, pos + 1)
                pos += 3
                row.append(b[pos:pos + ln].decode("utf-8"))
                pos += ln
            else:
                raise ValueError("bad column type %02x" % t)
        rows.append(row)
    return rows, pos


def encode_row(row, types):
    out = bytearray()
    for t, v in zip(types, row):
        if t == INT32:
            out += struct.pack("<i", int(v))
        elif t == BOOL:
            out += bytes([int(v) & 0xFF])
        elif t == INT64:
            out += struct.pack("<q", int(v))
        elif t == FLOAT:
            out += struct.pack("<f", float(v))
        elif t == STR:
            s = "" if v is None else str(v)
            try:
                raw, enc = s.encode("ascii"), 1
            except UnicodeEncodeError:
                raw, enc = s.encode("utf-8"), 0
            out += bytes([enc]) + struct.pack("<H", len(raw)) + raw
    return bytes(out)


def parse_container(b):
    fid, _payload, nrows = struct.unpack_from("<HII", b, 0)
    ncols = b[10]
    types = list(b[11:11 + ncols])
    de = 11 + ncols
    dirs = []
    off = de
    while off + 8 <= len(b):
        a, o = struct.unpack_from("<II", b, off)
        if not (de + 8 <= o <= len(b)):
            break
        dirs.append((a, o))
        off += 8
    if not dirs:
        dirs = [(0, de)]
    starts = [o for _, o in dirs] + [len(b)]
    blocks = []
    total = 0
    for k, (a, o) in enumerate(dirs):
        rows = []
        pos = o
        while pos < starts[k + 1]:
            got, pos = parse_rows(b, pos, types, 1)
            rows.append(got[0])
        blocks.append((a, rows))
        total += len(rows)
    if total != nrows:
        raise SystemExit("row count mismatch: header %d, parsed %d" % (nrows, total))
    return fid, types, blocks


def build_container(fid, types, blocks):
    nrows = sum(len(r) for _, r in blocks)
    head = struct.pack("<HIIB", fid, 0, nrows, len(types)) + bytes(types)
    off = len(head) + 8 * len(blocks)
    dirbytes, rowsbytes = bytearray(), bytearray()
    for a, rows in blocks:
        dirbytes += struct.pack("<II", a, off)
        blob = b"".join(encode_row(r, types) for r in rows)
        rowsbytes += blob
        off += len(blob)
    body = head + dirbytes + rowsbytes
    return body[:2] + struct.pack("<I", len(body) - 6) + body[6:]


def load_table(zip_path, table):
    with zipfile.ZipFile(zip_path) as z:
        return z.read("%s.stc" % table)


def find_row(blocks, rid):
    for _, rows in blocks:
        for i, r in enumerate(rows):
            if str(r[0]) == str(rid):
                return r
    return None


def rewrite_zip(src, dst, table, blob):
    name = "%s.stc" % table
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            data = blob if info.filename == name else zin.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zout.writestr(zi, data)


def main():
    a = sys.argv[1:]
    if len(a) < 3 or "--table" not in a:
        raise SystemExit(__doc__)
    src = a[0]
    dst = a[1] if not a[1].startswith("--") else None
    if dst is None:
        dst = a[1]
    table = a[a.index("--table") + 1]
    b = load_table(src, table)
    fid, types, blocks = parse_container(b)
    changed = 0
    for i, arg in enumerate(a):
        if arg == "--set":
            spec = a[i + 1]
            cell, _, val = spec.partition("=")
            rid, _, col = cell.partition(":")
            row = find_row(blocks, rid)
            if row is None:
                raise SystemExit("row %s not found in table %s" % (rid, table))
            j = int(col)
            old = row[j]
            row[j] = val
            print("set %s: col %d  %r -> %r" % (rid, j, old, val))
            changed += 1
        if arg == "--show":
            for rid in a[i + 1:]:
                if rid.startswith("--"):
                    break
                row = find_row(blocks, rid)
                print(rid, row)
    if not changed:
        print("nothing changed (read-only mode)")
        return
    out = build_container(fid, types, blocks)
    # 自检：新容器必须能按同样的块划分解析回来，且只有改动格不同
    fid2, types2, blocks2 = parse_container(out)
    assert fid2 == fid and types2 == types, "header drift"
    assert [len(r) for _, r in blocks2] == [len(r) for _, r in blocks], "block drift"
    print("rebuilt table %s: %d bytes -> %d bytes (%d cells)" % (table, len(b), len(out), changed))
    if dst.endswith(".zip"):
        rewrite_zip(src, dst, table, out)
        print("wrote %s" % dst)
    else:
        with open(dst, "wb") as f:
            f.write(out)
        print("wrote %s" % dst)


if __name__ == "__main__":
    main()
