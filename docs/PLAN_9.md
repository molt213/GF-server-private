# 第 9 轮总计划：融合演习 / 电池 / 活动关卡 / 图鉴 / 皮肤 / 灰域探查

> 本文件是本轮工作流的唯一计划源。工作流中的子代理先读本文件，再开始取证/实施/验收。
> 完成定义：每一项都在 MuMu 上实机验收通过并留下证据；没通过就继续修，不进入总结。

## 0. 硬约束

- 不改宿主系统时间；时间测试只用 `GF_CLIENT_NOW` 或模拟器时间。
- 服务端若发外网请求：仅允许 http/https；发前校验 host，拒绝 localhost、环回、私有和保留地址。
- 脚本小步跑，禁止一次性 10G+ 内存；源码只用 Write/Edit，Bash 只做只读取证与运行。
- 灰域以“一版尽量完善”为目标：先反汇编/实机探针把契约钉死，再写代码，不猜 JSON 键。
- 实机验收同一时刻只允许一个代理使用 adb。

---

## 1. 已确认的根因

### 1.1 融合演习（图一错、图二对）

- 客户端 `MissionSelectionSangvisSimDungeonsController::GetItemIcon`（0x250DBD4）：`reward_type=1` 查 5000 道具表，`reward_type=2` 查 5087 礼物表。
- 当前 `SANGVIS_DUPLICATE_ROWS` 把三个奖励全写成 `2:`（`2:44`、`2:200001`、`2:9`）。5087 没有 44 → 图标/名称/持有量全空 → 实机“道具1 / 当前持有 --”；`2:9` 实际是 G11 万圣节礼包（与图一第三卡一致）。
- 顶栏势能来自 `UserInfo.get_sangvisBpFree/Charge`（0x3780334/0x37804B0），当前 L1 没有对应状态；`duplicateIndex` 也缺 `recover_bp_and_item603`，客户端不会刷新势能。
- `duplicateBattlefinish` 还缺 `get_reward_type/get_reward_id/get_reward_num/surpluseBattleNum`。
- 正确奖励名（PC 截图）：突击成长存储碟×10、开发培养皿×6、初级训练密钥（二选一，各 70）。道具 id 用 PC 语言表 `resourceavglanguage.ab` + 5000.stc 反查。

### 1.2 侧边栏电池

- `build_coin_flag` 不是布尔：客户端 `RequestSelfDormInfo`/`RequestHomeData` 按 int 写入 `Data+0xB8`，`HomeTeamListController` 用 `Data.GetCurrentPeriodBatteryRemain` 显示数字。
- 当前 `Friend/dormInfo`、`Index/home` 都回 1/0 → 只显示 1 或不显示。应回 `_bc_collectible(d, room)` 的真实剩余量。

### 1.3 活动关卡（溯源回归及之后）

- 日战地图请求 `Maps/OPS20_N`（crashlog 13409），但 Android 地图包只有 `_Y`；35 个新图包还只有 Texture2D、没有 Sprite。
- `building_info`/`spot_trans_buiding` 服务端恒空；客户端 `DeploymentBuildingController.CheckAnim` 空引用 → `CreateSpots/CreateMap` 中断 → 黑屏 + 只剩“终止作战”（crashlog 13422-13450）。
- `special_type=9` 剧情点被当夜战空模板下发，客户端 `MissionPanelTitle` 实例化失败 → 转圈/回主界面。
- 剧情立绘黑白：`avgpicprefabsgunfi/gungo`（Fixguide/Golyat）prefab 的 Sprite PPtr 解析为 null；PC 原包同样小，说明是跨包依赖没被加载，不是单纯缺图。
- 左下角白框：`resourceiconops.ab` 缺少 `Pics/Title/missionselect_*` 别名（只补过 202602），以及 202410/202412/202507 的 OPS 左背景 sprite 包未预加载。

### 1.4 图鉴 / 皮肤

- 图鉴由客户端用 `user_info.gun_collect` + 5005 + 本地资源渲染；服务端发放人形时从未维护 `gun_collect`。
- PC 继承版新人形的 5005 行 `introduce/dialogue/gun_detail_bg` 为空、台词键缺、立绘/背景/语音资源缺；需按人形逐个定位是表、语言包还是资源包问题。
- 皮肤渠道由 5048 `skin_source` 与已加载的 GashaPrize 列表共同决定（1=商城、2=采购、3=黑卡，待反汇编最终确认）。当前 `_blackcard_skins()` 只取 `id<1000` 且截断 60 个，大量 `skin_source=3` 皮肤不在 `Dorm/gasha.reward_list` → 客户端回落“请关注游戏内活动”。

### 1.5 灰域探查

- 内部系统 = `StcDaily_*` 表族；`handlers.py` 目前零个 `Daily/*` handler。
- 已定位：5195 地图底图、5200 灯光、5201 模型、5203 任务组、5206 记录、5207 掉落、5208 布局实例、5210/5211 事件与选项、5212 四难度、5230 默认路线、5231 装甲突击；5209 `StcDaily_pass` 当前是空表。
- PC 客户端 `StreamingAssets/Res/Pc/stc/5209.stc` 有 34 行真数据（10 列）：`pt=200..6000`（30 档）、`gift=150001..150030`（首轮）、`gift2=150031..150060`（普通轮）、3 周时间窗、`gift_background=pointsbg1`。这正好补齐“积分奖励 + 3 周重置”。
- 客户端端点已确认：`Daily/index`、`Daily/resetMap`、`test/dailyMapRouteList`、`test/mapRouteSetCheck`、`Daily/startPlan`、`Daily/finishPlan`、`Daily/getExmissionLog`、`Mission/simu`、`Daily/eventOption`。
- `Daily/index` 响应键（反汇编 `DailyExploreData::RefreshAllData` 0x36E92E4）：`daily_pt_item`、`daily_perfect_prize`、`daily_mail_list`、`daily_status_with_user_info`、`daily_map_with_user_info`。
- `Mission/startMission` 的 `daily_info` 现在恒 `{}`；客户端 `AnalysicsDailyInfoStartMission` 需要 `ticket_info.item_list`、`ticket_info.rs`、`fight_environment_skill_info`。

---

## 2. Phase 0：契约与资产取证（写代码前必须闭环）

### 2.1 灰域契约（产出 `docs/DAILY_CONTRACT.md`）

用 `symmap.tsv` 的 VA + 现有 `dis_one.py`/`memread_va.py`（磁盘密文方法从 `/proc/pid/mem` dump）确认：

1. `DailyMapHexData..ctor`（0x2EB3A64）与 `AnalysicsDailyMap`（0x36E97D0）：`daily_map_with_user_info` 每行的完整键、`spot_num` 是序号还是 5208.id、`mission` 的 `day:night` 分隔格式。
2. `DailyExploreData::RefreshStatus`（0x36E9C70）：`daily_perfect_prize` 到底是“已领标记”还是“完美点数”。
3. `RequestStartMission` 中 `daily_param`/`ticket_type` 的 JSON 形状（字段表可能被反作弊加密，用运行时抓包+二分探针）。
4. `RequestDailyStartPlan`/`RequestDailyFinishPlan`：`plan="score,flag|ids"` 的服务端职责；`finishPlan.mission_drop` 的确切元素（`gun/equip/component/v_component` 之外还有哪些键）。
5. `Daily/eventOption` 返回的局部状态键；`fight_environment_skill` 串格式 `idx,skillId,round,battle,delay`。
6. `Mission/simu` 扫荡奖励对象形状与 `ex_ticket` 扣减时机。
7. `Mission/battleFinish` 灰域分支：点数入账、`daily_status` 回传、掉落聚合、重放幂等。
8. `Mission/eventDraw` 对 `special_type=9` 剧情点的正确响应。
9. `MissionAction::ReadBuildingAction`（0x2965DDC）/`BuildingAction..ctor`：`building_info`、`spot_trans_buiding` 的键与合法 building id 来源（5015 StcBuilding + 5002.building_id）。
10. `skin_source` 1/2/3 的最终映射（`GunStateSkinPageController::RefreshRightBtn` 0x2FE4A94）。
11. `UserInfo.get_sangvisBpFree/Charge/Total` 的底层字段与恢复公式；`RecoverBPFromRequestJson` 的 `recover_bp_and_item603` 用法。
12. 5209 PC 10 列 → Android 9 列（`iissssssi`）的列映射；用客户端 `stcDaily_passList` 解析日志验证。

### 2.2 资产对照（产出 `docs/ASSET_DIFF.md`）

- 用 UnityPy 逐包（一次一个，禁止全量载入）对比 PC `StreamingAssets/Res/Pc` 与 `android3060`：
  - 140 个地图包：Sprite/Texture2D 名单、`_N`/`_Y`、PPtr、shader platform。
  - `avgpicprefabsgunfi/gungo`：prefab 的 Sprite PPtr 指向哪个 CAB/PathID，目标包是否在清单里、有没有 `hasCodes`。
  - `resourceiconops`/`resourcetitle`/`resourceactivitymap`：`Pics/Title/*`、`Pics/Icons/OPS/*`、OPS 左背景依赖的 sprite 包。
  - 新人形的大立绘/HE/GunCamps/语音包在 PC 是否存在、Android 缺哪个。
- 用 PC 语言包提取 `item_name/item-*` 中文映射，反查“突击成长存储碟/开发培养皿/初级训练密钥”等 id；同时输出新人形台词键。
- 拿 PC `5209.stc` 解析 34 行，生成 Android 9 列样表，先在测试 zip 里验证客户端 `stcDaily_passList` 行数=34、无解析异常。

### 2.3 评审门禁

`DAILY_CONTRACT.md` + `ASSET_DIFF.md` 完成后，派独立只读 reviewer 对照反汇编/日志逐条复核；未通过的条目不进入实现。

---

## 3. 灰域探查实现（主工作流）

### 3.1 数据层

- 新增 `tools/gen_daily_tables.py`：从 `port/out/stc/tables2` 生成服务端 `server/data/stc/`：
  `daily_map.json`(5195)、`daily_map_light.json`(5200)、`daily_map_model.json`(5201)、`daily_mission_group.json`(5203)、`daily_note.json`(5206)、`daily_gunequip_obtain.json`(5207)、`daily_map_spot.json`(5208)、`daily_event.json`(5210)、`daily_event_option.json`(5211)、`daily_mission_difficulty_group.json`(5212)、`daily_map_route.json`(5230)、`daily_exmission_group.json`(5231)、`daily_pass.json`(5209)。
- 新增 `tools/build_stc_5209.py`：把 PC 5209 转成 Android 9 列，追加 2025-2027 的 3 周窗口（沿用最后一行的 pt/gift/gift2/item），替换 `stc_package.zip` 内 `5209.stc`；同步把登录 `data_version` 换新，确保客户端重新拉包。旧的 5209 空表留备份。
- L1 新增状态（全部走 `state.mutate`，写入 `l1.changes.log`）：
  - `daily_status_with_user_info`（沿用官方 16 键，扩展 `state_type/cycle/completed_spots/plan_progress/point_item_id`）
  - `daily_map_with_user_info`（当前布局的 spot 数组）
  - `daily_map_route_with_user_info`（map_id→is_check/route/route2）
  - `daily_point_claimed`（按 cycle/round/threshold 记已领）
  - `daily_first_clear`（spot→cycle，重置后可再领首通）
  - `daily_cycle`（cycle_id/rotate_start_time/difficulty/map_id）
  - `daily_exmission_log`（560xxx 通关记录）
  - `daily_event_state`（当前 spot/option/fight_environment_skill）

### 3.2 接口层（新增 handler）

| 路由 | 请求 | 响应/行为 |
|---|---|---|
| `Daily/index` | `{}` | `daily_status_with_user_info`、`daily_map_with_user_info`、`daily_pt_item`、`daily_perfect_prize`、`daily_mail_list`；无状态时自动建档 |
| `Daily/resetMap` | `{difficulty:int}` | 重建本难度 run：选 map_id、生成 spots、复位 spot/prev/plan/统计、写 rotate_start_time；返回与 index 同构 |
| `test/dailyMapRouteList` | `{}` | `{map_route_list:{map_id:{map_id,is_check,route,route2}}}`；route 默认取 5230，route2 生成第二条合法路线 |
| `test/mapRouteSetCheck` | `{map_id:int,is_check:int}` | 保存检查状态，明文 ack |
| `Daily/startPlan` | `{plan:"score,flag|ids"}` | 校验路线（邻接/未完成/范围内/资源），保存 plan；返回 ack+状态 |
| `Daily/finishPlan` | `{}` | 返回 `{mission_drop:{...}}`；汇总本 plan 的点数/掉落/统计，幂等 |
| `Daily/getExmissionLog` | `{mission_id:int}` | 返回该 560xxx 的通关记录（形状按 Phase 0 契约） |
| `Mission/simu` | `{mission_id:int}` | 校验已通关且 `ex_ticket>0`，扣 1，返回战斗结算同形奖励 |
| `Daily/eventOption` | `{spot_id:int,option_id:int}` | 写 `fight_environment_skill`/`skill_incr_id`，返回局部状态（含 `daily_pt_item`/status/mail/perfect） |

### 3.3 地图与任务生成

- `map_id`：按难度分池（1-100 用 map_label=1，101-150 用 label=2；难度 4 优先 label=2），用 cycle+难度做种子确定性选择，保证重登不换图。
- 每个 5208 spot：
  - `spot_type=5` 障碍 → 无任务；
  - `spot_type=1/2/3/6` → 从 5203 取匹配 `(type, difficulty, difficulty_group, state_type)` 的行，按种子从 `mission_group` 选 day/night 两个 mission id；boss 用 `difficulty_group=6`；
  - `spot_type=4` → 从 5210 选事件，`event_options` 取 5211；
  - `sub_type=1` 起点、`sub_type=2` boss 写入 status；
  - 输出行至少含 `spot_id/spot_num/spot_type/mission/event/event_options/difficulty_group`，其余按契约补。
- 每个任务的点数：优先 `5016.mission_item`（`10736:N`），回退 `5203.daily_pt`。
- 昼夜：`state_type` 1 昼/2 夜；`daily_state_change_round=3` 回合切换；服务端保存当前 state，startMission 校验并下发对应 mission。

### 3.4 战斗、点数、掉落、重置

- `Mission/startMission` 扩展：
  - 解析 `daily_param`/`ticket_type`，校验 mission 属于当前 map/spot/difficulty/state；
  - 扣探查许可证（道具 10702）或四资源（`daily_ticket_cost`），记录到 status；
  - `daily_info.ticket_info.item_list` 回本次扣除/剩余，`rs` 回四资源；`fight_environment_skill_info` 按 5211/5162 回当前事件技能。
- `Mission/battleFinish` 灰域分支：
  - 胜：下发 mission_item 点数、更新 `spot_id/prev_spot_id/total_complete_num/total_boss_num/total_ex_num`、标记 spot 完成；
  - 掉落：5207 type1 人形（难度 1-4）、type3 装甲组件（仅难度 4）；首通优先未拥有，重复转资源/组件经验；
  - 失败/中止：不扣点数、不推进，保持可重试；
  - 幂等：`(cycle,map_id,spot_id,mission_id)` 记录，重放不重复发奖。
- 积分奖励（5209）：
  - 维护 `daily_pt_item` 当前点数；跨过 `pt` 阈值时，首轮（未超过 MaxPoint）发 `gift`，之后发 `gift2`；
  - 奖励是 prize id，走现有 prize 发奖逻辑；记录 `daily_point_claimed`；响应/下一次 index 刷新点数。
- 完成/完美/进度：`daily_finish_prize` 按难度在完成全部必打点时发；`daily_perfect_prize` 在全点完成时发；`daily_progress=6:8317` 在 6 层 boss 清完后发；均按 cycle 幂等。
- 3 周重置：每次 Daily 入口先检查 `now >= rotate_start_time + 21d`（北京时间）：
  - 新 cycle、换 map、清 spot/plan/首通标记/完美状态、重置点数到 0（若按 5209 窗口换期）、复位 `ex_ticket=3`；
  - 保留人形/组件/许可证等资产；写 `rotate_start_time`；换点物品 id（按 5209 行）；
  - 周窗口与 5209 行保持一致，避免客户端 `isOpenTime` 判死。

### 3.5 计划模式与代理行动（重点）

- 请求 `plan="score,onlyuseticket|id1,id2,..."`；服务端解析并校验：
  1. 每个 id 在当前 map 的 spot 列表内、非障碍、未完成（或允许已完成但不得重复结算）；
  2. 相邻关系必须来自 5195 `neighbor`；首点必须是当前 `spot_id` 或与当前点相邻；
  3. 距离 ≤ `daily_spot_range=10`，总点数/资源/许可证足够；
  4. `onlyuseticket` 决定扣许可证还是四资源，二者不能混扣。
- 保存 `plan` 到 status；返回 ack + 当前状态；客户端自动战斗期间，每个 `Mission/startMission`/`battleFinish` 正常推进 status 并累计 `mission_drop`。
- `Daily/finishPlan`：
  - 若客户端已逐场结算 → 汇总本 plan 的掉落/点数，返回 `mission_drop`；
  - 若客户端只发 finish（跳过逐场）→ 服务端按路线逐点模拟：用 L1 队伍有效战力 vs 5016 推荐等级/`daily_demand` 判定胜负，胜则发点数/掉落，遇败停止；结果与逐场口径一致；
  - 幂等：同一 plan 只结算一次，重发返回同一 `mission_drop`。
- 客户端行动逻辑（写入契约与 Lua 兜底）：
  - 只选邻接、未完成、在范围内的点；优先 boss/高积分点；资源不足/许可证不足停止；
  - 代理期间不弹确认框、不中断；结算失败时回退普通模式并保留进度。

### 3.6 装甲突击 / 扫荡

- 5231 的 560xxx：`Mission/startMission` 带 `vehicle_spots`，复用现有载具战斗链路；`limit_vehicle=1`、`turn_limit=4`。
- `Daily/getExmissionLog` 返回通关记录；`Mission/simu` 扣 `ex_ticket`（上限 3/周期），返回结算奖励；`Daily/finishPlan` 不掉落普通点数。
- 5212 难度 4 的 `recommended_vehicles=1,2`、`recommended_vehicles_effect=30000` 作为进入提示/校验。

### 3.7 灰域验收

- 四难度入口/地图/敌人等级/推荐战力显示正确；
- 事件 buff 选中后 `fight_environment_skill` 生效；
- 点数增长、首轮/普通奖励、进度条换轮、3 周重置（用 `GF_CLIENT_NOW` 模拟）正确；
- 许可证/四资源扣除正确，重登/重放不重复扣；
- 人形/组件掉落入账正确；
- 计划模式：选点顺序、自动战斗、结算 `mission_drop`、资源不足提示全部跑通；
- 装甲突击/扫荡/记录通；
- logcat 零异常，`requests.log` 同一端点无异常重试。

---

## 4. 活动关卡 / 资源修复

1. **地图**：逐包对比 PC/Android，重建 35 个缺 Sprite 的地图包，补 `_N` 日战纹理/Sprite；保留 DXT5/BC7，shader 统一 platform 5；更新清单（resName/pathKey/hasCodes/fileHash 大写/size），跑 `verify_manifest_full.py` + `manifest_diff.py`。
2. **建筑**：按 Phase 0 反汇编结果，从 5015 StcBuilding + 5002 `building_id` 生成 `building_info`/`spot_trans_buiding`；先用 OPS20 验证，再回归 13-1 等老图。
3. **剧情点**：`special_type=9` 单独分支，补 `Mission/eventDraw` 的 group 数据/标题资源；不再复用夜战空模板。
4. **立绘黑白**：审计 `avgpicprefabsgunfi/gungo` 的 Sprite PPtr，补目标包 `hasCodes`/清单条目或把纹理并进包；验证 `-48-Fixguide`、`8_1/8_2 Golyat`。
5. **白框/图标**：给 `resourceiconops.ab` 补齐所有 `missionselect_*` 的 `Pics/Title/*` 别名；补 `active_*logo`；把 202410/202412/202507 的 OPS 左背景 sprite 包加入预加载/清单；`assetactivity` 若 PC 可取则补，取不到则 Lua 安全跳过 `CreateMissionBar`。
6. **验收**：5233 第 23 行（溯源回归）起的每个活动，逐个进入战斗/剧情点；无转圈、无黑屏、无多余终止作战、立绘/图标正确。

---

## 5. 图鉴与皮肤

### 5.1 图鉴

- 先定位：按 `launch_time`/id≥400 列出 PC 继承版新人形，逐个人形检查 5005 行、L1 行、客户端请求日志。
- `gun_collect`：发放/邮件/抽卡/工厂/救援等所有入口统一维护；加一次性迁移，把现有 `gun_with_user_info` 的 gun_id 补进收集串。
- 表/语言：若 5005 `dialogue` 为空但 PC 有对应键，修语言包/表；若 PC 同为空，改接正确的台词/语音表。
- 资源：大立绘/`_big_HE`/GunCamps 背景/语音包，从 PC 重打包补清单（hasCodes），逐个实机对照“立绘/背景/编号/台词”。
- 编号：按 `GunInfo.get_uiId` 的 `is_additional/offset_gun_id/mindupdate` 规则核对 5005 与 L1，修正错误行。

### 5.2 皮肤

- `_blackcard_skins()` 改为按 5048 `skin_source==3` 选取，去掉 `id<1000` 和 60 条截断；排除已拥有/隐藏。
- 黑卡行必须混在 `Dorm/gasha.reward_list`（pool 含 `gasha_commonPool=1`，item_type=2，is_blackcard_exchange=1，cost 按官方/本地移植定值）。
- 商城渠道：确认 `skin_source==1` 的皮肤都有 `mall_info` 礼包行；购买后按 5087 gift.skin 解锁（若客户端不是本地开礼包）。
- 补 `user_info.blackCardPieces/blackCardExchange` 镜像（若客户端登录后依赖）。
- 验收：MP5“小小的一步”等 PC 有黑卡渠道的皮肤显示黑卡兑换并可兑换；商城皮肤可购买解锁。

---

## 6. 融合演习与电池（先行快修）

### 6.1 融合演习

- 修 `award_item` 类型：道具用 `1:<id>:<num>`，礼物才用 `2:<id>:<num>`；三卡改为 1 个固定奖励 + 1 个固定奖励 + 2 选 1。
- 用 PC 语言表反查 id；按图二口径：突击成长存储碟×10、开发培养皿×6、初级训练密钥（两种各 70），数量以 PC/配置复核为准。
- 补势能：按 `sangvisBpFree/Charge/Total` getter 的实际字段实现，初始化并持久化；出击/结算扣减，恢复走 `recover_bp_and_item603`（item 603）。
- `duplicateBattlefinish` 增 `get_reward_type/id/num`、`surpluseBattleNum`、`recover_bp_and_item603`；`duplicateAward` 按日/挑战幂等。
- 验收：三卡图标/名称/当前持有正确，顶栏势能正确，出击/选奖/结算全通。

### 6.2 电池

- `Friend/dormInfo.build_coin_flag`、`Index/home.build_coin_flag` 改为 `_bc_collectible` 整数；`current_build_coin/remain_coin` 同口径。
- 验收：可领取时段侧边栏显示真实剩余量（不是 1/空），红点仍正常，收取后归零。

---

## 7. 顺序、评审与验收

1. **Phase 0**：契约/资产取证 → 独立 reviewer 复核（不合格不写代码）。
2. **快修**：融合演习、电池 → 实机验收。
3. **灰域**：数据层 → 接口 → 地图/任务 → 战斗/点数/掉落/重置 → 计划模式 → 装甲突击；每个子阶段实机验一次。
4. **资产线**：地图/建筑/剧情点/立绘/白框；与灰域并行，但设备验收串行。
5. **图鉴/皮肤**：数据 → 资源 → 实机逐人形/逐皮肤。
6. **全量回归**：`verify_plan2.py`、`verify_manifest_full.py`、`manifest_diff.py`、py_compile、服务端重启、老功能冒烟。
7. **报告**：`docs/WORKFLOW_FIX_REPORT_9.md` + `docs/DAILY_CONTRACT.md` + `docs/ASSET_DIFF.md`；每项写证据与验收结果；截图按惯例验收后清理，保留日志。
- 评审三遍：自审（对照契约逐键）→ 独立 reviewer（幂等/边界/异常）→ 实机验收；未通过继续修，不进入总结。
- 所有灰域入口加 `GF_DAILY=1` 开关与降级路径，出问题可一键关闭，不影响既有系统。

---

## 8. 主要风险与对策

- `daily_param`/`plan`/`mission_drop` 等被反作弊加密：Phase 0 用运行时 dump + 实机探针，不猜键；先实现最小闭环，再逐键补齐。
- 地图 `_N`/Sprite 源不在 PC 包：先查 `spritesnospritepacker*`/`resource*` 依赖包；确实没有则从 `_Y` 复制生成或把该关卡标夜战，优先保证不黑屏。
- 建筑数据 id 不合法会 NRE：只用客户端 `stcBuildingList`/5015 存在的 id，先在 OPS20 单图验证，再全量。
- 5209 换包导致客户端重下：同步 `data_version` 与清单，先备份旧 zip，失败可回滚。
- 灰域点数/掉落涉及 L1 大改：所有写入走 `state.mutate`，先备份 L1；用测试账号跑，确认无重复发奖再上主账号。
