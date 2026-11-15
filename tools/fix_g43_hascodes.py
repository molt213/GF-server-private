"""修 G43 大立绘纯白剪影：把两个 HE prefab 行的 hasCodes 指回 base 包。

背景（2026-11-10 实测，证据 .tmp/shop12/g43_probe.log）：
- character_g43_he 包里只有 2 个 Texture2D（pic_G43 / pic_G43_D，均 2048x2048，
  数据可解码，与 base 包同源），没有 Sprite。
- 两个 prefab 的 CommonPicController.arrPic / Image.m_Sprite 全部是
  fileID=1 的**跨包 PPtr**，指向依赖包 character_g43 里的 Sprite：
    G43_big_HE   -> Sprite pic_G43, pic_G43_D
    G43_small_HE -> Sprite pic_G43_N
- 但清单两行 hasCodes 却指向 character_g43_he 自己的 Pic_HE 贴图码
  （big=[446990,446992]、small=[446996]），base 包没被预加载 →
  跨包 Sprite 解析为 null → 大立绘纯白。
- 官方正常行 G43_big.prefab / G43_small.prefab 的 hasCodes 正是
  [416506,416508] / [446994]（同 base 码），修复按此镜像。

本工具只改清单壳，不碰任何 .ab：
  1) 核对 base 包确有 3 个 Sprite，且目标码 416506/416508/446994 落在
     character_g43 条目对应的 pic_G43/pic_G43_D/pic_G43_N 行；
  2) 字节级核对 HE prefab 的 MonoBehaviour 原始字节里确实有
     (fileID=1, base Sprite pathID) 的 PPtr；
  3) 仅改两行 hasCodes，resVison +1（可用 --res-vison 覆盖）；
  4) 写前备份（默认 .tmp/shop12）并打印改前/改后 sha256。

用法：
  python tools/fix_g43_hascodes.py [--shell <ResConfigLocal>] [--dry]
        [--res-vison N] [--backup <path>]
"""
import argparse
import hashlib
import os
import shutil
import struct
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)
BUNDLES = os.path.join(ROOT, "server", "data", "cdn", "android3060")
SHELL = os.path.join(ROOT, "server", "data", "cdn", "ResConfigLocal")
EVIDENCE = r"D:\claude\gf\.tmp\shop12"

HE_BUNDLE = "character_g43_he"
BASE_BUNDLE = "character_g43"

# (HE prefab pathKey, GameObject 名, [(base Sprite 名, 目标码, base 行文件名)])
TARGETS = [
    ("Assets/Resources/DaBao/Pics/Guns/G43/G43_big_HE.prefab", "G43_big_HE",
     [("pic_G43", 416506, "pic_G43.png"),
      ("pic_G43_D", 416508, "pic_G43_D.png")]),
    ("Assets/Resources/DaBao/Pics/Guns/G43/G43_small_HE.prefab", "G43_small_HE",
     [("pic_G43_N", 446994, "pic_G43_N.jpg")]),
]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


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


def find_bundle_file(ab_name):
    want = tm.norm(ab_name)
    hits = []
    for fn in sorted(os.listdir(BUNDLES)):
        if fn.endswith(".ab") and tm.norm(fn[:-3]).endswith(want):
            hits.append(os.path.join(BUNDLES, fn))
    return hits[0] if len(hits) == 1 else None


def base_sprites(bundle_name):
    path = find_bundle_file(bundle_name)
    if not path:
        raise SystemExit("找不到 base 包文件 %s" % bundle_name)
    env = UnityPy.load(path)
    out = {}
    for o in env.objects:
        if o.type.name == "Sprite":
            out[o.read().m_Name] = o.path_id
    del env
    return out


def prefab_ext_refs(bundle_name, go_names):
    """返回 {GameObject 名: 扫描到的 (fileID, pathID) 集合}（只看 fileID!=0）。"""
    path = find_bundle_file(bundle_name)
    if not path:
        raise SystemExit("找不到 HE 包文件 %s" % bundle_name)
    env = UnityPy.load(path)
    # 依赖序号：fileID=1 -> m_Dependencies[0]
    deps = None
    for o in env.objects:
        if o.type.name == "AssetBundle":
            deps = list((o.read_typetree().get("m_Dependencies") or []))
            break
    want = set(go_names)
    mono_ids = {}
    for o in env.objects:
        if o.type.name != "GameObject":
            continue
        try:
            d = o.read()
        except Exception:
            continue
        if d.m_Name not in want:
            continue
        ids = set()
        for c in d.m_Components:
            if c.type.name == "MonoBehaviour":
                ids.add(c.path_id)
        mono_ids[d.m_Name] = ids
    out = {}
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        owner = None
        for gname, ids in mono_ids.items():
            if o.path_id in ids:
                owner = gname
                break
        if owner is None:
            continue
        raw = o.get_raw_data()
        found = set()
        # Unity PPtr 在序列化流里 4 字节对齐：i32 fileID + i64 pathID
        for off in range(0, len(raw) - 12 + 1, 4):
            fid = struct.unpack_from("<i", raw, off)[0]
            pid = struct.unpack_from("<q", raw, off + 4)[0]
            if fid != 0 and pid:
                found.add((fid, pid))
        out.setdefault(owner, set()).update(found)
    del env
    return deps, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shell", default=SHELL)
    ap.add_argument("--res-vison", help="覆盖 resVison（默认 +1）")
    ap.add_argument("--backup", default=os.path.join(EVIDENCE, "ResConfigLocal.pre_g43fix.bak"))
    ap.add_argument("--dry", action="store_true", help="只核对并打印计划，不写文件")
    a = ap.parse_args()

    shell = Path(a.shell)
    env, obj, raw = load_shell_raw(shell)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    log("shell=%s (%d bytes, sha256=%s)"
        % (shell, os.path.getsize(shell), sha256_file(shell)))
    log("resVison(前) = %s" % sc.get("resVison"))

    items = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            items.append(it)
    entry_by_ab = {}
    for it in items:
        entry_by_ab[tm.norm(it.get("assetBundleName") or "")] = it

    he_entry = entry_by_ab.get(tm.norm(HE_BUNDLE))
    base_entry = entry_by_ab.get(tm.norm(BASE_BUNDLE))
    if he_entry is None or base_entry is None:
        raise SystemExit("清单里缺 %s 或 %s 条目" % (HE_BUNDLE, BASE_BUNDLE))

    # 目标码必须落在 base 条目的对应行
    base_rows = {}
    for r in base_entry.get("assetAllRes") or []:
        base_rows[int(r.get("hashCode") or 0)] = r
    ok_codes = {}
    for _key, _go, wants in TARGETS:
        for sp_name, code, fname in wants:
            r = base_rows.get(code)
            if r is None:
                raise SystemExit("码 %d 不在 %s 条目" % (code, BASE_BUNDLE))
            row_stem = (r.get("pathKey") or "").rsplit("/", 1)[-1]
            if row_stem.lower() != fname.lower():
                raise SystemExit("码 %d 的行是 %r，期望 %r"
                                 % (code, row_stem, fname))
            if tm.norm(r.get("abName") or "") != tm.norm(BASE_BUNDLE):
                raise SystemExit("码 %d 的 abName=%r，期望 %s"
                                 % (code, r.get("abName"), BASE_BUNDLE))
            ok_codes[sp_name] = code
            log("  码 %-6d -> [%s] %s（落包核对 OK）"
                % (code, r.get("abName"), r.get("pathKey")))

    # base 包 Sprite 存在性
    sprites = base_sprites(BASE_BUNDLE)
    for _key, _go, wants in TARGETS:
        for sp_name, _code, _fname in wants:
            if sp_name not in sprites:
                raise SystemExit("base 包里没有 Sprite %s" % sp_name)
            log("  base Sprite %-10s pathID=%d"
                % (sp_name, sprites[sp_name]))

    # HE prefab 字节级引用核对
    deps, refs = prefab_ext_refs(HE_BUNDLE, [go for _k, go, _w in TARGETS])
    log("  %s m_Dependencies=%r" % (HE_BUNDLE, deps))
    if not deps or tm.norm(deps[0]) != tm.norm(BASE_BUNDLE):
        raise SystemExit("m_Dependencies[0] 不是 %s，fileID=1 无法指向 base"
                         % BASE_BUNDLE)
    for _key, go, wants in TARGETS:
        got = refs.get(go) or set()
        for sp_name, _code, _fname in wants:
            pptr = (1, sprites[sp_name])
            if pptr not in got:
                raise SystemExit("%s 的字节里没扫到 PPtr(fileID=1, pathID=%d) [%s]"
                                 % (go, sprites[sp_name], sp_name))
            log("  %-12s 引用 base Sprite %-10s PPtr(fileID=1,pathID=%d) OK"
                % (go, sp_name, sprites[sp_name]))

    # 改清单两行 hasCodes
    changed = []
    for key, go, wants in TARGETS:
        hit = None
        for r in he_entry.get("assetAllRes") or []:
            if tm.norm(r.get("pathKey") or "") == tm.norm(key):
                hit = r
                break
        if hit is None:
            raise SystemExit("HE 条目里没有行 %s" % key)
        codes = [ok_codes[sp_name] for sp_name, _c, _f in wants]
        old = list(hit.get("hasCodes") or [])
        if old == codes:
            log("  %s 已是 %r，无需改" % (key.rsplit("/", 1)[-1], codes))
        else:
            log("  %s: hasCodes %r -> %r" % (key.rsplit("/", 1)[-1], old, codes))
            changed.append((key, old, codes))
            if not a.dry:
                hit["hasCodes"] = codes

    if not changed:
        log("没有需要改的行（幂等），不写文件")
        del env
        return

    if a.res_vison:
        sc["resVison"] = str(a.res_vison)
    else:
        sc["resVison"] = str(int(sc["resVison"]) + 1)
    log("resVison(后) = %s" % sc["resVison"])

    if a.dry:
        log("--dry：不落盘")
        del env
        return

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    obj.set_raw_data(new_raw)
    data = env.file.save(packer="lz4")
    del env

    bak = Path(a.backup)
    bak.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(shell, bak)
    sibling = shell.with_name(shell.name + ".pre_g43fix.bak")
    shutil.copyfile(shell, sibling)
    log("备份 -> %s ; %s" % (bak, sibling))

    before = sha256_file(shell)
    shell.write_bytes(data)
    after = sha256_file(shell)
    log("已写 %s" % shell)
    log("sha256 原=%s" % before)
    log("sha256 新=%s  (%d bytes)" % (after, len(data)))


if __name__ == "__main__":
    main()
