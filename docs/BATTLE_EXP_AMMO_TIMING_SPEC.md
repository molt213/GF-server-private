# 1-1 战斗四项修复规格（2026-12-14 调研定案）

工作流消费本文件。每条含：官方口径（证据）、当前实现的偏差、要改成什么、验收判据。
三项硬指标判据见 `tools/battle_evidence.py`；回归门见 `tools/regression_check.py`。

---

## A. 经验三层（人形 / 全局 / 指挥官）——全量对齐官方

### A1 人形经验（每把参战枪获得值）

官方公式（GFwiki「经验值」页，逐条抄录）：

```
普通作战经验 = 基础经验 × 队长加成 × MVP加成 × 衰减系数 × 编制加成 × 誓约加成
  队长加成 = 1.2（队长）
  MVP加成 = 1.3（battleFinish 请求的 mvp 字段给的那把枪）
  编制加成 = ½(编制 + 1)   // 编制 = L1 gun_with_user_info.number（扩编数）
  誓约加成 = 2（已誓约）
  系数不生效时按 1
  基础经验 = 5016.exp_parameter × 10（1-1=120，与 GFwiki 章节表逐关吻合）
```

等级衰减（同页）：

```
设 关卡的衰减等级 D（候选列：5016.recommend_gun_level / difficulty_recommend，P0 对照实机定）
超出 = gun_level − D
超出 0–9   → ×0.8
超出 10–19 → ×0.6
超出 20–29 → ×0.4
超出 30–39 → ×0.2
超出 ≥40   → 该枪本场固定 10 经验（不再乘任何系数）
```

当前实现：`_mission_exp` 给所有枪同一个 `exp_parameter×10×倍率`，无编制/队长/MVP/衰减/誓约。
要改成：按参战枪逐把算，产出 `add_gun_exp[]`（每行 {gun_id, exp}），队长/MVP 来自请求
（battleFinish 有 `mvp`，队长 = 部署行的 position/队长标记，需在 P0 用一局日志确认字段）。

### A2 全局经验（free_exp）

官方口径（本地 `server/data/stc/furniture_establish_info.json` 与 GFwiki 资料室页逐值吻合）：

```
202 无人机控制台 = 未满级人形获取全局经验%：lv0 3 → lv1 4.5 → lv10 20
203 操作台       = 满级人形获取全局经验%：  lv0 25 → lv1 30 → lv10 100
204 资料桌       = 全局经验存储上限：        lv0 360000 → lv10 1920000
```

玩家当前存档（实测 l1.json）：202=lv10(20%)、203=lv10(100%)、204=lv10(1920000)。

```
free_exp = Σ_参战枪 [ 该枪本场经验 × rate ]
rate = 203.parameter_1/100  if 该枪满级
       202.parameter_1/100  otherwise
满级判定 = gun_level 达到当前上限（100；if_modification 时 110/120），即 UI 的「已达等级上限」
最终入账按 204.parameter_1 钳位（现有 _add_free_exp 保留）
```

当前实现：`free_exp = user_exp × game_config auto_mission_exp(50%)` —— 基准与比例都不对。

### A3 指挥官经验（user_exp）

官方逐关定值（GFwiki 章节表，代码注释里已有）：1-1=50、1-2=450、1-3=500、1-4=550、
1-5=500、1-6=700、1-1E=800；9 章以后无公开数据。

实现：建 `DICT`（campaign,sub,if_emergency → value），命中则用它；未命中回退
`exp_parameter × 10`（现口径），并在日志里标 fallback。

---

## B. 弹药消耗：每战 1 格 = 20%

事实链：
- 显示层：弹药 = L1 ammo × 2；口粮 = L1 mre 原值（历史实测）。1 格 = 2 显示单位 = 20%（满 5 格 / 10 单位）。
- 当前常量 `GUN_SUPPLY_AMMO=20 / GUN_SUPPLY_MRE=20`（第 53 轮为绕开「弹药耗尽」拦门抬高），
  导致弹药显示 40/10 恒满 → 用户看到「不消耗弹药」，口粮却在掉。
- 每战账本 `-1/-1` 本身是对的。

要改成：
1. 部署补给把 ammo/mre 归位到 **5 / 10**（真实容量）。
2. 每战仍扣 `-1/-1`（显示 -2/-1 = -20%/-10%）。
3. 复核并校准「弹药耗尽」拦截：账本 4 时被拦是历史现象，需确认阈值语义
   （可能是客户端按「本次需要 ≥2 格」判断），若会拦死 5 连战，补给点/机场自动补给必须先走。
4. P0 受控实测确认显示公式与阈值：改 L1 → 进关看面板 → 打一局 → 再看出击是否被拦。

---

## C. 占领时序：endTurn 立刻算梯队占领，startTurn 只算包围占领

事实链：
- 服务端 `mission_end_turn` 已调 `_settle_spot_capture`（落库 + pending）；
  但 `mission_start_turn` **又调一次** `_settle_spot_capture` 兜底，然后才 `_settle_surround`。
- 客户端白天图唯一的归属变化消费入口 `MissionAction::ReadChangeSpot` 只挂在
  `Mission/startTurn`（RequestStartTurnHandle）；endTurn 响应白天图不读 `new_spot_change`，
  只有夜战走 `AnalysisNightSpots`。
- 所以视觉上「梯队占领 + 包围占领」都在 startTurn 一起变。

要改成：
1. 服务端：`mission_start_turn` 不再调用 `_settle_spot_capture`（只 flush pending），
   只做 `_settle_surround`。梯队占领唯一结算点是 endTurn（teamMove/battleFinish 的
   pending 逻辑保留，统一在 endTurn/startTurn flush）。
2. 客户端热修（`tools/_lua_new/commonaudio_pcall.lua` 追加）：让 endTurn 响应也触发一次
   白天图归属重画。落点优先 `DeploymentController::RequestEndAllFriendTurnHandle`
   （夜战已经在该 handle 里消费 night_spots），用 ReadingChangeSpot/AnalysisDaySpot 同构调用，
   把 endTurn 响应里的 `new_spot_change` 应用掉。P0 先确认该 handle 的可挂点与调用顺序。
3. 回归：合围仍必须只在 startTurn 结算，胜负仍只在 startTurn/startEnemyTurn 投递（H5）。

---

## D. 结算面板「×」图标（BATTLE SETTLEMENT 右侧妖精框）

已知：
- 面板 = `CommonCombatSettlementController`（字段 imageGet / imageRankGrounp /
  imageBattleScore / textFreeExp / goExpDetail0-3 / goEchelonInfo / isDisplayRank），
  右侧妖精区 = `BattleResultController`（fairyPic / imgFairyMask / textFairyLevel / textFairyExp）。
- 方法体在磁盘是密文（0x234276c 实测解出 0 条合法指令），**静态反汇编不可用**。
- 既有埋点 `result_open win=0` 是伪值（xLua 读不到 self.gameWin），不能当判据；
  另有 `result_rank` 事件可用。

做法（本工作流内）：
1. 在客户端热修里追加**只读探针**（事件名 `settle_probe`）：在 `ShowSettlement` 内打印
   `missionResult` 的 rank/win/medal4/type 与候选 Image 的 `sprite.name` / `gameObject.activeSelf`。
2. 实机打一局胜利，抓 logcat。
3. 依据探针输出决定修法（服务端补字段 or 客户端按 rank 设置图标），再实现。

---

## 验收（缺一不可）

1. `python -m py_compile` 全绿（server/handlers_impl/*.py）。
2. `python tools/regression_check.py` 全绿（现有断言一条不许红；红即回滚该项）。
3. `tools/battle_evidence.py --dir <本窗口证据>` 的 H1/H2/H4/H5/H6 全 PASS。
4. 实机 1-1（mission 5）一局：面板显示「指挥官经验 +50」量级、全局经验按 20%/100% 折算、
   弹药条每战 -20%、口粮每战 -10%；结束回合后点位立刻变蓝、下回合开始只出包围占领。
5. 设备与仓库代码哈希一致（battle.py / battle_settle.py / lua 补丁）。
6. 推私有库走 `tools/gh_mirror_push.py`（Mimosa 闸门会拦 git push，属已知假阳性）。
