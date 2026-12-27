"""一键重建干净发布版 APK（2026-12-16 固化发布链路）。

流程：
  1. 运行 android-server/tools/make_assets.py 从仓库 server/ 生成干净的
     assets/server.zip 与 assets/server-code.zip（脱敏/排除规则都在
     make_assets.py 内，不会把真实存档、多余私钥、调试产物打进包）；
  2. 在 android-server 下执行 gradle --offline clean assembleDebug；
  3. 复制产物到 .tmp/relfix/app-debug.apk；
  4. 运行 tools/verify_resource_manifest.py 强校验 APK 与源码/清单一致性。

用法：
    python -X utf8 -I tools/build_clean_apk.py
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server"
ANDROID_SERVER = ROOT / "android-server"
MAKE_ASSETS = ANDROID_SERVER / "tools" / "make_assets.py"
VERIFY = ROOT / "tools" / "verify_resource_manifest.py"
APK = (ANDROID_SERVER / "app" / "build" / "outputs" / "apk"
       / "debug" / "app-debug.apk")
APK_COPY = ROOT / ".tmp" / "relfix" / "app-debug.apk"
PY_SRC = ANDROID_SERVER / "app" / "src" / "main" / "python"


def main():
    # Chaquopy 会把 python 源目录整个打进 APK：py_compile / 直接 import 留下的
    # __pycache__/*.pyc 必须先清掉，否则重建出的 APK 会触发载荷清洁检查失败。
    # 工作区工具在源目录里留下的 .mimosa/ 元数据（含工作区绝对路径与会话 id）
    # 同样不能进发布包（2026-12-20 复核）。
    shutil.rmtree(PY_SRC / "__pycache__", ignore_errors=True)
    shutil.rmtree(PY_SRC / ".mimosa", ignore_errors=True)
    # 1) 从仓库 server/ 生成干净 assets。显式指定源目录，避免外部残留 env。
    env = os.environ.copy()
    env["GF_ASSETS_SRC"] = str(SERVER)
    print("+ make_assets.py ->", SERVER, flush=True)
    subprocess.run(
        [sys.executable, "-X", "utf8", "-I", str(MAKE_ASSETS)],
        cwd=str(ROOT), env=env, shell=False, check=True)

    # 2) Gradle 干净构建（clean 避免旧资产/旧 zip 残留）。固定受控路径。
    gradle = r"C:\Users\molt\gradle-8.5\bin\gradle.bat"
    if not os.path.isfile(gradle):
        gradle = r"D:\gradle-8.5\bin\gradle.bat"
    print("+ gradle clean assembleDebug ->", gradle, flush=True)
    subprocess.run(
        [gradle, "--offline", "clean", "assembleDebug", "--console=plain"],
        cwd=str(ANDROID_SERVER), shell=False, check=True)

    if not APK.is_file():
        raise SystemExit("构建产物不存在：%s" % APK)
    APK_COPY.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(APK, APK_COPY)
    digest = hashlib.sha256()
    with APK_COPY.open('rb') as fp:
        for block in iter(lambda: fp.read(1 << 20), b''):
            digest.update(block)
    print("APK: %s (%d B) sha256=%s" % (
        APK_COPY, APK_COPY.stat().st_size, digest.hexdigest()), flush=True)

    # 3) 强校验（含 APK 与 source assets 同源、证书契约、资源别名等）。
    subprocess.run(
        [sys.executable, "-X", "utf8", "-I", str(VERIFY)],
        cwd=str(ROOT), shell=False, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
