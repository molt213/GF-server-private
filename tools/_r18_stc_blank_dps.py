#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R18 图鉴实验：把 5005.stc 里 M887(424)/93R(419) 的 dynamic_passive_skill 置空。

背景（2026-11-02 客户端侧定位）：
  图鉴里已拥有的 M887(5005 id=424) / 93R(419) 详情页显示编号 999、大立绘
  空白、无阵营底，logcat 里 0 次 M887_big 加载尝试；对照 402 同样报 NRE
  但能回退静态图。5005 第 37 列（0 基 col36）字段名
  dynamic_passive_skill：424='1011605'、419='1010603'、402=''。
  待验证假设：**这一列非空本身**让客户端 InitView 在 LoadBigPic 之前断链。

重要口径：
  * 客户端拉的是 server/data/cdn/stc_package.zip 里的 5005.stc
    （不是 server/data/stc/5005.json）；data_version 在
    server/data/cdn/stc_version.json。
  * 只改 424/419 的 col36，**不动 402**（对照组）、不碰
    ResConfigLocal 与 android_keys.json（stc 包走独立 CDN 路径）。
  * 列号口径 0 基：用 server/data/stc/_5005_columns.json 校验
    [36] == "dynamic_passive_skill"、[35] == "passive_skill"、
    [37] == "effect_grid_center" 才允许写。
  * apply 前对原始 5005.stc 做 parse→build 往返逐字节比对；patch 后再做
    一次；并逐格确认除 424/419 的 col36 外所有单元格未变。
  * zip 里除 5005.stc 外的条目逐字节原样保留（重建后复核）。

子命令：
    status     打印 data_version / zip 大小 / 424/419/402 的 col36
    apply      备份 → 置空 424/419 col36 → 重建 zip → write_version()
    rollback   还原两个 .bak_r18 → 再次 write_version()（客户端重下旧包）
  可选 --show：额外打印 5005 第 34-38 列列名与 424/419/402 的逐列值
  （apply 内部无论是否带 --show 都会做同样的列名/行 id 断言）。

备份（apply 首次创建，rollback 使用；存在且与当前 zip 不一致时 apply 拒绝写）：
    server/data/cdn/stc_package.zip.bak_r18
    server/data/cdn/stc_version.json.bak_r18
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                                  # gfserver/
ZIP = ROOT / "server" / "data" / "cdn" / "stc_package.zip"
VERSION = ROOT / "server" / "data" / "cdn" / "stc_version.json"
ZIP_BAK = ZIP.with_name(ZIP.name + ".bak_r18")
VER_BAK = VERSION.with_name(VERSION.name + ".bak_r18")
COLS_JSON = ROOT / "server" / "data" / "stc" / "_5005_columns.json"

TABLE = "5005"
COL = 36                     # 0 基：dynamic_passive_skill
COL_NAME = "dynamic_passive_skill"
TARGET_IDS = ("424", "419")  # M887 / 93R
CONTROL_ID = "402"           # 对照行：保持空串不动

sys.path.insert(0, str(HERE))
import stc_patch as sp                       # noqa: E402
import build_stc_5209 as b5209               # noqa: E402

SHOW_COLS = (34, 35, 36, 37, 38)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_version():
    return json.loads(VERSION.read_text(encoding="utf-8"))


def read_blob(zip_path=None):
    return sp.load_table(str(zip_path or ZIP), TABLE)


def column_names():
    cols = json.loads(COLS_JSON.read_text(encoding="utf-8"))
    return [str(c) for c in cols]


def check_column_index(cols):
    """0 基列号口径断言：写死 col36 必须就是 dynamic_passive_skill。"""
    if len(cols) < 3 or COL >= len(cols):
        raise SystemExit("!! 5005 列元数据不足: len=%d" % len(cols))
    if cols[COL] != COL_NAME:
        raise SystemExit("!! 0 基 col%d 列名=%r，不是 %r（拒绝写）"
                         % (COL, cols[COL], COL_NAME))
    print("列号口径确认: 0 基 col%d == %r（上下文: 34=%r 35=%r 36=%r "
          "37=%r 38=%r）"
          % (COL, cols[COL], cols[34], cols[35], cols[36], cols[37],
             cols[38]))


def row_of(blocks, rid):
    row = sp.find_row(blocks, rid)
    if row is None:
        raise SystemExit("!! 5005.stc 里找不到行 id=%s" % rid)
    return row


def show_rows(blocks, cols):
    print("%-5s %-6s %s" % ("id", "col", "value"))
    for rid in TARGET_IDS + (CONTROL_ID,):
        row = row_of(blocks, rid)
        print("--- row %s (name=%r) 共 %d 列" % (rid, row[2], len(row)))
        for c in SHOW_COLS:
            print("    col%-2d %-24s = %r" % (c, cols[c], row[c]))


def parse_table(blob, label):
    fid, types, blocks = sp.parse_container(blob)
    if fid != int(TABLE):
        raise SystemExit("!! %s 表号=%r，应为 %s" % (label, fid, TABLE))
    if len(types) != 63:
        raise SystemExit("!! %s 列数=%d，应为 63" % (label, len(types)))
    return fid, types, blocks


def roundtrip(blob, fid, types, blocks, label):
    rebuilt = sp.build_container(fid, types, blocks)
    if rebuilt != blob:
        raise SystemExit("!! %s parse→build 往返不是逐字节一致"
                         "（原 %d / 新 %d 字节）" % (label, len(blob),
                                                     len(rebuilt)))
    print("%s parse→build 往返逐字节一致（%d 字节）" % (label, len(blob)))
    return rebuilt


def patch_blob(blob, cols):
    fid, types, blocks = parse_table(blob, "原始 5005.stc")
    check_column_index(cols)
    show_rows(blocks, cols)
    for rid in TARGET_IDS:
        row = row_of(blocks, rid)
        print("目标行 %s 当前 col%d=%r" % (rid, COL, row[COL]))
    ctrl_before = row_of(blocks, CONTROL_ID)[COL]
    roundtrip(blob, fid, types, blocks, "原始 5005.stc")

    # 逐格快照（除目标格外必须完全一致）
    before = [list(r) for _, rows in blocks for r in rows]
    for rid in TARGET_IDS:
        row_of(blocks, rid)[COL] = ""

    new_blob = sp.build_container(fid, types, blocks)
    # patch 后再做一次 parse→build 往返
    fid2, types2, blocks2 = parse_table(new_blob, "新 5005.stc")
    roundtrip(new_blob, fid2, types2, blocks2, "新 5005.stc")
    after = [list(r) for _, rows2 in blocks2 for r in rows2]
    if len(before) != len(after):
        raise SystemExit("!! patch 后行数变了: %d -> %d"
                         % (len(before), len(after)))
    changed = []
    for old, new in zip(before, after):
        if old != new:
            if str(old[0]) not in TARGET_IDS:
                raise SystemExit("!! 非目标行被改动: id=%r" % (old[0],))
            for c, (a, b) in enumerate(zip(old, new)):
                if a != b:
                    changed.append((str(old[0]), c, a, b))
    want = sorted((rid, COL) for rid in TARGET_IDS)
    got = sorted((rid, c) for rid, c, _a, _b in changed)
    if got != want:
        raise SystemExit("!! 改动格集合=%r，应恰为 %r" % (got, want))
    for rid, c, a, b in changed:
        print("改动: row %s col%d %r -> %r" % (rid, c, a, b))
    for rid in TARGET_IDS + (CONTROL_ID,):
        row = row_of(blocks2, rid)
        print("新值: row %s col%d=%r" % (rid, COL, row[COL]))
        if rid in TARGET_IDS and row[COL] != "":
            raise SystemExit("!! row %s col%d 未置空" % (rid, COL))
    if row_of(blocks2, CONTROL_ID)[COL] != ctrl_before:
        raise SystemExit("!! 对照行 %s col%d 被改动" % (CONTROL_ID, COL))
    print("对照行 %s col%d 保持 %r（未动）"
          % (CONTROL_ID, COL, ctrl_before))
    return new_blob


def rebuild_zip(new_blob):
    """重建 zip：除 5005.stc 外逐字节原样；原子替换。"""
    tmp = ZIP.with_name(ZIP.name + ".tmp_r18")
    sp.rewrite_zip(str(ZIP), str(tmp), TABLE, new_blob)
    old_b = read_blob()
    # 复核：条目顺序与其它条目字节完全一致
    with zipfile.ZipFile(ZIP) as zo, zipfile.ZipFile(tmp) as zn:
        n_old, n_new = zo.namelist(), zn.namelist()
        if n_old != n_new:
            raise SystemExit("!! 重建后 zip 条目顺序/数量变了")
        for name in n_old:
            if name == "%s.stc" % TABLE:
                continue
            if zo.read(name) != zn.read(name):
                raise SystemExit("!! 重建后非目标条目被改动: %s" % name)
    os.replace(str(tmp), str(ZIP))
    if read_blob() != new_blob:
        raise SystemExit("!! 重建后的 zip 内 5005.stc 与预期不一致")
    print("已重建 zip：其它 %d 个条目逐字节不变"
          % (len(n_old) - 1))
    print("5005.stc 大小 %d -> %d 字节"
          % (len(old_b), len(new_blob)))


def write_version(reason):
    ver = b5209.write_version(ZIP)
    print("已写 data_version=%s（zip_size=%d updated_at=%d，%s）"
          % (ver["data_version"], ver["zip_size"], ver["updated_at"], reason))
    return ver


def status(with_show=False):
    ver = read_version()
    cols = column_names()
    check_column_index(cols)
    size = ZIP.stat().st_size
    digest = sha256_file(ZIP)
    print("VERSION=%s" % VERSION)
    print("  data_version=%s updated_at=%d (%s)"
          % (ver.get("data_version"), int(ver.get("updated_at") or 0),
             ver.get("updated_at_text")))
    print("  zip_size(版本文件)=%s 实际=%d 一致=%s"
          % (ver.get("zip_size"), size, ver.get("zip_size") == size))
    print("  data_version==sha256(zip)[:32]: %s"
          % (ver.get("data_version") == digest[:32]))
    print("ZIP=%s" % ZIP)
    print("  大小=%d sha256=%s" % (size, digest))
    print("备份: %s %s" % (
        ZIP_BAK.name,
        ("存在 sha256=%s" % sha256_file(ZIP_BAK)) if ZIP_BAK.is_file()
        else "不存在"))
    print("备份: %s %s" % (
        VER_BAK.name,
        ("存在" if VER_BAK.is_file() else "不存在")))
    fid, types, blocks = parse_table(read_blob(), "当前 zip 内 5005.stc")
    print("当前 zip 内 5005.stc: 表号=%d 列数=%d 行数=%d"
          % (fid, len(types), sum(len(r) for _, r in blocks)))
    for rid in TARGET_IDS + (CONTROL_ID,):
        row = row_of(blocks, rid)
        print("  row %-4s %-22r col%d(%s)=%r"
              % (rid, row[2], COL, COL_NAME, row[COL]))
    if with_show:
        show_rows(blocks, cols)
    return ver


def backup_once():
    """创建 .bak_r18；已存在且与当前 zip 一致时复用，否则拒绝覆盖。"""
    if ZIP_BAK.is_file() != VER_BAK.is_file():
        raise SystemExit("!! 备份不成对（zip=%s version=%s），先人工核对/删除"
                         % (ZIP_BAK.is_file(), VER_BAK.is_file()))
    cur_zip = sha256_file(ZIP)
    if ZIP_BAK.is_file():
        bak_zip = sha256_file(ZIP_BAK)
        if bak_zip != cur_zip:
            raise SystemExit(
                "!! 备份已存在且与当前 zip 不一致（%s != %s），拒绝覆盖。"
                "若要重新开始实验，先 rollback 或人工确认后删除两个 .bak_r18"
                % (bak_zip, cur_zip))
        print("备份已存在且与当前 zip 一致，复用: %s sha256=%s"
              % (ZIP_BAK, bak_zip))
    else:
        shutil.copy2(str(ZIP), str(ZIP_BAK))
        bak_zip = sha256_file(ZIP_BAK)
        print("已备份 %s -> %s" % (ZIP, ZIP_BAK))
        print("  sha256(zip)=%s" % bak_zip)
    if VER_BAK.is_file():
        print("备份已存在，复用: %s" % VER_BAK)
    else:
        shutil.copy2(str(VERSION), str(VER_BAK))
        print("已备份 %s -> %s" % (VERSION, VER_BAK))
    for p in (ZIP_BAK, VER_BAK):
        print("  备份 %s sha256=%s" % (p, sha256_file(p)))
    print("  data_version(备份)=%s"
          % json.loads(VER_BAK.read_text(encoding="utf-8")).get(
              "data_version"))


def apply(with_show=False):
    if not ZIP.is_file() or not VERSION.is_file():
        raise SystemExit("!! 缺文件: %s / %s" % (ZIP, VERSION))
    cols = column_names()
    blob = read_blob()
    print("== apply 前 ==")
    status(with_show)
    new_blob = patch_blob(blob, cols)
    backup_once()
    print("== 重建 zip ==")
    rebuild_zip(new_blob)
    write_version("apply：客户端按新 data_version 重下实验包")
    print("== apply 后 ==")
    status(with_show)
    return 0


def rollback(with_show=False):
    if not ZIP_BAK.is_file() or not VER_BAK.is_file():
        raise SystemExit("!! 备份不全，无法 rollback: %s / %s"
                         % (ZIP_BAK, VER_BAK))
    print("== rollback 前 ==")
    status(with_show)
    cur_ver = read_version().get("data_version")
    tmp = ZIP.with_name(ZIP.name + ".tmp_r18")
    shutil.copy2(str(ZIP_BAK), str(tmp))
    os.replace(str(tmp), str(ZIP))
    shutil.copy2(str(VER_BAK), str(VERSION))
    print("已还原: %s（sha256=%s）" % (ZIP, sha256_file(ZIP)))
    print("已还原: %s（data_version=%s）"
          % (VERSION, read_version().get("data_version")))
    if sha256_file(ZIP) != sha256_file(ZIP_BAK):
        raise SystemExit("!! 还原后的 zip 与备份 sha256 不一致")
    ver = write_version("rollback：从实验包 %s 换回旧包，再次 bump "
                        "data_version 让客户端重下" % cur_ver)
    if ver["data_version"] == cur_ver:
        raise SystemExit("!! rollback 后 data_version 未变化: %s" % cur_ver)
    print("data_version 变化: apply 后 %s -> rollback 后 %s"
          % (cur_ver, ver["data_version"]))
    print("== rollback 后 ==")
    status(with_show)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="R18 图鉴实验：5005.stc dynamic_passive_skill 置空")
    ap.add_argument("cmd", nargs="?", default="status",
                    choices=["status", "apply", "rollback", "show"])
    ap.add_argument("--show", action="store_true",
                    help="打印 5005 第 34-38 列列名与 424/419/402 行值")
    args = ap.parse_args(argv)
    with_show = args.show or args.cmd == "show"
    cmd = "status" if args.cmd == "show" else args.cmd
    if cmd == "status":
        status(with_show)
        return 0
    if cmd == "apply":
        return apply(with_show)
    return rollback(with_show)


if __name__ == "__main__":
    raise SystemExit(main())
