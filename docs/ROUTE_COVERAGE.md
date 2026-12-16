# 路由覆盖审计（客户端 × 服务端）

> 自动生成于 2026-11-20 15:06:18。重跑：`python tools/route_audit.py`

## 输入

| 来源 | 数量 | 路径 |
|---|---|---|
| 静态表（客户端 RequestUrls） | 511 | `tools\_simrecon_requrls_map.out` |
| 抓包路由（PC 实抓） | 83 条（routes-20261118-223505.json、routes-20261118-224522.json、routes-20261118-225038.json） | `D:\claude\gf\gfserver\.tmp\routes\*.json` |
| 请求日志（安卓设备实打） | 90 条 | `.tmp\dev\requests.log` |
| 服务端 handler | 518 个 | `server\handlers.py` |
| 网关内联端点 | 6 个 | `server\gfserver.py` |
| 其中明文 ack | 121 个 | `server\gfserver.py` |

## 总览

| 分级 | 条数 | 含义 |
|---|---|---|
| S0 别名 | 3 | 服务端用另一个名字实现了 |
| **S1 实证缺口** | **0** | 安卓客户端真的打过、服务端没有 → 点到就弹错误 |
| S1p 仅 PC | 1 | 只有 PC 抓包有、安卓静态表没有 → 本地移植不用补 |
| S1s 静态表缺口 | 10 | 客户端发过、服务端也有，静态表里没有（证明表不全） |
| S2 数据支撑 | 0（0 个模块） | 静态表有、模块在 l1 有数据 → 可补 |
| S3 无数据 | 29（5 个模块） | 静态表有、模块在 l1 无任何数据 |
| S4 死路由 | 29 | handler 有、静态表没有 |

## S0 别名（已覆盖，不用补）

| 客户端路由 | 服务端实现 | 抓包 | 日志 | 历史 |
|---|---|---:|---:|---:|
| `Index/getResourceInMail` | `Index/getMailResource` | 0 | 2 | 4 |
| `Gun/gunEquip` | `Equip/gunEquip` | 0 | 0 | 1 |
| `Dorm/spare_modify` | `Dorm/spare_name_modify` | 0 | 0 | 1 |

## S1 实证缺口（必补）

「历史」= 2026-11-18 那轮设备日志里的调用次数（当前日志已轮转，见 `HISTORICAL_GAPS`）。

（无 —— 客户端打过的全部有 handler）

## S1p 仅 PC 客户端（安卓静态表里没有，本地移植不用补）

| 路由 | 抓包 | 日志 | 历史 |
|---|---:|---:|---:|
| `Index/getUidPC` | 1 | 0 | 0 |

## S1s 静态表缺口（客户端发过、服务端也有，静态表里没有）

这组不是缺口，而是**静态表不全的证据**：下面这些端点客户端真的发过，但 511 条 `RequestUrls::.cctor` 表里没有。所以差集必须以实抓/日志为准，静态表只能当「候选全集」参考。

| 路由 | 服务端实现 | 抓包 | 日志 | 历史 |
|---|---|---:|---:|---:|
| `Index/getUidEnMicaQueue` | `Index/getUidEnMicaQueue` | 0 | 150 | 0 |
| `Index/version` | `Index/version` | 1 | 162 | 0 |
| `Mission/endTurn` | `Mission/endTurn` | 1 | 0 | 0 |
| `Returnback/getAttendancePrize` | `Returnback/getAttendancePrize` | 0 | 6 | 0 |
| `Returnback/getAvgPrize` | `Returnback/getAvgPrize` | 0 | 4 | 0 |
| `Returnback/getInviteInfo` | `Returnback/getInviteInfo` | 0 | 2 | 0 |
| `Returnback/getInviteName` | `Returnback/getInviteName` | 0 | 2 | 0 |
| `Returnback/getInvitePrize` | `Returnback/getInvitePrize` | 0 | 4 | 0 |
| `Returnback/getQuestActivePrize` | `Returnback/getQuestActivePrize` | 0 | 6 | 0 |
| `Returnback/getQuestPrize` | `Returnback/getQuestPrize` | 0 | 4 | 0 |

## S2 静态表有 + 模块有数据（按 l1 数据量排序）

这些端口客户端**可能**会打（静态表里有），服务端还没实现，但模块在 l1 里确实有玩家数据 —— 补了口能回出东西。

（无）

## S3 静态表有 + 模块无数据（盲补风险高）

| 模块 | 缺口 | 原因 |
|---|---:|---|
| Bingo | 4 | l1 无对应键 |
| Chess | 1 | chess_team=0 chess_gasha_acquired=0 chess_ticket_daily=0 |
| Factory | 3 | l1 无对应键 |
| Guild | 20 | l1 无对应键 |
| Manual | 1 | 未登记模块 |

<details><summary>Bingo（4 条）</summary>

```
Bingo/choose_num
Bingo/random_num
Bingo/tasklists
Bingo/user_bingo_info
```
</details>

<details><summary>Chess（1 条）</summary>

```
Chess/getTeamList
```
</details>

<details><summary>Factory（3 条）</summary>

```
Factory/complete
Factory/receive
Factory/unlockBuildSlot
```
</details>

<details><summary>Guild（20 条）</summary>

```
Guild/applyForGuild
Guild/create
Guild/data
Guild/dismissGuild
Guild/find
Guild/handleApply
Guild/handleInvite
Guild/impeach
Guild/invite
Guild/leaveGuild
Guild/makeOver
Guild/recallApply
Guild/recallInvite
Guild/removeMember
Guild/rename
Guild/updateAnnouncement
Guild/updateFlag
Guild/updateGuildMemberIntro
Guild/updateUserLv
Guild/vicePresident
```
</details>

<details><summary>Manual（1 条）</summary>

```
Manual/like
```
</details>

## S4 死路由（handler 有、静态表无）

服务端多写的。可能是历史兼容（PC 抓包有而安卓静态表没有）、也可能是名字拼错导致客户端永远打不到。

```
Automission/abortAutoMission
Automission/quickAutoMission
Automission/startAutoMission
Equip/FinishAllDevelopEquip
Equip/FinishDevelopEquip
Equip/QuickEquipDevelop
Equip/StartEquipDevelop
Equip/startDevelop
EstablishUpgradeEnd
EstablishUpgradeStart
Gun/developMulti
Gun/finishAllDevelopGun
Gun/finishDevelopGun
Gun/finishSkillUpgrade
Gun/getAllDevelopGun
Gun/skillUpgradeFinish
Index/lockMail
Mission/friendTeamTurn
Sangvis/quickUpgrade
Squad/SquadChipStrengthen
Squad/SquadFinishSkill
Squad/SquadStrengthen
Squad/SquadTrainFinish
Squad/SquadTraining
Squad/SquadUpSkill
UnlockChip
UpgradeChip
UpgradeChipList
Vehicle/exchangeEnergyMission
```

## 裸名 handler（只有 PC 多斜杠 URL 才解析得到）

客户端安卓形态 `/index.php/1000Ctl/Act` 解析出的 key 一定是 `Ctl/Act`；下面这些注册名不含 `/`，安卓客户端永远打不到：

```
EstablishUpgradeEnd
EstablishUpgradeStart
UnlockChip
UpgradeChip
UpgradeChipList
```

