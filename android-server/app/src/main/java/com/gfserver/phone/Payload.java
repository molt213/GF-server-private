package com.gfserver.phone;

import android.content.Context;
import android.content.res.AssetManager;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeSet;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * 把 APK 内置的 server.zip 解到外部专属目录（首次启动一次）。
 * 8 GB 的资源包不在这里——它由 adb 推到 files/gfserver/data/cdn/android3060。
 *
 * 就绪判定 = gfserver.py 存在 + 解包完成标记存在。gfserver.py 在 server.zip 的
 * 721 个条目里排得很靠前（第 5 个），只看它的话，解包刚开始约 1 秒标记就成立，
 * 之后 160MB 解包期间进程被杀会留下永久残缺的树。仅在载荷、首装种子及 STC
 * 均已处理后写完成标记；缺标记可以重解只读载荷，不能据此判断可覆盖活动存档。
 *
 * 代码与数据分离：server.zip 的两个种子不是活动存档，仅在确认为空白时启用新号。
 * 老设备后续使用
 * server-code.zip：ensureCode() 按 sha256 判断版本，不同才解到同级临时目录，
 * 再只把 *.py 与 CODE_EXTRA 白名单文件逐个搬进 dir（含 15 个 canonical 资源包
 * 与两份证书，用于设备 android3060 按清单精确名供应、覆盖安装自愈 TLS 证书）。
 * 玩家数据一个字节都不会被碰。
 * 2026-12-17 自愈修复：资源卷 res-v1 解压可能把 CODE_EXTRA 覆盖回旧字节，
 * ensureCode() 每次启动都会（与版本是否变化无关）按 code-extra-index.json 校验
 * 并从 server-code.zip 原子修复不一致项，同时清理旧卷残留的旧名文件。
 * 两项资源只有在完全匹配 APK 授权的外置配对时才会自动保留；手工热补丁规则不变。
 */
final class Payload {

    static final String ASSET = "server.zip";
    static final String CODE_ASSET = "server-code.zip";
    static final String INDEX_ASSET = "code-extra-index.json";
    static final String MARK = "gfserver.py";

    /**
     * 2026-12-17 自愈修复：旧资源卷 res-v1 里残留的旧名资源包。
     * 客户端按 190301 清单只认 b8cda06c...asset_textlpatch.ab，这个旧名文件
     * 只会在解压旧卷时被带回，任何启动/修复路径发现它都应删除。
     */
    private static final String LEGACY_TEXTLPATCH_REL =
            "data/cdn/android3060/00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab";

    /**
     * 代码包里允许随包覆盖的非 .py 文件（相对 gfserver 根）。
     * 热更清单原本只在 server.zip 首次解压时落地，之后不会再更新；
     * 放进代码包，才能靠 sha256 版本判定把新清单送到已装机。
     * daily_enabled.json 是灰域数据层开关（2026-11-27 新增）：旧 APK 解压的树里
     * 没有它，覆盖安装时随 code 包补上，避免旧设备升级后灰域被禁用。
     * 2026-12-19 资源更新修复（清单 190307）：对本次变化的 7 个 bundle，同时
     * 下发 exact（hashString+assetBundleName+".ab"）与 resname+".ab" 两种
     * canonical 文件名，全部写入新版字节，覆盖存量 res-v1 的旧文件。textlpatch
     * 的 exact 与 resname 同名；不再写旧版 LEGACY_TEXTLPATCH_REL（会被本类清理）。
     * texttable 字节未变，但保留其 exact+resname 两项。5 份只读目录 JSON 也随
     * code 包更新，覆盖升级无需重装 APK。
     * 2026-12-19 覆盖安装自愈（12-18 遗留）：旧版 ensureCode 只搬 *.py 与当时的
     * CODE_EXTRA，覆盖安装后设备上仍是旧 server.crt（或缺失），launcher 的 TLS
     * 证书与客户端信任锚对不上，客户端表现为「无法获取服务器列表」。因此把
     * certs/server.crt + certs/server.key 纳入白名单，由 repairExtrasIfNeeded
     * 在每次启动按索引校验并原子修复（Files.move 子目录自动创建，既有逻辑生效）。
     * 共 24 项（7 个数据文件 + 15 个 AB + 2 份证书）。
     * 必须与 android-server/tools/make_assets.py 的 CODE_EXTRA 逐项一致。
     */
    private static final java.util.Set<String> CODE_EXTRA =
            new java.util.HashSet<>(java.util.Arrays.asList(
                    "data/cdn/ResConfigLocal",
                    "data/daily_enabled.json",
                    "content/banner.json",
                    "data/events_catalog.json",
                    "data/login_backgrounds.json",
                    "data/procurement_banners.json",
                    "data/procurement_themes.json",
                    "certs/server.crt",
                    "certs/server.key",
                    "data/cdn/android3060/1709853a05f7ba67748d33211dcf3fd3asset_particlesother.ab",
                    "data/cdn/android3060/f9cdb7d85d80eb73511a5463fc4a047easset_shader.ab",
                    "data/cdn/android3060/20db563a706326505d5ef56d5d3c0005asset_textes.ab",
                    "data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab",
                    "data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeasset_texttable.ab",
                    "data/cdn/android3060/c0040daac9716d977ae787990ca5eec7resource_avglanguage.ab",
                    "data/cdn/android3060/b0b3b4781bb5b20607a11ce6b7732d2eresource_spine.ab",
                    "data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharacter_commander.ab",
                    "data/cdn/android3060/xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
                    "data/cdn/android3060/DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab",
                    "data/cdn/android3060/n3DwTHXKA1NFuHRR2XRwoTanMewuNYk8DwMNHx8QnQXdjKYrbu3CgZBrCG8auassettextes.ab",
                    "data/cdn/android3060/vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage.ab",
                    "data/cdn/android3060/G7iqZDXwSgeXBnYLU7pbqZtNoOVx31ka9mAr4vJ1V3K0iGSLviKpPwNyJbVRyassettexttable.ab",
                    "data/cdn/android3060/IeCFN684l2BHOO6X7kBvTSpbTIVE79DtzAkfLYf27N8eMQ9IMkoLUjANdZuH7aVresourcespine.ab",
                    "data/cdn/android3060/MpM51TlAsb8g242hlZMcm9fbsd9BItX4KLvi2yyL0zaVLarnUm8Mqlv4qJgzDAltcharactercommander.ab"));

    // server.zip carries the immutable STC baseline. Only install it into its
    // reserved baseline paths. Legacy live files may contain an interrupted
    // update; never overwrite them or infer that settings match their version.
    // Python selects a checksum-verified complete generation before listening.
    private static final String[] STC_PATHS = {
            "data/cdn/stc_package.zip",
            "data/stc/game_config_info.json",
            "data/cdn/stc_version.json"
    };
    private static final String[] STC_SHA256 = {
            "c9fafdcaaad19efb7b4db51c6d6d97e596c2e2b1c947c0ddf7259c78356626fb",
            "d47e6892a65fe99ffdca977ea9bef867c1f07dc39501fec001f608209752233d",
            "92d891aef9c0c6d41b8a95e7462ebf2e2726687e99601416ef8c98aea8b973fd"
    };

    private static final String[] STC_BASELINE = {
            "data/cdn/stc_package.orig.zip",
            STC_PATHS[1],
            "data/cdn/stc_version.orig.json"
    };
    // 首充 6 元档页面两图（v0.2.4 新增的顶层 CDN 资源）：只在 server.zip，
    // 不进 CODE_EXTRA 的 24 项。首次安装随整包解压落地；覆盖升级时 ready
    // 分支不再整包解压，由 ensureRechargeArt 从 APK 内 server.zip 按缺失或
    // 摘要不符补装（不覆盖有效原件），随后服务端 ensure_recharge_art 会校验
    // 原件、生成带摘要前缀的新 URL 文件并迁移 catchdata，旧 URL 继续保留。
    private static final String[] RECHARGE_ART_PATHS = {
            "data/cdn/recharge_20180330.png",
            "data/cdn/934d99ca5ea269c0_draw_210630001.png"
    };
    private static final String[] RECHARGE_ART_SHA256 = {
            "f7c095ccaf5142ed07d1de46cc731ef45a949a6993fceba33e24f6ab8352c39d",
            "1d19313d1cb0e6847fa8cc0043751558ef36089bc5a1e4435b13d4031c8fe01f"
    };
    private static final String KEEP_LOCAL_MARK = ".keep-local-resources";
    private static final String EXTERNAL_PAIR_ASSET = "external-pair-v1.txt";
    private static final String PAIR_MANIFEST = "data/cdn/ResConfigLocal";
    private static final String PAIR_BUNDLE =
            "data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab";
    private static final int EXTERNAL_PAIR_MAX_BYTES = 1024;

    private static boolean isPairPath(String rel) {
        return PAIR_MANIFEST.equals(rel) || PAIR_BUNDLE.equals(rel);
    }

    // 仅保护外置清单、Lua、活动目录和两份语言包。证书、Python 和其他项仍随 APK 更新。
    private static final java.util.Set<String> KEEP_LOCAL_PATHS =
            new java.util.HashSet<>(java.util.Arrays.asList(
                    PAIR_MANIFEST,
                    PAIR_BUNDLE,
                    "data/events_catalog.json",
                    "data/cdn/android3060/c0040daac9716d977ae787990ca5eec7resource_avglanguage.ab",
                    "data/cdn/android3060/vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage.ab"));

    // 手工本地热补丁规则独立于 APK 授权；证书和其他 CODE_EXTRA 始终按 APK 校验。
    private static boolean keepLocal(File dir, String rel) {
        if (!KEEP_LOCAL_PATHS.contains(rel)) return false;
        File file = new File(dir, rel);
        return new File(dir, KEEP_LOCAL_MARK).isFile() && file.isFile() && file.length() > 0;
    }

    private Payload() {
    }

    private static File stcPath(File root, String rel) throws IOException {
        File path = new File(root, rel);
        if (!path.getCanonicalPath().startsWith(root.getCanonicalPath() + File.separator)) {
            throw new IOException("STC 路径越界：" + rel);
        }
        return path;
    }

    private static void clearStcStage(Path stage) throws IOException {
        if (!Files.exists(stage, java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
            return;
        }
        // Walk without following links, including after an interrupted update.
        Files.walkFileTree(stage, new SimpleFileVisitor<Path>() {
            @Override public FileVisitResult visitFile(Path path, BasicFileAttributes info) throws IOException {
                Files.delete(path);
                return FileVisitResult.CONTINUE;
            }
            @Override public FileVisitResult postVisitDirectory(Path path, IOException error) throws IOException {
                if (error != null) throw error;
                Files.delete(path);
                return FileVisitResult.CONTINUE;
            }
        });
    }

    private static boolean matchesStc(File file, int index) throws IOException {
        return file.isFile() && STC_SHA256[index].equals(sha256File(file));
    }

    static void ensureStc(Context ctx, File dir) throws IOException {
        File stage = sideFile(dir, ".stc.tmp");
        clearStcStage(stage.toPath());
        File[] live = new File[STC_PATHS.length];
        File[] baseline = new File[STC_PATHS.length];
        for (int i = 0; i < STC_PATHS.length; i++) {
            live[i] = stcPath(dir, STC_PATHS[i]);
            baseline[i] = stcPath(dir, STC_BASELINE[i]);
        }
        boolean[] replaceBaseline = new boolean[STC_PATHS.length];
        Map<String, String> wanted = new HashMap<>();
        for (int i = 0; i < STC_PATHS.length; i++) {
            replaceBaseline[i] = !matchesStc(baseline[i], i);
            if (replaceBaseline[i] && (baseline[i].equals(live[i]) || !matchesStc(live[i], i))) {
                wanted.put(STC_PATHS[i], STC_SHA256[i]);
            }
        }
        try {
            if (!wanted.isEmpty()) {
                try (InputStream raw = ctx.getAssets().open(ASSET);
                     ZipInputStream zip = new ZipInputStream(new BufferedInputStream(raw))) {
                    ZipEntry entry;
                    while (!wanted.isEmpty() && (entry = zip.getNextEntry()) != null) {
                        String rel = entry.getName();
                        String expected = wanted.get(rel);
                        if (expected == null || entry.isDirectory()) continue;
                        File out = stcPath(stage, rel);
                        Files.createDirectories(out.getParentFile().toPath());
                        Files.copy(zip, out.toPath());
                        if (!expected.equals(sha256File(out))) {
                            throw new IOException("APK 的 STC 条目摘要不符：" + rel);
                        }
                        wanted.remove(rel);
                    }
                }
                if (!wanted.isEmpty()) throw new IOException("APK 缺少 STC 条目：" + wanted.keySet());
            }
            // These three files are inputs only, not a live activity commit.
            // If interrupted, the next launch repairs every missing/wrong input
            // from the pinned APK hashes before any Python request is accepted.
            for (int i = 0; i < STC_PATHS.length; i++) {
                if (!replaceBaseline[i]) continue;
                File source = stcPath(stage, STC_PATHS[i]);
                File temp = stcPath(stage, "publish-" + i);
                Files.createDirectories(stage.toPath());
                Files.copy(source.isFile() ? source.toPath() : live[i].toPath(), temp.toPath());
                if (!matchesStc(temp, i)) throw new IOException("STC 基线暂存摘要不符");
                try (FileOutputStream sync = new FileOutputStream(temp, true)) {
                    sync.getFD().sync();
                }
                File dst = baseline[i];
                Files.createDirectories(dst.getParentFile().toPath());
                Files.move(temp.toPath(), dst.toPath(), StandardCopyOption.ATOMIC_MOVE,
                        StandardCopyOption.REPLACE_EXISTING);
            }
            for (int i = 0; i < STC_PATHS.length; i++) {
                if (!matchesStc(baseline[i], i)) throw new IOException("STC 基线未完整安装");
            }
        } finally {
            clearStcStage(stage.toPath());
        }
    }

    /**
     * 覆盖升级补装首充两图：ready 成立后 ensure() 不再整包解压 server.zip，
     * v0.2.4 之前安装的树里没有这两张新增原图。这里只按缺失或摘要不符从
     * APK 内 server.zip 原子补装（不碰玩家数据），再由服务端启动时
     * event_control.ensure_recharge_art 生成新 URL 名称文件。
     */
    static void ensureRechargeArt(Context ctx, File dir) throws IOException {
        List<String> wanted = new ArrayList<>();
        Map<String, String> expected = new HashMap<>();
        for (int i = 0; i < RECHARGE_ART_PATHS.length; i++) {
            File file = stcPath(dir, RECHARGE_ART_PATHS[i]);
            if (file.isFile() && RECHARGE_ART_SHA256[i].equals(sha256File(file))) {
                continue;
            }
            wanted.add(RECHARGE_ART_PATHS[i]);
            expected.put(RECHARGE_ART_PATHS[i], RECHARGE_ART_SHA256[i]);
        }
        if (wanted.isEmpty()) {
            return;
        }
        File stage = sideFile(dir, ".recharge.tmp");
        deleteTree(stage);
        try {
            try (InputStream raw = ctx.getAssets().open(ASSET);
                 ZipInputStream zip = new ZipInputStream(new BufferedInputStream(raw))) {
                ZipEntry entry;
                while (!expected.isEmpty() && (entry = zip.getNextEntry()) != null) {
                    String rel = entry.getName();
                    String digest = expected.get(rel);
                    if (digest == null || entry.isDirectory()) {
                        continue;
                    }
                    File out = stcPath(stage, rel);
                    Files.createDirectories(out.getParentFile().toPath());
                    Files.copy(zip, out.toPath());
                    if (!digest.equals(sha256File(out))) {
                        throw new IOException("APK 的首充图条目摘要不符：" + rel);
                    }
                    expected.remove(rel);
                }
            }
            if (!expected.isEmpty()) {
                throw new IOException("APK 的 server.zip 缺少首充图条目：" + expected.keySet());
            }
            for (String rel : wanted) {
                File src = stcPath(stage, rel);
                File dst = stcPath(dir, rel);
                Files.createDirectories(dst.getParentFile().toPath());
                Files.move(src.toPath(), dst.toPath(), StandardCopyOption.ATOMIC_MOVE,
                        StandardCopyOption.REPLACE_EXISTING);
            }
        } finally {
            deleteTree(stage);
        }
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

    /** code-extra-index.json 中单条 CODE_EXTRA 的期望大小与 sha256。 */
    private static final class IndexEntry {
        final long size;
        final String sha256;

        IndexEntry(long size, String sha256) {
            this.size = size;
            this.sha256 = sha256;
        }
    }

    private static final class ExternalPair {
        final String text;
        final IndexEntry oldManifest;
        final IndexEntry oldBundle;
        final IndexEntry newManifest;
        final IndexEntry newBundle;

        ExternalPair(String text, String[] manifest, String[] bundle) {
            this.text = text;
            oldManifest = pairEntry(manifest[1], manifest[2]);
            oldBundle = pairEntry(bundle[1], bundle[2]);
            newManifest = pairEntry(manifest[3], manifest[4]);
            newBundle = pairEntry(bundle[3], bundle[4]);
        }

        boolean matchesBaseline(Map<String, IndexEntry> index) {
            return sameEntry(oldManifest, index.get(PAIR_MANIFEST))
                    && sameEntry(oldBundle, index.get(PAIR_BUNDLE));
        }

        boolean matchesLive(File dir) {
            return matchesPairFile(dir, PAIR_MANIFEST, newManifest)
                    && matchesPairFile(dir, PAIR_BUNDLE, newBundle);
        }
    }

    private static boolean sameEntry(IndexEntry wanted, IndexEntry actual) {
        return actual != null && wanted.size == actual.size && wanted.sha256.equals(actual.sha256);
    }

    private static IndexEntry pairEntry(String length, String digest) {
        if (!length.matches("[0-9]{1,19}") || !digest.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("非法配对长度或摘要");
        }
        return new IndexEntry(Long.parseLong(length), digest);
    }

    private static ExternalPair readExternalPair(AssetManager am) {
        try (InputStream in = am.open(EXTERNAL_PAIR_ASSET)) {
            byte[] bytes = new byte[EXTERNAL_PAIR_MAX_BYTES + 1];
            int size = 0;
            while (size < bytes.length) {
                int n = in.read(bytes, size, bytes.length - size);
                if (n < 0) break;
                if (n == 0) throw new IOException("无法读取外置配对描述");
                size += n;
            }
            if (size > EXTERNAL_PAIR_MAX_BYTES) throw new IOException("外置配对描述超长");
            for (int i = 0; i < size; i++) {
                if (bytes[i] != '\n' && (bytes[i] < ' ' || bytes[i] > '~')) {
                    throw new IOException("外置配对描述不是 ASCII 文本");
                }
            }
            String text = new String(bytes, 0, size, StandardCharsets.US_ASCII);
            String[] lines = text.split("\n", -1);
            if (lines.length != 7 || !lines[6].isEmpty()
                    || !lines[0].equals("external-pair-v1")
                    || !lines[1].matches("version=[0-9]+")
                    || !lines[2].matches("archive=res-android3060-extra-[A-Za-z0-9._-]+\\.tar")
                    || !lines[3].matches("sha256=[0-9a-f]{64}")) {
                throw new IOException("外置配对描述格式无效");
            }
            String archive = lines[2].substring("archive=".length());
            if (archive.length() > 255 || archive.compareTo("res-android3060-extra-190307.tar") <= 0) {
                throw new IOException("外置配对归档不是合法追加项");
            }
            String[] manifest = lines[4].split(" ", -1);
            String[] bundle = lines[5].split(" ", -1);
            if (manifest.length != 5 || !manifest[0].equals(PAIR_MANIFEST)
                    || bundle.length != 5 || !bundle[0].equals(PAIR_BUNDLE)) {
                throw new IOException("外置配对描述路径或字段无效");
            }
            return new ExternalPair(text, manifest, bundle);
        } catch (FileNotFoundException absent) {
            // 可选资产；旧 APK 使用原修复流程。
            return null;
        } catch (IOException | IllegalArgumentException e) {
            AppLog.e("拒绝 APK 外置配对描述：" + e.getClass().getSimpleName());
            return null;
        }
    }

    private static ExternalPair bindExternalPair(ExternalPair pair, Map<String, IndexEntry> index) {
        if (pair == null) return null;
        if (pair.matchesBaseline(index)) return pair;
        AppLog.e("拒绝 APK 外置配对：基线与 APK 索引不符");
        return null;
    }

    private static ExternalPair checkedExternalPair(AssetManager am) {
        ExternalPair pair = readExternalPair(am);
        if (pair == null) return null;
        try {
            return bindExternalPair(pair, readIndex(am));
        } catch (IOException e) {
            AppLog.e("无法授权 APK 外置配对：索引读取失败");
            return null;
        }
    }

    /** 只把通过 APK 索引绑定的原始文本交给下载器；不要求新资源已经安装。 */
    static String trustedExternalPairDescriptor(Context ctx) {
        ExternalPair pair = checkedExternalPair(ctx.getAssets());
        return pair == null ? null : pair.text;
    }

    static boolean ready(File dir) {
        return new File(dir, MARK).isFile() && okMark(dir).isFile();
    }

    static synchronized void ensure(Context ctx, File dir) throws IOException {
        AssetManager am = ctx.getAssets();
        Path markPath = okMark(dir).toPath();
        boolean marked = Files.exists(markPath, java.nio.file.LinkOption.NOFOLLOW_LINKS);
        if (marked && !Files.isRegularFile(markPath, java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("解包完成标记不是普通文件");
        }
        // Upgrade and repair also make the immutable seeds available to the slot
        // manager. These files are never the current player state.
        BuiltinSeeds.install(dir, () -> am.open(ASSET));
        if (ready(dir)) {
            BuiltinSeeds.activateIfBlank(dir, true);
            // Older launchers tolerate ensureCode failure and continue into the
            // old runtime. Never let that runtime serve or rewrite a pending STC
            // generation: a complete code installation must precede selection.
            ensureCode(ctx, dir, false);
            ensureStc(ctx, dir);
            ensureRechargeArt(ctx, dir);
            AppLog.i("服务端文件已就位，跳过解包");
            return;
        }
        AppLog.i("解包到 " + dir + "（首次启动，或上次解包未完成）");
        // Extract only non-player entries. For a true first launch the three
        // active files come exclusively from the verified new-account ZIP.
        ExternalPair pair = checkedExternalPair(am);
        boolean preservePair = pair != null && pair.matchesLive(dir);
        try (InputStream raw = am.open(ASSET)) {
            unzip(raw, dir, true, preservePair);
        }
        BuiltinSeeds.activateIfBlank(dir, marked);
        // STC remains staged separately, including on old unmarked installs.
        ensureStc(ctx, dir);
        if (!okMark(dir).isFile() && !okMark(dir).createNewFile()) {
            throw new IOException("写不了解包完成标记 " + okMark(dir));
        }
        if (!ready(dir)) {
            throw new IOException("解包后仍找不到 " + MARK);
        }
    }

    /**
     * 升级服务端 *.py 代码与 CODE_EXTRA 白名单文件，并自愈资源包，不碰其他数据文件。
     *
     * ServerService 在 ensure() 后调用本方法执行 CODE_EXTRA 自愈。已安装设备
     * 的 ensure() 先确认代码部署成功，再允许 STC 恢复和启动服务。
     * 本方法幂等，可重复调用。
     *
     * 版本判定 = assets 里 server-code.zip 的 sha256 与 gfserver.code-ok 的内容比较。
     * 不同才解包：先解到 &lt;dir&gt;.code.tmp/，再把其中每个 *.py 及 CODE_EXTRA 白名单
     * 文件用 Files.move(REPLACE_EXISTING) 搬到 dir 对应路径（子目录自动创建），
     * 全部成功后才写标记。
     * 2026-12-17 自愈修复：sha 相同（代码已是新版）时也不能直接 return —— 管理台
     * 解压旧资源卷 res-v1 后会把 3 个同名 CODE_EXTRA 覆盖回旧字节并带回旧名
     * 00a0cd...assettextlpatch.ab，若不校验就会永久卡在客户端反复重下。现在无论
     * sha 是否变化，最后都会执行 repairExtrasIfNeeded()：按 APK 内
     * code-extra-index.json 校验 CODE_EXTRA，未显式保留且不一致/缺失的条目从
     * server-code.zip 原子重写，并清理旧名残留。
     * 失败清理临时目录并抛 IOException；未完成的代码更新不能交给旧运行时。
     * 文件以同卷原子 rename 发布，整批代码完成才写标记。
     */
    private static synchronized void ensureCode(Context ctx, File dir, boolean repairExtras) throws IOException {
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
            // 2026-12-17：这里不能提前 return，必须继续执行资源包校验/修复与旧名清理。
            AppLog.i("服务端代码已是新版（" + sha.substring(0, 12) + "...），校验资源包");
        } else {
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
                ExternalPair pair = checkedExternalPair(am);
                boolean preservePair = pair != null && pair.matchesLive(dir);
                int moved = movePy(tmp, tmp, dir, preservePair);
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
        // 未被 APK 授权成对保留、也未被手工保留的 CODE_EXTRA 按原索引自愈，
        // 旧资源卷残留的旧名文件仍须清理。
        if (repairExtras) repairExtrasIfNeeded(ctx, dir);
    }

    static void ensureCode(Context ctx, File dir) throws IOException {
        ensureCode(ctx, dir, true);
    }

    /** 读取 APK 内 code-extra-index.json，校验并返回 CODE_EXTRA 的期望值表。 */
    private static Map<String, IndexEntry> readIndex(AssetManager am) throws IOException {
        InputStream in = null;
        try {
            in = am.open(INDEX_ASSET);
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[16 * 1024];
            int n;
            while ((n = in.read(buf)) > 0) {
                bos.write(buf, 0, n);
            }
            String text = new String(bos.toByteArray(), StandardCharsets.UTF_8);
            JSONObject root = new JSONObject(text);
            JSONObject entries = root.optJSONObject("entries");
            if (entries == null) {
                throw new IOException("索引缺少 entries 对象");
            }
            Map<String, IndexEntry> map = new HashMap<>();
            Iterator<String> keys = entries.keys();
            while (keys.hasNext()) {
                String rel = keys.next();
                JSONObject o = entries.optJSONObject(rel);
                if (o == null) {
                    throw new IOException("索引条目格式错误：" + rel);
                }
                long size = o.optLong("size", -1L);
                String sha = o.optString("sha256", "").toLowerCase(Locale.US);
                if (size < 0 || !isSha256Hex(sha)) {
                    throw new IOException("索引条目字段非法：" + rel);
                }
                map.put(rel, new IndexEntry(size, sha));
            }
            for (String rel : CODE_EXTRA) {
                if (!map.containsKey(rel)) {
                    throw new IOException("索引缺少 CODE_EXTRA 条目：" + rel);
                }
            }
            return map;
        } catch (JSONException e) {
            throw new IOException("解析 " + INDEX_ASSET + " 失败：" + e.getMessage(), e);
        } finally {
            closeQuietly(in);
        }
    }

    private static boolean isSha256Hex(String s) {
        if (s == null || s.length() != 64) {
            return false;
        }
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            boolean ok = (c >= '0' && c <= '9')
                    || (c >= 'a' && c <= 'f')
                    || (c >= 'A' && c <= 'F');
            if (!ok) {
                return false;
            }
        }
        return true;
    }

    private static String sha256File(File f) throws IOException {
        try (InputStream in = new BufferedInputStream(new FileInputStream(f))) {
            return sha256(in);
        }
    }

    private static boolean matchesPairFile(File dir, String rel, IndexEntry expect) {
        try {
            File file = new File(dir.getCanonicalFile(), rel);
            if (!file.equals(file.getCanonicalFile()) || !Files.isRegularFile(file.toPath(),
                    java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
                return false;
            }
            return matches(dir, rel, expect);
        } catch (IOException e) {
            AppLog.e("无法校验外置配对条目：" + rel);
            return false;
        }
    }

    private static boolean matches(File dir, String rel, IndexEntry expect) {
        if (!CODE_EXTRA.contains(rel) || rel.contains("..")) {
            return false;
        }
        File f = new File(dir, rel);
        if (!f.isFile() || f.length() != expect.size) {
            return false;
        }
        try {
            return expect.sha256.equalsIgnoreCase(sha256File(f));
        } catch (IOException e) {
            AppLog.e("校验资源包失败 " + rel + "：" + e);
            return false;
        }
    }

    /** 删除旧资源卷残留的旧名文件；不碰正常资源与别名文件。 */
    private static boolean cleanupLegacyResidue(File dir) {
        if (!dir.exists() || !dir.isDirectory()) {
            return false;
        }
        File legacy = new File(dir, LEGACY_TEXTLPATCH_REL);
        if (!legacy.exists()) {
            return false;
        }
        if (legacy.isFile() && legacy.delete()) {
            AppLog.i("已清理旧资源卷残留文件：" + LEGACY_TEXTLPATCH_REL);
            return true;
        }
        AppLog.e("旧资源卷残留文件清理失败：" + legacy);
        return false;
    }

    /**
     * 2026-12-17 自愈修复：校验设备 CODE_EXTRA 与 APK 代码包字节一致，
     * 不一致/缺失且未显式保留的条目从 server-code.zip 解到 &lt;dir&gt;.code.tmp 后原子搬回，
     * 并清理旧资源卷残留的旧名文件。返回修复摘要，失败项记 AppLog.e 后继续其余项。
     * 索引读取失败时仍重写未保留的 CODE_EXTRA（并对照代码包字节重校），不静默跳过。
     * 2026-12-19：CODE_EXTRA 扩到 24 项（新增 certs/server.crt、certs/server.key），
     * 覆盖安装后旧证书会被这里按索引替换回代码包字节。
     */
    static synchronized String repairExtrasIfNeeded(Context ctx, File dir) throws IOException {
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException("建不了目录 " + dir);
        }
        cleanupLegacyResidue(dir);
        AssetManager am = ctx.getAssets();

        Map<String, IndexEntry> index = null;
        try {
            index = readIndex(am);
        } catch (IOException e) {
            AppLog.e("读取 " + INDEX_ASSET + " 失败，回退全量重写 CODE_EXTRA：" + e);
        }

        List<String> bad = new ArrayList<>();
        boolean preservePair = false;
        if (index != null) {
            ExternalPair pair = bindExternalPair(readExternalPair(am), index);
            preservePair = pair != null && pair.matchesLive(dir);
            if (preservePair) AppLog.i("保留 APK 授权的外置资源配对");
            for (String rel : new TreeSet<>(CODE_EXTRA)) {
                if (preservePair && isPairPath(rel)) continue;
                if (!matches(dir, rel, index.get(rel))) {
                    bad.add(rel);
                }
            }
            if (bad.isEmpty()) {
                String msg = preservePair ? "资源包校验通过：已保留 APK 授权的外置资源配对，其他项与代码包一致"
                        : "资源包校验通过：" + CODE_EXTRA.size() + " 项与代码包一致";
                AppLog.i(msg);
                return msg;
            }
        } else {
            bad.addAll(new TreeSet<>(CODE_EXTRA));
        }

        // 索引读取失败时也只排除本地补丁，证书仍需修复并复验。
        for (Iterator<String> it = bad.iterator(); it.hasNext();) {
            String rel = it.next();
            if (keepLocal(dir, rel)) {
                AppLog.i("保留本地热补丁：" + rel);
                it.remove();
            }
        }
        if (bad.isEmpty()) {
            String msg = "已保留本地热补丁，其他项与代码包一致";
            AppLog.i(msg);
            return msg;
        }

        File parent = dir.getParentFile();
        if (parent == null) {
            throw new IOException("定位不到 " + dir + " 的父目录，无法创建修复临时目录");
        }
        File tmp = new File(parent, dir.getName() + ".code.tmp");
        deleteTree(tmp);
        AppLog.i("开始修复资源包：" + bad.size() + " 项不一致或缺失");
        int fixed = 0;
        int failed = 0;
        Map<String, IndexEntry> expected = new HashMap<>();
        try {
            InputStream raw;
            try {
                raw = am.open(CODE_ASSET);
            } catch (IOException e) {
                throw new IOException("APK 里没有 assets/" + CODE_ASSET + "，无法修复资源包", e);
            }
            try {
                unzip(raw, tmp);   // 复用既有的 zip-slip 拦截
            } finally {
                closeQuietly(raw);
            }
            for (String rel : bad) {
                try {
                    if (!CODE_EXTRA.contains(rel) || rel.contains("..")) {
                        throw new IOException("非法 CODE_EXTRA 条目：" + rel);
                    }
                    File src = new File(tmp, rel);
                    if (!src.isFile()) {
                        throw new IOException("代码包内缺少条目 " + rel);
                    }
                    if (index == null) {
                        expected.put(rel, new IndexEntry(src.length(), sha256File(src)));
                    }
                    File dst = new File(dir, rel);
                    File outParent = dst.getParentFile();
                    if (outParent != null && !outParent.exists() && !outParent.mkdirs()) {
                        throw new IOException("建不了目录 " + outParent);
                    }
                    Files.move(src.toPath(), dst.toPath(),
                            StandardCopyOption.REPLACE_EXISTING);
                    fixed++;
                } catch (IOException | RuntimeException e) {
                    failed++;
                    AppLog.e("修复资源包条目失败 " + rel + "：" + e);
                }
            }
        } finally {
            deleteTree(tmp);
        }

        // 修复后重校一次
        int remaining = 0;
        for (String rel : bad) {
            IndexEntry expect = index != null ? index.get(rel) : expected.get(rel);
            if (expect == null || !matches(dir, rel, expect)) {
                remaining++;
                AppLog.e("修复后仍不一致：" + rel);
            }
        }
        String msg = "资源包校验修复：修复 " + fixed + " 项，失败 " + failed
                + " 项，重校仍异常 " + remaining + " 项";
        AppLog.i(msg);
        if (remaining > 0) {
            throw new IOException(msg);
        }
        return msg;
    }

    /**
     * 把 tmp 树里的 *.py 与 CODE_EXTRA 白名单文件搬到 dir 对应位置，返回搬动数。
     * 只认 *.py 与 CODE_EXTRA：.pyc、其他数据文件都留在 tmp 里，随后整个删掉。
     */
    private static int movePy(File node, File root, File dir, boolean preservePair) throws IOException {
        File[] kids = node.listFiles();
        if (kids == null) {
            return 0;
        }
        final String prefix = root.getPath() + File.separator;
        int moved = 0;
        for (File f : kids) {
            if (f.isDirectory()) {
                moved += movePy(f, root, dir, preservePair);
                continue;
            }
            String rel = f.getPath().substring(prefix.length());
            String relNorm = rel.replace('\\', '/');
            if (!f.getName().endsWith(".py") && !CODE_EXTRA.contains(relNorm)) {
                continue;
            }
            if ((preservePair && isPairPath(relNorm)) || keepLocal(dir, relNorm)) {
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

    /** 标记及同名目录树不能由任何解包入口落地。 */
    private static boolean isKeepLocalMarkerPath(String rel) {
        return rel.equals(KEEP_LOCAL_MARK) || rel.startsWith(KEEP_LOCAL_MARK + "/");
    }

    /**
     * 把 zip 流解到 dir，返回解出的文件数。每个条目都做 canonicalPath 越界检查；
     * 只有全量 APK 载荷直解到正式目录时才保留本地热补丁。
     */
    private static int unzip(InputStream in, File dir, boolean preserveLocalResources,
                             boolean preservePair) throws IOException {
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
                String path = out.getCanonicalPath();
                if (!path.startsWith(base)) {
                    throw new IOException("zip 条目越界，拒绝解出：" + e.getName());
                }
                String rel = path.substring(base.length()).replace(File.separatorChar, '/');
                String entryName = e.getName();
                if (isKeepLocalMarkerPath(entryName) || isKeepLocalMarkerPath(rel)
                        || BuiltinSeeds.reserved(entryName) || BuiltinSeeds.reserved(rel)
                        || isAccountSlotPath(entryName) || isAccountSlotPath(rel)
                        || (preserveLocalResources && (BuiltinSeeds.playerState(entryName)
                        || BuiltinSeeds.playerState(rel)))) {
                    continue;
                }
                if (e.isDirectory()) {
                    //noinspection ResultOfMethodCallIgnored
                    out.mkdirs();
                    continue;
                }
                if (preserveLocalResources && ((preservePair && isPairPath(rel)) || keepLocal(dir, rel)
                        || (rel.equals("data/events_state.json") && out.isFile())
                        || java.util.Arrays.asList(STC_PATHS).contains(rel)
                        || java.util.Arrays.asList(STC_BASELINE).contains(rel))) {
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

    /** 代码包暂存和存档导入不启用本地资源保留。 */
    private static boolean isAccountSlotPath(String path) {
        String lower = path.toLowerCase(java.util.Locale.ROOT);
        return lower.equals(".account-slots") || lower.startsWith(".account-slots/");
    }

    static int unzip(InputStream in, File dir) throws IOException {
        return unzip(in, dir, false, false);
    }
}
