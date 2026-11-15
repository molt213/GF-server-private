# WORKFLOW_FIX_REPORT_4（第五轮实机复测 / shots_r5）

- 日期：2026-10-20
- 工作区：`D:/claude/gf`；服务端工作目录 `D:/claude/gf/gfserver`
- 报告范围：29 项验收条目（1–29）
- 本轮实机阶段：战斗轮、工厂轮、采购建筑轮；另有一轮对照复核（review）
- 截图目录：`gfserver/docs/shots_r5`（本轮实机截图，已于本报告阶段按清单清理）
- 说明：本轮报告的编号是 `_4`，但实机截图目录与代码注释使用 `r5/第五轮` 命名；两者指同一轮实机复测（报告序号 4 / 实机轮次 5）。

> 证据口径：本报告由本阶段汇总四个阶段（战斗、工厂、采购建筑、复核）的原始 verdict，并做了只读复核：截图文件存在性/大小/mtime、`requests.log`/`mission_bodies.log`/`l1.changes.log`/`crashlog.txt` 行号与内容、`l1.json` 当前值、`handlers.py` 当前行号、`py_compile`、`verify_plan2.py`、进程启动时间与监听端口。**本阶段没有操作 adb，没有重启服务端，没有任何出网请求。** 4 张关键截图（s4_i19_23_retry_2s、s4_i19_26_result、s4_i1_5_3s、s4_i28_12）由本阶段亲自查看；其余截图画面描述引自对应阶段 verdict，并已核验文件真实存在。

---

## 1. 结论摘要

### 1.1 计数

| 结论 | 数量 | 条目 |
|---|---:|---|
| 通过 | 19 | 2、5、7、8、9、10、12、13、15、16、17、18、21、22、23、26、27、28、29 |
| 失败 | 4 | 1、4、19、25 |
| 阻塞 | 3 | 11、14、24 |
| 未覆盖 | 3 | 3、6、20 |
| **合计** | **29** | |

通过项细分：

- 本轮实机通过：11 项（2、7、8、9、10、18、21、22、23、28、29）
- 本轮代码级通过：1 项（5，只读确认，无截图）
- 沿用第三轮实机通过：2 项（13、15）
- 沿用第三轮机器通过：5 项（12、16、17、26、27）

本轮实际复测 19 项；沿用第三轮 10 项（3、6、11、12、13、15、16、17、26、27）。

### 1.2 29 项全量状态表

> “来源”列：`本轮` = 本轮有实机/代码级结论；`沿用` = 本轮未复测，沿用第三轮结论（`WORKFLOW_FIX_REPORT_3.md` / `workflow_fix_status_3.json`）。

| ID | 项目 | 本轮结论 | 来源 | 关键证据 |
|---:|---|---|---|---|
| 1 | 采购过场动画 | 失败（实机） | 本轮 | s4_i1_5_3s.png 纯黑+「跳过」；`requests.log:161058-161060` Dorm/gasha_draw 200/249B；占位 usm 0 字节 |
| 2 | 夜战视野规则 | 通过（实机） | 本轮 | s4_i8_32/34 有 HG 视野光圈；s4_i14_4 无 HG 提示；`verify_plan2 --item 2` SKIP（服务端无杠杆） |
| 3 | 剧情显示 | 未覆盖 | 沿用 | 第三轮未覆盖；本轮未实机 |
| 4 | 友军按预设策略移动 | 失败（实机） | 本轮 | `requests.log:160474` mission 131 `ally_spots=[]`；s4_i4_11–15 无蓝色友军；`verify_plan2 --item 4` 仅单元级 PASS |
| 5 | 退出续战（GF_RESUME 默认值） | 通过（代码级） | 本轮 | `handlers.py:13666` 默认 "0"；`handlers.py:13930` 默认 heuristic；env 输出 NO_GF_ENV |
| 6 | 机场刷敌 | 未覆盖 | 沿用 | 第三轮未覆盖；本轮未实机 |
| 7 | MVP / 队长经验加成 | 通过（实机） | 本轮 | s4_i7_1 结算「指挥经验51」；`l1.changes.log:3103` Mission/win rank=4 exp=51 free=25；`verify --item 7` SKIP（mult=1） |
| 8 | 夜战有视野不显示敌人 / AnalysisNightSpots 崩溃回归 | 通过（实机） | 本轮 | s4_i8_45 第2回合结算；`requests.log:160679-160687`；crashlog 无新增 AnalysisNightSpots |
| 9 | 胜利判负 / 结果投递 | 通过（实机） | 本轮 | s4_i9_1 结算；`requests.log:160405` startTurn 1121B、`160637-160639` abort 200/321B；`l1.changes.log:3082/3103` |
| 10 | 每关胜利条件（5073） | 通过（实机） | 本轮 | s4_i9_8 简报「坚持到第2回合」；s4_i8_45 结算；`verify --item 10` PASS |
| 11 | 卓越评级 | 阻塞 | 沿用 | 第三轮阻塞；官方 S/A/B/C 公式无来源 |
| 12 | 失败条件 | 通过（机器） | 沿用 | 第三轮机器通过；本轮修复门禁重跑 `verify --item 12` PASS |
| 13 | 1-1 / 12-3 选队卡死 | 通过（实机） | 沿用 | 第三轮实机通过；本轮未复测 |
| 14 | 空降妖精释放 | 阻塞 | 本轮 | s4_i14_9「没有符合要求的目标点」；本轮空降期间 0 条 `fairySkillPerform`；`verify --item 14` handler PASS |
| 15 | 计划模式白色地格 | 通过（实机） | 沿用 | 第三轮实机通过；本轮未复测 |
| 16 | 所有妖精技能 / 技能等级 | 通过（机器） | 沿用 | 第三轮机器通过；本轮未复测 |
| 17 | 全局经验三建筑（设施上限） | 通过（机器） | 沿用 | 第三轮机器通过；本轮未复测 |
| 18 | 低级建筑名称/模型/升级/效果 | 通过（实机） | 本轮 | s4_i18_15/18/27/28/29/36；`requests.log:161161-161163`、`161242`（40B 明文 ack）、`161245`；L1 行 10210 与备份逐字段一致 |
| 19 | 捕获概率（收归十连结果页与 long 异常回归） | 失败（复核推翻） | 本轮 | s4_i19_23_retry_2s 为全屏 EMP（本阶段亲看）；s4_i19_26_result 回地图、无结果列表；19:10:10 duplicate id；21:25:50 修复未加载（进程 20:42:39 启动） |
| 20 | 捕获失败补偿 | 未覆盖 | 本轮 | 三次抽取 `failed=[]`，无失败样本；`verify --item 20` PASS（机器） |
| 21 | 火神单抽/十连与全池 | 通过（实机） | 本轮 | s4_i21_4_slider1b 1/134；`requests.log:160899/160902`；605 144→134→133；十连含 BOSS 1030 |
| 22 | 内核商店兑换 | 通过（实机） | 本轮 | s4_i22_9 确认框、s4_i22_13 结果；`requests.log:160911/160920`；item512 170→155→140；19:23:27 崩溃后已修 |
| 23 | 模拟作战扫荡与 item 511 | 通过（实机） | 本轮 | s4_i23_21「指挥官经验 x1」；`requests.log:160965`；`l1.changes.log:3126-3127`；item511 3→4 |
| 24 | 装备强化连续喂养 | 阻塞 | 本轮 | s4_i24_13 自动选择后「确定」无响应；`160965` 之后 `Equip/eatEquip` = 0 条；L1 经验未变 |
| 25 | 妖精制造 SLOT01 与快速建造到账 | 失败（实机） | 本轮 | s4_i25_7 SLOT01 正常；`requests.log:161010` Fairy/develop 200/3173B；crashlog 20:04:39 `Fairy.SetQuality` NRE；客户端停在批量弹窗 |
| 26 | 不同公式不同池 | 通过（机器） | 沿用 | 第三轮机器通过；本轮未复测 |
| 27 | 同公式输出变化 | 通过（机器） | 沿用 | 第三轮机器通过；本轮未复测 |
| 28 | 2025 池预览的 3/4★ 家具与翻页 | 通过（实机） | 本轮 | s4_i28_5/6/7 纵向滚动；s4_i28_11 4★「九年如歌」；s4_i28_12 3★「LOFT」（本阶段亲看） |
| 29 | 采购兑换券 +1 回归 | 通过（实机） | 本轮 | s4_i29_2「兑换券x1」；item42 248→249；`l1.changes.log:3138-3139` |

---

## 2. 逐项证据

### 2.0 环境与门禁（本阶段实跑）

| 检查 | 命令 | 结果 |
|---|---|---|
| 语法编译 | `cd /d/claude/gf/gfserver && python -m py_compile server/handlers.py server/gfserver.py server/state.py` | `PY_COMPILE_EXIT=0` |
| 只读验收器 | `python tools/verify_plan2.py` | `VERIFY_EXIT=0`；`TOTAL=33 PASS=25 FAIL=0 SKIP=8`；`L1_UNCHANGED=True` |
| L1 只读哈希 | verify_plan2 输出 | `l1.json=f83b07c7…5292`，前后一致 |
| 服务端进程 | `netstat -ano` + PowerShell `Get-CimInstance Win32_Process` | PID 41992 监听 `127.0.0.1:80/443`；CreationDate `2026/10/20 20:42:39` |
| handlers 版本 | `stat` | `server/handlers.py` mtime `2026-10-20 21:25:50`，20612 行，SHA256 `34c51aa79782fc77a31a67cd5e3c230398fd905ef8ece8cfa1c1a83ccb992c52` |

> **重要状态**：进程 PID 41992 启动于 20:42:39，早于 handlers.py 的 21:25:50。也就是说，21:25:50 落地的「19 结果页渠道修复」（`info = ... if draw_type != 1` / `prize_info` 分支）当前**未被运行中的服务端加载**。下一轮实机复测 19 前必须先重启服务端。

> `verify_plan2.py` 的 8 个 SKIP 为 1、2、3、5、6、7、11、18；其中 19、21 等只做静态/概率断言，不代表实机结果页。

### 2.1 战斗轮

#### 2（夜战视野规则）— 通过（实机）

- 截图：`s4_i14_4.png`（14-1 选队提示「该梯队中没有手枪(HG)，在夜战地图中没有视野！」）、`s4_i8_32.png`、`s4_i8_34.png`（带 3 把 HG 的梯队部署后有视野光圈）。
- 日志：`requests.log` 无 `show`/`nightView` 相关请求，只有 startMission/endTurn 等；`verify_plan2 --item 2` = SKIP（handlers AST 无 show/nightView 写路径）。
- `handlers.py` 当前 `_night_spots` 在 `13546` 起，夜战点位 `spot_id`/`belong` 写入在 `13593-13594`；服务端只提供点位数据，视野由客户端计算，本轮未改。
- 限制：照明妖精不可用（梯队 1=空降、梯队 2=炊事），照明前后刷新未测；本轮结论只覆盖「无 HG 无视野 / 有 HG 有视野」与无服务端请求两点。

#### 4（友军按预设策略移动）— 失败（实机）

- 截图：`s4_i4_11.png`（第 1 回合）、`s4_i4_12.png`（第 2 回合）、`s4_i4_13.png`（第 2 次敌方回合 PHASE OF 铁血）、`s4_i4_14/15.png`（第 3 回合）、`s4_i4_17/18.png`（终止结算）。全图只有红色「攻性防壁」敌军，没有蓝色友军出现或移动。
- 日志（本阶段核对并纠正 verdict 的行号）：mission 131 的 startMission 在 `requests.log:160474`（`resp=897B`），请求体 `ally_spots=[]`、`mission_ally_spots=[]`；`mission_bodies.log:16552-16553`（`[10-20 15:04:18]`）同样为空。verdict 写的「160676 附近」实际是 endTurn（`requests.log:160676`），不是 startMission。
- `verify_plan2 --item 4` = PASS，但只是单元级：`GF_ALLY_MOVE_AI=101,103`，桩路由 1-2-3 下 103→2、101→2；实机症状未消除。
- 根因（第三轮反汇编结论，本轮未改）：友军队伍由客户端 `DeploymentBackgroundController::RequestMissionCombinationHandle` 用本地 SpotInfo 创建；`mission_combination_info` 不消费 ally 键。服务端 `map_spots.json` 的 6 列格式丢掉了 5002 的 `ally_team_id`，`handlers.py` 内没有 131 的 10 个友军落点可合成；要补必须重生成地图数据（超出「只改 handlers.py」）。
- 本轮仍修了响应 schema：`_ally_instance_rows` 改为 `{实例id: 行}` 字典并补齐无 Contains 守卫的键（`handlers.py:13365` 起，返回 `out[str(iid)]` 在 `13394`），避免请求带 `mission_ally_spots` 的关卡在 `ReadAllyTeamData` 的 `get_Keys` 处抛 not a dictionary。该项实机未验。

#### 7（MVP / 队长经验加成）— 通过（实机）

- 截图：`s4_i7_1.png`（胜利结算：指挥经验 51、作战评级笑脸；未出现 MVP/队长加成项）。
- 日志：`l1.changes.log:3103` `2026-10-20 17:20:31 Mission/win mid=151 rank=4 exp=51 free=25`；`3082` 为 14:30:04 的同类胜利。
- 当前 L1 `mission_with_user_info[151]`：`counter=6`、`win_counter=3`（本轮两次胜利累积）。
- `verify_plan2 --item 7` = SKIP：`_mission_exp(101)` 的 `mult=1`，函数体无 MVP/队长/好感乘区。`handlers.py:14504` 为 `_mission_exp`，`handlers.py:14440` 为 `_mission_exp_multiplier`。
- 限制：结算面板只显示指挥经验，未出现单独的人形经验明细；verdict 引用的 `battle_state.json last_result` 已在 18:18 被后续 abort 覆盖（当前为 lose/151/turn1），因此该字段无法在报告时点复读，胜利事实以 `l1.changes.log` 与截图为准。

#### 8（夜战崩溃回归 / AnalysisNightSpots）— 通过（实机）

- 截图：`s4_i8_45.png`（第 2 回合 startTurn 后「成果结算 隐秘行动 指挥经验51 战斗回合2 作战评级笑脸」）；`s4_i8_43/49.png` 为夜战地图/照明前后画面。
- 日志：`requests.log:160679-160687` 完整序列 `endTurn 200/665B → startEnemyTurn 200/1493B → endEnemyTurn 200/665B → startTurn 200/1089B`；首胜链路 `160405` 附近 `startTurn resp=1121B`。
- 崩溃回归：`crashlog.txt` 中 `AnalysisNightSpots` 仅 1 处旧栈（`crashlog.txt:11766` 起 `[2026-10-19 19:44:30]`，栈帧在 `11787`）；本轮 14-1 两次战斗后无新增。verdict 记录当时 crashlog 为 3710926B/mtime 10-19 22:18；**报告时点** crashlog 已因后续工厂/采购阶段增长到 3812824B/mtime 20:35:29，新增 4 条（19:10 重复 id、19:23 KeyValuePair、20:04 Fairy NRE、20:35 establish error），但没有 AnalysisNightSpots 新条目。
- 代码：`_night_spots` 在 `handlers.py:13546`，`belong=str(...)` 在 `13594`，`spot_id=int(sid)` 在 `13593`；`verify_plan2 --item 8` = PASS（mission151 night_spots=24、belong 全 str、night_enemy=20）。
- 限制：敌人始终以红色未知圆点显示（3HG 梯队也一样），未拍到「以队伍形式显示」；无照明妖精，照明前后刷新未测。

#### 9（胜利判负 / 结果投递）— 通过（实机）

- 胜利侧：`s4_i9_1.png`（第 2 回合结算）；`requests.log:160405` startTurn 200/1121B、`160685-160687` startTurn 200/1089B；`l1.changes.log:3082`（14:30:04）与 `3103`（17:20:31）均记录 `Mission/win mid=151 rank=4 exp=51 free=25`。
- abort 侧：13-1 mission 131 第 3 回合终止，`requests.log:160637-160639` `Mission/abortMission 200 resp=321B`，`s4_i4_17/18.png` 显示「成果结算 既往I 指挥经验0 战斗回合3 据点占领3/35 作战评级哭脸」；14-2 mission 152 第 1 回合终止 `abortMission 200` 后直接回列表（`s4_i9_12.png`），无错误弹窗。
- `verify_plan2 --item 9` = PASS：mission 1 占 win_spot=7 → win_check3=(True,'captureHQ')；abort 键含 `mission_win_result`；`_normalize_mission_payload` 的 `getcoin` 无条件转 str 在 `handlers.py:14702`。
- 限制：`battle_state.json` 在 18:18 被后续 abort 覆盖为 lose/151/turn1，无法在报告时点复读 verdict 记录的 win payload；胜利以 `l1.changes.log` + 截图 + mission151 计数器为准。

#### 10（每关胜利条件）— 通过（实机）

- 截图：`s4_i9_8.png`（14-2 简报「回合限制 坚持到第2回合」）、`s4_i8_45.png` / `s4_i9_1.png`（第 2 回合触发结算）。
- 日志：`battle_state.json` 的 `win_type_ids=[13501]`（1402 arg2，报告时点仍可从缓存读到该键）；`verify_plan2 --item 10` = PASS（151 turn1 False→turn2 True）。
- 代码：胜利条件求值入口 `_mission_exp(mid, ctx)` 在 `handlers.py:14504`。
- 限制：13-1 mission 131 简报显示「救援人质 (0/1)」（`s4_i4_9.png`），本次未完成人质条件，1404 分支未实机验证。

#### 14（空降妖精释放）— 阻塞

- 截图：`s4_i14_9.png`：点「释放」后客户端提示「取消妖精技能目标选择！/没有符合要求的目标点」。
- 日志：本轮空降尝试期间 `requests.log` 无 `Mission/fairySkillPerform`；最后一次该请求在 `requests.log:159166`（`mission_bodies.log:15946`，`[10-19 19:43:46]`，1510 照明），本轮没有到达服务端。目标过滤在客户端 5046/SpotInfo 侧完成。
- `verify_plan2 --item 14` = PASS（handler 级：cfg=901 校验源点/route 后把 team_id=5 从 spot2 搬到 spot4），但实机未覆盖；handler 路由在 `handlers.py:16630`（`Mission/fairySkillPerform`）。
- 结论：本图无合法空降目标点，handler 无法实测，记阻塞。

### 2.2 工厂轮

#### 19（捕获概率 / 收归十连结果页与 long 异常回归）— 失败（复核推翻）

- 截图（本阶段亲看）：
  - `s4_i19_23_retry_2s.png`（mtime 19:15:13，2113950B）：全屏红色 EMP 演出，仅右上角「跳过」，不是结果页；
  - `s4_i19_26_result.png`（19:15:45）：点跳过后回到地图，显示「剩余敌人 61/100」与底部「剩余敌人 41/100」，没有逐单位「获得」列表/结果页。
- 日志：19:15:10 十连 `requests.log:160899` 200/1077B；19:17:34 单抽 `160902` 200/893B；`l1.changes.log` 19:15:10 的 won 含 BOSS 1030，19:17:34 单抽 3009。
- long 异常回归：19:10:10 首次十连（`requests.log:160890` 200/1153B）后 `crashlog.txt:11867` 报「数据中存在重复id！12557193」（`[2026-10-20 19:10:10]`，`11852`）；19:15/19:17 两次抽取后 crashlog 无新的 InvalidCastException（报告时点 crashlog 后续新增的是 19:23/20:04/20:35 的其他条目）。
- 代码现状：`handlers.py:5715` 在 `draw_type != 1` 时把中奖单位全部放入 `sangvis_info`，`5749-5754` 只有 `draw_type==1` 的非 BOSS 走 `prize_info` 的 `sangvis_list`；但 `handlers.py` mtime 21:25:50 晚于服务端进程启动 20:42:39，当前运行实例未加载该修复。
- `verify_plan2 --item 19` = PASS 仅证明 5097 成功率（普通/精英/BOSS），不校验结果页，也不校验响应 JSON 形状。
- 结论：按复核意见，原「通过」不成立——实机没有出现收归十连结果页，`s4_i19_23/25/26` 只能证明「EMP 演出→跳过→回地图」。21:25:50 的渠道修复尚无实机证据，下一轮必须重启服务端后复测。

#### 20（捕获失败补偿）— 未覆盖

- 三次抽取（19:10 十连、19:15 十连、19:17 单抽）在 `l1.changes.log` 中均为 `failed=[]`，没有失败样本，因此没有出现 `trans_num`/606 补偿提示。
- `verify_plan2 --item 20` = PASS（5097 精英 trans_num=606:50,606:50；默认每次失败 606×50），但这是机器断言；补偿包构造在 `handlers.py:5286-5300`（`_gasha_compensation`）。
- 按要求记「无失败样本 / 未覆盖」，不判失败。

#### 21（火神单抽/十连与全池范围）— 通过（实机，仅限抽取与扣费）

- 截图：`s4_i21_4_slider1b.png`（「进行一次 1 连装定向轰炸」1/134，区域简报 3★0/1、2★11/28、1★30/71）；`s4_i21_5_confirm_1s.png`（十连确认后的演出画面）。
- 日志：`requests.log:160899` 十连 `draw_param=10` 200/1077B，605 144→134；`160902` 单抽 `draw_param=1` 200/893B，605 134→133。当前 L1 item605=133。
- 全池：`l1.changes.log` 19:15:10 的十连 won 末项 `id=1541001,sangvis_id=1030,reward_type=1`（BOSS），证明 `draw_type=2` 从整池（含 BOSS）抽取；单抽返回 3009。
- 限制：与 19 相同的「EMP→跳过→回地图」现象，没有逐单位结果页；本项标题是池/扣费，故仅在该范围内判通过，不把结果页算作本项证据。

#### 22（内核商店兑换）— 通过（实机）

- 截图：`s4_i22_3_mall_try3.png`（内核商店，23 项，超星内核 170/暗星内核 29025）、`s4_i22_9_row2_bottom.png`（突击成长存储碟x50 确认框「消耗15」）、`s4_i22_13_result2.png`（兑换后返回地图，顶部「兑换 155」）。
- 日志：`requests.log:160911` 第一次 `Sangvis/exchangeMall` 200/245B；`crashlog.txt:11881`（19:23:27）新增 `InvalidCastException: Unable to cast object of type 'KeyValuePair`2' to type 'JsonData'`（栈帧 `RequestSangvisExchangeMall.SuccessJsonHandleData` 在 `11897`），原因是 `prize` 发成了单个对象。修复后 `requests.log:160920` 第二次 200/249B，crashlog mtime 停在 19:23:27，无新增。
- L1：item512 由 170→155→140（当前 140）；`l1.changes.log:3122-3124` 两次记 `exchangeMall [('2289',1)] -> [{"skin":4204,"num":1}]`。
- 代码：`handlers.py:6350` `"prize": [_sangvis_mall_got_package(got)]}`（数组）。
- 限制：客户端顶部显示「兑换 155」，比服务端 L1 的 140 滞后一次兑换；这是客户端刷新问题，已在复核中披露。

#### 23（模拟作战扫荡与 item 511 奖励面板）— 通过（实机）

- 截图：`s4_i23_12_stage.png`（经验特训/高级训练/作战设置）、`s4_i23_17_count1.png`（数量 1，扫荡耗材 3）、`s4_i23_19_sweep.png`（确认框「花费3点超导动能…进行1次战役」）、`s4_i23_21_confirm_shift.png`（「完成了1次扫荡，获取下列道具 / 指挥官经验 x1」）。
- 日志：`requests.log:160965` `Mission/simulation` 200/133B，req `{m_type:1,m_id:1103,count:1}`；`l1.changes.log:3126-3127` 19:38:24 记录 `item_ids="511-1"`、`cost=3`；L1 item511 3→4，超导动能 108→105。
- 口径：item 511 的名称为「指挥官经验」（5000 表 511 行 type=4/code=Exp；assettexttable 的 item 表 `item-10000511,指挥官经验`），面板渲染与响应 `item:{"511":1}` 一致；这不是 user_info.experience 增长（`Mission/simulation` 的 `user_exp=0`，experience 5194679 未变）。
- `verify_plan2 --item 23` = PASS（响应键逐项一致）；路由在 `handlers.py:15170`（`Mission/simulation`）。

#### 24（装备强化连续喂养）— 阻塞

- 截图：`s4_i24_4_equip2.png`（研发→装备强化）、`s4_i24_9_pick.png`（选中 ACS-L +7）、`s4_i24_11_plus1.png`（喂养选择页）、`s4_i24_13_autoselect.png`（智能选择高亮多件 3★）；`s4_i24_15/16/17/21/22/23.png` 为多次 tap/swipe/长按后的画面。
- 现象：右下「确定」按钮对 (1355,727)/(1390,760)/(1280,827)/(1430,700)/(1235,700)/长按均无响应，无法提交。
- 日志：`requests.log` 第 160965 行之后 `Equip/eatEquip` = 0 条（本阶段实跑 `awk 'NR>160965 && /Equip\/eatEquip/' | wc -l` → 0；最后一条 eatEquip 在 `159632`，属于前轮）；L1 装备经验未变化。
- `verify_plan2 --item 24` = PASS 仅覆盖服务端经验曲线（130/230/156/276），不能替代实机提交；路由在 `handlers.py:18256`（`Equip/eatEquip`）。
- 结论：连 1 次喂养都未能完成，无法观察 7000→7100→7200→7300 的经验条与飘字，记阻塞。

#### 25（妖精制造 SLOT01 与快速建造到账）— 失败（实机）

- 截图：`s4_i25_6_fairy4.png`（工厂→妖精制造）、`s4_i25_7_slot01.png`（SLOT01 配方面板正常：人力/弹药/口粮/零件 0500、推荐公式、批量制造、开始制造、契约x1/核心x2）、`s4_i25_9_formula.png`（推荐公式）、`s4_i25_15_bulk_confirm.png`（批量制造：4 栏位、资源 2000×4、启用快速制造 40）、`s4_i25_17_aftercrash.png`（崩溃后停在批量弹窗）。
- 正向：SLOT01「开始」不再 NRE，`developCollectList` 修复生效（`handlers.py:12658` 起返回 `{"log_list": []}`）；`Fairy/develop` 路由在 `handlers.py:10675`。
- 实机请求：`requests.log:161010` `Fairy/develop` 200/3173B，req `{build_slot:0,build_multi:4,build_quick:1,...}`；`l1.changes.log:3130-3131` 20:04:39 `[(1,41),(2,37),(3,24),(4,6)]`，L1 新增 6000010-6000013，item3 9211→9207（当前 item3=9207）。
- 崩溃：`crashlog.txt:11907` 起 `[2026-10-20 20:04:39]`；`11923` `Fairy.SetQuality` → `11925 RequestStartFairyDevelop.SuccessJsonHandleData`。客户端停在批量制造弹窗，没有到账演出/结果页。
- 结论：入口 NRE 已消除，但快速建造到账链路仍崩，整项失败；本轮未改该崩溃点。

#### 28（2025 池预览的 3/4★ 家具与翻页）— 通过（实机）

- 截图：`s4_i28_1.png`（预览首屏 5★「装扮礼物」12 件）、`s4_i28_5_vswipe2.png`/`s4_i28_6.png`/`s4_i28_7.png`（对物品网格纵向 swipe 1000,620→1000,150/1200ms 后可滚动）、`s4_i28_11.png`（4★ 家具套「九年如歌」）、`s4_i28_12.png`（3★ 家具套「LOFT」，含木地板/床/椅子/自行车等，本阶段亲看）。
- 日志：20:16:05 logcat 记录 `Wnd Open: GashaponRewardPool / 2025号奖池`；20:21:10/20:21:35 `GashaponRewardSubItemCellUI:UpdateFurniture → GashaponRewardPoolController:WrapContent`（引自工厂轮 verdict）。
- 翻页：点右侧箭头 (1850,480) 画面不变（`s4_i28_3_next.png`），该箭头是背景 banner 轮播；预览无独立左右翻页按钮，但纵向滚动可到达全部 3/4★ 分区。
- `verify_plan2 --item 28` = PASS（LOWSTAR=1 家具 596 行）；池构造在 `handlers.py:1259`（`_gasha_pools`），`GF_GASHA_LOWSTAR` 开关在 `handlers.py:347`。

### 2.3 采购建筑轮

#### 1（采购过场动画）— 失败（实机）

- 截图（本阶段亲看）：`s4_i1_5_3s.png`（16864B，约 3 秒时全黑，仅右上「跳过」）；`s4_i1_6_skip_1s.png`（点跳过后 1 秒）、`s4_i1_7_result.png`（结果页「获得」3★「便利店-宣传海报」）。
- 日志：20:22:28 `requests.log:161058-161060` `Dorm/gasha_draw` 200/249B，req `{"gasha_id":2025,"type":2,"draw_type":1}`；logcat 20:22:32 记录客户端找到热更视频 `GLN_GC_white.usm` 并打开 `UGUIPrefabs/Common/VideoPlayer`（引自采购轮 verdict）。
- 本地占位：`gfserver/docs/placeholders/GLN_GC_white.usm` 与 `GLN_GC_rainbow.usm` 均为 0 字节（`ls -la` 实测）。
- 结论：占位 usm 被客户端找到并交给 VideoPlayer，但无画面，过场表现为黑屏+跳过；跳过可正常出结果。服务端响应无 movie/play_video 键可补（`verify --item 1` SKIP）。

#### 5（GF_RESUME 默认值只读确认）— 通过（代码级）

- `handlers.py:13666`：`RESUME_ENABLED = os.environ.get("GF_RESUME", "0") == "1"`（默认 False）。
- `handlers.py:13930`：`return os.environ.get("GF_RANK_RULE", "heuristic").strip().lower()`。
- 本阶段实跑 `env | grep -iE 'GF_RESUME|GF_RANK_RULE|GF_MANIFEST'` → `NO_GF_ENV`；服务端只显式设 `GF_MANIFEST=ResConfigLocal` 启动。
- 本项只读确认，未改代码、未开启续战；无截图。

#### 18（建筑升级 cost_gem 扣除与等级变化，含恢复）— 通过（实机）

- 截图：`s4_i18_15_rescue_room.png`（朴素的猫窝 等级1）、`s4_i18_18_upgrade_confirm.png`（「本次升级需要使用50【电池】并消耗5分钟0秒」）、`s4_i18_19_upgrading.png`（首次升级报错「程序运行错误！请重新登录！」）、`s4_i18_27_start_ok.png`（00:04:59 倒计时）、`s4_i18_28_quick_confirm.png`（「是否花费2【钻石】立刻完成设施升级？」）、`s4_i18_29_quick_done.png`（朴素的猫窝 等级2）、`s4_i18_33_main5.png`（主界面钻石 11258）、`s4_i18_36_restored_info.png`（大型猫城堡 等级10 / 已升到最高等级）。
- 日志：首次 `requests.log:161161-161163` `Outhouse/establish_upgrade` 200/11685B，但客户端弹错；logcat 20:35:29 栈 `ProcessExceptionReport ← ConnectionController:CheckONE ← RequestEstablishUpgradeStart:SuccessHandleData`（引自采购轮 verdict）。修复后 `161242` 200/40B（明文 `[]` ack），`161243-161245` `establish_upgrade_finish` req `{"establish_id":10201,"is_quick":true}` 200/11689B。
- L1：`l1.changes.log:3141-3142` 首次扣 coin1=50；`3144-3145` 第二次扣 coin1=50；`3146-3147` finish 10202→lv2。当前资源 gem=11258（备份 11260，-2）、coin1=34768（备份 34868，-100，含失败尝试）；`outhouse_establish_info` 54 行，行 10210 `establish_id=10210 / establish_lv=10 / upgrade_*=0`，与 `docs/l1_backup_r4.json` 逐字段 diff = `{}`（本阶段实测）。
- 代码：`handlers.py:9616` `_ensure_plain_ack("Outhouse/establish_upgrade","EstablishUpgradeStart")`；`handlers.py:9664` `return []`。
- Caveat：救助站顶栏「电池」在升级后 7976→7926、重启后又回 7976，而服务端扣的是 `user_info.coin1`，两者口径不一致（不影响本项 cost_gem/等级结论，未改）。恢复脚本按设计不回滚资源，故 gem/coin1 留有测试成本。

#### 29（采购兑换券 +1 回归）— 通过（实机）

- 截图：`s4_i29_2.png`（关闭结果页后「获得了 兑换券x1」，底部本次获得数 1）。
- 日志：`requests.log:161058-161060` 单抽 200/249B；`l1.changes.log:3138-3139` 20:22:30 `Dorm/gasha_draw pool=2025 抽 1 得 0 新家具，兑换券 +1`。
- L1：item42 248→249（当前 249）。
- 代码：`Dorm/gasha_draw` 在 `handlers.py:1452`；兑换券固定赠送逻辑 `tickets = draw + (1 if draw == 10 else 0)` 在 `handlers.py:1535-1544`。
- 本轮 `establish_upgrade` 明文 ack 修改未影响采购链路。

### 2.4 沿用第三轮的 10 项

以下条目本轮未实机复测，结论沿用 `WORKFLOW_FIX_REPORT_3.md` / `workflow_fix_status_3.json`：

| ID | 项目 | 第三轮结论 | 本轮说明 |
|---:|---|---|---|
| 3 | 剧情显示 | 未覆盖 | 本轮未实机 |
| 6 | 机场刷敌 | 未覆盖 | 本轮未实机；`GF_SUMMON_ENEMY` 默认 0，无正向出兵点数据 |
| 11 | 卓越评级 | 阻塞 | 官方 S/A/B/C 公式无来源；`verify --item 11` 仍 SKIP |
| 12 | 失败条件 | 通过（机器） | 本轮全量 `verify_plan2.py` 中 item 12 = PASS（1083091 kill 前 False→后 True 等） |
| 13 | 1-1 / 12-3 选队卡死 | 通过（实机） | 本轮未复测；`verify --item 13` PASS |
| 15 | 计划模式白色地格 | 通过（实机） | 本轮未复测；`verify --item 15` PASS |
| 16 | 所有妖精技能 / 技能等级 | 通过（机器） | 本轮未复测；`verify --item 16` PASS |
| 17 | 全局经验三建筑（设施上限） | 通过（机器） | 本轮未复测；`verify --item 17` PASS |
| 26 | 不同公式不同池 | 通过（机器） | 本轮未复测；`verify --item 26` PASS |
| 27 | 同公式输出变化 | 通过（机器） | 本轮未复测；`verify --item 27` PASS |

---

## 3. 代码改动（第五轮已落地，报告阶段未再改 handlers.py）

> 行号均为当前 `server/handlers.py`（20612 行，mtime 2026-10-20 21:25:50）按内容定位；与各轮 changed 记录中的旧行号有漂移。

### 3.1 战斗修复

| 位置 | 改动 | 依据 |
|---|---|---|
| `handlers.py:13311` 起 `_ally_team_cfg` | 增加 5061 `initial_type`(col7) / `duration`(col23) 读取（`13322`、`13325`） | `AllyTeam::SetHp(0x32f2004)` 在 `0x32f20e8/0x32f2134` 用 `get_Int` 读 `ally_type/duration_end_turn`，供 `ally_instance_info` 使用 |
| `handlers.py:13365-13406` `_ally_instance_rows` | 数组→`{实例id: 行}` 字典（`13394`），补齐 `ally_team_id/ally_instance_id/battleskill_switch/target_type/ally_type/duration_end_turn/ai/ai_para/ally_enemy` 及可选 `ally_boss_hp/ally_enemy_hp_percent` | `MissionAction::ReadAllyTeamData(0x2962370)` 先 `get_Keys` 再 `AllyTeam::.ctor`/`SetHp`，数组会抛 `Instance of JsonData is not a dictionary` |
| `handlers.py:13546-13607` `_night_spots` | `spot_id` 显式 int（`13593`）、`belong` 保持 str（`13594`）、seed 为 int | `AnalysisNightSpots(0x20c85c0)` 只读 `spot_id`(get_Int) 与 `belong`(op_Explicit(string)→Convert.ToInt32)；旧 crashlog `11766-11792` 的 `belong:2`(int) 是 InvalidCast 来源 |
| `handlers.py:14652` 起 `_normalize_mission_payload` | 无条件把 `getcoin` 转字符串（`14702`） | `AnalysisMissionResult` 在 `0x212247c` 对 `getcoin` 走 `op_Explicit(string)`；旧 battle_state 缓存里的 int 仍会抛 InvalidCastException |

### 3.2 工厂修复

| 位置 | 改动 | 依据 |
|---|---|---|
| `handlers.py:5468-5488` `_empty_package` | `gun_with_user_id`/`fairy_with_user_id` 从数组改为标量 0（`5487`），补齐 `chip` 空数组 | `Package::GetPackage(0x2793904)` 先读顶层标量 `gun_with_user_id`（`get_Long`），对数组抛 `Instance of JsonData doesn't hold a long` |
| `handlers.py:5749-5754` | `prize_info` 的 `real_prize_info.sangvis_list` 元素改回整行 `SangvisGun` 对象（`5754`） | `Package::GetPackage` 对 `sangvis_list` 逐元素 `new SangvisGun` → 构造器逐键读取；发 Long 会抛同类异常 |
| `handlers.py:5715` | `draw_type != 1` 时把所有中奖单位放进 `sangvis_info`；仅 `draw_type==1` 的非 BOSS 走 `prize_info` | `RequestSangvisGashaDraw::SuccessJsonHandleData(0x28299d8)` 把 `sangvis_info` 写 +0x50、`prize_info` 写 +0x58；`OpenResultBox(0x295151c)` 对 `draw_type!=1` 用 +0x50。同一实例 id 不能同时出现在两个渠道（19:10「数据中存在重复id」） |
| `handlers.py:12658` 起 `Equip/developCollectList` | 注册路由并返回 `{"log_list": []}` | `FactoryDevelopLogController::RequestEquipCollectionListHandle(0x3436398)` 直接 `get_Item("log_list")` 后 `get_Count`；缺键抛 `The JsonData instance has to be initialized first` |

### 3.3 采购/建筑修复

| 位置 | 改动 | 依据 |
|---|---|---|
| `handlers.py:9616` / `9664` | `Outhouse/establish_upgrade` 增加 `_ensure_plain_ack(...)`，响应改为 `return []` | `RequestEstablishUpgradeStart::SuccessHandleData(0x2b14ce8)` 走 `ConnectionController::CheckONE(0x27ab950)`，只认解密结果 `"[]"/"1"`；旧 `'#'+gzip` 触发「程序运行错误！请重新登录！」（20:35:29 实机） |
| `handlers.py:6350` | `Sangvis/exchangeMall` 的 `prize` 改为数组 `[_sangvis_mall_got_package(got)]` | `SuccessJsonHandleData` 对 `prize` 逐元素当 `Package` 枚举；单个对象会产出 `KeyValuePair`2` 并抛 InvalidCastException（19:23:27 实机） |

### 3.4 报告阶段的文件变更

本阶段只新增/覆盖以下非截图文件，未改任何服务端代码：

- `gfserver/docs/WORKFLOW_FIX_REPORT_4.md`（本文件）
- `gfserver/docs/workflow_fix_status_4.json`
- `gfserver/docs/screenshot_cleanup_manifest_r4.txt`（清理前清单）

---

## 4. 复测后仍未解决的清单

### 4.1 失败（4 项）

| ID | 问题 | 当前根因/状态 | 下一步 |
|---:|---|---|---|
| 1 | 采购过场黑屏 | 客户端占位 `GLN_GC_white.usm` 为 0 字节；服务端响应无视频键可补 | 需补真实 usm 资源或接受黑屏+跳过；服务端无落点 |
| 4 | 友军不出现/不移动 | 客户端未创建/部署 131 的友军（`ally_spots=[]`）；服务端 `map_spots.json` 6 列格式丢失 `ally_team_id`，handlers.py 无落点可合成 | 需重生成地图数据（超出「只改 handlers.py」）；本轮仅修响应 schema |
| 19 | 收归十连结果页缺失 | 19:15 实机只有 EMP→跳过→回地图；21:25:50 的 `sangvis_info` 渠道修复已落地但**未加载**（进程 20:42:39 启动） | 重启服务端后重跑十连，确认出现逐单位结果页；若仍无，抓 `OpenResultBox` 的 +0x50/+0x58 数据 |
| 25 | 快速建造到账崩溃 | `Fairy.SetQuality()` NRE（`RequestStartFairyDevelop.SuccessJsonHandleData`），客户端停在批量弹窗 | 需运行时 dump `Fairy.SetQuality`/`Fairy..ctor` 的输入行并核对 develop 响应字段；本轮未改 |

### 4.2 阻塞（3 项）

| ID | 阻塞点 | 已做过什么 |
|---:|---|---|
| 11 | 卓越评级官方公式无来源 | 第三轮沿用；`verify --item 11` 仍 SKIP |
| 14 | 空降妖精无合法目标点 | 实机点「释放」被客户端过滤；本轮 0 条 `fairySkillPerform`；handler 级 PASS |
| 24 | 装备强化「确定」无响应 | 多次 tap/swipe/长按均无效；`160965` 后 0 条 `Equip/eatEquip`；L1 经验未变 |

### 4.3 未覆盖（3 项）

| ID | 原因 |
|---:|---|
| 3 | 剧情显示：本轮未实机；第三轮未覆盖 |
| 6 | 机场刷敌：本轮未实机；`GF_SUMMON_ENEMY` 默认 0，无正向出兵点数据 |
| 20 | 捕获失败补偿：三次抽取全成功（`failed=[]`），无失败样本 |

### 4.4 其他必须带走的 caveat

1. **服务端进程陈旧**：PID 41992 启动 20:42:39 < handlers.py 21:25:50；19 的渠道修复未生效。实机复测前必须重启。
2. **crashlog 已增长**：当前 3812824B / mtime 20:35:29，新增 4 条（19:10 duplicate id、19:23 KeyValuePair、20:04 Fairy NRE、20:35 establish error）；其中 19:23 与 20:35 已修，20:04 Fairy NRE 仍未修，19:10 duplicate id 属旧包。AnalysisNightSpots 仍只有 2026-10-19 19:44:30 的 1 条旧栈。
3. **battle_state 已被覆盖**：18:18 的 abort 把 `last_result` 写成 lose/151/turn1；本轮 7/9 的 win payload 无法在报告时点复读，胜利事实以 `l1.changes.log:3082/3103` 与截图为准。
4. **22 客户端资源显示滞后**：客户端顶部「兑换 155」而 L1 item512=140，差一次兑换；服务端入账与扣费正确。
5. **23 的 item511 是「指挥官经验」道具**，不是 `user_info.experience`；面板「指挥官经验 x1」是正确渲染。
6. **21 只证明池/扣费**：没有结果页；不要把 EMP 演出当作「收归结果页」。
7. **18 资源未回滚**：gem 11260→11258（-2）、coin1 34868→34768（-100，含失败尝试）；建筑行 10210 已按备份逐字段恢复（diff={}，54 行）。
8. **5 是代码级通过**：无截图，依据 `handlers.py:13666/13930` 与 `NO_GF_ENV`。

---

## 5. 截图清理结果

### 5.1 清单（先列后删）

- 清单文件：`gfserver/docs/screenshot_cleanup_manifest_r4.txt`（清理前生成，含 path|bytes|mtime）
- 范围与命中数：
  - `gfserver/docs/shots_r5/*.png` → **304 个**
  - `gfserver/server/_s*.png` → **0 个**
  - `gfserver/server/logs/_final_client*.png` → **0 个**
- 合计：**304 个文件，451,516,560 字节**（约 430.6 MiB）

### 5.2 删除与验证

- 按清单逐条删除；删除前校验路径在允许范围内且以 `.png` 结尾；`SKIPPED=0`。
- 删除结果：`DELETED 304`，`FREED 451516560`。
- 删除后复验（本阶段实跑）：
  - `find gfserver/docs/shots_r5 -maxdepth 1 -name '*.png' | wc -l` → `0`
  - `gfserver/server` 顶层 `_s*.png` → `0`
  - `gfserver/server/logs/_final_client*.png` → `0`
  - `docs/shots_r5` 仅剩 `.mimosa/hook-state/…json`（非截图，保留）
- 保护范围未动（本阶段实跑的计数）：
  - `tools/*.png` → 96 个（保留）
  - `tools/_art` → 67 个 png（保留）
  - `tools/_batch1` → 24 个文件（保留）
  - `apk_cn` 目录存在（保留）
  - `server/logs/_final_client*.jpg` → 8 个（不在 .png 范围，保留）
  - `docs/shots_r4` 未触碰

> 说明：`shots_r4` 当前没有 png（本轮清理未涉及它；此前轮次的状态不在本报告断言范围内）。

---

## 6. 本阶段实跑命令与输出（可复核）

```text
cd /d/claude/gf/gfserver && python -m py_compile server/handlers.py server/gfserver.py server/state.py
-> PY_COMPILE_EXIT=0

cd /d/claude/gf/gfserver && python tools/verify_plan2.py
-> VERIFY_EXIT=0
-> TOTAL=33 PASS=25 FAIL=0 SKIP=8
-> L1_UNCHANGED=True
-> SHA256 l1.json f83b07c7570864181a128909cca5da8bd2ed3ffb24ff88ba32d3718b682e5292 (before=after)
-> SHA256 l1.changes.log 4f69fe3ef651790cb47da3736ceb40c7a4490138d0423a97232d3087ca963a08 (before=after)
-> SHA256 battle_state.json bda842771caf3b2ad8a88c4a0a3a692741d345f9e347eacac4fc993062d863e2 (before=after)

L1 直读（server/content/player/l1.json）：
gem=11258, coin1=34768, experience=5194679
item 42=249, 511=4, 512=140, 605=133, 3=9207
mission 151: counter=6, win_counter=3
outhouse_establish_info: 54 行；行 10210 lv10/upgrade_*=0；与 docs/l1_backup_r4.json diff={}

日志：
requests.log 161342 行 / 22641232B / mtime 2026-10-20 21:30:06
crashlog.txt 3812824B / mtime 2026-10-20 20:35:29
crashlog AnalysisNightSpots 计数=1（crashlog.txt:11766 起，2026-10-19 19:44:30）
crashlog duplicate id=11867（19:10:10）、KeyValuePair=11896（19:23:27）、Fairy NRE=11907/11923/11925（20:04:39）、establish=11935（20:35:29）

进程：
netstat -ano -> 127.0.0.1:80/443 LISTENING PID 41992
PowerShell -> PID 41992 CreationDate 2026/10/20 20:42:39, CommandLine "python.exe server/gfserver.py"
handlers.py mtime 2026-10-20 21:25:50, 20612 行

清理：
manifest = gfserver/docs/screenshot_cleanup_manifest_r4.txt
files=304 bytes=451516560
DELETED 304 FREED 451516560 SKIPPED 0
remaining in scope = 0
```

---

## 7. 诚实性与限制

- 本轮报告阶段**没有操作 adb**、**没有重启服务端**、**没有出网请求**；实机画面结论来自战斗/工厂/采购建筑三轮 verdict 与对照复核。
- 本阶段亲自查看的截图：`s4_i19_23_retry_2s.png`（EMP）、`s4_i19_26_result.png`（回地图）、`s4_i1_5_3s.png`（黑屏+跳过）、`s4_i28_12.png`（LOFT 3★）。其余截图只核验了存在性/大小/mtime，画面描述标注为引自对应轮 verdict。
- `logcat` 证据（如 20:22:32 视频路径、20:16:05 预览窗口、20:35:29 CheckONE 栈）来自对应轮 verdict，本阶段未重新抓取 logcat。
- 19 的最终结论按对照复核意见记「失败」；21 的通过范围仅限池/扣费；22/23 的 caveat、18 的资源副作用、7/9 的 battle_state 覆盖均已在正文标注。
- 任何无法复核的字段都已写明「无法在报告时点复读」，没有用推测填充。
