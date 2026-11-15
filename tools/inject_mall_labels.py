#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""往 asset_texttable.ab 的 mall.txt 里追加商城中文名（round13）。

客户端的商品名走 labels[giftbag_name]；giftbag_name 形如 mall-10098001，
对应 mall.txt 的 key = "mall-1" + 7 位零填充 id。

只做一件事：找到 m_Name == "mall" 的 TextAsset，在 m_Script 末尾追加
LABELS 里的 `key,value`。不新增/删除对象，不重建 CAB，沿用原 AssetBundle 与
容器路径（与 tools/patch_cdn_lua.py 的保存方式一致）。

幂等：LABELS 的 key 全部已存在时直接退出，不改文件。

用法：
  python -I tools/inject_mall_labels.py --dry --out D:/claude/gf/.tmp/round13/_tt_dry.ab
  python -I tools/inject_mall_labels.py
"""
import argparse
import gc
import hashlib
import os
import pathlib
import shutil
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)                       # .../gfserver
CDN = pathlib.Path(ROOT, "server", "data", "cdn").resolve()
ANDROID = CDN / "android3060"
BUNDLE = ANDROID / "7e2f43c11be5882912e64c4708df74aeassettexttable.ab"
BACKUP = pathlib.Path(r"D:\claude\gf\.tmp\round13\assettexttable.ab.orig")
ROUND13 = pathlib.Path(r"D:\claude\gf\.tmp\round13")

TARGET_ASSET = "mall"
ORIG_LINES = 4609

LABELS = [
    ("mall-10098001", "60钻石"),
    ("mall-10098002", "300钻石"),
    ("mall-10098003", "680钻石"),
    ("mall-10098004", "1680钻石"),
    ("mall-10098005", "3280钻石"),
    ("mall-10098006", "6480钻石"),
    ("mall-10098007", "钻石月卡（30天）"),
    ("mall-10098008", "物资月卡（30天）"),
    ("mall-10098009", "自律月卡（30天）"),
    ("mall-10098031", "格琳娜特供补给·记忆碎片"),
    ("mall-10098032", "格琳娜特供补给·增幅胶囊"),
    ("mall-10098033", "格琳娜特供补给·通用配件"),
    ("mall-10098034", "格琳娜特供补给·妖精指令"),
    ("mall-10098035", "双11采购超值礼包"),
    ("mall-10098036", "四星人形调用函"),
    ("mall-10098037", "双十二编制扩充特惠"),
    ("mall-10098038", "资源特惠补给"),
    ("mall-10098039", "慢休克超导作战补给"),
    ("mall-10098040", "四星人形调用函"),
    ("mall-10098041", "黄金周超导作战礼包"),
    ("mall-10098042", "改名卡"),
    ("mall-10098043", "四星人形调用函"),
    ("mall-10098044", "圣诞编制扩充特惠"),
    ("mall-10098045", "编制扩充特惠"),
    ("mall-10098046", "白情甜蜜补给Ⅲ"),
    ("mall-10098047", "养成每周补给"),
    ("mall-10098048", "一发入魂礼包"),
    ("mall-10098049", "珍藏装扮券"),
    ("mall-10098050", "错构之泉限定装扮券·壹"),
    ("mall-10098051", "22重困境限定装扮券·壹"),
    ("mall-10098052", "零电荷限定装扮券·壹"),
    ("mall-10098053", "银染显影限定装扮券·壹"),
    ("mall-10098054", "孤立丛林限定装扮券·壹"),
    ("mall-10098055", "珍藏装扮券·白情"),
    ("mall-10098056", "珍藏装扮券·周年庆"),
    ("mall-10098057", "珍藏装扮券·儿童节"),
    ("mall-10098058", "珍藏装扮券·夏日"),
    ("mall-10098059", "珍藏装扮券·奇境幻想"),
    ("mall-10098060", "珍藏装扮券·都市风尚"),
]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def split_script(text):
    """按物理行切分，保留每行的 \\r 去掉与否的信息。返回 (lines, newline, trailing)。

    lines 不含行尾；newline 是检测到的行尾（\\r\\n 或 \\n）；
    trailing 表示原文是否以行尾结束。
    """
    nl = "\r\n" if "\r\n" in text else "\n"
    trailing = text.endswith(nl)
    body = text[:-len(nl)] if trailing else text
    lines = body.split(nl) if body else []
    if any("\r" in ln or "\n" in ln for ln in lines):
        raise SystemExit("!! mall.txt 行内出现裸 \\r/\\n，拒绝按行处理")
    return lines, nl, trailing


def find_asset(env, name):
    hits = []
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        d = o.read()
        if d.m_Name == name:
            hits.append((o, d))
    if len(hits) != 1:
        raise SystemExit("!! 期望恰好 1 个 TextAsset(%s)，实际 %d" % (name, len(hits)))
    return hits[0]


def key_of(line):
    return line.split(",", 1)[0]


def verify(path, orig_path, expect_lines, expect_labels):
    env = UnityPy.load(str(path))
    orig_env = None
    try:
        o, d = find_asset(env, TARGET_ASSET)
        lines, nl, trailing = split_script(d.m_Script)
        print("  校验：%d 行，行尾=%r，trailing=%r" % (len(lines), nl, trailing))
        if len(lines) != expect_lines:
            raise SystemExit("!! 行数 %d != 期望 %d" % (len(lines), expect_lines))
        got = {}
        for ln in lines:
            k, _, v = ln.partition(",")
            got[k] = v
        for k, v in expect_labels:
            if got.get(k) != v:
                raise SystemExit("!! %s 期望 %r 实际 %r" % (k, v, got.get(k)))
        # 备份逐行 diff
        orig_env = UnityPy.load(str(orig_path))
        _oo, od = find_asset(orig_env, TARGET_ASSET)
        o_lines, o_nl, o_trailing = split_script(od.m_Script)
        if len(o_lines) != ORIG_LINES:
            raise SystemExit("!! 备份行数 %d != %d" % (len(o_lines), ORIG_LINES))
        if o_nl != nl or o_trailing != trailing:
            raise SystemExit("!! 行尾风格与备份不一致：%r/%r vs %r/%r"
                             % (nl, trailing, o_nl, o_trailing))
        if lines[:ORIG_LINES] != o_lines:
            diff = [i for i, (a, b) in enumerate(zip(o_lines, lines[:ORIG_LINES])) if a != b]
            raise SystemExit("!! 前 %d 行与备份不一致，首个差异行 %r"
                             % (ORIG_LINES, diff[:3]))
        for k, _v in expect_labels:
            if any(key_of(ln) == k for ln in o_lines):
                raise SystemExit("!! 备份里已存在 key %s，注入目标不成立" % k)
        print("  校验：前 %d 行与备份完全一致；%d 个 key 在备份中均不存在"
              % (ORIG_LINES, len(expect_labels)))
        return lines, o_lines
    finally:
        # Windows 下必须释放 mmap/文件句柄，否则后续 os.replace 报 WinError 5
        del env
        if orig_env is not None:
            del orig_env
        gc.collect()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", default=str(BUNDLE))
    ap.add_argument("--backup", default=str(BACKUP))
    ap.add_argument("--out", default=None,
                    help="dry-run 时的输出包路径（不覆盖原包）")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    bundle = pathlib.Path(a.bundle)
    backup = pathlib.Path(a.backup)
    if not bundle.exists():
        raise SystemExit("缺目标包 %s" % bundle)
    if not backup.exists():
        raise SystemExit("缺阶段一备份 %s，拒绝改动" % backup)

    before_sha = sha256_file(bundle)
    before_bytes = bundle.stat().st_size
    print("目标 %s" % bundle)
    print("  改动前 %d bytes sha256=%s" % (before_bytes, before_sha))
    print("  备份   %s (%d bytes sha256=%s)"
          % (backup, backup.stat().st_size, sha256_file(backup)))

    env = UnityPy.load(str(bundle))
    obj, ta = find_asset(env, TARGET_ASSET)
    text = ta.m_Script
    lines, nl, trailing = split_script(text)
    print("  mall.txt 现有 %d 行，行尾=%r" % (len(lines), nl))

    existing = {key_of(ln) for ln in lines}
    todo = [(k, v) for k, v in LABELS if k not in existing]
    already = [k for k, _v in LABELS if k in existing]
    if already:
        print("  已存在的 key（跳过）：%r" % already)
    if not todo:
        print("%d 个 key 已全部存在，无需改动；文件保持原样（幂等）。" % len(LABELS))
        verify(str(bundle), str(backup), len(lines), LABELS)
        return 0

    for k, v in todo:
        if "\n" in v or "\r" in v or "," in v:
            raise SystemExit("!! 标签值非法：%r" % v)
    print("  待追加 %d 条：%r" % (len(todo), [k for k, _ in todo]))

    # 允许上一轮已注入的 LABELS 行（当前包是 4609 + 9 条）；多出的每一行
    # 都必须能在 LABELS 里找到同 key 同值，否则拒绝改动。
    label_map = dict(LABELS)
    existing_labels = [k for k, _v in LABELS if k in existing]
    extra = lines[ORIG_LINES:]
    if len(lines) < ORIG_LINES or len(extra) != len(existing_labels):
        raise SystemExit("!! 现有行数 %d 异常（原始 %d + 已注入 LABELS %d）"
                         % (len(lines), ORIG_LINES, len(existing_labels)))
    for ln in extra:
        k, _, v = ln.partition(",")
        if label_map.get(k) != v:
            raise SystemExit("!! 已存在的附加行 %r 不在 LABELS 或值不符" % ln)
    if trailing:
        new_text = text + "".join("%s,%s%s" % (k, v, nl) for k, v in todo)
    else:
        new_text = text + nl + nl.join("%s,%s" % (k, v) for k, v in todo)

    try:
        ta.m_Script = new_text
        ta.save()
    except Exception as exc:                       # 与 patch_cdn_lua 同兜底
        log("  m_Script 直写失败（%r），改用 save_typetree" % exc)
        tt = obj.read_typetree()
        tt["m_Script"] = new_text
        obj.save_typetree(tt)

    out = env.file.save(packer="lz4")
    # 先释放对原包的句柄，否则 os.replace 覆盖目标会 WinError 5
    del obj, ta, env
    gc.collect()
    expect_lines = len(lines) + len(todo)

    if a.dry:
        out_path = pathlib.Path(a.out or (ROUND13 / "_tt_dry.ab"))
        out_path.write_bytes(out)
        print("  [dry] 已写 %s (%d bytes sha256=%s)"
              % (out_path, len(out), hashlib.sha256(out).hexdigest()))
        verify(str(out_path), str(backup), expect_lines, LABELS)
        print("[dry] 原包未改动。")
        return 0

    tmp = ROUND13 / "_tt_new.ab"
    tmp.write_bytes(out)
    verify(str(tmp), str(backup), expect_lines, LABELS)
    # os.replace 生成新 inode，避免把 .tmp/seed_stage 的硬链接副本一起改掉
    os.replace(str(tmp), str(bundle))
    after_sha = sha256_file(bundle)
    after_bytes = bundle.stat().st_size
    verify(str(bundle), str(backup), expect_lines, LABELS)
    print("\n写入完成：%d -> %d bytes；sha256 %s -> %s"
          % (before_bytes, after_bytes, before_sha, after_sha))
    with open(ROUND13 / "backups_r13.log", "a", encoding="utf-8") as f:
        f.write("mallfix inject_mall_labels %s bytes %d->%d sha256 %s->%s\n"
                % (bundle, before_bytes, after_bytes, before_sha, after_sha))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
