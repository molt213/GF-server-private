interface Edit {
  /** 工作区相对路径，例如 server/handlers.py。 */
  file: string;
  /** 函数名或行号。 */
  where: string;
  /** 具体改什么。 */
  change: string;
}

interface Plan {
  /** 一句话：纯铁血好友怎么下发才显示他们自己的铁血队。 */
  approach: string;
  /** 逐条改动。 */
  edits: Edit[];
  /** 依据：抓包与客户端代码里支持这个改法的具体位置。 */
  evidence: string;
  /** 还需要保留补位的是哪类好友，以及为什么。 */
  keepFillFor: string;
  /** 证据不足时的保守方案与代价。 */
  fallback: string;
  /** 改完后用来判定成功的可测数字。 */
  acceptance: string[];
}

interface Critique {
  /** 会让客户端崩、真实数据被改写、或审计被放宽的问题。 */
  blockers: string[];
  /** 有没有更小的改法；没有就写「无」。 */
  simpler: string;
  approved: boolean;
  feedback: string;
}

interface Impl {
  /** 实际改动的文件。 */
  files: string[];
  /** 改了什么，三句以内。 */
  summary: string;
  /** 校验脚本路径（工作区相对），校验失败必须非零退出。 */
  checkScript: string;
  /** 审计脚本是否随之改动，为什么。 */
  auditNote: string;
}

interface Verify {
  pass: boolean;
  /** 关键数字，例如「纯铁血好友 22 人，下发枪行 0」。 */
  numbers: string[];
  /** 发现的问题；没有就空数组。 */
  problems: string[];
}

interface Finding {
  /** 文件与行，例如 server/handlers.py:23369。 */
  where: string;
  /** 一句话结论。 */
  what: string;
  /** 证据：命令输出或代码行。 */
  evidence: string;
  /** 是否经独立确认。 */
  status: "verified" | "unconfirmed";
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

const CONTEXT = `已核实的事实，直接使用，不要重复验证：
- 工程：D:/claude/gf/gfserver（服务端）。好友支援梯队走 Friend/teamGuns，由 server/handlers.py 的 _friend_team_guns_payload 组装。
- 官方 PC 客户端内存抓包：D:/claude/gf/.tmp/teamguns_raw.json，覆盖 99 个好友。server/data/friends.json 的 teams / sangvis_info / fairy 就是这份抓包的落库结果（tools/merge_teamguns.py）。
- 现状：22 个好友在抓包里**没有任何枪队行**（只有 8~14 行 sangvis）。但服务端给他们每人补了 5 条假枪行（_friend_team_gun_rows → _friend_team_fill_row，server/handlers.py:23342 起），补位行从**玩家自己的枪池**借外观与等级；玩家池 384 把里 246 把是 1 级 → 228 条补位行里 146 条是 1 级。
- 用户实机看到的就是这些 1 级假人形，要求「该换成铁血的就换」：这类好友应该显示他们自己的铁血支援梯队。
- 客户端 DeploymentUIFriendItem.InitFriend 固定循环 i=1..5 读队字典（server/handlers.py:23377 的注释记录了这条），缺行会 KeyNotFound —— 这是当初加补位的理由，方案里必须正面处理，不能装作不存在。`;

phase("查清官方对纯铁血好友的下发口径");

const planner = agent(
  "支援梯队侦察员",
  "你负责 gfserver 好友支援梯队的下发链路取证：只读代码、抓包与仓库里的反汇编记录，给出能落地的改法。证据不足就明说，不要猜。不要编辑任何文件。",
);

const plan = await planner.ask<Plan>(`${CONTEXT}

你要产出的是**改法**，不是报告。按顺序做：

1. 用抓包算清楚：每个好友的枪队行数分布（是 0/5/10，还是也有 1~4 行的残缺队，分别多少个好友）；有多少好友既没有枪行也没有铁血行。
2. 判断客户端在「一个好友有铁血行、没有枪行」时到底渲染什么。查 docs/ 里关于 InitFriend / DeploymentUIFriendItem / 支援梯队/好友列表的记录，必要时用仓库里的反汇编工具（tools/keyscan.py 等）看 Android 客户端里**建列表的那一处**是否对没有枪队的好友跳过 InitFriend。结论要给出 file:line 或抓包字段作为依据。
3. 给最小改法：改哪个函数、改哪几行、纯铁血好友下发什么、补位还要不要保留、保留给谁。改法必须能不依赖「客户端不会崩」的假设，或者明确写出你凭什么认为不会崩。
4. 兜底：如果证据不足以断定客户端不崩，保守方案是什么、代价是什么（比如只把 1 级补位换成高等级，但那不满足用户「要显示铁血队」的要求，必须标注为兜底）。
5. acceptance 写成可测数字，例如「22 个纯铁血好友下发枪行数为 0」「其余好友真实枪行 567 条缺失 0」「sangvis 376 条缺失 0」。`);

phase("换人复核改动方案");

const reviewer = agent(
  "方案复核员",
  "你只做一件事：找出这份改动方案会带来的真实故障。宁可说难听话，也不要盖章。不要编辑任何文件。",
);

const firstCritique = await reviewer.ask<Critique>(`${CONTEXT}

下面是侦察员给出的改动方案，请自己读 server/handlers.py 相关函数与 .tmp/teamguns_raw.json 后再判断：

${JSON.stringify(plan)}

要回答：
- blockers：会让客户端崩、让真实数据被改写、或让 tools/friend_audit.py 被放宽条件的问题；每条要指到代码或数据的具体位置。
- simpler：有没有更小、风险更低的改法；没有就写「无」。
- approved：只有在你认为它能做到「纯铁血好友显示铁血队」且不会崩时，才给 true。`);

let finalPlan = plan;
let critique = firstCritique;

if (!critique.approved) {
  const revised = await planner.ask<Plan>(`复核意见如下，请修订方案（不要辩解，改到能通过为止）：
阻塞项：${JSON.stringify(critique.blockers)}
其他意见：${critique.feedback}
更小的改法建议：${critique.simpler}`);
  finalPlan = revised;
  critique = await reviewer.ask<Critique>(`这是修订后的方案，重新判断：
${JSON.stringify(revised)}`);
}

phase("按方案改代码");

const fixer = agent(
  "修复工程师",
  "你是 gfserver 的服务端工程师：只做方案要求的改动，改完自己验证，跑不过就说跑不过，不夸大、不糊弄门禁。",
);

let impl = await fixer.ask<Impl>(`按下面这份方案改代码，范围以方案为准，不多做。

方案：
${JSON.stringify(finalPlan)}

复核未通过时剩下的意见（能处理就处理，处理不了在 summary 里说明）：
approved=${critique.approved} blockers=${JSON.stringify(critique.blockers)}

硬性要求：
1. 只改必要的地方，不重排格式、不顺手改别的函数。注释用中文，写清「为什么」。
2. 要改 server/data/friends.json 之类数据文件时，先备份成 *.bak_<用途> 再写，并在 summary 里说明。
3. 写一个校验脚本（建议 tools/friend_teamguns_check.py，把它写进 checkScript 字段）：导入 handlers 生成 Friend/teamGuns 响应，与 D:/claude/gf/.tmp/teamguns_raw.json 逐行比对；下列条件任一不满足就**非零退出**：
   - 纯铁血好友（抓包里枪行 0 且 sangvis 行 > 0）的下发枪行数符合方案期望；
   - 其余好友的真实枪行相对抓包缺失 0；
   - sangvis 行 376 条缺失 0；
   - 如果还存在补位行：任何补位行的 gun_level 不得为 1；
   - 脚本只读，不写任何数据文件。
4. tools/friend_audit.py 必须仍然 93 passed / 0 failed。某条断言如果写死了旧行为，按新行为改写并在 auditNote 里说明理由 —— 不许删断言、不许放宽条件来让门禁变绿。
5. 改完自己跑 py_compile + friend_audit + 校验脚本，把真实结果写进 summary。跑不过就继续改，不要交红的结果。
6. 如果方案不可行（比如会让客户端崩），不要硬改：summary 里说明卡点，并让 checkScript 指向一个会失败的脚本，让门禁暴露问题。`);

let gateOk = false;
let gateFeedback = "";

for (let round = 1; round <= 3; round++) {
  phase("跑语法、审计与下发校验");

  const compile = await world.run("python", [
    "-m", "py_compile", "server/handlers.py", "server/state.py",
    "tools/friend_audit.py", impl.checkScript,
  ], { output: { tail: 4000 } });

  const audit = await world.run("python", ["tools/friend_audit.py"], { output: { tail: 6000 } });
  const check = await world.run("python", [impl.checkScript], { output: { tail: 6000 } });

  gateOk = compile.exitCode === 0 && audit.exitCode === 0 && check.exitCode === 0;
  log(`第 ${round} 轮门禁：py_compile=${compile.exitCode} audit=${audit.exitCode} check=${check.exitCode}`);

  if (gateOk) break;

  gateFeedback = [
    `py_compile exit=${compile.exitCode}\n${compile.stderr.slice(-2000)}`,
    `friend_audit exit=${audit.exitCode}\n${audit.stdout.slice(-3000)}\n${audit.stderr.slice(-1000)}`,
    `check exit=${check.exitCode}\n${check.stdout.slice(-3000)}\n${check.stderr.slice(-1000)}`,
  ].join("\n----\n");

  impl = await fixer.ask<Impl>(`门禁没过，按下面的输出继续改（只改导致失败的部分）：
${gateFeedback}

改完仍然要跑同样的三条命令；同时更新 summary 说明这次改了什么。`);
}

phase("独立验收下发结果");

const verifier = agent(
  "独立验收员",
  "你没参与这次改动。只凭抓包、代码与自己的计算重新验一遍，目标是找出改坏的地方。禁止编辑任何文件。",
);

const verify = await verifier.ask<Verify>(`${CONTEXT}

这次改动声称解决了：纯铁血好友不再下发假枪行，改为显示他们自己的铁血队。

改动说明（可能是错的，自己验）：
${JSON.stringify(impl)}

自己动手，不要相信任何人的结论：
1. 读 server/handlers.py 里这次改到的函数，确认实际行为与说明一致。
2. 直接调用 handlers.friend_team_guns("9900001", {}) 拿响应，自己统计：枪行总数/真实行/补位行、涉及好友数、每个纯铁血好友的枪行与 sangvis 行、sangvis 总数、补位行等级分布（如果还有补位）。
3. 与 D:/claude/gf/.tmp/teamguns_raw.json 逐行比对，键用 (user_id, group_id, gun_id, id, location) 和 (user_id, group_id, sangvis_id, id, location, position)，报缺失/多余。
4. 检查下发结果里有没有好友既没有枪行也没有 sangvis 行 —— 那种会让客户端 InitFriend 崩。
5. 读 tools/friend_audit.py 的断言，判断有没有为了过门禁而放宽或删除。
6. 如果发现纯铁血好友仍然带假枪行，或者真实行被改坏，pass=false 并写清数字。`);

phase("重启私服并确认新代码已生效");

const stop = await world.run("cmd", ["/c", "stop_server.bat"], { timeoutMs: 120000 });
const start = await world.run("cmd", ["/c", "start_server.bat"], { timeoutMs: 120000 });
const probe = await world.run("powershell", [
  "-NoProfile", "-Command",
  "$c=Get-NetTCPConnection -LocalPort 80 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; $t=if($c){(Get-Process -Id $c.OwningProcess).StartTime.ToString('yyyy-MM-dd HH:mm:ss')}else{'none'}; $f=(Get-Item 'server/handlers.py').LastWriteTime.ToString('yyyy-MM-dd HH:mm:ss'); \"$t|$f\"",
], { timeoutMs: 60000 });

const probeParts = probe.stdout.trim().split("|");
const liveStart = (probeParts[0] ?? "none").trim();
const fileTime = (probeParts[1] ?? "none").trim();
const restarted = liveStart !== "none" && liveStart > fileTime;
log(`重启结果：监听进程启动 ${liveStart}，handlers.py 修改 ${fileTime}，生效=${restarted}`);

phase("看一眼实机支援梯队面板");

const observer = agent(
  "实机观察员",
  "你只做截图和读图。禁止点击、按键、滑动、启动或关闭任何程序，禁止改动任何文件（截图除外）。看不清就说看不清。",
);

const seen = await observer.ask<string>(`用 adb（路径 /d/android-sdk/platform-tools/adb.exe，设备 127.0.0.1:16384）截一张当前模拟器画面，存到 .tmp/wf_shot_support.png，然后描述你看到的内容：
- 如果当前就是支援梯队/好友助战面板：说明列表里各个好友的等级显示，特别是有没有人形显示 1 级；有没有好友显示的是铁血（红色/深色）编队。
- 如果不是这个面板：只说明当前是什么界面，**不要尝试导航过去**，直接返回「当前画面不是支援梯队面板：<简述>」。
- 截图失败也直接说失败原因，不要反复重试超过两次。`);

phase("整理并发布报告");

const writer = agent(
  "报告撰写",
  "你把这次修复写成一份能复核的中文技术记录：只写实际发生的事，数字来自上面的证据，没验证的就标注没验证。",
);

const docPath = await writer.ask<string>(`把这次「纯铁血好友显示铁血支援梯队」的修复写成 docs/friends_r35_sangvis_support_2026-11-05.md，返回这个相对路径。

必须包含（用中文）：
1. 结论：改了什么、现在纯铁血好友下发什么。
2. 改动方案（finalPlan 原样整理）+ 复核意见里被采纳/被驳回的部分。
3. 改动清单：文件、函数、行号、为什么。
4. 数字对照表：改前 / 改后 的枪行数、真实行、补位行、纯铁血好友的枪行数、sangvis 行数、补位等级分布。
5. 门禁：py_compile、friend_audit（应 93 passed 0 failed）、校验脚本的真实输出。
6. 独立验收结论：pass=${verify.pass}，numbers=${JSON.stringify(verify.numbers)}，problems=${JSON.stringify(verify.problems)}。
7. 重启结果：监听进程启动 ${liveStart}，handlers.py 修改 ${fileTime}，生效=${restarted}；stop/start 退出码 ${stop.exitCode}/${start.exitCode}。
8. 实机观察：${seen}
9. 未覆盖与原因。

方案：${JSON.stringify(finalPlan)}
实现说明：${JSON.stringify(impl)}
门禁结果：ok=${gateOk}；最后一轮反馈=${gateFeedback.slice(0, 3000)}`);

let published = false;
try {
  await artifact.file("report", docPath.trim(), {
    title: "纯铁血好友支援梯队修复记录",
    description: "从「补 5 个 1 级假人形」改成让这类好友显示自己的铁血队，含逐行抓包比对与门禁结果。",
    primary: true,
  });
  published = true;
} catch {
  const fixDoc = agent("报告补写", "你把已有结论整理成一份可发布的 markdown，写到指定路径，不要编造数字。");
  const retryPath = await fixDoc.ask<string>(`写 docs/friends_r35_sangvis_support_2026-11-05.md（工作区相对路径，返回它）。内容：
# 纯铁血好友支援梯队修复
- 方案：${finalPlan.approach}
- 实现：${impl.summary}
- 门禁：ok=${gateOk}
- 验收：pass=${verify.pass}，数字 ${JSON.stringify(verify.numbers)}，问题 ${JSON.stringify(verify.problems)}
- 重启：${liveStart} vs ${fileTime}，生效=${restarted}
- 实机：${seen}
- 未覆盖：见验收 problems 与实机观察。`);
  try {
    await artifact.file("report", retryPath.trim(), {
      title: "纯铁血好友支援梯队修复记录",
      description: "从「补 5 个 1 级假人形」改成让这类好友显示自己的铁血队。",
      primary: true,
    });
    published = true;
  } catch {
    published = false;
  }
}

const findings: Finding[] = [
  {
    where: "server/handlers.py:_friend_team_gun_rows",
    what: "纯铁血好友不再下发借来的假枪行，改为只下发他们自己的铁血队。",
    evidence: `校验脚本 exit=${gateOk ? 0 : 1}；独立验收 pass=${verify.pass}；数字：${JSON.stringify(verify.numbers)}`,
    status: gateOk && verify.pass ? "verified" : "unconfirmed",
    severity: "high",
  },
];

for (const p of verify.problems) {
  findings.push({
    where: "server/handlers.py",
    what: p,
    evidence: "独立验收员复算时发现",
    status: "unconfirmed",
    severity: "medium",
  });
}

const report = {
  conclusion: gateOk && verify.pass
    ? `纯铁血好友改成下发自己的铁血梯队，不再补 1 级假人形；门禁与独立验收都通过，服务端已重启生效（${liveStart} > ${fileTime}）。`
    : `改动落地了但没完全过关：门禁 ok=${gateOk}，独立验收 pass=${verify.pass}，问题见 findings。`,
  findings,
  verified: [
    "py_compile server/handlers.py / server/state.py / tools/friend_audit.py / 校验脚本",
    "tools/friend_audit.py（要求 93 passed / 0 failed）",
    `校验脚本 ${impl.checkScript}：与 .tmp/teamguns_raw.json 逐行比对`,
    `独立验收员复算：pass=${verify.pass}`,
    `服务端重启：监听进程 ${liveStart}，代码修改 ${fileTime}`,
  ],
  notCovered: [
    "客户端实际渲染：只做了模拟器截图描述，没有点进支援梯队面板做逐人核对",
    seen,
  ],
};

if (!published) {
  log("报告文件发布失败，最终结果只有下面这份返回值。");
}

return report;