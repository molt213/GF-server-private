# 敌方路径点占领时序 + RFB 训练完毕重复提示：修复规格（2026-12-15 调研定案）

工作流消费本文件。根因已在本轮用代码阅读 + 客户端反汇编 + 设备实机日志确认；下面每条都有证据与验收判据。
回归门 `tools/regression_check.py` 现有 37 条；本轮只允许增加断言，不许改动/删除既有断言来换绿。

---

## A. 敌方路径点占领与包围占领时序

### A0. 用户要求

> 「敌人的路径点占领也要和我方一样，回合结束判定占领，下一个回合开始判定包围占领」

我方已经实现：`Mission/endTurn` 唯一结算「己方单位所在点位 → belong=1」（`battle.py::_settle_spot_capture`），
`Mission/startTurn` 只 flush pending + `_settle_surround`（`battle.py::_settle_surround`）。
敌方必须对称：**敌方单位沿路径走到新点位 → 在敌方回合结束时（`Mission/endEnemyTurn`）才把该点归属改为敌方（2）；
包围占领仍只在 `Mission/startTurn` 结算（现有 `_settle_surround` 已同时算敌/我两方）**。

### A1. 现状根因（证据）

1. **服务端没有任何敌方位置账本，也不下发敌方移动**：
   - `server/handlers_impl/battle.py::_enemy_spot_rows`、`_night_enemy_rows`、`_enemy_instance_rows`
     全部直接从 STC 5002 静态表（`_map_spots(mid)`）枚举敌队，整场位置不变；
     多支敌队共用同一 `enemy_team_id` 时每行 `enemy_instance_id` 取点位 id（如 mission 106 的 8961/8964/8969 共用 team 2228）。
   - `server/handlers_impl/battle_settle.py::mission_start_enemy_turn` 响应没有 `enemy_move`；
     `mission_enemy_turn_move` 仍是「只回态不移动」占位。
2. **客户端移动协议的消费端已反汇编确认**（PC 客户端 / MuMu 运行内存，2026-12-15）：
   - `DeploymentController::RequestStartEnemyTurnHandle`（0x20ced5c）在白天/夜战分支之后公共段调用
     `DeploymentController::AnalysicsEnemyAllyMove(json)`（0x20d02b0）。
   - `AnalysicsEnemyAllyMove` 读响应键 **`enemy_move`**（数组），逐条读
     `from_spot_id` / `to_spot_id` / `enemy_instance_id` / `squad_instance_id` / `hp_percent` / `hostage_hp` / `hostage_id`，
     构造 `TeamMoveRecord` 并入演出队列；同时读 `ally_move`（友军）。
   - 白天图敌方回合结束 `DeploymentController::RequestEndEnemyTurnHandle`（0x20d2a00）读响应键
     **`change_belong`**（值 2），调 `AnalysisDaySpot(json, w2=2, w3=0)`（不播演出，仅应用敌方归属变化）；
     夜战图同一 Handle 调 `AnalysisNightSpots`（读 `night_spots` 全量）与 `AnalysisNightEnemy`。
   - 白天图 `Mission/startEnemyTurn` Handle 读 `change_belong2` 并调 `AnalysisDaySpot(..., w2=2, w3=1)`；
     本轮敌方**路径点**占领不走这里（避免提前变色），`change_belong2` 保持空集合。
   - 客户端 `RequestEnemyTurnMove`（0x20d21a8）/ `RequestEnemyTurnMoveHandle`（0x20d22c0）同样会调
     `AnalysicsEnemyAllyMove`，但实机 mission 11/106 日志 `requests.log` 中 `Mission/enemyTurnMove` 请求数为 0；
     官方流程目前看是服务端在 `startEnemyTurn` 响应里直接给 `enemy_move` 与最新位置。若实机出现该请求，
     保持现有「只回态」即可（不依赖它）。
3. **敌方 AI 数据源**：STC 5035 `ai`（第 10 列）/ `ai_content`（第 11 列），由
   `battle.py::_enemy_team_ai(team_id)` 读取。全量点位表实际用到的敌队 AI 码分布（2026-12-15 统计）：
   `0`（驻守，3752 队）、`103`（3666）、`102`（3480）、`101`（889）、`1`（408）、`202`（45）、`201`（30）、`106`（8）。
   - `101`/`201`：`ai_content` 是以逗号分隔的点位 id 巡逻路线（例：mission 106 team 2228
     `"8965,8964,8963,8967,8962,8961,8966,8969,8965"`）；`201` 末尾可能带 `|6400000` 后缀，解析时只取 `|` 前部分。
     多支敌队可共享同一 team id（如 2228 的 8961/8964/8969），各自按自己在路线中的位置取下一跳。
   - `103`：扩张；`ai_content` 多为空串或 `"0"`；向最近的非敌占点（belong != 2）前进一步。
   - `102`/`202`：警戒（`ai_content` 是数字）；本轮**原地驻守**（与友军 102 口径一致，不臆造追击）。
   - `0`/`1`/`106`/其它未知码：原地不动（不臆造）。

### A2. 必须实现的行为

1. **运行时敌方位置账本（以 `_BATTLE["spot_act_info"]` 为唯一真源）**：
   - 进入战斗时沿用现有初始化（静态 5002 行）；敌方实例以 `enemy_instance_id` 唯一标识（初值=初始点位 id），
     `enemy_team_id` 只是模板/组 id，多个点可同 team 但必须是不同实例。
   - 敌方移动到目标点后：旧行清空敌方字段（`enemy_team_id/enemy_instance_id/boss_hp/enemy_hp_percent/enemy_ai/enemy_ai_para` 等），
     目标行写入该实例的敌方字段（同 `_enemy_spot_rows` 字段集）；位置变化必须通过 `_persist_battle()` 落盘。
   - `battleFinish if_enemy_die=true` 清掉该点敌方字段后，该实例即消失，后续回合不再移动/下发；
     新一局 `mission_start` 复位。
2. **敌方移动结算点 = `Mission/startEnemyTurn`**：
   - 每个活跃敌方实例每敌方回合最多走一步：
     * `101`/`201`：按 `ai_content` 路线取 current 的下一个点位；若 current 不在路线中则不移动。
     * `103`：从当前位置沿 `route`（STC 5002 邻接）BFS 到最近的 `belong != 2` 且无己方单位、无其它敌方的点位，走第一跳。
     * `102`/`202`/`0`/其它：不动。
     * **禁止移动到有己方单位的点位**（`team_id`/`sangvis_team_id`/`vehicle_with_user_id`/`ally_instance_ids` 任一存在即视为占用，
       避免敌方踩上玩家梯队触发未定义的敌动交战）；**禁止两个敌方实例同点**（按本回合已规划/已有位置检查）。
     * 找不到合法下一跳就原地不动（不要穿过被占点）。
   - 响应必须带 **`enemy_move`**（只列真正换点的实例；无移动时给空数组 `[]`），每项至少：
     `{"enemy_instance_id": <int>, "enemy_team_id": <int>, "from_spot_id": <int>, "to_spot_id": <int>, "hp_percent": 1.0, "hostage_id": <int>, "hostage_hp": <int>, "squad_instance_id": 0}`。
   - **此时不改 `belong`**（`change_belong2` 保持空集合 `[]`）；`spot_act_info` / `enemy_instance_info` 已是移动后的位置；
     夜战图 `night_enemy` 每条用 `from_spot_id=<旧点>`、`to_spot_id=<新点>`（不动者 `to=from`），全量覆盖所有仍存活敌实例。
   - 所有从静态 5002 枚举敌队的函数（`_enemy_spot_rows`/`_enemy_instance_rows`/`_enemy_instance_map`/`_night_enemy_rows`）
     在本场战斗激活（`_BATTLE["mission_id"] == mid` 且 `spot_act_info` 非空）时必须读运行时账本，不能再用静态点位覆盖移动结果
     （否则每个敌回合把敌人拉回原位；已击破点位仍须过滤，不能复活）。
   - **确定性日志（实机验收判读用，写 `logs/battle_settle.log` 同一套 `_battle_settle_log`）**：
     `Mission/startEnemyTurn` 移动后记一行 `event=enemy_move ... spots=[<to_spot_id>,...] result=move`（无移动可不记）；
     `Mission/endEnemyTurn` 占领结算后记一行 `event=enemy_capture ... spots=[<changed spot_id>,...] result=capture`。
     行里只需 spots 与 endpoint，便于实机拉回后判读移动点与占领点。
3. **敌方路径点占领结算点 = `Mission/endEnemyTurn`**：
   - 在该端点结算：将运行时 `spot_act_info` 中所有带敌方守军（`enemy_team_id != 0`）的点位归属置为 **2**；
     同步 `_battle_belong()`；只收集本次发生归属变化（非 2 → 2）的点位。
   - 响应保留现有键 `spot_act_info`、`type5_score`，并新增：
     * 白天图（special_type != 1）：**`change_belong` = `{ "<spot_id>": 2, ... }`**（无变化时可为 `{}` 或省略）；
     * 夜战图（special_type == 1）：**`night_spots` = 全量运行时归属**（与 startTurn/endTurn 同形，字符 belong）。
   - **不在这里结算合围、不判胜/判负、不挂 `mission_win_result`**（包围与判胜仍在 `Mission/startTurn`）。
   - 敌方包围占领仍由现有 `Mission/startTurn` 的 `_settle_surround(mid)` 结算（它已同时算 `enemy_hit` 与 `friendly_hit`），
     不要挪回 `startEnemyTurn`，不要改我方 `_settle_spot_capture` 的 `endTurn` 结算点。
4. **附带必须修的回归缺陷（实机测出的阻断）**：
   - `server/handlers_impl/battle_settle.py::_settle_mission_win` 约第 2268 行
     `add = int(_no_fight_per_gun.get(str(g.get("id")), exp.get("gun_exp") or 0))` 在 `_no_fight_per_gun`（`per_gun`）的值为
     `{"exp": n, "free": m}` 时抛 `TypeError: int() argument must be ... not 'dict'`，
     导致无 `battleFinish` 的 keepTurn 胜利（如 mission 106 普通 11-2 结束回合后 `Mission/startTurn`）返回 HTTP 500、回合卡死。
     修为取值中的 `exp`（兼容旧 int 值也可），并加一条回归断言。

### A3. 验收（缺一不可）

1. `python -X utf8 -I -m py_compile` 目标文件全绿；`python -X utf8 -I tools/regression_check.py` 全绿
   （既有 37 条 + 本轮新增：敌方 AI/位置更新/归属只在 endEnemyTurn 变 2/startTurn 不重复占领/敌方不踩己方点/
   调 `_settle_mission_win` 不再对 per_gun dict 抛 TypeError）。
2. 实机验收关卡：**普通 12-4（mission 118）**（campaign=12/sub=4/if_emergency=0，无静态友军；`win_type=9120400`；
   点位 38，我方指挥部 90163，敌方多支 `ai=103` 扩张队初始紧邻中立点）。
   - 进入方式：主界面→战斗→左侧战役列表滚到 `第十二战役 EP.12`→选 12-4（普通页签 `普通 (1480,285)` 若不在普通页签）→
     `普通作战 (1534,900)`。部署时从 logcat `[gf-ui] spotxy` 取 90163 的实际 tap 坐标，点指挥部→选梯队 1→确定→开始作战。
   - 实机一局：只点「结束回合」一次，记录回合 1→2 全过程。要求：
     * 服务端日志/账本证明：`Mission/startEnemyTurn` 时至少 1 个 `ai=103` 敌实例从原敌点移动到相邻的中立点（原 `belong=3`），
       `enemy_move` 非空；此时该目标点 `belong` 仍不是 2（若可见日志能拆开两阶段则给出，否则用代码+单测证明）；
     * `Mission/endEnemyTurn` 时该目标点 `belong` 变为 2，响应 `change_belong` 含该点:2（或夜战 night_spots）；
     * 客户端截图：回合开始前目标点为中立白色/非敌色，结束回合回我方回合后目标点变为红色；敌方图标/位置已移动；
       无 HTTP 500、无新 NRE/KeyNotFound/InvalidCast；回合正常回到我方回合（不卡在「回合开始」转圈）。
     * 证据目录用规范文件名（`battle_settle.log`、`endturn_diag.log`、`mission_bodies.log`、截图）放在
       `.tmp/e2e/enemy/r<轮次>` 下。
3. 回归检查：普通 1-1（mission 5）或既有证据链不能出现我方 endTurn 变色时机/弹药/经验倒退（回归门 + 抽查代码）。
4. 设备与仓库代码 sha256 一致后才算部署成功；`tools/gh_mirror_push.py --expect molt213/GF-server-private` 推库成功。

---

## B. 每次上线重复提示「RFB训练完毕」

### B0. 用户症状

> 「每次上线都提示rfb完成训练，但实际上这个人形已经早在很久之前就训练完了」

### B1. 现状根因（设备实机确认，2026-12-15）

1. 设备存档 `/storage/emulated/0/Android/data/com.gfserver.phone.debug/files/gfserver/content/player/l1.json`
   的 `upgrade_act_info` 有一条**旧格式残留行**（缺少 `type` 键、无 `to_level`/`timed`）：
   ```json
   {"user_id":"2184747","gun_with_user_id":"185661043","sangvis_with_user_id":"0",
    "skill":"1","upgrade_slot":"1","fairy_with_user_id":"0","end_time":"1795038699"}
   ```
   `gun_with_user_id=185661043` 对应人形 `gun_id=172`（RFB），当前 `skill1=9`；`end_time=1795038699` 已过期约 26 天（当前约 1797299700）。
2. `server/handlers_impl/factory.py::settle_gun_upgrade` 与 `settle_gun_upgrade_now` 只处理
   `str(a.get("type")) in ("1","2","3")`，**缺 `type` 的旧行被静默跳过** → 永远不结算、不删除。
   `server/handlers_impl/train.py::gun_finish_upgrade` / `gun_quick_upgrade`、`fairy.py::_settle_fairy_upgrade`、
   `sangvis.py::_settle_sangvis_upgrade` 也按 `type` 精确过滤，同样处理不到这条旧行。
3. 客户端每次登录 `Index/index`/`Index/home` 拿到这条已到点的 `upgrade_act_info`，主界面左侧弹出「RFB训练完毕」横幅
   （2026-12-15 实机截图已复现）。

### B2. 必须实现的行为

1. 新增统一的「训练记录类型推断」helper（放 `factory.py`，如 `_upgrade_act_type(a)`）：
   - 有 `type` 且为 `"1"/"2"/"3"` → 用 `type`；
   - 缺 `type` 时按非零 id 字段推断：`fairy_with_user_id` 非 0 → `"2"`；`sangvis_with_user_id` 非 0 → `"3"`；
     `gun_with_user_id` 非 0 → `"1"`；都没有 → 不过滤/跳过。
2. 所有读写 `upgrade_act_info` 的结算入口统一使用该推断（至少：`settle_gun_upgrade`、`settle_gun_upgrade_now`、
   `train.py::gun_finish_upgrade`、`train.py::gun_quick_upgrade`、`fairy.py::_settle_fairy_upgrade`、
   `sangvis.py::_settle_sangvis_upgrade`；其它搜索 `a.get("type")` 的同类过滤一并处理）。
3. 到点结算语义保持现状：旧行缺 `to_level` → `_apply_gun_skill_act` 取 `cur + 1`（RFB skill1 9→10）；
   结算后从 `upgrade_act_info` 删除该行；重复登录幂等（第二次不再变化/不再有残留）。
   未到点的旧行不得提前结算。
4. 新写入的人形/妖精/融合势力训练记录仍写 `type`/`to_level`/`timed`，不改现有正常路径。

### B3. 验收（缺一不可）

1. 回归门新增断言：对含旧格式人形行（缺 `type`、`end_time <= now`）调用 `settle_gun_upgrade` → 该人形
   `skill{N}` +1（或按 `to_level`）、`upgrade_act_info` 行被移除且其余新格式行不受影响；`settle_gun_upgrade_now`
   也会落盘；未到点不结算；妖精/融合势力缺 type 行同样能推断。
2. 设备实机（部署并重启设备服务端后）：
   - 重启客户端并登录到主界面；**不出现「RFB训练完毕」横幅**（截图主界面）；
   - 拉设备 `l1.json`：`upgrade_act_info` 中不再含 `gun_with_user_id=185661043`（最好为空数组）；
   - RFB（`gun_id=172`，实例 `185661043`）`skill1` 从 9 变为 10（若 `to_level` 缺失按 cur+1 口径）；
   - 再次重登主界面仍无横幅（幂等）。
   - 实机截图与 l1.json 放 `.tmp/e2e/train/r<N>`。

---

## 验收门槛（工作流固定）

1. 每轮改后：`py_compile` 改动文件 + `python -X utf8 -I tools/regression_check.py` 必须退出 0。
2. 每轮部署：把改动模块推到设备
   `/storage/emulated/0/Android/data/com.gfserver.phone.debug/files/gfserver/handlers_impl/`（不是 `server/` 子目录），
   删设备 `handlers_impl/__pycache__`，重启 `com.gfserver.phone.debug` 进程；本地与设备逐文件 sha256 对照一致。
   可用 `python -X utf8 -I D:/claude/gf/gfserver/tools/regression_check.py` 跑本地。
3. 本轮无 Lua 改动要求；若子代理认为必须改 Lua，必须走既有 `patch_cdn_lua.py`/`refresh_bundle_entry.py` 管线并另写证据。
4. 全部通过后 `git commit`（按既有方式）并 `python -X utf8 -I tools/gh_mirror_push.py --expect molt213/GF-server-private`。
5. 实机每次只操作一个设备（MuMu `127.0.0.1:16384`，adb `D:/android-sdk/platform-tools/adb.exe`，Git Bash 先 `export MSYS2_ARG_CONV_EXCL='*'`），
   只用 `adb shell input tap/swipe/keyevent`，禁止桌面鼠标；截图/日志落 `.tmp/e2e/...` 并在最终报告引用。
