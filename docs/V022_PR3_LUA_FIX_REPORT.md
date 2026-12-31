# V0.2.2 PR #3 客户端 Lua 热修入活跃包与资源版本 190331 报告

- 日期：2026-12-30
- 仓库：`D:/claude/gf/gfserver`；分支 `v0.2.2-merge-peer`；HEAD `ad1262d3188769f815f3c65601ded1a0b88cddd4`
- 最终判定：**finalOk = true**（本轮无阻断；机器门全绿，历史门失败数与基线持平；未发布、未推送、未 commit、未做设备实机验收）
- 口径说明：本报告中的数字来自两类证据——(a) 本报告编写时实际执行的只读读回/哈希/zip 检查（第三节逐条给出命令与输出）；(b) 本轮 workflow 门禁脚本汇总记录（`py_compile`、`bundle_check`、`lua_compat`、`review_contract`、`iso`、`regression`、`historical`、`build_apk`、`self_update`、`changed_files_ok`、`local_ui_unchanged`、`branch_ok`），这类检查本报告编写任务没有重新跑完整套件，均在文中标注来源，不冒充实跑。

## 一、问题根因与结论摘要

### 1.1 问题根因

1. **PR #3 的 Lua 热修源文件已合并进仓库，但没有写进活跃 `asset_textlpatch.ab`。**
   - 仓库已有 PR #3 源文件：`docs/patches/connection_3060.lua`（24,171 字节）与 `docs/patches/damage24_wip.lua`（5,259 字节，其中 `__AVAILABLE__` 是待替换占位符）。
   - 190330 活跃包 `server/data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab`（1,294,708 字节，SHA-256 `10f3fb10623d92945fb166fe09ea9b5cf7920a1c4b2d0ea46891691ee2a347aa`）中：
     - `3060/connectioncontroller.lua.txt` 槽只有 **733 字节**（SHA-256 `247ff14c7392d3b3d627d6f7c3a12bb77a807739bc04b1f8bc2be42095cfd998`），明文只含 `local util = require 'xlua.util'`、`EnqueueAndRequest`、`ReLogin` 等旧骨架；
     - `3010/gundata.lua.txt` 槽为旧 18,426 字节版本（SHA-256 `295d49aab71475845f6fecf47f680690fffd507c2c338e497765861a41ba3c83`），没有 PR #3 的仓库大破立绘预览 hooks。
   - 根源在于 `tools/patch_active_lua.py` 的 `TARGETS` 原先只有 3 个既有目标（3010 PassBuyPassBoxController、3020 CommonCombatSettlementController、3060 CommonAudioController）+ 自动生成的 PatchList，没有加载 PR #3 两个目标；PR #3 热修只留在原始 190318 增量包 `.tmp/pr3-190318-verified-01/delta/GF-190318-incremental-resources.zip`（含 190318 的 `ResConfigLocal`、1,263,412 字节旧 `asset_textlpatch.ab`、两份 904,690 字节的 `resource_avglanguage.ab` 与 `manifest-190318.json`），合并时没有进入 190330 活跃基线。
2. **服务端已经在发字段，客户端旧槽无消费端，导致截图现象。**
   - `server/handlers_impl/battle_settle.py:6586` 在 `Mission/startTurn` 白天分支（`special_type == 0 and _enemy_hit`）下发 `resp["gf_enemy_surround"] = _enemy_hit`；同处注释（`battle_settle.py:6583-6585`）说明 3.0600_506 白天 `AnalysisDaySpot(..., 1, true)` 会写入敌方归属但演出分支只给我方入队，3060 回调仅重绘本次敌方合围点。
   - 旧活跃 `3060/connectioncontroller.lua.txt`（733 B）没有 `gf_enemy_surround` 消费代码（PR #3 在 `docs/patches/connection_3060.lua:271-296` 把 `DeploymentController.RequestStartTurnHandle` 包起来，按 `gf_enemy_surround` 列表调用 `spot:UpdateColor(spot.spotAction.belong, false)` 重绘合围点）。
   - 因此现象链路为：敌方回合合围占领 → 服务端 `Mission/startTurn` 正常下发 `gf_enemy_surround` → 客户端旧 `ConnectionController` 不消费该字段、回合开始不重绘已归敌的合围点 → 玩家看到敌方包围占领点没有变化，直到我方回合移动触发其它原生刷新路径才更新。这与原始用户截图反馈“敌方回合包围占领点要等我方回合移动才刷新”一致。
3. **同一原因导致其他 PR #3 Lua 修复全部失效**：
   - `ConnectionController` 槽缺失的修复：白天敌方合围补色、送礼后属性/界面刷新、人形同步（商城购买新增人形、邮件领奖人形、首页新人引导人形名单）、教学同步与快捷跳过/教学画布收尾、普通自律计时任务载入、主线任务进度（`gf_story_rows`）同步、各池共用道具 42 兑换币镜像、回归 PV 兜底与 BGM 恢复、登录非 Live2D 副官问候补全、战斗返回教学保持 BGM、登录重连与请求队列修复等；
   - `GunData` 槽缺失的修复：仓库大破立绘预览入口（`SwichPic` / `SwichPicLive2D` / `OnClickPic` / `OnClickReturn` / `LoadPic`）、`CheckHexieOpen` / `CheckSkinIdCanShowDamage` / `InitUIElements` 的伤害显示与预览开关等。

### 1.2 结论摘要

- 已将 PR #3 两个 Lua 槽真正打入活跃 `asset_textlpatch.ab`，并将 `ResConfigLocal` 从 `resVison=190330` 升到 `190331`（只修改 `asset_textlpatch` 条目与 `resVison`，其余 618 个 TextAsset、容器映射、986 条音频清单、挂载与 17,624 字节尾部不变）。
- 新活跃包 1,317,611 字节，SHA-256 `6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2`；新清单 3,712,056 字节，SHA-256 `58cfb4f857abd79555312008d4e58d4504f59e1743f131aee2a220520f91d451`。
- 候选 APK 已重建并通过本次门禁：`.tmp/v022-candidate/app-debug.apk`，374,688,008 字节，SHA-256 `1e8f66bc16381aca557884a91fdbc45a2a5aa95721e8ed9f20dc9c65e39fcb91`（与 `android-server/app/build/outputs/apk/debug/app-debug.apk` 一致）。
- 本轮 workflow 门禁汇总：`py_compile=0`、`bundle_check=0`、`lua_compat=0`、`review_contract=0`、`iso=0`、`regression=0`（311 通过 / 0 失败 / 共 311，基线 310）、`historical` exit=1 / Historical failures=6（基线 6，无新增失败）、`build_apk=0`、`self_update=0`、`changed_files_ok=true`、`local_ui_unchanged=true`、`branch_ok=true`。
- 独立复核与收口终验均为 `approved=true`、`blockingProblems=[]`；仅有非阻断建议（文档 APK 摘要为 22:00 快照、宿主 `.tmp` 保护范围收敛到验证依赖项、`substitute_available` 重复读取活跃包、部分文档保留内部流程叙述），不构成阻断。
- 未覆盖项：未发布公共 Release、未推送、未 commit、未切分支；未在 MuMu/真机实机验证；PR #4 未触碰。

## 二、本次改动

### 2.1 `tools/patch_active_lua.py`：新增 PR #3 目标与占位符替换

- `tools/patch_active_lua.py:435-470` 新增 `pr3_lua_targets()`，返回两个显式目标：
  - `3060/ConnectionController`：容器 `assets/resources/dabao/luapatch/3060/connectioncontroller.lua.txt`，显示名 `ConnectionController.lua`，来源 `docs/patches/connection_3060.lua`，整文件替换；markers 15 个：`gf_enemy_surround`、`[gf-surround]`、`RequestStartTurnHandle`、`InitAdjutant`、`StartPlayPV`、`RequestStartAutoMission`、`gf_gift_after`、`gf_gun_add_list`、`gf_guide_roster`、`[BUG-14]`、`[returnback]`、`InvokeShowSkipLeft`、`ChangeGuideStatus`、`SetGuideFinish`、`UpdateCurrentGashaPoolExchangCoin`；`forbidden=()`。
  - `3010/GunData`：容器 `assets/resources/dabao/luapatch/3010/gundata.lua.txt`，显示名 `GunData.lua`，来源 `docs/patches/damage24_wip.lua`，`placeholder="__AVAILABLE__"`；markers 7 个：`SwichPicLive2D`、`OnClickPic`、`LoadPic`、`OnClickReturn`、`CheckSkinIdCanShowDamage`、`CheckHexieOpen`、`InitUIElements`；`forbidden=()`。
- `tools/patch_active_lua.py:473-503` 新增 `substitute_available(data, placeholder)`：用 UnityPy 读取活跃 `asset_textlpatch.ab`，定位 `assets/resources/dabao/luapatch/3010/gundata.lua.txt` 的 TextAsset 明文，取第二行 `local available=` 的右侧表达式；要求源文件占位符恰好出现 1 次（否则抛出 `SystemExit`），替换后不得残留 `__AVAILABLE__`（否则抛出 `SystemExit`）。
- `tools/patch_active_lua.py:506-533` 新增 `install_pr3_lua_targets()`：向 `TARGETS` 幂等注入两个 PR #3 目标，并包装 `load_source`，只在读取 `docs/patches/damage24_wip.lua` 时执行占位符替换；`main()`（`tools/patch_active_lua.py:536-560`）在未传 `--target` 时调用它，`--dry` 预览与正式写回走同一目标集合。既有三个目标、`pair_writer` 事务与滚动备份逻辑未放宽。
- `git diff --stat` 显示该文件累计 +128 行级别改动（全部 7 个已跟踪文件合计 460 insertions, 48 deletions）。

**实际打包输出（`--dry` 与正式运行）**：

- 预览命令：`python -X utf8 -B tools/patch_active_lua.py --dry`，输出既有目标均为“相同，跳过替换”：
  - `PassBuyPassBoxController.lua` 37,518 B（sha256 `3b9298bb…`）
  - `CommonCombatSettlementController.lua` 10,508 B（sha256 `a4f1ab77…`）
  - `CommonAudioController.lua` 41,026 B（sha256 `ed150cc6…`）
  - `PatchList.lua` 16,725 B（sha256 `86e5cddd…`）
  - `ConnectionController.lua` 733 B → 24,171 B
  - `GunData.lua` 18,426 B → 21,582 B
- 正式运行命令（仅一次）：`python -X utf8 -B tools/patch_active_lua.py > .tmp/pr3lua_patch_190331.json 2> .tmp/pr3lua_patch_190331.log`，退出码 0；日志记录：
  - 旧 bundle 1,294,708 B / `10f3fb10…` → 新 bundle 1,317,611 B；
  - `ConnectionController` 自检 OK：24,171 B，SHA-256 `69e20525a807f28fe95e910c0dbfa4ab95573dc0d9e4db62606a9db40f55bece`；
  - `GunData` 自检 OK：21,582 B，SHA-256 `6da562d51ea54b8576199dbbd289f77082b533f4a6b92cbc039e7bc621f51908`；
  - PatchList 自检含 3010/PassBuyPassBoxController 与 3020/CommonCombatSettlementController，且 `patch3060` 挂载保持；
  - 成对提交自检 OK：`fileHash=CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3 size=1317611 resVison=190331`；
  - 末尾提示客户端需重启重下该包。

**活跃包两个槽替换前后**：

| 槽 | 旧大小 / SHA-256 | 新大小 / SHA-256 | 校验 |
| --- | --- | --- | --- |
| 3060/ConnectionController.lua | 733 B / `247ff14c7392d3b3d627d6f7c3a12bb77a807739bc04b1f8bc2be42095cfd998` | 24,171 B / `69e20525a807f28fe95e910c0dbfa4ab95573dc0d9e4db62606a9db40f55bece` | 换行归一后与 `docs/patches/connection_3060.lua` 逐字节一致（24,171 B）；15 个 markers 全部存在 |
| 3010/GunData.lua | 18,426 B / `295d49aab71475845f6fecf47f680690fffd507c2c338e497765861a41ba3c83` | 21,582 B / `6da562d51ea54b8576199dbbd289f77082b533f4a6b92cbc039e7bc621f51908` | 与 `damage24_wip.lua` 唯一 `__AVAILABLE__` 替换为活跃包第二行 `local available=` 右侧表达式后逐字节一致；155 行；无 `__AVAILABLE__`；第二行仅一个 `local available={…`；7 个 markers 存在 |
| 其余 618 个 TextAsset | — | 不变 | 与 `.tmp/pr3lua_before_state.json` 的 620 项明文 SHA-256 逐项比对，仅上述两个槽不同 |

**活跃 bundle 整体**：620 容器 / 620 TextAsset + 1 AssetBundle（对象总数 621）；1,294,708 B → 1,317,611 B；SHA-256 `6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2`；`fileHash=CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3`；`zlib.crc32=281D8F81`。

### 2.2 清单 `ResConfigLocal`：`resVison` 190330 → 190331

- `resVison`：`190330` → `190331`。
- 唯一条目 `asset_textlpatch`（位于 `Base`，`hashString` / `resname` 未变）的字段变化：

| 字段 | 190330（旧） | 190331（新） |
| --- | --- | --- |
| `resVison` | 190330 | **190331** |
| `fileHash` | `0E-E3-8F-51-38-41-EC-1B-9A-4D-24-08-AE-C4-5D-66-2F-8C-3C-F3` | `CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3`（=包体 SHA-1 dashed） |
| `fileHashs` | `[0E-E3-8F-51-38-41-EC-1B-9A-4D-24-08-AE-C4-5D-66-2F-8C-3C-F3]` | `[CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3]` |
| `sizeOriginal` | 1,294,708 | **1,317,611** |
| `sizeCompress` | 1,294,708 | **1,317,611** |
| `crc` | 0 | 0（协议字段，未变；包体实际 CRC32 为 `281D8F81`） |

- `hashString` = `b8cda06cd1530368cc826d447442e1f7cd67f4f6`，`resname` = `b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch`，均未变。
- 清单元数据：`ResConfigLocal` 3,712,056 字节，SHA-256 `58cfb4f857abd79555312008d4e58d4504f59e1743f131aee2a220520f91d451`；`Base=3175`、`Add=3146`、`bytes=986`；尾部 17,624 字节，`tail_sha256=9cec71c0d36fc04eb9306e76acfb9d907a6901f1ce60a11bacd5b2e5c98aa38e`，与 190330 基线尾部逐字节相同；`serialize` 长度 16,303,996 == `tail_off`。
- 与 190330 基线逐条 diff：`Base` 仅索引 2917 处 1 条变化的字段为 `fileHash/fileHashs/sizeOriginal/sizeCompress`；`Add`、`bytes` 0 差异；标量区仅 `resVison` 变化。
- 备份：`server/data/cdn/_bak_android/pair-old.ab`（1,294,708 B / `10f3fb10…`）与 `pair-old.manifest`（3,712,060 B / `8bec5481e9792406e0ac4957020ffa6e1dab34d053a46964ec6bca41dc7806cb`）为 190330 基线滚动备份；`server/data/cdn/_bak_android/active-lua-pair.pending` 不存在。

### 2.3 候选 APK

- 最终门禁重建产物：`.tmp/v022-candidate/app-debug.apk`，374,688,008 字节，SHA-256 `1e8f66bc16381aca557884a91fdbc45a2a5aa95721e8ed9f20dc9c65e39fcb91`；与 `android-server/app/build/outputs/apk/debug/app-debug.apk` 同为 374,688,008 B / `1e8f66bc…`。
- 内嵌资源校验（本报告编写时只读 zip 检查）：`assets/server-code.zip`（55 成员）中 `data/cdn/ResConfigLocal` = 3,712,056 B / `58cfb4f8…`、`data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab` = 1,317,611 B / `6e2f0cd2…`；`assets/server.zip`（732 成员）中 `data/cdn/ResConfigLocal` = 3,712,056 B / `58cfb4f8…`，均与磁盘活跃文件逐字节同哈希。
- 上一轮候选已备份为 `.tmp/v022-candidate/app-debug.prev.apk`（374,688,008 B，SHA-256 `526e56899a31e9f2007f522bdf915dd675ea4ef03c9cadf3433d2ad31e22dc14`，22:00 轮构建）。`tools/build_clean_apk.py` 每轮 clean 重建会重签并改变 APK SHA-256 与 prev 轮转，`docs/RELEASE-NOTES-v0.2.2.md:92`、`CHANGELOG.md:100` 已写明该摘要为“截至 22:00 门禁重建快照”；本报告同时记录最终门禁本轮实际产物 `1e8f66bc…`，交付核对时以磁盘/构建输出为准。

### 2.4 校验常量、测试与文档更新

| 文件 | 实际改动 |
| --- | --- |
| `tools/verify_resource_manifest.py` | 文档串 190330→190331；`EXPECTED_VISON = "190331"`（:92）；`EXPECTED_ENTRIES` 中 `asset_textlpatch.fileHash` 改为 `CD-CD-2E-…`、`sizeCompress` 改为 1317611（:124-129），其余 7 个资源包期望未动；`check_active_lua_pair_publication` 新增 PR #3 两目标/5 显式 TARGETS 校验、GunData 占位符替换校验与 6 目标（含 PatchList）发布读回断言（约 :358-517）；`_scratch_inventory` 新增 `SCRATCH_GUARDED`（:3244-3260），只对 `.tmp/relfix`、`.tmp/v022-candidate`、`.tmp/isolated`、`.tmp/signing_kit`、`.tmp/pr3lua_base` 做 lstat 快照，避免外部并发写 `.tmp/client_patch` 等造成宿主门误报；生产数据 `snapshot` 与 `android3060` CDN 保护不变，`_run_host_checks`/`main` 未改 |
| `tools/regression_check.py` | 既有断言仅更新 3 处字面量：`:13714` 文档串 `resVison=190331`、`:14022` `resVison` 期望 `190331`、`:14041` 活跃 bundle SHA-256 期望 `6e2f0cd2…`；新增 `t_pr3_lua_hotfix_active_bundle`（`:23872-24008`）并在 `:24010-24012` 以标签 `pr3-lua-hotfix-active-bundle` 注册：只读 UnityPy 校验 1 个 AssetBundle / 620 TextAsset / 620 容器、ConnectionController 与源文件一致及 18 个标记、GunData 无占位符且第二行 `local available={` 唯一及 8 个标记、PatchList 四条挂载、清单 `resVison=190331`/尾部 17624/条目字段与包体一致；无删除、弱化或跳过既有断言 |
| `tools/verify_test_isolation.py` | `SCAN_ALLOW` 中 `server/gfserver.py` 两行行号由 4195/4196 同步为当前实际行号 4310/4311（行文本匹配不变）；`HOST_REVIEW['check_active_lua_pair_publication']` 更新为 `edde1b5881e096b590aed1df4b002790154a06aec4366a495b82ed4a642d75ff`；`PUBLICATION_REVIEW[PATCH_ACTIVE_LUA_SOURCE]` 新增 `pr3_lua_targets substitute_available install_pr3_lua_targets`（`5a04abc9…`）与 `main`（`02ac4c8b…`）固定 AST 摘要；`resource_registry_controls` 新增针对 `pr3_lua_targets` 与 `main` 篡改的负控（`5 rejected`） |
| `tools/verify_self_update.py` | 按 `5f62602` MD3 UI 重构同步静态契约并保留/加强断言：`AdminActivity` 顶栏「软件更新」入口绑定 `selectModule(5)`、5 个底部页签（商城/资源/存档/日志/玩家）、`buildUpdatePage()`、`pages.addView(updatePage...)`、`updatePage.setVisibility(index == 5 ...)` 与初始 `View.GONE`、软件更新页隐藏底部导航、标题切换「软件更新」、`updateTabs();`、按钮文案/Python 调用/1s 轮询/长按/onDestroy/older 禁下载全部保留；`MainActivity`「项目主页」按钮改为 `Ui.button(this, "项目主页", Ui.BTN_TEXT, R.drawable.ic_open_in_new_filled, v -> openProjectHome())`、`appBar.addView(projectBtn...)`、`root.addView(appBar...)`，并同步扩展 Java 运行期探针桩（`Ui`/`R`/`LayoutParams`/`NavItem` 等） |
| `docs/RELEASE-NOTES-v0.2.2.md` | `:101` 资源基线区分“清单 resVison 190331 仅用于 PR #3 Lua 热修 / 外置新增资源版本 190331 未分配”；`:111` 新增「清单 190331（当前资源基线：PR #3 客户端 Lua 热修）」条目，记 190330→190331 两槽替换、数值、SHA-256、CRC32、fileHash、清单 SHA-256；`:136` 未验项同步说明；`:92` 候选 APK 摘要标为 22:00 门禁快照并说明每轮重建会漂移 |
| `CHANGELOG.md` | `:11-12` 与 `:100` 同类 APK 快照说明；`:108`、`:117`、`:121` 与 RELEASE-NOTES 同步新增 190331 Lua 热修条目与未验项说明 |
| `docs/V022_PR3_LUA_FIX_REPORT.md` | 本报告（新建，未跟踪） |

**未改动范围（已核对）**：`server/handlers_impl/**`、`server/local_ui.py`、`android-server/**` 源码、`.gitignore`、`.zcode/**`、其它既有 docs 均未改；未 commit、未 push、未切分支、未出网；临时产物/隔离副本/日志均在 `.tmp` 内。`git status --short` 已跟踪修改为上述 7 个文件（`CHANGELOG.md`、`docs/RELEASE-NOTES-v0.2.2.md`、`tools/patch_active_lua.py`、`tools/regression_check.py`、`tools/verify_resource_manifest.py`、`tools/verify_self_update.py`、`tools/verify_test_isolation.py`），另有未跟踪的新报告及仓库既有未跟踪项（`.zcode/workflows/`、`docs/index_resp_*.txt`、`docs/placeholders/*.json`、`tools/TrustProbe.java`、`tools/r2_drag_raw.sh`、`tools/sign_apk.py`、`tools/swipe_raw.sh`、`tools/tap_raw.sh`、`tools/tap_raw2.sh`），未触碰这些既有项。

## 三、逐项验证记录

### 3.1 本报告编写时实跑的只读校验（命令与输出）

1. **关键文件大小与 SHA-256**（命令：`python -X utf8 -I -B -c "..."` 逐文件 `hashlib.sha256`）：
   - 活跃 bundle：1,317,611 B / `6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2`；
   - `ResConfigLocal`：3,712,056 B / `58cfb4f857abd79555312008d4e58d4504f59e1743f131aee2a220520f91d451`；
   - `.tmp/v022-candidate/app-debug.apk`：374,688,008 B / `1e8f66bc16381aca557884a91fdbc45a2a5aa95721e8ed9f20dc9c65e39fcb91`；
   - `.tmp/v022-candidate/app-debug.prev.apk`：374,688,008 B / `526e56899a31e9f2007f522bdf915dd675ea4ef03c9cadf3433d2ad31e22dc14`；
   - `server/data/cdn/_bak_android/pair-old.ab`：1,294,708 B / `10f3fb10…`，`pair-old.manifest`：3,712,060 B / `8bec5481…`（与 `.tmp/pr3lua_base/` 基线副本一致）。
2. **活跃 bundle 读回与 620 槽比对**（命令：`python -X utf8 -I -B -`，UnityPy 读取 `AssetBundle.m_Container`，32 字节 XOR 解密后与 `.tmp/pr3lua_before_state.json` 比对）：
   - 输出 `active_objects 621 textassets 620 containers 620 ab 1`；
   - 输出 `changed_count 2 ['assets/resources/dabao/luapatch/3010/gundata.lua.txt', 'assets/resources/dabao/luapatch/3060/connectioncontroller.lua.txt']`；
   - `3060/ConnectionController` 24,171 B / `69e20525…`，`cc_norm_equal_src True`，`cc_missing_markers []`；`3010/GunData` 21,582 B / `6da562d5…`，`gd_equal_expected True`，`has_placeholder False`，`line2_prefix 'local available={[1]={[0]=true,['`，`gd_lines 155`，`gd_markers_missing []`；PatchList 四条挂载均 `True`；
   - 其余 618 槽与 before_state 明文哈希全部相等（无其它槽位漂移）。
3. **清单读回与 190330 基线 diff**（同一 Python 内存脚本，UnityPy 取 `ResConfigLocal` 的 `ResData` MonoBehaviour 原始字节后用 `trim_manifest.parse` 解析）：
   - 输出 `resVison 190331 base 190330`；`manifest_sha 58cfb4f8… size 3712056`；`tail_len 17624 tail_sha 9cec71c0… tail_equal_base True serialize_eq_tail_off True tail_off 16303996`；
   - 输出 `filehash_dash CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3`；`bundle_sha 6e2f0cd2… bundle_size 1317611 crc32 281D8F81`；
   - 条目：`Base` 中唯一 `asset_textlpatch`：`fileHash=CD-CD-2E-…`、`fileHashs=['CD-CD-2E-…']`、`sizeOriginal=1317611`、`sizeCompress=1317611`、`crc=0`，`hashString=b8cda06cd1530368cc826d447442e1f7cd67f4f6`、`resname=b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch`；
   - 列表计数 `{'Base': 3175, 'Add': 3146, 'bytes': 986}`（与基线一致）；diff 输出 `diff Base … diffcount 1 [(2917, ['fileHashs', 'sizeOriginal', 'sizeCompress', 'fileHash'])]`，`diff Add … diffcount 0`，`diff bytes … diffcount 0`，`resVison diff only? {'resVison'}`。
4. **候选 APK 内嵌资源读回**（命令：`python -X utf8 -I -B -`，`zipfile` 读取 `assets/server-code.zip` / `assets/server.zip` 内条目）：
   - `server-code.zip` 55 成员：`data/cdn/ResConfigLocal` 3,712,056 B / `58cfb4f8…`；`data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab` 1,317,611 B / `6e2f0cd2…`；
   - `server.zip` 中 `data/cdn/ResConfigLocal` 3,712,056 B / `58cfb4f8…`；
   - 磁盘活跃文件同哈希，APK 与源码/资源同源。
5. **grep/行号核对**：`grep -n "gf_enemy_surround" server/handlers_impl/battle_settle.py` 输出 `6586: resp["gf_enemy_surround"] = _enemy_hit`；`grep` 确认 `tools/verify_resource_manifest.py:92` 为 `EXPECTED_VISON = "190331"`、`:124-129` 为 `asset_textlpatch` 新期望；`tools/regression_check.py:13714/14022/14041/23872/24011` 与 `tools/patch_active_lua.py:435/473/506/536/552` 均与上表一致。
6. **`.git/` 状态**：`git status --short`、`git diff --stat`（7 tracked files changed, 460 insertions(+), 48 deletions(-)）、`git rev-parse --abbrev-ref HEAD`（`v0.2.2-merge-peer`）、`git rev-parse HEAD`（`ad1262d3188769f815f3c65601ded1a0b88cddd4`）均如上。

### 3.2 本轮门禁汇总（由 workflow 门禁脚本执行；本报告编写任务未重跑完整套件）

| 检查 | 结果（门禁记录） | 说明 |
| --- | --- | --- |
| `py_compile` | exit 0 | 工具与测试 Python 编译通过 |
| `bundle_check` | exit 0 | `BUNDLE_CHECK_OK resVison=190331 bundleSize=1317611 bundleSha256=6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2 fileHash=CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3 changed=2` |
| Lua 兼容测试 | exit 0（`lua_compat=0`） | PR #3 Lua 兼容/静态专项通过 |
| `review_contract` | exit 0 | 发布审查契约通过 |
| 隔离门 `iso` | exit 0 | `tools/verify_test_isolation.py` / 隔离相关门禁通过 |
| 隔离回归 `regression` | exit 0：**311 通过 / 0 失败 / 共 311**（基线 310） | 含新增 `pr3-lua-hotfix-active-bundle` 1 条；旧断言仅更新版本/哈希字面量 |
| 历史门 `historical` | exit 1：**Historical failures=6**（基线 6） | 与基线持平，无新增失败；不称历史门通过 |
| 候选 APK 构建 `build_apk` | exit 0：`.tmp/v022-candidate/app-debug.apk` 374,688,008 B / `1e8f66bc16381aca557884a91fdbc45a2a5aa95721e8ed9f20dc9c65e39fcb91` | `tools/build_clean_apk.py:90-93` 在 `--candidate-v022` 下以 `check=True` 运行 `verify_resource_manifest.py --candidate-v022`，故 `build_apk=0` 蕴含该资源/候选 APK 全量校验通过（此前独立轮次实跑为 75 PASS / 0 FAIL）；前一轮 74 PASS / 1 FAIL 的唯一 FAIL 是本次修改 `verify_resource_manifest.py` 后旧 APK 新鲜度不足，本轮重建已消除 |
| 内置更新门 `self_update` | exit 0（`self_update=0`） | `tools/verify_self_update.py` 此前独立实跑输出 **25 PASS / 0 FAIL（exit 0）**；本轮门禁汇总 exit 0 |
| 改动范围门 | `changed_files_ok=true`、`local_ui_unchanged=true`、`branch_ok=true` | 分支 `v0.2.2-merge-peer`；`server/local_ui.py` 未改；改动文件均在允许集合 |
| `verify_test_isolation.py --selftest`（隔离副本 `.tmp/isolated/r3fix`） | 此前轮次实跑 exit 0，全部 PASS | 输出含 `PASS b scan: 91 Python files; 5 allowlisted; 0 unexpected`、`PASS d host resources: tools/verify_resource_manifest.py:3287: 75 artifact checks / 3 copy-only; reviewed temp writers and loader paths`、`PASS d registry controls: 5 rejected`、`ISOLATION_OK copy guard scan child`（日志 `.tmp/pr3lua_r3fix_selftest.log`）；本轮未重跑 |
| 新增测试直接调用（此前轮次） | `python -X utf8 -I -B -c "import runpy; ns=runpy.run_path('tools/regression_check.py'); ns['t_pr3_lua_hotfix_active_bundle'](); print('T_PR3_LUA_HOTFIX_ACTIVE_BUNDLE_OK')"` → `T_PR3_LUA_HOTFIX_ACTIVE_BUNDLE_OK` | 本轮未重跑；回归门已包含该测试 |

**本报告编写任务未重跑的检查**：完整 `tools/regression_check.py`、`tools/verify_resource_manifest.py --candidate-v022`、`tools/verify_self_update.py`、`tools/build_clean_apk.py`、`tools/verify_test_isolation.py --selftest`、设备/xLua 运行验证；上述结果均为本轮 workflow 门禁脚本汇总或前序轮次记录，本任务只做了 3.1 的只读读回/哈希/zip 核对与清理。

## 四、PR #3 Lua hook 生效清单与对应修复

两个目标槽换行归一后已分别与 `docs/patches/connection_3060.lua` 全文、以及占位符替换后的 `docs/patches/damage24_wip.lua` 全文逐字节一致，因此源文件中所有 hook 均已进入活跃包，不存在遗漏。按源码实际 `hotfix_ex` / `hook` / `install` 安装点逐项核对为 **27 个方法级入口（ConnectionController 19 + GunData 8）**；发布说明沿用的“29 个 hook”为 PR 汇总口径（若将 GunData 的 4 个伤害显示配置开关 `showHurt`/`showHurtNORMAL`/`showSkinHurt`/`showSkinHurtNORMAL` 等辅助点拆分计入可达 29）；无论按 27 还是 29 计，两个源文件已整文件/等价整文件合入。

### 4.1 `3060/ConnectionController.lua`（19 个 hook 入口）

| # | Hook（`docs/patches/connection_3060.lua` 行号） | 对应修复 |
| --- | --- | --- |
| 1 | `CS.ConnectionController.ReLogin`（:15-20） | 登录/重连前清理 `needResetBuildScene`，保留原生重登流程 |
| 2 | `CS.MallGood.RequestBuyGoodHandle`（:65-67） | 商城购买成功后按 `gf_gun_add_list` 仅补建缺失人形并 `UpdateTeamList`，不覆盖已编队人形 |
| 3 | `CS.RequestHomeData.SuccessJsonHandleData`（:112-129） | 首页数据按 `gf_guide_roster` 同步缺失人形；处理 `main_quest-10000001` 邮件与首页任务引导（`openHomeQuest`） |
| 4 | `CS.RequestStartAutoMission.SuccessJsonHandleData`（:131-167） | 普通（非快速）自律开始时按登录数据结构 `auto_mission_act_info` 将计时任务写入 `listAutoMissionAction`，避免把出击响应当结算 |
| 5 | `CS.ConnectionController.EnqueueAndRequest`（:4-13, :97-101, :170） | 保持原生请求队列行为；包装单封邮件领奖回调，按 `gun_with_user_add_list` 同步人形 |
| 6 | `CS.RequestGiveGiftToGun.SuccessJsonHandleData`（:172-200） | 消费 `gf_gift_after` 同步人形 `experience/level/favor/life`，并刷新所有 `GunStateController.RefreshUIAfterGift()`（送礼刷新） |
| 7 | `CS.GameData.AnalysisMissionResult`（:202-268） | 只在原生接受胜利后消费 `gf_story_rows`，按 `mission_id/is_open/is_close/win_counter/counter` 补任务行、更新胜场且不倒退旧进度 |
| 8 | `CS.DeploymentController.RequestStartTurnHandle`（:271-297） | **白天敌方合围补色**：消费 `gf_enemy_surround`，对已归敌（`belong==enemy`）的合围点执行 `UpdateColor(belong,false)`；夜战/`night_spots` 不重复处理 |
| 9 | `CS.GuideManagerController.Skip`（:320-364） | 教学跳过（BUG-18）：用空缓冲代理同步 `Skip()`，将本组教学位记入增量后统一 `RequestSetGuideInfo()`，失败回滚 |
| 10 | `CS.CommonGuideController.RequestSetGuideInfo`（:365-371） | 跳过期间拦截/记录请求，避免重复发送 |
| 11 | `CS.CommonGuideController.ChangeGuideStatus`（:372-415） | 按 URL 路由（`Gun/developGun`、`Gun/teamGun`、`Operation/startOperation` 等）在原生状态真正跃迁后同步教学进度 |
| 12 | `CS.CommonGuideController.SetGuideFinish`（:416-419） | 第二梯队教学位完成（8/9）时同步教学状态 |
| 13 | `CS.CommonGuideController.InstantiateGuideCanvas`（:427-524） | 第二梯队引导已完成时提前收尾并销毁占位画布，避免重复引导 |
| 14 | `CS.GuideManagerController.InvokeShowSkipRight`（:498-525） | 右侧跳过按钮层级/显示顺序修正 |
| 15 | `CS.GuideManagerController.InvokeShowSkipLeft`（:498-526） | 左侧跳过按钮层级/显示顺序修正 |
| 16 | `CS.GashaponController.UpdateCurrentGashaPoolExchangCoin`（:529-556） | 各池共用道具 42 的兑换币数量镜像到全池 `userInfo`，切池缓存一致 |
| 17 | `CS.PlayerReturnPVCtrl.StartPlayPV`（:559-617） | 回归 PV（BUG-25）：保留场景/Director/字幕/退出按钮；视频缺失或播放失败时降级为无视频并恢复 BGM，加载失败回 Home（`[returnback]`） |
| 18 | `CS.HomeAdjutantController.InitAdjutant`（:620-651） | 非 Live2D 登录副官问候补全（REG-08）：仅补显示台词，不重播语音 |
| 19 | `CS.CommonController.PlayAudio`（:654-671） | 战斗返回教学（`button=="Tutorial"` 且来源 `Battle`）时保持现有 BGM（`[BUG-14]`） |

### 4.2 `3010/GunData.lua`（8 个 hook 入口）

| # | Hook（`docs/patches/damage24_wip.lua` 行号） | 对应修复 |
| --- | --- | --- |
| 1 | `CS.ConfigData.CheckHexieOpen`（:33-39） | 开启 `showHurt/showHurtNORMAL/showSkinHurt/showSkinHurtNORMAL`，让仓库默认显示大破立绘 |
| 2 | `CS.GunInfo.CheckSkinIdCanShowDamage`（:40-51） | 对活跃 `available` 表中的 `id/skin` 组合放行伤害皮肤显示（表来自活跃 190330 `gundata.lua.txt` 第二行） |
| 3 | `CS.GunStateController.InitUIElements`（:53-59） | 仓库界面初始化时再次启用伤害显示配置 |
| 4 | `CS.GunStateController.SwichPic`（:130-153） | 仓库大破预览切换（非 Live2D）并隐藏/刷新立绘按钮 |
| 5 | `CS.GunStateController.SwichPicLive2D`（:130-153） | 仓库 Live2D 大破预览切换，改用 `SwitchDamaged` 不走 `GunRecover` |
| 6 | `CS.GunStateController.OnClickPic`（:130-153） | 点击立绘刷新预览状态与阴影 |
| 7 | `CS.GunStateController.OnClickReturn`（:130-153） | 返回仓库初始状态并刷新预览 |
| 8 | `CS.GunStateController.LoadPic`（:130-153） | 加载图片后按健康状态/伤害态同步阴影与预览按钮 |

### 4.3 按用户可见修复归类

- **敌方合围补色**：hook #8（`gf_enemy_surround` / `RequestStartTurnHandle` / `[gf-surround]`），服务端 `battle_settle.py:6586` 已发字段，旧 733 B 槽无消费，现修复。
- **送礼刷新**：hook #6（`gf_gift_after` + `RefreshUIAfterGift`）。
- **人形同步**：hook #2/#3/#5（`gf_gun_add_list`、`gf_guide_roster`、`gun_with_user_add_list` 与 `UpdateTeamList`）。
- **教学同步/跳过**：hook #9-#15（`Skip`、`RequestSetGuideInfo`、`ChangeGuideStatus`、`SetGuideFinish`、`InstantiateGuideCanvas`、`InvokeShowSkipRight/Left`）。
- **回归 PV**：hook #17（`StartPlayPV` / `[returnback]` 无视频降级、BGM 恢复、失败回 Home）。
- **仓库大破立绘预览**：GunData hooks #1-#8（`SwichPicLive2D` / `SwichPic` / `OnClickPic` / `OnClickReturn` / `LoadPic` / `InitUIElements` / `CheckSkinIdCanShowDamage` / `CheckHexieOpen`）。
- **副官问候**：hook #18（`InitAdjutant` / `[REG-08]`）。
- **战斗返回教学 BGM**：hook #19（`PlayAudio` / `[BUG-14]`）。
- **其它**：自律计时（#4）、主线任务进度（#7）、各池兑换币镜像（#16）、重连清理（#1）。

### 4.4 仍由旧 190318 非 Lua 资源未整体替换的部分

- PR #3 原始增量包 `GF-190318-incremental-resources.zip` 还包含 `android3060/c0040daac9716d977ae787990ca5eec7resource_avglanguage.ab` 与 `android3060/vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4resourceavglanguage.ab`（各 904,690 B）以及 190318 `ResConfigLocal`、190318 旧 `asset_textlpatch.ab`（1,263,412 B，其中 passbuy/settlement/audio/patchlist 仍为旧 190318 内容）。
- 本次**没有整体替换**这些 190318 资源：活跃基线仍为 190330 的基础资源/其它资源包（`resource_avglanguage` 等沿用 190330），190330 的 `PassBuyPassBoxController`、`CommonCombatSettlementController`、`CommonAudioController`、`PatchList` 保持 190330 内容（打包日志为“相同，跳过替换”），只把 PR #3 的 `connectioncontroller` 与 `gundata` 两个 Lua 槽合入活跃包。此点与 RELEASE-NOTES `:101`、CHANGELOG `:108` 的「旧 190318 增量资源包其余资源未整体替换」一致。

## 五、未覆盖与后续事项

- **未发布/未提交**：未创建或修改公共 Release，未 `git push`，未 `git commit`，未切换分支；当前 HEAD 仍为 `ad1262d`，分支 `v0.2.2-merge-peer`。
- **未做设备实机验证**：未在 MuMu/真机安装新候选 APK 点验，也未做客户端实机下载/显示验证。需用户安装/覆盖新候选 APK 后点验：
  1. 重启服务端与客户端，确认客户端因 `ResConfigLocal.resVison=190331` / `asset_textlpatch.fileHash` 变化重新下载约 1.3 MB 的 `asset_textlpatch` 包（打包工具提示 `重启客户端（会重下该包）`；历史 190321 同类清单变更在 RELEASE-NOTES `:104` 亦记约 1.3 MB，本次未做设备侧实测）；
  2. 白天敌方合围后，回合开始应即时刷新敌方刚占领/合围点颜色，不再等下一回合移动；
  3. 送礼后属性/界面即时刷新；
  4. 教学跳过、教学状态同步；
  5. 仓库大破立绘预览（普通/Live2D 切换、阴影）与伤害显示；
  6. 回归 PV 无视频降级/BGM 恢复；
  7. 非 Live2D 登录副官问候台词显示（不重播语音）；
  8. 战斗返回教学时 BGM 保持；
  9. 商城购买新增人形、邮件领奖/首页新人引导人形同步、各池兑换币镜像。
- **PR #4**：未触碰（无任何相关文件改动）。
- **旧候选 APK 备份**：`.tmp/v022-candidate/app-debug.prev.apk` 存在（374,688,008 B，SHA-256 `526e5689…`，即 22:00 轮候选）；当前候选 `.tmp/v022-candidate/app-debug.apk` 为 `1e8f66bc…`。每轮门禁 clean 重建会再次轮换 prev。
- **文档 APK 摘要提示**：`docs/RELEASE-NOTES-v0.2.2.md:92` 与 `CHANGELOG.md:100` 记录的是 22:00 门禁快照 `526e5689…`；本轮最终门禁重建后的当前产物为 `1e8f66bc…`，两者为不同轮次、非内容回归（内嵌资源哈希与本报告一致），交付核对应以磁盘/当次构建输出为准。
- **历史门**：`historical` 仍 exit 1、6 项失败与基线 6 持平；未新增失败，但也不称历史门通过。
- **其它非阻断观察**：`tools/verify_resource_manifest.py` 的 `SCRATCH_GUARDED` 收窄了宿主 `.tmp` 保护面至 5 个验证依赖目录（生产数据与 CDN 保护未变）；`tools/patch_active_lua.py` 的 `substitute_available` 会再次读取活跃包（非 dry 有 `pair_writer` 锁，存在轻微重复 IO/TOCTOU 窗口）；历史 preflight 脚本 `tools/check_pr3_resource_delivery.py` 钉死 190330 且无门禁引用，属历史脚本，不应作为当前门禁。

## 六、回退方式（未执行）

本次未执行任何回退；如需回退，可按以下步骤恢复：

1. **恢复活跃资源到 190330 基线**：
   - 当前 190330 基线备份位于 `server/data/cdn/_bak_android/pair-old.ab`（1,294,708 B，SHA-256 `10f3fb10623d92945fb166fe09ea9b5cf7920a1c4b2d0ea46891691ee2a347aa`）与 `server/data/cdn/_bak_android/pair-old.manifest`（3,712,060 B，SHA-256 `8bec5481e9792406e0ac4957020ffa6e1dab34d053a46964ec6bca41dc7806cb`）：
     - 将 `pair-old.ab` 复制覆盖 `server/data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab`；
     - 将 `pair-old.manifest` 复制覆盖 `server/data/cdn/ResConfigLocal`；
     - 确认 `server/data/cdn/_bak_android/active-lua-pair.pending` 不存在；如存在用 `python -X utf8 -B tools/patch_active_lua.py --recover-pair` 恢复上一完整代。
   - `.tmp/pr3lua_base/`（含 `bundle.ab`、`ResConfigLocal` 190330 基线）曾作为打包前副本存在，但本报告收口清理任务已按指定清单删除；回退请以 `_bak_android/pair-old.*` 为准。
   - 恢复后重启 `gfserver`，客户端会按旧 `resVison=190330`/旧 fileHash 重新拉取 1.3 MB 旧包；如保留候选 APK，需重新构建或换回旧候选 APK，以保证 APK 内嵌 `data/cdn/ResConfigLocal` 与 `asset_textlpatch.ab` 和磁盘一致。
2. **回退工具/测试/文档**（本次未 commit，无提交可 revert）：
   - 工作区恢复：`git checkout -- tools/patch_active_lua.py tools/regression_check.py tools/verify_resource_manifest.py tools/verify_self_update.py tools/verify_test_isolation.py docs/RELEASE-NOTES-v0.2.2.md CHANGELOG.md`；
   - 按需删除新建报告 `docs/V022_PR3_LUA_FIX_REPORT.md`；
   - 若后续已提交，则对相应提交执行 `git revert <commit>`。
   - 注意：回退活跃资源后，现有 `tools/verify_resource_manifest.py` 与 `tools/regression_check.py` 中的 190331 期望值不会匹配 190330 资源，需一并恢复旧版脚本或同步改回期望值；候选 APK 也需按回退后的资源重建/替换。
3. **验证**：回退后需重新核对 bundle/清单 SHA-256 回到 `10f3fb10…` / `8bec5481…`，并重新运行相关门禁；本报告不执行回退，也不声称回退已验证。
