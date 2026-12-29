"""17204 S_SetTeamInfo 字节级复核（2026-10-14「棋子不可见」修复）。

跑法（副本根）：python -B -X utf8 -I tools/_round3/verify_17204.py
输出：每个玩家 17204 的 hex + 逐成员 17 字段解码 + GunImage ∈ STC 5005 校验 +
      「旧码（gunImage 恒 0）」的对照（证明字段 2 之前根本不在线上）。
"""
import os
import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

ROOT = require_isolated_root()
enter_copy(ROOT)
SERVER = str(ROOT / 'server')
import chess_gateway as cg  # noqa: E402


def dump(room, p):
    gun_map = {g.member_id: g.to_info() for g in p.guns if g.alive}
    body = cg.enc_set_team_info(p.uid, gun_map)
    print("uid=%s  %dB  %s" % (p.uid, len(body), body.hex()))
    for e in cg.pb_repeated(body, 2):
        entry = cg.PBReader(e).dict()
        gi = cg.PBReader(entry[2]).dict()
        print("    slot %-2s gunId=%-6s gunImage=%-6s gunType=%s chip=%s uid=%s"
              % (entry[1], gi.get(1), gi.get(2), gi.get(3), gi.get(5), gi.get(7)))


def main():
    cg._bind_runtime()
    valid = cg.guninfo_ids()
    print("STC 5005: %d 条，含 0 吗？%s（这就是客户端 get_gunInfo 的键空间）"
          % (len(valid), 0 in valid))
    room = cg.ChessRoom(9999, 1, tick=0, seed=1)
    room.setup(9900001, human_num=4)
    for p in room.players:
        dump(room, p)
        for g in p.guns:
            assert g.gun_image in valid, (p.uid, g.gun_id, g.gun_image)
    ids = [g.gun_id for p in room.players for g in p.guns]
    print("全批 GunId 唯一：%s（%d 个）" % (len(set(ids)) == len(ids), len(ids)))
    # 旧码对照：gunImage 恒 0 时线上没有字段 2（protobuf 默认值不写）
    old = cg.Gun(9900001, 1, 1, 1, 113, 1, gun_image=0).to_info()
    obody = cg.enc_set_team_info(9900001, {1: old})
    ogi = cg.PBReader(cg.pb_repeated(obody, 2)[0]).dict()
    ogi = cg.PBReader(ogi[2]).dict()
    print("旧码对照（gunImage=0）：body=%s → 字段2 存在吗？%s"
          % (obody.hex(), 2 in ogi))


main()
