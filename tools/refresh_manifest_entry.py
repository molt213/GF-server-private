"""按名字子串刷新清单条目的 fileHash/size（磁盘现值为准），产物走 stdout。

与 remap_icon_manifest.py 的区别：那个工具靠"磁盘文件名以清单名结尾"找文件，
只适用于我们自己造名的条目；本工具直接用 `--file` 指定磁盘文件，因此
PC 名（32hex 前缀）与清单名（62 字符前缀）不一致的条目也能刷。

用法：
  python tools/refresh_manifest_entry.py --substr charactercommander \
      --file server/data/cdn/android3060/f573...charactercommander.ab \
      --res-vison 190122 > tools/_manifest_new
"""
import argparse
import os
import sys

import UnityPy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trim_manifest as tm  # noqa: E402

GFROOT = r"D:\claude\gf\gfserver"
MANIFEST = os.path.join(GFROOT, "server", "data", "cdn", "ResConfigLocal")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=MANIFEST)
    ap.add_argument("--substr", required=True)
    ap.add_argument("--exact", action="store_true",
                    help="归一化后必须完全等于 --substr（默认是包含匹配）")
    ap.add_argument("--file", required=True, help="磁盘上的包（相对 GFROOT 或绝对）")
    ap.add_argument("--res-vison", default=None)
    a = ap.parse_args()

    fp = a.file if os.path.isabs(a.file) else os.path.join(GFROOT, a.file)
    if not os.path.isfile(fp):
        sys.exit("missing file: " + fp)
    key = tm.norm(a.substr)

    with open(a.manifest, "rb") as f:
        raw_file = f.read()
    if raw_file[:7] == b"UnityFS":
        env0 = UnityPy.load(a.manifest)
        blk = None
        for o in env0.objects:
            if o.type.name == "MonoBehaviour":
                try:
                    if o.read().m_Name == "ResData":
                        blk = o.get_raw_data()
                        break
                except Exception:
                    continue
        if blk is None:
            sys.exit("no ResData in " + a.manifest)
        raw = blk
    else:
        raw = raw_file

    head, sc, lists, enc, tail_off = tm.parse(raw)
    if a.res_vison:
        sc["resVison"] = a.res_vison

    sha = tm.sha1_dashed(fp)
    size = os.path.getsize(fp)
    hit = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            nm = tm.norm(it["assetBundleName"])
            if a.exact:
                if nm != key:
                    continue
            elif key not in nm:
                continue
            log("entry %s: %s -> %s  size %s -> %d"
                % (lst, it["assetBundleName"], sha,
                   it.get("sizeCompress"), size))
            it["fileHash"] = sha
            it["fileHashs"] = [sha]
            it["sizeOriginal"] = size
            it["sizeCompress"] = size
            hit += 1
    if not hit:
        sys.exit("no manifest entry matched %r" % a.substr)
    log("resVison=%s entries refreshed=%d" % (sc.get("resVison"), hit))

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    env = UnityPy.load(a.manifest)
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
        sys.exit("no ResData MonoBehaviour")
    target.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    log("spliced -> %d bytes" % len(out))
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()


main()
