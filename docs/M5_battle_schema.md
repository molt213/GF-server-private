# M5 战斗 schema 侦察（B1，2026-10-02）

## 0. 结论

战斗端点**没有独立的 Request* 类**（typed_fields 里搜不到 RequestStartMission 等），
请求在 **DeploymentController 里手写 LitJson**（方法体在磁盘上可读，未加密）。
线格式已从反汇编解出（§1）；其余端点的取法见 §3 的方法地址表。

## 1. StartMission（实机出击）—— 线格式（反汇编定案）

`DeploymentController::RequestStartMission`（VA 0x20973a4）里 `LitJson.JsonWriter` 的键序：

```json
{
  "mission_id": <int>,              // GameData.currentSelectedMissionInfo.id
  "spots": [                        // 部署（MissionFix）阶段落位
    { "team_id": <int>, "spot_id": <int>, ... }
  ],
  "squad_spots": [ ... ],           // 人形/小队级落位
  "battleskill_switch": <...>       // 技能开关
}
```

（"spots" 在方法里写了两处 —— 有一段条件分支；"squad_with_user_id" 也出现在同段，
是 spots/squad_spots 项内字段之一。）

## 1b. 其余端点的线格式（同法已解）

- **FriendTurn**（`DeploymentController::RequestFriendTurn` 0x20cb08c）：
  `{friend_team_id, from_spot_id, to_spot_id, hp_percent, hostage_id, hostage_hp}`
- **WithDraw**（0x208ead4）：`{spot_id, ...}`（另有 UI 文案"未选中队伍"做前置校验）
- **AbortMission**（0x20966b4）：**响应**读 `mission_lose_result` / `guns_in_coinMission`
  / `id` / `life`（*Handle 在同段），即中止结算走 `mission_lose_result` 块
- **MoveTeam**（0x20baf50）/ **StartTurn**（0x20c6044）：方法体前半是守卫
  （`CheckExpirationTime` / Lua 热修桥），JSON 由更深的共享构造器写；
  扫描到 MoveTeam 段内有 `type5_score`。**待续**：用 `stop_ret=False` 扫全段
  （本次已确认 `dis(va, n, stop_ret=False)` 能穿透守卫分支的早期 ret）。

## 2. 已知的战斗方法地址（DeploymentController，symmap 可查）

| 方法 | VA | 说明 |
|---|---|---|
| RequestStartMission / Handle | 0x20973a4 / 0x209b32c | 出击 |
| RequestMoveTeam / Handle | 0x20baf50 / 0x20bb104 | 移动 |
| RequestStartTurn / Handle | 0x20c6044 / 0x20c63c0 | 回合开始 |
| RequestFriendTurn | 0x20cb08c | 友军回合 |
| RequestWithDraw / Handle | 0x208ead4 / 0x208f038 | 撤退 |
| RequestAbortMission / Handle | 0x20966b4 / 0x2096874 | 中止 |
| RequestAccountMission | 0x20963c8 | 结算 |
| RequestHexHandle | 0x207d394 | 格子点击回包 |
| RequestCheckSquadBattleHandle | 0x20adf14 | 战斗校验（弹结算？） |

另外的 Request* 类（typed_fields 有字段表的）：`RequestMissionFix`(7 字段)、
`RequestEndAllFriendlyTurn`、`RequestStartEnemyTurn`、`RequestEnemyTurnMove`、
`RequestEndEnemyTurn`、`RequestAllyTeamStartTurn`、`RequestTheaterBattleStart/Finish`、
`RequestDefenseTrialMissionStart/BattleStart/BattleFinish`、`RequestBOBreakoutStartMission`。

## 3. 下一步（B2/B3 的取数顺序）

1. 用 `dis_tool.py` 按 §2 的 VA 逐个解 `Request*` 的 JSON 键（同 §1 手法：
   找 `WritePropertyName` 前的字面量）。
2. 用 `SuccessJsonHandleData`/`*Handle` 反查响应键（战斗结算的字段矿：
   `BattleResultController`(91 字段)、`AutoMissionSettlementController`(86)、
   `MissionAction`(233)、`MissionInfo`(181)）。
3. 服务端状态层：L1 的 `mission_act_info`/`spot_act_info` 现为 null（待激活），
   `mission_with_user_info`(2431 行)/`mission_key_with_user_info`(1059 行) 是地图数据。
4. 实机：出击一次，用 `logcat -s Unity:V` 抓真实请求/回包，按 crashlog 迭代补键。

## 3b. 战斗界面首探（实机，2026-10-02）

打开 战斗 → 作战任务（EP.01 零/苏醒，难度 普通/紧急/夜战）时客户端**零请求**
（数据全来自 L1），但日志暴露两个缺口：

- `daily_pass 表没有开放时间的配置` —— 客户端读 `daily_pass_list`（metadata 里确有该字面量；
  L1 与四个响应样本都没有这个键）。**判断：不是缺端点，而是 STC 侧**——
  stc_package.zip 里 5040/5041.stc 正是 gfport 解析失败的 2 张表（parsed 248/250），
  daily_pass 大概率是其中之一；且真表的时间窗是旧版本（今天 2026-10-02 落在窗外）也会报这句。
  下一步：解 5040/5041 的列结构（STC 容器格式 M9 已通），把开放时间窗平移到当前。
- `SetCurrentCampaignAsDefault Night/14` + `不存在 "Pics/Title/chapter14" 资源` ——
  客户端默认落到第 14 章（玩家进度晚），该章标题图不在我们的资源集里
  （android3060 只有 `resourcetitle.ab` 一个 title 包；需确认它是否含 chapter14 精灵）。

→ B2/B3 开工前先补：① `daily_pass` STC 表（从 gfport tables2 拷）；② 章节标题图
（检查 android3060 里 `resource...` 与清单是否含 chapter*；缺则走重打包补）。
点"普通"没反应的原因大概率是任务列表没渲染出来（标题图缺失导致列表项构建中断）。

## 4. 风险

- 敌回合若必须服务端算：`battle_movement_info`（358 行 STC）是最小 AI 的数据源；
  也可先试"客户端自己算完上报"的口径（实测定）。
- 结算（battleFinish/ResultMission）字段多，逐键补齐；缺键会弹"程序运行错误"强制重登
  （见 M5_progress.md §3）。
