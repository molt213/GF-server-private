"""改 UnityFS 清单包里那个 6 位的资源版本串（如 190227 → 190110），其余字节不动。

为什么：真机客户端拿到清单后会按里面的版本号拼出**内置**配置包的名字
`3060_<版本>_AndroidResConfigData2018`，再从 APK 的 archive 里加载它。
APK 里只有 190110 那一份；我们的清单是 190227，于是它去找一个不存在的包，
报 `archive:/CAB-.../CAB-... is corrupted! [Position out of bounds!]` 然后 SIGTRAP。
PC/模拟器能跑是因为那边的缓存里早就有 190227 的包。

做法：只替换承载该字符串的那个数据块里的 6 个字节，重新压缩这一块、更新
blocksInfo 里的压缩长度，节点偏移（未压缩空间）不受影响。

用法：
  python tools/resconfig_version.py <in> <out> <新版本串>
"""
import struct
import sys

import lz4.block as lz4b


def parse_header(data):
    i = 8
    i += 4                                   # version
    i = data.index(b"\0", i) + 1             # unity version
    i = data.index(b"\0", i) + 1             # unity revision
    size = struct.unpack(">q", data[i:i + 8])[0]
    i += 8
    cbinfo, ubinfo, flags = struct.unpack(">III", data[i:i + 12])
    i += 12
    return size, cbinfo, ubinfo, flags, i


def decomp(blk, size, ctype):
    if ctype in (2, 3):
        return lz4b.decompress(blk, uncompressed_size=size)
    if ctype == 1:
        import lzma
        return lzma.decompress(blk)
    return blk


def comp(blk, ctype):
    return lz4b.compress(blk, store_size=False) if ctype in (2, 3) else blk


def main(argv):
    if len(argv) != 4:
        print(__doc__)
        return 2
    src, dst, newver = argv[1], argv[2], argv[3].encode()
    if len(newver) != 6 or not newver.isdigit():
        raise SystemExit("新版本串必须是 6 位数字")

    data = open(src, "rb").read()
    size, cbinfo, ubinfo, flags, head_end = parse_header(data)
    if size != len(data):
        raise SystemExit("size 字段与实际长度不一致")
    ctype = flags & 0x3F
    info_at_end = bool(flags & 0x80)
    if info_at_end:
        info = decomp(data[size - cbinfo:size], ubinfo, ctype)
        data_start = head_end
    else:
        info = decomp(data[head_end:head_end + cbinfo], ubinfo, ctype)
        data_start = head_end + cbinfo

    j = 16
    n = struct.unpack(">I", info[j:j + 4])[0]
    j += 4
    blocks = []
    for _ in range(n):
        us, cs, f = struct.unpack(">IIH", info[j:j + 10])
        j += 10
        blocks.append([us, cs, f])
    node_blob = info[j:]                     # 节点表等，原样沿用

    # 拆块：原始压缩长度快照要留着拼文件
    old_cs = [b[1] for b in blocks]
    chunks, p = [], data_start
    for us, cs, f in blocks:
        chunks.append(decomp(data[p:p + cs], us, f & 0x3F))
        p += cs
    payload = b"".join(chunks)
    assert len(payload) == sum(b[0] for b in blocks)

    # 定位版本串：ResData 类名后紧跟 (int32 3060, uint32 长度=6, 6 位数字)。
    # 用完整模式 + rfind，避免命中前面元数据里的同名类名。
    pat = b"ResData\x00" + struct.pack("<iI", 3060, 6)
    anchor = payload.rfind(pat)
    if anchor < 0:
        raise SystemExit("payload 里找不到 ResData+3060 锚点")
    pos = anchor + len(pat)
    if not payload[pos:pos + 6].isdigit():
        raise SystemExit("版本串不是数字：%r" % payload[pos:pos + 6])

    # 定位承载它的块
    acc = 0
    for idx, (us, cs, f) in enumerate(blocks):
        if acc <= pos < acc + us:
            break
        acc += us
    else:
        raise SystemExit("定位不到块")

    new_chunk = bytearray(chunks[idx])
    local = pos - acc
    old = bytes(new_chunk[local:local + 6])
    new_chunk[local:local + 6] = newver
    new_blk = comp(bytes(new_chunk), blocks[idx][2] & 0x3F)
    blocks[idx][1] = len(new_blk)

    new_info = bytearray(info[:16])
    new_info += struct.pack(">I", n)
    for us, cs, f in blocks:
        new_info += struct.pack(">IIH", us, cs, f)
    new_info += node_blob
    new_info_c = comp(bytes(new_info), ctype)

    body = bytearray()
    p = data_start
    for i, (us, cs, f) in enumerate(blocks):
        body += new_blk if i == idx else data[p:p + old_cs[i]]
        p += old_cs[i]

    new_flags = flags & ~0x80                # info 统一挪到头部
    new_size = head_end + len(new_info_c) + len(body)
    head = bytearray(data[:head_end])
    struct.pack_into(">q", head, head_end - 20, new_size)
    struct.pack_into(">II", head, head_end - 12, len(new_info_c), len(new_info))
    struct.pack_into(">I", head, head_end - 4, new_flags)

    out = bytes(head) + new_info_c + bytes(body)
    open(dst, "wb").write(out)
    print("版本串 %s -> %s（payload 偏移 %d，块 %d/%d）"
          % (old.decode(), newver.decode(), pos, idx + 1, n))
    print("输出 %d B（原 %d B）flags %#x -> %#x"
          % (len(out), len(data), flags, new_flags))

    # 自检：重新解析并核对版本串
    size2, cb2, ub2, fl2, he2 = parse_header(out)
    assert size2 == len(out)
    info2 = decomp(out[he2:he2 + cb2], ub2, fl2 & 0x3F)
    assert info2[16:16 + 4] == info[16:16 + 4]      # 块数不变
    j2 = 16 + 4
    chunks2, p2 = [], he2 + cb2
    for _ in range(n):
        us, cs, f = struct.unpack(">IIH", info2[j2:j2 + 10])
        j2 += 10
        chunks2.append(decomp(out[p2:p2 + cs], us, f & 0x3F))
        p2 += cs
    assert newver in b"".join(chunks2)
    print("自检通过")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
