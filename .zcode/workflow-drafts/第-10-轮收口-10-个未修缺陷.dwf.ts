interface ForensicFinding {
  /** 一句话结论：客户端到底读哪些键、缺什么。 */
  conclusion: string;
  /** 证据：文件:行、反汇编地址、命令与输出。 */
  evidence: string;
  /** 是否足以直接改代码。 */
  actionable: boolean;
  /** 不可判定时还缺什么。 */
  missing: string;
}

interface ReviewVerdict {
  /** 取证结论是否站得住。 */
  approved: boolean;
  /** 站不住的点，逐条。 */
  disputes: string[];
  /** 复核后可以交给实施员的最终结论。 */
  corrected: string;
}

interface FixSummary {
  /** 改了哪些文件与函数。 */
  changed: string[];
  /** 自己跑过的验证命令与结果。 */
  verified: string;
  /** 没做完或不敢做的，写清楚。 */
  notes: string;
}

interface DeviceResult {
  /** 组号。 */
  id: string;
  /** 组名。 */
  title: string;
  /** 实机结论。 */
  status: "通过" | "失败" | "阻塞" | "未覆盖";
  /** 四件套证据：截图路径 + logcat 关键行 + requests.log 请求/响应 + L1 前后值。 */
  evidence: string;
  /** 失败/阻塞时下一层该查什么。 */
  next: string;
}

interface CleanupSummary {
  /** 删除的 PNG 数量。 */
  deleted: number;
  /** 保留的文件（应为空）。 */
  kept: string[];
  /** 清单文件路径。 */
  manifest: string;
}

const SHOT_DIR = "docs/shots_r15";

artifact.board("plan10", {
  title: "第 10 轮修复与实机验收状态",
  key: "id",
  status: "status",
  columns: ["通过", "失败", "阻塞", "未覆盖"],
  cardTitle: "title",
  detail: [{ field: "evidence", label: "证据" }],
});

// ---------------------------------------------------------------- 取证
phase("取证：确认客户端要的响应键");
log("四路取证并行：黑卡兑换、赠礼回调、灰域事件入口、建筑与关卡前置");

const shape = agent("响应形状取证员", {
  system:
    "你在 D:/claude/gf/gfserver 做只读取证：读代码、反汇编 tools/_seg_*.bin 与 libil2cpp.so，不写任何文件、不连 adb。" +
    "结论必须落到具体地址或文件行；拿不到证据时结论写不可判定，绝不猜键名。",
});
const eventBuild = agent("事件与建筑取证员", {
  system:
    "你在 D:/claude/gf/gfserver 做只读取证：灰域事件点与 OPS20 建筑的客户端解析链。" +
    "只凭反汇编与 logcat 材料说话；不可判定就写缺什么。",
});
const gaps = agent("缺口取证员", {
  system:
    "你在 D:/claude/gf/gfserver 做只读取证：mission_entrance 与重复掉落转资源的口径。" +
    "没有官方样本或表列就不许编数值，结论写不实现并给依据。",
});

const forensics = await Promise.all([
  shape.ask<ForensicFinding>(
    "【U17 黑卡皮肤兑换】server/handlers.py:1959-2037 的 Dorm/black_exchange 现在只回 dorm_with_user_id，皮肤分支 return 0。" +
      "请用 tools/keyscan.py 与 tools/dis_va.py 找到 RequestBlackCardExchangeRewardHandle / RequestExchangeBlackCard 的 Success 回调，确认它读哪些键、" +
      "item_type==2 时是否要一个对象、对象里要哪些字段（item_id/skin_id/class_id/dorm_with_user_id 逐个判定）。" +
      "同时确认 Dorm/skinToGun 的 RequestSendGift.SuccessJsonHandleData 读哪些键（U04 白屏）。" +
      "给出反汇编地址与每条键的判定。",
  ),
  eventBuild.ask<ForensicFinding>(
    "【U06 灰域事件点】实机点事件节点只弹剧情文字 + 白圈，Daily/eventOption 请求 0 次。" +
      "请反汇编灰域事件 UI（DailyExploreBattleWindow / 事件面板）确认：点击后应当发哪个端点的什么请求体；" +
      "以及 Daily/index 的 daily_map_with_user_info 每个 spot 里 event / event_options 需要什么形状（数组还是对象、option 的键名）。" +
      "【U01 11889 黑屏】再核对 Mission/startMission 的 building_info 与 spot_trans_buiding 键，确认 DeploymentSpotController.CheckBuild → " +
      "DeploymentBuildingController.Init → CheckAnim 这条链上，客户端读的是哪个字段、缺哪个会空指针。",
  ),
  gaps.ask<ForensicFinding>(
    "【4.2 mission_entrance】确认 mission_entrance 对象里 content / mission_entrance_package_id / next_k 三者的来源表：在 port/out/stc/tables2 里能否找到官方样本。" +
      "【U09 重复掉落转资源】在 5207、game_config_info、5209 里找有没有兑换量/转换率；没有就明确写没有，不许编数值。" +
      "两条都要给检索命令与命中结果。",
  ),
]);

phase("独立复核取证结论");
const review = await agent("独立复核员", {
  system:
    "你是没见过上面取证过程的复核员：只拿结论与证据自己重跑一遍关键命令或重读同一地址，判断每条结论是否站得住。" +
    "不要改任何文件。默认怀疑：批准要证据，反驳很容易。",
}).ask<ReviewVerdict>(
  "复核这三条取证结论，逐条自己验一遍：\n" +
    JSON.stringify(forensics, null, 1) +
    "\n输出 approved / disputes / corrected。凡是你自己没能重跑出同样结果的，一律算 dispute。",
);

// ---------------------------------------------------------------- 服务端实施
phase("改服务端并过静态门槛");
const serverFixer = agent("服务端实施员", {
  system:
    "你只改 server/ 下的代码（handlers.py 为主），不碰客户端资源包与清单，不改宿主时钟。" +
    "每个改动都要有取证依据；没有依据的部分不写，留在 notes 里。改完自己跑 py_compile 与 tools/verify_plan2.py，把命令和输出写进 verified。",
});
const serverFix = await serverFixer.ask<FixSummary>(
  "按复核后的取证结论做服务端修复，逐条：\n" +
    "1) U17：Dorm/black_exchange 皮肤分支改成回客户端要的对象形状，保留家具分支原样；同一皮肤重复兑换不重复扣片。" +
    "2) U04：按 RequestSendGift.SuccessJsonHandleData 的实际键补 Dorm/skinToGun 的响应；若证实是纯客户端问题，把结论写进 notes 并不要乱改。" +
    "3) U06：若取证证明事件点需要 startMission 之外的接口或 daily_map_with_user_info 里缺字段，按结论补；若不需改服务端，明确写出来。" +
    "4) E4：给 30 个没有 mall_info.gift 行的 source1 皮肤补行（server/data 下的商城数据），补完确认商城能查到。" +
    "复核结论：\n" +
    review.corrected +
    "\n复核提出的问题：\n" +
    JSON.stringify(review.disputes) +
    "\n四条都要给改动文件:行 + 自测证据。没把握的条款宁可留空并写原因。",
);

const compileGate = await world.run("python", [
  "-m",
  "py_compile",
  "server/handlers.py",
  "server/daily_data.py",
  "server/gfserver.py",
], { output: { tail: 4000 } });
log(`py_compile 退出码 ${compileGate.exitCode}`);

const plan2Gate = await world.run("python", ["tools/verify_plan2.py"], {
  timeoutMs: 900000,
  output: { tail: 6000 },
});
log(`verify_plan2 退出码 ${plan2Gate.exitCode}`);

// ---------------------------------------------------------------- 实机首轮
phase("在 MuMu 上逐组验收");
log("同一台模拟器串行跑：先重启服务端与客户端拉 190223，再逐组验收");

/** 图片预算：provider 单次请求体上限 32MB，base64 截图是唯一会爆的东西。 */
const MEDIA_RULES =
  "【图片预算·硬约束】单次请求体上限 32MB（33554432B），超了整轮永久失败，本轮已因此挂过一次，必须守住。" +
  "①截图先落盘，默认不要 Read 整屏 PNG；判定改用脚本：md5/sha1 去重、逐像素 bbox diff、定点取色、" +
  "python -I -c 调 PIL 裁区域（例：Image.open(p).crop((x0,y0,x1,y1)).resize((480,270)).save(q)）。" +
  "②只有必须人眼看时才 Read，且只看裁到 ≤640×640 的小图；单张 >200KB 的图禁止 Read。" +
  "③整组 Read 的图片总数 ≤ 6 张，同一画面不重复截、不重复看，早先看过的不要回读。" +
  "④logcat / requests.log / l1.json 一律用 grep、sed、python 取行，不要 Read 整文件。" +
  "⑤结论以文字证据为准，截图只做旁证；每条结论至少写清一条可复核的数值或日志行。";

const groups: Array<{ id: string; title: string; brief: string }> = [
  {
    id: "0",
    title: "环境：重启服务端与客户端，拉清单 190223",
    brief:
      "重启服务端（GF_MANIFEST=ResConfigLocal GF_DAILY=1），确认 127.0.0.1:80/443 LISTENING 且进程启动时间晚于 server/handlers.py 的 mtime；" +
      "adb -s 127.0.0.1:16384 上 am force-stop com.sunborn.girlsfrontline.cn 后重新启动，登录到主界面；" +
      "确认 requests.log 里出现新一批 <name>.ab 请求（190223 的 60+80 个地图包重下），且没有同一包无限重试。" +
      "截图存 " + SHOT_DIR + "/r15_0_*.png。通过条件：登录成功、清单版本 190223、无 404 风暴。",
  },
  {
    id: "1",
    title: "U01/U02 活动关卡：11889 黑屏与 11925/11983 加载卡死",
    brief:
      "进溯源回归『杀出重围』(mission 11889)：要求地图区不再是纯黑、出现可部署格、能部署并开始作战；" +
      "若仍黑，抓 logcat 里 CheckBuild → DeploymentBuildingController.Init → CheckAnim 这一段，并读 building_info 的响应实际键。" +
      "再进 11925『揭幕式』与 11983『梦的尽头』，确认不再停在 LoadingScreen/Cutscenes/metro。" +
      "证据四件套：截图 + logcat 关键行 + requests.log 的 Mission/startMission 请求与响应长度 + L1 变化。",
  },
  {
    id: "2",
    title: "U03 图鉴：M887/93R 的 999 与空白立绘、421 剪影",
    brief:
      "图鉴→战术人形，逐一打开 M887(424)、93R(419)、Hi-Point C9(421)：确认编号是否还是 999、大立绘是否出现、nation_US 背景是否出现。" +
      "若立绘恢复但编号仍 999，去 logcat 抓 GunStateController.InitData → GunStateRightSideController.InitView 的 NRE，并读 GunState 面板拿到的 gun 行里 id/uiId 的值。" +
      "对照 402 作为正常样本。",
  },
  {
    id: "3",
    title: "U04/E6 商城皮肤：购买→赠送→解锁不再白屏",
    brief:
      "商城买一件 source1 装扮礼物（若 E4 补行生效，选一个新上架的），买完确认钻石扣减；" +
      "仓库→道具→赠送→选对应人形→确认。要求不再进入纯白页、BACK 可返回、皮肤在衣柜里可见。" +
      "同时看 requests.log 里 Dorm/skinToGun 的响应长度与键，失败时抓 SkinDisplayGiftUIController.LoadGunSkin 与 RequestSendGift.SuccessJsonHandleData 的 NRE。" +
      "并确认 11601..11705 的皮肤 spine 包请求都是 200。",
  },
  {
    id: "4",
    title: "U05 剧情立绘：奇点与三个 NPC 场景",
    brief:
      "重走溯源回归『奇点』(mission 11916) 与涉 NPC-Hopps / Carter / UMP9Mod 的场景，确认立绘是彩色、无纯黑剪影、" +
      "logcat 无 CanEffectType2Continue NRE。至少三帧不同角色立绘要截到。",
  },
  {
    id: "5",
    title: "U06 灰域事件 buff：点开事件点并选出 buff",
    brief:
      "进灰域（当前难度即可）走到环形事件/记录节点，点开并完成一次选择；要求 requests.log 出现 Daily/eventOption 请求、" +
      "L1 daily_event_state 不再是 {}、daily_status_with_user_info.fight_environment_skill 有值；随后打一场战斗，确认技能生效。" +
      "若客户端仍只弹文字 + 白圈，抓点击那一刻的 logcat 与是否有异常，把 Daily/eventOption 请求次数写进证据。",
  },
  {
    id: "6b",
    title: "U08/U07 装甲突击与扫荡、同点再战",
    brief:
      "切难度 4『结晶带』，走到 spot_type=7 的装甲突击点，发 Mission/startMission（ex_mission_id 560146），确认 ticket_info 全 0、" +
      "结算后组件进 vehicle_component_with_user_info、total_ex_num+1；再对同一 mission 发一次 Mission/simu 扫荡，确认 ex_ticket 3→2 且立即重放不重复扣。" +
      "再对普通灰域点做一次同点再战，取普通轮 gift2 与重复掉落的实际数值。" +
      MEDIA_RULES,
  },
  {
    id: "7",
    title: "U18 回归冒烟：六项 + 融合 + 电池 + 灰域入口",
    brief:
      "在当前 HEAD 上重跑：主界面、宿舍（电容容量整数）、商城、编成、普通 14-1..14-4、夜战 14-1..14-4；" +
      "再验融合演习三卡与一次出击结算、侧边栏电池角标与一次领取、灰域四难度卡与一次 resetMap。" +
      "要求与第 9 轮基线一致、无新回退；有异常就写清是哪一项退化。" +
      MEDIA_RULES,
  },
];

const deviceResults: DeviceResult[] = [];
for (const g of groups) {
  log(`实机组 ${g.id}：${g.title}`);
  const r = await agent(`实机组·${g.id}`, {
    system:
      "你是 MuMu 实机验收员，设备固定 adb -s 127.0.0.1:16384（不存在 emulator-5554）。" +
      "禁止改宿主时间；需要换期只能用 GF_CLIENT_NOW 并重启客户端同步。截图存 " + SHOT_DIR + "/ 并在结束时会被删除，所以每条结论必须同时写成文字证据。" +
      "结论只认四件套：截图 + logcat 关键行 + requests.log 请求与响应 + L1 前后值；缺一件就降到阻塞或未覆盖，并把下一层该查什么写进 next。",
  }).ask<DeviceResult>(
    `第 ${g.id} 组「${g.title}」。\n${g.brief}\n返回 id/title/status/evidence/next。`,
  );
  deviceResults.push(r);
  report(r, "plan10");
}

// ---------------------------------------------------------------- 返修
const assetFixer = agent("资产返修员", {
  system:
    "你只改客户端资源包与清单（android3060 下的 .ab、server/data/cdn/ResConfigLocal），不碰 server/*.py。" +
    "改清单必须同步 fileHash/size/resVison 并跑 tools/verify_manifest_full.py；没有源文件的包不许伪造，写进 notes。",
});

let failures = deviceResults.filter((r) => r.status !== "通过");
for (let round = 1; round <= 2 && failures.length > 0; round++) {
  phase("按实机结论返修并复测");
  log(`第 ${round} 轮返修，未通过 ${failures.length} 组`);

  const s = await serverFixer.ask<FixSummary>(
    `第 ${round} 轮返修。这些组没通过：\n${JSON.stringify(failures, null, 1)}\n` +
      "只改服务端能决定的部分；每改一条给文件:行与自测证据。改完刷新服务端进程并确认启动时间晚于文件 mtime。",
  );
  const a = await assetFixer.ask<FixSummary>(
    `第 ${round} 轮返修。这些组没通过：\n${JSON.stringify(failures, null, 1)}\n` +
      "只处理资源/清单能决定的部分（缺包、hasCodes、spine、清单条目）；改完跑 tools/verify_manifest_full.py 并给输出。",
  );
  log(`返修 ${round}：服务端 ${s.changed.length} 处、资产 ${a.changed.length} 处`);

  const retests: DeviceResult[] = [];
  for (const f of failures) {
    const r = await agent(`复测·${f.id}·第${round}轮`, {
      system:
        "你是复测员，设备固定 adb -s 127.0.0.1:16384。只复核这一组没通过的条目，不跑别的组。" +
        "结论同样要四件套；上一轮证据在此：" + f.evidence + "\n" + MEDIA_RULES,
    }).ask<DeviceResult>(
      `复测第 ${f.id} 组「${f.title}」。上一轮结论：${f.status}；下一层线索：${f.next}。` +
        "先确认服务端是返修后的进程（启动时间晚于 handlers.py mtime），再复现；返回新的 status 与完整证据。",
    );
    retests.push(r);
    report(r, "plan10");
  }
  failures = retests.filter((r) => r.status !== "通过");
}

// ---------------------------------------------------------------- 门槛与报告
phase("最终门槛与报告");
const finalCompile = await world.run("python", [
  "-m",
  "py_compile",
  "server/handlers.py",
  "server/daily_data.py",
  "server/gfserver.py",
  "server/state.py",
], { output: { tail: 4000 } });
const finalPlan2 = await world.run("python", ["tools/verify_plan2.py"], {
  timeoutMs: 900000,
  output: { tail: 6000 },
});
const finalDaily = await world.run("python", ["tools/verify_daily.py"], {
  timeoutMs: 600000,
  output: { tail: 6000 },
});
const finalManifest = await world.run("python", ["tools/verify_manifest_full.py"], {
  timeoutMs: 900000,
  output: { tail: 6000 },
});
const manifestInspect = await world.run(
  "python",
  ["tools/manifest_diff.py", "--inspect", "server/data/cdn/ResConfigLocal"],
  { output: { tail: 4000 } },
);
log(
  `门槛：py_compile=${finalCompile.exitCode} verify_plan2=${finalPlan2.exitCode} verify_daily=${finalDaily.exitCode} manifest=${finalManifest.exitCode} inspect=${manifestInspect.exitCode}`,
);

const gatesLine =
  `py_compile=${finalCompile.exitCode}、verify_plan2=${finalPlan2.exitCode}、verify_daily=${finalDaily.exitCode}、` +
  `verify_manifest_full=${finalManifest.exitCode}、manifest_diff --inspect=${manifestInspect.exitCode}`;

const written = await agent("报告员", {
  system:
    "你只写 docs/ 下的报告与状态 JSON，不改代码、不连 adb。" +
    "纪律：每条结论必须带四件套里的至少两项（logcat/requests.log/L1/截图路径），截图稍后会被删除，所以关键数值必须写进正文；" +
    "禁止出现「未复测」这种收尾状态——没跑就写失败并给下一层定位，跑过就写结论。",
}).ask<string>(
  "写第 10 轮报告：docs/WORKFLOW_FIX_REPORT_10.md 与 docs/workflow_fix_report_10_status.json。" +
    "条目只有三种终态：实机通过 / 明确不实现（附证据与理由）/ 新开副本（写清是哪一层）。\n" +
    `门槛：${gatesLine}\n` +
    `取证：${JSON.stringify(forensics, null, 1)}\n` +
    `复核：${JSON.stringify(review, null, 1)}\n` +
    `服务端修复：${JSON.stringify(serverFix, null, 1)}\n` +
    `实机：${JSON.stringify(deviceResults, null, 1)}\n` +
    `最终未通过：${JSON.stringify(failures, null, 1)}\n` +
    "返回两个文件的路径与一句话结论。",
);

// ---------------------------------------------------------------- 清理截图
phase("清理本轮截图");
const cleanup = await agent("截图清理员", {
  system:
    "你只删 " + SHOT_DIR + " 下的 PNG 并写清单，不改别的文件。" +
    "删除前先把 文件路径/md5/用途 写进 docs/screenshot_cleanup_manifest_r15.txt，删完统计数量与释放字节。",
}).ask<CleanupSummary>(
  "把 " + SHOT_DIR + " 及本机其它新增的实机截图全部删除（用户要求清理所有截图），只保留清单文本。" +
    "返回 deleted/kept/manifest。",
);

// ---------------------------------------------------------------- 交付
const allFindings = deviceResults
  .map((r) => `- [${r.status}] ${r.id} ${r.title}：${r.evidence}`)
  .join("\n");
try {
  await artifact.file("report", "docs/WORKFLOW_FIX_REPORT_10.md", {
    title: "第 10 轮修复与实机验收报告",
    description: "U01–U20 的收口结果：每条给的证据、门槛，以及仍未闭环的层。",
    primary: true,
  });
} catch {
  await artifact.markdown(
    "report-fallback",
    [
      "# 第 10 轮修复与实机验收",
      "",
      `门槛：${gatesLine}`,
      "",
      "## 实机结论",
      allFindings,
      "",
      `截图清理：删除 ${cleanup.deleted} 张，清单 ${cleanup.manifest}`,
    ].join("\n"),
    { title: "第 10 轮修复与实机验收报告" },
  );
}

return {
  conclusion:
    `第 10 轮收口完成：服务端改动 ${serverFix.changed.length} 处，实机 ${deviceResults.filter((r) => r.status === "通过").length}/${deviceResults.length} 组通过，` +
    `最终仍未通过 ${failures.length} 组（${failures.map((f) => f.id).join("、") || "无"}）。` +
    `门槛 ${gatesLine}；报告 ${written}；删除截图 ${cleanup.deleted} 张。`,
  findings: [
    ...deviceResults.map((r) => ({
      where: `${SHOT_DIR}/（已清理）`,
      what: `${r.id} ${r.title}：${r.status}`,
      evidence: r.evidence,
      status: (r.status === "通过" ? "verified" : "unconfirmed") as "verified" | "unconfirmed",
      severity: ("high" as "low" | "medium" | "high"),
    })),
  ],
  verified: [
    `py_compile 退出码 ${finalCompile.exitCode}`,
    `verify_plan2 退出码 ${finalPlan2.exitCode}`,
    `verify_daily 退出码 ${finalDaily.exitCode}`,
    `verify_manifest_full 退出码 ${finalManifest.exitCode}（${finalManifest.stdout.trim().slice(-260)}）`,
    `manifest_diff --inspect 退出码 ${manifestInspect.exitCode}`,
    `截图清单 ${cleanup.manifest}：删除 ${cleanup.deleted} 张，保留 ${cleanup.kept.length} 个`,
  ],
  notCovered: failures.map((f) => `${f.id} ${f.title}：${f.next}`),
};
