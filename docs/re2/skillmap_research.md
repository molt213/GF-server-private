# 技能地图逆向：B1/B2/B3/C9/E1/F1/G1/I1/J1/P2 研究

生成：2026-10-19（只读研究；未改源码、未启动服务端、未写 L1）

## 0. 工具与证据口径

- 方法定位：`gfserver/tools/findmethod.py`（元数据方法下标）。
- 字面量键：`gfserver/tools/keyscan.py <meta_idx> --all`（磁盘 .so；标注 `KEY 'x'` 的行就是 JsonData 读取点）。
- 反汇编：
  - 磁盘明文：`python dis_va.py D:/claude/gf/port/out/arm64-v8a_libil2cpp.so 0 <VA> <n>`
  - 磁盘加密、运行时解密：`python dis_va.py _seg_N.bin <base> <VA> <n>`，段基址 = `0x800000 * N`（`_seg_5.bin` 基址 `0x2800000`，与 `sig` 搜索命中 `off=0x15ee70` ⇒ `0x295ee70` 一致）。
- 枚举常量：`gfmeta.py` 读 `fieldDefaultValues`（默认值记录为 12 字节 `{fieldIndex,typeIndex,dataIndex}`）。
- 数据表：`server/data/stc/*.json` + `_table_meta.json` 列名；`server/data/cdn/stc_package.zip` 原表。
- 客户端文本：`server/data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeassettexttable.ab` 的 `mission` TextAsset（UnityPy 读）。
- 实机证据：`gfserver/tools/_lc_video.log`、`gfserver/server/logs/requests.log`、`gfserver/tools/mission_bodies.log`。
- 标 **confirmed** = 本次直接读到代码/数据/日志；**inferred** = 由结构/命名推断，未实机复现。

---

## 1. B1 采购过场动画

### 1.1 服务端触发字段：只有 `furniture[]`（confirmed）

`GashaponController::RequestDrawRewardHandle`（VA `0x3498be4`，size `0xbc0`）读取的响应键（keyscan meta=83506）：

```
furniture / id / dorm_with_user_id / cosmetic / decompose / cosmetic_item /
decompose_list / gift_id / num / exchange_tickets
```

方法尾部加载硬编码预制体：

```
0x3499568  ldr x8, [x8, #0xd70]  ; 'UGUIPrefabs/Dorm/FurniturePerformance_New'
0x349956c  ldr x9, [x9, #0x5d8]  ; '.prefab'
```

随后实例化 `FurniturePerformanceNewController`。也就是说，**服务端能驱动的只有“是否进入家具演出/演出列表内容”**：`furniture` 非空就进入 `FurniturePerformanceNewController.Show(Action, List<int>)`，没有单独的“播放动画=1”字段。

### 1.2 过场影片由客户端本地写死（confirmed）

`FurniturePerformanceNewController::Show`（VA `0x3126ac0`，size `0x7f8`）字面量：

```
0x3126f18  ldr x8, [x8, #0x998]  ; 'GLN_GC_white'
0x3126f7c  ldr x9, [x9, #0x208]  ; 'GLN_GC_rainbow'
0x3126fa8  bl  0x27a1f28         ; CommonVideoPlayer::GetFilePathVideo
0x312702c  bl  0x27a101c         ; CommonVideoPlayer::PlayVideo
```

`[x19+0x18]` 的列表做一次 `Contains`（`0x596a1c4`）后 `csel x21, rainbow, white, ne` ——
**白/彩两种影片由奖励列表里是否含某个特殊 id 决定，不是服务端响应键**。

### 1.3 两个 `.ab` 已 200 但不出动画的原因（confirmed）

- 影片是 CriWare `.usm`，路径在持久化热更目录：
  `_lc_video.log:19661` `获得热更视频文件路径：/storage/emulated/0/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/GLN_GC_white.usm`
  `_lc_video.log:19662` `CommonVideoPlayer:GetFilePathInPersist(String)`
- 文件缺失时：
  `_lc_video.log:22074` `[Error]热更资源不存在视频文件：GLN_GC_white`
  `_lc_video.log:22098/22102` `NullReferenceException ... Component.GetComponent[T] ← FurniturePerformanceNewController.Show ← GashaponController.RequestDrawRewardHandle`
- 服务器**从未收到** `GLN_GC_white.usm` 请求：`grep -n GLN_GC_white server/logs/requests.log` 无结果；只有 `atlasclipsgashapon.ab` / `atlasclipsgashaponnew.ab` 的请求，200 记录见 `requests.log:33616-33617`、`33744-33745`（`[suffix]`）。
- 结论：`.ab` 是 Spine 图集/片段（奖励盒/皮肤展示），不是影片；影片缺失与否与 `.ab` 的 200 无关。服务端响应无法修复，属于客户端热更资源缺失（`files/Android/New/GLN_GC_white.usm` / `GLN_GC_rainbow.usm`）。

### 1.4 实现建议

- 不改响应键。保证 `furniture[]` 行满足 1.1 的键集（已经满足）。
- 若要“彩影片”，只能让抽奖结果里出现客户端 `Contains` 判定的那个特殊奖品 id（本次未定位到具体 id，**inferred**，不建议硬编码）。
- 客户端侧：把 `GLN_GC_white.usm`（及 rainbow）放进热更目录；`GetFilePathInPersist` 找不到会在 `Show` 里 NRE，与服务器无关。

---

## 2. B2 3/4★ 家具池与卡池预览

### 2.1 数据事实（confirmed）

`furniture_classes.json` 122 行，按 `years × rank`（仅 `is_showed=1`）：

| 年份 | 2★ | 3★ | 4★ | 5★ |
|---|---:|---:|---:|---:|
| 2016 | 1 | 6 | 5 | 5 |
| 2017 | 0 | 1 | 12 | 14 |
| 2018 | 0 | 0 | 6 | 13 |
| 2019 | 0 | 0 | 1 | 14 |
| 2020 | 0 | 0 | 1 | 12 |
| 2021 | 0 | 0 | 0 | 6 |
| 2022 | 0 | 0 | 0 | 7 |
| 2023 | 0 | 0 | 0 | 5 |
| 2024 | 0 | 0 | 0 | 1 |
| 2025 | 0 | 0 | 0 | 4 |

家具实例数（`furniture.json` 3107 行，按 classes→year/rank）：

- 2023 = 65 件（5 套装，全 rank5）
- 2024 = 14 件（1 套装，全 rank5）
- 2025 = 56 件（4 套装，全 rank5）
- rank3/4 只存在于 2016–2020：2016 90+73、2017 17+172、2018 96、2019 18、2020 13，共 479 件。

**“2023–2025 全 rank5”为真**；`is_showed=1` 的 3★只有 7 个套装、4★ 24 个套装，全部 ≤2020。

### 2.2 官方卡池规则（confirmed 的数据口径）

客户端没有“3/4★池”这个独立概念：`GashaponController` 的池 = `Dorm/gasha.reward_list` 中 `pool == gasha_id` 的行；预览按 `item_type`（1 家具 / 2 装扮 / 3 礼物）分组。官方每个池 = 该年份套装的**全部**家具，稀有度是单件属性（`furniture_classes.rank`），不是筛选条件。

因此：

- 官方口径下 2025 限时池 = 2025 的 56 件 rank5，不应混入 2016–2020 的低星件。
- 当前 `handlers.py:1222-1234` 的并集 `years ∈ (2023,2024) ∪ rank ∈ (3,4)` 同时把 **2023/2024 的 79 件 rank5** 和 **2016–2020 的 479 件 rank3/4** 塞进最新池（2025），既不是官方口径，也超出“3/4★”字面含义。若目标是“低星补充”，应只保留 `rank in (3,4)`；若要官方，应删掉整个补充块。

### 2.3 卡池预览所需字段（confirmed）

池行 `Gasha::.ctor`（keyscan meta=74850）：

```
id / name / type / start_time / end_time / banner / preview / price_1 / price_10 / sort
```

奖品行 `GashaPrize::.ctor`（meta=74853）：

```
id / item_id / item_type / pool / exchange_cost / is_exchange /
blackcard_exchange_cost / is_blackcard_exchange
```

- `GashaPrize.get_furnitureInfo`（meta=74863）/`get_giftInfo`（74864）按 `item_id` 查客户端静态表 `furniture`(5071)/`gift`；没有对应行会打 `未找到FurnitureInfo` / `未找到giftInfo`。
- `get_Rank`（74860）从 furniture/gift 信息取稀有度；`get_CodePath`（74861）取 furniture 的 `_icon`。
- 概率文字**不在响应里**：`GetGashaPoolProblilityById`（VA `0x349d5f8`）→ `AnalyticStaticProbability`（`0x349d808`）走本地 `Data.GetString(...)` + `String.Split` 拼文案；本地配置缺 key 时会走 `NDebug::LogError`。服务端无法通过响应控制概率显示。
- 预览分组：`GashaponRewardPoolController.Init`（meta=83640）与 `GashaponRewardPool.GetSkinList/GetGiftList/GetFurnitureList`；`OpenPrizePool`（VA `0x34987ec`）加载 `GashaponRewardPool` 预制体。
- 当前服务端的 `pool` 是年份字符串，`gasha_id` 也是年份；`Dorm/gasha` 的 `activity_list`/`reward_list` 已按此口径生成（handlers.py:1142-1248）。

---

## 3. B3 兑换券 / 皮肤到账

### 3.1 端点与请求（confirmed）

- 端点：`Dorm/gasha_exchange`（`handlers.py:1418`）。
- 实抓请求（`requests.log:104789`）：
  `{"gasha_id":2025,"type":2,"id":64}`。
- 客户端消费函数：`GashaponController::RequestExchangeRewardHandle`（VA `0x349b89c`，size `0x448`，meta=83523）。

### 3.2 响应键（confirmed）

keyscan 83523 只出现两个真正的 JsonData 读取键：

```
dorm_with_user_id   (0x349ba54/0x349ba60)
exchange_tickets    (0x349bab0/0x349bab8)
```

`exchange_skin` 字面量在 `0x349bcb8`，但用法是：

```
0x349bcb4  ldr x8, [x8, #0xee8]   ; 'exchange_skin'
0x349bc8  bl  0x29c1af8           ; SunBornUserCenter::SunbornTrackEvent
```

即 **埋点事件名**，不是响应键。当前 handler 多回一个 `exchange_skin` 不会报错，但不会被消费（`handlers.py:1472`）。

### 3.3 L1 写入与到账路径（confirmed）

- 换皮肤：`skins[sid] = {"skin_id": sid, "user_id": str(uid), "is_read": "0"}`
  （`handlers.py:1449-1451`；黑卡换装同款 `:1566-1568`）。
- L1 的 `skin_with_user_info` 是 dict（`state.py:119-128` 的 `add_skin` 同口径）。
- 到账：`Index/index` 把整份 L1 JSON 原文下发（`gfserver.py:859-861`：
  `body_out = "#" + gfcrypto.encode_json_text(text, sign)`），登录时
  `GameData::ReadUserInfo` 读该键。**没有独立的“皮肤到账”端点，也不需要新增**；重登即生效。
- 兑换券：单抽 +1、十连 +11 已覆盖：
  `handlers.py:1398-1399`
  ```
  tickets = draw + (1 if draw == 10 else 0)
  state.add_item(d, ITEM_EXCHANGE_COIN, tickets)
  ```
  `ITEM_EXCHANGE_COIN = 42`（handlers.py:221）。
- 兑换扣券：`cost = prize.exchange_cost`（家具 10 / 皮肤 100，`handlers.py:1444`；常量 `:223-224`）。

### 3.4 风险

- 同会话内客户端是否立即把皮肤加入本地 `UserInfo` 未实机验证（**inferred**：依赖重登 `Index/index` 最稳）。
- 失败分支回 `exchange_tickets = 当前持有数`（`handlers.py:1463-1467`）是必要的，否则客户端底部计数归零。

---

## 4. C9 剧情：`mission_describe` / `mission_tip` / `guide_cdn`

### 4.1 字段与真实文案位置（confirmed）

`Cmd.StcMission`（5016）列名与下标（`_table_meta.json` 的 `5016.columns`）：

```
9  name   (mission-1000xxxx)
57 mission_describe (mission-2000xxxx)
78 mission_tip      (mission-4000xxxx)
92 guide_cdn        (mission-5000xxxx)
38 draw_event_s_id
```

客户端文案表 = `assettexttable.ab` 的 TextAsset `mission`（19931 行，UTF-8 `key,value`）。
本次实读 `mission-20000001=''`、`mission-20000117=''`、`mission-50000001=''`、`mission-50000117=''`；
`mission-40000001='推荐编队类型：//n能力均衡编队'`（tip 有部分真实文案）。

对 5016 的 3986 行逐行统计（本次运行）：

```
name_ok=3986
mission_describe_empty=3948, ok=38
mission_tip_empty=3446, ok=540
guide_cdn_empty=3986
```

与 `docs/MISSION_STORY_AUDIT.md` 的 3948/3446/3986 完全一致。**不是服务端没补，而是客户端文本表里这些 key 的值就是空串**。

### 4.2 相关但不同 key 的剧情资源（confirmed）

同一 TextAsset 里存在可用的剧情/关卡文本，但 key 不是 `mission-2xxxxxxx`：

```
story_util-10000001,M4A1报告:AR小组之前受帕斯卡委托...
story_util-20000001,热身运动
mission_event-10000001,失温症
main_quest-10000001,完成行动：普通1-1
```

客户端写死读 `mission_describe` 的 key（`Data.GetLang(5016.mission_describe)`），
所以**不能通过服务端响应把 `story_util-*` 塞进去**；要改只能改客户端 5016 表/文本表（超出本工作流“只改 handlers.py”的边界）。

### 4.3 `Mission/drawEvent` 应返回什么（confirmed 键集，inferred 数据）

- 客户端：`RequestNormalEventDraw.SuccessJsonHandleData`（VA `0x2ea49f4`）根为数组，逐项读取：
  `draw_event_id` / `draw_num` / `draw_endtime`（keyscan meta=95064）。
- 返回 `[]` 是合法空数组（当前 `handlers.py:9318-9323`），不会 NRE。
- 数据侧：5016 有 304 行 `draw_event_s_id` 非 0（136 个不同值，如 1378–1388），
  在 `draw_event_info.json` 中都有行（例：id 1378，`start_time=2025-10-01 00:00:00`，
  `end_time=2025-10-08 23:59:59`，`is_show=2`）。
- 缺口：L1 没有“用户抽数/结束时间”来源（`l1.json` 无 `draw_event_with_user_info` 等键）。
  `draw_num` 的官方语义（剩余次数/已抽次数）未定，**不要猜**。若只做展示，可对
  “本任务有进度且 `draw_event_s_id` 非 0”的事件合成
  `{draw_event_id, draw_num: 0, draw_endtime: <row.end_time>}`；这是 **inferred**，
  默认仍建议 `[]`，等实机抓一次官方响应再定。

---

## 5. E1 友军 AI（5061 `ai` 三段）

### 5.1 三段语义（confirmed）

`Cmd.StcAlly_team` 字段声明序（metadata）：

```
... initial_type(7) / ai(8) / ai_content(9) ...
```

`AllyTeamCfg` 的字段名直接给出三段对应关系：

```
friendAi  / otherAi  / enemyAi
friendAiInfo / otherAiInfo / enemyAiInfo
```

（`gfmeta.py` 枚举 `AllyTeamCfg` 字段；`ai` 用 `;` 拆成 3 段，与 `ai_content` 的 3 段一一对应。）

5061 第一段（friend）分布（本次统计 2321 行）：

```
103:780  0:604  102:563  101:321  203:41  104:9  106:2  1:1
```

第二段（other）分布主要是 `1/0/20100/20010:5,10/21000/...`；第三段（enemy）与第一段几乎相同。

### 5.2 码表（confirmed）

`AIBehavior` 枚举常量（metadata `fieldDefaultValues`）：

```
Await=0  KillEnemy=1  CaptureHQ=2
Patrol=101  Guard=102  Expand=103
Patrol1=201  Guard1=202
```

所以 `101/102/103` 是合法的移动类行为；`104/106/203` **不在 AIBehavior 里**（5061 里分别 9/2/41 行），只能视为未知特殊 AI，**不应移动**。`ai_content` 形如 `20010:5,10` 是参数串（弹药/口粮等），不决定是否移动。

### 5.3 路径选择规则（confirmed 规则，inferred 实现）

- 客户端没有在 `Mission/allyMySideMove` 请求里给行为；由服务端决定 `ally_move`。
- 官方语义（`team_ai` 文本资产 + AIBehavior 命名）：
  - `Patrol(101)`：沿 `5002.route`/预设路线巡逻，最多偏离 1 格；
  - `Guard(102)`：警戒范围内无敌人则不动，有敌人才走最短可行路径接敌；
  - `Expand(103)`：向最近的非己方占领点移动；
  - `KillEnemy(1)`：向最近单位移动；`CaptureHQ(2)`：向指挥部最短路径；
  - `Await(0)`：不动。
- 当前 `_ally_next_spot`（`handlers.py:14487`）只是“排序后第一个非敌邻格”，对以上任何码都不是正确路径；需要 BFS（沿 `route` 邻接）并按码选目标。
- `GF_ALLY_MOVE_AI` 默认值（`handlers.py:14472-14485`）目前为空。**建议默认启用 `101,103`**（无条件移动、风险低），`102` 只在相邻有敌时移动；`1/2/201/202` 不默认启用；`104/106/203` 永不移动。这样覆盖 5061 中 1681/2321 行，且不会把 `Await(0)` 的 604 行弄动。

### 5.4 其它（confirmed）

客户端另有 `RequestFriendAllyTeamAI`，请求键 `ally_instance_id` / `ai_type`（`RequestFriendAllyTeamAI.Request` meta=95184，VA `0x2b24fec`），但 `requests.log` 中没有该路由，服务端也未注册；当前回合移动走 `Mission/allyMySideMove`。不要把它当成移动入口。

---

## 6. F1 1-1 / 12-3 选队卡死：具体 null 字段

### 6.1 `RequestTeamMove..ctor` 的两个硬读（confirmed）

VA `0x26413cc`（运行时 `_seg_4.bin` base `0x2000000`）：

```
0x2641678  bl 0x22d79b4   ; DeploymentTeamController::get_currentSpot
0x2641688  ldr x24,[x24,#0x118]   ; currentSpot.spotAction
0x264168c  cbnz x24, ...
0x2641694  bl 0x1d37280            ; NRE
0x2641698  ldr x24,[x24,#0x10]     ; spotAction.spotInfo
0x264169c  cbnz x24, ...
0x26416a4  bl 0x1d37280            ; NRE
0x26416a8  ldr w24,[x24,#0x14]     ; spotInfo.id
...
0x2641708  ldr x24,[x19,#0x118]    ; targetSpot.spotAction（同一套两次判空）
0x2641718  ldr x24,[x24,#0x10]     ; targetSpot.spotAction.spotInfo
```

**NRE 点 1 = `DeploymentSpotController +0x118 (spotAction) == null`；点 2 = `SpotAction +0x10 (spotInfo) == null`。**

### 6.2 SpotAction 何时为 null / spotInfo 何时为 null（confirmed）

- `SpotAction::.ctor`（VA `0x337b1c4`）先读 `spot_id`（keyscan meta=66174），
  再用 `GameData[+0xb8][0x2b8].GetDataById(spot_id)` 查客户端点位表，结果写 `+0x10`：
  ```
  0x337b488  bl 0x581ffd4   ; GetDataById
  0x337b48c  str x0,[x20,#0x10]   ; spotInfo
  0x337b490  cbnz x0, ...
  0x337b590  bl 0x5d21734   ; NDebug::LogError("spotaction未找到spot点清检查最新表或者清楚战斗缓存")
  ```
  查不到时**只打日志，spotInfo 保持 null，SpotAction 仍会被创建并注册**。
- 白天图 `RequestStartMissionHandle` 的 `special_type==0` 分支只遍历响应里的
  `spot_act_info` 逐条 `new SpotAction`；没有行 = 没有 SpotAction = 点选必 NRE
  （`docs/M5.5_spotaction_breakthrough.md:61-78`）。

### 6.3 1-1 / 12-3 的具体成因（confirmed 数据 + 旧实现注释）

- 1-1 = mission 1（`map_spots.json['1']` 当前 7 个点位）；12-3 ≈ mission 117（“杀戮哲学”，
  `map_spots.json['117']` 67 个点位；与注释里的“12-3(67 点)”吻合）。
- `handlers.py:12453-12468` 的注释明确记录旧实现只发“我方 + 敌队”少量行（注释写 1-1 4 点→2 行、
  12-3 67 点→6 行；当前 5002 导出的 1-1 是 7 点，点位版本可能不同，但“行数远少于点位数”成立）
  ⇒ 大量点位 `spotAction == null` ⇒ 点选/移动 NRE。这是 **spotAction null**，不是 spotInfo null。
- 现实现 `_spot_act_rows`（`handlers.py:12453`）对白天图**全图每个点位发一行**，
  `Mission/startMission` 在 `special_type==0` 时调用它（`handlers.py:14153-14157`），
  因此 1-1/12-3 的 spotAction null 条件已消除。
- 仍需保证每行 `spot_id` 是客户端 5002 表里的真实 id；否则 `GetDataById` 返回 null →
  `spotInfo == null`（第二种 NRE）。行的 id 来自同一份 5002 导出的 `map_spots.json`，正常不会发生。

---

## 7. G1 续战：`LoadMoveStepData` 与 `GF_RESUME`

### 7.1 bool=1 的外层键/type/step（confirmed，运行时 _seg_5）

`MissionAction::LoadMoveStepData`（VA `0x295ee70`，size `0xa60`）：

```
0x295ef18  ; 'target_moved_step'
0x295ef28  JsonData::Contains
0x295ef50  tbz w21,#0, ...     ; bool 参数=0 时直接当 JsonData 用
0x295ef68  ldr x9,[x8,#0x158]  ; ToString()
0x295ef9c  String::Replace("\\","")
0x295efd0  JsonMapper::ToObject
0x295f000  Data::IsJsonArrayNull  ; 是数组/空 → 直接 return
0x295f04c  get_Keys              ; 必须是非空 JSON 对象
```

外层键 = **spot_id 字符串**（`0x295f0d4 Int32.Parse`）。每个 spot 的值是对象，键 = 移动类型；
类型分派用跳表 `0x61298b0`（索引 = `type-2`）：

| type | 内部类别 | 结果 |
|---:|---:|---|
| 2 | 0 | 保存 |
| 3 | 1 | 保存 |
| 4 / 5 | 2 | 保存 |
| 6 | 3 | 保存 |
| 7 / 8 | — | `b 0x295f284` 跳过 |
| 9 | 0 | 保存（与 type 2 同一跳表项） |
| 302 (0x12e) / 304 (0x130) | 1 | 保存 |
| 其它（含 **1**） | — | 跳过 |

类型值对象的键 = **id**（`MoveStepData.id`，`0x295f494`），值 = `get_Int` → `hasMoveStep`
（`0x295f4fc`）；`0x295f504` 写 `MoveStepData.type`。`MoveStepData` 字段顺序（metadata）：
`type, id, hasMoveStep`。

因此合法形状是：

```json
target_moved_step = "{\"<spot_id>\": {\"<type>\": {\"<id>\": <hasMoveStep 0|1>}}}"
```

- 外层是**字符串**（bool=1 时 ToString→Replace→ToObject）。
- **type=1 被跳过**。当前 `handlers.py:12993-13002` 的
  `{team_id: {move_type: {step: to_spot_id}}}` 三个维度全错：外层应是 spot_id，不是 team_id；
  type 默认 1 会被客户端忽略；最内层应是 id→hasMoveStep，不是 step→spot。

### 7.2 退出写 PlayerPrefs 的触发点（confirmed）

- 唯一写入链：`DeploymentBackgroundController::OnApplicationQuit`（M5.5 静态 BL 全库唯一调用者）。
- 键：`DeploymentPerform(22971)` / `PerformEffect(22972)` / `PlayingPerformMoudle(22974)`。
- 离开地图时 `DeploymentController:OnDestroy()` 已销毁组件；主界面退出/最近任务清理/强杀都不落盘。
- 续战进图实测执行表（`docs/M5.5_spotaction_breakthrough.md:660-686`）：
  `LoadSpotaction` / `LoadAllAction` / `PlayMoveRecord` / `CreateTeam` **都不执行**；
  `spot_act_info` 在续战路径没有消费者；建队闸门是
  `SpotInfo.allyTeamId(+0x18)`，续战新进程里没有任何代码写它 → 空图。

### 7.3 `GF_RESUME` 能否默认打开（inferred：不能；依据是既往实机探针，本次未复跑）

`docs/M5.5_spotaction_breakthrough.md:691-695` 的定案（2026-10-04 实机 + 运行时方法执行指纹）：
在与客户端不修改的前提下续战落位不可达，服务端 `mission_act_info` 的任何内容
（`spot_act_info/ally1_add/team_instance_info/target_moved_step`）都不参与落位。
本次只重新反汇编了 `LoadMoveStepData`，未启动客户端复验该执行表。因此：

- **保持 `GF_RESUME=0` 默认关闭**（`handlers.py:12918`）。
- 若作为研究开关打开，先修 7.1 的 `target_moved_step` 形状，但仍不能修复空图；
  不要在报告里把它写成“已默认启用”。

---

## 8. I1 空降妖精

### 8.1 请求（confirmed）

`mission_bodies.log:15638` / `requests.log:158620`：

```json
{"fairy_team_id":1,"mission_skill_config_id":1510,"fairy_spot":97255,"spot_id":[97255]}
```

1510 = 5046 的 `illumine` lv10（不是 airborne，但说明请求字段固定为这四个）。

### 8.2 释放条件（confirmed 规则 + inferred 具体数值）

5046 `airborne` 行（901–910）字段：

```
spot_type_condition   = 0
spot_belong_condition = 3,-3,7,-7
spot_teams_condition  = 0,1,2,3
spot_build_condition  = 0
item_cose             = 0/1/2/3（等级档）
start_range           = 0/200/400/600/240/400/600/800/400/600
```

客户端 `DeploymentController.lua` 的 `cantransfer`（`_cdn_lua/DeploymentController.lua.lua:76-91`）：

```lua
if spot.spotAction.isRandom then return false end
if spot.CanNotEnter then return false end
if skill.is_airborne == 2 then
   for ... spot.spotAction.listSpecialAction ... do
      if specialAction.spotBuffInfo ~= nil and specialAction.spotBuffInfo.noairborne then
         return false
      end
   end
end
return true
```

因此释放条件 = 妖精队伍存在且位于 `fairy_spot`、目标点在 5046 的条件集合内且不随机/可进入/
无 `noairborne`、消耗（妖精指令 509）足够、目标距离在 `start_range` 内。
`spot_belong_condition` 的位语义未解码（**inferred**），不要据此硬拒请求。

### 8.3 响应最小键集（confirmed）

`RequestFairySkillStart::SuccessJsonHandleData`（VA `0x2b1be08`）直接 `Contains` 读取的只有：

```
ap              (int, 0x2b1c2c4 附近)
building_info   (→ MissionAction::ReadBuildingAction)
```

其余是可选 loader（`fairy_skill_return` / `fairy_skill_perform` /
`fairy_skill_on_spot|team|enemy|squad|ally|sangvis|vehicle|friend_team|friend_sangvis`），
每个都有 `Contains` 守卫。**最小合法响应 = `{"ap": <当前 AP>}`**。

当前 `_fairy_skill_response`（`handlers.py:14936-14957`）额外发 `spot_act_info`、空 `fairy_effect`、
`airborne_2`、`next_skill_cd_turn`：
- `spot_act_info` 不被本 handler 消费（无害）；
- `fairy_effect` 只在 `fairy_skill_return` 存在时由 `LoadFairySkillReturn` 读，顶层空数组被忽略；
- `airborne_2` / `next_skill_cd_turn` 顶层不被读取（`next_skill_cd_turn` 属于
  `fairy_skill_perform` 条目字段），属于臆造键，建议删除或移入 `fairy_skill_perform`。

### 8.4 服务端搬队（inferred 边界）

`_fairy_airborne`（`handlers.py:14960`）只搬 `team_id` 行；未搬
`sangvis_team_id`/`vehicle_with_user_id`/`ally_instance_ids`/`squad_instance_ids`，也未校验
`fairy_spot` 上确实有该妖精队伍。建议：
- 校验 `_fairy_for_team(ftid)` 的 `team_id == fairy_spot`；
- 搬所有 person 类型行；
- 目标点用 `_ally_next_spot` 同样的 route 校验；
- 成功后更新 `_BATTLE["spot_id"]`/`team_spots`/`_battle_capture`（已有）。

---

## 9. J1 计划模式白格

### 9.1 `spot_act_info` 完整字段（confirmed）

`SpotAction::UpdateInfo`（VA `0x337b5e0`，keyscan meta=66175）完整 JsonData 键集：

```
spot_id            (ctor 0x337b1c4 读取，决定 spotInfo 查表)
team_id
sangvis_team_id
vehicle_with_user_id
enemy_team_id
if_random
belong
supply_count
fix_count
hostage_id
hostage_hp
hostage_max_hp
enemy_instance_id
ally_instance_ids
squad_instance_ids
seed
```

`SpotAction` 运行时字段（M5.5 定案 + 本次 ctor/UpdateInfo 交叉）：

```
+0x10  spotInfo
+0x18  friendlyTeamId
+0x1c  sangvisTeamId
+0x20  vehicleTeamID
+0x68  randomSeed
+0xd0  spot
+0xd8  buildingAction
+0x100 cannotEnter 列表
+0x108 effectBuildAction（ctor 里必 new List，不会 null）
```

### 9.2 `SpotInfo` 的字段（confirmed，客户端表）

`SpotInfo`（metadata 字段声明）：

```
type, nextAutoTelepot, lastAutoTelepot, hasInitDeployment,
canEnterType, canEnterVehicle, canEnterEnemyids, canEnterAllyids,
cannotEnterType, cannotEnterVehicle, cannotEnterEnemyids, cannotEnterAllyids,
belong, hostageGunId, hostageMaxHp, hostage,
enemyTeamInfoID, _enemyTeamInfo, _allyTeamInfo,
isRandom, supplyTime, fixTime, mapType,
grow_enemy_team_pool, grow_enemy_team_turn, grow_enemy_pool_defeat,
grow_ally_team_pool, effect_grow_enemy_team_pool, effect_grow_enemy_pool_turn,
effect_grow_enemy_pool_defeat, random_get_probability, random_line_para,
buildingId, squadTeamId, _listRouteSpotInfo, _listMapRouteInfo, _controlPos
```

这些来自客户端 `5002` STC，**不在响应里**；服务端无法改 `SpotInfo`。服务端只能保证
`spot_act_info` 行存在、`spot_id` 可查表、`belong` 合法。

### 9.3 白格的直接原因（confirmed 代码路径）

- `SpotAction.get_CanNotEnter`（VA `0x337cf70`）：`[this+0x100]` 列表命中 → true；
  否则 `get_CannotSee`（`0x337cee4`）= `BelongHide || BelongIgnore`。
- `DeploymentSpotController::UpdateColor`（VA `0x2861524`）用 `belong` 做跳表：
  `belong ≤ 3` 走表；`>3` 只在 `0x63/0x64` 有分支；其余/0 → 默认 `Color.white`。
  ⇒ **`belong` 缺失/0 会被画成白色**；`spotAction` 为 null 时 `UpdateColor` 也不会被调用。
- `planStepLimit` = `Data.GetInt("plan_mode_limit")`（`0x2afd16c`），是客户端
  `game_config_info`，不是服务端字段。
- `CanClickSpotOrEnemy`（`0x2af76e0`）只按 `status` 2/3/5 判定，不读服务端数据。

因此“补点位行只能缓解”是对的：能修的是 `spotAction != null`、`spotInfo != null`、
`belong ∈ {1,2,3}`；地形/随机/夜视造成的白格由客户端 `SpotInfo` 决定，服务端改不了。
建议：`spot_act_info` 每行显式给 `if_random`（当前只给 `seed`，缺键默认 false 无害，
但若某点位 `SpotInfo.isRandom=true`，客户端仍按随机处理）。

---

## 10. P2 所有妖精技能 / 技能等级

### 10.1 5046 的等级档选择（confirmed）

`5046` 列：`id,name,code,description,introduce,group_id,level,item_cose,start_range,...`
（`_table_meta.json`）。对全部 `group_id < 100` 的 240 行验证：

```
id == group_id * 100 + level   (240/240 行成立，0 例外)
```

主要技能组（本次实读）：

| code | group | id 范围 | 等级档 |
|---|---:|---|---|
| reinforce | 8 | 801–810 | level 1–10 |
| airborne | 9 | 901–910 | level 1–10 |
| Landmines | 10 | 1001–1010 | level 1–10 |
| position | 11 | 1101–1110 | level 1–10 |
| illumine | 15 | 1501–1510 | level 1–10 |
| position | 23 | 2301–2310 | level 1–10 |
| heal | 24 | 2401–2410 | level 1–10 |

5115 `StcFairy` 的 `skill_id` 有两种形态：

- `*N`（字符串）：`N` 是 `mainSkillGroupId`，配 `skill_lv`（L1 `fairy_with_user_info[].skill_lv`）
  得 `mission_skill_config_id = N*100 + skill_lv`。例：illumine 妖精 17 `*15`，
  10 级 → 1510（与实抓请求 `mission_skill_config_id:1510` 完全吻合）。
- 固定数字（如 fighting `900110`、air_attack `900109`、bombard `900108`）：
  **不在 5046**（对 5002/5005/5025/5037/5182/5046 全表检索无此 id 作为 5046 行）。
  这类技能不是地图 `Mission/fairySkillPerform` 的 5046 路径，服务端 `code=="air_attack"`/
  `"bombard"` 分支是**死代码**（`handlers.py:15087`）。

服务端实现：直接信任客户端发来的 `mission_skill_config_id`；若要根据 L1 反算，
用 `fairy_id → 5115.skill_id`（`*N`）+ `skill_lv` → `N*100+skill_lv`，并 clamp 1..10。

### 10.2 各 loader 的键集（confirmed）

`MissionAction::LoadSkillData`（VA `0x296d94c`，keyscan meta=65769）按顺序 `Contains` 的键：

```
fairy_skill_return
fairy_skill_perform
fairy_skill_on_spot
fairy_skill_on_team
fairy_skill_on_enemy
fairy_skill_on_squad
fairy_skill_on_ally
fairy_skill_on_sangvis
fairy_skill_on_friend_team
fairy_skill_on_friend_sangvis
```

另有 `fairy_skill_on_vehicle`（`LoadFairySkillOnVehice`，VA `0x2974508`）。
每个 `fairy_skill_on_*` 是一个**数组**；从 `SuccessJsonHandleData` 调用
`LoadSkillData(this, json, w2=0, w3=1, w4=1, w5=1)`（`0x2b1bf9c-0x2b1bfb8`），
`w2=0` 使 loader 走“直接当 JsonData 用”分支（不走 `get_String`）。空数组 = `Data::IsJsonArrayNull`
→ 直接 return，是安全的。

`fairy_skill_perform` 的条目（`LoadFairySkillPerform`，VA `0x296f668`；literal 扫描）：

```
mission_skill_config_id
source_type
source_value
next_skill_cd_turn
```

元素字段顺序/类型为 **inferred**（三个 `get_Int` + 一个字典查找；未见真实样本）。
`fairy_skill_return` 读取 `fairy_effect` / `mission_hurt` / `allyteam_summoner` /
`ally_instance_id` / `ally_instance_info` / `spot_id` / `mission_lose_result`。

### 10.3 服务端分支映射（confirmed 数据）

`handlers.py:15083-15092` 的 `code` 判定里：

- `illumine`、`airborne`、`reinforce`、`heal` 有 5046 行，可达；
- `Landmines`、`position` 有 5046 行，可达；
- `air_attack`、`bombard`、`trap` **没有 5046 行**（0 行），永远不会命中；
- `heal/fighting/crit/armor/shield/defense/target/command/rescue/combo` 等由客户端本地结算，
  服务端保持空效果是正确口径。

当前 `_fairy_skill_response` 的 `airborne_2`/`next_skill_cd_turn` 顶层键不被任何 loader 读取；
真正需要 CD 时，应放进 `fairy_skill_perform` 条目。

---

## 11. 结论速查（confirmed / inferred）

| 条目 | 结论 | 状态 |
|---|---|---|
| B1 过场触发 | 服务端只有 `furniture[]`；影片名 `GLN_GC_white/rainbow` 客户端写死；`.ab` 不是影片 | confirmed |
| B1 不播原因 | 热更目录缺 `GLN_GC_white.usm` → `GetFilePathInPersist` 报错 → `Show` NRE | confirmed |
| B2 2023–2025 | 全 rank5（2023 5 套装/65 件、2024 1/14、2025 4/56） | confirmed |
| B2 官方规则 | 按年份套装成池，稀有度是单件属性；无独立 3/4★池；当前并集是本地移植偏差 | confirmed（数据）/inferred（官方意图） |
| B2 预览字段 | Gasha 10 键 + GashaPrize 8 键；概率文字本地算 | confirmed |
| B3 兑换端点 | `Dorm/gasha_exchange`，消费 `dorm_with_user_id`/`exchange_tickets`；`exchange_skin` 是埋点名 | confirmed |
| B3 皮肤到账 | 写 L1 `skin_with_user_info`，靠 `Index/index` 整包 L1 下发 | confirmed（代码/数据）；同会话立即生效 inferred |
| B3 +1/+11 | `handlers.py:1398-1399` | confirmed |
| C9 文案 | 客户端 `mission` 文本表 key 存在但值为空（3948/3446/3986） | confirmed |
| C9 drawEvent | 数组，键 `draw_event_id/draw_num/draw_endtime`；无 L1 抽数来源，`[]` 合法 | confirmed（键集）/inferred（数据） |
| E1 三段 | `friendAi/otherAi/enemyAi`；101/102/103=Patrol/Guard/Expand；104/106/203 未知 | confirmed |
| E1 默认启用 | 建议默认 `101,103`（102 条件移动），不要动 0/未知 | inferred（实现建议） |
| F1 NRE | `spotAction(+0x118)==null`（1-1/12-3 缺行）；次因 `spotInfo(+0x10)==null`（spot_id 查不到） | confirmed |
| G1 格式 | `{spot_id:{type:{id:hasMoveStep}}}`，类型 2/3/4/5/6/9/302/304；1/7/8 跳过；值是字符串 | confirmed |
| G1 GF_RESUME | 续战落位不可达（PlayerPrefs/OnApplicationQuit + InitTeamSpots 闸门），保持默认 0 | inferred（依据既往实机探针，未复跑） |
| I1 空降 | 条件见 8.2；最小响应 `{"ap":N}` | confirmed（键集）/inferred（数值） |
| J1 白格 | 依赖 spotAction 非空、spotInfo 可查、belong∈{1,2,3}；SpotInfo/地形客户端本地 | confirmed |
| P2 等级档 | `id = group*100 + level`（240/240）；`skill_id` 的 `*N` + `skill_lv` | confirmed |
| P2 loader | 10 个 `fairy_skill_on_*` + `fairy_skill_perform/return`；空数组安全 | confirmed |

## 12. 未解决

1. `GashaponController.OpenPrizePool` 预览中“概率”本地配置的 key（keyscan 得到空字面量，
   磁盘 metadata 该字面量损坏）；不影响服务端，但无法确认概率文案是否总能显示。
2. `Mission/drawEvent` 的 `draw_num` 官方语义（剩余/已抽/免费次数）没有样本，未合成数据。
3. 5061 `ai` 的 104/106/203 三个码不在 `AIBehavior`，其真实行为未知；默认按“不动”处理。
4. 空降的 `spot_belong_condition=3,-3,7,-7` 位语义未解码；服务端目前不据此拦截。
5. `fairy_skill_perform` 条目字段顺序/类型为 inferred，未抓到官方响应样本。
6. 12-3 的 mission id 是按 5016 顺序（115/116/117）推定 117；`spot_act_info` 全行后是否
   实机不再卡死未验证（本轮未启动客户端/服务端）。
