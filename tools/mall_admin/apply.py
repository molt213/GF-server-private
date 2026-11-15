#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""商城裁剪 / 上架工具（数据驱动，不改 handlers.py）。

做的事：
  1. 读 server/data/stc/mall_info.json（4639 行）与同目录 index.json；
  2. 按 handlers.py 的运行时规则（跳过 type=9、_gem_convert 搬到 3001）
     计算每条商品真正落在哪个页签；
  3. 按 selection.json 或默认规则（每页 id 升序前 N 条，N 默认 120）
     裁剪出 mall_info_showcase.json；
  4. 从客户端 5137.json 给军需(2000)/特供(6003)各补 30 条 1 钻商品
     （type=8、gemprice=1、original_price=原 gem_pay、prize_id 取 5137）；
  5. --apply 时备份 host 与设备原文件，覆盖 host 并 adb push 到设备，
     双端 sha256 核对。

安全边界：
  * 不修改 server/handlers.py、android_keys.json、ResConfigLocal；
  * 不发任何网络请求；只调用本机 adb 与设备本地文件；
  * 默认 dry-run（只写 mall_info_showcase.json），--apply 才覆盖。

用法：
    python tools/mall_admin/apply.py --dry
    python tools/mall_admin/apply.py --apply
    python tools/mall_admin/apply.py --dry --selection other.json
"""
import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_ROOT = HERE.parents[1]                    # .../gfserver
GF_ROOT = SERVER_ROOT.parent                     # .../gf
EVIDENCE = GF_ROOT / ".tmp" / "shop12"
BACKUP_DIR = EVIDENCE / "backups"
BACKUP_LOG = EVIDENCE / "backups.log"

MALL_INFO = SERVER_ROOT / "server" / "data" / "stc" / "mall_info.json"
T5137 = GF_ROOT / "gfport" / "port" / "out" / "stc" / "tables2" / "5137.json"
INDEX = HERE / "index.json"
SELECTION = HERE / "selection.json"
OUT = HERE / "mall_info_showcase.json"

# round13：占用检查的原表备份 + 30 条补给行的固定种子 + apply 前 host 备份。
ROUND13 = GF_ROOT / ".tmp" / "round13"
ORIG_BACKUP = ROUND13 / "mall_info.json.host_orig4639.bak"
SUPPLY_SEED = ROUND13 / "mall_supply30_r13.json"
HOST_BACKUP = ROUND13 / "mall_info.json.pre_official_apply.bak"
DEVICE_BACKUP = ROUND13 / "mall_info.json.pre_official_apply.device.json"

ADB = Path(r"D:\claude\通用目录\.tools\platform-tools\adb.exe")
SERIAL = "127.0.0.1:16384"
DEVICE_PATH = ("/sdcard/Android/data/com.gfserver.phone.debug/files/"
               "gfserver/data/stc/mall_info.json")

DEFAULT_LIMIT = 120
POINTMALL_PAGES = ("2000", "6003")   # 军需 / 特供

# ---- official 模式（round13 重规划）----
# 军需 2000：5137 type=4 的钻石充值档位（60/300/680/1680/3280/6480）。
# 特供 2002：type=5 的月卡 monthlycard1/2/3，原价统一按 300。
# 补给 6003：沿用上一轮已核实的 30 条（种子文件，prize 不再重算）。
OFFICIAL_SYNTH_LO = 98000
OFFICIAL_SYNTH_HI = 98099          # 本工具生成/上一轮错误行所在段，重跑时整段先剔除
OFFICIAL_DIAMOND_TIERS = (
    (98001, 60), (98002, 300), (98003, 680),
    (98004, 1680), (98005, 3280), (98006, 6480),
)
OFFICIAL_MONTHCARDS = (98007, 98008, 98009)   # monthlycard1/2/3
OFFICIAL_MONTHCARD_PRICE = 300
OFFICIAL_ROW_MIN = 600
OFFICIAL_ROW_MAX = 700

# 与 mall_info 现有 35 列完全同序，避免客户端 schema 不一致。
MALL_FIELDS = [
    "id", "type", "sort", "item_ids", "gem", "mp", "ammo", "mre", "part",
    "bp_pay", "skin", "gift", "gemprice", "original_price", "pointprice",
    "if_cheap", "quota", "giftbag_name", "event_code", "icon",
    "daily_quota", "tips", "discount", "sale_starttime", "sale_endtime",
    "label", "prize_id", "pay_type", "itemprice", "on_sale_days",
    "price_up", "classification_id", "description", "special_daily_quota",
    "increasing_price",
]

# tools/_e4_add_mall_skin_gifts.py 的 TEMPLATE（逐字段照抄），
# 只覆盖 id / gift / giftbag_name / classification_id / gemprice /
# original_price / prize_id / quota / event_code。
TEMPLATE = {
    "type": "8", "sort": "0", "item_ids": "", "gem": "0",
    "mp": "0", "ammo": "0", "mre": "0", "part": "0", "bp_pay": "0",
    "skin": "0", "gemprice": "1", "original_price": "0",
    "pointprice": "0", "if_cheap": "0", "quota": "2001",
    "giftbag_name": "",
    "event_code": "dailyGiftbag", "icon": "", "daily_quota": "0",
    "tips": "", "discount": "1.00", "sale_starttime": "0",
    "sale_endtime": "0", "label": "0", "prize_id": "0", "pay_type": "0",
    "itemprice": "0", "on_sale_days": "0", "price_up": "0",
    "classification_id": "", "description": "",
    "special_daily_quota": "0", "increasing_price": "",
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def id_key(s):
    try:
        return (0, int(s))
    except (TypeError, ValueError):
        return (1, str(s))


def backup_once(path, tag, dest=None):
    p = Path(path)
    if not p.exists():
        return None
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    before = sha256_file(p)
    if dest is None:
        ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        dest = BACKUP_DIR / ("%s.%s.bak" % (p.name, ts))
    else:
        dest = Path(dest)
    shutil.copy2(p, dest)
    rec = {
        "time": _dt.datetime.now().isoformat(timespec="seconds"),
        "tag": tag,
        "source": str(p),
        "backup": str(dest),
        "sha256_before": before,
        "bytes_before": p.stat().st_size,
    }
    with open(BACKUP_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


# ---------------------------------------------------------------- 运行时口径

def load_ab_policy():
    p = SERVER_ROOT / "server" / "data" / "_mall_ab.json"
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as exc:
        if p.exists():
            print("!! _mall_ab.json 读取失败，按 default=gem：%s" % exc)
        return {}


def effective_page(row, keep_token, ab_policy):
    """逐字复刻 handlers.py:5449-5494 的分页/价格效果（只读副本）。

    返回 (page, gemprice_effective, converted)
    """
    raw_cls = str(row.get("classification_id") or "")
    raw_price = str(row.get("gemprice") or "0")
    if keep_token:
        return raw_cls, raw_price, False
    policy = ab_policy.get(raw_cls, ab_policy.get("default", "gem"))
    if policy == "keep":
        return raw_cls, raw_price, False
    if str(row.get("pay_type")) != "1":
        return raw_cls, raw_price, False
    ip = str(row.get("itemprice") or "")
    if "-" not in ip:
        return raw_cls, raw_price, False
    try:
        cnt = int(ip.rsplit("-", 1)[1])
    except ValueError:
        return raw_cls, raw_price, False
    price = str(max(cnt, 1))
    if policy == "both":
        return raw_cls, price, True
    return "3001", price, True


# ---------------------------------------------------------------- 60 条 1 钻

def load_pointmall_candidates():
    d = load_json(T5137)
    cols = d.get("columns") or []
    col = {name: i for i, name in enumerate(cols)}
    need = ("id", "type", "gem_pay", "prize_id", "classification_id")
    missing = [k for k in need if k not in col]
    if missing:
        raise SystemExit("5137 缺列：%r" % missing)
    out = {"2000": [], "6003": []}
    for row in d.get("rows", []):
        cls = str(row[col["classification_id"]])
        typ = str(row[col["type"]])
        prize = str(row[col["prize_id"]] or "0")
        if cls not in out or typ != "21" or prize == "0":
            continue
        out[cls].append({
            "id": str(row[col["id"]]),
            "type": typ,
            "gem_pay": int(row[col["gem_pay"]] or 0),
            "prize_id": prize,
            "classification_id": cls,
        })
    return out


def pick_pointmall(candidates, wanted_ids, count, dedupe=True):
    """按 gem_pay 升序选 30 条；默认同 prize_id 只保留最便宜的一条。

    wanted_ids 非 None 时（selection.json 里有该页），按用户勾选的 5137 id
    选取，仍按 gem_pay 升序、截到 count 条。
    """
    if wanted_ids is not None:
        want = {str(x) for x in wanted_ids}
        rows = [r for r in candidates if r["id"] in want]
        missing = want - {r["id"] for r in rows}
        rows.sort(key=lambda r: (r["gem_pay"], id_key(r["id"])))
        return rows[:count], missing

    rows = sorted(candidates, key=lambda r: (r["gem_pay"], id_key(r["id"])))
    if not dedupe:
        return rows[:count], set()
    picked = []
    seen = set()
    for r in rows:
        if r["prize_id"] in seen:
            continue
        seen.add(r["prize_id"])
        picked.append(r)
        if len(picked) >= count:
            break
    return picked, set()


def make_pointmall_row(src, new_id, cls):
    """生成一行 35 字段齐全的 mall_info 行。

    giftbag_name 采用全表 4639 行唯一的 13 字符格式 mall-100<5位id>
    （如 113 -> mall-10000113、99101 -> mall-10099101）。ask 里写的
    “mall-1000<新id>” 按字面会得到 14 字符键，与现有全表格式不一致；
    这里以保证客户端 schema 同构为先，详见 issues。
    """
    vals = dict(TEMPLATE)
    vals.update({
        "id": str(new_id),
        "type": "8",
        "gemprice": "1",
        "original_price": str(src["gem_pay"]),
        "pay_type": "0",
        "itemprice": "0",
        "prize_id": str(src["prize_id"]),
        "quota": "2001",
        "event_code": "dailyGiftbag",
        "giftbag_name": "mall-100%s" % new_id,
        "classification_id": str(cls),
        "gift": "",
    })
    row = OrderedDict()
    for k in MALL_FIELDS:
        row[k] = str(vals.get(k, ""))
    return row


# ---------------------------------------------------------------- official

def int_id(value):
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def original_ids():
    """原表（4639 行）里已占用的 id，用于 official 模式的冲突检查。"""
    if not ORIG_BACKUP.exists():
        raise SystemExit("!! 缺原表备份 %s，无法做占用检查" % ORIG_BACKUP)
    orig = load_json(ORIG_BACKUP)
    return {str(r.get("id")) for r in orig}


def load_supply_seed():
    """30 条补给行：逐字段照抄上一轮已核实可发放的行（种子文件）。"""
    if not SUPPLY_SEED.exists():
        raise SystemExit("!! 缺补给种子 %s" % SUPPLY_SEED)
    raw = load_json(SUPPLY_SEED)
    if len(raw) != 30:
        raise SystemExit("!! 补给种子应有 30 条，实际 %d" % len(raw))
    rows = []
    for r in raw:
        row = OrderedDict()
        for k in MALL_FIELDS:
            if k not in r:
                raise SystemExit("!! 补给种子行 %r 缺列 %s" % (r.get("id"), k))
            row[k] = str(r[k])
        rows.append(row)
    rows.sort(key=lambda r: id_key(r["id"]))
    got = [int_id(r["id"]) for r in rows]
    if got != list(range(98031, 98061)):
        raise SystemExit("!! 补给种子 id 不是 98031-98060：%r" % got)
    if any(r["classification_id"] != "6003" for r in rows):
        raise SystemExit("!! 补给种子存在非 6003 行")
    if any(int_id(r["prize_id"]) in (None, 0) for r in rows):
        raise SystemExit("!! 补给种子存在 prize_id=0 的行")
    return rows


def make_official_row(new_id, cls, original_price, gem):
    """官方口径新行：type=8 / pay_type=0 / itemprice=0 / quota=2001 /
    event_code=0（无限购）/ gemprice=1；军需行 gem 列 = 钻石数。"""
    vals = dict(TEMPLATE)
    vals.update({
        "id": str(new_id),
        "type": "8",
        "gem": str(gem),
        "gemprice": "1",
        "original_price": str(original_price),
        "quota": "2001",
        # 客户端 labels[giftbag_name] 的 key 格式是 "mall-1" + 7 位零填充 id
        # （id=1 -> mall-10000001），即 13 字符的 mall-10098001。
        "giftbag_name": "mall-1%07d" % new_id,
        "event_code": "0",
        "pay_type": "0",
        "itemprice": "0",
        "prize_id": "0",
        "classification_id": str(cls),
        "gift": "",
    })
    row = OrderedDict()
    for k in MALL_FIELDS:
        row[k] = str(vals.get(k, ""))
    return row


def build_official_rows(existing_ids):
    """返回 (新增行, 报告行)。顺序固定：军需 6 -> 月卡 3 -> 补给 30。"""
    orig = original_ids()
    new_rows = []
    report = []

    def add(new_id, cls, price, gem):
        sid = str(new_id)
        if sid in orig:
            raise SystemExit("!! id %s 在原表 4639 行里已被占用" % sid)
        if sid in existing_ids:
            raise SystemExit("!! id %s 与当前输入行冲突" % sid)
        row = make_official_row(new_id, cls, price, gem)
        new_rows.append(row)
        existing_ids.add(sid)
        report.append({
            "page": cls,
            "new_id": sid,
            "src": "official-5137" if cls == "2000" else "official-monthlycard",
            "prize_id": "0",
            "gem_pay": str(price),
            "gem": str(gem),
            "gemprice": "1",
            "giftbag_name": row["giftbag_name"],
        })

    for new_id, gem in OFFICIAL_DIAMOND_TIERS:
        add(new_id, "2000", gem, gem)
    for new_id in OFFICIAL_MONTHCARDS:
        add(new_id, "2002", OFFICIAL_MONTHCARD_PRICE, 0)
    for row in load_supply_seed():
        sid = str(row["id"])
        if sid in orig:
            raise SystemExit("!! id %s 在原表 4639 行里已被占用" % sid)
        if sid in existing_ids:
            raise SystemExit("!! id %s 与当前输入行冲突" % sid)
        existing_ids.add(sid)
        new_rows.append(row)
        report.append({
            "page": row["classification_id"],
            "new_id": sid,
            "src": "seed-round12",
            "prize_id": row["prize_id"],
            "gem_pay": row["original_price"],
            "gem": row["gem"],
            "gemprice": row["gemprice"],
            "giftbag_name": row["giftbag_name"],
        })
    return new_rows, report


def print_official_rows(rows):
    print("\n== official 行完整字段（35 列，逐条）==")
    for row in rows:
        print("-- id=%s" % row["id"])
        for k in MALL_FIELDS:
            print("   %-20s = %r" % (k, row[k]))


# ---------------------------------------------------------------- 裁剪

def crop(mall, index, sel, args):
    official = getattr(args, "mode", "legacy") == "official"
    keep_token = (SERVER_ROOT / "server" / "data" / "_mall_keep_token").exists()
    ab_policy = load_ab_policy()
    if keep_token:
        print("!! 检测到 data/_mall_keep_token：_gem_convert 被关闭，"
              "1001-1008 会留在原页签（与 index.json 的 3001 口径不同）")

    sel_pages = (sel or {}).get("pages") or {}
    limits_raw = (sel or {}).get("limits") or {}
    limits = {}
    for k, v in limits_raw.items():
        try:
            limits[str(k)] = max(0, int(v))
        except (TypeError, ValueError):
            print("!! selection.limits[%r]=%r 不是整数，忽略" % (k, v))

    pages_meta = {str(p["id"]): p for p in index.get("pages", [])}
    page_order = [str(p["id"]) for p in index.get("pages", [])]

    dropped_synth = []
    if official:
        # official 模式：先把 98000-98099 整段（上一轮错误的 60 条 + 本工具
        # 生成的 9 条）全部剔除，再用固定规则重建 —— 这是可重复执行的关键。
        rows = []
        for r in mall:
            iid = int_id(r.get("id"))
            if iid is not None and OFFICIAL_SYNTH_LO <= iid <= OFFICIAL_SYNTH_HI:
                dropped_synth.append(str(r.get("id")))
                continue
            rows.append(r)
        type9 = 0
        kept_rows_9 = [r for r in rows if str(r.get("type")) == "9"]
        if kept_rows_9:
            print("!! 输入里存在 %d 条 type=9，official 模式直接剔除（客户端 CreateGood NRE）"
                  % len(kept_rows_9))
            type9 = len(kept_rows_9)
            rows = [r for r in rows if str(r.get("type")) != "9"]
    else:
        rows = [r for r in mall if str(r.get("type")) != "9"]
        type9 = len(mall) - len(rows)
    by_page = {}
    original_page = {}
    for r in rows:
        page, _, _ = effective_page(r, keep_token, ab_policy)
        original_page[str(r.get("id"))] = page
        by_page.setdefault(page, []).append(r)
    for page in by_page:
        if page not in page_order:
            page_order.append(page)

    def cap_for(page):
        base = limits.get(page, limits.get("default", args.default_limit))
        if args.max_per_page and args.max_per_page > 0:
            return min(base, args.max_per_page)
        return base

    kept = []
    report = []
    warnings = []

    def add_page(page, chosen, mode, before):
        kept.extend(chosen)
        report.append({
            "page": page,
            "name": pages_meta.get(page, {}).get("name", ""),
            "cn": pages_meta.get(page, {}).get("cn", ""),
            "before": before,
            "kept": len(chosen),
            "limit": cap_for(page),
            "mode": mode,
            "dropped": before - len(chosen),
        })

    for page in page_order:
        page_rows = by_page.get(page, [])
        before = len(page_rows)
        if page in POINTMALL_PAGES:
            # 2000/6003 的 mall_info 行当前为 0；selection 里这两个页的 id
            # 属于 5137，不能拿来裁 mall_info 行。若有存量行，按默认规则裁。
            if page_rows:
                chosen = sorted(page_rows, key=lambda r: id_key(r.get("id")))[:cap_for(page)]
                add_page(page, chosen, "默认(点券页存量)", before)
            continue
        if page in sel_pages:
            wanted = [str(x) for x in (sel_pages.get(page) or [])]
            by_id = {str(r.get("id")): r for r in page_rows}
            chosen = []
            seen = set()
            for mid in wanted:
                if mid in seen:
                    continue
                seen.add(mid)
                r = by_id.get(mid)
                if r is None:
                    warnings.append("selection 页 %s 的 id %s 不存在或属于别的页，已跳过"
                                    % (page, mid))
                    continue
                chosen.append(r)
            cap = cap_for(page)
            if cap and len(chosen) > cap:
                warnings.append("selection 页 %s 选了 %d 条，超过上限 %d，截断"
                                % (page, len(chosen), cap))
                chosen = chosen[:cap]
            add_page(page, chosen, "selection", before)
        else:
            cap = cap_for(page)
            chosen = sorted(page_rows, key=lambda r: id_key(r.get("id")))[:cap]
            add_page(page, chosen, "默认", before)

    # ---- 军需 / 月卡 / 补给 ----
    existing_ids = {str(r.get("id")) for r in rows}   # official 已剔除 980xx 段
    used_ids = set(existing_ids)
    occupied_980 = sorted(i for i in range(98001, 98061) if str(i) in used_ids)
    occupied_99 = sorted(i for i in range(99001, 99131) if str(i) in used_ids)

    if official:
        if occupied_980:
            raise SystemExit("!! official 模式下 98001-98060 仍被非合成行占用：%r"
                             % occupied_980)
        new_rows, point_report = build_official_rows(used_ids)
    else:
        candidates = load_pointmall_candidates()
        if occupied_980:
            raise SystemExit("!! 98001-98060 已被占用：%r，拒绝生成以免冲突" % occupied_980)
        new_rows = []
        point_report = []
        dedupe = not args.no_dedupe_prize
        for cls, start in (("2000", 98001), ("6003", 98031)):
            wanted = sel_pages.get(cls) if isinstance(sel_pages, dict) else None
            wanted_ids = None if wanted is None else [str(x) for x in wanted]
            picked, missing = pick_pointmall(
                candidates[cls], wanted_ids, args.pointmall_count, dedupe=dedupe)
            if missing:
                warnings.append("selection 页 %s 有 %d 个 5137 id 不匹配：%r"
                                % (cls, len(missing), sorted(missing, key=id_key)[:10]))
            next_id = start
            for src in picked:
                while str(next_id) in used_ids:
                    next_id += 1
                if next_id > start + 29:
                    raise SystemExit("!! %s 的 id 段 %d-%d 用尽"
                                     % (cls, start, start + 29))
                row = make_pointmall_row(src, next_id, cls)
                new_rows.append(row)
                used_ids.add(str(next_id))
                point_report.append({
                    "page": cls,
                    "new_id": str(next_id),
                    "src_5137_id": src["id"],
                    "prize_id": src["prize_id"],
                    "gem_pay": src["gem_pay"],
                    "gemprice": "1",
                    "giftbag_name": row["giftbag_name"],
                })
                next_id += 1
            if len(picked) < args.pointmall_count:
                warnings.append("%s 只选到 %d/%d 条（可用候选 %d，unique prize %d）"
                                % (cls, len(picked), args.pointmall_count,
                                   len(candidates[cls]),
                                   len({r["prize_id"] for r in candidates[cls]})))

    final = kept + new_rows

    # ---- 校验 ----
    ids = [str(r.get("id")) for r in final]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        raise SystemExit("!! 输出存在重复 id：%r" % dup[:10])
    for r in final:
        if set(r.keys()) != set(MALL_FIELDS) or list(r.keys()) != MALL_FIELDS:
            raise SystemExit("!! 行 %s 字段/schema 不一致" % r.get("id"))
        if any(v is None for v in r.values()):
            raise SystemExit("!! 行 %s 有 None 值" % r.get("id"))
    for r in new_rows:
        if not r["giftbag_name"] or not re.fullmatch(r"mall-100\d+", r["giftbag_name"]):
            raise SystemExit("!! 新行 %s giftbag_name 非法：%r"
                             % (r["id"], r["giftbag_name"]))
    if official:
        bad_type9 = [r["id"] for r in final if str(r.get("type")) == "9"]
        if bad_type9:
            raise SystemExit("!! 输出出现 type=9：%r" % bad_type9[:10])
        if not (OFFICIAL_ROW_MIN <= len(final) <= OFFICIAL_ROW_MAX):
            raise SystemExit("!! 总行数 %d 不在 %d-%d"
                             % (len(final), OFFICIAL_ROW_MIN, OFFICIAL_ROW_MAX))
        gem_expect = {str(i): str(g) for i, g in OFFICIAL_DIAMOND_TIERS}
        gem_got = {str(r["id"]): str(r["gem"]) for r in final
                   if str(r["id"]) in gem_expect}
        if gem_got != gem_expect:
            raise SystemExit("!! 军需 gem 列不符：期望 %r 实际 %r"
                             % (gem_expect, gem_got))

    final_counts = Counter()
    for r in final:
        page, _, _ = effective_page(r, keep_token, ab_policy)
        final_counts[page] += 1
    over = {p: c for p, c in final_counts.items()
            if args.max_per_page and args.max_per_page > 0
            and c > args.max_per_page}
    if over:
        raise SystemExit("!! 裁剪后仍有页签超过 %d：%r"
                         % (args.max_per_page, over))

    meta = {
        "mode": getattr(args, "mode", "legacy"),
        "before_rows": len(mall),
        "type9_dropped": type9,
        "before_items": len(rows),
        "after_rows": len(final),
        "kept_mall_info": len(kept),
        "new_pointmall": len(new_rows),
        "dropped_synthetic_980xx": len(dropped_synth),
        "final_runtime_pages": dict(sorted(final_counts.items(),
                                           key=lambda kv: id_key(kv[0]))),
        "final_stored_pages": dict(sorted(
            Counter(str(r.get("classification_id")) for r in final).items(),
            key=lambda kv: id_key(kv[0]))),
        "existing_max_id": max((id_key(r.get("id"))[1] for r in mall
                                if str(r.get("id")).isdigit()), default=0),
        "occupied_98001_98060": occupied_980,
        "occupied_99001_99130": occupied_99,
        "keep_token": keep_token,
        "ab_policy": ab_policy,
        "dedupe_prize": (not args.no_dedupe_prize),
        "orig_backup": str(ORIG_BACKUP),
    }
    return final, report, point_report, warnings, meta


def print_report(report, point_report, warnings, meta):
    print("\n== 裁剪结果（运行时页签口径）==")
    print("%-6s %-32s %8s %8s %8s %8s" %
          ("page", "name", "before", "kept", "limit", "dropped"))
    for r in report:
        label = "%s %s" % (r["page"], r["name"])
        if r["cn"]:
            label += " / " + r["cn"]
        print("%-6s %-32s %8d %8d %8d %8d"
              % (r["page"], label, r["before"], r["kept"], r["limit"], r["dropped"]))
    print("合计保留 mall_info: %d" % meta["kept_mall_info"])

    print("\n== 新增商品 ==")
    print("%-6s %-8s %-22s %-9s %-9s %-6s %-8s %s" %
          ("page", "new_id", "src", "prize_id", "orig_price", "gem", "price",
           "giftbag_name"))
    for r in point_report:
        print("%-6s %-8s %-22s %-9s %-9s %-6s %-8s %s"
              % (r["page"], r["new_id"], r["src"], r["prize_id"],
                 r["gem_pay"], r["gem"], r["gemprice"], r["giftbag_name"]))
    print("新增合计: %d" % len(point_report))

    print("\n== 汇总 ==")
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    if warnings:
        print("\n== 警告 ==")
        for w in warnings:
            print(" - " + w)


# ---------------------------------------------------------------- adb

def adb_exe():
    return str(ADB) if ADB.exists() else "adb"


def run_adb(args, timeout=180):
    cmd = [adb_exe(), "-s", SERIAL] + list(args)
    print("+ " + " ".join(cmd))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError:
        return 127, "", "adb 不存在"
    except subprocess.TimeoutExpired:
        return 124, "", "adb 超时"
    return p.returncode, p.stdout or "", p.stderr or ""


def device_sha256():
    rc, out, err = run_adb(["shell", "sha256sum", DEVICE_PATH])
    m = re.search(r"\b([0-9a-fA-F]{64})\b", out or "")
    if rc == 0 and m:
        return m.group(1).lower(), "sha256sum"
    # 有些设备 sha256sum 不在 PATH，试 toybox
    rc2, out2, _ = run_adb(["shell", "toybox", "sha256sum", DEVICE_PATH])
    m2 = re.search(r"\b([0-9a-fA-F]{64})\b", out2 or "")
    if rc2 == 0 and m2:
        return m2.group(1).lower(), "toybox sha256sum"
    # 最后兜底：pull 回来本地算
    tmp = EVIDENCE / "_device_pull_check.json"
    rc3, out3, err3 = run_adb(["pull", DEVICE_PATH, str(tmp)])
    if rc3 == 0 and tmp.exists():
        h = sha256_file(tmp)
        tmp.unlink(missing_ok=True)
        return h, "pull+local sha256"
    print("!! 设备 sha256 读取失败：%s / %s / %s" % (err, err3, out3))
    return None, "failed"


def ensure_round13_backup(src, dest, tag):
    """把 src 备份到 dest（round13，语义名，无时间戳）；dest 已存在且哈希
    不一致时另存 <dest 前缀>.<sha8>.bak，绝不覆盖真正的“改动前”副本。"""
    dest = Path(dest)
    sha = sha256_file(src)
    size = Path(src).stat().st_size
    if dest.exists():
        if sha256_file(dest) == sha:
            print("备份已存在且与当前文件一致：%s (sha256=%s)" % (dest, sha))
            return dest
        alt = dest.with_name("%s.%s.bak" % (dest.name[:-4] if dest.name.endswith(".bak")
                                            else dest.name, sha[:8]))
        if not alt.exists():
            shutil.copy2(src, alt)
        dest = alt
        print("!! 原备份与当前文件不一致；另存 %s (sha256=%s)" % (dest, sha))
    else:
        ROUND13.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        print("备份 -> %s (sha256=%s, %d bytes)" % (dest, sha, size))
    with open(ROUND13 / "backups_r13.log", "a", encoding="utf-8") as f:
        f.write("mallfix %s %s -> %s sha256=%s bytes=%d\n"
                % (tag, src, dest, sha, size))
    return dest


def do_apply(out_path, out_sha, out_bytes, push=True):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    host_before = sha256_file(MALL_INFO)
    print("\n== --apply ==")
    print("host 原文件: %d bytes sha256=%s" % (MALL_INFO.stat().st_size, host_before))

    # 1) 备份 host（round13，语义名）
    ensure_round13_backup(MALL_INFO, HOST_BACKUP, "apply.host_before")

    # 2) 备份设备原文件（规则 5）
    if push:
        rc, out, err = run_adb(["pull", DEVICE_PATH, str(DEVICE_BACKUP)])
        if rc == 0 and DEVICE_BACKUP.exists():
            print("设备原文件备份 -> %s (sha256=%s, %d bytes)"
                  % (DEVICE_BACKUP, sha256_file(DEVICE_BACKUP),
                     DEVICE_BACKUP.stat().st_size))
            with open(ROUND13 / "backups_r13.log", "a", encoding="utf-8") as f:
                f.write("mallfix apply.device_before %s -> %s sha256=%s\n"
                        % (DEVICE_PATH, DEVICE_BACKUP,
                           sha256_file(DEVICE_BACKUP)))
        else:
            print("!! 设备原文件 pull 失败（继续）：%s%s" % (out.strip(), err.strip()))

    # 3) 覆盖 host
    shutil.copy2(out_path, MALL_INFO)
    host_after = sha256_file(MALL_INFO)
    print("host 已覆盖: %d bytes sha256=%s" % (MALL_INFO.stat().st_size, host_after))
    if host_after != out_sha:
        print("!! host 写入后 sha256 与生成文件不一致")

    # 4) push
    if not push:
        print("\n[--no-push] 未 adb push；设备侧仍是旧文件。")
        return 0
    rc, out, err = run_adb(["push", str(out_path), DEVICE_PATH])
    print(out.strip())
    if err.strip():
        print("adb stderr: " + err.strip())
    if rc != 0:
        raise SystemExit("!! adb push 失败 rc=%d" % rc)

    # 5) 双端 sha256
    dev_sha, method = device_sha256()
    print("设备 sha256(%s)=%s" % (method, dev_sha))
    ok = (dev_sha == host_after)
    print("双端 sha256 %s" % ("一致 OK" if ok else "不一致 FAIL"))
    if not ok:
        raise SystemExit("!! 双端 sha256 不一致：host=%s device=%s"
                         % (host_after, dev_sha))
    print("完成。stc() 按 mtime 热加载，下一次 Mall/staticTables 请求即生效。")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="商城裁剪 / 1 钻商品生成 / 应用")
    ap.add_argument("--dry", action="store_true", help="只生成 showcase，不覆盖（默认）")
    ap.add_argument("--apply", action="store_true",
                    help="备份并覆盖 host + adb push 到设备，双端 sha256 核对")
    ap.add_argument("--selection", default=str(SELECTION),
                    help="selection.json 路径（默认 tools/mall_admin/selection.json）")
    ap.add_argument("--out", default=str(OUT),
                    help="输出路径（默认 tools/mall_admin/mall_info_showcase.json）")
    ap.add_argument("--default-limit", type=int, default=DEFAULT_LIMIT,
                    help="每页默认保留条数（默认 120）")
    ap.add_argument("--max-per-page", type=int, default=DEFAULT_LIMIT,
                    help="硬上限；0=不限制（默认 120）")
    ap.add_argument("--pointmall-count", type=int, default=30,
                    help="军需/特供各生成多少条（默认 30）")
    ap.add_argument("--no-dedupe-prize", action="store_true",
                    help="legacy 模式：按 gem_pay 升序直接取前 N，不按 prize_id 去重")
    ap.add_argument("--mode", choices=("legacy", "official"), default="legacy",
                    help="legacy=旧的 5137 type=21 规则；official=round13 军需/月卡/补给规则")
    ap.add_argument("--no-push", action="store_true",
                    help="--apply 时只写 host，不 adb push（设备侧保持旧文件）")
    args = ap.parse_args(argv)

    if args.dry and args.apply:
        raise SystemExit("--dry 与 --apply 不能同时使用")
    if not INDEX.exists():
        raise SystemExit("缺 index.json，请先运行：python tools/mall_admin/build_index.py")
    if not MALL_INFO.exists():
        raise SystemExit("缺 mall_info.json：%s" % MALL_INFO)

    index = load_json(INDEX)
    mall = load_json(MALL_INFO)
    sel = None
    sel_path = Path(args.selection)
    if sel_path.exists():
        try:
            sel = load_json(sel_path)
            print("selection: %s（pages=%d, limits=%d）"
                  % (sel_path, len((sel.get("pages") or {})),
                     len((sel.get("limits") or {}))))
        except ValueError as exc:
            raise SystemExit("selection.json 解析失败：%s" % exc)
    else:
        print("selection: 未找到 %s，使用默认规则（每页 id 升序前 %d）"
              % (sel_path, args.default_limit))

    # --default-limit 参与默认上限；selection 未给该页时生效
    if args.default_limit != DEFAULT_LIMIT:
        if sel is None:
            sel = {}
        else:
            sel = json.loads(json.dumps(sel))
        sel.setdefault("limits", {})
        # 不覆盖显式 per-page；只补一个特殊键，供 crop 读取
        sel["limits"].setdefault("default", args.default_limit)

    final, report, point_report, warnings, meta = crop(mall, index, sel, args)
    print_report(report, point_report, warnings, meta)

    if args.mode == "official":
        target_ids = {str(i) for i, _ in OFFICIAL_DIAMOND_TIERS} | \
                     {str(i) for i in OFFICIAL_MONTHCARDS}
        print_official_rows([r for r in final if str(r["id"]) in target_ids])
        print("\n== 页签分布 ==")
        print("存储 classification_id: %r" % meta["final_stored_pages"])
        print("运行时 effective_page: %r" % meta["final_runtime_pages"])
        print("总行数: %d（允许 %d-%d）"
              % (len(final), OFFICIAL_ROW_MIN, OFFICIAL_ROW_MAX))
        print("98001-98009 gem 列: %r"
              % [r["gem"] for r in final
                 if str(r["id"]) in {str(i) for i, _ in OFFICIAL_DIAMOND_TIERS}])

    out_path = Path(args.out)
    text = json.dumps(final, ensure_ascii=False, separators=(",", ":"))
    data = text.encode("utf-8")
    if out_path.exists():
        rec = backup_once(out_path, "apply.showcase")
        print("\n备份旧输出 -> %s (sha256=%s)" % (rec["backup"], rec["sha256_before"]))
    out_path.write_bytes(data)
    out_sha = hashlib.sha256(data).hexdigest()
    print("\n输出: %s" % out_path)
    print("  bytes=%d sha256=%s rows=%d" % (len(data), out_sha, len(final)))
    print("  预期请求量：mall_list=%d（原 %d）"
          % (len(final), meta["before_items"]))

    if args.apply:
        return do_apply(out_path, out_sha, len(data), push=not args.no_push)
    print("\n[dry-run] 未覆盖 host、未 adb push。需要落盘请加 --apply。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
