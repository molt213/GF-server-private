"""列出一个包里所有 Shader 对象的 platforms/raw 长度（对照用）。"""
import sys
from pathlib import Path
import UnityPy

for arg in sys.argv[1:]:
    p = Path(arg)
    print("== %s (%d B)" % (p.name, p.stat().st_size))
    env = UnityPy.load(str(p))
    n = 0
    for o in env.objects:
        if o.type.name != "Shader":
            continue
        n += 1
        try:
            tt = o.read_typetree()
        except Exception as e:
            print("   <typetree 读不出: %s>" % e)
            continue
        nm = (tt.get("m_ParsedForm") or {}).get("m_Name")
        print("   shader %-40s platforms=%s raw=%d"
              % (nm, tt.get("platforms"), len(o.get_raw_data())))
    if not n:
        print("   （包里没有 Shader 对象）")
    del env
