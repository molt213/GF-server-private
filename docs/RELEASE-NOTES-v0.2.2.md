# v0.2.2 发布说明

说明初稿：2026-12-21；最后更新：2026-12-26。v0.2.2 尚未公开发布，实际发布日期以发布页为准。版本：`0.2.2` / `versionCode 4`。产物：服务端 APK `app-debug.apk`。

## 本版内容

### 装备 / 芯片上锁
- 装备上锁/解锁（`Equip/changeLock`）按客户端 CheckONE 契约修复：读取请求中的 `lock` / `unlock` 数组，显式写入 `is_locked`（不再做 1↔0 取反），响应返回明文 `[]` 并登记 `PLAIN_ACK_ROUTES`；修复前点装备锁必弹「程序运行错误！请重新登录」。
- 芯片上锁/解锁（`Chip/changeLock`）同步核实并修正：读取 `lock_chips` / `unlock_chips` 数组、显式置 `is_locked`、返回明文 `[]` 并登记 `PLAIN_ACK_ROUTES`。

### 敌方 AI 与回合结算
- 敌人移动决策接入三级优先：敌队 `5035.ai` / `ai_content` 优先；敌队 `ai=0` 且 `5035.if_stay=1` 时驻守不动；否则使用关卡级 `5016.enemy_ai_type`。夜战/通用 `-1` 按随机 AI 处理（2026-12-21 定）。
- 按配置执行随机、进攻指挥部、巡逻（`ai_content` 路线，含 1 格警戒）、警戒（`ai_content` 范围）、扩张、锁定等 AI；每个敌方实例每回合只走一格。
- 敌人移动不再避让我方梯队所在点：敌人撞上我方梯队即触发战斗。
- 敌方回合结束（`Mission/endEnemyTurn`）按与己方相同的占领规则结算：敌方占据的非敌占点在回合结束后归属敌方；敌我同点不占领，归属留给后续战斗结算。

### 兵棋网关本地化
- 服务端启动时在同一进程内启动 `chess_gateway`（默认监听 `127.0.0.1:19711`），客户端直接连本机回环；不再依赖宿主机 `10.0.2.2:19711` 的旧网关。用 `GF_CHESS_GATEWAY_HOST` / `GF_CHESS_GATEWAY_PORT` 覆盖监听地址；`GF_CHESS_GATEWAY_DISABLE=1` 禁用进程内网关。另有 `GF_CHESS_GATEWAY` 用于覆盖下发给客户端的连接端点，不改变监听地址。

### 服务端就绪探测与「进入游戏」
- 服务启动后持续探测 8080 / 8443 端口与 `/admin/api/health`；就绪后主界面显示「运行中 · 已就绪」，未就绪时显示等待状态。
- 主界面新增「进入游戏」按钮：等待服务端就绪后再拉起游戏客户端；未就绪会给出提示，不会在未就绪时误启动。

### 后台保活
- 新增静音 `AudioTrack` + `MediaSession` 保活，并将前台服务类型声明为 `dataSync|mediaPlayback`；前台服务超时时切换回退到 `mediaPlayback` 继续运行。
- 说明：针对部分机型后台被系统挂起的反馈，这套保活改动仍需真机长时间复测确认，本版不宣称已彻底解决。

### 并发 / 下载性能
- 服务端将 TLS 握手移出 accept 线程（在工作线程完成），慢握手不再阻塞新连接。
- 启用 HTTP Keep-Alive（`timeout=15, max=200`）；文件下载支持单段 `Range` 请求并返回 `206 Partial Content`。
- 修复启动资源校验时，`live2dnew_gun_dsr50_10501` 等懒加载包中断后从 `.temp` 续传可能卡在「文件下载校验失败」的问题。此前服务端忽略 `Range` 并重发整包；现在 `/android3060/` 热更资源包下载支持单段 `Range`，返回 `206` 和 `Content-Range`，只发送请求区间内的数据。
- 监听队列（backlog）从 128 提升到 256；端口绑定失败时重试 12 次、每次间隔 0.4 秒。
- 资源索引改为分桶索引 + 分桶缓存快照（保持同源一致性并降低每次查找开销）。

### 代理自动探测
- 管理台 / 更新与拉取资源的 HTTP 代理留空时改为自动探测：先尝试直连，直连失败后探测本机 `127.0.0.1` 与模拟器宿主地址 `10.0.2.2` 上的常见 HTTP 代理端口，并用 CONNECT（HTTPS）或 GET（HTTP）验证可用性。
- 手填代理永远优先（手填时不探测、不回退）；仅支持 `http://` 代理。
- 自动探测结果会在管理台界面与拉取/检查结果中提示（如「已自动检测到代理 …」）。

### 补充修复（同版并入）
- **每日签到**：按北京时间累计领取本月下一格，断签不跳格，同日重试不重复发奖、不重写月签。L1 的 `attendance_type1_day` 存实领格数；登录和签到回包单独计算展示游标和次日可领取时间，跨月不会把上月格数带入本月。旧档有可信领取日及对应月首日锚点时，兼容旧的「累计 +1」游标。`user_record_up` 保留独立七日补给字段，`sevenAttendance` 增加 `seven_attendant` 并保留旧键。第三次实领的 2702 两列分别发道具 10603 ×24 和 `user_info.bp_pay` +24；也支持 `gun_id` 人形奖励。月表 `attendance_type` 为 1。
- **锚定构筑**：`quick` 扣槽位数 × `special_develop_quickInput` 的道具 3；普通构筑不读此券配置。成功返回 `develop_result` 与活动进度对象 `wish_gun_with_user`，内部拒单显式置两键为 null，由网关返回明文错误；`setWishGun` 的无效目标也不发成功回包。缺 `wish_gun_num` 安全拒绝并留痕；`develop_act_info.develop_type` 取自活动条件。
- **普通建造资源不足花钻石购买**：`resource` 的值为宝石成本。按单精度操作数（8.33 / 2.77）、双精度乘积向下取整（人力、弹药或口粮成本 100 → 832），同一事务扣钻并同步两份钱包。缺 `resource` 或非空全零不改档；显式空对象、非法输入、超限及余额不足拒单。成功 ACK 解码为 `[]`，HTTP 信封不加 `#`、不 gzip，仍编码。
- **快建 / 领取全部**：登录自动补齐 `item_with_user_info` 缺失的道具 id（幂等、保留数量），客户端快建数量的读取来源与显示效果待实机验证。
- **钻石 / 物资 / 自律月卡**：按北京日界每日权益幂等结算，购买当日即时到账，续费按到期日顺延 30 天；自律月卡有效期内自律作战批量上限 3→5（过期恢复 3）。
- **商店购买礼包即时生效**：成功响应返回 `Package` 形态 `prize`（含道具/人形/核心/资源），服务端购买成功即入账，客户端能否免重登显示仍待实机验证；状态 0 不白扣；选择池礼盒（融合/重装组件/人形池）无有效选择不开箱不扣箱、`_grant_prize`/`_grant_package` 遇多值池不再整包全发，`num>1` 份数缩放与 `Sangvis/exchangeMall` 回显一致。
- **前线协议**：`10606` 单一真源改为 `item_with_user_info` 并登录同步；按当期 `boxes` 解锁并发放全部（含 `unlock_items`、`battlepass_id`）；发奖全列不丢 `gift`/`coins`；`getAllBonus` 的 `free_bonus`/`paid_bonus` 返回 `Package` 值；`getBonus` 数组口径保留。
- **默认好感**：旧档 `favor` 0/缺失迁移为 50 心 = 500000；新获得已是 50 心；铁血不变。
- **大厅名称 / 展示编队 / 名片 / 改名 / 登录昵称**：`Friend/setTeam`、`setCard`、`setDorm`、`setIntro`、`setMedal`、`setMedalIsVisible` 明文 ack 与真实键落库；改名卡机制（登录幂等补 `item 13`、`Index/modName` 扣卡改名）；`Index/setUserName` 成功明文 `1`、非法 `error:9`。
- **章节自动解锁**：通关即时开放下一关/章；登录预置全部 196 主线行并翻转已有锁定行；`unlock_mission_ids` 提升到响应顶层；Lua 即时置 `Mission.open`。
- **仓库大破立绘**：STC 两个 damage 开关（`naive_damage_switch` / `skin_naive_damage_switch`）改为 `1;1`，并 bump `stc_version.json` 与 `game_config_info.json`。
- **人形扩编持久化**：`Gun/combineGun` 核心改从 `user_info.core` 读取/扣除，不再查道具 10 行；扩编后重登/重进保持编制数。
- **发奖路径坏档防护**：`_grant_package` / `_chess_grant_gift` 等发奖落账对 `*_with_user_info` 坏容器（`None`/标量/`dict`/夹杂非 dict 行）按 `state.rows_list` 归一为 list 并留痕，不再抛异常；`_merge_package` 统一下沉 `gem_pay` / `sangvis` 合并（生涯一键领取/任务/活动响应不再丢这两列）。
- **增援第二梯队自动占领**：`Mission/reinforceTeam` 仅在落点原本归属我方（belong==1）时登记增援队伍的落点行、归属与 `team_spots`。同点先复用同梯队行（优先无敌方字段），其次复用无占用空行，最后才复制模板；非我方点位（敌方/中立）拒绝登记且不改敌字段/归属。
- **主线关通关后保持关卡选择界面（Lua 热修）**：`JumpSence` / `OnClickLastScene` 仅对 5016 主线关（`campaign>=0`、`duplicate_type==0`、`if_emergency∈{0,1,3}`）且非 daily 的场景优先 `GotoScene('MissionSelection')`，活动/其他非 daily 关卡保持原生行为；`OnClickLastScene` 保留可点击闸门与有战役币的原生分支，并在 `getCoin` 检查前补回排队演出闸门（`GameData.queuePerformance.Count >= 1` 交回原生播放/`DequeuePerformance`）；结算 `Start` 对当前 Mission 缺失做判空保护（不再在 `mission.medal1/medal2` 处抛错，仍调用 `pcall(unlock_next_missions)`）。
- **进入游戏欢迎语音显示对话框（Lua 热修，待实机验证）**：修正 `Data.GetHomeAdjutantInfo()` 返回值是 `List<AdjutantInfo>` 的取值错误（按原生脚本取 `[0]`，并带 `get_Item(0)`/单对象兜底与 `home.adjutantController.adjutantInfo` 兜底），随后调用 `GetVoiceDialogCode()`/`GetVoiceCode()` → `GetCharacterDialog` + `HomeController.UpdateDialogText`，已入活跃 Lua 包并通过打包自测；防重复标记增加 5 秒兜底超时（基准为 `os.time()` 墙钟秒，不用空闲时不推进的 `os.clock`）与下次 `InitUIElements` 重排、`HomeController` 未激活时跳过等待下次触发，并在 `[gf-ui]` 留诊断。已知妥协：音频事件表实测只含 id 154–292（无 id=1），`Data.GetAudioEventClass(1)` 大概率返回 nil，此时 `type_key` 退化为 `'HELLO'`（与 `NewCharacterVoice` 表类型列一致）。只有找到非空台词、首页已激活且当前没有原生台词时才尝试显示；不保证 `HELLO` 存在或一定能显示。**尚未实机验证**，需真机进入游戏确认；本版不宣称实机通过。
- **PassBuy 刷新控制器查找过滤**：购买成功后尝试刷新 `PassOrderController`，付费轨是否即时更新仍待实机验证。回退查找（`FindObjectsOfTypeAll`）按 `gameObject.scene.name` 非空过滤非场景 prefab 资产对象，避免对 prefab 调刷新接口刷错误日志。
- **PassBuy 购买响应读取修复（Lua 热修，待设备验证）**：`CreateConnection<RequestGetBonus>` 回调参数是请求对象（`RequestGetBonus` 字段只有 `battlepass_id/type/param/pkg`，无响应字段），真实响应由 `RequestGetBonus.SuccessHandleData(WWW)` 从 `www.text` 经 `ConnectionController.DecodeAndMapJson` 解码；现用 `util.hotfix_ex` 包装 `SuccessHandleData` 捕获 `www.text` 并解码，`read_status`/`remember_unlock_items` 只认真实响应根（`RequestResult.jsonData` 或 `JsonData`），不再把请求对象当 `JsonData`（旧 `else root=data` 会使成功响应也判失败、显示「购买失败，请重试」）。新增 Lua 级用例 `tools/test_passbuy_response.lua`/`tools/test_passbuy_response.py` 覆盖成功、失败、未捕获请求对象、非 99 响应不抢捕获等路径。设备验证待做：本版不宣称已实机确认。活跃 Lua 包 `resVison` 190321 → 190322。
- **issue #3 补充反馈修复**：`_wish_cond_params` 对非 dict 事件返回 `{}`；签到奖励字段 `inf`/`1e999`/非数字/非对象行安全回 0；`auto_mission_act_info` 为 `null` 时自律 start 归一为 list 写回并响应回 list、quick/finish 正常结算；`Friend/visit` 的 `gun_with_user_list` 过滤空槽 `gun_id<=0`；`_profile_int_value` 拒绝 bool、`_int_id_list` 拒绝 bool/负数/非整型浮点；`verify_resource_manifest.py` 在 `.tmp` 不存在时自动创建。

### 2026-12-26 补充复核
- 签到锚点纠正时保留有可信领取记录的本月进度；道具坏行不再阻碍登录修复；锚定配方四资源不合法时不扣款。
- 商城锁内余额拒绝与协议换期拒绝不落盘，空奖/坏奖包不扣钻，自律月卡空权益不会修改协议库存镜像。
- PassBuy 按请求身份匹配，按所查询的期号判断权益；协议页重激活后限频重试刷新，换期或切档不继续旧任务。主线结算跳转失败时只重试跳转，不重复清理。当前 190324 已打包并通过 Lua 桩与活跃包离线核对，设备尚未验证。

### 许可与首次启动声明（新增）
- 新增根目录 `LICENSE`：PolyForm Noncommercial License 1.0.0（仅限非商业用途）；游戏素材与第三方组件权利归原权利人，不在许可范围；README 新增「许可协议」说明。
- 服务端 App 首次启动弹出一次免费声明「本软件完全免费，如果你是付费购买获取的，说明你被骗了！」（SharedPreferences 键 `first_launch_notice_shown`，仅弹一次）。
- 主界面标题区新增「项目主页」小按钮，用系统浏览器（`Intent.ACTION_VIEW`）打开 `https://github.com/molt213/GF-server`。

### 已知客户端侧现象（非服务端可归因，本轮未改）
- 战斗画面底部资源显示拖影：客户端渲染 / UI 表现，非服务端可归因，本轮未改。
- 滑动条界面卡顿：客户端界面流畅度表现，非服务端可归因，本轮未改。

### 发布门禁与版本
- 发布门禁新增递归私钥块扫描：扫描整个 APK 顶层条目与所有内嵌 zip 容器（含 `server.zip`、`server-code.zip`、`app.imy` 及其嵌套 zip），仅允许服务端运行所需的 `server.zip!certs/server.key` 与 `server-code.zip!certs/server.key`；其它任何路径出现 PEM 私钥标记即判失败。
- 内置更新验收（`tools/verify_self_update.py`）新增两项检查：首次启动免费声明（精确文案、`AlertDialog`、SharedPreferences 只弹一次）与「项目主页」按钮（`Intent.ACTION_VIEW` 打开 GitHub 地址）；并检查 `LICENSE` 为非商业许可、README 明确非商业授权范围，以及四份说明文件不含禁用词。文档约定使用「本地移植」，但门禁不检查该词是否出现。
- 版本号升至 0.2.2 / versionCode 4，内置更新门禁与 `latest.json` 版本期望同步。
- 本次尾缀修复 `ResConfigLocal.resVison` **190320 → 190321**，包长 1278696 → 1278693 字节。上次重打包前后实测 **190319 → 190320**，`asset_textlpatch` 从 1278519 变为 1278696 字节。对比紧邻备份，仅 `CommonAudioController` 改动，986 条音频元数据与清单尾部不变。首次备份 190307 不能证明此前的 190318 → 190319。随后 PassBuy 购买响应读取修复将 `resVison` 再推进 **190321 → 190322**，包长 1278693 → 1282832 字节（仅 `PassBuyPassBoxController` 脚本改动，`asset_textlpatch` sha256 `cc853da698f624159e35b25e25ca58033af1665863eb7f1bc52986e01517ab95`，尾部不变）。

## 升级说明

- 从 v0.2.1 直接覆盖安装 `app-debug.apk` 即可：存档、已下载的 11 GB 基础资源、190307 增量资源与已重建的 986 个音频 `.dat`（约 4.58 GB）全部保留，无需重新拉取 11 GB 基础卷 / 增量资源包，无需重建服务端音频缓存。
- **音频升级修复**：旧缓存中的空文件或全零 `.bytes` 可能导致无声。未取得 v0.2.0 原始样本，不能断言客户端只按长度判断。Lua 热修只移除 986 项白名单内确认为空或全零的缓存。标记读写、关闭、重命名或扫描失败会在下次加载时重试。若缺失全部音频，可能需要从本地服务端补下约 4.58 GB；未自动补齐时请在标题屏校验资源或重进游戏。
- **时序证据与复测**：历史 `tools/_rbclog.txt` 同一进程 23175 中，17:08:28.190 的 `LoginController.Awake → LoadHotFix → 3060/CommonAudioController`（1001–1004 行）早于同一线程 23320 在 17:09:10.489 的 `CheckResConfigAgain → CompareOldNewData`（1361–1364 行）。本次清理在该脚本顶层同步执行，不依赖异步回调。旧日志不能证明新版设备已完成清理或重新入队。复测应在同次启动依次核对热修加载、`[gf-audio] ... status=done`、二次检查及被删文件对应的 `.dat` 下载；再确认出声、冷启 `status=cached` 且未重复下载。
- **清单 190321**：仅在文件起点识别 `@UTF` / `CRID`。前面有零填充的同名尾缀不会被当成文件头，文件保留并重试，不发布完成标记。前后摘要见 `audio-patch-190320.json`、`audio-patch-190321.json`。客户端需增量更新 `asset_textlpatch`（约 1.3 MB），其余资源包与音频条目未变。
- **清单 190324（当前离线候选）**：相对本次取证的 190323，只更新 `PassBuyPassBoxController` 与 `CommonCombatSettlementController`。`asset_textlpatch` 为 1283433 字节，SHA-256 为 `7f4342189619ea89b1b44780d9217d9d7f258356721a74571e2cf7918b987c88`；清单 `crc=0` 是协议字段，包文件实算 CRC32 是 `9A7037C3`。190323 的历史候选为 1282675 字节、CRC32 `BF5A6754`；190322 同为历史候选，缺相邻版本原件不可复验该差分。不能用绑定 190321 的设备证据替代当前候选验证；190324 尚未实机验证。
- **本地热补丁（手动选择）**：仅服务端根目录已有普通文件 `.keep-local-resources`，且 `data/cdn/ResConfigLocal` 或 `data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab` 自身非空，才保留该项。全量 APK 解包、代码包暂存后覆盖、索引自愈（含索引不可读时的回退）分别应用该例外；证书仍校验修复，旧名文件仍清理。宿主端 `tools/fetch_resources.py` 的基础卷和每个增量卷都禁止归档落地标记或同名子树，只保留本次解包前已存在的非空文件；空文件仍更新。没有标记时不豁免任何条目，覆盖安装/热更新自愈仍要求 24 项 `CODE_EXTRA` 与代码包一致。Android 管理台的独立拉取脚本尚未同步宿主工具的保留过滤，由后续安卓端批次处理；不把标记用于本轮设备拉取验收。
- 覆盖安装后打开「GF服务端」点一次「启动」让代码包与证书生效，再点「进入游戏」（或直接进入客户端）。
- 升级后首次打开「GF服务端」会看到一次免费声明弹窗（点「我知道了」即可）；主界面标题区右侧新增「项目主页」按钮。
- v0.2.1 的音频/清单等注意事项继续适用：若此前已升级到 v0.2.1 并确认客户端音频正常、服务端音频缓存已重建且 190307 增量资源已补齐，本次只需让客户端自动补下上述约 1.3 MB 的热修包；从更早版本升级的设备仍需按 v0.2.1 说明补齐 190307 增量资源并等待 986 个音频 `.dat` 重建（约 4.58 GB）。

### 音频升级的可复核范围

- `08b95c9` 与 `41085da` 的 `CHANGELOG.md:10` 分别标记 0.2.0 和 0.2.1。`tools/compare_audio_patch.py history` 只读两版 Git 种子和 `server/audio_index.py`，按 `resname` 对照：986 项 `fileName`、`sizeOriginal`、`fileHash` 全部相同，`.dat` 摘要和压缩后长度则全部变化。例如两版索引第 655 行 `Rico.acb` 原长均为 41856，包长 42342 → 83930。这里对比的是版本库索引，不是从两份已发布 APK 提取的清单。
- 旧版 `server/gfserver.py:2610` 调用 `audio_dat.generate`；`08b95c9:server/audio_dat.py:276-279,317-320` 将按 `sizeOriginal` 生成的零流写入第二项 `.bytes`，`41085da:server/audio_dat.py:316-329` 改写真实内容。该证据证明生成逻辑，不能替代用户设备旧包样本。`tools/_con_dis.txt:377-399` 可见取长度和条件跳转，不能排除其他分支还比较摘要或压缩长度。
- 后续音频专项打包可在每次变更前后分别运行 `tools/compare_audio_patch.py snapshot MANIFEST BUNDLE`，将标准输出保存在授权的发布档案中，使用 `compare PREVIOUS.json CURRENT.json` 核对相邻版本、清单非目标内容、音频行、尾部、容器映射和 620 个 TextAsset。缺任一侧不能复验；下列整包摘要不能替代缺失的 190319 逐项快照。

本次重打包核对值（SHA-256，非 APK）：

| 文件 | 190319 | 190320 |
| --- | --- | --- |
| `ResConfigLocal` | `8f2f3915a0ebd5e2ae68d583f17fb47c23ef97ecc66dda6184fc77ba4fb47315` | `46927bf18a6e90642df77a905b229d7acfd17357d35933c30382939dd5df3f76` |
| `asset_textlpatch` | `db20891a362b3033ca1dfdb3a5e0976111f8926d132f5819d03c4a3c2a232d2e` | `efe0c2311a0d7884db541e65cbcf92eeb882d3631efde271a9d561c5e536e39f` |

## 发布前复测提示

- 后台保活在部分机型上的长时间驻留仍需真机复测。
- 欢迎语音对话框 Lua 热修通过离线打包检查与 Lua 桩测试；找不到非空台词时不显示，原生台词先出现时不覆盖。尚未在真机上确认欢迎语音与台词是否同步。
- 物资月卡的服务端每日结算已验证；玩家在线跨过北京时间午夜后，客户端是否会立即刷新物资余额，尚未验证。
- 新 APK 需重新构建后由发布门禁（含递归私钥扫描与 `verify_self_update.py`）确认 `0.2.2 / versionCode 4` 的 `latest.json`、SHA-256 与资源清单一致，并确认新增的首次启动声明 / 项目主页按钮 / 非商业许可检查通过。
