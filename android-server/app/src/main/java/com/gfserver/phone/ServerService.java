package com.gfserver.phone;

import android.app.Notification;
import android.app.Service;
import android.content.Intent;
import android.os.IBinder;
import android.os.Process;

/**
 * Method overlay, NOT a replacement for the complete host. Weave imports only the allowlisted
 * bodies and timedOut field. These declarations link against the untouched 190325 implementation.
 */
public class ServerService extends Service {
    public static final String ACTION_START = "com.gfserver.phone.START";
    public static final String ACTION_STOP = "com.gfserver.phone.STOP";
    private Object LIFECYCLE_LOCK;
    private static Object MONITOR_LOCK;
    private static AccountSwitchCoordinator SWITCH;
    private static volatile int state;
    private static volatile boolean running, monitorRun;
    private static Thread monitorThread;
    private int lastStartId;
    public native IBinder onBind(Intent intent);
    public static native boolean isRunning();
    private native void startServer();
    private native void acquireWakeLock();
    private native void releaseWakeLock();
    private native void startMonitor();
    private native void stopMonitor();

    private boolean timedOut;

    @Override public void onCreate() {
        super.onCreate();
        LauncherDiag.init(this);
        LauncherDiag.mark("ServerService.onCreate");
    }

    private Notification buildNotification(String text) {
        return LauncherStart.notification(this, text);
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            // Original STOP gate: never interrupt an account switch already stopping.
            if (!SWITCH.ordinaryStop()) {
                LauncherDiag.mark("STOP deferred");
                AppLog.i("账号停写已进入结束阶段，等待旧运行时退出");
                return START_STICKY;
            }
            AppLog.i("收到停止指令，结束进程");
            synchronized (MONITOR_LOCK) {
                state = 0;
                monitorRun = false;
                running = false;
            }
            LauncherDiag.state(0);
            stopMonitor();
            KeepAliveHelper.stop();
            releaseWakeLock();
            LauncherStart.removeNotice(this);
            stopSelf();
            LauncherDiag.exiting("user.STOP");
            Process.killProcess(Process.myPid());
            return START_NOT_STICKY;
        }

        synchronized (LIFECYCLE_LOCK) {
            lastStartId = startId;
            LauncherDiag.mark("START " + LauncherStart.origin(intent) + " id=" + startId);
            if (timedOut) return LauncherStart.reject(this, startId, "服务超时，正在停服，请稍后重新打开启动器");
            if (running) {
                // A repeat must not demote, replace or stop an already healthy service.
                boolean restore;
                synchronized (MONITOR_LOCK) {
                    restore = state == 0 || monitorThread == null || !monitorThread.isAlive();
                    if (restore) state = 1;
                }
                if (restore) {
                    LauncherDiag.state(1);
                    KeepAliveHelper.start(this);
                    acquireWakeLock();
                    startMonitor();
                    AppLog.i("服务端已在运行，已恢复就绪监控");
                } else {
                    AppLog.i("服务端已在运行");
                }
                LauncherDiag.mark(restore ? "START restored monitor" : "START already running");
                return START_STICKY;
            }
            // Honour an outstanding foreground request even when this process cannot enter Python.
            boolean spent = SWITCH.requiresNewProcess();
            boolean promoted = LauncherStart.promote(this, intent);
            if (spent) {
                return LauncherStart.reject(this, startId,
                        "上次服务已退出，无法在本进程再次启动。请点「停止」重置后重新打开启动器");
            }
            if (!promoted) return LauncherStart.reject(this, startId, "前台服务启动失败，请检查上方错误后重试");
            if (!SWITCH.reserveStartup()) {
                return LauncherStart.reject(this, startId, "服务正在切换或关闭，请等待旧运行时退出后重新打开启动器");
            }
            startServer();
            return START_STICKY;
        }
    }

    // API 35 callback. The base compiles against API 34 and already defines this exact signature.
    public void onTimeout(int startId, int fgsType) {
        timedOut = true;
        // Stop the service before any disk I/O, worker wait or account lock. The quota applies
        // to the whole service even if a duplicate START has advanced lastStartId.
        try {
            stopSelf();
        } catch (RuntimeException e) {
            LauncherDiag.failure("超时停服", e);
            LauncherStart.reject(this, lastStartId, "前台服务超时，正在重试停服");
        }
        LauncherStart.removeNotice(this);
        LauncherDiag.mark("FGS timeout id=" + startId + " type=" + fgsType);
        AppLog.e("前台服务已超时，正在停服。请完全关闭后重新打开启动器");
    }

    // Called from the original onDestroy after it detaches worker and releases its resources.
    private boolean mayInterrupt(Thread oldWorker) {
        boolean allowed = SWITCH.allowWorkerInterrupt();
        if (!timedOut) return allowed;
        if (!allowed) LauncherDiag.mark("timeout awaiting account drain");
        else if (oldWorker != null && oldWorker.isAlive()) LauncherTimeout.stop(oldWorker);
        return false; // no interrupt/300 ms kill while the timeout drain is pending
    }
}
