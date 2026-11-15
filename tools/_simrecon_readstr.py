"""读运行时 Il2CppString：_simrecon_readstr.py <slot_addr> [...]
slot 是 adrp+ldr 指到的 .data 槽，槽里存指向 Il2CppString 的指针。
布局：+0x10 = int32 length, +0x14 = UTF-16 字符。
只用于侦察（dump_rt_dis 同款 adb 内存读取，页粒度）。
"""
import struct
import subprocess
import sys

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
BASE = 0x400023a00000
SERIAL = "127.0.0.1:16384"
PID = "10004"


def readmem(addr, n):
    r = subprocess.run(
        [ADB, "-s", SERIAL, "exec-out", "dd", "if=/proc/%s/mem" % PID,
         "bs=4096", "skip=%d" % (addr >> 12),
         "count=%d" % (((addr + n - 1) >> 12) - (addr >> 12) + 1)],
        capture_output=True)
    d = r.stdout
    return d[addr - (addr & ~0xFFF):][:n]


def readstr_at_slot(slot):
    ptr = struct.unpack("<Q", readmem(slot, 8))[0]
    if ptr == 0:
        return None
    hdr = readmem(ptr, 0x14)
    ln = struct.unpack_from("<i", hdr, 0x10)[0]
    if ln < 0 or ln > 4096:
        return "<bad len %d>" % ln
    raw = readmem(ptr + 0x14, ln * 2)
    return raw.decode("utf-16-le", "replace")


if __name__ == "__main__":
    for a in sys.argv[1:]:
        try:
            v = readstr_at_slot(int(a, 0))
        except Exception as e:
            v = "<err %s>" % e
        print(a, "->", repr(v))
