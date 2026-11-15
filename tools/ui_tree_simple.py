"""打印原版 resources.assets 里某个 UI 根的子节点树（低内存：只走 UnityPy 的
对象表，不碰 m2_deser 的类型表）。

用法:
  python ui_tree_simple.py GashaponController [maxdepth]
  python ui_tree_simple.py GashaponController 6 --all      # 含未激活节点

每个节点打: 缩进 + 名字 + (inactive) + [组件类名...]；MonoBehaviour 显示
MonoScript 的名字，方便看出挂了哪个控制器。
"""
import collections
import pathlib
import sys

import UnityPy

D = pathlib.Path(r"D:\steam\steamapps\common\GIRLS' FRONTLINE\GrilsFrontLine_Data")

name = sys.argv[1]
maxdepth = int(sys.argv[2]) if len(sys.argv) > 2 else 5
show_inactive = "--all" in sys.argv

env = UnityPy.load(str(D / "resources.assets"))
objs = {o.path_id: o for o in env.objects}

# 父子关系：RectTransform.m_Father -> 子 Transform 列表
kids = collections.defaultdict(list)
go_of_tr = {}
for o in env.objects:
    if o.type.name not in ("RectTransform", "Transform"):
        continue
    try:
        tt = o.read_typetree()
    except Exception:
        continue
    f = tt.get("m_Father") or {}
    fp = f.get("m_PathID", 0) if isinstance(f, dict) else 0
    kids[fp].append(o.path_id)
    g = tt.get("m_GameObject") or {}
    go_of_tr[o.path_id] = g.get("m_PathID", 0) if isinstance(g, dict) else 0

go_name = {}
for o in env.objects:
    if o.type.name != "GameObject":
        continue
    try:
        go_name[o.path_id] = o.read().m_Name or ""
    except Exception:
        go_name[o.path_id] = ""

# GameObject -> 组件类名
go_comps = collections.defaultdict(list)
script_name = {}
for o in env.objects:
    if o.type.name == "MonoScript":
        try:
            script_name[o.path_id] = o.read().m_ClassName or ""
        except Exception:
            pass
for o in env.objects:
    if o.type.name in ("GameObject", "RectTransform", "Transform"):
        continue
    try:
        tt = o.read_typetree()
    except Exception:
        continue
    g = tt.get("m_GameObject")
    if not isinstance(g, dict):
        continue
    gid = g.get("m_PathID", 0)
    if not gid:
        continue
    if o.type.name == "MonoBehaviour":
        s = tt.get("m_Script") or {}
        sp = s.get("m_PathID", 0) if isinstance(s, dict) else 0
        go_comps[gid].append(script_name.get(sp) or "MonoBehaviour")
    else:
        go_comps[gid].append(o.type.name)

# 找同名 GameObject（取子树最大的）
def subtree_size(go_id):
    tr = None
    for pid, gid in go_of_tr.items():
        if gid == go_id:
            tr = pid
            break
    if tr is None:
        return 0
    n = 0
    stack = [tr]
    while stack:
        t = stack.pop()
        for c in kids.get(t, []):
            n += 1
            stack.append(c)
    return n


cands = [(gid, nm) for gid, nm in go_name.items() if nm == name]
if not cands:
    cands = [(gid, nm) for gid, nm in go_name.items() if name.lower() in nm.lower()]
cands.sort(key=lambda t: -subtree_size(t[0]))
print("candidates:", [(g, nm, subtree_size(g)) for g, nm in cands[:6]])

if not cands:
    sys.exit(1)

root = cands[0][0]
tr_of_go = {g: t for t, g in go_of_tr.items()}


def dump(go_id, depth, prefix):
    nm = go_name.get(go_id, "?")
    comps = [c for c in go_comps.get(go_id, []) if c not in ("Transform", "RectTransform")]
    active = ""
    try:
        active = "" if objs[go_id].read().m_IsActive else " (inactive)"
    except Exception:
        pass
    if show_inactive or "inactive" not in active:
        print("%s%s%s  [%s]" % (prefix, nm, active, ", ".join(comps)))
    if depth >= maxdepth:
        return
    tr = tr_of_go.get(go_id)
    if tr is None:
        return
    for c in kids.get(tr, []):
        cg = go_of_tr.get(c)
        if cg:
            dump(cg, depth + 1, prefix + "  ")


dump(root, 0, "")
