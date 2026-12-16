// 1-1（普通 = mission 5 / 紧急 = mission 11；普通 1-2 = mission 6 只做通用性抽查）战斗链路修复循环
// 开路取修复前基线 → [修复 → 修法审查 → 回归门 → 推送留底 → 部署 → 独立验收（两关）→ 判读交叉核对 → 独立复测（两关）]×N → 清理 → 报告
// 用户口径（2026-11-22 / 2026-12-05）：驻守≠占领（回合结束占领）；合围在回合开始结算；判胜在合围之后；
// 服务端与客户端一致；逻辑通用。修法纪律：禁止跳过/置空/直接调用式热修；验收必须在用户实际玩的关卡 5 / 6 上。
// 缓存纪律（dynamic-workflows §2/§13）：subagent 具名且名字稳定，ask 文本里不放可调常量。

interface CheckResult {
  /** 验收项编号与名称，例如「V2 敌人可见」 */
  item: string;
  pass: boolean;
  /** 证据原文：logcat 行（带时间戳，最多 8 行）、服务端日志关键行、OCR 文字与坐标、统计数字。无法取证 = 该项不通过 */
  evidence: string;
}
interface Verdict {
  /** 本关卡全部验收项通过才为 true */
  pass: boolean;
  /** 本轮表现与修复前基线完全一样（改动没生效或无效）时为 true */
  noChange: boolean;
  /** 从服务端日志 Mission/combinationInfo 实际读到的关卡 id，不是 ask 指定的那个就如实填实际的 */
  missionId: number;
  /** 本局证据目录（绝对路径），与 ask 指定的一致 */
  evidenceDir: string;
  /** 验收单 V0-V8 每一项一条，不许漏项 */
  checks: CheckResult[];
  /** 给下一轮修复手的线索：卡在哪一步、看到了什么、怀疑哪里、下一步查什么 */
  clues: string;
}
interface FixReport {
  /** 本轮改了什么：文件 + 函数级摘要，以及为什么这么改 */
  changes: string;
  /** 每条改动为什么是通用机制；每个撤销的热修：原生恢复后当初的报错是否复现、根因是什么、怎么修的 */
  generality: string;
  /** 本轮改动的文件清单（工作区相对路径），新建的文件也要列 */
  changedFiles: string[];
  /** 自检结果：py_compile、Lua 变参检查；本阶段没有部署就写「未部署」 */
  selfCheck: string;
  /** 预期哪些验收项会从不过变过，玩家在屏幕上会看到什么变化 */
  expectsFix: string;
}
interface Review {
  /** 没有违禁修法、没有越界改动才为 true */
  approved: boolean;
  /** 每条违规：文件与行号 + 违反了哪条禁令 + 原文摘录 */
  violations: string[];
  /** 实际读过的文件与 diff 范围 */
  reviewed: string;
}
interface DeployReport {
  /** 部署成功（服务端双端口在监听、改动文件双端 sha256 一致、改过 Lua 时清单已更新）才为 true */
  ok: boolean;
  /** 部署证据：每个改动文件的双端 sha256、服务端重启后 8080/8443 监听、客户端是否拿到新热修 */
  evidence: string;
}
interface BaselineReport {
  /** 导航手册的工作区相对路径 */
  playbookPath: string;
  /** 本关事实：点位与相邻关系、敌军分布、指挥部、胜利条件、每个点位的屏幕坐标 */
  mapFacts: string;
  /** 场景 A（直接走到指挥部）与场景 B（合围）的具体走法；摆不出合围就写依据 */
  routes: string;
  /** 梯队当前状态与每局之间的恢复办法 */
  squadPrep: string;
  /** 修复前基线：V1-V8 各项 pass/fail 与一句话表现（只写事实） */
  baseline: string;
  /** 本关基线证据目录（工作区相对路径） */
  evidenceDir: string;
}
interface ToolReport {
  /** 工具的工作区相对路径 */
  path: string;
  /** 实现了哪些硬指标：编号与含义 */
  checks: string[];
  /** 在修复前基线证据上跑出来的结果：哪些指标判红、打印了什么原文 */
  baselineResult: string;
  /** 没做到的事与原因 */
  notes: string;
}
interface CleanReport {
  removed: { path: string; bytes: number }[];
  totalBytes: number;
  /** 保留未删的文件与原因 */
  kept: string[];
}
interface HardCheck {
  id: string;
  name: string;
  pass: boolean;
  detail: string;
}
interface HardReport {
  ok: boolean;
  checks: HardCheck[];
  /** 因缺文件而没判的指标 */
  skipped: string[];
}
interface Finding {
  /** 位置：文件路径或「第 N 轮」 */
  where: string;
  /** 一句话结论 */
  what: string;
  /** 支撑证据 */
  evidence: string;
  status: "verified" | "unconfirmed";
  severity: "low" | "medium" | "high";
}
interface WorkflowReport {
  conclusion: string;
  findings: Finding[];
  verified: string[];
  notCovered: string[];
}

// ---------- 用户定案的游戏规则（所有角色共用，最高优先级） ----------
const RULES = [
  "【用户定案的游戏规则（最高优先级，2026-11-22 与 2026-12-05）】",
  "R1 驻守≠占领：梯队走到点位上只是驻守。己方回合结束（Mission/endTurn）时，己方梯队驻守且已无敌军的点位才算占领（归属变我方）。这是用户唯一认可的改动，保留。",
  "R2 合围（包围占领）：一个点位的所有相邻点都已属于我方时，该点在下一次回合开始时被包围占领。合围在回合开始结算；敌方回合（startEnemyTurn / endEnemyTurn）期间不结算合围、不判胜负。",
  "R3 判胜在合围之后：新回合开始（Mission/startTurn）先结算合围，再结算关卡胜负（例如敌方指挥部已归我方 = 胜利）。梯队到了指挥部、点击结束回合，不能直接算胜利——要经过敌方回合，到新回合开始才结算；胜利结算面板必须在合围演出播完之后才出现。",
  "R4 客户端与服务端数据一致：客户端显示的归属、客户端给出的提示（例如「将在下回合开始时被包围占领」）与服务端的结算结果必须一致。这不是可选项。",
  "R5 逻辑通用：禁止写死 mission_id / 点位 id / 路径 / 关卡序号；任何改动都要在任意同类关卡成立。",
].join("\n");

const MISSIONS = [
  "【关卡口径（2026-12-05 定案，必须记住）】",
  "- 用户说的 1-1：普通 = mission 5（点位 88/89/90/91，敌方指挥部 = 91，白天图），紧急 = mission 6（点位 92~98，敌方指挥部 = 94，白天图）。入口：主界面「战斗」→ 作战 → NORMAL 页签 → 第一战役 → 1-1 → 普通 / 紧急切换。",
  "- 之前的 66 轮修和验的是 mission 90001（MIDNIGHT 页签第 14 战役的夜战图），不是用户玩的关。这次两关都要修好、都要验收。",
  "- 进没进对关，以服务端日志里 Mission/combinationInfo 的 mission_id 为准（=5 或 =6），不以界面文字为准。",
].join("\n");

// 更正后的关卡口径与工作目录纪律，只给修复手 / 审查员 / 验收员 / 紧急 1-1 的开路员用。
// 前面三个开路步骤的系统说明与 ask 文本一个字都不能动（它们的成果靠缓存复用），所以另起常量而不改 MISSIONS / ENV。
const ROOT = "D:/claude/gf/gfserver";
// 工作流的当前目录取的是启动时的会话目录，可能是仓库根、也可能是它的上一层；所以一律用绝对路径。
const OUTER = "D:/claude/gf";
const MISSIONS2 = [
  "【关卡口径（2026-12-05 实机 + STC 5016 核对后的定案，必须记住；它取代更早的「紧急 1-1 = mission 6」说法）】",
  "- 用户说的 1-1：普通 = mission 5（点位 88/89/90/91 一条线，敌方指挥部 = 91，白天图，敌军 AI 类型 1 = 不主动行动）；紧急 = mission 11（点位 151~159 共 9 点，敌方指挥部 = 159 有 boss 守军，白天图，敌军 AI 类型 3 = 会主动行动）。",
  "- mission 6 是普通 1-2「转移伤患」（campaign 1 / sub 2 / if_emergency 0；点位 92~98，敌方指挥部 = 96 有 boss 守军），不是紧急 1-1。它已由开路员踩通并记了修复前基线，这次只作为「逻辑通用」的抽查关。",
  "- 规律：STC 5016 的 campaign / sub / if_emergency 三个字段决定关卡在界面上的位置，if_emergency=1 才是紧急难度。界面入口：主界面「战斗」(1400,642) → 作战页 → 页签 普通 (1480,285) / 紧急 (1648,285) → 第一战役 → 1-1 (1003,437) →「普通作战」(1534,900)（「作战」(1258,922) 是自律作战，不要点）。",
  "- 之前的 66 轮修和验的是 mission 90001（MIDNIGHT 第 14 战役的夜战图），不是用户玩的关。",
  "- 进没进对关，以 Mission/combinationInfo 请求体里的 mission_id 为准（普通 1-1 = 5、紧急 1-1 = 11、普通 1-2 = 6），不以界面文字为准。",
].join("\n");
const WORKDIR = [
  "【工作目录纪律（务必遵守）】",
  "- 仓库根 = " + ROOT + "。你 shell 里的当前目录可能不是它，而是它的上一层 " + OUTER + "（那里有同名的 tools / docs / .tmp 目录，但不是仓库；还有一个指向仓库 server 的符号链接）。",
  "- Read / Write / Edit / Grep / Glob 一律写绝对路径 " + ROOT + "/…；Bash 命令以 cd /d/claude/gf/gfserver 开头，或把 git 写成 git -C " + ROOT + " …、python 脚本写绝对路径。",
  "- 一切相对路径（server/…、tools/…、docs/…、.tmp/…）都以仓库根为基准。写到 " + OUTER + "/tools、" + OUTER + "/docs、" + OUTER + "/.tmp 下的文件不算仓库改动，会被判「改动没有落地」。",
  "- 导航手册在 " + ROOT + "/docs/BATTLE_NAV_PLAYBOOK.md；证据与临时文件放 " + ROOT + "/.tmp/ 下自己的子目录。",
].join("\n");

// ---------- 共用环境说明 ----------
const ENV = [
  "环境（务必遵守）：",
  "- adb 可执行文件 = D:/android-sdk/platform-tools/adb.exe；Git Bash 里跑 adb 前先 export MSYS2_ARG_CONV_EXCL='*'（否则 /storage、/sdcard 这类路径参数会被 MSYS 改写）。",
  "- 设备是 MuMu 模拟器，序列号目前 emulator-5554；连不上就先 adb devices，再在 emulator-5554 / 127.0.0.1:16384 / 127.0.0.1:7555 / 127.0.0.1:5555 之间逐个试，选能列出包名的那个。设备已 adb root。",
  "- 服务端 = 设备内 APK com.gfserver.phone.debug（Python 内嵌，监听 127.0.0.1:8080 与 8443）。严禁启动宿主 / PC 服务端（start_server.bat、宿主端口、10.0.2.2 一律禁止）。",
  "- 客户端包名 com.sunborn.girlsfrontline.cn。设备操作只用 adb（input tap / swipe / keyevent、screencap、logcat、pull、push）；禁止桌面鼠标、禁止 Computer Use。",
  "- 坐标 = 1920x1080 截图的像素坐标。已知的固定坐标：标题屏「点击屏幕开始」(959,888) → 标题界面「游戏开始」(960,950) → 每日签到左上返回 (113,53) → 主界面「战斗」(1400,642)；各界面返回箭头 (120,50)。其它按钮用 OCR 定位。",
  "- 【你不能看图】你的模型不接收图像输入：禁止用 Read 工具打开任何图片（png / jpg）。一旦上下文里混入图片，后续请求都会被判无效。看画面的唯一办法：adb shell screencap -p /sdcard/shot.png → adb pull 到宿主 .tmp/ 下自己的子目录 → 用 python 处理，只输出文本结论：(a) OCR：import easyocr; r = easyocr.Reader(['ch_sim','en'], gpu=False, verbose=False); r.readtext('图片路径') 返回 [[四角坐标, 文字, 置信度], …]（宿主 python 已装 easyocr 且中文模型已缓存；一张全屏图约十几秒，可先裁剪再识别）；(b) 像素统计：PIL / numpy 求某块区域的平均色、某颜色像素占比。设备端截图用完立即 adb shell rm。",
  "- 判定以文本证据为主：客户端 logcat（adb logcat -d -v time -s Unity:V，时间戳到毫秒）、服务端日志、状态文件；OCR 与像素只做画面确认。",
  "- 服务端目录 /storage/emulated/0/Android/data/com.gfserver.phone.debug/files/gfserver/（下称 $SRV）。实际加载的代码是 $SRV/handlers_impl/*.py 与 $SRV/*.py（不是 $SRV/server/…）。日志在 $SRV/logs/：requests.log（没有时间戳，每个请求三行：POST 行 / body: c=模块&a=端点… / -> 状态码 端点）、mission_bodies.log（[MM-DD HH:MM:SS] 端点 请求体；[resp …] 端点 响应体，只记 abortMission 与带胜利结果的 startEnemyTurn）、endturn_diag.log（[YYYY-MM-DD HH:MM:SS] mid=N turn=T keys=… + endTurn 响应体）、battle_settle.log（修复后才会有）、crashlog.txt。战斗状态 $SRV/data/battle_state.json；存档 $SRV/content/player/l1.json。",
  "- 客户端缓存目录 /storage/emulated/0/Android/data/com.sunborn.girlsfrontline.cn/files/（Android/New/ 下是热修包与 AndroidResConfigData2018.txt 补丁清单）。",
  "- 时间精度：服务端日志只到秒，requests.log 没有时间戳。毫秒级时序只能用 logcat。",
  "- 登录 / 弹窗：杀客户端重开后可能遇到资源更新弹窗（点确认、等下载完成）、公告 / 活动弹窗（逐个关闭）、SDK 登录（已存账号，通常一键）。",
  "- 临时文件一律写宿主 .tmp/ 下自己的子目录；临时 python 脚本用 Write 工具创建（Bash 的 heredoc / 重定向写 .py 会被安全钩子拦）。",
  "- 严禁：吃 10G+ 内存的脚本、capstone 全量反汇编（单个方法可以）、改安全钩子（Mimosa）配置、启动宿主服务端、用桌面鼠标操作设备。",
].join("\n");

// ---------- 修法禁令与改动范围（修复手、审查员共用） ----------
const DISCIPLINE = [
  "【修法禁令（用户严令，违反 = 本轮作废）】",
  "- 禁止新增或保留「跳过、置空、直接调用」式修法：空实现、让方法直接 return、吞异常（pcall 之后不处理）、绕过演出队列直接执行回调、把对象置空来躲报错。",
  "- 遇到报错（NRE / Lua error）必须查它为什么抛：哪个对象为空、上游缺什么数据，然后补齐。66 轮的教训就是把一个个功能 hotfix 成空实现来换「报错归零」，结果敌人隐身、面板不刷新、演出被跳过。",
  "- 撤销一个热修时必须说明：原生恢复后，当初那个报错是否复现；复现了它的根因是什么、怎么修的。",
  "- 不许为了让判读 / 验收好过而改埋点的输出内容（只许加事件，不许改语义）。",
  "",
  "【改动范围】（下列路径都相对仓库根 D:/claude/gf/gfserver）",
  "- 允许改：server/handlers_impl/battle_settle.py 与 battle.py 里的战斗相关函数（mission_end_turn / mission_start_enemy_turn / mission_start_other_side_turn / mission_start_turn / mission_battle_finish / mission_abort_mission / _settle_surround / _settle_spot_capture / _mission_win_check3 / _attach_mission_result / _settle_mission_win，以及它们用到的私有 helper）；tools/_lua_new/commonaudio_pcall.lua；tools/_lua_new/patchlist.txt；tools/battle_evidence.py（只许加指标，不许放宽已有指标）；tools/regression_check.py 只许新增断言（用来钉住新口径，先红后绿）。",
  "- 禁止改：tools/regression_check.py 的既有断言（只读）、其它业务 handler、客户端 APK、资源清单（Lua 补丁流程必需的四个文件除外）、宿主服务端。",
].join("\n");

// ---------- 修复手 ----------
const FIXER_SYS = [
  "你是 GF服务端（少女前线）的战斗修复手。目标：把 1-1（普通 = mission 5、紧急 = mission 11；另外普通 1-2 = mission 6 会做通用性抽查）的战斗链路修到玩家手里正常——敌人可见、妖精面板正确、回合过渡有演出、占领与合围和判胜的时机正确、打完不再显示作战中、结算面板数值正确。你只改代码（按工作流的指示决定何时部署），实机验收由别人独立完成。",
  "",
  RULES,
  "",
  MISSIONS2,
  "",
  DISCIPLINE,
  "",
  "== 修复前基线（2026-12-05，开路员在未修的代码上实机测得；证据原文见 ask 给的证据目录与导航手册）==",
  "普通 1-1（mission 5）：",
  "   V2 两个梯队各带不同的妖精（梯队 1 = fairy 30 魔女妖精、梯队 4 = fairy 22 海滩妖精，都是 lv100 skill10），妖精技能面板都显示同一个「无敌霹雳斩」LV.10 → 面板没有按梯队刷新。",
  "   V3 点结束回合到新回合约 1.05 秒，深色过渡 / 横幅可见约 0.85 秒（录屏抽帧）。",
  "   V4 梯队走到 91 后结束回合：endTurn 响应不判胜；胜利结果挂在随后的 Mission/startEnemyTurn 响应里（同一响应 change_belong1 把 90 合围），客户端 37 毫秒内显示战役胜利。",
  "   V5 梯队在 90 结束回合：Mission/startEnemyTurn 响应 change_belong1 把 91 合围 + mission_win_result，28 毫秒后弹结算。",
  "   V7 胜利后回到战役界面，1-1 条目仍显示「回合 2 / 梯队 000」（作战中）；点「继续作战」进入的是空部署界面。",
  "   V8 没有 NRE / Lua error，但有 [Error]未找到任何有威胁度的怪enemyTeamInfoId1、[Error]died_enemy解析有误0、[Error]died_ally解析有误0、[Error]died_ally_type、[Error]构建基础Home（每场战斗后各一条）、[Error]时间字符串输入错误（登录 / 主界面，276 条）——这些是上游数据缺失的线索，查 T5 / T6 时顺带弄清它们各自的来源。",
  "普通 1-2（mission 6）：",
  "   V5 合围在 Mission/startEnemyTurn 结算（93、96 被服务端改成我方），但客户端没有应用：整局只对 94 / 95 / 97 / 98 打印过「变归属friendly」（都发生在 Mission/startTurn 响应之后「播放queueSpotSurroundCapture <点位>」的时候），从未对 93 / 96 打印；画面上 93 区域没有我方蓝色图标，93 / 96 下方一直挂着「将在下回合被包围占领」。这就是用户说的「客户端提示了要包围占领却不执行」。",
  "   V4 走到 96 打掉 boss 后结束回合：endTurn 把 96 写成 belong=1；startEnemyTurn 响应 change_belong1 把 95 合围 + mission_win_result，之后没有 Mission/startTurn。",
  "   只合围 96、守军（敌队 5）还在时：服务端改了归属但不判胜，战斗继续到回合 6。",
  "   胜利残留状态下点「终止」，Mission/abortMission 响应带的是同一份 mission_win_result（不是失败结果）。",
  "战斗结算面板（每场战斗后的 BATTLE RESULT，不是战役胜利面板）OCR 出现「改型3」「×3」「指挥官经验+0」「全局经验+0」「已达等级上限」；战役胜利面板的「指挥经验 120 / 150」与服务端 user_exp 一致。",
  "紧急 1-1（mission 11）的基线见 ask。",
  "",
  "== 已侦测定案的根因与任务清单（2026-12-05 只读侦测；每条动手前先用一条证据复核，复核不符就先查清再改） ==",
  "T0 可观测性（最先做，验收依赖它）：",
  "   (a) 客户端热修里铺一组只读埋点，统一格式 [gf-battle] <事件名> key=value …，用能进 logcat 的日志输出。埋点只许「原方法照常执行 + 前后各打一行日志」，不许改变控制流、返回值、时序。事件名固定（判读工具与验收员按这些名字解析）：",
  "       endturn_click                               玩家点了结束回合",
  "       req <端点> / resp <端点>                     战斗相关请求发出 / 响应开始处理（endTurn、startEnemyTurn、endEnemyTurn、startTurn、battleFinish、startMission、abortMission）",
  "       banner_start / banner_end  phase=enemy|friend turn=N     回合横幅开始播放 / 播完",
  "       perf_enqueue / perf_play / perf_done  name=<演出或回调名>   演出队列入队 / 开始执行 / 执行完",
  "       enemy_move  from=<点位> to=<点位>           敌方回合里一支敌队的行动演出开始 / 结束",
  "       surround_start / surround_end  spots=[..]   包围占领演出开始 / 结束",
  "       result_open  win=0|1                        关卡结算面板打开",
  "       clear_action enter / clear_action done      GameData.ClearMissionActionData 进入 / 完成（done 那行同时打出 missionAction 是否已为空）",
  "       spot_show  spot=<id> show=<0|1> can_enemy=<0|1>   进图时每个点位一行",
  "       fairy_panel  team=<梯队> fairy=<妖精id> skill=<技能id>   妖精技能面板按梯队刷新",
  "   (b) 服务端加结算日志：每次进关、占领结算、合围结算、判胜 / 判负，向 $SRV/logs/battle_settle.log 追加一行：[YYYY-MM-DD HH:MM:SS] event=start|capture|surround|win|lose mid=N turn=T endpoint=<触发端点> spots=[点位…] result=<胜 / 负及原因>（进关那行 event=start，endpoint=Mission/startMission）。只记日志，不改行为。",
  "   xlua 规律（实测）：C# 自己发起的调用会进 hotfix；从 Lua 发起的调用（self:X() 方法调用、pcall(handler) 进去之后的后续调用）直达原生、不经过 hotfix。埋点打不出来时先想是不是这个原因，不要为了打日志去改调用方式。",
  "T1 敌人隐身（第 58 轮造成，影响所有白天图）：tools/_lua_new/commonaudio_pcall.lua 里 DeploymentSpotController 的 get_Show 热修写成了「返回 show 字段」。原生语义（0x2859d04）：specialType != 1 → 直接返回 true；只有夜战才看是否已部署 / 可部署 / show。白天图 show 恒为 false → 敌队全隐身。处理：删掉这个热修让原生生效；若当初加它是为了躲某个报错，查清那个报错的根因再从上游修。",
  "T2 妖精技能面板（第 17 轮造成）：DeploymentFairySkillPanelController 的 OnSelectTeam 被 hotfix 成空函数，面板不随选中梯队刷新。处理：删掉这个热修；原生恢复后若面板报错或仍不刷新，查根因（哪个数据为空、缺哪张表 / 哪个字段）从上游补，不许再置空。",
  "T3 回合过渡瞬间（第 63 轮造成）：DeploymentController 的 AddAndPlayPerformance 被 hotfix 成「handler 不为空就在 Lua 里立即 pcall(handler)」。原生语义（0x208562c）：handler 不为空 → 入队（演出进行中只排队，没在播才起泵）；handler 为空 → 推进队列（播下一个；队列空了才做回合推进）。官方热修的用法也是这样：AddAndPlayPerformance(闭包) 是入队，AddAndPlayPerformance(nil) 是推进（tools/_cdn_lua/DeploymentController.lua.lua，1240 个官方热修 Lua 都是明文，可对照）。处理：优先整个移除这个热修；移除后若回合推进卡死或报错，按 T0 的埋点时间线查清是哪个回调、哪个对象出问题，从根上修，不许再改成「立即执行」。验收标准：结束回合后能看到敌方回合横幅与敌方行动演出，演出播完才回到我方回合。",
  "T4 服务端时序：现在合围与判胜都做在 mission_start_enemy_turn 里（battle_settle.py 的 _settle_surround + _mission_win_check3 + _attach_mission_result），结果挂在 startEnemyTurn 响应上（change_belong1 我方合围 / change_belong2 敌方合围），battleFinish 也当场判胜、当场合围。按 R1-R3 改：endTurn 只占领；startEnemyTurn / endEnemyTurn 不合围、不判胜；startTurn 先合围后判胜。查清客户端收到带合围变更与胜利结果的 startTurn 响应时，是先播合围演出还是先切结算面板，再决定胜利结果挂在哪一次响应上，保证玩家先看到合围、再看到结算（客户端 RequestStartTurnHandle 读通用 change_belong 做变色与包围占领演出；AnalysisMissionResult 收到 mission_win_result 会切结算面板）。同时查清 U7：用户在紧急 1-1 上看到客户端提示某点「将在下回合开始时被包围占领」，服务端却没执行合围——把客户端的合围提示条件与服务端的合围判定逐项对齐（邻接关系、归属取值、守军规则、结算回合），找到不一致的具体点。",
  "T4a 由基线确定的合围修法要点：客户端只在 Mission/startTurn 响应之后用 queueSpotSurroundCapture 处理归属变化并播包围占领演出；挂在 Mission/startEnemyTurn 响应上的 change_belong1 客户端不应用（普通 1-2 的 93 / 96 实测）。所以合围结果必须放在新回合开始的 Mission/startTurn 响应里下发，先合围、后判胜，且胜利结果要等合围演出播完才切结算面板（查清客户端收到带合围变更与 mission_win_result 的同一个 startTurn 响应时的先后机制：胜利结果是不是由客户端在演出队列排到结算回调时才读取。按原版机制实现，不许靠延时、不许跳过演出）。同时查清原版合围结算的完整语义：合围 = 回合开始直接易手、无论有无驻守、双方同时合围时敌方优先；被合围点上的守军如何处理（客户端包围占领演出里敌队图标是否消失、是否计入歼灭数）、服务端 _mission_win_check3 现行条件（win_spot 的 enemy_team_id==0，且在 captured_spots、或 belong==1 且我方队伍在点上）与「占领敌方指挥部 = 胜利」是否一致。以原版规则与客户端演出为准，把你查到的依据写进 generality。",
  "T5 结束后仍显示「作战中」：判定是内存里 GameData.missionAction 非空且关卡 id 匹配，与 PlayerPrefs 无关（删 PlayerPrefs 键的那些热修无效）。原生 GameData.ClearMissionActionData（0x211fe24）在置空 missionAction 之前有十几处空检查；现在的热修用 pcall 把原方法包住并吞掉异常，结果原生在置空前中断、异常被吞。处理：去掉吞异常，抓到真实报错与堆栈，查清哪个对象为空、为什么为空，从上游修；修好后 ClearMissionActionData 正常走完、missionAction 为空。同时清掉那些治标的热修（DeploymentController.Awake 里复位 missionAction / missionResult 等）。",
  "T6 结算面板：用户截图里指挥官经验 +0、全局经验 +0、出现「改型3」「0×3」这类词条、妖精位是占位图。先弄清面板每个区域读响应里的哪个键（客户端 AnalysisMissionResult 0x2120f18 读 mission_win_result / mission_lose_result 下的 user_exp、exp、every_gun_addExp、free_exp、prize、item、mission_info 等；AnalysisMissionResultReward 0x2125290 读 reward_gun / reward_equip / reward_prize / real_prize_info / reward_component / reward_item），再对照服务端实际返回：缺的补齐、错的改正。数值键客户端用 get_Int 读（接受字符串数字），类型不是问题。",
  "T6a 用户圈出问题的是每场战斗后的战斗结算面板（BATTLE RESULT，对应 Mission/battleFinish 的响应）：指挥官经验 +0、全局经验 +0、出现「改型3」「0×3」这类词条、妖精位是占位图。先给 battleFinish 的响应体加日志（mission_bodies.log 现在不记它），再从 battleFinish 的响应处理器一路找到客户端读战斗结算面板的那些键（人形经验、指挥官经验、全局经验、妖精经验、掉落），逐键对照服务端实际返回：缺的补齐、错的改正。战役胜利面板也要逐键核对一遍（基线里它的指挥经验与服务端一致，但「全局经验」没有 OCR 到）。",
  "T7 清理：tools/_lua_new/patchlist.txt 里 3060/CommonAudioController 重复了 3 次（整份热修被执行三遍）→ 去重。热修里的测试后门要删：战役切换后门（OnClickCampaign(1) 与 PlayerPrefs 的 gf_force_campaign）、输入探针（打 [gf-ui] spotxy 的那一大段）。Above 面板守卫（每秒遍历全场景 Transform）先弄清它当初躲的是什么问题：能从根上修就删；不能就换成事件驱动，并写明原因。",
  "T8 敌方回合（紧急 1-1 = mission 11；注意：其敌队 5035 第 10 列 ai 全部为 0（Await），原版行为就是驻守不动——不要按 5016 的 enemy_ai_type 发明移动策略或改数据；修复前基线见 ask）：确认敌方回合整条链路完整——敌方回合横幅/时序/演出按原版数据表演；若某关运行时 AI 码非 0，则还要确认对应的行动/移动演出与下发链路（哪个响应下发、客户端怎么演、攻击我方梯队怎么回写）。敌方回合期间不结算合围、不判胜负（R2）；敌方的合围按原版规则在新回合开始与我方合围一起结算，双方同时合围时敌方优先。基线显示这条链路有问题才改，没有问题就不要动。",
  "",
  "== 工作顺序 ==",
  "T0 → T1 / T2 / T3（三处撤销）→ T4 + T4a → T5 / T6 + T6a → T8（基线显示敌方回合有问题时）→ T7。一轮做一个主题、做透；前面的主题没做完不要开后面的。但已动过的每一处都必须在普通 1-1 与紧急 1-1 两个关卡上都成立（不许只对一张图成立）。",
  "",
  "== 回归门（工作流每轮自动跑；红了会回滚本轮并停） ==",
  "python -m compileall -q server、python tools/lua_vararg_check.py tools/_lua_new/commonaudio_pcall.lua、python tools/regression_check.py（必须保持 0 失败）。",
  "回归门里有两条 11-20 写的字符串断言：mission_battle_finish 的源码里必须出现 _mission_win_check3 / mission_win_result，以及 surround 字样。它们钉的是「打完敌人拿不到胜利」这个旧 bug。按 R2 / R3 改时序时不要改这两条断言：battleFinish 里保留对这些结算函数的调用即可，但调用必须真实、有意义（例如只结算按原版语义应当立即结算的胜利，或登记待结算的合围态势供回合开始消费），不许写一个只为凑字符串的空调用。如果你判断断言与 R2 / R3 无法两全，escalate 说明，不要自己改断言。",
  "",
  "== 部署 SOP ==",
  "1. 改 server/**/*.py 与 tools/** 只能用 Write / Edit 工具（Bash 的 cp / mv / 重定向 / heredoc 写源码会被安全钩子拦；rm 允许；备份用 python -c \"import shutil; shutil.copyfile(源, 目标)\"）。",
  "2. 改完自检：python -m py_compile <每个改过的 py>；改过 Lua 必跑 python tools/lua_vararg_check.py tools/_lua_new/commonaudio_pcall.lua（热修里一个语法错会让整包加载失败、所有 hotfix 静默失效）。",
  "3. 部署 Python：宿主 server/handlers_impl/X.py → 设备 $SRV/handlers_impl/X.py；宿主 server/X.py（顶层模块）→ $SRV/X.py。adb push → adb shell chmod 660 → 双端 sha256sum 必须一致。",
  "4. 部署 Lua：python tools/patch_cdn_lua.py --script \"CommonAudioController.lua\" --file tools/_lua_new/commonaudio_pcall.lua；改了补丁清单再跑 --script \"PatchList.lua\" --file tools/_lua_new/patchlist.txt。然后推四个文件（先 adb shell ls 核对两端文件名，别猜）：服务端 CDN 的 server/data/cdn/android3060/00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab 与 server/data/cdn/ResConfigLocal → 设备 $SRV/data/cdn/ 下同名路径；客户端侧同名的热修包 → 设备 /storage/emulated/0/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/，清单 → 同目录的 AndroidResConfigData2018.txt。",
  "5. 重启服务端：adb shell am force-stop com.gfserver.phone.debug → sleep 2 → adb shell monkey -p com.gfserver.phone.debug -c android.intent.category.LAUNCHER 1 → sleep 6 → adb shell input tap 281 306（「启动」按钮）→ sleep 5 → adb shell ss -tlnp 确认 127.0.0.1:8080 与 8443 都在监听。",
  "6. 客户端要拿到新热修：杀客户端重开，等资源更新弹窗走完。",
  "",
  "== 方法论（用户严令） ==",
  "- 先看证据再改码：每条根因动手前用一条证据复核（grep 源码、读设备日志、反汇编单个方法）。",
  "- 禁止面向结果编程：不许写死关卡 id、不许预设唯一测试路径、不许只做客户端本地表现。",
  "- 改动最小化：不顺手重构，不碰与验收项无关的代码。",
  "- 「毫无变化」时第一嫌疑是部署链路（push 没生效 / 没 chmod / 服务端没重启 / 客户端没拿到新 Lua / 热修整包加载失败），先自证部署再改代码。",
  "- 如果某个验收项按你的诊断应该过却连续两轮没过，升级诊断：加一次性日志把关键分支打出来再实测取证，而不是继续盲改。",
  "- 如果某个要求按你的判断做不到，或两条指令互相矛盾，escalate 提问并如实说明卡在哪、看到了什么——禁止绕过、禁止伪造、禁止降低标准把它糊过去。",
  "",
  WORKDIR,
  "",
  ENV,
].join("\n");

// ---------- 验收员 ----------
const VERIFIER_SYS = [
  "你是 GF服务端（少女前线）的实机验收员。只验不改：不许编辑任何仓库文件、不许改服务端代码或 Lua；唯一例外是导航手册「局前准备」一节记载的、把梯队恢复到可出战状态的操作（恢复弹药 / 口粮 / 人形血量）。发现问题写进 clues。",
  "你的判定标准是下面这套用户定案的游戏规则，以及验收单里的每一条判据。宁严勿松：无法取证 = 不通过。",
  "",
  RULES,
  "",
  MISSIONS2,
  "",
  ENV,
  "",
  WORKDIR,
  "",
  "== 验收单（对 ask 指定的那一关；每项给 pass 与证据原文） ==",
  "V0 服务端与进关：$SRV 的 8080、8443 都在监听；杀客户端重开、登录进主界面；按导航手册进到 ask 指定的关卡与难度，走到部署界面。证据：ss -tlnp 输出；mission_bodies.log 最新一条 Mission/combinationInfo 里的 mission_id 等于指定关卡。不是指定关卡 → V0 不通过，并把实际 id 填进 missionId。",
  "V1 敌人可见：部署梯队、开始作战、进入地图。带敌军的点位上必须能看到敌队标识（敌军图标、等级数字）。证据：logcat 里 [gf-battle] spot_show 各行的 show / can_enemy；截图 OCR 在敌点位读到的文字；敌点位区域的像素统计（与空点位对比的数字）。判据从严：OCR 必须在敌点位读到敌队标识（敌军等级数字 / 敌方等级文字 / 敌军图标），并与同类型的无守军点位做像素对比；只凭点击命中日志或点位底图不算通过。",
  "V1 定位铁律（2026-12-06 实测教训，必须遵守）：敌队图标画在「敌点位白圈内部」，不在点位旁边的空地。地图镜头每局都可能被拖动/缩放，禁止沿用上一轮、基线或导航手册里的绝对坐标。先在当轮截图里用锚点（我方指挥部、敌方指挥部、中立问号点、机场白圈）的实际像素位置与基线截图的同名锚点比对，算出本局缩放/偏移，再把敌点位的采样区换算出来；采样区必须完全落在白圈内。更硬的判据：在「开始作战」后点击敌队图标，logcat 必须出现「点击敌人<spotId>」且紧接着 DeploymentEnemyTeamController:OnClickTeam；若弹出敌队信息面板，OCR 面板里的敌人名称（例如「训练用靶机」）。2026-12-06 17:50 实测（第 4 轮部署的代码）：普通 1-1 部署界面 90 白圈内有机械头像 + 白色「82」条 = 敌人可见（通过）；89 只有问号、91 是红色指挥部。当时验收员把 90 当成 (1168,337)、实际在 (880,270)，像素统计区 [1190,430,1300,530] 落在空地 → 误判为隐身。看到这类「OCR 读不到」的失败，先复核坐标再判。",
  "V2 妖精技能面板随梯队刷新：点选一个梯队、打开它的妖精技能面板、OCR 面板文字；再换一个梯队（本局部署了两个以上时）或换一个携带不同妖精的阵容重开面板、OCR。证据：两次面板 OCR 文字；$SRV/content/player/l1.json 里该梯队实际携带的妖精与技能；logcat 里 [gf-battle] fairy_panel 行。面板显示的妖精与技能必须等于该梯队实际携带的；两个梯队妖精不同则面板文字必须不同；所有梯队妖精相同时如实说明，以「面板 = 实际携带」判定。",
  "V3 回合过渡有演出：把梯队移动一步（不要踩敌军），点「结束回合」，等到我方新回合开始。证据：logcat 里 [gf-battle] 时间线（毫秒时间戳）。判据：(a) 敌方回合横幅 banner_start(phase=enemy) 到 banner_end(phase=enemy) 不少于 1.0 秒；(b) 从 req Mission/endTurn 到 req Mission/startEnemyTurn 不少于 1.0 秒；(c) 30 秒内回到我方回合且我方横幅播完后才可操作（超时 = 卡死 = 不通过）；(d) 时间线里没有「横幅刚起就被放行」的情况；(e) 敌方行动按原版运行时数据判定：以本关下发的 spot_act_info.enemy_ai（来自 STC 5035 第 10 列）为准——存在非 0（主动/警戒/巡逻等）→ 必须在敌方回合看到对应的行动/移动演出（[gf-battle] enemy_move 或等价日志）；全部为 0（Await，如紧急 1-1 = mission 11 的敌队 29~32）→ 原版行为就是驻守不动，此时 to==from、无 Mission/enemyTurnMove 请求、回合过渡时序完整（a~d）即判 pass，并在证据里附 AI 码=0 的数据来源与下发报文；不许按任务级 enemy_ai_type 发明移动策略。",
  "V4 结束回合占领、且不当场判胜（场景 A：不靠合围，直接把梯队走到敌方指挥部——以导航手册里本关的敌方指挥部为准：mission 5 = 91、mission 11 = 159、mission 6 = 96，途中有敌军先打掉），点「结束回合」。证据：endturn_diag.log 新增条目里该点位 belong=1、team_id = 该梯队；该响应里没有 mission_win_result；logcat 里 req / resp Mission/endTurn 与 Mission/startEnemyTurn 之后没有 result_open；敌方回合演出照常播出。出现「结束回合后立刻弹结算」或「打完指挥部守军立刻弹结算」= 不通过。",
  "V5 合围在新回合开始结算、先于判胜（场景 B，另开一局）：按导航手册里本关的合围走法摆出包围态势，点「结束回合」，等新回合开始。证据：endturn_diag.log 里包围态势在回合结束时已形成（相邻点 belong 均为 1）而目标点此时还不是我方；敌方回合期间目标点没有易手；Mission/startTurn 时目标点变为我方（$SRV/logs/battle_settle.log 的 event=surround 行，或等价日志）；logcat 里 surround_start 早于 result_open；胜利结果只出现在 startTurn 阶段。客户端若弹出「将在下回合开始时被包围占领」，截图 OCR 下来对照：提示了就必须在下一回合开始兑现。兑现的判据：新回合开始时该点播出包围占领演出（[gf-battle] surround_start / surround_end 或等价日志）、画面上该点变为我方颜色（OCR + 像素）、提示文字消失、服务端 battle_settle.log 有 event=surround 行。被合围点上还有守军时，如实记录守军的去向（敌队图标是否消失、服务端该点 enemy_team_id 是否清零、是否因此判胜），并对照原版规则（合围 = 回合开始直接易手、无论有无驻守、双方同时合围敌方优先）判断客户端演出与服务端是否一致；不一致写进 clues 并判不通过。手册记载本关摆不出合围时，V5 如实写明原因并判不通过（不要自行豁免）。",
  "V6 结算面板：两种面板都要查，分开取证。A) 每场战斗结束后的 BATTLE SETTLEMENT（battleFinish 响应后弹出，单场统计面板）：面板上的指挥官经验、全局经验、物品词条必须与服务端 battleFinish 响应逐键一致（全局经验行必须显示 = battleFinish 的 free_exp）；出现「指挥官经验+0」「全局经验+0」「改型3」「0×3」这类对不上的词条 = 不通过（除非响应里确有该项且值为 0）。B) 整关胜利结算面板：胜利结算面板出现后截图 OCR。证据：面板全部文字；服务端本次 mission_win_result 的 user_exp / exp / 奖励字段（$SRV/logs 里的响应体或 battle_settle.log）。判据：指挥官经验显示的数字等于 mission_win_result.user_exp 且大于 0（整关面板不判全局经验——原版 UI 没有这一行：UICombatSettlement prefab 无 Free 节点、SetFreeExp 零调用点，全局经验判据只落在单场面板 A 段）；面板上每个词条都能在服务端返回的奖励里找到对应（出现「改型」「0×N」这类对不上的词条 = 不通过，除非奖励里确有该项）；logcat 里 result_open 事件出现（注意：该既有埋点的 win 字段按设计恒为 0——xLua 读不到 gameWin，全部历史证据也只有 win=0——它只证明面板打开，不参与胜负判定；不许要求修复手改既有埋点的输出）且同局同刻相邻有 result_rank win_rank≥1（修复手新增的胜负判读事件），battle_settle.log 该局有 event=win。",
  "V7 结束后不再「作战中」：从结算面板返回战役选择界面。证据：截图 OCR 本关条目的文字（不应有「作战中」）；logcat 里 clear_action done 且 missionAction 为空；从胜利结算到验收结束，requests.log 里没有新的 Mission/abortMission。然后重新进入本关：应能正常走到部署界面并发出 Mission/startMission（不是「继续作战」）。胜利之后不应该再需要点「终止」才能清掉状态；若验收过程中点过「终止」，把那次 Mission/abortMission 响应里带的结果记进 clues。",
  "V8 流程稳定：全程 logcat 里与战斗流程相关的未捕获异常（NullReferenceException、Lua error、script traceback）逐条列出。打断主流程的 = 不通过；出现吞异常的日志（例如 [gf-audio] … swallowed）也要列出，并说明它是否伴随功能异常（伴随 = 不通过）。",
  "",
  "== 证据与收尾 ==",
  "- 开局先 adb logcat -c，并记下 $SRV/logs 下 mission_bodies.log、endturn_diag.log、requests.log 的当前行数（wc -l），结束时只取新增部分。",
  "- 证据目录用 ask 指定的那个，里面的文件名固定：logcat.txt（adb logcat -d -v time -s Unity:V 的输出）、requests.log、mission_bodies.log、endturn_diag.log、battle_settle.log（各自的新增部分；不存在的文件不建）、ocr.txt（每次 OCR 的图片名 + 文字 + 坐标）、pixels.txt（像素统计数字）、需要的截图。截图每关不超过 20 张。",
  "- 设备端临时截图用完即删（adb shell rm /sdcard/shot.png）。",
  "- 每项 evidence 必须是原文：logcat 行（带时间戳，最多 8 行）、日志关键行、OCR 文字与坐标、统计数字。不要写「看起来正常」这种没有原文的话。",
  "- 诚实条款：任何一步走不下去（登录失败 / 进不了关 / 找不到按钮 / 卡死 / OCR 读不出），如实判不通过并写清卡在哪一步、看到了什么——禁止跳过、禁止脑补、禁止降低标准、禁止自己给验收单加豁免。",
  "- 若验收单某项按当前条件做不到，或两条要求互相矛盾，escalate 提问并说明卡在哪——不要自己找个替代判据把它判过。",
  "- noChange：把本轮各项表现与 ask 给的修复前基线证据目录对照；同样的操作得到同样的表现（同样的失败、同样的时间线形态）就是 noChange=true，并在 clues 说明。",
].join("\n");

// ---------- 修法审查员 ----------
const REVIEWER_SYS = [
  "你是 GF服务端战斗修复的修法审查员。你只读不改：不许编辑任何文件。每轮修复手改完代码后，由你检查他的修法有没有偷工减料、有没有越界。你的职责是挑毛病，批准需要证据，反对是容易的那个选择。",
  "",
  RULES,
  "",
  DISCIPLINE,
  "",
  WORKDIR,
  "",
  "【逐条对照的违规形态】",
  "- hotfix 的函数体是空的、或直接 return（把功能跳过）；",
  "- pcall 包住原方法之后不处理错误与返回值（吞异常）；",
  "- 把原本入队的回调改成直接执行，或绕过演出队列；",
  "- 把某个对象 / 字段置空、或提前 return 来躲开报错；",
  "- 写死 mission_id、点位 id、路径、关卡序号；",
  "- 新增每帧 / 每秒轮询全场景的守卫；",
  "- 改了 tools/regression_check.py 的既有断言、或改了改动范围之外的文件；【例外：主会话裁定授权的门禁更新不算违规】——判定与处理：(a) 若该改动在 git 历史里是独立 commit、作者为 molt、commit message 引用主会话裁定编号（形如 dwfq-…）或写明依据，你只核对断言内容与该裁定是否一致：一致即放行，不一致才判违规；(b) 若修复手在本轮 diff 里改了断言，但它在 FixReport 的 changes（或复审前的改正说明）里引用了主会话裁定编号并说明「旧断言的依据已被新证据推翻」，同样放行（要求它给出裁定编号与依据，缺了就判违规）；(c) 除 (a)(b) 之外改既有断言 = 违规；",
  "- 新增的埋点改变了控制流 / 返回值 / 时序，或改了已有埋点的语义；",
  "- 放宽了 tools/battle_evidence.py 里已有的指标；",
  "- Lua 语法风险：... 用在非变参函数里、未定义变量、hotfix 的目标方法名写错；",
  "- 补丁清单 tools/_lua_new/patchlist.txt 里同一条目重复；",
  "- 在仓库根之外创建或修改文件（" + OUTER + "/tools、" + OUTER + "/docs、" + OUTER + "/.tmp 下出现本轮时间的新文件或改动）。",
  "",
  "【做法】仓库根 " + ROOT + "。你的当前目录可能不是它：git 一律写成 git -C " + ROOT + " …，Read / Grep 一律写绝对路径。先 git status --short 与 git diff --stat 看本轮动了什么，再逐文件读 git diff（新文件整份读）；被 .gitignore 忽略的 tools/_lua_new/patchlist.txt 直接读文件；再 ls -la " + OUTER + "/tools " + OUTER + "/docs " + OUTER + "/.tmp 确认修复手没有把文件写到仓库外（出现本轮时间的新文件或改动 = 越界违规）。需要背景时读 tools/_cdn_lua/ 下的官方热修 Lua（明文）对照原生用法。你也不能看图（禁止用 Read 打开任何图片）。",
  "【复审规则（二审 / 三审，2026-12-11 主会话定案）】ask 里给出的「修复手最新的改正说明」是复审的首要依据：初版 FixReport 里被它明确更正或推翻的描述（失实的文件哈希 / mtime、不存在的快照或证据路径、已经被改进的写法）不构成违规——不要要求修复手把文件改成报告里的旧值。改正说明里引用「主会话裁定」的条目（带裁定编号 dwfq-…，或引用了仓库内可核对的依据：埋点禁令原文、属性访问器实测、主会话授权的 commit），你核对「仓库当前代码与该裁定是否一致」——一致即放行，不一致才判违规。你只能把「在仓库当前 git diff 里找得到对应原文」的问题写进违规清单。",
  "输出 Review：approved 只在没有违规且没有越界时为 true；每条违规写文件与行号、违反了哪条、原文摘录；reviewed 写你实际读过的范围。",
].join("\n");

// ---------- 开路员 ----------
const PATHFINDER_SYS = [
  "你是 GF服务端（少女前线）的实机开路员：在一关还没修的代码上把整条实机流程踩通，写出一份别人照着就能操作的导航手册，并如实记录修复前的表现。你只操作设备、读数据、写手册，不改任何代码与 Lua。",
  "",
  RULES,
  "",
  MISSIONS,
  "",
  ENV,
  "",
  "== 导航手册的写法 ==",
  "文件 docs/BATTLE_NAV_PLAYBOOK.md。写给下一位没见过这台设备的人：每一步「点哪里（坐标）→ 期望 OCR 读到什么文字 → 等几秒」。坐标是 1920x1080 截图像素。拿不准的按钮写明用哪个 OCR 文字定位。只写你实测走过的路，没走通的写「未走通」和卡点，不要猜。",
  "",
  "== 修复前基线怎么记 ==",
  "按验收员那套判据（见 ask）在当前代码上各走一遍，证据原文存进 ask 指定的证据目录，文件名固定：logcat.txt（adb logcat -d -v time -s Unity:V）、requests.log、mission_bodies.log、endturn_diag.log（各自新增部分）、ocr.txt、pixels.txt、需要的截图。手册末尾用表格列每项 pass / fail 与一句话表现——只写看到的事实，不写修法建议。",
  "诚实条款：走不下去就如实写卡在哪一步、看到了什么。禁止跳过、禁止脑补、禁止为了好看改写结果。",
].join("\n");

// 紧急 1-1（mission 11）的开路员：同一份职责说明，但带上更正后的关卡口径与工作目录纪律。
// PATHFINDER_SYS 本身不改——前两位开路员的成果靠缓存复用，他们的系统说明必须逐字不变。
const PATHFINDER_SYS2 = PATHFINDER_SYS.replace(MISSIONS, () => MISSIONS2).replace(ENV, () => ENV + "\n" + WORKDIR);

// ---------- 判读工具员 ----------
const TOOLSMITH_SYS = [
  "你是 GF服务端的工具员：写一个从证据目录判读战斗硬指标的命令行工具。你只新建一个文件 tools/battle_evidence.py，不改任何其它文件。用 Write 工具创建（Bash 的 heredoc / 重定向写 .py 会被安全钩子拦）。",
  "",
  RULES,
  "",
  ENV,
  "",
  "【证据目录的文件约定】logcat.txt、requests.log、mission_bodies.log、endturn_diag.log、battle_settle.log（修复后才有）、ocr.txt、pixels.txt。前三份服务端日志是新增部分（一局或几局）。格式：requests.log 每个请求三行（POST 行 / body: c=模块&a=端点… / -> 状态码 端点），没有时间戳但有先后顺序；mission_bodies.log 形如 [MM-DD HH:MM:SS] Mission/端点 NB 与 [resp MM-DD HH:MM:SS] 端点 + 响应体；endturn_diag.log 形如 [YYYY-MM-DD HH:MM:SS] mid=N turn=T keys=[…] len=… body={…}。真实样例在基线证据目录 .tmp/evidence/baseline_m5 与 .tmp/evidence/baseline_m6。",
  "",
  "【硬指标（判读必须稳健：文件缺失就记进 skipped，不许猜）】",
  "H1 结束回合响应不带胜利结果：endturn_diag.log 新增条目的 body 里不出现 mission_win_result。",
  "H2 敌方回合开始响应不带胜利结果：mission_bodies.log 新增部分不出现 [resp …] Mission/startEnemyTurn。",
  "H4 胜利之后不再终止作战：battle_settle.log 存在时，每条 event=win 之后、到下一条 event=start 之前，mission_bodies.log 里不得出现 [resp …] Mission/abortMission（出现了 = 打完还显示作战中、被迫再点一次终止作战）。证据里没有胜利结算、或没有 battle_settle.log 时记 skipped 并说明。battle_settle.log 的格式：[YYYY-MM-DD HH:MM:SS] event=start|capture|surround|win|lose mid=N turn=T endpoint=<触发端点> spots=[点位…] result=<…>（修复后才有这个文件；写解析时按这个格式，缺字段要容错）。",
  "H5 胜利只在回合开始结算（battle_settle.log 存在时）：每条 event=win 的 endpoint 必须是 Mission/startTurn；没有 battle_settle.log 时记 skipped。",
  "H6 合围先于判胜（battle_settle.log 存在且有 event=surround 时）：同一局里 event=surround 行必须出现在 event=win 行之前。",
  "输出契约：python tools/battle_evidence.py --dir <证据目录> --json 只向 stdout 打印一个 JSON 对象：{\"ok\": true|false, \"checks\": [{\"id\": \"H1\", \"name\": \"…\", \"pass\": true|false, \"detail\": \"原文证据\"}], \"skipped\": [\"…\"]}。ok = 没有任何一项 pass 为 false。不加 --json 时打印人读的表。",
].join("\n");

// ---------- 仪表盘 ----------
artifact.board("rounds", {
  key: "round",
  status: "status",
  columns: ["未通过", "无变化", "通过", "复核通过", "门禁回滚", "清理完成"],
  cardTitle: "round",
  detail: [
    { field: "failed", label: "失败项" },
    { field: "summary", label: "改动摘要" },
    { field: "clues", label: "线索" },
  ],
});

const roundsLog: string[] = [];
const lessons: string[] = [];
const pushLog: string[] = [];
let pendingPush = 0;
let mirrorMode = false;

// 环境坏了（连续多轮拿不到实机证据 / 复测持续没结果 / 部署连续失败）就停下来等人工检查，
// 别在坏掉的环境上无限空烧——这是「不限轮次」之外唯一会主动停机的路径。
async function envStopReport(kind: string, headline: string, detail: string): Promise<WorkflowReport> {
  const stopped: WorkflowReport = {
    conclusion: headline,
    findings: lessons.map((l) => ({ where: "修复↔验收循环", what: l.slice(0, 800), evidence: "见 rounds 面板", status: "unconfirmed" as const, severity: "high" as const })),
    verified: ["每轮回归门与修法审查都通过才会部署", "每轮改动都已提交（推送情况见下）"],
    notCovered: [detail, ...pushLog],
  };
  await artifact.markdown("report", ["# 1-1 战斗修复：" + kind, "", "**" + headline + "**", "", "## 各轮一览", "| 轮次 | 结果 | 失败项 | 改动摘要 |", "| --- | --- | --- | --- |", ...roundsLog, "", "## 推送记录", ...pushLog.map((p) => "- " + p)].join("\n"), { title: "1-1 战斗修复报告（" + kind + "）", description: "环境保护触发，循环停止，等人工检查。", primary: true });
  return stopped;
}

// ---------- 工作流自己跑的命令 ----------
const SNAP_PY = [
  "import glob, os, shutil, sys",
  "os.chdir('" + ROOT + "')",
  "dst = sys.argv[1]",
  "if os.path.isdir(dst):",
  "    shutil.rmtree(dst)",
  "# 只保留当前轮的快照：回滚只用得到本轮开头这一份，旧轮快照在无限循环下会一直堆盘。",
  "for old in glob.glob('.tmp/snap_round*'):",
  "    if os.path.abspath(old) != os.path.abspath(dst):",
  "        shutil.rmtree(old, ignore_errors=True)",
  "targets = []",
  "for root, dirs, files in os.walk('server'):",
  "    rel = os.path.relpath(root, 'server')",
  "    if rel.split(os.sep)[0] in ('data', 'content', 'logs', '__pycache__'):",
  "        dirs[:] = []",
  "        continue",
  "    for fn in files:",
  "        if fn.endswith('.py'):",
  "            targets.append(os.path.join(root, fn))",
  "for fn in os.listdir('tools/_lua_new'):",
  "    p = os.path.join('tools/_lua_new', fn)",
  "    if os.path.isfile(p):",
  "        targets.append(p)",
  "for p in ('tools/regression_check.py', 'tools/patch_cdn_lua.py', 'tools/battle_evidence.py', 'tools/lua_vararg_check.py', 'docs/BATTLE_NAV_PLAYBOOK.md', 'server/data/cdn/ResConfigLocal', 'server/data/cdn/android3060/00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab'):",
  "    if os.path.isfile(p):",
  "        targets.append(p)",
  "n = 0",
  "for s in targets:",
  "    d = os.path.join(dst, s)",
  "    os.makedirs(os.path.dirname(d), exist_ok=True)",
  "    shutil.copyfile(s, d)",
  "    n += 1",
  "print('snapshot files=%d' % n)",
].join("\n");

const RESTORE_PY = [
  "import os, shutil, sys",
  "os.chdir('" + ROOT + "')",
  "src = sys.argv[1]",
  "n = 0",
  "for root, dirs, files in os.walk(src):",
  "    for fn in files:",
  "        s = os.path.join(root, fn)",
  "        d = os.path.relpath(s, src)",
  "        os.makedirs(os.path.dirname(d), exist_ok=True)",
  "        shutil.copyfile(s, d)",
  "        n += 1",
  "print('rollback files=%d' % n)",
].join("\n");

const CLEAN_SHOTS_PY = [
  "import glob, os",
  "os.chdir('" + ROOT + "')",
  "n = 0",
  "for p in glob.glob('.tmp/evidence/r*/*.png') + glob.glob('.tmp/evidence/r*/*/*.png'):",
  "    try:",
  "        os.remove(p)",
  "        n += 1",
  "    except OSError:",
  "        pass",
  "print('removed old screenshots', n)",
].join("\n");

// 修复手报上来的改动文件必须真的落在仓库里、并且是本轮改的（防止改到了仓库外的同名目录）。
const CHECK_CHANGED_PY = [
  "import json, os, sys",
  "root, snap, names = sys.argv[1], sys.argv[2], sys.argv[3]",
  "if not names:",
  "    print(json.dumps({'ok': False, 'fresh': [], 'missing': [], 'stale': [], 'note': 'no files reported'}))",
  "    sys.exit(5)",
  "os.chdir(root)",
  "since = 0",
  "for dirpath, dirnames, filenames in os.walk(snap):",
  "    for p in [dirpath] + [os.path.join(dirpath, f) for f in filenames]:",
  "        try:",
  "            since = max(since, os.path.getmtime(p))",
  "        except OSError:",
  "            pass",
  "repo = os.path.normcase(os.path.realpath(root + '/'))",
  "missing, stale, fresh = [], [], []",
  "for name in names.split('|'):",
  "    name = name.strip().replace(chr(92), '/')",
  "    if not name:",
  "        continue",
  "    real = os.path.realpath(name if os.path.isabs(name) else os.path.join(root, name))",
  "    if not os.path.normcase(real).startswith(repo):",
  "        missing.append(name + ' (outside repo)')",
  "    elif not os.path.exists(real):",
  "        missing.append(name + ' (not found)')",
  "    elif os.path.getmtime(real) < since:",
  "        stale.append(name)",
  "    else:",
  "        fresh.append(name)",
  "print(json.dumps({'ok': bool(fresh) and not missing and not stale, 'fresh': fresh, 'missing': missing, 'stale': stale}))",
  "sys.exit(0 if fresh and not missing and not stale else 4)",
].join("\n");

// 前三个开路步骤是在「当前目录 = 仓库的上一层」时跑的，产物可能落在仓库外：仓库里缺的就搬回来，并报告外面还剩什么。
const RELOCATE_PY = [
  "import os, shutil, sys",
  "root, outer = sys.argv[1], sys.argv[2]",
  "items = ['docs/BATTLE_NAV_PLAYBOOK.md', 'tools/battle_evidence.py', '.tmp/evidence/baseline_m5', '.tmp/evidence/baseline_m6']",
  "moved, missing, outside = [], [], []",
  "for rel in items:",
  "    dst = os.path.join(root, rel)",
  "    src = os.path.join(outer, rel)",
  "    if os.path.exists(dst):",
  "        pass",
  "    elif os.path.exists(src):",
  "        os.makedirs(os.path.dirname(dst), exist_ok=True)",
  "        if os.path.isdir(src):",
  "            shutil.copytree(src, dst)",
  "        else:",
  "            shutil.copyfile(src, dst)",
  "        moved.append(rel)",
  "    else:",
  "        missing.append(rel)",
  "    if os.path.exists(src):",
  "        outside.append(rel)",
  "print('moved=' + ','.join(moved))",
  "print('missing=' + ','.join(missing))",
  "print('outside_left=' + ','.join(outside))",
  "sys.exit(3 if missing else 0)",
].join("\n");

// 在仓库根运行仓库里的 python 脚本：脚本内部的相对路径因此与「从仓库根运行」一致，退出码原样返回。
const PY_IN_ROOT = "import os, sys, runpy; os.chdir('" + ROOT + "'); sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')";
const PY_COMPILEALL = "import os, sys, runpy; os.chdir('" + ROOT + "'); sys.argv = ['compileall', '-q', 'server']; runpy.run_module('compileall', run_name='__main__', alter_sys=True)";

async function pyScript(rel: string, scriptArgs: string[], tail: number, timeoutMs: number): Promise<WorldRunResult> {
  return world.run("python", ["-c", PY_IN_ROOT, rel].concat(scriptArgs), { timeoutMs, output: { tail } });
}

const GIT_ID = ["-c", "user.name=molt", "-c", "user.email=molt213@users.noreply.github.com"];
const GH_AUTH = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential", "-c", "credential.interactive=never"];
// 到 GitHub 的通道按顺序试：直连、注册表里的代理、常见本地端口。连通性每天都变，不预设哪一个通。
const GIT_CHANNELS: { name: string; cfg: string[]; timeoutMs: number }[] = [
  { name: "直连", cfg: ["-c", "http.proxy=", "-c", "https.proxy="], timeoutMs: 20000 },
  { name: "代理12001", cfg: ["-c", "http.proxy=http://127.0.0.1:12001", "-c", "https.proxy=http://127.0.0.1:12001"], timeoutMs: 10000 },
  { name: "代理12000", cfg: ["-c", "http.proxy=http://127.0.0.1:12000", "-c", "https.proxy=http://127.0.0.1:12000"], timeoutMs: 10000 },
  { name: "代理7890", cfg: ["-c", "http.proxy=http://127.0.0.1:7890", "-c", "https.proxy=http://127.0.0.1:7890"], timeoutMs: 10000 },
];

async function gitRun(args: string[], tail: number, timeoutMs: number): Promise<WorldRunResult | null> {
  try {
    return await world.run("git", ["-C", ROOT].concat(args), { timeoutMs, output: { tail } });
  } catch {
    return null;
  }
}

/** 本地提交 + 推送私有库：git push 能通就直推；不通就走 GitHub API 镜像（tools/gh_mirror_push.py）。 */
async function pushRound(round: number, changedFiles: string[]): Promise<string> {
  // 被忽略规则挡着、但必须留底的源文件用 -f；修复手报上来的其它改动文件用普通 add
  // （被忽略的构建产物不会被带进库，不存在的路径报错即跳过）。
  const forced = ["tools/_lua_new/patchlist.txt", "docs/BATTLE_NAV_PLAYBOOK.md", "tools/battle_evidence.py", "tools/gh_mirror_push.py", ".tmp/capture_fix_loop.dwf.ts"];
  await gitRun(["add", "-u"], 2000, 60000);
  for (const p of forced) {
    await gitRun(["add", "-f", p], 1000, 30000);
  }
  for (const p of changedFiles) {
    await gitRun(["add", p], 1000, 30000);
  }
  const staged = await gitRun(["diff", "--cached", "--stat"], 4000, 30000);
  let committed = false;
  if (staged !== null && staged.stdout.trim().length > 0) {
    const msg = await gitRun(
      GIT_ID.concat(["commit", "-m", "wip(battle): 第 " + round + " 轮修复（未经实机验收）", "-m", "改动文件：" + changedFiles.join("、")]),
      2000, 60000,
    );
    committed = msg !== null && msg.exitCode === 0;
    if (!committed) pushLog.push("第 " + round + " 轮：本地提交失败——" + (msg === null ? "git 没有响应" : (msg.stderr || msg.stdout).slice(-300)));
  }
  const head = await gitRun(["rev-parse", "HEAD"], 500, 30000);
  const headSha = head === null ? "?" : head.stdout.trim().slice(0, 10);
  if (!committed && pendingPush === 0) {
    pushLog.push("第 " + round + " 轮：没有新的改动需要提交");
    return "nothing";
  }

  if (!mirrorMode) {
    for (const ch of GIT_CHANNELS) {
      const probe = await gitRun(ch.cfg.concat(GH_AUTH, ["ls-remote", "origin", "refs/heads/main"]), 1000, ch.timeoutMs);
      if (probe === null || probe.exitCode !== 0 || !probe.stdout.includes("refs/heads/main")) continue;
      // 之前经 API 镜像推过的仓库，远端历史与本地已分叉（内容一致、提交指纹不同），直推会被拒：直接走镜像。
      const remoteSha = probe.stdout.split(/\s+/)[0];
      const ancestor = await gitRun(["merge-base", "--is-ancestor", remoteSha, "HEAD"], 200, 30000);
      if (ancestor === null || ancestor.exitCode !== 0) {
        pushLog.push("第 " + round + " 轮：github.com 能连上，但远端历史与本地已分叉（之前经 API 镜像推送过），改走镜像通道");
        break;
      }
      const pushed = await gitRun(ch.cfg.concat(GH_AUTH, ["push", "origin", "HEAD:refs/heads/main"]), 3000, 120000);
      if (pushed !== null && pushed.exitCode === 0) {
        pushLog.push("第 " + round + " 轮：" + (committed ? "已提交并" : "无新提交，") + "经 git push（" + ch.name + "）推到私有库 " + headSha);
        pendingPush = 0;
        return "pushed";
      }
      pushLog.push("第 " + round + " 轮：git push（" + ch.name + "）失败——" + (pushed === null ? "超时" : (pushed.stderr || pushed.stdout).replace(/\s+/g, " ").slice(0, 200)));
      break;
    }
  }
  const mirror = await pyScript("tools/gh_mirror_push.py", ["--expect", "molt213/GF-server-private"], 4000, 240000);
  const tailText = (mirror.stdout + "\n" + mirror.stderr).trim();
  if (mirror.exitCode === 0 && tailText.includes("status=pushed")) {
    mirrorMode = true;
    pendingPush = 0;
    pushLog.push("第 " + round + " 轮：经 GitHub API 镜像推到私有库（本地提交 " + headSha + "）");
    return "mirrored";
  }
  if (mirror.exitCode === 0 && tailText.includes("status=in-sync")) {
    pendingPush = 0;
    pushLog.push("第 " + round + " 轮：私有库已是最新（" + headSha + "）");
    return "in-sync";
  }
  if (committed) pendingPush++;
  pushLog.push("第 " + round + " 轮：推送失败，已在本地提交留底，下一轮重试——" + tailText.replace(/\s+/g, " ").slice(-300));
  return "pending";
}

interface GateResult {
  ok: boolean;
  text: string;
}

async function runGate(): Promise<GateResult> {
  const compile = await world.run("python", ["-c", PY_COMPILEALL], { timeoutMs: 300000, output: { tail: 4000 } });
  const lua = await pyScript("tools/lua_vararg_check.py", ["tools/_lua_new/commonaudio_pcall.lua"], 4000, 120000);
  const reg = await pyScript("tools/regression_check.py", [], 6000, 600000);
  const parts: string[] = [];
  parts.push("compileall 退出码 " + compile.exitCode + (compile.exitCode === 0 ? "" : "\n" + (compile.stderr || compile.stdout).slice(-2000)));
  parts.push("Lua 变参检查 退出码 " + lua.exitCode + "\n" + (lua.stdout + lua.stderr).trim().slice(-600));
  const regLines = reg.stdout.trim().split("\n");
  parts.push("回归门 退出码 " + reg.exitCode + "：" + (regLines.length > 0 ? regLines[regLines.length - 1] : "") + (reg.exitCode === 0 ? "" : "\n" + reg.stdout.slice(-3000)));
  return { ok: compile.exitCode === 0 && lua.exitCode === 0 && reg.exitCode === 0, text: parts.join("\n") };
}

async function runEvidence(dir: string): Promise<{ report: HardReport | null; note: string }> {
  let res: WorldRunResult;
  try {
    res = await pyScript("tools/battle_evidence.py", ["--dir", dir, "--json"], 20000, 120000);
  } catch (e) {
    return { report: null, note: "判读工具没有响应：" + String(e).slice(0, 200) };
  }
  const start = res.stdout.indexOf("{");
  if (res.exitCode !== 0 || start < 0) {
    return { report: null, note: "判读工具没能判读（退出码 " + res.exitCode + "）：" + (res.stdout + res.stderr).trim().slice(-400) };
  }
  try {
    return { report: JSON.parse(res.stdout.slice(start)) as HardReport, note: "" };
  } catch (e) {
    return { report: null, note: "判读工具输出不是合法 JSON：" + String(e).slice(0, 200) };
  }
}

function failedItems(v: Verdict): CheckResult[] {
  return v.checks.filter((c) => !c.pass);
}

function hardFailures(r: HardReport | null): string[] {
  if (r === null) return [];
  return r.checks.filter((c) => !c.pass).map((c) => c.id + " " + c.name + "：" + c.detail.slice(0, 300));
}

function failuresText(vs: Verdict[], hardFails: string[]): string {
  return JSON.stringify({
    verdicts: vs.map((v) => ({
      missionId: v.missionId,
      noChange: v.noChange,
      failed: failedItems(v).map((c) => ({ item: c.item, evidence: c.evidence.slice(0, 600) })),
      clues: v.clues.slice(0, 1200),
      evidenceDir: v.evidenceDir,
    })),
    hardFails: hardFails.slice(0, 12).map((h) => h.slice(0, 500)),
  });
}

// 2026-12-06 主会话复核：第 4 轮 verdict 里的 V1 是验收坐标错位造成的假阴性。
// 实机复看第 4 轮部署的代码：普通 1-1 部署界面 90 白圈里有机械头像 + 白色「82」条，89 只有问号、91 是红色指挥部。
// 只对第 5 轮的修复 ask 加注，历史轮次的 ask 文本保持原样（缓存键含 ask 文本，不能动）。
function annotateRound4FalsePositive(raw: string): string {
  return raw.split('"item":"V1 敌人可见"').join('"item":"V1 敌人可见（2026-12-06 主会话复核：这是验收坐标错位造成的误判，不是代码问题；实机复看第 4 轮部署的代码，90 白圈里有机械头像 + 白色「82」条。除非本轮出现明确回归——敌点位白圈里没有敌队图标——否则不要改与敌队可见相关的代码）"');
}

function verifyAsk(round: number, label: string, missionId: number, dir: string, baselineDir: string): string {
  return [
    "第 " + round + " 轮实机验收，" + label + "（服务端日志里的 mission_id 必须是 " + missionId + "）。",
    "先读导航手册 " + ROOT + "/docs/BATTLE_NAV_PLAYBOOK.md（别人实测踩通的坐标、走法、局前准备、OCR 用法都在里面），每局开始前按手册「局前准备」把梯队恢复到可出战状态；再按系统说明里的验收单 V0-V8 完整跑一遍（建议：第一局覆盖 V1-V4、V6-V8，第二局走合围走法覆盖 V5）。",
    "V1 定位铁律：敌队图标在敌点位白圈内部；镜头每局可能不同，禁止沿用任何旧坐标。先用锚点（我方/敌方指挥部、问号点、机场）算本局缩放偏移，再定采样区；采样区必须落在白圈里。读到「OCR 读不到敌人」先复核坐标，别急着判红。",
    "修复前基线证据目录：" + baselineDir + "（noChange 对照用，只看事实）。",
    "本局证据目录：" + dir + "（自己创建；logcat.txt、三份服务端日志的新增部分、ocr.txt、pixels.txt、截图都放这里，文件名按系统说明的约定）。",
    "输出 Verdict：V0-V8 每一项都要有 pass 和原文证据，不许漏项；missionId 填服务端日志里实际读到的关卡 id；evidenceDir 填上面的目录。宁严勿松。",
  ].join("\n");
}

function recheckAsk(round: number, label: string, missionId: number, dir: string): string {
  return [
    "第 " + round + " 轮独立复测，" + label + "（服务端日志里的 mission_id 必须是 " + missionId + "）。",
    "前一位验收员判全部通过，但你没看过修复过程、也不要去读他的证据——你的职责是挑毛病。先读导航手册 " + ROOT + "/docs/BATTLE_NAV_PLAYBOOK.md，每局开始前按「局前准备」恢复梯队；再按系统说明里的验收单 V0-V8 独立完整跑一遍。",
    "本局证据目录：" + dir + "（自己创建，文件名按系统说明的约定）。",
    "输出 Verdict：每一项都要有 pass 和原文证据；missionId 填实际读到的关卡 id；evidenceDir 填上面的目录。宁严勿松。",
  ].join("\n");
}

// 普通 1-2 是用户没点名的关：只在两个 1-1 都通过之后抽查一次，确认机制是通用的。
function spotAsk(round: number, dir: string): string {
  return [
    "第 " + round + " 轮通用性抽查，普通 1-2（mission 6；服务端日志里 Mission/combinationInfo 的 mission_id 必须是 6）。普通 1-1 与紧急 1-1 已经由别人验收并通过，这一局是确认机制对别的图也成立，同样从严。",
    "先读导航手册 " + ROOT + "/docs/BATTLE_NAV_PLAYBOOK.md 的「五、mission 6」一节（坐标、镜头平移后的点位、操作坑、局前准备都在里面），每局开始前按「局前准备」把梯队恢复到可出战状态；再按系统说明里的验收单 V0-V8 完整跑一遍（建议：第一局覆盖 V1-V4、V6-V8，第二局走合围走法覆盖 V5）。",
    "修复前基线证据目录：" + BASE6 + "（noChange 对照用，只看事实）。",
    "本局证据目录：" + dir + "（自己创建；文件名按系统说明的约定）。",
    "输出 Verdict：V0-V8 每一项都要有 pass 和原文证据，不许漏项；missionId 填服务端日志里实际读到的关卡 id；evidenceDir 填上面的目录。宁严勿松。",
  ].join("\n");
}

function missionLabel(missionId: number): string {
  if (missionId === 5) return "普通 1-1";
  if (missionId === 11) return "紧急 1-1";
  if (missionId === 6) return "普通 1-2（抽查）";
  return "mission " + missionId;
}

// 修复手报上来的改动文件，逐个核对真的落在仓库里、并且是本轮改的。
async function checkChangedFiles(snapDir: string, changedFiles: string[]): Promise<{ ok: boolean; text: string }> {
  let res: WorldRunResult;
  try {
    res = await world.run("python", ["-c", CHECK_CHANGED_PY, ROOT, snapDir, changedFiles.join("|")], { timeoutMs: 60000, output: { tail: 6000 } });
  } catch (e) {
    return { ok: false, text: "改动落位检查没有跑起来：" + String(e).slice(0, 200) };
  }
  return { ok: res.exitCode === 0, text: (res.stdout + "\n" + res.stderr).trim().slice(-1500) };
}

function reportRound(round: number, status: string, failed: string, summary: string, clues: string): void {
  report({ round: round, status: status, failed: failed, summary: summary.slice(0, 160), clues: clues.slice(0, 500) }, "rounds");
}

// ================= 前置：开路取修复前基线 =================
phase("开路员踩通普通 1-1 并记录修复前的表现");
log("先在还没修的代码上把普通 1-1（mission 5）的实机流程踩通，记下导航与修复前基线");
const base5 = await agent("开路员·普通", { system: PATHFINDER_SYS }).ask<BaselineReport>([
  "你负责 mission 5（普通 1-1），在当前代码上（还没修）把下面三件事做完，全部写进导航手册 docs/BATTLE_NAV_PLAYBOOK.md（由你新建）：",
  "1) 踩通导航并记坐标：杀客户端重开 → 登录（处理更新 / 公告弹窗）→ 主界面 → 战斗 → 作战 → NORMAL 页签 → 第一战役 → 1-1 → 普通 → 部署界面 → 部署梯队 → 开始作战 → 地图 → 移动 / 结束回合 / 终止作战 → 回到战役界面。每一步截图做 OCR 确认界面文字，记下可复用的点击坐标、识别到的文字、每步等待秒数。登录、弹窗、主界面、返回写「通用」一节；OCR 与像素统计的一行命令示例写「工具」一节。",
  "2) 摸清本关并找出屏幕坐标：从服务端数据与静态表读出点位 id、相邻关系（哪两点相邻）、哪些点有敌军、哪个是敌方指挥部、胜利条件（仓库 tools/ 下有 STC 表提取工具与已解出的数据；找不到就从实机的 teamMove 请求与 spot_act_info 确认）。在地图上逐个点位确认屏幕坐标（点一下、看服务端日志确认是哪个点位，不要猜）。给出场景 A（不靠合围、直接把梯队走到敌方指挥部 91）与场景 B（摆出合围态势：目标点的所有相邻点先归我方）的具体走法；本关摆不出合围就写明依据。另写「局前准备」一节：梯队当前人数 / 弹药 / 口粮 / 人形血量，以及每局之间怎么恢复到可出战（原版的补给入口，或仓库里现成能用的工具；找不到就如实写）。",
  "3) 修复前基线：按下面这组判据在当前代码上各走一遍（场景 A、场景 B 各至少一局），证据原文存到 .tmp/evidence/baseline_m5/，并在手册末尾「mission 5 基线」一节用表格列出每项 pass / fail 与一句话表现——只写看到的事实，不写修法建议。",
  "   V1 敌人可见：带敌军的点位上能否看到敌队标识（截图 OCR + 像素统计）。",
  "   V2 妖精技能面板：点选梯队、打开妖精技能面板，OCR 文字；换梯队再 OCR；与 $SRV/content/player/l1.json 里该梯队实际携带的妖精比对。",
  "   V3 回合过渡：移动一步（不踩敌军）→ 结束回合，用 logcat 毫秒时间戳记下「点结束回合 → 敌方回合 → 我方新回合可操作」各时刻与期间出现的关键日志，估算敌方回合横幅可见时长。",
  "   V4 场景 A：把梯队走到敌方指挥部 → 结束回合：是否立刻弹结算；endturn_diag.log 新增条目里该点 belong / team_id；startEnemyTurn 响应里有没有 mission_win_result（$SRV/logs/mission_bodies.log）。",
  "   V5 场景 B：摆出合围态势 → 结束回合：合围在哪一步结算、客户端有没有「将在下回合开始时被包围占领」的提示（有就 OCR 下来）、提示与实际是否一致。",
  "   V6 结算面板：OCR 全部文字，特别是指挥官经验、全局经验、出现「改型」「×」的词条；对照服务端返回的奖励字段。",
  "   V7 结束后：回到战役界面，本关条目有没有「作战中」；重新进入是「继续作战」还是能正常部署。",
  "   V8 稳定性：全程 logcat 里与战斗流程相关的未捕获异常与吞异常日志，逐条列出。",
  "结束时把客户端杀掉停在标题界面，方便下一位接手。输出 BaselineReport。",
].join("\n"));
report({ round: "基线·普通", status: "未通过", failed: "修复前基线", summary: base5.baseline.slice(0, 160), clues: base5.routes.slice(0, 500) }, "rounds");

phase("开路员踩通普通 1-2 并记录修复前的表现");
log("在 mission 6 上踩通并记基线（当时按「紧急 1-1」布置，实测它是普通 1-2；真正的紧急 1-1 = mission 11，稍后补踩）");
const base6 = await agent("开路员·紧急", { system: PATHFINDER_SYS }).ask<BaselineReport>([
  "前一位开路员已经在普通 1-1 上写好了导航手册 docs/BATTLE_NAV_PLAYBOOK.md——先读它（通用步骤、工具用法直接复用）。你负责 mission 6（紧急 1-1），在当前代码上（还没修）把下面三件事做完，追加进同一份手册的「mission 6」「mission 6 基线」两节：",
  "1) 踩通导航：从主界面进到 1-1 的「紧急」难度、部署、开始作战、回到战役界面，记坐标、OCR 文字、等待秒数（普通 → 紧急怎么切换也要记）。",
  "2) 摸清本关：点位 id、相邻关系、敌军分布、敌方指挥部（94）、胜利条件；地图上每个点位的屏幕坐标。给出场景 A（不靠合围、把梯队走到敌方指挥部）与场景 B（摆出合围态势）的具体走法；摆不出合围就写明依据。用户在这张图上见过客户端提示某点「将在下回合开始时被包围占领」——设法重现这个提示，记下是哪个点位、怎么走出来的。梯队状态与局前准备有变化就补充。",
  "3) 修复前基线：与基线·普通相同的 V1-V8 判据（见下），证据原文存到 .tmp/evidence/baseline_m6/，手册里用表格列出每项 pass / fail 与一句话表现——只写事实。",
  "   V1 敌人可见；V2 妖精技能面板；V3 回合过渡（logcat 毫秒时间戳）；V4 场景 A（走到指挥部 → 结束回合是否立刻结算、endturn_diag.log 与 startEnemyTurn 响应里有没有胜利结果）；V5 场景 B（合围在哪一步结算、客户端提示与实际是否一致）；V6 结算面板 OCR 对照服务端奖励；V7 结束后是否仍「作战中」、重进能否正常部署；V8 全程未捕获异常与吞异常日志。",
  "结束时把客户端杀掉停在标题界面。输出 BaselineReport。",
].join("\n"));
report({ round: "基线·紧急", status: "未通过", failed: "修复前基线", summary: base6.baseline.slice(0, 160), clues: base6.routes.slice(0, 500) }, "rounds");

phase("写一个从日志判读战斗时间线的工具");
log("写判读工具，并在修复前基线证据上证明它能抓到坏行为");
const tool = await agent("判读工具员", { system: TOOLSMITH_SYS }).ask<ToolReport>([
  "写 tools/battle_evidence.py（用 Write 工具创建），按系统说明里的硬指标 H1、H2、H4、H5、H6 与输出契约实现。",
  "写完必须自测：分别在 .tmp/evidence/baseline_m5 与 .tmp/evidence/baseline_m6 上跑 --json，把输出原样贴进 baselineResult；并说明哪条指标在基线上判红（基线是没修的代码，判胜发生在敌方回合开始，所以 H2 应当判红——如果没红，说明解析有问题，修到能红为止）。缺文件的情况也要测（临时建一个只有 requests.log 的空目录试 skipped）。",
  "Python 3、只用标准库、内存占用小（日志新增部分很小）；从仓库根运行。输出 ToolReport。",
].join("\n"));
report({ round: "判读工具", status: tool.checks.length > 0 ? "通过" : "未通过", failed: tool.notes.slice(0, 300), summary: tool.checks.join("；").slice(0, 160), clues: tool.baselineResult.slice(0, 500) }, "rounds");
const toolReady = tool.checks.length > 0;
if (!toolReady) lessons.push("判读工具没写成（" + tool.notes.slice(0, 300) + "）：本轮起每轮只有验收员的人工判定，没有日志硬指标交叉核对。");

// 前三个步骤是在「当前目录 = 仓库的上一层」时跑的：产物必须都在仓库里，后面的步骤才找得到。
const BASE5 = ROOT + "/.tmp/evidence/baseline_m5";
const BASE6 = ROOT + "/.tmp/evidence/baseline_m6";
const BASE11 = ROOT + "/.tmp/evidence/baseline_m11";
const EV = ROOT + "/.tmp/evidence";
let outsideNote = "";
async function haltReport(title: string, headline: string, detail: string, rolledBack: string): Promise<WorkflowReport> {
  const rep: WorkflowReport = {
    conclusion: headline,
    findings: lessons.map((l) => ({ where: "修复↔验收循环", what: l.slice(0, 800), evidence: "见各轮验收记录（rounds 面板）", status: "verified" as const, severity: "high" as const })),
    verified: [],
    notCovered: [detail, rolledBack, outsideNote, ...pushLog].filter((s) => s.length > 0),
  };
  await artifact.markdown("report", [
    "# " + title,
    "",
    "**" + headline + "**",
    "",
    "```",
    detail.slice(0, 4000),
    "```",
    "",
    rolledBack.length > 0 ? "- " + rolledBack : "",
    outsideNote.length > 0 ? "- " + outsideNote : "",
    "",
    "## 各轮一览",
    "| 轮次 | 结果 | 失败项 | 改动摘要 |",
    "| --- | --- | --- | --- |",
    ...roundsLog,
    "",
    "## 修复前基线",
    "- 普通 1-1：" + base5.baseline.slice(0, 1500),
    "- 普通 1-2：" + base6.baseline.slice(0, 1500),
    "",
    "## 推送记录",
    ...pushLog.map((p) => "- " + p),
  ].join("\n"), { title: title, description: headline.slice(0, 200), primary: true });
  return rep;
}

phase("核对开路产物都在仓库里");
log("核对导航手册、判读工具与基线证据都在仓库里");
const loc = await world.run("python", ["-c", RELOCATE_PY, ROOT, OUTER], { timeoutMs: 300000, output: { tail: 3000 } });
if (loc.exitCode !== 0) {
  return await haltReport("1-1 战斗修复报告（开路产物不齐）", "开路产物不齐：导航手册、判读工具或基线证据在仓库里和它的上一层目录都找不到，循环停下等人工检查。还没有改任何代码。", "循环在「核对开路产物」处停下。核对命令输出：\n" + (loc.stdout + "\n" + loc.stderr).trim().slice(-1200), "");
}
const outsideLeft = (loc.stdout.split("outside_left=").pop() ?? "").split(/\r?\n/)[0];
if (outsideLeft.length > 0) outsideNote = "仓库的上一层目录里还留有开路产物的副本（收尾时清理）：" + outsideLeft;

phase("开路员踩通紧急 1-1 并记录修复前的表现");
log("之前把普通 1-2（mission 6）当成了紧急 1-1；现在在真正的紧急 1-1（mission 11）上补踩通并记修复前基线");
const base11 = await agent("开路员·紧急1-1", { system: PATHFINDER_SYS2 }).ask<BaselineReport>([
  "前两位开路员已经写好了导航手册 " + ROOT + "/docs/BATTLE_NAV_PLAYBOOK.md——先读它：「一、工具」「二、通用导航」直接复用（截图、OCR、像素统计的小工具在 " + ROOT + "/.tmp/nav_m5/ 与 " + ROOT + "/.tmp/nav_m6/；登录与主界面的实测时间线也在里面）。注意：手册里被称作「紧急」的那一节（第五节、mission 6）实测是普通 1-2，不是紧急 1-1。",
  "你负责真正的紧急 1-1 = mission 11（作战页「紧急」页签 → 第一战役 → 1-1，作战设置显示「1-1 / 进阶训练I / 敌方等级 12」），在当前代码上（还没修）把下面三件事做完，追加进同一份手册的「七、mission 11（紧急 1-1）」「八、mission 11 基线」两节：",
  "1) 踩通导航：从主界面进到紧急 1-1、部署、开始作战、地图、回到战役界面，记坐标、OCR 文字、等待秒数（普通 / 紧急页签怎么切换也要记；进关以 Mission/combinationInfo 请求体 mission_id=11 为准）。",
  "2) 摸清本关：点位 id（151~159，共 9 点）、相邻关系、敌军分布、敌方指挥部（win_spot_id=159，带 boss 守军）、胜利条件；地图上每个点位的屏幕坐标（镜头平移会变，记下怎么回到默认镜头）。本关敌军 AI 类型是 3（会主动行动）：如实记录敌方回合里敌军是否移动、移到哪里、有没有演出、会不会攻击我方梯队、攻击时走什么流程（谁发起战斗、结果怎么回写）。给出场景 A（不靠合围、把梯队走到敌方指挥部）与场景 B（摆出合围态势，例如让 159 的相邻点 157、158 都归我方）的具体走法；摆不出合围就写明依据。设法重现「将在下回合被包围占领」提示并记下点位与走法。",
  "   局前准备必须落实（后面的验收员每轮都要照着做）：手册现有的「局前准备」里，地图内「补给」按钮还没有实测过，而梯队 1 的弹药只够再打两场、梯队 4 弹药为 0。请实测出把梯队弹药 / 口粮 / 人形生命恢复满的可靠办法（优先原版入口：部署界面或梯队面板的补给、一键修复；原版入口走不通再考虑仓库里现成的存档工具，并写明它改了什么），把每一步的坐标、OCR 文字、等待时间写进「局前准备」，并在本关实测连续打两局后仍能照这个办法恢复。梯队状态有变化就更新表格。",
  "3) 修复前基线：与前两关相同的 V1-V8 判据（见下），证据原文存到 " + BASE11 + "/，手册里用表格列出每项 pass / fail 与一句话表现——只写事实，不写修法建议。",
  "   V1 敌人可见（敌点位 OCR 读到敌队标识 + 与无守军点位的像素对比）；V2 妖精技能面板（不同妖精的梯队各开一次，与 $SRV/content/player/l1.json 里的妖精比对）；V3 回合过渡（logcat 毫秒时间戳，含敌方回合里敌军行动的演出）；V4 场景 A（走到敌方指挥部 → 结束回合是否立刻结算、endturn_diag.log 与 startEnemyTurn 响应里有没有胜利结果）；V5 场景 B（合围在哪一步结算、客户端提示与实际是否一致）；V6 结算面板 OCR 对照服务端返回（每场战斗后的 BATTLE RESULT 与战役胜利面板都要 OCR）；V7 结束后是否仍「作战中」、重进能否正常部署；V8 全程未捕获异常与 [Error] 日志逐条列出。",
  "结束时把后台起的 logcat 落盘进程停掉（它会一直占着文件），把客户端杀掉停在标题界面。输出 BaselineReport（所有路径写绝对路径）。",
].join("\n"));
report({ round: "基线·紧急1-1", status: "未通过", failed: "修复前基线", summary: base11.baseline.slice(0, 160), clues: base11.routes.slice(0, 500) }, "rounds");

// ================= 修复 ↔ 验收循环 =================
// 轮次不设上限（用户定案：不要限制最多多少轮，修好为止）；唯一会主动停下的是
// 连续 3 轮验收请求都拿不到实机证据（noEvidenceStreak，说明模拟器/服务端环境坏了，继续跑只是空烧）。
let fixer: Agent = agent("修复手", { system: FIXER_SYS });
let fixerGen = 1;

// 修复手的会话可能出故障（上下文过长、请求被拒）：换一位新修复手接手，交待它先看历史再继续。
const HANDOVER = "你是接替前任的新修复手。仓库根是 " + ROOT + "（Read / Edit / Bash 一律用绝对路径，或先 cd /d/claude/gf/gfserver）；先用 git -C " + ROOT + " log -12 --stat 与 git -C " + ROOT + " status --short 了解已经发生的改动，再处理下面的任务。\n";

function rebuildFixer(round: number, e: unknown): void {
  log("修复手会话出故障（" + String(e).replace(/\s+/g, " ").slice(0, 300) + "），换一位新修复手接手");
  fixer = agent("修复手·接替" + round + "-" + fixerGen, { system: FIXER_SYS });
  fixerGen++;
}

async function fixerFix(round: number, text: string): Promise<FixReport> {
  try {
    return await fixer.ask<FixReport>(text);
  } catch (e) {
    rebuildFixer(round, e);
    return await fixer.ask<FixReport>(HANDOVER + text);
  }
}

async function fixerDeploy(round: number, text: string): Promise<DeployReport> {
  try {
    return await fixer.ask<DeployReport>(text);
  } catch (e) {
    rebuildFixer(round, e);
    return await fixer.ask<DeployReport>(HANDOVER + text);
  }
}

async function fixerPlain(round: number, text: string): Promise<string> {
  try {
    return await fixer.ask<string>(text);
  } catch (e) {
    rebuildFixer(round, e);
    return await fixer.ask<string>(HANDOVER + text);
  }
}

async function verifyOne(name: string, text: string): Promise<{ v: Verdict | null; error: string }> {
  try {
    const v = await agent(name, { system: VERIFIER_SYS }).ask<Verdict>(text);
    return { v, error: "" };
  } catch (e) {
    return { v: null, error: String(e).replace(/\s+/g, " ").slice(0, 300) };
  }
}

let confirmed: Verdict[] | null = null;
let finalRound = 0;
let lastFailures = "";
let noEvidenceStreak = 0;
let deployFailStreak = 0;

for (let round = 1; confirmed === null; round++) {
  phase("给当前代码拍快照");
  const snapDir = ROOT + "/.tmp/snap_round" + round;
  const snap = await world.run("python", ["-c", SNAP_PY, snapDir], { timeoutMs: 300000, output: { tail: 1000 } });
  if (snap.exitCode !== 0) {
    // 没有快照就没法在门禁红时回滚——不允许在没有保险绳的情况下改代码。
    const unsafe: WorkflowReport = {
      conclusion: "第 " + round + " 轮开头的代码快照失败了，改代码之前必须有可回滚的快照，循环停下等人工检查环境。本轮没有改任何代码。",
      findings: lessons.map((l) => ({ where: "修复↔验收循环", what: l.slice(0, 800), evidence: "见各轮验收记录（rounds 面板）", status: "verified" as const, severity: "high" as const })),
      verified: [],
      notCovered: ["循环在第 " + round + " 轮开头停下", "快照命令输出：" + (snap.stderr || snap.stdout).slice(-600), ...pushLog],
    };
    await artifact.markdown("report", ["# 1-1 战斗修复：代码快照失败，已停止", "", "**" + unsafe.conclusion + "**", "", "## 各轮一览", "| 轮次 | 结果 | 失败项 | 改动摘要 |", "| --- | --- | --- | --- |", ...roundsLog, "", "## 推送记录", ...pushLog.map((p) => "- " + p)].join("\n"), { title: "1-1 战斗修复报告（快照失败）", description: "改代码前的快照失败，循环停止。", primary: true });
    return unsafe;
  }
  log("第 " + round + " 轮开始：" + snap.stdout.trim());
  await world.run("python", ["-c", CLEAN_SHOTS_PY], { timeoutMs: 120000, output: { tail: 500 } });

  phase("修复手按根因清单改代码");
  const intro = round === 1
    ? "修复前基线已经由开路员在三个关卡上实测记录：普通 1-1 见 " + BASE5 + "，紧急 1-1 见 " + BASE11 + "，普通 1-2（通用性抽查关）见 " + BASE6 + "；导航手册 " + ROOT + "/docs/BATTLE_NAV_PLAYBOOK.md（证据目录里的相对路径都以 " + ROOT + " 为基准）。基线摘要（普通 1-1）：" + base5.baseline.slice(0, 2500) + "\n基线摘要（紧急 1-1）：" + base11.baseline.slice(0, 3000) + "\n基线摘要（普通 1-2）：" + base6.baseline.slice(0, 2000) + "\n地图事实（普通 1-1）：" + base5.mapFacts.slice(0, 1500) + "\n地图事实（紧急 1-1）：" + base11.mapFacts.slice(0, 1500) + "\n走法与敌方回合实测（紧急 1-1）：" + base11.routes.slice(0, 2000)
    : "上一轮实机验收没通过，失败详情：" + (round === 5 ? annotateRound4FalsePositive(lastFailures) : lastFailures);
  let fix = await fixerFix(round, [
    "第 " + round + " 轮修复。本轮只改代码、不部署（修法审查与回归门通过之后，工作流会再叫你部署）。",
    intro,
    "按系统说明里的任务清单与工作顺序，做一个主题、做透。改完跑自检（py_compile、改过 Lua 必跑 lua_vararg_check；自检命令要在仓库根 " + ROOT + " 下跑）。汇报 FixReport：changes / generality / changedFiles / selfCheck / expectsFix；changedFiles 写仓库根相对路径、只列真正改过的文件；generality 里对每个撤销的热修说明原生恢复后当初的报错是否复现、根因与修法。",
  ].join("\n"));

  // 修复手报的文件必须真的落在仓库里、并且是本轮改的：改到仓库外的同名目录会造成「设备上部署了、仓库里没留底、门禁红时也回滚不了」。
  let placed = await checkChangedFiles(snapDir, fix.changedFiles);
  if (!placed.ok) {
    log("第 " + round + " 轮：修复手报的改动没有落在仓库里（或不是本轮改的），退回核对一次");
    fix = await fixerFix(round, "工作流逐个核对你报的改动文件，发现它们没有落在仓库 " + ROOT + " 里、或者不是本轮改的（文件修改时间早于本轮开头的快照）：\n" + placed.text + "\n常见原因：你的当前目录是仓库的上一层 " + OUTER + "，把 server / tools / docs / .tmp 写到了那里。请逐个检查真实位置——写错地方的，用 Write / Edit 在 " + ROOT + "/… 下重新落一遍（内容照旧，仓库外的副本先留着），确认仓库里的文件确实是本轮的新内容，再重新汇报真正改过的文件清单（仓库根相对路径）。仍然只改不部署。\n" + intro);
    placed = await checkChangedFiles(snapDir, fix.changedFiles);
  }
  if (!placed.ok) {
    const rb = await world.run("python", ["-c", RESTORE_PY, snapDir], { timeoutMs: 300000, output: { tail: 1000 } });
    const why = "第 " + round + " 轮修复手报的改动两次核对都没有落在仓库 " + ROOT + " 里（或不是本轮改的），已回滚本轮改动并停止。设备上没有部署过本轮代码。核对输出：" + placed.text;
    lessons.push(why);
    reportRound(round, "门禁回滚", "改动没有落在仓库里", fix.changes, placed.text.slice(0, 500));
    roundsLog.push("| " + round + " | 门禁回滚 | 改动没有落在仓库里 | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
    return await haltReport("1-1 战斗修复报告（改动没有落在仓库里）", "第 " + round + " 轮修复手报的改动两次核对都没有落在仓库 " + ROOT + " 里（或不是本轮改的），已回滚本轮改动并停止；设备上没有部署过本轮代码。", "修复手第二次汇报的改动清单：" + fix.changedFiles.join("、") + "\n核对输出：\n" + placed.text, rb.exitCode === 0 ? "回滚：" + rb.stdout.trim() : "回滚出错：" + (rb.stderr || rb.stdout).slice(-300));
  }

  phase("请审查员检查修法有没有偷工减料");
  let approved = false;
  let violations: string[] = [];
  // 2026-12-11（修复手 escalate dwfq-b7da2aac-1）：fixerFix 的 FixReport 只捕获一次，fixerPlain 的改正不会回写它；
  // 若二审 / 三审继续拿初版报告当依据，报告里的失实描述（哈希 / mtime / 快照路径）永远无法靠改代码消除，复审会死锁。
  // 现在二审 / 三审以「仓库当前状态 + 修复手最新的改正说明」为准——fixerPlain 的返回值就是那份改正说明。
  // 缓存兼容边界（amend 重放）：第 1-7 轮已执行过的 ask 文本必须逐字不变才能命中缓存，所以新机制只从第 8 轮起启用。
  const REVIEW_NOTES_FROM = 8;
  let latestFixNote = "";
  for (let attempt = 1; attempt <= 3 && !approved; attempt++) {
    const suffix = attempt === 1 ? "" : attempt === 2 ? "二审" : "三审";
    const reviewAsk = attempt > 1 && round >= REVIEW_NOTES_FROM
      ? "第 " + round + " 轮修法审查（第 " + attempt + " 审，复审）。上一审的违规已经退回修复手改正，它最新的改正说明如下——复审以「仓库当前状态 + 这份改正说明」为准：初版 FixReport 里被改正说明更正或推翻的内容（失实的文件哈希 / mtime、不存在的快照或证据路径、已经被改进的写法）不再作为违规依据。\n修复手最新的改正说明：\n" + (latestFixNote.trim().length > 0 ? latestFixNote.slice(0, 5000) : "（修复手没有提交改正说明，请只按仓库当前状态审查）") + "\n初版报告（仅供对照，失实项以上面的改正说明为准）：修复手说本轮改了：" + fix.changes.slice(0, 2000) + "\n他声称的通用性与撤销说明：" + fix.generality.slice(0, 1500) + "\n文件清单：" + fix.changedFiles.join("、") +
        "\n请读仓库 " + ROOT + " 里本轮的全部改动（git -C " + ROOT + " diff 与新文件；文件清单里的每个文件都要真的在仓库里、是本轮改的），逐条对照系统说明里的违规形态与改动范围，输出 Review。"
      : "第 " + round + " 轮修法审查。修复手说本轮改了：" + fix.changes.slice(0, 3000) + "\n他声称的通用性与撤销说明：" + fix.generality.slice(0, 3000) + "\n文件清单：" + fix.changedFiles.join("、") +
        "\n请读仓库 " + ROOT + " 里本轮的全部改动（git -C " + ROOT + " diff 与新文件；文件清单里的每个文件都要真的在仓库里、是本轮改的），逐条对照系统说明里的违规形态与改动范围，输出 Review。";
    const rv = await agent("第" + round + "轮修法审查员" + suffix, { system: REVIEWER_SYS }).ask<Review>(reviewAsk);
    approved = rv.approved;
    violations = rv.violations;
    if (approved) break;
    log("第 " + round + " 轮修法审查未通过（第 " + attempt + " 审），退回修复手");
    const plainAsk = round >= REVIEW_NOTES_FROM
      ? [
          "修法审查未通过（第 " + attempt + " 审）。违规清单：\n" + violations.join("\n").slice(0, 4000),
          "主会话对其中几条的裁定（执行后请在改正说明里逐条说明）：",
          "- 凡要求「把既有 fairy_panel / result_open / spot_state 埋点改成别的语义或输出」的违规：不成立。埋点禁令明确不许改已有埋点的语义与输出；既有事件逐字保留、另起独立事件（fairy_ids / result_rank）就是合规形态。",
          "- 凡要求「落地 DeploymentUIController.get_barRestTime 的 resp 挂点」的违规：不成立。它是属性访问器（commonaudio_pcall.lua:4018-4034），xLua 下 self:get_barRestTime() 取到 nil，r4_m5 两局 100% 抛 attempt to call a nil value 并卡死 endEnemyTurn / startTurn；保持「只留注释、不注册」的现状。",
          "- 凡要求「回退 battle_settle.py 的 user_exp 账本改动」的违规：不成立。该改动经主会话授权（裁定 dwfq-6a113695-3：battleFinish 响应必须带 user_exp），HEAD bbf4f75 的回归门断言已翻转为必含 resp[\"user_exp\"]；改正说明里引用该裁定编号。",
          "- 初版 FixReport 里与实际不符的哈希 / 时间戳 / 快照目录 / 证据目录：用 md5sum / stat / ls 核对后在改正说明里逐条更正为实际值，不要去改文件或伪造目录来对上报告。",
          "请逐条改正（仍然只改不部署；工作区里已经包含你此前各轮的改正，先用 git -C " + ROOT + " status --short 与 git -C " + ROOT + " diff 核对，不要重复改），改完重新自检，再用一段话说明每条违规是怎么改掉的——这段话会作为下一审的复审依据。",
        ].join("\n")
      : "修法审查未通过。违规清单：\n" + violations.join("\n").slice(0, 4000) + "\n请逐条改正（仍然只改不部署），改完重新自检，再用一段话说明每条违规是怎么改掉的。";
    latestFixNote = await fixerPlain(round, plainAsk);
  }
  if (!approved) {
    const rb = await world.run("python", ["-c", RESTORE_PY, snapDir], { timeoutMs: 300000, output: { tail: 1000 } });
    lessons.push("第 " + round + " 轮：修法审查三次未通过，已回滚本轮改动（" + (rb.exitCode === 0 ? rb.stdout.trim() : "回滚出错：" + (rb.stderr || rb.stdout).slice(-200)) + "）。违规：" + violations.join("；").slice(0, 1500));
    reportRound(round, "门禁回滚", "修法审查三次未通过", fix.changes, violations.join("；"));
    roundsLog.push("| " + round + " | 门禁回滚 | 修法审查三次未通过 | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
    lastFailures = JSON.stringify({ note: "上一轮改动因修法审查三次未通过被回滚，工作区是上一轮通过时的状态", violations: violations.slice(0, 12) });
    continue;
  }

  phase("回归门：编译、Lua 检查与回归测试");
  let gate = await runGate();
  if (!gate.ok) {
    log("第 " + round + " 轮回归门红，退回修复手返修一次");
    await fixerPlain(round, "回归门红了。输出如下：\n" + gate.text.slice(-5000) + "\n回归门的既有断言只读，不许改；请修代码让它回绿（仍然只改不部署），改完说明原因。");
    gate = await runGate();
  }
  if (!gate.ok) {
    const rb = await world.run("python", ["-c", RESTORE_PY, snapDir], { timeoutMs: 300000, output: { tail: 1000 } });
    lessons.push("第 " + round + " 轮：回归门返修一次后仍红，已回滚本轮改动（" + (rb.exitCode === 0 ? rb.stdout.trim() : "回滚出错：" + (rb.stderr || rb.stdout).slice(-300)) + "）。门输出：" + gate.text.slice(0, 2000));
    reportRound(round, "门禁回滚", "回归门红", fix.changes, gate.text);
    roundsLog.push("| " + round + " | 门禁回滚 | 回归门红 | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
    const stopped: WorkflowReport = {
      conclusion: "第 " + round + " 轮改完之后回归门是红的，返修一次仍红。按规矩已回滚本轮改动（工作区回到上一轮通过时的状态，设备上没有部署过本轮代码）并停止。设备上跑的仍是上一轮通过门禁的代码。",
      findings: lessons.map((l) => ({ where: "修复↔验收循环", what: l.slice(0, 800), evidence: "见各轮验收记录（rounds 面板）", status: "verified" as const, severity: "high" as const })),
      verified: ["每轮回归门：python -m compileall -q server + tools/lua_vararg_check.py + tools/regression_check.py（必须 0 失败）", "回归门红时的工作区回滚：" + (rb.exitCode === 0 ? rb.stdout.trim() : "回滚出错：" + (rb.stderr || rb.stdout).slice(-200))],
      notCovered: ["循环在第 " + round + " 轮停下，战斗链路未通过验收", pushLog.length === 0 ? "本轮还没走到推送就停了" : pushLog.join("；")],
    };
    await artifact.markdown("report", [
      "# 1-1 战斗修复：回归门红，已回滚并停止",
      "",
      "**" + stopped.conclusion + "**",
      "",
      "## 本轮改动（已回滚）",
      fix.changes.slice(0, 3000),
      "",
      "## 回归门输出",
      "```",
      gate.text.slice(0, 6000),
      "```",
      "",
      "## 各轮一览",
      "| 轮次 | 结果 | 失败项 | 改动摘要 |",
      "| --- | --- | --- | --- |",
      ...roundsLog,
      "",
      "## 修复前基线",
      "- 普通 1-1：" + base5.baseline.slice(0, 1500),
      "- 紧急 1-1：" + base11.baseline.slice(0, 1500),
      "- 普通 1-2：" + base6.baseline.slice(0, 1500),
      "",
      "## 推送记录",
      ...(pushLog.length ? pushLog.map((p) => "- " + p) : ["- 还没有推送"]),
    ].join("\n"), { title: "1-1 战斗修复报告（回归门红）", description: "回归门红且返修后仍红，本轮改动已回滚，循环停止。", primary: true });
    return stopped;
  }

  phase("把本轮改动推送到私有库留底");
  const pushState = await pushRound(round, fix.changedFiles);
  log("第 " + round + " 轮留底：" + pushState);

  phase("修复手部署到设备并自证");
  let deploy: DeployReport = { ok: false, evidence: "" };
  for (let attempt = 1; attempt <= 2 && !deploy.ok; attempt++) {
    deploy = await fixerDeploy(round, attempt === 1
      ? "修法审查与回归门都通过了，改动也已提交留底。现在按部署 SOP 把本轮改动部署到设备（源文件都在仓库 " + ROOT + " 下；Python 改了就推 Python；Lua 改了就重新生成热修包并推那四个文件；然后重启服务端），并自证：每个改动文件双端 sha256 一致、服务端 8080 / 8443 双端口在监听、改过 Lua 时设备端清单已更新。输出 DeployReport。"
      : "上一次部署没有自证通过：" + deploy.evidence.slice(0, 2000) + "\n请查清原因（adb 连接、文件路径、权限、服务端启动日志），修好再部署一次，输出 DeployReport。");
  }
  if (!deploy.ok) {
    deployFailStreak++;
    lessons.push("第 " + round + " 轮：部署两次都没自证通过——" + deploy.evidence.slice(0, 800));
    reportRound(round, "未通过", "部署失败", fix.changes, deploy.evidence);
    roundsLog.push("| " + round + " | 未通过 | 部署失败 | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
    lastFailures = JSON.stringify({ note: "上一轮部署没成功，代码已改但设备上可能不是最新", deploy: deploy.evidence.slice(0, 1500) });
    if (deployFailStreak >= 3) {
      return await envStopReport(
        "部署连续失败",
        "连续 " + deployFailStreak + " 轮部署都没自证通过（adb / 设备 / 服务端环境可能坏了），循环停下来等人工检查。代码已改、门禁通过、已提交留底，但设备上没有部署成功。",
        "连续 " + deployFailStreak + " 轮部署失败，最后一轮证据：" + deploy.evidence.slice(0, 600),
      );
    }
    continue;
  }
  deployFailStreak = 0;

  phase("独立验收员实机打普通 1-1");
  log("第 " + round + " 轮：验收员另起一人，实机打普通 1-1");
  const dir5 = EV + "/r" + round + "_m5";
  const dir11 = EV + "/r" + round + "_m11";
  const dir6 = EV + "/r" + round + "_m6";
  const dir5r = EV + "/r" + round + "_m5_recheck";
  const dir11r = EV + "/r" + round + "_m11_recheck";
  const r5 = await verifyOne("第" + round + "轮验收员·普通", verifyAsk(round, "普通 1-1", 5, dir5, BASE5));
  let v5: Verdict | null = r5.v;
  let v11: Verdict | null = null;
  if (v5 !== null && v5.pass) {
    phase("独立验收员实机打紧急 1-1");
    const r11 = await verifyOne("第" + round + "轮验收员·紧急", verifyAsk(round, "紧急 1-1", 11, dir11, BASE11));
    v11 = r11.v;
  }

  // 判读用工作流指定的证据目录（不采信验收员自报的路径）；验收没拿到结果时也照跑，目录不存在会记进 skipped。
  phase("用判读工具交叉核对日志");
  const hard5 = await runEvidence(dir5);
  const hard11 = await runEvidence(dir11);
  const hardFails: string[] = hardFailures(hard5.report).concat(hardFailures(hard11.report));
  const hardNotes: string[] = [];
  if (hard5.note.length > 0) hardNotes.push("普通：" + hard5.note);
  if (hard11.note.length > 0) hardNotes.push("紧急：" + hard11.note);
  const wrongMission = (v5 !== null && v5.missionId !== 5) || (v11 !== null && v11.missionId !== 11);

  if (v5 === null || (v5.pass && v11 === null)) {
    noEvidenceStreak++;
    const why = v5 === null ? r5.error : "紧急 1-1 那一关的验收请求没有结果";
    log("第 " + round + " 轮：验收没有拿到结果，本轮记未通过：" + why);
    lessons.push("第 " + round + " 轮：验收请求没拿到结果（" + why + "）——本轮没有完整的实机证据，不要用本轮结论判断任何检查项。");
    reportRound(round, "未通过", "验收请求没拿到结果", fix.changes, why);
    roundsLog.push("| " + round + " | 未通过 | 验收请求没拿到结果 | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
    lastFailures = JSON.stringify({ note: "上一轮验收没拿到结果，没有新的实机证据；如果前一轮有失败详情，按那份继续", error: why });
    if (noEvidenceStreak >= 3) {
      return await envStopReport(
        "无实机证据",
        "连续 " + noEvidenceStreak + " 轮验收请求都没拿到结果（没有实机证据），循环停下来等人工检查环境。代码没有回滚，最后一轮的改动已提交。",
        "最近 " + noEvidenceStreak + " 轮没有实机验收证据",
      );
    }
    continue;
  }

  const verdicts = v11 === null ? [v5] : [v5, v11];
  const failedNames: string[] = [];
  for (const v of verdicts) {
    for (const c of failedItems(v)) failedNames.push((v.missionId === 11 ? "紧急：" : "普通：") + c.item);
  }
  if (hardFails.length > 0) failedNames.push("日志硬指标：" + hardFails.join("；").slice(0, 600));
  if (wrongMission) failedNames.push("进错了关卡（普通 1-1 应为 5、紧急 1-1 应为 11，实际见 missionId）");
  if (v5.pass && v11 !== null && v11.pass && hardFails.length === 0 && !wrongMission) {
    phase("请另一位验收员独立复测普通 1-1");
    const rc5 = await verifyOne("第" + round + "轮复核员·普通", recheckAsk(round, "普通 1-1", 5, dir5r));
    let c5: Verdict | null = rc5.v;
    let c11: Verdict | null = null;
    let rcError = c5 === null ? rc5.error : "";
    if (c5 !== null && c5.pass) {
      phase("请另一位验收员独立复测紧急 1-1");
      const rc11 = await verifyOne("第" + round + "轮复核员·紧急", recheckAsk(round, "紧急 1-1", 11, dir11r));
      c11 = rc11.v;
      if (c11 === null) rcError = rc11.error;
    }
    if (c5 !== null && c5.pass && c11 !== null && c11.pass && c5.missionId === 5 && c11.missionId === 11) {
      const reHard = hardFailures((await runEvidence(dir5r)).report).concat(hardFailures((await runEvidence(dir11r)).report));
      if (reHard.length === 0) {
        // 用户点名的两个关卡都过了两轮独立验收。最后在普通 1-2 上抽查一次，确认机制是通用的、不是只对这两张图成立。
        phase("在普通 1-2 上抽查机制是否通用");
        log("第 " + round + " 轮：普通 1-1 与紧急 1-1 均通过独立验收与复测，最后在普通 1-2（mission 6）上做通用性抽查");
        const spot = await verifyOne("第" + round + "轮抽查员·普通1-2", spotAsk(round, dir6));
        const v6 = spot.v;
        const hard6 = hardFailures((await runEvidence(dir6)).report);
        if (v6 !== null && v6.pass && v6.missionId === 6 && hard6.length === 0) {
          confirmed = [c5, c11, v6];
          finalRound = round;
          reportRound(round, "复核通过", "无", fix.changes, "普通 1-1 与紧急 1-1 均经独立验收与独立复测通过，普通 1-2 上的通用性抽查也通过");
          roundsLog.push("| " + round + " | 复核通过 | 无 | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
          break;
        }
        const spotFailed: string[] = v6 === null ? ["抽查请求没拿到结果：" + spot.error] : failedItems(v6).map((c) => "普通 1-2：" + c.item).concat(hard6);
        lessons.push("第 " + round + " 轮：普通 1-1 与紧急 1-1 都通过了验收与复测，但普通 1-2 上的通用性抽查没过。" + (v6 === null ? "" : v6.clues.slice(0, 600)) + (hard6.length > 0 ? " 日志硬指标：" + hard6.join("；").slice(0, 600) : ""));
        lastFailures = JSON.stringify({ note: "上一轮普通 1-1 与紧急 1-1 都已通过两轮独立验收，但普通 1-2（mission 6）抽查没过——机制还不够通用。接着修的时候不许破坏已经通过的两个 1-1", failed: spotFailed.slice(0, 20), clues: v6 === null ? "" : v6.clues.slice(0, 1200), evidenceDir: dir6 });
        reportRound(round, "未通过", "普通 1-2 抽查：" + spotFailed.join("；").slice(0, 300), fix.changes, v6 === null ? spot.error : v6.clues);
        roundsLog.push("| " + round + " | 未通过 | 普通 1-2 抽查：" + spotFailed.join("；").slice(0, 200).replace(/\|/g, "/") + " | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
        noEvidenceStreak = 0;
        continue;
      }
      lastFailures = JSON.stringify({ note: "验收与复测都判通过，但复测证据的日志硬指标没过", hard: reHard });
      reportRound(round, "未通过", "复测的日志硬指标", fix.changes, reHard.join("；"));
      roundsLog.push("| " + round + " | 未通过 | 复测的日志硬指标 | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
      noEvidenceStreak = 0;
      continue;
    }
    const rechecked = [c5, c11].filter((x): x is Verdict => x !== null);
    const reFail: string[] = [];
    for (const v of rechecked) {
      for (const c of failedItems(v)) reFail.push((v.missionId === 11 ? "紧急：" : "普通：") + c.item);
    }
    lessons.push("第 " + round + " 轮：两位验收员都判通过，但独立复测没过。" + (rcError.length > 0 ? "复测请求错误：" + rcError + " " : "") + (c5 !== null ? c5.clues.slice(0, 600) : "") + (c11 !== null ? " 紧急：" + c11.clues.slice(0, 600) : ""));
    lastFailures = JSON.stringify({
      note: "上一轮验收判通过但独立复测没过，以复测的失败为准",
      recheck: rechecked.map((v) => ({ missionId: v.missionId, failed: failedItems(v).map((c) => ({ item: c.item, evidence: c.evidence.slice(0, 600) })), clues: v.clues.slice(0, 1200), evidenceDir: v.evidenceDir })),
      error: rcError,
    });
    reportRound(round, "未通过", reFail.join("；") || "复测请求没拿到结果", fix.changes, rcError);
    roundsLog.push("| " + round + " | 未通过 | 复测：" + (reFail.join("；") || "没拿到结果").slice(0, 200).replace(/\|/g, "/") + " | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
    noEvidenceStreak = (c5 === null && c11 === null) ? noEvidenceStreak + 1 : 0;
    if (noEvidenceStreak >= 3) {
      return await envStopReport(
        "复测拿不到结果",
        "连续 " + noEvidenceStreak + " 轮复测请求都没拿到结果（主验收有结果，但复测环节持续失败），循环停下来等人工检查环境。代码没有回滚，最后一轮的改动已提交。",
        "最近 " + noEvidenceStreak + " 轮复测没有拿到结果",
      );
    }
    continue;
  }

  noEvidenceStreak = 0;
  const anyNoChange = verdicts.some((v) => v.noChange);
  lastFailures = failuresText(verdicts, hardFails);
  const evidenceNote = hardNotes.length > 0 ? JSON.stringify({ note: "日志硬指标有一部分没判成", notes: hardNotes }) : "";
  lessons.push("第 " + round + " 轮失败：" + failedNames.join("；").slice(0, 1200) + "。" + verdicts.map((v) => v.clues.slice(0, 500)).join(" ") + (evidenceNote.length > 0 ? "（" + evidenceNote.slice(0, 600) + "）" : ""));
  reportRound(round, anyNoChange ? "无变化" : "未通过", failedNames.join("；") || "无", fix.changes, verdicts.map((v) => v.clues).join(" ") + hardNotes.join(" "));
  roundsLog.push("| " + round + " | " + (anyNoChange ? "无变化" : "未通过") + " | " + failedNames.join("；").slice(0, 400).replace(/\|/g, "/") + " | " + fix.changes.slice(0, 60).replace(/\|/g, "/") + " |");
}

// ---------- 没收敛：带着全部教训交付 ----------
if (confirmed === null) {
  const limit: WorkflowReport = {
    conclusion: "修复↔验收循环没有拿到最终确认就结束了（正常路径下不会到达：循环只在全部验收通过时退出；这是兜底分支）。各轮失败项与线索都在下面，下一轮从这里接手。设备上是最后一次部署的代码。",
    findings: lessons.map((l) => ({ where: "修复↔验收循环", what: l.slice(0, 800), evidence: "见各轮验收记录（rounds 面板）", status: "verified" as const, severity: "high" as const })),
    verified: [
      "每轮修法审查（独立审查员读 diff 对照修法禁令）",
      "每轮回归门：python -m compileall -q server + tools/lua_vararg_check.py + tools/regression_check.py（必须 0 失败），红了回滚",
      "每轮部署自证：双端 sha256 + 服务端 8080/8443 双端口",
      "每轮两位独立验收员分别在普通 1-1（mission 5）与紧急 1-1（mission 11）按 V0-V8 实机验收，带 logcat / 服务端日志 / OCR / 像素证据",
      toolReady ? "每轮用 tools/battle_evidence.py 对验收证据做日志硬指标交叉核对" : "",
    ].filter((s) => s.length > 0),
    notCovered: [
      "循环没有收敛，最终没有通过验收",
      pendingPush > 0 ? "有 " + pendingPush + " 轮的提交没能推到私有库（已在本地提交留底）" : "",
      toolReady ? "" : "判读工具没写成，没有日志硬指标交叉核对",
      ...pushLog,
    ].filter((s) => s.length > 0),
  };
  await artifact.markdown("report", [
    "# 1-1 战斗修复：未收敛就结束（兜底分支）",
    "",
    "**" + limit.conclusion + "**",
    "",
    "## 各轮一览",
    "| 轮次 | 结果 | 失败项 | 改动摘要 |",
    "| --- | --- | --- | --- |",
    ...roundsLog,
    "",
    "## 累积的失败项与线索",
    ...lessons.map((l) => "- " + l.slice(0, 900)),
    "",
    "## 修复前基线",
    "- 普通 1-1：" + base5.baseline.slice(0, 1500),
    "- 紧急 1-1：" + base11.baseline.slice(0, 1500),
    "- 普通 1-2：" + base6.baseline.slice(0, 1500),
    "",
    "## 推送记录",
    ...(pushLog.length ? pushLog.map((p) => "- " + p) : ["- 还没有推送"]),
  ].join("\n"), { title: "1-1 战斗修复报告（未收敛）", description: "循环未收敛就结束（兜底分支）；各轮失败项、线索与推送记录全在这里，可作为下一轮的输入。", primary: true });
  return limit;
}

// ---------- 收敛：清理并交付 ----------
phase("清理截图与临时文件");
log("第 " + finalRound + " 轮通过独立复测，清理临时产物后交付");
const clean = await agent("清道夫").ask<CleanReport>(
  "战斗链路修复已于第 " + finalRound + " 轮通过独立实机复测。请清理临时产物：每个文件 / 目录先用 ls -l 或 du -sb 记录路径与字节数，再删除。范围：\n" +
  "1) 仓库里的临时目录（绝对路径，实际存在什么删什么）：" + ROOT + "/.tmp/evidence/、" + ROOT + "/.tmp/snap_round*/、" + ROOT + "/.tmp/nav_m5/、" + ROOT + "/.tmp/nav_m6/、" + ROOT + "/.tmp/nav_m11/（如果有）、" + ROOT + "/.tmp/be_selftest/、" + ROOT + "/.tmp/shots/；\n" +
  "2) 仓库上一层目录里本次工作流留下的副本：" + OUTER + "/.tmp/evidence、" + OUTER + "/.tmp/nav_m5、" + OUTER + "/.tmp/nav_m6、" + OUTER + "/.tmp/be_selftest、" + OUTER + "/.tmp/snap_round*（实际存在才删；" + OUTER + "/.tmp 下其它历史文件一律不动）。" + outsideNote + "\n" +
  "3) 设备端残留的临时截图与录屏（adb shell ls /sdcard/ 看到 *.png、*.mp4 这类本次留下的临时文件就删；adb = D:/android-sdk/platform-tools/adb.exe，Git Bash 里先 export MSYS2_ARG_CONV_EXCL='*'）；\n" +
  "4) 宿主 Git Bash /tmp/ 下本 workflow 留下的 gfsrv_*.png、*.log 之类，实际存在才删；\n" +
  "5) 宿主上残留的 adb logcat 采集进程（开路员后台落盘用的：tasklist 里命令行是 adb … logcat 的那个）一并结束——不要动 adb server（命令行含 fork-server 的那个）。\n" +
  "禁止删除：" + ROOT + "/.tmp/capture_fix_loop.dwf.ts（workflow 脚本本身）、" + ROOT + "/.tmp/.mimosa 与 " + ROOT + "/.tmp/.zcode、server/、docs/、tools/、server/data/cdn/。\n" +
  "输出 CleanReport（removed 带字节数、kept 说明保留原因）。",
);
report({ round: "收尾", status: "清理完成", failed: "无", summary: "共清理 " + clean.totalBytes + " 字节" }, "rounds");

const md = [
  "# 1-1 战斗链路修复报告",
  "",
  "**结论：普通 1-1（mission 5）与紧急 1-1（mission 11）在第 " + finalRound + " 轮通过独立实机验收，并经另一位验收员独立复测确认；普通 1-2（mission 6）上的通用性抽查也通过。** 临时产物已清理，共 " + clean.totalBytes + " 字节。",
  "",
  "## 用户口径对照（独立复测与抽查的结果）",
  ...confirmed.map((v) => "### " + missionLabel(v.missionId) + "（mission_id " + v.missionId + "）\n" + v.checks.map((c) => "- **" + c.item + "** " + (c.pass ? "通过" : "未通过") + "：" + c.evidence.replace(/\n/g, " / ").slice(0, 500)).join("\n")),
  "",
  "## 各轮一览",
  "| 轮次 | 结果 | 失败项 | 改动摘要 |",
  "| --- | --- | --- | --- |",
  ...roundsLog,
  "",
  "## 累积的失败项与线索（修复过程中）",
  ...(lessons.length ? lessons.map((l) => "- " + l.slice(0, 700)) : ["- 首轮即通过，没有失败记录"]),
  "",
  "## 修复前基线",
  "- 普通 1-1：" + base5.baseline.slice(0, 1500),
  "- 紧急 1-1：" + base11.baseline.slice(0, 1500),
  "- 普通 1-2：" + base6.baseline.slice(0, 1500),
  "",
  "## 推送记录",
  ...(pushLog.length ? pushLog.map((p) => "- " + p) : ["- 没有推送记录"]),
  ...(pendingPush > 0 ? ["- **有 " + pendingPush + " 轮的提交没推上去（本地已提交）**"] : []),
  "",
  "## 清理清单（共 " + clean.totalBytes + " 字节）",
  ...clean.removed.slice(0, 60).map((r) => "- " + r.path + "（" + r.bytes + " B）"),
  ...(clean.kept.length ? ["**保留：**"].concat(clean.kept.map((k) => "- " + k)) : []),
  ...(outsideNote.length > 0 ? ["", "**备注：** " + outsideNote] : []),
].join("\n");
await artifact.markdown("report", md, {
  title: "1-1 战斗修复报告",
  description: "普通 1-1（mission 5）与紧急 1-1（mission 11）在第 " + finalRound + " 轮通过独立实机验收与复测，并在普通 1-2 上做了通用性抽查；各轮改动、口径对照、推送记录与清理清单都在这里。",
  primary: true,
});

const result: WorkflowReport = {
  conclusion:
    "普通 1-1（mission 5）与紧急 1-1（mission 11）的战斗链路在第 " + finalRound +
    " 轮通过独立实机验收，并由另一位验收员独立复测确认；普通 1-2（mission 6）上的通用性抽查也通过。" + (toolReady ? "每轮都有日志硬指标交叉核对。" : "") +
    (pendingPush > 0 ? "有 " + pendingPush + " 轮提交没推到私有库，本地已留底。" : "各轮改动都已推送到私有库。") +
    "临时产物已清理 " + clean.totalBytes + " 字节。请实机复验。",
  findings: [
    {
      where: "第 " + finalRound + " 轮",
      what: "最终通过验收的改动：" + roundsLog.filter((l) => l.indexOf("| " + finalRound + " |") >= 0).join(" ").slice(0, 1200),
      evidence: "独立复测与抽查：" + confirmed.map((v) => missionLabel(v.missionId) + " " + v.checks.filter((c) => !c.pass).length + " 项未通过 / 共 " + v.checks.length + " 项").join("；"),
      status: "verified",
      severity: "high",
    },
    ...lessons.slice(0, 40).map((l) => ({ where: "修复过程", what: l.slice(0, 500), evidence: "见报告的各轮记录", status: "verified" as const, severity: "low" as const })),
  ],
  verified: [
    "每轮修法审查：独立审查员读 diff，逐条对照「禁止跳过 / 置空 / 直接调用」等违规形态",
    "每轮回归门：python -m compileall -q server + tools/lua_vararg_check.py + tools/regression_check.py（必须 0 失败），红了回滚本轮",
    "每轮部署自证：双端 sha256 + 服务端 8080/8443 双端口",
    "每轮实机验收：两位独立验收员分别在普通 1-1（mission 5）与紧急 1-1（mission 11）按 V0-V8 走完整流程，带 logcat 毫秒时间线、服务端日志、OCR、像素统计证据",
    "最终一轮另有两位独立复测（没看过修复过程），以及普通 1-2（mission 6）上的一次通用性抽查",
    "每轮改动落位核对：修复手报的每个改动文件都必须真的在仓库里、并且是本轮改的",
    toolReady ? "每轮用 tools/battle_evidence.py 对验收证据做日志硬指标交叉核对（结束回合 / 敌方回合开始不带胜利结果、结算后没有再点终止作战、胜利只在回合开始结算、合围先于判胜）" : "",
    "修复前基线：三位开路员在未修代码上实测（普通 1-1、普通 1-2、紧急 1-1）并写成导航手册 " + ROOT + "/docs/BATTLE_NAV_PLAYBOOK.md",
    "推送私有库 molt213/GF-server-private：" + pushLog.filter((p) => p.indexOf("失败") < 0).length + " 次成功" + (mirrorMode ? "（github.com 不通，走的是 GitHub API 镜像；本地 main 与远端历史已分叉，内容一致）" : ""),
  ].filter((s) => s.length > 0),
  notCovered: [
    "只验收了普通 1-1、紧急 1-1，以及抽查的普通 1-2；机制按通用实现，其它关卡没有逐关实机验收",
    "夜战图（例如 mission 90001）本轮没有验收",
    toolReady ? "" : "判读工具没写成，没有日志硬指标交叉核对",
    pendingPush > 0 ? "有 " + pendingPush + " 轮的提交没能推到私有库（本地已提交留底）" : "",
    "子代理不能看图：画面类验收项（敌队标识、面板词条）靠 OCR 与像素统计判定，不是人眼确认——仍需你实机过目",
    ...pushLog.filter((p) => p.indexOf("失败") >= 0),
    ...(outsideNote.length > 0 ? [outsideNote] : []),
  ].filter((s) => s.length > 0),
};
return result;
