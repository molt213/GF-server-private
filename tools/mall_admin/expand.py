"""用 506 目录、商品文案及现有货架构造独立商城补充表。不写原表或玩家数据。"""
import argparse
import json
import struct
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

TYPE_CHAR = {0x05: "i", 0x08: "i", 0x0B: "s", 0x09: "f", 0x01: "b"}


def parse_stc(z, entry):
    """解析一个 .stc 条目 -> dict(id,nrows,ncols,col_types,rows)。"""
    b = z.read(entry)
    tid, payload, nrows, ncols = struct.unpack_from("<HIIB", b, 0)
    types = list(b[11:11 + ncols])
    ct = "".join(TYPE_CHAR.get(t, "?") for t in types)
    p = 11 + ncols
    first_rowid, first_off = struct.unpack_from("<II", b, p)
    ndir = (first_off - p) // 8

    def read_val(t, off):
        if t == 0x0B:
            ln = struct.unpack_from("<H", b, off + 1)[0]
            return b[off + 3:off + 3 + ln].decode("utf-8", "replace"), off + 3 + ln
        if t == 0x01:
            return bool(b[off]), off + 1
        if t in (0x05, 0x08):
            return struct.unpack_from("<i", b, off)[0], off + 4
        if t == 0x09:
            return struct.unpack_from("<f", b, off)[0], off + 4
        raise ValueError("unknown col type %02X at %d" % (t, off))

    rows = []
    for blk in range(ndir):
        rid, off = struct.unpack_from("<II", b, p + blk * 8)
        if blk + 1 < ndir:
            end = struct.unpack_from("<I", b, p + (blk + 1) * 8 + 4)[0]
        else:
            end = len(b)
        o = off
        while o < end:
            vals = []
            for t in types:
                v, o = read_val(t, o)
                vals.append(v)
            rows.append(vals)
    return {"id": tid, "nrows": nrows, "ncols": ncols, "col_types": ct,
            "rows": rows}


# 506 的后三个奖包还含活动币或礼物，不能再叠加直发枪规则。
LIMITED_GUN_PRIZES = {407: "2876", 418: "13086", 424: "10105", 425: "13490"}


def initial_ids(shelf, priority, alias, title):
    """保留旧货架去重后的常用品，在 3002 分组均抽，另补 3003 装扮礼物。"""
    selected = {alias.get(mid, mid) for mid in priority}
    for kind, count in (("战术人形", 20), ("融合势力", 6), ("主界面背景", 8),
                        ("名片", 5), ("头像框", 4), ("头像", 4)):
        group = sorted((mid for mid, row in shelf.items()
                        if mid not in selected and row["classification_id"] == "3002"
                        and title.get(mid, "").startswith(kind + " · ")), key=int)
        if len(group) < count:
            raise ValueError("默认货架候选不足：" + kind)
        # 按货号等分，每段取中点。最终仍按原货架顺序展示。
        selected.update(group[(2 * i + 1) * len(group) // (2 * count)] for i in range(count))
    selected.update(("1208502", "1210202", "1211501", "1230013", "1208401",
                     "1200582", "1211201", "1211301", "1211603"))
    if len(selected) != 600 or not selected <= shelf.keys():
        raise ValueError("默认货架与 506 目录不符，请核对常用品、分组和装扮礼物")
    # 在原 600 件抽样之后追加，保留原来的每个分段和商品。
    for gun, pid in LIMITED_GUN_PRIZES.items():
        mid = str(1000000 + gun)
        if shelf[mid]["prize_id"] != pid:
            raise ValueError("限定人形货架与奖包不匹配：" + mid)
        selected.add(mid)
    return [mid for mid in shelf if mid in selected]


def build(resources, texts, selected):
    def load(key):
        return json.loads((resources / "stc" / (key + ".json")).read_bytes())

    with zipfile.ZipFile(resources / "stc_package.zip") as archive:
        guns, units, items, gifts = (
            parse_stc(archive, "%s.stc" % t)["rows"] for t in (5005, 5094, 5000, 5087))
    labels = {}
    for table in ("gun", "skin", "sangvis", "item", "commander_uniform"):
        for line in (texts / (table + ".txt")).read_text("utf-8-sig").splitlines():
            key, _, val = line.partition(",")
            if key.startswith(table + "-1") and val:
                labels[key] = val.strip()
    awards = {str(x["id"]): x for x in load("prize_all")}
    official, custom = load("mall_info_full"), load("mall_info_custom")
    current = json.loads(selected.read_bytes())
    base = {x["id"]: x for x in official + custom}
    priority = {r["id"]: i for i, r in enumerate(current)}
    assert len(priority) == len(current) and priority.keys() <= base.keys()
    for r in current:
        assert r == base[r["id"]], "货架商品发生变动，请核对后重新生成 " + r["id"]
    names = load("mall_labels")["mall"]
    icons = {r[3].lower(): r[3] for r in items}
    goods = {r[0]: r for r in items}
    collectibles = {r[0] for r in items if r[1] == 5 or r[3].startswith("profileFrame")}
    gift_skins = {r[0]: r[6] for r in gifts if r[6] > 0}
    skins = {s["id"]: s for s in load("skin") if not s["is_hidden"]}
    skin_gifts = {v: k for k, v in gift_skins.items()}
    direct = defaultdict(dict)
    for pid, p in awards.items():
        keys = [k for k, v in p.items() if k not in ("id", "name", "icon", "content", "send_limit")
                and v and str(v) != "0"]
        if len(keys) == 1 and "," not in str(p[keys[0]]):
            direct[keys[0]].setdefault(str(p[keys[0]]), pid)
    by_feature = {}
    for f in load("function_control_info"):
        for mid in f["mall_id"].split(","):
            if mid.isdigit() and int(mid):
                by_feature[mid] = f["function_name"]

    def ids(val):
        return [int(s.split("-")[0]) for s in str(val or "").split(",")
                if s and s != "0" and s.split("-")[0].isdigit()]

    def nonzero(val):
        return val and str(val) != "0"

    def info(r):
        mid = r["id"]
        p = awards.get(r["prize_id"], {})
        features = {by_feature[mid]} if mid in by_feature else set()
        if r["type"] == "88":
            features.add("vehicle")
        if r["type"] == "66":
            features.add("commander_uniform")
        if p.get("sangvis"):
            features.add("sangvis")
        if p.get("fairy_ids"):
            features.add("fairy")
        it = ids(r["item_ids"]) + ids(p.get("item_ids"))
        if set(it) & {512, 513, 514, 515, 516, 603, 604, 605}:
            features.add("sangvis")
        rewards = []
        for key in ("skin", "gift", "item_ids", "gun_id", "sangvis", "commander_uniform"):
            rewards += [(key, i) for v in (r.get(key), p.get(key)) for i in ids(v)]
        once = []
        for k, n in rewards:
            if k == "item_ids" and (n in collectibles or r["type"] == "88"):
                once.append(["item", n])
            if k in ("skin", "commander_uniform"):
                once.append([k, n])
            if k == "gift" and n in gift_skins and skins.get(gift_skins[n], {}).get("fit_gun", 0) < 0:
                once.append(["skin", gift_skins[n]])
        return rewards, {"once": once, "features": sorted(features)}

    def price(r):
        return int(r["itemprice"].rsplit("-", 1)[1] if r["pay_type"] == "1" else r["gemprice"])

    # 不把不同批量、实付价格、月卡槽位、功能要求或不同发货路径合并。
    def identity(r, meta):
        p = awards.get(r["prize_id"], {})
        payload = tuple((k, str(v)) for k, v in sorted(p.items())
                        if k not in ("id", "name", "icon", "content", "send_limit") and nonzero(v))
        fields = ("type", "mp", "ammo", "mre", "part", "gem", "gift", "skin", "item_ids",
                  "bp_pay", "discount", "increasing_price", "price_up", "pointprice")
        direct_cols = tuple(r.get(k, "") for k in fields)
        # 复刻批次仅限购不同的同价同奖励也只列一次，按现有货架靠前的规则保留。
        unique = r["id"] if r["type"] in ("5", "102") else ""
        return (direct_cols, payload, price(r), tuple(meta["features"]), unique)

    seen, alias, rules, extra, title = {}, {}, {}, [], {}
    shelf, available = {}, {}
    source = sorted(base.values(), key=lambda r: priority.get(r["id"], len(priority)))
    for row in source:
        mid = row["id"]
        if row["type"] == "9":
            continue
        rewards, rule = info(row)
        key = identity(row, rule)
        rules[mid] = rule
        if key in seen:
            alias[mid] = seen[key]
            continue
        seen[key] = mid
        available[mid] = row
        if mid in priority:
            shelf[mid] = row

    template = base["340"]
    def add(mid, category, group, key, icon="", **kw):
        mid = str(mid)
        assert mid not in base and mid not in available and labels.get(key), key
        r = dict(template, id=mid, sort="0", giftbag_name=key, icon=icon,
                 classification_id=group, pay_type="0", itemprice="0", label="0",
                 gemprice="1", original_price="0", quota="2001", daily_quota="0",
                 sale_starttime="0", sale_endtime="0", on_sale_days="0", event_code="dailyGiftbag")
        r.update(kw)
        title[mid] = category + " · " + labels[key]
        extra.append(r)
        available[mid] = shelf[mid] = r
        rules[mid] = info(r)[1]
        return rules[mid]

    # 优先复用现有商品和原价。活动兑换原件留在各自的代币商店。
    covered = set()
    def mark(row):
        for k, n in info(row)[0]:
            if k == "gift" and n in gift_skins:
                k, n = "skin", gift_skins[n]
            covered.add((k, n))

    for r in list(shelf.values()):
        mark(r)
    for r in available.values():
        parts = info(r)[0]
        if not parts or price(r) < 1:
            continue
        k, n = parts[0]
        if k == "gift":
            k, n = "skin", gift_skins.get(n, 0)
        eligible = (k == "gun_id" and direct[k].get(str(n)) and len(parts) == 1
                    or k == "skin" and n in skins and (r["classification_id"] == "3003" or len(parts) == 1)
                    or k == "item_ids" and n in collectibles and len(parts) == 1 and r["item_ids"] == str(n)+"-1"
                    or k == "commander_uniform" and len(parts) == 1 and r["type"] == "66")
        if eligible and (k, n) not in covered:
            shelf[r["id"]] = r
            mark(r)

    for gun in guns:
        n = gun[0]
        if not 0 < n < 2000 or ("gun_id", n) in covered:
            continue
        keys = ["profilePic_rank%d_%s" % (gun[10], gun[3]), "profilePic_%s_origin" % gun[3]]
        icon = next((icons[k.lower()] for k in keys if k.lower() in icons), "")
        pid = LIMITED_GUN_PRIZES.get(n, direct["gun_id"].get(str(n), "0"))
        if n in LIMITED_GUN_PRIZES and str(awards[pid]["gun_id"]) != str(n):
            raise ValueError("限定人形奖包已变动：" + pid)
        rule = add(1000000 + n, "战术人形", "3002", gun[1], icon, prize_id=pid)
        if pid == "0":
            rule["gun"] = n  # 506 无单人奖包，使用现有 gf_gun_add_list 回执。
    for unit in units:
        n = unit[0]
        if not 1000 <= n < 4000 or ("sangvis", n) in covered:
            continue
        icon = icons.get(("profilePic_sangvis_" + unit[3]).lower(), "")
        add(1100000 + n, "融合势力", "3002", unit[1], icon, prize_id=direct["sangvis"][str(n)])
    for n, sk in skins.items():
        if ("skin", n) in covered:
            continue
        gid = skin_gifts[n]
        if sk["fit_gun"] < 0:
            add(1200000 + n, "装扮", "3002", sk["name"], skin=str(n), prize_id="0")
        else:
            add(1200000 + n, "人形装扮", "3003", sk["name"], gift="%d-1" % gid, prize_id="0")
    for n in sorted(collectibles):
        if ("item_ids", n) in covered:
            continue
        _, _, _, icon, key, *_ = goods[n]
        kind = ("主界面背景" if icon.startswith("cg") else "名片" if icon.startswith("card")
                else "头像框" if icon.startswith("profileFrame") else "头像")
        add(1300000 + n, kind, "3002", key, icon, prize_id="0", item_ids="%d-1" % n)
    for n, pid in direct["commander_uniform"].items():
        if n.isdigit() and ("commander_uniform", int(n)) not in covered:
            key = "commander_uniform-1%07d" % int(n)
            if key in labels:
                row = dict(base["1211"], id=str(1500000 + int(n)), giftbag_name=key,
                           prize_id=pid, gemprice="1", original_price="1", quota="2001")
                mid = row["id"]
                assert mid not in available
                extra.append(row)
                available[mid] = shelf[mid] = row
                title[mid] = "指挥官服装 · " + labels[key]
                rules[mid] = info(row)[1]
    # 同名但内容不同的礼包在管理页显示所含道具或原奖包号。
    counts = Counter(names.get(r["giftbag_name"]) for r in available.values())
    for mid, r in available.items():
        t = names.get(r["giftbag_name"])
        if t and counts[t] > 1:
            contents = []
            for chunk in r["item_ids"].split(","):
                if "-" in chunk:
                    i, count = chunk.split("-", 1)
                    if i.isdigit() and int(i) in goods:
                        contents.append(labels.get(goods[int(i)][4], i) + "×" + count)
            title[mid] = t + " · " + ("、".join(contents) or "商品 " + mid)
    initial = initial_ids(shelf, priority, alias, title)
    print("catalog", len(available), "merged", len(alias), "extra", len(extra),
          "initial", len(initial), "old kept", len(set(initial) & set(priority)))
    print(Counter(t.split(" · ")[0] for mid, t in title.items() if int(mid) >= 1000000))
    return dict(extra=extra, labels=title, rules=rules, aliases=alias,
                original=list(priority), initial=initial)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for name in ("resources", "texts", "selected", "output"):
        ap.add_argument(name, type=Path)
    args = ap.parse_args()
    ext = build(args.resources, args.texts, args.selected)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(ext, f, ensure_ascii=False, separators=(",", ":"))
