# 45+10 修复轮报告

- 生成日期：2026-10-19
- 代码基线：`gfserver/server/handlers.py` 本轮最早可见快照 193 条 `@handler` 路由 → 当前 232 条（新增 39 条路由；另有大量既有路由的函数体被重写/扩展）。
- 结论摘要：`handlers.py` 可编译；本轮静态端点/数据检查通过；战斗、工厂、营地、收归、妖精技能/地图五个实施阶段的代码路径已落地。**但本轮未启动 gfserver、未做 MuMu 实机验收**，多项协议形状与数值仍是推断值，不能表述为“45+10 全部通过”。

## 0. 口径与证据说明

1. 仓库内没有找到 45+10 计划的原文文件；本报告按本轮工作流脚本 `.zcode/workflow-runs/dwfrun-152bd97c-d507-4a9b-a6c5-8f53748b4a82.mjs` 中实际使用的计划口径汇总，即：
   - 战斗/自律：`Mission/combinationInfo` 胜负条件、`_mission_result`、`battleFinish` 胜负/评级/四种经验、失败撤退、自律 `end_time` + 5039 收益；
   - 工厂 G1–G10：装备校准/强化、妖精强化/校准/技能、组件强化、融合势力开发/强化、快速制造、公式池；
   - 营地/采购/模拟：探索中途奖励、5054 倍率、5056 资源、电池、采购兑换券、3/4★池、模拟作战 5235/535/603/每日 12；
   - 收归/基建：Boss 行、捕获概率/补偿/移除/重置、`gashaRefresh`、`retireSangvis`、内核商店、芯片、建筑升级；
   - 妖精技能/地图：`fairySkillPerform` 全类型、夜战显示、计划模式、续战、友军、机场、剧情审计。
2. “已完成”指代码路径、数据源和静态检查已落地；凡协议/数值未实机对账的，在 §2 单独列出，不并入“已验证”。
3. 本轮没有改动 APK/PC 资源：`find apk_cn client -newermt '2026-10-19 00:00'` 为 0 个文件；`server/data/cdn` 唯一命中是 `.mimosa/hook-state` 元数据，不是资源文件。
4. 本轮只改了 `server/handlers.py` 一个业务源码文件；`server/gfserver.py`、`server/state.py` 未改。数据、工具、文档与 L1 测试副作用见 §3。

## 1. 本轮实际完成的修复（按模块）

### 1.1 数据底座

**完成内容**

- 补齐 13 张任务/单位/掉落/模拟相关 STC 表到 `server/data/stc/`：5016、5038、5039、5061、5073、5097、5104、5106、5158、5216、5217、5218、5235。
- 生成 `server/data/stc/_table_meta.json`；当前共 18 个表项（13 张 + 后续生成的 5030/5031/5035/5046/5115），每项 `columns` 长度与该表实际列数一致。
- 后续由 `tools/gen_mission_battle_tables.py` 从 `server/data/cdn/stc_package.zip` 生成：
  - 5030 `StcSpot_buff_config` 8 行；
  - 5031 `StcSpecial_spot_config` 2846 行；
  - 5035 `StcEnemy_team` 16944 行；
  - 5046 `StcMission_skill` 6137 行；
  - 5115 `StcFairy` 54 行；
  - `server/data/map_spots_extra.json`（5002 的 `special_eft/spot_effect/active_cycle/forbid_specialspot/map_code/code` 额外列）；
  - `server/data/mission_special.json`（5016 `special_type` 的派生备份；运行时已优先读 5016 真值，见 `server/handlers.py:12302`）。

**数据事实（我复核时实际读取）**

| 表 | 行数 | 列数 | 字节 |
|---|---:|---:|---:|
| 5016 | 3986 | 95 | 2,424,257 |
| 5038 | 496 | 54 | 191,837 |
| 5039 | 3107 | 24 | 997,063 |
| 5061 | 2321 | 42 | 537,624 |
| 5073 | 1176 | 6 | 83,830 |
| 5097 | 3 | 22 | 827 |
| 5104 | 4769 | 7 | 348,306 |
| 5106 | 242 | 6 | 12,445 |
| 5158 | 49 | 6 | 4,773 |
| 5216 | 17 | 25 | 4,113 |
| 5217 | 5 | 20 | 495 |
| 5218 | 149 | 53 | 57,032 |
| 5235 | 15 | 3 | 386 |
| 5030 | 8 | 8 | 457 |
| 5031 | 2846 | 36 | 601,079 |
| 5035 | 16944 | 25 | 2,590,320 |
| 5046 | 6137 | 42 | 1,574,467 |
| 5115 | 54 | 44 | 16,036 |

**数据来源风险（重要）**

- 本轮开始时命名的源目录 `gfport/port/out/stc/tables2` 在任务中途消失；数据底座代理确认它在前几次读取时存在，生成时整个 `D:\claude\gf\gfport` 已不存在，未删除/未写入该目录。
- 13 张 JSON 因此从 `server/data/cdn/stc_package.zip` 中相同的 `.stc` 负载重新派生；代理给出的 fidelity 证据是：重新生成文件的字节大小与原 `tables2` 记录逐一相等（5016=2,424,257、5038=191,837、5039=997,063、5061=537,624、5073=83,830、5097=827、5104=348,306、5106=12,445、5158=4,773、5216=4,113、5217=495、5218=57,032、5235=386），且 5097/5104 首行与原读值一致。
- `_columns.json` 也随目录消失；12 张表的列名从客户端解密元数据重建，5016 重建前缀与原先看到的 `_columns.json` 前缀一致。5104 没有 `_columns.json` 条目，按唯一 7 字段 `iiiiiss` 签名的 `Cmd.StcSangvis_exchange_mall` 解析为 `[id, cost_item, cost_num, prize_id, quota, start_time, end_time]`，**这是唯一不由 `_columns.json` 直接来源的 meta**，需后续用客户端表再确认。
- 另有 4 张代码引用但不在盘的表：5001（技能训练）、5049（宠物类别）、5096（解析度）、5105（铁血经验曲线）。代码均有内联回退（见 `server/handlers.py:17500`、`:3690`、`:6985`、`:18245`），但回退只覆盖当前可达口径，不等价于完整表。

**验证结果**：13 张初始表全部为合法 JSON、非空 `rows`、`nrows == len(rows)`；`_table_meta.json` 18 个键，`columns` 长度与各表 `ncols` 全部一致（详见 §4）。

### 1.2 战斗与自律

**完成内容**

- `Mission/combinationInfo` 改为从 5016 读取 `win_step`、`win_type`、`lose_type`、`medal_type_silver`、`win_spot_id`，并据此设置 `useWinStep/useWinType/useWinSpot`；1-1 的 `win_spot_id=7`、14-1 的 `win_type=13501` 走同一路径。见 `server/handlers.py:13987-14066`。
- 新增整关胜负判定：
  - `_mission_win_check`（`:13243`）：`win_spot_id` 被占、5073 的 1402/1404/1303 条件、`turn_limit` 兜底；
  - `_mission_lose_check`（`:13306`）：HQ 被占、无我方梯队行、5073 的 1407/2302、超过 `turn_limit`；
  - `_mission_result`（`:13357`）只对当前进行中的同一张图生效，结算一次后 `started` 清掉，避免重复结算。
- `_attach_mission_result`（`:13744`）把 `mission_win_result` / `mission_lose_result` 挂到 `startTurn`、`startEnemyTurn`、`endEnemyTurn`、`teamMove`、`battleFinish`、`accountMission` 等响应。
- `Mission/battleFinish`（`:14340`）：
  - `if_enemy_die=true` 清该点位敌方字段并记录击杀敌队；
  - `if_enemy_die=false` 移除该点位我方梯队行并给 `new_spot_change`；
  - 保留每战 `guns[]` 的 `-2 弹药 / -1 口粮`；
  - 模拟关卡 1101–1503 在 `enemy_died=true` 的首次 `battleFinish` 按 5235 发一次奖，`simulation_rewarded` 防重复。
- 四种经验与评级：
  - 指挥官经验、枪经验、妖精经验、全局经验（item 507，受 20210/20310 设施上限约束）在 `_mission_exp`/`_add_free_exp`/`_mission_payload` 中实现（`:13433-13594`）；
  - `rank`、`medal4`、`add_user_exp`、`add_gun_exp`、`add_fairy_exp`、`free_exp` 均按 `AnalysisMissionResult` 的 win/lose 类型差异下发（win 的 `user_exp` 是 string，lose 是 int）。
- 自律：
  - `Automission/startAutoMission`（`:9334`）写官方样本同形行，`end_time = now + 5039.duration × number`，`is_quick` 时 `end_time=now` 并按 `quick_auto_mission_num` 扣 item 525；
  - `_automission_settle`（`:7847`）返回 8 个结算键：`success_number/add_user_exp/add_gun/free_exp/add_equip/add_prize/add_gun_exp/add_fairy_exp`，按 5039 发四资源、经验、人形、装备、组件、全局经验；
  - `Automission/finishAutomission` / `quickAutoMission` 共用结算；`Mission/autoMissionPresets` 已注册（`:9466`）。
- 模拟作战：
  - 注册 `Mission/simulation`（`:13940`）；
  - 5235 奖励行、票 535/603（不足回退 510/10603）、每日北京 00:00 补到 12、难度消耗 1/2/3/3/3 已在 `_simulation_*` 中实现（`:13816-13927`）；
  - `battleFinish` 识别 1101–1503 并复用 5235 发奖。

**状态**：代码路径已完成；协议层仍有未定项（见 §2.1、§2.2）。

### 1.3 工厂与强化（G1–G10）

**完成内容**

| 条目 | 实现位置 | 说明 |
|---|---|---|
| G1 装备校准/初始 roll | `_new_equip_row` `:11870`、`_equip_rollable_attrs` `:16828`、`_equip_adjust_reroll` `:16849`、`Equip/adjust` `:16865` | 新装备按 5038 列 6–19 的 min/max 初始化；校准只抽 1–2 个可校准属性，写 `adjust_count/last_adjust` |
| G2 装备强化 | `Equip/eatEquip` `:16611` | 5038 在盘后不再整单拒绝；按 food 经验 + item 50 胶囊 + `powerup_*` 资源结算，返回 int 的 `equip_add_exp/cost_item50_num` |
| G3 妖精强化 | `Fairy/eatFairy` `:10592`（装饰器已修正）、`_fairy_exp_value` `:10036` | 吃妖精按累计经验 × 交换系数折算；保留锁定/在队/主妖精校验 |
| G4 妖精校准 | `Fairy/adjust` `:10440`、`Fairy/adjustConfirm` `:10528` | 扣 `fairy_rectify_cost`/`rectify_voucher_cost`，写 `passive_skill/adjust_count/last_adjust`；资源不足按实扣到 0 留痕 |
| G5 妖精技能训练 | `Fairy/quickUpgrade` `:10801`、`Fairy/finishUpgrade` `:10813`、`Fairy/skillUpgrade` `:10833` | 训练槽 type=2，计时/if_quick 扣 item 8，写 `skill_lv`；到点才结算 |
| G6 组件强化 | `Vehicle/upgradeComponent` `:15765`、`_vehicle_component_feed_exp` `:15692` | 5218 已落盘，移除 no-component-table 整单拒绝；按 `exp_provide` + `vehicle_component_strengthen_ratio` 算经验；响应组件行 `id` 为 JSON 数字 |
| G7 融合势力开发 | `Sangvis/developChip` `:6266`、`Sangvis/finishDevelop` `:6381`、`Sangvis/equipChip` `:6536` | 按 5093/902 等级闸门与 `dev_time` 计时；芯片开发/装备/完成 |
| G8 融合势力强化/技能 | `Sangvis/advance` `:7026`、`Sangvis/skillUpgrade` `:7175`、`Sangvis/finishUpgrade` `:7253`、`Sangvis/quickUpgrade` `:7274` | 按 5097/5096/L1 实现进阶与技能训练；type=3 到点结算 |
| G9 快速制造/领取 | `Gun/quickDevelop` `:8348`、`Gun/finishDevelop` `:8355`、`Gun/developMulti` `:8368`、`Gun/finishAllDevelop*` `:8302`、`Equip/developMulti` `:12091` | 只在有产物时扣 item 3；`_collect_build` 回退 `develop_act_info`；支持批量 |
| G10 公式池 | `roll_gun` `:8686`、`roll_equip_id` `:11825`、`roll_fairy_id` `:10085`、`_formula_of` `:8566` | 按 5005/5038/5115 的 obtain_ids + `special_*_input`/`special_*_resource_*` 分池；`input_level/build_heavy` 影响池与星级 |

**其它工厂/制造改动**

- `Gun/developGun`（`:8733`）增加负数/非数字/余额守卫；`_arg_int`（`:8272`）、`_wallet_payable`（`:8282`）、`_multi_costs`（`:8241`）、`_multi_slots`（`:8293`）统一处理批量制造。
- `Gun/eatGun`（`:17921`）：item 9 为负或不足、四资源不足 → 整单拒绝；成功后扣 food + item 9 + `_gun_feed_cost` 四资源，写 `gun_exp/gun_level`（`_gun_exp_value` `:17230`、`_gun_feed_cost` `:17244`）。
- `Gun/mindupdate`（`:18085`）、`Gun/retireGun`（`:18026`）、`Gun/combineGun`（`:17818`）、`Gun/quickUpgrade`（`:9638`）均已落账：mindupdate 用 5005 的 `mindupdate_consume/mindupdate_condition`，并按 5038 `fit_guns` 发专属装备；retire/combine 用 5005；quickUpgrade 用 5001 的技能训练轮廓；均写 L1。
- `Equip/startDevelop`（`:11920`）增加四资源守卫；`Equip/eatEquip` 资源不足整单拒绝。
- `Outhouse/establish_upgrade` + `EstablishUpgradeStart`（`:9135`）、`Outhouse/establish_upgrade_finish` + `EstablishUpgradeEnd`（`:9196`）：按 371 行 `upgrade_condition` 校验（30110 需 30209/30309/30409；30410 需 30110），补 room 6/7 行。

**状态**：G1–G10 均有代码路径；其中 G1/G3/G4/G6/G7/G8 的公式或值域仍为推断值（§2.3）。

### 1.4 营地、采购、电池、模拟

- **探索中途奖励**：`settle_explore_midway`（`:2584`）只对 `reward_affair_times` 中的 3 个时间点发 type=25；新行在 `Explore/start`（`:4192`）写入均匀 3 个时间点；旧行没有该字段时按始末时间现算 3 个，避免历史行每 30 秒发几十封。
- **5054 携带道具倍率**：`_explore_item_effects`（`:4122`）解析 `explore_time_down/mid_reward_up/reward1_up/area_id_up`，出发时校验并每个 5054 id 扣 1 件；`area_id_up` 目标区域不在 5052 表时保留原区域。
- **5056 中途资源**：`_explore_time_type_row`/`_explore_reward_types` 按 5056 `reward_item_type` 只发该轮允许的四项资源（`:3919-3960`）。
- **电池**：
  - `BC_PERIODS=((10,14),(18,24))` 表示可收取窗口 10:00–13:59 / 18:00–23:59；
  - `BC_PRODUCE_PERIODS=((0,10),(14,18))` 是产出窗口，`_bc_hours`（`:406`）只数产出窗口；
  - `_bc_rate`（`:429`）改为**全宿舍舒适度合计** / 20，保底 80；
  - `Dorm/get_build_coin`（`:866`）按 item 506 总持有上限 9999 钳位，`paid==0` 不动容器，`remain_coin` 回容器余量；
  - `build_coin_flag` 改为“容器余量 > 0”（`:763`、`:3062`）。
- **采购**：
  - `Dorm/gasha_draw`（`:1319`）固定赠送兑换券：单抽 +1、十连 +11，重复家具不再逐件加券；
  - 低星补充：最新限时池按“2023–2024 年份 ∪ rank3/4”并集补入。**计划原文说“2023–2024 rank3/4”，但数据事实是 2023–2025 套装全为 rank5，rank3/4 只存在于 2016–2020**，所以实现改为并集（`:226-230`、`:1216-1230`）。
  - 采购过场动画只做了取证记录，未改响应：`atlasclipsgashapon.ab` / `atlasclipsgashaponnew.ab` 已在 CDN 目录且日志显示 200（`:1348-1362`）。
- **模拟作战**：见 §1.2。

**状态**：电池窗口/上限/速率、采购券、探索 5054/5056 均已落地；电池实际产量平衡与采购动画仍需实机确认（§2.4）。

### 1.5 收归与基建

- **捕获**：
  - `Sangvis/gashaDraw`（`:5337`）支持 draw_type 0/1/2：0 → `daily_price` + `daily_successr`，1/2 → `author_price` + `author_successr`；`draw_type_count` 槽位 `min(draw_type,1)`；
  - 失败不扣箱、成功才扣 1；每次尝试计入 `draw_type_count`；
  - BOSS（reward_type 1/2）建完整 28 键单位行，同时进 `sangvisPrize` 和 `prize_info.real_prize_info.sangvis_list`；非 BOSS 进 `sangvis_info`；
  - 抽到 BOSS 置 `can_reset=1`；
  - 失败按 S3 发四资源 + `5097.trans_num` 融合养成道具（**推断值**，`_gasha_compensation` `:5134`）。
- **刷新/重置**：`Sangvis/gashaRefresh`（`:5534`）按 `5099.refresh` 冷却，`refresh_type=1` 完整重置箱量/次数/`can_reset` 并重抽区域；`Sangvis/gashaReset`（`:5612`）只对 `can_reset=1` 的池完整重置。
- **拆解**：`Sangvis/retireSangvis`（`:5753`）删除未锁定/未在队行，先解绑芯片，按 `5097.exchange_num` 发 512/513，保留图鉴。
- **内核商店**：`Sangvis/getMallList`（`:5985`）按 5104 `cost_item` 拆 `coreAMallList`/`coreBMallList`（512/513）；`Sangvis/exchangeMall`（`:6002`）整单校验有效期/quota/余额，扣 512/513 后发奖。
- **芯片**：`Sangvis/developChip`（`:6266`）、`Sangvis/finishDevelop`（`:6381`）、`Sangvis/equipChip`（`:6536`）、`Chip/addChip|strengthen|strengthenMax|change|retire|changeLock`（`:6637-6906`）、`UnlockChip/UpgradeChip/UpgradeChipList`（`:6870-6915`）。
- **建筑升级**：见 §1.3 的 `Outhouse/establish_upgrade*`。

**状态**：收归主链已落地；捕获失败补偿数值、芯片经验/钻石价、5104 meta 仍为推断（§2.5）。

### 1.6 妖精技能、夜战、计划模式、续战、友军、机场、剧情

**妖精技能**

- 注册 `Mission/fairySkillPerform`（`:15039`），并注册同族 `sangvis/vehicle/myforce/arbitrary/buildingSkillPerform`（`:15105-15110`），不再落未注册兜底。
- 请求实抓为 `{"fairy_team_id":1,"mission_skill_config_id":1510,"fairy_spot":97255,"spot_id":[97255]}`；技能表是 **5046 `StcMission_skill`**，不是 5001；1510 = illumine group 15 level 10。
- 反汇编确认 `SuccessJsonHandleData` 只直接读 `spot_trans_buiding` 与 `ap`，其余交给通用 loader；因此最小合法响应是 `{}` / `{"ap":...}`。当前 `_fairy_skill_response`（`:14936`）返回 `ap + spot_act_info + 各类空 effect 数组`。
- 按 code 做服务端最小同步：`illumine` 记录 `night_vision_spots`；`airborne` 把梯队从 `fairy_spot` 搬到第一个目标点（`_fairy_airborne` `:14960`）；`air_attack/bombard/Landmines/position/trap` 扣敌队 `enemy_hp_percent`（`_fairy_hit_enemy` `:14990`）；`reinforce` 仅在 5016 `reinforce_ally_team/reinforce_ally_spot` 非空时补友军（`:15011`）。
- 客户端自己扣 `FairySupportCommand` 与 `missionSkill.consumption`，服务端**不重复扣**，只做可用性校验与战斗态同步。

**夜战**

- `_night_spots`（`:12840`）按 5002 全图生成 `night_spots`，`belong` 为裸 int；附加 `special_eft/spot_effect/active_cycle/forbid_specialspot/map_code/code`。
- `_fill_missing_spot_rows`（`:12556`）给夜战 `spot_act_info` 补齐全图最小行，避免 `spotAction` 为空导致 `RequestTeamMove..ctor` NRE。
- `_enemy_instance_rows`（`:12621`）、`_ally_instance_rows`（`:12709`）、`_attach_ally_spot_rows`（`:12713`）补齐 `enemy_instance_info`/`ally_instance_info`/点位 `ally_instance_ids`。
- `night_enemy` 使用 5035 的 `ai/ai_content`（`_enemy_team_ai` `:12389`），不再硬编码 0/空。
- 夜战 `show` 的客户端调用点：反汇编确认 `SpotAction.set_Show` 只被 `CheckSpotsShow` 调用，而 `CheckSpotsShow` 只被 `RequestMissionCombinationHandle` 调用；startMission/startTurn/teamMove/fairySkillPerform 都不重算，所以服务端无法在部署后强制刷新视野。当前只记录 `night_vision_spots`，未伪造客户端字段。

**计划模式**

- `Mission/startMission` 保存 `mission_ally_spots`，`_build_ally_state`（`:12679`）生成持久化行与 `ally_instance_info`；`_attach_ally_spot_rows` 把 `ally_instance_ids` 写进点位行，缺行补一行。
- `Mission/teamMove`（`:14270`）增加 5002 route 邻接校验；不可达时返回 `{"result": False, "error": "无法到达目标", "ap": ap}`，不扣 AP、不改账本。
- 计划模式相关 NRE 要分开看：`CanShowSpecialSpotEffect ← CanShowEnemyUI ← ShowSpotInfo` 崩溃栈的 null 字段已收窄为 `DeploymentSpotController.spotAction(+0x118)`（该点位没有 SpotAction）；`DeploymentPlanModeController.OnClickSpotFast` 的确切 null 字段未证实，静态分析只能指出它不读 `spot.spotAction`，最可能是被点击点位的 `spotInfo(+0x110)`。本轮通过补 `spot_act_info/night_spots` 行缓解，但未实机点击验证。

**续战**

- `_BATTLE.move_log` 记录每次移动（`team_id/from/to/move_type/step`）；`_mission_act_info`（`:12980`）把 `target_moved_step` 序列化为**装 JSON 的字符串**（`{"<team_id>":{"<type>":{"<step>":spot}}}`），符合 `LoadMoveStepData(0x295ee70)` 的 bool=1 口径。
- `target_moved_step` 不再回数组；`Mission/allyMySideMove` 回 `"target_moved_step": "{}"`（`:14593`）。
- `RESUME_ENABLED` 默认 0（`:12918`），续战块只在 `GF_RESUME=1` 时下发；`_clear_stale_resume_on_startup`（`:13026`）在启动时清理残留 `mission_act_info`。

**友军**

- `Mission/allyMySideMove`（`:14530`）按 5061 `ai` 首段码决定是否移动（`_ally_ai_move_codes` `:14472`，默认空 = 不移动）；沿 5002 route 选下一个非敌点（`_ally_next_spot` `:14487`），回 `ally_move` 与 `ally_instance_info`；无论是否移动都回 `all_ally_team_moved=True`，避免客户端轮询空转。

**机场**

- `_grow_spots`（`:12787`）按 5002 点位 → 5031 `spot_buff_config_id` → 5030 `grow_enemy_pool>0` 找出兵点；`_summon_enemy_rows`（`:12817`）在 `startEnemyTurn` 的 `summon_enemy1` 下发。
- `GF_SUMMON_ENEMY` 默认 0（`:12754`），因为 5002→5031→5030 的列语义是推断，151/117/131 实测无出兵点配置；打开前需先核对数据。

**剧情审计**

- 新增 `tools/audit_mission_story.py` 与 `docs/MISSION_STORY_AUDIT.md` / `server/data/mission_story_audit.json`。
- 审计结果：5016 任务 3986；带 `draw_event_s_id` 304；draw event 缺失引用 0；`mission_describe` 缺 key 0 / 空文本 3948；`mission_tip` 0 / 3446；`guide_cdn` 0 / 3986；`win_type` 缺失引用 36；L1 `mission_with_user_info` 2425 行、重复 mission_id 0。
- 服务端 `Mission/drawEvent` 仍恒返回 `[]`（`server/handlers.py:9318`），所以 304 个带剧情入口的任务在服务端为空；审计只列缺口，不猜文案。

### 1.7 复核发现问题的返修

复核员报告的高/中严重度问题，本轮已按代码改动处理：

1. **`Fairy/eatFairy` 必然 TypeError/HTTP 500**：复核发现 `@handler` 挂在单参数 `_fairy_ref(x)` 上。现装饰器已移到真正的 `fairy_eat_fairy(uid, req)`（`:10592-10593`）；AST 静态检查 `bad_arity=[]`。
2. **`Mission/supplyTeam` 未注册**：已新增 handler（`:14777`），返回当前 `spot_act_info/new_spot_change/ap/type5_score`；不扣资源、不改 L1（补给公式未定案）。
3. **`Gun/eatGun` 负胶囊/负库存/不扣资源**：已加 item 9 非负 + 持有量守卫、四资源守卫、`_gun_feed_cost` 扣资源、`gun_exp/gun_level` 落账（`:17921`）。
4. **`develop` 族负值/反向加资源**：`Gun/developGun`（`:8733`）、`Fairy/develop`（`:10203`）、`Equip/startDevelop`（`:11920`）统一用 `_arg_int`/`_wallet_payable` 整单拒绝；`Fairy/develop` 增加 `build_multi <= 10` 上限（`FAIRY_BUILD_MULTI_MAX` `:9923`）。
5. **电池口径与确认需求相反**：已改为“可收取窗口内不产出”，并改为全宿舍舒适度合计（§1.4）。
6. **重复 handler / 静态路由**：AST 检查 `handlers=232 dups=[] bad_arity=[]`；`Sangvis/retireSangvis` 仍通过 `_ensure_plain_ack` 动态加入 `PLAIN_ACK_ROUTES`。
7. **SSRF**：`server/handlers.py`、`server/gfserver.py` 无任何出站 HTTP 客户端；`chess_gateway.py` 的开发自测 `selftest_live` 仍可直接连 CLI 传入的 host/port（`:2259`），但它不在 HTTP handler 可达路径上。若安全约束覆盖所有出站 socket，仍需给该自测入口加 host 校验。

## 2. 未完成 / 需实机验证的条目及原因

> 本节是本报告最重要的部分。以下条目**没有**在本轮通过实机或运行时请求验证；不得把 §1 的“代码已落地”理解为“行为已验收”。

### 2.1 战斗/结算

| 条目 | 现状 | 原因 / 待验证 |
|---|---|---|
| 普通战斗胜利结果的投递路径 | `RequestBattleFinishHandle(0x2168070)` 的完整方法体**没有** BL 到 `AnalysisMissionResult(0x2120f18)` / `AnalysisMissionResultReward(0x2125290)`；这两个解析器只被 abortMission、checkSquadBattle、moveTeam、startTurn、endTurn 等 42 个调用点使用 | 哪个端点真正把 win/lose 对象送给客户端尚未证明；当前代码把结果挂到 battleFinish/accountMission/startTurn 等响应，可能客户端根本不读取。需实机打一场普通胜利并抓响应消费链 |
| `battleFinish` 的 `mission_win_result/mission_lose_result` | 已下发 | 反汇编显示 battleFinish 不调用 AnalysisMissionResult；可能被客户端忽略。需实机确认 |
| 结果对象子容器类型 | `mission_type5_drop/prize/item/mission_drop/prize_id/team_id` 只给空壳 | 逆向只确认了外层键和部分元素类型；子对象 vs 数组及内部键未完全追踪。需客户端反汇编/实机 |
| 5073 胜负条件覆盖 | 已实现 1402/1404/1303（胜）、1407/2302（负）和 `turn_limit` | 其它 type 未校准；未知类型不判胜。需逐关实机，尤其 1-1、14-1、12-3 |
| `rank`/`medal4` | win 路径实现 | lose 路径是否也携带未证明；客户端在 lose 分支会忽略 |
| 自律 `team_effect` / `expect_gun_level` | 只记录日志，不拦截/不缩放 | 官方 `isResourceEnough` 口径与掉落等级公式未找到；需实机对照，避免误拒正常结算 |
| `Mission/simulation` 响应 | 恒回 `{}` | `RequestSimulationRaid` 的响应 schema 未定；未注册兜底时客户端 6 秒后重试过一次。需实机观察是否可结算 |

### 2.2 续战

| 条目 | 现状 | 原因 / 待验证 |
|---|---|---|
| `GF_RESUME=1` 全链 | 代码存在，默认关闭（`:12918`） | 本轮未开启；`target_moved_step` 只记录 `move_type`（默认 1），而客户端 `LoadMoveStepData` 只把 2..9/302/304 归类，1 可能被跳过。需 `GF_RESUME=1` 实机走“退出→重登→续战” |
| `target_moved_step` 格式 | 已改为 JSON 字符串（`"{}"`） | 反汇编确认 bool=1 的字符串口径，但具体外层键/type/step 语义仍按文档推断；需实机解析日志 |
| 启动清理 | `_clear_stale_resume_on_startup()` 在 import 时执行，可能写 L1 | 这是有意的“清残留”，但 import 副作用需要评估；如果服务端在战斗中被重启，会清掉续战状态 |

### 2.3 工厂/数值

| 条目 | 现状 | 原因 / 待验证 |
|---|---|---|
| `Gun/eatGun` 经验公式 | `GUN_EAT_EXP_RATIO=0.5`（累计经验折半）、`_gun_feed_cost` 每 food `ceil(sum(gun_grow_M)×gun_grow_N)` | 官方强化经验/资源公式未落盘（客户端本地算、不上行）；需实机飘字对账 |
| `Gun/eatGunIndex` | 恒回 `{}`，客户端保留本地计算值 | 不是缺失实现，是刻意让客户端本地公式生效；需确认面板数值一致 |
| `Equip/adjust` 值域/分布 | 只抽 1–2 个属性，值域 `[0, EQUIP_ADJUST_RAW_MAX]` 均匀 | 官方分布未定；需实机对照 `last_adjust` 与属性数值 |
| `Fairy/eatFairy` 交换系数 | 按 `GetFariyExpExchangeRatio` 面板值/累计经验推断 | 官方系数未落盘；需实机飘字对账 |
| `Fairy/retireFairy` / `Fairy/setCollect` | 回 `[]`，不改状态（`_fairy_undetermined` `:10748`） | 响应形状未实抓；若按猜的形状删行，重登会“复活”，所以选择不动状态 |
| `Fairy/develop` 批量上限 | `build_multi <= 10` | 防超大请求的守卫，不是官方上限；需实机/客户端确认 |
| `Vehicle/upgradeComponent` 经验 | 5218 `exp_provide` + `vehicle_component_strengthen_ratio` | 公式为推断；需实机预览对照 |
| 芯片经验/等级/钻石价 | 芯片强化按四系数、等级 100 exp/级上限 20、快速开发 `ceil(剩余秒/333)`（S8） | 均为推断值；需实机对照 |
| 妖精/融合势力技能训练时长 | 5001 回退轮廓 / 5096/5097 推断 | 5001 不在盘时用 6 种轮廓回退；需补表或实机对照 |

### 2.4 营地/采购/电池

| 条目 | 现状 | 原因 / 待验证 |
|---|---|---|
| 电池产量平衡 | 全宿舍舒适度合计 / 20，保底 80；空行测试 `_bc_rate([])=1600/h` | 10 间房各基础 3200 → 合计 32000 → 1600/h，较旧的单房 160/h 提高 10 倍。是否符合计划意图需实机/策划口径确认 |
| 采购低星池 | “2023–2024 年份 ∪ rank3/4”并集 | 计划写的是“2023–2024 rank3/4”，但数据里 2023–2025 全 rank5、rank3/4 只在 2016–2020；实现做了并集，需实机看卡池预览 |
| 采购过场动画 | 只取证，未改响应 | 两个 `.ab` 已 200；若实机仍不播，需反汇编 `RequestDrawRewardHandle`/Gashapon 控制器 |
| 探索 5054/5056 | 已实现 | 5054 的 41/42 等非表 id 不参与结算；5056 资源类型按位解析；需实机走一轮探索 |
| 模拟作战每日补充 | 北京 00:00 补到 12 | 需实机跨日/重登验证；票不足回退 510/10603 的语义也未证实 |

### 2.5 收归/数据

| 条目 | 现状 | 原因 / 待验证 |
|---|---|---|
| 捕获失败补偿数值 | S3 四资源 + `5097.trans_num`，部分回退 606:50 | 推断值；需实机十连/失败对账 |
| 5104 meta | 唯一不由 `_columns.json` 来源的表，按 7 字段 `iiiiiss` 签名解析 | 需客户端表/实机商店列表确认列名与顺序 |
| 5001/5049/5096/5105 缺表 | 代码有内联回退 | 回退只覆盖当前可达口径；建议从 `stc_package.zip` 补表，避免新技能组/新等级缺配置 |
| 5031/5035/5046 列语义 | 5031 col33、5035 col10/11、5046 15 列之后为推断/colN | 需客户端反汇编或实机数据对账；不影响“能跑”，影响效果正确性 |
| `Sangvis/gashaDraw` draw_type=2 | 按 author_price + author_successr 处理 | 实抓确有 draw_type=2；但 2 与 1 的差异是否只在价格/概率，未完全证明 |

### 2.6 妖精技能/夜战/计划模式/机场

| 条目 | 现状 | 原因 / 待验证 |
|---|---|---|
| `fairySkillPerform` 各 loader 键集 | 只直接确认 `spot_trans_buiding`/`ap`；其余 `spot_act_info/spot_trans/night_enemy/mission_win_step_control_ids/fairy_effect/...` 来自 loader 调用与文档 | 未逐 loader 反汇编 Contains 字面量；当前回最小合法结构。需实机释放照明/空降/炮击/增援/治疗 |
| 夜战视野 `show` | 服务端无法重算；只记录 `night_vision_spots` | `CheckSpotsShow` 唯一调用者是 `RequestMissionCombinationHandle`，部署后无重算入口；需实机确认照明后是否即时显示 |
| 计划模式 NRE | 已补 `spot_act_info`/`enemy_instance_info`/`ally_instance_info` 缺行 | 崩溃栈只能收窄到 `DeploymentSpotController.spotAction`/`spotInfo` 可空，未证明具体 null 字段；需实机点白格/不可达点 |
| 机场刷敌 | `GF_SUMMON_ENEMY=0` 默认关闭 | 5002→5031→5030 映射推断；151/117/131 实测无出兵点。需先核对数据再开启 |
| `startEnemyTurn` 的 `AnalysisNightEnemy(true)` | 代码按文档实现 | 该段磁盘代码为密文，静态 BL 扫描未命中，只能引用 `docs/M5.5_spotaction_breakthrough.md` 的运行时结论 |
| 友军 AI | 默认不移动（`GF_ALLY_MOVE_AI` 空） | 5061 `ai` 三段语义未在客户端逐字段确认；未知码一律原地不动，避免走进敌点 |

### 2.7 其它未覆盖/未注册

- 以下真实客户端调用过的端点仍未注册，继续回 `gfserver_unhandled`：`Mission/eventDraw`（1 次）、`Index/getResourceInMail`（1 次）、`Explore/career`（1 次）、`Manual/Read`（3 次）、`Manual/counter`（4 次）、`Manual/view`（4 次）、`Index/listTodo`（3 次）、`Equip/developCollectList`（1 次）。`Mission/supplyTeam` 已在本轮补上。
- `Fairy/quickDevelop` 未注册，但客户端 URL 字面量与 `logs/requests.log` 中不存在该路由（只有 `Fairy/develop`、`finishDevelop`、`quickUpgrade`），因此没有按缺口处理。
- 剧情文本本身未修复：`mission_describe` 空 3948、`mission_tip` 空 3446、`guide_cdn` 空 3986、`win_type` 缺失引用 36；审计脚本明确“不猜文案、不自动补文本”。

### 2.8 本轮未执行的验证

- **未启动 gfserver**，未发真实 HTTP/curl 请求。
- **未做 MuMu 实机逐项验收**：夜战显示、计划模式点击、续战落位、妖精技能实际释放、采购动画、battleFinish 胜负/评级、自律结算、模拟作战均未在真机点过。
- **未验证 L1 长期一致性**：本轮实施/复核过程中有内联 handler 测试写 L1（`server/content/player/l1.changes.log` 10:57–11:43 有 `Sangvis/gashaDraw`、芯片、建筑升级、`Fairy/eatFairy` 等记录）；当前 `mission_act_info=None`，但未做全量 L1 diff/回滚演练。
- **未验证 `GF_RESUME=1` / `GF_SUMMON_ENEMY=1` / `GF_ALLY_MOVE_AI` 非空** 的运行路径。

## 3. 改了哪些文件/函数

### 3.1 `gfserver/server/handlers.py`（唯一业务源码改动）

- 路由数：193 → 232，新增 39 条：
  ```
  Mission/simulation, Mission/supplyTeam,
  Mission/fairySkillPerform, Mission/sangvisSkillPerform,
  Mission/vehicleSkillPerform, Mission/myforceSkillPerform,
  Mission/arbitrarySkillPerform, Mission/buildingSkillPerform,
  Gun/finishAllDevelop, Gun/finishAllDevelopGun,
  Gun/finishDevelop, Gun/finishDevelopGun, Gun/developMulti,
  Equip/developMulti,
  Sangvis/advance, Sangvis/developChip, Sangvis/equipChip,
  Sangvis/exchangeMall, Sangvis/finishDevelop, Sangvis/finishUpgrade,
  Sangvis/gashaRefresh, Sangvis/gashaReset, Sangvis/getMallList,
  Sangvis/quickUpgrade, Sangvis/retireSangvis, Sangvis/skillUpgrade,
  Chip/addChip, Chip/change, Chip/changeLock, Chip/retire,
  Chip/strengthen, Chip/strengthenMax,
  UnlockChip, UpgradeChip, UpgradeChipList,
  Outhouse/establish_upgrade, Outhouse/establish_upgrade_finish,
  EstablishUpgradeStart, EstablishUpgradeEnd
  ```
- 主要新增/重写函数（按模块）：
  - 数据/公式：`roll_gun` `:8686`、`roll_equip_id` `:11825`、`roll_fairy_id` `:10085`、`_formula_of` `:8566`、`_pick_rank` `:8618`、`_develop_duration` `:8664`。
  - 战斗：`_mission_win_check` `:13243`、`_mission_lose_check` `:13306`、`_mission_result` `:13357`、`_mission_exp` `:13471`、`_mission_payload` `:13540`、`_attach_mission_result` `:13744`、`mission_battle_finish` `:14340`。
  - 自律/模拟：`_automission_settle` `:7847`、`start_auto_mission` `:9334`、`_simulation_reward_row` `:13816`、`_simulation_grant` `:13906`、`settle_simulation_daily` `:13916`、`mission_simulation` `:13940`。
  - 工厂/强化：`_new_equip_row` `:11870`、`_equip_rollable_attrs` `:16828`、`_equip_adjust_reroll` `:16849`、`equip_eat_equip` `:16611`、`vehicle_upgrade_component` `:15765`、`fairy_adjust` `:10440`、`fairy_eat_fairy` `:10592`、`fairy_skill_upgrade` `:10833`、`gun_eat_gun` `:17921`、`gun_mindupdate` `:18085`、`establish_upgrade` `:9135`。
  - 营地/电池：`_bc_hours` `:406`、`_bc_rate` `:429`、`dorm_get_build_coin` `:866`、`dorm_gasha_draw` `:1319`、`settle_explore_midway` `:2584`、`_explore_item_effects` `:4122`、`explore_start` `:4192`。
  - 收归：`sangvis_gasha_draw` `:5337`、`_gasha_compensation` `:5134`、`sangvis_gasha_refresh` `:5534`、`sangvis_gasha_reset` `:5612`、`sangvis_retire` `:5753`、`sangvis_get_mall_list` `:5985`、`sangvis_exchange_mall` `:6002`、`sangvis_develop_chip` `:6266`、`_sangvis_quick_gem` `:6260`、`chip_*` `:6637-6915`、`sangvis_advance` `:7026`、`sangvis_skill_upgrade` `:7175`。
  - 地图/技能：`_map_spots_extra_all` `:12251`、`_map_spot_routes` `:12286`、`_enemy_team_ai` `:12389`、`_fill_missing_spot_rows` `:12556`、`_enemy_instance_rows` `:12621`、`_build_ally_state` `:12679`、`_attach_ally_spot_rows` `:12713`、`_grow_spots` `:12787`、`_summon_enemy_rows` `:12817`、`_night_spots` `:12840`、`_clear_stale_resume_on_startup` `:13026`、`_ally_ai_move_codes` `:14472`、`_mission_skill_row` `:14901`、`_fairy_skill_response` `:14936`、`mission_fairy_skill_perform` `:15039`、`mission_other_skill_perform` `:15105`、`mission_supply_team` `:14777`。
  - 记账守卫：`_arg_int` `:8272`、`_wallet_payable` `:8282`、`_multi_costs` `:8241`、`_multi_slots` `:8293`、`_gun_exp_value` `:17230`、`_gun_feed_cost` `:17244`。

### 3.2 数据文件

- 新增/更新 `gfserver/server/data/stc/`：
  - 5016、5038、5039、5061、5073、5097、5104、5106、5158、5216、5217、5218、5235；
  - 5030、5031、5035、5046、5115；
  - `_table_meta.json`（18 项）。
- 新增/更新：
  - `gfserver/server/data/map_spots_extra.json`（5002 额外列，337,934 B）；
  - `gfserver/server/data/mission_special.json`（41,280 B，5016 `special_type` 派生备份）；
  - `gfserver/server/data/mission_story_audit.json`（1,473,525 B）。
- 测试副作用（非源码）：
  - `gfserver/server/content/player/l1.json` 与 `l1.changes.log` 被内联 handler 测试写入（10:57–11:43）；当前 `mission_act_info=None`；
  - `gfserver/server/data/battle_state.json` 被测试写入（11:18）。

### 3.3 工具与文档

- 新增 `gfserver/tools/gen_mission_battle_tables.py`：从 `stc_package.zip` 生成 5030/5031/5035/5046/5115、`map_spots_extra.json`、`mission_special.json`；只读 APK 资源包，不改 APK/PC 资源。
- 新增 `gfserver/tools/audit_mission_story.py`：剧情/任务显示审计，只读；输出 `docs/MISSION_STORY_AUDIT.md` 与 `server/data/mission_story_audit.json`。
- 新增 `gfserver/tools/_verify_gasha.py`：铁血捕获离线校准核对，只读、不写 L1、不发请求。
- 新增 `gfserver/docs/MISSION_STORY_AUDIT.md`（28,703 B）。
- 本报告：`gfserver/docs/WORKFLOW_FIX_REPORT.md`。

### 3.4 未改动的文件

- `gfserver/server/gfserver.py`（mtime 2026-10-17 15:18）、`gfserver/server/state.py`（2026-10-11 15:52）未改。
- `gfserver/apk_cn`、`gfserver/client` 今日 0 个文件被修改。
- `gfserver/server/data/cdn` 今日唯一 mtime 命中是 `.mimosa/hook-state` 元数据，不是资源文件。

## 4. 运行过的检查与结果

> 以下命令都是本轮在本机实际执行的；未执行的项在 §2.8 明确列出，不冒充通过。

### 4.1 py_compile

```bash
cd /d/claude/gf/gfserver
python -m py_compile server/handlers.py server/gfserver.py server/state.py
# py_compile_exit=0
```

- 结果：退出码 0，无输出。
- 与 ask 提供的“最终编译退出码：0”一致。

### 4.2 静态检查（工作流同款 STATIC_CHECK）

按工作流脚本中的 `STATIC_CHECK` 原样执行（AST 遍历 `tree.body` 的 `@handler`、12 条必需路由、13 张数据表存在且 `rows` 非空）：

```bash
cd /d/claude/gf
python - <<'PY'
import ast, json, os, sys
p='gfserver/server/handlers.py'
src=open(p,encoding='utf-8').read()
tree=ast.parse(src)
names=[]
for n in tree.body:
    if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
        for d in n.decorator_list:
            if isinstance(d,ast.Call) and isinstance(d.func,ast.Name) and d.func.id=='handler':
                if d.args and isinstance(d.args[0],ast.Constant): names.append(d.args[0].value)
dups=sorted({x for x in names if names.count(x)>1})
req=['Mission/battleFinish','Mission/combinationInfo','Mission/simulation','Sangvis/gashaRefresh','Sangvis/retireSangvis','Sangvis/getMallList','Sangvis/advance','Sangvis/finishUpgrade','Fairy/skillUpgrade','Gun/finishDevelop','Mission/fairySkillPerform','EstablishUpgradeStart']
missing=[r for r in req if r not in names]
bad=[]
for f in ['5016','5038','5039','5061','5073','5097','5104','5106','5158','5216','5217','5218','5235']:
    q='gfserver/server/data/stc/%s.json'%f
    if not os.path.exists(q): bad.append('MISSING '+f); continue
    d=json.load(open(q,encoding='utf-8'))
    if not isinstance(d,dict) or not d.get('rows'): bad.append('BAD '+f)
print('handlers=%d dups=%s missing=%s data=%s' % (len(names), dups, missing, bad))
sys.exit(1 if (dups or missing or bad) else 0)
PY
# handlers=232 dups=[] missing=[] data=[]
# static_exit=0
```

- 结果：`handlers=232 dups=[] missing=[] data=[]`，退出码 0。
- 与 ask 提供的静态检查输出一致。
- 说明：复核员报告的是补 `Mission/supplyTeam` 之前的 231 条；返修新增该路由后为 232 条。

### 4.3 handler 参数/重复键增强检查

```bash
cd /d/claude/gf/gfserver
python - <<'PY'
import ast, collections
src=open('server/handlers.py',encoding='utf-8').read()
tree=ast.parse(src)
routes=[]; bad=[]
for n in ast.walk(tree):
    if not isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)): continue
    for d in n.decorator_list:
        if isinstance(d,ast.Call) and isinstance(d.func,ast.Name) and d.func.id=='handler':
            if d.args and isinstance(d.args[0],ast.Constant) and isinstance(d.args[0].value,str):
                routes.append((d.args[0].value,n.name,n.lineno,len(n.args.args)))
                if len(n.args.args)!=2:
                    bad.append((d.args[0].value,n.name,n.lineno,[a.arg for a in n.args.args]))
dups=[k for k,v in collections.Counter(r[0] for r in routes).items() if v>1]
print('handlers=%d dups=%s bad_arity=%s' % (len(routes),dups,bad))
PY
# handlers=232 dups=[] bad_arity=[]
```

- 结果：`handlers=232 dups=[] bad_arity=[]`。
- 说明：`Fairy/eatFairy` 的 `_fairy_ref` 错误装饰已消失，所有 handler 均为 `(uid, req)` 两参数。

### 4.4 数据表与 meta 校验

```bash
cd /d/claude/gf/gfserver
python - <<'PY'
import json, os
for t in ['5016','5038','5039','5061','5073','5097','5104','5106','5158','5216','5217','5218','5235','5030','5031','5035','5046','5115']:
    d=json.load(open('server/data/stc/%s.json'%t,encoding='utf-8'))
    rows=d.get('rows') if isinstance(d,dict) else d
    rows=rows or []
    print('%s rows=%d ncols=%d bytes=%d'%(t,len(rows),len(rows[0]) if rows else 0,os.path.getsize('server/data/stc/%s.json'%t)))
PY
```

- 结果：18 张表全部非空；行数/列数/字节见 §1.1 表格，与数据底座代理返回的 `rowCounts` 逐项一致；18 张表的 `nrows` 与 `len(rows)` 全部一致。
- `_table_meta.json`：18 个键；每个 `columns` 长度与该表实际 `ncols` 一致（`meta_bad=[]`）。

### 4.5 STC 引用检查

```bash
cd /d/claude/gf/gfserver
python - <<'PY'
import re, os
src=open('server/handlers.py',encoding='utf-8').read()
refs=sorted(set(re.findall(r'(?:_stc_objs|stc)\(\s*"(\d{4})"',src)))
print('stc_refs=%s'%refs)
print('stc_missing=%s'%[t for t in refs if not os.path.exists('server/data/stc/%s.json'%t)])
PY
```

- 结果：`stc_refs=['5001','5005','5016','5030','5031','5035','5038','5039','5046','5049','5061','5073','5087','5096','5105','5106','5115']`；`stc_missing=['5001','5049','5096','5105']`。
- 这 4 张表都有代码内联回退（见 §1.1、§2.5），所以不是静态检查失败项；但仍是数据完整性风险。

### 4.6 铁血捕获离线校准

```bash
cd /d/claude/gf/gfserver
python tools/_verify_gasha.py
# RESULT: ALL_OK
# gasha_verify_exit=0
```

- 结果：`RESULT: ALL_OK`，退出码 0。
- 核对内容：池 0 初始箱量、start/end 时间、5100 映射、样本行回放、有效池 0/153/154、20 次播种 area/reward 恒非空。
- 该脚本只读、不写 L1、不发请求。

### 4.7 电池窗口附加 sanity check

```bash
cd /d/claude/gf/gfserver
python - <<'PY'
import sys, datetime
sys.path.insert(0,'server')
import handlers as H
base=int(datetime.datetime(2026,10,19,0,0,0,tzinfo=datetime.timezone(datetime.timedelta(hours=8))).timestamp())
for a,b,label in [(0,24,'full day'),(10,14,'collect 10-14'),(18,24,'collect 18-24'),(0,10,'produce 0-10'),(14,18,'produce 14-18')]:
    print('%s -> %.2f h'%(label,H._bc_hours(base+a*3600,base+b*3600)))
print('rate(no rooms)=',H._bc_rate([]))
PY
# full day -> 14.00 h
# collect 10-14 -> 0.00 h
# collect 18-24 -> 0.00 h
# produce 0-10 -> 10.00 h
# produce 14-18 -> 4.00 h
# rate(no rooms)= 1600
```

- 结果：可收取窗口 0 小时、产出窗口合计 14 小时，符合“窗口内不产出”的确认口径。
- `rate(no rooms)=1600` 也说明全宿舍合计后基础产量是旧单房公式的 10 倍；这是需要实机/策划确认的平衡风险（§2.4）。

### 4.8 出站 HTTP/SSRF 面检查

```bash
cd /d/claude/gf/gfserver
grep -rnE 'requests\.(get|post)|urlopen|urllib\.request|http\.client|aiohttp|httpx|create_connection' server --include='*.py'
# server/chess_gateway.py:2125:    s = _socket.create_connection(("127.0.0.1", port), 3)
# server/chess_gateway.py:2259:    s = _socket.create_connection((host, int(port)), 3)
```

- 结果：`handlers.py`、`gfserver.py` 没有任何出站 HTTP 客户端；仅 `chess_gateway.py` 的开发自测入口有两个 socket 连接点。
- 结论：业务 HTTP handler 路径不存在 SSRF 面；`selftest_live` 不在 HTTP 可达路径上，但若安全约束覆盖所有出站 socket，仍需加 host 校验。

### 4.9 未运行的检查

- `py_compile` 只做语法编译，AST 静态检查不执行 handler；两者都不能替代运行时/实机验证。
- 未启动 `gfserver.py`；未发 curl/HTTP 请求。
- 未做 MuMu 实机点验。
- 未跑完整 L1 回归/回滚。
- 未跑 `GF_RESUME=1`、`GF_SUMMON_ENEMY=1`、`GF_ALLY_MOVE_AI` 非空路径。
- 未对 5104/5031/5035/5046 的推断列做客户端交叉验证。

## 5. 风险与下一步

### 5.1 主要风险（按优先级）

1. **战斗结算投递路径未证明（高）**：`RequestBattleFinishHandle` 不调用 `AnalysisMissionResult`，普通胜利的 win/lose 对象由哪个端点消费尚未证明；当前把结果挂到 battleFinish/accountMission 等响应，可能“代码有、客户端不读”。这是 45+10 战斗条目最大的实机风险。
2. **协议形状推断（高）**：`fairySkillPerform` 的多数 loader 键、计划模式 NRE 的确切 null 字段、`target_moved_step` 的 type/step 语义、`battleFinish` 子容器类型都未完全定案；错误形状可能让客户端 NRE 或静默不生效。
3. **夜战视野不可重算（高）**：客户端 `CheckSpotsShow` 只在 `RequestMissionCombinationHandle` 调用；服务端无法在照明/部署后强制刷新视野。当前仅记录 `night_vision_spots`，实机可能仍“有视野不显示敌人”。
4. **数据来源/列语义（中高）**：`tables2` 在任务中途消失，13 张表由 zip 重派生；5104 meta 唯一非 `_columns.json`；5001/5049/5096/5105 缺表靠回退；5031/5035/5046 部分列是推断。数据“能跑”不等于“数值正确”。
5. **数值平衡（中）**：电池全宿舍合计后基础 1600/h；`Gun/eatGun` 0.5 折半/600 资源、装备校准均匀分布、芯片经验/钻石价、捕获失败补偿均为推断值，可能与官方差异较大。
6. **重复扣/负库存防护只覆盖部分路径（中）**：本轮已修 `Gun/eatGun`、`develop` 族、`Equip/startDevelop`；但仍需检查其它 `state.add_item/add_wallet` 路径是否有负数/越界写入（`state.py` 本身无钳位）。
7. **未注册端点仍在（中低）**：`Mission/eventDraw`、`Index/getResourceInMail`、`Explore/career`、`Manual/*`、`Index/listTodo`、`Equip/developCollectList` 仍回未注册兜底；其中部分可能触发客户端错误弹窗。
8. **`Mission/simulation` 回 `{}`（中）**：schema 未定，客户端可能重试或结算面板异常；需实机确认。
9. **L1 副作用（中低）**：`_clear_stale_resume_on_startup()` 在 import 时执行并可能写 L1；本轮测试已写 `l1.json`/`l1.changes.log`。上线前应备份 L1 并确认 import 副作用可接受。
10. **SSRF（低）**：业务 handler/gfserver 无出站 HTTP 客户端；`chess_gateway.selftest_live` 可连 CLI 传入 host/port，但不在 HTTP 可达路径。若安全约束覆盖所有出站 socket，需给该开发自测入口加 http/https + 私网/环回拒绝。

### 5.2 下一步建议

1. **先启动 gfserver 做冒烟**（本轮未做）：按路由清单逐个 curl 新端点，确认不 500、不落未注册兜底；重点 `Fairy/eatFairy`、`Mission/supplyTeam`、`Mission/fairySkillPerform`、`Sangvis/gashaDraw`、`Gun/finishDevelop`、`EstablishUpgradeStart`。
2. **MuMu 实机逐项验收**：
   - 1-1 / 14-1 / 12-3 胜利/失败/回合上限；
   - battleFinish 后结算面板、评级、四种经验、失败撤退；
   - 自律 start/finish/quick 与 5039 收益；
   - 工厂 G1–G10 各点一次（装备校准/强化、妖精强化/校准/技能、组件强化、融合势力开发/强化、快速制造）；
   - 捕获十连/失败/刷新/重置/拆解/内核商店/芯片/建筑升级；
   - 夜战照明/空降/炮击/增援、计划模式点白格/不可达点、友军移动、机场刷敌（先 `GF_SUMMON_ENEMY=1` 小范围）；
   - `GF_RESUME=1` 退出重登续战；
   - 采购十连兑换券、低星池预览、过场动画。
3. **补表**：从 `stc_package.zip` 生成/复制 5001、5049、5096、5105，移除对内联回退的依赖；补完后重跑数据/静态检查。
4. **数值对账**：用实机飘字/面板对照 `Gun/eatGun`、`Equip/adjust`、`Fairy/eatFairy`、组件强化、芯片、捕获补偿、电池产量；只改常量/公式集中点，避免散落。
5. **协议补证**：对 `battleFinish` 胜利投递、`fairySkillPerform` 各 loader、`target_moved_step`、计划模式 NRE 做运行时抓包/反汇编；未定案前保留最小安全响应和开关。
6. **回归测试**：把本轮手工检查固化为脚本：
   - handler 数量/重复/arity；
   - 负数/余额不足的 `Gun/eatGun`、`develop` 族、`Equip/startDevelop`；
   - 电池窗口/上限；
   - 18 张表存在/非空/meta 列数；
   - `tools/_verify_gasha.py`。
7. **L1 保护**：上线前备份 `content/player/l1.json`；评估 `_clear_stale_resume_on_startup` 的 import 副作用，必要时改为显式启动钩子。
8. **未注册端点**：按实机日志优先级补 `Mission/eventDraw`、`Manual/*`、`Index/listTodo` 等，或在服务端标记 `unresolved` 并避免客户端弹错。

## 附录：关键结论一句话

- 代码层：`handlers.py` 从 193 条路由扩到 232 条，五个实施阶段的代码路径均已落地，`py_compile` 与静态端点/数据检查通过。
- 数据层：18 张表已落盘并可读；4 张缺表有回退；5104 meta 与部分列语义仍是推断。
- 验收层：**未启动服务器、未做真机**；战斗结算投递、妖精技能、夜战视野、计划模式、续战、数值平衡均需实机验证，不能称为“45+10 全部通过”。
