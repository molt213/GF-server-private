"""给融合势力人形「缇」(Teal)/「白烨戈」(Beluga) 的 Guns 皮肤 prefab 行补跨包依赖码，
并补上「包里有、清单没有」的被引用精灵行；顺带补 Beluga spine 的同源空码。

背景（证据链，2026-10-13）：
- 客户端按 ResData 资产行的 `hasCodes` 预加载依赖包（见 fix_cardbg_hascodes.py /
  fix_spine_hascodes.py 的定案）。logcat 实证：正常单位成对加载 base 包 + _1 包
  （charactergagerswimwear → charactergagerswimwear1），而缇/白烨戈只加载了
  character_teal_1 / character_beluga_1，character_teal / character_beluga /
  character_m16a1_boss 一次都没被加载 → 跨包 Sprite PPtr 解为 null（画白剪影）。
- 这 6 行（Teal_1_big/small、Beluga_big/small、Beluga_1_big/small）是本地移植自补行，
  hasCodes 全空，且它们跨包引用的精灵在清单里没有行：
  * Teal_1_big/small  → character_teal 包里的 Sprite pic_Teal_LL_1 / pic_Teal_SS_1
  * Beluga_big/small  → character_m16a1_boss 包里的 Sprite pic_M16A1_Boss_LL / _SS
                         + 本包 Sprite pic_Beluga_LL / pic_Beluga_SS
  * Beluga_1_big/small → character_beluga 包里的 Sprite pic_Beluga_LL_1 / pic_Beluga_SS_1
                         + character_m16a1_boss 包里的 Sprite pic_M16A1_Boss_LL_1 / _SS_1
- 官方同类行全部带码（对照）：
  * character_teal 的 Teal_big.prefab        hasCodes=[422900]（pic_Teal_LL.png，同包）
  * character_m16a1_boss 的 M16A1_Boss_big.prefab  hasCodes=[448298]（pic_M16A1_Boss_LL.png）
  * character_m16a1_boss_1 的 M16A1_Boss_1_big.prefab hasCodes=[448302]
    （pic_M16A1_Boss_LL_1.png，落在依赖包 character_m16a1_boss）
  * character_teal_spine 的 Teal_SkeletonData.asset hasCodes=[414432, 414434, 414436,
    414438, 414066, 414440]；resource_spine 的 Teal.prefab 有 14 个码
    （Beluga 的对应行全空 → 同源隐患，按兄弟行逐码映射补）

本工具做三件事（只改清单壳，不碰 .ab）：
 1) 给 6 个目标 prefab 行补 hasCodes：每个码都从清单里按「依赖包 + 精灵对象名」查行，
    并逐项核对落包（行的 assetBundleName == 依赖包）；同时核对目标包 m_Dependencies
    确实声明了该依赖包、且 prefab 的 MonoBehaviour 原始字节里确实引用了该精灵的 pathID。
 2) 「包里有、清单没有」的被引用精灵补 assetAllRes 行（resName = 对象名 + 扩展名，
    pathKey 目录段沿用官方兄弟行大小写，hashCode 取 max+1 起的新号）。
 3) Beluga spine 的空 hasCodes 行 + resource_spine/Beluga.prefab 按官方兄弟行（Teal）
    逐码映射补（模板码 -> 资产名 -> 名称里 Teal 换 Beluga -> 目标码；查不到资产的共享码
    原样保留；模板本身为空的叶子行跳过）。

用法：
  python fix_guns_hascodes.py [--shell <ResConfigLocal>] [--res-vison N] [--dry]
        [--no-refcheck]
默认就地写 --shell（先备份 <shell>.pre_gunsfix.bak），resVison 默认 +1。
"""
import argparse
import os
import shutil
import struct
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)                       # .../gfserver
BUNDLES = os.path.join(ROOT, "server", "data", "cdn", "android3060")
SHELL = os.path.join(ROOT, "server", "data", "cdn", "ResConfigLocal")

norm = tm.norm

# 目标 prefab 行 -> [(依赖包, 精灵对象名, 扩展名, 目录大小写参照行 pathKey)]
# 参照行取「该精灵所在包的官方同目录行」：Teal/M16A1_Boss 直接有 Pic 行；
# Beluga 的 Pic 行还不存在，用同单位 Spine 行定 unit 目录，pic 段大小写从全清单学。
TEAL_PIC_REF = "Assets/Characters/Teal/Pic/pic_Teal_LL.png"
M16A1_PIC_REF = "Assets/Characters/M16A1_Boss/Pic/pic_M16A1_Boss_LL.png"
BELUGA_DIR_REF = "Assets/Characters/Beluga/Spine/Beluga.png"

GUNS = [
    ("Assets/Resources/DaBao/Pics/Guns/Teal_1/Teal_1_big.prefab",
     [("character_teal", "pic_Teal_LL_1", "png", TEAL_PIC_REF)]),
    ("Assets/Resources/DaBao/Pics/Guns/Teal_1/Teal_1_small.prefab",
     [("character_teal", "pic_Teal_SS_1", "png", TEAL_PIC_REF)]),
    ("Assets/Resources/DaBao/Pics/Guns/Beluga/Beluga_big.prefab",
     [("character_beluga", "pic_Beluga_LL", "png", BELUGA_DIR_REF),
      ("character_m16a1_boss", "pic_M16A1_Boss_LL", "png", M16A1_PIC_REF)]),
    ("Assets/Resources/DaBao/Pics/Guns/Beluga/Beluga_small.prefab",
     [("character_beluga", "pic_Beluga_SS", "png", BELUGA_DIR_REF),
      ("character_m16a1_boss", "pic_M16A1_Boss_SS", "png", M16A1_PIC_REF)]),
    ("Assets/Resources/DaBao/Pics/Guns/Beluga_1/Beluga_1_big.prefab",
     [("character_beluga", "pic_Beluga_LL_1", "png", BELUGA_DIR_REF),
      ("character_m16a1_boss", "pic_M16A1_Boss_LL_1", "png", M16A1_PIC_REF)]),
    ("Assets/Resources/DaBao/Pics/Guns/Beluga_1/Beluga_1_small.prefab",
     [("character_beluga", "pic_Beluga_SS_1", "png", BELUGA_DIR_REF),
      ("character_m16a1_boss", "pic_M16A1_Boss_SS_1", "png", M16A1_PIC_REF)]),
]

# spine 兄弟行映射：(目标行, 模板行, 模板 token, 目标 token)
SPINE_PAIRS = [
    ("Assets/Resources/DaBao/Spine/Beluga.prefab",
     "Assets/Resources/DaBao/Spine/Teal.prefab", "Teal", "Beluga"),
    ("Assets/Characters/Beluga/Spine/Beluga_SkeletonData.asset",
     "Assets/Characters/Teal/Spine/Teal_SkeletonData.asset", "Teal", "Beluga"),
    ("Assets/Characters/Beluga/Spine/Beluga_Atlas.asset",
     "Assets/Characters/Teal/Spine/Teal_Atlas.asset", "Teal", "Beluga"),
    ("Assets/Characters/Beluga/Spine/Beluga_Material.mat",
     "Assets/Characters/Teal/Spine/Teal_Material.mat", "Teal", "Beluga"),
    ("Assets/Characters/Beluga/Spine/Beluga.atlas.txt",
     "Assets/Characters/Teal/Spine/Teal.atlas.txt", "Teal", "Beluga"),
    ("Assets/Characters/Beluga/Spine/Beluga.png",
     "Assets/Characters/Teal/Spine/Teal.png", "Teal", "Beluga"),
    ("Assets/Characters/Beluga/Spine/Beluga.skel.bytes",
     "Assets/Characters/Teal/Spine/Teal.skel.bytes", "Teal", "Beluga"),
]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def find_bundle_file(ab_name):
    """在 android3060 目录里按后缀找包文件（与 fix_cardbg_hascodes 同口径）。"""
    want = norm(ab_name)
    hits = []
    for fn in sorted(os.listdir(BUNDLES)):
        if fn.endswith(".ab") and norm(fn[:-3]).endswith(want):
            hits.append(os.path.join(BUNDLES, fn))
    return hits[0] if len(hits) == 1 else None


def load_shell_raw(path):
    """取 ResData 原始字节；重建过的壳没有 TypeTree，退化到唯一 MonoBehaviour。"""
    env = UnityPy.load(str(path))
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                return env, o, o.get_raw_data()
        except Exception:
            continue
    if len(monos) == 1:
        return env, monos[0], monos[0].get_raw_data()
    raise SystemExit("shell 里没有 ResData MonoBehaviour: %s" % path)


def bundle_objects(bundle_name, want_types=("Sprite", "Texture2D")):
    """包内对象 (pathID -> "类型:名字") + 容器键 (pathID -> 容器路径)。"""
    path = find_bundle_file(bundle_name)
    if not path:
        return None, None
    env = UnityPy.load(path)
    objs, cont = {}, {}
    for o in env.objects:
        if o.type.name == "AssetBundle":
            try:
                for p, i in (getattr(o.read(), "m_Container", None) or []):
                    a = getattr(i, "asset", None)
                    cont[getattr(a, "m_PathID", None)] = p
            except Exception:
                pass
        if o.type.name in want_types:
            try:
                objs[o.path_id] = "%s:%s" % (o.type.name, o.read().m_Name)
            except Exception:
                pass
    del env
    return objs, cont


def bundle_deps(bundle_name):
    path = find_bundle_file(bundle_name)
    if not path:
        return None
    env = UnityPy.load(path)
    deps = None
    for o in env.objects:
        if o.type.name == "AssetBundle":
            try:
                deps = list(getattr(o.read(), "m_Dependencies", None) or [])
            except Exception:
                deps = []
            break
    del env
    return deps


def prefab_ext_sprite_refs(bundle_name, go_names, dep_maps):
    """扫 prefab 的 MonoBehaviour 原始字节，返回引用到的精灵 (包名, 精灵名) 集合。

    dep_maps: {包名: {pathID: "类型:名字"}}（含目标包自身，用于 fid=0 的同包引用）；
    PPtr 原始布局 = i32 fileID + i64 pathID，fileID==0 为同包引用。
    """
    path = find_bundle_file(bundle_name)
    if not path:
        return None
    env = UnityPy.load(path)
    want = set(go_names)
    mono_ids = set()
    for o in env.objects:
        if o.type.name != "GameObject":
            continue
        try:
            d = o.read()
        except Exception:
            continue
        if d.m_Name not in want:
            continue
        for c in d.m_Components:
            try:
                cp = c.read()
            except Exception:
                continue
            if type(cp).__name__ == "MonoBehaviour":
                mono_ids.add(c.path_id)
    found = set()
    for o in env.objects:
        if o.type.name != "MonoBehaviour" or o.path_id not in mono_ids:
            continue
        raw = o.get_raw_data()
        for off in range(0, len(raw) - 12):
            fid = struct.unpack_from("<i", raw, off)[0]
            pid = struct.unpack_from("<q", raw, off + 4)[0]
            if fid != 0:
                for dep, m in dep_maps.items():
                    if dep == bundle_name:
                        continue
                    nm = m.get(pid)
                    if nm and nm.startswith("Sprite:"):
                        found.add((dep, nm.split(":", 1)[1]))
            else:
                nm = (dep_maps.get(bundle_name) or {}).get(pid)
                if nm and nm.startswith("Sprite:"):
                    found.add((bundle_name, nm.split(":", 1)[1]))
    del env
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shell", default=SHELL)
    ap.add_argument("--res-vison", help="覆盖 resVison（默认 +1）")
    ap.add_argument("--dry", action="store_true", help="只打印计划，不写文件")
    ap.add_argument("--no-refcheck", action="store_true",
                    help="跳过「prefab 是否真的引用该精灵」的字节级核对")
    a = ap.parse_args()

    shell = Path(a.shell)
    env, obj, raw = load_shell_raw(shell)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    log("resVison(前) = %s；Base=%d Add=%d" % (sc.get("resVison"),
                                               len(lists["Base"]), len(lists["Add"])))

    items = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            items.append(it)
    rows = []
    for it in items:
        for r in it.get("assetAllRes") or []:
            rows.append((it, r))
    by_key = {}
    for it, r in rows:
        by_key.setdefault(norm(r.get("pathKey") or ""), (it, r))
    entry_by_ab = {}
    for it in items:
        entry_by_ab.setdefault(norm(it.get("assetBundleName") or ""), it)
    code2row = {}
    mx = 0
    for it, r in rows:
        c = int(r.get("hashCode") or 0)
        mx = max(mx, c)
        if c:
            code2row.setdefault(c, (it, r))
    log("现有资产行 %d 条，max hashCode=%d" % (len(rows), mx))

    # 目录段官方大小写：同段多种写法时优先首字母大写的写法，再取出现最多的
    seg_cnt = {}
    for it, r in rows:
        for seg in (r.get("pathKey") or "").split("/"):
            seg_cnt.setdefault(seg.lower(), {})
            seg_cnt[seg.lower()][seg] = seg_cnt[seg.lower()].get(seg, 0) + 1

    def seg_case_of(seg_low):
        variants = seg_cnt.get(seg_low) or {}
        if not variants:
            return None
        upper = {k: v for k, v in variants.items() if k[:1].isupper()}
        pool = upper or variants
        return sorted(pool.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    pic_seg = seg_case_of("pic")
    log("pic 段官方大小写 = %r（分布 %s）" % (pic_seg, seg_cnt.get("pic")))

    def dir_for(ref_key, want="Pic"):
        d = ref_key.rsplit("/", 1)[0]
        if d.rsplit("/", 1)[-1].lower() == want.lower():
            return d
        return d.rsplit("/", 1)[0] + "/" + (seg_case_of(want.lower()) or want)

    def dep_maps_for(deps):
        out = {}
        for dep in deps:
            objs, _cont = bundle_objects(dep)
            out[dep] = objs or {}
        return out

    # ---------------------------------------------------------------- 1) Guns
    added_rows = []          # (dep_entry, row_dict)
    changed = []             # (pathKey, [codes])
    skipped = []
    next_code = mx + 1
    for tgt_key, deps in GUNS:
        trow = by_key.get(norm(tgt_key))
        if trow is None:
            skipped.append((tgt_key, "目标行不在清单"))
            continue
        tit, trow_r = trow
        if trow_r.get("hasCodes"):
            skipped.append((tgt_key, "已有 %d 个码" % len(trow_r["hasCodes"])))
            continue
        tgt_bundle = tit.get("assetBundleName") or ""
        # 目标包必须声明这些依赖包（同包引用不算跨包）
        tgt_deps = bundle_deps(tgt_bundle)
        if tgt_deps is None:
            skipped.append((tgt_key, "找不到目标包文件 %s" % tgt_bundle))
            continue
        refs = None
        if not a.no_refcheck:
            refs = prefab_ext_sprite_refs(
                tgt_bundle, [tgt_key.rsplit("/", 1)[-1][:-7]],
                dep_maps_for([tgt_bundle] + [d for d, _n, _e, _r in deps]))
            log("  %s prefab 字节扫到的精灵引用：%s"
                % (tgt_key.rsplit("/", 1)[-1], sorted(refs) if refs is not None else None))
        codes = []
        for dep, sp_name, ext, dir_ref in deps:
            same_pkg = norm(dep) == norm(tgt_bundle)
            if not same_pkg and norm(dep) not in [norm(x) for x in tgt_deps]:
                log("  %s: %s 的依赖里没有 %s -> 跳过该码" % (tgt_key, tgt_bundle, dep))
                continue
            if refs is not None and (dep, sp_name) not in refs:
                log("  %s: prefab 字节里没扫到引用 %s/%s -> 跳过该码"
                    % (tgt_key, dep, sp_name))
                continue
            objs, cont = bundle_objects(dep)
            if objs is None:
                log("  %s: 找不到依赖包文件 %s -> 跳过该码" % (tgt_key, dep))
                continue
            in_bundle = any(v == "Sprite:" + sp_name for v in objs.values())
            if not in_bundle:
                log("  %s: %s 包里没有 Sprite %s -> 跳过该码" % (tgt_key, dep, sp_name))
                continue
            dir_case = dir_for(dir_ref)
            key = "%s/%s.%s" % (dir_case, sp_name, ext)
            hit = by_key.get(norm(key))
            if hit is None:
                dep_entry = entry_by_ab.get(norm(dep))
                if dep_entry is None:
                    log("  %s: 清单里没有 %s 条目，无法补精灵行" % (tgt_key, dep))
                    continue
                code = next_code
                next_code += 1
                new_row = {"pathKey": key, "resName": "%s.%s" % (sp_name, ext),
                           "abName": dep_entry.get("assetBundleName"),
                           "prefabName": "", "hashCode": code,
                           "packing": False, "hasCodes": []}
                added_rows.append((dep_entry, new_row))
                by_key[norm(key)] = (dep_entry, new_row)
                code2row[code] = (dep_entry, new_row)
                log("  补行 [%s] %s code=%d (resName=%s)"
                    % (dep, key, code, new_row["resName"]))
            else:
                code = int(hit[1].get("hashCode") or 0)
                if not code:
                    log("  %s: 精灵行 %s 没有 hashCode -> 跳过该码" % (tgt_key, key))
                    continue
            # 落包核对：码所在行的 assetBundleName 必须就是依赖包
            row_ab = by_key[norm(key)][0].get("assetBundleName")
            if norm(row_ab) != norm(dep):
                log("  %s: 码 %d 落在 %s（期望 %s）-> 不用该码"
                    % (tgt_key, code, row_ab, dep))
                continue
            log("  码 %d -> [%s] %s（落包核对 OK）" % (code, row_ab, key))
            codes.append(code)
        if not codes:
            skipped.append((tgt_key, "没有任何可核对的依赖码"))
            continue
        changed.append((tgt_key, codes))
        if not a.dry:
            trow_r["hasCodes"] = codes

    # ---------------------------------------------------------------- 2) spine
    code2asset, name2rows = {}, {}
    for it, r in rows:
        c = int(r.get("hashCode") or 0)
        nm = r.get("pathKey") or ""
        if not c or not nm:
            continue
        stem = nm.rsplit("/", 1)[-1]
        code2asset.setdefault(c, (it.get("assetBundleName"), stem))
        name2rows.setdefault(stem.lower(), []).append((it.get("assetBundleName"), c))

    def map_codes(tpl_codes, tpl_token, tgt_token):
        out, notes = [], []
        for c in tpl_codes:
            hit = code2asset.get(int(c))
            if hit and tpl_token in hit[1]:
                sib_bundle, stem = hit
                tname = stem.replace(tpl_token, tgt_token)
                want_bundle = sib_bundle.replace(tpl_token, tgt_token)
                cands = name2rows.get(tname.lower()) or []
                pick = None
                for bn, tc in cands:
                    if norm(bn) == norm(want_bundle):
                        pick = tc
                        break
                if pick is None and cands:
                    pick = cands[0][1]
                if pick is None:
                    return None, "目标资产 %s 不在清单" % tname
                out.append(pick)
                notes.append("%d->%d (%s)" % (c, pick, tname))
            else:
                out.append(int(c))
                notes.append("%d(共享码，原样保留)" % c)
        return out, notes

    spine_changed = []
    for tgt, tpl, tpl_token, tgt_token in SPINE_PAIRS:
        trow = by_key.get(norm(tgt))
        prow = by_key.get(norm(tpl))
        if trow is None or prow is None:
            log("spine skip %s（目标或模板行不在清单）" % tgt)
            continue
        if trow[1].get("hasCodes"):
            log("spine skip %s（已有 %d 个码）" % (tgt, len(trow[1]["hasCodes"])))
            continue
        tpl_codes = [int(c) for c in (prow[1].get("hasCodes") or [])]
        if not tpl_codes:
            log("spine skip %s（模板 %s 也没有码——官方叶子行本就为空）" % (tgt, tpl))
            continue
        new_codes, notes = map_codes(tpl_codes, tpl_token, tgt_token)
        if new_codes is None:
            log("spine skip %s（%s）" % (tgt, notes))
            continue
        for c in new_codes:
            hit = code2row.get(int(c))
            land = hit[0].get("assetBundleName") if hit else "<非资产行>"
            log("  spine 码 %d -> %s" % (c, land))
        log("spine FIX %s <- %s\n     %s" % (tgt, tpl, new_codes))
        spine_changed.append((tgt, new_codes))
        if not a.dry:
            trow[1]["hasCodes"] = new_codes

    # ---------------------------------------------------------------- 汇总
    log("")
    log("新增精灵行 %d 条：" % len(added_rows))
    for _e, r in added_rows:
        log("   %s code=%s" % (r["pathKey"], r["hashCode"]))
    log("Guns 填码 %d 行：" % len(changed))
    for k, c in changed:
        log("   %s <- %s" % (k, c))
    log("spine 填码 %d 行：" % len(spine_changed))
    for k, c in spine_changed:
        log("   %s <- %s" % (k, c))
    for k, why in skipped:
        log("skip %s（%s）" % (k, why))

    if a.dry:
        log("--dry：不落盘")
        del env
        return
    if not added_rows and not changed and not spine_changed:
        log("无需写文件")
        del env
        return

    if added_rows:
        for dep_entry, new_row in added_rows:
            dep_entry.setdefault("assetAllRes", [])
            dep_entry["assetAllRes"].append(new_row)

    if a.res_vison:
        sc["resVison"] = str(a.res_vison)
    else:
        sc["resVison"] = str(int(sc["resVison"]) + 1)
    log("resVison(后) = %s" % sc["resVison"])

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    obj.set_raw_data(new_raw)
    data = env.file.save(packer="lz4")
    del env                                        # 先释放句柄再就地写
    bak = shell.with_name(shell.name + ".pre_gunsfix.bak")
    shutil.copyfile(shell, bak)
    shell.write_bytes(data)
    log("已写 %s（备份 %s，%d bytes）" % (shell, bak, len(data)))


if __name__ == "__main__":
    main()
