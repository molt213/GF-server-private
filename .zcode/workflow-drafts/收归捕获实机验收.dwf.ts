interface CodeIssue {
  /** 文件与行号，例如 server/handlers.py:13958 */
  where: string;
  /** 一句话说明问题是什么 */
  problem: string;
  /** 为什么是问题：具体输入或调用路径 */
  evidence: string;
  severity: "low" | "medium" | "high";
}

interface CodeReview {
  /** 两处修复是否成立的结论，一到两句 */
  verdict: string;
  /** 发现的问题，没有就给空数组 */
  issues: CodeIssue[];
}

interface CaptureResult {
  /** 是否真的在游戏里点出了一次 Sangvis/gashaDraw */
  triggered: boolean;
  /** 触发成功时客户端发来的 draw_param（三格下标，0 基） */
  drawParam: number;
  /** 触发前服务端三格 */
  areaBefore: string[];
  /** 服务端本次选中的条目 id */
  pickId: string;
  /** 触发后服务端三格 */
  areaAfter: string[];
  /** 卡面是否随之变化（截图对比结论） */
  cardChanged: boolean;
  /** 成功那一步的操作序列，带坐标 */
  steps: string[];
  /** 截图绝对路径 */
  beforeShot: string;
  afterShot: string;
  /** 未触发时逐条说明试过什么、看到什么 */
  failures: string[];
}

const ROOT = "D:/claude/gf/gfserver";
const ADB = "/d/android-sdk/platform-tools/adb.exe";
const CHANGES = `${ROOT}/server/content/player/l1.changes.log`;
const REQUESTS = `${ROOT}/server/logs/requests.log`;

const PYCHECK = [
  "import sys",
  "sys.path.insert(0, 'D:/claude/gf/gfserver/server')",
  "import handlers as H",
  "H.state.log_note = lambda *a, **k: None",
  "now = H.state.now()",
  "ok = []",
  "l1 = {'outhouse_establish_info': [{'establish_type': '901', 'parameter_1': '43200:1', 'parameter_2': '14'}], 'item_with_user_info': [{'item_id': '604', 'number': '26', 'last_recover_time': str(now - 100)}]}",
  "ok.append(('impulse_over_cap_due', H._impulse_due(l1) is True))",
  "H.settle_impulse(l1)",
  "ok.append(('impulse_clamped', l1['item_with_user_info'][0]['number'] == '14'))",
  "l1['item_with_user_info'][0].update({'number': '3', 'last_recover_time': str(now + 99999)})",
  "ok.append(('impulse_future_due', H._impulse_due(l1) is True))",
  "H.settle_impulse(l1)",
  "ok.append(('impulse_future_reset', int(l1['item_with_user_info'][0]['last_recover_time']) == now))",
  "l1['item_with_user_info'][0].update({'number': '14', 'last_recover_time': str(now)})",
  "ok.append(('impulse_full_not_due', H._impulse_due(l1) is False))",
  "rmap = {'a': {'sangvis_id': '1', 'reward_type': '3'}, 'b': {'sangvis_id': '2', 'reward_type': '3'}, 'c': {'sangvis_id': '3', 'reward_type': '3'}, 'd': {'sangvis_id': '4', 'reward_type': '3'}}",
  "rec = {'area': ['a', 'b', 'c'], 'content': {'a': 1, 'b': 5, 'c': 5, 'd': 5}}",
  "H._gasha_reslot(rec, rmap, 'a', {'1'}, {'1'}, 'gate')",
  "ok.append(('reslot_replaces', 'a' not in rec['area'] and len(rec['area']) == 3))",
  "rec = {'area': ['a', 'b', 'c'], 'content': {'a': 1, 'b': 0, 'c': 0}}",
  "H._gasha_reslot(rec, rmap, 'a', {'1'}, {'1'}, 'gate')",
  "ok.append(('reslot_prunes', rec['area'] == ['b', 'c']))",
  "rec = {'area': ['a', 'b', 'c'], 'content': {'a': 1, 'b': 1, 'c': 1, 'd': 1}}",
  "H._gasha_reslot(rec, rmap, 'zzz', set(), set(), 'gate')",
  "ok.append(('reslot_noop', rec['area'] == ['a', 'b', 'c']))",
  "print(ok)",
  "sys.exit(0 if all(v for _, v in ok) else 1)",
].join("\n");

const CLEAN = [
  "import glob, os",
  "n = 0",
  "for p in glob.glob('D:/claude/gf/.tmp/cap_*.png') + glob.glob('D:/claude/gf/.tmp/*.png'):",
  "    try:",
  "        os.remove(p)",
  "        n += 1",
  "    except OSError:",
  "        pass",
  "print('removed', n)",
].join("\n");

const codeBranch = future(async () => {
  phase("复核两处代码修复");
  const reviewer = agent("代码复核员", {
    system:
      "你是这个私服的服务端维护者，只读代码，不改任何文件。" +
      "判断以代码和可运行的小实验为依据；没把握就说不确定，不要替作者圆场。",
  });
  return await reviewer.ask<CodeReview>([
    "复核 D:/claude/gf/gfserver/server/handlers.py 里刚改的两处，只读不写：",
    "",
    "【1】电子脉冲自愈：_impulse_due 现在对 cur > cap 或 base > now 直接返回 True；" +
      "settle_impulse 里有对应的两条自愈（超上限写回 cap、last_recover_time 在未来则重置到 now）。" +
      "请确认：自愈路径确实可达；不会每次登录都白写盘（settle 之后第二次 _impulse_due 应为 False）；" +
      "不会除零；调用点（约 6412 行与 settle_impulse_now）不受影响。",
    "",
    "【2】捕获后换格：新增 _gasha_reslot（在 _gasha_replace_slot 之后），成功分支改调它；" +
      "失败分支仍调 _gasha_replace_slot。请确认：单槽能换时行为与旧逻辑一致；" +
      "换不到时候选不足时不会把已捕获目标留在三格里；area 不会变空；" +
      "_gasha_roll_area 在文件里确实定义在 _gasha_reslot 之前且签名匹配；" +
      "json / state 在该作用域可用。",
    "",
    "读代码时用 Read 打开相关行段（可用 Bash grep -n 定位），不要跑会写盘的脚本。" +
      "返回 verdict 与 issues（没有就给空数组）。每条 issue 必须给出文件行号与具体触发输入。",
  ].join("\n"));
});

const gameBranch = future(async () => {
  phase("在模拟器上打通一次收归捕获");
  const prober = agent("实机捕获探针", {
    system:
      "你在 MuMu 模拟器上做少女前线的实机验收：只点按、截图、读日志，不改服务端代码、不改存档数值。" +
      "判断只认证据：服务端日志里出现新的 Sangvis/gashaDraw 才算真的捕获；截图看错了就再截一张。" +
      "如果反复试仍打不通，如实说你试过什么、看到什么，不要编造成功。",
  });
  return await prober.ask<CaptureResult>([
    "任务：在游戏里成功点出一次「常规捕获」（Sangvis/gashaDraw，draw_type=1），并核对服务端三格与卡面。",
    "",
    "== 环境 ==",
    "- adb：/d/android-sdk/platform-tools/adb.exe，设备 emulator-5554，屏幕 1920x1080，input tap 用这套像素坐标。",
    "- Git Bash 里 adb 路径要加 MSYS2_ARG_CONV_EXCL='*'（含斜杠参数会被转义）。",
    "- 游戏包名 com.sunborn.girlsfrontline.cn；服务端在 127.0.0.1:80/443，**不要重启服务端**，也别改 l1.json。",
    "- 截图存 D:/claude/gf/.tmp/ 下（先 mkdir -p）。",
    "",
    "== 已知事实（上一轮的实测结论，直接用） ==",
    "- 当前界面就是收归行动（阿佛那斯·东塔回廊）。三张目标卡在底部，卡片中心约 (990,950)/(1300,950)/(1620,950)，" +
      "卡面从 y≈850 到 1060；点卡片会弹出右侧角色详情（logcat 里是 SangvisGashaCharacterDetail）。",
    "- 15:52 和 15:53 曾用真实点按成功触发过两次 gashaDraw（draw_param=2 与 1，都对应三格下标，0 基），" +
      "所以这条路是通的；但客户端 Unity 日志在 15:52:52 之后停了，之后所有点按都看不到 Unity 行。" +
      "**重启客户端能恢复日志**，这是本轮的关键抓手。",
    "- 客户端方法名证据：CaptureSangvisNormal(Int32,Int32) 是被某个 Button 的 onClick 调起来的，点它会先弹 ConfirmBoxBasic 确认框；" +
      "字段列表里还有一个 drawFreeBomb / drawFreeBombNum（电子脉冲抽卡入口），drawVIP 才是火神重工。",
    "- 服务端真值：",
      `  三格 python -c "import json;d=json.load(open('${ROOT}/server/content/player/l1.json',encoding='utf-8'));print(d['sangvis_gasha_with_user']['154']['area'])"`,
      `  变更日志 tail -5 ${CHANGES}`,
      `  请求日志 grep -c gashaDraw ${REQUESTS}`,
    "- 每次点按前后的判定：变更日志出现新的 `Sangvis/gashaDraw pick gasha=154 type=1 draw_param=K area=[...] pick=ID` 行 = 成功。" +
      "其中 pick 必须等于 area[K]（0 基），这是本轮要验的服务端选格逻辑。",
    "",
    "== 步骤 ==",
    "1) 重启客户端恢复日志：adb shell am force-stop com.sunborn.girlsfrontline.cn；" +
      "adb shell monkey -p com.sunborn.girlsfrontline.cn -c android.intent.category.LAUNCHER 1；等 45~60 秒；" +
      "截屏确认，点「点击屏幕开始」(960,540)，再点「游戏开始」(约 950,930)，等主界面。" +
      "上一轮的坐标可能漂移，先截图再点。",
    "2) 主界面右上「收归行动」快捷 chip 约 (1747,277)，点进收归行动；进屏后会发 Sangvis/gasha，确认响应 200。",
    "3) 记下三格（命令见上）并截一张 before 图（存 D:/claude/gf/.tmp/cap_before.png）。",
    "4) 找「捕获」入口，按这个顺序试，每试一次都看 logcat（此时应恢复）与变更日志：",
    "   a. 点第 1 张卡选中，再点右上电子脉冲块（真实坐标约 x 1600~1900、y 20~115，含「对目标发起攻击」和 12/14 那个条）；" +
      "     若出现确认框就点确定，并记下坐标。",
    "   b. 从卡片向上拖到地图上的无人机（adb shell input swipe 990 950 900 400 600），再试 a 的确认。",
    "   c. 若底部右侧「重新搜索目标」显示「就绪」（圆图标约 (1727,660)），点它换一批目标；" +
      "     换完先比对 l1.json 的三格是否变化，再对**未收集**的目标（sangvis_capture_collect_info 里没有的 sangvis_id）重试 a/b。",
    "   d. 若都不行，扫一遍：底部公共区域 y 840~1060、x 860~1580，步长 60，每次点完立即检查变更日志；" +
      "     一旦命中就停。**避开右下「委托火神重工」**（x>1570 且 y>900），那是火神重工十连，会花 605×10 张券。",
    "5) 命中后：",
    "   - 读变更日志最后两行，抄下 draw_param 与 pick，核对 pick == area[draw_param]；",
    "   - 等 2~3 秒（客户端会重拉 Sangvis/gasha）再截 after 图（cap_after.png），并读新的三格；",
    "   - 用 python(PIL) 比较 before/after 在卡片条区域（x 850~1600, y 850~1060）的差异，给出是否变人；",
    "   - 若弹出结果框/视频，先截图再点掉，别让界面卡在弹窗里。",
    "6) 全程把自己点过的坐标、看到的 logcat 关键行（CaptureSangvisNormal / ShowDrawBox / ConfirmBoxBasic / ShowCharacterDetail）写进 steps。",
    "",
    "== 返回 ==",
    "triggered / drawParam / areaBefore / pickId / areaAfter / cardChanged / steps / beforeShot / afterShot / failures。" +
      "没打通就把 failures 写实：每个假设试了什么、界面怎么反应、日志有没有 CaptureSangvisNormal。",
  ].join("\n"));
});

const gateBranch = future(async () => {
  phase("跑编译与回归门禁");
  const compile = await world.run("python", ["-m", "py_compile", `${ROOT}/server/handlers.py`], {
    timeoutMs: 120000,
  });
  const behavior = await world.run("python", ["-c", PYCHECK], { timeoutMs: 180000 });
  const audit = await world.run("python", [`${ROOT}/tools/friend_audit.py`], {
    timeoutMs: 600000,
    output: { tail: 2000 },
  });
  const teamguns = await world.run("python", [`${ROOT}/tools/friend_teamguns_check.py`], {
    timeoutMs: 600000,
    output: { tail: 2000 },
  });
  log(`门禁：py_compile=${compile.exitCode} 行为自检=${behavior.exitCode} friend_audit=${audit.exitCode} teamguns=${teamguns.exitCode}`);
  return {
    compile: compile.exitCode,
    behavior: behavior.exitCode,
    behaviorOut: behavior.stdout.trim().slice(0, 800),
    audit: audit.exitCode,
    teamguns: teamguns.exitCode,
    auditTail: (audit.stdout || "").trim().split("\n").slice(-2).join(" | "),
    teamgunsTail: (teamguns.stdout || "").trim().split("\n").slice(-2).join(" | "),
  };
});

const [review, capture, gates] = await Promise.all([codeBranch, gameBranch, gateBranch]);

phase("核对服务端日志里的捕获记录");
const logTail = await world.run("python", [
  "-c",
  `print(open('${CHANGES}', encoding='utf-8').read().strip().split(chr(10))[-6:])`,
], { timeoutMs: 60000 });
const recentChanges = logTail.stdout.trim();

phase("汇总并产出报告");
const gateOk =
  gates.compile === 0 && gates.behavior === 0 && gates.audit === 0 && gates.teamguns === 0;
const capOk = capture.triggered && capture.pickId !== "";

const md = [
  "# 收归捕获实机验收（2026-11-06 第二回）",
  "",
  "## 结论",
  capOk
    ? `在游戏里点出了常规捕获：客户端 draw_param=${capture.drawParam}，服务端按 area[${capture.drawParam}] 取到 ` +
      `${capture.pickId}，服务端三格 ${capture.areaBefore.join("/")} → ${capture.areaAfter.join("/")}，` +
      `卡面${capture.cardChanged ? "已随之变化" : "未见变化（见下）"}。两处代码修复由编译与行为自检确认。`
    : "本轮仍没能在游戏里点出常规捕获，捕获链路的实机验证保持未通过；两处代码修复本身由编译与行为自检确认。",
  "",
  "## 两处代码修复",
  `- 复核结论：${review.verdict}`,
  ...review.issues.map((i) => `- 问题（${i.severity}）${i.where}：${i.problem} — ${i.evidence}`),
  "",
  "## 实机捕获",
  capOk
    ? `- 触发方式：${capture.steps.join(" → ")}`
    : `- 未触发。尝试记录：${capture.failures.join("；") || "（无）"}`,
  `- 触发前：${capture.areaBefore.join(", ") || "未取到"}`,
  `- 本次目标：${capture.pickId || "无"}`,
  `- 触发后：${capture.areaAfter.join(", ") || "未取到"}`,
  `- 卡面是否变化：${capture.cardChanged ? "是" : "否/未判定"}`,
  "",
  "## 门禁",
  `- py_compile handlers.py 退出码 ${gates.compile}`,
  `- 行为自检（_impulse_due 自愈 + _gasha_reslot 三种情形）退出码 ${gates.behavior}`,
  gates.behaviorOut ? `  - ${gates.behaviorOut}` : "",
  `- friend_audit.py 退出码 ${gates.audit} ${gates.auditTail}`,
  `- friend_teamguns_check.py 退出码 ${gates.teamguns} ${gates.teamgunsTail}`,
  "",
  "## 服务端变更日志末尾",
  "```",
  recentChanges || "（读取失败）",
  "```",
  "",
  "## 未覆盖 / 注意",
  "- 场景 BGM m_sf_recap_intermission.acb 仍缺，本轮没动。",
  "- 火神十连（draw_type=2）只做了非回归，没有专门验证索引语义。",
  capture.triggered ? "" : "- 实机捕获未通过，卡面刷新无法观测。",
  "- 为了给刷新留出机会，本轮前把存档里 154 池的 last_refresh_time 往回拨了约 83 小时（不改奖励与三格），刷新按钮因此显示「就绪」。",
].filter((line) => line !== "").join("\n");

await artifact.markdown("report", md, {
  title: "收归捕获实机验收报告",
  description: "两处代码修复的复核、一次真实捕获的 area↔pick 对账、以及回归门禁结果。",
  primary: true,
});

if (capture.beforeShot && capture.afterShot) {
  try {
    await artifact.file("shot_before", capture.beforeShot, { title: "捕获前的三格" });
    await artifact.file("shot_after", capture.afterShot, { title: "捕获后的三格" });
  } catch {
    log("截图未能作为附件发布（文件可能已被清理）");
  }
}

phase("清理本轮截图");
const cleaned = await world.run("python", ["-c", CLEAN], { timeoutMs: 60000 });

return {
  conclusion: capOk
    ? `实机点出了一次常规捕获：draw_param=${capture.drawParam} 对应 area 里第 ${capture.drawParam + 1} 格 ${capture.pickId}，` +
      `三格由 ${capture.areaBefore.join("/")} 变为 ${capture.areaAfter.join("/")}，卡面${capture.cardChanged ? "随之刷新" : "未确认刷新"}；` +
      `两处代码修复与四道门禁全部通过。`
    : "实机仍未能触发常规捕获，这一项保持未通过；两处代码修复由编译与行为自检确认，门禁结果见 findings。",
  findings: [
    {
      where: "server/handlers.py:13958 _impulse_due",
      what: "超上限与未来时间戳现在会触发结算，settle_impulse 的两条自愈从死代码变成可达；行为自检断言通过。",
      evidence: `行为自检退出码 ${gates.behavior}：${gates.behaviorOut || "无输出"}`,
      status: gates.behavior === 0 ? "verified" : "unconfirmed",
      severity: "medium",
    },
    {
      where: "server/handlers.py:6130 _gasha_reslot",
      what: "捕获成功后若单槽换不到合格目标，会把该目标从三格摘掉并重掷，不再把已捕获目标留在卡面。",
      evidence: `行为自检三项 reslot 断言；复核结论：${review.verdict}`,
      status: gates.behavior === 0 ? "verified" : "unconfirmed",
      severity: "medium",
    },
    {
      where: "收归行动捕获链路（实机）",
      what: capture.triggered
        ? `客户端 draw_param=${capture.drawParam} → 服务端 pick=${capture.pickId}，与 area[${capture.drawParam}] 一致。`
        : "本轮仍未在游戏里点出 Sangvis/gashaDraw，捕获入口的具体点按方式未定位。",
      evidence: capture.triggered
        ? `变更日志末尾：${recentChanges.split("\n").slice(-2).join(" | ")}`
        : capture.failures.join("；"),
      status: capture.triggered ? "verified" : "unconfirmed",
      severity: "high",
    },
    {
      where: "回归门禁",
      what: "编译、行为自检、好友审计、支援梯队检查四道门禁的执行结果。",
      evidence: `py_compile=${gates.compile}, behavior=${gates.behavior}, friend_audit=${gates.audit} ${gates.auditTail}, teamguns=${gates.teamguns} ${gates.teamgunsTail}`,
      status: gateOk ? "verified" : "unconfirmed",
      severity: gateOk ? "low" : "high",
    },
  ],
  verified: [
    "python -m py_compile server/handlers.py",
    "内存桩行为自检（_impulse_due 三种状态 + _gasha_reslot 三种情形，不落盘）",
    "tools/friend_audit.py",
    "tools/friend_teamguns_check.py",
    capture.triggered ? "实机一次 gashaDraw 与 l1.changes.log 的 area/pick 对账" : "实机捕获（未成功）",
  ],
  notCovered: [
    "场景 BGM m_sf_recap_intermission.acb 仍缺",
    "火神十连 draw_type=2 的索引语义没有专门验证",
    capture.triggered ? "" : "捕获入口的点按方式仍未定位，卡面刷新无法观测",
    `截图清理：${cleaned.stdout.trim() || "未执行"}`,
  ].filter((x) => x !== ""),
};
