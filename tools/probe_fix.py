"""运行时读取客户端修复状态：listFixAction + FixAction._gun 字段。

用法: python probe_fix.py <pid> <libil2cpp_base_hex>
"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
DEV = "emulator-5554"
TMP_DEV = "/data/local/tmp/mw.bin"
TMP_HOST = Path(tempfile.gettempdir()) / "mwf.bin"

PID = int(sys.argv[1]) if len(sys.argv) > 1 else 0
BASE = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0

_pages = {}


def _page(page, blocks=1):
    key = (page, blocks)
    v = _pages.get(key)
    if v is not None:
        return v
    for _ in range(3):
        r = subprocess.run([ADB, "-s", DEV, "shell",
                            "dd if=/proc/%d/mem of=%s bs=4096 skip=%d count=%d 2>/dev/null"
                            % (PID, TMP_DEV, page // 4096, blocks)],
                           capture_output=True)
        if r.returncode == 0:
            subprocess.run([ADB, "-s", DEV, "pull", TMP_DEV, str(TMP_HOST)],
                           capture_output=True)
            d = TMP_HOST.read_bytes()
            if len(d) >= blocks * 4096:
                _pages[key] = d
                return d
    _pages[key] = b""
    return b""


def read(va, n):
    page = va & ~0xFFF
    off = va - page
    blocks = (off + n + 4095) // 4096
    d = _page(page, blocks)
    if not d:
        raise ValueError("unmapped %#x" % va)
    return d[off:off + n]


def u64(va):
    return struct.unpack("<Q", read(va, 8))[0]


def u32(va):
    return struct.unpack("<i", read(va, 4))[0]


SLOT_GAMEDATA = 0x7ABC918      # GameData 类缓存槽（ELF VA）

def cls_name(obj):
    k = P.u64(obj) if False else u64(obj)
    p = u64(k + 0x10)
    s = b""
    while len(s) < 64:
        c = read(p + len(s), 1)
        if c == b"\x00":
            break
        s += c
    return s.decode("latin1")


def main():
    global PID, BASE
    PID = int(sys.argv[1])
    BASE = int(sys.argv[2], 16)
    p1 = u64(BASE + SLOT_GAMEDATA)
    p2 = u64(p1)
    st = u64(p2 + 0xB8)
    print("statics = %#x" % st)
    lst = u64(st + 0x3D8)     # listFixAction
    print("listFixAction obj = %#x" % lst)
    if not lst:
        raise SystemExit("list null")
    items = u64(lst + 0x10)
    size = u32(lst + 0x18)
    print("count = %d" % size)
    for i in range(min(size, 8)):
        fa = u64(items + 0x20 + 8 * i)
        if not fa:
            continue
        slot_id = u32(fa + 0x10)
        gun_id = u64(fa + 0x18)
        start_t = u32(fa + 0x30)
        gun = u64(fa + 0x28)
        print("FixAction[%d] @%#x slot=%d gunId=%d startTime=%d _gun=%#x"
              % (i, fa, slot_id, gun_id, start_t, gun))
        if gun:
            print("   gun.id=%d life=%d maxLife=%d status=%d level=%d number=%d"
                  % (u64(gun + 0x18), u32(gun + 0x144), u32(gun + 0x178),
                     u32(gun + 0x180), u32(gun + 0x17C), u32(gun + 0x188)))


if __name__ == "__main__":
    main()
