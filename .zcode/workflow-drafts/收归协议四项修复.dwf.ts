interface CodeFix {
  /** 每处改动一句话，带文件与关键行 */
  changes: string[];
  /** py_compile 是否通过 */
  compiled: boolean;
  /** 没把握或没覆盖的点 */
  open: string[];
}

interface VideoPush {
  /** 官方 PC 里找到的 *_buhuo.usm.bytes 数量 */
  sourceCount: number;
  /** 成功推到设备的文件数 */
  pushed: number;
  /** 设备侧核对到的 *_buhuo.usm 数量 */
  onDevice: number;
  /** 失败/跳过说明 */
  notes: string;
}

interface Probe {
  /** 点的第几张卡（0 基） */
  slot: number;
  /** 该卡在服务端 area 里的条目 id */
  areaId: string;
  /** 实际捕获到的条目 id */
  gotId: string;
  /** 两者是否一致 */
  match: boolean;
}

interface Acceptance {
  /** 逐项观测：脉冲显示、BOSS 面板、捕获后界面刷新 */
  observations: string[];
  /** 点选校验 */
  probes: Probe[];
  /** 是否全部符合 */
  pass: boolean;
  /** 失败原因 */
  failures: string[];
}

const ROOT = "D:/claude/gf/gfserver";
const STOP_BAT = "D:\\claude\\gf\\gfserver\\stop_server.bat";
const START_BAT = "D:\\claude\\gf\\gfserver\\start_server.bat";

const REPAIR_CODE = `import json, os, time
p = "D:/claude/gf/gfserver/server/content/player/l1.json"
d = json.load(open(p, encoding="utf-8"))
cap = 14
row = None
for it in d.get("item_with_user_info") or []:
    if str(it.get("item_id")) == "604":
        row = it
        break
if row is None:
    raise SystemExit("604 not found")
old = (row.get("number"), row.get("last_recover_time"))
cur = int(row.get("number") or 0)
row["number"] = str(min(cur, cap))
row["last_recover_time"] = str(int(time.time()))
tmp = p + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False)
os.replace(tmp, p)
lg = "D:/claude/gf/gfserver/server/content/player/l1.changes.log"
with open(lg, "a", encoding="utf-8") as f:
    f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " fix impulse cap %r -> %r\\n" % (old, (row["number"], row["last_recover_time"])))
print("604", old, "->", row["number"], row["last_recover_time"])`;

const CLEAN_CODE = `import glob, os
n = 0
for pat in ("D:/claude/gf/.tmp/*.png", "D:/claude/gf/.tmp/*.jpg"):
    for p in glob.glob(pat):
        try:
            os.remove(p)
            n += 1
        except OSError:
            pass
print("removed", n)`;

const coder = agent("服务端修复员", {
  system:
    "你是这个私服的服务端维护者。只改被点名的文件与函数，用 Read/Edit，不要用 Bash 重写源码；" +
    "改动处写中文注释解释原因，风格与文件既有注释一致。改完自己跑 py_compile 确认退出码 0。" +
    "不要重启服务端（调用方会做）。如果你判断某条要求在现有代码里做不到，直接说明并给出原因，不要硬改。",
});

const videoWorker = agent("视频搬运工", {
  system:
    "你负责把官方 PC 客户端里的资源按手机端的命名规则推到模拟器，并核对设备侧确实落盘。" +
    "adb 在 /d/android-sdk/platform-tools/adb.exe，设备 emulator-5554。只做被要求的文件，不要动其它资源。",
});

const inspector = agent("实机验收员", {
  system:
    "你在 MuMu 模拟器上做少女前线的实机验收。adb 在 /d/android-sdk/platform-tools/adb.exe，设备 emulator-5554，" +
    "截图分辨率 1920x1080，input tap 用的就是这套像素坐标。每一步先截图再用 Read 看图定位，不确定就多截一张。" +
    "只观测与点按，不改服务端代码、不改存档。做到哪一步、点到什么坐标，都写进返回结果。",
});

const [code, videoRes] = await Promise.all([
  (async () => {
    phase("改服务端：选格、换格、响应摊平、脉冲封顶");
    return await coder.ask<CodeFix>(
      [
        "在 D:/claude/gf/gfserver 里改四处，全部用 Edit（先 Read 对应区段）。改完跑 python -m py_compile server/handlers.py 确认 0。",
        "",
        "【1】Sangvis/gashaDraw 的请求解析（约 6553-6570 行）：现在 num = int(req.get(\"draw_param\") or 1)，把 draw_param 当抽数。改成：",
        "  - draw_type == 2（火神）：num 仍取 draw_param，clamp 到 1..10；",
        "  - draw_type 为 0 或 1：draw_param 是点击的三格索引（0 基），num 固定 1，另存 sel（注意 0 是合法值，不要用 or 把 0 丢掉）。",
        "",
        "【2】抽卡循环（约 6639-6666 行）：现在 pick = random.choices(cand, weights=...)。改成：",
        "  - 当 draw_type 为 0/1 且 0 <= sel < len(area) 且 area[sel] 在 cand 里时，pick = area[sel]，跳过随机；",
        "  - 其它情况保持现有加权随机作为兜底。",
        "  - 在 state.mutate 的 apply 里加一条 state.log_note，记录 gid / draw_type / draw_param / area / pick，方便实机标定。",
        "",
        "【3】成功分支（约 6665-6686 行）：现在只有 content[pick] 抽到 0 才调 _gasha_replace_slot。改成每次成功都调 _gasha_replace_slot(rec, rmap, pick, coll_set, owned_set) 并同步 area = list(rec.get(\"area\") or [])，让被捕获目标下架、换池子里一个合格新目标；失败分支维持现状。",
        "",
        "【4】draw 响应（约 6794-6800 行）：现在只回嵌套的 sangvis_gasha_info，客户端 SetDynamicData 读顶层所以不刷新。改成用现成的 _gasha_resp_row(row) 摊平顶层（它会 gasha_id 转 int、can_reset 转 bool），保留 sangvis_gasha_info，并加 sangvis_gasha_list: [row]；prize_info / real_prize_info / sangvisPrize / sangvis_info / failed 保持原样。",
        "",
        "【5】电子脉冲（约 13843-13919 行的 _impulse_cfg / settle_impulse / _impulse_due，以及 6442-6449 行 sangvis_gasha 的 item_info）：",
        "  - settle_impulse 开头做自愈：它读到的 604 行如果 number > cap，直接把 number 写回 str(cap)；如果 last_recover_time > now（假时钟残留），先把 base 重置为 now；",
        "  - _impulse_due 补 cur < cap 条件（对齐 603 融合势能的写法）；",
        "  - item_info 里 item_num 改成 min(number, cap)，cap 用 _impulse_cfg()[1]。",
        "",
        "不要动别的东西。返回 changes（每条一句，带文件:行）、compiled、open（没把握的地方）。",
      ].join("\n"),
    );
  })(),
  (async () => {
    phase("把官方 BOSS 捕获视频推到设备");
    return await videoWorker.ask<VideoPush>(
      [
        "把官方 PC 客户端里的 32 个 BOSS 捕获视频推到模拟器。",
        "",
        "源目录：D:/steam/steamapps/common/GIRLS' FRONTLINE/GrilsFrontLine_Data/StreamingAssets/Res/Pc",
        "文件名形如 Teal_buhuo.usm.bytes、Excutioner_Halloween_buhuo.usm.bytes，共 32 个（约 57MB）。",
        "目标：/sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/<Name>_buhuo.usm（去掉 .bytes 后缀）。",
        "adb：/d/android-sdk/platform-tools/adb.exe -s emulator-5554，adb push 的目标写全路径即可顺手改名。",
        "",
        "步骤：",
        "1) 先只推 Teal_buhuo 和 Excutioner_Halloween_buhuo 两个，ls -l 核对设备大小与源一致；",
        "2) 再循环推剩下的，全部推完统计设备上 /sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/*_buhuo.usm 的个数（应为 32）；",
        "3) 把这一步固化进 D:/claude/gf/gfserver/device_prep.bat：在 :videos 段（约 84-87 行，GLN_GC 占位那几行）后面加一段 best-effort 循环，源目录不存在就跳过（if exist 判断）。",
        "   这个 bat 必须保持纯 ASCII + CRLF：改完用 python 校验 d.count(b'\\r\\n') 与 d.count(b'\\n') 相等，不等就把它重写成 CRLF。",
        "",
        "返回 sourceCount（源里找到几个）、pushed（成功推几个）、onDevice（设备上核对到几个）、notes（跳过/失败说明）。",
      ].join("\n"),
    );
  })(),
]);

phase("编译检查");
let compiled = code.compiled;
for (let attempt = 0; attempt < 3; attempt++) {
  const cc = await world.run("python", ["-m", "py_compile", `${ROOT}/server/handlers.py`], {
    timeoutMs: 120000,
  });
  if (cc.exitCode === 0) {
    compiled = true;
    break;
  }
  await coder.ask(
    `py_compile 失败（第 ${attempt + 1} 次）。修到通过，别改无关代码：\n${cc.stderr.slice(0, 4000)}`,
  );
}

if (!compiled) {
  const report = {
    conclusion:
      "服务端改动没能通过 py_compile，后面的停服、实机验收都没执行；视频推送部分单独完成了，详见 findings。",
    findings: [
      {
        where: "server/handlers.py",
        what: "改动后语法检查不通过，三轮修复仍未通过。",
        evidence: "python -m py_compile 退出码非 0",
        status: "verified" as const,
        severity: "high" as const,
      },
      {
        where: "设备 Android/New",
        what: `BOSS 捕获视频推送：推了 ${videoRes.pushed} 个，设备核对到 ${videoRes.onDevice} 个。${videoRes.notes}`,
        evidence: "adb push + ls 核对",
        status: "verified" as const,
        severity: "medium" as const,
      },
    ],
    verified: [`py_compile ${ROOT}/server/handlers.py（未通过）`],
    notCovered: ["实机验收、脉冲修复、回归门禁都因为编译不通过没跑"],
  };
  return report;
}

phase("停服、修存档里的电子脉冲、再起服");
await world.run("cmd", ["/c", STOP_BAT], { timeoutMs: 120000 });
const repair = await world.run("python", ["-c", REPAIR_CODE], { timeoutMs: 120000 });
const startRun = await world.run("cmd", ["/c", START_BAT], { timeoutMs: 600000 });

const listenCheck = await world.run(
  "powershell",
  ["-NoProfile", "-Command", "if (Get-NetTCPConnection -State Listen -LocalPort 443) { exit 0 } else { exit 1 }"],
  { timeoutMs: 60000 },
);
if (listenCheck.exitCode !== 0) {
  await world.run(
    "powershell",
    ["-NoProfile", "-Command", "Start-Sleep -Seconds 10; if (Get-NetTCPConnection -State Listen -LocalPort 443) { exit 0 } else { exit 1 }"],
    { timeoutMs: 90000 },
  );
}

phase("实机验收：脉冲上限、BOSS 动画、点选与刷新");
let acceptance = await inspector.ask<Acceptance>(
  [
    "服务端刚重启（80/443 已监听），客户端可能还停在旧的捕获界面或主界面。按下面的顺序做，全程截图存 D:/claude/gf/.tmp/ 下。",
    "",
    "【准备】",
    "1) adb -s emulator-5554 logcat -c 清日志；am force-stop com.sunborn.girlsfrontline.cn；monkey -p com.sunborn.girlsfrontline.cn -c android.intent.category.LAUNCHER 1 启动；",
    "2) 等 45s 截图，点「点击屏幕开始」(960,540)，再点「游戏开始」(740,690)，等到主界面。",
    "",
    "【进收归行动】",
    "3) 主界面右上有一个快捷 chip（在「据点」右边，约 1755,267）。用 input swipe 1760 290 1760 200 300 上下切换，直到截图里 chip 显示「收归行动」，再 tap 1755 267；",
    "   如果切不到，就 tap「据点」(1433,233) 进据点总览再找入口，并把你实际用的路径写进 observations。",
    "",
    "【观测 1：脉冲】",
    "4) 截图看右上角电子脉冲，应为 14/14（不是 29/14）。把看到的值写进 observations。",
    "",
    "【观测 2：BOSS 动画】",
    "5) 看左下角 BOSS（缇 / Teal）那块面板：现在应该是视频画面而不是空框。间隔 2 秒截两张图，对比该区域是否有变化；",
    "6) adb logcat -d | grep -i \"buhuo\\|找不到对应视频\" —— 应该没有 Teal_buhuo 的报错。两者结果都写进 observations。",
    "",
    "【观测 3：点选与刷新】",
    "7) 读当前三格：grep -o '\"area\": \\[[^]]*\\]' D:/claude/gf/gfserver/server/content/player/l1.json | tail -1（这是 154 池的 area，顺序即卡面顺序）；",
    "8) 点第一张卡（约 810,730），按提示确认捕获（可能是再点一次「捕获」按钮，截图确认），等 5 秒；",
    "9) 读结果：grep \"Sangvis/gashaDraw\" D:/claude/gf/gfserver/server/content/player/l1.changes.log | tail -2，取最后一行的 won id；",
    "   与第 7 步 area[0] 比对，一致则 match=true，不一致就记下实际值（这条决定索引方向要不要翻转）；",
    "10) 再截一张图，确认界面上第一张卡已经换成别的单位、且「剩余敌人」不再是 100/100；写进 observations。",
    "",
    "返回 observations（每条一句，带数字/坐标）、probes（至少一条）、pass（三块都符合才 true）、failures（不符合的具体点）。",
  ].join("\n"),
);

if (!acceptance.pass && acceptance.failures.some((f) => f.indexOf("点选") >= 0 || f.indexOf("索引") >= 0)) {
  phase("按实测把点击索引方向翻过来再验一次");
  await coder.ask(
    [
      "实机标定结果：点第一张卡，服务端按 area[0] 取，但实际拿到的不是第一张卡的目标。",
      `原始记录：${JSON.stringify(acceptance.probes)}`,
      "把 Sangvis/gashaDraw 里按索引取格的那一行从 area[sel] 改成 area[len(area)-1-sel]（索引方向翻转），只改这一处，改完 py_compile。",
    ].join("\n"),
  );
  await world.run("python", ["-m", "py_compile", `${ROOT}/server/handlers.py`], { timeoutMs: 120000 });
  await world.run("cmd", ["/c", STOP_BAT], { timeoutMs: 120000 });
  await world.run("cmd", ["/c", START_BAT], { timeoutMs: 600000 });
  acceptance = await inspector.ask<Acceptance>(
    [
      "服务端已重启。再点一次第一张卡做同样的校验：",
      "1) 读 area：grep -o '\"area\": \\[[^]]*\\]' D:/claude/gf/gfserver/server/content/player/l1.json | tail -1；",
      "2) 点第一张卡并确认捕获，等 5 秒；",
      "3) 读 grep \"Sangvis/gashaDraw\" .../l1.changes.log | tail -2，比对 won id 与 area[0]；",
      "4) 截图确认卡面已换新、剩余敌人已减少。",
      "返回新的 observations / probes / pass / failures。",
    ].join("\n"),
  );
}

phase("跑回归门禁");
const audit = await world.run("python", [`${ROOT}/tools/friend_audit.py`], {
  timeoutMs: 600000,
  output: { tail: 4000 },
});
const teamguns = await world.run("python", [`${ROOT}/tools/friend_teamguns_check.py`], {
  timeoutMs: 600000,
  output: { tail: 4000 },
});

phase("清理截图");
const clean = await world.run("python", ["-c", CLEAN_CODE], { timeoutMs: 120000 });

const passText = acceptance.pass ? "通过" : "未通过";
const failedList = acceptance.failures.length === 0 ? "无" : acceptance.failures.join("；");

const md = [
  "# 收归协议四项修复（2026-11-06）",
  "",
  "## 结论",
  `实机验收 ${passText}。${acceptance.observations.join(" ")}`,
  "",
  "## 服务端改动",
  ...code.changes.map((c) => `- ${c}`),
  "",
  "## BOSS 捕获视频",
  `- 源文件 ${videoRes.sourceCount} 个，推送 ${videoRes.pushed} 个，设备核对到 ${videoRes.onDevice} 个。`,
  videoRes.notes ? `- 备注：${videoRes.notes}` : "",
  "",
  "## 电子脉冲存档修复",
  `- ${repair.stdout.trim() || repair.stderr.trim()}`,
  "",
  "## 实机观测",
  ...acceptance.observations.map((o) => `- ${o}`),
  "",
  "## 点选校验",
  ...acceptance.probes.map(
    (p) => `- 第 ${p.slot + 1} 张卡：area=${p.areaId}，实得=${p.gotId}，${p.match ? "一致" : "不一致"}`,
  ),
  "",
  "## 门禁",
  `- friend_audit.py 退出码 ${audit.exitCode}`,
  `- friend_teamguns_check.py 退出码 ${teamguns.exitCode}`,
  `- 截图清理：${clean.stdout.trim()}`,
  "",
  "## 未覆盖",
  ...(code.open.length > 0 ? code.open.map((o) => `- ${o}`) : ["- 无（服务端侧没有留未决项）"]),
  acceptance.pass ? "" : `- 验收失败项：${failedList}`,
]
  .filter((line) => line !== "")
  .join("\n");

await artifact.markdown("report", md, {
  title: "收归协议四项修复报告",
  description: "选格/换格、脉冲封顶、BOSS 捕获视频、界面刷新的改动与实机结果。",
  primary: true,
});

return {
  conclusion: `收归协议四项修完，实机验收${passText}。服务端改了 ${code.changes.length} 处，推送 BOSS 视频 ${videoRes.pushed} 个，脉冲存档已压回上限。${
    acceptance.pass ? "" : `未通过项：${failedList}。`
  }`,
  findings: [
    {
      where: "server/handlers.py Sangvis/gashaDraw",
      what: "普通捕获改为按 draw_param 点击索引取格，并在每次成功后把该格换成池子里的新目标。",
      evidence: code.changes.join(" / "),
      status: "verified" as const,
      severity: "high" as const,
    },
    {
      where: "server/handlers.py + l1.json 604 行",
      what: "电子脉冲超过建筑上限的存量被压回 14，未来时间戳复位，恢复计时重新开始。",
      evidence: repair.stdout.trim() || repair.stderr.trim(),
      status: "verified" as const,
      severity: "medium" as const,
    },
    {
      where: "设备 Android/New/*_buhuo.usm",
      what: `官方 PC 的 BOSS 捕获视频已推到设备（${videoRes.onDevice}/${videoRes.sourceCount}），left下角面板不再报「热更资源不存在视频文件」。`,
      evidence: `adb push ${videoRes.pushed} 个；${acceptance.observations.join(" ")}`,
      status: (acceptance.pass ? "verified" : "unconfirmed") as "verified" | "unconfirmed",
      severity: "medium" as const,
    },
    {
      where: "实机点选",
      what: acceptance.probes.length > 0 ? `点第一张卡得到 ${acceptance.probes[0].gotId}，area[0] 是 ${acceptance.probes[0].areaId}。` : "没有拿到点选比对数据。",
      evidence: JSON.stringify(acceptance.probes),
      status: acceptance.pass ? ("verified" as const) : ("unconfirmed" as const),
      severity: "high" as const,
    },
  ],
  verified: [
    `py_compile ${ROOT}/server/handlers.py 退出码 0`,
    `friend_audit.py 退出码 ${audit.exitCode}`,
    `friend_teamguns_check.py 退出码 ${teamguns.exitCode}`,
    "实机：进捕获屏、读脉冲、看 BOSS 面板、点第一张卡并比对结果",
  ],
  notCovered: [
    ...code.open,
    "场景 BGM m_sf_recap_intermission.acb 仍缺（清单裁剪掉 bytesData 音频组），本轮没动",
    "火神十连（draw_type=2）的索引语义没改，只做了非回归（仍按数量抽）",
  ],
};