# gfserver —— 原安卓客户端 + 本地移植

> **目标**：让停服前的国服手机客户端**原封不动**地连上我们自建的服务器，在手机上以
> **官方原版的触屏 UI/交互/手感**玩《少女前线》。**客户端不重写**——只打补丁；
> 工程大头在服务端。这是 2026-09-30 调研后用户拍板的主攻路线。

## 一键启动（日常只用这两步）

1. **先开模拟器**（MuMu，adb `127.0.0.1:16384`）。
2. **双击 `start_server.bat`**。它会：起服务端（`GF_MANIFEST=ResConfigLocal` + `GF_DAILY=1`）→ 等 80 端口监听 → 自动调用 `device_prep.bat` 装好 hosts / CA / 占位视频 → 汇报 pid。

其他：

- `stop_server.bat`：杀掉 80/443 的监听进程（连同其 python 父进程），并等端口真正释放，可以立刻再启动。
- `setup_device.bat`：等价于 `device_prep.bat --force`，只在想强制重装时手动用。
- **模拟器每次重启都会丢 CA**（它挂载在 zygote 命名空间的 tmpfs 里），表现就是「获取服务器列表失败」。`start_server.bat` 已经自动处理；若手动起服，必须自己跑一次 `device_prep.bat`。
- 端口被占用时 `start_server.bat` 会拒绝启动并提示先跑 `stop_server.bat`（两个实例会抢写 `l1.json`）。

## 为什么是这条路

杀戮尖塔/小丑牌的手机版"还原得好、交互棒"，机理只有一个：**跑的是原游戏的完整代码，
人只重做了输入/呈现层**。对少前，"原代码"现成就有——停服前的国服手机客户端（`apk_cn\`），
它生来就是触屏 UI。参照案例：Dragalia Lost → **Dawnshard**（社区服务端模拟器 +
Dragalipatch 补丁器改原包重定向流量，原版客户端复活，公开在 GitHub）。

## 地基（全部现成，位于 ..\gfport\）

| 资产 | 位置 | 状态 |
|---|---|---|
| 登录链/网关协议 | `gfport\port\out\M3_report.md` | 实测复现过 |
| outdatacode 信封（密钥=会话 sign） | `gfport\port\out\M4_report.md` | **已破**，与画面逐项一致 |
| STC 静态表 38.5 万行 + CDN 公式 | `gfport\port\unity\GFPort\Assets\Resources\gfdata\stc_*.txt` | **全解**（M9，管线活着） |
| 抓包原始文件 | `gfport\recon\captures\` | 三代 pcap/etl，92 个密文载荷 |
| 手机端 metadata/类型表 | `gfport\port\meta\`、`port\out\M1*` | 已解 90%+ |
| 原客户端 | `apk_cn\`（本目录） | 停服前国服手机客户端解包 |
| 社区参照 | hoxy（GFL1 协议代理）、MaaGF1、Dawnshard | 公开可查 |

## 里程碑

| # | 里程碑 | 内容 | 验收 |
|---|---|---|---|
| M0 | 客户端体检 | APK/so 清单、登录入口（MicaSDK）、热更闸门、**反作弊残件（易盾/Tersus）定位** | 一页清单 |
| M1 | 补丁器 | 地址重定向（本地 VPN/代理式优先，不改包）+ 版本闸门应答"已最新" | 客户端能起到登录页 |
| M2 | 服务端最小闭环 | SDK 登录 → 服务器列表 → Index/index（outdatacode 信封）→ 主界面 | ✅ **已完成**（2026-10-01，见 docs/M2_final.md；队列协议/固定密钥信封/L1 可改全部定案） |
| M3 | 面板数据化 + 资源层探明 | 19 个业务接口 handler（L1 + 51 张静态表驱动）、crashlog 全量落盘、资源清单闸门定案 | ✅ **已完成**（2026-10-01，见 docs/M3_final.md；登录链干净、面板数据可改） |
| M4 | 资源追新 + 写操作接口 | PC→Android bundle 批量重打包 + 清单裁剪；finish/start 类端点 | 🟢 **主体完成**（2026-10-01，见 docs/M4_final.md：重打包 5,840 包/7.05GB 全通、SHA-1 校验机制定案、清单裁剪字节级自校验、Automission/developGun/establish_finish 落地；后勤/抽卡/商城/邮件/领奖端点待补） |
| M5 | 玩法闭环 + 交付打包 | 遗留写端点（后勤/训练/装备/邮件/自律）+ 战斗主线/旁支；原版 APK + 服务端 + 设备配置打包 | 🟢 **交付侧已可打包**（2026-10-02，见 docs/M5_progress.md）：资源路线定案（全清单+客户端自下载 5.6GB）、装备制造三端点实机闭环、技能训练实机闭环、一键起停服脚本 + 冷启动演练通过；**战斗（Phase B）进行中**：schema 侦察见 docs/M5_battle_schema.md |

## 风险登记

| 风险 | 应对 |
|---|---|
| 反作弊客户端侧硬校验（**M1 第一颗雷**） | 先探后投：M1 阶段就真机实测，不行再评估脱钩成本 |
| 内容停在 APK 冻结版本 | M5 重打包可追新；PC 端全量内容在本地（`gfport\play` 同机客户端） |
| 法律灰区 | **仅限本机研究用途**；不分发改包、不公开服务端 |
| 账号 | 本地移植的号 ≠ 官方号（官方进度在 PC 继承版）；不碰官方服务器 |

## 约定（沿用全仓库）

- 凭据只从环境变量/密钥服务读，源码不落字面量；出网仅 http/https、host 白名单、拒私网/环回。
- 结论与坑随时写进本目录文档；里程碑完成即停下汇报。

## 存档打包 exe（`打包存档.exe`）—— **已废弃**

> **已废弃，不再维护。** 唯一导出入口是下面的 **`GF存档导出.exe`**（`tools/official_entry.py`）。
> `打包存档.exe`（`tools/pack_exe_entry.py` + `savepack/auto.py`）只打本机 `server/` 目录，
> 不经过 `sanitize_for_export`，导出的包会带本机存档的进度与实例 id —— 不要再拿它出包。
> 本节仅作历史记录保留。

放本地移植根目录双击即用，把 `server/` 里的用户数据打成 `save-<uid>-<yyyymmdd>.gfsave.zip`，
目标机器不需要装 Python。源码形态仍可用 `cd tools && python -m savepack.auto`。

重建（在 `tools/` 下）：

```
python -m PyInstaller --onefile --console --name GFSavePack --paths . ^
  --exclude-module tkinter --exclude-module unittest ^
  --exclude-module pydoc --exclude-module email ^
  pack_exe_entry.py
```

产物 `dist/GFSavePack.exe`，改名 `打包存档.exe` 放根目录即可（约 9.3 MB）。

两个必须注意的点：

- 入口 `tools/pack_exe_entry.py` 要调 `SetConsoleOutputCP(65001)`，否则中文在 cp936 控制台是乱码；
  结尾 `input()` 停住，否则双击后窗口一闪就关。
- `savepack/auto.py` 的 `project_root()` 必须区分 frozen：onefile 的 `__file__` 指向
  `%TEMP%\_MEIxxxx` 临时解压目录，只有 `sys.executable` 才是 exe 的真实位置。

## 官方账号导出 exe（`GF存档导出.exe`）

把 Steam 账号的当前进度导成本地移植可导入的 gfsave.zip。**不需要旁边有本地移植目录**，可以单独发给别人。

链路（除最后一步截获外全部实测过）：

```
pktmon 抓登录流量 → pcapng 里取 Index/getUidPC 表单（first_getuidpc_form）
→ 改 req_id 重放（openid/sid/ticket → uid/sign，yundoudou 解）
→ Index/index（uid + outdatacode，sign 解）→ 补本地移植专有 34 键（空态模板打底）→
  官方补充接口同名直搬 → 本地推算 → sanitize → normalize → validate → 打包
```

凭据来源：网关是**明文 HTTP**。用 Windows 自带的 `pktmon` 抓「登录那一段」的流量，
`pktmon etl2pcap` 转 pcapng 后解析。

完整链路：

```
pktmon 抓登录流量（filter 只留网关 IP:80，实测约 18 KB）
→ pcapng 读取（SHB 字节序 / IDB linktype / EPB / SPB / 坏块重同步）
→ 按 TCP 4 元组重组字节流（seq 排序 + 重叠去重）
→ 在流里找 HTTP/1.x 消息（容忍跨段、容忍流从中间开始）
→ 取 Index/getUidPC 的**响应**，yundoudou 解出 uid/sign
→ 自己构造 Index/index 请求拉 83 键（失败则退回抓包里客户端自己收到的那份）
→ 好友列表单独取 Friend/list（抓包里有就白拿，没有就用 sign 补拉一次）→ data/friends.json
→ 补本地移植专有 34 键（空态模板打底）→ 补充接口直搬 / 本地推算 → sanitize → normalize → validate → 打包
```

**好友列表为什么要单独取**：`Index/index` 的 83 键里 `friend_with_user_info` 官方本来就是空表，
好友只在 `Friend/list` 里（客户端打开好友页时才请求）。所以做两路：
抓包里客户端自己拉过就直接解（零请求）；没拉过就用刚拿到的会话 sign 补拉一次（只读、只一次）。
转换时只搬 `Friend/list` 本来就带的字段（uid/name/lv/头图/最后登录/收集数…），
名片、梯队、妖精详情不在这个响应里，留空并标 `detail_known=false` —— 不拿 0 或配置去造合成数据。

**官方 83 键之外的补充数据（2026-12-15 修订）**：本地移植 l1 比官方多 34 个键（其中 `quest_progress` / `battle_exp_log` 两个账本键为 2026-12-15 新增，导出包顶层键数 117 = 83 + 34，与当前存档一致）。
**模板只提供空结构**（34 键的键名与类型固定，值一律中性空态），真实数据只来自
三处：官方补充接口同名直搬、本地推算、结构转换；**这三处都接不了（或接到的东西
本身就带导出者痕迹）的键，由导出末端的 `sanitize_for_export` 统一清空**。

> 历史坑（已修）：模板原先不是中性空态，而是早期本地移植 l1（`user_id=1000001`）的切片。
> 与 `save-2184747-20261112.gfsave.zip` 逐键比对：20 键逐字节相同、12 键只有时间戳
> 差异；模板里 0 处 `2184747`、34 处 `1000001`，旧 32 键模板里 17 个非空（家具 3205 行、
> 每日地图 66 行、战线 31 行…）。直接当默认值用，等于把导出者自己的进度塞给别人。
> 现在模板已改写成中性空态（`tools/blank_template.py`），导出管线末端再兜一道
> `sanitize_for_export`。

1. **同名直搬**（3 个，`official.merge_extra` + `EXTRA_DIRECT_KEYS`）：`Friend/dormInfo`
   （`furniture_data:true`）→ `furniture_with_user_info`；`Battlepass/index` →
   `battlepass_with_user` / `battlepass_pt_item`。
   依据是 handler 注释里写明「客户端宿舍全靠它」「样本 schema = gfport 真实响应」。
2. **本地推算**（5 个，`official.derive_local`）：`_build_pending` ← `develop_act_info` 的
   `build_slot`/`gun_id`；`_equip_build_pending` ← `develop_equip_act_info`；`_fairy_build_pending` ←
   `develop_fairy_act_info`；`furniture_id_seq` = 家具实例 id 最大值；`squad_skill_slot` ←
   `squad_skill_act_info`。这些本地移植内部索引的语义和官方 83 键一一对应，不需要额外请求。
3. **结构转换**（6 个，`official.to_local_from_responses`）：`Chess/index` 的 `chess_info`/`team_list`
   → `chess_ticket_daily`/`chess_gasha_acquired`/`chess_team`；`Sangvis/duplicateIndex` 的
   `{"1"/"2"/"3": {win_counter}}` → `sangvis_duplicate_win`；`Friend/dormInfo.info.dorm_id` →
   `dorm_build_coin_current_room`；`Dorm/spare_name_list` 数组 → `dorm_spare_info` 字典。
4. **接不了**（7 个，由 `sanitize` 清空）：`battlepass_pt_base`（本地移植基线配置）、`dorm_build_coin`
   （官方只给当前房间可领量，不给按房间累积）、`equip_preset_info`（要按 352 个人形逐个查
   `Equip/presetList`）、`event_prize_got`（只给 `has_get_prize` 逗号串）、`sangvis_exchange_with_user` /
   `sangvis_gasha_with_user`（没有读接口）、`sangvis_preset_info`（只有写接口）。
   这些键**不能删、类型不能改**（服务端按固定类型读，错类型直接 500），一律写空结构：
   `dorm_build_coin` 必须 dict、`battlepass_with_user` 必须 list、`battlepass_pt_base` 必须 dict。

`merge_extra` 只覆盖白名单里的同名键、空表不动；`derive_local` 在覆盖之后跑（要用官方家具算
id 序列）。单条失败只跳过自己，不影响导出。

**导出末端的 `sanitize_for_export`（`official.py`，主流程 `official_entry.py:230-238`）**：
排在 `merge_extra` / `derive_local` **之后**（否则刚洗干净的键又被写回导出者的值）、
`normalize` / `validate` **之前**（让校验看到最终形态）。它做三件事：

| 处置 | 键 |
|---|---|
| **原样保留**（不清：实例与摆放都要继承，只校准 `furniture_id_seq`） | `furniture_with_user_info` / `furniture_id_seq` |
| 写空结构（键名保留、类型按服务端要求） | 34 键里的 **31 键** + 官方 83 键里的 `daily_status_with_user_info`（`EXPORT_EMPTY_VALUES`，32 项） |
| 置空串（保留 `user_info.id` / `user_id` / `name`） | `user_info.open_id` / `sign` / `app_guard_id` |

34 键的分区（合计 34 = 2 + 31 + 1，已用 `EXPORT_EMPTY_VALUES` 核对）：
家具 2 键**原样保留**（只校准 `furniture_id_seq`）；31 键写空结构；剩下 1 键
`friend_with_user_info` 保留
（它在真实包里恒为空，好友本体在 `data/friends.json`，用户已决定保留好友）。
`daily_status_with_user_info` 不在 34 键里（它属于官方 83 键），但同样必须清空（见灰域那一条）。
`quest_progress` / `battle_exp_log` 是 2026-12-15 新增的本地移植账本键（任务进度与战斗经验幂等标记），
模板给空 `{}`、sanitize 同样清空，使导出包顶层键集与当前存档一致。

其中 8 键是「**模板为空、但导出链路会写 / 本地移植包会带**」，最容易漏（静态看模板全是 `{}`，
看不出污染）：

| 键 | 谁写进来的 | 不清的后果 |
|---|---|---|
| `sangvis_duplicate_win` | `EXTRA_PULLS` 拉 `Sangvis/duplicateIndex` → 结构转换写导出者胜场 | 融合演习胜场被继承 |
| `_build_pending` / `_equip_build_pending` / `_fairy_build_pending` | `derive_local` 从导出者的三个 `develop_*_act_info` 推算 | 导出者正在造的枪/装备/妖精带过去 |
| `event_prize_got` / `event_score_prize_got` | 不在官方 83 键、不走 `EXTRA_PULLS`；**从官方号导出时恒空，但导出源是本地移植包时会带** | 导入者继承导出者的已领奖状态 |
| `sangvis_exchange_with_user` / `sangvis_gasha_with_user` | 同上 | 导入者继承导出者的兑换次数与捕获池进度 |

这 8 键清空后的服务端行为逐个读过消费点（都是 `or {}` / `setdefault`，不会 500）：
活动领奖显示未领、积分奖可重领、内核商店未兑换、收归池由 5099/5100 静态表重建；
隔离冒烟 11 个相关端点全过（`Index/getEventInfo`、`getEventPrize`、`getEventAllPrize`、
`Sangvis/gasha`、`gashaDraw`、`gashaRefresh`、`exchangeMall`、`duplicateIndex`、
`Friend/dormInfo`、`Daily/index`、`Battlepass/index`）。

- **家具要原样继承，不能按 collect 重建**（2026-11-18 修正）：两张表的语义不同 ——
  `furniture_collect_info` 是**种类图鉴**（每种 1 行、只有 `furniture_id`），
  `furniture_with_user_info` 是**每一件实例**（同款可多件，每行带 `dorm`/`x`/`y`）。
  实测某号 collect **889 种**、with_user_info **2980 件**（401 个种类有多件，单款最多
  48 件，560 件已摆放在 16 个房间）。按 collect 每种造一行会把 2980 件砍成 889 件、
  并把摆放全抹成收纳库 —— 有损于用户要继承的东西。正确做法是**原样保留**实例与摆放，
  只把 `furniture_id_seq` 校准为 `max(源 seq, max(行 id))`（实测两个真实包的 seq 都
  恰好等于 max(id)；源 seq 更大说明有家具被删过，保留它可避免续编时复用已删除 id）。
  只有在**源家具为空**时才按 collect 兜底 —— 空表会触发 `handlers._ensure_furniture`
  （`handlers.py:541-586`）生成 2544 行默认家具并覆盖 `furniture_collect_info` /
  `dorm_score_info`；`_ensure_furniture` 的早退条件正是 `furniture_with_user_info` 非空，
  所以保留原样不会触发它。
- **灰域 8 键必须整体清空**：`daily_cycle` / `daily_map_with_user_info` /
  `daily_status_with_user_info` 任意一个为空都会让 `daily_data._install_run`
  （`daily_data.py:1710-1712`）重建并清掉 `completed_spots`；模板 cycle 窗口
  （2026-10-29~11-05）本来也已过期。灰域进度跨号不可迁移（`spot_id` 绑 cycle/map），
  这是协议限制，不是实现取舍。
- **预设 / 技能槽清空的原因**：`equip_preset_info` / `sangvis_preset_info` / `squad_skill_slot`
  里带 `gun_with_user_id`、`sangvis_with_user_id`、`equips.equipN` 这类**实例 id**，
  `normalize.py` 只改行级 `user_id`，碰不到这些嵌套实例 id。`squad_skill_slot` 是死键
  （服务端无消费点）。
- **凭据三个字段服务端都不读**：`sign` 由 `sign_for(openid)` 确定性重算
  （`gfserver.py:1277-1279`）、`open_id` 由 `_openid_for(uid)` 生成、`app_guard_id` 全仓库
  0 命中。留着只会把导出者的账号痕迹带进包里。
- **好友列表保留**：`data/friends.json` 由 `packer.read_a_files`（`packer.py:39-51`）
  无条件拷入（只看文件在不在），用户已决定导出包保留好友。**这是既定行为，不要改**；
  `打包存档.exe` / `auto.py` 已废弃，也不必为它加开关。
- 自检：`cd tools && python -m savepack.selftest`（21 个 step，S1–S19 含 S7b/S10b）；离线审包：
  `python tools/savepack/audit_pack.py <pack.zip> --strict`（新建，见其模块注释）。

**为什么不重放 getUidPC**：服务端按 `req_id` 去重，原样重放会被拒。旧方案「提取请求表单 →
改 req_id 重放」是全链风险最高的一环；现在只读客户端自己收到的那份响应 —— ticket 和 req_id
都是当时有效的。这条链在代理那轮实测过（成功解出 uid 2184747）。抓包文件出包后即删，
不打印任何凭据值。

**解析层的三个坑（2026-11-13 定案，这是 36 MB 抓包一个包都没匹配上的真因）**：

1. **HTTP 头体经常跨 TCP 段**。老实现要求整个请求落在同一个段里、且段的第一字节就是
   `POST`，于是第二段永远匹配不上、也永远找不回来。
2. **pktmon 默认抓所有组件**，同一个包在 NDIS/TCPIP 等多层被重复记录，**每层帧格式还不一样**
   （NDIS 层是 Ethernet 可能带 VLAN，TCPIP 层可能是裸 IP）。所以必须按 pcapng 的 IDB
   linktype 解析；硬编码 14 字节 Ethernet 头会把裸 IP 帧全丢掉。
3. **老的块遍历遇到异常长度直接 `return`**，一个坏块毁掉后面几万个包。现在按 4 字节重同步。

**为什么不用「改 hosts + 本地代理」**（2026-11-13 换方案）：本机上那条路会被某个 WFP 过滤器
按进程路径反复干扰 —— 同一个 exe 第一次能跑，第二次连 `127.0.0.1:80` 就被 RST，换文件名也只撑
一次；而且改 hosts 还有「关窗口留下脏记录 → 游戏卡在请求版本号」的风险。抓包没有这些副作用，
也不碰任何系统设置。

代码：

| 文件 | 作用 |
|---|---|
| `tools/savepack/envelope.py` | AC.AuthCode 信封（客户端侧，自包含；MD5 是协议要求，勿换） |
| `tools/savepack/capture.py` | pktmon 抓包 + filter 管理 + etl2pcap；失败保留包 |
| `tools/savepack/pcapng.py` | pcapng 读取：SHB 字节序、IDB/linktype、EPB/SPB、坏块重同步 |
| `tools/savepack/tcpflow.py` | 链路层（Ethernet/VLAN/裸 IP/SLL）+ IP + TCP 重组 + HTTP 解析 |
| `tools/savepack/live.py` | 三层提取（响应配对 → 响应盲试 → 原始字节正则）+ 好友列表提取 + 诊断 |
| `tools/savepack/official.py` | 拉 Index/index、合并模板、`sanitize_for_export`、写临时 server 目录 |
| `tools/savepack/audit_pack.py` | 离线审包：账号私有键 / 实例 id / 凭据 / 好友行（`--strict` 有 high 级发现即 rc=1） |
| `tools/blank_template.py` | 把 `official_template.json` 改写成中性空态（幂等，键名与类型不动） |
| `tools/savepack/proxy.py` | hosts 守护 + 反向代理（**已停用**，只留 `--fix-hosts` 清理历史残留） |
| `tools/official_entry.py` | **唯一导出入口**（`GF存档导出.exe`；`--selftest` 只查内置数据） |

三个内置数据（打在 exe 里）：

- `official_template.json` — **空态模板**：本地移植专有 **34 键**（2026-12-15 新增
  `quest_progress` / `battle_exp_log`），键名与类型固定，
  值一律中性空态（家具 0 行、每日地图 0 行、战令/兵棋/宿舍/咖啡店全空、黑卡 0）。
  由 `tools/blank_template.py` 生成（幂等）。真实数据只来自官方补充接口 + 本地推算 +
  结构转换，剩下的由导出末端 `sanitize_for_export` 清空 —— 见上一节。
  > 旧版这里写的是「家具 3205 / 每日地图 66 / 战线 31」，那是导出者 l1 切片的规模，
  > 已作废。
- `official_baseline.json` — 官方 **83 键**的骨架（validate 的缺键与类型漂移检查用）。
  **值全空、数字键名全是 `1..N` 序号**（2026-11-18 修正）：旧版只把标量置空，
  却把导出者的 **920 个实例 id 留在键名里** —— `equip_with_user_info` 542 个、
  `fairy_with_user_info` 37、`squad_with_user_info` 11、
  `vehicle_component_with_user_info` 330，与旧包重合度 540/36/11/330。
  值层面扫不出来（30,314 个标量全是 `""`/`0`），但键名就是数据。
  `validate_l1` 只读顶层键存在性与标量类型、从不读嵌套字典键名，所以换成序号
  对校验零影响；`selftest.py` 的 `assert_baseline_neutral` 锁住这条
  （变异测试已验：改回一个实例 id → S15 FAIL）。
- `official_item_ids.json` — 3314 个 STC 道具 id（validate 的告警用）

重建 exe（在 `tools/` 下）：

```
python -m PyInstaller --clean --noconfirm GFOfficialExport.spec
```

产物落在 `tools/dist/GFOfficialExport.exe`。**它只是构建产物，不是分发副本** ——
用户实际运行的是仓库根目录的 `GF存档导出.exe`（`*.exe` 在 `.gitignore` 里，
不入库）。**每次重打后必须覆盖过去**，否则用户跑的还是旧版：

```powershell
cp -f tools/dist/GFOfficialExport.exe "GF存档导出.exe"
```

核对方式：两边 sha256 必须相同，再跑一次 `.\GF存档导出.exe --selftest`
（应输出「模板 34 键 / baseline 83 项 / item_ids 3314 项 / 自检通过」）。
2026-11-18 就因为只重打了 `tools/dist/` 而没同步根目录，用户手上一直是 11/13 的旧版。

三个数据文件由 `GFOfficialExport.spec` 的 `datas` 提供，路径基于 spec 里的
`SPECPATH` 拼（`os.path.join(SPECPATH, 'savepack', 'official_template.json')` 这类），
**不写死机器上的绝对路径**；打包后仍落在 exe 内的 `savepack/` 目录，
`official.bundle_dir()` 用 `sys._MEIPASS/savepack` 找它们。

> 历史坑：早先 spec 的 `datas` 写死 `D:/claude/...` 绝对路径，换机器/换目录就打包失败
> 或打进别的副本；用命令行 `--add-data` 时又必须给绝对路径（相对路径会被解析到 spec
> 目录）。现在统一走 spec，路径由 `SPECPATH` 推导。

注意：`--uac-admin` 必须保留（pktmon 抓包要管理员）；**不能** `--exclude-module email`
（`http.client` 依赖它）。

排障：

```
# 抓包失败会留下文件并打印诊断；之后离线复现（不需要管理员、不用重登游戏）
GF存档导出.exe --from-pcap "C:\...\GF抓包-20261113-110000.pcapng"

# 怀疑网关 IP 变了 / 抓不到包：去掉 pktmon 过滤器
GF存档导出.exe --no-filter

# 端到端自检（需要管理员）
GF存档导出.exe --selftest --net
```

`--selftest --net` 是端到端的：发一个已知的 `Index/version` 请求、同时抓包、再用解析器把它
解出来。这一步过了，实机再失败就只可能是外部原因（游戏没走这个 IP、登录没成功等），
不用再猜「是解析器还是环境」。

**失败时的诊断**会直接打出来：字节序、接口数、各 linktype 的包数、各种丢弃原因、TCP 流列表
（两端 + 收发字节数）、`getUidPC` 命中次数。抓包会复制一份到 exe 旁边方便取出。

**代理方案被排除的完整清单**（2026-11-13，供以后不要再试）：同一个 exe 绑 80 端口自连，
第一次能跑、第二次就 RST，换文件名只撑一次、覆盖同名必失败。已逐一排除：防火墙加允许规则、
`SO_REUSEADDR`（已关）、`http.sys`（未注册）、80 端口占用（netstat 空）、端口排除段、
NTFS 备用数据流、TIME_WAIT、管理员完整性（同进程换端口 18080 正常）。机器上跑着
`clash-core-service.exe`（Clash for Windows 服务模式，装 WFP 驱动），嫌疑最大但未坐实。


