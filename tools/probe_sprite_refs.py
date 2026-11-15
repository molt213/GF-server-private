"""Probe one character bundle's prefab->sprite->texture reference chain.

Dumps, for PC source and our repack side by side:
  - GameObject (prefab) components' MonoBehaviour m_Script + Image sprite PPtr
  - every Sprite's m_Name, m_RD.texture path_id, texture m_Name
  - Texture2D names + sizes

stdout = report, read-only.
"""
import sys
from pathlib import Path

OURS = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060"
            r"\86e07d6d1716845636901b7066f2cc02characterhk416.ab")
PC = Path(r"D:\steam\steamapps\common\GIRLS' FRONTLINE"
          r"\GrilsFrontLine_Data\StreamingAssets\Res\Pc"
          r"\4eiJCRQ4Vyn69LgQUJx5uCBGMobS9nPpDojAYQD5tZHIf1PFeEtJCeeEVnhZdwVfcharacterhk416.ab")


def report(path, label):
    import UnityPy
    print("=====", label, path.name)
    env = UnityPy.load(str(path))
    objs = {}
    for o in env.objects:
        objs[(o.type.name, o.path_id)] = o
    tex = {}
    for (t, pid), o in objs.items():
        if t == "Texture2D":
            try:
                d = o.read()
                tex[pid] = "%s %dx%d fmt=%s" % (d.m_Name, d.m_Width,
                                                d.m_Height, d.m_TextureFormat)
            except Exception as e:
                tex[pid] = "ERR %s" % e
    for (t, pid), o in sorted(objs.items(), key=lambda kv: kv[0][1]):
        if t == "Sprite":
            try:
                d = o.read()
                rd = d.m_RD
                tp = getattr(rd, "texture", None)
                tpid = getattr(tp, "m_PathID", None) if tp else None
                print("  Sprite pid=%d %s -> tex pid=%s (%s)"
                      % (pid, d.m_Name, tpid, tex.get(tpid, "??")))
            except Exception as e:
                print("  Sprite pid=%d ERR %s" % (pid, e))
        elif t == "GameObject":
            try:
                d = o.read()
                print("  GameObject pid=%d %s comps=%s"
                      % (pid, d.m_Name,
                         [(c.component.type.name,
                           c.component.path_id) for c in d.m_Components]))
            except Exception as e:
                print("  GameObject pid=%d ERR %s" % (pid, e))
    # prefab MonoBehaviour Image sprite refs: dump MonoBehaviour raw briefly
    for (t, pid), o in objs.items():
        if t == "MonoBehaviour":
            try:
                d = o.read()
                tree = d.read_typetree() if hasattr(d, "read_typetree") else None
            except Exception:
                tree = None
            # no typetree in these bundles; scan raw bytes for sprite pids
            try:
                raw = o.get_raw_data()
                print("  MonoBehaviour pid=%d rawlen=%d" % (pid, len(raw)))
            except Exception:
                pass


def main():
    report(PC, "PC")
    report(OURS, "OURS")


if __name__ == "__main__":
    main()
