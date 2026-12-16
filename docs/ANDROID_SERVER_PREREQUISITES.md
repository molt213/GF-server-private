# 少女前线本地移植：服务端 / 客户端实现总览与安卓端部署前提

> 生成时间：2026-11-06
> 范围：`D:\claude\gf\gfserver` 全部服务端代码与数据、配套客户端逆向结论、历史 plan 与里程碑文档。
> 用途：作为「把服务端搬到 Android 上跑」的**前期事实底座**。第 10 章是部署前提，其余章节是它依赖的上下文。

## 证据等级约定

全文每条结论都标注等级，避免把推断当事实：

| 等级 | 含义 | 判据 |
|---|---|---|
| **A** | 实机验收 | 模拟器里点出来、`requests.log` / `l1.changes.log` / 截图可对账 |
| **B** | 确定性脚本验证 | `py_compile`、行为自检、审计脚本、逐字节比对，退出码或断言可复现 |
| **C** | 代码 / 日志 / 反汇编推断 | 有出处（文件:行、地址、日志行），但没有端到端跑通 |
| **D** | 假设 | 尚未验证，写明验证方法 |

> 本文所述「服务端」均指本项目自研的 `gfserver`；「客户端」指官方国服安卓包 `com.sunborn.girlsfrontline.cn`（Unity 2018.4 IL2CPP），必要时提到 Steam 继承版 PC 客户端作为对照。

## 目录

| 章 | 内容 | 读者 |
|---|---|---|
| 1 | 现状一页纸（关键数字 / 能做到什么） | 所有人 |
| 2 | 全链路架构（含一张拓扑图） | 所有人 |
| 3 | 客户端侧掌握程度（构建、元数据、资产、Lua、解析陷阱） | 要改客户端行为的人 |
| 4 | 协议层（登录链、信封、响应铁律、302 端点总表） | 要加/改端点的人 |
| 5 | 服务端实现（文件、端口、路由、状态层、日志、依赖、**平台绑定清单**） | 要移植/运维的人 |
| 6 | 已实现的业务模块（逐模块的响应硬要求） | 要复刻/排障的人 |
| 7 | 资源与内容管线（STC、清单、重打包、HE、shader、UI） | 要动资源的人 |
| 8 | 历史 plan 与里程碑（含被推翻的结论） | 想避免重复踩坑的人 |
| 9 | 已知缺口与未验收项 | 接手的人 |
| **10** | **安卓端部署前提（本文重点：形态、改造点、验收、风险）** | **做安卓化的人** |
| 11 | 工具链与回归门禁 | 所有人 |
| 12 | 附录（路由全表 / 逆向速查 / ID 速查 / 术语 / 文档索引） | 查阅 |

---

# 1. 现状一页纸

## 1.1 一句话

一套**纯 Python 标准库**实现的 HTTP/HTTPS 本地移植，通过 hosts 劫持把官方客户端的 9 个域名指到本机，接管登录、版本闸门、302 个业务接口与全部静态资源下发；客户端本身不改包，只改设备侧 hosts 与证书信任。目前已把主界面、战斗、宿舍、商城、收归、探索、前线协议等主要系统跑到可用，资源侧 11 GB 全部本地化。

## 1.2 关键数字（2026-11-06 实测）

| 项 | 数值 | 出处 |
|---|---|---|
| 已注册业务路由 | **302** 个 `@handler(...)` | `grep -c '^@handler(' server/handlers.py` |
| `handlers.py` 体积 | 1,384,780 B（约 1.32 MB，单文件） | `ls -la server/handlers.py` |
| `gfserver.py` | 64,343 B | 同上 |
| 状态层 `state.py` | 6,794 B | 同上 |
| 信封加密 `gfcrypto.py` | 4,287 B | 同上 |
| 兵棋网关 `chess_gateway.py` | 103,052 B（独立进程，asyncio） | 同上 |
| 玩家存档 `l1.json` | 2,647,395 B，**115 个顶层块** | `python` 读 JSON 统计 |
| 静态表 | 140 个 JSON，30 MB | `server/data/stc/` |
| 资源 CDN | **11 GB，9,968 个文件** | `server/data/cdn/` |
| 玩家内容目录 | 30 MB | `server/content/` |
| 日志 | 65 MB（requests 30 MB / crashlog 12 MB / stdout 7.2 MB / chess 2.4 MB） | `server/logs/` |
| 工具脚本 | 176 个 Python | `tools/*.py` |
| 监听 | `127.0.0.1:80`（HTTP）+ `127.0.0.1:443`（TLS）+ `0.0.0.0:19711`（兵棋） | `gfserver.py:273-275`、`handlers.py:28664` |
| 依赖 | **零第三方库**，全部标准库 + 5 个本地模块 | 见 5.8 |
| Python | 宿主 3.14.0；脚本声明 3.8+ | `start_server.bat` 注释 |

## 1.3 这套东西能做什么（模块级）

已验证可用（逐项见第 6 章）：登录/建号、主界面、编队与装备、人形/装备/妖精建造、修理、后勤、战斗（含夜战、盟军回合、结算、中断续战）、模拟作战、前进营地探索、情报中心、据点总览、宿舍（家具/采购/电池/好感/送礼）、商城（钻石/礼包/兑换）、黑卡商城、前线协议、收归行动（捕获/开发/兑换）、仓库开箱、邮件、任务/成就、签到、限时活动、兵棋（部分）。

---

# 2. 全链路架构

```
┌───────────────────────────── Android (MuMu, x86_64, root) ─────────────────────────────┐
│  官方客户端 com.sunborn.girlsfrontline.cn (Unity 2018.4, IL2CPP, 易盾)                   │
│      │                                                                                  │
│      │ 1) DNS 被 /system/etc/hosts 改写（9 个域名 → 10.0.2.2，宿主机回环）                │
│      │ 2) TLS 信任我们自签 CA（装进 conscrypt/apex + zygote 命名空间 + 旧 store）         │
│      ▼                                                                                  │
│  QEMU SLIRP: 10.0.2.2 == 宿主机 127.0.0.1                                               │
└──────────────────────────────────────┬──────────────────────────────────────────────────┘
                                       │ HTTP :80 / HTTPS :443（同一进程两个 listener）
┌──────────────────────────────────────▼──────────────────────────────────────────────────┐
│ gfserver.py  ThreadingHTTPServer ×2                                                      │
│   ├─ Host/CDN 分流：/image/ /activity/ /comic/ /android3060/*.ab … → serve_android_file  │
│   ├─ /index.php?c=game&a=newserverList        → 服务器列表（transit XML/JSON）            │
│   ├─ /passport/web/index.php                 → MicaSDK 假登录（任意账号）                 │
│   ├─ /index.php/<wid>/Index/getUidEnMicaQueue → 队列协议（"yundoudou" 固定密钥信封）      │
│   ├─ /index.php/<wid>/<Ctl>/<Act>            → handlers.py 302 条路由 → 会话 sign 信封    │
│   └─ 其余                                      → 记日志 + 404                             │
│                                                                                          │
│ handlers.py ──> state.py（l1.json 原子改写 + 变更日志）                                   │
│             ──> data/stc/*.json（mtime 热加载）                                          │
│             ──> data/cdn/（11 GB 资源 + 清单 + stc zip）                                  │
└──────────────────────────────────────────────────────────────────────────────────────────┘

旁路：chess_gateway.py  :19711 (asyncio WebSocket) —— 兵棋实时对战；客户端被要求连 10.0.2.2:19711
```

## 2.1 为什么这套架构对「搬到 Android」很关键

1. **服务端只依赖 TCP 端口和文件系统**，没有注册表、没有 Windows API、没有第三方二进制 → 移植面主要是路径与权限，不是逻辑。
2. **目前「服务端在 PC、客户端在模拟器」**，靠 SLIRP 的 `10.0.2.2` 回环。一旦服务端跑在 Android 内部，这个地址要整体改成 `127.0.0.1`（见 10.3）。
3. **11 GB 数据是最大迁移成本**，不是代码。
4. **80/443 是特权端口**：Android 上非 root 应用不能绑，root 或改端口+重定向是二选一（见 10.3）。

---

# 3. 客户端侧：我们掌握到什么程度

> 这一章是「服务端为什么必须这样写」的原因。客户端的硬约束直接决定了服务端的响应形状。

## 3.1 构建与保护

| 项 | 结论 | 等级 |
|---|---|---|
| 引擎 | Unity 2018.4.x，IL2CPP，ARM64/x86_64 双 ABI | A |
| 代码保护 | 部分方法体磁盘加密（按方法），静态 `dis` 返回 0 行；需从 `/proc/<pid>/mem` 按页 dump 再反汇编 | A |
| 反作弊 | 网易易盾内核态组件；不修改 APK 是刻意的规避（改包会触发完整性校验） | A |
| 资源加密 | bundle 无 TypeTree，部分 bundle 字节被改过；PC→Android 重打包时按平台字段重建 | A |
| 协议 | HTTP/JSON + `AC.AuthCode` 信封（Discuz authcode 变体），**不是**国际服的 TCP 二进制 | A |

## 3.2 IL2CPP 元数据与方法表（读客户端代码的前提）

- v21 fork 布局：`methodIndex@20` 是**全局方法表下标**；真表在 `0x76bd3b8`，143,140 项；`0x766d400` 的旧数组已证伪。等级 A（`gf-il2cpp-method-table`）。
- `metadata` 已解出，字段类型覆盖率 97.5%（两个 ABI 互补后）；余下 2.49% 在 `.rodata` 被保护。等级 B。
- 磁盘 metadata 有 2048 条字面量损坏（键名乱码），运行时内存里是好的：`adb root` + `/proc/pid/mem` dump → `fix_literals.py` 生成 `metadata.memfix.dat`，用 `GF_META=memfix` 加载。等级 A。
- 字符串布局：`Il2CppString` 的字符区在 `+0x14`（不是早期假设的别处）——所有内存取字符串的工具都以此为准。等级 A。

**工具三件套**（读客户端行为的日常入口）：

| 工具 | 输入 | 输出 |
|---|---|---|
| `tools/findmethod.py` | 类名/方法名 | 全局 midx + metadata 下标 |
| `tools/dis_one.py` | **metadata 下标**（不是 midx！） | 反汇编；被加密的方法只回 2 行 |
| `tools/keyscan.py` | 方法 | 该请求/响应真正读写的 JSON 键名（按寄存器定义跟踪） |
| `tools/clsfields.py` | 类名 | 字段与枚举取值 |
| `tools/memread_va.py` | VA | 运行时内存内容（基址 `0x400023a00000`） |
| `tools/lit_slot.py` / `lit_slot --scan` | 方法 | 字面量槽位 → 直接读出客户端要的键名 |

## 3.3 资产层与 UI 层

- `resources.assets` 里有约 7 万个 UI 节点，含真实 RectTransform 布局值；但**屏幕 = 预制体数据 + 代码装配**，交互逻辑必须重写，元件必须用原版数据。这是硬性验收口径（用户要求「操作体验与原版完全一致」）。等级 A。
- 资产查找全部走**小写路径**：`LoadAssetAsync(path.ToLower())`。曾经做过 recase（把清单 pathKey 改回官方大小写）——方向对，但 recase 本身不能替代小写查找；正确做法是清单里同时保留官方大小写 + 客户端按小写命中。等级 A（`gf-client-asset-lookup-lowercase`）。
- 图标必须是 `Texture2D`，不是 `Sprite`；去重时保留 Sprite 会白块。等级 A。

## 3.4 Lua 热修层

- 32 字节循环 XOR，密钥 `lvbb3zfc…`，401 个文件可读。等级 B。
- 客户端启动会拉 `PatchList` 并热更；改包管线 = `patch_cdn_lua.py`（注意 `m_Script` 赋 `str` 的坑）+ `add-patch-entry` + `refresh_bundle_entry.py`。等级 A。
- **登录密码学不在 Lua 层**（曾假设在，已证伪）。

## 3.5 客户端的数据解析陷阱（决定响应必须怎么写）

| 陷阱 | 后果 | 等级 |
|---|---|---|
| `ConvertTimeStamp` 走 `Int32::TryParse` | 时间戳 > 2^31-1 直接解析失败 | A |
| `attendantN` 必须是字典 | 数组 → 登录异常 | A |
| `mission_act_info` 必须是**扁平记录** | 套一层 id → 登录弹「解析失败」 | A |
| `spot_act_info` 我方行必须 `belong:1` | 缺键=0=第三方黄 | A |
| 响应必须 `CheckONE`（明文 `[]` / 特定单对象）的端点 | 回错 → 弹窗「关闭」会重启客户端 | A |
| 客户端会丢弃清单里 `hashCode==0` 的行 | 3911 行曾因此不加载 | A |
| 部分响应必须 `#` + gzip 信封 | 挂明文 ack → `JsonData` 异常 | A |

---

# 4. 协议层

## 4.1 域名与版本闸门

设备 `hosts` 被改写的 9 个域名（`device_prep.bat` 原文）：

```
gf-cn.cdn.sunborngame.com
gfcn-transit.gw.sunborngame.com
gfcn-transit.ly.sunborngame.com
gfcn-transitheart-gw.sunborngame.com
gfcn-game.gw.merge.sunborngame.com
gf-report-data-jp-api.sunborngame.com
gf-report-data-cn-api.sunborngame.com
gf-cn.oss-cn-beijing.aliyuncs.com
gf-cn.oss.aliyuncs.com
```

- OSS 两个域名**必须**一起改：缺了它们，客户端清单拉取会打到真阿里云 → TLS 失败 → 回退 APK 内置官方清单 → 用官方哈希校验我们的改包 → 无限重下 9.7 GB。这是 2026-10-17 定案的根因。等级 A。
- 版本闸门：`client_version=0` 恒过；XML 字段名 `client_version / top_client_version / version_desc / platform / notice_url / update_start_time / update_end_time` 与官方现行一致。等级 A。
- 服务器列表 `serve_serverlist()` 已经发 1000/1001 两条但都指向 1000；多世界/多存档的杠杆就在这个函数。等级 C。

## 4.2 登录链（顺序固定）

冷启动到主界面的**暖登录**实测序列（等级 A）：

```
POST /1000/Index/version                 # 明文、无鉴权
POST /1000/Index/getUidEnMicaQueue       # 移动：换 uid/sign（PC 走 getUidPC）
POST /1000/Index/index                   # 玩家全量数据（131 KB / 88 blocks）
Friend/dormInfo → Manual/ReadList → Index/achievement
Sangvis/gasha → Index/downloadSuccess → Battlepass/index
Mall/staticTables → Index/home
```

1. **版本闸门** `Index/version`：body `=&req_id=<unixtime><5位seq>`；响应键 `now / today_zero / month_zero / next_month_zero / timezone / data_version / client_version / ab_version / is_kick / weekday / authentication_url`。live 值：`timezone=Asia/Shanghai`、`data_version=f663fa6a…`、`client_version=30810`、`ab_version=190110`。等级 A。
2. **服务器列表** `GET /index.php?c=game&a=newserverList` → transit 列表（`recommended` 必须是整数，见 4.4）。
3. **SDK 登录** `POST /passport/web/index.php`（`c=user&a=login`，`user_passwd=md5(密码)`）→ 假登录，任意账号可进；响应必须给全 `open_id/token/long_token/is_guest/is_real/...`，`is_guest`/`is_real` 走 `Integer.parseInt`，缺字段直接崩。
4. **换凭据** `POST /index.php/<wid>/Index/getUidEnMicaQueue`：请求是明文表单 `openid=&sid=&req_id=`；响应 `"#" + base64(AuthCode)`，固定密钥 `yundoudou`，载荷 gzip JSON `{"uid","sign":"<32hex>","is_username_exist":true}`；**老号必须 `true`**。
5. 之后所有业务请求带 `uid` + 会话 `sign`；响应信封密钥 = 会话 `sign`（客户端存在 `ConnectionController.statics+0x28`，uid 在 `+0x30`）。

要点：**登录前的响应跨会话共享固定密钥**（`yundoudou`），所以可用；登录后必须换会话 sign，否则客户端解不开。本地移植的 sign 是确定性派生 `sha256("gfserver:"+openid)[:32]`，不落盘、跨重启稳定。等级 A。

## 4.3 `AC.AuthCode` 信封（服务端实现口径）

`gfcrypto.py` 已实现，算法逐字如下（等级 A，`gf-outdatacode-envelope`）：

```
md5key   = md5_hex(key)
keyb     = md5_hex(md5key[16:32])
keya     = md5_hex(md5key[0:16])
cryptkey = keyb + md5_hex(keyb)
exp10    = str(now + expiry)                  # 默认 expiry=3600
sign16   = md5_hex(body + keya)[0:16]         # 覆盖 26 字节前缀之后的原始字节
cipher   = base64(RC4(exp10 + sign16 + body))
```

响应侧两种形态：
- 普通：`AC.AuthCode.Decode(text, sign)`
- 带 `#` 前缀：`AC.AuthCode.DecodeWithGzip(text[1:], sign)` —— 载荷是 gzip 后的 JSON。

判定出处：`SDKAdapter::RequestGetUIDWithTokenHandle` 反汇编。等级 A。

### 4.3.1 线格式与生命周期

- 请求：`uid=<uid>&outdatacode=<urlenc b64>&req_id=<unixtime><5位seq>`（等价 `unixtime*1e5+seq`）；参数加密变体用 `signcode`。
- 响应：`#` + 无填充 base64；普通端点去掉 `#` 再 decode，**明文 ack 端点没有 `#`**。
- 信封 **3600 秒过期**：日志里的旧 `outdatacode` 不能复用，每次现造 `gfcrypto.encode_json_text(...)`。等级 A。
- `req_id` 含 unix 秒 → 每条密文前 10 字节（`exp10`）是已知明文；这也是早期误以为「有固定 12 字节前缀」的来源。
- 每会话所有 payload 的前 8 字节密文相同（流密码不扩散），不要据此推断 token header。
- HTTP 特征：`application/x-www-form-urlencoded`、明文 HTTP、无 cookie、每请求新 TCP；官方头 `X-Powered-By: PHP/7.0.13`、`X-Unity-Version: 2018.4.36f1`。

## 4.4 响应形状的通用铁律

1. `Err_No` 语义务必按端点：多数 `Err_No=100` 表示「有数据」，`0` 表示空/跳过。发错客户端整段不执行（小电视横幅、banner 都是这个坑）。等级 A。
2. 有些端点必须回**明文**（不走信封），例如 `Gun/exchangeTeam`、`Fairy/teamFairy`、`Squad/*` 的若干写操作——客户端 `CheckONE` 直接比字节。等级 A。
3. 有些端点必须回**空数组 `[]`** 而不是 `{}`，或反之（`Dorm/change` 必须回 `{"all_favorup_gun":[],"all_favorup_sangvis":[]}`；`Gun/like` 必须 `CheckONE`）。逐条见第 6 章。
4. 数值一律**字符串**（L1 存档里 `life`/`number`/`mp` 都是 str），客户端会 `Int32.Parse`；给 int 有时能过，但不要赌。
5. 布尔在部分字段要 `0/1` int，部分要 `true/false`；以该端点的实抓样本为准。
6. `newserverList` 的 `recommended` 必须是**整数**：客户端走 `Convert.ToBoolean(Convert.ToInt32(text))`，发 `"True"` 抛 `FormatException` → 弹「获取服务器列表失败」。等级 A。
7. `user_protocol` 每条是 `hashcode#isConfirm#url#标题`，按 `#` split 后必须 **>3 段**，url 必须是**合法 URI**（M1 的 `hash#false#url#标题` 直接 `URISyntaxException` → 登录活动秒关）；协议页还要下拉到底才能勾选。等级 A。
8. live 网关错误格式是 `error:<code>|<中文>。`（`error:203|参数错误`），passport 错误格式是 `{"Err_Msg":…,"Err_No":…}`（`Err_No=101` = 用户不存在）——两套别混。等级 A。

## 4.5 端点总表（302 条，按模块分组）

> 完整名单见附录 A；下表是**实测**的路由数（`grep '^@handler' | cut -d/ -f1 | uniq -c`，合计 302）。

| 模块 | 代表端点 | 路由数 |
|---|---|---|
| `Mission/*` 战斗/关卡 | `startMission`、`teamMove`、`startEnemyTurn`、`battleFinish`、`abortMission` | **41** |
| `Gun/*` 人形 | `developGun`、`teamGun`、`fixGuns`、`eatGun`、`preset` | **34** |
| `Friend/*` 好友 | `list`、`setCard`、`visit`、`teamGuns` | **34** |
| `Index/*` 首页/账号/杂项 | `home`、`attendance`、`gameSetting`、`recoverSsoc` | **28** |
| `Dorm/*` 宿舍 | `list`、`change`、`gasha`、`black_exchange`、`get_data_cell` | **25** |
| `Sangvis/*` 收归 | `gasha`、`gashaDraw`、`developChip`、`advance` | **23** |
| `Equip/*` 装备 | `develop`、`gunEquip`、`eatEquip`、`preset` | **19** |
| `Fairy/*` 妖精 | `develop`、`teamFairy`、`eatFairy`、`skillUpgrade` | **16** |
| `Squad/*` 重装部队 | `train`、`strengthen`、`upSkill`、`finishSkill` | **13** |
| `Explore/*` 探索 | `start`、`cancel`、`getMallList`、`buy` | **9** |
| `Vehicle/*` 载具/据点 | `exchangeEnergy`、`taskInfo`、`teamUp`、`upgradeComponent` | **7** |
| `Chess/*` 兵棋 | `index`、`gashaDraw`、`setTeam`、`log` | **7** |
| `Automission/*` 自动作战 | `startAutoMission`、`quickAutoMission` | **7** |
| `Daily/*` 日常/灰域 | `index`、`resetMap`、`startPlan`、`finishPlan` | **6** |
| `Chip/*` 芯片 | `addChip`、`strengthen`、`change`、`retire` | **6** |
| `Mall/*` 商城 | `staticTables`、`gemToItem`、`gemToGiftbag` | **5** |
| `Outhouse/*` 设施 | `establish_build`、`establish_upgrade` | **4** |
| `Operation/*` 大型作战 | `startOperation`、`finishOperation`、`abortOperation` | **3** |
| `Battlepass/*` 前线协议 | `index`、`getBonus`、`getAllBonus` | **3** |
| `Giftbox/*` 仓库 | `open`、`checkOverTime` | **2** |
| `test/*` 调试 | `dailyMapRouteList`、`mapRouteSetCheck` | **2** |
| 其他单条 | `Manual/ReadList`、`Fetter/orgInfo`、`Event/letterIndex`、`UnlockChip`、`UpgradeChip`、`UpgradeChipList`、`EstablishUpgradeStart`、`EstablishUpgradeEnd` | **8** |

---

# 5. 服务端实现

## 5.1 文件与职责

| 文件 | 行数级 | 职责 |
|---|---|---|
| `server/gfserver.py` | 1,156 行 | HTTP/HTTPS 双栈、路由分发、CDN 文件服务、信封封装、日志 |
| `server/handlers.py` | 29,976 行 / 1.32 MB | 302 个业务处理器 + 静态表加载 + L1 读写辅助 |
| `server/state.py` | 192 行 | L1 原子写、变更日志、玩家时钟、资源/道具/皮肤记账 |
| `server/gfcrypto.py` | 122 行 | `AC.AuthCode` 编解码（含 gzip 变体） |
| `server/chess_gateway.py` | 2,323 行 | 兵棋实时对战 WebSocket（asyncio，独立进程） |
| `server/fixcost.py` | 6.7 KB | 建造/开发消耗计算（读 STC） |
| `server/daily_data.py` | 87.5 KB | 灰域/日常地图数据生成 |
| `server/content/` | 30 MB | 玩家存档、邮件、商城、公告、横幅 |
| `server/data/stc/` | 30 MB / 140 表 | 静态配置表（mtime 热加载） |
| `server/data/cdn/` | 11 GB / 9,968 文件 | 资源包、清单、stc_package.zip、图片、漫画 |
| `tools/` | 176 个脚本 | 资源构建、清单校验、逆向、审计、验收 |

## 5.2 启动、端口、证书、单实例

`gfserver.py:main()`（等级 B，代码可读）：

```python
BIND_HOST  = "127.0.0.1"     # gfserver.py:273
PORT_HTTP  = 80              # :274
PORT_HTTPS = 443             # :275
```

- 两个 `ThreadingHTTPServer` 各起一个 daemon 线程；HTTPS 那个用 `ssl.SSLContext(PROTOCOL_TLS_SERVER)` 包 socket，证书固定为 `server/certs/server.crt` + `server.key`。
  - 实测：`server.crt` 与 `gf_full.crt` **字节相同**（md5 `ecbdcbce…`）；CA `c05d588b.0` 与 `gf_ca.pem` **字节相同**（md5 `6579d66a…`）。等级 B。
  - 口径：证书是「同 subject + 同密钥」自签，不是 CA 签发的 leaf 链（原因见 10.4.3）。
- 设置了 `set_servername_callback(_sni_log)`，会把 SNI 记进日志——排查域名劫持时非常有用。
- `GfServer.allow_reuse_address = False`（`gfserver.py:1083-1087`）：**故意**关掉 `SO_REUSEADDR`。Windows 允许两个进程绑同一端口，两个 gfserver 会各写各的 `l1.json`，数据会互相覆盖。关掉后第二个实例在 `bind()` 就失败。
- `start_server.bat` 在启动前用 PowerShell `Get-NetTCPConnection -LocalPort 80,443 -State Listen` 做同样的守卫，并用 `start /min cmd /c "python gfserver.py >> logs\server_stdout.log 2>&1"` 后台起进程，10 次轮询 80 端口确认 ready，最后 `call device_prep.bat`。

## 5.3 路由与信封

`Handler._do_route()`（`gfserver.py:499`）是唯一入口，按**路径前缀 + Host + query/body 参数**分流：

| 条件 | 处理 | 数据源 |
|---|---|---|
| `/image/` | `serve_cdn_file` | `data/cdn/` 白名单（只做 basename 查表，不拼路径） |
| `/cartoon/` | `serve_cdn_file`（缺号回退 `background20220825.png`） | 加载屏四格漫画 1..19（缺 3） |
| `/activity/` | `serve_cdn_file` | 限时活动横幅真件 |
| `/manual/` | `serve_cdn_file` | 入职手册教程图 `<hash>_draw_<id>.jpg` |
| `/notice/` | `serve_notice` | `content/notice/`，只按 basename 查表 |
| `/battlepass/` | `serve_cdn_file` | 前线协议横幅 |
| `/gasha/` | `serve_cdn_file` | 宿舍采购横幅/海报 |
| `/comic/` | `serve_comic` | `data/cdn/comic/<chapter>/<page>.jpg`（10 章 × 4 页） |
| `/android3060/` | `serve_android_file` | 资源包（含 `%20` 解码） |
| `/data/stc_*.zip` | `serve_cdn_file("/stc_package.zip")` | 任意 data_version 都回同一份当前包 |
| Host = `gf-cn.oss-cn-beijing.aliyuncs.com` | `serve_oss` | OSS 配置（`ResConfigLocal` 等） |
| `a=newserverList & c=game` | `serve_serverlist` | 服务器列表（transit） |
| `/passport/` | `serve_passport` | MicaSDK 假登录 |
| `/index.php` | `serve_gateway` | 版本闸门 + 业务路由 |
| 其他 | 记 `-> 404 (unrouted)` | — |

- 业务路径形如 `/index.php/<wid>/<Ctl>/<Act>`，取 `Ctl/Act` 去 `handlers` 的注册表里查。
- 每个 handler 签名 `(uid, req) -> dict`，返回值由 `gfserver` 负责封 `AC.AuthCode`；handler 自己不需要关心加密。
- 未注册端点统一回 `{"gfserver_unhandled": "<Ctl/Act>"}`——这不是正式响应，是**诊断载荷**；客户端会拿它当数据取键然后报错，但 logcat/crashlog 会把真名打出来。这是补端点的标准手法。等级 A。
- 部分 handler 需要控制信封形态（`#`+gzip 或明文），通过返回特殊标记/直接写响应实现——改这类端点前先看同模块邻居。
- **文件服务只做「白名单表查找」，请求路径不参与磁盘拼接**——这是刻意的安全设计（防目录穿越），移植时不要改成 `os.path.join(dir, path)`。
- `date_time_string()` 与 `/Index/version` 的 `now` 同源：设了 `GF_CLIENT_NOW` 时 HTTP `Date` 头也平移到测试时刻。

## 5.4 状态层：`l1.json` 是唯一真相

`state.py` 的核心约定（等级 B）：

```python
L1_FILE = Path(r"D:\claude\gf\gfserver\server\content\player\l1.json")   # :18
L1_TMP  = ...                                                             # :19
L1_LOG  = Path(r"...\l1.changes.log")                                     # :20

def save(d, note=""):
    L1_TMP.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    L1_TMP.replace(L1_FILE)        # 原子替换，读者永远看不到半个文件
    L1_LOG.open("a").write("<时间> <note>\n")

def mutate(fn, note=""):           # 读-改-写 全流程持 RLock
```

- 存档 2.6 MB / 115 个顶层块，**每次写都是整文件重写**。这在 PC 上无感，在 Android 上是必须评估的成本（见 10.5）。
- `state.now()` 是**唯一时钟源**，支持 `GF_CLIENT_NOW` 测试钩子（把服务端时间整体平移并继续走秒）。默认关闭，正式部署不要设。
- 记账三件套：`add_res`（只写 `user_info`）、`add_wallet`（四资源同时写 `user_info` + `explore_info`）、`add_item` / `add_skin`。
  - **四基础资源以 `explore_info` 为准**：客户端顶栏/扣款是从 `explore_info` 重建的（`GameData::ReadUserInfo` 末尾 `DecodeExploreBalance` 覆盖 `user_info` 初值）。只改 `user_info` 会出现「顶栏不变」的假象。等级 A。
- `l1.changes.log` 是**验收的 ground truth**：每次抽卡/购买/建造都会写一行，格式稳定，工作流和我们自己的复核都以它为准。

## 5.5 静态表热加载

- `data/stc/<name>.json`，140 张，按 mtime 热加载；改文件即改游戏，不用重启。
- 表 id 与业务对应：`5000` 道具、`5005` 人形、`5008` 收归池、`5016` 关卡、`5051` 探索事件、`5079` 奖池、`5099` 收归赛季、`5100` 收归奖励、`5180` 到期盒。
- `stc_package.zip` + `stc_version.json` 是给**客户端**下发的版本化表包，改完必须改 `data_version` 让客户端重下（按 `stc_<version><md5>.zip` 取名）。等级 A。

## 5.6 资源下发与清单

- 清单文件 `ResConfigLocal`（`GF_MANIFEST` 环境变量可切 `ResConfigLocal.fulltrimmed.bak` / `.cleared.bak`）。
- `fileHash` = **SHA-1，必须大写**；`size` 必须与磁盘一致；改包必须 `resVison+1`，客户端启动会弹更新框重下差量。等级 A。
- 自补清单行的两条硬要求：`resName` 必须填（包内对象名+扩展名）；`pathKey` 目录段要按「普通版」条目改回官方大小写。自补 prefab 行还必须填 `hasCodes`（依赖资产码），否则跨包 PPtr 解成 null → 白块。等级 A。
- 校验闸门：`tools/verify_manifest_full.py` 必须全绿（曾 6321/6321），这是发布前的硬门。

## 5.7 日志体系

| 文件 | 内容 | 用途 |
|---|---|---|
| `logs/requests.log` | 每请求一行：时间、方法、Host、URL、body 大小、`local/tls` 标记、处理结果 | 验收主证据；判定「客户端到底发没发」 |
| `content/player/l1.changes.log` | 每次状态变更一行，带业务语义（如 `Sangvis/gashaDraw pick … area=[…] pick=ID`） | 数据正确性对账 |
| `logs/crashlog.txt` | 客户端 `Index/crashLog` 上报的异常 | 定位客户端 NRE 的第一现场 |
| `logs/server_stdout.log` | 启动、TLS SNI、异常栈 | 运维 |
| `logs/chess_gateway.log` | 兵棋连接与事件 | 兵棋排障 |

## 5.8 依赖

**运行期零第三方库**。`server/*.py` 的全部 import：

```
标准库：argparse asyncio base64 calendar datetime gzip hashlib json math os
        random re secrets ssl struct sys threading time traceback urllib.parse zipfile
        http.server  pathlib
本地：  handlers  state  gfcrypto  daily_data  fixcost
```

这对 Android 是**最好的消息**：只要有一个 CPython 3.8+ 运行时，`server/` 目录拷过去就能跑，不需要 pip、不需要编译扩展、不需要交叉编译。

## 5.9 平台绑定清单（移植必须逐条处理）

### 5.9.1 运行期硬编码绝对路径（**必须改**）

| 位置 | 内容 |
|---|---|
| `server/state.py:18` | `L1_FILE = Path(r"D:\claude\gf\gfserver\server\content\player\l1.json")` |
| `server/state.py:19` | `L1_TMP = Path(r"...\l1.json.tmp")` |
| `server/state.py:20` | `L1_LOG = Path(r"...\l1.changes.log")` |
| `server/handlers.py:320` | `_MAIL_PATH = Path(r"...\content\player\mail.json")` |
| `server/handlers.py:321` | `_MAIL_TMP = Path(r"...\mail.json.tmp")` |
| `server/handlers.py:15181` | `_BATTLE_STATE_PATH = Path(r"...\server\data\battle_state.json")` |
| `server/fixcost.py:36` | `STC = Path(r"D:\claude\gf\gfserver\server\data\stc")` |

注意：`handlers.py` / `gfserver.py` 的其余路径都是 `BASE = os.path.dirname(os.path.abspath(__file__))` 派生（`handlers.py:26-29`、`gfserver.py:36-42`），**只有上述 7 处是写死的**。这是移植改动量最小的一类：把 7 处换成 BASE 派生即可。

### 5.9.2 其他平台耦合

| 项 | 现状 | Android 影响 |
|---|---|---|
| 端口 | 80 / 443 | 非 root 不可绑；见 10.3 |
| 绑定地址 | `127.0.0.1` | 有利于「同机部署」；若要从别的设备连，需改 `0.0.0.0` |
| 证书 | `server/certs/server.crt` + `server.key`（同 subject + 同密钥自签，**不是** leaf 链）；CA `gf_ca.pem`，按 subject hash 命名 `c05d588b.0` | 证书文件可直接复用；装信任库的方法要换成 Android 侧手段 |
| 启动/运维 | `start_server.bat` / `stop_server.bat` / `device_prep.bat`（PowerShell + adb） | 全部作废，需要 shell/python 版启动器 |
| 设备准备 | `device_prep.bat`：改 hosts、装 CA 到 3 处、补 2 个 `.usm` 占位、可选推 boss 视频 | 若是**同机**部署，改 hosts 是必需项，CA 仍是必需项 |
| 客户端地址常量 | `handlers.py:28664` `CHESS_GATEWAY = "10.0.2.2:19711"`；`gfserver.py:710` `MY = "http://10.0.2.2"`；`gfserver.py:793` `http://10.0.2.2/passport/agreement` | 同机部署要改成 `127.0.0.1`，否则客户端连不上兵棋/协议页 |
| 文件锁 | 无锁文件，仅进程内 `RLock`；单实例靠 `SO_REUSEADDR=False` | Android 上同样有效；但要注意「应用被杀」会留下 `.tmp`（原子替换保证不会读到半个文件） |
| 原子替换 | `L1_TMP.replace(L1_FILE)`（`os.replace`） | **临时文件必须与 `l1.json` 同目录/同挂载点**：跨文件系统会 `EXDEV`。这是移植时最容易忽略的一条 |
| 时间 | `state.now()` 可选伪造时钟 | 无影响 |
| 编码 | 源码 UTF-8，`PYTHONUTF8=1` 由 bat 设置 | Android 上要显式 `PYTHONUTF8=1` 或 `sys.setdefaultencoding` 等价手段 |
| `nul` 文件 | `server/nul`（0 字节，Windows 重定向残留） | 可删，无影响 |

---

# 6. 已实现的业务模块（服务端视角）

> 每条写：端点 → 请求 → 响应硬要求 → 数值口径 → 验收状态。**响应硬要求是复刻时最容易踩的**，单独加粗。

## 6.1 登录 / 建号 / 首页

- `Index/home`：返回玩家全量首屏数据（`user_info`、`explore_info`、`mission_*`、`sangvis_*` 等大块）。客户端 `GameData::ReadUserInfo` 会重建钱包与队伍。
- `Index/attendance`：签到。**`attendantN` 必须是字典**，数组会炸。等级 A。
- `Index/gameSetting` / `Index/adjutant` / `Index/achievement` / `Index/Quest` 等。
- 建号：首次登录时 `l1.json` 不存在则从模板播种；`user_info.id` 与 wid 对应。

## 6.2 好友（34 条）

- 端点：`Friend/list`、`Friend/search`、`Friend/apply`、`Friend/add`、`Friend/delete`、`Friend/refuse`、`Friend/comment`、`Friend/setCard`、`Friend/setDorm`、`Friend/setTeam`、`Friend/praise`、`Friend/visit`、`Friend/teamGuns`、`Friend/teamAndPraisePrize` 等。
- **硬要求**：名片相关必须带 `hasCodes` 依赖资产码，否则右侧背景白块；`Friend/teamGuns` 要发 `gunId_skinId` 形式。
- 当前有 94 个好友没有真实数据，卡片按「已丢弃」处理（用户已确认的产品决策）。
- 验收：`tools/friend_audit.py`（104 项，0 失败）+ `tools/friend_teamguns_check.py`（12 项，0 失败）。等级 B。

## 6.3 宿舍（25 条）

- 家具/采购/电池/好感/送礼/情报中心都在这里：`Dorm/list`、`Dorm/change`、`Dorm/gasha`、`Dorm/gasha_draw`、`Dorm/gasha_exchange`、`Dorm/black_exchange`、`Dorm/get_data_cell`、`Dorm/giftToGun`、`Dorm/skinToGun`、`Dorm/Medal`、`Dorm/share`。
- **`Dorm/change` 必须回 `{"all_favorup_gun":[],"all_favorup_sangvis":[]}`**；回 `[]` 会在 `SettleDormFavor` 抛 `JsonData` 异常 → 确认后卡编辑模式。等级 A。
- `Dorm/gasha` 的 `furniture[]` 行 = `{id=奖品id, dorm_with_user_id=唯一实例id}`；给错必炸。
- `Dorm/gasha` 的响应必须是 `activity_list / reward_list / gasha_exchange_list / gasha_id / exchange_tickets`（不是 `gasha_list`/`prize_list`）；`gasha_exchange_list` 每池一行 `{gasha_id, exchange_tickets}`，回成奖品数组会让所有池计数读成 0。等级 A。
- `Dorm/gasha_draw`：`furniture[].id` 必须是 **`reward_list` 的奖品 id**（不是家具 id），否则客户端查空 → `Show` 排序 NRE → 演出黑屏；`dorm_with_user_id` 每行必须唯一且持久递增（L1 `furniture_id_seq`），重复键 `ArgumentException`、省略键会撞真实例 id。等级 A。
- 池 `type=2` 才是限时采购（才画「限时兑换」入口）；`exchange_cost` 是单价（实测 10）；池内奖品 = 该年套装的全部家具 + 该年套装皮肤（归属看 `skin.class_id`）。
- 出货演出需要 `<persist>/Android/New/GLN_GC_*.usm` 占位空文件（`device_prep.bat` 已补 `white` / `rainbow`），缺则 `Show` NRE 黑屏。
- 池内皮肤归属 = `skin.class_id`（套装 id）；`gasha_exchange_list` 是每池兑换券计数，不是奖品表；池 `type:2` 才有「限时兑换」入口；黑卡行必须留在 `reward_list`。
- 情报中心：`Dorm/get_data_cell` 契约三键 `base_cell / senior_cell / surplus_datacell`，**必须走 `#`+gzip 信封**；产量 7.36h/50/20，上限 450/180，仓库 4000/1600。等级 A。
- 资料室写书：`Outhouse/establish_build`，每本扣 `item507 × 3000`（电池是客户端本地 `buildCoin`）。

## 6.4 商城 / 黑卡（5 + 4 条）

- `Mall/staticTables` 一次给全部静态货架；`Mall/gemToItem`、`Mall/gemToGiftbag`、`Mall/gemToMax`、`Mall/gemToResource`。
- 两个致命坑：`mall_list` 含 `type=9` 行会 NRE；`max_cost_list` 空表会 `IndexOutOfRange`。两者都会让 `CreateGood` 抛异常，紧随的 `LoadNpc` 不跑 → 格林娜整只不显示。等级 A。
- 活动页商品 1:1 折钻石并搬进礼包页；回 `prize`（int）客户端会抛异常从而跳过本地扣款 → 必须返回正确形状。
- **`Mall/gemToGiftbag` 千万不要回 `prize`**：它期望 Package 对象，回 `[prize_id]`（int）会抛 `InvalidOperationException: The JsonData instance has to be initialized first`，异常一抛后面的本地扣钻就不执行（服务端已扣、界面不动）。只回 `status==1` 即可。等级 A。
- 改价两条硬规则：①「活动」页按**货币**分页，带钻石价的商品没有货币归属 → 子页消失，全量改钻石会让整个「活动」页从导航栏消失；必须把商品搬去别的分类（如 3001 礼包页）。②顶栏货币条 = 当前页商品的价格货币，全变钻石后只剩右上钻石数。等级 A。
- 黑卡：币是 `item 54`（晶片，10 片/张）+ `item 43`（黑卡）；`pool` 串含 `gasha_commonPool`(=1) 即上架；`Dorm/black_exchange`({id:奖品id}) → `{dorm_with_user_id}`；`composeBlackCard`({}) → `{compose_num}`。等级 A。

## 6.5 前线协议（3 条）

- `Battlepass/index`、`Battlepass/getBonus`、`Battlepass/getAllBonus`。
- **响应值必须数组 `["lv:奖包id"]`**（`type=1/2` 领取）；回 int 会抛 `GetPackage` 异常，领取彻底死掉。`type=99` = 购买（只解锁不代领）。等级 A。
- 解锁状态跨重登靠 Lua 写 `PlayerPrefs`，`GetItem(140085)` 不可靠；`paid_bonus "0"` 是空表记号。
- 三层坑：表列 9 空串炸 `InitData`；皮肤 spine 包不在清单炸 `UpdateSkin`（定案选 `85_30025`）；领奖响应必须字典形。

## 6.6 收归行动（23 条）

- 端点：`Sangvis/gasha`、`gashaDraw`、`gashaRefresh`、`gashaReset`、`gashaRecover`、`developChip`、`advance`、`retireSangvis`、`teamSangvis`、`exchangeMall`、`duplicate*` 等。
- **入口开关不在服务端**：客户端读本地表 `5099`（`StcSangvis_gasha`）的赛季窗口；没有 `start<=now<=end` 的池时入口直接失效——点上去零请求、零日志。2026-11-06 的故障就是赛季 `end=2026-10-29 10:00:00` 到期，只剩常驻池 0。恢复 = 用 `tools/stc_patch.py` 改 `5099.stc` 的 `end`（153:4、154:4 → `2037-12-01`）+ 同步 `data/stc/sangvis_gasha.json` + 改 `stc_version.json` 的 `data_version` + 重启服务端与客户端。等级 A。
- 抽卡协议：`draw_type` 0/1 = 电子脉冲常规捕获（**`draw_param` = `area` 的 0 基槽位下标**），2 = 火神重工十连（`draw_param` = 抽数，消耗 `item 605`）。
- 服务端落盘的 ground truth：`Sangvis/gashaDraw pick gasha=154 type=1 draw_param=K area=[…] pick=ID`，且 `pick == area[K]`。**2026-11-06 16:36:49 实机验收通过**：`draw_param=2 → pick=1545018`，area 第三格随即被换成 `1543006`。等级 A。
- 电子脉冲 = `item 604`，上限 14，来自 `outhouse_establish_info` type 901（`parameter_1='43200:1'`、`parameter_2='14'`）；`_impulse_cfg` / `settle_impulse` / `_impulse_due` 负责结算。
- 失败补偿：抽到已拥有单位时按 `dup=max` 折算，例 `fails=1 → items={"606": 50}`。
- BOSS 条目（`reward_type` 1/2）不进三格；抽到 BOSS 后 `can_reset=1` 才允许重置。

## 6.7 战斗与关卡（41 条）

> 这是全项目最深的一块，见 `gf-m55g-battle-unblock` 等记忆。

- 入口链：`Mission/combinationInfo`（胜利条件）→ `Mission/startMission`（点位/编队）→ `startTurn` → `teamMove` → `startEnemyTurn` / `endEnemyTurn` → `battleFinish` → `accountMission`。
- **AP 账本**：上限 = 己方机场（type 3/7）+ 指挥部（type 1）+ 梯队；每移动 1 格 = 1 AP；实测 14-1 开局 05 → 走一步 04。
- **`spot_act_info` 我方行必须 `belong:1`**，缺键=0=第三方黄。等级 A。
- **`mission_act_info` 必须是扁平记录**（套一层 id → 登录弹「解析失败」）。等级 A。
- **`startMission` 的 `spots` 为空时不能回 `spot_id=0` 的行**（客户端查点位 NRE → 部署界面失效）；空编队直接不发玩家行。
- **`abortMission` 必须回 `mission_lose_result` 单对象**（`turn` 字符串/int 混型），否则退出后仍显示「作战中」。等级 A。
- **夜战**：`Mission/startEnemyTurn` 里下发 `night_enemy`（客户端敌方回合才建队：`AnalysisNightEnemy(json,true)` → `EnemyTeam` → `CreateTeam`）；夜战图必须报真 `specialType=1`（STC 5016 第 9 列 → `mission_special.json`；`GF_DAY=1` 可强制 Normal）。等级 A（实机 20/20 建出）。
- **盟军**：`Mission/allyMySideMove` 响应**必须带 `all_ally_team_moved`(bool) + `type5_score`(int) + `ally_move`[]**，缺键 `get_Item` 断链 → 13-1 曾 4,924 次重发。发送链是 C# 0.1s 自续，不是 Lua。
- **续战**：落位数据 = `PlayerPrefs` 三键（`DeploymentPerform` / `PerformEffect` / `PlayingPerformMoudle`），写侧唯一触发点在地图内退出（组件随场景销毁，本环境不可达）→ `mission_act_info` 恒 null（`GF_RESUME` 开关，已实机验收）。
- **结算**：胜利条件在 `combinationInfo` 的 `win_step` / `win_type`（空串 = 关闭）；结算发送器 `RequestAccountMission`、路由候选 `Mission/battleFinish`。**这条链尚未完整跑到**（见第 9 章）。

### 6.7.1 战斗链路的字段级口径（复刻/迁移时照抄）

**进入链**：任务列表 → `Mission/combinationInfo {"mission_id":151}` → 普通作战 → 地图 → 选机场 → 选梯队 → `Mission/startMission`。

`startMission` 实抓 body：
```json
{"mission_id":151,"spots":[{"spot_id":97253,"team_id":1}],
 "squad_spots":[],"sangvis_spots":[],"vehicle_spots":[],
 "ally_spots":[],"mission_ally_spots":[],"ally_id":1793xxxxx}
```

`startMission` 响应键全集（`StartMissionHandle` 0x209b32c）：
`building_info / squad_info / vehicle_info / night_spots / spot_id / seed / spot_act_info / new_spot_change / enemy_instance_info / ally_instance_info / daily_info`

| 键 | 形状 | 硬要求 |
|---|---|---|
| `spot_act_info` | 行数组 | 行 schema = `spot_id / team_id / sangvis_team_id / vehicle_with_user_id / enemy_instance_id / ally_instance_ids / squad_instance_ids`；**我方行必须 `belong:1`** |
| `night_spots` | 行数组 `{spot_id, seed, belong}` | `special_type=1` 的图**唯一** SpotAction 来源，必须给**全图**点位，否则移动 NRE；`belong` 类型有争议（见第 9 章） |
| `enemy_instance_info` | **按实例 id 的字典** | 给数组 → `Instance of JsonData is not a dictionary` |
| `building_info` | 对象 | 查不到 `stcBuildingList` 会 NRE；暂发 `{}` 可接受 |
| `mission_combination_info` | **装着 JSON 的字符串** | 给对象 → `Invalid character 'J'`；`win_step`/`win_type`/`lose_type` 都是字符串，空串=关闭判定 |

**移动**：`{"person_type":1,"person_id":1,"from_spot_id":97253,"to_spot_id":97255,"move_type":1}`
响应只要求**带 `ap`**（客户端把它写进 `MissionAction+0x3c`），其余可空对象；服务端顺手改 `_BATTLE` 队伍点位。

**AP**：`AP = 己方指挥部(1) + 机场(3) + 重型机场(7) + 己方梯队数`；`startTurn` 必须重发满值。点位 `belong`：1=我方 2=敌方 3=中立。

**敌方回合**：`night_enemy` 在 `startEnemyTurn` 响应里，行 schema：
`{enemy_team_id, from_spot_id, to_spot_id, boss_hp, enemy_hp_percent, enemy_instance_id, enemy_ai, enemy_ai_para, hp_percent, hostage_id, hostage_hp}`

**盟军回合**：`Mission/allyMySideMove` 响应必须含
`{ally_move:[{ally_instance_id, from_spot_id, to_spot_id, hp_percent, hostage_id, hostage_hp}], all_ally_team_moved:true, type5_score:0, target_moved_step:[]}`

**中止**：`Mission/abortMission` → `{"mission_lose_result": {…}}` 单个对象；
`turn` / `enemydie_num` / `rank` 是**字符串**，`user_exp` / `type5_score` / `gundie_num` / `mysquad_die_num` / `sangvisdie_num` 是 **int**。

**点位数据**：客户端 `STC 5002 = Cmd.StcSpot`（61,732 行 / 3,109 张图）；`tools/gen_map_spots.py` → `server/data/map_spots.json`（2.36 MB，`{mid:[[id,belong,type,"route",enemy_team_id,package],…]}`）；`special_type` 来自 `STC 5016` 第 9 列 → `server/data/mission_special.json`（3,986 任务 / 1,140 夜战图）。

## 6.8 编队 / 修理 / 建造

- `Gun/exchangeTeam`（长按→拖→确认框）与 `Fairy/teamFairy`（含「移除梯队」`team_id:0`）：**响应必须明文 `[]`**（`CheckONE`），错误弹窗的「关闭」会重启客户端。等级 A。
- 修理：`Gun/fixGuns` 开修、`Gun/quickFix` + `Gun/fixFinish` 极速修复；**修满 = 把 `life` 写成大数**（客户端截到上限）；到期在登录时结算；槽位重登不恢复。等级 A。
- 建造：`Gun/developGun`、`Gun/finishDevelop`、`Equip/develop*`、`Fairy/develop*`；`fixcost.py` 按 STC 算消耗；`developMulti` 支持批量。

## 6.9 探索 / 营地 / 据点

- `Explore/start` / `setTeam` / `setItem` / `cancel` / `getEvent` / `getMallList` / `buy`。
- **`Explore/cancel` 必须明文 ack 回 `[]`**（`CheckONE`）；撤回行不发奖。
- **`cancel_time != 0` 且 `< end_time` 时客户端把 `end_time` 钳成 `cancel_time`** = 非进行中。
- 黑市奖品包三层坑：7 列投影丢家具列；**`furniture` 必须对象数组 `{dorm_with_user_id, furniture_id}`**（int 数组崩客户端）；`equips` 发整行。
- 实时转播终端：探索中就能点开，事件 = 服务端 `affairs` 每 45s 一条铺满整轮；`5051` 回退池会滚到脚本表没有的 id → `NextScript` NRE 黑屏。
- 探索奖励 = 邮件 `type 24/25`；`Index/getExploreMail` 吃邮件回 `{get_list:[邮件id], out}`。
- **储物柜的闸门就是这两类邮件**：`ExploreRewardStorage.RefreshRewardMail` 只数未领取的 type 24/25；两者为 0 时点储物柜会退化成设施详情（「点不动」的真身）。储物柜上限 = 设施 `803` 的 `parameter_1` 两段（lv6 = 8/12，分别对应归来/中途）。等级 A。
- **优势人形池要剔除联动角色**：`5005` 第 47 列 `is_additional=1` 的是联动/合作，基础池里 id 1001..1046 全是联动；剔除后 458 → 418。等级 A。
- 队伍存的是**人形实例 id**（`gun_with_user_info.id`），不是 `gun_id`；下发的 `gun_ids` 要是 `gunId_skinId`（有皮肤如 `20005_11407`）。等级 A。
- 据点总览：`Vehicle/visit`、`Vehicle/taskInfo`、`Vehicle/teamUp`、`Vehicle/exchangeEnergy`（`{add_num}`，四资源 1:1，客户端本地加数、服务端必须扣资源记账）。建筑命中框 ≠ 标签（透视偏移非常数），点按要用网格叠加量。

## 6.10 其他已实现

| 系统 | 端点/要点 | 状态 |
|---|---|---|
| 仓库开箱 | `Giftbox/open`：四类自选盒按池型换键（装备 `equip_ids` / 装扮 `gift` / 人形 `gun_id` 单数 / 道具 `item_ids`，键 = `"id-数量"`）；5079 池列 10/12/14/15 分别是人形/道具/皮肤/装备；5180 col6 = 到期串 | A |
| 任务/成就 | `Index/Quest`、`refreshDailyQuest`、`refreshWeeklyQuest`、`listTodo`、`QuickGetQuestsResourceInMails` | A |
| 签到/活动 | `Index/attendance`、`Index/carnival`、`Mission/eventDraw`、`Event/letterIndex` | A |
| 每日支援/灰域 | `Daily/index`、`resetMap`、`startPlan`、`finishPlan`、`eventOption`（`GF_DAILY=1` 才开） | A |
| 兵棋 | `Chess/index`、`gashaDraw`、`setTeam`、`log`、`getUserInfo`；`chess_gateway.py:19711` 走 WebSocket | 部分（棋子不可见） |
| 妖精指令/能源 | `Index/recoverSsoc`（item 509，6h/周期，按妖精小屋等级 5/50 → 15/200）、`Index/recoverEnergy`（item 57，1h+50，上限 4000） | A |
| 皮肤/立绘 | `Dorm/skinRead`、`Dorm/skinToGun`、`Index/adjutant`；换装走 `skin_with_user_info` dict | A |

# 7. 资源与内容管线

> 服务端不只是「回 JSON」，还要把 11 GB 内容正确地喂给客户端。这一章的每条都是**客户端硬性校验**，违反任一条都会表现为「更新弹窗 / 白块 / 黑屏 / 无限重下」。

## 7.1 STC 静态表

### 7.1.1 下载链与包结构（等级 A）

```
Index/version 取 data_version
→ http://gf-cn.cdn.sunborngame.com/data/stc_<data_version><md5hex(data_version)>.zip
```

- 实测 200，包体约 6.26 MB。
- ZIP 内 = **250 个 `<id>.stc`** + `catchdata.dat`。
- `catchdata.dat` XOR 后 = 51 张 JSON / 14,496 行（活动、商城、配置类）。
- `SimpleEncryptStream`：32 B ASCII key `c88d016d261eb80ce4d6e41a510d4048`，循环 XOR，下标 mod 32，无包头；明文 = gzip → UTF-8。

### 7.1.2 `.stc` 容器格式（等级 A）

```
[u16 表号][u32 payload = 文件长度-6][u32 行数][u8 列数][列类型 × N]
[行块目录 (u32 首行ID, u32 块偏移) × M][行数据]
```

| 列类型字节 | 含义 |
|---|---|
| `05` | int32 |
| `01` | bool（1 字节） |
| `08` | **int64**（不是 int32；只有 5040/5041 用，按 int32 解析会整表 desync） |
| `09` | float32（**不能 round**，否则与服务端表差精度） |
| `0B` | string：`[enc u8 (1=ASCII,0=UTF8)][len u16][utf8]`，len=0 为空串 |

- 解析结果：**250/250 全解**（先 248/250，补 `0x08=int64` 后全通），385,431 行。
- `5122` 是空表；`5040`（theater 赛季）/`5041`（theater_area）行内含**变长重复组**，声明列型表达不了，要按 `_UnPack` 循环专用解析。
- 表号例：`5000` 道具、`5002` 地图点位（61,732 行 / 3,109 图 / 26 列）、`5005` 人形（675 行 × 63 列）、`5006` 梯队、`5016` 关卡（第 9 列 = special_type）、`5079` 奖池、`5099` 收归赛季、`5100` 收归奖励、`5180` 到期盒、`5209` 灰域积分（Android 是 **9 列**，PC 是 10 列，`item` 从第 3 列移到第 9 列）。

### 7.1.3 服务端侧

- `server/data/stc/` 140 个 JSON，**按 mtime 热加载**；改文件即改游戏。
- 表名与表号没有官方映射文件，按内容找表用 `tools/find_table_by_value.py`。
- 改表后若要给客户端下发：必须重建 `server/data/cdn/stc_package.zip` 并改 `stc_version.json` 的 `data_version`（客户端按 `stc_<version><md5>` 取名，改名即重下）。等级 A。

## 7.2 资源清单（`ResConfigLocal`）

### 7.2.1 它是唯一闸门

客户端启动先拉 OSS 域清单 → 服务端回 `server/data/cdn/ResConfigLocal`（UnityFS bundle，内含 ResData MonoBehaviour：Base 3,443 + Add 2,472 + bytesData 1,063 条）。客户端用「资源路径 → 包名」查表；**查不到连 CDN 都不会问**，直接报「对象即不存在配置数据中」。等级 A。

因此：**只放包不改清单 = 客户端永远不请求**；只改清单不放包 = 404 → 重启下载循环。

### 7.2.2 两套命名（等级 A）

| 场景 | 形态 |
|---|---|
| 客户端请求名 | `<51~62 位 hash 前缀><内容名>.ab` |
| 清单/磁盘名 | `<32 位 hashString><归一化内容名>.ab` |

归一化 = 去非字母数字 + 转小写（`character_npc-grig` ↔ `characternpcgrig`）。服务端三级匹配：精确名 → `data/android_keys.json` 内容名最长后缀 → 404；**有歧义宁可 404**。

### 7.2.3 `fileHash` 口径（最容易踩死的一条）

- `ab_item.fileHash` / `fileHashs` = 文件内容的 **SHA-1**（20 B，`XX-XX-…`，**大写、带横线**），**不是 MD5**。
- `crc` 恒 0；`sizeOriginal`/`sizeCompress` = 实际字节数。
- 客户端逐文件比对，不一致 **abort 进程**：日志 `本地文件<hash> / 记录文件<hash> / 文件校验失败<name>`。
- **小写会触发「记录文件≠本地文件」无限重下**——这是 2026-10-17 那次 9.7 GB 循环的真根因之一。等级 A。

### 7.2.4 `resVison` 与变更策略

- 每次改清单 `resVison` 必须 **+1**；相等会被客户端**静默丢弃**。
- 默认策略 **append-only**：改既有行的 `fileHash`/`size` 会触发更新弹窗并重下（服务端必须备好新字节）。
- 发布门禁：`tools/manifest_diff.py --old --new` 必须 append-only + `resVison` 递增，否则拒绝发布。等级 A。

### 7.2.5 自补清单行的三条硬要求（等级 A）

| 字段 | 要求 | 违反的后果 |
|---|---|---|
| `resName` | 必须填，= 包内对象名 + 扩展名，**原大小写** | `LoadAsset` 找不到对象 |
| `pathKey` | 目录段用官方大小写（客户端按键原样匹配） | 「不存在配置数据中」 |
| `hasCodes` | 跨包引用的依赖资产码列表 | 依赖包永不请求 → PPtr 解成 null → **白块** |

补一条：`hashCode` **不得为 0**——客户端解析 `assetAllRes` 时**静默丢弃 `hashCode==0` 的行**（3,911 行曾因此整批失效，作战屏全死）。新行从全局 max+1 顺延。等级 A。

### 7.2.6 空清单的副作用

清单为空时客户端启动会**主动清掉自己的包缓存**（日志「清除缓存完毕」）→ 按需包下次登录就没了。要「一次下完、之后离线」必须发全量裁剪清单（5,355 条 / 3.16 MB）。等级 A。

## 7.3 客户端校验与「无限重下」事故链（2026-10-17 定案）

这是本项目最贵的一次排障，完整链条值得原样记住（等级 A）：

1. 客户端读两个清单：先 APK 内置 `assets/Res/Android/AndroidResConfigData2018.txt`，再 `files/Android/New/AndroidResConfigData2018.txt`。
2. 设备 hosts **缺 OSS 两个域名** → 清单 URL 打到真阿里云 → TLS `CERTIFICATE_UNKNOWN`（apex CA 只认我方自签）→ 拉取失败。
3. 失败后回退 **APK 内置官方清单**（`resVison 190110`）→ 用**官方哈希**校验我们改过的包 → 永远不一致。
4. 一个包失败触发全局「重启下载」→ `dispose` 在途流 → 半截文件 → 校验失败 → abort；同批 10 个包被连坐，进度卡 1%。
5. 修复：hosts 补 `gf-cn.oss-cn-beijing.aliyuncs.com` / `gf-cn.oss.aliyuncs.com` → `10.0.2.2`；重启后重灌 apex CA（tmpfs 丢失）；客户端 `am force-stop` 重启。
6. 验收：`-> 200 oss config … ResConfigLocal`，logcat「文件校验失败」归零；下载 5,968 MB → 100%，剩余 146.85 MB 差量也过，直接进登录屏。

**副产品结论**：`sc.downloadCheck` 与死循环无关，**不要靠关它绕过**；`verify_manifest_full.py` 全绿也不代表客户端能下——还要确认它真拉到了我们的清单。

## 7.4 PC → Android 重打包（等级 A）

三步缺一不可：

1. **平台字段**：`SerializedFile` 头引擎版本串 `2018.4.36f1\0` 之后就是 `target_platform`，必须改 **13（Android）**；否则客户端直接拒载。UnityPy：`sf._m_target_platform = 13` + `env.file.save(packer="lz4")`。
2. **同名移动原件换装**：按名换 Shader（GLES）/Texture2D/Sprite 的 raw data；源 = APK 解包的 11,537 个 SerializedFile（`tools/mobile_asset_index.json`：188 Shader / 1,865 Texture2D / 6,926 Sprite）。尺寸不一致、`m_StreamData` 非空（流式纹理）、源里没有 → **跳过**。
3. **PPtr 重写**：换 Sprite 后其 texture PPtr 指向移动文件的 path_id；按 `[i32 0][i64 旧 pid]` + 后随 12 个 0 定位（`alphaTexture` 为空的唯一形状）改写。

全量结果：**5,840 包 / 7.05 GB / 0 失败 / 15.6 分钟**；Shader 换装 256、纹理 1,568、精灵 1,134（跳过 7,740）；**保留 PC 纹理格式 DXT5/BC7 共 27,248 处，实机无格式错误** → 不重编码。

坑：
- `RawFile.flags` 必须 = 4，否则 Unity 报「doesn't have serialized data」。
- Windows 编辑器**拒载** Android payload（平台/版本字段联动校验）→ 编辑器验证只对 Windows 壳有效；Android 资产要用 UnityPy 结构校验 + 运行时验证。
- 工具一律不写文件（Mimosa 拦「变量路径 + 写盘」），写盘靠 Bash 重定向 / tar 解包。

## 7.5 `_HE` 立绘合成（三条硬约束，缺任一 = 包在但图不显示）

背景：客户端先请求 `<CODE>_<SKIN>_big_HE`，失败才回退正常路径；**HE 查找失败时客户端不清理图槽**，Image 保留上一次贴图 → 「串图」。切一次装扮强制重载所以看起来「切一下就好」。等级 A。

| # | 约束 | 违反的后果 |
|---|---|---|
| 1 | 内部 CAB 节点名必须换新 `CAB-<sha256[:32]>` | `another AssetBundle with the same files is already loaded` → 第二个包加载失败 → 黑图 |
| 2 | 容器路径 = 清单 `pathKey` 小写化，且 `Pic/`→`Pic_HE/`、`x_big.prefab`→`x_big_he.prefab` | 「`character_x_he` 包无 `Assets/...` 对象」 |
| 3 | `Texture2D.m_StreamData.path` 改写为 `archive:/<新CAB>/<新CAB>.resS` | `Could not open file archive:/CAB-<旧>...resS` → 立绘空/黑 |

结果：合成 **289 包 0 bad**（`tools/verify_he.py`），清单 5,845 → 6,131；实机下齐 349 个 HE 包，logcat 零 `failed to load`。

## 7.6 Shader 平台

- 判据：`Shader` 序列化里的 `platforms` 列表 = 该 blob 编了哪些平台变体；**4 = D3D11（PC）、5 = OpenGLES（Android）**。缺失即症状：品红 + `Desired shader compiler platform 5 is not available in shader blob`。等级 A。
- 全量面：**2,326 个包带 PC shader blob**；按 `platforms` 判定后换装 **2,325** 个。
- 两条必须记住的映射：
  - `Spine/SkeletonGhost` → `Spine/SkeletonGhostShadow`（**2,255 包**）
  - `Spine/HiddenPass` → `Hidden/Internal-StencilWrite`
  - **不要置空 `hiddenPassMaterial`**：置空后 chibi 整只不渲染（运行时要这个材质）。
- 残留：**3 包 5 个 shader** 无移动端对应（`assetmotherbase` 的 Unity Shaders Book/Shadow + Legacy Specular、`assetshader` 的 SharpShader/sfx/*、`assetparticlesother` 的 Particles/Standard Surface），APK 里完全不存在，属人工决策项。

## 7.7 UI 层：数据是模板，装配是代码

- 客户端 `resources.assets` 有 70,853 GameObject / 68,518 RectTransform；移动端 `assets/bin/Data/` 有 66,968 RectTransform / 1,283 Canvas —— **触屏原版，交互参数以它为准**。等级 A。
- 结论（硬性验收口径）：**元件（尺寸/九宫格/字体/文案）是序列化真值，可以逐像素复用；装配顺序与交互逻辑在代码里，必须重写**。用户要求「操作体验与原版完全一致」。
- **画布口径**：CanvasScaler = ScaleWithScreenSize + referenceResolution **2048×1536** + **match = 0（按宽度）** ⇒ `scaleFactor = 屏宽/2048`，画布高度是变值。用 `min()` 做 letterbox 会全屏偏移。等级 A。
- 登录屏唯一不符项：标题图比预制体值低 **44.2 设计单位**（27.4 px @1270 宽）；背景必须 `preserveAspect = true`（否则放大 2.4 倍）。
- 三个反复出现的坑：
  1. `Pic` 设了 `raycastTarget=false` 又在同一 GameObject 加 `Button` → 永远点不到（SDK 面板按钮全死的根因）；
  2. 底板要绑**容器节点**而不是按钮（宽度差一半）；
  3. `ExShadow` 不能当 UGUI `Shadow` 复刻（自定义类，会把整块父矩形压暗）。

## 7.8 改清单的标准流程（照做，别跳步）

```
1) tmp_extract_raw.py             # 从现行 bundle 导出 raw
2) 改 raw（补行/改哈希/补 hasCodes）
3) manifest_diff.py --old --new   # 必须 append-only + resVison 递增
4) 覆盖 server/data/cdn/ResConfigLocal
5) trim_manifest.py --manifest <raw> --emit keys > server/data/android_keys.json
6) 重启 gfserver（keys 表只在启动时加载）
7) verify_manifest_full.py        # 6321 条逐条 SHA-1
8) 客户端重启 → 更新弹窗确认
```

补充：`android_keys.json` 必须与清单同管线重生成（吃 **raw**，不是 UnityFS bundle）；只改包不重生成 keys → 服务端仍 404。

---

# 8. 历史 plan 与里程碑（全清单与结局）

> 这一章回答「我们到底走过哪些路、哪些结论被推翻了」。按时间排序；每条都写**结局**，避免后人重复试错。

## 8.1 时间线

| 时间 | 里程碑 | 一句话 |
|---|---|---|
| 2026-09-30 | M0 | 原版 APK 在 MuMu 跑通，反作弊零拦截 → **GO** |
| 2026-10-01 | M1 / M2 / M3 / M4 | 版本闸门 → 登录闭环 → 主界面数据化 → PC→Android 重打包 |
| 2026-10-02 | M5 / M5.5 | 资源错配修复 + 战斗线首发（startMission/回合） |
| 2026-10-03/04 | M5.5 续 | SpotAction 突破、AP 账本、夜战敌队、续战定案不可达 |
| 2026-10-05 | M16 | HE 立绘合成 289 包 |
| 2026-10-08/10 | 宿舍/商城/黑卡/协议 | 四大面板实机验收 |
| 2026-10-09/11 | M18 / M31 / M33 | 端点清点、六个未注册收口、九问题批 |
| 2026-10-12 | 全 CDN shader 清剿 | 2326 → 3 包 |
| 2026-10-13/14 | 第二轮 15 项 / 第三轮 4 项 | 11 过 4 遗留 / 2 过 2 深挖 |
| 2026-10-15 | 16 项计划 | 工厂/融合/宿舍/营地/邮件 |
| 2026-10-17 | 资源 1% 死循环 | 定案：hosts 缺 OSS + CA 丢失 |
| 2026-10-19/22 | WORKFLOW_FIX_PLAN_2 / 5 | 29 项 / 12 项批次 |
| 2026-10-20 | 第三轮实机验收 | 29 项只过 3 项，暴露大量历史欠账 |
| 2026-11-06 | 收归捕获实机 | `draw_param` ↔ `area` ↔ `pick` 对账通过 |

## 8.2 三份 `.zcode/plans`（当时的计划与真实结局）

### 8.2.1 `plan-sess_a9cae8cd`（2026-10-02）：资源错配 + M5 剩余

- **目标**：修立绘/皮肤/仓库卡片/Q 版错配，再继续 M5 战斗与收尾。
- **调查结论**：主因是 `trim_manifest.find_bundle_file()` 要求「恰好 1 个文件命中」，而 android3060 有 **485 组同名双份**（character 类 270 组）→ 整条清单被裁 → 客户端报「对象即不存在配置数据中」；次因是移动独有内容 PC/我方都没有。
- **计划步骤**：审计 → 双份移 `_dupes/` → 加固匹配 → `repack_batch --from-404` → 重建清单 → 逐屏走查。
- **结局**：A 线完成且超出计划——485 双份消歧、回填 +502 路径、659 个 PC 独有包重打包、459 个新清单条目、实机全过。**但计划没预见 `_HE` 条目缺失才是「串图」的另一主因**（M16 补 289 包）。B 线部分完成：打通出击/部署/移动/回合/夜战/AP，**续战落位被定案为不可达**（`GF_RESUME` 默认关）。

### 8.2.2 `plan-sess_a08179fe`（2026-10-15）：16 项修复

- **目标**：工厂子系统、融合势力、宿舍、前进营地、每日邮件。
- **六条根因**：工厂 10+ 端点未实现；`Gun/combineGun` 回整表导致 CheckONE 弹窗；融合送礼 exp 缺；电池窗口语义反了；优势名单只抽 3+2（应 10+4）；每日邮件奖池从 `[301,1080]` 全区间改为 148 个带标题的 id。
- **结局**：部分完成，且**多处被后来的契约取代**——融合奖励写法被 `FUSION_BATTERY_CONTRACT` 推翻（`2:44`/`2:9` 都错，正解 `2:400001`/`1:514`/`1:515`/`1:516`）；`build_coin_flag` 从布尔改为整数 `_bc_collectible`；优势名单/备用宿舍/148 邮件池**无后续验收记录**，按未闭环处理。

### 8.2.3 `plan-sess_7f6e5b59`（2026-10-17）：资源下载卡 1%

- **目标**：打通卡 1%，根治反复重下。
- **计划结论**：4 个包字节与官方原件不同（assetshader 274,089→268,074 等），客户端用 APK 内置官方哈希校验，永不匹配。
- **计划步骤**：官方原件回填 / 关 `downloadCheck` / dump `CompareFileExEx` / 改 APK 内置 config / 防复发闸门。
- **结局**：问题闭环，但**路径与原计划不同**——真根因是设备 hosts 缺 OSS 两域名 + CA 丢失导致回退内置清单；修法是补 hosts + 重灌 CA。计划里的「回填官方原件」「dump CompareFileExEx」「改 APK」**都没执行**；`downloadCheck` 事后证明与死循环无关。

### 8.2.4 `plan-sess_717a72b2`（已归档，基础体验 9 工作包）

- **目标**：签到、活动面板、前线协议、商城、设置、重启重下、Live2D、玩家详情、仓库图标、钻石回涨、三改立绘、服务端自身崩。
- **关键洞察**：问题 6「重启就重下」的病根是**清单变更**，不是重启（145 次启动只有 10 次下载爆发，5 次全量都对应换清单）。由此定下「清单冻结 + 只许追加」的纪律。
- **结局**：WP1–WP8 基本落地（清单 backfill/inject-all、签到闭环、`Index/gameSetting`、`Friend/cosmeticBuy`、`Dorm/*` 五端点、活动面板、服务端三处 `UnboundLocalError`）。WP9「三改立绘」最终定案为**手机端两个条目共用同一精灵**，服务端改不动（见 9.4 D4）。

### 8.2.5 `plan-sess_b116d990`（已归档，九问题修复）

- **目标**：重装技能、装备、扩编、送礼、情报中心、前进营地、芯片、电子脉冲、融合白图。
- **关键定案**：`Squad` 家族真名是**小写**（`Squad/upSkill` 等 20 个），我们注册的 CamelCase 从未命中；`Equip/gunEquip`、`Gun/contract`、`Gun/combineGun`、`Dorm/giftToGun` 都是实抓载荷后补的；电子脉冲的真名是 **impulse**（`GetImpulseRecoveryTime`），对应 item 604。
- **结局**：全部落地。两处后来被修正——「M1895 卡死」真身是 PC shader blob（不是包缺/哈希）；「融合白图」真身是 `hasCodes` 漏填（不是缺包）。

### 8.2.6 小结：历史 plan 的命中率

| 计划 | 落地 | 被推翻/改写 |
|---|---|---|
| `a9cae8cd`（资源错配） | 主要目标全部达成 | 「补包就好」被 HE 合成补正 |
| `a08179fe`（16 项） | 约 12 项 | 融合奖励写法、`build_coin_flag` 类型被契约推翻 |
| `7f6e5b59`（卡 1%） | 症状闭环 | 根因与修法全部改写 |
| `717a72b2`（9 工作包） | 8/9 | 三改立绘定案为客户端限制 |
| `b116d990`（九问题） | 9/9 | 两个根因被后续证伪并修正 |

**规律**：计划里的「症状 → 工作包」通常准确，**「根因」大约三分之一会在执行中被改写**。所以每份计划都必须配一个可证伪的验收判据。

## 8.3 里程碑文档（`gfserver/docs/`）

| 文档 | 关键定案 |
|---|---|
| `M0_verdict.md` | GO；原包 307,600,380 B / 12,707 项；`.shell` 非加密壳、dex 明文、v1+v2 签名通过；TP2/GP6Service 零拦截；可 arm64 转译 |
| `M1_final.md` | `newserverList` 的 `recommended` 必须是整数；gate 节点 4 个必填 tag；热更配置 = 5 张清单清零的 8 KB bundle；TLS 必须同 subject + 同密钥自签（**不要 leaf 链**） |
| `M2_final.md` | `user_protocol` 必须是**纯 URL**（推翻 M1）；`cnLogin` 字段逐个必填；`getUidEnMicaQueue` 明文表单 + `yundoudou` 信封；`sign = sha256("gfserver:"+openid)[:32]`；L1 必须含 `friend_with_user_info: []` |
| `M3_final.md` | 19 端点；`getProducts` 的 `Err_No` 必须 **==100**；等级公式三档；L1 登录归一化（清建造中/改 operation 时间）否则自动发结算请求 |
| `M4_final.md` | 重打包三步（平台 13 / 换装 / PPtr）；全量 5,815 包；`fileHash`=SHA-1 大写；客户端逐文件校验，不一致 abort |
| `M4_endpoints.md` | 端点全集来自 `RequestUrls` 524 个 id + 389 个 Request 类；缺键不 404 而是客户端异常 |
| `M5_battle_schema.md` | 战斗请求在 `DeploymentController` 手写 LitJson；各方法 VA 表；`daily_pass` 阻塞 |
| `M5_progress.md` | **C2 定案：全清单 + 客户端全量下载**（5.5 GB / 4,651 文件 / 约 45 分钟），推翻 M4 清空清单 |
| `M5.5_battle_progress.md` | 客户端**静默丢弃 `hashCode==0`** 的清单行（3,911 行）；`patch_hashcodes.py` 修好作战屏 |
| `M5.5_resource_fix.md` | 485 双份 + 502 路径回填 + 659 PC 包 + 459 新条目；pathKey 大小写敏感；`android_keys.json` 必须同步重生成 |
| `M5.5_spotaction_breakthrough.md` | SpotAction 由 `specialType` 分叉（0→`spot_act_info`，1→`night_spots`）；`mission_combination_info` 必须是**装 JSON 的字符串**；AP 账本；`mission_act_info` 扁平记录；续战不可达 |
| `M16_he_synth.md` | HE 合成三条硬约束（新 CAB / 小写容器 / resS 路径）；289 包；更新弹窗 60 秒且别点复选框 |
| `M18_endpoint_survey.md` | requests.log 与注册表 diff；不要用「响应非空」判断命中；加密方法体走运行时 dump |
| `M31`（记忆） | 六个未注册端点全部补上并 E2E：`gashaRecover` / `Index/rank` / `Gun/likeList` / `Vehicle/taskInfo` / `Vehicle/teamUp` / `Giftbox/checkOverTime` |
| `M32_manifest_backups.md` | 备份命名与三道闸门（`manifest_diff` / `trim_manifest --emit keys` / 重启后 curl 确认） |
| `M33_nine_issues.md` | Squad 真名是小写；act 行键是 snake_case；`Gun/contract` 誓约 favor 上限 ×2；`Gun/combineGun` 元素是**实例 id**；M1895 是会话级缓存 |

## 8.4 契约文档（最有复用价值）

| 文档 | 内容 |
|---|---|
| `DAILY_CONTRACT.md`（563 行） | 灰域：5209 是 **9 列** `iissssssi`；`daily_map` 行 schema；`mission` 串 `"1:<day>,2:<night>"`；`plan` 串 `score,flag\|ids`；`ticket_info.item_list` 值是**有符号增量**；`fight_environment_skill_info` 必须是数组；换期以 5209 `end_time` 为界（**不是固定 21 天**） |
| `FUSION_BATTERY_CONTRACT.md`（683 行） | 融合演习：`reward_type 1→5000 / 2→5087`；`award_item` 必须是 `"type:id:num,…"` 字符串；正确 id `2:400001` / `1:514` / `1:515` / `1:516`；势能 603 上限 6；`recover_bp_and_item603` 是触发器不是加量；`build_coin_flag` 是 int |
| `INDEX_SKIN_CONTRACT.md`（539 行） | 图鉴：`user_info.gun_collect` 必须含「曾经拥有过」的全部 gun_id；7 个发枪入口都要补 `_collect_add`；`uiId` 公式；`skin_source` 1/2/3/4 映射；黑卡行字段与选取规则（去掉 `id<1000` 和 `[:60]` 截断） |
| `ASSET_DIFF.md`（980 行） | 活动关卡：5233 第 23 行起 campaign→任务范围；60 个地图包无 Sprite（39 个被活动引用）；`special_type=9` 的归一化；`eventDraw` 6 个根键；`resourceiconops` 缺 13 个 Title 别名 |

## 8.5 批次计划

- **`PLAN_9.md`（第 9 轮）**：融合演习 / 电池 / 活动关卡 / 图鉴 / 皮肤 / 灰域。定下硬约束：不改宿主时间、出站只允许 http/https 且拒绝私网、脚本小步跑、源码只用 Write/Edit。Phase 0 是 12 条反汇编/探针，先钉契约再写代码。
- **`WORKFLOW_FIX_PLAN_2.md`（29 项）**：状态口径 `implement` / `verify-only` / `cannot`；全局门槛 `py_compile` + 端点静态检查 + `verify_plan2.py` 只读且 L1 SHA 不变。落地了友军 AI、续战格式、夜战、5073 求值器、卓越评级、空降、妖精技能、全局经验、捕获概率、火神池、内核商店、模拟作战、装备强化公式、公式池、家具池。
- **`WORKFLOW_FIX_PLAN_5.md`（12 项）**：探索/收归/战斗/电池。探索奖励改 `4001-n` 系四资源馈赠；收归 `sangvis_info`/`prize_info` 分离；`_settle_spot_capture` 在移动/战斗/回合后置 `belong=1`。

## 8.6 被推翻的结论（不要再走一遍）

| # | 旧结论 | 现行定案 |
|---|---|---|
| 1 | `user_protocol` 是 `hashcode#isConfirm#url#标题` | 必须是**纯 URL** |
| 2 | 清单清空 + 按需加载（M4） | 全清单 + 客户端全量下载（M5 C2） |
| 3 | 5209 重建为空表（M2） | 9 列真表且必须覆盖当前时间（DAILY_CONTRACT） |
| 4 | 灰域 3 周重置 | 以 5209 当前行 `end_time` 换期（多数 28 天） |
| 5 | 地图缺 Sprite 是 35 个包 | 实测 60 个无 Sprite、39 个被活动引用 |
| 6 | `duplicateBattlefinish` 要补 `surpluseBattleNum` | **不是响应键**，扣减量来自 `[GameData+0xB8+0xAA8]+0x64` |
| 7 | AP=0 导致不能移动 | AP 不是移动前置；真因是夜战视野 `show=false` |
| 8 | specialType 恒报 0 绕过夜战 | 必须按 5016 真实值下发，`GF_DAY=1` 只作排查 |
| 9 | 补 `mission_act_info` 就能续战落位 | 落位靠 PlayerPrefs 本地回放，本环境不可达 |
| 10 | 捕获失败补偿含四资源 | 只有 `5097.trans_num` 的 `606-50`，四资源是铁血出击消耗 |

## 8.7 跨文档反复出现的硬约束（背诵级）

1. `Err_No` 在部分端点是 **100** 而不是 0（`getProducts`、`bannerAndSpot`）。
2. CheckONE 家族必须**明文** `[]` 或 `"1"`（`Gun/combineGun`、`Gun/like`、`Equip/gunEquip`、`Equip/unequip`、`Squad/finishSkill|quickSkill|fixFinish`、`Explore/cancel`、`Sangvis/duplicateAward`）。
3. `fileHash` = SHA-1、**大写带横线**；`resVison` 必 +1。
4. 清单改动后必须重生成 `android_keys.json` 并重启服务端。
5. `pathKey` 区分大小写；客户端查找走小写；icon 必须是 Texture2D。
6. L1 数值全是字符串；嵌套结构必须是真数组/对象；「装 JSON 的字符串」只限 `mission_combination_info` / `team_instance_info` / `target_moved_step` / `ally1_add` 这四类。
7. 缺键不会 404，而是客户端 `JsonData … not initialized`。
8. `spot_act_info` / `night_spots` 必须覆盖全图点位；`belong` 是裸 int（夜战 `night_spots` 的类型有争议，见第 9 章）。
9. 实机点按坐标以 **1920×1080** 为 tap 空间。
10. 验收四件套：`py_compile` 0、`verify_plan2` L1 SHA 不变、`verify_manifest_full` 0 mismatch、crashlog 零新增。

---

# 9. 已知缺口与未验收项（截至 2026-11-06）

> 这一章只写**当前仍成立**的缺口。历史上被修掉的（融合白图、营地商店、名片白块、M1895 等）不再列入，避免误导。
> 分级：**A 阻塞玩法** / **B 影响体验** / **C 仅缺内容** / **D 已降级为设计选择**。

## 9.1 阻塞玩法（A）

| # | 问题 | 现状 | 卡在哪 | 证据 |
|---|---|---|---|---|
| A1 | 胜利判定与 `battleFinish` 落账 | 未实现。`win_step`/`win_type` 我们回空串 = 判定关闭；打满回合不结算 | `RequestAccountMission` 的 URL 字面量 idx 9 被反作弊清零；`5106.json`（win-step 链表）已找到但**任务→id 映射**缺失；`win_type_config` 未定位 | `gf-m55-settlement-chain` |
| A2 | 白天图敌队建不出来 | `CheckStartMissionEnemyData` 依赖 GameData 点位字典（`statics+0x3b8`），运行时计数 0 | 该字典由谁填充未定；夜战路径可绕（`night_enemy` 走 startEnemyTurn） | 实机 |
| A3 | 走到敌点不触发战斗 | 无 `battleStart` 类路由，handler 未定名 | 需要一次「移动进敌点」的实抓 + crashlog | 实机确认缺失 |
| A4 | 敌回合 AI 不移动 | `night_enemy` 的 `to_spot_id` 恒 0，只落位不动 | 需要敌 AI 规则（`enemy_ai`/`enemy_ai_para` 语义） | 代码 |
| A5 | 合围 / `change_belong` | `endTurn`/`startEnemyTurn` 不产出包围易手与警告 | 规则已从资料确认（回合开始判定、敌优先），未实现 | `gf-gfl-gameplay-basics` |
| A6 | 兵棋棋子不可见 | 整局能跑到结算（winner=9900001），但上阵数恒 0/3；服务端补发必崩（每子一条 `step=0` → NRE → SIGSEGV） | 需 17202 `OrderList` 让真人进入可选棋子态；`AnalysisOrder` 方法体加密未解 | 实机 |
| A7 | 弹药/口粮账本 | 未入 L1；`withdraw` 丢全部弹药口粮未实现；0 弹药/0 口粮惩罚未接 | 公式来自资料（每战 -2/-1，上限 10），未实机校对 | 资料 |

## 9.2 影响体验（B）

| # | 问题 | 现状 | 卡在哪 |
|---|---|---|---|
| B1 | `night_spots.belong` 类型自相矛盾 | 早期实机证明必须**裸 int**（给对象抛 `doesn't hold an int`）；2026-10-20 又按 `AnalysisNightSpots` 的 `doesn't hold a string` 改成 **str**，**改后未复跑**；14-1 仍在 `AnalysisNightSpots` 崩 | 一次干净的 14-1 实机复测（看崩溃是否消失） |
| B2 | `abortMission` 结算面板 | 12-2 abort 后弹「程序运行错误！请重新登录！」（服务端 200/453B）；13-1/1-1 直接回列表、无面板 | 逐字段对齐 `AnalysisMissionResult` 的读取（归属/结果字段） |
| B3 | 1-1 移动不生效 | mission 11 能进图到回合 02，但相邻点移动不生效、没占下指挥部 | 需要一次带 `teamMove` 日志的复测 |
| B4 | 收归限时兑换按钮 | 服务端分支就绪，但点击未抓到 `Dorm/gasha_exchange` | 宿舍底栏 adb 合成点击无响应；需换入口或真机手点 |
| B5 | PC 时代皮肤「点开兑换静默失效」 | 包/清单/keys 已 6321/6321 一致，服务端 200 | 同上，端到端复验未做成 |
| B6 | 修复槽位重登不恢复 | `fix_act_info` 真实格式未解，槽位只在本会话有效；`fix_end_time` 照常结算 | 解 `fix_act_info` 格式 |
| B7 | 修理资源成本未扣 | 客户端本地扣人力/零件，服务端未扣（公式未解） | 解 `GetFixDuration`/成本公式 |
| B8 | `Squad` 维修台三连未实现 | `Squad/fixSquads` / `fixFinish` / `quickSquads` 未注册（当前 13 条 Squad 路由都不含） | 需要客户端真名 + 契约 |
| B9 | `Vehicle/teamUp` 写入语义未定 | 是写端点（`vehicle_id/component_list`），无样本、无请求类，服务端不落账以免搞坏机甲页 | 抓一次真请求 |
| B10 | `Index/rank`、`Gun/likeList`、`Giftbox/checkOverTime`、`Vehicle/taskInfo` 只是空表 | 已注册、不崩，但语义未完整 | 需要样本 |
| B11 | `5209` 灰域积分页 | 表已按 9 列重建并覆盖时间窗；`Daily/*` 6 条已实现 | 仍属「新功能」，实机深度验收不足 |

## 9.3 内容缺口（C）

| # | 缺什么 | 影响 | 备注 |
|---|---|---|---|
| C1 | 场景 BGM `m_sf_recap_intermission.acb` 等 `bytesData` 音频 | 无背景音乐 | 清单不含 `bytesData`；可从 `GirlsFrontlineCNAndroidRevival` 的日服资源 tar 取，需转清单条目 |
| C2 | 3 包 5 个 PC shader 无移动替代 | 对应材质可能报错/品红 | `assetmotherbase`（Unity Shaders Book/Shadow、Legacy Specular）、`assetshader`（SharpShader/sfx/mask、all）、`assetparticlesother`（Particles/Standard Surface） |
| C3 | `avgpicprefabs_he` | 该批 AVG 立绘无 HE 变体 | 普通包本身也没有，无法合成 |
| C4 | 2025 皮 Live2D / `_big_HE` | `GashaSkinDisplayController.UpdateSkin` NRE（界面仍出图） | 走 HE 合成管线 |
| C5 | `resourceiconops` 缺 13 个 `missionselect_*` Title 别名；202507 左背景缺 20 个 hasCodes | 活动关卡标题/背景白框 | 见 `ASSET_DIFF.md` 表 E |
| C6 | `data/stc/5001.json`、`5038.json` 缺表 | 技能训练恒 no-cfg；专属装备永不发 | 需从 PC 表补 |
| C7 | 主界面背景（原版暖棕室内） | 移植版是冷白机库 | `background:502` 资源未找到，疑 CDN 下发 |

## 9.4 已降级为设计选择（D）

| # | 项 | 决定 |
|---|---|---|
| D1 | 续战队伍落位 | **本环境不可达**：落位靠客户端 PlayerPrefs 三键，写侧只在 `OnApplicationQuit`，而地图内没有退出入口、`OnDestroy` 先销毁对象。`GF_RESUME=0`（默认）时 `mission_act_info` 恒 null，玩家重新部署。**这是刻意行为，不是缺陷** |
| D2 | `GF_DAY=1` | 强制白天排查开关，默认关 |
| D3 | `GF_SUMMON_ENEMY=0` | 召唤敌人默认关（服务端补发必崩） |
| D4 | 三改人形缩略图 | 手机端默认装扮/原型共用同一精灵，服务端改不动；要 PC 效果必须改客户端 |
| D5 | 好友 94 张无真实数据的卡 | 按「已丢弃」处理（用户确认的产品决策） |

## 9.5 本轮的未覆盖（2026-11-06 收归验收那次）

- 火神重工十连 `draw_type=2` 的索引语义**没有**专门验证（只打了 `draw_type=1`）。
- 场景 BGM 未处理（同 C1）。
- 截图已清理（29 张），`D:\claude\gf\.tmp` 下 0 张。

## 9.6 一个必须记住的判据

> **「服务端 200」不等于「功能通」**。本项目绝大多数坑都是「服务端回了 200，但客户端解析崩了 / 静默跳过 / 走了另一条分支」。
> 真正的验收判据只有三条：① `l1.changes.log` 有业务语义行；② 客户端画面按预期变化；③ 重登后数据保持。

---

# 10. 安卓端部署前提（本文重点）

> 这一章区分三种「端上安卓」形态，给出**逐条改造清单**与**可执行验收**。等级：A=已实测、B=代码可判定、C=推断、D=假设（需实测）。

## 10.1 三种部署形态，先选一种

| 形态 | 拓扑 | 服务端位置 | 客户端连到 | 代价 |
|---|---|---|---|---|
| **A 同机** | 同一台 Android 同时跑服务端与客户端 | 设备内（Termux / APK 内进程） | `127.0.0.1:80/443` | 需 root 绑特权端口；hosts 指回环；CA 仍要装 |
| **B 局域网** | 服务端在另一台设备 | 设备内，绑 `0.0.0.0` | `192.168.x.x:80/443` | 同样要 root；hosts 指 LAN IP；多一层路由/防火墙 |
| **C 现状** | 服务端在 PC，客户端在模拟器 | PC | `10.0.2.2` | 已跑通，但不是「端上安卓」 |

**推荐路径**：先做 **A（同机）**。它把「网络」压到最小（回环，无路由、无防火墙、无 LAN 发现），剩下的全是端口权限与路径改造；A 通了再扩到 B。

**硬前提**：无论 A 还是 B，服务端都得绑 **80/443**——客户端 URL 里没有端口号（`https://gfcn-transit.gw.sunborngame.com/index.php`），hosts 也不能带端口。因此**必须有 root**（或给进程 `CAP_NET_BIND_SERVICE` 并确认 SELinux 放行，未验证）。等级 B。

## 10.2 运行时选型

服务端是**纯标准库**（见 5.8），三种运行时都可行：

| 方案 | 做法 | 优点 | 风险 |
|---|---|---|---|
| **Termux + CPython**（建议先做） | `pkg install python`，`server/` 拷到 `$HOME/gfserver` | 零改造、可热改代码、日志直接看 | 非 root 绑不了 80；要 `termux-wake-lock` 防休眠 |
| **打包进 APK**（Chaquopy / buildozer） | Python 嵌壳 APK，开机自启 | 一体化、可分发给别人 | 11 GB 数据不能塞 APK；要做前台服务与存储权限 |
| **独立静态 python** | push 一个 aarch64 CPython（无第三方依赖） | 不依赖 Termux | 需自己处理 `ssl` 的 CA 路径与 `sys.path` |

**关键事实**：`server/*.py` 没有 C 扩展、没有 pip 依赖、没有平台分支（5.9.2 已逐项核对）。「能不能跑」只取决于**有没有一个带 `ssl` 的 CPython 3.8+**，与业务代码无关。等级 B。

## 10.3 必须改的代码点（文件:行）

### 10.3.1 绝对路径（7 处，必改）

| # | 位置 | 现值 | 改法 |
|---|---|---|---|
| 1-3 | `server/state.py:18-20` | `Path(r"D:\claude\gf\gfserver\server\content\player\l1.json")` 等三行 | 改为 `BASE = Path(__file__).resolve().parent` 派生，或读 `GF_ROOT` |
| 4-5 | `server/handlers.py:320-321` | `_MAIL_PATH` / `_MAIL_TMP` | 同上 |
| 6 | `server/handlers.py:15181` | `_BATTLE_STATE_PATH` | 同上 |
| 7 | `server/fixcost.py:36` | `STC = Path(r"...\server\data\stc")` | 同上 |

改完 `grep -rn '[A-Za-z]:\\\\' server/*.py` 必须为空。注意 `state.py` 的 docstring 明确写了「三个路径是固定字面量」，那是单机研究的简化，移植时必须打破。等级 B。

### 10.3.2 客户端地址常量（3 处，必改）

| 位置 | 现值 | 用途 | 同机改法 |
|---|---|---|---|
| `server/gfserver.py:710` | `MY = "http://10.0.2.2"` | 拼给客户端的协议/公告 URL | `http://127.0.0.1` |
| `server/gfserver.py:793` | `entry = "http://10.0.2.2/passport/agreement"` | 用户协议落地页 | 同上 |
| `server/handlers.py:28664` | `CHESS_GATEWAY = "10.0.2.2:19711"` | 兵棋网关，随 `Index/guildGetGameSign` 下发 | `127.0.0.1:19711` |

建议抽一个 `SERVER_HOST` 常量（默认 `10.0.2.2`，可用 `GF_HOST` 覆盖），三处统一引用。等级 B。

### 10.3.3 端口与绑定

| 位置 | 现值 | 说明 |
|---|---|---|
| `server/gfserver.py:273` | `BIND_HOST = "127.0.0.1"` | 同机**保持**；局域网改 `0.0.0.0` |
| `server/gfserver.py:274-275` | `PORT_HTTP=80` / `PORT_HTTPS=443` | 不能改，客户端 URL 不带端口 |
| `server/chess_gateway.py:2281-2282` | `--host 0.0.0.0 --port 19711` | 已是 0.0.0.0 |

### 10.3.4 启动与运维脚本（4 个 bat 作废）

| 文件 | 作用 | Android 替代 |
|---|---|---|
| `start_server.bat` | 端口占用检查 + 后台起进程 + 调 device_prep | `nohup python gfserver.py &` + 轮询 80 |
| `stop_server.bat` | 按端口找 PID 杀 | `pkill -f gfserver.py` |
| `device_prep.bat` | 改 hosts、装 CA、补 `.usm` 占位 | shell 版；同机时 hosts 指 `127.0.0.1` |
| `setup_device.bat` | CA 修复/重灌（幂等，含自检） | 合并进开机脚本；必须以 root 跑 |

`start_server.bat` 里有两条逻辑值得保留：
1. **单实例**：Windows 用 `Get-NetTCPConnection` 守卫；Android 上改用 `flock` 锁文件更可靠（`allow_reuse_address=False` 仍然生效，两个进程绑同一端口会失败）。等级 B。
2. **启动自检**：起完轮询 `127.0.0.1:80` 是否 listen，失败打印最后 20 行日志。等级 B。

## 10.4 网络与域名劫持

### 10.4.1 hosts（同机形态）

`device_prep.bat` 里那 9 个域名，`10.0.2.2` 全部换成 `127.0.0.1`：

```
127.0.0.1 gf-cn.cdn.sunborngame.com
127.0.0.1 gfcn-transit.gw.sunborngame.com
127.0.0.1 gfcn-transit.ly.sunborngame.com
127.0.0.1 gfcn-transitheart-gw.sunborngame.com
127.0.0.1 gfcn-game.gw.merge.sunborngame.com
127.0.0.1 gf-report-data-jp-api.sunborngame.com
127.0.0.1 gf-report-data-cn-api.sunborngame.com
127.0.0.1 gf-cn.oss-cn-beijing.aliyuncs.com
127.0.0.1 gf-cn.oss.aliyuncs.com
```

**两个 OSS 域名同样必须改**：缺了会回退 APK 内置官方清单 → 无限重下 9.7 GB（4.1 节，等级 A）。

Android 上改 hosts 的可行做法（按可行性排序）：
1. root + `mount -o rw,remount /system` 直接改 `/system/etc/hosts`（MuMu 上就是这么做的，等级 A）；
2. root + bind-mount 自定义 hosts（重启失效，需开机脚本）；
3. Magisk 模块（持久）；
4. **非 root 不可行**——Android 解析优先读 `/system/etc/hosts`，没有用户态覆盖入口。等级 B。

### 10.4.2 端口绑定与 SELinux

- root 下 `bind(0.0.0.0:80)` 通常可以，但 **SELinux 可能拒绝**非系统域绑特权端口。D 级假设，验证方法：`adb shell su -c "python -c '...'"` 直接试。
- 若被拒，两条路：
  a) `setenforce 0`（临时，重启恢复）或给该域 permissive；
  b) iptables 端口重定向到非特权端口。注意回环流量走 `OUTPUT` 链，不是 `PREROUTING`：
     `iptables -t nat -A OUTPUT -p tcp -d 127.0.0.1 --dport 443 -j REDIRECT --to-port 8443`。
     需 root 且内核支持 NAT。D 级，未验证。

### 10.4.3 证书与信任库

服务端证书 `server/certs/server.crt` + `server.key` **可原样复用**：它是「同 subject + 同密钥」自签，客户端认的是 CA `gf_ca.pem`（subject hash 命名 `c05d588b.0`）。等级 A（`gf-gfserver-tls-trust`）。

两条**必须遵守**的证书口径（都踩过）：
- **不要发 CA 签发的 leaf 链**：Java 栈会报 `Trust anchor for certification path not found`，即使 `openssl verify` OK；必须直接发「同 subject + 同公钥」的自签名证书。现役 `certs/gf_full.crt` 就是这种。
- **SAN 必须覆盖所有实际访问地址**：sunborngame 全系 + 两个 OSS 域 + `10.0.2.2` / `127.0.0.1`（真机再加 LAN IP）。SAN 缺域的表现是「信任通过但 `SSLPeerUnverifiedException: Hostname … not verified`」。

装 CA 的三条路（`device_prep.bat` 已实现）：
1. `/apex/com.android.conscrypt/cacerts/` —— **游戏进程真正读的位置**；
2. zygote 命名空间里的同名 tmpfs —— 游戏进程的 mount namespace 是 fork zygote 时复制的，宿主 shell 里改的它看不到；
3. `/system/etc/security/cacerts/` —— 旧路径，兜底。

**重启必丢**：第 1、2 条都是 tmpfs，设备重启即消失，表现为「获取服务器列表失败」。所以同机部署**必须**有开机脚本重做这三步。等级 A（`gf-mumu-ops`）。

**顺序要求**：装完 CA 必须 `am force-stop <包名>` 让客户端重新继承信任库；只重启 Activity 不够。等级 A。

## 10.5 存储、I/O 与内存

### 10.5.1 数据体积（迁移成本的主体）

| 目录 | 体积 | 是否必需 |
|---|---|---|
| `server/data/cdn/` | **11 GB / 9,968 文件** | 必需（资源包 + 清单 + stc zip + 图片） |
| `server/data/stc/` | 30 MB / 140 表 | 必需（业务读表） |
| `server/content/` | 30 MB | 必需（存档/邮件/商城/公告） |
| `server/logs/` | 65 MB（会继续涨） | 可清 |
| `server/*.py` | 约 1.6 MB | 必需 |
| **合计** | **约 11.2 GB** | — |

设备剩余空间必须 ≥ 15 GB（还要留客户端自身约 3 GB + 系统）。**这是安卓化最大的成本，不是代码。** 等级 B。

### 10.5.2 路径选择

- **不要放 `/sdcard`**：FUSE 模拟层不支持完整的 `chmod`/`rename` 语义，`state.save()` 的 `L1_TMP.replace(L1_FILE)` 原子替换在 FUSE 上行为不确定。等级 C（需实测）。
- **放 app 私有目录**：`/data/data/<pkg>/files/gfserver/` 或 `/data/local/tmp/gfserver/`（root），ext4/f2fs，`rename` 原子。等级 B。
- Termux 方案：`$HOME/gfserver` 在 `/data/data/com.termux/files/home`，同为 ext4。

### 10.5.3 写放大

`state.save()` **每次变更重写整个 `l1.json`（2.6 MB）**。抽一次卡、买一件东西、领一封邮件都是 2.6 MB 写。等级 B（代码事实）。

估算：单次 2.6 MB，中端机 ext4 约 30-80 ms，另有 OS 回写。风险：
- 高频操作（十连、批量领奖）会叠加延迟，单用户场景可接受；
- 闪存寿命：按每天 1,000 次写 × 2.6 MB ≈ 2.6 GB/天，**长期跑要留意**。等级 C。

可选优化（非必需）：把 `l1.json` 拆成「大块只读 + 小块热写」，或加 WAL。**不建议在移植第一版做**——先保证行为一致。

### 10.5.4 内存

- 常驻：`handlers.py` 1.3 MB 源码 + 140 张表按需加载 + `l1.json` 2.6 MB（每次 mutate 全量反序列化）。
- 峰值估算 < 200 MB（解释器 ~30 MB + 表 + 存档 + 请求缓冲）。等级 C，需 `dumpsys meminfo` 实测。
- 客户端本身（Unity IL2CPP）在 MuMu 上约占 1.5-2 GB；同机部署总内存建议 ≥ 3 GB 可用。等级 D。

## 10.6 时间、编码、区域设置

| 项 | 现状 | Android 影响 | 处理 |
|---|---|---|---|
| 时区 | `state.now()` 用 epoch，格式化用本地时区 | Android 默认可能是 UTC | 日志会偏 8 小时；建议 `TZ=Asia/Shanghai` 或日志统一 UTC |
| 编码 | 源码 UTF-8，字符串含中文 | Android 的 `LANG` 常为空 | **必须** `export PYTHONUTF8=1`，否则 `open()` 默认编码非 UTF-8 → `UnicodeEncodeError` |
| 换行 | 日志写 `\n` | 无影响 | — |
| 伪造时钟 | `GF_CLIENT_NOW` | 无影响 | 正式部署不要设 |

`PYTHONUTF8=1` 是硬要求：`state.save()` 用 `ensure_ascii=False` 写中文。等级 B。

## 10.7 后台保活与自启

服务端被杀 = 客户端「获取服务器列表失败」。三条路：

1. **Termux**：`termux-wake-lock` + 关闭电池优化；仍需前台通知保活。等级 C。
2. **前台服务 APK**：`Service` + `startForeground`，进程内嵌 Python（Chaquopy）。最稳，但要写壳。等级 C。
3. **root + init 脚本**：`/system/etc/init.d/` 或 Magisk `service.d`，开机以 root 起 `nohup python ... &`。最接近现有 PC 体验。等级 C。

**验收判据**：设备重启后不做任何手动操作，客户端启动时 `requests.log` 出现 `newserverList` 200。

## 10.8 分阶段实施与验收（建议顺序）

> 每阶段都有客观判据，不靠感觉。

### 阶段 0：运行时可行性（不动现有代码）
1. `python -c "import ssl, http.server, json, threading; print('ok')"`。
2. `python -c "import ssl; print(ssl.OPENSSL_VERSION)"`。
3. 20 行 echo server 绑 8080，`curl 127.0.0.1:8080` 通。
4. root 试绑 80：成功→过；失败→先解决 SELinux/iptables，否则不要往下走。

### 阶段 1：跑起服务端（不接客户端）
1. 改 7 处绝对路径 + `SERVER_HOST` 常量。
2. 拷 `server/`（含 11 GB data）到设备私有目录。
3. `PYTHONUTF8=1 python gfserver.py`，stdout 应打印两行 `gfserver http/https`。
4. `curl -s "http://127.0.0.1/index.php?c=game&a=newserverList"` 返回 XML/JSON（不是 404）。
5. `l1.json` 存在且可读写（`touch` 测权限）。

### 阶段 2：客户端接通（最小闭环）
1. hosts 9 域名 → `127.0.0.1`。
2. 装 CA 三处 + `am force-stop`。
3. 启动客户端，`requests.log` 应依次出现：
   `image/ImageConfig.txt` → `newserverList` → `passport` → `getUidEnMicaQueue` → `Index/home`。
4. **过判据**：进主界面，`requests.log` 无 404（除已知可选资源）。

### 阶段 3：资源完整性
1. `python tools/verify_manifest_full.py` 0 mismatch。
2. 客户端「检查更新」不弹无限重下；`requests.log` 同一包 ≤ 3 次。
3. **过判据**：宿舍/营地/立绘/皮肤各进一次，无「资源加载失败」。

### 阶段 4：业务抽检（沿用既有 ground truth）
1. 收归：抽一次常规捕获，`l1.changes.log` 出现 `pick … draw_param=K area=[…] pick=ID` 且 `pick == area[K]`。
2. 宿舍：`Dorm/change` 后不卡编辑模式。
3. 修理：`Gun/fixGuns` → `quickFix` → `fixFinish`，`life` 到上限。
4. 前线协议：`getBonus type=99` 解锁、`type=1/2` 领取返回 `["lv:奖包id"]` 不抛异常。
5. **过判据**：四项全过，且重登后数据保持。

### 阶段 5：稳定性
1. 连续 24h，`logs/server_stdout.log` 无未捕获异常。
2. `l1.json` 大小稳定（无泄漏增长）。
3. 设备重启后免手动恢复。

## 10.9 明确未验证的假设（D 级，必须先测）

1. **root 下能否绑 80/443**（SELinux 策略）——决定方案成立与否。
2. **`L1_TMP.replace()` 在目标文件系统上是否原子**（app 私有目录应可，未实测）。
3. **Termux 的 Python 是否带完整 `ssl`/`_ssl`**（一般带，未实测本机）。
4. **同机部署时 CPU/IO 争用是否导致客户端 ANR**（MuMu 上未测，因为现在是跨机）。
5. **11 GB 迁移耗时与散热**（无数据）。
6. **`GF_MANIFEST`/`GF_DAILY`/`GF_RESUME` 在 Android 启动器里能否传入**（取决于启动方式）。
7. **兵棋 19711 是否要跟着改**（同机应可用回环；跨机需 0.0.0.0 + 防火墙）。

## 10.10 移植工作量估计（只做同机 A 形态、不改业务逻辑）

| 工作项 | 量级 | 说明 |
|---|---|---|
| 7 处绝对路径 + 3 处地址常量 | 0.5 天 | 机械改动，改完跑既有闸门 |
| 启动/停止/设备准备脚本（shell） | 0.5-1 天 | 照搬 bat 逻辑，去掉 PowerShell |
| 数据迁移 11 GB | 0.5 天 | adb push 慢，建议先 tar 再推 |
| 端口/root/SELinux 打通 | 0.5-2 天 | 取决于设备策略 |
| CA 持久化（开机脚本） | 0.5 天 | 照搬 device_prep 三段 |
| 验收（阶段 1-4） | 1 天 | 按 10.8 判据 |
| **合计** | **约 3-5 人天** | 不含业务缺陷修复 |

**结论：代码层面没有硬阻塞，真正的风险集中在「特权端口 + 信任库持久化 + 11 GB 存储」三件事上。** 等级 C（基于 5.8/5.9 实测事实推断）。

---

# 11. 工具链与回归门禁

## 11.1 工具分类（共 176 个脚本）

| 类别 | 代表工具 | 用途 |
|---|---|---|
| **发布闸门** | `verify_manifest_full.py`、`manifest_diff.py`、`trim_manifest.py`、`verify_plan2.py` | 清单逐条 SHA-1、变更只允许 append-only、重生成 `android_keys.json` |
| **资源构建** | `repack_bundle.py`、`repack_batch.py`（`--pc-extra/--from-404`）、`patch_bundle_shader.py`、`synth_he.py`、`synth_he_extra.py`、`add_bundle_entries.py` | PC→Android 重打包、shader 换装、HE 合成、补清单条目 |
| **清单修补** | `fix_entry_resname.py`、`recase_added_pathkeys.py`、`fix_cardbg_hascodes.py`、`fix_guns_hascodes.py`、`patch_hashcodes.py`、`dedupe_asset_rows.py` | 三条硬要求（resName/pathKey/hasCodes）+ hashCode 非 0 + 去重 |
| **STC 表** | `stc_patch.py`（parse/build/rewrite_zip，零改动回写字节一致）、`export_stc_tsv.py`、`find_table_by_value.py` | 改表、导表、按值找表 |
| **逆向** | `findmethod.py`、`dis_one.py`、`keyscan.py`、`clsfields.py`、`lit_slot.py`、`find_bl.py`、`find_imm.py`、`memread_va.py`、`find_literal` 系 | 方法定位 / 键名提取 / 内存读 |
| **运行时 dump** | `dis_window.py`、`dis_runtime_dump.py`、`fix_literals.py` | 反作弊加密方法体的内存 dump 与 metadata 坏字面量修复 |
| **审计** | `friend_audit.py`、`friend_teamguns_check.py`、`verify_he.py`、`_verify_factory_fix.py` | 好友 104 项 / 支援 12 项 / HE 289 包 |
| **验收** | `flagprobe.py`（方法执行指纹）、`measure_*.py`、`export_*.py` | 证明某方法「执行过」、逐像素测量 |

## 11.2 三条常用命令

```bash
# 1) 编译与端点静态检查
python -m py_compile server/handlers.py server/gfserver.py server/state.py

# 2) 清单硬门槛（必须 0 mismatch）
python tools/verify_manifest_full.py

# 3) 只读回归（不碰 L1，前后 SHA 一致）
python tools/verify_plan2.py
```

## 11.3 已保存的可复用工作流（`gfserver/.zcode/workflows/`）

| 名称 | 参数 | 用途 |
|---|---|---|
| `gfserver-code-fix` | `reportPath/items/outReport/outStatus` | 纯代码修复 + 自审 |
| `gfserver-live-acceptance` | `reportPath/items/rounds/shotsDir/outReport/outStatus/outManifest` | 实机点验（串行、截图、对账） |
| `gfserver-fix-and-live` | 上述合并 | 一条龙 |

约束：`rounds[].name` 必须唯一（同时是子代理名，重名 run 直接失败）；`world.run` 的 cwd 是 `D:\claude\gf\gfserver`，参数必须用绝对路径；`artifact.file` 要用相对 `docs/xxx.md`。

## 11.4 开发纪律（血泪换来的）

1. **禁止吃 10 GB+ 内存的脚本**：老的 `litfind.py` / `litxref.py` / `dis_tool.py` 系会全量读 `.so`（132 MB）+ numpy + 大字典，峰值 10 GB 级，机器会卡死。改用 `grep -a -o -b` 定位 + `dd` 切片。
2. **Bash 不写源码**：Mimosa 钩子会拦 `mv`/重定向/`sed -i`；改代码用 Write/Edit，移动文件用「Read + Write + rm」。
3. **同一时刻只允许一个代理用 adb**；客户端点按必须串行。
4. **不改 APK**：所有修复都在服务端与资源侧，客户端只装原包。
5. **不动宿主时间**：需要"未来"用 `GF_CLIENT_NOW` 或模拟器时间。

---

# 12. 附录

## 附录 A：302 条路由全名单（按模块，实测生成）

```
Friend (34): dormInfo cosmeticBuy mallByType9 mall list usercard visit dormGoaway praise setCard setDorm
  setTeam setIntro setMedal setMedalIsVisible applylist messagelist randomList teamAndPraisePrize
  visitRandom cosmetic search blackList messageget apply add delete refuse refuseall comment messageadd
  messagedel mallBuy teamGuns
Dorm (25): list change get_build_coin spare_name_list spare_name_modify spare_exchange gasha gasha_draw
  gasha_exchange black_exchange_list black_exchange composeBlackCard decompose coffeeshop_unlock_list
  coffeeshop_unlock kalinaFavor kalinaFavorUpLevel skinRead Medal share changeSkin get_data_cell
  giftToGun skinToGun giftToSangvis
Index (28): getMailList getMailResource quickGetResourceInMails deleteMails lockMail getOneMail
  recoverSsoc recoverEnergy home attendance getExploreMail achievement getEventInfo getEventPrize
  getEventAllPrize carnival fixUnbrokenTargets Quest refreshDailyQuest refreshWeeklyQuest listTodo
  QuickGetQuestsResourceInMails gameSetting adjutant crashLog downloadSuccess rank guildGetGameSign
Gun (34): onSpecialEffect offSpecialEffect getAllDevelopGun finishAllDevelop finishAllDevelopGun
  quickDevelop finishDevelop finishDevelopGun developMulti developGun skillUpgrade finishUpgrade
  skillUpgradeFinish finishSkillUpgrade quickUpgrade teamGun teamGuns setPosition exchangeTeam fixGuns
  quickFix fixFinish likeList like memoirList memoir contract combineGun eatGunIndex eatGun retireGun
  mindupdate preset presetToTeam
Sangvis (23): setSpecialEffect gasha gashaDraw gashaRefresh gashaReset retireSangvis getMallList
  exchangeMall teamSangvis developChip finishDevelop equipChip advance skillUpgrade finishUpgrade
  quickUpgrade duplicateIndex duplicateAward duplicateBattlefinish resolution gashaRecover preset
  presetToTeam
Mission (41): drawEvent eventDraw autoMissionPresets simulation startTrial startTrialExercise
  endTrialExercise abortTrial combinationInfo startMission startTurn teamMove battleFinish
  allyMySideMove abortMission accountMission withdrawTeam withdrawSquad withdrawSangvisTeam withdrawVehicle
  withdrawAlly allyMysideSet reinforceAllyTeam friendTeamAi allyTeamAi friendTeamMove friendTeamTurn
  reinforceTeam reinforceFriendTeam supplyTeam saveHostage endTurn startEnemyTurn fairySkillPerform
  sangvisSkillPerform vehicleSkillPerform myforceSkillPerform arbitrarySkillPerform buildingSkillPerform
  endEnemyTurn simu
Equip (19): produceRecover StartEquipDevelop develop startDevelop FinishDevelopEquip finishDevelop
  QuickEquipDevelop quickDevelop FinishAllDevelopEquip finishAllDevelop developMulti developCollectList
  gunEquip unequip eatEquip adjust resumeAdjust presetList preset
Fairy (16): teamFairy develop finishDevelop finishAllDevelop adjust adjustConfirm changeLock changeSkin
  eatFairy modExpUpdate modUpdate quickUpgrade finishUpgrade retireFairy skillUpgrade setCollect
Squad (13): train SquadTraining trainFinish trainGiveUp SquadTrainFinish strengthen SquadStrengthen
  upSkill SquadUpSkill finishSkill SquadFinishSkill quickSkill SquadChipStrengthen
Explore (9): balance getAdaptiveTeam setTeam setItem start cancel getEvent getMallList buy
Vehicle (7): exchangeEnergy exchangeEnergyMission visit visitInfo taskInfo teamUp upgradeComponent
Chess (7): gashaDraw exchangeReward index log getLogInfo getUserInfo setTeam
Automission (7): finishAutomission startAutoMission startAutomission abortAutoMission abortAutomission
  quickAutoMission quickAutomission
Daily (6): index resetMap eventOption startPlan finishPlan getExmissionLog
Chip (6): addChip strengthen strengthenMax change retire changeLock
Mall (5): staticTables gemToGiftbag gemToItem gemToMax gemToResource
Outhouse (4): establish_build establish_build_finish establish_upgrade establish_upgrade_finish
Operation (3): startOperation finishOperation abortOperation
Battlepass (3): index getAllBonus getBonus
Giftbox (2): open checkOverTime
test (2): dailyMapRouteList mapRouteSetCheck
单条 (8): Manual/ReadList Fetter/orgInfo Event/letterIndex UnlockChip UpgradeChip UpgradeChipList
  EstablishUpgradeStart EstablishUpgradeEnd
```

## 附录 B：客户端逆向事实速查

### B.1 构建

- Unity **2018.4.36f1** + IL2CPP；APK 293 MB → 解包 1.09 GB；`assets/bin/Data/` 下 **11,441 个 MD5 命名裸 SerializedFile（740 MB）**，不依赖 CDN 即可启动。
- `global-metadata.dat` **30,999,064 B 明文**（熵 5.89 / 24.7% NUL）——这是移动端能做逆向的根本原因。
- 反作弊：TP2（`libtersafe2.so` + `libtprt.so`）+ ACE（`GP6Service`），但**M0 实测零拦截零日志**；部分方法体加密。

### B.2 metadata 与方法表

| 项 | 值 |
|---|---|
| 解密 | 位置周期 XOR `0x66`，作用于 `[k*65536+4096, k*65536+20480)` 加 `[0,4096)`；前 8 字节直接写 |
| 方法数 | 150,760；stringLiteral 38,399；metadataUsagePairs 去重 124,573 |
| `Il2CppMethodDefinition` | stride **52**；`methodIndex@20`；头写 v27 但表是 **v21 fork** |
| 全局方法表 | vaddr **`0x76bd3b8`**，**143,140** 条；注册结构 `0x79711d0` |
| `Il2CppMetadataRegistration` | `0x7971250`；`types` = `Il2CppType*` 数组（16 B/项）→ 0x7479040 |
| `Il2CppTypeDefinition` | **100 B**，非标准布局（`fieldStart@44 / methodStart@48 / token@96`） |
| 字段宽度 | `fieldOffsets[i+1] - fieldOffsets[i]`；=`instance_size - offset[last]` |
| 类型覆盖 | 两 ABI 互补后 **97.51%**；剩 2.49% 两 ABI 都坏 |
| 字面量 | `USAGE_BASE = 0x7E5F368`；`dst=(addend-0x7E5F368)/8`；`enc>>29==5` 才是字面量 |
| 字面量损坏 | 磁盘 2048/38,399 条坏 → 运行时内存 dump → `metadata.memfix.dat`（`GF_META=memfix`） |
| 字符串布局 | `Il2CppString` 字符区 **`+0x14`**，length `+0x10` |

### B.3 资产与 Lua

- PC bundle **无 TypeTree**（`enable_type_tree=0`）→ MonoBehaviour 必须按精确字段布局反序列化；移动端可直接用 UnityPy。
- Lua 热修：32 B 循环 XOR key `lvbb3zfc3faa8mq1rx0r0gl61b4338fa`；402 文件 / 610 function / 395 次 `hotfix_ex` / 277 个被热修方法；**登录密码学不在 Lua 层**（已证伪）。
- `XLua.DelegateBridge` 字段 59,760 个、覆盖 3,928 类 → 热修是逐方法级的，几乎是全覆盖。

### B.4 常用工具链入口

```
findmethod.py <类> [方法]     → midx / meta
dis_one.py <meta> --str      → 反汇编（0 行 = 被加密）
keyscan.py <meta>            → 响应/请求键名
lit_slot.py --scan <meta>    → 字面量
memread_va.py 0x... +0x10 --str
```

## 附录 C：道具与表 ID 速查

### C.1 道具

| id | 含义 | id | 含义 |
|---|---|---|---|
| 7 | 誓约之证（戒指） | 41 | 采购币（上限 300,000） |
| 42 | 兑换券 | 43 | 黑卡本体 `Skin_Exchange` |
| 44 | 校准点券 | 54 | 黑卡晶片（10 片 = 1 黑卡） |
| 57 | 机动装甲能源（上限 4,000，1h +50） | 505 | 钻石（资料室加速） |
| 506 | 电池（加速） | 507 | 全局经验 |
| 509 | 妖精指令（6h/周期） | 604 | 电子脉冲（收归，上限 14） |
| 605 | 火神重工十连票 | 606 | 捕获失败补偿道具（`606-50`） |
| 140085 / 140086 | 前线协议基础/高级解锁标记 | 10606 | 协议 pt |
| 200001 | 作战报告书（3,000 exp） | 200002 | 特种报告书（10,000 exp） |
| 1500063 | 人形自选盒 | 1500375 | 装备自选盒 |
| 1500380 / 1500381 | 头像框 / 名片自选盒 | 1500385 | 装扮自选盒 |

### C.2 表

| 表号 | 内容 | 表号 | 内容 |
|---|---|---|---|
| 5000 | 道具（3,314 行 × 16 列） | 5001 | 战斗技能（当前缺表） |
| 5002 | 地图点位（61,732 行 / 3,109 图） | 5005 | 人形（675 × 63；col47 = is_additional） |
| 5016 | 关卡（第 9 列 = special_type） | 5048 | 皮肤（`skin_source`） |
| 5050 | 探索脚本（**仅 17 行**，回退池会 NRE） | 5051 | 探索回退事件池 |
| 5060 / 5131 | `affair_server` 1..113 | 5079 | 奖池（11,552 行 × 26 列） |
| 5087 | 礼物 / 融合奖励 | 5099 | 收归赛季 |
| 5100 | 收归奖励 | 5180 | 礼盒到期表（493 行；col6 = 到期串） |
| 5187 | 前线协议 | 5209 | 灰域积分（Android **9 列**） |
| 803 | 探索储物柜设施（lv6 = 8/12） | 901 | 电子脉冲 establishment（43200:1 / 14） |

## 附录 D：术语表

| 术语 | 含义 |
|---|---|
| L1 | 玩家状态存档 `server/content/player/l1.json`，115 个顶层块 |
| STC | 客户端静态配置表（250 张 `.stc`，服务端 140 张 JSON） |
| 信封 | `AC.AuthCode`（Discuz authcode 变体），服务端 `gfcrypto.py` |
| 明文 ack / CheckONE | 客户端只认 `"1"` 或 `"[]"` 的响应，必须不套 `#` 信封 |
| `fileHash` | 资源包 SHA-1，大写带横线 |
| pathKey | 清单里的资源路径，区分大小写 |
| hasCodes | 清单行的跨包依赖资产码 |
| HE | 和谐版立绘 `_he`（客户端优先请求） |
| 火神 | 收归的付费十连（`draw_type=2`，耗 605） |
| 电子脉冲 | 收归的免费捕获券（item 604） |
| 灰域 | 每日支援 / `Daily/*` |
| 盟军 | 关卡内 NPC 友军回合（`allyMySideMove`） |

## 附录 E：文档索引

| 路径 | 内容 |
|---|---|
| `gfserver/docs/M0..M5.5_*.md` | 里程碑（见 8.3） |
| `gfserver/docs/DAILY_CONTRACT.md` | 灰域契约 |
| `gfserver/docs/FUSION_BATTERY_CONTRACT.md` | 融合演习 / 电池 / 势能 |
| `gfserver/docs/INDEX_SKIN_CONTRACT.md` | 图鉴 / 皮肤 / 黑卡 |
| `gfserver/docs/ASSET_DIFF.md` | 活动关卡 / 资源差异 |
| `gfserver/docs/M33_nine_issues.md` | 九问题批 |
| `gfserver/docs/WORKFLOW_FIX_PLAN_2.md` / `_5.md` | 29 项 / 12 项批次计划 |
| `gfserver/docs/WORKFLOW_FIX_REPORT_*.md` | 各批次实机报告 |
| `gfserver/docs/ANDROID_SERVER_PREREQUISITES.md` | **本文** |

---

## 结语

这套本地移植的复杂度不在「协议」——协议已经全解，302 个端点也都能回；真正的复杂度在**客户端的隐式契约**：哪个键必须是什么形状、哪个字段缺了会静默跳过、哪个资源必须带 `hasCodes`、哪个值的类型错一位就重启客户端。

搬上 Android 时，这些契约**一条都不会变**——变的只有路径、端口和信任库。所以本文把契约放在前面、把部署放在后面：**先确认行为等价，再谈搬家**。

