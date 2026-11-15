# 战斗结算逆向（re2）：C1/C2/C5/C6/C7/C8/H1/K2/K3

- 日期：2026-10-19
- 工作区：`D:/claude/gf`，服务端基线 `gfserver/server/handlers.py`（232 路由版本）
- 二进制：`port/out/arm64-v8a_libil2cpp.so`（VA==文件偏移的可执行段；数据段按 program header 映射）
- metadata：`port/out/metadata.memfix.dat`（`metadata.final.dat` 的运行时修补镜像；键名解析用 memfix）
- 方法名/VA：`port/out/symmap.tsv`；metadata 方法行号与 VA 的对应关系：`symmap.npz` 的 `va` 数组按 metadata methods 行索引，`mi` 不是行号（用 `np.nonzero(va==目标VA)` 取行）
- 表数据：`port/out/stc/tables2/*.json`；文本表从 `server/data/cdn/android3060/7e2f43c11be5882912e64c4708df74aeassettexttable.ab` 用 UnityPy 提取
- 运行时反汇编：本机 MuMu `emulator-5554` 上客户端 pid=4366，libil2cpp 基址 `0x400023a00000`；对磁盘密文方法用 `/proc/4366/mem` 只读 dump 后再反汇编（未改任何文件/进程状态）
- 本报告中的 **confirmed** = 本次实际反汇编/读取数据/命令输出直接支持；**inferred** = 由函数名、参数形状、调用约定推断，未运行时验证

## 0. 结论速览

| 项 | 结论 | 置信 |
|---|---|---|
| C2 结果投递 | `RequestBattleFinishHandle(0x2168070)` 不调用 `AnalysisMissionResult`，只读 `seed` + `notice_relogin{content,type,notice_id}`；整关 win/lose 由 `GameData::AnalysisMissionResult(0x2120f18)` 解析，实际客户端在 `abortMission` 响应里消费（`RequestAbortMissionHandle` 先试 lose 再试 win）。`accountMission` 实机 0 次，是死路由。 | confirmed |
| C5 胜利条件 | 5073 共 28 个 `type`，语义已从 `DeploymentUIController::CheckTypeComplete(0x22bfab8)` 的跳转表逐个解出；`win_type/lose_type/medal_type_silver` 都是 5073 **行 id 列表**：`|`=OR、`,`=AND，挂在 `CheckAllWinType` 的三个调用上。 | confirmed |
| C7 卓越评级 | 5158 是 `StcFight_success_condition`（战斗内评分条件），**不是** rank 阈值表；客户端除 XLua getter 外无消费者。rank/medal4 都是服务端下发、客户端只显示。官方 L1 的 `medal4` 与 `rank` 独立。 | confirmed（数据/消费点）/ inferred（官方公式） |
| C1/C6 夜战 | `CheckSpotsShow` 唯一调用者是 `RequestMissionCombinationHandle`；`set_Show` 唯一调用者是 `CheckSpotsShow`。部署/照明都不触发重算。视野半径由客户端 `CurrentNightEffect`（队伍 nightView + buff）决定，服务端只能把 `night_spots/night_enemy/spot_act_info` 数据补全。 | confirmed |
| H1 机场刷敌 | 5030 第 6 列（0 基）就是 `grow_enemy_pool`；5031 第 33 列 `spot_buff_config_id` 指向 5030。但 **5002.special_eft 只有 0/1，不是 5031 id**；5002 唯一引用 5031 的列是 `forbid_specialspot`。现有 `_grow_spots` 映射无效，无任何关卡可静态确认出兵点。 | confirmed |
| K2 经验 | 客户端不计算整关经验；MVP/队长/好感度乘法不存在于客户端。客户端只显示服务端下发的经验，并用家具 function skill 的百分比做展示加成（Σ等级×值）。 | confirmed（无客户端公式） |
| K3 全局经验 | 客户端 `Data::GetMaxGlobalExp(0x21a5ebc)` 只用设施 **204** 的 `parameter_1`（lv0 360000 → lv10 1920000），与 202/203/304 无关；30410 加进 `_free_exp_cap` 是错误方向。 | confirmed |

---

## 1. C2：胜利判负 / 结果投递

### 1.1 `RequestBattleFinishHandle` 不消费 win/lose（confirmed）

`GF.Battle.BattleController::RequestBattleFinishHandle`，VA `0x2168070`，size `0x5d8`，metadata 行 `144213`（`np.nonzero(va==0x2168070)`）。

完整反汇编的有意义 BL 目标（`python .../dumpdis.py 0x2168070 0x5d8`）：

```
0x02168150  bl  #0x2d983e8  BattleUIController::BattleFinishHide
0x021681c0  bl  #0x213fdcc  BattleController::get_currentSpotAction
0x021681ec  bl  #0x5c2dffc  JsonData::get_Item          KEY 'seed'
0x02168204  bl  #0x5c2b488  JsonData::get_Int
0x02168260  bl  #0x295d598  MissionAction::AnalysicsMissionController
0x0216828c  bl  #0x297b688  MissionAction::AnalysicsSpotChange
0x021682bc  bl  #0x296cc84  MissionAction::LoadTeleportData
0x021682e8  bl  #0x297a418  MissionAction::AnalysicsSpotTransInfo
0x02168318  bl  #0x2976434  MissionAction::AnalysicsAllyTeamChangeBelongData
0x02168344  bl  #0x297bb84  MissionAction::AnalysicsBuildData
0x02168370  bl  #0x297bdd0  MissionAction::AnalysicsNightEnemyAllyData
0x0216839c  bl  #0x296cd6c  MissionAction::LoadBattleEnvironment
0x021683cc  bl  #0x296c884  MissionAction::LoadDieEnemy
0x02168418  bl  #0x2968b54  MissionAction::LoadBattleVehiceExp
0x02168464  bl  #0x22a23c4  Prefab::PreloadForBattleResult
0x0216848c  bl  #0x5c2bed0  JsonData::Contains         KEY 'notice_relogin'
0x021684d4  bl  #0x5c2dffc  JsonData::get_Item          KEY 'content'
0x02168514  bl  #0x5c2dffc  JsonData::get_Item          KEY 'type'
0x02168554  bl  #0x5c2dffc  JsonData::get_Item          KEY 'notice_id'
0x02168580  bl  #0x2167eb4  BattleController::ShowReloginBox
```

`grep -c AnalysisMissionResult` = **0**。因此 battleFinish 响应里的 `mission_win_result/mission_lose_result` 客户端不读。

`keyscan.py 144213`（memfix）输出：`seed`、`notice_relogin`、`content`、`type`、`notice_id`。

### 1.2 真正的消费者：`GameData::AnalysisMissionResult`（confirmed）

- VA `0x2120f18`，size `0x4378`（metadata 行 64733）。磁盘上该方法体是密文；本次从运行时进程 dump 出明文并用 `rkeyscan.py 0x2120f18 0x4378` 提取键：

```
mission_win_result / rank / medal4 / mission_lose_result / user_exp /
type5_score / mission_type5_drop / prize / item / turn / gundie_num /
mysquad_die_num / sangvisdie_num / enemydie_num / mission_info / getcoin /
prize_id / mission_drop / guns_in_coinMission / every_gun_addExp /
after_duplicate1_gun_exp{team_id,exp} / gift_item200001_add /
item_squadReport_add / free_exp
```

- `rank` 解析：`0x21210e4 JsonData::op_Explicit` → `0x2121114 Convert::ToInt32` → 存 `MissionResult+0x44`（confirmed）。
- `medal4` 解析：`0x2121174 JsonData::get_Bool` → `MissionResult+0x6c`（confirmed）。

`find_callers.py 0x2120f18`（BL 直接调用者，42 个）。与任务路由相关的：

```
0x2096980 / 0x2096c28  DeploymentController::RequestAbortMissionHandle
0x20c6eb0 / 0x20c6f00  DeploymentController::RequestStartTurnHandle
0x20adfd8 / 0x20ae008  DeploymentController::RequestCheckSquadBattleHandle
0x20bc714 / 0x20bc740  DeploymentController::RequestMoveTeamHandle
0x20cd7bc / 0x20cd85c  DeploymentController::RequestEndAllFriendTurnHandle
0x20d3714 / ...        RequestStartThirdAllyTeamTurnHandle / EndThirdAllyTeamTurnHandle / OthersideTurnMoveHandle
0x2d14cfc / 0x2d15e84 / 0x2d160b4  SpecialMissionInfoController::RequestStartMission/Abort
```

另有 Lua 热修（`gfserver/tools/_cdn_lua/DeploymentController.lua#3.lua`）：

```lua
local RequestStartEnemyTurnHandle = function(self,data)
    self:RequestStartEnemyTurnHandle(data);
    if CS.GameData.AnalysisMissionResult(self.startEnemyTurnJsonData,true) then print("win"); end
end
...
local RequestEndEnemyTurn = function(self)
    if CS.GameData.missionResult ~= nil then
        self:AddAndPlayPerformance(nil);
        self:AddAndPlayPerformance(TriggerFinishMissionEvent);
        return;
    end
    self:RequestEndEnemyTurn();
end
```

即：`startEnemyTurn` 响应也能投递 `mission_win_result`（Lua 侧 win=true），一旦 `GameData.missionResult` 非空，客户端不再发 endEnemyTurn，直接走 FinishMission 表演。

`AnalysisMissionResultReward(0x2125290)` 的调用者只有 2 个：`XLua.CSObjectWrap.GameDataWrap::_m_AnalysisMissionResultReward_xlua_st_` 和 `RequestDailyExMissionMop::SuccessJsonHandleData`（`find_callers.py 0x2125290`）。普通胜利不走它。

### 1.3 实机唯一结算路由是 abortMission（confirmed）

`gfserver/server/logs/requests.log` 全量计数：

```
battleFinish 18, abortMission 39, accountMission 0, startTurn 19, endTurn 20,
startEnemyTurn 20, endEnemyTurn 19
```

一次出击结束的序列（行 157580 附近）：`battleFinish → combinationInfo → abortMission`。因此：

- 普通胜利的最终对象必须由 **abortMission 响应**携带；`handlers.py:14598` 现在无条件回 `mission_lose_result`（`:14638`），客户端 `RequestAbortMissionHandle` 先 `AnalysisMissionResult(json,false)`，成功即判负 → 这就是“胜利判负”。
- `handlers.py:14645` 的 `Mission/accountMission` 实机从未被调用，是死路由；代码注释（`:13080`）里“battleFinish 后 accountMission 追一次”与日志不符。

### 1.4 `RequestAbortMissionHandle` 的解析顺序（confirmed）

VA `0x2096874`：

```
0x02096974  mov x0, x20           ; x20 = 响应根 JsonData
0x02096978  mov w1, wzr           ; winFlag = 0 (lose)
0x02096980  bl  #0x2120f18        ; AnalysisMissionResult(root, 0)
0x02096984  tbz w0, ...
   ; true 分支:
   0x020969e8 adrp x8,#0x7a24000; ldr x8,[x8,#0x7e0]   ; cell = 0x7a247e0
   0x020969fc bl JsonData::get_Item                     ; KEY 'mission_lose_result'
   0x02096a10 ... KEY 'guns_in_coinMission'
   0x02096a58 ... KEY 'id' / 'life'
0x02096c1c  mov w1,#1
0x02096c28  bl #0x2120f18         ; 只有 lose 失败才试 win
```

`lit_slot.py 0x7a247e0` → `mission_lose_result`；literal idx 10695（memfix），`(5<<29)|10695 = 0xA00029C7`，与 `metadataUsagePairs[102268]` 一致。

`mission_win_result` 的 literal idx 11597；它的 usage slot 在磁盘代码里没有静态 adrp 引用，因为唯一读取者 `AnalysisMissionResult` 的方法体是密文 —— 这与“静态 xref 0 命中”一致，不代表键不存在（运行时 rkeyscan 已确认）。

`RequestStartTurnHandle` 的两个调用（0x20c6eb0/0x20c6f00）分别带 w1=0/1；`keyscan` 后的 `lit_slot --scan 69532` 显示成功文案：

```
0x020c6ed4  ldr x21,[x21,#0xc28]  ; '梯队占领失败'   (w1=0)
0x020c6f24  ldr x21,[x21,#0xb48]  ; '包围占领胜利'   (w1=1)
```

即 w1=0 = lose，w1=1 = win（confirmed）。

### 1.5 实现建议（C2）

1. `mission_abort`（`handlers.py:14598`）：先跑 `_mission_result(mid)`；有 win 就回 `mission_win_result`，有 lose 才回 `mission_lose_result`；不要无条件 lose。abortMission 是实机唯一结算路由。
2. `mission_battle_finish`（`:14340`）：可以保留结果块（无害），但不能依赖它；客户端不读。
3. `mission_account`（`:14645`）：保留兼容可以，但不要把它当主路径。
4. 结果对象键按 §1.2 的 24 个键下发；把 `add_gun_exp` 改成/补上 `every_gun_addExp` 与 `after_duplicate1_gun_exp`（见 §6.4）。

---

## 2. C5：每关胜利条件（5073 全 type）

### 2.1 表与格式（confirmed）

`5073 = Cmd.StcMission_win_type_config`，列：
`id:int, type:int, arguments:string, extra_language:string, is_hidden:int, is_show_count:string`
（`tblsig.py StcMission_win_type_config --exact`；行数 1176）

`5016.win_type / lose_type / medal_type_silver` 是 **5073 行 id 列表**：

- `|` = OR
- `,` = AND

证据（运行时 dump）：

- `DeploymentUIController::CheckWinTypeOr(0x22bf8cc)`：`0x22bf9ac mov w8,#0x7c`（`|`），`String::Split` 后循环 OR（`0x22bfa90 orr w23,w23,w0`）。
- `DeploymentUIController::CheckWinTypeAnd(0x22ceeb0)`：`0x22cef90 mov w8,#0x2c`（`,`），每个 token `Int32::Parse` 后查 5073 行（`Data` 表 `0x4cb20dc`），调用 `CheckTypeComplete`；结果 `and`。
- `DeploymentUIController::CheckAllWinType(0x22b5ecc)` 三次调用：
  - `0x22b61a4 MissionInfo::get_win_type` → `0x22b61d8 CheckWinTypeOr(win_type, 1, 0, 1)`
  - `0x22b6210 MissionInfo::get_lose_type`，非空 → `0x22b6288 CheckWinTypeOr(lose_type, 1, 0, 0)`
  - `0x22b62c0 MissionInfo::get_medal_type_silver`，非空 → `0x22b6358 CheckWinTypeOr(medal_type_silver, 1, 1, 1)`

所以三个列共用同一套 5073 语义；方向由列决定（win/lose/medal）。

### 2.2 `type` 全集与参数（confirmed，来自 `CheckTypeComplete` 跳转表）

`CheckTypeComplete` VA `0x22bfab8`，size `0x1184`。4 个跳转表（rodata，VA==文件偏移）：

| 表 | 覆盖 | 条目 |
|---|---|---|
| `0x612801c` | 1101..1106 | 0x44d..0x452 |
| `0x6128034` | 1201..1209 | 0x4b1..0x4b9 |
| `0x6128058` | 1301..1310 | 0x515..0x51e |
| `0x6128080` | 1401..1410 | 0x579..0x582 |

显式比较：`0x838(2104) / 0x839(2105) / 0x89a(2202) / 0x89c(2204) / 0x8fe(2302) / 0x904(2308) / 0x963(2403) / 0x966(2406)`。

解码后的完整映射（type → 目标地址 → 检查函数）：

| type | 目标 | 检查函数 | 参数/语义 |
|---|---|---|---|
| 1101 | 0x22bfef8 | `CheckSpotLogicOr`→`CheckSpotLogicAnd`→`CheckSpotBelong` | `spotid[,spotid][|...]`：指定点位 `belong==friendly`。**args 全是 5002 点位 id**（本任务上下文 152/152 命中） |
| 1102 | 0x22c08a8 | `CheckAllSpotType` | 单个 spot type N：该类型所有点位均为 friendly |
| 1103 | 0x22c08e8 | `CheckAllSpotTypeNum` | `spotType:num[,spotType:num...]`：每类 friendly 点位数 ≥ num |
| 1104/1105 | — | 无（跳 default） | 数据里不存在 |
| 1106 | 0x22c090c | `CheckAllSpotNum` | `N`：friendly 点位总数 ≥ N |
| 1201 | 0x22bfd80 | `CheckBuildDestroyNumLeast` | 建筑摧毁数 ≥ N |
| 1202 | — | default | 无 |
| 1203 | 0x22c0614 | `CheckBuildActiveNumLeast` | 激活建筑数 ≥ N |
| 1204 | — | default | 无 |
| 1205 | 0x22c0650 | `CheckBuildLogicOr(w2=1,w3=0)` | `building_id:state` 列表，OR/AND |
| 1206 | 0x22c0684 | `CheckBuildLogicOr(0,0)` | 同上，标志不同 |
| 1207 | 0x22c06bc | `CheckBuildLogicOr(1,1)` | 同上 |
| 1208 | 0x22c06f4 | `CheckBuildLogicOr(0,1)` | 同上 |
| 1209 | 0x22c086c | `CheckBuildInActiveNumLeast` | 未激活建筑数 ≥ N |
| 1301 | 0x22bfde8→0x22c09c4 | `CheckDefeatAllEnemyNumLeast` | `N`：累计击破敌队数 ≥ N（`MissionAction[0x68]+[0x7c]`） |
| 1303 | 0x22c0464→0x22c056c | `CheckDefeatEnemyOr(w2=0)`→`CheckDefeatEnemyAnd`→`CheckDefeatEnemy` | `enemyTeamId[:count][,...][|...]`：指定敌队被击破次数 ≥ count（默认 1） |
| 1304 | 0x22c04b4 | `CheckAllEnemySpot` | 点位列表，全部无敌方/满足 CheckEnemySpot |
| 1305 | 0x22c0504 | `CheckDefeatAllEnemyAllyTeam` | 敌队（及友方敌队）全灭 |
| 1306 | 0x22c0538 | `CheckDefeatEnemyOr(w2=1,w3=1)` | 与 1303 同格式，标志不同 |
| 1307 | 0x22c0578→0x22c09fc | `CheckDefeatAllAllyTeamLeast` | 友军被击破数 ≥ N（5016 未使用） |
| 1309 | 0x22c059c→0x22c05e8 | `CheckAllEnemySpot` | 与 1304 同类 |
| 1310 | 0x22c05f4 | `CheckDefeatAllyteam` | 指定友军被击破（5016 未使用） |
| 1401 | 0x22bfcc4 | `CheckTurnLeast` | `N`：turn ≤ N（`MissionAction+0x38`，`cset le`） |
| 1402 | 0x22bffe0 | `CheckTurnMore` | `N`：turn ≥ N（`cset ge`）——14-1「坚持 2 回合」 |
| 1403 | — | default | 无 |
| 1404 | 0x22c0014 | `CanSaveHostage` | `N`：`MissionAction+0xcc`（hasSaveHostageNum）≥ N |
| 1405 | 0x22c00cc | `CheckSupplyLineTurn` | `N`：补给线回合 ≥ N |
| 1406 | 0x22c017c | `CheckSpecialspotNumMor` | `specialCfgId:num`：该 5031 特珠点位实例数 ≤ num |
| 1407 | 0x22c01b4 | `CheckSpecialspotNumLeast` | `specialCfgId:num`：该 5031 特珠点位实例数 ≥ num |
| 1408 | 0x22c026c | `CheckItemNumLeast` | 道具数量 ≥ N（5016 未使用） |
| 1409 | 0x22c0324 | `CheckTeamNumMor` | `personType,personType...:N`：这些类型剩余队数 ≤ N |
| 1410 | 0x22c035c | `CheckTeamNumLeast` | 同格式，≥ N（5016 未使用） |
| 2104 | 0x22c0408 | `CheckSpotLogicOr(w2=1,w3=1)` | 1101 变体（5073 无此行） |
| 2105 | 0x22bff64 | `CheckAllSpotType` | 1102 变体（5073 无此行） |
| 2202 | 0x22bfe60 | `CheckBuildDestroyNumMore` | 建筑摧毁数 ≤ N（5073 无此行） |
| 2204 | 0x22bfe9c | `CheckBuildActiveNumMore` | 激活建筑数 ≤ N |
| 2302 | 0x22bfd10 | `CheckDefeatAllEnemyNumMore` | `N`：累计击破敌队数 ≤ N |
| 2308 | 0x22bfe0c | `CheckDefeatAllAllyTeamMore` | 友军被击破数 ≤ N（5073 无此行） |
| 2403 | 0x22bfe30 | `AllowDrawTeamNum` | `N`：draw/teleport 队数 ≤ N（`cset le`） |
| 2406 | 0x22bfc6c | `CheckUseFriendTeam` | `N`：`MissionAction::get_hasUseFriendTeamSupply` |
| 其他 | 0x22c07b0 | default | 记错误并返回 **false**（不会误判胜利） |

特殊点位（1406/1407）的 id 空间是 **5031 `StcSpecial_spot_config.id`**，不是 5002 点位 id：LINQ 谓词 `<>c__DisplayClass233_0::<CheckSpecialspotNumLeast>b__0(0x251bb98)` 只比较 `SpecialSpotAction+0x28 == 闭包+0x10`。例如 1407 的 `6480066` 在 5031 里是 `Jason`，`900001` 是“机场出兵”。

### 2.3 5016 引用关系（confirmed，数据统计）

- `win_type` 非空任务 1019/3986；token 692 个，其中 656 个能解析到 5073 行。
- 按 5073 `type` 统计的 win_type 引用数：1101=104, 1102=100, 1103=6, 1106=3, 1205=4, 1206=1, 1207=15, 1208=1, 1209=3, 1301=55, 1303=150, 1305=374, 1306=22, 1309=23, 1310=1, 1401=10, 1402=113, 1404=48, 1405=21, 1406=33, 1407=148, 2302=5, 2403=1。
- `lose_type` 非空：58 个 token，全部可解析；类型分布 1306=1, 1402=4, 1406=7, 1407=91, 1409=406。
- `medal_type_silver` 非空：59 个 token，全部可解析；类型分布 1101=4, 1102=2, 1106=22, 1205=1, 1207=2, 1303=4, 1304=1, 1305=2, 1306=2, 1309=1, 1402=1, 1404=30, 1405=1, 1406=11, 1407=16, 2204=1, 2302=5, 2403=3。
- `win_type` 缺失引用 36 个 token，集中在 16 个任务：1743/1744/1745、11333/11334/11336/11338/11339/11340/11342/11344/11345/11346/11348/11350/11351/11352/11354/11356/11357/11358/11360/11361/11362/11363/11365/11367/11369/11371/11373/11375/11376、11448/11449/11450/11458（`audit_mission_story.py` 的 “win_type 缺失引用 36” 同源）。
- `medal_type_silver` 有 5 个任务是复合 AND：mission 115=`7,8`、116=`9120210,9120211`、129=`9130510,9130511`、130=`9130610,9130611`、10649=`3,6`。现有 `_mission_silver_ok` 用 `_mi_int` 只取单个 id（`handlers.py:13489`），这 5 关会解析错。

### 2.4 现有实现缺哪些

现在 `_mission_win_check`（`handlers.py:13243`）只判断 1402 / 1404 / 1303 + `win_spot_id`；`_mission_lose_check`（`:13306`）把 1407 当成“点位丢失”、2302 当成“损失梯队数”。按 §2.2：

- **1407 判负是错的**：参数是 5031 特殊点位 id，不是 5002 点位 id。
- **2302 不在 lose_type 中**（只在 medal_type_silver），`_mission_lose_check` 的 2302 分支是死代码。
- 服务端可直接判定的 win 类型（有数据）：1101、1102、1103、1106、1301、1303、1305、1306、1401、1402、1404、1405、1409。
- 依赖客户端战斗统计、服务端无数据源的：1205-1209（建筑）、1304/1309（CheckAllEnemySpot 的敌方点位状态）、1406/1407（特殊点位）、2204、2403、2406、1103 的 201 类 spotType。
- 实现时应按 `|`/`,` 的 OR/AND 结构统一写一个 `_win_type_eval(expr)`，对未知 type 返回 False（与客户端 default 一致）。

---

## 3. C7：卓越评级 / 5158 / medal4

### 3.1 5158 不是 rank 阈值表（confirmed）

`5158 = Cmd.StcFight_success_condition`，列 `id,name,type,desc,condition_coef,score_coef`，49 行。文本表（`fight_success_condition.txt`）把 `type` 语义写得很清楚：

```
type 1  战斗胜利
type 2  剩余人数        condition_coef 形如 "4"
type 3  战损
type 4  击杀用时（单个）  "30|10041,1"
type 5  战斗用时         "60"
type 6  最高伤害         "2,50"  (personType, 百分比)
type 7  最低伤害         "2,10"
type 8  技能释放次数      "5"
type 9  指定人形（或）    "16,26,104"
type 10 指定人形（与）
type 11 指定数量某枪种    "1,2"
type 12 限定枪种         "1|2,4"
```

- 所有行 `score_coef = 100`；`condition_coef` 是该条件的参数，不是 S/A/B 阈值。
- `GameData.listFightSuccessCondition` 只有 XLua getter/setter（`grep -n "FightSuccessCondition" symmap.tsv` 仅 XLua 包装），**没有任何 native 消费者**；CDN Lua 也没有引用。故 5158 在本 build 中不参与 rank/medal 计算。
- rank/medal4 是服务端下发、客户端只读：`AnalysisMissionResult` 直接从 JSON 取 `rank`/`medal4`（§1.2）。

结论：**“5158 阈值表 → S 评级”这一前提不成立**；不要把 5158 当 rank 阈值。

### 3.2 medal_type_silver 与 medal4（confirmed，客户端侧）

- `CheckAllWinType` 在 `medal_type_silver` 非空时用 `CheckWinTypeOr(medal,1,1,1)` 评估；空字符串直接跳过（`0x22b62dc String::op_Inequality`，空则跳到 `0x22b635c ret`）。
- 结果不是直接写 `MissionResult.medal4`；客户端 Lua 热修（`CommonCombatSettlementController.lua.lua`）把 `missionResult.medal4` 映射到 `mission.medal2`：

```lua
if CS.GameData.missionResult.rank ~= CS.Rank.C and ~= CS.Rank.D then mission.medal1 = true; end
if not mission.medal2 then mission.medal2 = CS.GameData.missionResult.medal4; end
```

- 所以 `medal4` 是“银牌条件达成”的服务端布尔值；`medal1` = rank 非 C/D（即 A/B/S）；`medal2` 是客户端本地的银牌展示/持久化字段。

### 3.3 官方 L1 数据反驳当前实现（confirmed）

`server/content/player/l1.json` 的 `mission_with_user_info`（2425 行）统计：

```
bestrank: 1→1308, 3→90, 4→160, 5→867
medal1:   0→1308, 1→1117          (medal1=1 恰为 bestrank≠1)
medal2:   0→2425 (全部 0)
medal4:   0→2236, 1→189
交叉：
  bestrank=5 & medal4=1 : 167
  bestrank=5 & medal4=0 : 700
  bestrank=4 & medal4=1 : 14
  bestrank=3 & medal4=1 : 8
```

即：

- `medal4` 与 rank **独立**：rank=4/3 也有 medal4=1，rank=5 大多数 medal4=0。
- 当前 `handlers.py:13572` 的 `"medal4": bool(int(rank) >= 5)` 和 `:13715` 的 `if int(rank) >= 5: row["medal4"]="1"` 都是错的。
- `medal2` 官方全部为 0；`handlers.py:13713` 写 `row["medal2"]="1"` 与官方样本不符（客户端会自己从 medal4 更新本地 medal2）。
- `medal1 = rank >= 3`（`handlers.py:13711`）与官方 1117 行一致，可保留。

### 3.4 卓越评级的完整条件

- 客户端没有 rank 公式：`AnalysisMissionResult` 只取服务端 `rank`；`CommonCombatSettlementController::SetRank` 只按传入值播 UI；`MissionData.lua#3` 的 `Percent` 把 `bestRank==S` 与 `medal2` 分开计分。
- 因此“卓越（S）+ 两枚勋章”的官方判定只能在服务端；本仓库没有该公式的客户端证据。
- 建议：保留 `_mission_rank` 作为可配置启发式（`GF_RANK_RULE`），但把 `medal4` 从 rank 解耦：`medal4 = _win_type_eval(5016.medal_type_silver)`（按 §2 的 OR/AND 语义）；空字符串时不要默认 True（官方空条件任务只有 147/2333 的 medal4=1，远非全部）。
- `_mission_silver_ok`（`:13489`）目前只支持 1303，且 `_mi_int` 只取单个 id；需要改成列表 + 多 type。

---

## 4. C1/C6：夜战显示与视野规则

### 4.1 调用链（confirmed）

`find_callers.py`：

```
DeploymentSpotController::set_Show (0x285d7a4)
  ← 0x20dbe18, 0x20dbe38   DeploymentController::CheckSpotsShow  (仅此 2 处)
DeploymentController::CheckSpotsShow (0x20dba70)
  ← 0x2f8d8fc             DeploymentBackgroundController::RequestMissionCombinationHandle
```

`CheckSpotsShow` 运行时 dump（0x20dba70）：

- `0x20dbb44 MissionInfo::get_specialType`；`cmp w0,#1; b.ne 0x20dbea4` → **只有 specialType==1（Night）才做任何事**，白天直接 ret。
- 遍历每个 `DeploymentSpotController`，调 `DeploymentSpotController::GetNightCurrentShowSpots(0x28675fc)`；
- 对返回的每个点位 id：若不在 `this+0x60` 集合中，加入并 `set_Show(true)`；否则按集合状态设置。

`GetNightCurrentShowSpots(0x28675fc)`：

```
0x2867688  bl CurrentNightEffect        ; 返回视野半径/掩码
0x28676b8  tbnz w21,#0x1f ...           ; bit31 = 无夜视/无效
0x28676c8  bl GetSpotsRange(w21, 0)     ; 半径内点位
0x286771c  bl DeploymentSpotController::get_CannotSee
0x2867720  tbz ...                      ; CannotSee 的点位移除
```

`CurrentNightEffect(0x285e5f8)`：

```
对 this+0xe8 / +0xd8 / +0xe0 三个队伍槽位（小队/融合/机甲）：
  team->[0x5d8]()               ; 队伍 nightView（虚调用）
  DeploymentTeamController::BuffSpecialSpotAddViewEffect()
  Mathf::Max(-1, nightView + buff)
返回三者最大
```

`SquadInfo::get_nightView(0x2e21dcc)` 直接返回字段 `+0xb4`。`BuffAction::get_nightView(0x30cd2a4)` 读 mission skill/buff 配置。**HG 1 格、雷达 2 格、夜视装备**都体现在队伍的 nightView 数值里，是客户端数据/编队计算结果，不是服务端字段。

### 4.2 是否有别的刷新入口（confirmed）

- `startMission`、`teamMove`、`fairySkillPerform` 的 native handler 都不调用 `CheckSpotsShow`（find_callers 无命中）。
- `fairySkillPerform` 响应由 `SuccessJsonHandleData` 消费，现有文档（`M5.5_spotaction_breakthrough.md`）确认只直接读 `spot_trans_buiding`/`ap`；`MissionAction::LoadFairySkillReturn(0x296e088)` 还会读 `fairy_effect`，并可对响应里的 `mission_lose_result` 调 `AnalysisMissionResult(json,false)`（0x296ef6c），但不刷新视野。
- 实机日志里 `fairySkillPerform` 之后直接 `abortMission`（行 158618-158622），没有 `combinationInfo`，所以照明后没有任何重算入口。
- 唯一“刷新”是客户端再次拉 `combinationInfo` 时顺带跑 `CheckSpotsShow`；日志中 combinationInfo 被调用 180 次（含每次移动前），所以这是事实上的重算点，但由客户端决定，服务端无法强制。

### 4.3 数据字段（confirmed，运行时 keyscan）

`RequestStartMissionHandle(0x209b32c)`：

- `night_spots[]` 每条：`spot_id` (get_Item→get_Int)、`seed` (get_Int)、`belong` (get_Item→枚举转换→`SpotAction::set_belong(0x33782ac)`)。
- `night_spots` 行必须在**所有**点位上存在；缺行 → `spot[0x118]` null → `RequestTeamMove..ctor` NRE（与 M5.5:302-316 一致）。
- `night_enemy`（`MissionAction::AnalysicsNightEnemyAllyData 0x297bdd0`）：`from_spot_id`、`to_spot_id`、`enemy_instance_id`；根上另有 `enemy_instance_info`（送 `ReadEnemyTeamData 0x2961e10`）。
- `night_ally`：`from_spot_id`、`to_spot_id`、`ally_instance_id`、`ally_team_id`；根上另有 `ally_instance_info`（送 `ReadAllyTeamData 0x2962370`）。
- `AnalysicsSpotChange(0x297b688)` 还会从 `night_spots` 读 `spot_id`/`belong`（用于 startTurn/endTurn/battleFinish 等响应中的归属更新），所以非 startMission 响应里的 `night_spots` 至少要有 `spot_id`+`belong`。
- `spot_act_info[]` 的最小字段（`SpotAction::UpdateInfo 0x337b5e0` + `MissionAction::LoadSpotaction 0x296111c` + `CheckEnemyGrow 0x297aabc` + `CheckAllyGrow 0x297b128`）：
  `spot_id, team_id, sangvis_team_id, vehicle_with_user_id, enemy_team_id, if_random, belong, supply_count, fix_count, hostage_id, hostage_hp, hostage_max_hp, enemy_instance_id, ally_instance_ids, squad_instance_ids, seed, boss_hp, enemy_hp_percent, enemy_ai, enemy_ai_para, ally_instance_id, ally_team_id`。
  当前 `_enemy_spot_rows`/`_spot_act_rows`/`_fill_missing_spot_rows` 有大部分字段，但**没有 `if_random`**（`handlers.py:12444` 附近的行）；建议补 `"if_random": 0`（客户端按 Contains 读，缺键通常不崩，但补上无副作用）。
- `enemy_instance_info`/`ally_instance_info` 的团队级字段没有逐个解出（`ReadEnemyTeamData`/`ReadAllyTeamData` 用字符串 Split 而非 `get_Item`），属于 unresolved；当前服务端多给别名键无害。

### 4.4 边界结论

- 服务端能影响：`night_spots`（点位/归属/seed）、`night_enemy/night_ally`、`spot_act_info` 的完整性和归属。
- 服务端不能影响：Show 的计算、视野半径、命中 -90%、夜视装备/雷达/HG 规则（都在客户端战斗/地图逻辑）。
- “有视野不显示敌人”若仍出现，优先查 `night_enemy` 是否为空、`enemy_instance_info` 是否缺、`belong` 是否把敌方点位写成 1；这三项会让敌队根本没有 SpotAction/Team，而不是 Show=false。

---

## 5. H1：机场刷敌（5002→5031→5030）

### 5.1 真实列语义（confirmed）

`5030 = Cmd.StcSpot_buff_config`，8 行，列：

```
0 id, 1 name, 2 code, 3 type, 4 vision_buff, 5 no_airborne,
6 grow_enemy_pool, 7 no_entry
```

**`grow_enemy_pool` 就是第 6 列（0 基）**，行：

```
[1, '出兵点', '1', 2, '-1', 0, 1, 0]
[2, '禁止空降', '2', 2, '-1', 1, 0, 0]
[3, '禁止通行', '2', 2, '-1', 0, 0, 1]
[4, '禁止通行', '2', 2, '-1', 0, 0, 2]
[5, '照明', '1', 1, '2', 0, 0, 0]
[6, '烟花照明', '1', 1, '1', 0, 0, 0]
[7, '组件照明', '1', 1, '3', 0, 0, 0]
[8, '日常玩法夜战专用视野阻挡', '2', 2, '0', 0, 0, 1]
```

`5031 = Cmd.StcSpecial_spot_config`，第 **33** 列 `spot_buff_config_id` → 5030.id（2846 行中 154 行命中 0..8）。`spot_buff_config_id=1`（出兵点）的 5031 行只有 3 条：

```
482101  code=''                 name='[avg]-48-EXT-5-4'
800005  code=''                 name='机场强化'
900001  code='900001'           name='机场出兵'
```

文本表 `special_spot_config.txt` 证实：`special_spot_config-10900001,机场出兵`、`-10800005,机场强化`。

### 5.2 5002 与 5031 的真实关系（confirmed，反证旧映射）

- `5002.special_eft` 取值只有 `0`（59901 行）和 `1`（1831 行）——**不是 5031 id**。
- `5002.spot_effect` 的 1279 个数字 token 只有 116 个能在 5031 找到；主要是 1008/1009/1010/1011/1012/1000054… 这类 effect id，不是 special spot config。
- 唯一大量命中 5031 的列是 **`5002.forbid_specialspot`（第 19 列）**：1065 个 token 中 1039 个是 5031 id（如 9337205）。
- `5016.special_spot_id` 是 5002 点位 id（mission 1 = 6、2 = 15），不是 5031 id（451 个 token 只有 3 个偶然命中）。
- 5002 没有“special spot 放置”列；5031 本身也没有 mission/spot 坐标列。放置数据不在 5016/5002/5031/5030 这四张表里（应在 map asset/运行时）。

### 5.3 哪些关卡有点位（confirmed）

- 在全部 5016/5002/5031/5030 数据中，唯一显式引用“出兵点”5031 id 的地方是 mission 10508 的 `forbid_specialspot`：21 个点位 forbid `900001`。
- 没有任何任务“正向声明”某个点位是出兵点；`grow_enemy_pool` 只描述 5031 配置本身。
- 因此现有 `_grow_spots(mid)`（`handlers.py:12787`）用 `spot_effect`/`special_eft` 反查 5031 的做法对任何关卡都不会命中正确的出兵点；151/117/131 实测无出兵点与数据一致（117 的 special_eft 为空）。
- 结论：**在拿到 map asset 的特殊点位放置数据之前，`GF_SUMMON_ENEMY` 必须保持 0**；不要按 5002→5031 推断开启。若要继续，正确方向是解析 `map_res_name` 对应的地图资源（例如 `Chapter10_Y`），而不是 STC 5002。

---

## 6. K2/K3：经验与全局经验上限

### 6.1 客户端不做整关经验结算（confirmed）

- `GameData::AnalysisMissionResult` 对经验只做反序列化：`user_exp` 读入（win 分支 string、lose 分支 int，见服务端已有注释与客户端 `op_Explicit`），`free_exp`、`every_gun_addExp`、`after_duplicate1_gun_exp` 读入。
- `CommonCombatSettlementController`/`BattleResultLabelController` 只显示服务端下发的数值。
- 没有找到任何 MVP/队长/好感度经验乘法的客户端代码。

### 6.2 MVP/队长/好感度的实际数据点

- **MVP**：`Mission/battleFinish` 请求体字段 `mvp`（枪实例 id）。实抓样本 `{"spot_id":..., "mvp":225938738, ...}`（`server/logs/requests.log` 行 157378）。服务端当前完全没有读取 `mvp`（`grep -n '"mvp"' handlers.py` 只在 docstring 出现）。
- **队长**：`GF.Battle.BattleController::SetLastBattleLeaderGun(0x214607c)` 只记录队长枪，反汇编里没有经验乘法。`gun_with_user_info`/`squad_with_user_info` 都没有 leader 字段，服务端无法从 L1 直接得到队长。
- **好感度**：`favorMulriple` literal 只被 `Data::CanKalinaFavorLevelUp` 的 lambda 使用（Kalina NPC 好感升级），不是枪好感经验。`StcGift_item` 的 `favor`/`exp` 是礼物道具。
- 结论：**MVP/队长/好感度的官方乘法与上限不在客户端**。不要在服务端凭猜测实现；保留 `GF_*` 开关，或只做“MVP 100%、其他 100%”的显式配置。

### 6.3 客户端唯一可见的经验加成：家具 function skill（confirmed/inferred）

`5084 = Cmd.StcFunction_skill_config`（40 行）中与战斗经验相关的行：

```
103  battle_favor_up        arguments=3  max_level=5
104  battle_gun_exp_up      arguments=3  max_level=5
105  battle_commander_exp_up arguments=5 max_level=3
106  battle_fairy_exp_up    arguments=3  max_level=5
107  battle_squad_exp_up    arguments=3  max_level=5
```

`Data::GetReductionFactorByFunctonSkillType(0x21c8b44)` 遍历 active 的 `FunctionSkillInfo`：

```
if IsShow && IsActive:
    w26 = [skill+0x50]        ; 每级值
    w8  = [skill+0x38]        ; 等级
    madd w22, w8, w26, w22    ; Σ 等级×值
```

因此展示加成是 **Σ(level × 每级值)**：枪/妖精/好感 最多 5×3=+15%，指挥官最多 3×5=+15%。`[+0x50]` 与 `arguments` 的对应关系是推断（FunctionSkillInfo 的字段偏移未用 fields_of 逐字段验证），但 `arguments/max_level` 的形状与该公式吻合。该加成只用于战果面板显示；服务端若要复现，需要读取玩家宿舍家具推导 active function skills（当前 L1 没有 function_skill 行）。

### 6.4 结果对象里的经验键（confirmed，重要修正）

`AnalysisMissionResult` 读取的是：

```
every_gun_addExp            → JsonData::op_Explicit → Convert::ToInt32 → MissionResult+0x4c (gunExp)
after_duplicate1_gun_exp[]  → 每条 {team_id:int, exp:int} → Dictionary.Add
free_exp                    → 全局经验
user_exp                    → 指挥官经验
```

`add_gun_exp` 的消费者只有 `AutoMissionAction::RequestFinishAutoMissionHandler`（自动自律），**普通任务结果不读 `add_gun_exp`**（`revlit2.py add_gun_exp` 唯一 ref）；`add_fairy_exp` 同样只被自动自律和 `RequestFairyStrengthenController` 读取。

所以 `_mission_payload`（`handlers.py:13540`）现在下发的 `add_gun_exp`/`add_fairy_exp` 对普通胜利是无效键；应改为：

```
"every_gun_addExp": <int>,
"after_duplicate1_gun_exp": [{"team_id": <id>, "exp": <int>}, ...]
```

`MissionResult` 字段表（`clsfields.py --exact MissionResult`）：`rank, userExp, gunExp, gunInMissionNum, jsonGunsInMission, freeExp, medal4, ...`，与上述一致。

### 6.5 全局经验上限 = 设施 204（confirmed，推翻 202+203 方案）

`Data::GetMaxGlobalExp(0x21a5ebc)`：

```
0x021a5f44  mov w0, #0xcc          ; 204
0x021a5f48  bl  Data::GetEstablishWithType
0x021a5f60  ldr x19,[x19,#0x68]    ; 当前等级行的 parameter 列表
0x021a5f88  ldr x19,[x19,#0x20]    ; 取 parameter_1
0x021a5fbc  b   Convert::ToInt32   ; 直接返回，无 ×10000
```

`furniture_establish_info` 中 type 204（资料桌）的 `parameter_1`：

```
20400 lv0  360000
20401 lv1  480000
...
20405 lv5  1020000
20410 lv10 1920000
```

即全局经验上限 = 当前 204 等级行的 `parameter_1`（最大 1,920,000）。

- 当前 `_free_exp_cap`（`handlers.py:13433`）用 `(202.parameter_1 + 203.parameter_1) × 10000` = lv10 时 1,200,000，与客户端公式不符。
- 304（双月天气系统）`parameter_1` 5→20，**没有被 `GetMaxGlobalExp` 引用**；`GetEstablishWithType` 的 29 个调用点中，能在调用前静态取到 `w0` 立即数的是 503/201/901/502/505/601/1004/603/801/803/902/102/103，没有 202/203/304；另有 4 个调用点的类型是变量，本次未覆盖（不计入结论）。
- 所以：**不要按 `WORKFLOW_REMAINING_2.md` §A.17 把 30410 加进 `_free_exp_cap`**；正确实现是查 204 当前等级的 `parameter_1`。202/203/304 的用途另有系统（未在本轮定位），但都不是这个上限。

---

## 7. C8：失败条件与特殊关卡

### 7.1 lose_type 的真实类型（confirmed，数据）

`lose_type` 只用到 5 种：

| type | 语义（按 §2.2 检查器） | 出现次数 |
|---|---|---:|
| 1409 | 指定 personType 的剩余队数 ≤ N | 406（默认 `500000` = `1,2,3,301,302,303,304,305,7,8,10:0`；`500001` = `301:0`） |
| 1407 | 指定 5031 特殊点位实例数 ≥ N | 91 |
| 1406 | 指定 5031 特殊点位实例数 ≤ N | 7 |
| 1402 | turn ≥ N（超时判负） | 4 |
| 1306 | 指定敌队被击破次数 ≥ N（保护目标，杀了就负） | 1（mission 10830，`6485306:1`） |

- `2302` 不在任何 `lose_type` 中；它只是 `medal_type_silver` 的条件（“累计击破敌队数 ≤ N”）。
- 当前 `_mission_lose_check`（`handlers.py:13306`）的 1407 分支把 `_first_int(args)` 当 5002 点位 id 查归属，是误判；2302 分支也是死代码。

### 7.2 特殊关卡（confirmed，数据）

| 关卡 | mission | win | lose | 备注 |
|---|---:|---|---|---|
| 1-1 | 1 | `win_spot_id=7`（敌方指挥部），`win_type=''` | `lose_type=''` | 官方只靠占点；服务端可保留 HQ/无队 fallback |
| 12-3 | 117 | `9120300` = 1404 arg 2（救 2 人质） | `''` | medal `9120310` = 1303 `9120301:1`（杀敌队 9120301，5002 点位 90128 的 enemy_team_id） |
| 14-1 | 151/156 | `13501` = 1402 arg 2（坚持 2 回合） | `''` | `turn_limit=99`；medal `13502` = 1106 arg 2 |
| 13-7 | 131 | `9130700` = 1404 arg 1 | `''` | medal `9130710` = 2302 arg 0 |
| 12-x 带人质 | 116/119/120/126/131/132… | 1404 或 1101 | — | 1404 的 `hasSaveHostageNum` 是 `MissionAction+0xcc`。**2026-11-02 已接入静态来源**：5002 第 17 列 `hostage_info`（`hostage_id,hostage_hp`）由 `tools/gen_mission_battle_tables.py` 投影到 `map_spots_extra.json`，再写进每条 `spot_act_info` 人质的 `hostage_id/hostage_hp/hostage_max_hp`；`_win_type_check(1404)` 在未收到 `Mission/saveHostage` 时按「我方单位站上人质点」计数；本图无 `hostage_info` 时（11921/11928/11933 等）退化为「敌人全清即完成」 |

服务端 fallback（HQ 被占、无我方梯队、turn_limit）在客户端没有对应证据，但作为服务端兜底可以保留；不要把它们写进 `win_type`/`lose_type` 的语义里。

### 7.3 失败条件实现建议

1. `_mission_lose_check` 重写为 `_win_type_eval(lose_type, direction=lose)`，至少支持 1409 / 1402 / 1406 / 1407 / 1306。
2. 1409 需要 personType → 我方队伍行的映射；`_BATTLE["lost_team_ids"]` 已有部分信息，但 301/305/7/8/10 等类型需要 `_map_spots`/`spot_act_info` 的 team 行类型。
3. 1406/1407 需要特殊点位模拟；服务端没有 `SpecialSpotAction` 数据源，建议显式返回 False/交给客户端，并在报告里标注“不判负”。
4. 1402 用 `_battle_turn() >= N`（已有）；1306 用 `killed_enemy_teams` 计数（与 1303 同源）。

---

## 8. 对 `handlers.py` 的实施清单（按证据）

> 只列改动点，不在本报告改代码。

1. **结果投递（C2）**
   - `mission_abort`（`:14598`）：用 `_mission_result(mid)` 决定 win/lose；win 回 `mission_win_result`，lose 回 `mission_lose_result`。abortMission 是实机唯一结算路由。
   - `mission_battle_finish`（`:14340`）：结果块保留但不再依赖；`_attach_mission_result`（`:13744`）保留在 startTurn/startEnemyTurn/teamMove。
   - `mission_account`（`:14645`）：实机 0 次，可保留兼容但不要当主路径。
2. **5073 求值器（C5/C8）**
   - 新增 `_win_type_eval(expr, direction)`：按 `|` OR、`,` AND、token→5073 行→`type` 分派 §2.2 的检查器；未知 type 返回 False。
   - `_mission_win_check`（`:13243`）改为调用它；移除 1402/1404/1303 的硬编码分支。
   - `_mission_lose_check`（`:13306`）改为调用它；删除 1407/2302 的错误语义。
3. **勋章/评级（C7）**
   - `_mission_silver_ok`（`:13489`）改为对 `medal_type_silver` 列表做 `_win_type_eval`；空串不要默认 True。
   - `_mission_payload`（`:13572`）`medal4` 改为 `silver_ok`，而不是 `rank>=5`。
   - `_settle_mission_win`（`:13715`）`row["medal4"]` 改为 `silver_ok`；`row["medal2"]` 不再由服务端写（官方样本全 0）；`medal1`/`bestrank` 保留。
   - `_mission_rank`（`:13509`）：5158 不参与；保留启发式并加开关。
4. **夜战（C1/C6）**
   - `_night_spots`（`:12840`）字段已够（spot_id/seed/belong）；补 `night_spots` 到所有点位（含空点）。
   - `_enemy_spot_rows`/`_spot_act_rows`/`_fill_missing_spot_rows` 补 `if_random`。
   - `_night_enemy_rows`（`:12582`）字段已覆盖客户端读取；`night_ally` 当前恒 `[]`，有友军图再补。
   - 不要试图在 `fairySkillPerform`/`deploy` 里触发 Show 刷新（客户端无入口）。
5. **机场刷敌（H1）**
   - `_grow_spots`（`:12787`）改用真实 5031 放置数据；在此之前保持 `GF_SUMMON_ENEMY=0`，并把 `special_eft` 当作 5031 id 的分支删除（会误导）。
6. **经验（K2/K3）**
   - `_mission_payload`：补 `every_gun_addExp`（int）和 `after_duplicate1_gun_exp: [{team_id,exp}]`；`add_gun_exp` 只用于自动自律。
   - `_free_exp_cap`（`:13433`）改为设施 204 当前等级 `parameter_1`；`_establish_param(d, 204, 1)`；删除 202+203×10000。
   - MVP/队长乘法：客户端无证据；保留 `GF_MVP_EXP_RATIO` 等开关，默认 1.0，不要写死官方值。

---

## 9. unresolved / 未验证

1. **MVP/队长/好感度的官方乘区与上限**：客户端不存在该公式；服务端也没有官方样本。只能保持现状或做成可配置，不能宣称“已定案”。
2. **1303 vs 1306 的 flags 差异**：两者都用 `CheckDefeatEnemyOr`，`w2` 分别为 0/1；未运行时验证它们对“敌队/友方敌队”的区分。
3. **1406/1407 的胜负方向**：检查器只数 5031 特殊点位实例数；“≥N 判负”与“≤N 判负”的业务含义（保护 vs 阻止出现）需要实机确认。
4. **5158 的实际用途**：本 build 中除 XLua getter 外无消费者；不排除 Lua 运行时动态使用（CDN Lua 未引用）。
5. **`enemy_instance_info`/`ally_instance_info` 的逐字段 schema**：`ReadEnemyTeamData`/`ReadAllyTeamData` 使用字符串 Split，keyscan 只能看到 `'\\'`，未逐字段解出。
6. **night_spots 的 `canSee`/`CannotSee` 与 5030 buff 8 的绑定**：只确认 `get_CannotSee` 过滤，未确认它具体读哪个字段/配置。
7. **5031 special spot 的放置数据**：不在 5016/5002/5031/5030；需要 map asset/运行时。H1 的“哪些关卡有点位”因此只有 forbid 信息（mission 10508 → 900001），没有正向列表。
8. **官方 rank 公式**：客户端只显示服务端 rank；本仓库无官方服务端样本可反推。
9. **运行时 dump 的方法体仅用于本次读取**：未把明文落盘到工作区；若后续要复核，需要同一设备/进程仍在运行时重跑 `dumpdis.py`。

---

## 10. 证据索引（命令/地址）

| 证据 | 命令 / 地址 |
|---|---|
| battleFinish handler 不调 AnalysisMissionResult | `dumpdis.py 0x2168070 0x5d8`；`grep -c AnalysisMissionResult` = 0 |
| battleFinish handler 读取键 | `keyscan.py 144213`（memfix）→ seed / notice_relogin / content / type / notice_id |
| AnalysisMissionResult 调用者 | `find_callers.py 0x2120f18` → 42 hits |
| AnalysisMissionResultReward 调用者 | `find_callers.py 0x2125290` → 2 hits |
| abortMission 读 mission_lose_result | `lit_slot.py 0x7a247e0`；`cellmethod.py 0x7a247e0` |
| abortMission 先 lose 后 win | `dumpdis.py 0x2096874` → 0x2096980 / 0x2096c28 |
| startTurn win/lose 文案 | `lit_slot.py 0x7a04c28` → `梯队占领失败`；`0x7b38b48` → `包围占领胜利` |
| 实机路由计数 | `grep -c "gw Mission/<route>" server/logs/requests.log` |
| win/lose/medal 共用 5073 | `dumpdis.py 0x22b5ecc` → 0x22b61d8 / 0x22b6288 / 0x22b6358 |
| 5073 格式 `|` / `,` | `dumpdis.py 0x22bf8cc`（0x22bf9ac `#0x7c`）；`0x22ceeb0`（0x22cef90 `#0x2c`） |
| type 跳转表 | 0x612801c / 0x6128034 / 0x6128058 / 0x6128080（`struct.unpack('<i')`） |
| 1402/1401 方向 | `dumpdis.py 0x22ce4c0`（cset ge）/ `0x22ce2f4`（cset le） |
| 1404 hostage 计数 | `dumpdis.py 0x22ce850` → `MissionAction+0xcc` |
| 1406/1407 特殊点位 | `dumpdis.py 0x22c9ce4` / `0x22c95ec`；谓词 `0x251bb98` |
| 1409 team num | `dumpdis.py 0x22cdcbc`（cset le） |
| 5158 列/行 | `tables2/5158.json`；`tblsig.py StcFight_success_condition --exact` |
| 5158 无消费者 | `grep FightSuccessCondition symmap.tsv` 仅 XLua 包装 |
| medal4/rank 解析类型 | `dumpdis.py 0x21210b0 0x120` → rank `Convert::ToInt32`；medal4 `get_Bool` |
| Lua medal 映射 | `_cdn_lua/CommonCombatSettlementController.lua.lua:9-13` |
| 官方 L1 medal/rank 交叉 | `server/content/player/l1.json` → `mission_with_user_info` |
| set_Show/CheckSpotsShow 调用链 | `find_callers.py 0x285d7a4`；`find_callers.py 0x20dba70` |
| 夜视半径 | `dumpdis.py 0x20dba70`；`0x28675fc`；`0x285e5f8`；`0x2e21dcc` |
| night/spot 字段 | `rkeyscan.py 0x209b32c ...`；`0x296111c`；`0x337b5e0`；`0x297aabc`；`0x297b128`；`0x297bdd0` |
| 5030 列/行 | `tables2/5030.json`；`tblsig.py StcSpot_buff_config --exact` |
| 5031 列 33 | `tables2/5031.json`；`tblsig.py StcSpecial_spot_config --exact` |
| special_eft 仅 0/1 | 统计 `5002.json`（0=59901, 1=1831） |
| forbid_specialspot 引用 5031 | 统计：1065 token / 1039 命中；mission 10508 → 900001 |
| 特殊点位名 | `special_spot_config.txt`（从 assettexttable.ab 提取） |
| GetMaxGlobalExp=204 | `dumpdis.py 0x21a5ebc` → `mov w0,#0xcc` |
| function skill 求和 | `dumpdis.py 0x21c8b44` → `madd w22,w8,w26,w22` |
| add_gun_exp 非普通任务键 | `revlit2.py add_gun_exp` → 仅 AutoMissionAction |
