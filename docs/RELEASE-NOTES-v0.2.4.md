# v0.2.3 之后的 v0.2.4 发布说明

说明日期：2026-12-31；验证结果记录日期：2027-01-01。版本：`0.2.4` / `versionCode 6`。产物：服务端 APK `app-debug.apk`。基线为 v0.2.3 之后的合并版：在 v0.2.3（2026-12-31，`versionCode 5`）基础上合入 PR #5（合并提交 `f0fef7d9463d3f6a7bb5bfbb956f58a35f7505b6`），并完成资源 190333 重建、快捷设置页修复与升级设备历史遗留账本键的启动校验修复。

## 本版内容

### 1. 合并 PR #5：服务端玩法、战斗、经济、图鉴、活动与工具

- 合并提交 `f0fef7d9463d3f6a7bb5bfbb956f58a35f7505b6`（合并 `9822f22604285406cc39cd5677291561bc32b7b3` 到 main，保留 main 上的 v0.2.3 / `capture0.usm` 修复与本地完整 Android 宿主）。按 `git show --stat f0fef7d`，相对合并前修改 78 个文件、+41,624 / -7,694 行。
- 新增 9 个 handler 模块（`server/handlers_impl/`）：
  - `battle_field.py`（地图机关、跨层移动与战场效果）
  - `bingo_vote.py`（宾果与投票）
  - `breakout.py`（突围）
  - `event_routes.py`（活动状态转接）
  - `minigame_t2.py`（小游戏 T2 / VA-11）
  - `roast_event.py`（烤肉活动）
  - `rogue_card.py`（卡牌 / 迷笼）
  - `target_train.py`（靶机训练）
  - `zlsr_event.py`（雪浪与活动）
- 新增静态注册 10 条（按合并后 `server/handlers_impl/` 的 `@handler` 声明核对）：`Bingo/choose_num`、`Bingo/random_num`、`Bingo/tasklists`、`Bingo/user_bingo_info`、`Event/bikiniVote`、`Event/bikiniVoteResult`、`Index/setFunctionControl`、`Mission/avg`、`Mission/weakResetCampaign`、`Squad/quickFix`。
- 按 PR #5 合并说明（`.tmp/pr5_body.md` 第二、三节）与合并 diff 合入的主要服务端改动：
  - 战斗、占点、地图与结算：按实例选择目标与下一跳、回合末占领与回合初合围、战中增援与 Boss 血量、主线推进与首通结算、战果与任务去重等；
  - 五章（溯源回归 / 虚粒子对 / 零态潮汐 / 静默沙盘 / 铁雨礼赞）与 19 名人形（407–425）的获取、制造池、商城补齐与活动任务；
  - 经济、养成与发奖：前线协议、商城限购与货架、指挥官制服、首充 6 元档（离线模拟）、制造与快速制造、扩编 / 锁定、邮件 / 装扮 / 黑卡 / 采购、融合势力与战区、模拟作战 / 报告书 / 资料室；
  - 图鉴级别奖励、停服后新版图鉴（图鉴数据与界面脚本）、主页 / 好友 / 表现层修正；
  - 工具与测试集：图鉴数据生成与候选打包、隔离回归、战斗账务与登录重放用例等（合并新增 `tests/`、`tools/` 下对应文件）。
- 说明：以上为 PR #5 源码合并内容；PR #5 合并说明第一节自带的离线验收数字属于 PR #5 作者的验证口径，不等同本版复跑或实机验收结果。

### 2. 活跃 Lua 热修更新与资源 190333

- 按 PR #5 合入的 Lua 源（`docs/patches/` 与 `tools/patch_active_lua.py`、`tools/build_illustratedbook_candidate.py` 等）重建活跃 `asset_textlpatch.ab` 与清单 `ResConfigLocal` 至 `resVison=190333`：
  - 新增图鉴脚本 `3060/IllustratedBookData`（559,715 B）与 `3060/IllustratedBook506`（44,996 B）；
  - 更新活跃 Lua：`3010/AppstoreLog`、`3010/PassBuyPassBoxController`、`3020/CommonCombatSettlementController`、`3060/CommonAudioController`、`3070/WebCameraManager`、`collaboration/Va11/CafeGunMemoirListController`、`3060/ConnectionController`、`3010/GunData` 等，`PatchList` 同步挂载结算与两项图鉴脚本并移除旧 AVGPic 挂载 1 处；
  - 活跃 Lua 脚本 52 项，音频清单保持 987 行。

### 3. 首充 6 元档页面两图补齐

- PR #5 的 6 元首充档为离线模拟充值（`Mall/gemToGiftbag` 分流 98001 至 `_offline_recharge`），不涉及真实支付。
- 本版补齐首充 6 元档页面所需两图（`server/data/cdn/`）：
  - 入口横幅 `recharge_20180330.png`：502×220，126,208 B（采用官方 CDN 现有低清版本）；
  - 详情页 `934d99ca5ea269c0_draw_210630001.png`：1423×928，1,126,590 B（采用官方 CDN 现有版本）。
- 两图采用官方 CDN 现有版本（用户 2026-01-01 决定）。与 PR #5 作者验证的 1004×440 / 1488×917 版本尺寸与比例不同；本版 MuMu 实机未找到「首充奖励」入口（见「验证范围」D 项），首充页面 UI 适配未在实机验证。
- `_RECHARGE_ART` / `t_recharge_art` 期望已按上述两图同步并复验通过。
- 交付方式：两图随 `server.zip` 交付（与既有约 500 个 `cdn` 顶层活动图同一机制），不进 `CODE_EXTRA`（仍 24 项），不新增外置资源包。首次安装随整包解压落地；覆盖升级时 `ready` 成立后 `Payload.ensure` 不再整包解压 `server.zip`，因此新增 `Payload.ensureRechargeArt` 在 ready 分支按缺失/摘要不符从新版 APK 内 `server.zip` 原子补装两张原图（不覆盖有效原件、不碰玩家数据），服务端启动时再由 `event_control.ensure_recharge_art`（`_prepare_recharge_images`）校验原件、生成带摘要前缀的新 URL 文件并迁移 `catchdata`，旧 URL 文件继续保留。

### 4. 修复收归十连定向轰炸演出卡死（capture0.usm）

- 补回 `capture0.usm` 的音频清单项（音频清单 987 行，`.dat` 15,499,434 B），修复收归十连定向轰炸演出卡死（对应提交 `5b1e3ea`：补回 `capture0.usm` 并修复已拥有 BOSS 十连 NRE）。
- 该修复已包含在 `resVison=190332` 基线中，本版 `resVison=190333` 继续包含。

### 5. 修复「GF服务端」App 快捷设置页未启动服务端时无入口 / 启动后空白

- 现象：未启动服务端时「快捷设置」页没有入口；点击「启动」后页面仍空白。
- 修复（`android-server/app/src/main/java/com/gfserver/phone/MainActivity.java`、`server/local_ui.py` 本次改动；其中 `MainActivity.java` 作为唯一例外纳入仓库以便自行构建复现，其余安卓宿主文件按惯例不入仓库）：
  - 打开「快捷设置」页即执行本地后台 bootstrap（按需 `Payload.ensure` / `Payload.ensureCode`、`PyRuntime` 初始化与 `local_ui.ensure_android_ui`），不依赖 `ServerService` 运行状态，也不会自动启动服务端；三行入口加载失败时显示可见的「快捷设置加载失败：…」并写入日志，可再次进入重试。
  - `server/local_ui.py` 增加 UI-only backend（本地可重入写锁、daemon 工作线程与本地停写异常），不启动 HTTP 服务端也能显示并修改采购设置 / 活动控制 / 登录背景，设置直接写入本地数据文件；只加载 `handlers_impl.common` / `social` 的设置函数，不提前触发战斗盘恢复等启动副作用，也不提前读取玩家存档。
  - 服务端启动后 `local_ui.install(...)` 升级为真实账号停写准入（每次执行时动态读取当前 backend），已挂载的快捷设置在服务端启动后仍可用，保存的设置对服务端生效。
  - 并发安全（`server/local_ui.py`、`server/gfserver.py`）：快捷设置后台线程只加载 `handlers_impl.common` / `social` 时使用的临时 `handlers_impl` 包壳改为在进程内共享锁 `handlers_import_guard` 内存在，`gfserver.py` 的 `import handlers` 取同一把锁串行化，避免「打开快捷设置后立刻点启动」时服务端 `handlers` 导入并发落入临时包壳窗口而启动失败。
  - 同步新增离线测试 `tools/test_quick_settings_ui.py`（含导入锁静态接线与并发串行化线程测试；发布机器门中快捷设置页专项为 `quick_settings_ui=0`，见「验证范围」）。

### 6. 升级兼容：历史遗留账本键（修复覆盖升级后服务端启动即失败）

- 现象（MuMu 实机验收暴露，发布阻断）：已有设备数据覆盖安装候选版（v0.2.4 / versionCode 6）后点「启动」，服务端立即退出，App 日志「服务运行或启动失败：PyException」；logcat traceback 为 `state.AccountFormatError: data/daily_quest_state.json 账本归属与主档不一致`（调用链 `server/gfserver.py:48` → `server/state.py:125`），8080/8443 未监听。证据见 `.tmp/pr5_live/evidence.md` B 节。
- 根因：PR #5 提交 `108929a`（经合并 `f0fef7d` 进入 main）在 `state.validate_account_files` 对两本按 uid 分键的账本（`content/player/mission_reward_ledger.json`、`data/daily_quest_state.json`）要求顶层所有十进制键都等于主档 `user_info.id`。实机主档 `content/player/l1.json` 的 `user_info.id=2184747`，而 `data/daily_quest_state.json` 顶层同时含 `2184747` 与旧号遗留键 `650677`（该文件 247 B，mtime `2026-12-31 12:14`，早于本次验收，与快捷设置操作无关）。从旧版本升级、历史上切换过账号的设备普遍存在此类遗留键，覆盖升级后服务端无法启动。
- 修法（修正误报，不改写玩家账本）：
  - `server/state.py` 的账本归属校验改为「仅当账本存在其他 uid 十进制键且当前玩家键缺失时才拒绝（`账本归属与主档不一致`）」；当前玩家键存在时容忍历史遗留的其他 uid 键。
  - 不选「启动校验前把旧号键归档到旁路文件」：经只读核实，每日任务账本（`server/handlers_impl/quest.py` 的 `_daily_state_get` / `index_refresh_daily_quest`）与活动奖励账本（`server/handlers_impl/battle_settle.py` 的 `_mission_reward_ledger` / `_grant_mission_rewards`、`rogue_card.reward_ledger`）都只按 `str(uid)` 读写当前玩家那一项、整表写回，其他键原样保留，不参与当前玩家读取；换档 / 槽位逻辑（`server/state.py` 的 `recover_account_swap` / `account_generation` / `start_account_swap` 按备份摘要整文件恢复；Android `AccountSlots.java` 的槽位校验只核对 JSON 形态与 `l1.json` 的 `user_info.id`，事务与槽位按契约文件字节整文件归档 / 恢复；管理端 `/admin/api/slots/apply`、`/admin/api/save/restore` 同样整文件替换并复用同一校验）不依赖「账本只含当前号键」的假设。归档方案需要在启动时改写玩家账本，旁路文件又不属于账号契约文件、切档时无法随账号切换 / 恢复，因此不采用。
- 不弱化 PR #5 的混装 / 换档不干净拒绝：当前玩家键缺失、账本只剩其他 uid 键（含 `"0"` 哨兵）时仍抛 `AccountFormatError`；`mail.json`、`friends.json`、`battle_state.json` 等文件的 `owner_uid` / `owner_id` / `uid` / `user_id` 逐项核对不变。
- 其他 `ACCOUNT_FILES` 核对：同一「顶层十进制键」规则只作用于上述两本 uid 分键账本；`mail.json` / `friends.json`（对象数组）、`battle_state.json`、`career_claim_ledger.json`、`quest_claim_ledger.json`（`{"claimed": ...}`）、`friend_state.json` 不是顶层 uid 分键形态，不受同一规则影响。实机 traceback 之前 `mail.json`、`battle_state.json`、`career_claim_ledger.json` 已通过核对（`ACCOUNT_FILES` 顺序在 `daily_quest_state.json` 之前）。
- 回归测试（`tools/regression_check.py`）：新增 `t_account_ledger_legacy_keys`，注册到 `CHECKS`（标签「升级设备历史遗留账本键放行与混装拒绝」）：① 当前玩家键 + 历史遗留 uid 键经 `state.account_files` → `state.validate_account_files`（与 `gfserver.py:48` 同口径）通过，当前键内容与文件字节不变；② 其他键独占、`"0"` 哨兵、当前键在但 owner 字段不一致逐项仍被拒绝；③ 每日任务与活动奖励账本的真实读写只按当前玩家键记账并保留遗留键。既有 `t_account_mail_owners`、`t_account_battle_owners` 断言一字未改。
- 本轮实跑（隔离副本 `.tmp/isolated/ledgerfix`，重建自当前工作树）：`python -B -I -X utf8 -u .tmp/isolated/ledgerfix/tools/regression_check.py --case "广播邮件哨兵与任务账本归属" --case "空闲战场、活动战场与嵌套记录归属" --case "升级设备历史遗留账本键放行与混装拒绝" -v` → 3 通过 / 0 失败；全量 `... regression_check.py -v` → **507 通过 / 0 失败 / 共 507**（日志 `.tmp/ledgerfix_regression.log`）。实机复验：MuMu Android 15 覆盖安装后服务端正常启动，A/B/C 通过、D 首充入口不可达（如实记录、不算失败）；发布机器门全部通过。详见「验证范围」。

## 资源与升级下载口径

- 资源版本：`ResConfigLocal.resVison=190333`；活跃 Lua 脚本 52 项；音频清单 987 行。
- 活跃资源摘要（本地只读核对）：
  - `ResConfigLocal`：3,712,551 B，SHA-256 `fe27ca01991ec8cadeff46f8a0ef3eb0a3298035ee5ca3d1f1e71a6c922d4a30`；
  - 活跃 Lua 包 `b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab`：1,567,674 B，SHA-256 `fce353414b5a79266b2ceab61be207d62772e1115864816e1abe7cd527b6d3c7`。
- 从旧版覆盖安装（保留已下载资源与存档）后首次进游戏，客户端会按新清单更新资源（以客户端检查为准）。本版 MuMu 实机（2027-01-01，更新前客户端清单 3,712,338 B）实测：更新弹窗提示「资源大小：495.89 MB」，确认后 21 秒完成；更新窗口内 `Android/New` 修改 345 个文件、合计 523,687,192 B（大量为 `character*.ab` 等），**多于此前预估的约 9 MB 量级**；`capture0.usm` 在验收前已在设备上（7,749,600 B，本次未重新下载），活跃 Lua 包更新为 1,567,674 B，客户端清单更新为 3,712,551 B / SHA-256 `fe27ca01…`。**不需要重下 11 GB 基础资源，也不需要重下约 4.6 GB 音频**（以客户端检查为准）；更新后二次冷启无重复下载（详见「验证范围」）。
- 更新服务端不需要重新拉取资源。
- 本版不新增外置资源包；`res-v1` 不重打。

## 未并入与已知限制

- **AVGPicController 新外壳**：PR #5 的 `AVGPicController` 新外壳因缺少 295 行外壳未替换，保持旧版（资源重建时已移除旧 AVGPic 挂载 1 处）。
- **三组音频**：PR #5 的 `6P62.acb`、`AVG.acb`、`BGM_No Why.acb` 因本地缺裸文件未加入，音频清单保持 987 行（PR #5 口径为 989 组）。
- **启动器加固 / overlay**：PR #5 的启动器加固与 overlay 未合入，保留本地完整宿主。
- **商城扩展表**：PR #5 的 604 货架 / 609 行商城扩展表未覆盖，保持 608 标准表；因缺外置 `mall_extension.json`，`t_chapter_limited` 等 2 项在隔离回归中按既有机制条件不注册（回归为 506 项而非 508 项）；PR #5 的 `tests/run_isolated_regression.py` 官方验收器需作者构建目录与外置资源，本版未运行。
- **旧验收器 `tools/verify_plan2.py`**：仍有已知未决项，本版不声称通过。
- **首充两图 UI 适配**：采用官方 CDN 现有版本（502×220 / 1423×928），与 PR #5 作者验证版本尺寸比例不同；本版 MuMu 实机未找到「首充奖励」横幅入口（活动页缺 `SevenRecharge` / `FirstPurchase` 项；军需页 6 元首充档卡片可见但为购买按钮，按要求未点击），两图 UI 适配未验证（详见「验证范围」D 项）。

## 产物摘要

- 版本：`0.2.4` / `versionCode 6`
- 产物：`app-debug.apk`
- 大小 / SHA-256：376,423,264 B；SHA-256 `f2d6d3382a3a3038c766847d05522245bf2439aa21d8782554390aadb1719d45`（`.tmp/relfix/app-debug.apk`；此为首发包摘要——2027-01-01 热更后 Release v0.2.4 现行包为 376,424,680 B / SHA-256 `2807689550a3a59c06927d928fd1b86dda799ccc77edf579b436ff4a385cb807`，见文末「2027-01-01 热更」）
- 签名证书 SHA-256：`fe353c5114c660e109791bb7bac4a8091cdc65e59a0a03ec298875e9e8a86dcb`
- `latest.json` / `SHA256SUMS.txt`：由发布角色在发布阶段生成并回读，应与本版版本 `0.2.4` / `versionCode 6` 及 APK 实际大小、SHA-256 对齐；本说明不预填其内容。

## 升级说明

- 覆盖安装前请先备份存档；升级不应重置进度或清空已下载资源。
- 已有设备数据（含历史遗留账本键）覆盖升级后可直接启动服务端，不需要清空数据或手工修改账本；历史遗留键原样保留在账本文件中，当前账号只读写自己的键。
- 覆盖安装 `app-debug.apk` 后，打开「GF服务端」点一次「启动」让代码包、证书与首充两图补装生效（ready 已存在的旧安装由 `Payload.ensureRechargeArt` 从新版 `server.zip` 补装两图，不重置存档与已下载资源）。
- 「快捷设置」页无需先启动服务端即可查看与修改采购设置 / 活动控制 / 登录背景；启动服务端后同样可用，保存后在对应页面生效。
- 首次进客户端会按新清单补下少量资源（约 9 MB 量级，以客户端检查为准）；补下后再次冷启应不再重复下载。

## 验证范围

**发布阶段验证结果（2027-01-01）。** 机器门全部通过；回归门 507 通过 / 0 失败 / 共 507（exit=0）；历史门 6 项固定基线失败持平（不称历史门通过）；MuMu Android 15 覆盖安装实机 A/B/C 通过，D 首充奖励入口不可达（如实记录、不算失败）。

### 机器门与离线回归（发布阶段实跑）

- 机器门输出：`compile=ok; release_source=0; build_output=0; review_contract=0; pr3_compat=0; capture0_manifest=0; quick_settings_ui=0; state=ok; savepack=ok; gasha_draw=0; resource_manifest=0; self_update=0; apk_inspect=ok`（全部通过）。
- 回归门：`tools/regression_check.py` → **507 通过 / 0 失败 / 共 507**（exit=0）。
- 历史门：`Historical failures=6`（exit=1），与既有 6 项基线持平，**不称历史门通过**（固定基线口径见 `docs/HISTORICAL-GATE-RULINGS.md`）。
- 快捷设置页专项：本版新增 `tools/test_quick_settings_ui.py`；发布机器门输出 `quick_settings_ui=0`（含导入锁静态接线与并发串行化线程测试）。
- 音频 / 资源清单与首充图迁移等检查随发布机器门执行，本说明不另行拆分各子项用例数。

### MuMu Android 15 覆盖安装实机（2027-01-01，adb `127.0.0.1:16384`）

- 方式：覆盖安装候选 APK（`versionCode=6` / `versionName=0.2.4`，`lastUpdateTime=2027-01-01 20:43:19`），未清数据、未卸载，保留已下载资源与玩家进度（主界面 Lv155、资源 9088/165450/374684/378553/819003 保留）。设备数据与 `/sdcard/.gfserver-v024-backup` 备份未清除。
- A（未启动服务端时的快捷设置，通过）：进入「快捷设置」页 9 秒内显示采购设置 / 活动控制 / 登录背景三行入口（无占位 / 失败文案）；全程无 8080 / 8443 监听，无 App 崩溃 / traceback。
  - 采购设置：`2% → 10% → 2%`（`outfit_rate.json` `basis_points` 200 → 1000 → 200），保存提示「已保存，请重新进入采购页」，重开对话框与文件一致，最终恢复原值；
  - 活动控制：`auto_shop` `true → false → true`（`data/.event-stc/head.json`），重开持久化，最终恢复默认；
  - 登录背景：`默认 → 2016 公测开服经典 → 默认`（`login_bg_state.json`、`data/cdn/ImageConfig.txt` 同步），重开 ✓ 跟随，最终恢复官方默认。
- B（启动服务端后的快捷设置，通过）：点击「启动」6 秒内 8080 / 8443 监听、状态「运行中 / 已就绪」，App 日志「20:47:30 I 服务端已就绪」，无 `AccountFormatError` / `PyException`；启动后快捷设置三行仍显示并可打开对话框，logs 无 local_ui 错误。
- C（客户端资源更新与二次冷启，通过）：
  - 首次更新：客户端弹出更新提示（「检测到有资源文件需要更新 是否继续？（资源大小：495.89 MB）」）→ 确认后 21 秒完成并进标题页「游戏开始」→ 进入主界面（玩家 Lv155、资源 9088/165450/374684/378553/819003 进度保留）；
  - 资源落地：客户端清单 `AndroidResConfigData2018.txt` 3,712,551 B / SHA-256 `fe27ca01991ec8cadeff46f8a0ef3eb0a3298035ee5ca3d1f1e71a6c922d4a30`（`resVison=190333`）；`capture0.usm` 7,749,600 B / SHA-1 `e6066dc75b59834f94edb0b549838981da6bb918`；活跃 Lua 包 `b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab` 1,567,674 B；
  - 服务端日志：更新时段 `200 static GET count=128/256 bytes=167619215/375752015`，无 4xx / 5xx / 校验失败；
  - 二次冷启：无更新提示循环，脚本化冷启 21:18:07 启动 → 41 秒进主界面（≤ 90 秒）；`static GET` 计数保持 2、`Android/New` 文件数保持 8300、清单 SHA-256 不变，无重复下载。
- D（首充奖励入口，如实记录、不算失败）：商城各分类与活动页均未找到「首充奖励」横幅入口，活动页缺 `SevenRecharge` / `FirstPurchase` 项；军需页 6 元首充档卡片可见但为购买按钮（Lua 覆盖为确认框），按要求未点击；全量 `requests.log` 无两图请求，两图 UI 适配未验证。
- 实机证据：`.tmp/pr5_live/evidence.md` 文首及 `r1_*.png` 截图 / `r1_logcat_*.txt` 日志（均在 `.tmp/pr5_live/`）。实机证据经只读复核 approved=true，收口终验 approved=true（返修循环 40 轮上限内实际返修 2 轮）。

### 未覆盖 / 尚未验证项

- 未逐项实机点验 PR #5 的全部新玩法（战斗 / 占点 / 地图机关 / 增援、五章与 19 名人形、图鉴、经济与活动等）；PR #5 自带离线验收数字不等同本版实机验收。本次实机未单独点验收归十连定向轰炸演出流程（`capture0.usm` 已落地并核对摘要，演出本身未点验）。
- 未做清空数据 / 全新安装的实机复测；本次实机为覆盖安装（保留存档与已下载资源）。
- 历史门 `Historical failures=6`（exit=1）为固定基线失败，与既有 6 项持平、未清零，不称历史门通过。
- 首充 6 元档「首充奖励」入口不可达，两图 UI 适配未在实机确认（见 D 项）。
- 未运行 PR #5 的 `tests/run_isolated_regression.py` 官方验收器（需作者构建目录与外置资源）。
- `tools/verify_plan2.py` 旧验收器仍有已知未决项，未声称通过。
- 实机首次更新提示为 495.89 MB、实际写入 345 个文件 523,687,192 B（含大量 `character*.ab`），多于此前预估的约 9 MB 量级；`capture0.usm` 验收前已在设备上未重新下载。更新与二次冷启均通过，但清单变更范围与此前预估口径不一致，特此披露。
- 未并入的 PR #5 内容（`AVGPicController` 新外壳、三组音频、启动器加固 / overlay、604 货架 / 609 行扩展表）未在本版验证，已在「未并入与已知限制」披露。
- `latest.json` / `SHA256SUMS.txt` 等发布资产由发布角色在发布阶段生成并回读，本说明不预填。

### 本文档编写时的只读核对（2026-12-31 初稿；2027-01-01 复核修订）

- `ls -la .tmp/relfix/app-debug.apk` → 376,423,264 B；`sha256sum .tmp/relfix/app-debug.apk` → `f2d6d3382a3a3038c766847d05522245bf2439aa21d8782554390aadb1719d45`（与发布阶段提供的最终事实一致）。
- 本地活跃资源只读核对：`server/data/cdn/ResConfigLocal` 3,712,551 B / SHA-256 `fe27ca01991ec8cadeff46f8a0ef3eb0a3298035ee5ca3d1f1e71a6c922d4a30`；`server/data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab` 1,567,674 B / SHA-256 `fce353414b5a79266b2ceab61be207d62772e1115864816e1abe7cd527b6d3c7`；`resVison=190333`、音频清单 987 行、活跃 Lua 脚本 52 项；`server/data/cdn/recharge_20180330.png` 为 502×220，`server/data/cdn/934d99ca5ea269c0_draw_210630001.png` 为 1423×928（尺寸为 2026-12-31 初稿只读核对记录）。
- 2026-12-31 初稿编写时 `python -X utf8 -I tools/verify_self_update.py` → 22 PASS / 3 FAIL，3 项 FAIL 均为 APK 尚未按本版重建（实际 APK 仍为 5/0.2.3、早于最新源码 `verify_self_update.py`）；重建候选 APK 后，本版发布机器门 `self_update=0`、`resource_manifest=0`、`apk_inspect=ok` 通过。`python -X utf8 -I` 导入 `tools/gen_latest_json.py` 读取 `android-server/app/build.gradle` → `(6, '0.2.4')`。

## 2027-01-01 热更（版本号不变，替换 Release v0.2.4 的 `app-debug.apk` / `latest.json` / `SHA256SUMS.txt`）

上文「产物摘要」「本文档编写时的只读核对」记录的是首发包；Release v0.2.4 现行服务端 APK 以本节为准。

### 触发

- v0.2.4 发布后用户反馈：某真机打开「GF服务端」快捷设置页显示 `快捷设置加载失败：采购设置：'LinearLayout' object has no attribute 'setText'`，采购设置 / 活动控制 / 登录背景三行入口都没挂上，未启动服务端时改不了采购设置。
- 用户要求同版本号热更先上线、完整验证后补。本次**不走**完整发布机器门与回归门，属用户明确要求的例外。

### 根因与修法（只改 `server/local_ui.py`，+86 / -11）

- 根因：`update_row` 刷新入口行文案时先用 `row.findViewWithTag(tag + '.title')` 找标题控件，部分设备上该查找对 Python 侧 `setTag` 的字符串不命中，返回 `None` 后落入旧版悬浮按钮分支 `row.setText(...)`，而此时的 row 是 `LinearLayout` 容器。MuMu（Android 15 / x86_64）不复现，具体设备差异未定。
- 修法：`build_row` 生成入口行时把 `(row, title, sub)` 存入 `row_views` 缓存，`update_row` 优先用缓存引用；新增纯 Python 侧 `child_by_tag`（按 tag 遍历直接子 view、用 `str` 比较）与递归兜底 `deep_by_tag`，`attach` / `set_page_error` / `show_row_error` / `clear_row_error` 的 panel / placeholder / 行查找都加同款兜底；旧版文案分支改为仅当 `isinstance(row, TextView)` 才 `setText`。
- 顺带修正 `show_row_error` 里文案变量 `text` 在 `old.setText(text)` 之后才赋值的定义顺序问题（二次进入页面时旧错误行不更新，`UnboundLocalError` 被 `except` 吞掉）。

### 产物与资产

- `tools/build_clean_apk.py` 重建（资源清单门禁 76 项通过）→ `app-debug.apk` 376,424,680 B，SHA-256 `2807689550a3a59c06927d928fd1b86dda799ccc77edf579b436ff4a385cb807`；版本仍为 `0.2.4` / `versionCode 6`，签名证书不变（`fe353c51…`）。
- `latest.json` 1,194 B / SHA-256 `63237798642bd15c89ce47a06ac5f85c248ba9d84921b94d2eb3cac666149c12`（notes 末尾加热更说明）；`SHA256SUMS.txt` 327 B / SHA-256 `cc4d007843182cb0706828a8f11f05f7ce646f50fd98fdd35489ede8b19c61c9`。
- `gh release upload v0.2.4 --clobber` 走本机代理替换三资产；`gf_cn_506_local.apk` / `GFSaveExport.exe` 未动；Release 正文与公共库 README / CHANGELOG 的 APK 摘要同步更新（公共库 README 提交 `1501aca4`、CHANGELOG 提交 `d81b5f44`）。
- 升级口径：自更新按安装包 SHA-256 识别，已装旧 v0.2.4 包在 管理台→更新 点「检查更新」即可收到；Android 同 versionCode 同签名可覆盖安装，保留存档与已下载资源，装后点一次「启动」。资源清单仍为 190333，不需要重新拉取资源。

### 验证（如实）

- `tools/test_quick_settings_ui.py` → 10 PASS / 0 FAIL。
- `verify_release_assets.py --tag v0.2.4`（`GF_RELEASE_PROXY` 走本机代理）→ 6 PASS / 0 FAIL。
- 线上回读 `self_update.check(DEFAULT_BASE, 'f2d6d338…', 6, proxy)` → `ok=true, updateAvailable=true, latest.sha256=28076895…`；已装热更包 → `updateAvailable=false (reason=same)`；versionCode 7 → `reason=older`；`releases/latest` 仍为 v0.2.4（5 资产）。
- MuMu（Android 15 / x86_64）覆盖安装后「先进快捷设置页再启动服务端」与「先启动服务端再进快捷设置页」两种顺序三行均正常显示；采购 2%→10%→2% 行文案即时刷新；无 `local_ui.log`；设备侧 `local_ui.py` 已同步为新版（md5 `257bdbdf…`）。

### 未做 / 待办

- 触发原问题的用户机型未复现验证（MuMu 两种顺序均不复现原问题，本修复为防御性写法）；仍需反馈者提供设备型号、Android 版本、APK 来源与 `files/gfserver/logs/local_ui.log`。
- 未重跑完整发布机器门（compile / release_source / build_output / review_contract / pr3_compat / state / savepack / gasha_draw / self_update / apk_inspect 等）、回归门 507 与固定历史门；PR #5 功能逐项实机点验仍未做。按用户要求「先上线、验证后补」，后续补验结果另记。
