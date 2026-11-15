"""从 InitResponseListeners 的反汇编文本里抽出 (消息id, MethodInfo 单元, parser) 三元组，
再把 MethodInfo 单元从运行中内存解成实际方法 VA（供 symmap 查名）。

用法: python irlparse.py <dis_text> <out_json>
输出 json: [{"id":"0x4344","cell":"0x7a0a000+0xa70","parser":"S_Xxx"}]
另打印 "CELL <id> <cell_va_hex>" 供后续内存读取。
"""
import json
import re
import sys

txt = open(sys.argv[1], encoding="utf-8").read().splitlines()

regs = {}          # reg -> ("cell", addr) / ("other",)
entries = []
last_parser = None
last_parser_index = -1
cur_id = None

adrp_pat = "adrp"
for ln in txt:
    s = ln.strip()
    if "get_Parser" in s and ";" in s:
        last_parser = s.split(";")[-1].strip().split("::")[0]
        last_parser_seen = True
    if s.startswith("0x") is False:
        continue
    parts = s.split(None, 2)
    if len(parts) < 3:
        continue
    mnem = parts[1]
    ops = parts[2].split(";")[0].strip()
    if mnem == "adrp" and ops.startswith("x"):
        reg, _, imm = ops.partition(",")
        imm = imm.strip().lstrip("#")
        regs[reg.strip()] = ("page", int(imm, 16))
        continue
    if mnem in ("ldr", "ldrb") and "[" in ops:
        dst = ops.split(",")[0].strip()
        inner = ops.split("[")[1].split("]")[0]
        base = inner.split(",")[0].strip()
        disp = 0
        if "," in inner:
            disp = int(inner.split(",")[1].strip().lstrip("#"), 0)
        d = regs.get(base)
        if d and d[0] == "page":
            regs[dst] = ("cell", d[1] + disp)
        elif d and d[0] == "cell" and disp == 0:
            regs[dst] = ("litcell", d[1])
        else:
            regs[dst] = ("other",)
        continue
    if mnem == "mov" and ops.startswith("w1,") and "#0x" in ops:
        cur_id = ops.split("#")[1].strip()
        continue
    if mnem == "mov" and ops.count(",") == 1:
        dst = ops.split(",")[0].strip()
        if dst.startswith("x"):
            regs[dst] = ("other",)
        continue
    if mnem == "bl":
        if "OnGetResponseDelegate::.ctor" in s:
            entries.append({"id": None, "cell": None, "parser": last_parser})
            d = regs.get("x2")
            if d and d[0] in ("cell", "litcell"):
                entries[-1]["cell"] = d[1]
        elif "RegisterListener" in s:
            if entries:
                entries[-1]["id"] = cur_id
        elif "get_Parser" in s:
            pass
        for k in list(regs):
            regs[k] = ("other",)
        continue
    if mnem == "mov" and ops.startswith("w1,") and "#0x" in ops:
        cur_id = ops.split("#")[1].strip()
        continue

for e in entries:
    cid = e["id"]
    ca = e["cell"]
    print("CELL %-8s %s  parser=%s"
          % (cid, ("%#x" % ca) if ca else "?", e["parser"]))

if len(sys.argv) > 2:
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(entries, f)
