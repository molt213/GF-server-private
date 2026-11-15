# 融合演习 / 电池 / 势能（BP）契约

> 取证轮次：第 9 轮 Phase 0（融合演习 + 电池快修）
> 依据：`server/handlers.py`、`port/out/symmap.tsv`、PC 资源（`assettexttable.ab` / `stc/5000.stc` / `stc/5087.stc`）、`server/data/stc/game_config_info.json`、官方响应样本 `server/samples/samples.json`、`server/logs/crashlog.txt`、运行期解密段 `tools/_seg_*.bin`。
> 本文只定契约，**本文件之外未改任何代码**。
> 每条结论标注 `verified`（本轮亲手复现）或 `unconfirmed`（未能独立闭环）。

---

## 0. 结论速览

| # | 契约项 | 结论 | 状态 |
|---|---|---|---|
| 1 | `GetItemIcon` 的 `reward_type` | `1` → 5000 `StcItem`（`ItemInfo`，显示持有量）；`2` → 5087 `StcGift_item`（`GiftInfo`）；其它值直接跳过 | verified |
| 2 | 正确奖励 id | 突击成长存储碟=`2:400001`；开发培养皿=`1:514`；初级训练密钥=`1:515`；高级训练密钥=`1:516` | verified |
| 3 | 势能字段 | `free=GetItem(603)`、`charge=GetItem(10603)`、`total=free+charge`；无 `sangvisBpFree`/`sangvisBpCharge` 两个 JSON 存储键 | verified |
| 4a | `duplicateBattlefinish` 读取路径 | 3 个 int 按序传 `ShowSimulationSettlement`；`RecoverBPFromRequestJson` 被调用；无 recover 键时用 `[GameData+0xB8+0xAA8]+0x64` 扣 `sangvisBpTotal` | verified |
| 4b | `get_reward_type/get_reward_id/get_reward_num` 键名 | `keyscan 144219` 与本轮 `keyscan.load().cell2str` 直接解析 0x7A1BA30/0x79D1998/0x79952E8 均得到这三个名字（键名 verified）；三参语义/顺序按 PLAN_9 推定为 type/id/num（语义 unconfirmed，见 §8-6） | verified（键名） |
| 4c | `surpluseBattleNum` 作为响应键 | `keyscan 144219` 输出无此键，`cell2str(0x7B405F0)=None`；0x2169608 不读名为 `surpluseBattleNum` 的 JSON 键 | verified（不是响应键） |
| 4d | `[GameData+0xB8+0xAA8]+0x64` 扣减来源 | 客户端无 recover 键时从该字段扣 `sangvisBpTotal`，但该字段/对象的来源（行数据、Lua 热修或其它端点）未定位 | unconfirmed |
| 5 | `build_coin_flag` | 客户端按 **int** 缓存到 `Data+0xB8` 并当作“本时段剩余电池数”显示；应回 `_bc_collectible()` 的整数，不是 1/0 | verified |
| 6 | 三卡 / 二选一 / 幂等 | 三行 `challenge_type=1/2/3` 分别对应三张卡；第 3 行 `award_item` 两个条目即二选一；选择只写本地 `+0x98`，奖励应在结算按“北京日+challenge_type”只发一次 | verified（UI/请求路径）；发放时点见 §6.4 的定案建议 |

---

## 0.1 本轮复核回应（2026-10-28）

| 争议 | 复核结论 | 处理 |
|---|---|---|
| 文档称“评审的 keyscan 144219 也解析不出键名” | **不成立，已改正**。本轮执行 `python tools/keyscan.py 144219` 输出 0x21696E8/0x2169728/0x2169768 的 KEY 分别为 `get_reward_type`/`get_reward_id`/`get_reward_num`；`GF_META=final` 同输出；`keyscan.load().cell2str` 直接解析 0x7A1BA30/0x79D1998/0x79952E8 也分别得到这三个字符串。 | 速览改为 4b：这三个键名 verified；仅 `+0xAA8+0x64` 来源仍 unconfirmed |
| 文档把 `surpluseBattleNum` 当 `duplicateBattlefinish` 响应键（§4.2/§6.4） | **不成立，已改正**。0x2169608 只读 3 个键；`keyscan 144219` 无 `surpluseBattleNum`；扣减量来自 `[GameData+0xB8+0xAA8]+0x64`，不是响应键。 | §4.2 删除该响应键；§6.4/§7 改为“先定位 +0xAA8+0x64 来源，或依赖 recover 键跳过扣减” |
| `recover_bp_and_item603` 键名 | 评审材料已独立复现；`keyscan.load().cell2str(0x7B2E728)` 也返回同名；本方法 0x2125F08 的 Contains/IsInt/非 0 行为已复现 | 保留 verified |
| 其余 6 条（INDEX_SKIN / DAILY / ASSET_DIFF） | 不属于 FUSION_BATTERY_CONTRACT 范围 | 本文件未改 |

---

## 1. Q1：`GetItemIcon(0x250DBD4)` 的 `reward_type` 映射与当前 `award_item` 错误

### 1.1 反汇编（`port/out/arm64-v8a_libil2cpp.so`，VA 0x250DBD4，size 0xB14）

关键指令（完整反汇编见 `/tmp/getitemicon.txt`，本轮生成）：

```
0x250de04  mov  w8, #0x3a                 ; ':'
0x250de08  strh w8, [x25, #0x20]
0x250de24  bl   System.String::Split      ; 按 ':' 拆每一条 award_item
0x250de50  ldr  x0, [x25, #0x20]
0x250de58  bl   System.Int32::Parse       ; field[0] = reward_type
0x250de5c  cmp  w0, #1
0x250de60  b.eq 0x250df24                 ; reward_type == 1
0x250de64  cmp  w0, #2
0x250de68  b.ne 0x250e538                 ; 其它值：跳过（不建图标）
```

- **`reward_type == 1`（0x250DF24 起）**
  - 从 `GameData` 单例（静态槽 `0x7abc918`）取 `[GameData+0xB8]`，再取该表容器的字段 `+0`（`Cmd.CmdDef.stcItemList`，即 5000）；
  - 用 `reward_id` 查行；
  - 走 `CommonIconControllerBuilder::SetItem`（0x2D6629C）+ `SetItemNum`（0x2D68010）；
  - 显示名称用 `ItemInfo::get_name`（0x5D46ADC）；持有量用 `GameData::GetItem(ItemInfo)`（0x211FC30，ItemInfo 重载）后写入数量文本（0x250E0C8、0x250E0D8-0x250E108）。
- **`reward_type == 2`（0x250DE6C 起）**
  - 同样取 `[GameData+0xB8]`，但取字段 `+0x368`（`Cmd.CmdDef.stcGift_itemList`，即 5087）；
  - 用 `reward_id` 查行，构造 gift 图标；
  - 走 `CommonIconControllerBuilder::SetGiftInfo`（0x2D671E4）；
  - 名称/描述用 `GiftInfo::get_name`（0x274F1F4）/`GiftInfo::get_description`（0x274F45C）。

`Cmd.CmdDef` 字段表（`tools/clsfields.py --exact cmd.cmddef`）同时含 `stcItemList` 与 `stcGift_itemList`；`Cmd.StcItem` 的列是 `item_name/introduction/upper_limit/...`（= 5000 列），`Cmd.StcGift_item` 的列是 `name/exp/description/bonus_description/...`（= 5087 列）。因此映射是：

**`1` = 5000 道具表，`2` = 5087 礼物表，无第三种取值。**

> 旁证：`SangvisDuplicateData::get_ListAwardItem`（0x270F564）只按 `','` 拆 `award_item`；`GetItemIcon` 再按 `':'` 拆成 `type:id:num`。所以 `award_item` 必须是 `"type:id:num,type:id:num,..."` 字符串；`crashlog.txt:12482-12484` 的 `InvalidCastException: Instance of JsonData doesn't hold a string` 就是旧版把 `award_item` 以 JSON 数组下发、`.ctor` 逐键 `get_String` 失败；随后 `GameData` 列表为空，`crashlog.txt:12508-12509` 的 `UpdateDataBySangvisSim`/`InitFromSangvisSim` NRE 只是后果。当前 `_sangvis_str_row`（`handlers.py:8944-8946`）已把所有字段转字符串，格式约束成立。

### 1.2 当前 `award_item` 实测

直接调用当前实现（只读，不写盘）：

```text
$ cd gfserver/server && python -c "import handlers; [print(t, handlers._sangvis_duplicate_row(t)['award_item']) for t in (1,2,3)]"
[battle] restored state: mission=11913 turn=1 ap=2 spots=0
1 2:44:10,2:200001:4,2:9:2
2 2:44:20,2:200001:12,2:9:4
3 2:44:40,2:200001:32,2:9:8
```

对应源码：`handlers.py:8899-8930`（`SANGVIS_DUPLICATE_ROWS` 全部 `reward_type: 2`）、`handlers.py:8956-8960`（拼字符串）。

### 1.3 为什么错

用 PC 原表直接解析（见 §2 的解析方法与命令）核对：

| id | 5000.stc | 5087.stc | 当前 `2:id` 的结果 |
|---|---|---|---|
| 44 | `Voucher` / `item-10000044` / 校准点券 | **不存在** | 查 5087 返回 null → 图标/名称/持有量全空（实机“道具1 / 当前持有 --”） |
| 200001 | `profileFrame_sr_gun` / 名片框 | `gift_item-10200001` / `battle_report` / 作战报告书 / exp=3000 | 类型 2 **正确**（这个 id 恰好两表都有，5087 是礼物） |
| 9 | `Capsule` / 快速修复胶囊 | `gift_item-10000009` / `gift_bundle_halloween_G11` / G11 万圣节礼包 | 图一第三卡显示成 G11 礼包（与 PLAN_9 §1.1 的实机观察一致） |

结论：

- **`2:44` 是类型 + id 双错**：44 只在 5000，且语义是校准点券，应写成 `1:44:<num>`（但 44 本身不是本活动要发的奖励，见 §2）。
- **`2:200001` 类型正确**（5087 礼物、作战报告书）。
- **`2:9` 类型/语义都不对**：初版想发“快速修复胶囊 9”，但 9 在 5087 是 G11 万圣节礼包；若真要发胶囊，必须 `1:9`。
- 三行全用 `2:` 的总体写法必须拆成“按 id 实际所在表选 type”，不能按行统一。

---

## 2. Q2：正确奖励 id 与数量证据

### 2.1 语言包的真实位置（先纠正一个前提）

`resourceavglanguage.ab` **不含 item 名**。本轮实测：

- 该 bundle 共 5 个 TextAsset，全是 `Language_AVG_CN/HK/KR/US/JP`（剧情 AVG 文本），例如 CN 的首行是 `10087|<color=...>少女前线...`；
- 对该 bundle 原始字节扫描 `item-10000`、`gift_item-`、`item-`、`SangvisExp` 全部返回 `-1`。

真正的物品/礼物中文映射在 PC 的 **`assettexttable.ab`**（`.../Res/Pc/Gd7ekPvGeJrhlxCZ8tAEi1mkU3HvXXYSqBa4ejHu6AyVdf4afwfW1qvrjCa8s3Tassettexttable.ab`）里：

- 177 个 TextAsset，其中 `item`（246224 B）与 `gift_item`（149879 B）是逐键文本；
- `item` 中：
  - `item-10000514,开发培养皿`
  - `item-10000515,初级训练密钥`
  - `item-10000516,高级训练密钥`
  - `item-10000603,模拟作战基础势能`
  - `item-10010603,模拟作战超导势能`
- `gift_item` 中：
  - `gift_item-10400001,突击成长存储碟`
  - `gift_item-20400001,融合势力单位可获得经验值`
  - `gift_item-50400001,仅供融合势力人形使用的学习磁盘，...`

复现命令（UnityPy，逐个 bundle 载入，内存 < 50 MB）：

```python
import UnityPy
env = UnityPy.load(r"D:\steam\steamapps\common\GIRLS' FRONTLINE\GrilsFrontLine_Data\StreamingAssets\Res\Pc\Gd7ekPvGeJrhlxCZ8tAEi1mkU3HvXXYSqBa4ejHu6AyVdf4afwfW1qvrjCa8s3Tassettexttable.ab")
for o in env.objects:
    if o.type.name == "TextAsset":
        d = o.read()
        if d.m_Name in ("item", "gift_item"):
            print(d.m_Name, "item-10000514" in d.m_Script, "gift_item-10400001" in d.m_Script)
# item True ...; gift_item False True
```

### 2.2 PC `5000.stc` / `5087.stc` 直读

本轮用 `stc_table_extract.py` 记录的容器格式直接解析 PC 文件（`[u16 表号][u32 size-6][u32 行数][u8 列数][列类型×N][目录][行数据]`；类型 0x05=int、0x0B=string；字符串 `[enc u8][len u16][utf8]`）：

```text
5000.stc: 3314 行, 16 列, types=iissssiissiissii, 解析结束 0x61306 == 文件大小
5087.stc:  937 行, 19 列, types=isiiiiiissssiiissii, 解析结束 0x2AF1F == 文件大小
```

`5000.stc` 关键行：

```text
514  [514, 1, '1', 'sangvis_advance_item', 'item-10000514', 'item-20000514', 1, 17, '', '', 0, 0, '20,19,22', 'item-30000514', 0, 2]
515  [515, 1, '1', 'sangvis_skill_coin1',   'item-10000515', 'item-20000515', 1, 18, '', '', 0, 0, '20,19,22', 'item-30000515', 0, 2]
516  [516, 1, '1', 'sangvis_skill_coin2',   'item-10000516', 'item-20000516', 1, 19, '', '', 0, 0, '20,19,22', 'item-30000516', 0, 2]
603  [603, 1, '1', 'sangvis_material1_coin1', 'item-10000603', 'item-20000603', 1, 0, '', '', 0, 1, '', 'item-30000603', 0, 0]
10603[10603,1,'1','sangvis_material1_coin2','item-10010603','item-20010603',1,0,'','',0,1,'1','item-30010603',0,0]
44   [44, 1, '13', 'Voucher', 'item-10000044', 'item-20000044', 1, 10, '', '', 0, 0, '13,5', 'item-30000044', 0, 2]
9    [9, 1, '9', 'Capsule', 'item-10000009', 'item-20000009', 1, 2, '', '', 0, 0, '25,6', 'item-30000009', 0, 2]
```

`5000.stc` 中 **没有 400001**（`idx.get(400001) is None`）。

`5087.stc` 关键行：

```text
400001 [400001, 'gift_item-10400001', 4, 6, 0, 0, 0, 0, 'SangvisExp_RapidGrowthDisk',
        'gift_item-20400001', 'gift_item-30400001', 'gift_item-50400001',
        0, 3000, 0, '19,20,22', 'gift_item-40400001', 1005, 2]
200001 [200001, 'gift_item-10200001', 3, ... 'battle_report', ..., exp=3000, ...]
9      [9, 'gift_item-10000009', 2, ... 'gift_bundle_halloween_G11', ...]
603    [603, 'gift_item-10000603', 2, ... 'gift_bundle_wedding_stenmkii', ...]
44     None
```

`5087.stc` **没有 44**；603 在 5087 是**婚纱 Sten 礼包**，绝不能把 BP 的 `1:603` 写成 `2:603`。

### 2.3 类型归属的第三方证据（官方样本）

`server/samples/samples.json`（官方 `Index/index`、`Mall/staticTables`）中：

- `item_with_user_info` 同时存在 `514 / 515 / 516 / 603 / 10603`；
- `gift_with_user_info` 存在 `400001`（例如 `gift_with_user_info[39].item_id == "400001"`）；
- `Mall/staticTables/mall_list/785.item_ids == "506-100,515-700,516-300"`（515/516 走 `item_ids`）；
- `Mall/staticTables/mall_list/1112.gift == "400001-100"`（400001 走 `gift`）；
- `5079` 表同样把 514/515/516 放 `item_ids` 列，把 400001 放 `gift` 列（如 5079 行 40343：`item_ids="514-40"`、`gift="200001-50,400001-50"`）。

因此最终类型/id：

| 奖励名 | 来源表 | id | 正确写法 | 依据 |
|---|---|---|---|---|
| 突击成长存储碟 | 5087 `StcGift_item`（type=4，item_access 19,20,22，exp=3000） | 400001 | `2:400001:<num>` | PC `gift_item-10400001` 文本 + 5087 行 + 官方 `gift_with_user_info` |
| 开发培养皿 | 5000 `StcItem`（code `sangvis_advance_item`） | 514 | `1:514:<num>` | PC `item-10000514` 文本 + 5000 行 + 官方 `item_with_user_info` |
| 初级训练密钥 | 5000 `StcItem`（code `sangvis_skill_coin1`） | 515 | `1:515:<num>` | PC `item-10000515` 文本 + 5000 行 + 官方样本/5079 `item_ids` |
| 高级训练密钥 | 5000 `StcItem`（code `sangvis_skill_coin2`） | 516 | `1:516:<num>` | PC `item-10000516` 文本 + 5000 行 + 官方样本/5079 `item_ids` |

### 2.4 数量证据（重要限制）

PLAN_9 §1.1（`docs/PLAN_9.md:24`）与 §6.1（`:225`）给出的 PC 截图口径是：

- 突击成长存储碟 ×10；
- 开发培养皿 ×6；
- 初级训练密钥（两种各 70）。

本轮对“数量”的独立复核结果：

- `port/out/stc/tables2` 全部 253 个表里**没有** `sangvis_duplicate` 奖励表（`_index.json`/`_columns.json` 也无此名；5016 只有 `duplicate_type` 与 `costbp`）；
- `5079` 中没有与“400001+514+515/516”同行的 10/6/70 组合（最接近的行是 `514-150,515-150,400001-200` 等，属其他礼包）；
- 官方样本 `samples.json` 没有 `Sangvis/duplicateIndex` 的 `sangvis_duplicate_info`（样本里只有 `user_record.sangvis_duplicate_award_k="3,0"`）；
- 因此 **id 与类型是 verified，数量 10/6/70 是 PLAN 提供的 PC 截图口径，未被表/抓包独立复核 → unconfirmed**。实施时必须把数量做成常量并在验收时以 PC 截图逐卡对照，不能声称“表里查到的”。

---

## 3. Q3：`sangvisBpFree/Charge/Total` 的底层字段与恢复公式

### 3.1 三个 getter 的真实实现（运行期解密段）

VA 0x3780334 在磁盘 `.so` 中是密文；本轮从 `tools/_seg_6.bin`（该文件覆盖 VA 0x3000000-0x3800000，偏移 = VA-0x3000000）反汇编得到有效代码：

**`get_sangvisBpFree`（0x3780334）**
```
0x3780334  ... 
0x37803ac  adrp x8,#0x7abc000
0x37803b0  ldr  x8,[x8,#0x918]      ; GameData 单例
0x37803b4  ldr  w19,[x19,#0xa0]     ; UserInfo.sangvisBpCode
0x37803d0  ...
0x37803d4  mov  w0,w19
0x37803e0  b    GameData::GetItem   ; 0x211F0B0（int id 重载）
```
即 **free = 道具 `sangvisBpCode` 的持有数**。

**`get_sangvisBpCharge`（0x37804B0）**
```
0x378052c  ldr  x8,[x8,#0x918]
0x3780530  ldr  w19,[x19,#0xa0]     ; sangvisBpCode
0x3780550  mov  w8,#0x2710          ; 10000
0x3780554  add  w0,w19,w8
0x378055c  b    GameData::GetItem   ; charge = GetItem(sangvisBpCode + 10000)
```

**`get_sangvisBpTotal`（0x3780634）**
```
0x37806b0  bl UserInfo::get_sangvisBpCharge
0x37806b8  bl UserInfo::get_sangvisBpFree
0x37806c4  add w0,w0,w20            ; total = free + charge
```

**`set_sangvisBpFree`（0x37803E4）** = `GameData::SetItem(sangvisBpCode, v)`
**`set_sangvisBpCharge`（0x3780564）** = `GameData::SetItem(sangvisBpCode + 10000, v)`
**`set_sangvisBpTotal`（0x37806D0）**：
```
charge' = Mathf.Min(v, get_sangvisBpCharge())
set_sangvisBpCharge(charge')
free'   = Mathf.Max(0, get_sangvisBpFree() + v - get_sangvisBpTotal())
set_sangvisBpFree(free')
```
即设置 total 时：**降低 total 先从 charge（10603）扣，扣完再扣 free（603）；提高 total 则 charge 不变、增量全部加到 free（603）**。这与“免费优先”的直觉相反，但对账必须按客户端语义。

### 3.2 `sangvisBpCode` 的默认值 = 603

`UserInfo::.ctor`（0x377D2E4，来自 `_seg_6.bin`）：

```
0x377d374  mov  w8, #0x25b           ; 603
0x377d378  mov  w9, #2
0x377d380  str  w8, [x20, #0xa0]     ; this.sangvisBpCode = 603（默认，且全 ctor 仅此一处写 +0xA0）
0x377d384  str  w9, [x20, #0xe8]
```

所以 **客户端根本不需要服务端下发 `sangvisBpFree`/`sangvisBpCharge` 两个 int**：
- `free` 恒等于玩家背包里 **603** 的数量；
- `charge` 恒等于玩家背包里 **10603** 的数量；
- 顶栏显示的是 `total = number(603) + number(10603)`。

PC `5000.stc` 与 PC `item` 文本对这两个 id 的语义一致：

- 603 = `sangvis_material1_coin1` / **模拟作战基础势能**（描述：“消耗基础势能可以参与融合演习…”）；
- 10603 = `sangvis_material1_coin2` / **模拟作战超导势能**（商城购买）。

官方样本 `Index/index` 的 `item_with_user_info` 也正好给出：

```json
{"item_id":"603","number":"0","last_recover_time":"1641365937"}
{"item_id":"10603","number":"80","last_recover_time":"0"}
```

即 basic/paid 势能都按**普通道具行**存，且 603 带 `last_recover_time`（时间恢复模型）。

### 3.3 上限与恢复：`RecoverBPFromRequestJson` 与静态常量

`UserInfo::.cctor`（0x3783974，`_seg_6.bin`）把静态结构初始化为：

```
w10 = 6
w11 = 0x1c20 (7200)
str w10, [x9]        ; +0 = 6
str w11, [x9, #4]    ; +4 = 7200
str w10, [x8, #8]    ; +8 = 6
```

`GameData::RecoverBPFromRequestJson`（0x2125F08）的逻辑（磁盘代码可直接反汇编）：

```
if (!json.Contains("recover_bp_and_item603")) return false;
if (!json["recover_bp_and_item603"].IsInt) return false;
if (json["recover_bp_and_item603"].Int == 0) return false;
UserInfo.set_bpFree(6);            // 静态结构 +0 = 6
UserInfo.set_sangvisBpFree(6);     // 静态结构 +8 = 6 → GameData::SetItem(603, 6)
return true;
```

要点：

1. `recover_bp_and_item603` **必须是 JSON int 且非 0**；字符串 `"1"` 会因 `IsInt == false` 被忽略。
2. 它是**触发器，不是“加多少”**：值本身不参与加算，客户端固定把普通 BP 和 603 补到 **6**。
3. `set_bpFree(6)` 在 `6 >= 静态 +0 (6)` 时会同时把 `UserInfo.lastBpRecoverTime`（+0x144）写成当前时间（0x377E59C-0x377E5D0），即重置普通 BP 恢复计时。
4. `set_sangvisBpFree(6)` 只写 603 的持有数；603 行的 `last_recover_time` 由服务端/`item_with_user_info` 维护。

**推荐服务端恢复公式**（与现有 `settle_impulse` 同构，`handlers.py:13172-13197`）：

```
period = 7200          # 来自 UserInfo::.cctor 静态 +4；是否专属于 603 尚属推断
cap    = 6             # 来自 UserInfo::.cctor 静态 +0/+8；RecoverBP 实测写 6
base   = item603.last_recover_time
cur    = item603.number
if base <= 0:   last_recover_time = now; add = 0
else:
    periods = (now - base) // period
    add     = min(periods, max(0, cap - cur))
    number += add
    last_recover_time = base + periods * period
```

- `period=7200 / cap=6` 的数值来自 cctor（verified）；“7200 就是 603 的恢复周期”是**推断**（unconfirmed），实施前应用 `GF_CLIENT_NOW` 实机看一次顶栏倒计时验证。
- 官方样本 603 的 `last_recover_time=1641365937` 证明“每道具时间戳恢复”这一模型（verified）。

### 3.4 `recover_bp_and_item603` 与 `item 603` 的用法/冲突

- 使命：在**需要把 BP 补满**的响应里带 `recover_bp_and_item603: 1`，客户端就会：
  - 普通 BP `bpFree = 6`；
  - 603 持有数 = 6（免费融合势能回满）；
  - 跳过 BP 扣减分支（`[GameData+0xB8+0xAA8]+0x64`，见 §4）。
- 服务端必须同步把 603 写成 6，否则客户端本地显示 6、下次登录又回落到真实背包值，顶栏跳变。
- **冲突点（必须在实施前决策）**：`603` 在现有服务端还被当作模拟作战票：
  - `handlers.py:17290` `SIMULATION_TICKET_SANGVIS = 603`；
  - `handlers.py:17490-17501` 每日把 535/603 补到 `SIMULATION_DAILY_TICKETS = 12`；
  - 客户端融合 BP 的免费上限是 **6**（cctor），`recover_bp_and_item603` 也写 6。
  两套系统共用 603 时，“补到 12”会让融合顶栏显示 12、回收时又被压到 6。契约建议：**603 以融合 BP 的 6 为上限**，模拟作战若确实需要 603，必须改为同一 cap=6，或改用独立道具；在定案前不要把 603 的每日补充逻辑与融合结算并行上线。

---

## 4. Q4：`duplicateBattlefinish` 必须补的键

### 4.1 客户端读取路径（`GF.Battle.BattleController::RequestSangvisSimBattleFinishHandle`，0x2169608，size 0x25C；`_seg_0.bin`）

```
0x21696d4  adrp x8,#0x7a1b000
0x21696dc  ldr  x1,[x8,#0xa30]           ; keyscan: 'get_reward_type'
0x21696e8  LitJson.JsonData::get_Item     ; KEY get_reward_type
0x2169700  LitJson.JsonData::get_Int      ; int #1
0x2169704  mov  w21, w0
0x2169714  adrp x8,#0x79d1000
0x2169724  ldr  x1,[x8,#0x998]           ; keyscan: 'get_reward_id'
0x2169740  LitJson.JsonData::get_Int      ; int #2（get_reward_id）
0x2169744  mov  w22, w0
0x2169754  adrp x8,#0x7995000
0x2169764  ldr  x1,[x8,#0x2e8]           ; keyscan: 'get_reward_num'
0x2169780  LitJson.JsonData::get_Int      ; int #3（get_reward_num）
0x2169784  mov  w23, w0
...
0x21697b4  bl   GameData::RecoverBPFromRequestJson
0x21697b8  tbnz w0,#0, 0x2169834        ; 有 recover 键 → 跳过硬扣
0x21697d8  ldr  x8,[x0,#0xb8]
0x21697dc  ldr  x20,[x8,#0x398]         ; UserInfo
0x21697f4  bl   UserInfo::get_sangvisBpTotal
0x2169804  ldr  x25,[x8,#0xaa8]
0x2169814  ldr  w25,[x25,#0x64]         ; 扣减量（不是 JSON 键 surpluseBattleNum；字段/对象来源未定位）
0x2169824  sub  w1,w24,w25
0x2169830  bl   UserInfo::set_sangvisBpTotal
0x2169834  bl   BattleController::UninitSkillAndUI
0x216983c  mov  x0,x19
0x2169840  mov  w1,w21
0x2169844  mov  w2,w22
0x2169848  mov  w3,w23
0x2169860  b    BattleController::ShowSimulationSettlement
```

`ShowSimulationSettlement(this, w1, w2, w3)`（0x2169864）开头把 `w1/w2/w3` 分别存到 `w23/w22/w21` 并传给结算 UI；这三个 int 就是结算弹窗的 `type/id/num`。

另外，`RequestSangvisDuplicateBattleFinish::SuccessJsonHandleData`（0x2825948）在无 Lua 热修时也**无条件**调用 `GameData::RecoverBPFromRequestJson(jsonData)`（0x28259EC），所以 `recover_bp_and_item603` 对两条路径都生效。

### 4.2 必需键与推荐值

> **状态**：`get_reward_type/get_reward_id/get_reward_num` 三个**键名**已验证（`keyscan 144219` 输出 + `keyscan.load().cell2str` 直接解析 0x7A1BA30/0x79D1998/0x79952E8）；`recover_bp_and_item603` 已验证（评审材料 + `cell2str(0x7B2E728)`）；`surpluseBattleNum` **不是本方法的响应键**（`cell2str(0x7B405F0)=None`，keyscan 144219 输出无此键，verified）；无 recover 键时的 `[GameData+0xB8+0xAA8]+0x64` 来源 unconfirmed。

下表只列客户端实际读取的键：

| 键 | JSON 类型 | 客户端用途 | 推荐值 |
|---|---|---|---|
| `get_reward_type` | int | `ShowSimulationSettlement` 第 1 参；按 §1 的 1/2 映射显示奖励图标 | 本次实际发放奖励的 `reward_type`（1 或 2） |
| `get_reward_id` | int | 第 2 参；奖励 id | 本次实际发放奖励的 id（如 400001/514/515/516） |
| `get_reward_num` | int | 第 3 参；奖励数量 | 本次实际发放数量 |
| `recover_bp_and_item603` | int | 非 0 → `bpFree=6` 且 `item603=6`，并**跳过** BP 扣减 | 仅当服务端确实把 603 补到 6 时发 `1`；平时省略或发 `0` |

**关于 BP 扣减（重要纠正）**：客户端无 recover 键时的扣减量来自 `[GameData+0xB8+0xAA8]+0x64`（0x2169804/0x2169814），**不是** JSON 键 `surpluseBattleNum`。`surpluseBattleNum` 字面量在元数据里存在，但 `keyscan 144219` 证明 0x2169608 不读它；把它放进 `duplicateBattlefinish` 响应**不会**改变客户端扣减量。正确做法：
1. 先用运行时 dump/实抓定位 `+0xAA8` 对应对象与 `+0x64` 字段的来源，并在服务端/行数据里设置它；或
2. 短期无法定位时，用 `recover_bp_and_item603: 1` 让客户端跳过扣减（同时服务端把 603 补 6），但这不是“按本场消耗扣 BP”的完整实现；或
3. 接受顶栏不按本场扣（需实机确认可接受性）。

当前 `duplicateBattlefinish`（`handlers.py:9023-9083`）只回 `duplicateIndex` 同形 + `_simulation_response`（`mp/ammo/mre/part/user_exp/coin1..3/item/gift_item`），**上表 4 个键一个都没有**；`handlers.py:18095` 也明确写着“`recover_bp_and_item603` 子键名未定案 → 不发”。这就是结算无奖励显示、顶栏势能不刷新、且不会按本场消耗扣 BP 的原因（`surpluseBattleNum` 不是缺的响应键）。

### 4.3 幂等与响应一致性

- 结算发奖按 **北京日 + challenge_type** 幂等（现有 `handlers.py:9051-9055` 的 `sangvis_duplicate_battle_claimed` 键 `day|ctype` 方向正确）。
- 重放（HTTP 超时重发/截包重放）必须回**完全相同的 4 个键与数值**，同时 BP 状态不变；不能二次入账、不能再次扣 BP。
- 败局（`if_win=0`/缺键）不发奖：`get_reward_type/id/num` 建议回 `0/0/0`，`recover_bp_and_item603` 不发；BP 扣减按 §4.2 的 `+0xAA8+0x64` 来源处理（不是 `surpluseBattleNum` 响应键）。
- 请求体：`RequestSangvisDuplicateBattleFinish::Request`（0x28257D4）**没有任何 JsonWriter 写 body 的代码**，只创建连接；`challenge_type/if_win` 只可能来自 Lua 热修。服务端不能假设 body 一定有这两个键：建议以 `duplicateAward` 记录的最后选择作为兜底，`if_win` 缺省仍按 0（不把败局当胜局发）。

---

## 5. Q5：`build_coin_flag` 的客户端读取方式与正确口径

### 5.1 客户端把它当 int 缓存在 `Data+0xB8`

**`RequestHomeData::SuccessJsonHandleData`（0x2E9BDE8）**
```
0x2e9ccfc  ldr  x1,[x19]              ; Contains(槽 0x7A30FE0；键名按 PLAN_9 §1.2 与现有字段为 build_coin_flag)
0x2e9cd00  LitJson.JsonData::Contains
0x2e9cd38  LitJson.JsonData::get_Int
0x2e9cd3c  mov  w1,wzr
0x2e9cd44  Mathf::Max                 ; 负数归 0
0x2e9cd48  ldr  x8,[x28]              ; Data 单例
0x2e9cd6c  ldr  x8,[x8,#0xb8]
0x2e9cd74  str  w21,[x8,#0xb8]        ; Data+0xB8 = build_coin_flag（int）
0x2e9cd78  Data::CurrentGetBuildCoinPeriodId
0x2e9cdac  str  x21,[x8,#0xb0]        ; Data+0xB0 = 本时段 id
```

**`RequestSelfDormInfo::SuccessJsonHandleData`（0x28310D8）** 同一模式：
```
0x2831184  get_Int
0x2831194  Mathf::Max
0x28311cc  str w20,[Data+0xB8]        ; 注意：这里也是 int
0x2831204  str x20,[Data+0xB0]
```

**`Data::GetCurrentPeriodBatteryRemain`（0x21BE2EC）**
```
0x21be380  ldr  w9,[Data+0xB8]        ; 读 int
0x21be384  tbnz w9,#0x1f, ...         ; <0 → 跳过比较
0x21be3a0  Data::CurrentGetBuildCoinPeriodId
0x21be3b4  String::op_Inequality(periodId, Data+0xB0)
0x21be3e4  str  w10,[Data+0xB8]       ; 换时段且不相等 → 写 -1
0x21be40c  ldr  w0,[Data+0xB8]        ; 返回该 int
```

**`Data::CanGetBuildCoinNow`（0x21BDF5C）**
```
0x21be088  ldr  w8,[Data+0xB8]
0x21be08c  cmp  w8,#0
0x21be090  cset w8, gt               ; 红点/可领取 = 剩余数 > 0
```

结论：
- `build_coin_flag` 不是布尔，客户端把它的**数值**写进 `Data.currentBatteryRemain`，侧边栏/宿舍按钮显示这个数字；
- 同一个 int 还参与 `CanGetBuildCoinNow` 的 `>0` 判定；
- 回 `1` 会把显示上限钉在 1；回 `0` 则不显示/不亮红点；
- 换电池时段时客户端自己把 `+0xB8` 置 `-1`，无需服务端参与。

### 5.2 正确口径 = `_bc_collectible` 的整数

现有服务端定义（`handlers.py:609-621`）：

```python
def _bc_collectible(d, room):
    have = _item_num(d, 506)
    return max(0, min(_bc_amount(d, room), BUILD_COIN_MAX - have))
```

其中：
- `_bc_amount`（`handlers.py:590-606`）按 `dorm_build_coin[room].accrued/ts` 与家具速率、容器上限（`80 × maxdorm`）算出**容器余量**；
- `BUILD_COIN_MAX = 9999`（`handlers.py:344`，`game_config build_coin_max=9999` 是道具 506 的总持有上限）；
- 道具 506 满仓时，容器里的电池收不走，`_bc_collectible` 返回 0。

当前实现：
- `Friend/dormInfo`（`handlers.py:985`）：`1 if _bc_collectible(...) > 0 else 0`
- `Index/home`（`handlers.py:3425-3426`）：`1 if _bc_collectible(d, _dorm_current_room(d)) > 0 else 0`

**契约要求**：两处都直接回整数

```python
"build_coin_flag": _bc_collectible(d, room)
# Index/home:
"build_coin_flag": _bc_collectible(d, _dorm_current_room(d))
```

边界：
- 可领取时段、当前房间、道具 506 满仓三个条件都要通过 `_bc_collectible` 体现；
- 无参 `Friend/dormInfo` 只按请求/默认房间（`handlers.py:963-975`），不得把“最后访问房间”覆盖回 1；
- `current_build_coin`（`handlers.py:986`）当前回 `_bc_amount`（容器余量，未钳 506 上限）。PLAN_9 §6.2 要求“`current_build_coin/remain_coin` 同口径”，建议显示值也用 `_bc_collectible`，否则满仓时顶部数字仍显示 800/1000、但 flag=0，界面自相矛盾。`Dorm/get_build_coin`（`handlers.py:1087-1136`）按 `paid = max(0, min(got, 9999-have))` 实收、`remain_coin = got - paid` 回容器余量；这与 `_bc_collectible` 同钳位、同余量语义，保持现状即可，不要强行回 0。

---

## 6. Q6：三卡固定奖励 / 二选一 / 每日幂等的正确行为

### 6.1 三张卡对应 `listSangvisDuplicateData` 的三行

`MissionSelectionSangvisSimDungeonsController::GetRewardItemIcon`（0x250D124）：
```
0x250d1dc  get_rewardItemNode1
0x250d210  GetItemIcon(this, node1, 1, textNum1, txtUpgradeMatItemName)
0x250d218  get_rewardItemNode2
0x250d248  GetItemIcon(this, node2, 2, textNum2, txtUpQualityItemName)
0x250d270  get_rewardItemNode3
0x250d298  GetItemIcon(this, node3, 3, textNum3, null)
0x250d29c  get_rewardItemNode4
0x250d2d0  GetItemIcon(this, node4, 3, textNum4, null)
```

`GetItemIcon` 的 `w2`（第 3 参）是 **challenge_type（1/2/3）**，不是卡片序号：
```
0x250dcd8  adrp x8,#0x7adb000
0x250dcfc  ...
0x250dd00  bl   SangvisDuplicateData::get_ListAwardItem
0x250dce0  sub  w1,w21,#1            ; listSangvisDuplicateData[(ctype-1)]
0x250dcec  bl   0x581FE58            ; List<SangvisDuplicateData>.get_Item
0x250dd04  bl   0x270F564            ; get_ListAwardItem
```
（`GameData+0xB8+0xAA0` = `listSangvisDuplicateData`；`GameData+0xB8+0xD8` = `currentSangvisDuplicateData`，见 `InitType3UI` 的 `ldr w1,[x20,#0x98]`。）

所以：
- 卡 1 = `challenge_type=1` 行的 `award_item`；
- 卡 2 = `challenge_type=2` 行的 `award_item`；
- 卡 3/4 = `challenge_type=3` 行的 `award_item`（`rewardItemNode3/4` 是二选一的两个槽）。

### 6.2 二选一的客户端流程

`InitType3UI`（0x250D2E4）：
```
0x250d34c  mov w1,#3
0x250d354  bl  GetAwardCount(3)       ; 取 listSangvisDuplicateData[2].ListAwardItem.Count
0x250d358  cmp w0,#2
0x250d35c  b.ge 0x250d588            ; >=2 → 显示两个选择按钮
...
0x250d5c0  ldr w1,[currentRow,#0x98]  ; 当前已选 key
0x250d5d4  b   ChooseType3Award
```
`GetAwardCount`（0x250D5E8）在行缺失时兜底返回 2（`0x250d6e8 mov w0,#2`）。

`OnSkillMatChoose`（0x250ECBC）：
```
0x250ed64  ldr w8,[currentRow,#0x98]
0x250ed68  cmp w8,w20                 ; w20 = 点击的 option index (0/1)
0x250ed6c  b.ne 0x250ed80             ; 与已选相同 → 直接返回，不发请求
0x250ed80  ...
0x250ed90  mov w1,#3                  ; challenge_type 硬编码 3
0x250ed94  mov w2,w20                 ; award_item_key = 0/1
0x250eda0  RequestChooseSangvisDuplicateAward::.ctor
```

`RequestChooseSangvisDuplicateAward::.ctor`（0x27E95BC）把 `w1→this+0x38`、`w2→this+0x3c`；`Request`（0x27E965C）把 `+0x38`/`+0x3c` 写成两个 JSON 字段（即 `challenge_type`、`award_item_key`）。

`SuccessHandleData`（0x27E9874）成功后：
```
0x27e995c  ldr w19,[x19,#0x3c]        ; award_item_key
0x27e9960  ldr x20,[GameData+0xb8+0xd8] ; currentSangvisDuplicateData
0x27e9970  str w19,[x20,#0x98]        ; 把选中 key 写到当前行 +0x98
```
**只写本地选中态，不改背包。**

因此：
- `challenge_type=3` 时，`award_item_key` 是 **0 基索引**（0/1）；
- 服务端 `duplicateAward` 当前 `items[int(key)]`（`handlers.py:8964-8969`）索引方式正确；
- 但当前幂等键 `day|ctype|key`（`handlers.py:8996`）会让玩家在 0/1 之间切换时**两个选项都领一次**，必须改成 `day|ctype`。

### 6.3 推荐的三行配置

按 §2 的 id/类型，以及“卡 1/2 固定、卡 3 二选一”：

| `challenge_type` | `award_item` | 含义 |
|---|---|---|
| 1 | `2:400001:10` | 突击成长存储碟 ×10（固定） |
| 2 | `1:514:6` | 开发培养皿 ×6（固定） |
| 3 | `1:515:70,1:516:70` | 初级训练密钥 ×70 / 高级训练密钥 ×70（二选一） |

说明：
- `award_item` 必须仍是 `_sangvis_str_row` 生成的字符串（`handlers.py:8956-8960`），不能改成 JSON 数组；
- `item_cost` 保持 `"0:0"` 两段式（`SangvisDuplicateData..ctor` 按 `':'` Split 后两次 `Int32.Parse`，单段会 `FormatException`）；
- 数量 10/6/70 来自 PLAN 的 PC 截图，表侧不可复核（§2.4）；“第 1/2/3 张卡分别对应 ctype 1/2/3”按 PLAN 列举顺序与 `GetRewardItemIcon` 的 node1/2/3 顺序推定，实机若卡片顺序不同以截图为准调整。

### 6.4 发放时点与每日幂等（定案建议）

客户端证据：
- `duplicateAward` 的 ack 是明文 `[]`（`gfserver.py:240-242` 的 `PLAIN_ACK_ROUTES`），`SuccessHandleData` 只写 `+0x98`；
- `duplicateBattlefinish` 才是带 `get_reward_type/id/num`、`recover_bp_and_item603` 的结算响应，且客户端会走 `ShowSimulationSettlement`；**`surpluseBattleNum` 不是该响应键**（扣减量来自 `[GameData+0xB8+0xAA8]+0x64`）。

因此推荐把“选择”和“发放”分开：

1. **选择**（`Sangvis/duplicateAward`）
   - 只记录 `sangvis_duplicate_select = {day, challenge_type, award_item_key}`；
   - 同一北京日、同一 `challenge_type` 可改选（覆盖），不再发奖；
   - 响应恒 `[]`；
   - 幂等键 `day|challenge_type`，不要带 `key`。
2. **结算**（`Sangvis/duplicateBattlefinish`）
   - 读取本场 `challenge_type`（body 有则用，无则用 `duplicateAward` 记录的最后选择）；
   - 取该行 `award_item[selected_key]`（ctype 1/2 固定 key=0；ctype 3 用 0/1）；
   - 发放一次，并回 `get_reward_type/id/num` = 该条目的 type/id/num；
   - 幂等键 `day|challenge_type`（现有 `battle_claimed` 已接近），重放返回同一 4 键且不再入账；
   - BP：服务端对 603/10603 按 §3 语义扣减；客户端顶栏扣减量来自 `[GameData+0xB8+0xAA8]+0x64`（来源未定位），**不要**用响应键 `surpluseBattleNum` 冒充；短期可用 `recover_bp_and_item603=1`（同时把 603 设为 6）让客户端跳过扣减，或先定位 `+0xAA8+0x64` 来源再实现完整扣减。
3. **旧行为**（当前 `duplicateAward` 立即 `_grant_package` + `duplicateBattlefinish` 另发 44/四资源）**不能同时保留**：前者客户端不解析 ack、背包不刷新；后者与 `get_reward_*` 会重复。契约要求二选一，建议选“结算发奖”。

每日幂等的验收用例：
- 同一天同一 `challenge_type` 重放 `duplicateBattlefinish` 2 次 → `item/gift` 只入账 1 次，第二次响应字节级同形；
- 同一天 ctype3 先选 0 再选 1 再结算 → 只发最后一次选择（或第一次，取决于产品口径；契约建议“结算时取最后一次选择”），不能两项都发；
- 跨北京日（`GF_CLIENT_NOW` 推到次日）→ 可再发一次；
- 败局/缺 `if_win` → 不发奖、不累计 win_counter、不扣点数；BP 扣减按实际消耗单独判定。

---

## 7. 实施清单（契约，不含代码改动）

1. `SANGVIS_DUPLICATE_ROWS`（`handlers.py:8899-8930`）三行改为：
   - ctype1 `[{reward_type:2, reward_id:400001, reward_num:10}]`
   - ctype2 `[{reward_type:1, reward_id:514, reward_num:6}]`
   - ctype3 `[{reward_type:1, reward_id:515, reward_num:70}, {reward_type:1, reward_id:516, reward_num:70}]`
2. `duplicateAward`（`handlers.py:8973-9020`）：
   - 幂等键改 `day|challenge_type`；只记录选择，不发 `_grant_package`（推荐）；
   - 校验 key 对 ctype 1/2 仅允许 0，ctype 3 允许 0/1；
   - 明文 `[]` 不变。
3. `duplicateBattlefinish`（`handlers.py:9023-9083`）：
   - 发奖改用所选 `award_item` 条目，回 `get_reward_type/id/num`（int；键名已由 `keyscan 144219` 验证）；
   - **不要**回 `surpluseBattleNum`（0x2169608 不读该 JSON 键）；先定位 `[GameData+0xB8+0xAA8]+0x64` 的对象/字段来源，或短期用 recover 键跳过扣减；
   - 仅在补满时回 `recover_bp_and_item603: 1`（int），并把 603 写 6；
   - 幂等键 `day|challenge_type`；败局回 0/0/0 且不发奖；
   - 保留 `sangvis_duplicate_info` 同形与标准增量键。
4. BP 数据层：
   - 以 `item 603`/`10603` 为唯一存储；不要新增 `sangvisBpFree/Charge` 字段；
   - 登录/主页结算按 §3.3 的 per-item 公式补 603（cap 6，period 7200 待实机确认）；
   - 解决 603 与 `SIMULATION_TICKET_SANGVIS` 的 cap 冲突（6 vs 12）。
5. 电池：
   - `Friend/dormInfo`（`handlers.py:985`）、`Index/home`（`handlers.py:3425-3426`）改回 `_bc_collectible(...)` 整数；
   - `current_build_coin`/`remain_coin` 与收取结果同口径（建议 `_bc_collectible`）。
6. 验收：
   - 三卡图标/名称/当前持有（ctype1 存储碟、ctype2 培养皿、ctype3 两个训练密钥）；
   - 顶栏势能 = 603 + 10603；打一场扣 costbp、重放不重复扣；`recover_bp_and_item603=1` 后回 6；
   - 电池侧边栏显示真实剩余量（不是 1/空），满仓 506 时 flag=0，换时段后客户端自行归 -1/重新计数。

---

## 8. 未定案 / 阻塞

1. **数量 10/6/70**：仅 PLAN_9 的 PC 截图口径，PC/Android 表与官方样本均无 duplicate 奖励数量；`unconfirmed`。
2. **`recover_bp_and_item603` 的触发时机**：客户端逻辑已定（非 0 → 补到 6），但“官方在什么响应里发它”没有抓包证据；建议只在服务端确实补满时发。
3. **7200 秒是否专属于 603**：`UserInfo::.cctor` 静态 +4=7200 已证，603 的周期绑定未证；`unconfirmed`。
4. **`surpluseBattleNum` 不是 `duplicateBattlefinish` 响应键**：`keyscan 144219` 输出无此键，`cell2str(0x7B405F0)=None`；客户端无 recover 键时的扣减量来自 `[GameData+0xB8+0xAA8]+0x64`。该字段/对象的来源（行数据、Lua 热修还是其它端点）未定位，需运行时 dump/实抓；不要把 `surpluseBattleNum` 塞进响应当修复。
5. **costbp → challenge_type 映射**：5016 的 `duplicate_type=1/2/3` 行（1101-1103/1201-1203/1301-1303）`costbp=1/2/3`，但客户端按哪个 sub/任务结算未定；实施前需用 `sangvis_duplicate_info_id` 或实抓请求闭环。
6. **`get_reward_type/id/num` 的语义（键名已 verified，语义 unconfirmed）**：三个键名已由 `keyscan 144219` + `cell2str(0x7A1BA30/0x79D1998/0x79952E8)` 验证；客户端按 3 个 int 顺序传给 `ShowSimulationSettlement`。但“这三参是‘选择奖励’还是‘战斗掉落’、顺序是否严格 type/id/num”未被抓包闭环；契约按“本次实际发放奖励”定义，实施前应用实抓响应确认。
7. **`duplicateAward` 是“选择即发”还是“结算发”**：客户端行为支持“只记录选择”，当前服务端是“选择即发 + 结算再发”；契约建议改成“结算发”，但需产品确认。

---

## 9. 证据与复现命令

| 证据 | 命令/位置 | 结果 |
|---|---|---|
| `GetItemIcon` 反汇编 | Python+capstone 读 `port/out/arm64-v8a_libil2cpp.so` VA 0x250DBD4, size 0xB14 | `/tmp/getitemicon.txt`；0x250DE04/0x250DE58/0x250DF24/0x250DE6C |
| 当前三行奖励 | `cd gfserver/server && python -c "import handlers; ..."` | `2:44:10,...` / `2:44:20,...` / `2:44:40,...` |
| PC 5000/5087 直读 | Python 按 `stc_table_extract.py` 容器格式解析 Steam `stc/5000.stc`、`stc/5087.stc` | 5000 3314 行、5087 937 行；44 只在 5000、400001 只在 5087 |
| PC 文本 | UnityPy 载入 `assettexttable.ab`，读 `item`/`gift_item` TextAsset | `item-10000514,开发培养皿` 等；`gift_item-10400001,突击成长存储碟` |
| 官方样本 | `server/samples/samples.json` `Index/index`/`Mall/staticTables` | 603/10603/514/515/516 在 `item_with_user_info`；400001 在 `gift_with_user_info` |
| BP getters | `_seg_6.bin`（base 0x3000000）VA 0x3780334/0x37804B0/0x3780634/0x37803E4/0x3780564/0x37806D0 | free=GetItem(603)、charge=GetItem(10603)、total=sum |
| BP 常量 | `_seg_6.bin` VA 0x3783974（`UserInfo::.cctor`） | 写 6 / 0x1C20 / 6 |
| recover 键 | 磁盘 `.so` VA 0x2125F08（`RecoverBPFromRequestJson`）；`find_callers.py 0x2125f08` | 4 个调用点，含 `RequestSangvisSimBattleFinishHandle` |
| 结算 3 int | `_seg_0.bin` VA 0x2169608 | 0x21696EC/0x2169740/0x2169780 `get_Int` → `ShowSimulationSettlement`；键名见下一行 |
| 键名解析 | `cd gfserver && python tools/keyscan.py 144219`（memfix 与 `GF_META=final` 同输出）；`keyscan.load().cell2str(0x7A1BA30/0x79D1998/0x79952E8)` | 0x21696E8/0x2169728/0x2169768 = `get_reward_type`/`get_reward_id`/`get_reward_num`；cell2str 同名；`cell2str(0x7B2E728)='recover_bp_and_item603'`；`cell2str(0x7B405F0)=None`（无 `surpluseBattleNum` 键） |
| `surpluseBattleNum` 非响应键 | 同上 keyscan 输出 + 0x2169608 反汇编 | 0x2169608 只读 3 个键；扣减量来自 `[GameData+0xB8+0xAA8]+0x64`，不是 JSON 键 |
| 二选一请求 | 磁盘 `.so` VA 0x250ED80/0x27E95BC/0x27E965C/0x27E9874 | `challenge_type=3`、key=0/1、写 currentRow+0x98 |
| 电池 int 缓存 | 磁盘 `.so` VA 0x2E9BDE8/0x28310D8/0x21BE2EC/0x21BDF5C | `str w?,[Data+0xB8]`；`GetCurrentPeriodBatteryRemain` 返回它 |
| 旧格式崩溃 | `server/logs/crashlog.txt:12482-12484`、`:12508-12509` | `InvalidCastException` → `UpdateDataBySangvisSim` NRE |
| 现有电池口径 | `handlers.py:609-621`、`:985`、`:3425-3426` | `_bc_collectible` + 1/0 包装 |
| 现有 BP/模拟票 | `handlers.py:17290`、`:17490-17501` | 603 被当模拟票补到 12（冲突） |

> 本轮未启动服务端、未动 adb、未改任何源码；上述代码/表/样本均为本机只读取证。
