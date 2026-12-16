# 第 11 轮修复与实机验收报告（R18）

> 生成：2026-11-02　角色：报告员
> 执行环境：Windows 11 / Git Bash / Python 3.14；复跑门槛时 cwd=`D:\claude\gf\gfserver`
> 证据口径：本报告由本轮 ask 的执行材料 + 报告员在当前工作区**亲自复跑/复核**的结果写成。凡标注「本轮执行记录」的，是 ask 提供、但当前环境已无法原样重跑的历史动作（如已完成的抓取、apply、冷启动抓 logcat）；其余命令、文件行号、L1 字段、requests.log 行、截图数值均已在本轮复核，截图目录删除后数值仍保留在正文。截图目录 `docs/shots_r18/` 稍后会被清理，正文只保留文件名与关键数值。
> 路径约定：未特别注明时，代码/数据路径相对 `D:\claude\gf\gfserver`；`.tmp/` 与 `docs/` 相对 `D:\claude\gf`。

---

## 0. 一句话结论

本轮把「演习无限重放」从服务端根因上断掉并用两次冷启动实测确认消失；把 PC 端 16 间 / 560 行宿舍布局成功导入本地移植（551 行摆放 + 9 行收纳，实机抽查 2 间未见白屏/黑屏）；图鉴 M887/93R 仍为 999/纯灰空白，但用「只置空 5005.stc col36」的实验证明该列不是成因并已完整回滚；`py_compile / verify_plan2 / verify_daily / verify_manifest_full` 四项门槛全绿。

---

## 1. 逐条结论与证据

### 1.1 演习循环：已消失（`演习循环消失=true`）

#### 1.1.1 根因与清理动作

残留档为 `trial_exercise_info.trial_id="131"`、`battle_team="6"`，且没有付费会话。客户端冷启动会凭这两个字段恢复一场已结束的演习，进图约 16s 判负；败局分支又不清 `trial_id`，形成无限重放。该口径已写进 `server/handlers.py:18777-18785`。

本轮真执行（本轮执行记录）：

```text
python tools/_r18_clear_trial.py --dry
  当前 trial_exercise_info={"trial_id": "131", "battle_team": "6"}
  付费会话键={}
  计划 131/6 -> 0/0，不写盘

python tools/_r18_clear_trial.py
  备份 sha256=49747ac0f72216ba874d254a0c4df3f41cc3d0b2bc24fc8949c05dc62e81774f
  before sha256=49747ac0…
  after  sha256=dacfae5230196797b87a76a32b40ae11d564ef715ca308f8a002c2ff79f25a7b
  新值 trial_id/battle_team=0/0
```

当前档复核（报告员实跑，2026-11-02）：

```text
l1.json sha256 = 8bea929c5ea7393f3d0360b4c55656505064ab126bdac7fbc5ac1fada9642876
trial_exercise_info.trial_id        = '0'
trial_exercise_info.battle_team     = '0'
trial_exercise_info.start_trial_id  = '131'
trial_exercise_info.team_ids        = '6'
trial_exercise_info.guns_info       = 144 字符（保留）
trial_exercise_info.guns_dps        = 132 字符（保留）
trial_exercise_info.cheat           = '0'
/trial_with_user_info/max_trial     = '139'
l1.changes.log:5304 = 2026-11-02 10:17:18 R18 clear_trial 清残留演习占位 trial_id/battle_team='131'->0/'6'->0
```

> 注意：`l1.json` 现在为 `8bea929c…` 是**宿舍导入之后**的哈希；ask 中 A1 的 `dacfae…` 是宿舍导入之前的同一档。两者都是当时真实状态，且两种状态下 `verify_plan2` 都报告 `L1_UNCHANGED=True`。

#### 1.1.2 新清理规则

- `server/handlers.py:18830-18838`：`not settled and _trial_session_read(d) is None` 时，把 `te["trial_id"]`、`te["battle_team"]` 清回 `"0"`，并记录原值。
- `server/handlers.py:18865`：apply 返回值扩为 5 元组 `(voucher, guns_life, guns_dps, denied, cleared_note)`；`server/handlers.py:18867` 同步解包。
- `server/handlers.py:18873-18874`：`cleared_note` 非空时写 `state.log_note`。
- 胜利分支 `te["trial_id"] = row + 1` 未改（`server/handlers.py` 胜利分支，item62/item63 均覆盖）。

#### 1.1.3 服务端生效

本轮执行记录：`stop_server.bat` 输出 `stopped listener pid 33528 / port 80/443 free`；`start_server.bat` 后 `netstat` 显示 `127.0.0.1:80 LISTENING`，`server_stdout.log` 出现 `gfserver http http://127.0.0.1:80`。

报告员当前复核：

```text
netstat -ano | grep ':80 '  -> TCP 127.0.0.1:80 LISTENING 40352
PID 40352 StartTime         = 2026-11-02 11:58:14
server/handlers.py mtime    = 2026-11-02 11:56:17
```

即当前监听进程的启动时间晚于 handlers.py 的修改时间，加载的是新代码（ask 中的 33528 是更早一次进程；本轮期间又重启到了 40352）。当前 `server/logs/server_stdout.log` 末尾已有重启后的 `Index/home`、`Explore/balance` 等正常请求。

#### 1.1.4 两次冷启动实测

两次均为清空 logcat 后 `force-stop` + `am start`（包 `com.sunborn.girlsfrontline.cn`，GameActivity）。

| 轮次 | 启动 / 主界面确认 | logcat | 关键 controller 行 | `DefenseTrial` 行 | requests.log 窗口 / Trial 匹配 | L1 |
|---|---|---|---|---|---|---|
| CS1 | 10:32:35 / 10:35:15，`cs1_main.png`（2,140,245 B） | `cs1_full.log` 6,204 行，10:32:31.546（第 2 行）–10:36:04.851（第 6,204 行） | `BattleUIDefenseTrialLoadingController:Open` + `BattleUIDefenseTrialResultController:Start` = **0** | **0** | 208670–208727 / **0** | `trial_id='0'`、`battle_team='0'` |
| CS2 | 10:36:16 / 10:38:50，`cs2_main.png`（2,140,245 B） | `cs2_full.log` 6,195 行，10:36:13.047（第 2 行）–10:39:28.959（第 6,195 行） | 同上 = **0** | **0** | 208728–208785 / **0** | `trial_id='0'`、`battle_team='0'`、`team_ids='6'`（`start_trial_id` 仍为 131，属历史字段，未被消费） |

报告员复跑的关键 grep（当前文件仍存在）：

```bash
grep -c 'BattleUIDefenseTrialLoadingController:Open\|BattleUIDefenseTrialResultController:Start' docs/shots_r18/cs1_full.log  # 0
grep -c 'DefenseTrial' docs/shots_r18/cs1_full.log                                                                              # 0
grep -c 'BattleUIDefenseTrialLoadingController:Open\|BattleUIDefenseTrialResultController:Start' docs/shots_r18/cs2_full.log  # 0
grep -c 'DefenseTrial' docs/shots_r18/cs2_full.log                                                                              # 0
sed -n '208670,208727p' gfserver/server/logs/requests.log | grep -c 'TrialExercise'                                              # 0
sed -n '208728,208785p' gfserver/server/logs/requests.log | grep -c 'TrialExercise'                                              # 0
```

`requests.log:208669` 为启动前基线（`heartBeatPacket`），`208670` 起为本次 `ImageConfig` 拉取；窗口内 `endTrialExercise/TrialExercise` 均为 0。

补充（本轮执行记录）：随后图鉴实验冷启动（10:40:01）与回滚后冷启动（11:17:58）期间，L1 `trial_id` 仍保持 `'0'`，无演习结算回写。

#### 1.1.5 代码闸门

报告员实跑：

```text
python tools/verify_plan2.py --item 63
[PASS] 63 R18 防御演习：无会话结算清 trial_id/battle_team（断自动重放） …
TOTAL=1 PASS=1 FAIL=0 SKIP=0
L1_UNCHANGED=True

python tools/verify_plan2.py --item 62
[PASS] 62 R10 防御演习：付费会话计数式（1:1 不变，1:N 发满 N 场） …
TOTAL=1 PASS=1 FAIL=0 SKIP=0
L1_UNCHANGED=True
```

item63 覆盖：无付费会话结算后 `trial_id` 仍为 `"0"`；1:1 败局后 `trial_id/battle_team=0/0` 且会话清空并记 `log_note`；复刻线上残留 131/6 无会话一次结算清零并记原值；反向对照 1:1 胜利仍 `trial_id=132`。注册见 `tools/verify_plan2.py:4674`（TITLES）与 `:4695`（FUNCS）。

### 1.2 图鉴：仍坏（`图鉴结论=still_broken`，`已回滚=true`）

#### 1.2.1 实验设计与「只改 col36」

`tools/_r18_stc_blank_dps.py` 只操作 `5005.stc`，目标行 424（M887）、419（93R），对照行 402（MartiniHenry，col36 本就为空）：

- 0 基列号 36 = `dynamic_passive_skill`（35=`passive_skill`，37=`effect_grid_center`）；列名断言见 `tools/_r18_stc_blank_dps.py:55`。
- 原始 5005.stc 504,620 B，parse→build 往返逐字节一致；补丁后 504,606 B，往返逐字节一致；改动格恰为 `(419,36)` 与 `(424,36)`，402 保持 `''`。
- 除 `5005.stc` 外 250 个 zip 条目逐字节不变（`tools/_r18_stc_blank_dps.py:188` `rebuild_zip` 复核）。
- 备份路径见 `tools/_r18_stc_blank_dps.py:49-50`：`stc_package.zip.bak_r18`、`stc_version.json.bak_r18`。

原包 `status --show`（报告员当前实跑；与 apply 前一致）：

```text
data_version=09a856a5dbbcd78401caca290759b44c
zip=6458754 B sha256=09a856a5…576f78
row 424 'M887'          col36(dynamic_passive_skill)='1011605'
row 419 '93R'           col36(dynamic_passive_skill)='1010603'
row 402 'MartiniHenry'  col36(dynamic_passive_skill)=''
```

apply 输出（本轮执行记录）：

```text
原始 5005.stc parse→build 往返逐字节一致（504620 字节）
补丁后 5005.stc parse→build 往返逐字节一致（504606 字节）
新 data_version=548581b875ed0e5a910c9ee90f5cc8d0
zip_size=6458746
424/419 col36 均置空，402 保持 ''
其它 250 个 zip 条目逐字节不变
```

#### 1.2.2 客户端确实用了置空后的表（不是「没生效」）

```text
requests.log:208814  -> 200 cdn stc_package.zip (6458746B)
requests.log:208845  -> 200 gw Index/home req='{"data_version":"548581b875ed0e5a910c9ee90f5cc8d0",…}'
```

设备端 `/storage/emulated/0/Android/data/com.sunborn.girlsfrontline.cn/files/stc/5005.stc` 拉回比对（报告员实跑）：

```text
5005_device.stc  504606 B  md5=28d01f9ec9ad4cca68c8ca6a0fae4e22  sha256[0:16]=298b24943240dc06
5005_exp.stc     504606 B  md5=28d01f9ec9ad4cca68c8ca6a0fae4e22  sha256[0:16]=298b24943240dc06
两者逐字节相同
```

即客户端下载并落盘的是置空后的 5005.stc，实验确实生效。

#### 1.2.3 结果仍坏：999 / 纯灰空白

原图为 1920×1080；报告员用 PIL 裁出立绘区 (120,260)-(700,960)（580×700）后统计：

| 图 | md5 | 立绘区 mean RGB | std | distinct |
|---|---|---|---|---|
| `m887_open.png` | `bb2e3110fc8d45afa20d87ce03cfcf39` | `[225.1, 225.1, 225.1]` | `[25.3, 25.3, 25.3]` | 231 |
| `m887_5s.png` | `bb2e3110fc8d45afa20d87ce03cfcf39` | `[225.1, 225.1, 225.1]` | `[25.3, 25.3, 25.3]` | 231 |
| `93r_open.png` | `ed654a1c9153d748db89796073bd4e8d` | `[225.1, 225.1, 225.1]` | `[25.3, 25.3, 25.3]` | 231 |
| `93r_5s.png` | `ed654a1c9153d748db89796073bd4e8d` | `[225.1, 225.1, 225.1]` | `[25.3, 25.3, 25.3]` | 231 |
| 对照 `s93b.png`（正常 M9 同区域） | — | `[161.1, 145.9, 140.3]` | `[75.2, 78.4, 77.2]` | 63,733 |

open 与等待 5s 后 md5 完全相同，说明画面稳定、不是加载中；M887 与 93R 的纯灰数值完全一致。本轮执行记录还记录编号显示 999、无阵营底——即置空 col36 后问题形态未发生任何变化。

#### 1.2.4 断链点未变

```text
m887_logcat.log:215  11-02 11:09:34.723  [Error]NullReferenceException
m887_logcat.log:216  GunStateExtraInfoController.Extra ()
m887_logcat.log:217  GunStateRightSideController.InitView ()
m887_logcat.log:218  GunStateController.InitData (LoadLevel loadLevel, GF.Battle.Gun gun, GunInfo gunInfo, IllustratedBookGunInfo bookGunInfo, …)
m887_logcat.log:219  IllustratedBookCharacterListLabelController.OpenNewGunState ()

93r_logcat.log:40  11-02 11:16:58.478  同一条链
```

两份日志中 `M887_big` / `93R_big` / `LoadBigPic` 的 grep 均为 **0** 次（报告员复跑），说明代码根本没走到大图加载分支；断链点在 `GunStateExtraInfoController.Extra` 内部，而不是大图资源加载。

#### 1.2.5 回滚与当前线上状态

```text
python tools/_r18_stc_blank_dps.py rollback
  还原后 zip sha256=09a856a5dbbcd78401caca290759b44cc2f9db312d6e96642127199515576f78
  data_version=09a856a5dbbcd78401caca290759b44c
  zip_size=6458754

rollback 后 status:
  row 424 col36='1011605'、row 419 col36='1010603'、row 402 col36=''
  data_version==sha256(zip)[:32]=True
```

客户端重新拉旧包（本轮执行记录）：

```text
requests.log:209121  -> 200 cdn stc_package.zip (6458754B)
requests.log:209149  -> 200 gw Index/home req='{"data_version":"09a856a5dbbcd78401caca290759b44c",…}'
```

设备端 5005.stc 回到 504,620 B、md5 `cd5e2a514d1d24ced6be4e2f8f54e5cb`；报告员复核当前 `stc_package.zip` 内 `5005.stc` 同样为 504,620 B、md5 `cd5e2a…`，与 `5005_after_rb.stc` 逐字节相同（当前 zip sha256=`09a856a5…`）。线上当前是原包，不是实验包。

**结论：col36（`dynamic_passive_skill`）不是 999/纯灰的成因。** 只改这一列、客户端确实用了改后的表，结果完全不变；对照行 402 也同样无变化。

### 1.3 宿舍导入：已应用（`applied=true`，`dryRunOk=true`）

#### 1.3.1 PC 内存抓取（16 间 / 560 行）

本轮执行记录：ctypes `ReadProcessMemory` 扫描 `GrilsFrontLine.exe`（PID 37144，仍运行）：`OpenProcess(PROCESS_QUERY_INFORMATION|PROCESS_VM_READ)` + `VirtualQueryEx` 遍历 2,130 个 committed readable 区域（2,168.7 MB），搜索 ASCII/UTF-8 与 UTF-16LE 的 `furniture_with_user_info`。找到 6 份逐字节相同的 UTF-16LE 副本（SHA-256[0:16]=`2d8b9433c68ca21e`），地址：

```text
0x210d208877c  0x210d219679a  0x210d21f87a4
0x210d2b1377c  0x210d2b757a4  0x210d32bb7a4
```

报告员从落盘的 `.tmp/r18_extract_out.txt` 复核：

```text
copies=6，每份 rows=2949、enc=utf16、hash=2d8b9433c68ca21e、arr_len=198172
best.data rows=2949，unique ids=2949
dorm 分布：0:2389，1:58，2:47，3:82，4:35，5:49，6:38，7:32，8:40，9:32，10:35，101:13，102:14，103:14，104:14，105:32，106:25
dorm=0 的 2389 行全部 x=0、y=0
placed（dorm>0）= 560
```

抓取产物：

```text
.tmp/r18_pc_dorm_capture.json  9,482 B  md5=4e020b23db153647f6d4b1c1630006d4  sha256=11c0f8972e77d1dc77954f2262d4185c98a17c6df14e93ad0adc0ebd96f99337
.tmp/r18_pc_dorm_capture.txt   1,922 B
```

报告员对 560 行逐行校验：

```text
16 个房号：1-10、101-106
总行数 560，distinct (room,furniture_id,x,y)=560
furniture_id 不在 furniture.json(3107 行) 的：0
坐标/类型违规：0
  floor 类型 101/102/201/202/203/299：y<=13
  wall 类型 301/302/303：y<=18
  x<=33
```

抓取信封（本轮执行记录）：`{"info":{"user_id":"2184747",…,"dorm_id":"1"}}`；报告员在 l1 中复核到 `user_id=2184747` 的标量共 4,430 处（`mission_with_user_info` 2,425/2,431 行、`org_department_info` 8/8 行等），与抓取账号一致。注意 `user_info.user_id` 当前是 `9900001`（本地移植账号），历史行仍保留官方 UID。

已知抓取缺口（本轮执行记录 + 文件复核）：

1. 2,389 行 `dorm=0`（全部 x=0,y=0，收纳库）故意未放入房间；文件里是 560 行已摆放数据，不是完整 2,949 行。
2. 101-106 是备用宿舍（`user_info.maxdorm_spare=106`），本轮包含 112 行（13+14+14+14+32+25）；`handlers.py:341` 的 `DORM_ROOMS=10` 只是读不到 `maxdorm` 时的兜底（当前 `maxdorm=11`），但备用房是否被客户端渲染未实测，必要时过滤 101-106。
3. 家具过滤用的是服务端 3,107 行 `furniture.json`；`handlers.py:334` 注释说明客户端静态家具表是 5,071 行，本地没有该表，无法直接检查「不在 5,071 表」；不过 2,949 个 id 在 3,107 行表中 0 缺失。
4. 0x210C2F38768 的一份 ASCII/UTF-8 副本在第 50 字符处截断、JSON 解析失败，已丢弃，改用 6 份干净 UTF-16 副本。
5. 输出行只有 `[furniture_id, x, y]`，不含每行实例 `id`（原始抽取保留在 `.tmp/r18_extract_out.txt`）。
6. 没有截图/屏幕级验证；全部证据是文本/内存。

#### 1.3.2 导入结果（560 行 → 551 摆放 + 9 收纳）

`tools/r18_dorm_import.py` 走 `state.mutate` 写档；`l1.changes.log` 记录：

```text
5308  2026-11-02 11:29:19 r18_dorm_import --apply rooms=16 rows=560
5313  2026-11-02 11:57:31 r18_dorm_import --restore from l1.json.bak_r18_dorm
5314  2026-11-02 11:57:50 r18_dorm_import --apply rooms=16 rows=560
5315  2026-11-02 12:01:39 r18_dorm_import --restore from l1.json.bak_r18_dorm
5316  2026-11-02 12:01:40 r18_dorm_import --apply rooms=16 rows=560
```

当前 `l1.json` 复核：

```text
furniture_with_user_info 总行数 3202（导入前 .bak_r18_dorm 为 2642，净 +560）
实例 id 3202 个，全部唯一；id 最大 3788；furniture_id_seq=3788
```

与 `.bak_r18_dorm` 逐行 multiset 比对：新增 566 条 / 移除 6 条（6 条旧实例被复用改址），净值 +560。560 条抓取行的落位：

```text
551 条摆放在 1-10、101-106（dorm>0）
  9 条净新增转入收纳库（dorm=0, x=-1, y=-1；另有 6 条旧实例被复用改址，故 multiset 差为 +566/-6），保留所有权：
     房1: 20000, 20019, 20127, 20168, 11602, 20176
     房2: 20176
     房3: 2096
     房5: 20019
```

每间房最终行数 = 抓取行数 - 收纳 + 2 条默认 204/207（地板/墙纸）：

| 房号 | 抓取 | l1 最终 | 说明 |
|---|---:|---:|---|
| 1 | 58 | 54 | -6 收纳 +2 默认 |
| 2 | 47 | 48 | -1 +2 |
| 3 | 82 | 83 | -1 +2 |
| 4 | 35 | 37 | +2 |
| 5 | 49 | 50 | -1 +2 |
| 6 | 38 | 40 | +2 |
| 7 | 32 | 34 | +2 |
| 8 | 40 | 42 | +2 |
| 9 | 32 | 34 | +2 |
| 10 | 35 | 37 | +2 |
| 101 | 13 | 15 | +2 |
| 102 | 14 | 16 | +2 |
| 103 | 14 | 16 | +2 |
| 104 | 14 | 16 | +2 |
| 105 | 32 | 34 | +2 |
| 106 | 25 | 27 | +2 |

另外，房 11 不在抓取中，但 l1 里原有 2 条 204/207（`id=3212/3213`，`.bak_r18_dorm` 中也存在）；因此按房号统计的 l1 总摆放行数为 583（16 间）+2（房 11）=585。

报告员实跑 `python tools/r18_dorm_import.py --dry`（幂等复核）：

```text
total rows: 3202 -> 3202 (+0 new)
same-layer cell conflicts: 0
exact duplicate (room,fid,x,y) rows: 0
quarantined to storage: 0
missing required 204/207 rows: 0
furniture_id_seq: 3788 -> 3788
16 间均为 [already imported, skipped]
DRY RUN: 未写入 l1.json
```

#### 1.3.3 实机抽查（MuMu 127.0.0.1:16384，1920×1080）

重启客户端后抽查 2 间（报告员对截图重新做像素统计；截图文件均为 1920×1080）：

| 房间 | 截图 | 全帧 mean RGB | distinct | near-white | near-black |
|---|---|---|---:|---:|---:|
| 1（最终 54 行，含 204/207） | `docs/shots_r18/r18_dev_30_final_room1b.png` | `(119.6, 114.8, 107.3)` | 551,023 | 3.42% | 14.6% |
| 3（抓取 82 行，最终 83 行，含 204/207） | `docs/shots_r18/r18_dev_28_room3_diag.png` | `(100.0, 96.4, 86.7)` | 480,738 | 2.33% | 15.75% |

> 统计口径：near-white = 三通道最小值 >240；near-black = 三通道最大值 <15。ask 记录的另一口径为 room1 distinct=40,317 / near-white=1.26% / near-black=14.18%，room3 为 37,385 / 1.10% / 15.5%，均值与上表一致；两种口径都说明不是纯白房/纯黑房。

本轮执行记录：客户端 `Friend/dormInfo` 回 `dorm_id=1` / `dorm_id=3`，当前 PID logcat 0 条 `NullReferenceException`，家具实例化正常。第 3 间截图是临时把 `Friend/dormInfo` 默认房号设为 3 时拍摄；`server/handlers.py:969` 已还原为 `"1"` 并重启服务端（当前 handlers.py mtime 11:56:17，进程 40352 启动于 11:58:14）。

> 局限：该帧的 logcat 未在当前工作区找到独立文件，报告中「0 条 NRE」是本轮执行记录，报告员无法在当前工作区复核。

#### 1.3.4 宿舍限制

9 件合法 spine 家具（房1 20019/20127/20000/20168/11602/20176；房2 20176；房3 2096；房5 20019）因客户端 spine AB 缺失，触发 `DormFurniturePieceController.StopAnim` NRE 并卡宿舍加载（本轮执行记录：logcat 11:37:23.821 的 crashLog context 点名 `2021SummerActivity_Booth` / `202404Activity_fountain`）。已转入收纳库保留所有权、未删除；因此 560 行导入中 551 行摆放、9 行收纳。该 logcat 未在当前工作区找到，报告员无法复核具体行。

位置未逐件目视比对；数据层逐格 multiset 与抓取一致，客户端按保存坐标实例化。

### 1.4 门槛：全绿

报告员在当前工作区实跑（cwd=`D:\claude\gf\gfserver`）：

| 检查 | 命令 | 输出 | 退出码 |
|---|---|---|---|
| 语法编译 | `python -m py_compile server/handlers.py tools/verify_plan2.py tools/_r18_clear_trial.py tools/_r18_stc_blank_dps.py` | `PY_COMPILE_OK (4 files)` | 0 |
| item63 | `python tools/verify_plan2.py --item 63` | `TOTAL=1 PASS=1 FAIL=0 SKIP=0`、`L1_UNCHANGED=True` | 0 |
| item62 | `python tools/verify_plan2.py --item 62` | `TOTAL=1 PASS=1 FAIL=0 SKIP=0`、`L1_UNCHANGED=True` | 0 |
| 全量回归 | `python tools/verify_plan2.py` | `TOTAL=67 PASS=59 FAIL=0 SKIP=8` | 0 |
| 日常表 | `python tools/verify_daily.py` | `Ran 46 tests … OK` | 0 |
| 全量清单 | `python tools/verify_manifest_full.py` | `查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0` | 0 |

全量回归的只读性哈希（报告员实跑）：

```text
SHA256_BEFORE l1.json            8bea929c5ea7393f3d0360b4c55656505064ab126bdac7fbc5ac1fada9642876
SHA256_AFTER  l1.json            8bea929c5ea7393f3d0360b4c55656505064ab126bdac7fbc5ac1fada9642876
SHA256_BEFORE l1.changes.log     402423b29acdfda1f26d9bb142693fe5295ba9b299048f0760a044b0ab5e1d60
SHA256_AFTER  l1.changes.log     402423b29acdfda1f26d9bb142693fe5295ba9b299048f0760a044b0ab5e1d60
SHA256_BEFORE battle_state.json  3b1b46829f66d790ac95443148549962b5a142cf2a133386eed73018f66ff295
SHA256_AFTER  battle_state.json  3b1b46829f66d790ac95443148549962b5a142cf2a133386eed73018f66ff295
```

门槛中的 `trial_id=0`、`battle_team=0` 已由报告员直接读档确认（见 1.1.1）。`verify_plan2` 的 TOTAL 由 66 增至 67，是新增 item63 所致。

> 哈希差异说明：ask 中 A1 的全量回归记录 `l1.json=dacfae…` 是**宿舍导入前**；报告员当前复跑得到的 `8bea929c…` 是**宿舍导入后**。两次运行都报告 `L1_UNCHANGED=True`，差异来自 560 行宿舍导入，不是回归写档。

---

## 2. 改了什么

以下路径相对 `D:\claude\gf\gfserver`。

| 文件 | 行号 | 改动 |
|---|---|---|
| `server/handlers.py` | 18777-18785 | `mission_end_trial_exercise` 文档补「空闲态清理」口径：`settled=False` 且会话不存在时清 `trial_id/battle_team`；胜利 `row+1` 语义不变 |
| `server/handlers.py` | 18825-18838 | `_trial_session_consume` 之后新增清理：`not settled and _trial_session_read(d) is None` → `te["trial_id"]="0"`、`te["battle_team"]="0"`，记录原值 |
| `server/handlers.py` | 18865-18874 | apply 返回值由 4 元组扩为 5 元组 `(voucher, guns_life, guns_dps, denied, cleared_note)`；`state.mutate` 解包同步；`cleared_note` 非空时 `state.log_note` 追加 |
| `tools/_r18_clear_trial.py` | 新建 156 行 | 全走 `state.mutate`；`:41` 备份 `l1.json.bak_r18`（已存在则保留最早那份）；`--dry` 只打印；`--restore` 只还原 `trial_exercise_info` 的 `trial_id/battle_team`，保留 `start_trial_id/team_ids/guns_info/guns_dps/cheat/trial_with_user_info` |
| `tools/verify_plan2.py` | 4235-4252 | item62 的「会话耗尽后重放」探针：把「4 胜 `trial_id` 与 `max_trial` 同步」断言移到探针之前；探针后按新口径断言 `trial_id/battle_team` 清 0、不发奖 |
| `tools/verify_plan2.py` | 4534-4609 | 新增 item63：无付费会话结算后 `trial_id` 仍为 `"0"`；1:1 败局后 0/0 且会话清空并记 `log_note`；复刻 131/6 无会话一次结算清零并记原值；1:1 胜利仍 `trial_id=132` |
| `tools/verify_plan2.py` | 4674 / 4695 | item63 注册进 `TITLES` / `FUNCS` |
| `tools/_r18_stc_blank_dps.py` | 新建 349 行 | `status/apply/rollback`（另支持 `show` 与 `--show`）；`:49-50` 备份 `stc_package.zip.bak_r18` / `stc_version.json.bak_r18`；`:139` `patch_blob`（列名断言 + 行 424/419/402 + 两次 parse→build 往返 + 逐格确认只改 424/419 的 col36、402 不动）；`:188` `rebuild_zip`（除 5005 外 250 个条目逐字节复核，原子替换）；`:286` apply；`:303` rollback |
| `tools/r18_dorm_import.py` | `:48` 备份、`:645` apply、`:729` restore | 宿舍导入工具（`--dry/--apply/--restore`），本轮用于 16 间 / 560 行导入；写档全走 `state.mutate` |
| `server/handlers.py` | 969 | `Friend/dormInfo` 默认房号从临时值还原为 `"1"` |

清理/实验期间产生的备份与产物：

```text
server/content/player/l1.json.bak_r18              sha256=49747ac0f72216ba874d254a0c4df3f41cc3d0b2bc24fc8949c05dc62e81774f（131/6，2642 行）
server/content/player/l1.json.bak_r18_dorm         sha256=f1579ece0c834d3f7070e21256ebed78228c4a1b0c3f32339f3baa065f7126ca（0/0，2642 行）
server/data/cdn/stc_package.zip.bak_r18            sha256=09a856a5dbbcd78401caca290759b44cc2f9db312d6e96642127199515576f78
server/data/cdn/stc_version.json.bak_r18           sha256=5ed0e7ed60b9f8f51505706fd2003a936caba57e84ea1ccc9b6fdce20840b6a4（updated_at=1793153076 / 2026-10-28 10:04:36）
```

---

## 3. 明确未覆盖与下一步

### 3.1 图鉴仍坏：下一层查什么

已证明：**col36 不是成因**。下一层不要再改 col36；按以下顺序查：

1. **反汇编 `GunStateExtraInfoController.Extra` / `GunStateRightSideController.InitView`**。当前堆栈所有帧都是 `<00000000000000000000000000000000>:0`，没有行号；需要 Il2CppDumper / `dump.cs` 还原 `Extra()` 里被解引用的字段。NRE 在 `Extra()` 内部，`InitView()` 只是调用者。
2. **确认图鉴列表用的是哪张静态表**。`GunStateController.InitData(..., IllustratedBookGunInfo bookGunInfo, ...)` 的 `bookGunInfo` 来自 `IllustratedBookCharacterListLabelController.OpenNewGunState()`；要确认它读的是 5005 还是 5006/5105 等其它表。本轮只改了 5005，若列表实际读另一张表，5005 改对也不会影响 999。
3. **逐列对比 5005 行 424/419**。col36 已排除；下一批重点列：`id`、`name`、`en_name`、`code`、`character`（M887=`gun-60000424`，93R=`gun-60000419`）、`gun_detail_bg`（M887=`nation_US`，93R=`nation_Italy`），以及 999 这个哨兵值是在哪里生成的。对照客户端自己的静态表或 PC 官方 5005。
4. **查大图/Spine 资源**。`gun-60000424` / `gun-60000419` 的大图、Spine AB 是否在清单中；但两份 logcat 中 `M887_big` / `93R_big` / `LoadBigPic` 均为 0 次，说明大概率还没走到资源加载，先查 1-3 更优先。
5. **确认 5005 的表形**：当前 675 行 × 63 列；客户端是否期望另一个行数/列数或另一版表（例如 5005 与 5105 的分工）。如果表本身解析错位，`bookGunInfo` 会构造失败并触发 NRE。

### 3.2 宿舍未覆盖

- 只实机抽查了房 1 和房 3；房 2、4-10、101-106 未逐间目视。需要用户/下一轮逐间进入宿舍截图，重点看是否白屏、是否卡 `DormFurniturePieceController.StopAnim`。
- 9 件 spine 家具在收纳库，未在房间显示；如果要求显示，需要补客户端缺的 spine AB（`2021SummerActivity_Booth` / `202404Activity_fountain` 相关），否则维持收纳。
- 101-106 备用宿舍是否被客户端渲染未实测；若客户端不支持，导入数据中应过滤 101-106（当前包含 112 行）。
- 位置未逐件目视比对；数据层 `(room,furniture_id,x,y)` multiset 与抓取一致，但客户端实际摆位仍建议抽查。
- 房 11 的 2 条 204/207 是导入前既有数据，不是本轮抓取内容；若要求「只保留抓取房间」，需另行清理。

### 3.3 PC 抓取未覆盖

- 2,389 行 `dorm=0` 收纳库数据未写入房间；如需完整 2,949 行，需要把这部分也导入 `furniture_with_user_info`（当前只导入 560 行已摆放）。
- 客户端 5,071 行静态家具表本地不可得；只验证了 3,107 行服务端表，2,949 个 id 全部存在。
- 0x210C2F38768 的 ASCII 副本截断，未使用；结论基于 6 份 UTF-16 副本。
- 没有屏幕级验证；抓取结论全部是内存/文本证据。

### 3.4 服务端/工具未覆盖

- `tools/_r18_clear_trial.py --restore` 未做实机写档验证（会把 131/6 写回），仅实现并通过编译；不要在生产档上随意执行。
- `stc_version.json` 的 `updated_at` 当前实测为 `1793589465`（2026-11-02 11:17:45，rollback 时间），与 ask 遗留说明中的 `1793586011` 不一致；`data_version`/`zip_size` 均为原值。以当前实测为准。
- 宿舍 9 件 spine 家具的 NRE logcat 未在当前工作区找到对应文件，报告中「11:37:23.821 / 2021SummerActivity_Booth / 202404Activity_fountain」来自本轮执行记录，无法在当前工作区复核。
- 实机房 1/房 3 的「0 条 NRE」同样来自执行记录，对应 logcat 未在当前工作区找到。
- 本轮没有重跑 `stop_server.bat` / `start_server.bat` 原脚本；只复核了当前监听进程 40352 的启动时间与 handlers.py mtime。若再次重启，需确认新进程启动时间晚于代码 mtime。

### 3.5 门槛未覆盖

无。四项门槛均由报告员在当前工作区实跑通过；ask 中的 `stop/start` 脚本输出属于执行记录，未原样重放。

---

## 4. 回滚方法

### 4.1 STC 图鉴实验（当前已回滚）

```bash
cd D:\claude\gf\gfserver
python tools/_r18_stc_blank_dps.py status --show   # 先确认当前行值/哈希
python tools/_r18_stc_blank_dps.py rollback        # 从 stc_package.zip.bak_r18 / stc_version.json.bak_r18 还原
python tools/_r18_stc_blank_dps.py status --show   # 复核 424='1011605'、419='1010603'、402=''
```

当前状态已恢复原包：zip sha256=`09a856a5…576f78`，`data_version=09a856a5dbbcd78401caca290759b44c`，zip 内 5005.stc 504,620 B、md5 `cd5e2a…`。`rollback` 会同时 `write_version`，客户端会按原 `data_version` 重下旧包。

### 4.2 演习残留（按需，谨慎）

```bash
cd D:\claude\gf\gfserver
python tools/_r18_clear_trial.py --dry       # 只打印
python tools/_r18_clear_trial.py --restore   # 只把 trial_id/battle_team 还原成 .bak_r18 里的 131/6
```

`--restore` 只改 `trial_exercise_info` 的两个字段，不整档覆盖；**未做实机写档验证**。执行后会重新引入 131/6 的自动进图风险，除非同时回滚 handlers.py 的新清理规则；不建议在生产档上执行。

### 4.3 宿舍导入（整档回滚）

```bash
cd D:\claude\gf\gfserver
python tools/r18_dorm_import.py --restore
```

`:729` 的 `cmd_restore` 从 `l1.json.bak_r18_dorm` 整档还原（备份 sha256=`f1579ece…`，2,642 行，`trial_id=0/battle_team=0`），会撤掉 560 行宿舍导入；因为它走 `state.mutate`，会写 `l1.changes.log`。注意这是**整档**还原：如果之后还有其它 L1 变更，也会一并回滚到该备份时点。

### 4.4 备份清单

```text
server/content/player/l1.json.bak_r18          sha256=49747ac0…81774f（131/6）
server/content/player/l1.json.bak_r18_dorm     sha256=f1579ece…f7126ca（0/0，导入前）
server/data/cdn/stc_package.zip.bak_r18        sha256=09a856a5…576f78（原包）
server/data/cdn/stc_version.json.bak_r18       sha256=5ed0e7ed…0840b6a4（原版本文件）
```

当前线上：`l1.json` sha256=`8bea929c5ea7393f3d0360b4c55656505064ab126bdac7fbc5ac1fada9642876`；`stc_package.zip` sha256=`09a856a5dbbcd78401caca290759b44cc2f9db312d6e96642127199515576f78`（原包）；`trial_id='0'`、`battle_team='0'`。

---

## 附：本轮关键结论速查

| 条目 | 终态 | 一句话证据 |
|---|---|---|
| PC 宿舍抓取 | ok=true，16 间 / 560 行 | 6 份 UTF-16 副本 hash `2d8b9433c68ca21e`；2,949 行 / 2,949 唯一 id；560 行 0 缺失 id、0 坐标违规；JSON md5 `4e020b23…0006d4` |
| 服务端准备 | trialCodeFixed=true、l1Cleared=true | `trial_id/battle_team 131/6→0/0`；备档 sha `49747ac0…`；item62/63 PASS |
| 演习循环 | 消失=true | CS1/CS2 controller=0、DefenseTrial=0、Trial 请求=0、L1 0/0；当前服务进程 40352 晚于 handlers mtime |
| 图鉴 | still_broken，已回滚=true | 客户端确实用了 6458746 B 实验包（5005 md5 `28d01f…`），仍 999/纯灰；col36 排除；当前 zip 原包 `09a856a5…` |
| 宿舍导入 | applied=true，dryRunOk=true | 净 +560 行；551 摆放 + 9 收纳；房1/3 实机非白非黑；dry run +0 |
| 门槛 | 全绿 | py_compile=0、verify_plan2=0（67/59/0/8）、verify_daily=0（46 tests）、manifest=0（6321/0） |
