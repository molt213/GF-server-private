"""资源清单 / 资源包 / 干净 APK 产物一致性验收（2026-12-16 修订）。

用法：
    python -X utf8 -I tools/verify_resource_manifest.py

退出码 0 = 全部 PASS；非 0 = 存在 FAIL。每项检查打印一行 PASS/FAIL。
覆盖：
  * 清单 190301：回环 resUrl / 空 resHttpsUrl / 条目数 / 5 条目字段与 resname；
  * 5 个精确资源包 + 4 个客户端 resname 别名文件（本地与 APK 内 sha256/size）；
  * make_assets / Payload.java CODE_EXTRA 精确一致（11 项）与过滤/脱敏规则；
  * 干净 APK：certs 白名单 + launcher GF_CERT/GF_KEY 契约、mail.json 模板、
    全条目敏感串扫描、source assets 与 APK 内嵌资产同源、server-code 代码新鲜度。
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import ssl
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
SERVER = ROOT / "server"
CDN_DIR = SERVER / "data" / "cdn"
ANDROID3060 = CDN_DIR / "android3060"
MANIFEST = CDN_DIR / "ResConfigLocal"
MAKE_ASSETS = ROOT / "android-server" / "tools" / "make_assets.py"
PAYLOAD_JAVA = (ROOT / "android-server" / "app" / "src" / "main" / "java"
                / "com" / "gfserver" / "phone" / "Payload.java")
LAUNCHER_PY = (ROOT / "android-server" / "app" / "src" / "main" / "python"
               / "launcher.py")
ASSETS_DIR = ROOT / "android-server" / "app" / "src" / "main" / "assets"
APK = (ROOT / "android-server" / "app" / "build" / "outputs" / "apk"
       / "debug" / "app-debug.apk")

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import trim_manifest as TM  # noqa: E402

EXPECTED_VISON = "190301"
EXPECTED_URL = "http://127.0.0.1:8080/moltxxxxxx/android3060/"
EXPECTED_HTTPS_URL = ""
EXPECTED_BASE_LEN = 3175
EXPECTED_ADD_LEN = 3146

EXPECTED_ENTRIES = {
    "asset_particlesother": {
        "hashString": "1709853a05f7ba67748d33211dcf3fd3",
        "fileHash": "D3-64-3B-F4-28-9B-81-23-22-FF-D7-E8-16-8F-FB-89-D4-6C-B2-7B",
        "sizeCompress": 90322256,
        "resname": "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother",
    },
    "asset_shader": {
        "hashString": "f9cdb7d85d80eb73511a5463fc4a047e",
        "fileHash": "80-7F-1B-73-A8-B5-F0-3F-AF-8F-05-0F-BA-21-1A-45-B9-52-80-FF",
        "sizeCompress": 255743,
        "resname": "DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader",
    },
    "resource_avglanguage": {
        "hashString": "c0040daac9716d977ae787990ca5eec7",
        "fileHash": "95-82-53-52-F7-EF-77-06-D6-ED-CE-41-40-38-13-C4-2B-EF-30-AE",
        "sizeCompress": 904705,
        "resname": "vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage",
    },
    "asset_textlpatch": {
        "hashString": "b8cda06cd1530368cc826d447442e1f7cd67f4f6",
        "fileHash": "11-BF-55-51-AE-BB-04-FB-D9-A5-73-F4-1F-5F-6E-95-B3-A7-71-88",
        "sizeCompress": 1451808,
        "resname": "b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch",
    },
    "asset_texttable": {
        "hashString": "7e2f43c11be5882912e64c4708df74ae",
        "fileHash": "6D-2E-88-8C-0B-22-11-2E-E1-85-53-62-D3-22-2C-E1-EF-E9-B1-5B",
        "sizeCompress": 3020437,
        "resname": "G7iqZDXwSgeXBnYLU7pbqZtNoOVx31ka9mAr4vJ1V3K0iGSLviKpPwNyJbVRyassettexttable",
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
# 包含 4 个与精确文件名不同的 resname 别名（textlpatch 两者同名）。
BUNDLE_RELS = {
    name: sorted(set([EXACT_RELS[name], RESNAME_RELS[name]]))
    for name in EXPECTED_ENTRIES
}
ALIAS_RELS = sorted(
    {rel for rels in BUNDLE_RELS.values() for rel in rels}
    - set(EXACT_RELS.values()))
CODE_EXTRA_EXPECTED = (
    {"data/cdn/ResConfigLocal", "data/daily_enabled.json"}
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
    return "精确等于 11 项（7 数据/5 精确包 + 4 resname 别名）"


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
    return "5 精确包+4 别名被 server.zip 拒绝、code 包放行；私密/CA 私钥证书全部拒绝"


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
        # 精确名文件与 resname 别名文件必须同内容（新清单哈希一致）。
        for name in EXPECTED_ENTRIES:
            a, b = EXACT_RELS[name], RESNAME_RELS[name]
            if zip_sha256(z, a) != zip_sha256(z, b):
                raise AssertionError("%s 精确名与 resname 别名内容不一致" % name)
    return "5 精确名 + 4 resname 别名共 %d 项齐全，sha256/size 与清单一致" % len(seen)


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
    return "仅 *.py 与 11 个 CODE_EXTRA 条目（共 %d 条，py %d 条）" \
        % (len(names), len(py))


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


CHECKS = [
    ("清单 resVison==190301", check_manifest_vison),
    ("清单 resUrl 为本地回环", check_manifest_url),
    ("清单 resHttpsUrl 为空", check_manifest_https_url),
    ("清单 Base/Add 条目数 3175/3146", check_manifest_lists_len),
    ("清单条目 asset_particlesother", check_manifest_entry("asset_particlesother")),
    ("清单条目 asset_shader", check_manifest_entry("asset_shader")),
    ("清单条目 resource_avglanguage", check_manifest_entry("resource_avglanguage")),
    ("清单条目 asset_textlpatch", check_manifest_entry("asset_textlpatch")),
    ("清单条目 asset_texttable", check_manifest_entry("asset_texttable")),
    ("清单无官方 CDN 域名", check_manifest_no_official_domain),
    ("精确资源包 asset_particlesother", check_bundle_file("asset_particlesother", "exact")),
    ("精确资源包 asset_shader", check_bundle_file("asset_shader", "exact")),
    ("精确资源包 resource_avglanguage", check_bundle_file("resource_avglanguage", "exact")),
    ("精确资源包 asset_textlpatch", check_bundle_file("asset_textlpatch", "exact")),
    ("精确资源包 asset_texttable", check_bundle_file("asset_texttable", "exact")),
    ("resname别名资源包 asset_particlesother", check_bundle_file("asset_particlesother", "resname")),
    ("resname别名资源包 asset_shader", check_bundle_file("asset_shader", "resname")),
    ("resname别名资源包 resource_avglanguage", check_bundle_file("resource_avglanguage", "resname")),
    ("resname别名资源包 asset_textlpatch", check_bundle_file("asset_textlpatch", "resname")),
    ("resname别名资源包 asset_texttable", check_bundle_file("asset_texttable", "resname")),
    ("make_assets.CODE_EXTRA 精确内容", check_make_assets_code_extra),
    ("make_assets want/code_want/私密过滤", check_make_assets_filters),
    ("make_assets 脱敏/mail 模板规则", check_make_assets_clean_rules),
    ("Payload.java CODE_EXTRA 与 make_assets 一致", check_payload_code_extra_matches),
    ("APK 存在", check_apk_exists),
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
