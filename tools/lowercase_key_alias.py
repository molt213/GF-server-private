"""M17 定案工具：icon 包的容器键统一指向 Texture2D，并补一条**全小写**别名。

实证链（2026-10-07）：
- 客户端 LoadAbAsync 用 `ab.LoadAssetAsync(<path>)` 取对象，失败打 "<ab>包无<path>对象"；
- 包里容器键是 `Assets/Resources/DaBao/Pics/Icons/Item/Core.png`（与请求串逐字符相同）
  仍然取不到 ⇒ 匹配不是按"请求串原样"；
- 给同一个包补一条 `assets/resources/dabao/pics/icons/item/core.png`（全小写）后，
  该图标立刻不再报错，同包未动的图标继续报错 ⇒ 客户端实际按**全小写**口径查找；
- 命中之后客户端又报 `InvalidCastException: Unable to cast object of type
  'Sprite' to type 'Texture2D'`（CommonIconController.Init ← LoadAttendanceIcons）
  ⇒ 图标路径要取到的是 **Texture2D**（客户端自己拿贴图建 Sprite），
  之前"保留 Sprite 条目"的去重方向是错的。

所以本工具做两件事（只动 /pics/icons/item/ 下的键）：
1. 把每个图标键的 PPtr 改指到**同名 Texture2D**；
2. 给大小写不是全小写的键补一条全小写别名（同样指 Texture2D）。

用法（逐个包串行，结果走 stdout）：
  python tools/lowercase_key_alias.py --bundle <android3060 内文件名> > out.ab
  python tools/lowercase_key_alias.py --list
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


def _pid_of(e):
    return e[1]["asset"]["m_PathID"] if isinstance(e, (list, tuple)) else \
        e["second"]["asset"]["m_PathID"]


def _with_key(e, key):
    e2 = copy.deepcopy(e)
    if isinstance(e2, tuple):
        return (key, e2[1])
    if isinstance(e2, list):
        e2[0] = key
        return e2
    e2["first"] = key
    return e2


def _with_pid(e, pid):
    e2 = copy.deepcopy(e)
    if isinstance(e2, tuple):
        e2[1]["asset"]["m_PathID"] = pid
    elif isinstance(e2, list):
        e2[1]["asset"]["m_PathID"] = pid
    else:
        e2["second"]["asset"]["m_PathID"] = pid
    return e2


ICON_MARK = "/pics/icons/item/"


def fix_icon_keys(env):
    """返回 (改指条数, 新增小写别名数)。"""
    tex_by_stem = {}
    for o in env.objects:
        if o.type.name != "Texture2D":
            continue
        try:
            nm = o.read().m_Name
        except Exception:
            continue
        if nm:
            tex_by_stem[nm.lower()] = o.path_id

    repointed = added = 0
    for o in env.objects:
        if o.type.name != "AssetBundle":
            continue
        tt = o.read_typetree()
        cont = tt.get("m_Container", [])
        new_cont = []
        for e in cont:
            k = _key_of(e)
            if ICON_MARK not in k.lower():
                new_cont.append(e)
                continue
            stem = k.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
            tex = tex_by_stem.get(stem)
            if tex is not None and _pid_of(e) != tex:
                e = _with_pid(e, tex)
                repointed += 1
            new_cont.append(e)
        have = {_key_of(e) for e in new_cont}
        extra = []
        for e in new_cont:
            k = _key_of(e)
            low = k.lower()
            if low == k or low in have:
                continue
            extra.append(_with_key(e, low))
            have.add(low)
            added += 1
        if extra:
            new_cont = new_cont + extra
        tt["m_Container"] = new_cont
        o.save_typetree(tt)
    return repointed, added


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    if a.list or not a.bundle:
        for fn in sorted(os.listdir(BUNDLES)):
            if fn.endswith(".ab"):
                sys.stderr.write(fn + "\n")
        return

    path = _safe_bundle_path(a.bundle)
    if path is None or not os.path.isfile(path):
        sys.exit("unsafe or missing bundle: %r" % a.bundle[:60])
    env = UnityPy.load(path)
    repointed, added = fix_icon_keys(env)
    log("%s: repointed %d keys -> Texture2D, +%d lowercase aliases"
        % (a.bundle[:46], repointed, added))
    data = env.file.save(packer="lz4")
    log("out %d bytes (orig %d)" % (len(data), os.path.getsize(path)))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
