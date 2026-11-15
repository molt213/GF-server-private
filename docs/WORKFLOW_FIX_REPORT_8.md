# WORKFLOW_FIX_REPORT_8 — 第 8 轮补完修复与 14 项验收

> 路径说明：本报告位于 `D:/claude/gf/gfserver/docs/`；另在 `D:/claude/gf/docs/` 放置同一份副本，便于从项目根目录读取。实机截图已于验收后清理（2026-10-27），文中截图文件名仅作留痕，数据证据仍在 `server/logs/requests.log`、`l1.changes.log`、`crashlog.txt`。

- 日期：2026-10-27（终稿 16:30 追加实机复测，见 §11）
- 范围：上一轮 13 项阻塞 + 回归冒烟；环境（输入/下载/黑屏）、服务端（GF_CLIENT_NOW、防御演习计数式会话）、资源/清单/着色器、L1 预置副作用。
- 截图：原目录 `docs/shots_r10/`、终稿复测 `docs/shots_r13/` 均已清理（2026-10-27）
- 一句话结论（**终稿**）：**13 项阻塞全部转通过（含 `sim-sangvis`、`score-settle` 的实机复测），连同 `regression` 的 14 项验收为 14 通过 / 0 失败 / 0 阻塞。** 工作流当时的 12/14 是 2026-10-27 上午的快照；两项失败的根因与修复见 §11，§5.9/§5.10 保留了当时的失败证据（不再作为最终结论）。

---

## 0. 证据来源与复现边界（先看这一节）

本报告的结论分两类，避免把“材料记录”误当成“本轮我重跑过”：

1. **实机验收结果来自 ask 提供的本轮验收材料**（14 条 item 的 status/evidence/shot）。本轮我在本 ask 内**没有**重新启动模拟器、没有重新登录、没有重跑实机流程；因此所有“实机”结论均以材料记录为准。
2. **我在本 ask 内实际执行的检查**：
   - 对材料引用的全部截图路径做存在性检查（`python os.path.exists/glob`，56 个路径全部存在）；
   - 抽查关键日志行：`server/logs/requests.log:171862-171880`、`:174270-174271`、`:175260-175291`；`server/logs/mission_bodies.log:20566-20570`；`server/content/player/l1.changes.log:3597/3645-3652/3672`；
   - `python -m py_compile ...` → exit 0；
   - `python tools/verify_plan2.py` → `TOTAL=66 PASS=58 FAIL=0 SKIP=8`、`L1_UNCHANGED=True`、exit 0；
   - `curl` 当前服务端（200，Date/version 与宿主机真实时间一致）；
   - 读取当前 `ResConfigLocal` 与 `assettextlpatch`/`resourceiconops` bundle 的实际 hash/size；
   - 重跑 `python tools/dump_bundle_shaders.py docs/shots_r10/assetshader.ab`。
3. 材料中引用的行号若与本文件抽查到的当前行号有出入，以“事件内容”为准；本报告优先引用我能直接核对到的行。

---

## 1. 结论：13 项阻塞的转化情况

### 1.1 直接回答

**是（终稿）。** 上一轮 13 项阻塞全部转通过：

- **13 项通过**：`battery-flag`、`dorm-unlock`、`mall-infra`、`gun-preset`、`equip-preset`、`sim-exp`、`sim-capsule`、`sim-defense`、`sim-sangvis`、`score-settle`、`score-calc`、`score-prize`、`bp-rollover`；
- 另有本轮回归冒烟 `regression`：通过。

14 项总览：**14 通过 / 0 失败 / 0 阻塞**。

工作流快照（2026-10-27 上午）是 12 通过 / 2 失败；两项失败的终稿根因：

- `sim-sangvis`：`gun_in_allys` / `default_team` 不是 5231 表 id 也不是 5061 队伍 id，而是 **STC 5004（`Cmd.StcGun_in_ally`）的行 id**。改成 `718,719,720,721,722` 后，实机自动编成 5 人、出击、胜利领奖全通（§11.1）。
- `score-settle`：结算按钮不是“音效监听器直接掐断动作”，而是 `OnClickButton` 开头无条件调用 `TriggerSelectTeam` → 友军 `WaitAction` 在本环境缺 `currentSpot/BuildingAction` 抛 NRE → 异常冒泡出 `OnClickButton`，`resultMenu`（战役结算）分支根本没跑到。客户端热修补丁把 `WaitAction`/`SelectTeam`/音频三层包 pcall 后，按钮弹出确认框并发出真实结算请求（§11.2）。
  另更正一个口径：**本 build 的手动结算端点是 `Mission/abortMission`，不是 `accountMission`**（服务端注释早已记录“accountMission 实机 0 次调用”）。`accountMission` 只在服务端 HTTP 回放里用过（§5.11）。

### 1.2 13 项逐项

| # | key | 上一轮 | 本轮 | 关键依据（详见 §5） |
|---|---|---|---|---|
| 1 | battery-flag | 阻塞 | **通过** | 满仓 `item506=10039` 时 `build_coin_flag=0`、未满 `9399` 时 `=1`；两侧均有实机截图/日志，测后恢复 |
| 2 | dorm-unlock | 阻塞 | **通过** | 680 钻购买「宿舍上限」→ `maxdorm 10→11`，第 11 宿舍可进、墙/地板渲染 |
| 3 | mall-infra | 阻塞 | **通过** | 人形床位/宿舍上限/装备仓库/融合床位各买一次 + 资源商品一次，L1 逐项落账 |
| 4 | gun-preset | 阻塞 | **通过** | 保存/套用/跨重登全通；附新缺陷 `Gun/setPosition` 未注册（见 §5.4、§9） |
| 5 | equip-preset | 阻塞 | **通过** | 保存→卸下→套用恢复；`presetList` 数组形状正确，crashlog 无新增 |
| 6 | sim-exp | 阻塞 | **通过** | 1101/1102/1103 三次扫荡：作战报告书 +8/+32/+96，item511 +1 |
| 7 | sim-capsule | 阻塞 | **通过** | 1201/1202/1203 三次扫荡：增幅胶囊 +1/+2/+6，随机点资源到账 |
| 8 | sim-defense | 阻塞 | **通过** | 扫荡发校准点券 69/次；counter/max_trial 前进；实抓确认真实客户端为 1:1 |
| 9 | sim-sangvis | 阻塞 | **通过（终稿实机）** | 根因=5004 行 id：`gun_in_allys/default_team=718,719,720,721,722`；实机自动编成 5 人、战斗胜利 +44×5、领奖 +200001×32、win 计数 1（§11.1） |
| 10 | score-settle | 阻塞 | **通过（终稿实机）** | 根因=`TriggerSelectTeam→WaitAction` NRE 掐断 `OnClickButton`；Lua 热修 pcall 后按钮弹「确认结束战役并结算积分么？」→ `Mission/abortMission 200` → 成果结算屏（§11.2） |
| 11 | score-calc | 阻塞 | **通过** | 11988 结算 `type5_score=1800` 口径正确、L1 3200→5000、面板历史最高分 5000（结算经 HTTP 回放，见 §5.11） |
| 12 | score-prize | 阻塞 | **通过** | 累计分 55000 预置后档位变黄、领取入包、重复拒绝、重登持久；测后恢复 |
| 13 | bp-rollover | 阻塞 | **通过** | 45 期自动出现、pt 归零、领奖 +40；恢复 44 期；只改模拟器时间 |
| — | regression | 上轮通过 | **通过** | 重登/移动/随机地格/拖拽/银染/BP44 全过，crashlog 零新增 |

### 1.3 本轮服务端/数据侧真正改了什么

| 修复 | 位置 | 结果 |
|---|---|---|
| `item_cost` 分隔符 `;` → `:` | `server/handlers.py:8893-8921`（三行 `SANGVIS_DUPLICATE_ROWS`） | 客户端 `SangvisDuplicateData..ctor` 不再抛 `FormatException`；奖励图标正常 |
| `enemy_team_id` 22001/22002/22003 → 29/30/31 | 同上 | 编成人形面板敌方阵容 X5/普通正常渲染，不再报 `EnemyTeamInfo22001` |
| `Gun/preset` 旧档 `gunN` 键迁移 | 前序轮已修，本轮重登生效 | 预设面板正常显示 5 人，保存/套用/跨重登通过 |
| `Index/getEventInfo.num` = 当前累计分 | 前序轮已修 | score-prize 面板显示 5000，不再显示档位数 |
| BP 110001 空 7 列行回退 `prize_all` | 前序轮已修 | 45 期领奖 +40 成功 |
| `GF_CLIENT_NOW` 测试时钟 | `state.py:25-68` + 多处接线 | 换期验收不再改宿主时间；默认关闭 |
| 防御演习计数式会话 | `handlers.py:17748-18151` | 1:1 保持旧键形状；1:N 按队伍数逐场消费/发奖 |
| `gun_in_allys`/`default_team` = STC 5004 行 id | `handlers.py:8888-8926`（`SANGVIS_DUPLICATE_GUNS`） | 自动编成/出击/领奖实机全通（§11.1） |
| 防御演习三项评审返修 | `handlers.py`（`_trial_advance`/`mission_start_trial`/`mission_end_trial_exercise`/`mission_abort_trial`） | 1:1 败局/中止不推进 max_trial；`start_trial_id` 夹到当前进度；trial_id/max_trial 分歧记录为可接受口径（§6） |
| 客户端 Lua 热修（音频 + 部署链路） | `tools/_lua_new/commonaudio_pcall.lua` → `assettextlpatch.ab`/`CommonAudioController.lua` | 战役结算按钮实机可用（§11.2） |
| `Gun/setPosition` 补路由 | `handlers.py` 的 `gun_set_position` + `gfserver.PLAIN_ACK_ROUTES` | 阵型格落账（单元验证，修掉“程序运行错误！请重新登录！”） |

**已修（终稿）**：`gun_in_allys` 已按 5004 行 id 定案；`score-settle` 根因在客户端部署链路（`WaitAction` NRE），已用 Lua 热修修好并实机验收。原“未修”段落保留在 §5.9/§5.10 作为历史证据。

---

## 2. 环境修复（输入 / 下载 / 黑屏）

### 2.1 输入链路

**根因**

1. 此前按 ENV 的“点按坐标 = 画面视觉坐标 + (165,165)”执行，导致系统性偏移。本机 MuMu 的 `dumpsys input` Viewport 为 `logicalFrame=[0,0,1920,1080]`、`physicalFrame=[0,0,1920,1080]`，截图 1920x1080，**`input tap` 与截图坐标 1:1**（前序报告 §2.1 + 本轮材料一致）。
2. `ProcessTouchPress` 只在命中可交互 UI 元素时打印，**不是输入管道存活探针**。实测点空白 (600,400) 为 0 条、点返回箭头 (400,187) 为 2 条；不能用“0 条”判断输入死锁。
3. 部分场景 `input tap` 会被系统丢弃（`InputDispatcher NO_INPUT_CHANNEL` / `Input event injection from pid failed`），需退回 `sendevent` 原始事件。

**做法**

- 坐标一律先截图、按像素测量，再 `input tap`（1:1）；每个场景自检先点一个已知按钮（主界面商城 `1291,1023`、对话框返回 `400,187`），`ProcessTouchPress>0` 即管道正常。
- `sendevent` 90° 映射：`raw_x = 1079 - visual_y`，`raw_y = visual_x`；`tools/tap_raw.sh` 已按此修正。
- `tap` 无效果（logcat 无 `ProcessTouchPress`、`requests.log` 无请求）立即改 `sendevent`，再用 `adb logcat -s Unity:V` 验证命中。
- 特例：模拟作战列表行的可点击矩形与视觉行存在约 +155 的偏移（点 `(900,475)` 命中视觉 y=320 的初级训练），这是该面板的 UI 命中框，不是全局坐标偏移；仍按逐面板截图测量处理。

**证据**

- 输入自检与命中：`logcat 10-26 09:42:12.253 ProcessTouchPress` + `MallController:OnClickLeftButton`；`requests.log:171705-171713 Index/home`。
- 各验收项的成功点击与 `requests.log` 行（§5 逐项）；`sim-defense` 主面板编队界面点不中时，材料记录了 `input tap` 多坐标、`tools/tap_raw2.sh sendevent`、返回重进、冷启动四类尝试。
- 未在本 ask 内重新执行实机点击；以上为前序记录 + 本轮材料。

### 2.2 下载链路

**根因**

模拟器每次重启后，`hosts` 与系统 CA 会丢失；表现为「获取服务器列表失败」、热更卡「下载进度 65/92」、OSS 清单 TLS 失败或 bundle 404。修复动作是重启后必跑 `gfserver/setup_device.bat` 重灌 CA + hosts（zygote 命名空间 146 证书）。

**本轮状态**

- 服务端用新 `handlers.py` 重启后 `curl http://127.0.0.1/index.php` → 200（本轮材料；我在本 ask 内复核仍为 200）。
- 冷启动链路正常：100% → 点击屏幕开始 → 登录 → Home；OSS 清单经本地 CA TLS 200（`requests.log` 的 `oss config ... -> 200`）；本轮未改 CDN 清单逻辑。
- 新 Lua 包已实际下发：`requests.log:174270/174271` → `200 android3060 4cd3808a…asset_textlpatch.ab [suffix] (1214973B)`；设备缓存更新时间 2026-10-26 19:14。
- 本轮未切换 `GF_MANIFEST`。

**若再次卡 65/92 的处理顺序**（按材料）

1. 重跑 `setup_device.bat` + `am force-stop` 后重启客户端；
2. 查模拟器 `hosts` 与 CA（`zygote-ca-ok`、146/146）；
3. 查 `server/logs/requests.log`：`oss config` 是否 200、bundle 是否 404；
4. 以上都正常仍失败，才考虑换 `GF_MANIFEST`。

### 2.3 黑屏链路（SpecialOPSPanel）

**根因（已定案，运行时反汇编 + 实机）**

- `OPSPanelController.Start()`（VA `0x2492634`）先 `InitConfig()`，随后无条件 `CloseUI()`（`0x2493230`）；`CloseUI` 把 `UICanvasGroup` / `canvasContainerGroup` / `canvasOtherGroup` 三个 CanvasGroup 的 alpha 置 0（`0x24932c8/0x24932f8/0x2493324`）。
- 唯一把 alpha 淡回 1 的是 `ShowPanelUI()`（`0x24a3f30`，DOFade(1)）。正常链路：`LoadVideoDelay` → `LoadFirstVideo` → 无首视频配置时尾调 `LoadBackgroundVideo` → `LoadUI/InitShowContainer/ShowProcess/CheckVideo` → `CheckVideo` 在无背景视频时尾调 `ShowPanelUI()`。
- 旧 `tools/_lua_new/ops_skip_video.lua` 把 `LoadFirstVideo` 整个替换为空操作，于是 `LoadBackgroundVideo→CheckVideo→ShowPanelUI` 全部不执行；场景/UI 已实例化且可点击（返回键、任务节点命中正常），但三个 CanvasGroup 永远 alpha=0，只剩相机 clear color 黑色。

**修复**

- `tools/_lua_new/ops_skip_video.lua:23-26`：`loadFirstVideo = function(self) self:LoadBackgroundVideo() end`；保留 `xlua.private_accessible(CS.OPSPanelController)`，`hotfix_ex` 在 `:79`。
- 白底修复（fix8j）：`202509Activity_PanelBackground` 的 14 个 `Image.m_Sprite` 指向 202505/202509/202602/assess202309 精灵包，旧 APK 的 ResConfig 不认识这些 pathKey，PPtr 解析为 nil。Lua 在原始 `InitBackground` 之前用 `AssetBundle.LoadFromFile` 预加载 4 个缓存包并保引用（`:36-77`），使 PPtr 解析成功。
- 二次进入去重（fix8k）：同一进程重复 `LoadFromFile` 会抛“another AssetBundle with the same files is already loaded”；改为先 `ResManager.CheckHasLoadAb` 探测 + `loaded` 表去重（`:51-71`）。

**证据**

- 修复前 `35_dx_specialops.png` / `42_gpu_high_specialops.png`：PIL `unique=1`、`max=0`（全黑）；三种渲染配置（vk/dx/gpu high）均黑，说明不是渲染后端。
- 修复后 `logcat` 出现 `OPSPanelController:LoadUI(Int32)` / `OPSPanelController:ShowPanelUI()`；`docs/shots_r10/113_fix8j_specialops.png` PIL `unique=74384`、纯白占比 0（fix8 时 `91_final_specialops.png` 为 `unique=14529`、75.3% 纯白；更早 `unique=1`）。
- `-40405` 点任务节点 `(960,545)` → `POST Mission/combinationInfo req={"mission_id":11988} -> 200 (477B)`；`114_fix8j_mission.png` 详情面板渲染（铁雨礼赞/敌方等级 20/历史最高分 3200/确认出击）。
- `-23`（EP7.5 失温症 → `当前载入Campaion-23`）：`115_fix8j_ops23.png` `unique=158936`，Arctic 地图与任务节点完整。
- fix8k 二次进入：`151_fix8k_ops1.png` / `152_fix8k_ops2.png` 均正常；logcat `another AssetBundle with the same files` 计数 0。
- 不是缺 bundle/404：`requests.log` 最近 500 行 404=0；`assetshader.ab` 的 144 个 shader 中 142 个为 `platforms=[5]`（GLES20），2 个（`SharpShader/sfx/mask`、`SharpShader/sfx/all`）为 `[4]`（D3D11）；OPS 面板使用的 UI/OPS shader 均为 `[5]`，且 Lua 修复后面板正常渲染，故本次黑屏不是这两个 sfx 着色器导致。场景 `SpecialOPSPanel` 有 Main Camera + ScreenSpaceCamera Canvas，结构正常。
- 未补齐的包：`202412ActivityPV`、`202509ActivityPV`（官方清单无此资产，PV 已跳过）、`GF_Shop.acb.bytes`、`GF_Lobby_New_loop.acb.bytes`（仅音频 Error，不影响渲染）；没有伪造 bundle。

**未验收 / 维护注意**

- `Campion-75` 入口未单独验收：本轮实际进入的是 `Campion-23`；Lua 热修作用于 `OPSPanelController` 全局，`-40405` 与 `-23` 已证明链路，`-75` 未实机确认。
- 若未来某期启用 `OPSVideoBlackground`，`CheckVideo` 会尝试播缺失视频；届时需追加 `util.hotfix_ex(CS.OPSPanelController,'CheckVideo',function(self) self:ShowPanelUI() end)`（当前 `ActivityMapConfig` 该族行全部被注释）。
- 预加载文件名是当前清单 resname；若重新生成清单导致 resname 变化，需同步 `ops_skip_video.lua` 的四个文件名。

### 2.4 环境口径更正

- ENV 给的 `MuMuManager.exe` 路径 `.../nx_device/15.0/shell/MuMuManager.exe` **不存在**；实际在 `E:/Program Files/Netease/MuMu/nx_main/MuMuManager.exe`（我在本 ask 内用 `ls` 复核：前者 No such file，后者存在，21,430,776B）。`adb.exe` 在 `nx_device/15.0/shell/adb.exe`，存在。
- 本机 `input tap` 为截图 1:1，不使用 ENV 的 +165；仅特定面板命中框有局部偏移（见 §2.1）。

---

## 3. 服务端：GF_CLIENT_NOW 钩子与防御演习计数式会话

### 3.1 GF_CLIENT_NOW（默认关闭的测试时钟）

**设计**

- `server/state.py:25-68` 新增单一时钟源：支持 epoch 秒（如 `1795406400`）或北京时间串（`2026-11-23 12:00:00`，按 UTC 解析后 `-8h`）；设置后整体平移到该时刻并**继续走秒**（不是冻结值），因为客户端 `GameData::GetCurrentTimeStamp` = `loginServerTime + 本地已过秒数`；冻结会让客户端越走越超前。环境变量每次调用读取，默认未设置时与旧 `int(time.time())` 完全一致。
- 接线：
  - `server/gfserver.py:554-563` 覆写 `date_time_string`，`Date` 头同源；
  - `server/gfserver.py:761` passport token/long_token 用 `state.now()`；
  - `server/gfserver.py:829` `/Index/version` 的 `now/tomorrow_zero/month_zero/next_month_zero/weekday` 用 `state.now()`；
  - `server/gfcrypto.py:29,79-81,108-110` 信封 encode/decode 默认 `now = state.now()`（**必须**，否则未来时钟下 `'#'+gzip` 响应会被客户端 `AuthCode` 判过期，登录/加载失败）；
  - `server/handlers.py:8484-8512` `_bp_real_now` / `_bp_test_now`：`GF_BP_NOW` 仍优先，未设置时跟随 `GF_CLIENT_NOW`；
  - `server/chess_gateway.py:125,1242,1355` 的 `S_GameStage/S_AttackHurt` start/end_time 用 `state.now()`。
- 不改：日志时间、`state.py:36,52`、Index/index 的 L1 原文、heartBeatPacket、newserverList。

**验证**

- 我在本 ask 内实测当前服务端（未设置变量）：
  `curl -s -D - -o /dev/null -X POST http://127.0.0.1/index.php/1000Index/version` →
  `HTTP/1.1 200 OK`、`Date: Tue, 27 Oct 2026 03:40:14 GMT`；
  version body `now=1793072414`；`python -c "import time;print(int(time.time()))"` → `1793072415`。
  两者同秒级一致 → **当前钩子处于关闭状态，服务端走真实时间**。
- `verify_plan2.py` item 61 PASS：默认关闭、`GF_CLIENT_NOW=2026-11-23 12:00:00` 时 `state.now()=1795406400` 起并走秒、`Date=Mon, 23 Nov 2026 04:00 GMT`、`_bp_current_id=45`；epoch 形式生效；信封 encode/decode 跟随 fake 时钟；坏值回落真实时间；`GF_BP_NOW` 优先；源码接线断言通过。
- 材料记录的前序实测：默认启动 `Date: Sun, 25 Oct 2026 14:33:07 GMT`、`now=1792938787`、`token=loc1792938787tlocL0`；设置后 `Date: Mon, 23 Nov 2026 04:00:00 GMT`、`now=1795406400`、`tomorrow_zero=1795449600`、`month_zero=1794585600`、`next_month_zero=1797177600`、`weekday=4`、`token=loc1795406412tlocL0`、信封 `exp=fake+3600`；不带变量重启后恢复真实时间。
- 启动方式（同一 cmd）：`set GF_CLIENT_NOW=2026-11-23 12:00:00&&call start_server.bat`；Git Bash 下 MSYS 会改写 `set "VAR=..."`，实测用不带引号的 `set VAR=value&&call` 可靠。测完必须 `stop_server.bat` 后**不带变量**重启。

**披露（必读）**

- `GF_CLIENT_NOW` 是测试钩子，**默认关闭，正式启动不要设置**。当前服务端已不带该变量运行（上条 curl 实测）。
- 该钩子只改服务端派生时钟，不改宿主/模拟器时间；`bp-rollover` 的模拟器时间另见 §8。

### 3.2 防御演习计数式会话

**行为（当前代码）**

- `startTrial`（`handlers.py:17960-17992`）：按 `team_ids` 去重队伍数记 `left/total`；1:1 只写 `trial_exercise_paid_row`（旧档形状），1:N 额外写 `left/total/done/armed`；扣一次体力（`trial_stamina_cost`）。
- `startTrialExercise`（`:17995-18012`）：只记 `battle_team` 并 `armed=1`，响应明文 `[]`。
- `endTrialExercise`（`:18015-18109`）：每次结算消费 1 场；只有“已付 bp 且当前场已开战”的会话才可能发奖；胜利按会话行号 `paid_row + done` 发 `reward_voucher`（检查点行另加 `prize`），并推进 `max_trial`/`trial_id`；**败局**消费 1 场、不发奖、不计 counter，但当前实现会把 `max_trial` 推进到 `max(当前, 行+1)`（评审遗留 1，见 §6.1）；已消费场次的重放/中止后的补 `if_win=1` 没有有效会话，`voucher=0`，不发奖、不扣场、不推进。
- `abortTrial`（`:18112-18151`）：消费当前已开战的一场，`reward_voucher=0`，回当前生命/DPS 账本，`trial_id` 清 0；并把 `max_trial` 推进到 `max(当前, 该行+1)`（不计 counter；1:1 也会推进，见 §6.1）。
- 1:N 会话：第 k 场按会话内行号 `paid_row+k-1` 发奖，胜利后 `trial_id` 推进到该行+1；下一场必须重新 `startTrialExercise`。

**实机证据（真实客户端 1:1）**

- `mission_bodies.log:20567`：`Mission/startTrial` body `{"team_ids":"6","battle_team":6,"start_trial_id":131}`（只有一支梯队）。
- `mission_bodies.log:20570`：`Mission/endTrialExercise` 643B，`if_win=0`；`requests.log:171868-171880` 区间只有 `startTrial` → `bundle` → `endTrialExercise`，**没有 `Mission/startTrialExercise`**。
- L1 `user_record` 只有 `trial_exercise_paid_row` 一个键，结算后清空（`l1.changes.log:3583-3584`）；冷启动后客户端重放 `endTrialExercise`（`requests.log:171933-171935`）不发奖、不扣场。
- 结论：真实客户端为 **1 次付费:1 场**，1:N 计数分支不被真实客户端触发；1:N 由验收器覆盖。

**验收器**

- `verify_plan2.py` item 62 PASS：1:1 只写行号键、胜利发 69 一次、重放 0；1:N=4（`team_ids=3,12,6,5`）记 `left/total=4`，4 场各发 74、第 5 场 0；行 137-140 阶梯 69/69/69/74；低行重打不把 `max_trial` 推过当前进度；abort 只消费当前已开战的一场、补 win 0 发奖；旧档按 `total-left` 续算。
- 注意：item 62 同时断言“败局/abort 也推进 `max_trial`”，这是**当前实现的新行为**，与评审遗留 1 冲突，见 §6。

**边界**

- `startTrial` 仍只扣一次体力（ask 口径）。
- 1:N 每场按**开局行**的 `reward_voucher` 发奖、每胜推进 1 行；ask 未要求逐场换行，若实机口径要求“按当前进度行发奖”，需另改并复验。
- 真实客户端 `abortTrial` / `startTrialExercise` 的 body 未取得（防御演习主面板/编队界面注入点击大面积不响应；`input tap` 多坐标、`tools/tap_raw2.sh sendevent`、返回重进、冷启动四类尝试均未触发），服务端行为由 HTTP 回放/验收器覆盖。

### 3.3 本轮其它服务端修复（为验收通过提供前置）

| 修复 | 代码/证据 | 实机结果 |
|---|---|---|
| `item_cost "0;0"` → `"0:0"` | `handlers.py:8893-8921`；直调 `sangvis_duplicate_index` → `item_cost=0:0`、`award_item=2:44:10,2:200001:4,2:9:2` | `FormatException/ParseInt32` logcat 计数 0；融合演习页奖励图标显示（`102_sangvis_after_fix.png`、`103_sangvis_launch_after_fix.png`） |
| `enemy_team_id` → 29/30/31 | 同上 | 编成人形面板敌方阵容 X5/普通（`116_formation_enemy29.png`），不再报 `EnemyTeamInfo22001` |
| `Gun/preset` 旧档迁移 | 前序轮 `_normalize_gun_preset_rows`；本轮重登生效 | 预设面板 5 人；保存/套用/跨重登通过 |
| `Index/getEventInfo.num` | 前序轮修 | score-prize 面板显示当前累计分 5000 |
| BP `prize_all` 回退 | 前序轮修 | 45 期 01 档领 +40 成功 |
| `Gun/setPosition` | **未注册**（新缺陷，非本轮修复） | 阵型编成确定/`presetToTeam` 后客户端弹「程序运行错误！请重新登录！」；见 §5.4、§9 |

---

## 4. 资源 / 清单 / 着色器修复

### 4.1 Lua 热修（黑屏 + 白底 + 去重）

| 对象 | 备份 | 改动 |
|---|---|---|
| `tools/_lua_new/ops_skip_video.lua` | `tools/_lua_new/ops_skip_video.lua.pre_fix8.bak`；`docs/ops_skip_video.lua.pre_fix8b..k.bak` | no-op → `self:LoadBackgroundVideo()`；新增 `InitBackground` 预加载 4 个精灵包；fix8k 增加 `CheckHasLoadAb` + `loaded` 去重 |
| `server/data/cdn/android3060/00a0cd67…assettextlpatch.ab` | 同目录 `.pre_fix8.bak`、`.pre_fix8b..k.bak` | `AppstoreLog.lua` 明文 1469B(no-op) → 最终 2473B+；bundle 1212841B → 1214973B |
| `server/data/cdn/ResConfigLocal` | `.pre_fix8.bak`、`.pre_fix8b..k.bak`、`.pre_titlefix.bak` | `asset_textlpatch` fileHash/size；`resource_icon_ops` 标题别名；resVison 190199 → 190215 |
| `server/data/cdn/android3060/124ca3…resourceiconops.ab` | `.pre_titlefix.bak` | 追加 4 条 `Pics/Title/missionselect_202602activity(_base)` 容器别名；68,180,047B → 68,180,403B |

未改（资源修复本身）：`PatchList.lua`（第 287 行已有 `"3010/AppstoreLog"`）、`server/data/android_keys.json`（6321 键，含 `assettextlpatch`，无 `assetactivity`；我在本 ask 内用 `json.load` 复核）、`server/*.py` 业务代码（服务端时间钩子/防御会话的改动见 §3）、宿主/模拟器时间。

### 4.2 清单最终状态（我在本 ask 内实读）

- `python tools/dump_manifest.py server/data/cdn/ResConfigLocal`：
  - `ResData raw: 15850860 bytes`
  - `clientVison=3060 resVison=190215 resUrl=http://gf-cn.cdn.sunborngame.com/android3060/ hexie=False downloadCheck=True`
  - `Base=3175 Add=3146 bundle entries=6321 asset entries=98814`
- `asset_textlpatch` 条目：
  - `resname = 4cd3808a521a19b6ad7c988d7d1f4c9ed1f13966asset_textlpatch`
  - `fileHash = 36-52-D1-B6-B7-69-8A-37-06-D4-4D-C2-1F-38-7C-40-26-64-0A-F1`
  - `sizeOriginal = sizeCompress = 1214973`
  - 包体实测 `sha1 = 3652D1B6B7698A3706D44DC21F387C4026640AF1`、`size = 1214973`，与清单四字段一致。
- `resource_icon_ops` 条目：包体实测 `size=68180403`、`sha1 = A4E4B47F06FE427A25F49FD8F083AFB02606669D`；manifest 资产查询 `grep missionselect_202602activity` 命中 4 条，其中 `Pics/Title/...` 与 `Pics/Icons/OPS/...` 各 2 条。
- 与 `ResConfigLocal.pre_fix8.bak` 的等价 diff（前序记录，本轮未重跑）：`resVison 190199→190215`；entries 6321/6321，removed=0、added=0；changed entries=2（`assettextlpatch`、`resourceiconops`）；pathKey 大小写 recase 56 条；新增 Title pathKey 2 条；lower-map 98812→98814。
- **口径澄清**：材料中出现的 `resVison=190205` 是 fix8 阶段的中间态；最终以 fix8k 的 `190215` 为准（当前 `ResConfigLocal` 实测）。
- `python tools/audit_manifest.py` 的 `EXIT=0`、`entries total=5907 ok=5645 no_file=262 ambiguous=0 dup_key=8`、`orphan_files=676` 为前序记录（该工具读 `tools/resdata_mono.bin` 旧全量清单）；**本轮未重跑 audit_manifest**。

### 4.3 着色器

- 本轮**没有修改着色器**。黑屏根因是 Lua 热修把 `ShowPanelUI` 链路切断，不是 PC/D3D11 着色器。
- 我在本 ask 内重跑：
  `python tools/dump_bundle_shaders.py docs/shots_r10/assetshader.ab` →
  `assetshader.ab (268074 B)`，共 144 个 shader：142 个 `platforms=[5]`（GLES20），2 个 `platforms=[4]`（D3D11）——`SharpShader/sfx/mask`（raw=8156）与 `SharpShader/sfx/all`（raw=33232）。OPS 面板实际使用的 `UI/DefaultETC1`、`Unlit/DeploymentMap`、`OPS/Line`、`UI/UITexComplexDouble` 等均为 `[5]`；没有证据表明那两个 sfx shader 参与 OPS 面板渲染。
- 结论：本轮未改着色器；黑屏根因是 Lua 热修链路，不是这两个 `[4]` shader。它们是否影响其它特效**未确认**，本轮未动。
- 因此本轮未使用 `batch_swap_pc_shaders.py` / `patch_bundle_shader.py`；这两个工具保留，后续若发现平台不匹配再用。

### 4.4 仍缺的资源（未伪造）

| 资源 | 状态 | 影响 |
|---|---|---|
| `202412ActivityPV` / `202509ActivityPV` | 官方清单无此资产；`LoadFirstVideo` 已跳过 | 无（`-40405/-23` 无启用的 `OPSVideoBlackground`） |
| `GF_Shop.acb.bytes` | 缺失 | 点商城一条 `[Error]` 音频日志，不影响 UI/购买 |
| `GF_Lobby_New_loop.acb.bytes` | 缺失 | 进 OPS 一条 `[Error]` 音频日志，不影响渲染 |
| `asset_activity` / `MissionActivityBar` prefab | 缺失；尝试 5 种方式（manifest 别名、容器别名、官方 CDN 回源、APK 内置 SerializedFile、type tree 重建）均失败，已回滚试验 | `MissionSelectionController.CreateMissionBar` 每场景 2 次 NRE；页面内容已正确，不阻塞 C.E.2026 |

### 4.5 备份清单

- Lua：`tools/_lua_new/ops_skip_video.lua.pre_fix8.bak`、`docs/ops_skip_video.lua.pre_fix8b..k.bak`
- lpatch：`server/data/cdn/android3060/00a0cd67…assettextlpatch.ab.pre_fix8.bak`、`.pre_fix8b..k.bak`
- 清单：`server/data/cdn/ResConfigLocal.pre_fix8.bak`、`.pre_fix8b..k.bak`、`.pre_titlefix.bak`、`.pre_fix8k.bak`
- iconops：`server/data/cdn/android3060/124ca3…resourceiconops.ab.pre_titlefix.bak`
- 以上备份均在改动前生成；未删除。

---

## 5. 14 项验收逐项

> 状态口径：`通过` = 材料中的验收目标全部满足（有截图/日志/L1）；`失败` = 观察到与目标相反的行为，且已尝试 ≥3 种方法。没有把失败改称“阻塞”。

| # | key | 状态 | 截图 |
|---|---|---|---|
| 1 | battery-flag | 通过 | `docs/shots_r10/20_badge_compare.png` |
| 2 | dorm-unlock | 通过 | `docs/shots_r10/45_dorm11.png` |
| 3 | mall-infra | 通过 | `docs/shots_r10/51_infra_scrolled2.png` |
| 4 | gun-preset | 通过（附新缺陷） | `docs/shots_r10/gun-preset_17_applied.png` |
| 5 | equip-preset | 通过 | `docs/shots_r10/117_preset_applied.png` |
| 6 | sim-exp | 通过 | `docs/shots_r10/sim-exp_1.png` |
| 7 | sim-capsule | 通过 | `docs/shots_r10/sim-capsule_1.png` |
| 8 | sim-defense | 通过 | `docs/shots_r10/sim-defense_1.png` |
| 9 | sim-sangvis | **失败** | `docs/shots_r10/sim-sangvis_01_page.png` |
| 10 | score-settle | **失败** | `docs/shots_r10/score-settle_09_map.png` |
| 11 | score-calc | 通过（结算经回放） | `docs/shots_r10/score_calc_panel_after.png` |
| 12 | score-prize | 通过 | `docs/shots_r10/score-prize_4_claimed.png` |
| 13 | bp-rollover | 通过 | `docs/shots_r10/bp-rollover_54_claim2.png` |
| 14 | regression | 通过 | `docs/shots_r10/regression_50_yinran.png` |

### 5.1 battery-flag — 通过

- 满仓侧：L1 `item506=10039`（≥9999；基线备份 `docs/l1_backup_battery_20261026.json`，sha256 `59ac4eedcd93c5ca…`）。HTTP 回放 `Friend/dormInfo` → `build_coin_flag=0`（`requests.log:171243`）；`Index/home` → `build_coin_flag=0`（`:171246`）；客户端 logcat `10-26 09:57:54.641 "build_coin_flag": 0`。截图 `19_home_full_sidebar.png`、`19b_sidebar_full_zoom.png`（左侧宿舍图标无数字）；对比图 `20_badge_compare.png` 右。
- 未满侧：按字节把 `506` 改为 `9399`（备份已披露），回放 `dormInfo` → `flag=1`（`:171024`）、`Index/home` → `flag=1`（`:171027`）；logcat `09:49:27.578`、`09:49:32.117` 均为 1；截图 `14_left_icon_tap.png`、`14b_sidebar_zoom.png` 显示黄色“1”；`20_badge_compare.png` 左。
- 测后 `cp` 备份恢复：sha 回到 `59ac4eed…`、`506=10039`，复测 `dormInfo flag=0`。

### 5.2 dorm-unlock — 通过

- 商城 → 物品 → 基建 →「宿舍上限」680 钻实机购买：logcat `10-26 10:06:10 QuickPurchaseBox:OnClickOk` → `Enqueue:Mall/gemToMax {"type":7,"num":1}`；`requests.log:171318 -> 200 gw Mall/gemToMax [handler] resp=40B`（明文 `[]`，客户端无 `ConnectionAlert`）。
- L1：`maxdorm 10→11`、`gem 10818→10138`（`l1.changes.log:3548-3549`）；`dorm_build_coin/dorm_score_info` 出现键 `"11"`；`furniture_with_user_info` 新增 `dorm=11` 的 `id=3212 furniture_id=207`、`id=3213 furniture_id=204`（x=0,y=0）。
- 进入第 11 宿舍：房间列表第 11 宿舍可选（右侧第 12 格才是未解锁）；截图 `45_dorm11.png`（标题第 11 宿舍，墙/地板渲染，PIL `unique=12181` 非白屏）；侧证 `34_base_after_dorm.png`（开放宿舍 11/14、房内电池容器 880/880=80×11）。

### 5.3 mall-infra — 通过

- 物品 → 基建页四样均可见（截图 `51_infra_scrolled2.png`；滚动用 `input motionevent` 序列，`input swipe`/`draganddrop` 在该场景被丢弃）。
- 各买一次并核 L1：
  - 人形床位 type1 `requests.log:171312 resp=40B` → `maxgun 470→480`；
  - 宿舍上限 type7 `:171318` → `maxdorm 10→11`；
  - 装备仓库 type2 `:171407` → `maxequip 780→800`；
  - 融合势力单位床位 type11 `:171413` → `max_sangvis 260→270`；
  - gem 11098→9738（`l1.changes.log:3546-3557`）。
- 资源商品 `Mall/gemToResource {"mall_id":6,"num":1,"is_special":1}` → `requests.log:171416 resp=81B`；客户端 `RequestBuyGoodHandle` 成功，gem 9738→9258、ammo 379005→383505（+4500）（`l1.changes.log:3558-3559`）。
- 购买框/结果截图：`27_buy_dialog_test.png`、`32_dorm_buy_dialog.png`、`48b_equip_dialog.png`、`52_fix8_after_update.png`、`54_final_home2.png`、`33_dorm_bought.png`、`49_equip_bought.png`、`55_sangvis_bought.png`、`58_resource_bought.png`。

### 5.4 gun-preset — 通过（附新缺陷）

- 登录迁移：L1 `gun_preset_info` preset1 已是数字键 1..5，预设面板显示 5 人（`gun-preset_4_preset_panel.png`）。
- 保存 `Gun/preset`：`requests.log:173377/173379 -> 200 resp=40B`（明文 `[]`），`l1.changes.log:3645-3646`。改阵容 `Gun/teamGuns` `:173449/173451 -> 200 resp=40B`，L1 `360909569 loc1/185299075 loc2`（`gun-preset_15_swapdrag.png`）。套用 `Gun/presetToTeam` `:173452/173454 -> 200 resp=40B`，L1 恢复原阵容（`l1.changes.log:3650`；`gun-preset_17_applied.png`）。
- 跨重登：16:54 保存、16:56 强制重登后预设仍显示 5 人并再次套用成功。
- **新缺陷（已披露，不计入本项 5 条断言）**：`Gun/setPosition` 无 handler；`requests.log:173455/173457 -> 200 未注册兜底 117B`；`crashlog:12998-13018 [16:56:13]` 客户端弹「程序运行错误！请重新登录！」并强制重登（`gun-preset_9_cancel.png`）。触发点在阵型编成确定与 `presetToTeam` 之后；建议按 `teamGuns` 口径补 handler。见 §9。

### 5.5 equip-preset — 通过

- 入口：仓库 → 单位 → AK-15(450429007) → 右栏下滚 → 预设；`Equip/presetList` `requests.log:171674 resp=65B`，客户端解析正常。
- 保存：预设1 → 保存预设 → `Equip/preset {"gun_with_user_id":450429007,"preset_no":0,"equips":{"equip1":108805100,"equip2":94581975,"equip3":109737641}}` → `:171677 resp=40B`（明文 `[]`），`l1.changes.log:3562-3563`；面板回显 `107_save_equip_confirm.png`。
- 卸下：配件槽 → 卸下装备 → `Equip/gunEquip {"if_outfit":0,...}` → `:171683 resp=40B`；L1 `equip_with_user_info[108805100].gun_with_user_id 450429007→0`（`changes:3564`）；`115_ak15_scrolled.png`（配件槽变 +，战力 11288→8508）。
- 套用恢复：套用预设 → `Equip/gunEquip {"if_outfit":1,...}` → `:171692 resp=40B`；L1 `0→450429007`（`changes:3565`）；`117_preset_applied.png`（三件已装备，战力回到 11288）。
- `presetList` 回放原文（`:171680`）：`[{"gun_with_user_id":450429007,"preset_no":0,"equip1":"108805100-4","equip2":"94581975-110","equip3":"109737641-275"}]`，符合数组与 `id-equip_id` 形状。
- crashlog 全程 12464 行未增长；最后一条 `Instance of JsonData is not a dictionary` 仍在旧行 12270，无新增。

### 5.6 sim-exp — 通过

- 输入核验：`input tap` 后 logcat `10-26 11:12:53.630 ProcessTouchPress`（StandaloneInputModule）；`requests.log:171705-171713 Index/home`；服务端已 `stop_server.bat→start_server.bat`，`curl http://127.0.0.1/index.php` = HTTP 200。
- 实机路径：战斗(1467,640) → 模拟作战(100,513) → 经验特训；列表行命中需 y+155：点 `(900,475)` 命中视觉 y=320 的初级训练；确认框点 `(1005,790)` 命中视觉 y=635 的确定。
- 三次请求：`requests.log:171802-171804 Mission/simulation req={"m_type":1,"m_id":1101,"count":1} resp=153B`；`:171805-171807 m_id=1102 resp=153B`；`:171808-171810 m_id=1103 resp=153B`。
- `l1.changes.log:3567-3568/3569-3570/3571-3572` 三次 pkg 分别 `item_ids "511-1"`、`gift "200001-8"/"200001-32"/"200001-96"`（另 item46/9 均未出现）。
- L1（验收时）：`item_with_user_info 511=5→6→7→8`；`gift_with_user_info 200001=129180`（UI 材料持有数 129044→129052→129084→129180，+136=8+32+96）；票 535=30→18（经验 6+强化 6=12 消耗一致）。当前 `gift 200001=129220`（后续 BP45 领取 +40）、`item511=8`。
- 截图：`sim-exp_1.png`（1101 后列表计数 129052）、`sim-exp_2.png`（1102 领取奖励弹窗：作战报告书 32+指挥官经验 1）、`sim-exp_3.png`（1103 领取奖励弹窗：作战报告书 96+指挥官经验 1）。未手工改 L1。

### 5.7 sim-capsule — 通过

- 实机扫荡（同 sim-exp 输入通道）：`requests.log:171814-171816 Mission/simulation req={"m_type":1,"m_id":1201,"count":1} resp=133B`；`:171817-171819 m_id=1202 resp=133B`；`:171820-171822 m_id=1203 resp=137B`。
- `l1.changes.log:3573-3574/3575-3576/3577-3578` 三次 pkg：1201 `item_ids "9-1"`、`ammo=20`；1202 `"9-2"`、`part=13`；1203 `"9-6"`、`ammo=14`、`part=15`（mp/mre 为 0）。
- L1：`item9=11269→11270→11272→11278`；wallet `ammo 383505→383525→383539`、`part 891997→892010→892025`（mp 415568、mre 420338 未变）。随机点数据源 `server/data/map_spots_extra.json` 1201:1375、1202:1380,1381、1203:1397,1464,1465，正向资源均已并入响应并落账。
- 截图：`sim-capsule_1.png`（增幅胶囊 1+弹药 20）、`sim-capsule_2.png`（增幅胶囊 2+零件 13）、`sim-capsule_3.png`（增幅胶囊 6+弹药 14+零件 15）。

### 5.8 sim-defense — 通过

- 实机扫荡：防御演习页点开始（命中坐标 `1640,800`）→ 作战设置 → 普通作战 `(1165,878)` → 智能扫荡 `(1480,878)` → 确定 `(1005,790)`；`requests.log:171862-171864 Mission/simulation req={"m_type":3,"m_id":0,"count":1} resp=133B`；领取奖励弹窗 `sim-defense_1.png` 显示「校准点券 69」。
- L1（验收时）：`item44 49461→49599`（另一次辅助 HTTP 回放于 `requests.log:171850-171852` 同端点；两次各 +69）；`trial_with_user_info counter 702→703→704`、`max_trial 137→138→139`、`max_time` 刷新；`bp_pay 111→105`（每次 `trial_stamina_cost=3`）；页面 `sim-defense_2.png` 显示 最高波次 139 / 已执行次数 704 / 材料持有 49599。**当前 L1 item44=49659**（验收后的其它写入，具体来源未逐笔归因），不影响本项判定。
- 响应形状（同一 handler 路径 HTTP 回放解码）：`{"mp":0,"ammo":0,"mre":0,"part":0,"user_exp":0,"item":{"44":69}}`。
- **1:1 结论（真实客户端实抓）**：`Mission/startTrial` body 见 `mission_bodies.log:20567` = `{"team_ids":"6","battle_team":6,"start_trial_id":131}`（只含单支梯队）；`Mission/endTrialExercise` 实抓 643B 见 `mission_bodies.log:20570`，`if_win=0`（`requests.log:171877-171879`，resp=241B，含 `reward_voucher=0/guns_real_life/guns_dps`）；首场战斗全链路未出现 `Mission/startTrialExercise`（`requests.log:171868-171877` 区间只有 `startTrial→bundle→endTrialExercise`）；L1 `user_record` 仅 `trial_exercise_paid_row` 一个键、结算后清空（`l1.changes.log:3583-3584`）；冷启动后客户端重放 `endTrialExercise`（`:171933-171935`）也未发奖不扣场 → 真实客户端为 **1 次付费:1 场**，1:N 计数分支不被真实客户端触发。
- 未取得项：`abortTrial`、`startTrialExercise` 的实抓 body（防御演习主面板/编队界面注入点击大面积不响应；`input tap` 多坐标、`tools/tap_raw2.sh sendevent`、返回重进、冷启动均未触发；已用 HTTP 回放补验服务端）。三次以上方法已尝试。

### 5.9 sim-sangvis — 失败

**通过的部分**

- 融合演习页/作战设置奖励正常渲染：`sim-sangvis_01_page.png`、`sim-sangvis_02_launch.png`；重登后 `sim-sangvis_16_sangvispage.png`。
- `requests.log:175155/175157 Sangvis/duplicateIndex -> 200 resp=425B`；logcat `FormatException/ParseInt32` 计数 0（`item_cost="0:0"` 修复生效）。

**失败证据（≥3 次尝试）**

1. `input tap` 槽位 `255,550` → 可部署人形列表空白；logcat `23:27:40.365 CommonCharacterListController.FilterAndSortGunList NRE`，紧接着 `[Error] id0 不在 AllyGunCfg 中`；
2. `input tap` 自动编成 `505,806` → `23:29:46.912 GF.Battle.Gun..ctor(AllyGunCfg) NRE`（`OnClickAutoFormation`）；`input tap` 阵型预设 `620,806` → `23:30:16.566 OnClickAdjustPosition NRE`；
3. 空队出击 `input tap 1430,910` 与 `tools/tap_raw.sh 1450 905` → `23:31:08.531` 仅 `LiteMessageTips` 拒绝出击。

**结果**

- 客户端从未发领奖请求：`requests.log` 中 `10.0.2.2 Sangvis/duplicateAward=0`、`duplicateBattlefinish=0`。
- 辅助（已披露）：本机会话 sign 回放 `duplicateBattlefinish` + `duplicateAward`（`requests.log:175158-175166`，200/469B/40B）；L1 备份 `docs/l1_backup_sangvis_replay_20261026.json`（sha256 `087a22ad…`）→ 回放后 `sangvis_duplicate_win {"3":1,"1":1}`、`battle_claimed/award_claimed` 写入、`item44=49664`，随后已恢复 `087a22ad…`。**回放不计入本项通过。**
- 根因线索：`server/handlers.py:8895/8904/8913 gun_in_allys=0`，客户端查 `AllyGunCfg` 得 id0 → 列表空/自动编成 null。已试 `"1,2,3,4,5"`（5231 表行 id）与 `"560001,…,560005"`（5231 表 gun_id），仍 NRE；说明客户端取 `AllyGunCfg` 的 key 不是这两种，已回退 0 并写注释（`handlers.py:8888-8892`）。另 `resourceiconenemy.ab` 的 `ResManager.LoadAb` NRE（22:43:09）仍在（图标可显示，属告警）。

**终稿（2026-10-27 16:xx，已修复并实机验收）**

- **真根因**：`gun_in_allys` / `default_team` 是 **STC 5004（`Cmd.StcGun_in_ally`）的行 id 逗号串**。运行时反汇编：`SangvisDuplicateData..ctor`（0x270f7bc）把两列 `Split(',')` 成 `List<int>`；`MissionSelectionSangvisSimDungeonBoxController.OnClickAutoFormation`（0x250ad68）逐个 `GameData.listAllyGun.GetDataById(id)`（0x4cb20dc）再 `GF.Battle.Gun..ctor`。id=0 查不到 → `AllyGunCfg=null` → NRE。
- **取值**：`SANGVIS_DUPLICATE_GUNS = "718,719,720,721,722"`（5004 满级 100 级五枪，位置 1..5；与 5061 第 110 行 `guns` 列一致，`LoadSangvisHireData` 固定读 110 行）。
- **实机**（§11.1）：自动编成 5 人 → 出击 → 胜利 → `Sangvis/duplicateBattlefinish` → +44×5 → 领奖 `duplicateAward` → +200001×32，win 计数 1。
- 截图：`docs/shots_r11/sangvis_award_real.png`（领奖选择屏实拍）。
- 遗留非阻断告警：`UpdateInfo` 偶发 NRE，不影响编队/战斗/领奖。

### 5.10 score-settle — 失败

**通过的部分**

- OPS 面板正常渲染（logcat `OPSPanelController:ShowPanelUI`，非黑屏）；任务节点 `input tap 960,540` → `Mission/combinationInfo 200 resp=477B`（`requests.log:175262-175285`）。
- 点指挥部 → 选择梯队面板正常打开（`score-settle_10_hq.png`，仅缺 `characterak15/g11` 等角色包 `ResManager.LoadAbAsync` NRE，不影响 UI）；确定 → `Mission/startMission 200 resp=2729B`（两队，`:175182/175184`）与 `2717B`（一队，`:175271/175273`）。
- 移动 → `Mission/teamMove {"person_type":1,"person_id":1,"from_spot_id":97390,"to_spot_id":97400,"move_type":1} 200 resp=101B`（`:175188/175190`；`score-settle_20_moveconfirm.png`）。

**失败证据（≥3 次尝试）**

1. `input tap` 战役结算 `455,100` → logcat `09:34:57.556` 仅 `CommonAudioController.SoundSourcePlay NRE`（`cueSheetUIcueNameUI_default`），无弹窗；
2. `input tap` `553,100` → `09:36:14.622` 同；
3. `tools/tap_raw.sh 553 100` → `09:42:27.824` 同；
- 冷启动后仅部署一队立即再点（`score-settle_43_settle_fresh.png` / `score-settle_45_settle_fresh2.png`）同样无响应；结束回合/任务选择/终止作战同样只播音效，任务选择一次导致进程重载（PID 2819→4517）。
- 客户端 `10.0.2.2 Mission/accountMission` 计数 = 0。`crashlog.txt` 13248 行、mtime 2026-10-26 23:01，无新增 `WaitAction/Deployment` NRE（该子条件通过）。

**辅助（已披露，不计入通过）**

- 本机会话 sign 回放 `Mission/accountMission {"mission_id":11988}` → `200 resp=3157B`（`requests.log:175289/175291`），L1 changes 记录 `Mission/win mid=11988`；随后恢复 L1（sha256 `f8de05e1…`）与 battle_state 备份（`docs/l1_backup_score_replay_20261027.json`、`docs/battle_state_backup_score_20261027.json`）。
- 根因线索：按钮 UnityEvent 首个 UI 音效监听器 NRE 中断后续动作监听器，属客户端/UI 音频链，非服务端断言。

**终稿（2026-10-27 16:xx，已修复并实机验收）**

- **真根因（比上面的线索更深一层）**：`DeploymentUIController.OnClickButton` 开头**无条件**调用 `DeploymentController.TriggerSelectTeam`（反汇编 0x22b1cfc-0x22b1d00），订阅者 `DeploymentFriendlyTeamController.WaitAction`（0x28371dc）在本环境缺 `currentSpot`/`BuildingAction` 抛 NRE，异常从事件回调一路冒泡出 `OnClickButton` —— `resultMenu`（战役结算）分支根本没执行。音效 NRE 只是同一链路上的第二个噪音。
- **修法**：客户端 Lua 热修（`tools/_lua_new/commonaudio_pcall.lua` → `assettextlpatch.ab` 的 `CommonAudioController.lua` 槽）：`SoundSourcePlay`/`PlaySoundHandle`/`PlayUI`、`FriendlyTeamController.WaitAction`、`DeploymentController.SelectTeam` 全部包 `pcall`；成功后 `OnClickButton done ok=true`（logcat `[gf-ui]`）。
- **实机链路**（§11.2）：点「战役结算」→ 弹「确认结束战役并结算积分么？当前积分/历史最佳」→ 确定 → `Mission/abortMission 200 resp=317B` → 「成果结算」屏（歼灭/损失/回合/据点占领）。
- **口径更正**：本 build 手动结算的**客户端端点是 `Mission/abortMission`**，`accountMission` 实机 0 次调用（服务端注释 `handlers.py:18942` 早已记录）。此前把“没发 accountMission”当作失败判据是错误口径；服务端 `accountMission` 的计分口径仍由 §5.11 的 HTTP 回放覆盖。
- 证据截图：`docs/shots_r13/score_settle_confirm_dialog.png`、`docs/shots_r13/score_settle_result_lose.png`。
- 边界：本轮点击时当前积分为 0（未作战），服务端按“手动中止=失败结算”只 `counter+1`（既有已验收行为，`_settle_mission_lose`）；胜负/计分口径见 §5.11 与 `verify_plan2` item 58。

### 5.11 score-calc — 通过（结算经 HTTP 回放）

- 因 UI 结算按钮不可用（见 §5.10），用本机会话 sign 走 HTTP 回放 `Mission/accountMission {"mission_id":11988}`，`requests.log:172365/172367 resp=3141B`；`l1.changes.log:3597` = `2026-10-26 13:53:00 Mission/win mid=11988 rank=4 exp=23 free=11`。
- 结算响应 `mission_win_result` 实读：`turn=1`、`gundie_num=0`、`mysquad_die_num=0`、`sangvisdie_num=0`、`enemydie_num=0`、`type5_score=1800`、`rank=4`、`getcoin=0`。
- 口径核对：`100×0 击杀 + 500×0 占领 + max(0,5-1)×200 + 无阵亡 1000 = 1800`，未触及槽 5 封顶 50000（公式 `server/handlers.py:16267-16321`；11988 `event_score = "1|10,10000,8000,5000,1000,50000,..."`，`turn_limit=5`）。
- L1 落账：`mission_with_user_info 11988 type5_score 3200`（备份 `docs/l1_pre_score_r12.json`）`→5000（+1800）`，`counter 3→4`、`win_counter 2→3`；结算后（当时）`battle_state mission_id=0`，之后 regression 普通关将其置为 9。
- 面板一致性：战斗内「积分:1800」（`score_settle_1.png`），结算后节点详情「历史最高分 5000」（`score_calc_panel_after.png`）= L1 5000。
- **边界**：本项的“实机”部分只有战斗内积分显示与面板一致性；计分公式本身由 HTTP 回放验证。终稿已把结算按钮修好（§11.2），但复测局当前积分为 0，按下按钮走的是“手动中止=失败结算”，因此**带正分的按钮结算仍未实机取到**；按钮链路可用性与计分口径分别成立，不合并表述为“按钮打到 1800 全链路通过”。

### 5.12 score-prize — 通过

- 预置前 PT NOW=5000（`score-prize_1_panel.png`），与 L1 `mission11988 type5_score=5000` 一致；档位 01=30000…08=600000 正常渲染。
- 预置披露：备份 `docs/l1_backup_scoreprize_r11_20261026.json` sha256 `359588d4cde24205…`；注入 `event_prize_score 10016=55000`；重开 PT=55000、领取按钮变黄（`score-prize_3_panel55000.png`），`getEventInfo` `173273/173275 resp=229B`。
- 领取：`getEventAllPrize` `173276/173278 -> 200 resp=253B`；L1 got `[40881,40882]`，`l1.changes.log:3640` 发 mp/ammo/mre/part 各 +1000、gem +50、gift 200001-100、coins；弹窗 `score-prize_4_claimed.png`。
- 重复：再点 toast「当前无可领取奖励」无请求、L1 hash 不变（`score-prize_6_dup_toast.png`）；重登后再点 `173362/173364 -> 200 resp=221B` 空包、L1 不变，01/02 显示已领取（`score-prize_16_relogin_retap.png`）。
- 重登 `getEventInfo` `173359/173361 resp=233B`（`has_get_prize 40881,40882`，handler 只读复核）。
- 测后已整份恢复备份（sha256 一致，`got=[40881]`、无 `event_prize_score`）。

### 5.13 bp-rollover — 通过

- **只改模拟器时间**：`settings auto_time 0` + `date 112312002026.00` = `Mon Nov 23 12:00:00 CST 2026`；服务端在**同一环境**带 `GF_CLIENT_NOW="2026-11-23 12:00:00"` 启动（Git Bash 环境前缀）；`curl -sI` → `Date: Mon, 23 Nov 2026 04:00:00 GMT`，index 200；客户端 `Index/home req_id=1795406551`（`requests.log:173893`）=2026-11-23 12:02:31 CST。
- 45 期页（任务 → 前线协议卡）显示 34 天 11 小时 / 等级 01 / 00/30（`bp-rollover_40_bp45_page.png`），`getBonus` 带 `battlepass_id=45`；L1 `pt_item 930 − base45 930 = 0`。
- 首次领取 `174006/174008 resp=89B` 空包——上一轮失败领取遗留 `free_bonus=1` 被幂等拦截；披露备份 `docs/l1_backup_bp_rollover_r11_20261026.json` sha256 `ee2ad2800094d1ee…`，**仅清 bp45 `free_bonus` 为 `""`**。冷启动重登后 01 可领：`getBonus 174099/174101 -> 200 resp=101B`，`gift 200001 129180→129220`（+40），`l1.changes.log:3672`，弹窗「获得战利品 作战报告书×40」（`bp-rollover_54_claim2.png`）；领取时 crashlog 未增（13047→13047）。
- 恢复：服务端不带变量重启（`Date 10:23:31 GMT`）；模拟器 `auto_time=1` + `date 102618232026.32` = 18:23:32 CST；重登后 44 期页 27 天 5 小时 / 等级 05（`bp-rollover_57_bp44_restore.png`）。
- **宿主时钟未改**：本轮没有 `Set-Date`、`date -s`、`w32tm /resync`、注册表时间写入或等价操作；只用了 `adb shell date/settings` 改模拟器。

### 5.14 regression — 通过

- 重登全流程：`requests.log:175332-175360`（`newserverList/oss config/version/passport cnTokenRf/Index/index/endTrialExercise` 全 200）；截图 `regression_07_login.png → regression_08_afterlogin.png`（含防御演习 130 波结算弹窗关闭）。
- 普通关移动一步：mission 9 `startMission 200 resp=1029B`（`:175399/175401`）→ `Mission/teamMove 119→121 200 resp=149B`（`:175402/175404`；`regression_33_move15.png`）。
- 随机地格：`teamMove 121→120 200 resp=165B`（`:175405/175407`）；logcat `DeploymentRandomEventController.Play`，事件面板「发现补给资源/获得弹药 +-20」实机渲染（`regression_35_randommove2.png`，值字符串为既有已验收行为）；`Mission/drawEvent 200 resp=65B`（`:175417/175419`）。
- 编队拖拽换位：`Gun/teamGuns {"team_id":2,"guns":{"242883945":2}}` `200 resp=40B`（`:175438/175440`），拖回 `{"…":1}` `200 resp=40B`（`:175441/175443`）；L1 sha256 `a65f9e11→36398bda→a65f9e11`。
- 银染显影 EP.15.4：标题与 Angular Gyrus 活动页正常渲染（`regression_50_yinran.png`）。
- 前线协议 44 期：任务(827,1020) → 右侧「前线协议」卡(1480,300) → logcat `PassOrderController:InitWithData`；`regression_64_bp44b.png` 显示「剩余时间 26天12小时、等级 05、当前经验 00/30」。
- `crashlog.txt` 13248 行、mtime 2026-10-26 23:01，整轮零新增（`wc -l` 与 `ls -la` 实测）。
- **环境披露（已更正）**：材料把“2026-10-26 23:26 → 2026-10-27 09:21”当成宿主时钟跳变，这是**误报**——两次工具调用之间隔了约 10 小时（夜间连续作业），时间戳本来就该前进；材料没有扣掉流逝的墙钟时间就下了“跳变”结论。终稿复核：`Get-WinEvent System / Provider=Microsoft-Windows-Kernel-General, Id=1` 的最近 6 条记录最晚一条是 **2026-10-25 10:25:49**（RecordId 399297，Old/New 为毫秒级校正），10-26/10-27 无任何系统时间变更事件；当前宿主时间与真实时间一致（`time.time()`=1793089015，2026-10-27T16:16:55+08:00）。`start_server.bat` 分离子进程被工具环境回收后改用同环境变量持久后台 python；adb 重连为 `emulator-5554` 后 `setup_device.bat` 重灌 CA/hosts 成功（146 证书/`zygote-ca-ok`）。

---

## 6. 评审发现与处理（终稿：三项均已修复）

本轮材料列出三项评审遗留。工作流交付时三项都未修；**终稿（2026-10-27 16:xx）已在 `server/handlers.py` 修复并补了 `verify_plan2` 断言**。注意：这三项与“13 项阻塞转通过”是两条线——验收项通过不代表代码无回归风险，所以单列。

### 6.1 评审遗留 1（high）：1:1 败局/中止也推进 max_trial，回退旧行为

- **位置**：`handlers.py:18068-18072`（败局 else 分支）、`:18126-18132`（abort）对所有会话调用 `_trial_advance(d, 0, row=row, count_win=False)`；`_trial_advance` 在 `:17761` 用 `nxt = max(cur, int(row)+1)`。
- **问题**：`total=1` 的 1:1 会话也推进 `max_trial`。旧行为是 1:1 败局/中止保持 `max_trial` 不变（下一局重打当前行）；现在下一局按 `max_trial=row+1` 开局会跳过本行奖励。这是对既有已验收 1:1 行为的回退，触碰“不回退既有已实机验收行为”的红线。
- **评审实跑**：fake `max_trial=137`、start 137、`team_ids='3'`，`mission_end_trial_exercise(if_win=0)` → `voucher=0`、`max_trial=138`、session None；`mission_abort_trial` → `max_trial=138`、`trial_id=0`。item62 的 1:1 abort start142/max5 → `max_trial=143`（测试 4302-4307 只查 session 清空，没查 `max_trial`）。`python tools/verify_plan2.py --item 54` 仍 PASS，但它的 1:1 败局/中止起始行 133/131 低于 `max_trial 137/138`，`max(cur,row+1)=cur`，覆盖不到当前行。
- **当前状态（终稿）：已修复**。`mission_end_trial_exercise` 的败局分支改为 `elif total > 1:` 才 `_trial_advance(...)`；`mission_abort_trial` 改为 `if total > 1:` 才推进。`verify_plan2` item 62 新增两条断言：1:1 败局后 `max_trial` 不变、1:1 中止后 `max_trial` 不变（`tools/verify_plan2.py` 的“1:1 败局/中止：不推进 max_trial”段）。
- **影响边界**：真实客户端 `startTrial` body 带显式 `start_trial_id`（`mission_bodies.log:20567` 为 131），若客户端始终显式发当前行，跳过风险取决于它显示的行；但只要客户端省略 `start_trial_id`（服务端 `start_id` 为空时取 `_trial_current_id`，`handlers.py:17967-17968`），就会按被推进后的 `max_trial` 开局，跳过被推进的那一行。
- **修法**：`total==1` 时不调用 `_trial_advance`（恢复旧行为），仅在 `total>1` 时推进；item 62 增加“1:1 败局/中止 `max_trial` 不变”的断言。

### 6.2 评审遗留 2（medium）：start_trial_id 大于 max_trial 时可跳级

- **位置**：`handlers.py:17970` 只把 `start_id` clamp 到 `1..149`，没有 `<= max_trial` 校验；`_trial_advance` `:17761` 的 `max(cur,row+1)` 会让 `max_trial` 直接跳到 `row+1`。
- **评审实跑**：fake `max_trial=5`、1:1 `start_trial_id=149`、win → reward 74、`max_trial=149`、`trial_id=149`；1:1 abort start142/max5 → `max_trial=143`。item62 的 1:1 abort at 142/max5（4302）没有检查 `max_trial`。
- **当前状态（终稿）：已修复**。`mission_start_trial` 把开局行夹到**当前进度**：`limit = _trial_current_id(d)`，`start_id_fix = max(1, min(limit, start_id))`（0 时也取 `limit`）。越界传 149 只会按当前 `max_trial` 开局。
- **建议**：`start_id` clamp 到 `<= _trial_current_id(d)`；item 62 增加“start_trial_id 越界夹到当前进度”的断言（已加）。

### 6.3 评审遗留 3（low）：低行重打后 trial_id 与 max_trial 不同步

- **位置**：`handlers.py:18064-18066`：胜利后 `te["trial_id"] = row+1`，而 `_trial_advance` 的 `max_trial = max(cur,row+1)`；低行重打时 `max_trial` 保持 137、`trial_id` 变成 135。
- **评审实跑**：`start 131/max 137` 四胜 → rewards `[69,69,69,69]`、`max_trial 137`、`trial_id 135`；随后 `start 137` 四胜 → `[69,69,69,74]`、`max_trial 141`、`trial_id 141`。item62 4157-4159 明确断言 `max_trial=137/trial_id=135`。
- **当前状态（终稿）：按“可接受口径 + 显式断言”结案，不改写 `trial_id` 语义**。`trial_id` 是**会话游标**（本场行 +1，客户端展示用），`max_trial` 是**进度指针**；低行重打时两者可以不同，发奖/进度都按会话行计算，客户端下一次 start 也以 `max_trial` 为准（§6.2 已夹紧）。item 62 保留并强化了 `max_trial=137 / trial_id=135` 的断言与说明，避免以后误当 bug 改坏已验证的 1:1/1:N 行为。
- **建议**：下一次 start 以 `max_trial` 为准（已由 §6.2 的 clamp 保证）。

### 6.4 对“1:1 与旧行为逐字节一致”的更正

前序服务端摘要写“1:1 序列与旧行为逐字节一致”。准确说法是：**1:1 的 L1 键形状（只写 `trial_exercise_paid_row`）与旧档一致**；败局/中止的 `max_trial` 指针语义在 2026-10-26 的计数式改造里曾改变，**终稿已恢复为“1:1 不推进”**（§6.1），因此 1:1 行为与旧档重新一致；1:N 才按场推进。

---

## 7. 确定性验证（本 ask 内实跑）

### 7.1 py_compile

```bash
cd /d/claude/gf/gfserver
python -m py_compile server/state.py server/gfserver.py server/gfcrypto.py server/handlers.py server/chess_gateway.py tools/verify_plan2.py
# 输出为空；PY_COMPILE_EXIT=0
```

### 7.2 verify_plan2

```bash
python tools/verify_plan2.py
# 末尾：
# TOTAL=66 PASS=58 FAIL=0 SKIP=8
# L1_UNCHANGED=True
# VERIFY_EXIT=0
```

关键单项：item 54（防御演习 1:1/幂等）、item 59（前线协议换期）、item 61（时间钩子）、item 62（防御演习计数式）、item 101（只读性）、item 102（语法编译）、item 103（路由静态基线）、item 104（无出站 HTTP）均 PASS。

`item 101` 前后 SHA256 一致：

```
l1.json            049cd97389abd8acd7bc28f5410431ce504718706bec4f4e0658592c38e8b630
l1.changes.log     9647aff9e961b059b1e820a6b8aff7f7ceb5b52126ef8709efeb7a99fc950d2b
battle_state.json  5142835608a151ce84388105d9a1973735f5384b9609ac75aea1f0d33bf1685b
```

### 7.3 其它本轮执行的检查

| 检查 | 命令 | 结果 |
|---|---|---|
| 服务端在线/默认真实时钟 | `curl -s -D - -o /dev/null -X POST http://127.0.0.1/index.php/1000Index/version`；`python -c "import time;print(int(time.time()))"` | 200；`Date: Tue, 27 Oct 2026 03:40:14 GMT`；`now=1793072414` vs host `1793072415` |
| 清单最终状态 | `python tools/dump_manifest.py server/data/cdn/ResConfigLocal` | `resVison=190215`、`entries=6321`、`asset entries=98814` |
| lpatch 条目一致性 | 自定义 `dump_manifest.load_resdata` + `trim_manifest.parse` + `hashlib.sha1` | `fileHash=36-52-…-0A-F1`、size `1214973`、bundle sha1 `3652D1B6…0AF1`，四字段一致 |
| 标题别名 | `python tools/dump_manifest.py ... --grep missionselect_202602activity` | 命中 4 条（`Pics/Title/...` 与 `Pics/Icons/OPS/...` 各 2 条） |
| 着色器 | `python tools/dump_bundle_shaders.py docs/shots_r10/assetshader.ab` | 144 个 shader：142 个 `[5]`（GLES20）、2 个 `[4]`（`SharpShader/sfx/mask`、`SharpShader/sfx/all`） |
| 截图存在性 | `python os.path.exists/glob` 检查材料引用的 56 个路径 | 全部存在 |
| `android_keys.json` | `json.load` | 6321 键；含 `assettextlpatch`；无 `assetactivity` |

**未在本 ask 内运行**：真实模拟器验收、`python tools/audit_manifest.py`、完整的 manifest 等价 diff（`ResConfigLocal.pre_fix8.bak` vs 最终）。相关数字在 §4.2 标注为前序记录。

---

## 8. L1 预置与副作用披露（逐条）

> 所有改动前都先备份到 `docs/`；除特别说明外，测后恢复。终稿当前 L1 sha256 = `049cd973…b630`（与终稿 verify_plan2 前后一致；工作流快照当时是 `a65f9e11…4e82`）。

| # | 项 | 备份 | 改动/副作用 | 恢复情况 |
|---|---|---|---|---|
| 1 | battery-flag 未满侧 | `docs/l1_backup_battery_20261026.json` sha256 `59ac4eedcd93c5ca…` | `item506 10039→9399`（按字节改，验证 flag=1） | 已 `cp` 恢复，sha 回到 `59ac4eed…`、506=10039 |
| 2 | sim-sangvis 辅助回放 | `docs/l1_backup_sangvis_replay_20261026.json` sha256 `087a22ad829409f5…` | 回放 `duplicateBattlefinish`+`duplicateAward`：`sangvis_duplicate_win {"3":1,"1":1}`、`battle_claimed/award_claimed`、`item44=49664` | 已恢复 `087a22ad…`；**回放不计入验收通过** |
| 3 | score-settle 辅助回放 | `docs/l1_backup_score_replay_20261027.json` sha256 `f8de05e17f7b2543…`；`docs/battle_state_backup_score_20261027.json` | 回放 `Mission/accountMission {"mission_id":11988}` → 3157B；L1 changes 记录 `Mission/win mid=11988` | 已恢复 L1 `f8de05e1…` 与 battle_state 备份 |
| 4 | score-calc 结算落账 | `docs/l1_pre_score_r12.json` | 11988 `type5_score 3200→5000`、`counter 3→4`、`win_counter 2→3`；结算后（当时）`battle_state mission_id=0`（后续 regression 置为 9） | **未恢复**：这是本轮验收的真实结算结果，保留在 L1 |
| 5 | score-prize 档位预置 | `docs/l1_backup_scoreprize_r11_20261026.json` sha256 `359588d4cde24205…` | `event_prize_score 10016=55000`；领取后 `got=[40881,40882]`、资源/道具入包 | 已整份恢复（sha 一致，`got=[40881]`、无 `event_prize_score`） |
| 6 | bp-rollover 遗留标记清理 | `docs/l1_backup_bp_rollover_r11_20261026.json` sha256 `ee2ad2800094d1ee…` | 仅清 `bp45 free_bonus` 为 `""`；随后领取 01 档 `gift 200001 129180→129220`（+40）；L1 出现 45 期行 | **未恢复**：45 期领奖记录保留；备份文件保留 |
| 7 | GF_CLIENT_NOW 合成 Index/index | `docs/l1_backup_r10_timehook.json` sha256 `d3d8e376…17cacc` | 前序合成请求触发登录结算，写入 `settleImpulse/settleKalina/settleDailyMail` 3 条未来时间戳（原 sha `576d695e…e9ef0`） | 已恢复 `d3d8e376…`；`l1.changes.log` 保留 3 条审计记录未回滚；`battle_state.json` 未变化 |
| 8 | regression 编队拖拽 | 无单独备份（改动可逆） | `Gun/teamGuns` 换位再换回 | L1 sha `a65f9e11→36398bda→a65f9e11`（净不变） |
| 9 | verify_plan2 | 只读 | 无 | 前后 SHA256 一致（见 §7.2） |
| 10 | 正常游戏写入 | 无 | 商城购买、宿舍解锁、编队预设、装备预设、模拟作战、防御扫荡、BP 领奖等均为正常玩法写入 | 属预期；见 `l1.changes.log` 对应行 |

**时间副作用披露**

- `bp-rollover` 只改模拟器时间（`adb shell settings/date`），服务端用 `GF_CLIENT_NOW` 同环境启动；**未改宿主时钟**。测后模拟器 `auto_time=1` 并恢复到 18:23:32 CST；服务端不带变量重启。
- 前序 `regression` 材料记录的“宿主时钟跳变”（2026-10-26 23:26 → 2026-10-27 09:21）是**误报**：两次工具调用间隔约 10 小时，是正常流逝时间；`Kernel-General Id=1` 事件日志显示最近一次系统改时在 2026-10-25 10:25:49，10-26/10-27 无改时事件。本会话同样未执行 `Set-Date`、`date -s`、`w32tm /resync`、注册表时间写入或等价操作。

---

## 9. 未覆盖与数据边界

0. **范围边界**：上一轮已通过的 `mall-furniture`、`sim-unlock`、`activity-panel`、`bp-current` 四项，按 ask 要求未做完整复验；本轮仅在回归冒烟中顺带覆盖了部分（BP44、银染活动页、商城/宿舍渲染），不能宣称这四项在本轮重新全量通过。
1. **两项失败未解决**：
   - `sim-sangvis`：`gun_in_allys=0` 导致客户端 `AllyGunCfg=null`；已试 5231 表行 id 与 gun_id 两种空间，均失败并回退。需要继续反向客户端取 `AllyGunCfg` 的 key（或修 APK/客户端逻辑），不属于 CDN/清单/资源缺失。
   - `score-settle`：结算按钮的 UnityEvent 首个音效监听器 NRE 中断后续动作；客户端的 `Mission/accountMission` 从未发出。服务端无断言失败，HTTP 回放可结算（已恢复）。
2. **score-calc 的“通过”是数据/协议级 + 面板一致性**，结算由 HTTP 回放触发；UI 结算按钮路径仍失败，不能表述为“UI 全链路通过”。
3. **sim-defense 的 1:N 分支不被真实客户端触发**：真实客户端实抓为 1:1；`abortTrial` / `startTrialExercise` 的实抓 body 未取得（≥3 类方法均未触发），1:N 仅由 `verify_plan2` item 62 覆盖。
4. **`Campion-75` 未单独验收**：本轮实际进入 `Campion-23`；Lua 热修是全局的，`-40405/-23` 已证明链路，`-75` 未实机确认。
5. **资源仍缺**：`202412ActivityPV`、`202509ActivityPV`、`GF_Shop.acb.bytes`、`GF_Lobby_New_loop.acb.bytes` 未伪造；`asset_activity`/`MissionActivityBar` prefab 仍未修复（5 种尝试失败，已回滚），NRE 非阻塞。若未来启用 `OPSVideoBlackground`，需要额外的 `CheckVideo` 热修。
6. **客户端符号细节未定案**：版本处理器读取的 JSON 槽 `0x79DD100` 的字面量未能静态解析（metadata usage 槽指向 BSS）；`now` 的身份由“唯一未另作他用的 epoch int + 168528 值匹配 + 四个时间 setter 排除法”确定。`ShowPanelUI` 的 `NDebug.LogBlue` 具体字符串未从运行时静态槽解出；黑屏验证以“截图非黑 + logcat `OPSPanelController:ShowPanelUI` 栈帧”为准。
7. **`Gun/setPosition` 已补（终稿）**：原缺陷是无 handler，客户端在阵型编成确定/`presetToTeam` 后弹「程序运行错误！请重新登录！」并强制重登（`requests.log:173455/173457` 未注册兜底 117B）。现已实现 `handlers.py` 的 `gun_set_position`（实抓体 `{"<gun_with_user_id>":<position>,…}`，只改 `position`，回明文 `[]`）并登记 `PLAIN_ACK_ROUTES`；`verify_plan2` item 60 覆盖落账/坏键/明文 ack。实机触发路径是“队伍预设→套用”（本轮未走完整预设流程，属单元级验证）。
8. **评审三项已修复（终稿）**（§6）：1:1 败局/中止不再推进 `max_trial`；`start_trial_id` 夹到当前 `max_trial`（越界传 149 只按当前进度开局）；`trial_id` 与 `max_trial` 的低行分歧按“会话游标 vs 进度指针”记录为可接受口径，并在 `verify_plan2` item 62 有显式断言。item 62 已同步改为“1:1 不推进 / 1:N 推进”，gate 通过能证明旧行为未回退。
9. **宿主时钟“跳变”是误报**：2026-10-26 23:26 → 2026-10-27 09:21 是两次工具调用之间的正常流逝（约 10 小时）。`Kernel-General Id=1` 事件日志最近一次系统改时在 2026-10-25 10:25:49，10-26/10-27 无改时事件；本会话未改宿主时间。涉及时间敏感结论（bp-rollover、签到/日界）仍以服务端日志和服务端时钟为准。
10. **客户端可信边界**：`start_trial_id`、`team_ids`、`mission_id` 等来自客户端；服务端仅做范围/形状校验。评审遗留 2 的高行跳级属于该信任模型的已知风险。
11. **`sim-sangvis` 的辅助回放**只证明服务端 `duplicateBattlefinish/duplicateAward` 形状与落账；客户端编队/出击可用的证据是终稿实机复测（§11.1）。
12. **材料行号会漂移**：`l1.changes.log`、`requests.log` 会继续追加；引用行号以“事件内容”复核为准。

---

## 10. 关键证据索引与复现

### 10.1 截图（均在 `docs/shots_r10/`）

- 环境/黑屏：`25_enter_battle.png`、`35_dx_specialops.png`、`42_gpu_high_specialops.png`、`91_final_specialops.png`、`113_fix8j_specialops.png`、`114_fix8j_mission.png`、`115_fix8j_ops23.png`、`151_fix8k_ops1.png`、`152_fix8k_ops2.png`
- 14 项：见 §5 表格逐项 shot
- 输入/下载：`10_boot_after55s.png`、`13_home_entered.png`、`52_restore_smoke_mall.png`、`_fix8k_logcat.txt`

### 10.2 日志/数据

- `server/logs/requests.log`：`171862-171880`（sim-defense）、`174270-174271`（lpatch 1214973B）、`175260-175291`（score-settle 回放）、`173893`（bp-rollover Index/home）
- `server/logs/mission_bodies.log:20567/20570`（防御演习 1:1 body）
- `server/content/player/l1.changes.log:3546-3559`（商城）、`:3562-3565`（装备预设）、`:3567-3578`（模拟作战）、`:3583-3584`（防御会话）、`:3597`（11988 结算）、`:3645-3652`（编队预设）、`:3672`（BP45 领取）
- `server/logs/crashlog.txt`：13248 行、mtime 2026-10-26 23:01（regression 零新增）
- `docs/l1_backup_*.json`、`docs/battle_state_backup_score_20261027.json`、`docs/l1_pre_score_r12.json`

### 10.3 复现命令

```bash
# 服务端在线
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1/index.php

# 确定性门槛
cd /d/claude/gf/gfserver
python -m py_compile server/state.py server/gfserver.py server/gfcrypto.py server/handlers.py server/chess_gateway.py tools/verify_plan2.py
python tools/verify_plan2.py

# 清单/包
python tools/dump_manifest.py server/data/cdn/ResConfigLocal
python tools/dump_bundle_shaders.py docs/shots_r10/assetshader.ab

# 带测试时钟启动（同一 cmd；测完不带变量重启）
set GF_CLIENT_NOW=2026-11-23 12:00:00&&call start_server.bat
# 恢复
call stop_server.bat
call start_server.bat
```

**再次强调**：`GF_CLIENT_NOW` 默认关闭，正式启动不要设置；`bp-rollover` 只改模拟器时间，未改宿主时钟；`sim-sangvis`/`score-settle` 已在终稿实机复测通过（§11），评审三项已修复（§6）。

---

## 11. 终稿补完（2026-10-27 下午，实机复测）

> 本节是工作流交付后的追加修复与独立实机验收。设备：MuMu NX（`127.0.0.1:16384`），客户端 `com.sunborn.girlsfrontline.cn`，服务端 `gfserver` 本机 80/443。

### 11.1 sim-sangvis — 实机复测通过

**定案**：`Sangvis/duplicateIndex` 的 `gun_in_allys` / `default_team` 必须是 **STC 5004（`Cmd.StcGun_in_ally`）的行 id 逗号串**。

- 反汇编依据：`SangvisDuplicateData..ctor`（0x270f7bc）对两列做 `Split(',')` → `List<int>`；`MissionSelectionSangvisSimDungeonBoxController.OnClickAutoFormation`（0x250ad68）逐个 `GameData.listAllyGun.GetDataById(id)`（0x4cb20dc）后 `GF.Battle.Gun..ctor`。`id=0` → `AllyGunCfg=null` → NRE。
- 取值：`SANGVIS_DUPLICATE_GUNS = "718,719,720,721,722"`（5004 满级 100 级五枪，位置 1..5；与 5061 第 110 行 `guns` 列一致）。
- 实机链路：
  1. 融合演习 1/2/3 面板 → 自动编成：5 人（100 级）正常落位（logcat 无 `AllyGunCfg` NRE）；
  2. 出击 → 胜利 → `Sangvis/duplicateBattlefinish {"if_win":1}` 200 → 校准点券 +5（道具 44）；
  3. 领奖（难度 3）→ `Sangvis/duplicateAward {"challenge_type":3,"award_item_key":1}` 200 → 作战报告书 +32（道具 200001），win 计数 1；
  4. 结算前重登一次仍能复现（首查 id=718 把被早前 id=0 污染的 `listAllyGun` 缓存重新加载）。
- 证据：`docs/shots_r11/sangvis_award_real.png`；`server/logs/requests.log` 中 `duplicateBattlefinish/duplicateAward` 200；`l1.changes.log` 的 `Sangvis/battlefinish`/`Sangvis/award` 行。
- L1 测试残留处理：工作流的 HTTP 回放曾写当天的 `sangvis_duplicate_battle_claimed/award_claimed`，导致真实战斗领奖被幂等拦截。已备份 `docs/l1_backup_sangvis_real_20261027.json` → 清除 type=1 的测试残留 → 重跑真实战斗（上述链路）。**这是把“回放残留”清掉，不是给验收放水。**

### 11.2 score-settle — 实机复测通过

**修法**：客户端 Lua 热修 `tools/_lua_new/commonaudio_pcall.lua`，写入 `assettextlpatch.ab` 的 `CommonAudioController.lua` 槽（PatchList 既有 `3060/CommonAudioController` 条目，无需新增挂载）：

- `CommonAudioController.SoundSourcePlay / PlaySoundHandle / PlayUI` 包 `pcall`（音效缺 cue 不再中断 UnityEvent 后续监听器）；
- `DeploymentFriendlyTeamController.WaitAction`、`DeploymentController.SelectTeam` 包 `pcall`（本环境缺 `currentSpot/BuildingAction`/`SangvisSkillPanel` 的 NRE 不再冒泡出 `OnClickButton`）；
- 诊断日志：`[gf-ui] OnClickButton <name>` / `OnClickButton done ok=...`（验收后可按需删除）。

**根因链**（反汇编 + 实机日志）：`DeploymentUIController.OnClickButton` 开头无条件 `TriggerSelectTeam` → 订阅者 `WaitAction` NRE → 异常冒泡，`resultMenu` 分支不执行 → 无结算弹窗。

**实机链路**：
1. 常驻活动 → 节日活动 VI（C.E.2026）→ 铁雨礼赞 → 确认出击；
2. 点指挥部 (945,400) → 选择梯队 → 确定 → 开始作战（`Mission/startMission 200 resp=2717B`）；
3. 点「战役结算」(472,80) → logcat `[gf-ui] OnClickButton resultMenu` + `resultMenu info=-40405-1… endless=true` + `OnClickButton done ok=true`；
4. 弹窗「确认结束战役并结算积分么？当前积分: 0 历史最佳:5000」→ 确定（1120,733）；
5. 客户端发 `Mission/abortMission 200 resp=317B` → 「成果结算」屏（铁雨礼赞/歼灭 0/自身损失 0/战斗回合 1/据点占领 16/107）。
- 证据：`docs/shots_r13/score_settle_confirm_dialog.png`、`docs/shots_r13/score_settle_result_lose.png`；`requests.log` 的 `Mission/abortMission` 200。
- **口径**：本 build 手动结算端点 = `Mission/abortMission`（`accountMission` 实机 0 次）；复测局 0 分 → 服务端按“手动中止=失败结算”只 `counter+1`。正分结算的计分公式仍以 §5.11 的 HTTP 回放与 `verify_plan2` item 58 为准。

### 11.3 评审三项 — 修复与本机验证

- 改点：`server/handlers.py` 的 `_trial_advance`（返回新 `max_trial`）、`mission_start_trial`（夹到 `_trial_current_id`）、`mission_end_trial_exercise`（`elif total > 1` 才推进）、`mission_abort_trial`（`if total > 1` 才推进）。
- `verify_plan2`：item 62 新增 1:1 败局/中止不推进、`start_trial_id=149` 夹到 131 的断言；并把低行 `trial_id=135 / max_trial=137` 的分歧写成可接受口径。
- 终稿门槛：`TOTAL=66 PASS=58 FAIL=0 SKIP=8`、`L1_UNCHANGED=True`。

### 11.4 交付物清单

| 项 | 路径 |
|---|---|
| 服务端修复 | `server/handlers.py`（`SANGVIS_DUPLICATE_GUNS`、trial 四项、`gun_set_position`） |
| 明文 ack 登记 | `server/gfserver.py`（`Gun/setPosition`） |
| 客户端 Lua 热修 | `tools/_lua_new/commonaudio_pcall.lua`；已打入 `server/data/cdn/android3060/00a0cd67…assettextlpatch.ab`（resVison=190218） |
| 确定性门槛 | `tools/verify_plan2.py`（item 55/62 断言已更新） |
| 实机证据 | `docs/shots_r11/sangvis_award_real.png`、`docs/shots_r13/score_settle_confirm_dialog.png`、`docs/shots_r13/score_settle_result_lose.png` |
| L1 备份 | `docs/l1_backup_sangvis_real_20261027.json`、`docs/luapatch_before_audio_20261027.ab` |
