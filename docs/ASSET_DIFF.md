# 活动关卡 / 资源差异取证（ASSET_DIFF）

- 生成时间：2026-10-27
- 取证范围：`PLAN_9.md` §1.3 / §2.2 / §4 所列活动关卡、地图、活动立绘、OPS 标题/图标/预加载。
- 只读取证，未改任何代码或资源；本轮只写本文件。
- 证明等级：
  - **[已复现]**：本 ask 内用命令/UnityPy/清单解析亲自跑出。
  - **[部分]**：有直接证据，但因果链的中间一步未独立证明。
  - **[未确认]**：拿不到客户端真实契约或本轮工具/权限做不到，按"阻塞/待 Phase 0"记录。

工具与版本：`UnityPy 1.25.3`（逐包 `UnityPy.load`，一次只开一个包）、`tools/dump_manifest.py`、`tools/trim_manifest.py`（只解析 `ResConfigLocal` 的 ResData）、`capstone 5.0.7`（磁盘 `arm64-v8a_libil2cpp.so` 静态反汇编，见 §8 的限制）、`crashlog.txt`、`requests.log`、`port/out/stc/tables2`、`server/data/cdn/android3060`、PC `StreamingAssets/Res/Pc`。

---

## 0. 结论摘要（先看这里）

| # | 问题 | 结论 | 等级 |
|---|---|---|---|
| 1 | 5233 第 23 行及之后 | 第 23 行 `id=23 / campaign=-48 / bg_code=active_PoincareRecurrence`（任务/计划里称“溯源回归”）；`5016.campaign=-48` 有 103 个任务，id `10799..10904`，其中 `special_type=9` 55 个、`0` 42 个、`1` 6 个。第 23–63 行完整 campaign→任务范围见表 A。 | 已复现 |
| 2 | 黑屏+终止作战根因链 | `OPS20_N` 缺失真实存在（crashlog 13409），但同包 `OPS20_Y` 存在且包已被客户端 200 拉取，单独一条 `_N` miss 不足以证明致命；**35 个缺 Sprite 的说法复现不出来**：实际 140 个地图包里 80 个有 Sprite、**60 个没有**，其中 39 个被第 23–63 行活动引用；PC 侧 140 个包与 Android 对象/名称/PPtr 完全一致，PC 也没有 Sprite。`building_info={}`、`spot_trans_buiding` 键不下发是服务端代码写死（`handlers.py:18480-18507`）；`CheckAnim` NRE 是 crashlog 实锤（13421-13422），但“空 building_info → 具体哪个指针为 null → NRE”的中间一步未反汇编证明。 | 部分 |
| 3 | `special_type=9` 剧情点 | `5016` 的 11913 等行确为 `special_type=9`；服务端 `combinationInfo` 原样下发 `specialType:9`（本地调用 handler 实读）；`5002` 该 mission 点位数=0；客户端仍发了 `startMission 11913`，随后 OPS 面板反复实例化 `MissionPanelTitle`。`Mission/eventDraw` 现在回 `{"draw_info":[]}`，客户端接受并继续，**不能证明它是转圈的直接异常点**；Lua `OPSPanelMissionHolder.RefreshUI` 在 `groupInfo==nil` 时自递归（`OPSPanelMissionHolder.lua.lua:33-43`）是“反复实例化/转圈”的合理机制，但 `groupInfo` 由哪条响应填充未独立证死。回包形状已用 `python tools/keyscan.py 95059` 复核：根级 `draw_info` 数组元素只读 `draw_event_id/draw_num/draw_endtime`；根级 `mission_group_today_reset_num` 数组元素读 `mission_group_id/num`；根级 `tomorrow_unix`/`after_days` 是 int（见 §4.3）。 | 部分 |
| 4 | `avgpicprefabsgunfi/gungo` | **不是跨包 PPtr**：两个 prefab 的 Image `m_Sprite` 都是 `{FileID:0,PathID:0}`；`gunfi` 的 `orderScale[].picname` 是 `pic_APC556`…`_4`，真正 Sprite 在 `character_apc556.ab`；`gungo` 的自定义 MB `pic=[]/orderScale=[]/imageName=""`，真正 Sprite 在 `character_golyat.ab`。清单里两个 prefab 包都在 `Add`，三条 prefab 行的 `hasCodes` 都是 `[]`；目标角色包在 `Base`，Sprite 行有 hashCode。修法=给 prefab 行补 hasCodes 指向角色 Sprite 资产码（或把 Sprite 并进 prefab 包）。 | 已复现 |
| 5 | `resourceiconops` / `active_*logo` / 2024-2025 左背景 | `resource_icon_ops` 清单 471 行、包内 939 个对象/942 个 container，`Pics/Title/` 只有 2 条（202602activity 与其 `_base`）。第 23–63 行需要的 14 个 `missionselect_*` 标题里 **13 个缺 `Pics/Title/*` 别名**（表 E）。`active_*logo` 23 个在 `resource_title`（Base，101 Sprite）里全部存在，hashCode 齐全；不在 `resource_icon_ops`。202410/202412 的左背景 sprite 包已被各自 `*_Left.prefab` 的 hasCodes 引用，requests.log 也实际拉过；**202507 的 20 个 sprite 码没有任何清单行引用，requests.log 里 0 次请求**；202505/202509 同样为 0。 | 已复现 |
| 6 | 地图 PC vs Android | 140/140 包的 `AssetBundle`/Texture2D/Sprite 名称、PathID、Sprite→Texture PPtr、TextureFormat 完全一致；80 个有 Sprite，60 个没有；**0 个包有 `_N` 纹理**，所有包名都是 `_Y`，10 个包另有 `_S`。PC 没有任何“Android 缺、PC 有”的 Sprite 或 `_N`，**不能靠拷 PC 包补**；只能在现有 `_Y` 纹理上补 Sprite/`_N` 别名。 | 已复现 |
| 7 | 精确修复清单 | 地图 39 个活动用包的包名/resName/pathKey/hashCode/fileHash/texture PathID 见表 G；gunfi/gungo 的 hasCodes 见表 D；iconops 13 条 Title 别名及目标 Sprite/Texture PathID 见表 E；202507 的 20 个预加载码见表 F。 | 已复现 |

---

## 1. 取证方法与原始命令

本 ask 内实际执行、可复核的命令（没有跑全量 10G 脚本，没有 adb）：

1. 逐包扫描 140 个 Android 地图包（一次 `UnityPy.load` 一个）：

   ```
   python - <<'PY'
   import UnityPy, glob, os, re
   root=r"D:\claude\gf\gfserver\server\data\cdn\android3060"
   ...
   for p in glob.glob(root+r"\*assetmap*.ab"):
       env=UnityPy.load(p)
       # 统计 Texture2D / Sprite / container / externals
   PY
   ```

   输出：`with sprite 80 / without sprite 60 / with _N tex [] / with _S tex 10 / total 140`。

2. 同上扫描 PC `StreamingAssets/Res/Pc` 的 140 个地图包，并逐包比较 `(AssetBundle 名, Texture2D 名/宽/高/格式, Sprite 名, Sprite→texture PPtr)`：

   输出：`A 140 P 140`、`identical object/name/PPtr: 140 differing: 0`、`PC has Sprite, Android missing:` 空。

3. 解析 `server/data/cdn/ResConfigLocal`（3,434,341 B）的 ResData：

   ```
   python tools/dump_manifest.py server/data/cdn/ResConfigLocal --grep OPS20
   python tools/dump_manifest.py server/data/cdn/ResConfigLocal --grep mapops
   ```

   以及 `trim_manifest.parse()` 后直接遍历 `Base/Add` 的 `assetBundleName / resname / hashString / fileHash / sizeOriginal / assetAllRes(pathKey,resName,hashCode,hasCodes)`。

4. 读 `5233.json` / `5016.json` / `5002.json` / `5015.json`（`port/out/stc/tables2`），按列名索引，不按列序硬编码。

5. crashlog/requests.log 只读 `grep -n` / `sed -n`，截断到 200-300 列；没有全文件加载。

6. 本地直接调用 `handlers.mission_combination_info()`（不经过 80/443 端口、不发外网）验证 11889/11913/11988 的 `specialType`。

7. 静态反汇编：`port/out/arm64-v8a_libil2cpp.so` + `port/out/symmap.tsv`，用 capstone 读 VA。成功的例子：`RequestDrawEvent::SuccessJsonHandleData` VA `0x2b0dccc` 能正常反汇编；失败的例子：`DeploymentBuildingController::CheckAnim` VA `0x23f26b8` 处字节 `7af13449…` 反汇编 0 条指令（该段方法体不是可静态解码的 ARM64 明文），因此 §3.4 的具体空指针未确认。

8. 客户端真实字符串：`port/out/metadata.final.dat`（30,102,624 B）中 offset `1052800` 附近有一串连续字面量：

   ```
   ...real_num SuccessHandle mission_group_id draw_info draw_num draw_endtime
   draw_event_id mission_group_today_reset_num tomorrow_unix ...
   ```

   这是 §4 里 `Mission/eventDraw` 回包键名的主要依据；它是 metadata 字符串，键名/嵌套已用 `python tools/keyscan.py 95059` 在方法 0x2b0dccc 上复核（见 §4.3）。

---

## 2. Q1：5233 第 23 行及之后的活动 / 5016 关联

### 2.1 关联规则（已复现）

- `5233.campaign_id`（第 2 列）与 `5016.campaign`（列 index 4）相等；`5233` 一行就是一个 activity campaign。
- `5016.id` 是 mission_id；`5002.mission_id` 指向 `5016.id`，`5002.building_id` 指向 `5015.id`。
- `5233.bg_code`（列 index 6）是 OPS 面板的标题背景名；`5233.scene_name`（列 index 9）是 logo 名；`event_prize_level/rank_id` 是活动积分档位/排行列。
- `5016.special_type`（列 index 8）：`0` 白天、`1` 夜战、`9` 剧情点。`0-based` 列名见 `tools/_table_meta.json` 的 5016 列；服务端读取在 `server/handlers.py:14714-14720`。
- `5016.map_res_name` 用 `;` 分隔多张图（同一 mission 可分阶段换图）。

### 2.2 表 A：5233 第 23–63 行完整对照

格式：`5233.id | campaign | bg_code | scene_name | 5016 任务数 | mission_id 范围 | special_type 分布 | map_res_name 集合`。
表 A 的 `5016` 统计只统计 `5016.campaign == campaign` 的行；`special_type` 为 `{9:n,0:n,1:n}`。

| id | campaign | bg_code | scene_name | n | mission ids | special_type | map_res_name |
|---:|---:|---|---|---:|---|---|---|
| 23 | -48 | active_PoincareRecurrence | PoincareRecurrencelogo | 103 | 10799..10904 | {9:55,0:42,1:6} | BloodNetwork_Y,Chapter1_Y,OPS5_Y,OPS68_Y,OPS71_Y,OPS72_Y,OPS78_Y,OPS79_Y,OPS80_Y,OPS81_Y,OPS82_Y,OPS83_Y,OPS84_Y |
| 24 | -34 | active_19Halloween |  | 4 | 10381..10384 | {0:2,1:2} | OPS27_Y,OPS5_Y |
| 25 | -35 | active_19Xmas |  | 4 | 10385..10388 | {0:2,1:2} | OPS30_Y,OPS31_Y |
| 26 | -37 | active_WhiteDay2020 | active_WhiteDay2020logo | 10 | 10475..10765 | {1:7,9:3} | OPS41_Y,OPS5_Y |
| 27 | -40 | active_Bikini2020 |  | 4 | 10504..10507 | {0:4} | OPS28_Y |
| 28 | -47 | active_Bikini2021 |  | 4 | 10780..10783 | {0:4} | OPS5_Y,OPS77_Y |
| 29 | -39 | missionselect_Sing_RE |  | 1 | 10508..10508 | {1:1} | Chapter10_Y |
| 30 | -42 | active_Halloween2020 | Halloween2020logo | 16 | 10580..10595 | {1:2,0:6,9:8} | Chapter1_Y,OPS56_Y,OPS5_Y |
| 31 | -50 | active_WhiteDay2022 | active_WhiteDay2022logo | 15 | 11083..11097 | {0:5,9:10} | Chapter1_Y,OPS84_Y,OPS85_Y,OPS93_Y |
| 32 | -45 | missionselect_ContinuumTurbulenceRemake |  | 1 | 10766..10766 | {1:1} | OPS9_Y |
| 33 | -53 | missionselect_PolarizedLight_RE |  | 1 | 11116..11116 | {1:1} | OPS15_Y |
| 34 | -59 | active_2023Rouge | active_2023Rougelogo | 12 | 11321..11332 | {0:12} | BloodNetwork_Y,OPS5_Y |
| 35 | -55 | missionselect_Reversible_RE |  | 1 | 11320..11320 | {1:1} | OPS21_Y |
| 36 | -60 | missionselect_Labyrinthine Defense_RE |  | 1 | 11435..11435 | {0:1} | OPS38_Y |
| 37 | -51 | active_FixedPoint | FixedPointlogo | 72 | 11011..11082 | {9:29,0:43} | OPS12_Y,OPS16_Y,OPS53_Y,OPS5_Y,OPS63_Y,OPS82_Y,OPS86_Y,OPS87_Y,OPS88_Y,OPS89_Y,OPS90_Y,OPS91_Y,OPS92_Y |
| 38 | -52 | active_Bikini_2022 | Bikini_2022logo | 23 | 11098..11882 | {9:7,1:6,0:10} | Chapter1_Y,OPS5_Y,OPS67_Y,OPS87_Y,OPS94_Y |
| 39 | -56 | active_eclipses | active_eclipseslogo | 30 | 11233..11319 | {0:12,9:18} | OPS51_Y,OPS5_Y,OPS67_Y,OPS71_Y,OPS95_Y,OPS96_Y |
| 40 | -63 | missionselect_DualRandomness_RE |  | 1 | 11497..11497 | {1:1} | OPS54_Y |
| 41 | -65 | missionselect_MirrorStage_RE |  | 1 | 11549..11549 | {0:1} | OPS62_Y,OPS64_Y,OPS69_Y |
| 42 | -67 | missionselect_PoincareRecurrenceRemake |  | 1 | 11630..11630 | {0:1} | OPS5_Y |
| 43 | -40401 | missionselect_FixedPoint_RE |  | 9 | 11002..11010 | {0:9} | OPS5_Y |
| 44 | -54 | active_2022Summer | active_2022Summerlogo | 114 | 11119..11232 | {0:30,1:15,9:69} | BloodNetwork_Y,Chapter1_Y,OPS34_Y,OPS50_Y,OPS51_Y,OPS54_Y,OPS5_Y,OPS63_Y,OPS67_Y,OPS85_Y,OPS95_Y,OPS96_Y,OPS97_Y,OPS98_Y |
| 45 | -61 | active_202307 | active_202307logo | 25 | 11436..11460 | {0:22,9:3} | OPS5_Y,OPS67_Y |
| 46 | -40402 | missionselect_2022SummerExt |  | 2 | 11117..11118 | {1:2} | OPS5_Y |
| 47 | -62 | active_2023se | active_2023selogo | 28 | 11461..11496 | {0:18,9:10} | BloodNetwork_Y,OPS5_Y |
| 48 | -58 | active_Slowshock | active_Slowshocklogo | 100 | 11333..11434 | {9:60,0:40} | OPS101_Y,OPS102_Y,OPS51_Y,OPS5_Y,OPS67_Y,OPS70_Y,OPS71_Y,OPS84_Y,OPS85_Y,OPS90_Y,OPS91_Y,OPS92_Y |
| 49 | -40403 | missionselect_SlowshockExt |  | 2 | 11402..11403 | {0:1,1:1} | OPS5_Y |
| 50 | -68 | active_202404 | active_202404logo | 28 | 11631..11658 | {9:17,0:11} | BloodNetwork_Y,OPS205_Y,OPS206_Y,OPS5_Y,OPS68_Y |
| 51 | -69 | active_202406 | active_202406logo | 29 | 11659..11687 | {0:11,9:18} | BloodNetwork_Y,OPS207_Y,OPS208_Y |
| 52 | -70 | active_202407 | active_202407logo | 29 | 11700..11728 | {0:12,9:17} | BloodNetwork_Y,OPS18_Y,OPS207_Y,OPS301_Y,OPS302_Y,OPS56_Y,OPS62_Y |
| 53 | -71 | active_202408 | active_202408logo | 32 | 11730..11761 | {9:20,0:12} | BloodNetwork_Y,Chapter1_Y,OPS303_Y,OPS304_Y |
| 54 | -72 | active_202410 | active_202410logo | 31 | 11762..11792 | {9:19,0:12} | Chapter1_Y,OPS103_Y,OPS305_Y,OPS51_Y,OPS5_Y,OPS68_Y |
| 55 | -49 | active_Xmas2021 | active_Xmas2021logo | 10 | 10988..10997 | {9:6,0:4} | Chapter1_Y,OPS85_Y |
| 56 | -74 | active_202412 | active_202412logo | 46 | 11835..11880 | {9:27,0:19} | BloodNetwork_Y,OPS303_Y,OPS305_Y,OPS310_Y,OPS311_Y,OPS312_Y,OPS313_Y,OPS67_Y |
| 57 | -40404 | missionselect_202412activityExt |  | 1 | 11603..11603 | {0:1} | BloodNetwork_Y |
| 58 | -75 | active_202505 | active_202505logo | 34 | 11883..11916 | {9:17,0:17} | Chapter1_Y,OPS20_Y,OPS304_Y,OPS305_Y,OPS314_Y,OPS5_Y,OPS62_Y |
| 59 | -76 | active_202507 | active_202507logo | 29 | 11917..11945 | {9:9,0:14,1:6} | Chapter11_Y,OPS206_Y,OPS305_Y,OPS312_Y,OPS36_Y,OPS64_Y,OPS67_Y,OPS91_Y,OPS9_Y |
| 60 | -78 | active_202509 | active_202509logo | 40 | 11947..11986 | {9:19,0:20,1:1} | Chapter0_1_Y,Chapter11_Y,OPS206_Y,OPS305_Y,OPS315_Y,OPS50_Y,OPS5_Y,OPS67_Y,OPS71_Y |
| 61 | -77 | missionselect_202509rabbit |  | 1 | 11946..11946 | {0:1} | OPS5_Y |
| 62 | -79 | active_202602 | active_202602logo | 1 | 11987..11987 | {1:1} | OPS1_Y |
| 63 | -40405 | missionselect_202602activity |  | 1 | 11988..11988 | {1:1} | OPS316_Y |

备注：
- 第 23 行 `campaign=-48` 的任务里 `special_type=9` 占 55 个，是“剧情点”最多的一个活动；`5002` 里 `special_type=9` 的 mission 通常 0 个 spot（见 §4.1 的 11913）。
- 第 38 行 `mission_id` 范围跨到 11882，是 5016 的 `campaign=-52` 行里混入了一个高 id；按 `5016.campaign` 统计，不是按 id 连续性推断。
- 上述 `map_res_name` 里的 `_Y` 是纹理名后缀；`5002` 里实际 spot 的 `building_id` 另见 §3.3。

---

## 3. Q2：黑屏 + “终止作战”的根因链，逐环证据

> 结论先说：这条链上“OPS20_N 缺失”“60 个包缺 Sprite”“building_info 空/spot_trans_buiding 不下发”“CheckAnim NRE”四件事都有直接证据；但“OPS20_N/缺 Sprite 直接导致 CheckAnim NRE”不是一条已证明的因果链。真正让 `CreateSpots/CreateMap` 中断的是 `CheckAnim` 的 NRE（crashlog 13421-13428），`OPS20_N` 的 miss 是同一次加载里的另一条资源告警。

### 3.1 环 1：`OPS20_N` 缺失（真实，但单独不足以判死）

- crashlog:

  ```
  server/logs/crashlog.txt:13409:
  Assets/Resources/DaBao/Maps/OPS20_N.png对象即不存在配置数据中,也不存在于Resources目录里！
  ```

- 同一个包在客户端侧确实被请求并 200 返回：

  ```
  requests.log:88542  GET .../ccHdWpOu…assetmapops20.ab
  requests.log:88543     -> 200 android3060 ...assetmapops20.ab [suffix] (472764B)
  requests.log:149432 GET .../assetmapops20.ab
  requests.log:149433    -> 200 ... (472764B)
  ```

- UnityPy 实读 `a3b8537f51e8ff1686919130def5f24dassetmapops20.ab`：

  ```
  types: {'Texture2D': 1, 'AssetBundle': 1}
  TEX pid=-1447640753097441653 name='OPS20_Y' 2048x2048 fmt=10
  container: assets/resources/dabao/maps/ops20_y.png -> PPtr(FileID=0, PathID=-1447640753097441653)
  ```

  同包没有 Sprite、没有 `ios20_n.png`/`ops20_n.png` 容器。PC 同包对象/名称/PPtr **完全一致**（见 §7）。

- 判定：`_N` 资源确实不存在（不是服务端 404，也不是包没下发）；但同一次加载里 `OPS20_Y` 与 `assetmapops20` 包均已加载，且全 crashlog 只有 `OPS20_N`/`OPS35_N` 两条同类 miss（`crashlog.txt:3983/3985` 是 OPS35），没有“每个白天图都 miss `_N`”的证据。`_N` miss 更像日志告警/回退路径，**不能单独证明它是黑屏根因**。等级：**[部分]**。

### 3.2 环 2：地图包缺 Sprite（不是 35，是 60；39 个被活动使用）

本 ask 内对 140 个 Android 地图包逐包 `UnityPy.load`，统计 `Sprite` 对象是否存在：

```
with sprite 80
without sprite 60
with _N tex []
with _S tex 10  # chapter1..7, ops21, ops22, ops23
total 140
```

**PLAN_9 写的“35 个新图包只有 Texture2D、没有 Sprite”没有复现出来。**实际是：

- 60 个包只有 Texture2D、没有 Sprite；
- 其中 39 个被 `5233` 第 23–63 行的活动 `5016.map_res_name` 引用（39 个包名见 §8.1 表 G；60 个完整集合见 §7.3）；
- 另外 21 个（如 `chapter12`、`ops100/104/110`、`ops25/32/33/37/39/40/57/58/59/60/61/73/74/75/76/99`）当前活动表没引用，但同样是“只有 Texture2D”。

每条缺 Sprite 的包的共同对象形态（以 OPS20 为例）：

```
types: {'Texture2D': 1, 'AssetBundle': 1}
AssetBundle.m_PreloadTable = [(FileID=0, PathID=<Texture PathID>)]
container: assets/resources/dabao/maps/ops20_y.png -> Texture2D PPtr
```

有 Sprite 的包（以 OPS1 为例）是官方双条目形态：

```
AssetBundle.m_PreloadTable = [(0, 2561820215204254270), (0, 3904653530058387491)]
container: assets/resources/dabao/maps/ops1_y.png -> {preloadIndex:0, preloadSize:2, asset: Texture2D}
container: assets/resources/dabao/maps/ops1_y.png -> {preloadIndex:0, preloadSize:2, asset: Sprite}
Sprite: m_Name=OPS1_Y, m_RD.texture={FileID:0, PathID:2561820215204254270},
        m_Rect=0,0,2048,2048, m_PixelsToUnits=100, m_RD.settingsRaw=0x40,
        m_RD.uvTransform=(100,1024,100,1024)
```

判定：**60 个包缺 Sprite 是已复现的资产事实**；“35”这个数字没有可复现口径（按“第 23 行后新图”算是 32，按“第 23–63 行活动引用”算是 39，按“其中 special_type=0 的图”算是 36，按全量算是 60；没有任何一种精确等于 35，36 是最接近的一个）。等级：**[已复现]**（数量与对象形态）/[未确认]（35 的来源）。

### 3.3 环 3：`building_info` / `spot_trans_buiding` 为空/缺失

服务端 `Mission/startMission` 的返回体（`server/handlers.py:18480-18507`）：

```
18480  # building_info：**暂时不发**。...
18486  buildings = {}
...
18507  "building_info": buildings,
```

`spot_trans_buiding` 只有注释（`handlers.py:18490-18497`），**返回 dict 里根本没有这个键**（`return {` 从 18498 开始，到 18507 只有 `building_info`）。所以：

- `building_info` 恒 `{}`；
- `spot_trans_buiding` 恒缺失。

对应的现实响应（crashlog 里客户端打印的 body）确实为 `{}`：

```
crashlog.txt:11023:
{"mission_id": 11482, "spot_id": 0, "seed": 20261003, "ap": 5, "building_info": {}, ...}
```

`OPS20` 的 mission 11889 `Mission/combinationInfo` 在 requests.log 里是 489B（`requests.log:176466`），`startMission` 的响应体没有在 requests.log 里打印；但 11889 的 `5002` 点位里有 5 个非零 `building_id`：

```
5002 rows for mission 11889 (41 spots):
spot 87533 building_id=750012
spot 87539 building_id=750002
spot 87551 building_id=750001
spot 87564 building_id=750401
spot 87565 building_id=750011
```

这些 id 在 `5015` 表里都存在（750001/750002/750003/750004/750011/750012/750013/750014/750401/751502），且 `type=5` 或 `7`。也就是说：**不是 5015 缺行，而是服务端没有把“点位→建筑实例”的 action 数据下发给客户端**。

判定：空/缺失是 **[已复现]**；是否因此导致 `CheckAnim` NRE 是 **[部分]**（见 3.4）。

### 3.4 环 4：`CheckAnim` NRE（致命环）

crashlog 同一次加载的完整顺序（`sed -n '13405,13452p'`，行号按原文件）：

```
13409  Assets/Resources/DaBao/Maps/OPS20_N.png ... 不存在 ...
13411  加载Resource预制物UGUIPrefabs/Deployment/DeploymentSpot
13413  <color=#19D7D7>stcBuildingList文件流加载完成</color>
13415  加载Resource预制物UGUIPrefabs/Deployment/DeploymentBuilding
13417  加载热更资源包名 ...spritesdeploymentbuilding.ab...
13419  加载Resource预制物UGUIPrefabs/Deployment/DeploymentBuildingInformationPanel
13421  NullReferenceException: Object reference not set to an instance of an object.
13422  DeploymentBuildingController.CheckAnim (System.Boolean playanim, System.Int32 activeid)
13423  DeploymentBuildingController.CheckCodePercent (System.Boolean playanim)
13424  DeploymentBuildingController.CheckDefender (System.Boolean playcameramove)
13425  DeploymentBuildingController.Init (System.Boolean playanim)
13426  DeploymentSpotController.CheckBuild ()
13427  DeploymentBackgroundController.CreateSpots ()
13428  DeploymentBackgroundController.CreateMap ()
13429  DeploymentBackgroundController.OnLevelLoaded ()
```

之后：

```
13470-13476  实例化MissionPanelTitle  ×4
13478        触发TriggerOnLevelWasLoaded
13480        教程检测
13482        NullReferenceException
13483       BattleMemberController.OnDestroy ()
13484       Extensions.DestroyChildren (...)
13485       DeploymentBackgroundController.HideMap (Boolean clearteam)
```

判定：**NRE 实锤在 `CheckAnim`，栈上 `CreateSpots/CreateMap` 被中断** → 地图/点位没有建完 → 黑屏，只剩终止作战；退出时 `HideMap` 又因 `BattleMemberController` 已空而 NRE。**[已复现]**。

但 `CheckAnim` 内部到底哪个 `this.xxx` 为空、它是否直接读 `building_info`，**未确认**：

- `DeploymentBuildingController::CheckAnim` 在 `symmap.tsv` 是 VA `0x23f26b8`（`port/out/symmap.tsv:65993`），但磁盘 SO 该处字节不是可解码 ARM64（capstone 0 条指令），无法静态确认；
- 服务端在 `handlers.py:18480-18497` 的注释里写了“BuildingAction ctor 按 building id 查 stcBuildingList，给不出合法 id 就 `未找到BuildInfo0` → NRE”，但这是历史实机结论，不是本 ask 内重新反汇编/运行时 dump；
- 本轮没有 adb/运行时内存 dump（工作流约束：只读、无出网、不抢占 adb）。

因此本环的准确表述：**`building_info={}` 与 `spot_trans_buiding` 缺失是事实；`CheckAnim` NRE 是事实；两者之间的“空 action → 哪个具体字段 null”未证明。** 等级：**[部分]**。

---

## 4. Q3：`special_type=9` 剧情点为什么卡 `MissionPanelTitle`/转圈；`Mission/eventDraw` 该怎么回

### 4.1 已证实的输入/数据

- `5016` row 11913：

  ```
  id=11913 campaign=-75 special_type=9 map_res_name=Chapter1_Y
  mission_group_id=40 draw_event_s_id=0 draw_code=(空) type=3
  ```

- `5002` 对 mission 11913：**0 个 spot**（`len(rows)=0`）。
- `mission_combination_info()` 本地调用（未发网络）：

  ```
  11913 -> {"useMapSpecialType":true,"specialType":9,...}
  11889 -> {"useMapSpecialType":true,"specialType":0,...,"useWinType":true,"win_type":"1188601",...}
  11988 -> {"useMapSpecialType":true,"specialType":1,...}
  ```

  说明服务端没有把 9 归一到 0/1，原样下发。

- requests.log 实际序列（同一屏同一段）：

  ```
  176463 POST Mission/eventDraw  req='{"mission_group_id":[]}' resp=85B
  176466 POST Mission/combinationInfo req='{"mission_id":11889}' resp=489B
  176488 POST Mission/combinationInfo req='{"mission_id":11913}' resp=477B
  176491 POST Mission/startMission req='{"mission_id":11913,"spots":[],"squad_spots":[],"ally_id":1793096769}' resp=281B
  176493 POST Mission/eventDraw  req='{"mission_group_id":[]}' resp=85B
  ```

  11889 是 OPS20 的白天图；11913 是 special_type=9 的剧情点。11913 的 `startMission` 仍然给了 281B 的“正常”响应（不是错误包），客户端随后继续发 `eventDraw`。

- crashlog 尾部：

  ```
  13470 实例化MissionPanelTitle
  13472 实例化MissionPanelTitle
  13474 实例化MissionPanelTitle
  13476 实例化MissionPanelTitle
  ```

  `docs/shots_r10/_final_specialops_logcat.txt:269` 显示 `MissionPanelTitle` 的调用者是 `OPSPanelMissionHolder:ShowLable()`；同文件 `:437` 是 `Enqueue:Mission/eventDraw`，`:507` 是客户端收到的 `{"draw_info": []}`。也就是说：`MissionPanelTitle` 在 OPS 面板正常打开时就会实例化，**不是** `special_type=9` 专属；把 13470 的 4 次直接归因给 11913 是不严谨的。

### 4.2 能解释“反复实例化/转圈”的机制

`tools/_cdn_lua/OPSPanelMissionHolder.lua.lua`：

```lua
33 local RefreshUI = function(self)
34     if CS.OPSPanelBackGround.currentContainerId == self.containerId and self.CanShow then
35         if self.groupInfo ~= nil then
36             self.gameObject:SetActive(true);
...
43     self:RefreshUI();
44 end
```

- 只要 `groupInfo == nil`，`RefreshUI` 就自我递归，`ShowLable` 每次都会重新实例化 `MissionPanelTitle`；日志里的重复实例化与这个循环同形。
- `groupInfo` 由谁填充：本 ask 未找到直接证据。可能是 `MissionPanelTitle` prefab 加载完成回调，也可能是 `Mission/eventDraw`/`Mission/drawEvent` 的数据；`OPSPanelMissionHolder` 的 Lua 只读 `self.groupInfo`，没有赋值。

判定：**“`groupInfo` 为空 → RefreshUI 自递归 → 反复实例化/转圈”是合理且与日志/ Lua 一致的机制 [部分]；但“`special_type=9`/`eventDraw` 的空 `draw_info` 就是 `groupInfo` 为空的原因”未确认。**

### 4.3 `Mission/eventDraw` 应该怎么回

现状（`server/handlers.py:11322-11330`）：

```python
@handler("Mission/eventDraw")
def mission_event_draw(uid, req):
    ...
    return {"draw_info": []}
```

`Mission/drawEvent` 是另一个端点（`handlers.py:11314-11319`），文档注释里已确认它是 `RequestNormalEventDraw`，响应根是数组，项键为 `draw_event_id/draw_num/draw_endtime`。`Mission/eventDraw` 的客户端处理类按语义对应 `RequestDrawEvent::SuccessJsonHandleData`（`port/out/symmap.tsv:109472`，VA `0x2b0dccc`，size `0x173c`）；**端点→类的直接映射本轮没有在客户端字符串里找到**，这是按端点名/请求体做的推断。

metadata 字符串（`port/out/metadata.final.dat` offset 1052800 附近）连续出现：

```
mission_group_id | draw_info | draw_num | draw_endtime | draw_event_id |
mission_group_today_reset_num | tomorrow_unix
```

**本 ask 内用 `python tools/keyscan.py 95059` 复核了方法 0x2b0dccc 的字面量数据流**（该工具按 `adrp` 页 + `ldr` 槽跟踪寄存器，只对 `JsonData::get_Item` 打印键名）。输出关键行：

```
0x02b0dd80  bl JsonData/get_Item?  ; KEY 'draw_info'
0x02b0de8c  bl JsonData/get_Item?  ; KEY 'draw_num'
0x02b0dee0  bl JsonData/get_Item?  ; KEY 'draw_endtime'
0x02b0df5c  bl JsonData/get_Item?  ; KEY 'draw_event_id'
0x02b0dfec  bl JsonData/get_Item?  ; KEY 'mission_group_today_reset_num'
0x02b0e0f0  bl JsonData/get_Item?  ; KEY 'mission_group_id'
0x02b0e144  bl JsonData/get_Item?  ; KEY 'num'
0x02b0e284  bl JsonData/get_Item?  ; KEY 'tomorrow_unix'
0x02b0e558  bl JsonData/get_Item?  ; KEY 'after_days'
0x02b0e6ec  bl JsonData/get_Item?  ; KEY 'item_limit_with_user'
0x02b0e800  bl JsonData/get_Item?  ; KEY 'item_id'
0x02b0e880  bl JsonData/get_Item?  ; KEY 'daily_get'
0x02b0e8ec  bl JsonData/get_Item?  ; KEY 'quota'
0x02b0e948  bl JsonData/get_Item?  ; KEY 'event_get'
0x02b0e99c  bl JsonData/get_Item?  ; KEY 'daily_clear_time'
0x02b0ebb8  bl JsonData/get_Item?  ; KEY 'mission_entrance'
0x02b0ed24  bl JsonData/get_Item?  ; KEY 'mission_entrance_package_id'
```

因此**不丢数据的形状**是根级四键，`draw_info` 元素只放 `draw_event_id/draw_num/draw_endtime`：

```json
{
  "draw_info": [
    { "draw_event_id": 0, "draw_num": 0, "draw_endtime": 0 }
  ],
  "mission_group_today_reset_num": [
    { "mission_group_id": 40, "num": 0 }
  ],
  "tomorrow_unix": 0,
  "after_days": 0
}
```

- 所有键都有 `Contains` 保护：现有 `{"draw_info":[]}` 不会崩（logcat 已证）；但它是“能跑”而不是“数据完整”，会丢 `mission_group_today_reset_num` 等重置计数。
- `draw_info` 必须是数组（根 `Contains('draw_info')`，0x2b0dd80；元素循环只读 `draw_num/draw_endtime/draw_event_id`）。
- `mission_group_today_reset_num` 是**根级数组**，元素读 `mission_group_id/num`（0x2b0dfec/0x2b0e0f0/0x2b0e144）；`mission_group_id` **不是** `draw_info` 元素字段。把它塞进 `draw_info` 会丢重置计数。
- `tomorrow_unix` / `after_days` 是**根级 int**（0x2b0e284 / 0x2b0e558）。
- `item_limit_with_user`（元素 `item_id/daily_get/quota/event_get/daily_clear_time`）以及 `mission_entrance/mission_entrance_package_id/content/next_k` 也由同一方法解析；它们都有 `Contains` 保护，缺键不会崩，但“只解析 4 个键”是错误陈述。最小 payload 可以不带这些键。
- `mission_group_id` 从 `5016.mission_group_id` 取（11913/11889 都是 40；11988 是 44）。
- `special_type=9` 的剧情点：`draw_info` 可以为空（客户端接受 `{"draw_info":[]}`，logcat `_final_specialops_logcat.txt:507`），但 `mission_group_today_reset_num` 至少应按当前 campaign 的 group 给一行（`num` 可为 0），否则重置计数缺失。
- 端点→`RequestDrawEvent` 类仍是按语义推断（未在客户端字符串中直接找到映射）；方法 0x2b0dccc 的键名/嵌套已由 keyscan 复核，**等级：键名/嵌套 [已复现]；端点映射 [部分]**。

### 4.4 对 `special_type=9` 的服务端处理建议（本轮只记录，不改代码）

- 不要让 9 走“正常地图部署”的 `startMission` 分支：`5002` 0 spot，`building_info/spot_act_info` 为空，客户端没有可建的点位；应把剧情点当作“剧情入口”处理，返回剧情数据/切场景，而不是给一个空地图。
- 若短期无法实现剧情场景，可在 `combinationInfo` 里把 9 临时降级为 0（白天）并只用于展示，**但会丢失剧情语义**，必须由 `GF_DAILY` 类似的开关控制；这不是资产修复，属于服务端契约问题。
- `Mission/eventDraw` 是 OPS 面板打开就会调的端点（logcat `_final_specialops_logcat.txt:437`），不是 11913 专属；先按 §4.3 把根级 `draw_info`（可为空数组）和 `mission_group_today_reset_num` 填对，是成本最低的验证点。

---

## 5. Q4：`avgpicprefabsgunfi` / `avgpicprefabsgungo` 的 Sprite PPtr 与清单 hasCodes

### 5.1 包与清单

| 包 | Android 文件 | 大小 | 清单位置 | 资产行 | hasCodes |
|---|---|---|---:|---|---|
| `avgpicprefabs_gunfi` | `7rlql8ON…avgpicprefabsgunfi.ab` | 3,963 | `Add` | `Assets/Resources/DaBao/AVGPicPrefabs/Fixguide.prefab`（581968）、`Fixguide2.prefab`（581969） | 两条都 `[]` |
| `avgpicprefabs_gungo` | `vfRAAILC…avgpicprefabsgungo.ab` | 3,752 | `Add` | `Assets/Resources/DaBao/AVGPicPrefabs/Golyat.prefab`（583703） | `[]` |

`hasCodes` 的语义（项目内已有工具注释，`tools/fix_spine_hascodes.py:4-6`）：

> 客户端 ResData 资产行的 `hasCodes` = 跨包依赖资产码，客户端用它**预加载依赖包**。

字段结构见 `tools/trim_manifest.py:183`（`packing: bool` + `hasCodes: list<int>`）。

### 5.2 PPtr 实读（关键结论：不是跨包 PPtr）

`gunfi`（UnityPy `read_typetree`）：

```
GameObject Fixguide   pid=-7736979240253006879
GameObject Fixguide2  pid=-6399048514567375961
MonoBehaviour(Image) pid=3898650296923372487  m_Sprite={"m_FileID":0,"m_PathID":0}
MonoBehaviour(Image) pid=3783405674340512933  m_Sprite={"m_FileID":0,"m_PathID":0}
MonoBehaviour(custom) pid=-7987253327803601119
  pic=[{FileID:0,PathID:0}]
  picAlpha=[{FileID:0,PathID:0}]
  orderScale=[{"picname":"pic_APC556","scale":1.7,...},
              {"picname":"pic_APC556_D",...},{"picname":"pic_APC556_1",...},
              {"picname":"pic_APC556_2",...},{"picname":"pic_APC556_3",...},
              {"picname":"pic_APC556_4",...}]
  imageName=""
```

`gungo`：

```
GameObject Golyat pid=3542726594388815353
MonoBehaviour(Image) pid=-8790485148547374648  m_Sprite={"m_FileID":0,"m_PathID":0}
MonoBehaviour(custom) pid=-2204957232923703118
  pic=[]  picAlpha=[]  orderScale=[]  imageName=""
```

两个包的 `externals` 都是 `[]`。

**结论：prefab 的 `m_Sprite` 不指向任何包/PathID，它是序列化时就写死的 0/0。**PLAN_9 里“prefab 的 Sprite PPtr 解析为 null”这句话字面成立，但原因不是“跨包依赖没被加载”，而是 prefab 本来就不存 Sprite；真正图片名来自 `orderScale[].picname`（gunfi）或运行时 `imageName`（两者都可能由剧情脚本设置）。所以“补目标包的 hasCodes 让 PPtr 解析出来”不是准确描述；正确修法是**让运行时能按名字加载到角色 Sprite 包**，hasCodes 只是预加载手段。

### 5.3 真正的 Sprite 资产在哪

`character_apc556.ab`（Base，9 个资产，2,930,991 B）：

```
TEX pic_APC556   pid=-7470142400422161575
TEX pic_APC556_1 pid=1689713974047519864
TEX pic_APC556_2 pid=-6108292342862908043
TEX pic_APC556_3 pid=-5063837947090378116
TEX pic_APC556_4 pid=2836651194330851975
TEX pic_APC556_N pid=-4989991581113372788
SPR pic_APC556   pid=3865084824090677552  -> tex 0/-7470142400422161575
SPR pic_APC556_1 pid=-3169296917512575839  -> tex 0/1689713974047519864
SPR pic_APC556_2 pid=3130661966012567198   -> tex 0/-6108292342862908043
SPR pic_APC556_3 pid=3830965590308746623   -> tex 0/-5063837947090378116
SPR pic_APC556_4 pid=8196437529806954916   -> tex 0/2836651194330851975
SPR pic_APC556_N pid=6750131554321695482   -> tex 0/-4989991581113372788
```

清单 hashCode（`resource` 表 `character_apc556` 行）：

```
415318 pic_APC556_D.png
415320 pic_APC556_1.png
415322 pic_APC556.png
415324 pic_APC556_4.png
415326 pic_APC556_2.png
415328 pic_APC556_3.png
445218 pic_APC556_N.jpg
```

同包已有 `APC556_big.prefab` 行 `hasCodes=[415318,415322]`、`APC556_small.prefab` 行 `hasCodes=[445218]`，可作为模板。

`character_golyat.ab`（Base，4 个资产，171,255 B）：

```
SPR pic_Golyat_LL pid=-6993348476874883820 -> tex 0/-6412901050864980232
SPR pic_Golyat_SS pid=-1380700943918926185 -> tex 0/-8781665255673444974
```

清单 hashCode：

```
447126 pic_Golyat_LL.png
447128 pic_Golyat_SS.png
```

同包 `Golyat_big.prefab` 行 `hasCodes=[447126]`、`Golyat_small.prefab` 行 `hasCodes=[447128]`。

### 5.4 修复方案（精确到字段）

方案 A（推荐，改动最小、与官方 `hasCodes` 机制一致）：

- `avgpicprefabs_gunfi` 的 `Fixguide.prefab`（581968）与 `Fixguide2.prefab`（581969）：
  `hasCodes = [415318,415320,415322,415324,415326,415328]`
  （`orderScale` 的 6 个名字全给；若只想最小预加载，至少 `[415318,415322]`，与 `APC556_big.prefab` 同口径）。
- `avgpicprefabs_gungo` 的 `Golyat.prefab`（583703）：
  `hasCodes = [447126,447128]`
  （`pic_Golyat_LL` 是主立绘；`SS` 是缩略图，按需给）。
- 同时把 `sizeOriginal/sizeCompress/fileHash/fileHashs` 改为改后 bundle 的真实值；`resname/hashString/pathKey/hashCode` 不动。
- `avgpicprefabs_*` 两个 bundle 本身已由清单下发；改动只是给 prefab 行加 hasCodes，不新增包。

方案 B（不改 prefab 的 hasCodes）：把 `character_apc556`/`character_golyat` 的 Sprite/Texture 资产合并进 `avgpicprefabs_*`，并改 prefab 的 `m_Sprite` PPtr 指向新 Sprite；包体变大，且会破坏“AVG 图按名字加载”的现有逻辑，不优先。

注意：`gungo` 的 `imageName` 为空、`orderScale` 为空，说明“Golyat 立绘用哪张”可能由剧情脚本/AVG 数据指定；资产侧只能保证 `pic_Golyat_LL/SS` 可被预加载。`-48-Fixguide`、`8_1/8_2 Golyat` 的 AVG 脚本本轮没有读（不在给定工具清单里），**剧情参数是否为空未确认**。

---

## 6. Q5：`resourceiconops` 的 `Pics/Title/missionselect_*` 别名、`active_*logo`、2024/2025 OPS 左背景预加载

### 6.1 `resource_icon_ops` 实际内容

- Android 文件名：`124ca3fbfd772c4ab48df4dbbd09805eresourceiconops.ab`，68,180,403 B。
- 清单 bundle：`resource_icon_ops`，`Base`，471 个 asset 行。
- UnityPy 实读：`939` 个对象（`Texture2D 469 / Sprite 469 / AssetBundle 1`），`942` 个 container 条目。
- `Pics/Title/` 容器只有 2 条：

  ```
  assets/resources/dabao/pics/title/missionselect_202602activity.png
  assets/resources/dabao/pics/title/missionselect_202602activity_base.png
  ```

  这两条是 report 8 加过的（`WORKFLOW_FIX_REPORT_8.md:247`）。
- 同一批图标在 `Pics/Icons/OPS/` 下有 126 条容器。也就是说：**图标本体在 `Icons/OPS`，`Title` 只补了 202602 一个活动。**

### 6.2 缺哪些 `Pics/Title/missionselect_*` 别名（表 E）

按 `5233` 第 23–63 行 `bg_code` 以 `missionselect_` 开头的行，逐个比对 `resource_icon_ops` 的 `Pics/Title/<bg_code>.png`：

| 5233.id | bg_code | 现有图标 pathKey（Pics/Icons/OPS/…） | 图标 hashCode | 图标 Sprite PathID | 图标 Texture PathID | Title 别名 |
|---:|---|---|---:|---:|---:|---|
| 29 | missionselect_Sing_RE | missionselect_Sing_RE.png | 571646 | 3528741610638863403 | 1620629448216165318 | 缺 |
| 32 | missionselect_ContinuumTurbulenceRemake | missionselect_ContinuumTurbulenceRemake.png | 571544 | -4140388311925556998 | -3758638879728504511 | 缺 |
| 33 | missionselect_PolarizedLight_RE | missionselect_PolarizedLight_RE.png | 571628 | 5258944881251884207 | -3214682851979798392 | 缺 |
| 35 | missionselect_Reversible_RE | missionselect_Reversible_RE.png | 571638 | -7820981387627756342 | -8090890955429214491 | 缺 |
| 36 | missionselect_Labyrinthine Defense_RE | `missionselect_Labyrinthine Defense_RE.png`（文件名含空格） | 571602 | 6479484707674795778 | -544482745022321878 | 缺 |
| 40 | missionselect_DualRandomness_RE | missionselect_DualRandomness_RE.png | 571566 | 8137120954919478982 | 7494319370921737017 | 缺 |
| 41 | missionselect_MirrorStage_RE | missionselect_MirrorStage_RE.png | 571612 | 9003184466813230333 | -1040193514394791408 | 缺 |
| 42 | missionselect_PoincareRecurrenceRemake | missionselect_PoincareRecurrenceRemake.png | 571618 | 790109318560403987 | -3782489205085825338 | 缺 |
| 43 | missionselect_FixedPoint_RE | missionselect_FixedPoint_RE.png | 571574 | -1052296977835571064 | 6108840560579833449 | 缺 |
| 46 | missionselect_2022SummerExt | missionselect_2022SummerExt.png | 571470 | -715877846913143613 | -2497826785438472124 | 缺 |
| 49 | missionselect_SlowshockExt | missionselect_SlowshockExt.png | 571652 | 6223216967822130143 | 287903642211426058 | 缺 |
| 57 | missionselect_202412activityExt | missionselect_202412activityExt.png | 580676 | -2685946347058782071 | 3966332338636674001 | 缺 |
| 61 | missionselect_202509rabbit | missionselect_202509rabbit.png | 580684 | -6296027481119372440 | -842859230560995899 | 缺 |
| 63 | missionselect_202602activity | missionselect_202602activity.png | 580686 | 见现有 Title 条目 | — | 已有（report 8） |

结论：**14 个活动标题里 13 个缺 `Pics/Title/*` 别名**；`202602activity` 已有。PC 的 `resourceiconops.ab` 里 `Title` 路径是 **0 条**，所以这 13 条也不能从 PC 直接补，只能从同包的 `Icons/OPS` Sprite 复制/别名。

### 6.3 `active_*logo`

- 23 个 `active_*` 行（第 23–63 行）的 `scene_name` logo 全部存在于 `resource_title`（Base，101 个 Sprite，202 个 container）：

  ```
  PoincareRecurrencelogo        577110
  active_WhiteDay2020logo       577044
  Halloween2020logo             577104
  active_WhiteDay2022logo       577048
  active_2023Rougelogo          576960
  FixedPointlogo                577102
  Bikini_2022logo               577054
  active_eclipseslogo           577006
  active_2022Summerlogo         576952
  active_202307logo             576956
  active_2023selogo             576964
  active_Slowshocklogo          577040
  active_202404logo             576968
  active_202406logo             576972
  active_202407logo             576976
  active_202408logo             576980
  active_202410logo             576984
  active_Xmas2021logo           577052
  active_202412logo             580422
  active_202505logo             580424
  active_202507logo             580426
  active_202509logo             580428
  active_202602logo             580430
  ```

  以及同 `active_<year>` 的标题背景图（如 `active_202410.png` 576982、`active_202507.png` 580425）也在 `resource_title`。
- `resource_icon_ops` 里 `active_` 路径 0 条、`logo` 路径 0 条。**如果 OPS 面板只从 `resource_icon_ops` 取 logo，那么 23 个都缺；但 requests.log 显示客户端确实拉过 `resourcetitle.ab`（88424/149320）**，所以更可能是“资源在 `resource_title`，但面板预加载/查找路径不对”，不是资源不存在。
- 本轮没有找到 `OPSPanelMissionHolder`/`OPSPanelController` 直接读 `Pics/Title/<scene_name>` 的 Lua/反汇编证据；`_final_specialops_logcat.txt` 只显示 OPS 面板加载 `resourceactivitymap`、`spritesnospritepackeractivityops19w`、`spritesnospritepackeractivityops`，没有 `resource_title`/`resourceiconops` 的加载行。**具体走哪个包未确认**。
- 结论：`active_*logo` 资产本身齐全，不是“缺资产”；若实机白框是 logo，那是预加载/查找路径问题，修法是给 OPS 面板入口补 `resource_title` 预加载或在 `resource_icon_ops` 加 23 条 `Pics/Title/<name>.png` 别名（目标 PPtr 见 §6.3 的 Sprite PathID 表，本文件不重复列 23 行，按需从 `resource_title` 取）。

### 6.4 202410 / 202412 / 202507 的 OPS 左背景 sprite 包预加载

三个包都是 `sprites_nospritepacker_activityops_<year>`，包内是 `Sprite + Texture2D` 成对（20/24/20 个），不是缺 Sprite 的包。

反向 `hasCodes` 扫描（遍历 `ResConfigLocal` 全部 bundle 的 `assetAllRes`，看哪些行的 hasCodes 命中该包资产码）：

| 包 | 资产数 | 被哪些清单行 hasCodes 引用 | requests.log 是否实际拉取 |
|---|---:|---|---|
| `sprites_nospritepacker_activityops_202410` | 20 | `resource_activitymap / 202410Activity_Left.prefab`（182504，18 码）、`202412Activity_Left.prefab`（192260 命中 440104）、`202410Activity_Token.prefab`（180344）、`202412Activity_Token.prefab`（186598）、`ArenaBreakout_Token.prefab`（195100） | 是：85259/85261、146159/146161 |
| `sprites_nospritepacker_activityops_202412` | 24 | `resource_activitymap / 202412Activity_Left.prefab`（192260，20 码全给）、`202412Activity_Difficulty2Btn.prefab`（195802）、`202412Activity_LetterEntrance.prefab`（196454）、`202412Activity_Notice.prefab`（201320）、`202412Activity_Token.prefab`（186598）、`resource_worldcollide / 202412Activity_ShowItem.prefab`（198328） | 是：85264/85265、146158/146160 |
| `sprites_nospritepacker_activityops_202507` | 20 | **0 行**（全清单无任何 hasCodes 命中） | **否：requests.log 零次请求** |
| `sprites_nospritepacker_activityops_202505` | 29 | **0 行** | 否（零次请求） |
| `sprites_nospritepacker_activityops_202509` | 16 | **0 行** | 否（零次请求） |

所以 Q5 的准确结论：

- **202410/202412 的预加载是好的**（`202410Activity_Left.prefab` / `202412Activity_Left.prefab` 的 hasCodes 覆盖了对应 sprite 包；客户端也实际拉取并 200）。
- **202507 才是缺预加载的那个**：`202507Activity_Left.prefab`（hash 580097）的 `hasCodes=[]`，且全清单没有其他行引用这 20 个码；requests.log 里 `spritesnospritepackeractivityops202507` 出现 0 次。
- 202505/202509 同样 `hasCodes=[]`、0 次请求，属于同类问题，虽然问题单只点了 202507。

202507 需要补的 20 个码（`sprites_nospritepacker_activityops_202507`，Add，2,542,953 B）：

```
583795 A.png            583797 B.png            583799 bar.png
583801 blackDrop.png    583803 blackHole.png    583805 BlackHole2.png
583807 C.png            583809 D.png            583811 info.png
583813 logolight.png    583815 Pair.png         583817 Virtual.png
583819 whiteDrop.png    583821 whiteHole.png    583823 whiteRing.png
583825 偏振光.png        583827 卷积核.png        583829 有序紊乱.png
583831 镜像论.png        583833 静风点.png
```

`202507Activity_Left.prefab` 的 52 个 Image `m_Sprite` 都是外部 PPtr（FileID 30/7/25 等），其中：
- FileID 30 的 16 个名字（`Img_LogoLight`、`Img_WhiteRing`、`Img_WhiteHole`、`BlackHole2`、`Img_BlackHole`、`Img_BlackDrop`、`Img_WhiteDrop`、`Img_WordA..D`、`Img_WordENA/B`、`Img_Deco1..3`）对应上面 20 个码；
- FileID 7 的 `Image_BG` 与 FileID 25 的 `RightCross/crossLeft1/2` 还需各自来源包的码（本轮没有反查到具体 bundle；`Image_BG` 可能是 `202507Activity_Background/PanelBackground`，`RightCross` 可能是通用 `spritesnospritepackeractivityops`）。**这一项未确认**。

---

## 7. Q6：地图包 PC vs Android 的对象 / PPtr 对照

### 7.1 总量

| 项 | PC `Res/Pc` | Android `android3060` |
|---|---:|---:|
| `*assetmap*.ab` 包数 | 140 | 140 |
| 有 Sprite 的包 | 80 | 80 |
| 无 Sprite 的包 | 60 | 60 |
| 有 `_N` 纹理的包 | 0 | 0 |
| 有 `_Y` 纹理的包 | 140 | 140 |
| 有 `_S` 纹理的包 | 10 | 10 |

逐包比较 `(AssetBundle.m_Name, [(Texture2D 名, 宽, 高, TextureFormat)], [(Sprite 名, Sprite→texture PPtr.FileID/PathID)])`：

```
A 140 P 140
identical object/name/PPtr: 140 differing: 0
PC has Sprite, Android missing: (空)
```

即 **PC 与 Android 的地图包对象结构完全同构**；PC 没有多出任何一个 Sprite，也没有 `_N`。PC 与 Android 的纹理二进制大小有差异（例：OPS20 PC 472,264 B vs Android 472,764 B），但 `m_Name/宽/高/TextureFormat` 相同，差异在纹理压缩/文件头，不影响“有没有 Sprite”的结论。

### 7.2 有 Sprite 的 80 个包（补集）

```
assetmapbloodnetwork, assetmapchapter0, assetmapchapter1, assetmapchapter10,
assetmapchapter11, assetmapchapter2..8, assetmapmoni1, assetmapmoni2,
assetmapops1..19, assetmapops2, assetmapops205..208, assetmapops21..24,
assetmapops26..28, assetmapops3, assetmapops30, assetmapops306..309,
assetmapops31, assetmapops315, assetmapops35, assetmapops4,
assetmapops42..49, assetmapops5, assetmapops51, assetmapops52,
assetmapops55, assetmapops56, assetmapops6, assetmapops62..69,
assetmapops7, assetmapops71, assetmapops72, assetmapops8,
assetmapops83, assetmapops84, assetmapops86..89, assetmapops9
```

（完整列表以扫描输出为准；上面是去重后的包名简写，实际 80 条。）

### 7.3 无 Sprite 的 60 个包（完整）

```
assetmapchapter12, assetmapops100, assetmapops101, assetmapops102, assetmapops103,
assetmapops104, assetmapops110, assetmapops20, assetmapops25, assetmapops301,
assetmapops302, assetmapops303, assetmapops304, assetmapops305, assetmapops310,
assetmapops311, assetmapops312, assetmapops313, assetmapops314, assetmapops316,
assetmapops317, assetmapops32, assetmapops33, assetmapops34, assetmapops36,
assetmapops37, assetmapops38, assetmapops39, assetmapops40, assetmapops41,
assetmapops50, assetmapops53, assetmapops54, assetmapops57, assetmapops58,
assetmapops59, assetmapops60, assetmapops61, assetmapops70, assetmapops73,
assetmapops74, assetmapops75, assetmapops76, assetmapops77, assetmapops78,
assetmapops79, assetmapops80, assetmapops81, assetmapops82, assetmapops85,
assetmapops90, assetmapops91, assetmapops92, assetmapops93, assetmapops94,
assetmapops95, assetmapops96, assetmapops97, assetmapops98, assetmapops99
```

### 7.4 能不能从 PC 补？

**不能。** 逐包比较 140/140 一致，PC 同样没有这 60 个包的 Sprite，也没有任何 `_N` 纹理。可复用的只有 `_Y` Texture2D 本体（PC/Android 都有，且格式相同）；要在 Android 包内**新建 Sprite 对象**并把它挂到 container/preload table，不能靠“从 PC 拷一个带 Sprite 的包”。

另外，地图包内没有 Shader/Material 对象（只有 Texture2D/Sprite/AssetBundle），PLAN_9 §4.1 的“shader 统一 platform 5”对地图包不适用；shader platform 问题在 `asset_shader`/材质包里，不在本 140 个地图包。

---

## 8. Q7：资产修复精确清单

### 8.1 地图包：补 Sprite + `_N` 别名（39 个活动用包，表 G）

对每个包执行同一套对象级改动（官方双条目形态，见 §3.2 OPS1 模板）：

1. 新建 `Sprite`：
   - `m_Name` = 现有 Texture2D 名（如 `OPS20_Y`）；
   - `m_Rect = m_RD.textureRect = (0,0,texW,texH)`；
   - `m_PixelsToUnits = 100`（2048 图）/`50`（1024 `_S` 图，如 `OPS21_S`）；
   - `m_RD.texture = {m_FileID:0, m_PathID:<Texture PathID>}`；
   - `m_RD.settingsRaw = 0x40`，`m_RD.uvTransform = (pixelsToUnits, texW/2, pixelsToUnits, texH/2)`；
   - `m_RenderDataKey` 按官方各图不同，不能照抄 OPS1；可用名称/尺寸派生一个唯一值，或从同尺寸官方 Sprite 复制后改 `m_RenderDataKey`。
2. 更新 `AssetBundle.m_PreloadTable`：追加 Sprite PPtr；如 OPS1 是 2 条（Texture + Sprite）。
3. `AssetBundle.m_Container`：
   - 保留原 `assets/resources/dabao/maps/<name>_y.png` → Texture2D 条目；
   - 追加同路径 → Sprite 条目；
   - 两条 `preloadIndex=0, preloadSize=2`（官方 OPS1 形态）。
4. 可选 `_N` 别名：追加 `assets/resources/dabao/maps/<name>_n.png` → 同一 Sprite（与 `_Y` 共用 preload 范围），用于消除 `OPS20_N` 这类 miss。**官方 140 个包没有一个 `_N`，所以这一步是防御性修复，不是“还原官方结构”；是否需要做，要先用实机确认客户端是否在 `_N` miss 后回退 `_Y`。**
5. 清单：
   - `assetBundleName`、`resname`、`hashString`、`assetAllRes[].pathKey/resName/hashCode/hasCodes` 全部保持不变（pathKey 仍是 `Assets/Resources/DaBao/Maps/<Name>_Y.png`，hasCode 仍是原 texture 码）；
   - 只更新 `sizeOriginal`、`sizeCompress`、`fileHash`/`fileHashs`（大写、短横线分隔）；
   - 不需要给 map 的 asset 行加 hasCodes（Sprite 是包内对象）。
6. 校验：重跑 `python tools/verify_manifest_full.py`、`python tools/manifest_diff.py`；再用 UnityPy 逐包确认 `m_PreloadTable` 两条、container 两条、Sprite→Texture PPtr 指向正确。

表 G（39 个被第 23–63 行活动引用的无 Sprite 包；`resName` 是清单里的完整 resname，`hash` 是 asset hashCode，`size`/`fileHash` 是改前值）：

| 包 | 清单 bundle | 层 | Texture（name, PathID, fmt） | manifest pathKey | hashCode | resName | 改前 size | 改前 fileHash |
|---|---|---|---|---:|---|---:|---|---:|---|
| assetmapops101.ab | asset_mapops101 | Base | OPS101_Y, -8618249322725107900, fmt3 | Assets/Resources/DaBao/Maps/OPS101_Y.png | 535280 | lt8jcwnKF3qd4UA6KhN0sFmqX21svnAw7ruh2vXfeosgEI6EI2J1NefHdcig0jassetmapops101 | 5526790 | 76-4D-2B-62-18-6F-F8-D4-39-C6-A9-34-C6-C8-A0-3E-8B-77-66-17 |
| assetmapops102.ab | asset_mapops102 | Base | OPS102_Y, 2431612305937196881, fmt10 | Assets/Resources/DaBao/Maps/OPS102_Y.png | 535282 | QFEfJZawV9j3582b56Mg43WbhoRONAXzK1xgJNcBcBjgUpmzXzdMtEdW69RYVqxassetmapops102 | 1686169 | DE-B3-A0-03-DB-D2-68-9A-98-1E-26-41-22-AB-92-71-42-8D-E1-C0 |
| assetmapops103.ab | asset_mapops103 | Base | OPS103_Y, 2542194334972145279, fmt10 | Assets/Resources/DaBao/Maps/OPS103_Y.png | 535284 | MTGUdqGmfwjLU1ODQCCZJFGzJRkYnRzW9LNP4kPmry7K5qDHMEuDS8S872dNVMassetmapops103 | 1865142 | C6-9D-EF-71-59-7D-AA-0F-2A-F8-21-9B-1B-CE-83-A0-CF-17-5E-67 |
| assetmapops20.ab | asset_mapops20 | Base | OPS20_Y, -1447640753097441653, fmt10 | Assets/Resources/DaBao/Maps/OPS20_Y.png | 535320 | ccHdWpOuOZBM5B17jKwT6sCmGVk82E2NUr66Hjt15IKU4ArWkP8Uhkft2LlfEPassetmapops20 | 472764 | DE-CE-61-46-CD-68-9E-AA-29-91-66-23-ED-09-B4-C9-95-4B-D9-C2 |
| assetmapops301.ab | asset_mapops301 | Base | OPS301_Y, -7769596271179505399, fmt10 | Assets/Resources/DaBao/Maps/OPS301_Y.png | 535346 | IzXmdx7KL3DK7ulunrztPgjOjV0MPwDfcUqas2z7UbZFty1voJb8TpcGzni4tivassetmapops301 | 1637987 | 8A-98-BC-C6-C4-BF-BA-0C-33-57-E0-BE-10-2F-63-1C-60-F8-84-BD |
| assetmapops302.ab | asset_mapops302 | Base | OPS302_Y, 3235308788044449003, fmt10 | Assets/Resources/DaBao/Maps/OPS302_Y.png | 535348 | ZbnYiYWBeaNBRf3ZFQOcepBIwrAztvgq3L8tuzCgJgzkfvOykUPPO96f0Lpassetmapops302 | 1712207 | 56-01-46-98-BD-07-B9-6C-29-66-47-B5-A2-A4-93-56-8A-7B-0B-7C |
| assetmapops303.ab | asset_mapops303 | Base | OPS303_Y, -5090992128183073711, fmt10 | Assets/Resources/DaBao/Maps/OPS303_Y.png | 535350 | VmPjOGkjmcqQ73FtqkPBZxcZ7uoijwVcYfxtCWgji9ZPX4WkeCnEu7F6KZXMFKEDassetmapops303 | 1651395 | 6F-01-01-72-2A-F7-47-3B-34-C5-DE-84-22-65-D9-26-40-03-68-D0 |
| assetmapops304.ab | asset_mapops304 | Base | OPS304_Y, 5445683553318414326, fmt10 | Assets/Resources/DaBao/Maps/OPS304_Y.png | 535352 | WQ25yk6GOs7GdqQdIcIy9vwtrfxeMOqW6ILkwd9ppjZPfYbEGJZHOUXbaI5YYaEassetmapops304 | 1748698 | DE-93-53-A5-9B-8A-DD-D8-9D-25-12-75-4A-AF-37-67-02-B1-CD-F1 |
| assetmapops305.ab | asset_mapops305 | Base | OPS305_Y, -1489159447890965457, fmt10 | Assets/Resources/DaBao/Maps/OPS305_Y.png | 535354 | J0IZXcjky82GObWzGUL60UbcvnnVja6XwzqDx8uvlWKp7boP6QbzV9TMfxyzW7assetmapops305 | 662048 | 27-CD-21-1D-C6-33-E8-8C-AE-86-BD-85-FC-07-A1-70-72-66-D6-60 |
| assetmapops310.ab | asset_mapops310 | Base | OPS310_Y, -5676894594643426243, fmt10 | Assets/Resources/DaBao/Maps/OPS310_Y.png | 535366 | uUij9tODNJ5kcxpmuBd0odL25NaDCjmnaoMI34blfx6ndmcsKqYnqBJlTRyKiIcXassetmapops310 | 1426139 | 90-0D-6E-6E-DF-76-B3-33-36-FC-50-4F-82-F3-D6-8E-92-7D-C7-7D |
| assetmapops311.ab | asset_mapops311 | Base | OPS311_Y, -2928234572042343515, fmt10 | Assets/Resources/DaBao/Maps/OPS311_Y.png | 535368 | YqoEHQeW8WZDGQODI0uwK0tiwTyjkf2KrnjalZ8Fbx7HwP3oPbXGA4pkHgHdViassetmapops311 | 1882324 | C7-2A-7E-24-4D-BF-8B-01-06-A9-9E-77-2B-2B-96-92-BE-5A-DE-C6 |
| assetmapops312.ab | asset_mapops312 | Base | OPS312_Y, 9057777431898635908, fmt10 | Assets/Resources/DaBao/Maps/OPS312_Y.png | 535370 | BInU2ko8E6hwIH4uDYx18ADaozshCZVUXhv7wipepZUFc894dFakYLq8j8Lsassetmapops312 | 1673478 | A4-26-7A-2A-1F-58-80-18-90-0C-76-B8-75-7A-5E-04-A9-6B-55-6B |
| assetmapops313.ab | asset_mapops313 | Base | OPS313_Y, -5975308157330054532, fmt10 | Assets/Resources/DaBao/Maps/OPS313_Y.png | 535372 | BGKNayzPHu5cA1QmwJYxCnkkcMydTCQZxIu8iEloFZn9x2PktkKYlKODtUUassetmapops313 | 1475208 | 47-DB-A3-2D-21-2F-F2-C1-72-BE-B4-5B-08-AD-EC-29-6C-65-AA-D8 |
| assetmapops314.ab | asset_mapops314 | Add | OPS314_Y, 3740677485338833999, fmt10 | Assets/Resources/DaBao/Maps/OPS314_Y.png | 583737 | 1110eab787ca4ce5cfefd6e1e79f0967c000424easset_mapops314 | 1525997 | 31-62-A1-FC-5C-BE-36-FC-34-10-47-16-3B-F5-F6-77-C0-31-95-39 |
| assetmapops316.ab | asset_mapops316 | Add | OPS316_Y, 8085277198663807559, fmt10 | Assets/Resources/DaBao/Maps/OPS316_Y.png | 582476 | c38e1e02a9736f78aef1656896f3cf1169ba6ac0asset_mapops316 | 1156300 | BD-94-3E-76-35-57-14-ED-18-58-F9-41-E2-12-58-7C-C1-8E-D4-DE |
| assetmapops34.ab | asset_mapops34 | Base | OPS34_Y, 4343464656335231325, fmt10 | Assets/Resources/DaBao/Maps/OPS34_Y.png | 535380 | 3opBqcVod6ephpIo3T8jnsv7YhmYcmINWBzYzdAUlOi05YdXje2r15urXgVjSM4assetmapops34 | 607262 | 79-FB-90-FB-1F-6A-55-C8-26-B2-74-B6-32-37-10-BE-4F-FE-7B-CC |
| assetmapops36.ab | asset_mapops36 | Base | OPS36_Y, 8149332922876807062, fmt10 | Assets/Resources/DaBao/Maps/OPS36_Y.png | 535384 | c1iPSwXFgTHBD5TUTst60kGFldKVJNe6Fd2s8ywWYSodis3uQIwGnEcRLE0Ierassetmapops36 | 409510 | CF-76-66-4B-CF-9E-17-8D-97-1A-A9-C8-2C-F6-EF-D6-EF-C9-21-51 |
| assetmapops38.ab | asset_mapops38 | Base | OPS38_Y, -2254671566892916243, fmt10 | Assets/Resources/DaBao/Maps/OPS38_Y.png | 535388 | RM8DM4vGyVGdIuwmcOZmH5KwjfCgO1AeVgJter39ouGWwAt3QdxeeuDopOspoATassetmapops38 | 1793224 | EB-5F-B6-7B-CE-74-40-3D-19-32-C0-3A-15-A3-3A-37-E4-EE-90-3C |
| assetmapops41.ab | asset_mapops41 | Base | OPS41_Y, -4991286060357403829, fmt10 | Assets/Resources/DaBao/Maps/OPS41_Y.png | 535396 | wK8vP3h84kRSkxIswcKQAdGQdTM51TazCm9O6I2a2P45ukWa7meomTIoUxJszucassetmapops41 | 1908582 | 8E-5D-BC-91-B5-47-21-58-60-F4-46-9E-80-A4-E3-7D-D4-96-53-1B |
| assetmapops50.ab | asset_mapops50 | Base | OPS50_Y, -6448580237068614784, fmt10 | Assets/Resources/DaBao/Maps/OPS50_Y.png | 535416 | 696gk58IyEMTyOAyhdFNgdjPqwgosY38VuSkRJntbhFQpApCZ2CJB8u3sPi6CLassetmapops50 | 1387935 | A8-BC-B0-A4-72-08-32-B9-A1-DB-B3-13-2C-AC-38-40-00-FA-D3-C3 |
| assetmapops53.ab | asset_mapops53 | Base | OPS53_Y, 8886997666443041310, fmt10 | Assets/Resources/DaBao/Maps/OPS53_Y.png | 535422 | Z9S70r2Slc1Y1iocdxgPEIzHjfoTZAImyD1liJUdeyyqUzZBNcSH7wKtoDYRWassetmapops53 | 1268698 | D3-49-9E-06-43-8A-16-E9-55-39-CC-0B-7D-DA-46-80-6B-B7-20-F7 |
| assetmapops54.ab | asset_mapops54 | Base | OPS54_Y, -4441971287389799878, fmt10 | Assets/Resources/DaBao/Maps/OPS54_Y.png | 535424 | NleZsXNRgLCMs5AmECpnL6tEhsmEK642RYYLThiGpym4w7Z0v3QQ34VstBWdkzKassetmapops54 | 763744 | 12-B7-BE-D8-32-C0-5C-FF-4E-98-1F-BB-00-6E-D9-73-04-3C-D9-5C |
| assetmapops70.ab | asset_mapops70 | Base | OPS70_Y, 7553320063936253142, fmt10 | Assets/Resources/DaBao/Maps/OPS70_Y.png | 535460 | ufadymzxIyi2rmve7PShZvLvIUXbQxnJkVZvkMsPuBs4reeoqzN042tcwJxDXKyassetmapops70 | 1265435 | 0F-2A-76-DA-79-AA-46-F6-F5-06-1C-24-C2-46-AC-6D-25-CF-42-31 |
| assetmapops77.ab | asset_mapops77 | Base | OPS77_Y, -8220926722844339517, fmt10 | Assets/Resources/DaBao/Maps/OPS77_Y.png | 535474 | CYPht5ESerBf8l0YeC5HzYaY5VsbIOG9kXFuvgKJYBBc2QbB0uxM3uq0k7BprCOassetmapops77 | 1952697 | F7-A4-22-27-3E-18-38-4A-78-BA-5B-50-A4-E8-19-39-19-DA-EE-8D |
| assetmapops78.ab | asset_mapops78 | Base | OPS78_Y, -4436537673998281940, fmt10 | Assets/Resources/DaBao/Maps/OPS78_Y.png | 535476 | 1iLkk0pEN6ddZFmFRRmDkwqnYKIb0p78ihL9sz0XO2XSl4vCAdLQee2SfcGi1eAyassetmapops78 | 1446093 | 92-4B-E2-95-F6-ED-99-96-61-A2-DA-A9-7F-82-5F-FD-22-23-BE-77 |
| assetmapops79.ab | asset_mapops79 | Base | OPS79_Y, -5175942995720857205, fmt10 | Assets/Resources/DaBao/Maps/OPS79_Y.png | 535478 | qYE1ljmw4y7v0jGIN5Rvh8Flm6pnujIo8fnLAOAAI6izxdE05HMpv4BaeYCQjassetmapops79 | 1500465 | 20-F2-E7-E4-48-AB-4B-EC-6B-9D-71-41-CE-70-7C-6F-FF-7A-B0-7A |
| assetmapops80.ab | asset_mapops80 | Base | OPS80_Y, 1206413550953117248, fmt10 | Assets/Resources/DaBao/Maps/OPS80_Y.png | 535482 | x5NQyNz26UmUYv4lUy4WhvjQeuEkqzDfE2JYRNBOgrHLlaUJc505EodgWra7SKLuassetmapops80 | 1201135 | 6A-66-0D-E7-87-8F-6C-8E-E8-76-6F-45-E0-6D-A0-E8-32-29-BE-CA |
| assetmapops81.ab | asset_mapops81 | Base | OPS81_Y, -4364340688195830259, fmt10 | Assets/Resources/DaBao/Maps/OPS81_Y.png | 535484 | 76tICNhIfJqe2IECVWNhDmmUHwZIaXjWeiacUJjbbvfM8hOG8agWm9O4Wv5q0assetmapops81 | 1163661 | F2-48-4D-1D-BC-D6-66-08-51-6A-08-8C-3E-B8-37-64-E4-D3-5D-FA |
| assetmapops82.ab | asset_mapops82 | Base | OPS82_Y, -8873225439286459304, fmt10 | Assets/Resources/DaBao/Maps/OPS82_Y.png | 535486 | nSOfFyJkJSgKPqODrlI7b52dGbVqy60kmxbarX5LI4WRQVUGQNV0pbjrLDAOassetmapops82 | 1876693 | 34-0A-CB-93-25-31-80-BB-2B-05-E8-03-0B-35-88-0F-0E-21-2E-E8 |
| assetmapops85.ab | asset_mapops85 | Base | OPS85_Y, 664739425147075788, fmt10 | Assets/Resources/DaBao/Maps/OPS85_Y.png | 535492 | h0XmuZeMbtCM4Yb9GFANeoUBbeUTC5yDJOo5ieACW7qymSiMDLl7SxIjB4MajaCassetmapops85 | 838353 | D8-D1-29-39-DC-7F-72-E8-9A-02-A5-F4-6D-F6-2B-59-4B-E2-37-5E |
| assetmapops90.ab | asset_mapops90 | Base | OPS90_Y, -4000934087253010241, fmt10 | Assets/Resources/DaBao/Maps/OPS90_Y.png | 535504 | IKklevJ0QzAIcmGp3fEuZokwMZAaGVuxsbv4t61NQbKLQ5uZcjNaldWPDGDpqc4assetmapops90 | 1272799 | DF-57-35-0C-A8-7A-08-BE-6E-D1-FE-A7-3D-59-3A-1F-4E-93-95-B6 |
| assetmapops91.ab | asset_mapops91 | Base | OPS91_Y, -5828908463346789269, fmt10 | Assets/Resources/DaBao/Maps/OPS91_Y.png | 535506 | GkeDjcDeeqhtqtA1mROBmcOXk5cwX7F7Ekn6f6x8Z7irNOpZtFuFPCQ70hiqcoassetmapops91 | 1125442 | 63-C6-F9-97-AE-E8-62-81-83-D2-46-0E-92-0B-19-D4-A0-21-C3-28 |
| assetmapops92.ab | asset_mapops92 | Base | OPS92_Y, 4740614903224012853, fmt10 | Assets/Resources/DaBao/Maps/OPS92_Y.png | 535508 | A2w1e2TlBBpk9q8ZrbFE6yOl10V2TIRo9ZnsVRVgKpt4BAidlKiKEQ26h5IBfzKXassetmapops92 | 976535 | A5-0E-C2-B5-4F-E5-65-7F-64-43-12-0E-53-A2-CF-4D-C1-75-87-58 |
| assetmapops93.ab | asset_mapops93 | Base | OPS93_Y, -2412346105623992179, fmt10 | Assets/Resources/DaBao/Maps/OPS93_Y.png | 535510 | LTHTYacDhPCrL6nfA75dgrJUn10cdmFM4Gwu37Q6FOsW2zbWhND7HYSBtTBvCrN8assetmapops93 | 1862680 | 2C-9D-65-DD-A1-D4-C9-AF-FF-C9-23-EB-74-9A-09-29-6F-0D-6E-A8 |
| assetmapops94.ab | asset_mapops94 | Base | OPS94_Y, 8663858010869790685, fmt10 | Assets/Resources/DaBao/Maps/OPS94_Y.png | 535512 | sNXQmLXvO2l3Kg7I5sWsrMx02djBG8SiyCWI7zbmQdh3opczBjy4cBCfxlQhRdVZassetmapops94 | 1260963 | 34-E4-BA-CA-A2-3E-D3-4F-CA-29-2D-4B-6D-08-23-FE-8B-81-1D-02 |
| assetmapops95.ab | asset_mapops95 | Base | OPS95_Y, -2923333117683564503, fmt10 | Assets/Resources/DaBao/Maps/OPS95_Y.png | 535514 | b90RdCncjJl8brDgz4M5I5KOgg0XCFMhuY5pXf4txsDVSNsIjGg9x4cMSr1oassetmapops95 | 852501 | D1-11-F4-47-54-4C-41-3E-B1-65-17-61-2C-BA-80-BD-6E-D4-61-1D |
| assetmapops96.ab | asset_mapops96 | Base | OPS96_Y, 5688662125909607621, fmt10 | Assets/Resources/DaBao/Maps/OPS96_Y.png | 535516 | hwT6HpO5TWZbTiyrHtAii0HAO7O8OdrfFYkGQHKqjjvDrdFLRuFNmvmMCH10dXxassetmapops96 | 772443 | 8D-E4-FE-BC-E8-BE-44-F7-65-EF-9A-D5-0C-6E-FA-90-F5-BB-8C-DA |
| assetmapops97.ab | asset_mapops97 | Base | OPS97_Y, 5414012751342870446, fmt10 | Assets/Resources/DaBao/Maps/OPS97_Y.png | 535518 | oxi5upFDqFip0ok0awPOxq7IC6HtR4t9rWz8pE1a1XlXcOMIlKeNwhkDVcvDsoJassetmapops97 | 1927260 | 9C-51-C9-C6-D2-A4-4B-3C-83-68-0D-3B-42-86-6A-FF-02-DD-E0-72 |
| assetmapops98.ab | asset_mapops98 | Base | OPS98_Y, -5592632685961263356, fmt10 | Assets/Resources/DaBao/Maps/OPS98_Y.png | 535520 | e8NLkCUIuqhPJfEj9GJ4ZIR48yQV73gHAFFYXwfufNaXfusGCL2IczBHNl5vjassetmapops98 | 670289 | 34-25-DD-25-03-31-13-D6-5A-D8-E5-93-D0-0B-6D-C3-2D-41-94-CE |
> 注：上表 39 行与扫描输出的“第 23–63 行活动引用的 39 个无 Sprite 包”完全一致。其余 21 个缺 Sprite 包（如 `assetmapops99`、`chapter12`、`ops100/104/110` 等）本文件不逐行展开 `resName`，包名全集见 §7.3，需要时按同样方法从清单读取。

### 8.2 `avgpicprefabs_gunfi/gungo`（表 D）

| bundle | asset 行 | pathKey | hashCode | 需补 hasCodes |
|---|---|---|---:|---|
| `avgpicprefabs_gunfi` | Fixguide.prefab | Assets/Resources/DaBao/AVGPicPrefabs/Fixguide.prefab | 581968 | `[415318,415320,415322,415324,415326,415328]` |
| `avgpicprefabs_gunfi` | Fixguide2.prefab | Assets/Resources/DaBao/AVGPicPrefabs/Fixguide2.prefab | 581969 | 同上 |
| `avgpicprefabs_gungo` | Golyat.prefab | Assets/Resources/DaBao/AVGPicPrefabs/Golyat.prefab | 583703 | `[447126,447128]` |

说明：`m_Sprite` PPtr 为 0/0，**不需要**改 prefab 的 PPtr；hasCodes 只是让客户端预加载 `character_apc556`/`character_golyat`。若客户端运行时按 `orderScale[].picname` 找图，预加载后即可解析；若 `imageName` 仍为空，需查 AVG 剧情配置，不是本资产的错。

### 8.3 `resource_icon_ops` 的 13 条 Title 别名（表 E 续：具体改法）

- 在 `resource_icon_ops` 的 `AssetBundle.m_Container` 追加 26 条（13 个路径 × Sprite/Texture 各一条），全部 `preloadIndex=0, preloadSize=0`，`m_FileID=0`，`m_PathID` 用表 E 的 Sprite/Texture PathID：

  ```
  assets/resources/dabao/pics/title/missionselect_Sing_RE.png
    -> Sprite 3528741610638863403 / Texture2D 1620629448216165318
  ...（其余 12 条按表 E 的 PathID 一一对应）
  ```

- 不需要新增 Sprite/Texture 对象；它们是同包已有的 `Pics/Icons/OPS/<name>` 对象，只是多挂一个 Title 路径。
- 清单 `resource_icon_ops` 的 `assetAllRes` 追加 13 条：
  - `pathKey` = `Assets/Resources/DaBao/Pics/Title/<bg_code>.png`（大小写按客户端请求名，`Labyrinthine Defense_RE` 中的空格要保留）；
  - `resName` = 文件名；
  - `abName` = `resource_icon_ops`；
  - `hashCode` = 新分配的、`resource_icon_ops` 内唯一的 asset code（该 bundle 现有最大 585577；建议从 585578 起顺序分配，具体值由生成器保证唯一）；
  - `packing=false`，`hasCodes=[]`。
- 同时改 `resource_icon_ops` bundle 行的 `sizeOriginal/sizeCompress/fileHash/fileHashs`。

### 8.4 202507 / 202505 / 202509 左背景预加载（表 F）

- 202507：把 `resource_activitymap` 的 `Assets/Resources/DaBao/Pics/ActivityMap/202507Activity_Left.prefab`（hash 580097）行 `hasCodes` 设为：

  ```
  [583795,583797,583799,583801,583803,583805,583807,583809,583811,583813,
   583815,583817,583819,583821,583823,583825,583827,583829,583831,583833]
  ```

- 202505（可选，同类）：`202505Activity_Left.prefab`（580094）→ 29 个码 `[584527,584528,584529,584530,584532,584534,584536,584538,584540,584542,584544,584546,584548,584550,584552,584554,584556,584558,584560,584562,584564,584566,584568,584570,584572,584574,584576,584578,584580]`。
- 202509（可选，同类）：`202509Activity_Left.prefab`（580099）→ 16 个码 `[584628,584630,584632,584634,584636,584638,584640,584642,584644,584646,584648,584650,584652,584654,584656,584658]`。
- 202410/202412：**不改**；现有 hasCodes 已覆盖左背景主精灵（202410 行 182504 的 18 个码、202412 行 192260 的 20 个码；202410 剩余 2 码 441850/441852 由 Token prefab 引用），requests.log 也证明两个包实际被拉取。
- 修改后同样更新 `resource_activitymap` bundle 行的 `fileHash/size` 与 `resource_activitymap` 的 `assetAllRes` 行（仅 hasCodes 变化，pathKey/hashCode 不变）。

### 8.5 `active_*logo`：不改资产

- 23 个 logo + 23 个 `active_<year>` 背景图全部在 `resource_title`，hashCode 见 §6.3；`resource_icon_ops` 里没有。
- 若实机白框定位到 logo，优先查 OPS 面板是否预加载 `resource_title`；若确认面板只查 `resource_icon_ops`，再按 §6.3 的 Sprite PathID 在 `resource_icon_ops` 里加 23 条 `Pics/Title/<name>.png` 别名（做法同 8.3）。
- 不要从 PC 拷：PC `resourceiconops.ab` 的 `Title` 路径是 0 条，`resource_title` 有 logo 但没有 `missionselect_*` Title 别名。

### 8.6 清单字段口径（所有改动通用）

- `resname`/`hashString`：`<hashString><归一化 bundle 名>`，bundle 内容名不变时不动；
- `fileHash`：大写、短横线分隔的 MD5（如 `DE-CE-61-...`）；`fileHashs[0]` 同值；
- `sizeOriginal`/`sizeCompress`：改后 bundle 的真实字节数；
- `assetAllRes[].pathKey`：保持官方大小写（如 `Assets/Resources/DaBao/Maps/OPS20_Y.png`）；新增 Title 别名时按客户端 bg_code 大小写；
- `assetAllRes[].hashCode`：唯一；已有行不改；
- `assetAllRes[].hasCodes`：跨包依赖码；地图内部 Sprite 不需要，prefab→角色包/左背景→sprite 包需要；
- `resVison`/`clientVison`：改清单/包后按项目流程递增（本轮未改，故未动）。

---

## 9. 未确认 / 阻塞

1. **35 个缺 Sprite 的地图包**：无任何可复现口径；实测 60 个缺、39 个活动引用、36 个 special_type=0 活动用图、32 个“第 23 行后新图缺”。需要 PLAN 作者确认 35 的来源。
2. **`CheckAnim` NRE 的具体空指针**：`0x23f26b8` 静态反汇编 0 条指令；本轮无 adb/运行时 dump。`building_info` 空→NRE 只是时间相关，不是字段级证明。
3. **`special_type=9 → groupInfo nil → MissionPanelTitle 循环`**：Lua 循环机制已证，`groupInfo` 的赋值来源未证。`Mission/eventDraw` 的根级键/嵌套已由 `python tools/keyscan.py 95059` 复核（draw_info 元素只读 draw_event_id/draw_num/draw_endtime；mission_group_today_reset_num 元素读 mission_group_id/num；tomorrow_unix/after_days 根级 int）；仍未证的是 `groupInfo` 是否来自这些键，以及端点→RequestDrawEvent 的直接映射。
4. **`_N` 缺失是否致命**：全 crashlog 只有 OPS20/OPS35 两条 `_N` miss，且对应 `_Y` 包已加载；没有客户端回退逻辑的直接证据。建议在真实机上只补 OPS20 的 `_N` 别名做对照实验（不改代码，只改包/清单）。
5. **`active_*logo` 的查找包**：`resource_title` 有全部 logo，但 OPS 面板 logcat 没有 `resource_title` 加载行；面板到底走 `resource_title` 还是 `resource_icon_ops` 未确认。
6. **202507 的 `Image_BG`/`RightCross` 来源包**：只确认了 FileID 7/25 的外部 PPtr，未反查到具体 bundle/hashCode；若补齐 hasCodes 后仍有白块，需要再查这两组。
7. **本轮没有运行** `tools/verify_manifest_full.py`、`tools/manifest_diff.py`、实机 logcat 验收；这些是修复后的验收项，不是本取证的结果。

---

## 10. 修复后建议的验收命令（本轮未跑）

```bash
# 1) 清单完整性/哈希
python tools/verify_manifest_full.py
python tools/manifest_diff.py

# 2) 复扫地图包：应变成 140/140 有 Sprite；_N 别名可选
python - <<'PY'
import UnityPy, glob, os, re
...
PY

# 3) iconops：Title 路径应 15 条（2 现有 + 13 新增）
# 4) 反向 hasCodes：202507 的 20 个码应至少被 202507Activity_Left.prefab 引用
# 5) 实机：5233 第 23 行起逐个活动进入战斗/剧情点，logcat 看
#    - 不再出现 CheckAnim NRE（crashlog）
#    - 不再出现 OPS20_N 之类 _N miss（若做了 _N 别名）
#    - MissionPanelTitle 只实例化有限次，不循环
```

---

## 11. 附：关键证据坐标速查

| 证据 | 位置 |
|---|---|
| OPS20_N miss | `server/logs/crashlog.txt:13409` |
| CheckAnim NRE 栈 | `server/logs/crashlog.txt:13421-13429` |
| MissionPanelTitle ×4 | `server/logs/crashlog.txt:13470-13476` |
| building_info 空响应 | `server/logs/crashlog.txt:11023`、`:11282` |
| 11889 combinationInfo | `server/logs/requests.log:176466` |
| 11913 combinationInfo/startMission | `server/logs/requests.log:176488-176491` |
| eventDraw 空回包请求 | `server/logs/requests.log:176463`、`:176493` |
| OPS20 bundle 200 | `server/logs/requests.log:88542-88543`、`:149432-149433` |
| 202410/202412 sprite 包 200 | `server/logs/requests.log:85259-85265`、`:146159-146160` |
| 202507 sprite 包 0 请求 | `grep -c spritesnospritepackeractivityops202507 server/logs/requests.log` → 0 |
| resource_title 200 | `server/logs/requests.log:88424`、`:149320` |
| resourceiconops 本地 200 | `server/logs/requests.log:173260` |
| eventDraw 客户端接受空数组 | `docs/shots_r10/_final_specialops_logcat.txt:437,507` |
| MissionPanelTitle 调用者 | `docs/shots_r10/_final_specialops_logcat.txt:269` |
| RefreshUI 自递归 | `tools/_cdn_lua/OPSPanelMissionHolder.lua.lua:33-43` |
| building_info 服务端写死 | `server/handlers.py:18480-18507` |
| eventDraw 最小实现 | `server/handlers.py:11322-11330` |
| drawEvent 数组形状 | `server/handlers.py:11314-11319` |
| specialType 下发 | `server/handlers.py:18266`、`:14714-14720` |
| hasCodes 语义 | `tools/fix_spine_hascodes.py:4-6`、`tools/trim_manifest.py:183` |
| RequestDrawEvent SuccessJsonHandleData | `port/out/symmap.tsv:109472`（VA `0x2b0dccc`） |
| eventDraw 键名/嵌套 keyscan | `python tools/keyscan.py 95059`（method 95059 va=0x2b0dccc size=0x173c） |
| draw_info 等字符串 | `port/out/metadata.final.dat` offset `1052800` 附近 |
| 计划前提 | `docs/PLAN_9.md:33-37`、`:75-83`、`:189-196` |

---

## 12. 跨契约复核记录（非 ASSET_DIFF 结论，只为不丢复核证据）

> 本节不属于活动/资源资产差异；因复核要求“更新 docs/ASSET_DIFF.md”而记录。实现仍以对应契约文档为准，但下面两条的旧表述应改正。

### 12.1 `FUSION_BATTERY_CONTRACT` 的 keyscan 144219 结论

本 ask 内执行：

```bash
cd /d/claude/gf/gfserver && python tools/keyscan.py 144219
# GF_META=final python tools/keyscan.py 144219
```

输出（两次一致）：

```
== method 144219 va=0x2169608 size=0x25c
  0x021696e8  bl JsonData/get_Item?  ; KEY 'get_reward_type'
  0x021696f4  bl JsonData/get_Item?  ; KEY 'get_reward_type'
  0x02169728  bl JsonData/get_Item?  ; KEY 'get_reward_id'
  0x02169734  bl JsonData/get_Item?  ; KEY 'get_reward_id'
  0x02169768  bl JsonData/get_Item?  ; KEY 'get_reward_num'
  0x02169774  bl JsonData/get_Item?  ; KEY 'get_reward_num'
```

因此 `get_reward_type/get_reward_id/get_reward_num` 三个键名**已由 keyscan 直接解析出来**；`FUSION_BATTERY_CONTRACT §0#4/§4.2/§8-6` 里“keyscan 144219 也解析不出键名”的表述不成立。应改为：这三个键名 **verified**；仅 `surpluseBattleNum` 仍未闭环（见 12.2）。

### 12.2 `surpluseBattleNum` 不是 0x2169608 读取的 JSON 键

本 ask 内用 capstone 反汇编 `0x2169608`（`0x25c` 字节）确认：

```
0x21696e8  bl LitJson.JsonData::get_Item   ; get_reward_type
0x2169728  bl LitJson.JsonData::get_Item   ; get_reward_id
0x2169768  bl LitJson.JsonData::get_Item   ; get_reward_num
0x21697b4  bl GameData::RecoverBPFromRequestJson
0x2169800  ldr x8,[x8,#0xb8]
0x2169804  ldr x25,[x8,#0xaa8]
0x2169814  ldr w25,[x25,#0x64]
0x2169824  sub w1,w24,w25
0x2169830  bl UserInfo::set_sangvisBpTotal
0x216984c  b   GF.Battle.BattleController::ShowSimulationSettlement
```

- 方法内只有 3 个 `JsonData::get_Item` 键：`get_reward_type/get_reward_id/get_reward_num`；没有名为 `surpluseBattleNum` 的键。
- 无 recover 键（`RecoverBPFromRequestJson` 返回 false）时，扣减量来自 `[GameData+0xB8+0xAA8]+0x64`，然后 `sangvisBpTotal = total - 该值`。
- 所以把 `surpluseBattleNum` 作为 `duplicateBattlefinish` 响应键不会改变客户端扣减量；应改为在 `+0xAA8` 对应对象/行上设置，或先用运行时 dump/实抓定位该字段与行来源。**该条与 ASSET_DIFF 的资产结论无关，仅是复核记录。**

### 12.3 范围说明

其余复核项（`INDEX_SKIN_CONTRACT §7.3/§6.3`、`DAILY_CONTRACT §11.7/§1.1`）不属于活动/资源或本节已覆盖的 fusion 方法，本文件不改；如需处理，应由对应契约文档的 owner 复核。
