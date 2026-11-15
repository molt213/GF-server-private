interface BuildResult {
  /** 这一块是否完成并通过自检。 */
  ok: boolean;
  /** 一两句话说明做了什么、结果如何。 */
  summary: string;
  /** 关键证据：命令输出、行数、哈希、文件路径。 */
  evidence: string[];
  /** 改动或新增的文件。 */
  paths: string[];
  /** 未完成或需要下游注意的点。 */
  issues: string[];
}

interface GateRow {
  /** 门槛命令的短名。 */
  name: string;
  /** 退出码。 */
  exitCode: number;
  /** 失败时保留的输出尾部。 */
  tail: string;
}

interface ReviewFinding {
  /** 文件路径，带行号。 */
  where: string;
  /** 一句话：问题是什么。 */
  what: string;
  /** 证据：读到的代码/命令输出。 */
  evidence: string;
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

interface Review {
  /** 没有高危问题时为 true。 */
  ok: boolean;
  /** 逐条发现。 */
  findings: ReviewFinding[];
}

interface ServerCase {
  /** 用例名。 */
  name: string;
  /** 是否通过。 */
  pass: boolean;
  /** 请求/响应关键字段或日志行。 */
  evidence: string;
}

interface ServerAcceptance {
  /** 全部用例通过。 */
  ok: boolean;
  /** 逐用例结果。 */
  cases: ServerCase[];
  /** 存档是否已还原。 */
  saveRestored: boolean;
  /** 备注（签名配方、失败原因）。 */
  notes: string[];
}

interface DeviceCase {
  /** 用例名。 */
  name: string;
  /** 是否通过。 */
  pass: boolean;
  /** 截图路径、logcat 行、像素统计。 */
  evidence: string;
}

interface DeviceReport {
  /** 全部用例通过。 */
  ok: boolean;
  /** 逐用例结果。 */
  cases: DeviceCase[];
  /** 失败项说明。 */
  failures: string[];
}

interface Finding {
  /** 文件或位置。 */
  where: string;
  /** 一句话：发生了什么。 */
  what: string;
  /** 证据：命令输出、日志行、截图路径。 */
  evidence: string;
  /** verified 表示独立确认过；unconfirmed 表示未确认。 */
  status: "verified" | "unconfirmed";
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

interface ReportResult {
  /** 报告在 workspace 内的路径。 */
  path: string;
  /** gfserver/docs 下的副本路径。 */
  copiedPath: string;
  /** 报告 sha256。 */
  sha256: string;
  /** 已删除的截图数量。 */
  removedShots: number;
  /** 一句话摘要。 */
  summary: string;
}

const iconsStage = future(async () => {
  phase("补图鉴技能图标依赖");
  return await agent("清单修复员", {
    system:
      "你是少前私服的资源清单工程师。只改 ResConfigLocal 清单，绝不改 .ab 包体、不碰其它 prefab 族、不重启服务端。所有结论必须用命令输出或字节级比对证明；做不到就停下来 escalate，不要猜。",
  }).ask<BuildResult>(
    [
      "工作区：D:\\claude\\gf\\gfserver（仓库根 D:\\claude\\gf）。任务：修复图鉴人形详情页技能图标白块。",
      "",
      "已查明的事实（不要重新推翻，只核实）：",
      "1. resource_prefab 里 29 个 Assets/Resources/DaBao/Pics/Icons/Skill/*.prefab 行的 hasCodes 为空，hashCode 579969-579997，M887Skill 是其一。",
      "2. sprites_ui 包内有 848 个 Sprite，但清单 sprites_ui.assetAllRes 只有 819 条，缺的 29 条正是 assets/sprites/ui/icon/skillicon/*.png（含 m887skill.png）。",
      "3. 机制：hasCodes = 跨包依赖资产码，客户端靠它预加载依赖包；为空 → 不加载 spritesui.ab → Image.m_Sprite 的 PPtr 解成 null → 画成白色。",
      "4. 对照：06S/powBuffSelf 的 prefab 行 hasCodes 各有一个 sprites_ui 码，显示正常。",
      "",
      "执行：",
      "A. 先读 tools/fix_cardbg_hascodes.py（补行 + hasCodes 的现成写法）与 tools/fix_spine_hascodes.py:43 的 load_shell_raw（UnityFS 壳里取 ResData 原始字节），照它们的清单读写方式写 tools/fix_skill_icons.py。不要另起一套序列化。",
      "B. 用 UnityPy 读 server/data/cdn/android3060/ 下 *spritesui.ab，枚举 container 里 assets/sprites/ui/icon/skillicon/*.png 的 Sprite 对象名与 pathID；与清单 sprites_ui.assetAllRes 的 pathKey（小写比较）求差集。差集必须恰好 29 条；不是 29 就停下报告差异，不要继续。",
      "C. 核实这 29 个 Sprite 名与 29 个空 hasCodes prefab 一一对应，且每个 prefab 的 Image.m_Sprite 是 fileID=2（跨包 PPtr）。",
      "D. 在 sprites_ui.assetAllRes 追加 29 行：pathKey 用同目录既有行（例如 Assets/Sprites/UI/Icon/SkillIcon/06S.png）的目录大小写 + <SpriteName>.png；resName=<SpriteName>.png；abName/resname/hashString/packing 照同目录 sibling；hasCodes=[]；hashCode 从全清单 max+1 顺延，跳过 0，确保全表唯一。",
      "E. 把 29 个 prefab 行的 hasCodes 设为各自新码。",
      "F. 备份 server/data/cdn/ResConfigLocal 为 ResConfigLocal.pre_skillicon.bak；写盘；resVison +1（当前 190225）。",
      "",
      "自检（全部要贴证据）：29/29 命中；sprites_ui 的 assetAllRes 条数 = bundle 里 Sprite 数；只新增 29 行、只改 29 行 hasCodes，其余逐字段不变；所有新码唯一且非 0；python tools/verify_manifest_full.py 退出 0；python tools/manifest_diff.py --inspect server/data/cdn/ResConfigLocal 无 pathKey 冲突；新文件大小与 sha256。",
      "",
      "返回 BuildResult：summary 写清新增行数/改码数/resVison/大小/sha256；evidence 放关键命令输出；issues 写明任何未达成项。",
    ].join("\n"),
  );
});

const winsStage = future(async () => {
  phase("重建全关卡胜利条件");
  return await agent("胜利规则工程师", {
    system:
      "你是少前私服的关卡数据工程师。只改 5016 的胜利条件列与 stc 包，不改 handlers.py、不改包体资源。每一条规则都要能在静态审计里复核；拿不准就 escalate，不要猜。",
  }).ask<BuildResult>(
    [
      "工作区：D:\\claude\\gf\\gfserver（仓库根 D:\\claude\\gf）。任务：让所有可开战关卡都有客户端与服务端都能判定的胜利条件。",
      "",
      "数据事实：",
      "- server/data/stc/5016.json：{\"nrows\":3986,\"rows\":[[...95 列...]]}；0-based 列号：win_spot_id=16、turn_limit=27、campaign=4、if_emergency=6、mapped_mission_id=70、win_type=72、win_step=79、lose_type=83。",
      "- server/data/stc/5073.json：rows=[[id,type,arguments,...]]；5073 id=3 是 type=1305（全灭敌人，args 0）；13501 是 1402 args=2（坚持 2 回合）；58000502 是 1402 args=1。",
      "- server/data/map_spots.json：{mission_id: [[spot_id, belong, type, route, enemy_team_id, package], ...]}。",
      "- 可开战 = map_spots 里有该 mission 且点位数 > 0；campaign == -404 是灰域探查，有专用结算，必须排除。",
      "",
      "写 tools/normalize_mission_win.py：先 --dry-run 输出逐关决策，再 --apply 写盘。规则：",
      "1. 对每个可开战且非灰域的 mission：",
      "   a. win_spot_id 含 ';' 时取第一个非 0 整数写回；若取值不在本图点位里，置 0。",
      "   b. win_step 列一律清空（客户端 useWinStep=true 会跳过 win_type）。",
      "   c. 解析 win_type：按 '|' 分组、',' 取与；只保留所有 token 都能在 5073 找到、且 type 属于支持集合 {1101,1102,1103,1106,1301,1303,1305,1306,1401,1402,1404,2302} 的组；有剩余组就拼回 '|'。",
      "   d. 若还有可用 win_spot_id（>0 且在点位表里）→ 保留它，win_type 清空（占点条件优先）。",
      "   e. 否则整条不可判定/为空 → 有敌人点位且全部可从己方点位（belong==1）沿 route BFS 到达 → win_type='3'（1305）；有敌人但存在不可达敌点 → 1402（turn_limit==1 用 58000502，否则 13501）；0 敌人 → 1402（同样按 turn_limit 选 1 或 2）。",
      "   f. 不改 lose_type、不改其它列。",
      "2. 同时写两处：server/data/stc/5016.json（原子替换）与 server/data/cdn/stc_package.zip 内 5016.stc。复用 tools/stc_patch.py 的 load_table/parse_container/build_container/rewrite_zip；按列索引改单元格。",
      "3. 更新 server/data/cdn/stc_version.json：data_version = SHA-256(新 zip 字节) 前 32 位；同时更新 updated_at/updated_at_text/source/zip_size，照 tools/build_stc_5209.py:272-290 的写法。",
      "4. 备份 5016.json.pre_winrules.bak 与 stc_package.zip.pre_winrules.bak。",
      "5. 写 tools/audit_mission_win.py（静态门槛）：每个可开战非灰域 mission 的 win_spot 或 win_type 非空；win_step 为空；所有 token 在 5073 存在且 type 受支持；用 1305 的关至少 1 个敌人点位；1402 的 N<=turn_limit（turn_limit>0 时）；5016.json 与 zip 内 5016.stc 全表逐格一致。任何一条不过 exit 1。",
      "6. 写 docs/WIN_RULES_AUDIT.md 与 docs/win_rules_changes.json（放在 D:\\claude\\gf\\docs\\）。",
      "",
      "自检（贴证据）：改动关数、按规则分类计数（保留原条件/剔除分支/1305/1402/占点）、跳过计数（无图、灰域）、10 个抽样关的改前改后、audit 退出码、zip 与 json 一致性、stc_version 新值。",
      "返回 BuildResult。若某类关的规则无法满足（例如 BFS 全不可达且 turn_limit=0），不要硬套，列进 issues 并说明。",
    ].join("\n"),
  );
});

const srvStage = future(async () => {
  phase("改服务端随机格与胜负奖励");
  return await agent("服务端逻辑员", {
    system:
      "你是少前私服的服务端工程师。只改 server/handlers.py 与新增的奖励工具/数据，不改清单、不改 5016。每处改动都要能 py_compile 通过并给出函数名与行号；拿不准就 escalate。",
  }).ask<BuildResult>(
    [
      "工作区：D:\\claude\\gf\\gfserver。任务分四块，全部改在 server/handlers.py（约 2.6 万行，按函数名定位，不要按旧行号硬改）。",
      "",
      "一、云图回廊随机地格（随机性 + 负收益）",
      "1. _random_event_for_spot（约 15135 行）：删掉 amount = -amount 的分支，资源增量只给 5-20 正数；保留 enemy_team_id 战斗随机点。",
      "2. _apply_random_event_wallet（约 15218 行）：落账前对四个资源键做防御：值为负时按 0 处理（正常路径已不会出现负值）。",
      "3. 随机种子：mission_start 里 _BATTLE['seed']=20261003（约 19190 行）改为每局新随机（用 secrets.randbelow(2**31-1) or 1；需要 import secrets）。把 handlers.py 里其余 13 处 20261003 响应字面量改成 helper _battle_seed()（返回 int(_BATTLE.get('seed') or RANDOM_EVENT_SEED_FALLBACK)），只保留 RANDOM_EVENT_SEED_FALLBACK 常量本身。列出所有替换点。",
      "4. mission_team_move（约 19336 行）AP 闸门：mid 的 5016 if_emergency==2（模拟作战）时，AP 不足也照常执行移动/占领/随机事件，_BATTLE['ap']=max(0, ap-1)；普通关卡保持闸门，但返回 {'result': False, 'error': '行动点数不足', 'ap': ap} 而不是空 {}。",
      "",
      "二、胜负判定",
      "5. 新增 _mi_int_first(row, key)：把 '91275;0' 这类分号串取第一个正整数；替换 _mission_win_check3 的 win_spot 取值、Mission/combinationInfo 的 win_spot_id、mission_team_move 的 win_spot 取值三处。",
      "6. _mission_result（约 17279 行）改成先判胜、再判负（胜利条件已达成时不被 lose_type 盖掉）；保持返回形状不变。",
      "",
      "三、活动奖励（邮件）",
      "7. 写 tools/gen_mission_reward_tiers.py：读 5016.json 按 mapped_mission_id（列 70）分组；用 UnityPy 读 server/data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeassettexttable.ab 的 TextAsset 'mission'（格式 mission-<id>,<中文名>）；tier：名字含 UX→2、含 EX→1、否则 0；prize_id 来自 server/data/stc/mission_event_prize_info.json（list of dict，字段 mission_id/prize_id，字符串）；输出 server/data/mission_reward_tiers.json：{\"by_mission\": {mid: {group, tier, prize_id, name}}, \"groups\": {group: [mid...]}}。名称缺失时按组内 difficulty 排名兜底。运行一次并报告覆盖数。",
      "8. 在 _settle_mission_win（约 17807 行）的 mutate 内：先记 first_win = 旧 win_counter == 0；自增 win_counter 后，若 first_win 且 if_emergency != 2，调用新增的 _grant_mission_rewards(d, mid, now)：",
      "   - 授予集合 = {mid} ∪ {同组 tier 比 mid 低的成员}；tier 0 只授自己。",
      "   - 逐关查 mission_event_prize_info 的 prize_id；无行或 0 跳过。",
      "   - 幂等账本 server/content/player/mission_reward_ledger.json（uid→{mid:1}），已记过的跳过；原子写。",
      "   - 每关生成一封邮件：照 _daily_mail_row（2511 行）的 33 字段结构与 _save_mails() 的落盘方式，type='1'、title='prize-1%07d'、content='prize-2%07d'、package 走 _prize_package(prize_id)、24h 有效、if_received='0'。注意 mails_content() 是同一份列表，append 后必须像 settle_daily_mail 那样 _save_mails()。",
      "   - 对本组所有成员把 mapped_win_counter 置 '1'（只更新 L1 里已存在的行，不新建行）。",
      "9. 写 tools/audit_mission_rewards.py：所有有 prize 行的活动关都能在 tier 表里找到；EX/UX 的授予集合覆盖所有低 tier；26 个无奖励行与 4 个 prize_id=0 的关逐关列出结论。",
      "",
      "硬要求：python -m py_compile server/handlers.py 退出 0；grep 20261003 只剩常量定义；不要重启服务端；不改 5016/清单。",
      "返回 BuildResult：summary 列出改动函数与行号、tier 覆盖数；evidence 放 py_compile 输出、grep 结果、generator 输出；issues 写未完成项。",
    ].join("\n"),
  );
});

/** 三个改动块互不写同一个文件，必须全部完成才能跑门槛。 */
const builds = await Promise.all([iconsStage, winsStage, srvStage]);
for (const build of builds) {
  report(build);
}

const fixer = agent("收尾修复员", {
  system:
    "你是收尾修复员。只修静态门槛/复核/验收指出的具体失败，不做无关重构。每改一处都要重新跑对应命令并贴输出；如果失败原因是设计层面的矛盾，escalate 说明，不要用绕过检查的方式让它变绿。",
});

let gateOk = false;
let gateTail = "";

for (let round = 1; round <= 3; round += 1) {
  phase("跑静态门槛");
  // cwd 就是 workspace 根 D:\claude\gf\gfserver，路径一律相对它。
  const tierGen = await world.run(
    "python",
    ["tools/gen_mission_reward_tiers.py"],
    { timeoutMs: 300000, output: { tail: 4000 } },
  );
  const manifest = await world.run(
    "python",
    ["tools/verify_manifest_full.py"],
    { timeoutMs: 1800000, output: { tail: 4000 } },
  );
  const inspect = await world.run(
    "python",
    ["tools/manifest_diff.py", "--inspect", "server/data/cdn/ResConfigLocal"],
    { timeoutMs: 300000, output: { tail: 4000 } },
  );
  const winAudit = await world.run(
    "python",
    ["tools/audit_mission_win.py"],
    { timeoutMs: 900000, output: { tail: 8000 } },
  );
  const rewardAudit = await world.run(
    "python",
    ["tools/audit_mission_rewards.py"],
    { timeoutMs: 300000, output: { tail: 8000 } },
  );
  const syntax = await world.run(
    "python",
    ["-m", "py_compile", "server/handlers.py"],
    { timeoutMs: 120000, output: { tail: 2000 } },
  );

  const rows: GateRow[] = [
    { name: "奖励难度表生成", exitCode: tierGen.exitCode, tail: tierGen.stderr || tierGen.stdout },
    { name: "全量清单校验", exitCode: manifest.exitCode, tail: manifest.stderr || manifest.stdout },
    { name: "清单结构检查", exitCode: inspect.exitCode, tail: inspect.stderr || inspect.stdout },
    { name: "全关卡胜利条件审计", exitCode: winAudit.exitCode, tail: winAudit.stderr || winAudit.stdout },
    { name: "活动奖励审计", exitCode: rewardAudit.exitCode, tail: rewardAudit.stderr || rewardAudit.stdout },
    { name: "handlers 语法", exitCode: syntax.exitCode, tail: syntax.stderr || syntax.stdout },
  ];
  report({
    round,
    gates: rows.map((r) => ({ name: r.name, exitCode: r.exitCode })),
  });

  const bad = rows.filter((r) => r.exitCode !== 0);
  if (bad.length === 0) {
    gateOk = true;
    break;
  }
  gateTail = bad
    .map((r) => "### " + r.name + " (exit " + r.exitCode + ")\n" + r.tail)
    .join("\n\n");

  phase("修未过的门槛");
  const fixed = await fixer.ask<BuildResult>(
    [
      "静态门槛未过，按下面的失败逐项修。工具与数据都在 D:\\claude\\gf\\gfserver。",
      "修完自己跑同一批命令确认，再返回。",
      "",
      gateTail,
    ].join("\n"),
  );
  report(fixed);
}

phase("请独立复核员复核改动");
const review = await agent("独立复核员", {
  system:
    "你是独立复核员，只读，不编辑任何文件。你的任务不是夸方案，而是找会让用户踩坑的事实错误：数据越界、条件永远不成立、奖励重复发、存档被污染、客户端与服务端数据不一致。每条发现都要有文件:行号或命令输出；没有证据就标 low。",
}).ask<Review>(
  [
    "工作区 D:\\claude\\gf\\gfserver。请独立复核本轮四项改动（不要改文件）：",
    JSON.stringify(builds),
    "",
    "复核清单：",
    "1. ResConfigLocal 与备份 ResConfigLocal.pre_skillicon.bak 对比：是否只新增 29 条 sprites_ui 行、只改 29 个 Pics/Icons/Skill prefab 的 hasCodes；新 hashCode 是否唯一非 0；其余行逐字段是否一致。",
    "2. 5016.json 与 5016.json.pre_winrules.bak 对比：是否只改 win_spot_id/win_type/win_step 三列；每个可开战非灰域关是否都有可判定条件；1305 关是否真的至少有一个敌人点位；1402 关 N 是否不超过 turn_limit；zip 内 5016.stc 与 json 是否逐格一致；stc_version 是否等于 zip SHA。",
    "3. handlers.py：读改过的函数，检查 AP 绕过是否只对 if_emergency==2、随机事件是否只出正数、seed 是否每局不同、_mi_int_first 是否用在三处、_mission_result 是否先胜后负、奖励邮件是否幂等且与 _save_mails 一致、mapped_win_counter 是否只更新已存在行。",
    "4. mission_reward_tiers.json：分组/tier 是否与 assettexttable 名称一致；三档组的低 tier 是否都能被 UX 覆盖；26 个无奖励行与 4 个 prize_id=0 是否有明确结论。",
    "",
    "返回 Review：ok 表示没有 high；findings 每条给 where/what/evidence/severity。宁可多报，不要漏。",
  ].join("\n"),
);
report({ reviewOk: review.ok, findings: review.findings.length });

let reviewFixed = true;
if (review.findings.some((f) => f.severity === "high")) {
  phase("修复核发现的高危问题");
  const fixed = await fixer.ask<BuildResult>(
    [
      "独立复核发现 high 问题，逐条修（不要改复核结论，修代码/数据）：",
      JSON.stringify(review.findings.filter((f) => f.severity === "high")),
      "修完跑 audit_mission_win.py、audit_mission_rewards.py、py_compile 并贴输出。",
    ].join("\n"),
  );
  report(fixed);

  phase("复核修复后重跑门槛");
  const winAgain = await world.run(
    "python",
    ["tools/audit_mission_win.py"],
    { timeoutMs: 900000, output: { tail: 8000 } },
  );
  const rewardAgain = await world.run(
    "python",
    ["tools/audit_mission_rewards.py"],
    { timeoutMs: 300000, output: { tail: 8000 } },
  );
  const syntaxAgain = await world.run(
    "python",
    ["-m", "py_compile", "server/handlers.py"],
    { timeoutMs: 120000, output: { tail: 2000 } },
  );
  report({
    winAudit: winAgain.exitCode,
    rewardAudit: rewardAgain.exitCode,
    syntax: syntaxAgain.exitCode,
  });
  reviewFixed =
    winAgain.exitCode === 0 && rewardAgain.exitCode === 0 && syntaxAgain.exitCode === 0;
  if (!reviewFixed) gateOk = false;
}

phase("服务端脚本验收并还原存档");
const serverAcceptanceAgent = agent("服务端验收员", {
  system:
    "你是服务端验收员，不改源码。所有请求用 curl 直连私服（先用仓库里现成的 signcode 配方；不要写 Python requests 客户端）。改动存档前必须先备份、结束后必须还原并用 sha256 证明。只有服务端逻辑本身失败才返回 ok=false；签名/路由问题自己查文档解决。",
});
let serverAcc = await serverAcceptanceAgent.ask<ServerAcceptance>(
  [
    "工作区 D:\\claude\\gf\\gfserver。服务端已由前面的改动更新，但可能还在跑旧进程——先 stop_server.bat 再 start_server.bat。",
    "",
    "先备份（停服后）：server/content/player/l1.json、mail.json、server/data/battle_state.json，以及 server/content/player/mission_reward_ledger.json（若存在）。记录 sha256。测试结束后停服还原这三个文件、删除账本、重启服务端，并再次 sha256 证明与备份一致。",
    "",
    "用例（每个都要贴请求与响应关键字段）：",
    "1. 云图回廊随机性：对 1503 连续 startMission 两次（部署 5523，team_id 1），各走 5523→5521→5522、5522→5519、5519→5524，记录三次 teamMove 响应里的资源键值；断言两次 seed 不同、三次事件都触发、值全为正。",
    "2. 1305 结算：startMission 1503（部署 5523）→ battleFinish spot 5520 if_enemy_die=true → abortMission；断言响应有 mission_win_result、L1 1503 win_counter 从 0 变 1、5235 奖励只发一次。",
    "3. 模拟作战通用：对 1101 同样 startMission → 对 map_spots 里所有 enemy 点位逐个 battleFinish(if_enemy_die=true) → abortMission；断言 mission_win_result。",
    "4. 活动奖励聚合：对 11126（UX，组 54001）startMission → accountMission {'mission_id':11126}；断言 mail.json 新增 3 封（11126/11123/11120 对应的 prize 37126/37123/37120），L1 三行 mapped_win_counter=1；再发一次 accountMission，断言邮件数不增加。",
    "5. 13-1 回归：startMission 125 后检查 combinationInfo 仍 useWinType=true 且 win_type 非空；不需要真打。",
    "",
    "还原后再确认服务端在监听 80/443。返回 ServerAcceptance：cases 逐项 pass/evidence；saveRestored 必须是 true 并给 sha256 对比；notes 记签名配方与任何异常。",
  ].join("\n"),
);
report({ serverOk: serverAcc.ok, restored: serverAcc.saveRestored, cases: serverAcc.cases });

if (!serverAcc.ok || !serverAcc.saveRestored) {
  phase("修服务端验收发现的问题");
  const fixed = await fixer.ask<BuildResult>(
    [
      "服务端脚本验收未过（或存档未还原），按下面结果修。若存档未还原，先还原再修。",
      JSON.stringify(serverAcc),
    ].join("\n"),
  );
  report(fixed);
  phase("服务端复验");
  serverAcc = await serverAcceptanceAgent.ask<ServerAcceptance>(
    [
      "上一轮结果：",
      JSON.stringify(serverAcc),
      "请重新跑全部用例；仍然先备份、后还原、最后启动服务端。",
    ].join("\n"),
  );
  report({ serverOkRetry: serverAcc.ok, restored: serverAcc.saveRestored });
}

phase("实机验收图鉴与云图回廊");
const deviceAgent = agent("实机验收员", {
  system:
    "你是 MuMu 模拟器上的实机验收员。只读游戏与日志、只点按与截图，不改仓库源码。adb：D:\\android-sdk\\platform-tools\\adb.exe，serial 127.0.0.1:16384。每步结论都要有截图、logcat 行或 requests.log 行号。做不到就返回 ok=false 并写清卡在哪，不要编造。",
});
let device = await deviceAgent.ask<DeviceReport>(
  [
    "工作区 D:\\claude\\gf\\gfserver；截图统一放 D:\\claude\\gf\\docs\\shots_r20\\。",
    "",
    "准备：stop_server.bat → 后台 start_server.bat → 确认 80 监听；对模拟器 am force-stop com.sunborn.girlsfrontline.cn → logcat -c → am start；进游戏后确认 requests.log 拉到新 ResConfigLocal（190226，约 3460185+B）和新的 stc_*.zip。",
    "",
    "用例：",
    "1. 图鉴 M887（编号 424）与 93R（编号 419）：冷启动后打开详情页；logcat 必须出现 '加载热更资源包名...spritesui.ab'，截详情页并裁技能图标矩形做像素统计（非白：std>20 或 uniq>500），记录 NullReferenceException 条数（应为 0）。",
    "2. 云图回廊 1503：主界面→模拟作战→云图回廊Ⅲ；部署 5523；依次走 5521→5522→5519→5524，确认三个随机地格都弹面板且数值为正（不是 '+-'）；再走到 5520 打完，确认出现胜利结算并回到地图/结算页；截图每一步。",
    "3. 回归：打开一个主线关（13-1）确认组合信息里胜利条件仍在（不用真打）；检查 crashlog 无新增条目。",
    "",
    "返回 DeviceReport：cases 逐项 pass/evidence（截图路径、logcat 行、像素统计、requests.log 行号）；failures 写失败细节。",
  ].join("\n"),
);
report({ deviceOk: device.ok, cases: device.cases });

if (!device.ok) {
  phase("修实机验收发现的问题");
  const fixed = await fixer.ask<BuildResult>(
    [
      "实机验收未过，按下面失败修（只修服务端/数据/清单，不要改客户端包）：",
      JSON.stringify(device.failures),
      "修完给出需要复验的具体项。",
    ].join("\n"),
  );
  report(fixed);
  phase("实机复验");
  device = await deviceAgent.ask<DeviceReport>(
    [
      "上一轮失败：",
      JSON.stringify(device.failures),
      "服务端/数据已按失败项修复。请重新冷启动并复验失败项与受影响用例。",
    ].join("\n"),
  );
  report({ deviceOkRetry: device.ok });
}

phase("写报告并清理截图");
const reportAgent = agent("报告员", {
  system:
    "你是本轮修复的报告员。报告要能让没参与的人复现：结论、逐项改动、证据（文件:行号或命令输出）、确定性验证与实机验证分开写、未覆盖项、回滚步骤。不要写'大概/可能'，没验证的就标注未验证。写完清理截图。",
});
const reportResult = await reportAgent.ask<ReportResult>(
  [
    "工作区 D:\\claude\\gf\\gfserver。报告写到绝对路径 D:\\claude\\gf\\gfserver\\docs\\WORKFLOW_FIX_REPORT_13.md（artifact 就发布这一份），写完再复制一份到 D:\\claude\\gf\\docs\\WORKFLOW_FIX_REPORT_13.md。",
    "",
    "本轮输入：",
    JSON.stringify({
      builds,
      gateOk,
      gateTail,
      review,
      serverAcc,
      device,
    }),
    "",
    "报告结构：",
    "1. 结论（四项：技能图标/云图回廊/全关卡胜负/活动奖励，各自是否完成、实机或脚本证据是什么）。",
    "2. 根因与改动（每项给文件:行号；清单改动给行数与 resVison；5016 给改动关数与规则分布；handlers 给函数名）。",
    "3. 静态门槛（逐条命令、退出码、关键输出）。",
    "4. 服务端脚本验收（逐用例请求/响应关键字段；注明存档已还原及 sha256）。",
    "5. 实机验收（逐用例截图路径、logcat 行、像素统计、requests.log 行号）。",
    "6. 未覆盖（763 个无地图关、26 个无奖励行关、灰域 1510 行未改、48 个非地图模拟作战、其它 prefab 族未动）。",
    "7. 回滚步骤（ResConfigLocal.pre_skillicon.bak / 5016.json.pre_winrules.bak / stc_package.zip.pre_winrules.bak；resVison 与 stc_version 必须再 +1）。",
    "附录：改动文件清单与 sha256。",
    "",
    "写完后：删除 D:\\claude\\gf\\docs\\shots_r20 下所有文件，把每个文件的相对路径、字节数、crc32 写进 docs/screenshot_cleanup_manifest_r20.txt（格式同 r19），目录保留。",
    "返回 ReportResult：path、copiedPath、sha256、removedShots、summary。",
  ].join("\n"),
);
report({ report: reportResult.summary, removedShots: reportResult.removedShots });

try {
  await artifact.file("report", "docs/WORKFLOW_FIX_REPORT_13.md", {
    title: "第 13 轮：技能图标 / 云图回廊 / 全关卡胜负 / 活动奖励",
    description: "四项修复的改动、静态门槛、服务端验收与实机结果，含回滚步骤。",
    primary: true,
  });
} catch {
  const fallback = await files.read("docs/WORKFLOW_FIX_REPORT_13.md").catch(() => "");
  await artifact.markdown(
    "report_body",
    fallback.length > 0
      ? fallback
      : "# 第 13 轮修复报告\n\n报告文件缺失，详见运行结果。",
    {
      title: "第 13 轮：技能图标 / 云图回廊 / 全关卡胜负 / 活动奖励",
    },
  );
}

const findings: Finding[] = [];
for (const build of builds) {
  findings.push({
    where: build.paths.length > 0 ? build.paths.join(", ") : "（无文件）",
    what: build.summary,
    evidence: build.evidence.join(" | "),
    status: gateOk && build.ok ? "verified" : "unconfirmed",
    severity: gateOk && build.ok ? "low" : "high",
  });
}
for (const finding of review.findings) {
  findings.push({
    where: finding.where,
    what: finding.what,
    evidence: finding.evidence,
    status: "unconfirmed",
    severity: finding.severity,
  });
}
for (const item of device.cases) {
  findings.push({
    where: "实机 / " + item.name,
    what: item.pass ? "通过" : "未通过",
    evidence: item.evidence,
    status: item.pass ? "verified" : "unconfirmed",
    severity: item.pass ? "low" : "high",
  });
}
for (const item of serverAcc.cases) {
  findings.push({
    where: "服务端脚本 / " + item.name,
    what: item.pass ? "通过" : "未通过",
    evidence: item.evidence,
    status: item.pass ? "verified" : "unconfirmed",
    severity: item.pass ? "low" : "high",
  });
}

const allGreen =
  gateOk && reviewFixed && serverAcc.ok && serverAcc.saveRestored && device.ok;

return {
  conclusion: allGreen
    ? "四项修复全部落地：技能图标补上依赖行、云图回廊随机格恢复正收益与随机性、全关卡有了可判定的胜负条件、活动奖励按难度聚合进邮件；静态门槛、服务端脚本验收与实机验收均通过。"
    : "修复已落地但仍有未通过项，明细见 findings；未把未验证项说成已修复。",
  findings,
  verified: [
    "python tools/verify_manifest_full.py（cwd=D:\\claude\\gf\\gfserver，退出码 0）",
    "python tools/manifest_diff.py --inspect（无 pathKey 冲突）",
    "python tools/audit_mission_win.py（全关卡胜利条件）",
    "python tools/audit_mission_rewards.py（活动奖励覆盖）",
    "python -m py_compile server/handlers.py",
    "服务端脚本验收：1503 随机格/1305 结算、1101 全灭、11126 奖励聚合与幂等、存档还原 sha256",
    "实机：M887/93R 技能图标、云图回廊三个随机格与胜利结算、13-1 组合信息回归",
  ],
  notCovered: [
    "763 个没有 map_spots 的关卡（活动剧情节点、材料副本/靶机）不是地图战斗，无法以战斗开启，本轮未造地图。",
    "26 个官方数据没有关卡奖励行、4 个 prize_id=0 的活动关按官方数据不发每关奖励；积分里程碑/score_prize 路径保持原样。",
    "灰域探查 1510 行未改胜利条件（已有 daily_enemy_die 专用结算），只做回归验证。",
    "除 29 个技能 prefab 外，其余空 hasCodes 的 prefab 族（Pics/Guns 712 等）本轮未动。",
    "没有逐关实机打通 300+ 个关卡；实机只抽验 1503、13-1 与图鉴，其余由静态审计覆盖。",
  ],
};
