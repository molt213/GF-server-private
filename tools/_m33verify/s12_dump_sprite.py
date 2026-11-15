# S12 复核：从某个包导出指定名字的 Sprite/Texture2D 为 PNG（只读包，写 _m33verify 下）。
# 用法: python s12_dump_sprite.py <bundle-substr> <sprite-name-substr> [out.png]
import sys
from pathlib import Path

import UnityPy

ANDROID = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060")
OUTDIR = Path(r"D:\claude\gf\gfserver\tools\_m33verify")


def norm(s):
    return "".join(c for c in s.lower() if c.isalnum())


def main():
    bkey, skey = sys.argv[1], sys.argv[2]
    out = Path(sys.argv[3]) if len(sys.argv) > 3 else OUTDIR / ("s12_%s.png" % norm(skey)[:30])
    cands = [p for p in ANDROID.iterdir()
             if p.name.endswith(".ab") and norm(p.name[:-3]).endswith(norm(bkey))]
    print("bundles:", [p.name for p in cands])
    for p in cands:
        env = UnityPy.load(str(p))
        for o in env.objects:
            if o.type.name not in ("Sprite", "Texture2D"):
                continue
            try:
                d = o.read()
            except Exception as e:
                continue
            nm = getattr(d, "m_Name", "") or ""
            if norm(skey) in norm(nm):
                img = d.image
                img.save(str(out))
                print("saved", o.type.name, repr(nm),
                      "size=%dx%d" % (img.width, img.height), "->", out)
        del env


main()
