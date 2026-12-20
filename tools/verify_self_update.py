"""内置更新器验收（2026-12-18）。

用法：
    python -X utf8 -I tools/verify_self_update.py

覆盖：
  * build.gradle versionCode==3 / versionName=="0.2.1"；
  * AndroidManifest：REQUEST_INSTALL_PACKAGES、UpdateApkProvider（applicationId
    占位符 authorities / exported=false / grantUriPermissions=true）；
  * UpdateApkProvider / SelfUpdate 的安装契约（只读 provider、签名比对、
    GET_SIGNING_CERTIFICATES 兼容、ACTION_VIEW + content://、无 file://）；
  * AdminActivity 第 6 页签与 Python 调用契约；
  * self_update.py 离线测试：parse_latest / normalize_base URL 安全 /
    decide_update / 文件校验 / 进度 JSON / check() 的 JSON 语义；
  * gen_latest_json.py 对当前构建产物生成清单（字段、可重复、notes）；
  * APK 新鲜度：构建产物不早于本轮改动的源码。

不发起任何真实网络请求：check() 的网络层被临时替换成内存响应。
每项打印 PASS/FAIL，退出码非 0 表示有失败。
"""
import hashlib
import importlib.util
import json
import re
import socket
import ssl
import sys
import tempfile
import urllib.error
from pathlib import Path

# 导入 self_update.py 会生成 __pycache__，而 Chaquopy 会把整个 python 目录打进 APK；
# 不能因为跑门禁让 .pyc 混进发布包。
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
ANDROID_SERVER = ROOT / "android-server"
APP = ANDROID_SERVER / "app"
JAVA_DIR = APP / "src" / "main" / "java" / "com" / "gfserver" / "phone"
PY_DIR = APP / "src" / "main" / "python"
GRADLE = APP / "build.gradle"
MANIFEST = APP / "src" / "main" / "AndroidManifest.xml"
PROVIDER_JAVA = JAVA_DIR / "UpdateApkProvider.java"
SELF_UPDATE_JAVA = JAVA_DIR / "SelfUpdate.java"
ADMIN_JAVA = JAVA_DIR / "AdminActivity.java"
FETCH_PY = PY_DIR / "fetch_resources.py"
SELF_UPDATE_PY = PY_DIR / "self_update.py"
GEN_LATEST = TOOLS / "gen_latest_json.py"
VERIFY_SELF = TOOLS / "verify_self_update.py"
APK = APP / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _read(path):
    return Path(path).read_text(encoding="utf-8")


# ------------------------------------------------------------------ 源码契约

def check_gradle_version():
    text = _read(GRADLE)
    if not re.search(r"\bversionCode\s+3\b", text):
        raise AssertionError("build.gradle versionCode 不是 3")
    if not re.search(r'\bversionName\s+"0\.2\.1"', text):
        raise AssertionError('build.gradle versionName 不是 "0.2.1"')
    return "versionCode 3 / versionName 0.2.1"


def check_manifest():
    text = _read(MANIFEST)
    if "android.permission.REQUEST_INSTALL_PACKAGES" not in text:
        raise AssertionError("缺少 REQUEST_INSTALL_PACKAGES 权限")
    m = re.search(r"<provider\b[^>]*?/>", text, re.S)
    if not m:
        raise AssertionError("Manifest 没有 <provider> 声明")
    block = m.group(0)
    if '.UpdateApkProvider' not in block:
        raise AssertionError("provider 不是 .UpdateApkProvider")
    if '${applicationId}.updateapk' not in block:
        raise AssertionError("authorities 未使用 ${applicationId}.updateapk 占位符")
    if not re.search(r'android:exported\s*=\s*"false"', block):
        raise AssertionError("provider exported 不是 false")
    if not re.search(r'android:grantUriPermissions\s*=\s*"true"', block):
        raise AssertionError("provider grantUriPermissions 不是 true")
    if "androidx.core.content.FileProvider" in text:
        raise AssertionError("Manifest 不得使用 androidx FileProvider")
    return "REQUEST_INSTALL_PACKAGES + UpdateApkProvider(${applicationId}.updateapk)"


def check_provider_contract():
    text = _read(PROVIDER_JAVA)
    if not re.search(r"extends\s+ContentProvider", text):
        raise AssertionError("UpdateApkProvider 未继承 android.content.ContentProvider")
    if re.search(r"^import\s+androidx\.", text, re.M):
        raise AssertionError("UpdateApkProvider 引入了 androidx 依赖")
    if "androidx.core.content.FileProvider" in re.sub(r"//[^\n]*", "", text):
        raise AssertionError("UpdateApkProvider 使用了 androidx FileProvider")
    if "ParcelFileDescriptor.MODE_READ_ONLY" not in text:
        raise AssertionError("openFile 未使用 MODE_READ_ONLY")
    if not re.search(r'mode\.contains\("w"\)', text):
        raise AssertionError("openFile 未拒绝写模式")
    if "SelfUpdate.apkFile(" not in text:
        raise AssertionError("底层文件不是固定的 SelfUpdate.apkFile()")
    if "getPathSegments" not in text or "PATH_APK" not in text:
        raise AssertionError("未按固定路径段 update.apk 校验 URI")
    if re.search(r"new\s+File\s*\(\s*[^)]*uri\S*\.get", text):
        raise AssertionError("疑似用 uri 片段拼任意路径")
    for column in ("OpenableColumns.DISPLAY_NAME", "OpenableColumns.SIZE"):
        if column not in text:
            raise AssertionError("query 未提供 %s" % column)
    if "MatrixCursor" not in text:
        raise AssertionError("query 未返回 MatrixCursor")
    if "application/vnd.android.package-archive" not in text:
        raise AssertionError("getType 未返回 APK MIME")
    return "只读、固定 app-debug.apk、DISPLAY_NAME/SIZE、APK MIME"


def check_selfupdate_contract():
    text = _read(SELF_UPDATE_JAVA)
    if "MessageDigest.getInstance(\"SHA-256\")" not in text:
        raise AssertionError("SelfUpdate 未流式算 SHA-256")
    if "FileInputStream" not in text:
        raise AssertionError("SelfUpdate 未用流式读文件")
    if "canRequestPackageInstalls" not in text:
        raise AssertionError("缺少 canRequestPackageInstalls 判定")
    if "Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES" not in text:
        raise AssertionError("缺少 ACTION_MANAGE_UNKNOWN_APP_SOURCES 跳转")
    if "getPackageArchiveInfo" not in text:
        raise AssertionError("缺少 getPackageArchiveInfo 校验")
    if "GET_SIGNING_CERTIFICATES" not in text:
        raise AssertionError("API 28+ 未使用 GET_SIGNING_CERTIFICATES")
    if "GET_SIGNATURES" not in text:
        raise AssertionError("未兼容 GET_SIGNATURES（API 26/27）")
    if "getLongVersionCode" not in text or "versionCode" not in text:
        raise AssertionError("版本码读取未兼容 API 26/27")
    if "archive.packageName" not in text or "getPackageName()" not in text:
        raise AssertionError("未校验包名")
    if "signerDigests" not in text or "equals(installedCerts)" not in text:
        raise AssertionError("未做签名证书集合比对")
    if "Intent.ACTION_VIEW" not in text:
        raise AssertionError("未用 ACTION_VIEW 拉起安装器")
    if "FLAG_GRANT_READ_URI_PERMISSION" not in text:
        raise AssertionError("安装 Intent 缺少 FLAG_GRANT_READ_URI_PERMISSION")
    if "ClipData.newRawUri" not in text:
        raise AssertionError("安装 Intent 缺少 setClipData 授权")
    if "file://" in text or "Uri.fromFile" in text:
        raise AssertionError("SelfUpdate 不得使用 file:// URI")
    if "content://" not in text:
        raise AssertionError("安装 URI 不是 content://")
    if "https://github.com/molt213/GF-server/releases/latest/download" not in text:
        raise AssertionError("DEFAULT_BASE 与约定不一致")
    if not re.search(r'UPDATE_DIR\s*=\s*"update"', text):
        raise AssertionError("更新目录常量不是 update")
    if not re.search(r"new\s+File\s*\(\s*ServerService\.baseDir\(ctx\)\s*,\s*UPDATE_DIR\s*\)", text):
        raise AssertionError("updateDir 不是 baseDir/update")
    if not re.search(r'APK_NAME\s*=\s*"app-debug\.apk"', text):
        raise AssertionError("APK 文件名常量不是 app-debug.apk")
    if not re.search(r'PROGRESS_NAME\s*=\s*"progress\.json"', text):
        raise AssertionError("进度文件名不是 progress.json")
    if "gf_update" not in text:
        raise AssertionError("缺少 gf_update 偏好名")
    return "流式 SHA-256、签名比对、content:// 安装器、MODE_READ_ONLY 辅助"


def check_admin_contract():
    text = _read(ADMIN_JAVA)
    if 'makeNavTab("更新", "UPDATE", 5)' not in text:
        raise AssertionError("缺少第 6 个页签「更新 / UPDATE」")
    for label in ("商城", "资源", "存档", "日志", "玩家"):
        if '"%s"' % label not in text:
            raise AssertionError("原页签 %s 丢失" % label)
    for page in ("buildMallPage()", "buildResourcePage()", "buildSavePage()",
                 "buildLogPage()", "buildPlayerPage()"):
        if page not in text:
            raise AssertionError("原页面构建 %s 丢失" % page)
    if "buildUpdatePage()" not in text:
        raise AssertionError("缺少 buildUpdatePage()")
    if "pages.addView(updatePage" not in text:
        raise AssertionError("updatePage 未加入 pages")
    if "updatePage.setVisibility(index == 5" not in text:
        raise AssertionError("selectModule 未切换 updatePage")
    if "tintTab(updateTab" not in text:
        raise AssertionError("updateTabs 未处理第 6 个页签")
    for text_wanted in ("检查更新", "下载并安装", "重新下载并安装", "安装"):
        if text_wanted not in text:
            raise AssertionError("缺少按钮文案「%s」" % text_wanted)
    if 'getModule("self_update")' not in text:
        raise AssertionError("未加载 self_update 模块")
    if not re.search(r'callAttr\("check"', text):
        raise AssertionError("未调用 check")
    if not re.search(r'callAttr\("download"', text):
        raise AssertionError("未调用 download")
    if "postDelayed(this, 1000)" not in text:
        raise AssertionError("更新进度未按 1 秒轮询")
    if "progressFile(this)" not in text:
        raise AssertionError("未轮询 update/progress.json")
    if "更新源与代理" not in text:
        raise AssertionError("长按对话框标题缺失")
    if "SelfUpdate.PREF_BASE" not in text or "SelfUpdate.prefs(this)" not in text:
        raise AssertionError("更新源未持久化到 gf_update/base")
    if "SelfUpdate.launchInstaller" not in text:
        raise AssertionError("未调用 SelfUpdate.launchInstaller")
    if "SelfUpdate.verifyDownloadedApk" not in text:
        raise AssertionError("未调用 SelfUpdate.verifyDownloadedApk")
    m = re.search(r"protected void onDestroy\(\)\s*\{(.*?)\n    \}", text, re.S)
    if not m or "stopUpdatePolling()" not in m.group(1):
        raise AssertionError("onDestroy 未移除 updateHandler 回调")
    if "updateBusy" not in text:
        raise AssertionError("缺少 busy 防重入")
    # reason=older 不能留可点的「重新下载并安装」（自降级必被拒装）
    older = re.search(r'\}\s*else if \("older"\.equals\(reason\)\) \{(.*?)\n        \}',
                      text, re.S)
    if not older:
        raise AssertionError("reason=older 未单独处理")
    body = older.group(1)
    if "upAction.setEnabled(false)" not in body:
        raise AssertionError("reason=older 时动作按钮仍可用（会白下载旧包）")
    if "重新下载并安装" in body:
        raise AssertionError("reason=older 时仍提示「重新下载并安装」")
    if "updateLatest = null" not in body:
        raise AssertionError("reason=older 时未清空 latest（下载入口仍可被触发）")
    return "第 6 页签、按钮文案、Python 调用、1s 轮询、长按配置、onDestroy 清理、older 禁下载"


# ------------------------------------------------------------------ Python

def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_self_update = None


def load_self_update():
    global _self_update
    if _self_update is not None:
        return _self_update
    if str(PY_DIR) not in sys.path:
        sys.path.insert(0, str(PY_DIR))
    # self_update 里 `import fetch_resources`：确保加载的是 APK 内这一份
    _load_module("fetch_resources", FETCH_PY)
    _self_update = _load_module("self_update", SELF_UPDATE_PY)
    return _self_update


def check_module_purity():
    text = _read(SELF_UPDATE_PY)
    for banned in ("import android", "from android", "import java", "android.*"):
        if banned in text:
            raise AssertionError("self_update.py 引入了设备专属库：%s" % banned)
    mod = load_self_update()
    for attr in ("DEFAULT_BASE", "LATEST_NAME", "APK_NAME", "MAX_LATEST_BYTES",
                 "normalize_base", "parse_latest", "check", "download"):
        if not hasattr(mod, attr):
            raise AssertionError("self_update 缺少 %s" % attr)
    if mod.DEFAULT_BASE != "https://github.com/molt213/GF-server/releases/latest/download":
        raise AssertionError("DEFAULT_BASE 与约定不一致")
    if mod.LATEST_NAME != "latest.json" or mod.APK_NAME != "app-debug.apk":
        raise AssertionError("LATEST_NAME/APK_NAME 与约定不一致")
    if mod.MAX_LATEST_BYTES != 65536:
        raise AssertionError("MAX_LATEST_BYTES 不是 65536")
    if not str(mod.FR.__file__).endswith("fetch_resources.py"):
        raise AssertionError("self_update 未复用 fetch_resources 模块")
    if "ALLOW_LOCAL" in text:
        raise AssertionError("self_update 出现本地源放行开关")
    # 更新源不能放宽到 allow_local；且必须强制「即使有代理也按公网判定」
    if not re.search(r"FR\.validate_url\(url,\s*False,\s*False\)", text):
        raise AssertionError(
            "validate_public_url 未以 allow_local=False / via_proxy=False 校验")
    if re.search(r"validate_url\(base,\s*False,\s*bool\(proxy_norm\)\)", text):
        raise AssertionError("normalize_base 仍把 via_proxy 传给 validate_url（代理可绕过）")
    if not re.search(r"def open_public_url", text):
        raise AssertionError("缺少更新器专用 open_public_url")
    return "复用 fetch_resources，allow_local 恒 False，代理不参与放行判定"


def check_parse_latest():
    mod = load_self_update()
    good = {
        "versionCode": 2,
        "versionName": "0.2.0",
        "sha256": "A" * 64,
        "size": 12345,
        "apk": "app-debug.apk",
        "notes": "新增更新页",
    }
    parsed = mod.parse_latest(json.dumps(good))
    if parsed["sha256"] != "a" * 64:
        raise AssertionError("sha256 未统一小写")
    if parsed["size"] != 12345 or parsed["versionCode"] != 2:
        raise AssertionError("parse_latest 数值字段解析错误")
    if parsed["apk"] != "app-debug.apk":
        raise AssertionError("apk 字段解析错误")
    if parsed["notes"] != "新增更新页":
        raise AssertionError("notes 解析错误")

    bad_cases = []
    for key in ("versionCode", "versionName", "sha256", "size", "apk"):
        broken = dict(good)
        broken.pop(key)
        bad_cases.append((key + " 缺失", broken))
    bad_cases += [
        ("versionCode=0", dict(good, versionCode=0)),
        ("versionCode 字符串", dict(good, versionCode="2")),
        ("versionName 空", dict(good, versionName="  ")),
        ("sha256 短", dict(good, sha256="ab" * 31)),
        ("sha256 非 hex", dict(good, sha256="z" * 64)),
        ("size=0", dict(good, size=0)),
        ("size 负数", dict(good, size=-5)),
        ("apk 改名", dict(good, apk="other.apk")),
        ("apk 路径", dict(good, apk="../app-debug.apk")),
        ("notes 过长", dict(good, notes="字" * 2001)),
        ("notes 非字符串", dict(good, notes=123)),
        ("顶层不是对象", [good]),
    ]
    for label, payload in bad_cases:
        try:
            mod.parse_latest(json.dumps(payload, ensure_ascii=False))
        except ValueError:
            continue
        raise AssertionError("非法 latest.json 未被拒：%s" % label)
    for label, raw in (("坏 JSON", "{not json"), ("超长", "x" * 65537)):
        try:
            mod.parse_latest(raw)
        except ValueError:
            continue
        raise AssertionError("非法内容未被拒：%s" % label)
    try:
        mod.parse_latest(b"\xff\xfe bad utf8")
    except ValueError:
        pass
    else:
        raise AssertionError("非 UTF-8 字节未被拒")
    # size 上限：恶意清单不能驱动超长下载
    if not hasattr(mod, "MAX_APK_BYTES"):
        raise AssertionError("self_update 缺少 MAX_APK_BYTES 上限常量")
    if mod.MAX_APK_BYTES > (1 << 30):
        raise AssertionError("MAX_APK_BYTES 超过 1 GiB：%d" % mod.MAX_APK_BYTES)
    for huge in (mod.MAX_APK_BYTES + 1, 999999999999999):
        try:
            mod.parse_latest(json.dumps(dict(good, size=huge)))
        except ValueError as exc:
            if "上限" not in str(exc):
                raise AssertionError("size 超限的错误原因不清楚：%s" % exc)
            continue
        raise AssertionError("size 超限未被拒：%d" % huge)
    # 正好等于上限应接受（边界不能误杀）
    edge = mod.parse_latest(json.dumps(dict(good, size=mod.MAX_APK_BYTES)))
    if edge["size"] != mod.MAX_APK_BYTES:
        raise AssertionError("size 边界值解析错误")
    # versionCode / versionName 也要有边界（超出 Android int 范围的值直接拒）
    if not hasattr(mod, "MAX_VERSION_CODE") or not hasattr(mod, "MAX_NAME_CHARS"):
        raise AssertionError("缺少 MAX_VERSION_CODE / MAX_NAME_CHARS 上限常量")
    if mod.MAX_VERSION_CODE != (1 << 31) - 1:
        raise AssertionError("MAX_VERSION_CODE 不是 2^31-1：%r" % mod.MAX_VERSION_CODE)
    for huge_code in (mod.MAX_VERSION_CODE + 1, 2147483648, 10000000000):
        try:
            mod.parse_latest(json.dumps(dict(good, versionCode=huge_code)))
        except ValueError as exc:
            if "versionCode" not in str(exc):
                raise AssertionError("versionCode 超限错误原因不清：%s" % exc)
            continue
        raise AssertionError("versionCode 超限未被拒：%d" % huge_code)
    try:
        mod.parse_latest(json.dumps(dict(good, versionName="v" * 5000)))
    except ValueError as exc:
        if "versionName" not in str(exc):
            raise AssertionError("versionName 超长错误原因不清：%s" % exc)
    else:
        raise AssertionError("versionName 超长未被拒")
    # 边界值本身应通过
    if mod.parse_latest(json.dumps(dict(good, versionCode=mod.MAX_VERSION_CODE,
                                        versionName="v" * mod.MAX_NAME_CHARS)))["versionCode"] \
            != mod.MAX_VERSION_CODE:
        raise AssertionError("versionCode/versionName 边界值被误拒")
    return "合法解析 + %d 类非法输入全部拒绝（含 size/versionCode/versionName 上限）" % (
        len(bad_cases) + 6)


def check_dns_and_malformed_url_errors():
    """A 复核：DNS 解析失败与畸形 URL 只给纯中文原因，原始英文/URL 串只写日志。"""
    mod = load_self_update()

    def has_cjk(text):
        return any("\u4e00" <= ch <= "\u9fff" for ch in text)

    raw_tokens = ("nonexistent-host-xyz", "getaddrinfo", "Errno", "Invalid IPv6",
                  "[bad", "原始错误")
    # validate_public_url 的 DNS 失败 → 纯中文 ValueError
    try:
        mod.validate_public_url("https://nonexistent-host-xyz.invalid/upd")
    except ValueError as exc:
        msg = str(exc)
        if not has_cjk(msg) or "无法解析" not in msg:
            raise AssertionError("DNS 失败未给出中文原因：%s" % msg)
        for bad in raw_tokens:
            if bad in msg:
                raise AssertionError("DNS 失败文案泄漏原始串 %r：%s" % (bad, msg))
    else:
        raise AssertionError("validate_public_url 未拒绝无法解析的主机")
    # check() JSON 语义
    result = json.loads(mod.check("https://nonexistent-host-xyz.invalid/upd", "", 3, ""))
    err = result.get("error", "")
    if result.get("ok") or "无法解析" not in err:
        raise AssertionError("check() DNS 失败未返回中文 JSON：%r" % result)
    for bad in raw_tokens:
        if bad in err:
            raise AssertionError("check() DNS 失败泄漏原始串 %r：%s" % (bad, err))
    # 畸形 URL（urlparse 抛英文 ValueError）
    for bad_url in ("http://[bad/upd", "http://[bad/x"):
        try:
            mod.normalize_base(bad_url)
        except ValueError as exc:
            msg = str(exc)
            if not has_cjk(msg):
                raise AssertionError("畸形 URL 未给出中文原因：%s" % msg)
            for bad in ("Invalid IPv6", "[bad"):
                if bad in msg:
                    raise AssertionError("畸形 URL 文案泄漏原始串 %r：%s" % (bad, msg))
        else:
            raise AssertionError("normalize_base 未拒绝畸形 URL：%s" % bad_url)
        result = json.loads(mod.check(bad_url, "", 3, ""))
        err = result.get("error", "")
        if result.get("ok") or not has_cjk(err) or "Invalid IPv6" in err:
            raise AssertionError("check() 畸形 URL 文案泄漏或错误：%r" % result)
    # _http_reason 的 ValueError 分支：含中文自写消息才透传
    if "Invalid IPv6" in mod._http_reason(ValueError("Invalid IPv6 URL")):
        raise AssertionError("_http_reason 透传未翻译的英文 ValueError")
    if mod._http_reason(ValueError("更新源为空")) != "更新源为空":
        raise AssertionError("_http_reason 未透传自写中文 ValueError")
    # 非法代理端口（parsed.port 抛英文 ValueError）：normalize_base/check/download
    # 必须只返回中文，不得出现 Port could not / Port out of range / invalid literal
    raw_port_tokens = ("Port could not", "Port out of range", "invalid literal",
                       "Invalid IPv6")
    for bad_proxy in ("http://127.0.0.1:abc", "http://127.0.0.1:99999"):
        try:
            mod.normalize_base("https://github.com/a/b", bad_proxy)
        except ValueError as exc:
            msg = str(exc)
            if not has_cjk(msg):
                raise AssertionError("非法代理端口未给中文原因：%s" % msg)
            for bad in raw_port_tokens:
                if bad in msg:
                    raise AssertionError("非法代理端口文案泄漏 %r：%s" % (bad, msg))
        else:
            raise AssertionError("normalize_base 未拒绝非法代理端口：%s" % bad_proxy)
        result = json.loads(mod.check("https://github.com/a/b", "", 3, bad_proxy))
        err = result.get("error", "")
        if result.get("ok") or not has_cjk(err) or any(b in err for b in raw_port_tokens):
            raise AssertionError("check() 非法代理端口文案泄漏或错误：%r" % result)
        with tempfile.TemporaryDirectory() as td:
            dres = json.loads(mod.download("https://github.com/a/b", td, 100,
                                           "0" * 64, bad_proxy))
            derr = dres.get("error", "")
            if dres.get("ok") or not derr.startswith("下载更新包失败：") or not has_cjk(derr):
                raise AssertionError("download() 非法代理端口未返回中文错误：%r" % dres)
            for bad in raw_port_tokens:
                if bad in derr:
                    raise AssertionError("download() 非法代理端口文案泄漏 %r：%s"
                                         % (bad, derr))
    return "DNS 失败/畸形 URL/非法代理端口均只返回纯中文错误；原始串只写日志"


def check_normalize_base():
    mod = load_self_update()
    ok_cases = [
        "https://github.com/molt213/GF-server/releases/latest/download",
        "https://github.com/molt213/GF-server/releases/latest/download/",
        "https://github.com/molt213/GF-server/releases/download/v0.2.0-rc",
        "  https://example.com/updates  ",
    ]
    for base in ok_cases:
        got = mod.normalize_base(base)
        if got.endswith("/") or got != base.strip().rstrip("/"):
            raise AssertionError("normalize_base 未正确去斜杠：%r -> %r" % (base, got))
    bad_cases = [
        "file:///tmp/update",
        "ftp://example.com/x",
        "http://127.0.0.1:8080",
        "http://localhost/x",
        "http://10.0.0.1/x",
        "http://172.16.5.4/x",
        "http://192.168.1.1/x",
        "http://169.254.169.254/x",
        "http://[::1]/x",
        "http://0.0.0.0/x",
        "https://user:pass@example.com/x",
        "https://example.com/x?a=1",
        "https://example.com/x#frag",
        "",
        "github.com/molt213/GF-server",
    ]
    for base in bad_cases:
        try:
            mod.normalize_base(base)
        except ValueError:
            continue
        raise AssertionError("非法更新源未被拒：%r" % base)
    # 代理是通道：目标仍是本地/内网时依旧拒绝（不能靠填代理绕过）。
    # 2026-12-18 复核缺口：旧实现把 via_proxy 传给 fetch_resources.validate_url，
    # 域名类内网目标（localhost / *.local / nip.io）在配置代理后被整体放行。
    # 这里必须覆盖这些「解析到内网」的域名，而不只是 IP 字面量。
    proxy = "http://10.0.2.2:12000"
    proxy_local = "http://127.0.0.1:7890"
    proxy_bypass_cases = [
        "http://127.0.0.1:8000",
        "http://192.168.1.9/upd",
        "http://localhost:10080/upd",
        "http://localhost/upd",
        "http://127.0.0.1.nip.io/upd",
        "http://printer.local/upd",
        "http://LOCALHOST/upd",
        "http://10.0.0.5/upd",
        "http://169.254.169.254/latest",
        "http://[::1]/upd",
        "http://0.0.0.0/upd",
    ]
    for base in proxy_bypass_cases:
        for px in (proxy, proxy_local):
            try:
                mod.normalize_base(base, px)
            except ValueError:
                continue
            raise AssertionError("带代理时内网/环回更新源未被拒：%r（代理 %s）"
                                 % (base, px))
    # validate_public_url 本身也必须拒绝（不允许单独被调用绕过）
    for base in ("http://localhost:10080/upd", "http://127.0.0.1.nip.io/upd"):
        try:
            mod.validate_public_url(base)
        except ValueError:
            continue
        raise AssertionError("validate_public_url 未拒绝内网域名：%r" % base)
    # 公网域名 + 代理仍应放行（不能把正常用法一起拦掉）
    if mod.normalize_base("https://github.com/molt213/GF-server/releases/latest/download",
                          proxy) != \
            "https://github.com/molt213/GF-server/releases/latest/download":
        raise AssertionError("带代理时合规公网更新源被误拒")
    if mod.latest_url(ok_cases[0]) != ok_cases[0] + "/latest.json":
        raise AssertionError("latest_url 拼接错误")
    if mod.apk_url(ok_cases[0]) != ok_cases[0] + "/app-debug.apk":
        raise AssertionError("apk_url 拼接错误")
    return "%d 合规 + %d 非法源；代理下 %d 个内网/环回域名全部拒绝" % (
        len(ok_cases), len(bad_cases), len(proxy_bypass_cases))


def check_redirect_guard():
    """更新器的重定向处理器必须逐跳按公网校验（不能走 via_proxy 放宽）。"""
    mod = load_self_update()
    text = _read(SELF_UPDATE_PY)
    if "class PublicOnlyRedirect" not in text:
        raise AssertionError("缺少更新器专用重定向处理器")
    if "validate_public_url(newurl)" not in text:
        raise AssertionError("重定向请求未逐跳复验")
    if not re.search(r"def open_public_url", text):
        raise AssertionError("缺少 open_public_url")
    if re.search(r"FR\.open_url\(", text):
        raise AssertionError("更新器仍在用 FR.open_url（via_proxy 会放宽域名判定）")
    handler = mod.PublicOnlyRedirect()
    for bad in ("http://127.0.0.1/x", "http://localhost:10080/x",
                "http://printer.local/x", "file:///etc/passwd"):
        try:
            handler.redirect_request(None, None, 302, "Found", {}, bad)
        except ValueError:
            continue
        raise AssertionError("重定向到非法目标未被拒：%r" % bad)
    return "PublicOnlyRedirect 逐跳校验，内网/非 http(s) 重定向一律拒绝"


def check_decide_update():
    mod = load_self_update()
    latest = {"versionCode": 2, "sha256": "b" * 64}
    cases = [
        ("同 sha", "B" * 64, 2, False, "same"),
        ("低版本", "c" * 64, 3, False, "older"),
        ("不同 sha 同版本", "c" * 64, 2, True, "ok"),
        ("不同 sha 更高版本", "c" * 64, 1, True, "ok"),
        ("当前 sha 为空", "", 1, True, "ok"),
    ]
    for label, sha, code, want_available, want_reason in cases:
        got_available, got_reason = mod.decide_update(latest, sha, code)
        if got_available != want_available or got_reason != want_reason:
            raise AssertionError("%s 判定错误：%r/%r" % (label, got_available, got_reason))
    # 防降级优先于 sha 相同？同 sha 先判 same（已是最新），语义固定
    return "%d 种组合判定正确（same/older/ok）" % len(cases)


def check_file_helpers():
    mod = load_self_update()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "app-debug.apk"
        payload = b"gfserver-update-payload" * 1024
        path.write_bytes(payload)
        sha = hashlib.sha256(payload).hexdigest()
        if mod.sha256_file(path) != sha:
            raise AssertionError("sha256_file 与 hashlib 不一致")
        ok, reason = mod.verify_file(path, len(payload), sha.upper())
        if not ok:
            raise AssertionError("正确文件校验失败：%s" % reason)
        ok, reason = mod.verify_file(path, len(payload), "0" * 64)
        if ok or "SHA-256" not in reason:
            raise AssertionError("sha 不符未被发现")
        ok, reason = mod.verify_file(path, len(payload) + 1, sha)
        if ok or "大小" not in reason:
            raise AssertionError("大小不符未被发现")
        ok, _ = mod.verify_file(Path(tmp) / "missing.apk", 1, sha)
        if ok:
            raise AssertionError("不存在的文件被判为通过")
        bad_sha_ok, _ = mod.verify_file(path, len(payload), "not-a-sha")
        if bad_sha_ok:
            raise AssertionError("非法期望 sha 被判为通过")
    return "sha256/size 校验（匹配、摘要不符、大小不符、缺失、非法期望）"


def check_progress_json():
    mod = load_self_update()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "progress.json"
        mod.write_progress(path, "download", "app-debug.apk", 1024, 4096)
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("phase", "label", "done", "total", "ts"):
            if key not in data:
                raise AssertionError("进度 JSON 缺少字段 %s" % key)
        if data["phase"] != "download" or data["done"] != 1024 or data["total"] != 4096:
            raise AssertionError("进度 JSON 内容错误：%r" % data)
        if not isinstance(data["ts"], int):
            raise AssertionError("进度 ts 不是整数秒")
        if (Path(tmp) / "progress.tmp").exists() or \
                (Path(tmp) / "progress.json.tmp").exists():
            raise AssertionError("临时进度文件未清理（原子写失败）")
        mod.write_progress(path, "error", "下载失败", 0, 0, error="HTTP 404")
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["phase"] != "error" or "404" not in data.get("error", ""):
            raise AssertionError("错误进度未写入 error 字段")
        mod.write_progress(path, "done", "完成", 4096, 4096)
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["phase"] != "done" or data["done"] != 4096:
            raise AssertionError("done 进度写入错误")
    return "phase/label/done/total/ts/error 与原子写（.tmp 不残留）"


class _FakeResponse:
    def __init__(self, body):
        self._body = body
        self.headers = {}

    def read(self, n=-1):
        if n is None or n < 0:
            out, self._body = self._body, b""
            return out
        out, self._body = self._body[:n], self._body[n:]
        return out

    def getcode(self):
        return 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def check_check_json_offline():
    mod = load_self_update()
    good = {
        "versionCode": 2,
        "versionName": "0.2.0",
        "sha256": "d" * 64,
        "size": 4096,
        "apk": "app-debug.apk",
        "notes": "更新说明",
    }
    body = json.dumps(good).encode("utf-8")
    original = mod.open_public_url
    calls = []

    def fake_open(url, proxy_norm=None, headers=None):
        calls.append((url, proxy_norm))
        if not url.endswith("/latest.json"):
            raise AssertionError("check 请求的不是 latest.json：%s" % url)
        return _FakeResponse(body)

    try:
        mod.open_public_url = fake_open
        result = json.loads(mod.check("https://example.com/upd", "e" * 64, 1, ""))
        if not result.get("ok"):
            raise AssertionError("check 正常路径返回失败：%r" % result)
        if not result.get("updateAvailable") or result.get("reason") != "ok":
            raise AssertionError("check 未判定出新版本：%r" % result)
        if result.get("apkUrl") != "https://example.com/upd/app-debug.apk":
            raise AssertionError("check 的 apkUrl 不是同目录固定文件名：%r" % result)
        if result.get("latestUrl") != "https://example.com/upd/latest.json":
            raise AssertionError("check 的 latestUrl 错误")
        if result["latest"]["notes"] != "更新说明":
            raise AssertionError("check 未透传 notes")

        # 同 sha → 不更新
        result = json.loads(mod.check("https://example.com/upd", "D" * 64, 2, ""))
        if result.get("updateAvailable") or result.get("reason") != "same":
            raise AssertionError("同 sha 未判定为已是最新：%r" % result)

        # 内网源（含配置代理）→ 失败 JSON，且不发起请求
        for base, proxy in (("http://127.0.0.1:9000", ""),
                            ("http://127.0.0.1:9000", "http://10.0.2.2:12000"),
                            ("http://localhost:10080/upd", "http://10.0.2.2:12000"),
                            ("http://printer.local/upd", "http://10.0.2.2:12000")):
            calls.clear()
            result = json.loads(mod.check(base, "", 1, proxy))
            if result.get("ok") or not result.get("error"):
                raise AssertionError("内网更新源未被拒：%r（代理 %r）" % (base, proxy))
            if calls:
                raise AssertionError("内网源被拒前仍发起了请求：%r" % base)

        # 网络异常 → 中文错误 JSON（原始英文串只写日志，不得拼进给用户的原因）
        def boom(url, proxy_norm=None, headers=None):
            raise OSError("connection refused")

        mod.open_public_url = boom
        result = json.loads(mod.check("https://example.com/upd", "", 1, ""))
        err = result.get("error", "")
        if result.get("ok") or "连接被拒绝" not in err:
            raise AssertionError("网络异常未返回中文原因：%r" % result)
        if "connection refused" in err:
            raise AssertionError("网络异常错误文案泄漏原始英文串：%r" % result)

        # 超大 latest.json → 失败（必须真正走到 open_public_url 的响应体，
        # 不能沿用上面 boom 的连接失败来「顺带」通过）
        oversized_requests = []

        def oversized(url, proxy_norm=None, headers=None):
            oversized_requests.append(url)
            return _FakeResponse(b"{" + b" " * 65536)

        mod.open_public_url = oversized
        result = json.loads(mod.check("https://example.com/upd", "", 1, ""))
        if not oversized_requests:
            raise AssertionError("超大清单断言没有真正发起请求（空跑）")
        if result.get("ok"):
            raise AssertionError("超大 latest.json 未被拒")
        if "65536" not in result.get("error", ""):
            raise AssertionError(
                "超大清单的错误原因不是尺寸上限（说明没测到上限）：%r" % result)
        if "connection refused" in result.get("error", ""):
            raise AssertionError("超大清单断言仍被连接失败蒙混通过")
    finally:
        mod.open_public_url = original
    return "check() 成功/same/代理下内网源/网络异常/超大清单(真实超限) 均为 JSON"


class _RangeResponse:
    """假的 HTTP 响应：支持 read(n) 切片与 Range 续传（206）。"""

    def __init__(self, body, code=200):
        self._body = body
        self.code = code
        self.headers = {}

    def read(self, n=-1):
        if n is None or n < 0:
            out, self._body = self._body, b""
            return out
        out, self._body = self._body[:n], self._body[n:]
        return out

    def getcode(self):
        return self.code

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def check_download_execution():
    """真实执行 download()：假传输，覆盖续传/坏包/截断/内网源。

    旧版本这里只做源码文本匹配，属于空跑；现在必须实际落文件并断言副作用。
    """
    mod = load_self_update()
    payload = bytes(range(256)) * 600          # 153600 字节，确定性内容
    sha = hashlib.sha256(payload).hexdigest()
    original = mod.open_public_url
    seen = []

    def make_transport(body, code=200, range_ok=True):
        def transport(url, proxy_norm=None, headers=None):
            headers = headers or {}
            seen.append((url, dict(headers)))
            rng = headers.get("Range")
            if rng:
                if not range_ok:
                    return _RangeResponse(body, 200)     # 不认 Range
                start = int(rng.split("=")[1].split("-")[0])
                return _RangeResponse(body[start:], 206)
            return _RangeResponse(body, code)
        return transport

    try:
        with tempfile.TemporaryDirectory() as tmp:
            # 1) 正常下载 + 续传：先放半截 .part，必须带 Range 并从 206 接上
            dest = Path(tmp) / "ok"
            dest.mkdir()
            (dest / "app-debug.apk.part").write_bytes(payload[:40000])
            seen.clear()
            mod.open_public_url = make_transport(payload)
            result = json.loads(mod.download(
                "https://example.com/upd", str(dest), len(payload), sha, ""))
            if not result.get("ok"):
                raise AssertionError("download 正常路径失败：%r" % result)
            if (dest / "app-debug.apk").read_bytes() != payload:
                raise AssertionError("download 落盘内容与源不一致")
            if (dest / "app-debug.apk.part").exists():
                raise AssertionError("download 成功后 .part 未清理")
            if not seen or not seen[0][1].get("Range"):
                raise AssertionError("续传未发送 Range 头")
            progress = json.loads((dest / "progress.json").read_text(encoding="utf-8"))
            if progress.get("phase") != "done" or progress.get("done") != len(payload):
                raise AssertionError("download 成功进度不是 done：%r" % progress)

            # 2) 服务端不认 Range（回 200）：必须截断重写，不能拼接出坏文件
            dest2 = Path(tmp) / "norange"
            dest2.mkdir()
            (dest2 / "app-debug.apk.part").write_bytes(payload[:40000])
            mod.open_public_url = make_transport(payload, range_ok=False)
            result = json.loads(mod.download(
                "https://example.com/upd", str(dest2), len(payload), sha, ""))
            if not result.get("ok"):
                raise AssertionError("非 206 截断重下失败：%r" % result)
            if (dest2 / "app-debug.apk").read_bytes() != payload:
                raise AssertionError("非 206 时拼接出了坏文件")

            # 3) 摘要不符：重下一次仍不符 → ok=false，且不得留下可安装的 APK
            dest3 = Path(tmp) / "badsha"
            dest3.mkdir()
            mod.open_public_url = make_transport(payload)
            result = json.loads(mod.download(
                "https://example.com/upd", str(dest3), len(payload), "0" * 64, ""))
            if result.get("ok"):
                raise AssertionError("sha 不符仍报成功")
            for name in ("app-debug.apk", "app-debug.apk.part"):
                if (dest3 / name).exists():
                    raise AssertionError("坏包残留：%s" % name)
            progress = json.loads((dest3 / "progress.json").read_text(encoding="utf-8"))
            if progress.get("phase") != "error" or not progress.get("error"):
                raise AssertionError("失败进度未写 phase=error：%r" % progress)

            # 4) 响应体短于期望（截断）：ok=false 且无可安装 APK
            dest4 = Path(tmp) / "short"
            dest4.mkdir()
            mod.open_public_url = make_transport(payload[:1000])
            result = json.loads(mod.download(
                "https://example.com/upd", str(dest4), len(payload), sha, ""))
            if result.get("ok"):
                raise AssertionError("短包仍报成功")
            if (dest4 / "app-debug.apk").exists():
                raise AssertionError("短包留下了可安装 APK")

            # 5) 超大响应体（与清单 size 不符）：必须中止，不得超写
            dest5 = Path(tmp) / "oversize"
            dest5.mkdir()
            mod.open_public_url = make_transport(payload + b"X" * 5000)
            result = json.loads(mod.download(
                "https://example.com/upd", str(dest5), len(payload), sha, ""))
            if result.get("ok"):
                raise AssertionError("超长响应仍报成功")
            if (dest5 / "app-debug.apk").exists():
                raise AssertionError("超长响应留下了可安装 APK")

            # 6) size 超上限 / 内网源：直接拒绝且不发请求
            seen.clear()
            result = json.loads(mod.download(
                "https://example.com/upd", str(Path(tmp) / "huge"),
                mod.MAX_APK_BYTES + 1, sha, ""))
            if result.get("ok") or "上限" not in result.get("error", ""):
                raise AssertionError("size 超上限未被拒：%r" % result)
            if seen:
                raise AssertionError("size 超上限仍发起了请求")
            for base, proxy in (("http://127.0.0.1:9000", ""),
                                ("http://localhost:10080/upd",
                                 "http://10.0.2.2:12000")):
                seen.clear()
                result = json.loads(mod.download(
                    base, str(Path(tmp) / "lan"), len(payload), sha, proxy))
                if result.get("ok"):
                    raise AssertionError("内网下载源未被拒：%r（代理 %r）"
                                         % (base, proxy))
                if seen:
                    raise AssertionError("内网下载源被拒前仍发起请求：%r" % base)
    finally:
        mod.open_public_url = original
    return "实跑 download：续传/非206截断/坏sha/短包/超长/上限/内网源 7 种路径"


def check_download_contract():
    text = _read(SELF_UPDATE_PY)
    if "app-debug.apk.part" not in text and 'APK_NAME + ".part"' not in text:
        raise AssertionError("下载未使用 .part 临时文件")
    if "os.replace(" not in text:
        raise AssertionError("下载未用 os.replace 落成正式文件")
    if 'headers["Range"]' not in text:
        raise AssertionError("下载未带 Range 续传")
    if "!= 206" not in text:
        raise AssertionError("非 206 未截断重下")
    if "have = 0" not in text:
        raise AssertionError("非 206 时未把续传起点归零")
    if "DOWNLOAD_ROUNDS = 3" not in text:
        raise AssertionError("网络重试轮数不是 3")
    if "url = base + \"/\" + APK_NAME" not in text:
        raise AssertionError("APK 不是从 base 固定文件名下载")
    # 下载路径必须用 open_public_url（FR.open_url 在代理下会放宽域名判定）
    if re.search(r"FR\.open_url\(", text):
        raise AssertionError("下载仍在用 FR.open_url")
    if "open_public_url(apk_url_" not in text:
        raise AssertionError("下载未用 open_public_url 校验目标")
    if "json.loads" in text.split("def download", 1)[1] and "latest" in \
            text.split("def download", 1)[1]:
        raise AssertionError("download 疑似从 latest.json 读 URL")
    if "for attempt in (1, 2)" not in text:
        raise AssertionError("校验失败后未从头重下一次")
    if not re.search(r'part_path\.unlink\(missing_ok=True\)', text):
        raise AssertionError("校验失败未删除坏包")
    return "Range 续传、非 206 截断、3 轮重试、校验失败重下、固定文件名"


# ------------------------------------------------------------------ 发布元数据

def check_http_reason_user_friendly():
    """_http_reason 只返回纯中文原因；原始 SSL/网络串不得出现在返回文案里。"""
    mod = load_self_update()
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
                 "timed out", "Connection refused", "urlopen error", "原始错误",
                 "Traceback")
    for exc in cases:
        out = mod._http_reason(exc)
        if not any("\u4e00" <= ch <= "\u9fff" for ch in out):
            raise AssertionError("_http_reason 返回非中文：%s" % out)
        for bad in forbidden:
            if bad in out:
                raise AssertionError("_http_reason 泄漏原始串 %r：%s" % (bad, out))
    return "_http_reason 对 SSL/证书/超时/拒绝/断连均只返回中文，原始串只进日志"


def check_gen_latest_json():
    if not APK.is_file():
        raise AssertionError("APK 不存在，无法验证 gen_latest_json：%s" % APK)
    sys.path.insert(0, str(TOOLS))
    gen = _load_module("gen_latest_json", GEN_LATEST)
    if not hasattr(gen, "build_manifest"):
        raise AssertionError("gen_latest_json 未提供 build_manifest")
    manifest = gen.build_manifest(APK)
    version_code, version_name = gen.read_version()
    if version_code != 3 or version_name != "0.2.1":
        raise AssertionError("gen_latest_json 读到的版本不是 3 / 0.2.1")
    expected_sha = hashlib.sha256(APK.read_bytes()).hexdigest()
    if manifest["sha256"] != expected_sha:
        raise AssertionError("清单 sha256 与 APK 不一致")
    if manifest["size"] != APK.stat().st_size:
        raise AssertionError("清单 size 与 APK 不一致")
    if manifest["apk"] != "app-debug.apk":
        raise AssertionError("清单 apk 字段不是 app-debug.apk")
    if manifest["versionCode"] != 3 or manifest["versionName"] != "0.2.1":
        raise AssertionError("清单版本字段错误")
    if not manifest["notes"].strip():
        raise AssertionError("默认 notes 为空")
    for banned in ("私服", "sf", "破解"):
        if banned in manifest["notes"]:
            raise AssertionError("notes 出现敏感词：%s" % banned)

    # 走真实 CLI，输出到临时目录，重复生成必须字节一致
    import subprocess
    with tempfile.TemporaryDirectory() as tmp:
        out1 = Path(tmp) / "a" / "latest.json"
        out2 = Path(tmp) / "b" / "latest.json"
        for out in (out1, out2):
            subprocess.run([sys.executable, "-X", "utf8", "-I", str(GEN_LATEST),
                            "--apk", str(APK), "--out", str(out), "--notes",
                            "测试更新说明"],
                           check=True, capture_output=True)
        raw1 = out1.read_bytes()
        raw2 = out2.read_bytes()
        if raw1 != raw2:
            raise AssertionError("同一 APK 重复生成的 latest.json 字节不一致")
        if not raw1.endswith(b"\n"):
            raise AssertionError("latest.json 末尾没有换行")
        if b"\r\n" in raw1:
            raise AssertionError("latest.json 用了 CRLF")
        data = json.loads(raw1.decode("utf-8"))
        if data["notes"] != "测试更新说明":
            raise AssertionError("CLI --notes 未生效")
        if list(data.keys()) != ["versionCode", "versionName", "sha256", "size",
                                 "apk", "notes"]:
            raise AssertionError("latest.json 字段/顺序与约定不一致：%r" % list(data))
        if "\\u" in raw1.decode("utf-8"):
            raise AssertionError("latest.json 把中文转义了（ensure_ascii 未关）")
        if not re.search(rb'\n  "versionCode"', raw1):
            raise AssertionError("latest.json 不是 indent=2")
    return "字段/顺序/UTF-8/indent/末尾换行/可重复，notes 无敏感词"


def check_apk_payload_clean():
    """APK 的 Python 载荷只允许 *.py 与正常目录，不得夹带 .pyc/.mimosa 等元数据。"""
    if not APK.is_file():
        raise AssertionError("APK 不存在：%s" % APK)
    import io
    import zipfile
    with zipfile.ZipFile(APK) as outer:
        data = outer.read("assets/chaquopy/app.imy")
    with zipfile.ZipFile(io.BytesIO(data)) as inner:
        names = inner.namelist()
        contents = {n: inner.read(n) for n in names if n.endswith(".py")}
    if "self_update.py" not in names:
        raise AssertionError("APK 内没有 self_update.py")
    if "fetch_resources.py" not in names:
        raise AssertionError("APK 内没有 fetch_resources.py")
    dirty = [n for n in names if n.endswith(".pyc") or "__pycache__" in n]
    if dirty:
        raise AssertionError("APK 内混入字节码：%s" % dirty)
    bad_entries = []
    for n in names:
        if n.endswith("/"):
            if n.startswith(".") or ".mimosa" in n or "__pycache__" in n:
                bad_entries.append(n)
            continue
        if n.startswith(".") or "/" in n or not n.endswith(".py"):
            bad_entries.append(n)
    if bad_entries:
        raise AssertionError(
            "APK Python 载荷含非 *.py 条目（工作区元数据/.mimosa 等）：%s" % bad_entries)
    for src in sorted(PY_DIR.glob("*.py")):
        got = contents.get(src.name)
        if got is None:
            raise AssertionError("APK 内缺少 %s" % src.name)
        if got != src.read_bytes():
            raise AssertionError(
                "APK Python 载荷 %s 与源文件字节不一致（改了源码未重建 APK）" % src.name)
    return ("载荷仅含 %d 个 .py 且与源码逐字节一致；无 .pyc/__pycache__/.mimosa 等条目"
            % len(contents))


def check_autoupdate_cache_source_bound():
    """B：自动检查缓存必须绑定归一化后的更新源；换源时清理旧缓存。"""
    a = _read(JAVA_DIR / "AutoUpdate.java")
    b = _read(ADMIN_JAVA)
    for tok in ('KEY_BASE = "base"', "putString(KEY_BASE", "getString(KEY_BASE",
                "SelfUpdate.updateBase(ctx)", "static String normBase(",
                "public static void clearCache(Context ctx)"):
        if tok not in a:
            raise AssertionError("AutoUpdate 未把缓存绑定更新源：缺少 %s" % tok)
    if not re.search(r"cachedResult\s*\([^)]*\)\s*\{.*?savedBase\.equals\(currentBase\)",
                     a, re.S):
        raise AssertionError("AutoUpdate.cachedResult 未校验缓存 base 与当前更新源一致")
    m = re.search(r"private void showUpdateSourceDialog\(\)\s*\{", b)
    if not m:
        raise AssertionError("AdminActivity 缺少 showUpdateSourceDialog")
    tail = b[m.end():m.end() + 4500]
    if "AutoUpdate.clearCache(this)" not in tail:
        raise AssertionError("AdminActivity 保存新更新源时未清理 gf_update_auto 缓存")
    return "AutoUpdate 缓存绑定归一化 base；换源保存时 clearCache 清理旧来源结果"


def check_apk_freshness():
    if not APK.is_file():
        raise AssertionError("APK 不存在：%s" % APK)
    apk_mtime = APK.stat().st_mtime_ns
    required = [PROVIDER_JAVA, SELF_UPDATE_JAVA, SELF_UPDATE_PY, ADMIN_JAVA,
                MANIFEST, GRADLE, GEN_LATEST, VERIFY_SELF]
    # 2026-12-20 复核（G）：全部 python 源与 java 源（含 fetch_resources.py、
    # AutoUpdate.java、MainActivity.java、PyRuntime.java、ServerService.java）
    # 都纳入新鲜度集合，改任何一份不重建 APK 都会被抓到。
    required += sorted(PY_DIR.glob("*.py"))
    required += sorted(JAVA_DIR.glob("*.java"))
    newest_path, newest = None, -1
    for path in required:
        if not path.is_file():
            raise AssertionError("新鲜度检查缺少源文件：%s" % path)
        mt = path.stat().st_mtime_ns
        if mt > newest:
            newest, newest_path = mt, path
    if apk_mtime < newest:
        raise AssertionError(
            "APK 早于最新源码 mtime，疑似改了源码未重建：APK=%d < %s=%d"
            % (apk_mtime, newest_path.name, newest))
    return "APK 不早于本轮改动的 %d 个源码（最新 %s，含全部 .py/.java）" % (
        len(required), newest_path.name)


CHECKS = [
    ("build.gradle 版本 0.2.1 / versionCode 3", check_gradle_version),
    ("AndroidManifest 安装权限与 provider", check_manifest),
    ("UpdateApkProvider 只读契约", check_provider_contract),
    ("SelfUpdate 校验与安装契约", check_selfupdate_contract),
    ("AdminActivity 第 6 页签契约", check_admin_contract),
    ("self_update.py 纯标准库并复用 fetch_resources", check_module_purity),
    ("parse_latest 合法/非法", check_parse_latest),
    ("normalize_base URL 安全（含代理下内网域名）", check_normalize_base),
    ("DNS 失败/畸形 URL/非法代理端口纯中文错误", check_dns_and_malformed_url_errors),
    ("重定向逐跳公网校验", check_redirect_guard),
    ("decide_update same/older/ok", check_decide_update),
    ("sha256/size 校验辅助", check_file_helpers),
    ("进度 JSON 字段与原子写", check_progress_json),
    ("check() 离线 JSON 语义", check_check_json_offline),
    ("_http_reason 用户可读中文", check_http_reason_user_friendly),
    ("download 实跑（续传/坏包/截断/上限/内网源）", check_download_execution),
    ("download 续传/重试/重下契约", check_download_contract),
    ("gen_latest_json 生成与可重复", check_gen_latest_json),
    ("AutoUpdate 缓存绑定更新源并随换源清理", check_autoupdate_cache_source_bound),
    ("APK Python 载荷仅 .py 且与源码逐字节一致", check_apk_payload_clean),
    ("APK 新鲜度（不早于更新器源码）", check_apk_freshness),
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
