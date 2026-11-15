"""用运行时 dump 的代码页反汇编（带 dis_tool 的字符串/符号注解）。

dump 文件固定为 `_round3/shop_36xxxx.bin`（那一段 0x3690000..0x36a5000 的进程内存，
见 dump_va_range.py 的 dd 姿势），其偏移 0 对应文件 VA 0x3690000。

用法:
  python camp_dis.py 0x369fae4 0x369fbf0 --count 120
"""
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import dis_tool  # noqa: E402

DUMP = Path(r"D:\claude\gf\gfserver\tools\_round3\shop_36xxxx.bin")
DUMP_BASE = 0x3690000


def patch(buf, base):
    raw = dis_tool.raw
    if base + len(buf) > len(raw):
        sys.exit("dump exceeds image size")
    dis_tool.raw = raw[:base] + buf + raw[base + len(buf):]


def main():
    va_toks = [a for a in sys.argv[1:] if not a.startswith("--")]
    count = int(sys.argv[sys.argv.index("--count") + 1]) if "--count" in sys.argv else 160
    patch(DUMP.read_bytes(), DUMP_BASE)
    for tok in va_toks:
        va = int(tok, 0)
        print("===== VA %#x =====" % va)
        for line in dis_tool.dis(va, n=count, stop_ret=False):
            print(line)


main()
