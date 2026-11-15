# 图鉴 / 皮肤契约（INDEX / SKIN CONTRACT）

> 依据：PLAN_9 §1.4/§5、`server/data/cdn/stc_package.zip` 内的 5005/5048/5087/5080 表、`port/out/stc/tables2/5005.json`/`5048.json`/`5087.json`、`port/out/symmap.tsv` 的 VA、`arm64-v8a_libil2cpp.so` 磁盘反汇编、`server/data/stc/*.json`、L1 `server/content/player/l1.json`、`server/logs/requests.log`、`server/logs/crashlog.txt`、PC `StreamingAssets/Res/Pc` 与 `server/data/cdn/android3060` 的文件清单。
> 约定：**verified** = 本轮亲自跑过命令/读过字节码或数据；**unconfirmed** = 客户端方法在磁盘上是密文、只能由字段布局/既有注释推断，或本轮没有实机探针。
> 磁盘反汇编方法：ELF 第一段 `p_offset=0,p_vaddr=0`，VA 即文件偏移；capstone 5.0.7 直接读 `D:\claude\gf\port\out\arm64-v8a_libil2cpp.so`。部分方法体在磁盘上是密文（首字节非合法指令），文中标 `[encrypted]`。

---

## 0. 结论速查

| 问题 | 结论 | 证据 |
|---|---|---|
| 图鉴怎么渲染 | 客户端用 `user_info.gun_collect`（逗号分隔 gun_id）建收集集合，用 **5005** 的 name/uiId/type/code/extra/launch_time 和本地 `character<code>.ab`/`character<code>spine.ab` 渲染；服务端不参与逐帧渲染 | `UserInfo::CalculateGunCollectRate 0x377e5e8`、`IllustratedBookCharacterInfoController::Initdata 0x30a5608`、`GunInfo::get_name 0x24243b8`、`get_uiId 0x242a518`、`get_extra 0x242bdbc` |
| gun_collect 谁维护 | **没有任何入口维护**；全仓库只有 `handlers.py:20342` 读它、`handlers.py:20342` 附近把它塞给好友名片。发枪的 7 处只 append `gun_with_user_info` | `grep -rn gun_collect` → 仅 `handlers.py:20310/20342`；`_new_gun_row` 调用点 2012/3905/5318/9414/9748/10686/21169 |
| L1 现状缺口 | `gun_collect` 420 条，持有 274 个 gun_id，**3 个持有但未收集：1006 Theresa、1008 Seele、20029 Sten Mk Ⅱ（Mod）**；另 149 个“收集未持有”属官方档遗留，可保留 | 本轮 Python 对 `l1.json` 对比（命令见 §4.1） |
| 编号规则 | `get_uiId`：`is_additional(5005 col47)==1` → `id - offset_gun_id(1000)`；`id∈[20001,29999]` → `id - gun_mindupdate_indexs(20000)`；否则 `id`。返回 **字符串** | `0x242a518/0x242a630/0x242a6a8`；`game_config_info.json:1491/1929/2601` |
| skin_source 映射 | **1=商城跳转(5)、2=采购跳转(6)、3=黑卡购买(7)、4=无法获得(4)**；0 不显示渠道按钮 | `RefreshRightBtn 0x2fe4a94` 的 `sub #1 / cmp #3 / br` 跳表；`SetRightBtnState 0x2fe5788` 的按钮绑定 |
| 黑卡渠道为何不显示 | `Dorm/gasha.reward_list` 是唯一来源（客户端从不请求 `Dorm/black_exchange_list`，requests.log 0 次）。`_blackcard_skins()` 只发 `id<1000` 且 `out[:60]`，60 条里只有 **29 条**是 `skin_source==3`；未拥有的 403 条 source3 皮肤里 **374 条没有下发** | `handlers.py:1803-1819`、`handlers.py:1546-1554`、`GashaPrize::BindToGashaBlack 0x348959c`（被 `RequestGashaData::SuccessJsonHandleData 0x2e88b48` 调用）、`requests.log` 0 次 black_exchange_list |
| 黑卡行字段 | `id/item_id(item_type==2)/pool="1"/exchange_cost=0/is_exchange=0/blackcard_exchange_cost=3/is_blackcard_exchange=1`；`item_id` 必须 <99999（`get_isSkin` 判据，`cset lt` 对 0x1869F） | `GashaPrize::.ctor 0x3488fcc` 字段顺序、`get_isSkin 0x348a004`、`BindToGashaBlack 0x348959c`、`handlers.py:1583-1589` |
| 商城皮肤礼包怎么解锁 | **客户端本地解锁**：`Dorm/giftToGun` 成功后 `RequestSendGift::SuccessJsonHandleData` 对 `GameData+0xb8+0x360` 的皮肤列表做谓词判定：**已在列表（已拥有）→ `blackCardExchange+1`；不在列表（未拥有）→ `GunSkin::.ctor` + `List.Add` 到 +0x360，`this+0x4c=1`**。服务端只需扣礼物/加好感并**持久化同样的结果**（未拥有→add_skin，已拥有→blackCardExchange+1） | `RequestSendGift::SuccessJsonHandleData 0x2629434`（0x2629b24/0x2629b74/0x2629b80/0x2629b84-0x2629cb8/0x2629bbc-0x2629c88） |
| 5087.skin 是什么 | **皮肤 id**，不是布尔：gift 1→skin 1、gift 302→skin 302、gift 4→skin 4…；`poster` 才是图标 id（30001/30302…） | `tables2/5087.json` 行数据、`tables2/5048.json` id 1/302/4 |
| 商城礼包覆盖 | 219 个 source1 皮肤中 **189 个**有 mall_info `gift` 行；**30 个没有**（207/209/210/546-549/587-594/8602/8603/10001/10004/10005/10007/10008/10902/11206/11609/50001-50005） | 本轮脚本：5087.skin→gift id，再对 mall_info.gift 求交（§7.2） |

---

## 1. 图鉴渲染链路（5005 + gun_collect + 资源）

### 1.1 登录数据

- 服务端登录包把 L1 的 `user_info` 原样下发；`gun_collect` 在 L1 是一个**逗号分隔字符串**，值如
  `2,5,9,90,...`（`server/content/player/l1.json` 的 `user_info.gun_collect`，共 420 个 id）。
- 客户端 `UserInfo::CalculateGunCollectRate`（VA `0x377e5e8`）对 `gun_collect` 执行：
  1. `String.Split(',')`（`0x377e6a0-0x377e6f8`）；
  2. 每个 token `Convert.ToInt32`（`0x377e780-0x377e79c`）；
  3. 到 `UserInfo+0x150` 的字典里找 GunInfo（`0x377e7c0-0x377e808`）；
  4. 找不到 → `NDebug::LogError`（`0x377e894-0x377e968`）；
  5. 找到 → 设置收集标记并累计收集率。
- `UserInfo::get_gunCollectCount`（VA `0x377eea4`）直接取 `UserInfo+0x18` 的收集串/列表做计数。**服务端不提供独立计数字段**。
- `GunDevelopLog::get_isCollect`（VA `0x2425b1c`）也遍历 `UserInfo+0x18` 的收集集合，按 gun_id 判断“该开发日志是否已收集”——工厂日志的“已获得”勾同样依赖 `gun_collect`。

**契约**：`gun_collect` 必须包含玩家**曾经拥有过**的每一个 `gun_id`（含 Mod 变体、联动角色），不是“当前持有”。移除/退役/合成消耗人形不应从收集串删除。

### 1.2 5005 表（客户端 `Cmd.StcGun`）

- 客户端实际表来自 `server/data/cdn/stc_package.zip` 的 `5005.stc`；本轮用 `tools/stc_table_extract.parse_stc` 解析：**675 行 × 63 列**，`id=400`/`425` 均存在。
- 列名：`server/data/stc/_5005_columns.json`（按声明序）。本契约用到的列：
  - `col1 name`（语言键，`gun-1<8位id>`，如 `gun-10000400`）
  - `col2 en_name`（当前为中文/英文显示名，如 `M1851N`）
  - `col3 code`（资源 code，如 `M1851N`）
  - `col4 introduce`（原始介绍文本）
  - `col5 dialogue`（原始台词文本）
  - `col6 extra`（语言键 `gun-4<8位id>`）
  - `col7 en_introduce`（语言键 `gun-5<8位id>`）
  - `col8 character`（语言键 `gun-6<8位id>`）
  - `col47 is_additional`（bool）
  - `col48 launch_time`（字符串时间）
  - `col54 gun_detail_bg`（GunCamps 背景名）
  - `col62 item_id`（关联道具 id，当前新人形全空）
- 字段到 `GunInfo` 的偏移（由 `GunInfo::InitData 0x2429718` + `Cmd.StcGun` 声明序 + getter 反推，且与 `GunInfo::get_isAdditional` 读 `+0x11c`、`get_launchTime` 读 `+0x120` 相互校验）：

| 偏移 | 字段 | 来源 |
|---|---|---|
| `+0x14` | gun id | col0 |
| `+0x18` | name 语言键 | col1 |
| `+0x28` | code | col3 |
| `+0x30` | introduce | col4 |
| `+0x38` | dialogue | col5 |
| `+0x40` | extra 语言键 | col6 |
| `+0x48` | en_introduce 语言键 | col7 |
| `+0x50` | character 语言键 | col8 |
| `+0x58/0x5c` | type/rank | col9/10 |
| `+0x11c` | is_additional | col47 |
| `+0x120` | launch_time | col48 |
| `+0x148` | gun_detail_bg | col54 |

### 1.3 客户端渲染调用

| 位置 | 行为 | 证据 |
|---|---|---|
| 图鉴列表 `IllustratedBookCharacterListLabelController::ShowItems` | 按 GunInfo 建列表项；编号取 `get_uiId` | VA `0x30ae6e0`（`0x30a5750` 是详情页调用点） |
| 图鉴详情 `IllustratedBookCharacterInfoController::Initdata` | ① `LoadBigPic(..., gun)` 大立绘；② `get_name()` → 名称文本；③ `get_uiId()` → 编号文本；④ `gun[0x180]`（type）→ `Data::SetTextGunType`；⑤ `get_code()` → `GetSpinePrefab`；⑥ 六维/效果格；⑦ `CommonAudioController[0xb0]` + `get_code()` 查语音表；⑧ `get_extra()` 按 `,` 拆成最多 3 段填文本 | VA `0x30a5608`，关键调用 `0x30a56c4/0x30a570c/0x30a5750/0x30a57bc/0x30a57d4/0x30a5bd8` |
| 人形状态页背景 `GunStateController::LoadGunStateBackground` | `get_gunCamps()` → `LoadBackGroudPrefab`；空值时 `get_gunCamps` 返回一个静态默认串 | VA `0x2c9dd84`；`GunInfo::get_gunCamps 0x242b890`（空 → 静态串，非空 → `String.Concat(静态前缀, +0x148)`） |
| 人形编号 `GunStateController::ShowGunNumber` | `textGunNember` = `get_uiId()` | VA `0x2c9dea4` |
| 语音 | `get_code()` 作语音 code；`get_dialogue()` = `PLTable.GetTableLang(+0x38)`（col5 原文） | `GunInfo::get_dialogue 0x242bb54`、`GetVoiceCode 0x242b730` |
| 语言键缺失的兜底 | `PLTable::GetTableLang` 在 `IsKeyValid` 为 false 时**原样返回 key**（例如显示 `gun-10000400`） | `0x27757b8` 的 `0x2775bc8: mov x20,x19` |

**资源命名（从数据与崩溃日志反推）**：
- 大立绘/大图走 `Pics/Guns/<code>/<code>_big`，对应 CDN 的 `character<code>.ab`（crashlog `9A91_8304` 的 `Pics/Guns/9A91_8304/9A91_8304_big`，`server/logs/crashlog.txt:4791`）。
- spine 走 `character<code>spine.ab`。
- HE（重创立绘）走 `character<code>_he.ab` / `Pics/Guns/<code>/<code>_big_HE.prefab`；不是每个人形都有 HE，缺失会打日志但不一定是本服资源 bug（crashlog `M4A1_50006_big_HE` 不存在，`crashlog.txt:3330-3360`）。
- GunCamps 背景：`resourceguncamps.ab` 里的 GameObject 名就是 `nation_US/nation_German/nation_Italy/nation_China/collab/team_404/.../DefaultCamps`（本轮用 UnityPy 列出 `server/data/cdn/android3060/d351c799...resourceguncamps.ab` 的 136 个 GameObject）。

---

## 2. 图鉴新人形取证（id / 名字 / launch_time）

### 2.1 新人形全表（5005，`launch_time>=2023-12` 且 id>=395，另列 1042-1046 联动）

说明：
- **intro/dlg 空**：`col4 introduce`、`col5 dialogue` 长度 0。这不是新人形独有：`introduce` 空 301/675 行（最早空行 id 233，常规人形基本都空；例外是 9012+ 的 NPC 行），`dialogue` 空 332/675 行（最早空行 id 214）。所以它是“PC 继承版表格整体特征”，不是单个人形缺表。
- **bg**：`col54 gun_detail_bg`；空 = 客户端用默认背景。空值很常见（269/675 行空，老枪也空），不应一律当 bug。
- **PC 语音**：PC `Res/Pc/*.acb.bytes` 精确文件名 `<code>.acb.bytes`。**Android CDN 的 `android3060` 目录中 `.acb.bytes` 数量 = 0**（本轮 `ls | grep -ic "\.acb"` 输出 0），语音在移动端是否走别的路径未确认。
- **立绘**：所有下列人形在 PC 与 Android 都有 `character<code>.ab` + `character<code>spine.ab`（本轮逐 code 匹配，见 §2.2），立绘包不是缺口。
- **编号**：400-425 为普通枪，`uiId=id`；1042-1046 是 `is_additional=1` → `uiId=id-1000=42..46`（客户端设计如此）。

| id | 名字 | launch_time | bg | PC 语音 | 立绘/spine |
|---|---|---|---|---|---|
| 395 | FM24 | 2023-12-06 | 空 | 有 | 有 |
| 396 | MG15 | 2023-12-06 | nation_German | 有 | 有 |
| 397 | Stevens520 | 2023-12-06 | nation_US | 有 | 有 |
| 398 | Stevens620 | 2023-12-06 | nation_US | 有 | 有 |
| 399 | P2000 | 2024-02-06 | nation_German | 有 | 有（含 HE/nom） |
| 400 | M1851N | 2024-04-26 | nation_US | 有 | 有 |
| 401 | P50 | 2024-04-26 | nation_US | 有 | 有 |
| 402 | MartiniHenry | 2024-04-26 | 空 | 有 | 有 |
| 403 | SIG CROSS | 2024-09-05 | 空 | **无** | 有 |
| 404 | Mk.18 | 2024-09-05 | nation_US | **无** | 有 |
| 405 | SIG M400 | 2024-09-05 | 空 | **无** | 有 |
| 406 | XM556 | 2024-09-05 | nation_US | **无** | 有 |
| 407 | HTI | 2025-05-09 | nation_US | **无** | 有 |
| 408 | Maxim 9 | 2025-07-18 | nation_US | **无** | 有 |
| 409 | Hecate II | 2025-07-18 | 空 | **无** | 有 |
| 410 | Mini-14 | 2025-07-18 | nation_US | **无** | 有 |
| 411 | IA2 | 2025-07-18 | 空 | **无** | 有 |
| 412 | XCR | 2025-07-18 | nation_US | **无** | 有 |
| 413 | Unica 6 | 2025-09-25 | nation_Italy | **无** | 有 |
| 414 | M&P9 | 2025-09-25 | nation_US | **无** | 有 |
| 415 | wz.63 | 2025-09-25 | 空 | **无** | 有 |
| 416 | SSG M1 | 2025-09-25 | 空 | **无** | 有 |
| 417 | EF88 | 2025-09-25 | 空 | **无** | 有 |
| 418 | ChiappaTripleCrown | 2025-09-25 | nation_Italy | **无** | 有 |
| 419 | 93R | 2025-11-27 | nation_Italy | **无** | 有 |
| 420 | Rex Alpha | 2025-11-27 | 空 | **无** | 有 |
| 421 | Hi-Point C9 | 2025-11-27 | nation_US | **无** | 有 |
| 422 | Mx4 Storm | 2025-11-27 | nation_Italy | **无** | 有 |
| 423 | LR-300 | 2025-11-27 | nation_US | **无** | 有 |
| 424 | M887 | 2026-02-12 | nation_US | **无** | 有 |
| 425 | Type53 | 2026-10-01 | nation_China | **无** | 有 |
| 1042 | Motoko | 2024-01-19 | collab | 有 | 有 |
| 1043 | Ezaki | 2024-01-19 | collab | 有 | 有 |
| 1044 | Mizukinn | 2024-01-19 | collab | 有 | 有 |
| 1045 | Evita | 2024-10-22 | collab | **无** | 有 |
| 1046 | Hecate | 2024-10-22 | collab | **无** | 有 |

### 2.2 逐项定位

- **表字段（introduce/dialogue/item_id）**：上述 36 个全部 `col4/col5` 为空、`col62 item_id` 为空。**不是单个人形缺行**，是 PC 表从 200 多号起整体淘汰了 inline 文本；`col6/7/8` 语言键都在。
- **语言键**：键格式完整（`gun-10000400`/`gun-40000400`/`gun-50000400`/`gun-60000400`）。本轮把 PC `langcache_327.dat` 按 `SimpleEncryptStream` 的 16 字节 XOR 头解密（`ReadHeader 0x2cbc4bc`/`Read 0x2cbca20`），在明文里找到新人形 `extra` 值：
  - `战术人形：P50`、`战术人形：SIG CROSS`、`战术人形：Unica 6`、`战术人形：LR-300`、`战术人形：FM24`、`柯尔特M1851N主动…`
  - 结论：**至少这些新人形的 col6 语言值存在**；全量键存在性未逐个验证（语言包不是纯文本键值，键被哈希/结构化，标 unconfirmed）。若某键缺失，`PLTable::GetTableLang` 会原样显示 key（`0x2775bc8`），不会白屏。
- **立绘包**：所有 36 个都有 `character<code>.ab` 与 `character<code>spine.ab`（PC 与 Android 同名，前缀哈希不同）；`_he`/`nom` 只有 P2000 等少数有，属于该人形是否有 HE 立绘，不是本服漏包。**没有发现新人形缺少大立绘/spine 包**。
- **GunCamps 背景**：空值 10 个（395/402/403/405/409/411/415/416/417/420）；非空值全部能在 `resourceguncamps.ab` 找到同名 GameObject（`nation_US/nation_German/nation_Italy/nation_China/collab`）。空值时 `GunInfo::get_gunCamps` 返回默认串（`0x242b8f0-0x242b914`，默认串字面量在运行时静态槽，未能静态解出，标 unconfirmed），预期落到 `DefaultCamps`。由于 269/675 行都为空（含大量老枪），**不把它判定为新人形缺陷**。
- **语音包**：PC 只有 395-402、1042-1044 有 `<code>.acb.bytes`；403-425（除 407 外全部）、1045、1046 无。Android CDN 全目录 0 个 `.acb.bytes`。crashlog 有 `GunStateController.PlayVoice()` NRE（`server/logs/crashlog.txt:13553`，同一段日志先加载 `UGUIPrefabs/GunState/Resource/CharacterVoice`）。**语音是当前最实的“缺资源”问题**；但 Android 端是否另有语音路径未确认。
- **编号**：见 §3；400-425 无偏移；1042-1046 偏移 1000（客户端设计）。没有发现 5005 行本身把 400 段误标 `is_additional`。

**按缺口分类汇总**（“问题人形”= 395-425 + 1042-1046）：
- **表字段**：36 个全部 `introduce/dialogue/item_id` 空。证据：5005 行数据（§2.1）。
- **语言键**：键字段齐全；实锤有值的只有 P50/SIG CROSS/Unica 6/LR-300/FM24/M1851N（`extra`），其余未逐个确认。证据：PC `langcache_327.dat` 解密文本。
- **立绘包**：0 个缺失；36 个都有 `character<code>.ab` + `character<code>spine.ab`（PC/Android 双端）。证据：文件名匹配（§2.2）。
- **GunCamps 背景**：10 个空值（395/402/403/405/409/411/415/416/417/420）；空值是全表常态（269/675），预期默认背景，不判缺陷。
- **语音包**：PC 缺 25 个（403-425 共 23 个全缺 + 1045/1046；395-402 与 1042-1044 有）；Android CDN 全缺（0 个 `.acb.bytes`）。证据：精确文件名 `<code>.acb.bytes` 匹配 + `crashlog.txt:13553` 的 `GunStateController.PlayVoice` NRE。
- **编号规则**：400-425 正常；1042-1046 按 `is_additional` 偏移 1000。证据：`get_uiId` + 5005 col47。

### 2.3 L1 里的 3 个收集缺口

| gun_id | 名字 | launch_time | 说明 |
|---|---|---|---|
| 1006 | Theresa | 2017-11-16 | `is_additional=1`，uiId=6 |
| 1008 | Seele | 2017-11-16 | `is_additional=1`，uiId=8 |
| 20029 | Sten Mk Ⅱ | 2016-05-20 | Mod，`is_additional=0`，uiId=29 |

这 3 个都在 `gun_with_user_info` 里但不在 `user_info.gun_collect`；重启/登录后图鉴会少这 3 个（尤其 20029 是 Mod 图鉴）。其余 149 个“收集未持有”是官方档历史，保持不动。

---

## 3. GunInfo.get_uiId 规则与“错误编号”根因

### 3.1 反汇编（`get_uiId 0x242a518`，返回字符串）

```
w19 = this->id                     ; +0x14
if (this->isAdditional) {          ; +0x11c == 1
    offset = Data.GetInt(staticDataA, 0);   // = game_config.offset_gun_id = 1000
    uiId = w19 - offset;
    return uiId.ToString();
}
if (this->isMindupdate) {          // 20001 <= id <= 29999
    offset = Data.GetInt(staticDataB, 0);   // = game_config.gun_mindupdate_indexs = 20000
    uiId = w19 - offset;
    return uiId.ToString();
}
return w19.ToString();
```

- `get_isAdditional`（`0x242a630`）：`ldrb w8,[x19,#0x11c]; cmp w8,#1; cset eq`。
- `get_isMindupdate`（`0x242a6a8`）：`w8 = id - 20001; cmp w8, 9999; cset lo` → **20001..29999 无符号小于 9999**，即 `20001..29999`。
- 两个 `Data.GetInt` 的静态对象在运行时槽里，但配置值已由 `game_config_info.json` 实证：
  - `offset_gun_id = 1000`（`server/data/stc/game_config_info.json:1929-1932`）
  - `gun_mindupdate_indexs = 20000`（`game_config_info.json:1491-1494`）
  - `show_additional_index = 1`（`game_config_info.json:2601-2604`，说明客户端确实会显示“附加编号”）
- 返回类型：`0x242a618` 调 `System.Number::FormatInt32`（`0x4a29c70`），所以是 `int.ToString()` 的字符串，不是 int。

### 3.2 5005 行的实际分布（本轮统计）

- `is_additional=1`：**59 行**，包括 1001..1046 联动（uiId 1..46）和 9001..9108 的 NPC/剧情模型（uiId 8001..8108）。
- `id∈[20001,29999]`：**82 行**，20001..20310；每个都能找到 `id-20000` 的基础枪行（本轮校验 0 个孤立 Mod）。
- 例外：`30156 Super-Shorty`、`30164 FP-6`、`30229 M870P` 是 30xxx 皮肤枪/占位行，不在 Mod 区间 → `uiId=30156/30164/30229`。
- 400-425 新人形：`is_additional=0`、id 不在 Mod 区间 → `uiId=id`，规则上不会“错号”。

### 3.3 “错误编号”的根因（按可解释性排序）

1. **5005 的 `is_additional` 标错**：任何 `is_additional=1` 的行都会减 1000。若把 9001..9108 这类 NPC 放进图鉴，编号会变成 8001..8108；若把 1001..1046 的联动角色期望显示 1001+，实际会显示 1..46。服务端不存 uiId，**没有任何“修正编号”的服务端字段**，只能改 5005 行。
2. **Mod 落点不在 20001..29999**：30156/30164/30229 这类“皮肤枪”会被当成普通枪显示 30xxx；如果它们本该按基础枪编号，需要改 id 或在客户端过滤。
3. **L1 gun_id 与 5005 行不一致**：服务端 `_new_gun_row` 只写 `gun_id`，不写 `uiId`；如果 L1 的 `gun_id` 指向 20029 而客户端该行 `is_additional` 被改成 1，编号会从 29 变 29-1000 的负数（不会发生，但说明唯一来源是表）。
4. **不是根因**：`_new_gun_row` 的 `if_modification` 恒 `"0"`（`handlers.py:9675-9701`），它影响 Mod 外观/等级显示，不影响 `get_uiId`；但会让通过抽奖/开发获得的 Mod 显示成基础形态（这是另一个数据问题，见 §4）。

> 结论：**400-425 新人的编号没有表级错误**。若实机出现“错号”，优先查该行 5005 的 `is_additional`/id 是否落在 1000/20000 偏移区，以及图鉴是否把 NPC(9001+) 或皮肤枪(30156+) 混进了列表。

---

## 4. gun_collect 维护入口清单

### 4.1 格式与客户端语义

- 格式：`"id,id,id,..."`，无空格、无重复；L1 当前 420 个 id，全部能在 5005 找到（本轮校验 missing=[]）。
- 客户端：`CalculateGunCollectRate 0x377e5e8` 逐 id 查 5005；`get_gunCollectCount 0x377eea4` 取 `UserInfo+0x18`；`GunDevelopLog.get_isCollect 0x2425b1c` 同样遍历该集合。
- **不需要**按 skin/mod 拆键；用 gun_id 原值（1006/1008/20029 就是原值）。

### 4.2 所有发枪入口（服务端 `handlers.py`）

| # | 入口 | 代码位置 | 当前是否写 gun_collect | 需要动作 |
|---|---|---|---|---|
| 1 | 邮件附件 `gun_id` | `_grant_mail_inner` `handlers.py:1986`，append 在 `:2012` | 否 | 发枪时 `_collect_add(d, gun_id)` |
| 2 | 通用 package `gun_id[]`（邮件/活动/BP/礼盒/兑换） | `_grant_package` `handlers.py:3871`，append 在 `:3905` | 否 | 同上 |
| 3 | 5079 奖池 `gun_id` 列（商城/BP/活动/任务） | `_grant_prize` `handlers.py:5290`，append 在 `:5316-5323` | 否 | 同上 |
| 4 | 自动作战掉落 | `_auto_battle_finish`，`handlers.py:9407-9419` | 否 | 同上 |
| 5 | 工厂/开发领取（单抽/快速/全部领取） | `_collect_build` `handlers.py:9723`，append 在 `:9748`；`develop_act_info` 由 `Gun/developGun` 等写入 | 否 | 同上 |
| 6 | 宿舍人形建造室（房间 type=101 领取） | `handlers.py:10684-10691` | 否 | 同上 |
| 7 | 礼盒/自选箱的 `gun` 分支 | `Giftbox/open` `handlers.py:21164-21172` | **否，且未 append**（`_new_gun_row(d,i)` 结果被丢弃） | 修 append + collect |
| 8 | 后勤 `Operation/finishOperation` | `handlers.py:9598` | 不发枪（只资源） | 不涉及 |
| 9 | 普通推图 `Mission/battleFinish` | `handlers.py:18671` 起 | 不发枪（只结算经验/弹药/口粮） | 若后续要发救援人形，必须走 1-7 的公共函数 |
| 10 | 铁血捕获 | `Sangvis/*` | 只写 `sangvis_capture_collect_info`，不是 gun_collect | 不涉及 |

**建议实现**（本契约只定契约，不改代码）：

```python
# server/handlers.py（示意，不在本轮实施）
def _collect_add(d, gun_id):
    ids = {x for x in str((d.get("user_info") or {}).get("gun_collect") or "").split(",") if x.strip().isdigit()}
    if str(gun_id) not in ids:
        ids.add(str(gun_id))
        d["user_info"]["gun_collect"] = ",".join(sorted(ids, key=int))
```

调用点：所有 `_new_gun_row(...)` 的同一分支（保证“建行”和“入收集”原子发生），以及 `Giftbox/open` 的 `kind=="gun"` 分支（先 append 再 collect）。
另外做一次性迁移：遍历 `gun_with_user_info` 的 `gun_id` 并集补进 `gun_collect`（解决现有 1006/1008/20029）。

### 4.3 工厂/抽卡的特别说明

- 本服没有“人形抽卡”端点；人形获取只有：开发（工厂）、邮件、活动奖池/礼盒、自动作战掉落。`Dorm/gasha` 是家具/皮肤采购，不会发人形。
- `Giftbox/open` 的 `gun` 分支当前 `_new_gun_row(d, i)` 后**没有 append**（`handlers.py:21169`），所以自选人形盒会“扣箱但不到账”。这是独立于 gun_collect 的 bug，修 gun_collect 时必须一并修。
- `_new_gun_row` 对 Mod 变体仍写 `if_modification:"0"`、`gun_level:"1"`；若抽到 20029 这类 Mod，客户端可能按基础枪显示。是否要在发放时写 `if_modification=3` 需要客户端契约确认（本轮未验证，标 unconfirmed）。

---

## 5. 皮肤渠道：5048 skin_source 与 RefreshRightBtn

### 5.1 5048 表

`Cmd.StcSkin`（16 列，`tables2/5048.json`）：

| idx | 字段 | 说明 |
|---|---|---|
| 0 | id | 皮肤 id |
| 1 | name | 语言键 |
| 3 | fit_gun | 适配 gun_id（-1/-5 表示不绑定，如家具/指挥官制服） |
| 6 | is_hidden | 隐藏 |
| 14 | class_id | 皮肤套装/年份 |
| 15 | **skin_source** | 渠道 |

本轮统计 972 行：`skin_source` 分布 **0:186、1:219、2:121、3:446**；source3 中 `is_hidden=1` 为 0。

### 5.2 RefreshRightBtn 的最终映射（verified）

`GunStateSkinPageController::RefreshRightBtn 0x2fe4a94`：

```
w21 = this->currentSelectedSkinId (this+0x4c)
w22 = this->selectedItemData->skinId (itemData+0x14)
list = new List<int>
if (w21 == w22) list.Add(3);            // 已穿戴
if (this+0x7a) list.Add(1);             // 赠送
else if (this+0x79) list.Add(2);        // 穿戴
if (this+0x78) {                        // 有渠道可走
    switch (this+0x84 - 1) {            // this+0x84 = selectedItemData->source (itemData+0x1c)
      case 0: list.Add(5); break;       // 商城跳转
      case 1: list.Add(6); break;       // 采购跳转
      case 2: list.Add(7); break;       // 黑卡购买
      case 3: list.Add(4); break;       // 无法获得
    }
}
SetRightBtnState(list);
```

`SetRightBtnState 0x2fe5788` 把状态 int 绑定到具体按钮：

| 状态 | 按钮（getter） | 证据 |
|---|---|---|
| 1 | `btnGiveBig/Small`（赠送） | `0x2fe58a0-0x2fe5934` |
| 2 | `btnWearBig/Small`（穿戴） | `0x2fe5968-0x2fe59f4` |
| 3 | `objWearedBig/Small`（已穿戴） | `0x2fe5a10-0x2fe5a84` |
| 4 | `objCantGet`（无法获得） | `0x2fe5aa0-0x2fe5acc` |
| 5 | `btnMallJump`（商城跳转） | `0x2fe5b00-0x2fe5b2c` |
| 6 | `btnGashaJump`（采购跳转） | `0x2fe5b64-0x2fe5b8c` |
| 7 | `btnBlackCardBuy`（黑卡购买） | `0x2fe5bc0-0x2fe5bec` |

**结论**：`skin_source 1/2/3` = 商城/采购/黑卡；`4` = 无法获得；`0` 不进入 `this+0x78` 分支（不显示渠道按钮）。`this+0x84` 与 5048 col15 的绑定来自 `GunStateSkinPageItemData` 的 32 字节结构布局（`OnSelectSkin 0x2fe4598` 把 itemData 的 `q0/q1` 拷到 `this+0x68..0x87`；`RefreshUIDynamic` 用 `this+0x7c` 作 skinId、`this+0x84` 作 source），但 `GunStateSkinPageItem::InitSkin 0x2e2fe44` 在磁盘上是密文（`[encrypted]`），**“col15→itemData+0x1c”这一步标 unconfirmed**。switch 本身与按钮绑定是 verified。

### 5.3 skin_source 0 的行

`fit_gun=-1/-5` 的家具/制服类皮肤多为 source0；它们不显示商城/采购/黑卡按钮，只走赠送/穿戴。不要把它们塞进黑卡或商城列表。

---

## 6. 黑卡渠道

### 6.1 客户端的黑卡列表从哪来（verified）

- `GashaPrize::BindToGashaBlack 0x348959c`：
  - `Split(',')` 解析 `GashaPrize.pool`（`+0x20`）；
  - 每个 token `Int32.Parse`；
  - 与 `Data.GetInt(static,0)` 比较（该值 = `game_config.gasha_commonPool` = **1**，`game_config_info.json:1353-1356`）；
  - 匹配的行进入黑卡奖品集合；`Gasha::BindPrize`（`0x2cde05c`）登记。
- 调用者：`RequestGashaData::SuccessJsonHandleData 0x2e88b48`（在 `0x2e89398` 调 `BindToGashaBlack`）→ **就是 `Dorm/gasha` 响应解析**。
- `requests.log` 中 `Dorm/black_exchange_list` 出现 **0 次**；`Dorm/gasha` 最后一次 `requests.log:176575`。这与服务端注释完全一致：**客户端不请求黑卡专用列表，只认 `Dorm/gasha.reward_list` 里 pool 含 1 的行**。
- `GashaPrize::CheckSkinSource 0x3489b6c`：对皮肤行做二次过滤/去重：
  - `get_isSkin 0x348a004` = `item_type==2 && item_id < 99999`（`0x1869f`，`cset lt`；阈值是 99999，不是 100000）；
  - `get_SkinID 0x348a098`：若缓存 `+0x38` 为 0，用 `item_id` 到 `GameData+0xb8+0x338` 的字典解析，取 entry `+0x14` 作 skin id，并缓存；
  - 要求 `is_blackcard_exchange(+0x34) != 0` 或 `+0x3c != 0`（`+0x3c` 在 `BindToGashaBlack` 开头被清 0，未见置 1；当前实际门槛是 `+0x34`）；
  - 用 `GameData+0xb8+0x440` 的字典按 skin id 去重，重复时 `NDebug::LogError`。
- 所以黑卡皮肤的显示条件 = **row.pool 含 "1" + item_type==2 + item_id<99999 + is_blackcard_exchange=1 + 未被别的行抢先登记同一个 SkinID**。

### 6.2 当前 `_blackcard_skins()` 的问题（verified）

代码（`handlers.py:1803-1819`）：

```python
for r in rows:
    sid = int(r["id"])
    if sid >= 1000 or str(sid) in owned:   # ← 只取 id<1000
        continue
    if int(r.get("is_hidden") or 0) == 1:
        continue
    out.append(sid)
return out[:60]                            # ← 硬截断 60
```

数据事实（本轮用 5048 + L1 计算）：

| 口径 | 数量 |
|---|---|
| 5048 全表 | 972 |
| `skin_source==3` | 446 |
| source3 且 `id<1000` | 69 |
| source3 且 `id>=1000` | 377 |
| source3、未拥有、非隐藏 | **403** |
| 当前函数输出 | 60 |
| 当前 60 条里真正 source3 | **29** |
| 当前 60 条里 source0/1/2（错渠道） | 11 + 15 + 5 = **31** |
| 未拥有的 source3 中未下发 | **374** |
| 被 `id<1000` 直接排除的未拥有 source3 | **345**（id>=1000 全部排除）；另有 29 条 id<1000 因 `[:60]` 截断/混入错渠道未进 |
| 当前 60 条里 id<1000 的未拥有 source3 总数 | 58（69 中 11 已拥有；hidden=0） |

**结论**：黑卡渠道“不显示”的直接原因是 **reward_list 里没有这些皮肤行**，而不是 `RefreshRightBtn` 不认 source3。客户端 `BindToGashaBlack` 只能从 `Dorm/gasha` 已加载的 GashaPrize 里找；缺失的 374 条 source3 皮肤自然没有黑卡可换，皮肤页只能回落到无渠道/“请关注游戏内活动”（PLAN_9 §1.4 的实机观察）。

具体案例（MP5，gun_id 26）：
- 5048 中 MP5 的 source3 皮肤：**3、1205、1903、3006**；L1 未拥有的是 3/1205/1903。
- 当前 `_blackcard_skins()` 只可能包含 **3**（id<1000），1205/1903 被 `id>=1000` 排除；3006 已拥有。
- 因此“MP5 的小小的一步”只要不是 id 3，就一定不在黑卡列表里。本轮**未能从语言包确认“小小的一步”对应哪个 id**（语言键被哈希，标 unconfirmed），但 1205/1903 被排除是数据事实。

### 6.3 应下发的黑卡皮肤行（契约）

每行必须是 `GashaPrize` 可解析的 JSON 对象，混在 `Dorm/gasha.reward_list` 中（不要只放在 `Dorm/black_exchange_list`）：

```json
{
  "id": 10001,
  "item_id": 1205,
  "item_type": 2,
  "pool": "1",
  "exchange_cost": 0,
  "is_exchange": 0,
  "blackcard_exchange_cost": 3,
  "is_blackcard_exchange": 1
}
```

| 字段 | 值 | 依据 |
|---|---|---|
| `id` | 稳定行 id（同一响应内唯一） | `GashaPrize.ctor` 第一个 int（`0x3488fcc`） |
| `item_id` | 5048 皮肤 id，且 **<99999**（0x1869F，`cset lt`） | `get_isSkin 0x348a004` 的 `item_id < 0x1869f` |
| `item_type` | `2` | `get_isSkin` 只认 2 |
| `pool` | `"1"`（字符串；可 `"1"` 或含 1 的逗号串） | `BindToGashaBlack` 按 `,` 拆后逐段 Parse 与 `gasha_commonPool=1` 比较 |
| `exchange_cost` | `0` | 兑换券渠道不使用 |
| `is_exchange` | `0` | 同上 |
| `blackcard_exchange_cost` | `3`（黑卡张数） | 客户端 `RequestBlackCardExchange` 用 `itemData+0x30` 与 `blackCardExchange + blackCardPieces/10` 比较（`0x2fe66dc-0x2fe66f0`） |
| `is_blackcard_exchange` | `1` | `CheckSkinSource` 的门槛（`0x3489bf8-0x3489c04`） |

**选取规则（契约）**：
1. 遍历 5048，取 `skin_source==3`；
2. 排除 `is_hidden==1`；
3. 排除已拥有（`skin_with_user_info` 键）；
4. **不要** `id<1000`，**不要** `[:60]`；
5. `fit_gun` 不存在的（-1/-5）也可下发，客户端黑卡商店可显示；皮肤页只有对应人形才用得到；
6. 同一 SkinID 只保留一行（避免 `CheckSkinSource` 去重日志）。

### 6.4 `user_info.blackCardPieces / blackCardExchange` 镜像

L1 现状（本轮直接读 `l1.json`）：
- `user_info` **没有** `blackCardPieces`、`blackCardExchange`、`purchaseCoin`、`exchangeCoin` 四个键。
- 道具行：item 54（PieceBlackCard）= **270**，item 43（Skin_Exchange）= **5**。
- 服务端没有任何代码写这两个 user_info 键（`grep -rn blackCardPieces|blackCardExchange server/*.py` 只命中注释 `handlers.py:396`）。

客户端用法：
- `GunStateSkinPageController::RequestBlackCardExchange 0x2fe653c`：
  - `w20 = UserInfo.get_blackCardPieces()`（`0x2fe664c`）
  - `w21 = Data.GetInt(static,0)` = `BlackCardpiece_Num` = **10**（`0x2fe668c`；配置 `game_config_info.json:273-276`）
  - `w22 = UserInfo.get_blackCardExchange()`（`0x2fe66b4`）
  - `w26 = w20 / w21`（可换张数）
  - 比较 `w22 + w26` 与 `itemData+0x30`（cost）；不足 → MessageBox；足够 → ConfirmBox。
- `RequestExchangeBlackCard::SuccessJsonHandleData 0x2b15164`：
  - 本地按 `cost*10` 扣 `blackCardPieces`，或扣 `blackCardExchange`；
  - 再把 `[this+0x35]=1`、`[this+0x40]=1` 置位。
- `GashaponController::RefreshBlackCardNumber 0x3497bf0` 用 `purchaseCoin/exchangeCoin/blackCardExchange/blackCardPieces` 四个值刷文本。

**契约**：登录 `user_info` 至少下发：
- `blackCardPieces` = item 54 的数量（或客户端初始化时从 item 54 同步；二选一但必须与 item 54 一致）
- `blackCardExchange` = 玩家持有的黑卡张数（item 43 数量，或与客户端本地口径一致的计数器）
否则黑卡页四个数字为 0，兑换按钮判定“张数不足”，表现为黑卡渠道不可用。**“blackCardExchange 到底等于 item 43 还是独立计数器”未在客户端密文方法中确认，标 unconfirmed；本轮只确认 L1 缺键且客户端会读。**

### 6.5 黑卡兑换响应

- 家具兑换：`Dorm/black_exchange` 返回 `{"dorm_with_user_id": <新家具实例id>}`，客户端 `RequestExchangeBlackCard::SuccessJsonHandleData` 读一个 int 键（`0x2b15208-0x2b15228`）作为 `this+0x44`，随后本地扣黑卡。服务端现有 `dorm_black_exchange` 返回该键（`handlers.py:1855` 附近），路径正确。
- 皮肤兑换：`GunStateSkinPageController::RequestBlackCardExchangeRewardHandle 0x2fe6a80` 读 `response` 的 `+0x38` 对象，要求 `[obj+0x18]==2`（item_type=2），取 `obj+0x14` 作 item_id，到 `Data.dicGift` 查 `Gift`，`Gift::GetGift(+1)`，然后刷新皮肤页。**它不是直接读 `skin_with_user_info`**，而是加一份“皮肤礼物”；这与商城皮肤礼包的“送给人形才解锁”链路一致。具体响应键名在密文方法里，标 unconfirmed；如果服务端 `Dorm/black_exchange` 只回 `dorm_with_user_id`，皮肤兑换的客户端逻辑会拿不到这个对象。建议实现前用实机抓包/运行时 dump 确认。

---

## 7. 商城皮肤礼包：购买 → 送礼 → 解锁

### 7.1 数据关系（verified）

- `mall_info`（4609 行，`server/data/stc/mall_info.json`，客户端 5080.stc 同源）字段：`skin`（int）、`gift`（字符串 `"id-数量"`）、`prize_id`、`item_ids`。
- 只有 **1 行**的 `skin` 非 0：mall id 405 / type 8 / skin 205；而 5048 id 205 的 `skin_source=0`。**`mall_info.skin` 不是商城皮肤渠道的主字段**。
- 真正的商城皮肤礼包走 `gift`：5087 的 `skin` 列 = 皮肤 id，`poster` 是图标 id。例：
  - 5087 id 1：`skin=1`、`poster=30001`、`code=gift_bundle_halloween_PM`、`favor=50000` → 解锁 5048 id 1。
  - 5087 id 302：`skin=302` → 5048 id 302（source1）。
  - 5087 id 4/8/303/308/406/605/807/1102/1108/1403/508/506/507 同理。
- 本轮映射：5087 中 `skin>0` 的行 890 条；mall_info 的 `gift` 并集有 223 个 gift id；219 个 `skin_source==1` 皮肤中 **189 个**至少有一个 5087 skin-gift 被 mall_info 出售；**30 个没有**（清单见 §0/§7.2）。
- `skin_source==1` 的 30 个未覆盖皮肤：207、209、210、546、547、548、549、587、588、589、590、591、592、593、594、8602、8603、10001、10004、10005、10007、10008、10902、11206、11609、50001、50002、50003、50004、50005。

### 7.2 购买链路

1. 客户端 `Mall/gemToGiftbag`（`MallGood::Buy`/`RequestBuy`）→ 服务端 `handlers.py:5360`。
2. 服务端 `_grant_good`（`handlers.py:5336-5357`）当前：
   - `item_ids` → `state.add_item`
   - **`gift` → `state.add_item`（错误！）**
   - `prize_id` → `_grant_prize`
3. 客户端 `MallGood::RequestBuyGoodHandle 0x380a090`：
   - 只把 `status==1` 当成功；
   - 若响应有 `prize` 数组，逐项 `Package::GetPackage` 做展示（`0x380a1b0-0x380a254`）；
   - 然后**本地扣钻石**（`0x380a37c-0x380a3ec`）；**不会本地加礼物/解锁皮肤**。
4. 因此服务端必须把 `gift` 落到 **`gift_with_user_info`**（5087 礼物库存），不能落 `item_with_user_info`。参考邮件/奖池的正确口径：`_grant_package` 对 `gift` 调 `_chess_grant_gift`（`handlers.py:3898-3901`）；`_grant_good` 应复用同一函数。

### 7.3 解锁链路（5087 gift.skin 本地开）

1. 玩家在宿舍/人形页把该礼物送给人形 → 客户端 `RequestSendGift` → 服务端 `Dorm/giftToGun`（`handlers.py:23394-23439`）。
2. 服务端当前只做：
   - `_gift_consume(d, item_id, num)` 扣 `gift_with_user_info`；
   - `_favor_add(gun, 5087.favor * num)`；
   - 返回 `gun_with_user_info/gift_with_user_info/item_with_user_info/user_info`。
3. 客户端 `RequestSendGift::SuccessJsonHandleData 0x2629434`（**本地**）：
   - 读一个数组键 → 对每个 int `GameData.SetItem(id, 1)`（只在未持有时）；
   - 读一个 int 键 → `GF.Battle.Gun.set_favor(current + value)`；
   - 读一个 int 键 → `Furniture` 构造（家具礼物）；
   - **0x2629b24-0x2629cc0（本轮重新逐指令复核，修正上一版方向）**：
     - `0x2629b24 ldr x20,[x8,#0x360]`：目标不是字典，而是 `GameData+0xb8+0x360` 的**皮肤列表**；`0x2629b30-0x2629b50` 用 `this` 建谓词委托；`0x2629b74 bl 0x58202d4`（无符号名，按调用形状是 `List<T>.Exists(Predicate<T>)`）返回 bool。
     - `0x2629b80 tbz w0,#0,#0x2629bbc`：**true（谓词命中，皮肤已在 +0x360 列表）→ 0x2629b84 分支**：`UserInfo.get_blackCardExchange 0x377f8f0` → `+1` → `UserInfo.set_blackCardExchange 0x377f99c`（`0x2629bac-0x2629cb8`）。
     - **false（不在列表）→ 0x2629bbc 分支**：取 `[b8+0x338]` 字典（`0x2629be0`）和 `[b8+0x360]` 列表（`0x2629bdc`），用 `this+0x40→+0x18→+0x30`（5087.skin）到 `+0x338` 查表（`0x581ffd4`，调用形状为 `Dictionary.TryGetValue`）→ `GunSkin::.ctor 0x2c91618` → `List.Add 0x582006c` 加进 `+0x360` → `strb #1,[this+0x4c]`（`0x2629c54-0x2629c84`）。
     - 因此：**已拥有 → blackCardExchange+1（重复皮肤补偿）；未拥有 → 加 GunSkin**。`+0x338` 只是 false 分支解析皮肤信息的字典，不是谓词目标。服务端规则“未拥有→add_skin、已拥有→blackCardExchange+1”不变，但证据链按此修正。
   - 最后 `Gift::GetGift(-1)` 本地扣 1 份礼物。
4. **契约**：`5087.skin` 是 **客户端本地解锁**，服务端不需要在 `Dorm/giftToGun` 响应里发 `skin` 数组；但服务端必须在同一事务里持久化：
   - 未拥有该 skin：`state.add_skin(d, 5087.skin)`（`server/state.py:165-173`）
   - 已拥有该 skin：`user_info.blackCardExchange += 1`（镜像见 §6.4）
   - 扣礼物、加好感照旧。
   否则重登后皮肤消失/黑卡数回退（客户端只在本次会话内加）。**“未拥有/已拥有”的判定以服务端 `skin_with_user_info` 为准；客户端分支方向已复核：已拥有（+0x360 列表谓词命中）→ blackCardExchange+1，未拥有 → 本地加 GunSkin。**
5. `Gift::GetGift 0x274ec38` 负责把 5087 id 映射到 `gift_with_user_info` 行；它按 gift id 聚合，创建 `Gift{id, num}`。服务端既有口径（`_gift_consume` 与 `_chess_grant_gift`，均读写 `gift_with_user_info`）和已验收的兵棋礼物行为都把礼物库存放在 `gift_with_user_info`；`GetGift` 的聚合逻辑与该口径一致。

### 7.4 黑卡皮肤兑换 vs 商城皮肤礼包

| 渠道 | 服务端入口 | 客户端拿到什么 | 解锁方式 |
|---|---|---|---|
| 商城（source1） | `Mall/gemToGiftbag` → `_grant_good` | 5087 礼物（`gift_with_user_info`） | 玩家送给人形 → 客户端本地加皮肤（§7.3） |
| 采购（source2） | `Dorm/gasha_draw` / `Dorm/gasha_exchange` | 家具/皮肤兑换券；皮肤直接 `add_skin`（`handlers.py:1756-1777`） | 服务端 `skin_with_user_info`，客户端登录读取 |
| 黑卡（source3） | `Dorm/black_exchange`（家具）/ 皮肤页 `RequestBlackCardExchange` | 家具回 `dorm_with_user_id`；皮肤期望一个 item_type=2 的 prize/gift 对象（§6.5） | 客户端 `Gift::GetGift(+1)` 加礼物，再按 §7.3 送人形解锁；服务端需持久化 |

---

## 8. 实机验收清单（按本轮契约）

> 以下每条都必须在本轮之后用 MuMu 实机跑；本轮只完成取证，未跑实机。

1. **收集串**：登录后 `gun_collect` 与 `gun_with_user_info` 的 gun_id 并集相等（允许历史多出）；重点看 1006/1008/20029。
2. **图鉴新人形**：逐个打开 399-425 + 1042-1046；看名称（不是 `gun-1xxxxxxx` 原文）、编号、type、大立绘、spine、六维、效果格、`extra` 三段文本；背景为空的 10 个看是否落默认背景。
3. **语音**：点 400 M1851N（PC 有语音但 Android CDN 无）与 407 HTI（PC 无语音），确认是否 NRE/静音；crashlog 不应新增 `GunStateController.PlayVoice`。
4. **skin_source 按钮**：找一个 source1（如 302）、source2（如 10606）、source3（如 1205 或 3）皮肤，分别确认右侧是商城/采购/黑卡按钮；source0 不显示渠道按钮。
5. **黑卡货架**：`Dorm/gasha` 响应 `reward_list` 中 pool 含 1 的 skin 行应覆盖全部未拥有 source3（≥403 行，而不是 29）；同一 SkinID 不重复；客户端黑卡页能翻到 MP5 1205/1903 等 id>=1000 的皮肤。
6. **黑卡兑换**：`user_info.blackCardPieces/blackCardExchange` 登录值 = item54/item43；兑换后客户端与服务端两边数字一致；重登不回退。
7. **商城皮肤礼包**：买 mall 128（gift 1-1）→ `gift_with_user_info` 应出现 gift 1；不要出现 item 1。送 M1911 → 未拥有时 `skin_with_user_info` 出现 skin 1；已拥有时 `blackCardExchange+1`；重登保持。
8. **回归**：`verify_plan2.py`、`verify_manifest_full.py`、`manifest_diff.py`、py_compile；服务端重启；`requests.log` 无 500/重复重试。

---

## 9. 仍未定（unconfirmed / 需要 Phase 0 继续）

1. `GunStateSkinPageItem::InitSkin 0x2e2fe44` 是磁盘密文，`skin_source→itemData+0x1c` 的赋值未能直接读出；目前只有结构布局 + switch 推断。建议实机 dump 或用 IL2CPP 解密工具补证。
2. 语言包（`langcache_327.dat`）的完整键表不是明文；本轮只在 PC `langcache_327.dat` 解密文本里找到部分新人形 `extra` 值（P50/SIG CROSS/Unica 6/LR-300/FM24/M1851N），**不能证明所有新人形的 `gun-1/4/5/6` 键都存在**。若实机显示 `gun-1xxxxxxx` 原文，就是缺键。
3. Android 端语音是否完全缺失：`server/data/cdn/android3060` 有 0 个 `.acb.bytes`，但客户端可能从 APK/其他目录加载；需要用请求日志/实机确认。
4. `user_info.blackCardExchange` 的准确语义（item 43 数量 vs 独立计数器）未从密文 getter 读出；本轮只确认 L1 缺键且客户端读它。
5. `Dorm/giftToGun` 响应的精确键名：客户端 `RequestSendGift::SuccessJsonHandleData` 里的键都是 metadata usage 槽，静态解不出；当前服务端返回 `gun_with_user_info/gift_with_user_info/item_with_user_info/user_info`，需实机验证新道具/家具分支是否读得到。
6. 黑卡皮肤兑换的响应形状（`RequestBlackCardExchangeRewardHandle` 需要 item_type=2 的对象）与现有 `Dorm/black_exchange` 的 `dorm_with_user_id` 不一致；需抓包确认端点与键名。
7. `GunInfo::get_gunCamps` 空值默认串的字面量、以及非空时 `String.Concat` 的静态前缀，运行时槽未能静态解出；只能确认 5005 的值与 `resourceguncamps.ab` 的 GameObject 同名。

### 9.1 外部复核记录（不属于本契约，仅供路由）

本轮另复现 2 条 `FUSION_BATTERY_CONTRACT.md` 争议，均成立；本代理未修改该文件，应由对应方向代理处理：

- **keyscan 144219 能解析 3 个键名**：执行 `cd /d/claude/gf/gfserver && python tools/keyscan.py 144219` 输出
  `0x021696e8 KEY 'get_reward_type'`、`0x02169728 KEY 'get_reward_id'`、`0x02169768 KEY 'get_reward_num'`；`GF_META=final python tools/keyscan.py 144219` 同输出。故 FUSION 文档 §4b/§8-6 把这三个键标 unconfirmed 不成立（`surpluseBattleNum` 仍未被 keyscan 解析出）。
- **duplicateBattlefinish 不读 `surpluseBattleNum`**：反汇编 0x2169608 的 0x21697f4 `get_sangvisBpTotal` → 0x2169804 `ldr x25,[GameData+0xB8+0xAA8]` → 0x2169814 `ldr w25,[x25,#0x64]` → 0x2169830 `set_sangvisBpTotal(total - surplus)`；keyscan 144219 也没有输出该键。FUSION 文档 §4.2 把它当 `duplicateBattlefinish` 响应键是错的，应改为在 `+0xAA8` 对应对象/行上设置或先运行时定位。
