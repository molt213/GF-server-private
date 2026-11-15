"""Find the client's daily_pass table in the parsed STC set.

The APK unpacker class 'Daily_pass' has column seq iissssssiissssssi (16
cols) per unpack_seqs.json.  Scan all parsed tables for 16-col tables whose
row shapes include that seq OR whose content smells like gift/start_time.
"""
import json
from pathlib import Path

T = Path(r"D:\claude\gf\gfport\port\out\stc\tables2")
TGT = "iissssssiissssssi"

for p in sorted(T.glob("*.json"), key=lambda p: int(p.stem) if p.stem.isdigit() else 99999):
    if not p.stem.isdigit():
        continue
    d = json.loads(p.read_text(encoding="utf-8"))
    rows = d.get("rows") or []
    if not rows:
        continue
    w = len(rows[0])
    if w != 16:
        continue
    sh0 = "".join("i" if isinstance(v, int) else "s" for v in rows[0])
    tag = " <== SEQ MATCH" if sh0 == TGT else ""
    print(p.stem, "rows=%d shape=%s%s" % (len(rows), sh0, tag))
    if tag or any(isinstance(v, str) and ("gift" in v.lower() or v.startswith("20")) for v in rows[0]):
        print("   row0:", str(rows[0])[:220])
