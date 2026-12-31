# v0.2.2 发布说明

说明初稿：2026-12-21；最后更新：2026-12-30（热修：恢复 fake-ip 兼容；PR #3 客户端 Lua 热修合入活跃 `asset_textlpatch` 并重建 190331 清单与候选 APK）。版本：`0.2.2` / `versionCode 4`。产物：服务端 APK `app-debug.apk`。

## 热修（2026-12-30）

- 修复 v0.2.2 合并时删除 v0.2.1 fake-ip 兼容导致的回归：手机 VPN（Clash / mihomo 等 TUN fake-ip 模式）下 `github.com` 解析到 `198.18.0.0/15` 时，更新检查报「拒绝环回/私有/保留地址」。现恢复为仅对域名解析到 fake-ip 池（`198.18.0.0/15`、`fdfe:dcba:9876::/48`）放行且只连接 fake-ip 地址；IP 字面量与真实私有/环回/保留地址仍一律拒绝。
- 同 versionCode 4 / versionName 0.2.2 重建并替换 v0.2.2 Release 资产，签名证书不变（`fe353c51…`）；旧版 0.2.2（`57981870…`）请重新下载覆盖安装。

## 本版内容

### 装备 / 芯片上锁
- 装备上锁/解锁（`Equip/changeLock`）：读取 `lock` / `unlock` 数组，按操作显式写入 `is_locked`，不再反转旧值。
- 芯片上锁/解锁（`Chip/changeLock`）：读取 `lock_chips` / `unlock_chips` 数组，同样显式写入 `is_locked`。这两路和下文的成功 ACK 都是**解码后**为 `[]`；HTTP 响应体仍编码，不加 `#` 前缀、不 gzip。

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
- `/android3060/` 热更从 `.temp` 清空后发出的 `bytes=0-` 按全量 `200` 处理；命中有效区间的续传回 `206` 与 `Content-Range`。文件先打开，再以同一文件句柄计算长度并发送；索引命中后文件消失仍回 `404`。离线验证了状态、响应头、区间字节及删除／替换竞态；设备实际续传与整包端到端摘要尚未核验。
- 监听队列（backlog）从 128 提升到 256；端口绑定失败时重试 12 次、每次间隔 0.4 秒。
- 资源索引改为分桶索引 + 分桶缓存快照（保持同源一致性并降低每次查找开销）。

### 代理自动探测
- 管理台拉取资源时，代理留空会先用 GET 探测直连；失败后才探测本机 `127.0.0.1` 与模拟器宿主地址 `10.0.2.2` 的常见代理端口。无论资源目标是 HTTP 还是 HTTPS，代理探测和实际传输都要求 `http://` 代理支持向已校验的公网数字 IP 发 CONNECT。代理拒绝 CONNECT 时，不改用旧式代理 GET，也不把目标域名交给代理解析。
- Android 自更新单独用 `latest.json` 探测直连；清单和 APK 下载也复用固定地址传输，逐跳校验公网地址，禁止 HTTPS 降级为 HTTP。原域名仍用于 HTTP Host 和 TLS 证书校验/SNI，不用于代理 CONNECT 选路。
- 两路都以手填 `http://` 代理优先：不自动探测，代理失败不回退直连。自动探测选中的代理会在管理台的拉取或更新检查结果中提示。

### 补充修复（同版并入）
- **每日签到**：按北京时间累计领取本月下一格，断签不跳格，同日重试不重发、不重写月签。L1 的 `attendance_type1_day` 存实领格数；登录和签到回包分别投影展示游标及可领取时间，只有下发时间受 Int32 上限影响。可信旧档的「累计 +1」游标可只读兼容；七日补给独立。第 3 格奖励包 2702 的 `10603 ×24` 和 `user_info.bp_pay +24` 各入账一次；也支持 `gun_id` 人形奖励。月表 `attendance_type` 为 1。
- **锚定构筑**：`quick` 按槽位数 × `special_develop_quickInput` 扣道具 3；普通构筑不读快建券配置。成功返回 `develop_result` 和 `wish_gun_with_user` 进度对象；内部拒单明确将两键置 `null`，网关返回 `error:202`（`setWishGun` 无效目标同样不走成功）。缺 `wish_gun_num` 拒绝并留痕；`develop_act_info.develop_type` 取自活动条件。
- **普通建造资源不足花钻石购买**：`resource` 的值为宝石成本。按单精度操作数（8.33 / 2.77）、双精度乘积向下取整（人力、弹药或口粮成本 100 → 832），同一事务扣钻并同步两份钱包。缺 `resource` 或非空全零不改档；显式空对象、非法输入、超限及余额不足拒单。成功 ACK 解码为 `[]`，HTTP 信封不加 `#`、不 gzip，仍编码。
- **快建 / 领取全部**：登录自动补齐 `item_with_user_info` 缺失的道具 id（幂等、保留数量），客户端快建数量的读取来源与显示效果待实机验证。
- **钻石 / 物资 / 自律月卡**：按北京日界每日权益幂等结算，购买当日即时到账，续费按到期日顺延 30 天；自律月卡有效期内自律作战批量上限 3→5（过期恢复 3）。
- **商店购买礼包即时生效**：成功响应返回 `Package` 形态 `prize`（含道具/人形/核心/资源），服务端购买成功即入账，客户端能否免重登显示仍待实机验证；状态 0 不白扣；选择池礼盒（融合/重装组件/人形池）无有效选择不开箱不扣箱、`_grant_prize`/`_grant_package` 遇多值池不再整包全发，`num>1` 份数缩放与 `Sangvis/exchangeMall` 回显一致。
- **前线协议**：`10606` 单一真源改为 `item_with_user_info` 并登录同步；按当期 `boxes` 解锁并发放全部（含 `unlock_items`、`battlepass_id`）；发奖全列不丢 `gift`/`coins`；`getAllBonus` 的 `free_bonus`/`paid_bonus` 返回 `Package` 值；`getBonus` 数组口径保留。
- **默认好感**：旧档 `favor` 0/缺失迁移为 50 心 = 500000；新获得已是 50 心；铁血不变。
- **大厅名称 / 展示编队 / 名片 / 改名 / 登录昵称**：`Friend/setTeam`、`setCard`、`setDorm`、`setIntro`、`setMedal`、`setMedalIsVisible` 成功时返回编码的 HTTP 响应体（无 `#` 前缀、不 gzip，解码为 `[]`），并按真实键落库；改名卡机制（登录幂等补 `item 13`、`Index/modName` 扣卡改名）；`Index/setUserName` 成功明文 `1`、非法 `error:9`。
- **章节解锁**：主线确有胜场时创建或解锁配置指向的后续关卡，保留旧行的勋章、胜场与评级；登录根据历史胜场补开放并补缺行，不强开旧档无胜场的锁定首关。撤退接口的胜利响应可在顶层下发 `unlock_mission_ids`，胜利对象也可带 `gf_story_rows`；两者是服务端胜利响应字段，不是上文的空数组成功 ACK。190327 挂载的结算 Lua（190329 沿用）在 `AnalysisMissionResult` 中仅在原生接受主线胜利后消费 `gf_story_rows`，补缺行、解除关闭标记并保留旧进度，不消费 `unlock_mission_ids`。隔离 Lua 桩覆盖缺行、旧关闭、旧进度、日常/活动/失败及重放；客户端即时刷新待实机验证。
- **活动配置与仓库大破立绘**：活动配置、客户端版本键与生成表包一并提交。只有提交记录（HEAD）可读、当前代失效且记录中的上一代通过校验，才回退读取上一完整代，不重新打包；整份记录不可读或格式未知时停止读取，不猜代、不重建。有记录但没有可校验的当前代或上一代时，也不回到旧基线。没有提交记录时，无法证明同代的旧版活动文件保留原件但不继续生效，暂用已校验的 APK 基线和默认活动状态；请按管理台提示确认草稿后重新应用。5180 到期随机箱及关联人形池的到期调用函在**下次重建配置表时**清除到期串，不在启动时清理。基线 `naive_damage_switch` / `skin_naive_damage_switch` 均为 `1;1`，同步 `stc_version.json` 与 `game_config_info.json`；大破立绘实际显示待实机验证。
- **人形扩编持久化**：`Gun/combineGun` 核心改从 `user_info.core` 读取/扣除，不再查道具 10 行；扩编后重登/重进保持编制数。
- **发奖路径坏档防护**：`_grant_package` / `_chess_grant_gift` 等发奖落账对 `*_with_user_info` 坏容器（`None`/标量/`dict`/夹杂非 dict 行）按 `state.rows_list` 归一为 list 并留痕，不再抛异常；`_merge_package` 统一下沉 `gem_pay` / `sangvis` 合并（生涯一键领取/任务/活动响应不再丢这两列）。
- **增援第二梯队自动占领**：`Mission/reinforceTeam` 仅在有效部署类型且落点权威归属为我方（`belong==1`）时登记增援队伍的落点行、归属与 `team_spots`。同点先复用同梯队行（优先无敌方字段），其次复用无占用空行，最后才复制模板；非我方点位（敌方/中立）拒绝登记且不改敌字段/归属。
- **主线关通关后保持关卡选择界面（Lua 热修）**：`JumpSence` / `OnClickLastScene` 仅对 5016 主线关（`campaign>=0`、`duplicate_type==0`、`if_emergency∈{0,1,3}`）且非 daily 的场景优先 `GotoScene('MissionSelection')`，活动/其他非 daily 关卡保持原生行为；`OnClickLastScene` 保留可点击闸门与有战役币的原生分支，并在 `getCoin` 检查前补回排队演出闸门（`GameData.queuePerformance.Count >= 1` 交回原生播放/`DequeuePerformance`）；结算 `Start` 只保护结算后的当前关卡奖章写入：缺少当前 `Mission` 行时跳过 `medal1` / `medal2` 写入。
- **首页欢迎对话框（Lua 热修）**：隔离 Lua 桩以 `UpdateHomeAdjutant(true)` 期间原生播放返回有效 ID 为触发证据。播放失败、台词缺失、页面失活或已有原生台词时不补显示；不会自行启动欢迎音频。实际设备上的播放、显示及同步仍待复测。
- **PassBuy 刷新控制器查找过滤**：购买成功后尝试刷新 `PassOrderController`，付费轨是否即时更新仍待实机验证。回退查找（`FindObjectsOfTypeAll`）按 `gameObject.scene.name` 非空过滤非场景 prefab 资产对象，避免对 prefab 调刷新接口刷错误日志。
- **PassBuy 购买响应读取修复（Lua 热修，待设备验证）**：190322 历史补丁曾用 `util.hotfix_ex` 包装 `RequestGetBonus.SuccessHandleData`。当前在该方法用 `xlua.hotfix` 显式卸载、受保护调用并重装钩子；用 `DecodeAndMapJson` 解码 `www.text`，不把 `CreateConnection` 回调中的请求对象当响应。查询报价不触发原生发奖；仅有效、匹配同一期且未处理的购买回包交给原生处理。隔离 Lua 桩覆盖报价、回包失败和成功处理；实际权益刷新待设备验证。
- **issue #3 补充反馈修复**：`_wish_cond_params` 对非 dict 事件返回 `{}`；签到奖励字段 `inf`/`1e999`/非数字/非对象行安全回 0；`auto_mission_act_info` 为 `null` 时自律 start 归一为 list 写回并响应回 list、quick/finish 正常结算；`Friend/visit` 的 `gun_with_user_list` 过滤空槽 `gun_id<=0`；`_profile_int_value` 拒绝 bool、`_int_id_list` 拒绝 bool/负数/非整型浮点；运行 `verify_resource_manifest.py` 前须准备仓库内普通 `.tmp` 目录，不能是链接或重解析点。

### 合作者分支与补充复核
- 同版合入 `sanhuaz/integration` 的战斗回合与前线协议结算、成就/生涯、签到和 190318 客户端补丁工作；离线检查不能替代固定历史门裁决（该门原始退出 1，见下文）。
- 同点混编移动只移指定枪娘梯队或铁血队，原点保留其他单位、守军和血量；整局败场清掉尚未结算的接敌队号，避免同图重开时选错队。
- 签到锚点纠正时保留有可信领取记录的本月进度；道具坏行不再阻碍登录修复；锚定配方四资源不合法时不扣款。
- 商城锁内余额拒绝与协议换期拒绝不落盘，空奖/坏奖包不扣钻，自律月卡空权益不会修改协议库存镜像。
- PassBuy 按请求身份匹配，按所查询的期号判断权益；协议页重激活后限频重试刷新，换期或切档不继续旧任务。主线结算跳转失败时只重试跳转，不重复清理。190324 和 190326 的 Lua 桩与包核对仅作历史记录，不作为当前候选的实机证据。

### 本地双档（PR #3）
- 本地移植版的「GF服务端」全新安装时默认使用新号；已脱敏的旧示例号仍可选择。两档可来回切换，各自保存进度。覆盖升级应沿用现有存档与选档现场，不以任一初始档重置进度；请先备份再覆盖安装。
- MuMu NX（Android 15）管理台实机双档：未受管原档切到新号时自动保存 `local` 槽（176237B）；新号实时导出的 3 成员 `l1`/`mail`/`friends` 哈希与内置新号种子一致，管理台显示「当前账号：新号」；再切回本地档后服务恢复就绪，导出 8 个存档文件哈希与切换前逐项一致，新号另存 `new` 槽（24638B），管理台显示当前账号为本地档。
- 未做清空数据后的全新安装实机复测；默认新号首装由构建/逻辑测试覆盖。

### 许可与首次启动声明（新增）
- 根目录 [LICENSE](../LICENSE) 为 PolyForm Noncommercial License 1.0.0，仅授权本项目作者原创的服务端代码、工具与脚本、文档，限非商业用途。游戏素材与第三方组件权利归原权利人，不在许可范围；README「许可协议」直接链接根许可证。
- 服务端 App 首次启动弹出一次免费声明「本软件完全免费，如果你是付费购买获取的，说明你被骗了！」（SharedPreferences 键 `first_launch_notice_shown`，仅弹一次）。
- 主界面标题区新增「项目主页」小按钮，用系统浏览器（`Intent.ACTION_VIEW`）打开 `https://github.com/molt213/GF-server`。

### 已知客户端侧限制
- **物资月卡回包丢失**：权益已写入服务端钱包，显示增量至多交付一次。回包未送达时同一会话不自动重发增量，也不应重买；重新登录会用完整钱包校准，之后首页不再重复加这笔权益。尚无证据表明 506 客户端断线恢复后会自动请求 `Index/index`。待在隔离 MuMu 中，于 `Index/home` 回包送达前断网，再恢复网络，观察是否重新登录及客户端余额是否与服务端一致。
- 战斗画面底部资源显示拖影：客户端渲染 / UI 表现，非服务端可归因，本轮未改。
- 滑动条界面卡顿：客户端界面流畅度表现，非服务端可归因，本轮未改。

### 发布门禁与版本
- 发布门禁新增递归私钥块扫描：扫描整个 APK 顶层条目与所有内嵌 zip 容器（含 `server.zip`、`server-code.zip`、`app.imy` 及其嵌套 zip），仅允许服务端运行所需的 `server.zip!certs/server.key` 与 `server-code.zip!certs/server.key`；其它任何路径出现 PEM 私钥标记即判失败。
- 内置更新验收（`tools/verify_self_update.py`）新增两项检查：首次启动免费声明（精确文案、`AlertDialog`、SharedPreferences 只弹一次）与「项目主页」按钮（`Intent.ACTION_VIEW` 打开 GitHub 地址）；并检查 `LICENSE` 为非商业许可、README 明确非商业授权范围，以及四份说明文件不含禁用词。文档约定使用「本地移植」，但门禁不检查该词是否出现。
- 版本号升至 0.2.2 / versionCode 4，内置更新门禁与 `latest.json` 版本期望同步。
- **候选 APK（2026-12-30 PR #3 Lua 热修重建，替换 2026-12-29 构建；每轮门禁 clean 重建会重签并改变 SHA-256，本节不把单次摘要固定为“当前值”）**：`app-debug.apk` 374,688,008 B；截至 2026-12-30 22:00 门禁重建后的磁盘状态（`.tmp/v022-candidate/app-debug.apk` 与 `android-server/app/build/outputs/apk/debug/app-debug.apk` 同值，22:00:05）SHA-256 为 `526e56899a31e9f2007f522bdf915dd675ea4ef03c9cadf3433d2ad31e22dc14`；当时 `.tmp/v022-candidate/app-debug.prev.apk` 为 21:40 候选 374,688,008 B / SHA-256 `22950193a8b8ec5f153e4e880787d7d0e22001cc687554d4726b7b606668e6a2`；更早的 20:57 候选 `e4c1cc14dce586e5019b75207f1deb0273f76523d626a60de8b7555d960ab74a`、20:10 候选 `5793a3ccfabbe78ae56f1e98b04829ed3ee8f39594dd8efa3898467e86b3f49d`、12-30 fake-ip 热修构建 `edb33f34a2cbe774fae3a47a35147a917ec5ff1e278efeff8c7dcda5c1b5a242` 与原 12-29 构建摘要 `57981870…` 均已不在 prev 路径/已作废）。注意：`tools/build_clean_apk.py --candidate-v022` 每轮门禁都会 clean 重建并重新签名，实测连续三次构建的 `server.zip`（732 成员）与 `server-code.zip`（55 成员）内部成员内容 SHA-256 完全一致，但 zip 容器元数据、`classes3.dex`（300084→300092→300088 B）与签名相关字节会变化，APK SHA-256 会随每次重建漂移；22:00 与 21:40 两候选外层仅 `assets/server.zip`、`assets/server-code.zip`（同大小，成员内容 SHA-256 全同：732 / 55 成员）与 `classes3.dex`（均 300088 B，CRC 不同）不同，内嵌 `data/cdn/ResConfigLocal`（`58cfb4f8…`）与 `asset_textlpatch.ab`（`6e2f0cd2…`）均与磁盘一致；此处只记录截至 22:00 门禁重建后的磁盘快照，后续重建应以当次构建输出、`tools/sign_apk.py verify --profile server` 与 `tools/verify_resource_manifest.py --candidate-v022` 为准，不把该摘要当作跨重建固定常量。签名证书 SHA-256 `fe353c5114c660e109791bb7bac4a8091cdc65e59a0a03ec298875e9e8a86dcb`（`tools/sign_apk.py verify --profile server` 实跑 OK）。`tools/build_clean_apk.py --candidate-v022` 前轮构建成功（75 项检查 PASS，但末尾宿主快照门因外部并发写入 `.tmp/client_patch` 误报 exit 1；本轮已把宿主门 `.tmp` 保护范围收敛到验证依赖条目，详见 `docs/V022_PR3_LUA_FIX_REPORT.md`）；本轮按 ask 未重建 APK，实跑 `tools/verify_resource_manifest.py --candidate-v022` 为 74 PASS / 1 FAIL（唯一 FAIL 为 APK 新鲜度：本轮修改 `verify_resource_manifest.py` 后未重建 APK，下一轮门禁 build 重建 APK 后通过）；`tools/verify_self_update.py` 实跑 **25 PASS / 0 FAIL（exit 0）**：已将 `5f62602`（MD3 UI 重构）后的静态契约同步为当前 UI——`AdminActivity` 顶栏「软件更新」入口绑定 `selectModule(5)`、5 个底部页签与 `updatePage` 可见性链；`MainActivity` 的「项目主页」按钮改为 `Ui.button(...)` 并挂 `appBar`/根视图，Java 探针同步扩展；`CODE_EXTRA` 24 项，`server-code.zip` 含 31 个 Python 源，`server.zip` 含 `.builtin-seeds/new.seed.zip`（187659B）与 `legacy.seed.zip`（2052599B），无其他存档；旧包 `.tmp/relfix/app-debug.apk` 未覆盖。
- 音频尾缀修复记录为 `ResConfigLocal.resVison` **190320 → 190321**，包长 1278696 → 1278693 字节。历史重打包记录称 **190319 → 190320** 只改 `CommonAudioController`、保留 986 条音频元数据及尾部，缺 190319 逐项快照，不能在本轮复验。190307 与当前候选的累计差异不能证明 190318 → 190319。**190321 → 190322** 及包长 1282832 字节也只作历史记录。

- **回归执行范围**：原登记 300 项中仅执行逐项确认安全的 150 项，150/150 通过；其余 150 项未执行（119 held + 31 dropped），不称 300 项全套通过。
- [固定历史门差异裁决](HISTORICAL-GATE-RULINGS.md)：固定基线 `41085da7eb5c6278a43978cbdd85077a30577b16` 的当轮历史子门原始退出 `1`。逐行核对的 9 条 FAIL 均属已裁决的六组，无新增未知项；不称历史门通过，也不据此认定全量回归或候选验收通过。

## 升级说明

- 覆盖安装前请先备份存档，再升级「GF服务端」。覆盖升级不应重置进度或擅自切档。MuMu NX（Android 15）实机覆盖安装候选成功，设备 `base.apk` 摘要与候选一致；未受管旧现场升级后未自动切号，服务启动前 8 个存档哈希与备份一致；启动后仅按既有 `_startup_supply_all_teams` 将 5 个梯队人形 ammo/mre 从 4/9 归位到 5/10，`l1` 117 顶层键一致，无进度丢失。服务显示「运行中 · 已就绪」，8080/8443 监听，health `ok=true`，部署代码标记 `6d913fb4c757440799dfafd03525ff05a92d524b08f58b2b93ee16db7a613b6e` 与候选 `server-code.zip` 一致。已经完整安装且可复用的基础六卷、190307 增量资源及音频无需再下载；缺失或损坏项按管理台及客户端提示补齐；设备上的资源下载范围未在本轮验收。
- **资源基线与新增资源**：客户端清单 `ResConfigLocal.resVison` 升至 190331 仅用于 PR #3 客户端 Lua 热修（见下文「清单 190331」）；资源仍保持 190330 基线与六卷，外置新增资源版本 190331 尚未分配，真实外部增量包与可信配对描述尚未生成，候选 APK 不含真实 `external-pair-v1.txt` 描述。PR #3 的客户端 Lua 热修已合入活跃 `asset_textlpatch`，但旧 190318 增量资源包其余资源未整体替换（如 `resource_avglanguage` 等仍沿用 190330 基线），也未在本轮实机下载。新增资源只追加独立增量包，不同名替换 190307：已装旧 190307 且尚无新版增量记录的设备可能直接跳过同名包，即便下载源更新了包及其校验值。应保留原 `res-android3060-extra-190307.tar`，另列独立增量，不强制重下已完整安装的基础六卷，也不得把客户端清单回退到 190330 之前。
- **音频升级修复**：旧缓存中的空文件或全零 `.bytes` 可能导致无声。未取得 v0.2.0 原始样本，不能断言客户端只按长度判断。Lua 热修只移除 986 项白名单内确认为空或全零的缓存。标记读写、关闭、重命名或扫描失败会在下次加载时重试。若缺失全部音频，可能需要从本地服务端补下约 4.58 GB；未自动补齐时请在标题屏校验资源或重进游戏。
- **时序证据与复测**：历史 `tools/_rbclog.txt` 同一进程 23175 中，17:08:28.190 的 `LoginController.Awake → LoadHotFix → 3060/CommonAudioController`（1001–1004 行）早于同一线程 23320 在 17:09:10.489 的 `CheckResConfigAgain → CompareOldNewData`（1361–1364 行）。当前热修在加载、原生配置写入后及资源检查入口可以先清理；只有在原生 `CompareOldNewData` 前确认 986 项均有已识别文件头才落完成标记。仍缺项或刚删除占位时继续复查，忽略旧标记。旧日志不能证明新版设备已完成清理或重新入队。复测应核对同次启动的热修加载、原生复查和被删项对应的 `.dat` 下载；全部到齐并再次比较后才应看到 `[gf-audio] ... status=done`，另验出声、冷启 `status=cached` 且未重复下载。
- **清单 190321**：仅在文件起点识别 `@UTF` / `CRID`。前面有零填充的同名尾缀不会被当成文件头，文件保留并重试，不发布完成标记。前后摘要见 `audio-patch-190320.json`、`audio-patch-190321.json`。客户端需增量更新 `asset_textlpatch`（约 1.3 MB），其余资源包与音频条目未变。
- **清单 190324（历史离线候选）**：`asset_textlpatch` 记录为 1283433 字节，SHA-256 `7f4342189619ea89b1b44780d9217d9d7f258356721a74571e2cf7918b987c88`；清单 `crc=0` 是协议字段，与包文件 CRC32 `9A7037C3` 不同。历史记录称 190323 → 190324 只更新 `PassBuyPassBoxController` 与 `CommonCombatSettlementController`，并记载 190323 为 1282675 字节、CRC32 `BF5A6754`；本轮缺 190323 相邻原件，不能复验这些记录，也不能把累计差分称作相邻差分。绑定 190321 的设备证据不能替代 190324 验证；该历史候选未实机验证。
- **清单 190326（历史离线候选）**：相邻读回 **190325 → 190326** 只更新结算与音频两份 Lua，其余 618 个 TextAsset、挂载、986 项音频清单、映射和尾部未变。热修包长 1287118 字节，SHA-256 `2c44b35fa679a21b72059c461c49362f245237d1bd5d63d7a548783d8e8c9002`，文件 CRC32 `312B7231`；清单 SHA-256 `14c404a73245ef6072265635a76ea7e1a21c976538dc4680731b0b08e1068c74`。该版本没有挂载后续 190327 的 `gf_story_rows` 消费者，未合入 `ConnectionController` 或 `GunData` 候选补丁。目录缺失不写完成标记，不代表设备上该目录最终就绪；下载补齐、出声与结算跳转仍待设备验证。
- **清单 190327（历史离线候选）**：相邻读回 **190326 → 190327** 仅改 PassBuy、结算和音频三份 Lua，其余 617 个 TextAsset、挂载、986 项音频清单、映射与尾部不变。`asset_textlpatch` 长 1284133 字节，SHA-256 `6a3d4cf173ba77f0118784ab4080f4bda76ef34fafe58b2a34e1269d3e0311ff`，文件 CRC32 `6856C365`；清单 SHA-256 `17fdca71fd6d7fc31d4377bee8d2f5c27e6b47a8a5a92afee9caf7a1012baab6`。Lua 桩模拟目录晚出现，在原生配置写入后及资源复查前重试，不阻塞资源检查；真实目录时序、补下及出声仍待设备验证。候选打包只接收成对读回的包与清单；中断后若未恢复上一完整代，打包门拒绝输出。
- **清单 190328（历史离线候选）**：相邻读回 **190327 → 190328** 只更新前线协议和音频两份 Lua，其余 618 个 TextAsset、挂载、620 个容器映射、986 项音频清单与 17624 字节尾部不变。`asset_textlpatch` 长 1285887 字节，SHA-256 `1975bd462c1ae8cc522f59b6da0a43fc97e12c7849e89bf68f545a90e2061b4d`，文件 CRC32 `4B325A71`；清单 SHA-256 `dcfd07829051140a446ebf5109d2ede0067cb0e37b93402179fc305b2d8b0c4a`。Lua 桩覆盖错页先激活、购买框销毁后失败回调、欢迎挂钩异常后恢复、目录先于占位文件出现以及独立冷启动复用标记。实际客户端下载、播放及界面表现仍待验。
- **清单 190329（历史离线候选）**：相邻读回 **190328 → 190329** 仅改前线协议和音频两份 Lua；其余 618 个 TextAsset、挂载、620 个容器映射、986 项音频清单与尾部不变。`asset_textlpatch` 长 1286262 字节，SHA-256 `048e7d9550ee5f6e5a1b3d5c7c114c482813ff11427445649a65a03abc492ba6`，文件 CRC32 `B6F7C5C0`；清单 SHA-256 `d6bb155592eea8b6d5f89689b11fd5fe939c9b52d84151986769453aa6fb77c1`。从新包读回的 Lua 专项覆盖切期回包（含错误期号、错会话和重放）、先有一般大厅提示、部分缓存后又到占位、原生异常后再复查。实机的下载、出声及界面表现仍待验。
- **清单 190330（上一资源基线）**：相对 190329 仅更新前线协议购买和音频迁移两份 Lua，其余 618 个 TextAsset、映射、986 项音频清单及尾部不变。`asset_textlpatch` 长 1294708 字节，SHA-256 `10f3fb10623d92945fb166fe09ea9b5cf7920a1c4b2d0ea46891691ee2a347aa`，文件 CRC32 `891DD9F5`；清单 SHA-256 `8bec5481e9792406e0ac4957020ffa6e1dab34d053a46964ec6bca41dc7806cb`。前线协议购买按服务端成交顺序更新余额，界面更新异常不推翻已验证的成交回执。音频迁移不复用仅核对文件头的旧标记，须同时匹配清单长度；非零异常文件保留给原生检查。设备上的购买、下载与播放未在本轮验收。
- **清单 190331（当前资源基线：PR #3 客户端 Lua 热修）**：相邻读回 **190330 → 190331** 仅替换活跃 `asset_textlpatch` 的 3060/ConnectionController（`docs/patches/connection_3060.lua` 整文件，24171 B）与 3010/GunData（`docs/patches/damage24_wip.lua` 的 `__AVAILABLE__` 替换为活跃 `local available=` 表，21582 B）两个槽，其余 618 个 TextAsset、620 个容器映射、986 项音频清单、挂载与 17624 字节尾部不变。PR #3 的客户端 Lua 热修 29 个 hook 已真正合入活跃包，包含白天敌方合围补色（`gf_enemy_surround` / `RequestStartTurnHandle` / `[gf-surround]`）、送礼刷新（`gf_gift_after`）、人形同步（`gf_gun_add_list` / `gf_guide_roster`）、教学同步（`ChangeGuideStatus` / `SetGuideFinish` / `InvokeShowSkipLeft`）、回归 PV（`[returnback]` / `StartPlayPV`）、仓库大破立绘预览（`SwichPicLive2D` / `OnClickPic` / `LoadPic` / `OnClickReturn`）以及副官问候、战斗返回教学 BGM（`[BUG-14]`）等；旧 190318 增量资源包其余资源未整体替换。`asset_textlpatch` 长 1317611 字节，SHA-256 `6e2f0cd2d15c7e0a98a52ba848b59f2f5938c6c453e186ab359e6184694544a2`，文件 CRC32 `281D8F81`，`fileHash` `CD-CD-2E-B6-44-C6-A5-64-5C-39-34-4F-AD-8A-4A-70-BF-C6-BA-A3`；清单 `ResConfigLocal` SHA-256 `58cfb4f857abd79555312008d4e58d4504f59e1743f131aee2a220520f91d451`。客户端实际重下、显示与设备侧验证仍待验收。
- **本地热补丁（手动选择）**：仅服务端根目录已有普通文件 `.keep-local-resources`，且 `data/cdn/ResConfigLocal` 或 `data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab` 自身非空，才保留该项。全量 APK 解包、代码包暂存后覆盖、索引自愈（含索引不可读时的回退）分别应用该例外；证书仍校验修复，旧名文件仍清理。宿主端 `tools/fetch_resources.py` 的基础卷和每个增量卷都禁止归档落地标记或同名子树，只保留本次解包前已存在的非空文件；空文件仍更新。没有标记时不豁免任何条目，覆盖安装/热更新自愈仍要求 24 项 `CODE_EXTRA` 与代码包一致。Android 管理台的独立拉取脚本已同步基础卷和各增量卷的本地资源保留与标记拦截逻辑；不把标记用于本轮设备拉取验收。
- 覆盖安装后打开「GF服务端」点一次「启动」让代码包与证书生效，再点「进入游戏」（或直接进入客户端）。
- 升级后首次打开「GF服务端」会看到一次免费声明弹窗（点「我知道了」即可）；主界面标题区右侧新增「项目主页」按钮。
- v0.2.1 的音频/清单等注意事项继续适用：若此前已升级到 v0.2.1 并确认客户端音频正常、服务端音频缓存已重建且 190307 增量资源已补齐，客户端热修预计只需补下约 1.3 MB；另行追加的外置增量按资源检查结果补齐。从更早版本升级的设备仍需按 v0.2.1 说明补齐 190307 并等待 986 个音频 `.dat` 重建（约 4.58 GB）。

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
- 欢迎对话框的隔离 Lua 桩只验证原生播放返回有效 ID 时的补显逻辑和负控，不测真实音频。请在设备上分别核对欢迎语音是否出声、台词是否出现及两者是否同步。
- 物资月卡的服务端每日结算已验证；玩家在线跨过北京时间午夜后，客户端是否会立即刷新物资余额，尚未验证。
- 清空数据后的全新安装实机复测尚未执行；默认新号首装由构建/逻辑测试覆盖。
- 真实外部增量包与可信配对描述尚未生成，外置新增资源版本 190331 未分配（190331 仅作为客户端清单 `ResConfigLocal.resVison` 的 Lua 热修版本）；候选 APK 不含真实 `external-pair-v1.txt` 描述；PR #3 的客户端 Lua 热修已合入活跃 `asset_textlpatch`，但旧 190318 增量资源包其余资源未整体替换，也未在本轮实机下载。
- 设备上的资源购买、下载与播放未在本轮验收。
