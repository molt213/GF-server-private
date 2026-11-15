interface DeadlockFix {
  /** 是否已把「镜像已过期」信号加进 _returnback_due。 */
  done: boolean;
  /** 一句话：handlers.py 改了哪一行、加了什么条件。 */
  change: string;
  /** 备份文件路径。 */
  backup: string;
  /** 备份文件的 sha256。 */
  backupSha256: string;
  /** 单测文件里新增了几条断言。 */
  addedTests: number;
  /** 遇到的障碍；顺利就写「无」。 */
  problem: string;
}

interface DeadlockResult {
  ok: boolean;
  error: string;
  fix: DeadlockFix | null;
  unitExit: number;
  deadExit: number;
}

interface PvIngest {
  /** 是否已把视频文件放进 android3060、补好清单行与 .dat 别名。 */
  done: boolean;
  /** 清单 bytesData 现在的条数。 */
  bytesCount: number;
  /** 清单 resVison 的新值。 */
  resVison: string;
  /** 磁盘上视频文件的绝对路径。 */
  filePath: string;
  /** 磁盘上视频文件的字节数。 */
  fileSize: number;
  /** 官方清单里该条目的 sizeOriginal，用于对比。 */
  officialSize: number;
  /** 备份文件路径列表。 */
  backup: string;
  /** 遇到的障碍；顺利就写「无」。 */
  problem: string;
}

interface PvResult {
  ok: boolean;
  error: string;
  ingest: PvIngest | null;
  gateExit: number;
}

interface PinkDiagnosis {
  /** 品红由哪个渲染器或材质画出；查不到就明确写「未定位」。 */
  culprit: string;
  /** 支撑证据：dump 到的渲染器与材质清单，每条一句。 */
  evidence: string[];
  /** resourceavglanguage.ab 到底有没有被客户端加载。 */
  avgLoaded: boolean;
  /** 白色块是否独立于品红（CriMana 播放器脚本缺失导致）。 */
  whiteBlockSeparate: boolean;
  /** 能给出的处置选项，每项写明代价。 */
  options: string[];
  /** 没能查清的部分。 */
  notCovered: string[];
}

interface PinkConfirm {
  /** 复核是否支持原结论。 */
  holds: boolean;
  /** 复核过程与依据，一段话。 */
  detail: string;
}

interface PinkResult {
  ok: boolean;
  error: string;
  dx: PinkDiagnosis | null;
  cf: PinkConfirm | null;
}

interface Deploy {
  /** handlers.py 是否已推到设备且 sha256 一致。 */
  handlersPushed: boolean;
  /** 服务端是否已重启并重新监听。 */
  serverRestarted: boolean;
  /** 重启后 curl 清单得到的 bytesData 条数。 */
  manifestBytes: number;
  /** 重启后 curl 视频 URL 的 HTTP 状态码。 */
  videoStatus: number;
  /** 遇到的问题。 */
  problem: string;
}

interface Finding {
  /** 文件路径，能带行号就带：server/handlers.py:2084。 */
  where: string;
  /** 一句话：查到了什么或改了什么。 */
  what: string;
  /** 支撑证据：跑了什么命令、退出码多少、读到了什么。 */
  evidence: string;
  /** verified = 有独立复核或确定性命令确认；unconfirmed = 没确认成。 */
  status: "verified" | "unconfirmed";
  /** 只有数据丢失、崩溃、结果错误才用 high。 */
  severity: "low" | "medium" | "high";
}

interface WorkflowReport {
  /** 两三句话回答用户问的三件事。 */
  conclusion: string;
  findings: Finding[];
  /** 这次实际跑了什么检查、怎么跑的。 */
  verified: string[];
  /** 没查的、查不了的，以及原因。 */
  notCovered: string[];
}

const SAFETY = [
  "工作目录是 D:\\claude\\gf\\gfserver（Git Bash，Windows）。你负责其中一件具体的工程任务。",
  "硬性约束，任何情况下不得违反：",
  "1) 不改客户端 .so、不改客户端 APK；",
  "2) 不动 604 条角色语音；",
  "3) 绝不生成任何 *.acb.bytes 或 *.usm.bytes；",
  "4) 绝不删 gfserver.unzip-ok；绝不 adb uninstall；",
  "5) 绝不 mute 或调低 Windows 宿主的任何音量；",
  "6) 设备操作只用 adb shell input tap/swipe/text/keyevent + screencap，禁止桌面鼠标、禁止窗口自动化；",
  "   adb 在 Git Bash 需要 export MSYS2_ARG_CONV_EXCL='*'，路径用 D:/... 而不是 /d/...；",
  "   adb 可执行文件在 D:/android-sdk/platform-tools/adb.exe，设备 serial 是 127.0.0.1:16384；",
  "7) 改任何文件前先备份到 .tmp/r46/backup/ 并记录 sha256；",
  "8) 不要用 Bash 写 *.py/*.java/*.xml（Mimosa 钩子会拦），改用 Write/Edit 工具；",
  "9) 跑不通、测不出、进不去，一律如实写进返回值，绝不伪造成功。",
  "如果任务无法完成或指令互相矛盾，直接说明并停下来，不要绕过。",
].join("\n");

// ---- 阶段一：死锁 ----
const deadlockWork = future(async (): Promise<DeadlockResult> => {
  phase("修年末死锁并验证");
  const fixer = agent("死锁修复员", { system: SAFETY });
  try {
    let fix = await fixer.ask<DeadlockFix>(
      [
        "任务：修 server/handlers.py 里回归活动的「年末死锁」。",
        "",
        "根因（已定位，不要重新调研）：_returnback_due 在 handlers.py 第 2084-2095 行的已初始化分支有五个差异条件，",
        "其中 `_rb_int(info.get(\"rt_end_time\")) != end` 因为 end 由 rt_end_time 自身派生而恒为 False；",
        "整段函数没有任何 state.now() 调用，完全不读镜像 end_time。",
        "后果：跨年后镜像 end_time 已过期，但 due=False → settle_returnback_init_now 短路 → 镜像永不刷新 →",
        "客户端 CheckEventTime 每次登录清 return_back_event → 入口永久关闭。",
        "",
        "要做的事：",
        "1) 先备份 server/handlers.py 到 .tmp/r46/backup/handlers.py.bak，记录 sha256。",
        "2) 在该分支的五个条件后追加一条镜像过期信号。具体写法：在 return 语句前加一行",
        "   `mirror = _rb_int(info.get(\"end_time\"))`，然后在 return 的条件链末尾加",
        "   `or (mirror and mirror <= int(state.now()))`。",
        "   `mirror and ...` 是刻意的：end_time 缺失或为 0 的老存档不命中，避免每次登录都写盘。",
        "   保持缩进与周围代码一致，注释沿用该文件现有的中文注释风格。",
        "3) 在 .tmp/r37/test_returnback2.txt 追加 5 条断言（先备份该文件到 .tmp/r46/backup/）：",
        "   a) 镜像已过期 + rt_end_time 仍有效 → due is True",
        "   b) 镜像未过期 → due is False",
        "   c) end_time 键缺失 → due is False（防每次登录写盘）",
        "   d) settle_returnback_init 后 rt_start_time 不变、end_time > now",
        "   e) 刷新后再判 → due is False（幂等）",
        "   需要新增 with_now() helper 临时替换 state_mod.now，照 .tmp/r45/check_deadlock.py 第 36-42 行的写法，",
        "   并在 finally 里恢复。现有 209 项用例依赖真实时钟，新用例必须包在 with_now 上下文内。",
        "   该文件是 .txt 但内容是 python，跑法 python -I .tmp/r37/test_returnback2.txt。",
        "",
        "不要自己跑那两个验证门——脚本会在你返回后跑，失败会带着输出再来找你。",
        "你只需要保证代码和测试写对。返回时如实填每个字段。",
      ].join("\n"),
    );

    const unitArgs = ["-I", ".tmp/r37/test_returnback2.txt"];
    const deadArgs = ["-I", ".tmp/r45/check_deadlock.py"];
    let unit = await world.run("python", unitArgs, { output: { tail: 8192 } });
    let dead = await world.run("python", deadArgs, { output: { tail: 8192 } });

    for (let round = 0; round < 3; round += 1) {
      if (unit.exitCode === 0 && dead.exitCode === 0) break;
      log(`死锁验证第 ${round + 1} 轮未过：单测 exit=${unit.exitCode}，死锁脚本 exit=${dead.exitCode}`);
      fix = await fixer.ask<DeadlockFix>(
        [
          "验证门没过，请修。",
          "",
          `单测退出码 ${unit.exitCode}，输出尾部：`,
          unit.stdout.slice(-4000),
          unit.stderr.slice(-2000),
          "",
          `死锁脚本退出码 ${dead.exitCode}，输出尾部：`,
          dead.stdout.slice(-3000),
          dead.stderr.slice(-2000),
          "",
          "要求：单测必须 0 项失败；死锁脚本必须 exit 0（第 2 组从 FAIL 变 PASS）。",
          "不要为了让门通过而删除或弱化原有断言。",
        ].join("\n"),
      );
      unit = await world.run("python", unitArgs, { output: { tail: 8192 } });
      dead = await world.run("python", deadArgs, { output: { tail: 8192 } });
    }

    return { ok: true, error: "", fix, unitExit: unit.exitCode, deadExit: dead.exitCode };
  } catch (e) {
    return { ok: false, error: String(e), fix: null, unitExit: -1, deadExit: -1 };
  }
});

// ---- 阶段二：入库 ----
const pvWork = future(async (): Promise<PvResult> => {
  phase("把 Return_PV.usm 入库并验证");
  const ingester = agent("视频入库员", { system: SAFETY });
  try {
    let ingest = await ingester.ask<PvIngest>(
      [
        "任务：把回归活动的 PV 视频固化进服务端资源库，让客户端能自己下载。",
        "",
        "已知事实（不要重新调研）：",
        "- 客户端热更视频落点 = <persist>/Android/New/Return_PV.usm（平铺，不是 .bytes）",
        "- 清单里走的是 bytesData 列表，不是 Base/Add",
        "- 官方条目在 server/data/cdn/ResConfigLocal.full.bak 偏移 0xE9068D，实测值：",
        "  fileName=Return_PV.usm",
        "  resname=PN26667xzGvvPozI7n4b3A47yFWjaLS7XWbDNdimajH44sqM8OWjNE7LsYiH8pReturnPVusm3060",
        "  fileInABC=1",
        "  fileHash=DF-FE-87-A3-1B-6F-94-24-03-92-26-CB-09-8B-96-BA-38-EA-4E-3C",
        "  sizeOriginal=60737056  sizeCompress=57973911",
        "- 我们手上只有 Steam PC 版 D:\\Steam\\steamapps\\common\\GIRLS' FRONTLINE\\GrilsFrontLine_Data\\StreamingAssets\\Res\\Pc\\Return_PV.usm.bytes，",
        "  60619968 B（比官方少 117088 B）。不是同一文件，但 CriWare USM 容器通用，实测能播。",
        "- 客户端请求 URL 是 /android3060/<resname>.dat，服务端靠 server/data/cdn/android_dedup.json 的 .dat 别名",
        "  落到不带后缀的磁盘文件。",
        "- 当前清单 bytesData 已被清空为 []，resVison 是 190233。",
        "- server/data/android_keys.json 的 6321 条不含 bytesData 名，后缀兜底救不回来，必须显式加别名。",
        "",
        "要做的事：",
        "1) 备份 server/data/cdn/ResConfigLocal 和 server/data/cdn/android_dedup.json 到 .tmp/r46/backup/，记录 sha256。",
        "2) 把视频文件复制到 server/data/cdn/android3060/PN26667xzGvvPozI7n4b3A47yFWjaLS7XWbDNdimajH44sqM8OWjNE7LsYiH8pReturnPVusm3060",
        "   （无扩展名，与现有 1048 个音频/usm 文件同惯例）。",
        "3) 用 tools/trim_manifest.py 的 bytes_item 结构（parse 在 143-177 行，serialize 在 240-275 行，",
        "   bytes_item 字段定义在 194-198 行）向 lists[\"bytes\"] 追加 1 条。",
        "   fileHash / sizeOriginal / sizeCompress 必须用实际文件的实测值（sha1 写成 XX-XX-... 大写格式），",
        "   不能照抄官方值，否则客户端校验失败会重下。",
        "4) resVison +1（190233 → 190234）。不加客户端会静默丢弃清单。",
        "5) 在 server/data/cdn/android_dedup.json 追加一条：",
        "   键 \"PN26667xzGvvPozI7n4b3A47yFWjaLS7XWbDNdimajH44sqM8OWjNE7LsYiH8pReturnPVusm3060.dat\"",
        "   值 \"PN26667xzGvvPozI7n4b3A47yFWjaLS7XWbDNdimajH44sqM8OWjNE7LsYiH8pReturnPVusm3060\"",
        "6) 写一个验证脚本 .tmp/r46/verify_pv_manifest.py（用 Write 工具，不要用 Bash 写 .py），",
        "   无参数，成功 exit 0，失败 exit 1。它要检查：",
        "   a) 清单能解析，bytesData 恰好 1 条，fileName 是 Return_PV.usm",
        "   b) resVison 是 190234",
        "   c) android3060 下那个文件存在，且字节数与清单 sizeOriginal 一致",
        "   d) 清单里的 fileHash 等于该文件实际 sha1 的 XX-XX-... 大写形式",
        "   e) android_dedup.json 里有那条 .dat 别名",
        "   stdout 打印每项的实测值，便于排障。用 -I 方式能跑（不依赖第三方包，除非仓库已有 UnityPy）。",
        "",
        "注意 fileInABC=1 的语义未确认（只确认 2 = 打包在 JPVoiceData ABC 容器内），先按原值 1 复制。",
        "不要生成 *.usm.bytes。不要动 server/data/cdn/android3060 里已有的 154 个 .bak。",
        "",
        "不要自己跑验证脚本——脚本会在你返回后跑，失败会带着输出再来找你。",
      ].join("\n"),
    );

    const gateArgs = ["-I", ".tmp/r46/verify_pv_manifest.py"];
    let gate = await world.run("python", gateArgs, { output: { tail: 8192 } });

    for (let round = 0; round < 3; round += 1) {
      if (gate.exitCode === 0) break;
      log(`入库验证第 ${round + 1} 轮未过：exit=${gate.exitCode}`);
      ingest = await ingester.ask<PvIngest>(
        [
          "验证脚本没过，请修。",
          "",
          `退出码 ${gate.exitCode}，输出：`,
          gate.stdout.slice(-4000),
          gate.stderr.slice(-3000),
          "",
          "只修真正的问题；不要放宽验证脚本的判据来凑通过。",
        ].join("\n"),
      );
      gate = await world.run("python", gateArgs, { output: { tail: 8192 } });
    }

    return { ok: true, error: "", ingest, gateExit: gate.exitCode };
  } catch (e) {
    return { ok: false, error: String(e), ingest: null, gateExit: -1 };
  }
});

// ---- 阶段三：品红定位 + 独立复核 ----
const pinkWork = future(async (): Promise<PinkResult> => {
  phase("定位品红的真正来源");
  const pinker = agent("品红定位员", { system: SAFETY });
  try {
    const dx = await pinker.ask<PinkDiagnosis>(
      [
        "任务：定位回归活动 PV 播放画面「品红背景 + 右侧白块」的真正来源。只读调查，不要修改任何文件。",
        "",
        "已经知道但没解决的（不要重复这些无效动作）：",
        "- assetshader.ab 里 SharpShader/sfx/mask（pathID -4216411127749862037, platforms=[4], 8156B）和",
        "  SharpShader/sfx/all（pathID 1823407461062204748, platforms=[4], 33232B）只有 D3D11 变体，",
        "  Android GLES 编译失败 → Unity 回退 Hidden/InternalErrorShader → 品红。",
        "- 上一轮把 vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage.ab 里",
        "  playerreturn.prefab 两个 ParticleSystemRenderer 的 m_Materials[0] 置空了",
        "  （材质是 LTCX_curve02 和 LTCX_smoke），但品红依旧，",
        "  因为 m_PreloadTable 保留 → assetshader.ab 仍被加载 → 两条 platform 5 错误照报。",
        "- Android 端确认零替代：CDN 240 条 [5] shader + APK 239 个 shader 名，SharpShader 前缀 0 命中；",
        "  属性重叠最佳只有 7/32 和 8/65。所以「找个同族 shader 换上」这条路已证伪。",
        "",
        "要查清的四件事：",
        "1) playerreturn.prefab 的完整 GameObject 树 + 所有 Renderer 组件（MeshRenderer / ParticleSystemRenderer /",
        "   SkinnedMeshRenderer / Image / RawImage），每个的 m_Materials 以及 m_FileID 指向哪个包。",
        "   用 UnityPy 读。注意 UnityPy.load() 对错误文件名会静默返回空 env——先用 ls 确认真实文件名。",
        "2) 逐个把材质 pathID 解到材质名，对照这 15 个引用 sfx shader 的材质，看还有谁在用：",
        "   sfx/all 组：LNXY_gem01/02/03, LNXY_galaxy, MP9_saomiao, SM_ice_ci01/02, LTCX_smoke, MP9_sm_guang；",
        "   sfx/mask 组：LTCX_curve01/02, SM_snow_xd, DP12_ditan, DP12_ditan02, PA15_xb_water。",
        "   清单在 .tmp/r45/shader_users.json。",
        "3) resourceavglanguage.ab 到底有没有被客户端加载。它不在 .tmp/r45/logcat_pv4.txt 的 55 条",
        "   「加载热更资源包名」里——如果它根本没被加载，上一轮的补丁就打在了空气上。",
        "   查 server/logs/requests.log 有没有该包的 URL 请求；也查清单里它的 hasCodes 依赖。",
        "4) 白块是不是独立问题。日志有 CriWare.CriManaMovieController 脚本缺失（logcat_pv4.txt:858/886/942）",
        "   和 Game Object 'Vedio' 的脚本缺失（:900/958/969）。Vedio 的 m_Materials[0] 本来就是 (0,0)，",
        "   原版由 CriWare 运行时绑纹理。判断：手机版是否根本没有 CriMana 播放器？",
        "   如果是，白块与 shader 无关，是另一条链，要单独说明。",
        "",
        "产出要求：",
        "- culprit：品红由哪个渲染器/材质画出。查不到就明确写「未定位」，不要猜一个填上去。",
        "- evidence：每条一句，写清是哪个文件哪个对象哪个字段看到的。",
        "- options：至少给出「画面正常优先（摘掉）」「保留粒子（换通用 shader）」「无解」三条，各写代价。",
        "- notCovered：没能查清的部分。",
        "只读，不要改任何文件。",
      ].join("\n"),
    );

    phase("独立复核品红的定位结论");
    const confirmer = agent("品红复核员", { system: SAFETY });
    const cf = await confirmer.ask<PinkConfirm>(
      [
        "任务：独立复核另一名调查员关于「PV 品红来源」的结论。只读，不要编辑任何文件。",
        "",
        "他的结论：",
        `culprit: ${dx.culprit}`,
        `avgLoaded: ${dx.avgLoaded}`,
        `whiteBlockSeparate: ${dx.whiteBlockSeparate}`,
        "证据：",
        dx.evidence.map((x) => `- ${x}`).join("\n"),
        "",
        "你的工作是拿这些证据自己去复现，而不是评价他写得好不好：",
        "- 他引用的每个文件/对象/字段，你自己读一遍，确认真的存在、真的指向他说的东西。",
        "- 如果他说品红来自某个渲染器，检查那个渲染器的材质是不是真的引用了那两个 PC-only shader。",
        "- 如果他说 resourceavglanguage.ab 没被加载，自己去日志和 requests.log 里核实。",
        "- 特别注意：一个「查不到所以未定位」的结论也是有效结论，只要证据支持它。不要因为结论消极就判它不成立。",
        "",
        "返回 holds（是否支持原结论）和 detail（一段话说明你核了什么、结论是什么）。",
        "如果他的结论有明显错误，明确指出错在哪。",
      ].join("\n"),
    );

    return { ok: true, error: "", dx, cf };
  } catch (e) {
    return { ok: false, error: String(e), dx: null, cf: null };
  }
});

log("三个任务并行开跑：修死锁、视频入库、定位品红");

// 这个 join 是有意的：部署需要死锁与入库都完成，缺一个就不推设备。
const [dl, pv, pink] = await Promise.all([deadlockWork, pvWork, pinkWork]);

if (dl.ok && dl.fix) {
  report({
    task: "年末死锁",
    ok: dl.unitExit === 0 && dl.deadExit === 0,
    change: dl.fix.change,
    unitExit: dl.unitExit,
    deadExit: dl.deadExit,
    addedTests: dl.fix.addedTests,
  });
} else {
  report({ task: "年末死锁", ok: false, error: dl.error });
}

if (pv.ok && pv.ingest) {
  report({
    task: "PV 入库",
    ok: pv.gateExit === 0,
    bytesCount: pv.ingest.bytesCount,
    resVison: pv.ingest.resVison,
    fileSize: pv.ingest.fileSize,
    officialSize: pv.ingest.officialSize,
    gateExit: pv.gateExit,
  });
} else {
  report({ task: "PV 入库", ok: false, error: pv.error });
}

if (pink.ok && pink.dx) {
  report({
    task: "品红定位",
    culprit: pink.dx.culprit,
    avgLoaded: pink.dx.avgLoaded,
    whiteBlockSeparate: pink.dx.whiteBlockSeparate,
    confirmed: pink.cf ? pink.cf.holds : false,
  });
} else {
  report({ task: "品红定位", ok: false, error: pink.error });
}

// ---- 阶段四：部署（只在死锁与入库都通过时做） ----
const dlPass = dl.ok && dl.unitExit === 0 && dl.deadExit === 0;
const pvPass = pv.ok && pv.gateExit === 0;
let deploy: Deploy | null = null;

if (dlPass && pvPass) {
  phase("把改动推上设备并重启服务端");
  const deployer = agent("部署员", { system: SAFETY });
  deploy = await deployer.ask<Deploy>(
    [
      "任务：把已验证通过的两项改动部署到 MuMu 模拟器并重启服务端。",
      "",
      "改动内容：",
      "- server/handlers.py：_returnback_due 加了镜像过期信号（本地单测 0 失败、死锁复现脚本 exit 0）",
      "- server/data/cdn/ResConfigLocal：bytesData 追加了 Return_PV.usm 一条、resVison 190233→190234",
      "- server/data/cdn/android3060/ 新增了 60619968 B 的视频文件",
      "- server/data/cdn/android_dedup.json 追加了 .dat 别名",
      "",
      "要做的事：",
      "1) 把 server/handlers.py 推到设备。服务端跑在模拟器里，数据目录在",
      "   /sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/。",
      "   先拉设备上的旧文件核对 sha256，确认设备档与本地基线一致再覆盖；",
      "   不一致就停下如实报告，不要强推（设备档可能比仓库新）。",
      "2) 重启服务端。注意：重启前要等 60 秒 TIME_WAIT，否则端口绑不上。",
      "   服务端是 Chaquopy 应用 com.gfserver.phone.debug，监听 8080/8443。",
      "   重装后不会自启，需要在模拟器界面点「启动」按钮（r22 起固定竖屏，旧横屏坐标已失效）——",
      "   如果需要点界面，先 screencap 确认按钮位置，再用 adb shell input tap。",
      "   截图判读完即删（先记路径和字节数当证据）。",
      "3) 重启后验证：",
      "   - curl 清单（https://127.0.0.1:8443/AndroidResConfigData2018.txt），确认能拿到、",
      "     bytesData 有 1 条、resVison 是 190234",
      "   - curl 视频 URL",
      "     http://127.0.0.1:8080/moltxxxxxx/android3060/PN26667xzGvvPozI7n4b3A47yFWjaLS7XWbDNdimajH44sqM8OWjNE7LsYiH8pReturnPVusm3060.dat",
      "     确认返回 200 且字节数 60619968",
      "   这里是本机回环、我们自己部署的服务端，直接 curl 127.0.0.1 是预期用法。",
      "   curl 遇到自签证书用 --insecure，遇到吊销检查问题加 --ssl-no-revoke。",
      "",
      "4) 不要做实机 UI 点按验收（进回归活动点 PV 播视频那一步由主代理来做）。",
      "   你只负责文件到位、服务端起来、两个 curl 通。",
      "",
      "如果某一步做不到（比如 adb 连不上、服务端起不来），如实写进 problem，不要伪造。",
    ].join("\n"),
  );
  report({ task: "部署", ...deploy });
} else {
  log("死锁或入库未通过，跳过部署");
}

// ---- 汇总 ----
const lines: string[] = ["# 回归活动三问题修复报告", ""];

lines.push("## 一、年末死锁");
if (dl.ok && dl.fix) {
  lines.push(`- 改动：${dl.fix.change}`);
  lines.push(`- 单测退出码 ${dl.unitExit}，死锁复现脚本退出码 ${dl.deadExit}`);
  lines.push(`- 新增断言 ${dl.fix.addedTests} 条`);
  lines.push(`- 备份 ${dl.fix.backup}（sha256 ${dl.fix.backupSha256}）`);
  if (dl.fix.problem !== "无") lines.push(`- 遗留：${dl.fix.problem}`);
} else {
  lines.push(`- 失败：${dl.error}`);
}
lines.push("");

lines.push("## 二、Return_PV.usm 入库");
if (pv.ok && pv.ingest) {
  lines.push(`- 清单 bytesData ${pv.ingest.bytesCount} 条，resVison ${pv.ingest.resVison}`);
  lines.push(`- 文件 ${pv.ingest.filePath}`);
  lines.push(`- 实际 ${pv.ingest.fileSize} B，官方 ${pv.ingest.officialSize} B`);
  lines.push(`- 验证脚本退出码 ${pv.gateExit}`);
  if (pv.ingest.problem !== "无") lines.push(`- 遗留：${pv.ingest.problem}`);
} else {
  lines.push(`- 失败：${pv.error}`);
}
lines.push("");

lines.push("## 三、品红定位");
if (pink.ok && pink.dx) {
  lines.push(`- 来源：${pink.dx.culprit}`);
  lines.push(`- resourceavglanguage.ab 是否被加载：${pink.dx.avgLoaded ? "是" : "否"}`);
  lines.push(`- 白块是否独立问题：${pink.dx.whiteBlockSeparate ? "是（CriMana 播放器缺失）" : "否"}`);
  lines.push("");
  lines.push("证据：");
  for (const e of pink.dx.evidence) lines.push(`- ${e}`);
  lines.push("");
  lines.push("处置选项：");
  for (const o of pink.dx.options) lines.push(`- ${o}`);
  lines.push("");
  lines.push(`独立复核：${pink.cf ? (pink.cf.holds ? "结论成立" : "结论不成立") : "未做"}`);
  if (pink.cf) lines.push(`> ${pink.cf.detail}`);
  if (pink.dx.notCovered.length > 0) {
    lines.push("");
    lines.push("未覆盖：");
    for (const n of pink.dx.notCovered) lines.push(`- ${n}`);
  }
} else {
  lines.push(`- 失败：${pink.error}`);
}
lines.push("");

lines.push("## 四、部署");
if (deploy) {
  lines.push(`- handlers.py 已推送：${deploy.handlersPushed ? "是" : "否"}`);
  lines.push(`- 服务端已重启：${deploy.serverRestarted ? "是" : "否"}`);
  lines.push(`- 清单 bytesData：${deploy.manifestBytes} 条；视频 URL 状态码：${deploy.videoStatus}`);
  if (deploy.problem !== "无") lines.push(`- 遗留：${deploy.problem}`);
} else {
  lines.push("- 跳过（前置未通过）");
}
lines.push("");
lines.push(`> run ${run.id}`);

await artifact.markdown("report", lines.join("\n"), {
  title: "回归活动三问题修复报告",
  description: "年末死锁、PV 素材入库、品红定位三项的位置与执行结果。",
  primary: true,
});

const findings: Finding[] = [];

findings.push({
  where: "server/handlers.py:2084-2095 _returnback_due",
  what: dl.ok && dl.fix ? dl.fix.change : `死锁修复失败：${dl.error}`,
  evidence: `单测 exit=${dl.unitExit}，死锁复现脚本 exit=${dl.deadExit}（0 表示镜像过期已能触发结算）`,
  status: dlPass ? "verified" : "unconfirmed",
  severity: "high",
});

findings.push({
  where: "server/data/cdn/ResConfigLocal bytesData",
  what:
    pv.ok && pv.ingest
      ? `已补入 Return_PV.usm 一条（${pv.ingest.fileSize} B，官方 ${pv.ingest.officialSize} B），resVison ${pv.ingest.resVison}`
      : `入库失败：${pv.error}`,
  evidence: `清单验证脚本 exit=${pv.gateExit}（校验 bytesData 条数、resVison、文件字节数、sha1、.dat 别名）`,
  status: pvPass ? "verified" : "unconfirmed",
  severity: "high",
});

if (pink.ok && pink.dx) {
  findings.push({
    where: "playerreturn.prefab / assetshader.ab",
    what: `品红来源：${pink.dx.culprit}`,
    evidence: pink.dx.evidence.join("；"),
    status: pink.cf && pink.cf.holds ? "verified" : "unconfirmed",
    severity: "medium",
  });
} else {
  findings.push({
    where: "playerreturn.prefab",
    what: `品红定位失败：${pink.error}`,
    evidence: "调查任务抛出异常",
    status: "unconfirmed",
    severity: "medium",
  });
}

const notCovered: string[] = [];
if (!deploy) notCovered.push("部署未执行：死锁或入库未通过前置验证");
notCovered.push("实机 UI 验收未做：进回归活动点 PV 播视频、确认画面不再品红，需主代理手工执行");
notCovered.push("品红若定位为「Android 端确实缺该 shader」，属客户端资源固有限制，服务端无法修复");
if (pink.ok && pink.dx && pink.dx.notCovered.length > 0) {
  for (const n of pink.dx.notCovered) notCovered.push(`品红调查未覆盖：${n}`);
}

const result: WorkflowReport = {
  conclusion: [
    dlPass ? "年末死锁已修好并跑通两个门。" : "年末死锁未通过验证。",
    pvPass ? "Return_PV.usm 已补进清单并验证通过。" : "PV 入库未通过验证。",
    pink.ok && pink.dx
      ? `品红来源定位为：${pink.dx.culprit}（${pink.cf && pink.cf.holds ? "已独立复核" : "复核未通过"}）。`
      : "品红定位失败。",
    deploy ? "改动已推上设备并重启服务端。" : "部署未执行。",
  ].join(""),
  findings,
  verified: [
    "python -I .tmp/r37/test_returnback2.txt（回归活动纯函数单测，含新增镜像过期断言）",
    "python -I .tmp/r45/check_deadlock.py（年末死锁复现，第 2 组应从 FAIL 变 PASS）",
    "python -I .tmp/r46/verify_pv_manifest.py（清单 bytesData / resVison / 文件字节数 / sha1 / .dat 别名）",
    deploy ? "curl 清单与视频 URL，确认 bytesData 条数与 HTTP 200" : "未部署，未做 curl 验证",
  ],
  notCovered,
};

return result;
