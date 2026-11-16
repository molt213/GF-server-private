#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线校验回归 PV 图标：PlayerReturn.prefab 里每个 Image 的 m_Sprite 能否解析到有效 Sprite。

为什么要有这个脚本
------------------
r47 的探针（.tmp/r47/pvjudge/dump_images3.py）在 `m_FileID == 0` 时跳过外部解析，
rec 里不含 extRes，随后 `sidx.get(None, {})` 必然为空，于是把**包内自引用**的
Sprite 一律打印成 UNRESOLVED。本脚本把两条路径分开走：

  * m_FileID == 0  -> 直接在本 bundle 的 SerializedFile 里按 m_PathID 查，
                      要求对象存在且 type == "Sprite"
  * m_FileID  > 0  -> externals[m_FileID-1] 取 cab 名 -> 依赖包（AssetBundle
                      m_Dependencies）-> android3060 里的实际文件 -> 按 m_PathID
                      查 Sprite

另外额外校验解析到的 Sprite 的 `m_RD.texture` 是否也能解析到 Texture2D
（texture 为空且 m_SpriteAtlas 也为空 => 该 Sprite 画不出来，同样算坏）。
SpriteAtlas 路径（texture 空但 m_SpriteAtlas 非空）视为正常，不报。

用法
----
  python tools/check_pv_icons.py                     # 默认检查 CDN 里的 resourceavglanguage.ab
  python tools/check_pv_icons.py --bundle <路径>      # 检查指定 .ab
  python tools/check_pv_icons.py --json              # 机器可读输出（world.run 可直接解析）
  python tools/check_pv_icons.py --prefix Canvas_front/activity_logo

退出码
------
  0  activity_logo 前缀下没有 UNRESOLVED 节点（打印 OK）
  1  存在 UNRESOLVED 节点（逐条打印）
  2  环境/输入错误（找不到包、找不到 PlayerReturn.prefab 等）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

try:
    import UnityPy
except ImportError:  # pragma: no cover
    sys.stderr.write("需要 UnityPy：python -m pip install UnityPy\n")
    raise SystemExit(2)

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
ANDROID = os.path.join(ROOT, "server", "data", "cdn", "android3060")

DEFAULT_BUNDLE = os.path.join(
    ANDROID,
    "vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4"
    "resourceavglanguage.ab")

# 回归 PV 里两个曾报白块的节点，单独点名便于回归观察（不作为失败条件）
WATCH = (
    "activity_logo/cube/Cube_Plus",
    "activity_logo/hypothermia/MainDeco1",
)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def pptr(x):
    """PPtr 统一成 (file_id, path_id)。"""
    if isinstance(x, dict):
        return (x.get("m_FileID"), x.get("m_PathID"))
    return (getattr(x, "m_FileID", None), getattr(x, "m_PathID", None))


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------- bundle
class Bundle:
    """一个 .ab 的只读视图：对象表 + externals + AssetBundle 依赖。"""

    def __init__(self, path: str):
        self.path = path
        self.env = UnityPy.load(path)
        self.sf = None
        for _name, f in self.env.file.files.items():
            if hasattr(f, "objects"):
                self.sf = f
                break
        if self.sf is None:
            raise SystemExit("bundle 里没有 SerializedFile：%s" % path)

        self.objs = {}
        for o in self.env.objects:
            try:
                d = o.read_typetree()
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            d["_type"] = o.type.name
            d["_pid"] = o.path_id
            self.objs[o.path_id] = d

        self.externals = [getattr(e, "path", "") or ""
                          for e in (self.sf.externals or [])]
        self.ab = None
        for d in self.objs.values():
            if d["_type"] == "AssetBundle":
                self.ab = d
                break
        self.deps = list(self.ab.get("m_Dependencies") or []) if self.ab else []

        # path_id -> type name（只用于快速判定）
        self.type_of = {pid: d["_type"] for pid, d in self.objs.items()}


class DepResolver:
    """externals[i] -> 依赖包文件；按需加载并缓存每个依赖包的对象类型表。"""

    def __init__(self, bundle: Bundle, android_dir: str):
        self.bundle = bundle
        self.android_dir = android_dir
        self._files = None
        self._cab2file = {}
        self._type_cache = {}

    def _list_ab(self):
        if self._files is None:
            try:
                self._files = [f for f in os.listdir(self.android_dir)
                               if f.endswith(".ab")]
            except OSError:
                self._files = []
        return self._files

    def _file_for_dep(self, res_name: str):
        key = norm(res_name)
        for f in self._list_ab():
            if f.lower().endswith(key + ".ab") and len(f) - len(key) - 3 >= 32:
                return os.path.join(self.android_dir, f)
        return None

    def _build_cab_map(self, verbose=False):
        """只加载「被 prefab 实际引用到」的依赖包，建立 cab 名 -> 文件 映射。"""
        if self._cab2file:
            return self._cab2file
        # 需要哪些 external
        wanted = set()
        for d in self.bundle.objs.values():
            if d["_type"] == "MonoBehaviour" and "m_Sprite" in d:
                fid = pptr(d.get("m_Sprite"))[0]
                if isinstance(fid, int) and fid > 0:
                    wanted.add(fid)
        for d in self.bundle.objs.values():
            if d["_type"] == "Sprite":
                fid = pptr((d.get("m_RD") or {}).get("texture"))[0]
                if isinstance(fid, int) and fid > 0:
                    wanted.add(fid)

        for fid in sorted(wanted):
            if fid > len(self.bundle.externals):
                continue
            ext = self.bundle.externals[fid - 1]
            base = ext.split("/")[-1]
            if not base.lower().startswith("cab-"):
                continue  # library/unity default resources 等
            cab = base[4:].lower()
            if cab in self._cab2file:
                continue
            # 该 cab 属于哪个依赖包：只能靠 m_Dependencies 名 -> 文件 -> 读 cab 名
            for rn in self.bundle.deps:
                fp = self._file_for_dep(rn)
                if not fp or fp in self._type_cache:
                    continue
                if self._load_cab_name(fp) is None:
                    continue
                if verbose:
                    log("    dep %s -> %s" % (rn, os.path.basename(fp)))
        return self._cab2file

    def _load_cab_name(self, fp):
        """加载依赖包，返回它的 cab 名（同时把类型表缓存起来）。"""
        if fp in self._type_cache:
            return self._type_cache[fp]["cab"]
        try:
            env = UnityPy.load(fp)
        except Exception:
            self._type_cache[fp] = {"cab": None, "types": {}}
            return None
        cab = None
        types = {}
        for name, f in env.file.files.items():
            if hasattr(f, "objects") and cab is None:
                cab = name
        try:
            for o in env.objects:
                types[o.path_id] = o.type.name
        except Exception:
            pass
        self._type_cache[fp] = {"cab": cab, "types": types}
        if cab:
            b = cab.split("/")[-1].lower()
            if b.startswith("cab-"):
                b = b[4:]
            self._cab2file[b] = fp
        return cab

    def resolve_external(self, fid: int, pid: int):
        """返回 (type_name | None, 说明)。"""
        if fid > len(self.bundle.externals):
            return None, "m_FileID=%d 超出 externals(%d)" % (fid, len(self.bundle.externals))
        ext = self.bundle.externals[fid - 1]
        base = ext.split("/")[-1]
        if not base.lower().startswith("cab-"):
            return None, "external 不是 cab 形式：%s" % ext
        cab = base[4:].lower()
        if cab not in self._cab2file:
            # 该 external 没被 preload 到，现找一个匹配的依赖包
            for rn in self.bundle.deps:
                fp = self._file_for_dep(rn)
                if not fp:
                    continue
                self._load_cab_name(fp)
                if cab in self._cab2file:
                    break
        fp = self._cab2file.get(cab)
        if not fp:
            return None, "cab-%s 在 android3060 里找不到依赖包" % cab
        t = self._type_cache.get(fp, {}).get("types", {}).get(pid)
        return t, "dep=%s" % os.path.basename(fp)


# ------------------------------------------------------------------ traversal
class PrefabTree:
    """从 PlayerReturn.prefab 根节点出发的层级遍历。"""

    def __init__(self, b: Bundle, root_go: int):
        self.b = b
        self.root = root_go

    def go_of(self, tr_pid):
        return pptr(self.b.objs.get(tr_pid, {}).get("m_GameObject"))[1]

    def transform_of(self, go_pid):
        for c in self.b.objs.get(go_pid, {}).get("m_Component", []):
            cv = c.get("component", c) if isinstance(c, dict) else c
            _f, cp = pptr(cv)
            if self.b.objs.get(cp, {}).get("_type") in ("Transform", "RectTransform"):
                return cp
        return None

    def children(self, go_pid):
        tr = self.transform_of(go_pid)
        if not tr:
            return []
        out = []
        for ch in self.b.objs.get(tr, {}).get("m_Children", []):
            cf, cp = pptr(ch)
            if cf == 0 and cp:
                g = self.go_of(cp)
                if g:
                    out.append(g)
        return out

    def walk(self):
        """产出 (go_pid, rel_path)。rel_path 含根节点名，如
        'PlayerReturn/Canvas_front/activity_logo/cube/Cube_Plus'。"""
        root_name = self.b.objs.get(self.root, {}).get("m_Name", "?")
        stack = [(self.root, root_name)]
        seen = set()
        while stack:
            go_pid, rel = stack.pop(0)
            if go_pid in seen:
                continue
            seen.add(go_pid)
            yield go_pid, rel
            for ch in self.children(go_pid):
                cname = self.b.objs.get(ch, {}).get("m_Name", "?")
                stack.append((ch, rel + "/" + cname))

    def images(self, go_pid):
        out = []
        for c in self.b.objs.get(go_pid, {}).get("m_Component", []):
            cv = c.get("component", c) if isinstance(c, dict) else c
            _f, cp = pptr(cv)
            o = self.b.objs.get(cp, {})
            if o.get("_type") == "MonoBehaviour" and "m_Sprite" in o:
                out.append((cp, o))
        return out


# ----------------------------------------------------------------------- main
def find_prefab_root(b: Bundle):
    """在 AssetBundle m_Container 里找 playerreturn.prefab 的根对象。"""
    if not b.ab:
        return None, None
    cands = []
    for path, info in b.ab.get("m_Container") or []:
        low = (path or "").lower()
        if low.endswith("playerreturn.prefab"):
            asset = info.get("asset", info) if isinstance(info, dict) else {}
            pid = pptr(asset)[1]
            cands.append((path, pid))
    if not cands:
        return None, None
    # 优先精确匹配 Credits/PlayerReturn.prefab
    for path, pid in cands:
        if path.lower().endswith("credits/playerreturn.prefab"):
            return pid, path
    return cands[0][1], cands[0][0]


def classify(b: Bundle, resolver: DepResolver, comp: dict):
    """返回 dict：status in {OK, UNRESOLVED, NULL_SPRITE}。"""
    fid, pid = pptr(comp.get("m_Sprite"))
    rec = {"fid": fid, "pid": pid}

    if (fid == 0 and pid == 0):
        rec["status"] = "NULL_SPRITE"
        rec["reason"] = "m_Sprite=(0,0)，Image 无图"
        return rec

    if fid == 0:
        o = b.objs.get(pid)
        if o is None:
            rec["status"] = "UNRESOLVED"
            rec["reason"] = "m_FileID=0 但本 bundle 里没有 pid %d" % pid
            return rec
        if o["_type"] != "Sprite":
            rec["status"] = "UNRESOLVED"
            rec["reason"] = "pid %d 在本 bundle 里是 %s，不是 Sprite" % (pid, o["_type"])
            return rec
        rec["sprite_name"] = o.get("m_Name")
        rec["source"] = "local"
        rec["status"] = "OK"
        return rec

    # fid > 0
    t, why = resolver.resolve_external(fid, pid)
    if t is None:
        rec["status"] = "UNRESOLVED"
        rec["reason"] = "外部 pid %d 解析失败（%s）" % (pid, why)
        return rec
    if t != "Sprite":
        rec["status"] = "UNRESOLVED"
        rec["reason"] = "外部 pid %d 是 %s，不是 Sprite（%s）" % (pid, t, why)
        return rec
    rec["status"] = "OK"
    rec["source"] = why
    return rec


def check_texture(b: Bundle, resolver: DepResolver, sprite_pid: int, local: bool):
    """Sprite 的 m_RD.texture 能否解析到 Texture2D。"""
    if local:
        d = b.objs.get(sprite_pid) or {}
    else:
        d = {}
    rd = d.get("m_RD") or {}
    tfid, tpid = pptr(rd.get("texture"))
    afid, apid = pptr(d.get("m_SpriteAtlas"))

    if tfid == 0 and tpid == 0:
        if afid == 0 and apid == 0:
            return False, "Sprite 的 texture 与 m_SpriteAtlas 都为空"
        return True, "atlas 路径（m_SpriteAtlas=%d）" % apid

    if not local:
        # 外部 sprite 的 typetree 我们没读，跳过纹理校验（不误报）
        return True, "外部 sprite，跳过 texture 校验"

    o = b.objs.get(tpid)
    if o is None:
        return False, "texture pid %d 不在本 bundle" % tpid
    if o["_type"] != "Texture2D":
        return False, "texture pid %d 是 %s" % (tpid, o["_type"])
    return True, "Texture2D %s" % o.get("m_Name")


def main():
    ap = argparse.ArgumentParser(description="校验回归 PV 图标 sprite 解析")
    ap.add_argument("--bundle", default=DEFAULT_BUNDLE,
                    help="要检查的 .ab（默认 CDN 里的 resourceavglanguage.ab）")
    ap.add_argument("--android-dir", default=ANDROID,
                    help="依赖包所在目录（默认 server/data/cdn/android3060）")
    ap.add_argument("--prefix", default="Canvas_front/activity_logo",
                    help="只报告该前缀下的节点（默认 Canvas_front/activity_logo）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    a = ap.parse_args()

    if not os.path.isfile(a.bundle):
        sys.stderr.write("找不到 bundle：%s\n" % a.bundle)
        return 2

    b = Bundle(a.bundle)
    root, root_path = find_prefab_root(b)
    if root is None:
        sys.stderr.write("bundle 的 m_Container 里没有 PlayerReturn.prefab：%s\n"
                         % a.bundle)
        return 2

    tree = PrefabTree(b, root)
    resolver = DepResolver(b, a.android_dir)

    nodes = []
    for go_pid, rel in tree.walk():
        for comp_pid, comp in tree.images(go_pid):
            rec = classify(b, resolver, comp)
            rec["node"] = rel
            rec["comp_pid"] = comp_pid
            rec["enabled"] = comp.get("m_Enabled")
            if rec["status"] == "OK":
                ok, why = check_texture(
                    b, resolver, rec["pid"], rec.get("source") == "local")
                rec["texture_ok"] = ok
                rec["texture_note"] = why
                if not ok:
                    rec["status"] = "UNRESOLVED"
                    rec["reason"] = "sprite 有效但纹理不可用：%s" % why
            nodes.append(rec)

    # 只看 activity_logo 前缀：按「路径段子串」匹配，这样根节点名是
    # PlayerReturn 还是别的都不影响（例如 'PlayerReturn/Canvas_front/activity_logo/...'）
    def in_scope(node_path: str) -> bool:
        segs = [s for s in (node_path or "").split("/") if s]
        want = [s for s in a.prefix.strip("/").split("/") if s]
        if not want:
            return True
        for i in range(0, len(segs) - len(want) + 1):
            if all(segs[i + j].lower() == want[j].lower()
                   for j in range(len(want))):
                return True
        return False

    scoped = [n for n in nodes if in_scope(n["node"])]
    unresolved = [n for n in scoped if n["status"] != "OK"]

    summary = {
        "bundle": a.bundle,
        "bundle_size": os.path.getsize(a.bundle),
        "prefab_root": root_path,
        "prefab_root_pid": root,
        "scope": a.prefix,
        "images_in_prefab": len(nodes),
        "images_in_scope": len(scoped),
        "ok": len(scoped) - len(unresolved),
        "unresolved": len(unresolved),
        "watch": {},
    }
    for w in WATCH:
        for n in scoped:
            if n["node"].lower().endswith(w.lower()):
                summary["watch"][w] = {
                    "status": n["status"],
                    "sprite_pid": n["pid"],
                    "fid": n["fid"],
                    "sprite_name": n.get("sprite_name"),
                    "source": n.get("source"),
                    "node": n["node"],
                }

    if a.json:
        print(json.dumps({"summary": summary,
                          "unresolved": unresolved}, ensure_ascii=False, indent=1))
    else:
        log("bundle      : %s (%d B)" % (os.path.basename(a.bundle),
                                         summary["bundle_size"]))
        log("prefab root : %s  pid=%d" % (root_path, root))
        log("scope       : %s" % a.prefix)
        log("images      : %d in prefab, %d in scope"
            % (len(nodes), len(scoped)))
        for w, info in summary["watch"].items():
            log("  watch %-42s status=%-10s sprite=%-14s fid=%s src=%s"
                % (w, info["status"], info.get("sprite_name"),
                   info["fid"], info.get("source")))
        if unresolved:
            log("")
            log("UNRESOLVED (%d):" % len(unresolved))
            for n in unresolved:
                log("  %-58s %s" % (n["node"], n["reason"]))
            log("")
            log("FAIL: %d 个节点拿不到 sprite" % len(unresolved))
        else:
            log("")
            log("OK: %d/%d 个 Image 的 m_Sprite 都解析到有效 Sprite 且纹理可用"
                % (len(scoped), len(scoped)))

    return 1 if unresolved else 0


if __name__ == "__main__":
    raise SystemExit(main())
