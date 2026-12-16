# M33 九问题修复（2026-10-11）

用户报告九个问题：前进营地卡死 / 情报中心无法收取样本 / 重装部队技能训练 / 协议控制中心错误芯片 /
电子脉冲不恢复 / 融合势力立绘错误 / 送礼不加好感 / 无法装备装备 / 无法扩编。
本报告按「根因 → 修复 → 验证状态」逐项记录；所有端点真名与载荷均来自实抓日志或元数据字面量枚举。

## 一、端点补齐（第 1 批，全部落地）

### 1. 重装部队技能训练（Squad 家族端点真名）
- **根因**：客户端真实端点是**小写**动作名（`Squad/upSkill` 等，实抓载荷
  `{"squad_with_user_id":38475,"skill_slot":1,"skill":1,"if_quick":false,"to_level":7}`），
  此前注册的 CamelCase 名（`Squad/SquadUpSkill`…）从未被命中，全部走「未注册兜底」。
- **修复**（handlers.py）：把既有 handler 重挂到实名字面量：
  `Squad/train`、`Squad/trainFinish`、`Squad/trainGiveUp`、`Squad/strengthen`、
  `Squad/upSkill`、`Squad/finishSkill`、`Squad/quickSkill`（旧名保留别名）。
  完整 Squad 家族 20 个真名已枚举（train/trainFinish/trainGiveUp/upSkill/finishSkill/
  quickSkill/strengthen/dataChange/quickFix/fixFinish/fixSquads/addSquad/upSquadStar/
  researchUp/startUpStart/cancelUpStart/finishUpStart/speedUpStar/addSquadProgress/
  addUpStartProgress），其余待实机走到再补。
  **注意前缀别混**（G-S13 复核）：这里是 **`Squad/`** 前缀（重装部队/小队），
  人形修复是 **`Gun/`** 前缀且**已实现**（handlers.py:3032 `Gun/quickFix`、
  3044 `Gun/fixFinish`）——grep `quickFix` 命中 Gun/ 那两条**不代表** Squad/ 的也做了。
  **另**：这 20 条是**路由字面量**全集，但 Squad 家族可能还有请求类不走这 20 条
  （`RequestUrls` 有 `SquadIteration` 字段、客户端有 `RequestSquadAddIteration` 与
  `SquadStateCultivateController.OnClickIteration`，却**没有**对应的 `Squad/` 路由字面量，
  28641 是 `Index/buyerAge`）→ 做到「迭代」界面时以抓包/运行时确认真名，别假定 20 条覆盖全部。
- **act 行 schema**（2026-10-12 订正，详见文末第 4 轮补记）：JSON 键是**服务端
  snake_case** 的 `{user_id, squad_with_user_id, skill, squad_skill_slot, end_time}`
  （官方 Index/index 实况抓包逐键一致）；`id/slot/endTime/skill` 是 C# **字段名**，
  不是 JSON 键名（clsfields 只给字段表，曾误当键名落过一版）。finishSkill/trainFinish
  语义 = 「命中即删、不命中删第一条」（防止 act 残留被重发）。
- **验证**：服务端直连（upSkill 置 skill1=7、train 扣报告书加经验、trainFinish 清行）+
  2026-10-12 实机（见第 4 轮补记）。「1961」是含 `finishSkill` 的日志行数，真实请求数
  = **981**（每请求记 2 行：POST 行 + handler 行）。

### 2. 装备装备 / 卸下（Equip/gunEquip）
- **实抓**：装=`{"if_outfit":1,gun,equip,equip_slot}`；**单件卸下=同一端点 `if_outfit:0`**。
  **订正（2026-10-12）**：Equip 族**存在独立字面量 `Equip/unequip`**（litgrep idx 29019，
  对应 `RequestEquipUnequip`，方法体磁盘加密 / 从内存段反汇编），它是装备面板
  「全部卸下」的批量端点（请求 `{equip_with_user_ids:[...]}`），不是 gunEquip 的别名——
  原文「Equip 族字面量里无独立卸装名」失实；已补 handler 并加 PLAIN_ACK（见第 4 轮补记）。
- **响应必须明文 `[]`**（加入 PLAIN_ACK_ROUTES）：回加密对象会弹「程序运行错误」
  （`RequestEquipUnequip::SuccessHandleData` 反汇编：先 `CheckONE`，语义同 teamGun 系列）。
- **修复**：写 `gun.equipN=equip_id` + `equip.gun_with_user_id=gun_id`；换装时旧装备回仓库；
  `if_outfit=0` 卸下。**实机验收过**（换装 +12 弹匣、卸下回空、重登保持）。

### 3. 誓约（Gun/contract）
- **语义定案**：实抓 `{"gun_with_user_id":389183296}`（该枪 favor 满格、soul_bond=0）→ 契约=**誓约**。
- **修复**：`soul_bond=1` + `soul_bond_time=now` + **`favor_toplimit ×2`**（誓约后客户端按
  100→200 心显示）+ 有戒指（道具 7）扣 1。**实机全链验收**：誓约演出播放、戒指 5→4、
  好感条 100/200、送礼预测 101/200 吻合。
- **补充（2026-10-12，见第六轮补记）**：重复契约幂等 + 戒指扣减钳位已补；
  「无戒指仍放行」「不设好感 gate」经客户端反汇编证实是与客户端行为一致的选择
  （`Gun::RequestContractHandle` 无失败分支，本地无条件 `ring-1` + 播演出）。

### 4. 扩编（Gun/combineGun）
- **实抓**：`{"gun_with_user_id":419284751,"combine":[]}`（工厂扩编确认，空选也发）。
- **修复**：combine 列表吃同名枪、`number`+1（上限 5）并从仓库移除；空列表正常回枪行。
  combine 元素是**实例 id**（gun_with_user_id），不是 gun_id（客户端
  CombineController::RequestCombine 写 arrItem[i].gun.id；实抓 2 条均空表）。
- **验证**：服务端直连正常（该枪无同名副本，空单回 200）；UI 侧「选择角色」按钮不吃
  adb 合成点击，留给用户实测。
- **补充（2026-10-12，见第七轮补记）**：副本装备解绑回仓库、锁定/在队副本跳过、
  number 脏数据拒绝整单（三项均为越权/脏数据兜底，正常 UI 路径不可达）。

### 5. 送礼好感（Dorm/giftToGun / Dorm/giftToSangvis）
- **实抓**：`{"item_id":100003,"gun_with_user_id":...,"num":1,"new":1}` /
  `{"user_id","item_id","sangvis_with_user_id","num"}`。
- **两个口径修正**：
  ① 礼物库存是 **`gift_with_user_info`**（{item_id,number}），不在 item_with_user_info；
  ② favor 上限**只看 `favor_toplimit`**（誓约翻倍到 2000000），max_favor 是誓约前口径。
  favor 增值 = stc 5087（StcGift_item）favor 列 × num（已把 5087 复制进 server/data/stc/）。
- **验证**：实机三单（客户端 20180→20179 本地扣减与服务端一致）；favor 1000000→1010000 落账。
- **补充（2026-10-12，见第八轮补记）**：礼品不足/无礼品行/未知道具/脏参数一律
  `{"status": 0}` 且零改动（原来会写负库存 / 白送好感 / 未知道具静默成功 / 脏参数 500）；
  「封顶仍扣礼物」保留为有意口径（客户端本地无条件扣减，服务端须同步）。

## 二、资源层（第 2 批）

### 6. 载具/重装 spine 包 shader [4]→[5]
- **根因**：M4 重打包保留 PC 侧 [4] shader blob，6 个重装 spine 包内 `Spine/SkeletonGhost`
  全是 [4]（扫描实证）→ `Desired shader compiler platform 5` 异常。
- **修复**：patch_bundle_shader 全部换 `Spine/SkeletonGhostShadow`（[5]，源 assetshader）；
  resVison 190172→190177；客户端已按新哈希重下 6 包（体积核对一致）。

### 7. M1895 spine（情报中心/营地卡死的真根因链）
- **症状链**：宿舍探查室/营地房间初始化时随机人形 **R_M1895 → `spine资源错误：M1895` →
  `Instantiate(null)` ArgumentException → DormController.Init 链中断 → UI 层永不出现**
  （用户看到的「前进营地点击卡死」）；同一根因也让 情报中心 无法收取。
- **已做**：
  ① 全清单 61 个包 576 条自补 spine pathKey 大小写修正（`assets/characters/x/spine/…` →
     `Assets/Characters/<真大小写>/Spine/…`，目录真值取自同枪 Base 包官方行）；
  ② `characterm1895spine` 强制重下（重打包 + 清单 fileHash，**注意哈希必须大写**——
     小写会触发客户端「记录文件≠本地文件」无限重下死循环，本次踩坑实录）；
  ③ 移除 resource_spine 里 `Spine/M1895.prefab` 索引行（引导走与 RG11 相同的角色包路线）。
- **状态**：**未最终确认**。房间随机池没再抽中 M1895（最后 4 轮），需用户多进几次
  情报中心/前进营地复验；若仍报错，下一步用运行时断点/内存探针抓 GetSpinePrefab
  内部的字典查找失败点（反汇编已定位到 0x266162c 之后的 try/字典段）。

## 三、结论与遗留

- 已实机验收：装备/卸下、誓约、送礼（人形侧）、Squad 死循环消除、载具 shader 重下。
- 服务端验收：扩编、铁血送礼、Squad train/upSkill/trainFinish。
- 遗留：
  - M1895 复验（见上）；
  - 融合势力立绘（白底黑菱形）：**疑似已由第三轮 shader 清剿修复，待实机复验**——
    官方 PC 对照已完成且**不能解释**白图（CDN 包与 PC 包逐对象一致，唯一差异是 M33 自己做的
    `SkeletonGhost→SkeletonGhostShadow` 改名）；「未捕获占位图」假设已否证
    （atlasclipslistcharacter 的 `占位图` 实为黑底灰点环，见 tools/_m33verify/s12_占位图.png，
    不是白底黑菱形），**不要据此改动 sangvis 捕获状态字段**。复验步骤见文末第十四轮补记；
  - 协议控制中心错误芯片 / 电子脉冲恢复（客户端字面量叫 impulse，无网络端点，
    纯本地时间结算——待营地 UI 可用后按 keyscan 定位读的 l1 键再实现）；
  - 情报中心收取按钮的实际端点（Explore 族 setTeam/start/getEvent/cancel/career/buy
    已枚举，balance/getMallList 已有）。

---

# 补记（2026-10-12 第二轮）：情报中心收取全链修复 + M1895 收口

## 1. 情报中心「无法收取样本数据」= `Dorm/get_data_cell` 是空壳（已修复并实机验收）

**根因**：该端点从 M 系早期就挂在 `dorm_plain_ack` 上（`Dorm/changeSkin`/`Dorm/share` 一组），
注释写着「data_cell 暂不发奖励」→ 客户端每次收取都成功（200），但服务端不发任何东西 →
样本永远 0。**不是缺端点，是端点没实现。**

**客户端契约（实机反汇编 + 运行时内存读，全部实证）**：
- 收取入口：情报中心房间「数据监测枢纽」上方 **450/450、180/180 条**（点条即发请求）。
- 处理器：`RequestDormGetDataCell.SuccessJsonHandleData`（VA 0x2b0c338）读三个键：
  - `base_cell` / `senior_cell`（int）= 本次收取量（进「获得」奖励弹窗）
  - `surplus_datacell` = {`base`: int, `senior`: int} = **枢纽缓冲的剩余量**（不是仓库总量！）
    - 客户端把它存进本地 DataCell 缓存（`[GameData+0xd8]+0x48/0x4c`），
      房间条 = `min(缓存 + 产量×周期, 上限)`；回仓库总量会让条子永远满、可反复点。
- 客户端自己把 `base_cell` 加到道具 14/15（`UserInfo.get_primaryDataCell` = `GameData.GetItem(14)`），
  右上角面板「原始数据样本 x/4000」就是它。
- **响应必须走标准 `#`+gzip 信封**——`Dorm/get_data_cell` 曾误挂在 PLAIN_ACK_ROUTES 里，
  客户端解出非 JSON → `InvalidOperationException: Instance of JsonData is not a dictionary`
  （2026-10-12 logcat 实证）。已从 PLAIN_ACK 移除并留注释。
- 产量口径（房间信息面板实拍，等级10）：「每 7.36 小时生成数据样本：原始50，纯净20；
  暂存上限：原始x450，纯净x180」；仓库上限 4000/1600（极速液冷记录仪面板实证）。
  服务端以道具 14/15 行的 `last_recover_time` 当枢纽时钟（旧档为 0 → 首次收取满 450/180）。

**服务端实现**（handlers.py `dorm_get_data_cell`）：按 last_recover_time 结算 →
加道具 14/15（封顶 4000/1600）→ 推时钟 → 回三键。
**2026-10-12 第九轮修订**：产量/暂存/仓库三项改为从玩家 `outhouse_establish_info`
的 type=501/503 行现算（原来把 lv10 的值硬编码），枢纽缓冲改为持久化到
`surplus_datacell_info` 并跨调用保留（原来每次收取把时钟无条件推到 now → 缓冲整份丢失、
仓库满时可反复点）；本档 lv10 的行为与上面实机验收一致。详见第九轮补记。

**实机验收**：① 首次点条 → 「获得」弹窗 原始450/纯净180，面板 450/4000 180/1600，
服务端道具 14=450/15=180；② 再点 → 零收益、房间条消失（按钮禁用）；③ 回据点地图
标签同步为 450/4000 180/1600（持久化 OK）。

## 2. M1895 / 前进营地卡死：收口

- **修复有效**：客户端整机重启 + 新清单（resVison 190182）后，格纳库/第1宿舍/情报中心
  多次进出**零 M1895、零 spine 资源错误**。
- 之前修复后仍复现的原因 = **会话级加载缓存**：旧会话在旧清单时代（20:37）首次加载
  R_M1895 失败，客户端把失败结果缓存到该会话结束（不重试、不打日志），所以 21:01 换了
  新清单也一直报错。**判断此类问题要看「错误首次出现时间 vs 修复时间 vs 客户端启动时间」。**
- 兜底路径（若再复现）：GetSpinePrefab（0x2660e00）三次查找全失败才会返回 null，
  日志器在 InstantiatePrefab 内；`未正确载入` 走 NDebug（release 下 logcat 不可见，
  只在 crashlog 的乱码段出现）。

## 3. 据点地图点按命中规律（后续会话必读）

- **建筑命中框 ≠ 标签位置**：橙色图标/文字标签只是浮层；命中框是 3D 建筑本身，
  在透视相机下与标签有偏移（本次实测 情报中心 图标 → 建筑 ≈ 屏幕左上 (-115,-117)@1440 显示宽）。
  **偏移量随建筑屏幕位置变化，不是常数**（透视），只对同区域建筑近似可用。
- **相机会持续缓慢平移+缩放**（数分钟尺度明显漂移）→ 截图后要**尽快点**（<1 分钟）；
  实测有效姿势：截图 → 立即按该截图坐标 + 同区建筑的偏移量点击。
- 建筑「走进去」的可靠例子：情报中心 icon(620,610) 实机宽 → 点 (473,460) ✓；
  协议控制中心同法两次未中（偏移不适用，透视），留待用户或后续用 UI 树定位。

## 4. 遗留（更新）

- **协议控制中心**（芯片研发台幽灵节点「ChipName/尚未研发/CTIME 24/08/06」+ 电子脉冲 3/14）：
  需要进建筑截图；已知线索：地图标签「芯片技能研发进度: 13/14」「电子脉冲: 3/14」由据点总览
  代码拼数字；`Data.GetImpulseRecoveryTime`（0x21bafdc）只是恢复时间公式（受 function skill 百分比缩减），
  l1 里没有 impulse/sample 命名的键；chip_with_user_info 100 个 chip id 全部 ⊂ 5008（110 行，
  4001-4010 未用）；sangvis_chip_with_user_info 有 13 行 2020 年 dev_time 的老数据；
  squad_skill_slot 有 1 行 endTime=1790932417 的旧技能槽——**进 UI 后再定案，别盲改**。
- 融合势力白图：**疑似已由第三轮 shader 清剿修复（清理前有 53 个融合势力相关包带 PC shader，现已 0 个），待实机复验**；官方 PC 对照已完成，不能解释白图（见第十四轮补记）。
- Squad 族剩余端点（**Squad/**researchUp、**Squad/**quickFix、**Squad/**fixFinish、**Squad/**fixSquads 等；人形修复是 Gun/ 前缀、已实现，勿混）：按需实现，实现时必须按端点分别走对信封——`Squad/fixFinish` 与 `Squad/researchUp` 是**明文 ack**（`RequestSquadFinishFix::SuccessHandleData`、`RequestSquadResearchUp::SuccessHandleData` 走 WWW::get_text → CheckONE，只认 '1'/'[]'），**必须加进 gfserver.py 的 PLAIN_ACK_ROUTES**，否则客户端走 ProcessExceptionReport 弹「程序运行错误」；其余 Squad/ 端点走 JSON 信封。验收路径见文末第十五轮补记。

---

# 补记（2026-10-12 第三轮）：PC shader 全量清剿 + 芯片/脉冲实机复核

## 1. 宿舍/营地 AI 人形（含妖精）加载失败的真范围 = 2326 个包带 PC shader

**根因**：M4 重打包只把「APK 同名」的包换成移动原件；**PC 独占包**（人形 spine、
战斗背景、特效、材质包）里的 Shader 对象仍是 PC 侧 blob —— typetree `platforms=[4]`
（D3D11），移动端要 5（GLES）。客户端一加载就抛
`Desired shader compiler platform 5 is not available in shader blob`
（`AssetBundle.LoadAsset → ResManager.LoadABObject → CommonController.GetSpinePrefab
→ DormAIController.LoadSpine`）→ 宿舍/前进营地随机 AI 人形、妖精
（`DormController.CreateAndStartFairyAI`）整只加载不出来。
M33 第二轮只按 crashlog 出现过的包零散修了 15 个，本次做全量清剿。

**判据（确定性，不再靠与 APK 比长度）**：读 Shader 对象 typetree 的 `platforms`
数组，不含 5 即 PC blob。

**新增工具**：
- `tools/scan_pc_shaders.py`：`--one`/`--grep`/`--all` 扫描；全量 6321 包约 2 分钟
  （0.02s/包，低内存：一次一个包）。
- `tools/build_shader_src_index.py` + `tools/build_apk_shader_src.py`：从 CDN 与 APK
  （`apk_cn/assets/bin/Data` 11537 个移动原包）建「shader 名 → [5] raw」源索引，
  共 **240 个源**（raw 存 `tools/_shader_src/`，索引 `tools/shader_src_index.json`）。
- `tools/batch_swap_pc_shaders.py`：批量换装 —— **同名替换优先**（`Spine/SkeletonGhost`
  换成索引里**同名**的 [5] 源：实测 2255 个包产物名仍是 `Spine/SkeletonGhost`，7468B，
  源 `apk:globalgamemanagers.assets.split0`；机制见 `batch_swap_pc_shaders.py:111`
  `src = nm if nm in raws else FALLBACK.get(nm)`）；索引里没有同名源时才走 FALLBACK
  （`Spine/SkeletonGhostShadow` 7912B、`Spine/HiddenPass → Hidden/Internal-StencilWrite`）
  —— 二.6 的 6 个载具包就是 SkeletonGhostShadow。→ 就地回写 → 落地自检 →
  一次性更新清单 fileHash（连字符大写）/size/crc(=0) + resVison+1。
  **注意**：按 `SkeletonGhostShadow` 去追查这 2255 个包会找不到（它们保持同名）。

**结果**：2326 个包 → **改写 2325 个**（全量 2322 + best-effort 补写 3；按「已无 [4] 残留」
口径当时是 2323，`Spine/SkeletonGhost` 占 2255），复扫后全 CDN
只剩 3 个包、5 个 shader 无移动端对应（这些名字在 APK 里完全不存在，属 PC 专有）：
**其中 assetmotherbase 的 2 个已于 10-12 20:52 补修（G-S11，见文末补记），
现役残留 = 2 个包 / 3 个 shader。**

> 口径说明（2026-10-12 G-S10 复核）：**本轮的 2326/2325 名单不含**二.6 的 6 个载具包
> （charactertankm110001spine、characterwarjack10049part1-3spine、charactersupersassspine、
> character88typespine）——那 6 包已于 **10-11 19:11** 单独修复并清单同步（190172→190177，
> 产物 `Spine/SkeletonGhostShadow`；`tools/pc_shaders.json` 里查不到它们）。本轮 2325 里
> 与载具相关的是 **5 个 `charactervehicledorm*spine`**（车具宿舍）。
> 「2325 = 写过的包数（2322 全量 + 3 个 best-effort 重写）」；按现役产物重建的逐包状态是
> **2324 个包已无 [4] 残留 + 2 个包仍带 PC blob**（assetshader / assetparticlesother，
> assetmotherbase 已补修），见 `tools/shader_swap_report.rebuilt.20261012-205945.json`
> （G-S10 首次重建为 204450 版：ok 2323 / 3 包）。

| 包 | 残留 shader（其余都已换） |
|---|---|
| ~~assetmotherbase~~ | ~~Unity Shaders Book/Chapter 9/Shadow、Legacy Shaders/Specular~~ → **10-12 已补修**（死资产，FALLBACK 到 Custom/DifSpecPoint、Legacy Shaders/Lightmapped/MotherBase；resVison 190192→190193） |
| assetshader | SharpShader/sfx/mask、SharpShader/sfx/all |
| assetparticlesother | Particles/Standard Surface |

**实机验收（2026-10-12 16:00-16:15，resVison 190187→190191）**：
- 客户端启动弹「检测到有资源文件需要更新 **630.69 MB**」→ 确认 → 重下（本地服 1300+ 个
  .ab 请求）→ 再弹 **100.03 MB** → 重下；
  （口径订正：best-effort 那一步**重试了 4 个失败包，实际改写并重下 3 个** ——
  assetmotherbase 14,173,037 + assetparticlesother 90,325,103 + resourceeffectdeployment
  386,746 = 104,884,886 B = 100.03 MiB；第 4 个 assetshader（268,074 B，mtime 10-10 21:48）
  从未被改写，含它才是 100.28 MiB。）
- **前进营地**：连续 4 轮进出，随机 AI 人形全部正常渲染；
- **第1宿舍**：5 只 chibi + 妖精（蓝色发光）全部正常；
- logcat `shader compiler platform` = **0**；crashlog **零新增**（基线 3169679 字节未变）。

**踩坑（写同类工具必看）**：
1. `os.replace` 会被 UnityPy 持有的源文件句柄挡（`WinError 5 拒绝访问`）——必须先
   `del env` 再落盘，且用 `path.write_bytes()` 就地写（M32/M33 工具同口径）。
2. 清单壳被旧工具重写过之后，ResData 的 typetree 读不出来（`o.read()` 抛异常），
   要按 raw 里的 m_Name 兜底找（`raw_mono_name`）。
3. best-effort 模式的自检只验「本次换过的」shader，别要求整包都带 5。
4. **全量运行的报告曾被覆盖**（2026-10-12 G-S10 复核发现）：`shader_swap_report.json`
   被后续单包运行写成 97B/1 包，全量 2322 成功清单与 4 个失败明细只剩
   `tools/batch_swap_run.err`（已归档为 `tools/_shader_swap_full_run.20261012-1545.err`）。
   已改：`batch_swap_pc_shaders.py` 现在**带时间戳另存** `shader_swap_report.<时间>.json`
   + 追加 `tools/shader_swap_ledger.txt` 一行审计（`--from-report` 仍读「最新指针」
   `shader_swap_report.json`）；并用 `tools/rebuild_shader_swap_report.py` 按现役产物
   重建了逐包状态 `tools/shader_swap_report.rebuilt.20261012-204450.json`
   （2326 包：ok 2323 / 仍带 PC blob 3 / 缺文件 0 / 缺备份 0，每包记 shader 名+platforms+
   备份路径）。**注**：`shader_swap_report.20261012-204606.json`（67B，ok=0 fail=0）
   是本次修复后的 `--dry` 自检产物，说明新写法生效，不是真实换装记录。
5. `crc` 语义：工具把清单条目的 `crc` 一律置 0（`batch_swap_pc_shaders.py` 的
   `it["crc"] = 0`），文档此前的「更新清单 fileHash（大写）/size/crc」没说清 ——
   客户端是否校验 crc 静态判不出（文档/工具假定的校验字段是 fileHash）。实机复核法：
   改一个包后重启客户端，看是否出现「记录文件≠本地文件」式重下/校验失败
   （与 fileHash 小写那次同类现象）；若出现，说明 crc 也要写真实值。

## 2. 协议控制中心 4001「指挥」芯片（幽灵节点）实机复核 ✓

- 服务端已部署（2026-10-12 11:32）：`resource_profiles` 的
  `SangvisChipDevelopMapData.listPosData` 14 条（含 4001，工具 `fix_chipmap_pos.py`）。
- **实机（16:14）**：芯片研发图里 4001 节点正常渲染 —— 「指挥 / 光环型 / 尚未研发 /
  研发消耗 00:05:00、1000」；原「ChipName / 24:00:00 / 尚未研发」幽灵节点不再出现。

## 3. 电子脉冲实机复核 ✓

- **据点总览标签**：`电子脉冲: 14/14`；**协议控制中心房间 HUD** 右上角 `电子脉冲 14/14`。
- 服务端：道具 604 = 14、last_recover_time 已推进；结算代码 `handlers.settle_impulse`
  （登录 Index/index 与 `Sangvis/gasha` 两条路径触发，周期/上限从
  `outhouse_establish_info` establish_type=901 行读，兜底 43200s/14）。

## 4. 遗留（第三轮后）

- 3 个包 5 个 shader 无移动端对应（上表）：这些资产在移动端是否会被真正加载待观察；
  如出现报错再逐个找替代或置空材质引用（`Spine/HiddenPass` 已有 StencilWrite 替代，
  别再走置空——置空会让整只消失）。
- 融合势力白图：**疑似已由第三轮 shader 清剿修复（清理前有 53 个融合势力相关包带 PC shader，现已 0 个），待实机复验**；官方 PC 对照已完成，不能解释白图（见第十四轮补记）。
- Squad 族剩余端点（**Squad/**researchUp、**Squad/**quickFix、**Squad/**fixFinish、**Squad/**fixSquads 等；人形修复是 Gun/ 前缀、已实现，勿混）：按需实现，实现时必须按端点分别走对信封——`Squad/fixFinish` 与 `Squad/researchUp` 是**明文 ack**（`RequestSquadFinishFix::SuccessHandleData`、`RequestSquadResearchUp::SuccessHandleData` 走 WWW::get_text → CheckONE，只认 '1'/'[]'），**必须加进 gfserver.py 的 PLAIN_ACK_ROUTES**，否则客户端走 ProcessExceptionReport 弹「程序运行错误」；其余 Squad/ 端点走 JSON 信封。验收路径见文末第十五轮补记。

---

# 补记（2026-10-12 第四轮）：G-S1 Squad 技能训练复核修复 + 实机验收

复核 G-S1 指出上一轮的「act 行 schema 定案」把 C# 字段名当成了 JSON 键名，且修复后
再没跑过 upSkill。本轮逐条确认并修：

## 1. act 行键名 = 服务端 snake_case（handlers.squad_up_skill）
- 证据①：官方服务端 Index/index 实况抓包（gfport/port/out/pull/index_live.json:81207）
  `squad_skill_act_info` 行 = `{user_id, squad_with_user_id, skill, squad_skill_slot, end_time}`；
- 证据②：同族 `SquadExpTrainingAction::.ctor`(meta 67271) 反汇编实测读
  `squad_with_user_id/squad_train_slot/end_time/add_exp`、`SquadFixAction::.ctor`(meta 67287)
  读 `squad_fix_slot/end_time`（tools/_m33verify/method_lits.py）；
- 证据③：`GameData::ReadUserInfo`(0x21183bc) 对 `squad_skill_act_info` 先 Contains / get_Item
  再逐行 `new SquadSkillAction + .ctor(row)`；ctor 本体(0x34fefd0)起磁盘字节非 ARM64（加密），
  键名按 ①② 同构推断。
- 顺带定案（proto/blxref.py 全 .so BL 扫描）：`SquadSkillAction::.ctor` 的调用点只有
  ReadUserInfo 与 `RequestSquadUpSkill::SuccessJsonHandleData`；`SquadExpTrainingAction::.ctor`
  **整份 .so 无调用点** → 客户端根本不读 `squad_train_act_info`（与 metadata 无该字面量互证，
  见 litgrep/xref_lits）——该表的行 schema 不影响客户端，`_squad_tables` 保留该键与官方一致即可。

## 2. upSkill 响应根 = 本次 act 行（handlers.squad_up_skill）
- `RequestSquadUpSkill::SuccessJsonHandleData`(0x263bfec)：`JsonData::Contains(root,
  "squad_skill_slot")` 不成立 → 0x263c108 直接 ret；成立 → 把**根 JsonData** 交给
  `SquadSkillAction::.ctor`(0x34fefd0)。所以根必须带 `squad_skill_slot`，并带
  squad_with_user_id/end_time/skill（同 ctor 的键集）。

## 3. finishSkill / quickSkill 响应必须是明文 ack `[]`（gfserver.PLAIN_ACK_ROUTES）
- `RequestSquadFinishSkill::SuccessHandleData`(0x2636ef0) 与
  `RequestSquadQuickSkill::SuccessHandleData`(0x26388b8) 都走 `WWW::get_text` →
  `ConnectionController::CheckONE`(0x27ab950)：「AuthCode::Decode == "[]" 或 "1"」才继续，
  之后只用请求对象自身字段做本地结算（`Squad::set_status(...,0)` 等），**完全不解析响应体**。
  回整表 `#`+gzip JSON 会 CheckONE 失败 → 弹「程序运行错误」且本地训练态不清（重发之源）。
  与既有 Gun/quickFix、Gun/fixFinish 口径一致（那边已实机验收）。

## 4. trainFinish 响应补 life / item_*（handlers.squad_train_finish）
- `RequestSquadTrainFinish::SuccessJsonHandleData`(0x263a918) 末尾
  `json["life"].GetInt()` → `Squad::set_life`（缺键时 get_Item 返回空引用 → 抛异常）；
- `RequestSquadTrainGiveUp::SuccessJsonHandleData`(0x263aeec) 读 `item_500`（建造币）/
  `item_46`（梯队报告）累加到本地 → 本地移植放弃不退料，回 0 做 no-op（缺键同样抛空引用）。
- 槽位口径订正：唯一实抓是 `{"train_slot":1}`（1 基、带空格疑手工直连），**不要再按
  「请求 0 基」理解**；代码语义 = 命中即删、不命中删第一条。

## 5. 实机验收（2026-10-12 19:19-19:21，MuMu emulator-5554，客户端热重启）
- 服务端按新代码落一行 act（squad 38475 slot 1；键/值与官方 schema 逐键一致）→ 客户端重登：
  · 客户端**读懂该行**：主界面出现「M2训练完毕」提示（M2 = 该重装部队）；
  · 只发**一次** `Squad/finishSkill {"skill_slot":1}`（旧 schema 时代是 981 次
    `{"skill_slot":0}` 死循环；注意 slot 也从 0 变成正确的 1，证明行里 squad_skill_slot 被解析）；
  · 服务端回 40B 明文 ack，`squad_skill_act_info` 清空；
  · crashlog 零增长（3169679 字节未变）、无「程序运行错误」弹窗、重登无残留重发。
- 未覆盖：**从 UI 点「开始技能训练」**那一步（本轮没走到重装部队技能面板，upSkill 由服务端
  直连接口触发）；面板文案/领取按钮的观感留待人工点一次复核。

## 6. 自检
`python tools/_m33verify/gs1_check.py` → `33 PASS / 0 FAIL`（L1 走临时副本，不动真存档；
含 act 行键集、响应根键、finishSkill 明文 []、trainFinish life/item_*、PLAIN_ACK 信封往返）。

---

# 补记（2026-10-12 第五轮）：G-S2 Equip/unequip 批量卸下 + gunEquip 健壮性

复核 G-S2 指出 `Equip/unequip` 是独立端点、文档断言「无独立卸装名」失实。本轮：

## 1. 端点定案 + 实现（handlers.equip_unequip / gfserver.PLAIN_ACK_ROUTES）
- 字面量 `Equip/unequip`（litgrep idx 29019）↔ `RequestEquipUnequip`（metadata 行
  95756-95758；方法体磁盘加密，用 `tools/_m33verify/dis_seg_lits.py` 从内存段
  `tools/_seg_5.bin` 反汇编）：
  · `Request`(0x2b12748) 只序列化一个属性 **`equip_with_user_ids`**（数组，装备实例 id；
    `isExceptExclusiveEquip` 只是本地过滤开关，不进 JSON）；
  · `SuccessHandleData`(0x2b12b8c) 走 `WWW::get_text` → `CheckONE`(0x2b12c4c)，故回明文 `[]`。
- 顺手订正复核工具 `tools/_m33verify/s2_methods.py`：原版把方法指针表 offset 0x766d400
  直接当文件偏移、按方法表行号索引，给出的 VA（0x32012b8 等）其实落在 DailyExploreUI*
  上；真表在 VA 0x76BD3B8（文件偏移经 ELF v2o = 0x76AD3B8），按方法记录 +20 的
  methodIndex 索引（与 build_symmap.py 同源）。订正后 RequestEquipUnequip 三方法 =
  0x2b1267c/0x2b12748/0x2b12b8c，控制组 RequestSquadUpSkill::SuccessJsonHandleData = 0x263bfec ✔。
- 实现：按 id 逐件解绑（`equip.gun_with_user_id=0` + 反查所有枪槽位清 0），找不到的 id
  跳过并在变更日志留痕。

## 2. gunEquip 健壮性（复核 [7]/[9]）
- 卸下分支改为按 `{旧槽位装备, 请求点名装备}` 双向解绑（原来 if_outfit=0 且
  equip_with_user_id=0 时会留下 `9003.gun_with_user_id=111` 孤儿）；
- 装入分支若该装备已绑在别的枪，先清旧枪槽位（原来会留 `gun222.equip1=9001` 孤儿）；
- 找不到枪/装备时仍回明文 `[]`（CheckONE 契约不能破），但写 `l1.changes.log` 备注；
- mutate note 加 `if_outfit`（原来装/卸两条日志文本完全相同）。

## 3. 自检
- `python tools/_m33verify/gs2_check.py` → `24 PASS / 0 FAIL`（合成 L1 走临时文件，
  真 state.mutate/log_note；覆盖批量卸下、两例孤儿、留痕、真存档未动、真存档双向一致性 0 违规）。
- `python tools/_m33verify/s2_equip_dryrun.py`（复核脚本）→ 全部断言通过；其 [10]
  「不动盘」断言原意是玩家存档不被改，本轮给该干跑补了 `state.log_note` 打桩
  （否则修复后的留痕会写进真 l1.changes.log），存档检查本身未放宽。

## 4. 未做/待人工
- **实机点「全部卸下」未完成**：MuMu（emulator-5554）的 `input tap` 落点与截图坐标存在
  非线性偏移（同一点按多次实测：点 (1310,505) 两次落在「研发」，点 (930,1020) 落在
  「任务」，点 (640/1050,505) 无响应），校准不收敛；`requests.log` 至今
  `grep -c 'Equip/unequip'` = 0。留一条给人工/后续：
  **打开人形装备面板 → 点「全部卸下」→ `grep -n "Equip/unequip" server/logs/requests.log`**，
  确认键名确为 `equip_with_user_ids` 且无「程序运行错误」弹窗。
- 当前修订版本的「装→卸→重登」实机复验（复核第 6 条）同样受上面输入问题阻塞，未做。

---

# 补记（2026-10-12 第六轮）：G-S3 誓约幂等 + 戒指钳位

复核 G-S3 报三处残留（重复契约翻倍再扣戒指 / 无戒指白送 / 库存 0 写成 -1）与
「无好感 gate」待定。本轮先用 `python tools/_m33verify/s3_contract_dryrun.py`
逐条复现（② 2000000→4000000 且 item7 4→3；③ 无行仍成功且不新建；④ number
写 -1；⑥ favor=0 也成功），再修。

## 1. 客户端契约（反汇编定案，决定「该不该拒绝」）
`GF.Battle.Gun::RequestContract`(0x2c280f8) 只写 `gun_with_user_id`；
`GF.Battle.Gun::RequestContractHandle`(0x2c28260) **没有失败分支**：
```
if (resp.Contains('soul_bond_time')) gun.soul_bond_time = resp[...].GetInt();
Gun::set_life(...); ...; UserInfo::set_ring(UserInfo::get_ring() - 1);  // 本地扣戒指
if ([this+0x50]) Action::Invoke(...);                                    // 誓约演出
```
另外全客户端 `Err_No` 字面量只被 RequestResult/LoginController/GetProducts 引用
（xref_lits），业务响应没有通用错误位。结论：**服务端「拒绝」在客户端表达不出来**
——回什么都会本地播演出、本地扣 1 戒指、本地标誓约，只是存档不同步。所以
「无戒指仍放行」和「不设好感 gate」不是宽容，而是与客户端保持一致；
真正的门在客户端 UI（誓约按钮只在好感满格时出现）。

## 2. 修了什么（handlers.gun_contract）
- **幂等**：`soul_bond == '1'` 直接回现状（不翻倍、不重复扣戒指、不动
  soul_bond_time）；响应仍是三键（gun_with_user_info/item_with_user_info/user_info）。
- **戒指钳位**：改为按行扣减且仅在 `number > 0` 时 `-1`；无行/`0` 时不写负数，
  改走 `state.log_note("Gun/contract 无戒指仍放行 …")` 留痕。
- docstring 把「本地移植口径」改写成上面第 1 条的反汇编依据（附 VA），避免后人再按
  「拒绝」方向改。备份：`server/handlers.py.pre_gs3.bak`（由当前文件反推 G-S3 前
  原文生成，diff 仅本函数块 —— 生成脚本 tools/_m33verify/_mk_pre_gs3_bak.py）。

## 3. 自检
- `python tools/_m33verify/gs3_check.py` → `19 PASS / 0 FAIL`（临时 L1 真走
  state.mutate/log_note：正常誓约四项、重复幂等三项、无行/库存 0 不写负数且留痕、
  未知 gun 回 {'status': 0} 零变动、favor=0 现状记录、真存档未动）。
- 复核脚本 `python tools/_m33verify/s3_contract_dryrun.py` 重跑：② after 仍
  `favor_toplimit=2000000 / item7=4`；④ after `item7='0'`；其余段不变。
- 回归：`gs1_check.py` 33 PASS、`gs2_check.py` 24 PASS、`s2_equip_dryrun.py` OK。

## 4. 遗留
- 实机复验（真机点一次誓约确认演出/戒指同步）受模拟器 input 映射问题阻塞（见第五轮），
  留人工：誓约一把 → 重登看 soul_bond/ring/好感条。

---

# 补记（2026-10-12 第七轮）：G-S4 扩编（Gun/combineGun）健壮性

复核 G-S4 报四点。先用 `python tools/_m33verify/s4_combine_dryrun.py` 复现
（SUMMARY pass=18/21：case14 抛 ValueError 会 500、case16 装备行悬挂、case17
锁定副本被吃），再修：

## 1. 副本装备解绑（handlers.gun_combine）
吃掉副本前，遍历它的 `equip1..4`，把对应装备行（若确实绑在该副本上）的
`gun_with_user_id` 置 "0"（复用 G-S2 的 `_equip_unbind`）。修后 case16：
`E1.gun_with_user_id=0`（原来悬挂在已删的 C1 上）。

## 2. 锁定/在队副本跳过（不吃）
`is_locked != 0` 或 `team_id != 0` 的副本跳过并写变更日志。依据：客户端材料列表
`CombineController::CanShowInMaterialList` 已按 isLocked(+0x184)/teamId<1 过滤
（复核已反汇编），服务端补齐即对称——正常 UI 选不出这类副本，此改动只挡越权请求。
修后 case15/17：副本保留、number 不变。**注**：复核脚本 case15 原断言是「仍被移除」
（修复前行为），已按复核自己的建议语义同步为「跳过」，并在脚本注释里写明。

## 3. 目标 number 脏数据 → 拒绝整单
`number` 缺失/空串按 1 处理（复核 case13 语义不变）；非数字（如 'abc'）则
`state.log_note` 留痕并回 `{"status": 0}`、零改动。**没按「兜底为 1」做**：猜成 1
会把真实编制数（例如其实已是 5）写成 2，反而丢数据。修后 case14 不再抛异常、
数据零变动（与该 case 的断言一致）。

## 4. 注释订正
段首行原写 `combine:[gun_id]`，与实际（按实例 id 匹配）相反 → 改为
`combine:[gun_with_user_id]` 并注明客户端证据（CombineController::RequestCombine
写 arrItem[i].gun.<+0x18> = Gun.id）。**不要**按 gun_id 匹配去改实现。

## 5. 自检 / 回归
- `python tools/_m33verify/gs4_check.py` → `20 PASS / 0 FAIL`（临时 L1 真走
  state.mutate/log_note：正常扩编+响应三键、装备解绑、锁定/在队跳过+留痕、
  脏 number 拒绝+留痕、缺字段视为 1、上限 5 不吃、4+2 只吃到 5、异 id/自吃/不存在忽略、
  真存档未动）。
- 复核脚本 `s4_combine_dryrun.py` → `SUMMARY pass=21/21`。
- 回归：`gs1_check` 33 / `gs2_check` 24 / `gs3_check` 19 PASS，
  `s2_equip_dryrun`、`s3_contract_dryrun` OK。
- 备份：`server/handlers.py.pre_gs4.bak`（由当前文件反推 G-S4 前原文生成，
  diff 仅本函数与段首注释；生成脚本 tools/_m33verify/_mk_pre_gs4_bak.py）。
- 服务端已重启（handlers.py 19:53:40 落盘 → 进程 19:55:49 起，80/443 LISTENING）。

## 6. 遗留
- 真档暴露面（读 l1.json）：116 只副本中 89 只未锁定，但带装备的 4 只与在队的 5 只
  全是锁定态 → 当前存档下两个新守卫都不会触发（属预防性修复）；
- UI 侧「选择角色」按钮 adb 合成点击不生效（老问题），实机点一次扩编仍留人工。

---

# 补记（2026-10-12 第八轮）：G-S5 送礼好感加固

复核 G-S5 指「数量不足/道具不存在返回错误而不是 500」不成立。跑
`python tools/_m33verify/s5_gift_verify.py` 复现：库存 0 送 1 → `number` 写
'-1' 且 favor 照 +30000；`gift_with_user_info` 键缺失 → 白送 +10000；
未知道具 999999 → 静默成功（无 status）；`item_id='abc'`/`num='1.5'` 抛
ValueError（gfserver 兜成 HTTP 500）。全部成立。

## 修了什么（handlers：_gift_favor / _gift_consume / 两个 handler）
- `_gift_consume`：库存不足、无该行、无 `gift_with_user_info` 键、number 脏
  → **False 且零改动**（不 setdefault、不写负数）。
- `_gift_favor`：表里没有该道具 → 返回 **None**（调用方拒绝）；表里有行但 favor=0
  → 仍返回 0（合法礼物，照常吃）；表读失败 → None。
- 两个 handler：`item_id`/`num` 解析包 try/except，脏参数 → `{"status": 0}`；
  `num<1` 拒绝（旧代码 `max(1,int(...))` 会把 num=0 当 1；`int(x or 1)` 也会把 0 变 1）；
  未知道具 → `{"status": 0}`；**先扣库存再加好感**，扣不动就整单回
  `{"status": 0}` 不落盘（旧代码先加好感、扣减失败被丢弃）。
- **封顶仍扣礼物**保留为有意口径（复核第 6 条）：客户端
  `RequestGiveGiftToGun::SuccessJsonHandleData`(0x2e96a18) 在 0x2e96b74
  **无条件** `Gift::GetGift(-num)` 本地扣减（不看响应内容），服务端不扣就与本地
  计数脱勾；所以「封顶不扣」反而更差。
- 顺带确认（不在本次改动）：同一 handler 里 `DormController::SettleDormFavor(resp)`
  会读响应根的 `all_favorup_gun: [{gun_with_user_id, favor_afteradd}]` 并把 favor
  **设为** `favor_afteradd`（绝对值）——本服目前不回这个键（客户端缺键时安全跳过）。
  是否补上（让好感条即时刷新）留待实机抓一次官方送礼响应再定，**未动**。

## 自检 / 回归
- `python tools/_m33verify/gs5_check.py` → `40 PASS / 0 FAIL`（临时 L1 真走
  state.mutate：正常送/铁血送、库存 0/无行/无键 三态的拒绝与零改动、未知道具、
  6 组脏参数不抛异常、x3 数量、封顶口径、未知人形/铁血、真存档未动）。
- 复核脚本 `s5_gift_verify.py` → 断言全过（其 STUB-CHECK 首单 favor=1009000 /
  number=4 不变；NO-GIFT-ROW 段现在「键未被重建 / delta=0 / 含 status」；
  CONTRACT x1/x2/x3 恒 `favor_toplimit=2000000`——G-S3 修复回归）。
- 备份：`server/handlers.py.pre_gs5.bak`（由当前文件反推 G-S5 前原文；
  生成脚本 tools/_m33verify/_mk_pre_gs5_bak.py）。
- 其余回归：gs1 33 / gs2 24 / gs3 19 / gs4 20 PASS，s2/s3/s4 干跑 OK。

## 遗留
- 实机（真机送一单看 favor 条与库存）受模拟器 input 映射问题阻塞，留人工；
  `all_favorup_gun` 是否补（见上）也需实机抓包定夺。

---

# 补记（2026-10-12 第九轮）：G-S6 情报中心收取（Dorm/get_data_cell）等级口径 + 缓冲

复核 G-S6 报四点（三项常量硬编码 / 周期是派生值 / 时钟无条件推 now 丢缓冲 / docstring 失实）。
跑 `python tools/_m33verify/s6_datacell_dryrun.py` 逐条复现（用例 7：仓库满时首次回
surplus 450，紧接着第二次回 0——缓冲被抹掉）。

## 1. 产量/暂存/仓库改为按玩家行现算（handlers._datacell_cfg）
- type=501 行：`parameter_1`「原始,纯净」每周期产量、`parameter_2`「原始,纯净」枢纽暂存上限；
  type=503 行：`parameter_1`「原始,纯净」仓库上限。依据：客户端
  `Data::GetPrimaryDataCellRecoverySpeed/Max`(0x21b9b80/0x21b9eac) 调
  `GetEstablishWithType(501)`、`GetPrimaryDataCellStorageMax`(0x21ba36c) 用 503（复核反汇编）。
- stc `furniture_establish_info` type=501 有 lv0..10（lv0 '10,0'/'90,0' → lv10 '50,20'/'450,180'），
  即产量/上限**等级相关**；常量 `DATA_CELL_RAW/PURE` 退化为「读不到行」时的兜底。

## 2. 周期改为「基值 × (100-功能技能缩减)/100」的派生值
- 基值 `datacell_change_unit_time=28800` 从 stc `game_config_info` 读（不再手写合成值）；
  `DATA_CELL_UNIT_SEC = ceil(28800×(100-8)/100) = 26496`（=7.36h，本档值，与原行为一致）。
- **功能技能的缩减（8%）服务端仍无来源**（客户端 `Data::GetReductionFactorByFunctonSkillType`
  从功能技能激活态现算；L1 里没有对应字段，`org_department_info.function_skill_id` 全空，
  `game_config_info` 也无该项）→ 暂时以常量 8% 兜底并写明 TODO：技能一旦变化必须同步。
  当前本地移植里芯片研发未打通、功能技能不会变，实际影响为零。

## 3. 枢纽缓冲持久化 + 时钟只按整周期推进（handlers.dorm_get_data_cell）
- 新模型（与客户端同构）：`have = min(暂存上限, 缓冲 + 产量×(now-ts)//周期)`；
  `got = min(have, 仓库余量)`；`缓冲 = have - got` **写回 L1 `surplus_datacell_info`**
  （官方档同名字段，顺手把残留 user_id 归一为本地移植账号）；`last_recover_time += 整周期×周期`
  （相位保留，原来是无条件 `= now`）。
- 与复核建议的一点差异（**有意**）：复核建议「got<accrued 时不推进时钟」；但客户端拿到
  响应后会按 `min(缓冲 + 产量×(now-ts), 上限)` 自己再算一遍，若 ts 不推进，刚收完条又会
  显示满、可反复点（正是文档第二轮修掉的症状）。因此改为**每次把已折算进缓冲的整周期
  记账掉**，缓冲本身靠 `surplus_datacell_info` 跨调用保留 —— 效果：仓库满时 surplus 稳定为
  450（用例 7 复跑 450/450/450），腾出位置后再收拿到的是 350 而不是又一轮 450。
- 干跑用例 1/2/3/4/5/6/8/9 行为不变（旧档首收 450/180、紧接二跑零收益等实机验收口径保持）。

## 4. docstring 订正
删掉「响应必须是邮件奖励包行（item_ids）」的失实段（早期误判），改成真实契约：
`base_cell/senior_cell/surplus_datacell` 三键 + 客户端自建 Package/ItemPackage 的说明。

## 5. G5 收口：客户端**确实**在登录时读 `surplus_datacell_info`
`python tools/xref_lits.py surplus_datacell_info` → 字面量 idx 18313，唯一引用点
**site 0x2117574 -> GameData::ReadUserInfo**（登录主数据读取）——即客户端登录时会把该块
读进来初始化本地 DataCell 缓存。所以把它写成权威值不只是「无害」，而是**必需**：
原来服务端从不写它，客户端每次重登缓存都回 0（房间条口径与服务端错位的根因）。
（`surplus_datacell` 那个字面量则是响应键，被 RequestDormGetDataCell::SuccessJsonHandleData
0x2b0c6b4 与 CommonCharacterRecord::InitList 引用。）
真机端到端观感（重启后房间条是否与服务端一致）仍留人工，但静态路径已闭环。

## 6. 自检 / 回归
- `python tools/_m33verify/gs6_check.py` → `25 PASS / 0 FAIL`（临时 L1 真走 state.mutate：
  常量兜底与派生周期、等级行覆盖、旧档 450/180 + 紧接零收益、仓库部分满时缓冲跨调用保留
  + 相位保留（ts=base+20×周期）、仓库满三次都保留、缺行自建、脏数据不炸、真存档未动）。
- 复核脚本 `s6_datacell_dryrun.py` → `OK 全部断言通过`（用例 7 现为 450/450/450）。
- 备份：`server/handlers.py.pre_gs6.bak`（改动前复制）。
- 全量回归：gs1..gs6 + s2/s3/s4/s5/s6 复核脚本全绿。

---

# 补记（2026-10-12 第十轮）：G-S7 电子脉冲结算边界加固

复核 G-S7 报 `_impulse_cfg` 两处边界缺陷。跑
`python tools/_m33verify/s7_impulse_dryrun.py` 复现：65 项检查 3 项 FAIL ——
`period` 解析出 0（parameter_1='1:5'）会让登录路径 `settle_impulse_now` 整除 0；
`parameter_2='-3'` 把上限变负、604 永久冻结。

## 修了什么（handlers._impulse_cfg / settle_impulse / _impulse_due）
- period：先把 `a//b` 算出来，**结果 > 0** 才采纳（原来只校验两段各自 > 0，'1:5' 得 0）；
- cap：`v = int(parameter_2)`，**v > 0** 才采纳（'-3' 是 truthy，原来会写进 cap）；
- 兜底再保险：`settle_impulse` 与 `_impulse_due` 开头各加
  `if period <= 0: return 0 / return False`（即使将来有人改了兜底常量也不会除零）。
- 行为不变：正常 901 行（'43200:1'/'14'）照旧 (43200,14)、相位保持、封顶 14。

## 留待决定（复核第 3 条，未改）
满额（cur>=cap）时 `settle_impulse` 仍把 `last_recover_time` 推进整周期 → 玩家消耗 1 枚后，
客户端倒计时 = `lrt+周期-now` 可能**不是**完整 12:00:00（是「上一个产出点+周期-now」的零头）。
是否该在满额时冻结计时，静态判不出，需实机对照；且当前服务端**没有任何 handler 会减少
604 或重置其 lrt**（`grep -rn '"604"' server/*.py` 只命中结算与展示），该语义实际不可达。
实机复核法（留人工）：满额状态消耗 1 枚 → 看协议控制中心倒计时是否完整 12:00:00；
若不是且官方是，就把 `add==0` 分支改成不写 `last_recover_time`。

## 自检 / 回归
- `python tools/_m33verify/gs7_check.py` → `22 PASS / 0 FAIL`（临时 L1 真走 state.mutate：
  正常 3 周期+100s→+3 且 lrt=base+3×周期、'1:5' 兜底 43200 且登录路径不崩、
  '-3' 兜底 14 且落后 9 周期能补到 14、满额/未来时钟/不到点/旧档 lrt=0/到点判定、
  真档 604 行 cfg 仍 (43200,14)、真 l1.json 未动）。
- 复核脚本 `s7_impulse_dryrun.py` → `65 项检查，0 项 FAIL / ALL PASS`（原 3 项 FAIL 转 PASS）。
- 备份：`server/handlers.py.pre_gs7.bak`（改动前复制）。
- 全量回归：gs1..gs7 + s2..s7 复核脚本全绿。

---

# 补记（2026-10-12 第十一轮）：G-S9 自补 spine 包 pathKey 大小写补齐（76 包 / 528 行）

复核 G-S9：M1895 链的三项动作成立，但全清单仍有 616 条
`assets/characters/*/spine/…`，其中 528 条/76 个**自补** spine 包未按已修 61 包的
同一规则改成 `Assets/Characters/<Dir>/Spine/…`。本轮补齐（官方自带写法不动）。

## 1. 工具：tools/fix_spine_case_dirs.py（--dry / 落盘）
逐包定目录大小写，取证顺序（不猜，无证据即报错退出）：
① 同一行 resName 词干（去扩展名与 `_Atlas/_Material/_SkeletonData` 后缀）与该目录
忽略大小写相等（`Beluga.atlas.txt → Beluga`、`M887_Atlas.asset → M887`）；
② 同包 base 行推出的目录直接套给同包的 R 变体行（`RM887.*` 与 `M887.*` 同属
`character_m887_spine`，目录只能有一个）；
③ 官方行佐证：`Assets/Resources/DaBao/Pics/Guns/<Token>/`、`DaBao/Spine/<Token>.prefab`、
`Pics/Icons/SpineHead/<Token>.png`（官方数据里 `wz63` 就是小写，取之；`M887`/`93R`/
`M&P9` 等取 CamelCase）。②与③不一致时取官方并告警（本次 0 例）。

## 2. 结果（resVison 190191 → 190192）
- 改写 **528 行 / 76 包**，逐行形状 `assets/characters/<d>/spine/…` →
  `Assets/Characters/<D>/Spine/…`（大小写以外零改动；`RM887.*` 这类叶子名保持原样）；
  含复核点名的 4 个 skin 包 `character_2025anniversay_{1..4}_spine`
  （→ `Assets/Characters/2025Anniversay_{1..4}/Spine/…`）。
- 残留 **88 行 / 11 个官方包**（`character_aa12/xm8/95type_30015/oc44_6207/vsk_7201/
  dog_fishman/kh2002_herdog/mastersergeant/rodelero/tanuki/unknown`）**原样保留**——
  它们与官方 `ResConfigLocal.full.bak`（190110）**逐键逐 pathKey 完全相同**（88/88 实证），
  且官方目录名本身就有小写（`unknown`/`tanuki`/`dog_fishman`）。因此验收口径应写作
  **「自补行 0 条、官方行原样保留」**，而不是「残留 0 条」。
- 只动清单（.ab 包与 fileHash/size/crc 全部未动）：`python tools/verify_manifest_full.py`
  → `查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0`。
  `server/data/android_keys.json` 无需同步（已核：其键是**包名**如 `characterm887spine`，
  不是 pathKey）。
- 清单是 UnityFS bundle：写入走 `trim_manifest.parse/serialize` + `env.file.save(packer="lz4")`，
  **先 del env 再就地写**（踩坑记录同 M33 第三轮）；备份 `ResConfigLocal.pre_spinecase2.bak`。
  服务端按请求现读清单文件（gfserver.serve_oss），**无需重启**；resVison+1 会让客户端
  重新拉清单（包哈希没变 → 不会重下 .ab）。

## 3. 自检 / 回归
- `python tools/_m33verify/gs9_verify.py` → `10 PASS / 0 FAIL`（改动 528 行/76 包、
  形状仅大小写、行数 98806 不变、残留 88 行/11 官方包且与 full.bak 逐键相同）。
- 复核脚本 `s9_manifest_scan.py` 复跑 → 命中 19654 行里不再有自补小写行
  （`Assets/Characters/...` 段分布正常）。
- 全量：gs1..gs9、s2..s7 复核脚本 + `verify_manifest_full.py` 全绿。

## 4. 未做（复核第 4 条）
真机 logcat 复核（把 M887/93R/Beluga 等弄进宿舍/前进营地随机池看是否还报 spine
资源错误）受模拟器 input 映射问题阻塞（见第五轮），留人工；静态侧已把 76 包的
pathKey 与官方命名对齐，与已实机验证过的 61 包同规则。

---

# 补记（2026-10-12 第十二轮）：G-S10 PC shader 清剿的文档口径与审计链

复核 G-S10 结论是「功能结果完整成立，文档两处描述与实测产物不符、全量报告被覆盖」。
本轮只动文档与工具审计链，**未动任何客户端内容**（包与清单零改动）。

1. **命名机制订正**（第三轮第 1 节工具条目 + 结果段）：2255 个包是**同名替换**
   （产物仍叫 `Spine/SkeletonGhost`，7468B，源 `apk:globalgamemanagers.assets.split0`），
   只有 FALLBACK 路径才出现 `SkeletonGhostShadow`（7912B）——二.6 的 6 个载具包属后者。
   已写明「按 SkeletonGhostShadow 追查这 2255 个包会找不到」。
2. **载具 6 包的归属**：补了口径说明——那 6 包 10-11 19:11 已修（190172→190177），
   **不在**本轮 2326/2325 名单里（`tools/pc_shaders.json` 查无）；本轮与载具相关的是
   5 个 `charactervehicledorm*spine`。
3. **下载量口径**：「100.03 MB」= best-effort **重试 4 个、实际改写 3 个**
   （assetmotherbase + assetparticlesother + resourceeffectdeployment = 104,884,886 B
   = 100.03 MiB）；assetshader（268,074 B，mtime 10-10 21:48）从未被改写，含它才是 100.28 MiB。
4. **审计链重建**：
   - 新 `tools/rebuild_shader_swap_report.py` → `tools/shader_swap_report.rebuilt.20261012-204450.json`
     （2326 包逐包：shader 名+platforms+大小、备份路径、是否仍缺 5；汇总 ok 2323 /
     仍带 PC blob 3 / 缺文件 0 / 缺备份 0）；
   - `tools/batch_swap_pc_shaders.py` 报告改为**带时间戳另存** + `shader_swap_ledger.txt`
     追加审计行（`--from-report` 仍读最新指针文件）；
   - `tools/batch_swap_run.err`（全量主日志，15:45）归档为
     `tools/_shader_swap_full_run.20261012-1545.err`。
   - 自检：`python tools/batch_swap_pc_shaders.py --only assetparticlesother --dry`
     → 走新分支并写出 `shader_swap_report.20261012-204606.json`（67B，ok=0 fail=0，
     空是因为是 dry）+ ledger 一行，证明新写法生效。
5. **crc=0 语义**：已写进踩坑清单——工具把 `crc` 一律置 0，客户端是否校验 crc 静态判不出
   （文档/工具假定校验字段是 fileHash）；实机复核法见文档第三节踩坑第 5 条。
6. 复核脚本复跑：`check_shader_names.py`（88/88 同名 7468 + 二.6 6 包 SkeletonGhostShadow
   7912）、`check_manifest_sample.py`（26 包问题 0）、`timeline_crosscheck.py`
   （15:36/16:02/16:05 三态）、`verify_manifest_full.py`（6321 条 0 mismatch）。

---

# 补记（2026-10-12 第十三轮）：G-S11 残留 3 包 / 5 shader 的处置

复核把「残留 3 包 / 5 shader」从「待观察」升级为「静态证据链证明挂在真实加载路径上」，
并指出文档没给触发清单、没准备替代映射。逐条处置：

## 已修：G4 = asset_motherbase 的 2 个死资产 shader（本轮唯一客户端改动）

证据（复跑复核的只读脚本，非转述）：
- `python tools/_m33verify/s11_mats.py` → 该包 9 个 Shader，2 个是 `platforms=[4]`；
  `building`/`terrain` 两个材质用 `Unity Shaders Book/Chapter 9/Shadow`，
  `Legacy Shaders/Specular` **没有任何材质引用**。
- `python tools/_m33verify/s11_mat_users.py` → `building`/`terrain` 的反向引用各只有
  1 处 = 本包 AssetBundle preload 表 → 包内 43 个 MeshRenderer 无一使用（死材质）。
- 依赖图（复核 s11_deps.py）：asset_motherbase 被 **0 个包**依赖；
  crashlog 全文 `grep -c motherbase` = **0**（从未被加载记录到）。
- 关键旁证：这两个 shader **现在就是 [4]**，而据点地图照常渲染 → 地图不碰它们。

修法（不改判据、不置空引用，走工具既有的同名 raw blob 通道）：
- `tools/batch_swap_pc_shaders.py` 的 FALLBACK 加两条（附属性对齐依据注释）：
  `Legacy Shaders/Specular → Legacy Shaders/Lightmapped/MotherBase`（属性 **4/4** 对齐，
  据点专用 lightmapped+高光，同为 Legacy 族）、
  `Unity Shaders Book/Chapter 9/Shadow → Custom/DifSpecPoint`（**2/4**，移动端
  assetshader 内已有 [5]；死材质，风险仅限这两个不可达材质）。
- 备份：包本体 `_bak_android/…assetmotherbase.ab.pre_gs11.bak`（工具自身的
  `.pre_shaderswap.bak` 是 16:00 的旧快照，未被覆盖）。
- 执行：`python tools/batch_swap_pc_shaders.py --only assetmotherbase`
  → `成功 1，失败 0`、`清单更新 1 处`、`清单已写：resVison=190193`。

自检：
- `python tools/scan_pc_shaders.py --one 7464f777…assetmotherbase.ab` → `OK（没有缺 5 的 shader）`；
  包内 9 个 shader 全部 `[5]`（新增 `Custom/DifSpecPoint`、`Legacy Shaders/Lightmapped/MotherBase`）。
- 材质→shader 复核：`building`/`terrain` 的 m_Shader pathID=-6805756891089543772 现指向
  `Custom/DifSpecPoint [5]`（同一 pathID 就地换数据，材质引用链未断）。
- 清单条目 `asset_motherbase`：`fileHash=CC-87-A7-67-…-39-B1`（连字符大写，与磁盘
  SHA-1 逐字节一致）、`sizeOriginal=sizeCompress=14173449`、`crc=0`。
- `python tools/verify_manifest_full.py` → 6321 条 `mismatch=0`。
- 逐包重建：`python tools/rebuild_shader_swap_report.py` →
  `{'total': 2326, 'ok': 2324, 'still_pc_blob': 2}`（204450 版是 2323/3）。
- 副作用：下次客户端启动会提示需更新 **约 13.5 MiB**（asset_motherbase 14,173,449 B），
  重下后即生效；服务端按请求读盘发清单，无需重启（gfserver.py:436 `open(fp,"rb")`）。

## 未修（needs-decision）：G1 / G2 / G3 —— 三处**活材质**引用，无确定性替代

- `SharpShader/sfx/mask`（6 材质，5 个被 resource_effect_effect / activitymap / avglanguage
  的真实 renderer 使用）、`SharpShader/sfx/all`（8-9 材质，同上）、
  `Particles/Standard Surface`（材质 MH_ka，被 mh_ka 两个 ParticleSystemRenderer +
  MH_kapian02 MeshRenderer 使用）。
- APK 里这 5 个名字 0 命中（复核 s11_apk_scan.py 全量 11535 文件；APK 内 shader 名 239 个，
  无 `SharpShader` 前缀）；属性重叠最好也只有 7/32、8/65、14/31。
- 因此**没有「同名或官方同族」的确定性替代**（铁律 6）→ 不硬换。两个选项摆在这里：
  ① **保持现状 + 实机复验**（推荐）：这 3 处材质当前就带着 PC blob，客户端加载到会抛
     `Desired shader compiler platform 5 is not available in shader blob`（效果加载失败 +
     crashlog 噪声），但不会崩游戏；先按下面的触发清单实测到底命中不命中。
  ② 换 FALLBACK：`SharpShader/sfx/mask → Particles/Alpha Blended MaskMove`（3/32，
     材质关键字 `_USE_MASK`/`_USE_DISSOLVE` 不会命中新 shader → 遮罩/溶解失效）；
     `SharpShader/sfx/all → Custom/EchoSpot`（8/65）；`Particles/Standard Surface → Standard`
     （14/31，丢 _SoftParticles*/_CameraFading/_Flipbook/_Distortion）。**副作用是视觉回退，
     需要先看一眼这三个 renderer 的观感再定**。两条路都不置空引用（G5）。
- 结论：这是「看得见的视觉回退」vs「看不见的加载报错」的取舍，且必须实机看效果，
  交人工决策；我不改判据把它记成已修。

## 实机复验清单（G6，静态判不了，交实机子代理）

修复后 crashlog 零新增只能证明「该会话走到的资产没触发」。请专门构造并每步后查
`server/logs/crashlog.txt` 是否新增 `Desired shader compiler platform 5`（**现行基线：
mtime 2026-10-12 19:36:34 / size 3,172,411 B**；复核给的 14:41 / 3,169,679 是傍晚会话前的旧值）：
1. 把 **DP-12 / PA-15 / MP9** 放进宿舍或前进营地随机池，反复进房
   （目标命中 DP12_ditan / DP12_ditan02 / PA15_xb_water / MH_ka）；
2. 进活动地图触发 LTCX_curve01/02（resource_activitymap）；
3. 走一次 AVG/剧情触发 LTCX_curve02 + LTCX_smoke（resourceavglanguage）。
（宿舍随机池那条链已在 crashlog 里留过同款调用栈：`SpineEffectController.AddEffect →
DormCharacterController.CheckSpecialEffect → …LoadEstablishRoomRandomGun`，
说明这条路径**确实**会打到 asset_particlesother。）

## 文档订正（G7）

第三轮结果段的数字口径已改写成「改写 2325 个（全量 2322 + best-effort 补写 3；按
『已无 [4] 残留』口径当时是 2323）」，消除 2326/2325/3 的互相矛盾；
残留表标注 assetmotherbase 已补修。

---

# 补记（2026-10-12 第十四轮）：G-S12 融合势力立绘白图（遗留）的处置

复核结论 unverifiable（静态全绿、症状必须实机看）。本轮**未动任何客户端内容**：
改文档 + 复跑静态检查 + 用 MuMu 实机做了一轮（部分）实机复核。

## 1. 文档订正（复核第 2、3 条，已改）

- 三处「融合势力白图…待与官方 PC 对照」改为「**疑似已由第三轮 shader 清剿修复，
  待实机复验**」——PC 对照已完成且**不能解释**白图（CDN 与官方 PC 包逐对象一致，
  唯一差异是 M33 自己的 `SkeletonGhost→SkeletonGhostShadow` 改名）；
  真正未验证的是「清理前 53 个带 PC shader 的融合势力包在 10-12 清剿后白图是否消失」。
- 「疑似未捕获占位图」假设**否证**并删除：atlasclipslistcharacter 的 `占位图` 实为
  黑底+灰点环（tools/_m33verify/s12_占位图.png），与「白底黑菱形」不符 →
  文档里写明**不要据此改动 sangvis 捕获状态字段**。

## 2. 静态复跑（本轮实测，非引用）

- `python tools/_m33verify/s12_boss_manifest_check.py` → `核对 164 个融合势力相关包：问题 0 个`
- `python tools/scan_pc_shaders.py --grep boss` → `扫完 93 包，含 PC shader 的包 0 个`；
  `--grep sangvis` → `扫完 19 包…0 个`
- `python tools/_m33verify/s12_white_scan.py` → `扫描包 58 个；可疑（近白/近全透明）贴图 0 张`
- `python tools/_m33verify/s12_sangvis_art_check.py` → 仅 5 单位缺 `_big`
  （2010/2013/2015/2018/3010），与官方 PC 包一致 → **不要修**（第 5 条）
- `python tools/_m33verify/s12_key_query.py "Assets/Resources/DaBao/Pics/Guns/ISC/ISC_big.prefab"`
  → `OK … bundle=character_isc`（历史缺口的 pathKey 现已全命中）
- `python tools/_m33verify/s12_pcformat_scan.py` → `融合势力相关包 201 个，贴图 437 张；
  含 PC 专有格式的包 112 个`（第 4 条的平台偏差属实）

## 3. 实机（MuMu）部分复核：坐标空间 + 已看过的屏幕

**先说结论：这次找到了之前「点不准」的原因** ——
`adb -s emulator-5554 shell dumpsys window displays` 显示 `init=1080x1920 / cur=1920x1080
mDisplayRotation=ROTATION_90`，`screencap` 出图 1920x1080 → **input tap 用 1920x1080 空间**；
若按 1080x1920（wm size 的 init 值）或按 1440x810 的缩略图坐标去点，就会「非线性偏移」。
换算：截图上量到的坐标 ×1.3333 即为 tap 坐标（本轮 编成/重装部队/仓库/研发/活动 全部一次点中）。
另外 `adb pull` 要加 `MSYS_NO_PATHCONV=1`，否则 `/sdcard/...` 会被 Git-Bash 改写成
`D:/Program Files/Git/sdcard/...`。

本轮实机看过的屏幕（截图存 tools/_m33verify/s12_*.png），**均无白底黑菱形**：
主界面、编成/梯队编成（SP9/利贝罗勒/AK-15/G11/索米 立绘正常）、重装部队（BGM-71 等）、
代理规划、仓库-单位（人形卡）、仓库-妖精（海滩妖精等 chibi）、仓库-重装部队（坦克/机甲）、
研发、活动（每日签到）。

**融合势力 UI 本轮没能走到**（以下路径已排除，省得后来人重走）：
- 编成 → 顶部只有 3 个 tab（梯队 / 重装部队 / 代理规划），左侧列表只有 梯队1-14；
- 研发 → 左列固定 7 项（技能训练/装备强化/装备校准/妖精强化/妖精校准/心智升级/组件强化）；
- 活动 → 只有 每日签到 / 礼包兑换；仓库 → 单位(ALL)/人形/妖精/重装部队/装备/道具；
- 编成右上「更多教学」里能看到「融合势力编队」的教程条目（说明功能在客户端里存在），
  但其「查看」只是教学页。
→ 建议由主流程/人工按 3.0600 客户端的实际入口（可能在主界面某个随进度解锁的按钮）再试，
  进 UI 后要抓的三串：`shader compiler platform`、`对象即不存在配置数据中`、`不能正常载入`。

本轮 logcat（`adb logcat -d`，19208 行）计数：
`shader compiler platform` = **0**、`不能正常载入` = **0**、
`对象即不存在配置数据中` = **6**（全部是
`Assets/Resources/DaBao/Pics/CardHomeBg/cg_*_New_Live2D.prefab`，即主界面活动卡 Live2D 背景，
与本缺口无关；顺带确认这两个 key 在清单里 MISS → 属另一个小缺口，主界面会回退静态图，
本轮不改）。crashlog 全程未增长（mtime 19:36:34 / 3,172,411 B）。

## 4. 第 4 条（112 包 PC 贴图格式）→ needs-decision，本轮不改

复核自己给的取舍依据成立：本机 GLES 扩展含 `GL_EXT_texture_compression_s3tc` /
`..._s3tc_srgb`（tools/_logcat_m55d.txt 第 6 行实测），且 150 包随机抽样中 88 包含 PC 格式
贴图而游戏整体可用 → DXT 大概率**不是**白图主因，只是「未清的平台偏差」。
重跑 repack 会把 112 个包全部改写（客户端要重下，`--mode rgba32` 还会让体积×~4、
`etc2` 会掉画质），收益未经实机验证 → 不硬做。**建议方案**：先只对「已拥有 43 单位」里
白图复现的那些包做小批 `python tools/repack_bundle.py --mode etc2`（keep 改名 → etc2），
刷清单 fileHash/size/crc + resVison+1，客户端重下后实机看效果；有效再全量。

---

# 补记（2026-10-12 第十五轮）：G-S13 延后项评估的处置（含「扩编 UI 点不动」实机翻案）

本轮**未动任何客户端内容、未改服务端行为**（只改文档 + 一条注释 + 实机观测）。

## 1. 复核第 3 条（扩编「选择角色」按钮）：**实机翻案，原结论不成立**

原声称「『选择角色』按钮不吃 adb 合成点击（环境限制）」→ **实测能点开**：
`工厂 → 扩编&解析 → 选择角色`（tap 坐标 493,480，1920x1080 空间）**一次点中**，
弹出角色选择面板（顶部 tab = 人形 FIGURINE / 融合势力 COALITION）✔，
列表按「有同名副本」过滤（M327×1、蝎式×4、FNC×4、X95×3、四式×3、Zas M21×2、StG44×2…）✔
→ 与「gun_id=369 只有 1 行 ⇒ 素材列表为空」的静态推断一致（空的是**那一把枪**，不是按钮）。
点 融合势力 tab → 列出 胡蜂SWAP/切割者SWAP/圣盾SWAP/痛击者SWAP/龙骑兵SWAP/护卫者SWAP ✔，
**chibi/卡片美术全部正常渲染，无白底黑菱形**；选 胡蜂SWAP → 进入「峰值解析」（解析等级 3>4、
阶段 4、编制上限+1）面板 ✔，点 **取消** 退出（**未点「解析」，未产生任何状态变更**）。
截图：tools/_m33verify/s13_2.png（扩编&解析空态）、s13_3.png（人形列表）、s13_4.png（融合势力列表）、
s13_5.png（峰值解析面板）。
⇒ 「点不动」的真因大概率是 **tap 坐标空间用错**（见第十四轮：tap 必须用 1920x1080，
用 wm size 的 1080x1920 或 1440x810 缩略图坐标就会「点了没反应」）。
**另外这条路径顺手解决了第十四轮没找到的入口**：融合势力单位列表 =
`工厂 → 扩编&解析 → 选择角色 → 融合势力` ✔（G-S12 复验可直接从这里进）。

## 2. 复核第 1 条（明文 ack 硬约束）：文档 + 代码注释双写

`Squad/fixFinish`、`Squad/researchUp` 是**明文 ack**（两个 `SuccessHandleData` 都走
WWW::get_text → CheckONE，只认 `'1'`/`'[]'`）→ 实现时必须同时加进 `PLAIN_ACK_ROUTES`。
已写进：
- `server/gfserver.py` PLAIN_ACK_ROUTES 上方注释（含「Gun/quickFix、Gun/fixFinish 是人形修复、
  已实现；Squad/ 前缀是重装部队、尚未实现」的防混淆说明）——**注释改动不影响行为，
  故本轮未重启服务端**（重启会掐断正在连的客户端会话）；`python -m py_compile server/gfserver.py` 通过。
- 本文档「Squad 族剩余端点」两条（第三节遗留 + 第三轮遗留）。
- 另补复核第 4 条：20 条路由字面量是**路由**全集，但 Squad 家族可能还有请求类不走这 20 条
  （`RequestUrls.SquadIteration` / `RequestSquadAddIteration` / `SquadStateCultivateController.
  OnClickIteration` 无对应路由字面量，28641 是 `Index/buyerAge`）→ 做到「迭代」界面时以抓包确认真名。

## 3. 复核第 2 条（前缀别混）：已改

原文档「Squad 族剩余端点（researchUp/quickFix 等）」容易被 grep `quickFix` 的人误判已完成
（`handlers.py:3032 Gun/quickFix`、`3044 Gun/fixFinish` 是**人形**修复，已实现）→ 已在
两处明确写成「**Squad/**researchUp / **Squad/**quickFix / **Squad/**fixFinish / **Squad/**fixSquads，
人形修复是 Gun/ 前缀、已实现，勿混」。

## 4. 复核第 5 条（验收路径）：写进这里，实现时照做

- **P1 维修台三连**：`Squad/fixSquads`（BeginFix，JSON）→ `Squad/quickFix`（JSON）+
  `Squad/fixFinish`（**PLAIN_ACK**）→ 实机序列：格纳库维修台点「开始维修」看是否落 fix act 行
  → 点槽位快速完成（确认一秒内两条请求、快速修复契约只扣 1：`item_id=4` 现存 5720）
  → 重登确认槽位清空。11 支重装部队 life 均非满（198~242），最可能先被点到。
- **P2 `Squad/researchUp`（PLAIN_ACK）**：静态只定位到 `UGUIPrefabs/Squad/ScientificResearch*`
  prefab，**未定位到发送按钮** → 先实机确认真实发送方再实现。
- P3：`Squad/addSquad`/`addSquadProgress`/`dataChange`（CPU 保存）/`upSquadStar`（星已满，
  且 `SuccessJsonHandleData` 非数组会**静默 return、UI 不刷新**）。
