import sys, time
import UnityPy

path = sys.argv[1] if len(sys.argv) > 1 else r"D:/claude/gf/gfserver/apk_cn/assets/bin/Data/00000000000000000000000000000000"
t0 = time.time()
env = UnityPy.load(path)
print("loaded %.1fs objects=%d" % (time.time()-t0, len(env.objects)))
hits = []
for i, obj in enumerate(env.objects):
    t = obj.type.name
    if t not in ("GameObject", "MonoBehaviour", "Transform", "RectTransform"):
        continue
    try:
        d = obj.read()
    except Exception:
        continue
    name = getattr(d, "m_Name", "") or ""
    if any(k.lower() in name.lower() for k in ("illustrated", "handbook", "manual", "tujian")):
        info = [t, name, obj.path_id]
        try:
            tr = d.m_Transform if t == "GameObject" else (d if t in ("Transform", "RectTransform") else None)
            if tr:
                trd = tr.read()
                info.append(tuple(trd.m_LocalPosition))
        except Exception as e:
            pass
        hits.append(info)
print("hits", len(hits))
for h in hits[:80]:
    print(h)
