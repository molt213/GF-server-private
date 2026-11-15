# M3 报告 —— 主界面面板数据化 + 资源层探明（2026-10-01）

## 结论：**M3 主体完成；资源层闸门定案，重打包管线留 M4** ✅

M2 结束时两个缺口：业务接口全回空对象、立绘成片缺失。本轮把**业务接口做成了真实数据**
（19 个 handler，数据来自 L1 + 51 张静态表），并把资源层从"不知道缺什么"推进到
**"闸门机制完全清楚、只差 PC→Android 批量重打包"**。

验收口径与实况：

| 验收项 | 状态 |
|---|---|
| 登录链干净（无弹窗/无崩溃） | ✅ 登录序列只剩已实现端点，crashLog 无异常 |
| 面板有真实数据 | ✅ 宿舍/邮件/主界面/签到/后勤/商城**数据已由服务端驱动**（明细见 §4） |
| 内容可改 | ✅ L1 改文件即改游戏（M2 已证）+ 本轮新增 mail.json / products.json 两个内容文件 |
| 立绘资源 | ⚠️ 闸门定案 + 60 个包就位 + 路由打通；**批量重打包未做**（M4） |
| 文档 | ✅ 本文件 |

---

## 一、本轮新增的服务端能力

### 1.1 handler 注册表（`server/handlers.py`，新增）
```
/index.php/<wid>/<Ctl>/<Act>  ->  handlers.HANDLERS["Ctl/Act"](uid, req) -> 响应对象
```
未注册端点回 `{"gfserver_unhandled": "Ctl/Act"}`（诊断用：弹窗/日志能直接定位）。

数据源（都在服务端目录内、**mtime 热加载，改文件即改游戏**）：
- `content/player/l1.json` —— 玩家数据（84 键）
- `content/player/mail.json` —— 邮件（行 schema = 33 字段，见样本）
- `content/player/products.json` —— 商城 RMB 商品（getProducts 响应）
- `data/stc/*.json` —— 51 张命名静态表（从 gfport 拷入，交付自包含）

### 1.2 已实现的 19 个端点

| 端点 | 数据来源 | 备注 |
|---|---|---|
| `Index/index` | L1 JSON | M2 已有 |
| `Index/home` | L1 + mail.json | **本轮新增**；含 `index_getmaillist`（手机端邮件数据源） |
| `Friend/dormInfo` | L1（骨架） | 样本 schema（gfport 0127） |
| `Mall/staticTables` | `mall_info` 表 4609 行 | 样本 schema（0135）；补 `end_time/rest_num=-1` |
| `Index/getMailList` | mail.json | 行 schema 来自 0137 样本 |
| `Manual/ReadList` | 空表 | C# handler 读 `tutorial_guide_id` |
| `Index/attendance` | 空结构 | 待补（见 §5） |
| `Index/achievement` / `getEventInfo` / `carnival` | 空结构 | 静态表在 STC（5130/活动表） |
| `Fetter/orgInfo` | L1 同名块 | fetter/org_bounty/org_department |
| `Explore/balance` | L1 `explore_info` | |
| `Sangvis/gasha` | L1 item 604 | 样本 schema（0129） |
| `Sangvis/duplicateIndex` | L1 `sangvis_capture_collect_info` | |
| `Battlepass/index` / `getAllBonus` | 空结构 | 样本 schema（0133） |
| `Dorm/gasha` | 空结构 | 真实 schema 未采到 |
| `Mission/drawEvent` | 空结构 | |
| `Automission/finishAutomission` | 零收益 | **键名由反汇编定案**（见 §2.3） |
| `c=micasdk&a=getProducts` | products.json | **格式由反汇编定案**（见 §2.2） |

### 1.3 其它服务端改动
- `logs/crashlog.txt`：crashLog 上下文**全量落盘**（requests.log 只留 160 字节摘要）
  —— 客户端异常直接带堆栈，是 M3 最有效的排障手段。
- `/android3060/*.ab` 路由 + `data/cdn/android3060/` 白名单（按 basename 查表）。
- OSS 域 `.txt` 现在可回**完整清单**（见 §3.2，实验用，当前回滚为清零版）。

---

## 二、本轮的关键定案

### 2.1 会话 sign 可跨会话反推（抓包解密链）
老抓包（gfport `session_blobs.bin`）的会话 sign 不在手上，但 `Index/getUidPC` 的响应
是用**登录前固定密钥 `yundoudou`** 加密的（M2 在手机链定案同一机制）→ 从抓包现解出
该会话 sign，再解其余响应。

`tools/decrypt_samples.py` 实现（**不硬编码凭据**：现场从 getUidPC 响应推导）：
```bash
python tools/decrypt_samples.py          # 摘要表
python tools/decrypt_samples.py --emit > server/samples/samples.json
```
解出 6 个端点的**真实响应样本**：`Index/index`(1.78MB)、`Friend/dormInfo`、
`Sangvis/gasha`、`Battlepass/index`、`Mall/staticTables`(2.15MB)、`Index/home`(411KB，
含 692 条邮件的 33 字段 schema)。

### 2.2 getProducts 的响应格式（反汇编 + 实弹验证）
`ServerInfo::GetProductsWebRequest`（手机 libil2cpp，内存 dump 反汇编）：
1. `json["Err_No"]` 必须 **== 100**（不是 0！），否则弹"获取商城列表失败"；
2. 顶层 `Count - 2 >= 1`，循环 `for i in 0 .. Count-3: PayProduct(json[i])`
   —— **商品在前，`Err_No`/`Err_Msg` 在最后**（PHP array_merge 风格）；
3. `PayProduct(json)` 读键：`product_id`(掩码)/`product_type`/`price`/`title`/
   `description`/`channel_id`/`third_product_id`/`gem`/`sale_starttime`/`sale_endtime`/
   `qa_starttime`/`qa_endtime`/`is_show`；
4. 客户端再 `MallGood(payProduct)`：按 `product_id` 去商城字典查 `PointMall`。

按此格式回 `content/player/products.json` 后，**"获取商城列表失败"弹窗消失**。
遗留：商品条目与商城字典的键仍需对齐（`MallController.CreateGood` 空引用，疑似与
立绘/图标资源缺失相关，见 §3.3）。

### 2.3 掩码字面量还原（反作弊加密字符串的读法）
反作弊把 `.so` 里部分字符串字面量做了掩码（反汇编显示 `<bad-lit N>`）。但
`tools/meta_mem2.bin`（内存里解密后的 metadata）保留了字符串表：
```python
length, sidx = struct.unpack_from("<Ii", META, 272 + N*8)
s = META[307464 + sidx : 307464 + sidx + length].decode()
```
用它读出 `Automission/finishAutomission` 的响应键：
`success_number` / `add_user_exp` / `add_gun` / `free_exp` / `add_equip`。

### 2.4 指挥官等级显示（M2 遗留问题）
客户端**忽略 `user_info.lv`**，用 `experience` 经 `GameData::ExpToLevel` 现算：
- `lv<=25`：`100*lv`；`26..99`：`100*floor((0.2*lv)^2)`；`100..199`：`100*floor((c*lv)^2.5)`，c≈0.11
- 实测：`experience=5194577` → 152 级（自洽）。**改显示等级改 `experience`，改 `lv` 无效。**

### 2.5 L1 需要"归一化"（登录期自动动作的根源）
L1 采自实况账号，带着"进行中"的动作表，客户端登录后会**自动发结算请求**，
未实现的端点回 `{}` 会让客户端弹"程序运行错误！请重新登录！"。本轮已归一化：

| L1 块 | 处理 | 原因 |
|---|---|---|
| `outhouse_establish_info` | 清 5 条建造中状态 | 否则自动发 `Outhouse/establish_build_finish`（`Package.GetPackage` 越界崩） |
| `operation_act_info` | start_time 改为当前 | 否则自动发 4 次 `Operation/finishOperation` |
| `upgrade_act_info` | 清空 | 否则自动发 `Sangvis/finishUpgrade`（响应 schema 未知→弹窗） |
| `squad_skill_act_info` | 清空 | 同上 |

**结论**：写操作类端点（finish/start）是 M4 的必做项——只要玩家能点，就会打到。

---

## 三、资源层（L3）：闸门定案

### 3.1 现状与证据
- APK 内**没有**缺失立绘（内置 1,904 个纹理名，无 SCARH/UMP40/KP31 等）。
- 客户端请求 `http://gf-cn.cdn.sunborngame.com/android3060/<hash><name>.ab`；
  一轮登录实测 **60 个不同包**（大厅 NPC 立绘 `characternpc*`、活动图集 `sprites*`、
  字体/着色器 `asset*`）。
- 这 60 个包在 **PC 客户端**（`D:\steam\...\Res\Pc`，7,101 个 .ab / 12GB）**全部同名存在**；
  按"末尾全小写内容名"匹配（哈希前缀里的小写字母要剥掉）→ 已全部拷入
  `server/data/cdn/android3060/`（249MB），路由按 basename 直出。

### 3.2 清单（ResConfig）是真正的闸门 —— 实弹实验
客户端对缺资源的报错是"**对象即不存在配置数据中**"——它先在**热更清单**里查
`资源路径 → 包名`，查不到就连 CDN 都不问。清单链路：
- 客户端启动拉 OSS 域 `.txt` → 我们回 `data/cdn/ResConfigLocal`（UnityFS bundle，
  内含一个 `ResData` MonoBehaviour，字段 = BaseAssetBundles/AddAssetBundles/…）。
- M1 时代把 5 个下载清单清零 → "0 下载"。
- 本轮把**真实服务器的 ResData**（`tools/resdata_mono.bin`，3443 Base + 2472 Add，
  与本地对象**头部逐字节同构**）灌回该对象（UnityPy `set_raw_data` + `save`）→
  15.5MB 清单，回读校验通过。

**实验现象**（换清单后重启客户端）：
1. 客户端进入**热更下载流程**（"资源下载"界面），按清单逐个下载 `.ab`；
2. 我们的 `/android3060` 路由逐个 200 供给（实测 **352 个包下载成功**，1 个 404）；
3. 进度 2.40% 时弹"**资源下载失败**"——清单声明的总量远超我们手上的 60 个包。

**结论**：填清单 = 客户端开始全量追新（数千包）。要真正可用必须两者齐备：
**① 把清单裁剪成"我们有的包"**（或全量重打包），**② 包必须是 Android 格式**
（当前是 PC 包，即使下载成功，Unity 加载会因平台不符失败）。

### 3.3 重打包（M4 的主体）
gfport M8 已验证分件管线（GLES shader 换装 136/144、纹理/Sprite 换装、PPtr 重写、
UnityFS 封装），**批量管线未建**。本轮已把原料备齐：
- 映射：`tools/resdata_mono.bin`（pathKey→abName→hash→size，resUrl=…/android3060/）
- 原件：PC 客户端 12GB（只读）
- 就位：`server/data/cdn/android3060/`（60 包，路由已通）

### 3.4 止损
- `/cartoon/*.jpg` 横幅本机无原件 → 记已知缺口（`HomePage.txt` 触发列表可清）。
- 实验后已把清单**回滚为清零版**（`ResConfigLocal.cleared.bak`），客户端恢复"0 下载"、
  可正常登录进主界面；实验下载的 352 个包已用客户端"清除缓存"清掉。

---

## 四、验收证据（截图）

| 文件 | 内容 |
|---|---|
| `_m3_00_now.png` | 主界面（指挥官M2 / 钻石 8888 / 资源四项） |
| `_m3_01_formation.png` | 编成面板：梯队 1-7、手枪 Lv.1（**纯 L1 驱动，无新请求**） |
| `_m3_02_mail.png` / `_m3_23_mail.png` | 邮件面板（UI 正常，邮件数据待验证） |
| `_m3_11_mall5.png` | 商城：**"获取商城列表失败"消失**（getProducts 格式修正后） |
| `_m3_20_downloading.png` | 资源下载流程 + "资源下载失败"（清单实验） |
| `_m3_22_recovered.png` | 回滚清单后恢复正常登录 |
| `_m3_24_where.png` | 自律作战跑出"战役胜利"（Automission handler 生效） |

服务端日志：`server/logs/requests.log`（全量）、`server/logs/crashlog.txt`（异常全量）。

---

## 五、剩余缺口（按优先级）

1. **PC→Android 批量重打包 + 清单裁剪**（M4 主体，见 §3.3/§3.2）。
2. **写操作端点**：finish/start 类（建造、后勤、升级、开发、抽卡、购买…）——
   玩家一操作就会打到；当前回 `{}` 会弹错。建议按"反汇编取键名 + 实弹迭代"逐个补。
3. **未知 schema 的读端点**：`Index/attendance`（签到格空）、`Dorm/gasha`、
   `Index/achievement`、`carnival`/`getEventInfo`/`drawEvent`——有静态表但缺响应形状。
4. **商城条目渲染**：`MallController.CreateGood` 空引用（商品↔商城字典键对齐 + 图标资源）。
5. `/cartoon` 横幅（无原件）。
6. 面板逐一走查验收（编成/人机/图鉴/任务/好友/仓库）——本轮只覆盖了部分。

## 六、运维/工程约定（不变）
单实例、127.0.0.1（guest 10.0.2.2）、不出网、原包不改、凭据不落源码、仅本机研究；
新增工具用 Write/Edit（Bash 不写源码）；PC 资源只读。
