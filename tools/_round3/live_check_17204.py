"""对**运行中的**兵棋网关（127.0.0.1:19711）走一遍 8010→8200→7230→7213，
逐字节复核 17208/17204（GunImage ∈ STC 5005、GunId 全批唯一）。

跑法：python D:/claude/gf/gfserver/tools/_round3/live_check_17204.py
"""
import socket
import sys

SERVER = r"D:\claude\gf\gfserver\server"
sys.path.insert(0, SERVER)
import chess_gateway as cg  # noqa: E402

ADDR = ("127.0.0.1", 19711)
HUMAN = 9900001


def recv_frame(s):
    hdr = b""
    while len(hdr) < 4:
        hdr += s.recv(4 - len(hdr))
    (ln,) = cg.struct.unpack("<I", hdr)
    body = b""
    while len(body) < ln:
        body += s.recv(ln - len(body))
    (pid,) = cg.struct.unpack("<h", body[:2])
    return pid, body[2:]


def main():
    valid = cg.guninfo_ids()
    s = socket.create_connection(ADDR, 5)
    s.settimeout(10)
    s.sendall(cg.encode_frame(cg.P_C_VERIFY_SESSION,
                              bytes([0x08]) + cg.pb_varint(HUMAN) + bytes([0x12, 8]) + b"selftest"))
    pid, _ = recv_frame(s)
    assert pid == cg.P_S_VERIFY_SESSION, pid
    s.sendall(cg.encode_frame(cg.P_C_LOBBY_CONNECT))
    pid, _ = recv_frame(s)
    assert pid == cg.P_S_LOBBY_CONNECT, pid
    s.sendall(cg.encode_frame(cg.P_C_LOBBY_CREATE_ROOM,
                              bytes([0x08, 1, 0x10, 4, 0x20, 1, 0x28, 1, 0x30, 1])))
    pid, body = recv_frame(s)
    assert pid == cg.P_S_LOBBY_CREATE_ROOM, pid
    room_id = cg.PBReader(body).dict().get(1)
    s.sendall(cg.encode_frame(cg.P_C_LOBBY_START_TUTORIAL, cg.pb_int32(1, 1)))
    pid, _ = recv_frame(s)
    assert pid == cg.P_S_LOBBY_START_GAME, pid
    s.sendall(cg.encode_frame(cg.P_C_CHESS_CHECK_ROOM_READY))
    pid, _ = recv_frame(s)
    assert pid == cg.P_S_GAME_STAGE_ROOM_READY, pid
    s.sendall(cg.encode_frame(cg.P_C_CHESS_INIT))
    teams = {}
    gun_ids = []
    while len(teams) < 3:
        pid, body = recv_frame(s)
        if pid != cg.P_S_SET_TEAM_INFO:
            continue
        uid = cg.PBReader(body).dict().get(1)
        for e in cg.pb_repeated(body, 2):
            entry = cg.PBReader(e).dict()
            gi = cg.PBReader(entry[2]).dict()
            assert gi.get(2) in valid, "GunImage %r 不在 5005" % (gi.get(2),)
            gun_ids.append(gi.get(1))
        teams[uid] = len(cg.pb_repeated(body, 2))
    # 真人的 17204 要等它点「确定」（7236）
    s.sendall(cg.encode_frame(cg.P_C_CHESS_PREPARE_SET_TEAM, cg.pb_int32(1, 1)))
    while True:
        pid, body = recv_frame(s)
        if pid == cg.P_S_SET_TEAM_INFO:
            d = cg.PBReader(body).dict()
            if d.get(1) == HUMAN:
                for e in cg.pb_repeated(body, 2):
                    entry = cg.PBReader(e).dict()
                    gi = cg.PBReader(entry[2]).dict()
                    assert gi.get(2) in valid, "GunImage %r 不在 5005" % (gi.get(2),)
                    gun_ids.append(gi.get(1))
                teams[HUMAN] = len(cg.pb_repeated(body, 2))
                break
    s.close()
    print("live gateway room=%s teams=%r" % (room_id, teams))
    print("32 个 GunId=%r 唯一=%s" % (sorted(gun_ids), len(set(gun_ids)) == len(gun_ids)))
    print("全部 GunImage ∈ 5005（%d 条）：YES" % len(valid))


main()
