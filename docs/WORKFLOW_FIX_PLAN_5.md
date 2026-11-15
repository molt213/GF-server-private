# WORKFLOW_FIX_PLAN_5 — 探索/收归/战斗/电池 修复与实机验收

> 来源：2026-10-22 用户反馈的 12 个问题；代码调查见本轮对话。所有改动只涉及
> `D:/claude/gf/gfserver`，不改 APK、不新增出站 HTTP。

## 0. 全局约定
- 工作流 workspace 根 = `D:/claude/gf/gfserver`；仓库根 = `D:/claude/gf`。
- handlers.py 是单文件，三个修复批次必须**串行**改，禁止并行写。
- 每批改完跑：`python -m py_compile server/handlers.py server/gfserver.py server/state.py`。
- 最终门槛：`python tools/verify_plan2.py`（只读，L1 SHA 必须前后一致）。
- 实机前备份 L1 为 `docs/l1_backup_r5.json`；测试性改 L1 必须先停服务端，改完再启动。
- 不新增任何出站 HTTP；如涉及 URL，只允许 http/https，校验 host，拒绝 localhost/环回/私有/保留地址。
- 三个 .bat 保持纯 ASCII + CRLF；不要改回中文注释。

## 未回答口径的默认值（常量集中，便于调）
1. 宠物：匹配地形每只 +5%（上限 +20%）；每只优势宠物 +15% 神秘目的地概率（上限 +60%）；命中神秘目的地归来收益 ×1.5。
2. 电池红点：只按当前宿舍房间判断；L1 记录最后访问的 `dorm_id`。
3. 融合自选：已拥有时允许重复获得（保证开盒成功）。

## 1. 探索（问题 1/2/3）
### 1.1 归来奖励改四项馈赠
- `settle_explore_return`（handlers.py:2613）：
  - 删除 `pkg["mp"/"ammo"/"mre"/"part"]` 写入。
  - 改为 `pkg["item_ids"] = "4001-n,4002-n,4003-n,4004-n"`。
  - 4001 城市的馈赠 / 4002 雪原的馈赠 / 4003 森林的馈赠 / 4004 荒野的馈赠（STC 5000 `explore_loot_*`）。
  - 基础数量 `EXPLORE_GIFT_BASE = {"1":300, "2":500, "3":1000}`（每件）。
  - 用行内 `r["time_type"]`，不要用全局 `ex["explore_time_type"]`。
  - 数量乘 `reward_factor` 与 `team_bonus` 总倍率，至少 1。
- 保持 `Index/getExploreMail` 的 `get_list`/`out` 结构。

### 1.2 修邮件合并的字符拆分
- 现状：`_explore_mail_row` 把 `equip_ids` 等列表压成字符串；`_merge_package`（:3507）对 `_PKG_LIST_KEYS` 做 `list(v)`，`"150"` 会变成 `['1','5','0']`。
- 新增 `_mail_row_package(row)`：把邮件行的 `gun_id/equip_ids/furniture/fairy_ids/chip` 按逗号解析回 id 列表，数值键转 int，`item_ids/gift/coins/skin/sangvis` 保持字符串；在 `explore_get_reward`（:4491）合并前调用。
- 单测：构造 equip_ids="150" 的邮件行，断言合并后是 [150] 而不是 1/5/0。

### 1.3 中途奖励
- `settle_explore_midway`（:2717）每个奖励点：
  - 按 `run["area_id"]` 读 `server/data/stc/game_config_info.json` 的 `explore_items`（:939）：
    区域 1/2 → 4001,4002,4003,4004；区域 3 → 6001,6004,6007；区域 4 → 6002,6003,6005,6006,6008,6009,6010,6011,6012,6013。
  - 每个池内道具数量 = `max(1, EXPLORE_GIFT_BASE[tt] // 10)`，写 `pkg["item_ids"]`；用 `_scale_package` 乘 `mid_factor`。
  - 保留 `_explore_midway_prize` 的 14101–14144 装备池作为额外掉落。
  - 删除现在 `base_v // 10` 写 `mp/mre/part` 的小资源块。
- 单测：中途包同时有 item_ids（区域池）与 equip_ids。

### 1.4 人形加成
- `explore_start`（:4324）出发时在行动行写 `team_bonus` 快照：
  - `guns`: [{id, gun_id, level, advantage}]（id=实例 id；advantage=本周优势人形，`explore_info.adaptive.guns` 与 gun_id 比对）。
  - `pets`: [{id, furniture_id, tag, advantage}]（tag 来自 5049 explore_tag：1001 猫/1002 狗/1003 鸟/1004 其他；advantage=本周优势宠物 `explore_info.adaptive.pets`）。
  - `destination`: bool，出发时按优势宠物数量抽定并固定。
- 归来倍率：
  - 每人形等级 = `min(level,100)/100 * 0.048`。
  - 每只优势人形 +0.08。
  - 总人形加成 = 逐人相加。
- 只作用于归来奖励（中途不受人形加成）。

### 1.5 宠物加成
- 地形标签：5052 `background`：
  - 区域 1 bridge,iron,city,park；区域 2 snowland,snowforest,snowvillage；区域 3 forest2,forest,grasslands；区域 4 valley,pollute,wasteland。
- 偏好映射（常量 `PET_TERRAIN_PREF`）：
  - 1001 猫：city, park, bridge, iron
  - 1002 狗：snowland, snowforest, snowvillage, valley
  - 1003 鸟：forest, forest2, grasslands
  - 1004 其他：pollute, wasteland
- 每只匹配 +0.05，最多 +0.20。
- 优势宠物：每只 +0.15 神秘目的地概率，最多 0.60；`destination` 命中则归来收益 ×1.5。
- 总归来倍率 = `1 + 人形加成 + 地形加成`，乘 `reward_factor`；destination 再 ×1.5。常量集中在 handlers.py 顶部。

### 1.6 测试
- 单测：归来包只含 item_ids 4001–4004、无四资源；5 人满级+全优势倍率；宠物地形/目的地倍率；邮件合并。
- 实机：出发→停服改 L1 最新行 `end_time` 为过去、`reward_affair_times` 为过去→启动→领邮件；检查 4001–4004 与数量；中途邮件同时有馈赠与装备。

## 2. 收归（问题 4/5/6/7/8）
### 2.1 捕获结果渠道
- `sangvis_gasha_draw`（:5491）：
  - `info`（:5715）改为**所有中奖单位**都进 `sangvis_info`，不再按 `draw_type==1` 清空。
  - `prize_info` 只保留失败补偿包（`606-*`）；`draw_type=1` 不再把单位行放进 `prize_info`，避免同一实例 id 重复。
  - 保留 `sangvisPrize` 的 BOSS 演出字段。
  - 响应增加 `failed` 列表（客户端不读也无害）。
- 实机：普通成功页显示单位；失败页显示补偿；BOSS 捕获不报“数据中存在重复id”。

### 2.2 三格资格与失败刷新
- `_gasha_roll_area`（:5173）增加可选参数：`collected`、`owned`、`exclude`、`unique`。
  - 过滤：`content[id] > 0`；非 BOSS（reward_type 1/2 排除）；`5100.sangvis_id` 不在 `sangvis_capture_collect_info`；对应单位不在 `sangvis_with_user_info`。
  - 尽量 3 个不重复；合格不足 3 个才允许重复/回退。
- `sangvis_gasha_draw` 每次尝试后：失败，或成功且 `content[pick]==0`，替换该次 `area` 槽位为另一个合格条目（优先未拥有、非当前三格）。
- 失败不扣 `content`（保留）。

### 2.3 重置分区
- `_gasha_full_reset`（:5767）接收 `d`，用 2.2 的资格过滤重建 `area`；保证 3 个合格目标。
- `gashaReset`（:5857）：`can_reset=="1"` 或池内 BOSS 已捕获时执行完整重置；否则原样返回。
- `_gasha_row`（:5322）BOSS `is_collect` 不再无条件 "1"，按 `sangvis_capture_collect_info` 判断。

### 2.4 重新搜索目标
- `gashaRefresh`（:5779）`refresh_type=0`：`exclude=set(rec["area"])` 重抽，尽量 3 个都与当前不同；`last_refresh_time=now`、`refreshed=1`。
- 冷却读 5099 `refresh=259200`（72h）；冷却内不改三格。首次刷新（refreshed=0）仍放行。
- 响应带 `last_refresh_time` 与 `refresh_left` 便于排查。

### 2.5 融合势力自选
- `server/data/stc/prize_pools.json` 增加：
  - 1500340 → {kind:"sangvis", gift_id:4334, pool:"2001..2018"}
  - 1500341 → {kind:"sangvis", gift_id:4335, pool:"3001..3010"}
  - 1500345 → {kind:"sangvis", gift_id:4339, pool:"1001..1030"}
  - 由 5079 `prize_all.json` 的 `sangvis` 列生成/核对。
- `giftbox_open`（:17562）：
  - `select_list` 收集键加入 `"sangvis"`。
  - 校验所选 id 在 5079 对应池内；允许重复，发 `_new_sangvis_row(d, sid)`，追加 `sangvis_with_user_info` 与 `sangvis_capture_collect_info`。
  - 响应 `"sangvis": str(sid)`（官方 Package 样本该键是字符串）；如客户端需要再补 `sangvis_list`。
- 1500342/1500343/1500344 立绘自选继续走现有 item/skin 路径，实机确认。

### 2.6 测试
- 单测：`sangvis_info` 非空、`prize_info` 无单位行；`_gasha_roll_area` 过滤；重置/刷新三格；自选池。
- 实机：普通成功、普通失败、BOSS 捕获后重置、刷新（改 last_refresh_time 绕过冷却一次）、开 1500340 选 2004。

## 3. 战斗与友军（问题 9/10/11）
### 3.1 地图额外列
- 扩 `tools/gen_mission_battle_tables.py` 的 `write_map_extra`：把 5002 第 8 列 `ally_team_id`、第 10 列 `random_get` 写入 `server/data/map_spots_extra.json`（非 0/非空才记录）。
- 重新生成该 JSON；`server/data/map_spots.json` 保持 6 列不变。
- `_spot_act_rows`/`_enemy_spot_rows`/夜战内联行的 `if_random` 改为读 `_map_spot_extra(mid, sid)`（有 1 就 1，否则 0）。

### 3.2 友军选择
- 已取证：随机格后客户端唯一请求 `Friend/teamGuns`，服务端未注册 → “暂无可组梯队”。
- 新增 `Friend/list`：从 L1 `user_friend_info`/`friend_with_user_info` 生成至少 1 个好友；其他键保持空数组。
- 新增 `Friend/teamGuns`：
  - 预设梯队：当前任务 5002 中 `ally_team_id` 去重，取最多 2 个，配 5061 的 guns/ai/initial_type/duration。
  - 好友梯队：`user_friend_info.team_info` 的枪/装备/妖精/机甲。
  - 响应 schema 先用客户端字段簇 `friend_team_ai/friend_teams/friend_equips/friend_guns/friend_team_sangvis/teams/...`；实施前用 URL 字符串 xref + 反汇编确认 `RequestFriendTeamGuns::SuccessJsonHandleData` 口径。
- 新增 `Mission/allyMysideSet`、`Mission/reinforceAllyTeam`：接收 `ally_team_id/spot_id/myside_data`，写 `_BATTLE["mission_ally_spots"]`/`ally_instances`，挂 `ally_instance_ids`，回 `spot_act_info` + `ally_instance_info`。
- `mission_start`（:15347）同时接受 `ally_spots` 与 `mission_ally_spots`。
- 补 `Mission/friendTeamAi`/`Mission/allyTeamAi`/`Mission/friendTeamMove` 最小合法响应，避免未注册兜底。
- 其他随机地格效果没有请求样本（目前只证实友军支援），本轮不臆造协议；遇到未知请求先记日志，不得伪造奖励。

### 3.3 回合结束占领
- 新增 `_settle_spot_capture(mid, d)`：
  - 按 spot_id 合并 `spot_act_info` 行（队伍/敌/空行不重复）。
  - 有己方单位（team_id/sangvis_team_id/vehicle_with_user_id/ally_instance_ids）且归一后 belong 非 99/100 → belong=1，更新 `_battle_belong()`；只把“非 1→1”的点追加 `captured_spots`。
  - 返回变化列表。
- 调用：`mission_team_move` 移动后、`mission_battle_finish` 的 enemy_died=true、`mission_end_turn`；`mission_start_turn` 兜底一次。
- 响应：`new_spot_change=[{spot_id, belong:1}]`；夜战另发 `night_spots=[{spot_id, belong:"1"}]`（字符串）。
- `mission_team_move` 同时做行合并：移除出发点队伍行，把队伍字段并入目标点原有行，避免同点两行。

### 3.4 测试
- 单测：map extra 有 ally_team_id/random_get；`Friend/teamGuns` 至少 2 个预设；`_settle_spot_capture` 把己方点位归 1；night_spots.belong 字符串。
- 实机：mission 5 随机格（spot 89）→ 友军选择有 2 预设+好友→选中落位；走到中立点→结束回合→变蓝且 new_spot_change/night_spots 正确；夜战图复验。

## 4. 电池红点（问题 12）
- L1 增加 `dorm_build_coin_current_room`；`Friend/dormInfo`（:856）与 `Dorm/get_build_coin`（:984）更新它。
- `Index/home.build_coin_flag`（:3194）改为只判断当前房间 `_bc_amount(d, current_room) > 0`。
- 实机：收 1 号房→主界面红点消失；进 2 号房→红点出现；收完→消失。

## 5. 验收与交付
- 扩 `tools/verify_plan2.py`：探索包/倍率/邮件合并、收归渠道与三格、自选池、map extra、友军、占领、电池 flag。
- 每批实机前重启服务端；确认单实例（80/443 只有一个 PID）。
- 实机证据：requests.log 行号 + 截图 + L1 字段；截图放 `docs/shots_r6/`。
- 报告：`docs/WORKFLOW_FIX_REPORT_5.md`、`docs/workflow_fix_status_5.json`；清理 `docs/shots_r6/*.png`、`server/_s*.png`、`server/logs/_final_client*.png`，清单 `docs/screenshot_cleanup_manifest_r5.txt`。
- 覆盖 12 个问题；失败的保留原样并在报告写明根因/下一步，不粉饰。
