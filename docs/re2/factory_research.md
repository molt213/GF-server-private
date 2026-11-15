# 工厂 / 收归 / 模拟 逆向定案（2026-10-19，第二轮回查）

范围：L1 低级建筑之外的本轮 7 个问题——捕获概率与失败补偿、火神池、5104 内核商店、
`Mission/simulation` schema、`Equip/eatEquip`、妖精快速制造、`obtain_ids`/公式池。

只读。没有改 `handlers.py`，没有启动服务器，没有写 L1。

## 0. 证据口径与工具

本轮新写了只读反汇编器 `gfserver/tools/re2_dis.py`：

- 磁盘 `libil2cpp.so` 里被反作弊加密的方法体，自动改读 `gfserver/tools/_seg_<i>.bin`
  （运行时内存 dump，8MB/段，`vaddr = i*0x800000`；已验证 `RequestSangvisGashaDraw`
  `0x2950f34` 在 dump 内是明文 `sub sp,sp,#0x90`，磁盘是乱码）。
- `adrp+add` 解析 C 字符串；`adrp+ldr` 解析 metadata usage 槽
  （`cg_roff.npy`/`cg_radd.npy` + `metadata.memfix.dat`）。
- BL 目标用 `symmap.tsv` 标注。

实际用过的命令（均可复现）：

```bash
cd /d/claude/gf/gfserver/tools
python re2_dis.py 0x2b156f4 180          # RequestExchangeMallList::SuccessJsonHandleData
python re2_dis.py 0x2950f34 340          # SangvisCaptureController::RequestSangvisGashaDraw
python re2_dis.py 0x294c4f8 180          # CaptureSangvisVip
python re2_dis.py 0x320b824 70           # <CaptureSangvisNormal>b__1
python re2_dis.py 0x320b930 70           # <CaptureSangvisNormal>b__3
python re2_dis.py 0x282689c 240          # RequestSangvisExchangeMall::SuccessJsonHandleData
python re2_dis.py 0x3e42650 130          # Cmd.StcSangvis_exchange_mall::_Pack (RT dump)
python re2_dis.py 0x2383c08 900          # RequsetSimulationRaid::SuccessJsonHandleData
python re2_dis.py 0x39944b8 130          # ResearchEquipmentStrengthenController::CalculateExpFromList
python re2_dis.py 0x3992594 180          # OnClickCapsule
python re2_dis.py 0x3994f74 120          # GetResourceCost
python re2_dis.py 0x3994944 80           # GetLevelToBeAdded
python re2_dis.py 0x263e378 180          # RequestStartFairyDevelop::Request
python re2_dis.py 0x2b1a42c 120          # RequestFairyDevelopFinish::Request
python clsfields.py --exact cmd.stcsangvis_exchange_mall cmd.stcgun cmd.stcequip cmd.stcfairy
python gfserver/tools/find_bl.py 0x294c4f8 --name
```

数据表直接读：

- `gfserver/server/data/stc/5097.json`、`5104.json`、`5005.json`、`5038.json`、
  `5115.json`、`game_config_info.json`、`sangvis_gasha.json`、`gun_obtain_info.json`
- `D:/claude/gf/port/out/stc/tables2/5097.json`、`5100.json`、`5068.json`、`5181.json`
  （服务端目录把 5099/5100 存成 `sangvis_gasha.json`/`sangvis_gasha_reward.json`；
  5068/5181 服务端没有，分别用 `port/out/stc/tables2` 与
  `gun_obtain_info.json` 对照）

---

## 1. 捕获成功率 1★100 / 2★50 / 3★25 与 draw_type 的精确映射

### 1.1 数据事实（confirmed）

`5097 StcSangvis_type` 只有 3 行（`gfserver/server/data/stc/5097.json`；
列名同时被 `_columns.json` 和 `Cmd.StcSangvis_type` 字段序双重确认）：

| id | name | daily_successr(14) | author_successr(15) | trans_num(19) |
|---:|---|---:|---:|---|
| 1 | BOSS | 2500 | 10000 | `-1,-1` |
| 2 | 精英 | 5000 | 10000 | `606:50,606:50` |
| 3 | 普通单位 | 10000 | 10000 | `606:50,606:50` |

`5100 StcSangvis_gasha_reward`（`port/out/stc/tables2/5100.json`，
列 `id,sangvis_id,reward_type,single_num_weight`）的 `reward_type` 分布：

- `5` = 1574 行，`sangvis_id` 全是 `3xxx`（普通单位）
- `3` = 1238 行，全是 `2xxx`（精英）
- `1` = 148 行，单 BOSS `1xxx`
- `2` = 11 行，多选 BOSS（`1001,1002` 等）

所以：

- **1★ = 5097 id 3（普通单位）**：`daily_successr=10000` → 100%
- **2★ = 5097 id 2（精英）**：`daily_successr=5000` → 50%
- **3★ = 5097 id 1（BOSS）**：`daily_successr=2500` → 25%
- 三者的 `author_successr` 都是 10000 → 100%

`handlers.py:4960` 的 `SANGVIS_REWARD_TO_TYPE = {"1":1,"2":1,"3":2,"5":3}` 与上表一致；
`handlers.py:5105 _sangvis_success_rate` 的取列（0→14，1/2→15）只对 **draw_type=2**
成立，对 draw_type=1 不成立（见 1.2）。

### 1.2 draw_type 的真实语义（confirmed）

请求键在 `RequestSangvisGashaDraw::Request`（`0x28296b0`）：
`gasha_id`、`draw_type`、`draw_param`、`if_event`（slot 0x7a5bd70 / 0x79fc730 / 0x79d4120）。

C# 侧唯一的构造点（`find_bl.py 0x282956c`）：

| 调用点 | draw_type | draw_param | if_event | 含义 |
|---|---:|---:|---:|---|
| `SangvisGashaponDrawBoxController::Capture` → `CaptureSangvisVip` `0x294c6d8-0x294c6ec` | 2 | **10（硬编码）** | 1 | 火神/VIP 抽取箱 |
| `<CaptureSangvisNormal>b__1` `0x320b894-0x320b8ac` | 1 | `[displayclass+0x1c]`（调用参数） | 1 | 普通捕获（事件） |
| `<CaptureSangvisNormal>b__3` `0x320b9a0-0x320b9b8` | 1 | 同上 | 0 | 普通捕获（普通） |

`draw_type=0` 在实抓里存在（`server/logs/mission_bodies.log:9008,9047,9467`：
`{"gasha_id":153,"draw_type":0,"draw_param":1,"if_event":0}`），但**没有任何 C# 构造点**；
它来自 xLua/免费入口。关键证据：`SuccessJsonHandleData` 对 `draw_type=0`
直接落到 `0x2829f08`（`sangvis_gasha_info` 处理），**完全不做本地扣币**；
而 `draw_type=1` 有 604 扣币、`draw_type=2` 有 605 扣币。因此
`draw_type=0` 最可能是**每日免费/试用抽取**（客户端对应 `drawFreeBomb`/
`freeTrialObj` 一组 UI），服务端应按免费次数限制，不能扣 604。
当前 `handlers.py:5385` 对 0 也走 `daily_price`，会误扣 604。

`RequestSangvisGashaDraw::SuccessJsonHandleData`（`0x28299d8`）本地扣币分支给出铁证：

- `gashaId==0` → 只置全局标记；
- `draw_type==1 && if_event==0` → `SanvisCaptureGasha::get_normalCoinItem`（`0x2829bd4`），
  即 5099 `daily_price` 的 **604**；
- `draw_type==2` → `get_vipCoinItem`（`0x2829d28`），即 5099 `author_price` 的 **605**；
- `draw_type==0` → `0x2829f08`，不做本地扣币。

5099 样本行的 `draw_type_count` 为 `"14,0"`（`server/samples/samples.json`，
gasha_id 151），说明槽 0 = 普通/电子脉冲、槽 1 = 火神；与 `handlers.py:5417`
的 `slot = min(draw_type, 1)` 方向一致。

**结论（confirmed）**：

```
draw_type 0                 : 免费/试用（客户端不扣 604/605）；成功率仍按 daily_successr
draw_type 1, if_event=0     : 604 日常券 + 5097.daily_successr   (1★100/2★50/3★25)
draw_type 1, if_event=1     : 事件券（客户端从事件字典取，非 604/605）
draw_type 2                 : 605 火神券 + 5097.author_successr (全 100%)
```

`handlers.py:5385` 的
`col = "author_price" if draw_type in (1, 2) else "daily_price"` 以及
`_sangvis_success_rate` 的 `1/2→author` 都是**错的**：draw_type=1 应是 daily。
实抓 `draw_type=1,draw_param=2` 的十连（`mission_bodies.log:15466`）如果按当前代码，
会白扣 605/用 100% 概率。

### 1.3 失败补偿：四资源 + trans_num 的真实数值

**(a) `trans_num`（confirmed，表值）**

- BOSS 行：`-1,-1`
- 精英/普通行：`606:50,606:50`

`5000` 道具表：`606 = sangvis_exchange_item`（融合势力交换道具），确认 trans_num
发的是融合养成道具，不是四资源。

`-1` 不是合法道具；现有 `_sangvis_trans_pairs`（`handlers.py:5123`）对 BOSS 回退
`606:50` 是合理兜底。重复条目 `606:50,606:50` 的口径**未证实**：
数据里没有第二张表说明重复 id 是“累加”还是“去重”。当前 `_gasha_compensation`
（`handlers.py:5134`）用 `max()` 每次失败给 **50**；如果要按“两条都发”则是 **100**。
两种都可能，不能把其中一种写成已验证。

**(b) 四资源（不成立，confirmed 的负面结论）**

`game_config_info.json:2391`：

```json
{"parameter_name":"sangvis_cost_res","parameter_type":"string","parameter_value":"10,10,1,1"}
```

但它的客户端消费点是 `SangvisTeam::get_CostRes`（VA `0x28a428c`，函数体在 RT dump 内）：

- `Data::GetString("sangvis_cost_res")`（`0x28a4398-0x28a43ac`）
- `String::Split(',')`（`0x28a4410`），`Int32::Parse` 四次（`0x28a4444..0x28a44c8`）
- 结果写成 `Vector4` 存到 `SangvisTeam+0x6c..0x78`（`0x28a44ec`）

该 Vector4 被 `SangvisTeam::get_SangvisTeamMaxCost`（`0x28a4a38`，调用
`Data::GetSangvisTeamBasicCost`，`0x28a4acc`）和 `get_SangvisTeamCurrentCost`
（`0x28a53f4`）使用——这是**铁血梯队出击时的资源消耗**，与捕获失败补偿无关。

客户端在 `RequestSangvisGashaDraw::SuccessJsonHandleData` 里**没有**任何失败补偿计算；
它只显示服务端 `prize_info`。因此：

- 四资源补偿的数值**在客户端数据/代码里没有来源**；
- `"10,10,1,1"` 不能作为补偿证据；
- 当前 `SANGVIS_FAIL_RES_DEFAULT = "10,10,1,1"`（`handlers.py:4965`）是纯推断，
  应标注“未定案”。唯一有表依据的是 `trans_num`（每失败一次按该次 5100 条目
  对应 5097 行的值）。

**(c) 补偿消息形状（confirmed）**

失败补偿要出现在结果页，只能作为 `prize_info` 的一个元素，且元素必须含
`real_prize_info`（`0x282a1f8 Contains('real_prize_info')` → `0x282a268 Package::.ctor`）。
当前 `handlers.py:5480-5484` 的形状正确；问题只在数值。

---

## 2. 火神 draw_type=1/2、随机池、消耗/重置

### 2.1 draw_type 1 vs 2（confirmed）

见 §1.2：

- **普通捕获**：`draw_type=1`，`draw_param` = 调用参数（实抓 1 或 2），`if_event` 0/1；
  C# 构造点 `0x320b824/0x320b930`。
- **火神/VIP**：`draw_type=2`，`draw_param=10` **硬编码**，`if_event=1`；
  构造点 `0x294c6d8-0x294c6ec`。
- 火神入口 `SangvisGashaponDrawBoxController::Capture`（`0x3153b94`）：
  `ldr w19,[x19,#0x58]`（滑条数量）→ `CaptureSangvisVip(count)`（`0x3153c20`）。
  `CaptureSangvisVip` 把该数量存到 `+0xa8`（`0x294c590`，`vipCaptureNum/tempVipCapture`），
  但发给服务端的 `draw_param` 仍是 10。**“滑条数量”是否应与 draw_param 一致，未定案**；
  当前服务端把 draw_param 当抽数，会按 10 扣 605。

### 2.2 普通池 vs 火神池（证据 + 推断）

confirmed 的客户端事实：

1. `gasha_area` 是 **3 个** 5100 条目 id（样本 `"5008,3004,3004"`、
   `"1515014,1515012,1515017"`，`server/samples/samples.json`）；
   官方样本的三个区域里**从未出现 BOSS**（`1xxx`）。
2. `gasha_reward` = `gasha_area` ∪ 已抽过的条目（`server/samples/samples.json`
   三行都是这个集合；`_gasha_row` 的注释也复述了同一现象）。
3. `SanvisCaptureNormal` 的 `w2` 参数用于查
   `SanvisCaptureGasha::get_sangvisCantureGashaRewardDic()` 的字典
   （`0x294ffc8`、`0x294ffe4`），也就是目标必须是 `gasha_reward` 里的一项；
   查不到会走 `CommonController::LightMessageTips`（`0x29500a0`）。
4. 普通捕获请求里**没有目标 id**（只有 gasha_id/draw_type/draw_param/if_event），
   所以目标/落点最终由服务端决定，客户端的区域选择只影响表现。
5. 火神请求同样没有目标 id；`author_successr` 对 BOSS 也是 10000。

由 1+2+3 可推出（**inferred，但约束很强**）：

- **电子脉冲（draw_type 0/1）的候选池 = 当前 `gasha_area` 的 3 个条目**
  （非 BOSS，按剩余箱量加权）；否则客户端 `gasha_reward` 解析不到结果。
- **火神（draw_type 2）的候选池 = 整个 `gasha_content`**（含 BOSS），
  10 次抽取，每次按 `author_successr`（全 100%）成功。

当前 `handlers.py:5406-5414` 对**所有** draw_type 都从 `rec["content"]` 全池抽，
普通捕获会抽出 BOSS 或区域外条目，与 §2.2 的客户端约束冲突。建议：

```python
cand = [i for i,n in rec["content"].items()
        if int(n) > 0 and (draw_type == 2 or i in set(rec["area"]))]
```

（是否还应在火神池排除“未选中的 BOSS”，没有证据，保留全池。）

### 2.3 消耗 / 重置（confirmed 请求形状，规则部分 inferred）

- 刷新：`RequestSangvisRefreshGasha::Request`（`0x282c08c`）键 =
  `gasha_id`、`refresh_type`（slot 0x7a5b650）。`refresh_type=0` 只重抽 `gasha_area`；
  `refresh_type=1` 完整重置（箱量/次数/`can_reset`），实现见 `handlers.py:5534`。
- 重置：`RequestSangvisResetGasha::Request`（`0x282c8f4`）只有 `gasha_id`；
  只对 `can_reset=1` 的池生效（`handlers.py:5612`）。
- 5099 `refresh` = 259200 秒（3 天）；样本里 `last_refresh_time` 停在
  1584612416（2020-03-19），说明官方**不会**按周期自动重置，只有玩家点刷新。
- 箱量消耗：成功才减 1，失败不减（服务端当前实现；客户端不本地改 `gasha_content`，
  只重画服务端下发的行）。这是既有口径，未在客户端代码里找到反证 → **inferred**。
- BOSS 抽到后 `can_reset=1`（样本/服务端行；客户端 `ResetGashaData` 读取该字段）。

---

## 3. 5104 `Cmd.StcSangvis_exchange_mall` 列名/顺序与 getMallList/exchangeMall

### 3.1 列名与顺序（confirmed）

`clsfields.py --exact cmd.stcsangvis_exchange_mall`：

```
F: id, cost_item, cost_num, prize_id, quota, start_time, end_time,
   __Hotfix0__Pack, __Hotfix0__UnPack, _c__Hotfix0_ctor
```

运行时解密后的 `_Pack`（VA `0x3e42650`，RT dump）按以下顺序写 ByteBuffer：

```
+0x14 WriteInt      -> id
+0x18 WriteInt      -> cost_item
+0x1c WriteInt      -> cost_num
+0x20 WriteInt      -> prize_id
+0x24 WriteInt      -> quota
+0x28 WriteString   -> start_time
+0x30 WriteString   -> end_time
```

即类型签名 `iiiiiss`，与 `5104.json` 首行
`[1,512,800,4213,1,"2020-03-18 00:00:00","2020-04-16 10:00:00"]` 完全一致。
`start_time/end_time` 是**字符串**，不要下发 epoch。

### 3.2 `Sangvis/getMallList` 响应必须是数组（confirmed，当前实现错误）

`RequestExchangeMallList::SuccessJsonHandleData`（`0x2b156f4`）：

1. `json.IsArray()`（`0x2b15798`）；**非数组直接 `ret`**（`0x2b15f18`）；
2. 新建 `List<SangvisChangeMallData>`；
3. 遍历每个元素，`get_Item("id")`（slot `0x7b19470` = `"id"`）→ `get_Int`
   （`0x2b159f0`）→ `SangvisChangeMallData::Init(id, element)`（`0x2b15a24`）。
4. `Init`（`0x32134e4`）除 `id` 外只再读一个键 **`num`**
   （slot `0x7a06e28` = `"num"`，`0x3213570-0x32135b8`），写到
   `SangvisChangeMallData+0x38`。`get_cycleNum`（`0x32133c8`）的算法是
   `[+0x24] - [+0x38]`（`0x3213484-0x321349c`），即
   **剩余可兑换数 = quota - num** → `num` 应下发**已兑换次数**（服务端 `bought`）。
   其余字段（cost_item/cost_num/prize_id/quota/start/end）由 `Init` 从
   **客户端本地 5104 表**补齐，响应里不需要。

所以：

```json
[{"id": 1, "num": 0}, {"id": 2, "num": 0}, ...]
```

是客户端能接受并正确显示“本期已兑换/上限”的最小形状；当前 `_sangvis_mall_payload`
（`handlers.py:5958`）返回 `{coreAMallList,coreBMallList,mallData,...}` 对象，
客户端 `IsArray()` 为 false → 直接返回，商店列表为空。
`num` 可省略（`Contains` 守卫），但省略后已兑换数显示为 0。

请求体：`RequestExchangeMallList::Request`（`0x2b15580`）在无 Lua 热修时是
空对象/版本串；实抓 `Sangvis/getMallList` 32B 是版本 hash，`json` 解析为 `{}`，
所以服务端应忽略请求体。

### 3.3 `Sangvis/exchangeMall` 请求/响应（confirmed）

请求（`RequestSangvisExchangeMall::Request` `0x2826630`）：

```json
{"mall_id": <int>, "num": <int>}
```

- `mall_id` 写自 `mallGood+0x14`（`0x28266d0`）
- `num` 写自 `mallGood+0x48`（`0x282672c`）

响应（`SuccessJsonHandleData` `0x282689c`）：

- `status`：`get_Int` 必须 == 1（`0x2826988 cmp w0,#1`）。否则弹
  `Data::GetLang(0x186bb)` 的 MessageBox（`0x2826a30-0x2826a5c`）。
- `prize`：若存在，按 `Package` 解析（`0x28269a0` → `Package::.ctor` `0x2826cac`）。
- `sangvis_info`：若存在，按单位行数组解析
  （`0x2826b28 Contains` → `get_Item` → `GameData::GetNewSangvis`）。
- `status==1` 时客户端会本地扣 `mall_id` 对应的 cost（`0x2826ee0 GameData::AddItem`）。
  所以服务端**必须**把 cost 也扣掉，否则客户端和服务端会双扣/脱钩。
- 当前 `handlers.py:6003` 返回 `status` + 多个列表别名，但没有 `prize`/`sangvis_info`；
  扣费在服务端做了，`status=1` 正确，客户端能扣本地 cost，但奖励不显示。
  建议成功路径补 `prize`（Package 形状，含 `item_ids`/`sangvis_list` 等 8 键之一）。

### 3.4 5104 有效行筛选

服务端应只返回 `start_ts <= now <= end_ts` 的 id（`_sangvis_mall_rows` 已有），
客户端不认服务端的时间，只认表里的。`quota` 是每期上限，`bought`/`can_buy`/
`sold_out` 是纯服务端状态，不需要下发（客户端 `Init` 不读这些键）。

---

## 4. `Mission/simulation` 成功响应 schema（RequestSimulationRaid）

### 4.1 请求（confirmed）

`RequsetSimulationRaid::Request`（`0x23839a4`，类名拼写就是 Requset）：

```json
{"m_type": <int>, "m_id": <int>, "count": <int>}
```

slot：`0x7b04c90 = "m_type"`、`0x7a75e98 = "m_id"`、`0x7a9c030 = "count"`。
当前 `handlers.py:13941` 已按这三个键解析，兼容 `mission_id` 无副作用。

### 4.2 响应（confirmed）

`RequsetSimulationRaid::SuccessJsonHandleData`（`0x2383c08`）在 `0x2383cb4`
先 `Package::.ctor`，然后逐个 `Contains` 下列键（全部为**增量/奖励**）：

| 键 | 类型 | 语义（反汇编） |
|---|---|---|
| `mp` | int | `UserInfo.set_mp(get_mp() + value)`，`0x2383d60-0x2383da0` |
| `ammo` | int | 同上，`0x2383e4c-0x2383e8c` |
| `mre` | int | 同上，`0x2383f38-0x2383f78` |
| `part` | int | 同上，`0x2384024-0x2384064` |
| `user_exp` | int | `UserInfo.get_Exp()+value`，`0x2384110-0x2384150` |
| `coin1` | int | `ItemPackage` 增加，`0x2384164-0x2384204` |
| `coin2` | int | `0x238428c-0x238432c` |
| `coin3` | int | `0x23843b4-0x2384454` |
| `item` | object/dict | `{ "<item_id>": count }`，`0x23844dc-0x2384570` |
| `gift_item` | object/dict | `{ "<item_id>": count }`，`0x2384708-0x23847c4` |

- 没有读取 `mission_id`/`m_type`/`count`/`success`/`prize`。
- 空对象 `{}` 不会崩，但**不会显示/增加任何奖励**；由于服务端已经把奖励写进 L1，
  客户端本地不刷新，重登前资源显示会落后。成功时至少要把四资源与
  `item`/`gift_item` 回显成与 L1 增量一致的值。
- `mp/ammo/mre/part/user_exp` 是增量，不是绝对值。
- `coin1/coin2/coin3` 也被当奖励加（ItemPackage），不是资源上限。

### 4.3 当前实现

`handlers.py:13941 mission_simulation` 恒返回 `{}`（`:13967`、`:13981`、`:13984`）。
建议成功路径返回：

```python
return {"mp": ..., "ammo": ..., "mre": ..., "part": ...,
        "user_exp": ...,
        "item": {"<id>": n, ...}}
```

其中数值直接取 `_simulation_grant` 实际发放的包（`pkg`），`item` 由 `pkg["item_ids"]`
转换。`coin1/2/3` 若无法确定对应关系，不要臆造。

---

## 5. `Equip/eatEquip`：food 经验、item50 胶囊、资源消耗、进度公式

### 5.1 食物经验（confirmed，客户端反汇编）

`ResearchEquipmentStrengthenController::CalculateExpFromList`（`0x39944b8`）：

```
total = 0
for food in selected:
    e = GetBasicEquipExpByRarity(food.rank)        # 0x2128060, "basic_equip_exp"
    if food.equip_id == target.equip_id:           # 0x3994644
        e *= Data::GetInt("same_equip_exp_rate")   # 0x3994888, 默认/实际 3
    total += e
    if food.equip_exp >= 1:                        # 0x39946cc, +0x8c
        total += ceil(Data::GetFloat("equipment_strengthen_ratio")  # 0.8
                      * food.equip_exp)            # 0x3994704-0x3994720
total = floor(total * (100 + GetReductionFactorByFunctonSkillID(id)) / 100)
                                                   # 0x3994790-0x39947d0
```

配置实测（`server/data/stc/game_config_info.json`）：

- `basic_equip_exp = 2:50,3:100,4:175,5:300`
- `same_equip_exp_rate = 3`
- `equipment_strengthen_ratio = 0.8`

### 5.2 item 50 胶囊（confirmed）

`OnClickCapsule`（`0x3992594`）：

```
count = clamp(controller[+0x98], 0, UserInfo::get_equipCapsule())   # 0x377efd0
capsule_exp = equip_intensive_exp(100) * count                      # 0x399278c-0x39927a0
capsule_exp = floor(capsule_exp * (100 + reduction)/100)            # 0x39927cc-0x39927f4
controller[+0x7c] = capsule_exp
```

- `UserInfo::get_equipCapsule` 返回 `0x32 = 50`（`0x377f06c`），确认道具 50。
- `equip_intensive_exp = 100`。

### 5.3 总经验与资源成本（confirmed 结构，内部两个字段未命名）

`UpdateResourcePreview`（`0x399175c`）：

```
food_exp    = controller[+0x78] = CalculateExpFromFeedEquipment()
capsule_exp = controller[+0x7c]
total_add   = food_exp + capsule_exp          # 0x3991804, w1
for r in (mp, ammo, mre, part):
    cost[r] = GetResourceCost(target, EquipInfo[+0x108/0x10c/0x110/0x114], total_add)
```

`GetResourceCost`（`0x3994f74`）：

```
base = max(0, min(total_add,
           ceil(GetEquipLevelUpRate(target.rank) * K
                * EquipInfo[+0x118] - EquipInfo[+0x8c])))
cost = ceil(powerup_rate * base)
```

- `GetEquipLevelUpRate`（`0x2128490`）读 `equip_exp_rate = 2:0.8,3:1,4:2,5:4`，
  key 是 **target.rank**。
- `EquipInfo[+0x108..0x114]` = 5038 的 `powerup_mp/ammo/mre/part`
  （行 2 = 0.45/0.15/0.30/0.15；行 1 = 0/0/0/0）。
- `K` 来自 `GameData+0x220` 的一个集合（`0x399503c-0x399509c`），
  `EquipInfo[+0x118]`/`[+0x8c]` 的确切字段名未定位 → 这一段整体标 **inferred**。
  但“每个资源 = ceil(powerup_* × 经验基数)”是 confirmed。

### 5.4 等级与进度显示（confirmed）

`GetLevelToBeAdded`（`0x3994944`）：

```
rest = Equip::GetCurrentLevelExp(target) + added_exp
lv = target.equip_level
while rest >= Equip::CalculateExpToNextLevel(target, lv+1):
    rest -= ...; lv += 1
return lv - target.equip_level
```

- `RefreshLevelAndExpTxt`（`0x3991aa4`）用 `equip_lv_limit`（=10）封顶
  （`0x3991b6c`）。
- `GetEquipExpFillamount`（`0x3998ad8`）：当前级经验 + 本次经验 /
  `CalculateExpToNextLevel(level + gained + 1)`，分别写
  `basicExpBar.fillAmount` 与 `addedExpBar.fillAmount`（`0x3991dc4-0x3991e24`）。
- `textExpUp` = `"+ {0}"`，`textLevelBefore/After` = 当前级 / 当前级+增量。

### 5.5 当前 `handlers.py` 与真实公式的差异（confirmed）

`handlers.py:16581 _equip_strengthen_exp` 当前：

```
basic[star] * equip_exp_rate[star] * (same?3:1) * 0.8
胶囊: + capsules * 100
最后 ceil 一次
```

差异：

1. **不该乘 `equip_exp_rate`**：客户端只在资源成本里按 target.rank 用它，经验不乘。
2. **缺少 `0.8 * food.equip_exp`** 这一项（+0x8c 是食物装备自身的 `equip_exp`）。
3. **缺少 `(100 + reduction)/100` 因子**（食物与胶囊都要乘）。
4. 胶囊经验应先单独 `floor(100*count*reductionFactor)` 再与食物经验相加，
   当前是混在一起一次 `ceil`。
5. `_equip_powerup_cost`（`handlers.py:16556`）用 `ceil(powerup * 100)` 每件累加，
   真实是 `ceil(powerup * base)`，`base` 由 target 等级/经验和总经验共同决定，
   且每个资源单独算；`100` 不是硬编码常量。

建议改 `_equip_strengthen_exp` 和 `_equip_powerup_cost`；响应键
`cost_item50_num`/`equip_add_exp` 已与客户端一致（`0x…` SuccessHandler 读这两个 int），
不用改。

---

## 6. 妖精快速制造与 `Fairy/quickDevelop`

### 6.1 客户端路由表（confirmed）

扫描 `metadata.memfix.dat` 的 stringLiteral 段，`Fairy/` 开头的端点字面量只有：

```
Fairy/teamFairy        Fairy/develop        Fairy/finishDevelop
Fairy/finishAllDevelop Fairy/adjust         Fairy/adjustConfirm
Fairy/changeLock       Fairy/quickUpgrade   Fairy/retireFairy
Fairy/finishUpgrade    Fairy/skillUpgrade   Fairy/changeSkin
Fairy/eatFairy         Fairy/modExpUpdate   Fairy/modUpdate
Fairy/setCollect
```

**没有 `Fairy/quickDevelop`**。`Gun/quickDevelop`、`Equip/quickDevelop` 存在，
但妖精没有。结论：不需要注册 `Fairy/quickDevelop`；这不是缺口。

### 6.2 快速制造参数（confirmed）

`RequestStartFairyDevelop`（字段 `buildSlot, level, count, isQuick`）的 `Request`
（`0x263e378`）写键：

```
build_slot, build_multi, mp, ammo, mre, part,
input_level, build_heavy, build_quick
```

`build_heavy` 在 `0x263e66c-0x263e69c`，`build_quick` 在 `0x263e6b4-0x263e6e8`。

`RequestFairyDevelopFinish::Request`（`0x2b1a42c`）写：

```
{"build_slot": <int>, "if_quick": <int>}
```

`RequestGetAllDevelopFairy::Request`（`0x2e8b464`）写：

```
{"if_quick": <int>}
```

### 6.3 响应键（confirmed）

- `Fairy/develop`：根是数组；元素含 `info`、`fairy_with_user`、
  `special_fairy_quickinput`（`0x263e814` 的 slot：`"info"`、`"fairy_with_user"`、
  `"special_fairy_quickinput"`；`info` 子键 `fairy_with_user_id/fairy_id/quality_lv/
  passive_skill/equip_ids/slot`）。
- `Fairy/finishDevelop`：`fairy_with_user`、`special_fairy_quickinput`
  （`0x2b1a6c4`）。
- `Fairy/finishAllDevelop`：`fairy_with_user_add_list`、`cost_item3_num`
  （`0x2e8b694`）。

当前 `handlers.py:10204/10306/10335` 的响应键与上述一致。

**实现建议**：`build_quick=1` 按 `Fairy/develop` 的 quick 语义立即完成并逐只扣 item 3；
`finishDevelop`/`finishAllDevelop` 按 `if_quick` 扣 item 3。不要再新增路由。

---

## 7. 5005 / 5038 / 5115 的 `obtain_ids` 语义与公式池

### 7.1 列与索引（confirmed）

| 表 | 类 | 关键列（序号） |
|---|---|---|
| 5005 | `Cmd.StcGun` (63 data fields) | id 0, type 9, rank 10, develop_duration 11, **obtain_ids 49** |
| 5038 | `Cmd.StcEquip` (54) | id 0, rank 3, category 4, develop_duration 33, powerup_mp..part 38..41, **obtain_ids 51** |
| 5115 | `Cmd.StcFairy` (44) | id 0, rank 5, skill_id 13, develop_duration 17, **obtain_ids 34** |

5005 的列名由 `Cmd.StcGun` 字段序得到（`_columns.json` 只有 col0..col62，
所以 handler 里 r[49]/r[10]/r[9]/r[11] 是正确的）；5038/5115 由
`_columns.json` + `Cmd.Stc*` 字段序双重确认。

### 7.2 `obtain_ids` 的真实语义（confirmed：不是“池标记”，是“获取途径 id 列表”）

- `Cmd.StcGun` 的字段就叫 `obtain_ids`，`GunInfo::get_listObtain`
  （`0x242c840`）把它交给 Lua 展开成 `Obtain`/`ObtainInfo` 对象。
- 客户端有独立的 `gun_obtain_info` 表 / `5181`（`Cmd.StcGun_obtain`：
  `id, name, if_input, is_fixed_phrases`），其中：
  - `obtain_id=1`：`gun_obtain-10000001`，`goto_page_id=25`
  - `obtain_id=2`：`gun_obtain-10000002`，`goto_page_id=25`
  - `obtain_id=3`：`gun_obtain-10000003`，`if_input=1`
  - `obtain_id=35/39/...`：各种活动/关卡来源，goto 页面各不相同
- 同一字段在三张表里取值域完全不同：
  - 5005：`1,2 / 1,3 / 3 / 35 / 411,3 / 424,3 / 3136 ...`
  - 5038：`3000..3145`（如 `3016`、`3096`、`3,3001,3028`）
  - 5115：`39`、`315,319`、`511,0`、`517,3028` 等
  这证明它是**按物品类别分命名空间的获取途径 id**，不是“普通/重型/特殊”三态标志。

因此 `handlers.py:8444-8450` 把 `obtain_ids` 当池标记（5005 的 1/2/3、
5038 的 `"3"`）在语义上不成立；5005 的 1/2/3 恰好是建造来源（1/2 都跳工厂页 25，
3 是 `if_input=1` 的输入公式），可以用来近似普通/重型/特殊，但 5038 的 `"3"`
并不是“制造池”，5115 的 `39` 也不是池标记。

### 7.3 真正的公式池：5068 `StcRecommended_formula`（confirmed 数据 + 客户端字段）

最直接的证据：**精准装备制造**请求
`RequestEquipProduceDevelop::Request`（`0x2b10700`，对应 `Equip/produceDevelop`）
显式携带 `recommended_formula_id`（slot `0x7b1d138`），另有 `build_slots`、
`if_quick`。也就是说客户端会把 **5068 的行 id** 发给服务端；服务端按该行的
`preview`/`produce_preview` 出货即可。

`port/out/stc/tables2/5068.json`（60 行）：

```
id, develop_type, type, name, en_name, content, background,
mp, ammo, mre, part, type_rarity,
preview, is_produce, produce_mp, produce_ammo, produce_mre, produce_part, produce_preview
```

`develop_type` 分布与内容：

- `1`（6 行）：普通枪械公式，每种枪型一行（type 1..6），资源量小
  （如 130/130/130/30、400/400/100/200、800/800/100/400）。
- `2`（7 行）：重型枪械公式，资源量约为普通 10 倍
  （4000/4000/1000/2000、8000/8000/1000/4000 等），含 SG。
- `3`（20 行）：装备公式，`preview` = `"<装备category>:<id>,<id>..."`，
  `produce_preview` = `"<id>:<weight>,..."`（如 `"1:4,2:4,3:3,4:2"`）。
- `4`（19 行）：装备/特殊装备公式，同上但 `type` 可为 101（全类别）。
- `6`（8 行）：精准装备公式，`preview` 只列少量 id，带稀有度字母。

`content` 对枪是 `"<枪型>:<id>-0,<id>-0,..."`，对装备是纯文本名字
（`recommended_formula-300000xx`，仅显示用）；真正的装备池在
`preview`/`produce_preview`。

`type_rarity` 的字母映射：S/A/B/C/D = rank 5/4/3/2/1
（例：装备 dt=3 行 13 的 `1:A,2:A,...` 与 `preview` 的 id 在 5038 里 rank 一致）。

### 7.4 档位配置（confirmed）

`game_config_info.json`：

```
special_develop_input       = 1:3,20:5,50:10
special_equip_input         = 1:2,20:4,50:6
special_fairy_input         = 1:2,20:4,50:6
special_equip_resource_range= 500,5000
special_fairy_resource_range= 500,5000
special_develop_guarantee   = 10000,3
special_develop_gun         = 100,1
special_fairy_resource_least= 2000,500,2000,1000;500,2000,2000,1000
special_*_quickinput        = 10
```

`devSpInputLevel` 类（fields `level, contract, core`）说明 `input_level`
的 1/20/50 三档对应特殊投入（契约/核心）数量；`special_*_input` 的
“3/5/10、2/4/6”就是这三档的投入数。

### 7.5 当前实现的问题与建议

`handlers.py:8566 _formula_of` + `roll_gun/roll_equip_id/roll_fairy_id`
目前是“obtain 标记 + 自造星级权重”，与 5068 无关。建议：

1. 新增只读加载 `stc("5068")`（或在 `gfserver/tools/` 生成 5068.json）。
2. 用请求的 `input_level`/`build_heavy` 选 `develop_type`：
   - 枪：`build_heavy=1` → 2；否则 1；
   - 装备：`build_heavy=1` → 6（精准）或 3（普通），按客户端 UI 语义定；
   - 妖精：`build_heavy=1` → 重型（5115 rank 下限提高），否则普通。
   （精确的 develop_type 选择分支在客户端 Lua/UI 里，尚未抓到字面量，标 inferred。）
3. 用请求的 `mp/ammo/mre/part` 匹配 5068 行的资源四元组（或按总量落在
   `special_*_resource_range` 的哪一档）；命中行后用它的
   `content`（枪）/`preview`+`produce_preview`（装备）作为候选池。
4. `input_level` 只决定特殊投入档（`special_*_input`），不要用它直接过滤星级。
5. 妖精没有 5068 行；可用 5115 中 `obtain_ids` 含标准制造来源（样本里
   20/54 行是 `39`）的行作为普通池，活动来源（`315/319/511...`）不参与常驻池。

> 注意：`input_level` 在枪请求里叫 `devLevel`（`RequestDevelopGun` 字段
> `slotId, devLevel, type`，JSON 键 `input_level`，`0x2b0ba28`）；
> 妖精请求同时有 `input_level`/`build_heavy`/`build_quick`（§6.2）。
> 枪请求**没有** `build_heavy` 键（`0x2b0b698` 的键表里没有）；
> 单件装备请求也没有（`RequestStartEquipmentDevelop::Request` `0x263d73c`
> 只有 mp/ammo/mre/part/build_slot/input_level）。
> `build_heavy` 只出现在批量装备（`RequestBatchDevelopEquipment`）和妖精请求里。
> 因此**枪的“重型建造”必须由资源总量（5068 dt=2 行的 10× 资源）推断**，
> 不能等客户端发 `build_heavy`；当前 `develop_gun` 读 `build_heavy` 永远为 0。
>
> 普通/单件装备的池同样来自 5068 dt=3/4 的 `preview`+`produce_preview`，
> 但 `RequestStartEquipmentDevelop` 不发 `recommended_formula_id`，只发
> 四资源 + `input_level`；服务端需按资源四元组匹配 5068 行。

---

## 8. 与本轮 `handlers.py` 的逐项接线建议

| 项 | 现有位置 | 建议 |
|---|---|---|
| 捕获概率 | `handlers.py:5105`、`:5385` | draw_type 0/1→daily、2→author；`if_event=1` 走事件券，不要用 604/605 |
| 失败补偿 | `handlers.py:5134` | 删除 `sangvis_cost_res` 四资源（它是梯队出击消耗）；trans_num 保留，50/100 口径写成开关 |
| 火神池 | `handlers.py:5406` | draw_type 0/1 只在 `rec["area"]` 抽；2 在全 `content` 抽；draw_param=10 是客户端硬编码 |
| 5104 | `handlers.py:5958`、`:5986` | `getMallList` 返回 `[{id,num},...]` 数组；`exchangeMall` 成功补 `prize` |
| 模拟 | `handlers.py:13941` | 成功返回 mp/ammo/mre/part/user_exp/item 增量 |
| 装备强化 | `handlers.py:16556`、`:16581` | 按 §5.1/5.2 重写；资源成本按 §5.3（K 未定名前保留开关） |
| 妖精快速 | `handlers.py:10204/10306/10335` | 已正确；不要新增 `Fairy/quickDevelop` |
| 公式池 | `handlers.py:8454`、`:8566`、`:8686`、`:11825`、`:10085` | 接 5068；`obtain_ids` 改回“获取途径”，不要当池标记 |

## 9. 未定案 / 需要实机或更多反汇编

1. `trans_num` 的重复条目 `606:50,606:50` 是 50 还是 100。
2. 四资源失败补偿的真实数值（客户端无来源；只能对官方服抓包或产品口径）。
3. 普通池是否**严格**只取 `gasha_area`；目前是强约束推断，没有服务端样本。
4. 火神池是否包含全部 BOSS、是否排除未选中 BOSS。
5. `CaptureSangvisVip` 的滑条数量与硬编码 `draw_param=10` 的关系。
6. `GetResourceCost` 中 `K`（`GameData+0x220`）与 `EquipInfo+0x118/+0x8c` 的字段名。
7. 5068 的 `develop_type` 与客户端 UI 档位的精确映射（Lua/UI 分支未抓到字面量）。
8. `special_develop_guarantee=10000,3` 的语义（保底次数/资源阈值）未定。
