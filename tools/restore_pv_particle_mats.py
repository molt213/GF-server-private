#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r48: 恢复 resourceavglanguage.ab 里两个 QF 粒子材质的 PPtr（撤销 r45 的置空）。

由来（r48 取证，见 .tmp/r47/qf/out19.txt / out22.txt / 本轮 .tmp/r48/）：
  r45 用 tools/patch_avglanguage_nullmats.py 把 PlayerReturn.prefab 里两个
  ParticleSystemRenderer 的 m_Materials 置成 (0,0)，理由是当时的
  asset_shader.ab 只有 platform-4(PC) blob，客户端报
  "Desired shader compiler platform 5 is not available in shader blob"。

  但现在的 Android asset_shader.ab 已经是 platform-5 版本
  （sha256 553fd564…，与设备/CDN 一致），置空的副作用变成了主症状：
  两个粒子都是 playOnAwake=True + looping + prewarm 的活发射器
  （curve02 maxNumParticles=1、smoke maxNumParticles=50、rateOverTime=100），
  空材质槽让 Unity 回退到 missing/default 材质 —— 就是零态潮汐页最右侧那块品红。

  目标材质仍在 asset_particlesother.ab（externals[1] = cab-ec52ce25…）：
    LTCX_curve02 (4733161651387407330) -> Particles/MaskAdditive      platforms=[5]
    LTCX_smoke   (-60341661554505096)  -> Particles/Priority Additive platforms=[5]
  四张引用贴图（LTCX_curve_uv / LTCX_curve / LTCX_smoke_rj / penqi_yan）都能解出
  非空像素且品红占比 0.0000（.tmp/r48/inspect_tex.py 输出）。

做法（影响面最小）：只把这两个 PPtr 写回 r45 之前的原值，别的字节不动。
  这是「撤销一次已知的置空」，不是新造格式；恢复目标值直接取自 r45 原生备份
  （.tmp/r47/backup 的同名包，见 out19.txt 的 native 列）。

清单：默认不刷（本轮 A+B 合并只 bump 一次 resVison），加 --manifest 才刷。

用法：
  python tools/restore_pv_particle_mats.py --dry
  python tools/restore_pv_particle_mats.py
  python tools/restore_pv_particle_mats.py --manifest
"""
import argparse
import gc
import hashlib
import os
import pathlib
import re
import shutil
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = pathlib.Path(ROOT, "server", "data", "cdn").resolve()
ANDROID = pathlib.Path(CDN, "android3060").resolve()
SHELL = CDN / "ResConfigLocal"

BUNDLE_NAME = ("vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4"
               "resourceavglanguage.ab")
BUNDLE = ANDROID / BUNDLE_NAME

# 本轮改之前的包（r45 置空产物，设备与 CDN 一致）
EXPECT_SHA256 = "30c5ef2945a499f4c08f2994ab4d7fa0bdac865058e98004e896c49aa72b5752"
# r45 原生备份（恢复目标值的来源）。
# .tmp/r45/backup 里的包 sha256=963d49d1c69394d2…，正是
# tools/patch_avglanguage_nullmats.py:42 的 EXPECT_SHA256（未置空的原生包）。
NATIVE_BACKUP = pathlib.Path(ROOT, ".tmp", "r45", "backup", BUNDLE_NAME)
NATIVE_SHA256 = "963d49d1c69394d232825036d3efa04bc2cfe9ab5b74727122fd8c9fe1281d5e"

# renderer path_id -> 期望恢复的 m_Materials[0] PPtr
RESTORE = {
    -4220568345106390683: (2, 4733161651387407330),    # LTCX_curve02
    1190719150296000130: (2, -60341661554505096),      # LTCX_smoke
}
EXT_FILE_ID = 2  # -> externals[1] = cab-ec52ce25… = assetparticlesother.ab
EXPECT_EXT_CAB = "ec52ce25772b4a9e7a6192e86ec99712"

EXPECT_GO = 1997
EXPECT_RENDERERS = 218
EXPECT_PARTICLES = 218

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def type_counts(env):
    d = {}
    for o in env.objects:
        d[o.type.name] = d.get(o.type.name, 0) + 1
    return d


def snapshot(env):
    """改前/改后对比用的快照。"""
    snap = {"types": type_counts(env), "rend": {}, "pd": {}}
    for o in env.objects:
        if o.type.name in ("ParticleSystemRenderer", "MeshRenderer",
                           "SpriteRenderer", "SkinnedMeshRenderer"):
            tt = o.read_typetree()
            snap["rend"][o.path_id] = (o.type.name,
                                       [dict(x) for x in tt.get("m_Materials") or []])
        elif o.type.name == "PlayableDirector":
            tt = o.read_typetree()
            snap["pd"][o.path_id] = len(tt.get("m_SceneBindings") or [])
    return snap


def restore_pptrs(env, dry):
    hits = []
    for o in env.objects:
        want = RESTORE.get(o.path_id)
        if want is None:
            continue
        if o.type.name != "ParticleSystemRenderer":
            raise SystemExit("renderer %d 是 %s，不是 ParticleSystemRenderer"
                             % (o.path_id, o.type.name))
        tt = o.read_typetree()
        mats = tt.get("m_Materials") or []
        cur = [(m.get("m_FileID"), m.get("m_PathID")) for m in mats]
        changed = 0
        if cur == [want]:
            pass
        elif cur == [(0, 0)]:
            if not dry:
                tt["m_Materials"] = [{"m_FileID": want[0], "m_PathID": want[1]}]
            changed = 1
        else:
            raise SystemExit("renderer %d 的 m_Materials 是 %s，既不是 (0,0) 也不是 "
                             "期望值 %s —— 拒绝猜" % (o.path_id, cur, [want]))
        hits.append((o.path_id, cur, [want], changed))
        if not dry and changed:
            o.save_typetree(tt)
    return hits


def verify(path, before):
    env = UnityPy.load(str(path))
    after = snapshot(env)
    errs = []

    if after["types"] != before["types"]:
        diff = {k: (before["types"].get(k), after["types"].get(k))
                for k in set(before["types"]) | set(after["types"])
                if before["types"].get(k) != after["types"].get(k)}
        errs.append("对象类型计数变了: %s" % diff)
    if after["types"].get("GameObject") != EXPECT_GO:
        errs.append("GameObject=%s != %d" % (after["types"].get("GameObject"), EXPECT_GO))
    if after["types"].get("ParticleSystemRenderer") != EXPECT_RENDERERS:
        errs.append("ParticleSystemRenderer=%s != %d"
                    % (after["types"].get("ParticleSystemRenderer"), EXPECT_RENDERERS))

    # 目标 renderer 已是期望值
    for pid, want in RESTORE.items():
        got = after["rend"].get(pid)
        if not got:
            errs.append("renderer %d 不见了" % pid)
            continue
        mats = got[1]
        if mats != [{"m_FileID": want[0], "m_PathID": want[1]}]:
            errs.append("renderer %d m_Materials=%s，期望 %s" % (pid, mats, [want]))

    # 其它 renderer 的材质槽一字未动
    changed_others = []
    for pid, val in before["rend"].items():
        if pid in RESTORE:
            continue
        if after["rend"].get(pid) != val:
            changed_others.append((pid, val, after["rend"].get(pid)))
    if changed_others:
        errs.append("其它 renderer 材质被改动: %s" % changed_others[:5])

    # PlayableDirector 绑定数不变
    if after["pd"] != before["pd"]:
        errs.append("PlayableDirector 绑定数变了")

    # preload 表仍含这两个材质（不动）
    abo = next(o for o in env.objects if o.type.name == "AssetBundle")
    pre = [p["m_PathID"] for p in (abo.read_typetree().get("m_PreloadTable") or [])]
    for _pid, want in RESTORE.items():
        if want[1] not in pre:
            errs.append("preload 里缺材质 %d（不该动它）" % want[1])

    log("after: types=%s" % {k: after["types"][k] for k in
                             ("GameObject", "ParticleSystemRenderer",
                              "PlayableDirector", "Material")})
    return errs


def refresh_manifest(bundle_path, content_key):
    raw = SHELL.read_bytes()
    env = UnityPy.load(str(SHELL))
    target = None
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            if o.read().m_Name == "ResData":
                target = o
                break
        except Exception:
            continue
    if target is None:
        raise SystemExit("ResConfigLocal 里没有 ResData")
    head, sc, lists, enc, tail_off = tm.parse(target.get_raw_data())
    hit = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(it.get("assetBundleName") or "") != norm(content_key):
                continue
            fh = tm.sha1_dashed(str(bundle_path))
            old = (it.get("fileHash"), it.get("sizeCompress"))
            it["fileHash"] = fh
            it["fileHashs"] = [fh]
            it["crc"] = 0
            it["sizeOriginal"] = bundle_path.stat().st_size
            it["sizeCompress"] = bundle_path.stat().st_size
            log("manifest %s [%s]: fileHash %s -> %s, size %s -> %d"
                % (it["assetBundleName"], lst, old[0], fh, old[1],
                   bundle_path.stat().st_size))
            hit += 1
    if hit != 1:
        raise SystemExit("manifest 里 %s 命中 %d 条（要 1 条）" % (content_key, hit))
    shutil.copyfile(SHELL, pathlib.Path(ROOT, ".tmp", "r48",
                                        "ResConfigLocal.pre_r48.bak"))
    sc["resVison"] = str(int(sc["resVison"]) + 1)
    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target.set_raw_data(new_raw)
    SHELL.write_bytes(env.file.save(packer="lz4"))
    log("manifest written: resVison=%s" % sc["resVison"])
    chk = UnityPy.load(str(SHELL))
    for o in chk.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            if o.read().m_Name == "ResData":
                h2, s2, l2, e2, o2 = tm.parse(o.get_raw_data())
                log("manifest reload OK: resVison=%s" % s2["resVison"])
                return
        except Exception:
            continue
    raise SystemExit("manifest reload: ResData 读不出来")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--manifest", action="store_true",
                    help="同时刷清单（默认不刷，本轮与 B 阶段合并只 bump 一次）")
    a = ap.parse_args()

    cur = sha256_file(BUNDLE)
    log("bundle: %s" % BUNDLE_NAME)
    log("sha256 before: %s  (%d bytes)" % (cur, BUNDLE.stat().st_size))
    if cur != EXPECT_SHA256:
        raise SystemExit("sha256 不是预期的 r45 置空产物：%s\n"
                         "（期望 %s）—— 拒绝在不明状态下改" % (cur, EXPECT_SHA256))

    env = UnityPy.load(str(BUNDLE))
    before = snapshot(env)

    # externals 校验：m_FileID=2 必须落在 asset_particlesother
    sf = None
    for _n, f in env.file.files.items():
        if hasattr(f, "objects"):
            sf = f
            break
    ext = str(sf.externals[EXT_FILE_ID - 1].path)
    if EXPECT_EXT_CAB not in ext.lower():
        raise SystemExit("m_FileID=%d -> %r，期望含 cab-%s"
                         % (EXT_FILE_ID, ext, EXPECT_EXT_CAB))
    log("external check OK: m_FileID=%d -> %s" % (EXT_FILE_ID, ext))

    # 与 r45 原生备份逐字段比对，确认恢复目标值确实来自原生包
    if NATIVE_BACKUP.exists():
        nsha = sha256_file(NATIVE_BACKUP)
        if nsha != NATIVE_SHA256:
            raise SystemExit("原生备份 sha256=%s，期望 %s —— 备份不干净，拒绝当参照"
                             % (nsha, NATIVE_SHA256))
        log("native backup sha256 OK: %s" % nsha)
        nenv = UnityPy.load(str(NATIVE_BACKUP))
        nat = snapshot(nenv)
        for pid, want in RESTORE.items():
            nm = nat["rend"].get(pid)
            got = (nm[1][0].get("m_FileID"), nm[1][0].get("m_PathID")) if nm else None
            if got != want:
                raise SystemExit("原生备份里 renderer %d 是 %s，与脚本写的 %s 不符"
                                 % (pid, got, want))
            log("native backup confirms renderer %d -> %s" % (pid, want))
        del nenv
        gc.collect()
    else:
        log("WARN: 原生备份不存在，跳过交叉核对：%s" % NATIVE_BACKUP)

    hits = restore_pptrs(env, a.dry)
    for h in hits:
        log("renderer %d: %s -> %s (changed=%d)" % h)
    if any(h[3] == 0 for h in hits):
        log("WARN: 有目标已是期望值，可能已改过")

    if a.dry:
        log("[dry] 不写盘")
        return

    data = env.file.save(packer="lz4")
    del env
    gc.collect()
    BUNDLE.write_bytes(data)
    log("bundle written: %d bytes (was %d)"
        % (BUNDLE.stat().st_size, (pathlib.Path(ROOT, ".tmp", "r48",
                                                "resourceavglanguage.pre_r48.ab")).stat().st_size))

    errs = verify(BUNDLE, before)
    if errs:
        shutil.copyfile(pathlib.Path(ROOT, ".tmp", "r48",
                                     "resourceavglanguage.pre_r48.ab"), BUNDLE)
        raise SystemExit("verify FAILED，已回滚：%s" % errs)
    log("bundle verify OK: %d bytes" % BUNDLE.stat().st_size)
    log("sha256 after: %s" % sha256_file(BUNDLE))

    if a.manifest:
        refresh_manifest(BUNDLE, "resourceavglanguage")
    else:
        log("清单未刷（--manifest 未给）；本轮 A+B 合并后统一 bump resVison")


if __name__ == "__main__":
    main()
