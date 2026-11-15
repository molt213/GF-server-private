"""实验：把 resource_icon_item* 包内 Unity 对象的 m_Name 改成客户端请求的路径串。

背景：客户端日志 `resource_icon_itemc包无Assets/Resources/DaBao/Pics/Icons/Item/Core.png对象`
—— 包内容器键（m_Container）明明已是该路径，仍报"无对象"，说明查找不是按容器键，
而是按对象名（m_Name）。本工具把指定对象改名成候选串，用来验证命名口径。

用法：
  python tools/rename_icon_assets.py --bundle <android3060 内文件名> \
        --map '{"Core": "Assets/Resources/DaBao/Pics/Icons/Item/Core.png"}' > out.ab

只读 android3060 的包；结果从 stdout 输出（由调用方重定向），符合工具写盘约束。
"""
import argparse
import json
import os
import sys

import UnityPy

GFROOT = r"D:\claude\gf\gfserver"                  # 锚定根（不向上推导）
BUNDLES = os.path.join(GFROOT, "server", "data", "cdn", "android3060")


def log(msg):
    sys.stderr.write(str(msg) + "\n")
    sys.stderr.flush()


def _safe_bundle_path(name):
    """只允许 android3060 下的 .ab 文件名，禁路径分隔与穿越。"""
    if not name or name != os.path.basename(name):
        return None
    if any(c not in "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ._-"
           for c in name):
        return None
    if not name.endswith(".ab"):
        return None
    return os.path.join(BUNDLES, name)


def rename_bytes(env, mapping):
    """按 m_Name 精确匹配改名（Sprite/Texture2D 都改）。返回改动数。"""
    n = 0
    for o in env.objects:
        if o.type.name not in ("Sprite", "Texture2D"):
            continue
        tt = o.read_typetree()
        old = tt.get("m_Name")
        new = mapping.get(old)
        if new is None:
            continue
        tt["m_Name"] = new
        o.save_typetree(tt)
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--map", required=True, help="JSON: 旧对象名 -> 新对象名")
    a = ap.parse_args()

    path = _safe_bundle_path(a.bundle)
    if path is None or not os.path.isfile(path):
        sys.exit("unsafe or missing bundle name: %r" % a.bundle[:60])
    mapping = json.loads(a.map)

    env = UnityPy.load(path)
    n = rename_bytes(env, mapping)
    log("renamed %d objects (map %d) in %s" % (n, len(mapping), a.bundle[:50]))
    data = env.file.save(packer="lz4")
    log("out bytes: %d (orig %d)" % (len(data), os.path.getsize(path)))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
