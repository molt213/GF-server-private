# -*- coding: utf-8 -*-
"""从当前 handlers.py 还原出 G-S4 修改前的版本，落成 handlers.py.pre_gs4.bak。

做法：把 G-S4 改动的两处整块文本（段首注释行 + gun_combine 函数）换回原文
（原文逐字来自本次修改前 grep/Read 到的内容），并在两处都恰好匹配 1 次时写盘。
"""
import pathlib

P = pathlib.Path(r"D:\claude\gf\gfserver\server\handlers.py")

PAIRS = []

# (1) 段首注释行
PAIRS.append((
'''#   Gun/combineGun     {gun_with_user_id, combine:[gun_with_user_id]}  扩编：吃同名枪 +1 编制位
#                      （**combine 元素是实例 id，不是 gun_id**：客户端
#                      CombineController::RequestCombine 写的是 arrItem[i].gun.<+0x18>
#                      = Gun.id（long），与服务端按 id 匹配一致，2026-10-12 复核）
''',
'''#   Gun/combineGun     {gun_with_user_id, combine:[gun_id]}   扩编：吃同名枪 +1 编制位
'''))

# (2) gun_combine 函数体（新 -> 旧）
PAIRS.append((
'''def gun_combine(uid, req):
    """扩编（17:38:58 实抓 {gun_with_user_id, combine:[]}）。combine=被吃掉的
    同名人形**实例 id**（gun_with_user_id，不是 gun_id：客户端
    CombineController::RequestCombine 写 arrItem[i].gun.id），每只 +1 编制位
    （上限 5）并从仓库移除；空列表也正常回枪行（客户端空选确认也发本端点）。

    健壮性（2026-10-12 复核 G-S4）：
      · 锁定的副本（is_locked=1）与在队副本（team_id!=0）**不吃**——客户端材料
        列表 CombineController::CanShowInMaterialList 已按这两项过滤，服务端补齐
        对称，防越权请求毁掉锁定/在队人形；跳过时写变更日志留痕；
      · 副本带的装备先解绑回仓库（否则 equip 行 gun_with_user_id 悬挂在已删枪 id 上）；
      · 目标 number 非数字（脏数据）**拒绝整单**（回 {"status": 0}）——猜成 1 会把
        真实编制数写成 2，反而丢数据；缺字段/空串仍按 1 处理。"""
    gun_key = str(req.get("gun_with_user_id") or "")
    combine = req.get("combine") or []
    if not isinstance(combine, list):
        combine = []

    def apply(d):
        gun = _gun_row_by_id(d, gun_key)
        if gun is None:
            return None
        raw_num = gun.get("number")
        if raw_num in (None, ""):
            cur = 1
        else:
            try:
                cur = int(raw_num)
            except (TypeError, ValueError):
                state.log_note("Gun/combineGun number 非法，拒绝 gun=%s number=%r"
                               % (gun_key, raw_num))
                return None
        eaten = []
        rows = d.setdefault("gun_with_user_info", [])
        for cid in combine:
            row = _gun_row_by_id(d, str(cid))
            if row is None or row is gun:
                continue
            if str(row.get("gun_id")) != str(gun.get("gun_id")):
                continue
            if str(row.get("is_locked") or "0") not in ("", "0"):
                state.log_note("Gun/combineGun 跳过锁定副本 %s" % cid)
                continue
            if str(row.get("team_id") or "0") not in ("", "0"):
                state.log_note("Gun/combineGun 跳过在队副本 %s" % cid)
                continue
            if cur >= GUN_LINK_MAX:
                break
            cur += 1
            gun["number"] = str(cur)
            # 副本的装备先解绑回仓库（否则装备行悬挂在已删枪 id 上）
            for i in range(1, 5):
                eq = str(row.get("equip%d" % i) or "0")
                if eq not in ("", "0"):
                    _equip_unbind(d, eq, row.get("id"))
                    row["equip%d" % i] = "0"
            rows.remove(row)
            eaten.append(str(cid))
        return eaten
''',
'''def gun_combine(uid, req):
    """扩编（17:38:58 实抓 {gun_with_user_id, combine:[]}）。combine=被吃掉的
    同名人形 gun_with_user_id 列表，每只 +1 编制位（上限 5）并从仓库移除；
    空列表也正常返回枪行（客户端空选确认也发本端点）。"""
    gun_key = str(req.get("gun_with_user_id") or "")
    combine = req.get("combine") or []
    if not isinstance(combine, list):
        combine = []

    def apply(d):
        gun = _gun_row_by_id(d, gun_key)
        if gun is None:
            return None
        eaten = []
        rows = d.setdefault("gun_with_user_info", [])
        for cid in combine:
            row = _gun_row_by_id(d, str(cid))
            if row is None or row is gun:
                continue
            if str(row.get("gun_id")) != str(gun.get("gun_id")):
                continue
            if int(gun.get("number") or 1) >= GUN_LINK_MAX:
                break
            gun["number"] = str(int(gun.get("number") or 1) + 1)
            rows.remove(row)
            eaten.append(str(cid))
        return eaten
'''))

src = P.read_text(encoding="utf-8")
out = src
for i, (new, old) in enumerate(PAIRS, 1):
    n = out.count(new)
    print("块 %d 匹配 %d 次" % (i, n))
    if n != 1:
        raise SystemExit("块 %d 不唯一，未写盘" % i)
    out = out.replace(new, old)
bak = P.with_name(P.name + ".pre_gs4.bak")
bak.write_text(out, encoding="utf-8")
print("已写", bak)
