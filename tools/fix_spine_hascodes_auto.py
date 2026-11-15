"""给 /DaBao/Spine/*.prefab 里 hasCodes 为空的行自动补依赖资产码。

背景（2026-11-02 定案，见 fix_spine_hascodes.py / fix_guns_hascodes.py）：
- 客户端按资源清单每一资产行的 `hasCodes`（跨包依赖资产码）预加载依赖包。
- `Assets/Resources/DaBao/Spine/<CODE>.prefab` 的 hasCodes 为空时，客户端不会加载
  `character_<code>_spine.ab`，prefab 里 MeshRenderer/SkeletonData 的 PPtr 解成 null
  → GunStateExtraInfoController.Extra 抛 NullReferenceException → InitData 中断。

本工具（不改老工具）：
 1) 先看官方清单 tools/resdata_mono.bin 的同名 pathKey 行：官方 hasCodes 非空就照抄。
 2) 官方没有/为空时，从清单里已知正常的 spine prefab 行取模板，
    逐码映射（模板码 -> 资产名 -> 把模板枪名 token 换成目标枪名 -> 查目标码；
    查不到资产的共享码原样保留），并逐码核对落包：
    枪专属码所在行的 assetBundleName 必须等于目标 `character_<code>_spine`。
 3) 映射结果还要过结构校验：专属码的资产名集合必须等于目标包里该角色/该 R 组
    的 spine 资产集合；共享码必须与模板同角色（基础行 8 个动画码 / R 行 414066）。
 4) 写盘前做硬门槛自校验：用同一套 derive() 把 MartiniHenry 自己当目标反推，
    结果必须与它现有 hasCodes 完全一致（同样的码、同样的顺序）；不一致就不写盘。

复用：
 - trim_manifest.py 的 parse / serialize / norm；
 - fix_spine_hascodes.py 的 load_shell_raw，以及其 code2asset/name2rows 构法与
   map_codes 逐码映射逻辑（该函数定义在 main() 内，无法 import，这里按同口径复刻）；
 - fix_guns_hascodes.py 的「码的落包核对」写法（码所在行 bundle 必须等于期望包）。

用法：
  python fix_spine_hascodes_auto.py [--shell <ResConfigLocal>] [--official <bin>]
        [--res-vison N] [--dry]
默认就地写 --shell，写前备份 ResConfigLocal.pre_spineauto.bak，resVison 默认 +1。
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402
from fix_spine_hascodes import load_shell_raw  # noqa: E402

ROOT = os.path.dirname(BASE)                       # .../gfserver
CDN = os.path.join(ROOT, "server", "data", "cdn")
SHELL = os.path.join(CDN, "ResConfigLocal")
OFFICIAL = os.path.join(BASE, "resdata_mono.bin")
BACKUP_NAME = "ResConfigLocal.pre_spineauto.bak"

norm = tm.norm

SPINE_DIR = "/DaBao/Spine/"
PREFAB_EXT = ".prefab"
BUNDLES = os.path.join(CDN, "android3060")

# spine 资产集的 6 个固定角色（<token> 为枪名/皮肤名）
SPINE_SUFFIXES = (".atlas.txt", ".png", ".skel.bytes",
                  "_Atlas.asset", "_Material.mat", "_SkeletonData.asset")

# 共享动画码（asset_animation）：controller + 6 个 clip + 414066
SHARED_ANIM = [414034, 414036, 414038, 414040, 414042, 414044, 414046, 414066]
SHARED_R = [414066]

# 模板行：(pathKey, 模板 token, 是否 R 行)
#   MartiniHenry / M1895_10507 是已知正常的基础行（6 专属 + 8 共享）；
#   R_MartiniHenry 是「R 组不完整」（只有 R skeleton/skel）的已知正常 R 行；
#   R_M1895_10507 是「R 组完整」（6 个 R 资产）的已知正常 R 行。
TEMPLATES = (
    ("Assets/Resources/DaBao/Spine/MartiniHenry.prefab", "MartiniHenry", False),
    ("Assets/Resources/DaBao/Spine/M1895_10507.prefab", "M1895_10507", False),
    ("Assets/Resources/DaBao/Spine/R_MartiniHenry.prefab", "MartiniHenry", True),
    ("Assets/Resources/DaBao/Spine/R_M1895_10507.prefab", "M1895_10507", True),
)

SELF_CHECK = [
    ("Assets/Resources/DaBao/Spine/MartiniHenry.prefab", "MartiniHenry", False),
    ("Assets/Resources/DaBao/Spine/M1895_10507.prefab", "M1895_10507", False),
]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 清单索引
def build_index(lists):
    rows = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                rows.append((it, r))
    by_key = {}
    by_bundle = {}
    code2asset = {}
    name2rows = {}
    code2row = {}
    for it in lists["Base"] + lists["Add"]:
        by_bundle.setdefault(norm(it.get("assetBundleName") or ""), it)
    for it, r in rows:
        pk = r.get("pathKey") or ""
        if pk:
            by_key.setdefault(norm(pk), (it, r))
        c = int(r.get("hashCode") or 0)
        if not c or not pk:
            continue
        stem = pk.rsplit("/", 1)[-1]
        abn = it.get("assetBundleName")
        code2asset.setdefault(c, (abn, stem))
        name2rows.setdefault(stem.lower(), []).append((abn, c))
        code2row.setdefault(c, (it, r))
    return {"rows": rows, "by_key": by_key, "by_bundle": by_bundle,
            "code2asset": code2asset, "name2rows": name2rows,
            "code2row": code2row}


def bundle_assets(idx, bundle_name):
    it = idx["by_bundle"].get(norm(bundle_name))
    if it is None:
        return None
    return [r["pathKey"].rsplit("/", 1)[-1] for r in it.get("assetAllRes") or []]


_ANIM_CACHE = None


def prefab_animator_index():
    """resource_spine(_add) 里每个 prefab GameObject 是否带 Animator。

    hasCodes 的共享动画码（BattleMember.controller + 6 个 clip + 414066）只在
    prefab 带 Animator 时出现；没有 Animator 的已知正常行只有 414066。
    这里按包内真实组件判定，避免给装饰/NPC 行多塞 7 个用不到的码。
    """
    global _ANIM_CACHE
    if _ANIM_CACHE is not None:
        return _ANIM_CACHE
    out = {}
    if os.path.isdir(BUNDLES):
        files = [fn for fn in os.listdir(BUNDLES) if fn.lower().endswith(".ab")]
        for bn in ("resource_spine", "resource_spine_add"):
            hits = [fn for fn in files if norm(fn[:-3]).endswith(norm(bn))]
            if len(hits) != 1:
                continue
            env = UnityPy.load(os.path.join(BUNDLES, hits[0]))
            for o in env.objects:
                if o.type.name != "GameObject":
                    continue
                try:
                    d = o.read()
                except Exception:
                    continue
                has = any(c.type.name == "Animator" for c in d.m_Components)
                out[d.m_Name] = out.get(d.m_Name, False) or has
            del env
    _ANIM_CACHE = out
    return out


def canonical(token, r=False):
    return [("R" + token + s) if r else (token + s) for s in SPINE_SUFFIXES]


def expected_specific(token, assets, is_r):
    """目标行应覆盖的专属资产名（小写）。

    基础行：<token> 的 6 个固定 spine 资产。
    R 行：R 组 6 个资产齐全时取 R 组；只有 R skeleton/skel 时取
          R skeleton/skel + 基础组的 atlas/png/_Atlas/_Material
          （与 R_MartiniHenry 这类已知正常行一致）。
    """
    alow = {a.lower(): a for a in assets}
    base = [alow[p.lower()] for p in canonical(token) if p.lower() in alow]
    rset = [alow[p.lower()] for p in canonical(token, r=True) if p.lower() in alow]
    if not is_r:
        return {a.lower() for a in base}
    if all(p.lower() in alow for p in canonical(token, r=True)):
        return {a.lower() for a in rset}
    keep = [a for a in base
            if not a.lower().endswith("_skeletondata.asset")
            and not a.lower().endswith(".skel.bytes")]
    return {a.lower() for a in rset + keep}


# ---------------------------------------------------------------- 逐码映射
def map_codes(idx, tpl_codes, tpl_token, tgt_token):
    """fix_spine_hascodes.map_codes 同口径：模板码 -> 资产名 -> 换 token -> 目标码。

    模板码的资产名不含 tpl_token 的视为共享码，原样保留。
    返回 (codes, err)。
    """
    code2asset = idx["code2asset"]
    name2rows = idx["name2rows"]
    out = []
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
        else:
            out.append(int(c))
    return out, None


def resolve_landing(idx, code, src_code, tpl_token, tgt_token, want_bundle):
    """码的落包核对 + 同名资产纠偏。

    规则同 fix_guns_hascodes：码所在行的 assetBundleName 必须等于期望包。
    若 map_codes 因同名资产（如 HTI.png 也存在于 icon 包）选错，则按
    「模板资产名换 token」在目标包里重新找唯一候选。
    """
    code2row = idx["code2row"]
    hit = code2row.get(int(code))
    if hit and norm(hit[0].get("assetBundleName") or "") == norm(want_bundle):
        return int(code), None
    src = idx["code2asset"].get(int(src_code))
    if not src or tpl_token not in src[1]:
        # 共享码：模板资产名里没有枪名 token，原样保留（不要求落在目标包）
        return int(code), None
    tname = src[1].replace(tpl_token, tgt_token)
    cands = idx["name2rows"].get(tname.lower()) or []
    pick = None
    for bn, tc in cands:
        if norm(bn) == norm(want_bundle):
            pick = tc
            break
    if pick is None:
        return None, "目标资产 %s 不在 %s" % (tname, want_bundle)
    return pick, None


def derive(idx, target_row, templates):
    """给一个空 hasCodes 的目标行推码。返回 (codes, landing, err)。"""
    pk = target_row.get("pathKey") or ""
    stem = pk.rsplit("/", 1)[-1][:-len(PREFAB_EXT)]
    is_r = stem.startswith("R_")
    token = stem[2:] if is_r else stem
    if not token:
        return None, None, "无法从文件名取枪名 token"
    want_bundle = "character_%s_spine" % norm(token)
    assets = bundle_assets(idx, want_bundle)
    if assets is None:
        return None, None, "清单里没有目标包 %s" % want_bundle
    exp = expected_specific(token, assets, is_r)
    if not exp:
        return None, None, "目标包 %s 里没有可识别的 spine 资产" % want_bundle

    reasons = []
    for tpl_key, tpl_token, tpl_is_r in templates:
        if tpl_is_r != is_r:
            continue
        hit = idx["by_key"].get(norm(tpl_key))
        if hit is None:
            reasons.append("%s 不在清单" % tpl_key)
            continue
        tpl_codes = [int(c) for c in (hit[1].get("hasCodes") or [])]
        if not tpl_codes:
            reasons.append("%s 模板本身无码" % tpl_key)
            continue
        out, err = map_codes(idx, tpl_codes, tpl_token, token)
        if out is None:
            reasons.append("%s: %s" % (tpl_key.rsplit("/", 1)[-1], err))
            continue
        # 逐码落包核对（含同名资产纠偏）
        bad = None
        for i, c in enumerate(out):
            fixed, err = resolve_landing(idx, c, tpl_codes[i], tpl_token, token,
                                         want_bundle)
            if err:
                bad = "%s: %s" % (tpl_key.rsplit("/", 1)[-1], err)
                break
            out[i] = fixed
        if bad:
            reasons.append(bad)
            continue
        spec_codes = []
        spec = []
        shared = []
        land = []
        for c in out:
            h = idx["code2row"].get(int(c))
            if h and norm(h[0].get("assetBundleName") or "") == norm(want_bundle):
                spec_codes.append(int(c))
                spec.append(h[1]["pathKey"].rsplit("/", 1)[-1])
                land.append((int(c), h[0].get("assetBundleName"),
                             h[1]["pathKey"]))
            else:
                shared.append(int(c))
                land.append((int(c),
                             h[0].get("assetBundleName") if h else "<清单外>",
                             h[1]["pathKey"] if h else ""))
        got = {s.lower() for s in spec}
        if got != exp:
            reasons.append("%s: 专属集合不符 got=%s exp=%s"
                           % (tpl_key.rsplit("/", 1)[-1], sorted(got),
                              sorted(exp)))
            continue
        # 共享码按 prefab 实际是否带 Animator 定：带 -> 8 个动画码；不带 -> 414066
        has_anim = prefab_animator_index().get(stem)
        if has_anim is None:
            has_anim = not is_r          # 查不到 prefab 时退回角色默认
        want_shared = SHARED_ANIM if has_anim else SHARED_R
        if set(shared) != set(want_shared):
            cur = set(shared)
            if cur == set(SHARED_ANIM) and set(want_shared) == set(SHARED_R):
                drop = set(SHARED_ANIM) - set(SHARED_R)
                out = [c for c in out if int(c) not in drop]
            elif cur == set(SHARED_R) and set(want_shared) == set(SHARED_ANIM):
                pos = out.index(414066)
                out = out[:pos] + list(SHARED_ANIM) + out[pos + 1:]
            else:
                reasons.append("%s: 共享码不符 %s"
                               % (tpl_key.rsplit("/", 1)[-1], shared))
                continue
            shared = [int(c) for c in out if int(c) not in set(spec_codes)]
            land = []
            for c in out:
                h = idx["code2row"].get(int(c))
                land.append((int(c),
                             h[0].get("assetBundleName") if h else "<清单外>",
                             h[1]["pathKey"] if h else ""))
        if set(shared) != set(want_shared) or len(shared) != len(want_shared):
            reasons.append("%s: 共享码不符 %s" % (tpl_key.rsplit("/", 1)[-1],
                                                 shared))
            continue
        return out, land, None
    return None, None, "；".join(reasons[:3]) if reasons else "没有同角色模板"


def self_check(idx, templates):
    """硬门槛：把已知正常枪自己当目标，用同一套 derive() 反推，逐码比对。

    主检查 MartiniHenry：直接走正式目标的模板规则（TEMPLATES 第一项就是它自己），
    结果必须与现有 hasCodes 完全一致（同码同序），否则规则不成立。
    辅助检查 M1895_10507：用自身作模板做同口径 round-trip，验证
    code -> 资产名 -> code 的映射无损。
    """
    results = []
    ok_main = True
    for key, token, is_r in SELF_CHECK:
        hit = idx["by_key"].get(norm(key))
        if hit is None:
            results.append({"row": key, "ok": False, "detail": "行不在清单"})
            ok_main = False if key == SELF_CHECK[0][0] else ok_main
            continue
        cur = [int(c) for c in (hit[1].get("hasCodes") or [])]
        if not cur:
            results.append({"row": key, "ok": False,
                            "detail": "现有 hasCodes 为空，不能当基准"})
            if key == SELF_CHECK[0][0]:
                ok_main = False
            continue
        if key == SELF_CHECK[0][0]:
            tpls = list(templates)          # 正式规则，第一项即 MartiniHenry
            mode = "正式模板规则"
        else:
            tpls = [(key, token, is_r)] + list(templates)
            mode = "自身模板 round-trip"
        out, _land, err = derive(idx, hit[1], tpls)
        if out is None:
            results.append({"row": key, "ok": False, "mode": mode,
                            "detail": "反推失败：%s" % err})
            if key == SELF_CHECK[0][0]:
                ok_main = False
            continue
        same = out == cur
        results.append({"row": key, "ok": same, "mode": mode,
                        "expected": cur, "derived": out,
                        "detail": "逐码一致" if same else "码或顺序不同"})
        if not same and key == SELF_CHECK[0][0]:
            ok_main = False
    return ok_main, results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shell", default=SHELL)
    ap.add_argument("--official", default=OFFICIAL)
    ap.add_argument("--res-vison", help="覆盖 resVison（默认 +1）")
    ap.add_argument("--dry", action="store_true", help="只打印计划，不写文件")
    a = ap.parse_args()

    shell = Path(a.shell)
    env, obj, raw = load_shell_raw(str(shell))
    head, sc, lists, enc, tail_off = tm.parse(raw)
    res_before = str(sc.get("resVison"))
    log("resVison(前) = %s；Base=%d Add=%d" % (res_before,
                                               len(lists["Base"]),
                                               len(lists["Add"])))

    idx = build_index(lists)

    # 官方清单同名行
    off = {}
    try:
        with open(a.official, "rb") as f:
            oraw = f.read()
        _oh, _osc, olists, _oe, _ot = tm.parse(oraw)
        oidx = build_index(olists)
        for _it, r in oidx["rows"]:
            off.setdefault(norm(r.get("pathKey") or ""), r)
        log("官方清单：%d 行" % len(oidx["rows"]))
    except Exception as e:  # 官方清单缺失不致命，只是少了最可靠来源
        log("WARN: 读不了官方清单 %s（%s），只用模板映射" % (a.official, e))

    # 目标：/DaBao/Spine/*.prefab 且 hasCodes 为空（含 R_）
    targets = []
    for it, r in idx["rows"]:
        pk = r.get("pathKey") or ""
        if SPINE_DIR in pk and pk.endswith(PREFAB_EXT) and not r.get("hasCodes"):
            targets.append((it, r))
    log("目标行（/DaBao/Spine/*.prefab 且空码）：%d" % len(targets))

    # 只统计不改：目标集之外的其它空 hasCodes 行
    target_ids = {id(r) for _it, r in targets}
    empty_all = [r for _it, r in idx["rows"] if not r.get("hasCodes")]
    char_spine_empty = sum(
        1 for r in empty_all
        if (r.get("pathKey") or "").startswith("Assets/Characters/")
        and "/Spine/" in (r.get("pathKey") or ""))
    other_empty = sum(1 for r in empty_all if id(r) not in target_ids)
    log("其它空码行（只统计不改）：Assets/Characters/*/Spine/* %d 行；"
        "全部非目标空行 %d 行" % (char_spine_empty, other_empty))

    templates = TEMPLATES
    for key, _tok, _isr in templates:
        if idx["by_key"].get(norm(key)) is None:
            raise SystemExit("模板行不在清单：%s" % key)

    # 自校验（硬门槛）——放在改动前，失败就不写盘
    sc_ok, sc_detail = self_check(idx, templates)
    log("自校验：%s" % ("通过" if sc_ok else "失败"))
    for d in sc_detail:
        log("   %s -> %s" % (d["row"], d["detail"]))

    plan = []
    skipped = []
    from_official = []
    for it, r in targets:
        pk = r["pathKey"]
        # 1) 官方同名行有码 -> 直接照抄
        orow = off.get(norm(pk))
        if orow is not None and orow.get("hasCodes"):
            codes = [int(c) for c in orow["hasCodes"]]
            land = []
            for c in codes:
                h = idx["code2row"].get(c)
                land.append((c, h[0].get("assetBundleName") if h else "<清单外>",
                             h[1]["pathKey"] if h else ""))
            plan.append({"pathKey": pk, "codes": codes, "landing": land,
                         "source": "official"})
            from_official.append(pk)
            continue
        # 2) 模板逐码映射
        codes, land, err = derive(idx, r, templates)
        if codes is None:
            skipped.append("%s（%s）" % (pk, err))
            continue
        plan.append({"pathKey": pk, "codes": codes, "landing": land,
                     "source": "template"})

    skipped.append(
        "其它空 hasCodes 行只统计不改：Assets/Characters/*/Spine/* %d 行；"
        "全部非目标空行 %d 行" % (char_spine_empty, other_empty))

    log("")
    log("可填 %d 行，跳过 %d 行" % (len(plan), len(skipped)))
    for p in plan:
        log("  FIX %s <- %s" % (p["pathKey"], p["codes"]))
        for c, bn, pk2 in p["landing"]:
            log("       码 %s -> %s %s" % (c, bn, pk2))
    for s in skipped:
        log("  SKIP %s" % s)

    result = {
        "resVisonBefore": res_before,
        "resVisonAfter": None,
        "rows": [{"pathKey": p["pathKey"],
                  "codeCount": len(p["codes"]),
                  "codes": p["codes"],
                  "landing": [bn for _c, bn, _pk in p["landing"]],
                  "source": p["source"]} for p in plan],
        "skipped": skipped,
        "fromOfficial": from_official,
        "selfCheckOk": sc_ok,
        "selfCheckDetail": sc_detail,
        "dry": bool(a.dry),
        "fileSizeAfter": None,
    }

    if not sc_ok:
        log("自校验失败：不写盘")
        print(json.dumps(result, ensure_ascii=False))
        return 1
    if a.dry:
        log("--dry：不写文件（备份也不动）")
        result["resVisonAfter"] = str(a.res_vison) if a.res_vison \
            else str(int(res_before) + 1)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if not plan:
        log("没有可填的行，无需写文件")
        result["resVisonAfter"] = res_before
        print(json.dumps(result, ensure_ascii=False))
        return 0

    for p in plan:
        hit = idx["by_key"].get(norm(p["pathKey"]))
        hit[1]["hasCodes"] = p["codes"]

    if a.res_vison:
        sc["resVison"] = str(a.res_vison)
    else:
        sc["resVison"] = str(int(sc["resVison"]) + 1)
    result["resVisonAfter"] = sc["resVison"]
    log("resVison(后) = %s" % sc["resVison"])

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    obj.set_raw_data(new_raw)
    data = env.file.save(packer="lz4")
    del env
    bak = shell.with_name(BACKUP_NAME)
    shutil.copyfile(shell, bak)
    shell.write_bytes(data)
    result["fileSizeAfter"] = os.path.getsize(shell)
    log("已写 %s（备份 %s，%d bytes）" % (shell, bak, result["fileSizeAfter"]))
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
