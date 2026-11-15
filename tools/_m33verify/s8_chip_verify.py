"""S8 复核：resource_profiles / SangvisChipDevelopMapData.listPosData + 5093 芯片表 + 清单一致性。

只读。用法：python s8_chip_verify.py [--lua]
  --lua  额外转储 assettextlpatch.ab 里 SangvisChipDevelopUIController* 的部署内容
"""
import argparse
import hashlib
import os
import struct
import sys
import zipfile
from pathlib import Path

import UnityPy

BASE = Path(r"D:\claude\gf\gfserver\tools")
sys.path.insert(0, str(BASE))
import trim_manifest as tm  # noqa: E402
import stc_patch as sp      # noqa: E402

CDN = Path(r"D:\claude\gf\gfserver\server\data\cdn")
ANDROID = CDN / "android3060"
BAK = CDN / "_bak_android"
SHELL = CDN / "ResConfigLocal"
LUA_BUNDLE = ANDROID / "00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab"
LUA_KEY = b"lvbb3zfc3faa8mq1rx0r0gl61b4338fa"


def xor_stream(b):
    return bytes(v ^ LUA_KEY[i % 32] for i, v in enumerate(b))


def norm(name):
    return tm.norm(name)


def find_bundle():
    hits = [fn for fn in os.listdir(ANDROID)
            if fn.endswith(".ab") and norm(fn[:-3]).endswith("resourceprofiles")]
    return [ANDROID / h for h in hits]


# --------------------------------------------------------------- listPosData
def decode_chippos(path):
    """返回 (name, count, entries[(id,x,y,scale)], raw_len, script_pid)"""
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
        raise SystemExit("no SangvisChipDevelopMapData MonoScript in %s" % path)
    mb = None
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        raw = o.get_raw_data()
        if len(raw) < 40:
            continue
        _, spid = struct.unpack_from("<iq", raw, 16)
        if spid == script_pid:
            mb = o
            break
    if mb is None:
        raise SystemExit("no MapData MonoBehaviour in %s" % path)
    raw = mb.get_raw_data()
    nlen = struct.unpack_from("<i", raw, 28)[0]
    name = raw[32:32 + nlen].decode("utf-8", "replace")
    off = 32 + nlen
    cnt = struct.unpack_from("<i", raw, off)[0]
    ents = []
    for i in range(cnt):
        eid, x, y, sc = struct.unpack_from("<ifff", raw, off + 4 + i * 16)
        ents.append((eid, x, y, sc))
    # 尾部剩余字节
    tail = len(raw) - (off + 4 + cnt * 16)
    return name, cnt, ents, len(raw), tail


def report_pos(path, label):
    name, cnt, ents, rl, tail = decode_chippos(path)
    print("[%s] %s" % (label, path.name))
    print("   m_Name=%r  raw=%d B  条目=%d  尾部剩余=%d B" % (name, rl, cnt, tail))
    for e in ents:
        print("     id=%-6d x=%-12.4f y=%-12.4f scale=%.4f" % e)
    return cnt, ents


# ------------------------------------------------------------------ manifest
def manifest_check():
    data = (ANDROID / [f for f in os.listdir(ANDROID)
                       if norm(f[:-3]).endswith("resourceprofiles")][0]).read_bytes()
    sha = hashlib.sha1(data).hexdigest().upper()
    dashed = "-".join(sha[i:i + 2] for i in range(0, 40, 2))
    env = UnityPy.load(str(SHELL))
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    mono = None
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                mono = o
                break
        except Exception:
            continue
    if mono is None and len(monos) == 1:
        mono = monos[0]
        try:
            nm = mono.read().m_Name
        except Exception as e:
            nm = "<read() 失败: %r>" % (e,)
        print("[清单] 壳里唯一 MonoBehaviour 不叫 ResData（m_Name=%r），按 fix 脚本同款兜底使用" % (nm,))
    if mono is None:
        raise SystemExit("ResConfigLocal: no ResData")
    head, sc, lists, enc, tail_off = tm.parse(mono.get_raw_data())
    print("[清单] resVison=%s" % sc.get("resVison"))
    print("[清单] 磁盘 %s: %d B  sha1=%s" % ("resource_profiles", len(data), dashed))
    found = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(str(it.get("assetBundleName") or "")) == norm("resource_profiles"):
                found += 1
                ok_h = (it.get("fileHash") == dashed)
                ok_hs = (list(it.get("fileHashs") or []) == [dashed])
                ok_sz = (it.get("sizeOriginal") == len(data)
                         and it.get("sizeCompress") == len(data))
                print("   [%s] name=%s fileHash=%s match=%s fileHashs=%s match=%s "
                      "sizeOriginal=%s sizeCompress=%s match=%s crc=%s"
                      % (lst, it.get("assetBundleName"), it.get("fileHash"), ok_h,
                         it.get("fileHashs"), ok_hs, it.get("sizeOriginal"),
                         it.get("sizeCompress"), ok_sz, it.get("crc")))
                print("       path=%r" % (it.get("path") or it.get("assetBundlePath")
                                          or it.get("assetPath"),))
    if not found:
        print("   !! 清单里没有 resource_profiles 条目")
    return found


# ----------------------------------------------------------------- 5093 芯片
def chip_table():
    zp = CDN / "stc_package.zip"
    b = sp.load_table(str(zp), "5093")
    fid, types, blocks = sp.parse_container(b)
    rows = [r for _, blk in blocks for r in blk]
    print("[5093] 表号=%d 列数=%d 类型=%r 行数=%d" % (fid, len(types), types, len(rows)))
    for r in rows[:2]:
        print("   示例行: %r" % (r,))
    return types, rows


# ------------------------------------------------------------ lua patch 部署
def lua_patch_dump(path=None):
    path = Path(path) if path else LUA_BUNDLE
    env = UnityPy.load(str(path))
    print("[lua 包] %s (%d B)" % (path.name, path.stat().st_size))
    # container path -> obj
    container = {}
    try:
        for p, o in env.container.items():
            container[o.path_id] = p
    except Exception as e:
        print("   container 枚举失败: %r" % (e,))
    names = {}
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        try:
            d = o.read()
        except Exception:
            continue
        nm = d.m_Name
        if "SangvisChip" not in nm and nm != "PatchList.lua":
            continue
        cur = d.m_Script
        if isinstance(cur, str):
            cur = cur.encode("utf-8", "ignore")
        plain = xor_stream(bytes(cur))
        names.setdefault(nm, []).append((o.path_id, plain))
    for nm in sorted(names):
        for pid, plain in names[nm]:
            print("   TextAsset %r path_id=%d container=%r %d B"
                  % (nm, pid, container.get(pid), len(plain)))
            if nm == "PatchList.lua":
                txt = plain.decode("utf-8", "ignore")
                for i, ln in enumerate(txt.split("\n")):
                    if "SangvisChip" in ln:
                        print("       PatchList:%d: %s" % (i + 1, ln.strip()))
            else:
                for i, ln in enumerate(plain.decode("utf-8", "ignore").split("\n")):
                    print("       %3d| %s" % (i + 1, ln.rstrip()))
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lua", action="store_true")
    ap.add_argument("--lua-bak", action="store_true",
                    help="转储 assettextlpatch 的 .pre_luapatch.bak（改前原件）")
    a = ap.parse_args()

    bundles = find_bundle()
    print("[包] resource_profiles 命中 %d 个: %r" % (len(bundles), [p.name for p in bundles]))
    cur = bundles[0]
    c_n, c_ents = report_pos(cur, "当前")
    baks = list(BAK.glob("*resourceprofiles.ab.pre_chipmappos.bak"))
    if baks:
        b_n, b_ents = report_pos(baks[0], "修复前备份")
        # 字节级：只应多出末尾 16 字节
        cb = cur.read_bytes()
        bb = baks[0].read_bytes()
        print("[对比] 包体积 %d -> %d (+%d)" % (len(bb), len(cb), len(cb) - len(bb)))
        print("[对比] 备份 13 条 id/pos 与当前前 13 条逐项相同: %s"
              % (b_ents == c_ents[:b_n],))
        print("[对比] 当前多出条目: %r" % (c_ents[b_n:],))
    else:
        print("[备份] 未找到 .pre_chipmappos.bak")

    print()
    manifest_check()

    print()
    types, rows = chip_table()
    print("[5093] 全表 id (col0) = %r" % [r[0] for r in rows])

    if a.lua:
        print()
        lua_patch_dump()
    if a.lua_bak:
        print()
        b = BAK / "00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab.pre_luapatch.bak"
        if b.exists():
            lua_patch_dump(b)
        else:
            print("[lua 备份] 不存在 %s" % b)


if __name__ == "__main__":
    main()
