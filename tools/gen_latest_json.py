"""生成服务端 App 的更新清单 latest.json（纯标准库，2026-12-18）。

更新器（App 内 self_update.py）固定从 GitHub「最新正式 Release」目录读
latest.json，再按同一目录下载 app-debug.apk。清单只描述本版本：

    {"versionCode":2,"versionName":"0.2.0","sha256":"<64位小写hex>",
     "size":<int>,"apk":"app-debug.apk","notes":"<中文更新说明>"}

versionCode / versionName 直接从 android-server/app/build.gradle 读，避免手抄。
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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRADLE = ROOT / "android-server" / "app" / "build.gradle"
APK_NAME = "app-debug.apk"
MAX_NOTES = 2000
CHUNK = 1 << 20

_DEFAULT_NOTES = "GF服务端 {version}：管理台新增「更新」页签，可检查更新、下载并安装；覆盖安装保留存档与已下资源。"


def read_version(gradle_path=None):
    """从 build.gradle 读 (versionCode:int, versionName:str)。"""
    path = Path(gradle_path) if gradle_path else GRADLE
    text = path.read_text(encoding="utf-8")
    code_match = re.search(r"\bversionCode\s+(\d+)\b", text)
    name_match = re.search(r'\bversionName\s+"([^"]+)"', text)
    if not code_match:
        raise ValueError("build.gradle 里找不到 versionCode：%s" % path)
    if not name_match:
        raise ValueError("build.gradle 里找不到 versionName：%s" % path)
    version_name = name_match.group(1).strip()
    if not version_name:
        raise ValueError("build.gradle 的 versionName 为空：%s" % path)
    return int(code_match.group(1)), version_name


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
    version_code, version_name = read_version(gradle_path)
    size = apk.stat().st_size
    if size <= 0:
        raise ValueError("APK 大小为 0：%s" % apk)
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
