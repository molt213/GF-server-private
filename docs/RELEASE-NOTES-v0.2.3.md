# v0.2.2 之后的 v0.2.3 发布说明

说明日期：2026-12-31。版本：`0.2.3` / `versionCode 5`。产物：服务端 APK `app-debug.apk`。上一公共发布为 v0.2.2（2026-12-30 热修件，APK SHA-256 `edb33f34a2cbe774fae3a47a35147a917ec5ff1e278efeff8c7dcda5c1b5a242`）；本版在其之上增量更新，不回退 v0.2.2 已发布的内容。

## 本版内容

### 1. MD3 统一 UI 第二轮（提交 `5f62602`）

- 服务端界面（`server/local_ui.py`）：三栏底部导航、快捷设置页（「采购设置」「活动控制」「登录背景」三行 MD3 设置项）与管理台复用。
- 该提交只改 `server/local_ui.py`，不涉及服务端业务逻辑、资源与存档数据。

### 2. 外部审查确认的 8 项服务端修复（提交 `ad1262d`）

外部审查确认的 8 项问题全部已修，逐项证据与测试记录见 `docs/V022_REVIEW_FIX_REPORT.md`：

1. **任务领奖账本与主档原子化**：领奖账本与主档写入原子化，不再在主档写入失败时仍留下已领取账本记录。
2. **新号 `user_game_setting` 为 `null` 不再崩**：`Index/gameSetting` 对 `null`/坏类型归一为 `{}`，不再抛 `TypeError`。
3. **过期邮件不再展示可领**：过期普通邮件与全服邮件（含 type 10 主线邮件）不再展示，也不再可领取。
4. **`savepack` 三端清单与 `meta.json` 契约**：三端存档清单与 `meta.json` 契约对齐；缺 `meta.json` 的旧包按兼容入口读取并标记 `legacy_no_meta`。
5. **管理台导出写入排空快照**：导出/捕获在写入排空快照内读取契约文件字节与 `uid`，不再与领奖等跨文件写交错。
6. **铁血芯片快速开发 / 完成足额扣钻**：钻石不足时整单拒绝、零变动；足额按应付价扣钻，不再按 `min(余额, 应付价)` 扣款后仍完成。
7. **制服购买 `mall_ids` 解析与整单事务**：正确解析 `mall_ids` 及既有旧字段多件/多种形状（仍不接受 `itemId`）；整单预校验并在锁内复查后一次性扣钻发放，失败零变动。
8. **路由审计扫描 `handlers_impl`**：路由审计同时扫描入口与 `handlers_impl/*.py`；缺客户端静态表时提示「客户端覆盖率未验证」，继续统计并返回 0，不覆盖默认 `docs`。

另有复核测试隔离修复：复核脚本改为「合成 server 副本 + 隔离子进程 + audit hook 断言」，不再 import 真实 `gfserver` 或访问真实存档。

### 3. PR #3 客户端 Lua 热修回灌活跃 `asset_textlpatch.ab`（提交 `c9b7e66`）

- 将 PR #3 客户端 Lua 热修真正合入活跃 `asset_textlpatch.ab`（此前仅存于仓库源文件与原始 190318 增量包，未进入 190330 活跃基线），并同步把清单 `ResConfigLocal.resVison` 从 **190330** 升到 **190331**。
- `3060/ConnectionController` 整文件替换（24,171 字节，19 个 hook 入口）：含白天敌方合围补色（`gf_enemy_surround` / `RequestStartTurnHandle` / `[gf-surround]`）、送礼刷新（`gf_gift_after`）、人形同步（`gf_gun_add_list` / `gf_guide_roster`）、教学跳过与教学同步（`ChangeGuideStatus` / `SetGuideFinish` / `InvokeShowSkipLeft` 等）、回归 PV 降级（`[returnback]` / `StartPlayPV`）、副官问候（`InitAdjutant`）、战斗返回教学 BGM（`[BUG-14]`）、普通自律计时任务载入、主线任务进度 `gf_story_rows`、各池兑换币镜像与重连清理等。
- `3010/GunData`（21,582 字节，8 个 hook 入口；`__AVAILABLE__` 替换为活跃包第二行的 `local available=` 表）：含仓库大破立绘预览（`SwichPicLive2D` / `OnClickPic` / `LoadPic` / `OnClickReturn` 等）与伤害显示 hooks（`CheckHexieOpen` / `CheckSkinIdCanShowDamage` / `InitUIElements`）。
- 其余 618 个 TextAsset 不变；620 个容器映射、986 项音频清单、挂载与 17624 字节尾部未变；`PatchList` 四条既有挂载保持 190330 内容。PR #3 汇总口径为 29 个 hook，按方法级入口逐项核对为 27 个（`ConnectionController` 19 + `GunData` 8）。
- 活跃 `asset_textlpatch.ab`：1,317,611 字节，SHA-256 `6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2`，`fileHash` `CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3`，包体实际 CRC32 `281D8F81`（清单 `crc=0` 为协议字段）。清单 `ResConfigLocal`：3,712,056 字节，SHA-256 `58cfb4f857abd79555312008d4e58d4504f59e1743f131aee2a220520f91d451`。详见 `docs/V022_PR3_LUA_FIX_REPORT.md`。

### 4. v0.2.2 的 fake-ip 兼容热修已包含在内

- 本版已包含 2026-12-30 的 fake-ip 兼容热修（提交 `821ad4c`，对应 v0.2.2 热修件 `edb33f34…`）：手机 VPN（Clash / mihomo 等 TUN fake-ip 模式）下 `github.com` 解析到 `198.18.0.0/15` 时检查更新不再报「拒绝环回/私有/保留地址」；仅对域名解析到 fake-ip 池（`198.18.0.0/15`、`fdfe:dcba:9876::/48`）放行且只连接 fake-ip 地址，IP 字面量与真实私有/环回/保留地址仍一律拒绝。

## 资源与升级下载口径

- 资源基线：客户端清单 `ResConfigLocal.resVison=190331`；相对 190330 仅 `asset_textlpatch.ab` 一份 Lua 热修包变化（其余 618 个 TextAsset、620 个容器映射、986 项音频清单、挂载与 17624 字节尾部不变）。
- 客户端从 v0.2.2（190330）升级：首次进游戏约需补下 **1.3 MB** 的 `asset_textlpatch` 包（1,317,611 字节）；**不需要重下 11 GB 基础资源，也不需要重下约 4.6 GB 音频**。
- 升级服务端不需要重新拉取资源；本地移植版覆盖安装保留已下载的基础资源、增量包与音频缓存。
- 本版不新增外置资源包；`res-v1` 不重打。
- PR #3 增量资源中的非 Lua 部分（如 `resource_avglanguage` 等旧 190318 bundle）未整体替换，活跃基线仍沿用 190330 对应资源。
- 覆盖安装 `app-debug.apk` 后打开「GF服务端」点一次「启动」让代码包与证书生效；首次进客户端会因清单 190330 → 190331 重下约 1.3 MB 的 `asset_textlpatch` 包，属正常现象。

## 产物摘要

- 版本：`0.2.3` / `versionCode 5`
- 产物：`.tmp/relfix/app-debug.apk`
- 大小：374,688,008 B（374688008）
- SHA-256：`d1bd5052534b0507398252faa80a36632c4088164459ecf9dca01d9f8658043d`
- 签名证书 SHA-256：`fe353c5114c660e109791bb7bac4a8091cdc65e59a0a03ec298875e9e8a86dcb`
- 内嵌资源与磁盘活跃文件同源（`assets/server-code.zip` 内 `data/cdn/ResConfigLocal` 与 `data/cdn/android3060/…asset_textlpatch.ab`、`assets/server.zip` 内 `data/cdn/ResConfigLocal`；只读核对见下文「验证范围」）。
- 本摘要对应 2026-12-31 的构建产物；若发布流程之后再次重建 APK，请以当次构建输出、`tools/sign_apk.py verify --profile server` 与发布校验为准。

## 验证范围

- **机器门（2026-12-31 发布门禁实际执行）**：全部通过——`compile=ok; release_source=0; build_output=0; review_contract=0; pr3_compat=0; savepack=ok; resource_manifest=0; self_update=0; apk_inspect=ok`。
- **回归与历史门（2026-12-31 实际执行）**：回归门 311 通过 / 0 失败 / 共 311（exit=0）；固定历史门 `Historical failures=6`（exit=1），与既有 6 项基线持平，**不称历史门通过**，裁决依据见 `docs/HISTORICAL-GATE-RULINGS.md`。
- **MuMu 实机（2026-12-31，adb `127.0.0.1:16384`，Android 15，横屏 1920x1080 / ROTATION_90；服务端 App `com.gfserver.phone.debug` pid 3831 监听 8080/8443；设备端服务端日志 `/sdcard/Android/data/com.gfserver.phone.debug/files/gfserver/logs/requests.log`）**：
  - **覆盖安装与运行环境**：本次实机未清数据、未卸载；服务端 App `com.gfserver.phone.debug`（pid 3831）运行并监听 8080/8443。回填材料未单独记录覆盖安装步骤的 `base.apk` 摘要比对。
  - **190331 热更补下**：升级前客户端清单 SHA-256 `8bec5481…`（3,712,060 B）、旧资源包 `b8cda06…asset_textlpatch.ab` 1,294,708 B（`10f3fb10…`）；10:38:33 点击开始后 10:38:58 出现更新弹窗「检测到有资源文件需要更新 是否继续？(资源大小：1.26 MB)」，10:39:27 点确认后下载至 100%。升级后客户端清单 SHA-256 `58cfb4f8…`（3,712,056 B，mtime 10:39:29），`New/b8cda06…asset_textlpatch.ab` SHA-256 `6e2f0cd2…`（1,317,611 B，mtime 10:39:28）。服务端请求日志：`-> 200 oss config … -> ResConfigLocal (3712056B)`、`GET …/android3060/b8cda06…asset_textlpatch.ab` → `200 (1317611B)`；该窗口 `android3060/*.ab` GET 1 次、4xx/5xx 为 0；logcat 无 SSL/证书/校验失败，10:39:30.985 加载新热更包 `b8cda06…asset_textlpatch.ab`。
  - **进入主界面**：10:40:22 标题界面「游戏开始」；10:40:37 点击后逐个关闭 98 个成就弹窗（`input keyevent 4`），出现每日签到活动界面后 10:52:32 点左上返回进入主界面（`05_main.png`）。
  - **二次冷启 60 秒无新增下载**：10:54:26 基线 179,496 行；`am force-stop` + `logcat -c` 后启动并等待 3×20s=60s，10:55:27 停在标题屏「点击屏幕开始」100%，无更新弹窗；10:56:36 日志新增 72 行，仅 `ImageConfig.txt -> 200 (343B)`、`newserverList -> 200` 及 `ConnectionResetError` 回溯，`android3060/*.ab` GET = 0、4xx/5xx = 0。10:57:08 点击开始触发清单校验后，10:57:20 直接进入标题界面「游戏开始」，无更新弹窗；新增请求仅 `ResConfigLocal (3712056B) -> 200`（8443 TLS），`android3060/*.ab` GET 仍为 0。冷启窗口 logcat 3,645 行，SSL/证书/checksum/「校验失败」/「检测到有资源文件需要更新」命中 0；10:57:12.980 加载已存在的 `b8cda06…` 包；冷启后清单 SHA-256 仍为 `58cfb4f8…`（3,712,056 B），资源包 `6e2f0cd2…`（1,317,611 B，mtime 仍为 10:39:28 未重下）。实机后验 `REQ_TAIL` 含 `GET android3060/…asset_textlpatch.ab -> 200 (1317611B)`，`LIVE_CHECK_OK` 为清单 `58cfb4f8…`、资源包 `6e2f0cd2…`、okLines=1。完整证据见 `.tmp/v023_live/evidence.md`。
- **未覆盖 / 未逐项验证**：
  - 未逐项实机点验 PR #3 汇总口径的 29 个 Lua hook（按方法级入口计 27 个：`ConnectionController` 19 + `GunData` 8）；离线替换、逐字节与标记核对见 `docs/V022_PR3_LUA_FIX_REPORT.md`，设备侧仅确认新包加载日志，未逐项点验各 hook 功能。
  - 未在实机逐项验证：白天敌方合围补色、送礼刷新、人形同步、教学跳过、回归 PV 降级、副官问候、战斗返回教学 BGM、仓库大破立绘预览等 hook 的实际表现。
  - 未做全新安装 / 清空数据后的实机复测（本次实机未清数据、未卸载）；覆盖安装步骤的 `base.apk` 摘要比对未在回填材料中提供。
  - 音频、基础资源与增量资源的设备侧下载范围未在本版重新验收。
  - 观察到非阻塞日志（如实记录）：两次启动各出现 1 条 `[Error]热更代码加载失败！lua error: XLua.LuaException: xlua.access, no field __Hotfix0_GotoAVG`（`collaboration/Va11/CafeGunMemoirListController:59`）；首次启动出现 1 次 `E/Unity SocketException: mono-io-layer-error (111)`；两次启动均有 `prfceUpload_switch_time` / `prfceUpload_switch` 缺失提示与 `不检测sql版本`；均非 SSL/证书/校验失败，客户端仍正常进入主界面。
- **本文档编写时已执行的只读核对（2026-12-31）**：
  - `sha256sum .tmp/relfix/app-debug.apk` → `d1bd5052534b0507398252faa80a36632c4088164459ecf9dca01d9f8658043d`，大小 374688008 B；
  - `python -X utf8 -B tools/sign_apk.py verify .tmp/relfix/app-debug.apk --profile server` → `OK verify: profile=server 证书 SHA-256=fe353c51…`（exit 0）；
  - `sha256sum` 活跃 `ResConfigLocal` → `58cfb4f8…`（3712056 B），活跃 `asset_textlpatch.ab` → `6e2f0cd2…`（1317611 B）；`assets/server-code.zip` 内 `data/cdn/ResConfigLocal` 与 `data/cdn/android3060/…asset_textlpatch.ab`、`assets/server.zip` 内 `data/cdn/ResConfigLocal` 均与磁盘活跃文件同哈希。
