"""Probe the mobile APK's TextAsset bundles for the XLua hotfix corpus.

The PC hotfix layer (TextAssets in assettextlpatch*.ab) decrypts with the
32-byte XOR key found in the mobile arm64 libil2cpp
(LuaUtility::GetLuaBytesFromResource).  The mobile APK carries its own
TextAsset bundles (assets/bin/Data/<hash>); decrypt them the same way and look
for route literals that are missing from global-metadata.dat -- notably
"Mission/allyMySideMove", which the client sends but no static string holds.

Read-only w.r.t. the game; writes only a small staging dir under tools/.
"""
import re
from pathlib import Path

import UnityPy

APK_DATA = Path(r"D:\claude\gf\gfserver\apk_cn\assets\bin\Data")
INDEX = Path(r"D:\claude\gf\gfserver\apk_cn\INDEX.tsv")
OUT = Path(r"D:\claude\gf\gfserver\tools\_mobile_lua")
KEY = b"lvbb3zfc3faa8mq1rx0r0gl61b4338fa"
NEEDLES = ("allyMySideMove", "MySide", "Mission/", "startEnemyTurn",
           "EnqueueAndRequest", "night_enemy")


def xor_stream(b):
    return bytes(v ^ KEY[i % 32] for i, v in enumerate(b))


def main():
    rows = []
    for line in INDEX.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) >= 4 and "TextAsset" in parts[3]:
            rows.append((parts[0], int(parts[1])))
    print("TextAsset bundles: %d" % len(rows), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    hits = []
    for name, size in sorted(rows, key=lambda r: -r[1]):
        p = APK_DATA / name
        try:
            env = UnityPy.load(str(p))
            for o in env.objects:
                if o.type.name != "TextAsset":
                    continue
                d = o.read()
                raw = d.m_Script if hasattr(d, "m_Script") else b""
                if isinstance(raw, str):
                    raw = raw.encode("utf-8", "ignore")
                raw = bytes(raw)
                tn = getattr(d, "m_Name", "") or "?"
                dec = xor_stream(raw)
                txt = dec.decode("utf-8", "ignore")
                pr = sum(c in (9, 10, 13) or 0x20 <= c < 0x7F for c in dec) / max(1, len(dec))
                found = [n for n in NEEDLES if n in txt]
                print("%-34s %8d name=%-30s print=%.2f %s"
                      % (name, len(raw), tn[:30], pr, found), flush=True)
                if found:
                    hits.append((name, tn, found))
                    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", tn)
                    (OUT / (name + "_" + safe + ".lua")).write_text(txt, encoding="utf-8")
            del env
        except Exception as exc:  # noqa: BLE001
            print("%-34s ERROR %s" % (name, exc), flush=True)
    print("HITS: %d" % len(hits))
    for h in hits:
        print("  ", h)


if __name__ == "__main__":
    main()
