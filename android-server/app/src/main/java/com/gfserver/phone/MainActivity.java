package com.gfserver.phone;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.method.ScrollingMovementMethod;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;

import java.io.File;

/** 主界面（Material Design 3）：底部 3 项导航 —— 首页 / 快捷设置 / 管理台。 */
public class MainActivity extends Activity {

    /** 通知权限申请用的 requestCode（数值沿用 1，与旧行为一致）。 */
    private static final int REQ_NOTIFICATIONS = 1;

    /** 配置变更（如切换深浅色）重建 Activity 时保留当前底部导航页。 */
    private static final String STATE_TAB = "gf_tab";

    /**
     * 本进程内是否已经自动弹过「忽略电池优化」请求。用户点了拒绝也不再每次回界面都弹，
     * 所以放在进程级静态字段，而不是每个 Activity 实例一个。
     */
    private static boolean batteryOptRequested;

    private TextView status;
    private TextView statusDetail;
    private View statusDot;
    private TextView logView;
    private TextView appBarTitle;
    private TextView appBarSubtitle;
    private View homePage;
    private View quickPage;
    private NavItem[] bottomTabs;
    private int activeTab = 0;
    /** 快捷设置本地 bootstrap 单飞标志：失败时复位以允许下次进入重试（仅主线程读写）。 */
    private boolean quickBootstrapping;
    /** 快捷设置三行入口已由 local_ui 确认加载成功（仅主线程读写）。 */
    private boolean quickReady;
    private final Handler ui = new Handler(Looper.getMainLooper());

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            String s = AppLog.dump();
            if (!s.contentEquals(logView.getText())) {
                logView.setText(s);
                scrollDown();
            }
            boolean running = ServerService.isRunning();
            boolean ready = ServerService.isReady();
            if (running && ready) {
                status.setText("运行中");
                statusDetail.setText("已就绪 · 监听 8080 / 8443");
            } else if (running) {
                status.setText("启动中…");
                statusDetail.setText("正在等待服务端就绪");
            } else {
                status.setText("未运行");
                statusDetail.setText("点击下方「启动」开启本地服务");
            }
            int color = running ? Ui.SUCCESS : Ui.ERROR;
            if (statusDot != null) {
                statusDot.setBackground(Ui.dot(MainActivity.this, color));
            }
            ui.postDelayed(this, 1000);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Ui.init(this);
        requestWindowFeature(android.view.Window.FEATURE_NO_TITLE);

        final int pad = Ui.dp(this, 16);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Ui.BG);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int statusTop;
            if (Build.VERSION.SDK_INT >= 30) {
                statusTop = insets.getInsets(WindowInsets.Type.statusBars()).top;
            } else {
                statusTop = insets.getSystemWindowInsetTop();
            }
            v.setPadding(0, statusTop, 0, 0);
            return insets;
        });

        // ---- Top App Bar：标题随底部导航切换，右侧项目主页 ----
        LinearLayout appBar = new LinearLayout(this);
        appBar.setOrientation(LinearLayout.HORIZONTAL);
        appBar.setGravity(Gravity.CENTER_VERTICAL);
        appBar.setPadding(pad, Ui.dp(this, 8), Ui.dp(this, 8), Ui.dp(this, 8));
        appBar.setMinimumHeight(Ui.dp(this, 64));

        LinearLayout titleCol = new LinearLayout(this);
        titleCol.setOrientation(LinearLayout.VERTICAL);
        appBarTitle = Ui.titleLarge(this, "GF服务端");
        titleCol.addView(appBarTitle);
        appBarSubtitle = Ui.bodySmall(this, "本地服务 · 127.0.0.1:8080 / 8443");
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = Ui.dp(this, 2);
        titleCol.addView(appBarSubtitle, subLp);
        appBar.addView(titleCol, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        Button projectBtn = Ui.button(this, "项目主页", Ui.BTN_TEXT,
                R.drawable.ic_open_in_new_filled, v -> openProjectHome());
        appBar.addView(projectBtn, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(appBar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        // ---- 页面容器：首页 / 快捷设置（两者切换显示） ----
        FrameLayout content = new FrameLayout(this);
        homePage = buildHomePage();
        quickPage = buildQuickPage();
        quickPage.setVisibility(View.GONE);
        content.addView(homePage, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        content.addView(quickPage, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        root.addView(content, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        // ---- 底部 3 项导航：首页 / 快捷设置 / 管理台 ----
        LinearLayout bottomNav = new LinearLayout(this);
        bottomNav.setOrientation(LinearLayout.HORIZONTAL);
        bottomNav.setBackgroundColor(Ui.SURFACE_CONTAINER);
        bottomNav.setPadding(0, Ui.dp(this, 8), 0, Ui.dp(this, 8));

        String[] labels = {"首页", "快捷设置", "管理台"};
        int[] outlinedIcons = {
                R.drawable.ic_home_outlined, R.drawable.ic_tune_outlined,
                R.drawable.ic_dashboard_outlined};
        int[] filledIcons = {
                R.drawable.ic_home_filled, R.drawable.ic_tune_filled,
                R.drawable.ic_dashboard_filled};
        bottomTabs = new NavItem[labels.length];
        for (int i = 0; i < labels.length; i++) {
            final int index = i;
            NavItem item = new NavItem();
            item.index = i;
            item.outlinedIcon = outlinedIcons[i];
            item.filledIcon = filledIcons[i];

            LinearLayout itemRoot = new LinearLayout(this);
            itemRoot.setOrientation(LinearLayout.VERTICAL);
            itemRoot.setGravity(Gravity.CENTER);
            itemRoot.setClickable(true);
            itemRoot.setFocusable(true);
            itemRoot.setBackground(Ui.rippleInk(this, Ui.R_M));
            itemRoot.setPadding(Ui.dp(this, 4), Ui.dp(this, 6),
                    Ui.dp(this, 4), Ui.dp(this, 6));
            itemRoot.setContentDescription(labels[i]);
            itemRoot.setOnClickListener(v -> selectTab(index));

            FrameLayout indicator = new FrameLayout(this);
            LinearLayout.LayoutParams indLp = new LinearLayout.LayoutParams(
                    Ui.dp(this, 64), Ui.dp(this, 32));
            ImageView icon = new ImageView(this);
            icon.setImageResource(outlinedIcons[i]);
            icon.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
            indicator.addView(icon, new FrameLayout.LayoutParams(
                    Ui.dp(this, 24), Ui.dp(this, 24), Gravity.CENTER));
            itemRoot.addView(indicator, indLp);

            TextView label = Ui.text(this, labels[i], 12f, Ui.ON_SURFACE_VARIANT, true);
            label.setGravity(Gravity.CENTER);
            LinearLayout.LayoutParams labelLp = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            labelLp.topMargin = Ui.dp(this, 4);
            itemRoot.addView(label, labelLp);

            item.root = itemRoot;
            item.indicator = indicator;
            item.icon = icon;
            item.label = label;
            bottomTabs[i] = item;

            bottomNav.addView(itemRoot, new LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
        root.addView(bottomNav, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        setContentView(root);
        Ui.applyWindow(this);
        Ui.theme(root);
        updateNav();
        if (savedInstanceState != null && savedInstanceState.getInt(STATE_TAB, 0) == 1) {
            selectTab(1);
        }

        if (Build.VERSION.SDK_INT >= 33) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},
                    REQ_NOTIFICATIONS);
        } else {
            // Android 12 及以下没有通知权限弹窗，直接串到下一步。
            requestIgnoreBatteryOptimizations();
        }

        // 启动时静默检查一次更新（后台线程，失败只记日志；发现新版本用 Toast 提示）。
        AutoUpdate.checkOnLaunch(this);

        // 缺少 190307 增量资源包时提醒一次（最多每 24 小时），引导去管理台补齐。
        maybeHintExtraPack();

        // 全新首次启动弹一次免费声明；显示本身不阻塞，原有权限/更新流程保持原样。
        showFirstLaunchNoticeIfNeeded();
    }

    // ==================================================================
    // 页面构建
    // ==================================================================

    /** 首页：服务状态 + 启动/停止 + 进入游戏 + 运行日志。 */
    private View buildHomePage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(Ui.dp(this, 16), Ui.dp(this, 4), Ui.dp(this, 16), Ui.dp(this, 16));

        // ---- 状态卡：色点 + 「服务状态」小标 + 大号主状态 + 说明 ----
        LinearLayout statusCard = Ui.cardHigh(this);
        statusCard.setPadding(Ui.dp(this, 20), Ui.dp(this, 16),
                Ui.dp(this, 20), Ui.dp(this, 18));

        LinearLayout statusHead = new LinearLayout(this);
        statusHead.setOrientation(LinearLayout.HORIZONTAL);
        statusHead.setGravity(Gravity.CENTER_VERTICAL);

        statusDot = new View(this);
        statusDot.setBackground(Ui.dot(this, Ui.ERROR));
        LinearLayout.LayoutParams dotLp = new LinearLayout.LayoutParams(
                Ui.dp(this, 10), Ui.dp(this, 10));
        dotLp.rightMargin = Ui.dp(this, 8);
        statusHead.addView(statusDot, dotLp);

        statusHead.addView(Ui.labelMedium(this, "服务状态", Ui.ON_SURFACE_VARIANT),
                new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT));
        statusHead.addView(new View(this), new LinearLayout.LayoutParams(0, 1, 1f));
        statusHead.addView(Ui.labelSmall(this, "127.0.0.1", Ui.ON_SURFACE_VARIANT));
        statusCard.addView(statusHead, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        status = Ui.titleLarge(this, "未运行");
        status.setTextSize(TypedValue.COMPLEX_UNIT_SP, 26);
        LinearLayout.LayoutParams statusLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        statusLp.topMargin = Ui.dp(this, 10);
        statusCard.addView(status, statusLp);

        statusDetail = Ui.bodyMedium(this, "点击下方「启动」开启本地服务");
        statusDetail.setTextColor(Ui.ON_SURFACE_VARIANT);
        LinearLayout.LayoutParams detailLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        detailLp.topMargin = Ui.dp(this, 4);
        statusCard.addView(statusDetail, detailLp);

        LinearLayout.LayoutParams statusCardLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        statusCardLp.topMargin = Ui.dp(this, 4);
        page.addView(statusCard, statusCardLp);

        // ---- 主操作：启动（Filled）/ 停止（Outlined） ----
        LinearLayout row1 = new LinearLayout(this);
        row1.setOrientation(LinearLayout.HORIZONTAL);

        Button start = Ui.filled(this, "启动", v -> startServerService());
        Button stop = Ui.outlined(this, "停止", v -> {
            Intent i = new Intent(MainActivity.this, ServerService.class);
            i.setAction(ServerService.ACTION_STOP);
            startService(i);
        });
        LinearLayout.LayoutParams half1 = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        half1.rightMargin = Ui.dp(this, 12);
        row1.addView(start, half1);
        row1.addView(stop, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        LinearLayout.LayoutParams row1Lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        row1Lp.topMargin = Ui.dp(this, 16);
        page.addView(row1, row1Lp);

        // ---- 进入游戏（Tonal，通栏） ----
        Button enterGameBtn = Ui.tonal(this, "进入游戏", v -> enterGame());
        LinearLayout.LayoutParams enterLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        enterLp.topMargin = Ui.dp(this, 12);
        page.addView(enterGameBtn, enterLp);

        // ---- 日志卡：标题 + 清空图标按钮 + 等宽日志区 ----
        LinearLayout logCard = Ui.card(this);
        logCard.setPadding(Ui.dp(this, 16), Ui.dp(this, 10),
                Ui.dp(this, 16), Ui.dp(this, 14));
        LinearLayout.LayoutParams logCardLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        logCardLp.topMargin = Ui.dp(this, 16);
        page.addView(logCard, logCardLp);

        LinearLayout logHeader = new LinearLayout(this);
        logHeader.setOrientation(LinearLayout.HORIZONTAL);
        logHeader.setGravity(Gravity.CENTER_VERTICAL);
        logHeader.addView(Ui.titleSmall(this, "运行日志"),
                new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT));
        logHeader.addView(new View(this), new LinearLayout.LayoutParams(0, 1, 1f));
        logHeader.addView(Ui.iconButton(this, R.drawable.ic_delete_filled,
                "清空日志", v -> AppLog.clear()));
        logCard.addView(logHeader, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        ScrollView scroll = new ScrollView(this);
        logView = new TextView(this);
        logView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        logView.setTextColor(Ui.ON_SURFACE_VARIANT);
        logView.setTypeface(android.graphics.Typeface.MONOSPACE);
        logView.setLineSpacing(Ui.dp(this, 3), 1f);
        logView.setMovementMethod(new ScrollingMovementMethod());
        scroll.addView(logView);
        LinearLayout.LayoutParams scrollLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        scrollLp.topMargin = Ui.dp(this, 4);
        logCard.addView(scroll, scrollLp);

        return page;
    }

    /**
     * 快捷设置页：采购设置 / 活动控制 / 登录背景三个入口。
     * 入口由 local_ui.ensure_android_ui 在本地直接挂到 tag=gf-local-panel 的容器中，
     * 不要求先启动服务端；本地后台 bootstrap 只负责按需解包与 Python 初始化。
     */
    private View buildQuickPage() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(Ui.dp(this, 16), Ui.dp(this, 4), Ui.dp(this, 16), Ui.dp(this, 16));

        TextView desc = Ui.bodyMedium(this,
                "以下设置直接作用于本地服务端的采购、活动与登录资源，保存后在对应页面生效。");
        desc.setTextColor(Ui.ON_SURFACE_VARIANT);
        page.addView(desc, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView sectionTitle = Ui.sectionTitle(this, "服务端设置");
        LinearLayout.LayoutParams sectionLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        sectionLp.topMargin = Ui.dp(this, 16);
        page.addView(sectionTitle, sectionLp);

        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setTag("gf-local-panel");
        // 打开页面即开始本地 bootstrap；不用「启动服务端后显示」的误导文案。
        TextView placeholder = Ui.bodySmall(this, "正在准备快捷设置…");
        placeholder.setTag("gf-local-placeholder");
        placeholder.setPadding(0, Ui.dp(this, 16), 0, Ui.dp(this, 16));
        panel.addView(placeholder, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        LinearLayout.LayoutParams panelLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        panelLp.topMargin = Ui.dp(this, 4);
        page.addView(panel, panelLp);

        return page;
    }

    // ==================================================================
    // 底部导航
    // ==================================================================

    private static final class NavItem {
        LinearLayout root;
        FrameLayout indicator;
        ImageView icon;
        TextView label;
        int index;
        int outlinedIcon;
        int filledIcon;
    }

    /** 切到 0=首页 / 1=快捷设置；2=管理台则直接打开管理台界面。 */
    private void selectTab(int index) {
        if (index == 2) {
            startActivity(new Intent(MainActivity.this, AdminActivity.class));
            return;
        }
        if (index == activeTab) {
            if (index == 1) {
                ensureQuickSettingsBootstrap();
            }
            return;
        }
        activeTab = index;
        homePage.setVisibility(index == 0 ? View.VISIBLE : View.GONE);
        quickPage.setVisibility(index == 1 ? View.VISIBLE : View.GONE);
        appBarTitle.setText(index == 0 ? "GF服务端" : "快捷设置");
        appBarSubtitle.setText(index == 0
                ? "本地服务 · 127.0.0.1:8080 / 8443" : "采购 · 活动 · 登录背景");
        updateNav();
        if (index == 1) {
            ensureQuickSettingsBootstrap();
        }
    }

    private void updateNav() {
        if (bottomTabs == null) {
            return;
        }
        for (NavItem item : bottomTabs) {
            boolean active = activeTab == item.index && item.index != 2;
            item.icon.setImageResource(active ? item.filledIcon : item.outlinedIcon);
            item.icon.setColorFilter(active ? Ui.ON_SECONDARY_CONTAINER : Ui.ON_SURFACE_VARIANT);
            item.label.setTextColor(active ? Ui.ON_SURFACE : Ui.ON_SURFACE_VARIANT);
            item.indicator.setBackground(active
                    ? Ui.round(this, 16, Ui.SECONDARY_CONTAINER, 0, 0) : null);
        }
    }

    // ==================================================================
    // 快捷设置页本地 bootstrap（不依赖 ServerService 运行状态）
    // ==================================================================

    /**
     * 确保快捷设置页三行入口已由 local_ui 挂载：不启动 ServerService，也不改变
     * 首页「启动 / 停止」的服务流程。后台线程按需完成资源解包（Payload.ensure /
     * Payload.ensureCode，二者幂等）、Python 初始化与 local_ui 导入，再回主线程
     * 直接调用 local_ui.ensure_android_ui 生成三行。
     *
     * 首次未解包时占位文案显示「正在准备快捷设置…」；任何失败都把占位文案改成
     * 可见的「快捷设置加载失败：…」并记录 AppLog，同时复位单飞标志允许下次进入
     * 重试，绝不把异常抛到主线程导致 App 崩溃。
     */
    private void ensureQuickSettingsBootstrap() {
        if (quickReady || quickBootstrapping) {
            return;
        }
        quickBootstrapping = true;
        setQuickPlaceholder("正在准备快捷设置…", true);
        final Context appCtx = getApplicationContext();
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    final File dir = ServerService.baseDir(appCtx);
                    Payload.ensure(appCtx, dir);
                    Payload.ensureCode(appCtx, dir);
                    PyRuntime.ensurePythonStarted(appCtx);
                    Python py = Python.getInstance();
                    final String dirPath = dir.getAbsolutePath();
                    PyObject sysPath = py.getModule("sys").get("path");
                    if (sysPath.callAttr("count", dirPath).toInt() == 0) {
                        sysPath.callAttr("insert", 0, dirPath);
                    }
                    final PyObject localUi = py.getModule("local_ui");
                    try {
                        localUi.callAttr("prepare_android_ui", dirPath);
                    } catch (Throwable warm) {
                        AppLog.e("快捷设置预热失败：" + warm);
                    }
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            if (isFinishing() || isDestroyed()) {
                                quickBootstrapping = false;
                                return;
                            }
                            try {
                                String status = localUi
                                        .callAttr("ensure_android_ui", dirPath, MainActivity.this)
                                        .toJava(String.class);
                                quickBootstrapping = false;
                                if (status == null) {
                                    showQuickSettingsFailure(new IllegalStateException("Python 未返回加载状态"));
                                } else if (status.isEmpty()) {
                                    quickReady = true;
                                } else {
                                    AppLog.e("快捷设置加载失败：" + status);
                                    setQuickPlaceholder("快捷设置加载失败：" + status, true);
                                }
                            } catch (Throwable t) {
                                quickBootstrapping = false;
                                showQuickSettingsFailure(t);
                            }
                        }
                    });
                } catch (Throwable t) {
                    final Throwable cause = t;
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            quickBootstrapping = false;
                            showQuickSettingsFailure(cause);
                        }
                    });
                }
            }
        }, "gf-quick-settings").start();
    }

    /** 在主线程把快捷设置页占位文案恢复/显示为可见状态。 */
    private void setQuickPlaceholder(String text, boolean visible) {
        if (quickPage == null) {
            return;
        }
        View placeholder = quickPage.findViewWithTag("gf-local-placeholder");
        if (placeholder instanceof TextView) {
            ((TextView) placeholder).setText(text);
            placeholder.setVisibility(visible ? View.VISIBLE : View.GONE);
        }
    }

    /** 快捷设置 bootstrap 失败：写 AppLog，并把可见错误文案放进快捷设置页。 */
    private void showQuickSettingsFailure(Throwable t) {
        String message = t.getMessage();
        if (message == null || message.trim().isEmpty()) {
            message = t.getClass().getSimpleName();
        }
        if (message.length() > 160) {
            message = message.substring(0, 157) + "...";
        }
        AppLog.e("快捷设置加载失败：" + message);
        if (!isFinishing() && !isDestroyed()) {
            setQuickPlaceholder("快捷设置加载失败：" + message, true);
        }
    }

    // ==================================================================
    // 其它逻辑（与旧版保持一致）
    // ==================================================================

    /**
     * 首次启动一次性免费声明：仅当 gf_res 中 first_launch_notice_shown 不存在或为 false
     * 时弹出；显示时立即写入 true，用户点「我知道了」、返回或取消后都不再重复。
     * 异常只记日志，不影响后续服务启动。
     */
    private void showFirstLaunchNoticeIfNeeded() {
        try {
            SharedPreferences prefs = getSharedPreferences("gf_res", MODE_PRIVATE);
            if (prefs.getBoolean("first_launch_notice_shown", false)) {
                return;
            }
            new AlertDialog.Builder(this)
                    .setTitle("免费声明")
                    .setMessage("本软件完全免费，如果你是付费购买获取的，说明你被骗了！")
                    .setPositiveButton("我知道了", null)
                    .show();
            prefs.edit().putBoolean("first_launch_notice_shown", true).apply();
        } catch (RuntimeException e) {
            AppLog.e("显示首次启动免费声明失败：" + e);
        }
    }

    /** 用系统浏览器打开项目公共发布库主页；没有可用浏览器时只提示，不让 App 崩溃。 */
    private void openProjectHome() {
        try {
            Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/molt213/GF-server"));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
        } catch (ActivityNotFoundException e) {
            AppLog.e("打开项目主页失败：" + e);
            Toast.makeText(this, "没有可用的浏览器，无法打开项目主页",
                    Toast.LENGTH_LONG).show();
        } catch (RuntimeException e) {
            AppLog.e("打开项目主页失败：" + e);
            Toast.makeText(this, "没有可用的浏览器，无法打开项目主页",
                    Toast.LENGTH_LONG).show();
        }
    }

    /**
     * 增量资源包是外置下载内容（不进安装包），覆盖升级到的老设备不会自己发现它缺了。
     * 这里只在主线程用 File 数文件名（几百个，很快），不开线程、不调 Python；
     * 同一提示 24 小时内只弹一次，时间戳存 gf_res 的 extra_hint_ts。
     */
    private void maybeHintExtraPack() {
        try {
            final String hint = AdminActivity.extraPackHint(ServerService.baseDir(this));
            if (hint == null) {
                return;
            }
            SharedPreferences prefs = getSharedPreferences("gf_res", MODE_PRIVATE);
            long last = prefs.getLong("extra_hint_ts", 0L);
            long now = System.currentTimeMillis();
            if (last > 0 && now - last < 24L * 3600L * 1000L) {
                return;
            }
            prefs.edit().putLong("extra_hint_ts", now).apply();
            Toast.makeText(this,
                    "缺少 190307 增量资源包（约 0.4 GB）\n"
                            + "到「管理台 → 资源」点「从 GitHub 拉资源」补齐",
                    Toast.LENGTH_LONG).show();
        } catch (RuntimeException e) {
            AppLog.e("检查增量资源包提示失败：" + e);
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions,
                                           int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_NOTIFICATIONS) {
            requestIgnoreBatteryOptimizations();
        }
    }

    private void requestIgnoreBatteryOptimizations() {
        if (batteryOptRequested) {
            return;
        }
        try {
            PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
            if (pm != null && pm.isIgnoringBatteryOptimizations(getPackageName())) {
                return;
            }
        } catch (RuntimeException e) {
            AppLog.e("查询电池优化豁免状态失败：" + e);
        }
        batteryOptRequested = true;
        try {
            Intent i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    Uri.parse("package:" + getPackageName()));
            startActivity(i);
        } catch (ActivityNotFoundException e) {
            AppLog.i("这台系统没有电池优化豁免界面：" + e);
        } catch (RuntimeException e) {
            AppLog.e("申请电池优化豁免失败：" + e);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        ui.post(ticker);
        updateNav();
        if (activeTab == 1) {
            ensureQuickSettingsBootstrap();
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        ui.removeCallbacks(ticker);
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putInt(STATE_TAB, activeTab);
    }

    private void startServerService() {
        Intent i = new Intent(this, ServerService.class);
        i.setAction(ServerService.ACTION_START);
        if (Build.VERSION.SDK_INT >= 26) {
            startForegroundService(i);
        } else {
            startService(i);
        }
    }

    /**
     * 「进入游戏」：主线程只做粗检，后台线程每 250ms 等待服务端就绪（最多 30s），
     * 就绪后回主线程拉起游戏客户端；绝不在主线程阻塞等待。
     */
    private void enterGame() {
        if (!ServerService.isRunning()) {
            Toast.makeText(this, "服务端未启动，请先点「启动」",
                    Toast.LENGTH_LONG).show();
            return;
        }
        new Thread(new Runnable() {
            @Override
            public void run() {
                boolean ready = false;
                long deadline = System.currentTimeMillis() + 30000L;
                while (true) {
                    if (!ServerService.isRunning()) {
                        break;
                    }
                    if (ServerService.isReady()) {
                        ready = true;
                        break;
                    }
                    long left = deadline - System.currentTimeMillis();
                    if (left <= 0) {
                        break;
                    }
                    try {
                        Thread.sleep(Math.min(250L, left));
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        break;
                    }
                }
                final boolean ok = ready;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        if (!isFinishing() && !isDestroyed()) {
                            if (ok) {
                                launchGame();
                            } else {
                                Toast.makeText(MainActivity.this,
                                        "服务端尚未就绪，请查看运行日志或稍后重试",
                                        Toast.LENGTH_LONG).show();
                            }
                        }
                    }
                });
            }
        }, "gf-enter-game").start();
    }

    /** 拉起游戏客户端（com.sunborn.girlsfrontline.cn）。 */
    private void launchGame() {
        try {
            Intent i = getPackageManager()
                    .getLaunchIntentForPackage("com.sunborn.girlsfrontline.cn");
            if (i == null) {
                Toast.makeText(this, "未检测到游戏客户端，请先安装客户端 APK",
                        Toast.LENGTH_LONG).show();
                return;
            }
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
            startActivity(i);
        } catch (Exception e) {
            AppLog.e("启动游戏失败：" + e);
            Toast.makeText(this, "启动游戏失败: " + e.getMessage(),
                    Toast.LENGTH_LONG).show();
        }
    }

    private void scrollDown() {
        if (logView.getParent() instanceof ScrollView) {
            final ScrollView sv = (ScrollView) logView.getParent();
            sv.post(new Runnable() {
                @Override
                public void run() {
                    sv.fullScroll(View.FOCUS_DOWN);
                }
            });
        }
    }
}
