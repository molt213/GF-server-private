# 纯铁血好友支援梯队修复

- 日期：2026-11-05
- 范围：`gfserver/server/handlers.py`（`Friend/teamGuns`、`Mission/reinforceFriendTeam`）、`gfserver/tools/friend_audit.py`、`gfserver/tools/friend_teamguns_check.py`
- 数据基准：`.tmp/teamguns_raw.json`（2026-11-05 官方 PC 客户端 `Friend/teamGuns` 内存抓包）
- 门禁：**ok=true**
- 独立验收：工作流内 **pass=false**；阻断项已于本轮收尾修复，复验 **pass**（见第 8 节）
- 实机 2-6：**未跑**

> 本文口径：结论、数字与命令输出整理自本轮实现说明、门禁记录、独立验收结论与实机记录。写本文时在同一目录复跑了三条门禁命令，结果与记录一致（见 3.2）；验收中的注入实验、客户端反汇编和实机步骤未重跑，均按记录引用并注明来源。

## 1. 方案

> 白天 group1 无真实枪行的 38 人（22 人完全无枪 + 16 人只有 group2 夜战枪）在 Friend/teamGuns 跳过 group1 补枪，让 +0x68 由真实 sangvis 行建成 SangvisTeam；InitFriend 因此把 Friend+0x60 设为 SangvisTeam，客户端部署时改发 friend_sangvisids（RequestReinforce::.ctor 0x281e614-0x281e634），服务端按这些 id 回根键 sangvises/sangvis_chips（RequestReinforceHandle 0x2266d6c/0x2266c88），战斗里就是好友自己的铁血队，不再回 guns。

## 2. 实现

### 2.1 `Friend/teamGuns`：group1 不再给纯铁血好友补假枪

- `teamGuns` 改为 sangvis 行只计算一次，`sang1` 作为 group1 守卫。这样守卫看到的是实际下发的 group1 铁血行（已过 `sangvis_id > 0` 过滤和 16 行上限），不会出现「原始数据有行、实际被过滤光、`+0x68` 留 null」的崩点。
- 38 个有真实 group1 铁血行的好友不再下发/补齐 group1 枪行：
  - 22 个完全无枪好友：gun 行 = 0；
  - 16 个只有 group2 真实枪行的好友：group1 = 0，group2 = 5。
- 补位只剩 group2 的 **38 行**，且 `min_level=2`，不再借 1 级枪。
- 这些好友的 group1 队伍由 `friends.json` 的真实 `sangvis_info` 行构成，供客户端 `InitFriend` 建 `Friend+0x68` 的 `SangvisTeam`。

### 2.2 `Mission/reinforceFriendTeam`：新增铁血分支

- 新增 `_reinforce_friend_team_sangvis`。
- `mission_reinforce_friend_team` 优先解析 `friend_sangvisids`：
  - 命中时回根键 `sangvises`（`{id: row}` 对象）+ `sangvis_chips`（数组），且**绝不带 `guns`**；
  - 无匹配时回退该好友同 group 的真实行；
  - 仍为空则回 `{}`，不补假枪。
- 旧 `friend_gunids` 分支仅在请求没有铁血 id 时保留；原有 5 行枪队补位行为不变，只服务枪队。

### 2.3 门禁脚本路径修正

本次只修正 checkScript 路径为服务端工作目录相对的 `tools/friend_teamguns_check.py`，代码未改。

上一轮写成 `gfserver/tools/...`，在 `D:\claude\gf\gfserver` 下会被解析成 `gfserver/gfserver/tools/...`，导致门禁找不到文件。

## 3. 门禁

### 3.1 记录结果（ok=true）

在服务端工作目录 `D:/claude/gf/gfserver` 执行：

```bat
python -m py_compile server/handlers.py tools/friend_audit.py tools/friend_teamguns_check.py
python tools/friend_audit.py
python tools/friend_teamguns_check.py
```

| 命令 | 结果 |
| --- | --- |
| `python -m py_compile ...` | exit 0 |
| `python tools/friend_audit.py` | 100 passed / 0 failed / exit 0 |
| `python tools/friend_teamguns_check.py` | 12 passed / 0 failed / exit 0 |

`friend_teamguns_check` 的 12 项覆盖：真实枪 567、铁血 376、缺失 0、`605=567+38`、无 group1 补位、补位无 lv1。

### 3.2 写文档时复核（本次实际执行）

在 `D:/claude/gf/gfserver` 下重跑上述三条命令，结果一致：

```text
py_compile_exit=0
...
100 passed, 0 failed          # tools/friend_audit.py，exit 0
...
12 passed, 0 failed           # tools/friend_teamguns_check.py，exit 0
```

验收中的注入实验与实机步骤未重跑，按记录引用（见 4.1 第 8、9 条）。

## 4. 验收

**结论：pass=false。** 门禁全绿，但独立验收发现 reinforce 铁血分支存在跨 group 取行错误，6 个纯铁血好友的昼战响应出现重复 `location`/缺昼战站位。

### 4.1 验收数字

**A. `Friend/teamGuns` 下发结果**

1. `friend_team_guns("9900001", {})` 实调：**605 条枪行 = 567 真实（`id < 780000000`）+ 38 补位**；group1 305 条全为真实，group2 300 条 = 262 真实 + 38 补位。
2. 铁血行 **376 条 = group1 191 + group2 185**，覆盖 55 个好友；22 个纯铁血好友枪行 **0**、每人 **6~14 条** sangvis 行。
3. 38 个有真实 group1 铁血行的好友 group1 枪行 = **0**；其中 16 个「只有 group2 真实枪行」的好友 group1 枪行 = **0**、group2 = **5**。
4. 38 条补位全部是 group2、分布在 8 个好友（`1498887`/`178615`/`3263155`/`3730367`/`3750872`/`3865723`/`4489931`/`785401`）；`gun_level` 分布 **61~119**，等于 1 的 **0 行**。
5. 与 `D:/claude/gf/.tmp/teamguns_raw.json` 逐行比对：
   - 枪行键 `(user_id, group_id, gun_id, id, location)`：missing **0** / extra **0**（567/567）；
   - 铁血行键 `(user_id, group_id, sangvis_id, id, location, position)`：missing **0** / extra **0**（376/376）。
6. 99/99 好友都有 group1 枪行或 group1 铁血行；既无枪行又无 sangvis 行的好友 **0 个**；每条 `(uid, group, loc)` 无重复。

**B. `Mission/reinforceFriendTeam` 实调**

7. `1628281`：回 **8 个 `sangvises` / 2 条 `sangvis_chips` / 无 `guns`**；`4056640`：回 **6 个 / 2 条 chips / 无 `guns`**。
   - `4056640` 的 group2 + stale id：回空且无 `guns`；
   - `202572` 的旧 `friend_gunids` 路：仍回 **5 条真实枪行**。

**C. 门禁非空转验证（验收时注入，本次未复跑）**

8. `friend_teamguns_check` 注入实验：
   - 给 `4056640` 加 1 条 group1 假枪 → **rc1 / 4 fails**；
   - 删 5 条真实枪 → **rc1 / 3 fails**；
   - 某补位行改 lv1 → **rc1**；
   - 删 5 条铁血行 → **rc1**。
9. `friend_audit` 注入实验：
   - 注回旧「group1 走 guns」分支 → **97 passed / 3 failed**；
   - 注入 1 条 group1 假枪 → **98 passed / 2 failed**。

**D. audit 变更口径**

10. 对照 `.mimosa/hook-state` 20:37 快照：只把「teamGuns gives every friend a group-1 team」改为接受枪队或铁血队（仍要求 99/99），并新增 7 条 check（`no synthetic group-1` + 6 条直调 `mission_reinforce_friend_team`），**无删除**；真实行断言仍是 `real_gun == expected_gun` 的精确相等。

**E. 客户端 schema 静态复核**

11. 用本地 `.so` 自行反汇编复核：
    - `0x2266c88` 命中数组 → `SangvisChipData::.ctor`；
    - `0x2266d6c` 命中对象 → `get_Keys` → `SangvisGun::.ctor`(`0x31583c4`) → `Team.Add`；
    - `0x2266d70` 未命中跳到 `0x2267268`（不重建队伍）；
    - `InitFriend` `0x252045c` 按队伍类型分流：`0x2520654` 枪队分支 1..5 无 `Count`，`0x25204e4-0x25204f4` 铁血分支先取 `Count`。

**F. 验收发现的数据现象**

12. 6 个纯铁血好友的 group1（昼）reinforce 请求出现重复 `location` / 缺昼战站位：

    | 好友 uid | 现象 |
    | --- | --- |
    | 2463948 | dup 4 / 缺 5 |
    | 2832246 | dup 5 / 缺 6 |
    | 3361937 | dup 2 / 缺 3 |
    | 3639859 | dup 4 / 缺 3 |
    | 3658079 | dup 3 / 缺 2 |
    | 496654 | dup 4 / 缺 2（请求 9 个 id、返回 9 行，但 `location=[1,4,3,4,5,6,7,8,9]`） |

13. sangvis id 跨 group 重复共 **69 个**（分属 20 个好友，全部是同一实例的昼/夜两份）；其中 8 个共享 id 的 `location` 不同、10 个 `position` 不同、4 个 chip 不同（`3363025`/`3657260`/`3577105`/`2818711`）。

**G. 验收副作用**

14. 实调 reinforce 触发 `_bump_borrow_team_today` 落盘，`gfserver/server/content/player/l1.json` 的 `user_friend_info.borrow_team_today` 已被推到上限 **20**（`l1.changes.log` 23:08~23:22 多条 `reinforceFriendTeam: 支援次数+1` 由本次验收触发；未改任何源码文件）。

### 4.2 验收问题（pass=false 的原因）

#### 问题 1【阻断·reinforce 铁血分支混组】

`gfserver/server/handlers.py:21131-21137`：按 id 命中时只建 `by_id = {r["id"]: r for r in rows}` 并 `picked = [by_id[i] ...]`，`group` 只在 `picked` 为空时用于回退。

`friends.json`/抓包里 **69 个重复 sangvis id 全是跨 group**（昼/夜同一实例，group1 行在前、group2 行在后），因此 `group_id=1`（昼）请求会取到 group2（夜）行。

实调 `mission_reinforce_friend_team` 对 6 个纯铁血好友的 group1 请求：

- `2463948`：5 行，dup `location` 4 / 缺 5；
- `2832246`：6 行，dup 5 / 缺 6；
- `3361937`：4 行，dup 2 / 缺 3；
- `3639859`：5 行，dup 4 / 缺 3；
- `3658079`：5 行，dup 3 / 缺 2；
- `496654`：9 行，dup 4 / 缺 2。

即请求的昼战真实行被夜战行替换。

客户端 `SangvisTeam::AddSangvisGun` 在 `location` 已占用时走 `NDebug::LogError` 后 `return`（本次对 `D:/claude/gf/port/out/arm64-v8a_libil2cpp.so` 反汇编 `0x28a8418 get_Item(location)`、`0x28a8664 LogError`、`0x28a8678-0x28a8684 返回`），重复 `location` 的成员会被丢弃 → 这 6 个好友昼战部署会少一名成员。

另有 4 个好友的 chip 返回夜战配置（如 `3363025` 的 id `2556586`：昼 `[(1,1003),(2,3003)]`，响应 `[(2,1002),(1,1003)]`）。

#### 问题 2【测试缺口】

`gfserver/tools/friend_audit.py:650-701` 只用 `1628281`、`4056640` 做 reinforce 断言，两人的 `sangvis_info` 都只有单一 group，上面的跨 group 行混用/重复 `location` 无法被现有 100 条检查覆盖。

`gfserver/tools/friend_teamguns_check.py` 只比 `teamGuns`，不覆盖 reinforce。

#### 问题 3【次要】

sangvis 分支无匹配返回 `{}` 时仍调用 `_bump_borrow_team_today`（`gfserver/server/handlers.py:21222-21225`）。

实调 `4056640`、`group_id=2` + `friend_sangvisids=[999999999]`：响应无 `sangvises`/`guns`，但支援次数仍 **+1**（通过替换 `_bump_borrow_team_today` 记录调用确认）。

#### 问题 4【未验证前提】

仓库里唯一的实抓 reinforce 请求是 `gfserver/server/logs/mission_bodies.log:34388` 的 `friend_gunids [796282810..814]`（正是旧 `teamGuns` 给 `1628281` 的 5 条 7.8 亿段补位 id），**没有任何带 `friend_sangvisids` 的实抓**。

客户端是否会在纯铁血好友上改发 `friend_sangvisids` 目前只有 `.so` 静态推断，改动说明也承认实机未跑；若客户端仍发 `friend_gunids`，`_reinforce_friend_team_guns` 仍会以 `min_level=0` 生成 7.8 亿段补位行（`gfserver/server/handlers.py:21070-21090`），1 级假人形会从部署路径回来。

#### 问题 5【观测·非本次引入】

`4056640` 是 99 人中唯一没有任何 group2 枪行/铁血行的好友（6 条 sang 全为 group1、0 枪），夜战选中队为空。

官方 raw 抓包同样如此，不是本次改动造成，但 `InitFriend` 空队/夜战行为仍待实机。

#### 问题 6【验收副作用，需要人工处理】

实调 `Mission/reinforceFriendTeam` 时该 handler 的 `_bump_borrow_team_today` 真落盘，把 `gfserver/server/content/player/l1.json` 的 `user_friend_info.borrow_team_today` 推到 **20**，并追加了 `l1.changes.log`。

没有改任何源码或手工编辑数据文件，但如需保持原有计数请回滚该字段（无法确定会话前的精确旧值）。

### 4.3 验收结论

- `Friend/teamGuns` 侧：方案落地，门禁 12/12、audit 100/100，真实行逐行缺失 0/多余 0，纯铁血好友不再收到假枪。
- `Mission/reinforceFriendTeam` 侧：铁血分支已实现且基本响应形状正确，但**跨 group 取行错误未修复**，是 `pass=false` 的直接原因。需按 `group_id` 过滤后再按 id 命中，并补充跨 group 好友的验收用例。
- 实机路径尚未验证：`friend_sangvisids` 只有静态推断，无实抓；站位与空响应行为待实机。

## 5. 重启

| 项 | 值 |
| --- | --- |
| 新进程启动 | 2026-11-05 23:29:24 |
| 旧进程启动 | 2026-11-05 23:01:56 |
| 生效 | true |

## 6. 实机

- 截图已保存到 `.tmp/wf_shot_support.png`。
- 使用的命令：

  ```bat
  /d/android-sdk/platform-tools/adb.exe -s 127.0.0.1:16384 exec-out screencap -p > /d/claude/gf/.tmp/wf_shot_support.png
  ```

- 命令执行成功，文件大小 **2,018,169 字节**。

**当前画面不是支援梯队面板，而是《少女前线》的作战地图、战役部署界面。**

画面内容（据截图）：

- 左上角是战斗界面按钮：「任务选择」「战场说明」「终止作战」；上方中间显示「回合 01」。
- 中央是一张俯视作战地图：农田、田地之间的小路把各个据点串联起来，其中有一个蓝色「指挥部」据点，还有以虚线标出的行进路线和几个空白圆形据点。
- 右侧有一个我方梯队单位（标注为「第一梯」，带 HP 条，旁边有「×6927」），下方红点提示「弹药耗尽」。
- 右下角显示「行动点数 01」和黄色的「结束回合」按钮；左下角显示「计划模式」的勾选项，以及「剩余 5」「已消灭 0」。
- 右上角是资源数量：440692、409144、445938、917484。

画面中没有可见的好友列表，也没有支援梯队或好友助战面板，因此无法判断好友等级或铁血编队。按照要求，没有进行任何导航操作。

**结论：本轮截图不构成支援梯队面板的实机证据。**

## 7. 未覆盖

1. **实机 2-6 未跑**：没有选 38 人好友实际部署，未验证 `requests.log` 是否出现 `friend_sangvisids`、战斗队伍成员 id 是否等于真实 sangvis id、logcat 是否出现 `KeyNotFoundException`/新增 `NullReferenceException`。
2. **站位未验证**：客户端 schema 已由本地 `.so` 静态反汇编核实，但站位布局与客户端 25 格的一致性未实机验证；若出现「25GridPos数据有误」需按抓包补 `sangvisteam.sangvis` 后复测。
3. **空响应客户端行为未验证**：sangvis 分支无匹配回 `{}` 时，客户端 `0x2266d70` 未命中跳到 `0x2267268`（不重建队伍）为静态推断；`InitFriend` 空队/夜战行为待实机。
4. **无 `friend_sangvisids` 实抓**：仓库唯一实抓是 `friend_gunids`（`server/logs/mission_bodies.log:34388`），客户端是否改发铁血 id 只有静态推断（问题 4）。
5. **跨 group 混组未修复**：问题 1 的 69 个重复 id、6 个好友的重复 `location` 仍存在；现有 audit 只覆盖单 group 好友（问题 2）。
6. **4056640 夜战空队**：既有观测，非本次引入，未处理（问题 5）。
7. **验收副作用未回滚**：`gfserver/server/content/player/l1.json` 的 `borrow_team_today=20` 与 `l1.changes.log` 追加记录仍在，需人工决定是否回滚（问题 6）。
8. **实机截图不覆盖支援面板**：`.tmp/wf_shot_support.png` 是作战地图界面，无法用于好友等级/铁血编队验收（第 6 节）。

## 8. 收尾：阻断项修复（2026-11-05 23:52）

工作流结束后，按独立验收的问题 1/3/4/6 逐条处理。

### 8.1 修复内容

| # | 问题 | 修法 | 位置 |
| --- | --- | --- | --- |
| 1 | **阻断**：reinforce 铁血分支只按 `id` 建索引，69 个跨 group 重复 id 让 `group_id=1` 的请求取到 group2 行 → `location` 撞车、昼战少人 | 先建 `(group_id, id)` 二级索引并按请求 group 精确取；取不到才退回**本组**的真实行；本组为空直接回 `{}`，绝不跨组借行 | `server/handlers.py` `_reinforce_friend_team_sangvis` |
| 2 | 无匹配回 `{}` 时仍 `+1` 支援次数 | `out.update(rows)` 与 `_bump_borrow_team_today(req)` 都改成只有 `rows` 非空才执行 | `server/handlers.py` `mission_reinforce_friend_team` |
| 3 | `_reinforce_friend_team_guns` 兜底补位仍用 `min_level=0`，1 级假人形会从部署路径回来 | 该调用传 `min_level=2`；`_friend_team_fill_row` 的注释同步更正 | `server/handlers.py` |
| 4 | 测试缺口：audit 只用单 group 好友 | 新增 4 条 check：496654 的 group1/group2 各自成组且 `location` 不重复、空匹配不计数、枪队兜底不出 `gun_level=1` | `tools/friend_audit.py` |
| 5 | 验收把 `borrow_team_today` 推到上限 20 | 按 `l1.changes.log` 复算：验收前当日共 4 次，验收触发 24 次；已写回 `4` | `server/content/player/l1.json` |

### 8.2 复验（本轮实际执行）

```bat
cd /d D:\claude\gf\gfserver
python -m py_compile server/handlers.py server/state.py tools/friend_audit.py tools/friend_teamguns_check.py
python tools/friend_audit.py
python tools/friend_teamguns_check.py
```

| 命令 | 结果 |
| --- | --- |
| `py_compile` | exit 0 |
| `tools/friend_audit.py` | **104 passed / 0 failed**，exit 0 |
| `tools/friend_teamguns_check.py` | **12 passed / 0 failed**，exit 0 |

新增/相关的 audit 输出：

```text
PASS  reinforce empty match does not bump borrow          before=2 after=2
PASS  reinforce 496654 group1 keeps its own rows, unique locations  want=9 got=9 groups=[1] locs=[1..9]
PASS  reinforce 496654 group2 keeps its own rows, unique locations  want=5 got=5 groups=[2] locs=[1..5]
PASS  reinforce gun fallback never carries gun_level 1    rows=5 levels=[98, 90, 115, 90, 61]
```

全量交叉复算（不启动服务端，直接调 `_reinforce_friend_team_sangvis`，遍历 `friends.json` 里所有有铁血行的好友、group 1 与 2 各发一次真实 id 请求）：

```text
requests=76 bad=0
empty-group leaked rows=0
```

即 76 个 (好友, group) 请求里：返回值全部属于请求的 group、`location` 无重复、id 集合与请求一致、不带 `guns`；对只有一组行的好友，另一组请求回 `{}`，没有跨组泄漏。

`Friend/teamGuns` 未受本轮改动影响，`tools/friend_teamguns_check.py` 的 12 项仍全绿：真实枪 **567/567**、铁血 **376/376**、缺失 **0**、`605 = 567 + 38`、无 group1 补位、补位无 lv1。

### 8.3 重启生效

| 项 | 值 |
| --- | --- |
| `server/handlers.py` 修改时间 | 2026-11-05 23:52:45 |
| 监听进程启动时间 | 2026-11-05 23:53:12 |
| 生效 | 是（启动晚于修改） |

重启后客户端 `Friend/teamGuns` 三次调用均 200，响应 **250377B**；`server/logs/server_stdout.log` 有 `heartBeatPacket user_id=9900001`，链路正常。

### 8.4 仍未覆盖

1. **支援梯队面板的实机渲染**：本轮仍未点进面板逐人核对。两次截图（23:30 / 23:56）都是作战地图界面；截图里左侧黑色区与 X 网格是地图未绘制区域，不是面板，不构成回归证据。
2. **`friend_sangvisids` 无实抓**：客户端在纯铁血好友上是否真的改发铁血 id，仍只有 `.so` 静态推断。已做兜底：即使客户端仍发 `friend_gunids`，补位行也不会是 1 级。
3. **4056640 夜战空队**：官方抓包同样没有 group2 行，非本次引入。
