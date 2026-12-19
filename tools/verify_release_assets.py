"""Release 资产门禁（2026-12-19 定案）。

用户要求：从现在起每次正式 Release 都要带上三样东西 ——
  * app-debug.apk        服务端 APK
  * gf_cn_506_local.apk  客户端 APK
  * GFSaveExport.exe     存档导出工具
另附 latest.json（内置更新清单）与 SHA256SUMS.txt（覆盖全部 4 个数据资产）。

本脚本对 GitHub 公共库的最新正式 Release（或 --tag 指定版本）做发布后验收：
  1) Release 必须存在且 prerelease=false；
  2) 资产名集合必须恰好等于 REQUIRED_ALL（缺一样即 FAIL，也不允许夹带未知资产）；
  3) 逐个资产校验大小 > 0，并核对 SHA256SUMS.txt 每一行的 sha256 与 GitHub 记录的 digest 一致；
  4) 回读 latest.json：sha256/size/apk 与 app-debug.apk 一致，
     versionCode/versionName 与 android-server/app/build.gradle 一致；
  5) 回读 SHA256SUMS.txt 自身字节的 sha256 与 GitHub 记录的 digest 一致；
  6) 本地源文件（若存在）与 Release 记录逐字节一致（可用 --no-local 跳过）。

用法：
    python -X utf8 -I tools/verify_release_assets.py [--repo molt213/GF-server]
                                                     [--tag v0.2.0] [--no-local]
退出码 0 = 全部通过。
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GRADLE = ROOT / "android-server" / "app" / "build.gradle"

DEFAULT_REPO = "molt213/GF-server"
REQUIRED_THREE = ("app-debug.apk", "gf_cn_506_local.apk", "GFSaveExport.exe")
REQUIRED_ALL = REQUIRED_THREE + ("latest.json", "SHA256SUMS.txt")
SUMMED_ASSETS = REQUIRED_THREE + ("latest.json",)

LOCAL_SOURCES = {
    "app-debug.apk": [
        ROOT / ".tmp" / "relfix" / "app-debug.apk",
        ROOT / "android-server" / "app" / "build" / "outputs"
        / "apk" / "debug" / "app-debug.apk",
    ],
    "gf_cn_506_local.apk": [ROOT / "repack" / "gf_cn_506_local.apk"],
    "GFSaveExport.exe": [ROOT / "GF存档导出.exe"],
}

_SUM_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")


def _gh_api_json(endpoint):
    proc = subprocess.run(["gh", "api", endpoint], capture_output=True)
    if proc.returncode != 0:
        raise AssertionError("gh api %s 失败：%s" % (
            endpoint, proc.stderr.decode("utf-8", "replace").strip()))
    return json.loads(proc.stdout.decode("utf-8"))


def _gh_api_bytes(repo, asset_id):
    endpoint = "repos/%s/releases/assets/%s" % (repo, asset_id)
    proc = subprocess.run(
        ["gh", "api", "-H", "Accept: application/octet-stream", endpoint],
        capture_output=True)
    if proc.returncode != 0:
        raise AssertionError("下载资产 %s 失败：%s" % (
            asset_id, proc.stderr.decode("utf-8", "replace").strip()))
    return proc.stdout


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _digest_hex(asset):
    digest = asset.get("digest") or ""
    if not digest.startswith("sha256:"):
        raise AssertionError("资产 %s 缺 sha256 digest（GitHub 记录：%r）" % (
            asset.get("name"), digest))
    hex_part = digest[len("sha256:"):]
    if not re.fullmatch(r"[0-9a-f]{64}", hex_part):
        raise AssertionError("资产 %s 的 digest 格式异常：%r" % (
            asset.get("name"), digest))
    return hex_part


def _gradle_version():
    text = GRADLE.read_text(encoding="utf-8")
    code = re.search(r"\bversionCode\s+(\d+)\b", text)
    name = re.search(r'\bversionName\s+"([^"]+)"', text)
    if not code or not name:
        raise AssertionError("build.gradle 读不到 versionCode/versionName")
    return int(code.group(1)), name.group(1)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Release 资产门禁（必须带三件套）")
    ap.add_argument("--repo", default=DEFAULT_REPO, help="GitHub 仓库 slug")
    ap.add_argument("--tag", default=None, help="指定 tag；默认取最新正式 Release")
    ap.add_argument("--no-local", action="store_true", help="跳过本地源文件比对")
    args = ap.parse_args(argv)

    endpoint = ("repos/%s/releases/tags/%s" % (args.repo, args.tag)
                if args.tag else "repos/%s/releases/latest" % args.repo)
    try:
        release = _gh_api_json(endpoint)
    except Exception as exc:  # noqa: BLE001
        print("FAIL 获取 Release | %s" % exc)
        print("---- 结果：0 PASS, 1 FAIL ----")
        return 1

    passed = 0
    failed = 0

    def run(name, fn):
        nonlocal passed, failed
        try:
            detail = fn()
            print("PASS %s%s" % (name, (" | " + detail) if detail else ""))
            passed += 1
        except Exception as exc:  # noqa: BLE001
            print("FAIL %s | %s" % (name, exc))
            failed += 1

    def check_release_meta():
        if release.get("prerelease"):
            raise AssertionError("目标是 prerelease：%s" % release.get("tag_name"))
        if release.get("draft"):
            raise AssertionError("目标是 draft：%s" % release.get("tag_name"))
        if args.tag and release.get("tag_name") != args.tag:
            raise AssertionError("tag 不符：%s != %s" % (
                release.get("tag_name"), args.tag))
        if not release.get("tag_name"):
            raise AssertionError("Release 缺 tag_name")
        return "%s (id=%s)" % (release.get("tag_name"), release.get("id"))

    def check_asset_names():
        names = [a.get("name") for a in release.get("assets", [])]
        missing = [n for n in REQUIRED_ALL if n not in names]
        extra = [n for n in names if n not in REQUIRED_ALL]
        dup = sorted({n for n in names if names.count(n) > 1})
        if missing:
            raise AssertionError("缺资产：%s" % ", ".join(missing))
        if extra:
            raise AssertionError("出现未预期资产：%s" % ", ".join(extra))
        if dup:
            raise AssertionError("资产重名：%s" % ", ".join(dup))
        return "三件套 + latest.json + SHA256SUMS.txt 齐全"

    def check_asset_digests():
        assets = release["assets"]
        for asset in assets:
            if int(asset.get("size") or 0) <= 0:
                raise AssertionError("资产 %s 大小为 0" % asset.get("name"))
            _digest_hex(asset)
        return "%d 个资产均有非零大小与 sha256 digest" % len(assets)

    def check_sums_file():
        assets = {a["name"]: a for a in release["assets"]}
        sums_asset = assets["SHA256SUMS.txt"]
        raw = _gh_api_bytes(args.repo, sums_asset["id"])
        if _sha256(raw) != _digest_hex(sums_asset):
            raise AssertionError("SHA256SUMS.txt 下载内容与 GitHub digest 不一致")
        lines = [ln for ln in raw.decode("utf-8").splitlines() if ln.strip()]
        got = {}
        for ln in lines:
            m = _SUM_LINE.match(ln)
            if not m:
                raise AssertionError("SHA256SUMS.txt 行格式异常：%r" % ln)
            if m.group(2) in got:
                raise AssertionError("SHA256SUMS.txt 重复条目：%s" % m.group(2))
            got[m.group(2)] = m.group(1)
        if set(got) != set(SUMMED_ASSETS):
            raise AssertionError("SHA256SUMS.txt 条目集合不符：%s" % sorted(got))
        for name in SUMMED_ASSETS:
            if got[name] != _digest_hex(assets[name]):
                raise AssertionError("SHA256SUMS.txt 的 %s sha256 与 Release 资产不一致" % name)
        return "%d 行覆盖三件套 + latest.json，与资产 digest 一致" % len(lines)

    def check_latest_json():
        assets = {a["name"]: a for a in release["assets"]}
        raw = _gh_api_bytes(args.repo, assets["latest.json"]["id"])
        if _sha256(raw) != _digest_hex(assets["latest.json"]):
            raise AssertionError("latest.json 下载内容与 GitHub digest 不一致")
        data = json.loads(raw.decode("utf-8"))
        if data.get("apk") != "app-debug.apk":
            raise AssertionError("latest.json apk 字段不是 app-debug.apk")
        if data.get("sha256") != _digest_hex(assets["app-debug.apk"]):
            raise AssertionError("latest.json sha256 与 app-debug.apk 不一致")
        if data.get("size") != assets["app-debug.apk"].get("size"):
            raise AssertionError("latest.json size 与 app-debug.apk 不一致")
        code, name = _gradle_version()
        if data.get("versionCode") != code or data.get("versionName") != name:
            raise AssertionError(
                "latest.json 版本 %s/%s 与 build.gradle %s/%s 不一致" % (
                    data.get("versionCode"), data.get("versionName"), code, name))
        return "%s / versionCode %s ↔ app-debug.apk 一致" % (
            data.get("versionName"), data.get("versionCode"))

    def check_local_sources():
        if args.no_local:
            return "跳过（--no-local）"
        assets = {a["name"]: a for a in release["assets"]}
        checked = []
        for name in REQUIRED_THREE:
            path = next((p for p in LOCAL_SOURCES[name] if p.is_file()), None)
            if path is None:
                raise AssertionError("找不到本地源文件对照：%s" % name)
            size = path.stat().st_size
            if size != assets[name].get("size"):
                raise AssertionError("本地 %s 大小 %d != Release %s" % (
                    name, size, assets[name].get("size")))
            if _sha256_file(path) != _digest_hex(assets[name]):
                raise AssertionError("本地 %s SHA-256 与 Release 资产不一致" % name)
            checked.append("%s (%d B)" % (name, size))
        return "、".join(checked)

    run("Release 为正式版本且 tag 匹配", check_release_meta)
    run("资产集合 = 三件套 + latest.json + SHA256SUMS.txt", check_asset_names)
    run("全部资产非零且有 sha256 digest", check_asset_digests)
    run("SHA256SUMS.txt 覆盖 4 个数据资产", check_sums_file)
    run("latest.json ↔ app-debug.apk / build.gradle", check_latest_json)
    run("本地三件套源文件与 Release 字节一致", check_local_sources)

    print("---- 结果：%d PASS, %d FAIL ----" % (passed, failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
