# 官方客户端工厂逻辑（反汇编取证）

> 数据来源：`arm64-v8a_libil2cpp.so`（官方安卓 APK，与设备上跑的是同一份代码）
> + `metadata.memfix.dat`。工具：`tools/findmethod.py`、`tools/dis_one.py`、
> `tools/lit_slot.py --scan`、`tools/find_bl.py`。
> 索引口径：`findmethod` 输出的 `meta=` 才是 `dis_one`/`lit_slot` 的下标。
> 字符���：`GF_META=memfix` + `python -X utf8`（否则 2048 条坏字面量解析成乱码 / GBK 崩）。

---

## 1. 端点全景（设备 requests.log 实抓计数）

请求文件名 = `<Type>/<Method>`，服务端按同一字符串注册 handler。

| 类 | 端点 | 次数 |
|---|---|---|
| 装备 | `Equip/develop` | 24 |
| | `Equip/developMulti` | 5 |
| | `Equip/quickDevelop` | 23 |
| | `Equip/finishDevelop` | 32 |
| | `Equip/finishAllDevelop` | 13 |
| | `Equip/produceRecover` | 40 |
| | `Equip/developCollectList` | 3 |
| 人形 | `Gun/developGun` | 44 |
| | `Gun/developMultiGun` | 61 |
| | `Gun/quickDevelop` | 46 |
| | `Gun/finishDevelop` | 50 |
| | `Gun/finishAllDevelop` | 5 |
| | `Gun/developCollectList` | 16 |
| | `Gun/developLog` | 6 |
| 妖精 | `Fairy/develop` | 48 |
| | `Fairy/finishDevelop` | 23 |
| | `Fairy/finishAllDevelop` | 3 |

**`Equip/produceDevelop` 不存在**。它既不在日志里，也不在任何客户端请求类里。
2026-11-20 之前服务端新增的 `equip_produce_develop` 处理的是一个客户端永远不发
的端点，属于无效代码。

---

## 2. 制造确认框的 `type`（0..6）

唯一的打开入口：

```
FactoryResourceController::BatchDevelop(int type)   (meta 79019, VA 0x344aeac)
    └── BL 0x2aa60ec  BatchDevelopConfirmBoxController::Init(type, anchor)  (meta 78249)
            str w21 → [this+0x40]        ; type 存进 0x40
            cmp w21,#5 ; b.eq → 否则 str xzr,[this+0x48]
```

`Init` 与 `RequestStartDevelop` 用同一张跳表（base 0x6129000）：

### 2.1 `Init` 的 UI 分叉（跳表 @0x6129c28）

| type | 分支 | 显示 |
|---|---|---|
| 0 | 0x2aa6308 | `objResourceCon`（资源契约行），`w26=[GameData+0xdc]` |
| 1 | 0x2aa6358 | `objEquipCon`（装备制造契约行），`w26=[GameData+0xe0]` |
| 2 | 0x2aa63c4 | `objResourceCore` + `objResourceCon` |
| 3 | 0x2aa6454 | — |
| 4 | 0x2aa673c | 与 `b.hi` 同一落点（默认） |
| 5 | 0x2aa6504 | — |
| 6 | 0x2aa667c | — |

### 2.2 `RequestStartDevelop` 的请求分叉（跳表 @0x6129c84）

| type | 分支 | 构造的 Request 类 |
|---|---|---|
| 0 | 0x2aa9d1c | 读 `[this+0x60]`（wish 标志）：**0 → `RequestBatchDevelopGun`(0x2aaa12c)**，非 0 → `RequestWishGunDevel` |
| 1 | 0x2aa9e58 | **`RequestBatchDevelopEquipment`** |
| 2 | 0x2aa9d1c | 同上（人形批量 / 许愿） |
| 3 | 0x2aa9e58 | **`RequestBatchDevelopEquipment`** |
| 4 | 0x2aa9e58 | **`RequestBatchDevelopEquipment`** |
| 5 | 0x2aa9f58 | `isSpecialFormula` 真 → `RequestEquipSpProduceDevelop`；假 → `RequestEquipProduceDevelop`（0x2aaa234） |
| 6 | 0x2aaa02c | `RequestStartFairyDevelop` |
| >6 | 0x2aa9e58 | 同样落到装备批量 |

**结论**：
- `type=0/2` = **人形**批量（许愿时走 wish）
- `type=1/3/4` = **装备**批量
- `type=5` = 精密/特殊配方装备
- `type=6` = **妖精**

---

## 3. 请求契约

### 3.1 批量制造（装备 / 人形共用一套键）

`RequestBatchDevelopEquipment::Request` (meta 94921) 与
`RequestBatchDevelopGun::Request` (meta 94912) 逐键一致：

```json
{"mp":10,"ammo":10,"mre":10,"part":10,
 "input_level":0,"build_quick":0,"build_multi":2,"build_heavy":0}
```

字段来源（`.ctor` meta 94920 / 94911，逐条对得上）：

| 键 | 来源 | 语义 |
|---|---|---|
| `mp/ammo/mre/part` | `[this+0x38]` 指向的成本对象 | **单件**成本，不乘数量 |
| `input_level` | `[this+0x40]` ← `FactoryResourceController::get_currentLevel()` | 车间等级 / 特殊投入档（1..3） |
| `build_quick` | `[this+0x44]` ← `get_isOpenQuicklyDevelopment()` | 是否用快速制造契约 |
| `build_multi` | `[this+0x48]` ← `BatchSlider` 的值 | **制造件数** |
| `build_heavy` | `[this+0x4c]` ← **`type`**，但经过派生 | 见下 |

`build_heavy` 的派生（`Request` @0x27dbe14）：

```
w8 = [this+0x4c]           ; = type
if (w8 == 3)      Write(build_heavy = 1)     ; 重型
else if (w8 == 1) Write(build_heavy = 0)     ; 普通
else              /* 根本不写这个键 */
```

**`build_heavy` 是布尔，不是 type 原值**：
- `0` = 普通（type==1）
- `1` = 重型（type==3）
- 缺键 = 其它 type（妖精/精密/人形 type0/2 都可能不带）

实抓的 `Equip/developMulti` **全部是 `build_heavy:0`** → 用户点的就是普通装备批量，
数据层面没有「跑去重型」。

### 3.2 单件制造

| 端点 | 请求体（实抓） |
|---|---|
| `Equip/develop` | `{"mp":10,"ammo":10,"mre":10,"part":10,"build_slot":3,"input_level":0}` |
| `Gun/developGun` | `{"mp":30,"ammo":30,"mre":30,"part":30,"build_slot":1,"input_level":0}` |
| `Fairy/develop` | `{"build_slot":2,"build_multi":1,"mp":1500,"ammo":500,"mre":1500,"part":800,"input_level":1,"build_heavy":1,"build_quick":0}` |

注意妖精单件**也带** `build_multi` / `build_heavy` / `build_quick`，
是四条链里唯一一个单件带齐批量字段的。

### 3.3 加速 / 领取

| 端点 | 请求体 |
|---|---|
| `Equip/quickDevelop` | `{"build_slot":5}` |
| `Equip/finishDevelop` | `{"build_slot":5}` |
| `Equip/finishAllDevelop` | `{"is_cost_item3":0\|1}` |
| `Equip/produceRecover` | 加密串（非 JSON） |

---

## 4. 响应契约（客户端 `SuccessJsonHandleData` 读什么）

### 4.1 `RequestBatchDevelopEquipment::SuccessJsonHandleData`（meta 94922）

**双分支，由请求的 `build_quick` 决定：**

- **非快速**（`[this+0x44] != 1`）：dict 根，读 `equip_ids`，长度必须 ≥ `build_multi`
  - 每元素 `{"slot": int, "info": {equip_id, fairy_id, type, passive_skill, quality_lv}}`
  - `info` 五键全部 `get_Int`
  - 短数组 → `get_Item(Int32)` 越界抛异常
- **快速**（`== 1`）：**数组根**，`get_Count` 循环
  - 元素 `Contains("equip_with_user")` → 该键的值喂 `Equip::.ctor(row, 1, 0)` 直接入包
  - 元素缺键 → 跳过（不报错）
  - 元素为 `null` → null 检查抛异常

### 4.2 `RequestGetAllDevelopEquipment::SuccessJsonHandleData`（meta 94925）

```
x20 = json["equip_with_user_add_list"]
x19 = json["fairy_with_user_add_list"]
if (x20.Count == 0 && x19.Count == 0) goto 0x2e8b270   ; 整个跳过
w21 = json["cost_item3_num"].get_Int()
set_quickDevelop(get_quickDevelop() - w21)              ; ← 无条件先扣
for i in 0..x20.Count:
    e = x20.get_Item(i)
    if (!e.Contains("equip_with_user")) continue         ; ← 裸行在这里被丢掉
    Equip::.ctor(e.get_Item("equip_with_user"), 1, 0)
```

**`equip_with_user_add_list` 的每个元素必须是 `{"equip_with_user": <装备全键行>}`。**
给裸装备行 → `Contains` 为假 → 每件都被 `continue` 跳过，而 `cost_item3_num`
已经在循环前扣掉了。

### 4.3 `RequestGetAllDevelopFairy::SuccessJsonHandleData`（meta 95214）

```
for i: e = array[i]
    if (!e.Contains("fairy_id"))          continue
    if (!e.Contains("fairy_with_user_id")) continue
    ... e.get_Item("fairy_id").get_Int()
```

→ **裸行**（扁平字段），不需要包装。

### 4.4 `RequestGetAllDevelopGun::SuccessJsonHandleData`（meta 94916）

```\nfor i: e = array[i]        ; 无 Contains
    Gun::.ctor(...); e.get_Item("gun_id") / get_Item("gun_with_user_id")
```

→ **裸行**（扁平字段）。

### 4.5 `DevelopEquipmentController::RequestFinishDevelopEquipHandle`（meta 78521）

只读 `equip_with_user`（单键，直接喂 `Equip::.ctor`）与可选 `fairy_with_user`
（`Contains` 分叉 + `get_Long`）。**不读 `equip_with_user_add_list`。**

### 4.6 `DevelopEquipmentController::RequestQuickDevelopEquipHandle`（meta 78519）

`CheckONE`（明文 ack，只认 `'1'` / `'[]'`）→ 本地清计时 → 本地
`set_quickDevelop(quick - qi)`（`qi = 槽类型==3 ? game_config_info.special_equip_quickinput : 1`）
→ **无条件** `bl RequestFinishDevelopEquip`。

→ `Equip/quickDevelop` 回明文 `[]` 即可，产物由紧随的 `finishDevelop` 出。

### 4.7 契约总表

| 端点 | 根 | 必读键 | 元素形状 |
|---|---|---|---|
| `Equip/developMulti` (94922) 非快速 | dict | `equip_ids[]` | `{slot, info{5 键}}` |
| `Equip/developMulti` (94922) 快速 | array | — | `{equip_with_user:{...}}` |
| `Equip/finishDevelop` (78521) | dict | `equip_with_user` | 单行（非数组） |
| `Equip/finishAllDevelop` (94925) | dict | `equip_with_user_add_list[]`、`cost_item3_num` | **`{equip_with_user:{...}}`** |
| `Gun/finishAllDevelop` (94916) | dict | `gun_with_user_add_list[]`、`cost_item3_num` | 裸行（`gun_id`/`gun_with_user_id`） |
| `Fairy/finishAllDevelop` (95214) | dict | `fairy_with_user_add_list[]`、`cost_item3_num` | 裸行（`fairy_id`/`fairy_with_user_id`） |
| `Gun/developMultiGun` (94913) 非快速 | dict | `gun_ids[]` | `{id, slot}` |
| `Gun/developMultiGun` (94913) 快速 | dict | `gun_ids[]` | `{id, slot, gun_with_user_add:{gun_with_user_id, gun_id}}`（两个都是**字符串**） |

---

## 5. 槽位语义

- 槽位号 1..`max_equip_build_slot`（装备/妖精共用），人形另有 `max_build_slot`。
- 客户端**不指定**槽位：`RequestBatchDevelopEquipment` 没有 `build_slot` 字段，
  槽号完全由服务端的响应（`equip_ids[i].slot`）告诉客户端。
- 批量制造的数量 `build_multi` 与可用槽位无关；客户端点「开始制造」前
  **不做空槽检查**（`BatchDevelop` 只检查床位/核心/装备表容量）。

⇒ **服务端必须自己挑任意空闲槽，不能因为从 1 开始连续占不到位就拒绝整单。**

---

## 6. 已确认的服务端偏差

### D1. `Equip/finishAllDevelop` 的 add_list 元素少了 `equip_with_user` 包装

`server/handlers.py:18660`
```python
return _equip_result(d, rows or [], cost_item3=paid_total)
```
`rows` 是 `_new_equip_row` 的裸装备行 → 94925 的 `Contains("equip_with_user")`
全部为假 → 装备一件不进包，但 `cost_item3_num` 已扣。

**用户现象**：「点领取全部，打算使用快速制造契约也没有反应」（契约扣了、装备没到）。

### D2. `_multi_slots` 要求「从 start 连续」

`server/handlers.py:11887`
```python
def _multi_slots(d, start, num, max_slot, occupied):
    slots = [start + i for i in range(max(1, int(num or 1)))]
    for s in slots:
        if s < 1 or (max_slot > 0 and s > max_slot) or str(s) in occupied:
            return None
```
`Equip/developMulti` 的 `start = req.get("build_slot") or 1`，而客户端批量请求
**没有 `build_slot`** → `start` 恒 1。槽 1 被占就整单 `slot-range`。

设备 `l1.changes.log:1551` 铁证：
```
2026-11-20 15:11:17 Equip/developMulti start=1 n=1 costs={...} quick=True heavy=0
2026-11-20 15:11:17 Equip/developMulti 未落账 start=1 n=1 原因=slot-range
```

而客户端在 `SuccessJsonHandleData` 里**无条件**按 `build_multi` 扣四资源
（`0x27dc8e8` 起 `msub` → `set_mp`，四资源同款）→ **只扣资源、不出货**。

### D3. `build_heavy` 被当成 type 原值（3/1），实际是布尔（0/1）

`server/handlers.py:18795` 与 `:18814`：
```python
if heavy >= 3: _quest_tick(d, "special_develop_equip", n=num)
qi = ... if heavy == 3 else 1
```
但客户端只可能发 `0` / `1`（或不发）→ `heavy == 3` 永不成立：
- `special_develop_equip` 任务进度永远不加
- 重型批量时客户端按 `special_equip_quickinput`（默认 10）扣契约，
  服务端只扣 1 → 契约数双端漂移

（影响面小于 D1/D2，因为用户实抓全是 `build_heavy:0`。）

### D4. `equip_produce_develop` 是无效代码

`server/handlers.py` 里 `@handler("Equip/produceDevelop")` 处理一个**客户端从不发送**
的端点。真正生效的是 `Equip/developMulti`。上一轮「修批量制造」修在了这里，
所以实机毫无变化。

---

## 7. 尚待取证

- `type=3`（重型）在实机是否可达：客户端 UI 里有「重型制造 LOCKED」字样，
  重型分支的检查（`BatchDevelop` case 3 → `get_currentLevelCostEquipCore`）是否被锁。
- `Equip/developMulti` 非快速分支 `info.type = 1` 的语义（是否参与槽位卡片显示）。
- `Equip/produceRecover` 的加密请求体解码。
