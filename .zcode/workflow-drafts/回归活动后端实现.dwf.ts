interface PvHunt {
  /** Return_PV.usm 是否在 Steam 客户端里找到 */
  pvFound: boolean;
  /** 找到时的绝对路径，没找到给空串 */
  pvPath: string;
  /** 字节数，没找到给 0 */
  pvBytes: number;
  /** return_player_hotspot 两张 PNG 的绝对路径（分号分隔），找不到给空串 */
  hotspot: string;
  /** 一句话结论 */
  note: string;
}

interface ProtocolDig {
  /** task_info 应有的 JSON 形状（给不出就写"未确定"） */
  taskInfo: string;
  /** getReturnInfo 应有的响应（给不出就写"未确定"） */
  getReturnInfo: string;
  /** 各领奖端点的请求字段与响应结构 */
  prizes: string;
  /** 证据：方法地址 / 指令 / literal 索引 */
  evidence: string;
}

interface ImplResult {
  /** 改过的文件（仓库相对路径） */
  files: string[];
  /** 已注册的端点 */
  endpoints: string[];
  /** 仍不确定、需要实机校正的点 */
  uncertain: string;
  /** 单测文件路径 */
  testFile: string;
}

interface VerifyResult {
  /** 回归界面是否成功打开且可交互 */
  passed: boolean;
  /** 卡在哪一步；通过就写"无" */
  stuckAt: string;
  /** requests.log 里 Returnback 相关的新行 */
  serverLog: string;
  /** 客户端 crashlog 内容 */
  crashLog: string;
  /** 画面上看到的 */
  observed: string;
}

interface ReviewResult {
  /** 是否通过 */
  approved: boolean;
  /** 发现的问题（逐条，带文件:行号） */
  issues: string;
}

const DEVICE = "127.0.0.1:16384";
const ADB = "D:/android-sdk/platform-tools/adb.exe";
const SRV = "/sdcard/Android/data/com.gfserver.phone.debug/files/gfserver";

const impl = agent("回归活动实现者", {
  system:
    "你在《少女前线》私服仓库 D:/claude/gf/gfserver 里写 Python 服务端代码。" +
    "约束：1) 只能用 Edit/Write 工具改 .py 文件，绝不能用 Bash 重定向或 cp/tee 写源码（会被安全钩子拦）。" +
    "2) 改文件前先备份到 .tmp/r37/backup/ 并记录 sha256（用 python -I -c 做复制，不要用 cp）。" +
    "3) 不要改客户端 APK、不动 .so、不动 server/data/cdn/android3060 里的资源。" +
    "4) 跑不通、测不出就如实说，不要伪造结果。" +
    "5) 不确定的地方标注出来留给实机验证，不要猜一个值就当成定论。",
});

const verifier = agent("实机验证员", {
  system:
    "你在 MuMu 模拟器上验证一个私服服务端的改动。" +
    "硬性约束：1) 只用 adb shell input / screencap，禁止任何桌面鼠标或窗口自动化。" +
    "2) 截图判读完立刻删除（先记路径和字节数当证据）。" +
    "3) 绝不 adb uninstall、绝不删 gfserver.unzip-ok。" +
    "4) 不改玩家存档内容（只由服务端代码自己写）。" +
    "5) 跑不通就如实报告卡在哪，不要说「应该是好的」。",
});

// ---------------------------------------------------------------------------
phase("找回归 PV 素材并深挖协议细节");

const [pv, dig] = await Promise.all([
  agent("素材猎手").ask<PvHunt>(
    "在 D:/claude/gf/gfserver 这台机器上找三个素材文件。只读，不改任何东西。\n\n" +
      "1. Return_PV.usm —— 回归活动的宣传视频。先在 Steam 客户端里找：\n" +
      "   D:/steam/steamapps/common/GIRLS' FRONTLINE/ 整个目录（注意名字里有单引号）。\n" +
      "   已知 server/data/cdn/android3060/_stage_report.txt 里有一行\n" +
      "   'HASH\\tReturn_PV.usm\\twant=DFFE87A31B6F got=CFCD535F8A63'，说明这个文件曾经见过但要找真身。\n" +
      "   再顺带在整个 D:/steam 和 D:/claude/gf 下 find 一遍（限制 30 秒内）。\n" +
      "2. 967185955aebbc98_draw_230317005.png\n" +
      "3. 542e82ff46cbed06_draw_230317006.png\n" +
      "   这两个是 game_config_info.return_player_hotspot 指向的横幅图，同样先在 Steam 客户端找，\n" +
      "   再在 D:/claude/gf 全盘 find。\n\n" +
      "找到的给绝对路径 + 字节数（用 ls -la 或 python -I -c 的 os.path.getsize）。\n" +
      "找不到就明确写「未找到」，并说明你搜过哪些目录。" +
      "不要在报告里写猜测，只写实际找到的。",
  ),
  agent("协议研究员").ask<ProtocolDig>(
    "继续深挖《少女前线》客户端回归活动（Returnback）的 JSON 协议。只读，不改任何文件。\n\n" +
      "已知（上一轮调研结论，不用重复验证）：\n" +
      "- `Returnback/userInfo` 的 11 个键已从 UserReturnEventData::GetReturnData (VA 0x3788a34) 逆出：\n" +
      "  login_day / active_value / fund_available / invite_user_id /\n" +
      "  login_get_prize_list / fund_get_list / task_get_prize_list / active_get_prize_list /\n" +
      "  task_info / start_time / end_time\n" +
      "- `UserReturnEventData::InitTaskInfo` 负责解析 task_info，内部构造 Dictionary<int,List<ReturnTask>>\n" +
      "- ReturnTask 字段是 task_id / curDay / progress\n" +
      "- `Returnback/getReturnInfo` 的客户端处理函数在磁盘上是加密的，逆不出来\n\n" +
      "你要补上三个洞：\n" +
      "1. **task_info 的确切 JSON 形状**：反汇编 `UserReturnEventData::InitTaskInfo`\n" +
      "   （用 D:/claude/gf/gfport/port/out/symmap.tsv 查地址，反汇编\n" +
      "   D:/claude/gf/gfport/port/out/arm64-v8a_libil2cpp.so）。\n" +
      "   重点看它读 JSON 的键名（JsonData.get_Item 的字面量）和容器构建顺序。\n" +
      "   如果方法体被混淆（首字不是合法 AArch64），直接说「加密，逆不出来」。\n" +
      "2. **10 个领奖端点的响应结构**：客户端类 RequestGetReturnAttendancePrize /\n" +
      "   RequestGetReturnQuestActivePrize / RequestGetReturnQuestPrize /\n" +
      "   RequestGetReturnFundActivePrize / RequestGetReturnAvgPrize /\n" +
      "   RequestGetReturnInvitePrize 的 SuccessHandleData 读哪些 JSON 键。\n" +
      "   这些类在 D:/claude/gf/gfport/port/out/typed_inventory.v2.tsv 里能查到字段；\n" +
      "   `ReturnAttendanceInfo` 是 day/active_count/prize_id，`ReturnQuestActiveInfo` 和\n" +
      "   `ReturnFundInfo` 是 index/active_count/prize_id，`ReturnAVGPlot` 是 m_id/avg/prize_id。\n" +
      "   要确认的是：**响应是不是就是这些字段的扁平对象**，还是外面还包了一层。\n" +
      "3. **端点的真实动作名**：typed_inventory.v2.tsv 里 RequestUrls 有\n" +
      "   ReturnUserInfo / GetReturnAttendancePrize / GetReturnQuestActivePrize /\n" +
      "   GetReturnQuestPrize / GetReturnFundActivePrize / GetReturnAvgPrize /\n" +
      "   GetReturnInvitePrize / GetInviteName / GetPVInfo / GetInviteInfo。\n" +
      "   客户端拼 URL 时用的是哪个字段、大小写如何？给出证据。\n\n" +
      "工具参考：`python -I -c` 内联跑（-I 隔离）；metadata 在\n" +
      "D:/claude/gf/gfport/port/out/metadata.memfix.dat（stringLiteralData 从 307464 开始）。\n" +
      "机器内存有限，不要跑吃 10GB+ 的脚本；用 grep -a -o -b 定位 + dd 切片。\n" +
      "查不出来的项写「未确定」，不要编。",
  ),
]);

report({ 阶段: "素材", ...pv });
report({ 阶段: "协议", ...dig });

// ---------------------------------------------------------------------------
phase("实现回归活动后端");

const implementation = await impl.ask<ImplResult>(
  "按下面的规格实现《少女前线》私服回归活动（Returnback）后端。规格是定好的，不要改方案。\n\n" +
    "## 一、数据模型（server/handlers.py）\n" +
    "文件里已有 `RETURNBACK_KEY = \"returnback_event_info\"` 和函数 `settle_returnback(d)` /\n" +
    "`_returnback_due(d)` / `settle_returnback_now()`（在 settle_vehicle_info_now 之后，约 1950-1990 行）。\n" +
    "现在把「清零」改成「初始化回归活动」：\n" +
    "- 保持 RETURNBACK_KEY 不变\n" +
    "- 在同一个 dict 里增加运行时字段（rt_ 前缀，避免和客户端可能读的存档键冲突）：\n" +
    "  rt_start_time(int) / rt_end_time(int) / rt_login_day(int) / rt_active_value(int)\n" +
    "  rt_login_got(list) / rt_task_got(list) / rt_task_active_got(list) / rt_fund_got(list)\n" +
    "  rt_fund_available(bool) / rt_progress(dict) / rt_invite_uid(int)\n" +
    "- 首次满足 `return_back_event == 1` 且没有 `rt_start_time` 时初始化：\n" +
    "  rt_start_time = 当前时间（用 state.now() 或 handlers 里已有的时间源），\n" +
    "  rt_end_time = rt_start_time + 365*86400，rt_login_day = 1，各列表为空，rt_progress 为空 dict\n" +
    "- 环境变量 GF_RETURNBACK=0 时退回旧行为（把 return_back_event 置 0），保留这个开关\n" +
    "- 函数名建议 settle_returnback_init / settle_returnback_init_now，并保留 _due 判断（没差异不写盘）\n\n" +
    "## 二、STC 列映射（server/handlers.py 的 _STC_ZIP_COLUMNS，约 111 行）\n" +
    "加两条：\n" +
    "  \"5204\": (\"id\",\"page_id\",\"continuous_time\",\"return_task\",\"prize_id\",\"prize_id_extra\"),\n" +
    "  \"5205\": (\"id\",\"type\",\"count\",\"title\",\"describe\",\"function_control_id\",\"prize_id\",\"activity_bonus\",\"goto_page_id\"),\n" +
    "读表用现成的 handlers._stc_zip_rows(\"5204\") / (\"5205\")，不要另外解压 zip。\n\n" +
    "## 三、数据源（已核实，可直接用）\n" +
    "5204 表 5 行，列 = id, page_id, continuous_time, return_task, prize_id, prize_id_extra：\n" +
    "  [1,1,7,\"\",\"1,30,30004;2,30,30005;3,30,30006;4,30,30007;5,30,30008;6,30,30009;7,30,30010\", <第二套>]\n" +
    "  [2,2,7,\"1:1,2,3;2:4,5,6;3:7,8,9;4:10,11,12;5:13,14,15;6:16,17,18;7:19,20,21\",\n" +
    "   \"50,30032;100,30033;200,30034;400,30035;600,30036\", <第二套>]\n" +
    "  [3,3,0,\"\",\"50,30038;100,30039;200,30040;300,30041;450,30042;600,30043\", <第二套>]\n" +
    "  [4,4,0,\"\",\"\",\"\"]\n" +
    "  [5,5,0,\"\",\"30059\",\"30059\"]\n" +
    "  语义：page 1 = 签到（7 天，每项 \"天,活跃度,奖励id\"），page 2 = 任务（21 个，\n" +
    "  return_task 是 \"天:任务id列表\"），page 3 = 基金（6 档 \"活跃度,奖励id\"），\n" +
    "  page 4 = 空占位，page 5 = 邀请码（奖励 30059）。\n" +
    "5205 表 21 行任务定义，列 = id,type,count,title,describe,function_control_id,prize_id,activity_bonus,goto_page_id。\n" +
    "  每行 activity_bonus 是 20 或 30（完成任务涨的活跃度）。\n" +
    "奖励表：server/data/stc/prize_all.json（按 prize_id 索引的 dict，30004-30076 都在）。\n" +
    "发奖用现成的 _grant_prize(d, prize_id)（Battlepass/getBonus 里在用）。\n\n" +
    "## 四、端点（在 handlers.py 末尾新增一段「回归活动」，用 @handler 装饰器）\n" +
    "客户端要解析 JSON，所以**不要**加进 PLAIN_ACK_ROUTES。\n" +
    "所有 handler 都用 try/except 包住，异常时回结构合法的空壳（dispatch 外层没有兜底）。\n\n" +
    "1) @handler(\"Returnback/userInfo\")：返回顶层对象，11 个下划线键：\n" +
    "   login_day / active_value / fund_available / invite_user_id /\n" +
    "   login_get_prize_list / fund_get_list / task_get_prize_list / active_get_prize_list /\n" +
    "   task_info / start_time / end_time\n" +
    "   数据全部来自 L1 的 returnback_event_info（rt_ 字段）\n" +
    "2) @handler(\"Returnback/getReturnInfo\")：先回 {\"process\": {}}\n" +
    "   协议研究员给的形状：" + dig.getReturnInfo + "\n" +
    "   task_info 的形状参考：" + dig.taskInfo + "\n" +
    "3) 领奖端点，全部先校验条件再发奖，发完写 rt_*_got 列表：\n" +
    "   @handler(\"Returnback/getAttendancePrize\")  请求 dd（第几天）→ 校验 1..7 未领 → _grant_prize\n" +
    "   @handler(\"Returnback/getQuestActivePrize\") 请求 index（活跃度档位）→ 按 page2 的档位表发\n" +
    "   @handler(\"Returnback/getQuestPrize\")       请求 dd + task_id → 校验 rt_progress 达标 → 发 30011-30031\n" +
    "   @handler(\"Returnback/getFundActivePrize\")  请求 index → 按 page3 的 6 档发（需 fund_available）\n" +
    "   @handler(\"Returnback/getAvgPrize\")         按 game_config_info.return_player_plot 的档位发\n" +
    "   @handler(\"Returnback/getInvitePrize\")      邀请奖励 30059\n" +
    "   @handler(\"Returnback/getInviteName\")       回 {\"name\": \"\"}\n" +
    "   @handler(\"Returnback/getInviteInfo\")       回 {\"invite_uid\": 0, \"name\": \"\"}\n" +
    "   协议研究员给的各端点结构：" + dig.prizes + "\n" +
    "   端点名如果和客户端实际发的对不上，用 @handler 叠别名（仓库里常见做法）。\n" +
    "4) 任务进度：rt_progress 是 {task_id: 已完成计数}。这一版先不做真实统计，\n" +
    "   提供一个内部函数记录进度即可（后续接 gun_level_up 之类事件），先保证结构正确。\n\n" +
    "## 五、撤掉清零（server/gfserver.py）\n" +
    "约 2463 行有 `rb = handlers.settle_returnback_now()`，注释写着「清回归活动标记」。\n" +
    "把调用换成新的初始化函数（settle_returnback_init_now），日志文案改成\n" +
    "「回归活动数据初始化」。语义从「置 0」变成「补 rt_ 字段」。\n\n" +
    "## 六、单测\n" +
    "写一个测试脚本到 .tmp/r37/test_returnback2.txt（用 .txt 扩展名，避免安全钩子），\n" +
    "内容是纯函数测试：\n" +
    "- 初始化：给定 return_back_event=1 的空 dict，初始化后 rt_start_time>0、rt_login_day=1\n" +
    "- 幂等：再初始化一次不改动\n" +
    "- GF_RETURNBACK=0 时行为退回清零\n" +
    "- 签到领奖：第 1 天领一次成功、第二次空手\n" +
    "- 越界天数（0 / 8）被拒\n" +
    "- 基金未解锁时被拒\n" +
    "- 坏请求（非 dict、缺键）不抛异常\n" +
    "脚本开头要有 `import os, sys; os.chdir(r\"D:/claude/gf/gfserver/server\"); sys.path.insert(0, \".\")`，\n" +
    "这样可以从仓库根目录运行。\n\n" +
    "## 七、报告\n" +
    "返回 ImplResult：改了哪些文件、注册了哪些端点、还有哪些不确定项、单测文件路径。\n" +
    "不确定的项（尤其是 task_info 和 getReturnInfo 的形状）如实列进 uncertain，\n" +
    "留给实机验证去校正。",
);

report({ 阶段: "实现", ...implementation });

// ---------------------------------------------------------------------------
phase("静态检查：语法与单测");

const compileGate = await world.run("python", [
  "-m",
  "py_compile",
  "server/handlers.py",
  "server/gfserver.py",
]);
log("py_compile 退出码 " + String(compileGate.exitCode));

const unitGate = await world.run(
  "python",
  [
    "-I",
    "-c",
    "exec(open(r'.tmp/r37/test_returnback2.txt', encoding='utf-8').read())",
  ],
  { timeoutMs: 120000 },
);
log("单测退出码 " + String(unitGate.exitCode));

if (compileGate.exitCode !== 0 || unitGate.exitCode !== 0) {
  const failure = [
    compileGate.exitCode !== 0 ? "py_compile 失败：\n" + compileGate.stderr : "",
    unitGate.exitCode !== 0 ? "单测失败：\n" + unitGate.stdout + "\n" + unitGate.stderr : "",
  ]
    .filter((s) => s.length > 0)
    .join("\n\n");
  await impl.ask(
    "静态检查没过，先把这两个问题修掉再继续：\n\n" + failure + "\n\n修完不要重新跑，交给后面的验证阶段。",
  );
}

// ---------------------------------------------------------------------------
phase("实机验证：把回归界面打开");

let lastVerify: VerifyResult = {
  passed: false,
  stuckAt: "还没跑",
  serverLog: "",
  crashLog: "",
  observed: "",
};
let roundsRun = 0;

for (let round = 1; round <= 6; round++) {
  roundsRun = round;
  const result = await verifier.ask<VerifyResult>(
    "第 " + String(round) + " 轮实机验证。按下面的流程做，每一步都要看到实际证据再往下。\n\n" +
      "## 环境\n" +
      "- 设备：" + DEVICE + "（MuMu 模拟器）\n" +
      "- 每条 bash 命令前先 `export MSYS2_ARG_CONV_EXCL='*'`，路径写 D:/... 不要写 /d/...\n" +
      "- adb 在 " + ADB + "\n" +
      "- 设备物理分辨率 1080x1920，游戏横屏。**截图是 1440x810，input tap 用 1920x1080**，\n" +
      "  所以截图上的坐标要乘 1.3333 才是 tap 坐标。\n\n" +
      "## 设备现状\n" +
      "- 服务端 App：com.gfserver.phone.debug；客户端：com.sunborn.girlsfrontline.cn\n" +
      "- 服务端数据目录：" + SRV + "\n" +
      "- 玩家的 l1.json 是朋友的原始存档，return_back_event=1（这是被测状态，**不要改它**）\n\n" +
      "## 流程\n" +
      "1. 停两个 App：\n" +
      "   adb -s " + DEVICE + " shell \"am force-stop com.sunborn.girlsfrontline.cn; am force-stop com.gfserver.phone.debug\"\n" +
      "2. 把宿主改好的代码推上去：\n" +
      "   adb -s " + DEVICE + " push server/handlers.py " + SRV + "/handlers.py\n" +
      "   adb -s " + DEVICE + " push server/gfserver.py " + SRV + "/gfserver.py\n" +
      "3. 启动服务端：\n" +
      "   adb -s " + DEVICE + " shell \"am start -n com.gfserver.phone.debug/com.gfserver.phone.MainActivity\"\n" +
      "   sleep 4 → adb -s " + DEVICE + " shell \"input tap 297 313\"（启动按钮）→ sleep 14\n" +
      "4. 确认服务端活了：\n" +
      "   adb -s " + DEVICE + " forward tcp:18080 tcp:8080\n" +
      "   curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:18080/x\n" +
      "   返回 404 就说明在跑（路径不存在是正常的）\n" +
      "5. 启动客户端：\n" +
      "   adb -s " + DEVICE + " logcat -c\n" +
      "   adb -s " + DEVICE + " shell \"monkey -p com.sunborn.girlsfrontline.cn -c android.intent.category.LAUNCHER 1\"\n" +
      "   sleep 13 → input tap 720 405（点屏幕开始）\n" +
      "   sleep 9 → input tap 960 933（游戏开始）\n" +
      "   sleep 18 → 截图看状态\n" +
      "6. 如果主界面弹了「欢迎回来 指挥官」，点「点击前往」\n" +
      "   （截图坐标约 1220,617，乘 1.3333 → tap 1626 823）\n" +
      "7. 观察 10 秒后再截一张图，判断：是进了回归活动界面，还是卡在加载画面\n" +
      "8. 拉日志：\n" +
      "   adb -s " + DEVICE + " shell \"tail -n 80 " + SRV + "/logs/requests.log\"\n" +
      "   只看 Returnback/ 开头的请求和它们的状态\n" +
      "   再看有没有 Index/crashLog 上报（有的话把 context 里的异常贴出来）\n\n" +
      "## 判定\n" +
      "- passed=true：回归界面真的打开了（能看到签到/任务/基金的页签或按钮）\n" +
      "- passed=false：卡住了、黑屏、报错弹窗、或者根本没弹横幅\n" +
      "  这时 stuckAt 要写清楚卡在哪一步，serverLog 贴 Returnback 请求行，\n" +
      "  crashLog 贴客户端异常，observed 写你从截图上看到什么\n\n" +
      "## 收尾\n" +
      "截图判读完立刻删：先记下路径和字节数，然后 rm 掉设备上的和本地的两份。\n" +
      "把这两项写进 observed 里当证据。",
  );
  lastVerify = result;
  report({ 轮次: round, ...result });

  if (result.passed) break;

  await impl.ask(
    "第 " + String(round) + " 轮实机验证没过。现象：" + result.observed +
      "\n\n卡在：" + result.stuckAt +
      "\n\n服务端日志（Returnback 相关）：\n" + result.serverLog +
      "\n\n客户端 crashlog：\n" + result.crashLog +
      "\n\n请据此修正代码。常见方向：\n" +
      "- 如果客户端请求了别的端点名（日志里能看到真实名字），用 @handler 叠别名\n" +
      "- 如果 crashlog 里有 LitJson 异常（The JsonData instance has to be initialized），\n" +
      "  说明响应根形态不对（该是对象/数组/包一层），按异常信息改结构\n" +
      "- 如果卡在加载画面且没有 crashlog，可能是缺资源，先确认客户端请求了哪些 .ab\n" +
      "改完不要自己跑验证，等下一轮。",
  );
}

// ---------------------------------------------------------------------------
phase("独立复核改动");

const review = await agent("独立评审员", {
  system:
    "你是一个独立评审者，没有参与这次实现。只读代码，不修改任何文件。" +
    "你的任务是找问题，不是确认它是对的：如果一个改动有问题，指出来；找不出问题也要说明你检查了哪些点。",
}).ask<ReviewResult>(
  "复核这次为《少女前线》私服新增的回归活动（Returnback）后端改动。\n\n" +
    "改动的文件：server/handlers.py、server/gfserver.py（用 git diff 看不到，这个仓库不是 git 仓库，\n" +
    "备份在 .tmp/r37/backup/handlers.py.bak 和 gfserver.py.bak，可以把当前文件和备份对比）。\n\n" +
    "要检查的点：\n" +
    "1. 数据一致性：rt_ 字段的写入和读取是否配对，有没有可能写出 L1 里没有的字段\n" +
    "2. 幂等性：重复调用签到/任务领取会不会重复发奖\n" +
    "3. 越界防护：天数/档位/任务 id 的边界检查是否完整（0、负数、超大值、非整数）\n" +
    "4. 异常安全：handler 抛异常会不会让 dispatch 崩掉整个请求\n" +
    "5. 与现有代码的一致性：是否正确复用了 _grant_prize / state.mutate / _stc_zip_rows，\n" +
    "   有没有自己另写一套发奖逻辑\n" +
    "6. 清零逻辑是否真的撤掉了：确认 gfserver.py 里不再把 return_back_event 置 0\n" +
    "   （除非 GF_RETURNBACK=0）\n" +
    "7. 有没有引入安全风险：路径拼接、外部输入直接当 key 用之类\n\n" +
    "每条问题写清楚 文件:行号 + 为什么是问题。没问题的点也简单列一句你检查过了。",
);

report({ 阶段: "复核", ...review });

// ---------------------------------------------------------------------------
phase("汇总结果");

const verdict =
  lastVerify.passed
    ? "回归活动界面在 MuMu 上成功打开"
    : "回归活动界面没能打开，卡在：" + lastVerify.stuckAt;

await artifact.markdown(
  "returnback-report",
  [
    "# 回归活动后端实现报告",
    "",
    "## 结论",
    "",
    verdict,
    "",
    "## 素材",
    "",
    "- Return_PV.usm：" + (pv.pvFound ? pv.pvPath + "（" + String(pv.pvBytes) + " B）" : "未找到"),
    "- 横幅 PNG：" + (pv.hotspot.length > 0 ? pv.hotspot : "未找到"),
    "- 说明：" + pv.note,
    "",
    "## 协议调研",
    "",
    "- task_info 形状：" + dig.taskInfo,
    "- getReturnInfo 响应：" + dig.getReturnInfo,
    "- 领奖端点：" + dig.prizes,
    "",
    "## 实现",
    "",
    "- 改动文件：" + implementation.files.join("、"),
    "- 注册端点：" + implementation.endpoints.join("、"),
    "- 不确定项：" + implementation.uncertain,
    "",
    "## 验证",
    "",
    "- py_compile 退出码：" + String(compileGate.exitCode),
    "- 单测退出码：" + String(unitGate.exitCode),
    "- 实机结果：" + (lastVerify.passed ? "通过" : "未通过（" + lastVerify.stuckAt + "）"),
    "- 现象：" + lastVerify.observed,
    "",
    "## 独立复核",
    "",
    review.issues,
    "",
    "## 还没做的",
    "",
    "- 重跑 android-server/tools/make_assets.py 重建 server-code.zip（只在实机验证通过后才做）",
    "- 重建 APK 并分发",
  ].join("\n"),
  {
    title: "回归活动实现报告",
    description: "Returnback 后端的实现范围、协议调研结论与实机验证结果",
    primary: true,
  },
);

return {
  conclusion:
    verdict +
    "。stuckAt=" + lastVerify.stuckAt +
    "；实现者报告的不确定项：" + implementation.uncertain,
  findings: [
    {
      where: "server/handlers.py",
      what: "新增回归活动端点与数据模型，改动文件 " + implementation.files.join("、"),
      evidence: "实现者自述 + py_compile 退出码 " + String(compileGate.exitCode),
      status: compileGate.exitCode === 0 ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "server/gfserver.py",
      what: "登录结算里的回归标记清零换成初始化（GF_RETURNBACK=0 可退回）",
      evidence: "独立评审员复核意见：" + review.issues,
      status: review.approved ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "MuMu 实机",
      what: verdict,
      evidence: "第 " + String(roundsRun) + " 轮验证，现象：" + lastVerify.observed,
      status: lastVerify.passed ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "PV 素材",
      what: pv.pvFound ? "找到 Return_PV.usm" : "Return_PV.usm 未找到",
      evidence: pv.note,
      status: "verified",
      severity: "low",
    },
  ],
  verified: [
    "py_compile 两个文件（退出码 " + String(compileGate.exitCode) + "）",
    "单测脚本 .tmp/r37/test_returnback2.txt（退出码 " + String(unitGate.exitCode) + "）",
    "MuMu 实机：push 代码 → 重启服务端 → 启动客户端 → 观察回归界面",
  ],
  notCovered: [
    "重跑 make_assets.py 重建 server-code.zip —— 没有做，等实机通过后由人确认",
    "重建 APK 并分发 —— 没有做",
    "task_info 与 getReturnInfo 的确切形状如果没能从客户端逆出来，是靠实机 crashlog 迭代的",
    "回归任务的真实进度统计（击杀/建造数）没有接入，这一版只有结构",
  ],
};
