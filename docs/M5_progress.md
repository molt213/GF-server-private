# M5 进度 —— Phase A 遗留写端点 + C2 资源预热（2026-10-02）

## 0. 一句话结论

**C2 定案：全清单 + 客户端全量下载路线可行且已验证**；A1/A2/A4 实机闭环完成，
A3 技能训练端点已实抓并实现（`Gun/skillUpgrade`），A5 邮件崩溃根因已修，
训练/强化/装备剩余端点的 handler 已就位待逐个实机走查。

---

## 1. C2 资源预热 —— 定案（取代 M4 的"清空清单+按需加载"）

### 1.1 机制（实测）

| 环节 | 事实 |
|---|---|
| 清单来源 | 服务端 `GF_MANIFEST` 环境变量选 data/cdn 下文件名；默认 `ResConfigLocal`（清空版），探测用 `ResConfigLocal.fulltrimmed.bak`（3.1MB / 5,355 条目） |
| 首启行为 | 客户端比对本地上次清单（`files/Android/New/AndroidResConfigData2018.txt`）与服务端清单，**算出缺失字节数弹"检测到有资源文件需要更新"**（首测 5599.68MB） |
| 下载 | 逐包 GET `/android3060/<62字符hash前缀><内容名>.ab`，写 `<同名>.temp` → SHA-1 校验 → 改名去掉 .temp（**缓存持久化**） |
| 断点续传 | 强杀客户端后重进，弹窗只算剩余（2057MB）→ **已完成文件不重下** |
| 完成态 | 5.5GB / 4,651 文件落 `files/Android/New/`，重启客户端**不再弹下载框**，直接进登录屏 |
| 效果 | 登录背景/主界面立绘/人形卡面全部换成 3.0600 的新资源（此前清空清单只有 APK 内置旧资源）；工厂横幅不再白框 |

### 1.2 本次修的两个服务端 bug（都必须修，否则下载会挂）

1. **同名双份 → 404**：android3060 里部分内容名有两条（32hex 清单前缀 + 62 字符客户端前缀）。
   旧逻辑"歧义宁可 404"→ 客户端反复重试卡住。现在：**大小全等即同一 bundle，任取**。
2. **索引静默过期 → 404**：`refresh_android_index` 靠目录 mtime 判重，偶发不刷新。
   现在：查不到时强制重扫一次再查。

### 1.3 交付口径（进 C1/C4）

- 交付包默认带**全清单**（`ResConfigLocal` = fulltrimmed 内容）+ android3060 全量 6.9GB。
- 干净设备首启下载 5.6GB（本机回环，实测 ~1.6%/分钟 → 全程约 45 分钟），之后永久秒进。
- 备选：仍可切回清空清单（`GF_MANIFEST=ResConfigLocal.cleared.bak`）做"快进游戏但资源旧"的对照。

---

## 2. Phase A 状态

| 线 | 端点（实抓名） | 状态 |
|---|---|---|
| A1 后勤 | `Operation/startOperation` / `finishOperation` / `abortOperation` | ✅ 早前实机全通（STC×等级加成×批次精确结算） |
| A2 建造 | `Gun/developGun` / `quickDevelop` | ✅ 早前实机通；本轮把 quickDevelop 响应恢复为全量列表（gun/item/outhouse/develop_act 全表） |
| A3 技能训练 | **`Gun/skillUpgrade`**（实抓 2026-10-02） | ✅ **实机验证**：请求 `{skill, if_quick, gun_with_user_id, upgrade_slot, to_level}`；响应 `squad_skill_slot`（dict，项 {id,slot,endTime,skill}，反汇编 RequestSquadUpSkill 定案）；实机把 M16A1 技能 3→4、训练位落库 |
| A3 梯队训练 | `Squad/SquadTraining` / `SquadTrainFinish`（推断名） | handler 已实现（含 `squad_train_act_info` 行 + 电池/报告书口径），端点名待实抓校正 |
| A3 梯队强化 | `Squad/SquadStrengthen`（推断名） | handler 已实现（strengthen_info 属性直落 squad 行），端点名待实抓 |
| A3 芯片强化 | `Squad/SquadChipStrengthen`（推断名） | handler 已实现（chip_add_exp + mp/ammo/mre/part 响应键为反汇编定案），端点名待实抓 |
| A4 装备制造 | **`Equip/develop`** / **`Equip/quickDevelop`** / **`Equip/finishAllDevelop`** / `Equip/produceRecover` | ✅ **全部实机验证**：开工（扣四资源+装备契约、写 act 行、客户端倒计时）→ 立即完成（弹确认框→扣快速契约→出装备）→ 领取全部（+4 件、act 清空）→ **重登保持**；响应键按反汇编补齐（`equip_with_user_add_list`/`fairy_with_user_add_list`/`cost_item3_num`/`equip_with_user`） |
| A5 邮件 | `Index/getMailList` 等 | ✅ 崩溃根因已修：`mail_list` 必须是 **dict（键=邮件 id）**，回 list 会让 `RequestMailList` 抛 "not a dictionary"；领取/删除/锁定 handler 已实现（GetMailResource/QuickGetResourceInMails/DeleteMails/LockMail/GetOneMail） |
| A5 签到 | `Index/attendance` | 响应结构已定（反汇编键表 + 实机踩坑）：`attendance_type1/2` 必须是**对象**且内含 `attendant1/2` **列表**（客户端 get_Count→get_Item("attendantN")→get_Count）；缺键会抛"JsonData 未初始化"并进 crashlog。handler 已按此实现 |
| A6 自律 | `Automission/*` | handler 已实现（start/quick/abort，别名兜底；线格式反汇编：`{team_ids,auto_mission_id,number,is_quick}` / `{auto_mission_id}`），端点真名待实抓 |
| C1/C3 交付包 | `start_server.bat` / `stop_server.bat` / `setup_device.bat` / `RELEASE.md` | ✅ 已落地并实测（bat 起停服成功、CRLF 校验过） |
| C4 冷启动 | — | ✅ 演练：bat 起服 → 客户端冷启 → **零下载秒进**（全清单+已缓存）→ 登录链干净 → 主界面新资源 |
| B1 战斗 schema | `docs/M5_battle_schema.md` | ✅ StartMission 线格式 + FriendTurn/WithDraw/AbortMission 键 + 方法地址表 |

### 2.1 顺带修的服务端 bug

- **`Battlepass/index` 路由错**：`serve_gateway` 用 `act = parts[-1]` 判 `index` 主数据，
  导致**所有以 /index 结尾的端点**（Battlepass/index 等）被当成主数据回 2MB L1 →
  客户端 `PassOrderUserData.SetData` 读缺键 → "JsonData 未初始化" 异常。
  现在按 `Ctl/Act` 全键判定，只认 `Index/index`。

---

## 3. 实机调试方法论（本轮新增，务必沿用）

1. **`adb shell logcat -s Unity:V`** —— 客户端**完整**请求/响应日志（Enqueue/Dequeue、
   我们回包的全文、调用栈）。比上传的 crashlog 快得多，是排障第一现场。
   （注意 `logcat -c` 会清掉 Unity 缓冲，别随手清。）
2. **按钮坐标一律用像素测量**：截图上按颜色找 bbox（PIL 读 png，找黄色/白色连通区），
   不要目测。目测误差 ~80px 足以让点击落到别的控件上（本轮踩了两次：
   技能"开始训练"实际在 (1403,860)，弹窗"确定"在 (1119,758)）。
3. **"程序运行错误! 请重新登录! #<base64>"** = 客户端解析响应失败（弹原始信封）。
   触发后**强制重登**。要避免：新端点的响应键必须按反汇编补齐，别回空对象。
4. 未注册端点会回 `{"gfserver_unhandled": "Ctl/Act"}` —— 客户端 crashlog/logcat 里
   能看到真实端点名，用它校正 handler 注册名（本轮靠它抓出 4 个真名）。
5. 弹窗确认类按钮（立即完成/开始训练）都是**两步**：先点按钮 → 弹确认框 → 点"确定"。

---

## 4. 缺口（按优先级）

1. **战斗（Phase B）**：B1 schema 已起步（docs/M5_battle_schema.md：StartMission 线格式 +
   方法地址表）；实机首探发现两个前置缺口——缺 STC `daily_pass` 表、缺章节标题图
   （`Pics/Title/chapter14`，客户端默认落到第 14 章），补齐前任务列表渲染不出来。
2. A3 梯队训练/强化/芯片强化的**端点真名**（跑一次对应 UI 动作，从 logcat 抓）。
3. A6 自律三端点真名（同上）。
4. A5 邮件面板"暂无新邮件"显示口径（数据已发但面板不显，待查）。
5. C5 收尾（M5_final.md）。

## 5. 本轮验证过的"重登保持"

- 装备领取全部：+4 件 → 重登后槽位清空、装备表 552 件 ✓
- 技能训练：M16A1 技能 3→4 + `squad_skill_slot` 落库 → 重启客户端后仍在 ✓
- 建造/后勤：早前 M4/A1 已验证
