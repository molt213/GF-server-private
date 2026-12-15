# 每周任务进度不推进 / 领取后界面不刷新 / 每周活跃度不涨：修复规格（2026-12-15 调研定案）

工作流消费本文件。三个现象的根因已用服务端代码阅读 + 客户端运行时反汇编 + 官方样本 + 设备
`l1.json` / `requests.log` / `data/quest_claim_ledger.json` 确认；下面每条都带证据与验收判据。
`tools/regression_check.py` 现有 48 条断言；本轮只允许新增断言/修正与新口径冲突的旧断言
（见 B3 明确点名的两条），不得删其它既有断言来换绿。

---

## A. 现象与根因（2026-12-15 设备实机确认）

设备 uid 2184747；客户端 `Index/Quest`、`Dorm/receive_favor` 等请求均 200。
当前设备账本（`.tmp/dev_l1_now.json` 快照 + `data/`）：

- `data/quest_claim_ledger.json`：`{"claimed":{"daily":{"4":…,"8":…},"weekly":{"2":…}}}`；
- `data/daily_quest_state.json` 今日抽中 5188 identity = `[1,4,8,11,12,16,20,21]`；
- `l1.quest_progress` = `{"day":1797350400,"daily":{"win_normal":3,"win_enemy":3,"mission":3,
  "win_boss":1,"upgrade":1,"upgrade_skill":1,"retire_gun":3,"recycle":3},
  "week":1797782400,"weekly":{"win_normal":16,"win_enemy":16,"mission":16,"win_boss":7,
  "upgrade":1,"upgrade_skill":1,"retire_gun":3,"recycle":3}}`；
- `l1.item_with_user_info`：item 10605 `number="255"`、item 10606 `number="1815"`。

用户报的三个现象：
1. **有些任务无法推进进度**（例：每日「其他：人形交流 — 收集5颗爱心」一直 0/5）。
2. **完成后点领取没反应 / 要重进任务面板才显示已领取**（例：每日「建设：资源回收」3/3 可领取，
   点击后客户端连续发了 8 次 `Index/accomplishDailyQuest {"daily_quest_id":8}` 全部 200，
   界面不动；重进面板后才显示已领取）。
3. **完成任务后每周活跃度不涨**（面板左上「活跃度 0」恒不变）。

### A1. 官方任务文案与 type 对照（客户端 `assettexttable.ab` 的 `daily` / `weekly` TextAsset 实读）

`tools` 里用 UnityPy 读 `server/data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeassettexttable.ab`
的 TextAsset `daily`（5188 文案）与 `weekly`（5189 文案）得到权威文案：

daily（5188）：
| id | type | count | 文案 |
|---|---|---|---|
|1|win_normal|50|战斗胜利情况下消灭50个普通单位。|
|2|s_win|8|以S评价赢得8场战斗。|
|3|rescue|5|在任意关卡或战斗中累计救援人形5个。|
|4|mission|2|通过任意关卡2次（不包含自律作战）。|
|5|get_vehicle_component|6|获取6个机动装甲组件。|
|6|develop_equip|4|进行4次装备制造（包括I.O.P特殊订单）。|
|7|develop_gun|2|进行2次人形制造。|
|8|recycle|3|进行3次资源回收。|
|9|upgrade_value|3|进行3次强化或开发。|
|10|adjust_equip|1|进行1次装备或妖精的校准。|
|11|upgrade_equip|3|进行3次装备或妖精的强化。|
|12|operation|3|完成3次后勤支援。|
|13|coin_mission|3|完成3次模拟作战（不包括融合演习）。|
|14|sangvis_exercise|3|完成3次融合演习。|
|15|auto_battle|1|完成1次自律作战。|
|16|like|5|点赞5个其他玩家的宿舍。|
|17|borrow_friend_team|2|使用2次好友的支援梯队。|
|18|explore|1|进行1次前进营地的探索。|
|19|sangvis_daily_retrieval|1|进行1次收归行动（包括常规回收和协力回收）。|
|20|heart_collect|5|收集5颗爱心。|
|21|gift|1|向人形或融合势力赠送1次礼物。|

weekly（5189）：
| id | type | count | 文案 |
|---|---|---|---|
|1|win_normal|50|累计消灭50个普通单位|
|2|win_boss|1|累计消灭1个首领单位|
|3|s_win|8|累计以S评价赢得8场战斗|
|4|map_capture|15|累计占领15个灰域探查点位|
|5|develop_all|8|累计进行8次任意制造（人形、装备、妖精）|
|6|operation|10|累计完成10次后勤支援|
|7|combat_simulation|12|累计完成12次模拟作战或融合演习|
|8|explore|5|累计进行5次前进营地探索|
|9|procurement|1|累计完成1次采购|
|10|sangvis_daily_retrieval|8|累计完成8次收归行动（包括常规回收和协力回收）|
|11|weekly_complete|4|累计完成4个其他每周任务|

### A2. 进度埋点缺失/错位（问题 1 的根因）

现有 `_quest_tick` 埋点与上表对照：

- **完全没有埋点**（`tools/regression_check.py::_NO_HOOK_KNOWN` 已把它们列白名单）：
  `rescue`、`get_vehicle_component`、`upgrade_value`（只在 `Gun/eatGun` 的复合调用里，测试正则只抓
  到 `eat`）、`upgrade_equip`、`borrow_friend_team`、`heart_collect`。
- **错位埋点**：
  - `like`（点赞其他玩家宿舍）被埋在 `Gun/like`（`index.py::gun_like`，实为图鉴人形详情页 👍，
    请求体 `{"gun_id":…,"like":true}`），而宿舍点赞走 `Friend/praise`（`social.py::friend_praise` →
    `_friend_claim(kind="praise")`），那里没有 tick → 任务永远推不动。
  - `coin_mission`（完成3次模拟作战，不含融合演习）被埋在 `_settle_mission_win` 的
    `coin_type>0` 资源关胜利分支；真正的模拟作战在 `defense.py::_simulation_grant`
    （`Mission/simulation` 扫荡 + `battleFinish` 模拟关卡结算）与 `defense.py::_trial_sweep`
    （防御演习扫荡），两处只 tick 了 `combat_simulation`。
  - weekly `combat_simulation`（模拟作战**或融合演习**）在融合演习
    `sangvis.py::sangvis_duplicate_battlefinish` 只 tick 了 `sangvis_exercise`，没 tick
    `combat_simulation`。
  - `win_normal` / `win_enemy`（消灭 N 个普通单位）在 `_settle_mission_win` 每场胜利只 +1，
    不是按击杀数。官方样本 `server/samples/samples.json` 的 home weekly：
    `win_normal="158"`、`s_win="24"`、8 条已领周常、`weekly_accumulation="320"`；
    158 胜利 / 24 S 胜利与非 S 占比 77.5% 的官方 L1 分布不符，只有「按消灭单位数」才合理。
  - `adjust_equip`（装备**或妖精**校准）只埋在 `Equip/adjust`，`Fairy/adjust` 只 tick `adjust_fairy`。
  - `upgrade_equip`（装备**或妖精**强化）两个动作入口都没有：`Equip/eatEquip`
    （`factory.py::equip_eat_equip`，tick `eat_equip`）与 `Fairy/eatFairy`
    （`fairy.py::fairy_eat_fairy`，tick `eat_fairy`）。
  - `upgrade_value`（强化或开发）：`Gun/eatGun`（`factory.py::gun_eat_gun`）已 tick；
    `Fairy/develop`（`fairy.py::fairy_develop`，妖精开发）只 tick `develop_all`。
  - `get_vehicle_component`（获取6个机动装甲组件）：来源是灰域探查 `Daily` 结算
    `activity.py::_daily_grant_component`（GF_DAILY 设备为 enabled：`data/daily_enabled.json`）
    与自律作战 5039 组件掉落 `train.py::_automission_settle` 的
    `component_n_pool/component_1_pool/get_component_num` 循环。
  - `rescue`（救援人形）：`battle_settle.py::mission_save_hostage`（`Mission/saveHostage`）记录
    被救 `hostage_id` 到 `_BATTLE["hostages"]`（新 hid 才入列），未 tick。
  - `borrow_friend_team`（使用好友支援梯队）：`battle_settle.py::_bump_borrow_team_today` 在
    `Mission/reinforceFriendTeam` 真匹配到好友队时计数，未 tick。
  - `heart_collect`（收集爱心）：宿舍点人形头顶爱心走 `Dorm/receive_favor`
    （`index.py::dorm_receive_favor`）与 `Dorm/receiveSangvisFavor`
    （`social.py::dorm_receive_sangvis_favor`），两者都按 `can_click` 次数 `clicks` 收好感并清零，
    未 tick。
- **正确无需动**：`develop_equip`/`develop_gun`/`develop_all`/`special_develop_*`（人形/装备/
  妖精/I.O.P 特殊订单均有 tick）、`recycle`（`Gun/retireGun` + `Equip/retire`）、`mission`
  （`_settle_mission_win`，自律作战走 `_automission_settle` 不经过它）、`s_win`（rank>=5）、
  `win_boss`（boss_team_id 在 killed_enemy_teams）、`operation`（`Operation/finishOperation`）、
  `sangvis_exercise`、`auto_battle`（`_automission_settle`）、`explore`（`Explore/start`）、
  `sangvis_daily_retrieval`（`Sangvis/gashaDraw`）、`procurement`（`Dorm/gasha_draw`）、
  `gift`（`Dorm/giftToGun` + `Dorm/giftToSangvis`）、`map_capture`（灰域 battleFinish，已有
  `daily_data.enabled()` 闸门）、`weekly_complete`（派生值）。

### A3. 领取后界面不刷新 + 活跃度恒 0（问题 2/3 同一个根因）

客户端运行时反汇编（当前进程 pid 7605，symmap `meta=` 下标）：

- `DWQuestLableCtrl::DailyCommplete`（VA 0x37df3f4）创建一个 `RequestCompleteDailyQuests`
  （+0x38=quest_id）和一个回调委托 `DailyReceiveHandler`（VA 0x37dff40）再发送；
  `WeeklyCommplete`/`WeeklyReceiveHandler`（VA 0x37e0110）同构。
- `DailyReceiveHandler`（0x37dffcc 起）：`request+0x3c = week_add_point`、`request+0x40 =
  pass_add_point`；**只有当 `week_add_point > 0 || pass_add_point >= 1` 才调用
  `CommonController::ShowDailyWeekPointReward`**（VA 0x2650aac，内部显示奖励并唤起界面刷新
  回调）；两者都为 0 时直接 `ret`，界面什么也不发生 —— 这就是「点了没反应，重进面板才显示已领取」。
- `RequestCompleteDailyQuests::SuccessJsonHandleData`（0x27eb850）/ `RequestCompleteWeeklyQuests::
  SuccessJsonHandleData`（0x27ec398）：
  * 响应键 `weekly_accumulation`（有 `Contains` 守卫）：`get_Int` 得新值，与
    `DailyWeeklyQuestData.Instance.+0x18`（WeeklyQuestOverallInfo）`+0x3c`（weekly_point）比较，
    新值更大则把差值写入 `request+0x3c`（week_add_point），再把新值写回 `weekly_point`；
    之后 `AddComppleteQuest(quest_id)`（Daily 在 `+0x10`、Weekly 在 `+0x18`）。
  * 响应键 `battlepass_pt_item`（有守卫，对象 item_id→new_count）：与 `GameData::GetItem` 比较，
    差值写 `request+0x40`（pass_add_point）并 `GameData::SetItem`。
  * 响应键 `mail_list`（有守卫）。
  当前服务端 `index.py::index_accomplish_daily_quest` / `index_accomplish_weekly_quest` 恒发
  `weekly_accumulation = 0`，`battlepass_pt_item` 不发 → 两个差值都是 0 → 回调早退 → 界面不刷新。
- `RequestCompleteAllQuests::SuccessJsonHandleData`（0x27eabc0）：同样读顶层
  `weekly_accumulation`（`Contains` 守卫，`get_Int`）→ 差值写 `+0x38`、更新 weekly_point；
  `battlepass_pt_item`/`mail_list` 同构。当前 `index_accomplish_all_quests` 根本没发
  `weekly_accumulation` → 一并补。
- `WeeklyQuestOverallInfo::Update`（0x34bdf4c）：`get_Item('weekly_accumulation')` → `get_Int` →
  `[x19+0x3c]` = `weekly_point`；`DailyWeekQuestCtrl::UpdateWeeklyAccumulation`（0x2ec5320）用
  `weekly_point / get_MaxWeeklyAccumulation()` 设进度条填充，`get_textWeekPoint` 显示数字。
  `get_DicWekklyAccumulationPrize`（`get_DicWekklyAccumulationPrize` 0x34bf840）解析
  `game_config.weekly_progress = "40:8310;80:8311;120:8312;160:8313;240:8314"`（阈值 40/80/120/160/240）。
- 官方数据口径：
  * `5000` 道具表：item **10605** `code=weekly_accumulation`（item_name `item-10010605`），
    item **10606** `code=pass_accumulation`（item_name `item-10010606`）。
  * `5079` 奖品行：**8308**（5188 每日任务 `prize_id`，`item_ids="10605-5,10606-5"`）；
    **8309**（5189 每周任务 `prize_id`，`item_ids="10605-40,10606-45"`）；
    **8318**（5189 identity 11 weekly_complete `prize_id`，`item_ids="10605-40,10606-60"`）。
  * 官方样本 `server/samples/samples.json` 的 `Index/home.weekly`：
    `weekly_accumulation="320"`、`accomplish_quest_list="8,6,1,3,5,7,9,10"`（8 条已领周常）、
    `l1.item_with_user_info` 的 `10605.number="320"`、`10606.number="720"`。
    **320 = 8 × 40**，且账号 item 10605 计数 == `weekly_accumulation`。
  * 结论：每领一条每日任务 +5 活跃度（10605），每领一条每周任务 +40；10605 是**按周重置**的
    周活跃度累计道具，`weekly_accumulation` 字段就是「本周已领取任务累计的 10605 数」。
- 设备现状：`item_with_user_info.10605.number="255"` 是历史多周累计（我们从未按周重置），
  而 `_weekly_row`/`_weekly_block` 硬编码 `"weekly_accumulation": "0"`，领奖响应硬编码 `0`，
  且 `quest_progress` 里没有周活跃度账本。今天账本已有 daily 4/8、weekly 2 三条今日领取记录
  （按官方口径本周应是 50）。

### A4. 附带确认的接口事实

- `Index/accomplishDailyQuest` / `Index/accomplishWeeklyQuest` 响应的
  `daily`/`weekly` 块里 `accomplish_quest_list` 是 CSV 字符串（由 `_quest_claim_block` 生成），
  客户端 `SuccessJsonHandleData` 不读它（只靠 `AddComppleteQuest(id)` 更新本地集合）；
  `accomplishAllQuests` 的 `daily`/`weekly` 块要数组（现有实现已正确）。
- 现有 `_quest_claim_run` 的三元组返回 `return made, total, already` 被回归断言
  `t_quest_claim_returns_already` 依赖（源码子串匹配），本轮**保持三元组不变**。
- `_daily_block` / `_weekly_block` / `_weekly_row` 的 `weekly_accumulation` 一律发**数字字符串**
  （官方样本 `"320"` 同形）；领奖响应顶层的 `weekly_accumulation` 发 **int**（客户端 `get_Int`）。

---

## B. 必须实现的行为

### B1. 进度埋点修复（`server/handlers_impl/*.py`）

每条 tick 都必须在「动作真的成功」之后、与状态写在同一 `state.mutate` 的 `d` 上调用；幂等重放
/失败早退不得计数；注释里写清 5188/5189 的 identity 与官方文案依据。

1. `common.py`：
   - 新增 `_quest_ensure_period(d, now=None)` → `(rec, day_ok, week_ok)`：
     * `rec = d[QUEST_PROGRESS_KEY]`（缺/非 dict 建 `{}`）；
     * `day` 不匹配当日结束 → `rec["day"]=day_end; rec["daily"]={}`；
     * `week` 不匹配本周结束 → `rec["week"]=week_end; rec["weekly"]={};
       rec["weekly_accum"]=0`，并把 `d["item_with_user_info"]` 中 `item_id=="10605"` 的行
       `number="0"`（对齐官方按周重置的 `weekly_accumulation` 道具）；
   - `_quest_tick` 改为先调用 `_quest_ensure_period(d, now)` 再做原有按 key +n 累加
     （逐键行为不变）。
2. `index.py::dorm_receive_favor`（`Dorm/receive_favor`，宿舍人形爱心）：
   apply 内 `clicks<=0` 早退之后、`_favor_add` + `gun["can_click"]="0"` 之后，
   `_quest_tick(d, "heart_collect", n=clicks)`。
3. `social.py`：
   - `_friend_claim` 的 `kind == "praise"` 成功发奖分支（`def _grant_praise(dd)`）里，
     与 `state.add_item(dd, ITEM_FRIEND_POINTS, FRIEND_PRAISE_REWARD)` 一起
     `_quest_tick(dd, "like")`（`Friend/praise` 才是「点赞其他玩家的宿舍」；`Gun/like`
     是图鉴人形点赞，不是任务动作）。
   - `dorm_receive_sangvis_favor`（`Dorm/receiveSangvisFavor`）apply 内 `clicks<=0` 早退之后、
     `_favor_add` + `row["can_click"]="0"` 之后，`_quest_tick(d, "heart_collect", n=clicks)`。
4. `index.py::gun_like`（`Gun/like`）：**删除** `state.mutate(lambda d: _quest_tick(d, "like"), …)`
   （图鉴点赞不记宿舍点赞任务）；响应仍为 `[]`。
5. `factory.py`：
   - `equip_eat_equip`（`Equip/eatEquip`，装备强化）：在现有 `_quest_tick(d, "eat_equip")` 之后
     单独加 `_quest_tick(d, "upgrade_equip")`（5188 identity 11「装备或妖精的强化」）。
   - `gun_eat_gun`（`Gun/eatGun`，人形强化）：把现有 `_quest_tick(d, "eat", "upgrade_value")`
     拆成两条单独调用 `_quest_tick(d, "eat")` 与 `_quest_tick(d, "upgrade_value")`
     （行为等价，且让回归门的 `_ticked_keys` 正则能统计到 `upgrade_value`）。
6. `fairy.py`：
   - `fairy_develop`（`Fairy/develop`，妖精开发）：现有 `_quest_tick(d, "develop_all", n=multi)`
     旁新增单独 `_quest_tick(d, "upgrade_value", n=multi)`（5188 identity 9「强化或开发」）。
   - `fairy_adjust`（`Fairy/adjust`，妖精校准）：现有 `_quest_tick(d, "adjust_fairy")` 旁新增
     单独 `_quest_tick(d, "adjust_equip")`（5188 identity 10「装备或妖精的校准」）。
   - `fairy_eat_fairy`（`Fairy/eatFairy`，妖精强化）：现有 `_quest_tick(d, "eat_fairy")` 旁
     新增单独 `_quest_tick(d, "upgrade_equip")`（5188 identity 11）。
7. `battle_settle.py`：
   - `_bump_borrow_team_today`：`state.mutate(apply)` 内 `if cur < BORROW_TEAM_DAILY_LIMIT:`
     分支里 `fi["borrow_team_today"]=str(cur+1)` 后 `_quest_tick(d, "borrow_friend_team")`
     （5188 identity 17「使用好友的支援梯队」；已有 `borrowed_friend_teams` 去重保证每场每队一次）。
   - `mission_save_hostage`（`Mission/saveHostage`）：记录新增 `hostage_id` 时（此前不在
     `_BATTLE["hostages"]`）才 `state.mutate(lambda d: _quest_tick(d, "rescue"),
     "quest: rescue hostage=%s" % hid)`（5188 identity 3「累计救援人形」）。
   - `_settle_mission_win`：
     * 删除 `win_keys` 里默认的 `"win_normal"`、`"win_enemy"` 与
       `if coin_type>0: win_keys.append("coin_mission")`（资源关不再算模拟作战）；
     * 保留 `win_keys = ["mission"]`、`rank>=5 → append("s_win")`、`boss_tid>1 且在
       killed_enemy_teams → append("win_boss")`，并 `_quest_tick(d, *win_keys)`；
     * `win_normal`/`win_enemy` 按「消灭普通单位数」记：`kills = max(0,
       _mi_int(ctx or {}, "enemydie_num", 0))`，`normal_kills = max(0, kills - (1 if
       boss_killed else 0))`；`normal_kills>0` 时分别 `_quest_tick(d, "win_normal",
       n=normal_kills)` 与 `_quest_tick(d, "win_enemy", n=normal_kills)`。
       注意 `boss_killed` 必须是本函数内按 `boss_tid` 与 `killed_enemy_teams` 算出的布尔，
       不得引用未定义变量。
8. `defense.py`：
   - `_simulation_grant`（`Mission/simulation` 扫荡/battleFinish 模拟关卡）：现有
     `_quest_tick(d, "combat_simulation", n=max(1,int(count or 1)))` 之后新增
     `_quest_tick(d, "coin_mission", n=max(1,int(count or 1)))`。
   - `_trial_sweep`（防御演习扫荡）：同样新增 `_quest_tick(d, "coin_mission",
     n=max(1,int(count or 1)))`（5188 identity 13「完成3次模拟作战（不包括融合演习）」）。
9. `sangvis.py::sangvis_duplicate_battlefinish`（融合演习结算，只在该函数里
   `_quest_tick(d, "sangvis_exercise")` 所在的成功首胜分支）：同处新增
   `_quest_tick(d, "combat_simulation")`（5189 identity 7「模拟作战或融合演习」；
   5188 identity 14 已由 `sangvis_exercise` 覆盖）。
10. `train.py::_automission_settle`：组件掉落循环里每 `_new_component_row` 一次计
    `comp_made += 1`；循环后 `if comp_made: _quest_tick(d, "get_vehicle_component",
    n=comp_made)`（5188 identity 5「获取机动装甲组件」）。
11. `activity.py::_daily_grant_component`（灰域探查难度 4 组件）：`_new_component_row`
    之后 `_quest_tick(d, "get_vehicle_component")`（同一 `state.mutate` 的 `d`，由
    `daily_data.apply_battle_result` 在 mutate 内回调）。

### B2. 每周活跃度账本与领奖响应（问题 2/3 的修法）

1. 账本落在 L1 `quest_progress.weekly_accum`（int，与 `quest_progress` 同 dict）：
   - 仅当 `quest_progress.week == 当前周结束 epoch` 时有效；跨周时由
     `_quest_ensure_period` 重置为 0（并清 10605）；读侧 `_weekly_accum_value` 对跨周也返回 0。
   - 首次部署迁移（`quest_progress.week` 已是本周但 `weekly_accum` 键缺失）：读侧按账本
     基线回推算 `40 × 本周已领weekly任务数 + 5 × 今日已领daily任务数`
     （`_quest_claimed_ids("weekly", now)` / `_quest_claimed_ids("daily", now)`，均为
     `data/quest_claim_ledger.json` 定期新鲜的条目）；首次领奖写入时把该基线作为起点。
2. `quest.py` 新增（放任务账本区，`_quest_claim_fresh` 附近；`state` 已 import）：
   - 常量 `WEEKLY_ACCUM_ITEM = 10605`、`DAILY_ACCUM_POINTS = 5`、
     `WEEKLY_ACCUM_POINTS = 40`；
   - `_weekly_accum_baseline(now=None)`：如上基线；
   - `_weekly_accum_value(d, now=None)`：week 有效时返回 `rec["weekly_accum"]`；键不存在时返回
     `_weekly_accum_baseline(now)`；跨周/坏值返回 0；
   - `_weekly_accum_item_num(d)`：读 item 10605 当前 `number`（缺行 0）；
   - `_weekly_accum_sync_item(d, value)`：用 `state.add_item(d, 10605, value - cur)` 把 L1
     的 item 10605 计数同步为账本值（对齐官方「item 10605 == weekly_accumulation」）；
   - `_weekly_accum_apply_claim(d, now, gained)`：先 `_quest_ensure_period(d, now)`，取
     `base = _weekly_accum_value(d, now)`（注意：首次缺失时基线用磁盘账本，不含本次尚未保存的
     新领条目；必须保证本次调用发生在 `_quest_ledger_save` 之前，现状 apply 内正是如此），
     `new = max(0, base + gained)`，写 `rec["weekly_accum"] = new`，`_weekly_accum_sync_item(d,
     new)`，返回 `new`。
   - `_weekly_row`（Index/home weekly）与 `_weekly_block`（Index/Quest weekly）：
     `"weekly_accumulation": str(_weekly_accum_value(d))`（替换硬编码 `"0"`）。
3. `index.py::_quest_claim_run`：
   - apply 开头：`now = state.now()`（已有）；`_quest_ensure_period(_d, now)`；记录
     `before_item = _weekly_accum_item_num(_d)`；
   - 发奖循环不变（`_grant_package(_d, _quest_row_package(row))` 会把 10605 的 5/40 加进
     item_with_user_info）；`made` 非空时在循环后计算
     `gained = max(0, _weekly_accum_item_num(_d) - before_item)` 并调用
     `_weekly_accum_apply_claim(_d, now, gained)`；
   - 返回语句**保持** `return made, total, already`（回归断言依赖）。
   - `_weekly_accum_item_num` / `_weekly_accum_value` / `_weekly_accum_apply_claim` 在
     `handlers_impl/__init__.py` 的 `("index", "quest", (...))` 回填元组里补上（index.py 现有
     的 quest 私有符号回填机制）。
4. `index.py` 三个领奖 handler：
   - `index_accomplish_daily_quest` / `index_accomplish_weekly_quest`：保持 `if made or already:`
     才放键；值改为 `resp["weekly_accumulation"] = int(_weekly_accum_value(state.load()))`
     （int，新总数；重复领取/已领时是当前总数，差值 0）。
   - `index_accomplish_all_quests`：在 `daily`/`weekly` 块构造后，若 `made_d or made_w`，加
     `resp["weekly_accumulation"] = int(_weekly_accum_value(state.load()))`（顶层 int）。
   - 同步更新这些 handler 与 `_quest_claim_run` 的注释（原「值取 0」等旧口径改成新依据，
     保留反汇编证据说明）。

### B3. 回归门（`tools/regression_check.py`）

1. `_NO_HOOK_KNOWN`：删除已补埋点的 6 项 `rescue`、`get_vehicle_component`、
   `upgrade_value`、`upgrade_equip`、`borrow_friend_team`、`heart_collect`；只保留
   `weekly_complete`/`daily_complete` 派生键。`t_quest_tables_have_hooks` 必须通过。
2. 修正与新口径冲突的两条旧断言（仅这两条允许改）：
   - `t_like_hook_only_on_like_true`：改为断言 `handlers.social` 的 `_friend_claim`（或
     `friend_praise` 调用链源码）包含 `_quest_tick(dd, "like")` 且只在 praise 成功分支；
     同时断言 `index.gun_like` 源码不再 tick `like`（保留/调整断言意图为「点赞任务只随
     宿舍点赞成功记」）。
   - `t_quest_progress_keys_known` 等其它断言保持不变。
   其它所有既有断言不得删改。
3. 追加断言（至少覆盖，数量只增不减）：
   - 源码埋点：`dorm_receive_favor` 与 `dorm_receive_sangvis_favor` 含 `"heart_collect"`；
     `friend_praise`/`_friend_claim` 含 `"like"`；`equip_eat_equip` 与 `fairy_eat_fairy` 含
     `"upgrade_equip"`；`fairy_adjust` 含 `"adjust_equip"`；`gun_eat_gun` 与 `fairy_develop`
     含 `"upgrade_value"`；`_bump_borrow_team_today` 含 `"borrow_friend_team"`；
     `mission_save_hostage` 含 `"rescue"`；`_automission_settle` 与 `_daily_grant_component`
     含 `"get_vehicle_component"`；`_simulation_grant` 与 `_trial_sweep` 含 `"coin_mission"`；
     `sangvis_duplicate_battlefinish` 含 `"combat_simulation"`；`_settle_mission_win` 用
     `enemydie_num` 记 `win_normal` 且不含 `coin_type`→`coin_mission` 的 append。
   - 账本/数值断言（用假 state / `_FakeState` 或纯函数，不写真实 L1；参考现有
     `_FakeState`/`patch` 写法，固定 now）：
     a. `_weekly_accum_value`：week 不匹配回 0；key 缺失回账本基线（40×weekly+5×daily）；
        key 存在回该值；
     b. `_weekly_block(d, uid, week_end)` 与 `_weekly_row(d, uid, week_end)` 的
        `weekly_accumulation` 等于 `str(_weekly_accum_value(d))` 而非 `"0"`；
     c. 领奖后 `weekly_accum` 增加：领一条每日（假 L1 的 item 10605 增加 5）+5、
        领一条每周 +40（可对 `_weekly_accum_apply_claim` 或 `_quest_claim_run` 做；
        若用 `_quest_claim_run` 需 patch 掉 ledger 落盘/用临时文件，避免碰真实
        `data/quest_claim_ledger.json`）；item 10605 的 `number` 被同步为新累计值；
        `index_accomplish_daily_quest`/`index_accomplish_weekly_quest`/
        `index_accomplish_all_quests` 响应含 int 型 `weekly_accumulation` 且等于新累计值；
     d. `_quest_ensure_period` 跨周：`weekly_accum` 归 0 且 item 10605 `number="0"`。

---

## C. 实机验收（缺一不可）

设备：MuMu `127.0.0.1:16384`，adb `D:/android-sdk/platform-tools/adb.exe`；Git Bash 先
`export MSYS2_ARG_CONV_EXCL='*'`；只用 `adb shell input tap/swipe/keyevent`，禁止桌面鼠标；
证据目录 `.tmp/e2e/quest/r<轮次>`。

1. 部署后重启设备服务端（`handlers_impl/` 真路径
   `/storage/emulated/0/Android/data/com.gfserver.phone.debug/files/gfserver/handlers_impl/`，
   删 `__pycache__`，强停/启动 `com.gfserver.phone.debug`，确认 8080/8443 LISTENING，本地与设备
   sha256 一致）。
2. 重启客户端 `com.sunborn.girlsfrontline.cn` 登录主界面 → 点底部「任务」(855,1020) 打开任务面板
   （客户端真实 1920x1080；若截图坐标不同按截图定位）：
   - 截图 `before_claim.png`：**活跃度应显示 50**（今日已领 daily 4/8 各 +5、weekly 2 +40 的
     基线；不再是 0）；「建设：资源回收 3/3」应显示**已领取**（server ledger 已记 8）。
3. 让一条今日未完成任务真实完成（任选其一，优先最稳的 dorm 爱心）：
   - 首选「其他：人形交流 — 收集5颗爱心」（daily identity 20）：进自己宿舍房间（主界面宿舍入口
     按截图定位；进房间 1 等人形加载），点人形头顶爱心 5 次（`Dorm/receive_favor` 每次 200），
     或分几次在任意房间点够 5 个 `can_click=1` 的人形；等 1 秒；
   - 备选：今日抽中的其它可完成项（如「赠送礼物」`Dorm/giftToGun` 1 次、或「校准整备」强化
     装备/妖精 3 次），但必须用游戏 UI 真实动作触发；
   - 拉设备 `l1.json` 判读：`quest_progress.daily.heart_collect >= 5`（若备选则是相应 key
     达到 count）且 `requests.log` 有对应请求 200；截图 `after_progress.png` 显示该任务
     N/N、可领取。
4. 点该任务的「领取」按钮一次（真实点按），等 2–5 秒（如弹出活跃度奖励/获得弹窗，截图后按
   弹窗「关闭/确定」坐标关闭）：
   - **不离开任务面板**截图 `after_claim.png`：该任务应立刻显示「已领取」，且面板左上
     活跃度从 50 变为 55（每日任务 +5）。不得出现「点了没反应、要重进面板才变化」；
   - `logcat_live.txt` 无 `NullReferenceException` / `KeyNotFoundException` /
     `IndexOutOfRangeException` / `HTTP 500`；
   - `requests.log` 有 `Index/accomplishDailyQuest` → 200；
   - 拉设备 `l1.json` 与 `data/quest_claim_ledger.json`：
     * `quest_progress.weekly_accum == 55`；
     * `item_with_user_info` 中 item 10605 `number == "55"`；
     * ledger `claimed.daily` 含该 quest identity（如 20），且 `accomplishDailyQuest` 响应
       881B 级（有新版 `weekly_accumulation`）。
5. 重进任务面板再截一张 `reenter_check.png`（应仍显示已领取、活跃度 55，幂等不重复发）。
6. 证据文件名固定：`before_claim.png`、`after_progress.png`、`after_claim.png`、
   `reenter_check.png`、`l1_before.json`、`l1_after.json`、`ledger_after.json`、
   `logcat_live.txt`、`requests_tail.log`（均放 `.tmp/e2e/quest/r<N>/`）。

（若实机无法在轮内完成某一步，如实记录并进入下一轮修，不允许伪造截图/数据。工作流脚本的
确定性判读读上面的固定文件，并按 B2 公式校验 `weekly_accum == 5*今日已领daily条数 +
40*本周已领weekly条数`，防服务端自说自话。）

---

## D. 门槛（工作流固定）

1. 每轮改后 `python -X utf8 -I -m py_compile` 改动模块 + `python -X utf8 -I tools/regression_check.py`
   退出 0；断言数 ≥ 56。
2. 部署后设备与仓库逐文件 sha256 一致、服务端 8080/8443 恢复 LISTENING。
3. 实机按 C 节通过 + 证据判读全绿。
4. 全绿后提交（Git 门按既有 Python subprocess 方式，不改 Mimosa 配置）并
   `python -X utf8 -I tools/gh_mirror_push.py --expect molt213/GF-server-private` 推到私有库，
   核对远端 HEAD。
5. 循环上限 5 轮；超限停下交回主会话并如实写 notCovered。
