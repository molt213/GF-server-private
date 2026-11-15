# M4 写操作端点清点与方法（B1）

## 一、端点全集怎么来的（离线，不用设备）

| 来源 | 内容 | 取法 |
|---|---|---|
| `RequestUrls`（客户端 C# 类） | **524 个端点 id**（字段名，如 `EstablishBuildStart`、`SangvisGashaDraw`） | `gfport/port/out/typed_fields.v2.txt` 第 5019 行起，每行一个 `name : string` |
| `Request*` 类（389 个） | 请求字段名与类型 | 同上文件（`RequestEstablishBuildEnd` 等）；反汇编取 URL 路径 |
| 实抓日志 | 真实 URL 路径 + 请求体 | `server/logs/requests.log`（客户端实际打过来的） |
| crashLog | 响应缺哪个键 | `server/logs/crashlog.txt`（客户端异常栈 + 全量上下文） |

URL 路径规律：`POST /index.php/<worldId>/<Ctl>/<Act>`，例如
`Outhouse/establish_build_finish`、`Operation/finishOperation`、`Gun/developGun`。
**注意**：RequestUrls 的 id 与 URL 的 act 不总是一一对应（`EstablishBuildEnd` ↔
`establish_build_finish`），以实抓为准。

## 二、写端点实现方法（M4 定案）

1. **请求 schema**：从 `requests.log` 实抓（客户端一发就记下来了），或用
   `Request*` 类字段表离线推。
2. **响应 schema**：反汇编客户端回调（`dis_tool.py` + `meta_mem2.bin` 掩码字面量
   还原），取它 `get_Item` 的键名；缺键会在 crashLog 里以
   `InvalidOperationException: The JsonData instance has to be initialized first`
   （`LitJson.JsonData.get_Count`）或 `IndexOutOfRange` 现形。
3. **状态改写**：`server/state.py`（原子改写 `content/player/l1.json` + 变更日志）。
4. **响应口径**：写端点回**更新后的 L1 数据块**（客户端把块套用到本地模型），
   例如 `{"outhouse_establish_info": [row], "user_info": {...}}`。
5. **验收**：动作在客户端可完成、L1 落盘、重登后保持。

## 三、M4 已实现

| 端点 | 请求（实抓/推断） | 处理 | 状态 |
|---|---|---|---|
| `Automission/finishAutomission` | `{"auto_mission_id":136}` | 零收益结算；**键补全为 8 个**：`success_number/add_user_exp/add_gun/free_exp/add_equip` + `add_prize/add_gun_exp/add_fairy_exp` | ✅ 实机验证（异常消失，结算面板不再卡） |
| `Gun/developGun` | `{"mp":30,"ammo":30,"mre":30,"part":30,"build_slot":1,"input_level":0}` | 扣四资源 → `outhouse_establish_info`(room_id=build_slot, establish_type=101) 写 `build_starttime/build_num` | 已实现，待实机走查 |
| `Outhouse/establish_build_finish` | `{"establish_type":201,"payway":"build_coin","is_quick":false,"cost_id":0}` | 清该房间建造计时（产物 roll 待接 5005 表） | 已实现，待实机走查 |

## 四、待实现（按主线优先级）

| 线 | 端点 id（RequestUrls） | URL 路径（推断/待实抓） |
|---|---|---|
| 后勤 | `StartOperation` / `FinishOperation` / `AbortOperation` | `Operation/startOperation`、`Operation/finishOperation`(实抓) |
| 训练/强化 | `SquadTraining` / `SquadTrainFinish` / `SquadStrengthen` / `SkillBeginTraining` / `SkillTrainingFinish` / `UpgradeChip` | `Squad/*` |
| 开发 | `StartEquipDevelop` / `FinishDevelopEquip` / `QuickEquipDevelop` / `DevelopGun`(已) / `FinishDevelopGun` | `Gun/developGun`(已实抓) / `Equip/*` |
| 抽卡/采购 | `SangvisGashaDraw` / `SangvisRefreshGasha` / `SangvisResetGasha` / `Draw` / `DrawGashaPrize` / `MissionDrawEvent` | `Sangvis/gashaDraw` 等 |
| 商城 | `RMBBuyConfirm` / `GemBuyConstruction` / `GemBuyRes` / `GemBuyItem` / `GemBuyClothes` / `ExploreBuy` | `Mall/*` |
| 邮件 | `GetOneMail` / `GetMailResource` / `QuickGetResourceInMails` / `DeleteMails` / `LockMail` | `Index/getMailList`(已读) / `Mail/*` |
| 领奖 | `ActivityGetPrize` / `ActivityGetAllPrize` / `GetAttendance` / `GetReturnAttendancePrize` / `DrawShareReward` | `Index/attendance`(读已实现) 等 |
| 自律 | `StartAutoMission` / `AbortAutoMission` / `QuickAutoMission` | `Automission/*` |
| 探索 | `ExploreStart` / `ExploreGetEvent` / `ExploreCancel` / `ExploreGetReward` / `ExploreSetTeam` | `Explore/*` |
| 升级 | `EstablishUpgradeStart` / `EstablishUpgradeEnd` / `DormGetBuildCoin` | `Outhouse/*` |

## 五、坑

- **响应缺键不会 404，而是客户端抛异常**；异常进 crashLog（`Index/crashLog`），
  所以 `server/logs/crashlog.txt` 是写端点迭代的第一现场。
- LitJson 的 `Contains(key)` 守卫并不总在：`get_Item(key).Count` 直接调用时，
  缺键返回**未初始化** JsonData（非 null），`get_Count` 才炸——所以"空对象"不是
  安全兜底。
- 部分方法体在磁盘 .so 上被反作弊按方法加密，反汇编会拿到空体；掩码字面量要走
  `tools/meta_mem2.bin`（字符串表 @272，数据 @307464）。
- 响应里的资源/道具数值在 L1 里全是**字符串**（`"8888"`），改写要保持字符串类型。
