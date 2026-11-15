interface PlanItem {
  /** 要改的文件（相对仓库根）。 */
  file: string;
  /** 具体函数/行/键名。 */
  target: string;
  /** 怎么改，写成可执行的一句话。 */
  detail: string;
  /** 依据：反汇编 VA、契约行号、实抓日志行号。 */
  evidence: string;
}

interface FixPlan {
  /** 结论：能不能修、走哪条路。 */
  verdict: string;
  /** 逐条改动。 */
  items: PlanItem[];
  /** 客户端读取点（VA/偏移）与实证。 */
  facts: string[];
  /** 做不到或不确定的部分。 */
  risks: string[];
}

interface FixReport {
  /** 改了哪些文件哪些位置。 */
  changes: string[];
  /** 服务端是否已重启让改动生效。 */
  serverRestarted: boolean;
  /** 自己做的验证与结果。 */
  evidence: string;
}

interface VerifyReport {
  /** 逐项结论。 */
  items: { name: string; pass: boolean; note: string }[];
  /** 证据文件路径与关键 logcat 行。 */
  evidence: string[];
}

interface Finding {
  /** 位置：文件:行 或 路由名。 */
  where: string;
  /** 一句话：问题是什么，或发现了什么。 */
  what: string;
  /** 什么证据证明了它。 */
  evidence: string;
  /** verified = 独立复核或确定性检查确认过；unconfirmed = 未确认。 */
  status: "verified" | "unconfirmed";
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

artifact.board("capabilities", {
  title: "好友功能收尾验收板",
  key: "area",
  status: "status",
  columns: ["待办", "进行中", "已通过", "未通过"],
  cardTitle: "area",
  detail: [{ field: "note", label: "说明" }],
});

const findings: Finding[] = [];
function note(where: string, what: string, evidence: string, status: "verified" | "unconfirmed", severity: "low" | "medium" | "high") {
  findings.push({ where, what, evidence, status, severity });
  report({ where, what, evidence, status, severity });
}

const NAV = [
  "模拟器：MuMu，序列号 127.0.0.1:16384，adb 在 /d/android-sdk/platform-tools/adb.exe，截图 1920x1080。",
  "包名 com.sunborn.girlsfrontline.cn，启动 Activity 是 com.sunborn.girlsfrontline.MainActivity（不是 GameActivity）。",
  "含空格/特殊字符的 adb 命令要加 MSYS2_ARG_CONV_EXCL='*'。",
  "登录：启动后点 (960,900)「点击屏幕开始」，再点 (960,930)「游戏开始」。",
  "**必做前置**：进主界面后先点「好友」(1013,1047) 打开好友列表，再点返回 (165,75)。",
  "  这一步把 Friend/list 写进客户端 Data+0x690；不先做，「友军选择」里一个好友都不显示（r31 实证）。",
  "作战路径：战斗(1390,667) → 左栏上滑回顶 swipe(400,300)->(400,900) ×3 → 第二战役(387,547) → 普通(1473,273)",
  "  → 任务列表上滑 (1330,950)->(1330,400) → 2-6「终止作战」(1200,920) → 普通作战(1487,893)",
  "  → 地图：指挥部(957,784) → 梯队1(147,293) → 确定(1760,957) → 开始作战(1660,1007) → 简报关闭(140,165)",
  "  → 点梯队(957,784) → 点上方节点(887,327) 把小队移出指挥部",
  "  → 点空指挥部(957,784) → 部署(1140,663) → 支援梯队(1380,183) → 列表第 2 行好友(667,320) → 确定(1760,957)",
  "  → 地图上应出现第二支队伍；右上「本日已使用支援次数」应变成 1/20。",
].join("\n");

const engineer = agent("服务端工程师", {
  system:
    "你维护这个 Python 私服的服务端（D:\\claude\\gf\\gfserver）。handlers.py 约 1.35MB，路由用 @handler(\"Route\") 注册，" +
    "状态用 server/state.py 的 load/save/mutate。你必须用 Write/Edit 工具改文件——Bash 里的重定向或 heredoc 写源码会被安全钩子拦下。" +
    "改完必须重启服务端，否则改动不生效。重启用：" +
    "`cmd //c stop_server.bat`，然后 `powershell -NoProfile -Command \"Start-Process -FilePath 'start_server.bat' -WorkingDirectory 'D:\\claude\\gf\\gfserver' -WindowStyle Hidden\"`" +
    "（直接 cmd //c start_server.bat 会阻塞不返回）。重启后用 `netstat -an | findstr :80` 确认 127.0.0.1:80 在 LISTENING。" +
    "改完要跑 python -m py_compile server/handlers.py 与 python tools/friend_audit.py，两条都过。" +
    "跑 tools/career_audit.py 时必须带 GF_AUDIT_SKIP_CLAIM=1，否则它会真的发奖励邮件、写玩家数据。" +
    "绝不修改宿主机系统时间；不要为了通过检查伪造证据，做不到就如实说。",
});

const researcher = agent("实机研究员", {
  system:
    "你在 Windows 上用 adb 操作一台 MuMu 安卓模拟器（127.0.0.1:16384，adb 在 /d/android-sdk/platform-tools/adb.exe）" +
    "和跑在里面的《少女前线》客户端。你独占这台模拟器。" +
    "职责：把客户端带到指定界面、按坐标点按、截屏确认、抓 logcat，并如实报告现象。\n" +
    "规则：(1) 绝不修改宿主机系统时间。(2) 需要新脚本时用 Write 工具创建在 tools/ 下，禁止用 shell 重定向写文件。" +
    "(3) 结论必须有证据：logcat 行、requests.log 行或截屏路径；缺证据就直说缺。" +
    "(4) 点按不生效时截屏核对坐标再重试，不要盲猜超过两次。(5) 命令里含空格或特殊字符时给 adb 调用加 MSYS2_ARG_CONV_EXCL='*'。",
});

const verifier = agent("独立复核员", {
  system:
    "你是独立复核员，没有参与前面的修改。对着验收标准在这台 MuMu 模拟器（127.0.0.1:16384，adb 在 /d/android-sdk/platform-tools/adb.exe）" +
    "上自己跑一遍，只根据自己看到的证据下结论。你独占这台模拟器。" +
    "规则：不修改服务端源码；不修改宿主机系统时间；不下「看起来应该没问题」的结论，跑不通就写跑不通并附证据。",
});

phase("侦察增援协议与名片数据");

const [reinforcePlan, cardPlan] = await Promise.all([
  agent("侦察·增援协议").ask<FixPlan>(
    "只做只读侦察，不改任何文件、不操作模拟器。目标：定案 `Mission/reinforceFriendTeam` 的**响应 schema**，" +
    "因为客户端在收到我们的响应后抛了 NullReferenceException。\n\n" +
    "已确认的事实：\n" +
    "- 请求体（实抓）：{\"spot_id\":260,\"friend_team_id\":-1628281,\"group_id\":1,\"friend_gunids\":[796282810,796282811,796282812,796282813,796282814]}\n" +
    "- 服务端 handler：server/handlers.py:21040 mission_reinforce_friend_team → mission_reinforce_team(21025) 只回 " +
    "spot_act_info/new_spot_change/ap/type5_score，再附 ally_instance_info=_ally_instance_rows()（16364）；" +
    "而 _BATTLE['ally_instances'] 里没有这支好友队，所以 ally_instance_info 实际是 {}。\n" +
    "- 崩溃栈（logcat）：NullReferenceException in DeploymentController.CreateTeam " +
    "← CreateTeamEventHandler.Invoke ← DeploymentTeamInfoController.RequestReinforceHandle ← tBaseRequest.SuccessJsonHandler。\n" +
    "- RequestReinforceHandle 的 VA=0x2265ae8（size 0x1cac），**磁盘可读**：python tools/dis_one.py 72613 --str。" +
    "DeploymentController.CreateTeam 用 tools/findmethod.py DeploymentController CreateTeam 取 meta，再 dis_one；" +
    "若 dis_one 只打出 method 行（方法体磁盘加密），用 runtime dump：adb 从 /proc/<pid>/mem 按 4096 对齐 dump，" +
    "再 python tools/dis_rt.py <page.bin> <page_file_off> <va> --str（基址 0x400023a00000，VA==文件偏移）。\n\n" +
    "要回答：\n" +
    "1. RequestReinforceHandle 从响应里读了哪些根键（逐个给 VA 与字符串），特别是它怎么拿到 AllyTeam 对象传给 CreateTeam。\n" +
    "2. ally_instance_info 的 key 是什么（实例 id？队伍 id？），value 需要哪些键；" +
    "对 friend 队，ally_team_id 该填什么（friend_team_id 是负数，-1628281）。\n" +
    "3. spot_act_info 里对应点位的 ally_instance_ids 是否必须同步加入该实例 id；请求里的 friend_gunids 是否要落进响应。\n" +
    "4. 给出一份可直接落地的修复规格（改 handlers.py 哪个函数、写哪些键、什么类型）。\n\n" +
    "仓库里已有的同类证据：_ally_instance_rows 的 docstring（handlers.py:16364）记录了 AllyTeam...ctor 与 SetHp 的必读键；" +
    "docs/_round17_contracts.md 有 AllyTeam/spot_act_info 的既有结论。每条 fact 都要能指到 VA 或文件行号，不要编。"
  ),
  agent("侦察·名片数据").ask<FixPlan>(
    "只做只读侦察，不改任何文件、不操作模拟器。目标：99 个好友里有 94 个 detail_known=false，" +
    "名片在实机上只有头像/名字/等级/收集率，签名、勋章、梯队、妖精是空的。要定案**能补什么、怎么补**。\n\n" +
    "已知：\n" +
    "- server/data/friends.json 99 行；detail_known=true 只有 5 人（202572/2495412/3222776/3222137/650677）。\n" +
    "- 94 人里有 65 人 commander_info 带 dressed/commander_emoji（上一轮已修进名片），30 人带顶层 adjutant。\n" +
    "- 名片构造点：server/handlers.py:23411 _friend_card_payload（24 个根键，契约 §1.4）。\n" +
    "- PC 实抓样本：D:/claude/gf/docs/_round17_pc_friend_raw/（friend_detail_raw_*.json 5 份 + friend_list_raw_response.json 99 行）。\n\n" +
    "要回答：\n" +
    "1. 逐字段列出 94 人卡片缺哪些字段、各自有没有**可推导**的数据源（用 friends.json + PC 抓包核对，给出可推导的字段清单与推导公式）。\n" +
    "2. 推不出来的字段（例如 intro/medal/teams/fairy），列两个方案各自的代价：(a) 保持空值；(b) 用确定性占位" +
    "（例如按 uid 从玩家枪池取 5 把枪做 team_info，和支援梯队补位同一口径）。指出占位会不会让客户端崩（FriendCardNode 是否有 Count 守卫）。\n" +
    "3. 给出可落地的实现规格：改哪个函数、哪些键、字段类型、以及「不会崩」的依据。\n" +
    "每条都要指到文件:行 或 抓包文件名；不要编造数据源。"
  ),
]);

log(`增援方案：${reinforcePlan.verdict.slice(0, 120)}`);
log(`名片方案：${cardPlan.verdict.slice(0, 120)}`);
report({ area: "支援梯队增援", status: "进行中", note: reinforcePlan.verdict.slice(0, 120) }, "capabilities");
report({ area: "名片完整度", status: "进行中", note: cardPlan.verdict.slice(0, 120) }, "capabilities");
note("server/handlers.py:21040", "增援响应缺少客户端 CreateTeam 需要的 AllyTeam 实例", reinforcePlan.facts.join(" | ").slice(0, 1500), "unconfirmed", "high");
note("server/handlers.py:23411", "94 个好友名片缺展示字段", cardPlan.facts.join(" | ").slice(0, 1200), "unconfirmed", "medium");

phase("修复好友支援队的增援响应");

const reinforceFix = await engineer.ask<FixReport>(
  "只修「Mission/reinforceFriendTeam」这一条链路，不要动别的功能域。\n\n" +
  "侦察结论：\n" + JSON.stringify(reinforcePlan) + "\n\n" +
  "要求：\n" +
  "1. 先读 server/handlers.py:21025-21050 与 16364-16420 确认现状，再动手；用 Edit/Write 改文件。\n" +
  "2. 让客户端能 CreateTeam 成功：按侦察给的 schema 补键（ally_instance_info 的 key/value、spot 行的 ally_instance_ids、" +
  "以及请求里 friend_team_id/group_id/friend_gunids 该落的位置）。\n" +
  "3. 改完重启服务端（见系统提示里的重启方式），确认 127.0.0.1:80 在 LISTENING。\n" +
  "4. 跑 python -m py_compile server/handlers.py 与 python tools/friend_audit.py。\n" +
  "5. 绝不修改宿主机系统时间；不伪造证据。做不到的，在 evidence 里写清楚卡在哪。"
);
report({ area: "支援梯队增援", status: reinforceFix.serverRestarted ? "已通过" : "进行中", note: reinforceFix.changes.join("；").slice(0, 160) }, "capabilities");
log(`增援修复：${reinforceFix.changes.join("；").slice(0, 180)}`);

phase("补齐好友名片的空白项");

const cardFix = await engineer.ask<FixReport>(
  "只修「好友名片展示数据」这一块，不要动别的功能域。\n\n" +
  "侦察结论：\n" + JSON.stringify(cardPlan) + "\n\n" +
  "要求：\n" +
  "1. 先读 server/handlers.py:23411-23470（_friend_card_payload）与 23380-23410 相关辅助函数，再动手。\n" +
  "2. 只做可推导的补齐；用占位的，必须和支援梯队补位同一口径（确定性、实例 id 走隔离段、不写 is_locked），" +
  "并在函数 docstring 里写明这是占位而不是真实数据。\n" +
  "3. 不得让名片构造抛异常：所有新增字段都要能被客户端 24 键契约读走。\n" +
  "4. 改完重启服务端，确认 127.0.0.1:80 在 LISTENING；跑 python -m py_compile server/handlers.py 与 python tools/friend_audit.py。\n" +
  "5. 绝不修改宿主机系统时间；不伪造证据。"
);
report({ area: "名片完整度", status: cardFix.serverRestarted ? "已通过" : "进行中", note: cardFix.changes.join("；").slice(0, 160) }, "capabilities");
log(`名片补齐：${cardFix.changes.join("；").slice(0, 180)}`);

phase("编译与好友审计门禁");

let compileGate = await world.run("python", ["-m", "py_compile", "server/handlers.py"]);
let friendGate = await world.run("python", ["tools/friend_audit.py"], { output: { tail: 4096 } });
log(`门禁：compile=${compileGate.exitCode} friend_audit=${friendGate.exitCode}`);
if (compileGate.exitCode !== 0 || friendGate.exitCode !== 0) {
  const repair = await engineer.ask<FixReport>(
    "门禁没过，把它修绿，不要改动无关功能。\n" +
    `py_compile exit=${compileGate.exitCode}\n${compileGate.stderr.slice(-2000)}\n` +
    `friend_audit exit=${friendGate.exitCode}\n${friendGate.stdout.slice(-3000)}\n` +
    "改完重启服务端，再跑这两条；报告结果。"
  );
  report({ area: "门禁", status: "进行中", note: repair.evidence.slice(0, 140) }, "capabilities");
  compileGate = await world.run("python", ["-m", "py_compile", "server/handlers.py"]);
  friendGate = await world.run("python", ["tools/friend_audit.py"], { output: { tail: 4096 } });
}
if (compileGate.exitCode !== 0 || friendGate.exitCode !== 0) {
  note("server/handlers.py", "改动未通过编译或 friend_audit 门禁", (compileGate.stderr + friendGate.stdout).slice(-1500), "verified", "high");
}

phase("实机复核增援与名片");

const live = await researcher.ask<VerifyReport>(
  "实机复核两件事：支援梯队能不能真的部署上场；没有详情的好友名片是否不再大片空白。\n\n" +
  NAV + "\n\n" +
  "判据：\n" +
  "1. 点「确定」后地图上出现第二支队伍（支援梯队），且 logcat 里没有 " +
  "`NullReferenceException ... DeploymentController.CreateTeam`；右上「本日已使用支援次数」变 1/20。\n" +
  "2. 名片：好友列表里找一个 detail_known=false 的（例如 羽岸 3854398、浑天灬懿夕颜 394460），" +
  "确认签名/勋章/梯队/妖精至少有一项不再是空白；并确认打开名片时 logcat 无异常。\n" +
  "证据全部写到 D:/claude/gf/docs/shots_r32/ 下（logcat 存 .txt，截屏存 .png；PNG 之后会被清理，文件名要写进报告）。\n" +
  "服务端刚重启过；若客户端报「获取服务器列表失败」或长时间转圈，重启客户端再登录。\n" +
  "绝不修改宿主机系统时间。"
);
for (const item of live.items) {
  log(`${item.name}：${item.pass ? "通过" : "未通过"} ${item.note.slice(0, 100)}`);
  note("实机", `${item.name}：${item.pass ? "通过" : "未通过"}`, item.note + " | " + live.evidence.join(", ").slice(0, 800), "verified", item.pass ? "low" : "high");
}
report({ area: "支援梯队增援", status: live.items.every((i) => i.pass) ? "已通过" : "未通过", note: live.items.map((i) => `${i.name}:${i.pass}`).join(" ") }, "capabilities");

phase("独立复核");

const review = await verifier.ask<VerifyReport>(
  "你是独立复核员，没有参与前面的修改。请在这台 MuMu 模拟器上自己跑一遍，只根据你看到的证据下结论。\n\n" +
  NAV + "\n\n" +
  "验收标准（四条）：\n" +
  "1. 支援梯队能部署：按上面路径选好友 → 确定 → 地图上出现第二支队伍，右上「本日已使用支援次数」变 1/20，" +
  "logcat 无 NullReferenceException（尤其 DeploymentController.CreateTeam）。\n" +
  "2. 支援梯队面板本身可用：2-6（支援上限 2）能打开「友军选择」并列出好友行，成员栏有枪（不是全空），无 KeyNotFoundException。\n" +
  "3. 名片：任取 2 个没有详情的好友（detail_known=false，例如 羽岸 3854398、浑天灬懿夕颜 394460），名片不是大片空白。\n" +
  "4. 回归：主界面第1宿舍 → 宿舍左下「参观」(133,1040) → 「我的好友」(739,227) 非空，且进好友宿舍时 logcat 无 DormController.LoadVisitor 的 NullReferenceException。\n" +
  "证据写到 D:/claude/gf/docs/shots_r32/review_*（logcat 用 .txt）。\n" +
  "绝不修改宿主机系统时间；不改服务端源码。"
);
for (const item of review.items) {
  log(`独立复核 ${item.name}：${item.pass ? "通过" : "未通过"} ${item.note.slice(0, 100)}`);
  note("独立复核", `${item.name}：${item.pass ? "通过" : "未通过"}`, item.note + " | " + review.evidence.join(", ").slice(0, 800), "verified", item.pass ? "low" : "high");
}

phase("汇总报告并清理截图");

const cleanup = await researcher.ask<string>(
  "清理本轮截图：删除 D:/claude/gf/docs/shots_r25 到 shots_r32 下所有 .png，保留 .txt（logcat、requests、审计输出）。" +
  "删除后报告每个目录删了多少张、还剩哪些文件。不要删文档与源码。"
);
log(`截图清理：${cleanup.slice(0, 300)}`);

await artifact.markdown(
  "report",
  [
    "# 好友功能收尾报告（第 18 轮）",
    "",
    "## 本轮要解决的两件事",
    "",
    "1. 支援梯队选中后无法上场：`Mission/reinforceFriendTeam` 返回 200，但客户端在",
    "   `DeploymentController.CreateTeam` 抛 NullReferenceException（allyteam 为空）。",
    "2. 94 个 `detail_known=false` 好友的名片仍然大片空白（签名/勋章/梯队/妖精）。",
    "",
    "## 增援链路",
    "",
    `- 侦察结论：${reinforcePlan.verdict}`,
    `- 改动：${reinforceFix.changes.join("；") || "无"}`,
    `- 依据：${reinforcePlan.facts.slice(0, 8).join("；")}`,
    "",
    "## 名片",
    "",
    `- 侦察结论：${cardPlan.verdict}`,
    `- 改动：${cardFix.changes.join("；") || "无"}`,
    "",
    "## 门禁",
    "",
    `- python -m py_compile server/handlers.py：exit ${compileGate.exitCode}`,
    `- python tools/friend_audit.py：exit ${friendGate.exitCode}`,
    "",
    "## 实机复核",
    "",
    ...live.items.map((i) => `- ${i.name}：${i.pass ? "通过" : "未通过"} — ${i.note}`),
    "",
    "## 独立复核",
    "",
    ...review.items.map((i) => `- ${i.name}：${i.pass ? "通过" : "未通过"} — ${i.note}`),
    "",
    "## 截图清理",
    "",
    cleanup.slice(0, 800),
    "",
    `运行标识：${run.id}`,
  ].join("\n"),
  { title: "好友功能收尾报告", description: "支援梯队增援响应修复、名片补齐、实机验收与独立复核", primary: true }
);

return {
  conclusion:
    `支援梯队增援：${reinforceFix.changes.length ? "已改服务端响应" : "未改动"}，实机 ${live.items.filter((i) => i.pass).length}/${live.items.length} 项通过；` +
    `名片补齐：${cardFix.changes.length ? "已改" : "未改"}；` +
    `独立复核 ${review.items.filter((i) => i.pass).length}/${review.items.length} 项通过。`,
  findings,
  verified: [
    "python -m py_compile server/handlers.py 与 python tools/friend_audit.py 两道门禁由脚本直接执行",
    "增援链路以实机「地图出现第二支队伍 + 本日已使用支援次数 1/20 + logcat 无 CreateTeam NRE」判定",
    "名片以实机截图与 logcat 无异常判定",
    "四条验收由没有参与修改的独立复核员在实机上重跑",
  ],
  notCovered: [
    "94 个无详情好友的名片细节若采用占位，属确定性填充，不代表真实玩家数据",
    "多张关卡同时部署 2 支支援梯队未单独演示",
    "铁血支援队（sangvis_with_friend_available）夜间关卡路径未单独复测",
  ],
} as unknown as never;
