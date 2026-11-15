"""从客户端 STC 表 5016（Cmd.StcMission）生成任务 special_type 表。

列口径（Cmd.StcMission 字段序，去掉 3 个 XLua hotfix 字段）：
  id, duplicate_type, integration_switch, coin_type, campaign, sub, if_emergency,
  endless_mode, **special_type**, name, difficulty, ...
实测 mission 151（14-1）special_type=1 ⇒ 夜战。

输出：server/data/mission_special.json = {"<mission_id>": <special_type>, ...}

用法：python gen_mission_special.py
"""
import json
import sys
from pathlib import Path

SRC = Path(r"D:\claude\gf\gfport\port\out\stc\tables2\5016.json")
OUT = Path(r"D:\claude\gf\gfserver\server\data\mission_special.json")

SPECIAL_COL = 8


def main():
    d = json.loads(SRC.read_text(encoding="utf-8"))
    out = {}
    for row in d["rows"]:
        try:
            mid = int(row[0])
            st = int(row[SPECIAL_COL])
        except (ValueError, IndexError, TypeError):
            continue
        out[str(mid)] = st
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    night = sum(1 for v in out.values() if v == 1)
    print("missions=%d  night(special_type=1)=%d -> %s" % (len(out), night, OUT))


if __name__ == "__main__":
    sys.exit(main())
