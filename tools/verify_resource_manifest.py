"""资源清单 / 资源包 / 干净 APK 产物一致性验收（2026-12-17 修订）。

用法：
    python -X utf8 -I tools/verify_resource_manifest.py
    python -X utf8 -I tools/verify_resource_manifest.py --manifest-only  # 外置清单和实体，不验 APK

退出码 0 = 全部 PASS；非 0 = 存在 FAIL。每项检查打印一行 PASS/FAIL。
覆盖：
  * 清单 190333（版本表支持 190307/190324/190325/190326/190332 只读核对）：回环 resUrl /
    空 resHttpsUrl / 条目数 / 8 个受审资源包字段与 resname；
  * 按版本核对 986/987/989 条音频 bytes 行（fileInABC=0、fileHash/fileHashs[0]/sizeCompress/
    sizeOriginal 与确定性 .dat + 裸音频文件严格自洽），audio_index 一致；
  * 8 个受审 bundle 的 15 个 exact/resname AB 文件 + 2 个证书（本地与 APK 内 sha256/size）；
  * make_assets / Payload.java CODE_EXTRA 精确一致（24 项）与过滤/脱敏规则；
  * 干净 APK：certs 白名单 + launcher GF_CERT/GF_KEY 契约、两档内置种子、
    全条目敏感串扫描、source assets 与 APK 内嵌资产同源、server-code 代码新鲜度；
  * 递归私钥块扫描：整个 APK 顶层条目 + 所有内嵌 zip 容器（server.zip /
    server-code.zip / app.imy 及其嵌套 zip）逐成员扫描 PEM 私钥标记，
    唯一允许路径是 server.zip / server-code.zip 直接携带的 certs/server.key
    （本地服务端运行必需的本地叶子密钥）；
  * 新增资源包只外置下载、不进 APK（不许出现 data/theme_icons/、loginbg_*.jpg，
    banner_*.jpg 只允许 PR #2 合并前宿主就有的历史文件）。
"""
import argparse
import binascii
import hashlib
from contextlib import contextmanager
from shutil import copyfileobj
import importlib
import importlib.util
import inspect
import io
import json
import os
import re
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.error
import zipfile
import zlib
from http.client import HTTPMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# The build driver invokes this entry without -B. In particular, loading the
# pure audio helpers must not create server/__pycache__ on the host.
sys.dont_write_bytecode = True
ROOT = Path(__file__).absolute().parent.parent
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
V022_APK_COPY = ROOT / ".tmp" / "v022-candidate" / "app-debug.apk"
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
from repo_test_temp import repo_test_temp  # noqa: E402
from test_copy_runtime import enter_copy, require_copy_module  # noqa: E402
from test_isolation import linked, plain_path, require_isolated_root  # noqa: E402
from make_test_isolation import snapshot  # noqa: E402

EXPECTED_VISON = "190333"
EXPECTED_URL = "http://127.0.0.1:8080/moltxxxxxx/android3060/"
EXPECTED_HTTPS_URL = ""
EXPECTED_BASE_LEN = 3175
EXPECTED_ADD_LEN = 3146
EXPECTED_AUDIO_ROWS = {
    "190307": 986,
    "190324": 986,
    "190325": 989,
    "190326": 989,
    "190332": 987,
    EXPECTED_VISON: 987,
}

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
        "fileHash": "E8-65-92-9D-51-4C-68-B4-43-97-67-FF-7D-E4-E6-75-8D-88-67-39",
        "sizeCompress": 1567674,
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
    # 2026-12-19 覆盖安装自愈：旧设备上的 server.crt 不随 *.py 更新，
    # 覆盖安装后客户端会「无法获取服务器列表」，两份 leaf 证书必须进 CODE_EXTRA。
    | {"certs/server.crt", "certs/server.key"}
    | set(EXACT_RELS.values()) | set(ALIAS_RELS)
)

OFFICIAL_DOMAIN = b"gf-cn.cdn.sunborngame.com"
BANNED_STRINGS = ["2184747", "水木艚泥"]
BANNED_BYTES = [s.encode("utf-8") for s in BANNED_STRINGS]

# v0.2.4 首充 6 元档页面两图原件：server.zip 必须收录。
# 首次安装随整包解压；覆盖升级（ready 后不再整包解压）由
# Payload.ensureRechargeArt 从 APK 内 server.zip 补装，再由
# event_control.ensure_recharge_art 生成带摘要前缀的新 URL 文件。
RECHARGE_ART_EXPECTED = {
    "data/cdn/recharge_20180330.png":
        "f7c095ccaf5142ed07d1de46cc731ef45a949a6993fceba33e24f6ab8352c39d",
    "data/cdn/934d99ca5ea269c0_draw_210630001.png":
        "1d19313d1cb0e6847fa8cc0043751558ef36089bc5a1e4435b13d4031c8fe01f",
}

# 2026-12-16：server.zip 只允许随包下发由客户端信任 CA（molt_ca.pem）签发的
# 本地 leaf（certs/server.crt / certs/server.key，CA:FALSE + SAN 127.0.0.1）。
# CA 私钥 certs/molt_ca.key（及 molt_ca.pem / leaf2.key / server.orig.key /
# *.csr / *.srl / *.bak）绝不得进入公开 APK。
CLEAN_CERTS = {
    "certs/server.crt",
    "certs/server.key",
}
CLEAN_PLAYER_FILES = {"content/player/products.json"}
BUILTIN_SEED_PREFIX = ".builtin-seeds/"
BUILTIN_SEED_EXPECTED = {
    BUILTIN_SEED_PREFIX + "new.seed.zip": (
        187659, "6e03a5b95815cb9ae25717762aa579bc9523f830c10bef6e878e3bfb74ce5d11", 30),
    BUILTIN_SEED_PREFIX + "legacy.seed.zip": (
        2052599, "1dbed584dc533842c11670a5f2a4d99ea6757ab17b443e9772ad4496a919f404", 0),
}
SEED_L1, SEED_MAIL, SEED_FRIENDS = (
    "content/player/l1.json", "content/player/mail.json", "data/friends.json")
BUILTIN_SEED_MEMBERS = {SEED_L1, SEED_MAIL, SEED_FRIENDS}
PRIVATE_SLOT_COMPONENTS = {
    ".account-slots", ".active-account", ".seed-installing", ".seed-stage",
    "backup", "backup_uploads", "saves", "import.tmp", "_bak_android",
}
BANNED_SERVER_ZIP_PATHS = {
    *BUILTIN_SEED_MEMBERS,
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


@contextmanager
def _open_asset_zip(asset_name):
    # 内嵌包需要随机访问；分块落临时文件，不把两个大包一起常驻内存。
    (ROOT / '.tmp').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=ROOT / '.tmp') as tmp:
        with zipfile.ZipFile(APK) as outer, outer.open(asset_name) as src:
            copyfileobj(src, tmp, 1 << 20)
        tmp.seek(0)
        with zipfile.ZipFile(tmp) as inner:
            yield inner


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


def check_active_lua_pair_publication():
    """Interrupt a real pair replacement; the asset build must fail closed."""
    from contextlib import redirect_stdout
    from unittest.mock import patch as mock
    import patch_active_lua as pack

    assets = load_make_assets()
    old = pack.read_candidate_pair(pack.ACTIVE_BUNDLE, pack.SHELL, pack.BACKUP_DIR)
    pack.install_pr3_lua_targets()
    expected_targets = {
        'assets/resources/dabao/luapatch/3010/appstorelog.lua.txt',
        'assets/resources/dabao/luapatch/3010/passbuypassboxcontroller.lua.txt',
        'assets/resources/dabao/luapatch/3020/commoncombatsettlementcontroller.lua.txt',
        'assets/resources/dabao/luapatch/3060/commonaudiocontroller.lua.txt',
        'assets/resources/dabao/luapatch/3070/webcameramanager.lua.txt',
        'assets/resources/dabao/luapatch/collaboration/va11/'
        'cafegunmemoirlistcontroller.lua.txt',
        'assets/resources/dabao/luapatch/3060/connectioncontroller.lua.txt',
        'assets/resources/dabao/luapatch/3010/gundata.lua.txt',
    }
    expected_added = {t['container'] for t in pack.ADDED_TARGETS}
    if ({t['container'].lower() for t in pack.TARGETS} != expected_targets
            or len(pack.TARGETS) != len(expected_targets)):
        raise AssertionError('PR #3/PR5 安装路径未覆盖全部显式 TARGETS')
    if (len(pack.ADDED_TARGETS) != 2
            or {t['path_id'] for t in pack.ADDED_TARGETS} != {1580001, 1580002}):
        raise AssertionError('图鉴新增目标对象号/数量异常')
    installed_loader = pack.load_source
    _, gd_sample = installed_loader('docs/patches/damage24_wip.lua')
    if b'__AVAILABLE__' in gd_sample or b'local available=' not in gd_sample:
        raise AssertionError('PR #3 GunData 安装路径未完成 __AVAILABLE__ 替换')
    with tempfile.TemporaryDirectory(dir=ROOT / '.tmp') as td:
        src = Path(td) / 'server'
        seed_root = Path(td) / 'seeds'
        seed_root.mkdir()
        fixture_seeds = {
            'new.seed.zip': (397, '24e914f271804c8d3913cb758cfe189519e056eef616d48a76674d5e23e13422'),
            'legacy.seed.zip': (400, 'fef7e3709cd94cf9e62e562e5499456ad8f8fb0df4ae95a87095478f483b63f3'),
        }
        fixture_bytes = {}
        for name in fixture_seeds:
            with zipfile.ZipFile(seed_root / name, 'x') as z:
                state = json.dumps({'fixture': name.split('.')[0]}, separators=(',', ':')).encode('utf-8')
                for member, data in ((SEED_L1, state), (SEED_MAIL, b'[]'), (SEED_FRIENDS, b'[]')):
                    info = zipfile.ZipInfo(member)
                    info.create_system = 0  # Match the pinned ZIP bytes on every host.
                    z.writestr(info, data)
            fixture_bytes[BUILTIN_SEED_PREFIX + name] = (seed_root / name).read_bytes()
        cdn = src / 'data/cdn'
        bundle = cdn / 'android3060' / pack.ACTIVE_BUNDLE.name
        manifest, backup = cdn / 'ResConfigLocal', cdn / '_bak_android'
        bundle.parent.mkdir(parents=True)
        bundle.write_bytes(old[0])
        manifest.write_bytes(old[1])
        real_write = pack.atomic_publish
        old_version = pack.verify_pair(bundle.name, *old)

        class Interrupted(BaseException):
            pass

        def changed_source(rel):
            path, data = installed_loader(rel)
            if rel == 'docs/patches/pass_buy_3010.lua':
                data += b'\n-- isolated publication fixture\n'
            if rel in ('docs/patches/connection_3060.lua',
                       'docs/patches/damage24_wip.lua'):
                data += b'\n-- pr3 publication fixture\n'
            return path, data

        interrupted = False

        def interrupt(path, data, **kwargs):
            nonlocal interrupted
            if path == manifest or (interrupted and path == bundle):
                interrupted = True
                raise Interrupted('before replacing manifest or rolling back bundle')
            real_write(path, data, **kwargs)

        def rejected(call, expected):
            try:
                call()
            except ValueError as exc:
                if str(exc) != expected:
                    raise
            else:
                raise AssertionError('生成候选时错误接受未提交或不匹配的 Lua 包/清单')

        args = type('PatchArgs', (), {'dry': False, 'target': None})()
        out_dir = Path(td) / 'blocked-output'
        with mock.multiple(pack, ACTIVE_BUNDLE=bundle, SHELL=manifest, CDN=cdn,
                           BACKUP_DIR=backup, load_source=changed_source), \
                mock.multiple(assets, SRC=str(src), ASSETS=str(out_dir), ASSETS_ROOT=str(out_dir),
                              OUT=str(out_dir / 'server.zip'), CODE_OUT=str(out_dir / 'server-code.zip'),
                              INDEX_OUT=str(out_dir / 'code-extra-index.json'),
                              SEED_ROOT=seed_root, SEEDS=fixture_seeds), \
                mock.object(pack, 'log'), redirect_stdout(io.StringIO()):
            if assets.capture_builtin_seeds() != fixture_bytes:
                raise AssertionError('未能读回两份合成内置种子')
            if list(assets.capture_active_lua_pair().values()) != list(old):
                raise AssertionError('旧完整代无法读回')
            with pack.pair_writer(backup), mock.object(pack, 'atomic_publish', interrupt):
                try:
                    pack.patch_bundle(args)
                except Interrupted:
                    pass
                else:
                    raise AssertionError('未注入替换中断')
            if not (backup / pack.PAIR_PENDING).is_file() or manifest.read_bytes() != old[1]:
                raise AssertionError('未保留待恢复事务')
            rejected(assets.main, 'Lua 包/清单事务未完成；禁止生成候选，'
                     '请先运行 patch_active_lua.py --recover-pair')
            if out_dir.exists():
                raise AssertionError('未提交事务已经生成候选输出')
            # Confirm that a mismatch is refused independently of the marker.
            pending = backup / pack.PAIR_PENDING
            parked = pending.with_suffix('.parked')
            pending.rename(parked)
            try:
                rejected(assets.capture_active_lua_pair, '活跃 Lua 包与清单不属于同一代')
            finally:
                parked.rename(pending)
            with pack.pair_writer(backup):
                if not pack.recover_pair(bundle, manifest, backup):
                    raise AssertionError('无法恢复上一完整代')
                if list(assets.capture_active_lua_pair().values()) != list(old):
                    raise AssertionError('回滚后不等于上一完整代')

                fail_once = True

                def fail_manifest_once(path, data, **kwargs):
                    nonlocal fail_once
                    if path == manifest and fail_once:
                        fail_once = False
                        raise OSError('fixture: manifest replacement failed')
                    real_write(path, data, **kwargs)

                with mock.object(pack, 'atomic_publish', fail_manifest_once):
                    try:
                        pack.patch_bundle(args)
                    except OSError as exc:
                        if str(exc) != 'fixture: manifest replacement failed':
                            raise
                    else:
                        raise AssertionError('替换失败没有报告给调用者')
                if tuple(assets.capture_active_lua_pair().values()) != old:
                    raise AssertionError('单次替换失败没有自动恢复旧对')
                pack.patch_bundle(args)
            captured = assets.capture_active_lua_pair()
            new = tuple(captured.values())
            if new[0] == old[0] or int(pack.verify_pair(bundle.name, *new)) != int(old_version) + 1:
                raise AssertionError('同名新代没有成功生成或未递增版本')
            new_env = pack.UnityPy.load(new[0])
            new_cont = pack.find_container_map(new_env)
            new_assets = {o.path_id: o for o in new_env.objects
                          if o.type.name == 'TextAsset'}
            if not (expected_targets | {'assets/resources/dabao/luapatch/patchlist.lua.txt'}
                    | expected_added <= set(new_cont)):
                raise AssertionError('发布目标容器（含两项图鉴）未全部存在')
            if len(new_cont) != 622 or len(new_assets) != 622:
                raise AssertionError('重建后置容器/TextAsset 数不是 622')

            def new_text(container):
                obj = new_assets.get(new_cont[container])
                if obj is None:
                    raise AssertionError('发布目标不是 TextAsset: %s' % container)
                plain = pack.plain_from_raw(bytes(pack.read_text_raw(obj.read())))
                return plain.decode('utf-8')

            if '-- pr3 publication fixture' not in new_text(
                    'assets/resources/dabao/luapatch/3060/connectioncontroller.lua.txt'):
                raise AssertionError('发布路径未替换 ConnectionController')
            gd_new = new_text('assets/resources/dabao/luapatch/3010/gundata.lua.txt')
            if ('__AVAILABLE__' in gd_new
                    or '-- pr3 publication fixture' not in gd_new):
                raise AssertionError('发布路径未替换 GunData 或占位符残留')
            if '-- isolated publication fixture' not in new_text(
                    'assets/resources/dabao/luapatch/3010/passbuypassboxcontroller.lua.txt'):
                raise AssertionError('既有 TARGETS 发布路径被破坏')
            for spec in pack.ADDED_TARGETS:
                added_text = new_text(spec['container'])
                if pack.sha256_hex(added_text.encode('utf-8')) != spec['sha256']:
                    raise AssertionError('图鉴发布内容与固定摘要不符: %s' % spec['container'])
            pl_new = new_text('assets/resources/dabao/luapatch/patchlist.lua.txt')
            for spec in pack.ADDED_TARGETS:
                if ('table.insert(patch3060, "%s");' % spec['logical']) not in pl_new:
                    raise AssertionError('PatchList 未挂载图鉴 %s' % spec['logical'])
            if pack.PATCHLIST_AVGPIC_NEEDLE in pl_new:
                raise AssertionError('PatchList 仍保留旧 AVGPic 挂载行')
            # A subsequent update cannot change either ZIP's captured resources.
            bundle.write_bytes(old[0])
            manifest.write_bytes(old[1])
            for accept, name in ((assets.want, 'server.zip'), (assets.code_want, 'server-code.zip')):
                dest = Path(td) / name
                assets.build_zip(accept, str(dest), name, captured=captured)
                with zipfile.ZipFile(dest) as z:
                    if set(z.namelist()) != {key for key in captured if accept(key)}:
                        raise AssertionError('候选 ZIP 资源白名单变化')
                    for key in z.namelist():
                        if z.read(key) != captured[key]:
                            raise AssertionError('候选 ZIP 没有使用同一代捕获字节')
    return ('替换失败自动回滚；回滚再中断时阻断生成并可恢复；'
            '8 个替换目标（含 PR #3 安装路径）+ 2 项新增图鉴旧对、新对均能读回；'
            '两个 ZIP 使用同一代')


def check_audio_cleanup_bundle(*, section_output=None):
    import patch_active_lua as patch
    bundle = patch.ACTIVE_BUNDLE
    _, sc, lists = load_manifest()
    _, row = patch.find_manifest_entry(lists)
    digest = sha1_dashed(bundle)
    size = bundle.stat().st_size
    if (sc['resVison'] != EXPECTED_VISON or row['fileHash'] != digest
            or row['fileHashs'] != [digest] or row['crc'] != 0
            or row['sizeOriginal'] != size or row['sizeCompress'] != size):
        raise AssertionError('活跃 Lua bundle 与清单不一致')
    env = patch.UnityPy.load(str(bundle))
    pid = patch.find_container_map(env)['assets/resources/dabao/luapatch/3060/commonaudiocontroller.lua.txt']
    assets = [o for o in env.objects if o.type.name == 'TextAsset']
    if len(assets) != 622:
        raise AssertionError('TextAsset 数量异常')
    asset = next(o for o in assets if o.path_id == pid).read()
    text = patch.plain_from_raw(bytes(patch.read_text_raw(asset))).decode('utf-8')
    _, cleanup = text.split('-- >>> gf audio stale cleanup begin')
    for token in ('gf_audio_stale_cleanup_v022_sized987', '@UTF', 'CRID', 'io.open(',
                  "if pos == 0 and (block == '@UTF' or block == 'CRID') then\n"
                  '                if size ~= expected then return nil end\n                return false\n            end',
                  "pcall(scan, dir .. name .. '.bytes', sizes[count])", 'pcall(inspect, f, expected)',
                  'pcall(os.remove, path)', 'block ~= zeros', 'assert(#block == n)',
                  'not called or not deleted', 'failed == 0', '/Android/New/',
                  "dir .. name .. '.bytes'", 'Battle.acb', 'P90.acb', 'Agent_buhuo.usm',
                  'capture0.usm'):
        if token not in cleanup:
            raise AssertionError('音频迁移缺少 ' + token)
    names = re.search(r'local names = \[=\[\n(.*?)\n\]=\]', cleanup, re.S)[1].splitlines()
    seed = json.loads((TOOLS / 'audio_seed_rows.json').read_text('utf-8'))
    if (len(seed) != 987 or len(names) != 987 or len(set(names)) != 987
            or set(names) != {r['fileName'] for r in seed}
            or not all(re.fullmatch(r'[\w &()-]+\.(acb|usm)', n) for n in names)):
        raise AssertionError('音频迁移静态名单不符')
    sizes = re.search(r'local sizes = \{([0-9,\s]+)\}', cleanup)[1]
    lengths = [int(n) for n in sizes.strip().rstrip(',').split(',')]
    expected_sizes = {r['fileName']: r['sizeOriginal'] for r in seed}
    if (len(lengths) != len(names) or dict(zip(names, lengths)) != expected_sizes
            or expected_sizes != {r['fileName']: r['sizeOriginal'] for r in lists['bytes']}):
        raise AssertionError('音频迁移长度与种子或活跃清单不一致')
    template = (TOOLS / '_lua_new/commonaudio_pcall.lua').read_text('utf-8')
    section = template.split('-- >>> gf audio stale cleanup begin')[1]
    expected = section.replace('__GF_AUDIO_SEED_NAMES__', '\n'.join(r['fileName'] for r in seed))
    if cleanup.rstrip() != expected.rstrip():
        raise AssertionError('活跃清理逻辑与展开后的 Lua 模板不一致')
    for token in ('readOK, value, readErr, readCode', 'readErr == nil and readCode == nil',
                  'done:close()', 'out:close() and wrote and value', 'assert(os.rename(tmp, marker))'):
        if token not in cleanup:
            raise AssertionError('音频完成标记缺少检查: ' + token)
    patchlist = patch.find_container_map(env)['assets/resources/dabao/luapatch/patchlist.lua.txt']
    pl = next(o for o in assets if o.path_id == patchlist).read()
    mounted = patch.plain_from_raw(bytes(patch.read_text_raw(pl))).decode('utf-8')
    table = re.search(r'(?m)^patch3060\s*=\s*\{([^}]*)\}', mounted)
    if not table or not re.search(r'(?m)^\s*"3060/CommonAudioController"\s*,', table[1]):
        raise AssertionError('patch3060 未挂载 CommonAudioController')
    from lupa.lua53 import LuaRuntime
    vm = LuaRuntime(register_eval=False, register_builtins=False)
    names = vm.execute("""
assert(_VERSION == 'Lua 5.3')
local env = {table=table, print=function() end,
             CS={UnityEngine={GameObject={Find=function() end}}}}
assert(load(..., "@PatchList", "t", env))()
return env.patch3060
""", mounted.encode('utf-8'))
    active = list(names.values())
    if len(active) != 52 or len(set(active)) != 52:
        raise AssertionError('patch3060 活跃脚本应为 52 项唯一，实际 %d/%d'
                             % (len(active), len(set(active))))
    for logical in ('3060/IllustratedBookData', '3060/IllustratedBook506'):
        if logical not in active:
            raise AssertionError('patch3060 未挂载 %s' % logical)
        cpath = 'assets/resources/dabao/luapatch/' + logical.lower() + '.lua.txt'
        if cpath not in patch.find_container_map(env):
            raise AssertionError('活跃包缺少图鉴容器 %s' % cpath)
    if '3050/AVGPicController' in active:
        raise AssertionError('旧 AVGPic 不应计入 52 项活跃清单')
    # 可将已校验片段单独输出给 tools/test_audio_cleanup.lua 的 stdin。
    if section_output is not None:
        section_output.write(cleanup.split('-- <<< gf audio stale cleanup end')[0])
    return '622 TextAssets, 987 unique names, 52 unique active scripts, mounted cleanup matches source'


def check_audio_cleanup_model():
    from unittest.mock import patch

    def scan(path):
        try:
            try:
                stream = path.open('rb')
            except FileNotFoundError:
                return 'missing'
            with stream:
                length = stream.seek(0, 2)
                stream.seek(0)
                pos = 0
                while pos < length:
                    n = min(length - pos, 65536 if pos else 4)
                    data = stream.read(n)
                    if len(data) != n:
                        return 'retry'
                    if pos == 0 and data in (b'@UTF', b'CRID'):
                        return 'valid'
                    if any(data):
                        return 'retry'
                    pos += n
                if stream.read(1) or stream.seek(0, 2) != length:
                    return 'retry'
            path.unlink()
            return 'removed'
        except OSError:
            return 'retry'

    with tempfile.TemporaryDirectory(dir=ROOT / '.tmp') as td:
        target = Path(td) / 'Battle.acb.bytes'
        bare = Path(td) / 'Battle.acb'
        bare.write_bytes(b'\0')
        for data, expected in [(b'', 'removed'), (bytes(70000), 'removed'),
                               (b'@UTFxx', 'valid'), (b'CRIDxx', 'valid'),
                               (b'?', 'retry'), (bytes(70000) + b'x', 'retry')]:
            target.write_bytes(data)
            if (scan(target) != expected or target.exists() != (expected != 'removed')
                    or (target.exists() and target.read_bytes() != data)):
                raise AssertionError('清理模型误判: ' + expected)
        target.write_bytes(bytes(8))
        for method in ('open', 'unlink'):
            with patch.object(Path, method, side_effect=PermissionError):
                if scan(target) != 'retry':
                    raise AssertionError(method + ' 失败未重试')
        with patch.object(Path, 'open') as opened:
            stream = opened.return_value
            stream.seek.return_value = 8
            for error in (OSError, None):
                stream.read.side_effect = error
                stream.read.return_value = b'\0'
                if scan(target) != 'retry':
                    raise AssertionError('读取异常或短读未重试')
        if target.read_bytes() != bytes(8) or bare.read_bytes() != b'\0':
            raise AssertionError('清理模型误删')

        marker = Path(td) / 'cleanup.done'
        tmp = Path(td) / 'cleanup.done.tmp'
        other = Path(td) / 'P90.acb.bytes'

        def migrate():
            try:
                try:
                    done = marker.open('rb')
                except FileNotFoundError:
                    done = None
                if done is not None:
                    with done:
                        value = done.read(4)
                    if value == b'done':
                        return 'cached'
                results = [scan(path) for path in (target, other)]
                if 'retry' in results:
                    return 'retry'
                with tmp.open('wb') as out:
                    if out.write(b'done') != 4:
                        return 'retry'
                tmp.replace(marker)
                return 'done'
            except OSError:
                return 'retry'

        for magic in (b'@UTF', b'CRID'):
            for offset in (4, 65540):
                data = bytes(offset) + magic
                other.write_bytes(data)
                if (migrate() != 'retry' or other.read_bytes() != data
                        or marker.exists() or tmp.exists()):
                    raise AssertionError(f'非首块魔数误判为文件头: {magic!r} @{offset}')
        target.write_bytes(bytes(8))
        other.write_bytes(b'?')
        if migrate() != 'retry' or target.exists() or marker.exists() or other.read_bytes() != b'?':
            raise AssertionError('部分失败不能发布完成标记')
        other.write_bytes(b'')
        marker.write_bytes(b'')
        real_open = Path.open
        from unittest.mock import MagicMock
        for failure in ('read', 'read_close', 'write', 'write_close', 'rename'):
            stream = MagicMock()
            stream.__enter__.return_value = stream
            stream.__exit__.return_value = False
            stream.read.return_value = b'done'
            stream.write.return_value = 4
            if failure.endswith('_close'):
                stream.__exit__.side_effect = OSError
            elif failure != 'rename':
                getattr(stream, failure).side_effect = OSError
            def failing_open(path, mode):
                if (failure.startswith('read') and path == marker or
                        failure.startswith('write') and path == tmp):
                    return stream
                return real_open(path, mode)
            other.write_bytes(b'')
            with patch.object(Path, 'open', failing_open), patch.object(Path, 'replace', side_effect=OSError) as publish:
                if migrate() != 'retry' or publish.call_count != int(failure == 'rename'):
                    raise AssertionError('标记失败误发布: ' + failure)
            if marker.read_bytes() != b'' or other.exists() != failure.startswith('read'):
                raise AssertionError('标记失败后的文件状态错误: ' + failure)
        other.write_bytes(b'')
        if migrate() != 'done' or marker.read_bytes() != b'done' or other.exists() or tmp.exists():
            raise AssertionError('整轮重试未成功')
        other.write_bytes(b'')
        if migrate() != 'cached' or not other.exists():
            raise AssertionError('已有标记未跳过扫描')
        return 'scan, partial retry, marker I/O, atomic publish, cached'


def check_manifest_vison():
    _, sc, _ = load_manifest()
    if sc["resVison"] not in EXPECTED_AUDIO_ROWS:
        raise AssertionError("未核准的 resVison=%r" % sc["resVison"])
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


def _expected_entry(name):
    """外置版本沿用 190307 文件名，仅替换已复核的语言包与 Lua 包摘要和大小。"""
    _, sc, _ = load_manifest()
    version = sc["resVison"]
    entry = EXPECTED_ENTRIES[name]
    if version == "190307":
        if name == "asset_textlpatch":
            return dict(entry, sizeCompress=1241206,
                        fileHash="76-83-2C-8F-B2-0D-7D-F0-80-25-CF-09-98-F9-21-D0-D3-4C-B2-08")
        return entry
    if version in ("190324", "190325", "190326"):
        if name == "resource_avglanguage":
            return dict(entry, sizeCompress=904690,
                        fileHash="5A-93-55-7E-F8-73-C3-7B-A5-7B-3C-D7-35-90-B5-78-D2-E2-95-61")
        if name == "asset_textlpatch":
            if version == "190326":
                return dict(entry, sizeCompress=1570252,
                            fileHash="CD-0C-75-C2-FE-E7-98-51-CF-5A-00-53-BB-34-6E-C3-A8-80-35-68")
            if version == "190324":
                return dict(entry, sizeCompress=1276149,
                            fileHash="CF-6C-EE-CD-31-C5-55-A5-BF-D9-FD-94-14-54-91-2A-C6-C2-18-D5")
            # 同号未分发候选，旧清单只接受各自的 Lua，不能混搭。
            snapshot = sha256_file(MANIFEST)
            if snapshot == "4d4fe1753dc7e998727c22c2e331d1e8c835a8dfc30e48d7eef05f0afdd24a07":  # 剧情与人形资源基线
                return dict(entry, sizeCompress=1278315,
                            fileHash="32-9F-61-16-4E-B6-1B-62-EE-01-5E-90-99-FF-A5-83-20-29-F2-06")
            if snapshot == "b470155e828abce9ee3566dc806d92d3bde5c5b8a3417f0851c29c85903cb8d6":  # 动态立绘基础包
                return dict(entry, sizeCompress=1280825,
                            fileHash="0F-B3-8D-2E-C5-5D-18-DB-1E-32-95-85-55-3C-16-82-45-5D-53-E7")
            if snapshot == "221cc2f7b97f8efa9772a320cfbe90df94cf1ac7993bb86a3262a94507d93a91":  # 动态立绘补全包
                return dict(entry, sizeCompress=1281931,
                            fileHash="7B-B9-5E-60-61-8C-2E-D3-F4-B8-72-6B-6A-FA-5E-2E-47-00-C9-92")
            return dict(entry, sizeCompress=1324721,
                        fileHash="43-53-72-1A-88-E3-D3-AB-C3-C0-0D-C7-3D-4A-56-A5-83-BE-98-48")
    return entry


def check_manifest_entry(name):
    def run():
        _, _, lists = load_manifest()
        hits = [(lst, it) for lst in ("Base", "Add") for it in lists[lst]
                if it["assetBundleName"] == name]
        if len(hits) != 1:
            raise AssertionError("清单中 %s 条目数期望 1，实际 %d"
                                 % (name, len(hits)))
        lst, it = hits[0]
        exp = _expected_entry(name)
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
    _, sc, lists = load_manifest()
    rows = lists["bytes"]
    version = sc["resVison"]
    expected = EXPECTED_AUDIO_ROWS.get(version)
    if expected is None or len(rows) != expected:
        raise AssertionError("resVison=%s，bytes 行数 %d != %s"
                             % (version, len(rows), expected))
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
    return "%d 行 fileInABC=0、fileName/resname 无重复（扩展名 %s）" % (len(rows), exts)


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
    return ("%d 行：.dat size/sha1==清单、zip 两个条目均为真实音频且摘要匹配、"
            "裸文件 size/sha1 匹配" % len(rows))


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
    return ("audio_index %d 条与清单 fileName/sizeOriginal/fileHash/"
            "datSha1/datSize 精确一致" % len(idx))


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
    rows = _audio_rows()
    if not isinstance(seed, list) or len(seed) != len(rows):
        raise AssertionError("audio_seed_rows.json 应为 %d 行数组" % len(rows))
    for entry, row in zip(seed, rows):
        if any(entry[k] != row[k] for k in ("fileName", "resname", "sizeOriginal", "fileHash")):
            raise AssertionError("种子与清单不一致：%s" % row["fileName"])
        hashes = row["fileHashs"]
        if not hashes or hashes[1:] != [h for h in entry["fileHashsOfficial"] if h != hashes[0]]:
            raise AssertionError("种子与清单摘要尾部不一致：%s" % row["fileName"])
    return "audio_dat 导出 generate/deflate_zeros；零流可解；种子 %d 行逐项一致" % len(seed)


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
    if "_AUDIO_FILES[name] = identity" not in helper:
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
    if ("files, aliases = _ANDROID_SNAPSHOT[:2]" not in helper
            or "files.get(aliases.get(resname))" not in helper):
        raise AssertionError("_serve_audio_dat 未对裸文件做去重别名回退")
    # 流式输出：不得把整份 .dat f.read() 后整块写出。PR5 gfserver 使用已打开
    # 的句柄 + 预期大小调用支持 Range 的 _serve_local_file。
    if "def _serve_local_file" not in src:
        raise AssertionError("缺少流式下发 _serve_local_file")
    if ("self._serve_local_file(stream, label, android_resume=True, expected_size=size)"
            not in body):
        raise AssertionError("serve_android_file 热更包未走支持 Range 的流式下发")
    if "data = f.read()" in helper:
        raise AssertionError("_serve_audio_dat 仍整份读取 .dat")
    return ("serve_android_file .dat 先分支 → 每名锁内 校验/别名回退/生成/替换 → "
            "流式下发；索引未命中即 404")


_GFSERVER_MOD = None


def load_gfserver_module():
    """导入副本的真实 Handler，不启动服务。"""
    root = require_isolated_root(ROOT)
    enter_copy(root)
    global _GFSERVER_MOD
    if _GFSERVER_MOD is None:
        module = importlib.import_module('gfserver')
        require_copy_module(root, 'gfserver', module)
        _GFSERVER_MOD = module
    else:
        require_copy_module(root, 'gfserver', _GFSERVER_MOD)
    return _GFSERVER_MOD


class _StubHandler:
    """最小 Handler 替身：只提供 _send/_serve_local_file 需要的槽位。

    使用与 BaseHTTPRequestHandler 相同的 HTTPMessage 表示空请求头，
    保留 Keep-Alive 所需的 get() 和 Range 所需的 get_all() 语义。
    发送出去的响应头另记在 sent_headers。
    """

    def __init__(self):
        self.wfile = io.BytesIO()
        self.code = None
        self.headers = HTTPMessage()
        self.sent_headers = []
        self.request_version = "HTTP/1.1"
        self.close_connection = False

    def send_response(self, code):
        self.code = code

    def send_header(self, k, v):
        self.sent_headers.append((k, v))

    def endheaders(self):
        pass

    def end_headers(self):
        pass


def _install_stub_methods(stub, h):
    stub._send = h._send.__get__(stub, type(stub))
    stub._keep_alive_now = h._keep_alive_now.__get__(stub, type(stub))
    stub._send_connection_headers = h._send_connection_headers.__get__(
        stub, type(stub))
    stub._serve_local_file = h._serve_local_file.__get__(stub, type(stub))
    stub._serve_audio_dat = h._serve_audio_dat.__get__(stub, type(stub))
    stub._serve_android_file = h.serve_android_file.__get__(stub, type(stub))
    return stub


class _GfGlobals:
    """保存/恢复 gfserver 的全局索引状态，避免污染其它检查。"""

    NAMES = ("ANDROID_DIR", "_ANDROID_FILES", "_ANDROID_KEYS", "_ANDROID_STAMP",
             "_AUDIO_INDEX", "_DEDUP_ALIAS", "_CONTENT_KEYS", "REQUEST_LOG",
             "_ANDROID_SNAPSHOT", "_ANDROID_BUCKETS", "_ANDROID_LOOKUP_CACHE",
             "_ANDROID_MISSES", "_ANDROID_MISS_UNTIL", "_ANDROID_CONTENT_KEYS",
             "_AUDIO_FILES")

    def __init__(self, scratch):
        self.scratch = Path(scratch)

    def __enter__(self):
        self.mod = load_gfserver_module()
        self.saved = {n: getattr(self.mod, n) for n in self.NAMES}
        # Exercise real logging too, but never append to the host request log.
        self.mod.REQUEST_LOG = str(self.scratch / 'requests.log')
        self.mod._ANDROID_MISSES = set()
        self.mod._DEDUP_ALIAS = {}
        self.mod._AUDIO_FILES = {}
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
        with _GfGlobals(td) as g:
            g.ANDROID_DIR = td
            g.refresh_android_index(force=True)
            g._AUDIO_INDEX = {resname: (fn, size_orig, row["fileHash"],
                                        dat_sha, dat_size)}
            results = []
            lock = threading.Lock()

            # Guard and bind on this thread before workers create/rename .part files.
            stubs = [_install_stub_methods(_StubHandler(), g.Handler) for _ in range(8)]

            def worker(stub):
                try:
                    stub._serve_audio_dat(name)
                    body = stub.wfile.getvalue()
                    with lock:
                        results.append((stub.code, len(body),
                                        _dat_digest(body) if body else ""))
                except Exception as exc:   # noqa: BLE001
                    with lock:
                        results.append(("EXC", repr(exc), ""))

            threads = [threading.Thread(target=worker, args=(stub,)) for stub in stubs]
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
        with _GfGlobals(td) as g:
            g.ANDROID_DIR = td
            g._DEDUP_ALIAS = {resname: keeper}     # 裸 resname 已删
            g.refresh_android_index(force=True)
            g._AUDIO_INDEX = {resname: (fn, size_orig, row["fileHash"],
                                        dat_sha, dat_size)}
            stub = _install_stub_methods(_StubHandler(), g.Handler)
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
        with _GfGlobals(td) as g:
            g.ANDROID_DIR = td
            g.refresh_android_index(force=True)
            g._AUDIO_INDEX = {}                 # 模拟 audio_index 导入失败
            stub = _install_stub_methods(_StubHandler(), g.Handler)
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
        exp = _expected_entry(name)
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
    return "精确等于 %d 项（清单/开关/5 个只读JSON + 2 个证书 + %d 个精确与resname资源包文件）" % (
        len(actual), len(actual) - 9)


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
    fixtures = {"content/player/synthetic.py", ".account-slots/new/synthetic.py",
                "nested/.ACCOUNT-SLOTS/legacy/synthetic.py", "backup/synthetic.py",
                "data/backup_uploads/synthetic.py", "import.tmp/synthetic.py",
                ".seed-stage/synthetic.py", ".active-account", ".seed-installing",
                "nested/.builtin-seeds/synthetic.py", "nested/synthetic.gfsave.zip"}
    for rel in sorted(set(PRIVATE_SOURCE_PATHS) | fixtures | BUILTIN_SEED_EXPECTED.keys()):
        if ma.want(rel) or ma.code_want(rel):
            problems.append("两个包均应拒绝源路径 %s（私密/运行时/种子/违规证书）" % rel)
    if set(ma.CLEAN_PLAYER_FILES) != CLEAN_PLAYER_FILES:
        problems.append("make_assets 玩家白名单应仅包含 products.json")
    for rel in CLEAN_PLAYER_FILES:
        if not ma.want(rel) or ma.code_want(rel):
            problems.append("%s 只能进入 server.zip" % rel)
    # 2026-12-19 覆盖安装自愈：两份 leaf 证书也必须进代码包（否则旧设备
    # 覆盖安装后仍是旧 server.crt，客户端「无法获取服务器列表」）。
    for rel in ("certs/server.crt", "certs/server.key"):
        if not ma.want(rel):
            problems.append("want(%s) 应 True（证书覆盖安装自愈）" % rel)
        if not ma.code_want(rel):
            problems.append("code_want(%s) 应 True（证书覆盖安装自愈）" % rel)
    if problems:
        raise AssertionError("；".join(problems))
    return ("所有 canonical 精确包/resname 别名被 server.zip 拒绝、code 包放行；"
            "server.crt/server.key 进代码包；私密/CA 私钥证书全部拒绝")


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


# ---------------------------------------------------------------- 递归私钥扫描
# 2026-12-20 用户定案：整个 APK 递归扫描私钥块（含 app.imy 与内嵌 zip）。
# 唯一允许出现私钥标记的成员是 server.zip / server-code.zip 直接携带的
# certs/server.key（本地服务端运行必需的本地叶子密钥，见 CLEAN_CERTS）；
# 其余任何路径（含 app.imy 内 *.py / launcher.py 与嵌套 zip）命中即 FAIL。
PRIVATE_KEY_MARKERS = (
    b"-----BEGIN PRIVATE KEY-----",
    b"-----BEGIN RSA PRIVATE KEY-----",
    b"-----BEGIN EC PRIVATE KEY-----",
    b"-----BEGIN DSA PRIVATE KEY-----",
    b"-----BEGIN OPENSSH PRIVATE KEY-----",
    b"-----BEGIN ENCRYPTED PRIVATE KEY-----",
    b"-----BEGIN PGP PRIVATE KEY BLOCK-----",
)
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
# APK 顶层条目名 -> 报告用简称；只有这两处直接成员里允许 certs/server.key。
_PRIVATE_KEY_ALLOWED_CONTAINERS = {
    "assets/server.zip": "server.zip",
    "assets/server-code.zip": "server-code.zip",
}
_PRIVATE_KEY_ALLOWED_MEMBER = "certs/server.key"
_NESTED_ZIP_MAX_BYTES = 64 * 1024 * 1024
_NESTED_ZIP_MAX_DEPTH = 4


def _looks_like_zip_name(name):
    return name.lower().endswith((".zip", ".imy"))


def _has_zip_magic(head):
    return any(head.startswith(magic) for magic in _ZIP_MAGICS)


def _private_key_marker_in_stream(fp, head=b"", chunk_size=1 << 20):
    """流式扫描输入字节中的 PEM 私钥标记；跨 chunk 用 max_len-1 尾串拼接。"""
    overlap = max(len(m) for m in PRIVATE_KEY_MARKERS) - 1
    tail = b""
    pending = head
    while True:
        chunk = fp.read(chunk_size)
        if not chunk and not pending:
            return None
        buf = tail + pending + chunk
        pending = b""
        # 所有标记都含 "PRIVATE KEY"；先做一次快速预检，命中再逐个确认。
        if b"PRIVATE KEY" in buf:
            for marker in PRIVATE_KEY_MARKERS:
                if marker in buf:
                    return marker
        if not chunk:
            return None
        tail = buf[-overlap:]


def _stream_to_temp(fp, head, temp_dir):
    """把已打开流（含已读 head）写入临时文件；失败时自行清理。"""
    fd, path = tempfile.mkstemp(prefix="gf_privscan_", suffix=".zip",
                                dir=temp_dir)
    try:
        with os.fdopen(fd, "wb") as dst:
            if head:
                dst.write(head)
            while True:
                chunk = fp.read(1 << 20)
                if not chunk:
                    break
                dst.write(chunk)
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    return path


def check_apk_no_private_keys():
    """整个 APK 顶层 + 内嵌 zip 容器递归扫描 PEM 私钥标记。

    运行内存受控：server.zip/server-code.zip（各约 170MB 未压缩）逐条流式拷贝到
    tempfile 临时目录再 zipfile 打开，每次只用一份临时文件，并在 finally /
    TemporaryDirectory 退出时删除。损坏/伪装 zip 退回按普通字节扫标记。
    2026-12-21 复核：识别为 zip 但嵌套深度达到上限（第 5 层）或未压缩大小
    超过 64MB 上限的成员不再静默按压缩字节流扫描，而是 fail-closed 直接
    FAIL 并报告「存在未检查容器」（避免 deflate 压缩成员里的私钥标记不可见）。
    """
    if not APK.is_file():
        raise AssertionError(
            "APK 不存在，请先构建：python -X utf8 -I tools/build_clean_apk.py"
            "（期望 %s）" % APK)
    counter = {"files": 0, "containers": 0}
    allowed_hits = []

    def record_hit(label, marker, allowed):
        marker_name = marker.decode("ascii")
        if allowed:
            item = (label, marker_name)
            if item not in allowed_hits:
                allowed_hits.append(item)
            return
        raise AssertionError(
            "APK 内发现私钥标记：路径 %s（标记 %s）；只允许 server.zip / "
            "server-code.zip 的 certs/server.key" % (label, marker_name))

    def walk_zip(zf, container_label, depth, allow_certs_key, temp_dir):
        for info in zf.infolist():
            name = info.filename
            if info.is_dir() or name.endswith("/"):
                continue
            member_label = container_label + "!" + name
            allow_member = (allow_certs_key and depth == 0
                            and name == _PRIVATE_KEY_ALLOWED_MEMBER)
            with zf.open(info) as fp:
                head = fp.read(4)
                is_zip = (_looks_like_zip_name(name) or _has_zip_magic(head))
                if is_zip:
                    # 2026-12-21 复核：识别为 zip 却因深度/大小上限无法解包时
                    # 必须 fail-closed（不得对压缩字节流静默扫描后 PASS）。
                    if depth >= _NESTED_ZIP_MAX_DEPTH:
                        raise AssertionError(
                            "APK 内嵌 zip 容器 %s 嵌套深度达到上限"
                            "（depth=%d，上限 %d）：存在未检查容器，拒绝静默"
                            "降级为压缩字节扫描"
                            % (member_label, depth, _NESTED_ZIP_MAX_DEPTH))
                    if info.file_size > _NESTED_ZIP_MAX_BYTES:
                        raise AssertionError(
                            "APK 内嵌 zip 容器 %s 未压缩大小 %d B 超过上限"
                            "（%d B）：存在未检查容器，拒绝静默降级为压缩"
                            "字节扫描"
                            % (member_label, info.file_size,
                               _NESTED_ZIP_MAX_BYTES))
                if not is_zip:
                    marker = _private_key_marker_in_stream(fp, head)
                    counter["files"] += 1
                    if marker:
                        record_hit(member_label, marker, allow_member)
                    continue
                # 嵌套 zip 成员：流式落临时文件后再尝试打开，不整块读入内存。
                tmp_path = _stream_to_temp(fp, head, temp_dir)
            try:
                try:
                    inner = zipfile.ZipFile(tmp_path)
                except (zipfile.BadZipFile, OSError, EOFError, zlib.error):
                    # 损坏/伪装 zip 按普通字节扫标记。
                    with open(tmp_path, "rb") as raw:
                        marker = _private_key_marker_in_stream(raw)
                    counter["files"] += 1
                    if marker:
                        record_hit(member_label, marker, allow_member)
                else:
                    with inner:
                        counter["containers"] += 1
                        walk_zip(inner, member_label, depth + 1, False,
                                 temp_dir)
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    with tempfile.TemporaryDirectory(prefix="gf_privscan_") as temp_dir:
        with zipfile.ZipFile(APK) as outer:
            for info in outer.infolist():
                name = info.filename
                if info.is_dir() or name.endswith("/"):
                    continue
                known_container = name in _PRIVATE_KEY_ALLOWED_CONTAINERS
                label = _PRIVATE_KEY_ALLOWED_CONTAINERS.get(name, name)
                with outer.open(info) as fp:
                    head = fp.read(4)
                    is_zip = (_looks_like_zip_name(name)
                              or _has_zip_magic(head))
                    if not is_zip:
                        marker = _private_key_marker_in_stream(fp, head)
                        counter["files"] += 1
                        if marker:
                            raise AssertionError(
                                "APK 顶层条目 %s 含私钥标记 %s；只允许 "
                                "server.zip / server-code.zip 的 certs/server.key"
                                % (name, marker.decode("ascii")))
                        continue
                    tmp_path = _stream_to_temp(fp, head, temp_dir)
                try:
                    try:
                        inner = zipfile.ZipFile(tmp_path)
                    except (zipfile.BadZipFile, OSError, EOFError, zlib.error):
                        with open(tmp_path, "rb") as raw:
                            marker = _private_key_marker_in_stream(raw)
                        counter["files"] += 1
                        if marker:
                            raise AssertionError(
                                "APK 顶层条目 %s（损坏/伪装 zip，按普通字节）"
                                "含私钥标记 %s；只允许 server.zip / "
                                "server-code.zip 的 certs/server.key"
                                % (name, marker.decode("ascii")))
                    else:
                        with inner:
                            counter["containers"] += 1
                            walk_zip(inner, label, 0, known_container,
                                     temp_dir)
                finally:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    hits_text = ", ".join("%s(%s)" % (path, marker)
                          for path, marker in allowed_hits) or "无"
    return ("递归扫描 %d 个内嵌/顶层文件（另 %d 个 zip 容器）；"
            "私钥标记仅命中 %s" % (counter["files"], counter["containers"],
                                   hits_text))


def check_private_key_scan_container_limits_fail_closed():
    """合成 APK 回归：嵌套 zip 深度/大小超过上限必须 fail-closed。

    2026-12-21 复核：旧实现对深度>=4 或未压缩大小>64MB 的嵌套 zip 成员
    静默退回压缩字节流扫描（deflate 里的 PEM 不可见 → PASS 且不提示未检查
    容器）。这里在仓库 .tmp 内构造 3 个合成 APK 验证：
      · 深嵌套 server.zip!top.zip!layer0.zip!layer1.zip!layer2.zip!
        layer3.zip!evil.py → FAIL 且报「未检查容器/嵌套深度」；
      · server.zip!big_inner.zip（未压缩 >64MB，内含 deflate 压缩的
        evil.py 私钥）→ FAIL 且报「未检查容器/超过上限」；
      · 正常小嵌套 server.zip!inner.zip!evil.py → 递归命中私钥 FAIL。
    """
    payload = (b"-----BEGIN PRIVATE KEY-----\n"
               b"MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQC7\n"
               b"-----END PRIVATE KEY-----\n")

    def safe_path(td, name):
        if (not name or os.path.basename(name) != name
                or name in (".", "..") or "/" in name or "\\" in name):
            raise AssertionError("非法临时文件名：%r" % (name,))
        root = Path(td).resolve()
        full = (root / name).resolve()
        if root != full.parent:
            raise AssertionError("临时文件越界：%r" % (name,))
        return full

    def zip_bytes(members):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in members:
                z.writestr(name, data)
        return buf.getvalue()

    def expect_fail(apk_path, tokens, label):
        global APK
        saved = APK
        APK = apk_path
        try:
            try:
                detail = check_apk_no_private_keys()
            except AssertionError as exc:
                msg = str(exc)
                for token in tokens:
                    if token not in msg:
                        raise AssertionError(
                            "%s 失败信息缺少 %r：%s" % (label, token, msg))
                return msg
            raise AssertionError(
                "%s 应 fail-closed 但返回 PASS：%s" % (label, detail))
        finally:
            APK = saved

    with tempfile.TemporaryDirectory(prefix="gf_privscan_limits_") as td:
        # 1) 深嵌套：第 5 层嵌套 zip 成员（depth=4）必须 FAIL。
        blob = zip_bytes([("evil.py", payload)])           # layer3.zip
        for member_name in ("layer3.zip", "layer2.zip", "layer1.zip",
                            "layer0.zip", "top.zip"):
            blob = zip_bytes([(member_name, blob)])
        # blob 现为 server.zip（内含 top.zip!layer0.zip!...!layer3.zip!evil.py）
        deep_apk = safe_path(td, "deep.apk")
        deep_apk.write_bytes(zip_bytes([("assets/server.zip", blob)]))
        deep_msg = expect_fail(
            deep_apk, ("未检查容器", "嵌套深度", "layer3.zip"),
            "深嵌套合成 APK")
        # 2) 未压缩 >64MB 的嵌套 zip 必须 FAIL（先写到临时文件，不整块入内存）。
        big_inner = safe_path(td, "big_inner.zip")
        chunk = b"\x00" * (1 << 20)
        with zipfile.ZipFile(big_inner, "w") as z:
            z.writestr("evil.py", payload,
                       compress_type=zipfile.ZIP_DEFLATED)
            with z.open("padding.bin", "w") as pad:
                for _ in range(65):      # 65 MiB padding → >64 MiB
                    pad.write(chunk)
        big_server = safe_path(td, "big_server.zip")
        with zipfile.ZipFile(big_server, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(big_inner, "big_inner.zip")
        big_apk = safe_path(td, "big.apk")
        with zipfile.ZipFile(big_apk, "w") as z:
            z.write(big_server, "assets/server.zip")
        big_msg = expect_fail(
            big_apk, ("未检查容器", "超过上限", "big_inner.zip"),
            ">64MB 嵌套 zip 合成 APK")
        # 3) 正常小嵌套 zip 内 evil.py：递归必须命中私钥标记。
        inner = zip_bytes([("evil.py", payload)])
        small_blob = zip_bytes([("inner.zip", inner)])
        small_apk = safe_path(td, "small.apk")
        small_apk.write_bytes(zip_bytes([("assets/server.zip", small_blob)]))
        small_msg = expect_fail(
            small_apk, ("发现私钥标记", "server.zip!inner.zip!evil.py"),
            "小嵌套 evil.py 合成 APK")
    return ("深嵌套 FAIL（%s）；>64MB FAIL（%s）；小嵌套命中 FAIL（%s）"
            % (deep_msg.split("：")[0], big_msg.split("：")[0],
               small_msg.split("：")[0]))


def check_apk_no_audio_dat():
    """APK 内不得含 .dat（音频按需由设备端生成，不随包膨胀）。"""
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
        path = ASSETS_DIR / asset
        name = 'assets/' + asset
        with zipfile.ZipFile(APK) as z, path.open('rb') as src, z.open(name) as embedded:
            while True:
                block = src.read(1 << 20)
                if block != embedded.read(1 << 20):
                    problems.append('%s source sha256=%s != APK sha256=%s'
                                    % (asset, sha256_file(path)[:16], zip_sha256(z, name)[:16]))
                    break
                if not block:
                    break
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


def check_server_zip_recharge_art():
    missing, bad = [], []
    with _open_asset_zip("assets/server.zip") as z:
        names = set(z.namelist())
        for rel, digest in sorted(RECHARGE_ART_EXPECTED.items()):
            if rel not in names:
                missing.append(rel)
                continue
            got = hashlib.sha256(z.read(rel)).hexdigest()
            if got != digest:
                bad.append((rel, got))
    if missing or bad:
        raise AssertionError(
            "server.zip 首充两图缺失=%r 摘要不符=%r" % (missing, bad))
    return "server.zip 含首充两图原件（sha256 与 _RECHARGE_ART 一致，新装/覆盖升级可用）"


def check_server_zip_no_android3060():
    with _open_asset_zip("assets/server.zip") as z:
        bad = [n for n in z.namelist() if "android3060" in n.split("/")]
        if bad:
            raise AssertionError("server.zip 含 android3060 条目：%s" % bad[:5])
    return "无 data/cdn/android3060/ 条目"


def _release_path_parts(name):
    return name.replace("\\", "/").rstrip("/").casefold().split("/")


def _is_builtin_seed_path(parts):
    return (".builtin-seeds" in parts or parts[-1].endswith(".seed.zip"))


def _is_private_payload_path(parts):
    name = parts[-1]
    return (bool(PRIVATE_SLOT_COMPONENTS.intersection(parts))
            or "/".join(parts) in BANNED_SERVER_ZIP_PATHS
            or name.endswith((".bak", ".orig", ".gfsave.zip"))
            or any(mark in name for mark in (".bak_", ".pre_", "_bak", ".changes.log")))


def _check_payload_private_paths(z, *, full):
    player, seeds = [], []
    for entry in z.infolist():
        parts = _release_path_parts(entry.filename)
        if any(part in ("", ".", "..") or ":" in part for part in parts):
            raise AssertionError("载荷包含非法条目路径")
        if _is_private_payload_path(parts):
            raise AssertionError("载荷包含活动档、私密状态或备份")
        if parts[:2] == ["content", "player"]:
            player.append(entry.filename)
        if _is_builtin_seed_path(parts):
            seeds.append(entry.filename)
    expected_player = CLEAN_PLAYER_FILES if full else set()
    expected_seeds = BUILTIN_SEED_EXPECTED if full else {}
    if sorted(player) != sorted(expected_player):
        raise AssertionError("顶层 content/player 条目不符合载荷白名单")
    if sorted(seeds) != sorted(expected_seeds):
        raise AssertionError("内置种子载荷路径、数量或归属错误")


def check_server_zip_no_private_files():
    for name, full in (("server.zip", True), ("server-code.zip", False)):
        with _open_asset_zip("assets/" + name) as z:
            _check_payload_private_paths(z, full=full)
    return "两个包均无活动档、运行时槽或备份；完整包顶层 player 仅 products，种子各一次"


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


def _check_builtin_seed_pair(z):
    owners = set()
    for rel, (size, digest, mail_count) in BUILTIN_SEED_EXPECTED.items():
        if z.namelist().count(rel) != 1 or z.getinfo(rel).file_size != size:
            raise AssertionError("内置种子数量或长度不符合发布固定值")
        with z.open(rel) as fh:
            data = fh.read(size + 1)
        if len(data) != size or sha256_bytes(data) != digest:
            raise AssertionError("内置种子摘要不符合发布固定值")
        with zipfile.ZipFile(io.BytesIO(data)) as seed:
            members = seed.infolist()
            if (len(members) != len(BUILTIN_SEED_MEMBERS)
                    or {m.filename for m in members} != BUILTIN_SEED_MEMBERS
                    or sum(m.file_size for m in members) > 8 * 1024 * 1024):
                raise AssertionError("内置种子 ZIP 成员或大小不符")
            try:
                state, mail, friends = (json.loads(seed.read(name))
                                        for name in (SEED_L1, SEED_MAIL, SEED_FRIENDS))
            except (UnicodeError, ValueError, zipfile.BadZipFile):
                raise AssertionError("内置种子内的数据不是有效 JSON 或 CRC 失败") from None
        if friends != [] or not isinstance(state, dict) or state.get('friend_with_user_info') != []:
            raise AssertionError("内置种子含好友关系或玩家状态格式不符")
        profile = state.get('user_info')
        guns, missions = state.get('gun_with_user_info'), state.get('mission_with_user_info')
        if not isinstance(profile, dict) or not isinstance(guns, list) or not isinstance(missions, list):
            raise AssertionError("内置种子玩家状态缺少必需结构")
        owner = profile.get('id')
        if not isinstance(owner, str) or not owner or owner in owners or state.get('_mail_attachment_pending'):
            raise AssertionError("内置种子帐号不独立或含待收附件状态")
        owners.add(owner)
        new = rel == BUILTIN_SEED_PREFIX + 'new.seed.zip'
        wins = [row.get('win_counter') if isinstance(row, dict) else None for row in missions]
        if (not missions or not all(isinstance(w, str) and w.isascii() and w.isdecimal() for w in wins)
                or len(guns) != (3 if new else 361)
                or sum(int(w) > 0 for w in wins) != (0 if new else 1732)
                or (new and (profile.get('lv'), profile.get('experience')) != ('1', '0'))
                or (not new and profile.get('sign') != '')):
            raise AssertionError("内置新号初始进度或旧示例进度不符")
        if (not isinstance(mail, list) or len(mail) != mail_count
                or any(not isinstance(row, dict) or row.get('code') != ''
                       or row.get('if_read') != '0' or row.get('if_received') != '0'
                       or type(row.get('if_locked')) is not int or row['if_locked'] != 0
                       or (row.get('user_id'), row.get('type')) not in ((owner, '14'), ('0', '6'))
                       for row in mail)
                or (new and sum(row['user_id'] == owner for row in mail) != 1)):
            raise AssertionError("内置种子邮件数量、归属或初始状态不符")


def check_server_zip_mail_template():
    with _open_asset_zip("assets/server.zip") as z:
        _check_builtin_seed_pair(z)
    return "两档长度、SHA256 与 ZIP 三成员固定；新号 30 封 code 清空，旧号 0 封，好友皆空"


def check_server_zip_social_py():
    with _open_asset_zip("assets/server.zip") as z:
        if "handlers_impl/social.py" not in z.namelist():
            raise AssertionError("server.zip 缺少 handlers_impl/social.py")
    return "handlers_impl/social.py 存在"


def check_clean_data_reproducible():
    ma = load_make_assets()
    problems = []
    with _open_asset_zip("assets/server.zip") as z:
        _check_payload_private_paths(z, full=True)
        names = set(z.namelist())
        rel = "samples/samples.json"
        if rel not in names:
            problems.append("server.zip 缺少 %s" % rel)
        elif z.read(rel) != ma.clean_bytes(rel, (SERVER / rel).read_bytes()):
            problems.append("%s 与 make_assets.clean_bytes(仓库源) 不一致" % rel)
        # server.zip 里的 *.py 也必须是脱敏后的当前源码；不从活动档取输入。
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
    return "samples/samples.json 与包内全部 .py 均可由当前源码脱敏复现；未读取活动档"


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
        for name in sorted(EXPECTED_ENTRIES):
            meta = _expected_entry(name)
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
            dirs[:] = [d for d in dirs if d != "__pycache__"
                       and d.casefold() not in PRIVATE_SLOT_COMPONENTS
                       and d.casefold() != '.builtin-seeds']
            for f in files:
                if not f.endswith(".py"):
                    continue
                rel = os.path.relpath(os.path.join(root, f), str(SERVER))
                rel = rel.replace(os.sep, '/')
                parts = _release_path_parts(rel)
                if (parts[:2] != ["content", "player"] and not _is_private_payload_path(parts)
                        and not _is_builtin_seed_path(parts)):
                    repo_py.add(rel)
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
    # 首充两图升级补装：ready 分支必须调用，且按摘要从 server.zip 原子补装。
    ensure_body = java_method_body(code, "ensure")
    if "ensureRechargeArt(" not in ensure_body:
        raise AssertionError("Payload.ensure ready 分支未调用 ensureRechargeArt")
    recharge_body = java_method_body(code, "ensureRechargeArt")
    for token in ("RECHARGE_ART_PATHS", "RECHARGE_ART_SHA256",
                  "getAssets().open(ASSET)", "ZipInputStream", "sha256File(",
                  "ATOMIC_MOVE", "REPLACE_EXISTING", "deleteTree("):
        if token not in recharge_body:
            raise AssertionError("ensureRechargeArt 缺少关键行为：%s" % token)
    return ("索引+sha256 校验、按需解包原子修复、索引失败全量兜底、"
            "sha 相同不提前 return、旧名残留删除、ready 升级首充两图补装均在代码路径中")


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
    # 2026-12-20 复核（G）：python 源目录下全部 *.py 与 java 源目录下全部 *.java
    # （含 fetch_resources.py / AutoUpdate.java / MainActivity.java / PyRuntime.java）
    # 都纳入源码集合，改了任何一份不重建 APK 都会失败。
    required += sorted(PY_DIR.glob("*.py"))
    required += sorted(JAVA_DIR.glob("*.java"))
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
    # 除 mtime 外还逐字节比 APK Python 载荷与当前源码（mtime 被保留/回拨也能抓到）
    py_sources = sorted(PY_DIR.glob("*.py"))
    with zipfile.ZipFile(APK) as outer:
        data = outer.read("assets/chaquopy/app.imy")
    with zipfile.ZipFile(io.BytesIO(data)) as inner:
        for src in py_sources:
            try:
                got = inner.read(src.name)
            except KeyError:
                raise AssertionError("APK Python 载荷缺少 %s" % src.name)
            if got != src.read_bytes():
                raise AssertionError(
                    "APK Python 载荷 %s 与源文件字节不一致（改了源码未重建 APK）"
                    % src.name)
    return "APK mtime 不早于最新源码（%s）；app.imy 内 %d 个 .py 与源码字节一致" % (
        newest_path.name, len(py_sources))


def check_apk_copy_consistent(*, candidate_v022=False):
    if not APK.is_file():
        raise AssertionError("APK 不存在：%s" % APK)
    apk_copy = V022_APK_COPY if candidate_v022 else APK_COPY
    rel = apk_copy.relative_to(ROOT).as_posix()
    if candidate_v022:
        try:
            info = plain_path(apk_copy)
        except FileNotFoundError as exc:
            raise AssertionError("候选 APK 副本不存在：%s" % rel) from exc
        if not stat.S_ISREG(info.st_mode):
            raise AssertionError("候选 APK 副本不是普通文件：%s" % rel)
    elif not apk_copy.is_file():
        return "异地副本不存在，仅校验构建产物"
    h1 = sha256_file(APK)
    h2 = sha256_file(apk_copy)
    if h1 != h2:
        raise AssertionError(
            "%s 与构建产物不一致：%s != %s" % (rel, h2, h1))
    return "APK 与 %s sha256 一致 (%s...)" % (rel, h1[:16])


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
    if ".mimosa" not in src:
        raise AssertionError("build_clean_apk.py 未在构建前清理 python 源目录的 .mimosa")
    return ("先 make_assets 再 clean assembleDebug，并复制到 .tmp/relfix/app-debug.apk；"
            "构建前清理 __pycache__ 与 .mimosa")


# ---------------------------------------------------------------- 增量包不进 APK
# 用户硬规则（2026-12-19）：新增资源包一律外置下载，不得打进服务端 APK。
# 这三项检查每次构建都会跑，防止有人把 190307 增量图片铺回打包源或加放行规则。

# PR #2 合并前宿主 server/data/cdn 就有的历史 banner（不是增量包带来的）。
# 注意：任务说明里写的是 4 个，但实测宿主第一层现有 11 个历史 banner；
# 其中 4 个同时也在增量包里。判据取「宿主既有白名单」，既满足增量包 4 个，
# 也不把 2026-10 就存在的另外 7 个误判为泄漏。
HOST_LEGACY_BANNERS = frozenset((
    "banner_Halloween2016_re1.jpg",
    "banner_Halloween2017_re1.jpg",
    "banner_Halloween2018_re1.jpg",
    "banner_Halloween2019_re1.jpg",
    "banner_Halloween2020_re1.jpg",
    "banner_Halloween2021_re.jpg",
    "banner_HalloweenV2022_re.jpg",
    "banner_HalloweenV2023_re.jpg",
    "banner_LetterV2025_re.jpg",
    "banner_LostWorldV2024_re.jpg",
    "banner_WitchV2024_re.jpg",
))

# 增量包会带来的 banner 总数（诊断白名单覆盖面时用；不参与断言）。
_EXTRA_PACK_BANNER_TOTAL = 84


def _cdn_first_layer(name):
    """data/cdn/ 第一层条目返回文件名，否则 None（子目录/其他前缀不算）。"""
    prefix = "data/cdn/"
    if not name.startswith(prefix):
        return None
    rest = name[len(prefix):]
    if "/" in rest:
        return None
    return rest


def check_apk_no_extra_pack_media():
    problems = []
    for asset, allow_banners in (("assets/server.zip", True),
                                 ("assets/server-code.zip", False)):
        with _open_asset_zip(asset) as z:
            names = z.namelist()
        themes = [n for n in names if n.startswith("data/theme_icons/")]
        if themes:
            problems.append("%s 含 data/theme_icons/：%s" % (asset, themes[:3]))
        loginbg = []
        banners = []
        for n in names:
            leaf = _cdn_first_layer(n)
            if leaf is None:
                continue
            low = leaf.lower()
            if low.startswith("loginbg") and low.endswith(".jpg"):
                loginbg.append(leaf)
            elif leaf.startswith("banner_") and low.endswith(".jpg"):
                banners.append(leaf)
        if loginbg:
            problems.append("%s 含 data/cdn/loginbg_*.jpg：%s"
                            % (asset, loginbg[:3]))
        if not allow_banners and banners:
            problems.append("%s 不应含 banner_*.jpg：%s" % (asset, banners[:3]))
        extra_banners = sorted(set(banners) - HOST_LEGACY_BANNERS)
        if extra_banners:
            problems.append("%s 含增量包 banner（非宿主历史文件）：%s"
                            % (asset, extra_banners[:3]))
    theme_dir = SERVER / "data" / "theme_icons"
    if theme_dir.exists():
        problems.append("宿主 %s 存在（增量图片被铺进打包源）" % theme_dir)
    if problems:
        raise AssertionError("；".join(problems))
    return ("server.zip/server-code.zip 无 data/theme_icons/、无 loginbg_*.jpg，"
            "banner_*.jpg 只含 %d 个宿主历史文件" % len(HOST_LEGACY_BANNERS))


def check_make_assets_no_extra_pack_rules():
    problems = []
    for label, path in (("make_assets.py", MAKE_ASSETS),
                        ("Payload.java", PAYLOAD_JAVA)):
        text = path.read_text(encoding="utf-8")
        for needle in ("theme_icons", "loginbg", "banner_"):
            if needle in text:
                problems.append("%s 出现 %r（疑似加了放行增量图片的规则）"
                                % (label, needle))
    ma = load_make_assets()
    if len(ma.CODE_EXTRA) != 24:
        problems.append("CODE_EXTRA 应为 24 项，实际 %d 项" % len(ma.CODE_EXTRA))
    if problems:
        raise AssertionError("；".join(problems))
    return ("make_assets/Payload 无 theme_icons/loginbg/banner_ 放行规则；"
            "CODE_EXTRA 仍 24 项")


def _load_fetch_resources_android():
    path = PY_DIR / "fetch_resources.py"
    spec = importlib.util.spec_from_file_location(
        "gf_fetch_resources_verify", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_fetch_resources_tools():
    path = TOOLS / "fetch_resources.py"
    spec = importlib.util.spec_from_file_location(
        "gf_fetch_resources_verify_tools", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _python_func_body(src, name):
    """按缩进截取顶层函数体（只用于判定调用顺序，不做完整解析）。"""
    lines = src.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith("def %s(" % name):
            start = i
            break
    if start is None:
        raise AssertionError("源码里找不到 def %s" % name)
    body = []
    for line in lines[start + 1:]:
        if line.strip() and not line.startswith((" ", "\t")):
            break
        body.append(line)
    return "\n".join(body)


def check_fetch_base_installed_guard():
    """第三轮新增：基础卷「已装」判定不能把解压到一半的设备误判成已装。"""
    fr = _load_fetch_resources_android()
    tools_fr = _load_fetch_resources_tools()
    problems = []
    for label, mod in (("android", fr), ("tools", tools_fr)):
        for fn in ("base_ok_mark", "base_volume_id", "pending_base_parts",
                   "base_installed"):
            if not hasattr(mod, fn):
                problems.append("%s 版 fetch_resources 缺少 %s" % (label, fn))
    if problems:
        raise AssertionError("；".join(problems))
    params = list(inspect.signature(fr.run).parameters)

    # run() 参数顺序：前 7 个位置参数，最后一个是 log
    want = ["base_url", "dest", "allow_local", "keep_parts", "prefix",
            "proxy", "force_base", "log"]
    if params[:7] != want[:7] or params[-1] != "log":
        raise AssertionError("run 参数顺序不对：%r" % (params,))
    params_tools = list(inspect.signature(tools_fr.run).parameters)
    if params_tools[:7] != want[:7] or params_tools[-1] != "log":
        raise AssertionError("tools 版 run 参数顺序不对：%r" % (params_tools,))

    # 完成标记只在基础卷解压成功之后写，且用 os.replace 原子生效
    src = (PY_DIR / "fetch_resources.py").read_text(encoding="utf-8")
    run_body = _python_func_body(src, "run")
    ext = run_body.find("_extract_volumes(base_parts")
    write = run_body.find("write_base_ok(")
    if ext < 0 or write < 0 or write < ext:
        raise AssertionError("run() 的 write_base_ok 不在 _extract_volumes(基础卷) 之后")
    wb = _python_func_body(src, "write_base_ok")
    if "os.replace(" not in wb or ".tmp" not in wb:
        raise AssertionError("write_base_ok 未先写 .tmp 再 os.replace")

    discard = lambda *a, **k: None  # noqa: E731
    names = ["res-android3060-part-aa", "res-android3060-part-ab"]
    sums = {names[0]: "a" * 64, names[1]: "b" * 64}
    mark_id = fr.base_volume_id(names, sums)
    if mark_id != "%s  %s\n%s  %s\n" % (sums[names[0]], names[0],
                                        sums[names[1]], names[1]):
        raise AssertionError("base_volume_id 格式不符：%r" % mark_id)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        dest = root / "data" / "cdn" / "android3060"
        work = root / "data" / "cdn" / "android3060.dl"
        dest.mkdir(parents=True)
        work.mkdir(parents=True)
        mark = fr.base_ok_mark(dest)
        if mark != (root / "data" / "cdn" / "android3060.base-ok"):
            raise AssertionError("base_ok_mark 路径不对：%s" % mark)

        # (g) 空目录、无标记
        if fr.base_installed(dest, work, names, sums, False, discard) != (False, "absent"):
            raise AssertionError("空目录应 (False, absent)")

        # (c) 无标记、.ab 够数
        for i in range(fr.INSTALLED_AB_MIN):
            (dest / ("%05d.ab" % i)).write_bytes(b"")
        if fr.base_installed(dest, work, names, sums, False, discard) != (True, "count"):
            raise AssertionError("无标记但 .ab 够数应 (True, count)")

        # (d) 同上但缓存里有残留基础分卷
        part = work / "res-android3060-part-aa.part"
        part.write_bytes(b"")
        if fr.base_installed(dest, work, names, sums, False, discard) != (False, "pending"):
            raise AssertionError("缓存残留基础分卷应 (False, pending)")
        part.unlink()

        # (b) 完成标记一致
        mark.write_text(mark_id, encoding="utf-8")
        if fr.base_installed(dest, work, names, sums, False, discard) != (True, "mark"):
            raise AssertionError("标记一致应 (True, mark)")

        # (f) 强制重下
        if fr.base_installed(dest, work, names, sums, True, discard) != (False, "force"):
            raise AssertionError("force_base 应 (False, force)")

        # (e) 标记是另一组卷
        mark.write_text(fr.base_volume_id(["res-android3060-part-aa"], sums),
                        encoding="utf-8")
        if fr.base_installed(dest, work, names, sums, False, discard) != (False, "stale"):
            raise AssertionError("标记卷集不一致应 (False, stale)")
    return ("base_installed 覆盖 mark/count/pending/stale/force/absent 六种判据；"
            "run 参数 7 位置 + log；完成标记在基础卷解压后用 os.replace 写入")


def check_fetch_extra_member_whitelist():
    fr = _load_fetch_resources_android()
    tools_fr = _load_fetch_resources_tools()
    if not hasattr(fr, "extra_member_allowed"):
        raise AssertionError("fetch_resources 缺少 extra_member_allowed")
    must_true = ["data/theme_icons/02_0.png", "data/cdn/banner_3znq_s.jpg",
                 "data/cdn/loginbg_2016_cube.jpg", "data/procurement_themes.json",
                 "data", "data/cdn"]
    must_false = ["data/friends.json", "data/daily_quest_state.json",
                  "gfserver.py", "data/cdn/x.py",
                  "data/cdn/android3060/evil.pyc", "certs/server.key",
                  "content/player/l1.json",
                  # 复核补充：经 safe_under 归一化后会变成脚本的绕过写法与路径穿越
                  "data/cdn/evil.py/.", "data/cdn/evil.py/",
                  "data/cdn/../data/friends.json", "/data/cdn/x.png",
                  "data/theme_icons/../../evil.py"]
    bad = []
    for label, mod in (("android", fr), ("tools", tools_fr)):
        if not hasattr(mod, "extra_member_allowed"):
            bad.append("%s 版缺 extra_member_allowed" % label)
            continue
        for n in must_true:
            if not mod.extra_member_allowed(n):
                bad.append("%s: %s 应允许" % (label, n))
        for n in must_false:
            if mod.extra_member_allowed(n):
                bad.append("%s: %s 应拒绝" % (label, n))
    if bad:
        raise AssertionError("；".join(bad))

    packs = getattr(fr, "EXTRA_PACKS", ())
    if not any(str(p.get("prefix", "")).endswith("190307") for p in packs):
        raise AssertionError("EXTRA_PACKS 缺少以 190307 结尾的一项")
    if not hasattr(fr, "extra_pack_missing"):
        raise AssertionError("fetch_resources 缺少 extra_pack_missing")

    if len(packs) != 1:
        raise AssertionError("EXTRA_PACKS 预期 1 项，实际 %d" % len(packs))
    pack = packs[0]
    if pack["need"] != (("data/theme_icons", ".png", 291),
                        ("data/cdn", "loginbg_", ".jpg", 28),
                        ("data/cdn", "banner_", ".jpg", 84)):
        raise AssertionError("EXTRA_PACKS.need 与门禁期望不一致：%r" % (pack["need"],))

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        empty = fr.extra_pack_missing(root)
        if not empty or "增量资源包" not in empty[0]:
            raise AssertionError("空目录 extra_pack_missing 应返回非空描述：%r" % empty)
        (root / "data" / "theme_icons").mkdir(parents=True)
        (root / "data" / "cdn").mkdir(parents=True)
        for i in range(291):
            (root / "data" / "theme_icons" / ("t%03d.png" % i)).write_bytes(b"")
        for i in range(28):
            (root / "data" / "cdn" / ("loginbg_%02d.jpg" % i)).write_bytes(b"")
        for i in range(84):
            (root / "data" / "cdn" / ("banner_%02d.jpg" % i)).write_bytes(b"")
        full = fr.extra_pack_missing(root)
        if full != []:
            raise AssertionError("铺满 need 后 extra_pack_missing 应为空：%r" % full)
    return ("extra_member_allowed 两版均 6 允许/12 拒绝（含 ./ 与 .. 路径穿越）；"
            "EXTRA_PACKS 含 190307；extra_pack_missing 空目录非空、铺满后为空")


def _has_cjk(text):
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def check_fetch_error_messages_clean():
    """复核 A：用户可见错误必须是中文、不得含原始 SSL/网络串；访问白名单不放宽。"""
    fr = _load_fetch_resources_android()
    tools_fr = _load_fetch_resources_tools()
    cases = [
        urllib.error.URLError(ssl.SSLError(
            1, "[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1006)")),
        urllib.error.URLError(ssl.SSLError(
            1, "[SSL: TLSV1_ALERT_PROTOCOL_VERSION] tlsv1 alert protocol version")),
        urllib.error.URLError(ssl.SSLError(
            1, "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation "
               "of protocol (_ssl.c:1006)")),
        urllib.error.URLError(ssl.SSLCertVerificationError(
            1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")),
        urllib.error.URLError(socket.timeout("timed out")),
        urllib.error.URLError(ConnectionResetError(
            "Remote end closed connection without response")),
        ConnectionRefusedError(111, "Connection refused"),
    ]
    forbidden = ("SSL:", "_ssl.c", "WRONG_VERSION", "TLSV1_ALERT", "EOF occurred",
                 "CERTIFICATE_VERIFY", "certificate", "Remote end closed",
                 "timed out", "Connection refused", "urlopen error", "原始错误")
    for label, mod in (("android", fr), ("tools", tools_fr)):
        for exc in cases:
            out = mod.explain_fetch_error(exc, "拉取资源")
            if not _has_cjk(out):
                raise AssertionError("%s explain_fetch_error 返回非中文：%s" % (label, out))
            for bad in forbidden:
                if bad in out:
                    raise AssertionError("%s explain_fetch_error 泄漏原始串 %r：%s"
                                         % (label, bad, out))
        logs = []
        mod.explain_fetch_error(cases[0], "拉取资源", log=logs.append)
        if not logs or "_ssl.c" not in logs[0]:
            raise AssertionError("%s explain_fetch_error 未把原始异常写日志" % label)
        # allow_local 只放行 127.0.0.1 / localhost / ::1，不得放行 10.0.2.2
        try:
            mod.validate_url("http://10.0.2.2:8080/x", True, False)
        except ValueError:
            pass
        else:
            raise AssertionError("%s validate_url 用 allow_local 放行了 10.0.2.2" % label)
        if mod.validate_url("http://127.0.0.1:8080/x", True, False) \
                != "http://127.0.0.1:8080/x":
            raise AssertionError("%s validate_url allow_local 未放行 127.0.0.1" % label)
        # 非法代理的 ValueError 必须包装成 FetchError（CLI 只 catch FetchError），
        # 且非数字/越界端口的英文 ValueError（Port could not be cast / out of range）
        # 不得出现在用户文案里
        for bad_proxy, raw_tokens in (
                ("socks5://127.0.0.1:1080", ()),
                ("http://127.0.0.1:abc", ("Port could not", "invalid literal", "Port out of range")),
                ("http://127.0.0.1:99999", ("Port could not", "Port out of range", "65535 的整数"))):
            with tempfile.TemporaryDirectory() as td:
                try:
                    mod.run("http://127.0.0.1:9/x", Path(td) / "data/cdn/android3060",
                            True, False, "res-android3060-part-",
                            bad_proxy, False, lambda *a, **k: None)
                except mod.FetchError as exc:
                    msg = str(exc)
                    if not msg.startswith("拉取失败：") or not _has_cjk(msg):
                        raise AssertionError("%s 非法代理错误文案不对：%s" % (label, msg))
                    for tok in raw_tokens[:2]:
                        if tok in msg:
                            raise AssertionError("%s 非法代理文案泄漏 %r：%s" % (label, tok, msg))
                except Exception as exc:  # noqa: BLE001
                    raise AssertionError("%s 非法代理抛出非 FetchError：%r"
                                         % (label, exc))
                else:
                    raise AssertionError("%s 非法代理未被拒：%s" % (label, bad_proxy))
        # 畸形 URL：urlparse 抛的英文 ValueError 必须转中文，不把 Invalid IPv6 URL 透出
        try:
            mod.validate_url("http://[bad/x", True, False)
        except ValueError as exc:
            if not _has_cjk(str(exc)) or "Invalid IPv6" in str(exc):
                raise AssertionError("%s validate_url 畸形 URL 文案不对：%s"
                                     % (label, exc))
        else:
            raise AssertionError("%s validate_url 放行了畸形 URL" % label)
        logs = []
        out = mod.explain_fetch_error(ValueError("Invalid IPv6 URL"), "拉取资源",
                                      log=logs.append)
        if not _has_cjk(out) or "Invalid IPv6" in out:
            raise AssertionError("%s explain_fetch_error 透传英文 ValueError：%s"
                                 % (label, out))
        if not logs or "Invalid IPv6" not in logs[0]:
            raise AssertionError("%s explain_fetch_error 未把英文 ValueError 写日志" % label)
        with tempfile.TemporaryDirectory() as td:
            try:
                mod.run("http://[bad/x", Path(td) / "data/cdn/android3060",
                        True, False, "res-android3060-part-", "", False,
                        lambda *a, **k: None)
            except mod.FetchError as exc:
                if not _has_cjk(str(exc)) or "Invalid IPv6" in str(exc):
                    raise AssertionError("%s run 畸形 URL 文案不对：%s" % (label, exc))
            else:
                raise AssertionError("%s run 未拒绝畸形 URL" % label)
        # 标准库英文 ValueError（如 Content-Length 非数字）不得拼进下载失败文案
        orig_probe, orig_dl = mod.probe_size, mod.download_part
        logs = []
        try:
            mod.probe_size = lambda *a, **k: 0

            def _boom(*a, **k):
                raise ValueError("invalid literal for int() with base 10: 'abc'")

            mod.download_part = _boom
            try:
                with tempfile.TemporaryDirectory() as td:
                    mod._download_volumes(
                        ["res-android3060-part-aa"],
                        {"res-android3060-part-aa": "a" * 64},
                        "http://127.0.0.1:9/x", Path(td), True, None, logs.append)
            except mod.FetchError as exc:
                msg = str(exc)
                if not _has_cjk(msg) or "invalid literal" in msg:
                    raise AssertionError("%s _download_volumes 透传英文 ValueError：%s"
                                         % (label, msg))
                if not logs or "invalid literal" not in logs[0]:
                    raise AssertionError("%s _download_volumes 未把英文 ValueError 写日志"
                                         % label)
            else:
                raise AssertionError("%s _download_volumes 未抛 FetchError" % label)
        finally:
            mod.probe_size, mod.download_part = orig_probe, orig_dl
        # write_base_ok 的 OSError 原文只写日志，用户只见中文
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "data" / "cdn" / "android3060"
            dest.mkdir(parents=True)
            (root / "data" / "cdn" / "android3060.base-ok").mkdir()
            logs = []
            try:
                mod.write_base_ok(dest, ["res-android3060-part-aa"],
                                  {"res-android3060-part-aa": "a" * 64},
                                  log=logs.append)
            except mod.FetchError as exc:
                msg = str(exc)
                for tok in ("Errno", "WinError", "Permission", "PermissionError"):
                    if tok in msg:
                        raise AssertionError("%s write_base_ok 泄漏原始 OSError %r：%s"
                                             % (label, tok, msg))
                if not _has_cjk(msg):
                    raise AssertionError("%s write_base_ok 文案非中文：%s" % (label, msg))
                if not logs:
                    raise AssertionError("%s write_base_ok 未把原始 OSError 写日志" % label)
            else:
                raise AssertionError("%s write_base_ok 在标记路径不可写时未抛 FetchError" % label)

    admin = ADMIN_ACTIVITY_JAVA.read_text(encoding="utf-8")
    if "firstCjkIndex" not in admin or "containsCjk" not in admin:
        raise AssertionError("AdminActivity.friendlyFetchMessage 未保留中文错误文案")
    if 'return "拉取失败：" + text;' in admin:
        raise AssertionError("AdminActivity.friendlyFetchMessage 仍直接拼接原始文本")
    if "192.168.1.2:7890" in admin:
        raise AssertionError("AdminActivity 仍写死代理端口示例 192.168.1.2:7890")
    # CLI --proxy 提示不得写死具体代理端口（主机侧 CLI 也是用户可见文案）
    for label, path in (("tools", TOOLS / "fetch_resources.py"),
                        ("android", PY_DIR / "fetch_resources.py")):
        src = path.read_text(encoding="utf-8")
        for bad in ("7890", "12000"):
            if bad in src:
                raise AssertionError("%s fetch_resources 源码仍写死代理端口 %s"
                                     % (label, bad))
        help_out = subprocess.run(
            [sys.executable, "-X", "utf8", "-I", str(path), "--help"],
            capture_output=True, text=True, encoding="utf-8").stdout
        if "7890" in help_out or "12000" in help_out:
            raise AssertionError("%s fetch_resources --help 仍写死代理端口" % label)
        if "电脑上代理软件的 HTTP 端口" not in help_out:
            raise AssertionError("%s fetch_resources --help 未说明端口来源" % label)
    if "填本地地址时会放行私有/环回网段" in admin:
        raise AssertionError("AdminActivity 资源弹窗仍宣称放行私有/环回网段")
    if "仅 http://127.0.0.1 / localhost / ::1 在本机自测时放行" not in admin:
        raise AssertionError("AdminActivity 资源弹窗未说明 allow_local 仅放行本机三元组")

    # Chaquopy 启动竞态：只有 PyRuntime 能直接调用 Python.start，5 处调用统一走它
    py_rt = JAVA_DIR / "PyRuntime.java"
    if not py_rt.is_file():
        raise AssertionError("缺少 PyRuntime.java（Python.start 竞态防护）")
    rt_code = strip_java_comments(py_rt.read_text(encoding="utf-8"))
    if "static synchronized void ensurePythonStarted(Context" not in rt_code:
        raise AssertionError("PyRuntime 缺少 synchronized 的 ensurePythonStarted(Context)")
    if "IllegalStateException" not in rt_code or rt_code.count("Python.start(") != 1:
        raise AssertionError("PyRuntime 未在锁内重查并捕获 IllegalStateException")
    for jf in sorted(JAVA_DIR.glob("*.java")):
        if jf.name == "PyRuntime.java":
            continue
        text = strip_java_comments(jf.read_text(encoding="utf-8"))
        if "Python.start(" in text:
            raise AssertionError("发现绕过 PyRuntime 的 Python.start 调用：%s" % jf.name)
    call_sites = 0
    for jf in (JAVA_DIR / "AdminActivity.java", JAVA_DIR / "ServerService.java",
               JAVA_DIR / "AutoUpdate.java"):
        call_sites += strip_java_comments(
            jf.read_text(encoding="utf-8")).count("PyRuntime.ensurePythonStarted(")
    if call_sites < 5:
        raise AssertionError("PyRuntime.ensurePythonStarted 调用点不足 5 处：%d" % call_sites)

    # self_update._http_reason：同样只能给中文，不得含原始串
    saved_path = list(sys.path)
    try:
        sys.path.insert(0, str(PY_DIR))
        sys.modules.pop("fetch_resources", None)
        spec = importlib.util.spec_from_file_location(
            "gf_self_update_verify", str(PY_DIR / "self_update.py"))
        su = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(su)
    finally:
        sys.path[:] = saved_path
        mod = sys.modules.get("fetch_resources")
        if mod is not None and str(getattr(mod, "__file__", "")).startswith(str(PY_DIR)):
            sys.modules.pop("fetch_resources", None)
    for exc in (cases[0], cases[1], cases[2], cases[3], cases[4], cases[5], cases[6]):
        out = su._http_reason(exc)
        if not _has_cjk(out):
            raise AssertionError("_http_reason 返回非中文：%s" % out)
        for bad in forbidden:
            if bad in out:
                raise AssertionError("_http_reason 泄漏原始串 %r：%s" % (bad, out))
    raw_val = su._http_reason(ValueError("Invalid IPv6 URL"))
    if not _has_cjk(raw_val) or "Invalid IPv6" in raw_val:
        raise AssertionError("_http_reason 透传英文 ValueError：%s" % raw_val)
    if su._http_reason(ValueError("更新源为空")) != "更新源为空":
        raise AssertionError("_http_reason 未透传自写中文 ValueError")
    return ("explain_fetch_error 两版与 _http_reason 仅返回中文（原始串/英文 ValueError 只进日志）；"
            "allow_local 仅 127.0.0.1/localhost/::1；畸形 URL 转中文；"
            "非法代理包装为 FetchError；AdminActivity 保留中文消息并兜底非中文；"
            "allow_local 弹窗文案一致；Python.start 统一走 PyRuntime（5 处）")


def _tiny_tar(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def check_fetch_extract_and_cleanup():
    """复核 E-② / E：增量白名单防绕过、路径穿越报 FetchError、.dl 真正清理。"""
    fr = _load_fetch_resources_android()
    discard = lambda *a, **k: None  # noqa: E731

    # 1) extract_into：白名单拒绝绕过成员，且非法成员不落地；路径穿越抛 FetchError
    out = None
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "srv"
        out.mkdir()
        for bad_member in ("data/cdn/evil.py/.", "data/cdn/../data/friends.json",
                           "data/theme_icons/../../evil.py"):
            tar_bytes = _tiny_tar([("data/theme_icons/ok.png", b"1"),
                                   (bad_member, b"evil")])
            try:
                with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r|") as tf:
                    fr.extract_into(tf, out, discard, allow=fr.extra_member_allowed)
            except fr.FetchError:
                pass
            else:
                raise AssertionError("extract_into 未对 %s 抛 FetchError" % bad_member)
        if (out / "data/cdn/evil.py").exists() or (out / "data/friends.json").exists():
            raise AssertionError("非法增量成员被落地：%s" % sorted(
                str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()))
        tar_bytes = _tiny_tar([("data/../evil.txt", b"x")])
        try:
            with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r|") as tf:
                fr.extract_into(tf, out, discard, allow=None)
        except fr.FetchError:
            pass
        else:
            raise AssertionError("extract_into 路径穿越（allow=None）未抛 FetchError")

    # 2) 本地 HTTP + 小 tar 跑 run()：增量逐包升序覆盖、.dl 清理、无增量行兼容
    base_name = "res-android3060-part-aa"
    old_name = "res-android3060-extra-190307.tar"
    new_name = "res-android3060-extra-190308.tar"
    base_tar = _tiny_tar([("a.ab", b"AAA")])
    old_tar = _tiny_tar([("data/theme_icons/t.png", b"OLD")])
    new_tar = _tiny_tar([("data/theme_icons/t.png", b"NEW"),
                         ("data/cdn/x.bin", b"X")])
    published = {}

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            name = self.path.lstrip("/")
            if name == "SHA256SUMS.txt":
                body = "".join("%s  %s\n" % (hashlib.sha256(v).hexdigest(), k)
                               for k, v in published.items()).encode("utf-8")
                self.send_response(200)
            elif name in published:
                body = published[name]
                self.send_response(200)
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        published.clear()
        published[base_name] = base_tar
        published[old_name] = old_tar
        published[new_name] = new_tar
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "data" / "cdn" / "android3060"
            work = root / "data" / "cdn" / "android3060.dl"
            fr.run(base, dest, True, False, "res-android3060-part-", "", False, discard)
            if work.exists():
                raise AssertionError("run 成功后 .dl 目录仍残留：%r"
                                     % sorted(p.name for p in work.rglob("*")))
            if (root / "data/theme_icons/t.png").read_bytes() != b"NEW":
                raise AssertionError("多个增量包未逐个升序解压（后解未覆盖先解）")
            if not (root / "data/cdn/x.bin").is_file():
                raise AssertionError("第二个增量包的独有文件未落地")
            if not fr.base_ok_mark(dest).is_file():
                raise AssertionError("run 成功后未写完成标记")

            # 铺满 EXTRA_PACKS 判据，让下一次 run 走「增量包已就位」早退分支
            ti = root / "data" / "theme_icons"
            ti.mkdir(parents=True, exist_ok=True)
            cdn = root / "data" / "cdn"
            for i in range(291):
                (ti / ("t%03d.png" % i)).write_bytes(b"")
            for i in range(28):
                (cdn / ("loginbg_%02d.jpg" % i)).write_bytes(b"")
            for i in range(84):
                (cdn / ("banner_%02d.jpg" % i)).write_bytes(b"")

            # 早退分支（增量已就位）也要清掉缓存里残留的分卷/.part
            work.mkdir()
            (work / old_name).write_bytes(b"stale-extra-volume")
            (work / (new_name + ".part")).write_bytes(b"stale-extra-part")
            res = fr.run(base, dest, True, False, "res-android3060-part-", "", False, discard)
            if res != "完成：基础资源与增量资源包均已就位，无需下载":
                raise AssertionError("增量已就位早退返回值不对：%s" % res)
            if work.exists():
                raise AssertionError("增量已就位早退分支未清理 .dl 残留分卷/.part：%r"
                                     % sorted(p.name for p in work.rglob("*")))

            # 增量包的 .part 残留不得触发基础卷 pending
            work.mkdir()
            (work / (new_name + ".part")).write_bytes(b"junk")
            if fr.pending_base_parts(work) != []:
                raise AssertionError("增量 .part 被 pending_base_parts 当成基础卷残留")
            sums = {base_name: hashlib.sha256(base_tar).hexdigest()}
            if fr.base_installed(dest, work, [base_name], sums, False, discard) \
                    != (True, "mark"):
                raise AssertionError("缓存里有增量 .part 时基础卷应仍判定已装")
            (work / (new_name + ".part")).unlink()
            work.rmdir()

            # 源上没有增量行（旧 SHA256SUMS 只有基础卷）→ 完成，而不是报错；
            # 早退分支同样要清掉残留的增量分卷
            published.clear()
            published[base_name] = base_tar
            work.mkdir()
            (work / old_name).write_bytes(b"stale-extra-volume")
            res = fr.run(base, dest, True, False, "res-android3060-part-", "", False, discard)
            if res != "完成：基础资源已就位，源上没有增量资源包":
                raise AssertionError("源无增量行返回值不对：%s" % res)
            if work.exists():
                raise AssertionError("源无增量行早退分支未清理 .dl 残留分卷/.part")

            # 前缀混排（--prefix res-android3060-）：增量包不得被当基础卷解到 dest，
            # 也不得因随后删除分卷而报 FileNotFoundError
            published.clear()
            published[base_name] = base_tar
            published[old_name] = old_tar
            published[new_name] = new_tar
            with tempfile.TemporaryDirectory() as td2:
                root2 = Path(td2)
                dest2 = root2 / "data" / "cdn" / "android3060"
                work2 = root2 / "data" / "cdn" / "android3060.dl"
                res = fr.run(base, dest2, True, False, "res-android3060-", "", False, discard)
                if (dest2 / "data" / "theme_icons" / "t.png").exists():
                    raise AssertionError("前缀混排时增量包被当成基础卷解到 dest")
                if not (root2 / "data" / "theme_icons" / "t.png").is_file():
                    raise AssertionError("前缀混排时增量包未解到服务端根目录")
                if not (root2 / "data" / "cdn" / "x.bin").is_file():
                    raise AssertionError("前缀混排时第二个增量包未落地")
                if work2.exists():
                    raise AssertionError("前缀混排 run 成功后 .dl 仍残留")
    finally:
        srv.shutdown()
    return ("增量白名单拒绝 ./ 与 .. 绕过、路径穿越抛 FetchError 且不落地；"
            "多增量包逐个升序覆盖；增量 .part 不触发 pending；"
            "早退分支清掉残留分卷/.part；--prefix 前缀混排不把增量包当基础卷；"
            ".dl 目录（含 progress）清理干净；源无增量行返回完成不报错")


MANIFEST_CHECKS = [
    # Fixed isolation registry label; the check itself uses EXPECTED_VISON above.
    ("清单 resVison==190327", check_manifest_vison),
    ("活跃 Lua 包/清单候选事务恢复与阻断", check_active_lua_pair_publication),
    ("音频升级 Lua 白名单及清单", check_audio_cleanup_bundle),
    ("音频升级清理模型", check_audio_cleanup_model),
    ("清单 resUrl 为本地回环", check_manifest_url),
    ("清单 resHttpsUrl 为空", check_manifest_https_url),
    ("清单 Base/Add 条目数 3175/3146", check_manifest_lists_len),
    ("清单 987 行音频结构（fileInABC=0/无重复）", check_manifest_audio_rows_shape),
    ("清单 987 行音频与 .dat/裸文件全量自洽", check_manifest_audio_rows_dat),
    ("server/audio_index.py 与清单 987 行一致", check_audio_index_matches_manifest),
    ("audio_dat 确定性（样本与本地字节一致）", check_audio_dat_deterministic),
    ("audio_dat 模块契约 + 种子 987 行", check_audio_dat_module_contract),
    ("gfserver .dat 按需生成代码路径", check_gfserver_audio_dat_path),
    ("音频 .dat 并发请求全部成功", lambda: _isolated_audio_check(check_audio_dat_concurrent_requests)),
    ("音频 .dat 去重别名回退", lambda: _isolated_audio_check(check_audio_dat_dedup_alias_fallback)),
    ("音频 .dat 索引缺失 404 不喂旧字节", lambda: _isolated_audio_check(check_audio_dat_missing_index_404)),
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
]

CHECKS = [
    # Fixed isolation registry label; the check itself uses EXPECTED_VISON above.
    ("清单 resVison==190327", check_manifest_vison),
    ("活跃 Lua 包/清单候选事务恢复与阻断", check_active_lua_pair_publication),
    ("音频升级 Lua 白名单及清单", check_audio_cleanup_bundle),
    ("音频升级清理模型", check_audio_cleanup_model),
    ("清单 resUrl 为本地回环", check_manifest_url),
    ("清单 resHttpsUrl 为空", check_manifest_https_url),
    ("清单 Base/Add 条目数 3175/3146", check_manifest_lists_len),
    ("清单 987 行音频结构（fileInABC=0/无重复）", check_manifest_audio_rows_shape),
    ("清单 987 行音频与 .dat/裸文件全量自洽", check_manifest_audio_rows_dat),
    ("server/audio_index.py 与清单 987 行一致", check_audio_index_matches_manifest),
    ("audio_dat 确定性（样本与本地字节一致）", check_audio_dat_deterministic),
    ("audio_dat 模块契约 + 种子 987 行", check_audio_dat_module_contract),
    ("gfserver .dat 按需生成代码路径", check_gfserver_audio_dat_path),
    ("音频 .dat 并发请求全部成功", lambda: _isolated_audio_check(check_audio_dat_concurrent_requests)),
    ("音频 .dat 去重别名回退", lambda: _isolated_audio_check(check_audio_dat_dedup_alias_fallback)),
    ("音频 .dat 索引缺失 404 不喂旧字节", lambda: _isolated_audio_check(check_audio_dat_missing_index_404)),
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
    ("APK 递归私钥扫描（仅允许 certs/server.key）", check_apk_no_private_keys),
    ("APK 私钥扫描嵌套容器上限 fail-closed（合成回归）",
     check_private_key_scan_container_limits_fail_closed),
    ("APK 内无 .dat/.part（音频不进包）", check_apk_no_audio_dat),
    ("APK 含 audio_dat/audio_index 模块", check_apk_audio_code_present),
    ("source assets 与 APK 内嵌资产同源", check_source_assets_same_as_apk),
    ("APK server.zip ResConfigLocal 与本地一致", check_server_zip_resconfig),
    ("APK server.zip 含首充两图原件", check_server_zip_recharge_art),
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
    ("APK 无增量包媒体（外置下载）", check_apk_no_extra_pack_media),
    ("make_assets/Payload 无增量图放行规则", check_make_assets_no_extra_pack_rules),
    ("fetch_resources 增量包白名单与判据", check_fetch_extra_member_whitelist),
    ("fetch_resources 基础卷已装判定防护", check_fetch_base_installed_guard),
    ("fetch_resources 错误文案中文化/allow_local 白名单", check_fetch_error_messages_clean),
    ("fetch_resources 增量白名单防绕过与 .dl 清理", check_fetch_extract_and_cleanup),
]


HANDLER_CHECKS = frozenset({
    '音频 .dat 并发请求全部成功',
    '音频 .dat 去重别名回退',
    '音频 .dat 索引缺失 404 不喂旧字节',
})


# Host gate protects production data (snapshot), the android3060 CDN and the .tmp
# entries this verifier depends on: candidate/legacy APK copies, the isolated copy,
# the signing kit and the Lua baseline snapshot.  Concurrent external device/APK
# workflows also write other top-level .tmp entries (e.g. .tmp/client_patch,
# .tmp/final_*.png) while the checks run; those are unrelated to this verifier and
# must not turn the host artifact gate red.
SCRATCH_GUARDED = frozenset({
    APK_COPY.parent.name,
    V022_APK_COPY.parent.name,
    'isolated',
    'signing_kit',
    'pr3lua_base',
})


def _scratch_inventory(root):
    scratch = root / '.tmp'
    if not stat.S_ISDIR(plain_path(scratch).st_mode):
        raise AssertionError('宿主 .tmp 必须为普通目录')
    result = {}
    for entry in scratch.iterdir():
        if entry.name not in SCRATCH_GUARDED:
            continue
        info = entry.lstat()  # Only describe the top-level entry; never enter existing scratch trees.
        result[entry.name] = (info.st_mode, info.st_dev, info.st_ino, info.st_nlink,
                              info.st_size, info.st_mtime_ns, info.st_ctime_ns,
                              getattr(info, 'st_file_attributes', 0))
    return result


def _android_cdn_inventory(root):
    """Metadata only: the original artifact checks read this CDN volume."""
    volume = root / 'server/data/cdn/android3060'
    info = plain_path(volume)
    if not stat.S_ISDIR(info.st_mode):
        raise AssertionError('宿主 android3060 必须为普通目录')
    result = {volume.relative_to(root).as_posix(): (info.st_size, info.st_mtime_ns)}
    pending = [volume]
    while pending:
        for entry in pending.pop().iterdir():
            info = entry.lstat()
            if linked(info) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise AssertionError(f'宿主 CDN 含重定向或非常规条目：{entry.relative_to(root)}')
            result[entry.relative_to(root).as_posix()] = (info.st_size, info.st_mtime_ns)
            if stat.S_ISDIR(info.st_mode):
                pending.append(entry)
    return result


def _run_host_checks(*, candidate_v022=False, manifest_only=False):
    if not os.path.lexists(ROOT / '.git') or os.path.lexists(ROOT / '.isolation-copy.json'):
        raise AssertionError('宿主产物门仅在真实仓库运行；测试副本请用 --handler-checks')
    scratch_before = _scratch_inventory(ROOT)
    cdn_before = _android_cdn_inventory(ROOT)
    before = snapshot(include_paths=True, all_regular_bytes=True, root=ROOT)
    cached_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        with repo_test_temp(ROOT):
            checks = [(name, fn) for name, fn in CHECKS if name not in HANDLER_CHECKS]
            if manifest_only:
                manifest_names = {name for name, _ in MANIFEST_CHECKS}
                checks = [(name, fn) for name, fn in checks if name in manifest_names]
            if candidate_v022:
                # 保留原检查登记；仅本次宿主验收的副本一致性检查绑定候选包。
                checks = [(name, lambda: check_apk_copy_consistent(candidate_v022=True))
                          if fn is check_apk_copy_consistent else (name, fn)
                          for name, fn in checks]
            result = _run_checks(checks)
    finally:
        sys.dont_write_bytecode = cached_bytecode
        scratch_after = _scratch_inventory(ROOT)
        cdn_after = _android_cdn_inventory(ROOT)
        after = snapshot(include_paths=True, all_regular_bytes=True, root=ROOT)
        changed = {'.tmp/' + name for name in scratch_before.keys() | scratch_after.keys()
                   if scratch_before.get(name) != scratch_after.get(name)}
        changed.update(path for path in cdn_before.keys() | cdn_after.keys()
                       if cdn_before.get(path) != cdn_after.get(path))
        for label in ('paths', 'skipped_paths', 'all_regular_sha256'):
            left, right = before[label], after[label]
            changed.update(path for path in left.keys() | right.keys() if left.get(path) != right.get(path))
        if changed or before != after:
            raise AssertionError('宿主产物门改变了生产数据或既有临时条目：' + ', '.join(sorted(changed)))
    return result


def main():
    if sys.argv[1:] == ['--isolation-smoke']:
        # This smoke deliberately never enters the host packaging checks.
        root = require_isolated_root(ROOT)
        enter_copy(root)
        detail = _isolated_audio_check(check_isolated_server_import)
        print(detail)
        return 0
    if sys.argv[1:] == ['--handler-checks']:
        root = require_isolated_root(ROOT)
        enter_copy(root)
        return _run_checks([(name, fn) for name, fn in CHECKS if name in HANDLER_CHECKS])
    if sys.argv[1:] == ['--manifest-only']:
        return _run_host_checks(manifest_only=True)
    if sys.argv[1:] == ['--candidate-v022']:
        return _run_host_checks(candidate_v022=True)
    if sys.argv[1:] in (['--help'], ['-h']):
        print('usage: verify_resource_manifest.py '
              '[--isolation-smoke | --handler-checks | --manifest-only | --candidate-v022]')
        return 0
    if sys.argv[1:]:
        raise SystemExit('usage: verify_resource_manifest.py '
                         '[--isolation-smoke | --handler-checks | --manifest-only | --candidate-v022]')
    return _run_host_checks()


def check_isolated_server_import():
    root = require_isolated_root(ROOT)
    server = load_gfserver_module()
    if Path(server.L1_FILE) != root / 'server/content/player/l1.json' or len(server.handlers.HANDLERS) < 518:
        raise AssertionError('resource verifier did not bind synthetic L1 before full route import')
    if not server.load_l1_text():
        raise AssertionError('resource verifier could not read isolated L1')
    return 'RESOURCE_ISOLATION_OK'


def _isolated_audio_check(fn):
    global _GFSERVER_MOD
    try:
        return fn()
    finally:
        _GFSERVER_MOD = None


def _run_checks(checks):
    passed = 0
    failed = 0
    for name, fn in checks:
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
