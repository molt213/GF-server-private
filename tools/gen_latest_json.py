"""生成服务端 App 的更新清单 latest.json（纯标准库，2026-12-18）。

更新器（App 内 self_update.py）固定从 GitHub「最新正式 Release」目录读
latest.json，再按同一目录下载 app-debug.apk。清单只描述本版本：

    {"versionCode":2,"versionName":"0.2.0","sha256":"<64位小写hex>",
     "size":<int>,"apk":"app-debug.apk","notes":"<中文更新说明>"}

versionCode / versionName 来自 APK 的 AndroidManifest.xml，并须与 Gradle 声明一致。
同一个 APK + 同一份 notes 重复生成必须逐字节一致（UTF-8、indent=2、
ensure_ascii=False、末尾一个换行），便于发布时用 sha256 复核。

用法：
    python -X utf8 -I tools/gen_latest_json.py --apk <apk> --out <path>
        [--notes <text> | --notes-file <path>]

宿主侧 verify_self_update.py 直接 import build_manifest() 复用同一套逻辑。
"""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parent.parent
GRADLE = ROOT / "android-server" / "app" / "build.gradle"
APK_NAME = "app-debug.apk"
MAX_NOTES = 2000
CHUNK = 1 << 20

_DEFAULT_NOTES = "GF服务端 {version}：管理台新增「更新」页签，可检查更新、下载并安装；覆盖安装保留存档与已下资源。"


# The release DSL is deliberately literal: one statement per field under
# android/defaultConfig, not a Gradle evaluator. Do not guess at overrides.
_GRADLE_TOKEN = re.compile(
    r'(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)|'
    r'''(?P<string>"""[\s\S]*?"""|\x27\x27\x27[\s\S]*?\x27\x27\x27|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|'''
    r'(?P<code>[a-zA-Z_$][\w$]*|[^\s])')
_VERSION_FIELDS = ('versionCode', 'versionName')


def read_version(gradle_path=None):
    """Read the unique active literal versionCode / versionName declarations."""
    path = Path(gradle_path) if gradle_path else GRADLE
    text = path.read_text(encoding='utf-8')
    tokens = list(_GRADLE_TOKEN.finditer(text))
    last = 0
    uncommented = []
    code = []
    for token in tokens:
        if token.lastgroup == 'comment':
            uncommented.extend((text[last:token.start()], re.sub(r'[^\n]', ' ', token[0])))
            last = token.end()
        else:
            if token.lastgroup == 'code' and token[0] in ('"', "'", '/'):
                raise ValueError('build.gradle 含不支持的字面量或表达式：%s' % path)
            code.append(token)
    uncommented.append(text[last:])
    lines = ''.join(uncommented).split('\n')
    scopes, fields = [], {}
    previous = None
    for token in code:
        value = token[0]
        if value == '{':
            scopes.append(previous)
        elif value == '}':
            if not scopes:
                raise ValueError('build.gradle 花括号不配平：%s' % path)
            scopes.pop()
        elif value in _VERSION_FIELDS:
            if scopes != ['android', 'defaultConfig'] or value in fields:
                raise ValueError('build.gradle 需要唯一的 android/defaultConfig %s 声明：%s'
                                 % (value, path))
            pattern = (r'[1-9][0-9]*' if value == 'versionCode'
                       else r'''(?:"([0-9a-zA-Z._+-]+)"|'([0-9a-zA-Z._+-]+)')''')
            line = lines[text.count('\n', 0, token.start())]
            match = re.fullmatch(r'\s*' + value + r'(?:\s*=\s*|\s+)(' + pattern
                                 + r')\s*;?\s*', line)
            if not match:
                raise ValueError('build.gradle %s 不是独立的字面量声明：%s' % (value, path))
            fields[value] = int(match[1]) if value == 'versionCode' else match[1][1:-1]
        previous = value if token.lastgroup == 'code' else None
    if scopes:
        raise ValueError('build.gradle 花括号不配平：%s' % path)
    if fields.keys() != set(_VERSION_FIELDS):
        raise ValueError('build.gradle 需要唯一的 versionCode / versionName 声明：%s' % path)
    return fields['versionCode'], fields['versionName']


_MANIFEST = 'AndroidManifest.xml'
_MAX_MANIFEST = 1024 * 1024
_ANDROID_NS = 'http://schemas.android.com/apk/res/android'
_NO_STRING = 0xffffffff


def _axml_chunks(data, start, end):
    while start < end:
        if end - start < 8:
            raise ValueError('AndroidManifest.xml 的二进制块未完整')
        kind, header, size = struct.unpack_from('<HHI', data, start)
        if not 8 <= header <= size <= end - start or size % 4:
            raise ValueError('AndroidManifest.xml 的二进制块尺寸无效')
        yield kind, header, start, start + size
        start += size


def _axml_strings(data, start, header, end):
    if header < 28:
        raise ValueError('AndroidManifest.xml 的字符串池头无效')
    count, styles, flags, strings, style_start = struct.unpack_from('<IIIII', data, start + 8)
    limit = start + style_start if style_start else end
    if not start + header + 4 * (count + styles) <= start + strings <= limit <= end:
        raise ValueError('AndroidManifest.xml 的字符串池范围无效')

    def length(pos, unit):
        if pos + unit > limit:
            raise ValueError('AndroidManifest.xml 的字符串长度未完整')
        value = int.from_bytes(data[pos:pos + unit], 'little')
        pos += unit
        flag = 1 << (8 * unit - 1)
        if value & flag:
            if pos + unit > limit:
                raise ValueError('AndroidManifest.xml 的字符串长度未完整')
            value = ((value & (flag - 1)) << (8 * unit)) | int.from_bytes(data[pos:pos + unit], 'little')
            pos += unit
        return value, pos

    def lookup(index):
        if index == _NO_STRING:
            return None
        if index >= count:
            raise ValueError('AndroidManifest.xml 的字符串索引无效')
        pos = start + strings + struct.unpack_from('<I', data, start + header + 4 * index)[0]
        chars, pos = length(pos, 1 if flags & 0x100 else 2)
        if flags & 0x100:
            size, pos = length(pos, 1)
            unit, encoding = 1, 'utf-8'
        else:
            size, unit, encoding = chars * 2, 2, 'utf-16-le'
        if pos + size + unit > limit or any(data[pos + size:pos + size + unit]):
            raise ValueError('AndroidManifest.xml 的字符串未正确结尾')
        return data[pos:pos + size].decode(encoding)

    return lookup


def _axml_version(data):
    if len(data) < 8 or struct.unpack_from('<HHI', data) != (0x0003, 8, len(data)):
        raise ValueError('AndroidManifest.xml 不是 APK 二进制 XML')
    lookup, ids = None, None
    for kind, header, start, end in _axml_chunks(data, 8, len(data)):
        if kind == 0x0001:  # RES_STRING_POOL_TYPE
            if lookup is not None:
                raise ValueError('AndroidManifest.xml 有多个字符串池')
            lookup = _axml_strings(data, start, header, end)
        if kind == 0x0180:  # RES_XML_RESOURCE_MAP_TYPE
            if ids is not None or header != 8:
                raise ValueError('AndroidManifest.xml 的资源 ID 表无效')
            ids = tuple(value for value, in struct.iter_unpack('<I', data[start + header:end]))
        if kind != 0x0102:  # RES_XML_START_ELEMENT_TYPE
            continue
        ext = start + header
        if lookup is None or ids is None or header != 16 or ext + 20 > end:
            raise ValueError('AndroidManifest.xml 根元素结构无效')
        ns, element, offset, stride, count = struct.unpack_from('<IIHHH', data, ext)
        if ns != _NO_STRING or lookup(element) != 'manifest':
            raise ValueError('AndroidManifest.xml 根元素不是 manifest')
        if offset < 20 or stride < 20 or ext + offset + stride * count > end:
            raise ValueError('AndroidManifest.xml 根属性范围无效')
        # Android reads these binary attributes by their framework resource IDs.
        # Reject a mismatch between the IDs and their XML names/namespace.
        ids_by_name = {'versionCode': 0x0101021b, 'versionName': 0x0101021c,
                       'versionCodeMajor': 0x01010576}
        names_by_id = {value: key for key, value in ids_by_name.items()}
        versions = {}
        for at in range(ext + offset, ext + offset + stride * count, stride):
            ns, index, raw, typed_size, reserved, typ, value = struct.unpack_from('<IIIHBBI', data, at)
            resource = ids[index] if index < len(ids) else None
            key = lookup(index) if lookup(ns) == _ANDROID_NS else None
            if (key in ids_by_name and ids_by_name[key] != resource
                    or resource in names_by_id and names_by_id[resource] != key):
                raise ValueError('AndroidManifest.xml 版本属性的资源 ID 与 XML 名称不符')
            if key not in ids_by_name:
                continue
            if key in versions or typed_size != 8 or reserved:
                raise ValueError('AndroidManifest.xml 版本字段重复或类型异常：%s' % key)
            if key == 'versionName' and typ == 0x03:
                name = lookup(value)
                if name and (raw == _NO_STRING or lookup(raw) == name):
                    versions[key] = name
                    continue
            elif key != 'versionName' and typ in (0x10, 0x11) and value <= 0x7fffffff:
                versions[key] = value
                continue
            raise ValueError('AndroidManifest.xml 版本字段类型或值异常：%s' % key)
        if versions.get('versionCodeMajor', 0) != 0:
            raise ValueError('AndroidManifest.xml versionCodeMajor 超出更新协议支持范围')
        if not all(versions.get(key) for key in _VERSION_FIELDS):
            raise ValueError('AndroidManifest.xml 缺少有效的 Android 版本属性')
        return versions['versionCode'], versions['versionName']
    raise ValueError('AndroidManifest.xml 缺少 manifest 根元素')


def read_apk_version(apk):
    """Read Android's typed version fields from the APK, without loading its payload."""
    try:
        with ZipFile(apk) as archive:
            manifests = [info for info in archive.infolist() if info.filename == _MANIFEST]
            if len(manifests) != 1 or not 0 < manifests[0].file_size <= _MAX_MANIFEST:
                raise ValueError('APK 必须包含唯一且大小有效的 AndroidManifest.xml')
            with archive.open(manifests[0]) as manifest:
                data = manifest.read(_MAX_MANIFEST + 1)
            return _axml_version(data)
    except (BadZipFile, UnicodeError) as exc:
        raise ValueError('APK AndroidManifest.xml 无法读取：%s' % exc) from exc


def sha256_file(apk_path):
    digest = hashlib.sha256()
    with Path(apk_path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def default_notes(version_name):
    return _DEFAULT_NOTES.format(version=version_name)


def build_manifest(apk_path, notes=None, gradle_path=None):
    """按 APK 实际字节生成清单 dict（字段顺序固定）。"""
    apk = Path(apk_path)
    if not apk.is_file():
        raise ValueError("APK 不存在：%s" % apk)
    declared = read_version(gradle_path)
    size = apk.stat().st_size
    if size <= 0:
        raise ValueError("APK 大小为 0：%s" % apk)
    version_code, version_name = read_apk_version(apk)
    if (version_code, version_name) != declared:
        raise ValueError('实际 APK %s/%s 与 build.gradle %s/%s 不一致'
                         % (version_code, version_name, *declared))
    text = (notes if notes is not None else "").strip() or default_notes(version_name)
    if len(text) > MAX_NOTES:
        raise ValueError("notes 超过 %d 字：%d" % (MAX_NOTES, len(text)))
    return {
        "versionCode": version_code,
        "versionName": version_name,
        "sha256": sha256_file(apk),
        "size": size,
        "apk": APK_NAME,
        "notes": text,
    }


def dumps_manifest(manifest):
    """清单的标准序列化：UTF-8、indent=2、不转义中文、末尾换行。"""
    return json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"


def write_manifest(manifest, out_path):
    """写文件（用 write_bytes，避免 Windows 文本模式把 \\n 变成 \\r\\n）。"""
    out = Path(out_path)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(dumps_manifest(manifest).encode("utf-8"))
    return out


def read_notes(args):
    if args.notes_file:
        return Path(args.notes_file).read_text(encoding="utf-8")
    return args.notes


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成服务端 App 更新清单 latest.json")
    ap.add_argument("--apk", required=True, help="已构建的 app-debug.apk")
    ap.add_argument("--out", required=True, help="输出 latest.json 路径")
    ap.add_argument("--notes", default=None, help="更新说明（中文）")
    ap.add_argument("--notes-file", default=None, help="从文件读更新说明")
    args = ap.parse_args(argv)

    manifest = build_manifest(args.apk, read_notes(args))
    out = write_manifest(manifest, args.out)
    print("latest.json -> %s" % out)
    print("  versionCode %d  versionName %s" % (
        manifest["versionCode"], manifest["versionName"]))
    print("  size %d  sha256 %s" % (manifest["size"], manifest["sha256"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
