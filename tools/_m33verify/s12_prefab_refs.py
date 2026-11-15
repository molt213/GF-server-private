# S12 复核：融合势力立绘预制体(_big)内部引用体检 —— Image.m_Sprite 是否指向本包内的
# Sprite（PPtr 解析）。若断了，UI 就是白/空。
import re
import sys
from pathlib import Path

import UnityPy

ROOT = Path(r"D:\claude\gf\gfserver")
ANDROID = ROOT / "server" / "data" / "cdn" / "android3060"


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main():
    for key in sys.argv[1:]:
        cands = [p for p in ANDROID.iterdir()
                 if p.name.endswith(".ab") and norm(p.name[:-3]).endswith(norm(key))]
        for p in cands:
            print("== %s" % p.name[:60])
            env = UnityPy.load(str(p))
            objs = list(env.objects)
            by_path = {}
            for o in objs:
                by_path[(o.assets_file.name, o.path_id)] = o
            for o in objs:
                if o.type.name != "MonoBehaviour":
                    continue
                try:
                    tt = o.read_typetree()
                except Exception as e:
                    print("   MB typetree ERR", e)
                    continue
                sp = tt.get("m_Sprite")
                nm = tt.get("m_Name", "")
                if sp is None:
                    continue
                if isinstance(sp, dict):
                    fid = sp.get("m_FileID")
                    pid = sp.get("m_PathID")
                    tgt = by_path.get((o.assets_file.name, pid))
                    tn = getattr(tgt.read(), "m_Name", "?") if tgt else None
                    print("   MB %-16s fileID=%s pathID=%s -> %s (%s)" % (
                        nm, fid, pid, tn, tgt.type.name if tgt else "MISS"))
            del env


main()
