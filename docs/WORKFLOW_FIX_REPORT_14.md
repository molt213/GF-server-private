# WORKFLOW_FIX_REPORT_14

- 日期：2026-11-03
- 轮次：第 14 轮（实机会话 **r22**；服务端重启后 pid 18976）。本文件覆盖 14:06 的 r21b 旧版。
- 范围：① 指挥官 `charactercommander` chibi 黑框的 shader 换装与实机判定；② 生涯 career / 等级 / 雷达的客户端契约与服务端实现；③ home `weekly.progress` 键空间返修；④ 静态门槛、实机复验、独立复核与未覆盖项。
- 证据口径：标「移交原文」的内容来自本轮工作流移交的取证 JSON；标「本次复跑」的是撰写本报告时在 `D:/claude/gf/gfserver` 实际执行的命令。截图目录 `D:/claude/gf/docs/shots_r22/`（本次 `ls -la` 复核：25 个文件）。

## 1. 结论

1. **指挥官黑框（shader 换装 + 实机）：shader 已换装，实机未检出黑矩形框。** `charactercommander.ab` 的唯一 Shader 现为 `Spine/SkeletonGhost`（platforms=[5]，raw=7468 B，与 APK `globalgamemanagers.assets.split0` 的 path_id=11 字节一致），清单 `resVison=190227`、6321 条全绿；r22 衣柜截图在 th=40/50/60/80 四档下均无包住 chibi 的实心近黑矩形，但轮廓仍有非矩形黑块/黑边（chibi 区最大近黑连通域 fill 0.118 / 0.169）。
2. **生涯 career / 等级 / 雷达（已同步）：契约已按客户端消费形状落地，实机可读。** career 是响应根对象上的 dict；`career_quest_grade` 在 Index/Quest 与 Index/listTodo 为 array、在 Index/home 为 dict；实机生涯页读出等级 152、认证码 9900001、主线完成率 93.9%、五轴雷达均有非零绿色填充，生涯任务节点「轻锐小队 I」显示 0/2 与两条任务行 0/1、0/5。
3. **home `weekly.progress` 键空间（已修，KeyNotFoundException=0）：** `_weekly_row` 的 progress 恰为官方 41 个 type 键（无 identity 数字键），r22 logcat 的 `KeyNotFoundException` 计数为 **0**（r21 为 2）。

> 口径说明：上述三句是工作流对本轮的结论口径。阻断项仍在客户端侧——点开「每周事务」时 `DailyWeekQuestCtrl.InitData` 抛 NullReferenceException（`docs/shots_r22/logcat_unity_r22.txt:5046` 与 `:5057`，同一异常双写；列表空白、活跃度 0），`CareerQuest list not exist` 仍有 1 次（同文件 `:4312`）；独立复核因此 `approved=false`。详见 §6、§7、§8。

## 2. 指挥官：黑框取证与 shader 换装

### 2.1 取证（移交原文）

```json
{"shader":"Spine/SkeletonGhostShadow","platforms":[5],"rawSize":7912,"needsSwap":true,"evidence":"$ python D:/claude/gf/gfserver/tools/dump_bundle_shaders.py \".../f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab\"\n== f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab (5931704 B)\n   shader Spine/SkeletonGhostShadow                platforms=[5] raw=7912\n\n$ python D:/claude/gf/gfserver/tools/check_bundle_shaders.py \"f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab\"\n== f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab\n  shader Spine/SkeletonGhostShadow                raw=7912   移动=7912 已换装\n\n$ python D:/claude/gf/gfserver/tools/list_bundle_mats.py \"f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab\"\n-- shaders (1)\n   Spine/SkeletonGhostShadow                     raw=7912    OK-mobile\n-- materials (169)\n   Commander_01_initial_a_1_Material        -> <err 'UnityPropertySheet' object has no attribute 'm_Shader'>\n（list_bundle_mats 的 m_Shader 读取在 UnityPy 1.25.3 下报错，改用 typetree 复查 PPtr）\nshader PPtr path_id -> count {-3054783012149617962: 169}\n\n$ python D:/claude/gf/gfserver/tools/dump_mat_props.py \"...ab\" \"\" 3\n== Commander_20_Mission_male_1_Material\n   color  _Color                       = ColorRGBA(r=1.0, g=1.0, b=1.0, a=1.0)\n   tex    _MainTex                     = Commander_20_Mission_male_1\n   tex    _AlphaTex                    = <unresolved>\nnull texenv by prop {'_AlphaTex': 169, '_AnimTexture': 169}\ndistinct non-null tex path_ids 169 / Texture2D objs 169\n\n$ grep -a -o -b -F <name> ...ab\na) Spine/SkeletonGhost  count=1   575133:Spine/SkeletonGhost\nb) Spine/SkeletonGhostShadow  count=0\nc) Spine/SkeletonGhostBack  count=0\nd) HiddenPass  count=0\n（注：该 Shader 对象 typetree 含 compressedBlob/compressedLengths/decompressedLengths/offsets，raw 7912B 解压后 export 26127B；export 原文 decl=[b'Shader \"Spine/SkeletonGhostShadow\"']。名字被 LZ4 压缩，grep 只能看到 offset 575133 处一段字面量，不能据此判定名字不存在。）\n\nAPK 直查 D:/claude/gf/gfserver/apk_cn/assets/bin/Data/globalgamemanagers.assets.split0：\ntotal shaders in globalgamemanagers.split0: 49\nHIT ('Spine/SkeletonGhost', [5], 7468, 11)\nHIT ('Spine/SkeletonGhostHide', [5], 4264, 20)\napk obj raw len 7468 sha256 0e79e3dac39f92d2\nbin file  len 7468 sha256 0e79e3dac39f92d2\nbyte-identical True\n（bin 指 tools/_shader_src/Spine_SkeletonGhost.0e79e3dac39f.bin，7468 B，与 APK path_id=11 字节一致；tools/shader_src_index.json:1602-1608 亦为 platforms [5]、size 7468）\n\n另：mobile_asset_index.json 无 \"Spine/SkeletonGhost\" 键，只有 \"Spine/SkeletonGhostShadow\" {'f':'f9800d169579583498a2c8b736dad818','p':1}（7912B），所以 check_bundle_shaders 的“已换装 7912”是拿 Shadow 变体自查，不能证明已是 PC 同名变体。","nextCheck":"先换 blob：用 tools/patch_bundle_shader.py 把本包唯一 Shader 的 raw 替换为 tools/_shader_src/Spine_SkeletonGhost.0e79e3dac39f.bin（7468 B，platforms [5]，与 APK globalgamemanagers path_id=11 字节一致），换后重跑 dump_bundle_shaders/check_bundle_shaders，确认 raw=7468、platforms 含 5、export 声明为 Shader \"Spine/SkeletonGhost\"。若换后黑框仍在，再按非 shader 方向查：① 169 个材质 m_Shader PPtr 均已指向同一对象，_MainTex 169/169 可解析，但 _AlphaTex 与 _AnimTexture 各 169 个全为 null，需确认新 shader 是否采样这两个通道；② 包内是否自带 4 顶点矩形 Mesh（未初始化顶点色/UV 被 Spine 直接绘制）；③ SkeletonDataAsset 的 PPtr 是否解开（169 个 skel/atlas/skeletondata 条目是否都指向包内对象，而非悬空 FileID）。"}
```

### 2.2 修复（移交原文）

```json
{"ok":true,"changed":["D:/claude/gf/gfserver/server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab","D:/claude/gf/gfserver/server/data/cdn/ResConfigLocal","D:/claude/gf/gfserver/server/data/cdn/ResConfigLocal.pre_shaderswap.bak","D:/claude/gf/gfserver/tools/audit_commander_chibi.py","D:/claude/gf/gfserver/docs/commander_chibi_audit.json"],"commands":["python tools/patch_bundle_shader.py --dst charactercommander --dst-shader \"Spine/SkeletonGhost\" --src-file D:/claude/gf/gfserver/apk_cn/assets/bin/Data/globalgamemanagers.assets.split0 --src-shader \"Spine/SkeletonGhost\" --dry","python tools/patch_bundle_shader.py --dst charactercommander --dst-shader \"Spine/SkeletonGhostShadow\" --src-file D:/claude/gf/gfserver/apk_cn/assets/bin/Data/globalgamemanagers.assets.split0 --src-shader \"Spine/SkeletonGhost\" --dry","python tools/patch_bundle_shader.py --dst charactercommander --dst-shader \"Spine/SkeletonGhostShadow\" --src-file D:/claude/gf/gfserver/apk_cn/assets/bin/Data/globalgamemanagers.assets.split0 --src-shader \"Spine/SkeletonGhost\"","python tools/dump_bundle_shaders.py \"D:/claude/gf/gfserver/server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab\"","python tools/dump_bundle_shaders.py \"D:/claude/gf/gfserver/server/data/cdn/_bak_android/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab.pre_shaderswap.bak\"","python tools/dump_bundle_shaders.py \"D:/claude/gf/gfserver/apk_cn/assets/bin/Data/f9800d169579583498a2c8b736dad818\"","python tools/check_bundle_shaders.py \"f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab\"","python tools/verify_manifest_full.py","python tools/audit_commander_chibi.py"],"evidence":"【改前口径】备份包 _bak_android/f573...pre_shaderswap.bak（Oct 10 17:30）唯一 shader = Spine/SkeletonGhost platforms=[4] raw=9332；tools/pc_shaders.json 记录同名同族包均为 [4] 9332；docs/M33_nine_issues.md:81-83、209-216 的项目约定是“同名优先换 APK globalgamemanagers 的 Spine/SkeletonGhost 7468B [5]，SkeletonGhostShadow 7912B 只走 FALLBACK（6 个载具包）”。\n\n【A.1 字面命令失败】`python tools/patch_bundle_shader.py --dst charactercommander --dst-shader \"Spine/SkeletonGhost\" --src-file .../globalgamemanagers.assets.split0 --src-shader \"Spine/SkeletonGhost\" --dry` 退出码 1：`目标包里没有 shader Spine/SkeletonGhost`。`dump_bundle_shaders.py` 复核当前唯一 shader 的 typetree 名为 `Spine/SkeletonGhostShadow`（platforms=[5] raw=7912，即 APK f9800 里的移动版 Shadow，与本包 shader 字节一致 sha256 d7443cd10c1d...）。\n\n【选对正确的 shader】169 个 chibi 材质 169/169 含 _useFog/_AMBIENT/_FarFogColor/_FarMinDistance/_FarAddDistance/_Use2DMask，0 个含 _ShadowOffset/_ShadowColor/_ShadowLerp → 材质是按基础 Ghost 制作，当前 Shadow 是错误 fallback。已修好的同级包 6816...charactercommander05baldheada1spine.ab 与 047da...charactercommanderinitialmalespine.ab 的唯一 shader 都是 Spine/SkeletonGhost [5] raw=7468 sha256 0e79e3dac39f...，且它们的 _AlphaTex/_AnimTexture 同样为 null。\n\n【执行】用同一唯一 shader 对象作 dst（--dst-shader \"Spine/SkeletonGhostShadow\"，源仍是决策表指定的 APK Spine/SkeletonGhost）：dry 输出 源 platforms=[5] size=7468 / 目标 platforms=[5] size=7912 / [dry] 不落盘；落盘输出 `自检：'Spine/SkeletonGhost' platforms=[5] size=7468（文件 5932990 字节）`、`清单条目 character_commander：fileHash=6D-7F-6B-A4-E2-68-E0-C0-43-65-4D-EC-75-99-B3-DA-07-C2-41-A4 size=5932990`、`清单已写：resVison=190227`（备份 manifest 的 resVison=190226，确认 +1；manifest 条目数与声明一致，仅 character_commander 一条命中）。\n\n【换后核对】`python tools/dump_bundle_shaders.py \".../f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab\"` → `shader Spine/SkeletonGhost platforms=[5] raw=7468`。字节直比对：APK globalgamemanagers.assets.split0 的 Spine/SkeletonGhost（path_id=11）与本包 shader 均 raw 7468 / sha256 0e79e3dac39f92d2... / `byte-identical True`。包内 Shader 对象数=1，path_id=-3054783012149617962 未变，169 个材质 m_Shader PPtr 全部仍指向该 path_id（审计 JSON material.shader.pptr 169/169 status=local）。对象总数改前/改后均 1146，仅 shader raw 变化。\n\n【check_bundle_shaders 说明】`python tools/check_bundle_shaders.py \"f573...ab\"` 输出 `shader Spine/SkeletonGhost raw=7468 <-- 移动索引里没有（未换装）`：因为 tools/mobile_asset_index.json 的 shaders 只有 Spine/SkeletonGhostShadow（f9800..., 7912）而没有 Ghost 键；这是索引口径限制，不是换装失败（字节已与 APK 官方 [5] shader 完全一致）。\n\n【清单全绿】`python tools/verify_manifest_full.py`（后台运行，timeout 1800s）→ `resVison=190227`、`磁盘包 6321 个`、`待查条目 6321`、`== 查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0 (14s)`，退出码 0。\n\n【审计工具与结论】新建只读 tools/audit_commander_chibi.py，加载 charactercommander.ab + resource_spine + resourcecommanderclass11，固定写 docs/commander_chibi_audit.json（1,010,247 B）。摘要：材料 172（169 chibi + 3 resource_spine）；169 个 chibi 材质全部 shader=Spine/SkeletonGhost [5] 7468 sha 0e79...；_MainTex 169/169 解析成功（DXT5 154 / RGBA32 15；尺寸 512x64×40、512x128×37、512x256×35 等）；_Color 169/169=(1,1,1,1)；queue 169/169=3000 Transparent（shader QUEUE tag，m_CustomRenderQueue=-1）；blend 单 pass src=1/dst=10（One/OneMinusSrcAlpha）；colMask 单 pass=15；_AlphaTex 169/169 null、_AnimTexture 169/169 null（与正常同级包一致）；Mesh 对象=0，MeshFilter m_Mesh 2187 个 null、7 个外部未解析（Spine 网格运行时生成）；SkeletonDataAsset 169/169 全部 PPtr 解析成功（skeletonJSON→TextAsset、atlasAssets→AtlasAsset），AtlasAsset 169/169 全部解析成功（atlasFile→TextAsset、materials→Material）。\n\n【下一步】本包资产已与已知正常的同级 commander spine 包在 shader/材质/骨骼引用上一致。若黑框仍在，下一步应做客户端运行时取证：确认客户端按 resVison=190227 重下本包、日志无 “Desired shader compiler platform 5 is not available”、抓运行时 _AlphaTex/_AnimTexture 是否被脚本赋值；本次未做客户端实机渲染验证，故黑框是否消失未知。","problems":["决策表 A.1 的字面 dry 命令因包内唯一 shader 实际名为 Spine/SkeletonGhostShadow 而退出码 1（目标包里没有 shader Spine/SkeletonGhost）；我改用该唯一 shader 的实际名称作为 --dst-shader（源 shader 仍为决策表指定的 Spine/SkeletonGhost）后落盘，属对选择器的必要适配，未按字面原样重跑同一条命令。","tools/check_bundle_shaders.py 的“移动索引里没有（未换装）”是 tools/mobile_asset_index.json 缺少 Spine/SkeletonGhost 键导致的误报，不能作为换装失败依据；换装成功以 dump_bundle_shaders（raw=7468、platforms=[5]）与 APK 字节一致为准。","未做客户端实机渲染验证：不能确认黑框是否消失；如需确认必须重启 gfserver/客户端并按新清单重下本包。","三个审计包内 Mesh 对象数=0，无法据此验证或排除“4 顶点矩形 Mesh”假设；MeshFilter 的 m_Mesh 全部为 null（2187）或外部未解析（7），Spine 网格是运行时生成的。","_AlphaTex/_AnimTexture 在 169 个 chibi 材质中全为 null；但与已正常工作的同级 commander spine 包一致，暂不判为缺陷，若运行时脚本依赖这两个通道需另行运行时取证。","回滚备份 _bak_android/f573...pre_shaderswap.bak 已存在（Oct 10，PC Ghost [4] 9332），patch 工具按设计未覆盖，因此该备份是首次换装前的 PC 原状而非本次 Shadow→Ghost 前状态；如需回到本次运行前状态，可从 APK f9800 的 Shadow 7912B shader 反向换回。"]}
```

### 2.3 本次复跑（实际执行）

```
$ cd D:/claude/gf/gfserver
$ python tools/dump_bundle_shaders.py "server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab"
== f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab (5932990 B)
   shader Spine/SkeletonGhost                      platforms=[5] raw=7468

$ ls -la server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab
-rw-r--r-- 1 molt 197121 5932990 Nov  3 11:42 server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab

$ python tools/check_bundle_shaders.py "f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab"
== f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab
  shader Spine/SkeletonGhost                      raw=7468   <-- 移动索引里没有（未换装）
```

- 换装状态以 `dump_bundle_shaders` 的 **raw=7468、platforms=[5]** 为准；`check_bundle_shaders` 的“未换装”是索引口径误报（`tools/mobile_asset_index.json` 缺 `Spine/SkeletonGhost` 键，只有 `Spine/SkeletonGhostShadow` 7912B），§2.1/§2.2 已说明。
- 与 APK 的字节一致性见 §2.2 移交证据：`byte-identical True`、sha256 `0e79e3dac39f92d2...`、7468 B。

### 2.4 实机衣柜判定（r22，移交原文 + 截图）

- 截图：`docs/shots_r22/wardrobe.png`，1920x1080，1,300,622 B（本次 `ls -la` 复核存在）。
- 量化命令：`python -I D:/claude/gf/.tmp/r22_wardrobe_check.py D:/claude/gf/docs/shots_r22/wardrobe.png D:/claude/gf/docs/shots_r22`（PIL + numpy + `scipy.ndimage.label`，8 连通，阈值 `max(RGB)<40`，面积 ≥ 2000，fill = 像素数 / bbox 面积）。
- 输出：
  - `image 1920 1080 nearblack_px 651012 ratio 0.314`
  - `components 86`
  - `solid_rects(fill>=0.85,area>=2000): 1` → 唯一实心矩形 `bbox=[82,456,535,40] fill=0.873`（右侧卡片下方 40px 横条）
  - `containment: chibi1 (120,270,360,550) hits NONE / chibi2 (330,621,326,431) hits NONE`
  - chibi 区域内最大近黑连通域 `fill 0.118`（chibi1）/ `0.169`（chibi2）
- 多阈值复核（同一文件 th=40/50/60/80）：`th40 solid:1 [([82,456,535,40],0.873)]`、`th50/60/80 solid:0`，均无包含 chibi 的框。
- 观察项：进入衣柜约 4s 的首帧有两个 chibi（上层为上一页残留的瞬态精灵），约 2s 后自行消失（`_wardrobe_transient_2chibi.png` 为瞬态帧，`wardrobe.png` 为稳定后单 chibi 帧）；两帧均无 fill≥0.85 的实心近黑矩形。chibi 轮廓仍带不规则黑块/黑边（fill 0.118/0.169，远低于实心矩形≈1.0），形态沿轮廓裁切、非矩形包围；另有橙色猫头精灵与木纹/建筑贴图碎片残留。

## 3. 生涯：客户端契约

以下四个形状为本轮移交原文（原文中的 `\n` 已展开为换行，文字未改）。

### 3.1 `careerShape`

> Index/Quest 响应根对象上的 career：外层 = JSON object（dict），不是 array。
>
> 运行时反汇编（该 body 在 .so 里是加密的，见 evidence 的 81.1% 无效指令率；以下从进程 3065 内存 0x400023a00000+VA 明文读出）：
> - `0x2e8fe54  bl JsonData::get_Item(root,"daily")`     ← 无 Contains 保护
> - `0x2e8fed0  bl JsonData::get_Item(root,"weekly")`    ← 无 Contains 保护
> - `0x2e8ff4c  bl JsonData::get_Item(root,"career")`    ← 无 Contains 保护
> - `0x2e90000  bl JsonData::get_Count(career)`；`0x2e90008 cmp w0,#1` / `0x2e90018 b.lt` 跳过
> - `0x2e90030  bl JsonData::get_Keys(career)`            ← dict 语义
> - `0x2e90220  bl JsonData::get_Item(career, key)`       ← 每个 key 只用于取值
> - `0x2e90284  bl JsonData::get_String`                  ← 值取 `.String`
>
> 值语法：
> - `0x2e902ac  bl String::Contains("-")`
> - 含 `-`：`0x2e9035c String::Split(',')`（`0x2e9033c mov w8,#0x2c`）→ 每段 `0x2e903ec String::Split('-')`（`0x2e903cc mov w8,#0x2d`）→ `0x2e90458 / 0x2e90484 Int32::Parse ×2` → `0x2e90428 ldr x26,[x20,#0x130]` 后 `0x2e904b0` 写入 `Dictionary<int,int>`。
> - 不含 `-`：`0x2e90548/0x2e90598 JsonData::GetJsonType ∈ {3,4}` → `0x2e90730 JsonData::get_Int`，配列表元素的 int 键 `0x2e90750` 写入。
>
> 关于键（任务 id 还是档位 id）：在此路径中 key 从未被 `Int32::Parse`（只有 value 的两侧被 `Int32::Parse`），key 仅作取值选择器。因此无法从客户端反汇编判定服务端键名；ids 在 value 的 `"a-b"` 对里。不能声称键是任务 id 或档位 id——这一点需要抓包/实机验证，或由服务端约定。
>
> 必填性：daily / weekly / career 在 `0x2e8fe54 / 0x2e8fed0 / 0x2e8ff4c` 均为无 Contains 保护的 `get_Item`，缺任一 → get_Item 返回 null → NRE；career 必须存在，但可为 `{}`（Count<1 整段跳过）。

### 3.2 `gradeShape`

> 同一个键 `career_quest_grade` 在三个端点里容器类型不同（这是本次最重要的发现）：
>
> 1) **Index/Quest**（`RequestGetQuests::SuccessJsonHandleData`，va `0x2e8fd94`，size `0x3128`，运行时明文）：
>    `0x2e90e8c JsonData::Contains("career_quest_grade")` 保护
>    → `0x2e90eb4 get_Item` → `0x2e90ec8 get_Count` → `0x2e90f0c get_Item(<int>)` 下标遍历
>    → 元素内 `0x2e90f30 get_Item("grade_id")` + `0x2e90f48 get_Int`
>    → `0x2e91000 get_Item("accomplish_quest_ids")` + `0x2e91018 get_String` + `0x2e9107c String::Split`
>    = array of `{ grade_id: int, accomplish_quest_ids: "逗号分隔串" }`
>
> 2) **Index/listTodo**（`RequestGameTourGuidInfo::SuccessJsonHandleData`，va `0x2e878fc`）：
>    `0x2e87f30 Contains` → `0x2e87f54 get_Item` → `0x2e87f68 get_Count` → `0x2e87fa8 get_Item(<int>)`
>    → `0x2e87fcc get_Item("grade_id")` + `0x2e87fe4 get_Int`
>    → `0x2e880a4 get_Item("accomplish_quest_ids")` + `0x2e880bc get_String`
>    未命中日志 `'grade找不着'`（`0x2e88258`）
>    = array（与 Quest 相同）
>
> 3) **Index/home**（`RequestHomeData::SuccessJsonHandleData`，va `0x2e9bde8`）：
>    `0x2e9d404 Contains` → `0x2e9d424 get_Item` → `0x2e9d43c JsonData::get_Keys`  ← dict！
>    → 每 key `0x2e9d554 Int32::Parse` 作为 grade id 查 `Dictionary<int,CareerQuestGrade>`（`0x2e9d5a0`）
>    → `0x2e9d5c0 get_Item(career_quest_grade, key)` + `0x2e9d5dc get_String` → `String::Format` + `Int32::Parse` 写入 `+0x38`
>    = object `{ "<gradeId>": "<数字串>" }`（没有 grade_id/grade 这类内层键；内层就是一个字符串值）
>
> 结论：home 期望 object（键=grade id 字符串，值=`.String` 数字），Quest/listTodo 期望 array（元素含 `grade_id:int` 与 `accomplish_quest_ids:string`）。两处都可以用 `{}` 安全跳过（Count<1 / Keys 空），但非空时形状不可混用——目前服务端三处恒回 `{}`，所以没有立刻炸，但也永远没有进度。

### 3.3 `listTodoKeys`

> Index/listTodo = `RequestGameTourGuidInfo::SuccessJsonHandleData`（tsv gi 109686，va `0x2e878fc`，size `0xf9c`）。入口 `0x2e87924 mov x26,x1` → x26 即响应根 JsonData；所有 get_Item/Contains 都打在根上（嵌套项除外）。
>
> 顶层键（全部有 `JsonData::Contains` 保护 ⇒ 都不是严格必填，缺省/回 `{}` 不会抛）：
> - `event_prize_level` —— array（`0x2e87a50 get_Count` + `0x2e87a7c get_Item(<int>)`）
> - `theater` —— object；子键 `ap:int`（`0x2e87c18 Contains(theater,"ap")`）
> - `bingo` —— object；子键 `task_num:int`
> - `carnival` —— object；子键 `task_num:int`
> - `chess` —— object；子键 `ticket_daily_num:int`、`ticket_daily_refresh_time:int`
> - `career_quest_grade` —— array；元素子键 `grade_id:int`、`accomplish_quest_ids:string`
> - `gasha` —— array；元素子键 `name / start_time / end_time`
> - `sangvis_gasha` —— array；元素子键 `gasha_id:int`、`last_refresh_time:int`
> - `recover_bp_and_item603` —— `0x2e88734/0x2e88754/0x2e88774/0x2e887ac get_Item ×4`；内部形状未解析
>
> 严格必填（无 Contains 保护，位于元素内部）：`grade_id`、`accomplish_quest_ids`、`name`、`start_time`、`end_time`、`gasha_id`、`last_refresh_time`。
>
> 一句话：顶层没有必填键；一旦下发对应数组，元素内上述键必须给。要让生涯/指引页真正有内容，需给 `gasha`、`sangvis_gasha`、`career_quest_grade` 的非空数组。现有 crashlog 显示服务端回 `{"gfserver_unhandled":"Index/listTodo"}` 时客户端在 `TourGuidInfo.CheckCareerQuestCanShow()` NRE——是消费侧数据为空导致，不是 handler 解析抛异常。

### 3.4 `claimShape`

> `Index/QuickGetQuestsResourceInMails` 对应 `RequestQuickGetResourceInQuests`（gi 109955 Request / 109956 SuccessJsonHandleData；va `0x2819470` / `0x28196e8`）。
>
> **类↔端点绑定证据（构造点扫描）：**
> - `RequestQuickGetResourceInQuests::.ctor` (`0x28193b8`) 的调用点只有 3 处：`CareerQuestController::GetAllPrize` (`0x3c3e060`)、`QuestsController::OnClickGetAll` (`0x2abb3f4`)、`DailyMapCreater::CheckHavePtPrize` (`0x2eaa794`)
> - `RequestQuickGetResourceInMails::.ctor` (`0x2819338`) 只有 1 处：`MailController::OnClickGetAll` (`0x33e59b4`)
> 即：生涯/任务页的“一键领取”走 InQuests；邮件页走 InMails（后者是 `Index/quickGetResourceInMails`，小写 q，响应键 `Mail`，服务端已实现）。
>
> **请求（Request()）：** JsonWriter 写一个对象，仅两个 int 属性——
> `0x2819514 JsonWriter::WritePropertyName("type")` → `0x281954c JsonWriter::Write(int [this+0x38])`
> `0x2819560 JsonWriter::WritePropertyName("param")` → `0x2819598 JsonWriter::Write(int [this+0x3c])`
> `0x28195b4 JsonWriter::WriteObjectEnd`
> ⇒ `{"type": <int>, "param": <int>}`
> `.ctor` 形参 `(int w1, int w2, string x3)`：`0x2819414 stp w21,w20,[x22,#0x38]`（type、param），`0x2819418 str x19,[x22,#0x40]`（第三个 string，Request() 不写出）。
> 生涯一键领取实参：`0x3c3e04c mov w1,#0x15`（type=21）、`0x3c3e050 mov w2,w21`（param=[CareerQuestController+0xdc]）、x3=null。
>
> **响应：**
> - 恒读 `"Quest"`：`0x28197d0 Package::GetPackage(pkg, "Quest", …, w3=1, …)`，结果写 GameData `0x2819804 str x22,[x8,#0x418]`。
> - 当请求 `type==0x15`：`0x2819808 ldr w8,[x20,#0x38]` / `cmp w8,#0x15` → `0x2819850 JsonData::get_Item(response, "career_mail_ids")`；随后 `0x28199f8 JsonData::get_Count` 并以 `0x28199cc` 的 w22 下标自增（`0x28199fc cmp w22,w0` / `0x2819a00 b.lt`）遍历 ⇒ `career_mail_ids` 必须是 array。
>   ⇒ `{"Quest": <Package/对象>, "career_mail_ids": [<mail id>, …]}`，type=21 时两键都需要。
>
> **未解析：** `"Quest"` 包的内层字段，以及 `career_mail_ids` 元素类型（该方法没有对它做 get_String/get_Int 强转）。未做线上验证（发请求会改服务端状态，超出只读范围）。

### 3.5 取证事实（移交原文中的命令与输出）

**索引口径**（ask 给的是 metadata gi，而 `keyscan.py`/`dis_one.py` 用 `symmap.npz` 行号，行号 ≠ gi）：

```
$ python -c "import numpy as np; D=np.load('symmap.npz'); ..."
gi=109686 -> npz_row=96053 va=0x2e878fc
gi=109750 -> npz_row=95811 va=0x2e8fd94
gi=109824 -> npz_row=95349 va=0x2e9bde8
gi=109951 -> npz_row=94854 va=0x2818eac
gi=109952 -> npz_row=94855 va=0x2819040
gi=109955 -> npz_row=94848 va=0x2819470
gi=109956 -> npz_row=94849 va=0x28196e8

$ python tools/dis_one.py 95811 --max 3
method 95811 va=0x2e8fd94 size=0x3128  RequestGetQuests::SuccessJsonHandleData
$ python tools/dis_one.py 95349 --max 3
method 95349 va=0x2e9bde8 size=0x20f4  RequestHomeData::SuccessJsonHandleData
$ python tools/dis_one.py 94849 --max 3
method 94849 va=0x28196e8 size=0x500  RequestQuickGetResourceInQuests::SuccessJsonHandleData
$ python tools/dis_one.py 96053 --max 3
method 96053 va=0x2e878fc size=0xf9c  RequestGameTourGuidInfo::SuccessJsonHandleData
```

Ask 给的五条命令原样执行（`cd D:/claude/gf/gfserver`）：`keyscan.py 109750 --all` 无键输出（该 gi 是 `VehicleStateController::ShowEfficiencyUI`）；`dis_one.py 109750` 证实；`keyscan.py 109824 --all` 命中 `Main/Detail/VehicleAttri`；`keyscan.py 109686 --all` 无输出；`keyscan.py 109956 --all` 命中 `Main/Btn_Click`。原因是 keyscan 按 npz 行号索引。

**Index/listTodo ↔ RequestGameTourGuidInfo 绑定**（`server/logs/crashlog.txt:10838-10860`）：

```
Enqueue:Index/listTodo
Dequeue:Index/listTodo	requestScene:HomecurrentScene:Home
{"gfserver_unhandled": "Index/listTodo"}
NullReferenceException: Object reference not set to an instance of an object.
TourGuidInfo.CheckCareerQuestCanShow ()
GameTourGuidCtrl.InitDailyData ()
GameTourGuidCtrl.InitView ()
tBaseRequest`1[T].SuccessJsonHandleData (LitJson.JsonData json, System.String wwwText)
```

**`.so` body 在磁盘上是加密的**（所以只能读运行时内存）：

```
RequestGetQuests_hdr   words=  256 invalid=  208 (81.2%)
RequestGetQuests_full  words= 3146 invalid= 2551 (81.1%)
RequestHomeData        words=  256 invalid=    0 (0.0%)
GameTourGuid           words=  256 invalid=    0 (0.0%)
QuickQuestInQuests     words=  256 invalid=    0 (0.0%)

file@0x2e8fd94 : 86 27 72 d9 84 3f 73 d9 8d 0b 74 d9 8d 73 71 e1
file@0x2e9bde8 : fc 6f ba a9 fa 67 01 a9 f8 5f 02 a9 f6 57 03 a9
sha256(apk copy)  4a662a99338cf8bd946d3b2c517a4e20cec7f7503141ca8a16977ecc1f9815fa
sha256(port/out)  4a662a99338cf8bd946d3b2c517a4e20cec7f7503141ca8a16977ecc1f9815fa

$ adb -s 127.0.0.1:16384 shell pidof com.sunborn.girlsfrontline.cn
3065
$ adb -s 127.0.0.1:16384 shell "grep libil2cpp /proc/3065/maps" | head -1
400023a00000-40002ad04000 r--p 00000000 ... /data/app/.../lib/arm64/libil2cpp.so
$ GF_PID=3065 python tools/dump_rt_dis.py 95811 --max 400 | head -8
method 95811 va=0x2e8fd94 size=0x3128 base=0x400023a00000 real=0x40002688fd94
  0x02e8fd94  stp      x28, x27, [sp, #-0x60]!
  ...（明文可读）
```

**career 块关键指令**：`0x2e8fe54 daily` / `0x2e8fed0 weekly` / `0x2e8ff4c career` 三次无保护 `get_Item`；`0x2e90000 get_Count`、`0x2e90008 cmp w0,#1`、`0x2e90018 b.lt #0x2e90100`；`0x2e90030 get_Keys`；`0x2e90220 get_Item`；`0x2e90284 get_String`；`0x2e902ac String::Contains("-")`；`0x2e9035c Split(',')`；`0x2e903ec Split('-')`；`0x2e90458/0x2e90484 Int32::Parse`；`0x2e90548/0x2e90598 GetJsonType ∈ {3,4}`；`0x2e90730 get_Int`。

**`career_quest_grade` 三处形状**：三条函数体的 `Contains → get_Item → get_Count/get_Keys → get_Item` 序列见 §3.2（Quest `0x2e90e8c…0x2e9107c`；listTodo `0x2e87f30…0x2e880bc`；home `0x2e9d404…0x2e9d61c`）。home 非空时的实际表现：

```
tools/_log_full.txt:3890  <color=#FF0000FF>[Error]请检查 CareerQuest list not exist id:0email id:1</color>
```
紧跟 `RequestHomeData:SuccessJsonHandleData → DailyWeeklyQuestData:ExistQuestPrize()`。

**listTodo 顶层/嵌套归属**（provenance 扫描原文，节选）：`event_prize_level`、`theater`/`ap`、`bingo`/`task_num`、`carnival`/`task_num`、`chess`/`ticket_daily_num`、`ticket_daily_refresh_time`、`career_quest_grade`、`gasha`/`name`/`start_time`/`end_time`、`sangvis_gasha`/`gasha_id`/`last_refresh_time`、`recover_bp_and_item603`。

**QuickGet 响应键**：

```
$ python tools/keyscan.py 94849 --all
== method 94849 va=0x28196e8 size=0x500
  0x028197a8  ldr x8,[x8,#0x470]   ; 'Quest'
  0x028197d0  bl JsonData/get_Item? ; KEY 'Quest'
  0x02819840  ldr x8,[x8,#0x128]   ; 'career_mail_ids'
  0x02819850  bl JsonData/get_Item? ; KEY 'career_mail_ids'
$ python tools/keyscan.py 94854 --all   # Request()，用 JsonWriter，不读 Json，故无键
$ python tools/keyscan.py 94855 --all
  0x028190e8  ldr x8,[x8,#0x1b8] ; 'Mail'
  0x02819110  bl JsonData/get_Item? ; KEY 'Mail'
```

**服务端现状（本次 grep 核对，行号以当前文件为准）**：
- `server/handlers.py:2262` `@handler("Index/quickGetResourceInMails")`（移交原文写 2237，与本机当前文件不符）。
- `server/handlers.py:21855` `def index_quest`；`21879` `"career_quest_grade": _career_grade_list(d)`（array）；`21903` listTodo 同形 array。
- `server/handlers.py:3585` `def home`；`3645` `"career_quest_grade": _career_grades(d)`（dict，构造器 `21666`）。
- 移交原文写的 `handlers.py:21271` / `3612-3613` 与当前文件不一致，以本节实测行号为准。

### 3.6 返修执行结果（移交原文）

- `ok: true`，`changed: []`（本轮未再改源码；§4 列的实现在此前的基线中已落盘，本轮只做校验）。
- 实际执行的命令：
  1. `cd /d/claude/gf/gfserver/server && python -m py_compile handlers.py ../tools/career_audit.py` → `COMPILE_OK`
  2. `cd /d/claude/gf/gfserver && python -m py_compile server/handlers.py tools/career_audit.py` → `COMPILE_OK`
  3. `cd /d/claude/gf/gfserver/server && python D:/claude/gf/gfserver/tools/career_audit.py` → `RC=0`，末行 `64 passed, 0 failed`
  4. `python -c "import handlers as H; b8=H._quest_block(0,5188); b9=H._quest_block(0,5189); w=H._weekly_row(H.state.load(),'9900001',1790524800); ..."` → 四行 `51 41 41` / `True` / `True` / `[]`
  5. 只读比对 `_WEEKLY_PROGRESS_KEYS` 与 `server/samples/samples.json` 的 `.../Index/home/weekly/progress` → `n=41`、`equals const: True`、两向差集均为空
  6. 只读打印 `_quest_block`/`_weekly_row` 不变量与 home/Quest 形状 → 5188/5189 daily_quest_list 分别 21/11 个 id；home career_quest_grade 10 组（2,3,4,5,6,8,9,10,11,12）
  7. `dump_rt_dis.py 93950 / 93980 / 93919 / 93922 / 93923`（DailyWeekQuestCtrl）→ 见 §6/§7 的 NRE 取证
  8. `grep -c "CareerQuest list not exist" docs/shots_r21b/logcat_unity_r21b.txt` → `1`
- 副作用（原文明确记录）：`server/data/career_claim_ledger.json` 与 `server/content/player/mail.json` mtime 变为 14:43；两次运行分别新增 qid 15→mail 55、qid 16→mail 56；源码未改。audit 跨运行不幂等，会持续消耗真实奖励。

## 4. 返修改动逐条

以下实现均在当前 `server/handlers.py` 中；行号为本报告撰写时 `sed`/`grep` 实测。「命令输出」区分本次复跑与移交原文。

### 4.1 `_WEEKLY_PROGRESS_KEYS`（`server/handlers.py:21764-21775`）

41 个官方统计键，顺序与 `server/samples/samples.json` 的 `/Index/home/weekly.progress` 一致：

```
fix, win_robot, win_person, win_boss, win_armorrobot,
win_armorperson, operation, s_win, eat, develop_gun,
upgrade, coin_mission, develop_equip, special_develop_gun,
adjust_equip, eat_equip, special_develop_equip, adjust_fairy,
eat_fairy, squad_data_analyse, squad_eat_chip, win_normal,
win_armor, complete_squad_daily, retire_gun, explore,
sangvis_daily_retrieval, sangvis_exercise, consume_aid,
procurement, win_enemy, chess, sp_develop, upgrade_skill,
auto_battle, battery_collect, map_capture, daily_complete,
develop_all, combat_simulation, weekly_complete
```

验证输出（移交原文）：解析 samples.json 该块 → `n=41`、`equals const: True`、`const-official` / `official-const` 两向 set diff 均为空。

> 注：`handlers.py:21759` 注释写的 `samples.json:248204-248240` 不完整；本次实测该 `progress` 块为 **248204-248246**（41 个键在 248205-248245，248246 为 `},` 的收尾）。见 §7 [低]。

### 4.2 `_quest_type_keys`（`server/handlers.py:21778-21792`）

- `21789`：`key = str(row.get("type") or "").strip()`；按表行收集、去重、保序。客户端 `WeekQuestInfo` 用任务行的 type 查 progress，identity 不是键。
- 输出（移交原文）：5189 weekly 的 11 个 type 全在官方 41 内；5188 daily 的 21 个 type 中 10 个不在官方 41（`borrow_friend_team / get_vehicle_component / gift / heart_collect / like / mission / recycle / rescue / upgrade_equip / upgrade_value`），由 daily 的 `type ∪ 41` 覆盖。

### 4.3 `_quest_block`（`server/handlers.py:21795-21821`）

- `21810-21812`：`ids = _quest_id_list(table_id)`、`csv = ",".join(...)`；返回里 `daily_quest_pool` / `daily_quest_list` 均为该 identity CSV。
- `21814-21817`：`keys = _quest_type_keys(table_id)`，再补入 `_WEEKLY_PROGRESS_KEYS` 中缺失项 → 键空间 = 本表 type ∪ 官方 41。
- `21821`：`"progress": {str(k): 0 for k in keys}`，值一律 0（无计数器源，不假报完成）。
- 返回字段：`refresh_count="0"`、`daily_quest_pool`、`daily_quest_list`、`accomplish_quest_list=""`、`end_time=int`、`progress`。
- 输出（移交原文）：5188 → `nkeys=51 all0=True list==ids=True pool==ids=True accomplish='' end=int`；5189 → `nkeys=41` 同。
- 本次复跑（只读）：`python -c "...print(len(b8['progress']),len(b9['progress']),len(w['progress']))"` → `51 41 41`、`True`、`True`、`[]`。

### 4.4 `_weekly_row`（`server/handlers.py:21824-21851`；接线 `server/handlers.py:3645`）

- 9 个字段：`id / user_id / refresh_count / weekly_quest_list / accomplish_quest_list / locked_quest_list / end_time / weekly_accumulation / progress`；字符串字段与官方样本同形（`end_time` 也为字符串）。
- `21850`：`"progress": {str(k): 0 for k in _WEEKLY_PROGRESS_KEYS}` —— **恰好 41 键**，不含 identity。
- `locked_quest_list = str(ids[-1])`（5189 的 11 个 id 中最后一个 → `11`）。
- 输出（移交原文）：`nkeys=41 all0=True numeric=[] keys==const=True list==ids=True locked=11`；home `career_quest_grade` 10 组 `{2:15,3:17,4:23,5:32,6:35,8:41,9:49,10:53,11:63,12:68}`。
- 本次复跑：`_weekly_row` 返回 41 键、`all(k in w['progress'] for k in _WEEKLY_PROGRESS_KEYS)` → `True`、数字键 `[]`。

### 4.5 claim 端点的 mail 缓存保护（`server/handlers.py:21982-21984`）

```python
rec = _cache.get("mails")
if rec is None or rec[1] is not mails:
    return []
```

- 语义（`21970-21981` 注释）：`_save_mails` 写的是 `_cache["mails"][1]`；`mails_content()` 在 `mail.json` 不可读时走 OSError 分支返回临时 `[]` 但**不清旧缓存**，若此时缓存非 None，`_save_mails` 会把旧列表写回，导致新邮件收据丢失。因此必须确认手里这份 `mails` 就是缓存里那份（identity 比较），否则整体放弃本次（不写信、不写账本）。
- 隔离测试（移交原文，monkeypatch `L1_FILE`/`MAIL_FILE`/`_MAIL_PATH`/`_MAIL_TMP`/`CAREER_CLAIM_LEDGER_FILE` 到 `.tmp` 副本）：
  - `STALE resp=[] / mail recreated=False / ledger unchanged=True`
  - `HEALTHY resp=[59]`
  - `REPEAT resp=[]`；`ledger qid True`
  - 真实文件 `sha unchanged=True / mtime unchanged=True`
- 已知残留（本次读码确认）：`server/state.py:84-89` 的 `mutate()` 在 `fn` 返回后**无条件** `save(d, note)`，所以 `return []` 的放弃路径仍会重写 `l1.json` 并追加 `l1.changes.log` 记录（内容可能字节不变，但 mtime/日志变化），与 `21979-21980` 注释“不改 L1/账本”不完全一致。见 §7 [低]。

### 4.6 `career_audit.py` 断言（`tools/career_audit.py:124-132`、`153-162`）

- `124-132`：对 `daily/weekly`（表 5188/5189）断言 `set(_quest_type_keys(tid)) <= set(progress)` 且 progress 不含 identity 数字键。
- `153-162`：home weekly 断言 9 字段存在、`weekly_quest_list` 为数字 CSV、`end_time` 为 int/str、`progress` 为 dict、progress 含 5189.type、含官方 41 键、不含 identity 键。
- 弱点（本次读码确认，见 §7 [低]）：`156-158` 的“official 41 keys”用的是 `set(_WEEKLY_PROGRESS_KEYS) <= set(wp)` **子集**断言，若 `_weekly_row` 多出任何非官方键不会被拦住；`_weekly_row` 当前恰好 41 键（§4.4 实测），但审计本身没有证明“恰好”。
- 命令输出（移交原文）：`python D:/claude/gf/gfserver/tools/career_audit.py` → `RC=0`，`64 passed, 0 failed`（完整 PASS 清单见 §5）。
- 未复跑原因：该脚本会写 `career_claim_ledger.json` 与 `mail.json` 并消耗真实奖励（§3.6 副作用），本报告撰写时只读核对断言源码，未再次执行。

## 5. 静态门槛

本轮移交的 5 项门槛均 `ok=true`。下表「本次复跑」列说明本报告撰写时的实际执行情况：

| # | 门槛 | 结果 | 关键输出 | 本次复跑 |
|---|---|---|---|---|
| 1 | `py_compile handlers.py + career_audit.py` | ok | `python -m py_compile server/handlers.py tools/career_audit.py` → `COMPILE_OK`，rc=0 | **是**（本次实跑，输出一致） |
| 2 | `career_audit.py` | ok | `64 passed, 0 failed`；claim `quest=17 mails=[57]` | 否（会写账本/邮件，消耗奖励） |
| 3 | `verify_manifest_full.py` | ok | `resVison=190227` / 磁盘包 6321 / `ok=6321 mismatch=0 miss=0 ambig=0 err=0 (27s)` | 否 |
| 4 | `audit_mission_win.py` | ok | `PASS（failures=0 warnings=1）`；zip/JSON `rows=3986 cols=95 cells=378670 mismatched=0`；非允许列差异=0 | 否 |
| 5 | `audit_mission_rewards.py` | ok | `结论: PASS（所有检查通过）` | 否 |

career_audit 的 PASS 清单（移交原文）：

```
fresh_count
  PASS  home weekly has weekly_quest_list
  PASS  home weekly has accomplish_quest_list
  PASS  home weekly has locked_quest_list
  PASS  home weekly has end_time
  PASS  home weekly has weekly_accumulation
  PASS  home weekly has progress
  PASS  home weekly weekly_quest_list numeric csv
  PASS  home weekly end_time is int/str
  PASS  home weekly progress is dict
  PASS  home weekly progress keyed by 5189.type              missing=[]
  PASS  home weekly progress has official 41 keys            n=41
  PASS  home weekly progress has no identity keys            identity_keys=[]
  PASS  home career_quest_grade is dict                      dict
  PASS  home career_quest_grade covers all groups            keys=['10','11','12','2','3','4','5','6','8','9'] groups=[2,3,4,5,6,8,9,10,11,12]
  PASS  home career_quest_grade values are 5169 grade ids

[Index/listTodo]
  PASS  listTodo is dict
  PASS  listTodo not unhandled
  PASS  listTodo has career_quest_grade
  PASS  listTodo has event_prize_level
  PASS  listTodo has theater
  PASS  listTodo has bingo
  PASS  listTodo has carnival
  PASS  listTodo has chess
  PASS  listTodo has gasha
  PASS  listTodo has sangvis_gasha
  PASS  listTodo career_quest_grade is list                  list
  PASS  listTodo career_quest_grade non-empty                n=56
  PASS  listTodo grade elements have required keys

[Index/QuickGetQuestsResourceInMails]
  PASS  claim response is dict
  PASS  claim has Quest package
  PASS  claim career_mail_ids is list                        list
  PASS  claim created exactly one mail                       quest=17 mails=[57]
  PASS  claim mail id is int
  PASS  claim ledger records quest                           quest=17
  PASS  claim is idempotent                                  []

64 passed, 0 failed
```

`verify_manifest_full.py` 原文：

```
resVison=190227
磁盘包 6321 个
待查条目 6321
... 1000/6321 (5s)
... 2000/6321 (9s)
... 3000/6321 (12s)
... 4000/6321 (17s)
... 5000/6321 (21s)
... 6000/6321 (25s)
== 查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0 (27s)
sizeOriginal==磁盘 6321 条；sizeCompress==磁盘 6321 条（仅统计）
```

`audit_mission_win.py` 原文要点：

```
[audit] 可开战非灰域=1205；condition(spot)=192 condition(type)=1013；1305=489 1402=208 other=316
[audit] 跳过：无图=879 灰域=1902；有图无 5016 行=2
[audit] zip/JSON：rows=3986 cols=95 cells=378670 mismatched=0
[audit] 备份列改动：{16: 11, 72: 590, 79: 66}；非允许列差异=0；其它 zip 条目相同=250
[audit][WARN] 有 map 但无 5016 行（未纳入失败判定）：[10153, 404101]
[audit] PASS（failures=0 warnings=1）
```

`audit_mission_rewards.py` 原文要点：

```
  上述 4 关 prize_id=0；无 prize 行的 0 关；两项合计 4 关
[3b] 无 prize 行的关（tier 表口径）: 0 []
  [说明] 任务描述中的“26 个无奖励行”无法从当前数据复现：按 5016.mapped_mission_id≠0 的口径，530 关全部有 prize 行；prize_id=0 的是 4 关（上面已列）。
  [附] 5016 中 if_emergency=-1 但 mapped_mission_id=0 的活动关: 1907 行，其中 591 行没有 prize 行（不在 tier 表口径内）。
[4] tier 表自身一致性
  by_mission 的 group 缺成员映射: 0 []
结论: PASS（所有检查通过）
```

## 6. 实机复验

`verified: true`（移交原文）。本节把原文的 evidence/problems 展开为可核对条目；标「本次复跑」的计数由本报告撰写时实际执行。

### 6.1 服务端重启（新进程生效）

- 停：`MSYS_NO_PATHCONV=1 cmd.exe /c "D:\claude\gf\gfserver\stop_server.bat"` → `stopped listener pid 57448` / `port 80/443 free`（脚本末尾 `netstat|findstr` 无匹配，退出码 1）。
- 起（detached）：`powershell -NoProfile -Command "$p=Start-Process -FilePath 'cmd.exe' -ArgumentList '/c','\"D:\claude\gf\gfserver\start_server.bat\"' -WindowStyle Hidden -PassThru; ..."` → launcher pid 59148；4s 后 `Get-NetTCPConnection -LocalPort 80,443 -State Listen` → 80/443 均 `OwningProcess=18976`；`Get-Process -Id 18976` `StartTime=2026/11/3 14:51:40`；python 子进程 18976 的父进程 21840 `CommandLine=python gfserver.py`。
- `Get-Item server/handlers.py` `LastWriteTime=2026/11/3 14:28:14`，早于启动时间 → 恢复后的真实 daily/weekly 列表已加载。
- `server/logs/server_stdout.log` 尾部出现启动横幅 `gfserver http http://127.0.0.1:80` / `gfserver https https://127.0.0.1:443 (self-signed)`；`Get-Content -Tail 400 server_stdout.log | Select-String 'Traceback|Exception|ERROR'` 无输出。

### 6.2 设备与冷启动

- `"E:\Program Files\Netease\MuMu\nx_main\adb.exe" devices` → `127.0.0.1:16384 device` / `emulator-5554 device`；使用 `emulator-5554`。
- `adb shell wm size` → `Physical size: 1080x1920`（rotate 后 1920x1080）；`dumpsys display` 的 `mOverrideDisplayInfo` → `real 1920 x 1080, rotation 1`；截图实际 1920x1080，所有点击坐标按 1920x1080 执行。
- 冷启动：`adb logcat -c` → `adb shell am force-stop com.sunborn.girlsfrontline.cn` → `adb shell am start -n com.sunborn.girlsfrontline.cn/com.sunborn.girlsfrontline.MainActivity`。**未弹资源更新框**。路径：`_boot1.png`「点击屏幕开始 100.00%」→ 点击 → `_boot3.png`「游戏开始 / GAME START」→ 点击 (933,950) → `_boot4.png` 主界面（等级 152 / 钻石 795）→ `_nav3.png` 完整主界面。

### 6.3 页面结果

**career_page.png**（主界面点 (160,40) 进入；1920x1080，2,126,517 B）
- 等级 **152**（`_zoom_career_level.png` 2× 放大复核）、认证码 9900001、指挥官 M2。
- **主线完成率 93.9%**、**战术人形拥有数 384/480**、人形收集率 83%、梯队待命数 12/14、修复栏位 5/8、人形制造栏位 3/8、装备&妖精制造 4/8、火力小队 11/11、机动装甲 2/2、家具收集率 99%、妖精收集率 80%、宿舍 11/14（`_zoom_career_stats.png` 2× 放大复核）。
- 五轴雷达（战术人形 / 融合势力 / 人形装备 / 火力小队 / 战术妖精）均有不同半径的绿色填充；右上另有绿+青双层菱形雷达。

**wardrobe.png**（同页点 (310,985)）
- 判定：**未检出包住 chibi 的黑色矩形框**；像素量化见 §2.4。
- 瞬态：进入后约 4s 首帧有双 chibi（上层为上一页残留），约 2s 后消失；两帧均无实心矩形。

**quest_weekly.png**（返回主界面后点底部「任务」(855,1020)）
- 左侧页签「每周事务 DAILY QUESTS / 主线任务 / 生涯任务」，默认选中「每周事务」。
- **中间列表全空、活跃度 0**；右侧「每日协议」01–06 槽位正常；**无报错弹窗**。
- 该帧背后是 §6.5 的 Index/Quest 200/resp=5925B 真实列表，但客户端 `DailyWeekQuestCtrl.InitData` 抛 NRE（§6.4）。

**quest_career.png / quest_career_node.png**
- 切「生涯任务」：先颜色检测高亮页签 `yellow bbox x 12..267 y 164..280`，据此三个页签 y 区间 164–280 / 292–408 / 420–536；先前按 (213,707)/(190,670) 点击落在按钮下方空白、无响应（仅触发一次 Index/Quest 请求），改点 (140,478) 成功。
- `quest_career.png`：生涯任务页签高亮，显示五轴雷达与节点登录。
- 再点「战术人形」(1145,240) → `quest_career_node.png`：评级「轻锐小队 I」**0/2**，两行任务「编成任务：首次5员到齐」**0/1**、「工厂任务：人形制造」**0/5**；**有任务行与进度数字、无报错弹窗**。

### 6.4 logcat 计数

命令（移交原文）：

```
"E:\Program Files\Netease\MuMu\nx_main\adb.exe" -s emulator-5554 logcat -d -s Unity:V > D:/claude/gf/docs/shots_r22/logcat_unity_r22.txt
```

本次复跑（对同一文件 `grep`）：

```
$ for p in KeyNotFoundException NullReferenceException "CareerQuest list not exist" "Desired shader compiler platform"; do printf '%s = ' "$p"; grep -c -F "$p" docs/shots_r22/logcat_unity_r22.txt; done
KeyNotFoundException = 0
NullReferenceException = 2
CareerQuest list not exist = 1
Desired shader compiler platform = 0
$ wc -l docs/shots_r22/logcat_unity_r22.txt
5360
```

- **KeyNotFoundException = 0**（通过；r21 为 2）。
- **Desired shader compiler platform = 0**（通过，大小写不敏感 grep 亦 0）。
- **NullReferenceException = 2 行 = 1 个逻辑异常**（同一时刻双写）：`:5046`（红字 `[Error]`）与 `:5057`（E 级），11-03 14:58:11.039；栈 `DailyWeekQuestCtrl.InitData()` ← `DailyWeekQuestCtrl.ShowDailyWeekList()` ← `QuestsController.OnClickQuestType(String)` ← `QuestsController.RequestQuestHandle(RequestGetQuests)` ← ``tBaseRequest`1[T].SuccessJsonHandler`` ← `Request+<>c__DisplayClass31_0.<WaitForResult>b__1`。
- `CareerQuest list not exist = 1`：`:4312`，11-03 14:53:42.036 `请检查 CareerQuest list not exist id:0email id:1`；栈 `DailyWeeklyQuestData:ExistQuestPrize()` ← `Badge:UpdateBadge()` ← `HomeController:RequestHomeDataHandler`（冷启动首个 Index/home 应答之后）。
- 其他：`SocketException 111` 共 1 处（`:1595`，14:53:25.324 登录期瞬时连接拒绝，随后正常登录）。

### 6.5 requests.log 本轮统计（移交原文）

- 基线（重启前）`wc -l` = 211,490 行；结束后 211,566 行，新增 76 行。
- `awk 'NR>211490 && /Index\/Quest/'`：
  - `211549 POST .../1000Index/Quest body=99B` → `211551 -> 200 gw Index/Quest [handler] req='{}' resp=5925B`
  - `211558` → `211560 -> 200 ... resp=5925B`
  - `211564` → `211566 -> 200 ... resp=5925B`
- 即 **Index/Quest 3 次、全部 200、resp=5925B**（预期≈5929B，差 4B，仍为真实列表：`logcat_unity_r22.txt:5049` 的响应体里 `daily_quest_list` = `1,2,...,21` 共 21 个 id、`progress` 键齐全）。
- 参考：`211545 -> 200 gw Index/home [handler] resp=3337B`。
- 本轮 `Index/listTodo` **0 次**；新增行内无任何非 200 的 `->` 响应。
- 本次复跑抽样核对 `server/logs/requests.log:211551/211560/211566` → 均为 `resp=5925B`；`211545` → `resp=3337B`（与原文一致）。

### 6.6 截图与日志清单（本次 `ls -la` 复核）

`D:/claude/gf/docs/shots_r22/` 共 25 个文件：

| 文件 | 字节 |
|---|---|
| career_page.png | 2,126,517 |
| _zoom_career_level.png | 718,400 |
| _zoom_career_stats.png | 813,722 |
| wardrobe.png | 1,300,622 |
| _zoom_chibi_upper.png | 576,881 |
| _zoom_chibi_lower.png | 608,012 |
| _wardrobe_transient_2chibi.png | 1,358,444 |
| quest_weekly.png | 1,464,351 |
| quest_career.png | 1,763,631 |
| quest_career_node.png | 1,393,810 |
| _nav3.png | 2,434,344 |
| logcat_unity_r22.txt | 467,198 |

另有过程帧 `_after_wardrobe_tap.png`、`_back_main.png`、`_boot1..4.png`、`_career_try2.png`、`_main.png`、`_nav1.png`、`_nav2.png`、`_now.png`、`_wardrobe_check.png`、`_wardrobe_settled.png`（合计 25 个文件）。

### 6.7 实机 problems（移交原文）

1. **任务面板 NRE（已知客户端问题，非本轮否决项，但必须记录）**：`NullReferenceException=2` 行 = 1 个逻辑异常（14:58:11.039，`:5046` 红字 + `:5057` E 级双写），栈 `DailyWeekQuestCtrl.InitData ← ShowDailyWeekList ← QuestsController.OnClickQuestType ← RequestQuestHandle ← SuccessJsonHandler`；界面即 `quest_weekly.png`：列表空白、活跃度 0。**与「空列表对照实验仍复现」的结论一致**：本轮服务端已恢复真实列表（Index/Quest 200 resp=5925B，`logcat :5049` 的响应体 `daily_quest_list` 为 21 个 id），InitData 仍抛 NRE，说明该异常与 daily/weekly 列表是否为空无关，属客户端自身问题。
2. **`CareerQuest list not exist = 1`（已知客户端问题，仅记录）**：`:4312`，14:53:42.036，栈 `DailyWeeklyQuestData:ExistQuestPrize ← Badge:UpdateBadge ← HomeController:RequestHomeDataHandler`，发生在冷启动首个 Index/home（resp=3337B）应答之后。
3. 观察项（非判据）：衣柜首帧双 chibi 瞬态；chibi 轮廓不规则黑块/黑边（fill 0.118/0.169）与橙色猫头精灵、木纹/建筑贴图碎片残留；14:53:25.324 登录期 1 次 `SocketException: mono-io-layer-error (111)`，随后正常，未复现。
4. 过程说明：ask 未给「生涯任务」页签坐标，首次按 (213,707)/(190,670) 点击落在页签按钮下方空白（仅触发一次 Index/Quest 请求、界面无变化）；经颜色检测得高亮页签 bbox 后改点 (140,478) 成功。属点击定位问题，不是产品缺陷。

## 7. 独立复核

`approved: false`（移交原文）。

### 7.1 阻断

- **[阻断] r22 打开「每周事务」仍抛 NullReferenceException，列表空白，面板不可用**：`docs/shots_r22/logcat_unity_r22.txt:5046-5064`（14:58:11.039，`DailyWeekQuestCtrl.InitData ← ShowDailyWeekList`），紧接 `:5045`（14:58:10.995）的 Index/Quest 响应；`docs/shots_r22/quest_weekly.png`（1920x1080）内容区空白、活跃度 0。`KeyNotFoundException=0` 只说明旧键异常消失，不能替代该门禁；本轮代码与 13:13 基线相比除 claim guard 外无改动，未见针对该 NRE 的修复。

### 7.2 高优先级

- **[高] “+0x78 是 UI 字段”的归因不成立**：`DailyWeekQuestCtrl::InitData`（`gfport/port/out/symmap.tsv:41618`，VA `0x2ec29cc`）在 `0x2ec2a54-0x2ec2a60` 对 `[this+0x78]` 做空检查；但 `DailyWeekQuestCtrl::.ctor`（`symmap.tsv:41665`，VA `0x2ec6cc8`）在 `0x2ec6eb8-0x2ec6edc` 先 new 一个对象、调 `0x5968a50`（List 构造），再 `str x20,[x19,#0x78]`。按 `tools/clsfields.py` 字段序（… PointBarWidth, currentPercent, QuestListDatas, questListLables …），`+0x78=QuestListDatas`、`+0x80=questListLables`；InitData 在 `0x2ec2c44/0x2ec2e3c` 用 `0x5969758` 把 DailyWeekItem 加入 `+0x78`，证明它是客户端显示数据列表，不是 UI 组件字段，且构造时已赋非空 List。若声称该字段未初始化导致 NRE，需给出 live 实例 `+0x78` 为 null 的证据；反汇编本身不支持该说法。
- **[高] “与列表 id 无关”的对照实验在仓库内没有可复核的客户端证据**：`server/logs/requests.log:211411/211475/211551` 只记录三次 Index/Quest 响应 5885B/5841B/5925B（对应三次服务端重启）；`docs/shots_r22/logcat_unity_r22.txt` 只覆盖 5925B 会话（14:52-15:00），5885/5841 无 logcat、截图或异常记录；当前 `server/handlers.py` 与 13:13 基线的唯一 diff 是 `21971-21986` 的 claim guard（`@@ -21971,11 +21971,16 @@`），实验代码已回滚，无法复现。该实验本身不能作为归因依据（注：本次独立读取客户端字典显示两个 id 集合都在，结论“id 缺失不成立”另有证据，但不是该实验的记录）。

### 7.3 低优先级与观察

- **[低] `server/handlers.py:21759` 注释引用不完整**：实际 `progress` 块为 `server/samples/samples.json:248204-248246`，41 个键在 248205-248245（248245=`weekly_complete`，248246=`}`）。
- **[低] `tools/career_audit.py:156-158` 的 “home weekly progress has official 41 keys” 使用 `set(_WEEKLY_PROGRESS_KEYS) <= set(wp)` 子集断言**，不是逐键一致；若 `_weekly_row` 多出任何非官方键，该断言不会拦住。当前 `_weekly_row` 实际恰好 41 键，但审计没有证明“恰好”。
- **[低/观察] `server/handlers.py:21812-21817` 的 `_quest_block(...,5188)` 实发 51 个 progress 键**（41 官方 + 10 个 5188 type：`borrow_friend_team/get_vehicle_component/gift/heart_collect/like/mission/recycle/rescue/upgrade_equip/upgrade_value`），不是官方 41；这些全是 type 键、无 identity 数字键（符合 ask 的口径），但若另立“daily 也逐键一致”的验收口径则不满足。
- **[观察] `docs/shots_r22/logcat_unity_r22.txt:4312`（14:53:42.036）仍有 `CareerQuest list not exist id:0email id:1`**（`DailyWeeklyQuestData.ExistQuestPrize ← Badge.UpdateBadge ← HomeController.RequestHomeDataHandler`）；r14 报告 §6.2 的该项门槛为 0，本轮仍为 1，若门槛仍有效则未通过（ask 未列该项）。
- **[低] `server/handlers.py:21979-21980` 注释称放弃路径“不改 L1/账本”，但 `server/state.py:84-90` 的 `state.mutate` 无条件 `save`**；隔离测试中陈旧缓存/重复调用后 `l1.changes.log` 仍新增 `Index/QuickGetQuestsResourceInMails` 记录，`l1.json` 也被重写（内容字节不变，mtime/日志变化）。

### 7.4 独立复核的 evidence 与结论（摘要）

- 键空间：官方 `n=41`、const `n=41`、dup 0、两向差集空、顺序一致；daily 51 键（41+10 type）、weekly 41 键、home row 41 键，数字键均为 `[]`；`end_time` 类型 int/int/str；`_weekly_row` 9 字段；`weekly_quest_list='1,...,11'`、`locked_quest_list='11'`。
- 领奖：`21982-21984` 守卫原文正确；隔离副本 `STALE resp=[] / mail recreated=False / ledger unchanged=True`、`HEALTHY resp=[59]`、`REPEAT resp=[]`、真实文件 sha/mtime 不变。
- 门槛：`GF_AUDIT_SKIP_CLAIM=1 python -I tools/career_audit.py` → 57 passed, 0 failed；隔离完整 main() → 64 passed, 0 failed（claim quest=18 mails=[58]）。
- 回归声明：基线（13:13，1,222,489 B）与当前对比，`_settle_mission_win` / `_grant_mission_rewards` / `_mission_reward_mail_row` / `_grant_mail` / `_grant_mail_inner` 五个函数 sha 逐字节相同；`diff -u baseline server/handlers.py` 仅 1 个 hunk（claim guard）。
- NRE 归因：见 §7.1/§7.2，未读取 live 实例 `+0x78` 的值，故“运行时是否为 null”仍未证实；只能以 .ctor 与字段序反证“UI 字段/未初始化”的表述。
- 实机证据：`docs/shots_r22` 存在 24 PNG + logcat（5360 行，14:52:14.901→15:00:30.185）；`KeyNotFoundException=0`，但 `NullReferenceException=2` 行（1 次异常）、`CareerQuest list not exist=1`。
- 未做：未改项目文件；未重启服务端/客户端；未发线上 claim 请求。
- 结论：1/2/3/4/5 项与 7 的三项点名证据通过（7 中面板 NRE 与 CareerQuest 残留除外）；6 的 `+0x78` UI 字段机制不成立，对照实验不可复核，且 r22 面板仍 NRE，故不批准。

### 7.5 本报告对独立复核的采信（本次实际核对）

- 已独立确认：logcat 计数（`NullReferenceException=2`、`CareerQuest list not exist=1`、`KeyNotFoundException=0`、shader platform=0）；`samples.json` 的 `progress` 块止于 248246（与 `handlers.py:21759` 注释的 248240 不符）；`career_audit.py:156-158` 为 `<=` 子集断言；`_quest_block(5188)` 实发 51 键；`handlers.py:21982-21984` 守卫原文；`state.py:84-89` 无条件 `save`；`requests.log:211551/211560/211566` 均 `resp=5925B`。
- 未独立确认：symmap 行号与 `+0x78=QuestListDatas` 的反汇编链、live 实例 `+0x78` 的值、5885/5841 两次会话的客户端记录（这些依赖复核者提供的运行时读取，本报告撰写时未复跑）。
- 因此 §1 的三句结论按工作流口径给出，但**不把「面板可用」判为已通过**；阻断项以 §7.1 为准。

## 8. 未覆盖项与原因

- **每日/每周任务面板 InitData NRE**：证据是“daily/weekly 列表同时清空、冷启动后仍复现”，故不由服务端列表 id 引起；客户端 InitData 对 `+0x78` 的 `cbnz` 是候选点；未修（需客户端资源/UI 取证）。
  - 必须附注的复核异议：独立复核指出上述“列表清空对照实验”在仓库内缺少可复核的客户端记录（`requests.log:211411/211475/211551` 只有响应长度，5885/5841 两会话无 logcat/截图），且 `+0x78` 经字段序与 .ctor 反汇编判定为 `QuestListDatas`（数据列表，非 UI 字段），构造时已初始化。独立复核另用 live 客户端字典读取（21 键 1..21、11 键 1..11）独立支持“id 缺失不成立”，但“`+0x78` 未初始化”这一机制未被证实，也未被排除；需 live 实例 `+0x78` 取证。
- **`CareerQuest list not exist` 仍有 1 次**：`docs/shots_r22/logcat_unity_r22.txt:4312`（14:53:42.036），客户端 Error 日志，栈在 `DailyWeeklyQuestData.ExistQuestPrize ← Badge.UpdateBadge ← HomeController.RequestHomeDataHandler`。当前 home 与官方 samples 的 `career_quest_grade` 同为 10 组（2,3,4,5,6,8,9,10,11,12，无 7），不是缺组导致；消息 `id:0email id:1` 像未格式化占位符，无法据此定位；服务端未做无依据补组。若 r14 §6.2 的“该项=0”门槛仍有效，则本轮未通过。
- **67 个 career type 族仍恒 0；daily/weekly progress 值恒 0（无计数器源）**：5167 career 的 218 个 distinct type 中 67 个在 `_career_actual` 落到末尾 `return 0`（另有 6 个 `friend_*` 按需求写死 0），包括 `develop_gun / eat_equip / adjust_equip / special_develop_gun / upgrade / eat_fairy / upgrade_fairy / adjust_fairy / trial_mission / trial_layer / team_from_1..5 / reinforce_team2 / gun5_into_team* / gun_equip_type_4/5 / establish_up_type_301..304 / explore_auto_team, first_times, replay, get_prize, change_item, has_time / targettrain_paas_1..5 / retire_gun_core / doll_memoris / c_iop_develop_equip / different_equip / rank5_equip / c_equip_enhancement / write_squad_report / exchange_squad_report / different_sangvis_chip / participate_theater / elite_medal / minigame_count / coffeeshop_comic / coffeeshop_pv / adopt_pet / c_tutorial_mission / map_capture / map_refresh / daily_game_boss_win / daily_game_reward / different_vehicle_1 / get_vehicle_component / get_vehicle_component_rank5 / change_gender / upgrade2 / sun_friend_team_into / night_friend_team_into`；这些任务永远 0 进度。另 `_career_counts` 同 type 多行是覆盖不是聚合。daily/weekly 的 progress 值全部为 0（服务端无每日/每周计数器源）。
- **listTodo 仍是骨架**：`Index/listTodo` 顶层键齐全、`career_quest_grade` 为 56 元素数组（审计通过），但 `gasha` / `sangvis_gasha` / `event_prize_level` 等无真实内容；`recover_bp_and_item603` 内部形状仍未解析。要让生涯/指引页真正有内容，需给非空数组。
- **claim 未做真机点按**：`Index/QuickGetQuestsResourceInMails` 只做了隔离副本与审计（claim quest=17 mails=[57]），未在真机点「一键领取」验证响应消费（`"Quest"` 包内层字段与 `career_mail_ids` 元素类型也未解析；发请求会改服务端状态，超出只读范围）。

## 9. 本次撰写实际执行的命令

以下命令均在 `D:/claude/gf/gfserver`（或标注目录）实际运行，输出见对应章节。

```bash
# 文件与目录
ls -la D:/claude/gf/gfserver/docs/ D:/claude/gf/docs/
ls -la D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_1*.md D:/claude/gf/docs/WORKFLOW_FIX_REPORT_1*.md
grep -n '^#' D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_14.md | head -60

# 代码行号与实现
grep -n '_WEEKLY_PROGRESS_KEYS = (\|^def _quest_type_keys\|^def _quest_block\|^def _weekly_row\|rec = _cache.get("mails")' server/handlers.py
sed -n '21755,21795p' server/handlers.py
sed -n '21795,21830p' server/handlers.py
sed -n '21824,21855p' server/handlers.py
sed -n '21970,21995p' server/handlers.py
sed -n '120,165p' tools/career_audit.py
sed -n '153,162p' tools/career_audit.py
sed -n '78,95p' server/state.py
grep -n 'quickGetResourceInMails' server/handlers.py
grep -n 'def home\|def index_quest\|career_quest_grade' server/handlers.py
grep -n 'CareerQuest list not exist' -r server

# 编译门槛
python -m py_compile server/handlers.py tools/career_audit.py && echo COMPILE_OK

# 指挥官 shader 现值
python tools/dump_bundle_shaders.py "server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab"
python tools/check_bundle_shaders.py "f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab"
ls -la server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab

# 键空间不变量
cd server && python -c "import handlers as H; b8=H._quest_block(0,5188); b9=H._quest_block(0,5189); w=H._weekly_row(H.state.load(),'9900001',1790524800); print(len(b8['progress']),len(b9['progress']),len(w['progress'])); print(all(k in b9['progress'] for k in H._quest_type_keys(5189))); print(all(k in w['progress'] for k in H._WEEKLY_PROGRESS_KEYS)); print([k for k in w['progress'] if k.isdigit()])"

# 实机物料
ls -la docs/shots_r22/
for p in KeyNotFoundException NullReferenceException "CareerQuest list not exist" "Desired shader compiler platform"; do printf '%s = ' "$p"; grep -c -F "$p" docs/shots_r22/logcat_unity_r22.txt; done
wc -l docs/shots_r22/logcat_unity_r22.txt
awk 'NR>=211545 && NR<=211566 {print NR": "$0}' server/logs/requests.log | cut -c1-190

# 样本行号
sed -n '248204,248208p' server/samples/samples.json | cut -c1-300
sed -n '248244,248248p' server/samples/samples.json | cut -c1-300
```

未执行（原因见 §5/§4.6）：`tools/career_audit.py` 完整跑（会写账本/邮件、消耗奖励）、`verify_manifest_full.py`、`audit_mission_win.py`、`audit_mission_rewards.py`、任何线上 claim 请求、任何客户端操作。

## 10. 文件变更清单（本轮）

**本报告写入（覆盖 + 副本）**

| 文件 | 状态 |
|---|---|
| `D:/claude/gf/gfserver/docs/WORKFLOW_FIX_REPORT_14.md` | 覆盖写入（原 84,628 B 的 r21b 版本 → 本版） |
| `D:/claude/gf/docs/WORKFLOW_FIX_REPORT_14.md` | 由上一文件复制 |

**本轮工作流产物（移交原文）**

| 文件 | 说明 |
|---|---|
| `server/data/cdn/android3060/f573ca5d002ab86cc7907d991d4f3a8ccharactercommander.ab` | 唯一 Shader 换为 `Spine/SkeletonGhost` [5] 7468 B；5,932,990 B |
| `server/data/cdn/ResConfigLocal` | 清单 `resVison=190227`，`character_commander` 条目更新 |
| `server/data/cdn/ResConfigLocal.pre_shaderswap.bak` | 换装前清单备份 |
| `server/data/cdn/_bak_android/f573...pre_shaderswap.bak` | 首次换装前 PC 原状（[4] 9332；未被本次覆盖） |
| `tools/audit_commander_chibi.py` | 只读审计脚本（新建） |
| `docs/commander_chibi_audit.json` | 1,010,247 B 审计结果 |

**本轮返修涉及的实现（已在基线中；本轮 `changed: []`，未再改源码）**

| 文件:行号 | 内容 |
|---|---|
| `server/handlers.py:21764-21775` | `_WEEKLY_PROGRESS_KEYS` 41 键 |
| `server/handlers.py:21778-21792` | `_quest_type_keys` 按表 type 生成 |
| `server/handlers.py:21795-21821` | `_quest_block`：type ∪ 41 键、值 0 |
| `server/handlers.py:21824-21851` | `_weekly_row`：progress 恰为 41 键 |
| `server/handlers.py:21982-21984` | claim mail 缓存 identity 守卫 |
| `tools/career_audit.py:124-132`、`153-162` | daily/weekly/home 键空间断言 |

**运行期副作用（audit 产生，非源码改动）**

| 文件 | 说明 |
|---|---|
| `server/data/career_claim_ledger.json` | 新增 qid 15→mail 55、16→mail 56（两次完整运行） |
| `server/content/player/mail.json` | 同上新增邮件 55、56 |
| `server/logs/requests.log` | r22 新增 76 行（211,490 → 211,566） |
| `server/logs/crashlog.txt` | 客户端错误日志（含 `CareerQuest list not exist`） |
