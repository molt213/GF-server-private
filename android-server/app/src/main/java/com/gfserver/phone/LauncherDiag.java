package com.gfserver.phone;

import android.app.ActivityManager;
import android.app.ApplicationExitInfo;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.system.Os;
import android.system.OsConstants;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

/** Process-local breadcrumbs only. Never send arbitrary AppLog, Python or Intent text to disk. */
final class LauncherDiag {
    private static final int PART_BYTES = 64 * 1024;
    private static final AtomicBoolean HISTORY_READ = new AtomicBoolean();
    private static File file;
    private static long seq;
    private static boolean initialized;
    private static boolean warned;
    private static SharedPreferences prefs;
    private static long previousControlledExit;

    private LauncherDiag() {}

    static synchronized void init(Context c) {
        if (initialized) return;
        initialized = true;
        seq = System.currentTimeMillis();
        try {
            File root = c.getFilesDir();
            if (root == null) throw new IOException();
            File dir = new File(root, "diag");
            if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException();
            file = new File(dir, "launcher_diag.log");
            prefs = c.getSharedPreferences("launcher_diag", Context.MODE_PRIVATE);
            previousControlledExit = prefs.getLong("controlled", 0);
            long next = prefs.getLong("sequence", 0) + 1;
            if (prefs.edit().putLong("sequence", next).commit()) seq = next;
            else unavailable();
        } catch (IOException | RuntimeException e) {
            unavailable();
        }
        String version = "?";
        long pages = -1;
        try {
            version = c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionName;
        } catch (android.content.pm.PackageManager.NameNotFoundException | RuntimeException e) {
            mark("version unavailable");
        }
        try {
            pages = Os.sysconf(OsConstants._SC_PAGESIZE);
        } catch (RuntimeException | LinkageError e) {
            mark("page size unavailable");
        }
        mark("process version=" + version + " SDK=" + Build.VERSION.SDK_INT + " page=" + pages);
        try {
            final Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
            if (previous != null) {
                Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
                    try {
                        crash("uncaught", error);
                    } finally {
                        previous.uncaughtException(thread, error);
                    }
                });
            }
        } catch (SecurityException e) {
            mark("crash handler unavailable");
        }
    }

    private static void unavailable() {
        if (!warned) {
            warned = true;
            AppLog.e("启动诊断写入受限，部分记录可能缺失");
        }
    }

    // Close every append. Force the final breadcrumb before handing off a crash or exiting.
    private static synchronized void append(String text, boolean force) {
        if (file == null) return;
        try {
            byte[] bytes = (System.currentTimeMillis() + " #" + seq + " " + text + "\n")
                    .getBytes(StandardCharsets.UTF_8);
            if (bytes.length > PART_BYTES) return;
            if (file.length() + bytes.length > PART_BYTES) {
                File old = new File(file.getParentFile(), "launcher_diag.log.1");
                if ((old.exists() && !old.delete()) || !file.renameTo(old)) throw new IOException();
            }
            try (FileOutputStream out = new FileOutputStream(file, true)) {
                out.write(bytes);
                if (force) out.getFD().sync();
            }
        } catch (IOException | RuntimeException e) {
            unavailable();
        }
    }

    static void mark(String text) { append(text, false); }

    static void exiting(String reason) {
        append("process.exit " + reason, true);
        try {
            if (prefs != null && !prefs.edit().putLong("controlled", System.currentTimeMillis()).commit()) {
                mark("exit marker unavailable");
            }
        } catch (RuntimeException e) {
            mark("exit marker unavailable");
        }
    }

    private static void crash(String kind, Throwable error) {
        String frame = "";
        for (StackTraceElement f : error.getStackTrace()) {
            if (f.getClassName().startsWith("com.gfserver.phone.")) {
                frame = " at " + f.getClassName() + "." + f.getMethodName() + ":" + f.getLineNumber();
                break;
            }
        }
        append(kind + " " + error.getClass().getName() + frame, true);
    }

    // Framework text is untrusted. Keep recognized message fragments only, never identifiers,
    // paths, request data or the free-form suffix of an OEM error.
    private static String summary(String raw) {
        if (raw == null || raw.isEmpty()) return "-";
        String lower = raw.substring(0, Math.min(raw.length(), 512)).toLowerCase(Locale.ROOT);
        StringBuilder result = new StringBuilder();
        for (String known : new String[] {
                "permission denial", "permission denied", "requires permissions",
                "mallowstartforeground false", "startforegroundservice", "startforeground",
                "not allowed", "background", "foreground service type", "not a subset",
                "missing type", "mediaplayback", "datasync", "notification manager missing",
                "service missing", "notification", "channel",
                "invalid", "denied", "blocked", "timeout", "timed out", "quota",
                "low memory", "force stop", "user requested", "crash", "anr",
                "sigabrt", "sigsegv", "sigkill", "signal", "excessive", "freezer" }) {
            int at = lower.indexOf(known);
            if (at >= 0 && result.length() < 100) {
                if (result.length() > 0) result.append(' ');
                result.append(known);
                lower = lower.replace(known, "");
            }
        }
        return result.length() == 0 ? "[已省略]" : result.toString();
    }

    static void failure(String stage, RuntimeException e) {
        String text = stage + "失败 " + e.getClass().getName() + " · " + summary(e.getMessage());
        mark(text);
        AppLog.e(text);
    }

    static void activityCreated(Context c) {
        init(c);
        mark("MainActivity.onCreate");
        if (Build.VERSION.SDK_INT >= 30 && HISTORY_READ.compareAndSet(false, true)) {
            try {
                Api30.history(c);
            } catch (RuntimeException | LinkageError e) {
                mark("exit history unavailable " + e.getClass().getName());
            }
        }
    }

    // Keep the API 30 type out of all classes loaded on 26–29.
    private static final class Api30 {
        static void history(Context c) {
            ActivityManager manager = (ActivityManager) c.getSystemService(Context.ACTIVITY_SERVICE);
            if (manager == null) { mark("exit history unavailable"); return; }
            List<ApplicationExitInfo> exits = manager.getHistoricalProcessExitReasons(c.getPackageName(), 0, 5);
            if (exits == null || exits.isEmpty()) { mark("exit history empty"); return; }
            String latest = null;
            long newest = -1;
            for (int i = 0; i < Math.min(5, exits.size()); i++) {
                ApplicationExitInfo info = exits.get(i);
                if (info == null) continue;
                int reason = info.getReason();
                int status = info.getStatus();
                long ts = info.getTimestamp();
                String label;
                switch (reason) {
                    case ApplicationExitInfo.REASON_USER_REQUESTED:
                    case ApplicationExitInfo.REASON_USER_STOPPED: label = "用户停止"; break;
                    case ApplicationExitInfo.REASON_CRASH: label = "Java 崩溃"; break;
                    case ApplicationExitInfo.REASON_CRASH_NATIVE: label = "原生崩溃"; break;
                    case ApplicationExitInfo.REASON_ANR: label = "无响应 ANR"; break;
                    case ApplicationExitInfo.REASON_LOW_MEMORY: label = "内存不足"; break;
                    case ApplicationExitInfo.REASON_SIGNALED: label = "信号退出"; break;
                    case ApplicationExitInfo.REASON_INITIALIZATION_FAILURE: label = "初始化失败"; break;
                    case ApplicationExitInfo.REASON_EXCESSIVE_RESOURCE_USAGE: label = "资源占用过高"; break;
                    default: label = null;
                }
                boolean controlled = reason == ApplicationExitInfo.REASON_SIGNALED && status == 9
                        && previousControlledExit > 0 && ts >= previousControlledExit
                        && ts - previousControlledExit <= 5000;
                mark("history timestamp=" + ts + " reason=" + reason + " status=" + status
                        + " description=" + summary(info.getDescription())
                        + (controlled ? " 近期有受控退出记录" : label == null ? "" : " " + label));
                if (label != null && !controlled && reason != ApplicationExitInfo.REASON_USER_REQUESTED
                        && reason != ApplicationExitInfo.REASON_USER_STOPPED && ts > newest) {
                    newest = ts;
                    latest = label + "（原因 " + reason + "，状态 " + status + "）";
                }
            }
            if (latest != null) {
                String when = new SimpleDateFormat("MM-dd HH:mm:ss", Locale.US).format(new Date(newest));
                String line = "最近异常退出 " + when + " " + latest;
                mark(line);
                AppLog.previousExit(line);
            }
        }
    }

    static void resumed() { mark("MainActivity.onResume"); }
    static void paused() { mark("MainActivity.onPause"); }
    static void pythonInit(Context c) { init(c); mark("Python.ensure"); }
    static void platform() { mark("Python.AndroidPlatform"); }
    static void starting() { mark("Python.start"); }
    static void started() { mark("Python.ready"); }
    static void pythonFailure(Throwable e) { crash("Python.init failed", e); }
    static void worker() { mark("worker.prepare"); }
    static void runEnter() { mark("launcher.run enter"); }
    static void runExit() { LauncherTimeout.finished(); mark("launcher.run exit normal"); }
    static void workerFailure(Throwable e, Object runtime) {
        if (runtime != null) LauncherTimeout.finished();
        crash(runtime == null ? "worker.prepare failed" : "launcher.run exit exception", e);
    }
    static void state(int value) { mark("state=" + value); }
    static void cold() { exiting("account.confirmed"); }
    static void stuck() { exiting("destroy.worker_alive"); }
}
