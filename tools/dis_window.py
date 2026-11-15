"""Disassemble a /proc/<pid>/mem page dump (decrypted method bodies).

Unlike dis_mem.py this takes the page file / page VA / method VA as
arguments, so one dump can be reused for several methods and no full .so
image is loaded.

  python tools/dis_window.py --page tools/_cfee_page.bin \
      --page-va 0x2390000 --va 0x23903a8 --count 140
"""
import argparse
import sys
from pathlib import Path

import numpy as np
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

OUT = Path(r"D:\claude\gf\gfport\port\out")


def load_syms():
    d = np.load(OUT / "symmap.npz")
    va = d["va"]
    names = d["name"] if "name" in d else None
    rev = {}
    if names is None:
        # dis_tool resolves names from metadata; fall back to va-only map
        return rev
    for i, v in enumerate(va):
        if int(v) >= 0:
            rev.setdefault(int(v), str(names[i]))
    return rev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", required=True)
    ap.add_argument("--page-va", required=True)
    ap.add_argument("--va", required=True)
    ap.add_argument("--count", type=int, default=140)
    a = ap.parse_args()

    raw = Path(a.page).read_bytes()
    page_va = int(a.page_va, 0)
    va = int(a.va, 0)
    off = va - page_va
    if off < 0 or off >= len(raw):
        sys.exit("method VA outside dumped page")
    rev = load_syms()
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    md.detail = False
    code = raw[off:off + a.count * 4]
    for ins in md.disasm(code, va):
        note = ""
        if ins.mnemonic in ("bl", "b", "b.eq", "b.ne", "cbz", "cbnz", "tbz", "tbnz") \
                and ins.op_str.startswith("#"):
            try:
                t = int(ins.op_str[1:], 16)
            except ValueError:
                t = None
            if t is not None and t in rev:
                note = "   -> " + rev[t]
        print("  %#x  %-8s %s%s" % (ins.address, ins.mnemonic, ins.op_str, note))


if __name__ == "__main__":
    main()
