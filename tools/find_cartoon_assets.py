"""Find the loading-screen 4-panel comics (CDN /cartoon/N.jpg) in PC bundles.

The mobile client fetches gf-cn.cdn.sunborngame.com/cartoon/N.jpg (dead CDN);
the PC client shows the same comics, so the originals should exist somewhere
in the PC data.  Scan every PC .ab: container paths or object names matching
cartoon/comic/4koma-ish patterns.  Read-only, chunked, checkpointed.

stdout = JSON hits, stderr = progress.
"""
import json
import re
import sys
import time
from pathlib import Path

PC = Path(r"D:\steam\steamapps\common\GIRLS' FRONTLINE"
          r"\GrilsFrontLine_Data\StreamingAssets\Res\Pc")
STATE = Path(r"D:\claude\gf\gfserver\tools\_cartoon_scan_state.txt")

PAT = re.compile(r"cartoon|comic|4koma|koma|manhua|漫画", re.I)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def main():
    done = set()
    if STATE.exists():
        done = {l.strip() for l in STATE.open(encoding="utf-8") if l.strip()}
    files = sorted(p for p in PC.iterdir()
                   if p.is_file() and p.name.endswith(".ab")
                   and p.name not in done)
    log("scan %d files (done %d)" % (len(files), len(done)))
    import UnityPy
    hits = []
    t0 = time.time()
    with STATE.open("a", encoding="utf-8") as st:
        for i, p in enumerate(files, 1):
            try:
                env = UnityPy.load(str(p))
                for c in list(env.container.keys()):
                    if PAT.search(c):
                        hits.append({"file": p.name, "container": c})
                        log("HIT %s %s" % (p.name[:16], c))
                for o in env.objects:
                    if o.type.name in ("Texture2D", "Sprite", "TextAsset"):
                        try:
                            nm = o.read().m_Name or ""
                        except Exception:
                            continue
                        if PAT.search(nm):
                            hits.append({"file": p.name, "obj": nm,
                                         "type": o.type.name})
                            log("HIT %s %s %s" % (p.name[:16], o.type.name, nm))
            except Exception as e:
                log("ERR %s %s" % (p.name[:16], e))
            st.write(p.name + "\n")
            if i % 500 == 0:
                st.flush()
                log("... %d/%d (%.0fs, %d hits)"
                    % (i, len(files), time.time() - t0, len(hits)))
    log("done: %d hits" % len(hits))
    json.dump(hits, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
