interface FixReport {
  /** 一句话结论：这次到底修没修好。 */
  summary: string;
  /** 实机验证是否通过。 */
  ok: boolean;
  /** 改动的文件与端点。 */
  changed: string[];
  /** 实机证据：截图文件名 + requests.log / logcat / crashlog 原文关键行 + L1 数字。 */
  evidence: string[];
  /** 仍未解决的问题。 */
  open: string[];
}

interface PvReport {
  /** 是否实机复现出白块。 */
  reproduced: boolean;
  /** 复现路径：从主界面点到白块出现的每一步。 */
  route: string;
  /** logcat 里 shader/材质相关报错原文。 */
  logLines: string[];
  /** 判定到的最可疑 shader 名与所在包。 */
  shaderHints: string[];
  /** 实际做的修改。 */
  fixApplied: string[];
  /** 改完后是否实机确认白块消失。 */
  verified: boolean;
  /** 未解决项与原因。 */
  open: string[];
}

const ENV = [
  "【环境·铁律】",
  "1. 工作区根 = D:/claude/gf/gfserver。终端命令的 cwd 不一定在仓库根，涉及仓库文件一律写**绝对路径**（如 D:/claude/gf/gfserver/server/handlers.py），别用相对路径。",
  "2. 只用**设备内安卓本地服务端** APK com.gfserver.phone.debug（127.0.0.1:8080/8443）。严禁启动或使用 PC/宿主服务端（start_server.bat、宿主 80/443、10.0.2.2）——用户 2026-11-15 明确要求停用。",
  "3. 设备操作只用 adb，禁止桌面鼠标 / Computer Use / 窗口自动化。adb 绝对路径 D:/android-sdk/platform-tools/adb.exe，序列号 emulator-5554。bash 里先 export MSYS2_ARG_CONV_EXCL='*'。",
  "4. 设备数据目录 /sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/（handlers.py、gfserver.py、content/player/l1.json、logs/requests.log、logs/crashlog.txt）。客户端包名 com.sunborn.girlsfrontline.cn。",
  "5. adb pull 的本地目标必须写 Windows 风格 D:/claude/gf/gfserver/.tmp/xxx.json，写 /d/claude/... 会报 cannot create file。",
  "",
  "【重启服务端（改完 server/*.py 必做）】",
  "1) adb push 到设备 → adb shell chown u0_a52:ext_data_rw <文件>; adb shell chmod 660 <文件>；用 sha256sum 对比宿主与设备。",
  "2) adb shell am force-stop com.gfserver.phone.debug; sleep 4",
  "3) adb shell am start -n com.gfserver.phone.debug/com.gfserver.phone.MainActivity; sleep 8",
  "4) adb shell input tap 280 310（启动按钮）；sleep 9；adb shell \"netstat -ltn | grep -cE '8080|8443'\" 必须是 2。",
  "5) 若小于 2：旧实例端口未释放（App 的 SYSTEM LOG 会写「启动失败 ... SystemExit: 2」），再点一次 280 310 并复查；仍不行就再 force-stop 一次重来。",
  "【重启客户端登录】am force-stop com.sunborn.girlsfrontline.cn → monkey -p com.sunborn.girlsfrontline.cn -c android.intent.category.LAUNCHER 1 → sleep 26 → tap 960 540（点击屏幕开始）→ sleep 26 → tap 953 933（游戏开始）→ sleep 26 → 截图确认在主界面。",
  "",
  "【实机点按口径】",
  "· 截图：adb -s emulator-5554 exec-out screencap -p > .tmp/x.png。设备原生 1920x1080；Read 看图会被缩放，所以按钮坐标按「它在截图里的相对位置 × 1920 / 1080」换算，点完必须截图确认命中。",
  "· 已验证坐标：服务端「启动」(280,310)；「点击屏幕开始」(960,540)；「游戏开始」(953,933)；主界面「研发|工厂」(1700,470)；工厂左栏「装备制造」(140,760)、「妖精制造」(140,893)；人形页 SLOT01 开始 (640,780)；装备页 SLOT01 开始 (880,440)；制造输入页「开始制造」人形 (467,993)/装备 (348,985)；「立即完成」人形页 (820,993)/装备页 (820,383)；确认框「确定」(1115,713)；「领取全部」(380,1193)；返回箭头 (150,62)。",
  "",
  "【已定案的工厂契约（别重复调研）】",
  "· 【重要·不是通用做法】Equip/quickDevelop 已于 2026-11-15 19:35 **回归历史口径**（docs/M5_progress.md A4，2026-10-02 实机验证）：handler 直接 _collect_equip 出产物 + 回全量 _equip_result，_ensure_plain_ack 已撤。**禁止**再改回「明文 [] + 只结束计时 + 等自愈」——那条路会让客户端补发 finishDevelop，服务端状态一丢就落到「无产物」，只能靠塞随机装备 + 120s/slot 限流兜底，表现出来就是「测过一阵好、过一会儿又坏」。Gun/quickDevelop 目前仍是「明文 [] + 只结束计时」，人形链 2026-11-15 实机已通过，**暂时别动它**。另：docs/M5_progress.md §3 第 3 条把「程序运行错误! 请重新登录! #<base64>」定性为**客户端解析响应失败（缺键）**，修法是补齐响应键、不是回 []。**不许把「明文 [] + 只结束计时」套到任何新端点（尤其妖精）上**。",
  "· 妖精链历史定案（docs/re2/factory_research.md §6，2026-10-19 confirmed）：客户端字面量表里**没有 Fairy/quickDevelop**（只有 Gun/ 与 Equip/ 有），**不要新增该路由**；Fairy/develop 响应根是**数组**、元素含 info / fairy_with_user / special_fairy_quickinput；Fairy/finishDevelop 读 fairy_with_user + special_fairy_quickinput（meta 95210 的 Request 写 build_slot + if_quick）；Fairy/finishAllDevelop 回 fairy_with_user_add_list + cost_item3_num（meta 95214 的 Request 写 if_quick）。这三处当时判定「已正确」。",
  "· PV 白块历史定案（记忆 gf-returnback-activity，2026-11-13）：入口是主界面「重返基地」横幅 → PlayerReturnMain → PlayerReturnPVCtrl.StartPlayPV；已验证 shader 是**死路**——全 CDN 只剩 3 包 5 个 shader 缺 platform 5，与 AVG/回归无关；resourceavglanguage.ab 等 4 类包全部 platforms 含 5；`.ab` 里只有编译后 blob，没有源码也没有 Unity 2018.4 IL2CPP 重编译环境，所以**不要再做全 CDN shader 静态扫描**。要区分两种症状：logcat 出现「Desired shader compiler platform 5 is not available in shader blob」= 加载画面冻结（shader 崩溃）；画面能进但**视频区域是白块** = .usm/CRID 解码或播放链问题（PC 版 Return_PV.usm.bytes 60,619,968B、头 CRID、SHA1[:12]=CFCD535F8A63，可作为素材比对）。",
  "· Gun/finishAllDevelop（RequestGetAllDevelopGun meta 94916）读 gun_with_user_add_list（数组）并直接 .Count，再读 cost_item3_num（int）；缺键抛 InvalidOperationException。",
  "· Gun/finishDevelop（DevelopController::RequestFinishDevelopGunHandle meta 78473）读 gun_with_user_add（**单行字典**，含 gun_with_user_id/gun_id 字符串）；缺键抛「Instance of JsonData is not a dictionary」。",
  "· 人形链已实机通过：开工 → 立即完成 → 自动领取 → 新枪演出 + 卡片回「开始」。",
  "· Equip 全领（_equip_result）已有 equip_with_user_add_list / fairy_with_user_add_list / cost_item3_num / equip_with_user。",
  "· 装备链**已修好并验收**（2026-11-15，两轮实机 + 独立复核：AC1消音器 / PEQ-15 两次演出、卡片回「开始」、装备契约与快速契约各 −1、复点无弹窗、equip_with_user_info 412→414）。修法核心是服务端**失步自愈**：quickDevelop/finishDevelop 被指着名的槽在服务端无记录时（客户端槽位在建造而服务端状态丢了），限流 120s/slot 复活一件合法装备并走正常领取链。78521 的 Equip::.ctor 对 21 个键全无防护、get_Item 缺键必抛，所以响应绝不能缺键，也不能给无产物的空形状。**别再改装备链**。",
  "",
  "【反汇编工具】tools/ 下：findmethod.py <类型> [方法] → midx/meta；dis_one.py <meta> --max N → 单方法反汇编（到 4KB 页边界截断=该段被反作弊加密）；lit_slot.py --scan <meta> → 该方法读的 JSON 键名；lit_slot.py <槽地址> → 解字面量。**严禁**跑 keyscan.py 做百万地址全范围扫描——上一轮就是这样卡了 2 小时。",
  "",
  "【代码快照·硬规矩】任何一轮改 server/*.py **之前**，先复制成同目录 <name>.snap_<HHMM>.bak（例：server/handlers.py.snap_1935.bak）。handlers.py 是 1.46MB 单文件、没有 git，不留快照就没有回退点——2026-11-15 18:42 那次改动至今查不出改了什么，就是这个后果。snap 文件收尾时**不要删**。",
  "【L1 数据】设备端 content/player/l1.json 才是真源。手改前先 cp 备份（l1.json.bak_<用途>），改完 push 回去要 chown u0_a52:ext_data_rw + chmod 660。",
  "【临时文件】截图与临时 json 一律写到 .tmp/，收尾阶段统一清理。",
].join("\n");

artifact.board("stages", {
  title: "工厂与 PV 收尾进度",
  key: "stage",
  status: "state",
  columns: ["待做", "进行中", "通过", "失败"],
  cardTitle: "stage",
  detail: [{ field: "note", label: "摘要" }],
});

phase("验证装备快速制造已回归历史口径");
const equipFixer = agent("装备验证工程师", {
  system:
    "你是《少女前线》私服的客户端契约工程师。这一阶段的主任务是**验证**，不是重写：你直接上设备跑，用 requests.log / crashlog / L1 判断，只有验证失败才改代码，改就必须保持既定口径。只报告亲手跑出来的结果。\n" +
    "如果某个检查无法通过或指令自相矛盾，直接 escalate 说明，不要绕着走。\n" +
    ENV,
});
const equip = await equipFixer.ask<FixReport>(
  [
    "目标：确认「装备快速制造」在**当前实现**下已经干净。不要重写它。",
    "",
    "主 agent 刚做过的事（2026-11-15 19:35，已 push 到设备，sha256 71810d25…，服务端已重启）：",
    "· Equip/quickDevelop 从「回明文 [] + 只结束计时」**回归到历史口径**（docs/M5_progress.md A4，2026-10-02 实机验证）：handler 现在直接 _collect_equip(d, slot, True) 出产物，并回全量 _equip_result（equip_with_user_add_list / cost_item3_num / equip_with_user=单行 dict）。",
    "· 已撤掉 _ensure_plain_ack(\"Equip/quickDevelop\")。",
    "· 原因：旧写法会让客户端以为没造完而补发 finishDevelop，服务端状态一旦丢失就落到「无产物」，只能靠 _equip_rescue 塞随机装备 + 120s 限流兜底，表现为「测过一阵好、过一会儿又坏」。",
    "",
    "你要做的：",
    "1. 实机走一遍：工厂 → 装备制造 → SLOT01 开始 → 开始制造 → 立即完成 → 确定。截图确认卡片回到「开始」、出现新装备演出。",
    "2. **核心判据**：抓这一次的 requests.log 序列。若 Equip/quickDevelop 之后**还出现** Equip/finishDevelop，说明客户端仍在补发 → 记入报告并说明（回归不彻底）。若不再出现，这条链就干净了。",
    "3. 查设备端 logs/crashlog.txt：不得新增 Equip..ctor / RequestFinishDevelopEquipHandle 异常（先记 mtime 与字节数做基线）。",
    "4. 抽查 L1：develop_equip_act_info 为空、_equip_build_pending 为空、equip_with_user_info 条数 +1、item 3 −1。",
    "5. **只有 1–4 任一失败时才改代码**，且必须保持「quickDevelop 直接出产物 + 回全量对象」这个口径 —— **禁止**改回「明文 [] + 只结束计时 + 等自愈」。",
    "6. 改代码之前先把 D:/claude/gf/gfserver/server/handlers.py 复制成同目录的 handlers.py.snap_<HHMM>.bak 再改（上一轮最大的教训：不留快照就没法回退，18:42 那次改动至今查不出改了什么）。",
    "7. 报告：每步实机证据（requests.log 原文行、crashlog 尾部、截图文件名、L1 数字），ok=true 只在全部满足时。",
  ].join("\n"),
);
report({ stage: "装备快速制造", state: equip.ok ? "通过" : "失败", note: equip.summary }, "stages");

phase("确认服务端代码能编译");
const PY = "D:/claude/gf/gfserver/server/handlers.py";
const PY2 = "D:/claude/gf/gfserver/server/gfserver.py";
let compileGate = await world.run("python", ["-X", "utf8", "-m", "py_compile", PY, PY2]);
if (compileGate.exitCode !== 0) {
  await equipFixer.ask(
    `工作副本 py_compile 失败（退出码 ${compileGate.exitCode}）：\n${compileGate.stderr}\n只修语法/缩进类错误，别改逻辑、别动已经跑通的端点。修好再回报改了哪几行。`,
  );
  compileGate = await world.run("python", ["-X", "utf8", "-m", "py_compile", PY, PY2]);
}

phase("独立复核装备链");
const equipVerifier = agent("装备复核员", {
  system:
    "你是独立复核员：不写代码、不改任何文件，只做验证并如实报告。你没看过修复过程的推理，只看结果。\n" + ENV,
});
const equipCheck = await equipVerifier.ask<FixReport>(
  [
    "装备修复工程师声称已修好装备单件领取。请你独立复核，别信他的说法，自己跑：",
    "1. 确认设备端服务端在跑（netstat 两个端口）；不在就按流程启动。重启客户端登录。",
    "2. 工厂 → 装备制造 → SLOT01 开始 → 开始制造 → 立即完成 → 确定。截图确认：卡片回到「开始」、装备契约与快速契约各 −1。",
    "3. 再点一次原卡片位置，确认不弹任何错误框；logcat 里不得出现 NullReferenceException / InvalidOperationException / 「程序运行错误」。",
    "4. 抽查 L1：develop_equip_act_info 为空、equip_with_user_info 条数比修复前多。",
    "5. 报告 ok=true 只在全部满足时；否则 ok=false 并写清哪一条没过。",
  ].join("\n"),
);
report({ stage: "装备链复核", state: equipCheck.ok ? "通过" : "失败", note: equipCheck.summary }, "stages");

phase("跑工厂契约回归闸门");
const gateFixer = agent("契约回归工程师", {
  system:
    "你守工厂契约的回归闸门：先跑闸门、看证据，再判断是「代码回退」还是「自检脚本过时」，然后只改一边。不许两头都改，也不许为了变绿而放宽断言。\n" +
    ENV,
});
const gateRun = await world.run("python", ["-X", "utf8", "D:/claude/gf/gfserver/tools/_verify_factory_fix.py"], {
  output: { tail: 12000 },
});
const gateCheck = await gateFixer.ask<FixReport>(
  [
    "工厂契约离线自检 tools/_verify_factory_fix.py 不等绿。主 agent 2026-11-15 跑出来是：",
    "  [FAIL] 技能训练：到点结算只动 type==1 的行            got=(2, 0)  want=(1, 1)",
    "  [FAIL] 强化：5038 缺表时用回退表算（不再整单拒绝）     got=100     want=80",
    "  [FAIL] 强化：3★ 异种 → ceil(100×1.0×1×0.8) = 80      got=100     want=80",
    "  脚本在 _fairy_pool 上直接 TypeError: '<' not supported between 'int' and 'tuple'（handler 现在产 tuple，脚本期望 int）",
    "",
    `本轮闸门退出码 ${gateRun.exitCode}，输出尾部：\n${gateRun.stdout}\n${gateRun.stderr}`,
    "",
    "要求：",
    "1. 逐条判断是「代码回退」还是「脚本过时」。判据用历史文档，别看现在的代码反过来推：docs/re2/factory_research.md §5（强化公式 basic_equip_exp / equip_exp_rate / same_equip_exp_rate=3 / equipment_strengthen_ratio=0.8）、docs/M5_progress.md、记忆里的批次2 契约（eatEquip / adjust）。",
    "2. 若是代码回退：只把那一个函数改回文档口径，别顺带重构、别碰已经验过的端点（Gun/*、Equip/* 的制造链）。",
    "3. 若是脚本过时（确实是有意改的契约，比如 _fairy_pool 变成加权池）：改 tools/_verify_factory_fix.py 的期望值，并在报告里写清依据。",
    "4. 改完再跑一次闸门，目标 FAIL=0 且无 Traceback。",
    "5. 报告：每条 FAIL 的判定（回退 / 脚本过时）、改了哪几行、最终闸门输出尾部、还剩哪条没绿。",
  ].join("\n"),
);
report({ stage: "契约回归闸门", state: gateCheck.ok ? "通过" : "失败", note: gateCheck.summary }, "stages");

phase("跑通妖精制造链");
const fairyFixer = agent("妖精修复工程师", {
  system:
    "你是《少女前线》私服的客户端契约工程师，接手妖精制造链。你直接改代码、直接上设备验证，只报告亲手跑出来的结果；做不到就照实说。\n" +
    "如果某个检查无法通过或指令自相矛盾，直接 escalate 说明，不要绕着走。\n" +
    ENV,
});
const fairy = await fairyFixer.ask<FixReport>(
  [
    "目标：妖精制造链实机跑通，标准和人形链一致（开工 → 立即完成 → 领取，全程无异常、产物入包、卡片状态正确）。",
    "",
    "请按这个顺序做：",
    "1. 工厂左栏「妖精制造」，把三条流程逐个点过去：妖精制造（开始）、立即完成、单槽领取 / 领取全部。每一步都抓 requests.log、logcat、crashlog。",
    "2. 对崩溃的客户端方法做反汇编定键：RequestStartFairyDevelop(meta 95207)、RequestFairyDevelopFinish(meta 95210)、RequestGetAllDevelopFairy(meta 95214)。ENV 里的妖精历史定案（根是数组、元素含 info/fairy_with_user/special_fairy_quickinput 等）是 2026-10-19 confirmed 的，先按它核对现状，有分歧以本次反汇编为准并写清证据。",
    "3. **别照抄装备链的「明文 [] + 只结束计时」**：妖精在客户端没有 quickDevelop 路由（见 ENV）。若哪一步弹出「程序运行错误」，按 docs/M5_progress.md §3 第 3 条定性为**解析失败（缺键）**，去补齐响应键，不要用回 [] 绕过去。只有当反汇编能证明某调用点走 ConnectionController::CheckONE 时才登记 PLAIN_ACK，并在报告里给出 meta/VA。",
    "4. 每改一次：py_compile → push → 重启服务端 → 重启客户端 → 实机复跑同一条流程。",
    "5. 报告：改了哪些端点、每步实机证据（截图 + 日志原文 + L1 数字）、妖精是否入包、契约扣减是否正确、还有哪条没通。",
  ].join("\n"),
);
report({ stage: "妖精制造链", state: fairy.ok ? "通过" : "失败", note: fairy.summary }, "stages");

phase("独立复核妖精链");
const fairyVerifier = agent("妖精复核员", {
  system:
    "你是独立复核员：不写代码、不改任何文件，只做验证并如实报告。\n" + ENV,
});
const fairyCheck = await fairyVerifier.ask<FixReport>(
  [
    "妖精修复工程师声称已打通妖精制造链。请独立复核，自己实机跑，不要引用他的结论：",
    "1. 重启客户端登录（服务端已在跑就不用重启服务端）。",
    "2. 工厂 → 妖精制造：开工一次 → 立即完成 → 确定 → 观察产物与卡片；再走一次「领取全部」。",
    "3. logcat 不得出现 InvalidOperationException / NullReferenceException / InvalidCastException / 「程序运行错误」。",
    "4. 抽查 L1：develop_fairy_act_info 的写入形状、fairy_with_user_info（或对应的妖精表）条数、item 3 扣减。",
    "5. 报告 ok=true 只在全部满足时；否则 ok=false 并写清哪一条没过。",
  ].join("\n"),
);
report({ stage: "妖精链复核", state: fairyCheck.ok ? "通过" : "失败", note: fairyCheck.summary }, "stages");

phase("实机复现 PV 白块并取证");
const pvScout = agent("PV 取证员", {
  system:
    "你是实机取证员：这一阶段**只观察、只记录、不改任何文件**。结论必须有截图 + logcat 原文支撑。\n" + ENV,
});
const pvRepro = await pvScout.ask<PvReport>(
  [
    "目标：实机复现「PV 白块」并把证据钉死。",
    "",
    "入口线索：主界面右上「重返基地」横幅 / 回归活动（Returnback）里的 PV，也可能是活动页的电视/PV 播放。先看主界面和活动页，找到能播 PV 的入口再进。",
    "",
    "步骤：",
    "0. 先读 ENV 的 PV 历史定案：shader 的静态路线已经证死（全 CDN 只剩 3 包 5 个 shader 缺 platform 5、与 AVG/回归无关；`.ab` 只有编译后 blob，没有源码也没有重编译环境）。**不要再做全 CDN shader 扫描**，先用 logcat 把两种症状分开：加载画面永久冻结 = shader blob 不兼容；能进但视频区域白 = .usm/CRID 解码或播放链。",
    "1. 进 PV 之前先 adb logcat -c；进入后截图 + adb logcat -d 抓全文。",
    "2. 抓这些关键字：shader、material、glsl、compile、CreateShader、not supported、GLES、NullReference、Exception、anime。",
    "3. 记录：白块出现在哪一屏/哪一段、logcat 原文（原样抄，不要改写）、涉及哪个包与 shader 名（如 assetshader / assetparticlesother / SharpShader/sfx/*）。",
    "4. 如果根本不是 shader 问题（比如纹理缺失、UI 空白、视频解码失败），如实判定并给证据，不要硬套 shader。",
    "5. 这一阶段不要改任何东西。报告填 route（复现路径）、reproduced、logLines（原文）、shaderHints。",
  ].join("\n"),
);
report(
  {
    stage: "PV 复现取证",
    state: pvRepro.reproduced ? "通过" : "失败",
    note: pvRepro.reproduced ? "已复现并抓到日志" : "未能复现：" + pvRepro.route,
  },
  "stages",
);

phase("修好 PV 的白块");
const pvFixer = agent("PV 修复工程师", {
  system:
    "你是《少女前线》私服的资源/着色器工程师。改包前先备份，改完必须实机验收；做不到就照实说卡在哪。\n" +
    "如果某个检查无法通过或指令自相矛盾，直接 escalate 说明，不要绕着走。\n" +
    ENV,
});
const pvFix = await pvFixer.ask<PvReport>(
  [
    "目标：修掉取证阶段确认的 PV 白块，并实机验收。",
    "",
    `取证结论：复现=${pvRepro.reproduced}；路径=${pvRepro.route}；可疑 shader=${JSON.stringify(pvRepro.shaderHints)}；日志原文=${JSON.stringify(pvRepro.logLines)}`,
    "",
    "背景：历史结论认为 assetshader.ab 的 SharpShader/sfx/all 与 SharpShader/sfx/mask、assetparticlesother.ab 的 Particles/Standard Surface 没有 GLES(platforms=5) 变体；但静态判断曾被证伪过，所以以取证阶段的 logcat 为准。",
    "",
    "可用工具：tools/scan_pc_shaders.py（判定 typetree platforms 缺 5）、tools/patch_bundle_shader.py（换 shader blob）、tools/verify_manifest_full.py（清单校验）。改包后必须同步清单（fileHash 大写、resVison+1），否则客户端不会重新下载。",
    "",
    "验收：改完重启客户端，按同一条路径进 PV，截图确认白块消失，logcat 无 shader 报错。",
    "如果本轮确认修不完（例如需要从 PC 包移植 shader 源码、或需要真编译），如实写 verified=false，并在 open 里写清卡点和下一步，不要把没验证的说成通过。",
  ].join("\n"),
);
report(
  {
    stage: "PV 修复",
    state: pvFix.verified ? "通过" : "失败",
    note: pvFix.fixApplied.join("；") || pvFix.open.join("；"),
  },
  "stages",
);

phase("终检与收尾清理");
const janitor = agent("收尾员", {
  system:
    "你是收尾员：只做核对与清理，不改业务代码，不擅自删业务数据。\n" + ENV,
});
const final = await janitor.ask<FixReport>(
  [
    "目标：终检 + 收尾清理。",
    "",
    "1. 核对：宿主 server/handlers.py、server/gfserver.py 与设备端同名文件的 sha256 是否一致；不一致就说明哪边新、并以设备端为准记录下来。",
    "2. 设备端冒烟：重启客户端登录 → 工厂 → 人形/装备/妖精各点一次「开始制造」并「立即完成」，确认全程无错误弹窗，logcat 无 Exception。",
    "3. 清理：删掉 .tmp/ 下本轮产生的截图与临时 json（先记文件名与字节数当证据）；删设备端 content/player/l1.json.pre_single_test 这类临时备份；logs/ 保留。",
    "4. 报告：最终状态矩阵（人形/装备/妖精/PV 各一条）、所有仍未解决项、以及清理掉了哪些文件。",
  ].join("\n"),
);
report({ stage: "终检与清理", state: final.ok ? "通过" : "失败", note: final.summary }, "stages");

const rows = [
  { stage: "装备单件领取", ok: equip.ok, summary: equip.summary, open: equip.open },
  { stage: "装备链复核", ok: equipCheck.ok, summary: equipCheck.summary, open: equipCheck.open },
  { stage: "妖精制造链", ok: fairy.ok, summary: fairy.summary, open: fairy.open },
  { stage: "妖精链复核", ok: fairyCheck.ok, summary: fairyCheck.summary, open: fairyCheck.open },
  { stage: "PV 复现取证", ok: pvRepro.reproduced, summary: pvRepro.route, open: pvRepro.open },
  { stage: "PV 修复", ok: pvFix.verified, summary: pvFix.fixApplied.join("；"), open: pvFix.open },
  { stage: "终检与清理", ok: final.ok, summary: final.summary, open: final.open },
];
const allOpen = rows.reduce<string[]>((acc, r) => acc.concat(r.open || []), []);
const md = [
  "# 工厂与 PV 收尾报告",
  "",
  "| 阶段 | 结果 | 摘要 |",
  "| --- | --- | --- |",
  ...rows.map((r) => `| ${r.stage} | ${r.ok ? "通过" : "未通过"} | ${String(r.summary || "").replace(/\|/g, "/").slice(0, 200)} |`),
  "",
  "## 未解决项",
  "",
  ...(allOpen.length ? allOpen.map((x) => `- ${x}`) : ["- 无"]),
].join("\n");
await artifact.markdown("report", md, {
  title: "工厂与 PV 收尾报告",
  description: "装备单件领取、妖精制造链、PV 白块的最终状态与证据。",
  primary: true,
});

return {
  conclusion:
    rows.map((r) => `${r.stage}：${r.ok ? "通过" : "未通过"}`).join("；") + "。",
  findings: rows.map((r) => ({
    where: r.stage,
    what: r.summary,
    evidence: JSON.stringify(
      equip.evidence.concat(
        equipCheck.evidence,
        fairy.evidence,
        fairyCheck.evidence,
        pvRepro.logLines,
        pvFix.fixApplied,
        final.evidence,
      ),
    ).slice(0, 800),
    status: r.ok ? "verified" : "unconfirmed",
    severity: r.ok ? "low" : "high",
  })),
  verified: rows.filter((r) => r.ok).map((r) => r.stage + "：实机验收通过"),
  notCovered: allOpen.length ? allOpen : ["无"],
};
