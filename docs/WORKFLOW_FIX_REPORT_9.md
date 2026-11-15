# 第 9 轮修复与实机验收报告（总报告）

> 生成：2026-10-30 20:0x（UTC+8）　角色：报告员
> 范围：PLAN_9 的全部 11 个验收条目（1 融合演习、2 电池、3 活动关卡、4 剧情立绘、5 活动图标、6 图鉴、7 皮肤、8.1/8.2/8.3 灰域、9 回归冒烟）。
> 纪律：本报告只写 `docs/`，不改代码/资源；未使用 adb、未启动 MuMu、未改宿主时间、未出网。第 3 节的全部门槛为本轮亲自执行；第 2 节的实机行为来自各验收组留在 `docs/shots_r14/`、`server/logs/`、L1 的记录（材料给定，逐条标注），不是本轮亲跑。两者不混写。

代码快照（本节所有行号以此为准）：

| 文件 | 大小/SHA-1 | 最后修改 |
|---|---|---|
| `server/handlers.py` | 1,156,966 B / `16e2c1b4c20e8a9f4056d31cf5532870fe8df0d8` | 2026-10-30 14:43 |
| `server/daily_data.py` | 86,432 B / `d876c443547a2a7b16ba22c8b1e5952828cf64f2` | 2026-10-30 14:43 |
| `server/gfserver.py` | 64,343 B / `817a04206513a1a21830a6af3543cc59f99e8248` | 2026-10-30 14:43 |
| `tools/verify_plan2.py` | 245,608 B / `b124c1508e77f54fbdcf352e3bc52b9bba20bf34` | 2026-10-28 19:27 |
| `server/data/cdn/ResConfigLocal` | 3,443,574 B / `94a30b8d1487ef522fbf07247bab7f738ed85014` | 2026-10-30 15:08（resVison 190223） |

---

## 0. 结论摘要

| # | 条目 | 结论 | 最后实机 | 一句话依据 |
|---|---|---|---|---|
| 1 | 融合演习 | **通过** | 2026-10-28 | 三卡名称/图标/持有量与图二口径一致；出击扣 3 点、结算发奖、二选一持久化全部闭环（`round1_i1_1/2/3/5/6/7/8.png`）。带 4 个未闭环注记（§2.1）。 |
| 2 | 侧边栏电池 | **通过** | 2026-10-28 | 侧边栏电池角标显示整数 **19**；领取 19 后 506 到 9999、角标消失、容器留 861/880（`round1_i2_1..5.png`）。 |
| 3 | 活动关卡 | **失败** | 2026-10-30 | 11889 部署场景地图纯黑 + `CheckAnim` NRE；11925/11983 停在加载画面；11890 从未发出 `Mission/startMission`。返修后未复测（§2.3）。 |
| 4 | 剧情立绘 | **通过**（样本内，有反证未复验） | 2026-10-30 | 格琳娜立绘正常彩色（`round3_i4_01.png`）、虚粒子对场景正常；但返修记录另有「奇点」纯黑剪影 + `CanEffectType2Continue` NRE，属同一资源链，未复验（§2.4）。 |
| 5 | 活动左下角图标白框 | **通过** | 2026-10-30 | 溯源回归/孤立丛林/卷积核/虚粒子对/零态潮汐五个入口左下角均为彩色活动图标，无白框（`round3_i5_02.png` 等）。 |
| 6 | 图鉴新人形 | **失败** | 2026-10-30 | M887(424)/93R(419) 编号显示 **999**、大立绘空白、背景缺失；Hi-Point C9(421) 纯黑剪影；对照 402 正常（`round3_i6_01/03/04/05/02.png`）。清单已补资产行，未复测。 |
| 7 | 皮肤获取渠道 | **失败**（黑卡 7-A 通过；商城 7-B 失败） | 2026-10-30 | 黑卡兑换 8504 成功（`round3_i7_14.png`，item54 150→120）；商城购买成功、`Dorm/skinToGun` 200 且 L1 已解锁，但客户端白屏 + 两处 NRE（`round3_i7_30/31.png`）。 |
| 8.1 | 灰域四难度入口/地图 | **通过**（有非致命 NRE） | 2026-10-28 | 四难度积分 2490/3735/4980/4980、等级 65/90/110/110 与 5212/地图生成一致；四张图 map_id 79/37/35/129（`round_i8.1_15_diffsel.png` 等）。logcat 有 `DailyExploreBattleWindow.OpenBattleWindow` NRE，不满足「零异常」。 |
| 8.2 | 灰域事件/战斗/积分/掉落 | **阻塞** | 2026-10-30 | 战斗→点数→首通→档位奖励闭环通过（10736 180→240，`round3_i8.2_04.png`）；事件 buff 点不开、全程 0 次 `Daily/eventOption`，无法验证技能生效（`round3_i8.2_05.png`）。 |
| 8.3 | 灰域计划/装甲/重置 | **未覆盖** | 2026-10-28 | 计划模式、3 周重置（`GF_CLIENT_NOW`）、战地记录通过；**装甲突击与 `Mission/simu` 扫荡从未进入**，不能判通过。 |
| 9 | 回归冒烟 | **通过**（2026-10-28 基线；当前 HEAD 未复跑） | 2026-10-28 | 主界面/宿舍/商城/编成/普通关卡/夜战各开一次均正常（`round_i9_1..6.png`）；商城有客户端侧 `MallGoodController.UpdateGoodUI` NRE，非服务端阻断。 |

统计：**通过 6、失败 3、阻塞 1、未覆盖 1**（共 11 项）。

---

## 1. 环境与时间线

### 1.1 当前环境（本轮亲验）

| 项 | 实测值 | 命令/来源 |
|---|---|---|
| 服务端进程 | PID **21608**，CreationDate `2026/10/30 18:38:00`，命令行 `"…Python314\python.exe" gfserver.py` | `powershell Get-CimInstance Win32_Process` |
| 端口 | `127.0.0.1:80`、`127.0.0.1:443` 均 LISTENING，OwningProcess=21608 | `netstat -ano` |
| 服务端模式 | 灰域开启（`Daily/index` 响应 3073→3085 B，非 177 B 降级壳） | `requests.log:197186-197394` |
| data_version | `09a856a5dbbcd78401caca290759b44c`，`client_version=30600`，`ab_version=190110` | `curl http://127.0.0.1/index.php/1000Index/version` |
| STC 包 | `stc_package.zip` 6,458,754 B，SHA-1 `a19b8282c3c47d4f5d1603275f31037cae181294`，与 `stc_version.json.zip_size` 一致 | `sha1sum` + `cat stc_version.json` |
| 清单 | resVison **190223**，6321 entries，99039 pathKeys，collisions=0 | `python tools/manifest_diff.py --inspect server/data/cdn/ResConfigLocal` |
| 设备 | 全部实机记录使用 `127.0.0.1:16384`（MuMu，Android 15，包 `com.sunborn.girlsfrontline.cn`） | 材料给定；本轮未连 adb |

### 1.2 时间线（重要：材料跨了 3 个日期，不能当成同一次会话）

| 日期 | 发生的事 | 代码/服务端 |
|---|---|---|
| 2026-10-28 | 融合演习(1)、电池(2)、灰域 8.1/8.3、回归冒烟(9) 实机 | 融合返修后代码；服务端 PID 23328（19:26 启动），日志 `r14h_stdout.log`（mtime 10-28 22:57） |
| 2026-10-29 | 灰域 plan 全选/连通性修复；清单 r15（190222） | `daily_data.validate_plan` 重写；`ResConfigLocal` 09:06/22:23 备份 |
| 2026-10-30 14:44 | 活动关卡(3)/剧情立绘(4)/图标(5)/图鉴(6)/皮肤(7) 实机 | PID 22480，`handlers.py` mtime 14:43 |
| 2026-10-30 18:38 | 灰域 8.2 实机（GF_DAILY=1） | PID 21608，日志 `r14_daily_stdout.log`（19:57 仍活跃） |

因此：材料里「PID 23328 / handlers 19:23」是 **10-28** 的融合验收环境；「PID 22480 / 14:44」是 **10-30** 的 3–7 项环境；当前监听是 **PID 21608 / 18:38**（10-30 灰域）。三者不是同一次运行，报告按各自日期归档。融合/电池/8.1/8.3/冒烟在 10-30 的后续改动（skinToGun、spot_trans_buiding、vehicle 键归一、清单 190223）之后**没有重新实机**，这是本轮最大的证据时效缺口（§4 U18）。

---

## 2. 逐项验收

> 标记说明：**【实机材料】** = 验收组留下的截图/logcat/requests.log/L1 记录；**【本轮亲验】** = 本次报告员执行；**【实现材料】** = 服务端/资源/返修代理的实现记录。所有截图均已确认文件存在（`docs/shots_r14/` 共 2513 个 PNG）。

### 2.1 第 1 项 融合演习 —— 通过

**实机证据【实机材料】（2026-10-28，PID 23328）**

| 检查点 | 画面观察（截图） | 结论 |
|---|---|---|
| 顶栏势能 | `round1_i1_1.png`：右上「基础势能 12 / 超导势能 80」 | 通过 |
| 卡 1 | 同名截图：防卫构思集训，突击成长存储碟 **×10**，当前持有 **25105**，出击按钮 ⚡**3** | 通过 |
| 卡 2 | 开发调节操练，开发培养皿 **×6**，持有 **14597**，⚡3 | 通过 |
| 卡 3 | 解密算法练习，奖励选择「初级训练密钥 70 / 当前持有 50122」与「高级训练密钥 70 / 49711」，⚡3 | 通过 |
| 卡 1 结算 | `round1_i1_2.png`「获得材料 突击成长存储碟×10」；L1 400001 25105→25115、item603 12→9 | 通过 |
| 卡 2 结算 | `round1_i1_6.png`「获得材料 开发培养皿×6」；514 14597→14603 | 通过 |
| 二选一 | `round1_i1_3.png` 高亮从左侧切到右侧、标题变「高级训练密钥」；重进面板 `round1_i1_7.png` 仍保持选择（从服务端重载） | 通过 |
| 卡 3 结算 | `round1_i1_5.png`「获得材料 高级训练密钥×70」；516 49711→49781，515 保持 50122（未误发） | 通过 |
| 最终面板 | `round1_i1_8.png` 基础势能 3 / 超导 80，持有 25115/14603/50122/49781，与 L1 逐项一致 | 通过 |
| 请求 | `Sangvis/duplicateBattlefinish` 200、`Sangvis/duplicateAward` 200（`r14h_stdout.log:81-104`） | 通过 |

**代码/表证据【本轮亲验 + 实现材料】**

- `server/handlers.py:9082-9110`：ctype1 `{"reward_type":2,"reward_id":400001,"reward_num":10}`；ctype2 `{"reward_type":1,"reward_id":514,"reward_num":6}`；ctype3 `515×70 + 516×70`；三行 `item_cost` 均为 `"603:3"`（9090/9098/9107）。
- 表归属（本轮实读 `port/out/stc/tables2`）：`5000.json` 有 514/515/516、**无 400001**；`5087.json` 有 **400001**、无 514。即「道具查 5000、礼物查 5087」的类型/ID 正确（`GetItemIcon` 的 reward_type 1/2 分支）。
- `server/handlers.py:9123` `SANGVIS_BP_CAP=6`；`:9129` `SANGVIS_BP_COST_DEFAULT=3`；`:9150` `_sangvis_bp_recover`；`:9209` `_sangvis_bp_pay`；`:9233` `_sangvis_bp_cost`（优先请求 `costbp`，否则取该 ctype 行 item_cost 第二段）。
- `server/handlers.py:9316` `duplicateAward` 只记录选择（ctype1/2 仅 key=0、ctype3 允许 0/1）；`:9360` `duplicateBattlefinish` 回 `get_reward_type/id/num`，不回 `surpluseBattleNum`。
- L1 当前（本轮只读）：item603=**6**、item10603=**80**、400001 类礼物与 514/515/516 均在 `gift_with_user_info`/`item_with_user_info`。

**未闭环（不影响本条判通过，但必须记录）**
1. 奖励数量 10/6/70 仍只有 PLAN_9 的 PC 截图口径；5000/5087/5209 无 duplicate 奖励表，表侧不可复核。
2. `surpluseBattleNum` 已确认**不是**响应键；客户端本地扣减量来自 `[GameData+0xB8+0xAA8]+0x64`，该对象/字段来源未定位（FUSION 契约 §2.3/§6.4）。
3. `duplicateAward`「只记录选择、结算发奖」的产品口径由客户端「只写 +0x98」支持，但官方无样本；实机表现为重进面板仍保持选择，符合该口径。
4. **文档漂移**：`FUSION_BATTERY_CONTRACT.md:588` 仍写「`item_cost` 保持 `"0:0"`」，与当前已实机验证的 `"603:3"` 相反；契约 owner 未同步（§4 U13）。

### 2.2 第 2 项 侧边栏电池 —— 通过

**实机证据【实机材料】（2026-10-28 20:09–20:13）**

| 检查点 | 画面观察（截图） | 结论 |
|---|---|---|
| 收取前侧边栏 | `round1_i2_1.png`（本轮已亲看）：主界面左侧电池图标右上角橙色角标 **19**，不是 1、不是空 | 通过 |
| 宿舍电容 | `round1_i2_2.png`：电容容量 **19/880**；规则文案「每日10:00-14:00和18:00-01:00…」 | 通过 |
| 领取 | `round1_i2_3.png`：「已领取【电池】*19，电池存储已达上限，剩余电池将留在电容中。」`Dorm/get_build_coin` 200 | 通过 |
| 收取后侧边栏 | `round1_i2_4.png`：电池图标角标消失（归零）；`round1_i2_5.png` 电容 **861/880** | 通过 |
| 红点 | 对图标区 (0..220,60..300) 红像素扫描：收取前后均 0；宿舍按钮区两次均 5（按钮自身渐变），无新增红点 | 通过 |
| L1 | 506 9980→**9999**，容器 880→861，`_bc_collectible=0` | 通过 |

**代码证据【本轮亲验】**

- `server/handlers.py:610-621` `_bc_collectible`：`max(0, min(容器余量, 9999 - 506持有))`，注释明确「build_coin_flag 不是布尔而是 int」。
- `server/handlers.py:978-989`：`Friend/dormInfo` 回 `build_coin_flag: collectible`（int）、`current_build_coin: str(collectible)`。
- `server/handlers.py:3580`：`Index/home` 回 `build_coin_flag: _bc_collectible(d, _dorm_current_room(d))`。
- 口径差异（契约允许）：`Dorm/get_build_coin` 的 `remain_coin` 仍是 paid 余量口径（容器余量保留），未改成 collectible；本条验收只看侧边栏/宿舍数字，二者一致。

### 2.3 第 3 项 活动关卡进入/黑屏/终止作战 —— 失败

**实机证据【实机材料】（2026-10-30，PID 22480）**

| 场景 | 画面观察（截图） | 判定 |
|---|---|---|
| 溯源回归 EP15.7『杀出重围』(mission 11889, `OPS20_Y`) | `round3_i3_10.png`（本轮已亲看）：进入 Deployment 后地图区**纯黑**，只有灰色 × 纹理，无可部署格；顶部「已部署梯队 4/4」、右下「开始作战」、左下「剩余 -- / 已消灭 --」、回合 00 | 失败 |
| 同上 4 秒后 | `round3_i3_11.png` 与 `round3_i3_10.png` 像素一致，未自行恢复 | 失败 |
| 同上点开始作战 | `round3_i3_13.png` 弹「必须至少部署一支小队！」 | 失败 |
| logcat | 15:41:15.396 `OnLevelLoaded→CreateMap→CreateSpots→DeploymentSpotController.CheckBuild→DeploymentBuildingController.Init→CheckDefender→CheckCodePercent→CheckAnim NullReferenceException` | 失败 |
| 虚粒子对 EP15.8『揭幕式』(11925) | 16:01:12 进入后停在加载画面，最后一条日志 16:01:22 `异步获取对象UGUIPrefabs/LoadingScreen/Cutscenes/metro.1/2`，16:04 仍同画面（`round3_i3_22/23/24/25.png`） | 失败 |
| 零态潮汐 EP15.9『梦的尽头』(11983) | 16:34:39 进入，日志停在 16:34:46，16:35 仍加载（`round3_i3_30/31.png`） | 失败 |
| 剧情点 | 溯源回归『奇点』11916、虚粒子对 11944/11945 对白正常（`round3_i3_05/06.png`、`round3_i4_02.png`） | 剧情可进 |
| 终止作战 | 只在关卡内（部署界面）出现；关卡外未出现 | 观察项 |
| 崩溃文件 | `server/logs/crashlog.txt` 尾 2026-10-30 16:32:11 `Desired shader compiler platform 5 is not available in shader blob`，context `实例化MissionPanelTitle / SpecialOPSPanel` | 失败链 |

**代码/表/日志证据**

- 表（本轮实读 `5016.json`）：11889 `map_res_name=OPS20_Y`、11890 `OPS62_Y`、11925 `Chapter11_Y`、11983 `OPS315_Y`、`special_type` 11983=1，其余 0；均 `costbp=0/turn_limit=0`。
- 11890 的 `requests.log` 只有 6 次 `Mission/combinationInfo`，**从未发出 `Mission/startMission`**（材料），因此服务端根本没机会下发 `building_info`；黑屏发生在客户端部署场景创建阶段。
- 服务端数据并非缺失（材料）：`_mission_special_type(11890)=0`、`map_buildings.json[11890]` 11 条、`_spot_act_rows(11890)` 58 行，与正常加载的 10841（12 条/71 行）同形。
- 现有实现（本轮核对）：
  - `handlers.py:14969` `BUILDING_INFO_DEFAULT_MAPS=("OPS20_Y",)`；`:14989` `_building_info_enabled`；`:15012` `_mission_buildings`。
  - `handlers.py:15949` `_static_ally_spots`（5002 `ally_team_id` 补静态友军）；`:19055` 并入 `mission_ally_spots`。
  - `handlers.py:19066` `stype == 9` 独立空点位分支；`:19223` `spot_trans_buiding` 为 JSON 字符串（`json.dumps`）。
  - `handlers.py:20445` 妖精技能响应同口径字符串。
  - `server/daily_data.py:1747-1753`（resetMap）注释记录 10-29 实机 `round2_i8.2_46` 的夜战/昼战问题。
- 返修记录【实现材料】：`spot_trans_buiding` 改字符串（客户端 `JsonMapper.ToObject(value.ToString())`，传对象必报 `Invalid character 'J'`）；`building_info` 默认改为全开（`GF_BUILDING_INFO=0` 可关）；`vehicle_with_user_info` 键归一（当前 L1 键 `72/3643`，已迁移）；`map_buildings` 2046 个 building_id 全部存在于客户端 5015。
- 资源侧【实现材料】：140 个地图包全部补 `_N`（`tools/fix_map_sprites.py` 60 个 + `tools/add_map_n_alias.py` 80 个）；r15 又给 82 条 `_N`/`_S` 补大写 pathKey（`tools/apply_map_alias_case_r15.py`），manifests 190222→190223。

**结论：失败（截至 2026-10-30 15:41–16:35 的最后实机）。** 返修（字符串化、建筑全开、友军、载具键、大写别名）在此之后**没有再做任何实机**，因此不能改判通过；只能记为「已修待复测」（§4 U01）。

### 2.4 第 4 项 剧情立绘黑白/剪影 —— 通过（样本内，存在未复验的反证）

**实机证据【实机材料 + 本轮亲看】**

| 场景 | 画面观察（截图） | 判定 |
|---|---|---|
| 溯源回归『奇点』11916 | `round3_i4_01.png`（本轮已亲看）：格琳娜立绘**正常彩色**（橙发、正常肤色、黑白制服/领带），背景深蓝机舱，无黑白/剪影/色块 | 通过 |
| 虚粒子对『莱辛巴赫交响曲II』11944 | `round3_i4_02.png`：酒店场景对白正常渲染，无黑白色块 | 通过 |
| 『棋手』11945 | 任务面板预览立绘彩色，对白正常 | 通过 |
| 说明 | 虚粒子对连续约 40 次点击均为旁白，未出现角色立绘帧；「立绘彩色」的直接证据来自格琳娜 | 样本有限 |

**反证（未复验）【实现材料】**

- 返修记录：item3②「奇点」出现**纯黑剪影 + `CanEffectType2Continue` NRE**，判定与 item4 同一 `avgpicprefabs/ResReplace/pic_Alpha` 资源链。
- 资源 r15 记录：实机 logcat 的三个预设 NPC `avgpicprefabs_npcho`（NPC-Hopps）、`npcca`（NPC-Carter）、`gunum`（UMP9Mod）的 prefab 行 `hasCodes` 均为空；已给 10 条 prefab 行补各自精灵码（`characternpckalinaol` 等）。
- 这两条与「格琳娜彩色」不直接冲突（场景/角色不同），但说明 **239 个 AVG prefab 里只修了 3 个包**，不能推出「全部剧情立绘正常」。本条维持「通过（样本内）」，并在 §4 U05 列为未复验反证。

### 2.5 第 5 项 活动左下角图标白框 —— 通过

**实机证据【实机材料 + 本轮亲看】**

| 活动 | 截图 | 观察 |
|---|---|---|
| 溯源回归 / Roche Limit | `round3_i3_02.png` | 左下角为活动图标，无白框 |
| 孤立丛林 EP15.5 | `round3_i5_01.png` | 彩色声波图标，无白框 |
| 卷积核 EP15.6（积分活动「从潘洛斯阶梯跃下」） | `round3_i5_02.png`（本轮已亲看） | 左下角**彩色卷积核图标**，面板显示 CONVOLUTIONAL KERNEL/卷积核、章节总进度 0/35，无白框 |
| 虚粒子对 EP15.8 | `round3_i3_20.png` | 左下角图标正常 |
| 零态潮汐 EP15.9（积分活动「静默沙盘」） | `round3_i5_03.png` | 左下角图标正常 |

**实现证据【实现材料】**

- `tools/add_iconops_title_aliases.py`：`resourceiconops.ab` 68180403→68184460 B，containers 942→994，Title 容器 4→56；13 个 `missionselect_*` × 2 条（主图 + `_base`）= 26 行，hashCode 585578..585603；26 个别名逐一重载校验 `bad=[]`。
- `active_*logo`：5233 第 23–63 行 23 个 `scene_name` 全部已在 `resource_title` 的 `Pics/Title/<name>.png`（容器 + 清单行），因此不复制进 iconops（避免 46 个对象跨包复制的无据改动）。
- 202410/202412 Left prefab 的 Sprite 已全覆盖（18/18、19/19）；202507 左背景 20 个码已补进 `580097` 的 hasCodes。
- 残余：202507 `Image_BG/RightCross` 的 FileID 7/25 来源包仍未反查到，可能残留白块（§4 U11）。

### 2.6 第 6 项 图鉴新人形 —— 失败

**实机证据【实机材料 + 本轮亲看】**

| 人形（5005 id） | 编号 | 大立绘 | 背景 | 台词/六维/技能 | 截图 |
|---|---|---|---|---|---|
| M887（424，`nation_US`） | **999**（应 424） | **空白** | 无 GunCamps，纯灰底 | 正常（「我是M887。只要您不主动惹麻烦，我们就可以好好相处。」伤害28/护甲25/命中18/移速6/回避10/生命1650/射速26/修复59/射速上限60） | `round3_i6_01.png`（本轮亲看确认） |
| 93R（419，`nation_Italy`） | **999** | **空白** | 无 | 正常 | `round3_i6_03.png` |
| Hi-Point C9（421，`nation_US`） | 421 正确 | **纯黑剪影**（3 s 不变） | 浅色海报底，非 nation_US | 正常 | `round3_i6_04/05.png` |
| 马提尼亨利（402，bg 空，对照） | 402 正确 | 完整彩色 | 默认背景正常 | 正常 | `round3_i6_02.png` |

- logcat：16:55:30.721（M887）、17:04:10.986（93R）均 `NullReferenceException at GunStateExtraInfoController.Extra()` ← `GunStateRightSideController.InitView()` ← `GunStateController.InitData()`；17:05:39.811（Hi-Point C9）`[Log]不存在"Pics/Guns/HiPointC9/HiPointC9_big_HE"资源` → `ResManager.resourceObject`/`CommonController.LoadBigPic` NRE。
- 服务端/资源侧均非下载缺失：`character_m887.ab` 三次 200（941183 B）、spine 200；`stc_package.zip` 的 5005.stc 675 行/63 列，424 行 `col6=gun-40000424`、`col8=gun-60000424`、`col47=False`、`col54=nation_US`。
- 表复核【本轮亲验】：`5005.json` 424/419/421 均 `col47=False`，`col54=nation_US/Italy/US`；`col2=M887/93R/Hi-Point C9`；402 `col54` 为空。L1 `user_info.gun_collect` 423 项，含 424/419（不含 421，因未持有/未收集——不据此判缺陷）。

**实现证据【实现材料】**

- 资源 r15：19 个新人形包各补 3 条 pic 资产行（`pic_<code>.png/_D/_N.jpg`），共 57 行（hashCode 591083..591139）；48 条 prefab 行补 hasCodes（38 条 `*_big/*_small` + 10 条 AVG prefab）。旧的 `_blackcard_skins`/`gun_collect` 修复不涉及本条。
- 服务端：`handlers.py:10071-10132` 维护 `gun_collect`；`Giftbox/open` 枪分支 21931-21932 在 append 前调 `_gun_collect_add`（修复返回值被丢弃）；但图鉴详情页不读服务端收集串，故修不了 999。
- 999 的来源仍无法用表解释：`get_uiId` 反汇编无 999 常量；客户端在 prefab/资源解析失败时可能保留占位 `GunInfo`。资源代理明确「清单修复后若立绘正常但编号仍 999，则是客户端详情页独立问题」。

**结论：失败。** 清单已改（190222/190223，mtime 15:08），但 16:55 的实机仍失败；是否因客户端未重拉清单无法判定，且 999 无法由资源解释。需在设备重启/重登后复测（§4 U03）。

### 2.7 第 7 项 皮肤获取渠道 —— 失败（黑卡 7-A 通过；商城 7-B 失败）

**7-A 黑卡兑换（id≥1000）—— 通过【实机材料】**

| 检查点 | 证据 |
|---|---|
| 货架 | `_blackcard_skins()` 取 5048 `skin_source==3`、排除 hidden/已拥有/去重；实机筛「冲锋枪」可见大量 id>1000 皮肤（`round3_i7_09.png`） |
| MP5 | 1205/1903 在列；`Dorm/gasha.reward_list` 有 `pool="1"`、`item_type=2`、`blackcard_exchange_cost=3`、`is_blackcard_exchange=1` 的行（prize 3600/3633） |
| 兑换 | 选「VP1915-弦歌晴空」→ 底价 3（`round3_i7_10.png`）→「兑换该物品后将扣除30黑卡晶片」(`round3_i7_13.png`)→「兑换成功!」(`round3_i7_14.png`) |
| 请求/L1 | `Dorm/black_exchange {"id":3929}` 200 resp=97B；prize 3929=item 8504（source3）；item54 **150→120**、blackCardPieces **150→120**、skin_with_user_info **122→123** |

**7-B 商城购买→赠送解锁 —— 失败【实机材料 + 本轮亲看】**

| 检查点 | 证据 |
|---|---|
| 购买 | 商城→礼包→装扮礼包→NTW-20-追猎于蜃景，2588 钻（`round3_i7_22.png`）→购买后钻石 **5671→3083**（`round3_i7_23.png`）；`Mall/gemToGiftbag {"mall_id":12753,"num":1}` 200 resp=81B；gift 11602 **1→2** |
| 赠送 | 仓库→道具→装扮礼物 ×2（`round3_i7_27.png`）→赠送→选 NTW-20→确认（`round3_i7_29.png`）；`Dorm/skinToGun {"item_id":11602,"gun_with_user_id":203399536,"num":1}` **200 resp=27565B**；gift 11602 **2→1**、skin_with_user_info 新增 11602（服务端已持久化） |
| 客户端失败 | 确认后进入**纯白空白页**（`round3_i7_30.png`，本轮亲看确认只有灰白背景 + GRIFFINS&KRUGER 水印），BACK 不恢复（`round3_i7_31.png`）；logcat 18:25:47.786 `SkinDisplayGiftUIController.LoadGunSkin` NRE ← `ShowNewSkin` ← `ShowGunSendView`；18:26:42.867/870/954 `RequestSendGift.SuccessJsonHandleData` NRE；18:26:42.906 上报 `Index/crashLog` 上下文 `SkinDisplayGiftUI(Clone)` |
| 当前 L1（本轮只读） | gift 11602=**1**、skin_with_user_info 含 11602（124 行）、item54=**120**、blackCardPieces=**120**、blackCardExchange=**8**（镜像一致） |

**代码证据【本轮亲验】**

- `handlers.py:1915-1945` `_blackcard_skins`（source3、无 id 过滤、无 60 截断、去重）。
- `handlers.py:1606` `Dorm/gasha` 混入黑卡行；`:1959` `Dorm/black_exchange`（docstring 明确「响应只被读 `dorm_with_user_id` 一个键」）；`:2040` `composeBlackCard`。
- `handlers.py:24179` `Dorm/giftToGun`；`:24243` `Dorm/skinToGun`（5087 行校验→扣 gift→favor→`add_skin`/黑卡本体+1）。
- `handlers.py:1806/1836-1846` `_sync_blackcard_mirror`/`settle_blackcard_mirror_now`；`:2017`、`:2057` 在 black_exchange/composeBlackCard 同一 mutate 内同步。
- `handlers.py:5492` `_grant_good`（mall gift 走 `_chess_grant_gift`）；`:24617` `_chess_grant_gift`。

**未闭环**：MP5「小小的一步」按名未定位到 id（两轮同）；皮肤兑换响应形状仍只有 `dorm_with_user_id`，`RequestBlackCardExchangeRewardHandle` 期望 `item_type=2` 对象（INDEX_SKIN_CONTRACT §6.5，unconfirmed）；11601..11705 这批 PC 重打包皮肤客户端不加载 spine 包。

### 2.8 第 8.1 项 灰域四难度入口与地图 —— 通过（带非致命 NRE）

**实机证据【实机材料 + 本轮亲看】**

| 检查点 | 证据 |
|---|---|
| 难度卡 | `round_i8.1_15_diffsel.png`（本轮已亲看）：沙尘带 积分 2490+300 / 队伍等级 65+ / 妖精少量 / 火力小队无；风暴带 3735+400 / 90+ / 完整 / 少量；硅状带 4980+500 / 110+ / 完整 / 完整；结晶带 4980+500 / 110+ / 完整 / 完整 / 机动装甲完整 |
| 表对照 | 本轮实读 `5212.json`：id 1/2/3/4 `recommend_gun_level=65/90/110/110`，与四卡一致 |
| 地图 | D1 map_id **79**（`round_i8.1_14/21`）、D2 **37**（`round_i8.1_23`）、D3 **35**（`round_i8.1_25`）、D4 **129**（`round_i8.1_18`），均渲染六边形地格与战斗点 |
| 建议战力 | D1 2500/30 分、D2 8000/45、D3 24000/60、D4 36000/60，与 5016 生成任务 `difficulty_recommend` 首值一致（`round_i8.1_22/24/26/19`） |
| 积分总和 | 四图生成任务的 `mission_pt_day` 总和 = 2490/3735/4980/4980，与难度卡完全相等 |
| 请求 | 15:47:37 以 `GF_DAILY=1` 重启（PID 26140）；`Daily/index` 从降级壳 177B 变 2993B；`Daily/resetMap` 四次 200（resp=2993/3053/3097/3045B） |
| 非致命异常 | logcat 15:56:51/15:58:35/16:00:06/16:01:28 `DailyExploreBattleWindow.OpenBattleWindow`/`OnInstantiate` NRE；切图时 `DailyGameInteractionCtrl.MoveCoroutine` NRE；点位面板仍正常渲染 |

**结论：通过**（四难度入口/地图/等级/战力/积分全部正确），但 **PLAN_9 §3.7「logcat 零异常」不满足**，单列为缺陷（§4 U19）。

### 2.9 第 8.2 项 灰域事件/战斗/积分/掉落 —— 阻塞

**已通过部分【实机材料】（2026-10-30，PID 21608）**

| 检查点 | 证据 |
|---|---|
| 战斗闭环 | `r14_daily_stdout.log:241` `[daily] startMission spot=87 mid=500871 mode=ticket replay=False`；L1 10702 许可 8893→8887（扣 6） |
| 结算 | `round3_i8.2_01.png`「第一梯队 歼灭12 损失0」5 人存活；`round3_i8.2_02.png` 返回加载页 |
| 点数 | `r14_daily_stdout.log:289` `[daily] battleFinish spot=87 mid=500871 pt=+60 first=True drop={"gun":{"18":1}...}`；L1 10736 **180→240**；`round3_i8.2_04.png`（本轮已亲看）底栏「当前 **240** 积分」，200 节点已打勾、下一档 400 |
| 首通 | `daily_first_clear` 新增 `'127:87':3`；`gun_with_user_info` gun_id=18 行 0→1（id 615000019，lv1，对照备份 `docs/l1_backup_r14_i82_pre_ammo.json`） |
| 档位奖励 | `daily_point_claimed` 新增 `3:{1:[200]}`；gift 200001 **129252→129552（+300）**，对应 5209 第 1 行 pt=200/gift=150001 |

**阻塞点：事件 buff【实机材料】**

- 走到环形事件/记录节点点开：客户端只弹剧情文字「灌木填满城市的空隙…铭牌上还依稀刻着“辐射……中心实验……”」+ 一个白色圆圈按钮（`round3_i8.2_05.png`，取自 `_r3_ev4.png`）。
- 对白圈及周边多点连点（955,355 / 958,358 / 970,350 / 945,365）无任何 UI 变化。
- 本运行 `r14_daily_stdout.log` 内 **`Daily/eventOption` 请求数 = 0**（grep）；L1 `daily_event_state` 仍 `{}`、`fight_environment_skill` 空串。**无法完成「选事件 buff 后进入战斗并验证技能生效」**。
- 客户端侧无请求 → 服务端 `apply_event_option` 没有入口；不能通过服务端数据判定是 UI、资源还是协议问题（§4 U06）。

**未覆盖**：同点再战（普通轮 gift2/重复掉落）、组件掉落（本次 `drop.component={}`，仅人形 18×1）。

**前置/副作用披露**：上一轮遗留第 1 梯队 5 人人形 ammo/mre=0，客户端「弹药耗尽口粮耗尽」拒绝出击；为完成本条把 5 行 ammo/mre 由 0 改为 10（备份 `docs/l1_backup_r14_i82_pre_ammo.json`，战后 8/9）。第一次 spot=87 在战斗地图内按 BACK 退出，**未发 battleFinish 但已扣 6 许可（8893→8887），未退还**。

**服务端实现（本轮核对）**：`handlers.py:18999` daily 分支、`:19001` ticket_type、`:19523-19524` battleFinish→`apply_battle_result`；`daily_data.py:1166` `start_battle`、`:1237` prepaid、`:1922` `apply_battle_result`。事件：`handlers.py:25543` `Daily/eventOption`→`daily_data.apply_event_option`（1840）。均无异常。

**结论：阻塞。** 战斗/点数/首通/档位奖励已通，但验收核心「事件 buff 生效」没有证据，不能判通过。

### 2.10 第 8.3 项 灰域计划模式/装甲/重置 —— 未覆盖（部分通过）

**已通过部分【实机材料】（2026-10-28）**

| 检查点 | 证据 |
|---|---|
| 计划模式 | `Daily/startPlan {"plan":"4110,1|2,10"}` 200；自动 `Mission/startMission spot=2 mid=500041`，逐场 `battleFinish pt=+60 first=True drop={"gun":{"32":1}}`；界面「完成度 2/2」「灰域进度 2/42」（`round_i8.3_62`） |
| 修复 | `daily_data.py:594-614` `total_boss_num` 改为整图 boss 点总数（官方样本 41 且 `total_complete_num=0`），修复客户端 `RefreshStatus` 在 0 时点计划无反应；`handlers.py:17247` `daily_enemy_die` 保底（守军清空即胜） |
| finishPlan | `handlers.py:25732-25757` 把 `mission_drop` 序列化为 **JSON 字符串**（客户端 `0x27EE31C` 先 `ToString()` 再 `ToObject`；传对象会 `Invalid character 'J'`）。二轮计划 `{"plan":"0,1|10"}` finishPlan resp=561B，客户端「总收益 积分60 + 常规掉落×1」「计划模式 已完成」（`round_i8.3_98`） |
| 3 周重置 | `GF_CLIENT_NOW=1795082574`（真实+22 天，未改宿主时间）→ L1 cycle 1→2、map 35→95、rotate_start_time 1795082586、积分 0、`completed_spots=[]`、`plan_ids=[]`（`round_i8.3_79`）；新图首通恢复（`daily_first_clear '95:10':2`，`round_i8.3_94/98`） |
| 战地记录 | 入口可进：点位探查 48、头领击杀 1、点位攻略 0、装甲突击攻略 0（`round_i8.3_30`） |

**未覆盖**

- 已切难度 4「结晶带」（`Daily/resetMap difficulty=4`，map_id 127），地图/部队为机动装甲形态，L1 存在 `spot_type=7` 的 139 号点（`ex_mission_id=560146`、`vehicle_id=2`），但**未走到该点、未发 560146 的 `Mission/startMission`、未触发 `Mission/simu` 扫荡**。因此「装甲突击」「扫荡」两项没有实机取证。
- 本轮只读 L1：cycle_id=3、map_id=127、difficulty=4、`total_boss_num=1`；当前图 66 行中 `sub_type=2` 1 个，说明 boss 计数与图一致（不是硬编码 41）。

**结论：未覆盖。** 计划模式与 3 周重置通过，装甲突击/扫荡未测，整条不能判通过。

### 2.11 第 9 项 回归冒烟 —— 通过（2026-10-28 基线；当前 HEAD 未复跑）

**实机证据【实机材料】**

| 项 | 截图 | 观察 |
|---|---|---|
| 主界面 | `round_i9_1.png` | 指挥官M2/等级152、人力415274 弹药383619 口粮420438 零件891979、钻石6670；上一场防御演习结算 130/130 波正常续接 |
| 宿舍 | `round_i9_2.png` | 第1宿舍，5 个 Q 版人形，左上「电容容量 **19/880**」整数 |
| 商城 | `round_i9_3.png` | 礼包页正常渲染（德丽莎/希儿 120 钻、格林娜-冬幕派对 150 钻、汤姆森/维克托/Kar98k 1 钻） |
| 编成 | `round_i9_4.png` | 梯队1 利贝罗勒/SP9/AK-15/G11/索米，作战效能 69277、夜战 40922 |
| 普通关卡 | `round_i9_5.png` | EP.14 普通，14-1…14-4 均「评价 卓越」 |
| 夜战 | `round_i9_6.png` | 14-1 隐秘行动…14-4 黑箱，均「已完成」 |

- 服务端/崩溃面：logcat 8000 行缓冲无 `AndroidRuntime FATAL/ANR`（计数 0）；`crashlog.txt` mtime 仍 18:05:36；`requests.log` 最近 1200 行响应全 200；`Mall/staticTables` 200 resp=106341B。
- 已知缺陷（非阻断）：商城 `MallGoodController.UpdateGoodUI` 1 分钟级反复 NRE（1993 次 UpdateGoodUI / 2257 次 NRE，`logo_6years.png` 异步加载回调），页面最终正常；主界面右上「指引/生涯」图标 NRE（`TourGuidInfo.CheckCareerQuestCanShow`），可退出。
- **时效缺口**：本条跑在 2026-10-28，晚于它的改动包括 `Dorm/skinToGun`、`spot_trans_buiding` 字符串化、`building_info` 默认全开、载具键归一、`daily_data.resetMap` 昼夜、清单 190223。**当前 HEAD 没有重跑这套冒烟**，不能把它当作最终回归结论（§4 U18）。

---

## 3. 本轮亲自执行的门槛（2026-10-30 20:00 左右）

| # | 命令 | 结果 | 退出码 |
|---|---|---|---|
| G1 | `cd /d/claude/gf/gfserver && python tools/verify_plan2.py` | `TOTAL=66 PASS=58 FAIL=0 SKIP=8`、`L1_UNCHANGED=True`；item103 `AST @handler 路由=268 … HANDLERS 载入=268`；item102 compile() 通过；item104 出站 HTTP 模式=0；L1 SHA256 `57cc8340…`、changes.log `255441b7…`、battle_state `6840c49e…` 前后一致 | 0 |
| G2 | `python tools/verify_daily.py` | `Ran 46 tests in 2.751s` / `OK` | 0 |
| G3 | `python tools/verify_manifest_full.py` | `查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0 (17s)`；`sizeOriginal/sizeCompress == 磁盘 6321 条` | 0 |
| G4 | `python tools/manifest_diff.py --inspect server/data/cdn/ResConfigLocal` | `resVison: 190223 clientVison: 3060`；`entries: 6321 pathKeys: 99039 pathKey collisions: 0` | 0 |
| G5 | `python tools/manifest_diff.py --old …/ResConfigLocal.pre_mapcase_r15.bak --new …/ResConfigLocal` | `entries 6321→6321 (+0/-0)`；`WARN: 82 pathKey hashCodes changed`；`VERDICT: OK -- append-only evolution` | 0 |
| G6 | `python tools/manifest_diff.py --old …/ResConfigLocal.pre_asset_r14.bak --new …/ResConfigLocal` | `resVison 190218→190223`；`WARN: 142 size changed`；`CRITICAL: 142 fileHash changed`；`VERDICT: FAIL -- do not serve this manifest` | **1** |
| G7 | `curl -s http://127.0.0.1/index.php/1000Index/version` | `data_version=09a856a5dbbcd78401caca290759b44c`、`client_version=30600`、`ab_version=190110` | 0 |
| G8 | `sha1sum server/data/cdn/stc_package.zip` + `cat stc_version.json` | `a19b8282…`，zip 6,458,754 B；`zip_size=6458754` 一致 | 0 |
| G9 | 进程/端口：`netstat -ano`、`Get-CimInstance Win32_Process` | 127.0.0.1:80/443 LISTENING，PID **21608**，启动 `2026/10/30 18:38:00` | 0 |
| G10 | 表定位（`port/out/stc/tables2`，只读） | `5000` 有 514/515/516、无 400001；`5087` 有 400001、无 514；`5048` skin_source3=**446**；`5005` 424/419/421 均 `is_additional=False`、`gun_detail_bg=nation_US/Italy/US`；`5016` 11889=OPS20_Y、11890=OPS62_Y、11925=Chapter11_Y、11983=OPS315_Y；`5212` 等级 65/90/110/110 | 0 |
| G11 | L1 只读（`server/content/player/l1.json`） | item603=**6**、10603=**80**、10736=**240**、506=**9999**、item54=**120**、item43=**8**；vehicle 键 **72/3643**；daily cycle_id=3/map_id=127/difficulty=4/state_type=1/spot_id=87；`daily_event_state={}`；gift 11602=**1**；`gun_collect` **423** 项（含 424/419） | 0 |
| G12 | 截图目视（Read） | `round1_i1_1.png`（三卡/势能/持有）、`round1_i2_1.png`（角标 19）、`round3_i3_10.png`（黑图）、`round3_i4_01.png`（格琳娜彩色）、`round3_i5_02.png`（卷积核图标）、`round3_i6_01.png`（M999+空白）、`round3_i7_30.png`（纯白页）、`round_i8.1_15_diffsel.png`（四难度卡） | 0 |

**未执行**：adb/MuMu 实机、任何新的战斗/商店/图鉴操作、旧版 `py_compile` 独立命令（未跑；G1 item102 已用 `compile()` 只读编译通过，两者不等价，故在此说明）。本报告不把 §2 的任何实机结论算作「本轮亲跑」。

---

## 4. 仍未解决清单

| ID | 条目 | 严重度 | 现状/原因 | 下一步 |
|---|---|---|---|---|
| U01 | 11889 OPS20 黑屏 + `CheckAnim` NRE | 高 | 10-30 实机失败；之后已做 `spot_trans_buiding` 字符串化、`building_info` 默认全开、静态友军、载具键归一、`_N` 大写别名，**均未实机复测** | 重启游戏（拉 190223 清单）+ 重进 11889；若仍黑，按 `BuildingAction.get_buildingInfo ← CheckSpot ← CreateSpots` 抓 `building_info` 实际键 |
| U02 | 11890/11925/11983 进关卡加载/黑屏 | 高 | 11890 `requests.log` 从未出现 `Mission/startMission`（只有 combinationInfo），黑屏在客户端部署场景创建；11925/11983 停在 `UGUIPrefabs/LoadingScreen/Cutscenes/metro` / 资源加载 | 客户端资源/加载链定位；服务端先确认收到 startMission 后再看 `building_info`/`vehicle_info` |
| U03 | 图鉴 M887/93R 编号 999、立绘空白；421 黑剪影 | 高 | 5005/语言/包均正常；客户端 `GunStateRightSideController.InitView`/`GunStateExtraInfoController.Extra` NRE 先于 `ShowGunNumber`；资源 r15 已补 57 行 + 48 hasCodes，**未复测**；999 无表来源 | 设备重登后复测；若立绘恢复但编号仍 999，查客户端 `GunStateController` 占位 GunInfo/`get_uiId` 路径 |
| U04 | 皮肤 7-B 白屏 | 高 | `Dorm/skinToGun` 200、L1 已解锁；客户端 `SkinDisplayGiftUIController.LoadGunSkin` 与 `RequestSendGift.SuccessJsonHandleData` 双 NRE；响应键名/形状 unconfirmed | 抓包/内存 dump 确认 `Dorm/skinToGun` 期望键；检查 11601..11705 皮肤 spine 包加载 |
| U05 | 剧情立绘反证 | 中 | 本条实机样本通过；返修记录「奇点」纯黑剪影 + `CanEffectType2Continue` NRE，资源 r15 已补 npcho/npcca/gunum 10 条 prefab hasCodes，未复验 | 重走 11916 与 NPC-Hopps/Carter/UMP9Mod 场景 |
| U06 | 灰域事件 buff 点不开 | 高 | 只弹文字 + 白圈，`Daily/eventOption` 请求 0 次，`daily_event_state={}`；无法判定 UI/资源/协议 | 客户端事件 UI 探针；服务端可在收到请求后回放验证 `fight_environment_skill` |
| U07 | 8.2 同点再战/组件掉落未测 | 中 | 本次 `drop.component={}`，只掉人形 18×1；普通轮 gift2/重复转换未覆盖 | 再打同点 + 难度 4 装甲点 |
| U08 | 8.3 装甲突击/扫荡未测 | 高 | map 127 有 spot 139（type7 / 560146 / vehicle 2），但从未 startMission/simu | 按 PLAN §3.6 走 560146 + `Mission/simu` 各一次 |
| U09 | 8.3.11 重复掉落转资源 | 中 | `pick_drops` 只标 `converted=True`，接口层无转资源分支；5207 无兑换量列、game_config 无 daily 转换配置，按约束不猜数值 | 找到官方换算口径后再实现；当前保持未实现 |
| U10 | `assetactivity` 资源包缺失 | 中 | PC/Android 清单均无该包，5 种补包尝试失败并回滚；现仅 Lua 热修 pcall 包 `CreateMissionBar`，抑制 NRE 但不恢复活动条 | 资产组决定是否继续合成；否则接受活动条缺失 |
| U11 | 202507 `Image_BG/RightCross` FileID 7/25 来源 | 低 | 左背景 20 个 sprite 已补，但这两个 FileID 来源包未反查到，可能残留白块 | 运行时 dump PPtr 来源 |
| U12 | 清单 M32 append-only 口径 | 中 | `pre_asset_r14 → 现清单` 因 60+80 个包被授权重打包，`142 fileHash changed`，`manifest_diff` 退出 1（结构性冲突）；`pre_mapcase_r15 → 现清单` 为 append-only 退出 0；`verify_manifest_full` 6321 ok | 评审决定是否把 `pre_mapcase_r15` 作为新基线；不要伪造旧基线凑退出码 |
| U13 | 契约文档漂移 | 中 | `FUSION_BATTERY_CONTRACT.md:588` 仍要求 `item_cost="0:0"`，与已实机验证的 `"603:3"` 相反；`DAILY_CONTRACT.md:180-182` 已更新连通性/无总点数上限；INDEX §6.5 仍 unconfirmed | FUSION owner 更新 §6.3/§4.2；其余 owner 按 §5 刷新 |
| U14 | 25 个新人形语音无源 / 11 个 ACB 播放未证 | 中 | 403-425/1045/1046 共 25 个在 PC、官方 Android 清单、APK 均无音频；11 个已 stage（.acb.bytes + 官方 resName），但官方 `fileInABC=2` 的 JPVoiceData 容器本地没有 | 清单组加 bytesData 后实机验证；无源的不伪造 |
| U15 | 融合 `+0xAA8+0x64` / surpluseBattleNum | 中 | 已确认 `surpluseBattleNum` 不是响应键；扣减量来源对象未定位；顶栏刷新可能延迟到下次登录 | 运行时 dump `[GameData+0xB8+0xAA8]+0x64` |
| U16 | `Dorm/get_build_coin.remain_coin` 口径 | 低 | 仍为 paid 余量（容器余量保留），与 `build_coin_flag` 的 collectible 不同；契约 §5.2 要求如此，但易误读 | 文档明确两者语义；不改代码 |
| U17 | 黑卡皮肤兑换响应形状 | 高 | `Dorm/black_exchange` 只回 `dorm_with_user_id`；`RequestBlackCardExchangeRewardHandle` 要 `item_type=2` 对象（§6.5 unconfirmed）；本次 8504 兑换成功但客户端只按家具路径刷新 | 抓包/内存 dump 后补对象响应 |
| U18 | 最终回归时效 | 高 | 第 9 项冒烟跑在 10-28；当前 HEAD（10-30 14:43 + 清单 190223）未重跑六项冒烟；融合/电池/8.1/8.3 也未在 10-30 代码上复跑 | 设备串行复跑 §2.11 六项 + 融合/电池/8.1 关键页 |
| U19 | 灰域非致命 NRE | 低 | `DailyExploreBattleWindow.OpenBattleWindow/OnInstantiate`、`DailyGameInteractionCtrl.MoveCoroutine` 在点位/切图时抛 NRE，面板仍可用 | 客户端修复；验收口径单列，不混入功能通过 |
| U20 | 398 Stevens620 / 399 P2000 无基础 character 包 | 低 | 仅 `_he/_nom/_spine`，PC/Android 都没有基础包；不在失败清单内 | 若图鉴打开这两人形再评估 |

---

## 5. 契约未知项（按文档归类，均仍未闭环）

### 5.1 DAILY_CONTRACT（灰域）

1. `ticket_type` 的 1/2 精确语义：`GetTicketCostType(0x36DFCF8)/GetResCostByGroup(0x36DFDE4)` 方法体在磁盘上加密，只能由请求行为推断。
2. `ticket_info.item_list/rs` 官方是否发负数：当前实现只做「加上增量」，无官方样本。
3. `spot_num` 精确语义：`>0=完成` 已验证；是累计序号还是本次 run 序号未定。
4. mission 段首 label 的官方取值未定（解析器丢弃）。
5. 5209 第 10 列含义未定（Android 9 列无此字段；PC 第 34 行 `"1,28"`）。
6. 3 周重置与官方 5209 窗口（多数 28 天）冲突：当前以 `end_time` 为准（追加 21 天行），未改官方行。
7. `Mission/eventDraw` 最小官方 payload：客户端解析 6 个根键且都有 Contains 保护；本轮只回空壳 `mission_entrance:{}`。
8. `Daily/getExmissionLog` 响应形状未知（客户端不解析键）。
9. `RequestUrls` 静态字段与端点的逐偏移绑定未解码。
10. 无运行期内存 dump（本轮同样没有；所有结论来自静态反汇编/实机日志）。
11. `mission_entrance` 已确认是对象（`_seg_5.bin` 0x2B0DCCC），但 `content/package_id/next_k` 取值语义与 key 规则无样本。
12. `state_change_round` 按「battle turn>=3 每 spot 翻转一次 state_type」实现，是推断语义，需实机确认（`daily_data.py:1914-1917`）。

### 5.2 FUSION_BATTERY_CONTRACT

1. `[GameData+0xB8+0xAA8]+0x64` 的对象/字段来源未定位（行数据/Lua 热修/其它端点）；不要把 `surpluseBattleNum` 当响应键。
2. `get_reward_type/id/num` 三参语义（选择奖励还是战斗掉落）与顺序仍为推断。
3. 奖励数量 10/6/70 只有 PLAN_9 PC 截图口径；PC/Android 表与官方样本均无 duplicate 奖励数量。
4. 7200 秒是否专属 item603 恢复周期未证；仅证 `UserInfo::.cctor` 静态 +4=0x1C20。
5. 5016 `costbp` 与 `challenge_type/sub/sangvis_duplicate_info_id` 的映射未闭环。
6. `duplicateAward` 是「选择即发」还是「结算发奖」的产品口径未定；客户端只写 +0x98 支持「只记录选择」。
7. item603 与模拟作战票共用导致 cap 冲突：客户端融合免费上限 6，服务端每日把 603 补到 12（历史）；当前 L1 603=6。
8. **文档与实现冲突**：§6.3 仍写 `item_cost="0:0"`，实现已是 `"603:3"`（见 §4 U13）。

### 5.3 ASSET_DIFF / INDEX_SKIN_CONTRACT

1. `surpluseBattleNum` 载体仍未定位（与 5.2-1 同）。
2. `Mission/eventDraw` 与 `RequestDrawEvent` 类的直接映射未闭环。
3. 图鉴/皮肤契约自身未定项：`InitSkin` 密文、语言键全量、Android 语音路径、`blackCardExchange` 语义、`giftToGun` 响应键、黑卡皮肤兑换响应形状、`get_gunCamps` 默认串。
4. `skin_source` 1/2/3/4 渠道映射已 verified；但 `col15→itemData+0x1c` 一步仍 unconfirmed（`InitSkin` 密文）。
5. 商城 219 个 source1 皮肤中 30 个没有 `mall_info.gift` 行（207/209/210/546-549/587-594/8602/8603/10001-10008/10902/11206/11609/50001-50005），本轮未补。
6. 文件级未知：`assetactivity` 源包不存在；202507 `Image_BG/RightCross` FileID 7/25 未定位。

---

## 6. 开关、回滚与风险

| 开关/备份 | 作用 |
|---|---|
| `GF_DAILY=1` | 灰域全部新入口；未设置时 `Daily/index` 回 5 键空壳、`routeList={}`、`Mission/simu` 空奖励、`startPlan {ok:False,disabled:1}` |
| `GF_BUILDING_INFO=0` / `all` / `1` / `MISSIONS=…` | 关闭 / 全开 / 全开 / 白名单；默认已改为全开（`handlers.py:14969` 常量仍在，但 `_building_info_enabled` 默认放行） |
| `GF_CLIENT_NOW` | 只影响服务端派生时钟，用于 3 周重置/BP 期；未改宿主时间 |
| `server/data/cdn/stc_package.zip.bak_20261028_100416/100435` | 5209 重建前/首次重建后备份 |
| `ResConfigLocal.pre_asset_r14.bak`、`pre_mapn_r14.bak`、`pre_mapcase_r15.bak`、`pre_r15.bak` | 清单逐阶段前像 |
| 60+80 个地图包 `*.pre_fix9.bak` / `*.pre_mapn_r14.bak` | 地图包回滚 |
| `docs/l1_backup_r14_i82_pre_ammo.json` | 8.2 实机前 5 名人形 ammo/mre 前像 |
| `server/data/cdn/ResConfigLocal.pre_*` | 清单回滚；`manifest_diff` 可复核 |

已知风险：① 60/80 个地图包被重打包，客户端会一次性重下（`manifest_diff` 142 fileHash changed）；② 11601..11705 皮肤 spine 未加载，赠送预览会 NRE；③ 图鉴 999 若为客户端占位，改清单不会消失；④ 7-B 白屏后客户端需 `am force-stop` 才能继续。

---

## 7. 证据与清理

- 截图：`docs/shots_r14/` 共 **2513** 个 PNG；本报告引用 `round1_i1_*`(8)、`round1_i2_*`(5)、`round3_i3_*`(21)、`round3_i4_*`(2)、`round3_i5_*`(3)、`round3_i6_*`(5)、`round3_i7_*`(31)、`round_i8.1_*`(38)、`round3_i8.2_*`(5)、`round_i8.3_*`(109)、`round_i9_*`(6)；均逐一确认存在。
- 日志：`server/logs/requests.log`（mtime 10-30 19:57，27.5 MB）、`r14_daily_stdout.log`（10-30 19:57）、`r14h_stdout.log`（10-28 22:57）、`crashlog.txt`（最后新增 10-30 18:05 之前）。
- 清理：`docs/screenshot_cleanup_manifest_r14.txt` 已存在（1390 行），列出中间取证图；**本轮未删除任何文件**（`deletedCount=0`），清理由下一位执行。
- 保留：`docs/shots_r14/prep_main.png` 与各条目 `round*_i*_*.png` 验收证据；`_probe*`、`_crop*`、`_r3_*` 等按清单清理。

---

## 附录 A　复测组·图鉴与皮肤·3 原始记录要点（2026-10-30，保留结论与证据）

> 本节是报告写入前已存在的独立复测记录；因完整原文与 §2.6/§2.7 重复，这里保留其结论、截图与关键数值，便于追溯原始表述。

### A.1 第 6 项 图鉴新人形 —— 失败

入口：主界面底栏第二页「图鉴」→ 战术人形（`round3_i6_01.png` 起；列表右上 350/418、83%）。按编号排序检查 PC 继承版新人形详情：

| 人形 | 编号显示 | 立绘 | 背景 | 台词/六维/技能 | 结论 |
|---|---|---|---|---|---|
| M887（5005 id=424，`gun_detail_bg=nation_US`） | **999**（应为 424） | **空白** | **无 GunCamps，纯灰底** | 正常 | **失败** |
| 93R（id=419，`nation_Italy`） | **999** | **空白** | **无背景** | 正常 | **失败** |
| Hi-Point C9（id=421，`nation_US`） | 421（正确） | **纯黑剪影** | 浅色海报底 | 正常 | **失败** |
| 马提尼亨利（id=402，bg 空，对照组） | 402 | 完整彩色大立绘 | 默认背景正常 | 正常 | 通过（对照） |

证据：`round3_i6_01.png`（M887 编号 999/空白/灰底）、`round3_i6_03.png`（93R 同）、`round3_i6_04/05.png`（C9 黑剪影，3 s 不变）、`round3_i6_02.png`（402 正常）；logcat 16:55:30.721、17:04:10.986 `GunStateExtraInfoController.Extra()` NRE；17:05:39.811 `不存在"Pics/Guns/HiPointC9/HiPointC9_big_HE"` → `LoadBigPic` NRE；`requests.log:37159/60377/94160` `character_m887.ab` 200（941183 B）、spine 200。

### A.2 第 7 项 皮肤获取渠道 —— 失败（黑卡通过；商城解锁失败）

- 7-A 黑卡：`_blackcard_skins()` 399 条，MP5 1205/1903 在列；`round3_i7_09/10/13/14.png`；`Dorm/black_exchange {"id":3929}` 200 resp=97B；prize 3929=item 8504；L1 item54 150→120、blackCardPieces 150→120、skin 122→123。
- 7-B 商城：`round3_i7_22.png` 2588 钻确认 → `round3_i7_23.png` 钻石 5671→3083；`Mall/gemToGiftbag` 200；gift 11602 1→2；`round3_i7_27/29.png` 赠送确认；`Dorm/skinToGun` 200 resp=27565B，gift 2→1、skin 新增 11602；`round3_i7_30/31.png` 纯白页；logcat 18:25:47.786 `SkinDisplayGiftUIController.LoadGunSkin` NRE、18:26:42.867/870/954 `RequestSendGift.SuccessJsonHandleData` NRE、18:26:42.906 上报 `Index/crashLog`。

**A.3 复测组结论**：第 6 项失败；第 7 项失败（黑卡 7-A 通过、商城 7-B 失败）。无环境级阻塞；客户端 7-B 后卡白屏需 `am force-stop`。

---

## 附录 B　材料归属与不确定项（防止把报告当亲验）

- §2 的全部实机行为、截图观察（除 G12 本轮亲看的 8 张）、logcat 时间戳、requests.log 行号、L1 前后值，均来自本轮 ask 提供的「实机结论」「返修」「服务端实施」「资源实施」材料；报告员未连 adb，未复现任何点击。
- §3 的 G1–G12 是本轮亲自执行/读取，输出已按原样摘录；G6 的退出码 1 是真实结果，未美化。
- 材料内部有三处已知不一致，已在正文标注：① 静态复核写路由 267，当前代码/实跑为 268（R16 新增 `Dorm/skinToGun`）；② FUSION 契约 §6.3 写 `item_cost="0:0"`，实现为 `"603:3"`；③ 第 4 项实机通过 vs 返修记录「奇点」纯黑剪影反证。
- 本报告不声称「第 3/6/7 项已修好」：它们的最后实机是失败；返修与资源改动均未复测。
