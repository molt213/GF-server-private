"""临时调试：打印 RequestUrls statics 读取情况。"""
import struct
import sys

sys.path.insert(0, r"D:\claude\gf\gfserver\tools\_round2")
import urls as U  # noqa  (模块顶层会跑一次 dump，这里复用它的 read/il2cpp_str)

# 重新显式读一遍
blk = U.read(U.STATICS, 0x1080)
print("len(blk) = %d" % len(blk))
for off in range(0, min(len(blk), 0x40), 8):
    v = struct.unpack_from("<Q", blk, off)[0]
    print("  off %#x -> %#x  in_range=%s" % (off, v, 0x4000000000 < v < 0x8000000000))
print("klass=%#x statics=%#x CELL=%#x" % (U.KLASS, U.STATICS, U.CELL))
for off in (0xB80, 0xBD0):
    v = struct.unpack_from("<Q", blk, off)[0]
    print("off %#x -> %#x str=%r" % (off, v, U.il2cpp_str(v)))
