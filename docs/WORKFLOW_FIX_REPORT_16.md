# WORKFLOW_FIX_REPORT_16

- 日期：2026-11-04
- 轮次：第 16 轮（实机会话 **r24**；服务端 pid **37556**）
- 范围：① 每日任务按 `daily_extract` 抽 8 条；② 新增 `Index/refreshDailyQuest` / `Index/refreshWeeklyQuest`；③ 周常仍为 11 条；④ 评审 3 条 findings 的修复与复核。
- 证据口径：
  - 标「移交」的内容来自本轮工作流移交的协议、实现、门槛、评审、实机与实机复核数据。
  - 标「本轮实跑/文件核对」的是撰写本报告时在 `D:/claude/gf/gfserver` 实际执行的命令：`py_compile`、`career_audit`、Python 读取 5188 与配置、`grep`/`stat`/`netstat`，以及读取 6 张截图。
  - 本报告撰写时**没有重跑 adb、服务端启停或实机点击**；实机步骤来自移交与独立复核。按本轮要求未删除任何截图。

## 1 结论

| 目标 | 结论 | 直接依据 |
|---|---|---|
| 每日任务变成 8 条 | **是** | 实机截图 `r24_task_01.png`（第 1–6 行）与 `r24_task_03.png`（第 4–8 行，随后是橙色「每周要务」）合计 8 个不同每日行；服务端当前状态文件也是 8 个 id |
| 刷新可用 | **是（客户端维度）** | 点第 7 行刷新 → 确认弹窗 → `Index/refreshDailyQuest` 收到 `{"daily_quest_id":18}`，返回 200/6049B；第 7 行由「其他：区域探索」变为「其他：协议同归」，状态文件第 7 位计数 +1；客户端进程重启后该行仍在 |
| 周常仍为 11 条 | **是** | 实机滚动枚举出 11 个不同周常行；代码 `_weekly_block` 仍使用 5189 的 11 个 identity |

**总判定：** 三个用户可见目标均达成，但**不能写成“全绿”**。原因：刷新响应形状来自协议分析而非官方服务器抓包；服务端进程重启后的持久化未验证；`daily_progress`（完成 6 条领每日奖）未实现；周常刷新仅做不改状态的兜底；`exceptionCount=0` 只对四类关键异常成立，日志中仍有其他异常。详见 §7。

## 2 依据

### 2.1 配置值

| 配置 | 值 | 位置 | 作用 |
|---|---|---|---|
| `daily_extract` | `"1:2,2:1,3:1,4:1,5:1,6:2"` | `server/data/stc/game_config_info.json:483-485` | 按 `mission_type` 每组抽 2/1/1/1/1/2 条 |
| `daily_progress` | `"6:8317"` | `server/data/stc/game_config_info.json:531-533` | 完成 6 条领每日奖（本轮未实现，见 §7） |
| `task_refresh` | `1` | `server/data/stc/game_config_info.json:3147-3149` | 客户端 `get_CanRefresh` 判 `RefreshCount < task_refresh` |

`2+1+1+1+1+2 = 8`，与实机 8 行一致。

### 2.2 5188 的 mission_type 分组

本轮用 `_daily_pool_rows()` 读取 5188（`server/handlers.py:21824`），并用 `Counter` 统计；输出如下（本轮实跑）：

| mission_type | 行数 | identity | `daily_extract` 配额 |
|---|---:|---|---:|
| 1 | 4 | 1,2,3,4 | 2 |
| 2 | 4 | 5,6,7,8 | 1 |
| 3 | 3 | 9,10,11 | 1 |
| 4 | 4 | 12,13,14,15 | 1 |
| 5 | 2 | 16,17 | 1 |
| 6 | 4 | 18,19,20,21 | 2 |
| **合计** | **21** | 1..21 | **8** |

组 3 只有 3 行、组 5 只有 2 行，配额 1 不会越界；当前配置总和恰为 8。实际抽出的 `[1,4,7,10,12,17,18,20]`（刷新前）对应类型 `[1,1,2,3,4,5,6,6]`，正好是 2/1/1/1/1/2。

### 2.3 协议依据

移交的协议结论：

- 请求体只有 `{"daily_quest_id": <当前 DailyQuestInfo.id>}`；客户端不发送也不计算 `new_quest_id`。
- 刷新响应顶层键为 `refresh_error` / `refresh_count` / `daily_quest_list` / `weekly_progress`。
- `refresh_count` 是「已刷新次数」语义（`used`），初始 0；客户端判 `RefreshCount < task_refresh`。
- 客户端在 `SuccessJsonHandleData` 中遍历 `daily_quest_list`，把「第一个不在旧 DailyArr 中的 id」写入 `Request+0x3c`，再由 `DailyRefreshHandler` 拷到 `DWQuestLableCtrl+0x4c`。
- 客户端不从 `daily_quest_pool` 选任务，也没有 `mission_type` 过滤；`noFresh`/`new_quest_id` 不在本客户端协议里。

## 3 代码改动

### 3.1 `server/handlers.py`

| 位置 | 函数/内容 | 改动 |
|---|---|---|
| `21812-21821` | 注释、`DAILY_QUEST_STATE_FILE`、`_DAILY_LOCK` | 新增每日抽签说明；状态文件固定为 `server/data/daily_quest_state.json`（`21820`），锁为 `threading.RLock()`（`21821`） |
| `21824-21837` | `_daily_pool_rows()` | 读 5188，过滤 `identity>0`，按 id 升序返回 `{id, mission_type}` |
| `21840-21867` | `_daily_quotas()` | 解析 `daily_extract`；解析失败/总和≤0 回官方默认；按组内行数 clamp |
| `21870-21897` | `_daily_roll(uid, day_start)` | 以 `(北京日//86400)*1000003 + uid` 为种子，每组 shuffle 取配额，不足 8 条从剩余池补足，最终按 id 升序 |
| `21900-21907` | `_daily_state_load()` | 读状态 JSON，坏 JSON 当空 |
| `21910-21921` | `_daily_state_save(data)` | 临时文件 + `os.replace` 原子写，写失败不抛 |
| `21924-21960` | `_daily_state_get(uid)` | 跨日重抽；复用条件为「同一天 + 条数等于当天应抽数 + 无重复 + 全在 5188 池内」；不满足则 `_daily_roll` 覆盖保存；`counts` 补 0/截断到与 `list` 等长 |
| `21963-22005` | `_daily_apply_refresh(rec, quest_id, new_quest_id, no_fresh=False)` | 纯函数；原位替换；候选顺序为请求 `new_quest_id` → 同 `mission_type` 未用 → 任意未用；被刷新位置 `counts[idx] += 1`；记录 `refreshed` |
| `22008-22039` | `_daily_block(rec, end_time)` | 输出 `DailyQuestOverallInfo` 形状：`refresh_count` CSV、`daily_quest_pool` 5188 全池、`daily_quest_list` 8 个 id、`accomplish_quest_list` 空串、`progress` 按 type 键且值为 0 |
| `22107-22133` | `index_quest(uid, req)` | `daily` 改为 `_daily_block(_daily_state_get(uid), day_end)`；weekly 仍走 `_weekly_block` |
| `22136-22196` | `@handler("Index/refreshDailyQuest")` / `index_refresh_daily_quest` | 新增路由。请求键兼容 `quest_id` 与真实 `daily_quest_id`；`limit=max(1, task_refresh)`（`22170`）；`idx=ids.index(qid)`（`22171`）；`counts[idx]>=limit` 时不替换、不 +1，返回 `refresh_error=1`（`22172`、`22195`）；成功时落盘（`22180`）；顶层 `refresh_count` / `daily_quest_list` 为 JSON int 数组（`22191-22193`） |
| `22199-22206` | `@handler("Index/refreshWeeklyQuest")` / `index_refresh_weekly_quest` | 新增路由；只回当前 `_weekly_block`，**不改任何状态** |
| `22072` 的 docstring `22077` | `_weekly_block` 注释 | 仍有一句“以前 index 的 weekly 复用 `_quest_block`”的历史说明；`_quest_block` 定义已删除（`grep -n "def _quest_block"` 无结果），此句仅为注释 |

### 3.2 `tools/career_audit.py`

| 位置 | 内容 |
|---|---|
| `107-183` | 原有 daily 断言：`daily_quest_list` / `daily_quest_pool` 为数字 CSV；`daily_quest_pool == 5188 全 21 个 identity`；`daily_quest_list` 恰好 8 条、无重复、是池子子集；`refresh_count` 长度等于 list |
| `184-260` | `[daily roll/refresh]` 纯函数断言：固定 8 条、按 `mission_type` 配额、刷新计数 `used` 语义 +1、不修改入参、不写状态文件 |
| `262-345` | `[daily refresh e2e]` 端到端块：把 `H.DAILY_QUEST_STATE_FILE` 指到 `tempfile.mkdtemp()`；`index_quest` 取 8 条；调真实 `index_refresh_daily_quest`；断言顶层 `refresh_count`/`daily_quest_list` 均为 `list[int]` 且长度 8；断言 id 被替换且新 id ⊆ 5188 池；断言仅被刷位置计数为 1；断言 `daily` 内 CSV 长度 8；再调 `index_quest` 断言落盘；最后断言第二次刷新被 `task_refresh` 拦截并返回 `refresh_error=1`、列表/计数不变。`finally` 恢复原状态文件路径并 `rmtree`（`343-345`） |

### 3.3 状态文件

当前 `server/data/daily_quest_state.json`（164 字节，mtime `2026-11-04 09:55:17`）内容：

```json
{"9900001": {"counts": [0, 0, 0, 0, 0, 0, 1, 0], "day": 1793721600, "list": [1, 4, 7, 10, 12, 17, 19, 20], "refreshed": [{"from": 18, "noFresh": false, "to": 19}]}}
```

`day=1793721600` 对应 `2026-11-04 00:00:00 +0800`（北京日切点）；`list` 仍 8 个 id；第 7 位计数为 1；刷新记录为 18→19。该文件是运行时状态，不是源码。

## 4 门槛结果

本轮实际执行：

```text
python -m py_compile server/handlers.py tools/career_audit.py
→ PY_COMPILE_EXIT=0

GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py 9900001
→ 92 passed, 0 failed
→ AUDIT_EXIT=0
```

补充说明：

- `career_audit` 输出末尾另有 1 条 `SKIP  按 GF_AUDIT_SKIP_CLAIM=1 跳过领奖（会写邮件/账本）`；因此本轮是“跳过领奖段的 92 passed”，**不是完整未跳过运行**。
- 移交的实现摘要写 `87 passed / 0 failed`，那是评审修复前的数字；修复后复跑为 **92 passed / 0 failed**，本轮我复跑确认。
- 门槛 JSON 记 `gateOk=true`、`py_compile=0`、`career_audit=0`，与上面的实跑一致。
- 新增 `[daily refresh e2e]` 段实跑输出 **12 条**断言全部 PASS（评审修复说明称 13 条，实际计数为 12 条；这是计数口径差异，不是缺测）。其中关键行：
  - `e2e index_quest daily list has 8 ids ... list=1,4,7,10,12,17,18,20`
  - `e2e refresh arrays both length 8 ... rc=8 list=8`
  - `e2e refreshed id replaced ... first=1 list=[2, 4, 7, 10, 12, 17, 18, 20]`
  - `e2e refresh_count marks only refreshed slot ... pos=0 rc=[1, 0, 0, 0, 0, 0, 0, 0]`
  - `e2e refreshed list persisted ... resp=[2, 4, 7, 10, 12, 17, 18, 20] disk=[...]`
  - `e2e second refresh blocked by task_refresh ... 1`
  - `e2e blocked refresh keeps list/counts ... list=[2, 4, 7, 10, 12, 17, 18, 20] rc=[1, 0, 0, 0, 0, 0, 0, 0]`

## 5 实机复验

> 本节实机步骤、坐标、设备与截图来自移交；我本轮只读核对了截图、日志和状态文件，没有执行 adb 或服务端启停。

### 5.1 环境与设备

| 项 | 值 | 核对方式 |
|---|---|---|
| 设备 | MuMu `127.0.0.1:16384`，型号 `23117RK66C` | 移交；`adb devices -l` 输出 |
| 分辨率 | 物理 1080x1920，游戏截图 1920x1080（横屏） | 移交 |
| 服务端 | pid 37556，监听 `127.0.0.1:80` 与 `:443` | 本轮 `netstat -ano` 实测 |
| 服务端启动横幅 | `server/logs/server_stdout.log:31041-31042` | 本轮 `grep` 实测 |

### 5.2 步骤

1. 冷启动：`adb logcat -c` → `am force-stop com.sunborn.girlsfrontline.cn` → `am start ...MainActivity`（09:50:28）；35s 后 `r24_boot_01.png` 显示「点击屏幕开始 100.00%」。
2. 点 (960,700) → `r24_boot_02.png`「游戏开始/GAME START」；点 (930,945) → `r24_main_01.png` 主界面（等级 152、钻石 1795）；点 (855,1035) → `r24_task_01.png` 任务面板。
3. 每日枚举：`r24_task_01.png` 第 1–5 行完整、第 6 行部分；`r24_task_03.png` 第 4–8 行，第 8 行后紧接橙色「每周要务」。两图重叠第 4–6 行，合计 8 个不同每日行。
4. 刷新：点第 7 行图标左下角的循环箭头 (325,719) → `r24_refresh_01.png` 弹出「确认要替换该任务吗？」（取消/确定）；点黄色「确定」(1120,743) → `r24_refresh_02.png` 第 7 行由「其他：区域探索 / 进行1次前进营地的探索。0/1」变为「其他：协议同归 / 进行1次收归行动（包括常规回收和协力回收）。0/1」，进度仍 0/1。
5. 客户端重启：09:55:58.713 `Force stopping`（`logcat_full.txt:6398`）→ 09:56:15.399 `Start proc 6334`（`:6741`）→ `r24_restart_boot_01.png`（点击屏幕开始）→ `r24_restart_main_01.png` → `r24_restart_task_01.png` / `r24_restart_task_04.png`：第 7 行仍为「其他：协议同归 0/1」，每日仍 8 条。
6. 周常枚举：`r24_restart_task_04.png`（周常 1–2）、`r24_weekly_01.png`（3–8）、`r24_weekly_02.png`（6–11）、`r24_weekly_bottom.png`（底部第 11 行）合计 11 个不同行。

### 5.3 结果字段

| 字段 | 值 | 证据 |
|---|---|---|
| `dailyRows` | 8 | 上述截图；每日列表后紧接每周要务 |
| `weeklyRows` | 11 | 上述 4 张周常截图；代码 5189 为 11 行 |
| `refreshRequestSeen` | true | `requests.log:212539` POST `Index/refreshDailyQuest`；`:212541` `-> 200 ... req='{"daily_quest_id":18}' resp=6049B` |
| `refreshChangedRow` | true | 第 7 行任务名/描述变化；状态文件 `list` 第 7 位 18→19 |
| `persistsAfterRestart` | true | **仅客户端进程重启**；`requests.log:212608` 重启后 `Index/Quest` 响应 5985B（刷新前 `:212538` 为 5977B）；截图第 7 行仍为协议同归 |
| `exceptionCount` | 0（仅四类） | 见 5.4 |

服务端日志同一请求：`server_stdout.log:31108` / `:31110`，与 `requests.log:212539/212541` 对应。

### 5.4 异常计数（本轮 grep 复核）

| 口径 | 结果 |
|---|---|
| `IndexOutOfRangeException` | 0 |
| `NullReferenceException` | 0 |
| `KeyNotFoundException` | 0 |
| `FATAL EXCEPTION` | 0 |
| Unity ` E Unity` 行（`logcat.txt`，8077 行） | **145 行** |
| `SocketException`（`logcat.txt`） | **2 条**：`:1705` 09:51:42.969、`:7680` 09:57:30.877 |
| `DateTimeException: No network time available`（`logcat_full.txt`，14767 行） | **917 条**（tag `BestClock`，系统告警） |
| 其他全量异常（grep 行数） | `SQLiteConstraintException` 10、`SocketTimeoutException` 8、`RuntimeException` 4、`IOException` 42 |

**结论：** `exceptionCount=0` 只能读作“四类关键异常为 0”，**不能读作全程无任何异常**。2 条 `SocketException` 分别在 09:51:42 与 09:57:30，不在 09:52–09:55 的刷新窗口；AssetBundle 报错集中在启动/重启阶段。全量日志的 917 条 `DateTimeException` 也不在四类口径内。

### 5.5 时间点更正

移交 evidence 写“09:56:15 `am force-stop` 后 `am start` 冷启动”；`logcat_full.txt:6398` 的 `Force stopping` 实际是 **09:55:58.713**，`09:56:15.399` 是 `:6741` 的 `Start proc 6334`。冷重启事实成立，force-stop 时间点相差约 17 秒；报告按日志实际时间记录。

### 5.6 截图路径

16 张证据截图（均存在；本轮未删除，按交付后清理流程处理）：

```text
D:/claude/gf/gfserver/docs/shots_r24/r24_boot_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_boot_02.png
D:/claude/gf/gfserver/docs/shots_r24/r24_main_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_task_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_task_02.png
D:/claude/gf/gfserver/docs/shots_r24/r24_task_03.png
D:/claude/gf/gfserver/docs/shots_r24/r24_refresh_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_refresh_02.png
D:/claude/gf/gfserver/docs/shots_r24/r24_after_top_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_restart_boot_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_restart_main_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_restart_task_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_restart_task_04.png
D:/claude/gf/gfserver/docs/shots_r24/r24_weekly_01.png
D:/claude/gf/gfserver/docs/shots_r24/r24_weekly_02.png
D:/claude/gf/gfserver/docs/shots_r24/r24_weekly_bottom.png
```

日志：`docs/shots_r24/logcat.txt`（8077 行）、`logcat_full.txt`（14767 行）、`logcat_session1.txt`。该目录另有 12 张辅助 PNG（`_crop_*`、`_grid_task_03.png`、`_probe_after_force_stop.png`、`probe_current.png`），合计 28 张 PNG。

## 6 独立复核

### 6.1 评审 findings（3 条）

| # | 评审 finding | 是否确认 | 当前状态 |
|---|---|---|---|
| 1 | `tools/career_audit.py:182-258` 只覆盖 `_daily_roll` / `_daily_apply_refresh` 纯函数，未调用 `index_refresh_daily_quest`，刷新响应的顶层数组形状、落盘、路由注册不在断言内（medium） | **确认成立（修复前）** | 当前 `tools/career_audit.py:262-345` 已加 `[daily refresh e2e]`，走真实 handler；本轮实跑 12 条 e2e 断言全 PASS，路由注册与落盘均被覆盖。修复说明称 13 条，实际为 12 条 |
| 2 | `server/handlers.py:21936-21951` 的 `_daily_state_get` 只校验 `day` 和 `list` 非空，不校验条数=8、id 在 5188 池、无重复；坏文件中的 21 条/0/负 id 会直接进 `DailyArr`（low） | **确认成立（修复前）** | 当前 `server/handlers.py:21939-21946` 已校验 `len(ids)==target`、无重复、`set(ids) <= pool`；不满足则 `_daily_roll` 覆盖保存。本轮用临时文件实跑：`stale21 -> len=8 uniq=8 subset=True`、`badids -> 8/8/True`、`dup -> 8/8/True`、`oldday -> 8/8/True`；合法刷新记录 `[1,4,7,10,12,17,19,20]` 与 `counts=[1,0,...]` 原样保留 |
| 3 | `server/handlers.py:21994`（调用点 `22155-22163`）不校验 `task_refresh`，同一位置可无限刷新，且没有 `refresh_error` 兜底（low） | **确认成立（修复前）** | 当前 `server/handlers.py:22170-22172` 读 `limit=max(1, task_refresh)` 并判 `counts[idx]>=limit`；`22195` 置 `refresh_error=1`。本轮 `career_audit` 的 `e2e second refresh blocked by task_refresh` 与 `e2e blocked refresh keeps list/counts` 均 PASS |

**评审结论状态：** 3 条 findings 均确认成立，且代码/审计已按评审建议修复；但**没有拿到修复后的二次评审 `approved=true`**，因此不能写“评审已最终批准”。

### 6.2 实机复核 issues（5 条）

| # | 实机复核 issue | 是否确认 | 说明 |
|---|---|---|---|
| 1 | `exceptionCount=0` 只对四个名字成立，口径未完全披露；同一份 Unity 日志仍有 145 行 ` E Unity`，含 2 条 `SocketException` | **确认** | 本轮 grep 复核：`logcat.txt` 145 行 ` E Unity`、2 条 `SocketException`（`:1705`、`:7680`）；全量另有 917 条 `DateTimeException`、10 条 `SQLiteConstraintException`、8 条 `SocketTimeoutException` 等。均不在刷新窗口内，但 `exceptionCount=0` 不能读作“全程无任何异常” |
| 2 | evidence 写“09:56:15 force-stop”，实际 `Force stopping` 是 09:55:58.713；09:56:15 是 `Start proc 6334` | **确认** | `logcat_full.txt:6398` 与 `:6741` 原文；属于时间点文案错误，不影响冷重启事实 |
| 3 | `persistsAfterRestart` 只覆盖客户端进程重启（pid 5811→6334）；服务端 pid 37556 在刷新后没有重启 | **确认** | 本轮 `netstat` 仍为 pid 37556；启动横幅 `server_stdout.log:31041` 早于刷新请求 `:31108/31110`。若字段含义包含服务端重启，则未覆盖 |
| 4 | `r24_weekly_bottom.png` 中第 11 行底部被屏幕下沿裁切，单张不能证明列表到第 11 行结束；11 行是跨 4 张截图数出的 | **确认** | 复核方读图结论；我本轮读取了 `r24_restart_task_04`（1–2）、`r24_weekly_01`（3–8）、`r24_weekly_02`（6–11），未重读 bottom 图；11 个不同行与 `handlers.py:132` 的 5189 11 行注释一致 |
| 5 | evidence 中 adb 设备序列/机型、点击坐标“先截图确认”、测试结束 `pidof=6334`/`mCurrentFocus=GameActivity`、`stop_server`/`start_server` 输出、未修改源码/资源/宿主机时间等声明未复核 | **确认（未复核）** | 本轮我也没有执行 adb，无法补充证明；仅能核对 `netstat` 的 pid 37556 与 `server_stdout.log` 启动横幅 |

**实机复核总结：** `confirmed=true` 指的是每日 8 条、刷新、周常 11 三个目标有截图/日志支持；上述 5 条是证据口径或覆盖边界，不是对三个目标的反证。

## 7 未覆盖 / 风险

1. **周常刷新只做不改状态的兜底。** `index_refresh_weekly_quest`（`server/handlers.py:22199-22206`）只返回当前 `_weekly_block`，不替换任务、不改计数；客户端本版本也不发该请求。周常刷新按钮的真实行为未验证。
2. **官方刷新响应样本未抓到。** `refresh_count`/`daily_quest_list` 的“顶层 JSON int 数组”形状来自协议分析（`SuccessJsonHandleData` 0x281d280），不是官方服务器抓包；若官方响应有包裹层或字符串形状，需重验。
3. **服务端重启后的持久化未验证。** 只验证了客户端进程重启；`daily_quest_state.json` 采用临时文件 + `os.replace` 原子写，理论上可跨服务端重启，但没有实测。
4. **`daily_progress="6:8317"` 未实现。** `accomplish_quest_list` 仍为空串，`progress` 全 0；完成 6 条领每日奖的进度/领奖链路不在本轮范围，不能声称每日任务“可完成/可领奖”。
5. **`daily_extract` 总和大于 8 时不会截断。** `_daily_roll` 只规定“不足 8 补足”，未规定超过 8 截断；当前官方配置总和=8，audit 断言通过。若配置被改成总和 >8，列表可能超过 8 条。
6. **`task_refresh` 的服务端上限是 `max(1, config)`。** 当前 config=1；若配置为 0 仍按 1 处理，若配置 >1 则允许更多次。若“配置 0”的预期是禁用刷新，则该语义未实现；当前实现按 1 处理。
7. **未知 `daily_quest_id` 不报错。** 若请求的 id 不在当天列表，`idx=-1`，`_daily_apply_refresh` 返回不变，响应没有 `refresh_error`；正常客户端不会发这种请求，但协议边界未覆盖。
8. **顶层 `weekly_progress` 未在刷新响应中下发。** 协议把它列为 `Contains` 保护的可选键；当前响应只在 `resp["weekly"]["weekly_progress"]` 内提供同名键，顶层没有。缺少顶层键时客户端是否完全正常未实机验证。
9. **`new_quest_id` / `noFresh` 只有服务端兼容分支。** 本客户端不发送、不解析；服务端虽接受 `new_quest_id` 并记录 `noFresh`，但没有真实客户端样本验证这两个字段的语义。
10. **`_weekly_block` docstring 残留历史说明。** `server/handlers.py:22077` 仍提到已删除的 `_quest_block`，只是注释，无代码引用；按“weekly 不动”未改。
11. **`career_audit` 跳过领奖段。** 本轮用 `GF_AUDIT_SKIP_CLAIM=1`，`QuickGetQuestsResourceInMails` 领奖段未跑；完整未跳过运行会写 `mail.json` / `career_claim_ledger.json`，未执行。
12. **实机 evidence 的若干声明未独立复核。** 包括 adb 设备/坐标、`pidof`/`mCurrentFocus`、`stop_server`/`start_server` 输出、未改源码/资源/宿主机时间；我本轮未执行 adb。
13. **截图未清理。** 按“不要删截图”保留 `docs/shots_r24/` 下 28 张 PNG 与 3 份日志；交付后清理流程尚未执行。
14. **测试状态留在运行文件。** `server/data/daily_quest_state.json` 留有 uid `9900001` 的刷新记录（`counts[6]=1`、18→19）；这是运行时状态，不是源码，上线/交付前应确认是否清理。
15. **无 git diff 可证明变更范围。** `D:/claude/gf/gfserver` 不是 git 仓库；只能按移交清单、文件 mtime 与内容核对，无法用 `git diff` 证明“只改了两份源码”。

## 8 文件变更清单

| 文件/目录 | 类型 | 说明 |
|---|---|---|
| `D:/claude/gf/gfserver/server/handlers.py` | 修改 | 新增每日抽签/状态/刷新/周常兜底；mtime `2026-11-04 09:47:28` |
| `D:/claude/gf/gfserver/tools/career_audit.py` | 修改 | 新增 `[daily roll/refresh]` 与 `[daily refresh e2e]`；mtime `2026-11-04 09:48:03` |
| `D:/claude/gf/gfserver/server/data/daily_quest_state.json` | 新增/运行时状态 | 164 字节；uid `9900001` 的 8 条每日列表、计数、刷新记录；mtime `09:55:17` |
| `D:/claude/gf/gfserver/docs/shots_r24/` | 新增证据 | 16 张证据 PNG + 12 张辅助 PNG（共 28 张）；`logcat.txt`（8077 行）、`logcat_full.txt`（14767 行）、`logcat_session1.txt`；未删除 |
| `D:/claude/gf/gfserver/server/logs/requests.log` | 追加 | 本轮 `Index/refreshDailyQuest`、`Index/Quest` 等请求日志；`212539/212541`、`212608` |
| `D:/claude/gf/gfserver/server/logs/server_stdout.log` | 追加 | 启动横幅 `31041-31042`；刷新请求 `31108/31110` |
| `D:/claude/gf/gfserver/server/data/career_claim_ledger.json` | 未改（本轮） | mtime `09:35:14`，早于本轮测试；`GF_AUDIT_SKIP_CLAIM=1` 未写领奖段 |
| `D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_16.md` | 新增 | 本报告（主路径） |
| `D:/claude/gf/docs/WORKFLOW_FIX_REPORT_16.md` | 新增 | 本报告副本（内容相同） |

未改动：客户端、STC 静态表、CDN、`server/data/stc/game_config_info.json`。由于不是 git 仓库，无法用 diff 证明未改其它文件；以上基于移交清单、mtime 与内容核对。
