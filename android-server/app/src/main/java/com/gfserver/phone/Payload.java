package com.gfserver.phone;

import android.content.Context;
import android.content.res.AssetManager;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * 把 APK 内置的 server.zip 解到外部专属目录（首次启动一次）。
 * 8 GB 的资源包不在这里——它由 adb 推到 files/gfserver/data/cdn/android3060。
 *
 * 就绪判定 = gfserver.py 存在 + 解包完成标记存在。gfserver.py 在 server.zip 的
 * 721 个条目里排得很靠前（第 5 个），只看它的话，解包刚开始约 1 秒标记就成立，
 * 之后 160MB 解包期间进程被杀会留下永久残缺的树。所以：unzip 全部成功后才写
 * 完成标记；缺标记就重解——解包是逐条目覆盖写，对残缺树重解一次即收敛完整。
 * （旧版本装过且已完整解包的设备，升级后会重解一次，属一次性成本。）
 *
 * 代码与数据分离：server.zip 里带着 content/player 等玩家数据，重解会覆盖存档，
 * 所以既不能每次启动都重解，也让老设备在升级 APK 后拿不到新 .py。APK 另外内置
 * server-code.zip：ensureCode() 按 sha256 判断版本，不同才解到同级临时目录，
 * 再只把 *.py 与 CODE_EXTRA 白名单文件逐个搬进 dir（含 5 个最新资源包，
 * 用于设备 android3060 按清单精确名供应）。玩家数据一个字节都不会被碰。
 */
final class Payload {

    static final String ASSET = "server.zip";
    static final String CODE_ASSET = "server-code.zip";
    static final String MARK = "gfserver.py";

    /**
     * 代码包里允许随包覆盖的非 .py 文件（相对 gfserver 根）。
     * 热更清单原本只在 server.zip 首次解压时落地，之后不会再更新；
     * 放进代码包，才能靠 sha256 版本判定把新清单送到已装机。
     * daily_enabled.json 是灰域数据层开关（2026-11-27 新增）：旧 APK 解压的树里
     * 没有它，覆盖安装时随 code 包补上，避免旧设备升级后灰域被禁用。
     * 2026-12-16 资源更新修复：清单 190301 的 5 个最新资源包按清单「精确文件名」
     * 随 code 包下发到设备 android3060，设备本地服务端即可按精确名返回 200，
     * 客户端只需再补下其余约 90 MB 即可完成资源更新（否则会卡加载/报 501）。
     * 另带 4 个清单 resname 别名文件（xG7/DAprl/vgbq/G7iq）：客户端按 resname+".ab"
     * 请求，存量 res-v1 设备上的旧名字节会被 lookup_android 精确命中，必须用新版
     * 字节覆盖，否则新清单 SHA1 校验失败会反复重下。
     * 必须与 android-server/tools/make_assets.py 的 CODE_EXTRA 逐项一致。
     */
    private static final java.util.Set<String> CODE_EXTRA =
            new java.util.HashSet<>(java.util.Arrays.asList(
                    "data/cdn/ResConfigLocal",
                    "data/daily_enabled.json",
                    "data/cdn/android3060/1709853a05f7ba67748d33211dcf3fd3asset_particlesother.ab",
                    "data/cdn/android3060/f9cdb7d85d80eb73511a5463fc4a047easset_shader.ab",
                    "data/cdn/android3060/c0040daac9716d977ae787990ca5eec7resource_avglanguage.ab",
                    "data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab",
                    "data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeasset_texttable.ab",
                    "data/cdn/android3060/xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
                    "data/cdn/android3060/DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab",
                    "data/cdn/android3060/vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage.ab",
                    "data/cdn/android3060/G7iqZDXwSgeXBnYLU7pbqZtNoOVx31ka9mAr4vJ1V3K0iGSLviKpPwNyJbVRyassettexttable.ab"));

    private Payload() {
    }

    /** 与 gfserver 树同级的配套文件（标记、临时目录），不污染服务端目录。 */
    private static File sideFile(File dir, String suffix) {
        File parent = dir.getParentFile();
        File base = parent == null ? dir : parent;
        return new File(base, dir.getName() + suffix);
    }

    /** 解包完成标记：放在 gfserver 树外面，不给 Python 服务端添它不认识的文件。 */
    private static File okMark(File dir) {
        return sideFile(dir, ".unzip-ok");
    }

    /** 代码包版本标记：内容是 server-code.zip 的 sha256。 */
    private static File codeMark(File dir) {
        return sideFile(dir, ".code-ok");
    }

    static boolean ready(File dir) {
        return new File(dir, MARK).isFile() && okMark(dir).isFile();
    }

    static void ensure(Context ctx, File dir) throws IOException {
        if (ready(dir)) {
            AppLog.i("服务端文件已就位，跳过解包");
            return;
        }
        AssetManager am = ctx.getAssets();
        InputStream raw;
        try {
            raw = am.open(ASSET);
        } catch (IOException e) {
            throw new IOException("APK 里没有 assets/" + ASSET + "，这个包不完整", e);
        }
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException("建不了目录 " + dir);
        }
        AppLog.i("解包到 " + dir + "（首次启动，或上次解包未完成）");
        unzip(raw, dir);
        if (!okMark(dir).createNewFile()) {
            throw new IOException("写不了解包完成标记 " + okMark(dir));
        }
        if (!ready(dir)) {
            throw new IOException("解包后仍找不到 " + MARK);
        }
    }

    /**
     * 升级服务端 *.py 代码与 CODE_EXTRA 白名单文件，不碰其他数据文件。
     *
     * 必须由 ServerService 在 ensure() 之后单独调用：ensure() 在 ready() 为真时
     * 提前 return，老设备升级后走的正是那条路径，代码包不能被那个 return 挡掉。
     * 本方法幂等——sha256 相同直接返回，重复调用无副作用。
     *
     * 版本判定 = assets 里 server-code.zip 的 sha256 与 gfserver.code-ok 的内容比较。
     * 不同才解包：先解到 <dir>.code.tmp/，再把其中每个 *.py 及 CODE_EXTRA 白名单
     * 文件用 Files.move(REPLACE_EXISTING) 搬到 dir 对应路径（子目录自动创建），
     * 全部成功后才写标记。
     * 失败清理临时目录并抛 IOException；现有文件最多被覆盖一部分，不会出现
     * 半截文件（Files.move 是同一卷内的原子 rename，不是边读边写目标文件）。
     */
    static void ensureCode(Context ctx, File dir) throws IOException {
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException("建不了目录 " + dir);
        }
        AssetManager am = ctx.getAssets();
        String sha;
        InputStream in = null;
        try {
            in = am.open(CODE_ASSET);
            sha = sha256(in);
        } catch (IOException e) {
            throw new IOException("APK 里没有 assets/" + CODE_ASSET + "，这个包不完整", e);
        } finally {
            closeQuietly(in);
        }

        File mark = codeMark(dir);
        String old = "";
        if (mark.isFile()) {
            try {
                old = readText(mark).trim();
            } catch (IOException e) {
                // 标记读不了就当没写过，走更新流程；否则一台坏标记的机器永远升不了级
                AppLog.e("读不了代码版本标记，按需要更新处理：" + mark + " " + e);
            }
        }
        if (mark.isFile() && sha.equals(old)) {
            AppLog.i("服务端代码已是新版（" + sha.substring(0, 12) + "...），跳过代码包");
            return;
        }

        File parent = dir.getParentFile();
        if (parent == null) {
            throw new IOException("定位不到 " + dir + " 的父目录，无法创建代码临时目录");
        }
        final File tmp = new File(parent, dir.getName() + ".code.tmp");
        deleteTree(tmp);
        AppLog.i("更新服务端代码：" + sha.substring(0, 12) + "...");
        try {
            InputStream raw = am.open(CODE_ASSET);
            try {
                unzip(raw, tmp);   // 复用既有的 zip-slip 拦截
            } finally {
                closeQuietly(raw);
            }
            int moved = movePy(tmp, tmp, dir);
            writeMark(mark, sha);
            AppLog.i("代码包已更新：" + moved + " 个文件（*.py + CODE_EXTRA），标记 "
                    + mark.getName());
        } catch (IOException e) {
            deleteTree(tmp);
            throw e;
        } catch (RuntimeException e) {
            deleteTree(tmp);
            throw e;
        }
        deleteTree(tmp);
    }

    /**
     * 把 tmp 树里的 *.py 与 CODE_EXTRA 白名单文件搬到 dir 对应位置，返回搬动数。
     * 只认 *.py 与 CODE_EXTRA：.pyc、其他数据文件都留在 tmp 里，随后整个删掉。
     */
    private static int movePy(File node, File root, File dir) throws IOException {
        File[] kids = node.listFiles();
        if (kids == null) {
            return 0;
        }
        final String prefix = root.getPath() + File.separator;
        int moved = 0;
        for (File f : kids) {
            if (f.isDirectory()) {
                moved += movePy(f, root, dir);
                continue;
            }
            String rel = f.getPath().substring(prefix.length());
            String relNorm = rel.replace('\\', '/');
            if (!f.getName().endsWith(".py") && !CODE_EXTRA.contains(relNorm)) {
                continue;
            }
            File out = new File(dir, rel);
            File outParent = out.getParentFile();
            if (outParent != null && !outParent.exists() && !outParent.mkdirs()) {
                throw new IOException("建不了目录 " + outParent);
            }
            Files.move(f.toPath(), out.toPath(), StandardCopyOption.REPLACE_EXISTING);
            moved++;
        }
        return moved;
    }

    /** 先写 .tmp 再 rename，避免进程被杀留下半截标记。 */
    private static void writeMark(File mark, String sha) throws IOException {
        File tmp = new File(mark.getPath() + ".tmp");
        try (OutputStream os = new FileOutputStream(tmp)) {
            os.write(sha.getBytes(StandardCharsets.US_ASCII));
        }
        try {
            Files.move(tmp.toPath(), mark.toPath(), StandardCopyOption.REPLACE_EXISTING);
        } catch (IOException e) {
            //noinspection ResultOfMethodCallIgnored
            tmp.delete();
            throw e;
        }
    }

    private static String readText(File f) throws IOException {
        try (InputStream in = new FileInputStream(f)) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[1024];
            int n;
            while ((n = in.read(buf)) > 0) {
                bos.write(buf, 0, n);
            }
            return new String(bos.toByteArray(), StandardCharsets.US_ASCII);
        }
    }

    private static void closeQuietly(InputStream in) {
        if (in != null) {
            try {
                in.close();
            } catch (IOException ignored) {
                // 关流失败不影响解包结果
            }
        }
    }

    /** 流式计算 sha256，不把几 MB 的 zip 整个读进内存。 */
    private static String sha256(InputStream in) throws IOException {
        MessageDigest md;
        try {
            md = MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException e) {
            throw new IOException("本机没有 SHA-256 实现", e);
        }
        byte[] buf = new byte[64 * 1024];
        int n;
        while ((n = in.read(buf)) > 0) {
            md.update(buf, 0, n);
        }
        byte[] d = md.digest();
        StringBuilder sb = new StringBuilder(d.length * 2);
        for (byte b : d) {
            sb.append(Character.forDigit((b >> 4) & 0xF, 16));
            sb.append(Character.forDigit(b & 0xF, 16));
        }
        return sb.toString();
    }

    private static void deleteTree(File f) {
        if (f == null || !f.exists()) {
            return;
        }
        File[] kids = f.listFiles();
        if (kids != null) {
            for (File k : kids) {
                deleteTree(k);
            }
        }
        //noinspection ResultOfMethodCallIgnored
        f.delete();
    }

    /**
     * 把 zip 流解到 dir，返回解出的文件数。assets 解包与存档导入共用。
     * 调用方负责关闭 in（这里只在 try-with-resources 里包一层 ZipInputStream）。
     * 每个条目都会做 canonicalPath 越界检查：导入包是不可信输入，
     * 条目名带 ../ 或绝对路径时必须在解压阶段就拦下，不能落盘后才管。
     */
    static int unzip(InputStream in, File dir) throws IOException {
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException("建不了目录 " + dir);
        }
        final String base = dir.getCanonicalPath() + File.separator;
        int files = 0;
        long bytes = 0;
        try (ZipInputStream zin = new ZipInputStream(new BufferedInputStream(in))) {
            ZipEntry e;
            byte[] buf = new byte[64 * 1024];
            while ((e = zin.getNextEntry()) != null) {
                File out = new File(dir, e.getName());
                if (!out.getCanonicalPath().startsWith(base)) {
                    throw new IOException("zip 条目越界，拒绝解出：" + e.getName());
                }
                if (e.isDirectory()) {
                    //noinspection ResultOfMethodCallIgnored
                    out.mkdirs();
                    continue;
                }
                File parent = out.getParentFile();
                if (parent != null && !parent.exists()) {
                    //noinspection ResultOfMethodCallIgnored
                    parent.mkdirs();
                }
                try (OutputStream os = new FileOutputStream(out)) {
                    int n;
                    while ((n = zin.read(buf)) > 0) {
                        os.write(buf, 0, n);
                        bytes += n;
                    }
                }
                files++;
                if (files % 500 == 0) {
                    AppLog.i("已解 " + files + " 个文件 / " + (bytes >> 20) + " MB");
                }
            }
        }
        AppLog.i("解包完成：" + files + " 个文件，" + (bytes >> 20) + " MB");
        return files;
    }
}
