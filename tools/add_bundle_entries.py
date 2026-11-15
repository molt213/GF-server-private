"""M18: 给「盘上有包、清单里没有条目」的资源包补清单条目（受控版 inject-all）。

为什么需要：客户端跨包引用（材质 m_FileID -> archive:/cab-<hash>）只在目标包
**被加载**时才解析得出来，而客户端按清单里的 assetBundleName 决定加载谁。我们
M4 重打包出来的 137 个 skin spine 包（character_<code>_spine）没有清单条目 →
客户端从不请求 → resourcespineadd.ab 里 prefab 的 Renderer.sharedMaterial = null
→ GashaSkinDisplayController.UpdateSkin 空检查抛 NRE（实机 2026-10-08：
character_ukm2000_11702_spine 请求 0 次，character_art556_1803_spine 请求 8 次，
后者正常）。

只处理命令行点名的包；为每个包建一条 Add 条目（hashString = 文件名 32-hex 前缀，
fileHash = 客户端协议的 SHA-1 逐文件校验值），并把包内全部容器路径写成
assetAllRes 行（hashCode 从现有最大值顺延）。

用法：
  python add_bundle_entries.py --in-raw tmp_resdata2.raw --out-bundle tmp_new.bundle \
      --res-vison 190123 character_ukm2000_11702_spine ...
  python add_bundle_entries.py --in-raw tmp_resdata2.raw --list-missing

路径口径：--in-raw/--out-bundle 只取纯文件名，固定落在 WORK_ROOT（常量）下。
"""
import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

ROOT = os.path.dirname(BASE)                       # .../gfserver
WORK_ROOT = Path(os.path.dirname(ROOT))            # .../gf   （临时文件都放这儿）
CDN = os.path.join(ROOT, "server", "data", "cdn")
BUNDLES = os.path.join(CDN, "android3060")
SHELL = os.path.join(CDN, "ResConfigLocal")

norm = tm.norm


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def work_file(name):
    """只接受纯文件名，固定落在 WORK_ROOT 下。"""
    if not name or name != os.path.basename(name):
        raise SystemExit("只接受纯文件名: %r" % name)
    if name in (".", "..") or "/" in name or "\\" in name:
        raise SystemExit("非法文件名: %r" % name)
    return WORK_ROOT / name


def ab_name_and_containers(path):
    """(包内 AssetBundle.m_Name, [(容器路径, 对象名)])。"""
    env = UnityPy.load(str(path))
    ab = ""
    cont = []
    names = {}
    for o in env.objects:
        if o.type.name == "AssetBundle" and not ab:
            try:
                d = o.read()
                ab = d.m_Name or ""
                cont = [(p, i) for p, i in (getattr(d, "m_Container", None) or [])]
            except Exception:
                pass
        else:
            try:
                names[o.path_id] = getattr(o.read(), "m_Name", "") or ""
            except Exception:
                continue
    out = []
    for p, info in cont:
        pid = getattr(getattr(info, "asset", None), "m_PathID", None)
        out.append((p, names.get(pid, "")))
    return ab, out


def path_key_of(container, obj_name):
    low = container.lower()
    ext = low.rsplit(".", 1)[-1] if "." in low else ""
    d = low.rsplit("/", 1)[0]
    leaf = (obj_name + "." + ext) if (obj_name and ext) else low.rsplit("/", 1)[-1]
    return "%s/%s" % (d, leaf)


def bundle_files():
    out = []
    for fn in sorted(os.listdir(BUNDLES)):
        if not fn.endswith(".ab"):
            continue
        p = os.path.join(BUNDLES, fn)
        if os.path.isfile(p):
            out.append((norm(fn[:-3]), p))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", help="要补条目的包名（清单 assetBundleName）")
    ap.add_argument("--in-raw", help="现有清单 raw resdata 的文件名（放仓库根）")
    ap.add_argument("--out-bundle", help="输出新清单 bundle 的文件名（放仓库根）")
    ap.add_argument("--res-vison")
    ap.add_argument("--list-missing", action="store_true")
    a = ap.parse_args()

    files = bundle_files()
    raw_p = work_file(a.in_raw)

    if a.list_missing:
        lists = tm.parse(raw_p.read_bytes())[2]
        keys = {norm(it["assetBundleName"])
                for lst in ("Base", "Add") for it in lists[lst]}
        n = 0
        for k, p in files:
            if not any(k.endswith(key) for key in keys):
                print(os.path.basename(p))
                n += 1
        log("missing=%d" % n)
        return

    if not a.names or not a.in_raw or not a.out_bundle:
        sys.exit("需要 names + --in-raw + --out-bundle")
    out_p = work_file(a.out_bundle)

    raw = raw_p.read_bytes()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison
    have = {norm(it["assetBundleName"]) for lst in ("Base", "Add") for it in lists[lst]}
    mx = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            for res in it.get("assetAllRes") or []:
                mx = max(mx, int(res.get("hashCode") or 0))

    added = 0
    for want in a.names:
        wkey = norm(want)
        if wkey in have:
            log("  %-46s 已有条目 -> skip" % want)
            continue
        hits = [p for k, p in files if k == wkey or k.endswith(wkey)]
        if len(hits) != 1:
            log("  %-46s 命中 %d 个文件 -> skip" % (want, len(hits)))
            continue
        path = hits[0]
        ab, cont = ab_name_and_containers(path)
        if not ab:
            log("  %-46s 读不到包名 -> skip" % want)
            continue
        m = re.match(r"^([0-9a-fA-F]{32,62})", os.path.basename(path))
        hs = m.group(1).lower() if m else hashlib.sha256(ab.encode()).hexdigest()[:32]
        items = []
        for cpath, oname in cont:
            if not oname:
                continue
            mx += 1
            items.append({"pathKey": path_key_of(cpath, oname), "resName": "",
                          "abName": ab, "prefabName": "", "hashCode": mx,
                          "packing": False, "hasCodes": []})
        size = os.path.getsize(path)
        sha = tm.sha1_dashed(path)
        lists["Add"].append({"assetBundleName": ab, "resname": hs + ab,
                             "hashString": hs, "fileHash": sha, "fileHashs": [sha],
                             "crc": 0, "sizeOriginal": size, "sizeCompress": size,
                             "assetAllRes": items})
        have.add(wkey)
        added += 1
        log("  %-46s +条目 (%d assets)" % (ab, len(items)))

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
    out_p.write_bytes(env.file.save(packer="lz4"))
    log("added %d entries -> %s" % (added, out_p))


if __name__ == "__main__":
    main()
