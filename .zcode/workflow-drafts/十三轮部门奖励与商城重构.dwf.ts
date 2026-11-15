// ============ 常量 ============
const ADB = "D:\\claude\\通用目录\\.tools\\platform-tools\\adb.exe";
const SERIAL = "127.0.0.1:16384";
const CLIENT = "com.sunborn.girlsfrontline.cn";
const SERVER = "com.gfserver.phone.debug";
const TMP = "D:\\claude\\gf\\.tmp\\round13";
const GF = "D:\\claude\\gf\\gfserver";
const DEV_SERVER = `/sdcard/Android/data/${SERVER}/files/gfserver`;
const DEV_NEW = `/sdcard/Android/data/${CLIENT}/files/Android/New`;
const TEXT_AB = "7e2f43c11be5882912e64c4708df74aeassettexttable.ab";

// ============ 铁律 ============
const COMMON = `
【项目】少女前线私服 ${GF}，MuMu 模拟器 ${SERIAL}（1920x1080，adb root 可用）。

【铁律，违反即失败】
1. 不改 .so、不改客户端 APK、不动 604 条语音、绝不生成 *.acb.bytes（同名会遮蔽 .acb）。
2. 改任何文件前先备份到 ${TMP}\\ 并记录 sha256。备份文件名不要用时间戳（自己起语义名）。
3. 绝对不许 mute 或调低 Windows 宿主任何音频会话音量。禁止桌面鼠标 / Computer Use / 窗口自动化。
4. 设备操作只用 adb：${ADB} -s ${SERIAL} shell input tap/swipe/text/keyevent + screencap。
   截图判读完立刻删，删前把路径和字节数写进日志。
5. 服务端出站请求 URL 仅允许 http/https，校验 host，拒绝 localhost/环回/私有/保留地址。
6. 不伪造：跑不通、测不出、进不去，都如实写进 issues，不要用推测填空。
7. Git Bash 里 adb 命令前加 export MSYS2_ARG_CONV_EXCL='*'。
8. 绝对不要删 ${DEV_SERVER}.unzip-ok —— 删了会把推送的 Python 和玩家存档一起冲回 2026-11-07 快照。
9. Python 一律用 python -I 跑，cwd 放 ${TMP}（不要 cd 进 server\\data 或 gfport\\port）。
10. 思考全程中文，输出用中文。

【已知事实，别再重复调查】
- 客户端商品名 = labels[giftbag_name]，查客户端 mall 文本表。文本表在
  ${GF}\\server\\data\\cdn\\android3060\\${TEXT_AB} 内的 assets/resources/dabao/table/mall.txt，
  UTF-8 明文、一行一条 key,value、只按第一个逗号切分、无表头、4609 行。
  key 格式 = mall-1 加 id 七位零填充（id=1 得到 mall-10000001）。
- 上一轮加的 98001-98060 全是错的：那是 5137 type=21 的钻石标价礼包。
  正确对位：军需 2000 = 5137 type=4 钻石充值档位（60/300/680/1680/3280/6480）；
  特供树下月卡 = 2002 的 type=5（monthlycard1/2/3）。
- 客户端军需/特供页原本由 getProducts（人民币商品）加 5137 查表供货；私服只有 3 个占位 IAP 商品，
  所以这两页本来就空。官方 samples.json 里 2000/2002/6003 都是 0 行。
- mall_info 34 列无法表达月卡语义，用固定 id 白名单识别：98007/98008/98009 对应 monthlycard1/2/3。
- handlers.py 的 _grant_good（约 5633-5661 行）完全不看 gem 列，需要补。
- Mall/gemToGiftbag 的响应只能是 status:1，塞 prize 会让客户端 Package.GetPackage 抛异常。
- 改服务端 Python 不需要重打 APK：launcher.py 把工作目录插进 sys.path[0]，runpy 读磁盘文件。
- 部门奖励：5113 部门树 37 行、5114 部门等级奖励 128 行、5184 部门等级 98 行、
  5084 执行方针 35 行。这四张表在 server\\data\\cdn\\stc_package.zip 里（不是 data\\stc 下的 json），
  用 handlers.py 的 _stc_zip_rows(table_id) 读。5079 奖品全表在 server\\data\\stc\\prize_all.json。
- L1 的 org_bounty_with_user 有 123 行（get_time 为 0 表示未领），org_department_info 8 行。
  8 个部门 id 101-108，未领数分别 6/14/15/12/10/7/8/11。
`;

interface Backup {
  /** 备份文件落在哪里。 */
  path: string;
  /** 原文件路径。 */
  source: string;
  /** 字节数。 */
  bytes: number;
  /** sha256。 */
  sha256: string;
}

interface Baseline {
  /** 设备与 host 的 handlers.py / gfserver.py / state.py 逐文件 diff 摘要。 */
  deviceDiff: string;
  /** 备份清单。 */
  backups: Backup[];
  /** keyscan 解出的单条领取响应键名；跑不出来就空数组。 */
  receiveKeys: string[];
  /** keyscan 解出的全部领取响应键名。 */
  receiveAllKeys: string[];
  /** keyscan 是否成功。 */
  keyscanOk: boolean;
  /** 5114 表 quantity 列的口径判断与依据。 */
  quantityVerdict: string;
  /** 遇到的问题。 */
  issues: string[];
}

interface ServerFix {
  /** 新增或改动的 handler，每条写成 函数名 / 文件:行号 / 一句话作用。 */
  handlers: string[];
  /** Fetter 两个领取端点的实现与响应形状。 */
  fetter: string;
  /** _grant_good 的 gem 与月卡分支。 */
  grantGood: string;
  /** /admin 路由清单与页面功能。 */
  adminRoutes: string[];
  /** 本地自测的实测输出摘要。 */
  selfTest: string;
  /** 备份文件路径。 */
  backups: string[];
  /** 没做成或没验证的。 */
  issues: string[];
}

interface MallFix {
  /** mall_info 最终条数与各页签分布。 */
  counts: string;
  /** 新加的 9 条商品逐条说明。 */
  newItems: string;
  /** 文本表注入结果：加了几条 key、包大小与 sha256 变化。 */
  textTable: string;
  /** 清单刷新结果：resVison、resname、verify_manifest_full 结论。 */
  manifest: string;
  /** 静态自检结果。 */
  staticCheck: string;
  /** 备份文件路径。 */
  backups: string[];
  /** 没做成或没验证的。 */
  issues: string[];
}

interface DeployResult {
  /** 推到设备的文件与 sha256 校验。 */
  pushed: string[];
  /** 服务端重启与监听状态。 */
  serverUp: string;
  /** 客户端是否弹更新并重下文本表。 */
  clientUpdate: string;
  /** 没做成的。 */
  issues: string[];
}

interface Acceptance {
  /** 单条领取：请求、发放、界面变化。 */
  receiveOne: string;
  /** 全部领取：8 个部门角标是否清空。 */
  receiveAll: string;
  /** 军需页：6 档钻石与购买结果。 */
  military: string;
  /** 特供月卡：3 张卡与购买结果。 */
  monthCard: string;
  /** 商品名是否都显示中文。 */
  itemNames: string;
  /** 管理页：勾选、保存、恢复。 */
  adminPage: string;
  /** 回归：原有页签、604 条语音、bytes 计数。 */
  regression: string;
  /** 六项是否全过。 */
  pass: boolean;
  /** 没做成的。 */
  issues: string[];
}

interface Finding {
  /** 文件路径或位置，带行号时写成 path:line。 */
  where: string;
  /** 一句话说清是什么问题或发现了什么。 */
  what: string;
  /** 支撑证据：读到的行、跑过的命令与输出。 */
  evidence: string;
  /** verified 表示被独立子代理或确定性命令确认过；unconfirmed 表示未确认。 */
  status: "verified" | "unconfirmed";
  /** 严重程度。high 只留给数据丢失、崩溃或结果错误。 */
  severity: "low" | "medium" | "high";
}

interface AuditResult {
  /** 两三句话回答用户问的四件事。 */
  conclusion: string;
  findings: Finding[];
  /** 这一轮实际跑过哪些检查、怎么跑。 */
  verified: string[];
  /** 没看或没法查的部分，以及原因。 */
  notCovered: string[];
}

// ============ 看板与产物 ============
artifact.table("round13-progress", {
  title: "十三轮阶段流水",
  columns: [
    { field: "stage", label: "阶段" },
    { field: "status", label: "状态" },
    { field: "note", label: "说明" },
  ],
});

artifact.table("round13-items", {
  title: "十三轮七项验收",
  columns: [
    { field: "item", label: "验收项" },
    { field: "result", label: "结果" },
    { field: "pass", label: "判定" },
  ],
});

// ============ 阶段一：基线与备份 ============
phase("核对设备基线并备份");
log("正在拉取设备上的 Python 文件，并解析领取响应的键名");

const baseline = await agent(
  "基线员",
  "你是这个私服项目的取证工程师。只做只读调查和备份，不改任何业务文件。如果某个检查跑不通，如实说，不要猜。",
).ask<Baseline>(`${COMMON}

## 你的任务：建立本轮改码基线

### 1. 拉设备上的 Python 文件，与 host 逐文件对比
上一轮记录显示 APK 内 server.zip 的 gfserver.py 可能比 host 旧。如果以 host 为基线改再 push，
会把设备侧已有的修复冲掉。所以必须先看清楚。

执行（Git Bash）：
  export MSYS2_ARG_CONV_EXCL='*'
  mkdir -p ${TMP}
  ${ADB} -s ${SERIAL} pull ${DEV_SERVER}/handlers.py ${TMP}/dev_handlers.py
  ${ADB} -s ${SERIAL} pull ${DEV_SERVER}/gfserver.py ${TMP}/dev_gfserver.py
  ${ADB} -s ${SERIAL} pull ${DEV_SERVER}/state.py ${TMP}/dev_state.py

然后与 ${GF}\\server\\ 下同名文件 diff，逐文件给出字节数、sha256、diff 行数，
以及差异落在哪些函数/哪些行（只给结论，不要贴整段 diff）。

结论决定改码基线：**以设备版本为基线**。把设备版本拷成 ${TMP}\\base_handlers.py、
base_gfserver.py、base_state.py。

### 2. 备份所有要改的文件到 ${TMP}\\
每个都记 sha256 与字节数：
- ${GF}\\server\\data\\cdn\\android3060\\${TEXT_AB}（3,019,662 字节，sha256 以 103fb33b 开头，目前无任何备份，最重要）
- ${GF}\\server\\data\\cdn\\ResConfigLocal（清单）
- ${GF}\\server\\data\\stc\\mall_info.json（当前是 631 行 showcase）
- 设备上的 ${DEV_SERVER}/data/cdn/ResConfigLocal、data/stc/mall_info.json（adb pull 备份）
- 完整 4639 行原表：从 D:\\claude\\gf\\.tmp\\shop12\\backups\\mall_info.json.host_orig_20261110_160730.bak 复制一份过来

### 3. 解析领取响应的精确键名（本轮唯一未定的契约）
客户端两个领取方法的符号：
- RequestFetterReceiveOrgBounty::SuccessJsonHandleData  midx=109620  VA=0x2b20df8
- RequestFetterReceiveOrgBountyAll::SuccessJsonHandleData  midx=109623  VA=0x2b214c0

跑：
  cd ${GF} && python -I tools/keyscan.py 109620
  cd ${GF} && python -I tools/keyscan.py 109623
  cd ${GF} && python -I tools/keyscan.py 109603

109603 是对照组：orgInfo 应该能解出 fetter_with_user 等 5 个键，用它判断 keyscan 在这个 build 上到底work不work。

如果磁盘方法体加密（返回 0 行），改用：
  cd ${GF} && python -I tools/_round3/keyscan_bytes.py 0x2b20df8 0x440 --all
（需要 adb、客户端 PID 和基址。先 adb shell pidof ${CLIENT}，基址按该工具 docstring 取 0x400023a00000）

把解出的键名原样填进 receiveKeys / receiveAllKeys。解不出来就 keyscanOk 写 false 并在 issues 里
写清卡在哪一步（不要猜、不要编）。

### 4. 核对 5114 的 quantity 口径
读 server\\data\\cdn\\stc_package.zip 里的 5114 表（可参考 handlers.py 的 _stc_zip_rows 逻辑，
或自己解 zip），打印 10 行样例（列：id, org_id, reward, quantity, organization_level），
并把每行的 reward 去 prize_all.json 反查内容。

判断 quantity 到底是「发几份」还是别的（比如「该等级需要多少经验」或「展示用数量」）。
给出判断和依据，写进 quantityVerdict。后面实现要用；判断错了实机会爆量。

## 输出
按 Baseline 结构返回。issues 里必须写明：
- 设备与 host 是否有差异、以哪边为基线
- keyscan 是否成功、卡在哪
- 文本表备份是否成功`);

report(
  { stage: "基线与备份", status: "完成", note: baseline.deviceDiff.slice(0, 160) },
  "round13-progress",
);

// ============ 阶段二：服务端代码 ============
phase("修好部门奖励领取与商城管理能力");
log("正在写 Fetter 领奖 handler、gem 与月卡分支、管理页路由");

const serverFix = await agent(
  "服务端工程师",
  "你是这个私服项目的服务端开发。改 Python 代码，写完必须自测。不要碰客户端资源。如果某个契约拿不准，如实写进 issues，不要编。",
).ask<ServerFix>(`${COMMON}

## 前置：改码基线
${baseline.deviceDiff}

**改码基线是 ${TMP}\\base_handlers.py 与 base_gfserver.py（设备版本），不是 host 版本。**
改完写到 ${TMP}\\，同时也更新 ${GF}\\server\\ 下的 host 版本保持一致（阶段四会部署）。

## 任务一：部门奖励领取（这是「图鉴里奖励无法领取」的真根因）

服务端只实现了 Fetter/orgInfo，从来没实现这两个领取端点，客户端请求落到未注册兜底。

### keyscan 结果
- receiveOrgBounty 响应键名：${JSON.stringify(baseline.receiveKeys)}
- receiveAllOrgBounty 响应键名：${JSON.stringify(baseline.receiveAllKeys)}
- keyscan 成功：${baseline.keyscanOk}
- quantity 口径：${baseline.quantityVerdict}

如果 keyscanOk 为 false，用保守方案：响应带回 org_bounty_with_user 与 org_department_info
（这两个键在 metadata 字面量里确实存在），外加一个 package 字段装奖励。
实机验证时再按 logcat 调。**不要把猜测写成已验证。**

### 实现
在 handlers.py 的 Fetter/orgInfo 附近新增两个 handler：

1) Fetter/receiveOrgBounty
   - 请求体：{"id": 5114 表行的 id}（客户端 RequestFetterReceiveOrgBounty 只有一个 int 字段 id）
   - 校验：该 id 在 L1 的 org_bounty_with_user 里存在且 get_time 为 "0"
   - 发奖：用 _stc_zip_rows(5114) 查这条拿 reward（5079 奖包 id）与 quantity，
     走 _grant_prize(d, reward, quantity) 或 _grant_prize(d, reward, 1)
     —— 按 quantityVerdict 的判断，拿不准就先用乘 1 并在 issues 写明
   - 落盘：把该行 get_time 改成当前 Unix 秒
   - 响应：按 keyscan 结果；保守方案见上

2) Fetter/receiveAllOrgBounty
   - 请求体：{"id": 部门 id 101-108, "lev": 当前等级}
   - 遍历 5114 里 org_id 等于 id 且 organization_level 小于等于 lev 的全部行，
     对每条在 L1 里 get_time 为 "0" 的行逐条发奖并改 get_time
   - 响应同上，另带汇总

3) 注意：L1 的 org_bounty_with_user 只有 123 行（比 5114 少 5 行，正好是当前等级以上的下一级）。
   **只处理 L1 已有的行，不自动补行。**

4) 参考实现：_prize_package(prize_id) 在约 5318 行，_grant_package(d, pkg) 在约 4097 行，
   _grant_prize 在约 5586 行。动手前先读这三段。

## 任务二：钻石入账（军需页 1 钻买 N 钻）

_grant_good（约 5633-5661 行）完全不看 gem 列。在四资源之后、item_ids 之前插入：

  gv = int(good.get("gem") or 0) * num
  if gv:
      state.add_res(d, gem=gv)
      got.append({"gem": gv})

state.add_res 写 user_info.gem（state.py:107-113），客户端重登读档可见。

## 任务三：月卡延期（特供页 1 钻买月卡）

34 列无法表达月卡语义，用固定 id 白名单。在 _grant_good 里加（放在 gem 之后）：

  _MONTHCARD_IDS = {"98007": "1", "98008": "2", "98009": "3"}
  mc = _MONTHCARD_IDS.get(str(good.get("id")))
  if mc:
      now = int(time.time())
      key = "monthlycard%s_end_time" % mc
      cur = int((d.get("user_info") or {}).get(key) or 0)
      new = max(cur, now) + 30 * 86400
      state.add_res(d, **{key: str(new)})
      got.append({"monthcard": mc, "end_time": new})

monthlycardN_end_time 在 L1 的 user_info 下，Mall/staticTables 每次请求都重新读并透传
（约 5545-5547 行），所以改完下次进商城就能看到剩余时间。

## 任务四：商城管理页（用户要的「切换商店物品的入口」）

在 gfserver.py 的 _do_route（约 598-681 行）加分支。管理页只绑 127.0.0.1:8080，手机本机能开。

- GET /admin/mall 返回内嵌单文件 HTML（无外部依赖、无 CDN、内联 CSS 和 JS）
- GET /admin/api/state 返回 JSON：
  pages 是 [{id, cn, count}]，items 是 [{id, name, page, price, type}]，另有 full_available 布尔
  名字从 data/stc/mall_labels.json 读（本阶段生成，见下）
- POST /admin/api/apply 收 {"keep": ["id1","id2",...]}：
  按 keep 过滤当前 mall_info 写成新表（先备份成 mall_info.auto.bak），返回 {"ok": true, "rows": N}
- POST /admin/api/restore 用 data/stc/mall_info_full.json 覆盖当前表

页面功能（这是给用户看的，要好用）：
- 左侧 29 个页签（中文名），显示每个页签当前商品数
- 右侧商品列表：勾选框、id、中文名、价格、类型
- 搜索框（按 id / 中文名 / 价格）
- 全选本页 / 反选 / 只看已选
- 保存按钮（走 /admin/api/apply）、一键恢复完整商城按钮（走 /admin/api/restore）
- 保存后提示「已生效，重开商城即可看到」

保存靠 stc() 的 mtime 热加载立即生效（handlers.py:89-103），不用重启服务端。

### 生成 data/stc/mall_labels.json
从 ${GF}\\server\\data\\cdn\\android3060\\${TEXT_AB} 的 mall 文本表与 mall_classification 表提取
（用 UnityPy，参考 tools/mall_admin/build_index.py:186-213 的 _textasset_text 与 parse_kv_table）。
格式：{"mall": {"mall-10000001": "", ...}, "cls": {"mall-classification-10002000": "军需", ...}}
写到 ${GF}\\server\\data\\stc\\mall_labels.json，约 200KB。

同时把完整 4639 行原表复制成 ${GF}\\server\\data\\stc\\mall_info_full.json。

## 自测（必须做，不许跳过）
改完不要只靠肉眼。至少跑：

1) 语法检查
  python -I -m py_compile <改过的 handlers.py> <改过的 gfserver.py>

2) 函数级单测（不起服务端）
  - import 改过的 handlers，先调一次 fetter_org_info 确认没崩
  - 造一个假 good {"gem":"60","gemprice":"1"}，调 _grant_good，检查 d["user_info"]["gem"] 增加了 60
  - 造 {"id":"98007","gemprice":"1"}，检查 monthlycard1_end_time 变成 now+30 天
  - 领奖：用真实的 5114 某行 + 一份 l1 副本，调新 handler，检查 get_time 被写了、奖励进了返回的 got
  把实测输出摘要写进 selfTest。

3) 如果单测要起服务端，用 8080 端口（launcher.py 的默认），不要抢 80/443。

## 输出
按 ServerFix 结构返回。issues 写明：quantity 最终用了乘几、keyscan 缺失时怎么兜的、
自测覆盖了什么没覆盖什么。`);

report(
  { stage: "服务端代码", status: "完成", note: serverFix.handlers.join("；").slice(0, 160) },
  "round13-progress",
);

// ============ 阶段三：数据与文本表 ============
phase("校正军需特供商品并补上中文名");
log("正在重生成 mall_info，并往客户端文本表注入 9 条中文名");

const mallFix = await agent(
  "商城数据工程师",
  "你是这个私服项目的资源与数据工程师。改数据文件和客户端文本表，改前必须备份。改客户端资源前先把原件拷两份。",
).ask<MallFix>(`${COMMON}

## 任务一：重生成 mall_info（替换掉上一轮错误的 60 条）

### id 规划
| id 段 | 页签 | 内容 | 条数 |
|---|---|---|---|
| 98001-98006 | 2000 军需 | 钻石 60/300/680/1680/3280/6480，各 gemprice 为 1 | 6 |
| 98007-98009 | 2002 月卡 | 钻石/物资/自律月卡，各 gemprice 为 1 | 3 |
| 98031-98060 | 6003 补给 | 沿用上一轮的 30 条（prize 已核实可发放） | 30 |

### 新 9 条的字段
- type 为 "8"、pay_type 为 "0"、itemprice 为 "0"、quota 为 "2001"
- event_code 为 "0"（不要用 dailyGiftbag，避免每日限购）
- gemprice 为 "1"
- original_price 等于原档位价（钻石档 60/300/680/1680/3280/6480；月卡按 300）
- giftbag_name 为 mall-100 加 7 位零填充 id
- 军需 6 条要填 gem 列，等于对应钻石数（服务端新分支按这列发钻）
- classification_id：军需 "2000"、月卡 "2002"、补给 "6003"
- 其他列照抄现有行的格式（含空串）

### 处理上一轮
当前 ${GF}\\server\\data\\stc\\mall_info.json 是 631 行 showcase，里面有错误的 98001-98060。
把它们全部删掉，按新规划重建：保留原 571 条（非 98000 段的行），加新的 9 条与补给 30 条。

补给 30 条从上一轮的 98031-98060 原样保留（prize_id 与 original_price 不变）。

### 工具
改写 ${GF}\\tools\\mall_admin\\apply.py 的军需/特供段（现在写死 type=21），加一个 --mode official 走新规则。
同时修掉它现有的幂等 bug：occupancy 检查读的 ORIG_BACKUP 路径不存在（apply.py:50），
改成指 ${TMP} 下的原表备份。要求：**同一份输入跑两遍结果完全一致。**

### 校验（必须）
- 统计最终条数与各页签分布，打印出来
- 98001-98009 逐条打印完整 34 列
- 确认没有任何 type 为 9 的行（客户端 CreateGood 会 NRE）
- 确认总行数不超过 700（页面限流目标 600 到 700）
- 军需 6 条的 gem 列确实是 60/300/680/1680/3280/6480

## 任务二：往客户端文本表注入 9 条中文名

### 目标包
${GF}\\server\\data\\cdn\\android3060\\${TEXT_AB}
（3,019,662 字节，m_Name 是 asset_texttable，177 个 TextAsset，
mall 表在 assets/resources/dabao/table/mall.txt）

**先确认阶段一已备份。如果没有，现在立刻备份再动手。**

### 新工具 tools/inject_mall_labels.py
1. UnityPy 打开包，找 m_Name 等于 mall 的 TextAsset
2. 先检查 9 个 key 是否已存在（幂等：重跑不重复加）
3. 在 m_Script 末尾追加（UTF-8、一行一条、值里不要出现换行）：
mall-10098001,60钻石
mall-10098002,300钻石
mall-10098003,680钻石
mall-10098004,1680钻石
mall-10098005,3280钻石
mall-10098006,6480钻石
mall-10098007,钻石月卡（30天）
mall-10098008,物资月卡（30天）
mall-10098009,自律月卡（30天）

4. env.file.save(packer="lz4")。**不需要重建 CAB**：只改 TextAsset 的 m_Script，
   沿用原 CAB 名与容器路径，和 tools/patch_cdn_lua.py 同一个模式。
   tools/synth_he.py 的三条硬约束本次一条都不涉及。
5. 重开包验证：mall 表从 4609 行变成 4618 行，新 9 个 key 能读出中文值，
   其余 4609 行内容完全没变（拿备份逐行 diff）

### 清单刷新
跑 ${GF}\\tools\\refresh_bundle_entry.py --bundle asset_texttable
（换新的 hashString 与 resname 逼客户端重下，resVison 加 1）
再跑 ${GF}\\tools\\verify_manifest_full.py，要求 6321/6321 ok、退出码 0。

如果 refresh_bundle_entry.py 对 assettexttable 报错，读它源码看限制，如实写进 issues，
不要手改清单硬凑。

## 输出
按 MallFix 结构返回。issues 写明：apply.py 幂等是否真的验证过、文本表注入后包大小与 sha256 变化、
verify_manifest_full 的具体数字。`);

report(
  { stage: "数据与文本表", status: "完成", note: mallFix.counts.slice(0, 160) },
  "round13-progress",
);

// ============ 阶段四：部署 ============
phase("部署到设备并触发客户端更新");
log("正在推文件、重启服务端、让客户端重下文本表");

const deploy = await agent(
  "部署员",
  "你是这个私服项目的部署工程师。只做推送与重启，发现异常就停下如实报告，不要自己改代码去绕。",
).ask<DeployResult>(`${COMMON}

## 前置
- 服务端代码在 ${GF}\\server\\ 下已改好（阶段二）
- 数据：${GF}\\server\\data\\stc\\mall_info.json（新）、mall_info_full.json、mall_labels.json
- 文本表：${GF}\\server\\data\\cdn\\android3060\\${TEXT_AB}（已注入）
- 清单：${GF}\\server\\data\\cdn\\ResConfigLocal（已刷）

## 步骤

### 1. 推 Python
  export MSYS2_ARG_CONV_EXCL='*'
  ${ADB} -s ${SERIAL} push ${GF}\\server\\handlers.py ${DEV_SERVER}/handlers.py
  ${ADB} -s ${SERIAL} push ${GF}\\server\\gfserver.py ${DEV_SERVER}/gfserver.py
  ${ADB} -s ${SERIAL} push ${GF}\\server\\state.py ${DEV_SERVER}/state.py

每个 push 完做 sha256 对比（adb shell sha256sum 对本地 sha256sum）。
顺手删掉设备上的 __pycache__ 下 handlers 相关的 pyc（CPython 按 mtime 与 size 判失效，删掉更稳）。

### 2. 推数据
- ${GF}\\server\\data\\stc\\mall_info.json 推到 ${DEV_SERVER}/data/stc/mall_info.json
- mall_info_full.json 推到 ${DEV_SERVER}/data/stc/mall_info_full.json
- mall_labels.json 推到 ${DEV_SERVER}/data/stc/mall_labels.json
- ${GF}\\server\\data\\cdn\\ResConfigLocal 推到 ${DEV_SERVER}/data/cdn/ResConfigLocal
- ${GF}\\server\\data\\cdn\\android3060\\${TEXT_AB} 推到 ${DEV_SERVER}/data/cdn/android3060/${TEXT_AB}

逐个 sha256 校验。
注意：文本表文件名里的 hash 前缀可能因为 refresh_bundle_entry 改了 resname 而变化，
但服务端是按内容名后缀兜底匹配的（gfserver.py:490-511），文件名保持原样即可。

### 3. 重启服务端
  ${ADB} -s ${SERIAL} shell am force-stop ${SERVER}
  ${ADB} -s ${SERIAL} shell am start -n ${SERVER}/com.gfserver.phone.MainActivity

然后截图看界面，点「启动」按钮（坐标先用 uiautomator dump 找，不要猜）。
确认三件事：
- ${ADB} -s ${SERIAL} shell pidof ${SERVER} 有值
- ${ADB} -s ${SERIAL} shell cat /proc/net/tcp 里 8080 是 LISTEN（十六进制 1F90）
- adb logcat 里 Python 启动无异常（grep Traceback / ImportError / SyntaxError）

### 4. 让客户端重下文本表
resVison 变了，客户端重开应该弹更新框。如果没弹：
  ${ADB} -s ${SERIAL} shell am force-stop ${CLIENT}
  ${ADB} -s ${SERIAL} shell am start -n ${CLIENT}/com.unity3d.player.UnityPlayerActivity

启动后看是否弹「资源更新」框，点确认，等下载完成（3MB 很小）。
如果下载卡住或报错，如实记进 clientUpdate，**不要硬等超过 5 分钟**。

### 5. 管理页冒烟
先试设备本机：
  ${ADB} -s ${SERIAL} shell curl -s http://127.0.0.1:8080/admin/mall

如果设备上没有 curl，用 PC 端转发：
  ${ADB} -s ${SERIAL} forward tcp:8080 tcp:8080
  然后 curl -s http://127.0.0.1:8080/admin/api/state

确认返回 HTML / JSON 而不是 404。

## 输出
按 DeployResult 结构返回。每个 push 的 sha256 都要列出。
issues 写明：哪个文件推失败、服务端有没有起来、客户端有没有弹更新、管理页通不通。`);

report(
  { stage: "部署", status: "完成", note: deploy.serverUp.slice(0, 160) },
  "round13-progress",
);

// ============ 阶段五：实机验收 ============
phase("实机逐项验收四个问题");
log("正在逐项点验：部门奖励、军需钻石、特供月卡、商品名、管理页");

const acceptance = await agent(
  "实机验收员",
  "你是这个私服项目的实机验收工程师。只用 adb 操作，每一项都要有可复现的证据。没测的绝不写成通过。",
).ask<Acceptance>(`${COMMON}

## 前置
- 服务端已部署并重启（阶段四）
- 客户端已重下文本表
- 设备：MuMu ${SERIAL}

## 七项验收，逐项做，每项都要给证据

### 1. 部门奖励单条领取（用户说的「图鉴里的奖励无法领取」）
入口：先摸索。上一轮记录是从主界面进入某个菜单，本轮要找的是
「内部一览」或「执行方针总览」，8 个部门带橙色「可领取」角标。
用 uiautomator dump 搜文本定位，不要靠猜坐标。

步骤：
- 清空 logcat：${ADB} -s ${SERIAL} logcat -c
- 进入该界面，点某个部门（比如「前线战备队」），点第 1 级右边的黄色「领取」
- 截图判读：按钮是否变成已领、角标是否消失
- 拉日志：${ADB} -s ${SERIAL} logcat -d > ${TMP}\\logcat_receive1.txt
- grep Fetter/receiveOrgBounty，确认客户端确实发出了请求
- 查 ${GF}\\server\\logs\\requests.log 最后几十行，确认服务端收到并且**不是未注册兜底**
- 查 l1.changes.log 确认有发放记录
- adb pull 设备 l1.json，检查该 org_bounty_id 的 get_time 从 "0" 变成非 0

### 2. 全部领取
- 点底部「全部领取」
- 截图判读：该部门所有等级都变已领
- 返回上一页，看该部门角标是否消失
- logcat 与 requests.log 确认 Fetter/receiveAllOrgBounty 不是兜底
- 对另外 7 个部门重复，确认 8 个角标全清

### 3. 军需页 6 档钻石
- 进商城，军需页
- 截图判读：6 个商品，名字显示「60钻石」「300钻石」「680钻石」「1680钻石」「3280钻石」「6480钻石」
- 记录购买前钻石余额（adb pull l1.json 读 user_info.gem）
- 买「60钻石」那一档（1 钻）
- 记录购买后余额，应该是减 1 加 60，净增 59
- 查 l1.changes.log 确认有 gem 发放记录

### 4. 特供月卡 3 张
- 进商城，特供下的月卡页
- 截图判读：3 张卡，名字「钻石月卡（30天）」「物资月卡（30天）」「自律月卡（30天）」，各 1 钻
- 买「钻石月卡」
- adb pull l1.json，检查 user_info.monthlycard1_end_time 变成 now+30 天（非 "0"）
- 退出商城重进，看月卡剩余时间是否显示

### 5. 商品名
- 在军需页和特供页各截一张图
- 判读每个商品卡片是否都显示了中文名（不是空白）
- 特供下的补给页也要看，30 条礼包名是否正常

### 6. 管理页
- PC 端：${ADB} -s ${SERIAL} forward tcp:8080 tcp:8080
- curl http://127.0.0.1:8080/admin/api/state，确认返回 JSON 且有 pages 与 items
- 用 curl 测 apply：先 GET state 拿一个 id，POST {"keep":[部分 id]}，再 GET state 确认少了
- 测 restore，确认恢复
- 如果能用浏览器就截图判读布局；不能用就只测 API，并在 result 里写明只测了 API

### 7. 回归
- 商城礼包页、物品页、装扮页、指挥官服装页、机甲页、AF 页各进一次，截图判读正常
- 确认 ${DEV_NEW} 下 *.bytes 计数仍为 0，*.acb.bytes 仍为 0
- 确认 604 条语音没动：ls ${DEV_NEW} | grep -c 点 acb 结尾

## 截图纪律
每张截图先把「路径 + 字节数」写进 ${TMP}\\screenshot_index.txt，判读完立刻 rm。
最后确认 ${TMP} 下 png/jpg 数量为 0。

## 输出
按 Acceptance 结构返回。pass 表示七项全过。每项 result 里写清「看到了什么 + 证据在哪」。
issues 写明哪项没过、卡在哪、错误信息是什么。**不许把没测的写成通过。**`);

for (const item of [
  { item: "部门奖励单条领取", result: acceptance.receiveOne },
  { item: "部门奖励全部领取", result: acceptance.receiveAll },
  { item: "军需 6 档钻石", result: acceptance.military },
  { item: "特供 3 张月卡", result: acceptance.monthCard },
  { item: "商品名中文显示", result: acceptance.itemNames },
  { item: "管理页", result: acceptance.adminPage },
  { item: "回归", result: acceptance.regression },
]) {
  report({ ...item, pass: acceptance.pass ? "通过" : "见说明" }, "round13-items");
}

report(
  {
    stage: "实机验收",
    status: acceptance.pass ? "全过" : "有未过项",
    note: acceptance.issues.join("；").slice(0, 160),
  },
  "round13-progress",
);

// ============ 阶段六：独立复核 ============
phase("独立复核与收尾清理");
log("正在复算数字、核对 sha256、检查截图与宿主音频");

const audit = await agent(
  "独立复核员",
  "你是独立复核，没参与任何实现。只从证据出发复算与反驳。不要修改业务文件。找不到证据就写未确认。",
).ask<AuditResult>(`${COMMON}

## 你是独立复核，不采信前几个阶段的自我声明

## 必须复算的数字

### A. 服务端
- 读 ${GF}\\server\\handlers.py，确认两个 Fetter 领取 handler 真的存在且被 @handler 注册
- 确认 _grant_good 里 gem 分支与月卡分支的代码行号
- 确认 gfserver.py 里 /admin 路由真的注册了
- python -I -m py_compile 两个文件，确认语法通过
- 统计 handlers.py 的 @handler 总数（应比原来 302 多 2 个）

### B. 数据
- 重算 mall_info.json 的条数与各页签分布，与阶段三声明对比
- 检查 98001-98009 的 34 列完整字段
- 检查有没有 type 为 9 的行
- 检查军需 6 条的 gem 列

### C. 文本表
- 重开 ${GF}\\server\\data\\cdn\\android3060\\${TEXT_AB}，确认 mall 表有 4618 行、9 个新 key 能读出中文
- 拿备份的 mall 表与现在的逐行 diff，只允许新增 9 行，原有 4609 行内容不许变
- 跑 ${GF}\\tools\\verify_manifest_full.py，确认 6321/6321
- 核对 host 与设备的文件 sha256 一致

### D. 实机证据
- 复核阶段五的 logcat 与 requests.log，确认 Fetter/receiveOrgBounty 与 receiveAllOrgBounty
  真的不是未注册兜底（这是本轮最关键的一条）
- 复核 l1.changes.log 里的 gem 发放与 monthlycard 写入
- 复核设备 l1.json 的 user_info.gem 与 monthlycardN_end_time
- 如果阶段五声明了截图判读，检查 screenshot_index.txt 有记录且 png 已删

### E. 宿主音频（每轮必查）
用 pycaw 只读枚举一次 MuMu 会话。临时脚本写到 ${TMP}，文件名以 _probe_ 开头，用 python -I 跑。
如果发现 mute 为 True，**立刻 SetMute(0) 并 SetMasterVolume(1.0)**，然后记下来。
（第 10、12 轮都踩过这个坑，必须查。）

### F. 清理
- 确认 ${TMP} 下没有遗留 png/jpg
- 确认设备 /sdcard 下没有本轮遗留的 png
- 确认没有生成任何 *.acb.bytes（adb shell ls ${DEV_NEW} 后 grep 计数）

## 你要找的是「声明与事实不符」
按 Finding 结构逐条报。特别关注：
- 有没有哪一项阶段五说通过了但证据撑不住
- 有没有数字对不上（条数、字节数、sha256）
- 有没有未注册兜底还出现在日志里
- 有没有资源被改坏（比如 mall 表原有 4609 行被破坏）

## 输出
按 AuditResult 结构返回。conclusion 直接回答用户问的四件事修好没有。
verified 列出你实际跑过的命令。notCovered 列出你没法查的。
status 一律诚实：没复现成功的写 unconfirmed。`);

// ============ 汇总产物 ============
const allIssues = [
  ...baseline.issues.map((i) => "基线：" + i),
  ...serverFix.issues.map((i) => "服务端：" + i),
  ...mallFix.issues.map((i) => "数据：" + i),
  ...deploy.issues.map((i) => "部署：" + i),
  ...acceptance.issues.map((i) => "验收：" + i),
];

const md = [
  "# 十三轮：部门奖励与商城重构",
  "",
  "## 结论",
  "",
  audit.conclusion,
  "",
  "## 七项验收",
  "",
  `- **部门奖励单条领取**：${acceptance.receiveOne}`,
  `- **部门奖励全部领取**：${acceptance.receiveAll}`,
  `- **军需 6 档钻石**：${acceptance.military}`,
  `- **特供 3 张月卡**：${acceptance.monthCard}`,
  `- **商品名中文显示**：${acceptance.itemNames}`,
  `- **管理页**：${acceptance.adminPage}`,
  `- **回归**：${acceptance.regression}`,
  "",
  "## 改了什么",
  "",
  "### 服务端",
  "",
  ...serverFix.handlers.map((h) => `- ${h}`),
  "",
  `- Fetter 领奖：${serverFix.fetter}`,
  `- 发奖分支：${serverFix.grantGood}`,
  `- 管理页路由：${serverFix.adminRoutes.join("；")}`,
  `- 自测：${serverFix.selfTest}`,
  "",
  "### 数据与客户端文本表",
  "",
  `- mall_info：${mallFix.counts}`,
  `- 新增商品：${mallFix.newItems}`,
  `- 文本表：${mallFix.textTable}`,
  `- 清单：${mallFix.manifest}`,
  "",
  "### 部署",
  "",
  ...deploy.pushed.map((p) => `- ${p}`),
  "",
  `- 服务端：${deploy.serverUp}`,
  `- 客户端更新：${deploy.clientUpdate}`,
  "",
  "## 复核发现的问题",
  "",
  ...audit.findings.map(
    (f) =>
      `### [${f.severity}] ${f.where}\n\n${f.what}\n\n**证据**：${f.evidence}\n\n**状态**：${
        f.status === "verified" ? "已确认" : "未确认"
      }`,
  ),
  "",
  "## 仍然开放的",
  "",
  ...allIssues.map((i) => `- ${i}`),
  "",
  "## 没覆盖",
  "",
  ...audit.notCovered.map((n) => `- ${n}`),
].join("\n");

await artifact.markdown("round13-report", md, {
  title: "十三轮报告：部门奖励与商城重构",
  description: "部门奖励领不到、商城无管理入口、军需特供商品错、商品名空白——四项根因与验收",
  primary: true,
});

return {
  conclusion: audit.conclusion,
  findings: audit.findings,
  verified: audit.verified,
  notCovered: [...audit.notCovered, ...allIssues],
};
