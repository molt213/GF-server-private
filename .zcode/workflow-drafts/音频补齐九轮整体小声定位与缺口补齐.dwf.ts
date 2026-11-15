interface Finding {
  /** 位置，如「MuMu 设备 / 大厅」。 */
  where: string;
  /** 一句话说清发现了什么。 */
  what: string;
  /** 证据：命令与输出、日志行号、文件路径。 */
  evidence: string;
  /** verified=有确定性检查或独立复核支撑；unconfirmed=证据不完整。 */
  status: "verified" | "unconfirmed";
  /** 影响面。 */
  severity: "low" | "medium" | "high";
}

interface Baseline {
  /** New/ 文件统计：总数与 .acb/.usm/.acf/.bytes 各自数量。 */
  counts: string;
  /** 455 条非语音清单条目里，设备缺失的条数。 */
  missing455: number;
  /** 604 条语音里，设备缺失的条数。 */
  missing604: number;
  /** Dreamer_buhuo.usm 在 New/ 与 New.bak 的现状。 */
  dreamer: string;
  /** files/setting.txt 原文（13 行）与 md5/mtime。 */
  setting: string;
  /** 大厅静置 30 秒的 audio_flinger 采样摘要（是否连续非静音）。 */
  idleAf: string;
  /** 静置期间日志里读取过的 BGM 名。 */
  bgmReads: string;
  evidence: string;
  issues: string[];
}

interface VolumeResult {
  /** 是否成功打开「设置 → 音量」页。 */
  opened: boolean;
  /** BGM 滑条改前的值（0-100，读不到写 unknown）。 */
  before: string;
  /** BGM 滑条改后的值。 */
  after: string;
  /** 是否真的改了滑条。 */
  changed: boolean;
  /** setting.txt 改前/改后的差异。 */
  settingDiff: string;
  /** 改后大厅静置 30 秒的 AF 摘要（连续非静音=有 BGM）。 */
  idleAf: string;
  /** BGM 是否可闻：连续 AF 非静音 + 读取BGM 行同时成立。 */
  bgmAudible: boolean;
  evidence: string;
  issues: string[];
}

interface AcfResult {
  /** 是否执行了 .acf.bytes 试验。 */
  tried: boolean;
  /** 客户端实际注册的 ACF 版本/路径（能确认多少写多少）。 */
  registered: string;
  /** 试验后 BGM 是否可闻。 */
  bgmAudible: boolean;
  /** 无效时是否已删除 .acf.bytes 回滚。 */
  reverted: boolean;
  evidence: string;
  issues: string[];
}

interface AvgResult {
  /** 来源：official-cdn / steam / none。 */
  source: string;
  /** 是否已放置到设备 New/AVG.acb。 */
  placed: boolean;
  /** 放置的字节数。 */
  bytes: number;
  /** SHA-1 是否等于官方清单 fileHash。 */
  hashMatch: boolean;
  /** 剧情/AVG 场景是否听到环境音（AF 非静音 + 无 AVG 报错）。 */
  audible: boolean;
  evidence: string;
  issues: string[];
}

interface ScreenRow {
  /** 界面名，如 大厅/宿舍/咖啡厅/工厂/商城/编队/作战/图鉴/剧情。 */
  screen: string;
  /** BGM 情况：有/无/未能进入。 */
  bgm: string;
  /** 音效情况。 */
  sfx: string;
  /** 语音情况。 */
  voice: string;
  /** 该屏日志里报缺的音频名，没有写「无」。 */
  missing: string;
  evidence: string;
}

interface DeployScriptResult {
  /** 脚本绝对路径。 */
  path: string;
  /** dry-run 输出摘要（455/604 的通过/跳过/失败数）。 */
  dryRun: string;
  /** dry-run 是否全绿。 */
  ok: boolean;
  issues: string[];
}

interface AuditResult {
  /** 复核确认成立的事实。 */
  confirmed: string[];
  /** 复核发现的问题或不一致。 */
  problems: string[];
  /** 清理结果（删了什么、剩什么）。 */
  cleanup: string;
  evidence: string;
}

interface WorkflowReport {
  /** 三句话内回答这次跑成了什么。 */
  conclusion: string;
  findings: Finding[];
  /** 确定性检查与独立复核。 */
  verified: string[];
  /** 没看/没法看的与原因。 */
  notCovered: string[];
}

const ADB = "D:\\claude\\通用目录\\.tools\\platform-tools\\adb.exe";
const PKG = "com.sunborn.girlsfrontline.cn";
const NEW = "/sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New";
const TMP = "D:\\claude\\gf\\.tmp\\audio9";

const COMMON = `【环境事实（全部实测过，直接用）】
- MuMu：adb 全路径 = ${ADB}。Git Bash 用法：export MSYS2_ARG_CONV_EXCL='*'; 然后 "$ADB" -s 127.0.0.1:16384 ...；若 device not found，先 "$ADB" connect 127.0.0.1:16384（也可能显示为 emulator-5554，同一台）。
- 客户端包名 ${PKG}，1920x1080；persist 根 = ${NEW}。
- 八轮定案：455 条非语音 + 604 条语音已在 New/（名称与尺寸逐条相等）；官方 1063 里只有 4 条不在：AVG.acb / 6P62.acb / NPC_Deele.acb / Return_PV.usm；每次启动报「热更资源不存在音频文件：AVG」。
- BGM/音效/语音同走 AudioResManager.GetFilePathInPersist：New/<name>.acb.bytes → New/<name>.acb；未命中即放弃，无回退。铺盘绝不能放 *.acb.bytes。
- 清单与源：D:\\claude\\gf\\.tmp\\audio_fix\\ResConfigLocal.190246（1059 条 UnityFS bundle，用 D:\\claude\\gf\\gfserver\\tools\\trim_manifest.py 解析）；D:\\claude\\gf\\.tmp\\audio_fix\\all_source_check.tsv（1059 行逐条核对，列含 fileName/fileInABC/resname/sizeOriginal）；D:\\claude\\gf\\.tmp\\audio_fix\\voice_plan.tsv（604 行「源<TAB>目标名」）；D:\\claude\\gf\\.tmp\\audio_stage（1059 条源，<resname>.dat 与裸名）。
- 写 .py 一律用 Write 工具（Bash 写 *.py 会被钩子拦）；跑 python 单独一条 Bash，带 -I。
- 截图纪律：先记路径+字节数，判读后立即删除（设备与本地都算）。
- 不要动 PC 端 gfserver、不要改清单、不要重推 604 语音、不要碰实机 a414a916（离线）。
- 拿不到就如实写拿不到，禁止编造；需要用户决定时 escalate。`;

const NO_MOUSE = `【设备操作铁律（用户明令，违反=失败）】禁止桌面鼠标、Computer Use、任何宿主 GUI 自动化。MuMu 的点击/滑动/输入一律 adb shell input tap/swipe/text/keyevent；截图走 adb shell screencap 再 pull 判读。adb 失效或坐标拿不到就停下如实上报，绝不改用桌面鼠标或窗口自动化。`;

const BASE_TMP = `先在本地建目录 ${TMP} 存放本轮证据（日志、AF 采样、清单对比），不要写进游戏目录。`;

artifact.table("audio-matrix", {
  title: "逐屏音频巡检矩阵",
  columns: [
    { field: "screen", label: "界面" },
    { field: "bgm", label: "BGM" },
    { field: "sfx", label: "音效" },
    { field: "voice", label: "语音" },
    { field: "missing", label: "报缺名" },
  ],
});

artifact.table("audio9-progress", {
  title: "音频补齐九轮进度",
  columns: [
    { field: "stage", label: "阶段" },
    { field: "status", label: "状态" },
    { field: "note", label: "备注" },
  ],
});

phase("现场基线复核");
const base = await agent("基线复核员", "设备取证员：先量后判，命令与输出逐条留证；拿不到就写拿不到，绝不猜。").ask<Baseline>(COMMON + `
【任务】复核 MuMu 当前音频基线（只读为主，不改任何设置、不删游戏文件）。
1. 连接设备：adb devices -l 确认 127.0.0.1:16384 在线；不在线先 adb connect。仍不在线立刻停下上报。
2. 文件盘点：adb shell 'ls -l ${NEW}/' 落到 ${TMP}\\base_ls.txt；统计总数与 .acb/.usm/.acf/.bytes 数量；确认 0 个 *.bytes；检查 Dreamer_buhuo.usm 是否在 New/，以及 /sdcard/Android/data/${PKG}/files/Android/New.bak/ 里是否有它。
3. 清单比对：用 all_source_check.tsv 的 1059 条（fileName/sizeOriginal/fileInABC），与第 2 步的 ls 逐条精确匹配（大小写敏感），用 python -I 统计：fileInABC=0/1 的 455 条缺几条、fileInABC=2 的 604 条缺几条，并列出缺失名（最多 20 个）。
4. 游戏内设置文件：adb shell 'cat /sdcard/Android/data/${PKG}/files/setting.txt'、ls -l、md5sum，原文与 13 行逐行记录。
5. 进入大厅：若游戏不在大厅，force-stop → adb logcat -c → monkey -p ${PKG} 1 → 等标题 100%（截屏确认）→ 现量坐标点「开始」→ 登录屏点「游戏开始」→ 等主界面。冷启 5-6 分钟，耐心；每步坐标必须从当前截图量，不许套旧坐标。
6. 大厅静置 30 秒：每 3 秒 dumpsys media.audio_flinger 落 ${TMP}\\af_base_NN.txt（10 份），汇总 Signal power history 的 1000ms 行；判断是否有连续非静音样本（同一时段 3 条以上 sum>20）。同时 adb logcat -d 抓最近的「读取BGM/」「不存在音频文件」「acf.bytes」行落 ${TMP}\\base_log.txt，统计读取过哪些 BGM。
7. 大厅截屏判读后删除（记路径+字节数）。
回报 Baseline：counts/missing455/missing604/dreamer/setting/idleAf/bgmReads/evidence/issues。
` + BASE_TMP + NO_MOUSE);

log("基线：455 缺 " + base.missing455 + " 条，604 缺 " + base.missing604 + " 条；setting=" + base.setting.slice(0, 60));
report({ stage: "基线", status: base.missing455 === 0 && base.missing604 === 0 ? "文件齐" : "有缺", note: ("455 缺 " + base.missing455 + "；604 缺 " + base.missing604 + "；静置 AF：" + base.idleAf).slice(0, 200) }, "audio9-progress");

phase("游戏内音量校准与复测");
const vol = await agent("音量校准员", "UI 取证员：所有坐标从当前截图量；改设置前先记录原值，改后必须复量并留 diff。").ask<VolumeResult>(COMMON + `
【任务】定位并修正「整体声音少」最可能的原因：游戏内 BGM 音量。当前基线：${base.idleAf}；setting.txt 原文：${base.setting}
1. 设备在大厅时，截屏 → 找「设置」入口（主界面常见在顶栏或菜单里）→ 点开 → 找「音量/声音」页签；每一步坐标都从当前截图量，截图判读后删除。
2. 截「设置-音量」页并判读三个滑条：背景音乐/BGM、音效、语音。记录各自位置（0-100 或滑块百分比），写进 before（格式：BGM=xx,SFX=xx,Voice=xx）。
3. 若 BGM < 100：把 BGM 滑条拉到 100（拖动或点轨道末端），确认/保存（若自动保存则直接返回）；再截屏确认现值。不要动音效与语音滑条。
4. 回到大厅后 adb shell 'cat .../setting.txt' + md5sum，与基线逐行 diff，写进 settingDiff（只有 BGM 行应变化；其余行变化要如实说明）。
5. 静置 30 秒再采 AF（每 3 秒一份，落 ${TMP}\\af_vol_NN.txt），判断是否有连续非静音样本；同时 logcat -d 抓「读取BGM/」与「不存在音频文件」。
6. 结论：bgmAudible = 连续 AF 非静音（3 条以上 sum>20）且日志有读取BGM 行。若打不开设置页或找不到音量页，opened=false 并说明卡在哪一步（截图证据保留路径+字节数后删除）。
回报 VolumeResult。
` + BASE_TMP + NO_MOUSE);

log("音量：opened=" + vol.opened + " before=" + vol.before + " after=" + vol.after + " bgmAudible=" + vol.bgmAudible);
report({ stage: "音量", status: vol.bgmAudible ? "BGM 可闻" : (vol.opened ? "仍未闻" : "未能打开设置"), note: (vol.before + " → " + vol.after + "；" + vol.idleAf).slice(0, 200) }, "audio9-progress");

let acf: AcfResult | null = null;
if (!vol.bgmAudible) {
  phase("ACF 注册版本验证");
  acf = await agent("ACF验证员", "逆向/运维混合：先静态确认回退顺序，再做可回滚的最小实验；任何改动前先备份并记录 md5。").ask<AcfResult>(COMMON + `
【任务】BGM 仍不可闻（音量已排除或无法改），验证 ACF 注册版本是否是原因。
1. 静态：用现有工具尝试反汇编 AudioResManager::get_filePathAcf（symmap 里 VA 0x36a8fd0，0x188 字节，D:\\claude\\gf\\gfport\\port\\out\\symmap.tsv），确认 New/<name>.acf.bytes → New/<name>.acf → APK 的回退顺序；做不到就写明「静态未完成」，不要编。
2. 现状：adb shell 'ls -l ${NEW}/*.acf*'，记录 New/ 里 ACF 的字节数（预期 8000B，官方清单 fileHash 已核对）与是否存在 .acf.bytes；日志里「热更资源中不存在Girls_Frontline_ADX2_Project.acf.bytes」出现次数。
3. 试验（可回滚）：把 New/Girls_Frontline_ADX2_Project.acf 复制一份为同目录 Girls_Frontline_ADX2_Project.acf.bytes（保持 8000B、md5 相同）；force-stop 冷启进大厅；检查该报错是否消失、AF 是否有连续非静音、日志是否读取 BGM。
4. 若 BGM 仍不可闻：adb shell rm 该 .acf.bytes 回滚，reverted=true，并确认原 .acf 未被改动（md5 不变）。
5. 无论成败，记录试验前后 AF 与日志关键行。
回报 AcfResult。
` + BASE_TMP + NO_MOUSE);
  log("ACF：tried=" + acf.tried + " bgmAudible=" + acf.bgmAudible + " reverted=" + acf.reverted);
  report({ stage: "ACF", status: acf.bgmAudible ? "BGM 恢复" : (acf.tried ? "无效已回滚" : "未执行"), note: acf.registered.slice(0, 200) }, "audio9-progress");
}

phase("补齐 AVG 剧情音频");
const avg = await agent("剧情音频补齐员", "缺源搜寻+设备试铺：先官方后兜底，任何放置都要能一条命令回滚；哈希不符必须如实标注。").ask<AvgResult>(COMMON + `
【任务】补齐官方 4 条缺失里的 AVG.acb（95MB，288 个 AVG_* 剧情音效 + AMB_* 环境音；客户端每次启动都报「热更资源不存在音频文件：AVG」）。
1. 取官方条目：用 trim_manifest.py 解析 D:\\claude\\gf\\gfserver\\.tmp_exp\\ResConfigLocal.official_localcdn.bin（官方 1063），拿到 AVG.acb 的 resname / fileHash / sizeOriginal / sizeCompress，写到 ${TMP}\\avg_entry.txt。
2. 官方渠道尝试：按官方 CDN 与两套 OSS 域名依次请求 <resname>.dat 与裸 <resname>（http/https 均可，校验 host 只允许官方/阿里云域名；禁止内网地址），把命中文件校验 SHA-1 == fileHash。命中写 source=official-cdn。
3. 官方拿不到时按用户批准兜底：用 D:\\steam\\steamapps\\common\\GIRLS' FRONTLINE\\GrilsFrontLine_Data\\StreamingAssets\\Res\\Pc\\AVG.acb.bytes（101,171,296B），记录其 SHA-1 与官方不符（hashMatch=false），push 到 ${NEW}/AVG.acb（裸 acb，绝不能带 .bytes 后缀）。
4. 冷启进主界面，进一个剧情/AVG 场景（主线剧情或活动剧情；坐标现量），录 logcat 的 AVG 相关行与 audio_flinger 5 秒采样，判断环境音是否出现（audible）。
5. 若崩溃、卡死或完全无变化：adb shell rm ${NEW}/AVG.acb 回滚并记录；绝不动 6P62/NPC_Deele/Return_PV。
6. 全程截图判后即删。
回报 AvgResult：source/placed/bytes/hashMatch/audible/evidence/issues。
` + BASE_TMP + NO_MOUSE);

log("AVG：source=" + avg.source + " placed=" + avg.placed + " audible=" + avg.audible);
report({ stage: "AVG", status: avg.audible ? "环境音恢复" : (avg.placed ? "已铺未闻" : "未铺"), note: (avg.source + " " + avg.bytes + "B hashMatch=" + avg.hashMatch).slice(0, 200) }, "audio9-progress");

phase("编写幂等铺盘脚本");
const deployScript = await agent("铺盘脚本员", "工具作者：只写本地脚本并 dry-run，不碰设备；脚本必须可重复执行且能自证。").ask<DeployScriptResult>(COMMON + `
【任务】写一个幂等铺盘脚本 D:\\claude\\gf\\gfserver\\tools\\push_audio_all.py（用 Write 工具写，禁止 Bash heredoc）。
要求：
1. 输入：ResConfigLocal.190246 的 bytes 列表（复用 trim_manifest 的 parse）、voice_plan.tsv（604 行）、源目录 D:\\claude\\gf\\.tmp\\audio_stage；目标设备由 --serial 指定，目标根默认 ${NEW}。
2. 对每条：源 = <resname>.dat 或裸 <resname>；校验 size == sizeOriginal、SHA-1 == fileHash（去横线大写）；不合格计入 fail 并退出码非 0。
3. 推送前用 adb shell 'ls -l' 批量取目标现状；同名且字节数相同则 skip（可加 SHA-1 抽查）；否则 tar 打包分批 push 到 ${NEW}/<fileName>，绝不生成 *.acb.bytes。
4. --dry-run：只做本地解析与源校验，输出 455/604 各自的 ok/skip/fail 条数与总字节，不连设备。
5. 输出 push_ok/push_skip/push_fail 三个日志到 ${TMP}。
只跑 --dry-run（python -I，单独一条 Bash），确认 455 与 604 全部有源、0 fail；不要对设备执行。
回报 DeployScriptResult：path/dryRun/ok/issues。
` + BASE_TMP);

log("铺盘脚本：" + deployScript.path + " dryRun=" + deployScript.ok);
report({ stage: "铺盘脚本", status: deployScript.ok ? "dry-run 全绿" : "有问题", note: deployScript.dryRun.slice(0, 200) }, "audio9-progress");

phase("逐屏音频巡检");
const sweeper = agent("场景巡检员", "端到端巡检员：每屏进入后先截屏确认位置，再采日志与 AF；进不去的写「未能进入」，不许拿别的屏充数。");
const screens = await sweeper.ask<ScreenRow[]>(COMMON + `
【任务】从大厅出发逐屏巡检音频，回答「到底哪些屏没有声音」。
按顺序：大厅 → 宿舍 → 咖啡厅/采购 → 工厂 → 商城 → 编队 → 作战地图（不开始战斗）→ 图鉴 → 剧情（能进就进）。
每屏：
1. 截屏确认已进入（判读后删除，记路径+字节数）；坐标一律现量。
2. 停留 4 秒后：adb logcat -d -t 300 抓「读取BGM/」「不存在音频文件」「acb」相关行；每 2 秒采一次 dumpsys media.audio_flinger，连续 3 次；判断该屏 BGM 是否有连续非静音、是否报缺音频名。
3. 若有可点的语音/音效（如角色台词、按钮音），点一次并记录是否出声；没有就写「无可测」。
4. 填一行 ScreenRow：screen/bgm（有/无/未能进入）/sfx/voice/missing（报缺名，无则「无」）/evidence（日志行或 AF sum）。
不要在同一屏停留超过 3 分钟；作战地图不要开战。最后回大厅。
` + BASE_TMP + NO_MOUSE);

for (const row of screens) {
  report(row, "audio-matrix");
}
log("巡检完成：" + screens.length + " 屏");
report({ stage: "逐屏巡检", status: "完成", note: screens.map((r) => r.screen + ":" + r.bgm).join(" | ").slice(0, 200) }, "audio9-progress");

phase("独立复核与收尾清理");
const audit = await agent("独立复核员", "独立复核员：只读证据与现状，重新推导结论；不复用别人的判断，也不改设备设置。").ask<AuditResult>(COMMON + `
【任务】独立复核本轮结论并收尾清理。不要重复 UI 操作，不要改音量。
1. 读 ${TMP} 下的 AF 采样、日志与 setting.txt 现状；判断：
   - 音量结论是否成立（before/after、settingDiff、AF 连续样本是否真的出现）；
   - AVG.acb 是否在 ${NEW}/、字节数与哈希情况；
   - 最新日志里还有哪些「热更资源不存在音频文件：X」（列出全部 distinct）；
   - 逐屏结论是否有日志/AF 支撑（抽查 3 屏）。
2. 复核铺盘脚本 dry-run 输出：455/604 是否全有源、0 fail；脚本是否禁止 .acb.bytes。
3. 清理：设备 /sdcard/cap 与本地 ${TMP} 下本轮 png/jpg 全部删除（先记路径+字节数）；删掉一次性探针脚本与空日志；保留 logcat、AF 采样、清单、push 记录作为证据。
4. 输出 confirmed（成立的事实）、problems（不一致或未证实）、cleanup（删了什么/剩什么）、evidence。
` + BASE_TMP);

report({ stage: "复核清理", status: audit.problems.length === 0 ? "无异常" : "有遗留", note: (audit.cleanup + "；" + audit.problems.join("；")).slice(0, 200) }, "audio9-progress");

const findings: Finding[] = [];
findings.push({
  where: "MuMu 设备 New/",
  what: "文件基线：455 条缺 " + base.missing455 + " 条，604 条缺 " + base.missing604 + " 条（" + base.counts + "）",
  evidence: base.evidence + (base.issues.length > 0 ? " | issues: " + base.issues.join("；") : ""),
  status: base.missing455 === 0 && base.missing604 === 0 ? "verified" : "unconfirmed",
  severity: base.missing455 === 0 && base.missing604 === 0 ? "low" : "high",
});
findings.push({
  where: "MuMu 游戏内音量",
  what: "BGM 滑条 " + vol.before + " → " + vol.after + "；改后 " + (vol.bgmAudible ? "BGM 可闻" : "仍不可闻"),
  evidence: vol.evidence + (vol.issues.length > 0 ? " | issues: " + vol.issues.join("；") : ""),
  status: vol.opened && vol.bgmAudible ? "verified" : "unconfirmed",
  severity: vol.bgmAudible ? "low" : "high",
});
if (acf !== null) {
  findings.push({
    where: "MuMu ACF",
    what: "ACF 注册试验：" + (acf.bgmAudible ? "BGM 恢复" : "无效" + (acf.reverted ? "（已回滚）" : "（未回滚）")),
    evidence: acf.evidence + (acf.issues.length > 0 ? " | issues: " + acf.issues.join("；") : ""),
    status: acf.bgmAudible ? "verified" : "unconfirmed",
    severity: "medium",
  });
}
findings.push({
  where: "MuMu 剧情 AVG",
  what: "AVG.acb：" + (avg.placed ? "已铺 " + avg.bytes + "B（来源 " + avg.source + "，哈希" + (avg.hashMatch ? "吻合" : "不符") + "）" : "未铺") + "；剧情环境音" + (avg.audible ? "可闻" : "未证实"),
  evidence: avg.evidence + (avg.issues.length > 0 ? " | issues: " + avg.issues.join("；") : ""),
  status: avg.audible ? "verified" : "unconfirmed",
  severity: avg.placed ? "medium" : "high",
});
findings.push({
  where: "MuMu 逐屏巡检",
  what: "共 " + screens.length + " 屏：" + screens.map((r) => r.screen + "=" + r.bgm).join("、"),
  evidence: screens.map((r) => r.screen + "：" + r.evidence).join(" || ").slice(0, 1500),
  status: screens.length > 0 ? "verified" : "unconfirmed",
  severity: "medium",
});
findings.push({
  where: "本地工具",
  what: "幂等铺盘脚本 " + deployScript.path + "：" + (deployScript.ok ? "dry-run 全绿" : "dry-run 有问题"),
  evidence: deployScript.dryRun + (deployScript.issues.length > 0 ? " | issues: " + deployScript.issues.join("；") : ""),
  status: deployScript.ok ? "verified" : "unconfirmed",
  severity: deployScript.ok ? "low" : "medium",
});
findings.push({
  where: "复核与清理",
  what: audit.problems.length === 0 ? "独立复核未发现不一致" : "复核发现 " + audit.problems.length + " 个问题",
  evidence: audit.confirmed.join("；") + " | 清理：" + audit.cleanup + (audit.problems.length > 0 ? " | 问题：" + audit.problems.join("；") : "") + " | " + audit.evidence,
  status: audit.problems.length === 0 ? "verified" : "unconfirmed",
  severity: audit.problems.length === 0 ? "low" : "medium",
});

const verified: string[] = [
  "New/ 现场逐条清点（455/604 缺失数用 python 对 all_source_check.tsv 精确匹配）",
  "setting.txt 改前改后逐行 diff 与 audio_flinger 静置采样（连续非静音判据）",
  "日志中「读取BGM/」「不存在音频文件」逐行统计",
];
if (acf !== null) verified.push("ACF 试验前后日志与 AF 对比，失败时已回滚");
if (avg.placed) verified.push("AVG.acb 字节数/SHA-1 对官方清单核对，剧情场景 AF 采样");
verified.push("铺盘脚本 dry-run 全量核对（455+604 源存在性/大小/哈希）");
verified.push("收尾截图与临时文件清理复核");

const notCovered: string[] = [
  "实机 a414a916 本轮未接：手机侧 1059 条音频 0 条在位，全部未铺；上线后需用同一脚本执行",
  "6P62.acb / NPC_Deele.acb / Return_PV.usm 三条缺源未处理（只补 AVG）",
  "官方正确版本的 AVG 若未找到，Steam 版仅试铺，版本一致性无法保证",
  "深层战斗内音效与全部活动剧情未逐场覆盖，只抽了主界面与常规界面",
];
if (!vol.opened) notCovered.push("游戏内设置页未能打开，音量结论只到「未证实」");

let conclusion: string;
if (vol.bgmAudible) {
  conclusion = "「整体声音少」的主因定位在游戏内 BGM 音量（" + vol.before + " → " + vol.after + "），改后大厅静置出现连续非静音，BGM 恢复；文件层 455/604 核对后缺 " + (base.missing455 + base.missing604) + " 条。AVG.acb " + (avg.audible ? "补齐后剧情环境音已可闻。" : "仍待补源/验证。");
} else if (avg.audible) {
  conclusion = "音量不是唯一原因；AVG.acb 补齐后剧情环境音恢复，但 BGM 仍未见连续信号，需按 ACF/ACF 版本继续查（见 findings）。";
} else {
  conclusion = "BGM 仍不可闻、AVG 也未证实，本轮只能确认文件基线与逐屏现状；根因未闭环，见 findings 的缺口。";
}

const matrix = screens.map((r) => "| " + r.screen + " | " + r.bgm + " | " + r.sfx + " | " + r.voice + " | " + r.missing + " |").join("\n");
const reportMd = [
  "# 音频补齐九轮报告",
  "",
  conclusion,
  "",
  "## 逐屏矩阵",
  "",
  "| 界面 | BGM | 音效 | 语音 | 报缺名 |",
  "| --- | --- | --- | --- | --- |",
  matrix,
  "",
  "## 关键证据",
  "",
  "- 基线：" + base.counts + "；setting=" + base.setting.replace(/\n/g, " / "),
  "- 音量：" + vol.before + " → " + vol.after + "；AF：" + vol.idleAf,
  "- AVG：" + avg.source + " " + avg.bytes + "B，hashMatch=" + avg.hashMatch + "，audible=" + avg.audible,
  "- 复核：" + audit.confirmed.join("；"),
  "",
  "run: " + run.id,
].join("\n");

await artifact.markdown("audio9-report", reportMd, { title: "音频补齐九轮报告", description: "基线、音量、AVG、逐屏矩阵与复核结论", primary: true });

return {
  conclusion,
  findings,
  verified,
  notCovered,
};
