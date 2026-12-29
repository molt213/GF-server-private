"""v0.2.2 外置增量发布检查：只比较内存中的清单和候选资产元数据。"""

import re


_MAX_INDEX_BYTES = 1 << 20
_EXTRA_PREFIX = "res-android3060-extra-"
_LEGACY_EXTRA = _EXTRA_PREFIX + "190307.tar"
_REQUIRED_OLD = {"res-android3060-part-a" + suffix for suffix in "abcdef"} | {_LEGACY_EXTRA}
_DIGEST = re.compile(r"[0-9a-fA-F]{64}")
_SUM_LINE = re.compile(r"([0-9a-fA-F]{64})[ \t]+\*?([^ \t]+)")
_ASSET_NAME = re.compile(r"[A-Za-z0-9._-]{1,255}")
_DEVICE_STEM = re.compile(r"(?:AUX|CON|NUL|PRN|COM[0-9]|LPT[0-9])", re.ASCII | re.IGNORECASE)
_EXTRA_NAME = re.compile(re.escape(_EXTRA_PREFIX) + r"([0-9]+)\.tar")


class IndexValidationError(ValueError):
    """索引不满足追加式发布约束。"""


def _parse_index(raw: str | bytes, label: str) -> dict[str, str]:
    if not isinstance(raw, (str, bytes)):
        raise IndexValidationError(f"{label}必须是文本或字节")
    if len(raw) > _MAX_INDEX_BYTES:
        raise IndexValidationError(f"{label}超过大小上限")
    if not raw.isascii():
        raise IndexValidationError(f"{label}必须使用 ASCII")
    text = raw.decode("ascii") if isinstance(raw, bytes) else raw
    result = {}
    folded_names = set()
    # 下载器接受两个字段、可选 * 标志和大小写十六进制；发布门禁必须在
    # 下载器把行折叠进字典之前拒绝重复及模棱两可的行。
    for lineno, row in enumerate(text.split("\n"), 1):
        row = row.removesuffix("\r").strip(" \t")
        if not row:
            continue
        match = _SUM_LINE.fullmatch(row)
        if match is None:
            raise IndexValidationError(f"{label}第 {lineno} 行格式无效")
        digest, name = match.groups()
        if (not _ASSET_NAME.fullmatch(name) or name.endswith(".")
                or _DEVICE_STEM.fullmatch(name.partition(".")[0])):
            raise IndexValidationError(f"{label}第 {lineno} 行不是安全的纯文件名")
        folded = name.lower()
        if folded in folded_names:
            raise IndexValidationError(f"{label}第 {lineno} 行的文件名重复")
        folded_names.add(folded)
        result[name] = digest.lower()
    return result


def _number_order(digits: str) -> tuple[int, str]:
    """比较十进制包序，不受前导零影响。"""
    normalized = digits.lstrip("0")
    return len(normalized), normalized


def check_increment_index(
    trusted_old_sums: str | bytes,
    candidate_sums: str | bytes,
    *,
    archive_name: str,
    archive_size: int,
    archive_sha256: str,
) -> str:
    """成功返回唯一新增文件名，否则抛 IndexValidationError。

    调用方负责确认旧索引来源，并独立取得候选归档元数据。SHA256SUMS 不含
    字节数字段，本函数只要求字节数为正整数，并比对索引中的文件名与摘要。
    本函数不访问文件、归档或网络，不验证归档内的资源内容。
    """
    old = _parse_index(trusted_old_sums, "旧清单")
    new = _parse_index(candidate_sums, "新清单")
    if not _REQUIRED_OLD <= old.keys():
        raise IndexValidationError("旧清单缺少既有基础卷或旧增量包")
    for name, digest in old.items():
        if name not in new:
            raise IndexValidationError("新清单缺少旧条目")
        if new[name] != digest:
            raise IndexValidationError("新清单更改了旧条目的摘要")
    added = new.keys() - old.keys()
    if len(added) != 1:
        raise IndexValidationError("新清单只能新增一个外置增量包")
    (name,) = added
    match = _EXTRA_NAME.fullmatch(name)
    if match is None:
        raise IndexValidationError("新增条目不符合外置增量包命名")
    sequence = _number_order(match[1])
    for previous in old:
        if not previous.startswith(_EXTRA_PREFIX):
            continue
        previous_match = _EXTRA_NAME.fullmatch(previous)
        # 双端依文件名升序解包；数字更大但排在旧包前也不能放行。
        if name <= previous or (previous_match and sequence <= _number_order(previous_match[1])):
            raise IndexValidationError("新增外置增量包序必须在所有旧包之后且不得重号")
    if not isinstance(archive_name, str) or archive_name != name:
        raise IndexValidationError("候选归档文件名与新增条目不一致")
    if type(archive_size) is not int or archive_size <= 0:
        raise IndexValidationError("候选归档字节数必须为正整数")
    if (not isinstance(archive_sha256, str) or not _DIGEST.fullmatch(archive_sha256)
            or archive_sha256.lower() != new[name]):
        raise IndexValidationError("候选归档 SHA256 摘要与新增条目不一致")
    return name
