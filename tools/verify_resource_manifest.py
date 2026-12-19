"""资源清单 / 资源包 / 干净 APK 产物一致性验收（2026-12-17 修订）。

用法：
    python -X utf8 -I tools/verify_resource_manifest.py

退出码 0 = 全部 PASS；非 0 = 存在 FAIL。每项检查打印一行 PASS/FAIL。
覆盖：
  * 清单 190307：回环 resUrl / 空 resHttpsUrl / 条目数 / 8 个受审资源包字段与 resname；
  * 986 条音频 bytes 行（fileInABC=0、fileHash/fileHashs[0]/sizeCompress/
    sizeOriginal 与确定性 .dat + 裸音频文件严格自洽），audio_index 一致；
  * 5 个精确资源包 + 4 个客户端 resname 别名文件（本地与 APK 内 sha256/size）；
  * make_assets / Payload.java CODE_EXTRA 精确一致（22 项）与过滤/脱敏规则；
  * 干净 APK：certs 白名单 + launcher GF_CERT/GF_KEY 契约、mail.json 模板、
    全条目敏感串扫描、source assets 与 APK 内嵌资产同源、server-code 代码新鲜度。
"""
import binascii
import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import ssl
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
SERVER = ROOT / "server"
CDN_DIR = SERVER / "data" / "cdn"
ANDROID3060 = CDN_DIR / "android3060"
MANIFEST = CDN_DIR / "ResConfigLocal"
AUDIO_DAT = SERVER / "audio_dat.py"
AUDIO_INDEX = SERVER / "audio_index.py"
AUDIO_SEED_ROWS = TOOLS / "audio_seed_rows.json"
GFSERVER = SERVER / "gfserver.py"
MAKE_ASSETS = ROOT / "android-server" / "tools" / "make_assets.py"
PAYLOAD_JAVA = (ROOT / "android-server" / "app" / "src" / "main" / "java"
                / "com" / "gfserver" / "phone" / "Payload.java")
LAUNCHER_PY = (ROOT / "android-server" / "app" / "src" / "main" / "python"
               / "launcher.py")
ASSETS_DIR = ROOT / "android-server" / "app" / "src" / "main" / "assets"
APK = (ROOT / "android-server" / "app" / "build" / "outputs" / "apk"
       / "debug" / "app-debug.apk")
APK_COPY = ROOT / ".tmp" / "relfix" / "app-debug.apk"
ADMIN_ACTIVITY_JAVA = (ROOT / "android-server" / "app" / "src" / "main" / "java"
                       / "com" / "gfserver" / "phone" / "AdminActivity.java")
SERVER_SERVICE_JAVA = (ROOT / "android-server" / "app" / "src" / "main" / "java"
                       / "com" / "gfserver" / "phone" / "ServerService.java")
JAVA_DIR = (ROOT / "android-server" / "app" / "src" / "main" / "java"
            / "com" / "gfserver" / "phone")
PY_DIR = ROOT / "android-server" / "app" / "src" / "main" / "python"
ANDROID_MANIFEST = ROOT / "android-server" / "app" / "src" / "main" / "AndroidManifest.xml"
BUILD_GRADLE = ROOT / "android-server" / "app" / "build.gradle"
INDEX_JSON = ASSETS_DIR / "code-extra-index.json"
BUILD_CLEAN_APK = ROOT / "tools" / "build_clean_apk.py"
LEGACY_TEXTLPATCH_NAME = "00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import trim_manifest as TM  # noqa: E402

EXPECTED_VISON = "190307"
EXPECTED_URL = "http://127.0.0.1:8080/moltxxxxxx/android3060/"
EXPECTED_HTTPS_URL = ""
EXPECTED_BASE_LEN = 3175
EXPECTED_ADD_LEN = 3146
EXPECTED_AUDIO_ROWS = 986

EXPECTED_ENTRIES = {
    "asset_particlesother": {
        "hashString": "1709853a05f7ba67748d33211dcf3fd3",
        "fileHash": "71-88-41-9E-BD-B0-32-89-DC-B0-B6-DC-30-84-01-10-83-FC-49-7D",
        "sizeCompress": 90325103,
        "resname": "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother",
    },
    "asset_shader": {
        "hashString": "f9cdb7d85d80eb73511a5463fc4a047e",
        "fileHash": "C4-4D-F5-F6-FE-F2-DA-C6-37-D1-6F-D8-30-03-50-6D-74-3D-EE-05",
        "sizeCompress": 268074,
        "resname": "DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader",
    },
    "asset_textes": {
        "hashString": "20db563a706326505d5ef56d5d3c0005",
        "fileHash": "6C-D2-E9-B8-A0-8C-31-09-31-78-56-BC-7F-AD-F6-E7-1A-7F-78-5D",
        "sizeCompress": 1436303,
        "resname": "n3DwTHXKA1NFuHRR2XRwoTanMewuNYk8DwMNHx8QnQXdjKYrbu3CgZBrCG8auassettextes",
    },
    "resource_avglanguage": {
        "hashString": "c0040daac9716d977ae787990ca5eec7",
        "fileHash": "1B-BA-6A-52-4B-CD-6B-52-79-A6-13-41-B3-5D-F4-B4-77-3D-F9-16",
        "sizeCompress": 904736,
        "resname": "vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage",
    },
    "asset_textlpatch": {
        "hashString": "b8cda06cd1530368cc826d447442e1f7cd67f4f6",
        "fileHash": "76-83-2C-8F-B2-0D-7D-F0-80-25-CF-09-98-F9-21-D0-D3-4C-B2-08",
        "sizeCompress": 1241206,
        "resname": "b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch",
    },
    "asset_texttable": {
        "hashString": "7e2f43c11be5882912e64c4708df74ae",
        "fileHash": "6D-2E-88-8C-0B-22-11-2E-E1-85-53-62-D3-22-2C-E1-EF-E9-B1-5B",
        "sizeCompress": 3020437,
        "resname": "G7iqZDXwSgeXBnYLU7pbqZtNoOVx31ka9mAr4vJ1V3K0iGSLviKpPwNyJbVRyassettexttable",
    },
    "resource_spine": {
        "hashString": "b0b3b4781bb5b20607a11ce6b7732d2e",
        "fileHash": "97-B9-66-B7-35-1B-13-E9-53-98-2B-CB-53-90-24-58-BF-1D-2F-49",
        "sizeCompress": 951668,
        "resname": "IeCFN684l2BHOO6X7kBvTSpbTIVE79DtzAkfLYf27N8eMQ9IMkoLUjANdZuH7aVresourcespine",
    },
    "character_commander": {
        "hashString": "f573ca5d002ab86cc7907d991d4f3a8c",
        "fileHash": "7B-4D-8E-52-88-47-B9-D9-E5-DA-D7-C9-1E-B4-F8-D7-32-A2-AD-13",
        "sizeCompress": 5933310,
        "resname": "MpM51TlAsb8g242hlZMcm9fbsd9BItX4KLvi2yyL0zaVLarnUm8Mqlv4qJgzDAltcharactercommander",
    },
}
EXACT_FILES = {
    name: meta["hashString"] + name + ".ab"
    for name, meta in EXPECTED_ENTRIES.items()
}
RESNAME_FILES = {
    name: meta["resname"] + ".ab"
    for name, meta in EXPECTED_ENTRIES.items()
}
EXACT_RELS = {
    name: "data/cdn/android3060/" + fn for name, fn in EXACT_FILES.items()
}
RESNAME_RELS = {
    name: "data/cdn/android3060/" + fn for name, fn in RESNAME_FILES.items()
}
# 精确名遵循 hashString + assetBundleName + ".ab"（含 asset_/resource_ 下划线）；
# resname 是客户端请求名（通常无下划线）。textlpatch 两者同名。
# 8 个受审 bundle 共 15 个唯一 AB 文件；texttable 未改但仍须两处都为基线字节。
BUNDLE_RELS = {
    name: sorted(set([EXACT_RELS[name], RESNAME_RELS[name]]))
    for name in EXPECTED_ENTRIES
}
ALIAS_RELS = sorted(
    {rel for rels in BUNDLE_RELS.values() for rel in rels}
    - set(EXACT_RELS.values()))
CODE_EXTRA_EXPECTED = (
    {"data/cdn/ResConfigLocal", "data/daily_enabled.json"}
    | {
        "content/banner.json",
        "data/events_catalog.json",
        "data/login_backgrounds.json",
        "data/procurement_banners.json",
        "data/procurement_themes.json",
    }
    | set(EXACT_RELS.values()) | set(ALIAS_RELS)
)

OFFICIAL_DOMAIN = b"gf-cn.cdn.sunborngame.com"
BANNED_STRINGS = ["2184747", "水木艚泥"]
BANNED_BYTES = [s.encode("utf-8") for s in BANNED_STRINGS]

# 2026-12-16：server.zip 只允许随包下发由客户端信任 CA（molt_ca.pem）签发的
# 本地 leaf（certs/server.crt / certs/server.key，CA:FALSE + SAN 127.0.0.1）。
# CA 私钥 certs/molt_ca.key（及 molt_ca.pem / leaf2.key / server.orig.key /
# *.csr / *.srl / *.bak）绝不得进入公开 APK。
CLEAN_CERTS = {
    "certs/server.crt",
    "certs/server.key",
}
CLEAN_PLAYER_FILES = {
    "content/player/l1.json",
    "content/player/products.json",
    "content/player/mail.json",
}
BANNED_SERVER_ZIP_PATHS = {
    "data/friends.json",
    "data/battle_state.json",
    "data/career_claim_ledger.json",
    "data/daily_quest_state.json",
    "data/friend_state.json",
    "data/quest_claim_ledger.json",
    "data/outfit_rate.json",
    "content/player/l1.json.bak",
    "content/player/_l1_test.json",
    "content/player/l1.changes.log",
    "certs/molt_ca.key",
    "certs/molt_ca.pem",
    "certs/leaf2.key",
    "certs/server.orig.key",
}
# 隐私排除路径，make_assets.want() 必须拒绝。
PRIVATE_SOURCE_PATHS = sorted(BANNED_SERVER_ZIP_PATHS | {
    "data/friends.json.bak_teamguns",
    "content/player/mail.json.bak",
    "_rv_mu_before.json",
    "certs/gf_ca.pem",
    "certs/leaf2.key",
    "certs/server.orig.key",
    "certs/server.crt.pre_finalfix.bak",
})
# clean 构建按方案排除 logs/（make_assets SKIP_DIRS 也含 logs），
# 这两个历史调试脚本不应出现在发布 zip 中；仅白名单这两条，其余不一致一律 FAIL。
PY_WHITELIST_ABSENT = {
    "logs/_rv_b11_dump.py": "make_assets SKIP_DIRS 含 logs；clean 构建按方案排除 logs/",
    "logs/_rv_b11_peek.py": "make_assets SKIP_DIRS 含 logs；clean 构建按方案排除 logs/",
}

_MANIFEST_CACHE = None
_ASSET_CACHE = {}
_MAKE_ASSETS_MOD = None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha1_dashed(path):
    return TM.sha1_dashed(str(path))


def load_manifest():
    global _MANIFEST_CACHE
    if _MANIFEST_CACHE is not None:
        return _MANIFEST_CACHE
    import UnityPy
    env = UnityPy.load(str(MANIFEST))
    picked = [o for o in env.objects
              if o.type.name == "MonoBehaviour" and o.byte_size > 1_000_000]
    if len(picked) != 1:
        raise AssertionError(
            "ResConfigLocal 中未唯一定位到 ResData MonoBehaviour（大对象 %d 个）"
            % len(picked))
    raw = picked[0].get_raw_data()
    head, sc, lists, enc, tail_off = TM.parse(raw)
    _MANIFEST_CACHE = (raw, sc, lists)
    return _MANIFEST_CACHE


def load_make_assets():
    global _MAKE_ASSETS_MOD
    if _MAKE_ASSETS_MOD is None:
        spec = importlib.util.spec_from_file_location(
            "gf_make_assets_verify", str(MAKE_ASSETS))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MAKE_ASSETS_MOD = mod
    return _MAKE_ASSETS_MOD


def apk_asset(name):
    if not APK.is_file():
        raise AssertionError(
            "APK 不存在，请先构建：python -X utf8 -I tools/build_clean_apk.py"
            "（期望 %s）" % APK)
    if name not in _ASSET_CACHE:
        with zipfile.ZipFile(APK) as z:
            names = z.namelist()
            if name not in names:
                raise AssertionError("APK 内缺少 %s: %s" % (name, APK))
            _ASSET_CACHE[name] = z.read(name)
    return _ASSET_CACHE[name]


def zip_sha256(zf, name):
    h = hashlib.sha256()
    with zf.open(name) as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _open_asset_zip(asset_name):
    return zipfile.ZipFile(io.BytesIO(apk_asset(asset_name)))


def _source_asset(asset_name):
    path = ASSETS_DIR / asset_name
    if not path.is_file():
        raise AssertionError("source assets 不存在：%s" % path)
    return path.read_bytes()


def _find_zip_entry_banned(zf, needles=BANNED_BYTES):
    """流式扫描 zip 内所有条目（全部字节，不按扩展名过滤）。"""
    overlap = max(len(n) for n in needles) - 1
    for name in zf.namelist():
        tail = b""
        with zf.open(name) as f:
            while True:
                chunk = f.read(1 << 20)
                if not chunk:
                    break
                buf = tail + chunk
                for s, needle in zip(BANNED_STRINGS, needles):
                    if needle in buf:
                        return (name, s)
                tail = buf[-overlap:] if overlap else b""
    return None


def check_manifest_vison():
    _, sc, _ = load_manifest()
    if sc["resVison"] != EXPECTED_VISON:
        raise AssertionError("resVison 期望 %r，实际 %r"
                             % (EXPECTED_VISON, sc["resVison"]))
    return "resVison=%s" % sc["resVison"]


def check_manifest_url():
    _, sc, _ = load_manifest()
    if sc["resUrl"] != EXPECTED_URL:
        raise AssertionError("resUrl 期望 %r，实际 %r"
                             % (EXPECTED_URL, sc["resUrl"]))
    return "resUrl=%s" % sc["resUrl"]


def check_manifest_https_url():
    _, sc, _ = load_manifest()
    if sc["resHttpsUrl"] != EXPECTED_HTTPS_URL:
        raise AssertionError("resHttpsUrl 期望 %r，实际 %r"
                             % (EXPECTED_HTTPS_URL, sc["resHttpsUrl"]))
    return "resHttpsUrl=''"


def check_manifest_lists_len():
    _, _, lists = load_manifest()
    b, a = len(lists["Base"]), len(lists["Add"])
    if (b, a) != (EXPECTED_BASE_LEN, EXPECTED_ADD_LEN):
        raise AssertionError("Base/Add len 期望 %d/%d，实际 %d/%d"
                             % (EXPECTED_BASE_LEN, EXPECTED_ADD_LEN, b, a))
    return "Base=%d Add=%d" % (b, a)


def check_manifest_entry(name):
    def run():
        _, _, lists = load_manifest()
        hits = [(lst, it) for lst in ("Base", "Add") for it in lists[lst]
                if it["assetBundleName"] == name]
        if len(hits) != 1:
            raise AssertionError("清单中 %s 条目数期望 1，实际 %d"
                                 % (name, len(hits)))
        lst, it = hits[0]
        exp = EXPECTED_ENTRIES[name]
        for key in ("hashString", "fileHash", "sizeCompress", "resname"):
            if it[key] != exp[key]:
                raise AssertionError("%s.%s 期望 %r，实际 %r"
                                     % (name, key, exp[key], it[key]))
        return "%s[%s] hashString/fileHash/sizeCompress/resname 一致" % (name, lst)
    return run


def check_manifest_no_official_domain():
    raw, sc, _ = load_manifest()
    if OFFICIAL_DOMAIN in raw:
        raise AssertionError("清单仍出现官方域名 gf-cn.cdn.sunborngame.com")
    for key in ("resUrl", "resHttpsUrl"):
        if OFFICIAL_DOMAIN.decode() in str(sc.get(key, "")):
            raise AssertionError("%s 仍指向官方域名：%r" % (key, sc[key]))
    return "无官方域名"


# ---------------------------------------------------------------- 音频 .dat
_AUDIO_DAT_MOD = None
_AUDIO_INDEX_ROWS = None


def load_audio_dat_module():
    global _AUDIO_DAT_MOD
    if _AUDIO_DAT_MOD is None:
        spec = importlib.util.spec_from_file_location("gf_audio_dat_verify",
                                                      str(AUDIO_DAT))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _AUDIO_DAT_MOD = mod
    return _AUDIO_DAT_MOD


def load_audio_index_rows():
    """按路径导入 server/audio_index.py 读 AUDIO_ROWS。"""
    global _AUDIO_INDEX_ROWS
    if _AUDIO_INDEX_ROWS is None:
        if not AUDIO_INDEX.is_file():
            raise AssertionError("缺少 %s（请运行 regen_audio_dat.py --all）"
                                 % AUDIO_INDEX)
        spec = importlib.util.spec_from_file_location("gf_audio_index_verify",
                                                      str(AUDIO_INDEX))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rows = getattr(mod, "AUDIO_ROWS", None)
        if not isinstance(rows, dict):
            raise AssertionError("audio_index.py 未导出 dict AUDIO_ROWS")
        _AUDIO_INDEX_ROWS = rows
    return _AUDIO_INDEX_ROWS


def _file_protocol_digest(path):
    """文件自身的清单协议摘要（复用 audio_dat，SHA-1 为客户端口径）。"""
    return load_audio_dat_module().sha1_dashed_file(str(path))


def _stream_protocol_digest(fp):
    """已打开文件的协议摘要（复用 audio_dat.protocol_digest）。"""
    mod = load_audio_dat_module()
    return mod.protocol_digest(iter(lambda: fp.read(1 << 20), b""))


def _audio_rows():
    _, _, lists = load_manifest()
    rows = lists["bytes"]
    if len(rows) != EXPECTED_AUDIO_ROWS:
        raise AssertionError("bytes 行数 %d != %d"
                             % (len(rows), EXPECTED_AUDIO_ROWS))
    return rows


def check_manifest_audio_rows_shape():
    rows = _audio_rows()
    bad_flag = [r["fileName"] for r in rows if r["fileInABC"] != 0]
    if bad_flag:
        raise AssertionError("存在 fileInABC!=0 的音频行：%s" % bad_flag[:5])
    seen_fn, seen_res = set(), set()
    problems = []
    for r in rows:
        if r["fileName"] in seen_fn:
            problems.append("duplicate fileName %s" % r["fileName"])
        if r["resname"] in seen_res:
            problems.append("duplicate resname %s" % r["resname"])
        seen_fn.add(r["fileName"])
        seen_res.add(r["resname"])
        if not r.get("fileHashs"):
            problems.append("%s: fileHashs 为空" % r["fileName"])
        if not r["fileHash"] or not r["sizeOriginal"]:
            problems.append("%s: fileHash/sizeOriginal 缺失" % r["fileName"])
    if problems:
        raise AssertionError("；".join(problems[:8]))
    exts = {}
    for r in rows:
        ext = r["fileName"].rsplit(".", 1)[-1].lower()
        exts[ext] = exts.get(ext, 0) + 1
    return "986 行 fileInABC=0、fileName/resname 无重复（扩展名 %s）" % exts


def _check_one_audio_row(r, problems):
    fn = r["fileName"]
    resname = r["resname"]
    dat = ANDROID3060 / (resname + ".dat")
    bare = ANDROID3060 / resname
    if not dat.is_file():
        problems.append("%s: .dat 缺失" % fn)
        return
    if dat.stat().st_size != r["sizeCompress"]:
        problems.append("%s: .dat size %d != sizeCompress %d"
                        % (fn, dat.stat().st_size, r["sizeCompress"]))
    if not r["fileHashs"]:
        problems.append("%s: fileHashs 为空" % fn)
    else:
        got = _file_protocol_digest(dat)
        if got != r["fileHashs"][0]:
            problems.append("%s: .dat sha1 %s != fileHashs[0] %s"
                            % (fn, got, r["fileHashs"][0]))
    try:
        with zipfile.ZipFile(dat) as z:
            if z.namelist() != [fn, fn + ".bytes"]:
                problems.append("%s: .dat 条目 %r 非预期的 2 条"
                                % (fn, z.namelist()))
                return
            for entry in (fn, fn + ".bytes"):
                info = z.getinfo(entry)
                if info.file_size != r["sizeOriginal"]:
                    problems.append("%s: zip %s size %d != sizeOriginal %d"
                                    % (fn, entry, info.file_size, r["sizeOriginal"]))
                with z.open(entry) as f:
                    got = _stream_protocol_digest(f)
                if got != r["fileHash"]:
                    problems.append("%s: zip %s sha1 %s != fileHash %s"
                                    % (fn, entry, got, r["fileHash"]))
    except zipfile.BadZipFile as exc:
        problems.append("%s: .dat 非合法 zip（%s）" % (fn, exc))
        return
    if not bare.is_file():
        problems.append("%s: 裸文件缺失 %s" % (fn, resname))
        return
    if bare.stat().st_size != r["sizeOriginal"]:
        problems.append("%s: 裸文件 size %d != sizeOriginal %d"
                        % (fn, bare.stat().st_size, r["sizeOriginal"]))
    got = _file_protocol_digest(bare)
    if got != r["fileHash"]:
        problems.append("%s: 裸文件 sha1 %s != fileHash %s"
                        % (fn, got, r["fileHash"]))


def check_manifest_audio_rows_dat():
    """逐行全量：.dat size/sha1 与清单一致、zip 2 条目且 real 摘要匹配；
    裸文件 size/sha1 与清单 fileHash 一致。"""
    rows = _audio_rows()
    problems = []
    for r in rows:
        _check_one_audio_row(r, problems)
    if problems:
        raise AssertionError("；".join(problems[:10]))
    return ("986 行：.dat size/sha1==清单、zip 两个条目均为真实音频且摘要匹配、"
            "裸文件 size/sha1 匹配")


def check_audio_index_matches_manifest():
    rows = _audio_rows()
    idx = load_audio_index_rows()
    if len(idx) != len(rows):
        raise AssertionError("audio_index 条目 %d != 清单 %d"
                             % (len(idx), len(rows)))
    want = {r["resname"]: (r["fileName"], r["sizeOriginal"], r["fileHash"],
                           r["fileHashs"][0] if r["fileHashs"] else None,
                           r["sizeCompress"]) for r in rows}
    problems = []
    if set(idx) != set(want):
        problems.append("键集合不一致：多 %s；缺 %s"
                        % (sorted(set(idx) - set(want))[:3],
                           sorted(set(want) - set(idx))[:3]))
    for resname in sorted(set(idx) & set(want)):
        if tuple(idx[resname]) != want[resname]:
            problems.append("%s: 索引 %r != 清单 %r"
                            % (resname[:24], tuple(idx[resname]),
                               want[resname]))
        if len(problems) > 8:
            break
    if problems:
        raise AssertionError("；".join(problems[:8]))
    return ("audio_index 986 条与清单 fileName/sizeOriginal/fileHash/"
            "datSha1/datSize 精确一致")


def check_audio_dat_deterministic():
    """小样本单测：同一输入两次生成字节一致，且等于本地 .dat（抽 3 条）。"""
    mod = load_audio_dat_module()
    rows = _audio_rows()
    import tempfile
    picks = [rows[0], rows[len(rows) // 2], rows[-1]]
    with tempfile.TemporaryDirectory() as td:
        for r in picks:
            resname = r["resname"]
            a_size, a_sha = mod.generate(
                str(ANDROID3060), resname, r["fileName"], r["sizeOriginal"],
                td, "a.dat")
            b_size, b_sha = mod.generate(
                str(ANDROID3060), resname, r["fileName"], r["sizeOriginal"],
                td, "b.dat")
            if (a_size, a_sha) != (b_size, b_sha):
                raise AssertionError("%s: 两次生成不一致" % r["fileName"])
            local = ANDROID3060 / (resname + ".dat")
            if (a_size, a_sha) != (local.stat().st_size,
                                   mod.sha1_dashed_file(str(local))):
                raise AssertionError("%s: 生成字节与本地 .dat 不一致"
                                     % r["fileName"])
    return "3 条样本：同输入两次一致且等于本地 .dat 字节"


def check_audio_dat_module_contract():
    mod = load_audio_dat_module()
    if not hasattr(mod, "generate") or not hasattr(mod, "deflate_zeros"):
        raise AssertionError("audio_dat.py 缺少 generate/deflate_zeros")
    import zlib
    for n in (0, 1, 258, 259, 1000, 100000):
        raw = mod.deflate_zeros(n)
        d = zlib.decompressobj(-15)
        out = d.decompress(raw) + d.flush()
        if len(out) != n or (n and out.count(0) != n):
            raise AssertionError("deflate_zeros(%d) 解压长度/内容不符" % n)
        if not d.eof or d.unused_data:
            raise AssertionError("deflate_zeros(%d) 流未正常结束" % n)
    if not AUDIO_SEED_ROWS.is_file():
        raise AssertionError("缺少 %s" % AUDIO_SEED_ROWS)
    seed = json.loads(AUDIO_SEED_ROWS.read_text(encoding="utf-8"))
    if len(seed) != EXPECTED_AUDIO_ROWS:
        raise AssertionError("audio_seed_rows.json 行数 %d != %d"
                             % (len(seed), EXPECTED_AUDIO_ROWS))
    return "audio_dat 导出 generate/deflate_zeros；零流可解；种子 986 行"


def check_gfserver_audio_dat_path():
    src = GFSERVER.read_text(encoding="utf-8")
    if "audio_index" not in src or "AUDIO_ROWS" not in src:
        raise AssertionError("gfserver.py 未引用 audio_index.AUDIO_ROWS")
    if not re.search(r"audio_dat\s*\.\s*generate\s*\(", src):
        raise AssertionError("gfserver.py 未调用 audio_dat.generate()")
    if not re.search(r"audio_dat\s*\.\s*sha1_dashed_file\s*\(", src):
        raise AssertionError("gfserver.py 未调用 audio_dat.sha1_dashed_file()")
    m = re.search(r"def serve_android_file\s*\(self[^)]*\):(.*?)\n    def ",
                  src, re.S)
    if not m:
        raise AssertionError("找不到 serve_android_file")
    body = m.group(1)
    dat_idx = body.find('name.endswith(".dat")')
    lookup_idx = body.find("lookup_android(name)")
    if dat_idx < 0:
        raise AssertionError("serve_android_file 缺 .dat 分支")
    if lookup_idx < 0 or dat_idx > lookup_idx:
        raise AssertionError(".dat 分支未在 lookup_android 之前")
    if "_serve_audio_dat" not in body:
        raise AssertionError("serve_android_file 的 .dat 分支未调用 _serve_audio_dat")
    # 生成/重生成路径在 _serve_audio_dat 方法体内。
    m2 = re.search(r"def _serve_audio_dat\s*\(self[^)]*\):(.*?)\n    def ", src,
                   re.S)
    if not m2:
        raise AssertionError("找不到 _serve_audio_dat")
    helper = m2.group(1)
    if "audio_dat.generate(" not in helper:
        raise AssertionError("_serve_audio_dat 未调用 audio_dat.generate()")
    if "stale" not in helper and "regenerate" not in helper:
        raise AssertionError("_serve_audio_dat 无 stale→重生成路径")
    if "_AUDIO_FILES" not in src and "_ANDROID_FILES[name] = target" not in src:
        raise AssertionError("生成后未更新索引缓存")
    # 并发：每名一把锁，锁内做校验/生成/替换。
    if "_audio_dat_lock(" not in src or "_AUDIO_DAT_LOCKS" not in src:
        raise AssertionError("_serve_audio_dat 未用每名锁保护并发生成")
    if "with _audio_dat_lock(name):" not in src:
        raise AssertionError("并发锁未包住校验/生成/替换路径")
    # 缺失索引时不得把目录里残留的旧 .dat 交给精确名查找下发。
    if "_handled, resp = self._serve_audio_dat(name)" not in body:
        raise AssertionError("serve_android_file .dat 分支未无条件交给 _serve_audio_dat")
    if not re.search(r"if _handled:\s*\n\s*return resp", body):
        raise AssertionError("serve_android_file .dat 分支未返回 _serve_audio_dat 的响应")
    # 去重回退：裸文件取不到时用别名表解析保留者。
    if "_DEDUP_ALIAS.get(resname)" not in helper:
        raise AssertionError("_serve_audio_dat 未对裸文件做去重别名回退")
    # 流式输出：不得把整份 .dat f.read() 后整块写出。
    if "def _serve_local_file" not in src:
        raise AssertionError("缺少流式下发 _serve_local_file")
    if "data = f.read()" in helper:
        raise AssertionError("_serve_audio_dat 仍整份读取 .dat")
    return ("serve_android_file .dat 先分支 → 每名锁内 校验/别名回退/生成/替换 → "
            "流式下发；索引未命中即 404")


_GFSERVER_MOD = None


def load_gfserver_module():
    """按路径导入 server/gfserver.py（不启动服务，仅取 Handler 真实代码）。"""
    global _GFSERVER_MOD
    if _GFSERVER_MOD is None:
        if str(SERVER) not in sys.path:
            sys.path.insert(0, str(SERVER))
        _GFSERVER_MOD = importlib.import_module("gfserver")
    return _GFSERVER_MOD


class _StubHandler:
    """最小 Handler 替身：只提供 _send/_serve_local_file 需要的槽位。"""

    def __init__(self):
        self.wfile = io.BytesIO()
        self.code = None
        self.headers = []

    def send_response(self, code):
        self.code = code

    def send_header(self, k, v):
        self.headers.append((k, v))

    def endheaders(self):
        pass

    def end_headers(self):
        pass


def _install_stub_methods(stub):
    mod = load_gfserver_module()
    h = mod.Handler
    stub._send = h._send.__get__(stub, type(stub))
    stub._serve_local_file = h._serve_local_file.__get__(stub, type(stub))
    stub._serve_audio_dat = h._serve_audio_dat.__get__(stub, type(stub))
    stub._serve_android_file = h.serve_android_file.__get__(stub, type(stub))
    return stub


class _GfGlobals:
    """保存/恢复 gfserver 的全局索引状态，避免污染其它检查。"""

    NAMES = ("ANDROID_DIR", "_ANDROID_FILES", "_ANDROID_KEYS", "_ANDROID_STAMP",
             "_AUDIO_INDEX", "_DEDUP_ALIAS", "_CONTENT_KEYS")

    def __enter__(self):
        self.mod = load_gfserver_module()
        self.saved = {n: getattr(self.mod, n) for n in self.NAMES}
        return self.mod

    def __exit__(self, *exc):
        for n, v in self.saved.items():
            setattr(self.mod, n, v)
        return False


def _small_audio_row():
    rows = _audio_rows()
    return min(rows, key=lambda r: r["sizeOriginal"])


def _dat_digest(data):
    """清单协议摘要（客户端固定 SHA-1，见 server/audio_dat.py 说明）。"""
    return load_audio_dat_module().protocol_digest([data])


def _safe_child(root_dir, name):
    """在 root_dir 内构造 <name> 的路径；name 必须是纯文件名、不得越界。"""
    if (not name or name in (".", "..") or "/" in name or "\\" in name
            or ".." in name):
        raise AssertionError("非法文件名：%r" % (name,))
    root = Path(root_dir).resolve()
    full = (root / name).resolve()
    if full.parent != root:
        raise AssertionError("路径越界：%r 不在 %r 内" % (name, root))
    return full


def check_audio_dat_concurrent_requests():
    """8 线程同时请求同一条 .dat：全部 200，且字节与清单 datSha1/datSize
    一致（并发不再争用临时文件 → 不再抛 WinError 32/5 / 500）。"""
    load_gfserver_module()
    row = _small_audio_row()
    resname, fn = row["resname"], row["fileName"]
    size_orig, dat_size = row["sizeOriginal"], row["sizeCompress"]
    dat_sha = row["fileHashs"][0]
    name = resname + ".dat"
    with tempfile.TemporaryDirectory() as td:
        bare = _safe_child(td, resname)
        bare.write_bytes((ANDROID3060 / resname).read_bytes())
        with _GfGlobals() as g:
            g.ANDROID_DIR = td
            g._ANDROID_FILES.clear()
            g._ANDROID_FILES[resname] = str(bare)
            g._AUDIO_INDEX = {resname: (fn, size_orig, row["fileHash"],
                                        dat_sha, dat_size)}
            results = []
            lock = threading.Lock()

            def worker():
                stub = _install_stub_methods(_StubHandler())
                try:
                    stub._serve_audio_dat(name)
                    body = stub.wfile.getvalue()
                    with lock:
                        results.append((stub.code, len(body),
                                        _dat_digest(body) if body else ""))
                except Exception as exc:   # noqa: BLE001
                    with lock:
                        results.append(("EXC", repr(exc), ""))

            threads = [threading.Thread(target=worker) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        if len(results) != 8:
            raise AssertionError("并发结果数 %d != 8" % len(results))
        bad = [r for r in results if r[0] != 200 or r[2] != dat_sha
               or r[1] != dat_size]
        if bad:
            raise AssertionError("并发请求存在非 200/错字节：%r" % bad[:4])
        final = _safe_child(td, name)
        if not final.is_file():
            raise AssertionError("并发后 .dat 不存在")
        data = final.read_bytes()
        if _dat_digest(data) != dat_sha or len(data) != dat_size:
            raise AssertionError("最终 .dat 字节/摘要与清单不符")
        leftovers = [p.name for p in Path(td).iterdir()
                     if p.name.endswith(".part")]
        if leftovers:
            raise AssertionError("残留临时文件：%r" % leftovers[:4])
    return "8 并发同一条 .dat 全部 200 且字节==清单 datSha1/datSize，无 .part 残留"


def check_audio_dat_dedup_alias_fallback():
    """去重删掉裸 resname 后，_serve_audio_dat 仍能经别名表取到同内容保留者
    并生成正确 .dat（不再永久 404）。"""
    load_gfserver_module()
    row = _small_audio_row()
    resname, fn = row["resname"], row["fileName"]
    size_orig, dat_size = row["sizeOriginal"], row["sizeCompress"]
    dat_sha = row["fileHashs"][0]
    name = resname + ".dat"
    keeper = "Rico.acb.bytes"           # 故意用非 resname 名做去重保留者
    with tempfile.TemporaryDirectory() as td:
        keeper_path = _safe_child(td, keeper)
        keeper_path.write_bytes((ANDROID3060 / resname).read_bytes())
        with _GfGlobals() as g:
            g.ANDROID_DIR = td
            g._ANDROID_FILES.clear()
            g._ANDROID_FILES[keeper] = str(keeper_path)
            g._DEDUP_ALIAS = {resname: keeper}     # 裸 resname 已删
            g._AUDIO_INDEX = {resname: (fn, size_orig, row["fileHash"],
                                        dat_sha, dat_size)}
            stub = _install_stub_methods(_StubHandler())
            handled, _ = stub._serve_audio_dat(name)
            body = stub.wfile.getvalue()
        if not handled:
            raise AssertionError("去重场景未处理 %s" % name)
        if stub.code != 200:
            raise AssertionError("去重后裸文件缺失 → %r（应为别名回退 200）"
                                 % stub.code)
        if len(body) != dat_size or _dat_digest(body) != dat_sha:
            raise AssertionError("别名回退生成字节与清单不符")
    return "裸 resname 被去重删除后经 _DEDUP_ALIAS 回退生成正确 .dat（200）"


def check_audio_dat_missing_index_404():
    """索引缺失时不把目录里残留的旧配方 .dat 以 200 下发，而是 404。"""
    load_gfserver_module()
    row = _small_audio_row()
    resname = row["resname"]
    name = resname + ".dat"
    stale = b"OLD-RECIPE-WRONG-DAT" * 10       # 200 字节，绝不该被下发
    with tempfile.TemporaryDirectory() as td:
        _safe_child(td, name).write_bytes(stale)
        with _GfGlobals() as g:
            g.ANDROID_DIR = td
            g._ANDROID_STAMP = None
            g._ANDROID_FILES.clear()
            g._AUDIO_INDEX = {}                 # 模拟 audio_index 导入失败
            stub = _install_stub_methods(_StubHandler())
            stub._serve_android_file("/android3060/" + name)
            body = stub.wfile.getvalue()
        if stub.code == 200:
            raise AssertionError("索引缺失时仍 200 下发了旧 .dat（%dB）"
                                 % len(body))
        if body == stale:
            raise AssertionError("索引缺失时下发了陈旧 .dat 字节")
        if stub.code != 404:
            raise AssertionError("索引缺失应 404，实际 %r" % stub.code)
    return "索引缺失时 .dat 返回 404，未下发目录里残留的旧配方字节"


def check_bundle_file(name, kind):
    def run():
        exp = EXPECTED_ENTRIES[name]
        fn = EXACT_FILES[name] if kind == "exact" else RESNAME_FILES[name]
        path = ANDROID3060 / fn
        if not path.is_file():
            raise AssertionError("缺少 %s 资源：%s" % (kind, path))
        size = path.stat().st_size
        if size != exp["sizeCompress"]:
            raise AssertionError("%s size 期望 %d，实际 %d"
                                 % (fn, exp["sizeCompress"], size))
        sha = sha1_dashed(path)
        if sha != exp["fileHash"]:
            raise AssertionError("%s SHA1 期望 %s，实际 %s"
                                 % (fn, exp["fileHash"], sha))
        return "%s (%d B, sha1 匹配)" % (fn, size)
    return run


def check_make_assets_code_extra():
    ma = load_make_assets()
    actual = set(ma.CODE_EXTRA)
    if actual != CODE_EXTRA_EXPECTED:
        raise AssertionError(
            "make_assets.CODE_EXTRA 与期望不一致：缺 %s；多 %s"
            % (sorted(CODE_EXTRA_EXPECTED - actual),
               sorted(actual - CODE_EXTRA_EXPECTED)))
    return "精确等于 %d 项（清单/开关/5 个只读JSON + %d 个精确与resname资源包文件）" % (
        len(actual), len(actual) - 7)


def check_make_assets_filters():
    ma = load_make_assets()
    problems = []
    for name in sorted(EXPECTED_ENTRIES):
        for rel in BUNDLE_RELS[name]:
            if ma.want(rel):
                problems.append("want(%s) 应 False" % rel)
            if not ma.code_want(rel):
                problems.append("code_want(%s) 应 True" % rel)
    other = "data/cdn/android3060/其他.ab"
    if ma.code_want(other):
        problems.append("code_want(%s) 应 False" % other)
    for rel in PRIVATE_SOURCE_PATHS:
        if ma.want(rel):
            problems.append("want(%s) 应 False（私密/违规证书）" % rel)
    for rel in ("content/player/l1.json", "content/player/products.json",
                "content/player/mail.json", "certs/server.crt",
                "certs/server.key"):
        if not ma.want(rel):
            problems.append("want(%s) 应 True" % rel)
    if problems:
        raise AssertionError("；".join(problems))
    return "所有 canonical 精确包/resname 别名被 server.zip 拒绝、code 包放行；私密/CA 私钥证书全部拒绝"


def check_make_assets_clean_rules():
    ma = load_make_assets()
    problems = []
    # mail.json 始终生成空白模板，不携带开发机真实邮件。
    got_mail = ma.clean_bytes("content/player/mail.json", b'[{"user_id":"x"}]')
    if got_mail != b"[]":
        problems.append("mail.json 未脱敏为空白模板：%r" % got_mail)
    # l1.json：uid/name 替换 + sign 清零。
    sample_l1 = json.dumps({
        "user_info": {"id": "2184747", "name": "水木艚泥", "sign": "abc"},
        "friends": ["水木艚泥", 2184747],
    }, ensure_ascii=False).encode("utf-8")
    cleaned = json.loads(ma.clean_bytes("content/player/l1.json", sample_l1))
    ui = cleaned.get("user_info") or {}
    if ui.get("id") != "1000001" or ui.get("name") != "指挥官" \
            or ui.get("sign") != "":
        problems.append("l1.json 脱敏结果错误：%r" % ui)
    if cleaned.get("friends") != ["指挥官", 1000001]:
        problems.append("l1.json 递归脱敏失败：%r" % cleaned.get("friends"))
    # .py / samples 文本替换。
    py_raw = "# 2184747 水木艚泥".encode("utf-8")
    if ma.clean_bytes("handlers_impl/x.py", py_raw) \
            != "# 1000001 指挥官".encode("utf-8"):
        problems.append(".py 文本替换错误")
    if problems:
        raise AssertionError("；".join(problems))
    return "mail 空白模板 / l1 uid+name+sign / py 文本脱敏规则正常"


def check_payload_code_extra_matches():
    ma = load_make_assets()
    text = PAYLOAD_JAVA.read_text(encoding="utf-8")
    m = re.search(r"CODE_EXTRA\s*=\s*[^;]+;", text, re.S)
    if not m:
        raise AssertionError("Payload.java 中找不到 CODE_EXTRA 赋值")
    java_set = set(re.findall(r'"([^"]+)"', m.group(0)))
    py_set = set(ma.CODE_EXTRA)
    if java_set != py_set:
        raise AssertionError(
            "Payload.java 与 make_assets.CODE_EXTRA 不一致：仅 java=%s；仅 py=%s"
            % (sorted(java_set - py_set), sorted(py_set - java_set)))
    if py_set != CODE_EXTRA_EXPECTED:
        raise AssertionError("Payload.java CODE_EXTRA 与验收期望不一致")
    return "Payload.java CODE_EXTRA == make_assets.CODE_EXTRA（%d 项）" % len(java_set)


def check_apk_exists():
    if not APK.is_file():
        raise AssertionError(
            "APK 不存在，请先构建：python -X utf8 -I tools/build_clean_apk.py"
            "（期望 %s）" % APK)
    return "%s (%d B)" % (APK.name, APK.stat().st_size)


def check_apk_no_audio_dat():
    """APK 内不得含 986 个 .dat（音频按需由设备端生成，不随包膨胀）。"""
    with zipfile.ZipFile(APK) as z:
        names = z.namelist()
        dat = [n for n in names if n.split("/")[-1].endswith(".dat")]
        part = [n for n in names if n.split("/")[-1].endswith(".part")]
        if dat or part:
            raise AssertionError("APK 内出现 .dat/.part 条目：%s"
                                 % (dat + part)[:5])
    return "APK 内无 .dat/.part（音频不进包）"


def check_apk_audio_code_present():
    """新索引/配方以 *.py 进入 server-code.zip 与 server.zip。"""
    with _open_asset_zip("assets/server-code.zip") as z:
        code_names = set(z.namelist())
    with _open_asset_zip("assets/server.zip") as z:
        full_names = set(z.namelist())
    need = {"audio_dat.py", "audio_index.py"}
    missing_code = sorted(need - code_names)
    missing_full = sorted(need - full_names)
    if missing_code or missing_full:
        raise AssertionError("缺少音频模块：server-code=%s server=%s"
                             % (missing_code, missing_full))
    # server.zip 内这两个 py 与仓库脱敏源一致（防陈旧）。
    ma = load_make_assets()
    for rel in sorted(need):
        src = (SERVER / rel).read_bytes()
        want = ma.clean_bytes(rel, src)
        with _open_asset_zip("assets/server.zip") as z:
            if z.read(rel) != want:
                raise AssertionError("server.zip 内 %s 与仓库脱敏源不一致" % rel)
    return "audio_dat.py/audio_index.py 进入 server-code.zip 与 server.zip 且同源"


def check_source_assets_same_as_apk():
    problems = []
    for asset in ("server.zip", "server-code.zip"):
        src = _source_asset(asset)
        embedded = apk_asset("assets/" + asset)
        if src != embedded:
            problems.append(
                "%s source sha256=%s != APK sha256=%s"
                % (asset, sha256_bytes(src)[:16], sha256_bytes(embedded)[:16]))
    if problems:
        raise AssertionError("；".join(problems))
    return "assets/server.zip 与 server-code.zip 和 APK 内嵌字节逐字节一致"


def check_server_zip_resconfig():
    local_sha = sha256_file(MANIFEST)
    with _open_asset_zip("assets/server.zip") as z:
        names = z.namelist()
        if "data/cdn/ResConfigLocal" not in names:
            raise AssertionError("server.zip 缺少 data/cdn/ResConfigLocal")
        got = hashlib.sha256(z.read("data/cdn/ResConfigLocal")).hexdigest()
        if got != local_sha:
            raise AssertionError("server.zip 内 ResConfigLocal sha256=%s != 本地 %s"
                                 % (got, local_sha))
    return "sha256=%s..." % local_sha[:16]


def check_server_zip_no_android3060():
    with _open_asset_zip("assets/server.zip") as z:
        bad = [n for n in z.namelist() if "android3060" in n.split("/")]
        if bad:
            raise AssertionError("server.zip 含 android3060 条目：%s" % bad[:5])
    return "无 data/cdn/android3060/ 条目"


def check_server_zip_no_private_files():
    with _open_asset_zip("assets/server.zip") as z:
        names = set(z.namelist())
        present = sorted(BANNED_SERVER_ZIP_PATHS & names)
        if present:
            raise AssertionError("server.zip 含禁止/私密文件：%s" % present)
        player = sorted(n for n in names if n.startswith("content/player/"))
        if player != sorted(CLEAN_PLAYER_FILES):
            raise AssertionError("server.zip content/player 条目期望 %s，实际 %s"
                                 % (sorted(CLEAN_PLAYER_FILES), player))
    return "无 friends/存档状态/备份；content/player 仅 l1/products/mail"


def check_server_zip_certs_and_launcher():
    launcher = LAUNCHER_PY.read_text(encoding="utf-8")
    found = {}
    for env_key in ("GF_CERT", "GF_KEY"):
        m = re.search(
            r'setdefault\(\s*"%s"\s*,\s*os\.path\.join\(\s*gf_dir\s*,\s*'
            r'"certs"\s*,\s*"([^"]+)"\s*\)\s*\)' % env_key, launcher)
        if not m:
            raise AssertionError("launcher.py 找不到 %s 的 certs 路径" % env_key)
        found[env_key] = "certs/" + m.group(1)
    expected_launcher = {
        "GF_CERT": "certs/server.crt",
        "GF_KEY": "certs/server.key",
    }
    if found != expected_launcher:
        raise AssertionError(
            "launcher.py 必须使用 CA 签发的本地 leaf %s，实际 %s"
            % (expected_launcher, found))
    local_ca_cert = ROOT / "server" / "certs" / "molt_ca.pem"
    local_ca_key = ROOT / "server" / "certs" / "molt_ca.key"
    local_crt = ROOT / "server" / found["GF_CERT"]
    local_key = ROOT / "server" / found["GF_KEY"]
    for path in (local_ca_cert, local_ca_key, local_crt, local_key):
        if not path.is_file():
            raise AssertionError("本地证书/密钥不存在：%s" % path)
    if local_crt.read_bytes() == local_ca_cert.read_bytes():
        raise AssertionError("server.crt 不能是 CA 证书 molt_ca.pem 本身")
    if local_key.read_bytes() == local_ca_key.read_bytes():
        raise AssertionError("server.key 不能是 CA 私钥 molt_ca.key")
    try:
        crt_info = ssl._ssl._test_decode_cert(str(local_crt))
        ca_info = ssl._ssl._test_decode_cert(str(local_ca_cert))
    except Exception as exc:  # noqa: BLE001
        raise AssertionError("解码本地证书失败：%s" % exc)
    if crt_info.get("subject") == crt_info.get("issuer"):
        raise AssertionError("server.crt 仍是自签证书，不是 CA 签发的 leaf")
    if crt_info.get("issuer") != ca_info.get("subject"):
        raise AssertionError("server.crt issuer 与 molt_ca.pem subject 不一致")
    ips = {v for k, v in crt_info.get("subjectAltName", ())
           if k == "IP Address"}
    if "127.0.0.1" not in ips:
        raise AssertionError("server.crt SAN 缺少 IP 127.0.0.1：%s" % sorted(ips))
    with _open_asset_zip("assets/server.zip") as z:
        names = set(z.namelist())
        certs = sorted(n for n in names if n.startswith("certs/"))
        if certs != sorted(CLEAN_CERTS):
            raise AssertionError("server.zip certs 期望 %s，实际 %s"
                                 % (sorted(CLEAN_CERTS), certs))
        for forbidden in ("certs/molt_ca.key", "certs/molt_ca.pem"):
            if forbidden in names:
                raise AssertionError("server.zip 泄漏 %s" % forbidden)
        for key in ("GF_CERT", "GF_KEY"):
            rel = found[key]
            if rel not in names:
                raise AssertionError("launcher.py %s=%s 未打进 server.zip"
                                     % (key, rel))
            if z.read(rel) != (ROOT / "server" / rel).read_bytes():
                raise AssertionError("server.zip 内 %s 与本地证书不一致" % rel)
    return "certs 仅 server.crt/server.key；CA 签发 leaf SAN 含 127.0.0.1；无 molt_ca.key/pem"


def check_server_zip_mail_template():
    with _open_asset_zip("assets/server.zip") as z:
        names = set(z.namelist())
        if "content/player/mail.json" not in names:
            raise AssertionError("server.zip 缺少 content/player/mail.json")
        data = z.read("content/player/mail.json")
        try:
            obj = json.loads(data.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise AssertionError("server.zip mail.json 非合法 JSON：%s" % exc)
        if not isinstance(obj, list):
            raise AssertionError("mail.json 期望 JSON 数组，实际 %s"
                                 % type(obj).__name__)
    return "mail.json 存在且为合法 JSON 数组（len=%d）" % len(obj)


def check_server_zip_social_py():
    with _open_asset_zip("assets/server.zip") as z:
        if "handlers_impl/social.py" not in z.namelist():
            raise AssertionError("server.zip 缺少 handlers_impl/social.py")
    return "handlers_impl/social.py 存在"


def check_clean_data_reproducible():
    ma = load_make_assets()
    problems = []
    with _open_asset_zip("assets/server.zip") as z:
        names = set(z.namelist())
        for rel in ("content/player/l1.json", "samples/samples.json",
                    "content/player/mail.json"):
            if rel not in names:
                problems.append("server.zip 缺少 %s" % rel)
                continue
            src = (SERVER / rel).read_bytes()
            want = ma.clean_bytes(rel, src)
            if z.read(rel) != want:
                problems.append("%s 与 make_assets.clean_bytes(仓库源) 不一致" % rel)
        # server.zip 里的 *.py 也必须是脱敏后的当前源码。
        py_names = [n for n in names if n.endswith(".py")]
        for rel in py_names:
            src_path = SERVER / rel
            if not src_path.is_file():
                problems.append("server.zip 存在仓库已删除的 py：%s" % rel)
                continue
            want = ma.clean_bytes(rel, src_path.read_bytes())
            if z.read(rel) != want:
                problems.append("server.zip py 陈旧/未脱敏：%s" % rel)
    if problems:
        raise AssertionError("；".join(problems[:8]))
    return "l1.json/samples.json/mail.json 与全部 .py 均为仓库源经当前规则脱敏产物"


def check_server_zip_no_banned_strings():
    with _open_asset_zip("assets/server.zip") as z:
        hit = _find_zip_entry_banned(z)
        if hit:
            raise AssertionError("server.zip 条目 %s 含敏感串 %r" % hit)
        count = len(z.namelist())
    return "全 %d 个条目逐字节扫描无 2184747/水木艚泥" % count


def check_code_zip_resconfig():
    local_sha = sha256_file(MANIFEST)
    with _open_asset_zip("assets/server-code.zip") as z:
        if "data/cdn/ResConfigLocal" not in z.namelist():
            raise AssertionError("server-code.zip 缺少 data/cdn/ResConfigLocal")
        got = hashlib.sha256(z.read("data/cdn/ResConfigLocal")).hexdigest()
        if got != local_sha:
            raise AssertionError(
                "server-code.zip 内 ResConfigLocal sha256=%s != 本地 %s"
                % (got, local_sha))
    return "sha256=%s..." % local_sha[:16]


def check_code_zip_bundles():
    with _open_asset_zip("assets/server-code.zip") as z:
        names = set(z.namelist())
        seen = set()
        for name, meta in sorted(EXPECTED_ENTRIES.items()):
            for rel in BUNDLE_RELS[name]:
                if rel in seen:
                    continue
                seen.add(rel)
                if rel not in names:
                    raise AssertionError("server-code.zip 缺少 %s" % rel)
                local_path = ROOT / "server" / rel
                if not local_path.is_file():
                    raise AssertionError("本地缺少 %s" % local_path)
                local_sha = sha256_file(local_path)
                got = zip_sha256(z, rel)
                if got != local_sha:
                    raise AssertionError("%s sha256 不一致：zip=%s 本地=%s"
                                         % (rel, got, local_sha))
                size = z.getinfo(rel).file_size
                if size != meta["sizeCompress"]:
                    raise AssertionError("%s 在 zip 中 size 期望 %d，实际 %d"
                                         % (rel, meta["sizeCompress"], size))
        # 精确名文件与 resname 别名文件必须同内容（2026-12-19 新清单哈希一致）。
        for name in EXPECTED_ENTRIES:
            a, b = EXACT_RELS[name], RESNAME_RELS[name]
            if zip_sha256(z, a) != zip_sha256(z, b):
                raise AssertionError("%s 精确名与 resname 别名内容不一致" % name)
    return "%d 个 canonical 精确名/resname 文件齐全，sha256/size 与清单一致" % len(seen)


def check_code_zip_allowed_entries():
    with _open_asset_zip("assets/server-code.zip") as z:
        names = set(z.namelist())
        py = {n for n in names if n.endswith(".py")}
        non_py = names - py
        bad = sorted(non_py - CODE_EXTRA_EXPECTED)
        missing = sorted(CODE_EXTRA_EXPECTED - names)
        problems = []
        if bad:
            problems.append("非法非 .py 条目：%s" % bad)
        if missing:
            problems.append("缺少 CODE_EXTRA 条目：%s" % missing)
        if problems:
            raise AssertionError("；".join(problems))
    return "仅 *.py 与 %d 个 CODE_EXTRA 条目（共 %d 条，py %d 条）" \
        % (len(CODE_EXTRA_EXPECTED), len(names), len(py))


def check_code_zip_py_freshness():
    ma = load_make_assets()
    with _open_asset_zip("assets/server-code.zip") as z:
        names = set(z.namelist())
        zip_py = {n for n in names if n.endswith(".py")}
        repo_py = set()
        for root, dirs, files in os.walk(str(SERVER)):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                if not f.endswith(".py"):
                    continue
                rel = os.path.relpath(os.path.join(root, f), str(SERVER))
                repo_py.add(rel.replace(os.sep, "/"))
        whitelisted = sorted(repo_py & set(PY_WHITELIST_ABSENT))
        expected_py = repo_py - set(PY_WHITELIST_ABSENT)
        missing = sorted(expected_py - zip_py)
        extra = sorted(zip_py - expected_py)
        if missing or extra:
            raise AssertionError(
                "server-code.zip 的 .py 集合与仓库不一致：缺 %s；多 %s"
                % (missing, extra))
        mismatches = []
        for rel in sorted(expected_py):
            src = (SERVER / rel).read_bytes()
            want = ma.clean_bytes(rel, src)
            got = z.read(rel)
            if got != want:
                mismatches.append(rel)
        if mismatches:
            raise AssertionError(
                "server-code.zip 中 .py 内容与脱敏后的仓库源码不一致（疑似陈旧 APK）：%s"
                % mismatches)
        note = ""
        if whitelisted:
            note = "；白名单排除 %d 个：%s（%s）" % (
                len(whitelisted), ", ".join(whitelisted),
                PY_WHITELIST_ABSENT[whitelisted[0]])
        return "%d 个 .py 与脱敏源码逐字节一致%s" % (len(expected_py), note)


def check_code_zip_no_banned_strings():
    with _open_asset_zip("assets/server-code.zip") as z:
        hit = _find_zip_entry_banned(z)
        if hit:
            raise AssertionError("server-code.zip 条目 %s 含敏感串 %r" % hit)
        count = len(z.namelist())
    return "全 %d 个条目逐字节扫描无 2184747/水木艚泥" % count


def strip_java_comments(src):
    """去掉 // 与 /* */ 注释，保留字符串/字符字面量（避免静态检查被注释骗过）。"""
    out = []
    i = 0
    n = len(src)
    state = "code"
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if state == "code":
            if c == "/" and nxt == "/":
                state = "line"
                out.append("  ")
                i += 2
                continue
            if c == "/" and nxt == "*":
                state = "block"
                out.append("  ")
                i += 2
                continue
            if c == '"':
                state = "str"
            elif c == "'":
                state = "char"
            out.append(c)
            i += 1
        elif state == "line":
            if c == "\n":
                state = "code"
                out.append(c)
            else:
                out.append(" ")
            i += 1
        elif state == "block":
            if c == "*" and nxt == "/":
                state = "code"
                out.append("  ")
                i += 2
            else:
                out.append("\n" if c == "\n" else " ")
                i += 1
        elif state == "str":
            out.append(c)
            i += 1
            if c == "\\" and i < n:
                out.append(src[i])
                i += 1
            elif c == '"':
                state = "code"
        else:  # char
            out.append(c)
            i += 1
            if c == "\\" and i < n:
                out.append(src[i])
                i += 1
            elif c == "'":
                state = "code"
    return "".join(out)


def _brace_block(text, open_idx):
    if open_idx < 0 or open_idx >= len(text) or text[open_idx] != "{":
        raise AssertionError("定位花括号失败（idx=%d）" % open_idx)
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1:i], i + 1
    raise AssertionError("花括号不匹配")


def java_method_body(code, name):
    m = re.search(
        r"\b%s\s*\([^)]*\)\s*(?:throws\s+[\w.,\s]+)?\{" % re.escape(name), code)
    if not m:
        raise AssertionError("找不到 Java 方法 %s" % name)
    open_idx = code.find("{", m.end() - 1)
    body, _ = _brace_block(code, open_idx)
    return body


def check_code_extra_index_contract():
    ma_src = MAKE_ASSETS.read_text(encoding="utf-8")
    if "code-extra-index.json" not in ma_src:
        raise AssertionError("make_assets.py 未生成 code-extra-index.json")
    m = re.search(r"def build_code_extra_index\s*\([^)]*\):(.*?)(?=\ndef |\Z)",
                  ma_src, re.S)
    if not m:
        raise AssertionError("make_assets.py 缺少 build_code_extra_index()")
    fn = m.group(1)
    if "raise" not in fn or "CODE_EXTRA" not in fn or "sha256" not in fn:
        raise AssertionError(
            "build_code_extra_index 必须按 CODE_EXTRA 计算 sha256 并在缺项时抛异常")
    if not re.search(r"\bENCODING\b|\bensure_ascii\b|\"utf-8\"|'utf-8'", fn):
        raise AssertionError("build_code_extra_index 未显式按 UTF-8 输出")
    if not re.search(r"\\n", fn):
        raise AssertionError("build_code_extra_index 输出未以 LF 结尾")
    return "make_assets 生成索引：读取 CODE_EXTRA 实际字节、缺项抛异常、UTF-8+LF"


def check_code_extra_index_asset():
    if not INDEX_JSON.is_file():
        raise AssertionError("索引资产不存在：%s" % INDEX_JSON)
    raw = INDEX_JSON.read_bytes()
    if not raw.endswith(b"\n"):
        raise AssertionError("code-extra-index.json 未以 LF 结尾")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise AssertionError("code-extra-index.json 非合法 UTF-8 JSON：%s" % exc)
    if not isinstance(obj, dict) or set(obj.keys()) != {"entries"}:
        raise AssertionError("索引顶层必须只有 entries 键：%r" % list(obj)[:5])
    entries = obj["entries"]
    if not isinstance(entries, dict):
        raise AssertionError("entries 必须是 JSON 对象")
    if set(entries.keys()) != CODE_EXTRA_EXPECTED:
        raise AssertionError(
            "索引条目与 CODE_EXTRA 不一致：缺 %s；多 %s"
            % (sorted(CODE_EXTRA_EXPECTED - set(entries)),
               sorted(set(entries) - CODE_EXTRA_EXPECTED)))
    if list(entries.keys()) != sorted(entries.keys()):
        raise AssertionError("索引 entries 键未按字典序输出")
    with _open_asset_zip("assets/server-code.zip") as z:
        names = set(z.namelist())
        for rel in sorted(CODE_EXTRA_EXPECTED):
            if rel not in names:
                raise AssertionError("server-code.zip 缺少索引列出的条目：%s" % rel)
            meta = entries[rel]
            if not isinstance(meta, dict) or set(meta.keys()) != {"size", "sha256"}:
                raise AssertionError("%s 索引字段必须只有 size/sha256" % rel)
            size = meta["size"]
            sha = meta["sha256"]
            if not isinstance(size, int) or isinstance(size, bool):
                raise AssertionError("%s 索引 size 非整数：%r" % (rel, size))
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise AssertionError("%s 索引 sha256 非 64 位小写 hex：%r" % (rel, sha))
            real_size = z.getinfo(rel).file_size
            real_sha = zip_sha256(z, rel)
            if size != real_size:
                raise AssertionError("%s 索引 size 期望 %d，实际 %d"
                                     % (rel, real_size, size))
            if sha != real_sha:
                raise AssertionError("%s 索引 sha256 期望 %s，实际 %s"
                                     % (rel, real_sha, sha))
    return "%d 项 size/sha256 与 server-code.zip 实际字节一致" % len(entries)


def check_apk_code_extra_index():
    if not INDEX_JSON.is_file():
        raise AssertionError("本地索引资产不存在：%s" % INDEX_JSON)
    local = INDEX_JSON.read_bytes()
    embedded = apk_asset("assets/code-extra-index.json")
    if local != embedded:
        raise AssertionError(
            "APK 内 assets/code-extra-index.json 与本地不一致：本地 sha256=%s APK sha256=%s"
            % (sha256_bytes(local)[:16], sha256_bytes(embedded)[:16]))
    return "APK 内 code-extra-index.json 与 source 逐字节一致 (%s...)" \
        % sha256_bytes(local)[:16]


def check_payload_self_heal_contract():
    src = PAYLOAD_JAVA.read_text(encoding="utf-8")
    code = strip_java_comments(src)
    if "code-extra-index.json" not in code:
        raise AssertionError("Payload.java 未读取 code-extra-index.json 索引资产")
    if 'MessageDigest.getInstance("SHA-256")' not in code:
        raise AssertionError("Payload.java 缺少 SHA-256 流式校验")
    if "repairExtrasIfNeeded" not in code:
        raise AssertionError("Payload.java 缺少资源包校验修复方法 repairExtrasIfNeeded")
    # 索引读取失败时必须有回退，不能静默跳过
    repair_body = java_method_body(code, "repairExtrasIfNeeded")
    for token in ("readIndex(", "unzip(", "Files.move(",
                  "StandardCopyOption.REPLACE_EXISTING", "deleteTree(",
                  "AppLog.e(", "AppLog.i(", "CODE_EXTRA"):
        if token not in repair_body:
            raise AssertionError("repairExtrasIfNeeded 缺少关键行为：%s" % token)
    if not re.search(r"catch\s*\(\s*IOException", repair_body):
        raise AssertionError("repairExtrasIfNeeded 未捕获索引读取失败并回退")
    if not re.search(r"bad\.addAll\s*\(\s*new\s+TreeSet", repair_body):
        raise AssertionError("repairExtrasIfNeeded 索引失败时未回退为 CODE_EXTRA 全量重写")
    # sha 相同分支不能提前 return 跳过校验/修复
    ensure_body = java_method_body(code, "ensureCode")
    sm = re.search(r"sha\.equals\s*\(\s*old\s*\)", ensure_body)
    if not sm:
        raise AssertionError("ensureCode 找不到 sha.equals(old) 分支")
    if_start = None
    for im in re.finditer(r"\bif\s*\(", ensure_body[:sm.start()]):
        if_start = im
    if if_start is None:
        raise AssertionError("sha.equals(old) 不在 if 条件内")
    # if 条件里带 sha.equals(old) 的括号，花括号取该 if 条件结束后的第一个 {
    open_idx = ensure_body.find("{", sm.end())
    if open_idx < 0:
        raise AssertionError("定位 sha.equals(old) 分支的代码块失败")
    if_block, end_idx = _brace_block(ensure_body, open_idx)
    repair_call = r"\b(?:repairExtrasIfNeeded|verifyAndRepairExtras)\s*\("
    if re.search(repair_call, if_block):
        after_ok = True
    else:
        if re.search(r"\breturn\b", if_block):
            raise AssertionError(
                "ensureCode 在 sha.equals(old) 分支提前 return，会跳过资源校验修复")
        after = ensure_body[end_idx:]
        if not re.search(repair_call, after):
            raise AssertionError(
                "ensureCode 在 sha 相同分支之后未无条件执行资源校验修复")
        after_ok = True
    if not after_ok:
        raise AssertionError("ensureCode 自愈调用检查失败")
    # 旧名残留清理
    if LEGACY_TEXTLPATCH_NAME not in code:
        raise AssertionError("Payload.java 未包含旧资源卷残留文件名 %s"
                             % LEGACY_TEXTLPATCH_NAME)
    cleanup_body = java_method_body(code, "cleanupLegacyResidue")
    if ".delete()" not in cleanup_body or (
            LEGACY_TEXTLPATCH_NAME not in cleanup_body
            and "LEGACY_TEXTLPATCH_REL" not in cleanup_body):
        raise AssertionError("Payload.java 缺少旧名残留文件的删除逻辑")
    if "cleanupLegacyResidue(" not in repair_body:
        raise AssertionError("repairExtrasIfNeeded 未调用旧名残留清理")
    # 既有 zip-slip 防护与原子 move 约定保留
    unzip_body = java_method_body(code, "unzip")
    if "getCanonicalPath()" not in unzip_body or "越界" not in unzip_body:
        raise AssertionError("Payload.unzip 丢失 zip-slip 越界防护")
    return ("索引+sha256 校验、按需解包原子修复、索引失败全量兜底、"
            "sha 相同不提前 return、旧名残留删除均在代码路径中")


def check_admin_activity_repairs_after_fetch():
    code = strip_java_comments(ADMIN_ACTIVITY_JAVA.read_text(encoding="utf-8"))
    body = java_method_body(code, "startFetchResources")
    run_m = re.search(r'callAttr\s*\(\s*"run"', body)
    if not run_m:
        raise AssertionError("AdminActivity.startFetchResources 找不到 callAttr(\"run\")")
    # 找出包含 callAttr("run") 的最内层 try 块，确认修复调用在成功路径同一层
    best = None
    for tm in re.finditer(r"\btry\s*\{", body[:run_m.start()]):
        open_idx = body.find("{", tm.start())
        content, end_idx = _brace_block(body, open_idx)
        if open_idx < run_m.start() < end_idx:
            if best is None or open_idx > best[0]:
                best = (open_idx, content)
    if best is None:
        raise AssertionError("callAttr(\"run\") 不在 try 块内")
    content = best[1]
    cm = re.search(r'callAttr\s*\(\s*"run"', content)
    if not cm:
        raise AssertionError("try 块内定位不到 callAttr(\"run\")")
    tail = content[cm.end():]
    pm = re.search(
        r"Payload\s*\.\s*(?:repairExtrasIfNeeded|ensureCode)\s*\(", tail)
    if not pm:
        raise AssertionError(
            "AdminActivity 在 fetch_resources.run 成功后未调用 Payload 资源校验修复入口")
    after_call = tail[pm.start():]
    if not re.search(r"\bcatch\b", after_call) or "AppLog.e" not in after_call:
        raise AssertionError(
            "AdminActivity 的修复调用缺少 catch/AppLog.e 兜底（不能影响成功提示）")
    if "资源校验修复完成" not in tail:
        raise AssertionError("AdminActivity 未在摘要/toast 中体现资源校验修复完成")
    return "fetch_resources.run 成功后同线程调用 Payload 修复并 catch 记日志"


def check_apk_freshness():
    if not APK.is_file():
        raise AssertionError("APK 不存在：%s" % APK)
    apk_mtime = APK.stat().st_mtime_ns
    required = [PAYLOAD_JAVA, ADMIN_ACTIVITY_JAVA, SERVER_SERVICE_JAVA,
                MAKE_ASSETS, ROOT / "tools" / "verify_resource_manifest.py",
                AUDIO_DAT, AUDIO_INDEX, ROOT / "tools" / "regen_audio_dat.py",
                # 2026-12-18 内置更新器：这些源码改了必须重打 APK
                JAVA_DIR / "UpdateApkProvider.java",
                JAVA_DIR / "SelfUpdate.java",
                PY_DIR / "self_update.py",
                ANDROID_MANIFEST, BUILD_GRADLE,
                ROOT / "tools" / "gen_latest_json.py",
                ROOT / "tools" / "verify_self_update.py"]
    newest_path = None
    newest = -1
    for path in required:
        if not path.is_file():
            raise AssertionError("新鲜度检查缺少源文件：%s" % path)
        mt = path.stat().st_mtime_ns
        if mt > newest:
            newest, newest_path = mt, path
    for root, dirs, files in os.walk(str(SERVER)):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            if not f.endswith(".py"):
                continue
            p = Path(root) / f
            mt = p.stat().st_mtime_ns
            if mt > newest:
                newest, newest_path = mt, p
    if apk_mtime < newest:
        raise AssertionError(
            "APK 早于最新源码 mtime，疑似改了源码未重建：APK=%d < %s=%d"
            % (apk_mtime, newest_path, newest))
    return "APK mtime 不早于最新源码（%s）" % newest_path.name


def check_apk_copy_consistent():
    if not APK.is_file():
        raise AssertionError("APK 不存在：%s" % APK)
    if not APK_COPY.is_file():
        return "异地副本不存在，仅校验构建产物"
    h1 = sha256_file(APK)
    h2 = sha256_file(APK_COPY)
    if h1 != h2:
        raise AssertionError(
            ".tmp/relfix/app-debug.apk 与构建产物不一致：%s != %s" % (h2, h1))
    return "APK 与 .tmp/relfix/app-debug.apk sha256 一致 (%s...)" % h1[:16]


def check_build_clean_apk_contract():
    src = BUILD_CLEAN_APK.read_text(encoding="utf-8")
    if not re.search(r"MAKE_ASSETS", src) or "make_assets.py" not in src:
        raise AssertionError("build_clean_apk.py 未先运行 make_assets.py")
    if not re.search(r'"--offline"\s*,\s*"clean"\s*,\s*"assembleDebug"', src):
        raise AssertionError("build_clean_apk.py 未执行 gradle --offline clean assembleDebug")
    if not re.search(r"copy2\s*\(\s*APK\s*,\s*APK_COPY\s*\)", src):
        raise AssertionError("build_clean_apk.py 未复制产物到 .tmp/relfix/app-debug.apk")
    if ".tmp" not in src or "relfix" not in src:
        raise AssertionError("build_clean_apk.py 未指向 .tmp/relfix")
    return "先 make_assets 再 clean assembleDebug，并复制到 .tmp/relfix/app-debug.apk"


CHECKS = [
    ("清单 resVison==190307", check_manifest_vison),
    ("清单 resUrl 为本地回环", check_manifest_url),
    ("清单 resHttpsUrl 为空", check_manifest_https_url),
    ("清单 Base/Add 条目数 3175/3146", check_manifest_lists_len),
    ("清单 986 行音频结构（fileInABC=0/无重复）", check_manifest_audio_rows_shape),
    ("清单 986 行音频与 .dat/裸文件全量自洽", check_manifest_audio_rows_dat),
    ("server/audio_index.py 与清单 986 行一致", check_audio_index_matches_manifest),
    ("audio_dat 确定性（样本与本地字节一致）", check_audio_dat_deterministic),
    ("audio_dat 模块契约 + 种子 986 行", check_audio_dat_module_contract),
    ("gfserver .dat 按需生成代码路径", check_gfserver_audio_dat_path),
    ("音频 .dat 并发请求全部成功", check_audio_dat_concurrent_requests),
    ("音频 .dat 去重别名回退", check_audio_dat_dedup_alias_fallback),
    ("音频 .dat 索引缺失 404 不喂旧字节", check_audio_dat_missing_index_404),
    ("清单条目 asset_particlesother", check_manifest_entry("asset_particlesother")),
    ("清单条目 asset_shader", check_manifest_entry("asset_shader")),
    ("清单条目 resource_avglanguage", check_manifest_entry("resource_avglanguage")),
    ("清单条目 asset_textlpatch", check_manifest_entry("asset_textlpatch")),
    ("清单条目 asset_texttable", check_manifest_entry("asset_texttable")),
    ("清单条目 asset_textes", check_manifest_entry("asset_textes")),
    ("清单条目 resource_spine", check_manifest_entry("resource_spine")),
    ("清单条目 character_commander", check_manifest_entry("character_commander")),
    ("清单无官方 CDN 域名", check_manifest_no_official_domain),
    ("精确资源包 asset_particlesother", check_bundle_file("asset_particlesother", "exact")),
    ("精确资源包 asset_shader", check_bundle_file("asset_shader", "exact")),
    ("精确资源包 resource_avglanguage", check_bundle_file("resource_avglanguage", "exact")),
    ("精确资源包 asset_textlpatch", check_bundle_file("asset_textlpatch", "exact")),
    ("精确资源包 asset_texttable", check_bundle_file("asset_texttable", "exact")),
    ("精确资源包 asset_textes", check_bundle_file("asset_textes", "exact")),
    ("精确资源包 resource_spine", check_bundle_file("resource_spine", "exact")),
    ("精确资源包 character_commander", check_bundle_file("character_commander", "exact")),
    ("resname别名资源包 asset_particlesother", check_bundle_file("asset_particlesother", "resname")),
    ("resname别名资源包 asset_shader", check_bundle_file("asset_shader", "resname")),
    ("resname别名资源包 resource_avglanguage", check_bundle_file("resource_avglanguage", "resname")),
    ("resname别名资源包 asset_textlpatch", check_bundle_file("asset_textlpatch", "resname")),
    ("resname别名资源包 asset_texttable", check_bundle_file("asset_texttable", "resname")),
    ("resname别名资源包 asset_textes", check_bundle_file("asset_textes", "resname")),
    ("resname别名资源包 resource_spine", check_bundle_file("resource_spine", "resname")),
    ("resname别名资源包 character_commander", check_bundle_file("character_commander", "resname")),
    ("make_assets.CODE_EXTRA 精确内容", check_make_assets_code_extra),
    ("make_assets want/code_want/私密过滤", check_make_assets_filters),
    ("make_assets 脱敏/mail 模板规则", check_make_assets_clean_rules),
    ("Payload.java CODE_EXTRA 与 make_assets 一致", check_payload_code_extra_matches),
    ("APK 存在", check_apk_exists),
    ("APK 内无 .dat/.part（音频不进包）", check_apk_no_audio_dat),
    ("APK 含 audio_dat/audio_index 模块", check_apk_audio_code_present),
    ("source assets 与 APK 内嵌资产同源", check_source_assets_same_as_apk),
    ("APK server.zip ResConfigLocal 与本地一致", check_server_zip_resconfig),
    ("APK server.zip 无 android3060 条目", check_server_zip_no_android3060),
    ("APK server.zip 无私密/玩家残留", check_server_zip_no_private_files),
    ("APK server.zip certs 与 launcher 证书契约", check_server_zip_certs_and_launcher),
    ("APK server.zip mail.json 空白模板", check_server_zip_mail_template),
    ("APK server.zip 含 handlers_impl/social.py", check_server_zip_social_py),
    ("APK server.zip 数据与代码脱敏可复现", check_clean_data_reproducible),
    ("APK server.zip 全条目无敏感串", check_server_zip_no_banned_strings),
    ("APK server-code.zip ResConfigLocal 与本地一致", check_code_zip_resconfig),
    ("APK server-code.zip 精确名+resname别名资源包", check_code_zip_bundles),
    ("APK server-code.zip 条目白名单", check_code_zip_allowed_entries),
    ("APK server-code.zip 代码与仓库脱敏源码一致", check_code_zip_py_freshness),
    ("APK server-code.zip 全条目无敏感串", check_code_zip_no_banned_strings),
    ("make_assets 索引生成契约", check_code_extra_index_contract),
    ("code-extra-index.json 与 server-code.zip 字节一致", check_code_extra_index_asset),
    ("APK 内 code-extra-index.json 与 source 同源", check_apk_code_extra_index),
    ("Payload.java 资源包自愈行为契约", check_payload_self_heal_contract),
    ("AdminActivity 拉取后调用自愈修复", check_admin_activity_repairs_after_fetch),
    ("APK 新鲜度（不早于最新源码）", check_apk_freshness),
    ("APK 与 .tmp/relfix 产物一致", check_apk_copy_consistent),
    ("build_clean_apk.py 构建链路契约", check_build_clean_apk_contract),
]


def main():
    passed = 0
    failed = 0
    for name, fn in CHECKS:
        try:
            detail = fn()
            print("PASS %s%s" % (name, (" | " + detail) if detail else ""))
            passed += 1
        except Exception as exc:  # noqa: BLE001
            print("FAIL %s | %s" % (name, exc))
            failed += 1
    print("---- 结果：%d PASS, %d FAIL ----" % (passed, failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
