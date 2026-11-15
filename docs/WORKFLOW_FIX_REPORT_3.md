# 第三轮修复与实机验收报告（2026-10-20）

> **发布结论：本轮不能判为通过。** 独立复核结论为 `approved=false`，列出 14 项 disputed。实机完整通过 3 项（13、15、29），列表级通过 1 项（22），机器断言通过 9 项（10、12、16、17、19、20、21、26、27），实机失败 10 项（1、2、4、8、9、14、23、24、25、28），阻塞 3 项（5、11、18），未覆盖 3 项（3、6、7）。逐项见 §2，复核争议裁决见 §4。

- 本文件（发布产物）：`D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_3.md`
- 配套状态文件：`D:/claude/gf/gfserver/docs/workflow_fix_status_3.json`
- 代码基线：`gfserver/server/handlers.py`，本报告会话读取到的 mtime 为 `2026-10-20 11:12:48`（942,455 字节）
- 验收范围：29 项（1–29）+ 机器门槛（100/101/102–104）
- 证据来源：
  1. 本轮实机轮（2026-10-19 18:50–2026-10-20 10:01）：任务提供的 21 条实机记录（战斗 8 条、工厂 7 条、采购/续战 6 条）
  2. 遗留定案：任务提供的 10 条静态/阻塞记录（含 100 静态复核、101 实机未执行）
  3. 独立复核：任务提供的 `approved=false`、14 条 disputed 与复核方法/命令记录
  4. 本报告会话的实际执行：文件读取、`py_compile`、`tools/verify_plan2.py` 全量、清理清单解析
- 硬性约束：本报告会话未运行 adb、未启动/停止 gfserver、未发任何出网请求；只做只读检查与文件写入。实机画面证据全部来自任务提供的已落盘截图/日志记录；截图已在报告发布前清理，清理清单保留路径、字节数与 mtime（见 §7）。

**阅读口径**

- **实机**：实机截图、`requests.log`、`l1.changes.log`、`crashlog.txt` 或 L1 直读直接观察到的行为。
- **机器**：`tools/verify_plan2.py` 的只读/单元/静态断言，或只读导入断言。**机器 PASS 不等于实机通过。**
- **复核**：独立复核对实机证据的再判定；`approved=false` 表示复核不认可“本轮已通过”。
- **遗留定案**：静态反汇编/STC/L1 复核阶段的结论；其中 101 明确“未做实机”，早于本轮实机轮，不能当作本轮实机结果。
- **阻塞**：实机尝试过，但被客户端/环境/数据前置条件卡住，无法判定。
- **未覆盖**：本轮没有实机尝试，也没有足够证据。

## 0. 结论摘要

| 状态 | 条数 | 条目 |
|---|---:|---|
| 通过（实机） | 3 | 13、15、29 |
| 通过（实机·列表级，兑换未验证） | 1 | 22 |
| 通过（机器，实机未覆盖） | 9 | 10、12、16、17、19、20、21、26、27 |
| 失败（实机） | 10 | 1、2、4、8、9、14、23、24、25、28 |
| 阻塞 | 3 | 5、11、18 |
| 未覆盖 | 3 | 3、6、7 |
| **合计** | **29** | |

若把 22 的列表级通过并入实机通过，则与 `workflow_fix_status_3.json` 的 `pass=13`（实机 4 + 机器 9）口径一致；本报告为避免夸大，把 22 单列为“通过（实机·列表级）/兑换未验证”。

**本轮最重要的五个事实**

1. **进战斗必崩的服务端 schema 已修**：`crashlog` 显示 `MissionAction.ReadEnemyTeamData` 对 `enemy_instance_info` 调 `Keys` 抛 `InvalidOperationException: Instance of JsonData is not a dictionary`；把 `enemy_instance_info` 由数组改为按实例 id 的字典后，`py_compile` 通过、重启服务端，12-2（i9_58）、13-1（i9_100）、1-1（i9_120）均 `startMission` 200 并进入回合 01。
2. **但没有取得任何胜利结算**：14-1 夜战（mission 151，胜利条件“坚持到第2回合”）结束回合时客户端在 `AnalysisNightSpots` 抛 `InvalidCastException: Instance of JsonData doesn't hold a string`，停在全红点缩略图（`i9_89_current.png`）；1-1（mission 11，`win_spot=159`）推进到回合 02（`i9_138_turn2.png`，AP 02、剩余 4），但相邻点移动多次未生效，未能占领敌军指挥部，最终撤离。因此“胜利没被判负”无法验证。
3. **abort 结算未出现且 12-2 报程序错误**：12-2 终止作战，服务端 `Mission/abortMission` 返回 200/453B，客户端却弹“程序运行错误！请重新登录！”（`i9_68_abort_result.png`）后回标题屏；13-1、1-1 的 abort 直接回任务列表，无结算面板（`i9_141_list_after_abort.png`）。`l1.changes.log:2980-2981` 还记录 19:28:58 mission 116 abort“返回 win 形结果：客户端显示胜利”，与客户端实际报错矛盾。
4. **收归结果页仍崩**：火神十连/单抽扣费成立（605 由 165→155、155→154），但 `Sangvis/gashaDraw` 成功后 1–2 秒画面直接回地图，`logcat` 21:20:37/21:24:50 实见 `InvalidCastException: Instance of JsonData doesn't hold a long`（`Package.GetPackage ← RequestSangvisGashaDraw.SuccessJsonHandleData`）；把 `sangvis_list` 从整行 dict 改为实例 id 后重抽仍复现。
5. **复核不通过**：复核对 9、8、4、14、25 给出直接反证，对 5/7/23/20/22/18/1/19/21 认为截图不足；本报告接受这些反证/限制，不把 `verify_plan2` 的 handler 级 PASS 写成实机通过。

## 1. 数据来源、时间线与编号口径

### 1.1 时间线

| 阶段 | 时间 | 内容 | 结果 |
|---|---|---|---|
| 战斗实机 | 2026-10-19 18:50–20:57 | 9/10（胜利与 abort 结算）、2、8、13、15、4、14 | 13、15 通过；9/10、2、8、4、14 失败 |
| 工厂实机 | 2026-10-19 21:06–22:20 | 19、20、21、22、23、24、25 | 19/21 结果页未出现；20 无失败样本；22 列表可用、兑换无响应；23/24/25 失败 |
| 采购/续战实机 | 2026-10-19 22:25–2026-10-20 10:01 | 28、29、1、5、18、7 | 29 通过；1、28、5、7 失败；18 只看到满级设施（阻塞） |
| 独立复核 | 2026-10-20 | 抽读 30+ 张截图、L1/crashlog、`verify_plan2` | `approved=false`；14 项 disputed；9/8/4/14/25 直接反证 |
| 当前代码 | 2026-10-20 11:12:48 | `handlers.py` 含后续返修（夜战 belong、结果归一、developCollectList 等） | 本报告会话 `py_compile`/`verify_plan2` 通过；实机未复跑 |
| 截图清理 | 2026-10-20 11:21 | `screenshot_cleanup_manifest.txt` 563 行 | `shots_r4` 下 0 张 png |

### 1.2 编号口径（重要）

- 任务提供的实机轮里，**id 9“普通图胜利结算”** 与 **id 10“中途手动撤退/终止的 abort 结算”** 是两项实机测试任务；在本报告的 29 项计划中，它们都归入 **第 9 项“胜利判负 / 结果投递”**（胜利与 abort 两条投递路径）。
- 29 项计划中的 **第 10 项“每关胜利条件（5073 求值器）”** 是另一项，不能与实机轮的 id 10（abort 结算）混淆。第 10 项本轮只有机器断言，没有实机胜利样本。
- 实机轮的 **id 19“收归行动十连（火神重工）扣费与结果”** 与 **id 21“火神重工 draw_type=2 单抽与全池范围”** 为 29 项计划中的 **19/20/21（捕获概率、失败补偿、火神随机池）** 提供了扣费、结果页与失败样本；其中结果页崩溃阻断了实机观察，但服务端概率/池/补偿逻辑由 `verify_plan2` 单独断言。
- 遗留定案的 **100** 是“本轮静态复核与编译”，**101** 是“实机 MuMu 验收（本轮未执行）”。101 的“第 5/11/1/2/3/6/7/18 项实机未做”是静态复核阶段的记录；其后的实机轮已经覆盖了 1、2、5、7、18，但没有覆盖 3、6、11。本报告不会把 101 的旧结论当作本轮实机结果。

## 2. 29 项逐项状态与证据

| # | 条目 | 最终状态 | 关键证据（实机/复核/代码） |
|---:|---|---|---|
| 1 | 采购过场动画 | **失败（实机）**；根因遗留定案为阻塞 | 单抽/十连点下去进入纯黑画面，仅右上“跳过”；`i28_25_draw1_5.png`、`i28_26_draw1_final.png`（单抽等约 3 秒仍黑）、`i28_31_draw10_c.png`（十连同黑）；必须点“跳过”(1785,23) 才出 `i28_27_result1.png`“获得”。遗留定案：`handlers.py:1453 dorm_gasha_draw` 成功键 `:1535-1541`、失败 `:1542-1546` 均无 movie/play_video/animation/usm；`find` 命中 0 个 `GLN_GC_white.usm`/`GLN_GC_rainbow.usm`。复核：截图只证明动画未出现，不能单独证明根因是缺两个 `.usm`。 |
| 2 | 夜战视野规则 | **失败（实机）**；修复在客户端 | 14-1（mission 151）部署时明确警告“该梯队中没有手枪(HG)，在夜战地图中没有视野！”（`i9_80_141deploy.png`）；进图后敌方只有红色空心圆、无兵种/战力、右下“剩余 ?”（`i9_82_night_map.png`）；用照明妖精（`i9_87_fairy_target3.png`，指令 200→195，`fairySkillPerform 200`）后敌人仍未刷新。遗留定案：`grep -nE '"show"|set_Show|cannotSee|nightView' server/handlers.py` 仅命中注释 `:12642/:13435-13436`；`DeploymentController::CheckSpotsShow(0x20dba70)` 唯一调用者是 `DeploymentBackgroundController::RequestMissionCombinationHandle(0x2f8d8fc)`，部署/照明后无重算入口，服务端无法触发刷新。 |
| 3 | 剧情显示 | **未覆盖**（遗留定案：阻塞） | 无本轮实机截图。`handlers.py:9745 mission_draw_event` 仍返回 `[]`；`grep 'mission_describe|mission_tip|guide_cdn' server/handlers.py` 无命中；`docs/MISSION_STORY_AUDIT.md`（2026-10-19 11:17:34）摘要：`mission_describe` 空 3948/3986、`mission_tip` 空 3446、`guide_cdn` 空 3986；`mission_story_audit.json` 同值。缺客户端文本表真实文案与 `draw_num` 官方语义，服务端无源可补。 |
| 4 | 友军按预设策略移动 | **失败（实机）** | mission 131（EP.13 紧急 13-1 既往I）20:01–20:14 实际开打（`l1.changes.log:2985-2989`），但 `requests.log:159254` 的 `startMission` 请求里 `ally_spots`/`mission_ally_spots` 均为空；`i9_101_131turn1.png`、`i9_108_enemyturn2.png` 两回合只有红色敌军和绿色第一梯队，无蓝色友军；`i9_107_enemyturn.png` 缩略全图同样无友军；`requests.log` 无 `Mission/allyMySideMove`；20:14:58 直接 abort。`verify_plan2 --item 4` 只是桩路由图单元断言（103→2、101→2、0→0、104→0），不是实机。 |
| 5 | 退出续战 | **阻塞**（实机尝试为失败：空图） | `GF_RESUME=1` 重启服务端，mission 1101 部署并 `startMission` 200 后，L1 `mission_act_info` 写入（`mission_id=1101, turn=1, ap=3, spot_act_info` 含 `team1@938`, `ally1_add={"1":938}`）；force-stop 客户端重登后自动进图（`i5_10_afterlogin2.png`），但地图无梯队、无敌人、右下“剩余 0 已消灭 0”、两个机场为空（`i5_11_emptymap.png`），不能作战。`handlers.py:13566 RESUME_ENABLED` 默认 0；`_persist_battle` 只在 `GF_RESUME=1` 时写 `mission_act_info`，关闭时只打印 `[resume] suppressed` 并置 None。遗留定案：客户端写侧唯一时机 `DeploymentBackgroundController::OnApplicationQuit(0x2f9522c@0x2f9530c)`，离开地图时 `DeploymentController:OnDestroy` 已销毁组件；`SpotInfo::set_allyTeamId(0x337f2d0)` 0 xref；保持 `GF_RESUME=0`。测后已恢复默认启动并 abort 清空 `mission_act_info`。 |
| 6 | 机场刷敌 | **未覆盖**（遗留定案：阻塞） | `handlers.py:13358 _SUMMON_ENABLED` 默认 `GF_SUMMON_ENEMY=0`；`:13430` 关闭时 `_summon_enemy_rows` 返回 `[]`；实跑 1586 张有 extras 的图 0 命中（`_grow_spots(10820)=[]`、`_grow_spots(10839)=[]`、`_summon_enemy_rows(10820)=[]`）。证据链：5030.id=1 `name='出兵点' grow_enemy_pool=1`；5031.buff1 只有 482101/800005/900001；5046 行 482101/800005/900001 的 `special_spot_add` 引用这些 id；5015.id=482101 `code='AirportTower' inherent_mission_skill=482101`；5002 的 10820/10839 在 74628/74667 有 `building_id=482101`。但 5002/5016/5030/5031 无特殊点位放置坐标，250 张数字 STC 表无 StcSummoner/刷敌队伍池；客户端 `MissionAction::AnalysicsMissionGrowEnemy(0x297a124)→0x297aabc` 读扁平数组 `spot_id/enemy_team_id/boss_hp/enemy_hp_percent/enemy_ai/enemy_ai_para/enemy_instance_id`，旧 `grow_enemy` 子数组已按此修正（`handlers.py:13379-13404`）。 |
| 7 | MVP / 队长经验加成 | **未覆盖**（实机尝试无结算；遗留定案：阻塞） | mission 1101 部署后攻击相邻敌人，`Mission/battleFinish` 200（req 含 `if_enemy_die:true, mvp:419290320`），但战斗后直接回地图（`i7_38_afterbattle.png`：剩余2 已消灭1），无战斗结算/经验面板；随后点相邻空格与敌人（`i7_42_emptycell.png`、`i7_56_atk.png`）均不生成计划路径、不发 `teamMove`；高级训练 mission 1103 复试同样卡住（`i7_55_map.png`）；`i7_45_afterabort.png` 回到模拟作战列表。`l1.changes.log:3061-3075` 的 1101/1103 都是 abort/lose，`battle_state.last_result` 为 mission 1103 `kind=lose`，模拟作战 `user_exp=0`。`handlers.py:14404 _mission_exp` 用同一 `exp_parameter` 基数生成 `user_exp/gun_exp/fairy_exp/free_exp`，docstring 明确“MVP/队长加成、好感度加成等官方公式未找到”；`_mission_exp_multiplier` 只处理 `mindupdate_exp_double` 事件，不是 MVP/队长乘区。 |
| 8 | 夜战有视野不显示敌人 | **失败（实机）**；当前代码已改，未复跑 | 同一场 14-1：服务端数据齐全（`startMission` 200/1525B，`night_spots` 24 点、`night_enemy` 20 条），但画面敌人从未以队伍形式显示，只有红色空心圆（`i9_82_night_map.png`）；梯队无 HG 没有视野，构造不出“在视野内”的对照；对自身点释放照明妖精成功（指令 200→195，`i9_87_fairy_target3.png`），敌人没有刷新；结束回合还崩在 `AnalysisNightSpots`，停在全红点缩略图（`i9_89_current.png`）。`crashlog.txt:11766-11792` 记录 19:44:30 `Mission/startEnemyTurn` 在 `DeploymentController.AnalysisNightSpots` 抛 `InvalidCastException: Instance of JsonData doesn't hold a string`。**当前** `handlers.py:13451 _night_spots` 已把 `belong` 改为 str（`:13484-13492`，含缺表兜底 `:13473`），本报告会话 `verify_plan2 --item 8` PASS（`night_spots=24==5002 点位 24`、`belong` 全 str、`night_enemy=20`）；但实机未复跑，现场失败仍成立。复核基于 2026-10-19 21:22:59 的旧快照，称 `:13453-13454`/`:16025` 仍发 int；该结论对当前 11:12:48 版本已不成立，需以实机复跑为准。 |
| 9 | 胜利判负 / 结果投递 | **失败（实机）**；机器断言 PASS | 胜利侧：1-1（mission 11，`win_spot=159`）进图并推进到回合 02（`i9_138_turn2.png`，AP 02、剩余 4），但相邻点移动多次未生效，未占领敌军指挥部，最终撤离，无胜利结算。abort 侧：12-2 中途点“终止作战”并在确认框选终止（`i9_67_abortdlg.png`），服务端 `Mission/abortMission` 200/453B，客户端弹“程序运行错误！请重新登录！”（`i9_68_abort_result.png`）后回标题屏（`i9_69_after_close.png`）；13-1 作战设置内终止（`i9_112_abortconfirm.png`）与 1-1 地图内终止（`i9_140_11abort.png`）都直接回任务列表，无结算面板（`i9_141_list_after_abort.png`，1-1 显示已执行3）。`l1.changes.log:2980-2981` 记录 2026-10-19 19:28:58 mission 116 abort“返回 win 形结果：客户端显示胜利”，但客户端实际报错；`i9_113_abort_result2.png` 是 20:15 mission 131 中止后直接回列表，同样无结算。当前代码有 `_normalize_mission_payload`（`:14552`）、`_remember_mission_result`（`:14697`）、`_load_battle_state`（`:13518`）与 `mission_abort`（`:15809`）的缓存回放归一，`verify_plan2 --item 9` PASS（含旧缓存归一、重启 last_result 回放），但只是打桩级，不能证明客户端能消费。 |
| 10 | 每关胜利条件（5073 求值器） | **通过（机器）** | `verify_plan2 --item 10`：mission151（1402 arg2）`turn1=(False,'') → turn2=(True,'win_type')`；mission117（1404 arg2）未上报 `(None,'')`；`_split_condition_groups('a,b|c')=[['a','b'],['c']]`；未知 type 9999→None（不误判胜利）。无实机胜利样本。 |
| 11 | 卓越评级 | **阻塞** | `handlers.py:14436 _mission_rank` 仍 heuristic；`:13828 _mission_rank_rule` 默认 `GF_RANK_RULE=heuristic`。5158 复核：`port/out/stc/tables2/5158.json` 49 行、列 `[id,name,type,desc,condition_coef,score_coef]`、`score_coef` 49/49=100；symmap 只有 XLua `_g_get/_s_set_listFightSuccessCondition`，无 native 消费者。客户端只显示 rank：`CommonCombatSettlementController::SetRank(0x2c47810)` 把 w1(rank) 当值/索引（cmp #6、sub #1/cmp #4 等 UI 分支），无 turn/kills 计算；`CommonCombatSettlementController.lua.lua:9` 只读 `missionResult.rank`；`MissionData.lua#3.lua:13/19/25` 只读 `bestRank`；`expect_*` getter 的 xref 只落在 `DeploymentCampaignExplain::CheckNightText/InitShowGoldTarget/ShowOldLeftTarget`（UI 说明）。L1 实读 2425 行：`bestrank {1:1308,3:90,4:160,5:867}`；`medal1=1` 恰 1117 行；`medal2` 全 0；`rank5&medal4=1` 167、`rank5&medal4=0` 700、`rank4&medal4=1` 14、`rank3&medal4=1` 8，rank 与 medal4 独立且由服务端写入。缺官方 S/A/B/C 公式或服务端样本。 |
| 12 | 失败条件 | **通过（机器）** | `verify_plan2 --item 12`：5073 1083091（1306 6485306:1）kill 前 False → kill 后 True；`_mission_lose_check(10830)` `(False,'') → (True,'lose_type')`；9130710（2302）在 lose 方向 False；mission131 1404 未上报 None → 上报 1 人质 True。无实机失败结算。 |
| 13 | 1-1 / 12-3 选队卡死 | **通过（实机）** | 本轮多次实机点选梯队均正常弹出“选择梯队”面板并可确定部署，未出现卡死：1-1 指挥部点选后弹出面板（`i9_119_deploy11b.png`），13-1 紧急部署与中途选队（`i9_121_11turn1.png` 同链路）正常；12-2 部署后还能打开同面板执行补给（`i9_123_supply11.png`，`supplyTeam 200`）。没有上一轮描述的选队 NRE/无响应。`verify_plan2 --item 13`：mission1 7 行==7 点位、mission117 67 行==67 点位，每点一行且 `if_random=0`。 |
| 14 | 空降妖精释放 | **失败（实机）**；机器断言仅 handler 级 | L1 确有该妖精与技能：`fairy_id=11`（5115 `code=airborne`，共 3 只），在梯队编成页把 Lv100 空降妖精装备到梯队1（`i9_145_fairychosen.png`，作战效能 57103→69277）。进 1-1 后选中梯队，右侧妖精面板显示“空降妖精 等级10 机场解放”；点击“释放”后客户端提示“取消妖精技能目标选择！没有符合要求的目标点”（`i9_155_airborne_target.png`；`i9_154_airborne_try.png` 为进入目标选择），`requests.log` 没有产生 `Mission/fairySkillPerform`。复核：20:4x–20:5x 没有 `fairySkillPerform`（只有 19:40 的 1510 illumine 两次），L1 也没有 airborne 记录。`verify_plan2 --item 14` PASS 是 handler 桩（cfg=901 把 team_id=5 从 spot2 搬到可达 spot4），不是实机释放。目标过滤在客户端 5046/SpotInfo（等级 10 `spot_type_condition=36000`、`spot_build_condition=99`、`CanNotEnter`），服务端无法改。 |
| 15 | 计划模式白色地格 | **通过（实机）** | 13-1 紧急回合01（`i9_102_plan_toggle.png` 显示计划模式开启、右下按钮变为“执行计划”）；选中梯队后点击白色中性格（PNG 493,487 附近），该格立即出现黄色对勾和“02”步骤、路径虚线高亮，行动点数 4→2（`i9_105_plancell2.png`），未弹“无法到达目标”；随后“执行计划”成功发出两次 `teamMove`（91356→91362→91363，见 `requests.log`）。`verify_plan2 --item 15`：10068={1,2,3}、10143={1,3}、10520={1,2,3,99,100}，无 0/33，99/100 按客户端显式分支保留。 |
| 16 | 所有妖精技能 / 技能等级 | **通过（机器）** | `verify_plan2 --item 16`：5046 `group<100` 共 240 行，全部 `id==group*100+level`；`_fairy_skill_response` 无 `airborne_2`/顶层 `next_skill_cd_turn`，9 个 `fairy_skill_on_*` 均为 list；`_fairy_skill_cfg_id(0,1510)=1510`（请求优先）。无实机全技能截图。 |
| 17 | 全局经验三建筑（设施上限） | **通过（机器）** | `verify_plan2 --item 17`：设施 204 lv10=1920000、lv0=360000；`_add_free_exp` 在 1919990 时只加 10 到 1920000（按 204.parameter_1 钳位）。无实机上限截图。 |
| 18 | 低级建筑名称/模型/升级/效果 | **阻塞** | 据点→资料室进入室内，点右上 i 打开“设施一览”（`i18_5_info.png`）：逐行显示模型缩略图/名称/等级/效果，如“数字时代的办公桌 等级10：可编撰作战报告书…”“先进无人机控制台 等级10…”“先进自动化操作站 等级10…”，每行状态均为“已升到最高等级”；妖精小屋同样（`i18_8_faclist.png`：妖精圣殿/国王铁道枢纽模型/先进仓库模型 均等级10）。界面本身正常显示名称/模型/等级/效果，但账号所有设施都是 10 级满级，没有可点的“升级”动作，升级流程本身无法验证。遗留定案：`RequestEstablishUpgradeEnd::SuccessJsonHandleData(0x2b14808)` 直接读取的唯一响应键是 `cost_gem`（keyscan：0x2b14970 `get_Item 'cost_gem'`；0x2b1497c `get_Int`；0x2b1495c `get_gem`；0x2b149b4 `set_gem(get_gem()-cost_gem)`）；已在 `handlers.py:9545-9557` 增加 `cost_gem`，`:9658-9679` 记录实扣 `gem_cost`，`:9694` 回传；只读单元断言 `cost_gem=37`、`row_lv=2`。仍未定案：371 行 `furniture_establish_info.json` 的 `upgrade_condition`（如 10201,10301）按 `type*100+lv` 解析只是与数据自洽，无客户端反汇编确认；低级建筑名称/模型/效果在客户端文本/资源表，服务端无源。 |
| 19 | 捕获概率 | **通过（机器）**；实机未覆盖 | `verify_plan2 --item 19`：5097 成功率 `普通(5,1)=10000`、`精英(3,1)=5000`、`BOSS(1,1)=2500`、`BOSS(1,2)=10000`（draw_type=2 走 author 列，其余 daily 列）。实机：`i19_1_result_a.png`/`i19_3`/`i19_4` 都是同一个 EMP 轰炸确认框（10/165），没有抽卡结果画面；`l1.changes.log:3010-3011` 只有 21:06:14 type=1 num=1 cost=604×1 的单抽（won 3005）；21:20 十连是 type=2（属第 21 项）。概率本身无法从截图复现。 |
| 20 | 捕获失败补偿 | **通过（机器）**；实机未覆盖 | `verify_plan2 --item 20`：5097 精英 `trans_num=606:50,606:50`；默认 `GF_GASHA_TRANS_DUP=50` → `item_ids='606-50'`；=100 → `'606-100'`；未写 mp/ammo/mre/part。实机：本轮三次 `gashaDraw`（`l1.changes.log:3010-3015`：21:06 type=1 单抽、21:20 type=2 十连、21:24 type=2 单抽）全部 `failed=[]`，没有失败补偿；且结果页因第 19 条的 `InvalidCastException` 不显示，无法在结果页观察补偿条目。 |
| 21 | 火神随机池 | **通过（机器）**；实机未覆盖 | `verify_plan2 --item 21`：`draw_type==2` 或无 area 时从整池 `rec['content']` 抽；`draw_param` 取请求（默认 1），源码无强制 10。实机：`i21_5_slider1.png` 把火神弹窗滑块拖到 1（“进行一次 1 连装定向轰炸”，消耗 1/155）；`requests.log:159512` 记录 `gashaDraw {"gasha_id":154,"draw_type":2,"draw_param":1,"if_event":0}` → 200/873B；L1 605 155→154（-1），单抽与扣费成立。十连 `requests.log:159506` → 200/1125B，L1 605 165→155（-10），`draw_type_count→[13,26]`。但结果页同样在 `logcat` 21:24:50 抛 `InvalidCastException`，画面 1 秒后即回地图（`i21_6_after_confirm1s.png`），无法用截图验证抽到的单位是否覆盖全池；`i21_8_after_confirm6s.png` 6 秒后地图仍显示“剩余敌人 73/100”，没有结果列表。 |
| 22 | 内核商店 5104 meta | **通过（实机·列表级）**；兑换未验证 | `i22_2_mall_later.png`：内核商店列表非空，显示融合势力三星/二星/一星单位自选、突击成长存储碟x50（15）、开发培养皿x50（25）、初级训练密钥x50（50），右上倒计时“09天12小时”，拥有内核 170/29025。但点击任意商品卡片（价格条、图标、名称；tap/mouse tap/长按/motionevent 多种方式都试过）均无反应：只有鼠标悬停出现“礼物：突击成长存储碟”tooltip（`i22_11_mouse_tap.png`），没有确认框，`requests.log` 也没有任何 `Sangvis/exchangeMall` 请求（该时段只有 `getMallList resp=181B`）。`verify_plan2 --item 22`：`_sangvis_mall_list_payload({})` 返回 list、23 个元素、每元素键恰为 `{id,num}`（首项 `{'id':2286,'num':0}`）。**列表 meta 通过；兑换动作未完成，不计入完整通过。** |
| 23 | 模拟作战响应 | **失败（实机）**；服务端已下发 item | `i23_7_high_panel2.png`：高级训练面板“敌方作战效能16000/已执行35/作战报告书96/超导动能-3”；`i23_17_confirm.png` 确认框“将扣除超导动能3点…是否继续”。先普通作战一次（`Mission/startMission 1103` 200 → `teamMove 983→993` 200 → `Mission/battleFinish` 200），出现战斗结算 `i23_22_battleplay.png`：第一梯队“歼灭5 损失0”、指挥官经验+0、全局经验+0。再改智能扫荡 1 次：`requests.log:159605 Mission/simulation req='{"m_type":1,"m_id":1103,"count":1}'` → 200/133B，弹出“领取奖励”面板 `i23_33_sweep_panel.png`（“完成了1次扫荡，获取下列道具”），但面板只有“指挥官经验 x1”，UI 预览承诺的“作战报告书 x96”没有显示也未发。`verify_plan2 --item 23`：5235 行 1103=`{id:1103,item_ids:'511',prize_id:'200001'}`；`_simulation_response(count=1)` 含 `item:{'511':1}`（零值键也下发）；L1 item 511=3（21:53/22:01 发放）。**服务端有 item，客户端面板未显示。** |
| 24 | 装备强化进度 | **失败（实机）**；公式机器 PASS | `i24_11_material_confirmed.png`：目标 AN94现代化套件，材料 LRA 2-12x50 已选，消耗 人力45/弹药15/口粮30/零件15，经验 7000/7260。确定后 `requests.log:159623 Equip/eatEquip` 200；`i24_12_after_feed1s.png` 顶部清晰飘出“-45/-15/-30/-15”；`i24_13_after_feed3s.png` 资源变为 413853/377590/418659/891116（正好 -45/-15/-30/-15）并提示“装备强化已完成”。再喂两次（`requests.log:159629/159632`），经验 7000→7100→7200。但三次喂食在 0.1s/0.25s/1s/1.2s 的截图（`i24_15_expfloat.png`、`i24_16_expfloat2.png` 等）均未出现经验飘字（如 +100），只有资源飘字。第三次喂食后资源再扣到 413763/377560/418599/891086，经验条仍停在 7200/7260（`i24_20_lvup_c.png`），未升级也未增长；服务端 stdout 三次均为 `[equip] eatEquip ... add_exp=100 level=9`。`verify_plan2 --item 24`：真实 5038 rank2（target=1, food=5, exp100）非同 id food→130、+1 胶囊→230、同 id→230、`GF_EQUIP_EXP_REDUCTION=20`→156/276。**服务端公式 PASS；实机经验飘字/第三次增长未出现。** |
| 25 | 快速制造妖精 | **失败（实机）**；当前代码已注册端点，未复跑 | `i25_3_recipe.png`：妖精制造页三个槽均为空（SLOT01/02/03，PLEASE STANDBY）。点 SLOT01“开始”后 `logcat` 22:17:45 抛 `NullReferenceException: FactoryFairyBuildSlot.OnClickBuild`；界面随后弹出空白的“推荐公式”面板，刷新时间是未格式化的 `{0}天{1}小时{2}分钟`（`i25_4_building.png`；`i25_5_final.png` 同）。同时客户端请求 `Equip/developCollectList` 被服务端“未注册兜底”（`requests.log:159644`，resp=129B），客户端 `FactoryDevelopLogController.RequestEquipCollectionListHandle` 抛 `InvalidOperationException: The JsonData instance has to be initialized first`。全程没有产生任何 `Fairy/develop` 请求，建造与快速建造都无法开始，无法验证是否到账。当前 `handlers.py:12612` 已注册 `Equip/developCollectList` 返回 `log_list=[]`；`fairy_develop` 保留 `build_quick` 分支；`verify_plan2 --item 25` PASS。实机未复跑。 |
| 26 | 不同公式不同池 | **通过（机器）** | `verify_plan2 --item 26`：5068 rows=60（dt1=6/dt2=7/dt3=20/dt4=19/dt6=8）；枪 400/400/100/200→行 2、4000/4000/1000/2000→行 7；preview 池 76 vs 65 且不等；装备 140/10/110/10→行 13、70/10/150/30→行 16。无实机公式抽卡截图。 |
| 27 | 同公式输出变化 | **通过（机器）** | `verify_plan2 --item 27`：`_formula_of('gun',{},light)['stc_5068'].id=2`、heavy=7；preview 池 76/65 且不同；`DEVELOP_FORMULAS` 无 `stc_5068` 污染；`input_level` 仍只参与特殊投入计算。无实机。 |
| 28 | 3/4★ 家具池 | **失败（实机）**；池数据机器 PASS | 采购页 2025 池（寄往明日的信笺）点“预览”打开卡池预览：`i28_11_preview.png` 只有“☆☆☆☆☆ 装扮礼物”12 张 5★ 装扮，未见任何 3/4★ 家具；点右箭头(1868,535)、拖底部滚动条、横向滑动均无翻页效果（`i28_12_prev2.png`、`i28_13_prev3.png`、`i28_20_p2.png`、`i28_21_p3.png` 内容不变）。对照：十连结果 `i28_32_result10.png` 实际抽出 4★“海边小屋-绿色休闲沙发”“暖冬和风-旧日式圆窗”“去首尔吧-韩式坐垫”“秋季-红色沙发(左)”“发薪日-一小摞世界货币”和 3★“咖啡店-咖啡桌”“新世界(I)-挂钟”，证明池内有低星家具但卡池预览不显示。`verify_plan2 --item 28`：最新池 2025 `LOWSTAR=1` 家具 596 行（日志 year=79 rank=461）；`GF_GASHA_LOWSTAR=0` → 56 行。服务端 `_gasha_pools` 低星补充（`handlers.py:1342-1371`）确实把 rank3/4 家具并入 2025 池。**池内有低星，预览 UI 不显示。** |
| 29 | 兑换券与皮肤到账 | **通过（实机）** | 单抽前采购页底部“兑换券 336”（`i28_10.png`）；点“采购 x1”后 `requests.log` 记录 `Dorm/gasha_draw` 200（req `gasha_id=2025,draw_type=1`），弹窗“获得了 兑换券x1”（`i28_29_after1b.png`）；python 直读 `l1.json item_id=42` 由 336→337（+1）。十连后弹窗“获得了 兑换券x11”（`i28_33_ticket10.png`），l1 item42 337→348（+11）。用 100 券换皮肤“索米-耳朵山的雪妖精”：确认框 `i28_35_exchange_confirm.png` → `Dorm/gasha_exchange` 200（req id=75）→“兑换成功!”`i28_56_exdone.png`；l1 item42 348→248、`skin_with_user_info` 新增 310。重登后打开兑换页 `i28_73_excheck.png` 右上角显示 248，索米卡已从可兑换列表消失（首卡变为 95式-玉玲珑），到账成立。附注：抽完当次客户端底部计数显示的是本次获得数 1/11 而非总数，立即点兑换会弹“兑换券不足，无法完成采购!”（`i28_36_exchange_done.png`），重登刷新后才恢复 348 并可兑换。`verify_plan2 --item 29` PASS（verify-only）；实机到账由本轮补上。 |

### 2.1 关键裁决说明

- **9、8、4、14、25**：复核给出直接反证（abort 报错、夜战 `AnalysisNightSpots` 崩溃、无友军、无 `fairySkillPerform`、妖精制造 NRE），本报告接受为**失败**，不因 `verify_plan2` 的 handler 级 PASS 改成通过。
- **24、28**：复核把资源扣减/经验 7000→7200、十连含 3/4★ 列为“可复现的通过项”。本报告按用户可见验收目标判**失败**：24 的第三次喂食经验停在 7200/7260 且无经验飘字；28 的卡池预览只显示 5★、翻页无响应。服务端公式/池数据 PASS 已在证据列注明。
- **22**：复核认为“兑换未验证”。本报告把**列表 meta**判为通过（实机列表确实渲染了 `{id,num}` 形状的 23 项），**兑换**仍标未验证；不计入完整实机通过。
- **18**：实机轮判通过（界面显示正常），复核判未覆盖。本报告判**阻塞**：名称/模型/效果确实显示，但账号全满级，低级建筑与升级动作都没有出现。
- **5**：实机轮判失败（空图），复核判阻塞。本报告判**阻塞**：GF_RESUME=1 能进图但为空图，不能算通过；代码保持 `RESUME_ENABLED=0`。
- **7、23、20、1、19、21**：复核指出截图不足或根因未证；本报告据此把 7、20、19、21 标未覆盖/机器通过，1 因黑屏画面明确标失败，23 因奖励面板缺 item 511 标失败。
- **10、12、16、17、26、27**：只有机器断言，没有实机；本报告标“通过（机器）”，并在摘要中单独计数，**不并入实机通过**。

## 3. 复核争议逐条裁决（14 项）

复核结论 `approved=false`，disputed 共 14 项。下表逐条给出复核意见、本报告裁决与理由。

| # | 条目 | 复核意见 | 本报告裁决 | 理由 |
|---:|---|---|---|---|
| 9 | 胜利判负 / 结果投递 | 失败 | **失败（实机）** | `i9_68_abort_result.png` 是战场上的“程序运行错误！请重新登录！”对话框，不是结算面板；`i9_69_after_close.png` 随后回标题屏；`i9_113_abort_result2.png` 是 20:15 mission 131 中止后直接回任务列表，无结算；`l1.changes.log:2980-2981` 记 mission 116 abort“返回 win 形结果：客户端显示胜利”，与客户端报错矛盾。`verify_plan2 --item 9` 只证明打桩下响应键正确，不能证明客户端能消费。 |
| 8 | 夜战有视野不显示敌人 | 失败 | **失败（实机）** | `crashlog.txt:11766-11792` 记录 19:44:30 `Mission/startEnemyTurn` 在 `AnalysisNightSpots` 抛 `InvalidCastException`；夜战无法进入敌回合，不能算通过。复核基于 21:22:59 快照称 `_night_spots`/`startEnemyTurn` 仍发 int；当前 11:12:48 版本已把 `belong` 改 str，`verify_plan2 --item 8` PASS，但实机未复跑，现场失败仍成立。 |
| 4 | 友军按预设策略移动 | 失败 | **失败（实机）** | mission 131 于 20:01–20:14 实际开打（`l1.changes.log:2985-2989`），但 `requests.log:159254` 的 `startMission` 请求里 `ally_spots`/`mission_ally_spots` 均为空；`i9_101_131turn1.png` 与 `i9_108_enemyturn2.png` 两回合只有红色敌军和绿色第一梯队，没有蓝色友军，也没有友军回合移动画面；20:14:58 直接 abort。`verify_plan2 --item 4` 只是桩路由图单元断言，不是实机。 |
| 14 | 空降妖精释放 | 失败 | **失败（实机）** | `i9_154_airborne_try.png` 选中“机场解放”并进入目标选择，`i9_155_airborne_target.png` 弹出“没有符合要求的目标点”和“取消妖精技能目标选择!”；`requests.log` 在 20:4x–20:5x 没有 `fairySkillPerform`（只有 19:40 的 1510 illumine 两次），L1 也没有 airborne 记录。`verify_plan2 --item 14` 是 handler 打桩级 PASS，不是实机释放。 |
| 25 | 快速制造妖精 | 失败 | **失败（实机）** | `i25_3_recipe.png` 是妖精制造配方页，`i25_5_final.png` 是空的配方弹窗且带未替换模板 `{0}天{1}小时{2}分钟`；`crashlog.txt:11798-11819` 记录 22:18:21 `Equip/developCollectList` 未注册兜底，`FactoryDevelopLogController.RequestEquipCollectionListHandle` 抛 `InvalidOperationException`；`l1.changes.log` 无 Fairy/develop 记录（只有 10-16 的旧记录）。当前代码已注册该端点，但实机未复跑。 |
| 5 | 退出续战 | 阻塞 | **阻塞** | `i5_11_emptymap.png` 重登后地图为空：无梯队、无敌人、“剩余 0 已消灭 0”；`l1.changes.log:3069` 显示 09:41:42 在 GF_RESUME=1 下写入 record，09:47:48 abort；`handlers.py:13566 RESUME_ENABLED` 仍默认 0。作为 cannot/阻塞可以，不能写成通过。 |
| 7 | MVP / 队长经验加成 | 未覆盖 | **未覆盖** | `i7_38_afterbattle.png` 是战斗后地图，`i7_44_aborted.png` 是加载屏，`i7_45_afterabort.png` 回到模拟作战列表；没有普通关卡的经验结算面板。`l1.changes.log:3061-3075` 的 1101/1103 都是 abort/lose（`battle_state.last_result` 为 mission 1103 `kind=lose`），模拟作战 `user_exp=0`。MVP/队长乘区无法从实机证据验证。 |
| 23 | 模拟作战响应 | 未覆盖 | **失败（实机）** | `i23_22_battleplay.png` 是战斗结算（歼灭5/损失0，指挥官经验+0、全局经验+0），`i23_33_sweep_panel.png` 是扫荡领取奖励，只显示“指挥官经验 1”，没有 `l1.changes.log:3026-3027` 记录的 item 511。结算/奖励面板出现，但道具奖励显示未复现；面板是用户可见验收目标，故判失败。服务端 `verify_plan2 --item 23` 已下发 `item:{'511':1}`。 |
| 20 | 捕获失败补偿 | 未覆盖 | **通过（机器）/实机未覆盖** | 本轮三次 `gashaDraw`（`l1.changes.log:3010-3015`：21:06 type=1 单抽、21:20 type=2 十连、21:24 type=2 单抽）全部 `failed=[]`，没有触发失败补偿；`i19_5_confirm10.png` 只是 EMP 抽取确认框。`verify_plan2 --item 20` 是静态/单元断言，不是实机。 |
| 22 | 内核商店 5104 meta | 未覆盖 | **通过（实机·列表级）/兑换未验证** | `i22_3`/`i22_4`/`i22_23` 都是内核商店列表（剩余 2/20/50 等），列表非空、形状可用；但本轮 L1 只有 21:27:34 `Sangvis/getMallList` 同步内核数量，没有 `exchangeMall` 记录，截图也没有购买确认/成功框。列表 meta 通过，兑换未验证。 |
| 18 | 低级建筑名称/模型/升级/效果 | 未覆盖 | **阻塞** | `i18_5_info.png` 与 `i18_8_faclist.png` 展示的是等级 10 的“数字时代办公桌”“先进无人机控制台”“妖精圣殿”等高级设施的名称与效果，全部“已升到最高等级”；没有低级建筑的升级/名称/模型画面。`i18_2_obj.png` 是数据样本奖励。账号满级，升级流程无法触发。 |
| 1 | 采购过场动画 | 阻塞 | **失败（实机）；根因阻塞** | `i28_25_draw1_1.png` 与 `i28_25_draw1_3.png` 都是采购横幅页（剩余 99 天 99 小时、兑换券 336），`i28_27_result1.png` 直接是“获得”结果；没有过场动画画面。截图能证明动画未出现（用户可见失败），但不能单独证明根因是缺 `GLN_GC_white/rainbow.usm`；遗留定案的资源缺失结论保留为阻塞根因。 |
| 19 | 捕获概率 | 未覆盖 | **通过（机器）/实机未覆盖** | `i19_1`/`i19_3`/`i19_4` 都是同一个 EMP 轰炸确认框（10/165），没有抽卡结果画面；`l1.changes.log:3010-3011` 只有 21:06:14 type=1 num=1 cost=604×1 的单抽（won 3005）。概率本身无法从截图复现；21:20 的十连是 type=2（属第 21 项）。 |
| 21 | 火神随机池 | 未覆盖 | **通过（机器）/实机未覆盖** | `i21_8_after_confirm6s.png` 确认后 6 秒地图仍显示“剩余敌人 73/100”，与 `i19_7` 相同，没有结果列表；`l1.changes.log:3012-3013` 记录 21:20:37 type=2 num=10 cost=605×10、10 个结果（3001/2015/3008/...）。只能证明十连在服务端出结果，不能证明“全池”范围；池范围由 `verify_plan2 --item 21` 静态断言。 |

**复核方法记录（任务提供）**：复核范围为本轮 `shots_r4` 共 428 张 `i<ID>_*.png`（mtime 2026-10-19 18:50 至 2026-10-20 10:01），按条目抽读关键帧 30+ 张；所有引用截图都先用 `ls --time-style=full-iso` 确认存在且 mtime 在本轮。ItemVerdict 列表没有落盘（工作区无 round-3 状态文件），因此复核按本轮有实机截图/有 L1 日志的条目逐条对照验收标准；disputed 中列出的是“若该项被标为通过则证据不支持”的条目，其中 9/8/4/14/25 有直接反证，其余是截图不足以支撑通过。

## 4. 代码与修复记录

### 4.1 当前代码状态（本报告会话读取/检索）

> 行号为本报告会话在 `handlers.py`（mtime 2026-10-20 11:12:48）中实际 `grep`/`sed` 到的行号；任务提供的复核/遗留定案行号来自更早快照，可能漂移。

| 主题 | 当前代码位置 | 现状 | 验证状态 |
|---|---|---|---|
| 敌队实例 schema | `handlers.py:13239 _enemy_instance_map`，用于 `:15396`（startMission）与 `:16216`（startEnemyTurn） | 返回 `{实例id: 行}` 字典；docstring 明确记录 2026-10-19 mission 122 的 `JsonData is not a dictionary` crash | 实机 12-2/13-1/1-1 `startMission` 200；本会话 `py_compile` 通过 |
| 夜战点位 belong | `handlers.py:13451 _night_spots`；`:13473` 缺表兜底、`:13484-13492` 主路径 | `belong` 为 `str`；docstring 记录 2026-10-19 19:44:30 `AnalysisNightSpots` crash | 本会话 `verify_plan2 --item 8` PASS（belong 全 str、night_spots=24、night_enemy=20）；实机未复跑 |
| 收归 prize_info | `handlers.py:5703-5723`；`:5722` 写 `pkg["sangvis_list"] = [int(u["id"])]` | `sangvis_list` 为实例 id（Long），不是整行 dict | 实机 21:24 重抽仍抛 `InvalidCastException`；结果页未修复/未复跑 |
| 续战闸门 | `handlers.py:13566 RESUME_ENABLED`；`:13569 _persist_battle`；`:13652` 关闭分支 | 默认 `GF_RESUME=0`；关闭时只打 `[resume] suppressed` 并置 `mission_act_info=None` | 本会话 `verify_plan2 --item 5` SKIP（partial）；实机 GF_RESUME=1 为空图 |
| 机场刷敌 | `handlers.py:13358 _SUMMON_ENABLED`；`:13430` 关闭分支 | 默认 `GF_SUMMON_ENEMY=0`；关闭时 `_summon_enemy_rows` 返回 `[]` | 本会话 `verify_plan2 --item 6` SKIP（cannot）；实机未开启 |
| MVP/队长经验 | `handlers.py:14404 _mission_exp`；`:14340 _mission_exp_multiplier` | 四种经验同基数；docstring 明确 MVP/队长/好感公式未找到；multiplier 只处理 `mindupdate_exp_double` 事件 | 本会话 `verify_plan2 --item 7` SKIP（cannot）；实机无结算 |
| 剧情抽奖 | `handlers.py:9745 mission_draw_event` | 返回 `[]` | 本会话 `verify_plan2 --item 3` SKIP（cannot）；无实机 |
| 卓越评级 | `handlers.py:14436 _mission_rank`；`:13828 _mission_rank_rule` | 默认 heuristic；`GF_RANK_RULE` 其他值打印未实现并回退 heuristic | 本会话 `verify_plan2 --item 11` SKIP（partial）；无官方公式 |
| 家具低星池 | `handlers.py:1259 _gasha_pools`；`:1342-1371` 低星补充；`:347 GASHA_LOWSTAR_ENABLED` | `GF_GASHA_LOWSTAR=1` 默认保留并集；2025 池 596 行低星 | 本会话 `verify_plan2 --item 28` PASS；实机预览不显示 |
| 收归概率/补偿/商店 | `handlers.py:5254 _sangvis_success_rate`；`:5285 _gasha_compensation`；`:6223 _sangvis_mall_list_payload` | 概率按 draw_type 选 daily/author 列；补偿只发 `trans_num` item_ids；商店根为 `[{id,num}]` 数组 | 本会话 `verify_plan2 --item 19/20/22` PASS；实机结果页/兑换未完成 |
| 装备强化 | `handlers.py:18101 _equip_strengthen_exp` | 按 5038 rank2 公式；reduction 开关 `GF_EQUIP_EXP_REDUCTION` | 本会话 `verify_plan2 --item 24` PASS（130/230/156/276）；实机无经验飘字/第三次不涨 |
| 建筑升级 cost_gem | `handlers.py:9545-9557 _establish_payload`；`:9658-9679` 实扣；`:9694` 回传 | 响应含 `cost_gem` | 只读单元断言 `cost_gem=37`、`row_lv=2`；实机未复跑 |
| 妖精制造日志端点 | `handlers.py:12612 Equip/developCollectList` | 返回 `log_list=[]` | 本会话 `verify_plan2 --item 25` PASS；实机未复跑 |
| 采购券 | `handlers.py:1453 dorm_gasha_draw`；`:1531 tickets = draw + (1 if draw == 10 else 0)` | 单抽 +1、十连 +11 | 实机 item 29 通过（336→337→348→248） |
| 战斗结果归一 | `handlers.py:14552 _normalize_mission_payload`；`:14697 _remember_mission_result`；`:15809 mission_abort`；`:13518 _load_battle_state` | 旧缓存/重启回放前归一；abort 缓存回放 | 本会话 `verify_plan2 --item 9` PASS；实机 abort 仍报程序错误/未复跑 |

### 4.2 返修与实机复跑的边界

- **已实机验证的修复**：`enemy_instance_info` 数组→字典后，12-2/13-1/1-1 `startMission` 200 并进入回合 01；采购券单抽 +1/十连 +11 与皮肤兑换到账（第 29 项）。
- **已改但未实机复跑的修复**：夜战 `belong` str、`sangvis_list` 实例 id、`_normalize_mission_payload`/`mission_abort` 归一、`Equip/developCollectList`、`cost_gem`。这些修复在 `verify_plan2` 的静态/单元/打桩断言下 PASS，但本轮实机仍观察到对应失败，不能写成“已修复并验证”。
- **未做的项及原因**：
  - **4（友军）**：mission 131 的 `mission_ally_spots` 为空；5002 第 8 列对应 5061 `initial_type=0`，5016 `reinforce_ally_spot` 为空，没有可靠出生点，不能凭空造友军。
  - **14（空降）**：`i9_155` 是客户端目标选择阶段报“没有符合要求的目标点”，`requests.log` 无 `fairySkillPerform`；目标过滤在客户端 5046/SpotInfo，服务端无法改。
  - **5（续战）**：客户端落位写侧不可达，保持 `RESUME_ENABLED=0`。
  - **1（过场）**：缺客户端 `GLN_GC_white.usm`/`GLN_GC_rainbow.usm`，服务端无键可补。
  - **3（剧情）**：客户端文本表本身为空，服务端无源；不猜文案。
  - **6（刷敌）**：缺出兵点放置数据与敌人队伍池；保持 `GF_SUMMON_ENEMY=0`。
  - **7/11（经验/评级）**：缺官方公式或服务端样本；不猜数值。
  - **18（建筑）**：账号满级，升级流程无法触发；`upgrade_condition` 语义未定案。
  - **19/20/21（收归）**：结果页 `InvalidCastException` 阻断实机观察；服务端概率/补偿/池逻辑仅机器断言。
  - **22（内核商店）**：兑换点击无响应，`requests.log` 无 `exchangeMall`；列表 meta 已通过。
  - **23/24/25/28（工厂/采购 UI）**：分别卡在奖励面板缺 item、经验飘字/第三次增长、妖精制造 NRE、卡池预览翻页；服务端数据/公式 PASS 但用户可见验收未达成。

## 5. 机器门槛与静态复核

### 5.1 本报告会话实际执行的命令

| 检查 | 命令 | 结果 |
|---|---|---|
| 语法编译 | `cd /d/claude/gf/gfserver && python -m py_compile server/handlers.py server/gfserver.py server/state.py` | `PY_COMPILE_EXIT=0`（无 stderr） |
| 全量验收器 | `cd /d/claude/gf/gfserver && python tools/verify_plan2.py` | `TOTAL=33 PASS=25 FAIL=0 SKIP=8`；`L1_UNCHANGED=True`；退出码 0 |
| 路由基线 | 验收器 item 103 | AST `@handler`=233、`dups=[]`、`bad_arity=[]`；导入后 `HANDLERS=233` |
| 无出站 HTTP | 验收器 item 104 | 命中数 0（`requests.get/post`、`urlopen`、`urllib.request`、`http.client`、`aiohttp`、`httpx`、`create_connection`、`socket.socket`） |
| 只读性 SHA256 | 验收器 item 101 | 跑前=跑后：`l1.json=1e2f9bfd7cdfded4f2752d250dd7294029ca496e62f9883e07b8b7ae79ab47ac`、`l1.changes.log=dd99c01ae69ec50936816fc320e59c8142749a2d91e6e6a0603235b157e4863d`、`battle_state.json=037656ef59af20572288ab3227bfc512e799f6b6b466639add099026048d68f4` |

`SKIP=8` 的条目：1、2、3、5、6、7、11、18。与“服务端无杠杆/需实机/官方公式未定案”的结论一致，未写成 PASS。

验收器运行时的两处可见副作用（均不写盘）：

- `[battle] restored last_result: mission=1103 kind=lose`：从 `battle_state.json` 只读恢复旧结果，用于 item 9 的重启回放断言。
- `[battle] 5073 1404: 尚未收到 Mission/saveHostage 上报...`：item 10/12 的未知分支日志。

### 5.2 复核会话记录的命令（任务提供）

- `cd gfserver && python -m py_compile server/handlers.py server/gfserver.py server/state.py` → 退出码 0。
- `python gfserver/tools/verify_plan2.py` → 退出码 0，`TOTAL=33 PASS=25 FAIL=0 SKIP=8`，`L1_UNCHANGED=True`；前后 SHA256 与 §5.1 一致。
- 逐项 `python gfserver/tools/verify_plan2.py --item 1..29` 全部退出 0；第 1/2/3/5/6/7/11/18 项为 SKIP，第 4/8/9/10/12-17/19-29 项为 PASS（均为机器/静态/打桩级，不等于实机）。
- `grep` 出站 HTTP（`requests/urlopen/urllib/http.client/aiohttp/httpx/create_connection/socket.socket`）在 `handlers.py`/`gfserver.py` 无命中（exit 1）。

### 5.3 遗留定案 100/101

- **100（本轮静态复核与编译）— 通过**：`cd D:/claude/gf && python -m py_compile D:/claude/gf/gfserver/server/handlers.py` → `PY_COMPILE_EXIT=0`；AST 复核 `handlers=232 dups=0`；只读导入（`GF_RESUME=0`；`state.mutate/log_note/_save_battle_state/_clear_battle_l1` 打桩）：`RESUME_ENABLED=False`、`SUMMON_ENABLED=False`、`RANK_RULE=heuristic`；`_mission_rank(1,clean)=4`、`_mission_rank(1,death)=2`；`_summon_enemy_rows(10820)=[]`；`_establish_payload(...,37)['cost_gem']=37`；`L1_UNCHANGED=True`（`l1.json` SHA256 前 16 位 `9f1cfa9f1f07076b`，跑前跑后一致；`l1.changes.log`/`battle_state.json` mtime 未变）。当前代码路由数为 233（新增 `Equip/developCollectList`），与 100 的 232 差 1。
- **101（实机 MuMu 验收，本轮未执行）— 未覆盖**：该静态复核会话未启动 gfserver、未发 HTTP、未开 MuMu、未截图；所有结论来自反汇编、STC 表与只读导入。其后的实机轮覆盖了 1、2、5、7、18，但没有覆盖 3、6、11；本报告会话同样未运行 adb/模拟器。因此 101 仍应保留为“未覆盖”，不能当作本轮实机通过。

## 6. 截图、清理与证据留存

- 清理清单：`D:/claude/gf/gfserver/docs/screenshot_cleanup_manifest.txt`，本报告会话解析结果：**563 行、890,694,656 字节**。
  - `gfserver/docs/shots_r4`：500 张 png（其中 428 张为 `i<ID>_*.png`，其余为 `_crop_*` 等）
  - `gfserver/server/_s*.png`：43 张
  - `gfserver/server/logs/_final_client*.png`：20 张
- 当前状态（本报告会话实际执行）：`ls gfserver/docs/shots_r4/*.png | wc -l` → **0**；目录仍存在，保留 `_draw_resp.txt`（0 字节）与清理清单。报告正文引用的截图均为清理前已落盘、并已记录在清单中的文件；本报告会话没有重新读取这些 png（已删除），画面观察来自任务提供的实机轮/复核记录。
- 说明：复核记录中的“428 张 `i<ID>_*.png`”与清单中的“shots_r4 500 张”不矛盾：428 是 `i<ID>_*.png` 命名子集，500 是 `shots_r4` 下全部 png（含 `_crop_*` 等）。本报告会话用清单逐项核对了正文引用的 73 个截图名，全部存在（清理前记录）。

## 7. 限制与未决

1. **复核不通过**：`approved=false`，14 项 disputed；本报告接受 9/8/4/14/25 的直接反证，不把机器 PASS 写成实机通过。
2. **没有胜利样本**：本轮 116/131/1103 均为 abort/lose，胜利结算路径未实机验证；第 10 项只有 5073 求值器的机器断言。
3. **修复后未复跑**：夜战 `belong`、`sangvis_list`、`_normalize_mission_payload`、`mission_abort`、`Equip/developCollectList`、`cost_gem` 均为“代码已改、静态/打桩 PASS、实机未复跑”。不能以“旧代码已修”解释本轮现场失败，也不能以“verify PASS”宣布实机通过。
4. **代码快照差异**：复核基于 `handlers.py` mtime 2026-10-19 21:22:59；本报告会话读取到 2026-10-20 11:12:48。复核的个别行号/“仍发 int”结论对旧快照成立，对当前代码已不成立；本报告已按当前代码标注，但仍以实机复跑为准。
5. **ItemVerdict 未落盘**：工作区无 round-3 的逐项状态文件；本报告的逐项裁决由任务提供的实机轮、遗留定案、复核记录与 `workflow_fix_status_3.json` 交叉整理。
6. **无 git**：无法生成真正的 diff；代码改动以当前文件行号与 docstring/断言为准。
7. **本报告会话未运行 adb/模拟器、未启动/停止 gfserver、未发 HTTP**；实机画面证据来自任务提供的已落盘记录，截图已按清理清单删除。
8. **未定案项**：第 3 项剧情文案/`draw_num` 语义、第 6 项出兵点放置数据/敌人队伍池、第 11 项官方 S/A/B/C 公式、第 18 项 `upgrade_condition` 语义与低级建筑资源、第 19 项 draw_type=0 免费次数上限/事件券 id、第 21 项火神是否包含全部 BOSS、第 24 项 `K` 与 `EquipInfo+0x118/+0x8c` 字段名、第 28 项官方低星池产品口径。

## 8. 结论

本轮修复解决了“进战斗必崩”的服务端 schema 问题：`enemy_instance_info` 改为按实例 id 的字典后，12-2、13-1、1-1 均能 `startMission` 200 并进入回合 01。这是本轮最明确的进展。

但用户可见验收仍未完成：

- **实机完整通过 3 项**：13（选队不卡死）、15（计划模式白色地格）、29（兑换券与皮肤到账）。
- **实机列表级通过 1 项**：22（内核商店列表），兑换未验证。
- **机器断言通过 9 项**：10、12、16、17、19、20、21、26、27；均未实机覆盖，不能当作实机通过。
- **实机失败 10 项**：1、2、4、8、9、14、23、24、25、28。
- **阻塞 3 项**：5（续战空图/落位不可达）、11（评级公式缺失）、18（满级账号无法验证升级）。
- **未覆盖 3 项**：3（剧情文本源空）、6（刷敌数据缺失）、7（无经验结算/MVP 公式缺失）。

独立复核 `approved=false` 是准确的：本轮没有取得胜利结算，abort 在 12-2 以程序错误告终，夜战在 `AnalysisNightSpots` 崩溃，收归结果页在 `sangvis_list` 修复后仍抛 `InvalidCastException`，妖精制造页仍 NRE。**因此本报告不把第三轮判为通过，只作为“修复进展 + 未决清单”发布。** 下一轮必须按 §7 的前置条件做实机复跑，尤其是第 8/9/19/20/21/25 项的修复后复测。

## 9. 发布校验（本报告会话）

- `ls -la --time-style=full-iso D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_3.md` → 文件存在且非空；最终字节数与 mtime 以发布方复核为准（本节写入会改变它们）。
- `wc -l D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_3.md` → `241` 行（§9 写入前）；最终行数以发布方复核为准。
- `python -c "open(..., encoding='utf-8').read()"` → UTF-8 可读，无解码错误。
- 截图名交叉核对：正文引用 73 个 `i<ID>_*.png`，在 `screenshot_cleanup_manifest.txt` 中全部存在，`missing=0`。
- `sha256sum`（§9 写入前）→ `df8a8fd5c1fb685d3a9435e4a2720576d97cb686a3a3f4cca2468fecd0be6adf`；最终哈希由发布方在发布时另行记录，避免自引用。

**结论：文件真实存在、可读、内容完整；本节是发布前的最终自检记录。**
