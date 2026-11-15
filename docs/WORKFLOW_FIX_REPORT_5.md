# WORKFLOW_FIX_REPORT_5（第六轮实机复测 / shots_r6）

- 日期：2026-10-23
- 工作区：`D:/claude/gf`；服务端工作目录 `D:/claude/gf/gfserver`
- 计划：`docs/WORKFLOW_FIX_PLAN_5.md`
- 报告范围：12 项验收条目（1–12）
- 实机截图目录：`gfserver/docs/shots_r6`（本轮截图，已按 `docs/screenshot_cleanup_manifest_r5.txt` 清理）
- 说明：报告序号是 `_5`，实机截图目录沿用 `r6` 命名（第六轮实机）。

> 证据口径：12 项状态与实机证据来自本轮两个阶段的原始 verdict（首轮实机 + 返修后复测）与实机复核结论；本阶段（报告/清理）只读复核了 `requests.log` 行号与内容、`l1.changes.log` 行号、`l1.json` 字段、截图存在性、`handlers.py` 当前行号、进程启动时间与监听端口，并重跑了最终门槛 `python tools/verify_plan2.py`。**本阶段没有操作 adb，没有重启服务端，没有新增出站 HTTP。** 文中的“本阶段复核”表示该数字/行号由本阶段亲自读取确认；其余画面描述引自对应实机阶段的 verdict。

---

## 1. 结论摘要

### 1.1 计数

| 结论 | 数量 | 条目 |
|---|---:|---|
| 通过 | 9 | 1、2、3、4、5、6、7、8、11 |
| 失败 | 2 | 9、12 |
| 阻塞 | 1 | 10 |
| 未覆盖 | 0 | — |
| **合计** | **12** | |

- 条目 4 首轮实机为 **fail**（重置确认后客户端仍显示 0/100），返修 `_gasha_resp_row` 后复测 **pass**（确认后 2 秒即 100/100）。
- 条目 12 服务端口径正确，但客户端既不渲染红点、也不在切房时上报 `dorm_id`，三态验收无法成立，按 **fail** 记录，根因在客户端。
- 条目 9 两次干净复测均失败：客户端在 `DeploymentController.MoveTeam` 抛 `NullReferenceException`，未进入随机事件/友军面板分支。条目 10 因此无面板可验，按 **blocked**。

### 1.2 12 项全量状态表

| ID | 项目 | 结论 | 关键证据 |
|---:|---|---|---|
| 1 | 归来四馈赠（4001–4004，无四资源） | 通过（实机） | `requests.log:162234/162236` 领取 200/621B；`l1.changes.log:3223` 四资源全 0；L1 4001–4004 各 +2407；截图 `39_cabinet2.png` |
| 2 | 中途奖励同时有区域池道具与装备 | 通过（实机） | 3 封 type=25 各含区域 4 十项池 ×100 + `equip_ids` 56/11/43；`l1.changes.log:3223`；L1 十项各 +300、装备 619→622；截图 `39_cabinet2.png` |
| 3 | 人形等级/优势与宠物地形倍率生效 | 通过（实机） | L1 最新探索行 `team_bonus` 快照；倍率 1.40744 → 1407；`l1.changes.log:3229` 领取 4001–1407；截图 `55_reward2.png` |
| 4 | 重置分区后 0 单位（重置响应即时刷新） | 通过（返修复测） | 首轮 `requests.log:162804`/`i03_after_reset.png` 0/100；返修后 `:163899/163901` 200/701B、`l1.changes.log:3309-3310`，`r6_67_after_reset_2s.png` 已 100/100 |
| 5 | 成功却显示失败/资源错 | 通过（实机） | `requests.log:162533` gashaDraw 200/701B；`l1.changes.log:3234-3235` won=3010 failed=[]；L1 1545018 8→7、604 6→5；截图 `b05_now.png` |
| 6 | 失败回池 + 三格刷新 | 通过（实机） | `requests.log:162687` 200/845B；`l1.changes.log:3246/3248` fails=1、606+50、failed=[1543002]；失败槽 1543002→1545013；截图 `e03_27s.png`/`e05_map.png` |
| 7 | 重新搜索三格 + 72h 冷却 | 通过（实机） | `requests.log:163043` 200/689B；`l1.changes.log:3264`；三格 3/3 全不同；冷却内客户端不发请求，`k14_cd_dialog.png` 71:55:33 |
| 8 | 融合自选 1500340→2004 | 通过（实机） | `requests.log:163124` 200/309B；`l1.changes.log:3265-3266`；1500340 1→0、单位 +1、图鉴含 2004；截图 `m09_sel3.png`/`n01_open.png` |
| 9 | 随机格 89 弹友军选择面板 | **失败（实机）** | 两次复测 `:163686/:163689`、`:163704/:163710` 均为 startMission→teamMove 77B，无 `Friend/teamGuns`；客户端 logcat 12:04:29 `NullReferenceException at DeploymentController.MoveTeam` |
| 10 | 友军 2 预设 + 好友梯队可选并落位 | **阻塞** | 友军面板全程未出现；`:163500` 后 `Friend/teamGuns`、`Mission/allyMysideSet`、`Mission/reinforceAllyTeam` 均为 0；`battle_state` 的 `mission_ally_spots`/`ally_instances` 为空 |
| 11 | 回合结束/移动占领归 1 | 通过（实机） | 白天 `:163422` teamMove 133B、`:163428` endTurn 405B、`:163437` startTurn 437B；夜间 14-1 `:163473`–`:163497`；`v9_117_endturn.png` |
| 12 | 电池红点按当前宿舍房间 | **失败（实机）** | 服务端 `handlers.py:3279` 口径正确；客户端切 2 号房不发 `dorm_id`（L1 仍 `'1'`），且 `build_coin_flag=1` 时主界面也不画红点（`r6_02/r6_06/r6_62`） |

---

## 2. 12 项逐项证据

### 2.1 条目 1 — 归来四馈赠（pass）

- `requests.log:162234` POST `/Index/getExploreMail` → `:162236` `200 gw Index/getExploreMail` `resp=621B`（本阶段复核两行原文）。
- `l1.changes.log:3223`（2026-10-22 15:03:13）“领取 4 封 out=…”：`mp/ammo/mre/part` 均为 `0`；`item_ids` 首段为 `4001-1000,4002-1000,4003-1000,4004-1000`，其余 3 封为区域 4 中途池（本阶段复核该行原文）。
- 领取前 `server/content/player/mail.json` 的 type=24 行 id=32：`item_ids=4001-1000,4002-1000,4003-1000,4004-1000`，四资源均为 `"0"`（实机阶段读取；邮件领取后该行已删除）。
- L1 增量（对比 `docs/l1_backup_r5.json`）：4001 8454→9454、4002 942→1942、4003 58891→59891、4004 5590→6590（首封各 +1000）。**本阶段复核当前 L1：4001=10861、4002=3349、4003=61298、4004=7997**，即 r5 之上各 +2407（首轮 1000 + 第二轮 1407）。
- 截图：`docs/shots_r6/39_cabinet2.png`（本阶段确认文件存在）。
- 代码：`handlers.py:2679 settle_explore_return`、`:3576 EXPLORE_GIFT_BASE`、`:2649 _mail_row_package`。
- 说明：首轮邮件由旧进程（PID 31384，10:30:51 启动）生成，行动行无 `team_bonus` 快照，按 1.0 倍率、行内 `time_type=3` 基础 1000。

### 2.2 条目 2 — 中途奖励（pass）

- 领取前 `mail.json` 3 封 type=25（id 33/34/35）：`item_ids` 均为 `6002-100,6003-100,6005-100,6006-100,6008-100,6009-100,6010-100,6011-100,6012-100,6013-100`（区域 4 池，各 100），`equip_ids` 分别为 `"56"`/`"11"`/`"43"`，四资源为 0。
- `l1.changes.log:3223` 合并后的 out：`item_ids` 含该 10 项各 3×100，`equip_ids=[56,11,43]`（本阶段复核该行原文）。
- L1 对比 `docs/l1_backup_r5.json`：6002 95→395、6003 78→378、6005 97→397、6006 104→404、6008 88→388、6009 248→548、6010 39→339、6011 29→329、6012 42→342、6013 36→336（每项 +300）；`equip_with_user_info` 619→622，新行 `124250507/508/509` 的 `equip_id=56/11/43`（非字符拆分产生的错误装备）。
- 截图：`docs/shots_r6/39_cabinet2.png`。
- 代码：`handlers.py:2811 settle_explore_midway`、`:2751 _explore_item_pool`、`:2766 _item_ids_append`、`:2738 _explore_midway_prize`、`:3644 _scale_package`。

### 2.3 条目 3 — 人形/宠物/目的地倍率（pass）

- 服务端重启后客户端再次出发：`requests.log:162243` `Explore/start` → `:162245` `200`（本阶段复核两行原文）。
- L1 最新探索行 `start_time=1792653224` 的 `team_bonus`（本阶段复核）：`guns` 20005/20252 等级 115、352/351/139 等级 1，351/139 `advantage=true`；`pets` 40202(tag 1002)×2、40503(tag 1004)×1；`destination=false`。
- 按 `handlers.py:3578-3585` 常量与 `:4334 _explore_team_bonus_mult` 计算：人形 `2×0.048 + 3×0.00048 + 2×0.08 = 0.25744`；区域 4（valley/pollute/wasteland）命中 3 只宠物 → `+0.15`；总倍率 `1.40744` → `int(1000×1.40744)=1407`。
- `l1.changes.log:3226-3229`：15:19:38 结算 type=24 邮件 `item_ids=4001-1407,...,4004-1407`；15:34:16 领取 1 封 out 同为 1407×4；`requests.log:162336/162338` 200/269B。L1 4001 9454→10861、4002 1942→3349、4003 59891→61298、4004 6590→7997（各 +1407）。
- 截图：`docs/shots_r6/55_reward2.png`（客户端奖励屏显示 1407×4）。
- 未覆盖：`destination×1.5` 本次未命中，未取得实机证据。

### 2.4 条目 4 — 重置分区后 0 单位（pass，返修复测）

首轮（fail）：

- `requests.log:162804` `Sangvis/gashaReset` req=`{"gasha_id":154}` → 200 `resp=669B`（本阶段复核该行）。
- `l1.changes.log:3253-3254`（2026-10-22 20:01:19）记录 `Sangvis/gashaReset gasha=154 -> [{"gasha_id":"154","can_reset":"0"}]`；重置后 L1 area=`['1543004','1543008','1545018']`、content 总和 100。
- 但客户端确认重置后 4 秒的 `i03_after_reset.png` 仍显示「剩余敌人 0/100」、三格 0/4；退出重进 `i07_reenter.png`（20:32）才显示 100/100。根因：重置响应只把新行放进 `sangvis_gasha_info`，客户端 `SuccessJsonHandleData` 按顶层 `gasha_id` 定位后调 `SetDynamicData`，不读嵌套行。

返修后（pass）：

- 新增 `_gasha_resp_row`（`handlers.py:5699`），`gashaRefresh`/`gashaReset` 响应（`:6190/:6233/:6272/:6307`）把池行摊到顶层（`gasha_id` int、`can_reset` bool、`gasha_content/gasha_reward/gasha_area/last_refresh_time`）。
- 复测：`requests.log:163899` POST `Sangvis/gashaReset` → `:163901` 200 `resp=701B`（本阶段复核两行）；`l1.changes.log:3309-3310` 2026-10-23 12:33:32。
- 重置后 L1（本阶段复核）：`154.area=['1543007','1543003','1545011']`、content 总和 100、`1541001=1`、`can_reset='0'`。
- 客户端点确定后 2 秒 `r6_67_after_reset_2s.png` 已显示「剩余敌人 100/100」、缇 1/1、三格 4/4；6 秒后 `r6_68_after_reset_6s.png` 保持。重置前 `r6_63_capture_boss0.png` 为 99/100、缇「已收集」0/1；`r6_64_reset_confirm.png` 为确认框。
- 测试前提（已披露）：『重置分区』按钮只在 BOSS 已收集时出现，故停服备份 `docs/l1_backup_r6_4.json` 后把 1541001 content 置 0、`can_reset='1'`（改前另存 `docs/l1_backup_r6_5.json`）；重置本身是真实客户端请求。
- 数据边界：本账号 154 池 18 个条目均已收集/已拥有，`_gasha_roll_area`（`handlers.py:5416`）按非 BOSS 回退取 3 格，不会产生真正「未收集」目标。

### 2.5 条目 5 — 成功却显示失败/资源错（pass）

- `requests.log:162533` `Sangvis/gashaDraw` req=`{"gasha_id":154,"draw_type":1,"draw_param":0,"if_event":0}` → 200 `resp=701B`（本阶段复核该行）。
- `l1.changes.log:3234-3235`（16:59:45）：`won=[{"id":1545018,"sangvis_id":"3010","reward_type":5}] failed=[] units=["3010"]`（本阶段复核两行）。
- L1：`154.content['1545018']` 8→7、`draw_type_count [0,1]`、新增单位行 id=12557217 sid=3010；604 6→5。
- 截图 `b05_now.png` 显示「收归成功 CAPTURE SUCCESS / 歌利亚工厂」，无「数据中存在重复id」。测试时 crashlog mtime 为 2026-10-20 20:35、grep `2026-10-23` 计数 0。**注意**：复核阶段发现 crashlog 当前 mtime 已变为 2026-10-23 09:17，含 1 条 `ActivityEventPrize` 的 `InvalidOperationException`（与 gasha 无关），故“无新 crash”只对测试时刻成立。
- 响应渠道代码：`handlers.py:6032`（`sangvis_info`=所有中奖单位）与 `:6048`（`prize_info` 只追加 606 补偿包；本次无失败故为空）。
- 后续 4 次单抽（`162545/162554/162563/162669`）与火神十连（`162702`）均按 L1 扣 604/605，无资源错。截图 `b19_now.png`。

### 2.6 条目 6 — 失败回池 + 三格刷新（pass）

- `requests.log:162687` `Sangvis/gashaDraw` req=`{"gasha_id":154,"draw_type":1,"draw_param":2,"if_event":0}` → 200 `resp=845B`（本阶段复核该行）。
- `l1.changes.log:3246`（18:13:11）`失败补偿 fails=1 type=1 dup=max items={"606": 50}`；`:3248` `failed=["1543002"]`（本阶段复核；注意 `:3245` 是 17:51:41 的成功行）。
- L1：`154.content['1543002']` 保持 4（失败不扣箱）；area `['1545010','1545018','1543002']`→`['1545010','1545018','1545013']`（失败槽被替换）；606 1235→1285（+50）。
- 截图 `e03_27s.png` 为「收归失败 CAPTURE FAILED」并显示 606 道具×50；`e05_map.png` 地图 DRONE2 已从圣盾 SWAP 换成「痛击者」(1545013)。

### 2.7 条目 7 — 重新搜索三格 + 72h 冷却（pass）

- 先停服（`cmd //c stop_server.bat`）备份 `docs/l1_backup_r6_3.json`，改 L1 `154.last_refresh_time=0`、`refreshed=0` 后重启（`start_server.bat`）；客户端重进显示「重新搜索目标 就绪」`k06_capture.png`。
- `requests.log:163043` `Sangvis/gashaRefresh` req=`{"gasha_id":154,"refresh_type":0}` → 200 `resp=689B`（本阶段复核该行）；`l1.changes.log:3264` 2026-10-23 08:19:25。
- L1 area `['1543004','1543008','1545018']`→`['1543006','1545010','1543007']`，3/3 全不同（python 集合比较 diff=3），content 总和仍 100；重进后 `k13_capture.png` 显示龙骑兵/胡蜂/大白鲨乐园。
- 第二次点「重新搜索目标」：`awk 'NR>163043 && /gashaRefresh/' requests.log` 计数=0（客户端在 71h 计时内不发送请求），area 不变，`k14_cd_dialog.png` 显示 71:55:33（地图上的冷却文本）。
- 服务端冷却分支 `handlers.py:6180-6195` 本次没有被实机请求触发，只做了代码核对。

### 2.8 条目 8 — 融合自选 1500340→2004（pass）

- 停服备份 `docs/l1_backup_r6_1.json` 后把 L1 item 1500340 由 0 改 1，重启；仓库道具页 `m03_items.png` 显示「融合势力二星单位自选序标 x1」，选择页选 2004（钢狮）`m09_sel3.png`（1/1）。
- `requests.log:163124` `Giftbox/open` req=`{"gift_box_id":1500340,"open_num":1,"select_list":{"sangvis":{"2004":1}}}` → 200 `resp=309B`（本阶段复核该行）；`l1.changes.log:3265-3266` 08:39:35 `Giftbox/open -> [{"sangvis": 2004, "num": 1}]`。
- L1：item1500340 1→0（本阶段复核当前为 0）；`sangvis_with_user_info` 202→203（本阶段复核长度 203）；2004 行 6→7（新行 id=12557233，level 1）；`sangvis_capture_collect_info` 含 `'2004'`（本阶段复核为 True）。
- `n01_open.png` 领取奖励页显示「钢狮」。响应 `sangvis` 字段由 `handlers.py:18746`（取 `:18729` 的逗号串）生成（单值 `'2004'`）。
- 未覆盖：1500341/1500345 未做实机开箱。

### 2.9 条目 9 — 随机格 89 弹友军选择面板（fail）

首轮：

- mission 5 = 第一战役 普通 1-1「演习训练」；`requests.log:163344` `Mission/combinationInfo` mission_id=5；`:163350/:163413` `startMission` spot=88；`:163356/:163422` 两次 `teamMove 88→89`（本阶段复核 `:163344/:163356/:163422` 三行）。
- 服务端确认 spot 89 `if_random=1`：`server_stdout.log:4644` `[resume]` 记录；`battle_state.json` 同样；本阶段复核 `map_spots_extra.json` mission 5 spot 89 = `{"random_get":1,"map_code":"road"}`。
- 两次走格后 `requests.log` 均无 `Friend/teamGuns`；最后一次该请求是 `:161862/:161864` 旧进程的「未注册兜底」117B；`awk 'NR>163000 && /Friend\/teamGuns|allyMysideSet|reinforceAllyTeam/'` 计数=0。截图为走格后地图无任何弹窗（`v9_116_move89_supplied.png`）。
- 为排除缺弹药干扰，先 `supplyTeam 88`（`:163419` 417B）再走 89，仍无面板/请求。

复测（返修后，两次干净复测均失败）：

- `requests.log:163686` `Mission/startMission` mission_id=5 spots=[{88,1}] → 200 `resp=637B`；`:163689` `Mission/teamMove 88→89` → 200 `resp=77B`（本阶段复核两行）。
- 第二次 `:163704` startMission → `:163710` teamMove 77B（本阶段复核两行）。
- 两次之后 `requests.log` 无 `Friend/teamGuns`、`Mission/allyMysideSet`、`Mission/reinforceAllyTeam`（>163500 计数 0）；截图无面板（`r6_40_move89.png`、`r6_41_after89.png`、`r6_50_move89b.png`）。
- 服务端状态符合预期：`battle_state.json` spot 89 `team_id=1 belong=3`、`captured_spots=[]`（未提前占领）；`server_stdout.log` 最新 `[resume]` 记录 spot 89 `if_random=1 belong=3`。
- 客户端 logcat 12:04:29.139 在「移动梯队 … from88to89」后立即 `NullReferenceException at DeploymentController.MoveTeam`，12:04:29.144 `at DeploymentFriendlyTeamController.Move`，全程无 `DeploymentRandomEventController` 日志——客户端在 `MoveTeam` 内抛异常，未进入随机事件/友军面板分支。
- 两次队伍弹药分别为 51/85 与 0/85（均无面板）；满补给变体：`:163973` `Mission/supplyTeam` spot=88 200/417B 成功后，客户端按 BACK 退出战斗时卡死（画面字节级不变、无 Unity 日志），未能再发 teamMove，故「满补给后走格」未覆盖。
- 另观察：本轮 `startMission` resp 637B，修复员记录的成功样例（`:161856`）为 609B，差异未定位。
- 根因：客户端异常（服务端响应已回到已知可用的 77B 纯 `{"ap":N}` 形态）。下一步：取客户端 `MoveTeam` 完整堆栈，确认空引用对象（与 AP/队伍状态/随机格行字段的关系），必要时换关卡/随机格复现。

### 2.10 条目 10 — 友军 2 预设 + 好友梯队可选并落位（blocked）

- 友军选择面板在整个实机时段从未出现，无法选择预设或好友梯队。
- `requests.log` 自 `:163500` 之后 `Friend/teamGuns`、`Mission/allyMysideSet`、`Mission/reinforceAllyTeam` 均为 0 条；最近一次 `Friend/teamGuns` 是 `:161864` 旧进程的 `[未注册兜底]` 117B，不能作为本轮 schema 证据。
- `battle_state.json` 的 `mission_ally_spots=[]`、`ally_instances=[]`（本阶段复核）；各 spot 行 `ally_instance_ids=[]`。因此「2 预设 + 1 好友」与 `Friend/teamGuns` 响应结构本轮无法实机复核（条目 9 fail 的直接后果）。
- 截图：`r6_41_after89.png`（面板不存在）。

### 2.11 条目 11 — 回合结束/移动占领归 1（pass）

- 白天图 mission 5：`teamMove 88→89` `requests.log:163422` `resp=133B`；`battle_state.json` 中 spot 89 `{team_id:1, belong:1}`、`captured_spots=[89]`；`endTurn` `:163428` 405B、`startTurn` `:163437` 437B，回回合 02、AP=2（本阶段复核三行）；截图确认 89 变蓝且梯队站稳（`v9_117_endturn.png`）。
- 夜间图 14-1：`startMission 151 spot=97255` `:163473` 1537B（含 `night_spots`）；`teamMove 97255→97238` `:163479` 157B；`battleFinish 97238 if_enemy_die=true` `:163482` 661B；`battle_state` 97238 `{team_id:1,belong:1}`、`captured_spots=[97238]`；`endTurn` `:163491` 645B；敌方回合再战 `battleFinish` `:163497` 661B，最终 `last_result=win`（坚持到第 2 回合）（本阶段复核五行）。
- 夜战 `belong` 字符串来自 `_night_capture_rows`（`handlers.py:13556`），随 `changed` 非空且 `special_type==1` 的响应下发；本轮 `changed` 在移动/battleFinish 时已发生，故 `endTurn` 响应没有新的 `night_spots`（`endTurn` 的 `spot_act_info` 里该点 `belong=1` 为 int）。**夜战字符串形态仅为代码+响应字节数推断，未从响应体逐字复核。**
- 注意：当前 `battle_state.json` 已在 10:50:38 abort 后清空（`mission_id=5`、`last_result=None`、`captured_spots=[]`，本阶段复核），报告里的 `captured_spots=[97238]` 不能从现文件复核，只能依据实机阶段记录与日志行。
- 14-1 战斗结算界面显示拇指向下图标，但服务端收到两次 `if_enemy_die=true`、最终判胜，疑为客户端评级表现，非服务端失败。

### 2.12 条目 12 — 电池红点按当前宿舍房间（fail）

- 服务端口径正确：`handlers.py:3279` `build_coin_flag = 1 if _bc_amount(d, _dorm_current_room(d)) > 0 else 0`；当前 L1 `dorm_build_coin_current_room='1'`（本阶段复核）；进程内计算 room1 rate=1625、amount=800、container_max=800。
- 客户端两处断开：
  1. **切房不上报**：宿舍内切到第 2 宿舍（`r6_12_room2.png`，标题变「第2宿舍」）及从协议控制中心宿舍列表选第 2 宿舍（`r6_27_roomlist_frompc.png`）后，`requests.log` 无任何带 `dorm_id` 的 `Friend/dormInfo`，L1 仍为 `'1'`；只有 `Dorm/get_build_coin` 带 `dorm_id`（`requests.log:163555/163557` req=`{'v_user_id':'9900001','dorm_id':1}`，本阶段复核该行）。
  2. **不画红点**：即使服务端返回 `flag=1`，主界面也不显示。logcat 10-23 11:27:04.972 `Index/home build_coin_flag=1`（room1=800）、11:31:02.451 flag=1（room1 余 377）、12:30:11.433 flag=1（current_room=2、room2=800）；对应主界面 `r6_02_main.png`/`r6_06_main_aftercollect.png`/`r6_62_main_cur2.png` 的「据点|第1宿舍」按钮均无红点（局部放大 `r6_02_dorm_right.png`、`r6_62_dorm_area.png`）。
- 返修有效性：`_req_dorm_room`（`handlers.py:583`）与 `Friend/dormInfo` 的 `mark_room` 判断（`:898`）使无参 `dormInfo` 不再落盘。实机 12:30 起三次无参 `dormInfo`（`:163860-163862` 等）后 L1 `current_room` 保持测试设置的 `'2'`，`l1.changes.log` 无「Friend/dormInfo 当前宿舍」记录。**当前 L1 已回滚为 `'1'`（mtime 12:58:46），与测试期的 `'2'` 不同；备份 `docs/l1_backup_r6_6.json` 记录的是 `'2'`。**
- 三态无法成立：状态 A（收 1 号房）红点本就不显示；状态 B（进 2 号房）服务端收不到 `dorm_id`，无法切到 2 号房口径；状态 C 同理。根因在客户端：不渲染该红点、且不随自宿舍切房上报 `dorm_id`（需改 APK/客户端，超出服务端修复范围）。
- 截图：`58_collect_try.png`（宿舍规则窗，10:00–14:00/18:00–01:00）、`61_main_dot.png`、`65_main_1802b.png`（18:02 模拟时钟）、`66_over_1802b.png`（据点总览异常渲染：设施标签缺失/重复、红色 -LOCKED-；模拟器时钟已恢复为 16:25:56）。

---

## 3. 代码改动

> 三批修复串行实施；行号为本阶段在 `server/handlers.py` 上核对到的当前行号（返修后可能较修复记录略有位移）。

### 3.1 批次 1：探索四项馈赠 / 中途奖励 / 队伍加成 / 邮件合并 + 电池红点

| 位置 | 改动 |
|---|---|
| `handlers.py:324` | 新增 `DORM_CUR_ROOM_KEY="dorm_build_coin_current_room"` |
| `handlers.py:577` / `:583` | `_dorm_current_room`（缺键回 `"1"`）/ `_req_dorm_room`（仅显式 `dorm_id` 才更新） |
| `handlers.py:877-905` | `Friend/dormInfo`：只有 `_req_dorm_room(req)` 非空且变化时才 `state.mutate` 记录最后访问房间；无参 dormInfo 不覆盖 |
| `handlers.py:1038` | `Dorm/get_build_coin` 的 apply 记录当前房间 |
| `handlers.py:3279` | `Index/home.build_coin_flag` 只判断 `_bc_amount(d, _dorm_current_room(d)) > 0` |
| `handlers.py:2649-2678` | `_mail_row_package`：逗号串还原 id 列表、数值键转 int；`item_ids/gift/coins/skin/sangvis` 保持字符串 |
| `handlers.py:2679-2737` | `settle_explore_return` 改四项馈赠：行内 `r['time_type']`、`EXPLORE_GIFT_BASE`、`item_ids="4001-n,...4004-n"`（`n=max(1,int(base*reward_factor*team_mult))`），不再写 mp/ammo/mre/part |
| `handlers.py:2751` / `:2766` | `_explore_item_pool(area_id)` 读 `game_config_info` 的 `explore_items`（缺表回 4001-4004）/ `_item_ids_append` |
| `handlers.py:2811-2889` | `settle_explore_midway`：按 `area_id` 池写 `item_ids`（`qty=max(1,base//10)`）+ `_scale_package(mid_factor)`，保留 14101–14144 装备；删除旧 mp/mre/part 小资源块 |
| `handlers.py:3576-3600` | 集中常量：`EXPLORE_GIFT_IDS/EXPLORE_GIFT_BASE`、人形 0.048/0.08、宠物 0.05/0.20、优势宠物 0.15/0.60、目的地 1.5、`PET_TERRAIN_PREF`、`EXPLORE_AREA_TERRAINS` |
| `handlers.py:3980` | `_pet_tag_by_furniture()`（家具 `bonus_id`→5049 类别） |
| `handlers.py:4232-4367` | `_explore_team` 返回 `gun_rows/pet_rows`；`_explore_pet_dest_chance` / `_explore_team_bonus_snapshot` / `_explore_team_bonus_mult` |
| `handlers.py:4529-4590` | `Explore/start` 出发时固化 `team_bonus`（guns/pets/advantage/destination）写入行动行 |
| `handlers.py:4703-4730` | `Explore/getReward` 合并前改调 `_merge_package(pkg, _mail_row_package(m))` |
| `handlers.py:4189-4206` | 删除已无调用的 `_EXPLORE_REWARD_TYPE_KEYS/_explore_reward_types` |
| `tools/verify_plan2.py` | 新增 item30–34：归来四项馈赠、中途区域池+装备、邮件合并字符拆分、人形/宠物/目的地倍率、电池红点按当前房间 |

### 3.2 批次 2：收归

| 位置 | 改动 |
|---|---|
| `handlers.py:5384-5449` | `_sangvis_collected_ids/_sangvis_owned_ids/_gasha_sid`；`_gasha_area_ok`；重写 `_gasha_roll_area`（content>0、非 BOSS、不在图鉴/已拥有、exclude、unique） |
| `handlers.py:5466-5486` | `_gasha_replace_slot`：失败/抽空后按「未拥有且不在当前三格→不在当前三格→未收集/未拥有」替换槽位 |
| `handlers.py:5517-5520` | `_gasha_seed/_gasha_state` 播种时传入图鉴与已拥有集合 |
| `handlers.py:5628` | `_gasha_row` BOSS `is_collect` 改按 `sangvis_capture_collect_info` 判断 |
| `handlers.py:5818-5993` | `Sangvis/gashaDraw` apply：普通抽取过滤 BOSS/空箱、失败不扣箱并换槽、成功抽空换槽、图鉴按 `_gasha_sid` 写 |
| `handlers.py:6031-6060` | 响应：所有中奖单位进 `sangvis_info`，`prize_info` 只保留 606-* 补偿包，保留 `sangvisPrize`，新增 `failed` |
| `handlers.py:6098-6142` | `_gasha_boss_captured` / `_gasha_refresh_left`；`_gasha_full_reset` 改收 `d` 并按资格过滤重建三格 |
| `handlers.py:6144-6199` | `gashaRefresh`：`refresh_type=0` 时 `exclude` 当前三格重抽；72h 冷却读 5099.refresh；首次放行；响应带 `last_refresh_time/refresh_left` |
| `handlers.py:6241-6310` | `gashaReset`：`can_reset=1` 或池内 BOSS 已捕获（图鉴）时完整重置，否则不写盘 |
| `handlers.py:18546-18580` | `_selection_entries` 兼容 sangvis 的 dict/list/str 选择格式 |
| `handlers.py:18617-18720` | `giftbox_open`：收集键加入 sangvis、按 `prize_pools.pool` 校验、允许重复、`_new_sangvis_row` 落库并写图鉴、响应 sangvis 字符串；池校验移到扣箱之前 |
| `server/data/stc/prize_pools.json` | 新增 1500340/1500341/1500345（kind=sangvis，gift_id 4334/4335/4339，pool 取 5079 sangvis 列） |
| `tools/verify_plan2.py` | 新增 item35–38：三格资格、结果渠道/补偿/failed/槽位替换、重置/刷新/72h/BOSS 图鉴、融合自选 |

### 3.3 批次 3：战斗与友军

| 位置 | 改动 |
|---|---|
| `tools/gen_mission_battle_tables.py:129` | `write_map_extra` 新增 5002 col8 `ally_team_id`、col10 `random_get`（非 0 才落盘） |
| `server/data/map_spots_extra.json` | 重新生成：2656 missions / 9124 spots（本阶段复核 missions=2656；mission 5 spot 89 `random_get=1`）；`map_spots.json` 未改（仍 6 列 61,294 行） |
| `handlers.py:13197` | `_spot_if_random(mid,spot_id)` 从 `_map_spot_extra` 读 `random_get`，1 才回 1 |
| `handlers.py:13388-13556` | 新增 `_spot_has_friendly_units` / `_merge_spot_row_into` / `_merge_spot_rows` / `_move_person_spot` / `_settle_spot_capture` / `_night_capture_rows`；`_spot_act_rows` / `_enemy_spot_rows` / `_fill_missing_spot_rows` / `_attach_ally_spot_rows` / 夜战内联队伍与机甲行 / `_ensure_spot_row` 的 `if_random` 全部改读 5002 真值 |
| `handlers.py:13510-13545` | `_settle_spot_capture(mid, skip_random)`：合并行、己方单位点位归 1、同步 `_battle_belong()`、只记「非 1→1」到 `captured_spots`；`skip_random=True` 时随机地格本次不占领 |
| `handlers.py:15833-15865` | `Mission/combinationInfo` 记录 `deploy_mission_id` |
| `handlers.py:15920-15990` | `mission_start` 同时接受 `mission_ally_spots` 与 `ally_spots`；`_build_ally_state`（`:13944`）按 `(spot, ally_team)` 去重 |
| `handlers.py:16130-16238` | `startTurn` 兜底结算；`teamMove` 行合并 + `_battle_capture` + `_settle_spot_capture`（`skip_random=True`）+ 无变化时不发空 `new_spot_change`；`battleFinish(enemy_died=true)`；`endTurn`（`:17080`） |
| `handlers.py:16950-17020` | 新增 `Mission/allyMysideSet`、`Mission/reinforceAllyTeam`（`_apply_ally_set` 写 `mission_ally_spots/ally_instances`、挂 `ally_instance_ids`、回 `spot_act_info+ally_instance_info`），以及 `Mission/friendTeamAi`、`Mission/allyTeamAi`、`Mission/friendTeamMove` 最小合法响应 |
| `handlers.py:17860-18120` | `Friend/list`（`_friend_row` 用 L1 `user_friend_info`，响应键 `list`）与 `Friend/teamGuns`（`_friend_team_guns_payload`：`borrow_team_today` / `gun_with_friend{...}` / `fairy_with_friend_info` + 计划字段簇别名；预设梯队取当前图 `ally_team_id` 去重≤2，好友梯队取 `user_friend_info.team_info/fairy_info/vehicle_id`） |
| `tools/verify_plan2.py` | 新增 item39–42：map extra/if_random/map_spots 6 列、Friend/list + teamGuns≥2 预设、allyMysideSet/reinforceAllyTeam/ally_spots、占领合并/captured_spots/night_spots/teamMove 行合并；item103 路由基线 233→239 |

### 3.4 返修（代码评审 + 首轮实机之后）

| 位置 | 改动 |
|---|---|
| `handlers.py:583` / `:898` | 新增 `_req_dorm_room`；`Friend/dormInfo` 只在请求显式带 `dorm_id` 时更新 `DORM_CUR_ROOM_KEY`，无参 dormInfo 不再落盘、不会把刚选中的 2 号房覆盖回 1；`Index/home:3279` 仍按 `_dorm_current_room` 判断红点 |
| `handlers.py:5699` | 新增 `_gasha_resp_row`；`gashaRefresh/gashaReset` 响应（`:6190/:6233/:6272/:6307`）把更新后的池行摊到顶层（`gasha_id` int、`can_reset` bool、`gasha_content/gasha_reward/gasha_area/last_refresh_time`） |
| `handlers.py:13510/13536`、`:16218/16228-16232` | `Mission/teamMove` 对 `if_random=1` 的随机地格（mission 5 spot 89）调用 `_settle_spot_capture(mid, skip_random=True)`，本次不落占领；没有占领变化时直接返回纯 `{"ap":N}`（不再带空 `new_spot_change`），与实机 `:161867` 成功触发 `Friend/teamGuns` 的 77B 响应同形 |
| `tools/verify_plan2.py:1201/1455/1493/1795` | 增加断言：无参 dormInfo 不写盘、gashaReset/gashaRefresh 顶层带池行、mission 5 spot 89 teamMove 不提前占领且不返回 `new_spot_change` |
| 进程 | 已重启：当前 PID 4736（`python gfserver.py`，StartTime 2026-10-23 12:58:48）监听 127.0.0.1:80/443；`handlers.py` mtime 11:24:35，进程晚于代码，确认加载本轮代码（本阶段用 `Get-CimInstance`/`netstat` 复核） |

---

## 4. 仍未解决 / 阻塞 / 未覆盖

### 4.1 失败与阻塞

1. **条目 9（fail）**：客户端 `DeploymentController.MoveTeam` 空引用，随机事件/友军面板分支未进入。服务端已确认：spot 89 `if_random=1`、`teamMove` 响应 77B 纯 `{"ap":1}`、未提前占领。下一步需客户端堆栈与 `MoveTeam` 反汇编；可换关卡/随机格复现，确认是否与 AP、队伍弹药或响应字段缺失相关。满补给变体因客户端 BACK 卡死未覆盖。
2. **条目 10（blocked）**：完全由条目 9 阻塞。`Friend/teamGuns` 的 schema（预设枪行 `user_id=0` + 合成实例 id、好友枪行直接转发 L1 字符串型 `team_info`、`fairy_with_friend_info` 的 `{好友id:[{type:1},{type:2}]}` 形状）仍只有反汇编推断，未实机确认。
3. **条目 12（fail）**：服务端口径正确，但客户端（a）切宿舍不上报 `dorm_id`，（b）即使 `build_coin_flag=1` 也不渲染红点。属客户端缺口，需改 APK/客户端逻辑；服务端已无进一步可改项。三态验收（收 1 号房→进 2 号房→收完）未取得证据。

### 4.2 未覆盖的验收点

- `destination×1.5`：本轮 `destination=false`，未命中。
- 1500341 / 1500345 融合自选开箱：未实机（仅 item38 单元级 PASS）。
- `gashaRefresh` 服务端 72h 冷却分支：实机客户端在冷却内不发请求，分支只做代码核对。
- 夜战 `night_spots.belong` 字符串：仅代码 + 响应字节数推断，未逐字读取响应体。
- `Friend/teamGuns` 预设/好友梯队 schema：条目 10 阻塞，未实机。
- 满补给后走随机格：客户端 BACK 卡死，未完成。
- BOSS 已收集但 `can_reset=0` 时的完整重置路径：条目 4 复测用 `can_reset=1` 前提，`_gasha_boss_captured` 分支未实机。

### 4.3 代码评审遗留（本轮未修，按严重度）

| 严重度 | 问题 | 位置 |
|---|---|---|
| medium | 普通/免费抽取候选为空（池抽干）时仍先扣满 `num` 次费用再 break；`_gasha_roll_area` 最后回退 `list(content)` 会把 BOSS 重复填成三格 | `handlers.py:5818-5993`、`:5416-5465` |
| medium | `_apply_ally_set` 把 `spot_act_info` 行 `belong` 改成 1，但未同步 `_battle_belong()`；同一响应的 `new_spot_change` 仍按旧归属给出 `belong=3` | `handlers.py:16883-16949`、`:15561 _spot_change_for` |
| medium | 部分地图前两个 `ally_team_id` 在 5061 中 `guns` 为空（17 张图），`Friend/teamGuns` 返回 0 条预设枪行 | `handlers.py:17952 _preset_ally_team_ids`、`:17981 _preset_gun_rows` |
| medium | `mission_start` 仍忽略 `sangvis_spots/squad_spots`，铁血/小队编队不会生成带 `sangvis_team_id/squad_instance_ids` 的 spot 行 | `handlers.py:15920-15950` |
| medium | 对 `kind=sangvis` 的箱子，`select_list` 为空/键未识别时 `picks` 为空 → 走非自选分支扣箱但不发单位（4334/4335/4339 的 prize_info 行是空行） | `handlers.py:18660-18670` |
| low | `Friend/teamGuns` 的 `mid` 让残留 `mission_id` 优先于 `deploy_mission_id`，随机格在 startMission 前请求时可能取错图 | `handlers.py:17974` |
| low | `_selection_entries` 对裸整数（如 `select_list.sangvis=2004`）调 `.items()` 抛 `AttributeError` | `handlers.py:18546-18580` |
| low | `_attach_ally_spot_rows` 补建友军行时 `if_random` 用 `_BATTLE['mission_id']`，而 `mission_start` 先调它、后写 `mission_id` | `handlers.py:14024`、`:15920` |
| low | `_gasha_row` 的 `gasha_reward` 直接拼 `pid:sid`，多选行（`reward_type=2`，`sangvis_id` 含逗号）会拼出坏 CSV；当前三个有效池无多选行 | `handlers.py:5628` |
| low | `battle_state.json` 曾被评审阶段的进程内演练改写（原 SHA 无法还原），后经 abort 清空为 `mission_id=5 / last_result=None / captured_spots=[]`；实机前建议按需重置 | `server/data/battle_state.json` |

### 4.4 既有风险与数据边界

- 旧 L1 的 `gasha_area` 不会自动迁移；本账号 154 池 18 个条目均已收集/已拥有，重置/刷新只能回退取非 BOSS 条目。
- 队伍加成只对新出发行生效；旧行/无 `team_bonus` 快照的行按 1.0（不回算历史奖励）。
- 中途 `item_ids` 数量按 `base//10` 后再乘 `mid_factor`；`_scale_package` 也会缩放奖品自带的 `item_ids`（14101–14144 当前 `item_ids` 为空，无实际影响）。
- 宠物地形匹配用「宠物偏好地形 ∩ 区域地形」非空即算匹配（狗 pref 含 valley，故区域 2/4 都算匹配），与计划常量表一致但实机表现未验证。
- `gashaDraw` 成功时 `prize_info=[]`、单位只走 `sangvis_info`，`sangvisPrize` 里又是同一行实例 id；若客户端把 `sangvisPrize.sangvisGunInfo` 也注册进 `tBaseDatas`，仍可能复现「数据中存在重复id」。
- `giftbox_open` 的 sangvis 响应在多选/`open_num>1` 时用逗号串，客户端多值解析口径未实机确认。

---

## 5. 最终门槛输出

本阶段执行（命令与输出原文）：

```text
$ cd D:/claude/gf/gfserver && python tools/verify_plan2.py
...
[PASS] 30 探索归来四项馈赠 — ...
[PASS] 31 探索中途区域池+装备 — ...
[PASS] 32 探索邮件合并（字符拆分修复） — ...
[PASS] 33 探索人形/宠物/目的地倍率 — ...
[PASS] 34 电池红点按当前房间 — ...
[PASS] 35 收归三格资格过滤 — ...
[PASS] 36 收归结果渠道/补偿/失败列表 — ...
[PASS] 37 收归重置/刷新/72h/BOSS 图鉴 — ...
[PASS] 38 融合势力自选（1500340/41/45） — ...
[PASS] 39 地图额外列 ally_team_id/random_get — ...
[PASS] 40 Friend/list 与 Friend/teamGuns — ...
[PASS] 41 友军落位（allyMysideSet/reinforceAllyTeam/ally_spots） — ...
[PASS] 42 回合占领结算与 teamMove 行合并 — ...
[PASS] 102 语法编译（只读） — ...
[PASS] 103 路由/函数静态基线 — AST @handler 路由=239，dups=[]，bad_arity=[]；HANDLERS 载入=239。
[PASS] 104 无出站 HTTP 调用 — ...
[PASS] 101 只读性：L1/日志/战斗态 SHA256 前后一致 — ...
TOTAL=46 PASS=38 FAIL=0 SKIP=8
L1_UNCHANGED=True
SHA256_BEFORE l1.json 54cf7546635bbb97f83e9391acbe3461298521d7fc45d7e2b724d94a535dbf77
SHA256_AFTER  l1.json 54cf7546635bbb97f83e9391acbe3461298521d7fc45d7e2b724d94a535dbf77
SHA256_BEFORE l1.changes.log bce2582fdb6505bf3aa28978e1d8396ad3e249a89ecf19ec708df0048aec5d24
SHA256_AFTER  l1.changes.log bce2582fdb6505bf3aa28978e1d8396ad3e249a89ecf19ec708df0048aec5d24
SHA256_BEFORE battle_state.json 6181b8a592804830a0cf0a57e3d1904dcb2f154379db6582a4dad7c54cbe1eb2
SHA256_AFTER  battle_state.json 6181b8a592804830a0cf0a57e3d1904dcb2f154379db6582a4dad7c54cbe1eb2
$ echo $?
0
```

- 门槛结果：**exit=0**；`TOTAL=46 PASS=38 FAIL=0 SKIP=8`；L1/日志/战斗态 SHA256 前后一致。
- 附加（返修阶段已跑，本阶段未重跑）：`python -m py_compile server/handlers.py server/gfserver.py server/state.py tools/verify_plan2.py` → `COMPILE_OK`；`python tools/_verify_gasha.py` → `RESULT: ALL_OK`。

---

## 6. 清理统计

- 清单：`docs/screenshot_cleanup_manifest_r5.txt`（`path|bytes|mtime` + 汇总）。
- 范围与结果：
  - `gfserver/docs/shots_r6/*.png`：**530 个，854,412,831 字节**（删除前统计）。
  - `gfserver/server/_s*.png`：0 个（不存在）。
  - `gfserver/server/logs/_final_client*.png`：0 个（不存在）。
- 保护项（未触碰，删除前后哈希一致）：`gfserver/tools/*.png`（96 个）、`gfserver/tools/_art`、`gfserver/tools/_batch1`（合计 102 个文件）、`gfserver/docs/shots_r4`、`gfserver/server/logs/_final_client*.jpg`（8 个）。
- 删除后 `docs/shots_r6` 仅保留 `.mimosa` 子目录（不在 PNG 范围内）。

---

## 7. 结论

本轮 12 项中 9 项通过（其中条目 4 经返修复测转通过），2 项失败（9、12），1 项阻塞（10）。服务端三批修复与返修均通过 `verify_plan2` 全量门槛（46 项，38 PASS / 0 FAIL / 8 SKIP）且只读性 SHA 不变。剩余失败均指向客户端：条目 9 的 `MoveTeam` 空引用、条目 12 的红点渲染与 `dorm_id` 上报；条目 10 因 9 无法验证。代码评审遗留的 5 个 medium 问题（池抽干扣费、友军归属同步、0 枪预设、`sangvis_spots` 未解析、空自选扣箱）已在本报告列明，未在本轮扩大改动。
