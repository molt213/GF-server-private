"""给漏填 hasCodes 的 spine prefab 行补依赖资产码（按兄弟行逐码映射）。

背景（2026-10-12 实机 + 反汇编定案）：
- 客户端 ResData 资产行的 `hasCodes` = 跨包依赖资产码，客户端用它**预加载依赖包**。
- `R_M1895_11407.prefab`（前进营地/宿舍里 M1895 的 11407 皮肤小人）是清单里唯一
  hasCodes 为空、又被实际使用的行：客户端不加载 `character_m1895_11407_spine.ab`
  → prefab 实例化后 SkeletonAnimation.AnimationState 为 null
  → DormAIController.InstantiatePrefab 打「spine资源错误：M1895」→ 尾调用
  InstantiatePrefab(null) → Instantiate(null) ArgumentException → 加载协程死掉
  → 前进营地卡加载屏（2026-10-12 logcat/crashlog 实证）。
- 兄弟行 R_M1895_10507.prefab 的 hasCodes = [皮肤包 6 个 R_* 资产 + 共享码 414066]，
  非 R 行 M1895_10507.prefab = [皮肤包 6 个非 R 资产 + 共享码 414034/414036/414038/
  414040/414042/414044/414046/414066]。

本工具：把模板行的每个码映射到目标皮肤包的对应资产
（码 -> 资产名 -> 名称里皮肤号 10507 换成 11407 -> 目标码；查不到资产的共享码原样保留），
写回清单。默认只处理 11407 这一对；--all-empty 可对 resource_spine(_add) 里
「有同枪兄弟行可参照」的空 hasCodes R_* 行做同样映射（保守：找不到模板就跳过）。

用法：
  python fix_spine_hascodes.py --in-shell <ResConfigLocal> --out <新bundle路径>
        [--res-vison N] [--all-empty] [--dry]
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

norm = tm.norm


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def load_shell_raw(path):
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-shell", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--res-vison")
    ap.add_argument("--all-empty", action="store_true")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    env, target_obj, raw = load_shell_raw(a.in_shell)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison

    items = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            items.append(it)
    rows = []
    for it in items:
        for r in it.get("assetAllRes") or []:
            rows.append((it, r))

    code2asset = {}
    name2rows = {}
    for it, r in rows:
        c = int(r.get("hashCode") or 0)
        nm = r.get("pathKey") or ""
        if not c or not nm:
            continue
        stem = nm.rsplit("/", 1)[-1]
        code2asset.setdefault(c, (it["assetBundleName"], stem))
        name2rows.setdefault(stem.lower(), []).append((it["assetBundleName"], c))

    by_key = {}
    for it, r in rows:
        by_key.setdefault(norm(r.get("pathKey") or ""), (it, r))

    def map_codes(tpl_codes, tpl_token, tgt_token):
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

    # 显式修复对：(目标, 模板)
    pairs = [
        ("Assets/Resources/DaBao/Spine/R_M1895_11407.prefab",
         "Assets/Resources/DaBao/Spine/R_M1895_10507.prefab", "10507", "11407"),
        ("Assets/Resources/DaBao/Spine/M1895_11407.prefab",
         "Assets/Resources/DaBao/Spine/M1895_10507.prefab", "10507", "11407"),
    ]

    if a.all_empty:
        # 对每个 hasCodes 为空的 R_* prefab 行，找同枪同目录的兄弟行当模板
        # （兄弟名 = 去掉末尾 _<数字> 皮肤号后的前缀相同的其它行）
        cand = []
        for it, r in rows:
            pk = r.get("pathKey") or ""
            if "/DaBao/Spine/" not in pk or not pk.endswith(".prefab"):
                continue
            if r.get("hasCodes"):
                continue
            stem = pk.rsplit("/", 1)[-1][:-len(".prefab")]
            m = re.match(r"^(R_)?(.+?)_(\d+)$", stem)
            if not m:
                continue
            prefix = (m.group(1) or "") + m.group(2) + "_"
            token = m.group(3)
            for it2, r2 in rows:
                pk2 = r2.get("pathKey") or ""
                if pk2 == pk or not pk2.endswith(".prefab") or not r2.get("hasCodes"):
                    continue
                if pk2.rsplit("/", 1)[-1].startswith(prefix):
                    m2 = re.match(r"^(R_)?(.+?)_(\d+)$",
                                  pk2.rsplit("/", 1)[-1][:-len(".prefab")])
                    if not m2 or m2.group(3) == token:
                        continue
                    cand.append((pk, pk2, m2.group(3), token))
                    break
        pairs.extend(cand)

    changed = 0
    for tgt, tpl, tpl_token, tgt_token in pairs:
        trow = by_key.get(norm(tgt))
        prow = by_key.get(norm(tpl))
        if trow is None or prow is None:
            log("skip %s（目标或模板行不在清单）" % tgt)
            continue
        if trow[1].get("hasCodes"):
            log("skip %s（已有 %d 个码）" % (tgt, len(trow[1]["hasCodes"])))
            continue
        tpl_codes = [int(c) for c in (prow[1].get("hasCodes") or [])]
        if not tpl_codes:
            log("skip %s（模板 %s 也没有码）" % (tgt, tpl))
            continue
        new_codes, err = map_codes(tpl_codes, tpl_token, tgt_token)
        if err:
            log("skip %s（%s）" % (tgt, err))
            continue
        log("FIX %s\n     <- %s\n     %s" % (tgt, tpl, new_codes))
        if not a.dry:
            trow[1]["hasCodes"] = new_codes
        changed += 1

    log("fixed rows: %d" % changed)
    if a.dry:
        log("dry run：未写文件")
        return
    if changed == 0:
        log("无需写文件")
        return

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target_obj.set_raw_data(new_raw)
    out = Path(a.out)
    out.write_bytes(env.file.save(packer="lz4"))
    log("-> %s (%d bytes)" % (out, out.stat().st_size))


if __name__ == "__main__":
    main()
