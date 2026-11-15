"""给自补的卡背 prefab 行补 hasCodes（依赖资产码）+ 补缺失的 sprite 行。

背景（2026-10-09 实机 + 运行时内存取证定案）：客户端按 ResData 资产行的
`hasCodes` 预加载依赖包——官方行如 card_2017oneyear.prefab 的 hasCodes 里第一个
码就是它引用的贴图 Sprites/CardBg/card_2017oneyear.jpg。M5.5 从 PC 端注入的 25 张
卡背（card_2025xxxx / card_9years_01 / card_BattlePass_*）行里 hasCodes 是空的，
而且它们的精灵在清单里**根本没有行** → 客户端从不请求 sprites_cardbg →
prefab 内 Image.m_Sprite 解不出来（null）→ 名片右侧画成一块白（Unity 空 sprite）。

本工具做两件事：
 1) 给 sprites_cardbg 里「包里有、清单没有」的卡背精灵补 assetAllRes 行
    （resName = 对象名 + 扩展名；pathKey 目录段沿用官方兄弟行大小写 + 对象名）；
 2) 把对应 prefab 行的 hasCodes 填成 [精灵 hashCode]（与官方同构）。

用法：
  python fix_cardbg_hascodes.py --in-raw tmp_manifest.raw --out-bundle tmp_new.bundle
        [--res-vison N] [--dry]

路径口径：--in-raw/--out-bundle 只取纯文件名，固定落在 WORK_ROOT（仓库根）下。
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
WORK_ROOT = Path(os.path.dirname(ROOT))            # .../gf
BUNDLES = os.path.join(ROOT, "server", "data", "cdn", "android3060")
SHELL = os.path.join(ROOT, "server", "data", "cdn", "ResConfigLocal")

norm = tm.norm


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def work_file(name):
    if not name or name != os.path.basename(name):
        raise SystemExit("只接受纯文件名: %r" % name)
    if name in (".", "..") or "/" in name or "\\" in name:
        raise SystemExit("非法文件名: %r" % name)
    return WORK_ROOT / name


def find_bundle_file(ab_name):
    """在 android3060 目录里按后缀找包文件。"""
    want = norm(ab_name)
    hits = []
    for fn in sorted(os.listdir(BUNDLES)):
        if fn.endswith(".ab") and norm(fn[:-3]).endswith(want):
            hits.append(os.path.join(BUNDLES, fn))
    return hits[0] if len(hits) == 1 else None


def sprite_objects(path):
    """包里 Sprite 对象的 (对象名, 容器路径, 扩展名) 列表。"""
    env = UnityPy.load(path)
    cont = []
    for o in env.objects:
        if o.type.name != "AssetBundle":
            continue
        try:
            d = o.read()
            cont = [(p, getattr(getattr(i, "asset", None), "m_PathID", None))
                    for p, i in (getattr(d, "m_Container", None) or [])]
        except Exception:
            pass
        break
    names = {}
    for o in env.objects:
        if o.type.name != "Sprite":
            continue
        try:
            names[o.path_id] = o.read().m_Name or ""
        except Exception:
            pass
    out = []
    for cpath, pid in cont:
        nm = names.get(pid)
        if not nm:
            continue
        ext = cpath.rsplit(".", 1)[-1] if "." in cpath else ""
        out.append((nm, cpath, ext))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-raw")
    ap.add_argument("--out-bundle")
    ap.add_argument("--emit-raw", help="从 SHELL 里导出 ResData raw 到仓库根（纯文件名）")
    ap.add_argument("--out-raw", help="把改写后的 raw 也落一份（纯文件名，供 key 表重生成）")
    ap.add_argument("--res-vison")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    if a.emit_raw:
        env = UnityPy.load(SHELL)
        for o in env.objects:
            if o.type.name == "MonoBehaviour":
                try:
                    if o.read().m_Name == "ResData":
                        p = work_file(a.emit_raw)
                        p.write_bytes(o.get_raw_data())
                        log("raw -> %s (%d bytes)" % (p, p.stat().st_size))
                        return
                except Exception:
                    continue
        raise SystemExit("SHELL 里没有 ResData")

    if not (a.in_raw and a.out_bundle):
        raise SystemExit("需要 --in-raw 与 --out-bundle（或 --emit-raw）")

    raw = work_file(a.in_raw).read_bytes()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison

    items = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            it["_lst"] = lst
            items.append(it)

    rows = []
    for it in items:
        for r in it.get("assetAllRes") or []:
            rows.append((it, r))
    by_key = {}
    for it, r in rows:
        by_key.setdefault(norm(r.get("pathKey") or ""), (it, r))

    # 家族目录大小写：取官方兄弟行（大写 Assets/Sprites/CardBg/）
    dir_case = None
    for it, r in rows:
        pk = r.get("pathKey") or ""
        if pk.lower().startswith("assets/sprites/cardbg/"):
            dir_case = pk.rsplit("/", 1)[0]
            break
    if not dir_case:
        raise SystemExit("清单里找不到 Sprites/CardBg 兄弟行，无法定大小写")

    # 目标：CardBG 家族里 hasCodes 为空的 prefab 行
    targets = [(it, r) for it, r in rows
               if "/Pics/CardBG/" in (r.get("pathKey") or "")
               and (r.get("pathKey") or "").endswith(".prefab")
               and r.get("hasCodes") == []]
    log("目标 prefab 行 %d 条" % len(targets))
    if not targets:
        return

    # sprites_cardbg 包：包里有、清单没行的精灵
    sp_bundle = "sprites_cardbg"
    sp_path = find_bundle_file(sp_bundle)
    if not sp_path:
        raise SystemExit("找不到 sprites_cardbg 包文件")
    sprites = {nm: (nm, cpath, ext) for nm, cpath, ext in sprite_objects(sp_path)}
    log("包内 Sprite %d 个" % len(sprites))

    sp_item = None
    for it in items:
        if norm(it.get("assetBundleName") or "") == norm(sp_bundle):
            sp_item = it
            break
    if sp_item is None:
        raise SystemExit("清单里没有 sprites_cardbg 条目")

    mx = 0
    for _, r in rows:
        mx = max(mx, int(r.get("hashCode") or 0))

    added_rows = []
    filled = []
    for it, r in targets:
        stem = (r.get("pathKey") or "").rsplit("/", 1)[-1][:-len(".prefab")]
        hit = sprites.get(stem)
        if not hit:
            log("  %-40s 包内没有同名 Sprite -> skip" % stem)
            continue
        nm, cpath, ext = hit
        key = "%s/%s.%s" % (dir_case, nm, ext)
        srow = by_key.get(norm(key))
        if srow is None:
            mx += 1
            srow_new = {"pathKey": key, "resName": "%s.%s" % (nm, ext),
                        "abName": sp_item.get("assetBundleName"), "prefabName": "",
                        "hashCode": mx, "packing": False, "hasCodes": []}
            added_rows.append(srow_new)
            by_key[norm(key)] = (sp_item, srow_new)
            code = mx
        else:
            code = int(srow[1].get("hashCode") or 0)
        if not code:
            log("  %-40s 精灵行没有 hashCode -> skip" % key)
            continue
        filled.append((r.get("pathKey"), code))
        if not a.dry:
            r["hasCodes"] = [code]

    if added_rows and not a.dry:
        sp_item.setdefault("assetAllRes", [])
        sp_item["assetAllRes"].extend(added_rows)

    log("补 sprite 行 %d 条；填 hasCodes %d 条" % (len(added_rows), len(filled)))
    for pk, code in filled[:5]:
        log("   %s <- %d" % (pk, code))
    if a.dry:
        log("dry run：未写文件")
        return

    for it in items:
        it.pop("_lst", None)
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
