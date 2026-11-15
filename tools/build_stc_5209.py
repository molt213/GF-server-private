"""把 PC 客户端 5209.stc（10 列）转成 Android 9 列 iissssssi，补 3 周窗口，
替换 server/data/cdn/stc_package.zip 内的 5209.stc，并同步 data_version。

背景（docs/DAILY_CONTRACT.md §10）：
  PC  `5209.stc` 容器：table=5209, 34 行, 10 列 `iii sssssss`，
      列序 id,type,item,pt,gift,gift2,start_time,end_time,gift_background,<未知>。
  Android `Cmd.StcDaily_pass::_Pack` 只写 9 个字段：
      id,type,pt,gift,gift2,start_time,end_time,gift_background,item
  即 `iissssssi`：PC 第 3 列 item 移到第 9 列，PC 第 10 列（"1,28" 等）丢弃。

三周窗口（PLAN_9 §3.1）：
  从 PC 最后一行的 end_time 起，每 21 天追加一行，直到覆盖 2027-12-31；
  新行沿用最后一行的 type/pt/gift/gift2/item/gift_background，id 顺延。
  这样客户端 `DailyPointPrizeInfo.isOpenTime`（strict start<now<end）在
  2026-10-28 及以后仍有开放窗口（PC 原表 2026-01-15 就断了）。

行为：
  1. 解析 PC 5209（只读）；
  2. 生成 Android 9 列表 + 追加行；
  3. 备份旧 zip → stc_package.zip.bak_<时间戳>；
  4. 重建 zip（其它条目逐字节原样保留），原子替换；
  5. 重开新 zip 校验 5209 行数/列数；
  6. 写 server/data/stc/daily_pass.json（服务端读积分阈值/奖励用）；
  7. 写 server/data/cdn/stc_version.json（新的 data_version，登录 version
     闸门读取，客户端按新版本重新拉 stc_package.zip）。

不改客户端资源包；PC 文件只读。可重复执行（同样的 PC 输入 → 同样的 5209）。

用法：
  python tools/build_stc_5209.py                 # 默认路径，真改 zip
  python tools/build_stc_5209.py --dry-run       # 只打印，不动 zip
  python tools/build_stc_5209.py --pc <5209.stc> --zip <stc_package.zip>
"""
import argparse
import calendar
import hashlib
import json
import os
import shutil
import struct
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]              # gfserver/
DEFAULT_PC = Path(r"D:/steam/steamapps/common/GIRLS' FRONTLINE/"
                  r"GrilsFrontLine_Data/StreamingAssets/Res/Pc/stc/5209.stc")
DEFAULT_ZIP = ROOT / "server" / "data" / "cdn" / "stc_package.zip"
PASS_JSON = ROOT / "server" / "data" / "stc" / "daily_pass.json"
VERSION_JSON = ROOT / "server" / "data" / "cdn" / "stc_version.json"

TABLE_ID = 5209
ANDROID_TYPES = [0x05, 0x05, 0x0B, 0x0B, 0x0B, 0x0B, 0x0B, 0x0B, 0x05]
ANDROID_COLUMNS = ["id", "type", "pt", "gift", "gift2", "start_time",
                   "end_time", "gift_background", "item"]
WINDOW_DAYS = 21
APPEND_UNTIL = datetime(2027, 12, 31, 23, 59, 59)
DATE_FMT = "%Y-%m-%d %H:%M:%S"


# ---------------------------------------------------------------- .stc 容器
def parse_stc(blob):
    """解析 .stc → (rows, col_types)。容器格式与 tools/stc_table_extract.py 相同。"""
    tid, _payload, nrows, ncols = struct.unpack_from("<HIIB", blob, 0)
    if tid != TABLE_ID:
        raise SystemExit("不是 5209 表：table=%d" % tid)
    types = list(blob[11:11 + ncols])
    p = 11 + ncols
    _first_rowid, first_off = struct.unpack_from("<II", blob, p)
    ndir = (first_off - p) // 8

    def read_val(t, off):
        if t == 0x0B:
            ln = struct.unpack_from("<H", blob, off + 1)[0]
            return blob[off + 3:off + 3 + ln].decode("utf-8", "replace"), \
                off + 3 + ln
        if t == 0x01:
            return bool(blob[off]), off + 1
        if t in (0x05, 0x08):
            return struct.unpack_from("<i", blob, off)[0], off + 4
        if t == 0x09:
            return struct.unpack_from("<f", blob, off)[0], off + 4
        raise ValueError("unknown col type %02X" % t)

    rows = []
    for blk in range(ndir):
        _rid, off = struct.unpack_from("<II", blob, p + blk * 8)
        if blk + 1 < ndir:
            end = struct.unpack_from("<I", blob, p + (blk + 1) * 8 + 4)[0]
        else:
            end = len(blob)
        o = off
        while o < end:
            vals = []
            for t in types:
                v, o = read_val(t, o)
                vals.append(v)
            rows.append(vals)
    if len(rows) != nrows:
        raise SystemExit("5209 行数不符：头 %d 实际 %d" % (nrows, len(rows)))
    return rows, types


def pack_stc(rows, block_size=10):
    """按 Android 9 列布局打包 stc。字符串编码 [enc=1][len u16][utf8]。"""
    ncols = len(ANDROID_TYPES)
    blocks = [rows[i:i + block_size]
              for i in range(0, len(rows), block_size)] or [[]]

    def enc_val(t, v):
        if t == 0x0B:
            b = str(v).encode("utf-8")
            return b"\x01" + struct.pack("<H", len(b)) + b
        if t == 0x01:
            return b"\x01" if v else b"\x00"
        if t in (0x05, 0x08):
            return struct.pack("<i", int(v))
        raise ValueError("bad col type %02X" % t)

    header_len = 11 + ncols + 8 * len(blocks)
    body = bytearray()
    directory = []
    for blk in blocks:
        first_id = int(blk[0][0]) if blk else 0
        directory.append((first_id, header_len + len(body)))
        for row in blk:
            if len(row) != ncols:
                raise SystemExit("行长度 %d != 9: %r" % (len(row), row))
            for t, v in zip(ANDROID_TYPES, row):
                body += enc_val(t, v)
    total = header_len + len(body)
    out = bytearray(struct.pack("<HIIB", TABLE_ID, total - 6, len(rows),
                                ncols))
    out += bytes(ANDROID_TYPES)
    for first_id, off in directory:
        out += struct.pack("<II", first_id, off)
    out += body
    assert len(out) == total, (len(out), total)
    return bytes(out)


# ---------------------------------------------------------------- 行转换
def parse_dt(s):
    return datetime.strptime(str(s).strip(), DATE_FMT)


def pc_to_android_row(pc_row):
    """PC 10 列 → Android 9 列（契约 §10.2）。"""
    if len(pc_row) != 10:
        raise SystemExit("PC 5209 行应有 10 列，实际 %d: %r"
                         % (len(pc_row), pc_row))
    return [pc_row[0],          # id
            pc_row[1],          # type
            pc_row[3],          # pt
            pc_row[4],          # gift
            pc_row[5],          # gift2
            pc_row[6],          # start_time
            pc_row[7],          # end_time
            pc_row[8],          # gift_background
            pc_row[2]]          # item（PC 第 3 列）


def append_windows(rows, until=APPEND_UNTIL, days=WINDOW_DAYS):
    """从最后一行 end_time 起，每 days 天追加一行，沿用最后一行的
    type/pt/gift/gift2/item/gift_background，id 顺延。返回 (rows, 追加行数)。"""
    if not rows:
        return rows, 0
    last = list(rows[-1])
    cur_end = parse_dt(last[6])
    next_id = int(last[0]) + 1
    added = 0
    while cur_end < until:
        start = cur_end
        end = start + timedelta(days=days)
        rows.append([
            next_id,
            last[1],                     # type
            last[2],                     # pt
            last[3],                     # gift
            last[4],                     # gift2
            start.strftime(DATE_FMT),
            end.strftime(DATE_FMT),
            last[7],                     # gift_background
            last[8],                     # item
        ])
        next_id += 1
        added += 1
        cur_end = end
    return rows, added


# ---------------------------------------------------------------- zip 替换
def replace_in_zip(zip_path, member_base, new_blob, dry_run=False):
    """备份原 zip，重建（其它条目原样保留），原子替换。返回备份路径。"""
    if not zip_path.is_file():
        raise SystemExit("zip 不存在: %s" % zip_path)
    into = zipfile.ZipFile(zip_path)
    names = into.namelist()
    target = None
    for n in names:
        if n.rsplit("/", 1)[-1] == member_base:
            target = n
            break
    if target is None:
        raise SystemExit("zip 内没有 %s" % member_base)
    if dry_run:
        into.close()
        return None
    backup = zip_path.with_name(zip_path.name + ".bak_"
                                + time.strftime("%Y%m%d_%H%M%S"))
    n = 1
    while backup.exists():
        backup = zip_path.with_name(zip_path.name + ".bak_"
                                    + time.strftime("%Y%m%d_%H%M%S")
                                    + "_%d" % n)
        n += 1
    shutil.copy2(str(zip_path), str(backup))
    tmp = zip_path.with_name(zip_path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
        for name in names:
            if name == target:
                out.writestr(into.getinfo(name), new_blob)
            else:
                out.writestr(into.getinfo(name), into.read(name))
    into.close()
    os.replace(str(tmp), str(zip_path))
    return backup


def verify_zip(zip_path, expect_rows):
    with zipfile.ZipFile(zip_path) as z:
        entry = None
        for n in z.namelist():
            if n.rsplit("/", 1)[-1] == "5209.stc":
                entry = n
                break
        if entry is None:
            raise SystemExit("新 zip 内缺 5209.stc")
        blob = z.read(entry)
    rows, types = parse_stc(blob)
    if len(rows) != expect_rows:
        raise SystemExit("新 zip 5209 行数 %d != %d" % (len(rows), expect_rows))
    if types != ANDROID_TYPES:
        raise SystemExit("新 zip 5209 列型 %r != %r"
                         % ([hex(t) for t in types],
                            [hex(t) for t in ANDROID_TYPES]))
    return len(blob), len(rows)


def write_pass_json(rows):
    d = {
        "id": TABLE_ID,
        "name": "daily_pass",
        "nrows": len(rows),
        "ncols": len(ANDROID_COLUMNS),
        "col_types": "iissssssi",
        "class": "Cmd.StcDaily_pass",
        "columns": ANDROID_COLUMNS,
        "source": "PC stc/5209.stc 10 列 → Android 9 列 + %d 天窗口"
                  % WINDOW_DAYS,
        "rows": rows,
    }
    tmp = PASS_JSON.with_name(PASS_JSON.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    os.replace(str(tmp), str(PASS_JSON))
    return PASS_JSON


def write_version(zip_path, explicit=None):
    # data_version 是客户端缓存键（32 位十六进制）；用 SHA-256 前 32 位，
    # 不用 md5（弱哈希，且这里只需要「包变了版本就变」）。
    digest = explicit or hashlib.sha256(zip_path.read_bytes()).hexdigest()[:32]
    if not (len(digest) == 32 and all(c in "0123456789abcdef" for c in digest)):
        raise SystemExit("data_version 必须是 32 位小写十六进制: %r" % digest)
    now = int(time.time())
    payload = {
        "data_version": digest,
        "updated_at": now,
        "updated_at_text": time.strftime(DATE_FMT, time.localtime(now)),
        "source": "tools/build_stc_5209.py",
        "zip_size": zip_path.stat().st_size,
    }
    tmp = VERSION_JSON.with_name(VERSION_JSON.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    os.replace(str(tmp), str(VERSION_JSON))
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="重建 5209.stc（Android 9 列）")
    ap.add_argument("--pc", default=str(DEFAULT_PC))
    ap.add_argument("--zip", default=str(DEFAULT_ZIP))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--version", default=None,
                    help="手动指定 data_version（默认取新 zip 的 md5）")
    args = ap.parse_args(argv)

    pc = Path(args.pc)
    zp = Path(args.zip)
    if not pc.is_file():
        raise SystemExit("PC 5209 不存在: %s" % pc)

    rows, types = parse_stc(pc.read_bytes())
    print("PC 5209: %d 行 / %d 列 / 列型 %s"
          % (len(rows), len(types), " ".join("%02X" % t for t in types)))
    android = [pc_to_android_row(r) for r in rows]
    android, added = append_windows(android)
    print("追加 %d 行三周窗口（%d 天），总计 %d 行；首行 %s ~ 末行 %s"
          % (added, WINDOW_DAYS, len(android), android[0][5], android[-1][6]))

    blob = pack_stc(android)
    print("新 5209.stc: %d 字节" % len(blob))
    if args.dry_run:
        print("dry-run：不写 zip / json / version")
        return 0

    backup = replace_in_zip(zp, "5209.stc", blob)
    size, nrows = verify_zip(zp, len(android))
    print("已替换 %s（备份 %s）；新条目 %d 字节 / %d 行"
          % (zp, backup.name if backup else "-", size, nrows))
    if backup is not None:
        with zipfile.ZipFile(backup) as z:
            for n in z.namelist():
                if n.rsplit("/", 1)[-1] == "5209.stc":
                    old = z.read(n)
                    try:
                        old_rows, _ = parse_stc(old)
                        print("备份内旧 5209: %d 行" % len(old_rows))
                    except (SystemExit, struct.error):
                        # 历史包里的 5209 是 10 字节空占位（tables2/5209.json
                        # nrows=0），连 11 字节头都不完整；只报大小。
                        print("备份内旧 5209: %d 字节（空占位/不可解析）"
                              % len(old))
                    break

    out = write_pass_json(android)
    print("已写 %s" % out)
    ver = write_version(zp, args.version)
    print("data_version -> %s（%s）"
          % (ver["data_version"], VERSION_JSON))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
