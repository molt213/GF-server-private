# 灰域探查契约（Daily / StcDaily_*）

> 产出方：Phase 0 契约取证（只读反汇编 + 官方表 + 本地日志/样本）。
> 范围：`docs/PLAN_9.md` §1.5 / §2.1 / §3 的灰域部分。
> 结论分两类：**verified**＝本次亲自反汇编/读表/读日志得到；**unconfirmed**＝代码可推出但官方取值或运行期未验证，实现时必须留降级。
> 所有方法地址为 `D:/claude/gf/port/out/arm64-v8a_libil2cpp.so` 的文件 VA（该 .so 可执行段 VA==文件偏移）；符号行号见 `D:/claude/gf/port/out/symmap.tsv`。
> 取证命令：`tools/dis_one.py <npz下标>`、`tools/keyscan.py <npz下标> [--all]`；另有本次内联的“字面量槽→方法”扫描（精确匹配 `adrp page + ldr disp`，见 §15）。

---

## 0. 一句话结论

客户端把 5209 的 `pt/gift/gift2` 解释为「按累计积分点（道具计数）的 30 档首轮/普通轮奖励」；`Daily/index`、`Daily/resetMap` 共用一个响应体；`Mission/startMission` 的 `daily_info` 只认 `ticket_info` 与 `fight_environment_skill_info`；`Mission/battleFinish` 的灰域分支**不在响应里读 daily 状态**，只做胜负与当前点缓存；`Mission/simu` 复用战斗奖励解析并本地扣 1 张 `ex_ticket`。计划串确定是 `score,flag|id,id,...`。5209 Android 是 9 列 `iissssssi`（`item` 从 PC 第 3 列移到第 9 列，PC 第 10 列丢弃）。

---

## 1. `daily_map_with_user_info` 每行完整键、`spot_num`、`mission` 格式

### 1.1 行消费路径（verified）

`DailyExploreData::RefreshAllData`（0x36E92E4，symmap:65304）：
- `daily_map_with_user_info` 取出后与 `daily_status_with_user_info.map_id`（Int）一起传给 `AnalysicsDailyMap`（0x36E97D0，symmap:65305）。
- `AnalysicsDailyMap` 要求两个前提：数组 `Count >= 1`、`map_id >= 1`，否则整个地图不解析（直接 return）。

`AnalysicsDailyMap` 行为（0x36E97D0）：
1. 把 `daily_map_with_user_info` 当**数组**逐项取 `row["spot_id"].Int`，建立 `spot_id -> row JsonData` 字典（`JsonData::get_Item(int)` 0x5C2E1B8）。
2. 遍历当前 `map_id` 的 5208 spot 列表（GameData 侧的 `StcDaily_map_spot` 数据，按 `map_id` 过滤），对每个 spot：
   - `dict.TryGetValue(spot_id)` → 有则 `DailyMapHexData(spotInfo, row)`，无则 `DailyMapHexData(spotInfo, null)`；
   - 结果写回 `dictDailyMapHex[spot_id]`。

`DailyMapHexData..ctor`（0x2EB3A64，symmap:41420）在 `row != null` 时只读 **5 个键**（另 1 个 `spot_id` 由外层读）：

| 键 | 类型 | 写入字段（偏移） | 语义 |
|---|---|---|---|
| `spot_id` | int | 外层字典 key | 对应 5208.spot_id；不是 5208.id |
| `spot_num` | int | `haveFinish` bool @0x28 = `(spot_num > 0)` | >0 表示该点已完成 |
| `spot_type` | int | `hexType` @0x60 | 与 5208.spot_type 同义 |
| `mission` | string | `dayMissionId`@0x2C, `nightMissionId`@0x30 | 见 §1.3 |
| `event` | int | `dailyEventId`@0x48 | 5210.id |
| `event_options` | string | `event_options`@0x58 | 逗号分隔的 5211.id 列表；`get_dailyEventOptions` 按 `','` split 后 `Int32.Parse` |

**结论**：`daily_map_with_user_info` 每行完整键＝`spot_id / spot_num / spot_type / mission / event / event_options`。其余键客户端不读（用字面量槽全量扫描确认这 5 个键只有 `DailyMapHexData..ctor` 一个消费点）。

- `spot_id`：verified＝5208.spot_id（`AnalysicsDailyMap` 用它与 5208 行对齐）。
- `spot_num`：**verified 的部分只有“客户端读该键并判 >0 置 haveFinish”**；`spot_num` 不是 5208.id、也不是地图序号、官方写成累计计数器——这些是语义推断，**unconfirmed**（客户端代码内没有与 5208.id 的关联）。官方 `daily_status` 样本 `total_spot_num=1707` 而单图只有 70 个 spot，提示存在累计计数器。实现可发 1..N 的序号（>0 即可），未完成发 0。
- `event`/`event_options` 只在 `spot_type=4`（对话/事件点）时有意义；战斗点可省略。

### 1.2 `spot_id` 与 `haveFinish` 的使用（verified）

- `DailyExploreData::SetCurSpotId`（0x36EBBEC，见 §1.3）用 `haveFinish` 判断：新 spot 未完成时 `curSpotId` 仍指向上一个已完成点（`prev_spot_id`）。
- `DailyExploreData::RefreshMapStatus`（0x36EB700，Daily/eventOption 的成功回调）在客户端把**本次请求的 spot_id** 对应的 hex `haveFinish` 置 1（`strb #1,[hex+0x28]`）。

### 1.3 `mission` 字符串格式（verified 结构）

`DailyMapHexData..ctor` 的解析顺序（0x2EB3B6C–0x2EB3D3C）：
1. 先 `String.Split(',')`（0x2EB3BAC 写 `0x2C`）；
2. 第一段再 `Split(':')`（0x2EB3C28 写 `0x3A`），取第二段 `Int32.TryParse` → `dayMissionId`（@0x2C）；
3. 要求逗号切分至少 2 段；第二段再 `Split(':')`，取第二段 → `nightMissionId`（@0x30）。

因此格式是：

```
mission = "<label0>:<dayMissionId>,<label1>:<nightMissionId>"
```

- **day 在第一段、night 在第二段**（`GetMission` 0x2EB378C 用 `curMissionState==1` 取 dayMissionId，否则取 nightMissionId）。
- `label0/label1` 被解析器**丢弃**（只取 `[1]`）；`dayMissionId==0` 时 `GetMission` 调 `NDebug::LogError` 并返回 null。
- label 的官方取值（如 `1`/`2` 或 `day`/`night`）**unconfirmed**；建议发 `1:<dayId>,2:<nightId>`（结构合法且从两端都不歧义）。
- 每段都必须存在 `':'`（少一段会 IndexOutOfRange）。也就是说**不能**只发一个 id 或 `dayId:nightId` 两段式（那样第一段是 dayId、第二段是 nightId 却各缺 `:`，会抛异常）。

---

## 2. `DailyExploreData::RefreshStatus` 与 `daily_perfect_prize`

`RefreshStatus`（0x36E9C70，symmap:65306）读取的键与落点（verified）：

| 键 | 类型 | 落点 | 备注 |
|---|---|---|---|
| `map_id` | Int | `DailyExploreData+0x1C`（mapId） | |
| `spot_id` | Int | 参与 `SetCurSpotId(spot_id, prev_spot_id)`；若 `curSpotIdCache != -1` 用缓存值 | |
| `prev_spot_id` | Int | 同上（第二参） | 0 表示无前点 |
| `total_spot_num` | Int | +0x3C | 只写不做校验 |
| `total_boss_num` | Int | +0x40 | 非 0 时把 `DailyGameAutoPlanController.Status` 置 1 |
| `total_complete_num` | Int | +0x44 | |
| `total_ex_num` | Int | +0x48 | |
| `difficulty` | Int | +0xD0 | |
| `next_free_time` | Int | +0xD4 | |
| `fight_environment_skill` | String | `RefreshFightSkill` | 见 §5.2 |
| `plan` | String | `DailyGameAutoPlanController.ReadPlanData` | 见 §4 |
| `ex_ticket` | Int | +0xA0 | |

`daily_perfect_prize` 不在 RefreshStatus 里，而在 `RefreshAllData`/`RefreshMapStatus`：

- `RefreshAllData` 0x36E94B0–0x36E950C：`daily_perfect_prize` → `JsonData::get_Int` → 存 `DailyExploreData+0x34`。
- `RefreshMapStatus` 0x36EB9CC–0x36EB A38：同一键 → `+0x34`。
- `get_havePerfectPrize`（0x36E409C，symmap:65257）：`return [this+0x34] != 0`。
- `DailyMapCreater::GetPrize`（0x2EAA9D4，symmap:41323）在 `havePerfectPrize` 为真时：
  - 取 `ptItemId = [DailyExploreData+0x28]`，用静态表查出该道具定义；
  - `ItemPackage::.ctor(item, count = [DailyExploreData+0x34])`（0x2EAA B34/B54），即把该数值当成**积分道具的数量**展示。

**结论（verified）**：`daily_perfect_prize` 是 **int = 完美通关额外发放的积分点数（= 积分道具个数）**；`0` 表示本周期没有/未获得完美奖励，非 0 表示有。它**不是**“已领标记”，也**不是**“完美点数阈值”。
官方参数（`server/data/stc/game_config_info.json:525`）：`daily_perfect_prize = "1:300,2:400,3:500,4:500"` —— 难度→完美奖励积分点数；与上面的“数量”用法一致。
`GetPerfectPrizeByDifficulity`（0x36E69B8，symmap:65288）会把该字符串解析成 `difficulty -> int` 字典；该方法在本 Android 包里**无调用者**（dead code / Lua 侧），实际数量以响应字段为准。

---

## 3. `Mission/startMission`：`daily_param` / `ticket_type` / `ticket_info` / `fight_environment_skill_info`

### 3.1 请求侧（verified）

`DeploymentController::RequestStartMission`（0x20973A4，symmap:8085）在 `MissionInfo.get_isDailyExploreMission` 为真时追加：

```json
"daily_param": { "spot_id": <DailyExploreData.GetNewSpotId()>, "ticket_type": <GetTicketCostType(hex)> },
"fight_environment_skill_info": { "<optionId>": <delay int>, ... }
```

证据：
- `WritePropertyName("daily_param")` 0x209A9C8；`WriteObjectStart` 0x209A9DC。
- 属性 `spot_id`（字面量槽 0x7AFFAA0）0x209AA28；值 `GetNewSpotId()` 0x209AA5C；`Write` 0x209AA70。
- 属性 `ticket_type`（槽 0x7AE15A8）0x209AA9C；值由 `dictDailyMapHex.TryGetValue(GetNewSpotId())` 得到的 hex 调 `GetTicketCostType` 0x209ABB8；查不到时走错误分支并 **默认写 2**（0x209AD7C `mov w1,#2`）。
- `fight_environment_skill_info`（槽 0x79F6E28）0x209ADA0；随后 `WriteObjectStart`，遍历 `DailyExploreData.dyOptionList`（+0x60），每项写 `属性名 = 该项 id`、`值 = 该项 +0x24`（`DailyEventSkillDynamicData.delay`）。这是**请求**形状（object）。

`ticket_type` 语义：
- `GetTicketCostType`（0x36DFCF8）与 `GetResCostByGroup`（0x36DFDE4）的方法体在磁盘 .so 上是**加密**的（首 32 字节非合法 ARM 指令；对比 0x36E60F4 的明文），无法静态定值 → value 1/2 的精确含义 **unconfirmed**。
- 可确定：失败分支默认 `2`；`GetTicketCostByGroup`（0x36E60F4）读取 `DailyExploreData+0xA8` 的字典（由 `InitTicketCost` 用 `daily_ticket` 配置构建）；`GetResCostByGroup` 用 `daily_ticket_cost` 构建。合理推断：`1`=用探查许可证（道具 10702）支付，`2`=用四资源支付。服务端不要依赖该值做唯一裁决，应按“许可证够→扣证；否则扣资源；不能混扣”自行校验并可忽略客户端选择。

### 3.2 响应侧 `daily_info`（verified）

`DeploymentController::RequestStartMissionHandle`（0x209B32C，symmap:8087）在 `isDailyExploreMission` 且响应含 `daily_info` 时调用 `DailyExploreData::AnalysicsDailyInfoStartMission`（0x36EA14C，symmap:65308）：

```json
"daily_info": {
  "ticket_info": { "item_list": {"<itemId>": "<signed delta>"}, "rs": {"mp": <int>, "ammo": <int>, "mre": <int>, "part": <int>} },
  "fight_environment_skill_info": [ { "<optionId>": "<duration>" } , ... ]
}
```

`AnalysicsDailyInfoStartMission` 只做两件事：
- 含 `ticket_info` → `SetDailyExploreRes(ticket_info)`；
- 含 `fight_environment_skill_info` 且 `Count >= 1` → `RefreshFightEnvSkillDuration(...)`。

`SetDailyExploreRes`（0x36EA2B4，symmap:65309）：
- `ticket_info.item_list`：object；遍历 `Keys`，key 用 `Int32.TryParse` 得 itemId，value 用 `get_String` 后 `Int32.TryParse` 得数量；然后
  `GameData.SetItem(itemId, GameData.GetItem(itemId) + value)`（0x36EA550–0x36EA58C）。
  **注意是“加上”，因此消耗必须发负数增量**（例如 `{"10702": "-6"}`）。这一点由代码形状可确认（verified）；官方是否真的发负数 **unconfirmed**（无官方样本），实现时应以负数为准，并在 `GF_DAILY=1` 的探针里实机校验。
- `ticket_info.rs`：object；固定读 `mp / ammo / mre / part` 四个键（字面量槽解析：0x7B0D360='mp'、0x7B38CD0='ammo'、0x7B2E9C8='mre'、0x7A37B58='part'），分别 `UserInfo.get_xxx() + value → set_xxx`（0x36EA7FC–0x36EA8F4）。同样是**增量**。

`RefreshFightEnvSkillDuration`（0x36EA964，symmap:65310）：
- 入参是**数组**（`JsonData::get_Item(int)` 0x36EAA70），每个元素是 object；
- 对元素每个 key：`Int32.Parse(key)` = option/skill id；`element[key]`（String）→ `Int32.TryParse` = duration；
- 在 `dyOptionList` 中按 id 找到 `DailyEventSkillDynamicData`，把 `+0x24`（delay）设为 duration；找不到打 `NDebug::LogError`。
- 结论：响应里 `daily_info.fight_environment_skill_info` 必须是 **`[{"<id>": "<duration>"}]` 形式的数组**；只发 object（请求形状）会让 `get_Item(0)` 取不到元素。value 建议发字符串，保证 `get_String` 不抛。

---

## 4. `Daily/startPlan` / `Daily/finishPlan`

### 4.1 `plan` 串（verified）

`RequestDailyStartPlan::Request`（0x27EE5F4，symmap:23755）用 `StringBuilder` 拼：

```
<score>,<flag>|<id1>,<id2>,...
```

- 第 1 段 `[RequestDailyStartPlan+0x40]`（`score`，int，`ToString`）0x27EE6C0–0x27EE714；
- 追加 `','`（0x27EE708）；
- 第 2 段是一个全局 bool：`[singleton+0xB8+0x44] ? "1" : "0"`（0x27EE718–0x27EE75C）→ `DailyGameAutoPlanController.onlyuseticket`（typed_inventory: `DailyGameAutoPlanController onlyuseticket bool`）；
- 追加 `'|'`（0x27EE798）；
- 遍历 `[RequestDailyStartPlan+0x38]`（`ids`，List<int>），逗号分隔（0x27EE7C0–0x27EE830）。
- 最后 `WritePropertyName("plan")` + `Write(sb.ToString())`。

字段来源（typed_inventory）：`DailyGameAutoPlanController.scoreStart:int`、`onlyuseticket:bool`、`currentDailyPlan.planSpotIDs:List<int>`。

### 4.2 服务端职责（契约）

对 `plan` 串解析后必须校验：
1. `ids` 全部是**当前 map** 的 5208.spot_id、`spot_type != 5`（障碍）、且尚未完成（`spot_num <= 0`）；
2. 连通性来自 **5195.neighbor**（`|` 分隔的 spot id）；首点必须与当前 `spot_id` 连通；后续每个目标点必须与前一个目标点连通（BFS，障碍点不可通行）。
   - 2026-10-29 实机修正（round1_i8.2 全选）：客户端下发的是**目标点串**，相邻两个目标之间由 AI 自行寻路，不要求 5195 直接相邻——34 点计划中 99→85 实际经 92。旧实现按“直接相邻”整单拒绝是错的。
3. 计划总点数**不受 `daily_spot_range` 限制**（它是 5230 官方推荐路线的步数，见 build_alt_route）。实机客户端「全选」一次下发 34 点并在 startPlan 被拒（resp 125B）后仍继续执行客户端侧计划，导致服务端 status/plan_ids 与真实执行脱节。服务端只做防溢出检查：`len(ids) <= 当前地图点数`。
4. 付费方式二选一：`onlyuseticket=1` 只用许可证（10702），`0` 只用四资源；不能混扣；总数按 `daily_ticket`（按 difficulty_group）或 `daily_ticket_cost`（按 difficulty）；
5. 保存 plan 到 status 的 `plan` 字段；响应可只回 ack（客户端 `RequestDailyStartPlan::SuccessJsonHandleData` 0x27EE998 不解析任何键，只走 delegate）。

### 4.3 `finishPlan.mission_drop`（verified 键集）

`RequestDailyFinishPlan::SuccessJsonHandleData`（0x27EE31C，symmap:23752）：
- 取响应 `mission_drop` → `NDebugJson::Log`；
- 序列化后 `String.Replace("\\","")`，再 `JsonMapper::ToObject(...)`（0x27EE488–0x27EE494）。没有直接逐键读取。
- `DailyGameAutoPlanSettlement::CheckDrop`（0x2C6C110，symmap:35069）是灰域结算 UI 的实际消费者，`keyscan` 只读到 **4 个键**：

| mission_drop 键 | 形状 | 客户端用法 |
|---|---|---|
| `gun` | object/array，key 为 gun_id（`Int32.Parse`），value `get_Int`=数量 | 人形掉落 |
| `equip` | 同上，key=equip_id | 装备掉落 |
| `component` | 同上，key=component_id | 普通装甲组件 |
| `v_component` | 同上，key=vehicle_component_id | 载具/装甲组件（难度 4） |

- `mission_drop` 同时会被 `GameData::AnalysisMissionResultReward` 交给 `Package::GetPackage`（通用包解析：`reward_gun/reward_equip/reward_prize/real_prize_info/reward_component/reward_item/user_exp/mp/ammo/mre/part/gem/gem_pay/bp/bp_pay/core/gift/furniture/commander_uniform_id` 等），所以额外键**不会崩**；但灰域结算 UI 只认上表 4 个。
- 推荐实现：`mission_drop = {"gun":{"<id>":n},"equip":{...},"component":{...},"v_component":{...}}`，无掉落发空对象 `{}`（`CheckDrop` 对每个键先 `Contains`，缺键安全）。

---

## 5. `Daily/eventOption` 响应与 `fight_environment_skill` 串

### 5.1 请求/响应（verified）

- 请求（`RequestGetDailyEventOption::Request` 0x2E8DBF0，symmap:41110）：`{"spot_id": int, "option_id": int}`。
- 成功回调（0x2E8DE08）：
  1. `set_curSpotIdCache(GetNewSpotId())`；
  2. `RefreshMapStatus(response, spot_id)`（尾调用 0x2E8DEF4）。
- `RefreshMapStatus`（0x36EB700，symmap:65313）读取：
  - `daily_pt_item`：object，取第一个 key 解析为 ptItemId，value `get_Int` → `GameData.SetItem(ptItemId, value)`（**绝对值**，不是增量）；空对象/`Count<1` 跳过；
  - `daily_status_with_user_info`：整对象交 `RefreshStatus(json, 1)`；
  - `daily_mail_list`：`Count > 0` → `haveMail`（+0x30）；
  - `daily_perfect_prize`：Int → +0x34；
  - 然后把请求里的 `spot_id` 对应 hex 的 `haveFinish` 置 1。
- 响应键结论：`daily_pt_item`、`daily_status_with_user_info`、`daily_mail_list`、`daily_perfect_prize`。缺键安全（都先 `Contains`）；但 `daily_status_with_user_info` 建议给全，否则状态不刷新。

### 5.2 `fight_environment_skill` 串（verified）

`DailyExploreData::RefreshFightSkill`（0x36EBCE4，symmap:65316）：
- 先按 `';'`（0x3B）切分 entries；
- 每个 entry 再按 `','`（0x2C）切分，**要求 ≥5 段**；
- 依次 `Int32.Parse`：
  `f0=id`, `f1=skill`, `f2=round_duration`, `f3=battle_duration`, `f4=delay`；
- 构造 `DailyEventSkillDynamicData(id, skill, round_duration, battle_duration, delay)` 并加入 `dyOptionList`。

格式：

```
fight_environment_skill = "<id>,<skill>,<round_duration>,<battle_duration>,<delay>;<id>,... ;"
```

官方样本（samples.json `Index/index.daily_status_with_user_info`）：`"1,12021101,-1,-1,0"` —— 与解析一致（id=1, skill=12021101, 其余 -1/-1/0）。
允许空串（无环境技能）；`RefreshStatus` 只在含键时调用。

---

## 6. `Mission/simu`（扫荡）

- 请求：`{"mission_id": int}`（`RequestDailyExMissionMop::Request` 0x27ED5E8，symmap:23740）。对应 `RequestUrls.DailyExMissionMop` → 字面量 `Mission/simu`（RequestUrls::.cctor 0x2374A54 引用该串）。
- 响应解析（`SuccessJsonHandleData` 0x27ED784，symmap:23741）：
  1. `GameData::AnalysisMissionResultReward(response)`（0x2125290，symmap:8767）——与战斗奖励同一套键；
  2. `DailyExploreData.ex_ticket`（+0xA0）**本地减 1**（0x27ED834–0x27ED854）。
- 因此服务端必须：
  - 校验该 560xxx 已通关且 `ex_ticket > 0`，扣 1（每周期上限 `daily_ex_ticket=3`，game_config_info:489）；
  - 返回与战斗结算同形的奖励键：`reward_gun`（元素含 `gun_id/gun_with_user_id`）、`reward_equip`、`reward_prize`（元素含 `prize_id/real_prize_info`）、`reward_component`、`reward_item`（元素含 `item_id/item_num`），可再加 `mission_drop`；
  - 幂等：客户端自己扣数，重放请求会再次扣/发奖 → 必须用 `(cycle,mission_id)` 记录。
- 请求键只有 `mission_id`，没有次数/ticket 字段；上限由服务端裁定。

---

## 7. `Mission/battleFinish` 灰域分支

### 7.1 客户端实际做的事（verified）

`GameData::AnalysisMissionResult`（0x2120F18）在 `MissionInfo.get_isDailyExploreMission()` 为真时调用：
`DailyExploreData::OnBattleFinish(response, <result 字段> > 2)`（0x21235C0）。

`OnBattleFinish`（0x36E421C，symmap:65260）只做：
- 打日志 `战斗结束：<win>`；
- `battleWin = win`（+0x38）、`battleFail = !win`（+0x39）；
- `win ? set_curSpotIdCache(newSpotId) : set_curSpotIdCache(curSpotId)`。

**它不读任何 daily_* 响应键。** `RequestBattleFinishHandle`（0x2168070）也不调用 `GameData::ReadUserInfo` / `RefreshStatus`（本会话对 0x2168070–0x2168648 全量扫 `bl` 确认）。
`daily_status_with_user_info` 的战斗侧解析入口是 `MissionAction::ReadDailyExploreData`（0x2967E28，symmap:27571，只读 `spot_id` 后尾调 `RefreshStatus`），它由 `GameData::ReadUserInfo`（0x210C6D4，symmap:8746）在**含该键的用户信息响应**（登录/startMission 等）里调用。

### 7.2 契约

`Mission/battleFinish` 响应（灰域）：
1. 通用战斗结果/奖励键：`reward_gun/reward_equip/reward_prize/reward_component/reward_item/mission_drop`（同 §6）。灰域掉落放 `mission_drop` 或 `reward_*`，两者客户端都能解析；灰域结算 UI 只看 `mission_drop` 的 4 个键。
2. **不必**在 battleFinish 响应里带 `daily_status_with_user_info`（当前客户端此路径不解析；带上也安全）。
3. 服务端职责（幂等）：
   - 胜：按 `mission_item`（5016，格式 `10736:N`）或 5203.`daily_pt` 加积分点（发 pt 道具）；更新进度计数；把该 `spot_id` 的 `spot_num` 置 >0；更新 `spot_id/prev_spot_id`；
   - 负/中止：不加点、不推进、不改 `spot_num`，可重试；
   - 重放幂等：用 `(cycle,map_id,spot_id,mission_id)` 去重，重放不得重复发奖；
   - 下一次 `Daily/index`/`startMission` 时把最新 `daily_status_with_user_info`（12 键）与 `daily_map_with_user_info` 下发，客户端即同步。
4. 点数入账的客户端落点：只有 `daily_pt_item`（RefreshAllData/RefreshMapStatus → `GameData.SetItem`，绝对值）与 `daily_status_with_user_info`；所以服务端在 battleFinish 里先把积分道具数量改好，后续响应用 `daily_pt_item` 反映。

---

## 8. `Mission/eventDraw`

- 请求（`RequestDrawEvent::Request` 0x2B0DA10，symmap:31440）：`{"mission_group_id": [int,...]}`（官方实抓同形，见 `server/logs/requests.log` 的 `Mission/eventDraw req='{"mission_group_id":[]}'`）。
- 响应（`SuccessJsonHandleData` 0x2B0DCCC，symmap:31441）读取：

| 键 | 形状 | 客户端用法 |
|---|---|---|
| `draw_info` | **根级数组**；元素 `{draw_event_id:int, draw_num:int, draw_endtime:int}` | 建 `GameData+0x2F0` 字典（活动抽奖信息） |
| `mission_group_today_reset_num` | **根级数组**；元素 `{mission_group_id:int, num:int}` | 建 `GameData+0x2F8` 字典 |
| `tomorrow_unix` | 根级 int | 次日刷新时间戳 |
| `after_days` | 根级 int | 刷新间隔天数 |
| `item_limit_with_user` | **根级数组**；元素 `{item_id:int, daily_get:int, quota:int, event_get:int, daily_clear_time:int}` | 构造 `ItemLimit(item_id)`，写 +0x14 daily_get / +0x18 quota / +0x1c daily_clear_time / +0x20 event_get；若 `daily_clear_time < 今日阈值` 则 daily_get 置 0；按 item_id 存 `GameData+0x2E8` |
| `mission_entrance` | **根级 object**（key=mission key 字符串）；每个 value 含 `{mission_entrance_package_id:int, content:?, next_k:?}` | 构造 `OPSMissionEntranceInfo`，+0x10=mission_entrance_package_id，并解析 content/next_k |

- `special_type=9` 的实际含义：`MissionCombination..ctor`（0x2F5EA98）把服务端 `special_type` 归一化：
  `0 → 0`；`1 → 1`；`88 → 1`；`89 → 0`；**其它所有值（含 9、2..87、90+）→ 9**。
  即 `9` 是“通用/默认”组合类型，不是专门的剧情类型。灰域剧情点实际由 5208 `spot_type=4` + 5210/5211 驱动（见 §11），不是靠 `special_type=9` 判断。
- 对 `special_type=9` 的正确响应：至少保证 `draw_info` 是数组（空数组合法；客户端对每个键先 `Contains`，缺键也安全），**不要**回战斗/夜战模板。PLAN §1.3 的“转圈/回主界面”根因是地图生成侧把剧情点当夜战空模板（`MissionPanelTitle` 实例化失败），不是 eventDraw 的返回键。
- **注意（本轮复核修正）**：`SuccessJsonHandleData` 解析的根键不止 4 个，而是 6 个：`draw_info / mission_group_today_reset_num / tomorrow_unix / after_days / item_limit_with_user / mission_entrance`。前 4 个之外的两个是活动限购与 OPS 入口信息；缺键有 `Contains` 保护、最小 payload 仍安全，但“只解析 4 个键”是错误陈述。所有键都在**根级**，不要塞进 `draw_info` 元素（`ASSET_DIFF` 若写成嵌套层级，以本文件为准）。
- 精确的最小官方 payload：`{"draw_info":[],"mission_group_today_reset_num":[],"tomorrow_unix":<ts>,"after_days":0}` 为合理实现；官方是否要求 `num`/`item_limit_with_user` 等字段 **unconfirmed**。

---

## 9. 端点请求/响应键总表

端点串来自 metadata 字面量表（`Daily/index`=29051 … `Daily/eventOption`=29065，见 §15 命令），全部由 `RequestUrls::.cctor`（0x2374900 区段）引用；类名与请求体一一对应。

| 路由 | 请求键 | 响应键/客户端行为 | 客户端类（VA） |
|---|---|---|---|
| `Daily/index` | 无（空 body） | → `RefreshAllData`：`daily_pt_item`、`daily_perfect_prize`、`daily_mail_list`、`daily_status_with_user_info`、`daily_map_with_user_info`、`daily_explore_data_request`(可选本地缓存串) | `RequestGetDailyExploreHexMap`（0x2E8DF78 / Succ 0x2E8E0F8） |
| `Daily/resetMap` | `difficulty:int` | `Clear()` + `RefreshAllData`，与 index 同构；之后 `curSpotIdCache=-1`、`lastPlayDayNightAnimFinishCount=-1`、`havePlayHelicopterAnim=0`、`haveShowExHexEffect=0` | `RequestDailyExploreResetMap`（0x27EDED4 / 0x27EE0A0） |
| `test/dailyMapRouteList` | 无 | `{map_route_list:{ "<map_id>": {map_id:int,is_check:int,route:str,route2:str} }}`；object，key=map id | `RequestDailyExploreMapRouteList`（0x27ED868 / 0x27ED9E8） |
| `test/mapRouteSetCheck` | `map_id:int, is_check:int` | 明文 ack；客户端成功回调不解析任何键 | `RequestDailyExploreMapRouteSetCheck`（0x27EDBA4 / 0x27EDDBC） |
| `Daily/startPlan` | `plan:"score,flag|id,..."` | ack（客户端不解析键，只走 delegate） | `RequestDailyStartPlan`（0x27EE5F4 / 0x27EE998） |
| `Daily/finishPlan` | 无 | `{mission_drop:{...}}`（见 §4.3） | `RequestDailyFinishPlan`（0x27EE1D4 / 0x27EE31C） |
| `Daily/getExmissionLog` | `mission_id:int` | 客户端不解析键；返回该 560xxx 的重放/记录（形状未定） | `RequestDailyExMissionLog`（0x27ED330 / 0x27ED4CC） |
| `Mission/simu` | `mission_id:int` | 战斗奖励键（§6），本地 `ex_ticket-1` | `RequestDailyExMissionMop`（0x27ED5E8 / 0x27ED784） |
| `Daily/eventOption` | `spot_id:int, option_id:int` | `daily_pt_item`、`daily_status_with_user_info`、`daily_mail_list`、`daily_perfect_prize`（§5） | `RequestGetDailyEventOption`（0x2E8DBF0 / 0x2E8DE08） |

补充：
- `daily_status_with_user_info` 官方 16 键（samples.json `/index.php/1000/Index/index`）：`id,user_id,map_id,difficulty,spot_id,prev_spot_id,skill_incr_id,fight_environment_skill,ex_ticket,rotate_start_time,total_spot_num,total_boss_num,total_complete_num,plan,mission_drop,total_ex_num`；客户端 `RefreshStatus` 实际消费 12 个（上表 §2），`skill_incr_id`/`rotate_start_time`/`user_id`/`id` 客户端不读。
- `daily_map_with_user_info` 是**数组**；`daily_pt_item` 是**单键 object** `{"<ptItemId>":<count>}`（客户端只取第一个 key）；`daily_mail_list` 是数组。
- `map_route_list` 是 object（key=map_id 字符串）；`route/route2` 是逗号分隔的 spot_id 序列，格式同 5230（见 §11）。

---

## 10. 5209：PC 10 列 → Android 9 列 `iissssssi`

### 10.1 PC `5209.stc`（verified，实读文件）

`D:/steam/steamapps/common/GIRLS' FRONTLINE/GrilsFrontLine_Data/StreamingAssets/Res/Pc/stc/5209.stc`
容器头：`table=5209, payload=21913, rows=34, cols=10, types=05 05 05 0B 0B 0B 0B 0B 0B 0B`（3×int + 7×string）。
行块目录 4 项（first_row_id = 1/11/21/31，块首偏移 53/6483/12913/19343）。

PC 列（按字节顺序）：

| 列 | 类型 | 名称（按 Android 类字段反推） | 样例（行1） |
|---|---|---|---|
| 0 | int | id | 1 |
| 1 | int | type | 1 |
| 2 | int | item（本周期积分道具 id） | 10703 |
| 3 | string | pt（30 档阈值，逗号分隔） | `200,400,...,6000` |
| 4 | string | gift（首轮 30 个 5079 奖励 id） | `150001,...,150030` |
| 5 | string | gift2（普通轮 30 个） | `150031,...,150060` |
| 6 | string | start_time | `2023-04-20 10:00:00` |
| 7 | string | end_time | `2023-05-18 10:10:00` |
| 8 | string | gift_background | `pointsbg1` |
| 9 | string | （Android 无对应字段，丢弃） | 33 行为 `""`，第 34 行为 `"1,28"` |

### 10.2 Android 9 列（verified）

`Cmd.StcDaily_pass::_Pack`（0x4534C10，symmap:99055）按以下顺序写：

`[0x14]int(id) → [0x18]int(type) → [0x20]str(pt) → [0x28]str(gift) → [0x30]str(gift2) → [0x38]str(start_time) → [0x40]str(end_time) → [0x48]str(gift_background) → [0x50]int(item)`

即 **`iissssssi`**（id:int, type:int, pt:string, gift:string, gift2:string, start_time:string, end_time:string, gift_background:string, item:int），与 `typed_inventory.v2.tsv` 的 `Cmd.StcDaily_pass` 字段类型序列一致。

映射：

| Android 列 | ← PC 列 | 说明 |
|---|---|---|
| 0 id | 0 | |
| 1 type | 1 | |
| 2 pt | 3 | 原样字符串 |
| 3 gift | 4 | |
| 4 gift2 | 5 | |
| 5 start_time | 6 | |
| 6 end_time | 7 | |
| 7 gift_background | 8 | |
| 8 item | 2 | **位置从第 3 移到第 9** |
| — | 9 | 丢弃（含义 unconfirmed） |

### 10.3 Android 解析约束（verified）

- 当前 `port/out/stc/tables2/5209.json` 为 **0 行/0 列**（空表）；`server/data/stc/` 也无 5209 数据。
- 客户端 `DailyPointPrizeInfo.isOpenTime`（0x2EBB67C，symmap:41517）：
  `start_time < GameData.GetCurrentTimeStamp() < end_time`（严格不等）；空/缺失时间会让 `GetStartTime/GetEndTime` 取不到值。
- 空表造成的实机错误日志（verified）：`server/logs/requests.log:34852`（及 35090/37681/37816/37898/38346/38422/81748/94480）上报
  `daily_pass 表没有开放时间的配置`。即：**5209 必须至少有一行 start_time/end_time 覆盖当前时间**，否则灰域积分页判死。
- 重建 5209 时容器要求：`u16 table=0x1459(5209)`、`u32 payload=size-6`、`u32 rows`、`u8 ncols=9`、列类型 `05 05 0B 0B 0B 0B 0B 0B 05`、随后 `(u32 firstRowId,u32 blockOffset)×M` 目录、行区（字符串编码 `[enc u8][len u16][utf8]`，`enc=1`）。
- 客户端只按 **`Cmd.StcDaily_pass` 的 9 字段**解析；多一列/少一列都会列错位（`Res_stcDaily_passList::_UnPack` 0x3CB80FC 走通用 `CmdUtils::ReadArray`，顺序即 `_Pack` 顺序）。

---

## 11. 5195 / 5200 / 5201 / 5203 / 5206 / 5207 / 5208 / 5210 / 5211 / 5212 / 5230 / 5231

表号与类/列来自 `port/out/stc/tables2/<id>.json`（`col_types` 与 `typed_inventory.v2.tsv` 的字段类型逐一对齐），样例为实际行。

### 11.1 5195 `StcDaily_map`（地图底图/邻接），9 列 `issiiisii`

列：`id:int, coordinate:string, type:string, random:int, start:int, prize_tag:int, neighbor:string, map_label:int, boss:int`
样例：`[1, "-4;6", "1", 0, 1, 0, "9|10|2", 1, 0]`
- `coordinate` 是 `"x;y"`；`neighbor` 是 `|` 分隔的相邻 spot_id；`start=1` 为起点；`boss` 疑似 boss 点标记；`map_label` 1/2 分池（共 141 行，label1=70、label2=71）。
- 邻接校验以 `neighbor` 为准（不是坐标）。

### 11.2 5200 `StcDaily_map_light`，16 列 `iisssififffssiss`

列按序：`id:i, season_code:i, light_color:s, light_pos:s, light_dir:s, light_angle:i, light_brightness:f, shadow_angle:i, bright_contrast_ratio:f, dark_contrast_ratio:f, light_tex_brightness:f, dir_light_shadow_colorLock:s, model_tex_color:s, state_code:i, model_name:s, dir_light_shadow_colorUnLock:s`
样例：`[1,1,"244|237|224|255","1.95|5.42|-16.30","-0.45|-0.43|0.78",-1,1.4,0,1.0,0.1,1.5,"0|0|0|188","255|255|255|255",1,"","0|0|0|211"]`
（`|` 分隔的是省 token 的浮点/颜色分量串。）

### 11.3 5201 `StcDaily_map_model`，6 列 `iissss`

列：`id:i, type:i, difficulty_group:s, height_region:s, code:s, icon_deviation:s`
样例：`[1,5,"0","2.0,2.5","Block01",""]`（`code` 与 5208.model_code 对应）。

### 11.4 5203 `StcDaily_mission_group`，7 列 `iiiiisi`

列：`id:i, type:i, difficulty:i, difficulty_group:i, state_type:i, mission_group:s, daily_pt:i`
- 138 行，恰好每个 `(type,difficulty,difficulty_group,state_type)` 一条；`type ∈ {1,2,3,6}`，`difficulty ∈ {1,2,3,4}`，`difficulty_group ∈ {1..6}`，`state_type ∈ {1,2}`（1 昼/2 夜，**昼夜是两条不同行**）。
- `mission_group` 是该组合的任务池：逗号分隔的 mission id 列表（样例长度 126，前 3 个 `500001,500031,500061`）。
- `daily_pt` 是该组合每场的基础积分（样例 30/45/...）；点数优先用 5016.`mission_item`（形如 `10736:N`），回退本列。
- 服务端选任务：先按 `(spot_type→type, difficulty, difficulty_group, state_type)` 找到唯一 5203 行，再按确定性种子从 `mission_group` 取一个 id；day/night 分别取 state_type=1/2 的行。

### 11.5 5206 `StcDaily_note`，4 列 `isss`

列：`id:i, name:s, title:s, code:s`；样例 `[1,"daily_note-10000001","daily_note-20000001","RecordIcon3"]`。`code` 是记录图标。

### 11.6 5207 `StcDaily_gunequip_obtain`，6 列 `iiiiis`

列：`id:i, type:i, equip_or_gun_id:i, get_type:i, is_limit:i, drop_difficulty:s`
- 165 行：`type=1`（24 行，gun_id 3..105，`drop_difficulty=",1,2,3,4,"`）、`type=3`（141 行，component id 1001..，`drop_difficulty=",4,"`）。
- 全部 `get_type=1`、`is_limit=0`。
- `type=1` → 人形（gun_id）；`type=3` → 装甲/载具组件（难度 4 专属）；`drop_difficulty` 两侧逗号包裹，按 `,` split 后取有效难度。
- 客户端没有“首通”字段；是否首次由服务端按持有/收集判定（`CheckGunHasDailyGameObtain` 0x36E7038、`CheckEquip...` 0x36E7198、`CheckComponent...` 0x36E72F8 均存在）。

### 11.7 5208 `StcDaily_map_spot`，8 列 `iiiiii ss`

列：`id:i, map_id:i, spot_id:i, spot_type:i, sub_type:i, difficulty_group:i, model_code:s, model_height:s`
- 10300 行 / 150 图；每图 66 或 70 个 spot。
- `spot_type` 分布：`1:4446, 2:667, 3:676, 4:450, 5:3800, 6:211, 7:50`；`sub_type`：0=10000、1=150（起点，`Fighthouse_01`=72 行 + `Fighthouse_02`=78 行）、2=150（boss，全为 `Bosstower_01`）。
- `difficulty_group` 0..6；6 只出现在 boss 行（150 行），0 只出现在障碍/事件行。
- **注意**：PLAN 的 `spot_type 1/2/3/6 + 5 障碍 + 4 事件` 不完整——还有 `spot_type=7`（50 行，`model_code=VehicleAdvanced_01`，疑为载具/装甲突击点）；`spot_type=5` 是障碍；`spot_type=4` 是对话/事件（`Dialoguetower_*`）。
- `model_code/model_height` 只影响表现，不影响契约。

### 11.8 5210 `StcDaily_event`，6 列 `isssss`

列：`id:i, name:s, hint:s, script:s, options:s, notes:s`
样例：`[10,"daily_event-10000010","daily_event-20000010","daily_event-30000010","101,102,203,204,301,302,401,402,501,502,601,602","daily_event-40000010"]`
- `options` 是逗号分隔的 5211.id 池；`notes` 指向 5206（记录）。
- （`tables2/5210.json` 的 `class_guess` 误标成 `StcMission_win_step_control`，但列型 `isssss` 与 `Cmd.StcDaily_event` 完全一致，且内容为 `daily_event-*`；以 `Cmd.StcDaily_event` 为准。）

### 11.9 5211 `StcDaily_event_option`，7 列 `iisbiii`

列：`id:i, fight_environment_skill_id:i, description:s, balance_out:b, round_duration:i, battle_duration:i, delay:i`
样例：`[101,12020101,"daily_event_option-10000101",true,-1,-1,0]`
- `fight_environment_skill_id` 即 §5.2 串里的 `skill`（样例 12020101/12020201/12020301/12020401）。
- `balance_out` 全表为 true；`round_duration/battle_duration/delay` 为 -1 表示用默认。
- `description` 是语言键。

### 11.10 5212 `StcDaily_mission_difficulty_group`，16 列 `isisssssssssssss`

列：`id:i, name:s, recommend_gun_level:i, recommend_fairy_level:s, recommend_fairy_tip:s, recommend_fairies:s, recommend_squad_level:s, recommend_squad_tip:s, recommend_squads:s, recommended_vehicles:s, recommended_vehicle_tip:s, recommended_vehicles_effect:s, default_effects:s, event_effects:s, default_bg:s, event_bg:s`
- 4 行 = 4 难度。难度 1/2/3/4 的 `default_bg` 分别 `#FFFFFFFF/#B5522CFF/#9F342BFF/#802E3DFF`。
- 难度 4：`recommended_vehicles="1,2"`、`recommended_vehicles_effect="30000"`、`default_effects="RC_ndsj"`；难度 3 `default_effects="DailyUIEffect"`。
- `recommend_gun_level` 65/90/110/110；`recommend_fairy_level` `"45,1"/"80,2"/"90,4"/"90,4"`（等级,品质）。
- （`game_config_info` 另有 `daily_difficulty_recommend="1000,2000,3000,4000"`，客户端无消费点，作服务端强度参考。）

### 11.11 5230 `StcDaily_map_route`，4 列 `issi`

列：`map_id:i, route:s, create_date:s, map_label:i`
- 150 行；`route` 是逗号分隔的 spot_id 序列（如 `1: "63,56,57,58,50,42,34,27,20,13"`），`create_date` 全空，`map_label` 1/2。
- `test/dailyMapRouteList` 的 `route/route2` 用同一字符串格式。

### 11.12 5231 `StcDaily_exmission_group`，6 列 `iiiiii`

列：`id:i, mission_id:i, state_type:i, vehicle_id:i, effect:i, mission_floor:i`
样例：`[1,560001,1,1,30000,5]`、`[2,560002,1,1,40000,6]`、`[6,560006,1,1,100000,26]`
- 70 行，`mission_id` 全为 560xxx（560001 起），`state_type=1`，`vehicle_id ∈ {1,2}`，`effect` 30000..（装甲突击推荐效能），`mission_floor` 5,6,11,...,（步长 5）。
- 载具战斗进入用 `limit_vehicle=1`、`turn_limit=4`（PLAN §3.6）；`recommended_vehicles/effect` 来自 5212 难度 4。

---

## 12. 轮次、重置、首轮/普通积分奖励、首通/完美

### 12.1 积分与轮次（verified）

- 积分点不是独立货币，而是**积分道具的持有数**：`DailyPointPrizeInfo.get_pointItemID` 返回 `this+0x50`（对应 5209 的 `item` 列，10703..10736 逐期），`get_points` = `GameData.GetItem(pointItemID)`（0x2EBB7B0）。服务端用同一 item id 记账，`daily_pt_item` 回绝对值。
- `MaxPoint`（0x2EBB9C4）= 字段 `maxPoint`（+0x68），为 0 时取 `prizeList` 最后/最大阈值；对 5209 就是 `pt` 的第 30 档（6000）。
- `GetPointRound`（0x2EBB8F4）：
  - `points <= MaxPoint` → `1`；
  - 否则 `ceil(points / MaxPoint)`（浮点除后 `fcvtps` 向上取整）。
- `HasCompleteFirstRound`（0x2EBC028）= `points > MaxPoint`。
- `GetPointRoundByPt(pt)`（0x2EBC0B0）：`MaxPoint > pt` 或 `MaxPoint >= pt` → `1`；否则从 round=1 递增到 `MaxPoint*round >= pt`。即绝对阈值按轮次平移：`abs_threshold = (round-1)*MaxPoint + pt[i]`。

### 12.2 5209 `pt/gift/gift2`（verified）

`DailyPointPrizeInfo::get_prizeList`（0x2EBBA64，symmap:41523）会取三个字符串字段按 `','` 分别 split，并对三者数量做一致性校验；不一致时打印
`日常积分奖励 pt gift gift2 字段解析数量不匹配,`（字面量 0x7B0...，本会话 keyscan 到该串）。三个字段即 `pt / gift / gift2`。
- `pt[i]`：第 i 档积分阈值（PC 行 1：200..6000，共 30 档）。
- `gift[i]`：首轮奖励，5079 StcPrize 的 prize_id（150001..150030）。
- `gift2[i]`：普通轮奖励，5079 prize_id（150031..150060）。
- 5079 样例：`150001 → gift "200001-300"`（300 个抽卡券/时装券类道具）；`150031 → gift "200001-100"`。首轮明显高于普通轮。

**客户端判首轮/普通轮的唯一依据是积分是否超过 MaxPoint**（不是服务端字段、不是轮次表）。

### 12.3 首通 / 完成 / 完美（契约口径）

- `daily_finish_prize = "1:30,2:45,3:60"`（难度 1-3；难度 4 未列 → 视为 0/不触发）：**完成本难度本周期全部必打点**时加发的积分点数（30/45/60 个积分道具）。客户端只把它解析成 `difficulty→int` 的字典（`GetFinishByDifficulity` 0x36E6CF8，dead code），响应里没有专门字段；服务端应把它计入 pt 道具总量并靠 `daily_pt_item` 反映。
- `daily_perfect_prize = "1:300,2:400,3:500,4:500"`：**全点完成（完美）**时加发的积分点数（300/400/500）；响应字段 `daily_perfect_prize` 应回该数值（0=未达成），客户端按 §2 展示并判 `havePerfectPrize`。
- `daily_progress = "6:8317"`：客户端无消费点（字面量扫描到的方法与本功能无关）；PLAN 的“6 层 boss 清完后发 8317”属于**服务端策略**，实现时按 `daily_progress` 做额外进度奖励即可，客户端只会显示在 pts/记录里。**unconfirmed**（官方语义未能从客户端证实）。
- 首通（人形/组件掉落）：5207 `is_limit=0`、`get_type=1`；客户端无“首通”字段，是否首次获得由服务端按人形/装备/组件持有判定；首通优先未拥有、重复转资源/组件经验，属于服务端策略（PLAN §3.4），客户端通过 `mission_drop.gun/equip/component/v_component` 展示。

### 12.4 3 周重置（**与官方表不符，必须修正**）

- PC 5209 的 34 个时间窗实测长度：21/22/26/27/28/30/31/35/42 天，**绝大多数 28 天**，没有固定的 21 天；例如行 1 `2023-04-20 → 2023-05-18` = 28 天，行 5 = 42 天，行 26/30 = 21 天。
- 官方 `Index/index` 样本 `daily_status.rotate_start_time = 1790215800` = **2026-09-24 10:10:00（UTC+8）**；按 28 天窗口，下一次换期为 2026-10-22，当前 2026-10-27 已过期（说明官方也不是 21 天固定）。
- 客户端**从不读 `rotate_start_time`**（字面量表中不存在该串）；换期完全由服务端决定，客户端只认 5209 的 `start_time/end_time`（`isOpenTime` 严格夹逼）。
- 正确做法：**以 5209 当前行的 `end_time` 为换期边界**（`now >= end_time` → 切下一行/新 cycle），而不是固定 21 天；若坚持 3 周策略，必须同步改 5209 的窗口，否则 `isOpenTime` 会与服务器 cycle 不一致。
- 换期要做（服务端）：新 cycle_id、按 5209 行更换 `item`（积分道具 id：10703..10736 逐期）、清空积分（pt 道具清零或换新道具）、清空 `daily_point_claimed`/`daily_first_clear`/完美标记、换 map（按难度池）、`ex_ticket` 复位为 3（`daily_ex_ticket`）、写 `rotate_start_time`。

---

## 13. 服务端实现清单（与上面的契约对应）

1. **状态**（全部走 `state.mutate`）：`daily_status_with_user_info`（16 键）、`daily_map_with_user_info`（行＝§1.1 六键）、`daily_pt_item`（单键绝对量）、`daily_perfect_prize`（int 点数）、`daily_mail_list`、`daily_map_route_with_user_info`、`daily_point_claimed`（cycle/round/threshold）、`daily_first_clear`（spot→cycle）、`daily_cycle`、`daily_exmission_log`、`daily_event_state`。
2. **入口**：`Daily/index`、`Daily/resetMap`、`test/dailyMapRouteList`、`test/mapRouteSetCheck`、`Daily/startPlan`、`Daily/finishPlan`、`Daily/getExmissionLog`、`Daily/eventOption`、`Mission/simu`；`Mission/startMission` 增加 `daily_info`；`Mission/battleFinish` 增加灰域分支。
3. **GF_DAILY 开关**：所有新入口 `if not GF_DAILY: 走旧路径/返回空壳`；空壳必须保持键存在且类型正确（数组/对象），避免客户端 `get_Count` 抛异常（已有先例：handlers.py:11322 `Mission/eventDraw` 返回 `{"draw_info": []}`）。
4. **类型硬约束**：
   - `daily_pt_item` 必须**恰好一个键**（客户端只取第一个 key 当 ptItemId）；
   - `daily_map_with_user_info`、`daily_mail_list`、`daily_info.fight_environment_skill_info`、`mission_drop.*` 的元素必须是客户端期望的数组/对象（见 §1/§3/§4）；
   - `daily_status_with_user_info.fight_environment_skill` 用 `;` 分隔、每段 5 个逗号字段；
   - `plan` 用 `score,flag|ids`；
   - 5209 重建为 9 列 `iissssssi`，时间窗覆盖当前时间。
5. **幂等键**：`(cycle,map_id,spot_id,mission_id)`（战斗）、`(cycle,plan_hash)`（计划）、`(cycle,round,threshold)`（积分档）、`(cycle,mission_id)`（simu）、`(cycle,difficulty)`（完成/完美）。
6. **降级**：5209 未重建时，`Daily/index` 仍应返回完整键壳（`daily_pt_item:{}, daily_status_with_user_info:{}` 等），保证灰域入口不崩；积分页打不开是已知客户端限制（§10.3），需先把 5209 补好。

---

## 14. 未确认 / 风险（实现前需实机或运行期 dump）

1. **`ticket_type` 1/2 的精确语义**：`GetTicketCostType`（0x36DFCF8）/`GetResCostByGroup`（0x36DFDE4）方法体在磁盘上加密，无法静态反汇编；只能确定错误分支默认 2、`daily_ticket` 与 `daily_ticket_cost` 两套配置存在。→ 服务端同时接受 1/2，按资源是否足够自行裁决。
2. **`ticket_info.item_list` / `rs` 的符号**：代码是“加上增量”；发负数才表示消耗。官方是否确实发负数无样本。→ 用负增量，实机探针抓一次 `setItem` 前后值确认。
3. **`spot_num` 的精确取值**：>0=完成已验证；累计序号 vs 本次 run 序号未定。→ 发 1..N。
4. **`mission` 段首 label**：解析器丢弃；官方值未知。→ 发 `1:day,2:night`。
5. **5209 PC 第 10 列**：Android 无字段，丢弃；第 34 行值 `"1,28"` 含义未定。
6. **3 周重置**：官方窗口不是固定 21 天（§12.4）；PLAN 的 21 天口径与表冲突，需以 5209 `end_time` 为准或同步改表。
7. **`daily_progress=6:8317` / `daily_finish_prize`**：客户端无消费路径（dead code），只能按服务端策略实现；官方是否以别的响应键告知客户端 **unconfirmed**。
8. **`Mission/eventDraw` 的最小官方 payload**：客户端解析 6 个根键（`draw_info`、`mission_group_today_reset_num`、`tomorrow_unix`、`after_days`、`item_limit_with_user`、`mission_entrance`），全部有 `Contains` 保护，缺键安全；`special_type=9` 无专门分支（§8）。精确官方字段（如 `draw_info` 是否必须给 `draw_num`、`item_limit_with_user` 的必填项）**unconfirmed**。
9. **`Daily/getExmissionLog` 响应形状**：客户端成功回调不解析任何键；官方记录结构未取到样本。
10. **端点↔请求类的静态字段绑定**：由 `RequestUrls` 字段声明顺序与 `cctor` 字面量顺序一致推出（§9），未逐字段验证静态偏移；类名/请求体/端名字面量三者互证，风险低。

---

## 15. 证据索引（本次实际执行的命令/读数）

- `python tools/dis_one.py <npz下标>`（DailyMapHexData..ctor 60696、GetMission 60695、AnalysicsDailyMap 60619、RefreshStatus 60627、RefreshAllData 60618、AnalysicsDailyInfoStartMission 60620、SetDailyExploreRes 60621、RefreshFightEnvSkillDuration 60630、RefreshFightSkill 60629、RefreshMapStatus 60624、OnBattleFinish 60577、GetPerfectPrizeByDifficulity 60608、GetFinishByDifficulity 60609、get_havePerfectPrize 60574、DailyMapCreater::GetPrize 61197、DailyPointPrizeInfo 各 getter、Cmd.StcDaily_pass::_Pack 124472、Res_stcDaily_passList::_Pack/_UnPack 123216/123217、各 Request 类）。
- `python tools/keyscan.py <npz下标> [--all]`（同上方法 + `DailyGameAutoPlanSettlement::CheckDrop` 61012、`GameData::AnalysisMissionResultReward` 64734、`RequestDrawEvent::Success` 95059、`Package::InitData/AddPackageJson` 66550/66551、`Data::ReadInfo` 63305）。
- `python tools/clsfields.py --exact <类> [--methods]`（`DailyMapHexData`、`DailyExploreData`、`DailyPointPrizeInfo`、`Cmd.StcDaily_*`、`RequestDaily*`、`RequestGetDailyEventOption`、`RequestDrawEvent`、`DailyGameAutoPlanController`）。
- 内联字面量槽→方法扫描：按 metadataUsagePairs 把字面量解析成文件 VA，再在整份 .so 上精确匹配 `adrp page + ldr [x,#disp]`；用于证明 `spot_num/spot_type/mission/event/event_options` 只有 `DailyMapHexData..ctor` 消费、`daily_status_with_user_info` 的消费点、`plan/ex_ticket/...` 的消费点。
- 表：`port/out/stc/tables2/{5000..}.json`（5195/5200/5201/5203/5206/5207/5208/5210/5211/5212/5230/5231/5079/5016/5209）。
- 实读 PC：`D:/steam/.../Pc/stc/5209.stc`（自写解析脚本，34 行全打印；窗口天数逐行计算）。
- 官方样本：`server/samples/samples.json` → `/index.php/1000/Index/index` 的 `daily_status_with_user_info`（16 键）与 `game_config_info`。
- 配置：`server/data/stc/game_config_info.json`（daily_* 行号 459–567）。
- 日志：`server/logs/requests.log:34852`（等 9 处）`daily_pass 表没有开放时间的配置`；`Mission/eventDraw req={"mission_group_id":[]}`。
- L1：`server/content/player/l1.json` 已有 `daily_status_with_user_info`（16 键）。
- `python tools/keyscan.py 95059`（复核轮完整输出，无 head 截断）：`RequestDrawEvent::SuccessJsonHandleData` 的根键共 6 组——`draw_info`、`mission_group_today_reset_num`、`tomorrow_unix`、`after_days`、`item_limit_with_user`（元素 `item_id/daily_get/quota/event_get/daily_clear_time`）、`mission_entrance`（元素 `mission_entrance_package_id/content/next_k`）；本会话已据此修正 §8。
- `python -` 读 `tables2/5208.json`：`sub_type==1` 的 `model_code` Counter = `{Fighthouse_02:78, Fighthouse_01:72}`；`sub_type==2` = `{Bosstower_01:150}`；本会话已据此修正 §11.7。
- 复核第 3 轮（本轮）的两条争议均属 `FUSION_BATTERY_CONTRACT`（融合演习），不涉及灰域：① `python tools/keyscan.py 144219`（`GF_META=final` 同）确实解析出 `get_reward_type/get_reward_id/get_reward_num` 三个键；② `surpluseBattleNum` 不是该方法的响应键，扣减量来自 `[GameData+0xB8+0xAA8]+0x64`（`dis_one.py 144219`：0x2169804 ldr x25,[x8,#0xaa8]；0x2169814 ldr w25,[x25,#0x64]；0x2169824 sub w1,w24,w25；0x2169830 set_sangvisBpTotal）。本文件不收录这两条，留给该文档 owner。
- 未运行的检查：**实机 adb 探针（ticket_type/符号/5209 重建后页面）本次未执行**；无运行期内存 dump（`GetTicketCostType`/`GetResCostByGroup` 仍为加密态）。
