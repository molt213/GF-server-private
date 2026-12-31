"""内置更新器验收（2026-12-18）。

用法：
    python -X utf8 -I tools/verify_self_update.py

覆盖：
  * build.gradle versionCode==5 / versionName=="0.2.3"；
  * AndroidManifest：REQUEST_INSTALL_PACKAGES、UpdateApkProvider（applicationId
    占位符 authorities / exported=false / grantUriPermissions=true）；
  * UpdateApkProvider / SelfUpdate 的安装契约（只读 provider、签名比对、
    GET_SIGNING_CERTIFICATES 兼容、ACTION_VIEW + content://、无 file://）；
  * AdminActivity 第 6 页签与 Python 调用契约；
  * MainActivity：首次启动免费声明（AlertDialog + SharedPreferences 只弹一次）
    与「项目主页」按钮（ACTION_VIEW 打开 https://github.com/molt213/GF-server）；
  * LICENSE 为 PolyForm Noncommercial License 1.0.0、README 标注非商业授权且
    全篇不含「私服」；
  * self_update.py 离线测试：parse_latest / normalize_base URL 安全 /
    decide_update / 文件校验 / 进度 JSON / check() 的 JSON 语义；
  * gen_latest_json.py 对当前构建产物生成清单（字段、可重复、notes）；
  * APK 新鲜度：构建产物不早于本轮改动的源码。

不发起任何真实网络请求：check() 的网络层被临时替换成内存响应。
每项打印 PASS/FAIL，退出码非 0 表示有失败。
"""
import hashlib
import html
import importlib.util
import json
import re
import socket
import ssl
import sys
import tempfile
import unicodedata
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
MAIN_JAVA = JAVA_DIR / "MainActivity.java"
ROOT_LICENSE = ROOT / "LICENSE"
ROOT_README = ROOT / "README.md"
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

def check_gradle_version(gradle_path=None):
    from gen_latest_json import read_version

    code, name = read_version(gradle_path or GRADLE)
    if code != 5:
        raise AssertionError("build.gradle versionCode 不是 5")
    if name != '0.2.3':
        raise AssertionError('build.gradle versionName 不是 "0.2.3"')
    return "versionCode 5 / versionName 0.2.3"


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
    if not re.search(
            r'String\[\]\s+labels\s*=\s*\{\s*"商城"\s*,\s*"资源"\s*,\s*"存档"\s*,'
            r'\s*"日志"\s*,\s*"玩家"\s*\}', text):
        raise AssertionError("底部导航 5 个页签（商城/资源/存档/日志/玩家）缺失或顺序改变")
    for label in ("商城", "资源", "存档", "日志", "玩家"):
        if '"%s"' % label not in text:
            raise AssertionError("原页签 %s 丢失" % label)
    for page in ("buildMallPage()", "buildResourcePage()", "buildSavePage()",
                 "buildLogPage()", "buildPlayerPage()"):
        if page not in text:
            raise AssertionError("原页面构建 %s 丢失" % page)
    if "buildUpdatePage()" not in text:
        raise AssertionError("缺少 buildUpdatePage()")
    if not re.search(
            r'ImageView\s+updateBtn\s*=\s*Ui\.iconButton\(\s*this\s*,'
            r'\s*R\.drawable\.ic_system_update_filled\s*,\s*"软件更新"\s*,'
            r'\s*Ui\.ON_SURFACE\s*,\s*(?:[A-Za-z_]\w*)\s*->\s*selectModule\(\s*5\s*\)\s*\)',
            text):
        raise AssertionError("顶栏缺少「软件更新」入口或未绑定 selectModule(5)")
    if not re.search(r'\bappBar\s*\.\s*addView\(\s*updateBtn\b', text):
        raise AssertionError("「软件更新」顶栏入口未加入 appBar")
    if "pages.addView(updatePage" not in text:
        raise AssertionError("updatePage 未加入 pages")
    if "updatePage.setVisibility(index == 5" not in text:
        raise AssertionError("selectModule 未切换 updatePage")
    if "updatePage.setVisibility(View.GONE)" not in text:
        raise AssertionError("updatePage 初始未隐藏")
    if not re.search(
            r'bottomNav\s*\.\s*setVisibility\(\s*index == 5\s*\?\s*View\.GONE\s*:\s*View\.VISIBLE\s*\)',
            text):
        raise AssertionError("selectModule 未在软件更新页隐藏底部导航")
    if not re.search(
            r'appBarTitle\s*\.\s*setText\(\s*index == 5\s*\?\s*"软件更新"\s*:\s*"管理台"\s*\)',
            text):
        raise AssertionError("selectModule 未把软件更新页标题切为「软件更新」")
    if "updateTabs();" not in text:
        raise AssertionError("selectModule 未刷新底部页签样式")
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
    return ("软件更新顶栏入口(selectModule 5)、5 个底部页签、updatePage 可见性、"
            "按钮文案、Python 调用、1s 轮询、长按配置、onDestroy 清理、older 禁下载")


FIRST_LAUNCH_NOTICE_TEXT = "本软件完全免费，如果你是付费购买获取的，说明你被骗了！"
PROJECT_HOME_URL = "https://github.com/molt213/GF-server"


def _java_method_body(text, header_pattern):
    """按花括号配平截取 Java 方法体（跳过字符串/字符/注释）。

    返回 (header_match, body_text_or_None)。2026-12-22 复核：原实现用固定
    1200/1100 字符窗口截方法体，窗口会越过方法结束把下一方法 openProjectHome
    内的 Toast `.show()` 算进来，「弹窗显示 .show()」断言可能被下一方法蒙混
    通过；这里按花括号精确截到方法结束。
    """
    m = re.search(header_pattern, text)
    if not m:
        return None, None
    i = m.end()
    depth = 1
    j = i
    n = len(text)
    while j < n and depth > 0:
        c = text[j]
        if c == '"':
            j += 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"':
                    j += 1
                    break
                j += 1
            continue
        if c == "'":
            j += 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "'":
                    j += 1
                    break
                j += 1
            continue
        if c == "/" and j + 1 < n and text[j + 1] == "/":
            k = text.find("\n", j)
            if k < 0:
                break
            j = k + 1
            continue
        if c == "/" and j + 1 < n and text[j + 1] == "*":
            k = text.find("*/", j + 2)
            if k < 0:
                break
            j = k + 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return m, text[i:j]
        j += 1
    return m, None


def _run_first_launch_behavior(source):
    """编译并运行 showFirstLaunchNoticeIfNeeded() 真实方法体（假 Android 最小
    桩），验证构造/展示失败不写标记、成功后才持久化、重启不重复展示。"""
    import shutil
    import subprocess
    m, body = _java_method_body(
        source, r'void\s+showFirstLaunchNoticeIfNeeded\s*\(\s*\)\s*\{')
    if not m or body is None:
        raise AssertionError("首次声明事务测试缺少可截取的 showFirstLaunchNoticeIfNeeded()")
    _, lifecycle = _java_method_body(source, r'void\s+onCreate\s*\(\s*Bundle\s+savedInstanceState\s*\)\s*\{')
    _, project = _java_method_body(source, r'void\s+openProjectHome\s*\(\s*\)\s*\{')
    if lifecycle is None or project is None:
        raise AssertionError("缺少可执行的 onCreate 或 openProjectHome")
    javac = shutil.which("javac")
    java = shutil.which("java")
    if not javac or not java:
        raise AssertionError("首次声明事务测试需要 javac/java（当前 PATH 缺失）")
    tmp_root = ROOT / ".tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="first_launch_behavior_",
                                dir=str(tmp_root)))
    try:
        harness = r'''
import java.util.*;
class Bundle { int getInt(String key, int def) { return def; } }
class Build { static class VERSION { static int SDK_INT = 33; } }
class WindowInsets {
    static class Type { static int statusBars() { return 1; } }
    static class Insets { int top; }
    Insets getInsets(int t) { return new Insets(); }
    int getSystemWindowInsetTop() { return 0; }
}
class android {
    static class view { static class Window { static final int FEATURE_NO_TITLE = 1; } }
    static class graphics { static class Typeface { static final Object MONOSPACE = new Object(); } }
}
class R {
    static class drawable {
        static final int ic_open_in_new_filled = 1;
        static final int ic_home_outlined = 2;
        static final int ic_home_filled = 3;
        static final int ic_tune_outlined = 4;
        static final int ic_tune_filled = 5;
        static final int ic_dashboard_outlined = 6;
        static final int ic_dashboard_filled = 7;
    }
}
class Ui {
    static final int BG=0, ACCENT=1, TEXT=2, DIM=3, CARD=4, STROKE=5, ERR=6;
    static final int SURFACE_CONTAINER=7, ON_SURFACE=8, ON_SURFACE_VARIANT=9, BTN_TEXT=10;
    static final float R_M=12f;
    static void init(Object a) { }
    static void applyWindow(Object a) { }
    static void theme(Object a) { }
    static int dp(Object a, int n) { return n; }
    static Object cutPanel(Object a, int... n) { return new Object(); }
    static Object round(Object a, int... n) { return new Object(); }
    static Object dot(Object a, int n) { return new Object(); }
    static Object titleTypeface() { return new Object(); }
    static Object rippleInk(Object a, float r) { return new Object(); }
    static TextView titleLarge(Object a, String s) { return new TextView(a); }
    static TextView bodySmall(Object a, String s) { return new TextView(a); }
    static TextView text(Object a, String s, float size, int color, boolean bold) {
        return new TextView(a);
    }
    static Button button(Object a, String text, int style, int iconRes, View.OnClickListener l) {
        return new Button(a, text, l);
    }
}
class Gravity { static final int CENTER = 17; static final int CENTER_VERTICAL = 1; }
class View {
    static final int VISIBLE = 0, GONE = 8;
    interface OnClickListener { void onClick(View v); }
    interface WindowInsetsListener { WindowInsets apply(View v, WindowInsets i); }
    OnClickListener clickListener;
    View(Object a) { }
    void setBackground(Object o) { }
    void setBackgroundColor(int n) { }
    void setPadding(int a, int b, int c, int d) { }
    void setOnApplyWindowInsetsListener(WindowInsetsListener l) { }
    void setOnClickListener(OnClickListener l) { clickListener = l; }
    void setClickable(boolean b) { }
    void setFocusable(boolean b) { }
    void setContentDescription(CharSequence s) { }
    void setMinimumHeight(int h) { }
    void setVisibility(int v) { }
    Button findButton(String title) { return null; }
}
class ViewGroup extends View {
    ViewGroup(Object a) { super(a); }
    final List<View> children = new ArrayList<>();
    static class LayoutParams { static final int MATCH_PARENT = -1, WRAP_CONTENT = -2; }
    void addView(View v, Object... params) { children.add(v); }
    Button findButton(String title) {
        for (View v : children) {
            Button b = v.findButton(title);
            if (b != null) return b;
        }
        return null;
    }
}
class LinearLayout extends ViewGroup {
    LinearLayout(Object a) { super(a); }
    static final int VERTICAL = 1, HORIZONTAL = 2;
    static class LayoutParams extends ViewGroup.LayoutParams {
        int topMargin, rightMargin, bottomMargin, leftMargin;
        LayoutParams(int w, int h, float... weight) { }
    }
    void setOrientation(int i) { }
    void setGravity(int i) { }
    void setMinimumHeight(int h) { }
}
class FrameLayout extends ViewGroup {
    FrameLayout(Object a) { super(a); }
    static class LayoutParams extends ViewGroup.LayoutParams {
        LayoutParams(int w, int h) { }
        LayoutParams(int w, int h, int gravity) { }
    }
}
class ImageView extends View {
    static class ScaleType { static final ScaleType CENTER_INSIDE = new ScaleType(); }
    ImageView(Object a) { super(a); }
    void setImageResource(int id) { }
    void setScaleType(ScaleType s) { }
    void setColorFilter(int c) { }
}
class TextView extends View {
    TextView(Object a) { super(a); }
    void setText(String s) { }
    void setTextSize(int n) { }
    void setTypeface(Object o) { }
    void setTextColor(int n) { }
    void setLetterSpacing(float f) { }
    void setLineSpacing(int n, float f) { }
    void setMovementMethod(Object o) { }
    void setGravity(int g) { }
}
class Button extends TextView {
    final String title;
    final OnClickListener listener;
    Button(Object a, String t, OnClickListener l) { super(a); title = t; listener = l; }
    Button findButton(String name) { return title.equals(name) ? this : null; }
    void performClick() { listener.onClick(this); }
}
class ScrollingMovementMethod { }
class ScrollView extends ViewGroup { ScrollView(Object a) { super(a); } }
class AutoUpdate { static void checkOnLaunch(Object a) { } }
class ServerService { static final String ACTION_STOP = "stop"; }
class AdminActivity { }
class Uri {
    final String text;
    private Uri(String s) { text = s; }
    static Uri parse(String s) { return new Uri(s); }
}
class Intent {
    static final String ACTION_VIEW = "android.intent.action.VIEW";
    static final int FLAG_ACTIVITY_NEW_TASK = 0x10000000;
    String action;
    Uri uri;
    int flags;
    Intent() { }
    Intent(String a, Uri u) { action = a; uri = u; }
    Intent(Object a, Class<?> cls) { }
    void addFlags(int n) { flags |= n; }
    void setAction(String a) { action = a; }
}
class ActivityNotFoundException extends RuntimeException { }
class Toast {
    static final int LENGTH_LONG = 1;
    static String shown;
    final String message;
    Toast(String s) { message = s; }
    static Toast makeText(Object a, String msg, int duration) { return new Toast(msg); }
    void show() { shown = message; }
}
class Activity {
    static final int MODE_PRIVATE = 0;
    View view;
    Intent launched;
    boolean noBrowser;
    void onCreate(Bundle state) { }
    void setContentView(View v) { view = v; }
    void requestWindowFeature(int n) { }
    Window getWindow() { return new Window(); }
    static class Window { void setStatusBarColor(int n) { } }
    void requestPermissions(String[] ps, int request) { }
    void startService(Intent i) { }
    void startActivity(Intent i) {
        if (noBrowser) throw new ActivityNotFoundException();
        launched = i;
    }
}
class SharedPreferences {
    final Map<String, Boolean> values = new HashMap<String, Boolean>();
    int putCalls, applyCalls;
    boolean getBoolean(String key, boolean def) {
        Boolean v = values.get(key);
        return v == null ? def : v.booleanValue();
    }
    Editor edit() {
        return new Editor(this);
    }
    static class Editor {
        final SharedPreferences owner;
        Editor(SharedPreferences o) { owner = o; }
        Editor putBoolean(String key, boolean value) {
            owner.values.put(key, Boolean.valueOf(value)); owner.putCalls++; return this;
        }
        void apply() { owner.applyCalls++; }
    }
}
class AlertDialog {
    static class Builder {
        static boolean failAtConstruct, failAtShow;
        static int constructed, shown;
        static String shownMessage;
        private String message;
        Builder(Object activity) {
            if (failAtConstruct) throw new RuntimeException("construct failed");
            constructed++;
        }
        Builder setTitle(String s) { return this; }
        Builder setMessage(String s) { message = s; return this; }
        Builder setPositiveButton(String s, Object l) { return this; }
        AlertDialog show() {
            if (failAtShow) throw new RuntimeException("show failed");
            shownMessage = message;
            shown++;
            return new AlertDialog();
        }
    }
}
class AppLog {
    static int errors;
    static void e(String msg) { errors++; }
    static void clear() { }
}
class MainActivity extends Activity {
    static final int REQ_NOTIFICATIONS = 1;
    static final String STATE_TAB = "gf_tab";
    View statusDot;
    TextView status, logView, appBarTitle, appBarSubtitle;
    View homePage, quickPage;
    NavItem[] bottomTabs;
    int activeTab;
    final SharedPreferences store;
    MainActivity(SharedPreferences s) { store = s; }
    static final class NavItem {
        LinearLayout root;
        FrameLayout indicator;
        ImageView icon;
        TextView label;
        int index, outlinedIcon, filledIcon;
    }
    void requestIgnoreBatteryOptimizations() { }
    void maybeHintExtraPack() { }
    void startServerService() { }
    void enterGame() { }
    void pickSave() { }
    View buildHomePage() { return new View(this); }
    View buildQuickPage() { return new View(this); }
    void updateNav() { }
    void selectTab(int index) { }
    SharedPreferences getSharedPreferences(String name, int mode) {
        if (!"gf_res".equals(name) || mode != MODE_PRIVATE)
            throw new RuntimeException("bad prefs name/mode");
        return store;
    }
    private void showFirstLaunchNoticeIfNeeded() { ''' + body + r''' }
    protected void onCreate(Bundle savedInstanceState) { ''' + lifecycle + r''' }
    private void openProjectHome() { ''' + project + r''' }
    void launch() { onCreate(new Bundle()); }
}
public class FirstLaunchCheck {
    static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError(msg);
    }
    public static void main(String[] args) {
        SharedPreferences store = new SharedPreferences();
        AlertDialog.Builder.failAtConstruct = true;
        new MainActivity(store).launch();
        check(!store.getBoolean("first_launch_notice_shown", false),
              "构造失败后不应写入 first_launch_notice_shown");
        check(store.applyCalls == 0 && store.putCalls == 0,
              "构造失败后不应持久化");
        check(AlertDialog.Builder.shown == 0 && AlertDialog.Builder.constructed == 0,
              "构造失败未完成展示");
        check(AppLog.errors == 1, "notice-not-shown: 构造失败应记录 AppLog.e");
        AlertDialog.Builder.failAtConstruct = false;
        AlertDialog.Builder.failAtShow = true;
        new MainActivity(store).launch();
        check(!store.getBoolean("first_launch_notice_shown", false),
              "show 失败后不应写入 first_launch_notice_shown");
        check(store.applyCalls == 0 && store.putCalls == 0,
              "show 失败后不应持久化");
        check(AlertDialog.Builder.shown == 0 && AlertDialog.Builder.constructed == 1,
              "show 失败未完成展示");
        check(AppLog.errors == 2, "show 失败应记录 AppLog.e");
        AlertDialog.Builder.failAtShow = false;
        new MainActivity(store).launch();
        check(store.getBoolean("first_launch_notice_shown", false),
              "notice-not-shown: 成功 show 后应写入标记");
        check(store.applyCalls == 1 && store.putCalls == 1,
              "成功 show 后仅写一次标记");
        check(AlertDialog.Builder.shown == 1 && AlertDialog.Builder.constructed == 2,
              "成功时应展示一次");
        check("''' + FIRST_LAUNCH_NOTICE_TEXT + r'''".equals(AlertDialog.Builder.shownMessage),
              "notice-message-mismatch: show() 的最终正文不等于免费声明");
        check(AppLog.errors == 2, "成功不应记录错误");
        new MainActivity(store).launch();
        check(AlertDialog.Builder.shown == 1 && AlertDialog.Builder.constructed == 2,
              "重启后标记为 true 不应重复弹窗");
        check(store.applyCalls == 1 && AppLog.errors == 2,
              "重启后不应重复写标记/报错");
        MainActivity activity = new MainActivity(store);
        activity.launch();
        Button project = activity.view.findButton("项目主页");
        check(project != null, "onCreate 未把项目主页接入实际视图树");
        check(activity.launched == null, "不应在点击前打开外部活动");
        project.performClick();
        Intent sent = activity.launched;
        check(sent != null && Intent.ACTION_VIEW.equals(sent.action) && sent.uri != null
                && "''' + PROJECT_HOME_URL + r'''".equals(sent.uri.text),
              "project-intent-mismatch: 项目主页实际发送的 Intent 缺正确 action 或 URI");
        activity.noBrowser = true;
        activity.launched = null;
        project.performClick();
        check(activity.launched == null && AppLog.errors == 3
                && "没有可用的浏览器，无法打开项目主页".equals(Toast.shown),
              "没有浏览器应记日志并显示提示");
    }
}
'''
        src = tmp / "FirstLaunchCheck.java"
        src.write_text(harness, encoding="utf-8")
        cp = subprocess.run([javac, "-encoding", "UTF-8", "-d", str(tmp), str(src)],
                            capture_output=True, text=True, errors='replace', timeout=60)
        if cp.returncode != 0:
            raise AssertionError("首次声明事务测试编译失败：%s"
                                 % ((cp.stderr or cp.stdout)[-800:],))
        run = subprocess.run([java, "-cp", str(tmp), "FirstLaunchCheck"],
                             capture_output=True, text=True, errors='replace', timeout=30)
        if run.returncode != 0:
            raise AssertionError("首次声明事务测试失败：%s"
                                 % ((run.stderr or run.stdout)[-800:],))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_app_first_launch_notice_and_project_link():
    """服务端 App 首次启动免费声明（仅弹一次）与主界面「项目主页」按钮。"""
    source = _read(MAIN_JAVA)
    result = _check_notice_source(source)
    # 负例：唯一调用变成注释后必须由 onCreate 检查拒绝。
    for wrapper in ('//\\g<0>\n', '/*\\g<0>*/'):
        negative = re.sub(r'\bshowFirstLaunchNoticeIfNeeded\s*\(\s*\)\s*;', wrapper, source)
        try:
            _check_notice_source(negative)
        except AssertionError as exc:
            if 'onCreate 未调用' not in str(exc):
                raise
        else:
            raise AssertionError('首启声明门禁误认注释中的调用')
    _run_first_launch_behavior(source)
    notice = '.setMessage("' + FIRST_LAUNCH_NOTICE_TEXT + '")'
    for old, new, message in (
            (notice, notice + '.setMessage("wrong")', 'notice-message-mismatch'),
            ('showFirstLaunchNoticeIfNeeded();', 'if (false) showFirstLaunchNoticeIfNeeded();',
             'notice-not-shown'),
            ('startActivity(i);', 'startActivity(new Intent());',
             'project-intent-mismatch')):
        if old == 'startActivity(i);':
            _, project = _java_method_body(source, r'void\s+openProjectHome\s*\(\s*\)\s*\{')
            if project is None or old not in project:
                raise AssertionError('项目主页负例无法修改实际 Intent 发送位置')
            negative = source.replace(project, project.replace(old, new, 1), 1)
        else:
            negative = source.replace(old, new, 1)
        if negative == source:
            raise AssertionError('首启行为门负例没有改变源码')
        try:
            _run_first_launch_behavior(negative)
        except AssertionError as exc:
            if message not in str(exc):
                raise
        else:
            raise AssertionError('首启行为门误通过变异：' + new)
    return result


def _check_notice_source(source):
    # 字符串和字符字面量优先，保留 URL 中的 //、转义引号及原有换行。
    tokens = r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\r\n]*|/\*[\s\S]*?\*/'''
    text = re.sub(tokens, lambda m: ' ' if m[0].startswith('/') else m[0], source)
    if re.search(r"androidx\.[\w.]*AlertDialog", text):
        raise AssertionError(
            "MainActivity.java 不得使用 androidx AlertDialog（需 android.app.AlertDialog）")
    if not re.search(r"import\s+android\.app\.AlertDialog\s*;", text):
        raise AssertionError("MainActivity.java 未导入 android.app.AlertDialog")
    if FIRST_LAUNCH_NOTICE_TEXT not in text:
        raise AssertionError("MainActivity.java 缺少免费声明精确文案：%r"
                             % FIRST_LAUNCH_NOTICE_TEXT)
    if not re.search(r'setMessage\(\s*"'
                     + re.escape(FIRST_LAUNCH_NOTICE_TEXT) + r'"\s*\)', text):
        raise AssertionError("免费声明文案未作为弹窗正文 setMessage 传入")
    if "AlertDialog" not in text:
        raise AssertionError("MainActivity.java 未使用 AlertDialog 弹出免费声明")
    if not re.search(r"new\s+AlertDialog\.Builder\s*\(", text):
        raise AssertionError("MainActivity.java 未构造 AlertDialog.Builder")
    if "first_launch_notice_shown" not in text:
        raise AssertionError("缺少 SharedPreferences 键 first_launch_notice_shown")
    # 弹窗与持久化必须在同一个首启提示方法体内，避免「只声明不调用」。
    # 2026-12-22 复核：gf_res/MODE_PRIVATE、getBoolean 读取与 early-return
    # 原先对整份 Java 文本做 re.search，文件别处（甚至虚构方法）有同款
    # 片段也能蒙混通过；下面全部改为在 showFirstLaunchNoticeIfNeeded()
    # 的方法体内断言。
    m, body = _java_method_body(
        text, r'void\s+showFirstLaunchNoticeIfNeeded\s*\(\s*\)\s*\{')
    if not m:
        raise AssertionError("缺少 showFirstLaunchNoticeIfNeeded() 实现")
    if body is None:
        raise AssertionError("showFirstLaunchNoticeIfNeeded() 花括号未配平")
    for label, needle in (
            ("免费声明正文", FIRST_LAUNCH_NOTICE_TEXT),
            ("AlertDialog.Builder", "AlertDialog.Builder"),
            ("first_launch_notice_shown 键", "first_launch_notice_shown"),
            ("SharedPreferences 持久化", "putBoolean"),
            ("异常保护 try", "try"),
            ("RuntimeException 捕获", "RuntimeException"),
            ("AppLog.e 记录", "AppLog.e")):
        if needle not in body:
            raise AssertionError("showFirstLaunchNoticeIfNeeded() 缺少 %s" % label)
    if not re.search(
            r'getSharedPreferences\(\s*"gf_res"\s*,\s*MODE_PRIVATE\s*\)',
            body):
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 必须使用 gf_res 偏好文件 + MODE_PRIVATE")
    if not re.search(
            r'getBoolean\(\s*"first_launch_notice_shown"\s*,\s*false\s*\)',
            body):
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 未读取 first_launch_notice_shown"
            " 判断是否已弹过")
    if not re.search(
            r'if\s*\(\s*\w+\.getBoolean\(\s*"first_launch_notice_shown"\s*,'
            r'\s*false\s*\)\s*\)\s*\{\s*return\s*;', body):
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 内 first_launch_notice_shown 为 true"
            " 时未提前返回（可能每次启动重复弹窗）")
    if not re.search(
            r'putBoolean\(\s*"first_launch_notice_shown"\s*,\s*true\s*\)'
            r'\s*\.\s*(?:apply|commit)\s*\(\s*\)', body):
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 未将 first_launch_notice_shown"
            " 写入 true 并 apply/commit 持久化")
    if not re.search(r"try\s*\{", body):
        raise AssertionError("showFirstLaunchNoticeIfNeeded() 缺少 try 块")
    if not re.search(r"catch\s*\(\s*RuntimeException\b", body):
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 未捕获 RuntimeException（异常会崩主界面）")
    if not re.search(r"AppLog\.\s*e\s*\(", body):
        raise AssertionError("showFirstLaunchNoticeIfNeeded() 异常未用 AppLog.e 记录")
    # .show() 必须绑定在 new AlertDialog.Builder(...) 同一语句链上（不能靠
    # catch 块里的 Toast.show() 蒙混）；[^;{]* 不跨越语句分号/块花括号。
    show_match = re.search(
            r"new\s+AlertDialog\.Builder\s*\([^;{]*?\.\s*show\s*\(\s*\)\s*;",
            body, re.S)
    if not show_match:
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 未在 AlertDialog.Builder 链上调用 .show()")
    # 标记只能在 show 成功之后写；提前 apply/commit 时 .show() 抛 RuntimeException
    # 也会留下 true，让下次启动误跳过免费声明。
    put_match = re.search(
            r'prefs\s*\.\s*edit\s*\(\s*\)\s*\.\s*'
            r'putBoolean\s*\(\s*"first_launch_notice_shown"\s*,\s*true\s*\)'
            r'\s*\.\s*(?:apply|commit)\s*\(\s*\)\s*;', body)
    if not put_match:
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 未在展示成功后持久化 "
            "first_launch_notice_shown")
    if put_match.start() <= show_match.end():
        raise AssertionError(
            "showFirstLaunchNoticeIfNeeded() 先写 first_launch_notice_shown 再 show："
            "展示抛 RuntimeException 会跳过下次启动免费声明")
    # 方法必须在 onCreate 方法体内被调用（按花括号截取，避免别处虚构方法蒙混）。
    om, obody = _java_method_body(
        text, r'onCreate\s*\([^)]*\)\s*\{')
    if not om:
        raise AssertionError("缺少 onCreate(...) 方法")
    if obody is None:
        raise AssertionError("onCreate(...) 花括号未配平")
    if not re.search(r"\bshowFirstLaunchNoticeIfNeeded\s*\(\s*\)\s*;", obody):
        raise AssertionError("onCreate 未调用 showFirstLaunchNoticeIfNeeded()")
    if "项目主页" not in text:
        raise AssertionError("MainActivity.java 缺少「项目主页」按钮文字")
    if not re.search(
            r'Button\s+projectBtn\s*=\s*Ui\.button\(\s*this\s*,\s*"项目主页"\s*,'
            r'\s*Ui\.BTN_TEXT\s*,\s*R\.drawable\.ic_open_in_new_filled\s*,'
            r'\s*(?:[A-Za-z_]\w*)\s*->\s*openProjectHome\(\s*\)\s*\)', obody):
        raise AssertionError(
            "「项目主页」按钮未绑定到 openProjectHome() 点击回调")
    if not re.search(r"\bappBar\s*\.\s*addView\s*\(\s*projectBtn\b", obody):
        raise AssertionError("「项目主页」按钮 projectBtn 未 addView 进 appBar")
    if not re.search(r"\broot\s*\.\s*addView\s*\(\s*appBar\b", obody):
        raise AssertionError("appBar 未加入根视图树")
    if PROJECT_HOME_URL not in text:
        raise AssertionError("MainActivity.java 缺少项目主页 URL：%s"
                             % PROJECT_HOME_URL)
    if "Intent.ACTION_VIEW" not in text:
        raise AssertionError("打开项目主页未使用 Intent.ACTION_VIEW")
    if not re.search(r'Intent\(\s*Intent\.ACTION_VIEW\s*,\s*'
                     r'Uri\.parse\(\s*"' + re.escape(PROJECT_HOME_URL)
                     + r'"\s*\)\s*\)', text):
        raise AssertionError(
            "项目主页按钮未用 Intent(ACTION_VIEW, Uri.parse(GitHub URL)) 打开")
    m, body = _java_method_body(
        text, r'void\s+openProjectHome\s*\(\s*\)\s*\{')
    if not m:
        raise AssertionError("缺少 openProjectHome() 实现")
    if body is None:
        raise AssertionError("openProjectHome() 花括号未配平")
    for label, needle in (
            ("ACTION_VIEW", "Intent.ACTION_VIEW"),
            ("项目主页 URL", PROJECT_HOME_URL),
            ("startActivity", "startActivity("),
            ("ActivityNotFoundException 捕获", "ActivityNotFoundException"),
            ("RuntimeException 捕获", "RuntimeException"),
            ("AppLog.e 记录", "AppLog.e"),
            ("Toast 提示", "Toast.makeText("),
            ("无浏览器提示文案", "没有可用的浏览器，无法打开项目主页")):
        if needle not in body:
            raise AssertionError("openProjectHome() 缺少 %s" % label)
    if not re.search(r"try\s*\{", body):
        raise AssertionError("openProjectHome() 缺少 try 块")
    if not re.search(r"catch\s*\(\s*ActivityNotFoundException\b", body):
        raise AssertionError("openProjectHome() 未捕获 ActivityNotFoundException")
    if not re.search(r"catch\s*\(\s*RuntimeException\b", body):
        raise AssertionError("openProjectHome() 未捕获 RuntimeException")
    if not re.search(r"AppLog\.\s*e\s*\(", body):
        raise AssertionError("openProjectHome() 异常未用 AppLog.e 记录")
    if not re.search(r"Toast\s*\.\s*makeText\s*\(", body):
        raise AssertionError("openProjectHome() 无浏览器时未 Toast 提示")
    return ("免费声明精确文案 + android.app.AlertDialog 链上 .show() + "
            "gf_res/first_launch_notice_shown 只弹一次 + try/catch/AppLog；"
            "「项目主页」projectBtn 挂 appBar 并 ACTION_VIEW → %s"
            % PROJECT_HOME_URL)


LICENSE_SHA256 = (
    "df23779e856a6e0136819f4072e903a9edcd091cbe4526e59e0fa6c4ec44bdd1")
LICENSE_SECTIONS = (
    "# PolyForm Noncommercial License 1.0.0",
    "## Acceptance",
    "## Copyright License",
    "## Distribution License",
    "## Notices",
    "## Changes and New Works License",
    "## Patent License",
    "## Noncommercial Purposes",
    "## Personal Uses",
    "## Noncommercial Organizations",
    "## Fair Use",
    "## No Other Rights",
    "## Patent Defense",
    "## Violations",
    "## No Liability",
    "## Definitions",
    "**Use** means anything you do with the software requiring one of "
    "your licenses.",
)


# The unheaded scope/footer below the thematic break is part of the published
# layout, not a place to silently discard arbitrary additional license terms.
_README_LICENSE_FOOTER = (
    '---',
    '改游戏里的资源、商品、日志：**管理台** 顶部五个页签（商城 / 资源 / 存档 / 日志 / 玩家）。',
    '技术文档见 [docs/DEV.md](docs/DEV.md)。',
)


# README 的教程区不另列授权条款；所有这类文字都在下方可精确校验的许可段。
# 这是文档准入规则，不试图把任意自然语言判定为法律许可。
_README_LICENSE_TERMS = re.compile(
    r'授权|许可(?:协议|条款|证|使用|再分发)|另行许可|商业|商用|营利|牟利|'
    r'(?:有偿|付费|自由)(?:销售|分发|转售)|'
    r'\blicen[cs](?:e[sd]?|ing)\b|\b(?:non[ -]?)?commercial\b|'
    r'\b(?:mit|apache|bsd|[al]?gpl|polyform|unlicense|cc0)\b', re.I | re.ASCII)


def _check_readme_license_prefix(lines):
    # 检查可见链接文本而不是链接目标，并把跨行、强调、实体写法归一化。
    text = unicodedata.normalize('NFKC', html.unescape('\n'.join(lines)))
    text = re.sub(r'\]\([^\n)]*\)', ']', text)
    text = re.sub(r'[*_`~\\\u200b-\u200d\ufeff]', '', text)
    text = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text)
    if _README_LICENSE_TERMS.search(text):
        raise AssertionError('README.md 许可协议标题前含额外或冲突内容')


def _readme_license_section(readme):
    """Use a narrow Markdown contract: a visible final H2 and two prose paragraphs."""
    lines = readme.split('\n')
    fence = None
    start = None
    prefix = []
    for index, line in enumerate(lines):
        # Reject raw HTML block starts as well as comments, declarations and
        # containers that can hide later Markdown across paragraph boundaries.
        # A placeholder in inline code (e.g. the save file's <uid>) is not a block.
        if re.search(r'<[!?]|</?(?:pre|script|style|textarea|div|details|template|'
                     r'xmp|plaintext)(?=[ \t/>]|$)|^[ \t]*</?[a-z][a-z0-9-]*(?=[ \t/>]|$)',
                     line, re.I):
            raise AssertionError('README.md 许可协议段不能依赖 HTML 渲染')
        match = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip(' \t'):
                fence = None
            continue
        if match and (match[1][0] == '~' or '`' not in match[2]):
            if line.startswith(' '):
                raise AssertionError('README.md 许可协议段之前的围栏必须从行首开始')
            fence = match[1]
            continue
        if re.fullmatch(r'##[ \t]+许可协议(?:[ \t]+#+)?[ \t]*', line):
            if start is not None or (index and lines[index - 1].strip(' \t')):
                raise AssertionError('README.md 许可协议段必须是唯一独立的二级标题')
            start = index + 1
        elif start is None:
            # 带容器标记的引用和列表也可以显示授权文字，不能跳过。
            prefix.append(line)
    if start is None:
        raise AssertionError('README.md 未找到许可协议段')
    _check_readme_license_prefix(prefix)

    # Keep the original section lines, including fences, block quotes and
    # indents: dropping them could make invisible prose seem authoritative.
    body = '\n'.join(lines[start:]).strip('\n')
    if re.search(r'^(?: {4}| {0,3}\t)', body, re.M):
        raise AssertionError('README.md 许可协议段不能使用缩进代码块')
    paragraphs = re.split(r'\n[ \t]*\n(?:[ \t]*\n)*', body)
    return tuple(part.replace('\n', ' ').strip(' \t') for part in paragraphs)


def check_noncommercial_license(*, readme_path=None):
    """根目录 LICENSE 为非商业许可（完整原文），README 明确标注且不含「私服」。"""
    readme_path = ROOT_README if readme_path is None else readme_path
    lic = _read(ROOT_LICENSE)
    for needle in ("PolyForm Noncommercial License 1.0.0",
                   "Noncommercial Purposes"):
        if needle not in lic:
            raise AssertionError("LICENSE 缺少 %r（不是 PolyForm Noncommercial 1.0.0）"
                                 % needle)
    if not lic.lstrip().startswith("# PolyForm Noncommercial License 1.0.0"):
        raise AssertionError("LICENSE 标题不是 PolyForm Noncommercial License 1.0.0")
    if len(lic.strip()) < 1000:
        raise AssertionError("LICENSE 内容过短（疑似占位而非完整许可正文）")
    # 复核：不只校验标题/两个短语，还要锁完整原文（规范化换行与末尾空行后
    # 逐字节 SHA-256 + 全部章节标题），防止删段/改写成占位仍通过。
    lic_norm = lic.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    got_len = len(lic_norm.encode("utf-8"))
    got_sha = hashlib.sha256(lic_norm.encode("utf-8")).hexdigest()
    if got_sha != LICENSE_SHA256:
        raise AssertionError(
            "LICENSE 不是 PolyForm Noncommercial License 1.0.0 完整原文"
            "（sha256 期望 %s，实际 %s，字节 %d）"
            % (LICENSE_SHA256, got_sha, got_len))
    for heading in LICENSE_SECTIONS:
        if heading not in lic_norm:
            raise AssertionError("LICENSE 缺少完整原文段落：%r" % heading)
    readme = _read(readme_path)
    if "PolyForm" not in readme:
        raise AssertionError("README.md 未说明 PolyForm 许可")
    if "LICENSE" not in readme:
        raise AssertionError("README.md 未引用 LICENSE 文件")
    if not any(k in readme for k in ("非商业", "非商用", "Noncommercial",
                                     "noncommercial")):
        raise AssertionError("README.md 未说明仅限非商业/非商用用途")
    paragraphs = _readme_license_section(readme)
    # Match the whole first visible paragraph, allowing line wraps and ./LICENSE.
    grant = re.fullmatch(
        r'本仓库中[ \t]*由本项目作者原创的[ \t]*服务端代码、工具与脚本、文档[ \t]*按[ \t]*'
        r'\[PolyForm Noncommercial License 1\.0\.0\]\(([^\s)]+)\)[ \t]*'
        r'授权（仅限非商业用途）。', paragraphs[0])
    if not grant:
        raise AssertionError('README.md 许可协议段缺少有效的原创范围与非商业授权说明')
    if grant[1] not in ('LICENSE', './LICENSE') or (ROOT / grant[1]).resolve() != ROOT / 'LICENSE':
        raise AssertionError('README.md 许可链接必须指向根 LICENSE')
    exclusion = ('《少女前线》游戏相关的美术、音频、文本、商标等素材与第三方组件的权利归原权利人所有，'
                 '不在本许可协议范围内。')
    if len(paragraphs) < 2 or paragraphs[1].replace(' ', '').replace('\t', '') != exclusion:
        raise AssertionError('README.md 许可协议段缺少游戏素材与第三方组件排除说明')
    if paragraphs[2:] not in ((), _README_LICENSE_FOOTER):
        raise AssertionError('README.md 许可协议段含额外或冲突内容')
    # 禁用词覆盖 README / LICENSE / CHANGELOG / RELEASE-NOTES（口径统一
    # 「本地移植」）；四份文件都必须存在且任一出现「私服」即 FAIL。
    for label, path in (
            ("README.md", readme_path),
            ("LICENSE", ROOT_LICENSE),
            ("CHANGELOG.md", ROOT / "CHANGELOG.md"),
            ("docs/RELEASE-NOTES-v0.2.3.md",
             ROOT / "docs" / "RELEASE-NOTES-v0.2.3.md")):
        if not path.exists():
            raise AssertionError("缺少 %s" % label)
        if "私服" in _read(path):
            raise AssertionError("%s 出现禁用词「私服」" % label)
    return ("LICENSE=PolyForm Noncommercial License 1.0.0（含 Noncommercial "
            "Purposes）；README 引用 LICENSE 并注明非商业用途、原创代码/工具/"
            "文档与非许可素材边界；README/LICENSE/CHANGELOG/RELEASE-NOTES "
            "全篇无「私服」")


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
    if not re.search(
            r"def open_public_url\(url,\s*proxy_norm=None,\s*headers=None,"
            r"\s*timeout=None\)", text):
        raise AssertionError(
            "open_public_url 缺少 timeout 参数（直连探测无法用短超时）")
    if not re.search(r"open_public_url\(url,\s*None,\s*timeout=FR\."
                     r"DIRECT_PROBE_TIMEOUT\)", text):
        raise AssertionError(
            "_probe_direct_public 未用 FR.DIRECT_PROBE_TIMEOUT 短超时")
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


def _load_update_transport_fixture():
    return _load_module("gf_self_update_transport", ROOT / "tests" / "self_update_transport.py")


def check_redirect_guard():
    """走真实更新器入口，断言非法首跳或重定向在连接前被拒。"""
    _load_update_transport_fixture().check_rejected_hops(load_self_update())
    return "直连/指定代理逐跳公网校验；拒绝内网、非 HTTP(S)、TLS 降级与代理切换"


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

    def fake_open(url, proxy_norm=None, headers=None, timeout=None):
        calls.append((url, proxy_norm, timeout))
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
        probes = [c for c in calls if c[0].endswith("/latest.json")]
        if len(probes) < 2:
            raise AssertionError(
                "check() 未经过直连探测 + latest 读取：%r" % (calls,))
        if probes[0][2] != mod.FR.DIRECT_PROBE_TIMEOUT:
            raise AssertionError(
                "直连探测未用 DIRECT_PROBE_TIMEOUT（%ss）短超时，实际 %r"
                % (mod.FR.DIRECT_PROBE_TIMEOUT, probes[0][2]))
        if mod.FR.DIRECT_PROBE_TIMEOUT >= mod.FR.READ_TIMEOUT:
            raise AssertionError(
                "DIRECT_PROBE_TIMEOUT 未短于 READ_TIMEOUT：%s >= %s"
                % (mod.FR.DIRECT_PROBE_TIMEOUT, mod.FR.READ_TIMEOUT))
        if probes[1][2] is not None:
            raise AssertionError(
                "读取 latest.json 不应被探测短超时替换：%r" % (probes[1],))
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
        def boom(url, proxy_norm=None, headers=None, timeout=None):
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

        def oversized(url, proxy_norm=None, headers=None, timeout=None):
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
        def transport(url, proxy_norm=None, headers=None, timeout=None):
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
            # 自动探测直连探测也会经 open_public_url 访问 latest.json（无 Range），
            # 这里只看真正下载 APK 的那次请求必须带 Range。
            apk_calls = [c for c in seen if c[0].endswith("/app-debug.apk")]
            if not apk_calls or not apk_calls[0][1].get("Range"):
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
    # 保留更新器统一入口；实际连接桩覆盖清单与 APK 两条调用链。
    if "open_public_url(apk_url_" not in text:
        raise AssertionError("下载未用 open_public_url 校验目标")
    if "json.loads" in text.split("def download", 1)[1] and "latest" in \
            text.split("def download", 1)[1]:
        raise AssertionError("download 疑似从 latest.json 读 URL")
    if "for attempt in (1, 2)" not in text:
        raise AssertionError("校验失败后未从头重下一次")
    if not re.search(r'part_path\.unlink\(missing_ok=True\)', text):
        raise AssertionError("校验失败未删除坏包")
    _load_update_transport_fixture().check_connections(load_self_update(), ROOT / '.tmp')
    return "Range 续传、非 206 截断、3 轮重试、校验失败重下、固定文件名；清单/APK 多跳固定连接"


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
    if version_code != 5 or version_name != "0.2.3":
        raise AssertionError("gen_latest_json 读到的版本不是 5 / 0.2.3")
    digest = hashlib.sha256()
    with APK.open('rb') as fp:
        for block in iter(lambda: fp.read(1 << 20), b''):
            digest.update(block)
    expected_sha = digest.hexdigest()
    if manifest["sha256"] != expected_sha:
        raise AssertionError("清单 sha256 与 APK 不一致")
    if manifest["size"] != APK.stat().st_size:
        raise AssertionError("清单 size 与 APK 不一致")
    if manifest["apk"] != "app-debug.apk":
        raise AssertionError("清单 apk 字段不是 app-debug.apk")
    if manifest["versionCode"] != 5 or manifest["versionName"] != "0.2.3":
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


def check_readme_license_negative_cases(*, temp_root=None):
    """README 许可条款不能隐藏、断链、缺项或夹带另一项授权。"""
    readme = _read(ROOT_README)
    heading = '## 许可协议\n'
    end = '不在本许可协议范围内。\n'
    with tempfile.TemporaryDirectory(dir=temp_root or ROOT / '.tmp') as temp:
        fixture = Path(temp) / 'README.md'
        for label, variant, diagnostic in (
            ('删原创限定', readme.replace('由本项目作者原创的', '', 1)
             + '\n与许可无关的例子：由本项目作者原创的。\n', '原创范围'),
            ('断链+无关关键词', readme.replace('](LICENSE)', '](docs/LICENSE)', 1)
             + '\n无关链接：[LICENSE](LICENSE)。\n', '根 LICENSE'),
            ('正文用代码块伪装', readme.replace('## 许可协议\n', '```md\n## 许可协议\n', 1)
             .replace('不在本许可协议范围内。\n', '不在本许可协议范围内。\n```\n', 1), '许可协议段'),
            ('反义排除说明', readme.replace('，不在本许可协议范围内。',
                                           '，并非不在本许可协议范围内。', 1), '排除说明'),
            ('HTML 预格式区', readme.replace(heading, heading + '\n<pre>\n', 1)
             .replace(end, end + '\n</pre>\n', 1), 'HTML 渲染'),
            ('HTML 隐藏区', readme.replace(heading, heading + '\n<div hidden>\n', 1)
             .replace(end, end + '\n</div>\n', 1), 'HTML 渲染'),
            ('附加商业授权', readme.replace(end, end + '\n另行允许本项目原创代码用于商业用途。\n', 1),
             '额外或冲突内容'),
            ('前置独立商业授权', '## 独立授权\n\n另行允许本项目原创代码用于商业用途。\n\n'
             + readme, '许可协议标题前含额外或冲突内容'),
        ):
            if variant == readme:
                raise AssertionError('README 负例没有生效：' + label)
            fixture.write_text(variant, encoding='utf-8')
            try:
                check_noncommercial_license(readme_path=fixture)
            except AssertionError as exc:
                if diagnostic not in str(exc):
                    raise
                continue
            raise AssertionError('README 许可门错误放行：' + label)
    return '八项：拒绝删原创限定、断链、代码块伪装、反义排除、HTML 预格式区/隐藏区及前/后置商业授权'


def _check_local_release(fixture, actual):
    """离线运行默认发布检查：同尺寸的错误内容也必须被拒绝。"""
    from contextlib import redirect_stdout
    from io import StringIO
    from unittest.mock import patch
    import verify_release_assets as release

    bodies = {name: name.encode() for name in release.REQUIRED_THREE}
    bodies[actual['apk']] = fixture.read_bytes()
    bodies['latest.json'] = json.dumps(actual).encode()
    bodies['SHA256SUMS.txt'] = ''.join(
        '%s  %s\n' % (hashlib.sha256(data).hexdigest(), name) for name, data in bodies.items()).encode()
    assets = [dict(id=name, name=name, size=len(data), digest='sha256:' + hashlib.sha256(data).hexdigest())
              for name, data in bodies.items()]
    local = {name: [fixture.parent / name] for name in release.REQUIRED_THREE}
    for name, paths in local.items():
        if paths[0] != fixture:
            paths[0].write_bytes(bodies[name])
    with patch.multiple(release, LOCAL_SOURCES=local,
                        _gh_api_json=lambda endpoint: dict(tag_name='v0.2.3', assets=assets),
                        _gh_api_bytes=lambda repo, ident: bodies[ident],
                        _gh_api_download=lambda repo, ident, dest: dest.write(bodies[ident])):
        for expected in (0, 1):
            if expected:
                local['GFSaveExport.exe'][0].write_bytes(b'X' * len(bodies['GFSaveExport.exe']))
            with redirect_stdout(StringIO()) as output:
                status = release.main(['--tag', 'v0.2.3'])
            message = output.getvalue()
            if (status != expected or ('%d PASS, %d FAIL' % (6 - expected, expected)) not in message
                    or expected and '本地 GFSaveExport.exe SHA-256 与 Release 资产不一致' not in message):
                raise AssertionError(message)


def check_release_version_negative_cases(*, apk_path=None, temp_root=None):
    """Reject stale comments, duplicate live declarations and APK/latest mismatches."""
    from zipfile import ZipFile

    from gen_latest_json import build_manifest, read_version
    from verify_release_assets import check_latest_apk

    def reject(call, diagnostic):
        try:
            call()
        except (ValueError, AssertionError) as exc:
            if diagnostic not in str(exc):
                raise
            return
        raise AssertionError('版本门错误放行，应报告：' + diagnostic)

    with tempfile.TemporaryDirectory(dir=temp_root or ROOT / '.tmp') as temp:
        gradle = Path(temp) / 'build.gradle'
        original = _read(GRADLE)
        later = original.replace('versionCode 5', 'versionCode 6', 1).replace(
            'versionName "0.2.3"', 'versionName "0.2.4"', 1)
        gradle.write_text('// versionCode 5\n/* versionName "0.2.3" */\n' + later, encoding='utf-8')
        if read_version(gradle) != (6, '0.2.4'):
            raise AssertionError('注释内的旧版本覆盖了实际版本')
        reject(lambda: check_gradle_version(gradle), '不是 5')
        for field, duplicate in (('versionCode 5', 'versionCode 6'),
                                 ('versionName "0.2.3"', 'versionName "0.2.4"')):
            changed = original.replace(field, field + '\n        ' + duplicate, 1)
            if changed == original:
                raise AssertionError('重复版本声明反例没有生效：' + field)
            gradle.write_text(changed, encoding='utf-8')
            reject(lambda: check_gradle_version(gradle), '唯一')

        # Keep exactly the candidate's compiled manifest, not a second APK payload.
        fixture = Path(temp) / 'app-debug.apk'
        with ZipFile(APK if apk_path is None else apk_path) as candidate, ZipFile(fixture, 'w') as out:
            info = candidate.getinfo('AndroidManifest.xml')
            if not 0 < info.file_size <= 1024 * 1024:
                raise AssertionError('APK 版本反例的原始 manifest 大小无效')
            out.writestr(info.filename, candidate.read(info))
        actual = build_manifest(fixture, gradle_path=GRADLE)
        _check_local_release(fixture, actual)
        asset = {'name': actual['apk'], 'size': actual['size'], 'digest': 'sha256:' + actual['sha256']}
        with fixture.open('rb') as apk_file:
            check_latest_apk(actual, asset, apk_file, (5, '0.2.3'))
        gradle.write_text(later, encoding='utf-8')
        reject(lambda: build_manifest(fixture, gradle_path=gradle), '与 build.gradle 6/0.2.4 不一致')
        # Mismatch either field independently, keeping all asset bytes/hashes valid.
        for wrong in ((6, '0.2.3'), (5, '0.2.4')):
            shifted = dict(actual, versionCode=wrong[0], versionName=wrong[1])
            with fixture.open('rb') as apk_file:
                reject(lambda: check_latest_apk(shifted, asset, apk_file, wrong), '与实际 APK')
    return '忽略注释旧值、拒绝任一字段重复、拒绝 APK 与 latest 任一版本字段错配（含同包正控）'


CHECKS = [
    ("build.gradle 版本 0.2.3 / versionCode 5", check_gradle_version),
    ("交付版本声明与 APK/latest 反例", check_release_version_negative_cases),
    ("AndroidManifest 安装权限与 provider", check_manifest),
    ("UpdateApkProvider 只读契约", check_provider_contract),
    ("SelfUpdate 校验与安装契约", check_selfupdate_contract),
    ("AdminActivity 第 6 页签契约", check_admin_contract),
    ("MainActivity 首次启动免费声明与项目主页按钮",
     check_app_first_launch_notice_and_project_link),
    ("LICENSE 非商业许可与 README 说明", check_noncommercial_license),
    ("README 许可范围与根 LICENSE 链接反例", check_readme_license_negative_cases),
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
