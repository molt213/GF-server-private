"""把 server/ 打进 app/src/main/assets/server.zip，
并额外产出一份只含 *.py 与 CODE_EXTRA 的 server-code.zip（老设备热升级用）。

只放代码、配置、内容表和最小证书集；8 GB 的 android3060 由 adb 单独推。
排除：历史备份、日志、__pycache__、开发期抓包产物、私密玩家数据与多余证书。

干净发布硬约束（2026-12-16 固化，防止从 live server/ 重建时泄漏真实存档/密钥）：
  * certs 只收 server.crt/server.key（由客户端信任 CA 签发的本地 leaf，SAN 含
    127.0.0.1）；CA 私钥 molt_ca.key 与 molt_ca.pem/leaf2.key/server.orig.key/
    *.csr/*.srl/*.bak 一律不得进公开 APK；
  * 活动玩家目录只收 products.json；两个已审核存档种子按固定摘要嵌入现有 server.zip；
  * data 不随包 friends/battle/claim/daily/friend_state 等运行中的玩家状态；
  * 所有文本（*.py/*.json/...）逐字节脱敏：2184747→1000001、水木艚泥→指挥官，
    l1.json 的 user_info.sign 清零；
  * 根目录/data 根部的 _*.json 调试文件不收。

代码与数据分离：server.zip 仅有嵌套内置种子，不含活动玩家存档；
server-code.zip 只有 server/ 下的 *.py，另加 CODE_EXTRA 白名单（热更清单、
灰域开关、5 个只读目录JSON、8 个受审资源包的 15 个 exact+resname canonical 文件，
以及 certs/server.crt + certs/server.key 两份证书；共 24 项），只用于覆盖设备上已有的
服务端代码/数据。资源包目录 android3060 不进 server.zip，由 CODE_EXTRA 精确放行。
"""
import hashlib
import io
import json
import os
import stat
import sys
import zipfile
from pathlib import Path

SRC = os.environ.get("GF_ASSETS_SRC") or r"D:\claude\gf\gfserver\server"
_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
_ANDROID_SERVER_DIR = os.path.dirname(_TOOLS_DIR)
ASSETS = os.path.join(_ANDROID_SERVER_DIR, "app", "src", "main", "assets")
OUT = os.path.join(ASSETS, "server.zip")
CODE_OUT = os.path.join(ASSETS, "server-code.zip")
# 设备端 Payload.ensureCode 每次启动用它校验/修复 CODE_EXTRA 24 项。
INDEX_NAME = "code-extra-index.json"
ASSETS_ROOT = os.path.realpath(ASSETS)
INDEX_OUT = os.path.join(ASSETS_ROOT, INDEX_NAME)
if os.path.dirname(INDEX_OUT) != ASSETS_ROOT or INDEX_OUT != os.path.join(
        ASSETS_ROOT, INDEX_NAME):
    raise RuntimeError("索引输出路径非法：" + INDEX_OUT)

# android3060 不在此处剪枝：server-code.zip 的 CODE_EXTRA 需要精确收录其中
# 资源包；server.zip 由 want() 显式拒绝 android3060 下任何文件。
PRIVATE_PATH_COMPONENTS = {"backup", "backup_uploads", "saves", "import.tmp", "_bak_android",
                           ".account-slots", ".active-account", ".seed-installing",
                           ".builtin-seeds", ".seed-stage"}
SKIP_DIRS = {"__pycache__", "logs", ".mimosa", ".zcode", ".event-stc"} | PRIVATE_PATH_COMPONENTS
SKIP_SUFFIX = (".bak", ".orig", ".pyc")
SKIP_MARKS = (".bak_", ".pre_", "_bak", ".changes.log")
# 「清理重复资源」的运行时状态。别名表指向的是某台设备上的具体文件名，
# 不该跟着包发给别人（新设备装完自己重新扫一遍就行）。
SKIP_NAMES = {"android_dedup.json", "android_dedup.json.tmp",
              "android_dedup.plan.json", "android_dedup.progress.json"}

# 可随 server.zip 下发的证书白名单（2026-12-16）：
#   launcher.py 使用 certs/server.crt / certs/server.key：由客户端内嵌信任锚
#   （molt_ca.pem）签发的本地 leaf（CN=gfserver-local、CA:FALSE、serverAuth、
#   SAN 含 127.0.0.1），gfserver.make_tls_context 直接加载。
#   CA 私钥 molt_ca.key 绝不进公开 APK；molt_ca.pem 只在客户端/构建机；
#   leaf2.key / server.orig.key / *.csr / *.srl / *.bak 等开发证书一律排除。
CLEAN_CERTS = {
    "certs/server.crt",
    "certs/server.key",
}
# 活动玩家路径不作为构建输入；仅带只读商品表。
CLEAN_PLAYER_FILES = {"content/player/products.json"}
SEED_DIR = ".builtin-seeds"
SEED_ROOT = Path(_ANDROID_SERVER_DIR).parent / ".tmp" / "v022-seeds"
SEEDS = {
    "new.seed.zip": (187659, "6e03a5b95815cb9ae25717762aa579bc9523f830c10bef6e878e3bfb74ce5d11"),
    "legacy.seed.zip": (2052599, "1dbed584dc533842c11670a5f2a4d99ea6757ab17b443e9772ad4496a919f404"),
}
SEED_MEMBERS = {"content/player/l1.json", "content/player/mail.json", "data/friends.json"}
# 玩家/私密状态，绝不随 server.zip 分发（新部署由服务端首次登录自行初始化）。
PRIVATE_DATA_PATHS = {
    "data/friends.json",
    "data/battle_state.json",
    # Local activity settings and previous rebuild outputs are not APK inputs.
    # Bundle only the existing release STC pair, verified by Payload.java.
    "data/events_state.json",
    "data/events_state.json.tmp",
    "data/cdn/stc_package.orig.zip",
    "data/cdn/stc_version.orig.json",
    "data/cdn/stc_package.orig.zip.tmp",
    "data/cdn/stc_version.orig.json.tmp",
    "data/cdn/stc_package.zip.tmp",
    "data/cdn/stc_version.json.tmp",
    "data/career_claim_ledger.json",
    "data/daily_quest_state.json",
    "data/friend_state.json",
    "data/quest_claim_ledger.json",
    "data/outfit_rate.json",
}
# 旧版 clean_bytes 的脱敏兼容接口；不是正式载荷输入。
GENERATED_FILES = {"content/player/mail.json": b"[]"}


def capture_builtin_seeds():
    """The approved producer's byte-pinned output, never a file from SRC."""
    captured = {}
    for name, (size, digest) in SEEDS.items():
        path = SEED_ROOT / name
        try:
            for part in (*reversed(path.parents), path):
                info = part.lstat()
                if (stat.S_ISLNK(info.st_mode)
                        or getattr(info, "st_file_attributes", 0) & 1024):
                    raise ValueError("种子路径不允许链接：" + name)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != size:
                raise ValueError("种子文件类型或大小不符：" + name)
            with path.open("rb") as fh:
                opened = os.fstat(fh.fileno())
                if not os.path.samestat(info, opened) or opened.st_nlink != 1:
                    raise ValueError("种子在读取前被替换：" + name)
                data = fh.read(size + 1)
        except OSError as exc:
            raise OSError("缺少或无法读取发行种子：" + name) from exc
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("种子摘要不符：" + name)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            members = z.infolist()
            if (len(members) != len(SEED_MEMBERS)
                    or {m.filename for m in members} != SEED_MEMBERS
                    or sum(m.file_size for m in members) > 8 * 1024 * 1024
                    or z.testzip() is not None):
                raise ValueError("种子 ZIP 成员或 CRC 不符：" + name)
        captured[SEED_DIR + "/" + name] = data
    return captured

UID_OLD, UID_NEW = "2184747".encode("utf-8"), "1000001".encode("utf-8")
NAME_OLD, NAME_NEW = "水木艚泥".encode("utf-8"), "指挥官".encode("utf-8")
# 文本文件统一脱敏（证书是 PEM 且不进此集合，避免误改）。
TEXT_CLEAN_EXTS = {
    ".py", ".json", ".txt", ".cfg", ".ini", ".md", ".html", ".htm", ".js",
    ".css", ".csv", ".log", ".xml", ".yml", ".yaml", ".lua", ".bat", ".sh",
    ".properties", ".tmpl",
}


def want(rel):
    rel_norm = rel.replace("\\", "/")
    parts = rel_norm.split("/")
    name = parts[-1]
    # Generated seeds, imported saves and runtime backups are never read from SRC.
    lowered = rel_norm.casefold().split("/")
    if (PRIVATE_PATH_COMPONENTS.intersection(lowered)
            or lowered[-1].endswith((".gfsave.zip", ".seed.zip"))):
        return False
    # 8 GB 资源包不随 server.zip 分发：android3060 下任何文件都拒绝。
    # 仅 CODE_EXTRA 里的精确文件名可经 code_want() 进入 server-code.zip。
    if "android3060" in parts:
        return False
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return False
    if name in SKIP_NAMES:
        return False
    if name.lower() in ("nul", "con", "prn", "aux"):
        return False
    if lowered[-1].endswith(SKIP_SUFFIX):
        return False
    if any(m in lowered[-1] for m in SKIP_MARKS):
        return False
    # 开发期抓包/临时文件
    if name.startswith("_") and name.endswith((".bin", ".txt")):
        return False
    if name.startswith("resp_") and name.endswith(".txt"):
        return False
    # 根目录 / data 根目录的 _*.json 调试文件（data/stc/_*.json 是表元数据，保留）。
    if (name.startswith("_") and name.endswith(".json")
            and (len(parts) == 1
                 or (len(parts) == 2 and parts[0] == "data"))):
        return False
    # 证书白名单：只留 launcher/服务端必需的最小集。
    if parts[0] == "certs":
        return rel_norm in CLEAN_CERTS
    # Windows 源目录也必须拒绝大小写变体，避免读取活动存档。
    if [p.casefold() for p in parts[:2]] == ["content", "player"]:
        return rel_norm in CLEAN_PLAYER_FILES
    if rel_norm.casefold() in PRIVATE_DATA_PATHS:
        return False
    return True


# 代码包除 *.py 外还额外带这几份「必须随包更新」的数据文件。
# 热更清单原本只在 server.zip 首次解压时落地，装完一次就再也不会更新；
# 放进代码包，才能靠 ensureCode 的 sha256 版本判定把新清单送到已装机的设备。
# daily_enabled.json 是 2026-11-27 新增的灰域数据层开关：旧 APK 解压的树里没有它，
# 覆盖安装时若不随 code 包补上，旧设备升级后灰域功能会被禁用。
# 2026-12-19 清单 190307 资源更新修复：
#   * 覆盖升级必须在设备端同时更新 exact（hashString+assetBundleName+".ab"）
#     与 resname+".ab" 所有 canonical 名，避免 lookup_android 命中 res-v1 旧字节。
#   * 本版更新 7 个 bundle：particles/shader/textes/textlpatch/avglanguage/
#     resource_spine/character_commander。textlpatch 的 exact 与 resname 同名
#     （b8...asset_textlpatch.ab），不再写 v0.2.0 会清理的 00a0... 旧名。
#   * texttable 本版字节未变，但保留 exact + resname 两项，保证自愈覆盖后仍完整。
#   * 5 份只读目录 JSON 也随 code 包更新，旧设备不重装 APK 也能拿到新目录。
# 2026-12-19 覆盖安装自愈：把 certs/server.crt 与 certs/server.key 纳入 CODE_EXTRA。
# 旧版 Payload.ensureCode 只搬 *.py 与当时的 CODE_EXTRA，覆盖安装后设备上仍是
# 旧 server.crt（或缺失），客户端信任链对不上，表现为「无法获取服务器列表」。
# 证书是 PEM 文本但字节敏感，clean_bytes 对 certs/ 不做脱敏替换（见 _needs_clean）。
CODE_EXTRA = {
    "data/cdn/ResConfigLocal",
    "data/daily_enabled.json",
    "content/banner.json",
    "data/events_catalog.json",
    "data/login_backgrounds.json",
    "data/procurement_banners.json",
    "data/procurement_themes.json",
    "certs/server.crt",
    "certs/server.key",
    # 8 个 bundle 的 canonical 精确名（hashString+assetBundleName+".ab"）
    "data/cdn/android3060/1709853a05f7ba67748d33211dcf3fd3asset_particlesother.ab",
    "data/cdn/android3060/f9cdb7d85d80eb73511a5463fc4a047easset_shader.ab",
    "data/cdn/android3060/20db563a706326505d5ef56d5d3c0005asset_textes.ab",
    "data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab",
    "data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeasset_texttable.ab",
    "data/cdn/android3060/c0040daac9716d977ae787990ca5eec7resource_avglanguage.ab",
    "data/cdn/android3060/b0b3b4781bb5b20607a11ce6b7732d2eresource_spine.ab",
    "data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharacter_commander.ab",
    # 客户端按清单 resname+".ab" 请求的别名（全部为 190307 新字节；textlpatch 与上方同一个文件）
    "data/cdn/android3060/xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
    "data/cdn/android3060/DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab",
    "data/cdn/android3060/n3DwTHXKA1NFuHRR2XRwoTanMewuNYk8DwMNHx8QnQXdjKYrbu3CgZBrCG8auassettextes.ab",
    "data/cdn/android3060/vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage.ab",
    "data/cdn/android3060/G7iqZDXwSgeXBnYLU7pbqZtNoOVx31ka9mAr4vJ1V3K0iGSLviKpPwNyJbVRyassettexttable.ab",
    "data/cdn/android3060/IeCFN684l2BHOO6X7kBvTSpbTIVE79DtzAkfLYf27N8eMQ9IMkoLUjANdZuH7aVresourcespine.ab",
    "data/cdn/android3060/MpM51TlAsb8g242hlZMcm9fbsd9BItX4KLvi2yyL0zaVLarnUm8Mqlv4qJgzDAltcharactercommander.ab",
}


def code_want(rel):
    """server-code.zip 收 *.py 以及 CODE_EXTRA 里的数据文件。

    CODE_EXTRA 是精确白名单：资源包位于 data/cdn/android3060，
    want() 会显式拒绝该目录（server.zip 不得带资源包），这里要单独放行。
    其余路径仍走 want()，保证不会凭空引入 logs/ 等被排除目录下的文件。
    """
    rel_norm = rel.replace("\\", "/")
    parts = rel_norm.split("/")
    if "__pycache__" in parts:
        return False
    if rel_norm in CODE_EXTRA:
        return True
    if parts[-1].endswith(".py"):
        return want(rel)
    return False


def _clean_obj(v):
    if isinstance(v, str):
        return v.replace("2184747", "1000001").replace("水木艚泥", "指挥官")
    if isinstance(v, int) and not isinstance(v, bool) and v == 2184747:
        return 1000001
    if isinstance(v, float) and v == 2184747:
        return 1000001
    if isinstance(v, list):
        return [_clean_obj(x) for x in v]
    if isinstance(v, dict):
        return {_clean_obj(k): _clean_obj(val) for k, val in v.items()
                if k not in {"_gf_first_recharge", "_bp_wallet_revision", "_gf_theater", "theater_vote",
                             "_monthlycard2_pending_days", "_monthlycard2_base_pending",
                             "_monthlycard_held_days"}}
    return v


def clean_text(data):
    return data.replace(UID_OLD, UID_NEW).replace(NAME_OLD, NAME_NEW)


def clean_l1(data):
    obj = json.loads(data.decode("utf-8"))
    obj = _clean_obj(obj)
    ui = obj.get("user_info")
    if not isinstance(ui, dict):
        ui = obj["user_info"] = {}
    ui["sign"] = ""
    out = json.dumps(obj, ensure_ascii=False,
                     separators=(",", ":")).encode("utf-8")
    # 最后再按字节兜底：整数型 user_id 或转义字符串也不得残留旧 uid/名字。
    return clean_text(out)


def _needs_clean(rel_norm):
    if rel_norm == "content/player/l1.json" or rel_norm in GENERATED_FILES:
        return True
    if rel_norm.startswith("certs/"):
        return False
    return os.path.splitext(rel_norm)[1].lower() in TEXT_CLEAN_EXTS


def clean_bytes(rel, data):
    """对即将写入 zip 的条目执行脱敏/模板替换（幂等，可供验收脚本复用）。"""
    rel_norm = rel.replace("\\", "/")
    if rel_norm in GENERATED_FILES:
        return GENERATED_FILES[rel_norm]
    if rel_norm == "content/player/l1.json":
        return clean_l1(data)
    if rel_norm.startswith("certs/"):
        return data
    if os.path.splitext(rel_norm)[1].lower() in TEXT_CLEAN_EXTS:
        return clean_text(data)
    return data


def build_zip(accept, out, label, generated=None, *, captured=None):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    n = 0
    raw = 0
    written = set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, dirs, files in os.walk(SRC):
            # android3060 不在 SKIP_DIRS 里，必须走进它才能让 code_want()
            # 拿到精确/别名资源包；want() 会在 accept 层拒绝其余所有文件。
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS
                       and d.casefold() not in PRIVATE_PATH_COMPONENTS]
            for f in files:
                full = os.path.join(root, f)
                if f.lower() in ("nul", "con", "prn", "aux"):
                    continue
                try:
                    rel = os.path.relpath(full, SRC)
                except ValueError:
                    continue
                rel_norm = rel.replace("\\", "/")
                if not accept(rel):
                    continue
                if captured and rel_norm in captured:
                    continue
                if _needs_clean(rel_norm):
                    with open(full, "rb") as fh:
                        data = clean_bytes(rel_norm, fh.read())
                    z.writestr(rel_norm, data)
                    raw += len(data)
                else:
                    # 少数源文件 mtime 早于 1980（如 data/cdn/ResConfigLocal 被
                    # 归档/同步工具置成 1970），zipfile.write 会因
                    # 「ZIP does not support timestamps before 1980」直接失败。
                    # 内容不变，仅改成 1980-01-01 这个 zip 可表示的时间戳写入。
                    try:
                        z.write(full, rel_norm)
                    except ValueError:
                        with open(full, "rb") as fh:
                            raw_bytes = fh.read()
                        info = zipfile.ZipInfo(rel_norm, date_time=(1980, 1, 1, 0, 0, 0))
                        info.compress_type = zipfile.ZIP_DEFLATED
                        z.writestr(info, raw_bytes)
                    raw += os.path.getsize(full)
                n += 1
                written.add(rel_norm)
        for rel_norm, data in (captured or {}).items():
            if accept(rel_norm):
                z.writestr(rel_norm, data)
                raw += len(data)
                n += 1
                written.add(rel_norm)
        for rel_norm, data in (generated or {}).items():
            if rel_norm in written:
                continue
            z.writestr(rel_norm, data)
            n += 1
            raw += len(data)
            written.add(rel_norm)
    zipped = os.path.getsize(out)
    print("%s：%d 个文件，原始 %.1f MB -> zip %.1f MB"
          % (label, n, raw / 1048576.0, zipped / 1048576.0))
    print("输出", os.path.abspath(out))
    return n


def build_code_extra_index():
    """从已写好的 server-code.zip 回读 CODE_EXTRA 实际字节，生成校验索引。

    索引必须覆盖全部 24 项；缺任何一项直接抛异常，让 make_assets 非 0 退出。
    输出格式固定 {"entries":{"<相对路径>":{"size":整数,"sha256":"64位小写hex"},...}}，
    键按字典序、UTF-8、LF 结尾；重复运行幂等重写同一份字节。
    """
    entries = {}
    missing = []
    with zipfile.ZipFile(CODE_OUT, "r") as z:
        infos = {info.filename: info for info in z.infolist()}
        for rel in sorted(CODE_EXTRA):
            info = infos.get(rel)
            if info is None:
                missing.append(rel)
                continue
            h = hashlib.sha256()
            size = 0
            with z.open(info) as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
                    size += len(chunk)
            entries[rel] = {"size": size, "sha256": h.hexdigest()}
    if missing:
        raise RuntimeError(
            "server-code.zip 缺少 CODE_EXTRA 条目，拒绝生成索引：%s"
            % ", ".join(missing))
    if len(entries) != len(CODE_EXTRA):
        raise RuntimeError(
            "code-extra-index.json 条目数异常：期望 %d，实际 %d"
            % (len(CODE_EXTRA), len(entries)))
    # 外层键按字典序插入；内层保持 size、sha256 的固定顺序。
    ordered = {rel: entries[rel] for rel in sorted(entries)}
    text = json.dumps({"entries": ordered}, ensure_ascii=False,
                      separators=(",", ":")) + "\n"
    data = text.encode("utf-8")
    root = Path(ASSETS).resolve()
    target = (root / INDEX_NAME).resolve()
    if target.parent != root or target.name != INDEX_NAME:
        raise RuntimeError("索引输出路径越界：" + str(target))
    target.write_bytes(data)
    print("code-extra-index.json：%d 项，%d B" % (len(entries), len(data)))
    print("输出", str(target))


def capture_active_lua_pair():
    # Read the two small files once, before opening any output. Both ZIPs must
    # consume these exact bytes, even if a new transaction begins mid-build.
    tools = Path(_ANDROID_SERVER_DIR).parent / 'tools'
    sys.path.insert(0, str(tools))
    old_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        import patch_active_lua as patch
    finally:
        sys.dont_write_bytecode = old_bytecode
        sys.path.remove(str(tools))
    cdn = Path(SRC) / 'data' / 'cdn'
    bundle = cdn / 'android3060' / patch.ACTIVE_BUNDLE.name
    manifest = cdn / 'ResConfigLocal'
    pair = patch.read_candidate_pair(bundle, manifest, cdn / '_bak_android')
    return {path.relative_to(SRC).as_posix(): data
            for path, data in zip((bundle, manifest), pair)}


def main():
    captured = capture_active_lua_pair()
    seeds = capture_builtin_seeds()
    build_zip(want, OUT, "server.zip", generated=seeds, captured=captured)
    build_zip(code_want, CODE_OUT, "server-code.zip", captured=captured)
    build_code_extra_index()
    return 0


if __name__ == "__main__":
    sys.exit(main())
