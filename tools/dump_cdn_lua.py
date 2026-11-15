"""Dump the Lua hotfix bundle that the CDN serves to the mobile client.

server/data/cdn/android3060/<hash>assettextlpatch.ab is what the client actually
downloads (requests.log line 14796), so its TextAssets -- XOR'd with the 32-byte
key -- are the Lua the running client executes.  Decrypt them all, then report
which ones mention the route literal that global-metadata.dat does not contain.
"""
import re
from pathlib import Path

import UnityPy

BUNDLE = Path(r"D:\claude\gf\gfserver\server\data\cdn\android3060"
              r"\00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab")
OUT = Path(r"D:\claude\gf\gfserver\tools\_cdn_lua")
KEY = b"lvbb3zfc3faa8mq1rx0r0gl61b4338fa"
NEEDLES = ("allyMySideMove", "FriendAllyTeamTurn", "SuccessJsonHandleData",
           "Mission/", "EnqueueAndRequest", "night_enemy")
DUMP_ALL = True


def xor_stream(b):
    return bytes(v ^ KEY[i % 32] for i, v in enumerate(b))


def main():
    print("bundle: %s (%d bytes)" % (BUNDLE.name, BUNDLE.stat().st_size), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    env = UnityPy.load(str(BUNDLE))
    n = 0
    hits = []
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        d = o.read()
        raw = d.m_Script if hasattr(d, "m_Script") else b""
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "ignore")
        raw = bytes(raw)
        name = getattr(d, "m_Name", "") or "?"
        dec = xor_stream(raw)
        txt = dec.decode("utf-8", "ignore")
        pr = sum(c in (9, 10, 13) or 0x20 <= c < 0x7F for c in dec) / max(1, len(dec))
        n += 1
        found = [x for x in NEEDLES if x in txt]
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
        if found or DUMP_ALL:
            path = OUT / (safe + ".lua")
            k = 1
            while path.exists():
                path = OUT / ("%s#%d.lua" % (safe, k))
                k += 1
            path.write_text(txt, encoding="utf-8")
        if found:
            hits.append((name, found))
        if pr < 0.9:
            print("  LOW-PRINT %-34s %7d print=%.2f" % (name, len(raw), pr), flush=True)
    print("TextAssets: %d ; hits: %d" % (n, len(hits)))
    for name, found in hits:
        print("  HIT %-40s %s" % (name, found))


if __name__ == "__main__":
    main()
