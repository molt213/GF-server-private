"""把目标包里的某个 Shader 对象整体换成另一个包里同名/指定名 shader 的 raw data。

由来（2026-10-10，计划 item-12 尾巴）：`charactercommander.ab`（PC 包重打包）里只有
`Spine/SkeletonGhost`，blob 的 platforms=[4]（=D3D11/PC）；APK 内置 shader 全是 [5]
（=Android/GLES，`unity_builtin_extra` 实证）→ 客户端加载时报
"Desired shader compiler platform 5 is not available in shader blob"，指挥官 chibi
的 ghost 投影整片品红。移动端没有 `Spine/SkeletonGhost`，但 `assetshader.ab` 里有
同族的 `Spine/SkeletonGhostShadow` / `Spine/SkeletonGhostBack`（都是 [5]）。

做法：只动目标包里那一个 Shader 对象的 raw data（连 m_Name/m_ParsedForm/平台表/blob
一起换），材质仍按 PPtr 指同一对象 → 不需要改材质。改完更新清单 fileHash/size 并
+1 resVison，客户端重取清单后只重下这一个包。

用法：
  python tools/patch_bundle_shader.py --dst charactercommander \
      --dst-shader "Spine/SkeletonGhost" --src resourceshader \
      --src-shader "Spine/SkeletonGhostShadow" [--dry]

备份落 `server/data/cdn/_bak_android/<产物名>.pre_shaderswap.bak`（可回滚）。
"""
import argparse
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
BACKUP_DIR = pathlib.Path(CDN, "_bak_android")

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\- ]{1,120}$")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def write_bundle(data, name, target_dir):
    if not SAFE_NAME.fullmatch(name):
        raise ValueError("unsafe output name: %r" % name)
    target = (target_dir / name).resolve()
    if target.parent != target_dir:
        raise ValueError("refusing to write outside %s: %r" % (target_dir, target))
    target.write_bytes(data)
    return target


def find_bundle(content_name):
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


def shader_obj(env, name):
    for o in env.objects:
        if o.type.name != "Shader":
            continue
        try:
            pf = (o.read_typetree().get("m_ParsedForm") or {})
        except Exception:
            continue
        if pf.get("m_Name") == name:
            return o, pf
    return None, None


def null_pptr_field(env, field, target_pid, dry):
    """把 bundle 里所有 `field` 指向 target_pid 的 PPtr 置空（{0,0}）。

    用途：`Spine/HiddenPass` 是 ColorMask 0 的 no-op pass（不写颜色/深度/模板），
    但移动端没有这个 shader 的 GLES blob → 兜底成整片品红。移动端没有对应
    blob 可换，而该 pass 本来就不可见，所以直接把引用置空最稳。
    """
    hits = 0
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            tt = o.read_typetree()
        except Exception:
            continue
        v = tt.get(field)
        if not isinstance(v, dict) or v.get("m_PathID") != target_pid:
            continue
        hits += 1
        if dry:
            continue
        tt[field] = {"m_FileID": 0, "m_PathID": 0}
        o.save_typetree(tt)
    return hits


def raw_mono_name(o):
    """MonoBehaviour raw 里的 m_Name：PPtr(12)+enabled(4)+PPtr(12) 之后的字符串。"""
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
    """找清单的 ResData MonoBehaviour。

    注意：清单被本工具重写过之后 typetree 就读不出来了（UnityPy 保存时会丢
    类型信息，`o.read()` 抛 read_length out of bounds），但 raw 数据仍然完好
    ——所以先试 typetree，失败再按 raw 里的名字找。
    """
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dst", required=True, help="目标包内容名（如 charactercommander）")
    ap.add_argument("--dst-shader", help="目标包里要被替换的 shader 名")
    ap.add_argument("--src", help="提供替换 blob 的包内容名")
    ap.add_argument("--src-file", help="提供替换 blob 的直接文件路径（如 APK 的 unity_builtin_extra）")
    ap.add_argument("--src-shader", help="源包里的 shader 名")
    ap.add_argument("--null-field", action="append", default=[],
                    help="要置空的 PPtr 字段名（配合 --null-material）")
    ap.add_argument("--null-material",
                    help="被 --null-field 引用的材质名（决定要置空的 m_PathID）")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    dst_path = find_bundle(a.dst)
    log("目标包 %s" % dst_path.name)

    dst_env = UnityPy.load(str(dst_path))
    src_raw = None
    if a.dst_shader:
        if not (a.src_shader and (a.src or a.src_file)):
            raise SystemExit("--dst-shader 需要同时给 --src/--src-file 与 --src-shader")
        if a.src_file:
            src_path = pathlib.Path(a.src_file).resolve()
            if not src_path.is_file():
                raise SystemExit("源文件不存在：%s" % src_path)
        else:
            src_path = find_bundle(a.src)
        log("源     %s" % src_path.name)
        src_env = UnityPy.load(str(src_path))
        src_o, _pf = shader_obj(src_env, a.src_shader)
        if src_o is None:
            raise SystemExit("源包里没有 shader %s" % a.src_shader)
        src_raw = src_o.get_raw_data()
        log("源 shader %r：platforms=%s size=%d"
            % (a.src_shader, src_o.read_typetree().get("platforms"), len(src_raw)))
        dst_o, _pf = shader_obj(dst_env, a.dst_shader)
        if dst_o is None:
            raise SystemExit("目标包里没有 shader %s" % a.dst_shader)
        dst_tt = dst_o.read_typetree()
        log("目标 shader %r：platforms=%s size=%d"
            % (a.dst_shader, dst_tt.get("platforms"), len(dst_o.get_raw_data())))

    null_pid = None
    if a.null_field:
        if not a.null_material:
            raise SystemExit("--null-field 需要 --null-material")
        for o in dst_env.objects:
            if o.type.name != "Material":
                continue
            if o.read_typetree().get("m_Name") == a.null_material:
                null_pid = o.path_id
                break
        if null_pid is None:
            raise SystemExit("目标包里没有材质 %s" % a.null_material)
        log("置空字段 %s（材质 %s path_id=%d）" % (a.null_field, a.null_material, null_pid))

    if a.dry:
        log("[dry] 不落盘")
        return

    bak = BACKUP_DIR / (dst_path.name + ".pre_shaderswap.bak")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    if not bak.exists():
        shutil.copyfile(dst_path, bak)
        log("备份 %s" % bak)

    if src_raw is not None:
        dst_o.set_raw_data(src_raw)
    for field in a.null_field:
        n = null_pptr_field(dst_env, field, null_pid, False)
        log("  置空 %s x%d" % (field, n))

    write_bundle(dst_env.file.save(packer="lz4"), dst_path.name, ANDROID)

    # 落地自检
    chk = UnityPy.load(str(dst_path))
    if a.dst_shader:
        c_o, c_pf = shader_obj(chk, a.src_shader)
        if c_o is None:
            raise SystemExit("!! 自检失败：换完读不到 %s" % a.src_shader)
        c_tt = c_o.read_typetree()
        log("自检：%r platforms=%s size=%d（文件 %d 字节）"
            % (c_pf.get("m_Name"), c_tt.get("platforms"),
               len(c_o.get_raw_data()), dst_path.stat().st_size))
    if a.null_field:
        for field in a.null_field:
            left = null_pptr_field(chk, field, null_pid, True)
            log("自检：仍指向 %s 的 %s 引用 = %d（应为 0）"
                % (a.null_material, field, left))

    # 清单：只更新这一个包
    raw = SHELL.read_bytes()
    env = UnityPy.load(str(SHELL))
    target = find_resdata(env)
    if target is None:
        raise SystemExit("ResConfigLocal 里没有 ResData")
    head, sc, lists, enc, tail_off = tm.parse(target.get_raw_data())
    hit = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(it.get("assetBundleName") or "") != norm(a.dst):
                continue
            fh = tm.sha1_dashed(str(dst_path))
            it["fileHash"] = fh
            it["fileHashs"] = [fh]
            it["crc"] = 0
            it["sizeOriginal"] = dst_path.stat().st_size
            it["sizeCompress"] = dst_path.stat().st_size
            log("清单条目 %s：fileHash=%s size=%d"
                % (it["assetBundleName"], fh, dst_path.stat().st_size))
            hit += 1
    if hit != 1:
        raise SystemExit("清单里找到 %d 条 %s 的条目（应为 1）" % (hit, a.dst))
    shutil.copyfile(SHELL, CDN / "ResConfigLocal.pre_shaderswap.bak")
    sc["resVison"] = str(int(sc["resVison"]) + 1)
    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target.set_raw_data(new_raw)
    write_bundle(env.file.save(packer="lz4"), SHELL.name, CDN)
    log("清单已写：resVison=%s" % sc["resVison"])
    log("完成。重启 gfserver + 重启客户端（会重下这 1 个包）")


if __name__ == "__main__":
    main()
