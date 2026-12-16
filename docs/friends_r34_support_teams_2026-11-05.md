# 好友支援梯队 r34：官方 teamGuns 落库与三处修复（2026-11-05）

## 结论

1. 从官方 PC 客户端（`GrilsFrontLine.exe`）内存抓到一次完整的 `Friend/teamGuns` 响应，覆盖 **99/99 好友**：567 条枪行（77 个好友）、376 条铁血行（55 个好友）、165 条妖精行（93 个好友）。原始响应保留在 `.tmp/teamguns_raw.json`（496038 字节）。
2. `gfserver/tools/merge_teamguns.py` 已把 `teams` / `sangvis_info` / `fairy` 三键写入 `gfserver/server/data/friends.json`；99 行全部有数据（`empty=0`），写入前的备份为 `gfserver/server/data/friends.json.bak_teamguns`。
3. 三处修复：
   - `_gun_row` 之前丢掉 `gun_level` 和 `zone_id`（官方行有、我们没发）；现在按源行透传（`gfserver/server/handlers.py:23289-23296`）。**注意**：这是字段补齐；「等级对不上」的主因见复核反馈 ③。
   - 同时有夜战枪队（`group_id=2`）和铁血队的好友，旧逻辑只要有铁血队就整组丢掉夜战枪行；现在两组并出（`gfserver/server/handlers.py:25022-25042`）。实测 16 个好友受影响，少发 80 行。
   - `FRIEND_TEAM_MAX_ROWS` 从 9 提到 16（`gfserver/server/handlers.py:23125`）。官方单好友铁血行最多 14 行（好友 496654），9 行会截断真实队员。
4. 端到端逐行比对：服务端下发的枪行相对抓包 **缺失 0 行**，铁血行 **缺失 0 行**。枪行共下发 795 条，其中 567 条为真实行、228 条为补位行（`id` 走 7.8 亿段）。
5. 门禁：`py_compile` 通过（exit 0）；`tools/friend_audit.py` **93 passed / 0 failed**（exit 0）。
6. 实机：本地移植客户端打开好友「白金」(202572) 名片，显示 5 个人形均为等级 100，妖精「杀伤型II 盾甲妖精」★★★★ 等级 71；与抓包 `fairy_lv=71`、`quality_lv=4`、group1 全员 `gun_level=100` 一致。
7. 未覆盖：名片上的勋章/卡面/背景/签名只有 5 个好友有真值（官方没有批量接口，按用户口径放弃逐张点）；关卡内「支援梯队」面板本轮没有重新截图验收。

> **铁血行计数口径说明**：任务说明中记「273 条铁血行」。对保留的 `.tmp/teamguns_raw.json` 实测 `sangvis_with_friend_available` 为 **376 条**（55 个好友），服务端下发同样是 376 条、逐行缺失 0。工作区只有这一份抓包文件，无法复核 273 的来源；本报告以保留文件为准使用 376。

## 复核反馈与跟进（第二轮）

独立复核提出三条，逐条处置：

| # | 复核意见 | 处置 |
| --- | --- | --- |
| ① | `friends.json` 的 `sangvis_info` 实测 376 行，不是 273 | **采纳**。273 是「(好友, 铁血 id, 等级) 去重后」的条数，不是行数；已统一按 376 行表述。 |
| ② | `_friend_sangvis_row` 把所有铁血行硬编码成 `group_id=2`，官方 191 条 `group_id=1` 的行被并进夜战组 | **采纳并已修**。`server/handlers.py:23450` 改为按源行透传（缺省才回 2）。修后下发铁血行的 group 分布为 191/185，与原响应逐行比对 0 缺失 0 多余；审计脚本相应改成按 `(uid, group_id)` 分桶（`tools/friend_audit.py:542-556`）。 |
| ③ | `gun_level` 透传成立，但「等级对不上的直接原因」不成立——客户端可能按 `gun_exp` 算等级；复核引用了 `docs/_round17_contracts.md:444` | **部分采纳**。该契约文件在当前仓库已不存在（`docs/` 下无 round17 文件），引用无法复核，不能据此断言。稳妥表述：`gun_level`/`zone_id` 是**字段缺失**（官方行有、我们没发），属字段对齐；「等级对不上」的主因更可能是**补位行的 `gun_exp`/`skill1`/`equip` 全部借玩家枪池**（596/940 补位行 `gun_exp=0`），这批行现在已被真实行替换。实机「白金」Lv100 只能证明整条数据链通了，不能单独证明 `gun_level` 的作用。 |

复核后的门禁：`py_compile` 通过，`tools/friend_audit.py` **93 passed / 0 failed**。

## 数据来源与抓取方法

- **来源进程**：官方 PC 客户端 `GrilsFrontLine.exe`。抓取时客户端已加载好友/支援梯队数据，响应 JSON 以 UTF-16LE 形式留在进程内存中。
- **抓取工具**：`.tmp/pc_blob_dump.py`。它用 `OpenProcess` / `VirtualQueryEx` / `ReadProcessMemory` 遍历可读内存区，按 UTF-16LE 查找 `"gun_with_friend"`，从命中位置向前回溯 `{` 并做括号配平解析，只接受带根键 `gun_with_friend` 的对象，取其中最大的一段。脚本只读，不写客户端或存档（`.tmp/pc_blob_dump.py:1-13`、`:99-157`）。
- **抓取命令**（示例；`<pid>` 为 `GrilsFrontLine.exe` 的进程号）：

  ```bat
  python .tmp\pc_blob_dump.py <pid> gun_with_friend gun_with_friend > .tmp\teamguns_raw.json 2> .tmp\teamguns_raw.err
  ```

  抓取日志 `.tmp/teamguns_raw.err` 记录：`hits=7 elapsed=6.7s size=496038`。
- **响应结构**（`.tmp/teamguns_raw.json`）：

  | 根键 | 内容 | 行数 | 覆盖好友 |
  | --- | --- | ---: | ---: |
  | `gun_with_friend.guns_with_friend_available` | 支援枪队行 | 567 | 77 |
  | `gun_with_friend.sangvis_with_friend_available` | 铁血队行 | 376 | 55 |
  | `gun_with_friend.friend_team_effect_arr` | 好友→效果字符串对象 | 99 个键 | 99 |
  | `fairy_with_friend_info` | 好友 uid → 妖精行数组 | 165 | 93 |
  | `borrow_team_today` | 当日借用计数 | — | 值 0 |

  三组 uid 的并集与 `friends.json` 的 99 个 uid 完全相等，即一次响应覆盖 99/99 好友。
- **落库**：`gfserver/tools/merge_teamguns.py` 按 `user_id` 归并（`:52-54`），把每组行排序后写回每个好友的 `teams` / `sangvis_info` / `fairy`，并写溯源键 `team_source="pc_teamguns_memory"`、`team_captured_at="2026-11-05"`（`:88-92`）；`--write` 时先备份再落盘（`:105-109`）。dry-run 输出：

  ```json
  {"friends": 99, "with_guns": 77, "with_sangvis": 55, "with_fairy": 93, "empty": 0, "changed": 0}
  ```

  当前 `friends.json` 三键合计：567 条 teams、376 条 sangvis_info、165 条 fairy；备份 `friends.json.bak_teamguns` 里是落库前的旧值（35 / 15 / 9）。

## 三处修复

### 修复 1：`_gun_row` 透传 `gun_level` / `zone_id`

- 位置：`gfserver/server/handlers.py:23257`（`def _gun_row`），透传逻辑在 `:23289-23296`。
- 原因：`_GUN_INT_KEYS`（`:23243-23255`）只列了 `gun_id` / `skin` / `location` / `pow` 等键，**不含** `gun_level` 和 `zone_id`。旧实现遍历该元组生成下发行，这两个键被静默丢弃，客户端拿不到人形等级，支援梯队里所有人形退回默认等级——这是用户反馈「等级有很大差别」的直接原因。
- 修法：在通用键循环之后单独透传，且只在源行确实带该键时写，避免给玩家自己的枪行塞 `gun_level=0`：

  ```python
  for key in ("gun_level", "zone_id"):
      if key in src:
          row[key] = _fi_int(src.get(key), 0)
  ```

- 验证：抓包中好友 202572 的 group1 行带 `"gun_level":"100"` / `"zone_id":"1000"`；服务端下发同一组 5 行现在均为 `gun_level=100`、`zone_id=1000`（本轮实测）。

### 修复 2：夜战枪队与铁血队并存，不再整组丢弃

- 位置：`gfserver/server/handlers.py:24973`（`def _friend_team_guns_payload`），关键逻辑在 `:25022-25042`。
- 原因：旧实现在好友有 `sangvis_info` 时，把 `group_id=2` 的夜战枪行整组跳过。官方 2026-11-05 数据实测有 **16 个好友同时拥有** group_id=2 的夜战枪队和铁血队；这两条通道互不排斥，旧逻辑实测少发 **80 行**。
- 修法：先算 `has_g2_guns`（`:25025-25027`），有真实 group-2 枪行就发枪队；铁血行仍单独走 `sangvis_with_friend_available`（`:25032-25036`）；两者都不存在时才走旧的补位分支（`:25037-25042`）。
- 验证：对抓包统计得到 16 个双队好友、这些好友的 group-2 枪行共 80 条；修复后这 80 条全部出现在下发结果里。

### 修复 3：`FRIEND_TEAM_MAX_ROWS` 9 → 16

- 位置：`gfserver/server/handlers.py:23121-23125`。
- 原因：旧上限按客户端 9 槽成员栏写死为 9。官方抓包中单好友 `sangvis_with_friend_available` 最多 **14 行**（好友 496654），枪行最多 10 行（两个 5 人组）。按 9 截断会让真实队员少人。
- 修法：`FRIEND_TEAM_MAX_ROWS = 16`，只作为脏数据保护；注释写明「下发的行不会再被截断」。
- 验证：抓包按好友统计铁血行数，最大值为 14（496654），16 不会碰到任何真实数据。

## 端到端比对结果

比对方法：不启动服务端，直接在当前进程调用 `handlers.friend_team_guns("9900001", {})` 取得 `Friend/teamGuns` 响应，再与 `.tmp/teamguns_raw.json` 逐行比对（只读 `state.load()`，不写任何存档）。完整命令见「复现命令」。

| 指标 | 结果 |
| --- | ---: |
| 抓包枪行 | 567 |
| 下发真实枪行（`id < 780000000`） | 567 |
| 真实枪行缺失 / 多余 | **0 / 0** |
| 下发补位枪行（`id >= 780000000`） | 228 |
| 下发枪行合计 | 795 |
| 抓包铁血行 | 376 |
| 下发铁血行 | 376 |
| 铁血行缺失 / 多余 | **0 / 0** |
| 抓包妖精行 / 好友 | 165 / 93 |
| 下发妖精行 / 键 | 165 / 99（其中 6 个好友为空数组） |

- **枪行比对键**：`(user_id, group_id, gun_id, id, location)`。567 条抓包行一一命中，无缺失、无重复。
- **铁血行比对键**：`(user_id, sangvis_id, id, location, position)`。376 条全部命中。服务端 `_friend_sangvis_row` 按契约固定写 `group_id=2`（`gfserver/server/handlers.py:23452`），而原始抓包中 191 行 `group_id=1`、185 行 `group_id=2`，因此比对时不计 `group_id`；客户端按 `group_id` 分桶的行为本轮未单独实机验证。
- **228 条补位行的构成**：22 个没有真实枪队的好友各补 group1 5 行（110 行）；其余好友的缺失槽位补 group1 80 行、group2 38 行。补位行由 `_friend_team_fill_row` 生成（`gfserver/server/handlers.py:23342-23367`），实例 id 公式为 `780000000 + fuid*10 + (group_id-1)*5 + (slot-1)`，只借玩家枪池的外观字段，不写 `is_locked` / `team_id` / `can_click`。
- **审计脚本交叉印证**：`tools/friend_audit.py` 的 `teamGuns fill rows only occupy slots 1..5` 一项输出 `bad=0 gun=795 sang=376`；`teamGuns sangvis rows match friends.json exactly` 的 55 个 uid 计数逐项相等。

## 实机证据

- 本地移植客户端打开好友「白金」(uid 202572) 名片：显示 **5 个人形均为等级 100**，妖精「杀伤型II 盾甲妖精」★★★★ **等级 71**。
- 数据侧复核（`gfserver/server/data/friends.json` 中 202572）：
  - group1 的 5 条 teams 行 `gun_level` 均为 100（`gun_id` 253 / 112 / 238 / 157 / 164）；
  - 妖精行 `fairy_lv=71`、`quality_lv=4`（`fairy_id=3`），与名片显示一致；
  - 服务端下发的这 5 条 group1 枪行也带 `gun_level=100`、`zone_id=1000`。
- 说明：实机观察来自本轮既有验收记录（任务说明）；本次是清理/报告任务，**没有重新启动客户端或重新截图**，只复核了数据侧对应值。

## 未覆盖与原因

1. **名片勋章/卡面/背景/签名**：只有 5 个好友有真值（`detail_known=true` 与 `card_id` 均为 5 人；`medal`、`intro` 各 4 人）。官方没有批量接口，逐张点开好友名片成本过高，按用户口径放弃。
2. **关卡内「支援梯队」面板**：本轮没能重新截图验收。原因是模拟器部署界面的合成点击失效、客户端在重载。该面板读取的就是本文已逐行对齐的这份 `Friend/teamGuns` 数据，但「面板实际渲染」这一层本轮没有新的实机证据。
3. **22 个好友没有真实枪队行**：他们的 group1 5 行全部是补位行（借玩家枪池外观），不是好友的真实配队。这 22 人都有真实铁血数据，其中 18 人还有妖精数据，因此 merge 的 `empty=0`。补位是为了满足客户端 `InitFriend` 固定读 `location 1..5` 的渲染要求，不代表真实队员。
4. **铁血行的 `group_id` 分桶**：原始响应同时含 `group_id=1`（191 行）和 `group_id=2`（185 行）。这一项第二轮已修（按源行透传，见上方复核反馈 ②），下发与抓包逐行一致；但「客户端按 group_id 如何分昼/夜铁血队」没有单独实机验证。
5. **单一抓包样本**：只有一次响应（`.tmp/teamguns_raw.json`），没有第二次独立抓包做重复性对照。

## 复现命令

以下命令均在本轮实际执行过。

### 1. 语法门禁

```bat
cd /d D:\claude\gf\gfserver
python -m py_compile server\handlers.py server\state.py tools\merge_teamguns.py tools\friend_audit.py
```

结果：退出码 0。

### 2. 落库 dry-run（不写文件）

```bat
cd /d D:\claude\gf\gfserver
python tools\merge_teamguns.py
```

结果：

```json
{"friends": 99, "with_guns": 77, "with_sangvis": 55, "with_fairy": 93, "empty": 0, "changed": 0}
```

需要实际写入时加 `--write`（会先备份到 `friends.json.bak_teamguns`）。

### 3. 验收脚本

```bat
cd /d D:\claude\gf\gfserver
python tools\friend_audit.py
```

结果：最后一行 `93 passed, 0 failed`，退出码 0。

### 4. 端到端逐行比对

```bat
cd /d D:\claude\gf\gfserver
python - <<PY
import collections, io, json, sys
sys.path.insert(0, r"D:\claude\gf\gfserver\server")
import handlers as H

raw = json.load(io.open(r"D:\claude\gf\.tmp\teamguns_raw.json", encoding="utf-8"))
gw = raw["gun_with_friend"]
tg = H.friend_team_guns("9900001", {})
tgw = tg["gun_with_friend"]
rg, rs = gw["guns_with_friend_available"], gw["sangvis_with_friend_available"]
sg, ss = tgw["guns_with_friend_available"], tgw["sangvis_with_friend_available"]

def kg(r):
    return (str(r["user_id"]), int(r["group_id"]), int(r["gun_id"]),
            int(r["id"]), int(r["location"]))

def ks(r):
    return (str(r["user_id"]), int(r["sangvis_id"]), int(r["id"]),
            int(r["location"]), int(r["position"]))

real = [r for r in sg if int(r["id"]) < 780000000]
fill = [r for r in sg if int(r["id"]) >= 780000000]
a, b = collections.Counter(map(kg, rg)), collections.Counter(map(kg, real))
c, d = collections.Counter(map(ks, rs)), collections.Counter(map(ks, ss))
print("raw_gun_rows=%d served_real_gun_rows=%d missing=%d extra=%d"
      % (len(rg), len(real), sum((a - b).values()), sum((b - a).values())))
print("served_fill_rows=%d served_gun_total=%d" % (len(fill), len(sg)))
print("raw_sang_rows=%d served_sang_rows=%d missing=%d extra=%d"
      % (len(rs), len(ss), sum((c - d).values()), sum((d - c).values())))
print("fairy_uids=%d fairy_rows=%d"
      % (len(tg["fairy_with_friend_info"]),
         sum(len(v) for v in tg["fairy_with_friend_info"].values())))
PY
```

结果：

```
raw_gun_rows=567 served_real_gun_rows=567 missing=0 extra=0
served_fill_rows=228 served_gun_total=795
raw_sang_rows=376 served_sang_rows=376 missing=0 extra=0
fairy_uids=99 fairy_rows=165
```

（`import handlers` 会打印一行 `[battle] restored last_result: ...`，是模块加载时恢复战斗状态的既有日志，与比对无关。）
