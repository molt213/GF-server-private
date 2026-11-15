"""M17 实验：给一个 icon 包同时铺开"容器键变体 + 对象名变体"，用来定位
客户端 LoadAssetAsync 到底按什么匹配。

背景（反汇编实证）：
  ResManager.LoadAbAsync 里做的是
      ab = LoadFromFile(<本地文件>)
      o  = ab.LoadAssetAsync(<objPath>)
  失败时打日志 "<abName>包无<objPath>对象"。
  客户端传的 objPath 是全路径且带 STC 表里的原始大小写：
      Assets/Resources/DaBao/Pics/Icons/Item/IOP_Contract.png
  而包里容器键已经是这个串、对象名是短名（IOP_Contract），两边都对不上 ⇒
  用一个包里能同时覆盖多种口径的探针把匹配规则试出来。

spec JSON（--spec）：
  {"targets": {"Core": {"container": ["Core.png", "Core", "<lower path>"],
                        "sprite": "<name>", "texture": "<name>"}}}
  container 里给出"额外"要加的容器键（都是 .png 结尾或原样；相对
  Assets/Resources/DaBao/Pics/Icons/Item/ 目录仅给文件名时自动补全路径）。

结果从 stdout 输出（调用方重定向），符合工具写盘约束。
"""
import argparse
import json
import os
import sys

import UnityPy

GFROOT = r"D:\claude\gf\gfserver"                  # 锚定根（不向上推导）
BUNDLES = os.path.join(GFROOT, "server", "data", "cdn", "android3060")
ICON_DIR = "Assets/Resources/DaBao/Pics/Icons/Item"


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


def _full_key(name):
    if "/" in name:
        return name
    return ICON_DIR + "/" + name


def apply_variants(env, spec):
    """返回 (改名数, 新增容器键数)。"""
    renamed = added = 0
    sprite_of = {}
    for o in env.objects:
        if o.type.name not in ("Sprite", "Texture2D"):
            continue
        tt = o.read_typetree()
        old = tt.get("m_Name")
        per = spec.get(old)
        if not per:
            continue
        if o.type.name == "Sprite":
            sprite_of[old] = o.path_id
        new = per.get("sprite" if o.type.name == "Sprite" else "texture")
        if new:
            tt["m_Name"] = new
            o.save_typetree(tt)
            renamed += 1

    for o in env.objects:
        if o.type.name != "AssetBundle":
            continue
        tt = o.read_typetree()
        cont = tt.get("m_Container", [])
        by_key = {}
        for e in cont:
            by_key[e[0] if isinstance(e, (list, tuple)) else e["first"]] = e
        # 以目标图标的现存条目为模板复制（容器条目结构含 preloadIndex 等字段，
        # 不能自己拼字典）——模板取 sprite_of 对应 stem 的那条。
        tmpl = {}
        for stem, pid in sprite_of.items():
            for k, e in by_key.items():
                got = e[1]["asset"]["m_PathID"] if isinstance(e, (list, tuple)) else \
                    e["second"]["asset"]["m_PathID"]
                if got == pid:
                    tmpl[stem] = e
                    break
        for stem, per in spec.items():
            e0 = tmpl.get(stem)
            if e0 is None:
                log("no template entry for %s" % stem)
                continue
            for extra in per.get("container", []):
                key = _full_key(extra)
                if key in by_key:
                    continue
                import copy as _copy
                e = _copy.deepcopy(e0)
                if isinstance(e, tuple):
                    e = (key, e[1])
                elif isinstance(e, list):
                    e[0] = key
                else:
                    e["first"] = key
                cont.append(e)
                by_key[key] = e
                added += 1
        tt["m_Container"] = cont
        o.save_typetree(tt)
    return renamed, added


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--spec", required=True, help="JSON 文件路径或内联 JSON")
    a = ap.parse_args()

    path = _safe_bundle_path(a.bundle)
    if path is None or not os.path.isfile(path):
        sys.exit("unsafe or missing bundle: %r" % a.bundle[:60])
    spec = json.loads(a.spec)

    env = UnityPy.load(path)
    renamed, added = apply_variants(env, spec)
    log("bundle %s: renamed %d objects, added %d container keys"
        % (a.bundle[:46], renamed, added))
    data = env.file.save(packer="lz4")
    log("out %d bytes (orig %d)" % (len(data), os.path.getsize(path)))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
