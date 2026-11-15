"""把运行时 dump 的代码页拼回磁盘 .so 镜像后反汇编（反作弊按方法加密的体）。

磁盘上被加密的方法体（dis() 空）在进程内是明文；用 /proc/<pid>/mem 按页
dump 下来，按 **文件偏移** 拼进 dis_tool 的 raw，再用 dis_tool.dis() 反汇编：
用文件偏移当地址，adrp/bl 的目标自然落回文件 VA，字符串与符号解析照常可用。

用法：
  python tools/dis_runtime_dump.py --page tools/_lo.bin --off 0x3850000 \
        --va 0x3850180:0x3850438 --count 160
"""
import argparse
import sys
from pathlib import Path

PROTO = Path(r"D:\claude\gf\gfport\port\proto")
sys.path.insert(0, str(PROTO))

import dis_tool  # noqa: E402


def patch(page_bytes, file_off):
    raw = dis_tool.raw
    if file_off + len(page_bytes) > len(raw):
        sys.exit("page exceeds image")
    dis_tool.raw = raw[:file_off] + page_bytes + raw[file_off + len(page_bytes):]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", required=True)
    ap.add_argument("--off", required=True, help="该页在 .so 内的文件偏移")
    ap.add_argument("--va", required=True, help="要反汇编的 VA 列表, 逗号分隔")
    ap.add_argument("--count", type=int, default=120)
    a = ap.parse_args()

    page = Path(a.page).read_bytes()
    patch(page, int(a.off, 0))
    for tok in a.va.split(","):
        va = int(tok, 0)
        print("== %#x ==" % va)
        for line in dis_tool.dis(va, a.count):
            print(line)


if __name__ == "__main__":
    main()
