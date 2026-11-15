"""打印原版 resources.assets 里某个 UI 根的子节点树 + RectTransform 真实布局 +
Image 的 sprite 引用（含解析不到的空引用标记）。

用法:
  python ui_node_layout.py FriendUserCard [maxdepth] [--all]

每行: 缩进 名字 (active) [组件...]  pos=(x,y) size=(w,h) anchor=(min~max) scale=s
Image 组件额外打 sprite=名字/None + color。
"""
import collections
import pathlib
import sys

import UnityPy

D = pathlib.Path(r"D:\steam\steamapps\common\GIRLS' FRONTLINE\GrilsFrontLine_Data")

pos = [a for a in sys.argv[1:] if not a.startswith("--")]
name = pos[0]
maxdepth = int(pos[1]) if len(pos) > 1 else 6
src = pathlib.Path(pos[2]) if len(pos) > 2 else (D / "resources.assets")
show_inactive = "--all" in sys.argv

env = UnityPy.load(str(src))
objs = {o.path_id: o for o in env.objects}

kids = collections.defaultdict(list)
go_of_tr = {}
tr_layout = {}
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
    if o.type.name == "RectTransform":
        ad = tt.get("m_AnchoredPosition") or {}
        az = tt.get("m_SizeDelta") or {}
        am = tt.get("m_AnchorMin") or {}
        ax = tt.get("m_AnchorMax") or {}
        sc = tt.get("m_LocalScale") or {}
        tr_layout[o.path_id] = dict(
            pos=(ad.get("x"), ad.get("y")), size=(az.get("x"), az.get("y")),
            amin=(am.get("x"), am.get("y")), amax=(ax.get("x"), ax.get("y")),
            scale=(sc.get("x"), sc.get("y"), sc.get("z")))

go_name = {}
for o in env.objects:
    if o.type.name != "GameObject":
        continue
    try:
        go_name[o.path_id] = o.read().m_Name or ""
    except Exception:
        go_name[o.path_id] = ""

sprite_name = {}
tex_name = {}
for o in env.objects:
    if o.type.name == "Sprite":
        try:
            sprite_name[o.path_id] = o.read().m_Name or ""
        except Exception:
            sprite_name[o.path_id] = ""
    elif o.type.name == "Texture2D":
        try:
            tex_name[o.path_id] = o.read().m_Name or ""
        except Exception:
            tex_name[o.path_id] = ""

script_name = {}
for o in env.objects:
    if o.type.name == "MonoScript":
        try:
            script_name[o.path_id] = o.read().m_ClassName or ""
        except Exception:
            pass

go_comps = collections.defaultdict(list)
mono_extra = {}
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
    if o.type.name == "Image":
        s = tt.get("m_Sprite") or {}
        sp = s.get("m_PathID", 0) if isinstance(s, dict) else 0
        col = tt.get("m_Color") or {}
        mono_extra[(gid, o.path_id)] = dict(
            sprite=sp,
            sname=(sprite_name.get(sp) or tex_name.get(sp)) if sp else None,
            color=(col.get("r"), col.get("g"), col.get("b"), col.get("a")),
            ray=tt.get("m_RaycastTarget"))
    if o.type.name == "RawImage":
        t = tt.get("m_Texture") or {}
        tp = t.get("m_PathID", 0) if isinstance(t, dict) else 0
        mono_extra[(gid, o.path_id)] = dict(sprite=tp,
                                            sname=(tex_name.get(tp) or sprite_name.get(tp)) if tp else None,
                                            color=None, ray=tt.get("m_RaycastTarget"))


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
    if not show_inactive and "inactive" in active:
        return
    tr = tr_of_go.get(go_id)
    lay = tr_layout.get(tr, {})
    lay_s = ""
    if lay:
        lay_s = " pos=(%s,%s) size=(%s,%s) a=(%s,%s~%s,%s) sc=%s" % (
            lay["pos"][0], lay["pos"][1], lay["size"][0], lay["size"][1],
            lay["amin"][0], lay["amin"][1], lay["amax"][0], lay["amax"][1], lay["scale"][0])
    print("%s%s%s  [%s]%s" % (prefix, nm, active, ", ".join(comps), lay_s))
    for (gid, pid), info in mono_extra.items():
        if gid == go_id:
            print("%s    img sprite=%s(%s) color=%s ray=%s" % (
                prefix, info["sname"], info["sprite"], info["color"], info["ray"]))
    if depth >= maxdepth:
        return
    if tr is None:
        return
    for c in kids.get(tr, []):
        cg = go_of_tr.get(c)
        if cg:
            dump(cg, depth + 1, prefix + "  ")


dump(root, 0, "")
