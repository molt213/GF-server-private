# 第二轮复审修正验证记录（2026-12-19）

范围：PR #2 作者第二轮复审提出的工具口径、资源 canonical 名、白名单/隐私排除与切档测试号残留。

## 已修正

- `verify_resource_manifest.EXPECTED_VISON=190307`，受审 bundle 5→8，更新4个变动条目的 `fileHash/sizeCompress`，补 `asset_textes`、`resource_spine`、`character_commander`。
- `verify_audio_seed.py` 改为两份 ZIP_STORED 条目都校验原始长度和 SHA-1==`fileHash`，不再要求 `.bytes` 全零。
- `regen_audio_dat.TARGET_VISON=190307` 并同步注释。
- 额外覆盖包 r2：`res-android3060-extra-190307-r2.tar`，**406,968,320字节**，SHA-256 `2b7ec1cf67a8d248d7a599b98e1e7e20f416ea23a6bba15167aa037276edb5e1`。包含443 PNG/JPG图片、4份目录JSON、190307清单、15个canonical AB（7个变动bundle共13个新名 + 未变texttable的2个名字），共463成员。每个AB大小与SHA-1均对清单校验。
- `make_assets.CODE_EXTRA` 与 `Payload.java` 完全一致：22项 = 7个数据文件（清单、daily开关、5只读JSON）+15个canonical AB。
- `make_assets.PRIVATE_DATA_PATHS` 新增 `data/quest_claim_ledger.json`、`data/outfit_rate.json`，`want()` 均拒绝。
- `gfserver._admin_apply_slot` 改为 `prior_uid and prior_uid != new_uid`，任意账号切档都先备份；新增隔离回归断言，不依赖测试号白名单。

## 本地实际结果

- 回归（干净）：**67/74**；唯一环境依赖仍是原版也缺的7项静态数据/快照，详见日志 `regression_r2_clean.log`。
- 回归（挂现有静态数据）：**73/74**，唯一失败是本地缺历史 `.tmp/dev_l1_20261215.json`；作者环境有该快照时应为 **74/74**。新增“任意账号切档前自动备份”通过。
- `verify_audio_seed.py --expect 986` 对全量986条真实双载荷 `.dat`：**PASS**；总计4,582,458,464字节。
- 在隔离的完整验证树重跑 make_assets：**退出0**，生成 server.zip / server-code.zip / code-extra-index.json（22项）。
- `verify_resource_manifest.py` 的定向门禁：版本、8个清单条目、8个exact+7个不同resname（15个文件）、CODE_EXTRA精确22、make_assets过滤、Payload.java Java/Python一致、索引/自愈契约均 **PASS**。完整APK产物相关检查需作者用完整Android工程重建后运行。

## 仍需作者完整工程

本交接工作树不含完整 Android Gradle 工程/正式签名，无法在此生成作者正式 APK 或跑完整公开 Release 三件套门禁。新版 APK 必须重新构建并重建两份内嵌 zip，不能沿用旧APK。2026-12-19 用户在自己手机上实测确认有声音，`user_audible_confirmation=confirmed`（基本可听性，不是986条逐一验收）。
