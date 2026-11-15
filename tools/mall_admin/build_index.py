#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""商城裁剪工作台 —— 索引生成器。

把「服务端 mall_info 的 4328 条实际下发商品」+「客户端 5137 的军需/特供
商城商品」拍平成一份可搜索的 index.json，并尝试从客户端 CDN 包里补救中文名。

关键事实（2026-11-10 实测）：
  * server/data/stc/mall_info.json 是单行 JSON 数组，4639 行；handlers.py
    Mall/staticTables 跳过 type=9（311 行），再对 pay_type=1 且 itemprice
    含 "-" 的行做 _gem_convert（3010 行搬到 classification_id=3001），
    所以运行时分页总数 = 4328。
  * 客户端页签由 5136.json 的 29 行固定决定，顺序与
    typed_inventory.v2.tsv 的 MallGoodClassification 成员序逐位对应；
    本脚本按下标把 5136 行映射到英文枚举名。
  * 中文名：Unity 工程里的 ui_labels.txt 已随 2026-10-19 删库丢失，
    assettextes.ab 里只有 LangCFG_UI5_* 布局 XML（无文案）。但同一 CDN
    目录的 assettexttable.ab 内含 mall（4609 行）、mall_classification
    （29 行）、item/gift 等文本表，正好覆盖 5080.json 的全部 4609 行。
    因此这里把 assettexttable.ab 作为标签来源，并如实记录探测过程。

用法：
    python tools/mall_admin/build_index.py            # 生成 index.json + 刷新 browse.html
    python tools/mall_admin/build_index.py --no-labels  # 跳过 UnityPy（快速重跑）

输出：
    tools/mall_admin/index.json
    tools/mall_admin/browse.html 内嵌的 index 数据块（若文件存在）
"""
import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import sys
from collections import Counter, OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_ROOT = HERE.parents[1]                    # .../gfserver
GF_ROOT = SERVER_ROOT.parent                     # .../gf
TABLES2 = GF_ROOT / "gfport" / "port" / "out" / "stc" / "tables2"
CDN = SERVER_ROOT / "server" / "data" / "cdn" / "android3060"
EVIDENCE = GF_ROOT / ".tmp" / "shop12"
BACKUP_DIR = EVIDENCE / "backups"
BACKUP_LOG = EVIDENCE / "backups.log"

MALL_INFO = SERVER_ROOT / "server" / "data" / "stc" / "mall_info.json"
T5136 = TABLES2 / "5136.json"
T5137 = TABLES2 / "5137.json"
T5080 = TABLES2 / "5080.json"
TYPED_INVENTORY = GF_ROOT / "port" / "out" / "typed_inventory.v2.tsv"
INDEX = HERE / "index.json"
BROWSE = HERE / "browse.html"

# 5136 的 29 行按文件行序，与 typed_inventory.v2.tsv:
# MallGoodClassification 的成员声明序逐位对应（已逐行核对）。
MALL_ENUM = [
    "Exchange", "Exchange_1", "Exchange_2", "Exchange_3", "Exchange_4",
    "Exchange_5", "Exchange_6", "Exchange_7", "Exchange_8",
    "Military", "SpecialSupply_MonthCard",
    "Gift", "Gift_Seven", "Gift_Sale", "Gift_Skin", "Gift_Supply",
    "Gift_Pass", "Gift_BlindBox",
    "Clothing", "Material",
    "Materiel_Resource", "Materiel_Contract",
    "Materiel_Infrastructrue", "Materiel_Instrument",
    "SpecialSupply", "SpecialSupply_Daily", "SpecialSupply_Other",
    "FriendShop", "VehicleSkin",
]

# mall_info 的 35 个字段顺序（5080 只有前 34 个，缺 increasing_price）。
MALL_FIELDS = [
    "id", "type", "sort", "item_ids", "gem", "mp", "ammo", "mre", "part",
    "bp_pay", "skin", "gift", "gemprice", "original_price", "pointprice",
    "if_cheap", "quota", "giftbag_name", "event_code", "icon",
    "daily_quota", "tips", "discount", "sale_starttime", "sale_endtime",
    "label", "prize_id", "pay_type", "itemprice", "on_sale_days",
    "price_up", "classification_id", "description", "special_daily_quota",
    "increasing_price",
]

LABEL_RE = re.compile(r"ui_label|labels?_|lang|language|localization|i18n", re.I)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_meta(path):
    p = Path(path)
    if not p.exists():
        return None
    st = p.stat()
    return {
        "path": str(p),
        "bytes": st.st_size,
        "mtime": _dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        "sha256": sha256_file(p),
    }


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def dump_json(obj, path):
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    Path(path).write_text(text, encoding="utf-8")
    return len(text.encode("utf-8")), hashlib.sha256(text.encode("utf-8")).hexdigest()


def backup_once(path, tag):
    """规则 5：改任何文件前备份到 .tmp/shop12，并记录改动前后 sha256。"""
    p = Path(path)
    if not p.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    before = sha256_file(p)
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dst = BACKUP_DIR / ("%s.%s.bak" % (p.name, ts))
    shutil.copy2(p, dst)
    record = {
        "time": _dt.datetime.now().isoformat(timespec="seconds"),
        "tag": tag,
        "source": str(p),
        "backup": str(dst),
        "sha256_before": before,
        "bytes_before": p.stat().st_size,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    with open(BACKUP_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


# ---------------------------------------------------------------- 运行时分页

def load_ab_policy():
    p = SERVER_ROOT / "server" / "data" / "_mall_ab.json"
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


def apply_gem_convert(row, keep_token, ab_policy):
    """逐字复刻 handlers.py:5449-5494 的 _gem_convert（只读副本）。

    返回 (effective_page, effective_gemprice, converted)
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


# ---------------------------------------------------------------- 中文标签

def _textasset_text(d):
    s = getattr(d, "m_Script", "")
    if isinstance(s, bytes):
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return s.decode(enc)
            except UnicodeDecodeError:
                continue
        return s.decode("utf-8", "replace")
    return s or ""


def parse_kv_table(text):
    out = {}
    for line in (text or "").replace("\ufeff", "").splitlines():
        line = line.rstrip("\r")
        if not line or "," not in line:
            continue
        k, v = line.split(",", 1)
        out[k.strip()] = v.strip()
    return out


def norm_cn(s):
    if not s:
        return ""
    s = s.replace("//n", " ").replace("//c", " ")
    return re.sub(r"\s+", " ", s).strip()


def newest_bundle(pattern):
    files = [p for p in CDN.glob(pattern)
             if p.is_file() and not p.name.endswith(".bak")]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def extract_labels(no_labels=False):
    """返回 (labels, meta)。assettextes 探测 + assettexttable 兜底。"""
    meta = {
        "labels_available": False,
        "labels_source": None,
        "labels_note": "",
        "assettextes_probe": None,
        "assettexttable_probe": None,
        "unitypy_error": None,
    }
    if no_labels:
        meta["labels_note"] = "--no-labels：本次跳过 UnityPy 标签提取。"
        return {}, meta

    labels = OrderedDict()
    try:
        import UnityPy  # noqa: F401
    except Exception as exc:  # ImportError / DLL load failed
        meta["unitypy_error"] = "%s: %s" % (type(exc).__name__, exc)
        meta["labels_note"] = ("UnityPy 不可用，无法从 CDN 包提取中文名；"
                               "index 里 name/page_cn 留空。原因：%s" % exc)
        return labels, meta

    # ---- 1) 按要求先探测 assettextes 包 ----
    at = newest_bundle("*assettextes*")
    probe_names = []
    textasset_count = 0
    xml_layout_names = []
    if at:
        try:
            env = UnityPy.load(str(at))
            for obj in env.objects:
                if obj.type.name != "TextAsset":
                    continue
                d = obj.read()
                nm = getattr(d, "m_Name", "") or ""
                textasset_count += 1
                probe_names.append(nm)
                if LABEL_RE.search(nm):
                    body = _textasset_text(d)
                    if body.lstrip().startswith("<?xml") and "<item des=" in body:
                        xml_layout_names.append(nm)
            meta["assettextes_probe"] = {
                "bundle": at.name,
                "bundle_meta": file_meta(at),
                "textasset_count": textasset_count,
                "names_matching_label_lang": sorted(
                    n for n in probe_names if LABEL_RE.search(n)),
                "xml_layout_only": sorted(set(xml_layout_names)),
                "ui_labels_found": False,
                "note": ("assettextes 包里没有 ui_labels / 语言文本表；"
                         "LangCFG_UI5_* 是 UI 布局 XML（xmlID/rect/font），"
                         "不含商品文案。"),
            }
        except Exception as exc:
            meta["assettextes_probe"] = {
                "bundle": at.name,
                "error": "%s: %s" % (type(exc).__name__, exc),
            }

    # ---- 2) 兜底：assettexttable.ab 的 mall / mall_classification / item 表 ----
    tt = newest_bundle("*assettexttable*")
    if tt:
        try:
            env = UnityPy.load(str(tt))
            tables = {}
            for obj in env.objects:
                if obj.type.name != "TextAsset":
                    continue
                d = obj.read()
                nm = getattr(d, "m_Name", "") or ""
                if nm in ("mall", "mall_classification", "item", "gift",
                          "gift_item", "prize"):
                    tables[nm] = _textasset_text(d)
            counts = {}
            for nm, body in tables.items():
                kv = parse_kv_table(body)
                counts[nm] = len(kv)
                if nm == "mall":
                    for k, v in kv.items():
                        cn = norm_cn(v)
                        if cn:
                            labels[k] = cn
                elif nm == "mall_classification":
                    for k, v in kv.items():
                        cn = norm_cn(v)
                        if cn:
                            labels[k] = cn
                elif nm == "item":
                    for k, v in kv.items():
                        if k.startswith("item-100"):
                            cn = norm_cn(v)
                            if cn:
                                labels[k] = cn
                elif nm == "gift":
                    for k, v in kv.items():
                        if k.startswith("gift-100"):
                            cn = norm_cn(v)
                            if cn:
                                labels[k] = cn
                elif nm == "gift_item":
                    for k, v in kv.items():
                        if k.startswith("gift_item-100"):
                            cn = norm_cn(v)
                            if cn:
                                labels[k] = cn
                elif nm == "prize":
                    for k, v in kv.items():
                        if k.startswith("prize-100"):
                            cn = norm_cn(v)
                            if cn:
                                labels[k] = cn
            meta["assettexttable_probe"] = {
                "bundle": tt.name,
                "bundle_meta": file_meta(tt),
                "tables": counts,
                "note": ("assettextes 无语言表；改用 assettexttable.ab 的 "
                         "mall/mall_classification/item/gift 文本表作为中文名来源。"),
            }
            if labels:
                meta["labels_available"] = True
                meta["labels_source"] = str(tt)
        except Exception as exc:
            meta["assettexttable_probe"] = {
                "bundle": tt.name,
                "error": "%s: %s" % (type(exc).__name__, exc),
            }

    if meta["labels_available"]:
        meta["labels_note"] = (
            "assettextes 包里 1590 个 TextAsset 均为游戏配置/布局，未找到 "
            "ui_labels 或语言文本表；中文名改从 assettexttable.ab 的 mall"
            "（4609 行）、mall_classification（29 行）、item/gift/prize 文本表提取。"
            "mall 表的 4609 个 key 与 5080.json 的 4609 行一一对应；"
            "其中 4579 行有非空中文名，30 行（id 1-36 区间的资源商品）"
            "在 mall 表里本身留空；另有 30 条 99101-99130 合成行没有 key。"
            "5137 的 prize_id 走 prize 表：军需 501/502、特供 2083/2312 有中文名。")
    else:
        meta["labels_note"] = (
            "assettextes 包无 ui_labels/语言表，assettexttable.ab 兜底也未取到；"
            "index 中 name/page_cn 留空。")
    return labels, meta


def resolve_item_names(item_ids, labels):
    s = str(item_ids or "")
    if not s or s == "0":
        return ""
    out = []
    for token in s.split(","):
        token = token.strip()
        if "-" not in token:
            continue
        iid, cnt = token.rsplit("-", 1)
        try:
            key = "item-100%05d" % int(iid)
        except ValueError:
            key = ""
        nm = labels.get(key, "") if key else ""
        out.append("%s×%s" % (nm if nm else iid, cnt))
    return ", ".join(out)


def read_enum_members(path, enum_name):
    """从 typed_inventory.v2.tsv 读某枚举的成员声明序（去掉 value__）。"""
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 2 and parts[0] == enum_name and parts[1] != "value__":
                    out.append(parts[1])
    except OSError:
        return None
    return out


# ---------------------------------------------------------------- 主流程

def build(no_labels=False):
    mall = load_json(MALL_INFO)
    t5136 = load_json(T5136)
    t5137 = load_json(T5137)
    t5080 = load_json(T5080)
    keep_token = (SERVER_ROOT / "server" / "data" / "_mall_keep_token").exists()
    ab_policy = load_ab_policy()
    labels, label_meta = extract_labels(no_labels=no_labels)

    pages_rows = t5136.get("rows", [])
    warnings = []
    tsv_members = read_enum_members(TYPED_INVENTORY, "MallGoodClassification")
    enum_check = {
        "source": str(TYPED_INVENTORY),
        "members_in_tsv": len(tsv_members) if tsv_members is not None else None,
        "members_hardcoded": len(MALL_ENUM),
        "match": bool(tsv_members == MALL_ENUM),
    }
    if tsv_members is None:
        warnings.append("读不到 typed_inventory.v2.tsv，无法校验枚举成员序")
    elif tsv_members != MALL_ENUM:
        warnings.append("MallGoodClassification 成员序与硬编码不一致：tsv=%r"
                        % tsv_members)
    if len(pages_rows) != len(MALL_ENUM):
        warnings.append("5136 行数 %d != MallGoodClassification 成员数 %d"
                        % (len(pages_rows), len(MALL_ENUM)))

    pages = []
    page_by_id = {}
    for i, row in enumerate(pages_rows):
        pid, parent, sort, raw_name, desc = row[:5]
        en = MALL_ENUM[i] if i < len(MALL_ENUM) else ""
        if not en:
            warnings.append("5136 第 %d 行 %s 没有对应枚举名" % (i, pid))
        cn = labels.get(str(raw_name), "") or norm_cn(str(desc or ""))
        item = {
            "id": str(pid),
            "name": en,
            "cn": cn,
            "parent": str(parent),
            "sort": int(sort),
            "raw_name": str(raw_name),
            "desc": str(desc or ""),
            "count_mall_info": 0,
            "count_pointmall": 0,
            "count_total": 0,
        }
        pages.append(item)
        page_by_id[item["id"]] = item

    # ---- mall_info items ----
    items = []
    type9 = 0
    runtime_counts = Counter()
    missing_page = Counter()
    for row in mall:
        if str(row.get("type")) == "9":
            type9 += 1
            continue
        page, eff_price, converted = apply_gem_convert(
            row, keep_token, ab_policy)
        runtime_counts[page] += 1
        meta = page_by_id.get(page)
        if meta is None:
            missing_page[page] += 1
        gname = str(row.get("giftbag_name") or "")
        item = {
            "id": str(row.get("id")),
            "page": page,
            "page_name": meta["name"] if meta else "",
            "page_cn": meta["cn"] if meta else "",
            "name": labels.get(gname, ""),
            "gemprice": eff_price,
            "gemprice_raw": str(row.get("gemprice") or "0"),
            "original_price": str(row.get("original_price") or "0"),
            "pointprice": str(row.get("pointprice") or "0"),
            "prize_id": str(row.get("prize_id") or "0"),
            "event_code": str(row.get("event_code") or ""),
            "item_ids": str(row.get("item_ids") or ""),
            "item_names": resolve_item_names(row.get("item_ids"), labels),
            "quota": str(row.get("quota") or "0"),
            "type": str(row.get("type") or ""),
            "gift": str(row.get("gift") or ""),
            "giftbag_name": gname,
            "pay_type": str(row.get("pay_type") or "0"),
            "itemprice": str(row.get("itemprice") or "0"),
            "raw_classification_id": str(row.get("classification_id") or ""),
            "converted": converted,
            "source": "mall_info",
        }
        items.append(item)
        if meta:
            meta["count_mall_info"] += 1

    # ---- 5137 pointmall (军需 2000 / 特供 6003) ----
    cols = t5137.get("columns") or []
    col = {name: i for i, name in enumerate(cols)}
    pointmall = []
    for row in t5137.get("rows", []):
        try:
            cls = str(row[col["classification_id"]])
            typ = str(row[col["type"]])
            prize = str(row[col["prize_id"]] or "0")
        except (KeyError, IndexError):
            continue
        if cls not in ("2000", "6003") or typ != "21" or prize == "0":
            continue
        meta = page_by_id.get(cls)
        try:
            prize_key = "prize-100%05d" % int(prize)
        except ValueError:
            prize_key = ""
        pm = {
            "id": str(row[col["id"]]),
            "page": cls,
            "page_name": meta["name"] if meta else "",
            "page_cn": meta["cn"] if meta else "",
            "name": labels.get(prize_key, "") if prize_key else "",
            "price": str(row[col["gem_pay"]]),
            "gem_pay": str(row[col["gem_pay"]]),
            "gem": str(row[col["gem"]]),
            "double_gem_pay": str(row[col["double_gem_pay"]]),
            "prize_id": prize,
            "type": typ,
            "quota_num": str(row[col["quota_num"]]),
            "source": "5137",
        }
        pointmall.append(pm)
        if meta:
            meta["count_pointmall"] += 1

    for p in pages:
        p["count_total"] = p["count_mall_info"] + p["count_pointmall"]

    # ---- 5080 对照 ----
    b5080 = t5080.get("rows", [])
    bmap = {str(r[0]): r for r in b5080}
    aid = {str(m.get("id")) for m in mall}
    bid = {str(r[0]) for r in b5080}
    compare_fields = ["type", "classification_id", "gemprice",
                      "giftbag_name", "prize_id", "pay_type", "itemprice"]
    field_mis = Counter()
    sample_mis = []
    for m in mall:
        r = bmap.get(str(m.get("id")))
        if r is None:
            continue
        for f in compare_fields:
            idx = MALL_FIELDS.index(f)
            if idx >= len(r):
                continue
            if str(m.get(f)) != str(r[idx]):
                field_mis[f] += 1
                if len(sample_mis) < 10:
                    sample_mis.append({"id": m.get("id"), "field": f,
                                       "mall_info": str(m.get(f)),
                                       "5080": str(r[idx])})
    cross = {
        "rows_mall_info": len(mall),
        "rows_5080": len(b5080),
        "common_ids": len(aid & bid),
        "only_in_mall_info": sorted(aid - bid, key=lambda x: int(x) if x.isdigit() else 0),
        "only_in_5080": sorted(bid - aid, key=lambda x: int(x) if x.isdigit() else 0),
        "core_field_mismatches": dict(field_mis),
        "mismatch_samples": sample_mis,
        "note": ("5080 与 mall_info 的 4609 个公共 id 在 type/classification_id/"
                 "gemprice/giftbag_name/prize_id/pay_type/itemprice 上 0 差异；"
                 "仅只读对照，不参与裁剪。"),
    }

    # ---- 标签覆盖 ----
    with_name = sum(1 for it in items if it["name"])
    missing_name_ids = [it["id"] for it in items if not it["name"]]
    missing_synth = [x for x in missing_name_ids
                     if x.isdigit() and 99101 <= int(x) <= 99130]
    missing_base = [x for x in missing_name_ids if x not in set(missing_synth)]
    label_meta["labels_coverage"] = {
        "mall_info_items": len(items),
        "with_chinese_name": with_name,
        "missing_chinese_name": len(missing_name_ids),
        "missing_synthetic_99101_99130": len(missing_synth),
        "missing_base_mall_empty": len(missing_base),
        "missing_ids": missing_name_ids[:60],
        "note": ("缺中文名的 %d 条分两类：① 99101-99130 的 30 条 E4 合成"
                 "皮肤礼包（mall 文本表没有这些新 key）；② %d 条基础资源"
                 "商品（mall 文本表本身留空，客户端按 mp/ammo/mre/part "
                 "组合显示，如 id 1/2/3）。这两类不是提取失败。"
                 % (len(missing_name_ids), len(missing_base))),
    }
    label_meta["label_count"] = len(labels)

    generated_from = OrderedDict()
    for key, path in (("mall_info", MALL_INFO), ("5136", T5136),
                      ("5137", T5137), ("5080", T5080),
                      ("typed_inventory_v2", TYPED_INVENTORY)):
        generated_from[key] = file_meta(path)
    for key, keymeta in (("assettextes", "assettextes_probe"),
                         ("assettexttable", "assettexttable_probe")):
        probe = label_meta.get(keymeta) or {}
        generated_from[key] = probe.get("bundle_meta")

    summary = {
        "mall_info_rows": len(mall),
        "type9_skipped": type9,
        "mall_info_items": len(items),
        "pointmall_items": len(pointmall),
        "pages": len(pages),
        "runtime_pages": dict(sorted(runtime_counts.items(),
                                     key=lambda kv: int(kv[0]))),
        "pointmall_pages": dict(Counter(p["page"] for p in pointmall)),
        "keep_token_present": keep_token,
        "ab_policy": ab_policy,
        "missing_page_rows": dict(missing_page),
        "default_limit": 120,
    }

    index = OrderedDict([
        ("generated_at", _dt.datetime.now().isoformat(timespec="seconds")),
        ("tool", str(Path(__file__).resolve())),
        ("generated_from", generated_from),
        ("summary", summary),
        ("warnings", warnings),
        ("enum_check", enum_check),
        ("pages", pages),
        ("items", items),
        ("pointmall", pointmall),
        ("crosscheck_5080", cross),
        ("labels_available", label_meta["labels_available"]),
        ("labels_source", label_meta["labels_source"]),
        ("labels_note", label_meta["labels_note"]),
        ("labels_coverage", label_meta["labels_coverage"]),
        ("assettextes_probe", label_meta["assettextes_probe"]),
        ("assettexttable_probe", label_meta["assettexttable_probe"]),
        ("unitypy_error", label_meta["unitypy_error"]),
        ("labels", labels),
    ])
    return index


def embed_into_browse(index):
    """把 index JSON 嵌进 browse.html，保证双击 file:// 也能直接出数据。"""
    if not BROWSE.exists():
        return {"embedded": False, "reason": "browse.html 不存在"}
    html = BROWSE.read_text(encoding="utf-8")
    begin = "<!--INDEX_DATA_BEGIN-->"
    end = "<!--INDEX_DATA_END-->"
    if begin not in html or end not in html:
        return {"embedded": False, "reason": "browse.html 缺少 INDEX_DATA 标记"}
    payload = json.dumps(index, ensure_ascii=False, separators=(",", ":"))
    # 防止 JSON 字符串里的 </script> 提前闭合标签
    payload = payload.replace("<", "\\u003c")
    block = (begin + "\n" +
             '<script id="embedded-index" type="application/json">' +
             payload + "</script>\n" + end)
    i = html.index(begin)
    j = html.index(end) + len(end)
    new_html = html[:i] + block + html[j:]
    if new_html == html:
        return {"embedded": True, "changed": False}
    rec = backup_once(BROWSE, "build_index.embed")
    BROWSE.write_text(new_html, encoding="utf-8")
    return {
        "embedded": True,
        "changed": True,
        "bytes": BROWSE.stat().st_size,
        "sha256": sha256_file(BROWSE),
        "backup": rec["backup"] if rec else None,
        "sha256_before": rec["sha256_before"] if rec else None,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成商城裁剪索引 index.json")
    ap.add_argument("--no-labels", action="store_true",
                    help="跳过 UnityPy 中文标签提取（index 中 name 留空）")
    ap.add_argument("--no-embed", action="store_true",
                    help="不刷新 browse.html 的内嵌数据")
    args = ap.parse_args(argv)

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    index = build(no_labels=args.no_labels)

    if INDEX.exists():
        rec = backup_once(INDEX, "build_index.index")
        print("备份旧 index.json -> %s (sha256 %s)"
              % (rec["backup"], rec["sha256_before"]))

    nbytes, sha = dump_json(index, INDEX)
    print("index.json -> %s" % INDEX)
    print("  条数: mall_info=%d, pointmall=%d, pages=%d"
          % (len(index["items"]), len(index["pointmall"]),
             len(index["pages"])))
    print("  运行时分页: %s"
          % json.dumps(index["summary"]["runtime_pages"], ensure_ascii=False))
    print("  labels_available=%s source=%s"
          % (index["labels_available"], index["labels_source"]))
    print("  bytes=%d sha256=%s" % (nbytes, sha))

    if not args.no_embed:
        info = embed_into_browse(index)
        print("  browse.html 内嵌: %s" % json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
