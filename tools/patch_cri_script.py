"""把目标包里的 CriWare MonoScript 引用改成 APK 实际的类定位（namespace/assembly）。

由来（2026-11-15，PV 白块）：CDN 的 resourceavglanguage.ab（PC 版资源）里
回归 PV prefab（'Vedio' GameObject）挂的 CriWare.CriManaMovieController /
CriWare.CriManaMovieControllerForUI 的 MonoScript 写的是
    namespace='CriWare'  assembly='CriMw.CriWare.Runtime.dll'
而 APK（com.sunborn.girlsfrontline.cn，老版 CRI SDK）里这两个类实际在
    namespace=''        assembly='Assembly-CSharp.dll'
（gfport meta td=13601/13602 -> image Assembly-CSharp.dll 实证）。
运行时按 (class, ns, asm) 找 il2cpp 类型失败 →
"The referenced script (CriWare.CriManaMovieController) on this Behaviour is
missing!" → CriManaMovieController 组件丢失 → PlayerRecallCtrl.PlayerTopVideo
每次访问 NRE → Return_PV.usm 从未开始播放 → 视频区域露出品红渐变占位背景。

AB 里这 3 个 MonoBehaviour 没有序列化任何自定义字段（typetree 实证），
改 MonoScript 定位串零数据风险。

做法：改目标包里 2 个 MonoScript 对象的 m_Namespace / m_AssemblyName，
重打包 lz4，更新清单 fileHash/size 并 +1 resVison，客户端重取清单后只重下
这一个包。备份落 server/data/cdn/_bak_android/<产物名>.pre_criscript.bak。

用法：
  python tools/patch_cri_script.py --dst resourceavglanguage [--dry]
  python tools/patch_cri_script.py --dst resourceavglanguage --ns "CriWare" \
      --asm "CriMw.CriWare.Runtime.dll" --to-ns "" --to-asm "Assembly-CSharp.dll"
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


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def write_bundle(data, name, target_dir):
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


def raw_mono_name(o):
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dst", required=True, help="目标包内容名（如 resourceavglanguage）")
    ap.add_argument("--classes", default="CriManaMovieController,CriManaMovieControllerForUI",
                    help="要改的 MonoScript 类名（逗号分隔）")
    ap.add_argument("--from-ns", default="CriWare", help="现有 namespace（校验用）")
    ap.add_argument("--from-asm", default="CriMw.CriWare.Runtime.dll", help="现有 assembly（校验用）")
    ap.add_argument("--to-ns", default="", help="目标 namespace（APK 实际值）")
    ap.add_argument("--to-asm", default="Assembly-CSharp.dll", help="目标 assembly（APK 实际值）")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    classes = [c.strip() for c in a.classes.split(",") if c.strip()]
    dst_path = find_bundle(a.dst)
    log("目标包 %s (%d 字节)" % (dst_path.name, dst_path.stat().st_size))

    env = UnityPy.load(str(dst_path))
    patched = []
    for o in env.objects:
        if o.type.name != "MonoScript":
            continue
        tt = o.read_typetree()
        if tt.get("m_ClassName") not in classes:
            continue
        ns, asm = tt.get("m_Namespace") or "", tt.get("m_AssemblyName") or ""
        if (ns, asm) != (a.from_ns, a.from_asm):
            log("跳过 %s：当前 (ns=%r, asm=%r) 与预期 (%r, %r) 不符"
                % (tt.get("m_ClassName"), ns, asm, a.from_ns, a.from_asm))
            continue
        patched.append((o, tt))

    if not patched:
        raise SystemExit("没有找到可改的 MonoScript（可能已改过？）")

    for o, tt in patched:
        log("改 MonoScript pid=%d %s: ns %r->%r  asm %r->%r"
            % (o.path_id, tt.get("m_ClassName"), tt.get("m_Namespace"), a.to_ns,
               tt.get("m_AssemblyName"), a.to_asm))
        tt["m_Namespace"] = a.to_ns
        tt["m_AssemblyName"] = a.to_asm
        if not a.dry:
            o.save_typetree(tt)

    if a.dry:
        log("[dry] 不落盘")
        return

    bak = BACKUP_DIR / (dst_path.name + ".pre_criscript.bak")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    if not bak.exists():
        shutil.copyfile(dst_path, bak)
        log("备份 %s" % bak)

    write_bundle(env.file.save(packer="lz4"), dst_path.name, ANDROID)

    # 落地自检
    chk = UnityPy.load(str(dst_path))
    ok = 0
    for o in chk.objects:
        if o.type.name != "MonoScript":
            continue
        tt = o.read_typetree()
        if tt.get("m_ClassName") in classes:
            log("自检 %s: ns=%r asm=%r"
                % (tt.get("m_ClassName"), tt.get("m_Namespace"), tt.get("m_AssemblyName")))
            if (tt.get("m_Namespace") or "", tt.get("m_AssemblyName") or "") == (a.to_ns, a.to_asm):
                ok += 1
    if ok != len(patched):
        raise SystemExit("!! 自检失败：只 %d/%d 改成功" % (ok, len(patched)))
    log("自检通过，文件 %d 字节" % dst_path.stat().st_size)

    # 清单：只更新这一个包
    raw = SHELL.read_bytes()
    env2 = UnityPy.load(str(SHELL))
    target = find_resdata(env2)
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
    shutil.copyfile(SHELL, CDN / "ResConfigLocal.pre_criscript.bak")
    sc["resVison"] = str(int(sc["resVison"]) + 1)
    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target.set_raw_data(new_raw)
    write_bundle(env2.file.save(packer="lz4"), SHELL.name, CDN)
    log("清单已写：resVison=%s" % sc["resVison"])
    log("完成。重启 gfserver + 重启客户端（会重下这 1 个包）")


if __name__ == "__main__":
    main()
