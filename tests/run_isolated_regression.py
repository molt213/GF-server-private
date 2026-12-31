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


def run(workspace):
    repo = workspace / "repositories/worktrees/integration"
    build, = (workspace / "artifacts/builds").glob("190325-*")
    fixture = workspace / "temp/GF-0055/release/OfficialInitial-sanitized.gfsave.zip"
    if hashlib.sha256(fixture.read_bytes()).hexdigest() != "82187bbf535300d42233e9a57d516b43680edd7349da163c7f85aecaf3508b0f":
        raise ValueError("unexpected initial fixture")
    stage = Path(tempfile.mkdtemp(prefix="regression-", dir=ROOT))
    print(stage.name, flush=True)
    for folder in ["tools", "server", "android-server", "docs/patches"]:
        shutil.copytree(repo / folder, stage / folder, ignore=shutil.ignore_patterns(
            "__pycache__", ".git", "player", "*.gfsave*", "*.log", "saves", "private"))
    for folder in ("docs/patches", "tools", "tests"):
        shutil.copytree(ROOT / folder, stage / folder, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    assets = workspace / "artifacts/resources"
    dest = stage / "server/data"
    shutil.copytree(assets / "stc", dest / "stc", dirs_exist_ok=True)
    shutil.copyfile(assets / "stc_package.zip", dest / "cdn/stc_package.zip")
    for k in ("stc/mall_info.json", "stc/mall_extension.json", "mission_reward_tiers.json"):
        shutil.copyfile(build / "data" / k, dest / k)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("GF_", "PYTHON"))}
    env["GF_OFFICIAL_INITIAL_ZIP"] = str(shutil.copyfile(fixture, stage / fixture.name))
    for k in ("TEMP", "TMP", "TMPDIR", "HOME", "APPDATA", "USERPROFILE", "LOCALAPPDATA"):
        env[k] = str(stage)
    with (ROOT / "logs/regression.log").open("wb") as log:
        subprocess.run([sys.executable, "-B", "-I", "-X", "utf8", "-u", "tools/regression_check.py",
                        "--stc", "-v"], cwd=stage, env=env, stdout=log, stderr=log, check=True)
    print((ROOT / "logs/regression.log").read_text("utf8").splitlines()[-2:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    run(parser.parse_args().workspace.resolve())
