"""把一个清单条目的 URL 名换成内容哈希，逼客户端重下该包。

背景（2026-10-10，商城「弹药」图标空白）：
`resource_icon_itema.ab` 的内容在 16:03 被重建（M17 口径：容器键 `.../ammo.png`
从指向 Sprite 改指 Texture2D），但客户端 15:55 已按**旧 URL 名**缓存过它；清单里
`hashString`/`resname` 没变 → 客户端认为「文件在」→ 永不重下 → 取图标时命中旧包
里的 Sprite → `InvalidCastException` → 图标空白。同批核对的 itemm/itemp/itemc/
assetshader 设备缓存与服务端 sha1 全一致，只有 itema 陈旧。

做法：把该条目的 `hashString` 换成磁盘文件的 sha1（40 hex），
`resname = hashString + assetBundleName`，同步 fileHash/fileHashs/sizeOriginal/
sizeCompress，`resVison` +1；其余字节原样保留（trim_manifest 只重写头部与列表段，
尾部原样拼接）。客户端下次取清单后按新 URL 名找不到本地文件 → 重下 → 内容一致。

用法：
  python tools/refresh_bundle_entry.py --bundle resource_icon_itema --dry
  python tools/refresh_bundle_entry.py --bundle resource_icon_itema
"""
import argparse
import hashlib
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

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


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


def raw_mono_name(o):
    """清单被本工具改写过之后 o.read() 会失败，退回裸字节里读 m_Name。"""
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
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        name = None
        try:
            name = o.read().m_Name
        except Exception:
            name = None
        if name is None:
            name = raw_mono_name(o)
        if name == "ResData":
            return o
    raise SystemExit("ResConfigLocal 里没有 ResData MonoBehaviour")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True,
                    help="要刷新的包名（归一化后缀匹配，如 resource_icon_itema）")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    p = find_bundle(a.bundle)
    blob = p.read_bytes()
    # 这里的 SHA-1 不是安全用途：客户端把 URL 名约定成 40 位十六进制内容哈希
    # （清单里所有 hashString 都是这个形状），换成 SHA-256 会变成 64 位、与
    # 客户端/cache 的命名口径不符。fileHash 也一直是 sha1 的「AA-BB-…」形状。
    new_hash = hashlib.sha1(blob).hexdigest()
    size = p.stat().st_size
    log("目标包：%s (%d B) sha1=%s" % (p.name, size, new_hash))

    env = UnityPy.load(str(SHELL))
    target = find_resdata(env)
    raw = target.get_raw_data()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    key = norm(a.bundle)

    hit = None
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(it.get("assetBundleName") or "") == key:
                hit = (lst, it)
                break
    if hit is None:
        raise SystemExit("清单里没有 %s 条目" % a.bundle)
    lst, it = hit
    fh = tm.sha1_dashed(str(p))
    log("清单[%s] 条目：hashString %s -> %s" %
        (lst, it.get("hashString"), new_hash))
    log("           resname    %s -> %s" %
        (it.get("resname"), new_hash + (it.get("assetBundleName") or "")))
    log("           fileHash   %s -> %s, size %s -> %d" %
        (it.get("fileHash"), fh, it.get("sizeOriginal"), size))
    log("           resVison   %s -> %s" % (sc["resVison"], int(sc["resVison"]) + 1))
    if a.dry:
        return

    bak = CDN / ("ResConfigLocal.pre_%s.bak" % key)
    if not bak.exists():
        shutil.copyfile(SHELL, bak)
        log("  备份 %s" % bak)
    it["hashString"] = new_hash
    it["resname"] = new_hash + (it.get("assetBundleName") or "")
    it["fileHash"] = fh
    it["fileHashs"] = [fh]
    it["crc"] = 0
    it["sizeOriginal"] = size
    it["sizeCompress"] = size
    sc["resVison"] = str(int(sc["resVison"]) + 1)
    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    (CDN / SHELL.name).write_bytes(out)
    log("  清单已写：resVison=%s" % sc["resVison"])
    log("完成。重启 gfserver 后客户端取清单会按新 URL 名重下该包。")


if __name__ == "__main__":
    main()
