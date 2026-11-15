interface GapItem {
  /** 功能域：名片 / 支援梯队 / 车间 / 好友列表。 */
  area: string;
  /** 具体问题。 */
  problem: string;
  /** 怎么修的；审计阶段留空。 */
  fix: string;
  /** 是否已修并验证。 */
  fixed: boolean;
  /** 证据：文件行号或键名。 */
  evidence: string;
}

interface FixReport {
  /** 改了哪些文件的哪些行。 */
  changes: string[];
  /** 服务端是否已重启让改动生效。 */
  serverRestarted: boolean;
  /** 自己做的验证与结果。 */
  evidence: string;
}

interface VerifyReport {
  /** 逐项结论。 */
  items: { name: string; pass: boolean; note: string }[];
  /** 证据文件路径。 */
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
  title: "好友功能验收板",
  key: "area",
  status: "status",
  columns: ["待修", "修复中", "已通过", "未通过"],
  cardTitle: "area",
  detail: [{ field: "note", label: "说明" }],
});

const findings: Finding[] = [];
function note(where: string, what: string, evidence: string, status: "verified" | "unconfirmed", severity: "low" | "medium" | "high") {
  findings.push({ where, what, evidence, status, severity });
  report({ where, what, evidence, status, severity });
}

const engineer = agent("服务端工程师", {
  system:
    "你维护这个 Python 私服的服务端（D:\\claude\\gf\\gfserver）。handlers.py 约 1.3MB，路由用 @handler(\"Route\") 注册，" +
    "状态用 server/state.py 的 load/save/mutate。你必须用 Write/Edit 工具改文件——Bash 里的重定向或 heredoc 写源码会被安全钩子拦下。" +
    "改完必须重启服务端（cmd //c stop_server.bat 再 cmd //c start_server.bat，都在仓库根），否则改动不生效。" +
    "改完要跑 python -m py_compile server/handlers.py 与 python tools/friend_audit.py。" +
    "跑 tools/career_audit.py 时必须带 GF_AUDIT_SKIP_CLAIM=1，否则它会真的发奖励邮件、写玩家数据。" +
    "绝不修改宿主机系统时间；不要为了通过检查伪造证据，做不到就如实说。",
});

const researcher = agent("客户端研究员", {
  system:
    "你在 Windows 上用 adb 操作一台 MuMu 安卓模拟器（序列号 127.0.0.1:16384，adb 在 /d/android-sdk/platform-tools/adb.exe）" +
    "和跑在里面的《少女前线》客户端（包名 com.sunborn.girlsfrontline.cn，Activity .GameActivity）。你独占这台模拟器。" +
    "你的职责是：把客户端带到指定界面、按坐标点按、截屏确认、抓 logcat，并如实报告现象。" +
    "规则：(1) 绝不修改宿主机系统时间。(2) 需要新脚本时用 Write 工具创建在 tools/ 下，禁止用 shell 重定向写文件。" +
    "(3) 结论必须有证据：logcat 行、requests.log 行或截屏路径；缺证据就直说缺。" +
    "(4) 点按不生效时截屏核对坐标再重试，不要盲猜超过两次。" +
    "(5) 命令里含空格或特殊字符时给 adb 调用加 MSYS2_ARG_CONV_EXCL='*'。",
});

const verifier = agent("独立复核员", {
  system:
    "你是独立复核员，没有参与前面的修复。你的任务是对着验收标准在实机上自己跑一遍，只根据自己看到的证据下结论。" +
    "你操作同一台 MuMu 模拟器（127.0.0.1:16384，adb 在 /d/android-sdk/platform-tools/adb.exe）。" +
    "规则：不修改服务端源码；不修改宿主机系统时间；不下「看起来应该没问题」的结论，跑不通就写跑不通并附证据。",
});

phase("盘点剩余缺口");

const areas = ["名片", "支援梯队", "车间", "好友列表"];
const gapGroups = await Promise.all(
  areas.map((area) =>
    agent(`审计·${area}`).ask<GapItem[]>(
      `只做只读审计，不要改任何文件、不要操作模拟器。审计「${area}」这一块，对照协议契约找缺口。\n` +
      "资料：D:/claude/gf/docs/_round17_contracts.md（协议契约）、D:/claude/gf/docs/_round17_pc_friend_raw/（PC 端实抓样本）、" +
      "server/handlers.py（好友段从 FRIENDS_FILE 附近约 22936 行起）、server/data/friends.json。\n" +
      "重点：\n" +
      "- 名片：Friend/usercard 返回的 24 个根键是否齐全；99 个好友里有多少个因为缺详细资料会导致名片大片空白（名单与缺哪些字段）。\n" +
      "- 支援梯队：Friend/teamGuns 的行是否都能匹配到好友；5016.support_available 的判断是否覆盖 mission_start 与 ally 两个入口。\n" +
      "- 车间：Vehicle/visit 与 Vehicle/visitInfo 的键是否够客户端渲染，有没有缺 commander/vehicle 形状。\n" +
      "- 好友列表：参观面板「我的好友」列表的数据来源在哪、点赞与电池的每日上限是否与「每个好友每日 1 次、每类每日 10 次」一致。\n" +
      "每条 GapItem 必须能落到具体文件行号或具体键名；fixed 一律填 false，fix 可以留空。不要编造行号。"
    )
  )
);
const gaps: GapItem[] = [];
for (const group of gapGroups) {
  for (const g of group) gaps.push(g);
}
log(`审计出 ${gaps.length} 条缺口，分布在 ${areas.length} 个域`);
for (const area of areas) {
  const mine = gaps.filter((g) => g.area === area);
  report({ area: area, status: mine.length === 0 ? "已通过" : "待修", note: `审计发现 ${mine.length} 条缺口` }, "capabilities");
  for (const g of mine) {
    note(`handlers.py / ${area}`, g.problem, g.evidence, "unconfirmed", "medium");
  }
}

phase("逐块补齐缺口");

const fixReports: { area: string; report: FixReport }[] = [];
for (const area of areas) {
  const mine = gaps.filter((g) => g.area === area);
  if (mine.length === 0) continue;
  const r = await agent(`工程师·${area}`).ask<FixReport>(
    `只修「${area}」这一块，不要动别的功能域。待修清单：${JSON.stringify(mine)}\n\n` +
    "要求：\n" +
    "1. 先读 server/handlers.py 相关段落确认现状，再动手；用 Edit/Write 改文件，不要用 Bash 重定向写源码。\n" +
    "2. 能修的都要修完，不要留下「已知问题」；经核实不成立的（比如服务端本来就没问题、是客户端行为），在 evidence 里写清为什么不改，不要硬改。\n" +
    "3. 改完重启服务端（cmd //c stop_server.bat 再 cmd //c start_server.bat），跑 python -m py_compile server/handlers.py 与 python tools/friend_audit.py，两条都过。\n" +
    "4. 绝不修改宿主机系统时间；不要伪造证据。"
  );
  fixReports.push({ area: area, report: r });
  report({ area: area, status: "修复中", note: `${r.changes.length} 处改动，服务端重启=${r.serverRestarted}` }, "capabilities");
  log(`${area}：${r.changes.join("；").slice(0, 180)}`);
}

const compileGate = await world.run("python", ["-m", "py_compile", "server/handlers.py"]);
const friendGate = await world.run("python", ["tools/friend_audit.py"], { output: { tail: 4096 } });
log(`补齐后门禁：compile=${compileGate.exitCode} friend_audit=${friendGate.exitCode}`);
if (compileGate.exitCode !== 0 || friendGate.exitCode !== 0) {
  note("server/handlers.py", "补齐后的改动未通过编译或 friend_audit 门禁", (compileGate.stderr + friendGate.stdout).slice(-1500), "verified", "high");
}

phase("实机复核补齐结果");

const gapVerify = await researcher.ask<VerifyReport>(
  "实机复核补齐结果。服务端刚重启过；如果客户端报「获取服务器列表失败」或长时间转圈，先重启客户端再登录。\n\n" +
  "逐项看：\n" +
  "1. 名片：好友列表里点开 3 个不同好友的名片（含一个原本只有列表资料的），看头像/名字/等级/签名/梯队/装修等是否不再是空白。\n" +
  "2. 支援梯队：进 2-6（support_available=2），确认支援梯队入口能点开并列出好友梯队；再进一张 support_available=0 的关卡，确认入口不可用。\n" +
  "3. 车间：从好友名片进对方载具车间，确认能加载。\n" +
  "4. 好友列表：主界面第1宿舍(1720,280) → 宿舍左下「参观」(133,1040) → 面板「我的好友」页签(739,227)，确认非空。\n" +
  "每步截屏到 docs/shots_r30/，抓对应 logcat。逐项填 VerifyReport：跑不通写跑不通和现象。\n" +
  "坐标（1920x1080）：主界面好友(1013,1040)、好友列表第一行(768,350)、名片参观(1526,994)、标题游戏开始(930,900)、地图内任务选择(84,75)、取消(1417,949)。\n" +
  "绝不修改宿主机系统时间。"
);
for (const item of gapVerify.items) {
  log(`${item.name}：${item.pass ? "通过" : "未通过"} ${item.note.slice(0, 100)}`);
  note("实机", `${item.name}：${item.pass ? "通过" : "未通过"}`, item.note + " | " + gapVerify.evidence.join(", "), "verified", item.pass ? "low" : "medium");
}

phase("独立复核：换人重跑验收");

const review = await verifier.ask<string>(
  "你是独立复核员，没有参与前面的修改。请对着下面的验收标准，在这台 MuMu 模拟器（127.0.0.1:16384，adb 在 /d/android-sdk/platform-tools/adb.exe）上自己跑一遍，" +
  "只根据你看到的证据下结论。不要相信任何「已修复」的说法，也不要改服务端源码。\n\n" +
  "验收标准（六条）：\n" +
  "1. 好友宿舍访问：好友 → 名片 → 参观，能进入对方宿舍并看到内容，logcat 无 DormController.LoadVisitor 的 NullReferenceException。\n" +
  "2. 点赞：对方宿舍内点赞，友情点 +10（道具 508）；同一天对同一好友第二次点赞被拒。今天还没点过赞，可以验。\n" +
  "3. 名片：随机 3 个好友的名片不是空白。\n" +
  "4. 支援梯队：support_available 不为 0 的关卡（如 2-6）能点开支援梯队并列出好友梯队。\n" +
  "5. 车间：能进入对方载具车间。\n" +
  "6. 参观面板「我的好友」页签非空。\n\n" +
  "坐标（1920x1080）：主界面好友(1013,1040)、好友列表第一行(768,350)、名片参观(1526,994)、主界面第1宿舍(1720,280)、宿舍左下参观(133,1040)、参观面板我的好友(739,227)、标题游戏开始(930,900)、地图内任务选择(84,75)、取消(1417,949)。\n" +
  "证据存 docs/shots_r30/review_*.txt|png。输出逐条结论：通过 / 未通过，未通过写现象与证据路径。绝不修改宿主机系统时间。"
);
log(`独立复核：${review.slice(0, 400)}`);

phase("汇总报告并清理截图");

const cleanup = await researcher.ask<string>(
  "清理本轮截图：删除 docs/shots_r25、docs/shots_r26、docs/shots_r27、docs/shots_r28、docs/shots_r29、docs/shots_r30 下所有 .png，" +
  "保留 .txt 证据文件（logcat、requests、审计输出）。删除后报告每个目录删了多少张、还剩哪些文件。不要删文档与源码。"
);
log(`截图清理：${cleanup.slice(0, 300)}`);

await artifact.markdown(
  "report",
  [
    "# 好友与宿舍功能修复报告（第 17 轮续）",
    "",
    "## 宿舍访问根因（已定案，内存取证）",
    "",
    "- `DormConfigData+0x78` = `currentDormVisitors`（`List<Visitor>`），列表本身非 null，好友访问后 size=1。",
    "- `DormController.LoadVisitor` 在 0x2bcc1a4 调 `List<Visitor>.Find`，谓词 `<>c::<LoadVisitor>b__128_0` 取 `[Visitor+0x10]+0x18`（`Friend.uid`）与 `[UserRecord+0x398]+0x20`（UserInfo.userId = 9900001）比较。",
    "- `Friend/visit` 的 `adjutant_list[]` 行缺少 `f_userid`，`Visitor::.ctor` → `Friend::.ctor` 读该键写 `Friend+0x18`，缺键即 0，Find 返回 null，LoadVisitor 在 0x2bcc5a0 显式 throw NRE。",
    "- 修复：`_friend_adjutant_rows`（server/handlers.py:23613）给每行补本服 uid 的 `f_userid`，并同步 `commander_info.user_id`。",
    "",
    "## 已完成并在实机确认",
    "",
    "- 好友宿舍访问：通过（logcat 无 LoadVisitor NRE）。",
    "- 点赞 +10 友情点、同日二次点赞被拒：通过。",
    "- 电池增量 = 对方宿舍数：通过（测试期临时把 506 降到 100，事后已恢复 9999）。",
    "- 参观面板「我的好友」页签非空：通过。",
    "",
    "## 本轮补齐",
    "",
    `- 审计缺口 ${gaps.length} 条，分 ${areas.length} 个域。`,
    ...fixReports.map((f) => `- **${f.area}**：${f.report.changes.join("；") || "无需改动"}（重启=${f.report.serverRestarted}）`),
    "",
    "## 实机复核补齐结果",
    "",
    ...gapVerify.items.map((i) => `- ${i.name}：${i.pass ? "通过" : "未通过"} — ${i.note}`),
    "",
    "## 独立复核",
    "",
    review.slice(0, 6000),
    "",
    "## 截图清理",
    "",
    cleanup.slice(0, 800),
    "",
    `运行标识：${run.id}`,
  ].join("\n"),
  { title: "好友与宿舍功能修复报告", description: "内存取证定位空字段、宿舍访问修复、点赞与电池实机验收、其余好友功能补齐", primary: true }
);

return {
  conclusion:
    `好友宿舍访问的 NRE 已定案并修好（adjutant_list 行缺 f_userid，导致 Visitor 的 Friend.uid=0、List.Find 返回 null）；` +
    `点赞 +10、电池按对方宿舍数、我的好友页签均已在实机确认。本轮补齐 ${gaps.length} 条审计缺口，` +
    `实机复核 ${gapVerify.items.filter((i) => i.pass).length}/${gapVerify.items.length} 项通过，独立复核结论见复核段。`,
  findings,
  verified: [
    "宿舍访问以 logcat 中 DormController.LoadVisitor 的 NullReferenceException 是否消失判定",
    "点赞与电池以道具 506/508 在实机上的增量判定",
    "每次改动后跑 python -m py_compile server/handlers.py 与 python tools/friend_audit.py 作为门禁",
    "补齐结果由独立复核员在实机上重跑六条验收标准",
  ],
  notCovered: [
    "电池增量在 506=9999 时会被上限钳制，本轮未再复测（上一轮已实测通过）",
    "94 个只有列表资料的好友，名片细节按服务端缺省值补齐，与真实展示可能不完全一致",
    "多张关卡同时部署 2 支支援梯队未单独演示",
  ],
} as unknown as never;
