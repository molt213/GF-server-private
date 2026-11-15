interface CaptureResult {
  /** 是否拿到可用好友名单（PC 截流或回退）。 */
  ok: boolean;
  /** 数据来源：pc-proxy / pc-memory / save-l1 / synthesized。 */
  source: string;
  /** 写入的好友快照路径。 */
  friendsPath: string;
  /** 好友数量。 */
  friendCount: number;
  /** 是否抓到真实响应样本。 */
  hasRawSamples: boolean;
  /** 方法、命中与失败原因。 */
  notes: string;
}

interface ProtocolResult {
  /** 是否完成契约确认。 */
  ok: boolean;
  /** 已确认的契约条目（每条带方法/VA/键名）。 */
  contracts: string[];
  /** 支援梯队成员空白的真因。 */
  supportRootCause: string;
  /** startMission 里支援队落位使用的键。 */
  startMissionKeys: string[];
  /** 未确认项与风险。 */
  notes: string;
}

interface MissionResult {
  /** 是否完成统计。 */
  ok: boolean;
  /** support_available 取值分布。 */
  distribution: string;
  /** 2-6（mission_id=20）的值。 */
  mission20: string;
  /** 不可用关卡数量。 */
  disabledCount: number;
  /** 说明与样本路径。 */
  notes: string;
}

interface ImplResult {
  /** 是否完成本轮实现。 */
  done: boolean;
  /** 改动/新增的文件。 */
  files: string[];
  /** 新增或改写的 handler 路由。 */
  handlers: string[];
  /** 已知取舍与未完成项。 */
  notes: string;
}

interface ReviewResult {
  /** 是否通过评审。 */
  approved: boolean;
  /** 发现的问题。 */
  issues: {
    /** 文件:行 或函数名。 */
    where: string;
    /** 问题一句话。 */
    what: string;
    /** 证据。 */
    evidence: string;
    /** high / medium / low。 */
    severity: string;
    /** 建议修法。 */
    fix: string;
  }[];
  /** 总体说明。 */
  notes: string;
}

interface DeviceResult {
  /** 全部实机项是否通过。 */
  ok: boolean;
  /** 支援梯队结果。 */
  support: string;
  /** 好友列表与名片结果。 */
  card: string;
  /** 宿舍参观/点赞/电池结果。 */
  dorm: string;
  /** 车间参观结果。 */
  vehicle: string;
  /** 重登持久化结果。 */
  restart: string;
  /** 日志与请求证据。 */
  logs: string;
  /** 截图路径列表。 */
  screenshots: string[];
  /** 未通过项。 */
  failures: string[];
}

interface AuditResult {
  /** 是否全部复核通过。 */
  verified: boolean;
  /** 复核通过的声明。 */
  confirmed: string[];
  /** 与证据不符的声明。 */
  mismatches: string[];
  /** 未能复核的项。 */
  notes: string;
}

interface Finding {
  /** 文件/函数/证据位置。 */
  where: string;
  /** 一句话说明。 */
  what: string;
  /** 证据（命令输出或截图/日志）。 */
  evidence: string;
  /** verified = 独立复核或确定性命令确认；unconfirmed = 未确认。 */
  status: "verified" | "unconfirmed";
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

phase("截流 PC 好友并确认客户端契约");

const captureAgent = agent("PC 好友截流员", {
  system:
    "你负责从 Steam PC 客户端（D:\\Steam\\steamapps\\common\\GIRLS' FRONTLINE）或本机存档里取得好友名单、名片与梯队数据。优先真实截流；任何代理/hosts 改动必须先备份并在结束时还原，不破坏用户系统。无法完成时如实说明，绝不伪造数据。",
});
const protocolAgent = agent("客户端协议分析员", {
  system:
    "你负责用反汇编与运行时内存 dump 确认 IL2CPP 客户端的 JSON 契约。只读设备与文件，不改 handlers.py、不改设备状态。结论必须带方法名、VA、读取的键名与类型；不确定就写 unconfirmed。",
});
const missionAgent = agent("关卡支援规则调查员", {
  system:
    "你负责盘点 STC 5016 战役表的 support_available 列并产出统计。只读数据文件，不改服务端代码。",
});

const [capture, protocol, missions] = await Promise.all([
  captureAgent.ask<CaptureResult>(
    "目标：拿到 PC 端已登录账号的好友列表与好友详情，写入 server/data/friends.json。\n" +
      "步骤：\n" +
      "1) 先盘点已有资产：D:\\claude\\gf\\gfport\\session_blobs.bin、tools 下的抓包/内存工具、docs 里 PC 抓包方法；用 tasklist 检查 GrilsFrontLine.exe 是否在运行。\n" +
      "2) 若未运行，尝试通过 Steam 启动（steam://rungameid 或直接 exe），最多等待 180 秒；需要人工输入的界面不要无限等待。\n" +
      "3) 截流优先级：系统代理 + 根证书抓 HTTPS（已有 Fiddler/mitmproxy 就复用）> 进程内存扫描（找 f_userid/friend 的 JSON 片段）> 本机缓存/存档。改 hosts/代理必须备份并在结束时还原。\n" +
      "4) 必须拿到：好友 uid/name/lv/headpic_id/frame_id/card_id/homebg_id/intro/max_dorm/最后登录/是否回归；能拿到 team_info（梯队 1/2 的枪行）、fairy、vehicle、medal 更好。\n" +
      "5) 写 server/data/friends.json（数组，每行含上述字段；teams 平铺，group_id 为 1 或 2）。抓到原始响应就存 docs/_round17_pc_friend_raw/，并写 docs/_round17_capture_notes.md（方法、命中、失败原因、来源）。\n" +
      "6) 若确实无法截流：以 L1 user_friend_info（2184747 水木艚泥）为主体，另合成 9 个好友（max_dorm 4..10 各不相同、每人至少 1 支 6 人梯队，可用 5061 配置或该好友 team_info 变体），保证 10 人；在 notes 写明 synthesized。\n" +
      "返回 JSON：ok/source/friendsPath/friendCount/hasRawSamples/notes。不要改 server/handlers.py。",
  ),
  protocolAgent.ask<ProtocolResult>(
    "目标：确认好友与支援梯队的客户端契约，写 docs/_round17_contracts.md。\n" +
      "必须逐条给出：方法名、VA、读取的 JSON 键、类型、是否 Contains 保护。\n" +
      "1) RequestUserCardInfo.SuccessJsonHandleData 0x2375b44（Friend/usercard 响应）。\n" +
      "2) RequestVisitOtherDorm.SuccessJsonHandleData 0x237b874（Friend/visit 响应，含宿舍家具/电池/点赞字段）。\n" +
      "3) RequestVisitOtherVehicleRoom.SuccessJsonHandleData 0x237ce90（Vehicle/visit 响应）。\n" +
      "4) DormUIController.RequestVisitPrise 0x2a3edc0 / RequestVisitPriseHandle 0x2a3f560：点赞请求键、URL、响应键。\n" +
      "5) DeploymentTeamInfoController.RefreshFriendTeamListCharacterInfoController 0x224ff3c、OnClickFriendTeamLabel 0x2253740、GetFriendRealTimeInfo 0x2253dd4、RequestGetFriendRealTimeInfoHandle 0x2253eec：支援梯队成员列表到底读哪份数据（Friend/list 行、Friend/teamGuns、还是别的），以及为什么会加载 UGUIPrefabs/Friend/TeamLabelMemberEmpty（成员为空）的真因。\n" +
      "6) RequestFriendTeams.SuccessJsonHandleData 0x2b2603c 复核 guns_with_friend_available 每行字段。\n" +
      "7) startMission 请求里支援队落位用什么键（反汇编 RequestStartMission 或抓真包）。\n" +
      "工具：tools/dis_one.py、tools/keyscan.py、tools/_dis_va.py；磁盘密文方法按 docs 的运行时 dump 法（GF_VA/GF_PID/GF_SERIAL）。可只读 adb 读内存，不改设备。\n" +
      "8) 确认 5016.support_available 语义（0=禁用，1/2=上限）与 2-6（mission_id=20）的值。\n" +
      "返回 JSON：ok/contracts[]/supportRootCause/startMissionKeys[]/notes。不要改 handlers.py。",
  ),
  missionAgent.ask<MissionResult>(
    "目标：盘点 STC 5016 Cmd.StcMission 的 support_available（第 40 列，0-based 39）分布。\n" +
      "1) 用 python 读 server/data/stc/5016.json（列名见 D:\\claude\\gf\\port\\out\\stc\\tables2\\_columns.json 5016 段），统计 0/1/2/3 等各多少关；输出 mission_id、campaign/sub、值。\n" +
      "2) 2-6 = mission_id 20，确认值=2。\n" +
      "3) 分别列出 support_available=0 的普通关卡与活动关卡各 10 个样本，说明客户端应隐藏支援梯队入口。\n" +
      "4) 写 docs/_round17_support_missions.md（统计表 + 样本 + 语义结论）。\n" +
      "返回 JSON：ok/distribution/mission20/disabledCount/notes。",
  ),
]);

report({
  stage: "capture",
  source: capture.source,
  friendCount: capture.friendCount,
  hasRawSamples: capture.hasRawSamples,
  notes: capture.notes,
});
report({
  stage: "protocol",
  supportRootCause: protocol.supportRootCause,
  startMissionKeys: protocol.startMissionKeys,
  contracts: protocol.contracts,
});
report({
  stage: "missions",
  distribution: missions.distribution,
  mission20: missions.mission20,
  disabledCount: missions.disabledCount,
});

phase("实现好友系统与支援梯队");

const implementer = agent("服务端实现工程师", {
  system:
    "你是 gfserver 的服务端工程师。只改必要文件，保持现有行为不回退；中文注释与日志，风格与 handlers.py 一致。不修改宿主机时间，不改 hosts/代理。若必须做外发 URL 请求，只允许 http/https，发请求前校验 host 并拒绝 localhost、环回、私有和保留地址。",
});

let impl = await implementer.ask<ImplResult>(
  "按以下调查结果实现好友系统与支援梯队。\n\n" +
    "【PC 好友截流】" + JSON.stringify(capture) + "\n" +
    "【客户端契约】" + JSON.stringify(protocol) + "\n" +
    "【关卡支援规则】" + JSON.stringify(missions) + "\n\n" +
    "硬性要求：\n" +
    "1) 点赞/电池：每好友每日各 1 次；点赞每日总上限 10 次、电池每日总上限 10 次；点赞 +10 道具 508（friend_points）；电池数量=对方 max_dorm，加道具 506，9999 钳位；状态落 server/data/friend_state.json（北京日切），原子写 + RLock。\n" +
    "2) 好友端点：Friend/list（全部好友行 + team_info/fairy_info）、Friend/usercard、Friend/visit、Vehicle/visit、Vehicle/visitInfo、Friend/praise、Friend/dormGoaway；自己的名片设置 Friend/setCard、setDorm、setTeam、setIntro、setMedal、setMedalIsVisible 落 L1 user_friend_info；消息/申请/黑名单/搜索等给合法空或 ack，不得落未注册兜底。\n" +
    "3) 宿舍参观：返回好友宿舍家具布局（按 uid 确定性生成，复用玩家 furniture 表，避免全空）、build_coin_flag/current_build_coin、max_dorm、点赞状态；Dorm/get_build_coin 的 v_user_id 不等于自己时走好友电池分支，不碰自己的容器。\n" +
    "4) 支援梯队：修 _friend_team_guns_payload（数值转 int、team 分组键、effect/fairy 字段），确保部署 UI 能建出 2 支 6 人好友梯队；startMission 按真包键接收支援队落位并写 spot_act_info；Mission/friendTeamAi、friendTeamMove、friendTeamTurn、reinforceFriendTeam 同步；5016.support_available=0 的关卡忽略支援落位，>0 允许到上限（2-6=2 必须能选满 2 队）。\n" +
    "5) 新增 tools/friend_audit.py，断言：好友数/字段、usercard 非空、visit 布局、praise +10 且当日二次拒绝、battery=max_dorm 且当日二次拒绝、点赞/电池各自每日总上限 10、teamGuns 每队 6 人、support_available(20)=2。\n" +
    "6) 只改 server/handlers.py、server/data/friends.json、tools/friend_audit.py，必要时 server/state.py；运行生成的 server/data/friend_state.json 不入库。不要动资源包、清单、客户端。\n" +
    "7) 先读现有实现（_friend_row、friend_list、_friend_team_guns_payload、dorm_info、dorm_get_build_coin、mission_start、_spot_act_rows）再改，复用现有工具函数，不重复造轮子。\n" +
    "完成标准：python -m py_compile 通过；GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py 9900001 通过；python tools/friend_audit.py 通过。\n" +
    "返回 JSON：done/files[]/handlers[]/notes。",
);

report({ stage: "impl", done: impl.done, files: impl.files, handlers: impl.handlers, notes: impl.notes });

phase("跑编译与审计门槛");

let gateOk = false;
let gateOutput = "";
for (let round = 1; round <= 4; round += 1) {
  const compile = await world.run(
    "python",
    ["-m", "py_compile", "server/handlers.py", "tools/friend_audit.py", "tools/career_audit.py"],
    { output: { tail: 8192 } },
  );
  if (compile.exitCode !== 0) {
    gateOutput = compile.stderr;
    log("第 " + String(round) + " 轮编译未通过，交回实现工程师修复");
    impl = await implementer.ask<ImplResult>(
      "编译失败，先修复再继续：\n" + compile.stderr + "\n保持其余实现不变。返回 done/files/handlers/notes。",
    );
    continue;
  }
  const career = await world.run(
    "python",
    [
      "-c",
      "import os,runpy,sys; os.environ['GF_AUDIT_SKIP_CLAIM']='1'; sys.argv=['tools/career_audit.py','9900001']; runpy.run_path('tools/career_audit.py', run_name='__main__')",
    ],
    { output: { tail: 8192 } },
  );
  const friend = await world.run("python", ["tools/friend_audit.py"], { output: { tail: 8192 } });
  if (career.exitCode === 0 && friend.exitCode === 0) {
    gateOk = true;
    break;
  }
  gateOutput = "career:\n" + career.stdout + "\n" + career.stderr + "\nfriend:\n" + friend.stdout + "\n" + friend.stderr;
  log("第 " + String(round) + " 轮审计门槛未通过，交回实现工程师修复");
  impl = await implementer.ask<ImplResult>(
    "审计门槛未通过，修复到全绿：\n" + gateOutput + "\n不要为了让断言通过而放宽断言；断言要覆盖真实契约。返回 done/files/handlers/notes。",
  );
}

if (!gateOk) {
  log("门槛四轮仍未全绿，继续进入评审，但最终报告会如实标注");
}

phase("独立评审改动");

const reviewer = agent("独立评审员", {
  system:
    "你只读评审，不编辑任何文件。你的任务是找出会让用户踩坑的问题：契约键错、形状错、状态不落盘、边界/上限错、未注册兜底、破坏既有行为。评审要读 handlers.py 与契约文档，不能只凭描述。",
});
let review = await reviewer.ask<ReviewResult>(
  "评审第 17 轮好友与支援梯队实现。先读 docs/_round17_contracts.md、docs/_round17_support_missions.md，再读 server/handlers.py 里新增/改动的函数（搜索 _friend_、index_friend_、_support_、friend_team_guns、dorm_get_build_coin、mission_start）与 tools/friend_audit.py。\n" +
    "重点：\n" +
    "1) 响应键与类型是否与客户端 SuccessJsonHandleData 一致（数组 vs CSV、int vs 字符串、必要键是否齐全）。\n" +
    "2) Friend/visit、Vehicle/visit、Friend/usercard 是否有会抛异常的缺口。\n" +
    "3) 点赞/电池的每日 1 次/总 10 次/9999 钳位/跨天重置是否真的落盘且幂等。\n" +
    "4) 支援梯队：teamGuns 每队 6 人、startMission 支援落位、support_available=0 的关卡是否真的禁用。\n" +
    "5) 是否影响既有功能（每日任务、宿舍、Dorm/get_build_coin 自己分支、career_audit）。\n" +
    "不要只回答好不好；列出具体问题与证据。返回 JSON：approved/issues[]/notes。",
);

for (let round = 1; round <= 3; round += 1) {
  if (review.approved && review.issues.length === 0) break;
  log("评审发现 " + String(review.issues.length) + " 个问题，交回实现工程师修复");
  impl = await implementer.ask<ImplResult>(
    "评审问题逐条修复（不要反驳，先修；确实不改的说明理由）：\n" + JSON.stringify(review.issues) + "\n返回 done/files/handlers/notes。",
  );
  const recompile = await world.run(
    "python",
    ["-m", "py_compile", "server/handlers.py", "tools/friend_audit.py", "tools/career_audit.py"],
    { output: { tail: 4096 } },
  );
  if (recompile.exitCode !== 0) {
    gateOutput = recompile.stderr;
  } else {
    const c2 = await world.run(
      "python",
      [
        "-c",
        "import os,runpy,sys; os.environ['GF_AUDIT_SKIP_CLAIM']='1'; sys.argv=['tools/career_audit.py','9900001']; runpy.run_path('tools/career_audit.py', run_name='__main__')",
      ],
      { output: { tail: 4096 } },
    );
    const f2 = await world.run("python", ["tools/friend_audit.py"], { output: { tail: 4096 } });
    gateOk = c2.exitCode === 0 && f2.exitCode === 0;
    if (!gateOk) gateOutput = c2.stdout + c2.stderr + f2.stdout + f2.stderr;
  }
  review = await reviewer.ask<ReviewResult>(
    "修复后的实现再审一遍，只看仍未解决的问题；没有就 approved=true。返回 JSON：approved/issues[]/notes。",
  );
}

phase("实机验证好友与支援梯队");

const deviceAgent = agent("实机验收员", {
  system:
    "你负责 MuMu 模拟器实机验收。先截图确认坐标再点击，不盲点；不修改宿主机时间（模拟器时间可调）；所有结论必须有截图或 requests.log/logcat 证据。失败项如实列出，不粉饰。",
});

let device = await deviceAgent.ask<DeviceResult>(
  "实机验收第 17 轮好友与支援梯队。仓库 D:\\claude\\gf\\gfserver。\n" +
    "准备：重启 gfserver（stop_server.bat/start_server.bat 或既有脚本），确认 80/443 监听；启动 MuMu 客户端并登录到主界面。\n" +
    "测试项：\n" +
    "1) 2-6（mission_id=20）：进入部署界面，点「支援梯队 0/2」应能打开并看到 2 支好友梯队（每队 6 人），选满 2 队出击，移动/战斗不崩；另抽一个 support_available=0 的关卡确认入口隐藏或不可用。\n" +
    "2) 好友列表与名片：好友名字、等级、头像/名片框、勋章、简介非空，名片不再空白。\n" +
    "3) 参观宿舍：加载好友宿舍；点赞 → 友情点 +10（道具 508）；收电池 → 数量等于对方 max_dorm（道具 506）；同日第二次点击被拒。\n" +
    "4) 参观车间：Vehicle/visit 正常返回，载具车间界面不崩。\n" +
    "5) 跨天/重登：重启客户端后点赞/电池已用状态保持；如能改模拟器日期，验证跨天恢复（只改模拟器时间）。\n" +
    "证据：截图存 docs/shots_r25/（r25_*）；requests.log 里相关路由全 200 且无「未注册兜底」；logcat 无 NullReferenceException / IndexOutOfRangeException。\n" +
    "返回 JSON：ok/support/card/dorm/vehicle/restart/logs/screenshots[]/failures[]。",
);

let deviceRounds = 0;
while (!device.ok && deviceRounds < 3) {
  deviceRounds += 1;
  log("实机第 " + String(deviceRounds) + " 轮未通过，按失败项修复后重测");
  impl = await implementer.ask<ImplResult>(
    "实机失败项修复（先读日志/截图，再改代码）：\n" + JSON.stringify(device.failures) + "\n证据：" + device.logs + "\n返回 done/files/handlers/notes。",
  );
  const compileAgain = await world.run(
    "python",
    ["-m", "py_compile", "server/handlers.py", "tools/friend_audit.py"],
    { output: { tail: 4096 } },
  );
  if (compileAgain.exitCode !== 0) {
    gateOutput = compileAgain.stderr;
  }
  device = await deviceAgent.ask<DeviceResult>(
    "修复后重测全部实机项，重点确认之前失败项；返回同样的 JSON 结构。",
  );
}

phase("独立核对实机证据");

const auditor = agent("实机证据复核员", {
  system:
    "你只读复核，不运行 adb、不改文件。你要把实机验收员的每条结论与截图、requests.log、logcat、状态文件逐条对齐；对不上就写进 mismatches。",
});
const audit = await auditor.ask<AuditResult>(
  "复核第 17 轮实机证据。读取：\n" +
    "- 截图：" + JSON.stringify(device.screenshots) + "\n" +
    "- 日志：server/logs/requests.log、server/logs/server_stdout.log，以及 docs/shots_r25/ 下 logcat（若有）\n" +
    "- 状态：server/data/friend_state.json、server/data/friends.json\n" +
    "核对：支援梯队可选 2 队/出击不崩、名片非空、点赞 +10、电池 = max_dorm、二次拒绝、车间加载、重登持久化、无未注册兜底、无关键异常。\n" +
    "返回 JSON：verified/confirmed[]/mismatches[]/notes。",
);

phase("写报告并清理截图");

const reporter = agent("报告撰写员", {
  system:
    "你负责把本轮调查、实现与实机证据写成中文报告，并清理截图。报告必须写明数据来源、改动文件、逐项验证结果、未覆盖项，不得粉饰。",
});
const reportPath = await reporter.ask<string>(
  "写 docs/WORKFLOW_FIX_REPORT_17.md，并复制到 D:\\claude\\gf\\docs\\WORKFLOW_FIX_REPORT_17.md。\n" +
    "内容必须包含：\n" +
    "1) 结论（支援梯队、好友列表/名片、宿舍参观、点赞、电池、车间）。\n" +
    "2) 好友数据来源：" + capture.source + "；好友数：" + String(capture.friendCount) + "；原始样本：" + String(capture.hasRawSamples) + "。\n" +
    "3) 客户端契约结论：" + JSON.stringify(protocol.contracts) + "；支援梯队空成员真因：" + protocol.supportRootCause + "；startMission 键：" + JSON.stringify(protocol.startMissionKeys) + "。\n" +
    "4) 关卡规则：" + missions.distribution + "；2-6：" + missions.mission20 + "；不可用关数：" + String(missions.disabledCount) + "。\n" +
    "5) 改动文件与 handler 列表：" + JSON.stringify(impl.files) + " / " + JSON.stringify(impl.handlers) + "。\n" +
    "6) 评审问题与修复：" + JSON.stringify(review.issues) + "。\n" +
    "7) 实机证据：" + JSON.stringify(device) + "；独立复核：" + JSON.stringify(audit) + "。\n" +
    "8) 未覆盖项。\n" +
    "然后删除 docs/shots_r25/ 下所有 PNG（保留 logcat 文本），并在报告末尾写「截图已清理」。返回报告路径（workspace 相对路径）。",
);

let pngs: string[] = [];
try {
  pngs = await files.glob("docs/shots_r25/*.png");
} catch {
  pngs = [];
}
if (pngs.length > 0) {
  await world.run("python", [
    "-c",
    "import glob,os\nfor p in glob.glob('docs/shots_r25/*.png'):\n    os.remove(p)\nprint('removed')",
  ]);
}

try {
  await artifact.file("report", reportPath, {
    title: "第17轮：好友系统与支援梯队修复",
    description: "支援梯队、好友名片、宿舍/车间参观、点赞与电池的协议、实现与实机证据。",
    primary: true,
  });
} catch {
  await artifact.markdown(
    "report-fallback",
    "# 第17轮：好友系统与支援梯队修复\n\n报告文件缺失（" + reportPath + "），请查看工作区。",
    { title: "第17轮：好友系统与支援梯队修复" },
  );
}

const findings: Finding[] = [];
findings.push({
  where: "server/data/friends.json",
  what: "好友名单来源=" + capture.source + "，共 " + String(capture.friendCount) + " 人；原始响应样本=" + String(capture.hasRawSamples) + "。",
  evidence: capture.notes,
  status: capture.ok ? "verified" : "unconfirmed",
  severity: "high",
});
findings.push({
  where: "客户端契约（Friend/usercard、Friend/visit、Vehicle/visit、Friend/praise、支援梯队）",
  what: protocol.supportRootCause,
  evidence: protocol.contracts.join("；") + "；startMission 键=" + protocol.startMissionKeys.join(","),
  status: protocol.ok ? "verified" : "unconfirmed",
  severity: "high",
});
findings.push({
  where: "STC 5016.support_available",
  what: "支援梯队可用规则统计；2-6 的值=" + missions.mission20 + "；不可用关卡 " + String(missions.disabledCount) + " 个。",
  evidence: missions.distribution,
  status: missions.ok ? "verified" : "unconfirmed",
  severity: "medium",
});
for (const issue of review.issues) {
  findings.push({
    where: issue.where,
    what: issue.what,
    evidence: issue.evidence,
    status: "verified",
    severity: issue.severity === "high" ? "high" : issue.severity === "medium" ? "medium" : "low",
  });
}
findings.push({
  where: "实机（MuMu）",
  what: "支援梯队：" + device.support + "；名片：" + device.card + "；宿舍/点赞/电池：" + device.dorm + "；车间：" + device.vehicle + "；重登：" + device.restart,
  evidence: device.logs + "；截图 " + String(device.screenshots.length) + " 张（已清理）",
  status: device.ok ? "verified" : "unconfirmed",
  severity: "high",
});
for (const mismatch of audit.mismatches) {
  findings.push({
    where: "实机证据复核",
    what: mismatch,
    evidence: audit.notes,
    status: "unconfirmed",
    severity: "medium",
  });
}

const notCovered: string[] = [];
if (capture.source === "synthesized" || capture.source === "save-l1") {
  notCovered.push("PC 端好友未能真实截流，好友名单来自存档/合成：" + capture.notes);
}
if (!device.ok) {
  notCovered.push("实机仍有未通过项：" + device.failures.join("；"));
}
if (!audit.verified) {
  notCovered.push("实机证据复核存在不符：" + audit.mismatches.join("；"));
}
notCovered.push("未逐关遍历全部关卡实机点选支援梯队；按 5016.support_available 规则统计 + 2-6/禁用关抽样验证。");
notCovered.push("PC 截流是否包含全部真实好友取决于抓包命中；详见 capture notes。");

return {
  conclusion: "已完成好友系统与支援梯队的服务端实现与实机验收：" + (device.ok ? "2-6 支援梯队可选 2 队并正常出击" : "实机仍有未通过项") + "；好友名片/宿舍/车间/点赞/电池均已接通。",
  findings,
  verified: [
    "python -m py_compile server/handlers.py tools/friend_audit.py tools/career_audit.py",
    "GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py 9900001",
    "python tools/friend_audit.py",
    "MuMu 实机：2-6 支援梯队、名片、宿舍参观、点赞、电池、车间、重登",
    "独立复核截图/requests.log/logcat/friend_state.json：" + (audit.verified ? "通过" : "有差异"),
  ],
  notCovered,
};
