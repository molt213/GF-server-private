"""侦察脚本(只读)：读客户端本地「兵棋梯队」数据（FlightChessData.userInfo → ChessUserInfo
→ teamList → ChessTeam.listGuns → PlayerChessData），打印客户端自己用的
(gunId, gunImage, skin, uid, gunType)，用来确认 gunImage 的语义。

链：slot[0x7a93aa0] → FlightChessData klass → [klass+0xb8] statics
    get_userInfo 读 [statics+0xc8]（dis_live 0x2575698）
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import probe_dict as P  # noqa: E402


def ptrs(obj, lo=0x10, hi=0x80, want=None):
    out = []
    for off in range(lo, hi, 8):
        v = P.u64(obj + off)
        if 0x4000000000 < v < 0x8000000000:
            kn = P.klass_name(v)
            out.append((off, v, kn))
            if want and want in (kn or ""):
                return out
    return out


def list_items(obj):
    """List<T>：+0x10 数组, +0x18 size；数组：+0x18 max_length, 数据 +0x20"""
    if not obj:
        return None, []
    arr = P.u64(obj + 0x10)
    n = P.i32(obj + 0x18)
    if not arr or not (0 <= n < 10000):
        return n, []
    data = arr + 0x20
    return n, [P.u64(data + i * 8) for i in range(n)]


def player_chess(obj):
    b = P.read(obj + 0x10, 0x14)
    gun_id, gun_image, skin, uid, gun_type = struct.unpack("<iiiiI", b)
    return dict(gunId=gun_id, gunImage=gun_image, skin=skin, uid=uid, gunType=gun_type)


def main():
    slot = P.BASE + 0x7a93aa0
    klass = P.u64(P.u64(slot))
    st = P.u64(klass + 0xb8)
    ui = P.u64(st + 0xc8)
    print("FlightChessData klass=%#x statics=%#x userInfo=%#x klass=%r"
          % (klass, st, ui, P.klass_name(ui)))
    if not ui:
        print("!! userInfo NULL（本地梯队还没解码）")
        # 直接把 statics 0x10..0x120 的指针列出来
        for off, v, kn in ptrs(st, 0x10, 0x120):
            print("  statics+%#04x -> %#x %r" % (off, v, kn))
        return
    n, teams = list_items(P.u64(ui + 0x10))
    print("teamList size=%s  elem0 klass=%r" % (n, P.klass_name(teams[0]) if teams else None))
    if not teams:
        for off, v, kn in ptrs(ui, 0x10, 0x60):
            print("  ui+%#04x -> %#x %r" % (off, v, kn))
        return
    for ti, t in enumerate(teams[:3]):
        print(" team[%d] %#x klass=%r teamId=%d" % (ti, t, P.klass_name(t), P.i32(t + 0x20)))
        tg = None
        for off, v, kn in ptrs(t, 0x10, 0x30):
            if "List`1" in (kn or ""):
                c, items = list_items(v)
                if items and "PlayerChessData" in (P.klass_name(items[0]) or ""):
                    tg = (off, v, c, items)
                    break
        if not tg:
            for off, v, kn in ptrs(t, 0x10, 0x30):
                print("   t+%#04x -> %#x %r" % (off, v, kn))
            continue
        off, v, c, items = tg
        print("   listGuns@%#04x size=%d" % (off, c))
        for i, it in enumerate(items[:10]):
            print("     [%d] %#x klass=%r %s"
                  % (i, it, P.klass_name(it), player_chess(it) if it else None))


main()
