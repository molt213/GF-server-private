# WORKFLOW_FIX_REPORT_6（随机地格实装 · 第七轮实机 r7 + 复测 r8）

- 日期：2026-10-24
- 工作区：`D:/claude/gf`；服务端工作目录 `D:/claude/gf/gfserver`
- 主题：随机地格（随机事件）——机制调查 → 服务端实现 → 代码评审 → 实机 5 项 → 复核 → 复测 2 项
- 实机截图：`gfserver/docs/shots_r7`（本轮已按 `docs/screenshot_cleanup_manifest_r6.txt` 清理 PNG；JPG 保留）、`gfserver/docs/shots_r8`（复测轮，保留）
- 报告范围：5 项验收条目（1–5）+ 随机地格机制与实现 + 评审发现处置 + 最终门槛 + 未解决项

> 证据口径：5 项 verdict、评审 finding 与实机细节引自本轮三阶段的原始记录（r7 实机 → 独立复核 → r8 复测），均随本 ask 提供。本阶段（报告/清理）亲自做了以下只读核实：① 读取 `server/handlers.py` / `server/state.py` 当前实现并核对行号（§3 全部行号为本阶段实读）；② 复跑最终门槛 `python tools/verify_plan2.py`（exit=0，§6）；③ 实读 `requests.log`、`server_stdout.log`、`l1.changes.log`、`crashlog.txt`、`map_spots.json`、`battle_state.json` 的关键行（§4 标注「本阶段复核」的行号）；④ 核对清理目标与保护路径清单（§8）。**本阶段没有操作 adb、没有重启服务端、没有改任何业务代码。** 未标注「本阶段复核」的行号/画面描述引自对应实机阶段的 verdict 原文；被引用的 shots_r7 PNG 已按指示清理，元数据（path|bytes|mtime）保留在 manifest 中。

---

## 1. 结论

1. **机制定案：随机事件结果由服务端下发，客户端不掷骰。** `Mission/teamMove` 响应的**根对象键**（与 `ap` 同级）被 `DeploymentController::RequestMoveTeamHandle`（VA 0x20bb104）原样传给 `DeploymentController::AddPlayRendomPerformance`（VA 0x20bd070，0x20bc7d8 `mov x1,x20` / 0x20bc7dc `bl`），后者按键建面板；`DeploymentRandomEventController::Play`（VA 0x26f03dc）按 type 走 14 项跳表只做展示、无任何 RNG；`OnClick`（VA 0x26e8440）只改客户端本地 `UserInfo`（set_mp/set_ammo/set_mre/set_part）且方法内无任何 Request/HTTP → **资源落账必须由服务端在 teamMove 时完成**。`SpotAction::UpdateInfo` 写入的 seed（+0x68）不被 Play/OnClick/AddPlayRendomPerformance 读取，「客户端本地算、服务端复算」的分叉不存在。
2. **服务端已实装两类随机事件**（本轮只改服务端，`GF_RANDOM_EVENT` 开关默认开）：
   - **资源型**：mp/ammo/mre/part 四选一，±5..20（常量启发式），`sha256(seed:mission:spot)` 确定性派生（seed=mission seed，兜底 20261003），幂等键 `mission:spot:team` 随战斗态落盘，重放只扣一次；落账走 `state.add_wallet`（state.py:89，user_info + explore_info 同写）。
   - **战斗型**：STC 5002 该随机点 `enemy_team_id` 非 0 时下发 `enemy_team_id`（字符串形态），客户端弹 type11 面板并 `CheckBattle` 进战斗；打输后运行时敌方行还在可再触发，打赢后 battleFinish 清零自动抑制。
   - **关键实机修复**：根键值必须**字符串**下发——int 形态在实机触发 `InvalidCastException: Instance of JsonData doesn't hold a string`（crashlog @ `DeploymentController.AddPlayRendomPerformance ← RequestMoveTeamHandle`，本阶段复核 crashlog:11994-12002），战斗点无面板不进战斗、资源点同样无面板；改为 `resp.update({k: str(v) for k, v in ev.items()})`（handlers.py:16572）后两类面板均弹出。
3. **实机 5 项：3 pass（1、2、5）+ 1 项 r7-blocked→r8 复测 pass（3）+ 1 fail（4，根因在客户端，需改 APK）**。随机事件全链（面板弹出 → L1 落账 → 幂等 → 战斗 → battleFinish 结算）实机跑通；`new_spot_change` 与随机事件键共存的「互斥」假设被实机证伪（145B/157B 响应两键共存、面板照常弹出）。
4. **门槛：`python tools/verify_plan2.py` → exit=0，TOTAL=46 PASS=38 FAIL=0 SKIP=8，L1_UNCHANGED=True**（本阶段复跑确认，见 §6）。
5. **未解决**：评审 8 项发现中 6 项未修（含唯一的 medium：随机扣减无下限钳制，L1 可被写负，§5/§7）；电池红点三态 fail 根因在客户端（不渲染红点/切房不上报 dorm_id/满仓阻断）；客户端支持的其余面板类型（item/core/coin1-3/gun_id/gun_with_user_id/loseammo/losemre/if_runaway）未实装，是按用户口径的简化，限制随机格还原度。

### 1.1 计数

| 结论 | 数量 | 条目 |
|---|---:|---|
| 通过（r7 实机） | 3 | 1、2、5 |
| r7 阻塞 → r8 复测通过 | 1 | 3 |
| 失败（r8 复测；r7 因充能窗口外 blocked） | 1 | 4 |
| **合计** | **5** | |

---

## 2. 随机地格机制（客户端逆向定案，引自本轮调查）

### 2.1 ① 结果由服务端下发，客户端不掷骰

- `RequestMoveTeamHandle`（VA 0x20bb104，meta 69504）：0x20bb12c `mov x20,x1`（JsonData 入参）；0x20bc368 `LitJson.JsonData::get_Item` + 0x20bc380 `get_Int` + 0x20bc394 `str w21,[x22,#0x3c]` 读**根键 ap**；0x20bc7d8 `mov x1,x20` / 0x20bc7dc `bl 0x20bd070` 把**同一个 JsonData** 传给 `AddPlayRendomPerformance` → 事件键必须是根对象键，不能包在 data/result 里。
- `AddPlayRendomPerformance`（VA 0x20bd070，meta 69510）按响应顶层键建面板字段：`item`→type13（字符串按 `-` 拆成 ItemPackage，0x20bd1f8/0x20bd220/0x20bd250）、`core`→12（0x20bd2b8）、`mp`→0（0x20bd404）、`ammo`→1（0x20bd6e8）、`mre`→2（0x20bd5a0）、`part`→3（0x20bd830）、`coin1/2/3`→4/5/6（0x20bd978/0x20bdac0/0x20bdc08）、`gun_id`+`gun_with_user_id`→7（0x20bdd50/0x20bde80）、`loseammo`→8（0x20bdeec）、`losemre`→9（0x20be034）、`if_runaway`→10（0x20be17c，只看键存在）、`enemy_team_id`→11（0x20be24c）；type 统一写 `[rc+0x18]`（0x20bd3e4）。
- `DeploymentRandomEventController::Play`（VA 0x26f03dc，meta 71525）：0x26f05b8 读 `[this+0x18]`、0x26f05bc `cmp #0xd`、0x26f05d4 走跳表 0x6129314（14 项），各 case 只做文字/图片展示（case0 在 0x26f0678 取 parameter 转字符串），全程无 RNG。
- `SpotAction::UpdateInfo`（VA 0x337b5e0，meta 66175）把 seed 写到 SpotAction+0x68，但 Play/OnClick/AddPlayRendomPerformance 均不读该字段。
- 面板对象获取：`get_randomEventController`（meta 69341，VA 0x207d620）加载 `UGUIPrefabs/Deployment/RandomEvent` 并缓存。

### 2.2 ② 四项资源增减只改客户端本地 UserInfo，客户端不上报

- `OnClick`（VA 0x26e8440，meta 71523）跳表 0x6129294：case0 0x26e8c9c→0x26e8cd4 `UserInfo::get_mp`、0x26e9548 `add w1,w21,w22`、0x26e9554 `UserInfo::set_mp`（VA 0x37808cc）；case1→`set_ammo`(0x3780b7c)；case2→`set_mre`(0x3780a24)；case3→`set_part`(0x3780cd4)。
- `UserInfo.set_mp` 只做 0x3780958 `str w19,[x20,#0xb8]` 然后 tail-call `ResourceDataListenerManager::TriggerListener`（0x288095c）；OnClick 内没有任何 Request/HTTP 构造（0x26e968c 的对象分配在 catch 分支）。
- 评审独立复核补证：OnClick 的 lose 分支有 0 钳制（0x26e944c `tbnz w0,#0x1f` → 0x26e94a8 `mov w21,wzr`），gain 分支（0x26e94d8 `add w1,w21,w22`）没有钳制；真实客户端扣弹药/口粮走独立键 `loseammo`/`losemre`，不给 gain 键传负数。
- 结论：落账必须由服务端在 teamMove 时完成（`state.add_wallet`，state.py:89，同时写 user_info 与 explore_info）。

### 2.3 ③ 只有响应含 enemy_team_id 时才走战斗

- `OnClick` case11（0x26e8ce4）把 parameter 写 `checkSpotAction+0x24`（0x26e8d34；`SpotAction::UpdateInfo` 0x337b770 证实 +0x24=enemyTeamId），随后 0x26e8d54 `bl DeploymentController::CheckBattle`（0x20a6ef4，hotfix/Lua 派发）。
- 判据是 STC 5002 该随机点的 `enemy_team_id` 非 0：全库 563 个 `random_get=1` 点中 67 个非 0。
- **数据面本阶段复核**（读 `server/data/map_spots.json`，6 列点位表 index4=enemy_team_id）：mission 5 行 `[89,3,2,'88,90',0,0]`（资源型）、mission 11 行 `[153,2,2,'152,158',29,0]`（战斗型）、mission 21 `[279,...,0,0]`、mission 31 `[448,...,0,0]`（资源型）。

### 2.4 实机前提修正（验收单勘误）

验收单第 1 项原写「mission 11 随机格 153 出四资源增减」，与数据不符：`11:153` 的 `enemy_team_id=29`，是**战斗型**随机点。资源事件改在 `5:89`、`21:279`、`31:448` 三点实测（§4.1）；153 按 §4.2 走战斗断言。

---

## 3. 服务端实现与代码改动（本阶段实读行号）

### 3.1 随机事件核心（server/handlers.py）

| 行号 | 内容 |
|---|---|
| 13328-13329 | 注释：随机地格与友军无关，旧 `skip_random` 耦合已证伪并移除 |
| 13330-13334 | `RANDOM_EVENT_ENABLED`（env `GF_RANDOM_EVENT`，默认开）、`RANDOM_EVENT_RES_KEYS=("mp","ammo","mre","part")`、`RANDOM_EVENT_RES_MIN=5`、`RANDOM_EVENT_RES_MAX=20`、`RANDOM_EVENT_SEED_FALLBACK=20261003` |
| 13337-13349 | `_map_spot_enemy_team(mid, spot_id)`：6 列点位表 index4 取静态 `enemy_team_id`，缺表/缺行回 0 |
| 13352-13378 | `_random_event_for_spot(mid, spot_id, seed)`：纯函数；`enemy_team_id` 非 0 → `{"enemy_team_id": N}`；否则 sha256 派生四资源之一 ±5..20 |
| 13381-13397 | `_spot_runtime_enemy_team(spot_id)`：运行时 spot_act_info 该点 enemy_team_id，打赢清零后抑制再触发 |
| 13400-13432 | `_random_event_for_move(mid, frm, to, pid)`：幂等键 `"%s:%s:%s" % (mid, to, pid)`（:13418），资源事件记 `_BATTLE["random_events_done"]`，战斗事件不记 done（打输要能再触发） |
| 13435-13454 | `_apply_random_event_wallet(mid, spot_id, pid, ev)`：`state.mutate(lambda d: state.add_wallet(d, **kv), note)` 落账，note 形如 `randomEvent mission=5 spot=89 team=1 {"mre": -17}` |
| 13757 | `_settle_spot_capture(mid)`：已无 skip_random 参数，随机点照常占领 |
| 16228 / 16385 | `mission_start`：每场新战斗重置 `"random_events_done": {}` |

### 3.2 teamMove 接线（handlers.py:16474-16574，本阶段实读）

- :16490-16497 解析 `from_spot_id/to_spot_id/person_id/person_type` 与 ap。
- :16515-16534 行合并（`_move_person_spot`）、`_battle_capture(to)`、`changed = _settle_spot_capture(mid)`（随机点不特殊对待）。
- :16545 `ev_key, ev = _random_event_for_move(mid, frm, to, pid)` —— 刻意在 `_persist_battle()`（:16547）**之前**取，使幂等键随战斗态一起落盘。
- :16552-16556 `resp = {"ap": ...}`，有占领变化才带 `new_spot_change`；:16549-16551 注释记录实机结论：mission 31 spot 448 证明 `new_spot_change` 与随机事件键共存时面板照常弹出（两键互斥假设证伪）。
- :16557-16572 事件下发：战斗点打 `[randomEvent] battle ...` 日志；资源点 `_apply_random_event_wallet` 落账后打 `[randomEvent] mid=.. spot=.. team=.. {..} key=..`；**`resp.update({k: str(v) for k, v in ev.items()})`（:16572）统一下发字符串形态**（注释记录 2026-10-23 crashlog 的 int 强转 InvalidCastException）。
- :16574 `return _attach_mission_result(resp)`。

### 3.3 state.py

- :89-100 `add_wallet(d, **kv)`：四资源加减同时写 `user_info` 与 `explore_info`；**无下限钳制**（评审 finding 1，见 §5）。

### 3.4 同轮前置修复（宿舍房间口径，上轮遗留修复清单落地）

- handlers.py:325 `DORM_CUR_ROOM_KEY`；:578-595 `_dorm_current_room` 存量迁移策略（旧档被无参 dormInfo 覆盖成 '1' 的不猜测、不重写）；:598-612 `_req_dorm_room` 兼容 `dormId` 别名、容忍空 req，只在显式 dorm_id 为正整数时返回。
- :914-925 `Friend/dormInfo`：无参仍回 1（官方样本口径 `info.dorm_id=1`），脏值不写盘、不进响应；显式 dorm_id 才更新当前房间。
- :1060-1065 `Dorm/get_build_coin` 房间用 `_req_dorm_room(req) or "1"`，apply 更新当前房间。

### 3.5 测试改动（tools/verify_plan2.py）

- item42 扩为「回合占领结算 / teamMove 行合并 / 随机地格」：同 seed 确定性（5:89→mre=-17）、响应根键**字符串形态**下发、同时写 explore_info/user_info、重放只扣一次、`GF_RANDOM_EVENT=0` 全静默、战斗点 `11:153` 下发 `enemy_team_id="29"` 且敌队行 `enemy_instance_id=153`、夜战战斗点 `10009:2297` 也在 night_enemy。
- item34（dormInfo 无参不落盘）、item35（三格过滤 + `_gasha_migrate_area`/`_gasha_reward_pairs`）、item36（池抽干退款）、item38（融合空自选拒绝/裸整数）、item40（0 枪预设过滤）、item41（友军落位一致性）均补断言；门槛计数保持 46/38/0/8。

---

## 4. 五项实机结论与证据

> verdict 原文随本 ask 提供；下述「本阶段复核」行为本阶段亲自实读日志/数据/崩溃文件确认。r7 截图 PNG 已按指示清理（元数据在 `docs/screenshot_cleanup_manifest_r6.txt`），shots_r7 JPG 与 shots_r8 PNG 仍在盘。

### 4.1 条目 1 — 随机地格资源事件（面板/账本/无 NRE）——**pass（r7 实机）**

- 资源事件三点实测（r7 verdict 引证，本阶段复核服务端日志与账本行）：
  - **mission 5 spot 89**：`requests.log:164928/164930` teamMove 88→89 resp=145B（本阶段复核 ：164930 原文 `...from_spot_id":88,"to_spot_id":89... resp=145B`）；`server_stdout.log:6315` `[randomEvent] mid=5 spot=89 team=1 {"mre": -17} key=5:89:1`；`l1.changes.log:3346`（2026-10-23 23:22:33）`randomEvent mission=5 spot=89 team=1 {"mre": -17}`；L1 mre 419359→419342（user_info/explore_info 同额 -17）。隔夜重启后客户端顶栏/军官档案均显示 419342（shots_r7/108、109）＝无漂移。
  - **mission 21 spot 279**：`requests.log:165051/165053` 277→279 resp=149B；`server_stdout.log:6452` `{"part": -12} key=21:279:1`；`l1.changes.log:3360`（2026-10-24 08:15:11）。
  - **mission 31 spot 448**：`requests.log:165141/165143` 449→448 resp=145B；`server_stdout.log:6490/6531/6566` 共 3 次 `{"mre": 10} key=31:448:1`；`l1.changes.log:3365/3370/3375`（08:21:58 / 08:30:19 / 08:33:18）——verdict 正文引证 ×2 属引证不全，实际触发 3 次（复核勘误 e）。
- 面板与本地加账：客户端弹「格里芬快报/发现补给资源！获得口粮 +10」（shots_r7/135、136、138；复核勘误 d：截图可见的是栏名「格里芬快报」与文案「发现补给资源！」，「梅星补给队」标题不可见），点确定后顶栏 口粮 419052→419062（shots_r7/139_topbar_crop）＝OnClick 本地 current+parameter 与账本一致。
- 幂等：r7 时 `battle_state.json random_events_done={"5:89:1":{"mre":-17},"21:279:1":{"part":-12},"31:448:1":{"mre":10}}`；**本阶段复核现状**：battleFinish（mission 11 判负）后已清空为 `{}`，`last_result.kind=lose`——三键现值无法从现存文件复核，以 `server_stdout.log` 三处 key= 行与 verify item42「重放只扣一次 PASS」为旁证。
- 无 NRE：crashlog 当天（2026-10-24）唯一新增条目为本阶段复核的 crashlog:12009 `[2026-10-24 08:50:36]` OPSEventPrizeData/RequestActivityEventPrize「not a dictionary」（打开作战列表的既有异常），无任何 DeploymentController/AddPlayRendomPerformance 新增条目。
- 代码：handlers.py:13352-13378（派生）、:13400-13432（幂等）、:13435-13454（落账）、:16545-16572（接线）。

### 4.2 条目 2 — 随机格触发战斗（11:153 敌伏击→进战斗→battleFinish）——**pass（r7 实机，返修后）**

- **失败形态（int 型下发，旧代码）**：`requests.log:164819/164821` teamMove 152→153 resp=153B；crashlog（本阶段复核 ：11994-12002）`InvalidCastException: Instance of JsonData doesn't hold a string` @ `LitJson.JsonData.op_Explicit` ← `DeploymentController.AddPlayRendomPerformance` ← `DeploymentController.RequestMoveTeamHandle`，无面板不进战斗（shots_r7/78 为踩 153 后无面板地图）。
- **修复**：handlers.py:16568-16572 随机事件根键值统一下发字符串（本阶段实读 :16572）。
- **修复后实测（服务端 PID 34828）**：`requests.log:165177/165179` teamMove 152→153 resp=157B（本阶段复核 ：165179 原文 `...from_spot_id":152,"to_spot_id":153... resp=157B`；响应体无留痕，153B→157B 与 int 29→"29" 的 +2B 自洽，复核勘误 b）；客户端弹「遭遇敌人伏击！/点击开始战斗」（shots_r7/148），点击进战斗双方交火（150、151），暂停→全体撤退 → `requests.log:165180/165182` battleFinish `spot_id=153 if_enemy_die=false` resp=625B（本阶段复核 ：165182 原文）。服务端记 Mission/lose mid=11、battle_state 清空（`last_result.kind=lose`，本阶段复核现状）。
- `new_spot_change` 与 `"enemy_team_id":"29"` 共存（157B），面板未被抑制——与评审的反汇编结论一致（抑制条件是 `GameData.AnalysisMissionResult(json,1/0)` 为 true，不是 new_spot_change）。
- `l1.changes.log` 08:43:47「spot 153 finish -2ammo/-1mre x5」逐枪扣弹落账（经复核确认扣的是 gun_with_user_info 每枪 ammo/mre，非 user_info.mre；user_info.mre=419372=419342+30 与三次 448 事件自洽，无缺口）。
- 数据：`map_spots.json` 11 行 `[153,2,2,'152,158',29,0]`（本阶段复核）。

### 4.3 条目 3 — 回归：Sangvis 重置分区 100/100、融合空自选、池抽干退款——**r7 blocked → r8 复测 pass**

- r7 blocked 原因：据点 3D 建筑标签重叠点不进「铁血工造」（157-163）；融合空自选是畸形请求防御，真实 UI 无法构造；池抽干需大量抽卡超预算。
- r8 复测三项全部实机跑通（服务端 PID 36744）：
  - **A 重置分区 100/100**：经据点→地铁图「收归行动」入口进捕获屏（绕开 r7 导航死点，shots_r8/029 剩余敌人 99/100）；`requests.log:165477/165479` Sangvis/gashaReset `{"gasha_id":154}` resp=701B；`l1.changes.log:3398/3399` can_reset→0；L1 pool154 total=100、1541001=1、can_reset=0、draw_type_count=[0,0]、area 三格重抽；确认后 2 秒截图 shots_r8/032 已 100/100+缇1/1+三格全 4/4（r6 修复 `_gasha_resp_row` 的回归通过）。
  - **B 融合空自选**：用与客户端相同的回环通道构造（gfcrypto.encode_bytes 会话 sign 信封，POST `/index.php/1000Giftbox/open`，注意实抓形态 1000 与 Ctl 间无斜杠；首批 4 次走错 `/1000/Giftbox/open` 落未注册兜底 resp=105B，不计入判定）。三变体 `165305/165307`（无 select_list）、`165308/165310`（`select_list={}`）、`165311/165313`（`sangvis={}`）均 status 0 且箱数 1→1（`l1.changes.log:3385/3387/3389`）；正向对照 D `165314/165316` resp=309B 箱 1→0、sangvis 203→204——证明通道有效、拒绝确因空自选防御（handlers.py:19048-19051）。
  - **C 池抽干退款**：池 153 预置 3 箱后火神十连 `requests.log:165525/165527` resp=745B；`l1.changes.log:3400`「退还未掷骰次数 num=10 attempts=3」、3402 won=3（含 BOSS 1531001→sangvis_id 1021）；L1 605 123→120（扣 10 退 7）、draw_type_count=[0,3]（只记 attempts）；空池再十连 `165531/165533` resp=629B，`changes:3403` attempts=0 won=[]，605 仍 120——未掷骰 10 次全退实弹命中。
- 测试预置披露（r8 note）：09:44 停服备份 `docs/l1_backup_r8_1.json` 后改池 154 `can_reset='1'`+1541001=0、1500340 数量 0→1、池 153 三槽各 1；终态池 153 全抽空、池 154 重置后满 100、1500340 回 0、605=120、604=29。未改服务端代码。
- 已知显示歧义（r8 note ③）：客户端对 gasha_content 缺失键按 5099 初始值填充，池 153 对话框显示 76/100（服务端实际 3），不影响服务端判定与退款；客户端本地票数 113 不反映服务端退款 120，重登同步（051 票显示 10/113）。

### 4.4 条目 4 — 电池红点三态（按当前宿舍房间）——**fail（r8 复测；r7 因窗口外 blocked）**

- r7 blocked：实测时钟 08:55 不在 10:00-14:00 / 18:00-01:00 充能窗口；另沿用报告 5 §2.12 客户端阻塞。
- r8 复测在窗口内（10:14-10:37）实测，结论=r6 的客户端根因复现，判 **fail（服务端无可改项，修复需改 APK）**：
  - **服务端口径正确**：logcat 10:14:55 `Friend/dormInfo` 响应含 `"build_coin_flag":1`、`"current_build_coin":"800"`；10:14:58 `Index/home` 含 `"build_coin_flag": 1`——窗口内 flag=1 下发正确。
  - **客户端缺口 1**：`build_coin_flag=1` 时主界面宿舍按钮无红点（shots_r8/026_dorm_btn2.png，整屏 024）。
  - **客户端缺口 2**：经协议控制中心切第 2 宿舍成功（062 标题/舒适度 200/10000），但本会话 5 条 `Friend/dormInfo` 全部无参 `{"furniture_data":false}`（带 dorm_id ×0）——服务端永远不知道玩家在第 2 房；L1 当前房间保持 '1'（r7 修复 `_req_dorm_room` 生效：无参不落盘）。
  - **客户端缺口 3（本轮新增）**：状态 A 收币被本地阻断——顶栏电池 9999/9999 满仓（060），点电容弹「电池数量已达存储上限，无法领取」（055），「收币后红点消失」无法观测。
- 复核勘误（disputed 1，不影响判定）：r7 verdict 附证「电池 9998/9998、能源 4000/4000（160、162）」不准——实读 shots_r7/160（情报中心）与 162（格纳库）右上均为**电池 9999/9999**；「能源 4000/4000」仅在格纳库顶栏（162/163），160 是 原始数据样本 250/4000、纯净数据样本 1040/1600。
- 代码：handlers.py:578-612 / :914-925 / :1060-1065（§3.4）；门槛 item34 PASS。

### 4.5 条目 5 — 友军面板与随机格解耦（不弹/不依赖 Friend/teamGuns）——**pass（r7 实机）**

- r7 区间 `requests.log:164476-165188`（7 次踩随机格、36 条 teamMove）awk 计数（复核复算吻合）：`Friend/teamGuns`=0、`Mission/allyMysideSet`=0、`Mission/reinforceAllyTeam`=0；同区间 `Friend/*` 仅 Friend/dormInfo 心跳 ×11。
- 踩随机格后画面（shots_r7/124、133、138、148）只出现随机事件面板/战斗面板，从未出现友军选择或 teamGuns 拉取；battle_state 全程 `mission_ally_spots=[]`、`ally_instances=[]`、随机格行 `ally_instance_ids=[]`。
- 随机格照常占领：`server_stdout.log:6200/6606` `[battle] capture settle mid=11 spots=[153]`、`:6313` `mid=5 spots=[89]`（本阶段复核），belong 归 1。
- 代码：handlers.py:13328-13329 注释、:16534 `_settle_spot_capture(mid)` 不再 skip_random。

### 4.6 复核勘误（disputed，复核轮已认可 overall approved）

1. 条目 4 附证数值：9998→9999、「160/162 都含电池+能源」表述不准（见 §4.4）。
2. MRE 漂移构成：note 原「客户端 419072 vs 服务端 419372，差 300」有误。实算：服务端 `l1.json user_info.mre=419372`（=419342 + 三次 448 落账 +30）；客户端终值应为 **419062** = 419342 −300（m21 supplyTeam 本地补给，121_m21_supplied_crop=419042 实证）+10（08:30:19 第二次 448）+10（08:33:18 第三次 448）＝差 **310**（第一次 448 08:21:58 服务端已落账 +10 但响应无面板——133_m31_panel.png 实为无面板地图——客户端未加账，这 10 点漂移原 note 未计）。r8 复测顺带证实：重登后顶栏 419372 与服务端一致（shots_r8/003/024），漂移为客户端本地未加账、重登归零。
3. 环境：r8 实测 adb input 与 screencap PNG 坐标 1:1（十字线像素检测），此前「+165 偏移」是查看工具把 1920px 截图按 1440 宽显示造成的误读。

---

## 5. 评审发现与处置状态（本阶段逐条对照当前代码核实）

| # | 位置 | 严重度 | 内容 | 本阶段核实的状态 |
|---|---|---|---|---|
| 1 | handlers.py:13435-13454 + state.py:89-100 | **medium** | 随机资源事件约一半是 −5..−20，`add_wallet` 无下限钳制；评审实测全 0 档 `add_wallet(mre=-17)` 两块都写成 "-17"。与 handlers.py 既有不变量「服务端不能把 L1 写成负数」冲突（`_pay_wallet` 钳 0）；客户端 gain 分支也无钳制（lose 分支有）。当前 L1 四资源 37.8万~89万暂不触发，换新档/资源耗尽即触发 | **未修**（实读 :13441-13453 无钳制；state.py:94-100 直接 `ub+delta`） |
| 2 | handlers.py:13381-13397 | low | `_spot_runtime_enemy_team` 只返回第一条同 spot 行的 enemy_team_id；夜战先队伍行后敌行的两行状态会静默吞掉战斗事件（评审实测复现） | **未修**（实读 :13391-13397 命中首行即 return） |
| 3 | handlers.py:16545-16566 + 13431 | low | 幂等键先落盘（:13431→:16547 persist）后写钱包（:16563）；若 mutate 抛异常/进程被杀，键已记死、钱包没写，重放也不补 | **未修**（实读顺序 :16545→:16547→:16563） |
| 4 | handlers.py:13418 | low | 幂等键 `mid:to:pid` 不含 person_type，普通队与铁血队同号互相吞事件 | **未修**（实读 :13418） |
| 5 | handlers.py:16549-16566 + 15854-15865 | low | 响应同时挂 mission_win/lose_result 时客户端提前返回、不建随机面板，而服务端已落账记 done。评审数据扫描：118 图/563 随机点无一等于 win_spot_id、1303/1306 target 无碰撞 → 当前不可达，属顺序脆弱性 | 未修（按不可达缺陷记录）；相关疑问已定案：面板抑制条件是 `AnalysisMissionResult`，**不是 new_spot_change**（评审反汇编 + 实机 145B/157B 共存实证） |
| 6 | handlers.py:1062-1065 | low | `Dorm/get_build_coin` 每次收取无条件把当前房间写成 `_req_dorm_room(req) or "1"`，一次不带 dorm_id 就回退 1 号房 | **未修**（实读 :1062 `room = _req_dorm_room(req) or "1"`；现有抓包 5 次均带 dorm_id=1，未触发） |
| 7 | handlers.py:917,926,935 | low | 无参 dormInfo 的 current_build_coin/build_coin_flag 按房间 1 计算，N 号房可能显示 1 号房数字（官方样本只覆盖 info.dorm_id=1）；是否影响显示未实机确认 | **未修**（实读 :917） |
| 8 | handlers.py:14540-14556 → battle_state.json | low | 服务端启动恢复旧战斗态时新逻辑跑在旧状态上（如 random_events_done 缺失、89 点未占领）；实机复测前应重进关卡让 startMission 重建 | 运行层面已消化：r7/r8 实机均重新 startMission；battle_state 现值 `random_events_done={}`、`mission_id=0`（本阶段复核） |

评审通过的独立复核（approved）：协议核心假设（RequestMoveTeamHandle 读根键 ap、同一 JsonData 传 AddPlayRendomPerformance、15 个键字面量、OnClick 只调 UserInfo setter 无 HTTP）经评审方只读 /proc/6932/mem + capstone 独立证实；评审方还复跑门槛、验证夜战 10009:2297 经 mission_start 后 `_random_event_for_move` 返回 `enemy_team_id=927` 且 battleFinish 后抑制正确。

---

## 6. 门槛输出

### 6.1 材料记录的最终门槛（复测阶段产出）

`python tools/verify_plan2.py`（材料给出 exit=0），尾部摘录：

```
[PASS] 42 回合占领结算 / teamMove 行合并 / 随机地格 — … 随机地格（5:89）：同 seed 结果确定（mre=-17）、响应根键下发
（字符串形态，实机面板实证）并同时写 explore_info/user_info、照常占领且不挂友军字段、重放只扣一次、
GF_RANDOM_EVENT=0 全静默；战斗随机点（11:153）下发 enemy_team_id="29" 且敌队行 enemy_instance_id=153；
夜战战斗随机点（10009:2297）也在 night_enemy。随机事件两形态均已实机复核（2026-10-24 mission 31:448 / 11:153）。
[PASS] 102 语法编译（只读） …
[PASS] 103 路由/函数静态基线 — AST @handler 路由=239，dups=[]，bad_arity=[]；HANDLERS 载入=239。
[PASS] 104 无出站 HTTP 调用 — … 命中数=0。
[PASS] 101 只读性：L1/日志/战斗态 SHA256 前后一致
TOTAL=46 PASS=38 FAIL=0 SKIP=8
L1_UNCHANGED=True
```

### 6.2 本阶段复跑（2026-10-24，报告/清理阶段）

命令：`cd /d/claude/gf/gfserver && python tools/verify_plan2.py > /tmp/vp2_r6.log 2>&1`（两次：首次管道取尾确认输出，第二次落盘取真实退出码）。

- **PYTHON_EXIT=0**；`TOTAL=46 PASS=38 FAIL=0 SKIP=8`（grep 计数 PASS=38 / SKIP=8 / FAIL=0，与材料一致）；`L1_UNCHANGED=True`。
- SHA256 前后一致：l1.json=`9d76073e55c56e3a26d0d7fa86f3febd255332f386d34676c30e25fd5d6ffc3a`、l1.changes.log=`f9b0cc30e3db365e4d57ddb891bc1ed8135d6b44d8d352be1fb795fef5c68961`、battle_state.json=`5da4c554df8180d339be167cc0b747cb2bfda293b3b71822c3022d2c82a14ae5`。
- 说明：本阶段复跑的 l1.json SHA（9d76073e…）与材料最终门槛记录（dd867398…）不同——r8 复测的实机抽卡/重置是合法落账，门槛口径只要求 verify 运行本身只读（item101 前后一致），已满足；battle_state.json 与材料一致。
- item42 PASS 行含「字符串形态，实机面板实证」与「随机事件两形态均已实机复核（2026-10-24 mission 31:448 / 11:153）」。
- 服务端进程：`netstat` 显示 127.0.0.1:80/443 LISTENING 均为 PID 36744（r8 复测记录的返修后进程；本阶段未重启）。

---

## 7. 未解决项

1. **（medium）随机扣减无下限钳制**（评审 finding 1）：余额 < 扣减量时 L1 被写负且无法回 0。建议改法：`_apply_random_event_wallet` 先读当前余额、把负增量钳到不低于 0，或派生时按余额选符号。
2. **（low）评审 findings 2/3/4**：夜战两行状态的战斗事件抑制（`_spot_runtime_enemy_team` 取首行）、幂等键先落盘后写钱包的顺序窗口、幂等键缺 person_type。触发面窄（67 个战斗随机点中 7 个夜战图；铁血/机甲同号才撞键），未修。
3. **（low）mission_result 与事件键同响应的顺序脆弱性**（finding 5）：当前数据不可达；将来加 win_spot 与随机点重合的图会变成「面板不弹、资源照扣」。
4. **（low）宿舍房间两处潜在回归**（findings 6/7）：get_build_coin 无 dorm_id 时房间回退 1；无参 dormInfo 的 current_build_coin 恒按 1 号房。现有抓包未触发，未实机确认显示影响。
5. **电池红点三态 = fail**：客户端不渲染红点（flag=1 时）、切房不上报 dorm_id、电池满仓阻断收币。服务端口径正确（窗口内 flag=1 下发正确），修复需改 APK，超出服务端范围。
6. **客户端本地漂移是单向协议限制**：OnClick 无回执请求；玩家不点确定/客户端本地加账（m21 supplyTeam −300）时顶栏与 L1 漂移（实测差 310），重登按 L1 重建对齐。无法做两阶段提交。
7. **随机格还原度限制**：客户端面板实际支持 item/core/coin1-3/gun_id/gun_with_user_id/loseammo/losemre/if_runaway/enemy_team_id 共 15 类，服务端只实现四资源+战斗两类；±5..20 幅度/符号与 mission seed=20261003 均为启发式常量，13 个 package=1 的随机点未接 package 表。
8. **报告 5 条目 9 的 MoveTeam NullReferenceException 未定案**（confidence=low）：本轮相同 637B+77B 复现条件不崩；报告引用的两行实为 Debug.Log 栈而非异常栈。若再出，先抓完整 5 行异常栈 + 当次响应体再改协议，不要用加字段掩盖。
9. **CheckBattle 本体在 Lua/热更里**（0x20a6ef4 只有日志与 delegate）：服务端只能保证 `enemy_team_id`/敌队行正确；战斗随机点依赖 startMission 下发的敌队行（`enemy_instance_id=spot_id` 约定），行缺失会空战斗。
10. r7 的 random_events_done 三键现值无法从现存文件复核（battleFinish 后已清空），旁证为 server_stdout 三处 key= 行与 verify item42；165179 resp=157B 的响应体内容无留痕（仅字节数自洽）。

---

## 8. 截图清理（本阶段执行）

- 范围（清单先行，再删除）：`gfserver/docs/shots_r7/*.png`、`gfserver/server/logs/_p*.png`（含 `_probe*.png`，两者并集）。
- 保护（不删，删除后复核仍在）：`gfserver/tools/*.png`（96 个）、`gfserver/tools/_art`、`gfserver/tools/_batch1`、`gfserver/docs/shots_r4`、`gfserver/docs/shots_r5`、`gfserver/docs/shots_r6`、`gfserver/docs/shots_r8`、`gfserver/server/logs/_final_client*.jpg`（8 个）、`gfserver/docs/shots_r7/*.jpg`（67 个）。
- 清单：`gfserver/docs/screenshot_cleanup_manifest_r6.txt`（每行 `path|bytes|mtime`，尾部汇总按组计数与字节）。
- 本报告引用的 shots_r7 PNG（如 108/109、135-139、148、150/151、78、160/162/163、121）已随清理删除，元数据以 manifest 为准；shots_r8 全部保留。
