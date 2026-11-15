"""运行时字面量解析：adrp+ldr 的 slot VA -> [slot] -> [slotptr] -> .NET string。

为什么不能静态解：slot 在 .bss 里，文件里只有重定位 addend，真正的字符串指针
是运行时填的（bss 镜像区 40002b85f000-40002bb9e000）。

用法:
  python rtlit.py <pid> --slots 0x7ace2e8,0x79b90c28
  python rtlit.py <pid> --dis <bin> <bin_base_hex> <start_hex> [n_insn]
     反汇编窗口，把每条 adrp+ldr 取到的 slot 直接注成字符串
"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ADB = r"E:\Program Files\Netease\MuMu\nx_main\adb.exe"
DEV = "emulator-5554"  # MuMu adb serial; check `adb devices` after emulator restart
TMP_DEV = "/data/local/tmp/mw.bin"
TMP_HOST = Path(tempfile.gettempdir()) / "mw.bin"
BASE = 0x400023A00000

_pages = {}


def _page(page, blocks=1):
    key = (page, blocks)
    v = _pages.get(key)
    if v is not None:
        return v
    for attempt in range(3):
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


def csstring(ptr):
    try:
        ln = struct.unpack("<i", read(ptr + 0x10, 4))[0]
    except ValueError:
        return None
    if not (0 < ln < 300):
        return None
    try:
        return read(ptr + 0x14, ln * 2).decode("utf-16-le", "replace")
    except ValueError:
        return None


def lit_of_slot(slot_va):
    """slot VA (ELF VA, not runtime) -> string or None."""
    try:
        v1 = u64(BASE + slot_va)
    except ValueError:
        return None
    if not (0x400000000000 < v1 < 0x400100000000):
        return None
    try:
        v2 = u64(v1)
    except ValueError:
        return None
    if not (0x700000000000 < v2 < 0x800000000000):
        return None
    return csstring(v2)


PID = 0


def _ann(ins, regs, out):
    op, ops = ins.mnemonic, ins.op_str
    if op == "adrp":
        try:
            rd, imm = ops.split(", ")
            regs[rd] = int(imm.replace("#", ""), 16)
        except Exception:  # noqa: BLE001
            pass
    elif op == "ldr" and "[" in ops:
        try:
            lhs, rest = ops.split(", [", 1)
            base, offs = rest.rstrip("]").split(", #")
            if base in regs and lhs == base:
                va = regs[base] + int(offs, 16)
                s = lit_of_slot(va)
                if s is not None:
                    out.append("   ; %#x = %r" % (va, s))
        except Exception:  # noqa: BLE001
            pass


def main():
    global PID
    PID = int(sys.argv[1])
    if sys.argv[2] == "--slots":
        for a in sys.argv[3].split(","):
            v = int(a, 16)
            print("%#010x -> %r" % (v, lit_of_slot(v)))
        return
    if sys.argv[2] == "--dis":
        from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
        binf, bbase = sys.argv[3], int(sys.argv[4], 16)
        start = int(sys.argv[5], 16)
        n = int(sys.argv[6]) if len(sys.argv) > 6 else 200
        raw = Path(binf).read_bytes()
        md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
        md.detail = False
        regs = {}
        for ins in md.disasm(raw[start - bbase:start - bbase + n * 4], start):
            out = []
            _ann(ins, regs, out)
            print("  %#x  %-8s %-42s%s" % (ins.address, ins.mnemonic, ins.op_str,
                                           "".join(out)))
        return


if __name__ == "__main__":
    main()
