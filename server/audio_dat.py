"""音频 .dat 包的确定性生成配方（host 工具与设备服务端共用同一实现）。

客户端下载链路（tools/_ddfb_dis.txt:284-309）对 fileInABC==0 的行请求
`<resname>.dat`，解包层要求它是 zip（裸 CRI 数据会报
SharpZipLib "Cannot find central directory"）。每个 .dat 固定两个条目：

    <fileName>          裸音频原始字节（摘要 == 清单 fileHash）
    <fileName>.bytes    同一份裸音频原始字节（摘要 == 清单 fileHash）

Android 客户端的 CommonAudioController 实际按 `<fileName>.bytes` 打开音频，
登录复核也按 *.bytes 的长度检查缓存。2026-12-19 实机排查确认：此前把
`.bytes` 写成全零占位会让下载校验通过、AudioTrack 也启动，但播放的是零数据，
表现为全部静音。因此两个条目都必须携带真实 CRI 字节；两者均用 STORED、
固定 ZIP 元数据，产物仍只由裸文件、fileName、sizeOriginal 唯一决定。

客户端会对下载到的 .dat **文件本身** 算摘要并比对清单 fileHashs[]
（命中任一即可，tools/_cfee_dis.txt ResCenter::CompareFileExEx），所以同
一份裸文件在 host 与设备上必须生成**逐字节相同**的 .dat，否则：
  * 设备按需生成后摘要对不上 → 客户端反复重下；
  * 清单里的 fileHashs[0]/sizeCompress 也会随生成端变化。

说明：清单 fileHash/fileHashs 是客户端逐字节比对的**协议摘要**，算法由
游戏客户端固定为 SHA-1，不是本项目的安全边界，不能换成 SHA-256（换了
客户端会判定「文件校验失败」）。本模块只在生成清单/校验一致性时读它。

因此这里不使用 zlib 压缩真实内容：两个音频条目都用 ZIP_STORED，不经过
任何压缩器，字节只由裸文件内容决定。下方的确定性零流工具仅为旧格式兼容
保留，不参与音频 .dat 的生成。
host 上 CPython 的 zlib 与设备 Chaquopy 自带的 zlib 是不同构建，deflate
输出不保证一致；把压缩器从等式里去掉才能保证两端产物相同。清单
fileHashs[0]/sizeCompress 由 tools/regen_audio_dat.py 按实际字节回写。

zip 容器字段全部显式固定（不读文件系统时间/权限）：
    date_time=(1980,1,1,0,0,0)  create_system=0  external_attr=0o644<<16
    internal_attr=0  flag_bits=0（不做 data descriptor）

文件名一律经 ensure_plain_name 白名单校验；磁盘落点用 pathlib 在固定根
目录内拼接并用 Path.open() 打开，不接受请求字符串直接当路径。

本模块只用标准库，且不使用 multiprocessing。
"""
import binascii
import hashlib
import os
import struct
import tempfile
from pathlib import Path

# DOS 时间戳：1980-01-01 00:00:00（zip 格式最小合法值）
DOS_TIME = 0
DOS_DATE = 0x0021
VERSION_NEEDED = 20
EXTERNAL_ATTR = 0o644 << 16
LOCAL_CRC_OFFSET = 14          # 本地头里 CRC 字段的偏移

ZIP_STORED = 0
ZIP_DEFLATED = 8

# ------------------------------------------------------------------ deflate
# 固定 Huffman 码表（RFC 1951 3.2.6）：length 258 的码字是 285（8 位 0xC5），
# distance 1 的码字是 0（5 位）。一次 length-258 匹配 = 8+5 = 13 位。
_LEN_BASE = (3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31,
             35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258)
_LEN_EXTRA = (0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2,
              3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0)
_ZERO_BLOCK = 258              # 单次匹配能覆盖的最大长度


class _BitWriter:
    """按位写出的 LSB-first 位流（DEFLATE 规定）。"""

    __slots__ = ("out", "acc", "nbits")

    def __init__(self):
        self.out = bytearray()
        self.acc = 0
        self.nbits = 0

    def bit(self, value):
        self.acc |= (value & 1) << self.nbits
        self.nbits += 1
        if self.nbits == 8:
            self.out.append(self.acc)
            self.acc = 0
            self.nbits = 0

    def huff(self, code, width):
        for i in range(width - 1, -1, -1):
            self.bit((code >> i) & 1)

    def flush(self):
        if self.nbits:
            self.out.append(self.acc)
            self.acc = 0
            self.nbits = 0


def _emit_match(bw, length):
    """写一个 distance=1、给定长度的匹配（固定 Huffman 编码）。"""
    for idx in range(len(_LEN_BASE) - 1, -1, -1):
        if length >= _LEN_BASE[idx]:
            code = 257 + idx
            extra_bits = _LEN_EXTRA[idx]
            extra_val = length - _LEN_BASE[idx]
            break
    else:                                   # length < 3 不是合法匹配
        raise ValueError("match length %d too short" % length)
    if code <= 279:                         # 7 位：0..23 对应 256..279
        bw.huff(code - 256, 7)
    else:                                   # 8 位：0xC0..0xC9 对应 280..285
        bw.huff(0xC0 + (code - 280), 8)
    for i in range(extra_bits):
        bw.bit((extra_val >> i) & 1)
    bw.huff(0, 5)                           # distance code 1 -> 码字 0 / 5 位


def _zero_pattern13():
    """8 个 length-258 匹配恰好 13 字节（104 位），用于整块复制。"""
    bw = _BitWriter()
    for _ in range(8):
        _emit_match(bw, _ZERO_BLOCK)
    if len(bw.out) != 13 or bw.nbits != 0:
        raise AssertionError("zero block pattern broken")
    return bytes(bw.out)


_ZERO_PATTERN = _zero_pattern13()


def deflate_zeros(n):
    """返回把 n 个零字节压缩后的 raw DEFLATE 流（BFINAL=1，固定 Huffman）。

    字节只取决于 n —— 不用 zlib，跨解释器/平台稳定。
    """
    if n < 0:
        raise ValueError("negative length")
    bw = _BitWriter()
    bw.bit(1)                               # BFINAL
    bw.bit(1)                               # BTYPE=01（固定 Huffman）
    bw.bit(0)
    if n == 0:
        bw.huff(0, 7)                       # 直接 EOB（码字 0 / 7 位）
        bw.flush()
        return bytes(bw.out)
    bw.huff(0x30, 8)                        # 第一个字节写成 literal 0
    remaining = n - 1
    blocks = remaining // _ZERO_BLOCK
    tail = remaining - blocks * _ZERO_BLOCK
    if blocks:
        # 第一个匹配补齐到字节边界（prologue 11 位 + 13 位 = 24 位 = 3 字节）
        _emit_match(bw, _ZERO_BLOCK)
        if len(bw.out) != 3 or bw.nbits != 0:
            raise AssertionError("zero stream prologue misaligned")
        blocks -= 1
        whole, rest = divmod(blocks, 8)
        if whole:
            bw.out += _ZERO_PATTERN * whole
        for _ in range(rest):
            _emit_match(bw, _ZERO_BLOCK)
    if tail >= 3:
        _emit_match(bw, tail)
    else:
        for _ in range(tail):
            bw.huff(0x30, 8)
    bw.huff(0, 7)                           # EOB
    bw.flush()
    return bytes(bw.out)


_CRC_CACHE = {}


def crc32_zeros(n):
    """n 个零字节的 CRC-32（分块，不分配 n 字节内存）。"""
    cached = _CRC_CACHE.get(n)
    if cached is not None:
        return cached
    block = b"\0" * (1 << 20)
    crc = 0
    left = n
    while left > 0:
        take = min(left, len(block))
        crc = binascii.crc32(block[:take], crc)
        left -= take
    crc &= 0xFFFFFFFF
    if len(_CRC_CACHE) < 4096:
        _CRC_CACHE[n] = crc
    return crc


# ------------------------------------------------------------------ 摘要
def protocol_digest(chunks):
    """游戏清单协议摘要 SHA-1（客户端固定算法，非安全用途）。

    仅用于与客户端清单 fileHash/fileHashs 互认，不能换成别的算法。
    """
    h = hashlib.sha1()
    for chunk in chunks:
        h.update(chunk)
    d = h.hexdigest().upper()
    return "-".join(d[i:i + 2] for i in range(0, 40, 2))


def sha1_dashed_file(path):
    """文件本身的协议摘要（清单格式 XX-XX-…）。"""
    with Path(path).open("rb") as f:
        return protocol_digest(iter(lambda: f.read(1 << 20), b""))


class DatMismatch(ValueError):
    """派生包与当前清单不一致，不能发布或下发。"""


def _identity(f, meta):
    st = os.fstat(f.fileno())
    return (tuple(meta), st.st_dev, st.st_ino, st.st_ctime_ns,
            st.st_mtime_ns, st.st_size)


def open_verified(path, meta, verified):
    """在将要发送的句柄上复核。只有同一清单行、同一未变文件才复用验证。"""
    f = open(path, "rb")
    try:
        identity = _identity(f, meta)
        if identity != verified:
            expected_sha, expected_size = meta[-2:]
            if (identity[-1] != expected_size
                    or protocol_digest(iter(lambda: f.read(1 << 20), b"")) != expected_sha
                    or _identity(f, meta) != identity):
                raise DatMismatch("stale size/sha1 or file changed during validation")
            f.seek(0)
        return f, identity
    except BaseException:
        f.close()
        raise


# ------------------------------------------------------------------ 名字
def ensure_plain_name(value):
    """校验音频名只含安全字符、不是路径（防目录穿越）。

    fileName/resname 都来自清单，这里仍做白名单校验：拒绝任何分隔符、
    '..'、控制字符与非 ASCII。
    """
    if not isinstance(value, str) or not value:
        raise ValueError("empty name")
    if not value.isascii():
        raise ValueError("non-ASCII name not supported: %r" % value)
    if any(c in value for c in ("/", "\\", ":", "\0")):
        raise ValueError("name contains path separator: %r" % value)
    if value in (".", "..") or ".." in value:
        raise ValueError("name contains '..': %r" % value)
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in value):
        raise ValueError("name contains control char: %r" % value)
    return value


def ensure_dir(root_dir):
    """返回已存在目录的绝对 Path；不存在即抛错。"""
    root = Path(os.path.realpath(root_dir))
    if not root.is_dir():
        raise ValueError("root dir missing: %s" % root)
    return root


# ------------------------------------------------------------------ zip 写
def _local_header(method, crc, csize, usize, name_b, extra_len=0):
    return struct.pack(
        "<4s5H3L2H", b"PK\x03\x04", VERSION_NEEDED, 0, method,
        DOS_TIME, DOS_DATE, crc, csize, usize, len(name_b), extra_len)


def _central_entry(method, crc, csize, usize, name_b, offset):
    return struct.pack(
        "<4s6H3L5H2L", b"PK\x01\x02",
        VERSION_NEEDED,                      # version made by（create_system=0）
        VERSION_NEEDED, 0, method, DOS_TIME, DOS_DATE, crc, csize, usize,
        len(name_b), 0, 0, 0, 0, EXTERNAL_ATTR, offset)


def _end_of_central(cd_size, cd_offset, count):
    return struct.pack(
        "<4s4H2LH", b"PK\x05\x06", 0, 0, count, count, cd_size, cd_offset, 0)


def generate(bare_dir, bare_name, file_name, size_original, out_dir, out_name,
             *, expected=None):
    """由裸文件生成 <out_dir>/<out_name>（先写 .part 再 os.replace 原子替换）。

    只要 (裸文件字节, fileName, sizeOriginal)，产物字节即确定。
    返回 (dat_size, dat_sha1_dashed)。服务端传 expected 时先比对再发布。
    生成失败会清理 .part。
    """
    ensure_plain_name(bare_name)
    ensure_plain_name(file_name)
    ensure_plain_name(out_name)
    if not out_name.endswith(".dat"):
        raise ValueError("output must end with .dat: %r" % out_name)
    out_root = ensure_dir(out_dir)
    bare_root = ensure_dir(bare_dir)
    bare_file = bare_root / bare_name
    if not bare_file.is_file():
        raise ValueError("bare file missing: %s" % bare_name)
    bare_size = bare_file.stat().st_size
    if bare_size != size_original:
        raise ValueError("bare size %d != sizeOriginal %d (%s)"
                         % (bare_size, size_original, bare_name))

    name_b = file_name.encode("utf-8")
    zero_name_b = file_name.encode("utf-8") + b".bytes"

    # 临时名必须唯一：同一条 .dat 被并发请求时，固定 <name>.part 会让多个
    # 写者争用同一文件，os.replace 抛 PermissionError（Windows 上尤其明显）。
    # 每个生成者用自己的临时文件，最后统一 os.replace 到 target —— 产物
    # 字节由 (裸文件, fileName, sizeOriginal) 唯一确定，谁后替换都一样。
    fd, part_name = tempfile.mkstemp(prefix=out_name + ".", suffix=".part",
                                     dir=str(out_root))
    os.close(fd)
    part = Path(part_name)
    target = out_root / out_name
    try:
        with part.open("w+b") as dst, bare_file.open("rb") as src:
            # ---- entry 1: 真实内容（STORED）
            off1 = dst.tell()
            dst.write(_local_header(ZIP_STORED, 0, bare_size, bare_size,
                                    name_b))
            dst.write(name_b)
            crc = 0
            written = 0
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                crc = binascii.crc32(chunk, crc)
                dst.write(chunk)
                written += len(chunk)
            if written != bare_size:
                raise ValueError("short read on %s: %d != %d"
                                 % (bare_name, written, bare_size))
            crc &= 0xFFFFFFFF
            data_end = dst.tell()
            dst.seek(off1 + LOCAL_CRC_OFFSET)
            dst.write(struct.pack("<L", crc))
            dst.seek(data_end)

            # ---- entry 2: Android 实际读取的 .bytes 也必须是真实音频。
            # 旧配方在这里写全零 DEFLATE；清单和下载校验都能通过，但客户端
            # CRI 读到零数据会完全静音（2026-12-19 实机日志证实）。
            off2 = dst.tell()
            dst.write(_local_header(ZIP_STORED, crc, bare_size,
                                    size_original, zero_name_b))
            dst.write(zero_name_b)
            written = 0
            with bare_file.open("rb") as src2:
                while True:
                    chunk = src2.read(1 << 20)
                    if not chunk:
                        break
                    dst.write(chunk)
                    written += len(chunk)
            if written != bare_size:
                raise ValueError("short read on %s: %d != %d"
                                 % (bare_name, written, bare_size))

            cd_offset = dst.tell()
            # 中央目录条目：头 + 文件名（_central_entry 只写固定 46 字节头）
            dst.write(_central_entry(ZIP_STORED, crc, bare_size, bare_size,
                                     name_b, off1))
            dst.write(name_b)
            dst.write(_central_entry(ZIP_STORED, crc, bare_size, bare_size,
                                     zero_name_b, off2))
            dst.write(zero_name_b)
            cd_size = dst.tell() - cd_offset
            dst.write(_end_of_central(cd_size, cd_offset, 2))
            dat_size = dst.tell()
            dst.flush()
            dst.seek(0)
            dat_sha1 = protocol_digest(iter(lambda: dst.read(1 << 20), b""))
        if expected is not None and (dat_size, dat_sha1) != expected:
            raise DatMismatch("generated size/sha1 != index")
        os.replace(part, target)
        return dat_size, dat_sha1
    except BaseException:
        try:
            part.unlink()
        except OSError:
            pass
        raise
