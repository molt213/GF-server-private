# M16 —— 立绘错配真根因：_HE（和谐立绘）包缺失，全量合成修复

日期：2026-10-05 ｜ 状态：**实机验收通过**

## 一、症状与根因

用户报告：部分人形立绘显示错误（9A-91、SPP-1 等），**角色详情界面点进去显示的是别的人形的立绘**（实测为波波沙 PPSh-41），
在下方切换一次装扮再切回来才恢复正确。

根因（实锤）：

1. 客户端加载大立绘时**先请求和谐版路径** `<CODE>_<SKIN>_big_HE`，失败才回退正常路径。
2. 我方重建的热更清单里 **`_he` 条目缺失**（真 CDN 清单有 349 条，我方只剩 60 条——其余包本地没有，
   `trim_manifest.py` 直接裁掉整条）。
3. HE 查找失败时客户端**不清理图槽**：`Image` 保留上一次占用该槽位的贴图 → 用户看到别的人形的立绘。
   切换装扮会强制重载，于是"切一次就好了"。

证据：crashlog `character_9a91_8304_he包无Assets/.../9A91_8304_big_HE.prefab对象`；
logcat `异步加载热更资源包名 ... character9a918304he.ab` 后无后续对象加载。

## 二、修复：合成缺失的 HE 包

工具：`tools/synth_he.py`（新增）——以对应 normal 包为模板改名合成，纹理沿用**未和谐**原图
（CDN 已死、PC 端只有 62 个 HE 包，用正常图兜底是刻意选择：宁可给玩家正确的人形，也不要留旧图）。

**三条硬约束**（缺任一条都表现为"包在但图不显示/黑屏"）：

| # | 约束 | 不满足时的现象 |
|---|------|----------------|
| 1 | 内部 CAB 节点名换新（`CAB-<sha256[:32]>`） | Unity 报 `can't be loaded because another AssetBundle with the same files is already loaded`（normal 包加载失败，回退链断） |
| 2 | 容器路径 = 清单 `assetAllRes.pathKey` 的**小写**形式，且 `Pic/`→`Pic_HE/`、`x_big.prefab`→`x_big_he.prefab` | `character_x_he包无Assets/...对象`（客户端按小写路径做区分大小写查找） |
| 3 | `Texture2D.m_StreamData.path` 改写成新 CAB（`archive:/<新CAB>/<新CAB>.resS`） | `Could not open file archive:/CAB-<旧>...resS for read` + `async texture load: failed to load pic_X` → 立绘空白 |

另外：GameObject 名 `<X>_big`→`<X>_big_HE`、`AssetBundle.m_Name` = HE 包名（对齐真 `character_98k_he` 的布局）。
对于 HE 条目声明了、但源包容器里没有的 pic 路径，脚本会补一条容器项指向同名贴图（本次补上 2 条）。

## 三、结果

- 合成 **289 个** HE 包（另有 1 个 `avgpicprefabs_he` 因 normal 包本身也缺而无法合成）。
- 清单重建：bundle 条目 5845 → **6131**（Base 3175 / Add 2956），`android_keys.json` 同步重生成（6131 键）。
- `tools/verify_he.py`（新增）全量校验 **289 包 0 bad**（m_Name / 容器路径 / 纹理流路径三项）。
- 实机：客户端一轮提示"需要更新 413.90 MB"，确认后分批下齐 **349 个 HE 包**；
  9A-91（默认 + 追藏的秘密）、SPP-1（蓝莲夜）、Px4 风暴（默认，走 HE 路径）立绘全部正确；
  logcat **零** `failed to load` / 零 `包无` / 零 `Could not open file`；crashlog 无新增条目。

## 四、客户端更新弹窗的坑（运维口径）

- 弹窗（"检测到有资源文件需要更新 是否继续？"）有 **60 秒计时**：超时即跳过本轮，本轮最多下约 300MB。
  不够就重启客户端再走一轮（每轮都要点「确认」）。
- **不要点"是否下载完整资源包"那个复选框**：点它会清空待下载列表，之后再点「确认」什么都不会下。
  正确操作 = 弹窗出现后直接点「确认」。

## 五、遗留缺口（不影响立绘）

- `avgpicprefabs_he`：normal 包（`avgpicprefabs`）本身也不在清单里，无模板可合成。
- 5 个包的少量 pic 路径源包无对应贴图（prefab 路径正常，立绘不受影响）：
  `character_g43_he`（缺 `pic_g43_n.jpg`）、`character_mg3_he`（缺 `pic_mg3_2.png`）、
  `character_56-1type_he`（缺 `_2/_3`）、`character_m1887_2503_he`（缺两个 npc 图）、
  `character_spas12_3203_he`（缺 `pic_spas12_3203_n_mod.jpg`，清单里该路径还带一个不可见控制字符）。
- 清单重建仍不含 `bytesData` 列表（客户端"完整资源包下载"因此无内容）——本次未动，按需下载路径正常。

## 六、涉及文件

- `tools/synth_he.py`（新）、`tools/verify_he.py`（新）、`tools/inspect_he.py`（新）、`tools/dump_entry.py`（新）
- `server/data/cdn/android3060/*_he.ab`：+289 个合成包（总计 9.1 GB 资源目录）
- `server/data/cdn/ResConfigLocal.fulltrimmed.bak`（3,369,768 B）、`server/data/android_keys.json`（152,456 B）
