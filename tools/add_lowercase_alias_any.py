"""给任意包的容器键补全小写别名（只加别名，不改指向对象）。

用于 icon 之外的包：客户端 ResManager 按**全小写路径**取对象（M17 实证），
凡是容器键大小写不是全小写的包，客户端都会取不到（日志表现为
"<ab>包无<path>对象"）。本工具对每个键补一条 `key.lower()` 的副本，指向同一
对象；原键保留，避免影响其它按原串取资源的代码路径。

用法（逐个包串行，结果走 stdout）：
  python tools/add_lowercase_alias_any.py --bundle <android3060 内文件名> > out.ab
"""
import argparse
import copy
import os
import sys

import UnityPy

GFROOT = r"D:\claude\gf\gfserver"                  # 锚定根（不向上推导）
BUNDLES = os.path.join(GFROOT, "server", "data", "cdn", "android3060")


def log(msg):
    sys.stderr.write(str(msg) + "\n")
    sys.stderr.flush()


def _safe_bundle_path(name):
    if not name or name != os.path.basename(name) or not name.endswith(".ab"):
        return None
    if any(c not in "0123456789abcdefghijklmnopqrstuvwxyz"
                   "ABCDEFGHIJKLMNOPQRSTUVWXYZ._-" for c in name):
        return None
    return os.path.join(BUNDLES, name)


def _key_of(e):
    return e[0] if isinstance(e, (list, tuple)) else e["first"]


def _with_key(e, key):
    e2 = copy.deepcopy(e)
    if isinstance(e2, tuple):
        return (key, e2[1])
    if isinstance(e2, list):
        e2[0] = key
        return e2
    e2["first"] = key
    return e2


def add_aliases(env, ext_alias=False):
    """补小写别名；ext_alias=True 时再补一条换扩展名的别名
    （实证：客户端对基地背景/活动横幅按 .jpg 取名，而 PC 包内是 .png）。"""
    added = 0
    total = 0
    for o in env.objects:
        if o.type.name != "AssetBundle":
            continue
        tt = o.read_typetree()
        cont = tt.get("m_Container", [])
        total += len(cont)
        have = {_key_of(e) for e in cont}
        extra = []
        for e in cont:
            k = _key_of(e)
            low = k.lower()
            if low != k and low not in have:
                extra.append(_with_key(e, low))
                have.add(low)
                added += 1
            if not ext_alias:
                continue
            for src, dst in ((".png", ".jpg"), (".jpg", ".png")):
                if k.lower().endswith(src):
                    alt = k[: -len(src)] + dst
                    if alt not in have:
                        extra.append(_with_key(e, alt))
                        have.add(alt)
                        added += 1
        if extra:
            tt["m_Container"] = cont + extra
            o.save_typetree(tt)
    return added, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--ext-alias", action="store_true",
                    help="同时补 .jpg/.png 互换扩展名的别名")
    a = ap.parse_args()

    path = _safe_bundle_path(a.bundle)
    if path is None or not os.path.isfile(path):
        sys.exit("unsafe or missing bundle: %r" % a.bundle[:60])
    env = UnityPy.load(path)
    added, total = add_aliases(env, ext_alias=a.ext_alias)
    log("%s: container %d -> +%d aliases (ext_alias=%s)"
        % (a.bundle[:46], total, added, a.ext_alias))
    data = env.file.save(packer="lz4")
    log("out %d bytes (orig %d)" % (len(data), os.path.getsize(path)))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
