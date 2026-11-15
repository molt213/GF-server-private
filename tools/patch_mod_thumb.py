"""把一个包里的某张贴图换成另一个包里同名规格的贴图（对象名/尺寸/格式/容器路径全不动）。

用途：改美术而**不动清单资产行**——只更新 fileHash/size 并 +1 resVison，客户端重取清单后
只重下被改的包。

由来（2026-10-10，计划 item-12 / WP9）：原本想用它把三改人形的「默认装扮」缩略图换成 mod 立绘，
**实测证明此路不通**——手机端皮肤列表里「默认装扮」和「原型」用的是**同一份精灵**
（`character_<枪>_he` → `<枪>_small_HE` → `pic_<枪>_N`；色彩探针实证，见
memory `gf-mod-skin-art-identity`）。所以这个工具改不了那两张缩略图的差异，
但仍是「改包内美术」的通用手法（例如把某包里的 `_N_mod` 对齐成 mod 立绘）。

用法：
  python tools/patch_mod_thumb.py --src-bundle character_m4 sopmod iimod \
      --src-tex "pic_M4 SOPMOD IIMod_N" --dst-tex "pic_M4 SOPMOD II_N_mod" \
      --dst-bundles "character_m4 sopmod ii_he,character_m4 sopmod ii_nom"
  python tools/patch_mod_thumb.py --dry     # 只看会动什么

改完必须：重启 gfserver（清单是启动时读的）+ 重启客户端（按 fileHash 重下这几个包）。
前像落 `server/data/cdn/_bak_android/`，随时可回滚。
"""
import argparse
import os
import pathlib
import re
import shutil
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)                       # .../gfserver
CDN = pathlib.Path(ROOT, "server", "data", "cdn").resolve()
ANDROID = pathlib.Path(CDN, "android3060").resolve()
SHELL = CDN / "ResConfigLocal"
BACKUP_DIR = pathlib.Path(CDN, "_bak_android")     # 子目录：不会被 CDN/清单索引扫到

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

# 产物名一律来自清单/磁盘（外部数据），只放行这个形状：
# 官方名里有空格（`character_m4 sopmod ii_4507_he`），客户端 %20 编码、服务端解码。
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\- ]{1,120}$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def write_bundle(data, name, target_dir):
    """把 data 写到 target_dir/name；名字形状与落点都校验，拒绝任何穿越。"""
    if not SAFE_NAME.fullmatch(name):
        raise ValueError("unsafe output name: %r" % name)
    target = (target_dir / name).resolve()
    if target.parent != target_dir:
        raise ValueError("refusing to write outside %s: %r" % (target_dir, target))
    target.write_bytes(data)
    return target


def find_bundle(content_name):
    """按归一化内容名找 android3060 里的产物文件。"""
    key = norm(content_name)
    hits = [fn for fn in os.listdir(ANDROID)
            if fn.endswith(".ab") and norm(fn[:-3]).endswith(key)]
    if not hits:
        raise SystemExit("android3060 里没有 %s 的包" % content_name)
    if len(hits) > 1:
        sizes = {(ANDROID / fn).stat().st_size for fn in hits}
        if len(sizes) > 1:
            raise SystemExit("同名多份且大小不一，拒绝猜：%s" % hits)
    return ANDROID / hits[0]


def tex_image(path, tex_name):
    env = UnityPy.load(str(path))
    for o in env.objects:
        if o.type.name != "Texture2D":
            continue
        d = o.read()
        if d.m_Name == tex_name:
            return d.image, (d.m_Width, d.m_Height, d.m_TextureFormat)
    raise SystemExit("%s 里没有贴图 %s" % (path, tex_name))


def patch_texture(path, tex_name, img, dry):
    env = UnityPy.load(str(path))
    hit = None
    for o in env.objects:
        if o.type.name != "Texture2D":
            continue
        d = o.read()
        if d.m_Name == tex_name:
            hit = (o, d)
            break
    if hit is None:
        raise SystemExit("%s 里没有贴图 %s" % (path, tex_name))
    _o, d = hit
    before = (d.m_Width, d.m_Height, d.m_TextureFormat)
    if dry:
        log("  [dry] %s: %s %s -> %s" % (path.name, tex_name, before, img.size))
        return
    d.set_image(img, target_format=before[2])
    d.save()
    write_bundle(env.file.save(packer="lz4"), path.name, ANDROID)
    log("  改写 %s：%s %s" % (path.name, tex_name, before))


def load_raw(path):
    """清单可能是裸 raw，也可能是 UnityFS bundle（现役/SHELL 都是后者）。"""
    blob = path.read_bytes()
    if blob[:7] != b"UnityFS":
        return blob
    env = UnityPy.load(str(path))
    for o in env.objects:
        if o.type.name == "MonoBehaviour":
            try:
                if o.read().m_Name == "ResData":
                    return o.get_raw_data()
            except Exception:
                continue
    raise SystemExit("没有 ResData: %s" % path)


def update_manifest(names, dry):
    """把两条条目的 fileHash/size 指向磁盘上的新文件，resVison +1。"""
    raw = load_raw(SHELL)
    head, sc, lists, enc, tail_off = tm.parse(raw)
    keys = {norm(n) for n in names}
    changed = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(it.get("assetBundleName") or "") not in keys:
                continue
            p = find_bundle(it["assetBundleName"])
            fh = tm.sha1_dashed(str(p))
            size = p.stat().st_size
            log("  条目 %s: fileHash %s -> %s, size %s -> %d"
                % (it["assetBundleName"], it.get("fileHash"), fh,
                   it.get("sizeOriginal"), size))
            if not dry:
                it["fileHash"] = fh
                it["fileHashs"] = [fh]
                it["crc"] = 0
                it["sizeOriginal"] = size
                it["sizeCompress"] = size
            changed += 1
    if changed != len(keys):
        raise SystemExit("清单里只找到 %d/%d 条条目，未写" % (changed, len(keys)))
    if dry:
        log("  [dry] resVison %s -> %s" % (sc["resVison"], int(sc["resVison"]) + 1))
        return
    shutil.copyfile(SHELL, CDN / "ResConfigLocal.pre_modthumb.bak")
    sc["resVison"] = str(int(sc["resVison"]) + 1)
    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    env = UnityPy.load(str(SHELL))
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
        raise SystemExit("ResConfigLocal 里没有 ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    write_bundle(env.file.save(packer="lz4"), SHELL.name, CDN)
    log("  清单已写：resVison=%s（备份 ResConfigLocal.pre_modthumb.bak）" % sc["resVison"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src-bundle", default="character_m4 sopmod iimod")
    ap.add_argument("--src-tex", default="pic_M4 SOPMOD IIMod_N")
    ap.add_argument("--dst-tex", default="pic_M4 SOPMOD II_N_mod")
    ap.add_argument("--dst-bundles",
                    default="character_m4 sopmod ii_he,character_m4 sopmod ii_nom")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    dsts = [x.strip() for x in a.dst_bundles.split(",") if x.strip()]
    src_path = find_bundle(a.src_bundle)
    img, info = tex_image(src_path, a.src_tex)
    log("源：%s / %s %s" % (src_path.name, a.src_tex, info))

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    for name in dsts:
        p = find_bundle(name)
        _tgt_img, tgt_info = tex_image(p, a.dst_tex)
        if tgt_info != info:
            raise SystemExit("尺寸/格式不一致，拒绝直接替换：%s %s vs %s"
                             % (a.dst_tex, tgt_info, info))
        if not a.dry:
            bak = BACKUP_DIR / (p.name + ".pre_modthumb.bak")
            if not bak.exists():
                shutil.copyfile(p, bak)
                log("  备份 %s" % bak)
        log("目标：%s / %s" % (p.name, a.dst_tex))
        patch_texture(p, a.dst_tex, img, a.dry)

    log("清单：")
    update_manifest(dsts, a.dry)
    if not a.dry:
        log("完成。重启 gfserver 后客户端会重取清单并只重下这 %d 个包。" % len(dsts))


if __name__ == "__main__":
    main()
