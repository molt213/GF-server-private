"""一键重建干净发布版 APK（2026-12-16 固化发布链路）。

流程：
  1. 检查发布目标与 Python 源目录冲突；发现冲突即退出，保留原件。
  2. 运行 android-server/tools/make_assets.py 从仓库 server/ 生成干净的
     assets/server.zip 与 assets/server-code.zip（脱敏/排除规则都在
     make_assets.py 内，不会把真实存档、多余私钥、调试产物打进包）；
  3. 在 android-server 下执行 gradle --offline clean assembleDebug；
  4. 复制产物到 .tmp/relfix/app-debug.apk；
  5. 运行 tools/verify_resource_manifest.py 强校验 APK 与源码/清单一致性；
     校验通过后才能交付。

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
V022_APK_COPY = ROOT / ".tmp" / "v022-candidate" / "app-debug.apk"
PY_SRC = ANDROID_SERVER / "app" / "src" / "main" / "python"


def _require_unused_apk_path(apk_copy, *, candidate_v022):
    if candidate_v022:
        for parent in (ROOT / ".tmp", apk_copy.parent):
            if os.path.lexists(parent) and (parent.is_symlink()
                    or parent.resolve(strict=True) != parent or not parent.is_dir()):
                raise SystemExit(f"候选发布目录不是未重定向的目录：{parent}")
    if os.path.lexists(apk_copy):
        raise SystemExit(f"发布目标已存在，拒绝覆盖：{apk_copy}")


def main(*, candidate_v022=False):
    apk_copy = V022_APK_COPY if candidate_v022 else APK_COPY
    _require_unused_apk_path(apk_copy, candidate_v022=candidate_v022)
    # Chaquopy 会把 Python 源目录打进 APK；有冲突时保留现场，不在入口中清理。
    for name in (".mimosa", "__pycache__"):
        conflict = PY_SRC / name
        if os.path.lexists(conflict):
            raise SystemExit(f"Python 源目录存在发布冲突，拒绝构建：{conflict}")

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
    if candidate_v022:
        _require_unused_apk_path(apk_copy, candidate_v022=True)
    apk_copy.parent.mkdir(parents=True, exist_ok=True)
    _require_unused_apk_path(apk_copy, candidate_v022=candidate_v022)
    if candidate_v022:
        shutil.copy2(APK, V022_APK_COPY)
    else:
        shutil.copy2(APK, APK_COPY)
    digest = hashlib.sha256()
    with apk_copy.open('rb') as fp:
        for block in iter(lambda: fp.read(1 << 20), b''):
            digest.update(block)
    print("以下 APK 尚待校验；校验通过前不得交付。", flush=True)
    print("APK: %s (%d B) sha256=%s" % (
        apk_copy, apk_copy.stat().st_size, digest.hexdigest()), flush=True)

    # 3) 强校验（含 APK 与 source assets 同源、证书契约、资源别名等）。
    if candidate_v022:
        subprocess.run(
            [sys.executable, "-X", "utf8", "-I", str(VERIFY), "--candidate-v022"],
            cwd=str(ROOT), shell=False, check=True)
    else:
        subprocess.run(
            [sys.executable, "-X", "utf8", "-I", str(VERIFY)],
            cwd=str(ROOT), shell=False, check=True)
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if args not in ([], ["--candidate-v022"]):
        raise SystemExit("usage: build_clean_apk.py [--candidate-v022]")
    sys.exit(main(candidate_v022=args == ["--candidate-v022"]))
