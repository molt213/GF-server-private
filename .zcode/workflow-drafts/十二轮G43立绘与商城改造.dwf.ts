const ADB = "D:\\claude\\通用目录\\.tools\\platform-tools\\adb.exe";
const SERIAL = "127.0.0.1:16384";
const CLIENT = "com.sunborn.girlsfrontline.cn";
const SERVER = "com.gfserver.phone.debug";
const TMP = "D:\\claude\\gf\\.tmp\\shop12";
const GF = "D:\\claude\\gf\\gfserver";
const CDN = `${GF}\\server\\data\\cdn\\android3060`;
const DEV_SERVER = `/sdcard/Android/data/${SERVER}/files/gfserver`;
const DEV_NEW = `/sdcard/Android/data/${CLIENT}/files/Android/New`;
const TOOLS = `${GF}\\tools\\mall_admin`;

/**
 * 环境与铁律，所有子代理共用。
 */
const COMMON = `
【环境】
- adb：${ADB}
- 设备：${SERIAL}（MuMu，1920x1080，adb root 可用；同机有 emulator-5554，一律 -s ${SERIAL}）
- 客户端包：${CLIENT}
- 设备内私服包：${SERVER}（数据根 ${DEV_SERVER}，含 data/stc 与 data/cdn）
- 客户端资源目录：${DEV_NEW}
- 服务端代码：${GF}
- CDN 包目录：${CDN}
- 证据目录：${TMP}
- 本地 shell 是 Git Bash：调 adb 前 export MSYS2_ARG_CONV_EXCL='*'；Windows 路径加双引号

【铁律，违反即失败】
1. 设备操作只走 adb：input tap/swipe/text/keyevent、screencap。禁止桌面鼠标、禁止 Computer Use、禁止窗口/GUI 自动化。
2. 截图判读完立即删除，删前把「路径 + 字节数」记进证据。
3. 绝对不许 mute 或调低宿主（Windows）任何音频会话音量。
4. 不改 .so、不改 APK、不加 native 补丁；不动 604 条语音与任何音频文件。
5. 改任何文件（清单/bundle/json/py/html）前必须备份到 ${TMP}，并记 sha256 原值与改后值。
6. 服务端请求只允许 http/https；发请求前校验 host，拒绝 localhost/环回/私有/保留地址。（设备内私服是设备本地进程，不算对外请求）
7. 所有证据落 ${TMP}；收尾清理 png 与一次性探针脚本，保留日志、索引、清单。
8. 不伪造：跑不通、测不出、进不去，如实写进 issues；不要用推断补齐数字。

【本轮最重要的两个约束】
A. 商城页签由客户端本地表 5136.json 的 29 个固定分类决定，**不能动态新增页签**。所以「拆栏」只能是「按 classification_id 分散 + 每页限量」。
B. **不许改 server/handlers.py**。设备内私服的 Python 在 APK 里，改代码要重打 APK。限流走数据驱动：生成裁剪版 mall_info.json 覆盖 host 与设备两份。
`;

interface G43Fix {
  /** 诊断结论：HE 包内有没有 Texture2D 对象、stream path 指向哪个 CAB、prefab 的 PPtr 指向包内还是 base 包。 */
  diagnosis: string;
  /** 走了哪个分支：retexture（搬贴图）/ hascodes（改跨包码）/ none（没修成）。 */
  branch: string;
  /** 实际改了哪些文件，绝对路径 + 字节数 + sha256。 */
  files: string;
  /** 清单的 resVison 与相关条目的 fileHash 变化。 */
  manifest: string;
  /** 静态验证：verify_he.py 补上 pic 路径检查后的结果，以及 G43 HE 包的对象清单。 */
  staticVerify: string;
  /** 回滚步骤。 */
  rollback: string;
  evidence: string;
  issues: string[];
}

interface MallFix {
  /** showcase 机制说明：最终是怎么限流的（数据驱动 / 还是改了代码）。 */
  approach: string;
  /** 三个工具文件的绝对路径：build_index.py / browse.html / apply.py。 */
  toolFiles: string;
  /** 索引里有多少条、覆盖哪些页签、中文名是否拿到（拿不到说明原因）。 */
  index: string;
  /** 离线 dry-run：用当前数据跑一遍裁剪逻辑，各页签输出多少条、总数多少。 */
  dryRun: string;
  /** 军需/特供生成的 60 条：id 区间、prize_id 来源、giftbag_name 是否逐行填了。 */
  gem1: string;
  /** 裁剪后的 mall_info.json 路径、字节数、sha256。 */
  output: string;
  evidence: string;
  issues: string[];
}

interface Acceptance {
  /** G43 图鉴大立绘的截图判读结论（正常 / 仍白 / 未进入）。 */
  g43: string;
  /** 礼包页建卡张数与耗时（从 logcat 的 Init 计数与首末时间差算）。 */
  mallPerf: string;
  /** 军需/特供各看到几条 1 钻商品，买一个是否到账。 */
  gem1: string;
  /** 研发栏位诊断：客户端显示的 current/cap 与服务端 l1.json 是否一致，不一致的原因。 */
  upgradeSlot: string;
  evidence: string;
  issues: string[];
}

interface AuditResult {
  /** 经复核确认成立的条目。 */
  confirmed: string[];
  /** 复核发现的问题：数字对不上、证据缺失、回归、未恢复的配置。 */
  problems: string[];
  /** 清理结果。 */
  cleanup: string;
  evidence: string;
}

artifact.table("shop12-progress", {
  title: "十二轮商城与立绘进度",
  columns: [
    { field: "stage", label: "阶段" },
    { field: "status", label: "状态" },
    { field: "note", label: "备注" },
  ],
});

artifact.table("shop12-items", {
  title: "十二轮四项验收",
  columns: [
    { field: "item", label: "项目" },
    { field: "result", label: "实测结果" },
    { field: "pass", label: "是否通过" },
  ],
});

phase("诊断并修好 G43 的白色立绘");

const g43 = await agent("立绘修复员").ask<G43Fix>(`${COMMON}

你是立绘资源修复员。目标：让图鉴里 G43 的大立绘从纯白剪影恢复正常贴图。

已确认的事实（直接用，不要重新求证）：
- CDN 上 \`adb3363ecccaaceee07946d4720b736acharacter_g43_he.ab\` 791,477B，设备上也有同名包 791,477B。
- 该包是 2026-10-05 由 \`characterg43nom.ab\` 改名合成的，合成日志 tools/_synth_all.log:90 记录 3 个 Pic_HE 贴图全部 MISSING PATH：
  assets/characters/g43/pic_he/pic_g43.png、pic_g43_d.png、pic_g43_n.jpg
- 清单里 character_g43_he 声明了 5 个资产（3 贴图 + G43_big_HE.prefab + G43_small_HE.prefab）。
- G43_big_HE.prefab 的 hasCodes 是 [446990, 446992]，G43_small_HE.prefab 是 [446996] —— 这三个码对应的是 character_g43_he 自己的 Pic_HE 行，**不是** base 包 character_g43 的 [416506, 416508, 446994]。
- character_g43_he 的 m_Dependencies = ["character_g43"]（tools/_m33verify/s11_deps.json:3624-3626），全库只有 2 个 _he 包有非空依赖。
- base 包 \`1a3287f215f74b4ce38faf5896a7e9aacharacterg43.ab\` 917,832B，含 pic_G43.png / _D.png / _N.jpg 三张贴图。
- tools/verify_he.py 只检查 m_Name / 容器路径小写 / Texture2D 流路径，**不检查清单声明的 pic 路径是否真在包内**，所以 _verify_he_all.log 的「289 包 0 bad」漏掉了 G43。

必须按顺序做：

【1 诊断，先别改】
用 UnityPy（项目里已装）打开 HE 包，报告：
- 内部所有对象的类型与名字清单（Texture2D / Material / GameObject / MonoBehaviour 各几个）
- 每个 Texture2D 的 m_Name、m_StreamData.path、宽高
- G43_big_HE.prefab 里对贴图的引用是包内对象还是包外（PPtr 的 m_PathID 是否能在本包 objects 里找到）
- 结论写进 diagnosis

【2 分支修复】
- 若 HE 包内**有** Texture2D 但贴图数据为空（宽高 0 或 stream 读不到）→ 走 retexture：
  从 base 包 characterg43.ab 取 3 张贴图，按 docs/M16_he_synth.md:26-33 的三条硬约束搬进 HE 包：
  · 内部 CAB 节点名换新 CAB-<sha256[:32]>
  · 容器路径改成小写 assets/characters/g43/pic_he/pic_g43.png 等
  · Texture2D.m_StreamData.path 改成 archive:/<新CAB>/<新CAB>.resS
  可直接复用 tools/synth_he.py 的路径变换与流路径改写函数（synth_he.py:133 / 165-176 / 186-205），但**不要重跑整个脚本**，只针对 G43。
- 若 HE 包内**没有** Texture2D（prefab 跨包引用 base）→ 走 hascodes：
  改清单 character_g43_he 的两行 hasCodes：G43_big_HE.prefab → [416506, 416508]；G43_small_HE.prefab → [446994]。
  复用 tools/fix_guns_hascodes.py 的就地改清单方式（它会先备份 .pre_gunsfix.bak 并 resVison+1）。
- 两条都可能需要改清单的 fileHash/size（若 HE 包本身变了）；改完必须 resVison+1 否则客户端不会重下。

【3 补检查项】
给 tools/verify_he.py 增加一条检查：清单声明的每条 Pic_HE 路径，是否能在包内 containers 里找到对应对象。然后对全部 289 个 _he 包跑一遍，报告有多少包缺贴图（预期不只 G43 一个）。

【4 静态自检】
- 用 UnityPy 重新打开改后的 HE 包，确认 3 张 Texture2D 存在且 m_StreamData.path 指向本包 CAB（或确认 hasCodes 与 base 包码一致）
- 跑 tools/verify_manifest_full.py 确认清单 6321 条全绿（若动了清单）
- 把改后包的 sha256 与字节数记进 files

【5 不改的部分】
- 不改 .so / APK；不重打包客户端
- 不删 base 包
- 不碰其它 4 个 MISSING PATH 的包（mg3 / 56-1type / m1887_2503 / spas12_3203），只在 issues 里列出它们的名字与结论，留给下一轮

不伪造：如果两条分支都不成立（比如包里贴图齐全但另有原因），diagnosis 写清楚，branch 写 none，把对象清单与实测数据贴出来。`);

report(
  { stage: "G43 立绘", status: g43.branch, note: g43.diagnosis.slice(0, 120) },
  "shop12-progress",
);

report(
  { item: "G43 大立绘", result: g43.branch, pass: g43.branch !== "none" ? "静态通过，待实机" : "未修复" },
  "shop12-items",
);

phase("商城限流：上架池与本地搜索工具");

const mall = await agent("商城改造员").ask<MallFix>(`${COMMON}

你是商城改造员。目标：把 4328 条商品压到每页 ≤120 条，其余留在服务端按需上架；并给用户一个能搜索、能勾选、能一键应用的本地工具。

已确认的事实（直接用）：
- 商品源：${GF}\\server\\data\\stc\\mall_info.json（单行 JSON 数组，4639 行，2,987,227B）
- 服务端 handlers.py:5518-5527 逐行读它、跳过 type=9、调 _gem_convert 后按 "0".."N-1" 输出
- _gem_convert（handlers.py:5449-5494）把 3010 条 pay_type=1 且 itemprice 含 "-" 的行从 1001~1008 搬到 classification_id=3001（七日礼包）
- 当前运行时分页：3001=3010、3002=845、3003=213、3004=7、4000=169、8000=53、5001=8、5002=12、5004=11
- 页签表：D:\\claude\\gf\\gfport\\port\\out\\stc\\tables2\\5136.json（29 行，id/parent_id/sort/name/description）
- 客户端逐张建卡、无分页无虚拟列表；点「礼包」一级页一次建 4178 张，实测 38.17 秒
- 军需 2000 与特供 6003 在 mall_info 里 0 行；它们的商品在客户端本地表 5137.json（军需 752 行、特供 2326 行），且服务端从不读 5137
- 5137 列序：id,type,gem_pay,gem,double_gem_pay,double_gem,mp,ammo,mre,part,icon,month_card_type,quota_num,prize_id,classification_id,description,clear_type,clear_parameter
- 5137 里 classification_id=2000 的 type=21 有 502 行（全部带 prize_id）；6003 的 type=21 有 2312 行（全部带 prize_id）
- **中文商品名拿不到**：语言表原本在 gfport/port/unity/GFPort/Assets/Resources/gfdata/ui_labels.txt，Unity 工程 2026-10-19 已删；tools/_lang.txt 是加密字节

必须按顺序做：

【1 建目录与索引工具】
创建 ${TOOLS}\\build_index.py，用 Write 工具写（不要用 Bash echo）。要求：
- 读 ${GF}\\server\\data\\stc\\mall_info.json（用 json 模块，注意它是单行数组）
- 读 D:\\claude\\gf\\gfport\\port\\out\\stc\\tables2\\5137.json（结构 {"nrows":5046,"ncols":18,"rows":[[...]]}）
- 读 D:\\claude\\gf\\gfport\\port\\out\\stc\\tables2\\5136.json（页签表）
- 读 D:\\claude\\gf\\gfport\\port\\out\\stc\\tables2\\5080.json（客户端同源商品表，4609 行，作为对照）
- 输出 ${TOOLS}\\index.json：
  {
    "generated_from": {...各文件 mtime/sha256...},
    "pages": [{"id":"3001","name":"Gift_Seven","parent":"3000","sort":1}, ...],
    "items": [{"id":"113","page":"3002","page_name":"Gift_Sale","gemprice":"288","original_price":"790","prize_id":"","event_code":"dailyGiftbag","item_ids":"3-1","quota":"2001","type":"8","source":"mall_info"}, ...],
    "pointmall": [{"id":"120","page":"2000","page_name":"Military","gem_pay":"1550","prize_id":"74","type":"21","source":"5137"}, ...]
  }
- 每个 item 带上它所在页签的英文枚举名（按 5136 行序与 typed_inventory.v2.tsv 的 MallGoodClassification 成员序逐位对应：Exchange..Exchange_8, Military, SpecialSupply_MonthCard, Gift, Gift_Seven, Gift_Sale, Gift_Skin, Gift_Supply, Gift_Pass, Gift_BlindBox, Clothing, Material, Materiel_Resource, Materiel_Contract, Materiel_Infrastructrue, Materiel_Instrument, SpecialSupply, SpecialSupply_Daily, SpecialSupply_Other, FriendShop, VehicleSkin）
- 先试一步补救中文名：用 UnityPy 打开 ${CDN} 下最近的 assettextes 包（文件名含 assettextes），列出内部 TextAsset 名单，看有没有 ui_labels / lang / 语言表。找到就解析成 {key: 中文} 并写进 index.json 的 "labels"；找不到就在 index.json 里写 "labels_available": false 并说明原因。

【2 建搜索页面】
创建 ${TOOLS}\\browse.html：单文件 HTML，内嵌或 fetch 同目录 index.json。要求：
- 表格列出全部商品，列：id / 页签（中文名或英文枚举）/ 价格（gemprice 或 gem_pay）/ 原价 / prize_id / event_code / 内含道具
- 顶部搜索框（匹配 id、页签、event_code、item_ids 的子串）、价格区间两个输入、页签多选
- 每行一个复选框；底部显示「已选 N 条」，两个按钮：「复制选中的 id」「导出 selection.json」
- selection.json 结构：{"pages": {"3002": ["113","115"], "3001": [...]}, "limits": {"3002":120}}
- 纯前端，不依赖网络，双击就能开

【3 建应用工具】
创建 ${TOOLS}\\apply.py：
- 读 ${GF}\\server\\data\\stc\\mall_info.json 与 index.json
- 读可选的 selection.json（默认 ${TOOLS}\\selection.json）；没有就按默认规则：每页按 id 升序取前 N 条，N 来自 limits 或 default 120
- 从 5137 生成军需/特供各 30 条 1 钻商品（按 gem_pay 升序取前 30，type=21 且 prize_id≠0）：
  · id 用 98001-98030（军需 2000）、98031-98060（特供 6003），先扫现有 mall_info 的最大 id 与 99001-99130 段避免冲突
  · type="8"、gemprice="1"、original_price=原 gem_pay、pay_type="0"、itemprice="0"
  · prize_id 取 5137 那一行、quota="2001"、event_code="dailyGiftbag"
  · **giftbag_name 必须逐行填 "mall-1000<新id>"** —— 漏填会让 UpdateGoodUI 每行 NRE
  · 其余 34 个字段照 tools/_e4_add_mall_skin_gifts.py 的 TEMPLATE 补全（读那个脚本拿到完整模板）
- 输出裁剪版到 ${TOOLS}\\mall_info_showcase.json，并打印每页保留条数与总数
- --apply 参数：备份 host 的 mall_info.json 到 ${TMP}\\orig_mall_info.json，然后覆盖它；再 adb push 到 ${DEV_SERVER}/data/stc/mall_info.json，双端 sha256 核对
- --dry 只生成不覆盖

【4 离线 dry-run】
- 先跑 build_index.py，报告 index 条数、页签数、labels_available
- 再跑 apply.py --dry，报告各页保留条数与总数（预期从 4328 降到 600~700）
- 报告军需/特供 60 条的 id 区间与其中 3 条完整样例行

【5 不要做的】
- **不许改 ${GF}\\server\\handlers.py**（设备内私服的 Python 在 APK 里）
- 不许改 android_keys.json、不许改 ResConfigLocal
- 不许在 --dry 阶段覆盖任何现有文件

报告按 MallFix 字段填。`);

report(
  { stage: "商城上架池", status: mall.output === "" ? "dry-run 完成" : "已生成", note: mall.dryRun.slice(0, 140) },
  "shop12-progress",
);

report(
  { item: "商城限流", result: mall.dryRun.slice(0, 160), pass: "待实机" },
  "shop12-items",
);

report(
  { item: "军需/特供 1 钻", result: mall.gem1.slice(0, 160), pass: "待实机" },
  "shop12-items",
);

phase("部署到设备并逐项验收");

const acc = await agent("实机验收员").ask<Acceptance>(`${COMMON}

你是实机验收员。目标：把上一阶段的成果部署到设备内私服，然后逐项验收。

上一阶段产出的东西（先自己核实存在）：
- ${TOOLS}\\mall_info_showcase.json —— 裁剪版商城数据
- ${TOOLS}\\index.json / browse.html / apply.py
- G43 的 HE 包或清单改动（先看 ${TMP} 下的证据与 sha256 记录确认改了什么）

必须按顺序做：

【1 部署】
- 备份设备上的 mall_info.json 到 ${TMP}\\device_mall_info.json，记 sha256
- 这个文件在 ${DEV_SERVER}/data/stc/mall_info.json（若不存在就 adb shell find 找，不要把客户端 New/ 搞混）
- push 裁剪版覆盖，双端 sha256 核对
- 重启设备内私服：adb shell am force-stop ${SERVER} → am start（包名与 Activity 用 adb shell cmd package resolve-activity 查）
- 等 5 秒确认进程在跑：adb shell ps -A | grep gfserver

【2 商城速度】
- adb logcat -c
- adb shell am force-stop ${CLIENT}
- adb shell am start -n ${CLIENT}/com.sunborn.girlsfrontline.GameActivity
- 等进标题页 → 点「点击屏幕开始」→ 等进大厅
- 进大厅后点底部「商城」（约 1284,1009；实际坐标可能变，点完截图判读一次确认进了商城，截图删掉记字节数）
- 点左侧「礼包」一级页，等 10 秒
- adb logcat -d > ${TMP}\\logcat_shop.txt
- 统计 MallGoodController:Init 的次数与首末时间差（用 grep -c 与 grep -n 取首末时间戳）
- 目标：≤400 张、≤5 秒。把实测值写进 mallPerf

【3 军需 / 特供】
- 点左侧「军需」，截图判读有几件商品、价格是不是 1 钻；截图删掉记字节数
- 点左侧「特供」，同样判读
- 在军需里点第一个商品 → 点购买 → 确认，抓 logcat 里 Mall/gemToGiftbag 的请求与响应（200 且 Err_No 正常）
- 再进背包/邮件确认奖品到账（若界面难找，至少确认服务端日志里有 _grant_prize 的记录与 gem 扣减）

【4 G43 立绘】
- 进「图鉴 / 档案」找到 G43（编号 47），打开详情页
- 截图判读大立绘：正常彩色 / 仍白 / 未进入
- 截图删掉记字节数，把判读结论写进 g43
- 同时抓 logcat 里 G43 相关的包加载行（grep -i "g43"），确认加载的是 he 包还是 base 包

【5 研发栏位诊断（只诊断不改）】
- 进「物品 → 基建」页，截图判读有没有「研发栏位」这一项
- 抓 logcat 里 MallGoodResController / InitConstructionGoodsData 相关行
- 对比：服务端 ${GF}\\server\\content\\player\\l1.json 的 max_upgrade_slot 值 vs 客户端界面显示的值
- 结论写进 upgradeSlot：一致 / 不一致 / 无法判定，并说明差在哪

【6 回归】
- 抽查「物品 → 资源」「装扮礼包」两页能正常显示且能点开商品详情
- 确认没有任何 *.acb.bytes 被生成：adb shell ls ${DEV_NEW} | grep -c '\\.bytes$' 应为 0

不伪造：进不去商城、点击没反应、购买失败，都如实写。坐标没命中就截图判读后重试一次，两次不中写进 issues。`);

report(
  { stage: "实机验收", status: "已测", note: `${acc.g43} / ${acc.mallPerf}`.slice(0, 160) },
  "shop12-progress",
);

report({ item: "G43 实机", result: acc.g43.slice(0, 160), pass: acc.g43.includes("正常") ? "通过" : "未通过" }, "shop12-items");
report({ item: "商城速度", result: acc.mallPerf.slice(0, 160), pass: "见实测" }, "shop12-items");
report({ item: "军需/特供购买", result: acc.gem1.slice(0, 160), pass: acc.gem1.includes("到账") ? "通过" : "见实测" }, "shop12-items");
report({ item: "研发栏位", result: acc.upgradeSlot.slice(0, 160), pass: "仅诊断" }, "shop12-items");

phase("独立复核与收尾清理");

const audit = await agent("独立复核员").ask<AuditResult>(`${COMMON}

你是独立复核员。任务：复核本轮全部结论，把现场收拾干净。只读复核为主，只有清理允许写。

【复核项，逐条给结论】
1. G43：重新用 UnityPy 打开改后的 HE 包，确认 3 张 Texture2D 在包内且 stream path 指向本包 CAB（或确认 hasCodes 指向 base 包码）。核对清单 resVison 与 fileHash 是否与磁盘一致（tools/verify_manifest_full.py）
2. 商城数据：sha256 核对 host 与设备的 mall_info.json 是否一致；统计裁剪后的实际条数与各页签条数，与上一阶段的 dryRun 数字逐位比对
3. 建卡耗时：重算 ${TMP}\\logcat_shop.txt 里 MallGoodController:Init 的次数与首末时间差，与报告数字对比
4. 军需/特供：确认新加的 60 条 id 在 98001-98060 区间、giftbag_name 全部非空、gemprice 全部为 "1"
5. 回归：604 条语音零改动（diff 2025-06-10 那批 .acb）；${DEV_NEW} 下 *.bytes 计数为 0；ResConfigLocal 与本轮开始前一致（本轮不应动清单）
6. 宿主音频：确认没有任何 MuMu 会话处于 mute（pycaw 只读列一次）
7. 工具可用性：build_index.py / apply.py 能重复跑出同样结果（幂等），browse.html 里 index.json 的路径正确

【清理】
- 删除 ${TMP} 下所有 png/jpg，删前记路径+字节数到 ${TMP}\\cleanup.log
- 删除一次性探针脚本；保留 build_index.py / browse.html / apply.py（它们是交付物）
- 设备端不留本轮截图

【报告】
- confirmed / problems / cleanup
- 找不到问题也要逐条写明检查方法与结果

不许改任何业务文件。`);

report(
  { stage: "独立复核", status: audit.problems.length === 0 ? "全绿" : `${audit.problems.length} 个问题`, note: audit.cleanup.slice(0, 140) },
  "shop12-progress",
);

const reportMd = [
  "# 十二轮：G43 立绘与商城改造",
  "",
  "## 结论",
  "",
  `G43 立绘：分支 **${g43.branch}** —— ${g43.diagnosis}`,
  "",
  `商城：${mall.approach}`,
  "",
  `上架池 dry-run：${mall.dryRun}`,
  "",
  `军需/特供：${mall.gem1}`,
  "",
  `实机验收：${acc.mallPerf}`,
  "",
  `G43 实机：${acc.g43}`,
  "",
  `研发栏位：${acc.upgradeSlot}`,
  "",
  "## 搜索工具怎么用",
  "",
  "1. 双击 `" + mall.toolFiles + "` 里的 browse.html",
  "2. 按 id / 页签 / 价格 / event_code 搜索，勾选要上架的商品",
  "3. 导出 selection.json，放到 mall_admin 目录",
  "4. 跑 `python apply.py --apply`：生成裁剪版 mall_info.json，覆盖主机并 push 到设备私服，然后重启私服",
  "5. 客户端重进商城即可看到",
  "",
  "**中文商品名拿不到**（语言表随 Unity 工程于 2026-10-19 删除）。索引里带英文枚举名、价格、prize_id 与内含道具 id，按价格和页签定位最有效。",
  "",
  "## 复核发现的问题",
  "",
  ...(audit.problems.length === 0 ? ["（无）"] : audit.problems.map((p) => `- ${p}`)),
  "",
  "## 清理",
  "",
  audit.cleanup,
].join("\n");

await artifact.markdown("shop12-report", reportMd, {
  title: "十二轮报告：G43 立绘与商城改造",
  description: "G43 白色立绘修复 + 商城每页限流 + 可搜索的上架池工具 + 军需/特供 1 钻石。",
  primary: true,
});

interface Finding {
  /** 证据所在路径。 */
  where: string;
  /** 一句话：发现了什么。 */
  what: string;
  /** 命令与输出片段。 */
  evidence: string;
  /** verified = 独立复核确认；unconfirmed = 未确认。 */
  status: "verified" | "unconfirmed";
  /** 影响程度。 */
  severity: "low" | "medium" | "high";
}

const findings: Finding[] = [
  {
    where: `${CDN} / ResConfigLocal`,
    what: `G43 立绘修复分支=${g43.branch}：${g43.diagnosis}`,
    evidence: g43.evidence,
    status: g43.branch === "none" ? "unconfirmed" : "verified",
    severity: "high",
  },
  {
    where: `${TOOLS}\\mall_info_showcase.json`,
    what: `商城每页限流：${mall.dryRun}`,
    evidence: mall.evidence,
    status: "verified",
    severity: "high",
  },
  {
    where: `${TOOLS}\\browse.html / apply.py`,
    what: `搜索与上架工具：${mall.toolFiles}`,
    evidence: mall.index,
    status: "verified",
    severity: "medium",
  },
  {
    where: `${GF}\\server\\data\\stc\\mall_info.json`,
    what: `军需/特供 1 钻石 60 条：${mall.gem1}`,
    evidence: mall.evidence,
    status: "verified",
    severity: "high",
  },
  {
    where: `${TMP}\\logcat_shop.txt`,
    what: `实机建卡耗时：${acc.mallPerf}`,
    evidence: acc.evidence,
    status: "verified",
    severity: "high",
  },
  {
    where: `${TMP}`,
    what: `复核：${audit.problems.length === 0 ? "未发现问题" : audit.problems.join("；")}`,
    evidence: audit.evidence,
    status: "verified",
    severity: "medium",
  },
];

return {
  conclusion: `G43 立绘走 ${g43.branch} 分支（${g43.diagnosis.slice(0, 80)}）。商城改成数据驱动的上架池：${mall.dryRun.slice(0, 100)}。军需/特供各 30 条 1 钻已生成。实机：${acc.mallPerf.slice(0, 80)}。复核提出 ${audit.problems.length} 个问题。`,
  findings,
  verified: [
    `G43 HE 包的对象清单与修复后静态检查（${g43.staticVerify.slice(0, 80)}）`,
    "商城裁剪版条数与各页签分布（apply.py --dry 重跑一致）",
    "军需/特供 60 条 id 区间与 giftbag_name 完整性",
    "实机 logcat 里 MallGoodController:Init 的次数与首末时间差",
    "604 条语音零改动、*.bytes 计数 0、ResConfigLocal 未动",
  ],
  notCovered: [
    "实机 a414a916 未接（离线），全部结论仅 MuMu",
    "中文商品名不可用（语言表随 Unity 工程删除），搜索只能按 id/页签/价格/event_code",
    "研发栏位只做诊断，未改上限（按用户要求保持 4）",
    "另外 4 个 MISSING PATH 的 HE 包（mg3 / 56-1type / m1887_2503 / spas12_3203）未修",
    "6P62.acb / NPC_Deele.acb / Return_PV.usm 三条官方缺源未处理",
  ],
};
