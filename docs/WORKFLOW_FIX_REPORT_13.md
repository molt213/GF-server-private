# WORKFLOW_FIX_REPORT_13

- 生成时间：2026-11-02 20:53（+0800）
- 工作区：`D:\claude\gf\gfserver`
- 本轮输入：`builds[0..2]` 均 `ok=true`，`gateOk=true`，`serverAcc.ok=true`，`device.ok=true`，`review.ok=false`（12 条 findings）
- 本报告的证据分级：
  - **【输入】**：由本轮 build / serverAcc / device / review 材料提供，报告员未重跑。
  - **【复跑】**：报告员在 2026-11-02 20:40–20:53 实际执行并记录退出码/输出。
  - **【读码】**：报告员读取当前工作树文件所得，行号是 20:53 快照；`server/handlers.py` 在本轮会话中被并行修改过，行号相对 build 材料有漂移，定位以函数名为准。

---

## 1. 结论

四项改动均已落盘；第 1、2、3 项有实机证据，第 4 项只有服务端脚本验收，没有进游戏领取奖励邮件的实机证据。

| # | 项目 | 完成度 | 结论 | 主要证据 |
|---|---|---|---|---|
| 1 | 图鉴人形详情页技能图标白块 | **完成** | `sprites_ui` 补 29 条 skillicon 精灵行，29 个 Skill prefab 行填 `hasCodes` 592083..592111，`resVison` 190225→190226。安装文件与“从备份确定性重建”的结果逐字节相同。实机 M887/93R 技能图标不再是白块。 | 【复跑】`fix_skill_icons.py --dry` 29/29；重建文件 sha256 相同；`verify_manifest_full` 6321/6321；【输入】device 用例 1 截图/像素/`requests.log:210594,210600` |
| 2 | 云图回廊随机地格 / 每局种子 / 模拟作战 AP | **完成** | 随机事件只发 5..20 正数；每局 `mission_start` 取新 seed，13 处响应字面量统一走 `_battle_seed()`；`if_emergency==2` 的模拟作战 AP 为 0 仍可移动，普通关卡 AP 不足返回 `行动点数不足`。 | 【复跑】代码读检 + `py_compile`；【输入】serverAcc 用例 1/2 实际 HTTP，device 用例 2 三个随机格 +5/+11/+15 与胜利结算 |
| 3 | 全关卡胜负条件归一 | **完成** | 1205 个可开战非灰域 mission 中改写 597 关：占点 192、保留 win_type 462、1305 兜底 421、1402 兜底 130；5016.json 与 zip 内 5016.stc 3986×95 全表逐格一致。 | 【复跑】`audit_mission_win.py` exit 0，`normalize --dry-run` 改动 0（幂等）；【输入】serverAcc 用例 2/3/5，device 用例 3 的 13-1 胜利条件回归 |
| 4 | 活动关首胜奖励邮件 | **代码与数据完成，验收不完整** | 237 组 / 530 关 tier 表落地，EX/UX 首胜按组发低 tier 奖励；服务端脚本验收 3 封邮件、二次首胜 0 封、账本幂等。但 4 关 `prize_id=0` 永久不发；review 列出的 25 个 1404 活动关未实机（当前 3 关已含非 1404 条件）；`mail.json` 不可写时首胜会永久丢失。review 的高危 #1（31 个 fairy-only 空包）在当前树已修复，但未实机领取。 | 【复跑】`audit_mission_rewards.py` PASS、31 个 fairy-only 包函数级复核；【输入】serverAcc 用例 4；【读码】`handlers.py:18059-18330` |

一句话结论：**四项代码改动均已完成并落地，1/2/3 有实机闭环；第 4 项只到服务端脚本层，奖励邮件未在客户端点开验证，且有 4 关永久无奖与 mail 缺失即永久丢奖的已知边界。**

---

## 2. 根因与改动

### 2.1 图鉴技能图标白块

**根因链（【读码】`tools/fix_skill_icons.py:1-40` 文档 + build 材料）：**

1. `resource_prefab` 包中 `Assets/Resources/DaBao/Pics/Icons/Skill/*.prefab` 共 29 行 `hasCodes` 为空（hashCode 579969–579997，含 `M887Skill.prefab`）。
2. 客户端靠 `hasCodes` 预加载跨包依赖；为空 → 不加载 `spritesui.ab`。
3. prefab 内 `Image.m_Sprite` 是 `fileID=2` 的跨包 PPtr，目标 `sprites_ui` 未加载 → sprite 为 null → Unity 画成白块。
4. 同时 `sprites_ui` 的 `assetAllRes` 只有 819 条，包内 `container→Sprite` 有 848 条，缺的 29 条正好是 `assets/sprites/ui/icon/skillicon/*.png`。

**改动：**

- 新增 `tools/fix_skill_icons.py`：复用 `tools/trim_manifest.py` 的 `parse/serialize`，包查找照 `tools/fix_cardbg_hascodes.py` 的 `find_bundle_file`，壳读取照 `tools/fix_spine_hascodes.py` 的 `load_shell_raw`；没有另写序列化。
- `server/data/cdn/ResConfigLocal`：
  - `assetAllRes` 行数 99,121 → 99,150（+29）。
  - `sprites_ui` 行数 819 → 848（+29）。
  - 29 个 `resource_prefab` Skill prefab 行 `hasCodes`：`[]` → `[592083..592111]`，共 29 个码，新码全表唯一、非 0。
  - `resVison`：`190225` → `190226`（字符串字段，按十进制 +1）。
  - 文件大小：3,460,185 → 3,460,498 字节（+313）。
  - sha256：`8c8ad62f8dd1e13b760e2c52fa87a796f0e16be7e5f8c0fe26fae84446f47b57`。
- 备份：`server/data/cdn/ResConfigLocal.pre_skillicon.bak`，3,460,185 字节，sha256 `e4bac176566bd605299e2c57a9b7749040fc1ab8345f938f32d9867b3df0a938`。
- 新增 29 行的字段口径：`pathKey` 目录沿用兄弟行 `Assets/Sprites/UI/Icon/SkillIcon`（清单中大小写唯一），`resName` 为文件名，`abName=sprites_ui`，`prefabName=""`，`packing=False`，`hasCodes=[]`。

**确定性复核（【复跑】）：**

- 对备份执行 `python -I tools/fix_skill_icons.py --in-shell server/data/cdn/ResConfigLocal.pre_skillicon.bak --dry`，退出 0，关键输出：
  ```
  包 vlJPhKABKyPLKQua55edvbNGy4ymX5FLOiSq1H2X1FdN4Atz6opMQgPOBKDLspritesui.ab：container→Sprite 848 条；清单 assetAllRes 819 条
  差集：包里有/清单无 = 29；清单有/包无 = 0
  hasCodes 为空的 Skill prefab 行：29 条
  prefab 校验：29/29 全部 Image.m_Sprite fileID=2 且 pathID 命中精灵
  新码范围 592083..592111，共 29 个，全表唯一且非 0
  resVison: 190225 -> 190226
  dry run：未写文件
  ```
- 对备份执行 `--out` 重建到临时文件，结果与安装文件逐字节相同：
  ```
  8c8ad62f8dd1e13b760e2c52fa87a796f0e16be7e5f8c0fe26fae84446f47b57  /tmp/rescfg_verify.bin
  8c8ad62f8dd1e13b760e2c52fa87a796f0e16be7e5f8c0fe26fae84446f47b57  server/data/cdn/ResConfigLocal
  CMP_EXIT=0
  ```
- 行级 diff（【复跑】解析备份与当前文件）：`rows 99121 -> 99150 delta 29`，`added 29 removed 0`，`hasCodes changes 29`，`other field diffs 0`，`scalars equal except resVison True`，`clientVison` 不变，尾字节相同。

> 注意：build 材料中“unique codes: 99150”无法复现。报告员解析到 99,150 行、144,596 个 code 值、43,462 个唯一 code 值（多码行 22,837 行）。29 个新码本身唯一且非 0，这才是本项的关键约束。详见 §6.3。

### 2.2 云图回廊随机地格、种子与模拟作战 AP

**根因与改动（【读码】当前 `server/handlers.py`）：**

| 问题 | 根因 | 改动（当前行号） |
|---|---|---|
| 随机地格出现负数/`+-` 面板 | 旧事件表包含负值分支 | 【复跑】旧日志仍保留 `{"mp": -5}`（`server/logs/server_stdout.log:28371`、`:28662`），是修复前负值的直接证据。`_random_event_for_spot`（15295）只保留 `5..20`：`RANDOM_EVENT_RES_MIN/MAX` 15263-15264，`amount` 15318-15319；负值分支已删除。`_apply_random_event_wallet`（15377）落账前 `max(0, val)` 钳 0（15384-15391）。 |
| 同一局随机结果不稳定 / 响应里 seed 写死 | 13 处响应字面量用固定种子 | 新增 `_battle_seed()`（15268），读 `_BATTLE["seed"]`，坏值回退 `RANDOM_EVENT_SEED_FALLBACK=20261003`（15265）。13 个调用点：15853、15896、15919、15935、15963、15994、16291、16329、16492、16509、19722、20166、20987。 |
| 每局种子相同 | `mission_start` 没有按局取种 | `mission_start`（19467）在构造 `spot_act_info` 之前执行 `_BATTLE["seed"] = secrets.randbelow(2**31-1) or 1`（19570）；行内 seed 与随机事件同源。 |
| 模拟作战 AP=0 时无法移动 | `mission_team_move` 统一 AP 闸门 | `mission_team_move`（19792）：`sim_mode = if_emergency==2`（19818）；`if ap < BATTLE_MOVE_COST and not sim_mode: return {"result":False,"error":"行动点数不足","ap":ap}`（19819-19820）；落账 `_BATTLE["ap"] = max(0, ap - BATTLE_MOVE_COST)`（19866）。 |
| `win_spot_id` 分号多值被 `int()` 丢弃 | `'91275;0'` / `'0;8914'` 直接转 int 失败 | 新增 `_mi_int_first`（16819），取第一个正整数；用于 `_mission_win_check3`（17417）、`Mission/combinationInfo`（19435-19436）、`mission_start` 守点守卫（19657-19660）、`mission_team_move` 守点记录（19856）。 |
| 同回合同时满足胜负时被判负 | 先判负后判胜 | `_mission_result`（17521）先 `_mission_win_check`（17539），再 `_mission_lose_check`（17542）；胜利分支注释见 17537-17540。 |

**行为口径：**

- 普通关卡 AP 不足：返回 `{"result": False, "error": "行动点数不足", "ap": ap}`，不扣 AP、不改账本。
- 模拟作战 AP 不足：仍执行移动/占领/随机事件，账本 AP 钳到 0。
- 路径校验仍按 `_map_spot_routes` 的有向邻接（`if frm in routes and routes[frm] and to not in routes[frm]` 拒绝），见 19824-19830。

### 2.3 全关卡胜负条件归一

**根因：** 5016 的 `win_spot_id` / `win_type` 存在多值串、越界点位、空 `win_step`、条件组不可达/无敌人、turn_limit 与 1402/1305 不匹配等问题，客户端和服务端对同一关可能给出不同胜负。

**改动（【输入】build[1] + 【复跑】audit）：**

- 工具：`tools/normalize_mission_win.py`（规则 a–e、有向 BFS）、`tools/audit_mission_win.py`、`tools/gen_win_rules_docs.py`。
- 范围：1205 个可开战非灰域 mission。
- 改写 597 关：
  - 占点 `capture`：192
  - 保留原生 `win_type`：462
  - 1305 兜底：421
  - 1402 兜底：130
- 其它计数：
  - `win_step` 清空 66 关；分号归一 7 关；单值越界 `win_spot` 置 0 4 关（59、10045、10047、10386）。
  - 剔除条件组 240 组（占点优先后 224 组）。
  - 跳过：无图 879 关、灰域 1902 关；有图但无 5016 行 2 关（10153、404101，列为 WARN）。
- 5016 表：3,986 行 × 95 列；最终 `win_type` 415 个不同 token；`condition(spot)=192`、`condition(type)=1013`；`1305=489`、`1402=208`、`other=316`。
- 改动列：`{16: 11, 72: 590, 79: 66}`；非允许列差异 0；行 id/行数不变；其它 zip 条目相同 250。
- `server/data/stc/5016.json`：2,422,506 字节，sha256 `9d4acd4607eba21ba24b055af3a25ff9c4fd3728e75944b1a8cecdfb457d2f7b`。
- `server/data/cdn/stc_package.zip`：6,457,915 字节，sha256 `7bb613fb0951d76036eb86ab6235cc4b9e9f256a2cdd9924ac5cac5f9d919050`；zip 内 `5016.stc` 与 JSON 逐格一致。
- `server/data/cdn/stc_version.json`：`data_version=7bb613fb0951d76036eb86ab6235cc4b`（= zip sha256 前 32 位），`updated_at=1793611353`，`updated_at_text=2026-11-02 17:22:33`，`source=tools/normalize_mission_win.py`，`zip_size=6457915`。
- 备份：
  - `server/data/stc/5016.json.pre_winrules.bak`，2,424,257 字节，sha256 `4a55ec9f135e942b034144726933e829f941dc3f2ad2acc8cf3c77836d8bc396`。
  - `server/data/cdn/stc_package.zip.pre_winrules.bak`，6,458,754 字节，sha256 `09a856a5dbbcd78401caca290759b44c2f9db312d6e96642127199515576f78`。
- 文档：`D:\claude\gf\docs\WIN_RULES_AUDIT.md`（9,030 字节，sha256 `95cfd9dfa7c7d48c156183dedc10203792ab01d798299f1a35cc8fd1f8e82ca6`）、`D:\claude\gf\docs\win_rules_changes.json`（632,724 字节，sha256 `f010da980e6c93c6e4d7822fcccc25e286dde16e1f1a894bf6bc54d63182bb79`）。

### 2.4 活动关首胜奖励

**根因：** 活动关通关后只涨 `mission_with_user_info` 计数，没有按 `5016.mapped_mission_id` 分组发放 `mission_event_prize_info.prize_id` 对应奖励；EX/UX 关还需要把同组低 tier 的奖励一起给。

**改动（【读码】当前行号）：**

- `tools/gen_mission_reward_tiers.py` 生成 `server/data/mission_reward_tiers.json`（72,593 字节，sha256 `b9d8c074e27ee3df9df83a9cd89d6db371c3b0da7eb5eaf029fbdab7fde03df4`）：
  - 237 组 / 530 关；tier 分布 `{0: 283, 1: 196, 2: 51}`。
  - 526 关有 `prize_id`；4 关为 0（10253、10273、10342、10365）。
- `server/handlers.py`：
  - `_mission_reward_tiers()` 18059
  - `_mission_event_prize_index()` 18077
  - `_mission_reward_ledger()` 18099；`_save_mission_reward_ledger()` 18109（临时文件 + `os.replace` 原子写）
  - `_mission_reward_mail_row()` 18136（34 键，`type=1`，`title=prize-1%07d`，`content=prize-2%07d`，`start/end` 差 86400，`if_received='0'`）
  - `_grant_mission_rewards()` 18181：授予集合 = `{mid}` ∪ 同组 tier 更低的成员；逐关查 `prize_id`；账本键 `uid → mission_id → 1`；同组所有已存在 L1 行的 `mapped_win_counter` 置 1。
  - `_settle_mission_win()` 18254：在自增前取 `first_win`（18303），自增 `counter/win_counter`（18304-18305），仅首胜且 `if_emergency != 2` 时调用发奖（18308-18309）。
- review 高危 #1 的后续修复（当前树，2026-11-02 18:24 mtime）：
  - `_fairy_reward_entries()` 5219、`_parse_fairy_reward()` 5250。
  - `_prize_package()` 5275，`fairy_ids` 不再固定留空：5324 `p["fairy_ids"] = _fairy_reward_entries(row.get("fairy_ids"))`。
  - `_grant_package()` 4090-4098 真正建 `fairy_with_user_info` 行，避免“邮件有 fairy_ids 但领取不建实例”。
- review 高危 #2 的后续修复（当前树）：
  - `_win_type_check()` 的 1404 分支 17028-17059：优先 `Mission/saveHostage` 上报；未上报时用 `_static_hostages_saved()`（17157-17199）按静态 `hostage_info` + 我方单位占位推断；本图无 `hostage_info` 且敌人全清时按完成处理；否则返回 `None`（不判负）。
  - 这条兜底覆盖“25 个活动奖励关”中的一部分；未进入实机验证（见 §6.2）。

**审查发现的当前状态：**

- review 快照的 `handlers.py:5253-5257`“`fairy_ids` 固定留空”在当前树已变为 5318-5324，代码已改为保留原始条目；`_grant_package` 也已有 fairy 发放分支。报告员用当前代码对 526 个 tier prize 调用 `_prize_package`：31 个仅 fairy 的包全部返回非空 `fairy_ids`；`_mission_reward_mail_row('17853',...)` 输出 `fairy_ids='26-0-100-5'`、34 键。未进游戏领取。
- review 的 25 关 1404-only 清单在当前 5016 上已不完全一致：报告员复核发现 10309、10633、10649 已含非 1404 条件（1401/1102/1305）；11378、11921、11928、11933 无 `hostage_info`，走“敌人全清”兜底；其余有 1–2 个人质点。该清单需按当前 5016 重新生成，不能直接当作当前缺陷集合。

---

## 3. 静态门槛

以下均为【复跑】，命令在 `D:\claude\gf\gfserver` 下执行。

| # | 命令 | 退出码 | 关键输出 |
|---|---|---|---|
| 1 | `python -I -m py_compile server/handlers.py tools/normalize_mission_win.py tools/audit_mission_win.py tools/gen_win_rules_docs.py tools/gen_mission_reward_tiers.py tools/audit_mission_rewards.py tools/fix_skill_icons.py` | 0 | 无输出（全部通过） |
| 2 | `python -I tools/normalize_mission_win.py --dry-run` | 0 | `[dry-run] 可开战非灰域 1205；改动 0；分类 {'capture': 192, 'retained': 1013}`；`跳过：无图 879，灰域 1902；有图无 5016 行 [10153, 404101]`；`win_step 清空 0；分号归一 0；单值越界置 0 0` |
| 3 | `python -I tools/audit_mission_win.py` | 0 | `可开战非灰域=1205；condition(spot)=192 condition(type)=1013；1305=489 1402=208 other=316`；`zip/JSON：rows=3986 cols=95 cells=378670 mismatched=0`；`备份列改动：{16: 11, 72: 590, 79: 66}；非允许列差异=0；其它 zip 条目相同=250`；`WARN ... [10153, 404101]`；`PASS（failures=0 warnings=1）` |
| 4 | `python -I tools/audit_mission_rewards.py` | 0 | `tier 表: 237 组 / 530 关`；`[1] 缺失 0；tier 表无 prize 行 0`；`[2] 检查 tier>0 关 247；无低 tier 成员 0`；`[3] prize_id=0 4 关：10253/10273/10342/10365`；`结论: PASS（所有检查通过）` |
| 5 | `python -I tools/verify_manifest_full.py` | 0 | `== 查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0 (16s)`；`sizeOriginal==磁盘 6321 条；sizeCompress==磁盘 6321 条（仅统计）` |
| 6 | `python -I tools/manifest_diff.py --inspect server/data/cdn/ResConfigLocal` | 0 | `resVison: 190226   clientVison: 3060`；`entries: 6321   pathKeys: 99068   pathKey collisions: 0` |
| 7 | `python -I tools/manifest_diff.py --old server/data/cdn/ResConfigLocal.pre_skillicon.bak --new server/data/cdn/ResConfigLocal` | 0 | `resVison: 190225 -> 190226`；`entries: 6321 -> 6321 (+0 added, -0 removed)`；`VERDICT: OK -- append-only evolution, client will delta-download only the 0 new entries` |
| 8 | `python -I tools/fix_skill_icons.py --in-shell server/data/cdn/ResConfigLocal.pre_skillicon.bak --dry` | 0 | `container→Sprite 848 条；清单 assetAllRes 819 条`；`差集 29/0`；`prefab 校验：29/29 全部 Image.m_Sprite fileID=2 且 pathID 命中精灵`；`新码范围 592083..592111，共 29 个，全表唯一且非 0`；`resVison: 190225 -> 190226`；`dry run：未写文件` |
| 9 | `python -I tools/fix_skill_icons.py --in-shell ...bak --out /tmp/rescfg_verify.bin` + `sha256sum` + `cmp` | 0 | 输出文件与 `server/data/cdn/ResConfigLocal` 同为 `8c8ad62f...f47b57`，`CMP_EXIT=0` |
| 10 | `python -I` 内联：`sha256(zip)[:32]` 与 `stc_version.json` 比对 | 0 | `7bb613fb0951d76036eb86ab6235cc4b` == `data_version`；`zip_size 6457915 == actual` |

**报告员没有重跑、因此不能算作已通过的检查：**

- `tools/gen_mission_reward_tiers.py`（会写 `mission_reward_tiers.json`）与 `tools/gen_win_rules_docs.py`（会重写文档）：未执行，只审计了已生成数据（§3 第 4 行、§2.4）。
- 服务端 5 个验收用例（§4）与实机 3 个用例（§5）是输入材料；报告员只复核了日志/截图/文件状态，未重新发 HTTP 请求、未重新操作客户端。
- `stc_patch.parse_container` 解析 5073.stc 的复现（review #11）：未按该工具重跑；build 材料称用其他方式解析并得到 415 token/0 不一致，报告员未独立重算。

---

## 4. 服务端脚本验收

> 来源：【输入】`serverAcc.cases`。报告员未重跑这些 HTTP 请求；以下为输入材料的请求/响应关键字段。签名配方：`sign=sha256('gfserver:loc_openid_9900001')[:32]=a1fabea6bbb59f134392c4d3a6a0b12f`，`outdatacode=gfcrypto.encode_bytes(compact_json, sign)`，`POST http://127.0.0.1/index.php/1000<Ctl>/<Act>`，`curl --data-urlencode` 传 `uid=9900001/outdatacode/req_id`；响应 `#…` 用 `python -I -X utf8 tools/_hit_gemtoitem.py dec` 解。用 `--data` 直传会因 base64 `+` 变空格而 500，是请求编码问题，不是服务端逻辑。

### 4.1 用例结果

| 用例 | 请求 | 关键响应/状态 | 结论 |
|---|---|---|---|
| 1. 云图回廊随机性（1503 连续两次 startMission） | `POST 1000Mission/startMission`，`{"mission_id":1503,"spots":[{"spot_id":5523,"team_id":1}]}`，两次 | seed `564148239` vs `1219616177`，不同。Run A：5521→5522 `{"ammo":"16"}`，5522→5519 `{"ammo":"14"}`，5519→5524 `{"mp":"8"}`；Run B：5521→5522 `{"ammo":"19"}`，5522→5519 `{"mp":"20"}`，5519→5524 `{"mre":"10"}` | 每轮 3 个随机点均触发，资源均为正；同点不同局结果不同 |
| 2. 1305 结算（1503） | `startMission 1503` 部署 5523 → `battleFinish {"spot_id":5520,"if_enemy_die":true}` → `abortMission` | `battleFinish` 响应含 `mission_win_result`（`enemydie_num=1, rank=4`）；`abortMission` 响应含 `mission_win_result`（`mission_id=1503, enemydie_num=1`）；L1 mission 1503 `win_counter 0→1`（counter `2→3`）；5235 表 1503 行 `item_ids='45'`，item 45 `10170→10171`（整段仅 +1） | 1305 胜利结算、涨胜场、发奖励道具均生效 |
| 3. 模拟作战通用（1101 全部 enemy 点） | `startMission 1101` 部署 938；逐个 `battleFinish(if_enemy_die=true)` 941/942/943；`abortMission` | 941、942 无结算块；943 返回 `mission_win_result`（`enemydie_num=3, rank=4`）；`abortMission` 也返回 `mission_win_result`（`enemydie_num=3`） | 模拟作战最后一个敌人清空后结算，重复结算被缓存吸收 |
| 4. 活动奖励聚合（11126，组 54001） | 先把 11126 `counter/win_counter` 及 11126/11123/11120 的 `mapped_win_counter` 置 0 作首胜 fixture；`startMission 11126` 部署 66928 → `accountMission {"mission_id":11126}` | `mission_win_result`；mail 20→23，新 id 41/42/43，`title=prize-10037126/prize-10037120/prize-10037123`（对应 prize 37126/37120/37123）；L1 三行 `mapped_win_counter=1`；再发一次 `accountMission` 邮件数仍 23；ledger `{"9900001":{"11120":1,"11123":1,"11126":1}}` | EX 首胜发 3 封、二次首胜 0 封、账本幂等 |
| 5. 13-1 回归（125） | `startMission 125` 部署 91125；`combinationInfo {"mission_id":125}` | `startMission` 响应 41 条 `spot_act_info`；`mission_combination_info`：`useWinType=true`，`win_type="1"`，`useWinStep=false`，`win_step=""` | 13-1 胜利条件仍由客户端正确读取 |

### 4.2 存档还原与报告时复核

**验收材料的声明（【输入】）：**

- 备份目录 `.tmp/accept_bak_20261102_183709`；备份 sha256：
  - `l1.json` `7c35d75769c4153923090c13245272e2a7b15f91ae906b069347beb4ba315d89`
  - `mail.json` `6240766acff62404c05dd2f200bcf37040823fbd11ec4027dfe0bde10f45a970`
  - `battle_state.json` `741d3e71eff7bcca109b7960a834c626c0bc3ca683c713aded8b73a797770f66`
  - `mission_reward_ledger.json` 测试前不存在。
- 测试后、还原前 sha256：
  - `l1.json` `ef4b71eee3000ad2321a06affe63410839bf7baa91f4eaa40879c4bd6505b35c`
  - `mail.json` `8d4b00b82cf0682c2346c65d1cddf5867ea9f94ebe5f1ef289f1a01de358ba61`
  - `battle_state.json` `034705a35a0e7a90adabe051093b8bd67d00642868864575c3733b243d945c3f`
  - `mission_reward_ledger.json` `25e9c7892432e46eb2b531f979a4f653088e3a35b92e14a36a8780585320ff38`
- 还原后 sha256（材料称与备份逐字节一致）：`l1=7c35d757...`、`mail=6240766a...`、`battle_state=741d3e71...`；`mission_reward_ledger.json` 已删除；备份目录 `.tmp/accept_bak_20261102_183709`。

**报告员 20:53 复核（【复跑】）：**

- `.tmp/accept_bak_20261102_183709` 仍存在，三个备份文件的 sha256 与上述还原值完全一致（`sha256sum` 实测）。
- 但**当前** `server/content/player/l1.json` / `mail.json` 已不是还原态：
  - `l1.json` 2,637,883 字节，mtime 2026-11-02 20:14，sha256 `7826200049a3511090033fba6f9ef379884f67c75ec5700e846052d523df9384`（备份/还原值 2,637,858 字节，`7c35d757...`）。
  - `mail.json` 12,218 字节，mtime 2026-11-02 19:06，21 封，sha256 `9b443b5397994a3c84d7aabcda0fb9585d38eb469872eb95e80955d79268854f`（备份/还原值 11,619 字节、20 封、`6240766a...`）。当前最后一封 `id=41, type=25, title=prize-10014107`。
  - `server/content/player/mission_reward_ledger.json` 当前不存在；`server/data/battle_state.json` 存在（验收材料中的 `battle_state.json` 备份在 `.tmp/accept_bak_...`）。
- 结论：**验收脚本在 18:37 确实把三个文件还原到了备份值**；但 18:37 之后又有实机运行写入了存档（l1 mtime 20:14、mail mtime 19:06）。报告员没有回滚这次后续写入，也没有把当前状态冒充成“已还原”。如果需要严格回到验收前状态，按 §7 从 `.tmp/accept_bak_20261102_183709` 覆盖。

### 4.3 服务端进程状态

- 验收材料称还原后重启，`127.0.0.1:80/443` LISTENING（当时 pid 38468），HTTP/HTTPS 均 200。
- 【复跑】20:53 `netstat -ano`：80/443 LISTENING，pid `37004`；`Get-Process` StartTime `2026/11/2 18:57:27`；`curl http://127.0.0.1/index.php` 200、`curl -k https://127.0.0.1/index.php` 200。
- `server/handlers.py` mtime 18:24；进程 18:57 启动，**晚于** handlers 修改，因此当前进程加载的是包含 fairy 修复的版本。服务端已不是 build 材料所说的“未重启”状态。

---

## 5. 实机验收

> 来源：【输入】`device.cases`；报告员对引用的截图、logcat、requests.log、server_stdout、crashlog 做了文件级复核（【复跑】），但没有重新操作客户端。截图随后会被清理，清单见 `D:\claude\gf\docs\screenshot_cleanup_manifest_r20.txt`。

### 5.1 用例 1：图鉴 M887(424)/93R(419) 冷启动详情页

| 证据 | 内容 |
|---|---|
| 冷启动 | `am force-stop` → `logcat -c` → `am start`；`docs/shots_r20/logcat_cold2.txt` 70,917 行 |
| 清单请求 | `server/logs/requests.log:210594`、`:210600` → `200 oss config ... -> ResConfigLocal (3460498B)`；报告员解析该文件得到 `resVison=190226` |
| 新 stc | `requests.log:210484` GET `data/stc_7bb613fb0951d76036eb86ab6235cc4b6db971a885558539e56261c88754031f.zip`，`:210485` → `200 cdn stc_package.zip (6457915B)` |
| spritesui 热更 | `logcat_cold2.txt:17133` `加载热更资源包名...spritesui.ab164.2306`（19:23:40.375） |
| M887 截图 | `docs/shots_r20/cold2_m887_open.png`（编号 424）；技能图标裁图 `docs/shots_r20/cold2_m887_skillicon_rect.png`，裁 (1142,857)-(1241,953) |
| 93R 截图 | `docs/shots_r20/cold2_93r_open.png`（编号 419）；裁图 `docs/shots_r20/cold2_93r_skillicon_rect.png`，裁 (1142,695)-(1241,793) |
| 像素统计 | 报告员用 PIL 对裁图复算：M887 `mean=[99.43,104.68,102.25]`、`gray_std=57.20`、`uniq_rgb=2920`、非白 99.82%；93R `gray_std=57.11`、`uniq_rgb=1818`、非白 100%。设备脚本记录 M887 `gray_std=58.54`、非白 99.56%（灰度公式/阈值不同，结论一致：不是白块） |
| NRE | 用例窗口 19:23:40–19:28:00 内 `grep -c NullReferenceException` = 0；整份 `logcat_cold2.txt` 共 664 条，全部始于 20:14:41（`logcat_cold2.txt:50105`，云图回廊战斗资源加载阶段），不计入本用例 |

### 5.2 用例 2：云图回廊Ⅲ(1503)

| 证据 | 内容 |
|---|---|
| 部署 | `requests.log:210682` `Mission/startMission` req `{"mission_id":1503,"spots":[{"spot_id":5523,"team_id":1}]…}`（机场 5523） |
| 走位 | `requests.log:210685` 5523→5521；`:210691` 5521→5522；`:210697` 5522→5519；`:210718` 5519→5524；`:210724` 5524→5520 |
| 回合切换 | 5519 后 AP 耗尽，`:210701` endTurn / `:210710` startTurn 进入第 2 回合；截图 `docs/shots_r20/case2_53_turn2.png` |
| 随机面板 | `docs/shots_r20/case2_43_5522.png` 零件 +5（`server_stdout.log:29193` `{"part": 5}`）；`docs/shots_r20/case2_46_5519.png` 人力 +11（`server_stdout.log:29202` `{"mp": 11}`）；`docs/shots_r20/case2_61_5524_random.png` 弹药 +15（`server_stdout.log:29228` `{"ammo": 15}`）。均为正数，无 `+-` |
| 胜利 | `requests.log:210727` `battleFinish spot_id=5520 if_enemy_die=true`；`docs/shots_r20/case2_69_mission_end.png` 显示「战役胜利 / mission accomplished」；`docs/shots_r20/case2_71_settle.png` 已回到云图回廊列表（高级训练 已执行 3） |
| seed | 服务端 `[resume]` 记录 `seed=679700538`，与本次走位/随机事件同源 |
| 附注 | 20:14:41 起 logcat 出现 664 条 `ResManager.GetObjectByPathAsync` NRE（首条 `logcat_cold2.txt:50105`，加载 `DaBao/Pics/Guns/…_mod_small` 失败，`GF1.LogFile.LogCallback` 抛 NRE）；未阻断胜利结算，但属独立回归信号，建议单独立项（不在本轮四项范围内） |

### 5.3 用例 3：13-1 回归 + crashlog

| 证据 | 内容 |
|---|---|
| 13-1 | `requests.log:210754`、`:210760` `Mission/combinationInfo` req `{"mission_id":131}`；本会话无 `mission_id=131` 的 `startMission`（未真打） |
| 简报截图 | `docs/shots_r20/case3_11_131_briefing.png`：任务简报→任务目标→胜利条件「救援人质 / 请在人群中找寻并带回原本的M16A1心智」 |
| crashlog | `server/logs/crashlog.txt` mtime `2026-11-02 11:37:23`、14,030 行、10,477,659 字节，末条时间戳 `2026-11-02 11:37:23`；`requests.log` 最后一次 `Index/crashLog` 为 `:209262`（早于本会话）；本会话无新增 crashLog 请求、文件未被写入 |

---

## 6. 未覆盖与已知问题

### 6.1 明确未覆盖的范围

| 项 | 实际数量/状态 | 说明 |
|---|---|---|
| 无地图关 | **879**（831 普通 + 48 模拟作战） | 未纳入 5016 胜利条件归一。任务书写的 “763 个无地图关” 在当前数据上无法复现；复跑口径见 §3 第 2/3 行。 |
| 灰域 | **1902 行**（`campaign=-404`） | 整类排除，未改。任务书写的 “1510 行” 与当前审计的 1902 不一致，未能重现 1510 口径。 |
| 有 map 但无 5016 行 | **2 关**：10153、404101 | 只改单元格的约束下无法添加条件；审计列 WARN，不纳入失败集合。 |
| `prize_id=0` 活动关 | **4 关**：10253、10273、10342、10365 | 首胜跳过、不发邮件；组 33023 的 EX 10365 唯一低 tier 10342 也是 0，整组一封不发。 |
| 25 个 1404 活动关（review 清单） | 未实机 | 当前代码加了静态人质/清敌兜底（17028-17059、17157-17199），但未进游戏验证。该 25 关名单在 17:22 归一化后需重算：10309/10633/10649 已含非 1404 条件；11378/11921/11928/11933 无 hostage_info。 |
| 非地图模拟作战 | **48**（63 个 `if_emergency==2` 中 15 个有 map） | 未纳入地图胜负归一；模拟作战的通用结算有 serverAcc 用例 3（1101）覆盖，但 48 个无图模拟关未逐一验收。 |
| 其它 prefab 族 | 未动 | 本轮只改 `resource_prefab` 的 29 个 Skill prefab 行和 `sprites_ui` 的 29 个 skillicon 精灵行；`live2d`、`spine`、`card`、`mod`、`avgpic` 等族未触碰。 |
| 不可达点位 | 9 个 `win_spot>0` 且有向 route 不可达；4 个原生 1305 敌人不可达 | 9 关：77、81、96、10015、10073、10077、10092、10495、10915；4 关：10398、10490、10968、11437。均为 review 输入/审计材料的结论，报告员未逐关重算 BFS。 |
| route 方向 | 5211/161196 条边不对称（review 口径）；53 个兜底关按无向会翻转 | 数据与服务端均按有向落地；若客户端允许反向移动，`teamMove` 的邻接拒绝可能与客户端不一致。 |
| 初始 `belong==1` 的占点关 | 4 关：11439、11452、11465、11471 | 服务端有 `win_spot_start_occupied` / `win_spot_left` 分支，本批未改数据。 |
| 5073 不支持的 win_type | 1404/2302 等服务端数据源不完整的类型仍可能出现 | 服务端按未知/不判胜处理，客户端可自行判定；未改。 |

### 6.2 review 12 条 findings 的当前状态

> review 快照的 `handlers.py` 行号早于 18:24 的并行修改；以下“当前”行号是 20:53 快照。

| # | 严重度 | 发现 | 当前状态 |
|---|---|---|---|
| 1 | high | 31/526 个活动奖只有 `fairy_ids`，`_prize_package` 固定留空，首胜发空邮件但账本记已发 | **当前树已修**：`_prize_package` 5324 保留 `fairy_ids`，`_grant_package` 4090-4098 建妖精行。报告员函数级复核 526 个 tier prize：31 个仅 fairy 的包全部非空；`_mission_reward_mail_row` 输出 `fairy_ids='26-0-100-5'`、34 键。未实机领取。 |
| 2 | high | 25 个活动关 win_type 只有 5073 type 1404；未收到 `Mission/saveHostage` 时 `_win_type_check(1404)` 返回 None，abort 不结算 | **代码级已加兜底**：17028-17059 的 1404 分支支持静态人质/清敌；17157-17199 的 `_static_hostages_saved`。未实机；且 25 关名单需按当前 5016 重算（10309/10633/10649 已含非 1404 条件；11378/11921/11928/11933 无 hostage_info）。 |
| 3 | medium | `mail.json` 缺失时跳过发奖且不写账本，但 `win_counter` 已自增，之后 `first_win=false`，首胜奖励永久丢失 | **仍存在**：`can_mail` 检查在 18224-18230；`first_win` 在 18303 取旧值，`win_counter` 在 18305 自增，`_grant_mission_rewards` 在 18308-18309 才调用。当前 `mail.json` 存在，故为条件性缺陷；新部署/删文件时必现。 |
| 4 | medium | 4 个 tier 关 `prize_id=0`，`_grant_mission_rewards` 直接跳过；组 33023 整组无邮件；win_counter 仍 +1，不会重试 | **仍存在**：`audit_mission_rewards.py` [3] 列出 10253/10273/10342/10365；代码 18232-18233 `if not prize_id.isdigit() or int(prize_id)<=0: continue`。 |
| 5 | medium | 9 个可开战非灰域关 `win_spot>0` 但有向 route 不可达，`win_type` 为空；abort 不结算 | **仍存在**：清单见 §6.1；`_mission_win_check3` 17417-17429 只认 `captured/on_spot`；abort 的 `win3 is None` 分支（20386-20402）不调 `_settle_mission_win`。 |
| 6 | medium | 4 个保留的原生 1305 关敌人沿有向 route 不可达，`_all_enemy_cleared` 永远 False | **仍存在**：10398/10490/10968/11437；`_all_enemy_cleared` 16962-16976 要求每个敌人点 `spot_act_info` 行存在且 `enemy_team_id=0`。 |
| 7 | medium | 2 个有 map 无 5016 行的 mission（10153/404101），`_mission_row` 返回 None，abort 不结算 | **仍存在**：审计 WARN；`_mission_row` 16786-16789；abort 未知分支不结算。 |
| 8 | medium | route 有向假设与客户端可能允许反向不一致；5211/161196 条边不对称；53 个兜底关会翻转 | **仍存在/未定案**：服务端 `mission_team_move` 19824-19830 按有向 `routes[frm]` 拒绝；本批数据也按有向 BFS。需客户端确认移动是否允许反向。 |
| 9 | low | 全清单 82 组同一 bundle 内仅大小写不同的重复 pathKey（如 asset_mapchapter0） | **仍存在**：报告员用 `(abName, pathKey.lower())` 复算，旧/新文件均为 82 组；`manifest_diff --inspect` 的精确 pathKey collisions=0。非本轮引入。 |
| 10 | low | “26 个无奖励行”无法复现；实际 530 个 tier 关全部有 prize 行，4 个 prize_id=0；另有 31 个 fairy-only 空包 | **部分修正**：26 无法复现（§3 第 4 行：无 prize 行 0、prize_id=0 4）；31 个 fairy-only 包已在当前树修复（#1）。 |
| 11 | low | 报告称已解析 zip 内 5073.stc 并 0 缺失/0 type/args 不一致，但 `stc_patch.parse_container` 对当前和备份 5073.stc 都抛 `UnicodeDecodeError: 0xfe` | **证据可复现性问题**：报告员未按 `stc_patch.parse_container` 重跑；build 材料称改用放宽解码后 415 个 used token 0 缺失/0 不一致。数据本身未发现不一致，但原证据命令不能直接复现。 |
| 12 | low | 29 个图标修复与活动奖励邮件都没有客户端实机验证 | **部分成立**：图标已在 device 用例 1 实机验证；活动奖励邮件仍只有服务端脚本，未进游戏领取。 |

### 6.3 build 材料与当前文件的口径差异

1. **“unique codes: 99150”不可复现。** 当前解析：99,150 行、144,596 个 code 值、43,462 个唯一 code 值；多码行 22,837 行。29 个新码 592083..592111 本身唯一、非 0。建议下游不要把“unique codes=99150”当作约束。
2. **`handlers.py` 行号漂移。** build[2] 的 `_battle_seed` 15121、`_mi_int_first` 16665 等行号，在当前树为 15268、16819（+147）；18:24 的并行修改还加入了 fairy 修复。报告统一用当前函数名 + 20:53 行号。
3. **`docs/WIN_RULES_AUDIT.md` 大小**：build 写 9,017 字节，当前 9,030 字节；内容为同一批统计，差异来自生成后的小修改。
4. **`5016.json` 大小**：备份 2,424,257 → 当前 2,422,506 字节（-1,751）；`stc_package.zip` 备份 6,458,754 → 当前 6,457,915 字节（-839）。审计已逐格确认内容一致，大小变化不影响结论。
5. **服务端是否重启**：build[2] 称“未重启”，但 18:57:27 启动的 pid 37004 已加载 18:24 的 handlers；报告时 80/443 均 200。以当前进程状态为准。

---

## 7. 回滚步骤

> 回滚会同时影响客户端缓存与在线战斗，以下命令只写步骤，报告员**没有执行**。执行前先停服务；当前监听 80/443 的进程是 pid 37004（20:53 快照，以 `netstat -ano | grep -E ':80 |:443 '` 为准）。

### 7.1 数据回滚（三项一起）

```bash
cd /d/claude/gf/gfserver
# 1) 停服务（按实际 pid/服务管理器调整）
taskkill //PID 37004 //F

# 2) 覆盖回备份
cp server/data/cdn/ResConfigLocal.pre_skillicon.bak      server/data/cdn/ResConfigLocal
cp server/data/stc/5016.json.pre_winrules.bak            server/data/stc/5016.json
cp server/data/cdn/stc_package.zip.pre_winrules.bak      server/data/cdn/stc_package.zip
```

回滚后三个文件的期望 sha256：

- `ResConfigLocal` = `e4bac176566bd605299e2c57a9b7749040fc1ab8345f938f32d9867b3df0a938`
- `5016.json` = `4a55ec9f135e942b034144726933e829f941dc3f2ad2acc8cf3c77836d8bc396`
- `stc_package.zip` = `09a856a5dbbcd78401caca290759b44c2f9db312d6e96642127199515576f78`

### 7.2 版本处理（必须做，否则客户端可能不采纳旧内容）

- `ResConfigLocal` 直接 `cp` 回来是 `resVison=190225`。已经拉到 190226 的客户端不会因为版本号变小而重新下载，可能继续使用 190226 的清单/缓存。**如果回滚后仍要客户端切回旧清单，必须把回滚后的清单重写为 `resVison=190227`**（用清单工具重写/重序列化，不要只改一个字符串；`tools/trim_manifest.py` 有 `--res-vison` 覆盖入口，需自行确认输出字节与壳一致）。如果只是服务端本地回退、不要求客户端切换，可保留 190225，但要接受客户端继续用 190226 缓存。
- `stc_version.json` 当前 schema 没有可做“+1”的整数字段：`data_version` 是内容 sha256 前 32 位。回滚 zip 后必须把 `data_version` 改为回滚 zip 的 sha256 前 32 位——即 `09a856a5dbbcd78401caca290759b44c`——并把 `updated_at` 改为当前时间、`zip_size` 改为 `6458754`、`source` 改为回滚说明。**不能沿用 `7bb613fb...`**；若你们上游还有独立的单调版本号字段，请在该字段 +1（本仓库没有该字段）。
- 如果只回滚图标（保留 5016/奖励），只恢复 `ResConfigLocal` 并把 `resVison` 提到 190227；5016/zip/version 不动。
- 如果只回滚胜负（保留图标），恢复 `5016.json` + `stc_package.zip`，并按上一条重写 `stc_version.json`；`ResConfigLocal` 不动。

### 7.3 代码回滚

- 本轮**没有**生成 `server/handlers.py` 的专用备份（现有 `handlers.py.pre_gs1..7.bak` 是 10 月的旧快照，不能直接用于回滚本轮改动）。代码回滚需要从本轮之前的部署快照/版本库恢复；不要用 10 月的 `.pre_gs*` 覆盖当前文件。
- `tools/fix_skill_icons.py`、`tools/normalize_mission_win.py`、`tools/audit_mission_win.py`、`tools/gen_win_rules_docs.py`、`tools/gen_mission_reward_tiers.py`、`tools/audit_mission_rewards.py` 为新增文件；回滚代码时可保留（不参与运行）或删除。
- `server/data/mission_reward_tiers.json` 为新增数据；回滚奖励功能时删除或保留均不影响旧代码（旧代码不读它）。

### 7.4 回滚后验证

```bash
cd /d/claude/gf/gfserver
python -I tools/verify_manifest_full.py          # 旧清单 6321 条应仍为 ok=6321
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/index.php
curl -sk -o /dev/null -w '%{http_code}\n' https://127.0.0.1/index.php
```

- 回滚 `5016` 后不要期望 `audit_mission_win.py` 通过；它会重新报告 597 关未归一化，这是回滚到旧数据的预期结果。
- 回滚后清空/结束当前战斗快照（`server/data/battle_state.json`）再让客户端进入，避免旧战斗引用新表；本报告未执行该清理。

---

## 附录：改动文件清单与 sha256

| 文件 | 角色 | 字节 | sha256 |
|---|---|---|---|
| `server/handlers.py` | 随机事件/seed/AP/胜负/奖励代码 | 1,188,885 | `f153f203b3d8b664dff0fb19bfedce90077d2122427727ab596d7e32e9f0f52b` |
| `server/data/cdn/ResConfigLocal` | 清单（29 图标行 + resVison 190226） | 3,460,498 | `8c8ad62f8dd1e13b760e2c52fa87a796f0e16be7e5f8c0fe26fae84446f47b57` |
| `server/data/cdn/ResConfigLocal.pre_skillicon.bak` | 清单备份（190225） | 3,460,185 | `e4bac176566bd605299e2c57a9b7749040fc1ab8345f938f32d9867b3df0a938` |
| `server/data/stc/5016.json` | 胜负归一后的 5016 | 2,422,506 | `9d4acd4607eba21ba24b055af3a25ff9c4fd3728e75944b1a8cecdfb457d2f7b` |
| `server/data/stc/5016.json.pre_winrules.bak` | 5016 备份 | 2,424,257 | `4a55ec9f135e942b034144726933e829f941dc3f2ad2acc8cf3c77836d8bc396` |
| `server/data/cdn/stc_package.zip` | 含 5016.stc 的 CDN 包 | 6,457,915 | `7bb613fb0951d76036eb86ab6235cc4b9e9f256a2cdd9924ac5cac5f9d919050` |
| `server/data/cdn/stc_package.zip.pre_winrules.bak` | zip 备份 | 6,458,754 | `09a856a5dbbcd78401caca290759b44c2f9db312d6e96642127199515576f78` |
| `server/data/cdn/stc_version.json` | stc 版本指针 | 198 | `612f1e1ece071dcab2cd08e57a35297b961af7086048d92621f9835e39a8f22c` |
| `server/data/mission_reward_tiers.json` | 237 组/530 关奖励 tier | 72,593 | `b9d8c074e27ee3df9df83a9cd89d6db371c3b0da7eb5eaf029fbdab7fde03df4` |
| `tools/fix_skill_icons.py` | 图标清单修复工具 | 16,636 | `8ff8c6b9a0d4f25bf98efc847fa5944889540e5a6e6e1d83d3a9b4d014337b18` |
| `tools/normalize_mission_win.py` | 5016 胜负归一工具 | 23,876 | `95a6132eedb432582407b86b6b75ec50e2b7bbdcd33e4d0b4ccc19859b1e5307` |
| `tools/audit_mission_win.py` | 5016 审计工具 | 13,276 | `2a120c628389f8554396f684d7a2d491472d065acab256f2e2517ebd3c9bf297` |
| `tools/gen_win_rules_docs.py` | 胜负文档生成 | 19,008 | `41c885749db63d53385f6d0319070ab02eae942816e4fa42a4b996d25b78cd4f` |
| `tools/gen_mission_reward_tiers.py` | 奖励 tier 生成 | 7,321 | `43608ee85793762abccde0cd171f8e38b5261556fd252adebd9a34a2eb36e339` |
| `tools/audit_mission_rewards.py` | 奖励审计 | 7,018 | `5fee16f2940423634701028815b4cc164599e3c2324f78b8deb2c0503a46214d` |
| `D:\claude\gf\docs\WIN_RULES_AUDIT.md` | 胜负审计文档 | 9,030 | `95cfd9dfa7c7d48c156183dedc10203792ab01d798299f1a35cc8fd1f8e82ca6` |
| `D:\claude\gf\docs\win_rules_changes.json` | 597 关改动明细 | 632,724 | `f010da980e6c93c6e4d7822fcccc25e286dde16e1f1a894bf6bc54d63182bb79` |
| `D:\claude\gf\docs\screenshot_cleanup_manifest_r20.txt` | 截图清理清单（142 个文件） | 7,501 | `dcd4e83088d3e71bb0e6875534652001319aa0d79b033183927c459919151bb7` |

---

## 附录 B：截图清理

- 清理对象：`D:\claude\gf\docs\shots_r20` 下全部文件（目录保留）。
- 清单：`D:\claude\gf\docs\screenshot_cleanup_manifest_r20.txt`，7,501 字节，sha256 `dcd4e83088d3e71bb0e6875534652001319aa0d79b033183927c459919151bb7`，格式同 r19：`相对路径<TAB>字节数<TAB>crc32`。
- 实际删除 **142** 个文件：140 个截图/日志 + 2 个 `.mimosa/hook-state` 会话状态文件。清单 142 行；删除后 `find docs/shots_r20 -type f` = 0，目录保留（含空的 `.mimosa/hook-state`）。
- `.mimosa/hook-state` 是宿主 hook 状态，不是截图；如果宿主在删除后重新创建，属于运行环境行为，不计入本轮截图。

---

## 附录 C：工作流结束后的补充修复（2026-11-02 21:10）

Review 的 medium 项“9 个 win_spot 目标按有向 BFS 不可达”在运行结束后做了收口：

- 根因是 `5002.route` 常按单向存双向邻接：全表 161,196 条边里 5,211 条只有一侧
  （例 mission 77 的指挥部 3790 只写 `3790→3791/3792`，没人写回来）。服务端只认正向，
  就会拒绝客户端认为合法的反向移动，并让这 9 个目标永远不可达。
- 修复：`server/handlers.py` 的 `mission_team_move` 路径校验改为“正向或反向有边都放行，
  两侧都没有才拒绝”（`server/handlers.py:19825-19840`）。
- 确定性验证：
  - 9 个 win_spot 在无向邻接下全部可达：77/3790、81/3821、96/5247、10015/2123、
    10073/5944、10077/6036、10092/6594、10495/60780、10915/62071 均 `True`。
  - 函数级实跑：`mission_team_move(77, 3791→3790)` 返回 `ap=4`、落点 3790 被占领
    （日志 `[battle] captured spot 3790`）；`3791→99999` 仍被拒绝
    （`{"result": false, "error": "无法到达目标"}`）。
  - `python -m py_compile server/handlers.py` 退出 0；`tools/audit_mission_win.py`
    与 `tools/audit_mission_rewards.py` 均 PASS，唯一 WARN 仍是
    `[10153, 404101]`（有 map 无 5016 行）。
- 未做：本轮没有为这 9 关重新实机走一遍；改动只是放宽校验，不改变已有合法移动。
