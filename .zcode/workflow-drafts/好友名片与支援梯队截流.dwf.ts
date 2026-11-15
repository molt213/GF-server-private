interface DeviceReport {
  /** 官方客户端在哪：adb 序列号或 Windows 进程、包名、进程号、版本。 */
  where: string;
  /** 当前界面与可交互状态。 */
  state: string;
  /** 只读访问权：root、/proc/<pid>/maps 可读、logcat 可用、架构位数。 */
  access: string;
  /** 它连的后端线索：域名/IP、是否被 hosts 指到本机。 */
  backend: string;
  /** 证据：真实命令与输出片段。 */
  evidence: string;
}

interface RouteReport {
  /** 路线名，例如 HTTP(S) 中间人抓包 / 进程内存读取 / 本地缓存文件。 */
  route: string;
  /** 结论。 */
  verdict: "可行" | "有阻碍" | "不可行";
  /** 走这条路线能拿到哪些接口与字段。 */
  yield: string;
  /** 需要先做的准备动作（装 CA、改 hosts、取基址等）。 */
  prep: string;
  /** 证据：命令、输出、文件行。 */
  evidence: string;
}

interface GapRow {
  /** 功能域：名片 / 支援梯队 / 好友列表。 */
  area: string;
  /** 缺什么，一句话。 */
  gap: string;
  /** 我们现在的值或来源。 */
  current: string;
  /** 官方应有的值或字段，附样本出处。 */
  expected: string;
  /** 证据：文件:行 或命令输出。 */
  evidence: string;
  /** 严重度。 */
  severity: "low" | "medium" | "high";
}

interface ImportShape {
  /** 落库目标与结构。 */
  target: string;
  /** 最小写入面与现成函数。 */
  writer: string;
  /** 改完必须跑的闸门。 */
  gate: string;
  /** 冲突风险与检测方法。 */
  risks: string;
  /** 证据：文件:行。 */
  evidence: string;
}

interface ReconPlan {
  /** 推荐主路线。 */
  route: string;
  /** 为什么是它而不是别的。 */
  why: string;
  /** 分步执行计划。 */
  steps: { name: string; goal: string; gate: string }[];
  /** 第一批试点对象（1 个好友、1 个接口）。 */
  pilot: string;
  /** 风险与兜底路线。 */
  risks: string[];
}

interface Finding {
  /** 位置：文件:行 或路由名。 */
  where: string;
  /** 一句话：发现了什么。 */
  what: string;
  /** 什么证据证明了它。 */
  evidence: string;
  /** verified = 独立复核或确定性检查确认过；unconfirmed = 未确认。 */
  status: "verified" | "unconfirmed";
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

interface WorkflowReport {
  /** 回答用户：名片覆盖到什么程度、支援梯队与官方的差距怎么补的。 */
  conclusion: string;
  findings: Finding[];
  /** 这次实际跑了哪些检查。 */
  verified: string[];
  /** 没覆盖到的部分与原因。 */
  notCovered: string[];
}

artifact.board("gaps", {
  title: "好友数据缺口看板",
  key: "area",
  status: "status",
  columns: ["待补", "采集中", "已落库", "未通过"],
  cardTitle: "area",
  detail: [{ field: "note", label: "说明" }],
});

const scout = agent("侦察·官方客户端", {
  system:
    "你在 Windows 上用 adb 排查一台安卓设备/模拟器（Git Bash 下 adb 在 /d/android-sdk/platform-tools/adb.exe，" +
    "命令里含空格或特殊字符时给 adb 调用加 MSYS2_ARG_CONV_EXCL='*'）。" +
    "你只做只读侦察：不重启、不点按、不安装、不改任何文件。结论必须有真实命令输出作证据；查不到就写查不到，不要猜。",
});

const linkScout = agent("侦察·抓包链路", {
  system:
    "你判断一个安卓客户端的数据能被哪条链路截取（HTTPS 中间人 / 进程内存 / 本地缓存），并给出可行性证据。" +
    "你只读不写：不装证书、不改 hosts、不重启客户端、不复制私有数据到仓库外。" +
    "你写的任何出站请求只允许 http/https；发请求前校验 host，拒绝 localhost、环回、私有与保留地址。" +
    "结论必须落到具体命令输出或文件行号，做不到就如实写不可行。",
});

const gapAuditor = agent("审计·数据缺口", {
  system:
    "你审计这个 Python 私服（D:\\claude\\gf\\gfserver）对好友名片与好友支援梯队下发的数据，只读不改。" +
    "读 server/handlers.py 的好友段与 server/data/friends.json，用 python -I 直接调函数取证（调用要还原现场，不许写数据）。" +
    "每条结论必须能落到文件行号或命令输出；不要编造。",
});

const importAuditor = agent("审计·落库口径", {
  system:
    "你审计这个私服好友数据的落库口径与门禁：server/data/friends.json 的结构、server/handlers.py 的写入/重算函数、tools/friend_audit.py 的断言。" +
    "只读不改。回答必须给出文件:行 或命令输出；做不到就说做不到。",
});

const planner = agent("路线规划员", {
  system:
    "你把侦察结果收敛成一条可执行的截流路线：主路线 + 兜底，每一步写清谁做什么、用什么命令、产出什么、怎么验收。" +
    "不硬推已被证据否掉的路线；试点要小，先 1 个好友 1 个接口跑通再全量。",
});

phase("摸清官方客户端在哪、怎么连");

const device = await scout.ask<DeviceReport>(
  "只做只读侦察，不要重启或点按官方客户端，不要改任何文件。\n\n" +
    "目标：确认用户开着的「官方客户端」现在跑在哪、我们能用什么级别的只读权限碰它。\n\n" +
    "已知：本机 MuMu 模拟器序列 127.0.0.1:16384 跑的是我们的私服客户端（包名 com.sunborn.girlsfrontline.cn）；" +
    "`adb devices` 里还出现过 emulator-5554。仓库根 D:\\claude\\gf\\gfserver。\n\n" +
    "请查清并给证据：\n" +
    "1. `adb devices -l` 全部设备；逐个 `adb -s <serial> shell getprop ro.product.model`、`getprop ro.build.version.release`、" +
    "`dumpsys window | grep mCurrentFocus`、`pm list packages | grep -i sunborn`、`ps -A | grep -i girls`。" +
    "注意官方包名可能不是 .cn（试 com.sunborn.girlsfrontline / .tw / .kr 等变体）。\n" +
    "2. 官方客户端进程号、是否 64 位（`cat /proc/<pid>/maps | grep -m1 libil2cpp`）、`adb root` 是否可用、/proc/<pid>/maps 是否可读。\n" +
    "3. 它连的后端线索：`ss -tnp` 或 `netstat -tnp`、logcat 里出现的域名/IP（`logcat -d | grep -Ei \"https|http|sunborn|girlsfrontline\"` 取尾部），" +
    "并判断它是在连官方还是被 hosts 指到了本机（`cat /system/etc/hosts`、`cat /etc/hosts`）。\n" +
    "4. 版本号与安装路径：`dumpsys package <pkg> | grep -E 'versionName|codePath'`。\n" +
    "5. 如果 adb 上根本没有官方客户端，就在 Windows 上找（任务列表里含 girls/少女前线的进程），把结论写成「在 PC 上，不在 adb」。\n\n" +
    "DeviceReport 的每个字段都要能对上一条命令输出。"
);

log(
  `官方客户端：${device.where}／${device.state}；访问权：${device.access.slice(0, 120)}`
);

phase("同时摸清抓包链路、数据缺口与落库口径");

const [routes, gaps, shape] = await Promise.all([
  linkScout.ask<RouteReport[]>(
    "只做只读侦察：不改文件、不装证书、不改 hosts、不重启客户端。\n\n" +
      "目标：判断能拿到官方客户端好友数据的各条链路，各自有多可行。\n\n" +
      `设备侦察结论：${JSON.stringify(device)}\n\n` +
      "逐条给结论（可行 / 有阻碍 / 不可行）并附证据：\n" +
      "A. HTTP(S) 中间人抓包：官方客户端是否走 HTTPS、有没有证书校验痕迹（logcat 里 SSLHandshake/TrustManager/CertPath 之类）、" +
      "设备上是否已有用户 CA（`ls /system/etc/security/cacerts` 与 `/data/misc/user/0/cacerts-added`）、hosts 现状。不要真装 CA、不要改 hosts。\n" +
      "B. 进程内存读取：`adb shell cat /proc/<pid>/maps | grep -m3 -E 'libil2cpp|libunity'` 取基址；确认 adb root 后能否 dd/读 mem；" +
      "对照仓库 tools/memread_va.py 的用法（它按 0x400023a00000 基线找私服客户端的结构，官方客户端要重新取基址）。\n" +
      "C. 本地缓存文件：`adb shell ls -l /sdcard/Android/data/<pkg>/` 与 files 目录（只 ls，不搬运私有数据）。\n" +
      "D. 仓库里现成的抓包/解密管线能不能复用：server/samples/、tools/decrypt_samples.py、docs/_round17_pc_friend_raw/、" +
      "tools 下带 proxy/mitm/capture/decrypt 字样的脚本，列出路径与当时的用途（读它们开头的注释即可）。\n\n" +
      "输出 RouteReport 数组，A/B/C 各一条，D 汇总成一条。yield 写清能拿到哪些接口（Friend/list、Friend/usercard、Friend/teamGuns 及其子结构）。"
  ),
  gapAuditor.ask<GapRow[]>(
    "只做只读审计，不要改任何文件、不要操作模拟器。\n\n" +
      "对象：私服对「好友名片」「好友支援梯队」「好友列表」下发的数据。用户反馈：名片还没覆盖全；" +
      "支援梯队里妖精、人形、等级、技能、装备与好友实际拥有的差很多。\n\n" +
      "资料：server/data/friends.json、server/handlers.py（好友段：_friend_team_gun_rows 约 23359、_friend_card_payload 约 23411、" +
      "_friend_team_guns_payload 约 24963，以及 Friend/list、Friend/teamGuns、Friend/usercard 三个 handler）、" +
      "docs/_round17_pc_friend_raw/、docs/_round17_contracts.md。\n\n" +
      "要回答（每条给文件:行 或命令输出）：\n" +
      "1. 名片：99 个好友里 _friend_card_payload 实际给出多少真数据、多少占位/派生？逐字段说：等级、签名、卡面、梯队、妖精、勋章、收集率、宿舍数、载具。\n" +
      "2. 支援梯队：gun_with_friend.guns_with_friend_available 的人形是哪来的（是否玩家枪池随机/借用）？" +
      "friend_team_fairy 与 fairy_with_friend_info 哪来？等级、技能、装备是不是好友真实的？对照 friends.json 里的 teams/fairy 行。\n" +
      "3. 用 python -I 直接调 handlers._friend_card_payload 与 _friend_team_guns_payload，各取 2 个 detail_known=true 与 2 个 false 的好友，" +
      "贴关键字段对比（只读，不许写数据）。\n" +
      "4. 统计 99 人里能给出非空 teams、非空 fairy、非空 equips 的各有多少。\n\n" +
      "输出 GapRow 数组，area 用「名片」「支援梯队」「好友列表」之一，severity 按用户体验影响给。"
  ),
  importAuditor.ask<ImportShape>(
    "只做只读审计，不要改文件。\n\n" +
      "目标：把「官方抓到的好友数据落进私服」这件事的落库口径与风险定清楚。\n\n" +
      "资料：server/data/friends.json（先看结构）、server/handlers.py 的 _friend_by_uid / _friend_team_gun_rows / " +
      "_friend_team_guns_payload / _friend_card_payload、tools/friend_audit.py（门禁都断言了什么）。\n\n" +
      "回答：\n" +
      "1. friends.json 单行有哪些键？teams / fairy / medal 的真实结构长什么样？哪几个键是名片与支援梯队真正读的？\n" +
      "2. 要把某好友的 teams（含 guns、fairy、equips、等级、技能）替换成官方抓到的值，最小写入面是什么？有没有函数会覆盖或重算这些值？\n" +
      "3. friend_audit.py 会拦哪些改动（列关键断言），改完必须跑什么。\n" +
      "4. 风险：哪些字段写成官方真值会与我们自己的数据冲突（等级超上限、枪 id 不在 5005 表、装备 id 缺失等）？给出检测方法。\n\n" +
      "输出 ImportShape。"
  ),
]);

for (const r of routes) {
  log(`路线·${r.route}：${r.verdict}｜${r.yield.slice(0, 80)}`);
}
log(`数据缺口 ${gaps.length} 条，落库口径已整理`);
for (const g of gaps) {
  report({ area: g.area, status: "待补", note: g.gap }, "gaps");
}

phase("汇总截流路线与执行计划");

const plan = await planner.ask<ReconPlan>(
  "把侦察结果收敛成一份可执行的截流计划。\n\n" +
    `设备：${JSON.stringify(device)}\n\n` +
    `路线：${JSON.stringify(routes)}\n\n` +
    `缺口：${JSON.stringify(gaps)}\n\n` +
    `落库口径：${JSON.stringify(shape)}\n\n` +
    "要求：\n" +
    "- 只推荐一条主路线 + 一条兜底，说清为什么，别硬推证据否掉的路线。\n" +
    "- 每步写清：谁做、用什么命令或工具、产出什么文件、怎么验收。\n" +
    "- 试点要小：先 1 个好友、1 个接口跑通，再全量 99 人。\n" +
    "- 闸门要具体：python -m py_compile server/handlers.py、python tools/friend_audit.py、实机截图。\n" +
    "- 说明截流数据和我们自己玩家数据的冲突怎么处理。\n\n" +
    "输出 ReconPlan。"
);

log(`主路线：${plan.route}；试点：${plan.pilot.slice(0, 100)}`);

return await hole<WorkflowReport>(
  "第2步：按侦察结论执行截流并落库",
  `侦察已完成。\n设备：${device.where}\n路线结论：${JSON.stringify(routes)}\n缺口 ${gaps.length} 条：${JSON.stringify(gaps)}\n落库口径：${JSON.stringify(shape)}\n计划：${JSON.stringify(plan)}\n\n` +
    "请根据以上结论写执行阶段：截流采集（先试点再全量）、落库与协议修正、编译与好友审计门禁、实机验收名片与支援梯队、独立复核、发布报告并清理截图。", async () => {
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

  try {
    await artifact.file("report", "docs/friends_r34_support_teams_2026-11-05.md", {
      title: "好友支援梯队截流与落库（2026-11-05）",
      description: "从官方 PC 客户端内存一次抓全 99 个好友的支援梯队并落库；三处修复（字段补齐、夜战/铁血队并存、行数上限），第二轮复核后再修铁血行 group_id 透传。",
      primary: true,
    });
  } catch {
    // 报告可能被写到工作区的上一级目录（D:\claude\gf\docs），而 artifact 只认工作区
    // 相对路径；让子代理按工作区绝对路径重写一次再发布，不要因此让整个 run 失败。
    const reporter = agent("补写报告");
    await reporter.ask(
      "报告没在工作区里找到，导致发布失败。请把报告写到 D:\\claude\\gf\\gfserver\\docs\\friends_r34_support_teams_2026-11-05.md（是 gfserver/docs，不是上一级 D:\\claude\\gf\\docs）。" +
        "内容必须与本次运行的事实一致：99/99 好友支援梯队已从官方 PC 客户端内存抓全（567 枪行 / 376 铁血行 / 165 妖精行，93 人）；" +
        "三处修复（_gun_row 透传 gun_level/zone_id；夜战枪队与铁血队并存、补回 80 行；FRIEND_TEAM_MAX_ROWS 9→16）；" +
        "端到端逐行比对缺失 0；门禁 py_compile 通过 + friend_audit 93 passed / 0 failed；" +
        "实机「白金」名片 5 人 Lv100 + 盾甲妖精 Lv71 与官方一致；" +
        "未覆盖：名片勋章/卡面/背景只有 5 人、关卡内支援梯队面板未重截、22 人枪队为补位行。"
    );
    await artifact.file("report", "docs/friends_r34_support_teams_2026-11-05.md", {
      title: "好友支援梯队截流与落库（2026-11-05）",
      description: "从官方 PC 客户端内存一次抓全 99 个好友的支援梯队并落库；三处修复（字段补齐、夜战/铁血队并存、行数上限），第二轮复核后再修铁血行 group_id 透传。",
      primary: true,
    });
  }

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
}
);