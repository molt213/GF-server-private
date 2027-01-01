# 更新日志

本文件记录公共库 `molt213/GF-server` 发布物的用户可见改动。
上次公共发布：2026-12-31（v0.2.3 / versionCode 5：MD3 UI 第二轮、外部审查 8 项修复与 PR #3 Lua 热修回灌 190331）。本次更新：2026-12-31（v0.2.4 / versionCode 6：合并 PR #5、资源 190333 与首充两图、收归十连 capture0 修复、快捷设置页不启动服务端可用）；2027-01-01 发布同版本号热更包（修复快捷设置页三个入口无法加载，见该条目「2027-01-01 热更」小节）。

---

## 2026-12-31（v0.2.4：合并 PR #5、资源 190333 与首充两图、快捷设置页免启动可用）

### 服务端 APK（`app-debug.apk`，版本 0.2.4 / versionCode 6）

本次重点：在 v0.2.3 之后合入 PR #5（服务端玩法 / 战斗 / 经济 / 图鉴 / 活动与工具集、9 个新 handler 模块、活跃 Lua 热修与资源 190333）；补齐 6 元首充档页面两图；包含收归十连定向轰炸演出卡死修复（补回 `capture0.usm`）；修复「GF服务端」App 快捷设置页未启动服务端时没有入口 / 启动后空白的问题；修复旧版本升级设备因历史遗留账本键导致服务端启动失败的问题（升级兼容：历史遗留账本键）。完整说明见 `docs/RELEASE-NOTES-v0.2.4.md`。

#### 合并 PR #5（提交 `f0fef7d`）

- 合并提交 `f0fef7d9463d3f6a7bb5bfbb956f58a35f7505b6`（合并 `9822f226` 到 main，保留 main 的 v0.2.3 / `capture0.usm` 修复与本地完整 Android 宿主）。按 `git show --stat f0fef7d`，修改 78 个文件、+41,624 / -7,694 行。
- 新增 9 个 handler 模块（`server/handlers_impl/`）：`battle_field.py`、`bingo_vote.py`、`breakout.py`、`event_routes.py`、`minigame_t2.py`、`roast_event.py`、`rogue_card.py`、`target_train.py`、`zlsr_event.py`。
- 新增静态注册 10 条（合并后 `@handler` 声明已核对）：`Bingo/choose_num`、`Bingo/random_num`、`Bingo/tasklists`、`Bingo/user_bingo_info`、`Event/bikiniVote`、`Event/bikiniVoteResult`、`Index/setFunctionControl`、`Mission/avg`、`Mission/weakResetCampaign`、`Squad/quickFix`。
- 主要服务端改动（以 `.tmp/pr5_body.md` 与合并 diff 为准）：战斗 / 占点 / 地图机关与结算、五章与 19 名人形（407–425）、活动与任务状态分离、前线协议 / 商城限购 / 指挥官制服 / 6 元首充离线模拟 / 制造与快造 / 扩编锁定 / 邮件装扮黑卡采购 / 融合势力战区 / 模拟作战与资料室、图鉴级别奖励与停服后新版图鉴、主页 / 好友 / 表现层修正，以及图鉴生成、隔离回归和战斗账务等工具与测试集。
- 按 PR #5 Lua 源重建活跃 `asset_textlpatch.ab` 与清单至 `resVison=190333`：新增图鉴脚本 `3060/IllustratedBookData`（559,715 B）与 `3060/IllustratedBook506`（44,996 B）；更新 `AppstoreLog`、`PassBuyPassBoxController`、`CommonCombatSettlementController`、`CommonAudioController`、`WebCameraManager`、`collaboration/Va11/CafeGunMemoirListController`、`ConnectionController`、`GunData` 等，`PatchList` 同步挂载结算与两项图鉴脚本并移除旧 AVGPic 挂载 1 处；活跃 Lua 脚本 52 项。

#### 首充 6 元档页面两图补齐

- PR #5 的 6 元首充档为离线模拟充值（`Mall/gemToGiftbag` 分流 98001 至 `_offline_recharge`），无真实支付。
- 补齐两张首充页面图（`server/data/cdn/`）：入口横幅 `recharge_20180330.png`（502×220，126,208 B，官方 CDN 现有低清版）与详情页 `934d99ca5ea269c0_draw_210630001.png`（1423×928，1,126,590 B，官方 CDN 现有版）。
- 两图采用官方 CDN 现有版本（用户 2026-01-01 决定），与 PR #5 作者验证的 1004×440 / 1488×917 版本尺寸与比例不同；本版 MuMu 实机未找到「首充奖励」入口（见「验证范围」），首充页面 UI 适配未实机验证；`_RECHARGE_ART` / `t_recharge_art` 期望已同步并复验通过。
- 两图随 `server.zip` 交付（与既有约 500 个 `cdn` 顶层活动图同一机制），不进 `CODE_EXTRA`（仍 24 项），不新增外置资源包；首次安装随整包解压落地，覆盖升级（`ready` 后不再整包解压）由 `Payload.ensureRechargeArt` 在 ready 分支按缺失/摘要不符从新版 APK 内 `server.zip` 原子补装两图（不碰玩家数据），服务端启动时再由 `event_control.ensure_recharge_art` 校验原件、生成带摘要前缀的新 URL 文件并迁移 `catchdata`，旧 URL 文件继续保留。

#### 修复收归十连定向轰炸演出卡死（capture0.usm）

- 补回 `capture0.usm` 的音频清单项（音频清单 987 行，`.dat` 15,499,434 B；对应提交 `5b1e3ea`），修复收归十连定向轰炸演出卡死；该修复在 `resVison=190332` 基线已包含，本版 190333 继续包含。

#### 修复「GF服务端」App 快捷设置页未启动服务端时无入口 / 启动后空白

- `MainActivity`（作为唯一例外纳入仓库，其余安卓宿主文件按惯例不入仓库）：打开「快捷设置」页即本地后台 bootstrap（按需解包、Python 初始化与 `local_ui.ensure_android_ui`），不需要先启动 `ServerService`，也不会自动启动服务端；加载失败时在页内显示可见的「快捷设置加载失败：…」并记录日志，允许再次进入重试。
- `server/local_ui.py`：增加 UI-only backend（本地可重入写锁、daemon 工作线程与本地停写异常），不启动 HTTP 服务端也能显示并修改采购设置 / 活动控制 / 登录背景，保存直接落盘；只加载 `handlers_impl.common` / `social` 的设置函数，不提前触发战斗盘恢复等启动副作用，也不提前读取玩家存档。
- 启动服务端后 `local_ui.install(...)` 升级为真实账号停写准入（动态读取 backend），已挂载快捷设置在启动服务端后仍可用，保存的设置对服务端生效。
- 并发安全（`server/local_ui.py`、`server/gfserver.py`）：快捷设置预热只加载 `handlers_impl.common` / `social` 时使用的临时 `handlers_impl` 包壳改为在进程内共享锁 `handlers_import_guard` 内存在，`gfserver.py` 的 `import handlers` 取同一把锁串行化，避免「打开快捷设置后立刻点启动」时服务端 handlers 导入落入临时包壳窗口而启动失败；`tools/test_quick_settings_ui.py` 增加静态接线与并发线程串行化测试。
- 同步新增离线测试 `tools/test_quick_settings_ui.py`。

#### 升级兼容：历史遗留账本键（覆盖升级后服务端启动即失败修复）

- 问题（MuMu 实机验收暴露，发布阻断）：已有设备数据覆盖安装候选版后点「启动」，服务端立即退出（App 日志「服务运行或启动失败：PyException」），logcat traceback 为 `state.AccountFormatError: data/daily_quest_state.json 账本归属与主档不一致`（`server/gfserver.py:48` → `server/state.py:125`），8080/8443 未监听。PR #5 提交 `108929a` 新增的启动校验对 `content/player/mission_reward_ledger.json` 与 `data/daily_quest_state.json` 要求顶层所有十进制键都等于主档 `user_info.id`；实机主档 uid 为 `2184747`，而 `data/daily_quest_state.json` 同时含历史遗留旧号键 `650677`（文件 mtime `2026-12-31 12:14`，早于本次验收，与快捷设置操作无关）。从旧版本升级、历史上切换过账号的设备普遍存在此类遗留键。
- 修法：`server/state.py` 的账本归属校验改为「仅当账本存在其他 uid 十进制键且当前玩家键缺失时才拒绝」；当前玩家键存在时容忍历史遗留键。不改写玩家账本、不移动或归档键：经只读核实，每日任务与活动奖励账本只按 `str(uid)` 读写当前玩家那一项并整表写回（其他键原样保留），换档 / 槽位逻辑（`state.recover_account_swap` / `account_generation`、Android `AccountSlots` 槽位校验与事务、管理端 `/admin/api/slots/apply`、`/admin/api/save/restore`）按契约文件整文件字节搬运，不依赖「账本只含当前号键」。
- 拒绝语义不弱化：当前玩家键缺失、账本只剩其他 uid 键（含 `"0"` 哨兵）仍抛 `AccountFormatError`；`mail.json` / `friends.json` / `battle_state.json` 等文件的 `owner_uid` / `owner_id` / `uid` / `user_id` 逐项核对不变。同一「顶层十进制键」规则只作用于上述两本 uid 分键账本，其他 `ACCOUNT_FILES` 不是该形态、不受影响。
- 回归测试：`tools/regression_check.py` 新增 `t_account_ledger_legacy_keys`（CHECKS 标签「升级设备历史遗留账本键放行与混装拒绝」），覆盖：当前键 + 历史遗留键通过启动口径校验且当前键内容 / 文件字节不变；其他键独占、`"0"` 哨兵、owner 字段不一致逐项仍拒绝；两本账本真实读写只按当前玩家键记账并保留遗留键。既有 `t_account_mail_owners`、`t_account_battle_owners` 断言未改动。
- 实跑（隔离副本 `.tmp/isolated/ledgerfix`）：三项账号相关用例 3 通过 / 0 失败；全量 `tools/regression_check.py -v` 507 通过 / 0 失败 / 共 507（日志 `.tmp/ledgerfix_regression.log`）。实机复验（MuMu Android 15 覆盖安装 A/B/C 通过、D 首充入口不可达）与发布机器门（全部通过）见「验证范围」。

#### 资源与升级下载口径

- 资源版本 `ResConfigLocal.resVison=190333`；活跃 Lua 脚本 52 项；音频清单 987 行。
- 活跃资源摘要：`ResConfigLocal` 3,712,551 B / SHA-256 `fe27ca01991ec8cadeff46f8a0ef3eb0a3298035ee5ca3d1f1e71a6c922d4a30`；活跃 Lua 包 `b8cda06…asset_textlpatch.ab` 1,567,674 B / SHA-256 `fce353414b5a79266b2ceab61be207d62772e1115864816e1abe7cd527b6d3c7`。
- 从旧版覆盖安装（保留已下载资源与存档）后首次进游戏，客户端会按新清单更新资源。本版 MuMu 实机（2027-01-01，更新前客户端清单 3,712,338 B）实测：更新提示「资源大小：495.89 MB」，确认后 21 秒完成；更新窗口内 `Android/New` 修改 345 个文件、合计 523,687,192 B（含大量 `character*.ab`），多于此前预估的约 9 MB 量级；`capture0.usm` 验收前已在设备上（7,749,600 B，本次未重新下载），活跃 Lua 包更新为 1,567,674 B，客户端清单更新为 3,712,551 B / `fe27ca01…`；不需要重下 11 GB 基础资源，不需要重下约 4.6 GB 音频；更新服务端不需要重新拉取资源；二次冷启无重复下载。
- 本版不新增外置资源包；`res-v1` 不重打。

#### 升级说明

- 覆盖安装前请先备份存档，升级不应重置进度或清空已下载资源；覆盖安装 `app-debug.apk` 后打开「GF服务端」点一次「启动」让代码包、证书与首充两图补装生效。
- 「快捷设置」页无需先启动服务端即可查看与修改采购设置 / 活动控制 / 登录背景；启动服务端后同样可用。
- 首次进客户端会按新清单补下少量资源（约 9 MB 量级），补下后再次冷启不应重复下载。

#### 未并入与已知限制

- **AVGPicController**：PR #5 新外壳因缺少 295 行外壳未替换，保持旧版。
- **三组音频**：PR #5 的 `6P62.acb`、`AVG.acb`、`BGM_No Why.acb` 因本地缺裸文件未加入，音频清单保持 987 行（PR #5 口径为 989 组）。
- **启动器加固 / overlay**：PR #5 的启动器加固与 overlay 未合入，保留本地完整宿主。
- **商城扩展表**：PR #5 的 604 货架 / 609 行商城扩展表未覆盖，保持 608 标准表；因缺外置 `mall_extension.json`，`t_chapter_limited` 等 2 项在隔离回归中按既有机制条件不注册（回归为 506 项而非 508 项）；PR #5 的 `tests/run_isolated_regression.py` 官方验收器需作者构建目录与外置资源，本版未运行。
- **旧验收器**：`tools/verify_plan2.py` 仍有已知未决项，本版不声称通过。
- **首充两图**：采用官方 CDN 现有版本（502×220 / 1423×928），与 PR #5 作者验证版本尺寸比例不同；本版 MuMu 实机未找到「首充奖励」横幅入口（活动页缺 `SevenRecharge` / `FirstPurchase` 项；军需页 6 元首充档卡片可见但为购买按钮，按要求未点击），两图 UI 适配未验证（详见「验证范围」D 项）。

#### 验证范围（2027-01-01 发布阶段记录）

- **机器门**：全部通过——`compile=ok; release_source=0; build_output=0; review_contract=0; pr3_compat=0; capture0_manifest=0; quick_settings_ui=0; state=ok; savepack=ok; gasha_draw=0; resource_manifest=0; self_update=0; apk_inspect=ok`。
- **回归与历史门**：回归门 507 通过 / 0 失败 / 共 507（exit=0）；固定历史门 `Historical failures=6`（exit=1），与既有 6 项基线持平，**不称历史门通过**（见 `docs/HISTORICAL-GATE-RULINGS.md`）。
- **产物摘要**：版本 `0.2.4` / `versionCode 6`；`app-debug.apk` 376,423,264 B，SHA-256 `f2d6d3382a3a3038c766847d05522245bf2439aa21d8782554390aadb1719d45`（`.tmp/relfix/app-debug.apk`；此为首发包摘要，2027-01-01 热更后 Release 现行包为 376,424,680 B / `28076895…`，见本条目末「2027-01-01 热更」）；签名证书 SHA-256 `fe353c5114c660e109791bb7bac4a8091cdc65e59a0a03ec298875e9e8a86dcb`；`latest.json` / `SHA256SUMS.txt` 由发布角色在发布阶段生成并回读，应与上述版本、大小、SHA-256 对齐（本说明不预填其内容）。
- **MuMu Android 15 覆盖安装实机（2027-01-01，adb `127.0.0.1:16384`，未清数据、未卸载，保留存档与已下载资源）**：
  - A（未启动服务端）：进入「快捷设置」页 9 秒内显示采购设置 / 活动控制 / 登录背景三行；采购 2%→10%→2%、活动 `auto_shop` true→false→true、登录背景 默认→2016 公测开服经典→默认，均保存落盘、重开持久化并恢复原值；全程无 8080/8443 监听，无 App 崩溃 / traceback。
  - B（启动服务端）：点「启动」6 秒内 8080/8443 监听、状态「运行中 / 已就绪」，App 日志「20:47:30 I 服务端已就绪」，无 `AccountFormatError` / `PyException`；启动后快捷设置三行仍显示并可打开对话框，logs 无 local_ui 错误。
  - C（客户端更新与二次冷启）：弹出更新提示（495.89 MB）→ 确认后 21 秒完成并进标题页 → 进入主界面（玩家 Lv155、资源 9088/165450/374684/378553/819003 进度保留）；客户端清单 3,712,551 B / SHA-256 `fe27ca01…`（190333）、`capture0.usm` 7,749,600 B / SHA-1 `e6066dc7…`、活跃 Lua 包 1,567,674 B；服务端日志 200 static GET count=128/256 bytes=167619215/375752015，无 4xx/5xx/校验失败；二次冷启无更新提示循环，脚本化冷启 21:18:07 启动→41 秒进主界面（≤90 秒），static GET 计数保持 2、Android/New 文件数保持 8300、清单 SHA 不变，无重复下载。
  - D（首充奖励入口）：商城各分类与活动页均未找到「首充奖励」横幅入口，活动页缺 `SevenRecharge` / `FirstPurchase` 项；军需页 6 元首充档卡片可见但为购买按钮（Lua 覆盖为确认框），按要求未点击；全量 `requests.log` 无两图请求，两图 UI 适配未验证（如实记录、不算失败）。
  - 实机证据：`.tmp/pr5_live/evidence.md` 文首及 `r1_*.png` 截图 / 日志（均在 `.tmp/pr5_live/`）；实机证据经只读复核 approved=true，收口终验 approved=true（返修循环 40 轮上限内实际返修 2 轮）。
- **未覆盖 / 尚未验证**：未逐项实机点验 PR #5 全部新玩法（含未单独点验收归十连定向轰炸演出流程，`capture0.usm` 已落地并核对摘要）；未做清空数据 / 全新安装实机复测；历史门 6 项固定基线失败持平、未清零；首充两图 UI 适配未实机确认（D 项入口不可达）；未运行 `tests/run_isolated_regression.py`；`tools/verify_plan2.py` 未决项未清；未并入项（`AVGPicController` 新外壳、三组音频、启动器加固 / overlay、604 货架 / 609 行扩展表）未在本版验证；实机首次更新提示 495.89 MB、实际写入 345 个文件 523,687,192 B（含大量 `character*.ab`），多于此前预估的约 9 MB 量级，`capture0.usm` 验收前已在设备上未重新下载，口径差异如实披露；`latest.json` / `SHA256SUMS.txt` 由发布角色在发布阶段生成并回读。
- **本文档编写时只读核对（2027-01-01）**：`ls -la .tmp/relfix/app-debug.apk` → 376,423,264 B；`sha256sum .tmp/relfix/app-debug.apk` → `f2d6d338…`（与发布阶段提供的最终事实一致）；本地活跃资源 `ResConfigLocal` 3,712,551 B / `fe27ca01…`、活跃 Lua 包 1,567,674 B / `fce35341…`（`resVison=190333`、音频 987 行、活跃 Lua 脚本 52 项）。2026-12-31 初稿时 `python -X utf8 -I tools/verify_self_update.py` 曾为 22 PASS / 3 FAIL（APK 尚未重建，仍为 5/0.2.3）；重建候选 APK 后发布机器门 `self_update=0`、`resource_manifest=0`、`apk_inspect=ok` 通过；导入 `tools/gen_latest_json.py` 读取 `android-server/app/build.gradle` → `(6, '0.2.4')`。

#### 2027-01-01 热更（版本号不变，替换 Release v0.2.4 的 `app-debug.apk` / `latest.json` / `SHA256SUMS.txt`）

- **触发**：v0.2.4 发布后用户反馈，某真机打开「GF服务端」快捷设置页显示 `快捷设置加载失败：采购设置：'LinearLayout' object has no attribute 'setText'`，采购设置 / 活动控制 / 登录背景三行入口都没挂上，未启动服务端时改不了采购设置。用户要求同版本号热更先上线、完整验证后补（本次不走完整发布机器门与回归门，为用户明确要求的例外）。
- **根因与修法**（只改 `server/local_ui.py`，+86 / -11）：`update_row` 刷新入口行文案时先用 `row.findViewWithTag(tag + '.title')` 找标题控件，部分设备上该查找对 Python 侧 `setTag` 的字符串不命中，返回 `None` 后落入旧版悬浮按钮分支 `row.setText(...)`，而此时的 row 是 `LinearLayout` 容器。修法：`build_row` 生成入口行时把 `(row, title, sub)` 存入 `row_views` 缓存，`update_row` 优先用缓存引用；查找控件新增纯 Python 侧 `child_by_tag`（按 tag 遍历直接子 view、用 `str` 比较）与递归兜底 `deep_by_tag`，`attach` / `set_page_error` / `show_row_error` / `clear_row_error` 的 panel / placeholder / 行查找都加同款兜底；旧版文案分支改为仅当 `isinstance(row, TextView)` 才 `setText`。顺带修正 `show_row_error` 里文案变量 `text` 在 `old.setText(text)` 之后才赋值的定义顺序问题（二次进入页面时旧错误行不更新、`UnboundLocalError` 被 `except` 吞掉）。
- **产物与资产**：`tools/build_clean_apk.py` 重建（资源清单门禁 76 项通过）→ `app-debug.apk` 376,424,680 B，SHA-256 `2807689550a3a59c06927d928fd1b86dda799ccc77edf579b436ff4a385cb807`，版本仍为 `0.2.4` / `versionCode 6`、签名证书不变（`fe353c51…`）；`latest.json` 1,194 B / SHA-256 `63237798642bd15c89ce47a06ac5f85c248ba9d84921b94d2eb3cac666149c12`（notes 末尾加热更说明）；`SHA256SUMS.txt` 327 B / SHA-256 `cc4d007843182cb0706828a8f11f05f7ce646f50fd98fdd35489ede8b19c61c9`。`gh release upload v0.2.4 --clobber` 走本机代理替换三资产，`gf_cn_506_local.apk` / `GFSaveExport.exe` 未动；Release 正文与公共库 README / CHANGELOG 的 APK 摘要同步更新。自更新按安装包 SHA-256 识别，已装旧 v0.2.4 包在 管理台→更新 点「检查更新」即可收到；Android 同 versionCode 同签名可覆盖安装。
- **验证（如实）**：`tools/test_quick_settings_ui.py` 10 PASS / 0 FAIL；`build_clean_apk.py` 内资源清单门禁 76 项通过；`verify_release_assets.py --tag v0.2.4`（`GF_RELEASE_PROXY` 走本机代理）6 PASS / 0 FAIL；线上回读 `self_update.check(DEFAULT_BASE, 'f2d6d338…', 6, proxy)` → `ok=true, updateAvailable=true, latest.sha256=28076895…`，已装热更包 → `updateAvailable=false (reason=same)`，`releases/latest` 仍为 v0.2.4（5 资产）；MuMu（Android 15 / x86_64）覆盖安装后「先进快捷设置页再启动服务端」与「先启动服务端再进快捷设置页」两种顺序三行均正常显示，采购 2%→10%→2% 行文案即时刷新，无 `local_ui.log`，设备侧 `local_ui.py` 已同步为新版（md5 `257bdbdf…`）。
- **未做 / 待办**：触发原问题的用户机型未复现（MuMu 两种顺序均不复现原问题，本修复为防御性写法，仍需反馈者提供设备型号、Android 版本、APK 来源与 `files/gfserver/logs/local_ui.log`）；未重跑完整发布机器门（compile / release_source / build_output / review_contract / pr3_compat / state / savepack / gasha_draw / self_update / apk_inspect 等）、回归门 507 与固定历史门；PR #5 功能逐项实机点验仍未做。按用户要求「先上线、验证后补」，后续补验结果另记。

---

## 2026-12-31（v0.2.3：MD3 UI 第二轮、外部审查 8 项修复与 PR #3 Lua 热修回灌 190331）

### 服务端 APK（`app-debug.apk`，版本 0.2.3 / versionCode 5）

本次重点：服务端管理界面 MD3 统一 UI 第二轮；修复外部审查确认的 8 项服务端问题；把 PR #3 客户端 Lua 热修真正合入活跃 `asset_textlpatch.ab` 并升级资源清单到 190331；继续包含 2026-12-30 的 fake-ip 兼容热修。

#### MD3 统一 UI 第二轮（提交 `5f62602`）
- 服务端界面（`server/local_ui.py`）：三栏底部导航、快捷设置页（「采购设置」「活动控制」「登录背景」三行 MD3 设置项）与管理台复用。
- 该提交只改 `server/local_ui.py`，不涉及服务端业务逻辑、资源与存档数据。

#### 外部审查确认的 8 项服务端修复（提交 `ad1262d`）
- 逐项证据与测试记录见 `docs/V022_REVIEW_FIX_REPORT.md`；8 项均已修复：
  1. **任务领奖账本与主档原子化**：领奖账本与主档写入原子化，不再在主档写入失败时仍留下已领取账本记录。
  2. **新号 `user_game_setting` 为 `null` 不再崩**：`Index/gameSetting` 对 `null`/坏类型归一为 `{}`，不再抛 `TypeError`。
  3. **过期邮件不再展示可领**：过期普通邮件与全服邮件（含 type 10 主线邮件）不再展示，也不再可领取。
  4. **`savepack` 三端清单与 `meta.json` 契约**：三端存档清单与 `meta.json` 契约对齐；缺 `meta.json` 的旧包按兼容入口读取并标记 `legacy_no_meta`。
  5. **管理台导出写入排空快照**：导出/捕获在写入排空快照内读取契约文件字节与 `uid`，不再与领奖等跨文件写交错。
  6. **铁血芯片快速开发 / 完成足额扣钻**：钻石不足时整单拒绝、零变动；足额按应付价扣钻，不再按 `min(余额, 应付价)` 扣款后仍完成。
  7. **制服购买 `mall_ids` 解析与整单事务**：正确解析 `mall_ids` 及既有旧字段多件/多种形状（仍不接受 `itemId`）；整单预校验并在锁内复查后一次性扣钻发放，失败零变动。
  8. **路由审计扫描 `handlers_impl`**：路由审计同时扫描入口与 `handlers_impl/*.py`；缺客户端静态表时提示「客户端覆盖率未验证」，继续统计并返回 0，不覆盖默认 `docs`。
- 另有复核测试隔离修复：复核脚本改为「合成 server 副本 + 隔离子进程 + audit hook 断言」，不再 import 真实 `gfserver` 或访问真实存档。

#### PR #3 客户端 Lua 热修回灌活跃 `asset_textlpatch.ab`（提交 `c9b7e66`）
- 将 PR #3 客户端 Lua 热修真正合入活跃 `asset_textlpatch.ab`（此前仅存于仓库源文件与原始 190318 增量包，未进入 190330 活跃基线），并同步把清单 `ResConfigLocal.resVison` 从 **190330** 升到 **190331**。
- `3060/ConnectionController` 整文件替换（24,171 字节，19 个 hook 入口）：含白天敌方合围补色（`gf_enemy_surround` / `RequestStartTurnHandle` / `[gf-surround]`）、送礼刷新（`gf_gift_after`）、人形同步（`gf_gun_add_list` / `gf_guide_roster`）、教学跳过与教学同步（`ChangeGuideStatus` / `SetGuideFinish` / `InvokeShowSkipLeft` 等）、回归 PV 降级（`[returnback]` / `StartPlayPV`）、副官问候（`InitAdjutant`）、战斗返回教学 BGM（`[BUG-14]`）、普通自律计时任务载入、主线任务进度 `gf_story_rows`、各池兑换币镜像与重连清理等。
- `3010/GunData`（21,582 字节，8 个 hook 入口；`__AVAILABLE__` 替换为活跃包第二行的 `local available=` 表）：含仓库大破立绘预览（`SwichPicLive2D` / `OnClickPic` / `LoadPic` / `OnClickReturn` 等）与伤害显示 hooks（`CheckHexieOpen` / `CheckSkinIdCanShowDamage` / `InitUIElements`）。
- 其余 618 个 TextAsset 不变；620 个容器映射、986 项音频清单、挂载与 17624 字节尾部未变；`PatchList` 四条既有挂载保持 190330 内容。PR #3 汇总口径为 29 个 hook，按方法级入口逐项核对为 27 个（`ConnectionController` 19 + `GunData` 8）。
- 活跃 `asset_textlpatch.ab`：1,317,611 字节，SHA-256 `6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2`，`fileHash` `CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3`，包体实际 CRC32 `281D8F81`（清单 `crc=0` 为协议字段）。清单 `ResConfigLocal`：3,712,056 字节，SHA-256 `58cfb4f857abd79555312008d4e58d4504f59e1743f131aee2a220520f91d451`。详见 `docs/V022_PR3_LUA_FIX_REPORT.md`。

#### 2026-12-30 fake-ip 兼容热修（已包含）
- 本版已包含 2026-12-30 的 fake-ip 兼容热修（提交 `821ad4c`，对应 v0.2.2 热修件 `edb33f34…`）：手机 VPN（Clash / mihomo 等 TUN fake-ip 模式）下 `github.com` 解析到 `198.18.0.0/15` 时检查更新不再报「拒绝环回/私有/保留地址」；仅对域名解析到 fake-ip 池（`198.18.0.0/15`、`fdfe:dcba:9876::/48`）放行且只连接 fake-ip 地址，IP 字面量与真实私有/环回/保留地址仍一律拒绝。

#### 资源与升级下载口径
- 资源基线：客户端清单 `ResConfigLocal.resVison=190331`；相对 190330 仅 `asset_textlpatch.ab` 一份 Lua 热修包变化（其余 618 个 TextAsset、620 个容器映射、986 项音频清单、挂载与 17624 字节尾部不变）。
- 客户端从 v0.2.2（190330）升级：首次进游戏约需补下 **1.3 MB** 的 `asset_textlpatch` 包（1,317,611 字节）；**不需要重下 11 GB 基础资源，也不需要重下约 4.6 GB 音频**。
- 升级服务端不需要重新拉取资源；本地移植版覆盖安装保留已下载的基础资源、增量包与音频缓存。
- 本版不新增外置资源包；`res-v1` 不重打。
- PR #3 增量资源中的非 Lua 部分（如 `resource_avglanguage` 等旧 190318 bundle）未整体替换，活跃基线仍沿用 190330 对应资源。
- 覆盖安装 `app-debug.apk` 后打开「GF服务端」点一次「启动」让代码包与证书生效；首次进客户端会因清单 190330 → 190331 重下约 1.3 MB 的 `asset_textlpatch` 包，属正常现象。

#### 发布资产口径（5 个）
- `app-debug.apk`：374,688,008 字节；SHA-256 `d1bd5052534b0507398252faa80a36632c4088164459ecf9dca01d9f8658043d`；版本 0.2.3 / versionCode 5；签名证书 SHA-256 `fe353c5114c660e109791bb7bac4a8091cdc65e59a0a03ec298875e9e8a86dcb`。
- `gf_cn_506_local.apk`：SHA-256 `c973de25ecd40a7b46b73784c3d9d04db84ecc982676985dc3ce04a1344ecfd5`。
- `GFSaveExport.exe`：SHA-256 `bc66820d5caade0ebb78eb8173982cbcfac8b794e6853443ceb88aac9be05a04`。
- `latest.json`、`SHA256SUMS.txt`：由发布暂存生成后由发布阶段回读（应与 `app-debug.apk` 的版本 0.2.3 / versionCode 5、大小与 SHA-256 对齐）；本条目不预填其大小与摘要，待发布阶段回读后补充。
- `gf_cn_506_local.apk` 与 `GFSaveExport.exe` 的字节大小以发布阶段从 Release 回读为准。

#### 验证范围（2026-12-31 回填）
- **机器门**：全部通过——`compile=ok; release_source=0; build_output=0; review_contract=0; pr3_compat=0; savepack=ok; resource_manifest=0; self_update=0; apk_inspect=ok`。
- **回归与历史门**：回归门 311 通过 / 0 失败 / 共 311（exit=0）；固定历史门 `Historical failures=6`（exit=1），与既有 6 项基线持平，**不称历史门通过**（见 `docs/HISTORICAL-GATE-RULINGS.md`）。
- **MuMu 实机（2026-12-31，adb `127.0.0.1:16384`，Android 15，服务端 App `com.gfserver.phone.debug` pid 3831 监听 8080/8443）**：本次未清数据、未卸载。
  - 190331 热更补下：升级弹窗「检测到有资源文件需要更新 是否继续？(资源大小：1.26 MB)」确认后下载 100%；客户端清单变为 `58cfb4f8…`（3,712,056 B），`New/b8cda06…asset_textlpatch.ab` 变为 `6e2f0cd2…`（1,317,611 B）；服务端日志 `GET android3060/…asset_textlpatch.ab` → `200 (1317611B)`，窗口内 4xx/5xx 为 0；logcat 无 SSL/证书/校验失败。
  - 进入主界面：关闭 98 个成就弹窗与每日签到活动后到达主界面（`05_main.png`）。
  - 二次冷启 60 秒无新增下载：等待 60 秒停在标题屏无更新弹窗；点击开始后直接进入标题界面「游戏开始」，冷启窗口 `android3060/*.ab` GET = 0，清单 SHA-256 仍为 `58cfb4f8…`；logcat 与请求日志无 SSL/证书/校验失败。完整证据见 `.tmp/v023_live/evidence.md`。
- **未覆盖 / 未逐项验证**：未逐项实机点验 PR #3 的 29 个 Lua hook（按方法级入口计 27 个：`ConnectionController` 19 + `GunData` 8）；未做全新安装 / 清空数据后的实机复测，覆盖安装步骤的 `base.apk` 摘要比对未在回填材料中提供；未逐项验证白天敌方合围补色、送礼刷新、人形同步、教学跳过、回归 PV 降级、副官问候、战斗返回教学 BGM、仓库大破立绘预览等 hook 的设备侧表现；音频、基础资源与增量资源的设备侧下载范围未在本版重新验收。观察到两次启动各 1 条非阻塞 `GotoAVG` Lua 热更日志错误、首次启动 1 次 `SocketException(111)`，均非 SSL/证书/校验失败且未阻止进入主界面。
- **本文档编写时已执行的只读核对（2026-12-31）**：`sha256sum .tmp/relfix/app-debug.apk` → `d1bd5052…`（374688008 B）；`python -X utf8 -B tools/sign_apk.py verify .tmp/relfix/app-debug.apk --profile server` → `OK verify: profile=server`（exit 0）；活跃 `ResConfigLocal` → `58cfb4f8…`（3712056 B），活跃 `asset_textlpatch.ab` → `6e2f0cd2…`（1317611 B）；`assets/server-code.zip` 内 `data/cdn/ResConfigLocal` 与 `data/cdn/android3060/…asset_textlpatch.ab`、`assets/server.zip` 内 `data/cdn/ResConfigLocal` 均与磁盘活跃文件同哈希。

---

## 2026-12-30（v0.2.2 热修：恢复 fake-ip 兼容，修复 VPN/TUN 下检查更新失败）

- 修复 v0.2.2 合并时删除 v0.2.1 fake-ip 兼容导致的回归：手机 VPN（Clash / mihomo 等 TUN fake-ip 模式）下 `github.com` 解析到 `198.18.0.0/15` 时，更新检查报「拒绝环回/私有/保留地址」。现恢复为仅对域名解析到 fake-ip 池（`198.18.0.0/15`、`fdfe:dcba:9876::/48`）放行且只连接 fake-ip 地址；IP 字面量与真实私有/环回/保留地址仍一律拒绝；`fetch_resources.py` 安卓/宿主两份同步修复。
- 同 versionCode 4 / versionName 0.2.2 重建并替换 v0.2.2 Release 资产，签名证书不变；该 12-30 热修构建的 `app-debug.apk` SHA-256 为 `edb33f34a2cbe774fae3a47a35147a917ec5ff1e278efeff8c7dcda5c1b5a242`，旧版 0.2.2（`57981870…`）请重新下载覆盖安装。此后本地又并入 190330 清单与 PR #3 Lua 热修并再次重建候选，候选 APK 摘要见下方「候选 APK」条目（每轮门禁 clean 重建会重签并改变 SHA-256；截至 2026-12-30 22:00 门禁重建后 `.tmp/v022-candidate/app-debug.apk` 为 `526e5689…`，`.tmp/v022-candidate/app-debug.prev.apk` 为 21:40 候选 `22950193…`；更早的 `e4c1cc14…`、`5793a3cc…`、`edb33f34…` 均已不在该路径）。
- 修复验证：`tools/verify_resource_manifest.py --candidate-v022` 75 PASS / 0 FAIL；相关进程内回归（fake-ip 放行 + 字面量拒绝 + 混入私有地址只连 fake-ip）通过。`tools/verify_self_update.py` 已同步 `5f62602`（MD3 UI 重构）后的静态契约，实跑 25 PASS / 0 FAIL（详见下方「候选 APK」）。本轮修复宿主快照门后按 ask 未重建 APK，实跑 `tools/verify_resource_manifest.py --candidate-v022` 为 74 PASS / 1 FAIL（唯一 FAIL 为 APK 新鲜度，下一轮门禁 build 重建 APK 后通过；详见 `docs/V022_PR3_LUA_FIX_REPORT.md`）。

## 2026-12-21（v0.2.2：装备/芯片上锁修复、敌方 AI 行为、兵棋网关本地化与后台保活）

### 服务端 APK（`app-debug.apk`，版本 0.2.2 / versionCode 4）

本次重点：修正装备/芯片上锁响应契约；敌方 AI 按关卡与敌队配置行动并补齐敌方回合占领；兵棋网关改为服务端内本地启动；新增服务端就绪探测与「进入游戏」入口；补充后台保活、并发下载性能与代理自动探测改进；并同版并入签到/锚定构筑/月卡/商店礼包/前线协议/好感迁移/大厅名片/章节解锁/大破立绘/人形扩编/增援占点等一批补充修复，以及非商业许可、首次启动免费声明与项目主页按钮。

#### 装备 / 芯片上锁
- 装备上锁/解锁（`Equip/changeLock`）：读取 `lock` / `unlock` 数组，按操作显式写入 `is_locked`，不再反转旧值。
- 芯片上锁/解锁（`Chip/changeLock`）：读取 `lock_chips` / `unlock_chips` 数组，同样显式写入 `is_locked`。这两路和下文的成功 ACK 都是**解码后**为 `[]`：HTTP 响应体仍编码，不加 `#` 前缀、不 gzip。

#### 敌方 AI 与回合结算
- 敌人移动决策接入三级优先：敌队 `5035.ai` / `ai_content` 优先；敌队 `ai=0` 且 `5035.if_stay=1` 时驻守不动；否则使用关卡级 `5016.enemy_ai_type`。夜战/通用 `-1` 按随机 AI 处理（2026-12-21 定）。
- 按配置执行随机、进攻指挥部、巡逻（`ai_content` 路线，含 1 格警戒）、警戒（`ai_content` 范围）、扩张、锁定等 AI；每个敌方实例每回合只走一格。
- 敌人移动不再避让我方梯队所在点：敌人撞上我方梯队即触发战斗。
- 敌方回合结束（`Mission/endEnemyTurn`）按与己方相同的占领规则结算：敌方占据的非敌占点在回合结束后归属敌方；敌我同点不占领，归属留给后续战斗结算。

#### 兵棋网关本地化
- 服务端启动时在同一进程内启动 `chess_gateway`（默认监听 `127.0.0.1:19711`），客户端直接连本机回环；不再依赖宿主机 `10.0.2.2:19711` 的旧网关。用 `GF_CHESS_GATEWAY_HOST` / `GF_CHESS_GATEWAY_PORT` 覆盖监听地址；`GF_CHESS_GATEWAY_DISABLE=1` 禁用进程内网关。另有 `GF_CHESS_GATEWAY` 用于覆盖下发给客户端的连接端点，不改变监听地址。

#### 服务端就绪探测与「进入游戏」
- 服务启动后持续探测 8080 / 8443 端口与 `/admin/api/health`；就绪后主界面显示「运行中 · 已就绪」，未就绪时显示等待状态。
- 主界面新增「进入游戏」按钮：等待服务端就绪后再拉起游戏客户端；未就绪会给出提示，不会在未就绪时误启动。

#### 后台保活
- 新增静音 `AudioTrack` + `MediaSession` 保活，并将前台服务类型声明为 `dataSync|mediaPlayback`；前台服务超时时切换回退到 `mediaPlayback` 继续运行。
- 说明：针对部分机型后台被系统挂起的反馈，这套保活改动仍需真机长时间复测确认，本版不宣称已彻底解决。

#### 并发 / 下载性能
- 服务端将 TLS 握手移出 accept 线程（在工作线程完成），慢握手不再阻塞新连接。
- 启用 HTTP Keep-Alive（`timeout=15, max=200`）；文件下载支持单段 `Range` 请求并返回 `206 Partial Content`。
- `/android3060/` 热更从 `.temp` 清空后发出的 `bytes=0-` 按全量 `200` 处理；命中有效区间的续传回 `206` 和 `Content-Range`。先打开文件，从实际下发的同一文件句柄计算长度；索引命中后文件消失仍回 `404`。已离线验证状态、响应头和夹具字节，未验证设备实际续传或整包端到端摘要。
- 监听队列（backlog）从 128 提升到 256；端口绑定失败时重试 12 次、每次间隔 0.4 秒。
- 资源索引改为分桶索引 + 分桶缓存快照（保持同源一致性并降低每次查找开销）。

#### 代理自动探测
- 管理台拉取资源时，代理留空会先用 GET 探测直连；失败后才探测本机 `127.0.0.1` 与模拟器宿主地址 `10.0.2.2` 的常见代理端口。无论资源目标是 HTTP 还是 HTTPS，代理探测和实际传输都要求 `http://` 代理支持向已校验的公网数字 IP 发 CONNECT。代理拒绝 CONNECT 时，不改用旧式代理 GET，也不把目标域名交给代理解析。
- Android 自更新单独用 `latest.json` 探测直连；清单和 APK 下载也复用固定地址传输，逐跳校验公网地址，禁止 HTTPS 降级为 HTTP。原域名仍用于 HTTP Host 和 TLS 证书校验/SNI，不用于代理 CONNECT 选路。
- 两路都以手填 `http://` 代理优先：不自动探测，代理失败不回退直连。自动探测选中的代理会在管理台的拉取或更新检查结果中提示。

#### 签到 / 锚定构筑 / 建造与月卡（补充修复）
- **每日签到**：按北京时间累计领取本月下一格，断签不跳格；同日重试不重发、不重写月签。L1 `attendance_type1_day` 记实领格数，登录及签到回包另算展示游标，仅下发展示时间受 Int32 上限影响；可信旧档游标兼容为只读投影，七日补给独立。第 3 格奖励包 2702 的 `10603 ×24` 与 `user_info.bp_pay +24` 各入账一次，也支持 `gun_id` 人形奖励。
- **锚定构筑**：仅快速构筑读取 `special_develop_quickInput`，按槽位数乘此值扣道具 3；成功返回 `develop_result` 和实际 `wish_gun_with_user` 进度，内部拒单的两键明确为 `null`，网关以 `error:202` 返回拒单（包括 `setWishGun` 目标无效）。缺失 `wish_gun_num` 拒绝并留痕；`develop_act_info.develop_type` 取自活动条件。
- **普通建造资源不足花钻石购买**：`Mall/quickBuyResource` 以 `resource` 中的数值为宝石成本（人力、弹药或口粮成本 100 → 832），原子扣钻并同步两份钱包。成功 ACK 解码为 `[]`；缺字段或非空全零不改档，显式空对象、非法成本、超限或余额不足拒单。
- **快建 / 领取全部**：登录时自动补齐 `item_with_user_info` 中缺失的道具 id（幂等、保留数量、唯一编号），确保服务端下发 item3 数量；客户端 `quickDevelop` 的实际取值来源和显示效果待实机验证。
- **钻石 / 物资 / 自律月卡**：新增按北京日界的每日权益幂等结算（同日重复不发、跨日续发、过期不发），购买当日权益立即到账、续费按到期日顺延 30 天；钻石卡每日 30 钻，物资卡每日 500/500/500/300，自律月卡有效期内自律作战批量上限 3→5（过期恢复 3）。
- **商店购买礼包即时生效**：`Mall/gemToGiftbag`、`gemToItem`、`gemToResource` 成功响应返回实际发放的 `prize`（`Package` 内容，含道具/人形/核心/资源等），服务端购买成功即入账，客户端能否免重登显示仍待实机验证；状态 0 分支保持原响应且不白扣。选择池礼盒（融合/重装组件/人形池）无有效选择拒绝开箱且不扣箱，`prize_all` 多值 sangvis / vehicle_component 不再被整包全发；`num>1` 份数缩放的入账与回显（含 `Sangvis/exchangeMall`）一致。
- **前线协议**：协议点数（`10606`）单一真源改为 `item_with_user_info`，登录自动同步；奖励改为按全列发放，不再丢 `gift` / `coins`（旧 7 列缺行才回退并保留数量缩放）；`getBonus` 的 `type=99` 按当期 `boxes` 解锁并发放全部道具（如 45 期 140089/140090），返回 `unlock_items` 与 `battlepass_id`；`getAllBonus` 的 `free_bonus` / `paid_bonus` 返回对应等级的 `Package` 值，`type=1/2` 数组口径保持不变。
- **默认好感**：旧存档中人形好感为 0 或缺失时，登录迁移为 50 心（500000）；新获得人形默认即为 50 心，已有好感与上限/誓约字段保留；铁血单位不变。
- **大厅名称 / 展示编队 / 名片 / 改名 / 登录昵称**：`Friend/setTeam`、`setCard`、`setDorm`、`setIntro`、`setMedal`、`setMedalIsVisible` 六个设置接口成功时返回编码的 HTTP 响应体（无 `#` 前缀、不 gzip，解码为 `[]`），并按真实键落库 `user_friend_info`（`setTeam` 按 `team_id`/`group_id` 从人形表构造 5 行编队；`setCard` 四键含 0 全落库；`setDorm` 只写 `dorm_id`；`setMedal` 按 `medal_ids_arr` 生成奖章与展示；`setMedalIsVisible` 正确处理 0/False）。新增改名卡（`item 13`）登录补齐（幂等）与 `Index/modName` 扣卡改名（不足报错、不改名、不扣负数）；`Index/setUserName` 成功返回明文 `1`、非法返回 `error:9`。
- **章节解锁**：主线确有胜场时创建或解锁配置指向的后续关卡，保留旧行的勋章、胜场与评级；登录补齐缺行并根据历史胜场补开放，章游标只向前推进，不强开旧档无胜场的锁定首关。撤退接口的胜利响应可在顶层下发 `unlock_mission_ids`，胜利对象也可带 `gf_story_rows`；两者是服务端胜利响应字段，不是上文的空数组成功 ACK。190327 挂载的结算 Lua（190329 沿用）在 `AnalysisMissionResult` 中仅在原生接受主线胜利后消费 `gf_story_rows`，补缺行、解除关闭标记并保留旧进度，不消费 `unlock_mission_ids`。隔离 Lua 桩覆盖旧进度、非主线和重放；设备即时显示待验。
- **活动配置与仓库大破立绘**：活动配置、客户端版本键与生成表包一并提交。只有提交记录（HEAD）可读、当前代失效且记录中的上一代通过校验，才回退读取上一完整代，不重新打包；整份记录不可读或格式未知时停止读取，不猜代、不重建。有记录但没有可校验的当前代或上一代时，也不回到旧基线。没有提交记录时，无法证明同代的旧版活动文件保留原件，暂用已校验的 APK 基线和默认活动状态；请按管理台提示确认草稿后重新应用。5180 的到期随机箱及关联人形池的到期调用函在**下次重建配置表时**清除到期串，不在启动时清理。基线的 `naive_damage_switch` / `skin_naive_damage_switch` 均为 `1;1`，与 `stc_version.json`、`game_config_info.json` 配套下发；大破立绘实际显示待实机验证。
- **人形扩编持久化**：`Gun/combineGun` 的核心库存唯一真源改为 `user_info.core`（读取与扣除都走该字段，不再查道具 10 行）；修复扩编后客户端本地显示 +1、重登/重进却回退旧编制数的问题；核心不足时在写盘前拒绝，不扣不改档（不重写 `l1.json`，仅留具体「核心不足」日志），目标/同名/锁定/在队保护与装备解绑保持原样。
- **发奖路径坏档防护**：`_grant_package` / `_chess_grant_gift` 等发奖落账对 `*_with_user_info` 坏容器（`None`/标量/`dict`/夹杂非 dict 行）按 `state.rows_list` 归一为 list 并留痕，不再抛异常；`_merge_package` 统一下沉 `gem_pay` / `sangvis` 合并（生涯一键领取/任务/活动响应不再丢这两列）。
- **增援第二梯队自动占领**：`Mission/reinforceTeam` 仅允许有效部署类型且落点权威归属为我方（`belong==1`）时登记增援队伍的落点行（`team_id`/`belong=1`）、归属与 `team_spots` 并落盘；同点先复用同梯队行（优先无敌方字段），其次复用无占用空行，最后才复制模板。非我方点位（敌方/中立）拒绝登记且不改敌方字段/归属，第二梯队移动后回合结束可正常变蓝占点。
- **主线关通关后保持关卡选择界面（Lua 热修）**：`CommonCombatSettlementController` 的 `JumpSence` / `OnClickLastScene` 仅对 5016 主线关（`campaign>=0`、`duplicate_type==0`、`if_emergency∈{0,1,3}`）且非 daily 的场景优先 `GotoScene('MissionSelection')`；daily、非主线与信息为空保持原生行为。`OnClickLastScene` 保留可点击闸门与「有战役币」原生分支，并在 `getCoin` 检查之前补回排队演出闸门（`GameData.queuePerformance.Count >= 1` 时交回原生播放掉落/`DequeuePerformance`），不丢弃排队掉落演出。结算 `Start` 只保护结算后的当前关卡奖章写入：缺少当前 `Mission` 行时跳过 `medal1` / `medal2` 写入。
- **首页欢迎对话框（Lua 热修）**：隔离 Lua 桩以原生欢迎调用返回有效播放 ID 为触发证据；播放失败、无台词、首页不活跃或已有原生台词时不补显示。尚未在设备上确认实际声音、对话框或两者同步。
- **PassBuy 刷新控制器查找过滤**：购买成功后尝试刷新 `PassOrderController`，付费轨是否即时更新仍待实机验证。回退查找（`FindObjectsOfTypeAll`）按 `gameObject.scene.name` 非空过滤非场景 prefab 资产对象，避免对 prefab 调刷新接口刷错误日志。
- **PassBuy 购买响应读取修复（Lua 热修，待设备验证）**：`CreateConnection<RequestGetBonus>` 的回调对象不是响应。190322 历史补丁曾用 `util.hotfix_ex` 包装 `SuccessHandleData`；当前对该方法使用 `xlua.hotfix` 显式卸载钩子、受保护调用并重装，通过 `DecodeAndMapJson` 读取 `www.text`。按请求身份匹配，只有同一期且状态、余额均有效的购买回包才交给原生处理。
- **issue #3 补充反馈修复**：签到奖励字段 `inf`/`1e999`/非数字/非对象行安全回 0 不抛异常；`auto_mission_act_info` 为 `null` 时自律 start 归一为 list 写回并响应回 list、quick/finish 正常结算；`Friend/visit` 的 `gun_with_user_list` 过滤空槽 `gun_id<=0`；`_profile_int_value` 拒绝 bool、`_int_id_list` 拒绝 bool/负数/非整型浮点；`_wish_cond_params` 对非 dict 事件返回 `{}`；运行 `verify_resource_manifest.py` 前须准备仓库内普通 `.tmp` 目录，不能是链接或重解析点。

#### 合作者分支与补充复核
- 同版合入 `sanhuaz/integration` 的战斗回合与前线协议结算、成就/生涯、签到和 190318 客户端补丁工作；与后续返修集成，不表示固定历史门通过。
- 同点混编移动只移指定枪娘梯队或铁血队，其他单位、敌情和血量留在原点；整局败场清掉尚未结算的接敌队号，避免影响同图重开。
- 签到旧锚点不覆盖可信的本月领取日；物品坏行清理不改有效行；锚定配方四资源不合法时安全拒绝。
- 快速资源购买及前线协议在锁内复核拒绝，不写盘或提前建立新期；商城扣费前验证净奖包，自律月卡空包不触发协议点数镜像同步。
- PassBuy Lua 按请求身份捕获响应，按所查询期号判定权益；协议页重激活后限频重试，换期或切档不继续旧任务。结算 Lua 先清后跳，跳转失败不重复清理。190324 和 190326 的离线结果仅作历史记录，不作为当前候选的实机证据。

#### 本地双档（PR #3）
- 本地移植版的「GF服务端」全新安装时默认使用新号；已脱敏的旧示例号作为独立选项保留。两档可来回切换，各自保存进度。覆盖升级应沿用已有存档与选档现场，不用示例号覆盖已有进度；升级前请先备份。
- MuMu NX（Android 15）管理台实机双档：未受管原档切到新号时自动保存 `local` 槽（176237B）；新号实时导出的 3 成员 `l1`/`mail`/`friends` 哈希与内置新号种子一致，管理台显示「当前账号：新号」；再切回本地档后服务恢复就绪，导出 8 个存档文件哈希与切换前逐项一致，新号另存 `new` 槽（24638B），管理台显示当前账号为本地档。
- 未做清空数据后的全新安装实机复测；默认新号首装由构建/逻辑测试覆盖。

#### 许可协议与首次启动声明（新增）
- **PolyForm Noncommercial License 1.0.0**：仓库新增根目录 `LICENSE`，本项目作者原创的服务端代码、工具与脚本、文档按 PolyForm Noncommercial License 1.0.0 授权，仅限非商业用途；《少女前线》游戏相关的美术、音频、文本、商标等素材与第三方组件权利归原权利人所有，不在本许可范围内。README 同步新增「许可协议」说明。
- **首次启动免费声明**：服务端 App 首次启动时弹出一次对话框「本软件完全免费，如果你是付费购买获取的，说明你被骗了！」，使用 SharedPreferences（`gf_res` / `first_launch_notice_shown`）记录，之后不再重复弹出。
- **「项目主页」按钮**：服务端 App 主界面标题区新增「项目主页」小按钮，点击用系统浏览器（`Intent.ACTION_VIEW`）打开 `https://github.com/molt213/GF-server`；没有可用浏览器时只提示、不崩溃。

#### 已知客户端侧限制
- 物资月卡权益只入账一次。若显示增量的回包丢失，本次会话不会自动补发；重新登录会用完整钱包恢复显示，之后首页不重复加发。506 客户端断线恢复后是否会自动重新登录仍待设备验证；请勿为刷新显示重复购买。
- 战斗画面底部资源显示拖影：属于客户端渲染 / UI 表现，本轮未做服务端改动，无法从服务端归因或修复。
- 滑动条界面卡顿：属于客户端界面流畅度表现，本轮未改，无法从服务端归因或修复。

#### 发布门禁与版本
- 发布门禁新增递归私钥块扫描：扫描整个 APK 顶层条目与所有内嵌 zip 容器（含 `server.zip`、`server-code.zip`、`app.imy` 及其嵌套 zip），仅允许服务端运行所需的 `server.zip!certs/server.key` 与 `server-code.zip!certs/server.key`；其它任何路径出现 PEM 私钥标记即判失败。
- 内置更新验收（`tools/verify_self_update.py`）新增两项检查：服务端 App 首次启动免费声明（精确文案、`AlertDialog`、SharedPreferences 只弹一次）与「项目主页」按钮（`Intent.ACTION_VIEW` 打开 GitHub 地址）；并检查根目录 `LICENSE` 为非商业许可、README 明确非商业授权范围，以及四份说明文件不含禁用词。文档约定使用「本地移植」；门禁并不检查该词是否出现。
- 版本号升至 0.2.2 / versionCode 4，内置更新门禁与 `latest.json` 版本期望同步。
- **候选 APK（2026-12-30 PR #3 Lua 热修重建，替换 2026-12-29 构建；每轮门禁 clean 重建会重签并改变 SHA-256，本节不把单次摘要固定为“当前值”）**：`app-debug.apk` 374,688,008 B；截至 2026-12-30 22:00 门禁重建后的磁盘状态（`.tmp/v022-candidate/app-debug.apk` 与 `android-server/app/build/outputs/apk/debug/app-debug.apk` 同值，22:00:05）SHA-256 为 `526e56899a31e9f2007f522bdf915dd675ea4ef03c9cadf3433d2ad31e22dc14`；当时 `.tmp/v022-candidate/app-debug.prev.apk` 为 21:40 候选 374,688,008 B / SHA-256 `22950193a8b8ec5f153e4e880787d7d0e22001cc687554d4726b7b606668e6a2`；更早的 20:57 候选 `e4c1cc14dce586e5019b75207f1deb0273f76523d626a60de8b7555d960ab74a`、20:10 候选 `5793a3ccfabbe78ae56f1e98b04829ed3ee8f39594dd8efa3898467e86b3f49d`、12-30 fake-ip 热修构建 `edb33f34a2cbe774fae3a47a35147a917ec5ff1e278efeff8c7dcda5c1b5a242` 与原 12-29 构建摘要 `57981870…` 均已不在 prev 路径/已作废）。注意：`tools/build_clean_apk.py --candidate-v022` 每轮门禁都会 clean 重建并重新签名，实测连续三次构建的 `server.zip`（732 成员）与 `server-code.zip`（55 成员）内部成员内容 SHA-256 完全一致，但 zip 容器元数据、`classes3.dex`（300084→300092→300088 B）与签名相关字节会变化，APK SHA-256 会随每次重建漂移；22:00 与 21:40 两候选外层仅 `assets/server.zip`、`assets/server-code.zip`（同大小，成员内容 SHA-256 全同：732 / 55 成员）与 `classes3.dex`（均 300088 B，CRC 不同）不同，内嵌 `data/cdn/ResConfigLocal`（`58cfb4f8…`）与 `asset_textlpatch.ab`（`6e2f0cd2…`）均与磁盘一致；此处只记录截至 22:00 门禁重建后的磁盘快照，后续重建应以当次构建输出、`tools/sign_apk.py verify --profile server` 与 `tools/verify_resource_manifest.py --candidate-v022` 为准，不把该摘要当作跨重建固定常量。签名证书 SHA-256 `fe353c5114c660e109791bb7bac4a8091cdc65e59a0a03ec298875e9e8a86dcb`（`tools/sign_apk.py verify --profile server` 实跑 OK）。`tools/build_clean_apk.py --candidate-v022` 前轮构建成功（75 项检查 PASS，但末尾宿主快照门因外部并发写入 `.tmp/client_patch` 误报 exit 1；本轮已把宿主门 `.tmp` 保护范围收敛到验证依赖条目，详见 `docs/V022_PR3_LUA_FIX_REPORT.md`）；本轮按 ask 未重建 APK，实跑 `tools/verify_resource_manifest.py --candidate-v022` 为 74 PASS / 1 FAIL（唯一 FAIL 为 APK 新鲜度：本轮修改 `verify_resource_manifest.py` 后未重建 APK，下一轮门禁 build 重建 APK 后通过）；`tools/verify_self_update.py` 实跑 **25 PASS / 0 FAIL（exit 0）**：已将 `5f62602`（MD3 UI 重构）后的静态契约同步为当前 UI——`AdminActivity` 顶栏「软件更新」入口绑定 `selectModule(5)`、5 个底部页签与 `updatePage` 可见性链；`MainActivity` 的「项目主页」按钮改为 `Ui.button(...)` 并挂 `appBar`/根视图，Java 探针同步扩展；`CODE_EXTRA` 24 项，`server-code.zip` 含 31 个 Python 源，`server.zip` 含 `.builtin-seeds/new.seed.zip`（187659B）与 `legacy.seed.zip`（2052599B），无其他存档；旧包 `.tmp/relfix/app-debug.apk` 未覆盖。
- 音频尾缀修复记录为 `ResConfigLocal.resVison` **190320 → 190321**，包长 1278696 → 1278693 字节；前后摘要见发布说明。历史重打包记录称 **190319 → 190320** 只改 `CommonAudioController`、保留 986 条音频元数据及清单尾部，包长 1278519 → 1278696 字节；缺 190319 逐项快照，不能在本轮复验。190307 与当前包的累计差异不能证明 190318 → 190319。**190321 → 190322** 及包长 1282832 字节亦为 PassBuy 修复的历史记录，不作为当前包实测。

- **回归执行范围**：原登记 300 项中仅执行逐项确认安全的 150 项，150/150 通过；其余 150 项未执行（119 held + 31 dropped），不称 300 项全套通过。
- [固定历史门差异裁决](docs/HISTORICAL-GATE-RULINGS.md)：固定基线 `41085da7eb5c6278a43978cbdd85077a30577b16` 的当轮历史子门原始退出 `1`；逐行核对的 9 条 FAIL 均属已裁决的六组，无新增未知项。不称历史门通过，也不据此认定全量回归或候选验收通过。

### 升级说明
- 覆盖安装前请先备份存档，再升级「GF服务端」；升级不应重置进度或擅自切档。MuMu NX（Android 15）实机覆盖安装候选成功，设备 `base.apk` 摘要与候选一致；未受管旧现场升级后未自动切号，服务启动前 8 个存档哈希与备份一致；启动后仅按既有 `_startup_supply_all_teams` 将 5 个梯队人形 ammo/mre 从 4/9 归位到 5/10，`l1` 117 顶层键一致，无进度丢失。服务显示「运行中 · 已就绪」，8080/8443 监听，health `ok=true`，部署代码标记 `6d913fb4c757440799dfafd03525ff05a92d524b08f58b2b93ee16db7a613b6e` 与候选 `server-code.zip` 一致。已完整安装且可复用的基础六卷、既有增量和音频无需重拉，缺失或损坏项按资源检查补齐；设备上的资源下载范围未在本轮验收。
- **资源基线与新增资源**：客户端清单 `ResConfigLocal.resVison` 升至 190331 仅用于 PR #3 客户端 Lua 热修；资源仍保持 190330 基线与六卷，外置新增资源版本 190331 尚未分配，真实外部增量包与可信配对描述尚未生成，候选 APK 不含真实 `external-pair-v1.txt` 描述。PR #3 的客户端 Lua 热修已合入活跃 `asset_textlpatch`，但旧 190318 增量资源包其余资源未整体替换，也未在本轮实机下载。新增资源只追加独立增量包：不得同名替换 `res-android3060-extra-190307.tar`，也不要求重下已完整安装的基础六卷，也不得把客户端清单回退到 190330 之前。
- **音频升级修复**：旧缓存中的空文件或全零 `.bytes` 可能导致无声。Lua 热修仅清理白名单内确认无内容的缓存，标记读取失败时不写完成标记，下次加载重试。未取得 v0.2.0 原件，不能断言客户端只按长度判断。历史日志支持热修加载早于二次资源检查，但新版自动补下、出声与二次冷启仍待设备验证，见 `docs/RELEASE-NOTES-v0.2.2.md`。
- **清单 190321**：修复非首块四字节尾缀被误判为音频文件头、提前标记清理完成的问题。客户端需增量更新 `asset_textlpatch`（约 1.3 MB）。若缺失全部音频，可能需从本地服务端补下约 4.58 GB；未自动补齐时请在标题屏校验资源或重进游戏。
- **清单 190324（历史离线候选）**：`asset_textlpatch` 包长 1283433 字节；清单 `crc=0` 与包文件 CRC32 `9A7037C3` 是不同的值。历史记录称 190323 → 190324 只更新 PassBuy 和通关结算脚本，并记载 190323 包 CRC32 `BF5A6754`；本轮未取得 190323 相邻原件，不能复验这两个结论，累计差分也不能代替相邻差分。190321 的设备证据不适用于 190324，该历史候选未实机验证。
- **清单 190326（历史离线候选）**：相邻读回记录为 **190325 → 190326**，620 项中只改结算与音频两份 Lua，其余 618 项、挂载、986 项音频清单、映射和尾部不变。该版本没有挂载后续 190327 的 `gf_story_rows` 消费者。音频清理在目录不存在时不写完成标记；历史结果不证明设备目录最终就绪或成功补下。未合入 `ConnectionController` 或 `GunData` 候选补丁。
- **清单 190327（历史离线候选）**：前线协议按已显示价格确认；结算 Lua 只消费原生接受的主线胜利中的 `gf_story_rows`；欢迎框与音频目录迟到重试的证据仅为隔离 Lua 桩。相对 190326 只改前线协议、结算和音频三份 Lua；包长 1284133 字节，SHA-256 `6a3d4cf173ba77f0118784ab4080f4bda76ef34fafe58b2a34e1269d3e0311ff`。打包器须成对读回热修包和清单；有待恢复事务或两者不匹配时禁止生成候选。尚未实机验证。
- **清单 190328（历史离线候选）**：购买刷新只由同会话、同一期且关联原购买框的页面消费；销毁的购买框不会阻断迟到失败回调。欢迎语音钩子在原生异常时先恢复再抛出；音频清理在原生复查处验证文件可见后才盖章。相对 190327 只改前线协议和音频两份 Lua。包长 1285887 字节，SHA-256 `1975bd462c1ae8cc522f59b6da0a43fc97e12c7849e89bf68f545a90e2061b4d`，仅通过离线专项，尚未实机验证。
- **清单 190329（历史离线候选）**：前线协议购买在切期后仍按原请求核对同会话钱包与权益，只刷新匹配页面；一般大厅提示不遮掉第一次欢迎；音频仅在原生比较时确认 986 项均就绪才记完成，原生异常后恢复重试挂钩。相对 190328 只改前线协议和音频两份 Lua。包长 1286262 字节，SHA-256 `048e7d9550ee5f6e5a1b3d5c7c114c482813ff11427445649a65a03abc492ba6`；已跑隔离 Lua 专项，尚未实机验收。
- **清单 190330（上一资源基线）**：前线协议购买按服务端成交顺序更新余额，迟到的旧回包不再回滚钻石；已确认的购买不会因界面更新出错而提示重买。音频迁移同时核对文件头和清单长度，忽略旧完成标记，保留非零异常文件供原生检查。仅更新这两份 Lua；设备上的购买、下载与播放未在本轮验收。
- **清单 190331（当前资源基线：PR #3 客户端 Lua 热修）**：相邻读回 190330 → 190331 仅替换活跃 `asset_textlpatch` 的 3060/ConnectionController 与 3010/GunData 两个槽（`docs/patches/connection_3060.lua` 整文件 24171 B；`docs/patches/damage24_wip.lua` 的 `__AVAILABLE__` 替换为活跃 `local available=` 表 21582 B），其余 618 个 TextAsset、620 个容器映射、986 项音频清单、挂载与 17624 字节尾部不变。PR #3 的客户端 Lua 热修 29 个 hook 已真正合入活跃包，包含白天敌方合围补色（`gf_enemy_surround` / `RequestStartTurnHandle` / `[gf-surround]`）、送礼刷新（`gf_gift_after`）、人形同步（`gf_gun_add_list` / `gf_guide_roster`）、教学同步（`ChangeGuideStatus` / `SetGuideFinish` / `InvokeShowSkipLeft`）、回归 PV（`[returnback]` / `StartPlayPV`）、仓库大破立绘预览（`SwichPicLive2D` / `OnClickPic` / `LoadPic` / `OnClickReturn`）以及副官问候、战斗返回教学 BGM（`[BUG-14]`）等；旧 190318 增量资源包其余资源未整体替换。`asset_textlpatch` 长 1317611 字节，SHA-256 `6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2`，文件 CRC32 `281D8F81`，`fileHash` `CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3`；清单 `ResConfigLocal` SHA-256 `58cfb4f857abd79555312008d4e58d4504f59e1743f131aee2a220520f91d451`。客户端实际重下、显示与设备侧验证仍待验收。
- 覆盖安装后打开「GF服务端」点一次「启动」让代码包与证书生效，再点「进入游戏」（或直接进入客户端）。
- 升级后首次打开「GF服务端」会看到一次免费声明弹窗（点「我知道了」即可）；主界面标题区右侧新增「项目主页」按钮。
- v0.2.1 的音频/清单等注意事项继续适用：若此前已升级到 v0.2.1 并确认客户端音频正常、服务端音频缓存已重建且 190307 增量资源已补齐，客户端热修预计只需补下约 1.3 MB；另行追加的外置增量按资源检查结果补齐。从更早版本升级的设备仍需按 v0.2.1 说明补齐 190307 并等待 986 个音频 `.dat` 重建（约 4.58 GB）。
- **本轮未验项**：后台保活长驻、欢迎语音实际播放/显示、物资月卡在线跨北京时间午夜后的客户端刷新、清空数据后的全新安装实机复测、真实外部增量包及其可信配对描述（外置新增资源版本 190331 未分配；190331 仅作清单 Lua 热修版本）、设备上的资源购买/下载/播放及 PR #3 Lua 热修的设备侧重下与生效均未在本轮验收；默认新号首装由构建/逻辑测试覆盖。

---

## 2026-12-19（v0.2.1：190307 资源、错误提示中文化、启动自动检查更新）

### 服务端 APK（`app-debug.apk`，版本 0.2.1 / versionCode 3）

本次重点：把 190307 活动与资源版本正式落地，同时让管理台的网络错误变成用户能看懂的中文，并在启动时自动检查更新。

- 合并 PR #2：活动控制、采购主题与概率、登录背景、VA-11 联动、新号主线解锁、装备与情报点、四资源自然恢复、许愿建造、黑卡 10:1 抵扣，以及管理台写接口防护等修正。
- 资源清单升级到 **190307**，并带 986 个音频 `.dat` 的**双真实载荷**配方（两个 ZIP 条目都是真实音频，不再是零占位）。音频缓存会按新清单判定 stale 并重建：986 个 `.dat` 合计约 **4.58 GB**，首次升级要预留这部分空间；原有 11 GB 基础资源卷继续复用。
- 管理台「从 GitHub 拉资源」：拉取失败不再直接甩出 `URLError: <urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING] ...>`，改为按原因给出可操作的中文（TLS 被阻断 → 填代理/换源、超时、连接被拒绝、404、限流等）；`SHA256SUMS.txt` 首步带短重试，GitHub 抖动不再整次失败。
- 新增 **190307 增量资源包**拉取：同一个 Release 目录里的 `res-android3060-extra-190307.tar`（443 张图、目录 JSON、15 个 canonical 资源包）与基础卷一起按 `SHA256SUMS.txt` 校验后流式解压。设备已装基础资源时自动**跳过 11 GB 基础卷，只补约 0.4 GB 增量**，结果提示里会明确写「已跳过基础卷，只补增量包」。增量包不随安装包分发，管理台在缺少时会提示并引导拉取。
- **更新服务端不需要重新拉取资源**：覆盖安装保留已下载的 11 GB 基础资源与增量包；管理台「资源」页常驻显示「基础资源：已就位（N 个资源包）。更新服务端不需要重新下载资源」或「基础资源：未安装」，不必再点一次拉取来试探。
- 基础卷只有**完整落地**才算已装：成功解压后在 `data/cdn/android3060.base-ok` 写一份「本次基础卷集」的完成标记（卷名 + SHA-256），标记与源一致才跳过 11 GB；缓存里还有没处理完的基础分卷、或源上基础卷更新时会接着完成/重拉，不会把解压到一半被中断的目录当成已装而永久缺文件。v0.2.0 及更早（无完成标记）仍按 `*.ab` 数量判定，老设备不回归。
- 资源损坏或上次没装完时，可长按「从 GitHub 拉资源」勾选「强制重新下载 11 GB 基础卷」再拉取；默认不勾。
- 增量包已就位时不重复下载（管理台按目录第一层的图标/横幅/登录背景数量判定，满足即返回「基础资源与增量资源包均已就位，无需下载」）。增量包解压只允许落到 `data/cdn/`、`data/theme_icons/` 与 4 份只读目录 JSON，脚本/可执行文件一律拒绝并中止解压，避免远端归档覆盖代码或玩家数据。
- 覆盖升级到 v0.2.1 的老设备若还缺增量资源，管理台「资源」页与启动时（每 24 小时最多一次）会明确提示「缺少 190307 增量资源包」，引导点「从 GitHub 拉资源」补齐。
- **覆盖安装自愈（12-18 遗留）**：`certs/server.crt` 与 `certs/server.key` 纳入 `CODE_EXTRA`（共 24 项）。旧版代码包只搬 `*.py` 与数据文件，覆盖安装后设备上仍是旧证书，客户端会表现为「无法获取服务器列表」；升级后每次启动按索引校验并原子修复证书。
- 启动时**自动检查更新**（静默）：只读 `latest.json`，发现新版本用 Toast 提示「到管理台 → 更新 下载并安装」；失败不打扰用户，只写服务端日志。不自动下载、不自动安装，结果按当前版本缓存，管理台更新页直接复用。
- 修复使用作战报告书等人形经验礼物后经验条/等级不刷新的问题（此前服务端已入账但界面不更新，需重登才看得到；现在赠送后立即上涨，并支持全部 24 件经验礼物）。
- 管理台更新页文案同步：已装基础资源时只补 0.4 GB 增量；拉取弹窗写清基础卷 11 GB + 增量 0.4 GB 的组成。
- 新增：首次打开服务端时申请电池优化豁免（系统弹窗，请点允许；已豁免则不再弹）。
- 门禁固化：构建验收会检查 APK 内不含 `data/theme_icons/` 与 `loginbg_*.jpg`，`banner_*.jpg` 只允许历史文件，`make_assets.py`/`Payload.java` 不得出现放行增量图片的规则。
- **升级后首次进游戏**，客户端会按新清单重新下载全部音频（986 个音频包约 4.6 GB）与 7 个更新的资源包（约 96 MB），属正常现象、不是资源丢失，请保证手机剩余空间充足（建议 8 GB 以上）。

> 约定：自 v0.2.1 起，新增资源包一律通过管理台「从 GitHub 拉资源」外置下载，不再打进服务端安装包。

### 升级步骤

1. 下载新的 `app-debug.apk` 覆盖安装（保留存档与已下载资源）；
2. 打开「GF服务端」点一次「启动」，让代码包与证书自愈；
3. 进入管理台「资源」页点「从 GitHub 拉资源」，已装基础资源时只会补 190307 增量包（约 0.4 GB）；
4. 首次打开客户端时，本地服务端会按新清单重建音频缓存（约 4.58 GB 的 `.dat`）。

---

## 2026-12-19（补记：每版 Release 自带三件套）

- v0.2.0 Release 补齐客户端 APK `gf_cn_506_local.apk` 与存档导出工具 `GFSaveExport.exe`（此前只放了服务端 APK、`latest.json`、`SHA256SUMS.txt`）。
- 从现在起每个正式 Release 统一自带三样：`app-debug.apk`（服务端 APK）、`gf_cn_506_local.apk`（客户端 APK）、`GFSaveExport.exe`（存档导出工具）；另附 `latest.json`（内置更新清单）与 `SHA256SUMS.txt`（全资产 SHA-256 校验）。
- `apk-v1` 仍保留历史归档（含旧服务端 APK、同一份客户端 APK 与存档导出工具），不再更新。

---

## 2026-12-18（v0.2.0：服务端内置检查更新）

### 服务端 APK（`app-debug.apk`，版本 0.2.0 / versionCode 2）

本次重点：服务端 App 自带「检查更新 → 下载 → 安装」，以后不再需要手动找 APK。

- 管理台新增第 6 个页签「更新 / UPDATE」：点「检查更新」读取 GitHub 最新正式 Release 目录里的 `latest.json`，与当前安装包比对；发现新版本时显示版本号、大小与更新说明。
- 点「下载并安装」从同一目录下载 `app-debug.apk`，页面显示百分比、已下/总量、实时速度与剩余时间（支持断点续传与自动重试）。
- 下载完成后依次校验 SHA-256、包名、版本号与签名证书，全部与当前已装应用一致才调起系统安装器；任何一项不符都不会安装，也不会留下坏包。首次安装需在系统里允许「GF服务端安装未知应用」。
- 覆盖安装保留存档与已下载的 11 GB 资源；**安装完成后请重新打开 GF服务端并点「启动」**。
- 更新源默认是 GitHub 最新正式 Release 目录，也支持在长按「检查更新」里改源地址与 HTTP 代理（国内直连 GitHub 通常需要代理）。为防误用，本地/内网地址不能作为更新源 —— 配置代理时同样拒绝 `localhost`、`*.local`、`nip.io` 等解析到环回/私有网段的地址，重定向的每一跳也重新校验。

### 发布方式变更

- 从本版起每个版本单独建一个 GitHub Release（本版 tag `v0.2.0`），资产为 `app-debug.apk`、`latest.json`、`SHA256SUMS.txt`；2026-12-19 起每个正式 Release 统一另带客户端 APK `gf_cn_506_local.apk` 与存档导出工具 `GFSaveExport.exe`（见上方 2026-12-19 补记）。
- 旧的 `apk-v1` Release 保留不动，但不再继续替换其中的服务端 APK。
- 老用户当前是 0.1（versionCode 1），没有内置更新，需要手动安装一次 0.2.0；之后即可直接使用内置更新。
- **注意**：内置更新只读 `releases/latest/download/latest.json`。在该 Release 发布并上传上述资产之前，`releases/latest` 仍指向 `apk-v1`，点「检查更新」会得到 HTTP 404；发布后即恢复正常。

---

## 2026-12-17（补丁：全新安装 / 真机无声音）

### 服务端 APK（`app-debug.apk`）

本次重点：修复全新安装或真机客户端「还是没声音」的回归 —— 资源清单丢失了全部 986 条音频下载条目，客户端因此从不下载任何角色语音、音效与活动 BGM。

- 资源清单恢复 986 条音频下载条目（角色语音 / 音效 / 活动 BGM，含 acb 与 usm），全部进入客户端下载队列，并升级清单版本；986 条音频的文件摘要、下载校验值与压缩尺寸严格自洽，客户端校验一次通过、不会反复重下。
- 服务端对缺失或旧配方的音频包按需自动重建：由资源卷中已解压出的原始音频文件，用与构建工具完全相同的确定性配方生成音频包，内容与清单记录逐字节一致；从资源卷直接升级的设备也无需手动清理。
- 旧的音频包（约 866 个）已同步按新配方重建，避免客户端因下载校验值不匹配而卡在下载。
- 服务端 APK 内不含音频资源本身（不随包膨胀，资源卷 `res-v1` 未重打、无需替换分卷）。
- **升级步骤**：下载新的 `app-debug.apk` 覆盖安装 → 打开「GF服务端」点一次「启动」→ 打开游戏，客户端会从本地服务端补下载约 2.2 GB 音频资源，完成后即有声音（存档保留）。
- 音频包并发与去重稳健性补齐：同一条音频包被客户端多连接（热更 20+ 并发）同时请求时，服务端按资源名加锁串行生成、临时文件唯一化，不再出现互相覆盖导致的失败重试；用户在管理台执行「清理重复资源」后，被删除的原名仍可经去重别名找回同内容文件并正常重建音频包，不再永久 404。
- 音频索引缺失（例如热更未生效）时，服务端对音频包请求直接返回未找到，绝不重复下发目录里残留的旧配方包，避免客户端因校验不符反复重下；音频包改为分块流式下发，降低并发大文件时的内存占用。


---

## 2026-12-17

### 服务端 APK（`app-debug.apk`，358.6 MB）

本次重点：修复服务端在管理台拉取/解压 11 GB 资源卷后，客户端卡在最后约 86 MB（或 0.24 MB）反复下载失败、进度条反复横跳、无法进入标题页的问题。

- 服务端每次启动以及管理台资源拉取解压完成后，都会自动校验随 APK 下发的 11 项资源/配置文件；发现不一致或缺失时从 APK 内置代码包自动原子修复，旧资源卷中的同名旧字节不会再残留。
- 自动清理旧资源卷残留的旧名文件（`00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab`），无需手动清目录或重新下载资源。
- 资源卷（`res-v1`，约 11 GB）本次未重打，已下载过的用户无需替换分卷。
- **升级步骤**：下载新的 `app-debug.apk` 覆盖安装 → 打开「GF服务端」点一次「启动」→ 打开游戏，自动从本地服务端补更新约 91.5 MB 即可完成。已卡住或已清空重装的用户同样直接安装新 APK 并点一次「启动」，存档保留。

---

## 2026-12-16

### 服务端 APK（`app-debug.apk`，358.6 MB）

本次重点：修复服务端更新后客户端资源更新卡加载、提示需更新约 90 多 MB、报 501 的问题。

- 修复资源清单的下载地址异常：资源清单下载地址恢复为本地回环并随 APK 更新，客户端资源更新请求全部由本地服务端承接。
- 服务端 APK 内置 5 个最新资源包（按清单精确文件名及客户端实际请求的别名文件随代码包下发），覆盖安装后设备本地服务端即可直接供应这些资源，并同步覆盖旧版残留的同名资源；客户端只需补下剩余约 90 MB 即可完成更新。
- 修复清理重装后资源更新仍卡在 0% 的问题。
- 修复全新安装 / 清空数据重装后，服务端启动时 TLS 证书缺失、初始邮件数据文件缺失导致功能异常的问题（APK 现内置由客户端信任 CA 签发的本地服务器证书，不携带 CA 私钥；初始邮件使用空白模板）。
- 服务端 App 名称统一为「GF服务端」（桌面图标、应用标题与通知栏）；相关说明统一改用「本地移植」表述。
- **升级步骤**：下载新的 `app-debug.apk` 覆盖安装 → 打开「GF服务端」点一次「启动」→ 回到游戏，资源会自动更新完成。已清空重装的用户同样请先安装新 APK，再进入游戏执行更新。
- 资源包（`res-v1`，约 11 GB）本次无变化。

---

## 2026-12-15

### 服务端 APK（`app-debug.apk`，191.8 MB）

本次重点：任务系统修复、战斗与关卡结算修复、工厂制造修复；APK 内现已打包全部最新服务端代码。

#### 任务系统（每日 / 每周任务）

- **任务进度不推进已修复**：宿舍收集爱心、点赞好友宿舍、救援人形、消灭普通单位/首领、通关关卡、以 S 评价战斗、模拟作战/防御演习、装备或妖精的强化与校准、获取机动装甲组件、使用好友支援梯队等操作，现在都会正确累计对应任务进度。
- **点击领取后界面没反应已修复**：领奖响应现在实时返回最新活跃度，点击领取后任务行立即置灰、活跃度当场上涨，无需退出后重进任务面板。
- **每周活跃度不涨已修复**：领取每日任务 +5、每周任务 +40，自动累计到每周活跃度（对应道具 10605），跨周自动清零；首次升级会按本周已领取的任务补算基线。
- 修正「点赞 5 个其他玩家的宿舍」的计数来源（原先错误地记在图鉴人形点赞上）；取消点赞、重复点击不会重复计数。
- 修复旧格式训练记录未结算，导致每次登录都弹「RFB 训练完毕」的问题；到期记录会自动结算并清除。

#### 战斗 / 关卡

- 修复 1-1 / 1-1E 等关卡中敌方不显示、敌方回合无演出、合围判胜、结算面板异常、任务列表残留「作战中」等一整批战斗问题。
- 敌方回合时序对齐：敌方移动到路径点后在**回合结束时**占领该点，到**下回合开始**才判断合围，不再在回合内误结算。
- 回合结束（endTurn）立即结算梯队占领；回合开始只结算合围。
- 战斗经验对齐官方公式：
  - 人形经验：基础 × 队长 1.2 × MVP 1.3 × 等级衰减 × 编制加成 × 誓约 2，40 级以上固定 10；
  - 全局经验按设施比例累计并做上限钳位；指挥官经验采用逐关官方数值（如 1-1 = 50、1-1E = 800）；
  - 每场战斗消耗 1 格弹药、1 格口粮（容量 5 / 10 格），启动时自动归位历史残留，消除弹药耗尽提示。
- 战斗胜利面板补充作战评级（S/A/B 等）图标，不再显示占位符。
- 修复固定回合胜利结算异常导致回合卡死（HTTP 500）的问题。
- 修复演习扫荡、自律作战、BOSS 击杀、S 评级等场景的结算与任务记账口径。

#### 工厂 / 制造

- 人形 / 装备 / 妖精三条制造链按官方概率与星级表重写：
  - 批量制造按推荐配方正确扣资源并出货；未知配方或槽位被占时整单拒绝，不再少扣资源白送装备；
  - 勾选「快速制造」后产物正常入库；
  - 装备/妖精「领取全部」修复缺字段、空槽降级等导致的领取失败或重复；
  - 重型制造 1/2/3 档位与 `build_heavy` 语义修正；
  - 新增人形制造记录接口 `Gun/developCollectList`，人形制造日志页不再报错；
  - 修正枪种归一化、附加人形剔除、6★ 妖精隔离等出池过滤。

#### 其他

- 补齐 169 条缺失接口（任务领奖、活动、宿舍、各类业务页），服务端接口数由 349 条增至 518 条。
- 修复回归活动 PV 图标白块（视频脚本命名空间错位 + PC-only shader）。
- 修复音频采购清单与重型档位。
- **升级说明**：直接覆盖安装新版 `app-debug.apk` 即可，存档保留；本次同时补齐旧版缺少的 `data/daily_enabled.json`，升级后灰域/每日数据功能正常启用。覆盖安装后打开「GF服务端」点一次**启动**（安装不会自动重启服务）。

### 存档导出工具（`GFSaveExport.exe`，9.7 MB）

- 导出模板改为**空态模板**：不再夹带导出者的活动进度、家具摆放、灰域进度、战令进度、凭据等个人数据。
- 导出流程增加清洗与体检：家具实例与宿舍摆放**完整保留**（不再按图鉴重建导致丢失 70%）；内置基线去掉导出者实例 ID。
- 模板补齐 `quest_progress`（任务进度/每周活跃度账本）与 `battle_exp_log`（战斗经验幂等标记）两个键：模板共 34 键，**导出存档与当前本地移植服务端 117 键存档键名完全对齐**。
- 家具 / 前线协议 / 灰域 / 好友等补充接口拉取失败时会明确告警，不再静默跳过。
- 自测扩展至 21 步（含清洗、家具保留、模板中性校验与双向审计）。

### 说明

- 资源包（`res-v1`，约 11 GB）与客户端 APK（`gf_cn_506_local.apk`）本次无变化。
- 服务端 APK 与导出工具的 SHA-256 见 Release 资产中的 `SHA256SUMS.txt`。
