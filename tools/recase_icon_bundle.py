"""M17: recase resource_icon_item* bundle container paths (stdout emitter).

The client queries item icons as
    Assets/Resources/DaBao/Pics/Icons/Item/<Name>.png
(CamelCase dirs; <Name> = item-table 5000 col3 exact case) and resolves the
object inside the bundle CASE-SENSITIVELY, while our repacked icon bundles
carry lowercase containers (`assets/resources/dabao/pics/icons/item/core.png`).
Every lookup misses ("resource_icon_item包无...对象") - white icons in the
warehouse, mall and the sign-in grid.

This tool prints the RECASED bundle bytes to STDOUT (one bundle per call,
same deployment pattern as trim_manifest); diagnostics go to STDERR.
Container keys under the icon dir are rewritten; PPtr values and the CAB
name are untouched.  The caller redirects stdout over the original file and
must rebuild the manifest afterwards (fileHash changes).

Usage:
  python tools/recase_icon_bundle.py --list
  python tools/recase_icon_bundle.py --bundle <filename.ab> > out.ab
"""
import argparse
import json
import os
import struct
import sys
import zipfile

import UnityPy

GFROOT = r"D:\claude\gf\gfserver"                  # 锚定根（不向上推导）
BUNDLES = os.path.normpath(os.path.join(
    GFROOT, "server", "data", "cdn", "android3060"))
STC_ZIP = os.path.normpath(os.path.join(
    GFROOT, "server", "data", "cdn", "stc_package.zip"))
IDX = os.path.join(GFROOT, "tools", "_container_index.jsonl")

# 观测到的客户端查询大小写（logcat "resource_icon_item包无" 实录）
ALIAS = {
    "checked": "Checked",
    "memory_pieces": "Memory_pieces",
    "furniture_coin": "Furniture_Coin",
}
NEW_PREFIX = "Assets/Resources/DaBao/Pics/Icons/Item/"


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def _safe_bundle_path(name):
    """白名单目录内的绝对路径；拒绝任何越出 BUNDLES 的名字。"""
    if os.sep in name or (os.altsep or "/") in name or name.startswith("."):
        return None
    p = os.path.normpath(os.path.join(BUNDLES, name))
    if p != BUNDLES and not p.startswith(BUNDLES + os.sep):
        return None
    return p


def item_case_map():
    """5000.stc col3（图标名）lower 转 exact case。"""
    z = zipfile.ZipFile(STC_ZIP)
    b = z.read("5000.stc")
    _, _, nrows = struct.unpack_from("<HII", b, 0)
    ncols = b[10]
    types = b[11:11 + ncols]
    de = 11 + ncols
    k0, off0 = struct.unpack_from("<II", b, de)
    pos = off0 if de + 8 <= off0 <= len(b) - 4 else de
    out = {}
    for _ in range(nrows):
        row = []
        for t in types:
            if t == 0x05:
                row.append(struct.unpack_from("<i", b, pos)[0]); pos += 4
            elif t == 0x01:
                row.append(b[pos]); pos += 1
            elif t == 0x0B:
                ln = struct.unpack_from("<H", b, pos + 1)[0]; pos += 3
                row.append(b[pos:pos + ln].decode("utf-8", "replace")); pos += ln
            else:
                row.append(None)
        v = row[3]
        if isinstance(v, str) and v:
            out.setdefault(v.lower(), v)
    return out


def icon_files():
    """容器索引里图标文件名（lower 转 观测到的原样）。"""
    files = {}
    with open(IDX, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if not d.get("ab", "").startswith("resource_icon_item"):
                continue
            for c, _n in d.get("g") or []:
                low = c.lower()
                if "/pics/icons/item/" in low:
                    fn = c.rsplit("/", 1)[-1]
                    stem = fn.rsplit(".", 1)[0].lower()
                    files.setdefault(stem, fn.rsplit(".", 1)[0])
    return files


def recase_bytes(path, case_map, dedupe=True):
    """返回 (新包字节, 改写条数)。dedupe: 同一容器键若有 Texture2D+Sprite
    两个条目，只留 Sprite（客户端按路径取精灵；取到贴图会当 null）。"""
    env = UnityPy.load(path)
    changed = 0
    for o in env.objects:
        if o.type.name != "AssetBundle":
            continue
        tt = o.read_typetree()
        cont = tt.get("m_Container", [])

        # pathID -> 是否 Sprite（供去重判断）
        sprite_pids = set()
        for ob in env.objects:
            if ob.type.name == "Sprite":
                sprite_pids.add(ob.path_id)

        if dedupe:
            best = {}
            order = []
            for e in cont:
                k = e[0] if isinstance(e, (list, tuple)) else e["first"]
                if isinstance(e, (list, tuple)):
                    pid = e[1]["asset"]["m_PathID"]
                else:
                    pid = e["second"]["asset"]["m_PathID"]
                if k not in best:
                    best[k] = (e, pid)
                    order.append(k)
                elif pid in sprite_pids:
                    best[k] = (e, pid)
            new_cont = []
            dropped = len(cont) - len(order)
            for k in order:
                e = best[k][0]
                if isinstance(e, (list, tuple)):
                    new_cont.append((e[0], e[1]))
                else:
                    new_cont.append(e)
            if dropped:
                changed += dropped
                cont = new_cont
                tt["m_Container"] = cont

        for i, e in enumerate(cont):
            if isinstance(e, (list, tuple)):
                path_k = e[0]
            else:
                path_k = e["first"]
            low = path_k.lower()
            if "/pics/icons/item/" not in low:
                continue
            stem = path_k.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
            new = NEW_PREFIX + case_map.get(stem, stem) + ".png"
            if new == path_k:
                continue
            if isinstance(e, tuple):
                cont[i] = (new, e[1])
            elif isinstance(e, list):
                e[0] = new
            else:
                e["first"] = new
            changed += 1
        o.save_typetree(tt)
    return env.file.save(packer="lz4"), changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", help="android3060 内的 .ab 文件名")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    cm = item_case_map()
    own = icon_files()
    case_map = dict(own)
    case_map.update(cm)
    case_map.update(ALIAS)

    bundles = sorted(fn for fn in os.listdir(BUNDLES)
                     if fn.endswith(".ab") and "resourceiconitem" in fn)
    if a.list or not a.bundle:
        log("case map: %d (item %d + own %d + alias %d), bundles %d"
            % (len(case_map), len(cm), len(own), len(ALIAS), len(bundles)))
        for fn in bundles:
            log("  " + fn)
        return

    path = _safe_bundle_path(a.bundle)
    if path is None or not os.path.isfile(path):
        sys.exit("unsafe or missing bundle name: %r" % a.bundle[:60])
    data, changed = recase_bytes(path, case_map)
    log("recased %d container paths in %s -> %d bytes"
        % (changed, a.bundle[:50], len(data)))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
