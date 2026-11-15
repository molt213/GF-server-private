/** 一次契约取证结论。 */
interface ContractFinding {
  /** 契约项/结论名。 */
  key: string;
  /** 结论值。 */
  value: string;
  /** 证据：文件:行号、VA、表号、日志片段。 */
  evidence: string;
  /** 是否已独立复现。 */
  status: "verified" | "unconfirmed";
}

/** 一个方向的契约取证报告。 */
interface ContractReport {
  /** 方向。 */
  area: string;
  /** 逐条结论。 */
  findings: ContractFinding[];
  /** 仍未定的问题。 */
  unknowns: string[];
  /** 实施清单。 */
  implementationPlan: string;
  /** 产出文档路径。 */
  docPath: string;
}

/** 契约复核。 */
interface ContractReview {
  /** 是否通过。 */
  approved: boolean;
  /** 不成立的结论。 */
  disputes: ContractFinding[];
  /** 复核说明。 */
  notes: string;
}

/** 一条实施/验收事项的状态。 */
interface ImplItem {
  /** 条目 id，如 "1"、"8.2"。 */
  id: string;
  /** 条目名。 */
  title: string;
  /** 状态。 */
  status: "已修" | "未修" | "阻塞" | "未覆盖";
  /** 证据：文件:行号/命令输出/表号。 */
  evidence: string;
}

/** 服务端实施结果。 */
interface ImplResult {
  /** 改动文件。 */
  changed: string[];
  /** 逐项状态。 */
  items: ImplItem[];
  /** 补充说明。 */
  notes: string;
  /** 已跑过的门槛。 */
  gate: string;
}

/** 资源实施结果。 */
interface AssetResult {
  /** 改动/新增的包或文件。 */
  changed: string[];
  /** 逐项状态。 */
  items: ImplItem[];
  /** 清单更新请求文件路径。 */
  manifestRequest: string;
  /** 验证输出。 */
  verification: string;
  /** 说明。 */
  notes: string;
}

/** 实机结论。 */
interface Verdict {
  /** 条目 id。 */
  id: string;
  /** 条目名。 */
  title: string;
  /** 结论。 */
  status: "通过" | "失败" | "阻塞" | "未覆盖";
  /** 证据：截图文件 + 画面观察 + 日志。 */
  evidence: string;
  /** 截图路径。 */
  shot: string;
}

/** 一轮实机结果。 */
interface LiveRound {
  /** 本轮结论。 */
  verdicts: Verdict[];
  /** 环境级卡点。 */
  blockedReason: string;
}

/** 环境预检。 */
interface Prep {
  /** 就绪。 */
  ready: boolean;
  /** 序列号。 */
  serial: string;
  /** 服务端在监听。 */
  serverRunning: boolean;
  /** 客户端已登录。 */
  loggedIn: boolean;
  /** 阻塞。 */
  blockers: string[];
  /** 操作要点。 */
  notes: string;
}

/** 独立复核。 */
interface ReviewReport {
  /** 是否通过。 */
  approved: boolean;
  /** 不通过的条目。 */
  disputes: ImplItem[];
  /** 复核说明。 */
  notes: string;
}

/** 返修结果。 */
interface FixResult {
  /** 改动。 */
  changed: string[];
  /** 门槛。 */
  gate: string;
  /** 说明。 */
  notes: string;
}

/** 报告与清理结果。 */
interface CleanupReport {
  /** 报告路径。 */
  reportPath: string;
  /** 状态 JSON。 */
  statusPath: string;
  /** 删除数。 */
  deletedCount: number;
  /** 释放字节。 */
  freedBytes: number;
  /** 清单。 */
  manifest: string;
  /** 说明。 */
  notes: string;
}

/** 最终交接。 */
interface Finding {
  /** 工作区相对路径，带行号时写成 "path:line"。 */
  where: string;
  /** 一句话：是什么问题/结论。 */
  what: string;
  /** 证据。 */
  evidence: string;
  /** 是否已独立确认。 */
  status: "verified" | "unconfirmed";
  /** 影响。 */
  severity: "low" | "medium" | "high";
}

/** 最终报告。 */
interface WorkflowReport {
  /** 两三句话回答用户。 */
  conclusion: string;
  /** 逐条结论。 */
  findings: Finding[];
  /** 实际跑过的检查。 */
  verified: string[];
  /** 没覆盖/没查的。 */
  notCovered: string[];
}

const PLAN = "docs/PLAN_9.md";
const SHOTS = "docs/shots_r14";
const REPORT = "docs/WORKFLOW_FIX_REPORT_9.md";
const STATUS = "docs/workflow_fix_report_9_status.json";
const MANIFEST = "docs/screenshot_cleanup_manifest_r14.txt";

const ENV = `【项目事实（已确认）】
- 仓库根 D:/claude/gf；服务端 D:/claude/gf/gfserver（工作流 workspace 根）；入口 server/gfserver.py；业务在 server/handlers.py；L1 在 server/content/player/l1.json。
- 计划源：D:/claude/gf/gfserver/${PLAN}。先读它，再动手。
- 启动服务端（后台常驻）：cd /d/claude/gf/gfserver && GF_MANIFEST=ResConfigLocal python server/gfserver.py；端口 127.0.0.1:80/443。改完代码必须重启。
- adb：/e/Program Files/Netease/MuMu/nx_device/15.0/shell/adb.exe；先 connect 127.0.0.1:16384，序列号用 emulator-5554；Git Bash 里先 export MSYS2_ARG_CONV_EXCL='*'。
- 包名/Activity：com.sunborn.girlsfrontline.cn / com.sunborn.girlsfrontline.GameActivity。
- 屏幕 1920x1080，PNG 像素坐标 = input tap 坐标。
- 登录路径：标题屏 (959,888) → 标题界面 (960,950) → 每日签到点左上返回 (113,53)。
- 主界面参考坐标：战斗 (1400,642)、编成 (1741,642)，其余从截图量。
- 若弹「获取服务器列表失败」：zygote64 的 CA 缺失。adb root 后：
  nsenter -t <zygote64 pid> -m -- mount -t tmpfs tmpfs /apex/com.android.conscrypt/cacerts
  nsenter -t <zygote64 pid> -m -- sh -c "cp /data/local/tmp/gf_cacerts_full/* /apex/com.android.conscrypt/cacerts/ && chmod 644 /apex/com.android.conscrypt/cacerts/*"
  然后 am force-stop + am start（必须重启游戏进程）。MuMu 每次重启都要重灌。
- 实机截图目录：D:/claude/gf/gfserver/${SHOTS}（工作区相对；不存在就 mkdir -p），文件名 round_i<条目号>_<序号>.png。
- 本轮报告：D:/claude/gf/gfserver/${REPORT}；状态 JSON：${STATUS}；截图清理清单：${MANIFEST}。
- PC 客户端：D:/steam/steamapps/common/GIRLS' FRONTLINE/GrilsFrontLine_Data/StreamingAssets/Res/Pc（含 stc/ 与随机前缀 .ab）。
- 官方表：D:/claude/gf/port/out/stc/tables2；客户端符号：D:/claude/gf/port/out/symmap.tsv；Lua：D:/claude/gf/gfserver/tools/_cdn_lua。
- 禁止任何出网请求；只允许本机文件与本地服务端操作。若必须发 URL：仅 http/https，先校验 host，拒绝 localhost/环回/私有/保留地址。
- 严禁改宿主系统时间；时间测试只用 GF_CLIENT_NOW 或模拟器时间。
- 机器内存有限：一次只处理一个 bundle/一个文件，禁止全量载入；不要跑 10G+ 内存脚本。
- 源码只用 Write/Edit；Bash 只做只读取证与运行。除最后清理阶段外不要删除文件。
- 任何时刻只有一个代理动 adb；实机验收按组串行。
- 结论必须来自亲眼所见/命令输出；做不到就写“阻塞”，绝不编造。
- 灰域所有新入口加 GF_DAILY=1 开关与降级路径；不确定的键先在 Phase 0 用反汇编/探针闭环。`;

artifact.board("plan9", {
  title: "第 9 轮修复与实机验收状态",
  key: "id",
  status: "status",
  columns: ["待验证", "已修", "未修", "阻塞", "未覆盖", "通过", "失败"],
  cardTitle: "title",
  detail: [{ field: "evidence", label: "证据" }],
});

const ITEMS = [
  { id: "1", title: "融合演习奖励与势能", test: "战斗→融合演习；三卡奖励图标/名称/当前持有与图二一致；顶栏基础/超导势能正确；出击/选奖/结算全通。" },
  { id: "2", title: "侧边栏电池剩余量", test: "在可领取时段打开宿舍/主界面；侧边栏电池显示真实剩余可领取数量（不是 1/空）；收取后归零、红点正常。" },
  { id: "3", title: "活动关卡进入/黑屏/终止作战", test: "常驻活动→溯源回归及之后活动，逐个进入战斗点/剧情点；不转圈、不黑屏、不在关卡外出现终止作战。" },
  { id: "4", title: "剧情立绘黑白/剪影", test: "打开溯源回归及之后活动的剧情对话；角色立绘显示正常彩色，不是黑白剪影。" },
  { id: "5", title: "活动左下角图标白框", test: "打开常驻活动/积分活动界面；左下角显示对应活动图标，不是白色方框。" },
  { id: "6", title: "图鉴新人形", test: "图鉴/人形详情检查 PC 继承版新人形；立绘、背景、左侧编号、角色台词均正确显示。" },
  { id: "7", title: "皮肤获取渠道", test: "MP5“小小的一步”等 PC 有黑卡渠道的皮肤显示黑卡兑换并可兑换；商城皮肤可购买解锁。" },
  { id: "8.1", title: "灰域四难度入口与地图", test: "打开灰域探查；四种难度入口/地图/推荐战力显示正确；能进入地格地图并看到点位。" },
  { id: "8.2", title: "灰域事件/战斗/积分/掉落", test: "选事件 buff 后进入战斗；胜利后点数增长、首通/普通奖励正确、人形/组件掉落入账。" },
  { id: "8.3", title: "灰域计划模式/装甲/重置", test: "计划模式选点并自动战斗；装甲突击/扫荡/记录可进；用 GF_CLIENT_NOW 模拟 3 周重置后首通恢复。" },
  { id: "9", title: "回归冒烟", test: "主界面/宿舍/商城/编成/普通关卡/夜战各开一次，既有修复不回退。" },
];

const ROUNDS = [
  { name: "融合演习与电池", ids: ["1", "2"] },
  { name: "活动关卡与剧情", ids: ["3", "4", "5"] },
  { name: "图鉴与皮肤", ids: ["6", "7"] },
  { name: "灰域入口与四难度", ids: ["8.1"] },
  { name: "灰域战斗与积分", ids: ["8.2"] },
  { name: "灰域计划与装甲", ids: ["8.3"] },
  { name: "回归冒烟", ids: ["9"] },
];

async function pyCompile(): Promise<WorldRunResult> {
  return await world.run("python", [
    "-c",
    "import py_compile,glob; [py_compile.compile(f,doraise=True) for f in glob.glob('server/**/*.py',recursive=True)]; print('PY_COMPILE_OK')",
  ]);
}

async function plan2Gate(): Promise<WorldRunResult> {
  return await world.run("python", ["tools/verify_plan2.py"], { timeoutMs: 900000 });
}

async function manifestGate(): Promise<WorldRunResult | null> {
  const found = await files.glob("tools/verify_manifest_full.py");
  if (found.length === 0) return null;
  return await world.run("python", ["tools/verify_manifest_full.py"], {
    timeoutMs: 1800000,
  });
}

async function compileUntilGreen(
  implementer: Agent,
  label: string,
): Promise<WorldRunResult> {
  let res = await pyCompile();
  for (let round = 0; round < 2 && res.exitCode !== 0; round += 1) {
    await implementer.ask<ImplResult>(
      `${ENV}

${label} 的 py_compile 没过（第 ${round + 1} 次返修）。
stderr 尾部：
${res.stderr.slice(-3000)}

只修编译错误，不要改无关逻辑；修完自己跑 python -m py_compile 确认退出 0。返回 ImplResult。`,
    );
    res = await pyCompile();
  }
  return res;
}

phase("取证：钉死灰域与资源契约");
const grayAgent = agent(
  "灰域契约员",
  "你只依据反汇编、静态表、日志与源码定案。只写 docs/DAILY_CONTRACT.md，不改代码/资源。禁止出网。做不到就写 unconfirmed。",
);
const activityAgent = agent(
  "活动资源员",
  "你只依据客户端/PC 资源包、清单、crashlog 与源码定案。只写 docs/ASSET_DIFF.md，不改代码/资源。禁止出网。做不到就写 unconfirmed。",
);
const fusionAgent = agent(
  "融合电池员",
  "你只依据 handlers.py、symmap、PC 语言表与日志定案。只写 docs/FUSION_BATTERY_CONTRACT.md，不改代码。禁止出网。做不到就写 unconfirmed。",
);
const indexSkinAgent = agent(
  "图鉴皮肤员",
  "你只依据 5005/5048/L1/资源清单/日志与反汇编定案。只写 docs/INDEX_SKIN_CONTRACT.md，不改代码/资源。禁止出网。做不到就写 unconfirmed。",
);

let contracts: ContractReport[] = await Promise.all([
  grayAgent.ask<ContractReport>(
    `${ENV}

先读 ${PLAN} 的 §1.5、§2.1、§3。你的任务是把灰域探查的契约逐项钉死，写 D:/claude/gf/gfserver/docs/DAILY_CONTRACT.md。
必须回答（逐条给 key/value/evidence/status）：
1. DailyMapHexData..ctor(0x2EB3A64)、AnalysicsDailyMap(0x36E97D0)：daily_map_with_user_info 每行完整键、spot_num 语义、mission 的 day:night 格式。
2. RefreshStatus(0x36E9C70)：daily_perfect_prize 的形状/语义。
3. RequestStartMission 的 daily_param/ticket_type 形状；daily_info.ticket_info.item_list/rs 与 fight_environment_skill_info 的键。
4. RequestDailyStartPlan/RequestDailyFinishPlan：plan 串语义、服务端职责、mission_drop 元素。
5. Daily/eventOption 响应键、fight_environment_skill 串格式。
6. Mission/simu 的奖励对象与 ex_ticket 扣减。
7. Mission/battleFinish 灰域分支的响应键/点数/掉落/幂等。
8. Mission/eventDraw 对 special_type=9 的正确响应。
9. Daily/index、Daily/resetMap、test/dailyMapRouteList、test/mapRouteSetCheck 的请求/响应键。
10. 5209 PC 10 列→Android 9 列(iissssssi)的列映射；Android 客户端 stcDaily_passList 解析约束。
11. 5195/5203/5207/5208/5210/5211/5212/5230/5231 的列语义与样例；四种难度、事件 buff、掉落、装甲突击的字段。
12. 3 周重置、首轮/普通积分奖励、首通奖励的精确口径（含 5209 的 pt/gift/gift2）。
工具：D:/claude/gf/port/out/symmap.tsv、port/out/stc/tables2、tools/dis_one.py、tools/memread_va.py、tools/_cdn_lua、PC stc/5209.stc。方法体加密时从 /proc/<pid>/mem dump，不要猜。
只写 DAILY_CONTRACT.md。返回 ContractReport。`,
  ),
  activityAgent.ask<ContractReport>(
    `${ENV}

先读 ${PLAN} 的 §1.3、§2.2、§4。你的任务是把活动关卡/资源问题钉死，写 D:/claude/gf/gfserver/docs/ASSET_DIFF.md。
必须回答：
1. 5233 第 23 行（溯源回归）及之后活动的 id/campaign/关卡范围；5016 关联。
2. 黑屏+终止作战的根因链：OPS20_N 缺失、35 个地图包缺 Sprite、building_info/spot_trans_buiding 空、CheckAnim NRE；给出每一环的证据。
3. special_type=9 剧情点为什么卡 MissionPanelTitle/转圈；Mission/eventDraw 该怎么回。
4. avgpicprefabsgunfi/gungo 的 Sprite PPtr 指向哪个包/PathID；清单是否有 hasCodes；给出修复方案。
5. resourceiconops 缺哪些 Pics/Title/missionselect_* 别名、active_*logo；202410/202412/202507 的 OPS 左背景 sprite 包缺哪些预加载。
6. 地图包 PC vs Android 的对象/PPtr 对照：哪些包有/没有 Sprite、_N、_Y；能从 PC 补哪些。
7. 资产修复的精确清单（包名/对象名/manifest 字段/resName/pathKey/hasCodes）。
工具：PC 资源目录、android3060、android_keys.json、UnityPy（逐包一次一个）、crashlog.txt、requests.log。不要全量载入。只写 ASSET_DIFF.md。返回 ContractReport。`,
  ),
  fusionAgent.ask<ContractReport>(
    `${ENV}

先读 ${PLAN} 的 §1.1、§1.2、§6。你的任务是把融合演习/电池/BP 契约钉死，写 D:/claude/gf/gfserver/docs/FUSION_BATTERY_CONTRACT.md。
必须回答：
1. GetItemIcon(0x250DBD4) 的 reward_type 映射（1=5000，2=5087）与当前 award_item 的错误。
2. 正确奖励道具 id：从 PC resourceavglanguage.ab + 5000.stc 反查“突击成长存储碟/开发培养皿/初级训练密钥”，并给数量证据。
3. sangvisBpFree/Charge/Total 的底层 JSON 字段与恢复公式；recover_bp_and_item603、item 603 的用法。
4. duplicateBattlefinish 需要补的键：get_reward_type/get_reward_id/get_reward_num/surpluseBattleNum/recover_bp_and_item603。
5. build_coin_flag 的客户端读取方式（int 缓存/Data+0xB8）与正确口径（_bc_collectible）。
6. 三卡固定奖励/二选一/每日幂等的正确行为。
工具：handlers.py 8800-9100、symmap.tsv、PC 语言包、PC stc/5000.stc、game_config_info.json、crashlog。只写 FUSION_BATTERY_CONTRACT.md。返回 ContractReport。`,
  ),
  indexSkinAgent.ask<ContractReport>(
    `${ENV}

先读 ${PLAN} 的 §1.4、§5。你的任务是把图鉴/皮肤契约钉死，写 D:/claude/gf/gfserver/docs/INDEX_SKIN_CONTRACT.md。
必须回答：
1. 图鉴渲染链路：user_info.gun_collect + 5005 + 资源；哪些新人形（id/名字/launch_time）有问题。
2. 每个问题人形缺的是表字段、语言键、立绘包、GunCamps 背景、语音包还是编号规则；给证据。
3. gun_collect 的维护入口清单（发枪/邮件/抽卡/工厂/救援）。
4. GunInfo.get_uiId 的 is_additional/offset_gun_id/mindupdate 规则与错误编号的根因。
5. skin_source 1/2/3 的最终映射（RefreshRightBtn 0x2FE4A94）；黑卡渠道为何不显示。
6. _blackcard_skins 的 id<1000/60 截断问题；应下发的行字段（pool/item_type/is_blackcard_exchange/cost）。
7. 商城皮肤礼包购买后如何解锁（5087 gift.skin 本地开还是服务端发）。
工具：5005/5048/L1/symmap/crashlog/requests.log/PC 资源。只写 INDEX_SKIN_CONTRACT.md。返回 ContractReport。`,
  ),
]);

for (const c of contracts) {
  log(`契约取证：${c.area} 结论 ${c.findings.length} 条，未定 ${c.unknowns.length} 条，文档 ${c.docPath}`);
}

phase("复核取证结论");
const contractReviewer = agent(
  "契约复核员",
  "你只复现别人的结论，不采信自述、不编辑代码。读文档后对照源码/反汇编/日志/表数据；复现不了就判 dispute。禁止出网。",
);
let contractReview: ContractReview = {
  approved: false,
  disputes: [],
  notes: "尚未复核",
};
for (let round = 1; round <= 2; round += 1) {
  contractReview = await contractReviewer.ask<ContractReview>(
    `${ENV}

四份契约文档：
${contracts.map((c) => `- ${c.docPath}（${c.area}）`).join("\n")}

请逐条复核 findings：打开证据文件/表/日志，确认 value 是否成立；重点抓“猜键/猜行为/没证据就写 verified”。
返回 ContractReview。approved 只有在 disputes 为空时才可为 true。`,
  );
  if (contractReview.approved) break;
  const disputes = contractReview.disputes;
  log(`契约复核第 ${round} 轮：${disputes.length} 条争议`);
  contracts = await Promise.all([
    grayAgent.ask<ContractReport>(
      `${ENV}

复核提出这些争议（可能包含其他方向，只处理灰域相关）：
${JSON.stringify(disputes)}

逐条复现；成立就保留并补证据，不成立就改正；仍不确定标 unconfirmed。更新 docs/DAILY_CONTRACT.md。返回 ContractReport。`,
    ),
    activityAgent.ask<ContractReport>(
      `${ENV}

复核提出这些争议（只处理活动/资源相关）：
${JSON.stringify(disputes)}

逐条复现；成立就保留并补证据，不成立就改正；仍不确定标 unconfirmed。更新 docs/ASSET_DIFF.md。返回 ContractReport。`,
    ),
    fusionAgent.ask<ContractReport>(
      `${ENV}

复核提出这些争议（只处理融合/电池相关）：
${JSON.stringify(disputes)}

逐条复现；成立就保留并补证据，不成立就改正；仍不确定标 unconfirmed。更新 docs/FUSION_BATTERY_CONTRACT.md。返回 ContractReport。`,
    ),
    indexSkinAgent.ask<ContractReport>(
      `${ENV}

复核提出这些争议（只处理图鉴/皮肤相关）：
${JSON.stringify(disputes)}

逐条复现；成立就保留并补证据，不成立就改正；仍不确定标 unconfirmed。更新 docs/INDEX_SKIN_CONTRACT.md。返回 ContractReport。`,
    ),
  ]);
}
log(`契约复核结论：approved=${contractReview.approved}，争议 ${contractReview.disputes.length}`);

phase("实施服务端快修与灰域");
const serverImpl = agent(
  "服务端实施员",
  "你按契约与计划改服务端代码。只改 server/、tools/、server/data/stc/ 与 docs/；不要动客户端资源包。改完必须 py_compile 通过。禁止出网。做不到就如实写未修/阻塞。",
);
const grayImpl = agent(
  "灰域实施员",
  "你负责灰域数据层、Daily handler、Mission 集成、计划模式与装甲突击。只改 server/、tools/、server/data/stc/ 与 docs/；不要动客户端资源包。改完必须 py_compile 通过，并写/跑 tools/verify_daily.py。禁止出网。做不到就如实写未修/阻塞。",
);

const contractText = contracts
  .map((c) => `【${c.area}】\n${c.findings.map((f) => `- ${f.key}: ${f.value}（${f.evidence}）[${f.status}]`).join("\n")}\n未定：${c.unknowns.join("；")}\n实施：${c.implementationPlan}`)
  .join("\n\n");

const implResults: ImplResult[] = [];
const quickImpl = await serverImpl.ask<ImplResult>(
  `${ENV}

契约与计划：
${contractText}

先实施快修（对应 ITEMS 1/2/7 的服务端部分）：
1. 融合演习：award_item 类型/道具 id/数量、BP 字段与恢复、battlefinish 键、duplicateAward 幂等；按 FUSION_BATTERY_CONTRACT.md 的最终结论。
2. 电池：Friend/dormInfo 与 Index/home 的 build_coin_flag 改为 _bc_collectible 整数，current_build_coin/remain_coin 同口径。
3. 皮肤：_blackcard_skins 按 5048 skin_source==3 选取，去 id<1000 和 60 截断；确保 Dorm/gasha.reward_list 黑卡行字段完整；商城渠道按契约修。
4. 图鉴：gun_collect 维护与一次性迁移；按 INDEX_SKIN_CONTRACT.md 能服务端修的部分先修。
只改服务端代码/表。改完跑 py_compile；返回 ImplResult（items 至少覆盖 1/2/7）。`,
);
implResults.push(quickImpl);
for (const it of quickImpl.items) report(it, "plan9");

const quickCompile = await compileUntilGreen(serverImpl, "快修");
log(`快修 py_compile=${quickCompile.exitCode}`);

const activityImpl = await serverImpl.ask<ImplResult>(
  `${ENV}

继续实施活动关卡的服务端部分（对应 ITEMS 3/4/5）：
- 按 ASSET_DIFF.md 的 building_info/spot_trans_buiding 契约，从 5015 StcBuilding + 5002.building_id 生成合法建筑实例；先在 OPS20/11889 类地图生效，再保证 13-1 等老图不回退。
- special_type=9 剧情点单独分支：不要复用夜战空模板；补 Mission/eventDraw 的 group/标题数据；让客户端能进/退出剧情。
- 活动标题/图标缺失的服务端兜底（如果契约说服务端可回退字段）。
- 不要动客户端资源包（资源由资产组做）。
改完跑 py_compile；返回 ImplResult（items 覆盖 3/4/5）。`,
);
implResults.push(activityImpl);
for (const it of activityImpl.items) report(it, "plan9");
const activityCompile = await compileUntilGreen(serverImpl, "活动关卡");
log(`活动关卡 py_compile=${activityCompile.exitCode}`);

const dailyData = await grayImpl.ask<ImplResult>(
  `${ENV}

按 docs/DAILY_CONTRACT.md 实施灰域数据层（ITEMS 8.1 的数据部分）：
1. 新增 tools/gen_daily_tables.py：从 port/out/stc/tables2 生成 server/data/stc/daily_*.json（5195/5200/5201/5203/5206/5207/5208/5210/5211/5212/5230/5231）。
2. 新增 tools/build_stc_5209.py：解析 PC stc/5209.stc（10 列），转 Android 9 列 iissssssi，追加 2025-2027 三周窗口（沿用最后一行 pt/gift/gift2/item），替换 stc_package.zip 内 5209.stc；备份旧包；同步 data_version。
3. 设计并实现 L1 新状态键（daily_map_with_user_info/daily_map_route_with_user_info/daily_point_claimed/daily_first_clear/daily_cycle/daily_exmission_log/daily_event_state）；所有写入走 state.mutate。
4. 写 tools/verify_daily.py：纯函数单测（地图生成/任务选择/路线校验/积分轮次/三周重置/掉落）。
改完 py_compile + verify_daily 退出 0；返回 ImplResult（item 8.1 数据部分）。`,
);
implResults.push(dailyData);
for (const it of dailyData.items) report(it, "plan9");
const dailyCompile1 = await compileUntilGreen(grayImpl, "灰域数据层");
log(`灰域数据层 py_compile=${dailyCompile1.exitCode}`);

const dailyHandlers = await grayImpl.ask<ImplResult>(
  `${ENV}

继续实施灰域接口层（ITEMS 8.1/8.2）：
- Daily/index、Daily/resetMap、test/dailyMapRouteList、test/mapRouteSetCheck、Daily/eventOption。
- 地图生成：按 5208 布局 + 5203 任务组 + 5210/5211 事件；四难度/昼夜/boss/起点正确；确定性种子，重登不换图。
- daily_pt_item/daily_perfect_prize/daily_mail_list/daily_status_with_user_info/daily_map_with_user_info 的响应形状严格按契约。
- 所有新入口加 GF_DAILY=1 开关与降级路径。
改完 py_compile；返回 ImplResult（items 覆盖 8.1/8.2 的接口部分）。`,
);
implResults.push(dailyHandlers);
for (const it of dailyHandlers.items) report(it, "plan9");
const dailyCompile2 = await compileUntilGreen(grayImpl, "灰域接口层");
log(`灰域接口层 py_compile=${dailyCompile2.exitCode}`);

const dailyBattle = await grayImpl.ask<ImplResult>(
  `${ENV}

继续实施灰域战斗/积分/掉落/重置/计划模式/装甲突击（ITEMS 8.2/8.3）：
1. Mission/startMission 灰域分支：解析 daily_param/ticket_type，校验 mission 属于当前 map/spot/difficulty/state；扣许可证或四资源；回 daily_info.ticket_info 与 fight_environment_skill_info。
2. Mission/battleFinish 灰域分支：点数入账、spot/统计更新、5207 掉落、首通/普通奖励、完成/完美/进度奖励、重放幂等。
3. 3 周重置：now>=rotate_start_time+21d；换图/清首通/复位 ex_ticket/换点物品；用 GF_CLIENT_NOW 测试，不改宿主时间。
4. Daily/startPlan、Daily/finishPlan、Daily/getExmissionLog、Mission/simu：路线校验、逐场累计 mission_drop、跳过逐场时服务端模拟、装甲突击/扫荡。
5. 计划模式行动逻辑：邻接/未完成/范围内/资源校验；资源不足停止；幂等。
改完 py_compile + tools/verify_daily.py 退出 0；返回 ImplResult（items 覆盖 8.2/8.3）。`,
);
implResults.push(dailyBattle);
for (const it of dailyBattle.items) report(it, "plan9");
const dailyCompile3 = await compileUntilGreen(grayImpl, "灰域战斗与计划");
log(`灰域战斗与计划 py_compile=${dailyCompile3.exitCode}`);

phase("修复活动与图鉴资源包");
const mapAssetAgent = agent(
  "地图资源员",
  "你只修地图包（Sprite/_N/PPtr/shader），一次一个 bundle；不改进清单。改动写到 android3060，并在 docs/asset_manifest_requests_maps.json 写清单请求。禁止出网。做不到就如实写阻塞。",
);
const avgAssetAgent = agent(
  "AVG标题员",
  "你只修 avgpicprefabs/title/OPS 左背景/assetactivity 资源包，一次一个 bundle；不改进清单。改动写到 android3060，并在 docs/asset_manifest_requests_avg.json 写清单请求。禁止出网。做不到就如实写阻塞。",
);
const indexAssetAgent = agent(
  "图鉴资源员",
  "你只修新人形的大立绘/HE/GunCamps/语音/语言包，一次一个 bundle；不改进清单。改动写到 android3060，并在 docs/asset_manifest_requests_index.json 写清单请求。禁止出网。做不到就如实写阻塞。",
);

const [mapAsset, avgAsset, indexAsset] = await Promise.all([
  mapAssetAgent.ask<AssetResult>(
    `${ENV}

按 docs/ASSET_DIFF.md 修复地图（ITEMS 3/4/5 的资源部分）：
- 对缺 Sprite 的 35 个包重建 Sprite；补 _N 日战纹理/Sprite；shader 统一 platform 5；保留 DXT5/BC7。
- 先用 PC 原包对比；PC 也没有时查 spritesnospritepacker*/resource* 依赖包，仍没有再从 _Y 生成或标注夜战回退。
- 逐包验证：对象名、Sprite、Texture2D、PPtr、shader；不要一次载入全部。
- 产出 docs/asset_manifest_requests_maps.json：每个包的 resName/pathKey/hasCodes/fileHash(大写)/size。
返回 AssetResult。`,
  ),
  avgAssetAgent.ask<AssetResult>(
    `${ENV}

按 docs/ASSET_DIFF.md 修复剧情立绘/活动标题/白框（ITEMS 3/4/5 的资源部分）：
- avgpicprefabsgunfi/gungo 的 Sprite PPtr 依赖：找到目标包并补 hasCodes/清单或把纹理并进包。
- resourceiconops 补全部 Pics/Title/missionselect_* 别名与 active_*logo。
- 202410/202412/202507 的 OPS 左背景 sprite 包补预加载/清单。
- assetactivity 若 PC 可取则补；取不到则给 Lua 安全跳过 CreateMissionBar 的方案（只改 Lua 热修文件）。
- 产出 docs/asset_manifest_requests_avg.json。
返回 AssetResult。`,
  ),
  indexAssetAgent.ask<AssetResult>(
    `${ENV}

按 docs/INDEX_SKIN_CONTRACT.md 修复图鉴资源（ITEMS 6/7 的资源部分）：
- 逐个新人形补大立绘/_big_HE/GunCamps 背景/语音包/语言键；一次一个人形/包。
- 修 5005/语言表中缺失的台词键；不要覆盖已有官方文本。
- 产出 docs/asset_manifest_requests_index.json（resName/pathKey/hasCodes/fileHash/size）。
返回 AssetResult。`,
  ),
]);
const assetResults: AssetResult[] = [mapAsset, avgAsset, indexAsset];
for (const r of assetResults) {
  for (const it of r.items) report(it, "plan9");
  log(`资源：${r.changed.length} 个包，验证 ${r.verification}`);
}

const assetCoordinator = agent(
  "资产协调员",
  "你只负责把资源组的包接入清单/键表并跑清单门槛；不改业务代码。改清单前先备份；fileHash 必须大写；hasCodes 必填。禁止出网。",
);
const manifestResult = await assetCoordinator.ask<AssetResult>(
  `${ENV}

三份清单请求：
- ${mapAsset.manifestRequest}
- ${avgAsset.manifestRequest}
- ${indexAsset.manifestRequest}

任务：
1. 逐条接入 server/data/android_keys.json / 清单（先备份），填 resName/pathKey/hasCodes/fileHash(大写)/size；需要 recase 的按工具规范做。
2. 跑 tools/verify_manifest_full.py 与 tools/manifest_diff.py；不一致就修到退出 0。
3. 检查客户端请求路径大小写/后缀归一，避免 404 或无限重下。
4. 返回 AssetResult（manifestRequest 写本轮清单备份/请求路径，verification 写两个门槛退出码）。`,
);
assetResults.push(manifestResult);
for (const it of manifestResult.items) report(it, "plan9");

phase("跑静态门槛并独立复核");
const staticPy = await compileUntilGreen(serverImpl, "全量服务端");
const staticPlan2 = await plan2Gate();
const staticManifest = await manifestGate();
log(`静态门槛：py_compile=${staticPy.exitCode} verify_plan2=${staticPlan2.exitCode} manifest=${staticManifest ? staticManifest.exitCode : "missing"}`);

const independentReviewer = agent(
  "独立复核员",
  "你只复现别人的结论，不采信自述、不编辑代码。读改动/契约/日志，跑你能跑的门槛；复现不了就判 dispute。禁止出网。",
);
let staticReview: ReviewReport = { approved: false, disputes: [], notes: "尚未复核" };
for (let round = 1; round <= 2; round += 1) {
  staticReview = await independentReviewer.ask<ReviewReport>(
    `${ENV}

契约文档：
${contracts.map((c) => `- ${c.docPath}`).join("\n")}
服务端实施：${JSON.stringify(implResults)}
资源实施：${JSON.stringify(assetResults)}
静态门槛：py_compile=${staticPy.exitCode}，verify_plan2=${staticPlan2.exitCode}，manifest=${staticManifest ? staticManifest.exitCode : "missing"}。

任务：
1. 对每条“已修”读改动处，判断是否真解决、是否引入回归；重点看灰域幂等/重复发奖/资源扣减/旧功能回退。
2. 跑 python -m py_compile、python tools/verify_plan2.py 全量；有清单改动再跑 manifest 门槛。
3. 反证假修：融合奖励类型、build_coin_flag 整数、建筑 id 合法性、5209 表可解析、黑卡行字段。
返回 ReviewReport。`,
  );
  if (staticReview.approved && staticReview.disputes.length === 0) break;
  log(`独立复核第 ${round} 轮：${staticReview.disputes.length} 条争议`);
  const fix = await serverImpl.ask<ImplResult>(
    `${ENV}

独立复核不通过：
${JSON.stringify(staticReview.disputes)}
说明：${staticReview.notes}

只修服务端代码/表；修完跑 py_compile 与 verify_plan2。返回 ImplResult。`,
  );
  implResults.push(fix);
  const afix = await assetCoordinator.ask<AssetResult>(
    `${ENV}

若复核涉及资源/清单，按下列争议修包或清单：
${JSON.stringify(staticReview.disputes)}
不要动业务代码；修完跑 manifest 门槛。返回 AssetResult。`,
  );
  assetResults.push(afix);
}

phase("在 MuMu 上逐组实机验收");
const prepAgent = agent(
  "环境预检员",
  "你把模拟器与私服拉到可玩状态并如实报告卡点。不编造。禁止出网。不改宿主时间。",
);
const prep = await prepAgent.ask<Prep>(
  `${ENV}

任务：
1. 停旧服务端，重新启动以加载新代码；netstat 确认 80/443 LISTENING。
2. adb connect 127.0.0.1:16384，确认 emulator-5554；启动游戏并登录到主界面；卡在“获取服务器列表失败”就按 CA 步骤修复。
3. 确认客户端已拿到新的 stc_package（data_version 变化后不无限重下）；若卡下载，先把日志与原因写清楚。
4. 建 ${SHOTS}，截图 prep_main.png 并 Read 确认；记录坐标。
5. 返回 Prep（ready/serverRunning/loggedIn/notes/blockers）。`,
);

const prepVerdict: Verdict = {
  id: "0",
  title: "实机环境预检",
  status: prep.ready && prep.serverRunning && prep.loggedIn ? "通过" : "阻塞",
  evidence: `ready=${prep.ready} serverRunning=${prep.serverRunning} loggedIn=${prep.loggedIn} serial=${prep.serial} blockers=${prep.blockers.join(" | ")} notes=${prep.notes}`,
  shot: `${SHOTS}/prep_main.png`,
};
report(prepVerdict, "plan9");

const STAGE = `${ENV}

环境预检：ready=${prep.ready} serverRunning=${prep.serverRunning} loggedIn=${prep.loggedIn} serial=${prep.serial}
预检要点：${prep.notes}
阻塞：${prep.blockers.join(" | ") || "无"}
若预检未就绪，先花不超过 10 分钟自行恢复（重启服务端/重灌 CA/重登录）；仍不可用就把本组全部条目写“阻塞”。`;

let verdicts: Verdict[] = [];
for (const round of ROUNDS) {
  const mine = ITEMS.filter((i) => round.ids.includes(i.id));
  const text = mine.map((i) => `第 ${i.id} 项 ${i.title}：${i.test}`).join("\n");
  let res: LiveRound;
  try {
    res = await agent(
      `实机组·${round.name}`,
      "你在真机上按条目操作并截图取证。看到什么写什么，没做到就标阻塞。禁止出网。不改宿主时间。",
    ).ask<LiveRound>(
      `${STAGE}

本组：${round.name}
条目与验收步骤：
${text}

要求：
- 每条至少一张截图（round_i<条目号>_<序号>.png，存 ${SHOTS}）；截图后 Read 确认画面。
- 必要时看 logcat/crashlog/requests.log；记录关键错误。
- 灰域 8.3 的 3 周重置只允许用 GF_CLIENT_NOW 或模拟器时间，不准改宿主时间。
- 每条返回 ItemVerdict；本组返回 LiveRound。`,
    );
  } catch (err) {
    log(`${round.name} 实机组未能启动（${String(err)}），本组条目记为未覆盖`);
    for (const it of mine) {
      const v: Verdict = {
        id: it.id,
        title: it.title,
        status: "未覆盖",
        evidence: `实机组调用失败：${String(err)}；本组本轮未做真机操作，不能据此判断通过。`,
        shot: "",
      };
      verdicts.push(v);
      report(v, "plan9");
    }
    continue;
  }
  for (const v of res.verdicts) {
    verdicts.push(v);
    report(v, "plan9");
  }
  if (res.blockedReason) log(`${round.name} 卡点：${res.blockedReason}`);
}

phase("按实机结论返修");
const fixes: FixResult[] = [];
for (let round = 1; round <= 3; round += 1) {
  const bad = verdicts.filter((v) => v.status === "失败" || v.status === "阻塞");
  if (bad.length === 0) break;
  log(`实机返修第 ${round} 轮：${bad.length} 条未通过`);
  const serviceFixer = agent(
    `返修员·服务端·${round}`,
    "你按实机证据修服务端/表；修完重启服务端并让静态门槛退出 0。做不到就如实说。禁止出网。",
  );
  const assetFixer = agent(
    `返修员·资产·${round}`,
    "你按实机证据修资源包/清单；修完跑清单门槛。做不到就如实说。禁止出网。",
  );
  let sf: FixResult;
  try {
    sf = await serviceFixer.ask<FixResult>(
      `${ENV}

实机未通过条目：
${JSON.stringify(bad)}

先判断是服务端/表问题还是资源问题；服务端问题在这里修：
- 修代码/表/L1 逻辑；重启服务端；跑 py_compile 与 verify_plan2。
- 灰域问题先看 requests.log 与 logcat，确认是键缺失、校验失败、重复发奖还是资源加载。
返回 FixResult（changed/gate/notes）。`,
    );
  } catch (err) {
    sf = { changed: [], gate: `未执行（${String(err)}）`, notes: "服务端返修代理调用失败，本轮无服务端改动。" };
  }
  let af: FixResult;
  try {
    af = await assetFixer.ask<FixResult>(
      `${ENV}

实机未通过条目：
${JSON.stringify(bad)}

若涉及资源/清单，在这里修：
- 修 bundle/manifest/keys；跑 verify_manifest_full + manifest_diff。
- 若确认纯服务端问题，返回 changed=[] 并说明。
返回 FixResult。`,
    );
  } catch (err) {
    af = { changed: [], gate: `未执行（${String(err)}）`, notes: "资产返修代理调用失败，本轮无资源改动。" };
  }
  fixes.push(sf, af);
  const py = await pyCompile();
  const p2 = await plan2Gate();
  const mf = await manifestGate();
  log(`返修 ${round} 门槛：py_compile=${py.exitCode} plan2=${p2.exitCode} manifest=${mf ? mf.exitCode : "missing"}`);
  const affected = ROUNDS.filter((r) => r.ids.some((id) => bad.some((v) => v.id === id)));
  for (const r of affected) {
    const mine = ITEMS.filter((i) => r.ids.includes(i.id));
    const text = mine.map((i) => `第 ${i.id} 项 ${i.title}：${i.test}`).join("\n");
    let res: LiveRound | null = null;
    let errText = "";
    try {
      res = await agent(
        `复测组·${r.name}·${round}`,
        "你在真机上复测返修后的条目并截图。看到什么写什么。禁止出网。不改宿主时间。",
      ).ask<LiveRound>(
        `${STAGE}

返修后复测：${r.name}
${text}

每条至少一张截图（round${round}_i<条目号>_<序号>.png）。返回 LiveRound。`,
      );
    } catch (err) {
      errText = String(err);
      log(`复测组·${r.name}·${round} 未能启动（${errText}），沿用返修前结论并标未覆盖`);
    }
    if (res) {
      for (const v of res.verdicts) {
        const idx = verdicts.findIndex((old) => old.id === v.id);
        if (idx >= 0) verdicts[idx] = v;
        else verdicts.push(v);
        report(v, "plan9");
      }
    } else {
      for (const it of mine) {
        const old = verdicts.find((v) => v.id === it.id);
        const v: Verdict = {
          id: it.id,
          title: it.title,
          status: "未覆盖",
          evidence: `返修第 ${round} 轮已执行，但复测代理未能启动（${errText}）；本项最后一次结论：${old ? `${old.status} · ${old.evidence}` : "无"}。`,
          shot: old ? old.shot : "",
        };
        const idx = verdicts.findIndex((o) => o.id === v.id);
        if (idx >= 0) verdicts[idx] = v;
        else verdicts.push(v);
        report(v, "plan9");
      }
    }
  }
}

phase("写报告并清理截图");
const reporter = agent(
  "报告员",
  "你写本轮报告与机读状态；只写 docs/，不改代码/资源。报告必须逐项列证据与结论，不隐瞒未通过项。禁止出网。",
);
let reportResult: CleanupReport = {
  reportPath: REPORT,
  statusPath: STATUS,
  deletedCount: 0,
  freedBytes: 0,
  manifest: MANIFEST,
  notes: "报告员未执行",
};
try {
  reportResult = await reporter.ask<CleanupReport>(
    `${ENV}

输入：
- 计划：${PLAN}
- 契约：${JSON.stringify(contracts.map((c) => ({ area: c.area, doc: c.docPath, unknowns: c.unknowns })))}
- 服务端实施：${JSON.stringify(implResults)}
- 资源实施：${JSON.stringify(assetResults)}
- 环境：${JSON.stringify(prep)}
- 实机结论：${JSON.stringify(verdicts)}
- 返修：${JSON.stringify(fixes)}
- 静态复核：${JSON.stringify(staticReview)}

任务：
1. 写 D:/claude/gf/gfserver/${REPORT}：结论摘要（每项 通过/失败/阻塞/未覆盖）、逐项表（证据：截图名 + 画面观察 + handlers.py:行号/表号/命令输出）、仍未解决清单与原因、契约未知项。
2. 写 D:/claude/gf/gfserver/${STATUS}：同源机读状态。
3. 不要删除任何文件（清理由下一位做）。
返回 CleanupReport（reportPath/statusPath；deletedCount=0）。`,
  );
} catch (err) {
  log(`报告员未能启动（${String(err)}），改用内置汇总产物`);
}

const cleaner = agent(
  "截图清理员",
  "你只清理本轮截图缓存。先清单后删除，只删 PNG 截图，不动日志/文本/工具/美术源。禁止出网。",
);
let cleanupResult: CleanupReport;
try {
  cleanupResult = await cleaner.ask<CleanupReport>(
    `${ENV}

报告已写到 D:/claude/gf/gfserver/${REPORT}。

清理要求：
1. 先列清单 D:/claude/gf/gfserver/${MANIFEST}：范围 D:/claude/gf/gfserver/${SHOTS}/**/*.png、D:/claude/gf/gfserver/docs/shots_r13/**.png（若有残留）、D:/claude/gf/gfserver/server/_s*.png、D:/claude/gf/gfserver/server/logs/_final_client*.png。
2. 只删上述 PNG；不要动 tools/_art、tools/_batch1、tools/*.png、apk_cn、.ab、.json、.log、.md。
3. 删完 ls/find 验证；统计删除数与释放字节。
4. 返回 CleanupReport（deletedCount/freedBytes/manifest/notes）。`,
  );
} catch (err) {
  cleanupResult = {
    reportPath: reportResult.reportPath || REPORT,
    statusPath: reportResult.statusPath || STATUS,
    deletedCount: 0,
    freedBytes: 0,
    manifest: MANIFEST,
    notes: `清理代理未能启动：${String(err)}；截图由主会话补清理`,
  };
  log(`清理代理未能启动（${String(err)}），截图改由主会话补清理`);
}

function relWorkspace(p: string): string {
  const prefix = "D:/claude/gf/gfserver/";
  return p.startsWith(prefix) ? p.slice(prefix.length) : p;
}

const reportPath = relWorkspace(reportResult.reportPath || REPORT);
let published = false;
const reportFiles = await files.glob(reportPath);
if (reportFiles.length > 0) {
  try {
    await artifact.file("plan9-report", reportPath, {
      title: "第 9 轮修复与实机验收报告",
      description: "融合演习/电池/活动关卡/图鉴/皮肤/灰域探查的逐项证据与结论。",
      primary: true,
    });
    published = true;
  } catch {
    published = false;
  }
}
if (!published) {
  const lines: string[] = ["# 第 9 轮修复与实机验收报告（自动汇总）", ""];
  for (const it of implResults.flatMap((r) => r.items)) {
    lines.push(`- 第 ${it.id} 项 ${it.title}：${it.status} —— ${it.evidence}`);
  }
  for (const v of verdicts) {
    lines.push(`- 第 ${v.id} 项 ${v.title}：${v.status} —— ${v.evidence}`);
  }
  lines.push("", `截图清理：删除 ${cleanupResult.deletedCount} 张、释放 ${cleanupResult.freedBytes} 字节。`);
  await artifact.markdown("plan9-report-md", lines.join("\n"), {
    title: "第 9 轮修复与实机验收报告",
  });
}

const allImplItems = implResults.flatMap((r) => r.items);
const passCount = verdicts.filter((v) => v.status === "通过").length;
const failCount = verdicts.filter((v) => v.status === "失败").length;
const blockCount = verdicts.filter((v) => v.status === "阻塞").length;
const missCount = verdicts.filter((v) => v.status === "未覆盖").length;

return {
  conclusion: `第 9 轮完成：服务端实施 ${allImplItems.filter((i) => i.status === "已修").length} 条（未修 ${allImplItems.filter((i) => i.status === "未修").length}/阻塞 ${allImplItems.filter((i) => i.status === "阻塞").length}）；实机通过 ${passCount} 条、失败 ${failCount} 条、阻塞 ${blockCount} 条、未覆盖 ${missCount} 条；独立复核 disputes ${staticReview.disputes.length} 条；截图清理删除 ${cleanupResult.deletedCount} 张、释放 ${cleanupResult.freedBytes} 字节。报告见 ${reportPath}。`,
  findings: [
    ...allImplItems.map((i) => ({
      where: "gfserver/server/handlers.py",
      what: `第 ${i.id} 项 ${i.title}：${i.status}`,
      evidence: i.evidence,
      status: i.status === "已修" ? ("verified" as const) : ("unconfirmed" as const),
      severity: i.status === "已修" ? ("low" as const) : ("medium" as const),
    })),
    ...verdicts.map((v) => ({
      where: v.shot || "gfserver/server/handlers.py",
      what: `第 ${v.id} 项 ${v.title}：${v.status}`,
      evidence: v.evidence,
      status: v.status === "通过" ? ("verified" as const) : ("unconfirmed" as const),
      severity: v.status === "失败" ? ("high" as const) : v.status === "通过" ? ("low" as const) : ("medium" as const),
    })),
    ...contractReview.disputes.map((d) => ({
      where: "docs/DAILY_CONTRACT.md",
      what: `契约争议：${d.key} — ${d.value}`,
      evidence: d.evidence,
      status: "unconfirmed" as const,
      severity: "medium" as const,
    })),
  ],
  verified: [
    `契约取证：${contracts.map((c) => c.docPath).join("、")}；复核 approved=${contractReview.approved}`,
    `静态门槛：py_compile=${staticPy.exitCode}、verify_plan2=${staticPlan2.exitCode}、manifest=${staticManifest ? staticManifest.exitCode : "missing"}`,
    `实机环境：ready=${prep.ready}、serverRunning=${prep.serverRunning}、loggedIn=${prep.loggedIn}、serial=${prep.serial}`,
    `实机逐组：通过 ${passCount}、失败 ${failCount}、阻塞 ${blockCount}、未覆盖 ${missCount}`,
    `截图清理：删除 ${cleanupResult.deletedCount} 张、释放 ${cleanupResult.freedBytes} 字节，清单 ${MANIFEST}`,
  ],
  notCovered: [
    `只覆盖 ITEMS 列出的 ${ITEMS.length} 项；其他界面/系统未在本轮验收`,
    `未进入实机验收的条目：${ITEMS.filter((i) => !verdicts.some((v) => v.id === i.id)).map((i) => i.id).join("、") || "无"}`,
    `契约未定项：${contracts.flatMap((c) => c.unknowns).join("；") || "无"}`,
  ],
};
