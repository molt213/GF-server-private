"""M17 probe: batch client-side disassembly queries for endpoint schemas.

Run from anywhere:  python tools/probe_client.py
Reads the IL2CPP arm64 + symmap via gfport dis_tool.  Encrypted bodies print
nothing (known anti-cheat behavior) -- that is itself information.
"""
import os
import sys

GFPORT = r"D:\claude\gf\gfport\port\proto"
sys.path.insert(0, GFPORT)
import dis_tool as dt  # noqa: E402


def show(va, n=120, grep=None):
    ls = dt.dis(va, n)
    for l in ls:
        if grep is None or any(k in l for k in grep):
            print(l)


def find1(cls, meth):
    hits = dt.find("", cls, meth)
    return hits[0] if hits else None


def ctors(cls):
    out = []
    for g in range(dt.NM):
        t = int(dt.mtype[g])
        if dt.full[t] == cls and int(dt.VA[g]) >= 0:
            out.append((int(dt.VA[g]), dt.mname[g]))
    return out


print("=" * 30, "1. AttendanceInfo / ReturnAttendanceInfo ctors")
for cls in ("AttendanceInfo", "ReturnAttendanceInfo"):
    for va, mn in ctors(cls):
        if mn in (".ctor",):
            print("--- %s::%s %s" % (cls, mn, hex(va)))
            show(va, 200, grep=("; =", "->"))

print("=" * 30, "2. cosmeticBuy: sender + handler")
for g in range(dt.NM):
    mn = (dt.mname[g] or "")
    t = int(dt.mtype[g])
    tn = dt.full[t]
    if int(dt.VA[g]) >= 0 and ("cosmetic" in mn.lower() or "cosmetic" in tn.lower()):
        print(hex(int(dt.VA[g])), tn + "::" + mn)

print("=" * 30, "3. Explore getMallList sender/handler")
for g in range(dt.NM):
    mn = (dt.mname[g] or "")
    t = int(dt.mtype[g])
    tn = dt.full[t]
    if int(dt.VA[g]) >= 0 and "malllist" in mn.lower().replace("_", ""):
        print(hex(int(dt.VA[g])), tn + "::" + mn)

print("=" * 30, "4. Dorm write endpoints (changeSkin/Medal/data_cell/share)")
for g in range(dt.NM):
    mn = (dt.mname[g] or "")
    t = int(dt.mtype[g])
    tn = dt.full[t]
    if int(dt.VA[g]) < 0:
        continue
    low = mn.lower()
    if tn.startswith("Dorm") or "dorm" in tn.lower():
        if any(k in low for k in ("changeskin", "medal", "datacell", "data_cell", "share", "request")):
            print(hex(int(dt.VA[g])), tn + "::" + mn)

print("=" * 30, "5. Index/adjutant sender + handler")
for g in range(dt.NM):
    mn = (dt.mname[g] or "")
    t = int(dt.mtype[g])
    tn = dt.full[t]
    if int(dt.VA[g]) >= 0 and "adjutantmulti" in (mn + tn).lower().replace("_", ""):
        print(hex(int(dt.VA[g])), tn + "::" + mn)

print("=" * 30, "6. medal: client model classes")
for g in range(dt.NM):
    t = int(dt.mtype[g])
    tn = dt.full[t]
    if tn.lower().startswith("medal") and int(dt.VA[g]) >= 0:
        print(hex(int(dt.VA[g])), tn + "::" + dt.mname[g])
        break

print("=" * 30, "7. getEventInfo sender (Data/Controller)")
for g in range(dt.NM):
    mn = (dt.mname[g] or "")
    t = int(dt.mtype[g])
    tn = dt.full[t]
    if int(dt.VA[g]) >= 0 and mn.lower().replace("_", "") in (
            "requestgeteventinfo", "geteventinfohandler", "requesteventinfo"):
        print(hex(int(dt.VA[g])), tn + "::" + mn)

print("=" * 30, "8. RequestGetEventInfo* anything")
for g in range(dt.NM):
    mn = (dt.mname[g] or "")
    if int(dt.VA[g]) >= 0 and mn.startswith("RequestGetEvent"):
        t = int(dt.mtype[g])
        print(hex(int(dt.VA[g])), dt.full[t] + "::" + mn)
