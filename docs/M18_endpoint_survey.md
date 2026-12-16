# M18 未实现端点调查（客户端在调、服务端没实现）

日期：2026-10-09 ｜ 口径：`requests.log` 全量 route 与 `handlers.py` 注册表 diff，
再按调用场景归位。

## 一、本次已补（从「未实现」移出）

| 端点 | 处理 | 依据 |
|---|---|---|
| Friend/list、applylist、messagelist、randomList、teamAndPraisePrize | 回**空列表**（多别名键） | 本地移植没有别的账号，空列表是合法答案；以前落未注册兜底 → 客户端取键 NRE（同 Friend/mall 的坑）。实机验收：好友页「暂无数据」正常渲染、logcat 零异常 |
| Index/getEventInfo | 回 l1 的 848 条 event_info | 计划 WP8 要求；键名多别名铺开 |
| Index/carnival | 回 STC carnival_info 3 行（含 banner 文件名） | 同上 |

## 二、仍未实现（按价值排序）

| 端点 | 症状/场景 | 已知信息 | 建议做法 |
|---|---|---|---|
| Explore/getMallList、Explore/getAdaptiveTeam | 宿舍/探索商店页（`Explore/balance` 已实现，余额能显示） | balance 响应形态已定案（explore_info 平铺）；商品表未定位 | 需要 STC 表或抓包样本；否则先回空列表（`mall_list` 口径） |
| Index/Quest | 任务页 | 任务表在 STC（`mission_*` 族），进度在 l1 | 需要反汇编 RequestQuest* 拿键名（VA 有偏移，keyscan 直接扫会打到别的方法，得先按 midx 校正） |
| Index/rank | 排行榜 | 本地移植单账号，无数据 | 回空列表即可（如客户端要榜单形状，再按 `rank_list` 等别名铺） |
| Mission/eventDraw | 活动抽奖（`Mission/drawEvent` 已实现为数组） | 抽奖表 `draw_event`? | 先确认客户端点哪个按钮触发 |
| Giftbox/checkOverTime | 礼包盒到期 | 与 `Index/getMailList` 同族 | 回 `{"over_time":0}` 之类的空结构前先确认键 |
| Gun/likeList | 人形点赞列表 | 点赞数据在 `user_record`? | 回空列表 |
| Sangvis/finishUpgrade、Sangvis/gashaRecover | 铁血捕获页（`Sangvis/gasha`、`duplicateIndex` 已实现） | `gashaRecover` 请求体 `{"common_only":1}` | 需要铁血升星数据模型；短期回空 |
| Vehicle/taskInfo、Vehicle/teamUp | 载具系统（新玩法） | 客户端哪个入口触发未定位 | 本地移植可不做（面板多半也不可达） |

## 三、方法学备注（踩过的坑）

- **别用「response 非空」判断 handler 命中**：`gfserver_unhandled` 兜底也是非空 JSON，
  requests.log 里同样标 `[handler]`。要判断是否真实现，直接查 `handlers.py` 的注册表。
- **反汇编工具对 VA 有偏移**：`findmethod.py` 给的 va 有时指向方法中段（例：
  `GashaSkinDisplayController.UpdateCurrentSkinInfo`、`InitView`），`dis_one.py`/`keyscan.py`
  会打到别的代码上、读出无关键名。可靠的读法是：**从 `/proc/pid/mem` 按页 dump 运行时代码
  再反汇编**（`tools/dis_runtime_dump.py`，注意按页边界对齐、方法跨越页时要多 dump 一页）。
- 方法体在磁盘上是密文（反作弊按方法加密），只有进程内存里是明文——这也是为什么
  `dis_one.py` 对某些方法返回空。

相关：[[gf-gasha-skin-nre]]、[[gf-il2cpp-runtime-dump]]、[[gf-keyscan-tooling]]、[[gf-dorm-protocol]]
