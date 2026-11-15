"""从 PC 全量 stc dump 生成铁血捕获（收归协议）静态表。

产出（gfserver/server/data/stc/）：
  sangvis_gasha.json          表 5099（Cmd.StcSangvis_gasha，159 行）
  sangvis_gasha_reward.json   表 5100（Cmd.StcSangvis_gasha_reward，2971 行）

列位以实际 dump 为准：
  5099 的 tables2/_columns.json 里没有条目（该表未对齐），列名取自客户端元数据
  `Cmd.StcSangvis_gasha`（typed_fields.v2.txt:109127）的 11 个数据列，与 dump 的
  12 列按位对齐（col_types "isissssissss"：i,s,i,s,s,s,s,i,s,s,s + 1 列尾部空串）：
    [0]id [1]name [2]type [3]start_time [4]end_time [5]tab_code [6]banner
    [7]refresh_rate [8]daily_price [9]author_price [10]gasha_reward_ids [11](空)
  5100 的列名在 tables2/_columns.json 里有（StcSangvis_gasha_reward）：
    id / sangvis_id / reward_type / single_num_weight
"""
import json
from pathlib import Path

SRC = Path(r"D:\claude\gf\gfport\port\out\stc\tables2")
DST = Path(r"D:\claude\gf\gfserver\server\data\stc")

C5099 = ("id", "name", "type", "start", "end", "tab_code", "banner",
         "refresh", "daily_price", "author_price", "reward_ids")
C5100 = ("id", "sangvis_id", "reward_type", "weight")


def main():
    out = []
    d = json.loads((SRC / "5099.json").read_text(encoding="utf-8"))
    for r in d["rows"]:
        out.append(dict(zip(C5099, r[:len(C5099)])))
    p = DST / "sangvis_gasha.json"
    if p.parent.resolve() != DST.resolve():
        raise SystemExit("目标目录不符：%s" % p)
    p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print("sangvis_gasha.json <- 表 5099：%d 行 -> %d 字节"
          % (len(out), p.stat().st_size))

    out = []
    d = json.loads((SRC / "5100.json").read_text(encoding="utf-8"))
    for r in d["rows"]:
        out.append(dict(zip(C5100, r[:len(C5100)])))
    p = DST / "sangvis_gasha_reward.json"
    if p.parent.resolve() != DST.resolve():
        raise SystemExit("目标目录不符：%s" % p)
    p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print("sangvis_gasha_reward.json <- 表 5100：%d 行 -> %d 字节"
          % (len(out), p.stat().st_size))


main()
