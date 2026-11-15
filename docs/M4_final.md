# M4 报告 —— 资源追新（PC→Android 全量重打包 + 清单策略）+ 写操作接口

状态：**资源管线全通并实机验证；写端点按主线逐条落地**。最后更新 2026-10-01。

## 一、结论速览

1. **PC→Android 重打包管线打通并实机验证**：客户端能下载、**按 SHA-1 校验通过**、
   落名使用我们重打包的包（`.temp` → 正式名），游戏内无平台不匹配/贴图格式错误；
   加载屏大插画、AVG 贴图、家具图集等由客户端**按需拉取我们的包并正常渲染**。
2. **全量重打包完成**：清单 5,915 条 → 5,295 条有 PC 原件（**0 失败**，15.6 分钟，
   输入 6.76GB → 输出 6.84GB）；另有 404 补包 485 条（客户端点名要、清单里没有的）。
   合计产物 **5,840 个 .ab / 7.05GB**。
3. **裁剪清单（ResConfigLocal）可用**：`tools/trim_manifest.py` 从真清单重建，
   `--selftest` 与原文件**字节级一致**；每个保留条目的 `fileHash`（SHA-1）与
   尺寸按**我方产物**重算 → 客户端校验通过。全量清单 3.16MB，客户端识别为
   **5,599.68 MB** 待下载资源并进入下载流程。
4. **客户端校验机制定案**：逐文件比 SHA-1（"本地文件/记录文件/文件校验失败"），
   不一致会 **abort 进程**（防作弊参与）；下载重启会 dispose 进行中的流留下
   半截文件 → 校验失败 → 自杀。因此"喂的包必须与清单声明一致"是硬约束。
5. **写端点方法定案并落地三条**：请求 schema 来自实抓，响应 schema 用 crashlog
   迭代 + 反汇编（掩码字面量还原）。`Automission/finishAutomission` 缺 3 键
   （`add_prize`/`add_gun_exp`/`add_fairy_exp`）→ 结算面板卡死，已修复并**实机验证**；
   `Gun/developGun`（人形制造）与 `Outhouse/establish_build_finish` 已实现并
   **协议级验证**（资源扣除 + 槽位写入 + 变更日志）。

## 二、重打包管线（tools/repack_bundle.py）

单包转换：PC UnityFS 壳 → ① Shader 按名换移动端 GLES 原件 ② Texture2D/Sprite
按名换移动端原件（尺寸必须一致）③ Sprite 的 texture PPtr 重写到壳的 path_id
④ `SerializedFile._m_target_platform = 13 (Android)` ⑤ lz4 存盘。产物走 stdout，
由 Bash 重定向落盘（工具不写文件，符合仓库安全约束）。

全量统计（5,815 包）：

| 项 | 数量 |
|---|---|
| Shader 换装 | 256 |
| Texture2D 换装（移动端原件） | 1,568 |
| Sprite 换装（含 PPtr 重写） | 1,134 |
| Sprite 跳过（尺寸/引用不安全） | 7,740 |
| 尺寸不一致跳过 | 268 |
| **保留 PC 纹理格式（BC/DXT）** | **27,248** |
| 重编码 | 0（keep 模式下实机未报格式错，暂不重编码） |

关键实现点：
- 平台字段：Unity 2018.4 的 `SerializedFile` 头里，引擎版本串之后就是
  `target_platform`；UnityPy 保存时写 `_m_target_platform`。**不改成 13 客户端
  直接拒载**（M3 的 PC 原包就是这么失败的）。
- 移动端原件来源：APK 解包副本 `apk_cn/assets/bin/Data/*`（11,537 个 SerializedFile），
  预建索引 `tools/mobile_asset_index.json`（188 Shader / 1,865 Texture2D / 6,926 Sprite）。
- 流式纹理（`m_StreamData` 非空）的移动端原件**跳过换装**（会留下悬空流引用）。
- Sprite 换装要求：移动端 Sprite 与它引用的纹理都在，且壳里有同名纹理、尺寸一致，
  否则跳过（宁可留 PC 原件也不喂坏图）。

## 三、清单（tools/trim_manifest.py）

真清单 `tools/resdata_mono.bin`（44 字段，Base 3,443 + Add 2,472 + bytesData 1,063）
用 `parse_resdata.py` 验证过的布局重建：头部（头 + 标量 + 六个列表 + encryptABNames）
重新序列化，`tips` 之后的 34 项 `prefabVision`（布局未解）**原样搬运**。

- `--selftest`：不裁剪重建 → 与原文件 **字节一致**（布局正确性的强证明）。
- `--emit keys`：导出 5,907 个"归一化内容名"，服务端 `/android3060` 兜底匹配用。
- 裁剪：只保留"目录里真有产物文件"的条目（去重），并按我方文件重算
  `fileHash`(SHA-1, XX-XX 格式) / `sizeOriginal` / `sizeCompress`。
- 全量裁剪：5,355 条保留 / 552 条无原件被裁 → 3,156,460 字节 bundle。

## 四、服务端 `/android3060`（A4）

请求名 = `<不定长 hash 前缀><内容名>.ab`（前缀长度 51~62 不等），产物名 =
`<清单 hashString><归一化内容名>.ab`。服务端三级匹配：
精确名 → 清单内容名表最长后缀 → 404（有歧义宁可 404 也不喂错包）。
索引按目录 mtime 缓存，避免每请求全目录扫描。

## 五、写操作接口（详见 docs/M4_endpoints.md）

- 状态层 `server/state.py`：L1 原子改写（tmp + replace）+ 变更日志。
- 已实现：
  - `Automission/finishAutomission`（8 键，**实机验证**：异常消失、结算面板不再卡）
  - `Gun/developGun`（人形制造：扣四资源 + 写 `outhouse_establish_info` 槽位 +
    回 `gun_id`；**协议级验证**：mp/ammo/mre/part 各 -30、槽位 start/num 落盘、
    `l1.changes.log` 有记录）
  - `Outhouse/establish_build_finish`（清该房间建造计时）
- 待实现：后勤 start/finish/abort、训练/强化、开发、抽卡、商城、邮件领取、领奖
  （清单与优先级见 M4_endpoints.md §4）。

## 六、实机验收记录（截图 docs/_m4_*.png）

| 步骤 | 结果 |
|---|---|
| 裁剪清单（4 条）→ 客户端下载 | 4 包 `.temp` 落名，尺寸与产物一致 ✅ |
| 60 包批量 + 60 条清单 | 60 包全部下载落名，0 报错 ✅ |
| 全量清单（5,355 条） | 客户端弹"资源更新 5,599.68 MB"并开始下载 ✅ |
| 全量下载中途 | 375 包落名后出现 1 次 SHA-1 校验失败（半截文件）→ 该轮**未** abort；
  速率约 0.3MB/s（404 重试拖慢），6.8GB 需数小时 → 决断：**保留清空清单 + 按需加载** ✅ |
| 按需加载（清空清单） | 客户端登录后按需拉取 `resourceavgtexture20xx`/家具/图集等，**加载屏大插画
  与 UI 正常渲染** ✅（保留 PC 纹理格式的 DXT5/BC7 未报任何格式错误） |
| 清空清单 + 重启客户端 | 客户端启动时**主动清空自己的包缓存**（日志"清除缓存完毕"×2），
  之前按需下载的 375 个包全被删（只剩 0 字节占位）→ **清空清单 = 缓存不跨会话** |
| Automission 结算 | 修复前后：卡结算面板 → 正常进活动页 ✅ |
| developGun 协议级 | 资源扣除/槽位写入/变更日志 ✅ |

## 七、已知缺口

1. **Android 独占内容**：客户端会请求 PC 侧没有的包（如 `characterm4sopmodii551`、
   部分 `live2dnewfairy*` 变体），服务端只能 404；客户端会打"资源下载失败"横幅
   并重试，多数情况下不致命，但**在 404 风暴下重启下载**可能触发 dispose 竞态
   → 半截文件 → 校验失败 → abort（M3 的"2.40% 中止"就是这个机制）。
2. **全量下载慢**：约 0.3MB/s（模拟器侧写盘 + 逐文件 SHA-1 校验 + 404 重试退避），
   6.8GB 需数小时；作为"可选预热"而非默认路径。
   **清空清单 = 缓存不跨会话**（客户端启动时主动清包缓存），所以想"一次下完、之后离线"
   必须用全量裁剪清单（`ResConfigLocal.fulltrimmed.bak`）；这条预热链路留 M5。
3. **宿舍家具**：部分家具包缺失导致宿舍加载卡住（缺包即 404）。
4. `/cartoon/*.jpg` 横幅无原件。
5. `bytesData`（.acb 音频）未纳入裁剪清单 → 客户端报"热更资源不存在音频文件"。
6. 写端点仅 3 条落地；后勤/抽卡/商城/邮件/领奖待做（方法与清单已备）。
