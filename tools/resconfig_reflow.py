"""把 UnityFS 清单包的 blocksInfo 从「尾部」挪到「头部」，不动 payload 一个字节。

为什么需要：改包后的客户端在真机上首次运行时，是把下载到的清单**当内存流**加载
（还没落盘）。Unity 对 flags 带 0x80（blocksInfo 在文件尾）的包，在内存流上要
seek 到 size-blocksInfoSize，一旦流长度与头部 size 不完全一致就报
`archive:/CAB-xxx/CAB-xxx is corrupted! [Position out of bounds!]` 然后 SIGTRAP。
官方 APK 内置的清单是 0x40/0x43（info 在头），我们历次编辑出来的都是 0xc2
（info 在尾）——PC/模拟器上能跑是因为那时清单早就落在磁盘上、走的是可 seek 的
文件路径。

本工具只重排容器：解出 blocksInfo，清掉 0x80，把（重新压缩的）blocksInfo 放到
头后面，数据块原样接上，最后修正总长度。payload 字节不变。

用法：
  python tools/resconfig_reflow.py <in> <out>        # 转换
  python tools/resconfig_reflow.py --check <file>    # 只打印头部信息
"""
import struct
import sys

import lz4.block as lz4b

FLAG_INFO_AT_END = 0x80


def parse_header(data):
    if data[:8] != b"UnityFS\0":
        raise SystemExit("不是 UnityFS 包")
    i = 8
    version = struct.unpack(">I", data[i:i + 4])[0]
    i += 4
    i = data.index(b"\0", i) + 1          # unity version
    i = data.index(b"\0", i) + 1          # unity revision
    size = struct.unpack(">q", data[i:i + 8])[0]
    i += 8
    cbinfo, ubinfo, flags = struct.unpack(">III", data[i:i + 12])
    i += 12
    return {
        "version": version,
        "size": size,
        "cbinfo": cbinfo,
        "ubinfo": ubinfo,
        "flags": flags,
        "header_end": i,
    }


def reflow(src, dst):
    data = open(src, "rb").read()
    h = parse_header(data)
    if not (h["flags"] & FLAG_INFO_AT_END):
        print("已经是 info 在头（flags=%#x），无需转换" % h["flags"])
        if src != dst:
            open(dst, "wb").write(data)
        return 0
    if h["size"] != len(data):
        raise SystemExit("头部 size=%d 与实际 %d 不一致，先查清再动" % (h["size"], len(data)))

    info_off = h["size"] - h["cbinfo"]
    comp = data[info_off:h["size"]]
    raw = lz4b.decompress(comp, uncompressed_size=h["ubinfo"])
    if len(raw) != h["ubinfo"]:
        raise SystemExit("blocksInfo 解压后 %d 字节，头部说 %d" % (len(raw), h["ubinfo"]))

    data_region = data[h["header_end"]:info_off]
    new_comp = lz4b.compress(raw, store_size=False)
    new_flags = (h["flags"] & ~FLAG_INFO_AT_END) | 0x02   # 保持 LZ4 压缩，info 挪到头部
    new_size = h["header_end"] + len(new_comp) + len(data_region)

    head = bytearray(data[:h["header_end"]])
    struct.pack_into(">q", head, h["header_end"] - 12 - 8, new_size)
    struct.pack_into(">II", head, h["header_end"] - 12,
                     len(new_comp), len(raw))
    struct.pack_into(">I", head, h["header_end"] - 4, new_flags)

    out = bytes(head) + new_comp + data_region
    open(dst, "wb").write(out)
    print("in  %d B flags=%#x info@尾" % (len(data), h["flags"]))
    print("out %d B flags=%#x info@头  blocks=%d  data=%d"
          % (len(out), new_flags, len(new_comp), len(data_region)))
    check = parse_header(out)
    assert check["size"] == len(out), "自检失败：size 字段不对"
    assert not (check["flags"] & FLAG_INFO_AT_END), "自检失败：0x80 还在"
    return 0


def main(argv):
    if len(argv) >= 2 and argv[1] == "--check":
        for p in argv[2:]:
            h = parse_header(open(p, "rb").read(4096))
            print("%-56s size=%-10d flags=%#x info=%s"
                  % (p, h["size"], h["flags"],
                     "尾" if h["flags"] & FLAG_INFO_AT_END else "头"))
        return 0
    if len(argv) != 3:
        print(__doc__)
        return 2
    return reflow(argv[1], argv[2])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
