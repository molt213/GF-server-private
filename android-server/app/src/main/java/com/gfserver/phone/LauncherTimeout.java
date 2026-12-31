package com.gfserver.phone;

import java.util.UUID;

/** Secondary shutdown only after Android has stopped the service and SWITCH allows interruption.
 * No AccountSlots, no pending switch, no cold-start approval and no second Python entry. */
final class LauncherTimeout {
    private static volatile AccountSwitchCoordinator.Runtime live;

    private LauncherTimeout() {}

    static synchronized boolean enter(AccountSwitchCoordinator gate, AccountSwitchCoordinator.Runtime runtime) {
        if (!gate.enter(runtime)) return false;
        live = runtime;
        return true;
    }

    static void finished() { live = null; }

    static synchronized void stop(Thread worker) {
        final AccountSwitchCoordinator.Runtime runtime = live;
        if (runtime == null) {
            // allowWorkerInterrupt has already closed admission before enter, or run has returned.
            worker.interrupt();
            LauncherDiag.mark("timeout no active runtime");
            return;
        }
        // Java interruption alone cannot release Python's _ACCOUNT_STOP.wait(). Use a distinct
        // in-memory drain owner, never consume, approve or cancel another owner's switch ticket.
        new Thread(() -> {
            try {
                String owner = UUID.randomUUID().toString().replace("-", "");
                if (runtime == live && worker.isAlive() && runtime.begin(owner, 10.0)) {
                    boolean accepted = false;
                    try {
                        accepted = runtime == live && worker.isAlive() && runtime.stop(owner);
                        if (accepted) {
                            LauncherDiag.mark("timeout drain accepted");
                            return;
                        }
                    } finally {
                        if (!accepted) runtime.cancel(owner);
                    }
                }
                LauncherDiag.mark("timeout drain not confirmed");
                AppLog.e("前台服务已停，未确认旧运行时退出。请完全关闭启动器");
            } catch (RuntimeException e) {
                LauncherDiag.failure("超时停写", e);
            }
        }, "gf-timeout-drain").start();
    }
}
