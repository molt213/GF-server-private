"""把 server/ 打进 app/src/main/assets/server.zip，
并额外产出一份只含 *.py 的 server-code.zip（老设备代码热升级用）。

只放代码、配置、内容表和证书；8 GB 的 android3060 由 adb 单独推。
排除：历史备份、日志、__pycache__、开发期抓包产物。

代码与数据分离：server.zip 里含 content/player 等玩家数据，重解会覆盖存档；
server-code.zip 只有 server/ 下的 *.py，只用于覆盖设备上已有的服务端代码。
"""
import os
import sys
import zipfile

SRC = os.environ.get("GF_ASSETS_SRC") or r"D:\claude\gf\gfserver\server"
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "..", "app", "src", "main", "assets")
OUT = os.path.join(ASSETS, "server.zip")
CODE_OUT = os.path.join(ASSETS, "server-code.zip")

SKIP_DIRS = {"android3060", "_bak_android", "__pycache__", "logs", ".mimosa", ".zcode",
             "saves"}  # 存档槽目录（r47）：开发机测试槽不随 server.zip 分发
SKIP_SUFFIX = (".bak", ".orig", ".pyc")
SKIP_MARKS = (".bak_", ".pre_", "_bak", ".changes.log")
# 「清理重复资源」的运行时状态。别名表指向的是某台设备上的具体文件名，
# 不该跟着包发给别人（新设备装完自己重新扫一遍就行）。
SKIP_NAMES = {"android_dedup.json", "android_dedup.json.tmp",
              "android_dedup.plan.json", "android_dedup.progress.json"}


def want(rel):
    parts = rel.replace("\\", "/").split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return False
    name = parts[-1]
    if name in SKIP_NAMES:
        return False
    if name.lower() in ("nul", "con", "prn", "aux"):
        return False
    if name.endswith(SKIP_SUFFIX):
        return False
    if any(m in name for m in SKIP_MARKS):
        return False
    # 开发期抓包/临时文件
    if name.startswith("_") and name.endswith((".bin", ".txt")):
        return False
    if name.startswith("resp_") and name.endswith(".txt"):
        return False
    return True


# 代码包除 *.py 外还额外带这几份「必须随包更新」的数据文件。
# 热更清单原本只在 server.zip 首次解压时落地，装完一次就再也不会更新；
# 放进代码包，才能靠 ensureCode 的 sha256 版本判定把新清单送到已装机的设备。
# daily_enabled.json 是 2026-11-27 新增的灰域数据层开关：旧 APK 解压的树里没有它，
# 覆盖安装时若不随 code 包补上，旧设备升级后灰域功能会被禁用。
CODE_EXTRA = {"data/cdn/ResConfigLocal", "data/daily_enabled.json"}


def code_want(rel):
    """server-code.zip 收 *.py 以及 CODE_EXTRA 里的数据文件。

    与 want() 保持一致很重要：代码包是 server.zip 的子集，
    只会覆盖设备上已有的文件，不会凭空引入 logs/ 等新文件。
    """
    rel_norm = rel.replace("\\", "/")
    parts = rel_norm.split("/")
    if "__pycache__" in parts:
        return False
    if not parts[-1].endswith(".py") and rel_norm not in CODE_EXTRA:
        return False
    return want(rel)


def build_zip(accept, out, label):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    n = 0
    raw = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, dirs, files in os.walk(SRC):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                full = os.path.join(root, f)
                if f.lower() in ("nul", "con", "prn", "aux"):
                    continue
                try:
                    rel = os.path.relpath(full, SRC)
                except ValueError:
                    continue
                if not accept(rel):
                    continue
                z.write(full, rel.replace("\\", "/"))
                n += 1
                raw += os.path.getsize(full)
    zipped = os.path.getsize(out)
    print("%s：%d 个文件，原始 %.1f MB -> zip %.1f MB"
          % (label, n, raw / 1048576.0, zipped / 1048576.0))
    print("输出", os.path.abspath(out))
    return n


def main():
    build_zip(want, OUT, "server.zip")
    build_zip(code_want, CODE_OUT, "server-code.zip")
    return 0


if __name__ == "__main__":
    sys.exit(main())
