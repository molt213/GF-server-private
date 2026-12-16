# WORKFLOW_FIX_REPORT_17

- 日期：2026-11-04
- 轮次：第 17 轮（实机会话 **r28**；客户端 PID **21474**；服务端 pid **20784**）
- 范围：好友列表 / 名片 / 宿舍参观 / 点赞 / 好友电池 / 车间参观 / 2-6 支援梯队 / `support_available` 关卡规则
- 报告路径：`gfserver/docs/WORKFLOW_FIX_REPORT_17.md`（本文件），并复制到 `D:/claude/gf/docs/WORKFLOW_FIX_REPORT_17.md`
- 路径说明：本报告的命令工作目录是 `D:/claude/gf/gfserver`。文中 `docs/shots_r28/...`、`docs/shots_r25/...` 均指 `gfserver/docs/...`；仓库根视角的完整路径是 `D:/claude/gf/gfserver/docs/shots_r28/...`。契约与数据调查文档在 `D:/claude/gf/docs/_round17_*.md`。

## 0 证据口径与总判定

### 0.1 本报告的证据来源

| 类别 | 来源 | 说明 |
|---|---|---|
| 客户端契约 | `D:/claude/gf/docs/_round17_contracts.md`（39,723 B，mtime 2026-11-04 12:49） | 反汇编地址、`Contains` 守卫、`Leader`/请求体键 |
| 关卡规则 | `D:/claude/gf/docs/_round17_support_missions.md`（14,775 B，mtime 12:13） | 5016 `support_available` 全量盘点 |
| 好友原始数据 | `D:/claude/gf/docs/_round17_capture_notes.md`（6,979 B，mtime 12:21）+ `docs/_round17_pc_friend_raw/` | pc-memory 只读采集、99 行原始样本 |
| 服务端实现 | `gfserver/server/handlers.py`（1,333,910 B，mtime 18:10:05）、`gfserver/tools/friend_audit.py`（31,761 B，mtime 18:08:51） | 本报告撰写时读取的文件 |
| 实机证据 | `gfserver/docs/shots_r28/`（28 张 PNG + `logcat_r28.txt` 2,558,414 B + `requests_r28.txt` 113 行） | r28 会话移交数据 |
| 独立复核 | 本轮工作流移交的 `verified:false` 复核对象（见 §7.2） | 与执行者自述逐条对照后的结论 |

**本报告撰写时没有重跑 adb、没有点击客户端、没有启停服务端、没有修改模拟器日期。** 实机行为（截图、请求序号、logcat 行号）来自 r28 移交材料；本报告只对可离线核对的部分重新执行了命令（见 §7.5），并把与移交叙述不一致的地方单列在 §7.6。进程内 `friend_audit` 是本次撰写时真正执行的（`68 passed, 0 failed`，见 §7.5），但它不是 HTTP 实机验证。

### 0.2 总判定

**未通过验收。** 好友列表、名片、车间参观通过；支援梯队入口能打开、好友梯队能列出，但「6 人队」「选中好友队后真正部署」「2 队同时上场」均未达成；宿舍参观仍被 `DormController.LoadVisitor` 的 `NullReferenceException` 卡在加载屏；点赞与电池只有进程内直调 handler 的结果，实机没有发生任何 `Friend/praise` 或好友电池请求，重登持久化与跨天恢复也没有可核对的状态文件。

## 1 结论

### 1.1 六项汇总

| 项目 | 结论 | 直接依据 |
|---|---|---|
| 支援梯队 | **部分通过 / 验收不通过**：入口能开、「支援梯队 0/2」可见、好友梯队出现在列表；但只部署了 1 支且是 5061 预设「格里芬」，白金 5 名 + 1 锁定空位、逝若时光 1 名，均非 6 人；2 队出击/移动/战斗未完成 | `r28_12_support_cached.png`、`r28_13_support_selected1.png`、`r28_14_after_confirm1.png`；`requests.log:214853/215021` 的 `ally_spots=[]`、`mission_ally_spots=[]`；`:215045` `reinforceAllyTeam ally_team_id=20`；`server/data/battle_state.json` `support_team_ids=[]` |
| 好友列表 / 名片 | **列表通过；名片通过（非空）；等级口径待确认**：99/100；名片显示名字、简介、勋章、5 枪 + 妖精；列表 143、名片左上 148 | `r28_08_friend_list.png`、`r28_22_card.png`；`Friend/usercard` 200/1893 B（`requests.log:215104`）；服务端两处响应 `lv` 都是 143（`logcat_r28.txt:2175`、`:2567`） |
| 宿舍参观 | **失败**：`Friend/visit` 返回 200/837 B，但 `DormController.LoadVisitor` 抛 `NullReferenceException`，客户端停在加载屏超过 30 s，未进入访客 UI | `logcat_r28.txt:5121/:5134`（19:02:29）；`r28_23/24/25` 三张 PNG md5 全为 `eea298524aafdc7d5c917518ab9ee5bd` |
| 点赞 | **实机未验证**：全量 `requests.log` 中 `Friend/praise` 计数为 0，`friend_state.json` 不存在；进程内审计通过（+10 道具 508、同日第二次 `again`、每日上限 10） | `grep -c 'Friend/praise' server/logs/requests.log` = 0；`tools/friend_audit.py:299/:304`；本次 `friend_audit` 输出 |
| 电池 | **实机未验证**：没有任何好友 `v_user_id` 的 `Dorm/get_build_coin`；本机 506 为 9999/9999，按 `handlers.py:23695-23697` 满仓钳位后显示 0；进程内审计通过（=对方 `max_dorm`、第二次 `again`、9999 时 `cap` 不消耗次数） | `server/content/player/l1.json` `item_with_user_info` 506 number=9999；`logcat_r28.txt:4144` `build_coin_flag=0, max_dorm=8`；`friend_audit` 输出 |
| 车间 | **通过**：`Vehicle/visitInfo` 200/253 B、`Vehicle/visit` 200/489 B；显示「Leticia 的车间」与载具；logcat 无 `InvalidOperationException`/`InvalidCastException` | `r28_26_vehicle.png`；`requests.log:215147/215150` |

### 1.2 支援梯队

**做对了的部分：**

- 2-6（`mission_id=20`）部署界面右上角显示「支援梯队 0/2」（`r28_13_support_selected1.png`），说明上限值 2 已被客户端渲染。
- 点「支援梯队」能打开「友军选择」，列表里能看到好友梯队「白金(143)」「逝若时光(138)」「铝合金钢板(150)」；白金与铝合金钢板行各显示 5 个枪头像 + 1 个妖精头像，逝若时光行只有 1 个头像（`r28_12_support_cached.png`）。`Friend/teamGuns` 返回 200/175877 B（`requests.log:214874`、`:215039`）。
- r28 的 `logcat_r28.txt` 中 `InvalidOperationException=0`、`KeyNotFoundException=0`、`InvalidCastException=0`（`grep -c` 实测）；r26/r27 出现过的这两类解析异常在本轮日志里没有复现。
- 服务端进程内审计：`mission20 accepts 2 support teams`，`accepted=[202572, 2218812]`，第 3 队 `dropped=[2495412] reason=support_limit`；`5016.support_available(20)==2`。也就是说**服务端的 2 队限流逻辑本身是通的**。

**没做成的部分（验收失败点）：**

- **实际只部署了 1 支，而且不是好友队。** 两次 `Mission/startMission` 的 `ally_spots` 与 `mission_ally_spots` 都是 `[]`（`requests.log:214853`、`:215021`）。唯一的友军落位是 `Mission/reinforceAllyTeam` 的 `ally_team_id=20, spot_id=260`（`:215045`），而 5061 表 `id=20` 是预设友军 `ally_team-10000020`（`guns=86,87,88,89,90`），`_is_support_ally_id(20)` 为假。`server/data/battle_state.json` 的 `support_team_ids=[]`、`support_result.accepted=[]` 与之一致。地图上的单位名是「格里芬 ×1164」（`r28_14_after_confirm1.png`），不是「白金」。
- **「6 人」不符合。** 白金详情是 5 名枪（螉式/司登 MkII/加利尔/M1911/西蒙诺夫）+ 1 个锁定空位（`r28_13_support_selected1.png`）；逝若时光只有 1 名（`r28_12_support_cached.png` 该行仅 1 个头像）。名片里白金显示 5 枪 + 1 妖精（`r28_22_card.png`），因此「6 人」到底指「5 枪 + 1 妖精」还是「6 把枪」需要先确认口径：若指前者，支援详情缺的是妖精槽（锁定）；若指后者，客户端只渲染 5 个枪位，服务端补的第 6 行枪没被显示。
- **未选满 2 队，2 队出击/移动/战斗未完成。** 没有第二支支援队的落位请求，也没有对应的 `Mission/startTurn`/`teamMove` 链路。
- **`support_available=0` 的入口隐藏没有可采信截图。** 移交文字引用 `r28_27_sim_dialog.png`，但该图实际是「选择梯队」界面（本报告已查看），不是模拟作战 `mission 1101` 的部署界面；因此「入口隐藏通过」这一句不成立为实机证据，只能作为服务端数据结论（5016 中 1101 的 `support_available=0`）保留。

### 1.3 好友列表与名片

- 好友列表 99/100（`r28_08_friend_list.png`）；`Friend/list` 本轮 11 次，均 200/37705 B（`requests_r28.txt` 计数；`requests.log:214910` 起）。
- 点「白金」后名片不再是空白：显示名字、签名「我永远喜欢索米」、3 枚勋章（19/2/49）、背景、5 名队员 + 装甲妖精 Lv71（`r28_22_card.png`）；`Friend/usercard` 200/1893 B（`requests.log:215104`）。服务端 `_friend_card_payload` 返回 `UserCard::.ctor` 的全部根键（`handlers.py:23381-23422`）。
- **等级口径不一致：** 列表显示 143（`r28_08_friend_list.png`），名片左上显示 148（`r28_22_card.png`）。服务端 `Friend/list` 的 `lv` 是 143（`logcat_r28.txt:2175`），`Friend/usercard` 的 `lv` 也是 143（`:2567`），所以 148 不是本轮这两个响应的 `lv` 字段直接给出的值；148 的来源没有定位。这不是「服务端返回了两个不同等级」，而是客户端名片页另取了一个数；口径待确认，不能写成已解决。
- 未知好友名片（`f_userid=2218812`）在进程内审计中返回全部根键、`card_id=0`、`intro=""`、`team_info=[]`、`medal=[]`（`friend_audit` 输出）。

### 1.4 宿舍参观

- `Friend/visit` 200/837 B（`requests.log:215105`），响应含 `info` 全部键、`notice`、`dorm_type=1`、`build_coin_flag=0`、`current_build_coin=0`、`max_dorm=8`、`adjutant_list`、5 条 `gun_with_user_list`、14 条 `furniture_list`、`commander_info`（`logcat_r28.txt:4144` 起的响应原文）。
- 但客户端在 19:02:29.311 抛 `NullReferenceException`，栈是 `DormController.LoadVisitor` → `DormController.Init` → `DormController.DoSwitchDormLoad`（`logcat_r28.txt:5121/:5134`）。之后到 19:30 没有 `LoadingScreenController:FadeOut`/`CommonLoadController:CloseLoad`；三张「宿舍参观」截图 md5 完全相同（`eea298524aafdc7d5c917518ab9ee5bd`），实际是「模拟作战-融合演习中」的 metro 加载屏（`r28_23_dorm_visit.png`），不是好友宿舍。
- 这不是本轮新引入的偶发：r25 的 `logcat_r25.txt:15595/:15608` 在 15:24:14 有同一 `DormController.LoadVisitor` NRE。**宿舍参观仍是失败项。**
- 服务端侧本次会话无异常（指定窗口 `server_stdout.log:33473-33907` 的 `Traceback|Exception|ERROR` 计数为 0，见 §7.2 独立复核），因此 NRE 更像客户端侧对某条数据/对象的假设未被满足；但具体缺哪个对象没有在本轮钉死，不能把「服务端响应齐键」当成「客户端不会再 NRE」。

### 1.5 点赞

- **实机没有发生点赞。** 全量 `server/logs/requests.log` 中 `Friend/praise` 计数为 **0**；`docs/shots_r28/logcat_r28.txt` 只有 2 处 `teamAndPraisePrize` 列表请求，没有 `Friend/praise`；`server/data/friend_state.json` 不存在。
- **进程内审计通过：** 首次点赞 `result=true`、道具 508 `0 → 10`、`package.id=508`；同一好友同日第二次 `result=false, reason='again', is_praise=true` 且不再发奖；未知好友 `reason='unknown'`；每日总上限 10，第 11 人 `reason='daily_limit'`；点赞后 `Friend/visit` 的 `is_praise=true, praise_num=1`（`tools/friend_audit.py:299/:304`，本次运行输出）。
- 结论只能是「handler 逻辑通过、实机未验证」。`+10` 与 `reason=again` 在 `server/content/player/l1.changes.log:5484-5486`、`:5754-5756` 是 `friend_audit` 直调产生的记录，不是客户端 HTTP 请求。

### 1.6 电池

- **实机没有好友电池收取。** `requests.log` 中所有 `Dorm/get_build_coin` 的 `v_user_id` 都是本人 `9900001`（如 `:205494`），没有 `v_user_id=202572/688710` 的请求；`friend_state.json` 不存在。
- 19:02:26 的 `Friend/visit(202572)` 响应是 `build_coin_flag=0, current_build_coin=0, max_dorm=8`（`logcat_r28.txt:4144`），而 L1 的 506 是 `9999`（`server/content/player/l1.json` → `item_with_user_info` 中 `item_id=506, number=9999`）。按 `handlers.py:23695-23697` 的 `min(max_dorm, 9999-have)`，满仓时显示 0 是**预期钳位**，不是「电池=0」的失败；但也因此无法在实机观察「电池=对方 max_dorm」的正向结果。
- **进程内审计通过：** `build_coin=8, max_dorm=8`、道具 506 `0 → 8`、第二次 `reason='again'` 且不再加、506=9999 时 `reason='cap'` 且不消耗当日次数、降耗后重试成功、每日上限 10、第 11 人 `daily_limit`、不触碰自己的电池容器（`tools/friend_audit.py:209/:346`，本次运行输出）。
- 结论：handler 逻辑通过、实机未验证；且当前 506 满 9999，重跑前必须先把 506 降到有空间，否则「=max_dorm」无法显示。

### 1.7 车间

- 「格纳库 → 参观 → 我的好友 → Leticia 参观车间」：`Vehicle/visitInfo` 200/253 B（`requests.log:215147`）、`Vehicle/visit` 200/489 B（`:215150`，`to_user_id=688710`）。
- 车间正常打开并显示「Leticia 的车间」、坦克、「互动奖励 10/10」（`r28_26_vehicle.png`）；logcat 无 `InvalidOperationException`/`InvalidCastException`。**车间项通过。**

## 2 好友数据来源

| 项 | 值 | 依据 |
|---|---|---|
| 数据来源 | **pc-memory** | `docs/_round17_capture_notes.md` §1-§2：对 `GrilsFrontLine.exe`（PID 23620）用 `OpenProcess(PROCESS_QUERY_INFORMATION \| PROCESS_VM_READ)` + `VirtualQueryEx`/`ReadProcessMemory` 只读扫描；未注入、未改 hosts、未设代理 |
| 好友数 | **99** | 原始 `Friend/list` 响应 `{"list":[...]}` 解析出 99 行；`friends.json` 也是 99 行 |
| 原始样本 | **true** | `docs/_round17_pc_friend_raw/`：`friend_list_raw_response.json`（64,146 B）、`friend_list_extracted.json`（103,613 B）、`friend_detail_raw_202572.json`（5,646 B）、`friend_detail_raw_3222776.json`（6,686 B）、`self_profile_l1.json`（8,623 B） |
| 最终文件 | `server/data/friends.json`，158,481 B，sha256 `74748c387ea2d9f89a76c8c43db938f64377356a2b4d690b7ddeebd8f86b4941` | 本次撰写实测；与 `docs/_round17_capture_notes.md:65` 一致 |
| 行数与唯一性 | 99 行 / 99 个唯一 `uid` | 本次 `python -I` 实测 |
| 详情覆盖 | `detail_known=5` | 本次实测；`docs/_round17_capture_notes.md` 的校验输出一致 |
| `max_dorm` 范围 | 2..14 | 本次实测 |

采集方法补充（来自 `docs/_round17_capture_notes.md`）：

- `pc_friend_scan.py` 按 ASCII/UTF-16LE 统计 `f_userid`/`headpic_id`/`max_dorm`/`is_return_user` 等 key，扫描 2,432,471,040 字节、33.9 s。
- `pc_raw_friend_list.py` 在 UTF-16LE 文本中定位客户端 `[Log]` 打印的 `{"list":[...]}`，括号配对后 `json.loads`，取行数最多的一份原样输出（`elapsed=10.7s rows=99 chars=64146`）。
- `build_friends.py` 以原始 `Friend/list` 为骨架，叠加 5 份 `Friend/visit` 详情，输出最终数组；校验输出为 `is_array True (99)`、`all_required_keys True`、`unique_uids 99`、`detail_known 5`、`teams_total 35`、`bad_group_ids [1,2]`、`empty_names []`、`max_dorm_range 2 14`、`return_users 1`。
- 采集时《少女前线》PC 客户端连的是官方 CN 端（`netstat` 显示 3 条 ESTABLISHED 到 `23.11.38.161:80`，没有到 `127.0.0.1`），所以这 99 人是真实好友，不是本地移植造的数据。

## 3 客户端契约结论

以下结论来自 `D:/claude/gf/docs/_round17_contracts.md` 的反汇编。地址均为该文档给出的 VA。

### 3.1 名片（Friend/usercard）

- `RequestUserCardInfo.SuccessJsonHandleData 0x2375b44: 0x84B XLua hotfix thunk, reads NO JSON keys / no Contains; fallback stores JsonData at this+0x48; actual C# response parser is UserCard::.ctor 0x377bc90, called from FriendUserCardController::ShowHandle 0x311ae74 ([x19+0x48] -> 0x377bc90).`
- `Friend/usercard request: RequestUserCardInfo::Request 0x2375948, body key f_userid (Long, friend.userID at [this+0x38]+0x18), URL RequestUrls static+0x278 = Friend/usercard (urls_map.txt:78; cctor store 0x2372c00).`
- `UserCard::.ctor 0x377bc90 root keys all Contains-guarded: borrow_team_today Int, f_userid Long, name String, lv Int, headpic_id Int, frame_id Int, card_id Int, homebg_id Int, main_mission_info Double, gun_collect_info Double, furniture_collect_info Double, fairy_collect_info Double, intro String, is_return_user Bool, medal Array, medal_with_user Array, medal_is_visible Int, team_info Array, sangvis_info Array, fairy_info Array, dressed String, commander_emoji Int, gender Int, vehicle_id Int.`
- `UserCard medal[] elements (no Contains inside element): first_time/last_time/update_time String, id Int, num Int; medal_with_user[] elements: first_time/last_time/update_time String, medal_id Int, num Int.`
- `UserCard team_info[]: group_id Int selects team (1=gun team, 2=sangvis team), rest parsed by GF.Battle.Gun::.ctor 0x2c3238c; sangvis_info[]/fairy_info[] likewise group_id Int + element ctor.`

### 3.2 宿舍参观（Friend/visit）

- `RequestVisitOtherDorm.SuccessJsonHandleData 0x237b874: info Object required (no Contains) with f_userid Long, name String, lv Int, praise_num Int, is_praise Bool, furniture_collect Int, gun_collect Int, is_vehicle_visit Bool, plus second pass info.lv Int / info.name String / info.headpic_id Int / info.homepage_time Int.`
- `RequestVisitOtherDorm: notice Object Contains-guarded -> notice.notice String, notice.is_view_notice Bool; dorm_type Int (no Contains); build_coin_flag Int (Contains) -> DormConfigData+0x2c (battery/build-coin display; -4 resets to 0).`
- `RequestVisitOtherDorm arrays: adjutant_list[] -> Visitor::.ctor 0x34a660c (adjutant{gun_id,skin,mod} Int Contains, adjutant_sangvis{sangvis_id} Int Contains, adjutant_fairy{fairy_id,skin} Int Contains, comment String Contains, commander_info Contains); gun_with_user_list[]{gun_id Long, skin Int}; sangvis_with_user_list[]{sangvis_id Int}; furniture_list[] -> Furniture::.ctor 0x311e4f4 {id Long, dorm/x/y/furniture_id Int, no Contains}.`
- `RequestVisitOtherDorm commander_info (Contains) -> CommanderInfo::.ctor 0x3cc1fa8 {user_id Long, commander_emoji Int, commander_title String, dressed String, preset1..4 String Contains}.`
- `Friend/visit request: RequestVisitOtherDorm::Request 0x237b680, body f_userid (Long), URL RequestUrls static+0x1e0 = Friend/visit (urls_map.txt:59); live capture requests.log:213031 body {"f_userid":2184747}.`

### 3.3 车间参观（Vehicle/visit）

- `RequestVisitOtherVehicleRoom.SuccessJsonHandleData 0x237ce90: user_id Int Contains, user_name String Contains, can_maintain Bool Contains, vehicle_info Array Contains, gun_info/sangvis_info/squad_info/vehicle_component_info Object (no Contains), vehicle_maintain_num Int Contains, vehicle_maintain_refresh_time Int Contains, dorm_id Int Contains, notice Contains -> {notice String, is_view_notice Bool}.`
- `Vehicle::InitFriendVehicle 0x3b6b91c reads vehicle_info[] element: id Long; user_id Long Contains; vehicle_id Int Contains; life/ammo/mre/energy/energy_bak/exp/basic_effect/hp/armor/dodge/heavy_damage/light_damage/reload/atk_speed/precision/hit/crit/crit_dmg/H_armor_piercing/L_armor_piercing/def_break Int; skin Int Contains; locked_slots/unlocked_nodes/skill_id/component/common_component/crew String Contains; nested ids Int.`

### 3.4 点赞（Friend/praise）

- `DormUIController.RequestVisitPrise 0x2a3edc0: XLua hotfix thunk; C# fallback creates RequestNiceDorm(friend=currentVisitFriend); reads NO JSON keys.`
- `Friend/praise request: RequestNiceDorm::Request 0x2ea4374, body f_userid (Long), URL RequestUrls static+0x1f8 = Friend/praise (urls_map.txt:62).`
- `RequestNiceDorm.SuccessJsonHandleData 0x2ea4550: package Object Contains -> package.id Int -> Package::GetPackage/ToString -> this+0x48 String and this+0x40=true; today_praise_num Int Contains -> this+0x50.`
- `RequestVisitPriseHandle 0x2a3f560: reads NO JSON; consumes model fields [+0x40] Bool -> controller+0xf4, [+0x50] Int -> singleton+0x78, [+0x48] String -> DormLikeEffectController.SetText; then RefreshFriendUI.`

### 3.5 支援梯队成员与空槽

- `DeploymentTeamInfoController.GetFriendRealTimeInfo 0x2253dd4: reads NO JSON; sends RequestFriendTeams (Friend/teamGuns). RequestGetFriendRealTimeInfoHandle 0x2253eec: reads NO JSON; input JsonData unused; only UI + MissionInfo.friendLimitedTeamTime.`
- `DeploymentTeamInfoController.RefreshFriendTeamListCharacterInfoController 0x224ff3c: reads NO JSON; reads [controller+0xc8] (Friend stored by SetFriendTeam 0x224fb5c at 0x224fc08), Friend+0x60 selected GF.Battle.Team, Friend+0xd0 type (1=gun team/2=sangvis team), fallback [controller+0xd0] AllyTeam.get_gunUse().`
- `Support member data source: Friend/list (Data::SaveFriendInfo 0x21b7e88, Contains list; Friend::.ctor 0x3297084 f_userid Long) only fills Data+0x690 Dictionary<long,Friend>; members come from Friend/teamGuns gun_with_friend.guns_with_friend_available rows, attached as GF.Battle.Team to Friend+0x68 (group_id=1) / +0x70 (group_id=2) at 0x2b26658/0x2b26688 after user_id lookup 0x2b263a8.`
- `TeamLabelMemberEmpty: literal UGUIPrefabs/Friend/TeamLabelMemberEmpty (metadata usage 0x7f299d8, code cell 0x7a01490); loaded by DeploymentUIFriendItem.SetEnemptyIcon 0x251ec5c via ResManager.GetObjectByPath 0x3848894; callers InitAlly 0x251dd4c@0x251e5b8 (i>=AllyTeamCfg.allySangvisGuns.Count) and InitFriend 0x251fc04@0x25205f4 (9-slot loop, missing member). It is an empty-slot placeholder, not a whole-team error.`
- `RequestFriendTeams.SuccessJsonHandleData 0x2b2603c: borrow_team_today Int; gun_with_friend Object { guns_with_friend_available Array Contains, sangvis_with_friend_available Array Contains, friend_team_effect_arr Array Contains }; root fairy_with_friend_info Object Contains.`
- `guns_with_friend_available row: user_id Long (no Contains, dictionary key), group_id Int (no Contains; 1/2), plus GF.Battle.Gun::.ctor 0x2c3238c keys: id Long; gun_id/skin/location/position/pow/hit/dodge/rate/number/skill1/skill2 Int no Contains; user_id Long Contains; special_effect/soul_bond_time/can_click/team_id/life/ammo/mre/if_modification/favor/gun_exp Int Contains; soul_bond/is_locked/is_collect Bool Contains; equip1..4 Int guarded by Contains(equip1).`

### 3.6 支援梯队空成员真因

支援梯队成员列表不是读 `Friend/list` 行：`RefreshFriendTeamListCharacterInfoController 0x224ff3c` 只读 `controller+0xc8` 的 `Friend` 对象 → `Friend+0x60` 的 `GF.Battle.Team`。该 `Team` 只在 `RequestFriendTeams.SuccessJsonHandleData 0x2b2603c` 里由 `Friend/teamGuns` 的 `gun_with_friend.guns_with_friend_available` 行构建；每行必须先按 `user_id` 命中 `Data+0x690` 的 `Friend` 字典（`Friend/list` 的 `f_userid`，`0x2b263a8`），查不到则 `0x2b263b0` 直接跳过，`Team` 保持 0 人。随后 `DeploymentUIFriendItem.InitFriend 0x251fc04` 的 9 槽循环对空槽调用 `SetEnemptyIcon 0x251ec5c`，加载 `UGUIPrefabs/Friend/TeamLabelMemberEmpty`。该 Prefab 本身只是空槽占位（正常 <9 人队也会出现），9 格全空才说明 `Team.Count=0`。预设/友军走另一条：`InitAlly 0x251dd4c` 读 5061 `AllyTeamCfg.allySangvisGuns`，`guns` 为空则同样全空。移交原文的表述是「服务端当前把 `user_id=0` 的预设枪行放进 `guns_with_friend_available`（`handlers.py:22849`），这些行永远命不中 `Friend`，是可指出的空队来源」；撰写核对时该行号已漂移，当前实现已改为按好友 uid 生成（见下）。

**本轮代码核对（重要）：** 当前 `server/handlers.py` 已不是该引用所指的旧实现。`handlers.py:24330` 的注释明确写「旧实现把 5061 预设枪行（`user_id=0`）也塞进来，永远命中不了 `Friend`」，现在的 `_friend_team_guns_payload` 只遍历 `rows = _friends_load()` 中 `fuid` 非 0 的好友，并按 `group_id in (1,2)` 为每个好友生成 `_friend_team_gun_rows`（`handlers.py:24345-24380`）。`_friend_team_gun_rows` 在 `handlers.py:23141` 用 `src[:size]` + `_synthetic_friend_gun` 补到 `FRIEND_TEAM_SIZE=6`（`handlers.py:22952`）。因此：
- 上述「`user_id=0` 预设枪行」是**旧实现**的根因，不是当前代码仍在犯的错；契约文档引用的 `handlers.py:22849` 在当前文件里已漂移到无关代码（`handlers.py:22840-22860` 是物品恢复逻辑）。
- 当前代码在进程内确实给 99 个好友各生成 2 个 6 人队（本次 `friend_audit`：`teams=198 sizes=[6]`，`users=99`，`no user_id 0`）。
- 但实机 `r28_13` 仍只显示 5 名枪 + 1 锁定空位，说明**服务端 6 行 ≠ 客户端 6 个可见枪位**；差异在客户端渲染/槽位语义，不是「又出现了 user_id=0 空队」。这一点必须与「空队根因已修」分开写，不能混为一谈。

### 3.7 startMission 请求键

`startMission request 0x20973a4 support keys: ally_spots[] and mission_ally_spots[] rows {spot_id Int, ally_team_id Int}; ally_team_id from AllyTeam.get_allyTeamInfo 0x32ecf08 +0x14, spot_id from currentSpot+0x110+0x14; no friend_* key exists.`

- `startMission` 键：`["ally_spots[].spot_id","ally_spots[].ally_team_id","mission_ally_spots[].spot_id","mission_ally_spots[].ally_team_id"]`。
- r28 两次 `startMission` 的这两个数组都是 `[]`（`requests.log:214853`、`:215021`），实际友军走的是 `Mission/reinforceAllyTeam`（`:215045`），不是 `startMission` 的支援键。这是「2 队支援没有从开始界面进入战斗」的直接证据。

## 4 关卡规则

### 4.1 全局分布

数据源：`server/data/stc/5016.json`（3,986 行 × 95 列），列 `support_available` 的 0-based 索引为 39，类型 `i`（int），无空值。本次撰写用 `python -I` 重算，输出：

```text
total 3986 dist {0: 2454, 1: 1351, 2: 134, 3: 47}
```

| `support_available` | 关卡数 | 占比 |
|---:|---:|---:|
| 0 | 2,454 | 61.57% |
| 1 | 1,351 | 33.89% |
| 2 | 134 | 3.36% |
| 3 | 47 | 1.18% |
| **合计** | **3,986** | **100%** |

取值域只有 `{0,1,2,3}`，无负数、无空串、无缺列。

### 4.2 分类型

| 分类 | 行数 | 0 | 1 | 2 | 3 |
|---|---:|---:|---:|---:|---:|
| 普通关卡（`campaign >= 0`） | 259 | 85 | 40 | 134 | 0 |
| 活动关卡（`campaign < 0` 且 `!= -404`） | 1,825 | 1,115 | 663 | 0 | 47 |
| 灰域（`campaign = -404`） | 1,902 | 1,254 | 648 | 0 | 0 |
| **合计** | **3,986** | **2,454** | **1,351** | **134** | **47** |

本次 `python -I` 实测的输出与上表逐格一致：

```text
normal 259 {0: 85, 1: 40, 2: 134}
activity 1825 {0: 1115, 1: 663, 3: 47}
gray 1902 {0: 1254, 1: 648}
```

结构性观察（来自 `docs/_round17_support_missions.md` §3）：

- `support_available=2` 只出现在普通关卡（campaign 0–13），且是每章开头连续的 10 关（campaign 0 为 4 关）；活动与灰域均为 0。
- `support_available=3` 只出现在活动关卡，仅 3 个 campaign：`-10006`（8 关，id 11480–11487）、`-72`（19 关）、`-71`（20 关）。
- 普通关卡的 85 个 0 值 = 63 个 `if_emergency=2` 模拟作战（campaign 1–6，其中 campaign 6 占 45 关）+ campaign 14 的 22 关；模拟作战与第 14 章是普通关卡内不开放支援的两类。

### 4.3 2-6（`mission_id=20`）

| `mission_id` | campaign | sub | name | type | `support_available` |
|---:|---:|---:|---|---:|---:|
| 20 | 2 | 6 | mission-10000020 | 2 | **2** |

**结论：2-6 支持支援梯队，上限值 2。** 已按主键 20 精确命中并核对（本次 `python -I` 输出 `mission20 20 2 6 mission-10000020 2 2`；`docs/_round17_support_missions.md` §4 同值）。`handlers.py:16230` 的 `_mission_support_available(20)` 返回 2；进程内审计 `5016.support_available(20)==2` PASS。

### 4.4 不可用关数

`support_available=0` 的关卡共 **2,454** 关（占 3,986 的 61.57%）。这 2,454 关在服务端会被 `_mission_support_available` 判为 0，`_split_support_spots` 对支援落位整段丢弃（`handlers.py:16255-16299`），`mission_start` 返回 `support_info.reason='support_disabled'`；进程内审计 `support_available=0 ignores support placement` 与 `allyMysideSet rejects support on disabled mission` 均 PASS。

### 4.5 语义风险（必须写明）

- **0 = 不开放**有间接证据：`DeploymentTeamInfoController::FrashFriendTeamLabel 0x224b17c` 读 `+0x108`，`cbz` 为零时置灰（`docs/_round17_contracts.md` §8.2）。但 `GameData+0x3a8 → +0x28` 的对象身份未钉死，且 `MissionInfo+0x108` 另有 `friendLimitedTeamTime` 同偏移，所以「0=禁用」仍不是百分之百。
- **1/2/3 = 可上场支援队数量上限** 是**未证实**的：`FrashFriendTeamLabel` 只把该值当 0/非 0 的 bool 门，没有找到「用 1/2/3 与已选队伍数比较」的代码。服务端 `SUPPORT_LIMIT_STRICT=1` 默认按硬上限处理（`handlers.py:16223-16228`），这是**按需求推断**的实现，不是客户端反汇编确认的语义。若后续实机发现 1/2/3 只是标志位而非数量，`support_available=1` 的 1,351 关会被错误限成 1 队。此项列入未覆盖。

## 5 改动文件与 handler 列表

### 5.1 改动文件

| 文件 | 大小 / mtime | 角色 |
|---|---|---|
| `gfserver/server/handlers.py` | 1,333,910 B / 2026-11-04 18:10:05 | 好友、宿舍、车间、支援梯队、`support_available` 限流 |
| `gfserver/tools/friend_audit.py` | 31,761 B / 2026-11-04 18:08:51 | 进程内验收脚本（99 好友、名片、参观、点赞、电池、teamGuns、2-6 支援、friend_state 容错） |

**限制：** 本工作区不是 git 仓库（`cd D:/claude/gf/gfserver && git status` → `fatal: not a git repository (or any of the parent directories): .git`），无法提供 diff。以上文件清单来自移交，撰写时用 `stat` 核对了存在性与 mtime；具体逐行改动无法用版本控制复核。

### 5.2 handler 列表（43 条，逐条 `grep -c '@handler("...")'` 均为 1）

```text
Friend/list
Friend/usercard
Friend/visit
Friend/praise
Friend/dormGoaway
Friend/setCard
Friend/setDorm
Friend/setTeam
Friend/setIntro
Friend/setMedal
Friend/setMedalIsVisible
Friend/cosmetic
Friend/search
Friend/blackList
Friend/messageget
Friend/applylist
Friend/messagelist
Friend/randomList
Friend/teamAndPraisePrize
Friend/visitRandom
Friend/apply
Friend/add
Friend/delete
Friend/refuse
Friend/refuseall
Friend/comment
Friend/messageadd
Friend/messagedel
Friend/mallBuy
Friend/teamGuns
Vehicle/visit
Vehicle/visitInfo
Dorm/get_build_coin
Mission/startMission
Mission/combinationInfo
Mission/friendTeamAi
Mission/friendTeamMove
Mission/friendTeamTurn
Mission/reinforceFriendTeam
Mission/allyMysideSet
Mission/reinforceAllyTeam
Index/crashLog
Index/downloadSuccess
```

核对命令与结果：对上述每个路由执行 `grep -c "@handler(\"$r\")" server/handlers.py`，43 条全部输出 `1`。未发现重复注册或缺失。

## 6 评审问题与修复

```json
[]
```

本轮移交的代码评审 findings 为空，**没有**需要逐条列出的「评审问题 → 修复」记录。

需要区分：评审 findings 为空 ≠ 实机验收没有问题。独立复核在 §7.2 列出 6 条 mismatch（2 队支援、点赞 +10、电池=max_dorm、二次拒绝、重登持久化、无关键异常），这些是**实机证据层面的不一致**，不是代码评审条目；本报告不把它们塞进「评审问题」字段，而是原样保留在 §7.2 和 §8。

## 7 实机证据

### 7.1 移交的实机证据对象（原文）

```json
{
  "ok": false,
  "support": "2-6（mission_id=20）部署界面的「支援梯队 0/2」现在可以打开「友军选择」，且好友梯队已出现（白金/逝若时光/铝合金钢板，r28_07_support_list.png）；但队伍人数不符合要求：白金详情只有 5 名成员（螉式/司登MkII/加利尔/M1911/西蒙诺夫）+1 个锁定空位（r28_13_support_selected1.png），逝若时光只有 1 名，均非 6 人。选中白金后可在空指挥部部署 1 支支援梯队（格里芬，HP 1164，r28_14_after_confirm1.png），但未找到第二个可部署位置，未选满 2 队，2 队出击/移动/战斗未完成。Friend/teamGuns 200/175877B，logcat 已无 InvalidOperationException/KeyNotFoundException/InvalidCastException。support_available=0 的模拟作战 mission 1101（初级训练）部署界面无「支援梯队」标签、只显示锁图标（r28_27_sim_dialog.png，5016 中 1101.support_available=0），入口隐藏通过。",
  "card": "好友列表 99/100 正常（r28_08_friend_list.png）；点击「白金」后名片正常打开，显示名字、简介「我永远喜欢索米」、勋章 19/2/49、背景、队伍与妖精（r28_22_card.png），Friend/usercard 200/1893B，名片不再空白。观察：列表等级 143，名片左上显示 148，两者不一致，需确认是否为不同口径。",
  "dorm": "参观 Leticia 宿舍：Friend/visit 200/837B，但 DormController.LoadVisitor 仍抛 NullReferenceException（logcat_r28.txt 19:02:29，栈 DormController.Init/DoSwitchDormLoad），且客户端长时间停在 loading（r28_23_dorm_visit.png、r28_24_dorm_visit2.png、r28_25_dorm_visit3.png，超过 30s 未进入访客 UI）。点赞 +10（508）、电池=对方 max_dorm（506）、同日第二次拒绝均未能在实机执行；server/data/friend_state.json 不存在，道具 506 当前为 9999/9999。",
  "vehicle": "格纳库「参观 → 我的好友 → Leticia 参观车间」：Vehicle/visitInfo 200/253B、Vehicle/visit 200/489B；车间正常打开并显示「Leticia 的车间」及载具（r28_26_vehicle.png），logcat 无 InvariantOperationException/InvalidOperationException，车间项通过。",
  "restart": "本轮以 adb am force-stop + am start 重启客户端并进入登录/主界面（r28_00_login.png、r28_01_home.png）。但实机没有产生任何点赞/电池记录（server/data/friend_state.json 不存在），所以「重启后点赞/电池已用状态保持」无法验证；未修改模拟器日期，跨天恢复也未验证。",
  "logs": "服务端起停：stop_server.bat → start_server.bat，netstat 确认 127.0.0.1:80/443 LISTENING，pid 20784。requests.log 从第 214777 行起：Friend/list 200×11 (37705B)、Friend/teamGuns 200×2 (175877B)、Friend/usercard 200×1 (1893B)、Friend/visit 200×1 (837B)、Vehicle/visit 200×1 (489B)、Vehicle/visitInfo 200×1 (253B)、Mission/startMission 200×2 (933/937B)、Mission/abortMission 200×2、Mission/combinationInfo 200×5；相关路由全部 200 [handler]，本轮 0 条「未注册兜底」（docs/shots_r28/requests_r28.txt）。logcat_r28.txt：NullReferenceException 8 次（DormController.LoadVisitor 19:02:29 + Unity EventSystem）、InvalidCastException 0、InvalidOperationException 0、KeyNotFoundException 0、IndexOutOfRangeException 0。",
  "screenshots": [
    "docs/shots_r28/r28_00_login.png",
    "docs/shots_r28/r28_01_home.png",
    "docs/shots_r28/r28_08_friend_list.png",
    "docs/shots_r28/r28_22_card.png",
    "docs/shots_r28/r28_26_vehicle.png",
    "docs/shots_r28/r28_07_support_list.png",
    "docs/shots_r28/r28_13_support_selected1.png",
    "docs/shots_r28/r28_14_after_confirm1.png",
    "docs/shots_r28/r28_27_sim_dialog.png",
    "docs/shots_r28/r28_23_dorm_visit.png",
    "docs/shots_r28/r28_25_dorm_visit3.png"
  ],
  "failures": [
    "支援梯队人数不符合要求：白金队只有 5 人 + 1 锁定空位，逝若时光只有 1 人，均非 6 人；只部署了 1 支支援梯队，未选满 2 队，2 队出击/移动/战斗未完成。",
    "宿舍参观仍失败：DormController.LoadVisitor 仍抛 NullReferenceException（19:02:29），客户端长时间停在 loading，访客/点赞/电池 UI 未出现。",
    "点赞 +10（道具 508）、电池=对方 max_dorm（道具 506）、同日第二次点击被拒均未能在实机执行；且 506 当前已满 9999。",
    "重启后点赞/电池已用状态保持未验证（无 friend_state.json）；跨天恢复未验证（未修改模拟器日期）。"
  ]
}
```

### 7.2 独立复核对象（原文）

```json
{
  "verified": false,
  "confirmed": [
    "出击不崩（仅限已观测的清空空投）：requests.log:214851/214853 与 215019/215021 两次 Mission/startMission 均返回 200（resp 933B/937B），随后 Mission/endTurn、Mission/startTurn、Mission/teamMove 均 200；r28_03_turn.png/r28_09_deploy2.png 显示战斗与部署界面；logcat_r28.txt 只有 17:23(:146)、17:58(:534)、18:18(:1106) 三次 Start proc，18:18 之后同一 PID 21474 无重启。",
    "名片非空：r28_22_card.png 显示白金(202572) 等级148、签名“我永远喜欢索米”、3 枚勋章、5 人梯队和妖精；requests.log:215102 Friend/usercard f_userid=202572 resp=1893B；logcat_r28.txt:2567 的响应含 name=白金、card_id=428、homebg_id=349、intro=我永远喜欢索米；server/handlers.py:23381-23422 的 _friend_card_payload 返回 UserCard 全部根键。",
    "车间加载：r28_26_vehicle.png 显示“Leticia 的车间”、坦克与“互动奖励 10/10”；requests.log:215147 Vehicle/visitInfo 200(253B)、:215150 Vehicle/visit to_user_id=688710 200(489B)；logcat_r28.txt:17860 的响应用 user_name=Leticia、vehicle_info.id=806887101、vehicle_id=1、hp=450。",
    "无未注册兜底（仅限 r28 会话）：`awk 'NR>=33473 && NR<=33907' server/logs/server_stdout.log | grep -c '未注册兜底'` = 0；`awk 'NR>=214788 && NR<=215176' server/logs/requests.log | grep -c '未注册'` = 0；该段 129 条 200 中 100 条为 [handler]，其余是 heartbeat/passport/version/index/banner 等基础设施。",
    "支援梯队上限被渲染并记录为 2（仅此子事实）：r28_13_support_selected1.png 显示“支援梯队 0/2”；server/data/battle_state.json 记 support_limit=2、support_result={'limit':2,...}；server/handlers.py:16230-16241 从 5016.support_available 读取该值。"
  ],
  "mismatches": [
    "支援梯队可选 2 队：r28 没有选中/上场 2 支支援队的证据。两次 startMission 的 ally_spots 与 mission_ally_spots 都是 []（requests.log:214853、215021）；唯一的友军落位是 Mission/reinforceAllyTeam ally_team_id=20/spot_id=260（requests.log:215045），而 5061 表 id=20 是预设友军 ally_team-10000020（guns=86,87,88,89,90），_is_support_ally_id(20) 为假；battle_state.json 的 support_team_ids=[]、support_result.accepted=[]，说明该队按 5061 预设友军处理，未计入支援队。r28_14/r28_18 场上只有 1 支“格里芬”（×1164）。“可选 2 队”只在 tools/friend_audit.py:493-507 的进程内 check 'mission20 accepts 2 support teams' 中成立，不是 r28 实机。",
    "点赞 +10：r28 实机没有发生点赞。`grep -c 'Friend/praise' server/logs/requests.log` = 0（全文件）；logcat_r28.txt 只有 2 处 teamAndPraisePrize 列表请求，无 Friend/praise；server/data/friend_state.json 不存在。+10 只出现在进程内审计：server/content/player/l1.changes.log:5484-5486（13:01:31）与 :5754-5756（13:06:14）的“Friend/praise ... +10 道具 508”，由 tools/friend_audit.py 直调 handler 产生（检查项见 tools/friend_audit.py:299）。",
    "电池 = max_dorm：r28 实机没有好友电池收取。requests.log 中所有 Dorm/get_build_coin 的 v_user_id 都是 9900001（本人，如 :205494），没有 v_user_id=202572/688710 的请求；friend_state.json 不存在。且 19:02:26 的 Friend/visit(202572) 实机响应是 build_coin_flag=0、current_build_coin=0、max_dorm=8（logcat_r28.txt:4144），L1 道具 506=9999；按 server/handlers.py:23695-23697 满仓钳位后显示就是 0，与“电池=max_dorm”的字面断言不符（审计跑通过前先执行“friend_audit 设置道具 506=0”，l1.changes.log:5483；检查项见 tools/friend_audit.py:209、:346）。",
    "二次拒绝：r28 没有任何点赞或好友电池请求，因此没有“第二次请求被拒绝”的实机证据。reason=again 只出现在 l1.changes.log:5486（13:01:31）和 :5756（13:06:14）的 friend_audit 直调记录；对应代码在 server/handlers.py:23853-23854（rec.get(kind) → return 'again'），检查项见 tools/friend_audit.py:304。",
    "重登持久化：r28 只有 18:18 一次冷重启（logcat_r28.txt:1019 Force stopping、:1106 Start proc 21474；r28_00_login.png 18:18、r28_01_home.png 18:20），此前的 17:59-18:18 会话没有任何好友状态写入（l1.changes.log 在 17:56:13 至 18:25:23 之间无点赞/电池记录），之后也没有第二次重登（18:18 后无新的 Start proc/Force stopping）。server/data/friend_state.json 缺失，没有可核对的可变状态；只能证明静态 friends.json 在重登后继续下发 99 人（requests.log:214910 起 11 次 Friend/list resp=37705B，r28_08_friend_list.png 99/100）。",
    "无关键异常：客户端侧不成立。logcat_r28.txt 共 4 个 NullReferenceException：19:02:29.311 DormController.LoadVisitor（:5121/:5134，发生在 Friend/visit 202572 之后；之后到 19:30 都没有 LoadingScreenController:FadeOut/CommonLoadController:CloseLoad，画面停在加载屏，r28_23/24/25 三张 md5 同为 eea298524aafdc7d5c917518ab9ee5bd），以及 18:58:53（:1771/:1783）、19:30:42（:15358/:15370）、19:32:46（:19436/:19448）的 3 个 UnityEngine.EventSystems.BaseInputModule.get_input NRE。服务端侧本会话确无异常：`awk 'NR>=33473 && NR<=33907' server/logs/server_stdout.log | grep -c 'Traceback\\|Exception\\|ERROR'` = 0。"
  ],
  "notes": "未能复核/无法复核：1) server/data/friend_state.json 不存在（`ls` 报 No such file or directory），ask 指定的状态文件不可读，所有依赖它的状态类断言（点赞/电池/二次拒绝/重登）都没有实机落盘证据。2) r28 logcat 的 Unity 日志只覆盖 17:59 与 18:58-19:34（`grep Unity docs/shots_r28/logcat_r28.txt | awk '{print $2}' | cut -c1-5 | uniq -c` 输出 17:59 10 行、18:58 起才有），18:14-18:58（登录到支援选择/两次出击）没有 Unity 日志，所以该窗口的“无关键异常”是未覆盖而非已验证。3) 截图异常：r28_23_dorm_visit.png/r28_24_dorm_visit2.png/r28_25_dorm_visit3.png 是同一张 metro 加载屏（md5 eea298...），没有好友宿舍成功画面；r28_27_sim_dialog.png 实际是“选择梯队”界面。4) friends.json 复核通过：sha256=74748c387ea2d9f89a76c8c43db938f64377356a2b4d690b7ddeebd8f86b4941（与 docs/_round17_capture_notes.md:65 一致），99 行/99 唯一 uid/5 个 detail_known/max_dorm 2..14。5) r25 logcat 在 15:24:14 也有同一 DormController.LoadVisitor NRE（docs/shots_r25/logcat_r25.txt:15595/:15608），说明 r28 的 19:02 NRE 是旧问题复现。6) 点赞/电池/二次拒绝的正面结果来自 tools/friend_audit.py（进程内直调 handler）及 .tmp/r17_review 的运行，不是实机 HTTP 请求；requests_r28.txt 与 requests.log:214788-215176 的 r28 请求块内容一致（省略了 heartbeat/banner）。"
}
```

### 7.3 撰写时对移交证据的逐项核对

下表只列**本报告撰写时实际执行或实际查看**的项；未执行的项明确写「未复核」。

| 核对项 | 我执行的命令 / 读取 | 结果 |
|---|---|---|
| `friends.json` 99 行 / 唯一 uid / 5 详情 / max_dorm 2..14 | `sha256sum server/data/friends.json`；`python -I` 读 JSON 并统计 | 99 / 99 / 5 / 2..14；sha256 `74748c...4941`，与移交一致 |
| 5016 分布 2454/1351/134/47，合计 3986 | `python` 读 `server/data/stc/5016.json` 与 `_table_meta.json`，按列 39 统计 | `total 3986 dist {0: 2454, 1: 1351, 2: 134, 3: 47}`；分类型 259/1825/1902 与移交逐格一致 |
| `mission_id=20` = campaign 2 / sub 6 / type 2 / support 2 | 同一脚本按主键 20 取行 | `mission20 20 2 6 mission-10000020 2 2` |
| `mission_id=1101` = support 0 | 同一脚本按主键 1101 取行 | `1101 1101 1 1 mission-10001101 3 0` |
| 43 个 handler 均已注册 | 对 43 个路由逐个 `grep -c "@handler(\"$r\")" server/handlers.py` | 43 个全部为 `1` |
| r28 请求条数/字节数 | `grep -c "gw <route> " docs/shots_r28/requests_r28.txt` | `Friend/list=11`、`Friend/teamGuns=2`、`Friend/usercard=1`、`Friend/visit=1`、`Vehicle/visit=1`、`Vehicle/visitInfo=1`、`Mission/startMission=2`、`Mission/abortMission=2`、`Mission/combinationInfo=5`、`Friend/praise=0`、`Dorm/get_build_coin=0` |
| 未注册兜底 | `grep -c "未注册" docs/shots_r28/requests_r28.txt` | 0 |
| logcat 异常计数 | 对 5 个异常名 `grep -c` | NullReferenceException 8 **行**、InvalidCast 0、InvalidOperation 0、KeyNotFound 0、IndexOutOfRange 0 |
| NRE 实际事件数 | 读 `logcat_r28.txt:1771/:1783/:5121/:5134/:15358/:15370/:19436/:19448` | **4 个事件**（每个事件 I/E 各一行）：18:58:53、19:02:29、19:30:42、19:32:46；只有 19:02:29 是 `DormController.LoadVisitor`，另 3 个是 `BaseInputModule.get_input` |
| 宿舍卡加载 | `md5sum` 三张宿舍截图 | `r28_23/24/25` 均为 `eea298524aafdc7d5c917518ab9ee5bd`；查看 `r28_23` 确认是「模拟作战-融合演习中」的 metro 加载屏 |
| `r28_07` 是否显示好友队 | 查看 `r28_07_support_list.png` | **只显示 1 行「格里芬 / 指挥部直属部」，5 个头像 + 1 空槽；没有白金/逝若时光/铝合金钢板** |
| 好友队是否出现在别处 | 查看 `r28_12_support_cached.png` | 显示「格里芬」「白金 143」「逝若时光 138」「铝合金钢板 150」；白金行 5 枪 + 妖精，逝若时光行 1 个，铝合金钢板行 5 枪 + 妖精 |
| 支援详情人数 | 查看 `r28_13_support_selected1.png` | 右上「支援梯队 0/2」；5 名（螉式/司登 MkII/加利尔/M1911/西蒙诺夫）+ 1 个锁定空位；每名成员都标「已锁定」 |
| 部署后的场上单位 | 查看 `r28_14_after_confirm1.png` | 场上只有「格里芬 ×1164」1 支；没有第二支支援队 |
| 名片内容 | 查看 `r28_22_card.png` | 白金、签名「我永远喜欢索米」、勋章 19/2/49、5 名枪 + 装甲妖精 Lv71；左上角 148，列表页 143 |
| 车间 | 查看 `r28_26_vehicle.png` | 「Leticia 的车间」、坦克、「互动奖励 10/10」 |
| `r28_27` 是否为模拟作战界面 | 查看 `r28_27_sim_dialog.png` | **不是**；实际是「选择梯队」界面（5 个己方梯队 + 锁定槽 + 取消/确定），不能证明 mission 1101 的支援入口隐藏 |
| `friend_state.json` | `ls -la server/data/friend_state.json` | `No such file or directory` |
| 道具 506 | `python -I` 读 `server/content/player/l1.json` → `item_with_user_info` | `{"item_id": "506", "number": "9999", "last_recover_time": "0"}` |
| r28 重启 | `grep -n "Start proc\|Force stopping" docs/shots_r28/logcat_r28.txt` | 17:23:35/17:23:37、17:57:59/17:58:01、18:18:13/18:18:16 三次；18:18 之后同一 PID 21474 |
| r25 旧 NRE | `grep -n "DormController.LoadVisitor" docs/shots_r25/logcat_r25.txt` | 15:24:14（`:15595/:15608`），与 r28 同一问题 |

### 7.4 服务端请求与异常摘要

r28 请求块（`docs/shots_r28/requests_r28.txt`，从 `requests.log` 第 214777 行起）中，好友/支援相关请求全部 `200 [handler]`：

| 路由 | 次数 | 响应大小 | 备注 |
|---|---:|---|---|
| `Friend/list` | 11 | 37,705 B | 99 行静态好友 |
| `Friend/teamGuns` | 2 | 175,877 B | 6 人 × 2 队 × 99 好友的载荷 |
| `Friend/usercard` | 1 | 1,893 B | `f_userid=202572` |
| `Friend/visit` | 1 | 837 B | `f_userid=202572` |
| `Vehicle/visitInfo` | 1 | 253 B | `{}` |
| `Vehicle/visit` | 1 | 489 B | `to_user_id=688710` |
| `Mission/startMission` | 2 | 933 / 937 B | 两次 `ally_spots=[]`、`mission_ally_spots=[]` |
| `Mission/abortMission` | 2 | — | 两次终止 |
| `Mission/combinationInfo` | 5 | — | 部署前查询 |
| `Friend/praise` | 0 | — | 实机没有点赞 |
| `Dorm/get_build_coin` | 0（r28 块） | — | 实机没有电池收取 |

服务端本会话异常：`awk 'NR>=33473 && NR<=33907' server/logs/server_stdout.log | grep -c 'Traceback\|Exception\|ERROR'` = 0（独立复核执行）；本轮 0 条未注册兜底。

### 7.5 本次撰写时实跑的进程内审计

命令（工作目录 `D:/claude/gf/gfserver`）：

```bash
python tools/friend_audit.py > .tmp/friend_audit_r17_write.txt 2>&1
echo $?
```

输出：`EXIT=0`，末行 `68 passed, 0 failed`。关键 PASS（原文摘录）：

```text
PASS  friend count == 99                                       got 99
PASS  usercard has all UserCard keys                           missing=[]
PASS  usercard known friend non-empty                          name=白金 teams=10 medals=3
PASS  visit furniture non-empty                                rows=14
PASS  visit build_coin_flag == max_dorm                        flag=8 max_dorm=8
PASS  praise rewards +10 item 508                              0 -> 10
PASS  praise second same-day rejected                          again
PASS  battery amount == friend max_dorm                        build_coin=8 max_dorm=8
PASS  battery at 9999 returns cap without consuming            reason=cap flags=False total=1
PASS  teamGuns every gun team has 6 members                    teams=198 sizes=[6]
PASS  teamGuns gives every friend 2 teams of 6                 teams=198 users=99
PASS  5016.support_available(20) == 2                          got 2
PASS  mission20 accepts 2 support teams                        rows=2 info={'limit': 2, 'accepted': [202572, 2218812], 'dropped': [], 'ok': True, 'reason': ''}
PASS  mission20 3rd support team reported as dropped           rows=2 info={'limit': 2, 'accepted': [202572, 2218812], 'dropped': [2495412], 'ok': False, 'reason': 'support_limit'}
PASS  reinforceAllyTeam obeys support limit                    support_limit
```

审计前后文件 mtime 未变化（`battle_state.json` 19:33:07、`l1.json` 18:58:45、`friends.json` 12:21:24），`friend_state.json` 仍不存在；与 `tools/friend_audit.py` 头部注释「全程内存，跑完 restore，不写任何玩家存档/运行时文件」一致。**但这是进程内直调 handler，不是 HTTP，也不是实机。**

### 7.6 移交叙述与可核对事实的矛盾/更正

| # | 移交叙述 | 实际核对 | 处理 |
|---|---|---|---|
| 1 | 「好友梯队已出现（白金/逝若时光/铝合金钢板，`r28_07_support_list.png`）」 | `r28_07_support_list.png` 只有「格里芬 / 指挥部直属部」1 行，5 头像 + 1 空槽；三个好友名出现在 `r28_12_support_cached.png` | 本报告把截图引用更正为 `r28_12_support_cached.png`；不改写 JSON 原文，但结论以实际截图为准 |
| 2 | 「`support_available=0` 的 mission 1101 部署界面无「支援梯队」标签……（`r28_27_sim_dialog.png`），入口隐藏通过」 | `r28_27_sim_dialog.png` 实际是「选择梯队」界面；没有 mission 1101 的部署界面截图，也没有 `Mission/startMission mission_id=1101` 的请求 | 入口隐藏在实机**未验证**；只能保留 5016 数据结论（1101.support_available=0） |
| 3 | 「选中白金后可在空指挥部部署 1 支支援梯队（格里芬，HP 1164）」 | 场上单位名是「格里芬」，且 `reinforceAllyTeam ally_team_id=20` 对应 5061 预设 `ally_team-10000020`；`battle_state.support_team_ids=[]` | 「白金被部署」不成立；实际部署的是预设格里芬，未计入好友支援 |
| 4 | 「logcat 已无 InvalidOperationException/KeyNotFoundException/InvalidCastException」「NullReferenceException 8 次」 | 三类异常确为 0；NRE 是 **4 个事件 / 8 行**（1 个 DormController + 3 个 EventSystem），不是 8 个独立事件 | 结论表按 4 个事件写；「无关键异常」不成立 |
| 5 | 「`InvariantOperationException`」（vehicle 字段） | 日志中没有这个异常名；实际检查的是 `InvalidOperationException`，计数 0 | 视为笔误；结论不变 |
| 6 | 「服务端当前把 `user_id=0` 的预设枪行放进 `guns_with_friend_available`（`handlers.py:22849`）」 | 当前 `handlers.py:22849` 已是物品恢复逻辑；当前实现 `handlers.py:24330-24380` 明确写这是旧实现，并已改为按好友 uid 生成 | 作为「旧实现根因」保留，不作为当前代码缺陷；引用行号已漂移 |

## 8 未覆盖项

以下项目**没有**在本轮达成或没有可核对证据，不能写成已通过：

1. **2 支好友支援队同时上场**：没有第二次支援落位；`startMission` 的 `ally_spots`/`mission_ally_spots` 都是 `[]`；`battle_state.support_team_ids=[]`。只有进程内审计的 2 队 accepted，不是实机。
2. **支援队「6 人」口径**：白金 5 枪 + 1 锁定槽、逝若时光 1 人；「6 人」到底指 5 枪 + 1 妖精还是 6 枪未确认。名片显示 5 枪 + 1 妖精，支持详情第 6 槽锁定；该槽的语义（妖精槽还是空枪位）没有在客户端代码里钉死。
3. **选中好友队后真正部署**：实机部署的是 5061 预设「格里芬」，不是白金；好友支援 id 在 `startMission`/`reinforceAllyTeam` 里的客户端写法没有抓到正例。
4. **`support_available` 的 1/2/3 语义**：服务端按「数量上限」硬限制；客户端反汇编只确认 0/非 0 的置灰门，未找到 1/2/3 与已选队数比较的代码（`docs/_round17_contracts.md` §8.2）。若语义是标志位，1,351 个 `=1` 的关会被错误限制为 1 队。
5. **宿舍参观成功路径**：`DormController.LoadVisitor` NRE 未解决；访客 UI、点赞按钮、电池按钮都没有在 r28 出现。NRE 的具体空对象没有定位（服务端响应齐键，但客户端仍炸）。
6. **点赞实机**：全量 `requests.log` 中 `Friend/praise` = 0；+10、同日第二次 `again`、每日 10 次上限都只有进程内证据。
7. **电池实机**：没有好友 `v_user_id` 的 `Dorm/get_build_coin`；`=max_dorm`、第二次 `again`、9999 时 `cap` 都只有进程内证据。当前 506=9999，必须先降耗才能观察正向值。
8. **重登持久化**：`friend_state.json` 不存在；18:18 冷重启前没有任何好友状态写入，重启后也没有第二次重登；「已用状态保持」无法验证。
9. **跨天恢复**：没有修改模拟器日期；北京日切后的 `praise`/`battery` 重置没有实测。
10. **`support_available=0` 的入口隐藏**：没有 mission 1101 的部署界面截图；`r28_27` 是「选择梯队」，不能作证。
11. **2 队出击/移动/战斗**：两次 `startMission` 后只有 1 支格里芬的 `teamMove`（`260→261`）；没有第二支支援队的移动、战斗、结算。
12. **logcat 覆盖空窗**：Unity 日志只覆盖 17:59 与 18:58–19:34；18:14–18:58（登录到支援选择/两次出击）没有 Unity 日志。因此「该窗口无异常」是未覆盖，不是已验证。
13. **名片等级 143 vs 148**：服务端两处 `lv` 都是 143，名片 UI 的 148 来源未定位；不能写成「服务端两个口径」。
14. **截图真实性/标注**：`r28_23/24/25` 三张 md5 相同且是模拟作战加载屏；`r28_27` 标注为 `sim_dialog` 但内容是「选择梯队」。这些截图不能作为「宿舍参观成功」或「1101 入口隐藏」的证据。
15. **代码 diff**：工作区不是 git 仓库，无法核对「只改了这两个文件」或逐行 diff；文件清单来自移交。
16. **HTTP 层与进程内的差异**：`friend_audit` 直调 handler，绕过了路由、JSON 编解码、客户端解析；它通过不等于实机通过。
17. **服务端全量日志**：独立复核只统计了 `server_stdout.log:33473-33907` 与 `requests.log:214788-215176`；没有对整份日志做全量异常扫描。
18. **`Friend/list` 的 99 行是否全部被客户端接受**：列表显示 99/100，但没有逐行点开验证每个好友的 `Friend::.ctor` 都不炸；只有白金一个名片样本。

## 截图清理

- 清理对象：`gfserver/docs/shots_r25/` 下所有 PNG。
- 清理前：122 个 PNG。
- 保留：`logcat_r25.txt`（2,765,642 B）、`requests_r25.txt`（16,486 B）、`friend_audit_out.txt`（30,532 B）。
- 清理命令：`find docs/shots_r25 -maxdepth 1 -type f -iname '*.png' -delete`。
- 清理后：`find docs/shots_r25 -maxdepth 1 -iname '*.png' | wc -l` = 0；非 PNG 文件仍在。

**截图已清理。**

---

## 补充复核（2026-11-04 20:19–20:45，主控会话）

本节由主控在报告交付后追加，记录对遗留项的独立复测与现场变更。

### A. 宿舍参观 NRE 复测（4 次，全部复现）

| # | 时间 | 好友 | 载荷变化 | Friend/visit 响应 | 结果 |
|---|---|---|---|---|---|
| 1 | 20:23 | 394460 | 原样 | 813 B | `DormController.LoadVisitor` NRE（20:23:13.287） |
| 2 | 20:29 | 202572 | `adjutant_list=[]` | 797 B | 同一 NRE（20:29:50.988） |
| 3 | 20:38 | 202572 | 506 清零 → `build_coin_flag=8` | 813 B | 同一 NRE（20:38:06.900） |
| 4 | 20:45 | — | 走宿舍「参观」入口（先 dormInfo） | — | 「我的好友」页签为空，未发起 visit |

结论：**空副官列表、电池非零都不能消除 NRE**，失败点在 `LoadVisitor` 内与 `adjutant_list` 数量无关的对象上；本轮未定位到具体字段（`DormConfigData` 实例字段偏移的静态读法未成功：`adrp` 页 + 偏移读出的不是类指针）。宿舍参观、点赞、好友电池因此仍**未通过实机验收**。

### B. 新发现：宿舍「参观 → 我的好友」为空

从宿舍界面点「参观」，切到「我的好友」页签后列表空白（0 条），没有发出任何 `Friend/visit`。原报告未覆盖此入口。

### C. 现场改动与还原

- 为复测电池，曾把 `l1.item_with_user_info` 的 `item_id=506` 从 9999 改为 0；复测后已**还原为 9999**。
- 期间为压缩体积对 `server/content/player/l1.json` 做过一次 JSON 往返重写（紧凑分隔符，内容等价，2,530,638 → 2,374,324 B）。
- `handlers.py` 的 `adjutant_list` 一行曾临时改空，已还原为 `_friend_adjutant_rows(fr)`。

### D. 门槛复跑

- `python -m py_compile server/handlers.py` → 0。
- `GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py 9900001` → **92 passed, 0 failed**。
- `python tools/friend_audit.py` → **68 passed, 0 failed**。

### E. 截图清理（本轮全量）

- `find docs/shots_* -name '*.png' -delete`：删除 r16_g4_retest2(115)、r16_g5(12)、r17_g5(54)、r26(39)、r27(33)、r28(28)、r29(29) 共 310 张 PNG。
- 保留：r25/r28/r29 的 `logcat_*.txt`、`requests_*.txt`、`friend_audit_out.txt`、`lg*.txt`。
- 复核：各 `docs/shots_r*` 目录 PNG 计数全为 0。

### F. 截流原始样本位置更正

报告 §0.1 写的 `docs/_round17_pc_friend_raw/` 与 `docs/_round17_*.md` 实际在仓库父级 `D:/claude/gf/docs/`（不在 `gfserver/docs/`）。已核实存在：`friend_list_raw_response.json`(64,146 B)、`friend_detail_raw_202572.json`(5,646 B)、`friend_detail_raw_3222776.json`(6,686 B)、`friend_list_extracted.json`(103,613 B)、`self_profile_l1.json`，以及 `_round17_contracts.md`、`_round17_support_missions.md`、`_round17_capture_notes.md`。
