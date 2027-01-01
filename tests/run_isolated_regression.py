"""Stage just code + public/official fixtures. Never import the live server."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_SHA256 = "82187bbf535300d42233e9a57d516b43680edd7349da163c7f85aecaf3508b0f"


def _input_path(args, attr, env_name, label):
    value = getattr(args, attr)
    if value is None and os.environ.get(env_name):
        value = Path(os.environ[env_name])
    if value is None:
        raise SystemExit("缺少%s：请通过 --%s 或环境变量 %s 提供"
                         % (label, attr.replace("_", "-"), env_name))
    value = value.resolve()
    if not value.exists():
        raise SystemExit("%s不存在：%s" % (label, value))
    return value


def _need_file(path, label):
    if not path.is_file():
        raise SystemExit("缺少%s：%s" % (label, path))


def run(repo, build, fixture, resources):
    if not repo.is_dir():
        raise SystemExit("仓库目录不是有效目录：%s" % repo)
    if not build.is_dir():
        raise SystemExit("构建目录不是有效目录：%s" % build)
    if not resources.is_dir():
        raise SystemExit("资源目录不是有效目录：%s" % resources)
    _need_file(fixture, "脱敏初始存档夹具")
    if hashlib.sha256(fixture.read_bytes()).hexdigest() != FIXTURE_SHA256:
        raise SystemExit("脱敏初始存档夹具摘要不符，拒绝运行：%s" % fixture)
    for folder in ("tools", "server", "android-server", "docs/patches"):
        if not (repo / folder).is_dir():
            raise SystemExit("仓库缺少目录 %s：%s" % (folder, repo))
    for rel in ("stc", "stc_package.zip"):
        if not (resources / rel).exists():
            raise SystemExit("资源目录缺少 %s：%s" % (rel, resources))
    mall_tables = ("stc/mall_info.json", "stc/mall_extension.json", "mission_reward_tiers.json")
    for rel in mall_tables:
        _need_file(build / "data" / rel, "扩展表 %s" % rel)
    tmp_root = ROOT / ".tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="regression-", dir=tmp_root))
    print(stage.name, flush=True)
    for folder in ("tools", "server", "android-server", "docs/patches"):
        shutil.copytree(repo / folder, stage / folder, ignore=shutil.ignore_patterns(
            "__pycache__", ".git", "player", "*.gfsave*", "*.log", "saves", "private"))
    for folder in ("docs/patches", "tools", "tests"):
        shutil.copytree(ROOT / folder, stage / folder, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    dest = stage / "server/data"
    shutil.copytree(resources / "stc", dest / "stc", dirs_exist_ok=True)
    shutil.copyfile(resources / "stc_package.zip", dest / "cdn/stc_package.zip")
    for k in mall_tables:
        shutil.copyfile(build / "data" / k, dest / k)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GF_", "PYTHON"))}
    env["GF_OFFICIAL_INITIAL_ZIP"] = str(shutil.copyfile(fixture, stage / fixture.name))
    for k in ("TEMP", "TMP", "TMPDIR", "HOME", "APPDATA", "USERPROFILE", "LOCALAPPDATA"):
        env[k] = str(stage)
    log_path = tmp_root / "regression.log"
    with log_path.open("wb") as log:
        subprocess.run([sys.executable, "-B", "-I", "-X", "utf8", "-u", "tools/regression_check.py",
                        "--stc", "-v"], cwd=stage, env=env, stdout=log, stderr=log, check=True)
    print(log_path.read_text("utf8").splitlines()[-2:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="在隔离副本中运行回归检查；内部输入目录从参数或环境变量读取，缺失时拒绝运行")
    parser.add_argument("--repo", type=Path, help="已核准的集成仓库根目录")
    parser.add_argument("--build", type=Path, help="已核准的父版构建目录")
    parser.add_argument("--fixture", type=Path, help="脱敏初始存档夹具 zip")
    parser.add_argument("--resources", type=Path,
                        help="标准 STC 资源目录（含 stc/ 与 stc_package.zip）")
    args = parser.parse_args()
    run(_input_path(args, "repo", "GF_REGRESSION_REPO", "仓库目录"),
        _input_path(args, "build", "GF_REGRESSION_BUILD", "构建目录"),
        _input_path(args, "fixture", "GF_REGRESSION_FIXTURE", "夹具文件"),
        _input_path(args, "resources", "GF_REGRESSION_RESOURCES", "资源目录"))
