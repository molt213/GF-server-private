"""批量把 android3060 包里的 PC shader blob（platforms 缺 5）换成移动版。

来源：tools/shader_src_index.json（全 CDN 扫出的同名 [5] shader raw）
      + 特殊映射 Spine/SkeletonGhost -> Spine/SkeletonGhostShadow
（Spine/SkeletonGhost 是 PC 专名，移动端对应 SkeletonGhostShadow，M33 已实机验收）

用法：
  python batch_swap_pc_shaders.py --list tools/pc_shaders.json [--limit N]
                                  [--only 子串] [--dry] [--no-manifest]
流程：备份 -> 换 raw -> 存回同名文件 -> 落地自检(重载验 platforms)
      -> 全部完成后一次性更新清单 fileHash/size + resVison+1
低内存：一次一个包；源 raw 全在内存也就几 MB。
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import UnityPy

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
CDN = ROOT / "server" / "data" / "cdn"
ANDROID = CDN / "android3060"
SHELL = CDN / "ResConfigLocal"
BACKUP = CDN / "_bak_android"
SRC_DIR = BASE / "_shader_src"

sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402

norm = tm.norm

FALLBACK = {
    "Spine/SkeletonGhost": "Spine/SkeletonGhostShadow",
    # Spine/HiddenPass = 只写模板的 no-op pass；移动端没有同名 blob，
    # 用 Hidden/Internal-StencilWrite（同为模板写入 pass）顶替
    # （M32/M33 指挥官 chibi 同款处理；置空引用会让整只消失，别用）。
    "Spine/HiddenPass": "Hidden/Internal-StencilWrite",
    # ---- 2026-10-12 G-S11：asset_motherbase 的两个**死资产** PC shader ----
    # 依据（复核 s11_* 工具 + 本次复跑）：
    #   · 这两个 shader 在本包内只被 2 个材质引用（building / terrain），而这两个
    #     材质的反向引用只有 AssetBundle preload 表——包内 43 个 MeshRenderer
    #     无一使用，且 asset_motherbase 被 0 个包依赖 → 不可达（现在就是 [4]，
    #     据点地图照常渲染，说明地图不碰它们）。
    #   · 属性对齐：Legacy Shaders/Specular(_Color/_MainTex/_Shininess/_SpecColor)
    #     对 Legacy Shaders/Lightmapped/MotherBase = 4/4（据点专用 lightmapped+
    #     高光，同为 Legacy 族）；Chapter 9/Shadow(_Ambient/_Diffuse/_Gloss/
    #     _Specular) 对 Custom/DifSpecPoint = 2/4（移动端 assetshader 内已有 [5]）。
    # 两个源都在 tools/shader_src_index.json 的 240 条里、platforms=[5]。
    "Legacy Shaders/Specular": "Legacy Shaders/Lightmapped/MotherBase",
    "Unity Shaders Book/Chapter 9/Shadow": "Custom/DifSpecPoint",
}


def log(m):
    print(m, file=sys.stderr, flush=True)


def raw_mono_name(o):
    """MonoBehaviour raw 里的 m_Name（清单被旧工具重写过，typetree 读不出时的兜底）。"""
    raw = o.get_raw_data()
    if len(raw) < 32:
        return None
    n = int.from_bytes(raw[28:32], "little", signed=True)
    if not (0 < n <= 64) or 32 + n > len(raw):
        return None
    try:
        return raw[32:32 + n].decode("utf-8")
    except UnicodeDecodeError:
        return None


def find_resdata(env):
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                return o
        except Exception:
            continue
    for o in monos:
        if raw_mono_name(o) == "ResData":
            return o
    return None


def load_src_raws():
    idx = json.loads((BASE / "shader_src_index.json").read_text(encoding="utf-8"))
    raws = {}
    for nm, rec in idx.items():
        p = SRC_DIR / rec["file"]
        if p.exists():
            raws[nm] = p.read_bytes()
    log("shader 源索引: %d 个" % len(raws))
    return raws


def patch_one(path, bad_names, raws, best_effort=False):
    """返回 (ok, 说明)。bad_names: 该包里要换的 shader 名集合。

    best_effort=True：遇到没有移动源的 shader 不整包放弃，能换的都换，
    缺的在说明里列出（用 `missing:` 前缀），供后续人工处理。
    """
    env = UnityPy.load(str(path))
    missing = []
    try:
        done = []
        for o in env.objects:
            if o.type.name != "Shader":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            nm = (tt.get("m_ParsedForm") or {}).get("m_Name")
            pl = tt.get("platforms") or []
            if nm not in bad_names or 5 in pl:
                continue
            src = nm if nm in raws else FALLBACK.get(nm)
            if src is None or src not in raws:
                if best_effort:
                    missing.append(nm)
                    continue
                return False, "无移动源: %s" % nm
            o.set_raw_data(raws[src])
            done.append("%s->%s" % (nm, src))
        if not done:
            return True, ("已无 PC blob（幂等跳过）"
                          + ("; missing:" + ",".join(missing) if missing else ""))
        data = env.file.save(packer="lz4")
    finally:
        del env
    # UnityPy 载入时会持有源文件句柄：必须先释放再落盘，且用就地写
    # （M32/M33 工具同口径；os.replace 会被 WinError 5 挡住）。
    bak = BACKUP / (path.name + ".pre_shaderswap.bak")
    BACKUP.mkdir(parents=True, exist_ok=True)
    if not bak.exists():
        shutil.copyfile(path, bak)
    path.write_bytes(data)

    # 落地自检：只验「这次换过」的 shader 已带 5；best-effort 下允许别的仍缺
    # （它们本来就没有移动版，另行处理）。
    swapped = {d.split("->")[0] for d in done}
    chk = UnityPy.load(str(path))
    try:
        for o in chk.objects:
            if o.type.name != "Shader":
                continue
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            nm = (tt.get("m_ParsedForm") or {}).get("m_Name")
            pl = tt.get("platforms") or []
            if nm in swapped and 5 not in pl:
                return False, "自检失败: %s platforms=%s" % (
                    (tt.get("m_ParsedForm") or {}).get("m_Name"), pl)
    finally:
        del chk
    return True, ",".join(done) + ("; missing:" + ",".join(missing) if missing else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", default=str(BASE / "pc_shaders.json"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", help="只处理文件名含该子串的包")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--no-manifest", action="store_true")
    ap.add_argument("--manifest-only", action="store_true",
                    help="跳过换装，按上次 shader_swap_report.json 的成功清单更新清单")
    ap.add_argument("--best-effort", action="store_true",
                    help="无移动源的 shader 不整包放弃：能换的都换，缺的在报告里列出")
    a = ap.parse_args()

    if a.manifest_only:
        rep = json.loads((BASE / "shader_swap_report.json").read_text(encoding="utf-8"))
        ok_list = [(f, "from-report") for f in rep["ok"]]
        log("按报告更新清单：%d 个包" % len(ok_list))
        update_manifest(ok_list)
        return

    pc = json.loads(Path(a.list).read_text(encoding="utf-8"))
    items = sorted(pc.items())
    if a.only:
        items = [(f, l) for f, l in items if a.only.lower() in f.lower()]
    if a.limit:
        items = items[:a.limit]
    log("待处理 %d 个包" % len(items))

    raws = load_src_raws()
    ok_list, fail = [], []
    t0 = time.time()
    for i, (fn, lst) in enumerate(items, 1):
        p = ANDROID / fn
        if not p.exists():
            fail.append((fn, "文件不存在"))
            continue
        names = {n for n, _pl, _ln in lst}
        if a.dry:
            log("[dry] %s 需换 %s" % (fn[:50], names))
            continue
        try:
            ok, msg = patch_one(p, names, raws, best_effort=a.best_effort)
        except Exception as e:
            ok, msg = False, "异常: %r" % e
        (ok_list if ok else fail).append((fn, msg))
        if not ok:
            log("!! %s : %s" % (fn[:60], msg))
        if i % 50 == 0:
            el = time.time() - t0
            log("... %d/%d (%.0fs, %.2fs/包, 成功 %d 失败 %d)"
                % (i, len(items), el, el / i, len(ok_list), len(fail)))

    log("== 换装完成：成功 %d，失败 %d" % (len(ok_list), len(fail)))
    # 报告：**带时间戳另存**（历史不可覆盖，2026-10-12 G-S10 复核踩坑：单文件被
    # 后来的单包运行覆盖，全量 2322 成功清单/4 失败明细丢过一次），
    # 另留一份最新指针 shader_swap_report.json 供 --from-report 用，
    # 并往 shader_swap_ledger.txt 追加一行审计记录。
    stamp = time.strftime("%Y%m%d-%H%M%S")
    payload = json.dumps({"ok": [f for f, _ in ok_list],
                          "fail": [{"bundle": f, "why": m} for f, m in fail],
                          "generated": time.strftime("%Y-%m-%d %H:%M:%S")},
                         ensure_ascii=False, indent=1)
    (BASE / ("shader_swap_report.%s.json" % stamp)).write_text(
        payload, encoding="utf-8")
    (BASE / "shader_swap_report.json").write_text(payload, encoding="utf-8")
    with (BASE / "shader_swap_ledger.txt").open("a", encoding="utf-8") as f:
        f.write("%s ok=%d fail=%d%s\n"
                % (time.strftime("%Y-%m-%d %H:%M:%S"), len(ok_list), len(fail),
                   (" fails=" + "; ".join("%s(%s)" % (fn[:48], m[:40])
                                          for fn, m in fail[:6])) if fail else ""))
    log("报告: shader_swap_report.%s.json（+ 最新指针 + ledger 一行）" % stamp)

    if a.dry or a.no_manifest or not ok_list:
        log("（未更新清单）")
        return

    update_manifest(ok_list)


def update_manifest(ok_list):
    """ok_list: [(bundle文件名, 说明)]，逐条更新清单 fileHash/size，resVison+1。"""
    raw = SHELL.read_bytes()
    env = UnityPy.load(str(SHELL))
    target = find_resdata(env)
    if target is None:
        raise SystemExit("清单壳里没有 ResData")
    head, sc, lists, enc, tail_off = tm.parse(target.get_raw_data())

    ent = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            ent.setdefault(norm(it.get("assetBundleName") or ""), []).append(it)
    hit, miss = 0, []
    for fn, _ in ok_list:
        key = norm(fn[:-3])  # 去 .ab
        cands = [k for k in ent if key.endswith(k)]
        if len(cands) != 1:
            miss.append((fn, "清单匹配 %d" % len(cands)))
            continue
        for it in ent[cands[0]]:
            fh = tm.sha1_dashed(str(ANDROID / fn))
            it["fileHash"] = fh
            it["fileHashs"] = [fh]
            it["crc"] = 0
            it["sizeOriginal"] = (ANDROID / fn).stat().st_size
            it["sizeCompress"] = (ANDROID / fn).stat().st_size
            hit += 1
    log("清单更新 %d 处；未匹配 %d" % (hit, len(miss)))
    for fn, why in miss[:20]:
        log("   未匹配 %s (%s)" % (fn[:60], why))
    sc["resVison"] = str(int(sc.get("resVison") or 0) + 1)
    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target.set_raw_data(new_raw)
    data = env.file.save(packer="lz4")
    del env  # 释放 UnityPy 对清单壳的句柄后再就地写
    BACKUP.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SHELL, BACKUP / "ResConfigLocal.pre_batchswap.bak")
    SHELL.write_bytes(data)
    log("清单已写：resVison=%s" % sc["resVison"])
    log("完成。重启客户端让它重取清单 + 重下这些包。")


if __name__ == "__main__":
    main()
