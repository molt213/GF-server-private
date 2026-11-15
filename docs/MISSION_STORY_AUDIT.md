# 任务/剧情显示审计

生成时间：2026-10-19 11:17:34  
数据源：`5016.json` / `draw_event_info.json` / `l1.json` / `assettexttable.ab`（mission TextAsset）

## 摘要

| 项 | 数量 |
| --- | ---: |
| 5016 任务数 | 3986 |
| 带 draw_event_s_id 的任务 | 304 |
| draw event 缺失引用 | 0 |
| mission_describe 缺 key / 空文本 | 0 / 3948 |
| mission_tip 缺 key / 空文本 | 0 / 3446 |
| guide_cdn 缺 key / 空文本 | 0 / 3986 |
| mission name 缺 key / 空文本 | 0 / 0 |
| win_type 缺失引用 | 36 |
| lose_type 缺失引用 | 0 |
| L1 mission_with_user_info 行数 | 2425 |
| L1 重复 mission_id | 0 |

## 服务端剧情数据缺口

- `Mission/drawEvent` 当前恒返回 `[]`（恒返回 []）。
- 304 个任务带 `draw_event_s_id`，因此这些任务的剧情抽奖/剧情入口数据在服务端为空。
- 本审计不猜文案、不补 draw event 内容。

## L1

- `mission_with_user_info`: list，2425 行
- `mission_key_with_user_info`: dict，1059 项
- `mission_guide_info`: dict，13 项
- 5016 有但 L1 无进度的任务只记为「未解锁/无进度」，不算错误：1561
- L1 有但 5016 无对应任务行的记录：0

## 问题明细（按任务）

有标记的任务：3986 / 3986。

| mission_id | name | issues |
| --- | --- | --- |
| 1 | mission-10000001 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 2 | mission-10000002 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 3 | mission-10000003 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 4 | mission-10000004 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 5 | mission-10000005 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 6 | mission-10000006 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 7 | mission-10000007 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 8 | mission-10000008 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 9 | mission-10000009 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10 | mission-10000010 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 11 | mission-10000011 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 12 | mission-10000012 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 13 | mission-10000013 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 14 | mission-10000014 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 15 | mission-10000015 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 16 | mission-10000016 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 17 | mission-10000017 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 18 | mission-10000018 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 19 | mission-10000019 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 20 | mission-10000020 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 21 | mission-10000021 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 22 | mission-10000022 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 23 | mission-10000023 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 24 | mission-10000024 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 25 | mission-10000025 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 26 | mission-10000026 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 27 | mission-10000027 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 28 | mission-10000028 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 29 | mission-10000029 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 30 | mission-10000030 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 31 | mission-10000031 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 32 | mission-10000032 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 33 | mission-10000033 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 34 | mission-10000034 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 35 | mission-10000035 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 36 | mission-10000036 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 37 | mission-10000037 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 38 | mission-10000038 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 39 | mission-10000039 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 40 | mission-10000040 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 41 | mission-10000041 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 42 | mission-10000042 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 43 | mission-10000043 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 44 | mission-10000044 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 45 | mission-10000045 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 46 | mission-10000046 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 47 | mission-10000047 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 48 | mission-10000048 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 49 | mission-10000049 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 50 | mission-10000050 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 51 | mission-10000051 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 52 | mission-10000052 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 53 | mission-10000053 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 54 | mission-10000054 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 55 | mission-10000055 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 56 | mission-10000056 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 57 | mission-10000057 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 58 | mission-10000058 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 59 | mission-10000059 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 60 | mission-10000060 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 61 | mission-10000061 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 62 | mission-10000062 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 63 | mission-10000063 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 64 | mission-10000064 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 65 | mission-10000065 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 66 | mission-10000066 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 67 | mission-10000067 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 68 | mission-10000068 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 69 | mission-10000069 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 70 | mission-10000070 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 71 | mission-10000071 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 72 | mission-10000072 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 73 | mission-10000073 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 74 | mission-10000074 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 75 | mission-10000075 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 76 | mission-10000076 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 77 | mission-10000077 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 78 | mission-10000078 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 79 | mission-10000079 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 80 | mission-10000080 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 81 | mission-10000081 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 82 | mission-10000082 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 83 | mission-10000083 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 84 | mission-10000084 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 85 | mission-10000085 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 86 | mission-10000086 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 87 | mission-10000087 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 88 | mission-10000088 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 89 | mission-10000089 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 90 | mission-10000090 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 91 | mission-10000091 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 92 | mission-10000092 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 93 | mission-10000093 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 94 | mission-10000094 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 95 | mission-10000095 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 96 | mission-10000096 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 97 | mission-10000097 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 98 | mission-10000098 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 99 | mission-10000099 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 100 | mission-10000100 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 101 | mission-10000101 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 102 | mission-10000102 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 103 | mission-10000103 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 104 | mission-10000104 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 105 | mission-10000105 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 106 | mission-10000106 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 107 | mission-10000107 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 108 | mission-10000108 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 109 | mission-10000109 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 110 | mission-10000110 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 111 | mission-10000111 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 112 | mission-10000112 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 113 | mission-10000113 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 114 | mission-10000114 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 115 | mission-10000115 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 116 | mission-10000116 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 117 | mission-10000117 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 118 | mission-10000118 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 119 | mission-10000119 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 120 | mission-10000120 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 121 | mission-10000121 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 122 | mission-10000122 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 123 | mission-10000123 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 124 | mission-10000124 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 125 | mission-10000125 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 126 | mission-10000126 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 127 | mission-10000127 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 128 | mission-10000128 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 129 | mission-10000129 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 130 | mission-10000130 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 131 | mission-10000131 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 132 | mission-10000132 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 133 | mission-10000133 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 134 | mission-10000134 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 135 | mission-10000135 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 136 | mission-10000136 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 137 | mission-10000137 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 138 | mission-10000138 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 139 | mission-10000139 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 140 | mission-10000140 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 141 | mission-10000141 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 142 | mission-10000142 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 143 | mission-10000143 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 144 | mission-10000144 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 145 | mission-10000145 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 146 | mission-10000146 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 147 | mission-10000147 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 148 | mission-10000148 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 149 | mission-10000149 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 150 | mission-10000150 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 151 | mission-10000151 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 152 | mission-10000152 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 153 | mission-10000153 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 154 | mission-10000154 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 155 | mission-10000155 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 156 | mission-10000156 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1101 | mission-10001101 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1102 | mission-10001102 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1103 | mission-10001103 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1104 | mission-10001104 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1105 | mission-10001105 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1106 | mission-10001106 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1201 | mission-10001201 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1202 | mission-10001202 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1203 | mission-10001203 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1301 | mission-10001301 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1302 | mission-10001302 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1303 | mission-10001303 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1501 | mission-10001501 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1502 | mission-10001502 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1503 | mission-10001503 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1601 | mission-10001601 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1602 | mission-10001602 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1603 | mission-10001603 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1701 | mission-10001701 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1702 | mission-10001702 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1703 | mission-10001703 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1704 | mission-10001704 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1705 | mission-10001705 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1706 | mission-10001706 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1707 | mission-10001707 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1708 | mission-10001708 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1709 | mission-10001709 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1710 | mission-10001710 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1711 | mission-10001711 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1712 | mission-10001712 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1713 | mission-10001713 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1714 | mission-10001714 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1715 | mission-10001715 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1716 | mission-10001716 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1717 | mission-10001717 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1718 | mission-10001718 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1719 | mission-10001719 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1720 | mission-10001720 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1721 | mission-10001721 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1722 | mission-10001722 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1723 | mission-10001723 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1724 | mission-10001724 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1725 | mission-10001725 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1726 | mission-10001726 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1727 | mission-10001727 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1728 | mission-10001728 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1729 | mission-10001729 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1730 | mission-10001730 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1731 | mission-10001731 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1732 | mission-10001732 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1733 | mission-10001733 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1734 | mission-10001734 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1735 | mission-10001735 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1736 | mission-10001736 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1737 | mission-10001737 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1738 | mission-10001738 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1739 | mission-10001739 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1740 | mission-10001740 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1741 | mission-10001741 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1742 | mission-10001742 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 1743 | mission-10001743 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty, win_type_missing_174301 |
| 1744 | mission-10001744 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty, win_type_missing_174401 |
| 1745 | mission-10001745 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty, win_type_missing_174501 |
| 10001 | mission-10010001 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10002 | mission-10010002 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10003 | mission-10010003 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10004 | mission-10010004 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10005 | mission-10010005 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10006 | mission-10010006 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10007 | mission-10010007 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10008 | mission-10010008 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10009 | mission-10010009 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10010 | mission-10010010 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10011 | mission-10010011 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10012 | mission-10010012 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10013 | mission-10010013 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10014 | mission-10010014 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10015 | mission-10010015 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10016 | mission-10010016 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10017 | mission-10010017 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10018 | mission-10010018 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10019 | mission-10010019 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10020 | mission-10010020 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10021 | mission-10010021 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10022 | mission-10010022 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10023 | mission-10010023 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10024 | mission-10010024 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10025 | mission-10010025 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10026 | mission-10010026 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10027 | mission-10010027 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10028 | mission-10010028 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10029 | mission-10010029 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10030 | mission-10010030 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10031 | mission-10010031 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10032 | mission-10010032 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10033 | mission-10010033 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10034 | mission-10010034 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10035 | mission-10010035 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10036 | mission-10010036 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10037 | mission-10010037 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10038 | mission-10010038 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10039 | mission-10010039 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10040 | mission-10010040 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10041 | mission-10010041 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10042 | mission-10010042 | mission_describe_locale_empty, guide_cdn_locale_empty |
| 10043 | mission-10010043 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10044 | mission-10010044 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10045 | mission-10010045 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10046 | mission-10010046 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10047 | mission-10010047 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10048 | mission-10010048 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10049 | mission-10010049 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10050 | mission-10010050 | mission_describe_locale_empty, mission_tip_locale_empty, guide_cdn_locale_empty |
| 10051 | mission-10010051 | guide_cdn_locale_empty |
| 10052 | mission-10010052 | guide_cdn_locale_empty |
| 10053 | mission-10010053 | guide_cdn_locale_empty |
| 10054 | mission-10010054 | guide_cdn_locale_empty |
| 10055 | mission-10010055 | guide_cdn_locale_empty |
| 10056 | mission-10010056 | guide_cdn_locale_empty |
| 10057 | mission-10010057 | guide_cdn_locale_empty |
| 10058 | mission-10010058 | guide_cdn_locale_empty |
| 10059 | mission-10010059 | guide_cdn_locale_empty |
| 10060 | mission-10010060 | guide_cdn_locale_empty |
| 10061 | mission-10010061 | guide_cdn_locale_empty |
| 10062 | mission-10010062 | guide_cdn_locale_empty |
| 10063 | mission-10010063 | guide_cdn_locale_empty |
| 10064 | mission-10010064 | guide_cdn_locale_empty |
| 10065 | mission-10010065 | guide_cdn_locale_empty |
| 10066 | mission-10010066 | guide_cdn_locale_empty |
| 10067 | mission-10010067 | guide_cdn_locale_empty |
| 10068 | mission-10010068 | guide_cdn_locale_empty |
| 10069 | mission-10010069 | guide_cdn_locale_empty |
| 10070 | mission-10010070 | guide_cdn_locale_empty |
| 10071 | mission-10010071 | guide_cdn_locale_empty |
| 10072 | mission-10010072 | guide_cdn_locale_empty |
| 10073 | mission-10010073 | guide_cdn_locale_empty |
| 10074 | mission-10010074 | guide_cdn_locale_empty |
| 10075 | mission-10010075 | guide_cdn_locale_empty |
| 10076 | mission-10010076 | guide_cdn_locale_empty |
| 10077 | mission-10010077 | guide_cdn_locale_empty |
| 10078 | mission-10010078 | guide_cdn_locale_empty |
| 10079 | mission-10010079 | guide_cdn_locale_empty |
| 10080 | mission-10010080 | guide_cdn_locale_empty |
| 10081 | mission-10010081 | guide_cdn_locale_empty |

（仅显示前 300 条；完整明细见 `server/data/mission_story_audit.json`。）

## 抽查

- 151: name=隐秘行动; describe=''; tip=''; guide=''
- 117: name=杀戮哲学; describe=''; tip='推荐编队类型：//n高速混合编队'; guide=''
- 131: name=既往I; describe=''; tip='推荐编队类型：//n高速混合编队'; guide=''
