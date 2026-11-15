# 第二轮修复范围（2026-10-19）

来源：`gfserver/docs/WORKFLOW_FIX_REPORT.md` 的 §1/§2，以及用户在 2026-10-19 的逐条对账。
本轮只处理下面列出的 29 项；第一轮已落地的 26 项只做回归，不得回退。

## A. 明确未完成 / 未生效（7 项，必须处理）

1. **采购过场动画**：第一轮只取证，没有改响应。查 `RequestDrawRewardHandle` / Gashapon 控制器，确认动画由服务端哪个字段触发；能服务端触发就改响应，不能就给出明确结论和客户端侧证据。
2. **夜战视野规则**：命中 -90%、夜视装备、迷雾只显示归属、HG 周围 1 格、雷达 2 格。确认这些规则由客户端战斗逻辑还是服务端 `spot_act_info/night_spots` 决定；服务端能影响的必须落地，不能影响的写清边界。
3. **剧情显示**：5016 `mission_describe` 空 3948、`mission_tip` 空 3446、`guide_cdn` 空 3986；`Mission/drawEvent` 仍回 `[]`。从客户端语言表/剧情资源找真实文案或事件，能补就补；不能补的列出缺口，不要猜文案。
4. **友军按预设策略移动**：`Mission/allyMySideMove` 目前 `GF_ALLY_MOVE_AI` 默认空 = 原地不动。反汇编 5061 `ai` 三段语义，确定哪些码允许移动、路径选择规则；证据充分就默认启用，否则保留开关并写清原因。
5. **退出续战**：`GF_RESUME=0` 默认关闭；`target_moved_step` 的 type/step 语义未实机。反汇编 `LoadMoveStepData` 的 bool=1 分支，确认外层键/type/step；能定案就默认打开并做退出→重登→续战的静态/离线验证。
6. **机场刷敌**：`GF_SUMMON_ENEMY=0` 默认关闭；5002→5031→5030 映射是推断。确认 `grow_enemy_pool>0` 的真实列和哪些关卡有点位；有数据的关卡默认启用，没有数据的保持关闭并列出。
7. **MVP / 队长经验加成**：`_mission_exp` 注释明确“官方公式未找到，先按同一基数下发”。从客户端反汇编/资料确认 MVP、队长、好感度加成的乘区与上限；能定案就实现。

## B. 部分完成 / 推断（22 项，必须定案或明确边界）

### 战斗
8. **夜战有视野不显示敌人**：`night_spots/night_enemy` 已补，但 `SpotAction.set_Show` 只在 `RequestMissionCombinationHandle` 调用。确认照明/部署后客户端是否还有别的刷新入口；服务端能做的全部落地。
9. **胜利判负 / 结果投递**：`RequestBattleFinishHandle` 不调用 `AnalysisMissionResult`；确认普通胜利的 win/lose 对象由哪个端点消费（battleFinish / accountMission / startTurn / endTurn / checkSquadBattle 等），把结果挂到真实消费点。
10. **每关胜利条件**：目前只做 5073 的 1402/1404/1303 胜、1407/2302 负和 `turn_limit`。把 5073 全部 `type` 与 5016 `win_type` 的引用关系铺开，覆盖能确定的类型；未知类型不得误判胜利。
11. **卓越评级**：`_mission_rank` 是保守规则，没有接 5158 阈值表。确认 5158 的字段与 5016 `medal_type_silver` 的关系，按关卡实现 S 评级。
12. **失败条件**：HQ 被占、无我方梯队、1407/2302、turn_limit 已做；补特殊关卡条件，尤其是 1-1、12-3、14-1 和带人质/指挥部的图。
13. **1-1 / 12-3 选队卡死**：`DeploymentSpotController.spotAction/spotInfo` 的具体 null 字段未证实。结合 crashlog、`spot_act_info/night_spots/enemy_instance_info/ally_instance_info` 的补齐逻辑，定位并消除 NRE 条件。

### 技能 / 地图
14. **空降妖精释放**：`Mission/fairySkillPerform` 已注册，`airborne` 已搬队；确认释放条件（目标点、地形、AP、消耗）和响应最小键集。
15. **计划模式白色地格**：补点位行只能缓解；确认客户端点白格依赖的字段（`spotAction`/`spotInfo`/`spot_act_info`）并让服务端数据完整。
16. **所有妖精技能 / 技能等级**：`fairySkillPerform` 同族已注册；逐项确认照明、空降、炮击、增援、治疗等 loader 需要的键；按 `mission_skill_config_id`/`skill_lv` 选择正确效果档。
17. **全局经验三建筑**：目前只接 20210/20310；把 30410 双月天气系统加进 `_free_exp_cap`，按当前等级 `parameter_1` 计算。
18. **低级建筑名称/模型/升级/效果**：确认 371 行 `upgrade_condition` 的列语义和服务端 `establish_upgrade` 的响应；低级建筑的名称/模型由客户端数据决定，服务端不要臆造。

### 工厂 / 收归 / 模拟
19. **捕获概率**：5097 `daily_successr/author_successr` 已用；确认 1★100/2★50/3★25 的映射与 `draw_type` 关系。
20. **捕获失败补偿**：`_gasha_compensation` 数值是推断；确认四资源和 `trans_num` 的真实口径。
21. **火神随机池**：`draw_type=1/2` 已处理；确认火神从池中随机抽取、与电子脉冲目标池不同的具体实现。
22. **内核商店 5104 meta**：5104 是唯一不由 `_columns.json` 来源的表；用客户端 `Cmd.StcSangvis_exchange_mall` 字段序/样例行确认列名与顺序。
23. **模拟作战响应**：`Mission/simulation` 成功路径仍回 `{}`；反汇编 `RequestSimulationRaid` 的响应解析，确定必需键。
24. **装备强化进度**：`Equip/eatEquip` 公式是推断；从客户端面板/反汇编确认 food 经验、item 50 胶囊、资源消耗和进度显示口径。
25. **快速制造妖精**：Gun/Equip `quickDevelop` 已有；`Fairy/quickDevelop` 未注册（客户端也没有该路由）。确认妖精制造是否走 `Fairy/finishDevelop` 的 quick 参数；能补就补。
26. **不同公式不同池**：`roll_gun/roll_equip_id/roll_fairy_id` 用 `obtain_ids` + `special_*`；确认 5005/5038/5115 的 `obtain_ids` 语义和重型建造档位对池子的影响。
27. **同公式输出变化**：与 26 合并；确认同一公式下不同资源/档位会改变人形/装备/妖精池，而不是固定出同一件。

### 采购
28. **3/4★ 家具池**：目前是“年份 ∪ 低星”并集；确认官方卡池规则，若数据里没有 2023–2025 的 rank3/4，就保留并集并写清。
29. **兑换券与皮肤到账**：券 +1/+11 已改；确认皮肤兑换/到账的响应和 L1 写入，必要时补兑换端点。

## C. 第一轮已落地，只做回归（26 项，不得回退）

A1–A3 前进营地；C3 失败撤退、C4 四种经验；D1–D3 自律；J2 不可达提示；K1 每关基础经验；L2 建筑前置、L3 芯片研发接口；M1 Boss 行、M2 电子脉冲、M3 刷新冷却、M4 火神、M7 成功移除池、M8 3★重置；N1 拆解融合势力；O2 每日 12、O3 模拟消耗/奖励；P1 兑换券、P3 装备校准、P4 妖精强化/校准、P6 组件强化、P7 融合开发/强化。

## D. 硬约束

- 只改 `gfserver/server/handlers.py`（必要时加 `gfserver/tools/` 下的只读校验脚本）；不改 APK、不改 PC 资源、不写 L1 测试数据。
- 服务端如需新增出站 HTTP：仅允许 http/https；发请求前校验 host，拒绝 localhost、环回、私有和保留地址。
- 每次改完必须 `python -m py_compile gfserver/server/handlers.py gfserver/server/gfserver.py gfserver/server/state.py` 退出码 0。
- 能默认启用的修复默认启用；证据不足的保留 `GF_*` 开关，并在报告里写明“未定案/未启用”。
- 每项必须给出 `handlers.py:line` 或反汇编地址/命令输出作为证据；不得把“推断”写成“已验证”。
- 实机 MuMu 验收不在本工作流内，但报告必须给出逐项实机清单。
