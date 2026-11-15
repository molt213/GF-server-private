# WORKFLOW_FIX_REPORT_15

- 日期：2026-11-03
- 轮次：第 15 轮（实机会话 **r23**；服务端重启后 pid **31084**）
- 范围：① 周常面板 `Index/Quest` weekly 形状与 `refresh_count` 修复；② 衣柜 chibi 黑框的测量、资源定位与修复判定；③ 服务端重启后的实机复验；④ 独立复核与未覆盖项。
- 证据口径：
  - 标「移交」的内容来自本轮工作流移交的 JSON（周常、黑框测量、黑框修复、实机、复核）与给定门槛。
  - 标「文件核对」的是撰写本报告时在 `D:/claude/gf` 实际执行的只读命令（`sed`/`grep`/`stat`/Python 只读解析），用于核对行号、键数、mtime、截图尺寸和 JSON 字段。
  - 标「复核实跑」的是独立复核子任务实际执行的命令与输出。
  - 本报告撰写时**没有重跑** `py_compile`、`career_audit`、`verify_manifest_full`、`manifest_diff` 或任何实机步骤；门槛数字来自给定 JSON 和复核记录。周常执行者按任务第 5 条也没有运行 `career_audit`（只读版也不由其运行）。

## 1. 结论

1. **周常面板：修复通过。** `Index/Quest` 的 weekly 现为 `WeeklyQuestOverallInfo` 形状（固定 11 键），`refresh_count` 与任务列表等长：weekly 11 个 `0`、daily 21 个 `0`。实机滚动枚举出 **11 条**橙色「每周要务」行；`NullReferenceException=0`、`KeyNotFoundException=0`、`IndexOutOfRangeException=0`、`FATAL EXCEPTION=0`。
2. **黑框：测量判为 chibi，修复未落盘（`ok=false`）。** 衣柜截图的近黑连通域在 th=30/45/60/75 下分别为 10/6/6/6 个，`hollow_frames` 四档全空；最大且包住 chibi 的域是 chibi 粗黑描边 + 硬投影（`thr30_205` bbox `[82,311,572,741]`、`fill=0.1619`），不是轴对齐空心矩形。资源侧定位到 CLASS11 的 chibi 头/身/脚、CLASS29 的 2920 羊角、CLASS36 的 3640 猫气球；**黑框修复未改 CDN/清单/服务端/客户端**，`resVison` 保持 **190227**。实机 `frame=gone` 仅指本轮未检出 `fill>=0.85`、`area>=2000` 的实心矩形黑框，**不等于** chibi 轮廓上的非矩形黑边/黑块消失。
3. **独立复核：`approved=true`，但仍有 2 个 medium、5 个 low。** medium 为「衣柜双 chibi 持续 >3 分钟，与 r14 的约 2s 瞬态描述不一致」和「`manifest_diff` 仍 FAIL（r14 shader 换装遗留）」；low 覆盖 `career_audit` 只读口径、home weekly `refresh_count="0"`、衣柜槽位 `--/--/--`、黑框基线缺失、logcat 杂项异常。
4. **总判定：** 周常的 weekly 形状与 `refresh_count` 修复可以接受；黑框不是本轮可修的 UI 空心框，属 chibi 美术自带的粗黑描边/硬投影，需产品或美术决策；清单发布门槛仍有存量 FAIL，不能把本轮表述为「全绿」。

### 1.1 门槛

| 门槛 | 结果 | 依据 |
|---|---|---|
| `python -m py_compile server/handlers.py tools/career_audit.py` | `EXIT=0`（门槛记 `exit=0/0`） | 周常自检移交；复核另跑 `PY_COMPILE_EXIT=0` |
| `career_audit` | `exit=0/0`；`GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py` → `62 passed, 0 failed`、`CAREER_AUDIT_EXIT=0` | 复核实跑（只读口径） |
| `verify_manifest_full` | `exit=0`；`resVison=190227`、磁盘包 6321、`ok=6321 mismatch=0 miss=0 ambig=0 err=0` | 复核实跑 |
| `manifest_diff`（补充发布门槛，非本轮最终验收清单项） | `MANIFEST_DIFF_EXIT=1`、`VERDICT: FAIL -- do not serve this manifest` | 复核实跑；存量问题，见 §6 |

> 注意：`verify_manifest_full` 全绿只说明「清单条目与磁盘包一致」；`manifest_diff` 比较的是旧备份清单与当前清单，仍因 r14 的 `character_commander` fileHash 变化而 FAIL。两者不矛盾，但后者是发布门槛。

## 2. 周常面板根因与改动

### 2.1 根因

**直接根因是 `refresh_count` 只发了一个 `"0"`，而任务列表有多个 id。** r23 改前 logcat 的 `Index/Quest` 响应（`docs/shots_r23/logcat_unity_r23.txt:4640`）同时包含：

- `"refresh_count": "0"`（Split 后只有 1 个元素）
- `"daily_quest_list": "1,2,...,21"`（21 个 id）

客户端 `DailyQuestOverallInfo/WeeklyQuestOverallInfo::InitRefreshList`（VA `0x2ec0614` / `0x34bf3fc`）把 `refresh_count` 按 `,` Split 后 `Int32.Parse` 存进 `+0x50` 数组；`GetRefreshCount`（VA `0x2ec07a8` / `0x34bf590`）用 `DailyWeekItem.refresh_index` 索引该数组，`refresh_index` 由 `GetRefershIndexById`（VA `0x2ec0138` / `0x34befa0`）按任务在列表中的位置算出（`server/handlers.py:21798-21802`）。列表第 2 行开始下标越界，于是：

```
IndexOutOfRangeException: Index was outside the bounds of the array.
  at DailyQuestOverallInfo.GetRefreshCount (System.Int32 quest_index)
  at DailyWeekItem.get_CanRefresh ()
  at DWQuestLableCtrl.InitDailyQuest ()
```

`docs/shots_r23/logcat_unity_r23.txt:4707-4725`（17:51:52.817）与 `:5728-5743`（17:57:54.642）两次记录同一栈；改前响应 `refresh_count` 为 `"0"`、`daily_quest_list` 为 21 个 id（`:4640`、`:5229`、`:5693`）。

**第二个根因是 `Index/Quest` 的 weekly 形状。** 客户端 `DailyWeekQuestCtrl.InitData`（符号表入口 VA `0x2ec29cc`，见 §2.4）读的是 `weekly_quest_list` / `weekly_quest_pool` / `locked_quest_list` / `weekly_accumulation`（`server/handlers.py:21874-21876`、`tools/career_audit.py:113-115`）。`server/handlers.py:21876-21878` 明确记录「以前 index 的 weekly 复用 `_quest_block`，只发 `daily_quest_list` / `daily_quest_pool`（daily 形状）→ 列表取不到 → `InitData` 空引用」；周常移交原文也指出，改动前 `career_audit.py:106-111` 针对 weekly 的断言检查的是 `daily_quest_list` / `daily_quest_pool` 与 int `end_time`，即旧 weekly 走 daily 形状。这些字段不是 `InitData` 要读的字段，列表取不到并可能在 `InitData` 空引用。r14 报告已记录 `DailyWeekQuestCtrl.InitData` 的 `NullReferenceException`（`docs/WORKFLOW_FIX_REPORT_14.md:14`、`:495`、`:534`）和「列表空白、活跃度 0」的界面（同文件 `:466`）。

### 2.2 改动

| 文件/位置 | 改动 | 说明 |
|---|---|---|
| `server/handlers.py:21795-21808` | 新增 `_refresh_count_csv(ids)` | 每个 id 输出一个 `0`，逗号连接；列表为空时仍返回 `"0"`，避免客户端 `Split` 后对空串 `Int32.Parse` |
| `server/handlers.py:21835` | `_quest_block` 的 `refresh_count` 改为 `_refresh_count_csv(ids)` | daily 5188 的 21 个 id → 21 个 `0` |
| `server/handlers.py:21871-21902` | `_weekly_block` 返回 11 键 weekly 形状 | `refresh_count` 在 `21893` 使用 `_refresh_count_csv(ids)`；`weekly_quest_pool` / `weekly_quest_list` 都是 5189 identity CSV；`locked_quest_list` 取最后一个 id；`end_time` 为字符串；`progress` 为官方 41 键、值 0；`weekly_progress` 是同一字典的别名 |
| `server/handlers.py:21928` | `index_quest` 的 `"weekly": _weekly_block(d, uid, week_end)` | `Index/Quest` 不再复用 daily 形状 |
| `server/handlers.py:21841-21868` | `_weekly_row`（home 用）当前实现 | `21861` 的 `refresh_count` 仍是 `"0"`；这是复核 low issue，见 §6 |
| `tools/career_audit.py:113-130` | weekly 断言改为 weekly 形状 | 检查 `weekly_quest_list` / `weekly_quest_pool` / `locked_quest_list` numeric csv、`end_time` 为 numeric str、含 `weekly_accumulation`、不含 `daily_quest_list` |
| `tools/career_audit.py:104-111` | daily 断言原样保留 | `daily_quest_list` / `daily_quest_pool` numeric csv、`end_time` 为 int、`progress` 为 dict |
| `tools/career_audit.py:132-160` | identity / progress / 41 键断言保留 | daily ids == 5188 identity、weekly ids/pool == 5189 identity、progress 按 type 键、weekly progress 含官方 41 键、`weekly_progress == progress` |

周常移交原文指出：原 `career_audit.py:106-111` 中针对 weekly 的 `daily_quest_list` / `daily_quest_pool` numeric csv 与 `end_time` 为 int 三条断言，与新 weekly 形状互斥（weekly 必须不含 `daily_quest_list`，且 `end_time` 是字符串）。本轮已替换为 weekly 形状断言；daily 的同类断言与全部 progress/type 断言原样保留（`tools/career_audit.py:103-160`）。

### 2.3 `Index/Quest` weekly 键清单

`weeklyKeys` 取自 `server/handlers.py` 中 `_weekly_block` 的返回字典字面量（移交原文列出 11 键）。周常移交原文把该字面量记作 `server/handlers.py:21872-21884`；本次文件核对时返回字典在 `21890-21901`，行号因后续编辑有偏移，函数仍是纯字面量返回。

| # | 键 | 值/形状 |
|---|---|---|
| 1 | `id` | `"0"` |
| 2 | `user_id` | 字符串；`state.ui(d)["user_id"]` 或请求 uid |
| 3 | `refresh_count` | `"0,0,0,0,0,0,0,0,0,0,0"`（11 个元素，与 weekly 列表等长） |
| 4 | `weekly_quest_pool` | 5189 的 identity CSV（11 个 id） |
| 5 | `weekly_quest_list` | 5189 的 identity CSV（11 个 id） |
| 6 | `accomplish_quest_list` | `""`（无真实完成源，不假报完成） |
| 7 | `locked_quest_list` | 最后一个 id（当前为 `"11"`） |
| 8 | `end_time` | 字符串形式的 epoch 秒（周结束时间） |
| 9 | `weekly_accumulation` | `"0"` |
| 10 | `progress` | 官方 41 个 type 键，值全 0 |
| 11 | `weekly_progress` | 与 `progress` 同一份字典的兼容别名 |

- 5189 identity 共 **11** 个；5188 identity 共 **21** 个。
- `weekly_quest_pool` / `weekly_quest_list` / `locked_quest_list` 都是 numeric csv；`end_time` 是 numeric str；weekly 块**不含** `daily_quest_list` / `daily_quest_pool`。
- 官方 41 键顺序见 `server/handlers.py:21764-21775`；本次文件核对用 Python 正则计数为 **41**，与复核的 `progress=41 键` 一致。

### 2.4 客户端 `InitData` 地址

| 项 | 值 | 来源 |
|---|---|---|
| 符号 | `DailyWeekQuestCtrl::InitData` | `gfport/port/out/symmap.tsv:41618` |
| 符号表入口 VA | **`0x2ec29cc`**，size `0x538` | `gfport/port/out/symmap.tsv:41618` |
| 代码注释写法 | **`0x2ec2c7c`** | `server/handlers.py:21874`、`tools/career_audit.py:114` |
| 两者差值 | `0x2ec2c7c - 0x2ec29cc = 0x2b0`，落在 size `0x538` 内 | 本报告算术 |
| `InitData` 读取字段 | `weekly_quest_list` / `weekly_quest_pool` / `locked_quest_list` / `weekly_accumulation` | `server/handlers.py:21874-21876` |
| refresh 相关符号 | `InitRefreshList` `0x2ec0614`/`0x34bf3fc`；`GetRefreshCount` `0x2ec07a8`/`0x34bf590`；`GetRefershIndexById` `0x2ec0138`/`0x34befa0` | `server/handlers.py:21798-21802` |

> 地址口径未完全统一：符号表入口是 `0x2ec29cc`，而 handlers/career_audit 注释写作 `0x2ec2c7c`（相对入口 `+0x2b0`；`server/handlers.py:21878` 还把它标为 logcat 位置）。本报告并列保留，未再反汇编确认 `0x2ec2c7c` 对应哪条指令；引用时不要把它当成函数入口。

### 2.5 自检与门槛

- 周常自检：在 `D:/claude/gf/gfserver` 执行 `python -m py_compile server/handlers.py tools/career_audit.py`，输出 `EXIT=0`（无报错）。按任务第 5 条未运行 `career_audit`（只读版也不由周常执行者跑）。
- 复核语法：`python -X pycache_prefix=C:/Users/molt/AppData/Local/Temp/r23_review_pycache -m py_compile server/handlers.py tools/career_audit.py` → `PY_COMPILE_EXIT=0`；执行前后 repo 内两个 `.pyc` 的 mtime 未变（18:49:27）。
- 复核 `career_audit`：`GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py` → `62 passed, 0 failed`、`CAREER_AUDIT_EXIT=0`；输出含 `SKIP 按 GF_AUDIT_SKIP_CLAIM=1 跳过领奖（会写邮件/账本）`（`tools/career_audit.py:224-252`）。
- `weeklyKeys` 是从 `server/handlers.py:21890-21901` 返回字典字面量取的键（移交原文记作 `21872-21884`，见 §2.3），没有额外 import 执行；周常执行者遵守只跑 `py_compile` 的约束。
- `py_compile` 在 `server/__pycache__` 与 `tools/__pycache__` 生成了字节码缓存，属自检副作用，源码之外无改动。

## 3. 黑框测量方法与结果

### 3.1 方法

- 截图：`D:/claude/gf/docs/shots_r23/wardrobe.png`，1920×1080；客户端在跑（`pidof=11504`）。截图命令：
  ```
  "E:/Program Files/Netease/MuMu/nx_main/adb.exe" -s emulator-5554 exec-out screencap -p > <file>
  ```
- 页面路径：首次截图时画面停在「指挥官M2/生涯」页；点返回 `(115,60)` 回到主界面（`main_after_back.png` 已 Read 确认），再点 `(160,40)` 进生涯页（`career.png` 确认），点 `(310,985)` 进衣柜（`wardrobe.png` 确认：左侧 chibi、画面多张 `--/--/--` 空槽、左下「勋章解锁 UNLOCK」）。
  - 槽位计数有口径差异：黑框测量移交原文记「右侧四个 `--/--/--` 空槽」；复核记「左列 5 张卡均为 `--/--/--`」；本次查看 `reverify_wardrobe_02.png` 可见 5 张卡（上方 3、下方 2）。两处可能来自不同截图时刻，未逐帧核对，见 §6.1 issue 5。
- 分析命令：
  ```
  cd D:/claude/gf/gfserver && python tools/analyze_black_frame.py "D:/claude/gf/docs/shots_r23/wardrobe.png" > "D:/claude/gf/docs/shots_r23/wardrobe_blackframe.json"
  ```
  退出码 0。
- 工具口径（`tools/analyze_black_frame.py:17-21`、`:53-58`、`:95`、`:99`）：
  - 阈值 `max(R,G,B) <= 30/45/60/75`；
  - 8 连通域；
  - 只报告面积 `>= 3000` 的域；
  - `hollow` 判据：`bbox_area / area >= 3.0` **且** 四边框带最小覆盖率 `> 0.8`；
  - 记录 `bbox`、`area`、`fill`、`mean_rgb`、`bbox_area_over_area`、四边覆盖率、`hole_area`、是否包含画面中心；
  - 每个域输出 2× 最近邻裁图到 `docs/shots_r23/`。

### 3.2 结果

| 阈值 | 面积 ≥3000 的近黑域个数 | `hollow_frames` | 关键域 |
|---|---|---|---|
| 30 | **10** | `[]` | `thr30_205`：bbox `[82,311,572,741]`、area `68639`、fill `0.1619`、mean `[16.63,16.09,15.9]`、bbox/area `6.175`、hole_area `101806`；四边覆盖率 top/bottom/left/right `0.2493/0.0747/0.1494/0.0150` |
| 45 | **6** | `[]` | 同一域与左上空槽黑卡连成 `thr45_15`：bbox `[82,207,572,845]`、fill `0.3185`、mean `[24.63,24.10,23.96]`；画面中心域 `thr45_45`：bbox `[695,524,526,263]`、fill `0.8179`、mean `[31.86,31.86,31.86]`、bbox/area `1.223`、中心在域内 |
| 60 | **6** | `[]` | 中心域 `thr60_33`：bbox `[695,524,526,263]`、fill `0.8194`、mean `[31.90,31.90,31.90]` |
| 75 | **6** | `[]` | 中心域 `thr75_70`：bbox `[695,524,526,264]`、fill `0.8240`、mean `[32.22,32.22,32.22]` |

- 汇总字段（移交）：`kind=chibi`、`components=10`、`frameBBox=[82,311,572,741]`、`fill=0.1619`、`meanRGB=[16.63,16.09,15.9]`、`thresholdMaxRGB=30`、`chibiHit=true`。
- 最像黑框且包住 chibi 的域是 `thr30_205`；2× 裁图 `wardrobe_thr30_205_x82_y311_w572_h741_2x.png` 显示其像素是两只 chibi 的粗黑描边 + 硬投影（轮廓跟随），并捎带左上空槽卡片的扫描线条纹；四边框带覆盖率 `0.249/0.075/0.149/0.015`，所以它**不是**轴对齐空心矩形，而是角色渲染自带的黑边/投影。
- thr45 时同一域与左上空槽黑卡连成 `thr45_15`（bbox `[82,207,572,845]`、fill `0.319`、mean `[24.63,24.10,23.96]`）。
- 唯一包住画面中心的域是 `thr45_45`（以及 th60/75 的同一位置域）：右侧中部空槽的**实心 UI 卡片**，fill `0.818`（>0.6），bbox/area `1.223`（<3.0），不满足空心判据；与 chibi 轮廓无关。

### 3.3 工具自检与 chibi 裁切

- 工具自检（`selftest_hollow.json` / `selftest_solid.json`，输入 400×300）：
  - 合成 6px 空心框：`thr30/45/60/75` 均为 1 个域，bbox `[20,20,360,260]`、fill `0.0779`、bbox/area `12.829`、四边最小覆盖率 `1.0`、`hollow=True`；
  - 实心黑矩形：fill `1.0`、bbox/area `1.0`、四边最小覆盖率 `1.0`、`hollow=False`。
  - 说明空心框判据有效，衣柜的 `hollow_frames=[]` 是真阴性。
- chibi 裁切：对衣柜左下 chibi 区域裁切（原图 `330,600-650,1050`，裁图 320×450），跑同一工具：
  - thr45 单一域：裁图内 bbox `[0,20,320,430]`，换算原图坐标 `[330,620,320,430]`；fill `0.2069`、mean `[15.91,14.14,13.45]`、bbox/area `4.832`、`hollow=False`；
  - 黑域贴着 chibi 剪影/投影，而不是独立矩形底板。
- 全部输出在 `D:/claude/gf/docs/shots_r23/`（`wardrobe_blackframe.json`、`wardrobe_chibi_crop_blackframe.json`、各阈值 2× 裁图、自检 JSON/PNG 等）；**未改服务端/客户端文件，未清理截图**。按任务约定，截图目录会在报告写完后由后续流程删除，本报告保留文件名清单。

### 3.4 测量结论

衣柜里 chibi 的「黑框」不是 UI 空心框，而是 chibi 角色渲染自带的粗黑描边 + 硬投影；按工具规则判为 **chibi**。这不等于「画面完全没有黑边」：chibi 轮廓上仍有非矩形深色描边/黑块，只是没有包住 chibi 的实心/空心矩形框。

## 4. 黑框修复

### 4.1 判定

`ok=false`。**成因不是 UI 空心矩形，也不是 DXT5 黑边/贴图 alpha 缺陷。** 按 dressed 逐项定位：

| dressed | 资源包 | 命中的 prefab/精灵 | 解析结果 |
|---|---|---|---|
| 1112 / 1131 / 1151 | `resource_commander_class11` | `Head1.prefab` / `Body1.prefab` / `Foot1.prefab` | `skeletonDataAsset` 分别解析到 `character_commander` 的 `Commander_01_initial_a_1/_a_3/_a_5_SkeletonData`；path_id `4146270446108271824` / `-5633205943883351990` / `5335229519818762698` 均在包内 |
| 2920 | `resource_commander_class29` | `HeadAcco` 精灵 `Commander_2920_1` / `_2` | 画面里的两只黑色羊角 |
| 3640 | `resource_commander_class36` | `BodyAcco` 精灵 `Commander_3640_2` | 橙色猫气球 |

CLASS11 prefab 的 `skeletonDataAsset` PPtr 已解析到 `character_commander` 的 SkeletonDataAsset；manifest 对应资产行 hashCode `490022` / `489978` / `490000`，`hasCodes` 各 6 项（非空）；`character_commander` 的 manifest hash 与磁盘一致（`verify_manifest_full` 6321/6321 全绿）。

### 4.2 近黑域的三部分

近黑域由三部分连成：

1. **2920 羊角精灵自身的纯黑描边/填色**（RGBA32；四角 alpha=0；内边缘 1–5px 的 mean luminance `0.5/0.0/0.0/0.0/1.9`，`dark_frac` `0.999/1.0/1.0/1.0/0.989`）。
2. **chibi 头/身/脚 atlas 的 baked 黑描边**（`charactercommander.ab` 的 initial a/b 页是 RGBA32，暗环约 3px；`alpha0` `0.587/0.755/0.664`；透明邻接像素近黑占比 `0.948–0.996`）。
3. **左上空槽卡片本身的黑色 UI 底**。

截图还抓到了 r22 已记录的进衣柜首帧双 chibi 现象（r23 复验中从 19:00:22 持续到 19:03:28，见 §6.1 issue 1）：两只 chibi 的描边把黑卡和角色连成一个 572×741 的大连通域。`career.png`（稳定页）同款 chibi 也有同样的硬黑投影/描边，说明不是衣柜独有。

### 4.3 为什么不做 alpha bleed

- **未改任何 CDN/清单/服务端/客户端文件**（`changed=[]`，`resVison` 保持 **190227**）。
- 判定不需要 alpha bleed：相关页透明邻接像素 **94.6%–100%** 为近黑（character initial a_1/a_3/a_5 为 0.948–0.996，class29 Commander_2920_1 为 0.998），这是当前 `Spine/SkeletonGhost` 着色器 `rgb *= a` + `Blend One/OneMinusSrcAlpha` 预乘混合的正确输入；alpha bleed 会把 RGB 填进透明区，在预乘混合下产生亮边，反而制造新缺陷。
- 四角 alpha 均为 0；没有发现「透明边被写成 alpha=255 + 黑 RGB」的缺陷。注意：alpha 审计中 `rgb_near_black_alpha_255_frac` 非零（Commander_2920_1 `0.0625`、Commander_3640_2 `0.0038`、initial a_1 `0.036`），这些是不透明区的近黑像素，不构成该缺陷。
- CLASS11 prefab 的 `skeletonDataAsset` 已解析；manifest 对应资产行 `hashCode`/`hasCodes` 已存在，无需补条目；`character_commander` manifest hash 与磁盘一致（`verify_manifest_full` 6321/6321 全绿）。
- `resource_commander_class36` 的 `Commander_3640_2` 是 DXT5、356×376，四角 alpha=0，`alpha0=0.678`，d1 mean luminance `131.7`、`dark_frac 0.146`；它的黑边程度远低于 2920 羊角，不是主因。

### 4.4 证据命令（移交原文）

1. `python tools/dump_bundle_shaders.py "server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab"`
   → `== f573...charactercommander.ab (5932990 B); shader Spine/SkeletonGhost platforms=[5] raw=7468`
2. `python tools/dump_manifest.py server/data/cdn/ResConfigLocal --grep commander --limit 40`
   → BUNDLE `character_commander` `6D-7F-6B-A4-E2-68-E0` 942 assets；`resource_commander_class11` `3E-4F-F0-B2-AA-B8-4B` 9 assets；`resource_commander_class29` `B5-6F-EB-65-DD-19-A0` 6 assets；`resource_commander_class36` `AC-50-13-9F-00-5D-C0` 6 assets；并列出 `CLASS11/Head1.prefab`、`CLASS29/HeadAcco/Commander_2920_1.png`、`CLASS36/BodyAcco/Commander_3640_2.png` 等 ASSET 行
3. `python tools/verify_manifest_full.py`
   → `resVison=190227; 磁盘包 6321 个; == 查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0 (18s); sizeOriginal==磁盘 6321 条`
4. UnityPy 只读解析 `resource_spine` 的 CLASS11 prefab：
   - `head1.skeletonDataAsset={m_FileID:8,m_PathID:4146270446108271824}`；`body1=-5633205943883351990`；`foot1=5335229519818762698`；
   - 在 `charactercommander.ab` 内逐一 HIT 为 `Commander_01_initial_a_1_SkeletonData` / `_a_3_` / `_a_5_`；
   - `head2/body2/foot2` → `Commander_01_initial_b_1/b_3/b_5_SkeletonData`（同样 HIT）；
   - manifest 中 a_1/a_3/a_5 资产行 `hashCode=490022/489978/490000`，`hasCodes` 各 6 项。
5. alpha 解码（`docs/shots_r23/atlas_alpha_audit.json`、`docs/shots_r23/commander_class_alpha_audit.json`）：
   - class29/Commander_2920_1 682×592 RGBA32：四角 alpha=0，`alpha0=0.873`，bands d1..5 lum `0.5/0.0/0.0/0.0/1.9`、dark_frac `0.999/1.0/1.0/1.0/0.989`；
   - class36/Commander_3640_2 356×376 DXT5：四角 alpha=0（`[90,10,13,0]` 等），`alpha0=0.678`，d1 lum `131.7`、dark_frac `0.146`；
   - charactercommander initial a_1/a_3/a_5：RGBA32，四角 alpha=0，`alpha0=0.587/0.755/0.664`，暗环约 3px（美术黑描边），透明邻接像素近黑占比 `0.948–0.996`。
6. 视觉比对：抽出的 `Commander_2920_1/_2` 就是画面两只羊角；`Commander_3640_2` 就是橙色猫气球；`Commander_01_initial_a_1/a_3` 就是画面红大衣/发型。`career.png`（稳定页）同款 chibi 也有同样的硬黑投影/描边。
7. 瞬态依据：`docs/WORKFLOW_FIX_REPORT_14.md:60` 与 `:461` 记录「进入衣柜约 4s 的首帧有两个 chibi……约 2s 后自行消失」。
8. `python tools/analyze_black_frame.py career.png` → thr30 最大域 bbox `[0,0,540,747]`、fill `0.475`、meanRGB `[19.6,19.5,19.4]`，是 career 左栏的深色 UI 面板，说明大面积黑域本身可为正常 UI。

### 4.5 残余（移交原文）

1. **单帧衣柜截图无法区分稳定帧与首帧瞬态**；r22 报告记录双 chibi 约 2s 后消失。需在衣柜等 ≥4s 重拍稳定帧再跑 `analyze_black_frame`；若双 chibi 仍在，属客户端 UI 角色预览实例未销毁，不是 CDN 资源问题（下一步：客户端 prefab/lifecycle 排查）。
2. 5 个衣柜槽位显示 `--/--/--`，但 chibi 已穿 `1112/2920/1131/3640/1151`；槽位列表来源（服务端 uniform 列表/UI 数据形状）未排查，是另一条线。
3. 黑描边/羊角是美术本身；若产品要求去掉，需要改美术或 shader，不能靠 atlas alpha 修复。
4. 未做实机复验（按要求交给脚本）；本轮报告 §5 的实机复验是另一子任务，且未对黑框做修复后重拍。
5. 清单未改，未备份、未 `resVison+1`；只读分析产物新增在 `docs/shots_r23/`（`atlas_alpha_audit.json`、`commander_class_alpha_audit.json`、`atlas_pages/`、`commander_class_pages/`、`*_sheet.png`、`*_3x.png`），未改 CDN/清单/服务端/客户端。

### 4.6 执行者报告的问题（移交原文）

- 量测的 `frameBBox` 是「左上黑卡 + 两只 chibi 的描边」的并集，不是可修复的实心矩形；单帧把瞬态双 chibi 当成稳定态。
- 检测器只有 hollow/chibi 规则，无法区分烘进美术的黑描边和 DXT5 黑边；本次靠逐页 alpha 解码 + 资源定位拆开。
- 画面里偏移黑影的来源无法在没有运行时的情况下完全确证：HiddenPass 材质使用 `Hidden/Internal-StencilWrite`（frag 输出 `vec4(0,0,0,0)`，顶点无外扩），career 页同款 chibi 也有同样黑影，倾向美术/常规分层；若需确证，要运行时逐 renderer 关闭对比。
- 未落修复，`ok=false`；没有伪造任何 CDN/清单改动。

## 5. 实机复验

### 5.1 服务重启

- 重启前：`powershell Get-NetTCPConnection -LocalPort 80,443 -State Listen` → LocalPort 80/443 `OwningProcess=68696`。
- 停：`cmd //c stop_server.bat` → `stopped listener pid 68696`、`port 80/443 free`。
- 起：`cmd //c start_server.bat` → `[gfserver] ready: http://127.0.0.1 https://127.0.0.1 (pid 31084)`、`START_EXIT=0`。
- 重启后同一条 `Get-NetTCPConnection` → 80/443 `OwningProcess=31084`，pid 已变；复核补充 `StartTime=2026/11/3 18:53:27`，晚于 `handlers.py` mtime `18:36:55`。服务端当前以新代码运行在 pid 31084，**未停止**。
- `server_stdout.log` 重启前 `wc -c=5975671`；重启后新段 `tail -c +5975672 ... | wc -c` = `10378`；`... | grep -c -E "Traceback|Exception|ERROR"` = `0`。

### 5.2 冷启动

- `adb logcat -c` → `am force-stop com.sunborn.girlsfrontline.cn` → `am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity`（18:54:00）。
- `reverify_boot_01.png`：「点击屏幕开始 100.00%」；点击后 `reverify_boot_03.png`：「游戏开始/GAME START」；点 `(933,950)` 后 `reverify_main_01.png`：主界面，等级 **152**、钻石 **795**，无资源更新弹窗。
- 生涯页：主界面点 `(160,40)` → `reverify_career_01.png`，等级 152，五轴雷达有绿色填充。

### 5.3 每日/每周任务

- 主界面点 `(855,1020)` → `reverify_task_01.png`，绿色每日行可见 6 条：`0/50`、`0/8`、`0/5`、`0/2`、`0/6`、`0/4`。
- 向上滚动逐屏取证（`reverify_task_weekly_up1.png`、`reverify_task_weekly_03.png`、`reverify_task_scroll_02.png`、`reverify_task_weekly_02.png`、`reverify_task_weekly_bottom.png`）：橙色「每周要务」行依次为：

  1. 普通单位 `0/50`
  2. 首领单位 `0/1`
  3. 战斗胜利 `0/8`
  4. 灰域探查 `0/15`
  5. 军备扩建 `0/8`
  6. 后勤支援 `0/10`
  7. 模拟作战 `0/12`
  8. 前进营地 `0/5`
  9. 装扮采购 `0/1`
  10. 收归行动 `0/8`
  11. 未解锁·特别任务 `0/4`

  共 **11 条**；`reverify_task_weekly_bottom.png` 最后一行即特别任务，列表到底。
- `requests.log` 末尾 `-> 200 gw Index/Quest [handler] req='{}' resp=5977B`（两次，含打开与重开；`server/logs/requests.log:211989`、`:212004`）。
- 口径限制：`weeklyRows=11` 是滚动枚举出的全部橙色「每周要务」行去重数；单屏最多同时显示 6 行。若验收口径是「单屏可见行数」，该值为 **6**。
- `logcat` 中 `InitWeeklyQuest` 计数仍为 0、`InitDailyQuest=2`；该 `Debug.Log` 不是逐项打印（上一轮已记录同一现象），不能当列表行数，weekly 行数完全由截图枚举确认。
- 附（实机移交原文）：只读复核 `_quest_block(1793721600,5188)` → `refresh_count_elements=21 all_zero=True`；`_quest_block(1793721600,5189)` → `refresh_count_elements=11 all_zero=True`（与上一轮修复口径一致；该只读调用未改数据）。

### 5.4 生涯/衣柜

- 生涯：`reverify_career_01.png`（等级 152、五轴雷达有绿色填充）。
- 衣柜：点 `(310,985)` 进入，得到 `reverify_wardrobe_01/02/03.png`；`requests.log` 末尾 `-> 200 gw Dorm/Medal [handler] req='{"uid":"9900001"}' resp=2565B`（`server/logs/requests.log:212007`）。
- 三张衣柜截图均可见两个 chibi（上层眨眼、下层默认姿态），从 19:00:22 到 19:03:28 持续存在；r14 曾记录为进入约 4s 内出现、约 2s 后消失的瞬态（`docs/WORKFLOW_FIX_REPORT_14.md:60`、`:461`）。该现象与 `refresh_count` 修复无关，但与上一轮描述不完全一致，记录备查（复核 medium issue）。

### 5.5 黑框判定

- `python -I D:/claude/gf/.tmp/r22_wardrobe_check.py D:/claude/gf/docs/shots_r23/reverify_wardrobe_02.png D:/claude/gf/docs/shots_r23`
  - `solid_rects(fill>=0.85,area>=2000): 0`
  - `containment: chibi1 (120,270,360,550) hits NONE / chibi2 (330,621,326,431) hits NONE`
  - `maxcomp chibi1 fill 0.346 px 68426 / chibi2 fill 0.172 px 23822`
- `reverify_wardrobe_02.png` 目视：chibi 为彩色渲染、带沿轮廓的深色描边，没有包住 chibi 的实心近黑矩形框；`_zoom_chibi_upper.png`、`_zoom_chibi_lower.png` 为局部放大确认。
- 判定为 `frame=gone` 的依据是「没有实心矩形」：`fill>=0.85`、`area>=2000` 的近黑连通域为 0，chibi 区最大近黑连通域 fill 仅 `0.346/0.172`，且形态沿轮廓、非矩形包围。**不能表述为「完全无黑边」**：chibi 轮廓上仍有非矩形黑边/黑块（与第 14 轮记录的残余一致）。
- 黑框判定只有本轮单次截图 + 单阈值连通域量化，未与第 14 轮 `wardrobe.png` 做像素级差分；「gone」指本轮未检出实心矩形黑框，不是与历史基线的逐像素比较结论（复核 low issue 6）。

### 5.6 logcat

- `adb logcat -d -v threadtime > logcat_unity_reverify.txt`，**9735 行**；首行 `--------- beginning of main`，首个带时间戳行 `18:54:00.167`，末行 `19:03:51.830`；覆盖冷启动 → 任务面板 → 生涯 → 衣柜。
- 计数：
  - `grep -c -F "NullReferenceException"` = **0**
  - `grep -c -F "KeyNotFoundException"` = **0**
  - `grep -c -F "IndexOutOfRangeException"` = **0**
  - `grep -c -E "FATAL EXCEPTION"` = **0**
- 但 logcat 并非整体无异常（复核 low issue）：
  - `logcat_unity_reverify.txt:2832`：`18:55:11.780 ... SocketException: mono-io-layer-error (111)`（登录/资源下载阶段）；
  - `:5653`（18:55:33.401）与 `:7868`（18:59:31.581）：`[Error]请检查 CareerQuest list not exist id:0email id:1`；该句在 `logcat_unity_r23.txt`、`logcat_unity_repair4.txt`、`logcat_unity_reverify.txt` 中均为 2 次。
- 声明中的 NRE/KeyNotFound/IndexOutOfRange/FATAL 均为 0 属实，但这几条不属于这些类别，记录备查。

### 5.7 请求与进程

- `grep -n Index/Quest server/logs/requests.log | tail` 显示 reverify 段两条 `-> 200 gw Index/Quest [handler] req='{}' resp=5977B`（`:211989`、`:212004`），末尾 `-> 200 gw Dorm/Medal ... resp=2565B`（`:212007`）。
- `Get-NetTCPConnection -LocalPort 80,443 -State Listen` 当前 `OwningProcess=31084`、`StartTime=2026/11/3 18:53:27`（晚于 `handlers.py` mtime `18:36`）。
- `server_stdout.log` 从字节 5975672 起的新段以启动行开头，`tail -c +5975672 ... | grep -c -E "Traceback|Exception|ERROR"` = `0`。

### 5.8 截图文件名清单（移交）

```
D:/claude/gf/docs/shots_r23/reverify_boot_01.png
D:/claude/gf/docs/shots_r23/reverify_boot_03.png
D:/claude/gf/docs/shots_r23/reverify_main_01.png
D:/claude/gf/docs/shots_r23/reverify_task_01.png
D:/claude/gf/docs/shots_r23/reverify_task_weekly_up1.png
D:/claude/gf/docs/shots_r23/reverify_task_weekly_03.png
D:/claude/gf/docs/shots_r23/reverify_task_scroll_02.png
D:/claude/gf/docs/shots_r23/reverify_task_weekly_02.png
D:/claude/gf/docs/shots_r23/reverify_task_weekly_bottom.png
D:/claude/gf/docs/shots_r23/reverify_career_01.png
D:/claude/gf/docs/shots_r23/reverify_wardrobe_01.png
D:/claude/gf/docs/shots_r23/reverify_wardrobe_02.png
D:/claude/gf/docs/shots_r23/reverify_wardrobe_03.png
D:/claude/gf/docs/shots_r23/_zoom_chibi_upper.png
D:/claude/gf/docs/shots_r23/_zoom_chibi_lower.png
```

目录实际有 151 个文件（含 `reverify_task_weekly_01.png`、`reverify_boot_02.png`、`reverify_main_02.png` 等过程帧，以及黑框分析裁图/JSON）；上表只列移交清单中的 15 张。按任务约定，目录会在报告写完后删除，报告保留文件名。

### 5.9 实机执行者的口径与限定

- 实机执行者声明「本轮只重启服务端并实机复验，未修改任何代码或资源」。这句话应限定为**实机子任务本身**未改文件；周常子任务已修改 `server/handlers.py`、`tools/career_audit.py`（changed 列表；`handlers.py` mtime `18:36:55`），服务端进程 `18:53:27` 启动，晚于 mtime，故实机加载的是新代码。
- 黑框状态沿用第 14 轮 shader 换装结果，实机子任务没有对客户端/清单做任何变更，也没有复跑 `manifest_diff`；复核另跑了 `manifest_diff`，见 §6.1 issue 2。

## 6. 独立复核

**结论：`approved=true`。** 复核接受本轮周常修复，但不认为所有问题已关闭：2 个 medium、5 个 low 仍开放。

### 6.1 Issues

| # | 严重度 | 问题 | 复核证据 |
|---|---|---|---|
| 1 | medium | 衣柜截图同时存在两个 chibi（上小下大），从 19:00:22 持续到 19:03:28（>3 分钟），与 r14「约 2s 后消失的瞬态」不一致；本轮 `refresh_count` 改动未触碰客户端/资源，复核判断为既有客户端实例生命周期问题（未做运行时确证），但用户可见，未修复 | `reverify_wardrobe_01/02/03.png`（mtime 19:00-19:03）三张均有两只 chibi；`docs/shots_r23/wardrobe.png`（17:06 基线）同样有两只；`docs/WORKFLOW_FIX_REPORT_14.md:60`、`:461` 记录为约 4s 内出现、约 2s 后消失 |
| 2 | medium | `manifest_diff` 门槛仍是 FAIL（`resVison 190226→190227`，1 个 fileHash changed，工具明确输出 `do not serve this manifest`）；与本轮 `verify_manifest_full` 全绿不矛盾，但它是清单发布门槛；该变化是 r14 shader 换装遗留，本轮未改 CDN/清单，也不是本轮新增回归 | `python tools/manifest_diff.py --old server/data/cdn/ResConfigLocal.pre_shaderswap.bak --new server/data/cdn/ResConfigLocal` → `entries: 6321 -> 6321`、`WARN: 1 size changed (e.g. charactercommander)`、`CRITICAL: 1 fileHash changed (e.g. charactercommander)`、`VERDICT: FAIL -- do not serve this manifest`、`MANIFEST_DIFF_EXIT=1`；CDN 包 mtime 11:42、handlers.py mtime 18:36 |
| 3 | low | `career_audit` 的 `62 passed` 是在 `GF_AUDIT_SKIP_CLAIM=1` 下取得的只读断言结果；`QuickGetQuestsResourceInMails` 领奖链路的 4 项检查被跳过，因此「全 PASS」应限定为 62 项只读断言，未覆盖领奖端点 | `GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py` → `62 passed, 0 failed`、`CAREER_AUDIT_EXIT=0`；输出含 `SKIP 按 GF_AUDIT_SKIP_CLAIM=1 跳过领奖（会写邮件/账本）`；`tools/career_audit.py:224-252` 显示跳过分支 |
| 4 | low | home 的 weekly 仍是 `refresh_count="0"` 而 `weekly_quest_list` 有 11 个 id（`handlers.py:21861`），与 Index/Quest 的 11 个 `0` 不一致；官方样本 `samples.json` 同样把该行 `refresh_count` 写成 `"0"`，本轮 home→Quest 实测无异常，故不是缺陷；但若未来有客户端路径直接按下标消费 home weekly 的 `refresh_count`，仍有同类越界风险 | 直接 import handlers 打印：`home weekly refresh_count= '0' weekly_quest_list n= 11`；`server/samples/samples.json:248190-248205` 的官方 weekly 行是 `"refresh_count": "0"` + `"weekly_quest_list": "1,2,...,11"`；`server/handlers.py:21861` 与 `21893` |
| 5 | low | 衣柜 5 个槽位显示 `--/--/--`，而 chibi 已穿着 `1112/2920/1131/3640/1151` 的部件；槽位列表的数据来源未排查，属另一条线，未确认是显示规则还是服务端 uniform 数据缺失 | `reverify_wardrobe_02.png`：画面 5 张卡均为 `--/--/--`，同时 chibi 有羊角/猫气球/红大衣；黑框测量移交记 4 个（见 §3.1），两处计数不一致；上一轮 residual 第 2 条已记为未排查项 |
| 6 | low | 黑框判定是单次截图 + 近黑连通域量化，未与 r14 基线做像素级差分；r14 报告引用的 `docs/shots_r22/wardrobe.png` 当前不存在（整个 `shots_r22` 目录缺失），历史基线不可复现；复核额外跑了 hollow 规则并用 `docs/shots_r23/wardrobe.png`（17:06）做视觉对照，结论仍成立，但证据链有缺口 | `ls docs/shots_r22` → `No such file or directory`；`docs/WORKFLOW_FIX_REPORT_14.md:51` 引用 `docs/shots_r22/wardrobe.png`；复核 import `tools/analyze_black_frame.py` 并将 OUTDIR 指向临时目录，对 `reverify_wardrobe_02.png` 分析 → `thr 30/45/60/75 hollow_frames []`；`docs/shots_r23/wardrobe.png`（17:06）与 reverify 截图同样无矩形框、同样两只 chibi |
| 7 | low | logcat 并非整体无异常：18:55:11 有 1 次 `SocketException: mono-io-layer-error (111)`（登录/资源下载阶段），另有客户端 `[Error]请检查 CareerQuest list not exist id:0email id:1`（18:55:33、18:59:31 各一次，r23/repair4 日志同样各 2 次）；声明中的 NRE/KeyNotFound/IndexOutOfRange/FATAL 均为 0 属实，但这几条不属于这些类别，记录备查 | `logcat_unity_reverify.txt:2832` `SocketException: mono-io-layer-error (111)`；`:5653`、`:7868` `CareerQuest list not exist id:0email id:1`；`grep -c` 该句在 `logcat_unity_r23.txt`/`logcat_unity_repair4.txt`/`logcat_unity_reverify.txt` 均为 2 |

### 6.2 复核实际执行的检查（`checked`）

1. **weekly 块形状**（直接 import handlers 只读调用）：`_weekly_block` 返回 11 键 `id/user_id/refresh_count/weekly_quest_pool/weekly_quest_list/accomplish_quest_list/locked_quest_list/end_time/weekly_accumulation/progress/weekly_progress`；`refresh_count` 11 个元素 `'0,0,0,0,0,0,0,0,0,0,0'`，两个列表各 11，`locked_quest_list=11`，`end_time` 为字符串，无 `daily_quest_list`/`daily_quest_pool`，`progress=41` 键；`_quest_block(5188)` 21 个 id/21 个 `refresh_count`；`index_quest` 的 daily=21、weekly=11；`home` 的 weekly 列表 11、`refresh_count='0'`。
2. **career_audit**：`GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py` → `62 passed, 0 failed`、`CAREER_AUDIT_EXIT=0`；`[Index/Quest]` 段 weekly `weekly_quest_list`/`weekly_quest_pool`/`locked_quest_list` numeric csv、`end_time` numeric str、has `weekly_accumulation`、has no `daily_quest_list`、ids==5189 identity、progress keyed by 5189.type、official 41 keys、`weekly_progress==progress` 全部 PASS。
3. **verify_manifest_full**：`python tools/verify_manifest_full.py` → `resVison=190227`、`磁盘包 6321 个`、`ok=6321 mismatch=0 miss=0 ambig=0 err=0`、`VERIFY_MANIFEST_EXIT=0`。
4. **语法**：`python -X pycache_prefix=C:/Users/molt/AppData/Local/Temp/r23_review_pycache -m py_compile server/handlers.py tools/career_audit.py` → `PY_COMPILE_EXIT=0`；执行前后 repo 内两个 `.pyc` 的 mtime 未变（18:49:27）。
5. **实机周常列表**：逐张查看 `reverify_task_01`（6 条绿色每日行 `0/50、0/8、0/5、0/2、0/6、0/4`）、`weekly_up1`、`weekly_03`、`scroll_02`、`weekly_02`、`weekly_bottom`；去重数出 11 条橙色每周行：普通单位 `0/50`、首领单位 `0/1`、战斗胜利 `0/8`、灰域探查 `0/15`、军备扩建 `0/8`、后勤支援 `0/10`、模拟作战 `0/12`、前进营地 `0/5`、装扮采购 `0/1`、收归行动 `0/8`、未解锁·特别任务 `0/4`；bottom 截图的最后一行即特别任务，列表到底。
6. **无 NRE**：`grep -c -F NullReferenceException logcat_unity_reverify.txt`=0、`KeyNotFoundException`=0、`IndexOutOfRangeException`=0、`grep -c -E "FATAL EXCEPTION"`=0；文件 9735 行，首个带时间戳行 `18:54:00.167`（首行是 `--------- beginning of main`），末行 `19:03:51.830`，覆盖冷启动→任务→生涯→衣柜。
7. **异常计数口径**：`grep -c InitWeeklyQuest`=0、`InitDailyQuest=2`；与截图 11 行不符，证明该 `Debug.Log` 不是逐项计数，不能当行数。r23 改前崩溃栈在 `docs/shots_r23/logcat_unity_r23.txt:4707-4723`（`DailyQuestOverallInfo.GetRefreshCount` / `DailyWeekItem.get_CanRefresh` / `DWQuestLableCtrl.InitDailyQuest`，伴随 `refresh_count '0'` + 21 个 daily id），与修复后 21/11 个 `0`、0 次 `IndexOutOfRange` 形成因果闭环。
8. **请求与进程**：`grep -n Index/Quest server/logs/requests.log | tail` 显示 reverify 段两条 `-> 200 gw Index/Quest [handler] req='{}' resp=5977B`（`:211989`、`:212004`），末尾 `-> 200 gw Dorm/Medal ... resp=2565B`（`:212007`）；`Get-NetTCPConnection -LocalPort 80,443 -State Listen` 当前 `OwningProcess=31084`、`StartTime=2026/11/3 18:53:27`（晚于 `handlers.py` mtime `18:36`）；`server_stdout.log` 从字节 5975672 起的新段以启动行开头，`tail -c +5975672 ... | grep -c -E "Traceback|Exception|ERROR"`=0。
9. **衣柜黑框**：`python -I D:/claude/gf/.tmp/r22_wardrobe_check.py D:/claude/gf/docs/shots_r23/reverify_wardrobe_02.png <temp>` → `solid_rects(fill>=0.85,area>=2000): 0`、`chibi1 hits NONE / chibi2 hits NONE`、`maxcomp fill 0.346 px 68426 / 0.172 px 23822`；另以 `tools/analyze_black_frame.py` 的 hollow 规则（OUTDIR 指向临时目录）对同一图跑 th=30/45/60/75 → `hollow_frames []`，中心连通域 fill≈0.82 非 hollow。目视确认无包住 chibi 的实心/空心矩形框；轮廓仍有非矩形深色描边，且两只 chibi 并存。
10. **官方样本与代码定位**：`server/handlers.py:21795` `_refresh_count_csv`，`:21835` daily、`:21893` weekly 使用；`:21861` home weekly 仍为 `'0'`；`server/samples/samples.json:248190-248205` 官方 weekly 行同样是 `refresh_count '0'` + 11 个 id；`tools/career_audit.py:103-160` 的 daily 断言保留、weekly 改为 weekly 形状断言。
11. **manifest_diff（补充门槛，非最终验收清单项）**：`python tools/manifest_diff.py --old server/data/cdn/ResConfigLocal.pre_shaderswap.bak --new server/data/cdn/ResConfigLocal` → `resVison 190226->190227`、WARN 1 size changed、CRITICAL 1 fileHash changed、`VERDICT FAIL`、exit 1；为第 14 轮 shader 换装既有变化，本轮未改清单。
12. **冷启动流程**：查看 `reverify_boot_01`（点击屏幕开始 100.00%）、`reverify_boot_03`（游戏开始/GAME START）、`reverify_main_01`（等级 152、钻石 795），无资源更新弹窗；生涯 `reverify_career_01` 显示等级 152、雷达绿色填充。

### 6.3 复核结论的口径

`approved=true` 表示复核接受本轮周常修复，不表示 §6.1 的 7 个 issue 已关闭。特别是 issue 1（双 chibi 持续）和 issue 2（`manifest_diff` FAIL）仍开放；前者是用户可见异常，后者是清单发布门槛。

## 7. 确定性判定 vs 仅凭判断

### 7.1 确定性判定（有命令输出/代码/截图直接支持）

| 判定 | 依据 | 执行者 |
|---|---|---|
| `Index/Quest` weekly 返回 11 键，`refresh_count` 11 个 `0`，两个列表各 11，`end_time` 为字符串，无 `daily_*`，`progress=41` 键 | 复核直接 import handlers 只读调用；`server/handlers.py:21871-21902` | 复核 |
| daily 5188 为 21 个 id / 21 个 `refresh_count`；`index_quest` daily=21、weekly=11 | 复核直接 import handlers；`server/handlers.py:21835`、`:21928` | 复核 |
| 实机每周要务 11 行，每日行 6 行 | 截图逐张枚举；§5.3 的 11 个行名 | 实机 |
| `NullReferenceException` / `KeyNotFoundException` / `IndexOutOfRangeException` / `FATAL EXCEPTION` 均为 0 | `grep -c` 四个计数；logcat 9735 行 | 实机 + 复核 |
| 服务端从 pid 68696 重启为 31084，新进程 18:53:27 启动 | `Get-NetTCPConnection`、`stop_server.bat`、`start_server.bat`、`StartTime` | 实机 + 复核 |
| `verify_manifest_full` 6321/6321 全绿，`resVison=190227` | 命令输出 `ok=6321 mismatch=0 miss=0 ambig=0 err=0`、exit 0 | 复核 |
| `py_compile` 两个文件通过 | 周常 `EXIT=0`；复核 `PY_COMPILE_EXIT=0` | 周常 + 复核 |
| 黑框在 th=30/45/60/75 下为 10/6/6/6 个域，hollow 全空 | `wardrobe_blackframe.json`；`tools/analyze_black_frame.py` | 黑框测量 |
| `thr30_205` bbox `[82,311,572,741]`、fill `0.1619`、mean `[16.63,16.09,15.9]`；chibi 裁切 thr45 域原图 `[330,620,320,430]`、fill `0.2069` | `wardrobe_blackframe.json`、`wardrobe_chibi_crop_blackframe.json` | 黑框测量 |
| CLASS11 三个 `skeletonDataAsset` path_id 在 `charactercommander.ab` 内 HIT；manifest 资产行 hashCode/hasCodes 非空 | UnityPy 只读解析 + `dump_manifest.py` | 黑框修复 |
| 2920/3640/initial 页的 alpha 数值、暗环、透明邻接近黑占比 | `atlas_alpha_audit.json`、`commander_class_alpha_audit.json` | 黑框修复 |
| `career_audit` 62 passed / 0 failed（只读口径） | `GF_AUDIT_SKIP_CLAIM=1 python tools/career_audit.py` | 复核 |
| `manifest_diff` FAIL（190226→190227，1 fileHash changed） | 命令输出 + `MANIFEST_DIFF_EXIT=1` | 复核 |

### 7.2 仅凭判断/需补证（不能当确定性结论）

| 判断 | 为什么不是确定性 | 需要什么补证 |
|---|---|---|
| 黑框是「chibi 美术粗黑描边/硬投影」，不是 UI 空心框或 DXT5 alpha 缺陷 | 由 alpha 解码 + 资源定位 + 视觉比对推出；没有运行时逐 renderer 关闭对比，也没有对 `HiddenPass` 做运行时验证 | 运行时逐 renderer 关闭/替换材质对比；或在稳定帧上做像素级基线差分 |
| 双 chibi 是「瞬态」还是「稳定残留」 | r14 记录约 2s 后消失；r23 三张截图持续 >3 分钟。单帧/短窗口无法区分「稳定帧」与「尚未销毁的预览实例」 | 在衣柜等 ≥4s 重拍稳定帧；查客户端 prefab/lifecycle、UI 角色预览实例销毁路径 |
| 周常崩溃的根因是 `refresh_count` 长度不足 | 有崩溃栈 + 改前 `refresh_count="0"` + 21 个 id + 改后 21/11 个 0、0 次越界的因果链；但没有做「只回滚 refresh_count、保留 weekly 形状」的 A/B 隔离 | 回滚单因素复现；或对客户端 `GetRefreshCount` 做运行时断点/日志 |
| 周常 weekly 形状修复是 `Index/Quest` NRE 的唯一原因 | 与 `refresh_count` 改动同轮落地；r14 NRE 栈在 `InitData`，但本轮没有单独回滚形状验证 | 单因素回滚 weekly 形状；保留 refresh_count 修复 |
| 「frame=gone」等于黑框问题解决 | 只证明本轮截图没有 `fill>=0.85`、`area>=2000` 的实心矩形；chibi 轮廓仍有非矩形黑边/黑块，且未与 r14 基线做像素差分 | 与稳定基线做逐像素差分；定义「gone」的验收阈值 |
| 衣柜 5 个槽位 `--/--/--` 是显示规则问题还是服务端 uniform 数据缺失 | 只看到 UI 现象，未查数据来源 | 查 `Dorm/Medal` 响应、客户端槽位绑定、服务端 uniform 列表 |
| home weekly `refresh_count="0"` 未来会不会越界 | 本轮 home→Quest 实测无异常；官方样本同形；但没有覆盖所有消费路径 | 对 home weekly 的每个客户端消费点做下标审计；或统一改为按列表长度生成 |
| `0x2ec2c7c` 是 `InitData` 的什么位置 | 符号表入口是 `0x2ec29cc`，注释写 `0x2ec2c7c`（+0x2b0）；未反汇编确认 | 对 `InitData` 做反汇编/运行时断点，确认 `0x2ec2c7c` 的指令语义 |
| `manifest_diff` FAIL 是否必须阻塞发布 | 工具明确 `do not serve`，但这是 r14 遗留的 shader 换装变化；本轮没有决策权限 | 由发布owner决定是否接受该 fileHash 变化，或补一次合规的清单发布流程 |
| logcat 的 `SocketException` / `CareerQuest list not exist` 是否与本周常修复相关 | 时间点在登录/资源下载和生涯页，计数与 r23/repair4 相同；未做根因分析 | 分别查网络层重试和 CareerQuest 列表数据源 |

## 8. 未覆盖项

1. **`career_audit` 全量断言未在真实数据上由周常执行者运行**：按任务第 5 条只跑了 `py_compile`；复核虽跑出 `62 passed, 0 failed`，但那是只读口径，且由复核而不是周常执行者运行。
2. **领奖链路未覆盖**：`GF_AUDIT_SKIP_CLAIM=1` 跳过 `QuickGetQuestsResourceInMails` 的 4 项检查（`tools/career_audit.py:224-252`），未验证写邮件/账本、幂等和 `career_mail_ids`。
3. **「5189.type ⊆ 官方 41 键」前提**：周常执行者引自 `docs/WORKFLOW_FIX_REPORT_14.md:294`，本次未运行复核；独立复核的直接 import 显示 weekly progress 恰为 41 键，`career_audit` 的 `weekly progress keyed by 5189.type` 全部 PASS，两者合起来间接覆盖了它；但没有独立审计 5189 表数据。
4. **黑框没有运行时逐 renderer 证据**：没有在实机上关闭 `HiddenPass`/替换材质逐个 renderer 对比；「偏移黑影是美术/常规分层」仍是倾向性判断。
5. **黑框没有稳定帧重拍**：衣柜只截了单帧（以及 19:00-19:03 的三张），没有等 ≥4s 后重拍并重新跑 `analyze_black_frame`；双 chibi 仍在，无法区分瞬态/稳定残留。
6. **黑框没有与 r14 基线做像素级差分**：`docs/shots_r22/` 整个目录缺失，`docs/WORKFLOW_FIX_REPORT_14.md:51` 引用的 `docs/shots_r22/wardrobe.png` 不可复现；本轮只用 `docs/shots_r23/wardrobe.png`（17:06）做视觉对照。
7. **黑框修复未落盘**：`ok=false`、`changed=[]`；2920 羊角、CLASS11 atlas 黑描边、左上黑卡都是美术/UI 本身，未改任何资源。若产品要求去掉，需要美术或 shader 决策。
8. **衣柜槽位 `--/--/--` 未排查**：5 个槽位显示空，但 chibi 已穿 `1112/2920/1131/3640/1151`；数据来源（服务端 uniform 列表/UI 数据形状）未知。
9. **home weekly `refresh_count="0"` 未修**：与 Index/Quest 的 11 个 `0` 不一致；官方样本同形，本轮实测无异常，但存在同类越界风险。
10. **`manifest_diff` 未解决**：`VERDICT: FAIL -- do not serve this manifest`；这是 r14 shader 换装遗留，本轮未改 CDN/清单，也没有做发布决策。
11. **logcat 杂项异常未根因**：`SocketException: mono-io-layer-error (111)` 1 次、`CareerQuest list not exist id:0email id:1` 2 次；不属于 NRE/KeyNotFound/IndexOutOfRange/FATAL，但仍是异常。
12. **没有 A/B 单因素隔离**：weekly 形状与 `refresh_count` 同轮改动，未分别回滚验证；「根因」是因果链推断，不是受控实验。
13. **客户端 `InitData` 地址未反汇编确认**：`0x2ec29cc`（符号表入口）与 `0x2ec2c7c`（注释）并列，未确认后者指令语义。
14. **只在一台模拟器上复验**：`emulator-5554`，1920×1080；未覆盖其他分辨率/设备/客户端版本。
15. **没有重跑门槛**：本报告撰写时未执行 `py_compile`、`career_audit`、`verify_manifest_full`、`manifest_diff` 或实机步骤；所有门槛数字来自给定 JSON 和复核记录。
16. **截图目录将删除**：`D:/claude/gf/docs/shots_r23/` 会在报告写完后由后续流程删除；本报告保留文件名，但原始像素/JSON 不再可长期复核。
17. **没有 git diff**：本仓库不是 git 仓库，`handlers.py` 的具体改动范围由 changed 列表、mtime 和代码现状推断；无法给出逐行 diff。
18. **`weeklyRows=11` 的口径**：是滚动枚举的去重行数，单屏最多 6 行；若验收要求「单屏可见行数」，应记 6，两种口径需在验收表中明确。

## 9. 文件变更清单

### 9.1 本轮源码/配置变更

| 路径 | 变更 | 证据 |
|---|---|---|
| `D:/claude/gf/gfserver/server/handlers.py` | 修改：新增 `_refresh_count_csv`（`:21795-21808`）；`_quest_block` 使用它（`:21835`）；`_weekly_block` 返回 11 键 weekly 形状并按列表长度生成 `refresh_count`（`:21871-21902`）；`index_quest` 接线 `_weekly_block`（`:21928`） | 周常 changed 列表；`stat` mtime `2026-11-03 18:36:55`；文件核对行号 |
| `D:/claude/gf/gfserver/tools/career_audit.py` | 修改：weekly 断言改为 weekly 形状（`:113-130`）；daily 断言保留（`:104-111`）；identity/progress/41 键断言保留（`:132-160`） | 周常 changed 列表；`stat` mtime `2026-11-03 17:05:02`；文件核对行号 |

### 9.2 未变更项

| 路径/对象 | 状态 | 证据 |
|---|---|---|
| `D:/claude/gf/gfserver/server/data/cdn/ResConfigLocal` | 未改；`resVison=190227` | 黑框修复 `changed=[]`；mtime `2026-11-03 11:42`；`verify_manifest_full` 全绿 |
| `D:/claude/gf/gfserver/server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab` | 未改；shader `Spine/SkeletonGhost`、raw 7468、platforms `[5]` | 黑框修复 `changed=[]`；`dump_bundle_shaders` 移交 |
| 客户端 APK / `gfserver/client/` | 未改 | 黑框修复 `changed=[]`；实机执行者声明未改客户端 |
| 服务端/客户端源码（除上表两个文件） | 本轮 changed 列表未列其他源码；未做全仓 diff | 黑框修复 `changed=[]`；实机执行者声明未改；`changed` 列表只列 `handlers.py`、`career_audit.py` |

### 9.3 自检副作用

| 路径 | 说明 |
|---|---|
| `D:/claude/gf/gfserver/server/__pycache__/` | `py_compile` 生成的字节码缓存；源码之外无改动 |
| `D:/claude/gf/gfserver/tools/__pycache__/` | 同上 |

### 9.4 证据产物

| 路径 | 说明 |
|---|---|
| `D:/claude/gf/docs/shots_r23/wardrobe.png` | 衣柜截图（1920×1080，17:06） |
| `D:/claude/gf/docs/shots_r23/wardrobe_blackframe.json` | 黑框测量 JSON（th=30/45/60/75 的 components/hollow/bbox/fill/mean/edge coverage） |
| `D:/claude/gf/docs/shots_r23/wardrobe_chibi_crop.png` / `wardrobe_chibi_crop_blackframe.json` | 左下 chibi 裁切及同工具结果（thr45 单域 `[330,620,320,430]`、fill `0.2069`） |
| `D:/claude/gf/docs/shots_r23/selftest_hollow.json` / `selftest_solid.json` | 空心框/实心矩形判据自检 |
| `D:/claude/gf/docs/shots_r23/atlas_alpha_audit.json` / `commander_class_alpha_audit.json` | alpha 解码审计 |
| `D:/claude/gf/docs/shots_r23/logcat_unity_r23.txt` | r23 改前崩溃 logcat（`4707-4723`、`5728-5743`） |
| `D:/claude/gf/docs/shots_r23/logcat_unity_reverify.txt` | 复验 logcat（9735 行，18:54:00.167–19:03:51.830） |
| `D:/claude/gf/docs/shots_r23/reverify_*.png`（移交清单 15 张见 §5.8；目录另有过程帧） | 实机复验截图 |
| `D:/claude/gf/docs/shots_r23/_zoom_chibi_upper.png` / `_zoom_chibi_lower.png` | chibi 局部放大 |
| `D:/claude/gf/docs/shots_r23/wardrobe_thr*_2x.png` 等 | 黑框测量 2× 裁图 |

> 按任务约定，`D:/claude/gf/docs/shots_r23/` 会在报告写完后删除；本报告保留文件名清单。`docs/shots_r22/` 当前不存在（复核 `ls` 报 `No such file or directory`），r14 的基线截图不可复现。

### 9.5 报告文件

| 路径 | 说明 |
|---|---|
| `D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_15.md` | 本报告（gfserver 侧） |
| `D:/claude/gf/docs/WORKFLOW_FIX_REPORT_15.md` | 本报告（顶层 docs 侧，内容相同） |

## 附录 A：撰写本报告时的只读核对

以下命令由本报告撰写者实际执行，仅用于核对行号/键数/mtime/截图尺寸/JSON 字段，**不包含**门槛重跑或实机操作：

- `sed -n '21780,21910p' server/handlers.py`、`awk 'NR>=21887 && NR<=21940'`：核对 `_refresh_count_csv`、`_quest_block`、`_weekly_block`、`index_quest` 行号与 11 键返回字典。
- `sed -n '90,170p' tools/career_audit.py`、`awk 'NR>=104 && NR<=140'`：核对 weekly/daily 断言位置。
- `grep -n "DailyWeekQuestCtrl::InitData" gfport/port/out/symmap.tsv`：得到 `41618:DailyWeekQuestCtrl::InitData ... 0x2ec29cc 0x538`。
- `stat -c '%y %n' server/handlers.py tools/career_audit.py server/data/cdn/ResConfigLocal`：得到 mtime `18:36:55` / `17:05:02` / `11:42:28`。
- `python -I` 读取 `wardrobe_blackframe.json`、`wardrobe_chibi_crop_blackframe.json`、`selftest_hollow.json`、`selftest_solid.json`、`commander_class_alpha_audit.json`、`atlas_alpha_audit.json`：核对 components/hollow/bbox/fill/alpha 字段。
- `python -I` 用 PIL 读取 `reverify_*.png` / `wardrobe.png`：确认 1920×1080。
- `wc -l` / `head` / `tail` / `grep` `logcat_unity_reverify.txt`：确认 9735 行、起止时间、异常行号。
- `grep -n "Index/Quest\|Dorm/Medal" server/logs/requests.log | tail`：确认 `:211989`、`:212004`、`:212007` 的响应大小。

> 本报告没有重新执行 `py_compile`、`career_audit`、`verify_manifest_full`、`manifest_diff` 或任何实机命令；这些结果以给定 JSON 与复核记录为准。周常执行者按任务第 5 条未运行 `career_audit`（只读版也不由其运行）。
