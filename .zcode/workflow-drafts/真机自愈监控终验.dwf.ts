const RL = "/sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/logs/requests.log";
const NEW = "/sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New";
const SHOT_DEV = "/sdcard/_wf_check.png";
const SHOT_LOCAL = "D:\\claude\\gf\\.tmp\\cap\\_wf_final.png";

async function adbShell(cmd: string): Promise<string> {
  const r = await world.run("D:\\claude\\通用目录\\.tools\\platform-tools\\adb.exe",
    ["-s", "a414a916", "shell", cmd], { timeoutMs: 120000 });
  return r.stdout;
}
async function sleepSeconds(n: number): Promise<void> {
  await world.run("ping", ["-n", String(n + 1), "127.0.0.1"], { timeoutMs: (n + 30) * 1000 });
}
function num(s: string): number {
  const m = s.match(/\d+/);
  return m ? Number(m[0]) : -1;
}

artifact.chart("progress", {
  title: "回环自愈下载进度",
  x: { field: "round", label: "轮次" },
  y: [{ field: "requests", label: "累计 .ab 请求" }, { field: "cacheFiles", label: "缓存文件数" }],
});

phase("盯住回环自愈下载直到收敛");
const rounds: { round: number; requests: number; cacheFiles: number }[] = [];
let prevReqs = -1;
let stableRounds = 0;
let gameDied = false;
let converged = false;
for (let round = 1; round <= 12; round++) {
  const reqs = num(await adbShell(`grep -ac android3060 ${RL}`));
  const cacheFiles = num(await adbShell(`ls ${NEW} | wc -l`));
  const alive = (await adbShell("pidof com.sunborn.girlsfrontline.cn")).trim().length > 0;
  rounds.push({ round, requests: reqs, cacheFiles });
  report({ round, requests: reqs, cacheFiles }, "progress");
  log(`第 ${round} 轮：累计 .ab 请求 ${reqs}，缓存文件 ${cacheFiles}，客户端${alive ? "存活" : "已退出"}`);
  if (!alive) { gameDied = true; break; }
  if (reqs === prevReqs && reqs >= 0) { stableRounds += 1; } else { stableRounds = 0; }
  prevReqs = reqs;
  if (stableRounds >= 2) { converged = true; break; }
  await sleepSeconds(110);
}

phase("终验：看屏判定与无循环校验");
await adbShell(`screencap -p ${SHOT_DEV}`);
await world.run("D:\\claude\\通用目录\\.tools\\platform-tools\\adb.exe",
  ["-s", "a414a916", "pull", SHOT_DEV, SHOT_LOCAL], { timeoutMs: 120000 });

const judge = agent("看屏员", {
  system: "你负责判断一台安卓手机（Redmi K30 Pro，序列号 a414a916）上《少女前线》客户端的画面状态。用 Read 看指定 PNG 截图；只有两种情况允许点按推进：①标题画面（写着「点击屏幕开始」）→ 用 Bash 执行 MSYS2_ARG_CONV_EXCL='*' '/d/claude/通用目录/.tools/platform-tools/adb.exe' -s a414a916 shell 'input tap 1200 600'；②「检测当前网络使用移动网络数据进行下载！是否继续?」弹窗 → 点黄色确定键，坐标=截图像素×1.2。其他任何弹窗一律不点，如实报告。点按坐标必须来自截图像素换算，禁止凭空估。若判断不了或截图损坏，升级提问而不是猜。",
});
let verdict = await judge.ask<ScreenVerdict>(
  `Read 文件 ${SHOT_LOCAL}（客户端资源自愈下载收敛后的屏幕）。判断画面状态；若属于允许点按的两种情况之一，点按推进，等 20 秒后用 Bash 重新截图：MSYS2_ARG_CONV_EXCL='*' '/d/claude/通用目录/.tools/platform-tools/adb.exe' -s a414a916 shell 'screencap -p /sdcard/_wf_check.png'，再 pull 覆盖同一路径（pull 目标 ${SHOT_LOCAL}），重新 Read 再判一次。返回最终状态。`);

const snapCmd = `grep -aoE 'android3060/[0-9a-zA-Z]+\\.ab' ${RL} | sort | uniq -c | sort -rn | head -8`;
const s1 = (await adbShell(snapCmd)).trim();
await sleepSeconds(55);
const s2 = (await adbShell(snapCmd)).trim();
const loopFree = s1.length > 0 && s1 === s2;
const nonOk = num(await adbShell(`grep -a android3060 ${RL} | grep -aF -- '-> ' | grep -avc ' 200 '`));

phase("清理截图与临时文件");
const cleaner = agent("清理员", {
  system: "你负责删除用完的截图。先逐个记录路径与字节数，再删除，如实报告，不得虚构。",
});
const rows = await cleaner.ask<CleanupRow[]>(
  `删除目录 D:\\claude\\gf\\.tmp\\cap\\ 下所有 .png 文件（本项目用完即删的截图暂存区）。逐个先 ls -la 记录 path 和删除前 bytes，再 rm 删除，返回全部被删文件的 JSON 数组。`);
await adbShell(`rm -f ${SHOT_DEV}`);

phase("汇总监控与终验结果");
const lastR = rounds[rounds.length - 1];
const table = rounds.map((r) => `| ${r.round} | ${r.requests} | ${r.cacheFiles} |`).join("\n");
await artifact.markdown("report", [
  "# 真机自愈下载监控与终验",
  "",
  `- 收敛：${converged ? `是（连续两轮请求计数无增长，第 ${lastR ? lastR.round : "-"} 轮）` : gameDied ? "否——客户端进程中途退出" : "否——12 轮（约 24 分钟）内请求仍在增长"}`,
  `- 终验画面：${verdict.state}${verdict.tapped ? "（看屏员按规则点按推进后）" : ""}——${verdict.detail}`,
  `- 无循环校验：${loopFree ? "通过（60 秒间隔两次 top8 文件请求计数完全一致，没有任何文件在持续重试）" : "未通过（两次快照不一致，仍有文件在被反复请求）"}`,
  `- 全部 .ab 响应中非 200 计数（累计含历史）：${nonOk}`,
  "",
  "| 轮次 | 累计 .ab 请求 | 缓存文件数 |",
  "| --- | --- | --- |",
  table,
].join("\n"), { title: "真机自愈下载监控与终验报告", description: "客户端通过 127.0.0.1 回环自愈重建缓存的监控曲线与终验结论。", primary: true });

const findings: WorkflowReport["findings"] = [];
findings.push({
  where: "手机 a414a916 客户端资源下载",
  what: converged ? "回环自愈下载已收敛：请求计数连续两轮无增长" : gameDied ? "客户端进程在监控期间退出，未收敛" : "约 24 分钟内请求计数仍在增长，未收敛",
  evidence: `轮次采样：${JSON.stringify(rounds.slice(-3))}`,
  status: "verified",
  severity: converged ? "low" : "high",
});
findings.push({
  where: "手机屏幕终验",
  what: `最终画面=${verdict.state}${verdict.tapped ? "（点按推进后）" : ""}：${verdict.detail}`,
  evidence: `截图 ${SHOT_LOCAL} 由看屏员判读${verdict.tapped ? "并点按推进复验" : ""}`,
  status: "verified",
  severity: verdict.state === "main-menu" || verdict.state === "login" ? "low" : "medium",
});
findings.push({
  where: "重下循环检查",
  what: loopFree ? "无活跃循环：60 秒间隔两次 per-file 请求计数快照完全一致" : "仍有文件在被反复请求（快照不一致），需人工查看",
  evidence: `快照1==快照2：${loopFree}；top8 计数片段：${s1.split("\n").slice(0, 3).join(" ; ").slice(0, 300)}`,
  status: "verified",
  severity: loopFree ? "low" : "high",
});
if (nonOk > 0) {
  findings.push({
    where: "服务端响应",
    what: `android3060 相关响应中存在 ${nonOk} 条非 200（含历史流量，非本次监控独有）`,
    evidence: `grep -aF '-> ' 后非 ' 200 ' 计数=${nonOk}`,
    status: "verified",
    severity: "low",
  });
}
findings.push({
  where: "截图清理",
  what: `已删除 ${rows.length} 张用完的截图（含本次终验截图）`,
  evidence: `清理清单：${JSON.stringify(rows.slice(0, 6))}${rows.length > 6 ? " 等" : ""}`,
  status: "verified",
  severity: "low",
});

const verified: string[] = [
  "每轮以 adb 只读命令采样请求计数/缓存文件数/进程存活（world.run 确定性采样，见 progress 图表）",
  "终验截图由独立看屏员判读，必要时按白名单规则点按并复验",
  "无循环校验：收敛后 60 秒间隔两次 top8 文件请求计数快照逐字节对比",
  "截图删除前逐个记录路径与字节数",
];
const notCovered: string[] = [];
if (verdict.state === "title" || verdict.state === "login") {
  notCovered.push("登录进入主菜单需要人工输入账号/点击，工作流止步于登录画面前");
}
if (!converged && !gameDied) {
  notCovered.push("下载未在监控窗口内收敛，最终状态未知，可重跑本工作流继续盯");
}

return {
  conclusion: converged
    ? `自愈下载已收敛（最终 ${lastR ? lastR.requests : 0} 个 .ab 请求、${lastR ? lastR.cacheFiles : 0} 个缓存文件），画面停在 ${verdict.state}，无活跃重下循环。`
    : gameDied
      ? "客户端进程在监控期间退出，需人工查看原因。"
      : "监控窗口内未收敛，请求仍在增长，可重跑工作流继续盯。",
  findings,
  verified,
  notCovered,
};

interface ScreenVerdict {
  /** 屏幕当前显示什么状态 */
  state: "title" | "login" | "main-menu" | "download-dialog" | "loading" | "other";
  /** 是否按白名单规则点按过 */
  tapped: boolean;
  /** 一句话细节，供报告引用 */
  detail: string;
}
interface CleanupRow {
  /** 删除的文件绝对路径 */
  path: string;
  /** 删除前字节数；-1 表示文件不存在 */
  bytes: number;
}
interface WorkflowReport {
  /** 两三句话回答用户要的事 */
  conclusion: string;
  findings: {
    /** 位置，如「手机 a414a916」 */
    where: string;
    /** 一句话：发现了什么 */
    what: string;
    /** 证据：命令输出或截图判读 */
    evidence: string;
    /** verified=确定性采样或独立判读确认 */
    status: "verified" | "unconfirmed";
    /** high 只留给崩溃、数据损失或错误结论 */
    severity: "low" | "medium" | "high";
  }[];
  /** 本次运行实际查了什么、怎么查的 */
  verified: string[];
  /** 没查到/查不了的及原因 */
  notCovered: string[];
}