package com.gfserver.phone;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;

/** All launchers send explicit, in-package Intents. Log a fixed origin, never Intent data. */
final class LauncherStart {
    private static final String ORIGIN = "gf.launch.origin";
    private static final String NOTICE = "gf.launch.notice";
    private static final String CHANNEL = "gfserver";
    private static final int BUTTON = 1, IMPORT = 2, COLD_START = 3, BOOT = 4;

    private LauncherStart() {}

    static void button(Context c, Intent intent) { request(c, intent, BUTTON); }
    static void boot(Context c, Intent intent) { request(c, intent, BOOT); }
    static void account(Context c, Intent intent) { request(c, intent, COLD_START); }
    static void imported(Context c) {
        request(c, new Intent(c, ServerService.class).setAction(ServerService.ACTION_START), IMPORT);
    }

    private static String source(int origin) {
        switch (origin) {
            case BUTTON: return "button";
            case IMPORT: return "import";
            case COLD_START: return "account";
            case BOOT: return "boot";
            default: return "other";
        }
    }

    private static void request(Context c, Intent intent, int origin) {
        LauncherDiag.init(c);
        String from = source(origin);
        LauncherDiag.mark("request START " + from);
        String stage = "准备前台通知";
        try {
            intent.putExtra(ORIGIN, origin);
            // A cold startForegroundService incurs a promotion deadline even if we later stop.
            // Prepare before dispatch, so a broken channel/builder never creates that obligation.
            if (!ServerService.isRunning()) intent.putExtra(NOTICE, prepare(c));
            stage = "请求前台服务";
            if (c.startForegroundService(intent) == null) throw new IllegalStateException("service missing");
        } catch (RuntimeException e) {
            LauncherDiag.failure(from + " " + stage, e);
            // Preserve copyAndQueue's queued-save toast and the admin cold-start failure branch.
            if (origin == IMPORT || origin == COLD_START) throw new IllegalStateException(stage + "失败");
        }
    }

    static String origin(Intent intent) {
        if (intent == null) return "sticky-null";
        try {
            return source(intent.getIntExtra(ORIGIN, 0));
        } catch (RuntimeException e) {
            LauncherDiag.failure("读取启动来源", e);
            return "other";
        }
    }

    private static Notification prepare(Context c) {
        NotificationManager manager = (NotificationManager) c.getSystemService(Context.NOTIFICATION_SERVICE);
        if (manager == null) throw new IllegalStateException("notification manager missing");
        NotificationChannel channel = new NotificationChannel(CHANNEL, "服务端", NotificationManager.IMPORTANCE_LOW);
        channel.setDescription("GF服务端进程常驻通知");
        manager.createNotificationChannel(channel);
        return notification(c, "服务端运行中");
    }

    static Notification notification(Context c, String text) {
        PendingIntent click = PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(c, CHANNEL)
                .setContentTitle("GF服务端").setContentText(text)
                .setSmallIcon(R.drawable.ic_stat_gfserver).setContentIntent(click).setOngoing(true).build();
    }

    @SuppressWarnings("deprecation") // Parcelable getter compatible down to API 26.
    static boolean promote(Service service, Intent intent) {
        String stage = "准备前台通知";
        try {
            Notification notice = intent == null ? null : intent.getParcelableExtra(NOTICE);
            if (notice == null) notice = prepare(service); // sticky restart or untagged request
            stage = "startForeground";
            if (Build.VERSION.SDK_INT >= 29) {
                service.startForeground(1001, notice, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
                        | ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
            } else {
                service.startForeground(1001, notice);
            }
            LauncherDiag.mark("startForeground ok type=" + (Build.VERSION.SDK_INT >= 29 ? "3" : "legacy"));
            return true;
        } catch (RuntimeException e) {
            LauncherDiag.failure(stage, e);
            return false;
        }
    }

    static int reject(Service service, int startId, String message) {
        LauncherDiag.mark("START rejected " + startId + " " + message);
        AppLog.e(message);
        try {
            boolean stopped = service.stopSelfResult(startId);
            LauncherDiag.mark("stopSelfResult " + startId + "=" + stopped);
        } catch (RuntimeException e) {
            LauncherDiag.failure("stopSelfResult", e);
        }
        return Service.START_NOT_STICKY;
    }

    static void removeNotice(Service service) {
        try {
            service.stopForeground(Service.STOP_FOREGROUND_REMOVE);
        } catch (RuntimeException e) {
            LauncherDiag.failure("撤销前台通知", e);
        }
    }
}
