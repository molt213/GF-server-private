# 存档导入（savepack 出包 → 手机端套用）

日期：2026-11-07
代码依据：`tools/savepack/`（PC 出包工具）、`server/gfserver.py`（uid 跟随）、
`android-server/app/src/main/java/com/gfserver/phone/`（手机端导入）。
文中命令与输出除注明「未验证 / 未实跑」外，均为 2026-11-07 本次实跑结果。

模块索引：

| 文件 | 职责 |
|---|---|
| `tools/savepack/contract.py` | 包契约：路径表、meta.json、确定性序列化、契约包名 |
| `tools/savepack/packer.py` | 打包 / verify / inspect / unpack |
| `tools/savepack/normalize.py` | 身份归一：`user_friend_info.f_userid/name` + 42 张白名单表的行级 `user_id`；friends.json 的 is_self 行身份对齐 |
| `tools/savepack/validate.py` | 83 键基线 + 字符串数值红线 + STC 告警 |
| `tools/savepack/official.py` | 官方 83 键直拉 + 34 键空态模板 + `sanitize_for_export` |
| `tools/savepack/audit_pack.py` | 离线审包：账号私有键 / 实例 id / 凭据 / 好友行 |
| `tools/savepack/merge.py` | B 数据覆盖规则 + uid 红线 |
| `tools/savepack/snapshot.py` | B 离线快照（目录 / samples.json 风格） |
| `tools/savepack/live.py` | B 官方直拉（pcapng → getUidPC → 四连拉） |
| `tools/savepack/selftest.py` | 离线自测（`--quick`，60 秒预算） |
| `server/gfserver.py` | 会话 uid 跟随存档、登录结算（settle） |
| `phone/SaveImport.java` | 手机端：排队文件 → 校验 → 备份 → 替换 → 回滚 |
| `phone/MainActivity.java` | 手机端：「导入存档」按钮、SAF 选包、排队 |
| `phone/ServerService.java` | 手机端：启动顺序（ensure → 导入 → Python） |
| `phone/Payload.java` | zip 逐条目越界拦截（assets 解包与导入共用） |

（`phone/` = `android-server/app/src/main/java/com/gfserver/phone/`）

---

## 1. 存档包格式与 8 条白名单路径

包名契约：`save-<uid>-<yyyymmdd>.gfsave.zip`（`contract.py:70-74`）。
uid 以包内 `content/player/l1.json` 的 `user_info.id` 为准。

包内布局（唯一契约，`contract.py:8-32`；手机端同表 `SaveImport.java:49-57`）：

| 包内路径 | 必需性 | 说明 | 当前 server 目录 |
|---|---|---|---|
| `content/player/l1.json` | required | 玩家主数据，缺失打包即失败（`packer.py:45-51`） | 有 |
| `content/player/mail.json` | optional | 邮件行数组 | 有 |
| `content/player/mission_reward_ledger.json` | optional | 任务奖励台账 `{<uid>: {mid:1}}` | 无（服务端首次落账才建，`handlers.py:18309`） |
| `data/battle_state.json` | optional | 战斗状态（含 `uid` 键） | 有 |
| `data/career_claim_ledger.json` | optional | | 有 |
| `data/daily_quest_state.json` | optional | `{<uid>: rec}` | 有 |
| `data/friend_state.json` | optional | | 有 |
| `data/friends.json` | optional | 好友列表镜像（99 行）；已在契约内，服务端目录存在就自动打包 | 有 |
| `meta.json` | 附带 | 清单与校验信息；手机端导入时丢弃（`SaveImport.java:31,161`） | — |

meta.json 字段（`packer.py:124-151`）：`format=gfsave-1`、`source`（local/snapshot/local+b）、
`uid`、`created_utc/created_local`、`pack_name`、`friends_included`、
`normalize.changed`、`merge{used,b_uid,applied,endpoints}`、
`validate{baseline_key_count,baseline_missing,errors,warnings}`、
`files{每文件 sha256/bytes/count/origin}`、`file_count`、`total_bytes`。
`origin ∈ copy | normalize | merge`，标明每个文件来自源字节、归一改写还是 B 覆盖。

序列化与可复现性：

- 被改写过的文件用 `canonical_json_bytes` 重写：紧凑分隔符 + 排序键 + UTF-8 无换行
  （`contract.py:41-49`），保证 meta 里的 sha256 可复算；未被改动的文件保持源字节
  ——local 模式整包与 server 目录逐字节一致（`packer.py:8-9`）。
- zip 成员固定时间戳 1980-01-01、DEFLATED；先写 `<out>.tmp` 再原子 `replace`
  （`packer.py:35,157-173`）。

读包侧防御：成员名只允许 8 条契约路径 + `meta.json`；
出现绝对路径、`..` 段或契约外路径直接 PackError（`packer.py:177-188`）。

`verify` 对包做 5 组检查（`packer.py:215-291`）：

1. `content/player/l1.json` 必需；
2. 包内文件与 `meta.files` 双向对账（未登记 / 登记缺失都算错）；
3. 逐文件 sha256、字节数、条数（list/dict 取长度，其余无条数，`contract.py:63-67`）；
4. `meta.uid` 必须等于包内 `l1.user_info.id`；`meta.source` 必须合法；
5. 给 `--server` 时附带 83 键基线与 STC 告警；不给则告警「跳过 83 键基线校验」。

## 2. A（本地存档）怎么出包

实跑命令（2026-11-07）：

```bash
cd D:/claude/gf/gfserver/tools
PYTHONPATH=. python -m savepack pack --from local \
    --server D:/claude/gf/gfserver/server \
    --out C:/Users/molt/AppData/Local/Temp/gfsave_demo/save-9900001-20261107.gfsave.zip
```

- 参数：`--from local|snapshot|local+b`（`cli.py:27-29`）、`--server`（A 侧文件来源，必需）、
  `--out`（必需）、`--with-friends`（local 来源时直接拷 server 的 `data/friends.json`，
  `packer.py:101-104`）。
- 必须在 `tools` 目录下跑（或 `PYTHONPATH` 指到 tools）：实测 `python -I -m savepack`
  因隔离模式忽略当前目录报 `No module named savepack`，加 `PYTHONPATH=.` 解决。

实跑输出（产物长这样）：

```
已打包 C:/Users/molt/AppData/Local/Temp/gfsave_demo/save-9900001-20261107.gfsave.zip
  来源=local uid=9900001 文件=6 字节=2670694
  content/player/l1.json                            115 条   2647395 B  copy
  content/player/mail.json                           30 条     17341 B  copy
  data/battle_state.json                             48 条      4333 B  copy
  data/career_claim_ledger.json                       2 条      1271 B  copy
  data/daily_quest_state.json                         1 条       204 B  copy
  data/friend_state.json                              5 条       150 B  copy
  契约名参考：save-9900001-20261107.gfsave.zip
```

zip 内 = 6 个数据文件 + `meta.json`（1679 B；这是 2026-11-07 的出包结果，当时
`friends.json` 还没进契约，现在 local 包是 7 个数据文件）。
`mission_reward_ledger.json` 当前 server 目录没有，「存在才拷」所以不在包里（`packer.py:45-51`）。
A 侧读取规则：8 条契约路径里存在才拷，l1 缺失直接 PackError（`packer.py:39-51`）。

其余子命令：

```bash
PYTHONPATH=. python -m savepack verify <zip> --server D:/claude/gf/gfserver/server   # 只校验，退出码 0/1
PYTHONPATH=. python -m savepack inspect <zip> --server D:/claude/gf/gfserver/server  # 校验 + 来源/uid/逐文件明细
PYTHONPATH=. python -m savepack unpack <zip> --to <dir>                              # 按包内布局解开（含 meta.json）
python -I tools/savepack/selftest.py --quick                                          # 离线自测（13 步）
```

自测覆盖：pack→verify→inspect→unpack 全链、逐文件 sha256 与源文件比对、uid 红线、
篡改检测（改包内 l1 一个字节 → FAIL）、normalize/validate 单测、pcapng 真实抓包回归、
空基线拒绝。实跑 `SELFTEST PASS（2.30s）`。

## 3. B（官方直拉）怎么出包

`--from local+b`：在 A 的基础上叠加从官方服拉到的数据；`--capture <pcapng>` 缺了直接
报错（`packer.py:88-89`）。

```bash
PYTHONPATH=. python -m savepack pack --from local+b \
    --capture D:/claude/gf/.tmp/cap/gf2.pcapng \
    --server D:/claude/gf/gfserver/server \
    --out save-<uid>-<yyyymmdd>.gfsave.zip [--with-friends]
```

**本条命令未实跑**——它会真的连官方网关。流程按 `live.py` 代码整理；其中 pcapng
解析部分有自测 S12 用真实抓包回归过（表单 423B 与参考逐字节一致）。

流程（`live.py`）：

1. **抓包取表单**：扫描 pcapng（小端 SHB 块流），找第一条**完整**的
   `POST /index.php/1000/Index/getUidPC` 请求，按 Content-Length 截出表单体
   （`live.py:95,139-166`）。表单字段 = `openid / sid / ticket / req_id`
   （字段集由自测 S12 断言）。
2. **getUidPC 换会话**：表单原样 POST 到官方网关
   `http://gfcn-game.gw.merge.sunborngame.com/index.php/1000/Index/getUidPC`
   （host 白名单唯一一项，`live.py:29-33`），响应剥 `#` 后用固定队列密钥
   `"yundoudou"` 解出 `{"uid","sign"}`（`live.py:31,188-213`；解密实现 import
   自 `server/gfcrypto.py`，不复制算法）。
3. **四类数据四连拉**（端点表写死，`live.py:36-47`）：

   | 接口 | payload | 落点 |
   |---|---|---|
   | `Friend/list` | `{}` | `data/friends.json`（仅 `--with-friends`） |
   | `Index/getMailList` | `{}` | `content/player/mail.json`（官方响应是纯行数组，`merge.py:38-44`） |
   | `Index/rank` | `{"type":1,"index":0,"length":20,"sub_type":"0","condition":0}` | `l1.event_rank_with_user`（取 `rank_list` 行数组，`merge.py:83-88`） |
   | `Index/getEventInfo` | `{}` | `l1.event_info`（原样覆盖，`merge.py:80-82`） |

   B 没给的键跳过，A 的对应数据保持原字节（`merge.py:56-97`；自测 S7b 验证
   「只给 rank，其余保 A」）。

三个必须知道的点：

- **sid/ticket 会过期**：抓包里的登录凭据有时效。getUidPC 返回非 200 时报错
  「ticket 可能已过期，重新抓包」（`live.py:199-201`）——重抓一份新 pcapng 即可。
- **只读接口**：工具只调 getXxx/list 读接口，写接口一律不发——端点表写死、
  不提供参数化入口（`live.py:8-13,35-41`）。配套红线：host 必须命中白名单且
  DNS 解析结果全公网（环回/私有/保留地址拒绝连接，`live.py:55-69`）；只允许
  http/https（`live.py:72-77`）；sign/password 不落盘不打印——表单凭据只在内存，
  日志只给「字段名 → 值长度」摘要（`live.py:12-13,130-136`）。
- **req_id 去重**：官方服务端按 req_id 去重，每次请求 req_id 必须不同
  （`live.py:7`）。工具用「当前秒 + 序号」生成：
  `req_id = "%d%05d" % (base, (i+1) % 100000)`（`live.py:226-227`），同秒内靠序号区分。

uid 红线：B 拉到的 uid 与 A（`l1.user_info.id`）不一致 → PackError
「拒绝静默改写」（`merge.py:63-67`；自测 S8 验证）。快照来源没有 uid，
该一致性校验只对 local+b 生效（`snapshot.py:14`）。

离线替代：`--from snapshot`。B 数据可来自一个目录（`Index_getMailList.json` /
`Friend_list.json` / `Index_rank.json` / `Index_getEventInfo.json`，文件名 = 路由
下划线写法）或 samples.json 风格文件（`{"responses": {"/index.php/1000/Index/getMailList": …}}`）；
`--snapshot` 缺省用 `<server>/samples/samples.json`（`cli.py:34-35`、`snapshot.py:1-35`）。
自测 S7/S7b 走的就是这条路。

## 4. normalize 与 validate 各做什么、失败怎么回滚

### normalize（打包时，`normalize.py`）

账号 id 以 `l1.user_info.id` 为准，把其它文件里的账号键位对齐：

- `data/daily_quest_state.json`、`content/player/mission_reward_ledger.json`：
  `{<uid>: rec}` 形态 → 键对齐到 uid（`rekey_uid_map`，`normalize.py:21,34-76`）。
  int 键也算命中；其它 uid 键的 dict 值合并进来（目标键后写覆盖）；**标量不静默丢**
  ——有 dict 值时逐条告警后丢弃，没有任何 dict 值时保留第一条标量兜底、其余告警丢弃。
- `data/battle_state.json`：只在已有 `uid` 键且值不一致时改写，不凭空加键
  （`normalize.py:79-86`）。
- **l1.json 会改身份字段，但不改行主键**（`normalize.py:166-194`）：
  `user_info.id` 是权威（与传入 uid 不一致直接报错，`normalize.py:173-179`）；
  改写 `user_friend_info.f_userid`、`user_friend_info.name`（→ `user_info.name`），
  以及 `SELF_UID_TABLES` 白名单 **42 张表**（`normalize.py:38-81`）里的行级
  `user_id`——包含 `user_info`、`user_record`、`gun_with_user_info`、
  `mission_with_user_info` 等。判据是「表名带 `_with_user_info` / `_with_user`，
  或语义上是玩家自己的进度/预设/收藏/排行记录」。
  - 类型保持：原值是 JSON number 就写 number，是 string 就写 string
    （`_same_type`，`normalize.py:94-109`）。
  - **不碰**：行主键 `id`、`from_user_id`、`to_user_id`、`medal_id`，以及好友/支援/
    访客相关的表；`user_friend_info` 内部的 `medal_with_user` / `team_info` /
    `fairy_info` 也不动（`normalize.py:9-10`、`_rewrite_container` 不递归进嵌套对象）。
  - 只在**值不同**时才改写；没有任何改写时 l1 保持原字节（`normalize.py:288-290`）。
  - 存档内**不做** 9900001 归一——服务端跟随该 id（自测 S6 断言 `user_friend_info.f_userid`
    已归一为 uid、`medal_with_user` 内层未动）。
- 已对齐且键型正确的文件保持原字节（`normalize.py:208-209`）。

### validate（打包时 + verify 时，`validate.py`）

对 `l1.json`：

1. 顶层必须是对象；`user_info.id` 存在且必须是字符串（数值保持字符串红线，
   `validate.py:61-67`）。
2. **83 键官方基线**：现算自 `<server>/samples/samples.json` 的
   `responses["/index.php/1000/Index/index"]`，每次现算不缓存（`validate.py:22-39`）。
   缺基线键 → error（`validate.py:68-71`）。
3. 类型漂移：基线 str vs 现值 number → error（数值必须保持字符串）；反向 →
   warning（`validate.py:46-52,73-88`）。user_info 内层同口径。
4. STC 物品：`item_with_user_info` 行的 `item_id` 对照 `<server>/data/stc/item_ids.json`，
   缺失只告警（最多逐条列 20 个）；表文件缺失/损坏时不出告警（`validate.py:94-123`）。

基线为空（samples.json 损坏）时拒绝以 0 键基线校验 → 打包失败（`validate.py:35-39`；
自测 S13 验证）。

### 失败怎么回滚

两层，语义不同：

**PC 打包侧——失败即拒绝，不产出半成品，所以无需回滚：**

- normalize 只改内存里的 files dict；validate 出 error → PackError
  「l1 校验失败，拒绝打包」，此时 zip 还没开始写（校验在 `_write_zip` 之前，
  `packer.py:106-153`）；自测 S13 断言拒绝时不存在 zip。
- B merge 阶段的错误（uid 不一致、响应映射不出行数组）同样在写包前抛出
  （`packer.py:75-99`、`merge.py:63-67`）。
- 写 zip 是 `.tmp` → `replace` 原子落盘，中途异常不留下半个包（`packer.py:162-173`）。
- server 目录全程只读。

**手机导入侧——先备份，替换失败回滚（`SaveImport.java`）：**

1. 解包到临时目录 `import.tmp`（`SaveImport.java:151-160`），只挑 8 条契约路径；
2. 8 个文件**全部**做 JSON 校验（不止 l1）+ zip-slip 兜底，全过才进替换阶段
   （`SaveImport.java:170-183`；解压层逐条目越界拦截在 `Payload.java:75-115`）；
3. 现有同名文件先**全部**备份到 `gfserver/backup/<yyyyMMdd-HHmmss>/`
   （`SaveImport.java:185-200`）；
4. 逐文件替换；中途失败 → rollback：已替换的前 done 个从备份移回（move 失败退化
   为复制 + 删备份），原来没有的文件删掉（`SaveImport.java:202-218,283-313`）；
5. 回滚自身也失败 → 如实抛「替换失败且回滚不完整……现档是新旧混合状态，请从
   `gfserver/backup/<时间戳>/` 手工恢复」，绝不谎报已还原（`SaveImport.java:305-310`）；
6. 任何一步失败：现档不动、该排队文件保留下次启动重试、其余排队包不受影响
   （`applyPending`，`SaveImport.java:128-143`）；成功则删排队件——删不掉会提示
   下次会重复导入一次（内容幂等无害，`SaveImport.java:221-224`）。

## 5. 换号导出会清哪些状态

唯一导出入口 `GF存档导出.exe`（`tools/official_entry.py`）在 `merge_extra` / `derive_local`
之后、`normalize` / `validate` 之前跑一次 `official.sanitize_for_export`（`official.py`；
主流程 `official_entry.py:230-238`）。目的：导出包不能带**导出者自己的**进度、实例 id、凭据。

规则一句话：**34 个本地移植专有键的键名一个都不删、类型一个都不改**（服务端按固定类型读，
错类型直接 500），值一律换成中性空态或按目标号重建。服务端空态类型约束（已逐个验证）：
`dorm_build_coin` 必须 dict、`battlepass_with_user` 必须 list、`battlepass_pt_base` 必须 dict。

### 5.1 逐键处置（处置表全量 34 键）

家具 2 键 + `EXPORT_EMPTY_VALUES` 32 键。旧模板 32 键里 18 个非空，
**全部落在这张表里**；2026-12-15 新增的 `quest_progress` / `battle_exp_log` 两键本来就空，
也要保持空结构与类型（模板共 34 键，全员空态）。
注意表里第 8 项 `daily_status_with_user_info` 不在 34 键内（它属于官方 83 键），
但灰域三键必须一起空，所以同样要清。第 25–28 项是 2026-11-18 独立复核揪出的漏网键；
第 33–34 项是 2026-12-15 补齐的本地移植账本键。

| # | 键 | 处置值 | 理由 |
|---|---|---|---|
| 1 | `furniture_with_user_info` | **原样保留**（每一件实例 + `dorm`/`x`/`y` 摆放） | 要继承的东西，见 5.2 |
| 2 | `furniture_id_seq` | `max(源 seq, max(行 id))` | 家具实例 id 序列，跟 1 走 |
| 3 | `equip_preset_info` | `[]` | 内含 `gun_with_user_id`（模板原值 419284751 / 450429007）、`equips.equipN` 实例 id |
| 4 | `sangvis_preset_info` | `[]` | 内含 `sangvis_with_user_id`（模板原值 11808446） |
| 5 | `squad_skill_slot` | `{}` | 死键（服务端无消费点），但也带实例 id |
| 6 | `daily_cycle` | `{}` | 灰域，见 5.3 |
| 7 | `daily_map_with_user_info` | `[]` | 灰域 |
| 8 | `daily_status_with_user_info` | `{}` | 灰域（官方 83 键之一） |
| 9 | `daily_map_route_with_user_info` | `{}` | 灰域 |
| 10 | `daily_point_claimed` | `{}` | 灰域 |
| 11 | `daily_first_clear` | `{}` | 灰域 |
| 12 | `daily_exmission_log` | `[]` | 灰域 |
| 13 | `daily_event_state` | `{}` | 灰域 |
| 14 | `battlepass_with_user` | `[]`（必须 list） | 战令进度 |
| 15 | `battlepass_pt_item` | `{}` | 战令进度 |
| 16 | `battlepass_pt_base` | `{}`（必须 dict） | 本地移植基线配置，接不了 |
| 17 | `chess_team` | `{}` | 兵棋（服务端会补默认 8 人） |
| 18 | `chess_gasha_acquired` | `[]` | 兵棋（服务端补 100 票） |
| 19 | `chess_ticket_daily` | `{}` | 兵棋 |
| 20 | `dorm_spare_info` | `{}` | 宿舍；模板里是「复核房A」「复核B313」测试残留 |
| 21 | `dorm_build_coin` | `{}`（必须 dict） | 宿舍电池累积，官方只给当前房间可领量 |
| 22 | `dorm_build_coin_current_room` | `"1"` | 默认房间号 |
| 23 | `coffeeshop_unlocked` | `{}` | 咖啡店；模板里 comic 1-4 / pv 1-2 是导出者的解锁进度 |
| 24 | `blackcard_granted` | `0` | `to_private` 已强制清零（`official.py:624-627`），sanitize 兜一次底 |
| 25 | `sangvis_duplicate_win` | `{}` | 模板空，但 `EXTRA_PULLS` 拉 `Sangvis/duplicateIndex` 会写导出者胜场 |
| 26 | `_build_pending` | `{}` | 模板空，但 `derive_local` 从 `develop_act_info` 推算 |
| 27 | `_equip_build_pending` | `{}` | 同上，源是 `develop_equip_act_info` |
| 28 | `_fairy_build_pending` | `{}` | 同上，源是 `develop_fairy_act_info` |
| 29 | `event_prize_got` | `{}` | 活动已领 prizeId；官方号导出恒空，本地移植包会带导出者进度 |
| 30 | `event_score_prize_got` | `{}` | 战斗积分奖防重标记，同上 |
| 31 | `sangvis_exchange_with_user` | `{}` | 内核商店兑换次数，同上 |
| 32 | `sangvis_gasha_with_user` | `{}` | 铁血捕获池状态，同上（服务端按 5099/5100 重建） |
| 33 | `quest_progress` | `{}` | 本地移植任务进度与每周活跃度账本；官方 83 键不带，模板补齐键名 |
| 34 | `battle_exp_log` | `{}` | 本地移植战斗逐场经验幂等标记；官方 83 键不带，模板补齐键名 |

唯一**保留**的模板键是 `friend_with_user_info`：它在真实包里恒为 `[]`，好友本体在
`data/friends.json`（用户已决定导出包保留好友）。键名一个都不能删。

第 25–32 项的共性：**模板里本来是 `{}`，静态看模板完全看不出污染**，值只可能来自
导出链路运行时写入或本地移植包本身。清空后的服务端行为都读过消费点（`or {}` /
`setdefault`，不会 500），并用隔离副本跑过 11 个相关端点冒烟（活动三件 + 收归五件 +
`Friend/dormInfo` / `Daily/index` / `Battlepass/index`）。

> `normalize.py` 只改行级 `user_id`（第 4 节），**碰不到**上面这些嵌套实例 id ——
> 所以必须由 sanitize 单独处理，不能指望 normalize。

### 5.2 家具为什么不重建、但要防「空表」

两张表的语义**不是**一回事：

| 键 | 是什么 | 实测规模（某号） |
|---|---|---|
| `furniture_collect_info` | **种类图鉴**：每种 1 行，只有 `furniture_id` | 889 种 |
| `furniture_with_user_info` | **每一件实例**：同款可多件，每行带 `id` / `dorm` / `x` / `y` | 2980 件 |

同一号里 401 个种类有多件（单款最多 48 件），其中 **560 件已摆放在 16 个房间**
（1–10 号 + 101–106 号），坐标是真实的（例如
`{"dorm":"7","furniture_id":"201","id":"14224052","x":"14","y":"4"}`）。

所以**不能**按 collect 每种造一行 —— 那会把 2980 件砍成 889 件，并把 560 行摆放
全抹成收纳库。正确做法是**原样保留**实例与摆放，只校准
`furniture_id_seq = max(源 seq, max(行 id))`。

**唯一要防的是「源家具为空」**：空表会触发 `handlers._ensure_furniture`
（`handlers.py:541-586`）生成 2544 行默认家具，并**覆盖**
`furniture_collect_info` / `dorm_score_info`。所以源为空时才按 collect 每种一行兜底
（收纳库口径 `dorm=0` / `x=y=-1`）。反过来说，`_ensure_furniture` 的早退条件正是
`furniture_with_user_info` 非空，所以保留原样不会触发它。

实测（`save-2184747-20261118`）：sanitize 前后家具 **2980 件 / 560 行摆放 /
seq 44120093 逐字节不变**，洗掉的是 19 个其它键（战令 / 兵棋 / 灰域 / 预设 /
宿舍 / 凭据），审计 high 从 29 降到 0。

### 5.3 灰域进度必然归零（协议限制，不是取舍）

灰域 8 键必须**整体**清空，原因有两个，任一条都足以让进度作废：

1. 三个核心键必须一起空：`daily_cycle` / `daily_map_with_user_info` /
   `daily_status_with_user_info` 任意一个为空，都会让 `daily_data._install_run`
   （`daily_data.py:1710-1712`）重建本轮并清掉 `completed_spots` —— `_install_run`
   不接收旧 status，重建即丢进度。只清一半只会得到自相矛盾的状态。
2. 模板里的 cycle 窗口（2026-10-29~11-05）本来也已过期，服务端 `cycle_expired` 必然
   走重建分支。

**灰域进度跨号不可迁移**：`spot_id` 绑在 cycle/map 上，换号（换 cycle）后旧 spot 没有
意义。这是协议限制，写在这里以免以后被当成 bug 重查。

### 5.4 凭据：三个字段置空串

`user_info.open_id` / `sign` / `app_guard_id` 是导出者账号的凭据样式字段
（真实值形如 `open_id="loc_openid_2184747"`、`sign=sha256("gfserver:"+openid)[:32]`、
`app_guard_id` 59 字符）。**服务端三处都不读**：

- `sign` 由 `sign_for(openid)` 确定性重算（`gfserver.py:1277-1279`）；
- `open_id` 由 `_openid_for(uid)` 生成；
- `app_guard_id` 全仓库 0 命中。

留着只会把导出者的账号痕迹带进包里，所以导出时三个都置空串。
`user_info.id` / `user_id` / `name` **必须保留**（身份与包名以它们为准）。

### 5.5 好友列表：保留（用户决定）

导出包**保留**好友列表。`data/friends.json` 由 `packer.read_a_files`（`packer.py:39-51`）
**无条件**拷入 —— 只看文件在不在，没有开关。这是既定行为，不要改；
`打包存档.exe` / `auto.py` 已废弃，也不必为它加开关。

`normalize.align_friends_rows`（`normalize.py:257-277`）只把 `is_self` 行的
`uid` / `f_userid` / `name` 对齐到目标号，好友行原样不动。

### 5.6 怎么自查

```
cd tools && python -m savepack.selftest                      # 21 个 step，约 3 秒
python tools/savepack/audit_pack.py <pack.zip> --strict      # 有 high 级发现则 rc=1
```

`audit_pack.py` 查四类：24 个账号私有键的值、实例 id 引用（`gun_with_user_id` /
`sangvis_with_user_id` / `equips.equipN` / `squad_skill_slot.*.id`）、
`user_info.open_id|sign|app_guard_id` 是否非空、好友行数（只记 info 不报错）。

## 6. 手机端导入的操作步骤

前提：APK minSdk 26+（`java.nio.Files/Path` 需要，`SaveImport.java:36`）。
导入动作发生在**服务启动流程**里，最终生效靠一次服务启动。

1. **按钮**：打开「GF服务端」App，按钮行里点「导入存档」
   （`MainActivity.java:119-127`；同排还有 启动 / 停止 / 清日志）。
2. **选包**：弹系统文件选择器（`ACTION_OPEN_DOCUMENT`，类型 `application/zip`，
   SAF 不需要存储权限，`MainActivity.java:173-183`），选
   `save-<uid>-<yyyymmdd>.gfsave.zip`。
   - 拷贝在后台单线程做（云盘提供方可能很慢）：先写 `<名字>.part`，写好 `.src`
     名字备忘，最后 rename 成 `import-<millis>.gfsave.zip` 才对导入端可见——
     新选的存档永远是新文件，不存在「排队覆盖竞态」（`MainActivity.java:196-244`、
     `SaveImport.java:24-29`）。拷贝失败清掉半个 `.part`，不影响已有排队。
   - 服务运行中：只排队，提示「已排队，下次启动生效」；未运行：自动启动服务
     （Android 12+ 禁止后台起前台服务时提示手动点「启动」，`MainActivity.java:232-243`）。
   - 可连选多个，按先进先出逐个套用（`import-` 前缀按名升序 ≈ 时间序；
     旧版单文件 `pending.gfsave.zip` 优先，`SaveImport.java:40-44,73-96`）。
3. **备份**（自动）：服务启动后、Python 读档之前
   （`ServerService.java:89-104` 的顺序：`Payload.ensure` → `SaveImport.applyPending`
   → `launcher.run`），把将被覆盖的现有同名文件拷到
   `gfserver/backup/<yyyyMMdd-HHmmss>/`（`SaveImport.java:185-200`）。
4. **替换**（自动）：8 个契约文件全部 JSON 校验通过后逐文件替换（回滚语义见第 4 节）。
   `meta.json` 与契约外条目丢弃；包里没有的可选文件跳过、现档保留。成功日志形如
   （`SaveImport.java:228-247`）：

   ```
   导入存档完成：来源 save-9900001-20261107.gfsave.zip，uid=9900001，替换 6 个文件：
   content/player/l1.json, content/player/mail.json, … （包内未含 1 项可选文件）；
   旧档备份在 gfserver/backup/20261107-153000
   ```

   注意：`data/friends.json` 已在手机端契约内——包内带 `friends.json` 时会被一并替换
   （`SaveImport.java:54-66,224-226`）。
5. **启动**：导入完成后 Python 才启动（`launcher.run`），本次启动即生效，无需再重启。
   若第 2 步时服务已在运行，需手动 停止 → 启动 一次；之后客户端登录，会话 uid
   跟随新存档（见第 7 节）。
   **前提**：APK 里内嵌的 `gfserver.py` 得是带 uid 跟随逻辑的新版。按当前仓库的
   `assets/server.zip`（2026-11-07 18:47 由 `android-server/tools/make_assets.py`
   手工生成，Gradle 构建不自动刷新）出的 APK 内嵌的是旧版：`issue_session`
   （asset `gfserver.py:317-327`）与 passport 登录（asset `gfserver.py:845-848`）
   恒回硬编码的 `LOCAL_UID="9900001"`（asset `gfserver.py:301`）——导入
   `user_info.id≠9900001` 的存档后会话 uid **不跟随**。先重跑 `make_assets.py`
   刷新 server.zip 再构建 APK，上句才成立（见第 8 节）。

目录对照：排队文件（`import-*.gfsave.zip` / `.part` / `.src`）在应用内部存储
`getFilesDir()`；服务端工作目录是 `getExternalFilesDir(null)/gfserver`
（`ServerService.java:37-39`），`backup/` 在它下面。手机端跑的是 assets/server.zip
解包出来的 `gfserver.py`（`launcher.py`：chdir 到解包目录后 `runpy` 执行），
`content/player/`、`data/` 的相对布局与 PC 一致——但**不是** `server/gfserver.py`
的同一份：server.zip 由 `android-server/tools/make_assets.py` 手工生成（Gradle
不自动刷新），2026-11-07 18:47 这份内嵌旧版（sha256 前 8 位 `bec39d41`、1197 行，
uid 硬编码 `LOCAL_UID="9900001"`、全文无 `account_uid`/`_UID_CACHE`），而
`server/gfserver.py`（`b7775dff`、1277 行，uid 跟随逻辑在 364-387 行）是其后
20:51 的新版，两者相差 80 行。

## 7. 服务端 uid 跟随存档的规则

`gfserver.py:300-304` 的约定：**uid 不写死，按优先级
`GF_UID` 环境变量 → 存档 `l1.json` 的 `user_info.id` → 默认 `9900001`**。
导入别人的存档（覆盖 `content/player/l1.json`）后，下次登录会话 uid 自动变成
存档里的 id，与客户端本地存档一致。

- `account_uid()`（`gfserver.py:364-387`）：先看 `GF_UID`（非空即用）；否则读
  `content/player/l1.json` 的 `user_info.id`。l1 按 mtime 缓存——导入/覆盖存档后
  **无需重启服务端**，下次取 uid 即跟随（`gfserver.py:367-372`）。
- 读失败兜底：坏 JSON / 缺键 / 读取瞬间不可读（如导入写锁窗口）→
  `_read_uid_or_none` 回 None，本次回 `DEFAULT_UID="9900001"`，且**不落缓存**、
  mtime 变化后重试（`gfserver.py:341-361,377-387`）。与 `load_l1_text` 的
  「读成功才更新缓存」同口径——并发导入时 `Index/index` 回 `error:0` 而不是 500
  （`gfserver.py:326-330`）。
- 会话签发链路：passport 登录（`cnLogin`/`cnTokenRf`）下发的
  `open_id = "loc_openid_" + account_uid()`（`gfserver.py:940`）；
  `getUidEnMicaQueue` 用它 `issue_session` → `SESSIONS` 登记 `{uid → sign}`，
  sign 由 openid 确定性派生（sha256 前 32 hex，重启不变，`gfserver.py:394-425`）。
  之后 `Index/index` 等业务接口按表单 uid 查 `sign_of`
  （`gfserver.py:1003-1011,1101-1103`）。
- 服务端启动时的初始 `SESSIONS` 键取模块导入那一刻的 `account_uid()`
  （`gfserver.py:404-409`）；运行中改档后，下次登录 `issue_session` 会以新 uid
  **新增**会话条目，旧条目仍留着。
- 与 savepack 的分工：打包工具**不做** 9900001 归一（`normalize.py:5-7`、
  `__init__.py:16-17`「存档内不做 9900001 归一——服务端跟随该 id」）。包里的
  `l1.user_info.id` 是什么，服务端登录链路就用什么；`meta.uid` 与它不一致会被
  verify 拦下（`packer.py:268-273`）。
- 想固定会话 uid（不改存档）：PC 侧设 `GF_UID` 环境变量（`gfserver.py:370-372`）。

## 8. 已知边界

- **B 侧只有四类数据**：live 端点表只有 `Friend/list`、`Index/getMailList`、
  `Index/rank`、`Index/getEventInfo` 四个只读接口（`live.py:36-41`）。
  **订单、账号绑定、风控、客服工单拿不到**（本条口径来自需求给定 + 端点表佐证：
  写接口不发、也无参数化入口）。
- **首次登录会触发 settle 写档**：客户端拿 L1 的入口 `Index/index` 在返回前跑
  15 项登录结算（到期修复/电子脉冲/救助站动物/卡琳娜/格琳娜邮件/部队技能/情报中心/
  探索归来/特效道具/模拟作战播种/预设槽键/融合势能/图鉴/黑卡镜像/载具键，
  `gfserver.py:1016-1090`），有到期项时经 `state.mutate` **写回 l1.json**
  （`state.py:85-91`）。所以导入后第一次登录就可能改写存档；想保住「纯导入档」，
  留着包即可——包本身就是备份。
- **真机未验**：手机端导入链路（第 6 节）按代码整理，未在真机上完整验证过
  「选包 → 备份 → 替换 → 启动」一次（需求给定口径；`LOOPBACK_REPACK.md` 的真机
  遗留——服务端 App 后台保活——同样未解）。本次实跑验证的是 PC 侧：selftest
  13 步 PASS、真实 local 包打包成功。
- **assets/server.zip 是手工快照，会落后于 server/**：由
  `android-server/tools/make_assets.py` 手工生成，Gradle 构建不自动刷新
  （`app/build.gradle` 里只有 39 行的注释，没有调用它的 task）。当前
  （2026-11-07）server.zip（18:47）内嵌旧版 gfserver.py（sha256 前 8 位
  `bec39d41`、1197 行、`LOCAL_UID="9900001"` 硬编码、无 `account_uid`/`_UID_CACHE`），
  比 `server/gfserver.py`（`b7775dff`、1277 行、uid 跟随 364-387）旧 80 行——
  用这份资产出的 APK，第 7 节的 uid 跟随规则在手机端不成立（旧版 `issue_session`
  asset `gfserver.py:317-327`、passport uid asset `gfserver.py:845-848` 恒回
  9900001）。改完 `server/` 记得重跑 `python android-server/tools/make_assets.py`
  再构建 APK（本 ask 未代跑——会改写 server.zip）。
- `local+b` 命令本次未实跑（会连官方网关）；其中 pcapng 表单提取有 S12 真实抓包回归。
- sid/ticket 过期需重抓（`live.py:199-201`）。
- `mission_reward_ledger.json` 当前 server 目录不存在 → local 包只有 7 个数据文件
  （含 `data/friends.json`；「存在才拷」，`packer.py:45-51`）。
- `--out` 文件名不符合契约 `save-<uid>-<yyyymmdd>.gfsave.zip` 只告警不拒绝；手机端
  按契约名识别包（`packer.py:117-121`）——建议按契约名命名。
- 手机端对 uid 的校验弱于 PC：`user_info` 对象缺失才拒绝；`id` 缺失时日志记
  uid=未知、导入继续（`SaveImport.java:263-276`）。一致性把关在 PC 侧 verify
  （`packer.py:268-273`）。
- 服务运行中导入只排队，需再次启动才生效（`MainActivity.java:232-235`）；排队文件
  删除失败会导致下次启动重复导入一次（内容幂等，`SaveImport.java:221-224`）。
