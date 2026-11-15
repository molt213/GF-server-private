"""把官方清单里的整条条目（含 assetAllRes 行）搬进现役清单。

场景：我们自己合成了某个包（M16 三约束），而官方清单里那条条目的资产行
就是正确模板——官方 pathKey 大小写、resName、hashCodes、hasCodes 都对，
不需要 add_bundle_entries.py 那套「从包内容器现造行 + fix_entry_resname +
recase_added_pathkeys 补救」的流程。本工具只重写**包级元数据**
（hashString / resname / fileHash / fileHashs / crc / sizes）指向我们磁盘上的包，
资产行原样保留。

用法：
  python tools/copy_official_entry.py --in-raw <raw> --out-bundle <bundle> \
      --name "character_m4 sopmod ii_4507_he" \
      --file "server/data/cdn/android3060/77b1...he.ab" \
      [--src server/data/cdn/ResConfigLocal.full.bak] [--res-vison 190128] [--dry]
  python tools/copy_official_entry.py --emit-raw <raw>     # 从 SHELL 导出 ResData raw

路径口径：--in-raw/--out-bundle/--emit-raw 只取纯文件名，固定落在 WORK_ROOT 下。
--file 可以是相对 ROOT 的路径或绝对路径。
"""
import argparse
import os
import re
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)                       # .../gfserver
WORK_ROOT = Path(os.path.dirname(ROOT))            # .../gf   （临时文件都放这儿）
CDN = os.path.join(ROOT, "server", "data", "cdn")
SHELL = os.path.join(CDN, "ResConfigLocal")
DEFAULT_SRC = os.path.join(CDN, "ResConfigLocal.full.bak")

norm = tm.norm
HEX32 = re.compile(r"^[0-9a-f]{32}")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def work_file(name):
    if not name or name != os.path.basename(name):
        raise SystemExit("只接受纯文件名: %r" % name)
    if name in (".", "..") or "/" in name or "\\" in name:
        raise SystemExit("非法文件名: %r" % name)
    return WORK_ROOT / name


def load_raw(path):
    """清单可能是裸 raw，也可能是 UnityFS bundle（现役/SHELL 都是后者）。"""
    with open(path, "rb") as f:
        blob = f.read()
    if blob[:7] != b"UnityFS":
        return blob
    env = UnityPy.load(path)
    for o in env.objects:
        if o.type.name == "MonoBehaviour":
            try:
                if o.read().m_Name == "ResData":
                    return o.get_raw_data()
            except Exception:
                continue
    raise SystemExit("没有 ResData: " + path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-raw")
    ap.add_argument("--out-bundle")
    ap.add_argument("--out-raw", help="把改写后的 raw 也落一份（供 key 表重生成）")
    ap.add_argument("--emit-raw", help="从 SHELL 里导出 ResData raw 到仓库根（纯文件名）")
    ap.add_argument("--name", help="要搬的 assetBundleName")
    ap.add_argument("--file", help="我们磁盘上的包（相对 gfserver 或绝对路径）")
    ap.add_argument("--src", default=DEFAULT_SRC, help="条目来源清单")
    ap.add_argument("--res-vison")
    ap.add_argument("--replace", action="store_true",
                    help="现役清单里已有同名条目时替换（默认报错退出）")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    if a.emit_raw:
        raw = load_raw(SHELL)
        p = work_file(a.emit_raw)
        p.write_bytes(raw)
        log("raw -> %s (%d bytes)" % (p, p.stat().st_size))
        return

    if not (a.in_raw and a.out_bundle):
        raise SystemExit("需要 --in-raw 与 --out-bundle（或 --emit-raw）")
    if not (a.name and a.file):
        raise SystemExit("需要 --name 与 --file")

    fp = a.file if os.path.isabs(a.file) else os.path.join(ROOT, a.file)
    if not os.path.isfile(fp):
        raise SystemExit("磁盘上没有这个包: " + fp)

    # ---- 源清单里找条目 -------------------------------------------------
    s_head, s_sc, s_lists, s_enc, _ = tm.parse(load_raw(a.src))
    key = norm(a.name)
    src_entry = None
    for lst in ("Base", "Add", "JP", "CN", "passivity"):
        for it in s_lists[lst]:
            if norm(it.get("assetBundleName") or "") == key:
                src_entry = it
                src_lst = lst
                break
        if src_entry:
            break
    if src_entry is None:
        raise SystemExit("源清单里没有条目: " + a.name)

    # ---- 目标清单 -------------------------------------------------------
    raw = work_file(a.in_raw).read_bytes()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison

    dup = None
    for lst in ("Base", "Add"):
        for i, it in enumerate(lists[lst]):
            if norm(it.get("assetBundleName") or "") == key:
                dup = (lst, i, it)
                break
        if dup:
            break
    if dup and not a.replace:
        raise SystemExit("现役清单已有条目 %s（[%s] #%d）；要替换请加 --replace"
                         % (a.name, dup[0], dup[1]))

    # ---- 包级元数据：指向我们的包 ---------------------------------------
    base = os.path.basename(fp)
    stem = base[:-3] if base.endswith(".ab") else base
    m = HEX32.match(stem)
    if not m:
        raise SystemExit("包名不以 32-hex 前缀开头，无法定 hashString/resname: " + base)
    hash_string = m.group(0)
    size = os.path.getsize(fp)
    file_hash = tm.sha1_dashed(fp)

    import copy
    entry = copy.deepcopy(src_entry)
    entry["assetBundleName"] = a.name
    entry["hashString"] = hash_string
    entry["resname"] = hash_string + a.name
    entry["fileHash"] = file_hash
    entry["fileHashs"] = [file_hash]
    entry["crc"] = 0
    entry["sizeOriginal"] = size
    entry["sizeCompress"] = size

    # ---- hashCode 冲突检查 ---------------------------------------------
    taken = {}
    for lst in ("Base", "Add", "JP", "CN", "passivity"):
        for it in lists[lst]:
            if norm(it.get("assetBundleName") or "") == key:
                continue
            for r in it.get("assetAllRes") or []:
                taken.setdefault(int(r.get("hashCode") or 0), []).append(
                    (it.get("assetBundleName"), r.get("pathKey")))
    bad = []
    for r in entry.get("assetAllRes") or []:
        hc = int(r.get("hashCode") or 0)
        if not hc:
            bad.append((hc, r.get("pathKey"), "hashCode 为 0（客户端会丢这行）"))
        elif hc in taken:
            bad.append((hc, r.get("pathKey"), "与 %s 的 %s 冲突" % taken[hc][0]))
    if bad:
        for hc, pk, why in bad:
            log("!! %d %s -> %s" % (hc, pk, why))
        raise SystemExit("hashCode 检查未过，未写文件")

    log("条目 %s：%d 条资产行，hashCode 全部唯一" % (a.name, len(entry["assetAllRes"])))
    log("  hashString = %s" % hash_string)
    log("  resname    = %s" % entry["resname"])
    log("  fileHash   = %s" % file_hash)
    log("  size       = %d" % size)
    log("  resVison   = %s" % sc["resVison"])

    if a.dry:
        log("dry run：未写文件")
        return

    if dup:
        lists[dup[0]][dup[1]] = entry
        log("替换现役条目 [%s] #%d" % (dup[0], dup[1]))
    else:
        lists["Add"].append(entry)
        log("追加到 [Add]（现 %d 条）" % len(lists["Add"]))

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    env = UnityPy.load(SHELL)
    target = None
    for o in env.objects:
        if o.type.name == "MonoBehaviour":
            try:
                if o.read().m_Name == "ResData":
                    target = o
                    break
            except Exception:
                continue
    if target is None:
        raise SystemExit("shell 里没有 ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out_p = work_file(a.out_bundle)
    out_p.write_bytes(env.file.save(packer="lz4"))
    log("-> %s" % out_p)
    if a.out_raw:
        p = work_file(a.out_raw)
        p.write_bytes(new_raw)
        log("new raw -> %s" % p)


if __name__ == "__main__":
    main()
