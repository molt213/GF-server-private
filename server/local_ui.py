"""Android-only settings buttons on the GF server home screen (Procurement + Event Control).

无 HTTP 服务端进程时也能工作：模块默认安装 UI-only backend（本地可重入写锁 +
daemon 工作线程 + 本地 busy 异常），设置读写直接落盘到 gf_dir 下的同一份数据文件。
gfserver.py 启动后调用 install(...) 把 backend 升级为真实账号停写准入；所有对话框
回调每次执行时动态读取当前 backend，因此先由 UI-only 入口创建的行在服务端启动后
自动获得真实账号写准入。
"""
import os
import sys
import threading
import traceback
from contextlib import contextmanager


_LAUNCHER_ENV = {
    "GF_BIND_HOST": "127.0.0.1",
    "GF_HTTP_PORT": "8080",
    "GF_HTTPS_PORT": "8443",
    "GF_PUBLIC_HOST": "127.0.0.1",
    "GF_PUBLIC_ADDR": "http://127.0.0.1:8080",
}


class UiAccountBusy(Exception):
    """UI-only backend 的本地停写异常（与真实 AccountDrainBusy 同义）。"""


_ui_write_lock = threading.RLock()


@contextmanager
def _ui_account_write(generation=None):
    """没有服务端进程时的可重入写锁，替代真实账号停写/换档准入。"""
    with _ui_write_lock:
        yield


def _ui_start_account_worker(target, **thread_options):
    """UI-only backend 的后台工作线程（daemon）。"""
    name = thread_options.pop('name', 'gf-ui-worker')
    daemon = thread_options.pop('daemon', True)
    thread = threading.Thread(target=target, name=name, daemon=daemon,
                              **thread_options)
    thread.start()
    return thread


_backend_lock = threading.RLock()
_backend = {
    'account_write': _ui_account_write,
    'start_account_worker': _ui_start_account_worker,
    'drain_busy': UiAccountBusy,
    'real': False,
}


def _backend_snapshot():
    with _backend_lock:
        return dict(_backend)


def _set_backend(account_write, start_account_worker, drain_busy):
    """把默认 UI-only backend 升级为 gfserver 提供的真实账号停写准入。"""
    if not callable(account_write) or not callable(start_account_worker):
        raise TypeError('invalid account_write/start_account_worker backend')
    if not isinstance(drain_busy, type) or not issubclass(drain_busy, BaseException):
        raise TypeError('invalid drain_busy exception type')
    with _backend_lock:
        _backend['account_write'] = account_write
        _backend['start_account_worker'] = start_account_worker
        _backend['drain_busy'] = drain_busy
        _backend['real'] = True


def _account_write(generation=None):
    """动态读取当前 backend 的写准入（兼容真实 _account_write 的 generation 参数）。"""
    fn = _backend_snapshot()['account_write']
    return fn() if generation is None else fn(generation)


def _start_account_worker(target, **thread_options):
    return _backend_snapshot()['start_account_worker'](target, **thread_options)


def _drain_types():
    """同时捕获 UI-only 与已升级真实 backend 的停写异常，动态读取。"""
    real = _backend_snapshot().get('drain_busy')
    if isinstance(real, type) and issubclass(real, BaseException) and real is not UiAccountBusy:
        return (UiAccountBusy, real)
    return (UiAccountBusy,)


_MODULES_LOCK = threading.Lock()
_MODULES = {}
_HANDLERS_IMPORT_LOCK = threading.RLock()


@contextmanager
def handlers_import_guard():
    """快捷设置临时 handlers_impl 包壳与服务端 import handlers 共用的同进程锁。

    _import_social_only 持锁期间把 sys.modules['handlers_impl'] 临时替换为包壳；
    gfserver.py 的 import handlers（会执行 handlers_impl 包 __init__）也先取得
    同一把锁，因此其它线程的 handlers 导入不会落进临时包壳窗口。
    """
    with _HANDLERS_IMPORT_LOCK:
        yield


def _import_social_only(name):
    """只加载 handlers_impl.common / social 的纯设置函数，不执行包 __init__。
    handlers_impl/__init__.py 会导入全部业务 handler 模块，战斗盘恢复/活动回收等
    启动副作用不能在「还没启动服务端、只是打开快捷设置页」时提前发生。临时包壳
    只在 handlers_import_guard 锁内存在，gfserver 的 import handlers 也取同一把锁
    串行化；加载后删除临时包对象、保留子模块，服务端启动时复用并补齐其余模块。
    """
    import importlib, types
    with handlers_import_guard():
        existing = sys.modules.get('handlers_impl')
        if existing is None:
            pkg = types.ModuleType('handlers_impl')
            pkg.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         'handlers_impl')]
            pkg.__package__ = 'handlers_impl'
            sys.modules['handlers_impl'] = pkg
        try:
            importlib.import_module('handlers_impl.common')
            return importlib.import_module(name)
        finally:
            if existing is None and sys.modules.get('handlers_impl') is pkg:
                del sys.modules['handlers_impl']


def _module(name):
    with _MODULES_LOCK:
        mod = _MODULES.get(name)
    if mod is not None:
        return mod
    import importlib
    existing = sys.modules.get(name)
    if existing is not None:
        mod = existing
    elif (name in ('handlers_impl.common', 'handlers_impl.social')
          and 'handlers_impl' not in sys.modules):
        mod = _import_social_only(name)
    else:
        mod = importlib.import_module(name)
    with _MODULES_LOCK:
        _MODULES[name] = mod
    return mod


class _LazyModule(object):
    """按需导入设置模块，单个模块失败只影响对应快捷设置行。"""

    def __init__(self, name):
        self._name = name

    def __getattr__(self, attr):
        return getattr(_module(self._name), attr)


def _prepare_environment(gf_dir):
    """与 launcher.py 一致的 cwd/sys.path/GF_* 默认值；不启动服务端。"""
    path = os.path.abspath(str(gf_dir))
    if not os.path.isdir(path):
        raise OSError('快捷设置目录不存在：%s' % path)
    os.chdir(path)
    if path not in sys.path:
        sys.path.insert(0, path)
    for key, value in _LAUNCHER_ENV.items():
        os.environ.setdefault(key, value)
    os.environ.setdefault('GF_CERT', os.path.join(path, 'certs', 'server.crt'))
    os.environ.setdefault('GF_KEY', os.path.join(path, 'certs', 'server.key'))
    return path


def error(text=None):
    try:
        log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, 'local_ui.log'), 'a', encoding='utf8') as f:
            if text:
                f.write('[%s]\n' % text)
            f.write(traceback.format_exc()[-1600:] + '\n')
    except Exception:
        pass


def _short_error(exc):
    text = str(exc).strip() or exc.__class__.__name__
    return text if len(text) <= 160 else text[:157] + '...'


def _is_main_activity(act):
    try:
        return act is not None and str(act.getClass().getName()).endswith('.MainActivity')
    except Exception:
        return False


_UI_LOCK = threading.RLock()
_UI = None


def _ui():
    global _UI
    with _UI_LOCK:
        if _UI is None:
            _UI = _build_ui()
        return _UI


def _build_ui():
    from java import dynamic_proxy, jclass
    from android.os import Handler, Looper
    from android.widget import TextView, EditText, FrameLayout, LinearLayout, Toast, ImageView
    from android.widget import ListView, ArrayAdapter, ScrollView, CheckBox
    from android.app import AlertDialog
    from android.graphics import Typeface
    from android.graphics.drawable import GradientDrawable, RippleDrawable
    from android.content.res import ColorStateList
    from android.text import TextUtils
    from java.lang import Runnable
    from com.chaquo.python import Python

    social = _LazyModule('handlers_impl.social')
    pt = _LazyModule('procurement_themes')
    ec = _LazyModule('event_control')
    lbg = _LazyModule('login_bg')

    app = Python.getPlatform().getApplication()
    main = Handler(Looper.getMainLooper())
    tag_proc = 'local.gf.procurement'
    tag_evt = 'local.gf.events'
    tag_bg = 'local.gf.loginbg'

    def px(v):
        return int(v * app.getResources().getDisplayMetrics().density + 0.5)

    def argb(value):
        return value - 0x100000000 if value > 0x7FFFFFFF else value

    def palette(ctx):
        """与 Ui.java 一致的 MD3 明/暗品牌橙配色（仅本组快捷入口与弹窗使用）。"""
        mode = ctx.getResources().getConfiguration().uiMode & 48
        if mode == 32:  # UI_MODE_NIGHT_YES
            return {
                'tonal_bg': argb(0xFF57432B), 'tonal_fg': argb(0xFFFBDEBC),
                'primary': argb(0xFFF6BC6F), 'on_primary': argb(0xFF462B00),
                'on_surface': argb(0xFFEDE0D4), 'on_surface_variant': argb(0xFFD3C4B4),
                'outline': argb(0xFF9C8F80),
                'card': argb(0xFF211B13), 'icon_bg': argb(0xFF57432B),
                'on_icon_bg': argb(0xFFFBDEBC), 'ripple': argb(0x33FFFFFF),
            }
        return {
            'tonal_bg': argb(0xFFFBDEBC), 'tonal_fg': argb(0xFF57432B),
            'primary': argb(0xFF805611), 'on_primary': argb(0xFFFFFFFF),
            'on_surface': argb(0xFF211B13), 'on_surface_variant': argb(0xFF4F4539),
            'outline': argb(0xFF817568),
            'card': argb(0xFFF9ECDF), 'icon_bg': argb(0xFFFBDEBC),
            'on_icon_bg': argb(0xFF57432B), 'ripple': argb(0x1F000000),
        }

    def proc_label():
        return '采购设置  %g%%' % (social.outfit_rate_bp() / 100)

    def evt_label():
        n = ec.active_override_count()
        return ('活动控制  %d' % n) if n else '活动控制'

    def bg_label():
        cur = lbg.selected_id()
        return '登录背景  已换' if cur != lbg.DEFAULT_ID else '登录背景'

    def row_texts(tag):
        """快捷设置页三行的标题与动态副标题。"""
        if tag == tag_proc:
            return '采购设置', '当前概率 %g%% · 点击调整主题与概率' % (
                social.outfit_rate_bp() / 100)
        if tag == tag_evt:
            n = ec.active_override_count()
            return '活动控制', (('已生效 %d 项覆盖 · 点击管理' % n) if n
                              else '未改动官方活动 · 点击管理')
        cur = lbg.selected_id()
        if cur != lbg.DEFAULT_ID:
            item = lbg.selected_item()
            return '登录背景', '已切换：%s' % (item.get('name') or cur)
        return '登录背景', '当前：官方默认 · 点击自选'

    # 已生成的快捷设置行：tag -> (row, title, sub)。刷新文案时直接用引用，
    # 不再依赖 Java findViewWithTag 找回子控件（部分设备上该查找对 Python 侧
    # setTag 的字符串不命中，会把 LinearLayout 当成旧版 TextView 去 setText）。
    row_views = {}

    def child_by_tag(parent, want):
        """纯 Python 侧按 tag 遍历直接子 view，用 str 比较而不走 Java equals。"""
        if parent is None:
            return None
        try:
            count = parent.getChildCount()
        except Exception:
            return None
        for i in range(count):
            v = parent.getChildAt(i)
            try:
                if str(v.getTag() or '') == want:
                    return v
            except Exception:
                continue
        return None

    def deep_by_tag(parent, want):
        """递归版：findViewWithTag 返回 None 时的兜底。"""
        found = child_by_tag(parent, want)
        if found is not None or parent is None:
            return found
        try:
            count = parent.getChildCount()
        except Exception:
            return None
        for i in range(count):
            v = parent.getChildAt(i)
            if hasattr(v, 'getChildCount'):
                found = deep_by_tag(v, want)
                if found is not None:
                    return found
        return None

    def update_row(row):
        """保存后刷新快捷设置行（同时兼容旧版悬浮按钮 TextView）。"""
        if row is None:
            return
        try:
            tag = str(row.getTag() or '')
        except Exception:
            return
        title = None
        sub = None
        cached = row_views.get(tag)
        if cached is not None:
            title, sub = cached[1], cached[2]
        if title is None:
            title = child_by_tag(row, tag + '.title')
            if title is None:
                try:
                    title = row.findViewWithTag(tag + '.title')
                except Exception:
                    title = None
            if title is not None:
                sub = child_by_tag(row, tag + '.sub')
                if sub is None:
                    try:
                        sub = row.findViewWithTag(tag + '.sub')
                    except Exception:
                        sub = None
        if title is not None:
            t, s = row_texts(tag)
            title.setText(t)
            if sub is not None:
                sub.setText(s)
            row.setContentDescription(t + '，' + s)
        elif isinstance(row, TextView):
            # 旧版首页悬浮按钮才是 TextView；新布局的行是 LinearLayout，不能 setText
            if tag == tag_proc:
                row.setText(proc_label())
            elif tag == tag_evt:
                row.setText(evt_label())
            elif tag == tag_bg:
                row.setText(bg_label())

    class Run(dynamic_proxy(Runnable)):
        def __init__(self, fn):
            super().__init__()
            self.fn = fn

        def run(self):
            try:
                self.fn()
            except Exception:
                error()

    class Click(dynamic_proxy(jclass('android.view.View$OnClickListener'))):
        def __init__(self, fn):
            super().__init__()
            self.fn = fn

        def onClick(self, v):
            try:
                self.fn(v)
            except Exception:
                error()

    class Watch(dynamic_proxy(jclass('android.text.TextWatcher'))):
        def __init__(self, fn):
            super().__init__()
            self.fn = fn

        def beforeTextChanged(self, *args):
            pass

        def onTextChanged(self, *args):
            pass

        def afterTextChanged(self, value):
            try:
                self.fn(str(value.toString()))
            except Exception:
                error()

    class ItemClick(dynamic_proxy(jclass('android.widget.AdapterView$OnItemClickListener'))):
        def __init__(self, fn):
            super().__init__()
            self.fn = fn

        def onItemClick(self, parent, item, pos, rid):
            try:
                self.fn(pos)
            except Exception:
                error()

    def style(v, selected=False):
        pal = palette(v.getContext())
        bg = GradientDrawable()
        bg.setColor(pal['primary'] if selected else pal['tonal_bg'])
        bg.setCornerRadius(px(20))
        v.setBackground(bg)
        v.setTextColor(pal['on_primary'] if selected else pal['tonal_fg'])
        v.setGravity(17)
        v.setTextSize(13.0)
        v.setTypeface(Typeface.create('sans-serif-medium', 0))
        v.setAllCaps(False)

    def add(parent, view, height=-2, margin=4):
        p = LinearLayout.LayoutParams(-1, px(height) if height > 0 else height)
        p.setMargins(0, px(margin), 0, px(margin))
        parent.addView(view, p)
        return view

    def action(parent, title, fn, active=False):
        v = TextView(parent.getContext())
        style(v, active)
        v.setText(title)
        v.setOnClickListener(Click(fn))
        return add(parent, v, 46)

    def caption(parent, title=''):
        v = TextView(parent.getContext())
        v.setTextSize(13.5)
        v.setText(title)
        v.setTextColor(palette(parent.getContext())['on_surface_variant'])
        return add(parent, v)

    def layout(ctx):
        panel = LinearLayout(ctx)
        panel.setOrientation(1)
        panel.setPadding(px(18), px(8), px(18), px(14))
        return panel

    def picker(ctx, title, options, on_choice, hint):
        panel = layout(ctx)
        query = EditText(ctx)
        query.setSingleLine(True)
        query.setHint(hint)
        query.setTextSize(15.5)
        add(panel, query, 46)
        lst = ListView(ctx)
        adapter = ArrayAdapter(ctx, 17367043)
        lst.setAdapter(adapter)
        add(panel, lst, 365)
        dlg = AlertDialog.Builder(ctx).setTitle(title).setView(panel).create()
        visible = []

        def filter_rows(q):
            q = q.lower().strip()
            visible.clear()
            adapter.setNotifyOnChange(False)
            adapter.clear()
            for key, txt, search in options:
                if q in (txt + ' ' + search).lower():
                    visible.append(key)
                    adapter.add(txt)
            if not visible:
                adapter.add('没有匹配项，请换个关键词')
            adapter.notifyDataSetChanged()

        def select(i):
            if 0 <= i < len(visible):
                on_choice(visible[i])
                dlg.dismiss()

        filter_rows('')
        query.addTextChangedListener(Watch(filter_rows))
        lst.setOnItemClickListener(ItemClick(select))
        dlg.getWindow().setSoftInputMode(18)
        dlg.show()

    def choose_mode(ctx, title, choices_list, on_pick):
        panel = layout(ctx)
        dlg = AlertDialog.Builder(ctx).setTitle(title).setView(panel).create()
        for val, text, is_cur in choices_list:
            def _tap(_, v=val):
                on_pick(v)
                dlg.dismiss()
            action(panel, ('✓  ' if is_cur else '') + text, _tap, is_cur)
        dlg.show()

    # ---- Procurement Settings Dialog (existing) -----------------------------

    def open_procurement_dialog(btn):
        ctx = btn.getContext()
        themes, suites, _ = pt.catalog()
        selected = list(social.current_theme())
        scroll = ScrollView(ctx)
        panel = layout(ctx)
        scroll.addView(panel)

        def choose_theme(_):
            def pick(tid):
                selected[:] = [tid, False, themes[tid]['suite'] if tid else 0]
                check.setChecked(False)
                update()

            opts = [(0, '仅保留原有年份池', '关闭 还原 默认')]
            for i, x in themes.items():
                opts.append((i, x['name'] + '   ·   ' + str(len(x['items'])) + ' 件',
                             ' '.join(str(r[0]) + ' ' + r[1] for r in x['items'])))
            picker(ctx, '选择采购主题', opts, pick, '搜主题、人形、装扮或编号')

        def choose_furniture(_):
            def pick(suite):
                selected[2] = suite
                update()

            opts = [(0, '通用家具（仅三星、四星）', '默认')]
            opts.extend((i, '★ 5    ' + x['name'], str(i)) for i, x in suites.items())
            picker(ctx, '追加一套五星家具', opts, pick, '搜索套装名称')

        theme_btn = action(panel, '选择主题', choose_theme)
        furniture_btn = action(panel, '选择家具', choose_furniture)
        check = CheckBox(ctx)
        check.setText('纳入同主题全部装扮（含商城等来源）')
        check.setTextSize(14.0)
        check.setChecked(selected[1])
        add(panel, check)
        summary = caption(panel)

        def update():
            tid, full, suite = selected
            theme_btn.setText((themes[tid]['name'] if tid else '仅年份池') + '    ▸  切换主题')
            check.setVisibility(0 if tid else 8)
            furniture_btn.setVisibility(0 if tid else 8)
            if not tid:
                summary.setText('保留 10 个年份池。可按主题或人形搜索，另开一个置顶主题池。')
                return
            furniture_btn.setText(('通用家具 + ' + suites[suite]['name'] if suite else '通用家具（三星、四星）') + '    ▸  更换')
            rows = pt.choices(*selected)
            kind = '全套' if full else ('来源未标明' if not any(r[2] in (2, 3) for r in rows) else '采购及黑卡')
            summary.setText('装扮 %d 件 · %s\n%s' % (len(rows), kind, '、'.join(r[1] for r in rows)))

        def toggle(v):
            selected[1] = bool(v.isChecked())
            update()

        check.setOnClickListener(Click(toggle))
        update()
        caption(panel, '每抽装扮概率（%） · 所有池共用')
        edit = EditText(ctx)
        edit.setSingleLine(True)
        edit.setInputType(8194)
        edit.setTextSize(21.0)
        edit.setText('%g' % (social.outfit_rate_bp() / 100))
        edit.setSelectAllOnFocus(True)
        add(panel, edit, 48, 0)
        row = LinearLayout(ctx)
        panel.addView(row)
        for value in ('2', '10', '50', '100'):
            v = TextView(ctx)
            v.setText(value + '%')
            style(v)
            v.setOnClickListener(Click(lambda view, n=value: edit.setText(n)))
            p = LinearLayout.LayoutParams(0, px(39), 1.0)
            p.setMargins(px(2), px(6), px(2), px(6))
            row.addView(v, p)
        caption(panel, '可填 0 至 100，最多两位小数。主题按本地分类重组，另含通用家具。切换后退出采购页再进入，年份池和兑换券保留。')
        dlg = AlertDialog.Builder(ctx).setTitle('宿舍采购设置').setView(scroll).create()

        def confirm(_):
            try:
                with _account_write():
                    try:
                        pt.make_banner(selected[0])
                    except Exception:
                        error()
                        Toast.makeText(ctx, '主题标题生成失败，将使用备用横幅', 0).show()
                    social.save_outfit_rate(
                        str(edit.getText().toString()).strip(), tuple(selected))
            except _drain_types() as exc:
                edit.setError(str(exc))
                return
            except ValueError:
                edit.setError('输入 0 至 100，最多两位小数')
                return
            except OSError:
                edit.setError('写入失败，请检查手机剩余空间')
                return
            update_row(btn)
            dlg.dismiss()
            Toast.makeText(ctx, '已保存，请重新进入采购页', 0).show()

        action(panel, '保存设置', confirm, True)
        dlg.getWindow().setSoftInputMode(18)
        dlg.show()

    # ---- Event Control Dialog (new) -----------------------------------------

    def open_event_dialog(btn):
        ctx = btn.getContext()
        cat = ec.catalog()
        active, _, notice = ec.generation_state()
        draft = ec.legacy_draft() if notice else None
        if draft is None:
            draft = active
        busy = [False]

        scroll = ScrollView(ctx)
        panel = layout(ctx)
        scroll.addView(panel)

        if notice:
            caption(panel, notice)
        summary = caption(panel)

        camp_mode_cn = {
            'limited': '限时开启',
            'permanent': '常驻显示',
            'closed': '已结束',
        }
        tri_cn = {'on': '开启', 'off': '已结束', 'default': '默认'}

        def describe_draft():
            items = []
            for k, m in draft['campaigns'].items():
                nm = cat['campaigns'][k]['name']
                items.append('%s[%s]' % (nm, camp_mode_cn.get(m, m)))
            for k, m in draft['prizes'].items():
                nm = cat['prizes'][int(k)]['name']
                items.append('积分:%s[%s]' % (nm, tri_cn.get(m, m)))
            if draft['carnival'] > 0:
                items.append('嘉年华:%s[开启]' % cat['carnivals'][draft['carnival']]['name'])
            elif draft['carnival'] == -1:
                items.append('嘉年华[全部结束]')
            if draft['theater'] > 0:
                items.append('战区:%s[开启]' % cat['theaters'][draft['theater']]['name'])
            elif draft['theater'] == -1:
                items.append('战区[全部结束]')
            if isinstance(draft['battlepass'], int):
                items.append('协议:第%d期[开启]' % draft['battlepass'])
            elif draft['battlepass'] == 'off':
                items.append('前线协议[结束]')
            if draft['returnback'] != 'default':
                items.append('回归活动[%s]' % tri_cn[draft['returnback']])
            if draft['bingo'] != 'default':
                items.append('密钥破译[%s]' % tri_cn[draft['bingo']])
            for k, m in draft['buffs'].items():
                items.append('%s[%s]' % (cat['buffs'][k]['name'], tri_cn.get(m, m)))
            for k, m in draft.get('shops', {}).items():
                sh = cat['shops'].get(int(k))
                if sh:
                    items.append('商店:%s[%s]' % (sh['name'], tri_cn.get(m, m)))
            active_shops = ec.active_shop_currencies(draft)
            if not items:
                return '当前全部为默认状态。点下方任意分类选择活动开启或结束，保存后重登游戏生效。'
            head = '已调整 %d 项（当前上架活动商店 %d 组）：' % (len(items), len(active_shops))
            preview = '、'.join(items[:8])
            if len(items) > 8:
                preview += ' 等 %d 项' % len(items)
            return head + preview

        def pick_campaign(_):
            rows = []
            for c in cat['campaigns_list']:
                k = c['key']
                cur = draft['campaigns'].get(k)
                if cur:
                    tag = '[%s]' % camp_mode_cn[cur]
                    rank = 0
                elif c['orig_type'] == 1:
                    tag = '(限时表·默认过期)'
                    rank = 1
                elif c['in_5233']:
                    tag = '(默认常驻)'
                    rank = 2
                else:
                    tag = '(联动/表外·未开)'
                    rank = 1
                rows.append((rank, k, '%s  %s' % (tag, c['name']), c['search'] + ' ' + tag))
            rows.sort(key=lambda x: x[0])
            opts = [(k, txt, srch) for _, k, txt, srch in rows]

            def on_select(key):
                item = cat['campaigns'][key]
                cur = draft['campaigns'].get(key, 'default')
                def set_mode(m):
                    if m == 'default':
                        draft['campaigns'].pop(key, None)
                    else:
                        draft['campaigns'][key] = m
                    refresh()
                choose_mode(ctx, item['name'], [
                    ('limited', '作为限时活动开启（主界面/活动入口）', cur == 'limited'),
                    ('permanent', '在常驻活动页显示（开启）', cur == 'permanent'),
                    ('closed', '结束并隐藏该活动', cur == 'closed'),
                    ('default', '恢复默认状态', cur == 'default'),
                ], set_mode)

            picker(ctx, '选择活动战役（%d 组）' % len(cat['campaigns_list']),
                   opts, on_select, '搜活动名/联动名/章节号，如 瓦尔哈拉、蝴蝶星云')

        def pick_prize(_):
            rows = []
            for p in cat['prizes_list']:
                pid = str(p['id'])
                cur = draft['prizes'].get(pid)
                if cur:
                    tag = '[%s]' % tri_cn[cur]
                    rank = 0
                else:
                    tag = '(默认常驻)' if p['permanent'] else '(默认限时过期)'
                    rank = 1
                rows.append((rank, pid, '%s  #%s %s' % (tag, pid, p['name']),
                             '%s %s %s' % (pid, p['name'], tag)))
            rows.sort(key=lambda x: x[0])
            opts = [(k, txt, srch) for _, k, txt, srch in rows]

            def on_select(pid):
                item = cat['prizes'][int(pid)]
                cur = draft['prizes'].get(pid, 'default')
                def set_mode(m):
                    if m == 'default':
                        draft['prizes'].pop(pid, None)
                    else:
                        draft['prizes'][pid] = m
                    refresh()
                choose_mode(ctx, '积分档位 · ' + item['name'], [
                    ('on', '开启此积分活动（可领 %d 档）' % item['tiers'], cur == 'on'),
                    ('off', '结束并隐藏此积分活动', cur == 'off'),
                    ('default', '恢复默认状态', cur == 'default'),
                ], set_mode)

            picker(ctx, '选择活动积分档位（%d 项）' % len(cat['prizes_list']),
                   opts, on_select, '搜活动名或积分 ID')

        def pick_carnival(_):
            cur = draft['carnival']
            choices_list = [
                (0, '恢复默认排期', cur == 0),
                (-1, '结束全部嘉年华', cur == -1),
            ]
            for c in cat['carnivals_list']:
                choices_list.append((c['id'], '开启 #%d %s' % (c['id'], c['name']), cur == c['id']))
            def set_c(v):
                draft['carnival'] = v
                refresh()
            choose_mode(ctx, '嘉年华活动', choices_list, set_c)

        def pick_theater(_):
            cur = draft['theater']
            opts = [
                (0, ('✓  ' if cur == 0 else '') + '恢复默认排期', '默认'),
                (-1, ('✓  ' if cur == -1 else '') + '结束全部战区活动', '关闭 结束'),
            ]
            for th in cat['theaters_list']:
                opts.append((th['id'],
                             ('✓  ' if cur == th['id'] else '') + '开启 #%d %s' % (th['id'], th['name']),
                             str(th['id']) + ' ' + th['name']))
            def on_select(v):
                draft['theater'] = v
                refresh()
            picker(ctx, '战区活动（10 期）', opts, on_select, '搜战区期数')

        def pick_battlepass(_):
            cur = draft['battlepass']
            opts = [
                ('default', ('✓  ' if cur == 'default' else '') + '恢复默认自动排期', '默认 自动'),
                ('off', ('✓  ' if cur == 'off' else '') + '结束 / 关闭前线协议', '关闭 结束'),
            ]
            for bp in reversed(cat['battlepasses_list']):
                opts.append((bp['id'],
                             ('✓  ' if cur == bp['id'] else '') + '开启 ' + bp['name'],
                             str(bp['id']) + ' ' + bp['name'] + ' ' + bp['skin']))
            def on_select(v):
                draft['battlepass'] = v
                refresh()
            picker(ctx, '前线协议赛季（41 期）', opts, on_select, '搜期号或人形皮肤名')

        def pick_returnback(_):
            cur = draft['returnback']
            def set_rb(v):
                draft['returnback'] = v
                refresh()
            choose_mode(ctx, '回归活动', [
                ('on', '开启回归活动（点亮入口与任务）', cur == 'on'),
                ('off', '结束并隐藏回归活动', cur == 'off'),
                ('default', '跟随存档默认状态', cur == 'default'),
            ], set_rb)

        def pick_bingo(_):
            cur = draft['bingo']
            def set_bg(v):
                draft['bingo'] = v
                refresh()
            choose_mode(ctx, '密钥破译 · 宾果（仅控制入口显示）', [
                ('on', '开启入口（时间窗设为当前有效）', cur == 'on'),
                ('off', '结束并关闭入口', cur == 'off'),
                ('default', '恢复默认状态', cur == 'default'),
            ], set_bg)

        def pick_buff(_):
            rows = []
            for b in cat['buffs_list']:
                k = b['key']
                cur = draft['buffs'].get(k)
                tag = '[%s]' % tri_cn[cur] if cur else '(默认)'
                rows.append((0 if cur else 1, k, '%s  %s' % (tag, b['name']),
                             b['name'] + ' ' + b['code'] + ' ' + tag))
            rows.sort(key=lambda x: x[0])
            opts = [(k, txt, srch) for _, k, txt, srch in rows]

            def on_select(key):
                item = cat['buffs'][key]
                cur = draft['buffs'].get(key, 'default')
                def set_mode(m):
                    if m == 'default':
                        draft['buffs'].pop(key, None)
                    else:
                        if m == 'on' and key == 'exp_15':
                            draft['buffs'].pop('exp_20', None)
                        elif m == 'on' and key == 'exp_20':
                            draft['buffs'].pop('exp_15', None)
                        draft['buffs'][key] = m
                    refresh()
                choose_mode(ctx, item['name'], [
                    ('on', '开启此增益（重登即生效）', cur == 'on'),
                    ('off', '强制结束此增益', cur == 'off'),
                    ('default', '恢复默认状态', cur == 'default'),
                ], set_mode)

            picker(ctx, '增益与 UP 活动（%d 项）' % len(cat['buffs_list']),
                   opts, on_select, '搜 经验、制造、心愿、模拟、铁血')

        def pick_shop(_):
            eff_set = set(ec.active_shop_currencies(draft))
            rows = []
            for s in cat['shops_list']:
                cur = s['cur']
                k = str(cur)
                manual = draft.get('shops', {}).get(k)
                if manual == 'on':
                    tag, rank = '[手动开启]', 0
                elif manual == 'off':
                    tag, rank = '[手动关闭]', 0
                elif cur in eff_set:
                    tag, rank = '[联动开启]', 0
                else:
                    tag, rank = '(未开)', 1
                title = '%s  %s · %d件' % (tag, s['name'], s['count'])
                if s.get('sample'):
                    title += ' (%s)' % s['sample']
                rows.append((rank, k, title, s['search'] + ' ' + tag))
            rows.sort(key=lambda x: x[0])
            opts = [(k, txt, srch) for _, k, txt, srch in rows]

            def on_select(key):
                sh = cat['shops'][int(key)]
                cur_m = draft.get('shops', {}).get(key, 'default')
                grant_qty = ec.default_grant_amount(int(key))
                def set_m(m):
                    if m == '__grant__':
                        try:
                            gres = ec.grant_shop_currency(int(key), grant_qty)
                            Toast.makeText(ctx, '已发放 %s +%d（当前 %d，重登或切页刷新）' % (
                                gres['name'], gres['added'], gres['balance']), 0).show()
                        except Exception as exc:
                            error()
                            Toast.makeText(ctx, '发放失败：' + str(exc), 0).show()
                        return
                    draft.setdefault('shops', {})
                    if m == 'default':
                        draft['shops'].pop(key, None)
                    else:
                        draft['shops'][key] = m
                    refresh()
                choose_mode(ctx, '活动商店 · %s（%d 件）' % (sh['name'], sh['count']), [
                    ('on', '开启此商店（在商城「活动」页上架）', cur_m == 'on'),
                    ('off', '关闭此商店（下架）', cur_m == 'off'),
                    ('default', '恢复默认（跟随活动战役联动）', cur_m == 'default'),
                    ('__grant__', '补发本商店货币 +%d（当前 %s）' % (grant_qty, sh['name']), False),
                ], set_m)

            picker(ctx, '活动商店（%d 组 · 搜活动/代币/人形）' % len(cat['shops_list']),
                   opts, on_select, '搜 蝴蝶星云、柯恩币、黑卡蒂、真核面具、瓦尔哈拉')

        camp_btn = action(panel, '活动战役', pick_campaign)
        auto_shop_cb = CheckBox(ctx)
        auto_shop_cb.setText('开启活动战役时自动联动开对应活动商店')
        auto_shop_cb.setTextSize(13.5)
        auto_shop_cb.setChecked(bool(draft.get('auto_shop', True)))
        add(panel, auto_shop_cb, -2, 2)
        shop_btn = action(panel, '活动商店', pick_shop)
        prize_btn = action(panel, '积分档位', pick_prize)
        carn_btn = action(panel, '嘉年华', pick_carnival)
        th_btn = action(panel, '战区', pick_theater)
        bp_btn = action(panel, '前线协议', pick_battlepass)
        rb_btn = action(panel, '回归活动', pick_returnback)
        bg_btn = action(panel, '密钥破译', pick_bingo)
        buff_btn = action(panel, '增益与 UP', pick_buff)

        def toggle_auto_shop(v):
            draft['auto_shop'] = bool(v.isChecked())
            refresh()

        auto_shop_cb.setOnClickListener(Click(toggle_auto_shop))

        def refresh():
            summary.setText(describe_draft())
            camp_btn.setText('活动战役（%d 组 · 已调 %d）  ▸' % (len(cat['campaigns_list']), len(draft['campaigns'])))
            eff_shops = ec.active_shop_currencies(draft)
            shop_btn.setText('活动商店（%d 组 · 当前上架 %d）  ▸' % (len(cat['shops_list']), len(eff_shops)))
            prize_btn.setText('积分档位（%d 项 · 已调 %d）  ▸' % (len(cat['prizes_list']), len(draft['prizes'])))
            c = draft['carnival']
            carn_btn.setText('嘉年华：' + (cat['carnivals'][c]['name'] + ' [开启]' if c > 0 else ('已结束' if c == -1 else '默认')) + '  ▸')
            th = draft['theater']
            th_btn.setText('战区：' + (cat['theaters'][th]['name'] + ' [开启]' if th > 0 else ('已结束' if th == -1 else '默认')) + '  ▸')
            bp = draft['battlepass']
            bp_btn.setText('前线协议：' + (('第 %d 期 [开启]' % bp) if isinstance(bp, int) else ('已结束' if bp == 'off' else '默认自动')) + '  ▸')
            rb_btn.setText('回归活动：' + tri_cn[draft['returnback']] + '  ▸')
            bg_btn.setText('密钥破译：' + tri_cn[draft['bingo']] + '  ▸')
            buff_btn.setText('增益与 UP（%d 项 · 已调 %d）  ▸' % (len(cat['buffs_list']), len(draft['buffs'])))

        refresh()
        caption(panel, '说明：不会修改原存档 l1.json。配置与静态表一并提交，保存成功后请重登游戏。')
        dlg = AlertDialog.Builder(ctx).setTitle('活动开启 / 结束控制').setView(scroll).create()

        def run_apply(is_reset=False):
            if busy[0]:
                return
            busy[0] = True
            save_btn.setText('正在应用并打包静态表…' if not is_reset else '正在恢复默认…')
            reset_btn.setEnabled(False)
            save_btn.setEnabled(False)

            def worker():
                err_msg = None
                res = None
                try:
                    if is_reset:
                        res = ec.reset_all(rebuild=True)
                    else:
                        res = ec.save_state(draft, rebuild=True)
                except Exception as exc:
                    error()
                    err_msg = str(exc)

                def finish():
                    busy[0] = False
                    save_btn.setEnabled(True)
                    reset_btn.setEnabled(True)
                    save_btn.setText('保存并生效')
                    if err_msg:
                        Toast.makeText(ctx, '保存失败：' + err_msg, 1).show()
                        return
                    update_row(btn)
                    dlg.dismiss()
                    if is_reset:
                        Toast.makeText(ctx, '已全部恢复默认，请重登游戏', 0).show()
                    elif res and res.get('stc_rebuilt'):
                        Toast.makeText(ctx, '已生效（静态表已更新），请重登游戏', 0).show()
                    else:
                        Toast.makeText(ctx, '已生效，重登游戏即可', 0).show()

                main.post(Run(finish))

            try:
                _start_account_worker(worker, name='gf-native-events')
            except Exception as exc:
                busy[0] = False
                save_btn.setEnabled(True)
                reset_btn.setEnabled(True)
                save_btn.setText('保存并生效')
                Toast.makeText(ctx, '保存失败：' + str(exc), 1).show()

        save_btn = action(panel, '保存并生效', lambda _: run_apply(False), True)
        reset_btn = action(panel, '一键恢复全部默认', lambda _: run_apply(True), False)
        dlg.getWindow().setSoftInputMode(18)
        dlg.show()

    # ---- Login Background Selector dialog -----------------------------------

    def open_login_bg_dialog(btn):
        ctx = btn.getContext()
        items = lbg.catalog()
        cur_id = lbg.selected_id()

        def pick(bid):
            try:
                with _account_write():
                    chosen = lbg.set_selected(bid)
                update_row(btn)
                Toast.makeText(ctx, '已切换登录背景：%s（完全退出重开游戏生效）' % chosen['name'], 0).show()
            except Exception as ex:
                Toast.makeText(ctx, '切换失败：%s' % ex, 1).show()

        opts = []
        for it in items:
            mark = '✓  ' if it['id'] == cur_id else ''
            opts.append((it['id'], mark + it['name'], it['id'] + ' ' + it['file']))
        picker(ctx, '登录背景自选（共 %d 张官方图）' % len(items), opts, pick, '搜索年份、活动或主题名')

    # ---- Attach buttons to MainActivity -------------------------------------

    def drawable_id(ctx, name):
        return ctx.getResources().getIdentifier(name, 'drawable', app.getPackageName())

    def build_row(ctx, tag, icon_name, click_fn):
        """快捷设置页的一行 MD3 设置项：圆底图标 + 标题/副标题 + 右侧 chevron。"""
        pal = palette(ctx)
        row = LinearLayout(ctx)
        row.setOrientation(0)
        row.setGravity(16)  # Gravity.CENTER_VERTICAL
        row.setMinimumHeight(px(64))
        row.setPadding(px(16), px(12), px(12), px(12))
        row.setTag(tag)
        row.setClickable(True)
        row.setFocusable(True)
        bg = GradientDrawable()
        bg.setColor(pal['card'])
        bg.setCornerRadius(px(12))
        try:
            row.setBackground(RippleDrawable(ColorStateList.valueOf(pal['ripple']), bg, None))
        except Exception:
            row.setBackground(bg)

        box = FrameLayout(ctx)
        circle = GradientDrawable()
        circle.setShape(1)  # GradientDrawable.OVAL
        circle.setColor(pal['icon_bg'])
        box.setBackground(circle)
        icon = ImageView(ctx)
        icon.setImageResource(drawable_id(ctx, icon_name))
        try:
            icon.setImageTintList(ColorStateList.valueOf(pal['on_icon_bg']))
        except Exception:
            icon.setColorFilter(pal['on_icon_bg'])
        box.addView(icon, FrameLayout.LayoutParams(px(22), px(22), 17))
        row.addView(box, LinearLayout.LayoutParams(px(40), px(40)))

        col = LinearLayout(ctx)
        col.setOrientation(1)
        title = TextView(ctx)
        title.setTextSize(16.0)
        title.setTypeface(Typeface.create('sans-serif-medium', 0))
        title.setTextColor(pal['on_surface'])
        title.setTag(tag + '.title')
        col.addView(title, LinearLayout.LayoutParams(-1, -2))
        sub = TextView(ctx)
        sub.setTextSize(13.0)
        sub.setTextColor(pal['on_surface_variant'])
        sub.setTag(tag + '.sub')
        sub.setSingleLine(True)
        try:
            sub.setEllipsize(jclass('android.text.TextUtils$TruncateAt').END)
        except Exception:
            pass
        sp = LinearLayout.LayoutParams(-1, -2)
        sp.topMargin = px(2)
        col.addView(sub, sp)
        colLp = LinearLayout.LayoutParams(0, -2, 1.0)
        colLp.setMargins(px(14), 0, px(8), 0)
        row.addView(col, colLp)

        chev = ImageView(ctx)
        chev.setImageResource(drawable_id(ctx, 'ic_chevron_right_filled'))
        try:
            chev.setImageTintList(ColorStateList.valueOf(pal['on_surface_variant']))
        except Exception:
            chev.setColorFilter(pal['on_surface_variant'])
        row.addView(chev, LinearLayout.LayoutParams(px(20), px(20)))

        row.setOnClickListener(Click(click_fn))
        row_views[tag] = (row, title, sub)
        update_row(row)
        return row

    def set_page_error(act, reason):
        try:
            content = act.findViewById(16908290)
            if content is None:
                return
            placeholder = content.findViewWithTag('gf-local-placeholder')
            if placeholder is None:
                placeholder = deep_by_tag(content, 'gf-local-placeholder')
            if placeholder is not None:
                placeholder.setText('快捷设置加载失败：' + reason)
                placeholder.setVisibility(0)
        except Exception:
            error()

    def show_row_error(panel, ctx, tag, label, reason):
        try:
            err_tag = tag + '.error'
            text = '%s加载失败：%s' % (label, reason)
            old = panel.findViewWithTag(err_tag)
            if old is None:
                old = child_by_tag(panel, err_tag)
            if old is not None:
                old.setText(text)
                return
            view = TextView(ctx)
            view.setTag(err_tag)
            view.setText(text)
            view.setTextSize(13.0)
            view.setTextColor(palette(ctx)['on_surface_variant'])
            lp = LinearLayout.LayoutParams(-1, -2)
            lp.setMargins(px(4), px(2), px(4), px(8))
            panel.addView(view, lp)
        except Exception:
            error()

    def clear_row_error(panel, tag):
        try:
            err_tag = tag + '.error'
            old = panel.findViewWithTag(err_tag)
            if old is None:
                old = child_by_tag(panel, err_tag)
            if old is not None:
                panel.removeView(old)
        except Exception:
            error()

    def show_legacy_error(act, content, reason):
        try:
            text = '快捷设置加载失败：' + reason
            old = content.findViewWithTag('gf-local-error')
            if old is not None:
                old.setText(text)
                old.setVisibility(0)
                return
            view = TextView(act)
            view.setTag('gf-local-error')
            view.setText(text)
            view.setTextSize(13.0)
            view.setTextColor(palette(act)['on_surface_variant'])
            lp = FrameLayout.LayoutParams(-1, -2, 48)
            lp.leftMargin = px(12)
            lp.rightMargin = px(12)
            content.addView(view, lp)
        except Exception:
            error()

    def attach(act):
        """把快捷设置三行挂到 MainActivity；全部成功才隐藏 placeholder。

        返回空字符串表示全部成功；失败时返回原因并在页面显示可见错误。
        """
        if act is None or not _is_main_activity(act):
            return ''
        try:
            content = act.findViewById(16908290)
            if content is None:
                return '找不到页面内容容器'

            # 新主界面「快捷设置」页留了容器（tag=gf-local-panel）：生成三行 MD3 设置项
            panel = content.findViewWithTag('gf-local-panel')
            if panel is None:
                panel = deep_by_tag(content, 'gf-local-panel')
            if panel is not None:
                placeholder = content.findViewWithTag('gf-local-placeholder')
                if placeholder is None:
                    placeholder = deep_by_tag(panel, 'gf-local-placeholder')
                specs = (
                    (tag_proc, 'ic_storefront_filled', open_procurement_dialog, '采购设置'),
                    (tag_evt, 'ic_event_filled', open_event_dialog, '活动控制'),
                    (tag_bg, 'ic_wallpaper_filled', open_login_bg_dialog, '登录背景'),
                )
                failed = []
                for tag, icon_name, click_fn, label in specs:
                    try:
                        existing = child_by_tag(panel, tag)
                        if existing is None:
                            try:
                                existing = content.findViewWithTag(tag)
                            except Exception:
                                existing = None
                        if existing is not None:
                            existing.setOnClickListener(Click(click_fn))
                            update_row(existing)
                        else:
                            row = build_row(act, tag, icon_name, click_fn)
                            lp = LinearLayout.LayoutParams(-1, -2)
                            lp.setMargins(0, px(4), 0, px(8))
                            panel.addView(row, lp)
                        clear_row_error(panel, tag)
                    except Exception as exc:
                        error()
                        reason = _short_error(exc)
                        failed.append((label, reason))
                        show_row_error(panel, act, tag, label, reason)
                if failed:
                    reason = '%s：%s' % (failed[0][0], failed[0][1])
                    if len(failed) > 1:
                        reason += '；另有 %d 项加载失败' % (len(failed) - 1)
                    if placeholder is not None:
                        placeholder.setText('快捷设置加载失败：' + reason)
                        placeholder.setVisibility(0)
                    return reason
                if placeholder is not None:
                    placeholder.setVisibility(8)
                return ''

            # 旧版主界面（没有快捷槽）保持原有右上/右下位置，仅统一成 MD3 配色。
            failures = []
            legacy_specs = (
                (tag_proc, proc_label, open_procurement_dialog, '采购设置',
                 43, 53, 16, None),
                (tag_evt, evt_label, open_event_dialog, '活动控制',
                 45, 85, None, 28),
                (tag_bg, bg_label, open_login_bg_dialog, '登录背景',
                 43, 85, None, 82),
            )
            for tag, label_fn, click_fn, label, height, gravity, top_margin, bottom_margin in legacy_specs:
                try:
                    label_text = label_fn()
                    existing = content.findViewWithTag(tag)
                    if existing is not None:
                        existing.setText(label_text)
                        existing.setOnClickListener(Click(click_fn))
                        continue
                    v = TextView(act)
                    v.setTag(tag)
                    v.setText(label_text)
                    style(v, False)
                    v.setOnClickListener(Click(click_fn))
                    v.setElevation(float(px(3)))
                    lp = FrameLayout.LayoutParams(px(135), px(height), gravity)
                    lp.rightMargin = px(16)
                    if top_margin is not None:
                        lp.topMargin = px(top_margin)
                    if bottom_margin is not None:
                        lp.bottomMargin = px(bottom_margin)
                    content.addView(v, lp)
                except Exception as exc:
                    error()
                    reason = _short_error(exc)
                    failures.append((label, reason))
            if failures:
                reason = '%s：%s' % (failures[0][0], failures[0][1])
                if len(failures) > 1:
                    reason += '；另有 %d 项加载失败' % (len(failures) - 1)
                show_legacy_error(act, content, reason)
                return reason
            old_error = content.findViewWithTag('gf-local-error')
            if old_error is not None:
                try:
                    content.removeView(old_error)
                except Exception:
                    error()
            return ''
        except Exception as exc:
            error()
            reason = _short_error(exc)
            set_page_error(act, reason)
            return reason

    def attach_to_windows():
        """兼容 window 已存在但生命周期回调没再触发的场景（API 29+ 隐藏接口）。"""
        try:
            from android.view.inspector import WindowInspector
            roots = WindowInspector.getGlobalWindowViews()
            if roots is None:
                return
            for root in roots.toArray():
                content = root.findViewById(16908290)
                if content is None:
                    continue
                ctx = content.getChildAt(0).getContext() if content.getChildCount() else content.getContext()
                for _ in range(8):
                    if _is_main_activity(ctx):
                        attach(ctx)
                        break
                    if not hasattr(ctx, 'getBaseContext'):
                        break
                    ctx = ctx.getBaseContext()
        except Exception:
            error()

    class Resume(dynamic_proxy(jclass('android.app.Application$ActivityLifecycleCallbacks'))):
        def onActivityResumed(self, act):
            try:
                attach(act)
            except Exception:
                error()

        def onActivityCreated(self, a, b): pass
        def onActivityStarted(self, a): pass
        def onActivityPaused(self, a): pass
        def onActivityStopped(self, a): pass
        def onActivitySaveInstanceState(self, a, b): pass
        def onActivityDestroyed(self, a): pass

    def is_main_thread():
        try:
            looper = Looper.myLooper()
            return looper is not None and bool(looper.equals(Looper.getMainLooper()))
        except Exception:
            return False

    ui_state = {
        'app': app,
        'main': main,
        'lifecycle_registered': False,
        'last_activity_ref': None,
    }

    def post(task):
        try:
            main.post(Run(task))
        except Exception:
            error()

    def remember_activity(act):
        try:
            from java.lang.ref import WeakReference
            ui_state['last_activity_ref'] = WeakReference(act)
        except Exception:
            error()

    def register_lifecycle():
        """只注册一次 ActivityLifecycleCallbacks（主线程执行）。"""
        if ui_state['lifecycle_registered']:
            return
        try:
            app.registerActivityLifecycleCallbacks(Resume())
            ui_state['lifecycle_registered'] = True
        except Exception:
            error()

    def refresh_existing():
        ref = ui_state.get('last_activity_ref')
        if ref is not None:
            try:
                act = ref.get()
                if act is not None and not act.isFinishing():
                    attach(act)
                    return
            except Exception:
                error()
        attach_to_windows()

    def install_on_main():
        register_lifecycle()
        refresh_existing()

    ui_state.update({
        'attach': attach,
        'set_page_error': set_page_error,
        'post': post,
        'is_main_thread': is_main_thread,
        'remember_activity': remember_activity,
        'register_lifecycle': register_lifecycle,
        'refresh_existing': refresh_existing,
        'install_on_main': install_on_main,
    })
    return ui_state


def prepare_android_ui(gf_dir):
    """Java 后台线程调用：准备 cwd/sys.path 并预热设置模块，不触碰 UI。"""
    _prepare_environment(gf_dir)
    for name in ('handlers_impl.social', 'procurement_themes', 'event_control', 'login_bg'):
        try:
            _module(name)
        except Exception:
            error()
    return True


def ensure_android_ui(gf_dir, activity):
    """Java 主线程入口：不依赖服务端进程，直接把三行挂到传入的 MainActivity。

    返回空字符串表示三行全部加载成功；否则返回失败原因（页面已显示可见错误）。
    重复调用幂等；attempt 失败后由调用方决定是否重试。
    """
    _prepare_environment(gf_dir)
    if not _is_main_activity(activity):
        raise ValueError('快捷设置目标不是 MainActivity 页面')
    ui = _ui()
    outcome = {'status': ''}

    def task():
        ui['remember_activity'](activity)
        ui['register_lifecycle']()
        try:
            outcome['status'] = ui['attach'](activity)
        except Exception as exc:
            error()
            reason = _short_error(exc)
            ui['set_page_error'](activity, reason)
            outcome['status'] = reason

    if ui['is_main_thread']():
        task()
        return outcome['status']
    ui['post'](task)
    return ''


def install(account_write, start_account_worker, drain_busy):
    """gfserver.py 开始监听后调用：升级真实账号写准入并刷新已挂载的快捷设置。

    签名与调用方式保持不变（本地 UI-only 后端默认已装，可先于服务端使用）。
    """
    _set_backend(account_write, start_account_worker, drain_busy)
    ui = _ui()
    task = ui['install_on_main']
    if ui['is_main_thread']():
        task()
    else:
        ui['post'](task)
