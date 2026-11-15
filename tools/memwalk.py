"""Read raw memory from the running game process on the emulator.

Usage:
  python memwalk.py <pid> <hex-va> [nbytes]        # hex dump
  python memwalk.py <pid> --ptr <hex-va> [depth]   # follow pointer chain
  python memwalk.py <pid> --dict <hex-va>          # dump a .NET Dictionary

Requires `adb root` to have been run (the emulator grants root).  Addresses
are absolute process VAs (libil2cpp base 0x400023a00000 + ELF VA).
"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
DEV = "127.0.0.1:16384"
TMP_DEV = "/data/local/tmp/mw.bin"
TMP_HOST = Path(tempfile.gettempdir()) / "mw.bin"


def read(pid, va, n):
    page = va & ~0xFFF
    off = va - page
    blocks = (off + n + 4095) // 4096
    subprocess.run([ADB, "-s", DEV, "shell",
                    "dd if=/proc/%d/mem of=%s bs=4096 skip=%d count=%d 2>/dev/null"
                    % (pid, TMP_DEV, page // 4096, blocks)],
                   check=True, capture_output=True)
    subprocess.run([ADB, "-s", DEV, "pull", TMP_DEV, str(TMP_HOST)],
                   check=True, capture_output=True)
    return TMP_HOST.read_bytes()[off:off + n]


def u64(b, o=0):
    return struct.unpack_from("<Q", b, o)[0]


def i32(b, o=0):
    return struct.unpack_from("<i", b, o)[0]


def read_csstring(pid, ptr):
    """Read a .NET string (length@0x10, UTF-16 chars@0x14)."""
    head = read(pid, ptr + 0x10, 8)
    ln = i32(head, 0)
    if ln <= 0 or ln > 512:
        return ""
    raw = read(pid, ptr + 0x14, ln * 2)
    return raw.decode("utf-16-le", "replace")


def dump_dict(pid, ptr, max_entries=40):
    """Dump a .NET Dictionary<string, T>: entries array holds {hash,next,key,val}."""
    head = read(pid, ptr, 0x40)
    buckets = u64(head, 0x8)
    entries = u64(head, 0x10)
    count = i32(head, 0x20)
    print("dict %#x buckets=%#x entries=%#x count=%d" % (ptr, buckets, entries, count))
    n = min(count, max_entries)
    raw = read(pid, entries, 0x20 * n)
    for i in range(n):
        o = i * 0x20
        key = u64(raw, o + 0x8)
        val = u64(raw, o + 0x10)
        try:
            s = read_csstring(pid, key)
        except Exception as e:  # noqa: BLE001
            s = "<err %s>" % e
        print("  [%d] %-72s -> %#x" % (i, s, val))
    if count > n:
        print("  ... %d more" % (count - n))


def main():
    pid = int(sys.argv[1])
    if "--dict" in sys.argv:
        dump_dict(pid, int(sys.argv[sys.argv.index("--dict") + 1], 16))
        return
    if "--ptr" in sys.argv:
        va = int(sys.argv[sys.argv.index("--ptr") + 1], 16)
        depth = int(sys.argv[sys.argv.index("--ptr") + 2]) if len(sys.argv) > sys.argv.index("--ptr") + 2 else 4
        for i in range(depth):
            v = u64(read(pid, va, 8))
            print("  [%d] %#x -> %#x" % (i, va, v))
            if not v:
                break
            va = v
        return
    va = int(sys.argv[2], 16)
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 64
    data = read(pid, va, n)
    for i in range(0, n, 16):
        chunk = data[i:i + 16]
        print("%#x  %-48s  %s" % (va + i,
                                  " ".join("%02x" % c for c in chunk),
                                  "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)))


if __name__ == "__main__":
    main()
