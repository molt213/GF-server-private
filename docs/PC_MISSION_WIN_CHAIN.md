# PC 官方客户端判胜链取证（2026-11-21）

> 数据来源：Steam 版 `GIRLS' FRONTLINE`（Unity 2018.4 IL2CPP，build P1DABAOJI0126）
> 的 `global-metadata.dat`，**从运行中的进程内存取出明文**（磁盘版是加密的）。
> 产物：`.tmp/pc_metadata_from_mem.dat`（32,881,048 B）、`.tmp/pc_types_full.txt`
> （19,389 类型）、`.tmp/pc_win_chain.txt`（判胜链反查）。

---

## 0. 磁盘 metadata 的加密形态（为什么必须走内存）

| 观测 | 结论 |
|---|---|
| 头 8 B = `af1bb1fa` + `98b9f501` | magic + **size(32,881,048)**，不是 version |
| 全文件熵 7.27~7.96，无明文区 | 全量加密 |
| 全局 `0x00` 占比 **0.23%**（手机版明文 32.97%） | **排除**逐字节双射（XOR/S-box/ADD/置换） |
| 重复 8/16/32/64 B 块 delta 的 gcd **恒为 128** | 128 字节是块周期 |
| `lag=8/16/32/64` 自相似率 0.2~0.5%（随机 0.39%），`lag=128` = 14.52% | 块内结构被打散、块间保留 |
| 同块内两位置互信息 1.0~1.9 bits（明文同量级） | **无扩散**，逐位置变换 |

⇒ 模型：`cipher[i] = T_i(plain[perm(i)])`，`perm` 是 128 字节块内固定置换，
`T_i` 是每位置双射。密钥空间 128! × 256¹²⁸，**静态不可恢复**。

`GameAssembly.dll` 本身**完全明文**（`.text` ent 6.33、`il2cpp` 56 MB ent 6.50，
`48 83 ec 28` 标准序言），但 `0xFAB11BAF` 常量 0 次出现、`global-metadata.dat`
字符串零引用 ⇒ 解密由 packed 的 `NEP2.dll` 在文件层截获。

**取明文的方法**：启动 `GrilsFrontLine.exe`，等 il2cpp 初始化后，
`VirtualQueryEx` + `ReadProcessMemory` 扫 `af 1b b1 fa`，命中两个：
- `MEM_MAPPED / PAGE_READONLY` = 加密文件映射（跳过）
- `MEM_PRIVATE / PAGE_READWRITE` = **解密后的堆缓冲**（取这个）

---

## 1. 解密后的结构

```
offset 0   magic 0xFAB11BAF
offset 4   size 32,881,048
offset 8   标准 Il2CppGlobalMetadataHeader 66 个 int32（264 B）
offset 272 起：string literal 区
```

`Il2CppTypeDefinition` **stride = 100**（非标准；标准 2018.4 是 92）：
与手机版 `gf-metadata-recovered` 的列图一致 —— `counts` 从 `+76` 起 8 个 uint16，
`token` 在 `+96`。用「首个类型名是 `<Module>`」判定 stride（92 会解出
`corlib`/`sUnnamedAnyElement` 这类错位名）。

各表规模（PC vs 手机版）：

| 表 | stride | PC 行数 | 手机版 |
|---|---|---|---|
| typeDefinitions | 100 | **19,389** | 17,605 |
| methods | 52 | **161,507** | — |
| fields | 12 | **162,184** | — |
| properties | 20 | 31,959 | — |
| parameters | 12 | 137,757 | — |
| string heap | — | 4,092,012 B / 210,836 段 | — |

**方法 → 代码**：`.rdata rva=0x3FC1380`，167,434 个 `Il2CppMethodPointer`。
`MethodDefinition +20` = 该表下标 → 函数 VA（ImageBase `0x180000000`）。

---

## 2. 判胜链（PC 版）

### 2.1 类型与方法

| 宿主 | 成员 |
|---|---|
| `MissionCombination` | `win_step` / `win_type`（string） |
| `MissionInfo` | `get_useWinType` / `get_win_type` / `get_useWinStep` / `get_win_step` / `win_typeHistory` |
| `MissionResult` | `LoadWinTypes(p=1)` → `win_type_ids: int[]` |
| `MissionAction` | `CheckWinStep(p=2)` |
| **`DeploymentUIController`** | **`CheckAllWinType` / `CheckWinStep` / `CheckWinTypeAnd(p=4)` / `CheckWinTypeOr(p=4)` / `CheckWinTarget`** |
| `DeploymentCampaignExplain` | `ShowActivityWinType` / `CheckWinType(p=2)` / `ShowCheckWinType` / `InitWinStep` |
| `GF.Battle.BattleController` | `OnBattleFinish` / `RequestBattleFinish` / `get_isBattleFinished` / `TriggerBattleFinishEvent` |

判胜 UI 挂在 **`DeploymentUIController`（部署大地图）**，不在战斗场景 ——
这就是手机版「`CheckAllWinType` 会跑、`CheckWinStep` 不跑」的结构原因。

### 2.2 5073 `StcMission_win_type_config`

列：`id, type, arguments, extra_language, is_hidden, is_show_count`（1176 行，
id 可到 6,410 万）。**客户端代码里没有任何 type 立即数比较**（在 53.4 MB
`il2cpp` 段搜 1101/1102/1103/1303/1305/1401/1402/1404/1405/1406/1407 全部 0 处，
只有 2302 有 4 处、1310 有 2 处）⇒ **type 不作为客户端分支，只用于显示文案；
真正的判定在服务端**。

### 2.3 5106 `StcMission_win_step_control`

列：`id, win_step, lose_step, next_id, lock_id, related_missionkey`（242 行）。
`5106` 的 id（419919/490401/583401…）与 5016 的 mission_id（1..10002）**不重叠**
⇒ 是独立编号的条件节点树。

`win_step` 取值形态：叶子 `win0`(111) / `win1`(7) / `win2`(4) / `win3`(3)，
内部节点是 id 表达式：`419921|419922`（`|`=OR）、`1060801,1060804`（`,`=AND）。

**`win0` 等叶子在 `GameAssembly.dll` 与 metadata string heap 里都不存在**
⇒ 客户端不解析 5106，它只是「启用胜负判定」的开关；条件树是给服务端的。

5016 里只有 **66 个任务**有 win_step（不含 13/14 章）。

---

## 3. 5073 的 type 语义（args 形态 + 服务端已校准部分）

| type | 行数 | args 形态 | 语义 | 服务端 |
|---|---|---|---|---|
| 1101 | 223 | `111` / `204,347` | 点位归属（id 列表） | ✅ |
| 1102 | 17 | `1` / `3` / `201` | **该类型点位全部归我方** | ✅ |
| 1103 | 11 | `3:4` / `201:3` | 类型:数量 | ✅ |
| 1106 | 4 | `2` | 我方据点数 ≥ N | ✅ |
| 1205 | 5 | `335403:0` | 建筑（id:状态） | ❌ |
| 1206 | 1 | `335403:0` | 建筑 | ❌ |
| 1207 | 19 | `331402:2,331403:2` | 建筑（id:数量） | ❌ |
| 1208 | 2 | `333203:2,...` | 建筑 | ❌ |
| 1209 | 3 | `1:1:14` | 建筑 | ❌ |
| 1301 | 34 | `6` / `12` | 击杀数 ≥ N | ✅ |
| 1303 | 218 | `7:1` / `27:1` | 指定敌队/点位击败 | ✅ |
| 1304 | 1 | `9130901,91443` | id 列表 | ❌ |
| 1305 | 42 | `0` / `999` | 全歼（args 是标志） | ✅ |
| 1306 | 36 | `334601:1,...` | id:数量 | ✅ |
| 1309 | 49 | `9040101,505` | 所有敌人点位清空 | ❌ |
| 1310 | 2 | `0` | — | ❌ |
| 1401 | 14 | `6` | 回合 ≤ N | ✅ |
| 1402 | 79 | `4` / `7` | 回合 ≥ N | ✅ |
| 1404 | 66 | `1` / `2` | 救人质 ≥ N | ✅ |
| 1405 | 24 | `1` / `2` | 补给线回合 ≥ N | ✅ |
| 1406 | 37 | `420211:0` | 5031 特殊点位实例 | ❌ |
| 1407 | 267 | `420316:1` | 5031 特殊点位实例（第二段 1~37 是数量/等级） | ❌ |
| 1408 | 2 | `9006:1` | 队伍/道具 | ❌ |
| **1409** | 4 | `1,2,3,301,...,10:0` | **类型列表:状态（失守数）** | ❌ |
| 2204 | 1 | `0:2:11` | — | ❌ |
| 2302 | 10 | `0` / `2` | 杀敌 ≤ N（银牌） | ✅ |
| 2403 | 4 | `0` | — | ❌ |
| 2406 | 1 | `1` | — | ❌ |

---

## 4. 覆盖率诊断（按 5016 引用计数）

| 字段 | 已实现 | 未实现 |
|---|---|---|
| `win_type` | 1011 次引用（1305:374 / 1303:150 / 1402:113 / 1101:104 / 1102:100 …） | **230 次（18.5%）**：1407:148、1406:33、1309:23、1207:15、1205:4、1209:3、1208/1206/1310/2403 各 1 |
| `lose_type` | 5 次 | **504 次**：1409:406（主力，id=500000/500001）、1407:91、1406:7 |
| `medal_type_silver` | 80+ | 1407:16、1406:11、2403:3、1207:2… |

**主线（campaign ≥ 0）只剩 2 关受影响**：

```
mission 129 (13-5)  win_type=9130500 → type=1309
mission 132 (13-6)  win_type=9130800 → type=1207
```

其余 1~14 章全部落在已实现 type 上。`lose_type` 的未实现项集中在
**campaign=-404** 等活动模式（不影响主线）。

---

## 5. 13 / 14 章逐关配置（官方原值）

| mission | 章节 | win_type | 5073 行 | type / args | 判定口径 |
|---|---|---|---|---|---|
| 125 | 13-1 | `1` | id=1 | 1102 / `1` | 两个 type=1 点位（91125 我方 / 91152 敌方指挥部）**全部**归我方 |
| 126 | 13-2 | `9130200` | ✔ | 1404 / `1` | 救 1 人质 |
| 127 | 13-3 | `9130300` | ✔ | 1101 / `91256` | 点位 91256 归属 |
| 129 | 13-5 | `9130500` | ✔ | **1309** / `9130501,91330` | ❌ 未实现 |
| 130 | 13-6 | `9130600,9130601` | ✔ | 1303 + 1101 | `9130601:1` 击败 / `91346` 归属 |
| 131 | 13-1 紧急 | `9130700` | ✔ | 1404 / `1` | 「请在人群中找寻并带回原本的M16A1心智」（语言表原文） |
| 132 | 13-6 | `9130800` | ✔ | **1207** / `9130801:2,...` | ❌ 未实现 |
| 133 | 13-3 | `1` | id=1 | 1102 / `1` | 同 13-1 |
| 134 | 13-4 | `3` | id=3 | 1305 / `0` | 全歼 |
| 135~156 | 14 章全部 | `13501` | id=13501 | **1402 / `2`** | 坚持到第 2 回合（与 `expect_turn=2` 一致） |

---

## 6. 复现工具

| 脚本 | 作用 |
|---|---|
| `.tmp/memdump_meta2.py` | 从进程内存取明文 metadata（只读，不注入） |
| `.tmp/pcmeta_parse.py` | header 66 字段 + 各表 stride + string heap 关键词 |
| `.tmp/pcmeta_types.py` | 类型表解析（stride 判定）+ 导出类型/字段/方法 |
| `.tmp/pcmeta_query.py` | 方法/字段 → 宿主类型反查 |
| `.tmp/pcm_findtable.py` | 定位全局 methodPointers 表 |
| `.tmp/pcm_dis_win.py` | 判胜方法单函数反汇编 |
| `.tmp/pc_lang_probe.py` | 解 `assettexttable.ab` 查条件文案 |
