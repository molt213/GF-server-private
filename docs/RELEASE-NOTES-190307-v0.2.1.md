# 190307 复审收尾与 v0.2.1 发布说明

日期：2026-12-19。状态：PR #2 已合并进 `main`（merge commit 67307ad5）；源码/资源候选已修正，v0.2.1（versionCode 3）构建中（本轮产物为未签名测试候选，等待作者用正式密钥签名发布）。用户已在真机确认有声音。

## 一、为什么必须单独发 v0.2.1

v0.2.0 的已发布 APK 不可在发布端被就地改写：它内嵌的是旧服务端代码、190302 清单和旧的 `.dat` 零占位配方。合并源码 PR 不会自动改变已经发布/安装的 APK，因此需要作者用完整 Android 工程重新构建同包名、同签名、但更高版本号的安装包（建议 `versionName=0.2.1`、`versionCode=3`），才能从 v0.2.0 **原位覆盖升级**并保留存档/资源。

- 客户端 APK 不需要换版/换签名；继续用正式 v0.2.0 Release 的 `gf_cn_506_local.apk`（v3.0600_506）。
- 本次新清单是 **190307**；它不再仅靠热替换几个 Python 文件生效。新版服务端必须同时带新配方、新 `audio_index.py` 和与190307一致的嵌入白名单。
- 新的 `.dat` 中两个 ZIP_STORED 条目都是真实音频。986 个 `.dat` 合计 **4,582,458,464 字节**（约为此前零占位配方的两倍）；清单的 `fileHashs[0]` / `sizeCompress` 已改变，旧缓存会被判 stale 并重新生成/下载。全新安装需给音频 `.dat` 留出约4.58GB，原有11GB基础卷仍复用；发布说明应明确首次升级会重新生成缓存。
- 本地测试签名候选只用于验证，不能冒充作者正式包，也不能覆盖已签名的 v0.2.0。作者正式构建前应把 `versionName/versionCode` 与 `tools/verify_self_update.py` 等版本闸门同步。

## 二、第二轮复审修正（相对 042bae34）

1. `tools/verify_resource_manifest.py` 更新到190307：4个字节变动的条目更新 `fileHash/sizeCompress`，新增 `asset_textes`、`resource_spine`、`character_commander` 三个受审 bundle；白名单门禁同步到24项（2026-12-19 并入 `certs/server.crt`、`certs/server.key` 用于覆盖安装自愈）。
2. `tools/verify_audio_seed.py` 不再检查 `.bytes` 全零；两份 ZIP 条目均检查长度、SHA-1 等于清单 `fileHash`。
3. `tools/regen_audio_dat.py` 的 `TARGET_VISON` 与注释改为190307。
4. 额外资源覆盖包 r2：7个更新 bundle 铺到 exact（`hashString+assetBundleName+".ab"`）与 `resname+".ab"` 所有 canonical 文件名，共13个新AB（textlpatch两者同名）。textlpatch写正确的 `b8cda06…asset_textlpatch.ab`，不再写会被旧客户端清理的 `00a0cd67…assettextlpatch.ab`。`asset_textes`、`character_commander`、`resource_spine` 的新文件均随 r2 覆盖包；正式卷按同样名字收全。
5. `make_assets.CODE_EXTRA` 和 `Payload.java` 同步为24项：7个数据文件（清单、daily开关、5份只读JSON）+ 15个 AB canonical 文件（8个 bundle，textlpatch同名去重）+ 2份证书（`certs/server.crt`、`certs/server.key`，覆盖安装自愈）。因此旧设备覆盖升级能收到新目录JSON、全部新AB与新证书。
6. `make_assets.PRIVATE_DATA_PATHS` 新增 `data/quest_claim_ledger.json`、`data/outfit_rate.json`，干净构建不随包。
7. 管理台切档自动备份对任意账号生效，不再限定 `1000001/1000002`；增加隔离回归断言。

## 二·附：本版 App 新增（不属于上述复审修正）

- 新增：首次打开服务端时申请电池优化豁免（系统弹窗，请点允许；已豁免则不再弹）。

## 三、发布前验收仍需

- 作者完整工程重新生成干净 APK、两份嵌入资产与 `code-extra-index.json`，用正式密钥签名并跑全部发布门禁。
- 在 MuMu/真机从旧 v0.2.0 覆盖安装到 v0.2.1，验证旧存档、旧11GB卷复用、`.dat` stale重建与首次占用4.58GB。
- **真实听感已由用户确认**：2026-12-19 用户在自己手机上实测并反馈“真实我这里测试是有声音的，问题不大”。`user_audible_confirmation` 更新为 `confirmed`（范围：用户实机基本听感，不是986条逐一听感）。画面/其他玩法仍按各自验收清单确认，技术验证不代替用户实际体验。
- 合并 PR #2 后由维护者关闭旧 PR #1；资源正式 Release 使用修正后的 r2 canonical 包重新发布，不沿用旧 r1。

## 四、测试者如何取得第七资源包

作者正式发布前，测试者可从提交者的 fork 预发布手动下载修正后的 r2：

- 直链：`https://github.com/sanhuaz/GF-server-private/releases/download/res-190307-pr/res-android3060-extra-190307-r2.tar`
- 预发布页：`https://github.com/sanhuaz/GF-server-private/releases/tag/res-190307-pr`
- 大小406,968,320字节；SHA-256 `2b7ec1cf67a8d248d7a599b98e1e7e20f416ea23a6bba15167aa037276edb5e1`。
- 使用前提：已有官方基础卷`res-v1`及由合并后的PR#2正式构建的v0.2.1服务端；当前官方v0.2.0不认识190307，不能只补资源。下载r2后解压覆盖到`gfserver/`根目录（包内从`data/`起），保留存档，客户端APK仍用`gf_cn_506_local.apk`。
- 包的说明：`outputs/GF-190307-extra-resource-pack-r2/README-r2.md`。旧的r1（301MB）及更早`res-android3060-part-ag`旧清单组合已废弃。

正式面向普通用户时，应由维护者发布官方v0.2.1并把r2/重建后的正式资源纳入官方Release与App资源拉取流程；fork预发布直链只用于本轮测试，不能当成长期正式下载入口。

正式发布后，增量包通过 `res-v1` 资产 `res-android3060-extra-190307.tar` 与管理台「从 GitHub 拉资源」获取，不打进安装包（缺少时管理台会提示并引导拉取）。
