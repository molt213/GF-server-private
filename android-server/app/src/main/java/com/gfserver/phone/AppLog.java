package com.gfserver.phone;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Same public API, log format, listener and cap as the 190325 launcher. */
public final class AppLog {
    public interface Listener { void onLog(String line); }

    private static final int MAX = 65536;
    private static final StringBuilder BUF = new StringBuilder();
    private static final SimpleDateFormat FMT = new SimpleDateFormat("HH:mm:ss", Locale.US);
    private static volatile Listener listener;

    private AppLog() {}

    public static void setListener(Listener l) { listener = l; }
    public static String dump() { synchronized (BUF) { return BUF.toString(); } }
    public static void clear() { synchronized (BUF) { BUF.setLength(0); } }
    public static void i(String msg) { write("I", msg); }
    public static void e(String msg) { write("E", msg); }

    // Boot may have logged before the first Activity. Keep its existing lines.
    static void previousExit(String msg) {
        synchronized (BUF) {
            String line = FMT.format(new Date()) + " I " + msg + "\n";
            if (BUF.length() + line.length() > MAX) BUF.delete(0, BUF.length() + line.length() - MAX);
            BUF.insert(0, line);
        }
    }

    private static void write(String level, String msg) {
        final String line;
        synchronized (BUF) {
            line = FMT.format(new Date()) + " " + level + " " + msg + "\n";
            BUF.append(line);
            if (BUF.length() > MAX) BUF.delete(0, BUF.length() - MAX);
        }
        Listener l = listener;
        if (l != null) l.onLog(line);
    }
}
