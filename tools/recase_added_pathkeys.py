# -*- coding: utf-8 -*-
"""把「自动补出来的清单条目」的 pathKey 大小写改回官方风格。

背景（2026-10-09 实机）：客户端 `ResManager.GetObjectByPath` 解析
`Assets/Resources/DaBao/Pics/Guns/SP9_8102/SP9_8102_big_HE.prefab` 失败，
而清单里有一条**全小写**的同名条目（add_bundle_entries 用容器路径当 pathKey，
容器里的目录被 M4 重打包小写化了）。官方条目的 pathKey 保留原始大小写
（`Assets/Resources/DaBao/Pics/Guns/SP9_8102/...`、`Assets/Characters/SP9_8102/Pic_HE/...`）
→ 判定：客户端按键**原样**匹配（至少目录段大小写敏感）。

改法：用同一张「普通版」条目的 pathKey（官方行，大小写为准）当模板——
   普通 prefab:  Assets/Resources/DaBao/Pics/Guns/SP9_8102/SP9_8102_big.prefab
   HE   prefab:  Assets/Resources/DaBao/Pics/Guns/SP9_8102/SP9_8102_big_HE.prefab
   普通 pic:     assets/characters/sp9_8102/pic/pic_sp9_8102.png
   HE   pic:     Assets/Characters/SP9_8102/Pic_HE/pic_SP9_8102.png
即：目录段沿用普通版的大小写（pic → Pic_HE），叶子用包内对象名的真实大小写。

    python recase_added_pathkeys.py --in-raw tmp_resdata6.raw \
        --out-bundle tmp_new_manifest7.bundle [--res-vison 190126] [--dry]
"""
import argparse
import os
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)
WORK_ROOT = Path(os.path.dirname(ROOT))
SHELL = os.path.join(ROOT, "server", "data", "cdn", "ResConfigLocal")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def work_file(name):
    if not name or name != os.path.basename(name) or name in (".", ".."):
        raise SystemExit("只接受纯文件名: %r" % name)
    return WORK_ROOT / name


def normal_of(low):
    """HE/小写路径 -> 对应「普通版」路径（用于查官方行的大小写模板）。"""
    p = low
    if "/pic_he/" in p:
        return p.replace("/pic_he/", "/pic/")
    if p.endswith("_he.prefab"):
        return p[:-len("_he.prefab")] + ".prefab"
    return None


def he_pic_dir(canon_dir, low_dir):
    """普通 pic 目录 -> HE pic 目录（保留官方大小写，末段换成 Pic_HE）。"""
    d = canon_dir
    if d.lower().endswith("/pic"):
        return d[:-3] + "Pic_HE"          # 去掉 'pic'，保留下面的 '/'
    if d.lower().endswith("/pic_he"):
        return d
    return d + "/Pic_HE"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-raw", required=True)
    ap.add_argument("--out-bundle", required=True)
    ap.add_argument("--res-vison")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    raw = work_file(a.in_raw).read_bytes()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison

    canon = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                pk = r.get("pathKey") or ""
                if pk != pk.lower():
                    canon.setdefault(pk.lower(), pk)

    fixed = unmatched = already = 0
    samples = []
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for r in it.get("assetAllRes") or []:
                pk = r.get("pathKey") or ""
                res = r.get("resName") or ""
                low = pk.lower()
                nrm = normal_of(low)
                if not nrm:                 # 不是 HE 行（普通行不动）
                    already += 1
                    continue
                if not res:
                    unmatched += 1
                    continue
                c = canon.get(nrm)
                if not c:
                    unmatched += 1
                    continue
                cdir = c.rsplit("/", 1)[0]
                ldir = low.rsplit("/", 1)[0]
                if res.lower().endswith(".prefab"):
                    new = "%s/%s" % (cdir, res)
                else:
                    new = "%s/%s" % (he_pic_dir(cdir, ldir), res)
                if new != pk:
                    if len(samples) < 6:
                        samples.append((pk, new))
                    r["pathKey"] = new
                    fixed += 1

    log("rows: already-ok=%d recased=%d unmatched=%d" % (already, fixed, unmatched))
    for s in samples:
        log("  %s\n    -> %s" % s)

    if a.dry:
        return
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
        sys.exit("shell 里没有 ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out_p = work_file(a.out_bundle)
    out_p.write_bytes(env.file.save(packer="lz4"))
    log("wrote %s" % out_p)


if __name__ == "__main__":
    main()
