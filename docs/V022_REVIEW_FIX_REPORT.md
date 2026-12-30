# v0.2.2 外部审查问题修复与收口报告

- **日期**：2026-12-30
- **基线分支 / commit**：`v0.2.2-merge-peer` / `821ad4c2`（v0.2.2 热修版，只以安卓本地服务端为基线）
- **工作区状态**：仅工作区修改，**未 `git commit` / 未 `git push` / 未发布 / 未改版本**；暂存区为空；未切换/合并分支
- **最终判定**：`finalOk=true`（收口终验 `approved=true`，`blockingProblems=[]`，另附 2 条非阻断建议）

---

## 1. 结论摘要

### 1.1 确认并修复（8 项，全部通过最终机器门与独立复核）

| # | id | 问题 | 最终状态 |
|---|----|------|----------|
| 1 | `quest-claim-atomic` | 任务领奖账本与主档非原子 | 已修 |
| 2 | `gamesetting-null` | 新号 `user_game_setting` 为 null 时 `Index/gameSetting` 抛 TypeError | 已修 |
| 3 | `expired-mail` | 过期普通/全服邮件仍展示且可领取（含 type 10 主线） | 已修 |
| 4 | `savepack-contract` | 三端存档清单与 `meta.json` 契约不一致 | 已修 |
| 5 | `export-snapshot` | 管理台导出逐文件读取、无写入排空快照 | 已修 |
| 6 | `sangvis-chip-quick` | 铁血芯片快速开发/完成钻石计费错误、余额不足仍完成 | 已修 |
| 7 | `uniform-order` | 制服购买 `mall_ids` 解析为空；旧格式多件只处理首件且无整单事务 | 已修 |
| 8 | `route-audit-scan` | 路由审计拆包后漏扫 `handlers_impl`；缺静态表未提示覆盖率未验证 | 已修 |

> 注：第 4、5、8 项在服务端实施子阶段曾因白名单限制标为阻塞；随后由「存档/审计实施」阶段在 `tools/**`、`server/gfserver.py` 完成修复，最终机器门与独立复核均通过。

### 1.2 误报保留 / 待核实（未改代码、未改旧测试断言）

- **`wish-quick-cost`（普通锚定快建扣券）**：按外部审查原判为误报保留，**未改代码、未改旧测试**（`server/handlers_impl/sangvis.py:2388-2390`、`:2564`、`server/handlers_impl/index.py:1149` 及 `tools/regression_check.py:8106` 起的 `t_v023_wish_quick_cost_and_invalid` 均未触碰）。但后续 P2 复核发现与「无条件 `special_develop_quickInput × 槽数`」相反的客户端分支证据，详见 §2.2，结论应按「保留现状、待维护者按反汇编/实机裁定」理解，不能简单写成「完全无误报」。
- **P2 `p2-main-placeholder`（登录预建主线占位行）**：**待核实**，保留现状，未批量删除、未改展示、未改既有测试（详见 §2.3）。
- **P2 `p2-automission-team`（自律队伍不足只记日志不拦截）**：**待核实**，保留现状，未改 `train.py` 与既有测试（详见 §2.3）。

### 1.3 复核返修（1 项，已修）

- **`review-test-isolation`**：复核脚本 `tools/test_v022_review_contract.py` 曾把真实 `server/` 加入 `sys.path` 并 import 真实 `gfserver`、读取真实存档；已改为「合成 server 副本 + 隔离子进程 + audit hook 断言」，实测主进程与子进程均 0 次打开真实存档路径，测试 7/7 通过（详见 §2.4）。

### 1.4 机器门与独立复核

- **最终机器门全部通过**：`py_compile=0`；隔离 `regression_check` exit=0（**310 通过 / 0 失败 / 310**，基线 300 + 新增 10）；历史契约门 `Historical failures=6`（与基线 6 持平，exit=1 为基线既有状态）；`savepack_selftest=0`；`route_scan=0`（handler 519）；`route_cli_missing_static=0/warned=true`；`test_file_only_adds=true`（删除旧行 0）；`local_ui_unchanged=true`；`branch_ok=true`（`v0.2.2-merge-peer`）。
- **独立复核**：`approved=true`，无阻断问题；2 条非阻断建议（见 §5.2）。
- **未覆盖事项**（见 §5.1）：APK 未重建；MuMu 真机 UI 未实机验证；PR #4 未合并/未触碰。

---

## 2. 外部审查 bug 逐项表

> 行号已由本报告在最终工作树中逐条核对（`grep -n` / `awk` 只读检查）。验证证据中的测试与命令为各实施阶段及收口流水线的实际执行结果；报告员本轮未重复执行完整门（见 §4.1 说明）。

### 2.1 逐项总表

| id | 问题 | 源码位置（file:line） | 最终状态 | 验证证据（测试 / 命令 / 输出摘要 / 改动文件） |
|----|------|----------------------|----------|-----------------------------------------------|
| `quest-claim-atomic` | 任务领奖账本（独立 JSON）与主档非原子：主档写失败仍记已领 | 账本键 `server/handlers_impl/quest.py:702`；读取/写入/镜像 `quest.py:706-747`；旧文件迁移 `quest.py:750-766`；`_quest_claimed_ids` 支持 `d` `quest.py:790-798`；`_weekly_accum_baseline` 支持 `d` `quest.py:821-827`；展示侧传 `d` `quest.py:1180/1227/1269`；领奖 apply 内读 L1 账本 `server/handlers_impl/index.py:2958`；发奖 + `weekly_accum` 后写 `_d` `index.py:2991-3003`（保留 `return made, total, already` 三元组 `:3003`）；仅 `state.mutate` 成功后或 `CommittedAuditError` 后镜像旧文件 `index.py:3005-3015`；`Index/index` 响应剔除 `_quest_claim_ledger` `index.py:4872` | 已修 | `t_v022_quest_claim_atomic` PASS（含主档写失败重试、连领 10 次、双请求并发）；既有 `t_daily_weekly_claim_handlers_response_int`、`t_all_quests_claim_handler_response_int`、`t_weekly_accum_value_rules`、`t_weekly_accum_apply_claim_sync_item`、`t_quest_claim_returns_already` 等 PASS；改动文件 `quest.py`、`index.py` |
| `gamesetting-null` | 新号 `user_game_setting` 为 null/坏类型时 `Index/gameSetting` 抛 TypeError | `server/handlers_impl/quest.py:1913-1926`（`:1918-1922` 非 dict 归一为 `{}`，合法旧 dict 原样保留；`:1924` 仍以 JSON 串写入 `settings`；`:1926` 响应仍为明文 `[]`） | 已修 | `t_v022_gamesetting_null` PASS（null/missing/str/list/int、旧档保留 extra、重登及网关 ack）；改动文件 `quest.py` |
| `expired-mail` | 过期普通/全服邮件仍展示且可领取（含 type 10 主线） | 共享判定 `server/handlers_impl/common.py:275-305`（缺失/空时间字段不限；存在边界要求 `start<=now<=end`）；展示过滤 `common.py:440-449`（`:448`）；领奖统一拒领 `server/handlers_impl/battle_settle.py:5364-5370`（`:5369`，在任何写入/修改 `if_received`/余额之前返回 False）；type 14/21/10 原有收据与幂等逻辑保留（`battle_settle.py:5430` 起 `_grant_mail_inner`） | 已修 | `t_v022_expired_mail_display_and_single`、`t_v022_expired_mail_mainline`、`t_v022_expired_mail_bulk_claim` PASS；既有 `t_get_resource_in_mail_alias`、`t_main_mail_claim_once`、`t_claimed_medal_mail_is_removed`、`t_seven_supply_*`、`t_r28_seven_*`、`t_r29_seven_referenced_package`、`t_r30_seven_mixed`、`t_acc22_main_mail_claim_replace`、`t_acc24_batch` 等 PASS；改动文件 `common.py`、`battle_settle.py` |
| `savepack-contract` | 三端存档清单与 `meta.json` 契约不一致（旧 PC 8 项、无 `meta.json`、缺第 9 项） | 9 项契约 `tools/savepack/contract.py:15`（`QUEST_LEDGER_PATH`）、`:21-31`（`PACK_FILES`，仅 l1 required，`data/quest_claim_ledger.json` optional）；工具文档 `tools/savepack/__init__.py:3-19`；`auto.py:76` 注释；`tools/savepack/packer.py:208-239`（`_legacy_meta` 现算 sha256/bytes/count/uid 并标 `legacy_no_meta`）、`:242-258`（`read_pack` 缺 meta 明确报错）、`:261-263`（`read_legacy_pack`）、`:267-286`（`check_pack(allow_legacy=)`）、`:352-376`（`unpack_pack(allow_legacy=)`）；管理台导出 `meta.json` `server/gfserver.py:1007-1042`（format=gfsave-1/source=local/uid/files(sha256,bytes,count,origin)/file_count/total_bytes），`:1044-1062` 写 9 契约 + `meta.json`；自测 `tools/savepack/selftest.py:1188-1253`（S20 旧 PC 8 项/管理台 9 项无 meta 包与新包双向读取）；Android `AccountSlots.java:355-364` 未改，按 CONTRACT 白名单忽略 `meta.json` | 已修 | `tools/test_v022_review_contract.py` 的 `savepack-contract` / `savepack-roundtrip` / `savepack-admin-export` / `savepack-old-pack-compat` 全部 PASS；`savepack/selftest.py --quick` SELFTEST PASS（S1–S20）；改动文件 `contract.py`、`packer.py`、`selftest.py`、`__init__.py`、`auto.py`、`server/gfserver.py` |
| `export-snapshot` | 管理台导出/capture 逐文件读取、无写入排空快照，与领奖等跨文件写交错 | 快照保护 `server/gfserver.py:942-974`（`_local_drain_owned_by_current_thread` `:942-945`、`_admin_save_snapshot_guard` `:949` 起：未持排空则 `_begin_account_drain` + `state._lock`；已持本地排空只补可重入 `state._lock`，避免嵌套排空死锁）；`_admin_snapshot_save_files` `:977-1041`；`_admin_export_zip` `:1044-1062`（锁内读字节与 uid，释放锁后压缩并内置 `meta.json`，签名与 `(name,payload,included)` 三元组不变）；`serve_admin` 排除预占 `:2741-2743`、`:2776-2779`；`AccountDrainBusy` 透传 409 `:3121-3127`、`:3149-3158` | 已修 | `t_v022_export_snapshot` PASS（交错钩子改盘仍 L1/账本同代、文件名 uid 与包内一致、capture 同链路、apply 自动备份真实 `_admin_export_zip` 无嵌套排空报错）；`t_admin_slot_backup_any_account` PASS（patch 拦截仍生效）；改动文件 `server/gfserver.py` |
| `sangvis-chip-quick` | 铁血芯片快速开发/完成按 `min(余额, 应付价)` 扣钻，余额不足仍完成 | `server/handlers_impl/sangvis.py:194`（预算 `quick_gems`）；`:213-219`（材料/电池扣减前检查 `have_gem < quick_gems` 整单返回 `no-gem`，零变动）；`:247-248`（足额按应付价扣钻）；`:321-329`（finish quick 钻石不足在发芯片/移除 act 前返回，足额扣款后入库并移除 act）；非 quick / 材料不足旧语义未动 | 已修 | `t_v022_sangvis_chip_quick` PASS（0/少 1 拒单、富余足额、非 quick、材料不足旧语义、重复 finish 幂等、未到期/到期普通完成）；改动文件 `sangvis.py` |
| `uniform-order` | 制服购买 `mall_ids` 解析为空；旧格式多件只处理首件且无整单事务校验 | `server/handlers_impl/shop.py:1278-1361`（`_mall_req_ids` 增加 `mall_ids`，支持数组 id/对象、逗号串、JSON 串、对象映射及旧 `mall_list/mallList/mall_data/mallData`；仍不接受 `itemId`）；`:1399-1507`（`mall_buy_uniform` 先逐项校验存在/制服/未拥有/同单重复/总价，再在 `_mall_mutate(state.mutate_if)` `validate` 锁内复查余额与已拥有，失败零变动）；`:1511` 起 `mall_buy_vehicle_skin` 原有 skin 列与可发奖励列拒绝检查未放宽 | 已修 | `t_v022_uniform_order_mall_ids`、`t_v022_uniform_order_atomic`、`t_v022_uniform_order_concurrent` PASS（含各形状、itemId 拒绝、载具皮肤拒绝、整单零变动、重复/并发只成交一次）；改动文件 `shop.py` |
| `route-audit-scan` | 路由审计默认只解析入口 `handlers.py`，拆包后漏扫 `handlers_impl`；缺静态表未提示覆盖率未验证 | `tools/route_audit.py:237-261`（`_handler_source_files` 扫描入口 + 同目录 `handlers_impl/*.py`，传入 impl 内文件则扫其目录全部 `*.py`）、`:264-286`（逐文件 AST + set 去重）；缺静态表 `:719-735`（打印含路径的「客户端覆盖率未验证」，继续统计后返回 0）、`:755-759`（JSON 增加 `coverage_verified=false` / `static_missing_reason`）、`:768-803`（缺静态表时仅显式 `--out/--json-out` 才写出，不覆盖默认 docs）、`:486-488`（md 标注未验证）；内联端点同时扫 `serve_gateway` 与拆出的 `_serve_gateway_action` | 已修 | `tools/test_v022_review_contract.py` 的 `route-audit-scan` / `route-audit-missing-static` / `route-audit-with-static` PASS；`read_server(server/handlers.py, server/gfserver.py)` 得 handler 519、PLAIN_ACK 130、网关内联 21/4，含 `Index/gameSetting`、`Sangvis/developChip`、`Mall/buyUniform`；传 `server/handlers_impl/quest.py` 同为 519；缺静态表实跑 exit=0、输出 handler 519 / 网关内联 25 / PLAIN_ACK 130 且未改 docs；改动文件 `tools/route_audit.py` |
| `wish-quick-cost` | 普通锚定快建扣券（审查文档 P1，原判误报） | `server/handlers_impl/sangvis.py:2388-2390`（`_wish_quick_input`）、`:2564`（`quick_cost = n * _wish_quick_input() if quick else 0`）；`server/handlers_impl/index.py:1149`（heavy ? 1 : n×config）；固定测试 `tools/regression_check.py:8106` 起 `t_v023_wish_quick_cost_and_invalid` | 保留现状、未改代码/未改旧测试；初判误报依据与后续相反证据并存，结论待核实 | **未改任何代码与旧断言**（`git diff` 未触碰上述行；`t_v023_wish_quick_cost_and_invalid` 未修改）。详见 §2.2 |
| `p2-main-placeholder` | 登录预建主线占位行（P2 待对照） | `server/handlers_impl/battle_settle.py:2647-2672`（`settle_main_missions_precreate` / `settle_main_missions_precreate_now`：缺行逐个建行，仅首个普通关 1-1 新行为 `is_open='1'`，其余 `is_open='0'`、`is_close='0'`；`:2670-2671` 仅 `added>0` 时 `state.save`）；调用点 `server/gfserver.py:3875-3876`（早于 `:3952` 的 `settle_mission_unlocks_now`） | **待核实**，保留现状未改 | 只读调查：固定回归 `tools/regression_check.py:12817-12889`、`:13010-13016`、`:13077-13107`、`:13227-13249` 断言该预建行为，与「识别/过滤/批量删除占位行」方向冲突；仓库内无 506 客户端登录渲染/过滤占位行的原生证据（仅 `docs/patches/connection_3060.lua:220-256` 主线胜利即时刷新）。详见 §2.3 |
| `p2-automission-team` | 自律队伍不足只记日志不拦截（P2 待对照） | `server/handlers_impl/train.py:89-95`（`need_teams = _mi_int(row, "team_count")`，不足仅 `print` 不拦截，后续仍 `state.mutate` 写 `auto_mission_act_info`） | **待核实**，保留现状未改 | 只读调查：5039 配置 `team_count` 取值仅 `{1,2}`、`month_team_count` 全 `{1}`；506 客户端 `AutoMissionInfo::isResourceEnough`（meta 62772）只检查四资源，`OnClickStartAutoMission`（meta 90970）在 `0x28f4738` 比较已选队伍数后不足走提示分支；但缺「服务端应返回何种拒绝响应、是否整单拒绝」证据，既有回归（`regression_check.py:10717-10887`）未覆盖不足队伍分支。详见 §2.3 |
| `review-test-isolation`（复核返修） | 复核脚本把真实 `server/` 加入 `sys.path` 并 import 真实 `gfserver`、读取真实存档 | `tools/test_v022_review_contract.py:168-230`（`_ADMIN_EXPORT_WORKER`：子进程 audit hook 记录 `open`/`io.open_code`/`os.listdir`/`os.scandir` `:190-197`，从 `sys.path` 移除真实仓库路径 `:209`，只 import 合成副本 `gfserver` `:212` 并调用 `_admin_export_zip` `:219`）；`:233-241`（`_copy_server_py` 只复制 `server/*.py` 与 `handlers_impl/*.py`）；`:244-333`（合成契约数据、cwd=.tmp、断言子进程 `opened` 不含真实 ROOT/server 路径、且合成 `l1.json`/`battle_state.json` 确被打开） | 已修 | `python -B -X utf8 tools/test_v022_review_contract.py` → 7 通过 / 0 失败 / 共 7，EXIT=0；独立主进程 `sys.addaudithook` + `runpy` 运行整脚本 → `EXIT 0`、`REAL_SAVE_OPENS_IN_MAIN 0`（209 条审计事件）；合成副本探针 `REAL_SERVER_OPENS 0`；改动文件 `tools/test_v022_review_contract.py`（新增，untracked） |

### 2.2 `wish-quick-cost` 专项说明（客户端反汇编证据与「未改代码/未改旧测试」）

**处理结论**：**未改任何代码、未改任何旧测试断言**。`server/handlers_impl/sangvis.py:2388-2390`、`:2564`、`server/handlers_impl/index.py:1149` 保持基线原样；`tools/regression_check.py:8106` 起的 `t_v023_wish_quick_cost_and_invalid` 未改动。

**（A）原判「误报」所依据的反汇编**：`RequestWishGunDevel.SuccessJsonHandleData`（meta=95802，VA `0x237de90`）在 `0x237e92c` 读取 `Data::GetInt('special_develop_quickInput')`，在 `0x237e9c4` 执行 `msub w1, w19, w22, w24`（`quickDevelop - 槽数 × special_develop_quickInput`）后调用 `UserInfo::set_quickDevelop`（`0x37812b8`），不按 `develop_type` 分叉；与固定回归 `t_v023_wish_quick_cost_and_invalid` 断言一致，故当时判定审查文档该条为误报并保留现状。

**（B）P2 复核补充的相反/否证证据**（`GF_META=memfix python -X utf8 tools/dis_one.py 95802 --max 1500 --str`，exit=0，1116 条指令；`tools/lit_slot.py --scan 95802`）：
- `0x237e718` `ldr w8,[x25,#0x44]`；`0x237e71c` `cmp w8,#1`；`0x237e720` `b.ne #0x237e73c`：**仅 `ifQuick==1`** 进入 `0x237e908` 起的 quickDevelop 扣减路径，非 quick 跳到 `0x237e73c → 0x237ec54`，不扣 `quickDevelop`。
- quick 路径：`0x237e728` `ldrb w8,[x9,#0x4c]!`；`0x237e730` `cbz w8,#0x237e908`；非 0 则 `0x237e734` `mov w22,#1`；为 0 则 `0x237e908-0x237e940` 调 `Data::GetInt`（`0x237e92c` 槽位 `special_develop_quickInput`），结果入 `w22`。随后 `0x237e97c` `UserInfo::get_quickDevelop` → `w24`；`0x237e984` `ldr w19,[x27,#0x40]!`（槽数）；`0x237e9c4` `msub w1,w19,w22,w24`；`0x237e9d0` `UserInfo::set_quickDevelop`（`0x37812b8`），**无余额检查、无下限 clamp**。
- `[x25+0x4c]` 为 `isGunBuild`：`RequestWishGunDevel..ctor`（meta 95800，VA `0x237d8e4`）在 `0x237da54-0x237da60` 由 `[x25+0x14] == 1` 置位；该字段来自 `FactoryWishGunData.CreateEventInfo`（meta 79161）解析 condition 的 `develop_type`（`lit_slot 0x03654f30='develop_type'`，`0x03654f8c str w22,[x23,#0x14]`）。
- 据此客户端口径为：`develop_type==1`（普通枪）quick 每槽扣 **1**；`develop_type==2`（重型枪）quick 每槽扣 `special_develop_quickInput`（`server/data/stc/game_config_info.json:2739-2742` 值为 10）。
- 这与现行服务端「所有 quick 一律 `n * _wish_quick_input()`」及固定测试 `t_v023_wish_quick_cost_and_invalid` 在事件 1850 `develop_type:1`（`regression_check.py:8121-8123`）下断言 `50-qi`（`:8208`）与 `50-2*qi`（`:8264-8265`）**相冲突**。

**处置**：由于该冲突涉及固定旧断言（只读）与需维护者裁定的客户端口径，按「不改旧测试、证据不足不硬改」约束，本轮与最终收口均**未修改** `sangvis.py`、`index.py` 计费逻辑及 `tools/regression_check.py`。建议维护者按 506 客户端反汇编 + 实机抓包裁定后再立任务处理（见 §5.2）。因此本报告不将该条写成「确认无误的误报」，而记为「保留现状、结论待核实」。

### 2.3 P2 两项专项说明（调查结论与未改原因）

1. **`p2-main-placeholder`（登录预建主线占位行）**
   - 证据：`server/handlers_impl/battle_settle.py:2647-2672` 对 `_main_missions_missing(d)` 缺行逐个调用 `_mission_user_row`（`battle_settle.py:1735` 附近，行模板默认 `is_open='1'`/`is_close='0'`）建行，并在 `:2657` 强制新行仅 `(1,0,1)` 为 `is_open='1'`、其余 `'0'`、`is_close='0'`；`:2670-2671` 仅 `added>0` 时 `state.save`。`server/gfserver.py:3875-3876` 在登录结算时调用，早于 `:3952` 的 `settle_mission_unlocks_now`。
   - 固定回归 `tools/regression_check.py:12817-12889`、`:13010-13016`、`:13077-13107`、`:13227-13249` 明确断言该补充行为（补 196 / 已有锁定+胜场只补 195 / 坏档补 196 / dict 坏档保留既有行），与「识别/过滤/批量删除占位行」直接冲突。
   - 跨端证据不足：仓库内仅见 `docs/patches/connection_3060.lua:220-256`（主线胜利即时刷新）与 `docs/RELEASE-NOTES-v0.2.2.md:55`（注明待实机验证）；没有 506 客户端登录响应中占位行如何展示/过滤的原生证据。只读统计：对 `server/content/player/l1.json` 按 `_main_story_index` 口径筛 5016，`mission_with_user_info` 2440 行，196 个主线 id 中 187 存在、9 缺失，说明缺行登录确会补锁定行。
   - **未改原因与结论**：外部审查将其列为 P2「待对照」并禁止批量删除未通关记录；既有断言只读。结论：**待核实，保留现状**，不改 `battle_settle.py`、`gfserver.py` 及既有测试；待取得 506 客户端登录渲染/过滤规则与设备验证证据后再决定是否过滤下发或迁移。

2. **`p2-automission-team`（自律队伍不足只记日志不拦截）**
   - 证据：`server/handlers_impl/train.py:89-95`：`need_teams = _mi_int(row, "team_count")`，`if need_teams and len(teams) < need_teams:` 只 `print` 不阻止后续 `state.mutate` 写 `auto_mission_act_info`；`len(teams)` 取 `_parse_team_ids` 列表长度（未去重）。
   - 5039 配置：`server/data/stc/_table_meta.json:161` 定义列含 `team_count`/`month_team_count`；`server/data/stc/5039.json` 3107 行，`team_count` 取值仅 `{1,2}`，`month_team_count` 全 `{1}`。
   - 506 客户端只读反汇编：`AutoMissionInfo::isResourceEnough`（meta 62772，VA `0x2a93a00`）只比较四资源，不含 `team_count`；`MissionSelectionEchelonController::OnClickStartAutoMission`（meta 90970，VA `0x28f4358`）在 `0x28f4710` 调 `AutoMissionInfo::get_teamCount`（meta 62760，VA `0x2a91a3c`），`0x28f4734` 取已选队伍集合数量，`0x28f4738 cmp w21,w0`、`0x28f473c b.le #0x28f4b68` 满足才继续，不足落入 `0x28f4740` 提示框分支（lang id `0x9d1c`），`RequestStartAutoMission` 构造在通过后的 `0x28f4db8`。
   - 证据缺口：`get_teamCount` 方法体在磁盘密文无指令输出，只能由调用点/方法名确认；仓库无「不足队伍时服务端应返回何种拒绝响应、是否必须整单拒绝」的官方服务端或实机证据；既有回归 `tools/regression_check.py:10717-10722` 的 mock row 不含 `team_count`，`:10724-10887` 用例用 1 支队伍或 `mid=1`（真实 5039 `team_count=1`），未覆盖不足队伍分支。
   - **未改原因与结论**：**待核实，保留现状**，不改 `train.py` 与既有测试。若后续实机抓包或官方服务端规则确认必须拒绝，可在任何 `state.mutate` 前按 distinct team 数校验并整单零变动拒绝（需另立任务并确认响应形状与回归覆盖）。

### 2.4 复核测试隔离返修说明

- 原问题：旧版 `tools/test_v022_review_contract.py` 直接把 `ROOT/server` 插入 `sys.path` 并 import 真实 `gfserver`，其模块级 `account_uid()`（`server/gfserver.py:1863` 附近）、`_load_account_generation()`（`:1796` 附近）与 `server/handlers_impl/battle.py:3743` 的 `_load_battle_state()` 会读取真实 `content/player/l1.json`、`.account-slots/generation`、`data/battle_state.json`，违反测试隔离要求。
- 修复：`tools/test_v022_review_contract.py:168-230` 新增 `_ADMIN_EXPORT_WORKER` 在隔离子进程中运行（audit hook 记录 `open`/`io.open_code`/`os.listdir`/`os.scandir`，从 `sys.path` 移除真实仓库路径，只 import 合成副本）；`:233-241` `_copy_server_py` 只复制 `server/*.py` 与 `handlers_impl/*.py`；`:244-333` `check_admin_export` 在 `.tmp` 下合成契约数据并以 `cwd=.tmp` 启动子进程，断言 `module_file`/`BASE`/`account_uid=12345`/`l1_file`/`generation_file` 均指向合成副本、子进程 `opened` 不含真实 `ROOT/server` 下任何路径、且合成 `l1.json` 与 `battle_state.json` 确被打开。原有 7 个 check 与全部导出断言（payload、`included` 9 项、zip 成员 9 契约 + `meta.json`、`packer.check_pack`、`meta.format/source/uid/files` 每项 `sha256/bytes/count`）完整保留，未删弱。
- 结果（返修阶段实测）：`python -X utf8 -m py_compile tools/test_v022_review_contract.py` → `PY_COMPILE_OK`；`python -B -X utf8 tools/test_v022_review_contract.py` → 7 通过 / 0 失败 / 共 7，`EXIT=0`；独立主进程 audit hook + `runpy` 运行 → `EXIT 0`、`REAL_SAVE_OPENS_IN_MAIN 0`、`TOTAL_AUDIT_EVENTS 209`；合成副本探针 `REAL_SERVER_OPENS 0`；运行前后真实存档 mtime 未变（l1 1797842734、mail 1798115794、battle_state 1798090244）。

---

## 3. 改动文件清单与关键改动说明

> 以下按最终工作树 `git status --short` / `git diff --numstat` 实际核对（报告员本轮实跑，见 §4.1）。

### 3.1 本次任务修改的已跟踪文件（14 个，不含 `server/local_ui.py`）

合计 **1442 insertions / 166 deletions**（`git diff --stat` 全量含 `local_ui.py` 为 15 files、1620 insertions / 185 deletions，其中 `local_ui.py` 的 178+/19- 为任务开始前既有未提交改动，**不是本次修改**）。

| 文件 | +/- | 所属改动 | 关键改动说明 |
|------|-----|----------|--------------|
| `server/handlers_impl/quest.py` | +65 / -12 | 服务端实现 | `:702` `_quest_claim_ledger` 键；`:706-747` L1 账本读取/写入/提交后镜像；`:750-766` 旧文件迁移读取；`:790-798`/`:821-827` 展示侧与基线支持 `d`；`:1913-1926` `user_game_setting` 非 dict 归一 |
| `server/handlers_impl/index.py` | +27 / -9 | 服务端实现 | `:2946-2947` 引入账本函数；`:2958` apply 内读 L1 账本；`:2991-3003` 发奖 + `weekly_accum` 后写入 `_d` 并保留三元组返回；`:3005-3015` 仅提交成功后 / `CommittedAuditError` 后镜像旧文件；`:4872` `Index/index` 响应剔除内部账键 |
| `server/handlers_impl/common.py` | +35 / -2 | 服务端实现 | `:275-305` 新增 `_mail_time_open`；`:440-449` `_client_mails` 展示过滤过期邮件 |
| `server/handlers_impl/battle_settle.py` | +4 / -1 | 服务端实现 | `:19` import `_mail_time_open`；`:5364-5370` `_grant_mail` 单领/全领过期统一拒领且零写入（P2 主线占位预建 `:2647-2672` 未动） |
| `server/handlers_impl/sangvis.py` | +16 / -14 | 服务端实现 | `:194` 预算 `quick_gems`；`:213-219` 材料/电池前余额检查整单拒绝；`:247-248` 足额扣钻；`:321-329` finish quick 不足拒绝、足额扣款后入库并移除 act |
| `server/handlers_impl/shop.py` | +114 / -65 | 服务端实现 | `:1278-1361` `_mall_req_ids` 支持 `mall_ids` 及旧字段多件/多种形状（仍拒 `itemId`）；`:1399-1507` `mall_buy_uniform` 整单预校验 + `_mall_mutate` 锁内复查 + 整单扣钻发放 |
| `server/gfserver.py` | +130 / -15 | 存档/审计实现 | `:942-974` 快照保护（不嵌套排空）；`:977-1041` 快照内读契约文件字节与 uid；`:1007-1042` 合规 `meta.json`；`:1044-1062` 导出在保护后压缩并内置 `meta.json`；`:2741-2743`/`:2776-2779` export/capture 排除预占；`:3121-3127`/`:3149-3158` `AccountDrainBusy` 透传 409 |
| `tools/route_audit.py` | +100 / -33 | 存档/审计实现 | `:237-261` `_handler_source_files` 扫 `handlers.py` + `handlers_impl/*.py`；`:264-286` 逐文件 AST 去重；`:719-735` 缺静态表提示覆盖率未验证并继续、返回 0；`:755-759` JSON 增加 `coverage_verified`/`static_missing_reason`；`:768-803` 缺静态表时不覆盖默认 docs；内联端点同时扫 `serve_gateway` 与 `_serve_gateway_action` |
| `tools/savepack/contract.py` | +4 / -1 | 存档/审计实现 | `:15` 新增 `QUEST_LEDGER_PATH`；`:21-31` `PACK_FILES` 扩为 9 项（仅 l1 required，`data/quest_claim_ledger.json` optional） |
| `tools/savepack/packer.py` | +73 / -11 | 存档/审计实现 | `:208-239` `_legacy_meta`；`:242-258` 缺 meta 明确报错并提示兼容入口；`:261-263` `read_legacy_pack`；`:267-286` `check_pack(allow_legacy=)`；`:352-376` `unpack_pack(allow_legacy=)` |
| `tools/savepack/selftest.py` | +69 / -1 | 存档/审计实现 | `:1188-1253` 新增 S20：旧 PC 8 项 / 管理台 9 项无 meta 包与新包双向读取、`legacy_no_meta` 标记 |
| `tools/savepack/__init__.py` | +6 / -1 | 存档/审计实现 | `:3-19` 文档更新为 9 项契约与旧包兼容说明 |
| `tools/savepack/auto.py` | +1 / -1 | 存档/审计实现 | `:76` 注释 8 条 → 9 条契约文件 |
| `tools/regression_check.py` | +798 / -0 | 回归测试（只增不删） | 新增 10 条 v022 回归（`:23075`、`:23153`、`:23210`、`:23279`、`:23334`、`:23378`、`:23524`、`:23679`、`:23755`、`:23818`），注册于 `:23858-23867`；**删除旧行 0 条**，旧断言只读 |

### 3.2 本次新增的未跟踪文件

| 文件 | 说明 |
|------|------|
| `tools/test_v022_review_contract.py`（新增，614 行，untracked） | 复核契约测试夹具：7 个 check（savepack-contract/roundtrip/admin-export/old-pack-compat、route-audit-scan/missing-static/with-static）；含合成副本 + 隔离子进程 + audit hook（见 §2.4） |
| `docs/V022_REVIEW_FIX_REPORT.md`（新增，untracked） | 本报告 |

### 3.3 明确未改动的范围（按 `git status` / `git diff` 核对）

- `server/local_ui.py`：**任务开始前已有的未提交改动**（178+/19-，mtime `2026-12-30 13:42:50`，早于本轮实现/返修时间 15:05–16:13），机器门 `local_ui_unchanged=true`；**不是本次修改**，回退时也不应触碰。
- `android-server/**`、`docs/**` 既有已跟踪文件、`.gitignore`：`git diff --name-only` 均为 0 条。
- Mimosa 配置、`.zcode/**`：未改动（`.zcode/workflows/` 下的 untracked 文件非本次产生）。
- 未修改 `tools/test_v022_review_contract.py` 之外的既有复核脚本；未修改 `server/handlers_impl/train.py`；未修改 `server/state.py`。
- 暂存区：`git diff --cached --name-only` 0 条；未 commit / 未 push / 未切分支 / 未发布 / 未改版本。

### 3.4 既有未提交改动的说明（按要求保留）

任务开始时工作区已存在 `server/local_ui.py`、`tools/regression_check.py`（当时为既有测试增补）等未提交改动；本次实现/返修仅在其上追加白名单内改动，未还原、未覆盖既有改动。`tools/regression_check.py` 的既有基线 300 条断言逐条保留，新增 10 条为追加（numstat 798/0）。

---

## 4. 验证记录

### 4.1 说明：本轮（报告员）实跑与流水线机器门的区分

- **报告员本轮实跑（只读核对）**：分支/HEAD、`git status`/`git diff --stat`/`--numstat`/`--name-only`、暂存区、`docs`/`android-server`/`.gitignore` 未改、`local_ui.py` mtime、`tools/test_v022_review_contract.py` 行数、关键 `file:line` 符号核对、临时产物存在性检查与清理。
- **收口终验机器门与本轮各实施阶段测试**：由流水线/实施阶段执行，结果取自任务材料；**报告员本轮未重复执行**完整回归/isolated/历史门/savepack selftest/route CLI，也不把它们声称为本轮重跑结果。

### 4.2 修前红门（基线对照）

| 检查 | 命令 | 结果 |
|------|------|------|
| 基线回归 | 隔离副本 `python -B -X utf8 tools/regression_check.py` | 回归门：300 通过 / 0 失败 / 共 300（基线） |
| 修前新回归红门 | 隔离副本 `python -B -X utf8 tools/regression_check.py` | exit=1；回归门：300 通过 / **10 失败** / 共 310；新用例显示名：`v022-quest-claim-atomic`、`v022-gamesetting-null`、`v022-expired-mail-display-single`、`v022-expired-mail-mainline`、`v022-expired-mail-bulk`、`v022-export-snapshot`、`v022-sangvis-chip-quick`、`v022-uniform-order-mall-ids`、`v022-uniform-order-atomic`、`v022-uniform-order-concurrent` |
| 修前独立契约脚本 | `python -B -X utf8 tools/test_v022_review_contract.py` | exit=1（修前红门）；`redOk=true` |

### 4.3 最终机器门（收口终验，流水线执行；报告员未重跑）

| 检查 | 命令（实际执行形式） | 结果 |
|------|---------------------|------|
| 语法编译 | `python -X utf8 -m py_compile server/gfserver.py server/handlers_impl/index.py server/handlers_impl/quest.py server/handlers_impl/common.py server/handlers_impl/battle_settle.py server/handlers_impl/sangvis.py server/handlers_impl/shop.py tools/route_audit.py tools/savepack/*.py tools/test_v022_review_contract.py` | `PY_COMPILE_OK` / `py_compile=0`，exit=0 |
| 隔离副本完整回归 | 隔离副本内 `python -B -X utf8 tools/regression_check.py` | **回归门：310 通过 / 0 失败 / 共 310**（基线 300 + 新增 10），exit=0（`iso=0`），`regression=0` |
| 历史契约门 | 隔离副本历史契约校验 | exit=1，`Historical failures=6`，与基线 `Historical failures=6` 持平（未扩大），`historical=exit=1` |
| savepack 自测 | `TMP=<repo>/.tmp TEMP=<repo>/.tmp python -B -X utf8 tools/savepack/selftest.py --quick` | `SELFTEST PASS`（S1–S20 全 PASS，2.67s），exit=0，`savepack_selftest=0` |
| 路由审计扫描 | `python -B -X utf8 tools/route_audit.py ...` | exit=0，`route_scan=0`，`route_audit_handlers=519`（含 handler 519 / PLAIN_ACK 130 / 网关内联 21+4） |
| 路由审计缺静态表 | `python -B -X utf8 tools/route_audit.py`（静态表缺失） | exit=0，`route_cli_missing_static=0`，`warned=true`；输出含「客户端覆盖率未验证：找不到客户端静态表 …」，并完成 handler 519 / 网关内联 25 / PLAIN_ACK 130 统计；未覆盖默认 `docs/ROUTE_COVERAGE.*` |
| 测试文件只增不删 | `git diff --numstat tools/regression_check.py` | `798 0`（删除旧行 0 条），`test_file_only_adds=true` |
| local_ui 未变 | 哈希比对 | `local_ui_unchanged=true` |
| 分支未变 | `git branch --show-current` 等 | `branch_ok=true`（`v0.2.2-merge-peer`） |

### 4.4 分阶段实测（各实施/返修阶段执行，报告员未重跑）

- 服务端实施阶段：`python -X utf8 -m py_compile server/handlers_impl/quest.py server/handlers_impl/index.py server/handlers_impl/common.py server/handlers_impl/battle_settle.py server/handlers_impl/sangvis.py server/handlers_impl/shop.py` → `PY_COMPILE_OK`；`git diff --check` → `DIFF_CHECK_OK`；直接调用 9 条新回归函数（`t_v022_quest_claim_atomic`、`t_v022_gamesetting_null`、`t_v022_expired_mail_display_and_single`、`t_v022_expired_mail_mainline`、`t_v022_expired_mail_bulk_claim`、`t_v022_sangvis_chip_quick`、`t_v022_uniform_order_mall_ids`、`t_v022_uniform_order_atomic`、`t_v022_uniform_order_concurrent`）+ 25 条既有 quest/mail 相关用例全部 PASS（阶段内目标验证，不等于完整回归门）。
- 存档/审计实施阶段：`python -X utf8 -m py_compile server/gfserver.py tools/savepack/contract.py tools/savepack/packer.py tools/savepack/__init__.py tools/savepack/auto.py tools/savepack/selftest.py tools/route_audit.py` → `COMPILE_OK`；`python -B -X utf8 tools/test_v022_review_contract.py` → `review contract: 7 通过 / 0 失败 / 共 7`；`TMP/TEMP=.tmp python -B -X utf8 tools/savepack/selftest.py --quick` → `SELFTEST PASS`；直接调用 `t_admin_slot_backup_any_account`、`t_v022_export_snapshot` → PASS；缺静态表实跑 route_audit → handler 519 / 网关内联 25 / PLAIN_ACK 130，rc=0。
- 复核测试隔离返修阶段：`python -X utf8 -m py_compile tools/test_v022_review_contract.py` → `PY_COMPILE_OK`；`python -B -X utf8 tools/test_v022_review_contract.py` → 7 通过 / 0 失败 / 共 7，EXIT=0；独立 `sys.addaudithook` + `runpy` → `REAL_SAVE_OPENS_IN_MAIN 0`。
- 独立复核（最终）：`approved=true`，`blockingProblems=[]`；复核实测 `python -B -X utf8 tools/test_v022_review_contract.py` → 7/7 PASS，EXIT=0；真实存档 mtime 未变；`tools/regression_check.py` numstat `798 0`。

### 4.5 报告员本轮实跑核对（2026-12-30，只读）

| 命令 | 实测输出摘要 |
|------|-------------|
| `git branch --show-current` / `git rev-parse --short HEAD` | `v0.2.2-merge-peer` / `821ad4c` |
| `git diff --stat` | `15 files changed, 1620 insertions(+), 185 deletions(-)`（含既有 `server/local_ui.py` 178+/19-） |
| `git diff --numstat tools/regression_check.py` | `798 0` |
| `git diff --name-only -- android-server docs .gitignore \| wc -l` | `0` |
| `git diff --cached --name-only \| wc -l` | `0` |
| `stat -c '%y %n' server/local_ui.py` | `2026-12-30 13:42:50.812681100 +0800 server/local_ui.py` |
| `wc -l tools/test_v022_review_contract.py` | `614` |
| `git status --porcelain --untracked-files=all` | 15 个 modified（含既有 `server/local_ui.py`）；untracked 含 `tools/test_v022_review_contract.py`、既有 `.zcode/workflows/*`、`docs/index_resp_*.txt`、`docs/placeholders/*`、`tools/*.java|sh|py` 等（非本报告新增） |
| 关键符号核对（`grep -n`/`awk`） | `quest.py:702/730-766/790/821/1180/1227/1269/1913-1926`；`index.py:2946-3015/4872/1149`；`common.py:275/440-449`；`battle_settle.py:5364-5370/2647-2672`；`sangvis.py:194/213-219/247-248/321-329/2388-2390/2564`；`shop.py:1278/1399-1507/1511`；`gfserver.py:942-1062/2741-2743/2776-2779/3121-3127/3149-3158/3875-3876/3952`；`route_audit.py:237-286/486-488/719-803`；`contract.py:15/21-31`；`packer.py:208/242/261/267/352`；`selftest.py:1188`；`regression_check.py:8106/23075-23867` 均与报告一致 |
| 临时产物检查（清理前） | `.tmp/isolated/reviewv022`、`.tmp/isolated/reviewv022-tests`、`.tmp/review_route_missing.md`、`.tmp/review_route_missing.json` 存在；`.tmp/route_cov_missing.md`、`.tmp/route_cov_missing.json` 不存在 |
| 报告文件检查 | `ls docs/V022_REVIEW_FIX_REPORT.md` 清理前不存在（本报告新建，未覆盖既有 docs） |

---

## 5. 未覆盖 / 阻断与后续建议

### 5.1 未覆盖事项（明确未做）

- **APK 未重建**：本次仅工作区服务端/工具/测试修改，未触发 APK 构建，未做打包/签名/安装。
- **MuMu 真机 UI 未实机**：未在 MuMu 模拟器上做客户端 UI 实机验证（`docs/patches/connection_3060.lua` / `docs/RELEASE-NOTES-v0.2.2.md:55` 标注的即时刷新仍待实机验证）。
- **PR #4 未合并 / 未触碰**：按用户硬约束，严禁改 PR #4、未合并/未切分支/未 commit/未 push/未发布/未改版本。
- **完整回归与历史门**：报告员本轮未重复运行（结果取自收口终验机器门）；历史契约门 exit=1（Historical failures=6）为基线既有失败数，与基线持平，不是本次引入的回归，但也不是「0 失败通过」。
- **wish-quick-cost 与 P2 两项**：无实机/官方服务端规则佐证，均未修改，处于「保留现状/待核实」状态。

### 5.2 非阻断建议（收口复核提出，本轮未改）

1. **`tools/test_v022_review_contract.py:517`**：缺静态表用例只断言 `rc not in (0, 1, 2)` 时失败，即接受退出码 1/2；实现本身返回 0。建议后续改为明确断言退出码 `0`（非阻断）。
2. **`server/handlers_impl/shop.py:1479-1495`**：单条目 `num>1` 按总价扣款但只发一件制服；建议确认客户端是否允许该形状或按数量发放/拒绝（前轮非阻断建议，本轮未改）。
3. **`server/handlers_impl/quest.py:735-747`**：`_quest_ledger_mirror` 仅捕获 `OSError`/`ValueError`；若提交后 L1 内 `_quest_claim_ledger` 非 dict（`_quest_ledger_mirror` 已有 `isinstance` 防护，但如未来换盘/异常路径抛 `AttributeError` 未被捕获），建议扩大捕获或前置校验（前轮非阻断建议，本轮未改）。
4. **`server/handlers_impl/quest.py:750-766`**：`_quest_ledger_load` 对损坏/暂时不可读的 `data/quest_claim_ledger.json` 仍按空账本处理；当 L1 尚无 `_quest_claim_ledger` 的旧档首次领奖时，可能把可恢复旧账本当无记录（既有行为，非本次引入）。建议后续收紧为损坏/IO 异常拒发并留痕。
5. **`server/gfserver.py:977-989`**：`_admin_snapshot_save_files` 用 `except OSError: continue` 静默跳过不可读文件（包括 `l1.json`；旧实现 `zf.write` 会抛错 500）。若 `l1` 存在但瞬时不可读，会导出缺少 `l1` 且 `name=save-unknown-*` 的包；建议仅忽略 `FileNotFoundError`，其余上抛或至少 `l1` 读取失败即报错。
6. **`wish-quick-cost` 复核**：建议维护者按 §2.2 的 506 客户端反汇编（`ifQuick` 分支 + `isGunBuild`/`develop_type`）与实机抓包裁定；若客户端为准，普通锚定 quick 每槽 1 张、重型每槽 `special_develop_quickInput`，但会与固定断言 `t_v023_wish_quick_cost_and_invalid` 冲突，属需显式决策的测试变更，不应静默改旧断言。
7. **P2 两项**：若后续取得 506 客户端登录渲染/过滤规则（`p2-main-placeholder`）或自律队伍不足的官方拒绝响应/实机证据（`p2-automission-team`），可另立任务处理并补回归；本轮维持现状。

### 5.3 清理记录

- 报告员按任务要求以 Python `shutil.rmtree` 做真实路径校验后删除：`.tmp/isolated/reviewv022`、`.tmp/isolated/reviewv022-tests`（若存在）；删除 `.tmp/review_route_missing.md`、`.tmp/review_route_missing.json`、`.tmp/route_cov_missing.md`、`.tmp/route_cov_missing.json`（后两者本就存在检查为不存在，未创建）。
- 未删除本报告 `docs/V022_REVIEW_FIX_REPORT.md`；未删除其他 `.tmp` 文件；未触及任何源码/用户文件。

---

## 6. 回退方式

本次全部为**工作区修改，未提交、未暂存、未推送**。如需回退（本报告未执行）：

```powershell
# 1) 回退本次修改的 14 个已跟踪文件
#    注意：不要包含 server/local_ui.py（任务开始前已有的未提交改动，不属于本次变更）
git checkout -- server/gfserver.py server/handlers_impl/battle_settle.py server/handlers_impl/common.py server/handlers_impl/index.py server/handlers_impl/quest.py server/handlers_impl/sangvis.py server/handlers_impl/shop.py tools/regression_check.py tools/route_audit.py tools/savepack/__init__.py tools/savepack/auto.py tools/savepack/contract.py tools/savepack/packer.py tools/savepack/selftest.py

# 2) 删除本次新增的未跟踪文件（复核测试夹具 + 本报告）
Remove-Item -Force tools/test_v022_review_contract.py
Remove-Item -Force docs/V022_REVIEW_FIX_REPORT.md
```

- 说明：`tools/regression_check.py` 的既有 300 条基线断言与本次追加的 10 条 v022 回归均在工作区；`git checkout` 会一并恢复为 HEAD 版本（即移除追加的 10 条），请确认后再执行。
- 临时产物 `.tmp/isolated/reviewv022*` 与 `.tmp/review_route_missing.*` 已在收口清理阶段删除，无需回退。
- 本报告与 `tools/test_v022_review_contract.py` 均为 untracked 新文件，删除即回退，不影响既有 `docs/` 文件。

---

*报告生成：2026-12-30，基线 `v0.2.2-merge-peer` @ `821ad4c2`；最终机器门全通过，独立复核 `approved=true`，`finalOk=true`。*
