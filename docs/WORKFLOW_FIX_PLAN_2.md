# 第二轮修复逐项计划（2026-10-19）

- 范围：`docs/WORKFLOW_REMAINING_2.md` 的全部 **29 项**（A 类 1–7、B 类 8–29），外加 C 类 **26 项第一轮回归**（只复核、不改代码）。
- 代码基线：`gfserver/server/handlers.py`，232 条 `@handler` 路由（`WORKFLOW_FIX_REPORT.md` §4.2）。
- 本文件只是计划，不改代码、不启动服务端、不写 L1。所有行号均以本轮实际读取的 `handlers.py` 为准。
- 状态口径：
  - `implement`：协议/公式/数据语义已由 `docs/re2/*_research.md` 的 confirmed 证据或本次实读数据支持，必须落代码。
  - `verify-only`：第一轮已落地、或本轮证据表明现有实现已正确，只做独立复核，不改行为。
  - `cannot`：服务端没有可实施的杠杆，或缺少无法在本工作流内补的证据；写明缺什么，不猜。
- 证据口径：`confirmed` = 反汇编/表数据/日志直接支持；`inferred` = 由结构/命名推断，未实机复现。计划中所有 `inferred` 都显式标注，不得在报告中改写成“已验证”。

## 0. 硬约束（逐条执行）

1. 只改 `gfserver/server/handlers.py`；必要时只增加 `gfserver/tools/` 下的只读校验脚本。不改 APK、不改 PC 资源、不写 L1 测试数据。
2. 服务端如新增出站 HTTP：仅允许 `http/https`；发请求前校验 host，拒绝 localhost、环回、私有和保留地址。本轮 29 项均不需要新增出站 HTTP。
3. 每次改完必须执行：
   ```bash
   cd /d/claude/gf/gfserver
   python -m py_compile server/handlers.py server/gfserver.py server/state.py
   ```
   退出码必须为 0。
4. 能默认启用的修复默认启用；证据不足的保留 `GF_*` 开关，并在报告里写明“未定案/未启用”。
5. 每项必须给出 `handlers.py:line` 或反汇编地址/命令输出作为证据；不得把“推断”写成“已验证”。
6. 实机 MuMu 验收不在本工作流内；本计划 §9 给出逐项实机清单，最终报告必须原样带上。

## 1. 全局验收命令与校验器

### 1.1 已有命令（每项都必须先过）

```bash
cd /d/claude/gf/gfserver
python -m py_compile server/handlers.py server/gfserver.py server/state.py
# 期望：无输出，退出码 0
```

### 1.2 静态端点检查（沿用第一轮 STATIC_CHECK 口径）

```bash
cd /d/claude/gf
python - <<'PY'
import ast, json, os, sys
p='gfserver/server/handlers.py'
src=open(p,encoding='utf-8').read()
tree=ast.parse(src)
names=[]
for n in tree.body:
    if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
        for d in n.decorator_list:
            if isinstance(d,ast.Call) and isinstance(d.func,ast.Name) and d.func.id=='handler':
                if d.args and isinstance(d.args[0],ast.Constant): names.append(d.args[0].value)
dups=sorted({x for x in names if names.count(x)>1})
req=['Mission/battleFinish','Mission/combinationInfo','Mission/simulation',
     'Sangvis/gashaRefresh','Sangvis/retireSangvis','Sangvis/getMallList',
     'Sangvis/advance','Sangvis/finishUpgrade','Fairy/skillUpgrade',
     'Gun/finishDevelop','Mission/fairySkillPerform','EstablishUpgradeStart']
missing=[r for r in req if r not in names]
print('handlers=%d dups=%s missing=%s' % (len(names), dups, missing))
sys.exit(1 if (dups or missing) else 0)
PY
# 期望：handlers>=232 dups=[] missing=[]，退出码 0
```

### 1.3 新增只读校验器 `tools/verify_plan2.py`

所有 implement/verify-only 项的离线验收统一走：

```bash
cd /d/claude/gf/gfserver
python tools/verify_plan2.py --item <ID>
# 期望：PASS <ID>；失败：FAIL <ID> <原因>，退出码非 0
```

校验器约束（写进脚本头注释）：

- 只读：不调用 `state.mutate`，不写 `content/player/l1.json`、`l1.changes.log`、`server/data/battle_state.json`。
- 导入 `handlers` 前设置 `GF_RESUME=1`，避免 `handlers.py:13045` 的 `_clear_stale_resume_on_startup()` 写 L1；导入后按需把 `handlers.RESUME_ENABLED` 改回 `False`。
- 运行前后对 `server/content/player/l1.json` 与 `l1.changes.log` 做 SHA256 比对，不一致即 FAIL。
- 需要调用会落账的 handler 时，先 monkeypatch `_settle_mission_win` / `_settle_mission_lose` / `state.mutate` 为纯函数桩，再断言响应键。
- 数据断言直接读 `server/data/stc/*.json` 与 `server/data/cdn/stc_package.zip`，不依赖 `port/` 下的临时目录。

### 1.4 数据完整性检查（沿用第一轮）

```bash
cd /d/claude/gf/gfserver
python - <<'PY'
import json, os
for t in ['5016','5038','5039','5061','5073','5097','5104','5106','5158',
          '5216','5217','5218','5235','5030','5031','5035','5046','5115']:
    d=json.load(open('server/data/stc/%s.json'%t,encoding='utf-8'))
    rows=d.get('rows') if isinstance(d,dict) else d
    print('%s rows=%d ncols=%d'%(t,len(rows or []),len((rows or [[]])[0])))
PY
# 期望：18 张表全部非空
```

## 2. A 类：明确未完成 / 未生效（1–7）

### 1. 采购过场动画 — owner: skillmap / status: cannot

- **证据**：`docs/re2/skillmap_research.md` §1.1–1.3。
  - `GashaponController::RequestDrawRewardHandle`（VA `0x3498be4`）只读 `furniture / id / dorm_with_user_id / cosmetic / decompose / cosmetic_item / decompose_list / gift_id / num / exchange_tickets`；`furniture` 非空即进入 `FurniturePerformanceNewController.Show`，没有“播放动画=1”字段。
  - 影片名 `GLN_GC_white` / `GLN_GC_rainbow` 写死在 `FurniturePerformanceNewController::Show`（`0x3126f18` / `0x3126f7c`），路径走 `CommonVideoPlayer::GetFilePathVideo` → 持久化热更目录。
  - `_lc_video.log:22074` 报 `热更资源不存在视频文件：GLN_GC_white`，随后 `FurniturePerformanceNewController.Show` NRE；`atlasclipsgashapon.ab` / `atlasclipsgashaponnew.ab` 是 Spine 图集，200 与影片无关。
- **改动**：无代码改动。`dorm_gasha_draw`（`handlers.py:1320`）现有的 `furniture[]` 行键集已满足 §1.1；不要新增伪造的动画/影片字段。
- **响应键**：`furniture / cosmetic / cosmetic_item / decompose / decompose_list / gift_id / num / exchange_tickets / purchase_coin`（`handlers.py:1400-1406`）。
- **默认开关**：无。
- **缺什么证据**：客户端热更目录 `.../files/Android/New/GLN_GC_white.usm` 与 `GLN_GC_rainbow.usm`。补这两个文件属于客户端资源变更，超出“只改 handlers.py”；服务端无法通过响应修复。
- **验收**：`python tools/verify_plan2.py --item 1` 断言 `dorm_gasha_draw` 响应仍含上述键、且代码中不存在 `movie/play_video/animation` 类伪键；报告记录 `.usm` 缺失结论。

### 2. 夜战视野规则 — owner: battle / status: cannot

- **证据**：`docs/re2/battle_research.md` §4.1–4.4（confirmed）。
  - `DeploymentSpotController::set_Show`（`0x285d7a4`）唯一调用者是 `DeploymentController::CheckSpotsShow`（`0x20dba70`）；
  - `CheckSpotsShow` 唯一调用者是 `DeploymentBackgroundController::RequestMissionCombinationHandle`（`0x2f8d8fc`）；
  - 视野半径由 `CurrentNightEffect`（`0x285e5f8`）= `max(队伍 nightView + BuffSpecialSpotAddViewEffect)` 决定；`SquadInfo::get_nightView` 读 `+0xb4`；
  - 命中 -90%、夜视装备、雷达 2 格、HG 1 格都在客户端编队/战斗数据里，不是服务端字段。
- **改动**：无。服务端能影响的只有 `night_spots / night_enemy / night_ally / spot_act_info` 的完整性，已归入第 8 项；不要试图在 `startMission/teamMove/fairySkillPerform` 里触发 Show 刷新。
- **响应键**：无新增；边界见第 8 项。
- **默认开关**：无。
- **缺什么证据**：客户端不存在部署后的重算入口（反汇编已确认）；若要在照明后立即刷新，只能改客户端或加 hook，超出本工作流。
- **验收**：`python tools/verify_plan2.py --item 2` 断言 handlers 中没有写 `show` / `cannotSee` / 视野半径的代码路径；报告写明“服务端不可影响”的边界。

### 3. 剧情显示 — owner: skillmap / status: cannot

- **证据**：`docs/re2/skillmap_research.md` §4.1–4.3（confirmed）。
  - 客户端文本表 `assettexttable.ab` 的 `mission` TextAsset 里，`mission-20000001=''`、`mission-20000117=''`、`mission-50000001=''`、`mission-50000117=''`；对 5016 的 3986 行统计：`mission_describe` 空 3948、`mission_tip` 空 3446、`guide_cdn` 空 3986、`mission_tip` 有 540 条真实文案。
  - 客户端写死读 `mission_describe` 的 key（`Data.GetLang(5016.mission_describe)`），不能通过服务端响应把 `story_util-*` 塞进去；改文本表属于客户端资源变更。
  - `Mission/drawEvent`（`handlers.py:9319`）返回 `[]` 是合法空数组；客户端 `RequestNormalEventDraw.SuccessJsonHandleData`（`0x2ea49f4`）逐项读 `draw_event_id / draw_num / draw_endtime`。5016 有 304 行 `draw_event_s_id`，但 L1 没有“用户抽数/结束时间”来源，`draw_num` 官方语义未定。
- **改动**：无。不要硬编码剧情文案，不要猜 `draw_num`。
- **响应键**：`Mission/drawEvent` 保持 `[]`；若将来实现，根必须是数组，元素键为 `draw_event_id / draw_num / draw_endtime`。
- **默认开关**：无。
- **缺什么证据**：客户端文本表里 `mission_describe/tip/guide_cdn` 的真实值（当前就是空串）；`draw_num` 的官方样本或 L1 来源。二者都不在 handlers.py 可补范围。
- **验收**：`python tools/verify_plan2.py --item 3` 断言 `mission_draw_event` 仍返回 `[]`，且 handlers 中没有硬编码剧情中文文本。

### 4. 友军按预设策略移动 — owner: skillmap / status: implement

- **证据**：`docs/re2/skillmap_research.md` §5.1–5.3（confirmed）。
  - 5061 `ai` 用 `;` 拆三段 = `friendAi / otherAi / enemyAi`；`AIBehavior` = `Await 0 / KillEnemy 1 / CaptureHQ 2 / Patrol 101 / Guard 102 / Expand 103 / Patrol1 201 / Guard1 202`。
  - 5061 第一段分布：`103:780, 0:604, 102:563, 101:321, 203:41, 104:9, 106:2, 1:1`；`104/106/203` 不在 AIBehavior，必须不动。
  - 规则：101 沿 5002 route 巡逻；102 仅在警戒范围（相邻）有敌时接敌；103 向最近非己方占领点；0 不动。路径需 BFS 沿 `route` 邻接，当前 `_ally_next_spot` 只是“排序后第一个非敌邻格”，不是正确路径。
- **改动**：
  - `_ally_ai_move_codes`（`handlers.py:14472`）：默认值从 `""` 改为 `"101,103"`；`GF_ALLY_MOVE_AI` 仍可覆盖；未知码一律不动。
  - `_ally_next_spot`（`handlers.py:14487`）：改成 BFS over `_map_spot_routes(mid)`；按 `friend_code` 选目标：101 沿 route 巡逻、103 最近非己方点、102 仅相邻有敌；返回路径上的下一跳；无路回 0。
  - `mission_ally_my_side_move`（`handlers.py:14531`）：把 `friend_code` 传给 `_ally_next_spot`；保持 `all_ally_team_moved=True` 与 `target_moved_step` 字符串口径。
- **响应键**：`ally_move[]` 行 `{ally_instance_id, from_spot_id, to_spot_id, hp_percent, hostage_id, hostage_hp}`；`all_ally_team_moved`；`type5_score`；`target_moved_step`（字符串）；`ally_instance_info`。
- **默认开关**：`GF_ALLY_MOVE_AI` 默认 `"101,103"`（默认启用；102 条件移动、1/2/201/202 不默认启用、104/106/203 永不移动）。这是“实现建议”而非官方下发配置，报告须标注 inferred。
- **证据缺什么**：102 的“警戒范围”/5002 巡逻路线绑定未逐字段反汇编；实现按“相邻有敌”保守处理，并保留开关。
- **验收**：
  ```bash
  cd /d/claude/gf/gfserver
  python -m py_compile server/handlers.py server/gfserver.py server/state.py
  python tools/verify_plan2.py --item 4
  ```
  校验器构造 3 跳 route：`ai=103` 返回朝目标的下一跳；`ai=0` 返回 0；`ai=104` 返回 0；`ai=102` 且无相邻敌返回 0。

### 5. 退出续战 — owner: skillmap / status: implement

- **证据**：`docs/re2/skillmap_research.md` §7.1–7.3。
  - `LoadMoveStepData`（`0x295ee70`）bool=1 分支：`target_moved_step` 必须是**装 JSON 的字符串**；外层键 = **spot_id**；每个 spot 的值 = `{type: {id: hasMoveStep}}`；type 2/3/4/5/6/9/302/304 保存，1/7/8 跳过；内层键是 `MoveStepData.id`，值 `get_Int` → `hasMoveStep`（confirmed 形状，内层 `id` 具体实体 inferred）。
  - 当前 `_persist_battle`（`handlers.py:12980-13010`）用 `{team_id: {move_type: {step: to_spot_id}}}`，三个维度全错。
  - 续战落位不可达：`OnApplicationQuit` 是唯一写 PlayerPrefs 的链，离开地图 `OnDestroy` 已销毁；续战进图 `LoadSpotaction/LoadAllAction/PlayMoveRecord/CreateTeam` 均不执行，建队闸门 `SpotInfo.allyTeamId(+0x18)` 无写入（M5.5 实机探针，本轮未复跑，标 inferred）。
- **改动**：
  - `_persist_battle` 中重建 `moves`：外层 `str(to_spot_id)`（目标点），第二层 `str(move_type)`（仅 2/3/4/5/6/9/302/304），第三层 `str(team_id)`（id 取 team_id，inferred）→ `1`（hasMoveStep）；其余 type 丢弃。
  - `target_moved_step` 仍是 `json.dumps(...)` 的字符串，不得给数组/对象。
  - `RESUME_ENABLED`（`handlers.py:12918`）保持 `GF_RESUME=0` 默认关闭；不默认打开（客户端落位闸门不可达）。
  - 保留 `ally1_add / team_instance_info` 原口径。
- **响应键**：L1 `mission_act_info.target_moved_step`（字符串）；`Mission/allyMySideMove` 的 `target_moved_step` 仍为 `"{}"`。
- **默认开关**：`GF_RESUME=0`（保持关闭；本项只修格式，不启用）。
- **证据缺什么**：内层 `id` 是 team_id 还是 gun/instance id 未逐字段证实；续战落位是否可达只有既往实机探针（本轮未复跑）。报告必须写“格式已修、默认未启用、落位仍不可达”。
- **验收**：
  ```bash
  cd /d/claude/gf/gfserver
  python -m py_compile server/handlers.py server/gfserver.py server/state.py
  python tools/verify_plan2.py --item 5
  ```
  校验器解析 `_persist_battle` 生成的 `target_moved_step`：顶层键全部是 5002 spot id；type 落在合法集合；最内层是 int；且 `GF_RESUME` 未设置时 `mission_act_info=None`。

### 6. 机场刷敌 — owner: battle / status: cannot

- **证据**：`docs/re2/battle_research.md` §5.1–5.3（confirmed）。
  - `5030` 第 6 列（0 基）= `grow_enemy_pool`；`5031` 第 33 列 = `spot_buff_config_id` → 5030.id；`spot_buff_config_id=1` 的 5031 行只有 `482101 / 800005 / 900001`。
  - `5002.special_eft` 只有 0/1，不是 5031 id；`5002.spot_effect` 只有 116/1279 个 token 命中 5031；唯一大量引用 5031 的列是 `forbid_specialspot`。
  - 没有任何任务“正向声明”出兵点；唯一显式引用是 mission 10508 的 `forbid_specialspot` 禁止 `900001`。放置数据不在 5016/5002/5031/5030，在地图 asset/运行时。
- **改动**：无；`GF_SUMMON_ENEMY=0`（`handlers.py:12754`）保持关闭。现有 `_grow_spots`（`handlers.py:12787`）的 `special_eft/spot_effect` 反查对任何关卡都不会命中正确出兵点，不得据此开启。
- **响应键**：`summon_enemy1` 不产生（默认关闭）。
- **默认开关**：`GF_SUMMON_ENEMY=0`。
- **缺什么证据**：地图资源（如 `Chapter10_Y`）里的特殊点位放置数据。拿到之前无法确定哪些关卡有出兵点，也无法默认启用任何关卡。
- **验收**：`python tools/verify_plan2.py --item 6` 断言 `_SUMMON_ENABLED` 默认 False、`_summon_enemy_rows()` 默认返回 `[]`；报告列出“无正向点位数据”。

### 7. MVP / 队长经验加成 — owner: battle / status: cannot

- **证据**：`docs/re2/battle_research.md` §6.1–6.2（confirmed）。
  - 客户端不计算整关经验；`AnalysisMissionResult` 只反序列化 `user_exp / free_exp / every_gun_addExp / after_duplicate1_gun_exp`。
  - `battleFinish` 请求体有 `mvp`（枪实例 id），服务端当前未读取；`SetLastBattleLeaderGun` 只记录队长，无经验乘法；`favorMulriple` 只用于 Kalina 好感升级，不是枪好感经验。
  - 好感度/队长没有 L1 字段可直接得到。
- **改动**：无；`_mission_exp`（`handlers.py:13471`）保持同一基数，不加任何猜测乘区。
- **响应键**：`user_exp`、`every_gun_addExp`、`after_duplicate1_gun_exp`、`free_exp`（见第 11、17 项）。
- **默认开关**：无（若将来加 `GF_MVP_EXP_RATIO` 等，默认必须 1.0）。
- **缺什么证据**：官方服务端样本或产品口径；客户端不存在该公式（本轮已确认），无法从 APK/PC 资源反推。
- **验收**：`python tools/verify_plan2.py --item 7` 断言没有默认 >1.0 的 MVP/队长/好感乘区，且 `_mission_exp` 对同一 mid 返回同一基数。

## 3. B 类：战斗（8–13）

### 8. 夜战有视野不显示敌人 — owner: battle / status: implement

- **证据**：`docs/re2/battle_research.md` §4.3–4.4（confirmed）。
  - `night_spots[]` 每条必须有 `spot_id / seed / belong`（belong 裸 int），且必须在**所有**点位存在，否则 `spot[0x118]` null → `RequestTeamMove..ctor` NRE。
  - `night_enemy` 每条读 `from_spot_id / to_spot_id / enemy_instance_id`；根上另有 `enemy_instance_info`（`ReadEnemyTeamData`）。
  - 若仍不显示，优先查 `night_enemy` 是否为空、`enemy_instance_info` 是否缺、`belong` 是否把敌方写成 1。
  - `spot_act_info` 最小字段含 `if_random`，当前 `_enemy_spot_rows / _spot_act_rows / _fill_missing_spot_rows` 都缺该键（`handlers.py:12413 / 12453 / 12556`）。
- **改动**：
  - `_enemy_spot_rows`（`handlers.py:12413`）、`_spot_act_rows`（`:12453`）、`_fill_missing_spot_rows`（`:12556`）的每一行补 `"if_random": 0`。
  - `_night_spots`（`:12840`）保持全图每点一行（已有）；`_night_enemy_rows`（`:12582`）保持每敌队一行。
  - `_enemy_instance_rows`（`:12621`）确保每个 `night_enemy.from_spot_id` 都有对应 `enemy_instance_info` 行（缺则补）。
  - 不在 `startMission/teamMove/fairySkillPerform` 里伪造 Show 刷新。
- **响应键**：`night_spots[]`、`night_enemy[]`、`enemy_instance_info[]`、`spot_act_info[]`（含 `if_random`）。
- **默认开关**：无（始终启用）。
- **证据缺什么**：`enemy_instance_info` 的逐字段 schema 未完全解出（`ReadEnemyTeamData` 用字符串 Split），当前多给别名键无害。
- **验收**：`python tools/verify_plan2.py --item 8`：取 5016 `special_type==1` 的夜战图，断言 `len(night_spots)==len(5002 点位)`、每个 `night_enemy.from_spot_id` 有 enemy_instance_info、每行 `if_random==0`。

### 9. 胜利判负 / 结果投递 — owner: battle / status: implement

- **证据**：`docs/re2/battle_research.md` §1.1–1.4（confirmed）。
  - `RequestBattleFinishHandle`（`0x2168070`）不调用 `AnalysisMissionResult`，只读 `seed / notice_relogin{content,type,notice_id}`；battleFinish 里的 `mission_win_result/mission_lose_result` 客户端不读。
  - 实机唯一结算路由是 `abortMission`（`requests.log`：battleFinish 18、abortMission 39、accountMission 0）；`RequestAbortMissionHandle`（`0x2096874`）先 `AnalysisMissionResult(json,0)` 再试 win。
  - 当前 `mission_abort`（`handlers.py:14599`）无条件回 `mission_lose_result`，这就是“胜利判负”。
- **改动**：
  - `mission_abort`（`handlers.py:14599`）：先 `res = _mission_result(mid)`；`res[0]=="win"` → `_settle_mission_win`，响应 `{"mission_win_result": payload, "guns_in_coinMission": []}`；否则走现有 lose 分支。
  - `mission_battle_finish`（`:14341`）保留结果块（无害），但不再当唯一投递点。
  - `_attach_mission_result`（`:13744`）保留在 startTurn/startEnemyTurn/endEnemyTurn/teamMove。
  - `mission_account`（`:14646`）保留兼容，不作为主路径。
- **响应键**：`mission_win_result` / `mission_lose_result` 对象；`guns_in_coinMission` 数组；结果对象 24 键见 battle §1.2（`rank/medal4/user_exp/free_exp/type5_score/every_gun_addExp/after_duplicate1_gun_exp/...`）。
- **默认开关**：无（始终启用）。
- **证据缺什么**：结果子容器（`mission_type5_drop/prize/item/mission_drop/prize_id/team_id`）的内部类型未完全追踪；当前给合法空壳，不宣称已验证。
- **验收**：`python tools/verify_plan2.py --item 9`：monkeypatch 两个 settle 为桩，构造“已占 win_spot”的 `_BATTLE`，调用 `mission_abort`，断言响应含 `mission_win_result` 且不含 `mission_lose_result`；构造无胜利条件时断言 lose。

### 10. 每关胜利条件 — owner: battle / status: implement

- **证据**：`docs/re2/battle_research.md` §2.1–2.4（confirmed）。
  - 5073 列：`id:int, type:int, arguments:string, extra_language:string, is_hidden:int, is_show_count:string`；5016 `win_type/lose_type/medal_type_silver` 是 5073 行 id 列表，`|`=OR、`,`=AND。
  - `CheckTypeComplete(0x22bfab8)` 的 4 个跳转表覆盖 1101–1106、1201–1209、1301–1310、1401–1410；显式比较 2104/2105/2202/2204/2302/2308/2403/2406；default 返回 false。
  - 5016 引用统计：1101=104、1102=100、1103=6、1106=3、1205=4、1206=1、1207=15、1208=1、1209=3、1301=55、1303=150、1305=374、1306=22、1309=23、1310=1、1401=10、1402=113、1404=48、1405=21、1406=33、1407=148、2302=5、2403=1。
- **改动**：
  - 新增 `_win_type_eval(expr, direction="win")`（放在 `handlers.py:13243` 之前）：按 `|` OR、`,` AND 解析；每个 token → `_win_type_row(cid)` → `type` 分派。
  - 服务端可判定类型：1101（args 全是 5002 点位 id，检查 `_battle_belong()==1`）、1102（该 spot type 全部 friendly）、1103（`spotType:num`）、1106（friendly 点位数 ≥ N）、1301（`_battle_enemy_kills()>=N`）、1303（`_mission_capture_ok`）、1305（所有带 enemy_team_id 的点位已清空）、1306（同 1303）、1401（turn ≤ N）、1402（turn ≥ N）、1404（`_battle_hostages()` 数量 ≥ N）、1405（补给线回合，当前无数据 → False）、1409（指定 personType 剩余队 ≤ N，当前无类型映射 → False）、1406/1407（5031 特殊点位实例数，无 SpecialSpotAction 数据 → False）、2204/2302/2403/2406 按已知语义只做保守判断，无数据一律 False。
  - 未知 type 返回 False（与客户端 default 一致），不得误判胜利。
  - `_mission_win_check`（`:13243`）改为调用 `_win_type_eval(win_type,"win")`，保留 `win_spot_id` 与无 win_type 时的 turn_limit/enemy_die 兜底。
  - `_mission_lose_check`（`:13306`）改为 `_win_type_eval(lose_type,"lose")`；保留 HQ / no_team / turn_limit 兜底。
- **响应键**：结果对象 `rank / win_type_ids / type5_score`；无新增键。
- **默认开关**：`GF_MISSION_WIN_TYPE=1`（默认启用；设 0 回退旧硬编码分支，仅用于对照）。
- **证据缺什么**：1303 vs 1306 的 flags 差异、1406/1407 的业务方向、1409 的 personType 映射未运行时验证；这些类型无数据时一律 False。
- **验收**：`python tools/verify_plan2.py --item 10`：对 5073 每个 type 构造合成状态，known 类型按规则出 true/false，unknown 一律 false；重点覆盖 mission 1（win_spot 7）、117（1404 arg 2）、151（1402 arg 2）、131（1404 arg 1）。

### 11. 卓越评级 — owner: battle / status: implement

- **证据**：`docs/re2/battle_research.md` §3.1–3.4（confirmed）。
  - 5158 是 `StcFight_success_condition`，`score_coef` 全 100，`condition_coef` 是条件参数，不是 S/A/B 阈值；除 XLua getter 外无 native 消费者，不能用于 rank。
  - `rank`/`medal4` 由服务端下发；`medal4` 与 rank 独立（官方 L1：rank=5 & medal4=1 167、rank=5 & medal4=0 700、rank=4 & medal4=1 14、rank=3 & medal4=1 8）。
  - `medal2` 官方 2425 行全 0；`medal1 = rank>=3` 与官方 1117 行一致。
  - 当前 `_mission_payload` 的 `medal4 = rank>=5`（`handlers.py:13572`）、`_settle_mission_win` 的 `medal4`/`medal2` 写入（`:13713-13715`）错误。
- **改动**：
  - `_mission_silver_ok`（`:13489`）：改为对完整 `medal_type_silver` 列表做 `_win_type_eval(..., "medal")`；空串返回 False（不是 True）。
  - `_mission_payload`（`:13540`）：`medal4 = bool(_mission_silver_ok(mid, ctx))`，不再用 rank。
  - `_settle_mission_win`（`:13665`）：`medal1 = rank>=3` 保留；`medal2` 不再写（保持 0）；`medal4 = silver`。
  - `_mission_rank`（`:13509`）保留启发式，`GF_RANK_RULE` 默认 `"heuristic"`；不接 5158。
- **响应键**：`rank`（string）、`medal4`（bool）、`medal1/medal2/bestrank`（L1 行）。
- **默认开关**：`GF_RANK_RULE=heuristic`（默认启用）；`medal4` 始终按银牌条件。
- **证据缺什么**：官方 rank（S/A/B/C）公式不在客户端；保持启发式，报告标“未定案”。
- **验收**：`python tools/verify_plan2.py --item 11`：mission 115/116/129/130/10649 的复合 AND 银牌条件解析正确；空 `medal_type_silver` → `medal4=False`；rank=4 + 银牌 → `medal4=True`；`medal2` 不被写成 1。

### 12. 失败条件 — owner: battle / status: implement

- **证据**：`docs/re2/battle_research.md` §7.1–7.2（confirmed）。
  - `lose_type` 只用到 5 种：1409（406 次，默认 `500000=1,2,3,301,302,303,304,305,7,8,10:0`、`500001=301:0`）、1407（91）、1406（7）、1402（4）、1306（1，mission 10830 `6485306:1`）。
  - 2302 不在任何 lose_type 中，只是 `medal_type_silver` 条件；当前 `_mission_lose_check` 的 2302 分支是死代码。
  - 当前 1407 把参数当 5002 点位 id 查归属是误判；1407 参数是 5031 `StcSpecial_spot_config.id`。
  - 特殊关卡：1-1 mission 1 `win_spot_id=7, win_type=''`；12-3 mission 117 `9120300=1404 arg 2`；14-1 mission 151/156 `13501=1402 arg 2`、`turn_limit=99`；13-7 mission 131 `9130700=1404 arg 1`、medal `9130710=2302 arg 0`。
- **改动**：
  - 在 `_win_type_eval` 的 `direction="lose"` 分支支持 1409 / 1402 / 1406 / 1407 / 1306；1406/1407 在无 SpecialSpotAction 数据时返回 False 并 `print` 一次边界日志。
  - `_mission_lose_check` 删除 1407 的 5002 点位查归属、删除 2302 分支；保留 HQ 被占、无我方梯队、turn_limit。
  - `_battle_hostages`（`:13206`）当前无真实来源：1404 仅按 `_BATTLE["hostages"]` 计数，空则 False，日志标注“交给客户端”。
- **响应键**：`mission_lose_result`（对象）。
- **默认开关**：`GF_MISSION_WIN_TYPE=1`（同第 10 项）。
- **证据缺什么**：1406/1407 的 5031 放置数据、1409 的 personType→队伍类型映射、1404 的人质数据源。缺数据时不得判负/判胜。
- **验收**：`python tools/verify_plan2.py --item 12`：mission 10830 的 lose `6485306:1` 解析为 1306；`500000:...` 解析为 1409；2302 出现在 lose_type 时被忽略；无数据时 1406/1407 返回 False。

### 13. 1-1 / 12-3 选队卡死 — owner: battle / status: verify-only

- **证据**：`docs/re2/skillmap_research.md` §6.1–6.3（confirmed）。
  - `RequestTeamMove..ctor` 两个 NRE 点：`DeploymentSpotController+0x118 (spotAction)==null`，`SpotAction+0x10 (spotInfo)==null`。
  - 1-1/12-3 的主因是旧实现只发“我方 + 敌队”少量行；现 `_spot_act_rows`（`handlers.py:12453`）对白天图**全图每个点位发一行**，`Mission/startMission` 在 `special_type==0` 时调用（`handlers.py:14153-14157`），`spotAction null` 条件已消除。
  - `spotInfo null` 只会在行内 `spot_id` 不在客户端 5002 表时出现；行的 id 来自同一份 5002 导出，正常不会发生。
- **改动**：无（现有实现已覆盖）；第 8 项的 `if_random` 是补充，不改变本项结论。
- **响应键**：`spot_act_info[]` 全点位行。
- **默认开关**：无。
- **证据缺什么**：`DeploymentPlanModeController.OnClickSpotFast` 的确切 null 字段未证实；本轮未实机点白格。
- **验收**：`python tools/verify_plan2.py --item 13`：mission 1 与 117 的 `set(_spot_act_rows(mid) 的 spot_id) == set(_map_spots(mid) 的 spot_id)`，且每个 `spot_id` 为正整数、无重复 only-cover；`py_compile` 退出码 0。

## 4. B 类：技能 / 地图（14–18）

### 14. 空降妖精释放 — owner: skillmap / status: implement

- **证据**：`docs/re2/skillmap_research.md` §8.1–8.4。
  - 请求固定四键：`fairy_team_id / mission_skill_config_id / fairy_spot / spot_id[]`（实抓 `mission_bodies.log:15638`）。
  - 5046 `airborne` 行 901–910：`spot_type_condition=0`、`spot_belong_condition=3,-3,7,-7`、`spot_teams_condition=0,1,2,3`、`spot_build_condition=0`、`item_cose=0/1/2/3`、`start_range=0/200/400/600/...`。
  - 客户端 `cantransfer`：`isRandom` 拒绝、`CanNotEnter` 拒绝、`is_airborne==2` 时 `listSpecialAction` 里有 `noairborne` 拒绝。
  - 最小合法响应 = `{"ap": <当前 AP>}`；`RequestFairySkillStart::SuccessJsonHandleData`（`0x2b1be08`）只直接 Contains `ap` / `building_info`。
  - 当前 `_fairy_airborne`（`handlers.py:14960`）只搬 `team_id` 行，未校验妖精队伍、未搬 sangvis/vehicle/ally/squad。
- **改动**：
  - `_fairy_airborne(fairy_spot, target_spots)` → 增加 `ftid` 参数；用 `_fairy_for_team(ftid)`（`:14925`）校验 `team_id == fairy_spot`。
  - 目标点必须在本图 5002 点位且与 `fairy_spot` 在 `_map_spot_routes` 邻接/可达（BFS）；不满足则只日志、不搬队。
  - 搬所有 person 类型行：`team_id`、`sangvis_team_id`、`vehicle_with_user_id`，以及点位的 `ally_instance_ids` / `squad_instance_ids`；同步 `_BATTLE["team_spots"]`、`_BATTLE["spot_id"]`、`_battle_capture(target)`。
  - `mission_fairy_skill_perform`（`:15040`）传入 `ftid`；`spot_belong_condition` 位语义未解码，不据此硬拒。
- **响应键**：`ap`、可选 `fairy_skill_perform[]`（`mission_skill_config_id/source_type/source_value/next_skill_cd_turn`）、`spot_act_info`；删除顶层 `airborne_2`（见第 16 项）。
- **默认开关**：无（按客户端请求执行）。
- **证据缺什么**：`spot_belong_condition` 位语义、`start_range` 的距离度量（格/路径）未定；实现只做“可达 + 不随机/可进入”的保守校验。
- **验收**：`python tools/verify_plan2.py --item 14`：构造 fairy row（team_id=fairy_spot）与 2 跳 route，断言目标点搬队成功、`_BATTLE["team_spots"]` 更新；fairy_spot 不匹配 → 不搬；响应 `ap` 为 int。

### 15. 计划模式白色地格 — owner: skillmap / status: implement

- **证据**：`docs/re2/skillmap_research.md` §9.1–9.3（confirmed）。
  - `SpotAction.get_CanNotEnter` 读 `+0x100` 列表；`get_CannotSee` = `BelongHide || BelongIgnore`。
  - `DeploymentSpotController::UpdateColor`（`0x2861524`）按 `belong` 跳表：`belong<=3` 走表，`>3` 只在 0x63/0x64 有分支，其余/0 → `Color.white`。
  - `planStepLimit` 是客户端 `game_config_info.plan_mode_limit`，不是服务端字段；`CanClickSpotOrEnemy` 只按 status 2/3/5 判定。
  - `spot_act_info` 完整键集含 `if_random`；当前 `_spot_act_rows` / `_fill_missing_spot_rows` 缺该键。
- **改动**：
  - `_spot_act_rows`（`:12453`）与 `_fill_missing_spot_rows`（`:12556`）所有行补 `"if_random": 0`；确保 `belong ∈ {1,2,3}`（当前已是）。
  - `_attach_ally_spot_rows`（`:12713`）补 `if_random`，并保留 `ally_instance_ids`。
  - 不试图改 `SpotInfo`/地形/随机；这些由客户端 5002 决定。
- **响应键**：`spot_act_info[]` 含 `spot_id / if_random / belong / ally_instance_ids / squad_instance_ids / ...`；`night_spots[]`。
- **默认开关**：无（始终启用）。
- **证据缺什么**：白格的确切 null 字段（`DeploymentPlanModeController.OnClickSpotFast`）未证实；服务端只能保证 `spotAction != null`、`spotInfo != null`、`belong` 合法。
- **验收**：`python tools/verify_plan2.py --item 15`：全量扫描 `_spot_act_rows` 行，断言每行有 `if_random` 且 `belong in {1,2,3}`，`spot_id` 在 5002 表中。

### 16. 所有妖精技能 / 技能等级 — owner: skillmap / status: implement

- **证据**：`docs/re2/skillmap_research.md` §10.1–10.3（confirmed）。
  - 5046 对 `group_id<100` 的 240 行全部满足 `id = group_id*100 + level`。
  - 5115 `skill_id` 两种形态：`*N`（N=主技能 group，配 L1 `skill_lv` → `N*100+lv`）；固定数字（如 `900110`）不在 5046，不是地图技能路径。
  - `MissionAction::LoadSkillData`（`0x296d94c`）Contains 的键：`fairy_skill_return / fairy_skill_perform / fairy_skill_on_spot / on_team / on_enemy / on_squad / on_ally / on_sangvis / on_friend_team / on_friend_sangvis`，另有 `fairy_skill_on_vehicle`；空数组安全。
  - `fairy_skill_perform` 条目键：`mission_skill_config_id / source_type / source_value / next_skill_cd_turn`（字段顺序 inferred）。
  - `air_attack / bombard / trap` 没有 5046 行，当前分支是死代码；`heal/fighting/crit/armor/shield/defense/target/command/rescue/combo` 由客户端本地结算。
- **改动**：
  - `_mission_skill_row`（`:14901`）：优先信任请求的 `mission_skill_config_id`；为 0 时按 `5115.skill_id` 的 `*N` + L1 `skill_lv` 反算 `N*100+lv`，clamp 1..10。
  - `_fairy_skill_response`（`:14936`）：保留 `ap`、`spot_act_info`、10 个 `fairy_skill_on_*` 空数组、`fairy_skill_perform` 数组、按需 `fairy_skill_return`；删除顶层 `airborne_2` 与顶层 `next_skill_cd_turn`（前者臆造，后者应放进 `fairy_skill_perform` 条目）。
  - 分支映射：保留 `illumine / airborne / reinforce / Landmines / position`；`air_attack/bombard/trap` 删除或改为边界日志；`heal` 等本地技能保持空效果。
  - `reinforce` 仅在 5016 `reinforce_ally_team/reinforce_ally_spot` 非空时补友军（现有 `_fairy_reinforce`）。
- **响应键**：见上；`fairy_skill_perform[]` 条目 4 键。
- **默认开关**：无（按 5046 行执行）。
- **证据缺什么**：`fairy_skill_perform` 条目字段顺序/类型是 inferred；未抓到官方响应样本，当前给空数组，不伪造条目。
- **验收**：`python tools/verify_plan2.py --item 16`：5046 全部 240 行满足 id=group*100+level；`_fairy_skill_response()` 不含 `airborne_2` 与顶层 `next_skill_cd_turn`；10 个 `fairy_skill_on_*` 都是 list；`air_attack/bombard/trap` 不再命中任何 5046 行。

### 17. 全局经验三建筑 — owner: battle / status: implement

- **证据**：`docs/re2/battle_research.md` §6.5（confirmed，推翻 WORKFLOW_REMAINING_2 的 §A.17 前提）。
  - `Data::GetMaxGlobalExp(0x21a5ebc)`：`mov w0,#0xcc`（204）→ `Data::GetEstablishWithType` → 当前等级行 `parameter_1`，直接 `Convert::ToInt32`，**无 ×10000**。
  - 设施 204（资料桌）`parameter_1`：lv0 360000、lv1 480000、…、lv5 1020000、lv10 1920000。
  - 304（双月天气系统）参数 5→20，没有被 `GetMaxGlobalExp` 引用；202/203 也不是该上限。
  - 当前 `_free_exp_cap`（`handlers.py:13433`）用 `(202 + 203) × 10000`，lv10 = 1,200,000，与客户端不符。
- **改动**：`_free_exp_cap(d)` 改为 `_establish_param(d, 204, 1) or 0`；删除 202+203×10000；不要加 30410。更新 docstring 引用 `0x21a5ebc`。
- **响应键**：`free_exp`（结果对象）。
- **默认开关**：无（始终启用）。
- **证据缺什么**：204 之外的设施用途未定位；不影响本上限。
- **验收**：`python tools/verify_plan2.py --item 17`：L1 204 lv10 → cap=1920000；lv0 → 360000；`_free_exp_cap` 不再读 202/203/304。

### 18. 低级建筑名称/模型/升级/效果 — owner: factory / status: cannot

- **证据**：本轮的 3 份 re2 研究**没有覆盖** 371 行 `upgrade_condition` 的列语义，也没有反汇编 `RequestEstablishUpgrade` 的响应。`docs/re2/factory_research.md` 开头明确写“范围：L1 低级建筑之外的本轮 7 个问题”。当前 `establish_upgrade`（`handlers.py:9137`）只按 371 行 `upgrade_condition` 做了前置校验（30110 需 30209/30309/30409；30410 需 30110），是推断值。
- **改动**：无。低级建筑的名称/模型由客户端表决定，服务端不要臆造。
- **响应键**：`Outhouse/establish_upgrade` 当前未定案。
- **默认开关**：无。
- **缺什么证据**：① 371 `upgrade_condition` 的列名/分隔语义（客户端 `Cmd.StcEstablish` 字段序或反汇编）；② `RequestEstablishUpgrade::SuccessJsonHandleData` 的响应键集；③ 低级建筑名称/模型所在客户端表。三者在 3 份 re2 文档中均无证据，本轮不猜。
- **验收**：`python tools/verify_plan2.py --item 18` 只断言 `establish_upgrade` 未被本项改动、且报告列出上述三个缺口；不通过猜测值验收。

## 5. B 类：工厂 / 收归 / 模拟（19–27）

### 19. 捕获概率 — owner: factory / status: implement

- **证据**：`docs/re2/factory_research.md` §1.1–1.2（confirmed）。
  - 5097 三行：id1 BOSS `daily_successr=2500 / author=10000`、id2 精英 `5000/10000`、id3 普通 `10000/10000`；1★=reward_type 5→5097 id3、2★=3→id2、3★=1/2→id1。
  - `draw_type`：0 = 免费/试用（客户端不扣 604/605）；1 = 普通（`if_event=0` 扣 604，`if_event=1` 用事件券）；2 = 火神/VIP（扣 605，`draw_param=10` 硬编码）。
  - 当前 `_sangvis_success_rate`（`handlers.py:5105`）把 1/2 都当 author；`sangvis_gasha_draw` 的 `col`（`:5385`）把 draw_type 1 当 author_price，都是错的。
- **改动**：
  - `_sangvis_success_rate(reward_type, draw_type)`：`col = 15 if draw_type == 2 else 14`。
  - `sangvis_gasha_draw`（`:5338`）：`col = "author_price" if draw_type == 2 else "daily_price"`。
  - draw_type=0：不再扣 604/605（免费/试用），只记 `draw_type_count[0]`；`GF_SANGVIS_FREE_MAX` 默认 `0`（0=不额外限制，仅日志）。
  - draw_type=1 且 `if_event=1`：不扣 604/605（事件券不在 604/605），`GF_SANGVIS_EVENT_TICKET=0` 默认只日志、不落账；事件券 id 未定位，不猜。
- **响应键**：`gasha_id / prize_info / real_prize_info / sangvisPrize / sangvis_info / sangvis_gasha_info`（不变）。
- **默认开关**：新语义默认启用；`GF_SANGVIS_FREE_MAX=0`、`GF_SANGVIS_EVENT_TICKET=0` 为边界开关。
- **证据缺什么**：draw_type=0 的免费次数上限、事件券 item id 未定位；报告标“未定案”。
- **验收**：`python tools/verify_plan2.py --item 19`：`rate(reward_type=5,draw_type=1)==10000`、`(3,1)==5000`、`(1,1)==2500`、`(1,2)==10000`；cost 列选择 type 0/1/2 正确；type 0 不扣 604。

### 20. 捕获失败补偿 — owner: factory / status: implement

- **证据**：`docs/re2/factory_research.md` §1.3（confirmed 负面结论）。
  - `game_config.sangvis_cost_res="10,10,1,1"` 的客户端消费点是 `SangvisTeam::get_CostRes`（`0x28a428c`），用于铁血梯队出击消耗，不是捕获失败补偿；`SANGVIS_FAIL_RES_DEFAULT`（`handlers.py:4965`）是纯推断。
  - `5097.trans_num`：BOSS `-1,-1`、精英/普通 `606:50,606:50`；`606 = sangvis_exchange_item`。重复条目是 50 还是 100 未证实。
  - 当前 `_gasha_compensation`（`:5134`）用 `max()` 每次失败给 50，并加四资源。
- **改动**：
  - `_gasha_compensation`（`:5134`）删除四资源块（`sangvis_cost_res` 及 `mp/ammo/mre/part`），只保留 `trans_num` 的 `item_ids` 包。
  - 重复条目口径做成开关 `GF_GASHA_TRANS_DUP`：默认 `50`（`max`），设 `100` 时按两条都发。
  - 更新常量注释（`handlers.py:4962-4966`），明确四资源“无客户端来源、已移除”。
- **响应键**：`prize_info[]` 元素 `{"real_prize_info": pkg}`，`pkg["item_ids"] = "606-50"`。
- **默认开关**：`GF_GASHA_TRANS_DUP=50`（默认）。
- **证据缺什么**：四资源的真实补偿数值在客户端/数据里没有来源；重复条目 50 vs 100 未定。
- **验收**：`python tools/verify_plan2.py --item 20`：一次精英失败 → `item_ids` 含 `606-50` 且不含 `mp/ammo/mre/part`；`GF_GASHA_TRANS_DUP=100` → `606-100`。

### 21. 火神随机池 — owner: factory / status: implement

- **证据**：`docs/re2/factory_research.md` §2.1–2.2。
  - 普通捕获 `draw_type=1`、`draw_param` = 调用参数、`if_event` 0/1；火神 `draw_type=2`、`draw_param=10` 硬编码、`if_event=1`。
  - `gasha_area` 是 3 个 5100 条目 id；官方样本三区域从未出现 BOSS；`gasha_reward = gasha_area ∪ 已抽过条目`；`SanvisCaptureNormal` 的目标必须在 `gasha_reward` 字典里。
  - 当前 `handlers.py:5406-5414` 对所有 draw_type 都从 `rec["content"]` 全池抽，普通捕获会抽出 BOSS/区域外条目。
- **改动**：`sangvis_gasha_draw` 的候选池（`:5423` 附近）改为：
  ```python
  cand = [i for i, n in rec["content"].items()
          if int(n) > 0 and (draw_type == 2 or i in set(rec["area"]))]
  ```
  `draw_type=2` 保持全 `content`；`draw_param` 按请求使用，不强制改成 10（滑条数量关系未定案）。
- **响应键**：不变。
- **默认开关**：无（始终启用）。
- **证据缺什么**：火神是否包含全部 BOSS、是否排除未选中 BOSS；`CaptureSangvisVip` 滑条数量与硬编码 `draw_param=10` 的关系。报告标“未定案”。
- **验收**：`python tools/verify_plan2.py --item 21`：合成 `area={1,2,3}`、`content={1..5}`，type 1 抽 100 次从不出现 4/5；type 2 可出现全部。

### 22. 内核商店 5104 meta — owner: factory / status: implement

- **证据**：`docs/re2/factory_research.md` §3.1–3.4（confirmed）。
  - 5104 列序：`id, cost_item, cost_num, prize_id, quota, start_time, end_time`，类型 `iiiiiss`；`start_time/end_time` 是字符串。
  - `Sangvis/getMallList` 客户端 `RequestExchangeMallList::SuccessJsonHandleData`（`0x2b156f4`）要求根是**数组**，逐元素读 `id` 和 `num`；`num` = 已兑换次数（`quota - num` = 剩余）。非数组直接 `ret`，商店列表为空。
  - `Sangvis/exchangeMall` 响应：`status` 必须 ==1（否则弹 MessageBox）；`prize` 可选（Package）；`sangvis_info` 可选。
  - 当前 `_sangvis_mall_payload`（`handlers.py:5958`）返回对象 `{coreAMallList,coreBMallList,mallData,...}`，客户端 `IsArray()` 为 false。
- **改动**：
  - `_sangvis_mall_payload`（`:5958`）改名为/新增 `_sangvis_mall_list_payload(d)`，返回 `[{"id": int(r["id"]), "num": bought}, ...]`；只保留 `_sangvis_mall_rows` 的有效期筛选。
  - `sangvis_get_mall_list`（`:5986`）直接返回该数组。
  - `sangvis_exchange_mall`（`:6003`）成功返回 `{"status": 1, "prize": <Package>}`（sangvis 奖补 `sangvis_list`），失败返回 `{"status": 0}`；不再返回对象别名列表。
  - 复用 `_empty_package()`（`:5325`）、`_prize_package` / `_grant_sangvis_mall_prize`（`:5873`）。
- **响应键**：getMallList 数组元素 `{id,num}`；exchangeMall `{status, prize?, sangvis_info?}`。
- **默认开关**：无（始终启用）。
- **证据缺什么**：`prize` 内部 8 键的具体组合未全部实抓；用合法 Package 包，不伪造额外键。
- **验收**：`python tools/verify_plan2.py --item 22`：`isinstance(sangvis_get_mall_list(...), list)`，每元素有 `id/num`；exchangeMall 成功 `status==1` 且 `prize` 是 dict。

### 23. 模拟作战响应 — owner: factory / status: implement

- **证据**：`docs/re2/factory_research.md` §4.1–4.3（confirmed）。
  - 请求 `{m_type, m_id, count}`。
  - `RequsetSimulationRaid::SuccessJsonHandleData`（`0x2383c08`）逐个 Contains：`mp / ammo / mre / part / user_exp / coin1 / coin2 / coin3 / item / gift_item`；全部是**增量**；`item`/`gift_item` 是 `{"<id>": count}` 对象。
  - 空对象 `{}` 不崩但不显示/不刷新奖励；当前 `mission_simulation`（`handlers.py:13941`）恒回 `{}`。
- **改动**：`mission_simulation` 成功路径把 `_simulation_grant` 返回的 `pkg`（`_package()` 形状，`handlers.py:3366`）转成：
  ```python
  resp = {"mp": int(pkg.get("mp") or 0), "ammo": ..., "mre": ..., "part": ...,
          "user_exp": int(pkg.get("user_exp") or 0),
          "item": {str(i): n for i, n in _item_chunks(pkg.get("item_ids"))}}
  ```
  `gift_item` 由 `pkg["gift"]` 转；`coin1/2/3` 由 `pkg["coins"]` 的 1/2/3 拆分（`_grant_package` 同口径），没有则不出现。
- **响应键**：`mp / ammo / mre / part / user_exp / item / gift_item / coin1 / coin2 / coin3`。
- **默认开关**：无（始终启用）。
- **证据缺什么**：`coin1/2/3` 与 Package `coins` 的映射已由 `_grant_package` 口径支持，但官方样本未抓；没有对应数据时不下发该键。
- **验收**：`python tools/verify_plan2.py --item 23`：mid=1103、count=1 的成功路径返回非空 dict，`mp/ammo/mre/part` 为 int，`item` 为 dict，且与 `_simulation_grant` 的 pkg 一致。

### 24. 装备强化进度 — owner: factory / status: implement

- **证据**：`docs/re2/factory_research.md` §5.1–5.5（confirmed 客户端公式）。
  - 食物经验：`basic_equip_exp[food.rank]`；同 `equip_id` 时 × `same_equip_exp_rate=3`；若 `food.equip_exp>=1` 再加 `ceil(equipment_strengthen_ratio=0.8 × food.equip_exp)`；最后 `floor(total × (100 + reduction)/100)`。
  - 胶囊：`floor(100 × count × (100+reduction)/100)`，与食物经验分开算。
  - 资源成本：`base = max(0, min(total_add, ceil(GetEquipLevelUpRate(target.rank) × K × EquipInfo[+0x118] - EquipInfo[+0x8c])))`；`cost = ceil(powerup_rate × base)`；`K`/`EquipInfo[+0x118/+0x8c]` 字段名未定位（inferred）。
  - 当前 `_equip_strengthen_exp`（`:16581`）多乘了 `equip_exp_rate`、缺 `0.8×food.equip_exp`、缺 reduction；`_equip_powerup_cost`（`:16556`）每件用固定 100 累加。
- **改动**：
  - `_equip_strengthen_exp`（`:16581`）：按 §5.1 重写；`reduction` 取 `GF_EQUIP_EXP_REDUCTION` 默认 0（L1 没有 function_skill 行，见 battle §6.3）；`foods` 行读 `equip_exp`；胶囊单独 floor 后相加。
  - `_equip_powerup_cost(target, foods, total_add)`：按 §5.3 的 `base` 结构重写，`GetEquipLevelUpRate` 用 `EQUIP_LEVELUP_RATE={2:0.8,3:1,4:2,5:4}`；`K` 用 `GF_EQUIP_COST_K` 默认 100（inferred），`EquipInfo[+0x118]` 暂用 `equip_lv_limit`（=10）并在注释标“字段名未定”。
  - `equip_eat_equip`（`:16611`）调用点改传 `target` 与 `total_add`。
- **响应键**：`equip_add_exp`（int）、`cost_item50_num`（int），不变。
- **默认开关**：`GF_EQUIP_EXP_REDUCTION=0`、`GF_EQUIP_COST_K=100`（数值未定案，集中常量）。
- **证据缺什么**：`K` 与 `EquipInfo+0x118/+0x8c` 的字段名；reduction 的家具 function skill 数据源（L1 无）。报告标“经验公式 confirmed、资源成本 inferred”。
- **验收**：`python tools/verify_plan2.py --item 24`：food rank2 exp100、非同 id → `50 + 80 = 130`；胶囊 1 → +100；reduction=0；`cost_item50_num` 与实扣一致。

### 25. 快速制造妖精 — owner: factory / status: verify-only

- **证据**：`docs/re2/factory_research.md` §6.1–6.3（confirmed）。
  - `metadata.memfix.dat` 的 `Fairy/` 字面量只有 `teamFairy / develop / finishDevelop / finishAllDevelop / adjust / adjustConfirm / changeLock / quickUpgrade / retireFairy / finishUpgrade / skillUpgrade / changeSkin / eatFairy / modExpUpdate / modUpdate / setCollect`；**没有 `Fairy/quickDevelop`**。不需要注册。
  - `RequestStartFairyDevelop::Request` 写 `build_quick`；`RequestFairyDevelopFinish::Request` 写 `{build_slot, if_quick}`；`RequestGetAllDevelopFairy::Request` 写 `{if_quick}`。
  - 现有 `fairy_develop`（`handlers.py:10204`）处理 `build_quick`，`fairy_finish_develop`（`:10306`）与 `fairy_finish_all_develop`（`:10335`）处理 `if_quick`，响应键已匹配。
- **改动**：无；不新增路由。
- **响应键**：`Fairy/develop` 数组元素 `{info, fairy_with_user, special_fairy_quickinput}`；`finishDevelop` `{fairy_with_user, special_fairy_quickinput}`；`finishAllDevelop` `{fairy_with_user_add_list, cost_item3_num}`。
- **默认开关**：无。
- **证据缺什么**：无；同会话立即到账未实机验证（inferred）。
- **验收**：`python tools/verify_plan2.py --item 25`：AST 中不存在 `@handler("Fairy/quickDevelop")`；`fairy_develop(build_quick=1)` 在有产物时扣一次 item3；`finishDevelop(if_quick=1)` 扣一次 item3。

### 26. 不同公式不同池 — owner: factory / status: implement

- **证据**：`docs/re2/factory_research.md` §7.1–7.5（confirmed 数据）。
  - `obtain_ids` 是“获取途径 id 列表”，不是池标记：5005 的 1/2/3 是建造来源近似（1/2 跳工厂页 25，3 是 `if_input=1`）；5038 的 `3000..3145`、5115 的 `39/315/511` 是各类来源，不能当普通/重型/特殊三态。
  - 真公式池是 5068 `StcRecommended_formula`：60 行、19 列 `id, develop_type, type, name, en_name, content, background, mp, ammo, mre, part, type_rarity, preview, is_produce, produce_mp, produce_ammo, produce_mre, produce_part, produce_preview`；`develop_type`：1 普通枪（6 行）、2 重型枪（7 行）、3 装备（20）、4 装备/特殊（19）、6 精准装备（8）。
  - 5068.stc 在 `server/data/cdn/stc_package.zip` 内（本轮 `python tools/stc_table_extract.py --dump 5068` 实跑：`rows=60 parsed=60 cols=19`）。
  - 枪请求没有 `build_heavy` 键（`RequestDevelopGun` 只有 `slotId, devLevel, type`），重型必须由资源总量推断；装备普通请求只发四资源 + `input_level`。
- **改动**：
  - 在 `handlers.py` 内新增只读 `_stc_zip_rows("5068")`（`zipfile` + 现有 `.stc` 解析格式；列名硬编码上述 19 个；带 mtime/缓存；不写盘），放在 `stc()`（`:83`）附近。
  - `_formula_of`（`:8566`）：枪按 `total = mp+ammo+mre+part` 匹配 5068 行：`develop_type=1` 普通、`2` 重型（总量约 10×）、按 `type` 选枪型；装备按 `develop_type=3/4/6` + 四资源四元组匹配；妖精无 5068 行，保持 5115 标准制造来源（`obtain_ids` 含 `39`）为普通池、重型提高 rank 下限。
  - `roll_gun`（`:8686`）/`roll_equip_id`（`:11825`）/`roll_fairy_id`（`:10085`）：候选池改取 5068 的 `content`（枪）/`preview`+`produce_preview`（装备）；`obtain_ids` 只作来源过滤，不再当池标记。
  - 解析失败时回退旧逻辑并 `state.log_note`，不阻断制造。
- **响应键**：不变（`Gun/developGun` / `Equip/startDevelop` / `Fairy/develop` 现有响应）。
- **默认开关**：`GF_FORMULA_5068=1`（默认启用；解析失败自动回退旧逻辑）。
- **证据缺什么**：`develop_type` 与客户端 UI 档位的精确映射（Lua/UI 分支未抓到字面量）；`special_develop_guarantee=10000,3` 语义未定。报告标 inferred 边界。
- **验收**：`python tools/verify_plan2.py --item 26`：`_stc_zip_rows("5068")` 行数 60；枪 `dt=1/type=1` 池内 id 全在 5005；重型资源选到 `dt=2` 行；装备 `dt=3` 的 `preview` 可解析。

### 27. 同公式输出变化 — owner: factory / status: implement

- **证据**：与第 26 项同源（`docs/re2/factory_research.md` §7.3–7.5）。
  - 5068 的每个 `develop_type` 有多行，资源四元组不同 → 行不同 → `content/preview` 池不同；`input_level` 只决定 `special_*_input` 档位（`special_develop_input=1:3,20:5,50:10`、`special_equip_input=1:2,20:4,50:6`），不直接过滤星级。
  - 当前 `_formula_of` 只用 `obtain` 标记 + 自造星级权重，同一公式下资源变化不会改变池。
- **改动**：与第 26 项同一处代码；额外确保：
  - 枪的普通/重型由资源总量区分（`build_heavy` 在枪请求里不存在）。
  - 装备按 `mp/ammo/mre/part` 四元组匹配 5068 行；同类型不同资源得到不同 `preview`。
  - `input_level` 只传给 `_formula_special_input`，不参与星级过滤。
- **响应键**：不变。
- **默认开关**：`GF_FORMULA_5068=1`。
- **证据缺什么**：同上（UI 档位映射）。
- **验收**：`python tools/verify_plan2.py --item 27`：同一枪型的两组资源四元组映射到不同 5068 行 id，且候选池不同；`input_level=1/20/50` 只改变 `special_input` 数量。

## 6. B 类：采购（28–29）

### 28. 3/4★ 家具池 — owner: skillmap / status: implement

- **证据**：`docs/re2/skillmap_research.md` §2.1–2.2（confirmed 数据）。
  - `furniture_classes.json` 122 行按 years×rank（`is_showed=1`）：2023 只有 5 个 rank5、2024 只有 1 个 rank5、2025 只有 4 个 rank5；rank3/4 全部在 2016–2020（2016 90+73、2017 17+172、2018 96、2019 18、2020 13，共 479 件）。
  - 官方没有独立“3/4★池”：池 = 该年份套装全部家具，稀有度是单件属性；当前 `handlers.py:1222-1234` 的“年份 ∪ 低星”并集是本地移植偏差。
  - 按 `WORKFLOW_REMAINING_2.md` 第 28 项的明确要求：数据里没有 2023–2025 的 rank3/4 → **保留并集并写清**。
- **改动**：
  - 保留 `GASHA_EXTRA_YEARS=(2023,2024)`、`GASHA_EXTRA_RANKS=(3,4)`（`handlers.py:229-231`）与并集逻辑（`:1222-1234`）。
  - 把注释改为数据事实（2023–2025 全 rank5；rank3/4 仅 2016–2020），并在生成时 `state.log_note` 记录“year 补充 N 件 / rank 补充 M 件”，便于实机核对。
  - 不改成“官方年份池”（那会删掉 479 件低星，与第 28 项要求相反）。
- **响应键**：`Dorm/gasha` 的 `activity_list / reward_list`（`Gasha` 10 键 + `GashaPrize` 8 键，见 skillmap §2.3）。
- **默认开关**：`GF_GASHA_LOWSTAR=1`（默认保留并集；设 0 回官方年份池，仅用于对照）。
- **证据缺什么**：官方“最新池是否允许低星补充”的产品口径；数据侧已确认没有 2023–2025 rank3/4。
- **验收**：`python tools/verify_plan2.py --item 28`：最新池同时含 2023/2024 rank5 与 2016–2020 rank3/4；`GASHA_EXTRA_YEARS/RANKS` 未被删除；日志含 year/rank 计数。

### 29. 兑换券与皮肤到账 — owner: skillmap / status: verify-only

- **证据**：`docs/re2/skillmap_research.md` §3.1–3.4（confirmed）。
  - 端点 `Dorm/gasha_exchange`（`handlers.py:1419`）；实抓请求 `{"gasha_id":2025,"type":2,"id":64}`。
  - `RequestExchangeRewardHandle`（`0x349b89c`）只读 `dorm_with_user_id`、`exchange_tickets`；`exchange_skin` 是 `SunbornTrackEvent` 的埋点事件名，不是响应键（当前多回一个无害）。
  - 皮肤写 L1 `skin_with_user_info[sid]={skin_id,user_id,is_read}`（`handlers.py:1449-1451`）；到账靠 `Index/index` 整包 L1 下发（`gfserver.py:859-861`），没有独立“皮肤到账”端点，不需要新增。
  - 券：单抽 +1、十连 +11（`handlers.py:1398-1399`），`ITEM_EXCHANGE_COIN=42`；兑换扣券 `cost = prize.exchange_cost`（家具 10 / 皮肤 100，`:1444`）。
- **改动**：无；不新增端点，不删除 `exchange_skin`（埋点无副作用）。
- **响应键**：`dorm_with_user_id`、`exchange_tickets`（`exchange_skin` 可选）。
- **默认开关**：无。
- **证据缺什么**：同会话立即生效未实机（inferred：重登 `Index/index` 最稳）。
- **验收**：`python tools/verify_plan2.py --item 29`：临时 L1 下兑换皮肤 → `skin_with_user_info` 有行、`exchange_tickets` 减 100；十连后券 +11；响应含两个必需键。

## 7. C 类：第一轮 26 项回归（只复核，不改代码）

回归项 owner 一律 `verify`，status 一律 `verify-only`。共同命令：

```bash
cd /d/claude/gf/gfserver
python -m py_compile server/handlers.py server/gfserver.py server/state.py
cd /d/claude/gf && python - <<'PY'
# 复用 §1.2 的 STATIC_CHECK
PY
cd /d/claude/gf/gfserver
python tools/verify_plan2.py --item <回归ID>
```

| ID | 回归内容 | 证据（第一轮报告/代码） | 验收要点 |
|---|---|---|---|
| A1 | 前进营地：探索中途奖励 | `WORKFLOW_FIX_REPORT.md` §1.4；`settle_explore_midway` `handlers.py:2584` | 3 个时间点只发 type=25；旧行不补发几十封 |
| A2 | 前进营地：5054 携带道具倍率 | §1.4；`_explore_item_effects` `:4122`、`explore_start` `:4192` | `explore_time_down/mid_reward_up/reward1_up/area_id_up` 解析正确，每 id 扣 1 件 |
| A3 | 前进营地：5056 中途资源 | §1.4；`_explore_time_type_row`/`_explore_reward_types` `:3919-3960` | 只发该轮 `reward_item_type` 允许的四项资源 |
| C3 | 失败撤退 | §1.2；`mission_battle_finish` `:14341` | `if_enemy_die=false` 移除我方行并给 `new_spot_change` |
| C4 | 四种经验 | §1.2；`_mission_exp` `:13471`、`_add_free_exp`、`_mission_payload` | 指挥官/枪/妖精/全局四路都下发，win/lose 类型正确 |
| D1 | 自律：startAutoMission | §1.2；`start_auto_mission` `:9336` | `end_time=now+5039.duration×number`；quick 扣 525 |
| D2 | 自律：finishAutomission | §1.2；`_automission_settle` `:7847` | 8 个结算键齐全，按 5039 发奖 |
| D3 | 自律：quick/预设 | §1.2；`quickAutoMission`/`mission_auto_mission_presets` `:9467` | quick 共用结算；presets 路由存在 |
| J2 | 不可达提示 | §1.2；`mission_team_move` `:14271` 的 5002 route 邻接校验 | 不可达回 `result=False, error, ap`，不扣 AP |
| K1 | 每关基础经验 | §1.2；`_mission_exp` `:13471` | 基数取 5016 `exp_parameter`，不凭空翻倍 |
| L2 | 建筑前置 | §1.3；`establish_upgrade` `:9137` | 30110/30410 的前置校验不回退 |
| L3 | 芯片研发接口 | §1.3；`sangvis_develop_chip` `:6267` | 5093 等级闸门、`dev_time` 计时仍生效 |
| M1 | Boss 行 | §1.5；`sangvis_gasha_draw` `:5338` | BOSS 建 28 键行，进 `sangvisPrize` 与 `real_prize_info.sangvis_list` |
| M2 | 电子脉冲 | §1.5；`draw_type` 0/1 分支 | 扣 daily 券、按 daily 概率；不误用 author |
| M3 | 刷新冷却 | §1.5；`sangvis_gasha_refresh` `:5534` | 5099.refresh 冷却；type=1 完整重置 |
| M4 | 火神 | §1.5；`draw_type=2` | 扣 605、用 author 概率、`draw_param=10` |
| M7 | 成功移除池 | §1.5；`sangvis_gasha_draw` | 成功才减箱量，失败不减 |
| M8 | 3★重置 | §1.5；`sangvis_gasha_reset` `:5612` | 仅 `can_reset=1` 的池重置 |
| N1 | 拆解融合势力 | §1.5；`sangvis_retire` `:5753` | 未锁/未在队才删；按 5097.exchange_num 发 512/513 |
| O2 | 每日 12 | §1.2；`settle_simulation_daily` `:13916` | 跨日补到 12；幂等 |
| O3 | 模拟消耗/奖励 | §1.2；`_simulation_cost` `:13866`、`_simulation_grant` `:13906` | 难度 1/2/3/3/3；5235 发奖 |
| P1 | 兑换券 | §1.4；`handlers.py:1398-1399` | 单抽 +1、十连 +11 |
| P3 | 装备校准 | §1.3；`Equip/adjust` `:16866` | 只抽 1–2 个属性，写 `adjust_count/last_adjust` |
| P4 | 妖精强化/校准 | §1.3；`fairy_eat_fairy` `:10593`、`fairy_adjust` `:10441` | 交换系数、锁定/在队校验、资源扣减 |
| P6 | 组件强化 | §1.3；`vehicle_upgrade_component` `:15766` | 5218 `exp_provide` + ratio；响应 id 为数字 |
| P7 | 融合开发/强化 | §1.3；`sangvis_develop_chip` `:6267`、`sangvis_finish_develop` `:6382`、`sangvis_advance` `:7027` | 5093/902 等级闸门、`dev_time`、进阶/技能训练 |

回归验收额外要求：`verify_plan2.py --item <ID>` 只读检查对应函数仍存在、路由未重复、关键常量未被本轮改坏；不得把回归项改成实现项。

## 8. 实施顺序与依赖

1. **P0 战斗结算**：第 9（abortMission 投递）→ 第 10/12（5073 求值器）→ 第 11（medal4）→ 第 17（204 全局经验）。
2. **P0 收归**：第 19（draw_type/概率）→ 第 21（池）→ 第 20（补偿）→ 第 22（5104 数组）。
3. **P1 地图/技能**：第 8/15（`if_random`，同一改动）→ 第 16（响应键清理）→ 第 14（空降）。
4. **P1 工厂**：第 23（模拟响应）→ 第 24（装备经验）→ 第 26/27（5068 池）。
5. **P2**：第 4（友军默认 101,103）→ 第 5（续战格式，保持关闭）→ 第 28（低星并集注释）。
6. **只复核**：第 13、25、29 与 C 类 26 项。
7. **不回退**：任何 implement 改动不得删除/改写第一轮已落地的 26 条路径；每项改完先跑 §1.1/§1.2，再跑对应 `verify_plan2`。

依赖关系：

- 第 10/12 共用 `_win_type_eval`，必须先于第 11（银牌）和第 9（abort 判定）。
- 第 8 与第 15 都改 `_spot_act_rows`/`_fill_missing_spot_rows` 的 `if_random`，合并成一次改动，避免重复编辑。
- 第 26 与第 27 是同一处 `_formula_of`/roll_* 改动，合并实施、分开验收。
- 第 19 与第 21 都改 `sangvis_gasha_draw`，合并实施。
- 第 22 改 `_sangvis_mall_payload` 时，`exchangeMall` 不能再返回列表别名，必须同步改。

## 9. 实机 MuMu 验收清单（不在本工作流内，报告必须带上）

- 采购：单抽/十连过场（确认 `.usm` 缺失结论）、低星池预览、兑换券 +1/+11、皮肤兑换后重登到账（第 1、28、29 项）。
- 战斗：1-1 占指挥部胜、14-1 坚持 2 回合、12-3 人质条件、10830 保护目标失败、battleFinish→abortMission 胜利结算、rank/medal4/medal2（第 9、10、11、12 项）。
- 夜战：照明后敌人是否显示、计划模式点白格/不可达点、友军 101/103 移动、空降落位（第 2、8、13、14、15、4 项）。
- 续战：`GF_RESUME=1` 退出→重登→继续作战（第 5 项；预期仍空图，记录即可，不得写成已修复）。
- 收归：十连/失败补偿、draw_type 0/1/2 扣费与概率、火神池、内核商店列表/兑换、刷新/重置（第 19–22 项）。
- 模拟：`Mission/simulation` 成功面板奖励显示（第 23 项）。
- 装备/妖精：`Equip/eatEquip` 经验飘字与资源、`Fairy/develop` quick、`Fairy/finishDevelop` if_quick（第 24、25 项）。
- 建筑：低级建筑升级/名称/模型（第 18 项，先补证据再实机）。

## 10. 风险与不做的事

1. **不猜文案**：第 3 项不从 `story_util-*` 硬塞 `mission_describe`；不补 `draw_num`。
2. **不猜数值**：第 7 项不加 MVP/队长乘区；第 20 项不保留无来源的四资源补偿；第 24 项 K 值放开关。
3. **不伪造协议**：第 1 项不加动画键；第 16 项删除 `airborne_2`/顶层 `next_skill_cd_turn`；第 22 项不返回对象别名。
4. **不默认启用不可达功能**：第 5 项 `GF_RESUME=0`、第 6 项 `GF_SUMMON_ENEMY=0` 保持。
5. **不越过客户端边界**：第 2 项视野、第 13 项 `spotInfo`、第 18 项建筑模型由客户端数据决定；服务端只保证数据完整。
6. **每项证据落盘**：最终报告按 `handlers.py:line` / 反汇编地址 / 命令输出逐项引用本计划；`cannot` 项必须写“缺什么”，不得用“已实现/已验证”表述。
