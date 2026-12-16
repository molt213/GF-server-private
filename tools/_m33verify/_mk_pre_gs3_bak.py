# -*- coding: utf-8 -*-
"""从当前 handlers.py 还原出 G-S3 修改前的版本，落成 handlers.py.pre_gs3.bak。

做法：把 gun_contract 里 G-S3 新增/改写的整块文本换回原文（原文逐字来自本次
修改前 Read 到的 4939-4965 行），然后校验：替换后文件与当前文件的差异只有该块。
只在确实匹配到 1 处时写盘。
"""
import pathlib

P = pathlib.Path(r"D:\claude\gf\gfserver\server\handlers.py")
NEW = '''@handler("Gun/contract")
def gun_contract(uid, req):
    """誓约（17:36:41 实抓 {gun_with_user_id}；该枪 favor 已满格、soul_bond=0
    → 契约即誓约）。

    客户端契约（GF.Battle.Gun::RequestContract 0x2c280f8 / RequestContractHandle
    0x2c28260 反汇编，2026-10-12）：请求只写 gun_with_user_id；处理函数**没有
    失败分支**——拿到响应就按 Contains('soul_bond_time') 取值、置誓约标志、
    调 UserInfo::set_ring(ring-1) 本地扣 1 枚戒指、触发誓约 Action（演出）。
    所以：
      · 「无戒指也放行」不是宽容，而是与客户端保持一致——客户端根本表达不出
        「服务端拒绝」，拒绝只会让本地已显示誓约的界面与存档脱勾；
      · 服务端必须同步扣戒指（否则重登回涨），库存 <=0 时钳在 0（不写负数）
        并在变更日志留痕；
      · 重复契约必须幂等（已 soul_bond=1 就回现状）：否则 favor_toplimit 会被
        翻倍两次（干跑实证 2000000→4000000）并多扣一枚戒指。
    好感满格的门在客户端 UI（本服务端不另设 gate，同上：加了只会脱勾）。"""
    gun_key = str(req.get("gun_with_user_id") or "")

    def apply(d):
        gun = _gun_row_by_id(d, gun_key)
        if gun is None:
            return None
        if str(gun.get("soul_bond") or "0") == "1":
            return gun                 # 已誓约：幂等，不翻倍、不重复扣戒指
        gun["soul_bond"] = "1"
        gun["soul_bond_time"] = str(state.now())
        # 誓约后好感上限翻倍（客户端按 100→200 心显示，实测 2026-10-11）
        try:
            gun["favor_toplimit"] = str(int(gun.get("favor_toplimit") or 0) * 2)
        except (TypeError, ValueError):
            pass
        ring = None
        for it in d.get("item_with_user_info") or []:
            if str(it.get("item_id")) == "7":
                ring = it
                break
        if ring is not None and int(ring.get("number") or 0) > 0:
            ring["number"] = str(int(ring.get("number") or 0) - 1)
        else:
            state.log_note("Gun/contract 无戒指仍放行 gun=%s ring=%s"
                           % (gun_key, "缺行" if ring is None
                              else ring.get("number")))
        return gun
'''

OLD = '''@handler("Gun/contract")
def gun_contract(uid, req):
    """誓约（17:36:41 实抓 {gun_with_user_id}；该枪 favor 已满格、soul_bond=0
    → 契约即誓约）。有戒指（道具 7）扣 1 枚，无戒也放行（本地移植口径）。"""
    gun_key = str(req.get("gun_with_user_id") or "")

    def apply(d):
        gun = _gun_row_by_id(d, gun_key)
        if gun is None:
            return None
        gun["soul_bond"] = "1"
        gun["soul_bond_time"] = str(state.now())
        # 誓约后好感上限翻倍（客户端按 100→200 心显示，实测 2026-10-11）
        try:
            gun["favor_toplimit"] = str(int(gun.get("favor_toplimit") or 0) * 2)
        except (TypeError, ValueError):
            pass
        state.add_item(d, 7, -1)      # 无库存时 add_item 负数是 no-op
        return gun
'''

src = P.read_text(encoding="utf-8")
n = src.count(NEW)
print("匹配到 G-S3 新块:", n)
if n != 1:
    raise SystemExit("不唯一，未写盘")
out = src.replace(NEW, OLD)
bak = P.with_name(P.name + ".pre_gs3.bak")
bak.write_text(out, encoding="utf-8")
print("已写", bak)
