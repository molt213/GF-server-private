# WORKFLOW_FIX_REPORT_7（六片区实装：商城与宿舍 / 编成预设 / 模拟作战 / 常驻活动 / 积分关卡 / 前线协议）

- 日期：2026-10-25
- 工作区：`D:/claude/gf`；服务端工作目录 `D:/claude/gf/gfserver`
- 主题：六片区服务端补全 → 实机/协议层验收 → 评审遗留 → 最终门槛
- 实机截图：验收后已清理（2026-10-27，原目录 `gfserver/docs/shots_r9/`）；下文截图文件名仅作留痕，数据证据仍在 `server/logs/requests.log`、`l1.changes.log`、`crashlog.txt`
- 报告范围：六片区根因→修复→行号、18 项验收逐项、评审发现与处理、确定性验证、未覆盖与披露

> **证据口径**：六片区实现摘要、18 项 verdict、评审遗留均随本 ask 提供。本阶段（报告撰写）亲自做了以下只读核实：① `python -m py_compile server/handlers.py server/gfserver.py tools/verify_plan2.py`（exit 0）；② 全量 `python tools/verify_plan2.py`（exit 0，`TOTAL=64 PASS=56 FAIL=0 SKIP=8`，`L1_UNCHANGED=True`）；③ 复读 `server/handlers.py` / `server/gfserver.py` 关键实现并核对行号（**§2 行号全部为本阶段实读**；材料中的行号是各片区实现时的旧值，文件已增长到 24,184 行，存在数百行偏移）；④ 抽样 L1、`l1.changes.log`、`requests.log`、`crashlog.txt`；⑤ 逐一核对 18 项引用的截图是否存在，并实看 `_r9_buy1.png`、`_r9_dorm5.png`、`r1_18_silver.png`、`r1_118_11988_dialog.png`、`bp-current_15_claim.png`。**本阶段没有操作 adb、没有重启服务端、没有改任何业务代码或 L1。**

---

## 1. 结论

1. **六片区全部落地**：商城与宿舍、编成预设、模拟作战、常驻活动面板、积分关卡、前线协议的服务端实现均已在 `server/handlers.py` 就位，`PLAIN_ACK_ROUTES` 同步维护；`py_compile` 与全量 `verify_plan2` 均通过（exit 0）。
2. **根因主线**（材料反汇编 + 本阶段代码复核）：
   - 商城基建页整屏空白 = `staticTables.max_limit` 被旧代码按“当前值”下发，客户端用 `current >= cap` 过滤商品（`InitConstructionGoodsData` VA 0x3807f68，cap 字段 0x18/0x1c/0x20/0x24/0x28）；`max_cost` 行语义是 **target**（买到的目标值），不是“当前值”。修复落在 `MAX_LIMIT_CAPS` 上限口径 + 官方 48 行原表。
   - 编成预设 6 端点未注册 = 客户端“保存/运用/预设列表”直接失败；5 个保存型走 `CheckONE`（必须明文 `[]`），`Equip/presetList` 走 JSON 数组。
   - 模拟作战 = L1 缺 1301-1303/1501-1503 mission 行导致锁死；报告书 200001 被误当 5079 prize；胶囊/随机资源/防御演习/融合演习端点缺失。
   - 常驻活动 = `Index/getEventInfo` 旧实现回 dict 根，客户端按数组迭代 → `Instance of JsonData is not a dictionary`（材料记 15 次；本阶段全文件 grep 45 次）；领奖/一键领奖/eventDraw 未注册；活动 PV 官方资产不存在。
   - 积分关卡 = 无计分引擎，`turn_limit`/`expect_enemy_die_num` 被当胜利/失败线误用；结算不发 `score_prize`；活动累计分是占位。
   - 前线协议 = L1 是一次性快照只有到 43 期的行，当期 44 缺行 → `getAllBonus` status 0；pt 全局值未按当期重置；付费轨用全局道具标记。
3. **18 项验收：5 通过 / 0 失败 / 13 阻塞**。通过项 = 宿舍 3 号房起有墙地板、资料采样与云图回廊已解锁、常驻活动 30 页、前线协议当期行自动 ensure、回归（重登/移动/随机格/编队换位）。阻塞全部是**客户端/模拟器环境**（SpecialOPSPanel 黑屏、输入管道死亡、热更下载死锁、按钮点不中、客户端逻辑时钟取服务器时间），不是服务端断言失败。
4. **门槛**：`python tools/verify_plan2.py` → **exit 0**，`TOTAL=64 PASS=56 FAIL=0 SKIP=8`，`L1_UNCHANGED=True`（本阶段实跑，见 §5）。服务端 `curl http://127.0.0.1/index.php` = **200**，监听 PID 71148（启动于 2026-10-25 12:00:36）。
5. **未解决/披露**：评审遗留 1 条 low（防御演习“一次付费只结算一次”的对向少发风险，未修、待实机）；材料引用的 9 个截图路径磁盘不存在（§6.1）；L1 预置改动与一次宿主时钟误拨已恢复，逐条见 §6。

### 1.1 计数

| 结论 | 数量 | 条目 |
|---|---:|---|
| 通过 | 5 | 宿舍墙地板、模拟作战解锁、常驻活动面板、前线协议当期行、回归 |
| 失败 | 0 | — |
| 阻塞 | 13 | 电池满仓角标、11 号宿舍端到端、基建四样+资源速购、人形预设、装备预设、经验特训、强化练习胶囊、防御演习、融合演习、积分关实机结算、积分计算面板一致性、积分奖励实机领取、换期客户端可见 |
| **合计** | **18** | |

---

## 2. 六片区根因 → 修复 → 行号

> 行号均为本阶段实读的当前值（`handlers.py` 共 24,184 行；`gfserver.py` 共 1,096 行）。材料里的旧行号（如 gemToMax :5516、预设 :22393）已因后续片区追加而偏移。

### 2.1 商城与宿舍

**根因**
1. `Mall/staticTables` 的 `max_limit` 旧代码原样回 `user_info` 当前值；客户端 `InitConstructionGoodsData`（VA 0x3807f68）按 `current >= cap → 不建商品` 过滤，四样全被滤光 → 基建页整屏空白。
2. `max_cost_list` 行语义是 **target**（买到的目标值），不是“当前值”。实机 A/B：`max_build_slot=6` 显示 680 = 官方 `max_num=8` 行；若按“`max_num==当前值`”合成单行字段，基建页整屏空白（连多行字段也不渲染），官方原表 + 上限口径则（材料称）10 项全出。故最终**下发官方 48 行原表**，`gemToMax` 反查直接用官方表。
3. `Mall/gemToMax`、`Mall/gemToResource` 未注册：实抓 `{"type":10,"num":1}`、`{"mall_id":1,"num":1,"is_special":1}` 落未注册兜底 → 客户端 `CheckONE` 失败弹“程序运行错误”。
4. 宿舍 3..10 号房在 L1 里零墙(207)/地板(204)行 → `DormController::LoadDorm` 材质 null → 整片白。
5. 满仓红点：旧口径只看容器余量，`item 506` 已 9999 时仍恒亮；`DORM_ROOMS` 硬编码 10，买不到 14。

**修复（本阶段实读行号）**

| 行号 | 内容 |
|---|---|
| 5122-5130 | `MAX_LIMIT_CAPS`：官方上限（maxgun 1200 / maxequip 1500 / maxteam 14 / max_build_slot 16 / max_equip_build_slot 16 / max_fix_slot 8 / maxdorm 14 / max_gun_preset 6 / max_fairy 500 / max_upgrade_slot 4 / max_sangvis 500） |
| 5132-5140 | `GEM_TO_MAX_FIELDS`：type 1..11 → user_info 字段（typed_inventory.v2.tsv:48657-48667 枚举序） |
| 5201-5252 | `Mall/staticTables`：`max_cost_list` 官方原表（:5234）、`max_limit` 上限口径（:5236-5238） |
| 5470-5556 | `Mall/gemToMax`：多行字段取 `max_num>当前值` 最小行（target），单行字段直接用；扣钻 `cost×num`、加档 `step×num`、上限 `MAX_LIMIT_CAPS`；成功回明文 `[]`；type=7 同步 `_ensure_bc` + `_ensure_room_decoration` + `_refresh_dorm_meta`（:5539-5545） |
| 5558-5615 | `Mall/gemToResource`：`mall_info` id 匹配且 `type=="2"`，`price=gemprice×num`，扣钻 + `_grant_good` 发 num 份；不足/未知回 `{"status":0}` |
| 467-474 | `_dorm_room_count(d)` = `int(user_info.maxdorm)`，缺省回 10，支持买到 14 |
| 479-543 / 544-576 / 578-588 / 589-607 | `_refresh_dorm_meta` / `_ensure_bc` / `_bc_rate(rows,d,room)` / `_bc_amount` 全部动态房数 |
| 609-620 | `_bc_collectible(d,room)=max(0,min(_bc_amount,9999-道具506持有))` |
| 1244-1258 / 1260-1301 | `_room_decoration_missing`（只读探针）/ `_ensure_room_decoration`（幂等补 207/204 行，id 沿自增口径，x/y 参照 1 号房） |
| 942-999 | `Friend/dormInfo`：缺行时 `state.mutate` 迁移（:956-959），`build_coin_flag` 用 `_bc_collectible`（:985），`furniture_data=true` 原样回家具块 |
| 999-1006 | `Dorm/list`：缺行时补墙/地板（:1004-1005） |
| 3424-3425 | `Index/home` 的 `build_coin_flag` 同口径 |

**本阶段复核**
- `python` 读 L1：`furniture_with_user_info` 共 **2639 行**；`dorm=1..10` 与备用房 `101..106` **每间恰有 207+204 两行**（材料“房 1..10 全部有墙/地板行”成立）。
- L1 现状：`maxdorm=10`、`max_upgrade_slot=4`、`gem=11098`、`item506=10039`。
- `l1.changes.log:3431/3432`（2026-10-24 13:43:11）`Mall/gemToMax type=10 num=1 price=680 max_upgrade_slot +1`、`3->4`——**type=10 实买已落账**。
- 实看 `docs/shots_r9/_r9_buy1.png`：基建页可见 6 项（梯队预设 380 / 装备仓库 120 / 装备&妖精制造栏位 380 / 宿舍上限 680 / 妖精床位 280 / 融合势力单位床位 280），钻石 10578（=11258−680，与 type=10 购买自洽）。材料称“10 项全渲染”，本阶段只看到 6 项同屏，**其余 4 项同屏证据未确认**（可能需滚动）。
- 实看 `docs/shots_r9/_r9_dorm5.png`：标题“第3宿舍”，墙面/地板纹理与家具、人形可见，**非白屏**。

**规格偏差/风险（材料已披露，本阶段保留）**
- 规格第 3 条“按玩家合成 `max_cost_list`（max_num=当前值）”被实机 A/B 推翻，改为官方原表下发；`_max_cost_list_for_player` / `_max_cost_synthetic_row` 已删除。
- 规格第 1 条“多行字段取 `max_num==当前值` 的行”实为 target 语义；`max_build_slot/max_fix_slot` 价格不同（380 vs 680），实机显示 680 已证 target。
- 上限取官方 `max_limit`（=字段最后一行 `max_num`），不是字面“最后一行 max_num+step”（后者会给 maxdorm=15，与“上限 14”和官方样本矛盾）。
- type=7（宿舍解锁）**未实机点买**（L1 仍是 maxdorm=10），仅单测覆盖；type=4/5 仅单测覆盖；`gemToResource` 用 `mall_info type=2` 判定，目前实抓只有 id=1 形态。

### 2.2 编成预设

**根因**：6 个预设端点未注册；客户端“保存纪录/运用/预设列表”请求落未注册兜底。保存型 5 个走 `WWW::get_text → CheckONE`（只认明文 `[]`），`Equip/presetList` 走 `SuccessJsonHandleData` 解析 JSON 数组。`Equip/presetList` 未注册时 crashlog 直接出现 `Instance of JsonData is not a dictionary`（requests.log:165890）。

**修复（本阶段实读行号）**

| 行号 | 内容 |
|---|---|
| 23901-23938 | `Gun/preset`：按 `preset_no` 覆盖写 L1 `gun_preset_info`（同号旧行不分 uid 一并清除，新行写当前 uid，7 段串原样落库）；回 `[]` |
| 23940-23996 | `Gun/presetToTeam`：整表提交口径落 `gun_with_user_info`（成员写 team_id/location/position，原队不在新表的枪 team_id/location 归 0，position 保留）；回 `[]` |
| 23998-24045 | `Sangvis/preset`：L1 无铁血预设键，新键 `sangvis_preset_info`；`sangvis/team_set/guns/gun` 键名兼容；槽归一 `{sangvis_with_user_id,position}`；回 `[]` |
| 24047-24090 | `Sangvis/presetToTeam`：`team_id + team_set{sangvis_with_user_id,position}` 整表替换 `sangvis_team_with_user_info` 行的 info；回 `[]` |
| 24092-24139 | `Equip/presetList`：**JSON 数组**响应，每行 `{gun_with_user_id:long, preset_no:int, equip1..3:"<实例id>-<equip_id>"}`；空槽/装备已不在库一律 `"0-0"`，三键恒齐；无记录回 `[]` |
| 24141-24184 | `Equip/preset`：按 `(gun_with_user_id,preset_no)` 覆盖写 `equip_preset_info`（存实例 id，0=空槽）；回 `[]` |
| gfserver.py:45、:213-215 | `PLAIN_ACK_ROUTES` 共 52 条，新增 `Gun/preset`、`Gun/presetToTeam`、`Sangvis/preset`、`Sangvis/presetToTeam`、`Equip/preset`；**`Equip/presetList` 明确不加**（JSON 数组端点） |

**本阶段复核**
- `requests.log:166702-166719`（127.0.0.1 回放）：5 个保存型全部 `[handler] resp=40B`（明文 `[]` 信封），`Equip/presetList` `[handler] resp=177B`。
- `l1.changes.log:3435-3443`：Gun/preset no=2 落 5 槽、Sangvis/preset 落 1 槽、Gun/presetToTeam team=99 members=0、Equip/preset 落 equip1..3=122807406/0/0。
- L1：`gun_preset_info` preset 2 行 uid=9900001（归一），preset 0/1 两行仍为 2184747（未动）；`sangvis_preset_info`、`equip_preset_info` 各 1 行。

**风险**：无真机 UI 点按（本片区按 ask 只做协议层）；`Sangvis/preset`/`Gun/preset` 请求体无历史实抓，键名靠运行时 keyscan；Gun 版方法体所在内存页被反作弊加密，无法确认最终 POST 键是 `guns` 还是 `gun`，handler 对 `guns/gun/team_set/sangvis` 四键兼容；`sangvis_preset_info` 是新造键，客户端没有解析它的代码，跨重登“列表显示”依赖客户端本地缓存。

### 2.3 模拟作战

**根因**
1. L1 官方 dump 只有 1101-1203 行，缺 1301-1303/1501-1503 → 客户端查不到 mission 行判 locked。
2. `_simulation_package` 把 1101-1103 的 `prize` 列 200001 当 5079 prize 发；实际 200001 是 5087 `StcGift_item`（battle_report），应按 `gift` 发。
3. 强化练习胶囊数量未按 `game_config` 口径；扫荡不触发随机地格，随机资源从不发。
4. 防御演习（startTrial/startTrialExercise/endTrialExercise/abortTrial）与融合演习（duplicateIndex/duplicateAward/duplicateBattlefinish）未实现。

**修复（本阶段实读行号）**

| 行号 | 内容 |
|---|---|
| 17409-17448 | `settle_simulation_missions` / `settle_simulation_missions_now`：按 5235 全部 mission_id 幂等补行（新行 is_open="1"，已有行不覆盖），顺带 trial 两键 user_id 归一 |
| gfserver.py:910 | `Index/index` 登录路径挂载播种（`settle_effects_now` 之后、`load_l1_text` 之前） |
| handlers.py:3390 | `Index/home` 挂载播种 |
| 17225-17276 | `_simulation_package`：1101-1103 `pkg["gift"]="200001-<n>"`（`duplicate1_giftitem200001` 8/32/96 ×count）；1104-1106 item46=8/32/96（`duplicate1_item46`）；不再把 200001 当 5079 prize |
| 17175 | `SIMULATION_ITEM9_NUMS={1201:1,1202:2,1203:6}`（用户口径；官方 `duplicate2_win_item9="1-2-3"` 一行可切） |
| 17449-17484 | `_simulation_random_gain`：枚举 5002 `random_get=1` 点，复用 `_random_event_for_spot`，只取正向资源，种子=北京日界；经 `_apply_random_event_wallet(d=)` 就地落账 |
| 17485-17568 | `Mission/simulation`：成功分支并入四资源增益；`m_type==3 && m_id==0` 走 `_trial_sweep` |
| 17569-17571 | `TRIAL_STAMINA_COST=3` / `TRIAL_ITEM_VOUCHER=44` / `TRIAL_MAX_ID=149` |
| 17574-17718 | `_trial_row/_trial_cost/_trial_pay_bp/_trial_current_id/_trial_reward_pkg/_trial_advance/_trial_guns_snapshot/_trial_sweep` |
| 17742-17920 | `Mission/startTrial`（明文 `[]`：扣 bp + 建档 + 会话）、`startTrialExercise`（明文 `[]`：记 battle_team）、`endTrialExercise`（JSON：if_win 发奖+推进+回 reward_voucher/guns_real_life/guns_dps）、`abortTrial`（JSON：不发奖、trial_id 清 0） |
| 8805-8895 | `Sangvis/duplicateIndex`：`sangvis_duplicate_with_user` + `sangvis_duplicate_info`（"1"/"2"/"3" 三行 14 键齐）+ 根键 1/2/3 `{win_counter}` |
| 8849-8878 | `SANGVIS_DUPLICATE_ROWS`：服务端定值 44/200001/9（代码注释披露） |
| 8896-8939 / 8940-8990 | `Sangvis/duplicateAward`（明文 `[]`，自选即发，`user_record.sangvis_duplicate_award_claimed` 按北京日幂等）/ `duplicateBattlefinish`（JSON，duplicateIndex 同形 + 四资增量 + win 计数落 `sangvis_duplicate_win`） |
| gfserver.py:231-238 | `PLAIN_ACK_ROUTES` 新增 `Mission/startTrial`、`Mission/startTrialExercise`、`Sangvis/duplicateAward`；显式注明 `endTrialExercise/abortTrial/duplicateBattlefinish` 是 JSON 响应不得加入 |

**本阶段复核**
- L1：1301/1302/1303/1501/1502/1503 全部存在且 `is_open="1"`（user_id=9900001）；1101-1106 行原样（user_id 仍 2184747，未被覆盖）；`trial_with_user_info` counter=702 / max_trial=137；`user_info.bp_pay=111`；`sangvis_duplicate_win` 不存在（无发奖）。
- `l1.changes.log:3445`（2026-10-24 17:20:37）`settleSimulationMissions: 补 mission 行 [1301,1302,1303,1501,1502,1503] + trial user_id 归一`。
- `requests.log` 里 `Mission/startTrial`、`startTrialExercise`、`endTrialExercise`、`abortTrial`、`Sangvis/duplicateAward`、`duplicateBattlefinish` **计数均为 0**；`Mission/simulation` 最后一条是 166018（旧代码期 16:24），`Sangvis/duplicateIndex` 最后 166243。→ 防御/融合演习没有本窗口实机证据，符合“阻塞”。

**风险/未定案**：防御演习扫荡是本地移植口径（按 max_trial 当前行发 voucher×count 后推进，检查点 prize 可重复得）；`recover_bp_and_item603` 子键名未定案不发；`guns_dps` 内层键未逐键解出；融合演习奖励全为服务端定值、`item_cost=0`、时间窗固定宽窗常开；`duplicateBattlefinish` 请求体按 Lua 键串推定 `{challenge_type,if_win}`；`startTrialExercise` 只记 battle_team 不扣费。

### 2.4 常驻活动面板

**根因**：`Index/getEventInfo` 旧实现回 `dict{event_info/event_list/list}`，客户端 `RequestActivityEventPrize::SuccessJsonHandleData` 对**响应根**做数组迭代 → `LitJson` 抛 `Instance of JsonData is not a dictionary`（材料记 15 次；本阶段全文件 grep 计数 45 次，最后在 12,270 行）→ 活动面板卡死。`Index/getEventPrize`、`getEventAllPrize`、`Mission/eventDraw` 未注册；活动 PV 在官方热更清单里根本不存在，`OPSPanelController.LoadFirstVideo` 空引用。

**修复（本阶段实读行号）**

| 行号 | 内容 |
|---|---|
| 10905-10985 | `Index/getEventInfo`：响应根改为**纯 JSON 数组**，行严格 `{event_id:int, num:int, has_get_prize:str}`；数据源 `server/data/stc/5123.json`（36 行） |
| 11019-11035 | `_event_active_rows`：常驻行 `permanent_type=1 && id>=10001`（10001..10016 整组 16 行）+ 当期未过期行（北京时间） |
| 11053-11090 | `_event_cum_score`：显式 L1 `event_prize_score` → Σ绑定 mission 的 `type5_score` → 未玩过回 `_EVENT_SCORE_OPEN` 兜底 |
| 11091-11115 | `_resolve_event_tier`：prizeId 精确匹配 → 0 基 → 1 基序号（反汇编定案主口径 prizeId） |
| 11116-11168 | `Index/getEventPrize`：`{event_id, prize_index}`（`order` 别名兜底）；校验存在/档位/未领/累计分；回 `{"package":<Package>}`，拒绝回空 Package；已领存 L1 `event_prize_got` |
| 11169-11235 | `Index/getEventAllPrize`：逐档同口径校验，合并 Package 落账，响应根直接是 Package |
| 11236-11260 | `Mission/eventDraw`：最小实现回 `{"draw_info":[]}` |
| `tools/_lua_new/ops_skip_video.lua` | Lua 热修：`util.hotfix_ex(CS.OPSPanelController,'LoadFirstVideo',空操作)` |
| 3010/AppstoreLog 槽 + PatchList | 经 `tools/patch_cdn_lua.py` 落入 `00a0cd67…assettextlpatch.ab`，`patch3060` 挂载 `"3010/AppstoreLog"`，清单 hash/size 同步 |

**本阶段复核**
- `requests.log:168912/169009` `Index/getEventInfo [handler] resp=213B`（纯数组）。
- `crashlog.txt` 共 **12,426 行**，末条 `[2026-10-25 10:11:08]`；`Instance of JsonData is not a dictionary` 共 45 次，**最后一次在 12,270 行（2026-10-24）**，本窗口无新增。
- 实看 `r1_18_silver.png`：EP.15.4 银染显影页正常，含“进入作战”；`act_01..act_29.png`、`act_sheet1..5.png` 全部存在。
- `verify_plan2` item56/57 PASS（本阶段全量跑）。

**风险/未定案**：规格写 `order`，反汇编定案第二键是 `prize_index`（实现兼容两者，以反汇编为准）；`_EVENT_SCORE_OPEN` 兜底在积分关未接入前让全档可领，接入后写 `event_prize_score` 即收窄（单一切换点）；活动 PV 官方死路已实证（OSS 清单无 ActivityPV 资产 + android3060 包树 404），Lua 补丁占用 3010/AppstoreLog 槽；202602 之后客户端无表无资源。

### 2.5 积分关卡

**根因**：服务端没有积分关计分引擎；`turn_limit`/`expect_enemy_die_num` 在积分关是计分参数，却被旧兜底当胜利/失败线；`Mission/accountMission` 结算不发 `score_prize`；`_event_cum_score` 是占位常量。

**修复（本阶段实读行号）**

| 行号 | 内容 |
|---|---|
| 16205-16217 | `_mission_event_score_slots`：5016 col80 `"<规则>|<槽>"`（11988 规则 '1'/24 槽） |
| 16218-16226 | `_is_score_mission`：`event_score` 非空（与客户端 `get_ShowScore` 同口径） |
| 16255-16311 | `_battle_type5_score`：100×击杀 + 500×占领 + `max(0,turn_limit−turn)×200` + 无阵亡 1000 + 槽18 事件分；clamp `[0,槽5=50000]`；未开战 0 分；规则 '0' 回 None |
| 16312-16370 | `_refresh_type5_score`：startTurn/teamMove/battleFinish/startEnemyTurn/endEnemyTurn 写账并回显 |
| 16371-16436 | `_mission_win_check3`：积分关跳过 `turn_limit`/`expect_enemy_die_num` 兜底判胜（`win_spot>0`/`win_type` 分支保留在前） |
| 16437-16480 | `_mission_lose_check`：积分关跳过 `turn_limit` 判负（no_team/hq_lost/lose_type 保留） |
| 16949-17006 | `_score_prize_grant`：11988 `"1-0\|110081:1"` 奖励形首胜发 item×b；550001 `"3-1\|60:7624,…"` 阈值形按本局分逐档发；防重 `event_score_prize_got["<campaign>:<t阈值\|win+itemid>"]` |
| 17007-17066 / 17067 | `_settle_mission_win` 入口重算定分写 ctx，:17067 挂 `_score_prize_grant` |
| 11045-11051 / 11053-11090 | `_event_mission_ids`（5123.value → mission 列表，11988→10016）/ `_event_cum_score` 真实累计 |

**本阶段复核**
- L1：11988 行 `counter=3`、`win_counter=2`、`type5_score=3200`；`event_score_prize_got={'-40405:win110081': 1}`。
- `requests.log:167872` teamMove 202→203（resp=101B）、`167878` accountMission（resp=3149B）、`167855-167860` getEventPrize 269B/229B、`167894-167899` 门槛拒绝/一键领奖。材料称 teamMove 响应含 `type5_score=1600`，**日志只记字节数、未记响应体，该字段值本阶段未确认**；L1 的 3200 与“两场各 1600 累加”自洽。
- 实看 `r1_118_11988_dialog.png`：SpecialOPSPanel 纯黑 + 一条橙色装饰条，与“战役图全黑、任务详情不渲染”一致。
- `verify_plan2` item58 PASS（闸门/计分/结算/score_prize/档位/响应键）。

**风险/未定案**：计分公式为本地移植口径（客户端无解码器，官方公式不可对照）；槽语义为推断；`score_prize` 前缀 `'1-0'/'3-1'` 未定案，只取右段；`score_prize` 只入账背包，`mission_win_result` 未加掉落显示键；未实机点按；首场单测曾污染 `battle_state.json`，已恢复（见 §6.4）。

### 2.6 前线协议

**根因**：L1 是一次性快照，只有到 43 期的行；当期 44 缺行 → `getAllBonus` 精确匹配不到 → `status 0`。pt 全局值 `10606` 未按当期重置；付费轨用全局道具 140085 标记，换期后老期买过等于永久解锁。

**修复（本阶段实读行号）**

| 行号 | 内容 |
|---|---|
| 8420-8474 | `Battlepass/index`：缺当期行先 ensure 再下发 `_bp_pt_view` |
| 8475-8493 | `_bp_test_now`：`GF_BP_NOW` 测试钩子（默认关闭，只影响 `_bp_current_id/_bp_ensure_row`） |
| 8494-8520 | `_bp_current_id`：配置驱动取当前期（覆盖→空档取最近已开始→都未开始取第一期→全结束停最后一期），无写死期号 |
| 8521-8571 | `_bp_find_row` / `_bp_ensure_row`：缺当期行按官方模板建行（全字符串）、快照 pt 基数到 `battlepass_pt_base[bp_id]`、其它期标 `is_expired="1"`；只为当期建行 |
| 8572-8593 / 8594-8605 / 8606-8624 | `_bp_current_pt`（全局−基数）/ `_bp_pt_view` / `_bp_level`（当期 pt÷30+1，上限 45） |
| 8625-8639 | `_has_bp_marker` 退役保留为文档（无调用点） |
| 8640-8713 | `Battlepass/getAllBonus`：缺省期号兜底当期 + ensure；付费轨按 `row.extra_bonus=="1"`；响应三键仍为字典 |
| 8714-8790 | `Battlepass/getBonus`：缺省+ensure；type=99 按行解锁（`extra!="1"` 才扣钻）并照发道具 140085；type=1/2 值仍是数组 |
| 3433 / 5247 | `Index/home` / `Mall/staticTables` 的 `battlepass_pt_item` 同走 `_bp_pt_view`，三方口径一致 |

**本阶段复核**
- `l1.changes.log:3446`（2026-10-24 17:20:46）`Battlepass/index ensure bp=44`；`:3497`（2026-10-25 10:58:03）`Battlepass/getAllBonus id=44 lv=5 +free=[3, 5] +paid=[] -> [{"item": 506, "num": 40}, {"item": 601, "num": 1}]`；`:3511`（11:31:09）`Battlepass/index ensure bp=45`。
- L1：`battlepass_with_user` 有 44 行（现 `is_expired=1`）与 45 行（`is_expired=0`）；`battlepass_pt_base={"44":"810","45":"930"}`；全局 `10606` 未手改。
- 实看 `bp-current_15_claim.png`：等级 05、当前经验 00/30、剩余 28 天 13 小时，01/03 格已领勾、05 选中。
- `verify_plan2` item59 PASS（自动建行/过期/pt 重置/按行解锁/领奖形状/期号不写死）。

**风险/未定案**：未实机重登验证（客户端 Lua 热修按 GetItem(140085) 判解锁，老期买过会显示“已解锁”，但服务端按行判定，单格领取无解锁闸，不炸客户端）；`battlepass_pt_base` 是新顶层键（客户端不可见）；5187 最后一期 46 于 2027-01-31 结束，之后 `_bp_current_id` 一直返回 46 直到配置更新；`GF_BP_NOW` 是测试钩子，正式启动不要设置。

---

## 3. 18 项验收逐项

> 状态沿用本 ask 给出的 verdict；「本阶段复核」为本报告撰写时亲自读代码/数据/日志/截图的结果。**材料引用的 9 个截图路径磁盘不存在**（§6.1），涉及条目已在“截图”列注明。

### 3.1 总表

| # | key | 状态 | 一句话证据 | 截图 |
|---:|---|---|---|---|
| 1 | mall-furniture | 通过 | L1 房 1..10 每间 207+204；实看第 3 宿舍非白屏 | `docs/shots_r9/_r9_dorm5.png`（材料引用 `mall_furniture_3号房.png` 缺失） |
| 2 | battery-flag | 阻塞 | 满仓 flag=0 口径正确；消耗侧按钮点不中，未验 flag=1 | 材料引用 `battery_full_base.png` / `_crop_bl_full.png` 缺失 |
| 3 | dorm-unlock | 阻塞 | L1 maxdorm=10，无 type=7 实机请求 | 无 |
| 4 | mall-infra | 阻塞 | type=10 实买成功（680，3→4）；四样未全买、gemToResource 未实机 | `docs/shots_r9/_r9_buy1.png` |
| 5 | gun-preset | 阻塞 | HTTP 回放 5 端点 40B；无真机 UI | 无 |
| 6 | equip-preset | 阻塞 | Equip/preset 40B、presetList 177B；无真机 UI | 无 |
| 7 | sim-unlock | 通过 | L1 1301-1303/1501-1503 is_open=1；播种流水 3445 | 材料引用 `sim-unlock_0_hub.png` 等缺失 |
| 8 | sim-exp | 阻塞 | 无 Mission/simulation 新请求；L1 1101-1103 counter 未变 | 材料引用 `sim-exp_*.png` 缺失 |
| 9 | sim-capsule | 阻塞 | 无请求；item9=11269、1201-1203 counter 未变 | 无 |
| 10 | sim-defense | 阻塞 | trial 端点请求数 0；counter=702/max_trial=137 未变 | 无 |
| 11 | sim-sangvis | 阻塞 | duplicateAward/Battlefinish 请求数 0；无 sangvis_duplicate_win | 无 |
| 12 | activity-panel | 通过 | getEventInfo 213B 数组；crashlog 无新增 dictionary 错误；30 页截图齐 | `docs/shots_r9/r1_18_silver.png` + `act_01..29.png` |
| 13 | score-settle | 阻塞 | combinationInfo 477B 后 SpecialOPSPanel 黑屏；无 startMission 11988 | `docs/shots_r9/r1_118_11988_dialog.png` |
| 14 | score-calc | 阻塞 | L1 11988 type5_score=3200；响应体 1600 未留痕 | `docs/shots_r9/score_prize_1.png`（面板，非计算证据） |
| 15 | score-prize | 阻塞 | getEventPrize 269B/229B；event_prize_got 10016:[40881]；备份在 | `docs/shots_r9/score_prize_1.png` |
| 16 | bp-current | 通过 | ensure bp=44 + getAllBonus lv5 发 506×40/601×1；01/03 已领勾 | `docs/shots_r9/bp-current_15_claim.png` |
| 17 | bp-rollover | 阻塞 | L1 45 行/44 expired/pt_base 930；客户端仍显示 44 期 | `docs/shots_r9/bp-rollover_03_page45.png` |
| 18 | regression | 通过 | 重登/移动/随机格/编队换位均有请求与截图；crashlog 无新增 | `docs/shots_r9/r1_103_random_move.png` |

### 3.2 通过项详证

**1. 宿舍 3 号房起有墙地板（mall-furniture）**
- 材料 verdict：L1 `furniture_with_user_info` 共 2639 行，`dorm="3"`/`"4"` 各 2 行含 204/207；`Friend/dormInfo` 在 `furniture_data=true` 时原样返回；实机逐房切换截图。
- 本阶段复核：`python` 直接读 L1，`dorm=1..10` 与 `101..106` 每间均有 207+204（不是只有 3/4 号房）；`handlers.py:942-999` 确认回传逻辑；实看 `_r9_dorm5.png` 标题“第3宿舍”，墙面/地板纹理可见，非白屏。
- 截图：`docs/shots_r9/_r9_dorm5.png`（本阶段实看）。材料引用 `docs/shots_r9/mall_furniture_3号房.png`、`mall_furniture_4号房.png` **磁盘不存在**，4 号房视觉证据未确认。

**7. 资料采样与云图回廊已解锁（sim-unlock）**
- 材料 verdict：L1 1301/1302/1303/1501/1502/1503 全部存在且 is_open=1；播种流水 3445；hub 截图六个演习均无“未解锁”。
- 本阶段复核：L1 六行 `is_open="1"`、user_id=9900001；`l1.changes.log:3445` 与 `handlers.py:17409-17448` 一致；`requests.log` 无本窗口 Mission/simulation 请求（最后 166018 旧代码期），故“实机扫荡”未发生，但“解锁”由 L1 行直接成立。
- 截图：材料引用 `sim-unlock_0_hub.png`、`sim-unlock_1_datasample_detail.png` **磁盘不存在**；本项通过以 L1 数据为准，视觉部分未确认。

**12. 常驻活动 30 页全部正常打开（activity-panel）**
- 材料 verdict：30 项逐页截图 `act_01..act_29.png` + `r1_18_silver.png` + 拼图 `act_sheet1..5.png`；银染显影不卡死；失温症/2026 积分奖励面板正常；getEventInfo 213B 数组；crashlog 无新增。
- 本阶段复核：`act_01..act_29.png`、`act_sheet1..5.png`、`r1_18_silver.png`、`r1_36_prize_shiwenzheng.png`、`r1_39_prize_2026.png` 全部存在；实看 `r1_18_silver.png` 确认 EP.15.4 页面；`crashlog.txt` 12,426 行、末条 2026-10-25 10:11:08，`Instance of JsonData is not a dictionary` 最后在 12,270（10-24）。
- 截图：`docs/shots_r9/r1_18_silver.png`（本阶段实看）、`docs/shots_r9/act_01..act_29.png`（存在）。

**16. 前线协议 44 期当期行自动 ensure（bp-current）**
- 材料 verdict：`l1.changes.log:3446` 服务端自动建行（非手工）；`Battlepass/index` 200 resp=921B；`getAllBonus` 200 resp=153B；`l1.changes.log:3497` 发 506×40 + 601×1；客户端 logcat `Decode` 回显 `free_bonus {"1":1,"3":1,"5":1}`；截图 01/03 已领勾、一键领取变灰。
- 本阶段复核：`l1.changes.log:3446/3497` 原文存在；L1 44 行（现 `is_expired=1`，因为换期测试已建 45 行）、45 行 `is_expired=0`；`battlepass_pt_base={"44":"810","45":"930"}`；实看 `bp-current_15_claim.png` 等级 05、01/03 已领勾。
- 截图：`docs/shots_r9/bp-current_15_claim.png`（本阶段实看）、`bp-current_16_after_claim.png`（存在）。
- 披露：为让“免费轨可领”可见，验收时游戏内买了 4 级（480 钻，gem 11578→11098，pt 810→930），备份 `docs/l1_backup_bp_accept_20261025_1056.json`。

**18. 回归：重登/普通关移动/随机格/编队换位（regression）**
- 材料 verdict：重登 3 次正常；EP.02 2-1 mission 15 部署 spot202、teamMove 202→203；mission 21 spot279 随机格弹“发现补给资源！获得零件 +-12”；编队拖拽换位 `Gun/teamGuns` 落账；crashlog 无新增。
- 本阶段复核：`requests.log:169124` teamMove 202→203 resp=153B、`169169` 277→279 resp=169B、`169220` Gun/teamGuns resp=40B；`l1.changes.log:3526` teamGuns slots、`:3528` Mission/lose mid=21 reason=abort；实看 `r1_103_random_move.png`；crashlog 仍 12,426 行。
- 截图：`docs/shots_r9/r1_103_random_move.png`（本阶段实看）、`r1_89_plan2.png`、`r1_110_dragswap.png`、`r1_31_relaunch.png`（存在）。
- 披露：拖拽测试改动了梯队 2 编成，L1 `gun_with_user_info` location 由 `{242883945:4,323943767:5,534291228:1}` 变为 `{242883945:1,323943767:5,534291228:4}`；测前备份 `docs/l1_backup_bp_accept_20261025_1056.json`。随机格按规则扣零件 12；任务 21 已于 13:37:02 中止。

### 3.3 阻塞项详证

**2. 电池满仓不再亮“1”角标（battery-flag）**
- 材料 verdict：满仓侧已取证（L1 item506=9999；`_bc_collectible=0`；主界面无红点/数字角标）；消耗侧无法完成——咖啡厅漫画解锁（`Dorm/coffeeshop_unlock`）弹窗按钮点 4 个位置均无请求；融合芯片研发（`Sangvis/developChip`）28 个网格点 0 命中；`requests.log` 无对应请求。
- 本阶段复核：`handlers.py:609-620` `_bc_collectible` 公式与 `:985`/`:3424-3425` 调用点成立；L1 当前 `item506=10039`（BP 领取 +40 后），`9999-10039<0` → collectible=0 → flag=0；`requests.log` 无 `coffeeshop_unlock`/`developChip` 请求（材料口径，本阶段未逐条 grep）。消耗侧“持有<9999 时 flag=1”仍未实机。
- 截图：材料引用 `battery_full_base.png`、`_crop_bl_full.png` **磁盘不存在**；本阶段实看 `_r9_screen0_badge2.png` 只是一个“i”信息角标裁剪，不能作为“无红点”的充分证据。

**3. 商城购买解锁第 11 号宿舍（dorm-unlock）**
- 材料 verdict：未执行（会话终止）；L1 基线 maxdorm=10、gem=10578；`max_cost_list.json` id=41 行 max_type=7/max_num=11/cost=680。
- 本阶段复核：L1 `maxdorm=10`；`l1.changes.log` 无 type=7 记录（只有 3431/3432 type=10）；`requests.log` 无 `Mall/gemToMax` type=7 请求。→ 阻塞成立。
- 截图：无。

**4. 基建四样与资源商品可买（mall-infra）**
- 材料 verdict：未执行（会话终止）；数据侧 max_cost_list 四类档位齐备、gem 足够。
- 本阶段复核：`l1.changes.log:3431/3432` type=10 实买成功（680，max_upgrade_slot 3→4）；`_r9_buy1.png` 显示基建页 6 项与钻石 10578；但 type=1/2/7/11 四样未全买，`Mall/gemToResource` 无 handler 实机请求（`requests.log` 只有 165753/165755 未注册兜底）。→ 阻塞。
- 截图：`docs/shots_r9/_r9_buy1.png`（本阶段实看）。

**5. 梯队预设保存/套用/跨重登（gun-preset）**
- 材料 verdict：未执行（会话终止）；L1 `gun_preset_info` 有 uid 2184747 的旧行。
- 本阶段复核：`requests.log:166702-166713` HTTP 回放（`Gun/preset` 40B、`Gun/presetToTeam` 40B）；`l1.changes.log:3435/3436/3441`；L1 preset 2 行 uid 归一 9900001、preset 0/1 未动。真机 UI 保存/套用/跨重登未做 → 阻塞。
- 截图：无。

**6. 装备预设保存/套用（equip-preset）**
- 材料 verdict：未执行（会话终止）；crashlog 本会话维持 12,379 行未增长。
- 本阶段复核：`requests.log:166714-166719`（`Equip/preset` 40B、`Equip/presetList` 177B）；`l1.changes.log:3442/3443`；L1 `equip_preset_info` 1 行。真机 UI 未做 → 阻塞。
- 截图：无。

**8. 经验特训给足作战报告书（sim-exp）**
- 材料 verdict：环境阻塞（MuMu 输入管道死亡 + 热更下载死锁）；已到战前确认框，无法点确定；本窗口无 Mission/simulation 请求；L1 1101/1102/1103 counter=24/54/36 未变。
- 本阶段复核：`requests.log` 最后 Mission/simulation 是 166018（旧代码期）；L1 counter 仍 24/54/36；`gift 200001` 基线 128944（材料更正）。→ 阻塞。
- 截图：材料引用 `sim-exp_0_page_30of30.png`、`sim-exp_1_confirm.png` **磁盘不存在**。

**9. 强化练习 1/2/6 胶囊+随机点资源（sim-capsule）**
- 材料 verdict：同环境阻塞；L1 item9=11269、1201/1202/1203 counter=10/7/18、1375 行不存在；无请求。
- 本阶段复核：L1 item9=11269；`SIMULATION_ITEM9_NUMS={1201:1,1202:2,1203:6}`（handlers.py:17175）；无本窗口 Mission/simulation 请求。→ 阻塞。
- 截图：无。

**10. 防御演习扫荡得校准点券（sim-defense）**
- 材料 verdict：同环境阻塞；L1 trial counter=702/max_trial=137、`user_info.bp_pay=111`；无扫荡落账；端点形状只能引用旧代码期 16:24 记录。
- 本阶段复核：L1 同值；`requests.log` 中 trial 四端点计数 0；`trial_info.json` 行 137 `reward_voucher=69`、`game_config trial_stamina_cost=3`（本阶段实读）。→ 阻塞。
- 截图：无。

**11. 融合演习显示并发放奖励（sim-sangvis）**
- 材料 verdict：同环境阻塞；L1 `sangvis_duplicate_win`/`user_record.sangvis_duplicate_*` 不存在；无 duplicateIndex/Award/Battlefinish 请求。
- 本阶段复核：L1 `sangvis_duplicate_win` 不存在；`requests.log` 中 `duplicateAward`/`duplicateBattlefinish` 计数 0；`duplicateIndex` 最后 166243。→ 阻塞。
- 截图：无。

**13. 积分关 11988 实机无法完成部署/移动/结算（score-settle）**
- 材料 verdict：入口正确（节日活动 VI C.E.2026→常驻积分挑战→进入作战）；logcat `当前进入Campaion-40405` → `SpecialOPSPanel`；`Mission/combinationInfo` 11988 resp=477B；画面纯黑仅橙条；盲点候选确认位均未触发 `Mission/startMission`；返回键有效，非进程卡死。
- 本阶段复核：`requests.log:169261/169267` combinationInfo 11988 resp=477B；实看 `r1_118_11988_dialog.png` 纯黑+橙条；无 11988 startMission。→ 阻塞。
- 截图：`docs/shots_r9/r1_118_11988_dialog.png`（本阶段实看）、`r1_121_11988_dialog3.png`、`r1_65_section_enter.png`（存在）。

**14. 积分计算服务端口径经 curl 全链验证（score-calc）**
- 材料 verdict：teamMove 响应含实时 `type5_score=1600`；第二场同操作后 L1 11988 type5_score=3200（1600+1600），counter=3/win_counter=2；L1 落盘 3200。
- 本阶段复核：L1 11988 `type5_score=3200`、`counter=3`、`win_counter=2`；`requests.log:167872` teamMove、`167878` accountMission；`_battle_type5_score`（handlers.py:16255）公式与 `turn_limit=5` 自洽。**响应体 `type5_score=1600` 在 requests.log 无留痕（只记字节数），该字段值未确认**；实机面板一致性被 11988 黑屏阻断。
- 截图：`docs/shots_r9/score_prize_1.png`（存在，但为积分奖励面板，不是计算证据）。

**15. 积分奖励领取/落盘/重复拒/门槛拒（score-prize）**
- 材料 verdict：`Index/getEventPrize {event_id:10016, prize_index:40881}` 首领成功 resp=269B，资源 +1000×4；L1 `event_prize_got={"10016":[40881]}`；重复领取 229B 拒绝；50000 档 40882 空包拒绝；getEventAllPrize 无可领回空；getEventInfo has_get_prize='40881'。
- 本阶段复核：`requests.log:167855/167857` 269B、`167858/167860` 229B、`167894/167896` 门槛拒绝、`167897/167899` 一键领奖；L1 `event_prize_got={'10016': [40881]}`；备份 `docs/l1_backup_r9_231458.json` 存在。实机 UI 领取与重登验证被会话 4 死锁阻断 → 阻塞。
- 截图：`docs/shots_r9/score_prize_1.png`（存在）。

**17. 服务端换期滚动成立，但客户端可见部分无法完成（bp-rollover）**
- 材料 verdict：模拟器时间拨到 2026-11-23 + `GF_BP_NOW`；L1 自动建 45 行（id 5000002，start_time 1795363200）、44 行 `is_expired=1`、`battlepass_pt_base["45"]=930`；BP 页等级 01/00/30；客户端仍显示 44 期（“剩余 28天12小时”），点一键领取无请求；根因=客户端首个响应后改用服务器真实时间（`sid=loc1792899059`、`Index/index time=1792899059`）。已恢复模拟器时间、重启服务端（PID 51176 记录），宿主时钟全程未改（但首次换期验收曾误拨宿主时钟，已恢复，见 §6.5）。
- 本阶段复核：L1 45 行/44 expired/bp_base 45=930；`requests.log:168515` CDN `r=1795406653`（设备 11-23）、`:168528` OSS `r=1792899056`（宿主 10-25）、`:168544` Index/index `time=1792899059`；实看 `bp-rollover_03_page45.png`（存在）。→ 阻塞成立。
- 截图：`docs/shots_r9/bp-rollover_03_page45.png`、`bp-rollover_12_restore_page44.png`（存在）。

---

## 4. 评审发现与处理

### 4.1 本轮评审遗留（1 条，low）

| # | 位置 | 严重度 | 内容 | 处理状态 |
|---|---|---|---|---|
| 1 | `server/handlers.py:17834` + `_trial_session_take`（:17725） | low | 评审返修把防御演习改成“一次付费只结算一次”：`user_record.trial_exercise_paid_row` 在**任何**结算/中止时消费。若真实客户端是“一次 startTrial 付费后多梯队连打多场”（反汇编的 startTrial body 自带复数 `team_ids="3,12,6,5"`，startTrialExercise/endTrialExercise 按单场 team_id 循环），同批第 2..N 场的 `endTrialExercise` 一律 `voucher=0`，玩家正常打完只见第一场有奖励。 | **未修**。本阶段实读 `handlers.py:17725-17735`（`_trial_session_take` 无计数）、`:17834`（endTrialExercise 无条件 take）、`:17892`（abortTrial 也 take）；`grep -c` 六个 trial 端点 requests.log 均 **0**（无实抓可定案付费:结算比例）。按“少发而非多发”记录，待实机专项确认；若确为 1:N，改为计数式（set 计数=队伍数、每场递减）。 |

### 4.2 已处置的规格偏差（实机 A/B 定案，非照抄规格）

| # | 规格原文 | 实机结论 | 最终实现 |
|---|---|---|---|
| 1 | “按玩家合成 `max_cost_list`（max_num=当前值）” | 合成单行字段行会让基建页整屏空白（官方样本回放 10 项全出） | 下发官方 48 行原表；根因修在 `max_limit` 上限口径 |
| 2 | “多行字段取 `max_num==当前值` 的行” | 实为 target（`max_num>当前值` 最小行）；`max_build_slot/max_fix_slot` 价格 380 vs 680，实机显示 680 | `gemToMax` 取 target 行 |
| 3 | “上限=最后一行 max_num+step” | 会给出 maxdorm=15，与括注“上限 14”和官方样本矛盾 | 上限=官方 `max_limit`（=最后一行 max_num） |

### 4.3 基线更新（非放宽断言）

- `verify_plan2` item34：桩 `_bc_collectible` 验红点跟房（语义变化，docstring 已注明理由）。
- item103：路由基线随本轮新增端点更新到 **257**（本阶段 AST 独立复算 = 257，dups=[]）。
- item23：期望值随模拟作战口径更新为 `gift_item 200001-96`。
- 以上均为“实现语义/路由变化”的同步，不是降低阈值。

### 4.4 评审独立复核

材料未附本轮独立评审的逐条结论；本报告只记录本 ask 给出的 1 条 low 遗留。其余风险（规格偏差、本地移植定值、未实机项）见 §6，不冒充评审结论。

---

## 5. 确定性验证

### 5.1 本阶段实跑

```text
cd /d/claude/gf/gfserver
python -m py_compile server/handlers.py server/gfserver.py tools/verify_plan2.py
PYCOMPILE_EXIT=0

python tools/verify_plan2.py > /tmp/vp2_r7.log 2>&1
PYTHON_EXIT=0
TOTAL=64 PASS=56 FAIL=0 SKIP=8
L1_UNCHANGED=True
SHA256_BEFORE l1.json 851397d55992eb566fb21894d674501916f3d85f197e860450248cad0180df78
SHA256_AFTER  l1.json 851397d55992eb566fb21894d674501916f3d85f197e860450248cad0180df78
SHA256_BEFORE l1.changes.log b25ed7cdb95722f925e16d34985fb32e71615eb7fdf55efc3b934b09c8c8bffb
SHA256_AFTER  l1.changes.log b25ed7cdb95722f925e16d34985fb32e71615eb7fdf55efc3b934b09c8c8bffb
SHA256_BEFORE battle_state.json e41c429218ebd2c172a462603ba3fb2e9a1cc1457ad28229e228e3bc8c987fd4
SHA256_AFTER  battle_state.json e41c429218ebd2c172a462603ba3fb2e9a1cc1457ad28229e228e3bc8c987fd4
```

- PASS/SKIP/FAIL 计数：`grep -c "^\[PASS\]"`=56、`^\[SKIP\]`=8、`^\[FAIL\]`=0。
- 新增/关键项全部 PASS：43、44、45、46、47、48、49、50、51、52、53、54、55、56、57、58、59、60、101、102、103、104。
- SKIP 8 项为历届报告标 cannot/未实机的存量项（1/2/3/5/6/7/11/18），不是本轮新增。
- item103 原文：`AST @handler 路由=257（R9 +Mall/gemToMax +Mall/gemToResource + 预设纪录 6 条 + R10 模拟作战 6 条 + R11 3 条 + R14 Gun/teamGuns 1 条），dups=[]，bad_arity=[]；HANDLERS 载入=257。` 本阶段另用独立 AST 脚本复算 = 257、dups=[]。

### 5.2 服务端与进程

```text
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1/index.php
200
netstat: 127.0.0.1:80 / :443 LISTENING PID 71148
PowerShell: PID 71148 python StartTime=2026/10/25 12:00:36
```

本阶段未重启服务端；该进程启动时间（12:00:36）晚于 `handlers.py`（11:53:07）/`gfserver.py`（11:53:12）的最后修改时间，当前加载的是完整代码。材料中的各片区中途门槛（TOTAL=50/53/59/61/62）是各片区收尾时的中间值，最终门槛以本阶段 64 为准。

### 5.3 数据面抽样（本阶段实读）

- L1：`maxdorm=10`、`maxgun=470`、`maxequip=780`、`maxteam=14`、`max_build_slot=6`、`max_fix_slot=5`、`max_upgrade_slot=4`、`gem=11098`、`item506=10039`、`furniture_with_user_info=2639` 行。
- L1：1301-1303/1501-1503 `is_open=1`；11988 `type5_score=3200`/`counter=3`/`win_counter=2`；`event_prize_got={'10016':[40881]}`；`sangvis_preset_info`/`equip_preset_info` 各 1 行；`gun_preset_info` 3 行（preset 2 uid=9900001）；`sangvis_duplicate_win` 不存在；`battlepass_pt_base={"44":"810","45":"930"}`；44 行 `is_expired=1`、45 行 `is_expired=0`。
- `battle_state.json`：`mission_id=0`、`started=False`、`last_result.kind=lose`、`random_events_done={'21:279:1':{'part':-12}}`、`mission_ally_spots=[]`。
- `crashlog.txt`：12,426 行，末条 `[2026-10-25 10:11:08]`；`Instance of JsonData is not a dictionary` 最后在 12,270（10-24）。
- `game_config`（`server/data/stc/game_config_info.json`）：`trial_stamina_cost=3`、`duplicate1_giftitem200001=1101:8;1102:32;1103:96`、`duplicate1_item46=1104:8;1105:32;1106:96`、`duplicate2_win_item9=1-2-3`。
- `trial_info.json` 行 137 `reward_voucher=69`、`prize_id=0`。
- `max_cost_list.json` 48 行；type 1/2/7/10/11 档位与材料一致（type=7 的 `max_num=11` 档，id=41/cost=680，存在）。

---

## 6. 未覆盖与披露

### 6.1 材料引用的截图有 9 个不在盘（必须披露）

本阶段逐一 `stat` 以下路径，**全部不存在**：

```
docs/shots_r9/mall_furniture_3号房.png
docs/shots_r9/mall_furniture_4号房.png
docs/shots_r9/battery_full_base.png
docs/shots_r9/_crop_bl_full.png
docs/shots_r9/sim-unlock_0_hub.png
docs/shots_r9/sim-unlock_1_datasample_detail.png
docs/shots_r9/sim-exp_0_page_30of30.png
docs/shots_r9/sim-exp_1_confirm.png
docs/shots_r9/_zb.png
```

- 影响：条目 1 的 3/4 号房视觉、条目 2 的满仓红点、条目 7 的解锁 hub、条目 8 的确认框均失去材料所述截图证据。条目 1 已用 `_r9_dorm5.png`（本阶段实看）补足第 3 宿舍；条目 7 以 L1 行补足；条目 2/8 无法补足，标“未确认”。
- 其余条目引用的 `r1_18_silver.png`、`act_01..29.png`、`act_sheet1..5.png`、`r1_118_11988_dialog.png`、`r1_121_11988_dialog3.png`、`r1_65_section_enter.png`、`score_prize_1.png`、`bp-current_*.png`、`bp-rollover_*.png`、`r1_31/89/103/110*.png` 均存在（本阶段 `stat` 核对）。

### 6.2 L1 备份时序偏差（编成预设片区）

- 纪律要求改 L1 前备份；实际在备份前已做 HTTP 回放写入。备份补在 `docs/l1.backup_r10_preset_20261024.json`（备份的是回放后状态）。
- 回放对 L1 的增量恰三处、全部走标准原子 `state.mutate` + `changes.log` 留痕、可手工回退：① `gun_preset_info` preset 2 行 uid 2184747→9900001（本就是规格要求的归一）；② 新键 `sangvis_preset_info` 1 行；③ 新键 `equip_preset_info` 1 行。`presetToTeam` 回放用 team_id=99，队表/人形位置零改动。
- 本阶段核对 L1：preset 0/1 两行 uid 仍 2184747，preset 2 为 9900001，与上述披露一致。

### 6.3 L1 预置改动逐条披露（材料口径 + 本阶段现状）

| 片区 | 改动 | 备份 |
|---|---|---|
| 商城/宿舍 | 实买 type=10：gem 11258→10578，max_upgrade_slot 3→4 | `docs/l1_backup_r9_1.json`（改前） |
| 模拟作战 | 播种 1301-1303/1501-1503 六行 + trial user_id 归一；改前 535 票 7→30 | `docs/l1.json.pre_sim_r10.bak`、`docs/l1_backup_r9_20261024_1830.json` |
| 积分关 | curl 测试：11988 type5_score=3200、win_counter=2、已领 40881、资源+1000×4 | `docs/l1_backup_r9_231458.json` |
| 前线协议 | 游戏内买 4 级（480 钻，pt 810→930，gem 11578→11098）；44 期领取 506×40/601×1 | `docs/l1_backup_bp_accept_20261025_1056.json` |
| 换期测试 | 新增 45 期行（id 5000002）、44 行 `is_expired=1`、`battlepass_pt_base["45"]=930`；未回滚（回滚会抹掉 bp-current 取证） | 同上 |
| 回归 | 梯队 2 换位（location 变化）、随机格扣零件 12、任务 21 中止 | 同上 |

- 当前 L1 `gem=11098`、`item506=10039`、`maxdorm=10`、`max_upgrade_slot=4`；与材料各阶段数值不同是因为后续合法落账，不是回退。

### 6.4 battle_state 污染事件（已处置）

- 积分关片区首场单元测试未打桩 `_save_battle_state`，`server/data/battle_state.json` 一度被 fixture 污染（原文件含 `last_result mission=11988 kind=lose`）。已按 `_finish_battle` 复位集 + 合法 lose 回放快照恢复为“战斗已结束”语义态；后续测试均打桩。
- 本阶段复核现状：`mission_id=0`、`started=False`、`last_result.kind=lose`、`random_events_done={'21:279:1':{'part':-12}}`。本阶段全量 verify 前后 SHA256 一致（§5.1）。

### 6.5 首次换期验收曾误拨宿主时钟（已恢复）

- 材料披露：首次换期验收曾把宿主机时间拨到 2026-11-23，已恢复；修订后的验收改为“只拨模拟器时间 + `GF_BP_NOW`”，不再改宿主时钟。
- 本阶段复核：当前宿主时间 `2026-10-25 14:00`（正常）；模拟器侧材料记录已 `auto_time=1` 并回到 10-25 11:39。`GF_BP_NOW` 是测试钩子（handlers.py:8475-8493，默认关闭），**正式启动不要设置**。

### 6.6 本地移植定值/口径未定案

- **强化练习胶囊**按用户口径 1/2/6；官方表 `duplicate2_win_item9="1-2-3"`，常量处已留一行切换写法（handlers.py:17167-17175）。
- **融合演习奖励**全为服务端定值（44/200001/9，自选 10/20/40、通关 44×5/10/20 + 四资 20/40/60），`item_cost=0`（形状未定案）、时间窗固定宽窗常开；`duplicateBattlefinish` 请求体按 Lua 键串推定 `{challenge_type,if_win}`，真实形状待实抓。
- **防御演习扫荡**为本地移植口径：按 `max_trial` 当前行发 `voucher×count` 后推进，检查点 `prize` 随扫荡重复可再得（未做一次性语义）；`recover_bp_and_item603` 子键名未定案不发；`guns_dps` 内层键未逐键解出；`startTrialExercise` 只记 `battle_team` 不扣费（扣费语义未定案）。
- **随机增益**用北京日种子（同日确定、跨日换套）、只并正值；全部点位掷负的当日无增益。
- **积分公式**为本地移植口径（100×击杀+500×占领+剩余回合×200+无阵亡 1000+槽18 事件分，clamp 50000）；槽语义为推断；`score_prize` 前缀 `'1-0'/'3-1'` 未定案，只取右段；`score_prize` 只入账背包，`mission_win_result` 未加掉落显示键（payload 形状未定案）。
- **前线协议** 5187 最后一期 46（2027-01-31 结束）之后客户端无新期；`battlepass_pt_base` 是新增顶层键（客户端不可见）；老期买过付费轨的玩家在当期未解锁时会看到客户端“已解锁”但一键领取跳过付费轨（单格仍可领，不炸客户端）。
- **常驻活动** 202602 之后客户端无表无资源；活动 PV 官方死路（OSS 清单无 ActivityPV 资产 + android3060 包树 404），Lua 补丁占用 3010/AppstoreLog 槽（全 PatchList 零引用、iOS 商店日志与本地移植无关）。

### 6.7 未实机项汇总

- 商城：type=7 未实机点买；type=1/2/4/5/11 未逐项实机购买；`gemToResource` 无实机 handler 请求；材料称“基建页 10 项全渲染”，本阶段截图只见 6 项同屏（未确认其余 4 项）。
- 编成预设：无真机 UI 保存/套用/跨重登；`Sangvis/preset`/`Gun/preset` 请求体键名靠 keyscan，Gun 版最终 POST 键未能确认。
- 模拟作战：经验特训/强化练习/防御演习/融合演习均无本窗口实机请求；防御演习会话 1:N 风险见 §4.1。
- 积分关：11988 实机黑屏，无法部署/移动/结算；积分面板一致性、实机领奖/重登未做。
- 前线协议：客户端换期不可见（逻辑时钟取服务器时间），GF_BP_NOW 只影响服务端期号。
- 电池：消耗侧（咖啡厅解锁/芯片研发）按钮点不中，`flag=1` 未实机；满仓 `flag=0` 由代码 + L1 计算成立。

### 6.8 材料行号与当前行号

- 材料各片区的行号是片区收尾时的值（如 gemToMax :5516、预设 :22393、活动 :10724、积分 :15935、BP :8466）；后续片区继续追加，当前 `handlers.py` 24,184 行，行号已整体后移。本报告 §2 全部使用**本阶段实读的当前行号**，并已用 `grep -n` / `sed` 逐段核对。

---

## 7. 交付物

- 本报告：`gfserver/docs/WORKFLOW_FIX_REPORT_7.md`
- 状态清单：`gfserver/docs/workflow_fix_status_7.json`（18 项：5 pass / 0 fail / 13 blocked）
