"""快捷设置页修复（Android 本地宿主 MainActivity + server/local_ui.py）只读契约测试。

只读取仓库源码做静态/AST/内存验证，不起服务、不连设备、不改任何仓库文件
（sys.dont_write_bytecode = True 避免写入 __pycache__）。

用法：python -X utf8 -I tools/test_quick_settings_ui.py
"""
import ast
import importlib
import importlib.util
import re
import subprocess
import sys
import threading
import types
from contextlib import contextmanager
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
MAIN_JAVA = (ROOT / "android-server" / "app" / "src" / "main" / "java"
             / "com" / "gfserver" / "phone" / "MainActivity.java")
LOCAL_UI = ROOT / "server" / "local_ui.py"
GF_SERVER = ROOT / "server" / "gfserver.py"
GITIGNORE = ROOT / ".gitignore"

MAIN_SRC = MAIN_JAVA.read_text(encoding="utf-8")
LOCAL_UI_SRC = LOCAL_UI.read_text(encoding="utf-8")
GF_SERVER_SRC = GF_SERVER.read_text(encoding="utf-8")
GITIGNORE_SRC = GITIGNORE.read_text(encoding="utf-8")


# ---------------------------------------------------------------- Java helpers

_JAVA_TOKEN = re.compile(
    r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\r\n]*|/\*[\s\S]*?\*/''')


def _strip_java_comments(source):
    """去掉 Java 注释但保留字符串/字符字面量。"""
    def repl(match):
        token = match.group(0)
        if token.startswith("/"):
            return " "
        return token
    return _JAVA_TOKEN.sub(repl, source)


def _java_method_body(text, header_pattern):
    """按花括号配平截取 Java 方法体（跳过字符串/字符/注释），返回 (header, body)。"""
    match = re.search(header_pattern, text)
    if not match:
        return None, None
    i = match.end()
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
                return match, text[i:j]
        j += 1
    return match, None


def _java_method(text, signature_pattern, name):
    header, body = _java_method_body(text, signature_pattern)
    if not header or body is None:
        raise AssertionError("MainActivity.java 找不到方法体：%s" % name)
    return _strip_java_comments(body)


# ---------------------------------------------------------------- Python helpers

def _parse_local_ui():
    return ast.parse(LOCAL_UI_SRC)


def _top_func(tree, name):
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError("local_ui.py 缺少模块级函数：%s" % name)


def _nested_func(tree, outer_name, inner_name):
    outer = _top_func(tree, outer_name)
    for node in outer.body:
        if isinstance(node, ast.FunctionDef) and node.name == inner_name:
            return node
    raise AssertionError("local_ui.py 的 %s() 内缺少嵌套函数：%s" % (outer_name, inner_name))


def _calls(node):
    return {ast.unparse(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)}


def _segment(node):
    text = ast.get_source_segment(LOCAL_UI_SRC, node)
    if text is None:
        raise AssertionError("无法截取 AST 节点源码：%s" % ast.unparse(node)[:80])
    return text


def _load_local_ui_module():
    spec = importlib.util.spec_from_file_location("local_ui_contract_under_test", LOCAL_UI)
    if spec is None or spec.loader is None:
        raise AssertionError("无法加载 local_ui.py 做只读 backend 检查")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- MainActivity

def test_main_java_quick_page_entry():
    """快捷设置选中 / onCreate 恢复 / onResume 都会触发不依赖服务端的 bootstrap。"""
    code = _strip_java_comments(MAIN_SRC)
    for imp in ("import android.content.Context;",
                "import com.chaquo.python.PyObject;",
                "import com.chaquo.python.Python;",
                "import java.io.File;"):
        if imp not in code:
            raise AssertionError("MainActivity.java 缺少 import：%s" % imp)
    for field in ("private boolean quickBootstrapping;", "private boolean quickReady;"):
        if field.replace("private ", "") not in code:
            raise AssertionError("MainActivity.java 缺少快捷设置标志字段：%s" % field)

    build_quick = _java_method(
        MAIN_SRC, r'View\s+buildQuickPage\s*\(\s*\)\s*\{', "buildQuickPage")
    if "正在准备快捷设置" not in build_quick:
        raise AssertionError("buildQuickPage 占位不是「正在准备快捷设置…」")
    if "启动服务端后显示快捷设置入口" in MAIN_SRC:
        raise AssertionError("未启动服务端时仍保留「启动服务端后显示快捷设置入口」误导占位")
    for token in ("gf-local-panel", "gf-local-placeholder"):
        if token not in build_quick:
            raise AssertionError("buildQuickPage 缺少容器/占位 tag：%s" % token)

    select_tab = _java_method(
        MAIN_SRC, r'void\s+selectTab\s*\(\s*int\s+index\s*\)\s*\{', "selectTab")
    select_pattern = re.compile(
        r'if\s*\(\s*index\s*==\s*1\s*\)\s*\{\s*ensureQuickSettingsBootstrap\s*\(\s*\)\s*;\s*\}')
    matches = select_pattern.findall(select_tab)
    if len(matches) < 2:
        raise AssertionError(
            "selectTab 未在切到（或再次点击）index==1 时触发 ensureQuickSettingsBootstrap")
    if "ensureQuickSettingsBootstrap" in select_pattern.sub("", select_tab):
        raise AssertionError("selectTab 在非 index==1 分支也触发了快捷设置 bootstrap")

    on_resume = _java_method(
        MAIN_SRC, r'void\s+onResume\s*\(\s*\)\s*\{', "onResume")
    resume_pattern = re.compile(
        r'if\s*\(\s*activeTab\s*==\s*1\s*\)\s*\{\s*ensureQuickSettingsBootstrap\s*\(\s*\)\s*;\s*\}')
    if not resume_pattern.search(on_resume):
        raise AssertionError("onResume 在当前为快捷设置页（activeTab == 1）时未触发 bootstrap")
    if "ensureQuickSettingsBootstrap" in resume_pattern.sub("", on_resume):
        raise AssertionError("onResume 在非快捷设置页也会触发快捷设置 bootstrap")

    on_create = _java_method(
        MAIN_SRC,
        r'void\s+onCreate\s*\(\s*Bundle\s+savedInstanceState\s*\)\s*\{', "onCreate")
    restore = re.search(
        r'savedInstanceState\s*!=\s*null\s*&&\s*savedInstanceState\.getInt\s*\(\s*STATE_TAB\s*,\s*0\s*\)\s*==\s*1\s*\)\s*\{\s*selectTab\s*\(\s*1\s*\)\s*;\s*\}',
        on_create, re.S)
    if not restore:
        raise AssertionError("onCreate 恢复 tab=1 时没有走 selectTab(1)（不会触发快捷设置 bootstrap）")
    if "showFirstLaunchNoticeIfNeeded();" not in on_create:
        raise AssertionError("onCreate 的首启免费声明调用被改动")


def test_main_java_bootstrap_flows():
    """后台 bootstrap 不依赖 ServerService.isRunning、先解包再 Python 挂载、失败可见。"""
    body = _java_method(
        MAIN_SRC,
        r'void\s+ensureQuickSettingsBootstrap\s*\(\s*\)\s*\{',
        "ensureQuickSettingsBootstrap").replace(" ", "")
    if not re.search(r'if\s*\(\s*quickReady\s*\|\|\s*quickBootstrapping\s*\)\s*\{\s*return\s*;\s*\}', body):
        raise AssertionError("bootstrap 缺少 quickReady/quickBootstrapping 单飞保护")
    for token in (
            'quickBootstrapping=true;',
            '"正在准备快捷设置…"',
            'newThread(',
            'Payload.ensure(',
            'Payload.ensureCode(',
            'PyRuntime.ensurePythonStarted(',
            'getModule("sys")',
            'callAttr("count",dirPath)',
            'callAttr("insert",0,dirPath)',
            'getModule("local_ui")',
            'callAttr("prepare_android_ui",dirPath)',
            'callAttr("ensure_android_ui",dirPath,MainActivity.this)',
            'runOnUiThread(',
            'isFinishing()',
            'isDestroyed()',
            'quickBootstrapping=false;',
            'quickReady=true;',
            'showQuickSettingsFailure(',
            'Throwable'):
        if token not in body:
            raise AssertionError("ensureQuickSettingsBootstrap 缺少必需逻辑：%s" % token)
    for forbidden in (
            'ServerService.isRunning', 'startServerService', 'ACTION_START',
            'startForegroundService', 'startService(', 'bindService(',
            'startActivity(', 'runpy', '启动服务端后显示'):
        if forbidden in body:
            raise AssertionError(
                "ensureQuickSettingsBootstrap 不应依赖或启动服务端：%s" % forbidden)
    if body.index('quickBootstrapping=true;') > body.index('newThread('):
        raise AssertionError("bootstrap 应先置单飞标志再启动后台线程")
    if body.count('quickBootstrapping=false;') < 2:
        raise AssertionError("bootstrap 失败/页面销毁时应复位 quickBootstrapping 允许重试")
    if not re.search(
            r'if\s*\(\s*isFinishing\s*\(\s*\)\s*\|\|\s*isDestroyed\s*\(\s*\)\s*\)\s*\{\s*quickBootstrapping\s*=\s*false\s*;\s*return\s*;\s*\}',
            body):
        raise AssertionError("bootstrap 回主线程未先确认 !isFinishing() && !isDestroyed()")

    failure = _java_method(
        MAIN_SRC, r'void\s+showQuickSettingsFailure\s*\(\s*Throwable\s+t\s*\)\s*\{',
        "showQuickSettingsFailure")
    for token in ('AppLog.e(', '"快捷设置加载失败："', 'setQuickPlaceholder(',
                  'isFinishing()', 'isDestroyed()', 'View.VISIBLE' if 'View.VISIBLE' in failure else 'true'):
        if token not in failure:
            raise AssertionError("showQuickSettingsFailure 缺少可见错误/日志逻辑：%s" % token)
    for forbidden in ('startServerService', 'ServerService.isRunning', 'throw new'):
        if forbidden in failure:
            raise AssertionError("showQuickSettingsFailure 不应重抛异常或启动服务端：%s" % forbidden)

    setter = _java_method(
        MAIN_SRC,
        r'void\s+setQuickPlaceholder\s*\(\s*String\s+text\s*,\s*boolean\s+visible\s*\)\s*\{',
        "setQuickPlaceholder")
    for token in ("gf-local-placeholder", "setText(", "setVisibility(",
                  "View.VISIBLE", "View.GONE"):
        if token not in setter:
            raise AssertionError("setQuickPlaceholder 缺少占位更新逻辑：%s" % token)

    starter = _java_method(
        MAIN_SRC, r'void\s+startServerService\s*\(\s*\)\s*\{', "startServerService")
    for token in ("ServerService.ACTION_START", "startForegroundService"):
        if token not in starter:
            raise AssertionError("首页「启动」服务流程被改动：缺少 %s" % token)
    home = _java_method(
        MAIN_SRC, r'View\s+buildHomePage\s*\(\s*\)\s*\{', "buildHomePage")
    if not re.search(r'"启动"\s*,\s*v\s*->\s*startServerService\s*\(\s*\)', home):
        raise AssertionError("首页启动按钮未保持绑定 startServerService()")


# ---------------------------------------------------------------- local_ui.py

def test_local_ui_module_surface():
    """UI-only 入口/默认 backend/install 签名保留。"""
    tree = _parse_local_ui()
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    for required in ("install", "ensure_android_ui", "prepare_android_ui",
                     "_ui_account_write", "_ui_start_account_worker",
                     "_set_backend", "_account_write", "_start_account_worker",
                     "_drain_types", "_prepare_environment", "_module",
                     "_import_social_only"):
        if required not in names:
            raise AssertionError("local_ui.py 缺少顶层函数：%s" % required)

    module_seg = _segment(_top_func(tree, "_module"))
    for token in ("sys.modules.get(name)", "_import_social_only(name)",
                  "'handlers_impl.common'", "'handlers_impl.social'"):
        if token not in module_seg:
            raise AssertionError("_module 缺少已加载复用/仅加载 social 的保护：%s" % token)
    social_only = _segment(_top_func(tree, "_import_social_only"))
    for token in ("types.ModuleType('handlers_impl')",
                  "importlib.import_module('handlers_impl.common')",
                  "del sys.modules['handlers_impl']"):
        if token not in social_only:
            raise AssertionError(
                "搬快捷设置前不应执行 handlers_impl 包 __init__ 的启动副作用：缺少 %s" % token)

    install = _top_func(tree, "install")
    if [a.arg for a in install.args.args] != ["account_write", "start_account_worker", "drain_busy"]:
        raise AssertionError("install 对外签名被改动：%r" % [a.arg for a in install.args.args])
    if install.args.vararg or install.args.kwarg or install.args.kwonlyargs:
        raise AssertionError("install 不应新增可变参数破坏 gfserver.py 既有调用")
    install_seg = _segment(install)
    for token in ("_set_backend(account_write, start_account_worker, drain_busy)",
                  "_ui()", "install_on_main"):
        if token not in install_seg:
            raise AssertionError("install 未升级 backend/刷新界面：缺少 %s" % token)

    ensure = _top_func(tree, "ensure_android_ui")
    if [a.arg for a in ensure.args.args] != ["gf_dir", "activity"]:
        raise AssertionError("ensure_android_ui 签名应为 (gf_dir, activity)")
    ensure_seg = _segment(ensure)
    for token in ("_prepare_environment(gf_dir)", "_is_main_activity(activity)",
                  "_ui()", "'attach'", "is_main_thread", "'post'"):
        if token not in ensure_seg:
            raise AssertionError("ensure_android_ui 缺少直接 attach/主线程逻辑：%s" % token)

    prep = _top_func(tree, "prepare_android_ui")
    prep_seg = _segment(prep)
    if "_prepare_environment(gf_dir)" not in prep_seg:
        raise AssertionError("prepare_android_ui 未设置 cwd/sys.path")
    for token in ("handlers_impl.social", "procurement_themes", "event_control", "login_bg"):
        if token not in prep_seg:
            raise AssertionError("prepare_android_ui 未预热设置模块：%s" % token)

    env = _top_func(tree, "_prepare_environment")
    env_seg = _segment(env)
    for token in ("os.chdir(path)", "sys.path.insert(0, path)", "os.environ.setdefault"):
        if token not in env_seg:
            raise AssertionError("_prepare_environment 缺少 cwd/sys.path/GF_* 默认逻辑：%s" % token)
    for forbidden in ("gfserver", "runpy", "http.server", "serve_forever"):
        if forbidden in env_seg:
            raise AssertionError("_prepare_environment 不应启动服务端：%s" % forbidden)

    # 默认 UI-only backend 结构
    backend_assign = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_backend" for t in node.targets):
            backend_assign = node
    if backend_assign is None:
        raise AssertionError("local_ui.py 缺少默认 _backend 定义")
    if not isinstance(backend_assign.value, ast.Dict):
        raise AssertionError("_backend 默认值应为 dict")
    keys = {k.value for k in backend_assign.value.keys if isinstance(k, ast.Constant)}
    for key in ("account_write", "start_account_worker", "drain_busy", "real"):
        if key not in keys:
            raise AssertionError("默认 _backend 缺少键：%s" % key)
    default_src = ast.unparse(backend_assign.value)
    for token in ("_ui_account_write", "_ui_start_account_worker", "UiAccountBusy", "False"):
        if token not in default_src:
            raise AssertionError("默认 _backend 未绑定 UI-only 实现：缺少 %s" % token)

    busy_cls = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "UiAccountBusy"]
    if not busy_cls or "Exception" not in [ast.unparse(b) for b in busy_cls[0].bases]:
        raise AssertionError("缺少本地 UiAccountBusy 异常类（应继承 Exception）")

    # 生命周期回调只注册一次（整份源码只允许一处 registerActivityLifecycleCallbacks）
    if LOCAL_UI_SRC.count("registerActivityLifecycleCallbacks(") != 1:
        raise AssertionError("ActivityLifecycleCallbacks 注册点不唯一，可能重复注册")
    build = _top_func(tree, "_build_ui")
    build_seg = _segment(build)
    if "if ui_state['lifecycle_registered']:" not in build_seg:
        raise AssertionError("register_lifecycle 缺少只注册一次的幂等保护")
    for token in ("'gf-local-panel'", "'gf-local-placeholder'", "'快捷设置加载失败：'"):
        if token not in build_seg:
            raise AssertionError("_build_ui 缺少快捷设置容器/可见错误文案：%s" % token)


def test_local_ui_attach_order_and_errors():
    """attach 先逐行加行，三行成功后才隐藏 placeholder；失败保留可见错误。"""
    tree = _parse_local_ui()
    attach = _nested_func(tree, "_build_ui", "attach")
    attach_seg = _segment(attach)

    for needle in (
            "'gf-local-panel'", "'gf-local-placeholder'",
            "failed.append((label, reason))", "show_row_error(",
            "clear_row_error(", "existing.setOnClickListener(Click(click_fn))",
            "update_row(existing)", "'快捷设置加载失败：'",
            "placeholder.setVisibility(0)"):
        if needle not in attach_seg:
            raise AssertionError("attach 缺少逐行/错误提示逻辑：%s" % needle)

    row_error = _segment(_nested_func(tree, "_build_ui", "show_row_error"))
    for needle in ("'%s加载失败：%s'", "panel.addView(view, lp)", "old.setText(text)"):
        if needle not in row_error:
            raise AssertionError("show_row_error 缺少可见错误行逻辑：%s" % needle)
    page_error = _segment(_nested_func(tree, "_build_ui", "set_page_error"))
    for needle in ("'快捷设置加载失败：'", "placeholder.setVisibility(0)"):
        if needle not in page_error:
            raise AssertionError("set_page_error 缺少可见错误占位逻辑：%s" % needle)

    hide_calls = []
    panel_adds = []
    for node in ast.walk(attach):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if (node.func.attr == "setVisibility" and node.args
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == 8
                and ast.unparse(node.func.value) == "placeholder"):
            hide_calls.append(node)
        if node.func.attr == "addView" and ast.unparse(node.func.value) == "panel":
            panel_adds.append(node)
    if len(hide_calls) != 1:
        raise AssertionError("attach 中 placeholder.setVisibility(8) 应恰好出现一次（全部成功分支）")
    hide = hide_calls[0]
    if not panel_adds:
        raise AssertionError("attach 没有向 panel 添加三行入口")
    if max(n.lineno for n in panel_adds) >= hide.lineno:
        raise AssertionError("attach 在添加三行之前就隐藏了 placeholder")

    loops = [n for n in ast.walk(attach)
             if isinstance(n, ast.For) and "icon_name" in ast.unparse(n.target)]
    if len(loops) != 1:
        raise AssertionError("attach 中应恰好有一个三行构建循环（tag/icon/click/label）")
    loop = loops[0]
    if not (loop.lineno < hide.lineno > loop.end_lineno):
        raise AssertionError("attach 隐藏 placeholder 不在三行循环结束之后")
    failed_ifs = [n for n in ast.walk(attach)
                  if isinstance(n, ast.If) and isinstance(n.test, ast.Name)
                  and n.test.id == "failed"]
    if not failed_ifs:
        raise AssertionError("attach 缺少 if failed: 可见错误分支")
    if not all(n.end_lineno < hide.lineno for n in failed_ifs):
        raise AssertionError("attach 的失败分支没有在隐藏 placeholder 之前返回")
    if not any(isinstance(x, ast.Return) for n in failed_ifs for x in n.body):
        raise AssertionError("attach 的 if failed: 分支没有提前返回")

    row_try_ok = False
    for node in ast.walk(loop):
        if not isinstance(node, ast.Try):
            continue
        for handler in node.handlers:
            calls = _calls(handler)
            if (handler.type is not None and ast.unparse(handler.type) == "Exception"
                    and "failed.append" in calls and "show_row_error" in calls):
                row_try_ok = True
    if not row_try_ok:
        raise AssertionError("attach 未逐行 try/except 构建并在失败时显示可见错误行")

    # 旧版无 panel 路径也必须逐项容错并返回可见错误，而不是空白
    if "legacy_specs" not in attach_seg or "show_legacy_error(" not in attach_seg:
        raise AssertionError("attach 旧版界面路径缺少可见错误兜底")


def test_local_ui_dialogs_use_dynamic_backend():
    """对话框通过动态 backend 读写，install 升级后旧行自动使用真实账号写准入。"""
    tree = _parse_local_ui()
    proc = _segment(_nested_func(tree, "_build_ui", "open_procurement_dialog"))
    login = _segment(_nested_func(tree, "_build_ui", "open_login_bg_dialog"))
    event = _segment(_nested_func(tree, "_build_ui", "open_event_dialog"))

    if "with _account_write():" not in proc:
        raise AssertionError("采购设置保存未通过动态 _account_write()")
    for token in ("social.save_outfit_rate(", "except _drain_types() as exc:",
                  "social.outfit_rate_bp()"):
        if token not in proc:
            raise AssertionError("采购设置缺少动态 backend/设置模块调用：%s" % token)
    if re.search(r"(?<!_)account_write\s*\(", proc):
        raise AssertionError("采购设置仍闭包捕获 install 的静态 account_write")
    if "with _account_write():" not in login or "lbg.set_selected(" not in login:
        raise AssertionError("登录背景切换未通过动态 _account_write()")
    for token in ("_start_account_worker(worker", "ec.save_state(",
                  "ec.reset_all("):
        if token not in event:
            raise AssertionError("活动控制缺少动态 worker 保存调用：%s" % token)
    if re.search(r"(?<!_)\bstart_account_worker\s*\(", event):
        raise AssertionError("活动控制仍闭包捕获 install 的静态 start_account_worker")

    # 动态读取逻辑本身必须读模块级 _backend，而不是一次性绑定
    dyn = _segment(_top_func(tree, "_account_write"))
    if "_backend_snapshot()['account_write']" not in dyn:
        raise AssertionError("_account_write 未动态读取当前 backend")
    dyn_worker = _segment(_top_func(tree, "_start_account_worker"))
    if "_backend_snapshot()['start_account_worker']" not in dyn_worker:
        raise AssertionError("_start_account_worker 未动态读取当前 backend")
    drain = _segment(_top_func(tree, "_drain_types"))
    if "_backend_snapshot()" not in drain or "UiAccountBusy" not in drain:
        raise AssertionError("_drain_types 未同时兼容 UI-only 与真实停写异常")


def test_local_ui_backend_behavior_in_memory():
    """默认 UI-only backend 可重入；升级后动态读写全部走真实 backend。"""
    mod = _load_local_ui_module()
    if mod._backend["real"] is not False:
        raise AssertionError("默认 backend 应为 UI-only（real=False）")
    if mod._backend["account_write"] is not mod._ui_account_write:
        raise AssertionError("默认 account_write 不是 UI-only 可重入实现")
    if mod._backend["start_account_worker"] is not mod._ui_start_account_worker:
        raise AssertionError("默认 start_account_worker 不是 UI-only 实现")
    if mod._backend["drain_busy"] is not mod.UiAccountBusy:
        raise AssertionError("默认 drain_busy 不是本地 UiAccountBusy")
    if not issubclass(mod.UiAccountBusy, Exception):
        raise AssertionError("UiAccountBusy 应继承 Exception")

    # 默认写准入可重入（嵌套 with 不死锁）且无参/带 generation 均可用
    with mod._account_write():
        with mod._account_write():
            with mod._account_write(3):
                pass
    if mod._drain_types() != (mod.UiAccountBusy,):
        raise AssertionError("默认停写异常集合应只含 UiAccountBusy")

    seen = []
    worker = mod._ui_start_account_worker(
        lambda: seen.append(threading.current_thread()), name="gf-ui-test", daemon=True)
    worker.join(5)
    if not seen:
        raise AssertionError("_ui_start_account_worker 未执行目标函数")
    thread = seen[0]
    if thread.name != "gf-ui-test" or not thread.daemon:
        raise AssertionError("_ui_start_account_worker 应创建指定名称的 daemon 线程")

    # 升级真实 backend：所有动态调用立即生效（已创建的回调再次执行也会读到）
    events = []

    @contextmanager
    def real_write(generation=None):
        events.append(("enter", generation))
        yield
        events.append(("exit", generation))

    def real_start(target, **options):
        events.append(("start", options.get("name")))
        target()
        return "started"

    class RealBusy(Exception):
        pass

    mod._set_backend(real_write, real_start, RealBusy)
    if mod._backend["real"] is not True:
        raise AssertionError("_set_backend 未把 real 标记置为 True")
    with mod._account_write():
        pass
    with mod._account_write(9):
        pass
    if events[:4] != [("enter", None), ("exit", None),
                      ("enter", 9), ("exit", 9)]:
        raise AssertionError("升级真实 backend 后 _account_write 未动态切换：%r" % events)
    mod._start_account_worker(lambda: events.append(("ran",)), name="gf-real-test")
    if ("start", "gf-real-test") not in events or ("ran",) not in events:
        raise AssertionError("升级真实 backend 后 _start_account_worker 未动态切换")
    if mod._drain_types() != (mod.UiAccountBusy, RealBusy):
        raise AssertionError("升级后 _drain_types 应同时包含本地与真实异常类")

    try:
        mod._set_backend(None, real_start, RealBusy)
    except TypeError:
        pass
    else:
        raise AssertionError("_set_backend 应拒绝非法 account_write")


# ---------------------------------------------------------------- import guard

def test_handlers_import_guard_shared_between_local_ui_and_gfserver():
    """快捷设置临时 handlers_impl 包壳与 gfserver 的 import handlers 共用同进程锁。"""
    tree = _parse_local_ui()
    guard = _top_func(tree, "handlers_import_guard")
    guard_seg = _segment(guard)
    for token in ("with _HANDLERS_IMPORT_LOCK:", "yield"):
        if token not in guard_seg:
            raise AssertionError("handlers_import_guard 未使用模块级锁：缺少 %s" % token)
    lock_assign = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_HANDLERS_IMPORT_LOCK"
                for t in node.targets):
            lock_assign = node
    if lock_assign is None or "threading.RLock()" not in ast.unparse(lock_assign.value):
        raise AssertionError("缺少可重入模块级锁 _HANDLERS_IMPORT_LOCK = threading.RLock()")

    social_only = _top_func(tree, "_import_social_only")
    guarded = [n for n in social_only.body if isinstance(n, ast.With)
               and len(n.items) == 1
               and ast.unparse(n.items[0].context_expr) == "handlers_import_guard()"]
    if len(guarded) != 1:
        raise AssertionError("_import_social_only 必须恰有一处 with handlers_import_guard()")
    block = guarded[0]
    shell_nodes = [n for n in ast.walk(social_only)
                   if isinstance(n, ast.Subscript)
                   and ast.unparse(n.value) == "sys.modules"
                   and isinstance(n.slice, ast.Constant)
                   and n.slice.value == "handlers_impl"]
    if not shell_nodes:
        raise AssertionError("_import_social_only 缺少 sys.modules['handlers_impl'] 临时包壳操作")
    inner = {n for stmt in block.body for n in ast.walk(stmt)}
    for node in shell_nodes:
        if node not in inner:
            raise AssertionError(
                "_import_social_only 对 sys.modules['handlers_impl'] 的操作必须在锁内（line %s）"
                % node.lineno)

    server_tree = ast.parse(GF_SERVER_SRC, filename="server/gfserver.py")
    handler_imports = [n for n in ast.walk(server_tree) if isinstance(n, ast.Import)
                       and any(a.name == "handlers" for a in n.names)]
    if len(handler_imports) != 1:
        raise AssertionError(
            "server/gfserver.py 应恰有一处 import handlers，实际 %d 处" % len(handler_imports))
    guard_blocks = [n for n in ast.walk(server_tree) if isinstance(n, ast.With)
                    and len(n.items) == 1
                    and ast.unparse(n.items[0].context_expr)
                    == "local_ui.handlers_import_guard()"]
    if len(guard_blocks) != 1 or guard_blocks[0] not in server_tree.body:
        raise AssertionError(
            "server/gfserver.py 缺少顶层唯一的 with local_ui.handlers_import_guard():")
    if handler_imports[0] not in {x for stmt in guard_blocks[0].body
                                 for x in ast.walk(stmt)}:
        raise AssertionError("server/gfserver.py 的 import handlers 不在 handlers_import_guard 锁内")
    if "import local_ui" not in GF_SERVER_SRC:
        raise AssertionError("server/gfserver.py 缺少 import local_ui")


def test_local_ui_handlers_import_guard_serializes_concurrent_import():
    """临时 handlers_impl 包壳窗口与 gfserver 风格 import handlers 不会并发重叠。"""
    mod = _load_local_ui_module()
    real_import_module = importlib.import_module
    entered = threading.Event()
    release = threading.Event()
    server_entered = threading.Event()
    observed = {}
    server_seen = {}
    errors = []
    missing = object()

    class FakeModule(object):
        pass

    def fake_import_module(name, package=None):
        if name == "handlers_impl.common":
            observed["shell"] = sys.modules.get("handlers_impl")
            entered.set()
            if not release.wait(10):
                raise AssertionError("并发测试等待超时")
            return FakeModule()
        if name == "handlers_impl.social":
            return FakeModule()
        return real_import_module(name, package)

    def quick_like_import():
        try:
            mod._import_social_only("handlers_impl.social")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
            release.set()

    def server_like_import():
        try:
            # 与 gfserver.py 顶层 `with local_ui.handlers_import_guard(): import handlers` 同构
            with mod.handlers_import_guard():
                server_seen["handlers_impl"] = sys.modules.get("handlers_impl", missing)
                server_entered.set()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    saved_shell = sys.modules.get("handlers_impl", missing)
    sys.modules.pop("handlers_impl", None)
    quick = server = None
    importlib.import_module = fake_import_module
    try:
        quick = threading.Thread(target=quick_like_import, daemon=True)
        quick.start()
        if not entered.wait(10):
            raise AssertionError("快捷设置导入窗口未进入")
        shell = observed.get("shell")
        if not isinstance(shell, types.ModuleType) or getattr(shell, "__name__", "") != "handlers_impl":
            raise AssertionError("临时窗口内 sys.modules['handlers_impl'] 不是临时包壳：%r" % (shell,))
        if sys.modules.get("handlers_impl") is not shell:
            raise AssertionError("临时包壳未安装到 sys.modules")
        server = threading.Thread(target=server_like_import, daemon=True)
        server.start()
        if server_entered.wait(0.5):
            raise AssertionError(
                "handlers_import_guard 未阻塞并发导入：服务端侧落进了临时包壳窗口")
        release.set()
        server.join(10)
        quick.join(10)
    finally:
        release.set()
        for thread in (quick, server):
            if thread is not None and thread.is_alive():
                thread.join(10)
        importlib.import_module = real_import_module
        if saved_shell is missing:
            sys.modules.pop("handlers_impl", None)
        else:
            sys.modules["handlers_impl"] = saved_shell
    if errors:
        raise AssertionError("并发导入测试出现异常：%r" % (errors,))
    if not server_entered.is_set():
        raise AssertionError("锁释放后服务端侧仍未取得 handlers_import_guard")
    if server_seen.get("handlers_impl", missing) is not missing:
        raise AssertionError("服务端侧进入时仍看到 sys.modules['handlers_impl']：%r"
                             % (server_seen.get("handlers_impl"),))
    if sys.modules.get("handlers_impl", missing) is not missing:
        raise AssertionError("临时包壳在窗口结束后未从 sys.modules 清理")


# ---------------------------------------------------------------- .gitignore

def test_gitignore_keeps_android_host_ignored():
    lines = [ln.strip() for ln in GITIGNORE_SRC.splitlines()]
    active = [ln for ln in lines if ln and not ln.startswith("#")]
    if "android-server/" not in active:
        raise AssertionError(".gitignore 缺少整目录忽略规则 android-server/（宿主源码不得加进 git）")
    if "android-server/**" in active:
        raise AssertionError(".gitignore 不应改成 android-server/** 放开被忽略宿主")
    file_exceptions = [ln for ln in active if ln.startswith("!android-server")]
    if file_exceptions:
        raise AssertionError(
            ".gitignore 不得放开被忽略的 android-server 宿主文件：%r" % file_exceptions)


# android-server/ 整目录被 .gitignore 忽略；只有下列文件被跟踪，其中 MainActivity.java 是
# 用户 2027-01-01 批准的唯一例外（快捷设置宿主侧修复需要可复现），其余宿主文件不得入库。
TRACKED_HOST_FILES = [
    "android-server/app/src/main/java/com/gfserver/phone/Payload.java",
    "android-server/app/src/main/java/com/gfserver/phone/MainActivity.java",
    "android-server/tools/make_assets.py",
]


def test_only_approved_host_files_are_tracked():
    result = subprocess.run(["git", "ls-files", "android-server"], cwd=str(ROOT),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", check=False)
    if result.returncode != 0:
        raise AssertionError(f"git ls-files android-server 失败：{result.stderr.strip()}")
    tracked = sorted(line for line in result.stdout.splitlines() if line.strip())
    expected = sorted(TRACKED_HOST_FILES)
    if tracked != expected:
        raise AssertionError(f"android-server 下被跟踪的文件必须恰为 {expected!r}，实际 {tracked!r}")


TESTS = [
    ("MainActivity 快捷设置入口触发（selectTab/onCreate 恢复/onResume）",
     test_main_java_quick_page_entry),
    ("MainActivity 后台 bootstrap 不依赖服务端且失败可见",
     test_main_java_bootstrap_flows),
    ("local_ui 暴露 UI-only 入口/默认 backend/install 签名保留",
     test_local_ui_module_surface),
    ("local_ui attach 先加行后隐藏 placeholder、逐行可见错误",
     test_local_ui_attach_order_and_errors),
    ("local_ui 对话框使用动态 backend",
     test_local_ui_dialogs_use_dynamic_backend),
    ("local_ui 默认 UI-only backend 与升级行为（内存）",
     test_local_ui_backend_behavior_in_memory),
    ("快捷设置临时 handlers_impl 包壳与 gfserver 的 import handlers 共用同进程锁（静态）",
     test_handlers_import_guard_shared_between_local_ui_and_gfserver),
    ("快捷设置临时 handlers_impl 包壳窗口与服务端风格导入并发串行化（线程）",
     test_local_ui_handlers_import_guard_serializes_concurrent_import),
    (".gitignore 保持 android-server/ 整目录忽略，不放开被忽略宿主",
     test_gitignore_keeps_android_host_ignored),
    ("android-server 下仅 Payload/make_assets 与唯一例外 MainActivity.java 被跟踪",
     test_only_approved_host_files_are_tracked),
]


def main():
    passed = 0
    failed = 0
    for name, fn in TESTS:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            print("FAIL %s | %s: %s" % (name, type(exc).__name__, exc))
            failed += 1
        else:
            print("PASS %s" % name)
            passed += 1
    print("---- 结果：%d PASS, %d FAIL ----" % (passed, failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
