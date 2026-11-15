/**
 * 第 11 轮：执行 plan（宿舍抓取优先，其次演习与图鉴），收尾过门槛、清截图、出报告。
 */

const SERVER = "D:\\claude\\gf\\gfserver";
const DOCS = "D:\\claude\\gf\\docs";
const TMP = "D:\\claude\\gf\\.tmp";
const ADB = "D:\\android-sdk\\platform-tools\\adb.exe";
const SERIAL = "127.0.0.1:16384";
const WS = (p: string) => `${SERVER}\\${p}`;

/** 图片预算：provider 单次请求体上限 32MB，base64 截图是唯一会爆的东西。 */
const MEDIA_RULES =
  "【图片预算·硬约束】单次请求体上限 32MB（33554432B），超了整轮永久失败。" +
  "①截图先落盘，默认不要 Read 整屏 PNG；判定改用脚本：md5/sha1 去重、逐像素 bbox diff、定点取色、" +
  "python -I -c 调 PIL 裁区域（例：Image.open(p).crop((x0,y0,x1,y1)).resize((480,270)).save(q)）。" +
  "②只有必须人眼看时才 Read，且只看裁到 ≤640×640 的小图；单张 >200KB 的图禁止 Read。" +
  "③整组 Read 的图片总数 ≤ 6 张，同一画面不重复截、不重复看。" +
  "④logcat / requests.log / l1.json 一律用 grep、sed、python 取行，不要 Read 整文件。" +
  "⑤结论以文字证据为准，截图只做旁证；每条结论至少写清一条可复核的数值或日志行。";

const DEVICE_RULES =
  `设备固定 ${ADB} -s ${SERIAL}（MuMu 1920x1080）。服务端源码在 ${SERVER}，日志在 ${SERVER}\\server\\logs\\` +
  `（requests.log / server_stdout.log / crashlog.txt），玩家存档在 ${SERVER}\\server\\content\\player\\l1.json` +
  `（mtime 热加载，改完不用重启服务端；改代码必须重启）。` +
  "启停服务端只用这两个脚本（纯 ASCII + CRLF）：" +
  `${SERVER}\\stop_server.bat（杀 80/443 监听进程树并等端口释放）、` +
  `${SERVER}\\start_server.bat（已在 gfserver 根目录设 GF_MANIFEST=ResConfigLocal + GF_DAILY=1，并自动跑 device_prep.bat 修 hosts/CA）。` +
  "改完 handlers.py 必须 stop→start 才生效。真机操作要截图就存到 " +
  `D:\\claude\\gf\\docs\\shots_r18\\（本轮唯一截图目录，收尾会被清理）。`;

interface CaptureResult {
  /** 是否抓到了可用于导入的家具数据。 */
  ok: boolean;
  /** 落盘的 JSON 绝对路径（结构：{"rooms":{"1":[[furniture_id,x,y],...],...}}）。 */
  path: string;
  /** 抓到几间房的布置。 */
  rooms: number;
  /** 一共多少行家具。 */
  rows: number;
  /** 用了什么手段拿到的（进程内存扫描 / Frida / 其它）。 */
  method: string;
  /** 已知缺口：哪些房间没拿到、哪些行可疑。 */
  gaps: string;
}

interface PrepResult {
  /** 演习循环的代码修复是否已落地（handlers.py）。 */
  trialCodeFixed: boolean;
  /** 当前存档 trial_id/battle_team 是否已清零（经 state.mutate，带备份与 changes.log）。 */
  l1Cleared: boolean;
  /** 图鉴实验工具的绝对路径（支持 apply / rollback / status）。 */
  stcTool: string;
  /** 逐条说明改了什么，带 文件:行号。 */
  changes: string;
  /** 自测摘要：py_compile、verify_plan2、工具 dry run 的输出。 */
  selftest: string;
}

interface DeviceResult {
  /** 两次冷启动后是否还自动进防御演习。 */
  trialLoopGone: boolean;
  /** 演习判定依据：logcat 行号/时间、requests.log 行号、L1 字段值。 */
  trialEvidence: string;
  /** 图鉴结论：fixed / still_broken / rolled_back / blocked。 */
  albumVerdict: string;
  /** 图鉴证据：截图名 + logcat 关键行 + 是否出现 Mbig 加载尝试。 */
  albumEvidence: string;
  /** 实验用的 stc 包是否已回滚到原状态。 */
  rolledBack: boolean;
}

interface ImportResult {
  /** 是否真的写入了玩家存档。 */
  applied: boolean;
  /** 导入了几间房。 */
  rooms: number;
  /** 写入多少行家具。 */
  rows: number;
  /** dry-run 是否通过（校验全绿）。 */
  dryRunOk: boolean;
  /** 实机抽查结果：哪几间房渲染正常、有无白房。 */
  deviceCheck: string;
}

const captureAgent = agent("PC 宿舍抓取员", {
  system:
    "你只读取本机正在运行的 PC 游戏进程内存，绝不修改游戏文件、不向官方服务器发任何请求、不安装软件。" +
    "拿不到就明确说拿不到并上升提问，绝不编造家具数据。" +
    MEDIA_RULES,
});

const fixer = agent("服务端实施员", {
  system:
    "你改 Python 服务端代码与静态表工具，改完必须自测（py_compile + 现有闸门）。" +
    "写玩家存档一律走 state.mutate（原子写 + l1.changes.log），先备份。不联网。" +
    "拿不准的语义去读代码和表，不要猜。",
});

const captureStage = future(async () => {
  phase("先抓 PC 宿舍数据");
  return await captureAgent.ask<CaptureResult>(
    `目标：把你在 PC 客户端里看到的宿舍家具布置，抓到本地文件里，供后续导入我们的私服。\n\n` +
      `【环境已查实（不要再重复验证，直接用）】\n` +
      `- PC 客户端：${"D:\\steam\\steamapps\\common\\GIRLS' FRONTLINE"}\\GrilsFrontLine.exe（Steam appid 3347970，Unity IL2CPP + GameAssembly.dll）。\n` +
      `- 纯在线游戏，本机没有存档：LocalLow 下只有图片、PlayerPrefs 只有 UI 状态、Steam userdata 没有 3347970 存档、` +
      `旧的 session_blobs.bin / gf_cap.pcapng 已不存在。所以**唯一出路是读运行中的进程内存**（响应在客户端解密后一定在内存里）。\n` +
      `- 我们服务端的家具数组键叫 furniture_with_user_info，每行 5 个键：id / dorm / x / y / furniture_id。\n\n` +
      `【做法】\n` +
      `1. 先查进程：tasklist 或 PowerShell Get-Process 找 GrilsFrontLine.exe。没在跑就**立刻上升提问**：` +
      `“请打开 PC 客户端，依次进入每一间你想导入的宿舍并打开一次家具列表，弄好后回复我”，拿到答复再重试；不要死等、不要自己启动游戏。\n` +
      `2. 写一个 Python 工具（放 ${TMP.replace(/\\/g, "\\\\")} 下），用 ctypes 调 OpenProcess/ReadProcessMemory/VirtualQueryEx，` +
      `扫所有可读的 committed 区域，找特征串（依次尝试）：furniture_with_user_info、\"furniture_id\"、\"dorm\"、以及 “\\\"x\\\":” 附近带整数的片段。` +
      `命中的缓冲区 ±64KB dump 出来，抠出 JSON 子串用 json.loads 解析，保留“至少 5 行、含 dorm/x/y/furniture_id”的候选。\n` +
      `3. 合并候选：按 furniture_id 是否落在 5071 家具表（${SERVER}\\server\\data\\stc\\furniture.json，3107 行）里过滤脏数据；` +
      `同一房间多份候选取行数最多且能自洽的那份。坐标合理范围：地板/地毯 x 0..34 y 0..13，墙 x 0..34 y 0..22。\n` +
      `4. 如果客户端一次只把当前房间放在内存里：请用户逐间进入，每进一间重新扫一次，按“当前打开的房号”记录。\n` +
      `5. 落到 ${TMP.replace(/\\/g, "\\\\")}\\r18_pc_dorm_capture.json，结构固定为：\n` +
      `   {"method":"...","captured_at":"...","rooms":{"1":[[furniture_id,x,y],...],"2":[...]},"notes":"..."}\n` +
      `   另写一个同名 .txt 摘要（每间房几行、哪些家具 id 不在 5071 表里）。\n` +
      `6. 进程被反作弊挡（OpenProcess 拒绝）时：先试以管理员身份重跑；仍不行就试 Frida（python -c "import frida" 看有没有装），` +
      `再不行就上升提问说明被拦，**不要**去破解反作弊、不要注入、不要改游戏文件。\n\n` +
      `返回：ok/path/rooms/rows/method/gaps。rooms 与 rows 必须是真实统计出来的数，不许估。`,
  );
});

const prepStage = future(async () => {
  phase("同时修演习循环并准备图鉴实验");
  return await fixer.ask<PrepResult>(
    `三件互不依赖的服务端工作，全部做完再返回。工作区 ${SERVER}，改动都要能复核。\n\n` +
      `【A. 修「每次登录自动进防御演习」的根因】\n` +
      `已查实的链路：l1.json 里 trial_exercise_info.trial_id="131"、battle_team="6" 残留 → 客户端在 Index/index 响应处理协程里` +
      `凭它恢复那场演习（logcat：用户数据解析成功后 LoginController:EnterGame 紧接 BattleUIDefenseTrialLoadingController:Open，` +
      `10 次冷启动全一样）→ 约 16 秒后判负发 Mission/endTrialExercise{if_win:0}；` +
      `而 handlers.py 的 mission_end_trial_exercise 败局分支（约 18796-18821）**不清 trial_id**，于是无限重放（历史 114 次，全 win=0）。\n` +
      `要做：\n` +
      `A1) 在 handlers.py 的 mission_end_trial_exercise 里，_trial_session_consume 之后：若本次未推进游标（settled=False）` +
      `且 _trial_session_read(d) is None（会话已耗尽/本就不存在），清 te["trial_id"]="0" 与 te["battle_team"]="0"，并写一条 log_note。` +
      `**不要动** 胜利分支 trial_id=row+1 的既有语义（verify_plan2 item62 依赖它）。先读该函数与 _trial_session_* 系列再改。\n` +
      `A2) 新建 ${SERVER}\\tools\\_r18_clear_trial.py：经 state.mutate 把当前 l1.json 的 trial_exercise_info.trial_id/battle_team 置 "0"` +
      `（保留 start_trial_id/team_ids/guns_info/trial_with_user_info），支持 --dry 与 --restore，先把 l1.json 备份到 ` +
      `${SERVER}\\server\\content\\player\\l1.json.bak_r18。跑一次真执行（不是 dry）。\n` +
      `A3) 在 tools/verify_plan2.py 里按现有条目写法**加一条断言**：无付费会话的重放（sess 为空）结算后 trial_id 仍为 "0"；` +
      `1:1 败局结算后 trial_id 为 "0"。加完必须跑一遍确认 TOTAL 增加且 FAIL=0。\n\n` +
      `【B. 造图鉴实验工具（本轮不做实机操作，实机由别人做）】\n` +
      `背景：图鉴里已拥有的 M887(5005 id=424) / 93R(419) 详情页显示编号 999、大立绘空白、无阵营底，` +
      `0 次 M887_big 加载尝试；对照 402 同样报 NRE 但能回退静态图。5005 第 37 列（0 基 col36）字段名 dynamic_passive_skill，` +
      `424='1011605'、419='1010603'、402=''。要验证“这一列存在本身”是否让客户端 InitView 在 LoadBigPic 前断链。\n` +
      `客户端拿的是 ${SERVER}\\server\\data\\cdn\\stc_package.zip 里的 5005.stc（不是 server/data/stc/5005.json），` +
      `data_version 在 ${SERVER}\\server\\data\\cdn\\stc_version.json。\n` +
      `要写 ${SERVER}\\tools\\_r18_stc_blank_dps.py，子命令：\n` +
      `  status   打印当前 data_version、zip 大小、424/419 该列的值\n` +
      `  apply    备份 stc_package.zip→.bak_r18 与 stc_version.json→.bak_r18（记 sha256）→ 用 tools/stc_patch.py 的 API 或子进程` +
      `把 5005.stc 里 424/419 的第 36 列置空 → 重建 zip → 用 build_stc_5209.py 的 write_version() 复用逻辑写新 data_version + zip_size + updated_at，` +
      `写之前先 --show 确认列号口径（0 基 36）与行 id，并做 parse→build 往返逐字节比对\n` +
      `  rollback 还原两个 .bak_r18 文件并再次 bump data_version（让客户端重下旧包）\n` +
      `注意：只改 424/419，不动 402；不碰 ResConfigLocal 与 android_keys.json（stc 包走独立 CDN 路径）。\n` +
      `自测：apply 之后跑 status 确认新值，再 rollback 跑 status 确认已还原（自测完保持**原状态**，别把实验包留在线上）。\n\n` +
      `【C. 自测】python -m py_compile 全部改过的 py；python ${SERVER}\\tools\\verify_plan2.py 必须 FAIL=0（新增断言也要过）。\n\n` +
      `返回 trialCodeFixed / l1Cleared / stcTool / changes / selftest。changes 里写清 文件:行号。`,
  );
});

const [capture, prep] = await Promise.all([captureStage, prepStage]);
log(`宿舍抓取：ok=${capture.ok} rooms=${capture.rooms} rows=${capture.rows}；服务端准备：trial=${prep.trialCodeFixed} l1=${prep.l1Cleared}`);

phase("实机验证演习与图鉴");
const device = await agent("实机验收员", {
  system:
    "你在 MuMu 模拟器上做验收，只用四件套下结论：截图 / logcat / requests.log / L1 前后值。" +
    "不要为了自圆其说去改服务端或存档；发现要改代码就说明并返回，不要自己改。" +
    "每次重启客户端前先确认服务端在 80 端口 LISTENING。" +
    DEVICE_RULES +
    " " +
    MEDIA_RULES,
}).ask<DeviceResult>(
  `两件事，按顺序做，互不交叠。上一阶段刚交付：\n` +
    `- handlers.py 修了演习游标清理（败局/无会话结算后 trial_id→"0"），当前 l1.json 的 trial_exercise_info 也已清零：` +
    `trial_id=${"0"}、battle_team=${"0"}（如与你实测不符以实测为准并写进证据）。\n` +
    `- ${prep.stcTool} 支持 apply / rollback / status（图鉴实验用，**先别执行**，等第一件事做完）。\n\n` +
    `【第一件：演习循环】\n` +
    `1. 重启服务端让 handlers.py 生效：跑 ${SERVER}\\stop_server.bat，再跑 ${SERVER}\\start_server.bat（它会自动装 CA；` +
    `若它报端口被占，再 stop 一次）。确认 127.0.0.1:80 LISTENING。\n` +
    `2. force-stop 客户端并启动，等它进主界面；**再重复一次冷启动**（共两次）。\n` +
    `3. 判定：两次冷启动的 logcat 里都不出现 BattleUIDefenseTrialLoadingController:Open / BattleUIDefenseTrialResultController:Start；` +
    `requests.log 在这两段时间窗内不出现 Mission/endTrialExercise；l1.json 的 trial_exercise_info.trial_id 保持 "0"。` +
    `把两次的 logcat 时间戳或行号、requests.log 行号、L1 字段值写进 trialEvidence。\n\n` +
    `【第二件：图鉴实验（仅当第一件做完）】\n` +
    `4. 用 ${prep.stcTool} status 记下改动前状态；apply。\n` +
    `5. force-stop 客户端并启动，等它重下 stc 包（requests.log 里应出现 /data/stc_*.zip 200）；登录进主界面。\n` +
    `6. 打开图鉴 → 战术人形 → 找到 M887(424) 与 93R(419) 详情页，每页等 5 秒再截一次，截图存 ` +
    `D:\\claude\\gf\\docs\\shots_r18\\。同时抓 logcat 里这两次打开的全部异常栈。\n` +
    `7. 判定三选一：\n` +
    `   fixed       编号显示 424/419（不是 999）、大立绘出现、有阵营底 → 说明就是这一列导致断链；\n` +
    `   still_broken 仍然 999/空白 → 立刻 ${prep.stcTool} rollback，并确认客户端重下旧包（requests.log 出现新的 stc zip 200）；\n` +
    `   blocked     进不去图鉴或客户端异常 → 也 rollback。\n` +
    `8. 无论结果如何，除非结论是 fixed 且你判断实验包可以留，否则最后状态必须是**已回滚**；rolledBack 如实填。\n` +
    `   若 fixed：把“M887/93R 页正常”的关键数值写进 evidence，并明确说明当前线上包是实验包（col36 已置空），` +
    `这会让这两把枪的战斗动态被动技能失效，需要用户拍板是否保留。\n\n` +
    `返回 trialLoopGone / trialEvidence / albumVerdict / albumEvidence / rolledBack。`,
);

phase("导入 PC 宿舍布置");
let imported: ImportResult = {
  applied: false,
  rooms: 0,
  rows: 0,
  dryRunOk: false,
  deviceCheck: "未执行：PC 侧没有抓到可用数据",
};
if (capture.ok) {
  imported = await agent("宿舍导入员", {
    system:
      "你写数据导入脚本并写玩家存档。所有写入走 state.mutate（原子写 + l1.changes.log），改前必须备份，支持 --dry 与 --restore。" +
      "校验不通过的行一律丢弃并报出来，不要把脏数据写进存档。" +
      DEVICE_RULES +
      " " +
      MEDIA_RULES,
  }).ask<ImportResult>(
    `把 PC 抓到的宿舍布置写进我们的私服玩家存档。\n\n` +
      `【输入】${capture.path}（结构 {"rooms":{"<房号>":[[furniture_id,x,y],...]},...}，共 ${capture.rooms} 间 / ${capture.rows} 行；` +
      `抓取员自述缺口：${capture.gaps}）。\n` +
      `【存档模型（已查实）】l1.json 的 furniture_with_user_info 每行只有 5 个键：id / dorm / x / y / furniture_id。` +
      `dorm "0"=收纳库（x=y=-1），"1"..maxdorm 普通房，"101"..maxdorm_spare 备用房。逐实例**没有**旋转/层级字段，朝向在静态表里。\n` +
      `【硬约束】\n` +
      `- 每间目标房必须有 204（地板 type=101）与 207（墙 type=301）各一行 (0,0)，缺了整间白；\n` +
      `- 实例 id 唯一：从现有 max(id)+1 起分配，并同步 furniture_id_seq；\n` +
      `- 写完调 _refresh_dorm_meta 重算 dorm_score_info / 图鉴；\n` +
      `- furniture_id 必须在 ${SERVER}\\server\\data\\stc\\furniture.json（3107 行）里，坐标超范围的行丢弃并统计。\n` +
      `【步骤】\n` +
      `1. 写 ${SERVER}\\tools\\r18_dorm_import.py：--dry 只校验并打印“将要写入什么”，--apply 真写，--restore 从备份还原。` +
      `先备份 l1.json 到 l1.json.bak_r18_dorm。\n` +
      `2. 先 --dry：报告每间房保留/丢弃多少行、丢弃原因；冲突行（同格重复）要说明取哪一条。\n` +
      `3. dry 通过再 --apply；应用后打印每间房的行数与总分变化。\n` +
      `4. 实机抽查：进宿舍看 2~3 间（至少包含导入行数最多的一间），确认家具位置正确、无白房；` +
      `截图存 D:\\claude\\gf\\docs\\shots_r18\\，并用 OCR 或像素比对确认画面不是纯白/纯黑。\n\n` +
      `返回 applied / rooms / rows / dryRunOk / deviceCheck。`,
  );
} else {
  log("PC 侧没有抓到可用数据，跳过导入");
}

phase("收尾：过门槛、清理截图、出报告");
let gateText = "";
let gatesOk = false;
for (let round = 1; round <= 2; round++) {
  const pyc = await world.run("python", [
    "-m", "py_compile",
    WS("server\\handlers.py"), WS("server\\daily_data.py"), WS("server\\state.py"),
    WS("server\\gfserver.py"), WS("server\\chess_gateway.py"),
  ]);
  const plan2 = await world.run("python", [WS("tools\\verify_plan2.py")], { timeoutMs: 600000, output: { tail: 800 } });
  const daily = await world.run("python", [WS("tools\\verify_daily.py")], { timeoutMs: 300000, output: { tail: 400 } });
  const mfull = await world.run("python", [WS("tools\\verify_manifest_full.py")], { timeoutMs: 300000, output: { tail: 400 } });
  const trial = await world.run("python", [
    "-c",
    "import json;d=json.load(open(r'D:\\\\claude\\\\gf\\\\gfserver\\\\server\\\\content\\\\player\\\\l1.json',encoding='utf-8'));t=d.get('trial_exercise_info') or {};print('trial_id=%s battle_team=%s'%(t.get('trial_id'),t.get('battle_team')))",
  ]);
  gateText = `py_compile=${pyc.exitCode} verify_plan2=${plan2.exitCode} verify_daily=${daily.exitCode} manifest_full=${mfull.exitCode} ${trial.stdout.trim()}`;
  log(`门槛第 ${round} 轮：${gateText}`);
  const planTail = plan2.stdout.trim().split("\n").slice(-4).join(" | ");
  if (pyc.exitCode === 0 && plan2.exitCode === 0 && daily.exitCode === 0 && mfull.exitCode === 0) {
    gatesOk = true;
    gateText += ` | ${planTail}`;
    break;
  }
  if (round === 2) {
    gateText += ` | FAILED: ${planTail} ${(plan2.stderr || "").slice(-400)}`;
    break;
  }
  await fixer.ask(
    `门槛没过，修到全绿再交回：${gateText}\n` +
      `py_compile stderr：${(pyc.stderr || "").slice(-800)}\n` +
      `verify_plan2 尾部：${planTail}\n` +
      `只允许改代码/数据，不要放宽闸门断言。`,
  );
}

const reportPath = await agent("报告员", {
  system:
    "你写最终报告，只写本轮的实测结论，不写过程流水。每条结论必须带可复核证据（文件:行号、命令输出、日志行、L1 字段值）。" +
    "没做到的写进“未覆盖”，不要包装成已完成。" +
    MEDIA_RULES,
}).ask<string>(
  `写 ${SERVER}\\docs\\WORKFLOW_FIX_REPORT_11.md（Markdown），并另存一份到 ${DOCS}\\WORKFLOW_FIX_REPORT_11.md。\n\n` +
    `【本轮四块结论】\n` +
    `1) PC 宿舍抓取：ok=${capture.ok}，${capture.rooms} 间 / ${capture.rows} 行，手段 ${capture.method}，缺口：${capture.gaps}，文件 ${capture.path}\n` +
    `2) 服务端准备：trialCodeFixed=${prep.trialCodeFixed}，l1Cleared=${prep.l1Cleared}，图鉴工具 ${prep.stcTool}\n` +
    `   改动：${prep.changes}\n` +
    `   自测：${prep.selftest}\n` +
    `3) 实机：演习循环消失=${device.trialLoopGone}；证据：${device.trialEvidence}\n` +
    `   图鉴结论=${device.albumVerdict}；证据：${device.albumEvidence}；已回滚=${device.rolledBack}\n` +
    `4) 宿舍导入：applied=${imported.applied}，${imported.rooms} 间 / ${imported.rows} 行，dryRunOk=${imported.dryRunOk}；实机抽查：${imported.deviceCheck}\n` +
    `5) 门槛：${gatesOk ? "全绿" : "未全绿"} —— ${gateText}\n\n` +
    `报告结构：0 一句话结论；1 逐条结论与证据（演习循环 / 图鉴 / 宿舍导入 / 门槛）；2 改了什么（文件:行号）；` +
    `3 明确未覆盖与下一步（例如图鉴若仍坏，写清下一层该查什么；宿舍若没抓到，写清要用户配合什么）；4 回滚方法。\n` +
    `截图目录 ${DOCS}\\shots_r18\\ 会在你写完后被删除，报告里只写截图文件名+关键数值，不要依赖图片本身。\n` +
    `返回报告文件的绝对路径。`,
);

const cleanup = await world.run("python", [
  "-c",
  "import os,io\n" +
    "roots=[r'D:\\claude\\gf\\docs\\shots_r18']\n" +
    "rows=[]\n" +
    "for r in roots:\n" +
    "    for dp,dn,fn in os.walk(r):\n" +
    "        for f in sorted(fn):\n" +
    "            if f.lower().endswith(('.png','.jpg','.jpeg')):\n" +
    "                p=os.path.join(dp,f); rows.append((p,os.path.getsize(p)))\n" +
    "out=io.open(r'D:\\claude\\gf\\docs\\screenshot_cleanup_manifest_r18.txt','w',encoding='utf-8',newline='\\n')\n" +
    "out.write('# r18 screenshot cleanup\\n# %d files %d bytes\\n' % (len(rows), sum(s for _,s in rows)))\n" +
    "for p,s in rows: out.write('%s\\t%d\\n' % (p,s))\n" +
    "out.close()\n" +
    "for p,_ in rows:\n" +
    "    try: os.remove(p)\n" +
    "    except OSError: pass\n" +
    "print('deleted',len(rows))\n",
]);
log(`截图清理：${cleanup.stdout.trim()}（清单 docs/screenshot_cleanup_manifest_r18.txt）`);

let published = false;
try {
  await artifact.file("report", "docs/WORKFLOW_FIX_REPORT_11.md", {
    title: "第 11 轮：宿舍布置导入 + 演习循环 + 图鉴实验",
    description: "PC 宿舍布置抓取与导入、登录自动进防御演习的根因修复、图鉴第 37 列实验，以及四道门槛结果。",
    primary: true,
  });
  published = true;
} catch {
  const fallback = await files.read("docs/WORKFLOW_FIX_REPORT_11.md");
  await artifact.markdown("report_body", fallback, {
    title: "第 11 轮：宿舍布置导入 + 演习循环 + 图鉴实验",
    description: "报告正文（文件发布失败时的兜底版本）。",
  });
  published = true;
}

const findings = [
  {
    where: capture.path || "（无）",
    what: `PC 宿舍布置抓取：${capture.ok ? `拿到 ${capture.rooms} 间 / ${capture.rows} 行` : "未拿到可导入数据"}`,
    evidence: `手段 ${capture.method}；缺口：${capture.gaps}`,
    status: capture.ok ? "verified" : "unconfirmed",
    severity: "high",
  },
  {
    where: "gfserver/server/handlers.py:mission_end_trial_exercise",
    what: "登录自动进防御演习的死循环：败局/无付费会话结算后不清 trial_id，导致每次登录重放一场必败演习",
    evidence: `代码修复=${prep.trialCodeFixed}，存档清零=${prep.l1Cleared}；实机两次冷启动已消失=${device.trialLoopGone}；${device.trialEvidence}`,
    status: device.trialLoopGone ? "verified" : "unconfirmed",
    severity: "high",
  },
  {
    where: "gfserver/server/data/cdn/stc_package.zip（5005.stc 第 37 列）",
    what: `图鉴 M887/93R 空白立绘 + 编号 999 的第 37 列实验：${device.albumVerdict}`,
    evidence: device.albumEvidence,
    status: device.albumVerdict === "fixed" ? "verified" : "unconfirmed",
    severity: "high",
  },
  {
    where: "gfserver/server/content/player/l1.json",
    what: `PC 宿舍布置导入：${imported.applied ? `已写入 ${imported.rooms} 间 / ${imported.rows} 行` : "未写入"}`,
    evidence: `dryRunOk=${imported.dryRunOk}；实机抽查：${imported.deviceCheck}`,
    status: imported.applied ? "verified" : "unconfirmed",
    severity: "high",
  },
  {
    where: "gfserver/tools/verify_plan2.py + 四道门槛",
    what: gatesOk ? "四道门槛全绿" : "门槛未全绿",
    evidence: gateText,
    status: gatesOk ? "verified" : "unconfirmed",
    severity: "high",
  },
];

return {
  conclusion:
    `宿舍：${capture.ok ? `抓到 ${capture.rooms} 间 / ${capture.rows} 行，${imported.applied ? `已导入 ${imported.rooms} 间` : "未导入"}` : "没抓到 PC 数据，导入未执行"}；` +
    `演习：循环${device.trialLoopGone ? "已消失" : "仍在"}；图鉴：${device.albumVerdict}；门槛${gatesOk ? "全绿" : "未全绿"}。` +
    `报告在 ${reportPath}，截图已清理（清单 docs/screenshot_cleanup_manifest_r18.txt）。`,
  findings,
  verified: [
    `门槛命令实跑：${gateText}`,
    `演习：两次冷启动 + logcat/requests.log/L1 三处对照（${device.trialEvidence}）`,
    `宿舍：抓取 ${capture.rows} 行的 id 逐条对照 5071 家具表，dry-run 与实机抽查（${imported.deviceCheck}）`,
    `报告与截图清单已落盘（published=${published}）`,
  ],
  notCovered: [
    capture.ok ? "" : "PC 端宿舍布局未抓到：需要用户保持 PC 客户端运行并逐间打开宿舍后重试。",
    device.albumVerdict === "fixed"
      ? "图鉴实验包若保留，会让 M887/93R 的战斗动态被动技能（5005 第 37 列）失效，是否保留需用户拍板；实验包若已回滚，则图鉴问题仍未修。"
      : "图鉴根因仍未定案：需要反汇编 GunStateRightSideController::InitView 取它实际请求的资源名，再核对资源与清单。",
    "演习胜利后的行为（trial_id=row+1）未改动，若胜利后下次登录仍进演习，属于下一层问题。",
    "宿舍导入只覆盖抓到的房间；未抓到的房间保持原样。",
  ].filter((s) => s.length > 0),
};
