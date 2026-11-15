interface WeeklyFix {
  /** 是否已经把 Index/Quest 的 weekly 块改成客户端 WeeklyQuestOverallInfo 的形状。 */
  ok: boolean;
  /** 实际改动的文件，绝对路径。 */
  changed: string[];
  /** 新 weekly 块实际发出的键名。 */
  weeklyKeys: string[];
  /** 自检命令与输出摘要。 */
  selfCheck: string;
  /** 没做到或需要人拍板的地方。 */
  problems: string[];
}

interface FrameMeasurement {
  /** chibi=角色渲染、ui=界面底板、accessory=配件缺失、unknown=测不出。 */
  kind: "chibi" | "ui" | "accessory" | "unknown";
  /** 衣柜截图绝对路径。 */
  screenshot: string;
  /** 面积大于等于 3000 的近黑连通域个数。 */
  components: number;
  /** 最像黑框的域 bbox [x,y,w,h]，没有给 []。 */
  frameBBox: number[];
  /** 该域 area 除以 bbox 面积。 */
  fill: number;
  /** 该域平均 RGB。 */
  meanRGB: number[];
  /** 命中的 max(RGB) 阈值。 */
  thresholdMaxRGB: number;
  /** 该域是否包住 chibi。 */
  chibiHit: boolean;
  /** 实际执行的命令。 */
  command: string;
  /** 读图与工具输出里值得记录的观察。 */
  notes: string;
}

interface FrameFix {
  /** 是否已经落了一处有证据的修复。 */
  ok: boolean;
  /** 判定的黑框成因。 */
  cause: string;
  /** 具体改了什么。 */
  fix: string;
  /** 改动文件，绝对路径。 */
  changed: string[];
  /** 命令与输出摘要。 */
  evidence: string;
  /** 还没解决或需要再看的部分。 */
  residual: string;
  problems: string[];
}

interface LiveVerify {
  /** 周常面板是否有真实任务行且没有异常。 */
  ok: boolean;
  /** 每周事务列表里看到的任务行数。 */
  weeklyRows: number;
  /** logcat 里 NullReferenceException 的行数。 */
  nre: number;
  /** logcat 里 KeyNotFoundException 的行数。 */
  keynotfound: number;
  /** 衣柜黑框：gone 消失、present 还在、unchanged 没测到。 */
  frame: "gone" | "present" | "unchanged";
  /** 截图绝对路径。 */
  screenshots: string[];
  /** logcat 文件绝对路径。 */
  logcat: string;
  /** 命令与输出摘要。 */
  evidence: string;
  problems: string[];
}

interface ReviewIssue {
  /** 严重度：high 只给会导致返工或用户可见故障的问题。 */
  severity: "low" | "medium" | "high";
  /** 一句话说明问题。 */
  what: string;
  /** 文件行号或命令输出。 */
  evidence: string;
}

interface Review {
  /** 是否批准本轮修复。 */
  approved: boolean;
  /** 发现的问题，按严重度排序。 */
  issues: ReviewIssue[];
  /** 实际核对过的项。 */
  checked: string[];
}

interface Repair {
  ok: boolean;
  changed: string[];
  evidence: string;
  problems: string[];
}

interface ReportOut {
  /** 报告绝对路径。 */
  reportPath: string;
  /** 报告摘要 markdown，给发布卡片用。 */
  summaryMd: string;
  problems: string[];
}

const ROOT = "D:/claude/gf/gfserver";
const SHOTS = "D:/claude/gf/docs/shots_r23";
const ADB = "E:/Program Files/Netease/MuMu/nx_main/adb.exe";

phase("修好周常面板的响应形状");
const weeklyFixer = agent("周常修复员", {
  system:
    "你改一个 Python 私服（D:/claude/gf/gfserver）的协议响应形状。按给定设计落代码，不要重新调查已经闭合的根因；每条结论要能指到文件行号。做不到就说明并给最小替代，不要静默偏离。被环境卡住（文件不存在、命令跑不了）就 escalate 说明。",
});
const weeklyFix = await weeklyFixer.ask<WeeklyFix>(
  `仓库根 ${ROOT}。修一个已定位的服务端 bug：客户端「任务 → 每周事务」列表空白，logcat 里 DailyWeekQuestCtrl.InitData 抛 NullReferenceException（0x2ec2c7c）。

根因（已用反汇编 + 官方样本闭合，不要再调查）：Index/Quest 的 weekly 块复用了 daily 形状（daily_quest_list 等），而客户端 WeeklyQuestOverallInfo 读的是 weekly_quest_list / weekly_quest_pool / locked_quest_list / weekly_accumulation。

要做的事：
1) 先读 ${ROOT}/server/handlers.py 的 _quest_block（约 21795-21821）、_weekly_row（21824-21851）、index_quest（21855 起），确认现状。
2) 新增 _weekly_block(d, uid, end_time)，返回的键必须完全一致：
   id, user_id, refresh_count, weekly_quest_pool, weekly_quest_list, accomplish_quest_list, locked_quest_list, end_time, weekly_accumulation, progress, weekly_progress
   规则：
   - 除 progress / weekly_progress 外全部是字符串；end_time 用 str(int(end_time))。
   - weekly_quest_pool 和 weekly_quest_list 都等于 _quest_id_list(5189) 的逗号串（实测 1..11）。
   - locked_quest_list = 最后一个 id 的字符串。
   - accomplish_quest_list = 空串（没有真实完成源，不要假报完成）。
   - progress = 41 个 _WEEKLY_PROGRESS_KEYS 键，值全 0；weekly_progress 是同一份字典（兼容别名）。
   - 不要包含 daily_quest_list / daily_quest_pool，weekly 块必须是 weekly 形状。
3) index_quest 的 "weekly" 改为 _weekly_block(d, uid, week_end)；daily 保持 _quest_block(day_end, 5188) 不动；career 与 listTodo 一行都不要改。
4) 更新 ${ROOT}/tools/career_audit.py：weekly 块断言 weekly_quest_list / weekly_quest_pool / locked_quest_list 是数字 CSV、weekly_quest_list 集合等于 5189 的 id 集合、end_time 是数字字符串、weekly_accumulation 存在、progress 含 41 个官方键且无 identity 数字键、weekly 块不含 daily_quest_list。保留原有全部断言。
5) 只跑 py_compile 自检；不要跑完整 career_audit（它会写邮件和账本，脚本会跑只读版）。
6) 不要动 daily/career 行为，不要动 shader、资源包、清单。

返回 ok、changed（绝对路径）、weeklyKeys（实际发出的键）、selfCheck（命令 + 输出摘要）、problems。`,
);

phase("守住静态门槛");
let compileGate = await world.run("python", [
  "-m",
  "py_compile",
  "D:/claude/gf/gfserver/server/handlers.py",
  "D:/claude/gf/gfserver/tools/career_audit.py",
]);
if (compileGate.exitCode !== 0) {
  await weeklyFixer.ask(`py_compile 失败，修到通过再返回：\n${compileGate.stderr}`);
  compileGate = await world.run("python", [
    "-m",
    "py_compile",
    "D:/claude/gf/gfserver/server/handlers.py",
    "D:/claude/gf/gfserver/tools/career_audit.py",
  ]);
}
let auditGate = await world.run("cmd", [
  "/c",
  "set GF_AUDIT_SKIP_CLAIM=1&& python D:\\claude\\gf\\gfserver\\tools\\career_audit.py",
]);
if (auditGate.exitCode !== 0) {
  await weeklyFixer.ask(`只读 career_audit 失败，按输出修到通过：\n${auditGate.stdout}\n${auditGate.stderr}`);
  auditGate = await world.run("cmd", [
    "/c",
    "set GF_AUDIT_SKIP_CLAIM=1&& python D:\\claude\\gf\\gfserver\\tools\\career_audit.py",
  ]);
}
report({
  stage: "周常响应",
  ok: weeklyFix.ok && compileGate.exitCode === 0 && auditGate.exitCode === 0,
  keys: weeklyFix.weeklyKeys.join(","),
});

phase("测出衣柜黑框的真实形态");
const frameMeasurer = agent("黑框测量员", {
  system:
    "你只做实机测量，不改服务端和客户端的任何文件（可以在仓库里新建只读分析脚本）。截图必须用 Read 看图确认内容，不能只看命令返回。测不出来就写 unknown 并说明卡点，不要瞎猜。",
});
const measurement = await frameMeasurer.ask<FrameMeasurement>(
  `环境：Windows + Git Bash。仓库 ${ROOT}。adb="${ADB}" -s emulator-5554。客户端包名 com.sunborn.girlsfrontline.cn。服务端已在运行，不要重启。

任务：测出衣柜里指挥官 chibi 的「黑框」到底是什么。上一轮只按 fill>=0.85 找实心矩形，漏掉了空心框；这次必须按空心框口径测。

1) 写只读工具 ${ROOT}/tools/analyze_black_frame.py：输入一张 PNG；按 max(RGB) 阈值 30/45/60/75 做 8 连通域；输出每个面积>=3000 的域的 bbox / area / fill(=area/bbox面积) / 平均RGB；额外识别空心框（bbox面积/area>=3 且轴对齐边框带覆盖率>0.8）；把包住画面中部的域单独列出；保存 2x 放大裁图。结果只写到 ${SHOTS}/，不要写进仓库。
2) 用 adb 截图：先 adb shell pidof 看客户端是否在跑；没跑就 adb shell am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity 并等加载。截图用 adb exec-out screencap -p > 文件，存到 ${SHOTS}/。先截主界面确认状态；再按上一轮坐标点 (160,40) 进生涯页、点 (310,985) 进衣柜；每步截图确认点到了，坐标不对就按截图调整。
3) 对 wardrobe.png 跑工具，并用 Read 看图复核。
4) 判定 kind：
   - 包住 chibi 的环形/矩形近黑域（fill 0.08~0.6）→ "chibi"；如果矩形与轮廓无关、是轴对齐底板 → "ui"；
   - 只有配件位置的黑块 → "accessory"；
   - 看不到明显黑框 → "unknown"，并在 notes 里说明。
5) 返回 kind、screenshot、components、frameBBox、fill、meanRGB、thresholdMaxRGB、chibiHit、command、notes。

不要清理截图，脚本最后统一清理。`,
);
report({ stage: "黑框测量", kind: measurement.kind, fill: measurement.fill, bbox: measurement.frameBBox.join(",") });

phase("按测量结果修黑框");
const frameFixer = agent("黑框修复员", {
  system:
    "你是 Unity 资源与渲染排障工程师。先读工具源码确认用法再动手；每次改 CDN 包必须备份、自检、更新清单并跑 verify_manifest_full。无法确证就给出剩余风险和下一步，不要假装修好。不要改系统时间，不要请求任何外网 URL。",
});
const frameFix = await frameFixer.ask<FrameFix>(
  `仓库 ${ROOT}。测量结果：${JSON.stringify(measurement)}。

硬约束：不要改系统时间；不要请求外网 URL；改 CDN 资源必须走：备份 -> 落盘 -> dump_bundle_shaders / dump_manifest --grep 自检 -> python ${ROOT}/tools/verify_manifest_full.py -> python ${ROOT}/tools/manifest_diff.py --old <备份> --new <新清单>（禁止 CRITICAL 删除/改哈希）-> 清单 resVison+1。当前清单是压缩的，grep 不可用，必须用 dump_manifest.py --grep。

按 kind 分派：
- "accessory"：先跑 python ${ROOT}/tools/dump_manifest.py ${ROOT}/server/data/cdn/ResConfigLocal --grep resource_commander_class，确认 class29 / class36（以及 dressed 用到的 class11）的 bundle 条目与 asset 行是否存在。缺就用 ${ROOT}/tools/add_bundle_entries.py 追加（append-only，不许删改已有条目），给 resource_spine 的 commander prefab 行补 hasCodes，resVison+1，verify_manifest_full。
- "chibi"：按 server/content/player/l1.json 的 dressed（1112/2920/1131/3640/1151）定位 atlas 页，只读解码 alpha（四角 RGBA、alpha==0 占比、rgbNearBlack 且 alpha>0 占比、边缘暗环宽度、格式）。若是 DXT5 黑边/暗环 -> 对相关页做 alpha bleed 后重编码（优先 RGBA32，复用 ${ROOT}/tools/repack_bundle.py；必要时写 ${ROOT}/tools/fix_commander_atlas_alpha.py），重打包 charactercommander.ab，清单 resVison+1。若四角 alpha=255 且 RGB 黑 -> 从 PC 原件/备份找带 alpha 的源重导。若贴图正常 -> 查 resource_spine 里 commander part prefab 的 SkeletonAnimation.skeletonDataAsset PPtr 是否解析到 charactercommander.ab 的 SkeletonDataAsset，必要时补 hasCodes。
- "ui"：在 resourceui* / resourcespineadd 的 prefab 里找覆盖 bbox 的 Image/RawImage，检查 sprite/texture 是否 null、material 是否黑、是否 disable blackcard；补缺失 bundle 条目并补 hasCodes，或改指已存在的官方资源。
- "unknown"：先做差分实验——临时把 charactercommander.ab 的 169 个材质 _Color alpha 改成 0（或 _MainTex 换全透明贴图），按现有清单流程上线，冷启动进衣柜截图：黑框消失按 "chibi" 处理，仍在按 "ui" 处理。实验后必须还原并再 resVison+1。

关键路径：charactercommander.ab = ${ROOT}/server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab；清单 = ${ROOT}/server/data/cdn/ResConfigLocal；备份在 ${ROOT}/server/data/cdn/_bak_android/。

不要跑实机复验（脚本会另派人）。返回 ok、cause、fix、changed、evidence（命令 + 输出摘要）、residual、problems。`,
);
report({ stage: "黑框修复", ok: frameFix.ok, cause: frameFix.cause, residual: frameFix.residual });

phase("跑修复后的资源与数据门槛");
const manifestGate = await world.run("python", ["D:/claude/gf/gfserver/tools/verify_manifest_full.py"]);
const compileGate2 = await world.run("python", [
  "-m",
  "py_compile",
  "D:/claude/gf/gfserver/server/handlers.py",
  "D:/claude/gf/gfserver/tools/career_audit.py",
]);
const auditGate2 = await world.run("cmd", [
  "/c",
  "set GF_AUDIT_SKIP_CLAIM=1&& python D:\\claude\\gf\\gfserver\\tools\\career_audit.py",
]);

phase("实机复验周常与衣柜");
const verifier = agent("实机复验员", {
  system:
    "你只做实机验证，不改服务端代码、不改资源包。截图必须用 Read 看图确认内容；logcat 计数用 grep -c -F。发现不了就如实写 problems，不要编造行数。",
});
let live = await verifier.ask<LiveVerify>(
  `仓库 ${ROOT}，adb="${ADB}" -s emulator-5554，客户端 com.sunborn.girlsfrontline.cn。

1) 重启服务端让 handlers.py 生效：先跑 stop_server.bat，再用 powershell Start-Process 隐藏窗口跑 start_server.bat；等 4 秒，用 Get-NetTCPConnection -LocalPort 80,443 确认监听 pid 变了，并确认 server/logs/server_stdout.log 尾部是启动横幅、没有 Traceback。
2) 冷启动客户端：adb logcat -c；adb shell am force-stop com.sunborn.girlsfrontline.cn；adb shell am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity。一路点到主界面（上一轮路径：点击屏幕开始 -> 游戏开始 (933,950)）。
3) 任务 -> 每周事务（底部任务 855,1020；每周事务是默认页签）：截图，Read 看图数出列表里出现的任务行数，记 weeklyRows。要求不再空白。
4) 生涯页 (160,40) -> 衣柜 (310,985)：截图，Read 看图判断黑框是否还在，记 frame（gone / present / unchanged）。
5) adb logcat -d -s Unity:V 存到 ${SHOTS}/logcat_unity_r23.txt，数 NullReferenceException、KeyNotFoundException。
6) 所有截图存 ${SHOTS}/。

返回 ok、weeklyRows、nre、keynotfound、frame、screenshots、logcat、evidence、problems。`,
);
report({ stage: "实机复验", ok: live.ok, rows: live.weeklyRows, nre: live.nre, frame: live.frame });

phase("独立复核本轮改动");
const reviewer = agent("独立复核员", {
  system:
    "你做独立复核，不参与改动，不编辑任何文件。优先找能推翻结论的证据；批准要拿证据换。只凭现有文件、日志、截图和只读命令判断。",
});
let review = await reviewer.ask<Review>(
  `仓库 ${ROOT}。复核本轮的四处改动：server/handlers.py 的 weekly 块、tools/career_audit.py 的断言、黑框修复（资源/清单）、实机结果。

必须实际核对：
1) 用只读命令打印 Index/Quest 的 weekly 键：cd ${ROOT}/server && python -c "import handlers as H; w=H._weekly_block(H.state.load(),'9900001',1790524800); print(sorted(w)); print(w['weekly_quest_list']); print(len(w['progress']))"。断言 weekly_quest_list / weekly_quest_pool / locked_quest_list / weekly_accumulation 存在，且没有 daily_quest_list。
2) 跑 GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py，确认全 PASS。
3) 跑 python tools/verify_manifest_full.py，确认 6321 或新的总数全绿。
4) 读实机 logcat 与截图，核对 weeklyRows / nre / frame 是否与实机复验员一致；截图用 Read 看图复核。
5) 检查没回退：daily 块、career/listTodo 的接线是否被改动；清单是否有删除条目或 fileHash 变化（manifest_diff 输出）。

返回 approved、issues（severity/what/evidence）、checked。`,
);
report({ stage: "独立复核", approved: review.approved, issues: review.issues.length });

if (!live.ok || !review.approved) {
  phase("按复验问题再修一轮");
  const repairer = agent("返修员", {
    system:
      "你按复验提出的问题返修，改最小集，不重写。先复现问题再改；每条改动要有命令证据。做不到就说明，不要假装修好。",
  });
  const repair = await repairer.ask<Repair>(
    `仓库 ${ROOT}。实机复验结果：${JSON.stringify(live)}。独立复核问题：${JSON.stringify(review.issues)}。
weekly 修复内容：${JSON.stringify(weeklyFix)}；黑框修复内容：${JSON.stringify(frameFix)}。
只修实机或复核指出的问题，不要扩大范围；改完自己跑 py_compile、GF_AUDIT_SKIP_CLAIM=1 career_audit、verify_manifest_full。返回 ok、changed、evidence、problems。`,
  );

  phase("请没参与改动的人再验一遍");
  const verifier2 = agent("实机复验员2", {
    system:
      "你只做实机验证，不改代码不改资源。截图必须 Read 看图；logcat 用 grep -c -F；测不到就写清楚。",
  });
  live = await verifier2.ask<LiveVerify>(
    `仓库 ${ROOT}，adb="${ADB}" -s emulator-5554。返修内容：${JSON.stringify(repair)}。
重启服务端（stop_server.bat -> start_server.bat，确认监听 pid 变了），冷启动客户端，进任务 -> 每周事务数任务行，进生涯 -> 衣柜看黑框，logcat 计数 NullReferenceException / KeyNotFoundException，截图存 ${SHOTS}/。返回 ok、weeklyRows、nre、keynotfound、frame、screenshots、logcat、evidence、problems。`,
  );
  const reviewer2 = agent("独立复核员2", {
    system: "你做最终独立复核，不参与改动，不编辑任何文件。只凭文件、日志、截图和只读命令判断；批准要拿证据换。",
  });
  review = await reviewer2.ask<Review>(
    `仓库 ${ROOT}。最终复核：weekly 块形状、career_audit 全 PASS、verify_manifest_full 全绿、实机周常列表非空且无 NRE、衣柜黑框结果。
实机结果：${JSON.stringify(live)}。改动摘要：${JSON.stringify(weeklyFix)} / ${JSON.stringify(frameFix)} / ${JSON.stringify(repair)}。
返回 approved、issues、checked。`,
  );
  report({ stage: "返修", ok: repair.ok, approved: review.approved });
}

phase("写报告并清理截图");
const reporter = agent("报告员", {
  system:
    "你写中文修复报告。事实必须来自给定 JSON 和文件，不许编造；没验证的写进未覆盖。报告要能让下一个人照着复现。",
});
const reportOut = await reporter.ask<ReportOut>(
  `写第 15 轮修复报告。

事实来源（全部要写进去）：
- 周常：${JSON.stringify(weeklyFix)}
- 黑框测量：${JSON.stringify(measurement)}
- 黑框修复：${JSON.stringify(frameFix)}
- 实机：${JSON.stringify(live)}
- 复核：${JSON.stringify(review)}
- 门槛：py_compile exit=${compileGate.exitCode}/${compileGate2.exitCode}，career_audit exit=${auditGate.exitCode}/${auditGate2.exitCode}，verify_manifest_full exit=${manifestGate.exitCode}

写两个文件（内容相同）：
1) ${ROOT}/docs/WORKFLOW_FIX_REPORT_15.md
2) D:/claude/gf/docs/WORKFLOW_FIX_REPORT_15.md

报告章节：1 结论；2 周常面板根因与改动（含 Index/Quest weekly 键清单与客户端 InitData 地址）；3 黑框测量方法与结果（含 bbox/fill/阈值）；4 黑框修复（成因、改动文件、清单 resVison）；5 实机复验（任务行数、logcat 计数、截图文件名）；6 独立复核（approved 与 issues）；7 确定性判定 vs 仅凭判断；8 未覆盖项；9 文件变更清单。截图目录 ${SHOTS} 会在报告写完后删除，报告里保留文件名清单。

返回 reportPath、summaryMd（3000 字以内的摘要 markdown，含结论、每项证据一句话、未覆盖）、problems。`,
);

const cleanup = await world.run("cmd", ["/c", "rmdir", "/s", "/q", "D:\\claude\\gf\\docs\\shots_r23"]);
const cleanupCheck = await world.run("cmd", ["/c", "dir", "/b", "D:\\claude\\gf\\docs\\shots_r23"]);
const cleaned = cleanupCheck.exitCode !== 0;

const gateOk = compileGate.exitCode === 0 && compileGate2.exitCode === 0 && auditGate.exitCode === 0 && auditGate2.exitCode === 0 && manifestGate.exitCode === 0;

await artifact.markdown(
  "report",
  reportOut.summaryMd ||
    "# 第 15 轮修复\n\n摘要缺失，完整报告见 " + reportOut.reportPath + "。",
  {
    title: "第 15 轮修复报告：周常面板与指挥官黑框",
    description: "Index/Quest weekly 形状修复、黑框测量与修复、实机复验与独立复核。",
    primary: true,
  },
);

const allOk = weeklyFix.ok && gateOk && live.ok && review.approved && cleaned;
return {
  conclusion: allOk
    ? "周常 weekly 块已改成客户端 WeeklyQuestOverallInfo 的形状并在实机看到任务行、NRE 归零；黑框按测量结果落修并在衣柜复验消失；静态门槛与清单门槛全绿，独立复核批准。"
    : "本轮完成了 weekly 形状修复与黑框测量/落修，但仍有未通过项（见 findings 与 notCovered）；静态门槛、实机结果与独立复核结论均在 findings 中如实列出。",
  findings: [
    {
      where: "server/handlers.py",
      what: "Index/Quest 的 weekly 块从 daily 形状改为 WeeklyQuestOverallInfo 形状（weekly_quest_list / weekly_quest_pool / locked_quest_list / weekly_accumulation / end_time 字符串）。",
      evidence: weeklyFix.selfCheck + "；实际键：" + weeklyFix.weeklyKeys.join(",") + "；只读审计 exit=" + auditGate.exitCode + "/" + auditGate2.exitCode,
      status: weeklyFix.ok && auditGate2.exitCode === 0 ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "charactercommander.ab / ResConfigLocal",
      what: "黑框成因：" + frameFix.cause + "；落修：" + frameFix.fix,
      evidence: frameFix.evidence,
      status: frameFix.ok && live.frame === "gone" ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "实机 logcat 与截图",
      what: "每周事务列表行数 " + live.weeklyRows + "，NullReferenceException " + live.nre + "，KeyNotFoundException " + live.keynotfound + "，衣柜黑框 " + live.frame + "。",
      evidence: live.evidence + "；截图：" + live.screenshots.join(", "),
      status: live.ok ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "独立复核",
      what: review.approved ? "独立复核批准本轮改动。" : "独立复核未批准，仍有 " + review.issues.length + " 个问题。",
      evidence: review.issues.map((i) => "[" + i.severity + "] " + i.what + " — " + i.evidence).join(" | ") || "无问题",
      status: "verified",
      severity: review.approved ? "low" : "high",
    },
    {
      where: "D:/claude/gf/docs/shots_r23",
      what: cleaned ? "截图目录已清理。" : "截图目录清理未完成。",
      evidence: "rmdir exit=" + cleanup.exitCode + "；dir exit=" + cleanupCheck.exitCode,
      status: cleaned ? "verified" : "unconfirmed",
      severity: "low",
    },
  ],
  verified: [
    "py_compile exit=" + compileGate.exitCode + "/" + compileGate2.exitCode,
    "GF_AUDIT_SKIP_CLAIM=1 career_audit exit=" + auditGate.exitCode + "/" + auditGate2.exitCode,
    "verify_manifest_full exit=" + manifestGate.exitCode,
    "实机截图：" + live.screenshots.join(", "),
    "logcat：" + live.logcat,
    "报告：" + reportOut.reportPath,
  ],
  notCovered: [
    "每日/每周任务的 progress 值仍只有 0（服务端没有每日/每周计数器源），活跃度可能仍显示 0。",
    "每日协议右侧 01-06 面板未单独回归验证。",
    "黑框若在其它界面（主界面/生涯页）也存在，本轮只按衣柜截图判定，未逐页扫。",
    frameFix.residual,
    ...weeklyFix.problems,
    ...frameFix.problems,
    ...live.problems,
    ...reportOut.problems,
  ].filter((t) => t && t.length > 0),
};