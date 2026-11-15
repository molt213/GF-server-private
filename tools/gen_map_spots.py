"""从客户端 STC 表 5002（Cmd.StcSpot）生成服务端地图点位表。

为什么要这个：`Mission/startMission` 的 `night_spots` 必须**给全图点位**
（客户端靠它建 SpotAction；缺一个，点那个点位移动时
`RequestTeamMove..ctor` 就 NRE —— 见 docs/M5.5_spotaction_breakthrough.md 第七节）。
原先 handlers.py 里是 14-1 硬编码，换图就废。

表 5002.stc 的列（Cmd.StcSpot 字段序，去掉 3 个 XLua hotfix 字段）：
  id, mission_id, type, special_eft, route, coordinator_x, coordinator_y,
  enemy_team_id, ally_team_id, belong, random_get, map_type, curve_control,
  active_cycle, durability, map_route, map_code, hostage_info, building_id,
  forbid_specialspot, map_num, package, auto_teleport, spot_effect,
  access_type, code

输出（紧凑数组，省体积）：
  { "<mission_id>": [[spot_id, belong, type, "route", enemy_team_id, package], ...] }

用法：python gen_map_spots.py            # 写 server/data/map_spots.json
      python gen_map_spots.py --stat     # 只看统计
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\claude\gf\gfport\port\proto")
import stc_parse as S  # noqa: E402

OUT = Path(r"D:\claude\gf\gfserver\server\data\map_spots.json")


def main():
    r = S.parse_file("5002.stc")
    rows = r["rows"]
    out = {}
    for x in rows:
        if len(x) < 26:
            continue
        mid = x[1]
        if not isinstance(mid, int) or mid <= 0:
            continue
        out.setdefault(str(mid), []).append([
            x[0],            # spot id
            x[9],            # belong
            x[2],            # type
            x[4],            # route（邻接，逗号分隔的 spot id）
            x[7],            # enemy_team_id
            x[21],           # package（= spotInfo+0x9c，packageIgnore 用）
        ])
    n = sum(len(v) for v in out.values())
    print("missions %d, spots %d" % (len(out), n))
    if "--stat" in sys.argv:
        for mid in ("151", "152", "153", "154"):
            print(mid, out.get(mid))
        return
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print("wrote", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
