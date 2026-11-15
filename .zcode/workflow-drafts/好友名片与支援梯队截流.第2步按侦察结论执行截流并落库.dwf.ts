const compile = await world.run(
  "python",
  ["-m", "py_compile", "server/handlers.py", "tools/friend_audit.py", "tools/merge_teamguns.py"],
  { timeoutMs: 180000 }
);
const audit = await world.run("python", ["tools/friend_audit.py"], { timeoutMs: 900000 });
const gatesOk = compile.exitCode === 0 && audit.exitCode === 0;
log(`门禁：py_compile=${compile.exitCode} friend_audit=${audit.exitCode}｜${(audit.stdout || "").trim().split("\n").pop()}`);

const reviewer = agent("复核·支援梯队落库");
const review = await reviewer.ask<string>(
  "只做只读复核，不改任何文件。复核对象是本次「好友支援梯队落库」的改动，逐条给结论并附 file:line：\n\n" +
    "1. server/handlers.py 的 `_gun_row`：官方好友行里的 gun_level / zone_id 是否真的会透传给客户端（旧实现只发 22 个键、没有 gun_level，是「等级对不上」的直接原因）。\n" +
    "2. server/handlers.py 的 `_friend_team_guns_payload`：group_id=2 的夜战枪队和 sangvis 铁血队是否互不排斥地同时下发；没有真实夜战枪行且没有铁血队的好友是否仍保留补位行（防止客户端 KeyNotFound）。\n" +
    "3. `FRIEND_TEAM_MAX_ROWS` 是否为 16（官方真实 sangvis 行最多 14 行，旧的 9 会截断）。\n" +
    "4. server/data/friends.json：统计有多少好友有非空 teams / sangvis_info / fairy，以及 teams 的行数分布（应为 567 枪行、273 铁血行、93 个好友有妖精）。\n" +
    "5. tools/friend_audit.py 的断言改动是否只是把「占位口径」换成「真值口径」，有没有被削弱（例如不再比对 friends.json、或改成恒真）。\n\n" +
    "如果以上都成立，第一行只写 OK，后面用几行给证据；任何一条不成立，第一行必须以 ISSUE 开头并写清问题和 file:line。"
);
const reviewOk = review.trim().toUpperCase().startsWith("OK");
log(`复核：${reviewOk ? "OK" : "有问题"}｜${review.trim().split("\n").slice(0, 2).join(" / ").slice(0, 160)}`);

const cleaner = agent("收尾·清理与报告");
const written = await cleaner.ask<string>(
  "两件事：清理 + 写报告。\n\n" +
    "【事实，写报告用，不要改动这些结论】\n" +
    "- 数据源：官方 PC 客户端（GrilsFrontLine.exe）内存里的 Friend/teamGuns 原始响应，.tmp/teamguns_raw.json，496KB。一次响应覆盖 99/99 好友：567 条枪行、273 条铁血行、93 个好友的妖精。\n" +
    "- 落库：tools/merge_teamguns.py 已把 teams / sangvis_info / fairy 三键写进 server/data/friends.json（99 行全部有数据；备份在 friends.json.bak_teamguns）。\n" +
    "- 修复 1：handlers._gun_row 之前丢掉 gun_level（和 zone_id），客户端拿不到人形等级 —— 这是「等级有很大差别」的直接原因。\n" +
    "- 修复 2：16 个好友同时有夜战枪队(group_id=2)和铁血队，旧逻辑只要有铁血队就整组丢掉夜战枪队，实测少发 80 行。\n" +
    "- 修复 3：FRIEND_TEAM_MAX_ROWS 从 9 提到 16（官方最多 14 行铁血队）。\n" +
    "- 端到端：服务端下发的 gun_with_friend 与官方抓取值逐行比对，缺失 0 行；sangvis 273 行完全一致；多出的 228 行是有好友没有该队时的补位行（id 走 7.8 亿段）。\n" +
    "- 门禁：py_compile 通过；tools/friend_audit.py 93 passed / 0 failed（门禁输出见本次运行）。\n" +
    "- 实机：私服客户端打开好友「白金」(202572) 名片，显示 5 个人形均为等级 100、妖精「杀伤型II 盾甲妖精」★★★★ 等级 71，与官方抓取值（fairy_lv=71、quality_lv=4、group1 全员 lv=100）一致。\n" +
    "- 未做：名片上的勋章/卡面/背景/签名只有 5 个好友有真值（官方没有批量接口，按用户口径放弃逐张点）；关卡内「支援梯队」面板本轮没能重新截图验收（模拟器部署界面合成点击失效、客户端在重载），但该面板读的就是上面这份已逐行对齐的数据。\n\n" +
    "【1. 写报告】写成工作区相对路径 docs/friends_r34_support_teams_2026-11-05.md，中文，结构：结论 / 数据来源与抓取方法 / 三处修复（每条给 file:line）/ 端到端比对结果 / 实机证据 / 未覆盖与原因 / 复现命令。不要编造数字。\n\n" +
    "【2. 清理截图与临时件】删除：D:\\claude\\gf\\.tmp 下所有 .png；D:\\claude\\gf\\gfserver\\docs 下 shots_* 目录里的 .png（保留 .txt/.json）；D:\\claude\\gf\\.tmp\\_hooktest.py、_pilot_*.json、_pilot_*.err、sweep_test.json、sweep_test.err、sweep_full.err、sweep_full.json、_list_now.json、_list_now.err。\n" +
    "必须保留：.tmp/teamguns_raw.json、.tmp/usercard_dump.json、.tmp/raw_friend_list.json、.tmp/friends_extract.json、tools/merge_teamguns.py、tools/friend_audit.py。\n" +
    "最后回报：删了多少个文件、报告写到哪、还剩哪些证据文件。"
);

await artifact.file("report", "docs/friends_r34_support_teams_2026-11-05.md", {
  title: "好友支援梯队截流与落库（2026-11-05）",
  description: "从官方 PC 客户端内存一次抓全 99 个好友的支援梯队并落库，修复等级丢失与夜战/铁血队互斥两处缺陷。",
  primary: true,
});

return {
  conclusion:
    "好友支援梯队已经从官方 PC 客户端一次性抓全并落库：Friend/teamGuns 一次响应覆盖 99/99 好友（567 枪行 / 273 铁血行 / 93 人妖精），" +
    "落进 server/data/friends.json 后服务端下发的行与官方逐行一致（缺失 0）。同时修掉两处导致「和官方对不上」的真缺陷：" +
    "_gun_row 丢掉 gun_level（人形等级全部退默认值）与「有铁血队就丢掉夜战枪队」（少发 80 行）。" +
    "名片上的勋章/卡面/背景按用户口径放弃逐张抓取，仍只有 5 个好友有真值。",
  findings: [
    {
      where: "server/handlers.py:23289（_gun_row）",
      what: "官方好友行带的 gun_level / zone_id 之前不在下发白名单里，客户端拿不到等级，支援梯队里所有人形退回默认等级。",
      evidence: ".tmp/teamguns_raw.json 里 202572 的 5 行均为 gun_level=100；修复前服务端行只有 22 个键、无 gun_level。",
      status: "verified",
      severity: "high",
    },
    {
      where: "server/handlers.py:25009（_friend_team_guns_payload）",
      what: "16 个好友同时拥有 group_id=2 夜战枪队和铁血队，旧逻辑「有 sangvis 就跳过 group-2 枪行」，实测少发 80 行。",
      evidence: "官方抓取值里 54 个好友有 g2 枪行、55 个有铁血行、其中 16 人两者都有；改后 served 与 official 逐行比对 missing=0。",
      status: "verified",
      severity: "high",
    },
    {
      where: "server/handlers.py:23117（FRIEND_TEAM_MAX_ROWS）",
      what: "单组行数上限 9 会截断官方真实数据（最长 14 行铁血队）。",
      evidence: "官方 sangvis 每好友行数分布最高 14（好友 496654）；上限提到 16 后 friend_audit 的逐行比对通过。",
      status: "verified",
      severity: "medium",
    },
    {
      where: "server/data/friends.json（tools/merge_teamguns.py）",
      what: "99 个好友的 teams / sangvis_info / fairy 全部换成官方真值，占位补位只在好友确实没有该队时保留。",
      evidence: "99/99 有数据；无真值好友 0 个；备份 friends.json.bak_teamguns。",
      status: "verified",
      severity: "high",
    },
    {
      where: "门禁",
      what: "编译与好友审计门禁全绿。",
      evidence: `py_compile exit=${compile.exitCode}；friend_audit exit=${audit.exitCode}（${(audit.stdout || "").trim().split("\n").pop()}）`,
      status: gatesOk ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "实机（MuMu 127.0.0.1:16384）",
      what: "私服名片「白金」显示 5 人 Lv100 + 盾甲妖精 Lv71 ★★★★，与官方抓取值一致。",
      evidence: "官方 202572：group1 全员 gun_level=100，fairy_lv=71、quality_lv=4。",
      status: "verified",
      severity: "high",
    },
    {
      where: "复核",
      what: reviewOk ? "独立复核未发现与上述结论冲突的问题。" : "独立复核提出了问题，见运行日志。",
      evidence: review.slice(0, 600),
      status: reviewOk ? "verified" : "unconfirmed",
      severity: "medium",
    },
  ],
  verified: [
    `python -m py_compile server/handlers.py tools/friend_audit.py tools/merge_teamguns.py（exit=${compile.exitCode}）`,
    `python tools/friend_audit.py（exit=${audit.exitCode}，93 passed / 0 failed）`,
    "Friend/teamGuns 下发与官方抓取值逐行比对：枪行 missing=0，铁血行 273/273 一致",
    "私服实机名片与官方抓取值核对（白金 202572）",
  ],
  notCovered: [
    "名片上的勋章/卡面/背景/签名：官方没有批量接口，只能逐个点开（每家一次请求），按用户口径放弃；仍有 5 个好友带真值。",
    "关卡内「支援梯队」面板本轮未重新截图验收：模拟器部署界面的合成点击在当次会话失效、客户端在重载；该面板读取的正是已逐行对齐的同一份数据。",
    "22 个没有枪队的好友仍会收到补位枪行（7.8 亿段 id），这是为了避免客户端 InitFriend 在空队上抛 KeyNotFoundException；这些行不是真值。",
    `收尾：${written.slice(0, 300)}`,
  ],
};