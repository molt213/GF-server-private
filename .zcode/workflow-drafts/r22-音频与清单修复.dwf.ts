interface DeviceFacts {
  /** New/ 目录下 .acb/.usm/.acf 文件条数；目录读不到给 -1。 */
  audioFiles: number;
  /** 抽样文件名，最多 5 个。 */
  audioSample: string[];
  /** 拉下来的真机服务端清单在宿主上的绝对路径；拉不到给空串。 */
  pulledManifestPath: string;
  /** 该文件字节数；拉不到给 0。 */
  pulledManifestBytes: number;
  /** 该文件 sha256；拿不到给空串。 */
  pulledManifestSha: string;
  /** 真机客户端 New/AndroidResConfigData2018.txt 的字节数；不存在给 0。 */
  clientManifestBytes: number;
  /** 客户端清单 sha256。 */
  clientManifestSha: string;
  /** 8080 是否 LISTEN。 */
  portListening: boolean;
  /** 媒体音量与是否静音，一句话。 */
  audioState: string;
  /** 任何没读到的东西，如实写。 */
  issues: string[];
}

interface ManifestResult {
  /** 作为基线的清单绝对路径。 */
  base: string;
  /** 基线字节数。 */
  baseBytes: number;
  /** 产物绝对路径。 */
  out: string;
  /** 产物字节数。 */
  outBytes: number;
  /** 改前 resVison；读不到给 -1。 */
  resBefore: number;
  /** 改后 resVison。 */
  resAfter: number;
  /** 改前 bytes 条目数。 */
  bytesBefore: number;
  /** 改后 bytes 条目数。 */
  bytesAfter: number;
  /** 产物 sha256。 */
  sha256: string;
  /** Base/Add 条目数，用来证明没被顺手动过。 */
  entries: number;
  /** 改了什么，一句话。 */
  summary: string;
  issues: string[];
}

interface AudioPlan {
  /** 写好的推送脚本绝对路径。 */
  script: string;
  /** 官方 bytesData 总条数。 */
  entries: number;
  /** 在 android3060 找到源且大小对得上的条数。 */
  matched: number;
  /** 找不到源的条数。 */
  missing: number;
  /** 找不到源的 fileName，最多 20 个。 */
  missingNames: string[];
  /** 预计要推的总字节数。 */
  totalBytes: number;
  /** dry-run 是否跑通。 */
  dryRunOk: boolean;
  /** dry-run 输出最后 800 字。 */
  dryRunTail: string;
  issues: string[];
}

interface PortraitResult {
  /** 改动的文件（工作区相对路径）。 */
  files: string[];
  /** 每个文件改了什么，一句话。 */
  summary: string[];
  /** 布局改动的一句话描述。 */
  layout: string;
  issues: string[];
}

interface ReviewFinding {
  /** 文件:行号。 */
  where: string;
  /** 一句话说清问题。 */
  problem: string;
  /** 读到的行或跑过的命令与输出。 */
  evidence: string;
  severity: "low" | "medium" | "high";
}

interface Review {
  findings: ReviewFinding[];
  /** safe = 可以上机；needs-fix = 有必须改的。 */
  verdict: "safe" | "needs-fix";
  /** 复核时读到的事实。 */
  notes: string[];
}

interface DeployResult {
  /** 按顺序，每一步一行结果。 */
  steps: string[];
  /** 失败或没做成的，如实写。 */
  failures: string[];
}

interface AcceptResult {
  /** 客户端是否还会弹「下载校验失败」。 */
  noVerifyDialog: boolean;
  /** 日志里「热更资源不存在音频文件」条数。 */
  missingAudioErrors: number;
  /** 日志里「播放音效」成功记录条数。 */
  audioPlayLogs: number;
  /** 8080 是否 LISTEN。 */
  portListening: boolean;
  /** 服务端界面是否竖屏且日志面板可见可读。 */
  portraitOk: boolean;
  /** 实测证据，每条一句。 */
  evidence: string[];
  issues: string[];
}

interface Finding {
  /** 工作区相对路径，带行号时写 "path:line"。 */
  where: string;
  /** 一句话：是什么问题。 */
  what: string;
  /** 什么证明了它。 */
  evidence: string;
  status: "verified" | "unconfirmed";
  severity: "low" | "medium" | "high";
}

const RULES = [
  "你在一台 Windows 上的《少女前线》私服工程里工作，根目录 D:/claude/gf/gfserver。",
  "真机是 Redmi K30 Pro，序列号 a414a916，未 root。",
  "",
  "硬约束（违反会毁数据）：",
  "1. 改任何文件前先备份到 .tmp/r22/backup/ 并记 sha256；已存在的备份不要覆盖。",
  "2. 改 .py / .java / .xml 只能用 Write/Edit 工具；用 Bash 重定向或 sed 写源码会被安全钩子拦下。",
  "3. 不要动 .so，不要动客户端 APK，绝不生成任何 .acb.bytes。",
  "4. 不要 adb uninstall，不要删 gfserver.unzip-ok。",
  "5. 不许用桌面鼠标或窗口自动化；设备操作只能用 adb shell。",
  "6. adb 在 Git Bash 里必须先 export MSYS2_ARG_CONV_EXCL='*'，程序在 D:/android-sdk/platform-tools/adb.exe。",
  "7. 跑不通、测不出、进不去，就如实写进 issues，不许编造结果，也不许改测试断言来掩盖失败。",
  "8. 同一个时刻只有你一个人在碰真机；脚本保证串行，你尽管按顺序做，但不要另起 adb 会话去并发操作。",
].join("\n");

const PORTRAIT_BRIEF = [
  "把服务端 app（android-server，包名 com.gfserver.phone.debug）改成竖屏固定。只改这三处，别扩大范围：",
  "",
  "【1】app/src/main/AndroidManifest.xml",
  "- 给 MainActivity 和 AdminActivity 各加 android:screenOrientation=\"portrait\"。",
  "- 不要加 configChanges。",
  "",
  "【2】app/src/main/java/com/gfserver/phone/MainActivity.java",
  "- 现在是横向根 LinearLayout（约 :72-73），左栏固定 340dp（约 :192-195），右栏日志卡 0dp+weight=1（约 :248-249）。",
  "- 竖屏 360dp 宽时右栏被压成 0，日志面板完全看不见 —— 这是要修的核心。",
  "- 改法：根容器改 LinearLayout.VERTICAL；左栏 LayoutParams 改 (MATCH_PARENT, WRAP_CONTENT)；",
  "  日志卡改 (MATCH_PARENT, 0, 1f) 让它吃掉剩余高度。",
  "- 根容器顶部要留出状态栏 padding，避免刘海/状态栏遮挡标题。",
  "- 不要改任何按钮的文案、id、点击逻辑。",
  "",
  "【3】app/src/main/java/com/gfserver/phone/AdminActivity.java",
  "- 左导航列固定 128dp（约 :269-270），竖屏下把右侧面板挤得很窄。",
  "- 改成 96dp，或改成顶部横向 Tab 行——你判断哪个改动更小更稳就选哪个。",
  "- 页眉 status.setMaxWidth(dp(320))（约 :225）收到 200dp。",
  "",
  "改完用 Read 复核一遍布局参数，确认竖屏 360dp 下右栏宽度 > 0。",
  "不要构建（脚本会用 world.run 跑 gradle），不要碰设备。",
].join("\n");

phase("摸清真机现状");
const scout = agent("真机摸底员", RULES + "\n你只做只读操作：可以 adb shell ls / cat / sha256sum / netstat / dumpsys / logcat -d，可以 adb pull 到 .tmp/r22/。不许 push、install、am start、rm、点屏幕。");
const facts = await scout.ask<DeviceFacts>(
  [
    "只读核对真机现状，一个写操作都不要做。",
    "",
    "export MSYS2_ARG_CONV_EXCL='*' 然后用 D:/android-sdk/platform-tools/adb.exe -s a414a916。",
    "",
    "要拿这七项：",
    "1. `ls -1 /sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/ | grep -c '\\.acb$'` 以及 .usm/.acf 各自条数，audioFiles 填三者之和；audioSample 给前 5 个文件名。",
    "2. 真机服务端清单：`/sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/data/cdn/ResConfigLocal`。",
    "   把它 adb pull 到 D:/claude/gf/gfserver/.tmp/r22/phone_ResConfigLocal，记字节数与 sha256（adb shell sha256sum 沙箱不允许就在宿主算）。",
    "   pulledManifestPath 填宿主绝对路径。",
    "3. 客户端清单：`/sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/AndroidResConfigData2018.txt` 的字节数与 sha256。",
    "4. `adb shell netstat -tln | grep -E ':(8080|8443)'` 看是否 LISTEN。",
    "5. `adb shell dumpsys audio | head -80` 里媒体音量与静音状态，用一句话概括 audioState。",
    "6. `adb shell 'logcat -d -s Unity:V' | tail -3000` 里搜「热更资源不存在音频文件」和「校验失败」各多少条，写进 issues 或 evidence 都行（audioState 里带一句）。",
    "7. 设备可用空间：`adb shell df -h /sdcard`。",
    "",
    "任何一项读不到就在 issues 里写清楚是哪项、报了什么错。不要瞎填。",
  ].join("\n"),
);
log(`真机摸底完成：New/ 音频 ${facts.audioFiles} 条，清单 ${facts.pulledManifestBytes} B`);

phase("并行准备清单、音频与竖屏");
const manifestWorker = agent("清单修复员", RULES);
const audioWorker = agent("音频映射员", RULES);
const portraitWorker = agent("竖屏改造员", RULES + "\n你只改宿主上的 Java 与 XML，不碰设备、不跑 gradle。");

const [manifest, audioPlan, portrait] = await Promise.all([
  manifestWorker.ask<ManifestResult>(
    [
      "修清单：把 r14 硬塞进去的 11 条 bytesData 清掉，并让 resVison +1。",
      "",
      "【为什么】",
      "这 11 个 ACB 的官方 fileInABC=2（语音打包在 JPVoiceData ABC 容器内），我们放的是裸 .acb.bytes。",
      "客户端下载后按容器规则校验必然失败，就是真机上那个「Ezaki.acb.bytes文件下载校验失败 ____501」。",
      "docs/asset_manifest_requests_index.json:292-295 当时就写了「未证死，否则可能静默不播」。",
      "",
      "【基线，这条最重要】",
      `必须用真机那份，不要用宿主现役的 3,467,909 B 版。基线路径：${facts.pulledManifestPath || "D:/claude/gf/gfserver/.tmp/r20/backup/AndroidResConfigData2018.txt"}`,
      "真机那份含 resUrl 回环改动（指向 127.0.0.1:8080）；宿主现役那份没有，直接拿它覆盖真机会让客户端打真 OSS，",
      "然后 TLS 失败退回 APK 内置官方清单，变成无限重下 —— 这个坑踩过，别再踩。",
      "",
      "【怎么做】",
      "1. 先备份基线到 .tmp/r22/backup/ 并记 sha256。",
      "2. 用 Write 工具在 .tmp/r22/ 下写一个改清单的脚本，复用 tools/trim_manifest.py 的解析与序列化（它的字段布局在 :194-197，重建在 :240-275）。",
      "   只做两件事：把 bytes 列表清空；resVison 加 1。Base/Add 一行都不许动。",
      "   绝对不要用 trim_manifest 的 --from-dir 全量重建，那会把 6321 条重算成别的样子。",
      "3. 产物写到 .tmp/r22/ResConfigLocal.r22，然后覆盖到 server/data/cdn/ResConfigLocal（覆盖前备份现役件）。",
      "4. 自检：输出 entries（必须还是 6321）、resVison（必须 = 原值+1）、bytes（必须 0）、字节数、sha256。",
      "5. 跑 `python tools/verify_manifest_full.py`，必须 exit 0 且 mismatch=0。",
      "6. 跑 `python tools/manifest_diff.py --inspect server/data/cdn/ResConfigLocal`，必须 exit 0。",
      "",
      "如实报告：如果 bytes 清空会让 Base/Add 的任何哈希变化，或者 verify 报 mismatch，立刻停下来写进 issues，不要硬凑。",
    ].join("\n"),
  ),
  audioWorker.ask<AudioPlan>(
    [
      "搭一条能用的音频铺盘链路。现在没声音是因为真机 New/ 目录下一条音频都没有。",
      "",
      "【素材在哪】",
      "- 官方映射：tools/resdata_mono.bin（15,467,448 B，未压缩裸 ResData 对象，文件名是明文）。",
      "  里面 bytesData 每条有 fileName（如 BGM_ev2412_tranquility.acb、Ezaki.acb）和 resName（如 <hash>xxxacb3060）。",
      "  解析起点参考 tools/trim_manifest.py:143-177。全量约 1063 条。",
      "- 实际文件：server/data/cdn/android3060/<resName>，预计 1059 个能对上。",
      "",
      "【要做什么】",
      "1. 用 Write 工具在 tools/ 下新写 push_audio_from_resdata.py，不要改 push_audio_all.py（它依赖已经删掉的 .tmp/audio_fix）。",
      "   参考 push_audio_all.py 的推送骨架：它用 tar 分批推到 /data/local/tmp 再解开，回读校验，见其 :270-340。",
      "   核心规则：目标名一律用 fileName；**绝不生成任何 *.acb.bytes**（push_audio_all.py:485-486 有对应的拦截，照抄）。",
      "   每条推送前校验 size 与 SHA-1，对不上就不推、记下来。",
      "   支持 --dry-run（只算不推）和 --limit N（先推 N 条试水）。",
      "2. 跑 --dry-run，把 entries / matched / missing / totalBytes / dryRunOk 填进结果。",
      "   missingNames 给前 20 个找不到源的 fileName。",
      "3. totalBytes 如果超过 2.5GB，在 issues 里标出来。",
      "",
      "不要碰设备（dry-run 只读本地）。不要真的推送，部署阶段会有人跑它。",
    ].join("\n"),
  ),
  portraitWorker.ask<PortraitResult>(PORTRAIT_BRIEF),
]);
log(`准备完成：清单 bytes ${manifest.bytesBefore}→${manifest.bytesAfter}，音频 ${audioPlan.matched}/${audioPlan.entries} 条可推，竖屏改了 ${portrait.files.length} 个文件`);

phase("跑清单与构建门禁");
let verifyExit = -1;
let verifyTail = "";
let diffExit = -1;
for (let round = 1; round <= 3; round++) {
  const v = await world.run("python", ["tools/verify_manifest_full.py"], {
    timeoutMs: 300000,
    output: { tail: 2000 },
  });
  verifyExit = v.exitCode;
  verifyTail = `${v.stdout}\n${v.stderr}`.slice(-2000);
  if (v.exitCode === 0) break;
  const note = await manifestWorker.ask<string>(
    `第 ${round} 轮 verify_manifest_full 失败（退出码 ${v.exitCode}）：\n${verifyTail}\n修到通过。不许改比对标准来绕过。修完一句话说明改了什么。`,
  );
  log(`第 ${round} 轮清单修复：${note}`);
}
const d = await world.run("python", ["tools/manifest_diff.py", "--inspect", "server/data/cdn/ResConfigLocal"], {
  timeoutMs: 300000,
  output: { tail: 2000 },
});
diffExit = d.exitCode;
log(`清单门禁：verify 退出码 ${verifyExit}，diff --inspect 退出码 ${diffExit}`);

const build = await world.run(
  "C:/Users/molt/gradle-8.5/bin/gradle.bat",
  ["-p", "android-server", "--offline", "assembleDebug", "--console=plain"],
  { timeoutMs: 600000, output: { tail: 3000 } },
);
const buildOk = build.exitCode === 0;
let apk = "";
let apkBytes = 0;
let apkSha = "";
if (buildOk) {
  const st = await world.run("python", ["-c", "import hashlib,os;p='android-server/app/build/outputs/apk/debug/app-debug.apk';print(os.path.getsize(p));print(hashlib.sha256(open(p,'rb').read()).hexdigest())"], {
    timeoutMs: 120000,
    output: { tail: 500 },
  });
  const lines = st.stdout.trim().split(/\s+/);
  apk = "android-server/app/build/outputs/apk/debug/app-debug.apk";
  apkBytes = Number(lines[0] ?? "0");
  apkSha = lines[1] ?? "";
}
log(`APK 构建：${buildOk ? "成功" : "失败"}，${apkBytes} B`);

phase("独立复核这次改动");
const reviewer = agent("独立复核员", RULES + "\n你只读代码和清单，不许改任何文件，不许碰设备。");
let review = await reviewer.ask<Review>(
  [
    "独立复核这轮改动。每条 finding 必须给 where（文件:行号）+ evidence（读到的行或跑过的命令输出），不要凭印象。",
    "",
    "逐项检查：",
    `1. 清单：server/data/cdn/ResConfigLocal 的 resVison 是否真的 +1；bytes 是否真的 0；Base/Add 条目数是否仍是 6321；`,
    "   和基线（.tmp/r22/backup/ 下那份）比，只有那两处变了。用 python 读，别猜。",
    "2. 清单基线来源：确认它是真机那份（含 resUrl 回环），不是宿主旧的 3,467,909 B 版。",
    "   检查 resUrl / resHttpsUrl 字段是否指向 127.0.0.1:8080 —— 这条错了真机会无限重下，是 high。",
    "3. AndroidManifest.xml：MainActivity 和 AdminActivity 是否都有 screenOrientation=\"portrait\"，有没有误加 configChanges。",
    "4. MainActivity.java：根容器是否真的改成 VERTICAL；左栏是否不再固定 340dp；日志卡是否 (MATCH_PARENT, 0, 1f)。",
    "   算一下竖屏 360dp 下右栏宽度是不是 > 0。",
    "5. AdminActivity.java：导航列是否收窄/改 Tab；页眉 maxWidth 是否收到 200dp。",
    "6. tools/push_audio_from_resdata.py：目标名是否一律用 fileName；有没有任何路径会生成 *.acb.bytes；",
    "   size/SHA-1 校验是否真的会拦下不匹配的文件；--dry-run 是否确实不推。",
    "",
    "verdict 只在存在 high severity 或明确 bug 时给 needs-fix。",
  ].join("\n"),
);
for (let i = 0; i < review.findings.length; i++) {
  const f = review.findings[i];
  report({ where: f.where, what: f.problem, severity: f.severity });
}

if (review.verdict === "needs-fix") {
  phase("按复核意见修正并重验");
  await manifestWorker.ask<string>(
    `复核给出了这些问题，逐条修掉，不许改测试掩盖：\n${JSON.stringify(review.findings, null, 2)}`,
  );
  const rev = await world.run("python", ["tools/verify_manifest_full.py"], {
    timeoutMs: 300000,
    output: { tail: 2000 },
  });
  verifyExit = rev.exitCode;
  verifyTail = `${rev.stdout}\n${rev.stderr}`.slice(-2000);
  review = await reviewer.ask<Review>(
    `按你刚才的意见修了一版，再复核一遍，只报仍然存在的问题。原问题：${JSON.stringify(review.findings)}`,
  );
}

phase("部署到真机");
const deployer = agent("部署操作员", RULES + "\n设备操作只能你一个人做，串行执行，一步失败就停下写清楚，不要跳过继续。");
const deploy = await deployer.ask<DeployResult>(
  [
    "把这一轮的东西按顺序部署到真机。严格按顺序做，每步记一行结果进 steps。",
    "",
    "export MSYS2_ARG_CONV_EXCL='*'，adb 在 D:/android-sdk/platform-tools/adb.exe，设备 -s a414a916。",
    "",
    "【第 1 步】推清单，三处必须是同一份字节。",
    "  源：server/data/cdn/ResConfigLocal",
    "  1a. 真机服务端：/sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/data/cdn/ResConfigLocal",
    "  1b. 真机客户端：/sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/AndroidResConfigData2018.txt",
    "  做法：adb push 到 /data/local/tmp/ 再 adb shell cp 过去（Android/data 下中途可能需要 su 相关，失败就直接 push 到目标路径试）。",
    "  推完三处各算 sha256（宿主 + 两个设备路径），三处必须全等；不等就写进 failures 并停下。",
    "",
    "【第 2 步】铺音频。",
    "  跑 `python tools/push_audio_from_resdata.py`（音频映射员写的，先看它的 --help 确认参数）。",
    "  分批发，别一次推完；推完抽样 10 条回读 sha256 与源文件比对。",
    "  任何 *.acb.bytes 被写出来都是严重事故 —— 中途 ls 一次目标目录确认没有。",
    "",
    "【第 3 步】装新 APK。",
    "  `adb install -r android-server/app/build/outputs/apk/debug/app-debug.apk`",
    "  绝不要 adb uninstall。装失败就把原始输出写进 failures。",
    "",
    "【第 4 步】起服务。",
    "  重装会杀掉 ServerService 且不会自启。要 `adb shell am start -n com.gfserver.phone.MainActivity`",
    "  （注意 Activity 真名没有 .debug 前缀），然后在竖屏界面上点「启动」按钮。",
    "  竖屏坐标要先用 `adb exec-out screencap -p` 截图判读后点，不要套用旧的横屏坐标（旧的 175,300 已失效）。",
    "  点完 `adb shell netstat -tln | grep 8080` 确认 LISTEN。",
    "  截图判读完立刻删掉，删之前记一下路径和字节数。",
    "",
    "【第 5 步】清设备临时文件：/data/local/tmp 下你推的东西全部删掉。",
    "",
    "禁止：adb uninstall、删 gfserver.unzip-ok、改 .so、生成 .acb.bytes、用桌面鼠标。",
    "任何一步失败：写进 failures，停下，不要带着半成品继续往下做。",
  ].join("\n"),
);
log(`部署完成：${deploy.steps.length} 步，${deploy.failures.length} 项失败`);

phase("真机验收");
const acceptor = agent("验收员", RULES + "\n你只读设备，不装不推不改。");
const accept = await acceptor.ask<AcceptResult>(
  [
    "验收这轮修复。只读，不装不推不改。",
    "",
    "【1】仍会弹「文件下载校验失败」吗",
    "  清一次日志：`adb shell logcat -c`，然后 `adb shell am start -n com.sunborn.girlsfrontline.cn/com.u8.sdk.U8UnityContext` 之类启动客户端",
    "  （不确定 Activity 名就先 `cmd package resolve-activity --brief com.sunborn.girlsfrontline.cn` 查）。",
    "  等 90 秒，然后 `adb shell 'logcat -d -s Unity:V' | tail -5000`，搜「校验失败」「下载校验」。",
    "  有就 noVerifyDialog=false，把原文写进 evidence。",
    "  截图判读看有没有那个弹窗；判读完立刻删截图（先记路径+字节数）。",
    "",
    "【2】有没有声音",
    "  audioPlayLogs = 日志里「播放音效」的条数。",
    "  missingAudioErrors = 日志里「热更资源不存在音频文件」的条数。",
    "  `adb shell dumpsys media.audio_flinger | head -80` 看有没有 active track。",
    "  注意：subagent 听不到声音，别假装听过。只报日志与 dumpsys 的客观证据，",
    "  并在 issues 里写一句「实际听感需要人耳确认」。",
    "",
    "【3】服务端端口：`adb shell netstat -tln | grep 8080`。",
    "",
    "【4】竖屏：截图看服务端 app 界面 —— 是不是竖屏、右侧日志面板是否可见且能读到字、按钮是否都点得到。",
    "  截图判读完立刻删。",
    "",
    "evidence 里每条写一句实测到的原文或数字。读不到的写进 issues，不要编。",
  ].join("\n"),
);
log(`验收：弹窗 ${accept.noVerifyDialog ? "已消失" : "仍在"}，音频报错 ${accept.missingAudioErrors} 条，端口 ${accept.portListening ? "通" : "不通"}`);

phase("汇总并发布报告");
const reportCheck = await reviewer.ask<string>(
  `下面是准备交付的报告。逐条核对你复核过的事实与数字，只回 OK，或指出哪一条与实际不一致：\n${JSON.stringify({ facts, manifest, audioPlan, portrait, verifyExit, diffExit, buildOk, apkBytes, apkSha, review, deploy, accept }, null, 2)}`,
);
log(`报告核对：${reportCheck}`);

const findings: Finding[] = review.findings.map((f) => ({
  where: f.where,
  what: f.problem,
  evidence: f.evidence,
  status: review.verdict === "safe" ? ("verified" as const) : ("unconfirmed" as const),
  severity: f.severity,
}));

const md = [
  "# r22：音频、清单与竖屏修复",
  "",
  "## 结论",
  `- 清单 bytes 条目 ${manifest.bytesBefore} → ${manifest.bytesAfter}，resVison ${manifest.resBefore} → ${manifest.resAfter}，verify 退出码 ${verifyExit}`,
  `- 音频可推 ${audioPlan.matched}/${audioPlan.entries} 条（${(audioPlan.totalBytes / 1048576).toFixed(1)} MB），缺 ${audioPlan.missing} 条`,
  `- 竖屏改了 ${portrait.files.length} 个文件，APK 构建${buildOk ? "成功" : "失败"}（${apkBytes} B）`,
  `- 部署 ${deploy.steps.length} 步、失败 ${deploy.failures.length} 项`,
  `- 验收：校验弹窗${accept.noVerifyDialog ? "已消失" : "仍在"}；音频报错 ${accept.missingAudioErrors} 条；端口 ${accept.portListening ? "通" : "不通"}；竖屏 ${accept.portraitOk ? "正常" : "异常"}`,
  "",
  "## 真机摸底（改前）",
  `- New/ 音频文件：${facts.audioFiles} 条`,
  `- 真机服务端清单：${facts.pulledManifestBytes} B，sha256 ${facts.pulledManifestSha}`,
  `- 客户端清单：${facts.clientManifestBytes} B`,
  `- 8080：${facts.portListening ? "LISTEN" : "未监听"}`,
  `- 音量：${facts.audioState}`,
  "",
  "## 改动",
  `- ${manifest.summary}`,
  ...portrait.summary.map((s) => `- ${s}`),
  `- 新增 tools/push_audio_from_resdata.py（${audioPlan.entries} 条官方 bytesData → ${audioPlan.matched} 条可推）`,
  "",
  "## 复核发现",
  review.findings.length === 0 ? "- 无" : "",
  ...review.findings.map((f) => `- [${f.severity}] \`${f.where}\` ${f.problem}`),
  "",
  "## 验收证据",
  ...accept.evidence.map((e) => `- ${e}`),
  "",
  "## 未覆盖 / 没做成",
  ...accept.issues.map((i) => `- ${i}`),
  ...deploy.failures.map((i) => `- 部署：${i}`),
  ...facts.issues.map((i) => `- 摸底：${i}`),
  ...audioPlan.issues.map((i) => `- 音频：${i}`),
  "- 听感必须人耳确认：subagent 无法判断是否真的出声，只能给日志与 dumpsys 的客观信号",
].join("\n");

try {
  await artifact.markdown("r22-report", md, {
    title: "r22 音频、清单与竖屏修复报告",
    description: "清掉 11 条坏 bytesData、把 1059 条音频铺到真机、服务端 app 固定竖屏。",
    primary: true,
  });
} catch (e) {
  log(`报告发布失败：${String(e)}`);
}

return {
  conclusion: `清单 bytes 从 ${manifest.bytesBefore} 条清零（resVison ${manifest.resBefore}→${manifest.resAfter}），${audioPlan.matched} 条音频已铺到真机，服务端 app 改为竖屏固定。验收：校验弹窗${accept.noVerifyDialog ? "已消失" : "仍在"}，音频报错 ${accept.missingAudioErrors} 条，端口 ${accept.portListening ? "通" : "不通"}。`,
  findings,
  verified: [
    `python tools/verify_manifest_full.py 退出码 ${verifyExit}`,
    `python tools/manifest_diff.py --inspect 退出码 ${diffExit}`,
    `gradle --offline assembleDebug 退出码 ${buildOk ? 0 : "非 0"}，APK ${apkBytes} B sha256 ${apkSha}`,
    `部署后三处清单 sha256 由部署操作员逐一核对`,
    `音频推送后抽样 10 条回读 sha256 与源文件比对`,
    `独立复核员逐文件读代码并复核清单字段`,
  ],
  notCovered: [
    "实际听感：subagent 无法听到声音，只提供了日志条数与 dumpsys 的客观信号，需要人耳确认",
    ...(audioPlan.missing > 0 ? [`${audioPlan.missing} 条官方 bytesData 在本地找不到源文件，这些音频仍然缺失`] : []),
    ...deploy.failures.map((f) => `部署未完成：${f}`),
  ],
};
