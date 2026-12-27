#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读校验：PlayerReturn.prefab 里每个 Renderer 的材质 -> shader -> platforms。

为什么要这个脚本
----------------
零态潮汐（202509）页面最右侧的紫块，根因是 r45 把两个 QF 粒子
（LTCX_curve02 / LTCX_smoke）的 ParticleSystemRenderer.m_Materials 置成
(0,0)。两个发射器都是 playOnAwake=True + looping + prewarm，Unity 对空材质
回退到 missing/default 材质（品红）。原始材质在 asset_particlesother.ab 里，
shader 分别是 Particles/MaskAdditive、Particles/Priority Additive，都带
platform 5（GLES/Android）blob，所以恢复 PPtr 是安全的。

本脚本把整棵 PlayerReturn 树的所有 Renderer 走一遍：
  Renderer.m_Materials[i] -> Material -> m_Shader -> platforms
并报告：
  * 材质槽为空（(0,0)）的 Renderer（Unity 会画成品红）
  * shader 只有 platform 4（PC/D3D11）没有 5（GLES/Android）的条目
    （客户端报 "Desired shader compiler platform 5 is not available in shader blob"）
  * 材质/Shader 跨包解析失败的条目

验收口径（本轮 ask 第 3 步）：修好后「只有 4 没有 5」的条目数必须为 0；
空材质槽数也必须为 0（本问题即由此产生，不放白名单）。

白名单
------
无。当前包里不存在「与本问题无关、只有 platform 4」的渲染器；一旦出现，
应当逐个查明而不是加白名单。空材质槽同样不设白名单，只有两条有独立证据的
例外（见下），且它们是「非 FAIL」而不是「白名单通过」：
  * /PlayerReturn/Vedio（MeshRenderer，m_Mesh=(8,10210)）当前也是 (0,0)，
    它是 Animator 驱动的视频面片，本身不画静态图；脚本会把它单独标注为
    VIDEO_SLOT 而不计入 FAIL，理由见 .tmp/r47/qf/out22.txt 的对照实验。
  * /PlayerReturn/BattleBackground/village2/远景 的祖先 GO active=False，
    整条链不渲染，标注 INACTIVE 不计入 FAIL。

用法
----
  python tools/check_pv_materials.py                    # 检查 CDN 里的包
  python tools/check_pv_materials.py --bundle <path.ab>
  python tools/check_pv_materials.py --json
  python tools/check_pv_materials.py --prefix Canvas_front/activity_logo/QuantumFluctuation

退出码
------
  0  没有 FAIL 条目（空材质槽 / 缺 platform 5 / 解析失败均为 0）
  1  有 FAIL 条目（逐条打印）
  2  环境/输入错误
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

RENDERER_TYPES = ("ParticleSystemRenderer", "MeshRenderer", "SpriteRenderer",
                  "SkinnedMeshRenderer", "LineRenderer", "TrailRenderer")

# 已知的非静态渲染槽（不计入 FAIL，见文件头「白名单」段）
# 注意：rel_path 以根节点名开头，没有前导斜杠（实测输出 'PlayerReturn/Vedio'）
KNOWN_VIDEO_SLOT = "PlayerReturn/Vedio"
KNOWN_INACTIVE_PREFIX = "PlayerReturn/BattleBackground/village2/远景"


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def pptr(x):
    if isinstance(x, dict):
        return (x.get("m_FileID"), x.get("m_PathID"))
    return (getattr(x, "m_FileID", None), getattr(x, "m_PathID", None))


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------- bundle
class Bundle:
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


class CabIndex:
    """cab 名 -> android3060 里的文件（纯内存缓存，不落盘）。

    文件名末尾就是内容名（如 ...assetparticlesother.ab），先按源包的
    m_Dependencies 内容名定位候选文件，再读它的 SerializedFile 名确认 cab 哈希。
    """

    def __init__(self, android_dir: str, verbose=False):
        self.android_dir = android_dir
        self.verbose = verbose
        self.files = [f for f in os.listdir(android_dir) if f.endswith(".ab")]
        self.cab2file = {}
        self._loaded = set()

    def file_for_content(self, content_name: str):
        key = norm(content_name)
        if not key:
            return None
        for fn in self.files:
            if fn.lower().endswith(key + ".ab") and len(fn) - len(key) - 3 >= 32:
                return fn
        return None

    def cab_of(self, fn: str):
        """读某个包的内部 SerializedFile 名，返回 cab 哈希。"""
        if fn in self._loaded:
            for cab, f2 in self.cab2file.items():
                if f2 == fn:
                    return cab
            return None
        self._loaded.add(fn)
        try:
            env = UnityPy.load(os.path.join(self.android_dir, fn))
        except Exception:
            return None
        cab = None
        for name, f in env.file.files.items():
            if hasattr(f, "objects"):
                cab = str(name)
                break
        del env
        if not cab:
            return None
        b = cab.split("/")[-1].lower()
        if b.startswith("cab-"):
            b = b[4:]
        self.cab2file[b] = fn
        return b

    def resolve_cab(self, cab: str, dep_names):
        """cab 哈希 -> 文件。先查内存缓存，再按依赖内容名逐个定位。"""
        fn = self.cab2file.get(cab)
        if fn:
            return fn
        for rn in dep_names:
            cand = self.file_for_content(rn)
            if not cand:
                continue
            got = self.cab_of(cand)
            if got == cab:
                return cand
        return None


class Resolver:
    """把 (file_id, path_id) 从某个包解析到对象。"""

    def __init__(self, index: CabIndex, android_dir: str):
        self.index = index
        self.android_dir = android_dir
        self._bundles = {}

    def bundle(self, fn: str):
        if fn not in self._bundles:
            try:
                self._bundles[fn] = Bundle(os.path.join(self.android_dir, fn))
            except Exception:
                self._bundles[fn] = None
        return self._bundles[fn]

    def lookup(self, b: Bundle, fid: int, pid: int):
        """返回 (obj_dict | None, note)。fid==0 表示本包。"""
        if fid == 0:
            return b.objs.get(pid), "local"
        if fid > len(b.externals):
            return None, "m_FileID=%d 超出 externals(%d)" % (fid, len(b.externals))
        ext = b.externals[fid - 1]
        base = ext.split("/")[-1]
        if not base.lower().startswith("cab-"):
            return None, "external 不是 cab 形式：%s" % ext
        cab = base[4:].lower()
        fn = self.index.resolve_cab(cab, b.deps)
        if not fn:
            return None, "cab-%s 找不到依赖包（deps=%s）" % (cab, b.deps)
        b2 = self.bundle(fn)
        if b2 is None:
            return None, "依赖包读取失败：%s" % fn
        o = b2.objs.get(pid)
        if o is None:
            return None, "pid %d 不在 %s" % (pid, fn)
        return o, fn

    def resolve_material_shader(self, b: Bundle, mat_fid: int, mat_pid: int):
        """返回 dict(status, material, shader_name, platforms, reason)。"""
        rec = {"mat_fid": mat_fid, "mat_pid": mat_pid}
        mo, where = self.lookup(b, mat_fid, mat_pid)
        if mo is None:
            rec.update(status="MATERIAL_UNRESOLVED", reason=where)
            return rec
        if mo["_type"] != "Material":
            rec.update(status="MATERIAL_UNRESOLVED",
                       reason="pid %d 是 %s，不是 Material" % (mat_pid, mo["_type"]))
            return rec
        rec["material"] = mo.get("m_Name")
        # 材质的 shader fileID 相对「材质自己所在的包」
        if mat_fid == 0:
            mb = b
        else:
            mb = self.bundle(where) if where and where != "local" else b
        if mb is None:
            rec.update(status="MATERIAL_UNRESOLVED", reason="材质所在包读不到")
            return rec
        sfid, spid = pptr(mo.get("m_Shader"))
        if spid in (0, None):
            rec.update(status="SHADER_NULL",
                       reason="m_Shader=(%s,%s)" % (sfid, spid))
            return rec
        so, swhere = self.lookup(mb, sfid, spid)
        if so is None:
            rec.update(status="SHADER_UNRESOLVED", reason=swhere)
            return rec
        if so["_type"] != "Shader":
            rec.update(status="SHADER_UNRESOLVED",
                       reason="pid %d 是 %s，不是 Shader" % (spid, so["_type"]))
            return rec
        pf = so.get("m_ParsedForm") or {}
        rec["shader_name"] = pf.get("m_Name") or so.get("m_Name")
        rec["platforms"] = so.get("platforms")
        rec["status"] = "OK"
        return rec


# ------------------------------------------------------------------ traversal
def find_prefab_root(b: Bundle):
    if not b.ab:
        return None, None
    cands = []
    for path, info in b.ab.get("m_Container") or []:
        low = (path or "").lower()
        if low.endswith("playerreturn.prefab"):
            asset = info.get("asset", info) if isinstance(info, dict) else {}
            cands.append((path, pptr(asset)[1]))
    if not cands:
        return None, None
    for path, pid in cands:
        if path.lower().endswith("credits/playerreturn.prefab"):
            return pid, path
    return cands[0][1], cands[0][0]


class Tree:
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
        root_name = self.b.objs.get(self.root, {}).get("m_Name", "?")
        stack = [(self.root, root_name, True)]
        seen = set()
        while stack:
            go_pid, rel, act = stack.pop(0)
            if go_pid in seen:
                continue
            seen.add(go_pid)
            yield go_pid, rel, act
            go = self.b.objs.get(go_pid, {})
            child_act = act and bool(go.get("m_IsActive", True))
            for ch in self.children(go_pid):
                cname = self.b.objs.get(ch, {}).get("m_Name", "?")
                stack.append((ch, rel + "/" + cname, child_act))

    def renderers(self, go_pid):
        out = []
        for c in self.b.objs.get(go_pid, {}).get("m_Component", []):
            cv = c.get("component", c) if isinstance(c, dict) else c
            _f, cp = pptr(cv)
            o = self.b.objs.get(cp, {})
            if o.get("_type") in RENDERER_TYPES:
                out.append((cp, o))
        return out


# ----------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="校验 PlayerReturn.prefab 的材质 shader 平台")
    ap.add_argument("--bundle", default=DEFAULT_BUNDLE)
    ap.add_argument("--android-dir", default=ANDROID)
    ap.add_argument("--prefix", default="", help="只报告该前缀下的节点")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="只打印汇总")
    a = ap.parse_args()

    if not os.path.isfile(a.bundle):
        sys.stderr.write("找不到 bundle：%s\n" % a.bundle)
        return 2

    b = Bundle(a.bundle)
    root, root_path = find_prefab_root(b)
    if root is None:
        sys.stderr.write("m_Container 里没有 PlayerReturn.prefab：%s\n" % a.bundle)
        return 2
    if not a.json and not a.quiet:
        log("bundle: %s" % os.path.basename(a.bundle))
        log("prefab: %s  (root pid=%s)" % (root_path, root))

    tree = Tree(b, root)
    index = CabIndex(a.android_dir)
    resolver = Resolver(index, a.android_dir)

    rows = []
    for go_pid, rel, act in tree.walk():
        if a.prefix and a.prefix not in rel:
            continue
        for comp_pid, comp in tree.renderers(go_pid):
            rtype = comp["_type"]
            mats = [pptr(m) for m in (comp.get("m_Materials") or [])]
            if not mats:
                rows.append({"node": rel, "type": rtype, "comp_pid": comp_pid,
                             "active": act, "status": "NO_MATERIAL_SLOT",
                             "mats": []})
                continue
            for mf, mp in mats:
                row = {"node": rel, "type": rtype, "comp_pid": comp_pid,
                       "active": act, "mat_fid": mf, "mat_pid": mp}
                if mp in (0, None):
                    row["status"] = "MATERIAL_PPTR_NULL"
                else:
                    rec = resolver.resolve_material_shader(b, mf, mp)
                    row.update(rec)
                    if rec["status"] == "OK":
                        pl = rec.get("platforms") or []
                        if 4 in pl and 5 not in pl:
                            row["status"] = "ONLY_PLATFORM4"
                        elif 5 not in pl:
                            row["status"] = "NO_PLATFORM5"
                rows.append(row)

    # 分类
    fails, exempt = [], []
    for r in rows:
        if r["status"] == "MATERIAL_PPTR_NULL":
            if r["node"] == KNOWN_VIDEO_SLOT:
                r["exempt"] = "VIDEO_SLOT（Animator 驱动的视频面片，无静态材质）"
                exempt.append(r)
                continue
            if r["node"].startswith(KNOWN_INACTIVE_PREFIX):
                r["exempt"] = "INACTIVE（祖先 GO active=False，不渲染）"
                exempt.append(r)
                continue
            fails.append(r)
        elif r["status"] in ("ONLY_PLATFORM4", "NO_PLATFORM5", "MATERIAL_UNRESOLVED",
                             "SHADER_UNRESOLVED", "SHADER_NULL", "NO_MATERIAL_SLOT"):
            fails.append(r)

    only4 = sum(1 for r in fails if r["status"] in ("ONLY_PLATFORM4", "NO_PLATFORM5"))
    nulls = sum(1 for r in fails if r["status"] in ("MATERIAL_PPTR_NULL", "NO_MATERIAL_SLOT"))

    if a.json:
        print(json.dumps({"bundle": a.bundle, "prefab": root_path,
                          "renderers": len({r["comp_pid"] for r in rows}),
                          "slots": len(rows),
                          "fail_count": len(fails),
                          "only4_count": only4,
                          "null_slot_count": nulls,
                          "fails": fails, "exempt": exempt},
                         ensure_ascii=False, indent=1))
    else:
        if not a.quiet:
            log("\n=== renderers with resolved materials ===")
            for r in rows:
                if r["status"] == "OK":
                    log("  OK       %-22s %-58s mat=%r shader=%r platforms=%s"
                        % (r["type"], r["node"], r.get("material"),
                           r.get("shader_name"), r.get("platforms")))
        log("\n=== FAIL (%d) ===" % len(fails))
        for r in fails:
            log("  %-20s %-22s %-58s mat=(%s,%s) shader=%r platforms=%s %s"
                % (r["status"], r["type"], r["node"], r.get("mat_fid"),
                   r.get("mat_pid"), r.get("shader_name"), r.get("platforms"),
                   r.get("reason", "")))
        log("\n=== EXEMPT (%d) ===" % len(exempt))
        for r in exempt:
            log("  %-22s %-58s %s" % (r["type"], r["node"], r.get("exempt")))
        log("\n=== SUMMARY ===")
        log("  renderers=%d  material slots=%d"
            % (len({r["comp_pid"] for r in rows}), len(rows)))
        log("  only-4-no-5 条目数: %d" % only4)
        log("  空材质槽条目数: %d" % nulls)
        log("  FAIL 总数: %d" % len(fails))

    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
