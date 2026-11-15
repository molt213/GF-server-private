"""从官方 5002（StcSpot）+ 5015（StcBuilding）生成建筑实例表（只打印 JSON）。

用法（由工具运行，不直接写盘）：
    python tools/gen_mission_buildings.py > server/data/map_buildings.json

字段依据（运行时反汇编 `tools/_seg_5.bin`，非猜测）：
  · `MissionAction::ReadBuildingAction` 0x2965DDC：入参是 JsonData 对象，
    逐 `get_Keys()` 取外层键；外层键 `int.Parse` = building 实例 id，传给
    `BuildingAction..ctor`；值对象按 `spot` 查 MissionAction+0xD8 的
    Dictionary<int spotId, BuildingAction>，查不到则
    `new BuildingAction(instanceId, value)` → `BuildingAction::SetData`。
  · `BuildingAction::SetData` 0x2901F90 只读 4 个键：
        building_id -> [this+0x1C]（查客户端 stcBuildingList 的配置 id）
        spot        -> [this+0x18]
        belong      -> [this+0x48]
        defender    -> set_currentDefender -> [this+0x38]
    没有这 4 个键会走 get_Int 得 0；`get_buildingInfo` 用 building_id 查
    5015，查不到会 `未找到BuildInfo0` 并 NRE。因此只输出 5015 里确实存在
    的 building_id（5002 的 7790 条建筑行全部能对上，0 条缺失）。

`belong` 取 5002.belong；为 0 时回退 5015.belong；仍非法回 3。
`defender` 取 5015.defender（5015 全部 2441 行 defender/upper 均 >0）。

只读官方表，不碰客户端资源包；输出只含服务端需要的 4 个 int。
"""
import json
import sys

SRC_DIR = r"D:\claude\gf\port\out\stc\tables2"


def load_table(name):
    # name 只由本文件写死的 "5002"/"5015" 传入，不接受外部输入。
    if name not in ("5002", "5015"):
        raise SystemExit("bad table name: %r" % (name,))
    path = SRC_DIR + "\\" + name + ".json"
    with open(path, "r", encoding="utf-8") as fh:
        obj = json.load(fh)
    cols = obj.get("columns") or []
    return {c: i for i, c in enumerate(cols)}, obj.get("rows") or []


def main():
    b_idx, b_rows = load_table("5015")
    s_idx, s_rows = load_table("5002")
    config = {}
    for r in b_rows:
        try:
            bid = int(r[b_idx["id"]])
        except (TypeError, ValueError, IndexError):
            continue
        try:
            defender = int(r[b_idx["defender"]] or 0)
        except (TypeError, ValueError, IndexError):
            defender = 0
        try:
            belong = int(r[b_idx["belong"]] or 0)
        except (TypeError, ValueError, IndexError):
            belong = 0
        config[bid] = {"defender": defender, "belong": belong}

    out = {}
    missing = 0
    for r in s_rows:
        try:
            bid = int(r[s_idx["building_id"]] or 0)
            mid = int(r[s_idx["mission_id"]] or 0)
            sid = int(r[s_idx["id"]] or 0)
        except (TypeError, ValueError, IndexError):
            continue
        if not bid or not mid or not sid:
            continue
        cfg = config.get(bid)
        if cfg is None:
            missing += 1
            continue
        try:
            belong = int(r[s_idx["belong"]] or 0)
        except (TypeError, ValueError, IndexError):
            belong = 0
        if belong not in (1, 2, 3):
            belong = cfg["belong"] if cfg["belong"] in (1, 2, 3) else 3
        out.setdefault(str(mid), {})[str(sid)] = {
            "building_id": bid,
            "spot": sid,
            "belong": belong,
            "defender": cfg["defender"],
        }

    total = sum(len(v) for v in out.values())
    sys.stderr.write("map_buildings: missions=%d rows=%d missing_5015=%d\n"
                     % (len(out), total, missing))
    json.dump(out, sys.stdout, ensure_ascii=False, separators=(",", ":"),
              sort_keys=True)


if __name__ == "__main__":
    main()
