interface Protocol {
  /** used=已刷新次数（初始 0、刷新后 +1）；remaining=剩余次数（初始 task_refresh、刷新后 -1）；unknown=无法判定。 */
  refreshCountSemantics: "used" | "remaining" | "unknown";
  /** get_CanRefresh 成立的初始 refresh_count 值。 */
  initialCount: number;
  /** 刷新响应 SuccessJsonHandleData / UpdateRefresh 读取的 JSON 键。 */
  responseKeys: string[];
  /** DailyRefersh 选择 new_quest_id 的规则。 */
  newQuestRule: string;
  /** 指令/字面量证据（VA、指令片段、键名）。 */
  evidence: string;
  /** 实现必须注意的点。 */
  notes: string;
}

interface ImplResult {
  /** 实际改动的文件绝对路径。 */
  changedFiles: string[];
  /** 新增的 helper 名称。 */
  helpersAdded: string[];
  /** 新增或改动的路由。 */
  handlerRoutes: string[];
  /** 一句话说明改了什么。 */
  summary: string;
  /** 没做或没底的项。 */
  gaps: string[];
}

interface ReviewFinding {
  /** 文件:行。 */
  where: string;
  /** 一句话说清问题。 */
  what: string;
  /** 严重度。 */
  severity: "low" | "medium" | "high";
  /** 建议的修法。 */
  fix: string;
}

interface Review {
  /** 没有 medium/high 问题才为 true。 */
  approved: boolean;
  findings: ReviewFinding[];
}

interface FixResult {
  /** 已修复的条目（对应 findings 的 where/what）。 */
  fixed: string[];
  /** 没修掉的条目。 */
  unresolved: string[];
  notes: string;
}

interface DeviceVerdict {
  /** 实机枚举出的每日任务行数，期望 8。 */
  dailyRows: number;
  /** 实机枚举出的每周任务行数，期望 11。 */
  weeklyRows: number;
  /** requests.log 是否出现 200 Index/refreshDailyQuest。 */
  refreshRequestSeen: boolean;
  /** 刷新前后截图里同一行内容是否真的变了。 */
  refreshChangedRow: boolean;
  /** 重启客户端后刷新结果是否仍在。 */
  persistsAfterRestart: boolean;
  /** logcat 里 IndexOutOfRange/NullReference/KeyNotFound/FATAL 的总数。 */
  exceptionCount: number;
  /** 证据截图绝对路径（交付后清理）。 */
  screenshots: string[];
  /** 命令、日志片段、截图说明。 */
  evidence: string;
  /** 全部通过才为 true。 */
  ok: boolean;
}

interface DeviceAudit {
  /** 证据是否支持 DeviceVerdict 的每一条声称。 */
  confirmed: boolean;
  /** 证据不足或对不上的点。 */
  issues: string[];
  evidence: string;
}

interface ReportResult {
  /** 报告文件绝对路径。 */
  path: string;
  /** 报告全文（用于发布 artifact）。 */
  markdown: string;
  /** 三句话以内的摘要。 */
  summary: string;
}

interface Finding {
  where: string;
  what: string;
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

phase("确认刷新协议与计数语义");
const protocol = await agent("协议分析员", {
  system:
    "你是《少女前线》客户端 IL2CPP 协议分析员。只读，不修改任何文件。只报告反汇编真正显示的内容；" +
    "工具报错或方法加密时把原始输出写进 evidence，语义填 unknown，不要猜。",
}).ask<Protocol>(`工作区 D:/claude/gf/gfserver。客户端符号表 D:/claude/gf/port/out/symmap.tsv；反汇编工具 D:/claude/gf/gfserver/tools/dis_one.py。

用下面的命令反汇编（下标是 symmap.tsv 第一列 gi；--str 会带出字面量）：
1. python D:/claude/gf/gfserver/tools/dis_one.py 64164 --max 400 --str   # DailyWeekItem::get_CanRefresh
2. python D:/claude/gf/gfserver/tools/dis_one.py 64165 --max 400 --str   # DailyWeekItem::get_RefreshCount
3. python D:/claude/gf/gfserver/tools/dis_one.py 64149 --max 500 --str   # DailyQuestOverallInfo::UpdateRefresh
4. python D:/claude/gf/gfserver/tools/dis_one.py 109987 --max 500 --str  # RequestRefreshDailyQuests::SuccessJsonHandleData
5. python D:/claude/gf/gfserver/tools/dis_one.py 62321 --max 500 --str   # DWQuestLableCtrl::DailyRefersh

要回答：
A. refresh_count 的语义：是「已刷新次数」（初始 0，刷新后 +1，CanRefresh 判 < task_refresh=1），还是「剩余次数」（初始 1，刷新后 -1）？给出比较指令与常量。
B. 刷新响应 SuccessJsonHandleData 读哪些键：是 json["daily"] 再 UpdateRefresh，还是直接读顶层 refresh_count/daily_quest_list？UpdateRefresh 又读哪些键？
C. DailyRefersh 的请求字段怎么算：quest_id 来自哪；new_quest_id 是从 daily_quest_pool 去掉 daily_quest_list 任意取，还是限定同 mission_type；noFresh 什么时候 true。
D. 有没有硬编码的每日任务数量（8）或刷新次数上限；task_refresh 是否被读取。

返回 Protocol。evidence 里贴关键指令与字面量，不要只给结论。`);
report({ stage: "protocol", ...protocol });
log(`协议结论：refresh_count=${protocol.refreshCountSemantics}，响应键 ${protocol.responseKeys.join("/")}`);

phase("实现每日 8 条与刷新接口");
const implementer = agent("实现工程师", {
  system:
    "你是《少女前线》私服服务端实现工程师。用 Read/Edit/Write 改代码，不要用 Bash 写源码。" +
    "只动指定文件；没做到的地方写进 gaps，不要声称验证过没跑的检查。",
});
let impl = await implementer.ask<ImplResult>(`只改两个文件：
- D:/claude/gf/gfserver/server/handlers.py
- D:/claude/gf/gfserver/tools/career_audit.py

背景与目标：
5188 Cmd.StcDaily 有 21 行，mission_type 分 1..6 组。官方 game_config_info.daily_extract = "1:2,2:1,3:1,4:1,5:1,6:2"（按组抽 2/1/1/1/1/2 = 8 条）；daily_progress = "6:8317"（完成 6 条领每日奖）。当前 index_quest 把 5188 全部 21 个 id 塞进 daily_quest_list，客户端就显示 21 条；目标改成每天 8 条，并让 Index/refreshDailyQuest 真正可用。周常 5189 = 11 条，保持不动。

协议分析结论（必须遵守；如与代码冲突以它为准）：
${JSON.stringify(protocol)}

服务端实现要求（函数名必须一致，career_audit 会直接调）：
1. 常量：DAILY_QUEST_STATE_FILE = os.path.join(BASE, "data", "daily_quest_state.json")；_DAILY_LOCK = threading.RLock()。读写用临时文件 + os.replace；坏 JSON 当空；写失败不抛（返回内存结果）。
2. _daily_pool_rows() -> [{"id": int, "mission_type": int}]，来自 _stc_zip_rows(5188)，只保留 id>0，按 id 升序。
3. _daily_quotas() -> {int:int}：解析 _game_config_str("daily_extract", "1:2,2:1,3:1,4:1,5:1,6:2")；格式 "1:2,2:1,..."；解析失败或总和<=0 时用默认 {1:2,2:1,3:1,4:1,5:1,6:2}；每组 quota 不超过该组行数。
4. _daily_roll(uid, day_start) -> dict：
   - 按 mission_type 分组；
   - rng = random.Random((day_start // 86400) * 1000003 + (int(uid) if str(uid).isdigit() else 0))；
   - 每组 shuffle 后取 quota 条；
   - 若不足 8 条，从剩余池补足到 8（池不足 8 就全取）；
   - 最终按 id 升序；
   - 返回 {"day": int(day_start), "list": [...], "counts": [0]*len(list), "refreshed": []}。
5. _daily_state_get(uid) -> dict：加 _DAILY_LOCK；读 DAILY_QUEST_STATE_FILE（结构 {str(uid): rec}）；rec["day"] == 当前 day_start 且 list 非空才复用，否则 _daily_roll + 落盘（写失败也返回 roll 结果）。
6. _daily_apply_refresh(rec, quest_id, new_quest_id) -> (rec, changed)：纯函数，不读写文件。
   - quest_id 不在 rec["list"] -> (rec, False)；
   - 候选：new_quest_id 在 5188 池且不在当前 list -> 用它；否则取同 mission_type 的未用 id（按 id 升序）；再否则任意未用 id；都没有 -> (rec, False)；
   - 原位替换；counts[idx] += 1（若协议结论是 remaining 语义则 -= 1，最低 0）；
   - rec["refreshed"].append({"from": qid, "to": cand, "noFresh": bool(no_fresh)}) 这一项由 handler 补 noFresh，或给函数加第四个参数 no_fresh，二选一；
   - 返回 (rec, True)。
7. _daily_block(rec, end_time) -> dict：
   {"refresh_count": 逗号串（元素数必须等于 list 长度，用 rec["counts"]）,
    "daily_quest_pool": 5188 全池 id 的逗号串（21 个）,
    "daily_quest_list": rec["list"] 的逗号串,
    "accomplish_quest_list": "",
    "end_time": int(end_time),
    "progress": 5188.type ∪ 官方 41 键（_WEEKLY_PROGRESS_KEYS）全 0}
8. index_quest 的 daily 改成 _daily_block(_daily_state_get(uid), day_end)；weekly 一行都不要动。
9. _quest_block 改完无引用就删掉（它只被 index_quest 用）；career_audit 里也不要再调它。
10. 新增路由：
    @handler("Index/refreshDailyQuest")
    def index_refresh_daily_quest(uid, req):
        - qid = _career_int(req.get("quest_id"))；nid = _career_int(req.get("new_quest_id"))；no_fresh = bool(req.get("noFresh"))；
        - with _DAILY_LOCK: rec = _daily_state_get(uid)（RLock 可重入）；rec, changed = _daily_apply_refresh(...)；changed 就落盘；
        - day_end = _quest_period_ends(state.now())[0]；block = _daily_block(rec, day_end)；
        - resp = index_quest(uid, {})；resp["daily"] = block；for k,v in block.items(): resp[k]=v；return resp。
    @handler("Index/refreshWeeklyQuest")
    def index_refresh_weekly_quest(uid, req):
        - d = state.load()；block = _weekly_block(d, uid, _quest_period_ends(state.now())[1])；返回 {"weekly": block, **block}；不改任何状态。
11. 安全约束：不要新增任何服务端出站 HTTP 请求；本改动只读本地表/文件。不要动 _weekly_row / _weekly_block / home 的 weekly refresh_count。不要重启服务端。

career_audit.py 更新（保留全部 weekly/career/claim 断言）：
- daily 断言改成：daily_quest_pool == 5188 全 21 个；daily_quest_list 恰好 8 条、⊆ pool、无重复；refresh_count 的元素数 == len(list)。
- 新增纯函数断言（不写 daily 状态文件）：
  a) rec = H._daily_roll(UID, H._bj_day_start(H.state.now()))；len(rec["list"]) == 8；按 mission_type 统计每组数量 == H._daily_quotas() 的 quota（clamp 后）；无重复。
  b) 从 H._daily_pool_rows() 里找一个同 mission_type、不在 rec["list"] 的 id；rec2, changed = H._daily_apply_refresh(rec, rec["list"][0], cand)；changed 为 True；len 不变；counts[0] 按协议语义从初始值 +1/-1；cand 在 rec2["list"]；无重复。
- 注意：index_quest 会为测试 UID 9900001 落一份 daily 状态，这是允许的；纯函数测试本身不落盘。

做完返回 ImplResult：changedFiles 用绝对路径，helpersAdded 列函数名，handlerRoutes 列路由，gaps 写没底的点。`);

phase("跑编译与审计门槛");
let compile = await world.run("python", ["-m", "py_compile", "D:/claude/gf/gfserver/server/handlers.py"], { timeoutMs: 120000, output: { tail: 4000 } });
let audit = await world.run("cmd", ["/c", "set GF_AUDIT_SKIP_CLAIM=1&& python D:\\claude\\gf\\gfserver\\tools\\career_audit.py"], { timeoutMs: 120000, output: { tail: 8192 } });
let gateOk = compile.exitCode === 0 && audit.exitCode === 0;
for (let round = 1; round <= 2 && !gateOk; round += 1) {
  log(`门槛第 ${round} 轮未过（compile=${compile.exitCode}, audit=${audit.exitCode}），交回实现工程师修`);
  const fixed = await implementer.ask<ImplResult>(`门槛没过，修到过为止。

py_compile 退出码 ${compile.exitCode}：
${compile.stderr.slice(-3000)}

career_audit 退出码 ${audit.exitCode}，输出末尾：
${audit.stdout.slice(-6000)}

只修与本次改动相关的问题；不要动周常和无关代码。返回更新后的 ImplResult。`);
  impl = fixed;
  compile = await world.run("python", ["-m", "py_compile", "D:/claude/gf/gfserver/server/handlers.py"], { timeoutMs: 120000, output: { tail: 4000 } });
  audit = await world.run("cmd", ["/c", "set GF_AUDIT_SKIP_CLAIM=1&& python D:\\claude\\gf\\gfserver\\tools\\career_audit.py"], { timeoutMs: 120000, output: { tail: 8192 } });
  gateOk = compile.exitCode === 0 && audit.exitCode === 0;
}
report({ stage: "gates", gateOk, compileExit: compile.exitCode, auditExit: audit.exitCode, auditTail: audit.stdout.slice(-2000) });
log(`门槛：py_compile=${compile.exitCode}，career_audit=${audit.exitCode}，gateOk=${gateOk}`);

phase("独立评审并修复");
const reviewer = agent("独立评审员", {
  system:
    "你是独立代码评审员。只读，不编辑任何文件。目标是找出会让用户再次看到「21 条 / 刷新没反应 / 崩溃」的问题；" +
    "没有真问题才 approved=true。每条 finding 必须给文件行号和可执行的修法。",
});
const review = await reviewer.ask<Review>(`评审本轮每日任务改动。

必读：
- D:/claude/gf/gfserver/server/handlers.py（grep _daily_、_quest_block、Index/Quest、refreshDailyQuest 的实际行号）
- D:/claude/gf/gfserver/tools/career_audit.py
- 协议结论：${JSON.stringify(protocol)}
- 实现自述：${JSON.stringify(impl)}

逐项检查：
1) daily_quest_list 与 refresh_count 的元素数是否严格相等（客户端按下标取；长度不符 = IndexOutOfRangeException）。
2) daily_quest_pool 是否仍是 5188 全 21 个（刷新候选来源）；list 是否 8 条且全部来自 pool、无重复。
3) 刷新响应是否同时覆盖 nested daily 与顶层平铺；UpdateRefresh 需要的键是否齐全。
4) refresh_count 初始值是否符合 get_CanRefresh 语义（0=已用 vs 1=剩余），刷新后变化方向是否正确。
5) 状态落盘、日期切换、_DAILY_LOCK 重入（handler 里再调 _daily_state_get / index_quest）是否会死锁或丢更新。
6) 表缺失、坏 JSON、写失败时是否仍返回合法块而不是抛异常。
7) 周常 11 条、_weekly_row / _weekly_block / home weekly 是否完全没改。
8) career_audit 的新断言是否真能抓住 8 条、长度相等、刷新替换，而不是自证。
只报真问题，返回 Review。`);

let fixResult: FixResult = { fixed: [], unresolved: [], notes: "评审未要求修复" };
const fixer = agent("修复工程师", {
  system:
    "你是修复工程师。只修评审/实机明确指出的问题，用 Read/Edit/Write 改代码，不要用 Bash 写源码；" +
    "修完在 fixed 里逐条对应，没修掉的放 unresolved，不要声称跑过没跑的检查。",
});
if (!review.approved || review.findings.some((f) => f.severity !== "low")) {
  fixResult = await fixer.ask<FixResult>(`按下面 findings 修代码，只改本次相关文件（handlers.py / career_audit.py）：

${JSON.stringify(review.findings)}

修完返回 FixResult；每条 fixed 用「where + what」对应。`);
  report({ stage: "review-fix", ...fixResult });
  if (fixResult.fixed.length > 0) {
    phase("跑编译与审计门槛");
    compile = await world.run("python", ["-m", "py_compile", "D:/claude/gf/gfserver/server/handlers.py"], { timeoutMs: 120000, output: { tail: 4000 } });
    audit = await world.run("cmd", ["/c", "set GF_AUDIT_SKIP_CLAIM=1&& python D:\\claude\\gf\\gfserver\\tools\\career_audit.py"], { timeoutMs: 120000, output: { tail: 8192 } });
    gateOk = compile.exitCode === 0 && audit.exitCode === 0;
    log(`评审修复后门槛：py_compile=${compile.exitCode}，career_audit=${audit.exitCode}`);
  }
}
report({ stage: "review", approved: review.approved, findings: review.findings });

phase("实机验证每日 8 条与刷新");
const operator = agent("实机操作员", {
  system:
    "你是实机验收员。只报告你真正看到的截图、日志和命令输出；做不到的步骤写进 evidence，绝不编造。" +
    "不要改任何源码，不要改宿主机系统时间，不要删除截图。",
});
let dev = await operator.ask<DeviceVerdict>(`目标：在 MuMu 模拟器上用真实客户端验证「每日任务 8 条 + 刷新可用 + 周常仍 11 条」。

环境与路径：
- 服务端目录 D:/claude/gf/gfserver；客户端包 com.sunborn.girlsfrontline.cn。
- 截图统一放 D:/claude/gf/gfserver/docs/shots_r24/（先建目录）。
- 日志：D:/claude/gf/gfserver/server/logs/requests.log、server/logs/server_stdout.log。
- 参考 D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_15.md 第 5 节的实机步骤与坐标（主界面任务按钮 (855,1020)，分辨率 1920x1080 口径）；坐标必须先用截图确认，不要盲点。

步骤：
1. 重启服务端：cd /d D:/claude/gf/gfserver 后 cmd //c stop_server.bat，再 cmd //c start_server.bat；用 netstat -ano | grep -E ":80 |:443 " 确认监听；tail server/logs/server_stdout.log 确认无 Traceback。
2. adb devices 确认模拟器在线；不在线就尝试启动 MuMu（可查 setup_device.bat / 文档），仍失败则 ok=false 并说明。
3. 冷启动客户端：adb shell am force-stop com.sunborn.girlsfrontline.cn；adb shell am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity；等 20-40 秒；截图。
4. 点开始/游戏开始进主界面；点任务按钮；截图确认进入任务面板。
5. 每日行枚举：从每日区第一条开始，截一张、向上滑一段、再截，直到出现「每周要务」标题；数出每日行数（期望 8），记录每行进度文本（如 0/50）。
6. 找刷新按钮：每日行右侧找「刷新」/循环箭头按钮；截图量出像素坐标后点击；如出现确认框，截图并点确认。
7. 刷新后截图；对比刷新前后同一行的任务名/进度是否变化。
8. 证据：grep -a "Index/refreshDailyQuest" server/logs/requests.log | tail -5；adb logcat -d -s Unity:V > shots_r24/logcat.txt；统计 IndexOutOfRangeException / NullReferenceException / KeyNotFoundException / FATAL EXCEPTION 次数。
9. 持久化：adb shell am force-stop；重新启动客户端；再进任务面板；确认刷新后的任务仍在、每日仍 8 条。
10. 周常：向下滑到「每周要务」，滚动枚举行数（期望 11）。
11. 返回 DeviceVerdict：dailyRows、weeklyRows、refreshRequestSeen、refreshChangedRow、persistsAfterRestart、exceptionCount、screenshots（绝对路径数组）、evidence（命令/日志/截图说明）、ok。
若刷新按钮不存在或点了没反应：不要伪造；refreshChangedRow=false，并在 evidence 里贴截图路径与日志证据。`);
report({ stage: "device", ...dev });
log(`实机：每日 ${dev.dailyRows} 行，周常 ${dev.weeklyRows} 行，刷新请求 ${dev.refreshRequestSeen}，行变化 ${dev.refreshChangedRow}，ok=${dev.ok}`);

if (!dev.ok) {
  const deviceFix = await fixer.ask<FixResult>(`实机验证未通过，按证据修代码（只改 handlers.py / career_audit.py）：

${dev.evidence}

DeviceVerdict：${JSON.stringify(dev)}

先判断是代码问题还是客户端/操作问题；只修代码问题。返回 FixResult。`);
  report({ stage: "device-fix", ...deviceFix });
  if (deviceFix.fixed.length > 0) {
    phase("跑编译与审计门槛");
    const c2 = await world.run("python", ["-m", "py_compile", "D:/claude/gf/gfserver/server/handlers.py"], { timeoutMs: 120000, output: { tail: 4000 } });
    const a2 = await world.run("cmd", ["/c", "set GF_AUDIT_SKIP_CLAIM=1&& python D:\\claude\\gf\\gfserver\\tools\\career_audit.py"], { timeoutMs: 120000, output: { tail: 8192 } });
    gateOk = c2.exitCode === 0 && a2.exitCode === 0;
    if (gateOk) {
      dev = await operator.ask<DeviceVerdict>(`代码已按上一轮实机失败证据修复，门槛已过。重新做一遍完整实机验证（重启服务端、冷启动客户端、8 条每日、点刷新、重启客户端持久化、周常 11 条），返回新的 DeviceVerdict。上一轮证据：${dev.evidence}`);
      report({ stage: "device-retry", ...dev });
      log(`实机复验：每日 ${dev.dailyRows} 行，刷新请求 ${dev.refreshRequestSeen}，行变化 ${dev.refreshChangedRow}，ok=${dev.ok}`);
    }
  }
}

phase("独立核对实机证据");
const devAuditor = agent("实机复核员", {
  system:
    "你是独立实机复核员。只读，不操作设备、不编辑文件。用 Read 看截图、用 grep 看日志，逐条核对 DeviceVerdict；" +
    "证据不足就写进 issues，不要替操作员圆场。",
});
const devAudit = await devAuditor.ask<DeviceAudit>(`核对下面这份实机结论是否被证据支持：

${JSON.stringify(dev)}

要核对的点：
1) 每日行数：打开 shots_r24 里的每日区截图（Read 图片），数出不同的每日任务行；确认 dailyRows=8。
2) 刷新：对比刷新前后截图，同一行的任务名/进度是否真的变化；requests.log 里是否真有 200 Index/refreshDailyQuest；logcat 里异常计数是否与 exceptionCount 一致。
3) 持久化：重启客户端后的截图里，刷新后的任务是否仍在，每日是否仍 8 条。
4) 周常：截图里是否仍 11 行。
5) 任何 DeviceVerdict 声称但截图/日志不支持的点，写进 issues。
返回 DeviceAudit：confirmed、issues、evidence。`);
report({ stage: "device-audit", ...devAudit });
log(`实机独立复核：confirmed=${devAudit.confirmed}，issues=${devAudit.issues.length}`);

phase("写报告");
const reporter = agent("报告撰写员", {
  system:
    "你是技术报告撰写员。只写证据支持的内容，没验证的明确写「未验证」。用 Write 工具写文件，不要删截图。",
});
const rep = await reporter.ask<ReportResult>(`把本轮工作写成中文报告，写到两个路径（内容相同）：
- D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_16.md
- D:/claude/gf/docs/WORKFLOW_FIX_REPORT_16.md

结构：
1 结论：每日是否变成 8 条、刷新是否可用、周常是否仍 11；没做到就直说。
2 依据：5188.mission_type 1..6；game_config_info.daily_extract = "1:2,2:1,3:1,4:1,5:1,6:2"（2+1+1+1+1+2=8）；daily_progress = "6:8317"；task_refresh = 1。
3 代码改动：文件/函数/路由/状态文件（daily_quest_state.json），引用真实行号。
4 门槛结果：py_compile、career_audit 的 passed/failed（报告里写实际数字）。
5 实机复验：设备、步骤、dailyRows/weeklyRows/refresh 证据、异常计数、截图路径（注明交付后清理）。
6 独立复核：评审 findings 与实机复核结论，逐条写是否确认。
7 未覆盖/风险：周常刷新只做不改状态的兜底；官方刷新响应样本未抓到；其他没验证的点。
8 文件变更清单。

本轮数据：
协议：${JSON.stringify(protocol)}
实现：${JSON.stringify(impl)}
门槛：gateOk=${gateOk}，py_compile=${compile.exitCode}，career_audit=${audit.exitCode}
评审：${JSON.stringify(review)}
评审修复：${JSON.stringify(fixResult)}
实机：${JSON.stringify(dev)}
实机复核：${JSON.stringify(devAudit)}

返回 ReportResult：path（主报告路径）、markdown（全文）、summary（三句话以内）。`);
try {
  await artifact.markdown("report", rep.markdown, {
    title: "第16轮：每日任务 8 条与刷新修复",
    description: "每日任务从 21 条改为官方配置的 8 条，新增 Index/refreshDailyQuest 并实机验证；周常保持 11 条。",
    primary: true,
  });
} catch {
  await artifact.markdown("report", `# 第16轮报告\n\n完整报告已写入 ${rep.path}，但全文发布失败；请直接打开该文件。\n\n摘要：${rep.summary}`, {
    title: "第16轮：每日任务 8 条与刷新修复",
    primary: true,
  });
}
log(`报告已写入 ${rep.path}`);

phase("清理截图");
const cleaned = await world.run("cmd", ["/c", "if exist \"D:\\claude\\gf\\gfserver\\docs\\shots_r24\" rmdir /s /q \"D:\\claude\\gf\\gfserver\\docs\\shots_r24\""], { timeoutMs: 60000, output: "discard" });
log(`截图清理退出码 ${cleaned.exitCode}`);

const findings: Finding[] = [];
for (const f of review.findings) {
  findings.push({ where: f.where, what: f.what, evidence: f.fix, status: "unconfirmed", severity: f.severity });
}
for (const issue of devAudit.issues) {
  findings.push({ where: "实机验证", what: issue, evidence: devAudit.evidence, status: "verified", severity: "high" });
}

const okAll = gateOk && dev.ok && devAudit.confirmed;
const result: WorkflowReport = {
  conclusion: okAll
    ? `每日任务已改为 8 条，Index/refreshDailyQuest 已实现并实机验证：请求 200、刷新后行内容变化、重启客户端仍保持；周常仍 11 条。`
    : `本轮未完全通过：门槛 ${gateOk ? "通过" : "失败"}，实机 ${dev.ok ? "通过" : "失败"}（每日 ${dev.dailyRows} 条、刷新请求 ${dev.refreshRequestSeen}、行变化 ${dev.refreshChangedRow}），独立复核 ${devAudit.confirmed ? "通过" : "未通过"}。详见报告。`,
  findings,
  verified: [
    `python -m py_compile server/handlers.py 退出码 ${compile.exitCode}`,
    `career_audit.py 退出码 ${audit.exitCode}（GF_AUDIT_SKIP_CLAIM=1）`,
    `实机：每日 ${dev.dailyRows} 行、周常 ${dev.weeklyRows} 行、refresh 请求 ${dev.refreshRequestSeen ? "已出现" : "未出现"}、行变化 ${dev.refreshChangedRow}、持久化 ${dev.persistsAfterRestart}、异常 ${dev.exceptionCount}`,
    `实机证据独立复核：${devAudit.confirmed ? "通过" : "未通过"}`,
  ],
  notCovered: [
    "周常刷新（Index/refreshWeeklyQuest）只做了不改状态的兜底，未实现真正的周常换任务。",
    "官方服务器的刷新响应样本没有抓到；响应键以反汇编与实机行为为准。",
    "按用户要求，实机截图在报告交付后已清理，报告中的截图路径不再可打开。",
  ],
};
return result;