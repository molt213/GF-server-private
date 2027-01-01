"""恢复/重算音频清单行并生成确定性 .dat（可重复幂等）。

背景（2026-12-17 回归）：190301 清单的 bytes 列表只剩 11 条且全部
fileInABC=2 —— 客户端只把 fileInABC==0 的行放进下载队列，曾导致 986 条音频
（角色语音/音效/活动 BGM 的 acb 与 usm）没有任何清单条目，全新安装/
真机客户端不会下载任何音频，表现就是没声音。2026-12-31 补回 capture0.usm
后为 987 条。

本工具做的事：
  1. 以 tools/audio_seed_rows.json（当前 987 行；版本表按版本核对 986/989/987）的
     fileName/resname/fileHash/sizeOriginal/官方 fileHashs 尾部为准，恢复逐行结构；
  2. 用 server/audio_dat.py 的确定性配方，从 server/data/cdn/android3060
     的裸音频文件重新生成 <resname>.dat（190307 起两个 ZIP_STORED 条目
     都是真实音频，旧零占位配方会被覆盖）；
  3. 回写清单（仅旧于目标的未知版本）：bytes 列表 = 987 行，fileInABC=0，
     fileHash 保持裸内容摘要，fileHashs = [新 .dat 自身摘要] + 官方值，
     sizeCompress = 新 .dat 字节数，resVison 升到 190333。版本表内的
     190307/190324/190325/190326/190332/190333 只读逐项核对，不改写外置清单；
  4. 生成 server/audio_index.py（987 条 resname -> 元数据），供设备服务端
     判断 .dat 是否过期/校验。

幂等性：重复运行不改变 .dat 字节、不改变清单（resVison 已达标时不再升）；
版本表核对时用「当前清单 + 同版本种子」比对，任何一行的 fileName/resname/
fileHash/sizeOriginal 漂移都会报错而不是静默覆盖。

用法：
  python -X utf8 -I tools/regen_audio_dat.py --all
  python -X utf8 -I tools/regen_audio_dat.py --all --dry-run
  python -X utf8 -I tools/regen_audio_dat.py --bootstrap-seed <旧清单>  # 仅首次导种子
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
TOOLS = BASE
SERVER = ROOT / "server"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(SERVER))

import audio_dat as AD  # noqa: E402
import dump_manifest as dm  # noqa: E402
import trim_manifest as TM  # noqa: E402

CDN = SERVER / "data" / "cdn"
LIVE = CDN / "ResConfigLocal"
SEED_DIR = CDN / "android3060"
SEED_ROWS = TOOLS / "audio_seed_rows.json"
AUDIO_INDEX = SERVER / "audio_index.py"
PRE_BACKUP = CDN / "ResConfigLocal.pre_audio302.bak"

TARGET_VISON = "190333"
EXPECTED_ROWS = {
    "190307": 986,
    "190324": 986,
    "190325": 989,
    "190326": 989,
    "190332": 987,
    TARGET_VISON: 987,
}


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 种子
def load_seed():
    with SEED_ROWS.open("r", encoding="utf-8") as f:
        rows = json.load(f)
    if not isinstance(rows, list):
        raise SystemExit("audio_seed_rows.json 不是数组")
    seen_fn, seen_res = set(), set()
    for r in rows:
        for key in ("fileName", "resname", "fileHash", "sizeOriginal",
                    "fileHashsOfficial"):
            if key not in r:
                raise SystemExit("种子行缺少 %s：%r" % (key, r.get("fileName")))
        if r["fileName"] in seen_fn:
            raise SystemExit("种子 fileName 重复：%s" % r["fileName"])
        if r["resname"] in seen_res:
            raise SystemExit("种子 resname 重复：%s" % r["resname"])
        seen_fn.add(r["fileName"])
        seen_res.add(r["resname"])
    return rows


def bootstrap_seed(manifest_path):
    """一次性从旧清单导出种子（fileName/resname/fileHash/sizeOriginal/
    官方 fileHashs 尾部）。导出后仓库就只依赖 tools/audio_seed_rows.json。"""
    raw = dm.load_resdata(str(manifest_path))
    _h, sc, lists, _e, _t = TM.parse(raw)
    rows = lists["bytes"]
    if not rows:
        raise SystemExit("源清单没有 bytes 行")
    out = []
    for r in rows:
        if r["fileInABC"] != 0:
            raise SystemExit("源清单行 fileInABC!=0，不能当音频种子：%s"
                             % r["fileName"])
        out.append({
            "fileName": r["fileName"],
            "resname": r["resname"],
            "fileHash": r["fileHash"],
            "sizeOriginal": r["sizeOriginal"],
            "fileHashsOfficial": list(r["fileHashs"][1:]),
        })
    # 版本表内按清单顺序逐项核对（190325 在原 986 行之后追加三行）；
    # 190307 及未知旧版本维持原排序导出。
    version = sc["resVison"]
    if version in EXPECTED_ROWS and version != "190307":
        if len(out) != EXPECTED_ROWS[version]:
            raise SystemExit("版本 %s 的种子行数异常：%d" % (version, len(out)))
    else:
        out.sort(key=lambda r: r["fileName"])
    text = json.dumps(out, ensure_ascii=True, indent=1, sort_keys=True) + "\n"
    SEED_ROWS.write_text(text, encoding="utf-8", newline="\n")
    log("bootstrap: %d 行 -> %s (%d B)" % (len(out), SEED_ROWS, len(text)))


# ---------------------------------------------------------------- 服务端索引
def write_audio_index(rows_meta):
    """生成 server/audio_index.py：resname -> (fileName, sizeOriginal,
    fileHash, datSha1, datSize)，供设备服务端判断 .dat 是否过期。"""
    lines = [
        '"""音频 .dat 索引（由 tools/regen_audio_dat.py 自动生成，勿手改）。',
        "",
        "键 = <resname>，值 = (fileName, sizeOriginal, fileHash, dat_sha1, dat_size)。",
        "fileHash 是裸音频内容摘要（清单 fileHash），dat_sha1 是 .dat 文件自身",
        "摘要（清单 fileHashs[0]），dat_size 是 .dat 字节数（清单 sizeCompress）。",
        '"""',
        "",
        "AUDIO_ROWS = {",
    ]
    for resname in sorted(rows_meta):
        fn, size_orig, fh, dat_sha, dat_size = rows_meta[resname]
        lines.append("    %r: (%r, %d, %r, %r, %d),"
                     % (resname, fn, size_orig, fh, dat_sha, dat_size))
    lines.append("}")
    lines.append("")
    lines.append("")
    lines.append("def lookup(name):")
    lines.append('    """按 resname 取元数据；未知返回 None。"""')
    lines.append("    return AUDIO_ROWS.get(name)")
    lines.append("")
    text = "\n".join(lines)
    AUDIO_INDEX.write_text(text, encoding="utf-8", newline="\n")
    log("audio_index: %d 条 -> %s (%d B)"
        % (len(rows_meta), AUDIO_INDEX, len(text.encode("utf-8"))))


# ---------------------------------------------------------------- .dat
def live_manifest_rows():
    """读取当前清单 bytes 行（按 resname 索引），供复用校验比对。"""
    raw = dm.load_resdata(str(LIVE))
    _h, _sc, lists, _enc, _tail = TM.parse(raw)
    return {r["resname"]: r for r in lists["bytes"]}


def build_dat_rows(seed_rows, dry_run, expected=None):
    """对每个种子行，确保 android3060 下有确定性的 .dat。

    已存在且通过种子/清单/裸文件/自身 size+sha1 全量比对的 .dat 复用，
    其余重新生成；返回 {resname: (fileName, sizeOriginal, fileHash, dat_sha1, dat_size)}。
    """
    meta = {}
    regenerated = 0
    kept = 0
    manifest_rows = {} if dry_run else live_manifest_rows()
    for r in seed_rows:
        resname = r["resname"]
        fn = r["fileName"]
        size_orig = int(r["sizeOriginal"])
        official = list(r["fileHashsOfficial"])
        dat_name = resname + ".dat"
        dat_path = SEED_DIR / dat_name
        bare_path = SEED_DIR / resname
        row = manifest_rows.get(resname)
        reused = None
        if (not dry_run and row is not None
                and dat_path.is_file() and bare_path.is_file()):
            hashes = row.get("fileHashs") or []
            dat_sha = hashes[0] if hashes else None
            dat_size = int(row.get("sizeCompress", -1))
            whitelist = ([dat_sha] + [h for h in official if h != dat_sha]
                         if dat_sha else None)
            if (row.get("fileName") == fn
                    and int(row.get("sizeOriginal", -1)) == size_orig
                    and row.get("fileHash") == r["fileHash"]
                    and row.get("fileInABC") == 0
                    and whitelist == hashes
                    and dat_path.stat().st_size == dat_size
                    and bare_path.stat().st_size == size_orig
                    and AD.sha1_dashed_file(str(bare_path)) == r["fileHash"]
                    and AD.sha1_dashed_file(str(dat_path)) == dat_sha):
                reused = (dat_size, dat_sha)
        if reused is not None:
            dat_size, dat_sha = reused
            kept += 1
        elif not dry_run:
            # 裸文件校验交给 audio_dat.generate（尺寸）与下方摘要校验。
            dat_size, dat_sha = AD.generate(
                str(SEED_DIR), resname, fn, size_orig, str(SEED_DIR), dat_name,
                expected=expected[resname] if expected is not None else None)
            regenerated += 1
        else:
            if not dat_path.is_file():
                log("DRY 缺 .dat: %s" % dat_name)
                continue
            dat_size = dat_path.stat().st_size
            dat_sha = AD.sha1_dashed_file(str(dat_path))
            kept += 1
        meta[resname] = (fn, size_orig, r["fileHash"], dat_sha, dat_size)
    if dry_run:
        log("dry-run: 复用现有 .dat %d 个" % kept)
    else:
        log("复用已校验 .dat %d 个，重新生成 .dat %d 个" % (kept, regenerated))
    return meta


# ---------------------------------------------------------------- 清单
def get_resdata_object(bundle):
    import UnityPy
    env = UnityPy.load(str(bundle))
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                return env, o
        except Exception:            # noqa: BLE001
            continue
    if len(monos) == 1:
        return env, monos[0]
    raise SystemExit("shell 里定位不到 ResData MonoBehaviour")


def build_rows(seed_rows, meta):
    rows = []
    for r in seed_rows:
        resname = r["resname"]
        fn, size_orig, fh, dat_sha, dat_size = meta[resname]
        official = list(r["fileHashsOfficial"])
        whitelist = [dat_sha] + [h for h in official if h != dat_sha]
        rows.append({
            "fileName": fn,
            "resname": resname,
            "fileInABC": 0,
            "fileHash": fh,
            "fileHashs": whitelist,
            "sizeOriginal": size_orig,
            "sizeCompress": dat_size,
        })
    return rows


def emit_manifest(rows, dry_run):
    raw = dm.load_resdata(str(LIVE))
    head, sc, lists, enc, tail_off = TM.parse(raw)
    tail = raw[tail_off:]

    base_len, add_len = len(lists["Base"]), len(lists["Add"])
    if (base_len, add_len) != (3175, 3146):
        log("警告：Base/Add = %d/%d（期望 3175/3146）" % (base_len, add_len))

    new_lists = dict(lists)
    new_lists["bytes"] = rows

    old_v = int(sc["resVison"])
    if old_v > int(TARGET_VISON):
        raise SystemExit("在服 resVison=%d 已高于目标 %s，需人工确认"
                         % (old_v, TARGET_VISON))
    if old_v < int(TARGET_VISON):
        sc = dict(sc)
        sc["resVison"] = TARGET_VISON
        log("resVison: %d -> %s" % (old_v, TARGET_VISON))
    else:
        log("resVison 已是 %s" % sc["resVison"])

    new_raw = TM.serialize(head, sc, new_lists, enc) + tail
    _h2, sc2, l2, _e2, t2 = TM.parse(new_raw)
    if sc2["resVison"] != sc["resVison"]:
        raise SystemExit("resVison 回读不一致")
    if len(l2["bytes"]) != len(rows):
        raise SystemExit("bytes 行数回读不一致")
    if any(it["fileInABC"] != 0 for it in l2["bytes"]):
        raise SystemExit("回读存在 fileInABC!=0")
    if t2 != len(new_raw) - len(tail):
        raise SystemExit("重新序列化后尾部尺寸不一致")
    if (len(sc2["resUrl"]), sc2["resHttpsUrl"]) != (len(sc["resUrl"]),
                                                    sc["resHttpsUrl"]):
        raise SystemExit("resUrl/resHttpsUrl 被破坏")
    expect = {r["fileName"]: r for r in rows}
    for it in l2["bytes"]:
        e = expect[it["fileName"]]
        if (it["resname"], it["fileHash"], it["sizeOriginal"],
                it["fileHashs"], it["sizeCompress"]) != (
                e["resname"], e["fileHash"], e["sizeOriginal"],
                e["fileHashs"], e["sizeCompress"]):
            raise SystemExit("回读行内容与预期不一致：%s" % it["fileName"])
    by_name = {it["assetBundleName"]: it for lst in ("Base", "Add")
               for it in l2[lst]}
    for lst in ("Base", "Add"):
        if len(l2[lst]) != len(lists[lst]):
            raise SystemExit("%s 条目数变化" % lst)
    if set(by_name) != {it["assetBundleName"] for lst in ("Base", "Add")
                        for it in lists[lst]}:
        raise SystemExit("Base/Add assetBundleName 集合变化")

    log("resdata: %d -> %d bytes（+%d），Base=%d Add=%d bytes=%d"
        % (len(raw), len(new_raw), len(new_raw) - len(raw), base_len, add_len,
           len(l2["bytes"])))

    if dry_run:
        log("dry-run: 不写清单")
        return

    if not PRE_BACKUP.is_file():
        PRE_BACKUP.write_bytes(LIVE.read_bytes())
        log("已备份 -> %s" % PRE_BACKUP.name)

    env, target = get_resdata_object(LIVE)
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    # 真机把清单当内存流加载：flags 必须是不带 0x80（blocksInfo 在头）。
    import struct
    from resconfig_reflow import parse_header, reflow
    if parse_header(out[:4096])["flags"] & 0x80:
        tmp = str(LIVE) + ".reflow"
        Path(tmp).write_bytes(out)
        reflow(tmp, str(LIVE))
        os.remove(tmp)
    else:
        LIVE.write_bytes(out)
    log("写出: %s (%d B)" % (LIVE.name, LIVE.stat().st_size))

    raw3 = dm.load_resdata(str(LIVE))
    _h3, _sc3, l3, _e3, _t3 = TM.parse(raw3)
    if raw3 != new_raw:
        raise SystemExit("回读清单 raw 与预期不一致")
    if len(l3["bytes"]) != len(rows):
        raise SystemExit("落盘后 bytes 行数不一致")
    log("回读自检通过：bytes=%d resVison=%s"
        % (len(l3["bytes"]), _sc3["resVison"]))


def check_baseline(seed_rows):
    """版本表内版本只读逐项核对；未知旧版本仍走 190333 重建流程。

    在生成任何文件前锁定清单与种子，任何行漂移都退出而不覆盖。
    """
    _, sc, lists, _, _ = TM.parse(dm.load_resdata(str(LIVE)))
    version = sc["resVison"]
    if version not in EXPECTED_ROWS:
        if int(version) > int(TARGET_VISON):
            raise SystemExit("在服 resVison=%s 已高于目标 %s，需人工确认"
                             % (version, TARGET_VISON))
        count = EXPECTED_ROWS[TARGET_VISON]
        if len(seed_rows) != count:
            raise SystemExit("版本 %s 与种子行数 %d 不匹配（重建需 %d 行）"
                             % (version, len(seed_rows), count))
        return None
    count = EXPECTED_ROWS[version]
    if len(seed_rows) != count:
        raise SystemExit("版本 %s 与种子行数 %d 不匹配（期望 %d）"
                         % (version, len(seed_rows), count))
    rows = lists["bytes"]
    if len(rows) != count:
        raise SystemExit("版本 %s 的清单行数 %d != %d" % (version, len(rows), count))
    expected = {}
    for seed, row in zip(seed_rows, rows):
        if (row["fileInABC"] != 0 or not row["fileHashs"]
                or any(row[k] != seed[k] for k in ("fileName", "resname", "sizeOriginal", "fileHash"))):
            raise SystemExit("清单音频行与种子不一致：%s" % seed["fileName"])
        digest = row["fileHashs"][0]
        if row["fileHashs"][1:] != [h for h in seed["fileHashsOfficial"] if h != digest]:
            raise SystemExit("清单音频摘要尾部与种子不一致：%s" % seed["fileName"])
        expected[row["resname"]] = (row["sizeCompress"], digest)
    return expected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true",
                    help="重生成全部 .dat、回写清单、生成索引")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--bootstrap-seed", default="",
                    help="仅首次：从指定旧清单导出 tools/audio_seed_rows.json")
    a = ap.parse_args()

    if a.bootstrap_seed:
        bootstrap_seed(a.bootstrap_seed)
        return 0
    if not a.all:
        ap.print_help()
        return 2

    seed_rows = load_seed()
    log("种子: %d 行（%s）" % (len(seed_rows), SEED_ROWS.name))
    expected = check_baseline(seed_rows)
    if not SEED_DIR.is_dir():
        raise SystemExit("缺少音频目录：%s" % SEED_DIR)

    meta = build_dat_rows(seed_rows, a.dry_run, expected)
    if len(meta) != len(seed_rows):
        raise SystemExit("可生成元数据的行数 %d != %d"
                         % (len(meta), len(seed_rows)))
    # 回读每个 .dat 的摘要/尺寸，确认与 meta 一致（生成端自证）。
    if not a.dry_run:
        bad = []
        for resname, (fn, size_orig, fh, dat_sha, dat_size) in meta.items():
            p = SEED_DIR / (resname + ".dat")
            if p.stat().st_size != dat_size:
                bad.append((fn, "size"))
            elif AD.sha1_dashed_file(str(p)) != dat_sha:
                bad.append((fn, "sha1"))
        if bad:
            raise SystemExit("生成后校验失败：%s" % bad[:5])

    rows = build_rows(seed_rows, meta)
    if expected is None:
        emit_manifest(rows, a.dry_run)
    else:
        for row in rows:
            if (row["sizeCompress"], row["fileHashs"][0]) != expected[row["resname"]]:
                raise SystemExit(".dat 与外置清单不一致：%s" % row["fileName"])
        log("外置清单逐项一致，保留原版本和字节")
    if not a.dry_run:
        write_audio_index(meta)
    log("完成：%d 行音频清单 + .dat + 索引" % len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
