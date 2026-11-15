# 第 12 轮修复报告（R19）：图鉴已拥有枪 999 / 灰白立绘

> 生成：2026-11-02　角色：报告员
> 执行环境：Windows 11 / Git Bash / Python 3.14；工作区 `D:\claude\gf`，服务端 cwd `D:\claude\gf\gfserver`
> 证据口径：本报告由本轮 ask 提供的执行材料 + 报告员在当前工作区复跑/复核的结果写成。凡标注「本轮执行记录」的，是 ask 提供、当前环境已无法原样重跑的历史动作（apply、重启、冷启动、点击与截图）；凡标注「报告员实跑」的，是本次在 `D:\claude\gf` 下实际执行的命令或读取的文件。
> 截图目录 `docs/shots_r19/` 将在报告写完后清理。正文保留文件名、logcat 行号和像素统计，结论不依赖图片文件继续存在。

---

## 1. 结论

**修好了**：已拥有的 M887（编号 424）和 93R（编号 419）详情页已从 999 / 纯灰空白恢复为真实编号 + 彩色大立绘；抽查 RexAlpha（420）、HTI（407）同样通过；已拥有的 402 对照正常，未拥有的 HiPointC9（421）仍为黑剪影（预期）。独立复核 6 项中 5 项通过，唯一未过的是共享哨兵码 414066 在本地清单没有对应资产行（197 条新引用），需按第 5、6 节决定是接受官方同款行为还是补行。

### 关键数字速查

| 项 | 值 |
|---|---|
| 清单 resVison | 190224 → 190225 |
| 清单文件 | 3,460,185 B（改前 3,455,727 B） |
| 改动行 | 197 行（全部空 hasCodes → 非空） |
| 跳过行 | 21 行 |
| 码位 | 2,037 个（94 行 ×14 码 + 103 行 ×7 码） |
| 不同码 | 1,004 个（996 专属 + 7 动画 + 1 哨兵） |
| 官方照抄 | 0 行（4 个官方同名目标行 hasCodes 全为空，落入 skipped） |
| 自校验 | true |
| `verify_manifest_full` | exit=0，6321/6321 ok |
| `manifest_diff` | exit=0，entries 6321→6321，+0/-0 |
| 实机 | 冷启动 1 次，6 次详情页打开，0 条 NRE |
| 独立复核 | **ok=false**（5/6，414066 悬空） |

---

## 2. 根因链

### 2.1 第一环：清单行 `hasCodes` 为空

报告员实跑：用 `UnityPy.load()` 取 `ResConfigLocal` 中 `ResData` MonoBehaviour 的裸数据，再调用 `gfserver/tools/trim_manifest.py` 的 `parse()`，分别解析备份与现役清单。结果：

| 行 | `abName` | 备份 `hasCodes` | 现役 `hasCodes` |
|---|---|---|---|
| `Assets/Resources/DaBao/Spine/M887.prefab` | `resource_spine` | `[]` | `[414034, 583922, 414036, 414038, 583926, 414066, 583927, 414040, 414042, 414044, 414046, 583928, 583924, 583925]` |
| `Assets/Resources/DaBao/Spine/93R.prefab` | `resource_spine` | `[]` | `[414034, 584659, 414036, 414038, 584663, 414066, 584664, 414040, 414042, 414044, 414046, 584665, 584661, 584662]` |
| `Assets/Resources/DaBao/Spine/R_M887.prefab` | `resource_spine` | `[]` | `[583922, 583930, 583929, 583926, 414066, 583927, 583924]` |

清单里 M887 的 6 个专属资产并不在 `resource_spine`，而在 `character_m887_spine`：

```text
583922  character_m887_spine  Assets/Characters/M887/Spine/M887.atlas.txt
583924  character_m887_spine  Assets/Characters/M887/Spine/M887.png
583925  character_m887_spine  Assets/Characters/M887/Spine/M887.skel.bytes
583926  character_m887_spine  Assets/Characters/M887/Spine/M887_Atlas.asset
583927  character_m887_spine  Assets/Characters/M887/Spine/M887_Material.mat
583928  character_m887_spine  Assets/Characters/M887/Spine/M887_SkeletonData.asset
```

`.tmp/fixspine/pptr_validate3.txt` 的逐行 PPtr 回查给出：

```text
{'rows': 197, 'go_found': 197, 'skeleton_match': 197, 'material_match': 197,
 'animator_match': 197, 'all_match': 197, 'no_go': 0}
```

即 197 个被补码的 prefab 中，`SkeletonData` 197/197、`Material` 197/197 都解析到 `character_<code>_spine` 里的真实资产，`Animator` 与共享码数 197/197 匹配。prefab 在 `resource_spine`、材质与骨架在另一个包，这就是跨包依赖。

客户端按清单每一资产行的 `hasCodes`（跨包依赖资产码）预加载依赖包。`hasCodes=[]` 时 `character_<code>_spine.ab` 不在加载集合里，prefab 的 Material/SkeletonData PPtr 没有可解析的包，解成 null。该机制写在工具头注释里（`gfserver/tools/fix_spine_hascodes_auto.py:3-8`）：空 `hasCodes` → 不加载 `character_<code>_spine.ab` → PPtr 解成 null → `GunStateExtraInfoController.Extra` 抛 NRE。

### 2.2 第二环：反汇编显示的断链位置

前几轮已还原、本轮未重复反汇编（本轮只做清单修复和实机验收）：

- `GunStateController::InitData` 地址 `0x2c9bf4c`，顺序为 `ClothController.Init → mRightController.Init → LoadPic → LoadGunStateBackground → ShowGunNumber`。
- `GunStateExtraInfoController::Extra` 入口 `0x2fcf79c`，NRE 出现在 `0x2fcfd58` 文本段；`GunStateRightSideController::InitView` 最后调用 `Extra`。

证据：`.tmp/r17_g2/extra_rt.txt` 第 1 行起是 `0x2fcf79c` 的 `Extra` 反汇编；`docs/WORKFLOW_FIX_REPORT_10.md:299` 记录了 `InitData` 顺序、`Extra` 地址和「`InitView` 未返回，`InitData` 停在 `LoadPic` 之前」的结论。

因此现象是：`mRightController.Init` 里的 `Extra` 先抛 NRE，`InitView` 没有返回，`InitData` 根本走不到 `LoadPic` 和 `ShowGunNumber`。大立绘没有被加载，编号 TMP 标签保持 prefab 默认文本 **999**——999 不是算出来的 uiId，而是「没赋值」的默认值。

### 2.3 第三环：logcat 的修复前 / 修复后对照

**修复前（R18，`docs/shots_r18/m887_logcat.log:215-219` 是 `[Error]` 栈，`:223-227` 是随后同一条异常的 E 级栈）**：

```text
11-02 11:09:34.723  E Unity : NullReferenceException: Object reference not set to an instance of an object.
11-02 11:09:34.723  E Unity :   at GunStateExtraInfoController.Extra () [0x00000]
11-02 11:09:34.723  E Unity :   at GunStateRightSideController.InitView () [0x00000]
11-02 11:09:34.723  E Unity :   at GunStateController.InitData (...) [0x00000]
11-02 11:09:34.723  E Unity :   at IllustratedBookCharacterListLabelController.OpenNewGunState () [0x00000]
```

同一份 R18 日志中 `character_m887_spine.ab` 的 grep 为 **0**；93R 同样 0。即修复前依赖包确实没有加载。

**修复后（R19，`docs/shots_r19/m887_logcat.log:211`）**：

```text
11-02 14:34:44.006 13248 13347 I Unity : [Log]<color=#09F7F7>加载热更资源包名a484bfd99a67f68909c618ba46399ad2character_m887_spine.ab571.4825</color>
```

`NullReferenceException` 计数 **0**；带 `Unity` 标签的 `Exception` 计数 **0**。93R 在 `docs/shots_r19/93r_logcat.log:39` 加载 `character_93r_spine.ab`；RexAlpha 在 `rex_logcat.log:36`；HTI 在 `hti_logcat.log:37`；已拥有对照 402 在 `402_logcat.log:41` 加载 `charactermartinihenryspine.ab`。未拥有的 HiPointC9 日志中没有 `character_*_spine.ab`，也没有 `Extra` 栈。

> 行号说明：ask 记录 M887 的加载行是 `m887_logcat.log:196`；当前文件里 `character_m887_spine.ab` 的实际行号是 **211**（同一行内容，文件在采集后行号有偏移）。本报告以当前文件实际行号为准。

### 2.4 第四环：requests.log 证明客户端拉到了新清单

报告员实跑读取 `gfserver/server/logs/requests.log`：

```text
209555:  -> 200 oss config ... -> ResConfigLocal (3455727B)   # 重启前，旧清单
209561:  -> 200 oss config ... -> ResConfigLocal (3455727B)
209779:  -> 200 oss config ... -> ResConfigLocal (3460185B)   # 冷启动后，新清单
209785:  -> 200 oss config ... -> ResConfigLocal (3460185B)
```

客户端没有弹资源更新框；在「点击屏幕开始」界面点了两次进标题页，再点「游戏开始」进主界面，随后两次拉取都是 3,460,185 B，与写盘后的新文件字节数一致。也就是说，客户端确实采用了新清单，而不是继续用旧缓存。

### 2.5 为什么未拥有的枪看起来正常

`gfserver/server/content/player/l1.json` 的 `user_info.gun_collect` 是 423 项逗号分隔字符串；报告员实跑检查：

```text
424=True 419=True 402=True 407=True 420=True 421=False
```

HiPointC9（421）不在已拥有列表里，图鉴列表对它走的是「未拥有」展示分支：不实例化 `GunStateExtraInfoController.Extra` 的详情页链路，也不加载 `character_hipointc9_spine`。所以它在修复前就是正常的黑剪影，这次也没有变化（`c9_logcat.log`：0 条 NRE、0 条 `Extra` 栈、0 个 spine 包）。这也是为什么「只有已拥有的枪坏、未拥有的枪正常」。

---

## 3. 修复内容

### 3.1 写盘结果

本轮执行记录与报告员复核：

| 项 | 值 | 来源 |
|---|---|---|
| applied | true | `.tmp/fixspine/write.json` 的 `dry=false` + `write.log` 末尾「已写」 |
| resVison | `190224` → `190225` | 解析备份 / 现役清单 |
| 新文件 | 3,460,185 B | `stat`：`gfserver/server/data/cdn/ResConfigLocal` |
| 备份 | 3,455,727 B，sha256 `4160bf645321d26a0cc547dc824d8403c25aeee01caa1ac8d542604490565202` | `sha256sum` |
| 改动行 | 197 | 备份/现役逐行 diff |
| 跳过行 | 21 | `.tmp/fixspine/write.json` 的 `skipped` |
| 官方照抄 | 0 | `fromOfficial=[]` |
| 来源 | 197 行全部 `source=template` | `.tmp/fixspine/write.json` |
| 自校验 | true | `selfCheckOk=true`；`write.log`「自校验：通过」 |
| 写后复核 | Base/Add 条目字段完全相同；99,121 行中仅 197 行 hasCodes 由空变非空；pathKey/resName/abName/prefabName/hashCode/packing 零变化 | `.tmp/fixspine/write.json` 的自校验明细 |

### 3.2 补码规则

对每个空的 `/DaBao/Spine/*.prefab` 行，按「模板行 → 资产名 → 把模板枪名 token 换成目标枪名 → 查目标码」推导；共享码（资产名里不含枪名 token）原样保留。规则落在两类：

- **14 码行**：7 个动画共享码（`414034/414036/414038/414040/414042/414044/414046`，落 `asset_animation`）+ 6 个专属码（落 `character_<code>_spine`）+ `414066`（`<清单外>`）。
- **7 码行**：6 个专属码（落 `character_<code>_spine`）+ `414066`（`<清单外>`）。正常 R 行实测只有这 1 个共享码；带 Animator 的已知正常基础行才有 8 个共享码（7 动画 + 414066）。

统计（报告员实跑，现役清单）：

```text
197 行 = 94 行 ×14 码 + 103 行 ×7 码
码位 2,037 = 专属 1,182（996 个不同码）+ 动画 658（7 个不同码）+ 414066 197（1 个码）
不同码 1,004 = 996 + 7 + 1
```

`414066` 是既有共享哨兵码，不是本轮编造：备份清单里已被 14,486 行引用；官方 `gfserver/tools/resdata_mono.bin`（94,426 行，resVison 190110）里 0 个资产行、但被引用 14,481 次。它在本次 197 行里原样保留，落包记为 `<清单外>`。

官方同名目标行核对（报告员实跑解析 `resdata_mono.bin`）：

```text
Assets/Resources/DaBao/Spine/R_03type.prefab                          hasCodes=[]
Assets/Resources/DaBao/Spine/Furniture/qjyd_202206_decoTelephone.prefab hasCodes=[]
Assets/Resources/DaBao/Spine/R_CLEAR_505.prefab                       hasCodes=[]
Assets/Resources/DaBao/Spine/R_FAIL_506.prefab                        hasCodes=[]
```

官方这 4 行都是空码，所以没有可照抄的内容；`fromOfficial=[]`，这 4 行按「无目标包」落入 skipped。

### 3.3 10 把重点枪的 20 行（逐码落包）

以下 20 行是 ask 明确展开的行；`code -> landing` 按码在 `hasCodes` 中的原顺序排列。

| pathKey（`Assets/Resources/DaBao/Spine/` 下） | 码数 | 每个码落在哪个包 |
|---|---|---|
| M887.prefab | 14 | 414034 -> asset_animation; 583922 -> character_m887_spine; 414036 -> asset_animation; 414038 -> asset_animation; 583926 -> character_m887_spine; 414066 -> <清单外>; 583927 -> character_m887_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 583928 -> character_m887_spine; 583924 -> character_m887_spine; 583925 -> character_m887_spine |
| R_M887.prefab | 7 | 583922 -> character_m887_spine; 583930 -> character_m887_spine; 583929 -> character_m887_spine; 583926 -> character_m887_spine; 414066 -> <清单外>; 583927 -> character_m887_spine; 583924 -> character_m887_spine |
| 93R.prefab | 14 | 414034 -> asset_animation; 584659 -> character_93r_spine; 414036 -> asset_animation; 414038 -> asset_animation; 584663 -> character_93r_spine; 414066 -> <清单外>; 584664 -> character_93r_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584665 -> character_93r_spine; 584661 -> character_93r_spine; 584662 -> character_93r_spine |
| R_93R.prefab | 7 | 584669 -> character_93r_spine; 584668 -> character_93r_spine; 584672 -> character_93r_spine; 414066 -> <清单外>; 584671 -> character_93r_spine; 584666 -> character_93r_spine; 584670 -> character_93r_spine |
| ChiappaTripleCrown.prefab | 14 | 414034 -> asset_animation; 585158 -> character_chiappatriplecrown_spine; 414036 -> asset_animation; 414038 -> asset_animation; 585162 -> character_chiappatriplecrown_spine; 414066 -> <清单外>; 585163 -> character_chiappatriplecrown_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 585164 -> character_chiappatriplecrown_spine; 585160 -> character_chiappatriplecrown_spine; 585161 -> character_chiappatriplecrown_spine |
| R_ChiappaTripleCrown.prefab | 7 | 585158 -> character_chiappatriplecrown_spine; 585166 -> character_chiappatriplecrown_spine; 585165 -> character_chiappatriplecrown_spine; 585162 -> character_chiappatriplecrown_spine; 414066 -> <清单外>; 585163 -> character_chiappatriplecrown_spine; 585160 -> character_chiappatriplecrown_spine |
| HecateII.prefab | 14 | 414034 -> asset_animation; 584378 -> character_hecateii_spine; 414036 -> asset_animation; 414038 -> asset_animation; 584382 -> character_hecateii_spine; 414066 -> <清单外>; 584383 -> character_hecateii_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584384 -> character_hecateii_spine; 584380 -> character_hecateii_spine; 584381 -> character_hecateii_spine |
| R_HecateII.prefab | 7 | 584378 -> character_hecateii_spine; 584386 -> character_hecateii_spine; 584385 -> character_hecateii_spine; 584382 -> character_hecateii_spine; 414066 -> <清单外>; 584383 -> character_hecateii_spine; 584380 -> character_hecateii_spine |
| HTI.prefab | 14 | 414034 -> asset_animation; 584432 -> character_hti_spine; 414036 -> asset_animation; 414038 -> asset_animation; 584436 -> character_hti_spine; 414066 -> <清单外>; 584437 -> character_hti_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584438 -> character_hti_spine; 584434 -> character_hti_spine; 584435 -> character_hti_spine |
| R_HTI.prefab | 7 | 584442 -> character_hti_spine; 584441 -> character_hti_spine; 584445 -> character_hti_spine; 414066 -> <清单外>; 584444 -> character_hti_spine; 584439 -> character_hti_spine; 584443 -> character_hti_spine |
| IA2.prefab | 14 | 414034 -> asset_animation; 584138 -> character_ia2_spine; 414036 -> asset_animation; 414038 -> asset_animation; 584142 -> character_ia2_spine; 414066 -> <清单外>; 584143 -> character_ia2_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584144 -> character_ia2_spine; 584140 -> character_ia2_spine; 584141 -> character_ia2_spine |
| R_IA2.prefab | 7 | 584138 -> character_ia2_spine; 584146 -> character_ia2_spine; 584145 -> character_ia2_spine; 584142 -> character_ia2_spine; 414066 -> <清单外>; 584143 -> character_ia2_spine; 584140 -> character_ia2_spine |
| Mini14.prefab | 14 | 414034 -> asset_animation; 584423 -> character_mini14_spine; 414036 -> asset_animation; 414038 -> asset_animation; 584427 -> character_mini14_spine; 414066 -> <清单外>; 584428 -> character_mini14_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584429 -> character_mini14_spine; 584425 -> character_mini14_spine; 584426 -> character_mini14_spine |
| R_Mini14.prefab | 7 | 584423 -> character_mini14_spine; 584431 -> character_mini14_spine; 584430 -> character_mini14_spine; 584427 -> character_mini14_spine; 414066 -> <清单外>; 584428 -> character_mini14_spine; 584425 -> character_mini14_spine |
| RexAlpha.prefab | 14 | 414034 -> asset_animation; 584968 -> character_rexalpha_spine; 414036 -> asset_animation; 414038 -> asset_animation; 584972 -> character_rexalpha_spine; 414066 -> <清单外>; 584973 -> character_rexalpha_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584974 -> character_rexalpha_spine; 584970 -> character_rexalpha_spine; 584971 -> character_rexalpha_spine |
| R_RexAlpha.prefab | 7 | 584968 -> character_rexalpha_spine; 584976 -> character_rexalpha_spine; 584975 -> character_rexalpha_spine; 584972 -> character_rexalpha_spine; 414066 -> <清单外>; 584973 -> character_rexalpha_spine; 584970 -> character_rexalpha_spine |
| wz63.prefab | 14 | 414034 -> asset_animation; 583994 -> character_wz63_spine; 414036 -> asset_animation; 414038 -> asset_animation; 583998 -> character_wz63_spine; 414066 -> <清单外>; 583999 -> character_wz63_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584000 -> character_wz63_spine; 583996 -> character_wz63_spine; 583997 -> character_wz63_spine |
| R_wz63.prefab | 7 | 583990 -> character_wz63_spine; 583989 -> character_wz63_spine; 583993 -> character_wz63_spine; 414066 -> <清单外>; 583992 -> character_wz63_spine; 583987 -> character_wz63_spine; 583991 -> character_wz63_spine |
| XCR.prefab | 14 | 414034 -> asset_animation; 584841 -> character_xcr_spine; 414036 -> asset_animation; 414038 -> asset_animation; 584845 -> character_xcr_spine; 414066 -> <清单外>; 584846 -> character_xcr_spine; 414040 -> asset_animation; 414042 -> asset_animation; 414044 -> asset_animation; 414046 -> asset_animation; 584847 -> character_xcr_spine; 584843 -> character_xcr_spine; 584844 -> character_xcr_spine |
| R_XCR.prefab | 7 | 584837 -> character_xcr_spine; 584836 -> character_xcr_spine; 584840 -> character_xcr_spine; 414066 -> <清单外>; 584839 -> character_xcr_spine; 584834 -> character_xcr_spine; 584838 -> character_xcr_spine |

### 3.4 其余 177 行

除上面 20 行外的 177 行，全部按同一 `derive()` 规则填入并通过落包核对：

```text
177 行 = 84 行 ×14 码 + 93 行 ×7 码
其中：直接子目录 157 行、Furniture 子目录 17 行、Build 子目录 3 行
```

每行的专属码都落在 `character_<leaf>_spine`（R 行按去掉 `R_` 的底层角色名落包），`414066` 落 `<清单外>`；没有一行出现多包或空包。完整的 `pathKey / 码数 / 落包` 见 **附录 B**。

作为分布核对：197 行整体是「直接子目录 177 行 + Furniture 17 行 + Build 3 行」；附录 B 的 177 行是「非 20 行」的另一个集合，两者数字相同但口径不同，避免混淆。

### 3.5 自校验与独立探针

**(1) MartiniHenry 自身模板反推（硬门槛，写盘前）**

用正式模板规则（`TEMPLATES` 第一项即 MartiniHenry 自身）反推，得到：

```text
[414034,468440,414036,414038,468442,414066,468444,414040,414042,414044,414046,468446,468448,468450]
```

与其现有 `hasCodes` 完全一致（同码同序）。`write.log` 记录「自校验：通过 / MartiniHenry.prefab -> 逐码一致」。

**(2) M1895_10507 自身模板 round-trip**

```text
[414034,466952,466954,466958,466960,414036,414038,414066,466962,414040,466956,414042,414044,414046]
```

同样逐码一致。

**(3) 模板唯一性**

全表 2,708 个非空基础 spine prefab 行作候选模板反推 MartiniHenry，只有 MartiniHenry 自身能复现该码序（跨枪模板码序不同），所以自校验按自身模板做。

**(4) 逐行 PPtr 回查**

用同一 `derive()` 填出的 197 行，逐行回查 `resource_spine.ab` / `resourcespineadd.ab` 里真实 prefab 的 PPtr：

```text
SkeletonData 197/197
Material     197/197
Animator 与共享码数（8 或 1） 197/197
```

输出见 `.tmp/fixspine/pptr_validate3.txt`。

**(5) 落包复核（报告员实跑）**

用现役清单重新计算 197 行每个码的 `hashCode -> abName` 映射，并与 `write.json` 的 `landing` 逐项比对：

```text
rows checked 197  bad 0
dangling codes {414066}
ambiguous count 0
```

即除 414066 外，所有码都唯一落在一个包；没有任何码出现多包歧义。

**(6) 写后幂等性**

对写后的清单再跑一次 `--dry`（`.tmp/fixspine/post_dry.log`）：目标空行只剩 21 个，可填 0 行；说明 197 行已经写入，重复运行不会二次改写。

### 3.6 跳过的 21 行

| # | pathKey（`Assets/Resources/DaBao/Spine/` 下） | 跳过原因 |
|---|---|---|
| 1 | R_03type.prefab | 清单里没有目标包 `character_03type_spine` |
| 2 | Furniture/qjyd_202206_decoTelephone.prefab | 清单里没有目标包 `character_qjyd202206decotelephone_spine` |
| 3 | Commander/Class63/Body1.prefab | 清单里没有目标包 `character_body1_spine` |
| 4 | Commander/Class63/Body2.prefab | 清单里没有目标包 `character_body2_spine` |
| 5 | Commander/Class63/Foot1.prefab | 清单里没有目标包 `character_foot1_spine` |
| 6 | Commander/Class63/Foot2.prefab | 清单里没有目标包 `character_foot2_spine` |
| 7 | Commander/Class63/Head1.prefab | 清单里没有目标包 `character_head1_spine` |
| 8 | Commander/Class63/Head2.prefab | 清单里没有目标包 `character_head2_spine` |
| 9 | Commander/Class68/Body1.prefab | 清单里没有目标包 `character_body1_spine` |
| 10 | Commander/Class68/Body2.prefab | 清单里没有目标包 `character_body2_spine` |
| 11 | Commander/Class68/Foot1.prefab | 清单里没有目标包 `character_foot1_spine` |
| 12 | Commander/Class68/Foot2.prefab | 清单里没有目标包 `character_foot2_spine` |
| 13 | Commander/Class68/Head1.prefab | 清单里没有目标包 `character_head1_spine` |
| 14 | Commander/Class68/Head2.prefab | 清单里没有目标包 `character_head2_spine` |
| 15 | Drone 1.prefab | 清单里没有目标包 `character_drone1_spine` |
| 16 | R_CLEAR_505.prefab | 清单里没有目标包 `character_clear505_spine` |
| 17 | R_FAIL_506.prefab | 清单里没有目标包 `character_fail506_spine` |
| 18 | R_NPC_Kalina_211.prefab | `R_MartiniHenry.prefab`: 目标资产 `RNPC_Kalina_211_SkeletonData.asset` 不在清单；`R_M1895_10507.prefab`: 目标资产 `RNPC_Kalina_211.skel.bytes` 不在清单 |
| 19 | R_NPC_Kalina_212.prefab | 同上，目标资产 `RNPC_Kalina_212_SkeletonData.asset` / `RNPC_Kalina_212.skel.bytes` 不在清单 |
| 20 | R_NPC_Kalina_213.prefab | 同上，目标资产 `RNPC_Kalina_213_SkeletonData.asset` / `RNPC_Kalina_213.skel.bytes` 不在清单 |
| 21 | R_NPC_Kalina_214.prefab | 同上，目标资产 `RNPC_Kalina_214_SkeletonData.asset` / `RNPC_Kalina_214.skel.bytes` 不在清单 |

其中第 1、2、16、17 行就是官方 `resdata_mono.bin` 同名且 `hasCodes` 为空的 4 行。其余 17 行是本地清单缺少目标包或目标资产，不是本次能可信推导的。

---

## 4. 验收

### 4.1 环境与流程

- **服务端**（本轮执行记录）：14:24 执行 `gfserver\stop_server.bat`，输出 `stopped listener pid 40352 / port 80/443 free`；随后后台执行 `start_server.bat`。报告员当前复核：`serverListening=true`（`netstat -ano` 显示 `TCP 127.0.0.1:80 LISTENING 39408`）；PowerShell `Get-Process -Id 39408` 的 `StartTime = 2026/11/2 14:24:36`；`gfserver/server/logs/server_stdout.log:28031` 为 `gfserver http  http://127.0.0.1:80`。
- **冷启动 1 次**（本轮执行记录）：14:24:54 对 `127.0.0.1:16384` 执行 `am force-stop` + `adb logcat -c` + `am start`。报告员复核六份 logcat 的 Unity 进程号均为 **13248**，未发现中途重启，支持「单次冷启动、连续测 6 把枪」。
- **清单拉取**：`manifestFetched=true`；`requests.log:209779` / `:209785` 均为 `ResConfigLocal (3460185B)`；客户端没有弹资源更新框。
- **导航**（本轮执行记录）：主界面右下菜单 `(1822,1023)` → 底栏「图鉴」`(1408,1025)`。图鉴内「查找」按钮在 `(700/900/960,150)` 均无响应，改为滚动：`8+19+5` 次 `swipe (1000,850)->(1000,300)`，到达编号 416-425。
- **每次点击**：先 `adb logcat -c`，点击后 4s 与 9s 各截一张并 dump logcat。各枪点击坐标：M887 `(960,820)`、93R `(1200,350)`、RexAlpha `(1415,385)`、HiPointC9 `(1700,380)`、402 `(1415,385)`、HTI `(1147,375)`。
- **返回**：详情页左下 BACK `(70,600)` 只有一次生效，之后统一用 `keyevent 4` 稳定回列表。

### 4.2 逐枪结果

立绘区统一取 `(120,260)-(700,960)`（580×700），`open` 为点击后 4s，`5s` 为再等 5s。报告员用 PIL 对 `docs/shots_r19/` 重新统计，数值与 ask 记录逐项一致。

| 枪 | 编号显示 | 立绘区 mean RGB | std RGB | distinct | NRE 条数 | spine 包加载 | 判定 |
|---|---|---|---|---|---|---|---|
| **M887** | **424** | `[144.1, 142.5, 144.8]` | `[77.9, 74.6, 70.3]` | 45,464 | **0** | `character_m887_spine.ab`（`m887_logcat.log:211`） | **pass** |
| **93R** | **419** | `[137.8, 138.1, 137.7]` | `[83.3, 83.0, 82.0]` | 31,906 | **0** | `character_93r_spine.ab`（`93r_logcat.log:39`） | **pass** |
| RexAlpha（抽查） | 420 | `[154.9, 151.7, 150.6]` | `[75.2, 73.0, 70.7]` | 43,594 | **0** | `character_rexalpha_spine.ab`（`rex_logcat.log:36`） | **pass** |
| HTI（抽查） | 407 | `[134.7, 130.4, 122.9]` | `[74.4, 72.8, 72.1]` | 52,815 | **0** | `character_hti_spine.ab`（`hti_logcat.log:37`） | **pass** |
| 402 MartiniHenry（已拥有对照） | 402 | `[137.7, 122.0, 126.2]` | `[72.8, 74.0, 68.4]` | 92,881 | **0** | `charactermartinihenryspine.ab`（`402_logcat.log:41`） | **pass** |
| HiPointC9（未拥有对照） | 421 | `[62.1, 62.2, 62.0]` | `[92.3, 92.5, 92.2]` | 8,752 | **0** | 无 spine 包 | **pass（预期黑剪影）** |

所有 `open` 与 `5s` 图的立绘区统计逐项相同；其中未拥有的 C9 两张图 md5 也完全相同（`46ab56b3f30157b35f9a9f5309a3b941`），已拥有枪的 5s 图与 open 图 md5 不同但立绘区统计一致（live2d/时间动画在动，不是加载中）。

### 4.3 修复前 / 修复后对比

同一把 M887，同一区域 `(120,260)-(700,960)`：

| 轮次 | 编号 | 立绘区 mean RGB | std | distinct | 结论 |
|---|---|---|---|---|---|
| R18 修复前（第 11 轮报告） | **999** | `[225.1, 225.1, 225.1]` | `[25.3, 25.3, 25.3]` | 231 | 纯灰空白，编号默认 999 |
| **R19 修复后** | **424** | `[144.1, 142.5, 144.8]` | `[77.9, 74.6, 70.3]` | 45,464 | 彩色立绘，编号真实 |

修复前数值来自 `docs/WORKFLOW_FIX_REPORT_11.md` 的 1.2.3 表（该轮即 R18 实测，M887 `m887_open.png` / `m887_5s.png` 同为 `mean[225.1,225.1,225.1] std[25.3,25.3,25.3] uniq 231`）。这次不是「同一画面换个说法」，而是灰度值、色彩通道、distinct 三项都发生了数量级变化。

### 4.4 实机备注

- 所有已拥有枪（含 402 对照）都会出现 `[Error]live2d表未找到code为X的条目`（例如 `m887_logcat.log:308` 的 `code为M887`）。这是与本次 NRE 无关的既有报错；它没有阻断 spine 包加载和立绘渲染。6 次打开中每把已拥有枪各 1 条，未拥有的 C9 为 0 条。
- `GunStateExtraInfoController.Extra` 在修复后仍以 **INFO 栈**出现 2-3 次（M887 3、93R 2、RexAlpha 2、HTI 2、402 2、C9 0），伴随 `character_<code>_spine.ab` 成功加载；它不是异常栈，日志中没有对应的 `[Error]`。
- 六份 logcat 的 `NullReferenceException` 均为 0；带 `Unity` 标签的 `Exception` 也均为 0。非 Unity 的 `Exception` 是 `BestClock: java.time.DateTimeException: No network time available` 之类的系统噪声。
- 未拥有的 HiPointC9：无 `Extra` 栈、无 spine 包、0 NRE；黑剪影是未拥有展示的预期形态，不是回归。

---

## 5. 独立复核结论

**总判定：`ok=false`。**

独立复核跑了 6 项，结果如下：

| # | 检查 | 结果 | 关键数值 |
|---|---|---|---|
| 1 | resVison 恰好 +1，文件字节数符合声明 | ✅ | 备份 `'190224'` → 现役 `'190225'`；现役 3,460,185 B = 期望值；备份 3,455,727 B；全部 scalar 中只有 resVison 不同，head 与 encryptABNames 完全相同 |
| 2 | 备份空 hasCodes、现役非空的 DaBao/Spine prefab 行数 = 197 | ✅ | 197 行由 `[]` 变非空；直接子目录 177 + Furniture 17 + Build 3；备份同范围空行 218，现役仍空 21；与 `write.json` 的 `rows=197/skipped=21` 逐码逐序一致 |
| 3 | 每个新填码都能在清单里查到对应资产行（无悬空码） | ❌ | 2,037 个码位 / 1,004 个不同码；1,003 个可解析；**414066 悬空** |
| 4 | 枪专属码落包 = `character_<code>_spine`（R_ 行同理）；共享码为其它枪共用组 | ✅ | 专属 1,182 码位 / 996 不同码全部落预期包；121 个非 R 行 → 120 个 `character_*_spine` 包（hideaway 根目录与 Build/ 两行共用）；76 个 R 行按去掉 `R_` 的角色名落包；落包违规 0 |
| 5 | 其余行与备份逐字段一致 | ✅ | 99,121 vs 99,121，顺序一致；98,924 行全同；197 行仅 hasCodes 由 `[]` 变非空；6,321 个 AB 条目全同；raw 差 8,148 B = 2,037×4；head/enc 相等 |
| 6 | MartiniHenry 既有 hasCodes 未被动过 | ✅ | MartiniHenry 相关 84 行；备份非空 24 行逐码相同；`MartiniHenry.prefab` 的 14 码前后完全一致；仅 `MartiniHenry_11301.prefab` 与 `R_MartiniHenry_11301.prefab` 由空变非空（属 197 改动行） |

### 5.1 未过项：414066 悬空

独立复核的 `problems` 原文要点：

> 414066 悬空（第 3 项因此不通过）：本次 197 个改动行各新增 1 个 414066，共 197 处；现役清单中不存在任何 `hashCode=414066` 的资产行，官方 `resdata_mono.bin` 同样 0 条（但被引用 14,481 次），备份中已有 14,486 行引用。它是既有共享哨兵码、并非本次编造，但按「每个新填的码都能查到对应资产行、不存在悬空码」的判据仍属悬空，需确认客户端对未知码的容错，或补齐该行。

报告员实跑补充核对：

```text
现役清单 414066 资产行 = 0
备份清单 414066 资产行 = 0，引用行 = 14,486
现役清单 414066 引用行 = 14,683   # 14,486 + 197
官方 resdata_mono.bin 414066 资产行 = 0，引用行 = 14,481
```

这与独立复核的数字一致。结论是：**414066 不是本轮新造出来的码，而是官方和备份里都存在的共享哨兵；本轮沿用了它，因此按「新填码必须全部可解析」的审计口径，这一项不能算通过。**

需要说明的是：实机 6 次打开没有出现与 414066 相关的报错，客户端正常加载了本次打开的 5 把被改枪对应的 spine 包（10 个改动行）并渲染立绘；这说明客户端在本次路径上**没有因 414066 报错**。但这只是「未观察到失败」，不等于证明了客户端对所有未知码都容错，也不等于官方语义就是「无资产行的哨兵」。是否接受这一状态，见第 6 节。

### 5.2 报告员对复核结论的复核

- 独立复核的第 1、2、4、5、6 项的关键数值与报告员的解析结果一致；第 3 项的 414066 也复现。
- 报告员额外做的 `197 行 landing` 逐项比对：`bad=0`、`ambiguous=0`、悬空集合仅 `{414066}`；见 3.5(5)。
- 报告员额外做的写后幂等 dry-run：可填 0 行、21 行仍跳过；见 3.5(6)。
- 报告员额外做的 `verify_manifest_full` / `manifest_diff`：均 exit=0；见 4.1 与 3.1。

---

## 6. 未覆盖 / 已知缺口

### 6.1 414066 悬空（独立复核唯一未过项）

- 影响面：197 个改动行各 1 处，共 197 处；现役清单无 `hashCode=414066` 的资产行。
- 现状：官方清单同样 0 个资产行、但被引用 14,481 次；备份已有 14,486 行引用。它是既有共享哨兵，不是本次编造。
- 本轮实机未观察到失败：6 次打开均 0 NRE，spine 包正常加载。
- 未覆盖：没有做「客户端遇到未知码时是否静默跳过 / 是否会在别的 UI 路径报错」的专项验证；没有补 414066 的资产行。
- 处理建议：优先按官方同款行为接受，并在后续版本观察；如果要让独立复核转绿，需要确认 414066 在客户端的语义后补一行资产，或从 197 行里去掉它（但会偏离 MartiniHenry/官方模板，需另行验证）。

### 6.2 21 行仍为空

- 21 行跳过原因见 3.6：4 行是官方同名且官方也为空；13 行是本地清单没有目标 `character_*_spine` 包（Commander/Drone 等）；4 行是 NPC Kalina 的目标资产不在清单。
- 本轮**没有**尝试为这 21 行补包、补资产或造假码；它们仍保持空 hasCodes。
- 未覆盖：这 21 行对应的图鉴/场景是否也有 999/灰白问题，本轮没有逐项实机打开。

### 6.3 官方包缺口（有回退，不影响本次）

- M887 在清单中没有独立的共享头像图资产行：M887 的头像/图片类资产只有 `Assets/Resources/DaBao/Pics/Icons/Skill/M887Skill.prefab`、`Assets/Resources/DaBao/Pics/Guns/M887/M887_big.prefab`、`M887_small.prefab`、`Assets/Characters/M887/Pic/pic_M887.png` 及 `_D`/`_N` 变体（另有 `M887.prefab` / `R_M887.prefab` 与 `character_m887_spine` 下的 6 个 spine 资产，不属于头像图）。
- 本轮记录到两只枪没有 `_big_HE` 高清大图；报告员抽查 M887、93R 的 `_big_HE.prefab` 行数均为 0（全清单 `_big_HE` 共 365 行，均不含这两把）。这是官方资源包本身的缺口，客户端有回退，不影响本次编号和普通立绘验收；本轮未修。

### 6.4 运行时覆盖范围

- 实机只打开了 6 把枪：M887、93R、RexAlpha、HTI、402、HiPointC9。其中 402 是已拥有对照，其 `MartiniHenry.prefab` 本来就有 hasCodes，不在 197 个改动行内；其余 5 把被改枪对应 10 个改动行（每把 base + R）被打开详情页，其中 C9 未拥有，走黑剪影分支、不加载 spine。
- 其余 187 个改动行（197 - 10）只有清单/PPtr/落包层面的静态校验，**没有逐行进游戏打开**。
- 未覆盖：其他已拥有枪的详情页、图鉴列表滚动到更后编号、皮肤/换装分支、战斗内 spine 加载、长时间挂机。

### 6.5 本轮未重复做的检查

- 反汇编没有在本轮重跑；`0x2c9bf4c` / `0x2fcf79c` 等地址来自前几轮（`.tmp/r17_g2/extra_rt.txt`、`docs/WORKFLOW_FIX_REPORT_10.md:299`）。如果客户端包体变更，地址需要重新确认。
- 没有重新做「官方客户端二进制行为」对照；只对照了官方 `resdata_mono.bin` 的清单行。
- 没有做性能/内存/包体增长测试；清单只增加 4,458 字节（3,455,727 → 3,460,185），raw 增加 8,148 字节，未观察到加载变慢，但未做量化。

### 6.6 截图清理

`docs/shots_r19/` 会在报告写完后被删除。正文已经保留每张图的文件名、编号、像素统计、logcat 行号；结论不依赖图片继续存在。若要复查原始截图，需要在清理前另存。

---

## 7. 回滚步骤

### 7.1 备份与当前状态

```text
备份：gfserver/server/data/cdn/ResConfigLocal.pre_spineauto.bak
  大小 3,455,727 B
  sha256 4160bf645321d26a0cc547dc824d8403c25aeee01caa1ac8d542604490565202
现役：gfserver/server/data/cdn/ResConfigLocal
  大小 3,460,185 B
  sha256 e4bac176566bd605299e2c57a9b7749040fc1ab8345f938f32d9867b3df0a938
```

### 7.2 回滚操作（必须在还原后把 resVison 再 +1）

客户端已经缓存了 190225；如果直接把备份（190224）还原回去，版本号比本地低，客户端不会重拉。正确顺序：

1. 停服：`gfserver\stop_server.bat`，确认 80/443 释放。
2. 把现役清单另存一份（便于再次回滚），例如 `ResConfigLocal.pre_rollback12.bak`。
3. 用备份覆盖现役：
   ```bash
   cp gfserver/server/data/cdn/ResConfigLocal.pre_spineauto.bak \
      gfserver/server/data/cdn/ResConfigLocal
   ```
4. 把 resVison 从 `190224` 改成 `190226`（不是 190225）。报告员已在备份副本上验证过以下脚本，输出 3,455,727 B，且与备份逐字节只差 1 个字节（偏移 4598，`4`→`6`），99,121 行、M887 `hasCodes=[]`：
   ```bash
   python -I - <<'PY'
   import sys
   sys.path.insert(0, r'D:/claude/gf/gfserver/tools')
   import trim_manifest as tm
   from fix_spine_hascodes import load_shell_raw
   from pathlib import Path

   p = r'D:/claude/gf/gfserver/server/data/cdn/ResConfigLocal'
   env, obj, raw = load_shell_raw(p)
   head, sc, lists, enc, tail_off = tm.parse(raw)
   sc['resVison'] = '190226'
   obj.set_raw_data(tm.serialize(head, sc, lists, enc) + raw[tail_off:])
   Path(p).write_bytes(env.file.save(packer='lz4'))
   print('resVison=', sc['resVison'], 'bytes=', Path(p).stat().st_size)
   PY
   ```
5. 启动：`gfserver\start_server.bat`，确认 `netstat` 里 `127.0.0.1:80` 为 LISTENING。
6. 客户端冷启动（`am force-stop` + `logcat -c` + `am start`），在 `requests.log` 确认拉到的是回滚后的清单（版本 190226，文件大小 3,455,727 B）。
7. 验证：打开 M887/93R，应回到 999/灰白（这是回滚的预期结果，不是新问题）。

### 7.3 只回滚清单，不动物理文件

本次只改了 `ResConfigLocal` 一个文件；没有改客户端代码、没有改 `android3060` 下的 `.ab`、没有改 `resdata_mono.bin`、没有改 L1 存档。回滚只需要还原清单；上面的脚本只动 resVison，其余内容与备份逐字节一致。

---

## 附录 A：证据索引

| 证据 | 路径 / 行号 | 用途 |
|---|---|---|
| 写盘计划（197 行、21 跳过、fromOfficial=[]、selfCheckOk=true） | `.tmp/fixspine/write.json` | 第 3 节 |
| 写盘日志（逐行 FIX/SKIP、自校验、resVison） | `.tmp/fixspine/write.log` | 第 3 节 |
| PPtr 回查（197/197） | `.tmp/fixspine/pptr_validate3.txt` | 3.5 |
| 写后幂等 dry-run | `.tmp/fixspine/post_dry.log` | 3.5 |
| 旧清单 | `gfserver/server/data/cdn/ResConfigLocal.pre_spineauto.bak` | 第 2、3、7 节 |
| 新清单 | `gfserver/server/data/cdn/ResConfigLocal` | 第 2、3、7 节 |
| 清单全量校验 | `python -I tools/verify_manifest_full.py --manifest server/data/cdn/ResConfigLocal` → exit=0，6321/6321 ok | 3.1、4.1 |
| 清单 diff | `python -I tools/manifest_diff.py --old ...pre_spineauto.bak --new ...ResConfigLocal` → exit=0，6321→6321 | 3.1 |
| 修复前 NRE 栈 | `docs/shots_r18/m887_logcat.log:215-219` | 2.3 |
| 修复后 spine 加载 | `docs/shots_r19/m887_logcat.log:211`、`93r_logcat.log:39`、`rex_logcat.log:36`、`hti_logcat.log:37`、`402_logcat.log:41` | 2.3、4.2 |
| 清单拉取 | `gfserver/server/logs/requests.log:209779`、`:209785` | 2.4 |
| 服务端启动 | `gfserver/server/logs/server_stdout.log:28031`；`netstat` pid 39408；StartTime 14:24:36 | 4.1 |
| 反汇编（Extra 入口） | `.tmp/r17_g2/extra_rt.txt` 第 1 行起 | 2.2 |
| InitData 顺序 / Extra 地址 | `docs/WORKFLOW_FIX_REPORT_10.md:299` | 2.2 |
| 修复前灰度数值 | `docs/WORKFLOW_FIX_REPORT_11.md` 1.2.3 表 | 4.3 |
| L1 拥有关系 | `gfserver/server/content/player/l1.json` 的 `user_info.gun_collect`（423 项） | 2.5 |
| 截图（清理前） | `docs/shots_r19/*.png` | 4.2 |

---

## 附录 B：其余 177 行逐行清单

说明：`pathKey` 已去掉统一前缀 `Assets/Resources/DaBao/Spine/`；`码数` 为 14 或 7；`专属落包` 是 6 个专属码所在的 `character_<code>_spine`，其余码为 7 个 `asset_animation`（仅 14 码行）+ `414066`（`<清单外>`）。

| # | pathKey | 码数 | 专属落包 |
|---|---|---|---|
| 1 | 2025Afterword_Dinergate.prefab | 7 | character_2025afterword_dinergate_spine |
| 2 | 63type_enemy.prefab | 14 | character_63type_enemy_spine |
| 3 | assassin_M.prefab | 14 | character_assassin_m_spine |
| 4 | Beak_M16_ally.prefab | 14 | character_beak_m16_ally_spine |
| 5 | BossLunasia.prefab | 14 | character_bosslunasia_spine |
| 6 | BossWilliam.prefab | 14 | character_bosswilliam_spine |
| 7 | BossWilliam_NoAam.prefab | 14 | character_bosswilliam_noaam_spine |
| 8 | BrenTen_enemy.prefab | 14 | character_brenten_enemy_spine |
| 9 | Build/hideaway.prefab | 14 | character_hideaway_spine |
| 10 | Build/lighttrap.prefab | 7 | character_lighttrap_spine |
| 11 | Build/William_monitor.prefab | 7 | character_william_monitor_spine |
| 12 | Dandelion_Dinergate.prefab | 14 | character_dandelion_dinergate_spine |
| 13 | Dandelion_TT33.prefab | 14 | character_dandelion_tt33_spine |
| 14 | EF88.prefab | 14 | character_ef88_spine |
| 15 | FNP9_enemy.prefab | 14 | character_fnp9_enemy_spine |
| 16 | Furniture/202507Activity_Kalina_Cat.prefab | 7 | character_202507activity_kalina_cat_spine |
| 17 | Furniture/2025NationalDay_Dinergate.prefab | 7 | character_2025nationalday_dinergate_spine |
| 18 | Furniture/Carnival202505.prefab | 7 | character_carnival202505_spine |
| 19 | Furniture/NewYear2025_deco_A.prefab | 7 | character_newyear2025_deco_a_spine |
| 20 | Furniture/NewYear2025_deco_B.prefab | 7 | character_newyear2025_deco_b_spine |
| 21 | Furniture/NewYear2025_deco_C.prefab | 7 | character_newyear2025_deco_c_spine |
| 22 | Furniture/NewYear2025_deco_D.prefab | 7 | character_newyear2025_deco_d_spine |
| 23 | Furniture/SteamReturn.prefab | 7 | character_steamreturn_spine |
| 24 | Furniture/Stephen_Dinergate.prefab | 7 | character_stephen_dinergate_spine |
| 25 | Furniture/WhiteV2025_6p62Decoration.prefab | 7 | character_whitev2025_6p62decoration_spine |
| 26 | Furniture/WhiteV2025_Arcade.prefab | 7 | character_whitev2025_arcade_spine |
| 27 | Furniture/WhiteV2025_WeaponDisplayStand.prefab | 7 | character_whitev2025_weapondisplaystand_spine |
| 28 | hideaway.prefab | 14 | character_hideaway_spine |
| 29 | HiPointC9.prefab | 14 | character_hipointc9_spine |
| 30 | IDW_enemy.prefab | 14 | character_idw_enemy_spine |
| 31 | KalinaOL_battle.prefab | 14 | character_kalinaol_battle_spine |
| 32 | L85A1_enemy.prefab | 14 | character_l85a1_enemy_spine |
| 33 | LR300.prefab | 14 | character_lr300_spine |
| 34 | Lunasia.prefab | 14 | character_lunasia_spine |
| 35 | M&P9.prefab | 14 | character_m&p9_spine |
| 36 | Maxim9.prefab | 14 | character_maxim9_spine |
| 37 | Mx4Storm.prefab | 14 | character_mx4storm_spine |
| 38 | NewYear2025_bonus.prefab | 7 | character_newyear2025_bonus_spine |
| 39 | NPC_Kalina_Blazar1.prefab | 14 | character_npc_kalina_blazar1_spine |
| 40 | R_EF88.prefab | 7 | character_ef88_spine |
| 41 | R_HiPointC9.prefab | 7 | character_hipointc9_spine |
| 42 | R_LR300.prefab | 7 | character_lr300_spine |
| 43 | R_M&P9.prefab | 7 | character_m&p9_spine |
| 44 | R_Maxim9.prefab | 7 | character_maxim9_spine |
| 45 | R_Mx4Storm.prefab | 7 | character_mx4storm_spine |
| 46 | R_SSGM1.prefab | 7 | character_ssgm1_spine |
| 47 | R_TT33Mod.prefab | 7 | character_tt33mod_spine |
| 48 | R_Type53.prefab | 7 | character_type53_spine |
| 49 | R_Unica6.prefab | 7 | character_unica6_spine |
| 50 | SpectreM4_enemy.prefab | 14 | character_spectrem4_enemy_spine |
| 51 | SSGM1.prefab | 14 | character_ssgm1_spine |
| 52 | TT33Mod.prefab | 14 | character_tt33mod_spine |
| 53 | Type53.prefab | 14 | character_type53_spine |
| 54 | Unica6.prefab | 14 | character_unica6_spine |
| 55 | WhiteV2025_KalinaCat.prefab | 7 | character_whitev2025_kalinacat_spine |
| 56 | 06TypeSMG_30026.prefab | 14 | character_06typesmg_30026_spine |
| 57 | 2025Anniversay_1.prefab | 7 | character_2025anniversay_1_spine |
| 58 | 357_11206.prefab | 14 | character_357_11206_spine |
| 59 | 64type_11604.prefab | 14 | character_64type_11604_spine |
| 60 | 6P62_30037.prefab | 14 | character_6p62_30037_spine |
| 61 | 79type_11304.prefab | 14 | character_79type_11304_spine |
| 62 | 88type_11406.prefab | 14 | character_88type_11406_spine |
| 63 | 88type_11609.prefab | 14 | character_88type_11609_spine |
| 64 | 95type_11502.prefab | 14 | character_95type_11502_spine |
| 65 | 9A91_11405.prefab | 14 | character_9a91_11405_spine |
| 66 | A91_11307.prefab | 14 | character_a91_11307_spine |
| 67 | Ak5_11306.prefab | 14 | character_ak5_11306_spine |
| 68 | AUGPARA_30038.prefab | 14 | character_augpara_30038_spine |
| 69 | Beowulf_30028.prefab | 14 | character_beowulf_30028_spine |
| 70 | BrenTen_11507.prefab | 14 | character_brenten_11507_spine |
| 71 | CBJMS_11305.prefab | 14 | character_cbjms_11305_spine |
| 72 | CETME556_11704.prefab | 14 | character_cetme556_11704_spine |
| 73 | DSR50_11401.prefab | 14 | character_dsr50_11401_spine |
| 74 | FO12_30030.prefab | 14 | character_fo12_30030_spine |
| 75 | Furniture/202505Activity_ 1.prefab | 7 | character_202505activity_ 1_spine |
| 76 | Furniture/202505Activity_ 2.prefab | 7 | character_202505activity_ 2_spine |
| 77 | Furniture/2025Anniversay_2.prefab | 7 | character_2025anniversay_2_spine |
| 78 | Furniture/2025Anniversay_3.prefab | 7 | character_2025anniversay_3_spine |
| 79 | Furniture/2025Anniversay_4.prefab | 7 | character_2025anniversay_4_spine |
| 80 | G28_11606.prefab | 14 | character_g28_11606_spine |
| 81 | G41_11402.prefab | 14 | character_g41_11402_spine |
| 82 | G43_11506.prefab | 14 | character_g43_11506_spine |
| 83 | GeneralLiu_11603.prefab | 14 | character_generalliu_11603_spine |
| 84 | HK416_30033.prefab | 14 | character_hk416_30033_spine |
| 85 | HK433_11501.prefab | 14 | character_hk433_11501_spine |
| 86 | HowaType89_11508.prefab | 14 | character_howatype89_11508_spine |
| 87 | Ithaca37_11204.prefab | 14 | character_ithaca37_11204_spine |
| 88 | JS9mm_30036.prefab | 14 | character_js9mm_30036_spine |
| 89 | LTLX7000_30029.prefab | 14 | character_ltlx7000_30029_spine |
| 90 | Lusa_11303.prefab | 14 | character_lusa_11303_spine |
| 91 | LWMMG_11605.prefab | 14 | character_lwmmg_11605_spine |
| 92 | M14_30027.prefab | 14 | character_m14_30027_spine |
| 93 | M1891_30039.prefab | 14 | character_m1891_30039_spine |
| 94 | M1919A4_30040.prefab | 14 | character_m1919a4_30040_spine |
| 95 | M2HB_11608.prefab | 14 | character_m2hb_11608_spine |
| 96 | M4A1_50006.prefab | 14 | character_m4a1_50006_spine |
| 97 | M500_11308.prefab | 14 | character_m500_11308_spine |
| 98 | M950A_11302.prefab | 14 | character_m950a_11302_spine |
| 99 | MartiniHenry_11301.prefab | 14 | character_martinihenry_11301_spine |
| 100 | MG5_11403.prefab | 14 | character_mg5_11403_spine |
| 101 | MK18_30035.prefab | 14 | character_mk18_30035_spine |
| 102 | NPC_Kalina_211.prefab | 7 | character_npc_kalina_211_spine |
| 103 | NPC_Kalina_212.prefab | 7 | character_npc_kalina_212_spine |
| 104 | NPC_Kalina_213.prefab | 7 | character_npc_kalina_213_spine |
| 105 | NPC_Kalina_214.prefab | 7 | character_npc_kalina_214_spine |
| 106 | NTW20_11602.prefab | 14 | character_ntw20_11602_spine |
| 107 | Python_11202.prefab | 14 | character_python_11202_spine |
| 108 | QBZ191_11503.prefab | 14 | character_qbz191_11503_spine |
| 109 | R_06TypeSMG_30026.prefab | 7 | character_06typesmg_30026_spine |
| 110 | R_357_11206.prefab | 7 | character_357_11206_spine |
| 111 | R_64type_11604.prefab | 7 | character_64type_11604_spine |
| 112 | R_6P62_30037.prefab | 7 | character_6p62_30037_spine |
| 113 | R_79type_11304.prefab | 7 | character_79type_11304_spine |
| 114 | R_88type_11406.prefab | 7 | character_88type_11406_spine |
| 115 | R_88type_11609.prefab | 7 | character_88type_11609_spine |
| 116 | R_95type_11502.prefab | 7 | character_95type_11502_spine |
| 117 | R_9A91_11405.prefab | 7 | character_9a91_11405_spine |
| 118 | R_A91_11307.prefab | 7 | character_a91_11307_spine |
| 119 | R_Ak5_11306.prefab | 7 | character_ak5_11306_spine |
| 120 | R_AUGPARA_30038.prefab | 7 | character_augpara_30038_spine |
| 121 | R_Beowulf_30028.prefab | 7 | character_beowulf_30028_spine |
| 122 | R_BrenTen_11507.prefab | 7 | character_brenten_11507_spine |
| 123 | R_CBJMS_11305.prefab | 7 | character_cbjms_11305_spine |
| 124 | R_CETME556_11704.prefab | 7 | character_cetme556_11704_spine |
| 125 | R_DSR50_11401.prefab | 7 | character_dsr50_11401_spine |
| 126 | R_FO12_30030.prefab | 7 | character_fo12_30030_spine |
| 127 | R_G28_11606.prefab | 7 | character_g28_11606_spine |
| 128 | R_G41_11402.prefab | 7 | character_g41_11402_spine |
| 129 | R_G43_11506.prefab | 7 | character_g43_11506_spine |
| 130 | R_GeneralLiu_11603.prefab | 7 | character_generalliu_11603_spine |
| 131 | R_HK416_30033.prefab | 7 | character_hk416_30033_spine |
| 132 | R_HK433_11501.prefab | 7 | character_hk433_11501_spine |
| 133 | R_HowaType89_11508.prefab | 7 | character_howatype89_11508_spine |
| 134 | R_Ithaca37_11204.prefab | 7 | character_ithaca37_11204_spine |
| 135 | R_JS9mm_30036.prefab | 7 | character_js9mm_30036_spine |
| 136 | R_LTLX7000_30029.prefab | 7 | character_ltlx7000_30029_spine |
| 137 | R_Lusa_11303.prefab | 7 | character_lusa_11303_spine |
| 138 | R_LWMMG_11605.prefab | 7 | character_lwmmg_11605_spine |
| 139 | R_M14_30027.prefab | 7 | character_m14_30027_spine |
| 140 | R_M1891_30039.prefab | 7 | character_m1891_30039_spine |
| 141 | R_M1919A4_30040.prefab | 7 | character_m1919a4_30040_spine |
| 142 | R_M2HB_11608.prefab | 7 | character_m2hb_11608_spine |
| 143 | R_M4A1_50006.prefab | 7 | character_m4a1_50006_spine |
| 144 | R_M500_11308.prefab | 7 | character_m500_11308_spine |
| 145 | R_M950A_11302.prefab | 7 | character_m950a_11302_spine |
| 146 | R_MartiniHenry_11301.prefab | 7 | character_martinihenry_11301_spine |
| 147 | R_MG5_11403.prefab | 7 | character_mg5_11403_spine |
| 148 | R_MK18_30035.prefab | 7 | character_mk18_30035_spine |
| 149 | R_NTW20_11602.prefab | 7 | character_ntw20_11602_spine |
| 150 | R_Python_11202.prefab | 7 | character_python_11202_spine |
| 151 | R_QBZ191_11503.prefab | 7 | character_qbz191_11503_spine |
| 152 | R_Savage99_11203.prefab | 7 | character_savage99_11203_spine |
| 153 | R_SCARH_11601.prefab | 7 | character_scarh_11601_spine |
| 154 | R_SIGMCX_11504.prefab | 7 | character_sigmcx_11504_spine |
| 155 | R_Six12_30032.prefab | 7 | character_six12_30032_spine |
| 156 | R_SPAS12_30034.prefab | 7 | character_spas12_30034_spine |
| 157 | R_SPAS15_11201.prefab | 7 | character_spas15_11201_spine |
| 158 | R_STG44_30031.prefab | 7 | character_stg44_30031_spine |
| 159 | R_Tabuk_11703.prefab | 7 | character_tabuk_11703_spine |
| 160 | R_TAR21_11505.prefab | 7 | character_tar21_11505_spine |
| 161 | R_Type64-AR_11701.prefab | 7 | character_type64-ar_11701_spine |
| 162 | R_UKM2000_11702.prefab | 7 | character_ukm2000_11702_spine |
| 163 | R_Z62_11705.prefab | 7 | character_z62_11705_spine |
| 164 | R_ZIP22_11205.prefab | 7 | character_zip22_11205_spine |
| 165 | Savage99_11203.prefab | 14 | character_savage99_11203_spine |
| 166 | SCARH_11601.prefab | 14 | character_scarh_11601_spine |
| 167 | SIGMCX_11504.prefab | 14 | character_sigmcx_11504_spine |
| 168 | Six12_30032.prefab | 14 | character_six12_30032_spine |
| 169 | SPAS12_30034.prefab | 14 | character_spas12_30034_spine |
| 170 | SPAS15_11201.prefab | 14 | character_spas15_11201_spine |
| 171 | STG44_30031.prefab | 14 | character_stg44_30031_spine |
| 172 | Tabuk_11703.prefab | 14 | character_tabuk_11703_spine |
| 173 | TAR21_11505.prefab | 14 | character_tar21_11505_spine |
| 174 | Type64-AR_11701.prefab | 14 | character_type64-ar_11701_spine |
| 175 | UKM2000_11702.prefab | 14 | character_ukm2000_11702_spine |
| 176 | Z62_11705.prefab | 14 | character_z62_11705_spine |
| 177 | ZIP22_11205.prefab | 14 | character_zip22_11205_spine |

---

## 附录 C：本轮命令与关键输出（复现用）

```text
# 1) 全量清单校验
cd D:\claude\gf\gfserver
python -I tools/verify_manifest_full.py --manifest server/data/cdn/ResConfigLocal
  resVison=190225
  磁盘包 6321 个
  == 查完 6321 条：ok=6321 mismatch=0 miss=0 ambig=0 err=0 (12s)
  EXIT=0

# 2) 清单 diff
python -I tools/manifest_diff.py \
  --old server/data/cdn/ResConfigLocal.pre_spineauto.bak \
  --new server/data/cdn/ResConfigLocal
  resVison: 190224 -> 190225
  entries: 6321 -> 6321   (+0 added, -0 removed)
  VERDICT: OK -- append-only evolution, client will delta-download only the 0 new entries
  EXIT=0

# 3) 197 行 / landing / 414066 复核（报告员脚本）
rows checked 197  bad 0
dangling codes {414066}
ambiguous count 0

# 4) 回滚 dry-run（备份副本，未动现役）
before 190224 rows 99121
after bytes 3455727
resVison 190226 rows 99121
m887 [[]]
cmp -l 输出仅 1 个字节差异：偏移 4598，4 -> 6
```
