"""给 SangvisChipDevelop MapData 预制体补缺失的芯片位置条目。

背景（2026-10-12 实机 + Lua 热修 + 反汇编定案）：
- 协议控制中心「芯片研发」的节点位置来自预制体
  `ProfilesConfig/SangvisChipMap/MapData`（resource_profiles 包）里
  SangvisChipDevelopMapData 组件的 listPosData 数组
  （Lua: SangvisChipDevelopUIController.LoadMapConfig → dictChipPos[pos.id]）。
- 官方最终数据里 5093（芯片表）有 14 个芯片（1001-1005/2003/2004/3001-3006/**4001 指挥**），
  但 MapData 的 listPosData 只有 13 条（没有 4001）→ 客户端
  `芯片缺少位置信息！id: 4001` → 节点以模板默认值渲染（ChipName/24:00:00/尚未研发）。
  我方包与 PC 原件逐字节一致（251 张 stc 表 + 该预制体 raw 全同）= 官方遗留 bug。
- 本工具给 listPosData 追加 4001 一条（默认放 光环型 区下方空位），
  重打包 resource_profiles 并同步清单 fileHash/size + resVison。

用法：
  python fix_chipmap_pos.py [--id 4001] [--x 700] [--y -1250] [--dry]
"""
import argparse
import hashlib
import os
import struct
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)
CDN = Path(ROOT, "server", "data", "cdn")
ANDROID = CDN / "android3060"
SHELL = CDN / "ResConfigLocal"
BACKUP = CDN / "_bak_android"

norm = tm.norm


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def find_bundle(name):
    key = norm(name)
    hits = [fn for fn in os.listdir(ANDROID)
            if fn.endswith(".ab") and norm(fn[:-3]).endswith(key)]
    if len(hits) != 1:
        raise SystemExit("resource_profiles 命中 %d 个文件: %r" % (len(hits), hits))
    return ANDROID / hits[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int, default=4001)
    ap.add_argument("--x", type=float, default=700.0)
    ap.add_argument("--y", type=float, default=-1250.0)
    ap.add_argument("--scale", type=float, default=1.0002)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    path = find_bundle("resourceprofiles")
    log("bundle: %s" % path.name)
    env = UnityPy.load(str(path))

    script_pid = None
    for o in env.objects:
        if o.type.name == "MonoScript":
            try:
                if o.read().m_ClassName == "SangvisChipDevelopMapData":
                    script_pid = o.path_id
            except Exception:
                continue
    if script_pid is None:
        raise SystemExit("包里没有 SangvisChipDevelopMapData 脚本")

    mb = None
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        raw = o.get_raw_data()
        if len(raw) < 40:
            continue
        _, sp = struct.unpack_from("<iq", raw, 16)
        if sp == script_pid:
            mb = o
            break
    if mb is None:
        raise SystemExit("没有 MapData 的 MonoBehaviour")

    raw = mb.get_raw_data()
    nlen = struct.unpack_from("<i", raw, 28)[0]
    off = 32 + nlen
    cnt = struct.unpack_from("<i", raw, off)[0]
    log("现有 listPosData: %d 条" % cnt)
    ids = [struct.unpack_from("<i", raw, off + 4 + i * 16)[0] for i in range(cnt)]
    already = a.id in ids
    if already:
        log("id=%d 已在表里，跳过包改写，仅同步清单" % a.id)
    log("ids: %r" % ids)

    if not already:
        entry = struct.pack("<ifff", a.id, a.x, a.y, a.scale)
        new_raw = (raw[:off] + struct.pack("<i", cnt + 1)
                   + raw[off + 4: off + 4 + cnt * 16] + entry
                   + raw[off + 4 + cnt * 16:])
        log("新条目 id=%d pos=(%.0f, %.0f) scale=%.4f；raw %d -> %d 字节"
            % (a.id, a.x, a.y, a.scale, len(raw), len(new_raw)))
        if a.dry:
            log("dry run：未写文件")
            return

        BACKUP.mkdir(exist_ok=True)
        bak = BACKUP / (path.name + ".pre_chipmappos.bak")
        if not bak.exists():
            bak.write_bytes(path.read_bytes())
            log("备份 %s" % bak.name)

        mb.set_raw_data(new_raw)
        out = path.parent / ("_new_" + path.name)
        out.write_bytes(env.file.save(packer="lz4"))
        os.replace(str(out), str(path))
        log("新包 %d 字节" % path.stat().st_size)
    elif a.dry:
        log("dry run：未写文件")
        return

    data = path.read_bytes()

    # 同步清单：fileHash（大写 SHA-1）+ size + resVison
    shell_env = UnityPy.load(str(SHELL))
    monos = [o for o in shell_env.objects if o.type.name == "MonoBehaviour"]
    resdata = None
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                resdata = o
                break
        except Exception:
            continue
    if resdata is None and len(monos) == 1:
        resdata = monos[0]
    if resdata is None:
        raise SystemExit("清单壳里没有 ResData")
    sraw = resdata.get_raw_data()
    head, sc, lists, enc, tail_off = tm.parse(sraw)

    # SHA-1 不是安全选择：游戏清单本身记的就是 SHA-1，客户端校验器按同一算法比对
    # （与 audit_manifest.py 同口径），换别的算法客户端就不认了。
    h = hashlib.sha1(data).hexdigest().upper()
    dashed = "-".join(h[i:i + 2] for i in range(0, 40, 2))
    hit = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(it["assetBundleName"]) == norm("resource_profiles"):
                it["fileHash"] = dashed
                it["fileHashs"] = [dashed]
                it["crc"] = 0
                # 客户端按体积校验缓存（M33 实证）：体积必须同步，否则不触发重下
                it["sizeOriginal"] = len(data)
                it["sizeCompress"] = len(data)
                hit += 1
    log("清单 resource_profiles 条目更新 %d 处，fileHash=%s size=%d" % (hit, dashed, len(data)))
    try:
        sc["resVison"] = str(int(sc.get("resVison") or 0) + 1)
    except Exception:
        pass
    log("resVison -> %s" % sc.get("resVison"))

    new_sraw = tm.serialize(head, sc, lists, enc) + sraw[tail_off:]
    resdata.set_raw_data(new_sraw)
    tmp = SHELL.parent / "_ResConfigLocal.new"
    tmp.write_bytes(shell_env.file.save(packer="lz4"))

    os.replace(str(tmp), str(SHELL))
    log("完成：清单已更新（包%s）" % ("已替换" if not already else "此前已替换"))


if __name__ == "__main__":
    main()
