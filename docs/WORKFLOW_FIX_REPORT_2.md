# 第二轮修复报告（2026-10-19）

- 本文件（发布产物）：`D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_2.md`
- 配套状态文件：`D:/claude/gf/gfserver/docs/workflow_fix_status_2.json`（29 项，逐项 `id/title/status/evidence/note`）
- 范围：`docs/WORKFLOW_REMAINING_2.md` 的 **29 项**（A 类 1–7、B 类 8–29）逐项定案；第一轮 26 项只做回归。
- 代码基线：`gfserver/server/handlers.py`，232 条 `@handler` 路由（第一轮报告 §4.2 的 232 条口径）。
- 本报告行号均为**最终行号**（本会话直接读取 `handlers.py` 复核过）。
- 证据分级沿用计划口径：`confirmed` = 反汇编/表数据/日志直接支持；`inferred` = 结构或命名推断，未实机复现。**报告不把 inferred 写成已验证，也不声称任何实机验收。**

## 0. 结论摘要

| 结论 | 数量 | 项 |
|---|---:|---|
| fixed（计划要求的改动已落地，或 verify-only 复核为无需改动） | 21 | 4、8、9、10、12、13、14、15、16、17、19、20、21、22、23、24、25、26、27、28、29 |
| partial（部分达成，或落地但依赖未定案/不可达） | 2 | 5（续战：格式已修、默认未启用、落位仍不可达）、11（medal4/medal2/medal1 已按证据修好，官方 S 评级公式仍未定案，rank 保持启发式） |
| cannot（服务端无杠杆或无证据，未改代码） | 6 | 1（采购动画）、2（夜战视野）、3（剧情文本）、6（机场刷敌）、7（MVP/队长经验）、18（低级建筑） |

要点：

1. **代码可编译、静态检查通过**：`python -m py_compile server/handlers.py server/gfserver.py server/state.py` 退出码 0；AST `handlers=232 dups=[] bad_arity=[]`；18 张数据表存在且非空（本会话复跑，见 §4）。
2. **本会话新跑的只读断言全部通过**（共 5 组，L1/`battle_state.json` 运行前后 SHA256 未变）：夜战数据完整性、5073 胜负条件、银牌条件、妖精技能表与响应键、全局经验上限、续战 `target_moved_step` 形状、友军下一跳、5068 公式池、装备强化经验、模拟响应、内核商店列表（见 §4.3）。
3. **未做任何实机/真机验证**：未启动 gfserver、未发 HTTP、未开 MuMu；§6 给出逐项实机清单，全部为"待办"，不计入通过。
4. **未写 L1**：`server/content/player/l1.json`、`l1.changes.log` mtime 仍为 2026-10-19 11:43:46，`server/data/battle_state.json` mtime 仍为 11:18:40；本会话（15:44 前后）的多次导入式运行对三者做 SHA256 前后比对，全部未变。
5. **未新增出站 HTTP**：`handlers.py`/`gfserver.py` 中 `requests/urlopen/urllib.request/http.client/aiohttp/httpx/create_connection/socket.socket` 命中数为 0，URL 安全约束无新触发面。
6. **遗留治理项（重要，必须裁决）**：计划 §1.3 要求的全局验收器 `gfserver/tools/verify_plan2.py` **仍不存在**（本会话 `ls tools/verify_plan2.py` → "No such file or directory"，exit=2）。返修第 2 轮与最终复核都把它记为未解决的 medium；最终复核因此 `approved=false`。计划 §0.1 允许新增 `gfserver/tools/` 只读脚本，而派发指令是"只改 handlers.py"，两条指令冲突，需所有者裁决：**(a)** 放宽范围、补建该只读校验器并跑 `--item`；或 **(b)** 修订计划/报告，把 §1.3 的验收命令替换为本报告 §4 的、可复跑的内联只读脚本及其原始输出。**在裁决前，29 项的验收按 §4 的内联证据记录，不按 `verify_plan2.py` 记录。**

## 1. 状态口径

- `fixed`：计划对该项规定的改动已全部落地，且计划给出的验收要点用本会话的只读检查（§4）或代码直读满足；已知的未定案边界写在该项 note 里。
- `partial`：落地了但原始目标的一部分（`WORKFLOW_REMAINING_2.md` 的表述）未达成，或依赖不可达/未定案的部分。
- `cannot`：服务端没有可实施的杠杆，或缺少本工作流内无法补的证据；**未改代码，并写明缺什么**。

## 2. 29 项逐项状态

### A 类：明确未完成 / 未生效（1–7）

#### 1. 采购过场动画 — owner: skillmap — **cannot**
- 证据：`dorm_gasha_draw`（`handlers.py:1453`）响应键固定为 `furniture / cosmetic / cosmetic_item / decompose / decompose_list / gift_id / num / exchange_tickets / purchase_coin`（`handlers.py:1534-1541` 与失败分支 `1545-1548`，本会话直读）；未新增任何 `movie/play_video/animation` 类伪键（`grep` 无命中）。
- 缺什么：客户端热更目录下的 `GLN_GC_white.usm` / `GLN_GC_rainbow.usm`；影片名写死在客户端 `FurniturePerformanceNewController::Show`（skillmap_research §1.1–1.3，confirmed）。补这两个文件属于客户端资源变更，超出"只改 handlers.py"，服务端无法通过响应修复。
- 验收状态：代码侧满足计划 §2「改动：无代码改动」；`GLN_GC_white` 缺失导致的 NRE 属客户端问题，**未在本工作流修复**。

#### 2. 夜战视野规则 — owner: battle — **cannot**
- 证据：`grep -nE '"show"|set_Show|cannotSee|nightView' server/handlers.py` 仅命中注释（`handlers.py:12632`、`13418-13419`），无任何写 `show`/视野半径的代码路径；`CheckSpotsShow ← RequestMissionCombinationHandle`、`set_Show` 唯一调用者为 `CheckSpotsShow`（battle_research §4.1–4.2，confirmed）。
- 服务端能影响的部分（`night_spots / night_enemy / enemy_instance_info / spot_act_info` 完整性）已归入第 8 项落地；部署/照明后**没有**重算入口，未在 `startMission/teamMove/fairySkillPerform` 伪造刷新。
- 缺什么：客户端侧的重算入口（不存在）；命中 -90%、夜视装备、雷达 2 格、HG 1 格都在客户端编队/战斗数据里。

#### 3. 剧情显示 — owner: skillmap — **cannot**
- 证据：`mission_draw_event`（`handlers.py:9731-9736`）保持返回 `[]`（合法空数组）；`grep -nE 'mission_describe|mission_tip|guide_cdn' server/handlers.py` **无命中**（未硬编码任何剧情文案）。
- 缺什么：客户端文本表里 `mission_describe/tip/guide_cdn` 的真实值本身就是空串（skillmap_research §4.1，confirmed：空 3948/3446/3986）；`draw_num` 的官方语义与 L1 来源未定（skillmap §4.3，inferred）。二者都不在 handlers.py 可补范围。

#### 4. 友军按预设策略移动 — owner: skillmap — **fixed**
- 改动：`_ally_ai_move_codes`（`handlers.py:15411-15430`）默认 `GF_ALLY_MOVE_AI="101,103"`；`_ally_next_spot`（`handlers.py:15433-15485`）改为沿 `_map_spot_routes` 的 BFS（101 巡逻到任一相邻非敌点、103 向最近非己方点、102 仅在相邻有敌时算路径但服务端不把友军搬进敌点、0/1/2/201/202/104/106/203/未知码一律不动）；handler 传 `friend_code`（`handlers.py:15527` 起）。
- 本会话只读断言（单元级，route 图为桩）：`_ally_next_spot(1,1,103)==2`、`(...,101)==2`、`(...,0)==0`、`(...,104)==0`。
- 未定案（inferred）：默认值 `"101,103"` 是**实现建议**，不是官方下发配置；102 的警戒范围、5002 巡逻路线绑定未逐字段反汇编。响应键不变（`ally_move[] / all_ally_team_moved / type5_score / target_moved_step / ally_instance_info`）。

#### 5. 退出续战 — owner: skillmap — **partial**
- 改动：`_persist_battle` 重建 `target_moved_step`（`handlers.py:13536-13558`）：外层 `str(to_spot_id)`、第二层 `str(move_type)`（只保留 2/3/4/5/6/9/302/304）、第三层 `str(team_id)` → `1`，值仍是 `json.dumps` 字符串。本会话断言：`move_log` 含 type 1/3 → 输出 `{"5003":{"3":{"1":1}}}`（type 1 被丢弃）。
- 未达成：`RESUME_ENABLED`（`handlers.py:13474`）仍默认 `GF_RESUME=0`；`GF_RESUME=0` 时记录只打服务端日志、`mission_act_info` 恒 null（`handlers.py:13560-13566`）。**落位仍不可达**（哨兵闸门 `SpotInfo.allyTeamId` 无写入，skillmap §7.3 的既往实机探针，本次未复跑，标 inferred）——因此**不默认打开**。
- 未定案：最内层 id 取 `move_log.team_id` 是 inferred（`MoveStepData.id` 未逐字段证实）。

#### 6. 机场刷敌 — owner: battle — **cannot**
- 证据：`_SUMMON_ENABLED`（`handlers.py:13306`）默认 `GF_SUMMON_ENEMY=0`；`_summon_enemy_rows`（`handlers.py:13369-13372`）关闭时返回 `[]`。
- 缺什么：**没有任何任务正向声明出兵点**；`5002.special_eft` 只有 0/1、不是 5031 id（battle_research §5.1–5.3，confirmed）。现有 `_grow_spots`（`handlers.py:13339`）的反查对任何关卡都不会命中正确出兵点，不得据此开启。

#### 7. MVP / 队长经验加成 — owner: battle — **cannot**
- 证据：`_mission_exp`（`handlers.py:14312-14327`）仍按同一基数（5016 `exp_parameter`）下发四种经验，**没有任何 MVP/队长/好感乘区**；客户端不做整关经验结算、`SetLastBattleLeaderGun` 无经验乘法（battle_research §6.1–6.2，confirmed）。
- 缺什么：官方服务端样本或产品口径；客户端不存在该公式，无法从 APK/PC 资源反推。

### B 类：战斗（8–13）

#### 8. 夜战有视野不显示敌人 — owner: battle — **fixed（服务端侧全部落地）**
- 改动：`_enemy_spot_rows`（`handlers.py:12934`）、`_spot_act_rows`（`:12979`）、`_fill_missing_spot_rows`（`:13084`）、`_attach_ally_spot_rows`（`:13265`）、`_move_ally_spot_row`（`:15488`）、`mission_start` 内联行（`:15055/:15072`）、空降落点行（`:16141`）全部补 `if_random: 0`；`_enemy_instance_rows`（`:13150-13201`）显式补齐每个 `night_enemy.from_spot_id` 的实例行。
- 本会话只读断言（夜战图 mission 151）：`len(night_spots)==len(5002 点位)`（24==24）；20 条 `night_enemy` 的 `from_spot_id` 全部有 `enemy_instance_info` 行；`_spot_act_rows`/`_enemy_spot_rows` 每行 `if_random==0`。
- 边界：**显示刷新在客户端**（第 2 项 cannot）；本项只保证数据完整。未跑 MuMu，未验证照明后是否即时显示。

#### 9. 胜利判负 / 结果投递 — owner: battle — **fixed**
- 改动：`mission_abort`（`handlers.py:15596-15752`）先 `_mission_result` 判胜负（`:15659-15665`），win → `_settle_mission_win` + `{"mission_win_result":…, "guns_in_coinMission":[]}`；已结算后 `_BATTLE` 清空时回放缓存（`:15634-15648`、`:15671-15685`，`_remember_mission_result :14488` / `_cached_mission_result :14497`，随 `battle_state.json` 落盘）；`mission_battle_finish`（`:15280`）与 `_attach_mission_result`（`:14615`）保留原口径，`mission_account`（`:15755`）保留兼容。
- 本会话只读断言（settle 打桩）：mission 1 占 `win_spot=7` → `_mission_win_check3=(True,'captureHQ')`，`abort` 返回 `['guns_in_coinMission','mission_win_result']`、settle 调用 `[('win',1)]`；胜利条件明确未达成（未占点、有梯队）→ 返回 `mission_lose_result`、settle `[('lose',1)]`。
- 已知边界（**必须按此描述**）：胜利条件"未知/无数据源"时（5073 未知 type、1404 未收到 `saveHostage` 上报、1405 无 `defend_line_start_turn`）服务端返回 win 形结果并**不落账**（无 counter/win_counter/bestrank/medal/经验）；`RequestAbortMissionHandle` 先试 lose 再试 win，所以**客户端会把这次 abort 显示成一次胜利结算**（含手动撤退）。要精确区分需要客户端可区分的战况上报，`battleFinish` 请求体与 `accountMission` 都没有该字段（battle_research §1.1–1.4，confirmed）。**不采用回 lose 形对象**（那正是第一轮修掉的"胜利判负"）。

#### 10. 每关胜利条件（5073 求值器）— owner: battle — **fixed**
- 改动：`_mission_win_type_enabled`（`handlers.py:13731-13733`，`GF_MISSION_WIN_TYPE` 默认启用）、`_split_condition_groups`（`:13755`，`|`=OR、`,`=AND）、`_win_type_check`（`:13859-13955`）、`_win_type_eval3`（`:13958-13989`，三态）、`_win_type_eval`（`:13992`，None→False）、`_mission_win_check3`（`:14098`）；`GF_MISSION_WIN_TYPE=0` 回退 `_mission_win_check_legacy`（`:14076`）仅供对照。
- 覆盖类型：1101/1102/1103/1106/1301/1303/1305/1306/1401/1402/1404/1405/2302(medal)；未识别或无数据的 type 返回 `None`（胜负判定按 False 处理），**不会误判胜利**。
- 本会话只读断言：mission 151（1402 arg 2）turn1 → `(False,'')`、turn2 → `(True,'win_type')`；mission 117（1404 arg 2）未上报 → `(None,'')`。
- 未定案：1205–1209（建筑）、1304/1309、1406/1407（5031 实例）、1408/1410、2204/2403/2406、1409（personType 映射）无数据源，统一不判胜、不判负，只首次打边界日志（`_log_win_type_boundary :13746`）。

#### 11. 卓越评级 — owner: battle — **partial**
- 已落地：`_mission_silver_ok`（`handlers.py:14330-14341`）对完整 `medal_type_silver` 列表做 `_win_type_eval(...,"medal",mid)`，空串返回 False；`_mission_payload` 的 `medal4` 改为银牌条件（`:14415`）；`_settle_mission_win`（`:14538`）保留 `medal1=rank>=3`（`:14582-14583`）、**不再写 medal2**、`medal4=silver`（`:14584-14586`）。5158 已确认是 `StcFight_success_condition`、`score_coef` 全 100，**不是 S/A/B 阈值表**（battle_research §3.1，confirmed）。
- 本会话只读断言：空 `medal_type_silver` → False；mission 117（银牌=1303）击杀前 False、击杀 `9120301` 后 True。
- **未达成**：`_mission_rank`（`:14344-14378`）仍是启发式（胜利 3 / 零阵亡 4 / 零阵亡+回合+击杀+银牌 5 / 阵亡超限 2），`GF_RANK_RULE` 默认 `"heuristic"` 只登记开关，官方 S/A/B/C 公式**不在客户端**，无法定案。

#### 12. 失败条件 — owner: battle — **fixed**
- 改动：`_mission_lose_check`（`handlers.py:14156-14190`）lose_type 分支走 `_win_type_eval(lose_type,"lose",mid)`；**删除** 1407 按 5002 点位查归属的误判分支与 2302 死分支（2302 在 `direction="lose"` 显式返回 False，`:13944-13949`）；保留 HQ 被占 / 无我方梯队 / turn_limit 兜底。1404 在未收到 `saveHostage` 上报前返回 `None`（`:13906-13921`，`hostage_reported` 复位于 `:14527`/`:15106`/`:15741`，置位于 `mission_save_hostage :15941`）；1405 用新的 `_battle_supply_line_turn`（`:14021-14041`，无 `defend_line_start_turn` 时返回 None，**不再用原始 turn**）。
- 本会话只读断言：mission 10830 的真实 lose 行 `1083091`（type 1306，args `6485306:1`）击杀前 `False`、击杀后 `True`；`9130710`（2302）在 lose 方向为 False；mission 131（1404 arg 1）未上报 → None、上报 1 人质 → True。
- 未定案：1406/1407（5031 `SpecialSpotAction` 放置数据）、1409（personType→队伍类型映射）无数据源 → 不判负；1-1（win_spot 7）、14-1（1402）已覆盖。

#### 13. 1-1 / 12-3 选队卡死 — owner: battle — **fixed（verify-only，未改代码）**
- 证据：`_spot_act_rows`（`handlers.py:12979`）对白天图**全图每点一行**，`spotAction==null` 条件消除（skillmap_research §6.1–6.3，confirmed）；第 8 项补的 `if_random` 不改变本项结论。
- 未定案：`DeploymentPlanModeController.OnClickSpotFast` 的确切 null 字段未证实；**未实机点白格**。

### B 类：技能 / 地图（14–18）

#### 14. 空降妖精释放 — owner: skillmap — **fixed**
- 改动：`_fairy_airborne`（`handlers.py:16148` 起）新增 `ftid`：校验 L1 妖精行、源点必须是该 ftid 的 person 行、目标点在 5002 且与源点 route 可达（BFS），然后把 `team_id/sangvis_team_id/vehicle_with_user_id` 与 `ally_instance_ids/squad_instance_ids` 搬到目标行（`_ensure_spot_row :16130` 保证目标行有 SpotAction）；handler 解析 `ftid`（`:16301`）并在 airborne 分支传入（`:16339-16340`）。
- 响应键：`ap / spot_act_info / fairy_skill_perform / 9 个 fairy_skill_on_* 数组`（`handlers.py:16114-16127`）。
- 未定案：`spot_belong_condition` 位语义、`start_range` 距离度量未解码，**不据此硬拒**；`noairborne/CanNotEnter` 是客户端 `SpotInfo` 字段，服务端不检查。未实机释放。

#### 15. 计划模式白色地格 — owner: skillmap — **fixed**
- 改动：本轮新增 `_spot_row_belong`（`handlers.py:12913-12932`）：1/2/3 原样、99/100 保留（对应客户端 `UpdateColor` 的 0x63/0x64 分支，inferred）、0 与 33 等未识别值归一为 3；应用于 `_spot_act_rows`（`:13013` 等）、`_fill_missing_spot_rows`（`:13104` 等）、`_enemy_spot_rows`（`:12968`）、`_enemy_instance_rows`（`:13171/:13194`）。`if_random` 上一轮已落地，本轮核对行号后未重复编辑。
- 本会话只读断言：mission 10068/10143/10520 的 `_spot_act_rows` 无 `belong∈{0,33}` 行。
- 未定案：99/100 保留使"每行 belong 严格 ∈{1,2,3}"不成立（这是刻意的，避免把隐藏点画成可点格）；`OnClickSpotFast` 的确切 null 字段未证实，未实机点击。

#### 16. 所有妖精技能 / 技能等级 — owner: skillmap — **fixed**
- 改动：`_fairy_skill_cfg_id`（`handlers.py:16049-16077`）请求 id 优先，为 0 时按 5115 `skill_id` 的 `*N` + L1 `skill_lv`（clamp 1..10）反算 `N*100+lv`；`_fairy_skill_response`（`:16101-16127`）删除伪造的 `airborne_2` 与顶层 `next_skill_cd_turn`，保留 `ap/spot_act_info/fairy_skill_perform/9 个 on_* 空数组`；`air_attack/bombard/trap` 死分支删除（注释 `:16345`），保留 `Landmines/position`（`:16341`）。
- 本会话只读断言：5046 的 240 行 group<100 全部满足 `id==group*100+level`；`_fairy_skill_response()` 键集中不含 `airborne_2`/`next_skill_cd_turn`，`fairy_skill_on_*` 全为 list。
- 未定案：`fairy_skill_perform` 条目字段顺序/类型是 inferred，未抓到官方样本，默认给**空数组**、不伪造条目；`heal/fighting` 等由客户端本地结算。

#### 17. 全局经验三建筑（设施上限）— owner: battle — **fixed**
- 改动：`_free_exp_cap`（`handlers.py:14274-14285`）改为 `_establish_param(d, 204, 1) or 0`，删除 `(202+203)×10000`，**未加 30410**；`_add_free_exp`（`:14297-14309`）按该上限钳位。依据 `Data::GetMaxGlobalExp(0x21a5ebc)`：`mov w0,#0xcc`(204) → `GetEstablishWithType` → 当前等级 `parameter_1`，**无 ×10000**（battle_research §6.5，confirmed）。
- 本会话只读断言：构造 L1 204 行 lv10 → `1920000`；lv0 → `360000`。

#### 18. 低级建筑名称/模型/升级/效果 — owner: factory — **cannot**
- 证据：`establish_upgrade`（`handlers.py:9549`）本会话未改动（仍按 371 `upgrade_condition` 做前置校验，推断值）。
- 缺什么：① 371 `upgrade_condition` 的列名/分隔语义；② `RequestEstablishUpgrade::SuccessJsonHandleData` 的响应键集；③ 低级建筑名称/模型所在的客户端表。三者在 3 份 re2 研究中均无证据，不猜。

### B 类：工厂 / 收归 / 模拟（19–27）

#### 19. 捕获概率 — owner: factory — **fixed**
- 改动：`_sangvis_success_rate`（`handlers.py:5254-5271`）`col = 15 if draw_type==2 else 14`；`sangvis_gasha_draw` 扣费列（`:5542-5551`）：2→`author_price`(605)、1 且 `if_event=0`→`daily_price`(604)、1 且 `if_event=1`→不扣 604/605（事件券 id 未定位时默认**拒绝**抽取，`GF_SANGVIS_EVENT_TICKET=1` 才放行）、0→免费不扣；免费上限 `GF_SANGVIS_FREE_MAX` 默认 0（`:5581-5590`）。响应键不变（`:5700-5705`）。
- 本会话只读断言：rate(5,1)=10000、(3,1)=5000、(1,1)=2500、(1,2)=10000。
- 未定案：draw_type=0 的官方免费次数上限、事件券 item id 未定位（标 unresolved）。

#### 20. 捕获失败补偿 — owner: factory — **fixed**
- 改动：`_gasha_compensation`（`handlers.py:5285-5319`）删除四资源块与 `state.add_wallet`，只保留 5097 `trans_num`（回退 `606:50`）；重复条目口径 `GF_GASHA_TRANS_DUP`（默认 50=max，≥100 两条都发，`:5297`）；常量注释（`:5092-5105`）写明 `sangvis_cost_res` 是 `SangvisTeam::get_CostRes`（VA `0x28a428c`）的梯队出击消耗、四资源补偿无来源已移除。
- 未定案：`5097.trans_num` 的 `606:50,606:50` 一条是 50 还是 100 未证实（默认 50）。

#### 21. 火神随机池 — owner: factory — **fixed**
- 改动：`handlers.py:5599-5608`：`draw_type==2`（或无 `area` 的旧存档）从整池 `content` 抽；`draw_type` 0/1 只在 `rec["area"]` 内抽；`draw_param` 按请求使用、不强制 10。
- 未定案：火神是否包含全部 BOSS、滑条数量与硬编码 `draw_param=10` 的关系。

#### 22. 内核商店 5104 meta — owner: factory — **fixed**
- 改动：`_sangvis_mall_list_payload`（`handlers.py:6219-6236`）返回数组 `[{id,num}]`（num=已兑换次数，客户端 `get_cycleNum=quota-num`）；`sangvis_get_mall_list`（`:6239-6252`）直接回该数组；`sangvis_exchange_mall`（`:6255`）成功 `{status:1, prize:<Package>}`、失败 `{status:0}`（`prize` 由实际发放清单构造，`:6166-6216`）；顺带修复 `_grant_sangvis_mall_prize` 把 gun 列空值 `"0"` 当有奖的旧 bug（`:6081-6097`，只有正数 gun 才算真奖励，否则 4213/4204 这类真奖在皮肤/家具表的货发不出去）。
- 本会话只读断言：`_sangvis_mall_list_payload({})` 是 list、23 个元素、每个恰为 `{id,num}`。
- 未定案：`prize` 内部键组合未全部实抓（按实际发放清单构造合法 Package）。

#### 23. 模拟作战响应 — owner: factory — **fixed**
- 改动：`_simulation_response`（`handlers.py:14788-14826`）把 `_simulation_grant` 实发 pkg 转成增量键 `mp/ammo/mre/part/user_exp/coin1/coin2/coin3/item/gift_item`（item/gift_item 为 `{"<id>":count}`；coin1/2/3 取 coins 1/2/3，其余币种并入 item）；`mission_simulation`（`:14853`）成功路径返回该 dict、失败仍 `{}`。
- 本会话只读断言：5235 行 1103 = `{'id':1103,'item_ids':'511','prize_id':'200001'}`；`count=1` 的响应 `{'mp':0,'ammo':0,'mre':0,'part':0,'user_exp':0,'item':{'511':1}}`（零值键也下发，客户端 Contains 守卫）。
- 未定案：coin1/2/3 与 Package `coins` 的映射无官方样本。

#### 24. 装备强化进度 — owner: factory — **fixed（经验公式）；资源成本 inferred**
- 改动：`_equip_strengthen_exp`（`handlers.py:17866-17914`）按客户端 `CalculateExpFromList(0x39944b8)` 重写：basic_equip_exp[rank] × 同 id 的 `same_equip_exp_rate`、`food.equip_exp≥1` 加 `ceil(0.8×equip_exp)`、最后 `floor(total×(100+reduction)/100)`，胶囊单独 floor 后相加；`reduction` 取 `GF_EQUIP_EXP_REDUCTION` 默认 0（L1 无 function_skill 数据源）。`_equip_powerup_cost`（`:17813-17863`）按 `GetResourceCost(0x3994f74)` 结构重写，`K=GF_EQUIP_COST_K` 默认 100。
- 本会话只读断言（真实 5038 装备 id，rank2）：非同 id food(exp100) → 130；+1 胶囊 → 230；同 id → 230；`GF_EQUIP_EXP_REDUCTION=20` → food 156、food+胶囊 276。
- 未定案（inferred）：`K` 与 `EquipInfo[+0x118]/[+0x8c]` 的字段名未定位（暂用 `equip_lv_limit`/目标当前 `equip_exp`）。

#### 25. 快速制造妖精 — owner: factory — **fixed（verify-only，未改代码）**
- 证据：AST 路由集中不存在 `Fairy/quickDevelop`（只有 `Gun/quickDevelop` `handlers.py:8605`、`Equip/quickDevelop` `:12481`），与客户端路由表一致（factory_research §6.1，confirmed：`metadata.memfix.dat` 的 `Fairy/` 字面量无 `quickDevelop`）；`fairy_develop`/`fairy_finish_develop`/`fairy_finish_all_develop` 已处理 `build_quick`/`if_quick`。
- 未定案：同会话立即到账未实机（inferred）。

#### 26. 不同公式不同池 — owner: factory — **fixed**
- 改动：新增只读 `_stc_zip_rows`（`handlers.py:170`）/`_parse_stc_blob`（`:117`，zipfile+struct、mtime 缓存、不落盘、列名硬编码）；`FORMULA_5068_ENABLED`（`:8837`，默认 1）、`_formula_5068_match`（`:8858`）、`_formula_5068_gun_ids`（`:8909`，读 `preview`）、`_formula_5068_equip_pool`（`:8925`，读 `produce_preview`）；`_formula_of`（`:8956-9004`）命中时把行挂 `formula["stc_5068"]`（副本，不污染 `DEVELOP_FORMULAS`）；`roll_gun`（`:9087`）/`roll_equip_id`（`:12237`）改用 5068 池，未命中打印并回退旧池。
- 本会话只读断言：`_stc_zip_rows("5068")` 60 行（dt1=6/dt2=7/dt3=20/dt6=8）；枪 400/400/100/200 → 行 2（dt1），4000/4000/1000/2000 → 行 7（dt2）；preview 池 76 vs 65 且不相等；装备 140/10/110/10 → 行 13（dt3），70/10/150/30 → 行 16。
- 与研究的冲突（按实测修正，报告如实记录）：① 研究称 5068 枪 id 池在 `content`，**表数据实测 `content` 是 `recommended_formula-*` 文案 key，真池在 `preview`**；② 研究称 `develop_type=6` 是"精准装备"，**实测 8 行 dt=6 全是 `background=fairy_bg`、preview 与 5115 rank 一一对应（1★=15/16/17 等）**，因此实现只把 dt=6 当妖精、不用于装备，也没把妖精池切到 5068（按计划保持 5115）。
- 未定案：`develop_type` 与客户端 UI 档位的精确映射、`special_develop_guarantee=10000,3` 语义。

#### 27. 同公式输出变化 — owner: factory — **fixed**
- 与第 26 项同一处代码。枪的普通/重型由资源总量推断（dt1 总量约 420..2100、dt2 约 11000..17000，分界 `FORMULA_5068_HEAVY_TOTAL=5000`，`handlers.py:8838`）；装备按四资源四元组匹配 dt3/4；`input_level` 仍只经 `_formula_special_input` 计算特殊投入，不参与星级过滤。
- 本会话只读断言：同枪型两组资源映射到不同 5068 行（2 vs 7）且 preview 池不同（76 vs 65）；两条装备公式映射 row13/row16。
- 未定案：同第 26 项（UI 档位映射）。

### B 类：采购（28–29）

#### 28. 3/4★ 家具池 — owner: skillmap — **fixed**
- 改动：保留 `GASHA_EXTRA_YEARS/RANKS` 与"年份 ∪ 低星"并集，`GASHA_LOWSTAR_ENABLED`（`handlers.py:347`）默认 1；注释改为数据事实（2023–2025 全 rank5；rank3/4 仅 2016–2020），并一次性 `state.log_note` 记 year/rank 计数（`:1366-1371`）。
- 观察值（skillmap 实施结果，未在本会话复跑）：LOWSTAR=1 → 池 2025 共 596 行（year=79、rank=461）；LOWSTAR=0 → 56 行。
- 未定案：官方"最新池是否允许低星补充"是产品口径（inferred）；按第 28 项明文要求保留并集并写清。

#### 29. 兑换券与皮肤到账 — owner: skillmap — **fixed（verify-only，未改代码）**
- 证据：`dorm_gasha_draw` 固定赠送 `tickets = draw + (1 if draw == 10 else 0)`（`handlers.py:1531-1532`，单抽 +1/十连 +11，与重复数无关）；`ITEM_EXCHANGE_COIN=42`（`:334`）；`Dorm/gasha_exchange`（`:1551`）扣除券并在换皮肤时写 L1 `skin_with_user_info`（`:1582`）；到账靠 `Index/index` 整包 L1 下发，无独立到账端点、无需新增（skillmap_research §3.1–3.4，confirmed）。
- 本会话只读断言：`ITEM_EXCHANGE_COIN==42`。
- 未定案：同会话立即生效未实机（inferred：重登最稳）。

## 3. 第一轮 26 项回归结论

回归对象：`WORKFLOW_REMAINING_2.md` §C 的 26 项（A1–A3、C3、C4、D1–D3、J2、K1、L2、L3、M1–M4、M7、M8、N1、O2、O3、P1、P3、P4、P6、P7）。

**结论：未发现回退。**依据分三层，且明确各层未覆盖的部分：

1. **静态存在性扫描（本会话执行，§4.4）**：26 项对应的全部函数与路由仍在（`defs_bad=[]`、`routes_missing=[]`），`handlers=232`；关键行为常量/文案仍在（`ITEM_EXCHANGE_COIN=42`、`SIMULATION_DAILY_TICKETS=12`、不可达提示"无法到达目标"）。
2. **只读行为抽样（本会话执行，§4.3）**：共 18 条断言全部 PASS（`FAILS=[]`），覆盖 A3（tt1→{1,3}、tt2→{1,3,4}）、K1（`_mission_exp(101)` 基数 == 5016 `exp_parameter`=50）、O3（消耗 1101→1、1103→3、m_type=4→3）、M2/M4（daily/author 概率）、P1（券常量），以及 `settle_explore_midway`/`_add_free_exp`/`_mission_payload`/`_establish_prereq_ok`/`sangvis_develop_chip`/`_automission_settle`/`_vehicle_component_feed_exp` 7 个函数的存在性。
3. **实施/复核结果中记录的回归抽样（材料，本会话未复跑）**：返修轮复跑了 mission 1 abort→lose+settle、11482 空编队 ally-only→win、`upgrade/develop` 路径、夜战 belong 扫描（10068/10143/10520 无 0/33）、sim 1103、结算缓存 uid 命中/未命中，末行 `ALL_OK`；工厂轮声明未删除第一轮 M2/M4/O3/P3/P4 等路径。发布/收归轮次汇总：

| 回归项 | 本轮证据（类型） | 结论 |
|---|---|---|
| A1 探索中途奖励 | `settle_explore_midway` 存在（`handlers.py:2717`）；3 点/type=25 逻辑未改（静态） | 未回退；**未跑运行时** |
| A2 5054 携带道具 | `_explore_item_effects`（`:4122` 附近）与 `explore_start` 均在（静态） | 未回退；未跑运行时 |
| A3 5056 中途资源 | 本会话断言 tt1→{1,3}、tt2→{1,3,4} | 通过 |
| C3 失败撤退 | `mission_battle_finish`/`_finish_battle` 均在；lose 结算路径本会话断言 `settle [('lose',1)]` | 通过（结算侧） |
| C4 四种经验 | `_mission_exp`（`:14312`）/`_add_free_exp`（`:14297`）/`_mission_payload`（`:14381`）均在；K1 断言通过 | 未回退 |
| D1 自律 start | `start_auto_mission`（`:9748`）在 | 未回退；未跑运行时 |
| D2 自律 finish | `_automission_settle`（`:8104`）在 | 未回退；未跑运行时 |
| D3 自律 quick/预设 | `quick_auto_mission`（`:9839`）、`mission_auto_mission_presets`（`:9879`）在 | 未回退；未跑运行时 |
| J2 不可达提示 | `mission_team_move` 在且"无法到达目标"文案在（静态） | 未回退；未实机点不可达点 |
| K1 每关基础经验 | 本会话断言：101 → 50 == 5016 `exp_parameter` | 通过 |
| L2 建筑前置 | `establish_upgrade`（`:9549`）与 `_establish_prereq_ok` 在；本项属 factory/cannot 未改 | 未回退 |
| L3 芯片研发接口 | `sangvis_develop_chip` 在；工厂轮声明未动 5093 闸门 | 未回退 |
| M1 Boss 行 | `sangvis_gasha_draw` 的 BOSS 28 键行逻辑在（`:5634-5653`） | 未回退 |
| M2 电子脉冲 | 本会话断言 rate(5,1)=10000、(3,1)=5000、(1,1)=2500（daily 口径 = 第二轮纠正后的正确语义，计划 §7 M2 即"按 daily 概率、不误用 author"） | 通过 |
| M3 刷新冷却 | `sangvis_gasha_refresh` 在 | 未回退；未跑运行时 |
| M4 火神 | 本会话断言 rate(1,2)=10000（author 口径） | 通过 |
| M7 成功移除池 | `handlers.py:5615-5617`：成功才 `content[pick]-1`、0 计数保留键 | 未回退（静态直读） |
| M8 3★重置 | `sangvis_gasha_reset` 在 | 未回退；未跑运行时 |
| N1 拆解融合势力 | `sangvis_retire` 在 | 未回退；未跑运行时 |
| O2 每日 12 | `settle_simulation_daily`（`:14829`）在；`SIMULATION_DAILY_TICKETS=12`（`:14681`） | 未回退 |
| O3 模拟消耗/奖励 | 本会话断言消耗 1/3/3；5235 行 1103 与发放 pkg 一致 | 通过 |
| P1 兑换券 | 本会话断言 `ITEM_EXCHANGE_COIN==42`；`1531-1532` 单抽 +1/十连 +11 | 通过 |
| P3 装备校准 | `_equip_adjust_reroll`/`equip_adjust` 在 | 未回退；未跑运行时 |
| P4 妖精强化/校准 | `fairy_eat_fairy`（`:10592` 装饰器已修）/`fairy_adjust` 在 | 未回退 |
| P6 组件强化 | `vehicle_upgrade_component`、`_vehicle_component_feed_exp` 在 | 未回退 |
| P7 融合开发/强化 | `sangvis_develop_chip`/`sangvis_finish_develop`/`sangvis_advance` 在 | 未回退 |

**未覆盖（必须看作未验证）**：26 项中的多数只做了"存在性 + 关键常量"级核对，**没有**逐项运行时复跑；A1/A2/D1–D3/J2/M3/M8/N1/P3/P6/P7 的行为正确性依赖第一轮报告与实施代理的自述；实机全部未做。

## 4. 本轮执行的检查与原始结果

> 以下 §4.1–§4.4 的命令都是**本会话实际执行**的；§4.5 列出未执行的项。

### 4.1 编译与静态检查

```bash
cd /d/claude/gf/gfserver
python -m py_compile server/handlers.py server/gfserver.py server/state.py
# PY_COMPILE_EXIT=0（无输出）
```

```bash
cd /d/claude/gf
python -   # 计划 §1.2 原样 STATIC_CHECK（AST @handler + 12 条必需路由 + 13 张表）
# handlers=232 dups=[] missing=[] data=[]
```

```
handlers=232 dups=[] bad_arity=[]      # 独立 arity 检查（全部 (uid, req)）
```

### 4.2 数据/URL 安全检查

```bash
cd /d/claude/gf/gfserver
python -   # 计划 §1.4 原样：18 张表 rows 非空
# 5016=3986 5038=496 5039=3107 5061=2321 5073=1176 5097=3 5104=4769 5106=242
# 5158=49 5216=17 5217=5 5218=149 5235=15 5030=8 5031=2846 5035=16944 5046=6137 5115=54
# data_bad= []
```

```bash
cd /d/claude/gf/gfserver
python -m tools._verify_gasha
# RESULT: ALL_OK（池 0/153/154 播种、schema、start/end 类型、area/reward 恒非空）
```

```bash
cd /d/claude/gf/gfserver
grep -nE 'requests\.(get|post)|urlopen|urllib\.request|http\.client|aiohttp|httpx|create_connection|socket\.socket' server/handlers.py server/gfserver.py
# hits=0（handlers.py:0、gfserver.py:0）——未新增出站 HTTP
grep -rnE '...' server --include='*.py'
# 全 server 目录仅 2 处 _socket.create_connection，均在 server/chess_gateway.py:2125/2259（开发自测入口，非 HTTP handler 路径，本轮未改动）
```

### 4.3 只读断言（导入 `handlers`，`GF_RESUME=1`，`state.mutate/log_note/_save_battle_state/_clear_battle_l1/settle` 打桩；运行前后对 `l1.json`/`l1.changes.log`/`battle_state.json` 做 SHA256 比对 → `L1_UNCHANGED=True`；`l1.json` 运行前 SHA256 前 16 位 = `b30f61ab4171a42f`）

| 组 | 覆盖项 | 关键输出 |
|---|---|---|
| 1 | 8/15/10/12/11/16/17/5/4 | 151：`night_spots` 24==24、20 条 `night_enemy` 全覆盖、`if_random` 全 0；10068/10143/10520 无 belong 0/33；151 turn1 (False,'')→turn2 (True,'win_type')；131 1404 未上报 (None,'')→上报 (True,'win_type')；空银牌 False、117 击杀后 True；5046 240 行 id=group*100+level；`_fairy_skill_response` 无 `airborne_2`/顶层 `next_skill_cd_turn`；204 lv10=1920000、lv0=360000；`target_moved_step` = `{"5003":{"3":{"1":1}}}`；友军 103/101→2、0/104→0（路由图为桩，单元级） |
| 2 | 9/12 | abort：占点胜 → `['guns_in_coinMission','mission_win_result']` + settle `[('win',1)]`；明确未达成 → `mission_lose_result` + `[('lose',1)]`；117 未知 → `mission_win_result` + settle `[]`；10830 lose 行 `1083091`(1306) 击杀前 False → 击杀后 True；`9130710`(2302) 在 lose 方向 False |
| 3 | 24/26/27 | 5068 rows=60（dt1=6/dt2=7/dt3=20/dt6=8）；枪 light→行 2(dt1)/heavy→行 7(dt2)，池 76 vs 65；装备 → 行 13/行 16；装备经验 130/230/230；reduction=20 → 156/276 |
| 4 | 23/22 | 5235[1103]=`{item_ids:'511',prize_id:'200001'}` → 响应 `{'mp':0,'ammo':0,'mre':0,'part':0,'user_exp':0,'item':{'511':1}}`；`getMallList` 是 list、23 元素、键恰为 `{id,num}` |
| 5 | 26 项回归抽样 | A3/K1/O3/M2/M4/P1 共 18 条断言全部 PASS，`FAILS=[]` |

### 4.4 第一轮 26 项静态回归扫描

```bash
cd /d/claude/gf
python -   # AST：26 项函数 + 20 条关键路由 + 关键常量/文案
# defs_bad= []   routes_missing= []   handlers= 232
# P1 tickets +11 -> True / O3 daily 12 -> True / J2 unreachable msg -> True
# REGRESSION_SWEEP_EXIT=0
```

### 4.5 未执行（不得当作通过）

- `python tools/verify_plan2.py --item <ID>`：文件不存在（`ls` exit=2），§0.6 的治理项未裁决。
- 未启动 `gfserver.py`；未发 curl/HTTP。
- 未做 MuMu 实机（§6 清单全部为待办）。
- 未跑 `GF_RESUME=1` 的退出→重登→续战；未跑 `GF_SUMMON_ENEMY=1`；未跑 `GF_MISSION_WIN_TYPE=0` 对照的完整回归（仅代码直读确认回退分支存在）。
- 未对 5031/5035/5046/5104 的推断列做客户端交叉验证。

## 5. 未定案 / 未启用汇总（不写成已验证）

1. `after_duplicate1_gun_exp` 仍下发空数组 `[]`：元素 `{team_id, exp}` 与枪实例/队伍 id 的对应关系未定案（battle_research §1.2/§6.4 只确认容器形状），不伪造条目。
2. 官方 rank（S/A/B/C）公式不在客户端：`_mission_rank` 保持启发式，`GF_RANK_RULE` 仅登记开关。
3. 1406/1407（5031 `SpecialSpotAction` 放置数据）、1409（personType→队伍类型映射）、1405（`defend_line_start_turn` 无下发/上报途径）、1205–1209、1304/1309、1408/1410、2204/2403/2406 无服务端数据源 → 统一不判胜/不判负。
4. 1404 人质数依赖 `Mission/saveHostage` 上报；该路由实机 0 次调用 → 12-3 这类关卡在服务端口径下走"未知 → win 形结果、不落账"（客户端显示胜利）。
5. `GF_RESUME=0` 保持关闭：格式已修，落位仍不可达（既往探针，本轮未复跑）。
6. `GF_SUMMON_ENEMY=0` 保持关闭：无正向点位数据。
7. 捕获 `draw_type=0` 免费上限、事件券 item id；`5097.trans_num` 重复条目 50 vs 100；火神池是否含全部 BOSS。
8. 5104 `prize` 内部键组合、模拟 `coin1/2/3` 官方样本；装备成本 `K`/`EquipInfo+0x118/+0x8c`；5068 的 `develop_type`↔UI 档位映射、`special_develop_guarantee` 语义。
9. 妖精 `fairy_skill_perform` 条目 schema（inferred，空数组）；`spot_belong_condition`/`start_range` 语义；`spot_act_info.belong` 的 99/100 语义（inferred）。
10. 采购低星并集是否应是官方口径（产品决策）；`GLN_GC_white.usm`/`GLN_GC_rainbow.usm` 缺失；剧情文本表空值。

## 6. 实机 MuMu 验收清单（逐项，全部待办）

> 计划 §9 的清单原样带上，并标注对应的本轮状态。**以下任何一条都没有在本工作流内执行**。

- **采购**：单抽/十连过场（确认 `.usm` 缺失结论）→ 第 1 项 cannot；低星池预览 → 第 28 项；兑换券 +1/+11、皮肤兑换后重登到账 → 第 29 项。
- **战斗**：1-1 占指挥部胜、14-1 坚持 2 回合、12-3 人质条件、10830 保护目标失败 → 第 10、12 项；battleFinish→abortMission 胜利结算 → 第 9 项；rank/medal4/medal2 → 第 11 项。
- **夜战**：照明后敌人是否显示 → 第 2、8 项；计划模式点白格/不可达点 → 第 13、15 项；友军 101/103 移动 → 第 4 项；空降落位 → 第 14 项。
- **续战**：`GF_RESUME=1` 退出→重登→继续作战 → 第 5 项（**预期仍空图，记录即可，不得写成已修复**）。
- **收归**：十连/失败补偿、draw_type 0/1/2 扣费与概率、火神池、内核商店列表/兑换、刷新/重置 → 第 19–22 项。
- **模拟**：`Mission/simulation` 成功面板奖励显示 → 第 23 项。
- **装备/妖精**：`Equip/eatEquip` 经验飘字与资源 → 第 24 项；`Fairy/develop` quick、`Fairy/finishDevelop` if_quick → 第 25 项。
- **建筑**：低级建筑升级/名称/模型 → 第 18 项（先补证据再实机）。
- **通用开关**：`GF_MISSION_WIN_TYPE=0`（对照）、`GF_RANK_RULE`、`GF_GASHA_LOWSTAR=0`、`GF_GASHA_TRANS_DUP=100`、`GF_FORMULA_5068=0`、`GF_EQUIP_COST_K`、`GF_EQUIP_EXP_REDUCTION`、`GF_ALLY_MOVE_AI` 各跑一次对照。
