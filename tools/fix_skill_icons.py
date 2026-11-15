"""修复图鉴人形详情页技能图标白块：补 sprites_ui 缺失的 skillicon 精灵行，
并给 resource_prefab 的 Skill prefab 行填 hasCodes。

背景（2026-11-02 包体枚举 + 清单比对定案）：
- `resource_prefab` 里 `Assets/Resources/DaBao/Pics/Icons/Skill/*.prefab` 的 29 行
  hasCodes 为空（hashCode 579969-579997，M887Skill 是其一）。
- `sprites_ui` 包内有 848 个 Sprite（container 里 848 条路径解到 Sprite），
  清单 `sprites_ui.assetAllRes` 只有 819 条，缺的 29 条正好是
  `assets/sprites/ui/icon/skillicon/*.png`（含 m887skill.png）。
- hasCodes = 跨包依赖资产码，客户端靠它预加载依赖包；为空 → 不加载
  spritesui.ab → prefab 内 Image.m_Sprite 的跨包 PPtr（fileID=2）解成 null
  → 画成一块白（Unity 空 sprite）。
- 对照：06S/powBuffSelf 的 prefab 行 hasCodes 各有一个 sprites_ui 码，显示正常。

本工具（与 fix_cardbg_hascodes.py / fix_spine_hascodes.py 同一套清单读写）：
 1) UnityPy 枚举 sprites_ui 包里 container → Sprite 的条目，与清单
    `sprites_ui.assetAllRes` 的 pathKey 求差集（小写比较）；差集必须恰好
    `--expect-diff` 条（默认 29），不是就打印差异并退出，不写文件；
 2) 核实差集精灵名与「hasCodes 为空的 Skill prefab 行」一一对应，且每个
    prefab 的 Image.m_Sprite 是 fileID=2 的跨包 PPtr、pathID 命中该精灵；
 3) 追加精灵行：pathKey = 同目录兄弟行的大小写目录 + `<SpriteName>.png`，
    resName = `<SpriteName>.png`，abName/resname/hashString/packing 照 sibling，
    hasCodes=[]，hashCode 从全清单 max+1 顺延（跳过 0、全表唯一）；
 4) 把 29 个 prefab 行的 hasCodes 设为各自新码；
 5) resVison +1（客户端才会采纳新清单；--res-vison 可显式指定）。

用法：
  python tools/fix_skill_icons.py --dry
  python tools/fix_skill_icons.py --out <新bundle路径> [--res-vison N]
"""
import argparse
import copy
import os
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

norm = tm.norm

ROOT = os.path.dirname(BASE)
CDN = os.path.join(ROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
SHELL = os.path.join(CDN, "ResConfigLocal")

SPRITES_UI = "sprites_ui"
SKILL_DIR_LOW = "assets/sprites/ui/icon/skillicon/"
SKILL_PREFAB_DIR = "/Pics/Icons/Skill/"


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def find_bundle_file(ab_name):
    """在 android3060 目录里按后缀找包文件（必须恰好 1 个命中）。"""
    want = norm(ab_name)
    hits = []
    for fn in sorted(os.listdir(BUNDLES)):
        if fn.endswith(".ab") and norm(fn[:-3]).endswith(want):
            hits.append(os.path.join(BUNDLES, fn))
    return hits[0] if len(hits) == 1 else None


def load_shell_raw(path):
    """从 UnityFS 壳里取 ResData 原始字节（同 fix_spine_hascodes.load_shell_raw）。"""
    env = UnityPy.load(path)
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                return env, o, o.get_raw_data()
        except Exception:
            continue
    # trim_manifest 重建过的壳没有 TypeTree，类型化读取会失败；该壳只有一个
    # MonoBehaviour（ResData），直接取裸数据。
    if len(monos) == 1:
        return env, monos[0], monos[0].get_raw_data()
    raise SystemExit("shell 里没有 ResData MonoBehaviour")


def sprite_entries(bundle_path):
    """包里 container 能解到 Sprite 的条目：lower(container path) -> (path, pathID, name)。"""
    env = UnityPy.load(bundle_path)
    cont = []
    for o in env.objects:
        if o.type.name != "AssetBundle":
            continue
        d = o.read()
        cont = [(p, getattr(getattr(i, "asset", None), "m_PathID", None))
                for p, i in (getattr(d, "m_Container", None) or [])]
        break
    names = {}
    for o in env.objects:
        if o.type.name != "Sprite":
            continue
        try:
            names[o.path_id] = o.read().m_Name or ""
        except Exception:
            pass
    out = {}
    for cpath, pid in cont:
        nm = names.get(pid)
        if nm:
            out[cpath.lower()] = (cpath, pid, nm)
    return out


def prefab_sprite_pptrs(bundle_path):
    """resource_prefab 包里每个 .prefab 的 Image.m_Sprite PPtr。

    返回 lower(container path) -> (goName, fileID, pathID)。
    """
    env = UnityPy.load(bundle_path)
    cont = {}
    for o in env.objects:
        if o.type.name != "AssetBundle":
            continue
        d = o.read()
        for p, i in (getattr(d, "m_Container", None) or []):
            cont[p.lower()] = getattr(getattr(i, "asset", None), "m_PathID", None)
        break
    om = {o.path_id: o for o in env.objects}
    out = {}
    for cpath, pid in cont.items():
        if not cpath.endswith(".prefab") or pid is None:
            continue
        go_o = om.get(pid)
        if go_o is None or go_o.type.name != "GameObject":
            continue
        go = go_o.read()
        img = None
        for c in go.m_Component:
            cp = c.component if hasattr(c, "component") else c
            co = om.get(getattr(cp, "m_PathID", None))
            if co is None or co.type.name != "MonoBehaviour":
                continue
            try:
                d = co.read()
            except Exception:
                continue
            if hasattr(d, "m_Sprite"):
                img = d
                break
        if img is None:
            continue
        sp = img.m_Sprite
        out[cpath] = (go.m_Name,
                      getattr(sp, "m_FileID", None),
                      getattr(sp, "m_PathID", None))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-shell", default=SHELL)
    ap.add_argument("--out", help="新 bundle 落盘路径（--dry 时不需要）")
    ap.add_argument("--res-vison", help="显式指定 resVison（默认当前 +1）")
    ap.add_argument("--expect-diff", type=int, default=29,
                    help="包内 Sprite 与清单行差集必须恰好这么多条")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    env, target_obj, raw = load_shell_raw(a.in_shell)
    head, sc, lists, enc, tail_off = tm.parse(raw)

    items = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            items.append(it)
    rows = []
    for it in items:
        for r in it.get("assetAllRes") or []:
            rows.append((it, r))

    sp_item = None
    for it in items:
        if norm(it.get("assetBundleName") or "") == norm(SPRITES_UI):
            sp_item = it
            break
    if sp_item is None:
        raise SystemExit("清单里没有 %s 条目" % SPRITES_UI)

    by_key = {}
    for it, r in rows:
        by_key.setdefault(norm(r.get("pathKey") or ""), (it, r))

    # ---- 1) 包内 Sprite vs 清单行
    sp_path = find_bundle_file(sp_item.get("assetBundleName") or SPRITES_UI)
    if not sp_path:
        raise SystemExit("找不到 %s 包文件（或命中不唯一）" % SPRITES_UI)
    sprites = sprite_entries(sp_path)
    log("包 %s：container→Sprite %d 条；清单 assetAllRes %d 条"
        % (os.path.basename(sp_path), len(sprites), len(sp_item["assetAllRes"])))

    manifest_keys = {}
    for r in sp_item["assetAllRes"]:
        manifest_keys.setdefault((r.get("pathKey") or "").lower(), r)
    diff = sorted(set(sprites) - set(manifest_keys))
    extra = sorted(set(manifest_keys) - set(sprites))
    log("差集：包里有/清单无 = %d；清单有/包无 = %d"
        % (len(diff), len(extra)))
    if extra:
        for k in extra[:10]:
            log("  EXTRA %s" % k)
    if len(diff) != a.expect_diff:
        for k in diff:
            cp, pid, nm = sprites[k]
            log("  MISS %-58s pathID=%-20s sprite=%r" % (cp, pid, nm))
        log("差集 %d 条 != 预期 %d 条 -> 停止，不写文件" % (len(diff), a.expect_diff))
        raise SystemExit(1)
    for k in diff:
        if not (k.startswith(SKILL_DIR_LOW) and k.endswith(".png")):
            log("差集里有非 skillicon png 条目：%s -> 停止" % k)
            raise SystemExit(1)

    # ---- 2) 29 个空 hasCodes 的 Skill prefab 行
    targets = [(it, r) for it, r in rows
               if SKILL_PREFAB_DIR in (r.get("pathKey") or "")
               and (r.get("pathKey") or "").endswith(".prefab")
               and r.get("hasCodes") == []]
    log("hasCodes 为空的 Skill prefab 行：%d 条" % len(targets))
    if len(targets) != len(diff):
        log("prefab 行数 %d != 差集 %d -> 停止" % (len(targets), len(diff)))
        raise SystemExit(1)

    tgt_by_stem = {}
    for it, r in targets:
        stem = (r.get("pathKey") or "").rsplit("/", 1)[-1][:-len(".prefab")]
        tgt_by_stem.setdefault(stem.lower(), []).append((it, r))
    sprite_by_stem = {}
    for k in diff:
        cp, pid, nm = sprites[k]
        sprite_by_stem.setdefault(nm.lower(), []).append((k, cp, pid, nm))
    if set(tgt_by_stem) != set(sprite_by_stem):
        log("prefab 名与精灵名不是一一对应：")
        log("  只在 prefab: %s" % sorted(set(tgt_by_stem) - set(sprite_by_stem))[:10])
        log("  只在精灵  : %s" % sorted(set(sprite_by_stem) - set(tgt_by_stem))[:10])
        raise SystemExit(1)
    for st, v in tgt_by_stem.items():
        if len(v) != 1 or len(sprite_by_stem.get(st) or []) != 1:
            log("  %s 不唯一（prefab %d / sprite %d）" % (st, len(v), len(sprite_by_stem.get(st) or [])))
            raise SystemExit(1)

    # ---- 2b) prefab 内 Image.m_Sprite 必须是 fileID=2 的跨包 PPtr，且 pathID 命中精灵
    prefab_ab = targets[0][0].get("assetBundleName") or ""
    if len({(it.get("assetBundleName") or "") for it, _ in targets}) != 1:
        raise SystemExit("prefab 行分布在多个包：%s"
                         % sorted({(it.get("assetBundleName") or "") for it, _ in targets}))
    pb_path = find_bundle_file(prefab_ab)
    if not pb_path:
        raise SystemExit("找不到 %s 包文件（或命中不唯一）" % prefab_ab)
    pptr = prefab_sprite_pptrs(pb_path)
    pp_bad = []
    for st, slist in sorted(sprite_by_stem.items()):
        k, cp, pid, nm = slist[0]
        cpath = "assets/resources/dabao/pics/icons/skill/%s.prefab" % st
        hit = pptr.get(cpath)
        if hit is None:
            pp_bad.append((cpath, "包内没有该 prefab 或其 Image"))
            continue
        go_name, fid, ppid = hit
        if fid != 2:
            pp_bad.append((cpath, "Image.m_Sprite fileID=%r（应为 2）" % (fid,)))
        elif ppid != pid:
            pp_bad.append((cpath, "m_Sprite pathID=%r != 精灵 pathID=%r" % (ppid, pid)))
    if pp_bad:
        for c, why in pp_bad:
            log("  BAD %s ：%s" % (c, why))
        raise SystemExit("prefab 的 Image.m_Sprite 校验失败，停止")
    log("prefab 校验：%d/%d 全部 Image.m_Sprite fileID=2 且 pathID 命中精灵"
        % (len(sprite_by_stem), len(sprite_by_stem)))

    # ---- 3) 目录大小写沿用同目录兄弟行
    dir_cases = {(r.get("pathKey") or "").rsplit("/", 1)[0]
                 for r in sp_item["assetAllRes"]
                 if (r.get("pathKey") or "").lower().startswith(SKILL_DIR_LOW)}
    if len(dir_cases) != 1:
        raise SystemExit("SkillIcon 兄弟行目录大小写不唯一：%s" % sorted(dir_cases))
    dir_case = dir_cases.pop()

    # ---- 4) 分配新码：全清单 max+1 顺延，跳过 0
    mx = 0
    for _it, r in rows:
        mx = max(mx, int(r.get("hashCode") or 0))
    used = set()
    for _it, r in rows:
        c = int(r.get("hashCode") or 0)
        if c:
            used.add(c)
    log("现有 max hashCode=%d，非零码 %d 个" % (mx, len(used)))

    # 快照：用于确认「只新增 29 行、只改 29 行 hasCodes」
    before = copy.deepcopy(lists)
    before_row_count = len(rows)

    added_rows = []
    filled = []
    code = mx
    for st in sorted(sprite_by_stem):
        k, cpath, pid, nm = sprite_by_stem[st][0]
        code += 1
        while code == 0 or code in used:
            code += 1
        used.add(code)
        key = "%s/%s.png" % (dir_case, nm)
        if norm(key) in by_key:
            raise SystemExit("新 pathKey 已存在：%s" % key)
        new_row = {"pathKey": key, "resName": "%s.png" % nm,
                   "abName": sp_item.get("assetBundleName"), "prefabName": "",
                   "hashCode": code, "packing": False, "hasCodes": []}
        added_rows.append(new_row)
        by_key[norm(key)] = (sp_item, new_row)
        tgt_row = tgt_by_stem[st][0][1]
        tgt_row["hasCodes"] = [code]
        filled.append((tgt_row.get("pathKey"), key, code))

    sp_item.setdefault("assetAllRes", [])
    sp_item["assetAllRes"].extend(added_rows)

    log("补精灵行 %d 条；填 prefab hasCodes %d 条" % (len(added_rows), len(filled)))
    for pk, key, c in filled[:5]:
        log("   %s <- [%d]  (%s)" % (pk, c, key))
    codes = [r["hashCode"] for r in added_rows]
    if len(set(codes)) != len(codes) or 0 in codes:
        raise SystemExit("新码不唯一或含 0：%s" % codes)
    log("新码范围 %d..%d，共 %d 个，全表唯一且非 0"
        % (min(codes), max(codes), len(codes)))

    # ---- 5) 只动预期字段（写盘前自检）
    before_flat = _flat_items(before)
    after_flat = _flat_items(lists)
    if len(before_flat) != len(after_flat):
        raise SystemExit("条目数变化 %d -> %d" % (len(before_flat), len(after_flat)))
    changed = 0
    total_new = 0
    for (bl, b_it), (al, a_it) in zip(before_flat, after_flat):
        bab = b_it.get("assetBundleName")
        aab = a_it.get("assetBundleName")
        if (bl, bab) != (al, aab):
            raise SystemExit("条目顺序变化: %s/%s -> %s/%s" % (bl, bab, al, aab))
        old_rows = b_it.get("assetAllRes") or []
        new_rows = a_it.get("assetAllRes") or []
        if len(new_rows) < len(old_rows):
            raise SystemExit("%s/%s 行数减少 %d -> %d"
                             % (al, aab, len(old_rows), len(new_rows)))
        extra = new_rows[len(old_rows):]
        if extra:
            if not (aab == sp_item.get("assetBundleName")
                    and bl == al == "Base"):
                raise SystemExit("新增行出现在非 sprites_ui 条目：%s/%s" % (al, aab))
            total_new += len(extra)
            for j, r in enumerate(extra):
                if r != added_rows[j]:
                    raise SystemExit("新增行内容不符 @%d: %r" % (j, r))
        for i, (old, r) in enumerate(zip(old_rows, new_rows)):
            if old == r:
                continue
            keys = set(old) | set(r)
            diff_keys = {k for k in keys if old.get(k) != r.get(k)}
            if diff_keys != {"hasCodes"} or old.get("hasCodes") != [] \
                    or len(r["hasCodes"]) != 1:
                raise SystemExit("非预期字段改动 %s/%s @%d %s: %s"
                                 % (al, aab, i, r.get("pathKey"), sorted(diff_keys)))
            changed += 1
    if changed != len(filled):
        raise SystemExit("改动的 hasCodes 行数 %d != %d" % (changed, len(filled)))
    if total_new != len(added_rows):
        raise SystemExit("新增行数 %d != %d" % (total_new, len(added_rows)))
    log("字段自检：改动 %d 行，全部仅 hasCodes（[] -> [code]）；新增 %d 行"
        % (changed, len(added_rows)))

    # ---- 6) resVison
    old_v = sc.get("resVison")
    if a.res_vison:
        sc["resVison"] = a.res_vison
    else:
        sc["resVison"] = str(int(old_v) + 1)
    log("resVison: %s -> %s" % (old_v, sc["resVison"]))

    if a.dry:
        log("dry run：未写文件")
        return
    if not a.out:
        raise SystemExit("需要 --out（非 dry 时）")

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    log("rebuilt raw: %d -> %d bytes" % (len(raw), len(new_raw)))
    target_obj.set_raw_data(new_raw)
    out = Path(a.out)
    out.write_bytes(env.file.save(packer="lz4"))
    log("-> %s (%d bytes)" % (out, out.stat().st_size))


def _flat_items(lists):
    """按清单序列化顺序展开 (list, ab_item)。"""
    out = []
    for lst in ("passivity", "Base", "Add", "JP", "CN"):
        for it in lists.get(lst) or []:
            out.append((lst, it))
    return out


if __name__ == "__main__":
    main()
