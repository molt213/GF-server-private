"""M5.5 A5: which APK-packed Data files hold given object names.

The APK Data files are Unity serialized files with compressed blocks, so a
raw byte grep finds nothing; this loads each file with UnityPy and records
(.container path, object type, object name) matches for the wanted stems.

Checkpointed: done files are appended to --state and skipped on re-run.
stdout = JSON hits, stderr = progress.  Read-only.
"""
import argparse
import json
import sys
import time
from pathlib import Path

DATA = Path(r"D:\claude\gf\gfserver\apk_cn\assets\bin\Data")

WANTED = [
    "m26mass",       # character_m26mass_he 的大破立绘/皮肤
    "card_202509",
]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="tools/_apk_find_state.txt")
    ap.add_argument("--want", default=",".join(WANTED),
                    help="comma-separated lowercase object-name stems")
    args = ap.parse_args()
    want = [w for w in args.want.lower().split(",") if w]
    state = Path(args.state)
    done = set()
    if state.exists():
        done = {l.strip() for l in state.open(encoding="utf-8") if l.strip()}

    files = sorted(p for p in DATA.iterdir()
                   if p.is_file() and len(p.name) == 32 and p.name not in done)
    log("todo %d files (done %d), want=%s" % (len(files), len(done), want))

    import UnityPy
    hits = []
    t0 = time.time()
    with state.open("a", encoding="utf-8") as st:
        for i, p in enumerate(files, 1):
            try:
                env = UnityPy.load(str(p))
                for obj in env.objects:
                    if obj.type.name not in ("GameObject", "Texture2D",
                                             "Sprite", "Material",
                                             "MonoBehaviour"):
                        continue
                    try:
                        name = obj.read().m_Name or ""
                    except Exception:
                        continue
                    nl = name.lower()
                    if any(w in nl for w in want):
                        rec = {"file": p.name, "type": obj.type.name,
                               "name": name}
                        try:
                            paths = [c for c, objs in env.container.items()
                                     if any(o.path_id == obj.path_id
                                            for o in objs)]
                            rec["container"] = paths[0] if paths else ""
                        except Exception:
                            rec["container"] = ""
                        hits.append(rec)
                        log("HIT %s %s %s" % (p.name[:8], rec["type"], name))
            except Exception as e:
                log("ERR %s %s" % (p.name[:8], e))
            st.write(p.name + "\n")
            st.flush()
            if i % 500 == 0:
                log("... %d/%d (%.0fs)" % (i, len(files), time.time() - t0))
    log("hits: %d" % len(hits))
    json.dump(hits, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
