# 清单备份清点与命名口径（M32，2026-10-10）

现役清单 = `server/data/cdn/ResConfigLocal`（`start_server.bat` 里 `set GF_MANIFEST=ResConfigLocal`）。
客户端每次启动拿的是它；改它就会触发客户端热更比对，所以**任何改动前必须先留一份前像**。

## 现存备份家族（`server/data/cdn/`，合计约 95MB）

| 家族 | 含义 | 备注 |
|---|---|---|
| `ResConfigLocal.full.bak` | 未裁剪的全量清单（3443 Base + 2472 Add） | **官方条目模板来源**：`copy_official_entry.py` 默认 `--src` 就是它 |
| `ResConfigLocal.fulltrimmed.bak` | 裁剪后的全量（用于整包全下，`GF_MANIFEST=` 可切） | 与 `.m16.bak` 同尺寸 |
| `ResConfigLocal.cleared*.bak` | 清空清单（跳过下载） | 已被 C2 定案推翻，仅留档 |
| `ResConfigLocal.m54/m55a/m55d/m55f.bak` | M5.4 / M5.5 各阶段的裁剪清单 | 历史阶段快照 |
| `ResConfigLocal.m16/m16b/m17b/m18b/m18c/m19b/m20b/m21b/m22b/m23b/m24~m30.bak` | 逐次改动的前像 | **命名=改动前那一版的里程碑号** |
| `ResConfigLocal.pre4507.bak` | 加 `character_m4 sopmod ii_4507_he` 之前的前像 | 3,441,104 B |
| `android_keys.pre4507.bak` | 同一改动的 `android_keys.json` 前像 | 改清单必须同步这个文件 |
| `stc_package.orig.bak` | STC 包原始件 | 表补丁前的原样 |

## 命名口径（往后照这个来）

- `ResConfigLocal.<改动名>.bak` —— **改之前**的现役清单前像；`<改动名>` 用短标识（如 `pre4507`、`m33`），别用日期当名字。
- `ResConfigLocal.full.bak` / `.fulltrimmed.bak` —— 两个**长期保留**的参考件，不要被新快照覆盖。
- 与清单同批改的 `android_keys.json` 前像叫 `android_keys.<改动名>.bak`。
- 同一改动只需一份前像；重复快照（尺寸完全相同）可以直接删最老的。

## 已知杂物（不算备份，建议以后挪进 `_bak/`）

`ResConfigLocal.m17`、`.m18`、`.m19`、`.m20`、`.m55.new`、`.m55b~f.new` 是工作中间件，**没有 `.bak` 后缀**，因此会被 `refresh_cdn_index()` 当普通 CDN 文件索引（客户端不会请求它们，无实际风险，只是目录噪音）。
本次未动它们（不是本会话产物）；将来清理时注意 `refresh_cdn_index()` 是按目录全量扫的。

## 验证闸门（改清单后必做）

1. `python tools/manifest_diff.py --old <前像> --new <新清单>` → 必须 **append-only / 逐条 fileHash 原样保留**（要绝对路径）。
2. `python tools/trim_manifest.py --emit keys` 重生成 `server/data/android_keys.json`（客户端请求名与产物名不同，靠这张键表兜底匹配）。
3. 重启 gfserver，`curl` 拉一次清单确认 `resVison/Base/Add` 是新的。
