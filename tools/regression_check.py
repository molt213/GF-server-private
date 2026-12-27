"""回归门：把 2026-11-20 这一轮定案的行为钉死。

用法::

    python tools/regression_check.py        # 严格模式：任一断言失败 exit 1
    python tools/regression_check.py -v     # 顺带打印通过的条目

为什么存在
----------
这个项目是单文件服务端（server/handlers.py，4 万行、500+ 端点、大量共享
helper）。历史上多次出现「为了修 A 改了共享函数，把已经验过的 B 砸了」，
而当时的验收只有 py_compile + 路由覆盖审计 —— 这两项都不检查行为。

所以这里把每个修过的行为写成断言：**断言描述的是「正确的用户可见行为」，
不是实现细节**。任何人（包括自动化工作流）改动 handlers.py 之后跑一遍，
改坏了就会红。

约定
----
* 新修一个 bug，就在这里加一条断言，并在 docstring 里写清「为什么」。
* 断言尽量走**公开函数**；必须碰内部函数时用 monkeypatch，并在 finally 里还原。
* 不要为了让断言通过而改断言 —— 断言红说明行为回退了。
"""
import inspect
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
import re
import sys
import traceback
from pathlib import Path
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HANDLERS_PY = os.path.join(ROOT, "server", "handlers.py")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from test_isolation import IsolationError, active_scope, isolated_test


PASSED = []
FAILED = []


def check(name, fn):
    try:
        fn()
        PASSED.append(name)
    except AssertionError as exc:
        FAILED.append((name, str(exc)))
    except Exception as exc:  # noqa: BLE001 - 断言里任何异常都算失败
        FAILED.append((name, "%s: %s" % (type(exc).__name__, exc)))


def eq(actual, expected, label=""):
    if actual != expected:
        raise AssertionError("%s 期望 %r，实际 %r" % (label, expected, actual))


def read_source():
    """handlers.py（facade）+ handlers_impl/*.py 的全部源码。

    2026-11-21 路由注册与业务函数按域拆进了 handlers_impl/ 包，facade 只
    保留 re-export；单文件时代的文本断言（@handler 计数、_quest_tick 键集）
    改为扫整个包，检查语义不变且覆盖面更全。
    """
    import glob as _glob
    parts = []
    with open(HANDLERS_PY, encoding="utf-8") as fh:
        parts.append(fh.read())
    impl_dir = os.path.join(os.path.dirname(HANDLERS_PY), "handlers_impl")
    for path in sorted(_glob.glob(os.path.join(impl_dir, "*.py"))):
        if os.path.basename(path) == "__init__.py":
            continue
        with open(path, encoding="utf-8") as fh:
            parts.append(fh.read())
    return "\n".join(parts)


# ------------------------------------------------------------------ 结构

def t_routes_unique():
    keys = re.findall(r'^@handler\("([^"]+)"', read_source(), re.M)
    seen = {}
    for key in keys:
        seen[key] = seen.get(key, 0) + 1
    dups = sorted(k for k, n in seen.items() if n > 1)
    eq(dups, [], "@handler 重复注册")
    if len(keys) < 518:
        raise AssertionError(
            "路由数掉到 %d（2026-11-19 定案时是 518）" % len(keys))


def t_critical_routes_present():
    required = [
        "Equip/finishAllDevelop", "Equip/quickDevelop", "Equip/finishDevelop",
        "Gun/finishAllDevelop", "Gun/finishDevelop",
        "Fairy/finishAllDevelop", "Fairy/finishDevelop",
        "Mission/battleFinish", "Mission/abortMission", "Mission/endTurn",
        "Index/Quest", "Index/accomplishDailyQuest",
        "Index/accomplishWeeklyQuest", "Index/accomplishAllQuests",
    ]
    missing = [r for r in required if r not in handlers.HANDLERS]
    eq(missing, [], "关键路由缺失")


def t_quest_progress_keys_known():
    keys = set(re.findall(r'_quest_tick\(\s*[^,]+,\s*"([a-z_0-9]+)"',
                          read_source()))
    if not keys:
        raise AssertionError("handlers.py 里一条 _quest_tick 都找不到")
    known = set(handlers._WEEKLY_PROGRESS_KEYS)
    # 2026-11-20 修正判据：_WEEKLY_PROGRESS_KEYS 是官方 **weekly** 样本的
    # 41 键快照，**不含每日表 5188 独有的 type**（mission / like / gift /
    # recycle / rescue / upgrade_equip …）。客户端 get_IsAccomplished 查的是
    # 任务行的 type 本身，而 _daily_row 下发的键集是
    # `_quest_type_keys(5188) ∪ _WEEKLY_PROGRESS_KEYS` —— 所以判据必须是
    # 「41 键 ∪ 5188 type ∪ 5189 type」。旧判据会把正确的每日键判成非法。
    for tid in (5188, 5189):
        known |= set(handlers._quest_type_keys(tid))
    unknown = sorted(keys - known)
    eq(unknown, [], "任务进度用了官方 type 之外的键（客户端查不到）")


# 5188/5189 表里有行、但**确实没有可用数据源**的 type（不是忘了埋）。
# 每补上一条，就要同时从这里删掉，并把证据写进入口处的注释。
# 2026-12-15 B3.1：rescue / get_vehicle_component / upgrade_value / upgrade_equip
# / borrow_friend_team / heart_collect 已按 B1 补上埋点并从白名单删除；只留派生键。
_NO_HOOK_KNOWN = {
    # 派生键：值由 _quest_progress_out 的 complete_key 现算，不落账本、不 tick。
    "weekly_complete": "派生值：_weekly_row 用 _quest_complete_count 现算已完成条数",
    "daily_complete": "派生值：_daily_row 用 _quest_complete_count 现算已完成条数",
}


def _ticked_keys():
    src = read_source()
    keys = set(re.findall(r'_quest_tick\([^)]*?"([a-z_0-9]+)"', src))
    for m in re.findall(r'win_keys\s*=\s*\[([^\]]*)\]', src):
        keys |= set(re.findall(r'["\']([a-z_0-9]+)["\']', m))
    for m in re.findall(r'win_keys\.append\("([a-z_0-9]+)"\)', src):
        keys.add(m)
    return keys


def t_quest_tables_have_hooks():
    """5188/5189 里每个 type 要么有埋点，要么明确列在无数据源白名单里。

    「有任务行、没埋点」= 玩家永远做不完那条任务。2026-11-20 实机账本
    （.tmp/e2e/daily_quest_state.json）抽中 identity 4/11/17，对应
    mission / upgrade_equip / borrow_friend_team 三个 type，进度全是 0，
    正是用户报的「其他任务都没法推进」。
    """
    ticked = _ticked_keys()
    missing = []
    for tid in (5188, 5189):
        for key in handlers._quest_type_keys(tid):
            if key not in ticked and key not in _NO_HOOK_KNOWN:
                missing.append("%s(%s)" % (key, tid))
    eq(missing, [], "表里有任务行但完全没有埋点（玩家永远做不完）")


def t_mission_hook_on_win():
    """通关类每日任务（5188 identity=4, type=mission）必须随胜利记账。"""
    src = inspect.getsource(handlers._settle_mission_win)
    if '"mission"' not in src:
        raise AssertionError(
            "_settle_mission_win 不再记 mission —— 每日「完成 N 次关卡」永远 0/N")


def t_recycle_hook_on_retire():
    """拆解类每日任务（5188 identity=8, type=recycle）必须随拆解记账。"""
    for fn in (handlers.gun_retire, handlers.equip_retire):
        if '"recycle"' not in inspect.getsource(fn):
            raise AssertionError(
                "%s 没记 recycle —— 每日「资源回收」推不动" % fn.__name__)


def t_gift_hook_on_gift():
    """送礼类每日任务（5188 identity=21, type=gift）两个人形/铁血入口都要记。"""
    for fn in (handlers.dorm_gift_to_gun, handlers.dorm_gift_to_sangvis):
        if '"gift"' not in inspect.getsource(fn):
            raise AssertionError(
                "%s 没记 gift —— 每日「赠送礼物」推不动" % fn.__name__)


def _gift_memory_state(data, now=1797306059):
    """送礼断言用的假 state：mutate/load 只作用在内存 data，绝不落盘真实存档。

    ui/add_item/add_skin 都是内存实现；表读取仍走真实 5087 / gun_exp_info。
    """
    class _FakeState:
        def __init__(self):
            self.mutates = []

        def now(self):
            return now

        def mutate(self, fn, note=""):
            self.mutates.append(note)
            return fn(data)

        def load(self):
            return data

        def ui(self, d):
            return d.setdefault("user_info", {})

        def add_item(self, d, item_id, num):
            items = d.setdefault("item_with_user_info", [])
            for it in items:
                if str(it.get("item_id")) == str(item_id):
                    it["number"] = str(int(it.get("number") or 0) + int(num))
                    return it
            it = {"id": str(9000000 + len(items)), "item_id": str(item_id),
                  "number": str(num), "last_recover_time": "0"}
            items.append(it)
            return it

        def add_skin(self, d, skin_id):
            pass

        def log_note(self, note):
            pass
    return _FakeState()


def _gift_player(gun, gifts):
    return {"user_info": {"id": "42", "favor": "0"},
            "gun_with_user_info": [gun],
            "gift_with_user_info": [{"item_id": str(i), "number": str(n)}
                                    for i, n in gifts.items()],
            "item_with_user_info": []}


def t_gift_exp_gift_response():
    """作战报告书等人形经验礼物赠送后，响应必须带顶层 gun_with_user_id 与
    gun_exp（= 入账后累计总经验），否则客户端经验条/等级不刷新。

    RequestGiveGiftToGun::SuccessJsonHandleData（VA 0x2e96a18）在无条件本地扣
    礼物后，只有响应同时含这两个键才 Gun::set_experience；而
    Gun::set_experience（0x2c28e44）是绝对总经验赋值，发本次增量会让已有
    经验的人形经验条回退。经验礼物判据 = 5087 exp 列 > 0（24 行）。"""
    import copy
    from handlers_impl import battle_settle as bs, common, factory

    def call(data, item_id, gun_key):
        fake = _gift_memory_state(data)
        with patch.object(factory, "state", fake), \
                patch.object(common, "state", fake):
            return handlers.dorm_gift_to_gun(
                "42", {"item_id": item_id, "gun_with_user_id": gun_key,
                       "num": 1, "new": 1}), fake

    # (a) Lv1 新枪 + 作战报告书 200001(exp=3000)
    gun = {"id": "777", "gun_id": "1", "gun_exp": "0", "gun_level": "1",
           "favor": "0", "favor_toplimit": "1000000", "life": "100",
           "number": "1", "if_modification": "0"}
    d = _gift_player(gun, {200001: 2})
    resp, fake = call(d, 200001, 777)
    eq(fake.mutates and len(fake.mutates), 1, "应走一次 mutate")
    eq(resp.get("gun_with_user_id"), 777, "顶层 gun_with_user_id 必须是 int 实例 id")
    eq(resp.get("gun_exp"), 3000, "顶层 gun_exp")
    eq(d["gun_with_user_info"][0]["gun_exp"], "3000", "存档 gun_exp")
    eq(d["gun_with_user_info"][0]["gun_level"],
       str(bs._gun_level_by_exp(3000)), "存档 gun_level 按经验表上升")
    if int(d["gun_with_user_info"][0]["gun_level"]) <= 1:
        raise AssertionError("3000 经验应至少升到 2 级")
    eq(d["gift_with_user_info"][0]["number"], "1", "200001 库存 -1")

    # (b) 已有 50000 经验的人形 + 200002(exp=10000) → 60000 总经验
    lv50k = bs._gun_level_by_exp(50000)
    gun = {"id": "888", "gun_id": "1", "gun_exp": "50000",
           "gun_level": str(lv50k), "favor": "0", "favor_toplimit": "1000000",
           "life": "100", "number": "1", "if_modification": "0"}
    d = _gift_player(gun, {200002: 1})
    resp, _ = call(d, 200002, 888)
    eq(resp.get("gun_exp"), 60000, "gun_exp 必须是累计总经验而非本次增量")
    eq(d["gun_with_user_info"][0]["gun_exp"], "60000", "存档累计经验")

    # (c) 普通好感礼物 100003(favor=10000, exp=0)：加好感，不加顶层两键
    gun = {"id": "999", "gun_id": "1", "gun_exp": "0", "gun_level": "1",
           "favor": "0", "favor_toplimit": "1000000", "life": "100",
           "number": "1", "if_modification": "0"}
    d = _gift_player(gun, {100003: 1})
    resp, _ = call(d, 100003, 999)
    eq(d["gun_with_user_info"][0]["favor"], "10000", "好感按 5087 favor 列增加")
    if "gun_with_user_id" in resp or "gun_exp" in resp:
        raise AssertionError("exp=0 的普通礼物不应补顶层 gun_with_user_id/gun_exp")
    eq(d["gun_with_user_info"][0]["gun_exp"], "0", "普通礼物不动经验")

    # (d) 库存不足 / 人形不存在：{"status": 0} 且存档零改动
    gun = {"id": "777", "gun_id": "1", "gun_exp": "0", "gun_level": "1",
           "favor": "0", "favor_toplimit": "1000000", "life": "100",
           "number": "1", "if_modification": "0"}
    d = _gift_player(gun, {200001: 0})
    before = copy.deepcopy(d)
    resp, _ = call(d, 200001, 777)
    eq(resp, {"status": 0}, "库存不足")
    eq(d, before, "库存不足不得改存档")
    d = _gift_player(dict(gun), {200001: 3})
    before = copy.deepcopy(d)
    resp, _ = call(d, 200001, 123456)
    eq(resp, {"status": 0}, "人形不存在")
    eq(d, before, "人形不存在不得改存档")

    # (e) 源码级：不再写死 200001，响应字典有两个顶层键
    src = inspect.getsource(handlers.dorm_gift_to_gun)
    code = "\n".join(ln for ln in src.splitlines()
                     if not ln.lstrip().startswith("#"))
    if re.search(r"item_id\s*==\s*200001", code):
        raise AssertionError("dorm_gift_to_gun 仍写死 item_id == 200001")
    for key in ('"gun_with_user_id"', '"gun_exp"'):
        if key not in src:
            raise AssertionError("响应缺顶层键 %s" % key)
    if "_gift_row_vals" not in src:
        raise AssertionError("经验礼物判定应复用 _gift_row_vals（5087 exp 列）")


def t_like_hook_only_on_like_true():
    """点赞类每日任务（5188 identity=16, type=like「点赞5个其他玩家的宿舍」）
    只随**宿舍点赞** Friend/praise 的成功发奖分支记，不随图鉴 Gun/like 记。

    2026-12-15 口径修正（B3.2）：旧断言要求 Gun/like 源码含 "like" 与
    "is True"，但 Gun/like 是图鉴人形详情页 👍（实抓 {"gun_id":9,"like":true}），
    不是宿舍点赞；宿舍点赞走 Friend/praise → social.py::_friend_claim 的
    kind=="praise" 成功分支 `_grant_praise(dd)`。所以断言改为：
      · _friend_claim 的 `_grant_praise` 段内有 `_quest_tick(dd, "like")`；
      · 该埋点只在 praise 成功分支（函数其余部分不出现 _quest_tick）；
      · index.gun_like 源码不再调用 _quest_tick。
    """
    src = inspect.getsource(handlers._friend_claim)
    start = src.find("def _grant_praise")
    end = src.find("state.mutate(_grant_praise", start)
    if start < 0 or end <= start:
        raise AssertionError(
            "_friend_claim 找不到 praise 成功发奖分支 _grant_praise")
    seg = src[start:end]
    if '_quest_tick(dd, "like")' not in seg:
        raise AssertionError(
            "Friend/praise 成功发奖分支没记 like —— 每日「点赞5个其他玩家的宿舍」"
            "推不动（5188 identity=16, type=like）")
    rest = src[:start] + src[end:]
    if "_quest_tick" in rest:
        raise AssertionError(
            "_friend_claim 在 praise 成功分支之外也调用了 _quest_tick —— "
            "重复/拒绝/电池分支不应记点赞进度")
    gun_src = inspect.getsource(handlers.gun_like)
    if "_quest_tick" in gun_src:
        raise AssertionError(
            "Gun/like（图鉴人形点赞）仍在记任务进度 —— 5188 like 是宿舍点赞，"
            "不是图鉴 👍")
    if "is True" in gun_src or '"like"' in gun_src.split('"""')[-1]:
        raise AssertionError(
            "Gun/like 仍保留旧 like 判断/埋点代码（应已是纯明文 ack []）")



# ------------------------------------------------------------------ 工厂制造

def t_equip_finish_all_wraps_equip_with_user():
    """领取全部的 add_list 元素必须包一层 `equip_with_user`。

    meta 94925（RequestGetAllDevelopEquipment::SuccessJsonHandleData）逐元素
    `if (!e.Contains("equip_with_user")) continue;` 才 `Equip::.ctor(e["equip_with_user"])`。
    裸装备行在 Contains 处被跳过，而 `cost_item3_num` 的扣减
    （`set_quickDevelop(quick - cost_item3_num)`）在循环**之前**无条件执行。
    2026-11-20 实测现象：勾「使用快速制造契约」点领取全部 → 契约扣了、装备
    一件不进包。
    """
    src = inspect.getsource(handlers.finish_all_develop_equip)
    if '"equip_with_user"' not in src:
        raise AssertionError(
            "add_list 元素没有包 equip_with_user —— 客户端 Contains 为假会"
            "逐件 continue，契约白扣、装备不进包")


def t_multi_slots_falls_back_to_any_free():
    """批量制造不能在「slot 1 被占」时整单拒绝。

    客户端批量请求（RequestBatchDevelopEquipment meta 94921）**没有
    build_slot**，start 恒兜底 1；客户端点确认前不查空槽，且
    SuccessJsonHandleData（94922）无条件本地扣 build_multi 份资源。
    只试连续槽 → 槽 1 被占就 slot-range → 玩家只扣资源不出货
    （l1.changes.log:1551 实证 `未落账 原因=slot-range`）。
    """
    src = inspect.getsource(handlers._multi_slots)
    if "free" not in src:
        raise AssertionError("_multi_slots 只试连续槽 —— 槽 1 被占即 slot-range")
    if "hi <= 0" not in src:
        raise AssertionError("没有处理 max_slot 未知的兜底路径")


def t_multi_slots_partial_degrades():
    """空槽不足 n 时装备批量必须「有几个造几个」，不能整单拒绝。

    只在「槽1被占」这一种情形上回退还不够：玩家先造了几个没领、再点批量
    制造 N 件而只剩 M<N 个空槽时，旧逻辑仍返回 None → 整单不落账；而
    客户端 94922 已经无条件按 build_multi 本地扣了四资源 = 白扣。
    partial=True 只给 `Equip/developMulti` 用；人形/妖精的响应按实际长度
    处理（94913），保持整单拒绝。
    """
    src = inspect.getsource(handlers._multi_slots)
    if "partial=False" not in src:
        raise AssertionError("_multi_slots 没有 partial 开关")
    if "return free or None" not in src:
        raise AssertionError("空槽不足 n 时没有降级为「有几个给几个」")
    body = inspect.getsource(handlers.equip_develop_multi)
    parts = body.split('"""')
    code = parts[-1] if len(parts) >= 3 else body
    if "partial=True" not in code:
        raise AssertionError("Equip/developMulti 没有开 partial")
    if "made = len(slots)" not in code:
        raise AssertionError("没有按实有空槽数算 made")
    if "-made)" not in code:
        raise AssertionError("扣费仍按名义 num 而不是实造 made")
    if "n=made" not in code:
        raise AssertionError("任务埋点仍按名义 num 而不是实造 made")


def t_finish_all_equip_carries_slot_fields():
    """领取全部的包装元素必须同时带 equip_with_user 与顶层 equip_id/build_slot。

    94925 两条分支：`Contains("equip_with_user")` 命中 → Equip::.ctor 入包；
    未命中落到 0x2e8ad48，`Contains("equip_id")` 命中才按 (equip_id,
    build_slot) 到 DevelopAction 列表 Find+Remove。只包 equip_with_user 时
    装备能进包但制造卡片永远不消失（2026-11-20 独立复核 R4）。
    """
    src = inspect.getsource(handlers.finish_all_develop_equip)
    parts = src.split('"""')
    code = parts[-1] if len(parts) >= 3 else src
    for key in ('"equip_with_user": r', '"equip_id": eid', '"build_slot": slot'):
        if key not in code:
            raise AssertionError(
                "包装元素缺 %s —— 94925 的入包/清卡片分支走不通" % key)


def t_finish_all_equip_sends_two_elements():
    """每件装备必须发两个元素：一个入包、一个清卡片。

    94925 的两条分支互斥（`if Contains("equip_with_user") { ctor } else if
    Contains("equip_id") { Find+Remove }`），所以单个元素无论怎么拼都只能
    命中一条：只带 equip_with_user → 卡片留着；只带 equip_id/build_slot
    → 装备不进包（2026-11-21 复核 R6）。
    """
    src = inspect.getsource(handlers.finish_all_develop_equip)
    parts = src.split('"""')
    code = parts[-1] if len(parts) >= 3 else src
    if code.count("wrapped.append(") < 2:
        raise AssertionError(
            "只发了一个元素 —— 94925 的入包/清卡片分支只能命中一条，"
            "另一半永远不执行")


def t_build_heavy_is_boolean():
    """`build_heavy` 是布尔（0 普通 / 1 重型），不是面板 type 原值。

    94921 `Request` @0x27dbe14：`w8=[x19+0x4c]`（type），
    `w8==3 → 写 1`、`w8==1 → 写 0`、其它 → 不写键。
    旧实现按 type 原值判 `heavy == 3`，永不成立 → 重型任务进度不加、
    快速契约 qi 永远按 1 扣。
    """
    src = inspect.getsource(handlers.equip_develop_multi)
    # 只查代码体：docstring 里会引用「旧写法 heavy == 3」作为历史说明
    parts = src.split('"""')
    code = parts[-1] if len(parts) >= 3 else src
    if "heavy == 1" not in code:
        raise AssertionError("没有按布尔判 build_heavy（应为 heavy == 1）")
    for bad in ("heavy == 3", "heavy >= 3"):
        if bad in code:
            raise AssertionError("仍按 type 原值判重型（%s）" % bad)


def _fake_equip_l1(acts, pending=None, items=None):
    return {
        "develop_equip_act_info": acts,
        "_equip_build_pending": {} if pending is None else pending,
        "item_with_user_info": [] if items is None else items,
    }


def t_develop_start_time_zero_is_finished():
    """start_time=0 必须算「已完成」。

    客户端倒计时 = startTime + duration - now；startTime=0 时算出来是负数，
    UI 显示「00:00:00 制造完毕」。服务端若判未完成，finishAllDevelop 会跳过，
    客户端就弹「快速制造契约不足」——2026-11-20 实机回归。
    """
    eq(handlers._develop_finished("equip", 77, 0), True, "int 0")
    eq(handlers._develop_finished("equip", 77, "0"), True, "字符串 0")
    eq(handlers._develop_finished("equip", 77, None), True, "None")
    eq(handlers._develop_finished("equip", 77, ""), True, "空串")


def t_develop_running_is_not_finished():
    now = handlers.state.now()
    eq(handlers._develop_finished("equip", 77, now), False, "刚开工")
    eq(handlers._develop_finished("equip", 77, now - 10000), True,
       "840 秒前开工应当完成")


def t_empty_slot_is_not_collectible():
    """空槽（官方模板行）不能被当成「可领」，也不能拖累 finishAllDevelop。"""
    l1 = _fake_equip_l1({"1": {"equip_id": "", "build_slot": 1,
                               "start_time": 0, "is_produce": 0}})
    eq(handlers._develop_collectible(l1, "equip", "1"), (False, "empty"),
       "空槽")


def t_finished_slot_is_collectible():
    l1 = _fake_equip_l1({"1": {"equip_id": "77", "build_slot": 1,
                               "start_time": 0}})
    ok, why = handlers._develop_collectible(l1, "equip", "1")
    eq((ok, why), (True, ""), "start_time=0 的成品槽")


def t_gate_finished_costs_nothing():
    l1 = _fake_equip_l1({"1": {"equip_id": "77", "build_slot": 1,
                               "start_time": 0}})
    eq(handlers._collect_gate(l1, "equip", "1", False), (True, False),
       "已完成领取不得扣快速契约")


def t_gate_running_requires_quick():
    now = handlers.state.now()
    l1 = _fake_equip_l1({"1": {"equip_id": "77", "build_slot": 1,
                               "start_time": now}})
    eq(handlers._collect_gate(l1, "equip", "1", False), (False, False),
       "未完成且没要快速时不能领")


# ------------------------------------------------------------------ 占领

def t_move_keeps_all_spot_rows():
    """移动之后 spot_act_info 不能少行。

    旧实现会把出发点的行整条 remove 掉，于是队伍离开的点从
    spot_act_info 里消失 —— 回合结束的占领结算看不到它，
    `_all_enemy_cleared` 也会因为「该敌点没有行」而永远失败。
    """
    rows = [
        {"spot_id": 5, "team_id": 1, "belong": 1},
        {"spot_id": 6, "team_id": 0, "belong": 2},
    ]
    before = len(rows)
    handlers._move_person_spot(rows, "team_id", 1, 5, 6)
    if len(rows) < before:
        raise AssertionError(
            "移动后点位行从 %d 降到 %d —— 出发点会从 spot_act_info 消失"
            % (before, len(rows)))
    left = [r for r in rows if int(r.get("spot_id") or 0) == 5]
    if not left:
        raise AssertionError("出发点 5 没有任何行了")


# ------------------------------------------------------------------ 战斗胜负

MISSION_ROW_HQ = {
    "win_spot_id": "7", "win_type": "", "win_step": "",
    "turn_limit": "0", "expect_enemy_die_num": "0",
    "lose_type": "", "event_score": "", "exp_parameter": "48",
}


def _with_battle(row, spot_rows, battle_extra=None, fn=None):
    """临时替换战斗态相关函数，跑完还原。

    被测函数 2026-11-21 拆包后定义在 handlers_impl.* 里，函数体读的是其
    **定义模块**的全局名；patch 必须打到那个模块的命名空间才生效（单文件
    时代打进 handlers 模块即可）。patch 的名字、值与还原逻辑不变。
    """
    mod = sys.modules[handlers._mission_win_check3.__module__]
    saved = (mod._BATTLE, mod._mission_row,
             mod._battle_spot_act)
    try:
        mod._BATTLE = {"captured_spots": [], "turn": 1,
                       "win_spot_start_occupied": False,
                       "win_spot_left": False}
        if battle_extra:
            mod._BATTLE.update(battle_extra)
        mod._mission_row = lambda mid: row
        mod._battle_spot_act = lambda: spot_rows
        return fn()
    finally:
        (mod._BATTLE, mod._mission_row,
         mod._battle_spot_act) = saved


def t_hq_with_garrison_is_not_victory():
    """队伍踩在**还有守军**的指挥部上，不能判胜。

    旧实现只看「该点上有 team_id」，不看清没清敌 —— 于是「到达即胜利」，
    而真正的条件是「占领」（belong=1 且敌队清零）。
    """
    spot_rows = [{"spot_id": 7, "team_id": 1, "enemy_team_id": 222,
                  "belong": 2}]
    ok, why = _with_battle(MISSION_ROW_HQ, spot_rows,
                           fn=lambda: handlers._mission_win_check3(1))
    if ok is True:
        raise AssertionError("仍有守军却判胜（reason=%s）" % why)


def t_hq_captured_is_victory():
    """清敌 + 归属变我方 → 必须判胜（不依赖 captured_spots 缓存）。"""
    spot_rows = [{"spot_id": 7, "team_id": 1, "enemy_team_id": 0,
                  "belong": 1}]
    ok, why = _with_battle(MISSION_ROW_HQ, spot_rows,
                           fn=lambda: handlers._mission_win_check3(1))
    eq(ok, True, "已占领 HQ 却没判胜（reason=%r）" % (why,))


def t_battle_finish_settles_win():
    """battleFinish 清敌后必须**当场**判胜并返回 mission_win_result。

    2026-11-20 实机（mid=5，win_spot_id=91，spot 91 的唯一邻居是 90）：
    14:36:58 打掉 spot 90 → battleFinish 只跑了 `_settle_spot_capture`，
    既不调 `_mission_win_check3`、也不跑合围结算 → 客户端拿不到胜利，
    玩家只能点撤退；撤退走 abort 路径 → win3=False → `Mission/lose
    reason=abort`（l1.changes.log:1478 实证）。第 1 局侥幸在 turn 2 开始时
    合围把 91 判给我方才赢了（l1.changes.log:1470 Mission/win）。

    所以这条钉的是：battleFinish 的胜利分支必须自己完成判胜，不能依赖
    下一次回合开始。
    """
    src = inspect.getsource(handlers.mission_battle_finish)
    if "_mission_win_check3" not in src:
        raise AssertionError(
            "battleFinish 不判胜 —— 打完敌人客户端拿不到胜利，只能撤退判负")
    if "mission_win_result" not in src:
        raise AssertionError(
            "battleFinish 响应不含 mission_win_result —— 客户端不会切结算")


def t_surround_runs_after_battle():
    """合围必须在 battleFinish 之后立刻重算，而不是只等回合开始。

    spot 90 打掉后 90 归我方 ⇒ 只与 90 相邻的 91 被包围 ⇒ 应判胜。
    合围现在内联在 `mission_start_enemy_turn` / `mission_start_other_side_turn`
    两个 handler 体内，battleFinish 拿不到。这条要求 battleFinish 的
    enemy_died 分支里出现合围结算（共享函数或内联均可）。
    """
    src = inspect.getsource(handlers.mission_battle_finish)
    if not re.search(r"surround|_settle_surround|_apply_surround", src):
        raise AssertionError(
            "battleFinish 后不重算合围 —— 打掉邻点后包围要点要等下一回合才生效")


def t_battle_finish_has_display_exp_keys():
    """battleFinish 必须按客户端单场面板的入账范围下发经验键（V6-A）。

    r2_m5 实机：BATTLE RESULT 面板 `全局经验+0`、妖精位占位图，而服务端响应
    keys=['ap','seed','spot_act_info','type5_score']，没有任何经验键。客户端
    `BattleResultController::Init`(0x233d080) 在胜场读
    gun_exp[{gun_with_user_id,exp}] / fairy_exp / free_exp
    （tools/_bri_full.txt:902/1477/1499/2586），败场在 0x233de08 直接跳
    0x233f6b4（ResultLossText），只处理 fairy_exp/free_exp。

    这条钉的是 R4（客户端显示 = 服务端结算）：
    1) 胜场响应带 user/gun/fairy/free，败场只带 fairy/free（第 8 轮裁定：
       单场面板的 UserInfo/TextExp 行要求下发 user_exp 且客户端 UserInfo.Exp
       增量 = 下发值；GlobalExp/TextFreeExp 行要求 free_exp = 实加值）；
       **不下发 battle_get_fairy**——它是「战斗获得妖精」掉落族
       （tools/_bri_lit.txt:20/23/25），客户端会新建妖精写入
       GameData.listFairy 并排演出（_bri_full.txt:1568），而服务端不新增
       妖精行；妖精经验只走 fairy_exp；
    2) 单场必须入账（_credit_battle_exp）——客户端胜场把同一份数值逐场加到
       本地对象，服务端若只在整关入账一次，多场关卡会差 N 倍；败场只加妖精/
       全局；
    3) free_exp 下发必须是实加值（设施 204 上限之后）；
    4) 整关结算必须从 L1 battle_exp_log 汇总枪/妖精，并给 user_exp/free_exp
       各入账一次（整关面板会各加一遍）。
    无 battleFinish 的胜利保持 HEAD 的整关一次性入账。
    """
    src = inspect.getsource(handlers.mission_battle_finish)
    for key in ('resp["user_exp"]', 'resp["free_exp"]', 'resp["gun_exp"]',
                'resp["fairy_exp"]'):
        if key not in src:
            raise AssertionError(
                "battleFinish 响应缺单场结算面板显示键 %s" % key)
    if 'resp["battle_get_fairy"]' in src:
        raise AssertionError(
            "battleFinish 下发 battle_get_fairy —— 客户端会新建妖精写入 "
            "GameData.listFairy 并排演出，服务端不新增妖精行（违反 R4）")
    if "_mission_exp(mid" not in src:
        raise AssertionError(
            "battleFinish 的经验数值不是 _mission_exp 取的"
            "（会与整关账本分叉，违反 R4）")
    if "_credit_battle_exp(" not in src:
        raise AssertionError(
            "battleFinish 的经验没有单场入账（_credit_battle_exp）——"
            "客户端逐场累加、服务端整关一次入账，显示与结算会差 N 倍")
    if 'resp["free_exp"] = _disp_free' not in src:
        raise AssertionError(
            "battleFinish 的 free_exp 不是 _add_free_exp 的实加值"
            "（设施 204 上限时面板会显示未入账的数值）")
    settle = inspect.getsource(handlers._settle_mission_win)
    if 'd.get("battle_exp_log")' not in settle:
        raise AssertionError(
            "_settle_mission_win 没有从 L1 battle_exp_log 读逐场入账记录")
    if 'gun_acc[str(gid)]' not in settle:
        raise AssertionError(
            "_settle_mission_win 没有聚合逐场日志里的枪经验")
    # 与 t_settle_mission_win_per_gun_dict 的实际 1000 → 1100 断言配套。
    if 'add_commander_experience(d, full_exp.get("user_exp")' not in settle:
        raise AssertionError(
            "整关结算没有入账 user_exp——客户端整关面板 0x212142c 会加一次，"
            "服务端不加就少一次（R4）")
    if '_add_free_exp(' not in settle:
        raise AssertionError(
            "整关结算没有为全局经验入账——客户端整关面板会再加一遍"
            "mission_win_result.free_exp，服务端不入账就会少一次（R4）")


def t_battle_finish_has_battle_rank():
    """battleFinish 必须下发 `battle_rank`，否则单场结算的作战评级图标恒为默认图。

    证据（2026-12-14 实机 r1 + 反汇编）：
      · settle_probe 实抓 missionResult.rank=A: 4（服务端整关 rank 落在
        5=S/4=A/3=B/2=C/1=失败 的枚举标度）。
      · BattleResultController::Init(0x233d080) 在 0x233d2b4 读响应根键
        `battle_rank`（get_Item → get_Int，tools/_bri_full.txt:142）；
        0x2340808 `sub #2 / cmp #3 / bhi 默认`，rank 2..5 各走一个
        Image::set_sprite 分支，其余落 0x2340b6c 默认图。
      · r1 响应实抓 keys=['ap','seed','spot_act_info','type5_score',
        'user_exp','free_exp','gun_exp','fairy_exp']，没有 battle_rank；
        截图 34_rank_icon_crop_2x 的作战评级因此显示默认捂脸占位。
    这条钉的是：胜场用 `_mission_rank` 的同一标度算本场评级，败场给 1
    （客户端默认失败图），键必须实际写进 resp。
    """
    src = inspect.getsource(handlers.mission_battle_finish)
    if 'resp["battle_rank"]' not in src:
        raise AssertionError(
            "battleFinish 响应缺 battle_rank —— 单场结算作战评级图标恒为默认图")
    if '_mission_rank(mid, _battle_ctx(mid, "battle_result"))' not in src:
        raise AssertionError(
            "battleFinish 的 battle_rank 没有用服务端 rank 公式取"
            "（会与整关 rank 标度分叉）")
    if "else 1" not in src:
        raise AssertionError(
            "battleFinish 败场没有给 battle_rank=1（客户端会落默认图以外的分支）")


def t_battle_finish_user_exp_ledger():
    """单场指挥官经验必须「逐场入账 + 下发」两层一致（第 8 轮账本裁定）。

    第 8 轮按运行期转储定死客户端口径（battle_settle.py 的 B 段证据）：
      · BattleResultController::Init 在胜场（sucess=+0x114=1）把响应的
        user_exp 逐场加到 UserInfo.Exp（0x233de4c add / 0x233de58 set_Exp），
        单场面板的 UserInfo/TextExp 行读同一数值；
      · 整关面板 GameData::AnalysisMissionResult(0x2120f18) 在 0x212142c
        再 set_Exp 一次（mission_win_result.user_exp）。
    ⇒ 客户端胜场 = 每场 user_exp + 整关 user_exp 各一次。服务端必须同层数：
      `_credit_battle_exp` 在胜场逐场入账 user（写 L1 的 experience），
      `mission_battle_finish` 在胜场下发 resp["user_exp"]，
      `_settle_mission_win` 整关再入账一次。

    **这是一条行为断言**：用假的 state 与 _BATTLE 实跑
    `_credit_battle_exp`，检查
      · 胜场把 user_exp 写进 L1 的 user_info.experience，返回值 user 等于该值；
      · 同一幂等键重复调用不重复入账（user 返回 0、experience 不变）；
      · 败场不入账指挥官经验。
    跑完在 finally 里把 state 与 _BATTLE 还原。
    """
    mod = sys.modules[handlers._credit_battle_exp.__module__]
    saved_state = mod.state
    saved_battle = mod._BATTLE

    class _FakeState:
        """最小 state 替身：mutate 直接作用在内存 dict 上；ui 取 user_info。"""

        def __init__(self):
            self.d = {}

        def mutate(self, fn, note=""):
            return fn(self.d)

        def ui(self, d):
            return d.setdefault("user_info", {})

        def add_item(self, d, item_id, num):
            items = d.setdefault("item_with_user_info", [])
            iid = str(item_id)
            for it in items:
                if str(it.get("item_id")) == iid:
                    it["number"] = str(int(it.get("number") or 0) + int(num))
                    return it
            if num > 0:
                it = {"id": str(9000000 + len(items)), "item_id": iid,
                      "number": str(num), "last_recover_time": "0"}
                items.append(it)
                return it
            return None

        def log_note(self, note):
            pass

    fake = _FakeState()
    mod.state = fake
    mod._BATTLE = {"mission_id": 5, "turn": 1, "seed": 111}
    import contextlib
    import io
    try:
        exp = {"user_exp": 120, "free_exp": 0, "gun_exp": 0, "fairy_exp": 0}
        with contextlib.redirect_stdout(io.StringIO()):
            win = handlers._credit_battle_exp(5, exp, [], None, 90, True,
                                              "teamA")
        got = int(fake.d.get("user_info", {}).get("experience") or 0)
        if got != 120:
            raise AssertionError(
                "胜场没有把指挥官经验逐场入账：L1 user_info.experience=%d，"
                "期望 120（客户端单场面板会加响应 user_exp，服务端不入账"
                "多场关卡会差 N 倍）" % got)
        if not isinstance(win, dict) or int(win.get("user") or 0) != 120:
            raise AssertionError(
                "_credit_battle_exp 胜场返回值里没有本次实加的指挥官经验"
                "（期望 {'free':…, 'user':120}，实际 %r）" % (win,))
        with contextlib.redirect_stdout(io.StringIO()):
            dup = handlers._credit_battle_exp(5, exp, [], None, 90, True,
                                              "teamA")
        got2 = int(fake.d.get("user_info", {}).get("experience") or 0)
        if got2 != 120:
            raise AssertionError(
                "同一幂等键重复请求重复入账了指挥官经验：experience=%d，"
                "期望仍为 120" % got2)
        if not isinstance(dup, dict) or int(dup.get("user") or 0) != 0:
            raise AssertionError(
                "重复请求的 user 实加值不为 0（%r）——响应会按计划值下发，"
                "但账本这一层不应再加" % (dup,))
        with contextlib.redirect_stdout(io.StringIO()):
            loss = handlers._credit_battle_exp(5, exp, [], None, 91, False,
                                               "teamB")
        got3 = int(fake.d.get("user_info", {}).get("experience") or 0)
        if got3 != 120:
            raise AssertionError(
                "败场也入账了指挥官经验：experience=%d，期望仍为 120"
                "（客户端败场跳过 set_Exp）" % got3)
        if not isinstance(loss, dict) or int(loss.get("user") or 0) != 0:
            raise AssertionError(
                "败场 user 实加值不为 0（%r）" % (loss,))
    finally:
        mod.state = saved_state
        mod._BATTLE = saved_battle


# ------------------------------------------------------------------ 任务领奖

def t_quest_claim_returns_already():
    src = inspect.getsource(handlers._quest_claim_run)
    if "return made, total, already" not in src:
        raise AssertionError(
            "_quest_claim_run 不再返回三元组 —— 重复领取时客户端拿不到"
            "「已处理」回执，界面会停在「可领取」")


def t_weekly_accumulation_ack():
    for fn in (handlers.index_accomplish_daily_quest,
               handlers.index_accomplish_weekly_quest):
        src = inspect.getsource(fn)
        if "weekly_accumulation" not in src:
            raise AssertionError(
                "%s 没有下发 weekly_accumulation —— 客户端不会调"
                " AddComppleteQuest，任务永远显示可领取" % fn.__name__)


def t_battle_hotfix_removals():
    """1-1/1-2 的三处客户端热修必须保持撤销状态（2026-12-06 第 2 轮 T1/T2/T3）。

    这三处都是「跳过/置空/绕过演出」式修法，用户严令禁止：
      · DeploymentSpotController.get_Show（白天 show 恒 false → 敌人隐身）
      · DeploymentFairySkillPanelController.OnSelectTeam（空实现 → 妖精面板不刷新）
      · DeploymentController.AddAndPlayPerformance（立即执行/绕过队列 → 回合演出错乱）
    判定按**去掉 Lua 注释后的可执行文本**做子串匹配：注释里的「原注册段保留」
    不算执行；若下一轮把 --[[ ]] 打开，匹配就会命中并变红。
    """
    path = os.path.join(ROOT, "tools", "_lua_new", "commonaudio_pcall.lua")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    # 先去块注释，再去行注释（保留字符串；这里的 needle 都在单引号串里，
    # 行注释里不会出现完整 needle，足够可靠且不依赖 Lua 解析器）。
    src = re.sub(r"--\[\[.*?\]\]", "", src, flags=re.S)
    src = re.sub(r"--[^\n]*", "", src)
    for needle in (
        "util.hotfix_ex(CS.DeploymentSpotController, 'get_Show'",
        "util.hotfix_ex(CS.DeploymentFairySkillPanelController, 'OnSelectTeam'",
        "util.hotfix_ex(CS.DeploymentController, 'AddAndPlayPerformance'",
    ):
        if needle in src:
            raise AssertionError("热修应已撤销但仍有可执行的注册调用：%s" % needle)


def t_mission_panel_free_exp_display():
    """战役胜利面板必须显示服务端入账的全局经验（第 5 轮 V6-B）。

    r2_m5 实测：服务端 mission_win_result.free_exp=60 已并入账 item 507，
    但胜利面板 OCR 不到「全局经验」。只读侦测（2026-12-10）：
      · CommonCombatSettlementController.SetFreeExp(0x2c49c10) 是面板自带的
        真实 setter（参数>0 才 SetActive 节点并写文本）；
      · ShowCommonBattleSettlement(0x20b6854) 整段反汇编**没有任何** SetFreeExp
        调用点，CDN Lua 也没有调用 → 原版这条显示链路没接上。
    修法是在面板自己的 SetUserExpNum 之后调用它自己的 SetFreeExp 并把
    GameData.missionResult.freeExp 传进去（真实 setter + 真实数据）。
    这条钉的是：可执行的 Lua 里必须保留该注册与调用。
    """
    path = os.path.join(ROOT, "tools", "_lua_new", "commonaudio_pcall.lua")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    src = re.sub(r"--\[\[.*?\]\]", "", src, flags=re.S)
    src = re.sub(r"--[^\n]*", "", src)
    if "hook(CS.CommonCombatSettlementController, 'SetUserExpNum'" not in src:
        raise AssertionError(
            "胜利面板的 SetUserExpNum 热修不在（全局经验显示链路断开）")
    if "hook(CS.CommonCombatSettlementController, 'CheckMedal'" not in src:
        raise AssertionError(
            "胜利面板的 CheckMedal 补挂点不在（Start/PlayAnim 时机后的"
            "SetFreeExp 兜底缺失）")
    if "xlua.private_accessible(CS.MissionResult)" not in src:
        raise AssertionError(
            "没有对 MissionResult 调 private_accessible —— freeExp 若是私有"
            "字段，Lua 侧会读成 nil/0，面板不会激活")
    if "self:SetFreeExp(" not in src:
        raise AssertionError("SetFreeExp 没有被调用（面板不会显示全局经验）")
    # 既有 logcat 失败事件不得被文件诊断取代（只许加事件，不许改/删既有输出）
    for needle in ("t6b read missionResult fail",
                   "t6b read freeExp fail",
                   "t6b SetFreeExp fail"):
        if needle not in src:
            raise AssertionError(
                "既有 logcat 失败事件被删除：%s（应保留 print 并另加文件诊断）"
                % needle)


def t_battle_team_data_pre_skip_removed():
    """ReadAllyTeamData / ReadEnemyTeamData 的 pre-skip 必须保持整段移除。

    第 4 轮已删掉旧的「判空命中直接 return / pcall 吞异常」热修（它还会把
    非空 enemy_instance_info 误判为空，导致 V1）。此断言独立于 T1/T2/T3
    三处热修，只检查这两个注册调用不存在（注释剥离后再匹配）。
    """
    path = os.path.join(ROOT, "tools", "_lua_new", "commonaudio_pcall.lua")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    src = re.sub(r"--\[\[.*?\]\]", "", src, flags=re.S)
    src = re.sub(r"--[^\n]*", "", src)
    for needle in (
        "util.hotfix_ex(CS.MissionAction, 'ReadAllyTeamData'",
        "util.hotfix_ex(CS.MissionAction, 'ReadEnemyTeamData'",
    ):
        if needle in src:
            raise AssertionError(
                "ReadTeamData pre-skip 应已整段移除，仍有注册：%s" % needle)


def t_battle_t4_settlement_timing():
    """整关结算时机（用户定案 R2/R3 + 2026-12-06 第 4 轮 T4）。

    · startEnemyTurn / endEnemyTurn：不结算合围、不判胜、不挂整关结果；
    · endTurn / teamMove：只落占领/移动数据，不回放整关结果；
    · startTurn：先 _settle_surround、再 _mission_win_check3、最后 attach；
    · battleFinish：只登记 pending_surround（_note_pending_surround），
      不在本回合应用合围。
    """
    en = inspect.getsource(handlers.mission_start_enemy_turn)
    for needle in ("_settle_surround(mid", "_mission_win_check3(mid",
                   "_attach_mission_result("):
        if needle in en:
            raise AssertionError(
                "mission_start_enemy_turn 仍在敌方回合结算/下发整关结果：%s"
                % needle)
    eet = inspect.getsource(handlers.mission_end_enemy_turn)
    if "_attach_mission_result(" in eet:
        raise AssertionError("mission_end_enemy_turn 仍挂整关结果")
    et = inspect.getsource(handlers.mission_end_turn)
    for needle in ("_attach_mission_result(", "_replay_pending_result("):
        if needle in et:
            raise AssertionError("mission_end_turn 仍下发/回放整关结果：%s" % needle)
    tm = inspect.getsource(handlers.mission_team_move)
    for needle in ("_attach_mission_result(", "_replay_pending_result("):
        if needle in tm:
            raise AssertionError("mission_team_move 仍下发/回放整关结果：%s" % needle)
    st = inspect.getsource(handlers.mission_start_turn)
    i_sur = st.find("_settle_surround(mid")
    i_win = st.find("_mission_win_check3(mid")
    i_att = st.find("_attach_mission_result(")
    if not (0 <= i_sur < i_win < i_att):
        raise AssertionError(
            "startTurn 必须先合围再判胜再挂结果（surround=%d win=%d attach=%d）"
            % (i_sur, i_win, i_att))
    bf = inspect.getsource(handlers.mission_battle_finish)
    if "_note_pending_surround(mid)" not in bf:
        raise AssertionError("battleFinish 没有登记 pending surround")
    if "_settle_surround(" in bf:
        raise AssertionError("battleFinish 仍在当回合应用合围（应只登记 pending）")
    if "_battle_finish_should_settle_win(mid, _win3)" not in bf:
        raise AssertionError(
            "battleFinish 未用 _battle_finish_should_settle_win 限制——"
            "有守军 HQ 被合围后清守军会在 battleFinish 提前判胜（R3）")
    ost = inspect.getsource(handlers.mission_start_other_side_turn)
    if "_settle_surround(" in ost:
        raise AssertionError("startOtherSideTurn 仍在结算合围")
    if '"pending_surround": []' not in inspect.getsource(handlers._finish_battle):
        raise AssertionError("_finish_battle 没有复位 pending_surround")


def t_battle_finish_win_spot_waits_start_turn():
    """R3 行为级：有 win_spot 的胜利不得在 battleFinish 当场结算。

    构造 mission 1（win_spot_id=7）/ 无 win_spot 两种任务行，直接调用
    _battle_finish_should_settle_win；前者即使 win3=True 也必须 False，
    后者 True 才允许立即结算。
    """
    fn = handlers._battle_finish_should_settle_win
    mod = sys.modules[fn.__module__]
    saved = mod._mission_row
    try:
        mod._mission_row = lambda mid: {"win_spot_id": "7"}
        if fn(1, True):
            raise AssertionError(
                "有 win_spot 的任务在 battleFinish 当场判胜（应等 startTurn）")
        mod._mission_row = lambda mid: {"win_spot_id": "0"}
        if not fn(1, True):
            raise AssertionError("无 win_spot 的即时胜利被误拦")
        if fn(1, False):
            raise AssertionError("win3=False 时不应结算胜利")
    finally:
        mod._mission_row = saved


def t_t0_observability_contract():
    """T0 可观测性契约：客户端事件集 + 服务端 battle_settle.log 五类事件。

    工作流 T0（2026-12-06）要求客户端热修铺一组只读埋点，事件名固定供判读
    工具与验收员解析；服务端每次进关/占领/合围/判胜/判负写一行
    battle_settle.log。本断言钉住这两条契约的可执行实现，防止后续轮次把
    埋点删掉、改名或只留在注释里（t_battle_hotfix_removals 先例：注释里的
    注册不算数）。

    为什么 battleFinish 的 resp 必须带 no_dedup 且在 hook 内恢复日志开关：
    r7_m11 实机 requests.log 有 10 次 Mission/battleFinish 请求，logcat 里
    `[gf-battle] resp Mission/battleFinish` 0 条。battleFinish 不走
    Request.CreateRequset（gfb_req 不会复位该端点的去重标记），不传
    no_dedup 时第一次之后的响应被永久吞掉；且该响应处理在战斗场景内，
    游戏此时关闭 Unity 日志，必须先恢复日志开关这一行才进得了 logcat。
    """
    lua_path = os.path.join(ROOT, "tools", "_lua_new", "commonaudio_pcall.lua")
    with open(lua_path, encoding="utf-8") as fh:
        src = fh.read()
    src = re.sub(r"--\[\[.*?\]\]", "", src, flags=re.S)
    src = re.sub(r"--[^\n]*", "", src)
    # 客户端事件名（判读工具按这些名字解析）。
    for needle in (
        "gfb_log('endturn_click'",
        "gfb_log('banner_start'",
        "gfb_log('banner_end'",
        "gfb_log('surround_start'",
        "gfb_log('surround_end'",
        "gfb_log('result_open'",
        "gfb_log('clear_action'",
        "gfb_log('spot_show'",
        "gfb_log('fairy_panel'",
        "gfb_log('enemy_move'",
        "gfb_log('req ' .. ep",
        "gfb_log('resp ' .. ep",
    ):
        if needle not in src:
            raise AssertionError(
                "T0 客户端埋点缺失（可执行文本里找不到）：%s" % needle)
    if "gfb_resp('Mission/battleFinish', true)" not in src:
        raise AssertionError(
            "battleFinish 的 resp 埋点没走 no_dedup —— 第一次之后的响应"
            "会被按端点去重永久吞掉（r7：10 次请求 0 条 resp）")
    # battleFinish hook 内必须先恢复日志开关（战斗场景会关 Unity 日志）。
    # 只检查注册点到 gfb_resp 调用之间——否则下一个函数
    # （PlaySquadBattleResult）里的同形恢复代码会被误命中而假绿。
    hook_start = src.find("'RequestBattleFinishHandle'")
    resp_pos = src.find("gfb_resp('Mission/battleFinish'", hook_start) \
        if hook_start >= 0 else -1
    body = src[hook_start:resp_pos] if resp_pos > hook_start else ""
    if "CS.NDebug.PrintLog = true" not in body or \
            "unityLogger.logEnabled = true" not in body:
        raise AssertionError(
            "battleFinish hook 内（打 resp 之前）没有恢复日志开关 —— "
            "战斗场景内的 resp 一行都进不了 logcat")
    # 服务端 battle_settle.log 的五类事件都必须有真实写入点。
    battle_py = os.path.join(ROOT, "server", "handlers_impl", "battle.py")
    settle_py = os.path.join(ROOT, "server", "handlers_impl",
                             "battle_settle.py")
    with open(battle_py, encoding="utf-8") as fh:
        battle_src = fh.read()
    with open(settle_py, encoding="utf-8") as fh:
        settle_src = fh.read()
    for needle, where in (
        ('_battle_settle_log("capture"', battle_src),
        ('_battle_settle_log("surround"', battle_src),
        ('_battle_settle_log("start"', settle_src),
        ('_battle_settle_log("win"', settle_src),
        ('_battle_settle_log("lose"', settle_src),
    ):
        if needle not in where:
            raise AssertionError(
                "battle_settle.log 缺少事件写入点：%s" % needle)
    # 日志格式契约（key=value 可被 tools/battle_evidence.py 解析）。
    if "event=%s mid=%s turn=%s endpoint=%s spots=%s result=%s" not in battle_src:
        raise AssertionError(
            "battle_settle.log 的格式不再是 T0 契约要求的 key=value 行")


def t_surround_clears_garrison_and_wins():
    """合围易手必须清掉该点守军，并与同一次 startTurn 的判胜一致（V5）。

    复测证据（.tmp/evidence/r1_m11_recheck）：mission 11 场景 B 里 157/158
    归我方后，Mission/startTurn 把 159（win_spot，敌方指挥部）合围成
    belong=1，但 boss 守军 enemy_team_id=32 未清零 → `_mission_win_check3`
    的 garrison 分支不判胜；服务端停在「belong=1 + 有守军」的矛盾状态，
    而客户端按 belong 已抹掉敌队图标（blue 26% / red 0%），违反 R3/R4。

    本断言用 3 个点构造「我方 10/11、敌方 12（win_spot 带守军）」：
    合围后要求 12 belong=1 且 enemy_team_id / enemy_instance_id / boss_hp
    / enemy_hp_percent 清零，并在 12 并入 captured_spots 后同回合
    `_mission_win_check3` 返回 True(captureHQ)。
    """
    mod = sys.modules[handlers._settle_surround.__module__]
    settle_mod = sys.modules[handlers._mission_win_check3.__module__]
    # _BATTLE 是 battle 模块持有、经 handlers_impl/__init__ 注入到
    # battle_settle 等模块的**同一个 dict 对象**；必须原地替换内容，
    # 只换引用会让 battle_settle 仍读旧对象（本断言第一版就踩了这个坑）。
    battle_dict = mod._BATTLE
    saved_contents = dict(battle_dict)
    saved_routes = mod._map_spot_routes
    saved_log = mod._battle_settle_log
    saved_row = settle_mod._mission_row
    try:
        rows = [
            {"spot_id": 10, "belong": 1, "team_id": 1},
            {"spot_id": 11, "belong": 1, "team_id": 1},
            {"spot_id": 12, "belong": 2, "enemy_team_id": 99,
             "enemy_instance_id": 99, "boss_hp": 1,
             "enemy_hp_percent": 1.0, "hp_percent": 1.0},
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 1,
            "belong": {10: 1, 11: 1, 12: 2},
            "spot_act_info": rows,
            "captured_spots": [],
        })
        mod._map_spot_routes = lambda mid: {
            10: {11}, 11: {10, 12}, 12: {11}}
        mod._battle_settle_log = lambda *a, **k: None
        settle_mod._mission_row = lambda mid: {"win_spot_id": "12"}
        _enemy_hit, friendly_hit = handlers._settle_surround(
            1, "Mission/startTurn")
        if 12 not in friendly_hit:
            raise AssertionError(
                "合围未命中 win_spot 12：friendly=%r" % (friendly_hit,))
        row = rows[2]
        if int(row.get("belong") or 0) != 1:
            raise AssertionError("合围后 12 未归我方：%r" % row)
        for key in ("enemy_team_id", "enemy_instance_id", "boss_hp"):
            if int(row.get(key) or 0) != 0:
                raise AssertionError(
                    "合围易手后守军字段 %s 未清零：%r" % (key, row))
        if float(row.get("enemy_hp_percent") or 0) != 0.0:
            raise AssertionError(
                "合围易手后 enemy_hp_percent 未清零：%r" % row)
        # 模拟 mission_start_turn：合围点并入 captured_spots 后同回合判胜。
        battle_dict["captured_spots"] = [12]
        ok, reason = handlers._mission_win_check3(1)
        if ok is not True or reason != "captureHQ":
            raise AssertionError(
                "合围拿下 win_spot 后同回合未判胜：ok=%r reason=%r"
                % (ok, reason))
    finally:
        mod._map_spot_routes = saved_routes
        mod._battle_settle_log = saved_log
        settle_mod._mission_row = saved_row
        battle_dict.clear()
        battle_dict.update(saved_contents)


# ------------------------------------------------------------------ A2 敌方路径点占领时序

def _battle_modules_a2():
    """返回 (battle 模块, battle_settle 模块)。"""
    bmod = sys.modules[handlers._battle_spot_act.__module__]
    smod = sys.modules[handlers._mission_win_check3.__module__]
    return bmod, smod


def _enemy_test_row(sid, belong=3, team=0, iid=0, ai=0, para="", **extra):
    row = {
        "spot_id": sid, "team_id": 0, "sangvis_team_id": 0,
        "vehicle_with_user_id": 0, "enemy_team_id": team,
        "enemy_instance_id": iid, "boss_hp": 0,
        "enemy_hp_percent": 1.0 if team else 0.0,
        "enemy_ai": ai, "enemy_ai_para": para,
        "hostage_id": 0, "hostage_hp": 0, "hostage_max_hp": 0,
        "belong": belong, "supply_count": 0, "fix_count": 0,
        "if_random": 0, "ally_instance_ids": [], "squad_instance_ids": [],
        "seed": 1,
    }
    row.update(extra)
    return row


def t_enemy_ai_route_and_team_ai():
    """A2：101/201 路线解析、闭环首跳、`|` 后缀与 5035 真源。"""
    eq(handlers._enemy_ai_route_points("8965,8964|6400000, bad, 0, 8963"),
       [8965, 8964, 8963], "路线解析（201 | 后缀/非法项）")
    route = "8965,8964,8963,8967,8962,8961,8966,8969,8965"
    eq(handlers._enemy_route_successor(route, 8965), 8964,
       "闭环首尾同点应按首次出现取下一跳")
    eq(handlers._enemy_route_successor(route, 8961), 8966,
       "路线中间点下一跳")
    eq(handlers._enemy_route_successor(route, 8969), 8965,
       "路线末段重复点下一跳")
    eq(handlers._enemy_route_successor(route, 99999), 0,
       "current 不在路线中应原地不动")
    eq(handlers._enemy_route_successor("1,2,3", 3), 0,
       "路线末项无下一跳应原地不动")
    eq(handlers._enemy_route_successor("1,1,2", 1), 0,
       "下一项等于自身应原地不动")
    eq(handlers._enemy_route_successor("1,2,1,3,1", 1, 2), 3, "巡逻重访按入边选路")
    eq(handlers._enemy_route_successor("1,2,1,3,1", 1, 3), 2, "闭环重启")
    routes = {1: [2], 2: [3], 3: [4]}
    eq(handlers._route_next_hop(routes, 1, [4], max_steps=2), 0, "超出警戒范围")
    eq(handlers._route_next_hop(routes, 1, [4], max_steps=3), 2, "警戒边界")
    eq(handlers._route_next_hop(routes, 1, [4], blocked=[3], max_steps=3), 0)
    ai, para = handlers._enemy_team_ai(2228)
    eq(ai, 101, "STC 5035 team 2228 ai")
    eq(handlers._enemy_route_successor(para, 8964), 8963,
       "2228 路线当前 8964 下一跳")
    ai2, para2 = handlers._enemy_team_ai(750401)
    eq(ai2, 201, "STC 5035 team 750401 ai")
    eq(handlers._enemy_ai_route_points(para2), [87393, 87394, 87395],
       "201 的 |750000 后缀应剥离")
    eq(handlers._enemy_route_successor(para2, 87393), 87394,
       "201 路线下一跳")


def t_enemy_move_ledger_identity_and_log():
    """A2.1/A2.2：101 同 team 多实例保留 enemy_instance_id、旧点清空、新点
    写入且 belong 不变、落盘/日志、night_enemy from=旧/to=新。"""
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []
    logs = []
    persists = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    try:
        rows = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101,
                            para="10,11,20,12", seed=11),
            _enemy_test_row(11, belong=3, hostage_id=77, hostage_hp=1,
                            hostage_max_hp=1, seed=22, if_random=1),
            _enemy_test_row(12, belong=3, seed=33),
            _enemy_test_row(20, belong=2, team=700, iid=20, ai=101,
                            para="10,11,20,12", seed=44),
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90002, "turn": 1, "spot_id": 0, "seed": 1,
            "belong": {10: 2, 11: 3, 12: 3, 20: 2},
            "spot_act_info": rows, "ally_instances": [],
        })
        patch("_map_spot_routes",
              lambda mid: {10: {11}, 11: {10, 12}, 12: {11, 20},
                           20: {12}})
        patch("_enemy_team_ai",
              lambda tid: (101, "10,11,20,12") if int(tid) == 700 else (0, ""))
        patch("_battle_settle_log",
              lambda *a, **k: logs.append(a))
        patch("_persist_battle", lambda: persists.append(1))
        moves = handlers._enemy_move_turn(90002, "Mission/startEnemyTurn")
        eq(len(moves), 2, "同 team 两实例都应移动")
        by_iid = {int(m["enemy_instance_id"]): m for m in moves}
        eq(by_iid[10]["from_spot_id"], 10, "实例 10 起点")
        eq(by_iid[10]["to_spot_id"], 11, "实例 10 终点")
        eq(by_iid[20]["to_spot_id"], 12, "实例 20 终点")
        for iid in (10, 20):
            m = by_iid[iid]
            eq(m["enemy_team_id"], 700, "move enemy_team_id")
            eq(m["hp_percent"], 1.0, "move hp_percent")
            eq(m["squad_instance_id"], 0, "move squad_instance_id")
            eq(set(m.keys()) >= {
                "enemy_instance_id", "enemy_team_id", "from_spot_id",
                "to_spot_id", "hp_percent", "hostage_id", "hostage_hp",
                "squad_instance_id"}, True, "move 必需键")
        eq(by_iid[10]["hostage_id"], 77, "move 人质随目标点")
        eq(by_iid[10]["hostage_hp"], 1, "move 人质血量随目标点")
        # 旧行：敌方字段清零，行仍在，belong 不变。
        old = rows[0]
        for k in ("enemy_team_id", "enemy_instance_id", "boss_hp",
                  "enemy_ai"):
            eq(int(old.get(k) or 0), 0, "旧行 %s 未清零" % k)
        eq(str(old.get("enemy_ai_para") or ""), "", "旧行 enemy_ai_para 未清零")
        eq(float(old.get("enemy_hp_percent") or 0.0), 0.0,
           "旧行 enemy_hp_percent 未清零")
        eq(old.get("belong"), 2, "旧行 belong 不应变化")
        # 目标行：写入实例字段（继承 iid），不覆盖目标点自身数据/belong。
        tgt = rows[1]
        eq(int(tgt.get("enemy_team_id") or 0), 700, "目标行 enemy_team_id")
        eq(int(tgt.get("enemy_instance_id") or 0), 10, "目标行应保留原 iid")
        eq(int(tgt.get("enemy_ai") or 0), 101, "目标行 enemy_ai")
        eq(tgt.get("enemy_ai_para"), "10,11,20,12", "目标行 enemy_ai_para")
        eq(float(tgt.get("enemy_hp_percent") or 0.0), 1.0,
           "目标行 enemy_hp_percent")
        eq(tgt.get("belong"), 3, "移动时目标 belong 不应变化")
        eq(tgt.get("hostage_id"), 77, "目标点人质字段不能被覆盖")
        eq(tgt.get("hostage_hp"), 1, "目标点人质血量不能被覆盖")
        eq(tgt.get("seed"), 22, "目标点 seed 不能被覆盖")
        eq(tgt.get("if_random"), 1, "目标点 if_random 不能被覆盖")
        eq(int(rows[3].get("enemy_instance_id") or 0), 0,
           "实例 20 旧点应清零")
        eq(int(rows[2].get("enemy_instance_id") or 0), 20,
           "实例 20 写入目标行 12")
        eq(battle_dict.get("enemy_turn_moves"), {
            "10": {"from": 10, "to": 11},
            "20": {"from": 20, "to": 12}}, "enemy_turn_moves 映射")
        eq(persists, [1], "位置变化必须调用 _persist_battle")
        eq(len(logs), 1, "enemy_move 日志行数")
        eq(logs[0][0], "enemy_move", "日志 event")
        eq(logs[0][2], "Mission/startEnemyTurn", "日志 endpoint")
        eq(logs[0][3], [11, 12], "日志 spots 应为移动目标点")
        eq(logs[0][4], "move", "日志 result")
        ne = {int(x["enemy_instance_id"]): x
              for x in handlers._night_enemy_rows(90002)}
        eq(ne[10]["from_spot_id"], 10, "night_enemy 实例 10 from=旧点")
        eq(ne[10]["to_spot_id"], 11, "night_enemy 实例 10 to=新点")
        eq(ne[20]["from_spot_id"], 20, "night_enemy 实例 20 from=旧点")
        eq(ne[20]["to_spot_id"], 12, "night_enemy 实例 20 to=新点")
        eq(ne[10]["enemy_instance_id"], 10, "night_enemy 保留原实例 id")
        # 不再移动时：moves=[]、不写日志/不落盘、night_enemy to=from=当前。
        logs[:] = []
        persists[:] = []
        patch("_enemy_team_ai",
              lambda tid: (101, "99,98") if int(tid) == 700 else (0, ""))
        moves2 = handlers._enemy_move_turn(90002, "Mission/startEnemyTurn")
        eq(moves2, [], "current 不在路线/无合法下一跳应原地不动")
        eq(logs, [], "无移动不记 enemy_move 日志")
        eq(persists, [], "无移动不触发落盘")
        ne2 = {int(x["enemy_instance_id"]): x
               for x in handlers._night_enemy_rows(90002)}
        eq(ne2[10]["from_spot_id"], 11, "不动者 night from=当前")
        eq(ne2[10]["to_spot_id"], 11, "不动者 night to=当前")
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_move_101_blocked_and_collision():
    """A2.2 + 2026-12-19 新规：101/201 禁止与其它敌实例同点（已规划占位），
    但**允许走进我方梯队所在点**触发战斗（旧「禁止进入己方点」口径已被
    用户 2026-12-19/21 定案③取代：任何 AI 不再避开我方梯队点）。"""
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []
    logs = []
    persists = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    try:
        patch("_map_spot_routes",
              lambda mid: {10: {11}, 11: {10, 13}, 13: {11},
                           20: {11}, 30: {11}})
        patch("_battle_settle_log", lambda *a, **k: logs.append(a))
        patch("_persist_battle", lambda: persists.append(1))
        # 1) 两实例同 team 同路线都指向 11：按 iid 升序先到先得，冲突者原地。
        rows = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(11, belong=3),
            _enemy_test_row(13, belong=1, team_id=1),
            _enemy_test_row(20, belong=2, team=701, iid=20, ai=101),
            _enemy_test_row(30, belong=2, team=702, iid=30, ai=101),
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90005, "turn": 1, "seed": 1,
            "belong": {10: 2, 11: 3, 13: 1, 20: 2, 30: 2},
            "spot_act_info": rows, "ally_instances": [],
        })
        route = "10,11,30,20,11"
        patch("_enemy_team_ai",
              lambda tid: (101, route) if int(tid) in (700, 701, 702)
              else (0, ""))
        moves = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in moves], [(10, 10, 11)],
           "两实例争同点应只一个移动且按 iid 升序")
        eq(int(rows[0].get("enemy_instance_id") or 0), 0, "先到者旧点清零")
        eq(int(rows[1].get("enemy_instance_id") or 0), 10, "11 被实例 10 占据")
        eq(int(rows[3].get("enemy_instance_id") or 0), 20, "冲突实例应原地")
        eq(int(rows[4].get("enemy_instance_id") or 0), 30, "实例 30 原地")
        # 2) 新规③（2026-12-19/21 用户定案）：下一跳是我方梯队所在点 →
        #    允许走进去（客户端 CheckBattle 检测同点敌我并存后切战斗）。
        #    目标行保留 team_id 等己方字段并写入 enemy_*，源行敌方字段清零；
        #    旧「禁止移动到有己方单位的点位」断言已按新规改写。
        logs[:] = []
        persists[:] = []
        rows2 = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(13, belong=1, team_id=1),
        ]
        battle_dict["belong"] = {10: 2, 13: 1}
        battle_dict["spot_act_info"] = rows2
        patch("_map_spot_routes",
              lambda mid: {10: {11, 13}, 11: {10, 13}, 13: {10, 11}})
        patch("_enemy_team_ai", lambda tid: (101, "10,13"))
        moves2 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in moves2], [(10, 10, 13)],
           "101 下一跳为我方梯队点时应走进去触发交战")
        eq(int(rows2[0].get("enemy_instance_id") or 0), 0, "源行敌方字段清零")
        eq(int(rows2[1].get("enemy_team_id") or 0), 700, "目标行写入敌方队")
        eq(int(rows2[1].get("enemy_instance_id") or 0), 10, "目标行写入原 iid")
        eq(int(rows2[1].get("team_id") or 0), 1,
           "目标行保留己方 team_id（同点敌我并存触发战斗）")
        eq(rows2[1].get("belong"), 1, "移动不改目标点 belong")
        eq(len(logs), 1, "碰撞移动仍记 enemy_move 日志")
        eq(logs[0][3], [13], "碰撞移动日志 spots=目标点")
        eq(persists, [1], "碰撞移动仍落盘")
        # 3) 101/201 口径（2026-12-21 复核修正）：每回合只走一格——路线下一项
        #    与当前邻接时直接走；不邻接时沿 5002 无向邻接向它走第一跳；无路原地。
        #    下一项不在本图（越界）则原地不动（不跳过继续找）。
        rows3 = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(15, belong=3),
        ]
        battle_dict["belong"] = {10: 2, 15: 3}
        battle_dict["spot_act_info"] = rows3
        patch("_map_spot_routes",
              lambda mid: {10: {11}, 11: {15}, 15: {11}})
        patch("_enemy_team_ai", lambda tid: (101, "10,15"))
        moves3 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves3],
           [(10, 11)], "101 下一项 15 非邻接 → 沿 5002 走第一跳 11（一格）")
        rows3b = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(15, belong=3),
        ]
        battle_dict["belong"] = {10: 2, 15: 3}
        battle_dict["spot_act_info"] = rows3b
        patch("_map_spot_routes", lambda mid: {10: set(), 15: set()})
        moves3b = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq(moves3b, [], "101 下一项非邻接且 5002 无路 → 原地不动")
        rows4 = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        ]
        battle_dict["belong"] = {10: 2}
        battle_dict["spot_act_info"] = rows4
        patch("_enemy_team_ai", lambda tid: (101, "10,99"))
        moves4 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq(moves4, [], "101 下一项不在本图应原地不动")
        eq(int(rows4[0].get("enemy_instance_id") or 0), 10, "越界不移动")
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_move_103_bfs_and_occupancy():
    """A2.2 + 2026-12-19 新规：103 沿无向邻接 BFS 最近非 2 点、走第一跳；
    只不穿其它敌实例占位（旧「不穿己方占位」口径已废——新规③起 103 可
    走进/穿过我方梯队点并在那里触发交战）；多实例确定性不同点、无路原地。"""
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    def run_case(rows, routes, belong, ai_map, mid=90010):
        battle_dict.clear()
        battle_dict.update({
            "mission_id": mid, "turn": 1, "seed": 1,
            "belong": dict(belong), "spot_act_info": rows,
            "ally_instances": [],
        })
        patch("_map_spot_routes", lambda m: routes)
        patch("_enemy_team_ai",
              lambda tid: tuple(ai_map.get(int(tid), (0, ""))))
        patch("_battle_settle_log", lambda *a, **k: None)
        patch("_persist_battle", lambda: None)
        return handlers._enemy_move_turn(mid, "Mission/startEnemyTurn")

    try:
        # a) 最近非2点在距离2，第一跳是 belong=2 的中间点 2（BFS 首跳）。
        rows = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=2),
            _enemy_test_row(3, belong=3),
            _enemy_test_row(4, belong=3),
        ]
        moves = run_case(rows,
                         {1: {2}, 2: {1, 3, 4}, 3: {2}, 4: {2}},
                         {1: 2, 2: 2, 3: 3, 4: 3}, {800: (103, "")})
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves],
           [(1, 2)], "103 应走 BFS 第一跳 2")
        eq(int(rows[1].get("enemy_instance_id") or 0), 1, "实例落到第一跳")
        eq(rows[1].get("belong"), 2, "移动不改 belong")
        # b) 新规③（2026-12-19/21）：中间点 2 有己方单位不再阻断（blocked
        #    只算其它敌实例）→ 103 走第一跳 2（1 格，不一步两格），与己方
        #    同点触发交战；目标行保留 team_id 并写入 enemy_*。旧「不应穿过
        #    己方占位」断言已按新规改写。
        rows_b = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=2, team_id=1),
            _enemy_test_row(3, belong=3),
            _enemy_test_row(4, belong=3),
        ]
        moves_b = run_case(rows_b,
                           {1: {2}, 2: {1, 3, 4}, 3: {2}, 4: {2}},
                           {1: 2, 2: 2, 3: 3, 4: 3}, {800: (103, "")})
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in moves_b], [(1, 1, 2)],
           "103 应可走进有我方单位的点位（一步，触发交战）")
        eq(int(rows_b[0].get("enemy_instance_id") or 0), 0, "源行敌方字段清零")
        eq(int(rows_b[1].get("enemy_instance_id") or 0), 1, "实例落到第一跳 2")
        eq(int(rows_b[1].get("team_id") or 0), 1, "目标行保留己方 team_id")
        eq(int(rows_b[1].get("enemy_team_id") or 0), 800, "目标行写入敌方队")
        eq(rows_b[1].get("belong"), 2, "移动不改 belong")
        # c) 最近目标路径被其它敌方占位 → 绕到另一条可达路 (5→6)，走 5。
        rows_c = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=2, team=801, iid=2, ai=102),
            _enemy_test_row(3, belong=3),
            _enemy_test_row(5, belong=2),
            _enemy_test_row(6, belong=3),
        ]
        moves_c = run_case(
            rows_c,
            {1: {2, 5}, 2: {1, 3}, 3: {2}, 5: {1, 6}, 6: {5}},
            {1: 2, 2: 2, 3: 3, 5: 2, 6: 3},
            {800: (103, ""), 801: (102, "3")})
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves_c],
           [(1, 5)], "103 应避开敌方占位 2 绕行 5")
        eq(int(rows_c[1].get("enemy_instance_id") or 0), 2, "敌方占位保持")
        # d) 两 103 实例争同一最近目标：按 iid 升序先到 3，后到改找 4。
        rows_d = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=2, team=800, iid=2, ai=103),
            _enemy_test_row(3, belong=3),
            _enemy_test_row(4, belong=3),
        ]
        moves_d = run_case(
            rows_d,
            {1: {3}, 2: {3, 4}, 3: {1, 2}, 4: {2}},
            {1: 2, 2: 2, 3: 3, 4: 3}, {800: (103, "")})
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves_d],
           [(1, 3), (2, 4)], "两 103 实例应占不同点且确定性")
        eq(int(rows_d[2].get("enemy_instance_id") or 0), 1, "3 归实例 1")
        eq(int(rows_d[3].get("enemy_instance_id") or 0), 2, "4 归实例 2")
        # e) 反向边也按 5002 邻接处理（2→1 / 3→2 使 1-2-3 连通）。
        rows_e = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=2),
            _enemy_test_row(3, belong=3),
        ]
        moves_e = run_case(
            rows_e,
            {1: set(), 2: {1}, 3: {2}},
            {1: 2, 2: 2, 3: 3}, {800: (103, "")})
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves_e],
           [(1, 2)], "103 反向邻接边应可通行")
        # f) 孤立点/无路 → 原地不动。
        rows_f = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=3),
        ]
        moves_f = run_case(
            rows_f, {1: set(), 2: set()}, {1: 2, 2: 3}, {800: (103, "")})
        eq(moves_f, [], "无路应原地不动")
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_turn_endpoints_ledger_timing():
    """A2.2/A2.3：startEnemyTurn 移动+下发 enemy_move 不改 belong；
    endEnemyTurn 才把敌方守军点 belong→2 并下发 change_belong/night_spots；
    重复调用幂等；不结算合围/不挂整关结果；日志 event 契约。"""
    bmod, smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []
    logs = []
    persists = []

    def patch(mod, name, value):
        saved_attrs.append((mod, name, getattr(mod, name)))
        setattr(mod, name, value)

    try:
        rows = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(11, belong=3, hostage_id=5, hostage_hp=1),
            _enemy_test_row(20, belong=2, team=701, iid=20, ai=0),
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90002, "turn": 1, "spot_id": 0, "seed": 1,
            "belong": {10: 2, 11: 3, 20: 2},
            "spot_act_info": rows, "ally_instances": [], "team_spots": {},
        })
        ai_map = {700: (101, "10,11,99"), 701: (0, "")}
        patch(bmod, "_map_spot_routes",
              lambda mid: {10: {11}, 11: {10, 20}, 20: {11}})
        # 2026-12-21 fixture 适配：90002 真实 5016.enemy_ai_type=-1（新规归一
        # 为 2=随机，ai=0 的 team 701 会移动），且 101 开放路线到末项会折返；
        # 这里显式 patch 关卡默认为 1（待机）并把 team 700 路线尾项写成图外
        # 点 99（不可跳过 → 原地），保持本用例「第二次 startEnemyTurn 无移动」
        # 的原意图。
        patch(bmod, "_mission_enemy_ai_type", lambda mid: 1)
        patch(bmod, "_enemy_team_ai",
              lambda tid: ai_map.get(int(tid), (0, "")))
        patch(bmod, "_battle_settle_log",
              lambda *a, **k: logs.append(a))
        patch(bmod, "_persist_battle", lambda: persists.append(1))
        snapshots = []
        patch(bmod, "_save_battle_state", lambda: snapshots.append(battle_dict["turn"]))
        patch(bmod, "_mission_special_type", lambda mid: 0)
        patch(bmod, "_refresh_type5_score", lambda mid=None: 0)
        patch(bmod, "_SUMMON_ENABLED", False)
        patch(smod, "_refresh_type5_score", lambda mid=None: 0)
        patch(smod, "_persist_battle", lambda: persists.append(1))
        patch(smod, "_mission_win_check3", lambda mid: (None, "test"))
        patch(smod, "_mission_result", lambda mid: None)
        resp = handlers.mission_start_enemy_turn("u1", {})
        eq(resp.get("change_belong2"), [], "startEnemyTurn change_belong2 为空")
        eq(len(resp.get("enemy_move") or []), 1, "enemy_move 只列真正换点")
        em = resp["enemy_move"][0]
        eq(em["enemy_instance_id"], 10, "enemy_move iid")
        eq(em["enemy_team_id"], 700, "enemy_move team")
        eq(em["from_spot_id"], 10, "enemy_move from")
        eq(em["to_spot_id"], 11, "enemy_move to")
        eq(em["hp_percent"], 1.0, "enemy_move hp_percent")
        eq(em["hostage_id"], 5, "enemy_move hostage_id")
        eq(em["hostage_hp"], 1, "enemy_move hostage_hp")
        eq(em["squad_instance_id"], 0, "enemy_move squad_instance_id")
        eq(int(rows[1].get("enemy_instance_id") or 0), 10,
           "startEnemyTurn 后 spot_act_info 已是新位置")
        eq(rows[1].get("belong"), 3, "startEnemyTurn 时目标 belong 仍不变")
        eq(battle_dict["belong"].get(11), 3, "startEnemyTurn 不改运行时 belong")
        ein = resp.get("enemy_instance_info") or {}
        eq(sorted(ein.keys()), ["10", "20"], "enemy_instance_info 键=实例 id")
        eq(ein["10"]["spot_id"], 11, "enemy_instance_info 新位置")
        eq(ein["10"]["enemy_instance_id"], 10, "enemy_instance_info 保留 iid")
        eq(ein["20"]["spot_id"], 20, "不动的实例位置不变")
        ne = {int(x["enemy_instance_id"]): x
              for x in (resp.get("night_enemy") or [])}
        eq((ne[10]["from_spot_id"], ne[10]["to_spot_id"]), (10, 11),
           "night_enemy 移动实例 from=旧/to=新")
        eq((ne[20]["from_spot_id"], ne[20]["to_spot_id"]), (20, 20),
           "night_enemy 不动实例 to=from")
        eq(len(logs), 1, "startEnemyTurn 一条 enemy_move 日志")
        eq(logs[0][:5], ("enemy_move", 90002, "Mission/startEnemyTurn",
                         [11], "move"), "enemy_move 日志内容")
        eq(persists, [1], "startEnemyTurn 位置变化落盘")
        # endEnemyTurn：只有非2敌方点 11 进 change_belong，20 已是2不重复。
        logs[:] = []
        persists[:] = []
        eet = handlers.mission_end_enemy_turn("u1", {})
        eq(eet.get("change_belong"), {"11": 2},
           "endEnemyTurn 只列非2→2点位（字符串键→2）")
        eq(rows[1].get("belong"), 2, "endEnemyTurn 后行 belong=2")
        eq(battle_dict["belong"].get(11), 2, "_battle_belong 同步 11→2")
        eq(rows[2].get("belong"), 2, "原本 belong=2 的敌点保持 2")
        eq("mission_win_result" in eet, False, "endEnemyTurn 不挂胜利结果")
        eq("mission_lose_result" in eet, False, "endEnemyTurn 不挂失败结果")
        eq(logs[0][:5], ("enemy_capture", 90002, "Mission/endEnemyTurn",
                         [11], "capture"), "enemy_capture 日志内容")
        eq(len(persists), 1, "endEnemyTurn 归属结算落盘")
        # 重复调用幂等：不再列出 11。
        logs[:] = []
        eet2 = handlers.mission_end_enemy_turn("u1", {})
        eq(eet2.get("change_belong"), {}, "重复 endEnemyTurn 不再列出变化点")
        eq(logs[0][:5], ("enemy_capture", 90002, "Mission/endEnemyTurn",
                         [], "capture"), "重复 endEnemyTurn 日志 spots=[]")
        # endEnemyTurn 并未推进回合，重发必须回放原包，不能把守军再移动一次。
        logs[:] = []
        persists[:] = []
        snapshots[:] = []
        eq(handlers.mission_start_enemy_turn("u1", {}), resp, "同轮重发回放首次响应")
        eq((battle_dict["turn"], rows[1]["enemy_instance_id"], rows[1]["belong"]), (1, 10, 2))
        eq((logs, persists, snapshots), ([], [], []), "同轮不再执行移动或持久化")
        # startTurn 后才是新一轮。无人可动，night to=from=当前位置。
        handlers.mission_start_turn("u1", {})
        eq(battle_dict["turn"], 2)
        logs[:] = []
        persists[:] = []
        snapshots[:] = []
        resp2 = handlers.mission_start_enemy_turn("u1", {})
        eq(resp2.get("enemy_move"), [], "无移动时 enemy_move 为 []")
        ne2 = {int(x["enemy_instance_id"]): x
               for x in (resp2.get("night_enemy") or [])}
        eq((ne2[10]["from_spot_id"], ne2[10]["to_spot_id"]), (11, 11),
           "无移动回合 night_enemy 应为 to=from=当前点")
        eq(logs, [], "无移动不记 enemy_move")
        eq(persists, [], "静止轮不提交位置变化")
        eq(snapshots, [2], "静止轮只保存一次阶段快照")
        eq(handlers.mission_start_enemy_turn("u1", {}), resp2, "静止轮重发也回放缓存")
        eq(snapshots, [2], "静止轮重发不重新保存")
        # 端点源码时序契约：endEnemyTurn 不结算合围/判胜/挂结果；
        # startTurn 仍只在 startTurn 结算合围、不重复占领。
        eet_src = inspect.getsource(handlers.mission_end_enemy_turn)
        for needle in ("_settle_surround(", "_mission_win_check3(",
                       "_attach_mission_result(", "_replay_pending_result("):
            if needle in eet_src:
                raise AssertionError("endEnemyTurn 不应调用 %s" % needle)
        st_src = inspect.getsource(handlers.mission_start_turn)
        if "_settle_surround(mid" not in st_src:
            raise AssertionError("startTurn 丢失合围结算")
        if "_settle_spot_capture(" in st_src:
            raise AssertionError("startTurn 不应重复结算占领")
        ms_src = inspect.getsource(handlers.mission_start)
        i_clear = ms_src.find('_BATTLE["spot_act_info"] = []')
        i_enemy = ms_src.find("rows += _enemy_spot_rows(mid)")
        if not (0 <= i_clear < i_enemy):
            raise AssertionError(
                "mission_start 必须先清空运行时账本再走静态敌行初始化")
        # 夜战 endEnemyTurn：下发全量 night_spots（belong 字符串）。
        nrows = [
            _enemy_test_row(30, belong=3, team=700, iid=30, ai=0),
            _enemy_test_row(31, belong=3),
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90003, "turn": 2, "spot_id": 0, "seed": 7,
            "belong": {30: 3, 31: 3}, "spot_act_info": nrows,
            "ally_instances": [],
        })
        patch(bmod, "_mission_special_type", lambda mid: 1)
        patch(bmod, "_map_spots",
              lambda mid: [[30, 2, 3, "", 700, 0], [31, 3, 3, "", 0, 0]])
        patch(bmod, "_map_spot_extras", lambda mid: {})
        patch(bmod, "_spot_hostage_fields",
              lambda mid, sid: {"hostage_id": 0, "hostage_hp": 0,
                                "hostage_max_hp": 0})
        logs[:] = []
        neet = handlers.mission_end_enemy_turn("u1", {})
        ns = neet.get("night_spots") or []
        eq(all(isinstance(x.get("belong"), str) for x in ns), True,
           "夜战 night_spots belong 必须是字符串")
        nsmap = {int(x["spot_id"]): x.get("belong") for x in ns}
        eq(nsmap.get(30), "2", "夜战 endEnemyTurn 后敌点 belong='2'")
        eq(nsmap.get(31), "3", "夜战未占领点保持原归属字符串")
        eq("change_belong" in neet, False,
           "夜战 endEnemyTurn 不下发 change_belong（走 night_spots）")
        eq(logs[0][:5], ("enemy_capture", 90003, "Mission/endEnemyTurn",
                         [30], "capture"), "夜战 enemy_capture 日志")
    finally:
        for mod, name, val in reversed(saved_attrs):
            setattr(mod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


# ------------------------------------------- 2026-12-19/21 敌方 AI 与敌方路径点占领

def _enemy_move_case(rows, routes, belong, mid=90021, team_ai=None,
                     mission_ai=None, if_stay=None, choice_pick=None,
                     map_spots=None, map_spot_extras=None):
    """2026-12-21 敌方移动断言夹具：只用内存 `_BATTLE` + patch，不写盘/写日志。

    返回 (moves, logs, persists, chooser)。team_ai/mission_ai/if_stay 为
    None 时不 patch（走真实 STC 表 / 真实 `_enemy_team_ai` 等）；choice_pick
    决定 `random.choice` 的返回值（默认取候选表第一个）。rows 原地改，
    返回后可继续断言行字段。
    """
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []
    logs = []
    persists = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    class _Choice:
        def __init__(self):
            self.calls = []

        def choice(self, seq):
            seq = list(seq)
            self.calls.append(seq)
            if choice_pick is not None:
                return choice_pick(seq)
            return seq[0]

    chooser = _Choice()
    try:
        battle_dict.clear()
        battle_dict.update({
            "mission_id": mid, "turn": 1, "seed": 1,
            "belong": dict(belong), "spot_act_info": rows,
            "ally_instances": [],
        })
        patch("_map_spot_routes", lambda m: routes)
        if team_ai is not None:
            patch("_enemy_team_ai", lambda tid: tuple(
                team_ai.get(int(tid), (0, ""))))
        if if_stay is not None:
            patch("_enemy_team_if_stay",
                  lambda tid: int(if_stay.get(int(tid), 0)))
        if mission_ai is not None:
            patch("_mission_enemy_ai_type", lambda m: int(mission_ai))
        if map_spots is not None:
            patch("_map_spots", lambda m: map_spots)
        if map_spot_extras is not None:
            patch("_map_spot_extras", lambda m: map_spot_extras)
        patch("_battle_settle_log", lambda *a, **k: logs.append(a))
        patch("_persist_battle", lambda: persists.append(1))
        patch("random", chooser)
        moves = handlers._enemy_move_turn(mid, "Mission/startEnemyTurn")
        return moves, logs, persists, chooser
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_ai_priority_three_tiers():
    """2026-12-19/21 定案①：有效 AI 三级优先 + 真实 5016/5035 列。

    ① 敌队 ai!=0 → 敌队 ai/ai_content（-1 归一 2；if_stay/关卡默认不参与）；
    ② ai==0 且 if_stay==1 → 999 驻守（即使关卡默认 4/3/-1）；
    ③ ai==0 且 if_stay==0 → 5016.enemy_ai_type：
       mission 5(1-1)=1 待机、8(1-4)=4 随机、11(紧急1-1)=3 进攻、
       15(2-1)=3 进攻、90001(1-1N)=-1 → 归一为 2 随机。
    行上 enemy_ai 是静态显示值，不参与有效 AI 判定；缺省/未知 → 0 不动。
    """
    bmod, _smod = _battle_modules_a2()
    for mid, want in ((5, 1), (8, 4), (11, 3), (15, 3), (90001, -1)):
        eq(bmod._mission_enemy_ai_type(mid), want,
           "mission %s 5016.enemy_ai_type" % mid)
    eq(bmod._mission_enemy_ai_type(999999), 0, "5016 缺行 → 0")
    eq(bmod._enemy_team_if_stay(551), 0, "team 551 if_stay")
    eq(bmod._enemy_team_if_stay(82), 1, "team 82 if_stay=1")
    eq(bmod._enemy_team_if_stay(2199), 1, "team 2199(ai=101) if_stay=1")
    eq(bmod._enemy_team_if_stay(999999), 0, "5035 缺队 → if_stay 0")
    # 列 14 兜底：_mission_index 缺列时仍读到真实 enemy_ai_type
    saved = bmod._mission_index
    try:
        bmod._mission_index = lambda: {}
        eq(bmod._mission_enemy_ai_type(8), 4, "_mission_index 缺列回退列 14")
    finally:
        bmod._mission_index = saved
    # ① 敌队 ai!=0 优先
    eq(bmod._effective_enemy_ai(5, 2228),
       (101, "8965,8964,8963,8967,8962,8961,8966,8969,8965"),
       "team 2228 ai=101 优先于 mission 5 默认 1")
    eq(bmod._effective_enemy_ai(8, 750401),
       (201, "87393,87394,87395|750000"),
       "team 750401 ai=201 优先于 mission 8 默认 4")
    eq(bmod._effective_enemy_ai(8, 2199)[0], 101,
       "ai!=0 且 if_stay=1 → 敌队 ai 优先（不是 999）")
    eq(bmod._effective_enemy_ai(8, 2209), (4, ""),
       "ai=4 且 if_stay=1 → 敌队 ai=4 优先")
    # ② ai==0 && if_stay==1 → 999
    for mid in (8, 11, 15, 90001):
        eq(bmod._effective_enemy_ai(mid, 82), (999, ""),
           "ai=0&if_stay=1 → 驻守 999（mission %s）" % mid)
    # ③ ai==0 && if_stay==0 → 5016 默认；-1 归一 2
    eq(bmod._effective_enemy_ai(5, 551), (1, ""), "mission 5 默认 1 待机")
    eq(bmod._effective_enemy_ai(8, 551), (4, ""), "mission 8 默认 4 随机")
    eq(bmod._effective_enemy_ai(11, 29), (3, ""), "mission 11 默认 3 进攻")
    eq(bmod._effective_enemy_ai(15, 51), (3, ""), "mission 15 默认 3 进攻")
    eq(bmod._effective_enemy_ai(90001, 551), (2, ""),
       "mission 90001 默认 -1 → 归一 2 随机")
    eq(bmod._effective_enemy_ai(90001, 553), (2, ""), "90001 team 553 → 2")
    # 行上静态 enemy_ai 不参与决策
    row = _enemy_test_row(1, team=551, iid=1, ai=101, para="1,2")
    eq(bmod._effective_enemy_ai(90001, 551, row), (2, ""),
       "行上 enemy_ai 静态值不覆盖三级优先")
    # 未知/缺省 → 不动(0)
    eq(bmod._effective_enemy_ai(999999, 999999), (0, ""),
       "缺 5016/5035 行 → 0 不动")
    # ② 落地到移动：ai=0 & if_stay=1 → 驻守 999，即使关卡默认 4 随机也不动
    rows_if = [
        _enemy_test_row(1, belong=2, team=900, iid=1, ai=0),
        _enemy_test_row(2, belong=3),
    ]
    moves_if, logs_if, persists_if, ch_if = _enemy_move_case(
        rows_if, {1: {2}, 2: {1}}, {1: 2, 2: 3}, mid=90021,
        team_ai={900: (0, "")}, if_stay={900: 1}, mission_ai=4)
    eq(moves_if, [], "ai=0&if_stay=1 驻守 999：关卡默认 4 也不动")
    eq(ch_if.calls, [], "驻守不调用 random.choice")
    eq(logs_if, [], "驻守不记 enemy_move 日志")
    eq(persists_if, [], "驻守不落盘")
    # ③ 落地到移动：mission 5 真实默认 1（待机）→ ai=0/if_stay=0 队不动
    rows_stay = [
        _enemy_test_row(1, belong=2, team=900, iid=1, ai=0),
        _enemy_test_row(2, belong=3),
    ]
    moves_stay, _ls, _ps, _cs = _enemy_move_case(
        rows_stay, {1: {2}, 2: {1}}, {1: 2, 2: 3}, mid=5,
        team_ai={900: (0, "")}, if_stay={900: 0})
    eq(moves_stay, [], "mission 5 真实默认 1 待机：ai=0 队不动")
    # 真实移动落地：mission 8 默认 4 + 真实 team 12(ai=0/if_stay=0) 走一格
    rows = [
        _enemy_test_row(1, belong=2, team=12, iid=1, ai=0),
        _enemy_test_row(2, belong=3),
    ]
    moves, _logs, _persists, chooser = _enemy_move_case(
        rows, {1: {2}, 2: {1}}, {1: 2, 2: 3}, mid=8)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves],
       [(1, 2)], "mission 8 默认 4：team 12 随机走一格")
    eq(chooser.calls, [[2]], "候选仅邻接点 2")
    # mission 11 默认 3：真实 team 29(ai=0/if_stay=0) 向我方指挥部 151 走一步
    moves11, _l11, _p11, _c11 = _enemy_move_case(
        [_enemy_test_row(153, belong=2, team=29, iid=153, ai=0)],
        {153: {152, 158}, 152: {151, 153}, 151: {152}, 158: {153, 159},
         159: {158}},
        {153: 2, 152: 3, 151: 1, 158: 3, 159: 2},
        mid=11,
        map_spots=[[151, 1, 1, "152,154", 0, 0],
                   [152, 3, 2, "151,155,153", 0, 0],
                   [153, 2, 2, "152,158", 29, 0],
                   [158, 3, 2, "153,159", 0, 0],
                   [159, 2, 1, "157,158", 32, 0]])
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves11],
       [(153, 152)], "mission 11 默认 3：向 type==1&belong==1 的 151 走一步")


def t_enemy_ai_random_step_and_collision():
    """定案②③ + ①：随机 AI（2/4，-1 归一为 2）每回合只走一格。

    候选 = 邻接点 ∩ 本图点位 − 其它敌实例当前占点；绝不一步两格；可选中
    我方梯队所在点（move to=我方点、目标行保留 team_id 并写入 enemy_*，
    客户端 CheckBattle 检测同点敌我并存 → 触发战斗）。
    """
    # 1) 一回合只走一格、目标是邻接点之一（真实 mission 8 默认 4 + team 12）
    rows = [
        _enemy_test_row(1, belong=2, team=12, iid=1, ai=0),
        _enemy_test_row(2, belong=3),
        _enemy_test_row(3, belong=3),
        _enemy_test_row(4, belong=3),
    ]
    routes = {1: {2}, 2: {1, 3}, 3: {2, 4}, 4: {3}}
    moves, logs, persists, chooser = _enemy_move_case(
        rows, routes, {1: 2, 2: 3, 3: 3, 4: 3}, mid=8)
    eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
        for m in moves], [(1, 1, 2)], "随机 AI 只走一格且落邻接点")
    eq(chooser.calls, [[2]], "候选表只含当前点邻接点")
    eq(moves[0]["to_spot_id"] in routes[1], True, "to 必须是邻接点之一")
    eq(int(rows[1].get("enemy_ai") or 0), 0,
       "目标行 enemy_ai 仍是 5035 原始值 0（不写有效 AI 4）")
    eq(str(rows[1].get("enemy_ai_para") or ""), "", "目标行 ai_para 原始空")
    eq(set(moves[0].keys()) >= {
        "enemy_instance_id", "squad_instance_id", "from_spot_id",
        "to_spot_id", "hp_percent", "hostage_id", "hostage_hp"}, True,
       "enemy_move 7 键")
    eq(len(logs), 1, "随机移动记 enemy_move 日志")
    eq(persists, [1], "随机移动落盘")
    # 2) 其它敌实例占点不在候选中（2 被占 → 只能去 3）
    rows2 = [
        _enemy_test_row(1, belong=2, team=12, iid=1, ai=0),
        _enemy_test_row(2, belong=2, team=700, iid=2, ai=1),
        _enemy_test_row(3, belong=3),
    ]
    moves2, _l2, _p2, ch2 = _enemy_move_case(
        rows2, {1: {2, 3}, 2: {1}, 3: {1}}, {1: 2, 2: 2, 3: 3}, mid=8,
        team_ai={12: (0, ""), 700: (1, "")}, if_stay={12: 0, 700: 0})
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves2],
       [(1, 3)], "随机 AI 不选其它敌实例占点")
    eq(ch2.calls, [[3]], "候选排除其它敌实例占点 2")
    # 3) 邻接全被其它敌占 → 原地不动（不跳过）
    rows3 = [
        _enemy_test_row(1, belong=2, team=12, iid=1, ai=0),
        _enemy_test_row(2, belong=2, team=700, iid=2, ai=1),
        _enemy_test_row(3, belong=2, team=700, iid=3, ai=1),
    ]
    moves3, logs3, persists3, ch3 = _enemy_move_case(
        rows3, {1: {2, 3}, 2: {1}, 3: {1}}, {1: 2, 2: 2, 3: 2}, mid=8,
        team_ai={12: (0, ""), 700: (1, "")}, if_stay={12: 0, 700: 0})
    eq(moves3, [], "邻接点全被其它敌占 → 原地不动")
    eq(ch3.calls, [], "无候选不调用 random.choice")
    eq(logs3, [], "无移动不记日志")
    eq(persists3, [], "无移动不落盘")
    # 4) 可以选我方梯队所在点：目标行保留 team_id 并写入 enemy_*，触发交战
    rows4 = [
        _enemy_test_row(1, belong=2, team=12, iid=1, ai=0),
        _enemy_test_row(2, belong=1, team_id=5),
        _enemy_test_row(3, belong=3),
    ]
    moves4, _l4, _p4, ch4 = _enemy_move_case(
        rows4, {1: {2, 3}, 2: {1}, 3: {1}}, {1: 2, 2: 1, 3: 3}, mid=8,
        choice_pick=lambda seq: 2 if 2 in seq else seq[0])
    eq(ch4.calls, [[2, 3]], "我方梯队点 2 仍在随机候选内")
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4],
       [(1, 2)], "随机 AI 可选中我方梯队所在点")
    eq(int(rows4[0].get("enemy_instance_id") or 0), 0, "源行敌方字段清零")
    eq(int(rows4[1].get("team_id") or 0), 5, "目标行保留己方 team_id")
    eq(int(rows4[1].get("enemy_team_id") or 0), 12, "目标行写入敌方队")
    eq(int(rows4[1].get("enemy_instance_id") or 0), 1, "目标行写入原 iid")
    eq(rows4[1].get("belong"), 1, "目标点 belong 不变（碰撞不立即占领）")
    # 5) mission 90001 真实默认 -1 → 归一 2 随机（真实 team 551）
    rows5 = [
        _enemy_test_row(1, belong=2, team=551, iid=1, ai=0),
        _enemy_test_row(2, belong=3),
    ]
    moves5, _l5, _p5, _ch5 = _enemy_move_case(
        rows5, {1: {2}, 2: {1}}, {1: 2, 2: 3}, mid=90001)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves5],
       [(1, 2)], "90001 默认 -1 → 随机走一格")


HQ_MAP_SPOTS = [
    [1, 2, 2, "2,3", 0, 0],     # 敌方起点
    [2, 3, 2, "1,4", 0, 0],
    [3, 3, 2, "1,4", 0, 0],
    [4, 1, 1, "2,3", 0, 0],     # 我方指挥部（type==1 & belong==1）
    [5, 2, 1, "", 0, 0],        # 敌方指挥部（type==1 但 belong!=1）
    [6, 1, 3, "", 0, 0],        # 机场（type!=1）
]
HQ_ROUTES = {1: {2, 3}, 2: {1, 4}, 3: {1, 4}, 4: {2, 3},
             5: set(), 6: set()}


def t_enemy_ai_attack_hq():
    """定案⑤：3 进攻 = 沿最短可行路径向「我方指挥部」（type==1 且当前
    belong==1）走一步；多条等长路取确定性一跳；其它敌占点可绕；非我方
    指挥部的 type1 点（belong!=1）/ 非 type1 点不是目标；真实 mission 11/15
    默认 3 的敌队向 151/202 走一步。"""
    # 1) 最短路第一跳 + 等长多路确定性（邻接升序 BFS → 2）
    rows = [_enemy_test_row(1, belong=2, team=700, iid=1, ai=0)]
    moves, _l, _p, _c = _enemy_move_case(
        rows, HQ_ROUTES, {1: 2, 2: 3, 3: 3, 4: 1, 5: 2, 6: 1},
        mid=90021, team_ai={700: (0, "")}, if_stay={700: 0},
        mission_ai=3, map_spots=HQ_MAP_SPOTS)
    eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
        for m in moves], [(1, 1, 2)], "3 进攻向 HQ 4 沿最短路走一跳（确定性 2）")
    rows_b = [_enemy_test_row(1, belong=2, team=700, iid=1, ai=0)]
    moves_b, _l, _p, _c = _enemy_move_case(
        rows_b, {3: {1, 4}, 2: {1, 4}, 1: {3, 2}, 4: {2, 3}, 5: set(), 6: set()},
        {1: 2, 2: 3, 3: 3, 4: 1, 5: 2, 6: 1}, mid=90021,
        team_ai={700: (0, "")}, if_stay={700: 0}, mission_ai=3,
        map_spots=HQ_MAP_SPOTS)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves_b],
       [(1, 2)], "邻接集合顺序无关：等长路仍确定性取 2")
    # 2) 其它敌实例占点 2 → 绕行 3
    rows2 = [
        _enemy_test_row(1, belong=2, team=700, iid=1, ai=0),
        _enemy_test_row(2, belong=2, team=701, iid=2, ai=1),
    ]
    moves2, _l, _p, _c = _enemy_move_case(
        rows2, HQ_ROUTES, {1: 2, 2: 2, 3: 3, 4: 1, 5: 2, 6: 1},
        mid=90021, team_ai={700: (0, ""), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=3, map_spots=HQ_MAP_SPOTS)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves2],
       [(1, 3)], "3 进攻绕过其它敌占点 2 走 3")
    # 3) 非目标：敌方指挥部 5（belong=2）/ 机场 6（type=3）都不吸引进攻
    map3 = HQ_MAP_SPOTS + [[7, 2, 2, "5,6", 0, 0]]
    routes3 = dict(HQ_ROUTES)
    routes3[7] = {5, 6}
    routes3[5] = {7}
    routes3[6] = {7}
    rows3 = [_enemy_test_row(7, belong=2, team=700, iid=7, ai=0),
             _enemy_test_row(5, belong=2, team=701, iid=5, ai=1),
             _enemy_test_row(6, belong=1, team_id=2)]
    moves3, _l, _p, _c = _enemy_move_case(
        rows3, routes3, {7: 2, 5: 2, 6: 1, 1: 2, 2: 3, 3: 3, 4: 1},
        mid=90021, team_ai={700: (0, ""), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=3, map_spots=map3)
    eq(moves3, [], "belong!=1 的 type1 点 / 非 type1 点不是进攻目标")
    # 4) 我方指挥部 4 上有己方梯队 → 仍可走进去触发交战并保留 team_id
    rows4 = [
        _enemy_test_row(2, belong=2, team=700, iid=2, ai=0),
        _enemy_test_row(4, belong=1, team_id=3),
    ]
    moves4, _l, _p, _c = _enemy_move_case(
        rows4, HQ_ROUTES, {1: 2, 2: 2, 3: 3, 4: 1, 5: 2, 6: 1},
        mid=90021, team_ai={700: (0, "")}, if_stay={700: 0},
        mission_ai=3, map_spots=HQ_MAP_SPOTS)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4],
       [(2, 4)], "3 进攻可走进我方梯队驻守的指挥部")
    eq(int(rows4[1].get("team_id") or 0), 3, "目标行保留己方 team_id")
    eq(int(rows4[1].get("enemy_team_id") or 0), 700, "目标行写入敌方队")
    eq(rows4[1].get("belong"), 1, "目标 belong 不变")
    # 5) 真实 mission 15（默认 3）：204/206/208 向 202 沿最短路走一步
    bmod, _smod = _battle_modules_a2()
    spots15 = bmod._map_spots(15)
    rows15 = [_enemy_test_row(int(r[0]), belong=int(r[1]), team=int(r[4] or 0),
                              iid=int(r[0]), ai=0)
              for r in spots15 if int(r[4] or 0)]
    moves15, _l, _p, _c = _enemy_move_case(
        rows15, bmod._map_spot_routes(15),
        {int(r[0]): int(r[1]) for r in spots15}, mid=15)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves15],
       [(204, 203), (206, 205), (208, 346)],
       "mission 15 默认 3：真实敌队沿最短路向 202 走一步")
    # 6) 真实 mission 11（默认 3）：153/156 向 151 走一步
    spots11 = bmod._map_spots(11)
    rows11 = [_enemy_test_row(int(r[0]), belong=int(r[1]), team=int(r[4] or 0),
                              iid=int(r[0]), ai=0)
              for r in spots11 if int(r[4] or 0)]
    moves11, _l, _p, _c = _enemy_move_case(
        rows11, bmod._map_spot_routes(11),
        {int(r[0]): int(r[1]) for r in spots11}, mid=11)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves11],
       [(153, 152), (156, 154)],
       "mission 11 默认 3：真实敌队向 151 走一步")


def t_enemy_ai_patrol_101_201():
    """定案④ + 2026-12-21 复核修正：101/201 巡逻——沿 ai_content 序列推进、
    闭环循环、开放路线端点折返（进度账本持久化方向 dir=±1，沿整条开放路线
    往返，不在末两项锁死）；相邻 1 格有我方梯队优先走向它（一步触发战斗）；
    每回合只走一格：下一项与当前不邻接时沿 5002 无向邻接向它走第一跳（仍
    不跳过、不穿其它敌占）；下一项越界/被其它敌占/无路 → 原地。"""
    base_ai = {700: (101, "10,20,30")}
    base_if = {700: 0}
    base_routes = {10: {20}, 20: {10, 30}, 30: {20}}
    # 1) 序列推进
    rows = [_enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(20, belong=3),
            _enemy_test_row(30, belong=3)]
    moves, logs, persists, _ch = _enemy_move_case(
        rows, base_routes, {10: 2, 20: 3, 30: 3}, mid=90021,
        team_ai=base_ai, if_stay=base_if, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves],
       [(10, 20)], "101 按序列推进 10→20")
    eq(int(rows[1].get("enemy_ai") or 0), 101, "目标行 enemy_ai=原始 101")
    eq(rows[1].get("enemy_ai_para"), "10,20,30", "目标行 ai_para 原始路线")
    eq(len(logs), 1, "巡逻移动日志")
    eq(persists, [1], "巡逻移动落盘")
    # 2) 闭环（首尾同点）循环：10→20、20→30 相邻直接走；30 的下一项是 10，
    #    5002 上 30-20-10 不邻接 → 只走第一跳 20（每回合一格）
    closed = {700: (101, "10,20,30,10")}
    for start, want in ((10, 20), (20, 30), (30, 20)):
        r = []
        for sid in (10, 20, 30):
            if sid == start:
                r.append(_enemy_test_row(sid, belong=2, team=700, iid=sid,
                                         ai=101))
            else:
                r.append(_enemy_test_row(sid, belong=3))
        mv, _l, _p, _c = _enemy_move_case(
            r, base_routes, {10: 2 if start == 10 else 3,
                             20: 2 if start == 20 else 3,
                             30: 2 if start == 30 else 3}, mid=90021,
            team_ai=closed, if_stay=base_if, mission_ai=0)
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in mv],
           [(start, want)], "闭环路线当前=%s 下一项=%s" % (start, want))
    # 3) 开放路线端点折返：末项 30 回前一项 20；20→30；首项 10→20
    for start, want in ((30, 20), (20, 30), (10, 20)):
        r = []
        for sid in (10, 20, 30):
            if sid == start:
                r.append(_enemy_test_row(sid, belong=2, team=700, iid=sid,
                                         ai=101))
            else:
                r.append(_enemy_test_row(sid, belong=3))
        mv, _l, _p, _c = _enemy_move_case(
            r, base_routes, {10: 2 if start == 10 else 3,
                             20: 2 if start == 20 else 3,
                             30: 2 if start == 30 else 3}, mid=90021,
            team_ai=base_ai, if_stay=base_if, mission_ai=0)
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in mv],
           [(start, want)], "开放路线当前=%s 下一项=%s" % (start, want))
    # 3b) 开放路线多回合：沿持久化方向 dir 走完整条路线往返（末项折返到
    #     前一项并翻转方向，到首项再折返）；不得到达末项后锁在末两项。
    def run_open_turns(start, turns):
        bmod, _smod = _battle_modules_a2()
        battle_dict = bmod._BATTLE
        saved_contents = dict(battle_dict)
        saved_attrs = []

        def patch_o(name, value):
            saved_attrs.append((name, getattr(bmod, name)))
            setattr(bmod, name, value)

        rows_o = [
            _enemy_test_row(sid,
                            belong=2 if sid == start else 3,
                            team=700 if sid == start else 0,
                            iid=sid if sid == start else 0,
                            ai=101 if sid == start else 0)
            for sid in (10, 20, 30)
        ]
        try:
            battle_dict.clear()
            battle_dict.update({
                "mission_id": 90021, "turn": 1, "seed": 1,
                "belong": {sid: (2 if sid == start else 3)
                           for sid in (10, 20, 30)},
                "spot_act_info": rows_o, "ally_instances": [],
            })
            patch_o("_map_spot_routes", lambda m: base_routes)
            patch_o("_enemy_team_ai",
                    lambda tid: (101, "10,20,30") if int(tid) == 700
                    else (0, ""))
            patch_o("_enemy_team_if_stay", lambda tid: 0)
            patch_o("_mission_enemy_ai_type", lambda m: 0)
            patch_o("_battle_settle_log", lambda *a, **k: None)
            patch_o("_persist_battle", lambda: None)
            cur = start
            hist = []
            dirs = []
            for turn in range(1, turns + 1):
                ms = handlers._enemy_move_turn(90021, "Mission/startEnemyTurn")
                eq([(m["enemy_instance_id"], m["from_spot_id"]) for m in ms],
                   [(start, cur)],
                   "开放路线第 %d 回合应从当前点 %s 出发一格（实际 %r）"
                   % (turn, cur, ms))
                to = int(ms[0]["to_spot_id"])
                eq(to in base_routes.get(cur, set()), True,
                   "开放路线第 %d 回合 %s→%s 必须邻接" % (turn, cur, to))
                cur = to
                hist.append(cur)
                dirs.append((battle_dict.get("enemy_patrol_progress") or {})
                            .get(str(start), {}).get("dir"))
            return hist, dirs
        finally:
            for name, val in reversed(saved_attrs):
                setattr(bmod, name, val)
            battle_dict.clear()
            battle_dict.update(saved_contents)

    hist_open, dirs_open = run_open_turns(30, 8)
    eq(hist_open, [20, 10, 20, 30, 20, 10, 20, 30],
       "开放路线 10,20,30 从末项 30 起 8 回合走遍整条路线往返，不锁末两项")
    eq(dirs_open, [-1, -1, 1, 1, -1, -1, 1, 1],
       "开放路线折返点持久化 dir 翻转（末项 -1、首项 +1）")
    hist_open_mid, dirs_open_mid = run_open_turns(20, 6)
    eq(hist_open_mid, [30, 20, 10, 20, 30, 20],
       "开放路线从中项 20 起 6 回合走遍整条路线往返（不锁末两项）")
    eq(dirs_open_mid, [1, -1, -1, 1, 1, -1],
       "开放路线从中项 20 起折返点 dir 翻转")
    # 4) 周边 1 格警戒：相邻点 15 有我方梯队 → 优先走向 15（即使路线下一项是 20）
    rows4 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        _enemy_test_row(15, belong=1, team_id=1),
        _enemy_test_row(20, belong=3),
        _enemy_test_row(30, belong=3),
    ]
    moves4, _l, _p, _c = _enemy_move_case(
        rows4, {10: {15, 20}, 15: {10}, 20: {10, 30}, 30: {20}},
        {10: 2, 15: 1, 20: 3, 30: 3}, mid=90021,
        team_ai=base_ai, if_stay=base_if, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4],
       [(10, 15)], "101 相邻 1 格有我方梯队 → 优先走向它（触发战斗）")
    eq(int(rows4[1].get("team_id") or 0), 1, "目标行保留己方 team_id")
    eq(int(rows4[1].get("enemy_team_id") or 0), 700, "目标行写入敌方队")
    eq(rows4[1].get("belong"), 1, "移动不改目标 belong")
    # 4b) 多个相邻我方点 → 取最小 spot_id（确定性）
    rows4b = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        _enemy_test_row(14, belong=1, team_id=1),
        _enemy_test_row(15, belong=1, team_id=2),
        _enemy_test_row(20, belong=3),
        _enemy_test_row(30, belong=3),
    ]
    moves4b, _l, _p, _c = _enemy_move_case(
        rows4b, {10: {20, 15, 14}, 14: {10}, 15: {10}, 20: {10, 30},
                 30: {20}},
        {10: 2, 14: 1, 15: 1, 20: 3, 30: 3}, mid=90021,
        team_ai=base_ai, if_stay=base_if, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4b],
       [(10, 14)], "多个相邻我方点取最小 spot_id（14）")
    # 4c) 相邻我方点同时被其它敌实例占据 → 被 blocked 排除，走路线下一项 20
    rows4c = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        _enemy_test_row(15, belong=1, team_id=1, team=701, iid=20, ai=1),
        _enemy_test_row(20, belong=3),
        _enemy_test_row(30, belong=3),
    ]
    moves4c, _l, _p, _c = _enemy_move_case(
        rows4c, {10: {15, 20}, 15: {10}, 20: {10, 30}, 30: {20}},
        {10: 2, 15: 1, 20: 3, 30: 3}, mid=90021,
        team_ai={700: (101, "10,20,30"), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4c],
       [(10, 20)], "相邻我方点被其它敌占 → 排除，走路线下一项 20")
    # 5) 下一项不在本图（99）→ 原地不动，不跳过
    rows5 = [_enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
             _enemy_test_row(20, belong=3)]
    moves5, l5, p5, _c = _enemy_move_case(
        rows5, {10: {20}, 20: {10}}, {10: 2, 20: 3}, mid=90021,
        team_ai={700: (101, "10,99")}, if_stay=base_if, mission_ai=0)
    eq(moves5, [], "101 下一项不在本图 → 原地不动（不跳过）")
    eq(l5, [], "原地不记日志")
    eq(p5, [], "原地不落盘")
    # 6) 下一项被其它敌实例占据 → 原地（不跳过 30）
    rows6 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        _enemy_test_row(20, belong=2, team=701, iid=20, ai=1),
        _enemy_test_row(30, belong=3),
    ]
    moves6, _l, _p, _c = _enemy_move_case(
        rows6, base_routes, {10: 2, 20: 2, 30: 3}, mid=90021,
        team_ai={700: (101, "10,20,30"), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=0)
    eq(moves6, [], "101 下一项被其它敌占 → 原地（不可跳过）")
    eq(int(rows6[0].get("enemy_instance_id") or 0), 10, "源实例保持原地")
    # 7) 当前点不在路线中 → 原地不动（不跳到最近项）
    rows7 = [_enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
             _enemy_test_row(20, belong=3),
             _enemy_test_row(30, belong=3)]
    moves7, _l, _p, _c = _enemy_move_case(
        rows7, base_routes, {10: 2, 20: 3, 30: 3}, mid=90021,
        team_ai={700: (101, "20,30")}, if_stay=base_if, mission_ai=0)
    eq(moves7, [], "101 当前点不在路线中 → 原地不动")
    # 8) 201 + |后缀：路线解析剥后缀
    rows8 = [_enemy_test_row(10, belong=2, team=700, iid=10, ai=201),
             _enemy_test_row(20, belong=3),
             _enemy_test_row(30, belong=3)]
    moves8, _l, _p, _c = _enemy_move_case(
        rows8, base_routes, {10: 2, 20: 3, 30: 3}, mid=90021,
        team_ai={700: (201, "10,20,30|750000")}, if_stay=base_if,
        mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves8],
       [(10, 20)], "201 剥离 | 后缀后按路线走到 20")
    # 9) 路线下一项是我方梯队点：相邻直接走进去；非邻接只沿 5002 走第一跳
    rows9 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        _enemy_test_row(20, belong=1, team_id=6),
        _enemy_test_row(30, belong=3),
    ]
    moves9, _l, _p, _c = _enemy_move_case(
        rows9, {10: {20}, 20: {10}, 30: {20}}, {10: 2, 20: 1, 30: 3},
        mid=90021, team_ai=base_ai, if_stay=base_if, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves9],
       [(10, 20)], "101 路线下一项为我方梯队点（相邻）→ 走进该点触发交战")
    eq(int(rows9[1].get("team_id") or 0), 6, "目标行保留己方 team_id")
    eq(int(rows9[1].get("enemy_team_id") or 0), 700, "目标行写入敌方队")
    # 9b) 我方梯队路线下一项非邻接：只走一格到 11，不一步跨到 20
    rows9b = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        _enemy_test_row(20, belong=1, team_id=6),
    ]
    moves9b, _l, _p, _c = _enemy_move_case(
        rows9b, {10: {11}, 11: {10, 20}, 20: {11}},
        {10: 2, 20: 1}, mid=90021, team_ai=base_ai, if_stay=base_if,
        mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves9b],
       [(10, 11)], "101 我方梯队下一项非邻接 → 只走第一跳 11（一格）")
    eq(int(rows9b[1].get("team_id") or 0), 6,
       "非邻接走一格时我方梯队行原样保留")
    # 9c) 下一项非邻接且唯一通路被其它敌实例占据 → 原地（不穿过、不跳过）
    rows9c = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        _enemy_test_row(11, belong=2, team=701, iid=11, ai=1),
        _enemy_test_row(20, belong=3),
    ]
    moves9c, _l, _p, _c = _enemy_move_case(
        rows9c, {10: {11}, 11: {10, 20}, 20: {11}},
        {10: 2, 11: 2, 20: 3}, mid=90021,
        team_ai={700: (101, "10,20"), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=0)
    eq(moves9c, [], "101 下一项通路被其它敌占 → 原地不穿过")


def t_enemy_ai_patrol_multiturn_real_maps():
    """2026-12-21 复核修复：101/201 路线相邻两项在 5002 上不邻接时，不能
    走到 off-route 中间点后永久停住。

    修法口径：把最终路线 waypoint 按 enemy_instance_id 记入
    `_BATTLE["enemy_patrol_goals"]`（随落盘持久化；恢复态字符串键/坏值
    归一）；当前点离开 ai_content 后每回合继续沿 5002 无向邻接走一格
    （blocked=other_enemy、不跳过越界/被占 waypoint），到达 waypoint 后清
    目标、再取路线下一项。

    用真实数据（仅放被测敌实例，排除其它敌占点干扰）：
      · mission 10808 / iid 64844 / team 6480802 (ai=101)：闭环
        64844→64842→64840→64845→64844，其中 64842→64840 不邻接
        （经 64838→64819→64818→64836），第 6 回合到达 64840，第 14 回合
        回到 64844；
      · mission 11458 / iid 79311（team 612302）与 iid 79319（team 612301）
        共用闭环路线，其中 79319→79316 不邻接（经 79312→79314）。
    连续 14 回合断言每回合恰好一格相邻移动（旧实现在第一个 off-route 中间
    点后下一回合即原地，必红）；off-route 位置必须保留待追 waypoint、到达
    路线项后清空。
    """
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    def run_real(mid, iid, turns):
        spots = bmod._map_spots(mid)
        by_sid = {int(r[0]): r for r in spots}
        bel = {int(r[0]): int(r[1]) for r in spots}
        rec = by_sid[int(iid)]
        rows = [_enemy_test_row(int(iid), belong=int(rec[1]),
                                team=int(rec[4] or 0), iid=int(iid), ai=0)]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": mid, "turn": 1, "seed": 1,
            "belong": dict(bel), "spot_act_info": rows,
            "ally_instances": [], "enemy_patrol_goals": {},
        })
        adj = bmod._enemy_undirected_routes(bmod._map_spot_routes(mid))
        cur = int(iid)
        hist = []
        goals_after = []
        for n in range(1, turns + 1):
            moves = handlers._enemy_move_turn(mid, "Mission/startEnemyTurn")
            mine = [m for m in moves
                    if int(m["enemy_instance_id"]) == int(iid)]
            if len(mine) != 1:
                raise AssertionError(
                    "mid=%s iid=%s 第 %d 回合应恰好移动 1 格，实际 moves=%r"
                    % (mid, iid, n, [(m["enemy_instance_id"],
                                      m["from_spot_id"], m["to_spot_id"])
                                     for m in moves]))
            mv = mine[0]
            if int(mv["from_spot_id"]) != cur:
                raise AssertionError(
                    "mid=%s iid=%s 第 %d 回合 from=%s 与当前点 %s 不一致"
                    % (mid, iid, n, mv["from_spot_id"], cur))
            to = int(mv["to_spot_id"])
            if to not in adj.get(cur, set()):
                raise AssertionError(
                    "mid=%s iid=%s 第 %d 回合非邻接移动 %s→%s（应每回合一格）"
                    % (mid, iid, n, cur, to))
            cur = to
            hist.append(cur)
            goals_after.append(
                (battle_dict.get("enemy_patrol_goals") or {}).get(str(iid)))
        return hist, goals_after

    try:
        patch("_persist_battle", lambda: None)
        patch("_battle_settle_log", lambda *a, **k: None)
        # 恢复态账本归一：字符串键/坏值/None 只留正整数对
        battle_dict["enemy_patrol_goals"] = {"7": "8", "bad": 9, "10": None}
        eq(bmod._enemy_patrol_goal_map(), {"7": 8},
           "恢复态 enemy_patrol_goals 字符串键/坏值归一")
        battle_dict["enemy_patrol_goals"] = {}
        results = {}
        for mid, iid, turns in ((10808, 64844, 14),
                                (11458, 79311, 14),
                                (11458, 79319, 14)):
            rec = [r for r in bmod._map_spots(mid)
                   if int(r[0]) == int(iid)][0]
            team = int(rec[4] or 0)
            team_ai, para = bmod._enemy_team_ai(team)
            eq(team_ai, 101, "真实 mid=%s iid=%s 敌队 AI 应为 101"
               % (mid, iid))
            route_pts = set(handlers._enemy_ai_route_points(para))
            hist, goals_after = run_real(mid, iid, turns)
            results[(mid, iid)] = (hist, goals_after, route_pts)
            eq(len(hist), turns, "mid=%s 连续 %d 回合均有移动"
               % (mid, turns))
            eq(set(hist) >= route_pts, True,
               "mid=%s 14 回合应走遍路线 waypoint（实际 %s）" % (mid, hist))
            off_route = 0
            for idx, pos in enumerate(hist):
                g = goals_after[idx]
                if pos in route_pts:
                    eq(g, None,
                       "mid=%s 到达路线项 %s 后应清空待追 waypoint"
                       "（第 %d 回合，实际 %r）" % (mid, pos, idx + 1, g))
                else:
                    off_route += 1
                    eq(g in route_pts and g != pos, True,
                       "mid=%s off-route 点 %s 应保留待追 waypoint（实际 %r）"
                       % (mid, pos, g))
            eq(off_route > 0, True,
               "mid=%s 用例必须经过 off-route 中间点" % mid)
        h10808, g10808, _r10808 = results[(10808, 64844)]
        eq(h10808[5], 64840, "10808 第 6 回合到达待追 waypoint 64840")
        eq(g10808[4], 64840, "10808 途中 _BATTLE 记有待追 waypoint 64840")
        eq(g10808[5], None, "10808 到达 64840 后清待追目标")
        eq(h10808[13], 64844, "10808 第 14 回合回到闭环起点 64844")
        h79311 = results[(11458, 79311)][0]
        eq(79316 in h79311, True, "11458 iid 79311 到达待追 waypoint 79316")
        h79319 = results[(11458, 79319)][0]
        eq(h79319[:3], [79312, 79314, 79316],
           "11458 iid 79319 经 off-route 79312/79314 续走到 79316")
        # 全图真实数据（保留全部敌实例 + 确定性随机选择）复跑复核者 8 回合
        # 复现口径：被点名的实例经过 off-route 后必须离开并回到路线项，
        # 不能停在首个 off-route 中间点。
        class _ChoiceFirst:
            def choice(self, seq):
                seq = list(seq)
                return seq[0] if seq else None

        patch("random", _ChoiceFirst())

        def run_full(mid, watch, turns=10):
            spots = bmod._map_spots(mid)
            rows = []
            bel = {}
            for r in spots:
                sid = int(r[0])
                team = int(r[4] or 0)
                bel[sid] = int(r[1])
                rows.append(_enemy_test_row(
                    sid, belong=int(r[1]), team=team,
                    iid=sid if team else 0, ai=0))
            battle_dict.clear()
            battle_dict.update({
                "mission_id": mid, "turn": 1, "seed": 1,
                "belong": dict(bel), "spot_act_info": rows,
                "ally_instances": [], "enemy_patrol_goals": {},
            })
            pos = {int(i): int(i) for i in watch}
            hist = {int(i): [] for i in watch}
            for _ in range(turns):
                moves = handlers._enemy_move_turn(
                    mid, "Mission/startEnemyTurn")
                for m in moves:
                    iid_m = int(m["enemy_instance_id"])
                    if iid_m in pos:
                        pos[iid_m] = int(m["to_spot_id"])
                for iid_w in hist:
                    hist[iid_w].append(pos[iid_w])
            return hist

        for mid, watch in ((10808, (64844,)),
                           (11458, (79310, 79311, 79319))):
            full_hist = run_full(mid, watch, 10)
            for iid_w in watch:
                rec_w = [r for r in bmod._map_spots(mid)
                         if int(r[0]) == int(iid_w)][0]
                para_w = bmod._enemy_team_ai(int(rec_w[4] or 0))[1]
                route_w = set(handlers._enemy_ai_route_points(para_w))
                seq = full_hist[iid_w]
                off = [k for k, p in enumerate(seq) if p not in route_w]
                eq(len(off) > 0, True,
                   "全图 mid=%s iid=%s 应走到 off-route 中间点（实际 %s）"
                   % (mid, iid_w, seq))
                eq(any(seq[k] in route_w
                       for k in range(off[0] + 1, len(seq))), True,
                   "全图 mid=%s iid=%s 经过 off-route 后应继续前进到路线项"
                   "（实际 %s）" % (mid, iid_w, seq))
                eq(seq[-1] != seq[off[0]], True,
                   "全图 mid=%s iid=%s 10 回合后不应仍停在首个 off-route"
                   "中间点（实际 %s）" % (mid, iid_w, seq))
        # 途中待追 waypoint 被其它敌实例占据 → 原地等待（不穿/不跳过），
        # 让开后下一回合继续沿 5002 邻接走。
        patch("_map_spot_routes",
              lambda m: {10: {11}, 11: {10, 12}, 12: {11, 15}, 15: {12}})
        patch("_enemy_team_ai",
              lambda tid: (101, "10,15") if int(tid) == 700 else (0, ""))
        patch("_enemy_team_if_stay", lambda tid: 0)
        patch("_mission_enemy_ai_type", lambda m: 1)
        rows = [_enemy_test_row(10, belong=2, team=700, iid=1, ai=101),
                _enemy_test_row(11, belong=3),
                _enemy_test_row(12, belong=3),
                _enemy_test_row(15, belong=3)]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90021, "turn": 1, "seed": 1,
            "belong": {10: 2, 11: 3, 12: 3, 15: 3},
            "spot_act_info": rows, "ally_instances": [],
            "enemy_patrol_goals": {},
        })
        m1 = handlers._enemy_move_turn(90021, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in m1], [(1, 10, 11)],
           "101 非邻接路线项 15：第一步走到 off-route 11")
        eq(battle_dict.get("enemy_patrol_goals"), {"1": 15},
           "off-route 途中待追 waypoint 15 写进 _BATTLE")
        # 其它敌实例占 12（11→15 的唯一通路）
        rows[2]["enemy_team_id"] = 701
        rows[2]["enemy_instance_id"] = 2
        m2 = handlers._enemy_move_turn(90021, "Mission/startEnemyTurn")
        eq(m2, [], "待追 waypoint 通路被其它敌占 → 原地等待（不穿/不跳过）")
        eq(int(rows[1].get("enemy_instance_id") or 0), 1,
           "被挡时仍停在 off-route 11")
        eq(battle_dict.get("enemy_patrol_goals"), {"1": 15},
           "被挡时待追 waypoint 仍保留")
        # 让开 12 → 下一回合继续向 15 走一格
        rows[2]["enemy_team_id"] = 0
        rows[2]["enemy_instance_id"] = 0
        m3 = handlers._enemy_move_turn(90021, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in m3], [(1, 11, 12)],
           "其它敌让开后从 off-route 11 续走到 12")
        eq(battle_dict.get("enemy_patrol_goals"), {"1": 15},
           "未到达 15 前仍保留待追目标")
        m4 = handlers._enemy_move_turn(90021, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in m4], [(1, 12, 15)], "到达 waypoint 15")
        eq(battle_dict.get("enemy_patrol_goals"), {},
           "到达待追 waypoint 15 后清目标")
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_ai_patrol_detour_returns_to_route():
    """2026-12-21 复核修复：101/201 走向路线外相邻我方点后，碰撞判负（清己方
    字段、保留敌行）不能永久停步。

    真实 mission 10047 / team 1505 / iid 5057：ai=101，路线开放
    '5069,5066,5060,5063,5057'；在相邻点 5058 放己方 team_id=1。第 1 回合
    优先走向 5058（随后我方判负清己方字段，敌行保留）时必须同时把由当前
    路线进度（5057 在路线末项，方向 +1 折返为 -1）推导的下一路线 waypoint
    5063 写入待追账本；第 2 回合 5058→5057（沿 5002 向 5063 走第一跳）、第
    3 回合 5057→5063 到达路线项并清待追目标，之后沿整条开放路线往返巡逻
    （5063→5060→5066→5069→5066→…，进度账本持久化 dir=-1/+1 在首末项翻转），
    不锁在末两项，也不允许出现整回合 moves=[] 的永久停步。
    """
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    mid = 10047
    try:
        patch("_persist_battle", lambda: None)
        patch("_battle_settle_log", lambda *a, **k: None)
        spots = bmod._map_spots(mid)
        bel = {int(r[0]): int(r[1]) for r in spots}
        rec5057 = [r for r in spots if int(r[0]) == 5057][0]
        rows = [
            _enemy_test_row(5057, belong=int(rec5057[1]),
                            team=int(rec5057[4] or 0), iid=5057, ai=0),
            _enemy_test_row(5058, belong=3, team_id=1),
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": mid, "turn": 1, "seed": 1,
            "belong": dict(bel), "spot_act_info": rows,
            "ally_instances": [], "enemy_patrol_goals": {},
        })
        adj = bmod._enemy_undirected_routes(bmod._map_spot_routes(mid))
        moves1 = handlers._enemy_move_turn(mid, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in moves1], [(5057, 5057, 5058)],
           "10047: 第 1 回合优先走向相邻我方点 5058")
        eq(int(rows[1].get("team_id") or 0), 1, "5058 保留己方 team_id")
        eq(int(rows[1].get("enemy_team_id") or 0), 1505,
           "5058 写入敌方队 1505")
        eq(int(rows[1].get("enemy_instance_id") or 0), 5057,
           "5058 写入敌方实例 5057")
        eq(battle_dict.get("enemy_patrol_goals"), {"5057": 5063},
           "走向路线外相邻我方点时同步写入下一路线 waypoint 5063")
        eq(battle_dict.get("enemy_patrol_progress"), {
            "5057": {"route": "5069,5066,5060,5063,5057",
                     "index": 4, "dir": -1, "goal_index": 3}},
            "进度账本记下 5057 出现序号 4、折返方向 -1 与待追 5063 出现序号 3")
        # 模拟 battle_settle 败场分支（5965-5972）：清己方字段、敌行保留。
        rows[1]["team_id"] = 0
        rows[1]["sangvis_team_id"] = 0
        rows[1]["vehicle_with_user_id"] = 0
        rows[1]["ally_instance_ids"] = []
        rows[1]["squad_instance_ids"] = []
        rows[1]["hp_percent"] = 0.0
        eq(int(rows[1].get("enemy_team_id") or 0), 1505,
           "败场清己方字段后敌队保留")
        eq(int(rows[1].get("enemy_instance_id") or 0), 5057,
           "败场清己方字段后敌实例保留")
        cur = 5058
        hist = []
        for turn in range(2, 13):
            ms = handlers._enemy_move_turn(mid, "Mission/startEnemyTurn")
            eq(len(ms), 1,
               "10047 败场后第 %d 回合仍应恰好移动一格（实际 %r）"
               % (turn, [(m["enemy_instance_id"], m["from_spot_id"],
                          m["to_spot_id"]) for m in ms]))
            mv = ms[0]
            eq(int(mv["from_spot_id"]), cur,
               "10047 第 %d 回合 from 与当前点一致" % turn)
            to = int(mv["to_spot_id"])
            eq(to in adj.get(cur, set()), True,
               "10047 第 %d 回合 %s→%s 必须邻接" % (turn, cur, to))
            cur = to
            hist.append(cur)
        eq(hist, [5057, 5063, 5060, 5066, 5069, 5066, 5060, 5063, 5057,
                  5063, 5060],
           "10047 败场后回到路线并沿整条开放路线往返（不锁 5057/5063 末两项）")
        eq(set(hist) >= {5069, 5066, 5060, 5063, 5057}, True,
           "10047 败场后覆盖整条开放路线全部点位")
        eq(battle_dict.get("enemy_patrol_goals"), {},
           "回到路线项 5063 后清空待追 waypoint")
        eq(battle_dict.get("enemy_patrol_progress", {}).get(
            "5057", {}).get("goal_index") is None, True,
           "到达 5063 后清空 goal_index")
        eq(battle_dict.get("enemy_patrol_progress", {}).get(
            "5057", {}).get("dir"), -1,
           "第 12 回合仍在末段，进度账本持久化折返方向 -1")
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_ai_patrol_duplicate_route_progress():
    """2026-12-21 复核修复：101/201 路线含重复内部途经点时按持久化进度
    （出现序号）推进，不得每回合用当前点首次出现反查而锁进子环/跳过路线项。

    真实数据（只放被测敌实例）多回合断言：
      · 11804 / iid 87080 / team 730402 路线
        '87080,87085,87081,87080,87079,87084,87080'：必须访问
        87079/87084 并每 6 回合回闭环起点 87085；
      · 10669 / iid 93426 / team 44380008 路线
        '93426,93427,93424,93423,93427,93425,93426'：必须访问 93425 并
        回到 93426，不能锁在 93427 子环；
      · 10292 / iid 13045 / team 321602 路线 '13048,...,13044,13048'：
        必须访问 13049；
      · 10392 / iid 83812 / team 360410 路线 '83812,83828,83812,83809,83812'
        必须访问 83809；iid 83818 / team 360411 路线
        '83818,83809,83812,83809,83818' 必须回闭环起点 83818。
    另验进度账本恢复态坏值/字符串归一（battle_state.json）。
    """
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    def run_real(mid, iid, turns):
        spots = bmod._map_spots(mid)
        by_sid = {int(r[0]): r for r in spots}
        bel = {int(r[0]): int(r[1]) for r in spots}
        rec = by_sid[int(iid)]
        rows = [_enemy_test_row(int(iid), belong=int(rec[1]),
                                team=int(rec[4] or 0), iid=int(iid), ai=0)]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": mid, "turn": 1, "seed": 1,
            "belong": dict(bel), "spot_act_info": rows,
            "ally_instances": [], "enemy_patrol_goals": {},
        })
        adj = bmod._enemy_undirected_routes(bmod._map_spot_routes(mid))
        cur = int(iid)
        hist = []
        for turn in range(1, turns + 1):
            moves = handlers._enemy_move_turn(mid, "Mission/startEnemyTurn")
            mine = [m for m in moves
                    if int(m["enemy_instance_id"]) == int(iid)]
            eq(len(mine), 1,
               "mid=%s iid=%s 第 %d 回合应恰好移动 1 格（实际 %r）"
               % (mid, iid, turn,
                  [(m["enemy_instance_id"], m["from_spot_id"],
                    m["to_spot_id"]) for m in moves]))
            mv = mine[0]
            eq(int(mv["from_spot_id"]), cur,
               "mid=%s iid=%s 第 %d 回合 from 与当前点一致"
               % (mid, iid, turn))
            to = int(mv["to_spot_id"])
            eq(to in adj.get(cur, set()), True,
               "mid=%s iid=%s 第 %d 回合 %s→%s 必须邻接"
               % (mid, iid, turn, cur, to))
            cur = to
            hist.append(cur)
        para = bmod._enemy_team_ai(int(rec[4] or 0))[1]
        pts = handlers._enemy_ai_route_points(para)
        ring = pts[:-1] if len(pts) >= 2 and pts[0] == pts[-1] else pts
        return hist, ring

    try:
        patch("_persist_battle", lambda: None)
        patch("_battle_settle_log", lambda *a, **k: None)
        # 1) 恢复态进度账本归一：字符串下标可读、坏值/非 dict 丢弃；
        #    dir 只认 -1，缺失/非法归一 +1（旧状态迁移兼容）。
        battle_dict["enemy_patrol_progress"] = {
            "7": {"route": "10,20", "index": "1", "goal_index": "0"},
            "11": {"route": "10,20,30", "index": "2", "dir": "-1"},
            "12": {"route": "10,20,30", "index": 1, "dir": 9},
            "bad": {"route": "", "index": 0},
            "8": "x", "9": {"route": "1,2", "index": -1},
        }
        eq(bmod._enemy_patrol_progress_map(), {
            "7": {"route": "10,20", "index": 1, "dir": 1, "goal_index": 0},
            "11": {"route": "10,20,30", "index": 2, "dir": -1},
            "12": {"route": "10,20,30", "index": 1, "dir": 1}},
            "恢复态 enemy_patrol_progress 字符串下标/坏值/dir 归一")
        battle_dict["enemy_patrol_progress"] = {}
        # 2) 真实重复点路线多回合（12 回合覆盖两轮 6 环 / 1.5 轮 8 环等）。
        results = {}
        cases = ((11804, 87080, 12), (10669, 93426, 12),
                 (10292, 13045, 16), (10392, 83812, 12),
                 (10392, 83818, 12))
        for mid, iid, turns in cases:
            hist, ring = run_real(mid, iid, turns)
            results[(mid, iid)] = (hist, ring)
            eq(set(hist) >= set(ring), True,
               "mid=%s iid=%s 多回合应走遍路线全部出现点（实际 %s，路线 %s）"
               % (mid, iid, hist, ring))
        h87080 = results[(11804, 87080)][0]
        eq(h87080[:6], [87085, 87081, 87080, 87079, 87084, 87080],
           "11804/87080 按出现序号走完重复点 87080 后续项 87079/87084")
        eq(87079 in h87080 and 87084 in h87080, True,
           "11804/87080 不得跳过 87079/87084")
        h93426 = results[(10669, 93426)][0]
        eq(h93426[:6], [93427, 93424, 93423, 93427, 93425, 93426],
           "10669/93426 第二次到 93427 后前进到 93425 并回闭环起点")
        eq(93425 in h93426, True, "10669/93426 不得跳过 93425")
        h13045 = results[(10292, 13045)][0]
        eq(13049 in h13045, True, "10292/13045 不得跳过 13049")
        eq(h13045[:8], [13044, 13048, 13050, 13051, 13047, 13048,
                        13049, 13045],
           "10292/13045 按出现序号经 13048 重复点走到 13049/13045")
        h83812 = results[(10392, 83812)][0]
        eq(h83812[:4], [83828, 83812, 83809, 83812],
           "10392/83812 第二次到 83812 后走到 83809")
        eq(83809 in h83812, True, "10392/83812 不得跳过 83809")
        h83818 = results[(10392, 83818)][0]
        eq(h83818[:4], [83809, 83812, 83809, 83818],
           "10392/83818 不得锁在 83809/83812 子环不回闭环起点")
        eq(83818 in h83818, True, "10392/83818 必须回到 83818")
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_ai_warning_102_202():
    """定案⑤：102/202 警戒——ai_content 整数=警戒范围（99=全图）；范围
    内无可达我方 → 不动；有 → 沿最短可行路径向最近我方点位走一步（并列
    取最小 spot_id，确定性）；解析异常按不动；其它敌占点不可穿。"""
    chain = {10: {11}, 11: {10, 12}, 12: {11, 13}, 13: {12, 14},
             14: {13, 15}, 15: {14}}
    chain_bel = {10: 2, 11: 3, 12: 3, 13: 3, 14: 3, 15: 3}

    def chain_rows(friendly_sid):
        rows = [_enemy_test_row(s, belong=2 if s == 10 else
                                (1 if s == friendly_sid else 3),
                                team_id=5 if s == friendly_sid else 0)
                for s in range(11, 16)]
        rows.insert(0, _enemy_test_row(10, belong=2, team=700, iid=10,
                                       ai=102))
        return rows

    bel_f = dict(chain_bel)
    bel_f[13] = 1
    # 1) 范围 2 内无我方（我方在距离 3 的 13）→ 不动
    rows = chain_rows(13)
    moves, _l, _p, _c = _enemy_move_case(
        rows, chain, bel_f, mid=90021, team_ai={700: (102, "2")},
        if_stay={700: 0}, mission_ai=0)
    eq(moves, [], "102 范围(2)外无我方 → 不动")
    # 2) 范围 2 内我方在 12（距离 2）→ 向最近我方走第一跳 11
    bel_12 = dict(chain_bel)
    bel_12[12] = 1
    rows2 = chain_rows(12)
    moves2, _l, _p, _c = _enemy_move_case(
        rows2, chain, bel_12, mid=90021, team_ai={700: (102, "2")},
        if_stay={700: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves2],
       [(10, 11)], "102 范围内有我方 → 走第一跳 11")
    eq(int(rows2[1].get("enemy_instance_id") or 0), 10, "实例落到 11")
    eq(int(rows2[1].get("belong") or 0), 3, "移动不改 belong")
    # 3) 最近优先：我方在 14（距离 1）与 12（距离 2）→ 走 14
    star = {10: {11, 14}, 11: {10, 12}, 12: {11}, 14: {10}}
    rows3 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=102),
        _enemy_test_row(11, belong=3),
        _enemy_test_row(12, belong=1, team_id=5),
        _enemy_test_row(14, belong=1, team_id=6),
    ]
    moves3, _l, _p, _c = _enemy_move_case(
        rows3, star, {10: 2, 11: 3, 12: 1, 14: 1}, mid=90021,
        team_ai={700: (102, "5")}, if_stay={700: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves3],
       [(10, 14)], "102 走向最近的我方点位（14 距离 1）")
    # 3b) 等距并列 → 取最小 spot_id（11 < 14）
    rows3b = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=102),
        _enemy_test_row(11, belong=1, team_id=5),
        _enemy_test_row(14, belong=1, team_id=6),
    ]
    moves3b, _l, _p, _c = _enemy_move_case(
        rows3b, {10: {11, 14}, 11: {10}, 14: {10}}, {10: 2, 11: 1, 14: 1},
        mid=90021, team_ai={700: (102, "5")}, if_stay={700: 0},
        mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves3b],
       [(10, 11)], "102 等距并列取最小 spot_id（11）")
    # 4) "99" 全图：我方在距离 5 的 15 → 走 11（范围 4 则不动）
    bel_15 = dict(chain_bel)
    bel_15[15] = 1
    rows4 = chain_rows(15)
    moves4, _l, _p, _c = _enemy_move_case(
        rows4, chain, bel_15, mid=90021, team_ai={700: (102, "99")},
        if_stay={700: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4],
       [(10, 11)], "102 范围 99=全图 → 走向距离 5 的我方")
    rows4b = chain_rows(15)
    moves4b, _l, _p, _c = _enemy_move_case(
        rows4b, chain, bel_15, mid=90021, team_ai={700: (102, "4")},
        if_stay={700: 0}, mission_ai=0)
    eq(moves4b, [], "102 范围 4 < 距离 5 → 不动")
    # 4c) 仅 rng==99 是全图：>99（如 100）按普通半径处理，不得当全图。
    long_routes = {i: {x for x in (i - 1, i + 1) if 1 <= x <= 102}
                   for i in range(1, 103)}
    long_bel = {i: 3 for i in range(1, 103)}
    long_bel[1] = 2
    long_bel[102] = 1
    long_rows = [
        _enemy_test_row(1, belong=2, team=700, iid=1, ai=102),
        _enemy_test_row(102, belong=1, team_id=5),
    ]
    moves100, _l, _p, _c = _enemy_move_case(
        long_rows, long_routes, long_bel, mid=90021,
        team_ai={700: (102, "100")}, if_stay={700: 0}, mission_ai=0)
    eq(moves100, [], "102 范围 100（非 99）按普通半径：距离 101 超出 → 不动")
    moves99, _l, _p, _c = _enemy_move_case(
        long_rows, long_routes, long_bel, mid=90021,
        team_ai={700: (202, "99")}, if_stay={700: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves99],
       [(1, 2)], "202 范围 99=全图 → 走向距离 101 的我方")
    # 5) 解析异常/0/负数 → 不动（即便我方就在相邻 11）
    bel_11 = dict(chain_bel)
    bel_11[11] = 1
    for para in ("", "abc", "0", "-3"):
        rows5 = chain_rows(11)
        mv5, _l, _p, _c = _enemy_move_case(
            rows5, chain, bel_11, mid=90021, team_ai={700: (102, para)},
            if_stay={700: 0}, mission_ai=0)
        eq(mv5, [], "102 ai_content=%r 解析异常 → 不动" % para)
    # 6) 202 与 "2|750000"（后缀被第一个数字段忽略）：我方在距离 2 的 12
    rows6 = chain_rows(12)
    moves6, _l, _p, _c = _enemy_move_case(
        rows6, chain, bel_12, mid=90021,
        team_ai={700: (202, "2|750000")}, if_stay={700: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves6],
       [(10, 11)], "202 取第一个数字段范围 2（忽略 |750000）→ 走 11")
    # 7) 其它敌占点阻断唯一路径（11）→ 不可达 → 不动（范围 99 也不行）
    rows7 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=102),
        _enemy_test_row(11, belong=2, team=701, iid=2, ai=1),
        _enemy_test_row(12, belong=3),
        _enemy_test_row(13, belong=1, team_id=5),
    ]
    moves7, _l, _p, _c = _enemy_move_case(
        rows7, {10: {11}, 11: {10, 12}, 12: {11, 13}, 13: {12}},
        {10: 2, 11: 2, 12: 3, 13: 1}, mid=90021,
        team_ai={700: (102, "99"), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=0)
    eq(moves7, [], "102 唯一路径被其它敌占 → 不动")
    # 7b) 另一条可达路（10→21→22→13，距离 3）→ 绕行 21（范围 3）
    rows7b = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=102),
        _enemy_test_row(11, belong=2, team=701, iid=2, ai=1),
        _enemy_test_row(12, belong=3),
        _enemy_test_row(13, belong=1, team_id=5),
        _enemy_test_row(21, belong=3),
        _enemy_test_row(22, belong=3),
    ]
    routes7b = {10: {11, 21}, 11: {10, 12}, 12: {11, 13}, 13: {12},
                21: {10, 22}, 22: {21, 13}}
    moves7b, _l, _p, _c = _enemy_move_case(
        rows7b, routes7b,
        {10: 2, 11: 2, 12: 3, 13: 1, 21: 3, 22: 3}, mid=90021,
        team_ai={700: (102, "3"), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves7b],
       [(10, 21)], "102 沿最短可行路径绕开其它敌占点（走 21）")
    # 8) 第一跳落在我方点（距离 1 在范围内）→ 走进去触发交战并保留 team_id
    rows8 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=102),
        _enemy_test_row(11, belong=1, team_id=5),
    ]
    moves8, _l, _p, _c = _enemy_move_case(
        rows8, {10: {11}, 11: {10}}, {10: 2, 11: 1}, mid=90021,
        team_ai={700: (102, "1")}, if_stay={700: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves8],
       [(10, 11)], "102 范围 1 内相邻我方 → 走到 11 触发交战")
    eq(int(rows8[1].get("team_id") or 0), 5, "目标行保留己方 team_id")
    eq(int(rows8[1].get("enemy_team_id") or 0), 700, "目标行写入敌方队")
    eq(rows8[1].get("belong"), 1, "目标 belong 不变")


def t_enemy_ai_warning_home_multiturn():
    """102/202 以实例的出生点圈定警戒区，目标离区才逐格返回。"""
    bmod, _ = _battle_modules_a2()
    routes = {10: {11}, 11: {10, 12}, 12: {11, 13}, 13: {12, 14}, 14: {13}}
    for ai in (102, 202):
        rows = [_enemy_test_row(s, belong={10: 2, 13: 1}.get(s, 3),
                                team=700 if s == 10 else 0, iid=901 if s == 10 else 0,
                                team_id=5 if s == 13 else 0, ai=ai if s == 10 else 0)
                for s in routes]
        by_spot = dict(zip(routes, rows))
        with patch.dict(bmod._BATTLE, {
            'mission_id': 90021, 'seed': 1, 'turn': 1, 'spot_act_info': rows,
            'guard_home': {'901': 10, '902': 13},
            'ally_instances': [], 'belong': {s: r['belong'] for s, r in by_spot.items()},
        }, clear=True), patch.multiple(bmod,
            _map_spot_routes=lambda mid: routes,
            _enemy_team_ai=lambda tid: (ai, '3') if int(tid) == 700 else (1, ''),
            _enemy_team_if_stay=lambda _: 0, _mission_enemy_ai_type=lambda _: 0,
            _battle_settle_log=lambda *a, **k: None):

            def step(source, dest):
                moves = bmod._enemy_move_turn(90021, 'Mission/startEnemyTurn', persist=False)
                expected = [(901, source, dest)] if source != dest else []
                eq([(m['enemy_instance_id'], m['from_spot_id'], m['to_spot_id']) for m in moves],
                   expected, 'AI %s 每回合最多走一格，保留同一实例' % ai)
                eq([s for s, row in by_spot.items() if int(row.get('enemy_instance_id') or 0) == 901],
                   [dest])
                eq(bmod._BATTLE['guard_home']['901'], 10)
                bmod._BATTLE['turn'] += 1

            step(10, 11)
            step(11, 12)
            # 区内目标仍在 13；另一敌人同点堵住去路，回 11 则是可行的错误归位。
            blocker = by_spot[13]
            blocker.update(enemy_team_id=701, enemy_instance_id=902, enemy_ai=1)
            step(12, 12)
            step(12, 12)
            blocker.update(enemy_team_id=0, enemy_instance_id=0, enemy_ai=0, team_id=0)
            by_spot[14]['team_id'] = 5
            step(12, 11)
            step(11, 10)
            step(10, 10)


def t_enemy_ai_expand_103():
    """定案⑤：103 扩张——向最近非敌占（belong!=2）点位走一步；允许走向
    我方占的非敌占点（触发战斗）；其它敌占点既非目标也不可穿（可绕行）；
    多个最近目标由邻接升序 BFS 确定性取一跳（不随机）。"""
    ai = {800: (103, "")}
    ifs = {800: 0}
    # 1) 允许走向我方占的非敌占点（belong==1，目标行保留 team_id）
    rows = [
        _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
        _enemy_test_row(2, belong=1, team_id=3),
        _enemy_test_row(3, belong=2),
    ]
    moves, logs, persists, _c = _enemy_move_case(
        rows, {1: {2, 3}, 2: {1}, 3: {1}}, {1: 2, 2: 1, 3: 2}, mid=90021,
        team_ai=ai, if_stay=ifs, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves],
       [(1, 2)], "103 允许走向我方占的非敌占点（belong=1）")
    eq(int(rows[1].get("team_id") or 0), 3, "目标行保留己方 team_id")
    eq(int(rows[1].get("enemy_instance_id") or 0), 1, "目标行写入敌方 iid")
    eq(rows[1].get("belong"), 1, "移动不改目标 belong")
    eq(len(logs), 1, "103 移动记日志")
    eq(persists, [1], "103 移动落盘")
    # 2) 唯一通路经过其它敌占点（2）→ 不通 → 原地不动
    rows2 = [
        _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
        _enemy_test_row(2, belong=3, team=801, iid=2, ai=1),
        _enemy_test_row(3, belong=3),
    ]
    moves2, _l, _p, _c = _enemy_move_case(
        rows2, {1: {2}, 2: {1, 3}, 3: {2}}, {1: 2, 2: 3, 3: 3},
        mid=90021, team_ai={800: (103, ""), 801: (1, "")},
        if_stay={800: 0, 801: 0}, mission_ai=0)
    eq(moves2, [], "103 目标路径被其它敌占 → 不动（不穿占）")
    # 3) 绕过其它敌占点（2）走 4 → 3
    rows3 = [
        _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
        _enemy_test_row(2, belong=3, team=801, iid=2, ai=1),
        _enemy_test_row(3, belong=3),
        _enemy_test_row(4, belong=2),
    ]
    moves3, _l, _p, _c = _enemy_move_case(
        rows3, {1: {2, 4}, 2: {1, 3}, 3: {2, 4}, 4: {1, 3}},
        {1: 2, 2: 3, 3: 3, 4: 2}, mid=90021,
        team_ai={800: (103, ""), 801: (1, "")},
        if_stay={800: 0, 801: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves3],
       [(1, 4)], "103 绕行其它敌占点（1→4→3）")
    # 4) 多个最近目标行为确定（邻接升序 BFS → 2），与邻接写入顺序无关
    for i in range(2):
        rows4 = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=3),
            _enemy_test_row(3, belong=3),
        ]
        routes4 = ({1: {3, 2}, 2: {1}, 3: {1}} if i == 0
                   else {1: {2, 3}, 3: {1}, 2: {1}})
        moves4, _l, _p, _c = _enemy_move_case(
            rows4, routes4, {1: 2, 2: 3, 3: 3}, mid=90021,
            team_ai=ai, if_stay=ifs, mission_ai=0)
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4],
           [(1, 2)], "103 多最近目标确定性取最小首跳 2（第 %d 次）" % (i + 1))
    # 5) 两跳目标的等长多路：1→{2,3}→5（2/3 均 belong=2 不可当目标）→ 仍取 2
    rows5 = [
        _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
        _enemy_test_row(2, belong=2),
        _enemy_test_row(3, belong=2),
        _enemy_test_row(5, belong=3),
    ]
    moves5, _l, _p, _c = _enemy_move_case(
        rows5, {1: {3, 2}, 2: {1, 5}, 3: {1, 5}, 5: {2, 3}},
        {1: 2, 2: 2, 3: 2, 5: 3}, mid=90021,
        team_ai=ai, if_stay=ifs, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves5],
       [(1, 2)], "103 等长多路确定性取首跳 2")
    # 6) 无路 → 原地不动
    rows6 = [
        _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
        _enemy_test_row(2, belong=3),
    ]
    moves6, l6, p6, _c = _enemy_move_case(
        rows6, {1: set(), 2: set()}, {1: 2, 2: 3}, mid=90021,
        team_ai=ai, if_stay=ifs, mission_ai=0)
    eq(moves6, [], "103 无路 → 原地不动")
    eq(l6, [], "无移动不记日志")
    eq(p6, [], "无移动不落盘")


def t_enemy_ai_lock_106():
    """定案⑤ + 2026-12-21 复核修正：106 锁定按真实 5035 格式解析目标点。

    真实 5035.106 的 ai_content 形如 '<ally_team_id>:<range>'（'541400:15' /
    '6580118:15'）：首段先按本图 spot_id（兼容 '15' 直写），否则按
    5002.ally_team_id（map_spots_extra）映射到本图 ally 点；第二段正整数为
    可选最大 BFS 距离；负 token/解析失败/超范围/不在图/被其它敌占/无路 →
    原地；每回合只走一格；真实地图 11146/11359 验证 106 实例按真实数据移动。
    """
    bmod, _smod = _battle_modules_a2()
    routes = {10: {12}, 12: {10, 15}, 15: {12}, 20: {10}, 5: {20}}
    bel = {10: 2, 12: 3, 15: 3, 20: 3, 5: 3}
    # 1) 直接 spot_id 内容 "15" → 目标 15，走第一跳 12（一格）
    rows = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=106),
        _enemy_test_row(12, belong=3),
        _enemy_test_row(20, belong=3),
        _enemy_test_row(15, belong=3),
    ]
    moves, logs, persists, _c = _enemy_move_case(
        rows, routes, bel, mid=90021, team_ai={700: (106, "15")},
        if_stay={700: 0}, mission_ai=0)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves],
       [(10, 12)], "106 直接 spot_id='15' 走第一跳 12（一格，不到 15）")
    eq(len(logs), 1, "106 移动日志")
    eq(persists, [1], "106 移动落盘")
    # 2) 真实格式 '<ally_team_id>:<range>'：首段按 5002.ally_team_id 映射 ally 点
    rows2 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=106),
        _enemy_test_row(12, belong=3),
        _enemy_test_row(20, belong=3),
        _enemy_test_row(15, belong=3),
    ]
    moves2, _l, _p, _c = _enemy_move_case(
        rows2, routes, bel, mid=90021, team_ai={700: (106, "541400:15")},
        if_stay={700: 0}, mission_ai=0,
        map_spot_extras={"15": {"ally_team_id": 541400}})
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves2],
       [(10, 12)], "106 真实格式 '541400:15' 经 ally_team_id 映射 15 → 走 12")
    eq(bmod._enemy_ai_lock_goals(11146, "541400:15", {77715, 77744}),
       {77744}, "106 真实地图 11146 ally_team_id 541400 映射 77744")
    eq(bmod._enemy_ai_lock_goals(11359, "6580118:15", {68423, 68451}),
       {68423}, "106 真实地图 11359 ally_team_id 6580118 映射 68423")
    eq(bmod._enemy_ai_target_spot("-5"), 0, "106 负 token 显式拒绝")
    # 3) 解析失败 / 0 / 负数（夹具含 spot 5，不能跳到 5）→ 不动
    for para in ("", "abc", "0", "-5", "-5:15"):
        r = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=106),
            _enemy_test_row(12, belong=3),
            _enemy_test_row(15, belong=3),
            _enemy_test_row(5, belong=3),
        ]
        mv, _l, _p, _c = _enemy_move_case(
            r, routes, bel, mid=90021, team_ai={700: (106, para)},
            if_stay={700: 0}, mission_ai=0)
        eq(mv, [], "106 ai_content=%r 解析不出/非正 → 原地不动" % para)
    # 4) 第二段 range：10→15 距离 2（10-12-15）；range 1 超范围不动，15 走 12
    rows4a = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=106),
        _enemy_test_row(12, belong=3), _enemy_test_row(15, belong=3),
    ]
    moves4a, _l, _p, _c = _enemy_move_case(
        rows4a, routes, bel, mid=90021, team_ai={700: (106, "541400:1")},
        if_stay={700: 0}, mission_ai=0,
        map_spot_extras={"15": {"ally_team_id": 541400}})
    eq(moves4a, [], "106 range=1 小于距离 2 → 原地不动")
    rows4b = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=106),
        _enemy_test_row(12, belong=3), _enemy_test_row(15, belong=3),
    ]
    moves4b, _l, _p, _c = _enemy_move_case(
        rows4b, routes, bel, mid=90021, team_ai={700: (106, "541400:15")},
        if_stay={700: 0}, mission_ai=0,
        map_spot_extras={"15": {"ally_team_id": 541400}})
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves4b],
       [(10, 12)], "106 range=15 覆盖距离 2 → 走 12")
    # 5) 目标为我方梯队点 → 允许走进去触发交战并保留 team_id
    rows5 = [
        _enemy_test_row(12, belong=2, team=700, iid=12, ai=106),
        _enemy_test_row(10, belong=3),
        _enemy_test_row(15, belong=1, team_id=4),
        _enemy_test_row(20, belong=3),
    ]
    moves5, _l, _p, _c = _enemy_move_case(
        rows5, routes, {10: 3, 12: 2, 15: 1, 20: 3}, mid=90021,
        team_ai={700: (106, "541400:15")}, if_stay={700: 0}, mission_ai=0,
        map_spot_extras={"15": {"ally_team_id": 541400}})
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves5],
       [(12, 15)], "106 目标为我方点位 → 走进该点（一格）")
    eq(int(rows5[2].get("team_id") or 0), 4, "目标行保留己方 team_id")
    eq(int(rows5[2].get("enemy_team_id") or 0), 700, "目标行写入敌方队")
    eq(rows5[2].get("belong"), 1, "移动不改目标 belong")
    # 6) 目标被其它敌实例占据 → 不动
    rows6 = [
        _enemy_test_row(10, belong=2, team=700, iid=10, ai=106),
        _enemy_test_row(12, belong=3),
        _enemy_test_row(15, belong=3, team=701, iid=15, ai=1),
        _enemy_test_row(20, belong=3),
    ]
    moves6, _l, _p, _c = _enemy_move_case(
        rows6, routes, bel, mid=90021,
        team_ai={700: (106, "541400:15"), 701: (1, "")},
        if_stay={700: 0, 701: 0}, mission_ai=0,
        map_spot_extras={"15": {"ally_team_id": 541400}})
    eq(moves6, [], "106 目标被其它敌占 → 不动")
    # 7) 真实地图 11146：team 543101(ai=106, '541400:15') 在 77715，
    #    5002 ally_team_id=541400 的 ally 点 77744 相邻 → 走一格到 77744
    real_routes_11146 = bmod._map_spot_routes(11146)
    rows7 = [_enemy_test_row(77715, belong=2, team=543101, iid=77715,
                             ai=106, para="541400:15")]
    moves7, _l, _p, _c = _enemy_move_case(
        rows7, real_routes_11146, {77715: 2}, mid=11146,
        team_ai=None, if_stay=None, mission_ai=None)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves7],
       [(77715, 77744)], "真实地图 11146 106 实例走向真实 ally 点 77744")
    target7 = next((row for row in rows7
                    if int(row.get("spot_id") or 0) == 77744), None)
    eq(target7 is not None, True, "真实地图 11146 目标点行已建立")
    eq(int((target7 or {}).get("enemy_team_id") or 0), 543101,
       "11146 目标行写入真实敌队 543101")
    eq((target7 or {}).get("enemy_ai_para"), "541400:15",
       "11146 目标行保留真实 ai_content 541400:15")
    # 8) 真实地图 11359：team 6580302 在 68451（距 ally 68423 九格 <15）
    #    → 沿 5002 只走一格到 68445，不跨多格
    real_routes_11359 = bmod._map_spot_routes(11359)
    rows8 = [_enemy_test_row(68451, belong=3, team=6580302, iid=68451,
                             ai=106, para="6580118:15")]
    moves8, _l, _p, _c = _enemy_move_case(
        rows8, real_routes_11359, {68451: 3}, mid=11359,
        team_ai=None, if_stay=None, mission_ai=None)
    eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves8],
       [(68451, 68445)],
       "真实地图 11359 106 实例 68451→68445（向 ally 68423 走一格）")


def t_enemy_capture_settle_mirror():
    """定案⑥：敌方占领与己方 `_settle_spot_capture` 同逻辑镜像。

    `_enemy_capture_settle` / endEnemyTurn：先 `_merge_spot_rows`；有敌方
    单位（enemy_team_id 或 enemy_instance_id 非 0）、无己方单位、
    belong 归一后非 99/100 → belong=2 并同步 `_battle_belong()`；changed
    只记非 2→2（sid 升序）；敌我同点（碰撞）不误占；重复调用幂等；
    白天 change_belong、夜战 night_spots（全量、belong 字符串）。"""
    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []
    logs = []
    persists = []

    def patch(mod, name, value):
        saved_attrs.append((mod, name, getattr(mod, name)))
        setattr(mod, name, value)

    try:
        patch(bmod, "_battle_settle_log", lambda *a, **k: logs.append(a))
        patch(bmod, "_persist_battle", lambda: persists.append(1))
        patch(bmod, "_refresh_type5_score", lambda mid=None: 0)
        rows = [
            _enemy_test_row(10, belong=3, team=700, iid=10),
            _enemy_test_row(11, belong=2, team=701, iid=11),
            _enemy_test_row(12, belong=3, iid=55),       # 仅 iid 也算敌方单位
            _enemy_test_row(13, belong=99, team=700, iid=13),
            _enemy_test_row(14, belong=100, team=700, iid=14),
            _enemy_test_row(15, belong=1, team_id=3),
            _enemy_test_row(16, belong=3, team_id=3, team=702, iid=16),
            _enemy_test_row(17, belong=3, team=702, iid=17),
            _enemy_test_row(17, belong=1, team_id=4),    # 同点两行 → merge
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 5, "turn": 1, "seed": 1,
            "belong": {10: 3, 11: 2, 12: 3, 13: 99, 14: 100, 15: 1,
                       16: 3, 17: 3},
            "spot_act_info": rows,
        })
        changed = handlers._enemy_capture_settle(5, "Mission/endEnemyTurn")
        eq(changed, [10, 12], "只记非 2→2 且有敌方单位的点（sid 升序）")
        by_sid = {int(r.get("spot_id") or 0): r for r in rows}
        eq(by_sid[10].get("belong"), 2, "敌方点 10 belong→2")
        eq(by_sid[11].get("belong"), 2, "原本 2 的敌方点保持 2")
        eq(by_sid[12].get("belong"), 2, "仅 enemy_instance_id 的点也占领")
        eq(by_sid[13].get("belong"), 99, "belong 99 不占领")
        eq(by_sid[14].get("belong"), 100, "belong 100 不占领")
        eq(by_sid[15].get("belong"), 1, "无敌方单位的我方点不改")
        eq(by_sid[16].get("belong"), 3, "敌我同点（同一行）不误占")
        eq(int(by_sid[16].get("team_id") or 0), 3, "同点己方 team_id 保留")
        eq(int(by_sid[17].get("team_id") or 0), 4, "同点两行合并后保留 team_id")
        eq(by_sid[17].get("belong") != 2, True, "同点两行合并不误占为敌方")
        bel = battle_dict["belong"]
        eq(bel[10], 2, "_battle_belong 同步 10→2")
        eq(bel[12], 2, "_battle_belong 同步 12→2")
        eq(bel[13], 99, "_battle_belong 13 保持 99")
        eq(bel[14], 100, "_battle_belong 14 保持 100")
        eq(bel[16], 3, "_battle_belong 同点 16 不改")
        eq(bel[17], 3, "_battle_belong 同点 17 不改")
        eq(logs[-1][:5],
           ("enemy_capture", 5, "Mission/endEnemyTurn", [10, 12],
            "capture"), "enemy_capture 日志（sid 升序）")
        eq(persists, [1], "enemy_capture 落盘一次")
        # 重复调用幂等
        changed2 = handlers._enemy_capture_settle(5, "Mission/endEnemyTurn")
        eq(changed2, [], "重复调用 changed=[]")
        eq(logs[-1][:5],
           ("enemy_capture", 5, "Mission/endEnemyTurn", [], "capture"),
           "重复调用日志 spots=[]")
        eq(persists, [1, 1], "每次调用落盘")
        eq(by_sid[10].get("belong"), 2, "幂等后 10 仍为 2")
        # 白天端点：mission 5 real special_type=0 → change_belong {str: 2}
        rows_d = [
            _enemy_test_row(10, belong=3, team=700, iid=10),
            _enemy_test_row(11, belong=1, team_id=2, team=700, iid=11),
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 5, "turn": 2, "seed": 3,
            "belong": {10: 3, 11: 1}, "spot_act_info": rows_d,
        })
        logs[:] = []
        persists[:] = []
        resp = handlers.mission_end_enemy_turn("u1", {})
        eq(resp.get("change_belong"), {"10": 2},
           "白天 endEnemyTurn change_belong={同点:2, 敌点:2}")
        eq("night_spots" in resp, False, "白天不下发 night_spots")
        eq("mission_win_result" in resp, False, "endEnemyTurn 不挂胜利结果")
        eq("mission_lose_result" in resp, False, "endEnemyTurn 不挂失败结果")
        eq(rows_d[0].get("belong"), 2, "白天结算后敌点行 belong=2")
        eq(rows_d[1].get("belong"), 1, "同点己方行 belong 保持 1")
        eq(battle_dict["belong"][10], 2, "白天 _battle_belong 10→2")
        eq(battle_dict["belong"][11], 1, "白天 _battle_belong 同点仍 1")
        eq(logs[-1][:5],
           ("enemy_capture", 5, "Mission/endEnemyTurn", [10], "capture"),
           "白天 enemy_capture 日志")
        eq(len(persists), 1, "白天 endEnemyTurn 落盘一次")
        resp2 = handlers.mission_end_enemy_turn("u1", {})
        eq(resp2.get("change_belong"), {}, "重复 endEnemyTurn 幂等（无变化）")
        # 夜战端点：mission 90001 real special_type=1 → night_spots 全量
        rows_n = [
            _enemy_test_row(1308, belong=3, team=551, iid=1308),
            _enemy_test_row(1309, belong=1, team_id=1),
            _enemy_test_row(1348, belong=3, team_id=2, team=553, iid=1348),
        ]
        night_bel = {1308: 3, 1309: 1, 1310: 3, 1348: 3, 1349: 3,
                     1350: 2, 1351: 2, 1352: 2, 1353: 2}
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90001, "turn": 2, "seed": 7,
            "belong": dict(night_bel), "spot_act_info": rows_n,
        })
        logs[:] = []
        persists[:] = []
        neet = handlers.mission_end_enemy_turn("u1", {})
        eq("change_belong" in neet, False,
           "夜战 endEnemyTurn 不下发 change_belong（走 night_spots）")
        ns = neet.get("night_spots") or []
        eq(all(isinstance(x.get("belong"), str) for x in ns), True,
           "夜战 night_spots belong 必须是字符串")
        nsmap = {int(x["spot_id"]): x.get("belong") for x in ns}
        eq(nsmap.get(1308), "2", "夜战敌点 1308 结算后 belong='2'")
        eq(nsmap.get(1309), "1", "夜战我方点 1309 保持 '1'")
        eq(nsmap.get(1348), "3", "夜战敌我同点 1348 不误占（保持 '3'）")
        eq(nsmap.get(1350), "2", "夜战原有敌点保持 '2'")
        eq(battle_dict["belong"][1308], 2, "夜战 _battle_belong 1308→2")
        eq(battle_dict["belong"][1348], 3, "夜战 _battle_belong 同点不改")
        eq(logs[-1][:5],
           ("enemy_capture", 90001, "Mission/endEnemyTurn", [1308],
            "capture"), "夜战 enemy_capture 日志")
        eq(len(persists), 1, "夜战 endEnemyTurn 落盘一次")
    finally:
        for mod, name, val in reversed(saved_attrs):
            setattr(mod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_collision_battle_finish_and_endturn():
    """定案③⑥ + 碰撞结算：敌人走进我方梯队所在点后——

    · move 行 to=我方点；目标行同时保留 team_id 并写入 enemy_team_id /
      enemy_instance_id（客户端 CheckBattle 检测同点敌我并存）；
    · endEnemyTurn 不把同点强占（`_spot_has_friendly_units` 为真 → 跳过）；
    · mission_battle_finish 在敌我同点下不崩溃：
      if_enemy_die=true 清敌方字段、保留梯队行；
      if_enemy_die=false 只清己方字段、保留行与敌实例字段（2026-12-21 复核
      修复：旧「整行移除」会把同行敌实例一起删出运行时账本），归
      属留给后续 endEnemyTurn，敌实例可继续下发/移动。
    """
    bmod, smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []
    logs = []
    persists = []

    def patch(mod, name, value):
        saved_attrs.append((mod, name, getattr(mod, name)))
        setattr(mod, name, value)

    class _StubState:
        def __init__(self):
            # 结算回放/清除阵亡敌实例与真实战斗账本共用可重入锁。
            self._lock = smod.state._lock
            self.data = {"user_info": {"id": "u1", "experience": "0"},
                         "gun_with_user_info": [],
                         "fairy_with_user_info": [],
                         "mission_with_user_info": [],
                         "item_with_user_info": [],
                         "outhouse_establish_info": []}
            self.mutates = []

        def load(self):
            return self.data

        def mutate(self, fn, note=""):
            self.mutates.append(note)
            return fn(self.data)

        def ui(self, d):
            return d.setdefault("user_info", {})

        def now(self):
            return 123456

        def log_note(self, note):
            pass

    def setup_collision():
        rows = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(11, belong=1, team_id=1),
            _enemy_test_row(12, belong=3),
        ]
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90021, "turn": 1, "seed": 1,
            "belong": {10: 2, 11: 1, 12: 3},
            "spot_act_info": rows, "ally_instances": [], "team_spots": {},
        })
        patch(bmod, "_map_spot_routes",
              lambda mid: {10: {11}, 11: {10, 12}, 12: {11}})
        patch(bmod, "_enemy_team_ai",
              lambda tid: (101, "10,11") if int(tid) == 700 else (0, ""))
        patch(bmod, "_enemy_team_if_stay", lambda tid: 0)
        patch(bmod, "_mission_enemy_ai_type", lambda mid: 1)
        # 90021 在过期派生物 mission_special.json 里被误标 1；本场景按白天
        # 端点验 change_belong（与既有 t_enemy_turn_endpoints 同法 patch）。
        patch(bmod, "_mission_special_type", lambda mid: 0)
        patch(bmod, "_battle_settle_log", lambda *a, **k: logs.append(a))
        patch(bmod, "_persist_battle", lambda: persists.append(1))
        patch(bmod, "_refresh_type5_score", lambda mid=None: 0)
        moves = handlers._enemy_move_turn(90021, "Mission/startEnemyTurn")
        return rows, moves

    try:
        # ---- 场景 1：battleFinish if_enemy_die=true ----
        rows, moves = setup_collision()
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in moves], [(10, 10, 11)], "101 走进我方梯队点 11")
        m = moves[0]
        eq(set(m.keys()) >= {
            "enemy_instance_id", "squad_instance_id", "from_spot_id",
            "to_spot_id", "hp_percent", "hostage_id", "hostage_hp"}, True,
           "碰撞 move 行 7 键齐全")
        eq(m["to_spot_id"], 11, "move to=我方梯队点")
        eq(int(rows[0].get("enemy_team_id") or 0), 0, "源行敌方字段清零")
        eq(int(rows[1].get("team_id") or 0), 1, "目标行保留 team_id")
        eq(int(rows[1].get("enemy_team_id") or 0), 700, "目标行有敌方队")
        eq(int(rows[1].get("enemy_instance_id") or 0), 10, "目标行有敌方 iid")
        eq(rows[1].get("belong"), 1, "碰撞不改 belong")
        eq(battle_dict["enemy_turn_moves"],
           {"10": {"from": 10, "to": 11}}, "enemy_turn_moves 碰撞记录")
        # endEnemyTurn：同点有己方单位 → 不判敌方占领
        logs[:] = []
        persists[:] = []
        resp_end = handlers.mission_end_enemy_turn("u1", {})
        eq(resp_end.get("change_belong"), {},
           "endEnemyTurn 不把敌我同点强占")
        eq(rows[1].get("belong"), 1, "同点 belong 仍为我方 1")
        eq(battle_dict["belong"].get(11), 1, "_battle_belong 不改同点")
        eq(logs[-1][:5],
           ("enemy_capture", 90021, "Mission/endEnemyTurn", [], "capture"),
           "同点不占领：enemy_capture spots=[]")
        # battleFinish enemy_died=true：清敌字段、保留梯队行、不崩溃
        patch(smod, "_absorb_request_stats", lambda *a, **k: None)
        patch(smod, "_refresh_type5_score", lambda mid=None: 0)
        patch(smod, "_mission_exp", lambda *a, **k: {})
        patch(smod, "_mission_rank", lambda mid, ctx: 3)
        patch(smod, "_mission_row",
              lambda mid: {"win_spot_id": "0", "if_emergency": "0",
                           "coin_type": "0", "boss_team_id": "0",
                           "win_type": ""})
        patch(smod, "_mission_special_type", lambda mid: 0)
        patch(smod, "_mission_win_check3", lambda mid: (False, ""))
        patch(smod, "_mission_result", lambda mid: None)
        patch(smod, "_note_pending_surround", lambda mid: [])
        patch(smod, "_remember_mission_result", lambda *a, **k: None)
        patch(smod, "_finish_battle", lambda mid: None)
        patch(smod, "_persist_battle", lambda: persists.append(1))
        patch(smod, "_battle_settle_log", lambda *a, **k: logs.append(a))
        patch(smod, "state", _StubState())
        resp_bf = handlers.mission_battle_finish(
            "u1", {"spot_id": 11, "if_enemy_die": True, "guns": []})
        eq(int(rows[1].get("team_id") or 0), 1,
           "battleFinish 击破后保留己方 team_id")
        eq(int(rows[1].get("enemy_team_id") or 0), 0,
           "battleFinish 击破后敌字段清零")
        eq(int(rows[1].get("enemy_instance_id") or 0), 0, "击破后 iid 清零")
        eq("spot_act_info" in resp_bf, True, "battleFinish 响应含 spot_act_info")
        eq("mission_win_result" in resp_bf, False,
           "未判胜不挂 mission_win_result")
        # ---- 场景 2：battleFinish if_enemy_die=false（敌我同点败场）----
        rows2, moves2 = setup_collision()
        eq([(x["enemy_instance_id"], x["to_spot_id"]) for x in moves2],
           [(10, 11)], "第二次碰撞移动")
        eq(int(rows2[1].get("team_id") or 0), 1, "碰撞后同点行有 team_id")
        eq(int(rows2[1].get("enemy_team_id") or 0), 700, "碰撞后同点行有敌军")
        resp_bf2 = handlers.mission_battle_finish(
            "u1", {"spot_id": 11, "if_enemy_die": False, "guns": []})
        kept = [r for r in rows2 if int(r.get("spot_id") or 0) == 11]
        eq(len(kept), 1, "敌我同点败场：保留点位行（不得整行移除）")
        row11 = kept[0]
        eq(int(row11.get("team_id") or 0), 0, "败场清己方 team_id")
        eq(int(row11.get("sangvis_team_id") or 0), 0, "败场清己方 sangvis_team_id")
        eq(int(row11.get("vehicle_with_user_id") or 0), 0,
           "败场清己方 vehicle_with_user_id")
        eq(row11.get("ally_instance_ids"), [], "败场清 ally_instance_ids")
        eq(row11.get("squad_instance_ids"), [], "败场清 squad_instance_ids")
        eq(int(row11.get("enemy_team_id") or 0), 700, "败场保留同行 enemy_team_id")
        eq(int(row11.get("enemy_instance_id") or 0), 10,
           "败场保留同行 enemy_instance_id")
        eq(str(row11.get("enemy_ai_para") or ""), "10,11",
           "败场保留同行 enemy_ai_para")
        eq(battle_dict.get("lost_team_ids"), [1], "败场记 lost_team_ids")
        eq(int(battle_dict.get("enemy_kills") or 0), 0, "败场不计击杀")
        eq("spot_act_info" in resp_bf2, True, "败场 battleFinish 响应可用")
        eq([int(r.get("spot_id") or 0) for r in
            (resp_bf2.get("spot_act_info") or []) if int(r.get("spot_id") or 0) == 11],
           [11], "败场响应 spot_act_info 仍含该点行")
        # 敌实例仍在运行时账本：enemy_instance_info / night_enemy 可继续下发
        ein2 = handlers._enemy_instance_map(90021)
        eq(ein2.get("10", {}).get("spot_id"), 11,
           "败场后 enemy_instance_info 仍下发同行敌实例 iid 10")
        ne2 = {int(x["enemy_instance_id"]): x
               for x in handlers._night_enemy_rows(90021)}
        eq(10 in ne2, True, "败场后 night_enemy 仍含同行敌实例 iid 10")
        eq(ne2[10]["to_spot_id"], 11, "败场后 night_enemy 实例位置 11")
        # 归属交由后续 endEnemyTurn：无己方单位的敌点 11 → belong 2
        end2 = handlers.mission_end_enemy_turn("u1", {})
        eq(end2.get("change_belong"), {"11": 2},
           "败场后 endEnemyTurn 把敌实例所在点 11 占领为 2")
        eq(row11.get("belong"), 2, "败场后 endEnemyTurn 行 belong=2")
        eq(battle_dict["belong"].get(11), 2, "_battle_belong 同步 11→2")
        # 敌实例可继续移动：101 开放路线 "10,11" 在 11 折返到 10
        logs[:] = []
        moves3 = handlers._enemy_move_turn(90021, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
            for m in moves3], [(10, 11, 10)],
           "败场后敌实例可继续移动（11→10）")
        row10 = [r for r in rows2 if int(r.get("spot_id") or 0) == 10][0]
        eq(int(row10.get("enemy_instance_id") or 0), 10,
           "移动后敌实例落入 10 行")
        eq(int(row11.get("enemy_instance_id") or 0), 0, "源行 11 敌字段清零")
        # 普通败场（同点无敌实例）仍维持整行移除的旧行为
        rows_plain = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(12, belong=1, team_id=2),
        ]
        battle_dict["spot_act_info"] = rows_plain
        battle_dict["belong"] = {10: 2, 12: 1}
        resp_plain = handlers.mission_battle_finish(
            "u1", {"spot_id": 12, "if_enemy_die": False, "guns": []})
        eq(all(int(r.get("spot_id") or 0) != 12 for r in rows_plain), True,
           "普通败场（无同行敌实例）仍整行移除")
        eq(battle_dict.get("lost_team_ids"), [1, 2],
           "普通败场仍记 lost_team_ids")
    finally:
        for mod, name, val in reversed(saved_attrs):
            setattr(mod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_enemy_ai_night_90001_random():
    """定案①② + 真实 90001（1-1N）：5016.enemy_ai_type=-1 → 归一 2 随机；
    真实 5035 的 551/552/553 队（ai=0/if_stay=0）在 startEnemyTurn 后至少
    一个敌队移动一格，且下发的 enemy_ai/enemy_ai_para 仍是 5035 原始 0/""。"""
    bmod, smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []

    def patch(mod, name, value):
        saved_attrs.append((mod, name, getattr(mod, name)))
        setattr(mod, name, value)

    try:
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90001, "turn": 1, "seed": 1,
            "spot_act_info": [], "ally_instances": [], "team_spots": {},
        })
        rows = handlers._enemy_spot_rows(90001)
        eq(sorted({int(r.get("enemy_team_id") or 0) for r in rows}),
           [551, 552, 553], "90001 静态敌队 551/552/553")
        battle_dict["spot_act_info"] = rows
        patch(smod, "_refresh_type5_score", lambda mid=None: 0)
        patch(bmod, "_persist_battle", lambda: None)
        patch(bmod, "_battle_settle_log", lambda *a, **k: None)
        patch(bmod, "_SUMMON_ENABLED", False)
        resp = handlers.mission_start_enemy_turn("u1", {})
        moves = resp.get("enemy_move") or []
        eq(len(moves) >= 1, True, "90001 startEnemyTurn 后至少一个敌队移动")
        by_iid = {int(m["enemy_instance_id"]): m for m in moves}
        eq(1308 in by_iid, True, "实例 1308 必移动（唯一候选 1310）")
        eq((by_iid[1308]["from_spot_id"], by_iid[1308]["to_spot_id"]),
           (1308, 1310), "实例 1308 走一格到 1310")
        raw_routes = bmod._map_spot_routes(90001)
        adj = bmod._enemy_undirected_routes(raw_routes)
        for mm in moves:
            eq(mm["from_spot_id"] == mm["to_spot_id"]
               or mm["to_spot_id"] in adj.get(mm["from_spot_id"], set()),
               True, "90001 敌队每回合只走一格（邻接）")
        eq(set(resp.keys()) >= {
            "change_belong1", "change_belong2", "enemy_move", "ally_move",
            "enemy_instance_info", "ally_instance_info", "summon_enemy1",
            "night_enemy", "night_spots", "night_ally", "fairy_effect",
            "type5_score", "spot_act_info"}, True, "startEnemyTurn 响应键齐全")
        ne = resp.get("night_enemy") or []
        eq(len(ne), 5, "night_enemy 5 支敌队全量")
        eq(all(int(x.get("enemy_ai") or 0) == 0 for x in ne), True,
           "night_enemy enemy_ai 原始 0（不是有效 AI 2）")
        eq(all(str(x.get("enemy_ai_para") or "") == "" for x in ne), True,
           "night_enemy enemy_ai_para 原始空")
        ein = resp.get("enemy_instance_info") or {}
        eq(len(ein), 5, "enemy_instance_info 5 实例")
        eq(all(int(v.get("enemy_ai") or 0) == 0 for v in ein.values()), True,
           "enemy_instance_info enemy_ai 原始 0")
        sa = {int(r.get("spot_id") or 0): r
              for r in (resp.get("spot_act_info") or [])}
        eq(int(sa[1310].get("enemy_team_id") or 0), 551,
           "目标点 1310 敌方队 551")
        eq(int(sa[1310].get("enemy_instance_id") or 0), 1308,
           "目标点 1310 iid 1308")
        eq(int(sa[1310].get("enemy_ai") or 0), 0, "目标行 enemy_ai 原始 0")
        eq(str(sa[1310].get("enemy_ai_para") or ""), "", "目标行 ai_para 原始空")
        eq(sa[1310].get("belong"), 3, "startEnemyTurn 不改目标点 belong")
        eq(battle_dict["enemy_turn_moves"].get("1308"),
           {"from": 1308, "to": 1310}, "enemy_turn_moves 1308")
    finally:
        for mod, name, val in reversed(saved_attrs):
            setattr(mod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def _surround_turn(mid, spots, *, night=False, guard=0, pending=(), end_enemy=False):
    """用合成点位走实际邻接、合围、响应序列化和 battle_state 落盘。"""
    import json
    import tempfile
    from pathlib import Path

    battle, settle = _battle_modules_a2()
    rows = [_enemy_test_row(sid, own, team=700 if sid == guard else 0,
                            iid=sid if sid == guard else 0)
            for sid, own, route in spots]
    state = {"mission_id": mid, "turn": 1, "seed": 1, "spot_act_info": rows,
             "belong": {str(sid): own for sid, own, route in spots},
             "pending_spot_change": list(pending), "captured_spots": []}
    table = [(sid, own, 2, route, 0, 0) for sid, own, route in spots]
    with tempfile.TemporaryDirectory(prefix="gf_surround_", dir=active_scope().work) as tmp:
        path = Path(tmp) / "battle_state.json"
        with (patch.dict(battle._BATTLE, state, clear=True),
              patch.object(battle, "_BATTLE_STATE_PATH", path),
              patch.object(battle.state, "mutate"),
              patch.object(battle, "_battle_settle_log"),
              patch.object(battle, "_map_spots", return_value=table),
              patch.object(battle, "_mission_special_type", return_value=int(night)),
              patch.object(settle, "_mission_special_type", return_value=int(night)),
              patch.object(settle, "_mission_result", return_value=None)):
            end = None
            if end_enemy:
                end = json.loads(json.dumps(handlers.mission_end_enemy_turn("u1", {})))
            start = json.loads(json.dumps(handlers.mission_start_turn("u1", {})))
            saved = json.loads(path.read_bytes())
            eq(saved["turn"], 2, "进入第 2 回合")
            eq(saved["spot_act_info"], start["spot_act_info"], "据点行回包与落盘一致")
            eq({str(r["spot_id"]): r["belong"] for r in start["spot_act_info"]},
               saved["belong"], "据点行与归属表一致")
            eq("gf_enemy_surround" in saved, False, "补色提示不入档")
            return start, saved, end


def t_enemy_surround_day():
    """BUG-20：1-3 的 106 双侧敌占，不能等到下次增援才重绘。"""
    spots = [(99, 1, "100,102"), (100, 3, "99,101,103"), (101, 2, "100,106"),
             (102, 3, "99,103,104"), (103, 3, "102,100,105"), (104, 1, "102,105"),
             (105, 2, "104,103,107"), (106, 3, "101,107"), (107, 2, "105,106")]
    for side in (101, 107):
        control = [(sid, 3 if sid == side else own, route) for sid, own, route in spots]
        resp, saved, _ = _surround_turn(7, control)
        eq(saved["belong"]["106"], 3, "解除一侧包围后仍中立")
        for key in ("change_belong", "gf_enemy_surround", "new_spot_change"):
            eq(key in resp, False, "未合围省略 " + key)
    resp, saved, _ = _surround_turn(7, spots)
    eq(saved["belong"]["106"], 2, "106 已归敌方")
    eq(resp["change_belong"], {"106": 2}, "原生按字符串键读取整数归属")
    eq(type(resp["change_belong"]["106"]), int, "归属类型")
    eq("new_spot_change" in resp, False, "敌方合围不写特殊点位记录")
    eq(resp.get("gf_enemy_surround"), [106], "3060 回调补色点位")
    eq(type(resp["gf_enemy_surround"][0]), int, "补色列表元素类型")


def t_enemy_surround_mixed():
    """BUG-20：同回合我方 2→1、3→1，迟到占点和多个敌方合围互相隔离。"""
    import json
    spots = [(41, 1, "42,43"), (42, 2, "41"), (43, 3, "41"),
             (44, 2, "45,46,47"), (45, 3, "44"), (46, 3, "44"), (47, 1, "44")]
    resp, saved, _ = _surround_turn(90004, spots, guard=42, pending=[47])
    eq(resp["change_belong"], {"42": 1, "43": 1, "45": 2, "46": 2, "47": 1},
       "原生通道按真实阵营分发")
    eq(saved["captured_spots"], [42, 43], "仅我方合围进入判胜记录")
    eq(saved["pending_spot_change"], [], "迟到占点只消费一次")
    eq(next(r["enemy_team_id"] for r in resp["spot_act_info"] if r["spot_id"] == 42),
       0, "我方合围清除守军")
    eq([(r["spot_id"], r["belong"], r["change_belong"])
        for r in json.loads(resp["new_spot_change"])],
       [(47, 1, 1), (42, 1, 1), (43, 1, 1)], "保持既有我方记录")
    eq(resp.get("gf_enemy_surround"), [45, 46], "补色不触碰我方队列")


def t_enemy_surround_after_path_capture():
    """BUG-20：敌方先落脚 53，回合结束占领，下一回合才合围 52。"""
    spots = [(51, 2, "52"), (52, 3, "51,53"), (53, 3, "52")]
    for night in (True, False):
        start, saved, end = _surround_turn(90005, spots, guard=53, night=night,
                                           end_enemy=True)
        eq([r["belong"] for r in end["spot_act_info"]], [2, 3, 2], "敌回合只占落脚点")
        eq("gf_enemy_surround" in end, False, "路径点无需补色")
        eq(saved["belong"], {"51": 2, "52": 2, "53": 2}, "回合开始再合围")
        if night:
            eq("change_belong" in end, False, "夜战路径点走全量通道")
            for resp, middle in ((end, "3"), (start, "2")):
                eq([(r["spot_id"], r["belong"]) for r in resp["night_spots"]],
                   [(51, "2"), (52, middle), (53, "2")], "夜战全图字符串归属")
            eq("gf_enemy_surround" in start, False, "不干预夜战")
        else:
            eq(end["change_belong"], {"53": 2}, "白天敌方直接占点")
            eq(start["change_belong"], {"52": 2}, "路径点不重复下发")
            eq(start.get("gf_enemy_surround"), [52], "只补合围点")


def t_settle_mission_win_per_gun_dict():
    """A2.4：_settle_mission_win 无 battleFinish 分支必须按 per_gun dict 的
    exp 取经验（兼容旧 int），不再抛 TypeError；并正确入账 add_gun_exp/free_exp。"""
    bmod, smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = dict(battle_dict)
    saved_attrs = []
    calls = []

    class _FakeState:
        def __init__(self, data):
            self.data = data
            self.mutates = 0

        def load(self):
            return self.data

        def mutate(self, fn, note=""):
            self.mutates += 1
            return fn(self.data)

        def ui(self, d):
            return d.setdefault("user_info", {})

        def add_item(self, d, item_id, num):
            items = d.setdefault("item_with_user_info", [])
            for it in items:
                if str(it.get("item_id")) == str(item_id):
                    it["number"] = str(int(it.get("number") or 0) + int(num))
                    return it
            items.append({"id": str(9000000 + len(items)),
                          "item_id": str(item_id),
                          "number": str(num),
                          "last_recover_time": "0"})
            return items[-1]

        def next_id(self, d, key):
            return "1"

        def now(self):
            return 123456

        def log_note(self, note):
            pass

    def patch(mod, name, value):
        saved_attrs.append((mod, name, getattr(mod, name)))
        setattr(mod, name, value)

    def make_data():
        return {
            "user_info": {"id": "u1", "experience": "1000"},
            "gun_with_user_info": [
                {"id": "100", "gun_exp": "0", "gun_level": "1",
                 "life": "100", "number": "1"},
                {"id": "200", "gun_exp": "5", "gun_level": "1",
                 "life": "100", "number": "1"},
            ],
            "fairy_with_user_info": [],
            "mission_with_user_info": [],
            "item_with_user_info": [],
            "outhouse_establish_info": [],
        }

    try:
        patch(smod, "_battle_type5_score", lambda mid: None)
        patch(smod, "_mission_exp", lambda *a, **k: {})
        patch(smod, "_mission_rank", lambda mid, ctx: 3)
        patch(smod, "_mission_silver_ok", lambda *a, **k: False)
        patch(smod, "_mission_row",
              lambda mid: {"win_spot_id": "0", "if_emergency": "0",
                           "coin_type": "0", "boss_team_id": "0"})
        patch(smod, "_gun_level_by_exp", lambda exp: 7)
        patch(smod, "_quest_tick", lambda *a, **k: None)
        patch(smod, "_grant_mission_rewards", lambda *a, **k: None)
        patch(smod, "_score_prize_grant", lambda *a, **k: [])
        patch(smod, "_battle_settle_log", lambda *a, **k: calls.append(a))
        patch(smod, "_remember_mission_result", lambda *a, **k: None)
        patch(smod, "_finish_battle", lambda mid: calls.append(("finish", mid)))
        battle_dict.clear()
        battle_dict.update({
            "mission_id": 90001, "turn": 1, "seed": 1,
            "battle_gun_ids": ["100", "200"], "team_spots": {},
            "spot_act_info": [], "belong": {},
        })
        # 1) per_gun 值为 {"exp": n, "free": m} 的 dict。
        data1 = make_data()
        fake1 = _FakeState(data1)
        patch(smod, "state", fake1)
        patch(smod, "_mission_exp", lambda *a, **k: {
            "user_exp": 100, "gun_exp": 40, "fairy_exp": 60,
            "free_exp": 30,
            "per_gun": {"100": {"exp": 40, "free": 20},
                        "200": {"exp": 30, "free": 10}},
            "meta": {},
        })
        payload = handlers._settle_mission_win(
            90001, {"turn": 1, "enemydie_num": 0}, "Mission/startTurn")
        guns = {str(g["id"]): g for g in data1["gun_with_user_info"]}
        eq(guns["100"]["gun_exp"], "40", "per_gun dict exp 应加到枪经验")
        eq(guns["200"]["gun_exp"], "35", "per_gun dict exp 应加到旧经验")
        eq(guns["100"]["gun_level"], "7", "枪等级按新经验重算")
        eq(data1["user_info"]["experience"], "1100", "指挥官经验入账")
        item507 = [it for it in data1["item_with_user_info"]
                   if str(it.get("item_id")) == "507"]
        eq(str(item507[0]["number"]) if item507 else "", "30",
           "全局经验应入账 item507")
        add_rows = {int(r["gun_id"]): int(r["exp"])
                    for r in (payload.get("add_gun_exp") or [])}
        eq(add_rows, {100: 40, 200: 30}, "add_gun_exp 应按 per_gun exp")
        eq(payload.get("free_exp"), 30, "free_exp 应为实加值")
        eq(fake1.mutates, 1, "整关结算应只落盘一次")
        # 2) 兼容旧 per_gun 直接给 int 的形态。
        data2 = make_data()
        fake2 = _FakeState(data2)
        patch(smod, "state", fake2)
        patch(smod, "_mission_exp", lambda *a, **k: {
            "user_exp": 10, "gun_exp": 12, "fairy_exp": 5, "free_exp": 4,
            "per_gun": {"100": 12, "200": 3}, "meta": {},
        })
        payload2 = handlers._settle_mission_win(
            90001, {"turn": 1, "enemydie_num": 0}, "Mission/startTurn")
        guns2 = {str(g["id"]): g for g in data2["gun_with_user_info"]}
        eq(guns2["100"]["gun_exp"], "12", "旧 int per_gun 兼容 100")
        eq(guns2["200"]["gun_exp"], "8", "旧 int per_gun 兼容 200")
        eq({int(r["gun_id"]): int(r["exp"])
            for r in (payload2.get("add_gun_exp") or [])},
           {100: 12, 200: 3}, "旧 int per_gun add_gun_exp")
        eq(fake2.mutates, 1, "旧 int per_gun 也正常落盘")
    finally:
        for mod, name, val in reversed(saved_attrs):
            setattr(mod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


# ------------------------------------------------------------------ B RFB 训练完毕重复提示

def _upgrade_fake_state(data, now=1797306059):
    """B 节断言用的假 state：mutate 只改内存 data，绝不落盘真实 L1。"""
    class _FakeState:
        def __init__(self):
            self.mutates = []
            self.notes = []

        def now(self):
            return now

        def mutate(self, fn, note=""):
            self.mutates.append(note)
            return fn(data)

        def log_note(self, note):
            self.notes.append(note)

        def load(self):
            return data

        def ui(self, d):
            return d.setdefault("user_info", {})

        def add_item(self, d, item_id, num):
            items = d.setdefault("item_with_user_info", [])
            for it in items:
                if str(it.get("item_id")) == str(item_id):
                    it["number"] = str(int(it.get("number") or 0) + int(num))
                    return it
            it = {"id": str(9000000 + len(items)),
                  "item_id": str(item_id), "number": str(num),
                  "last_recover_time": "0"}
            items.append(it)
            return it
    return _FakeState()


def t_upgrade_act_type_infer():
    """B2.1：显式 type 1/2/3 优先；缺 type 旧行按非零 fairy/sangvis/gun
    id 推断 2/3/1；都无则跳过（None）。"""
    eq(handlers._upgrade_act_type({"type": "1"}), "1", "显式 type=1")
    eq(handlers._upgrade_act_type({"type": 2}), "2", "显式 type=2(int)")
    eq(handlers._upgrade_act_type(
        {"type": "3", "gun_with_user_id": "99",
         "fairy_with_user_id": "88", "sangvis_with_user_id": "77"}),
       "3", "显式 type 优先于 id 推断")
    eq(handlers._upgrade_act_type(
        {"fairy_with_user_id": "5", "sangvis_with_user_id": "6",
         "gun_with_user_id": "7"}), "2", "缺 type → fairy 非零推 2")
    eq(handlers._upgrade_act_type(
        {"fairy_with_user_id": "0", "sangvis_with_user_id": "6",
         "gun_with_user_id": "7"}), "3", "缺 type → sangvis 非零推 3")
    eq(handlers._upgrade_act_type(
        {"fairy_with_user_id": "0", "sangvis_with_user_id": "0",
         "gun_with_user_id": "7"}), "1", "缺 type → gun 非零推 1")
    eq(handlers._upgrade_act_type(
        {"fairy_with_user_id": "0", "sangvis_with_user_id": "0",
         "gun_with_user_id": "0"}), None, "缺 type 且 id 全 0 → 跳过")
    eq(handlers._upgrade_act_type({}), None, "空行 → 跳过")
    eq(handlers._upgrade_act_type(None), None, "非 dict → 跳过")


def t_settle_gun_upgrade_legacy_row():
    """B2.2/B3.1：缺 type 的旧人形行到点结算 skill1+1（或 to_level）、
    行移除；新格式行/未到点行不动；幂等；快照 RFB 9→10。"""
    import copy
    fmod = sys.modules[handlers.settle_gun_upgrade.__module__]
    saved_state = fmod.state
    try:
        old_due = {
            "user_id": "u1", "gun_with_user_id": "185661043",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "1", "fairy_with_user_id": "0",
            "end_time": "1795038699"}  # 无 type / to_level / timed
        old_due_to_level = {
            "user_id": "u1", "gun_with_user_id": "200",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "2", "fairy_with_user_id": "0",
            "end_time": "1795038699", "to_level": "7"}
        old_not_due = {
            "user_id": "u1", "gun_with_user_id": "300",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "3", "fairy_with_user_id": "0",
            "end_time": "9999999999"}
        new_fmt = {
            "user_id": "u1", "gun_with_user_id": "400",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "4", "fairy_with_user_id": "0",
            "end_time": "9999999999", "type": "1",
            "to_level": "9", "timed": "1"}
        d = {
            "user_info": {"id": "u1"},
            "gun_with_user_info": [
                {"id": "185661043", "gun_id": "172",
                 "skill1": "9", "skill2": "0", "skill3": "0"},
                {"id": "200", "gun_id": "172",
                 "skill1": "3", "skill2": "0", "skill3": "0"},
                {"id": "300", "gun_id": "172",
                 "skill1": "4", "skill2": "0", "skill3": "0"},
                {"id": "400", "gun_id": "172",
                 "skill1": "5", "skill2": "0", "skill3": "0"},
            ],
            "upgrade_act_info": [old_due, old_due_to_level,
                                 old_not_due, new_fmt],
        }
        synthetic = copy.deepcopy({"user_info": d["user_info"], "gun_with_user_info": d["gun_with_user_info"][:1],
                                   "upgrade_act_info": [old_due]})
        fmod.state = _upgrade_fake_state(d, now=1797306059)
        eq(handlers.settle_gun_upgrade(d), 2, "旧人形两行到点应结算")
        guns = {str(g["id"]): g for g in d["gun_with_user_info"]}
        eq(guns["185661043"]["skill1"], "10", "缺 to_level 旧行按 cur+1")
        eq(guns["200"]["skill1"], "7", "旧行带 to_level 按其值结算")
        eq(guns["300"]["skill1"], "4", "未到点旧行不得提前结算")
        eq(guns["400"]["skill1"], "5", "新格式未到点行不动")
        eq(d["upgrade_act_info"], [old_not_due, new_fmt],
           "已结算旧行移除；未到点/新格式行原样保留")
        # 幂等：第二次不再结算/不再变化。
        eq(handlers.settle_gun_upgrade(d), 0, "第二次 settle 返回 0")
        eq(guns["185661043"]["skill1"], "10", "重复结算不再加级")
        eq(d["upgrade_act_info"], [old_not_due, new_fmt],
           "重复结算不破坏剩余行")

        # 设备快照（深拷贝模拟，不落真实 L1）：RFB 实例 185661043 9→10。
        snap = os.path.join(ROOT, ".tmp", "dev_l1_20261215.json")
        if os.path.exists(snap):
            with open(snap, encoding="utf-8") as f:
                data = json.load(f)
        else:
            # 离线回归包只含源码和静态表，单独回放上面的合成旧行。
            print("RFB 旧行使用合成夹具，未回放设备快照")
            data = synthetic
        snap_acts = data.get("upgrade_act_info") or []
        rfb_rows = [a for a in snap_acts
                    if str(a.get("gun_with_user_id")) == "185661043"]
        eq(len(rfb_rows), 1, "快照应有 1 条 RFB 旧格式训练行")
        eq("type" in rfb_rows[0], False, "快照旧行应缺 type")
        fmod.state = _upgrade_fake_state(data, now=1797306059)
        n = handlers.settle_gun_upgrade(data)
        eq(n >= 1, True, "快照旧行应被结算")
        rfb = [g for g in data["gun_with_user_info"]
               if str(g.get("id")) == "185661043"]
        eq(len(rfb), 1, "快照应有 RFB 实例 185661043")
        eq(rfb[0].get("skill1"), "10", "快照 RFB skill1 应由 9→10")
        eq([a for a in (data.get("upgrade_act_info") or [])
            if str(a.get("gun_with_user_id")) == "185661043"], [],
           "快照 upgrade_act_info 不再含 RFB 旧行")
        eq(handlers.settle_gun_upgrade(data), 0, "快照重复结算幂等")
    finally:
        fmod.state = saved_state


def t_settle_legacy_fairy_sangvis_upgrade():
    """B2.2/B3.1：缺 type 旧妖精行（fairy_with_user_id 非 0）与旧融合势力行
    （sangvis_with_user_id 非 0）结算 skill_lv / skillN 并移除。"""
    fmod = sys.modules[handlers.settle_gun_upgrade.__module__]
    saved = []
    try:
        saved.append(("_fairy_skill_group", fmod._fairy_skill_group))
        fmod._fairy_skill_group = lambda fid: 900110
        saved.append(("_fairy_skill_max", fmod._fairy_skill_max))
        fmod._fairy_skill_max = lambda group=None: 10
        saved.append(("_sangvis_skill_max", fmod._sangvis_skill_max))
        fmod._sangvis_skill_max = lambda sid, skill=1: 10
        saved.append(("state", fmod.state))
        old_fairy = {
            "user_id": "u1", "gun_with_user_id": "0",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "1", "fairy_with_user_id": "9001",
            "end_time": "1795038699"}
        old_sangvis = {
            "user_id": "u1", "gun_with_user_id": "0",
            "sangvis_with_user_id": "9002", "skill": "2",
            "upgrade_slot": "2", "fairy_with_user_id": "0",
            "end_time": "1795038699"}
        new_fairy = {
            "user_id": "u1", "gun_with_user_id": "0",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "9", "fairy_with_user_id": "9001",
            "end_time": "9999999999", "type": "2",
            "to_level": "9", "timed": "1"}
        new_sangvis = {
            "user_id": "u1", "gun_with_user_id": "0",
            "sangvis_with_user_id": "9002", "skill": "2",
            "upgrade_slot": "9", "fairy_with_user_id": "0",
            "end_time": "9999999999", "type": "3",
            "to_level": "9", "timed": "1"}
        d = {
            "user_info": {"id": "u1"},
            "fairy_with_user_info": {
                "9001": {"id": "9001", "fairy_id": "1", "skill_lv": "3"}},
            "sangvis_with_user_info": [
                {"id": "9002", "sangvis_id": "1",
                 "skill1": "0", "skill2": "2", "skill3": "0"}],
            "upgrade_act_info": [old_fairy, old_sangvis,
                                 new_fairy, new_sangvis],
        }
        fmod.state = _upgrade_fake_state(d, now=1797306059)
        eq(handlers.settle_gun_upgrade(d), 2,
           "旧妖精/旧融合势力行都应结算")
        eq(d["fairy_with_user_info"]["9001"]["skill_lv"], "4",
           "旧妖精行 skill_lv 应 +1")
        sv = {str(r["id"]): r for r in d["sangvis_with_user_info"]}["9002"]
        eq(sv["skill2"], "3", "旧融合势力行 skill2 应 +1")
        eq(d["upgrade_act_info"], [new_fairy, new_sangvis],
           "旧妖精/融合势力行移除、新格式行保留")
        eq(handlers.settle_gun_upgrade(d), 0, "重复结算幂等")
    finally:
        for name, val in reversed(saved):
            setattr(fmod, name, val)


def t_settle_gun_upgrade_now_behavior():
    """B2.2/B3.1：settle_gun_upgrade_now 对缺 type 旧行到点触发一次
    state.mutate 落盘；第二次返回 0 且无变化；未到点不触发 mutate。"""
    fmod = sys.modules[handlers.settle_gun_upgrade_now.__module__]
    saved = []
    try:
        old = {
            "user_id": "u1", "gun_with_user_id": "9001",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "1", "fairy_with_user_id": "0",
            "end_time": "1795038699"}
        data = {
            "user_info": {"id": "u1"},
            "gun_with_user_info": [
                {"id": "9001", "gun_id": "172", "skill1": "9"}],
            "upgrade_act_info": [dict(old)],
        }
        fake = _upgrade_fake_state(data, now=1797306059)
        saved.append(("l1", fmod.l1))
        saved.append(("state", fmod.state))
        fmod.l1 = lambda d=data: d
        fmod.state = fake
        eq(handlers.settle_gun_upgrade_now(), 1, "到点旧行应返回 1")
        eq(len(fake.mutates), 1, "到点旧行应触发一次 mutate 落盘")
        eq(data["gun_with_user_info"][0]["skill1"], "10",
           "落盘后 skill1 9→10")
        eq(data["upgrade_act_info"], [], "落盘后旧行移除")
        eq(handlers.settle_gun_upgrade_now(), 0, "第二次调用返回 0")
        eq(len(fake.mutates), 1, "第二次不再 mutate")
        # 未到点旧行：返回 0、不 mutate、行原样。
        old_future = {
            "user_id": "u1", "gun_with_user_id": "9001",
            "sangvis_with_user_id": "0", "skill": "1",
            "upgrade_slot": "1", "fairy_with_user_id": "0",
            "end_time": "9999999999"}
        data2 = {
            "user_info": {"id": "u1"},
            "gun_with_user_info": [
                {"id": "9001", "gun_id": "172", "skill1": "9"}],
            "upgrade_act_info": [dict(old_future)],
        }
        fake2 = _upgrade_fake_state(data2, now=1797306059)
        fmod.l1 = lambda d=data2: d
        fmod.state = fake2
        eq(handlers.settle_gun_upgrade_now(), 0, "未到点旧行返回 0")
        eq(len(fake2.mutates), 0, "未到点不触发 mutate")
        eq(data2["upgrade_act_info"], [old_future], "未到点旧行不被改动")
    finally:
        for name, val in reversed(saved):
            setattr(fmod, name, val)


def t_upgrade_entry_filters_legacy_rows():
    """B2.2/B3.1：train.gun_finish_upgrade/gun_quick_upgrade、
    fairy._settle_fairy_upgrade、sangvis._settle_sangvis_upgrade 对缺 type
    旧行按 slot 选中并结算；新写入行仍保留 type/to_level/timed。"""
    tmod = sys.modules[handlers.gun_finish_upgrade.__module__]
    fmod = sys.modules[handlers.settle_gun_upgrade.__module__]
    famod = sys.modules[handlers._settle_fairy_upgrade.__module__]
    smod = sys.modules[handlers._settle_sangvis_upgrade.__module__]
    saved = []

    def patch(mod, name, value):
        saved.append((mod, name, getattr(mod, name)))
        setattr(mod, name, value)

    try:
        # 1) train 两个入口：缺 type 旧行按 slot 选中；其它 slot 旧行不动。
        for label, fn in (("finishUpgrade", handlers.gun_finish_upgrade),
                          ("quickUpgrade", handlers.gun_quick_upgrade)):
            data = {
                "user_info": {"id": "u1"},
                "gun_with_user_info": [
                    {"id": "9001", "gun_id": "172", "skill1": "5"},
                    {"id": "9002", "gun_id": "172", "skill1": "2"},
                ],
                "upgrade_act_info": [
                    {"user_id": "u1", "gun_with_user_id": "9001",
                     "sangvis_with_user_id": "0",
                     "fairy_with_user_id": "0", "skill": "1",
                     "upgrade_slot": "1", "end_time": "1795038699"},
                    {"user_id": "u1", "gun_with_user_id": "9002",
                     "sangvis_with_user_id": "0",
                     "fairy_with_user_id": "0", "skill": "1",
                     "upgrade_slot": "2", "end_time": "1795038699"},
                ]}
            fake = _upgrade_fake_state(data, now=1797306059)
            patch(tmod, "state", fake)
            eq(fn("u1", {"upgrade_slot": 1}), [], "%s 明文 ack []" % label)
            guns = {str(g["id"]): g for g in data["gun_with_user_info"]}
            eq(guns["9001"]["skill1"], "6", "%s 缺 type 旧行按 slot 结算" % label)
            eq(guns["9002"]["skill1"], "2", "%s 其它 slot 旧行不动" % label)
            eq([str(a.get("upgrade_slot"))
                for a in data["upgrade_act_info"]], ["2"],
               "%s 只移除被选中旧行" % label)

        # 2) fairy._settle_fairy_upgrade：缺 type 旧行按 slot 选中。
        patch(fmod, "_fairy_skill_group", lambda fid: 900110)
        patch(fmod, "_fairy_skill_max", lambda group=None: 10)
        fdata = {
            "user_info": {"id": "u1"},
            "fairy_with_user_info": {
                "9001": {"id": "9001", "fairy_id": "1", "skill_lv": "3"}},
            "upgrade_act_info": [
                {"user_id": "u1", "gun_with_user_id": "0",
                 "sangvis_with_user_id": "0", "skill": "1",
                 "upgrade_slot": "1", "fairy_with_user_id": "9001",
                 "end_time": "1795038699"},
                {"user_id": "u1", "gun_with_user_id": "0",
                 "sangvis_with_user_id": "0", "skill": "1",
                 "upgrade_slot": "2", "fairy_with_user_id": "9001",
                 "end_time": "1795038699"},
            ]}
        ffake = _upgrade_fake_state(fdata, now=1797306059)
        patch(famod, "state", ffake)
        res = handlers._settle_fairy_upgrade(fdata, 1, False)
        eq(str(res).startswith("done"), True, "fairy 旧行应结算")
        eq(fdata["fairy_with_user_info"]["9001"]["skill_lv"], "4",
           "fairy 缺 type 旧行 skill_lv 3→4")
        eq([str(a.get("upgrade_slot"))
            for a in fdata["upgrade_act_info"]], ["2"],
           "fairy 只移除 slot=1 旧行")

        # 3) sangvis._settle_sangvis_upgrade：缺 type 旧行按 slot 选中。
        patch(fmod, "_sangvis_skill_max", lambda sid, skill=1: 10)
        sdata = {
            "user_info": {"id": "u1"},
            "sangvis_with_user_info": [
                {"id": "9002", "sangvis_id": "1", "skill1": "0",
                 "skill2": "2", "skill3": "0"}],
            "upgrade_act_info": [
                {"user_id": "u1", "gun_with_user_id": "0",
                 "sangvis_with_user_id": "9002", "skill": "2",
                 "upgrade_slot": "3", "fairy_with_user_id": "0",
                 "end_time": "1795038699"},
                {"user_id": "u1", "gun_with_user_id": "0",
                 "sangvis_with_user_id": "9002", "skill": "2",
                 "upgrade_slot": "4", "fairy_with_user_id": "0",
                 "end_time": "1795038699"},
            ]}
        sfake = _upgrade_fake_state(sdata, now=1797306059)
        patch(smod, "state", sfake)
        res = handlers._settle_sangvis_upgrade(sdata, 3, False)
        eq(str(res).startswith("done"), True, "sangvis 旧行应结算")
        eq(sdata["sangvis_with_user_info"][0]["skill2"], "3",
           "sangvis 缺 type 旧行 skill2 2→3")
        eq([str(a.get("upgrade_slot"))
            for a in sdata["upgrade_act_info"]], ["4"],
           "sangvis 只移除 slot=3 旧行")

        # 4) 新写入行仍保留 type/to_level/timed。
        # 4a) 人形 Gun/skillUpgrade
        gdata = {
            "user_info": {"id": "u1"},
            "gun_with_user_info": [
                {"id": "9001", "gun_id": "172", "skill1": "5"}],
            "upgrade_act_info": []}
        patch(tmod, "state", _upgrade_fake_state(gdata, now=1000))
        patch(tmod, "_skill_train_plan",
              lambda gid, skill, cur, to: (36000, 1, {}))
        handlers.gun_skill_upgrade(
            "u1", {"gun_with_user_id": "9001", "skill": 1,
                   "upgrade_slot": 1, "to_level": 6, "if_quick": 0})
        ga = gdata["upgrade_act_info"][0]
        eq((ga.get("type"), ga.get("to_level"), ga.get("timed")),
           ("1", "6", "1"), "新人形训练行保留 type/to_level/timed")
        # 4b) 妖精 Fairy/skillUpgrade
        fdata2 = {
            "user_info": {"id": "u1"},
            "fairy_with_user_info": {
                "9001": {"id": "9001", "fairy_id": "1", "skill_lv": "3"}},
            "upgrade_act_info": []}
        patch(famod, "state", _upgrade_fake_state(fdata2, now=1000))
        patch(famod, "_fairy_skill_group", lambda fid: 900110)
        patch(famod, "_fairy_skill_max", lambda group=None: 10)
        patch(famod, "_skill_train_plan_group",
              lambda group, cur, to: (36000, 1, {}))
        handlers.fairy_skill_upgrade(
            "u1", {"fairy_with_user_id": "9001", "upgrade_slot": 1,
                   "skill_to_level": 5, "trainIfQuick": 0})
        fa = fdata2["upgrade_act_info"][0]
        eq((fa.get("type"), fa.get("to_level"), fa.get("timed")),
           ("2", "5", "1"), "新妖精训练行保留 type/to_level/timed")
        # 4c) 融合势力 Sangvis/skillUpgrade
        sdata2 = {
            "user_info": {"id": "u1"},
            "sangvis_with_user_info": [
                {"id": "9002", "sangvis_id": "1", "skill2": "2",
                 "is_locked": "0"}],
            "sangvis_team_with_user_info": [],
            "upgrade_act_info": []}
        patch(smod, "state", _upgrade_fake_state(sdata2, now=1000))
        patch(smod, "_sangvis_in_team", lambda d, key: False)
        patch(smod, "_sangvis_skill_max", lambda sid, skill=1: 10)
        patch(smod, "_sangvis_skill_plan", lambda cur, to: (36000, 1, {}))
        handlers.sangvis_skill_upgrade(
            "u1", {"sangvis_with_user_id": "9002", "skill": 2,
                   "upgrade_slot": 1, "to_level": 5, "if_quick": 0})
        sa = sdata2["upgrade_act_info"][0]
        eq((sa.get("type"), sa.get("to_level"), sa.get("timed")),
           ("3", "5", "1"), "新融合势力训练行保留 type/to_level/timed")
    finally:
        for mod, name, val in reversed(saved):
            setattr(mod, name, val)


# ------------------------------------------------------------------ 每周任务进度/活跃度（2026-12-15 规格 B1/B2）

# 固定时钟与周期结束值：与 .tmp/dev_l1_now.json 的 day/week 一致
# （2026-12-15 设备快照：day=1797350400, week=1797782400；与既有测试
# _upgrade_fake_state 默认 now=1797306059 同一时刻）。
_QUEST_NOW = 1797306059
_QUEST_DAY_END = 1797350400
_QUEST_WEEK_END = 1797782400


class _QuestFakeState:
    """任务账本/埋点断言用的假 state：mutate/load 只作用在内存 data，不落盘。"""

    WALLET_KEYS = ("mp", "ammo", "mre", "part")

    def __init__(self, data, now=_QUEST_NOW):
        self.data = data
        self._now = now
        self.mutates = []
        self.notes = []

    def now(self):
        return self._now

    def load(self):
        return self.data

    def mutate(self, fn, note=""):
        self.mutates.append(note)
        return fn(self.data)

    def ui(self, d):
        return d.setdefault("user_info", {})

    def add_item(self, d, item_id, num):
        items = d.setdefault("item_with_user_info", [])
        iid = str(item_id)
        for it in items:
            if str(it.get("item_id")) == iid:
                it["number"] = str(int(it.get("number") or 0) + int(num))
                return it
        if num > 0:
            it = {"id": str(9000000 + len(items)), "item_id": iid,
                  "number": str(num), "last_recover_time": "0"}
            items.append(it)
            return it
        return None

    def add_wallet(self, d, **kv):
        u = self.ui(d)
        ex = d.setdefault("explore_info", {})
        for k, v in kv.items():
            u[k] = str(int(u.get(k) or 0) + int(v))
            if k in self.WALLET_KEYS:
                base = (int(ex[k]) if ex.get(k) is not None
                        else int(u.get(k) or 0))
                ex[k] = str(base + int(v))

    def add_res(self, d, **kv):
        u = self.ui(d)
        for k, v in kv.items():
            u[k] = str(int(u.get(k) or 0) + int(v))

    def add_skin(self, d, skin_id):
        pass

    def log_note(self, note):
        self.notes.append(note)

    def next_id(self, d, key):
        return "1"


class _TempQuestLedger:
    """临时替换 quest 模块账本路径（绝不碰真实 data/quest_claim_ledger.json）。"""

    def __init__(self, claimed=None):
        self.claimed = claimed
        self._saved = []
        self._tmp = None
        self.mod = None

    def __enter__(self):
        import json
        import tempfile
        self._tmp = tempfile.mkdtemp(prefix="gf_quest_ledger_")
        self.mod = sys.modules[handlers._weekly_accum_value.__module__]
        for name, fname in (
                ("QUEST_CLAIM_LEDGER_FILE", "ledger.json"),
                ("QUEST_CLAIM_LEDGER_TMP", "ledger.tmp")):
            self._saved.append((name, getattr(self.mod, name)))
            setattr(self.mod, name, os.path.join(self._tmp, fname))
        if self.claimed is not None:
            with open(self.mod.QUEST_CLAIM_LEDGER_FILE, "w",
                      encoding="utf-8") as fh:
                json.dump({"claimed": self.claimed}, fh, ensure_ascii=False)
        return self.mod

    def __exit__(self, *exc):
        import shutil
        for name, val in reversed(self._saved):
            setattr(self.mod, name, val)
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
        return False


def _with_quest_claim_env(data, claimed, daily_rec, fn):
    """在临时账本/假 state/固定 daily 抽签下跑领奖路径，不写真实 L1/data。"""
    import json
    import shutil
    import tempfile
    qmod = sys.modules[handlers._weekly_accum_value.__module__]
    imod = sys.modules[handlers._quest_claim_run.__module__]
    cmod = sys.modules[handlers._quest_tick.__module__]
    tmp = tempfile.mkdtemp(prefix="gf_quest_claim_")
    saved = []

    def patch(mod, name, value):
        saved.append((mod, name, getattr(mod, name)))
        setattr(mod, name, value)

    fake = _QuestFakeState(data, _QUEST_NOW)
    try:
        patch(qmod, "QUEST_CLAIM_LEDGER_FILE",
              os.path.join(tmp, "ledger.json"))
        patch(qmod, "QUEST_CLAIM_LEDGER_TMP", os.path.join(tmp, "ledger.tmp"))
        patch(qmod, "DAILY_QUEST_STATE_FILE", os.path.join(tmp, "daily.json"))
        with open(qmod.QUEST_CLAIM_LEDGER_FILE, "w", encoding="utf-8") as fh:
            json.dump({"claimed": claimed}, fh, ensure_ascii=False)
        patch(qmod, "state", fake)
        patch(imod, "state", fake)
        patch(cmod, "state", fake)
        patch(imod, "_daily_state_get", lambda uid: daily_rec)
        return fn(fake, qmod)
    finally:
        for mod, name, val in reversed(saved):
            setattr(mod, name, val)
        shutil.rmtree(tmp, ignore_errors=True)


def t_heart_collect_hooks_on_dorm_clicks():
    """B1.2/B1.3：Dorm/receive_favor 与 Dorm/receiveSangvisFavor 成功后记
    heart_collect（5188 identity=20「收集5颗爱心」）。"""
    needle = '_quest_tick(d, "heart_collect", n=clicks)'
    for fn in (handlers.dorm_receive_favor,
               handlers.dorm_receive_sangvis_favor):
        src = inspect.getsource(fn)
        if needle not in src:
            raise AssertionError(
                "%s 没有记 %s —— 每日「收集5颗爱心」推不动"
                % (fn.__name__, needle))
        i_tick = src.find(needle)
        if not (0 <= src.find("clicks <= 0") < i_tick):
            raise AssertionError(
                "%s 的 heart_collect 未放在 clicks<=0 失败早退之后"
                % fn.__name__)
        if not (0 <= src.find('can_click"] = "0"') < i_tick):
            raise AssertionError(
                "%s 的 heart_collect 未放在收好感+can_click 清零之后"
                % fn.__name__)


def t_upgrade_and_adjust_hooks():
    """B1.5/B1.6：强化/校准类任务埋点到装备与妖精两个入口。"""
    checks = (
        (handlers.equip_eat_equip, '_quest_tick(d, "upgrade_equip")',
         "Equip/eatEquip 缺 5188 identity=11 upgrade_equip"),
        (handlers.fairy_eat_fairy, '_quest_tick(d, "upgrade_equip")',
         "Fairy/eatFairy 缺 5188 identity=11 upgrade_equip"),
        (handlers.fairy_adjust, '_quest_tick(d, "adjust_equip")',
         "Fairy/adjust 缺 5188 identity=10 adjust_equip"),
        (handlers.gun_eat_gun, '_quest_tick(d, "upgrade_value")',
         "Gun/eatGun 缺 5188 identity=9 upgrade_value"),
        (handlers.fairy_develop, '_quest_tick(d, "upgrade_value"',
         "Fairy/develop 缺 5188 identity=9 upgrade_value"),
    )
    for fn, needle, why in checks:
        if needle not in inspect.getsource(fn):
            raise AssertionError(why)
    gun_src = inspect.getsource(handlers.gun_eat_gun)
    if '_quest_tick(d, "eat")' not in gun_src:
        raise AssertionError("Gun/eatGun 拆条后丢了 eat 埋点")


def t_borrow_friend_team_and_rescue_hooks():
    """B1.7：好友支援梯队（5188 identity=17）与救援人形（5188 identity=3）。"""
    borrow = inspect.getsource(handlers._bump_borrow_team_today)
    needle = '_quest_tick(d, "borrow_friend_team")'
    if needle not in borrow:
        raise AssertionError("_bump_borrow_team_today 缺 borrow_friend_team")
    if not (0 <= borrow.find('fi["borrow_team_today"] = str(cur + 1)')
            < borrow.find(needle)):
        raise AssertionError(
            "_bump_borrow_team_today 的 tick 未放在日限内计数之后")
    rescue = inspect.getsource(handlers.mission_save_hostage)
    needle_r = 'state.mutate(lambda d: _quest_tick(d, "rescue")'
    if needle_r not in rescue:
        raise AssertionError(
            "mission_save_hostage 缺 rescue 埋点（5188 identity=3）")
    if not (0 <= rescue.find("if hid not in hs:")
            < rescue.find("hs.append(hid)")
            < rescue.find(needle_r)):
        raise AssertionError(
            "mission_save_hostage 的 rescue 未放在新增 hostage_id 分支")


def t_vehicle_component_hooks():
    """B1.10/B1.11：5828 identity=5 get_vehicle_component 两个来源。"""
    train_src = inspect.getsource(handlers._automission_settle)
    needle = '_quest_tick(d, "get_vehicle_component", n=comp_made)'
    if needle not in train_src:
        raise AssertionError(
            "_automission_settle 缺按组件行数计数的 get_vehicle_component")
    if not (0 <= train_src.find("_new_component_row(")
            < train_src.find("comp_made += 1")
            < train_src.find(needle)):
        raise AssertionError(
            "_automission_settle 的 get_vehicle_component 未按新建组件行累计")
    if 'if comp_made:' not in train_src:
        raise AssertionError("_automission_settle 没有 comp_made 非零才 tick")
    daily_src = inspect.getsource(handlers._daily_grant_component)
    if '_quest_tick(d, "get_vehicle_component")' not in daily_src:
        raise AssertionError(
            "_daily_grant_component 缺 get_vehicle_component（灰域组件）")
    if not (0 <= daily_src.find("_new_component_row(")
            < daily_src.find('_quest_tick(d, "get_vehicle_component")')):
        raise AssertionError(
            "_daily_grant_component 的 tick 未放在组件行落账之后")


def t_simulation_coin_mission_and_sangvis_combat_hooks():
    """B1.8/B1.9：模拟作战（5188 identity=13）与融合演习的周模拟作战
    （5189 identity=7 combat_simulation）。"""
    for fn in (handlers._simulation_grant, handlers._trial_sweep):
        src = inspect.getsource(fn)
        c_old = '_quest_tick(d, "combat_simulation"'
        c_new = '_quest_tick(d, "coin_mission"'
        if c_old not in src or c_new not in src:
            raise AssertionError(
                "%s 缺 combat_simulation/coin_mission 埋点" % fn.__name__)
        if not (0 <= src.find(c_old) < src.find(c_new)):
            raise AssertionError(
                "%s 的 coin_mission 未放在 combat_simulation 之后"
                % fn.__name__)
    sang = inspect.getsource(handlers.sangvis_duplicate_battlefinish)
    if '_quest_tick(d, "combat_simulation")' not in sang:
        raise AssertionError(
            "sangvis_duplicate_battlefinish 缺 5189 identity=7 combat_simulation")
    if sang.count('_quest_tick(d, "combat_simulation")') != 1:
        raise AssertionError("融合演习 combat_simulation 埋点应只在成功首胜分支一次")
    if not (0 <= sang.find('_quest_tick(d, "sangvis_exercise")')
            < sang.find('_quest_tick(d, "combat_simulation")')):
        raise AssertionError(
            "融合演习 combat_simulation 未与 sangvis_exercise 同处记")


def t_settle_mission_win_normal_kills_hook():
    """B1.7：_settle_mission_win 用 ctx.enemydie_num 记 win_normal/win_enemy
    （5188/5189 identity=1「消灭 N 个普通单位」），不再每场胜利固定 +1，
    也不再由资源关触发模拟作战（coin_mission 改在 defense.py）。"""
    src = inspect.getsource(handlers._settle_mission_win)
    for needle in (
        '_mi_int(ctx or {}, "enemydie_num", 0)',
        'normal_kills = max(0, kills - (1 if boss_killed else 0))',
        '_quest_tick(d, "win_normal", n=normal_kills)',
        '_quest_tick(d, "win_enemy", n=normal_kills)',
        'win_keys = ["mission"]',
    ):
        if needle not in src:
            raise AssertionError("_settle_mission_win 缺少 %s" % needle)
    if 'win_keys.append("coin_mission")' in src:
        raise AssertionError(
            "_settle_mission_win 仍把资源关胜利当作模拟作战记 coin_mission")
    if "coin_mission" in src:
        raise AssertionError(
            "_settle_mission_win 不应再出现 coin_mission（模拟作战埋点已迁 defense.py）")
    if '["win_normal", "win_enemy"' in src:
        raise AssertionError(
            "_settle_mission_win 仍把 win_normal/win_enemy 当每场胜利泛键")
    if "boss_killed" not in src:
        raise AssertionError("_settle_mission_win 没有 boss_killed 布尔")


def t_settle_mission_win_kill_count_behavior():
    """B1.7 行为：按 enemydie_num 记 win_normal/win_enemy n，击杀 BOSS 时
    普通击杀数减 1；boss 未击杀时 win_boss 不记；coin_mission 永不记。"""
    import contextlib
    import io
    smod = sys.modules[handlers._settle_mission_win.__module__]

    class _FS:
        def __init__(self, data):
            self.data = data
            self.mutates = 0

        def load(self):
            return self.data

        def mutate(self, fn, note=""):
            self.mutates += 1
            return fn(self.data)

        def ui(self, d):
            return d.setdefault("user_info", {})

        def add_item(self, d, item_id, num):
            items = d.setdefault("item_with_user_info", [])
            for it in items:
                if str(it.get("item_id")) == str(item_id):
                    it["number"] = str(int(it.get("number") or 0) + int(num))
                    return it
            if num > 0:
                items.append({"id": str(9000000 + len(items)),
                              "item_id": str(item_id),
                              "number": str(num),
                              "last_recover_time": "0"})
                return items[-1]
            return None

        def next_id(self, d, key):
            return "1"

        def now(self):
            return _QUEST_NOW

        def log_note(self, note):
            pass

    def run_case(ctx, mrow, killed):
        data = {
            "user_info": {"id": "u1", "experience": "1000"},
            "gun_with_user_info": [
                {"id": "100", "gun_exp": "0", "gun_level": "1",
                 "life": "100", "number": "1"}],
            "fairy_with_user_info": [],
            "mission_with_user_info": [],
            "item_with_user_info": [],
            "outhouse_establish_info": [],
            "battle_exp_log": {},
        }
        fake = _FS(data)
        saved = []
        ticks = []

        def patch(mod, name, val):
            saved.append((mod, name, getattr(mod, name)))
            setattr(mod, name, val)

        try:
            patch(smod, "state", fake)
            patch(smod, "_battle_type5_score", lambda mid: None)
            patch(smod, "_mission_exp", lambda *a, **k: {
                "user_exp": 0, "gun_exp": 0, "fairy_exp": 0, "free_exp": 0,
                "per_gun": {}, "meta": {}})
            patch(smod, "_mission_rank", lambda mid, ctx: 3)
            patch(smod, "_mission_silver_ok", lambda *a, **k: False)
            patch(smod, "_mission_row", lambda mid: mrow)
            patch(smod, "_gun_level_by_exp", lambda exp: 7)
            patch(smod, "_quest_tick",
                  lambda *a, **k: ticks.append(
                      (tuple(x for x in a if isinstance(x, str)),
                       k.get("n"))))
            patch(smod, "_grant_mission_rewards", lambda *a, **k: None)
            patch(smod, "_score_prize_grant", lambda *a, **k: [])
            patch(smod, "_battle_settle_log", lambda *a, **k: None)
            patch(smod, "_remember_mission_result", lambda *a, **k: None)
            patch(smod, "_finish_battle", lambda mid: None)
            patch(smod, "_BATTLE", {
                "mission_id": 90001, "turn": 1, "seed": 1,
                "battle_gun_ids": ["100"], "team_spots": {},
                "spot_act_info": [], "belong": {},
                "killed_enemy_teams": killed})
            with contextlib.redirect_stdout(io.StringIO()):
                handlers._settle_mission_win(
                    90001, ctx, "Mission/startTurn")
            return list(ticks)
        finally:
            for mod, name, val in reversed(saved):
                setattr(mod, name, val)

    mrow = {"win_spot_id": "0", "if_emergency": "0", "coin_type": "5",
            "boss_team_id": "222", "type5_score": "0"}
    got = run_case({"turn": 1, "enemydie_num": 5}, mrow, [222])
    eq(got, [(("mission", "win_boss"), None),
             (("win_normal",), 4), (("win_enemy",), 4)],
       "击杀 BOSS 时普通击杀应扣 1（5-1=4），且记 win_boss")
    got2 = run_case({"turn": 1, "enemydie_num": 5}, mrow, [])
    eq(got2, [(("mission",), None),
              (("win_normal",), 5), (("win_enemy",), 5)],
       "BOSS 未击杀时普通击杀=5，不记 win_boss")
    got3 = run_case({"turn": 1, "enemydie_num": 1}, mrow, [222])
    eq(got3, [(("mission", "win_boss"), None)],
       "击杀数 1 且为 BOSS 时 normal_kills=0，不应 tick win_normal/win_enemy")


def t_weekly_accum_value_rules():
    """B3.3a：_weekly_accum_value 跨周 0 / 键缺失按账本基线 / 键存在取值。"""
    claimed = {
        "daily": {"4": {"time": _QUEST_NOW},
                  "8": {"time": _QUEST_NOW}},
        "weekly": {"2": {"time": _QUEST_NOW}},
    }
    with _TempQuestLedger(claimed):
        d_old = {"quest_progress": {
            "week": _QUEST_WEEK_END - 86400, "daily": {}, "weekly": {},
            "weekly_accum": 55}}
        eq(handlers._weekly_accum_value(d_old, _QUEST_NOW), 0,
           "跨周应返回 0（即使 weekly_accum 有旧值）")
        eq(handlers._weekly_accum_baseline(_QUEST_NOW), 50,
           "基线应为 40×1 weekly + 5×2 daily = 50")
        d_missing = {"quest_progress": {
            "week": _QUEST_WEEK_END, "daily": {}, "weekly": {}}}
        eq(handlers._weekly_accum_value(d_missing, _QUEST_NOW), 50,
           "首次部署缺 weekly_accum 键应回账本基线 50")
        d_present = {"quest_progress": {
            "week": _QUEST_WEEK_END, "daily": {}, "weekly": {},
            "weekly_accum": 55}}
        eq(handlers._weekly_accum_value(d_present, _QUEST_NOW), 55,
           "键存在应返回账本值 55")
        d_bad = {"quest_progress": {
            "week": _QUEST_WEEK_END, "daily": {}, "weekly": {},
            "weekly_accum": "bad"}}
        eq(handlers._weekly_accum_value(d_bad, _QUEST_NOW), 0,
           "坏值应返回 0")
        eq(handlers._weekly_accum_value({}, _QUEST_NOW), 0,
           "无 quest_progress 应返回 0")


def t_weekly_accum_apply_claim_sync_item():
    """B3.3c 纯函数部分：领奖后 weekly_accum 增加（每日+5/每周+40），
    item 10605 的 number 被同步为新累计值；另一件 10606 不动。"""
    claimed = {
        "daily": {"4": {"time": _QUEST_NOW},
                  "8": {"time": _QUEST_NOW}},
        "weekly": {"2": {"time": _QUEST_NOW}},
    }
    with _TempQuestLedger(claimed):
        data = {
            "user_info": {"id": "2184747"},
            "item_with_user_info": [
                {"id": "1", "item_id": "10605", "number": "255",
                 "last_recover_time": "0"},
                {"id": "2", "item_id": "10606", "number": "1815",
                 "last_recover_time": "0"}],
            "quest_progress": {
                "day": _QUEST_DAY_END, "week": _QUEST_WEEK_END,
                "daily": {}, "weekly": {}},
        }
        qmod = sys.modules[handlers._weekly_accum_value.__module__]
        saved_state = qmod.state
        qmod.state = _QuestFakeState(data, _QUEST_NOW)
        try:
            new1 = handlers._weekly_accum_apply_claim(
                data, _QUEST_NOW, 5)
            eq(new1, 55, "首次缺失基线 50 + 每日 5 = 55")
            eq(data["quest_progress"]["weekly_accum"], 55, "weekly_accum 写回 55")
            eq(handlers._weekly_accum_item_num(data), 55,
               "item 10605 应从历史 255 同步为 55")
            eq(str(data["item_with_user_info"][0]["number"]), "55",
               "item 10605 number 字符串应为新累计值")
            eq(str(data["item_with_user_info"][1]["number"]), "1815",
               "item 10606 不应被改动")
            new2 = handlers._weekly_accum_apply_claim(
                data, _QUEST_NOW, 40)
            eq(new2, 95, "再领一条每周任务 +40 = 95")
            eq(handlers._weekly_accum_item_num(data), 95,
               "item 10605 应同步为 95")
        finally:
            qmod.state = saved_state


def t_weekly_blocks_and_row_accumulation():
    """B3.3b：_weekly_block / _weekly_row 的 weekly_accumulation 等于
    str(_weekly_accum_value(d)) 而不是硬编码 "0"。"""
    claimed = {
        "daily": {"4": {"time": _QUEST_NOW},
                  "8": {"time": _QUEST_NOW}},
        "weekly": {"2": {"time": _QUEST_NOW}},
    }
    with _TempQuestLedger(claimed):
        data = {
            "user_info": {"id": "2184747"},
            "quest_progress": {
                "day": _QUEST_DAY_END, "week": _QUEST_WEEK_END,
                "daily": {}, "weekly": {}},
        }
        qmod = sys.modules[handlers._weekly_accum_value.__module__]
        saved_state = qmod.state
        qmod.state = _QuestFakeState(data, _QUEST_NOW)
        try:
            val = handlers._weekly_accum_value(data)
            eq(val, 50, "缺键基线值 50")
            block = handlers._weekly_block(data, "2184747", _QUEST_WEEK_END)
            row = handlers._weekly_row(data, "2184747", _QUEST_WEEK_END)
            eq(block.get("weekly_accumulation"), str(val),
               "_weekly_block weekly_accumulation 应等于 str(值)")
            eq(row.get("weekly_accumulation"), str(val),
               "_weekly_row weekly_accumulation 应等于 str(值)")
            if block.get("weekly_accumulation") == "0":
                raise AssertionError("_weekly_block 仍发硬编码 0")
            data["quest_progress"]["weekly_accum"] = 55
            eq(handlers._weekly_accum_value(data), 55, "键存在值 55")
            eq(handlers._weekly_block(
                data, "2184747", _QUEST_WEEK_END).get("weekly_accumulation"),
               "55", "_weekly_block 应发 55")
            eq(handlers._weekly_row(
                data, "2184747", _QUEST_WEEK_END).get("weekly_accumulation"),
               "55", "_weekly_row 应发 55")
        finally:
            qmod.state = saved_state


def t_daily_weekly_claim_handlers_response_int():
    """B3.3c 领奖端到端（临时账本+假 state）：每日领 20 从基线 50→55、
    每周领 1 从基线 50→90；响应顶层 weekly_accumulation 为 int 新累计值，
    weekly 块为字符串值，item 10605 同步；重复请求幂等仍回当前总数。"""
    claimed = {
        "daily": {"4": {"time": _QUEST_NOW},
                  "8": {"time": _QUEST_NOW}},
        "weekly": {"2": {"time": _QUEST_NOW}},
    }
    daily_rec = {"day": _QUEST_DAY_END,
                 "list": [1, 4, 8, 11, 12, 16, 20, 21],
                 "counts": [0] * 8, "refreshed": []}

    data_d = {
        "user_info": {"id": "2184747"},
        "item_with_user_info": [
            {"id": "1", "item_id": "10605", "number": "255"},
            {"id": "2", "item_id": "10606", "number": "1815"}],
        "quest_progress": {
            "day": _QUEST_DAY_END, "week": _QUEST_WEEK_END,
            "daily": {"heart_collect": 5}, "weekly": {}},
    }

    def run_daily(fake, qmod):
        resp = handlers.index_accomplish_daily_quest(
            "2184747", {"daily_quest_id": 20})
        eq(type(resp.get("weekly_accumulation")), int,
           "日领取响应 weekly_accumulation 必须是 int")
        eq(resp.get("weekly_accumulation"), 55,
           "基线 50 + 每日一条 5 = 55（不得因账本先落盘变 60）")
        eq(fake.data["quest_progress"]["weekly_accum"], 55,
           "L1 weekly_accum 应写 55")
        eq(handlers._weekly_accum_item_num(fake.data), 55,
           "item 10605 应同步为 55")
        resp2 = handlers.index_accomplish_daily_quest(
            "2184747", {"daily_quest_id": 20})
        eq(type(resp2.get("weekly_accumulation")), int,
           "重复领取响应 weekly_accumulation 仍须是 int")
        eq(resp2.get("weekly_accumulation"), 55,
           "重复领取应回当前总数 55（差值 0）")

        eq(handlers._bp_current_pt(fake.data), 5, '跨期不登录直接日常领奖仅入账一次')
        eq(fake.data['battlepass_pt_base']['46'], '1815', '领奖前快照余额')

    data_d['battlepass_with_user'] = [{'battlepass_id': '45', 'is_expired': '0'}]
    with patch.dict(os.environ, {'GF_BP_NOW': '2026-12-28 12:00:00'}):
        _with_quest_claim_env(data_d, claimed, daily_rec, run_daily)

    data_w = {
        "user_info": {"id": "2184747"},
        "item_with_user_info": [
            {"id": "1", "item_id": "10605", "number": "0"}],
        "quest_progress": {
            "day": _QUEST_DAY_END, "week": _QUEST_WEEK_END,
            "daily": {}, "weekly": {"win_normal": 50}},
    }

    def run_weekly(fake, qmod):
        resp = handlers.index_accomplish_weekly_quest(
            "2184747", {"weekly_quest_id": 1})
        eq(type(resp.get("weekly_accumulation")), int,
           "周领取响应 weekly_accumulation 必须是 int")
        eq(resp.get("weekly_accumulation"), 90,
           "基线 50 + 每周一条 40 = 90")
        eq(resp.get("weekly", {}).get("weekly_accumulation"), "90",
           "weekly 块 weekly_accumulation 应为字符串 90")
        eq(fake.data["quest_progress"]["weekly_accum"], 90,
           "L1 weekly_accum 应写 90")
        eq(handlers._weekly_accum_item_num(fake.data), 90,
           "item 10605 应同步为 90")
        resp2 = handlers.index_accomplish_weekly_quest(
            "2184747", {"weekly_quest_id": 1})
        eq(type(resp2.get("weekly_accumulation")), int,
           "重复周领取响应仍须是 int")
        eq(resp2.get("weekly_accumulation"), 90,
           "重复周领取应回当前总数 90")

    _with_quest_claim_env(data_w, claimed, daily_rec, run_weekly)


def t_all_quests_claim_handler_response_int():
    """B3.3c：accomplishAllQuests 顶层 weekly_accumulation 为 int 新累计值
    （每日 +5、每周 +40 合计 45），item 10605 同步。"""
    daily_rec = {"day": _QUEST_DAY_END,
                 "list": [1, 4, 8, 11, 12, 16, 20, 21],
                 "counts": [0] * 8, "refreshed": []}
    data = {
        "user_info": {"id": "2184747"},
        "item_with_user_info": [
            {"id": "1", "item_id": "10605", "number": "0"}],
        "quest_progress": {
            "day": _QUEST_DAY_END, "week": _QUEST_WEEK_END,
            "daily": {"heart_collect": 5}, "weekly": {"win_boss": 1}},
    }

    def run(fake, qmod):
        resp = handlers.index_accomplish_all_quests("2184747", {})
        eq(type(resp.get("weekly_accumulation")), int,
           "一键全领顶层 weekly_accumulation 必须是 int")
        eq(resp.get("weekly_accumulation"), 45,
           "一键全领 每日 5 + 每周 40 = 45")
        eq(fake.data["quest_progress"]["weekly_accum"], 45,
           "L1 weekly_accum 应写 45")
        eq(handlers._weekly_accum_item_num(fake.data), 45,
           "item 10605 应同步为 45")

    _with_quest_claim_env(data, {"daily": {}, "weekly": {}},
                          daily_rec, run)


def t_quest_ensure_period_cross_week_reset():
    """B3.3d/B1.1：_quest_ensure_period 跨周把 weekly_accum 归 0 并把
    item 10605 number 置 "0"（10606 不动）；跨日重置 daily；同周不补键；
    _quest_tick 先 ensure 再累加。"""
    eq(handlers._quest_period_ends(_QUEST_NOW),
       (_QUEST_DAY_END, _QUEST_WEEK_END), "固定时钟周期端点")
    d = {
        "quest_progress": {
            "day": _QUEST_DAY_END,
            "week": _QUEST_WEEK_END - 7 * 86400,
            "daily": {"x": 1}, "weekly": {"y": 2},
            "weekly_accum": 50},
        "item_with_user_info": [
            {"id": "1", "item_id": "10605", "number": "255"},
            {"id": "2", "item_id": "10606", "number": "1815"}],
    }
    rec, day_ok, week_ok = handlers._quest_ensure_period(d, _QUEST_NOW)
    eq((day_ok, week_ok), (True, False), "仅跨周时 day_ok=True/ week_ok=False")
    eq(rec["day"], _QUEST_DAY_END, "跨周不清 day")
    eq(rec["daily"], {"x": 1}, "仅跨周时 daily 桶保留")
    eq(rec["week"], _QUEST_WEEK_END, "week 更新为本周结束")
    eq(rec["weekly"], {}, "跨周 weekly 桶清空")
    eq(rec["weekly_accum"], 0, "跨周 weekly_accum 归 0")
    eq(str(d["item_with_user_info"][0]["number"]), "0",
       "跨周 item 10605 number 置 0")
    eq(str(d["item_with_user_info"][1]["number"]), "1815",
       "跨周不清 item 10606")

    d2 = {
        "quest_progress": {
            "day": _QUEST_DAY_END - 86400,
            "week": _QUEST_WEEK_END - 7 * 86400,
            "daily": {"a": 1}, "weekly": {"b": 2},
            "weekly_accum": 30},
        "item_with_user_info": [
            {"item_id": "10605", "number": "255"}],
    }
    rec2, day_ok2, week_ok2 = handlers._quest_ensure_period(d2, _QUEST_NOW)
    eq((day_ok2, week_ok2), (False, False), "跨日+跨周都重置")
    eq(rec2["daily"], {}, "跨日 daily 桶清空")
    eq(rec2["weekly"], {}, "跨周 weekly 桶清空")
    eq(rec2["weekly_accum"], 0, "跨周 weekly_accum 归 0")
    eq(str(d2["item_with_user_info"][0]["number"]), "0",
       "跨周 item 10605 置 0")

    d3 = {"quest_progress": {
        "day": _QUEST_DAY_END, "week": _QUEST_WEEK_END,
        "daily": {"z": 2}, "weekly": {"w": 1}}}
    rec3, day_ok3, week_ok3 = handlers._quest_ensure_period(d3, _QUEST_NOW)
    eq((day_ok3, week_ok3), (True, True), "同周期不应重置")
    eq("weekly_accum" in rec3, False,
       "首次部署缺键不在此补键（留给基线回推）")
    eq(rec3["daily"], {"z": 2}, "同周期 daily 保留")
    eq(rec3["weekly"], {"w": 1}, "同周期 weekly 保留")

    cmod = sys.modules[handlers._quest_ensure_period.__module__]
    saved_state = cmod.state
    cmod.state = _QuestFakeState({"user_info": {}}, _QUEST_NOW)
    try:
        d4 = {
            "quest_progress": {
                "day": _QUEST_DAY_END,
                "week": _QUEST_WEEK_END - 7 * 86400,
                "daily": {}, "weekly": {},
                "weekly_accum": 50},
            "item_with_user_info": [
                {"item_id": "10605", "number": "255"}],
        }
        handlers._quest_tick(d4, "heart_collect", n=3)
        eq(d4["quest_progress"]["weekly_accum"], 0,
           "_quest_tick 跨周应先 ensure 归 0")
        eq(d4["item_with_user_info"][0]["number"], "0",
           "_quest_tick 跨周应先 ensure 清 item 10605")
        eq(d4["quest_progress"]["daily"].get("heart_collect"), 3,
           "_quest_tick 跨周后 daily 累加 3")
        eq(d4["quest_progress"]["weekly"].get("heart_collect"), 3,
           "_quest_tick 跨周后 weekly 累加 3")
    finally:
        cmod.state = saved_state


# ------------------------------------------------------------------ 制造、商城和人形成长

def _player():
    """仅在内存中操作。保留实际钱包、道具和任务记账逻辑。"""
    return {"user_info": dict(id="42", max_equip_build_slot="3",
                              mp="5000", ammo="5000", mre="5000", part="5000"),
            "item_with_user_info": [{"item_id": str(i), "number": "5"}
                                    for i in (2, 3, 9)]}


def _memory_player(d):
    import state
    return patch.multiple(state, load=lambda: d, mutate=lambda fn, note="": fn(d),
                          log_note=lambda msg: None)


def t_equip_partial_accounting():
    """3 个槽里妖精占一个，请求 5 件时只滚 2 次单件配方，回包仍须有 5 项。"""
    from handlers_impl import train, common
    per = dict(mp=10, ammo=20, mre=30, part=0)
    for quick in (0, 1):
        d = _player()
        d["_fairy_build_pending"] = {"3": "21"}
        with _memory_player(d), patch.object(train, "roll_equip_id", return_value=1) as roll:
            resp = handlers.equip_develop_multi("42", dict(per, build_multi=5, build_quick=quick))
            eq([c.kwargs["costs"] for c in roll.call_args_list], [per, per])
            for k, v in per.items():
                eq(d["explore_info"][k], str(5000 - 2 * v))
                eq(d["user_info"][k], d["explore_info"][k])
            eq(common._item_num(d, 2), 3)
            eq(common._item_num(d, 3), 5 - 2 * quick)
            eq(d["quest_progress"]["daily"]["develop_equip"], 2)
            if quick:
                eq(len(d["equip_with_user_info"]), 2)
                eq([bool(r.get("equip_with_user")) for r in resp], [True, True, False, False, False])
                eq(d["_equip_build_pending"], {})
            else:
                eq([r["slot"] for r in resp["equip_ids"]], [1, 5, 0, 0, 0])
                eq(len(resp["equip_with_user_add_list"]), 2)
                handlers.equip_develop_multi("42", dict(per, build_multi=2))
                eq(common._item_num(d, 2), 3, "无空槽不得扣费")
                eq(roll.call_count, 2)


def t_fairy_zero_cost_component():
    """妖精合法配方可含零值，负值及槽不足时整单拒绝。"""
    from handlers_impl import fairy, common
    d = _player()
    req = dict(mp=10, ammo=20, mre=30, part=0)
    with _memory_player(d), patch.object(fairy, "roll_fairy_id", return_value=1) as roll:
        handlers.fairy_develop("42", dict(req, part=-1))
        handlers.fairy_develop("42", dict(req, build_multi=4))
        eq(roll.call_count, 0)
        handlers.fairy_develop("42", req)
        eq(roll.call_count, 1)
        eq(common._item_num(d, 2), 4)
        eq(d["user_info"]["mp"], "4990")


def t_mall_no_test_offer():
    """即使旧客户端仍缓存测试商品，两条购买路径也不能扣钻发卡。"""
    from handlers_impl import shop
    import event_control
    d = _player()
    goods = [{"id": "24", "type": "1", "item_ids": "2-1", "gemprice": "10"}]
    with patch.multiple(shop, ui=lambda: d["user_info"], l1=lambda: d,
                        stc=lambda name: goods, max_cost_list=lambda: [],
                        _bp_pt_view=lambda data: {}), \
            patch.multiple(event_control, active_shop_rows=lambda: [],
                           active_shop_row_by_id=lambda mid: None), \
            patch.object(shop.state, "mutate", side_effect=AssertionError("测试商品触发写盘")):
        rows = handlers.mall_static_tables("42", {})["mall_list"]
        eq([r["id"] for r in rows.values()], ["24"])
        for buy in (handlers.mall_gem_to_giftbag, handlers.mall_gem_to_item):
            eq(buy("42", {"mall_id": 980043})["status"], 0)


def _quick_buy_case(resource, gems, grants=None, error=""):
    """用网关检查 506 钻石报价、双钱包和失败零提交。"""
    import state
    d = _player()
    d["user_info"].update(gem=str(gems), gem_pay="999")
    d["explore_info"] = {k: d["user_info"][k] for k in state.WALLET_KEYS}
    with _isolated_player(d), patch.object(state, "save", wraps=state.save) as save:
        if error:
            with _no_factory_writes(state):
                _gateway_request(state, 'Mall/quickBuyResource', {'resource': resource}, error)
            save.assert_not_called()
        else:
            _gateway_request(state, "Mall/quickBuyResource", {"resource": resource}, ack=True)
            eq(save.call_count, int(bool(grants)), "成交只提交一次；全零不得写盘")
            amounts = json.loads(resource) if isinstance(resource, str) else resource
            d["user_info"]["gem"] = str(gems - sum(int(amounts[k]) for k in grants))
            for k, n in grants.items():
                for wallet in ("user_info", "explore_info"):
                    d[wallet][k] = str(int(d[wallet][k]) + n)
        eq(state.load(), d, "重读钻石、付费钻与双钱包")


def t_quick_buy_resource():
    """BUG-17 请求各项为钻石数，整百临界值要按客户端单精度修正。"""
    _quick_buy_case({"part": 403}, 4468, {"part": 1116})
    _quick_buy_case({"ammo": 190, "mre": 190, "part": 344}, 724,
                    {"ammo": 1582, "mre": 1582, "part": 952})
    _quick_buy_case('{"mp":100,"part":100}', 200, {'mp': 832, 'part': 276})
    _quick_buy_case(dict(mp=1, ammo=100, mre=190, part=403), 694,
                    dict(mp=8, ammo=832, mre=1582, part=1116))
    _quick_buy_case({'mp': 1, 'part': 0}, 500, {'mp': 8})
    _quick_buy_case({'part': '+100', 'mre': 100.0, 'unused': 0}, 500, {'part': 276, 'mre': 832})
    for zero in (0, '0', None, ''):
        _quick_buy_case({'mp': 0, 'unused': zero}, 500, {})


def t_quick_buy_resource_reject():
    """差一钻即使有 gem_pay 也不能成交。异常请求不能被部分接受。"""
    _quick_buy_case({"part": 403}, 402, error="钻石不足。")
    for bad in (None, {}, [], 'bad', '[]', {'ammo': 1, 'mp': -1},
                {'part': '-5'}, {'mre': 1.5}, {'mp': True}, {'unknown': False}, {'ammo': 1, 'gem': 2},
                {'mre': float('nan')}, {'mp': float('inf')}, {'part': 2 ** 31}):
        _quick_buy_case(bad, 500, error='分配的钻石数量无效。')


def _operation_case(request, level, gain):
    """合成主档走后勤网关，按实际 STC 推进时钟，每次都从磁盘核对。"""
    import json
    import tempfile
    from pathlib import Path
    from urllib.parse import urlencode
    import gfserver
    import state
    from handlers_impl import common, shop

    d = _player()
    d["user_info"]["lv"] = str(level)
    d["explore_info"] = {k: "5000" for k in state.WALLET_KEYS}
    session = os.urandom(16).hex()
    h = gfserver.Handler.__new__(gfserver.Handler)
    h._send = lambda code, body, *args: (code, body)

    def send(action, params):
        form = urlencode({"uid": "42", "outdatacode": gfserver.gfcrypto.encode_bytes(
            json.dumps(params), session)})
        code, body = h.serve_gateway("/index.php/1000Operation/" + action, {}, form.encode())
        eq(code, 200)
        eq(body[:1], "#", action)
        return json.loads(gfserver.gfcrypto.decode(body[1:], session))

    op, count = request["operation_id"], request["exec_num"]
    finish = {"operation_id": op}
    with tempfile.TemporaryDirectory() as td, \
            patch.multiple(state, L1_FILE=Path(td, "l1.json"), L1_TMP=Path(td, "l1.tmp"),
                           L1_LOG=Path(td, "changes.log")), \
            patch.multiple(common, L1_FILE=state.L1_FILE, _cache={}), \
            patch.multiple(gfserver, LOG_DIR=td, sign_of=lambda uid: session), \
            patch.object(gfserver, "logline"), patch.object(state, "now", return_value=1798044364) as now, \
            patch.object(shop, "_quest_tick", wraps=shop._quest_tick) as tick:
        state.save(d)
        if count > 1:
            send("startOperation", {"team_id": 2, "operation_id": 5, "exec_num": 1})
        others = state.load().get("operation_act_info", [])
        start = send("startOperation", request)
        active = state.load()
        eq(start, {"operation_act_info": active["operation_act_info"], "user_info": d["user_info"]})
        row = start["operation_act_info"][-1]
        eq([row[k] for k in ("team_id", "operation_id", "exec_num", "start_time")],
           list(map(str, (request["team_id"], op, count, now.return_value))))
        eq(tick.call_count, 0)
        now.return_value += int(shop._operation_stc_row(op)["duration"]) * count + 1
        result = send("finishOperation", finish)
        settled = state.load()
        eq(settled["operation_act_info"], others, "只移除本次后勤")
        for wallet in ("user_info", "explore_info"):
            eq([settled[wallet][k] for k in state.WALLET_KEYS],
               [str(5000 + n) for n in gain], wallet)
        for period in ("daily", "weekly"):
            eq(settled["quest_progress"][period]["operation"], 1, period)
        eq(type(result), list, "结算根必须是数组")
        eq(result, [{"item_id": "0", "big_success": 0}] * count, "每轮一个普通成功结果")
        for item in result:
            eq(type(item["big_success"]), int, "大成功标志用整数")
        for _ in range(16):
            eq(send("finishOperation", finish), [], "已移除的任务不再返回奖励轮次")
            eq(state.load(), settled, "重试不得改动余额、任务进度或其他队伍")
        if others:
            eq(send("abortOperation", {"operation_id": 5}), [])
            settled["operation_act_info"] = []
            for wallet in ("user_info", "explore_info"):
                for k, n in zip(state.WALLET_KEYS, (10, 32, 16, 0)):
                    settled[wallet][k] = str(int(settled[wallet][k]) + n)
            eq(state.load(), settled, "中止按已完成批次结算，不计任务")
        eq(tick.call_count, 1)
        eq(tick.call_args.args[1:], ("operation",))


def t_finish_operation():
    """BUG-12 第二梯队代号 5 结算 17 次，仅第一次可加资源和任务次数。"""
    _operation_case({"team_id": 2, "operation_id": 5, "max_level": 3, "exec_num": 1},
                    8, (10, 30, 15, 0))


def t_finish_operation_batches():
    """三轮逐轮取整，等级封顶，保留另一梯队直至单独中止。"""
    _operation_case({"team_id": 4, "operation_id": 3, "exec_num": 3},
                    152, (2943, 2943, 2943, 816))


def t_finish_operation_rounding():
    """等级 5 时 1200 × 1.005 必须得到 1206，避免浮点截断少发。"""
    _operation_case({"team_id": 3, "operation_id": 4, "exec_num": 1},
                    5, (0, 1206, 804, 753))


def t_gun_exp_fallback():
    """四档配置缺失、空段、坏值、短表均保持档位，经验表也缺时仍可结算。"""
    from handlers_impl import common, factory
    rows = [dict(lv=i, exp=10) for i in range(1, 120)]
    for tier, level in enumerate((100, 110, 115, 120)):
        for config in ("", "bad", "0", ",".join(["10"] * tier),
                       ",".join(["10"] * tier + ["", "20"])):
            gun = dict(gun_exp="0", gun_level="1", if_modification=tier, life="0")
            with patch.object(common, "stc", side_effect=lambda name: rows if name == "gun_exp_info" else []), \
                    patch.object(common, "_game_config_str", return_value=config):
                eq(common._advance_gun_exp(gun, 5000), (level - 1) * 10)
                eq(gun["gun_level"], str(level))
                eq(common._advance_gun_exp(gun, 1), 0)
    with patch.object(common, "stc", side_effect=FileNotFoundError):
        gun = dict(gun_exp="0", gun_level="1")
        eq(common._advance_gun_exp(gun, 99999999), factory.GUN_EAT_MAX_EXP)
        gun["gun_exp"] = "99999999"
        eq(common._advance_gun_exp(gun, 5), 0)
        eq(gun["gun_exp"], "99999999")


def t_gun_feed_invalid_growth():
    """强化配置异常时四维、经验、素材和胶囊一同保持不变。"""
    import copy
    from handlers_impl import common
    d = _player()
    d["gun_with_user_info"] = [dict(id="1", gun_id="1", gun_level="20", gun_exp="30"),
                               dict(id="2", gun_id="2", gun_exp="20")]
    before = copy.deepcopy(d)
    gtype = dict(id=1, basic_attribute_pow=1, basic_attribute_rate=1,
                 basic_attribute_hit=1, basic_attribute_dodge=1)
    for bad in ("", "a,b,c,d", "1,2,3", "1,2,0,4", "nan,2,3,4"):
        def cfg(name, default=""):
            if name == "dodge_grow":
                return bad
            return "1,1,1,0" if name.endswith("_grow") else default
        with _memory_player(d), patch.object(common, "_game_config_str", cfg), \
                patch.object(common, "_gun_5005", return_value=[1] * 31), \
                patch.object(common, "stc", side_effect=lambda name: [gtype] if name == "gun_type_info" else []):
            handlers.gun_eat_gun("42", {"gun_with_user_id": 1, "item9_num": 1, "food": [2]})
            eq(d, before, "失效配置 %r" % bad)


def t_login_mission_repair():
    """不同账号、百行以上的旧档也补关。仅缺邮件时按任务识别，已发过的不重复。"""
    from handlers_impl import battle_settle as bs, common
    missions = {str(i): dict(id=i, campaign=1, sub=i-4, if_emergency=0, duplicate_type=0)
                for i in (5, 6, 7)}
    idx = {(1, 0, i-4): i for i in (5, 6, 7)}
    rewards = [dict(type="medal1-0-1-1", identity="1", gun_id="29"),
               dict(type="medal1-0-1-2", identity="2", gun_id="27")]
    mails = []
    for uid in ("42", "43"):
        d = {"user_info": {"id": uid}, "mission_with_user_info": [
            {"mission_id": str(i), "win_counter": int(i == 5)} for i in [5] + list(range(200, 305))]}
        with _memory_player(d), patch.multiple(
                bs, l1=lambda: d, _mission_index=lambda: missions, _main_story_index=lambda: idx,
                stc=lambda name: rewards, mails_content=lambda: mails, _save_mails=lambda: None), \
                patch.object(common, "stc", return_value=rewards), \
                patch.dict(common._cache, {"mails": (0, mails)}):
            eq(handlers.settle_mission_unlocks_now(), 2)
            eq(mails[-1]["user_id"], uid)
            eq(mails[-1]["gun_id"], "29")
            eq((mails[-1]["type"], mails[-1]["sub_id"]), ("10", "1"),
               "首通奖励由主线任务页识别，不能归入普通邮件")
            eq(handlers.settle_mission_unlocks_now(), 0)
            # 1-2 已通关且 1-3 已解锁，只有第二封奖励缺失。
            bs._mission_user_row(d, 6)["win_counter"] = "1"
            bs._mission_user_row(d, 7)
            eq(handlers.settle_mission_unlocks_now(), 1)
            eq(mails[-1]["gun_id"], "27")
            d.pop("main_quest_mailed")
            eq(handlers.settle_mission_unlocks_now(), 0, "只剩邮箱记录时不重发")
            eq(handlers.settle_mission_unlocks_now(), 0)
            # 旧档中可能只剩图鉴和人形，无法确认历史奖励来源，登录不补同一人形。
            d.pop("main_quest_mailed")
            d["user_info"]["gun_collect"] = "29"
            d["gun_with_user_info"] = [{"gun_id": "27"}]
            with patch.object(bs, "mails_content", return_value=[]):
                eq(handlers.settle_mission_unlocks_now(), 0)
    eq(len(mails), 4)


def t_mission_key_schema_for_new_account():
    """新号空 mission-key 表补静态零值骨架；已有计数不覆盖，不抄老号进度。"""
    from handlers_impl import battle_settle as bs
    fake = {"columns": ["drop_mission_key", "open_mission_keys"],
            "rows": [["0,0,10051", "10092:1"], [0, "10051:2"],
                     ["bad", ""]]}
    d = {"mission_key_with_user_info": {}}
    with _memory_player(d), patch.object(bs, "stc", return_value=fake), \
            patch.object(bs, "l1", lambda: d):
        eq(handlers.settle_mission_key_schema_now(), 4)
        eq(d["mission_key_with_user_info"],
           {"1": "0", "2": "0", "10051": "0", "10092": "0"},
           "只从静态钥匙列取值，全部计零")
        eq(handlers.settle_mission_key_schema_now(), 0, "已有骨架不重写")
        d["mission_key_with_user_info"]["10051"] = "17"
        eq(handlers.settle_mission_key_schema_now(), 0)
        eq(d["mission_key_with_user_info"]["10051"], "17", "正常老号计数不动")
        # 真实官方样本 的导出是 []，也必须只补零值骨架，不能留空。
        d["mission_key_with_user_info"] = []
        eq(handlers.settle_mission_key_schema_now(), 4, "真实导出空数组也迁移")
        eq(d["mission_key_with_user_info"]["10051"], "0")
        d["mission_key_with_user_info"]["10051"] = "17"
        eq(handlers.settle_mission_key_schema_now(), 0, "数组迁移后已有计数不动")
        d.pop("mission_key_with_user_info")
        eq(handlers.settle_mission_key_schema_now(), 4, "缺失也按空表迁移")


def t_resource_manual_marker():
    """小型内存 tar：基础和增量不能落标记，同次解包只保留原先非空文件。"""
    import io
    import tarfile
    import tempfile
    import fetch_resources as fetch
    from pathlib import Path

    def extract(dest, members, allow=None, protected=None):
        blob = io.BytesIO()
        with tarfile.open(fileobj=blob, mode='w') as tf:
            for name, data in members:
                entry = tarfile.TarInfo(name)
                if data is None:
                    entry.type = tarfile.DIRTYPE
                    tf.addfile(entry)
                else:
                    entry.size = len(data)
                    tf.addfile(entry, io.BytesIO(data))
        blob.seek(0)
        with tarfile.open(fileobj=blob, mode='r|') as tf:
            return fetch.extract_into(tf, dest, lambda _: None, allow=allow, protected=protected)

    bundle_name = 'b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab'
    with tempfile.TemporaryDirectory(prefix='resource_marker_', dir=active_scope().work) as folder:
        root = Path(folder)
        cdn = root / 'data/cdn'
        dest = cdn / 'android3060'
        dest.mkdir(parents=True)
        mark = root / '.keep-local-resources'
        manifest = cdn / 'ResConfigLocal'
        bundle = dest / bundle_name
        manifest.write_bytes(b'local manifest')
        bundle.write_bytes(b'')
        mark.touch()  # 测试模拟用户手工放置，不是生产路径。
        keep = fetch._local_resources_to_keep(root)
        eq(keep, frozenset({manifest}))
        eq(extract(dest, [(bundle_name, b'base')], protected=keep), (1, 4))
        members = [('data/cdn/ResConfigLocal', b'fresh'), ('data/cdn/android3060/' + bundle_name, b'extra')]
        eq(extract(root, members, fetch.extra_member_allowed, keep), (1, 5))
        eq((manifest.read_bytes(), bundle.read_bytes()), (b'local manifest', b'extra'))
        mark.unlink()
        eq(extract(root, members, fetch.extra_member_allowed), (2, 10))
        eq((manifest.read_bytes(), bundle.read_bytes()), (b'fresh', b'extra'))
        for destination, allow, names in (
            (dest, None, ('.keep-local-resources', 'nested/.keep-local-resources/file')),
            (root, fetch.extra_member_allowed, ('.keep-local-resources', 'data/cdn/.keep-local-resources/file')),
        ):
            for name in names:
                for data in (b'archive', None):
                    try:
                        extract(destination, [(name, data)], allow)
                    except fetch.FetchError as exc:
                        eq('保留标记' in str(exc), True)
                    else:
                        raise AssertionError('归档不得生成标记文件或同名目录')
                    eq(list(destination.rglob('.keep-local-resources')), [])
        eq(fetch._keep_marker_part('.KEEP-LOCAL-RESOURCES. '), True)
        eq(fetch._keep_marker_part('.keep-local-resources:stream'), True)
        try:
            fetch.safe_name(mark.name)
        except ValueError:
            pass
        else:
            raise AssertionError('自定义分卷名不得落地保留标记')


def t_get_resource_in_mail_alias():
    """安卓 Index/getResourceInMail 与 getMailResource 是同一业务，均需识别。"""
    from handlers_impl import battle_settle as bs
    eq(handlers.HANDLERS.get("Index/getResourceInMail"),
       handlers.HANDLERS.get("Index/getMailResource"), "两个客户端路由名都注册")
    from handlers_impl import common
    mail = {'id': '7100', 'type': '1', 'if_received': '0', 'if_read': '0', 'item_ids': '45-2'}
    routes = (('Index/getResourceInMail', 'mail_with_user_id'),
              ('Index/getMailResource', 'mail_id'))
    for order in (routes, routes[::-1]):
        with (_isolated_player({'user_info': {'id': '7101'}, 'item_with_user_info': []}, [mail]) as state,
              patch.object(bs, '_grant_mail', wraps=bs._grant_mail) as grant,
              patch.object(bs.state, 'save', wraps=bs.state.save) as save):
            for route, field in order:
                out = handlers.dispatch(route, '7101', {field: '7100'})
                eq(handlers._item_num(out, 45), 2, '回包实领道具')
                eq(handlers._item_num(state.load(), 45), 2, '读回实领两件且不重复')
                eq(out['mail_list']['7100']['if_received'], '1')
                common._cache.clear()  # 再次请求从已保存的邮件读入。
                eq(bs.mails_content()[0]['if_received'], '1')
            grant.assert_called_once()
            eq(str(grant.call_args.args[1]['id']), '7100')
            eq(save.call_count, 1, '两路别名共用幂等账本')


def t_main_mail_claim_once():
    """主线单领、重试、全领和重新拉取不能再显示已领任务，也不能重复入账。"""
    from handlers_impl import battle_settle as bs, common
    for bulk in (False, True):
        main = {"id": "1", "type": "10", "if_received": "0", "if_read": "1"}
        normal = {"id": "2", "type": "1", "if_received": "1"}
        legacy = {"id": "3", "type": "1", "remark": "local_main_3", "if_received": 1}
        mails = [main, normal, legacy]
        d = {"user_info": {}}
        def grant(data, mail):
            mail["if_received"] = "1"
            return True
        with (_isolated_player(d, mails),
              patch.object(bs, "_settle_mail_path"),
              patch.object(bs, "_grant_mail", side_effect=grant) as reward):
            eq(bs.get_mail_list("42", {}), [main, normal])
            req = {"mail_with_user_id": "1"}
            first = bs.quick_get_resource_in_mails if bulk else bs.get_mail_resource
            for result in (first("42", req), bs.get_mail_resource("42", req),
                           bs.quick_get_resource_in_mails("42", {})):
                eq(result["index_getmaillist"], [normal])
                eq(result["list"], [normal])
                eq(result["mail_list"], {"2": normal})
            common._cache.clear()
            eq(bs.get_mail_list("42", {}), [normal])
            eq(reward.call_count, 1)
            stored = common.mails_content()
            eq(len(stored), 3)
            eq(next(m["if_received"] for m in stored if m["id"] == "1"), "1")


def t_claimed_medal_mail_is_removed():
    """type=2 成就邮件领奖后须从邮件表移除，否则首页全量列表反复触发奖励弹窗。"""
    from handlers_impl import battle_settle as bs
    def make_mail():
        return {"id": "7100", "type": "2", "if_received": "0",
                "if_read": "0"}

    # 奖励函数成功时必须返回 true，否则调用方会把成功的 None 当失败。
    mail = make_mail()
    eq(bs._grant_mail_inner({}, mail), True, "_grant_mail_inner 成功应返回 True")
    eq((mail["if_received"], mail["if_read"]), ("1", "1"),
       "领奖同时写已领/已读")

    # 单封领取：成功后 type=2 从共享邮件表移除；普通邮件留在表里。
    for typ, remains in (("2", False), ("14", True)):
        m = make_mail()
        m["type"] = typ
        mails = [m]
        with patch.object(bs, "mails_content", side_effect=lambda: mails), \
                patch.object(bs, "_grant_mail",
                             side_effect=lambda d, x: (x.update(
                                 {"if_received": "1", "if_read": "1"}) or True)), \
                patch.object(bs, "_save_mails"), \
                patch.object(bs, "_mail_result", return_value={"ok": True}), \
                patch.object(bs.state, "save"), \
                patch.object(bs.state, "load", return_value={}), \
                patch.object(bs.state, "log_note"):
            handlers.HANDLERS["Index/getResourceInMail"](
                "7101", {"mail_with_user_id": "7100"})
        eq(bool(mails), remains, "type=%s 领后是否保留" % typ)

    # 一键领取同样要清掉成功领取的 type=2，不能在遍历时漏掉后续普通邮件。
    medal = make_mail()
    normal = make_mail()
    normal.update({"id": "2", "type": "14"})
    mails = [medal, normal]
    def grant(d, x):
        x["if_received"] = "1"
        x["if_read"] = "1"
        return True
    with patch.object(bs, "mails_content", side_effect=lambda: mails), \
            patch.object(bs, "_grant_mail", side_effect=grant), \
            patch.object(bs, "_save_mails"), \
            patch.object(bs, "_mail_result", return_value={"ok": True}), \
            patch.object(bs.state, "save"), \
            patch.object(bs.state, "load", return_value={}), \
            patch.object(bs.state, "log_note"):
        handlers.HANDLERS["Index/quickGetResourceInMails"]("7101", {})
    eq([x["id"] for x in mails], ["2"], "一键领取后只留普通邮件")


def t_auto_gun_exp():
    """1-1 自律三次，指挥官 15，单编制三人合计 480。"""
    from handlers_impl import train
    row = {"experience": 5, "expect_gun_level": 3}
    def gain(slot, links=1, teams=1):
        gun = {"location": str(slot), "gun_level": "1", "number": str(links)}
        return train._automission_gun_exp(row, gun, 3, teams)
    eq([gain(i) for i in (1, 2, 3)], [180, 150, 150])
    eq(gain(2, links=2), 225)
    eq(gain(1, teams=2), 90)


def t_guide_build_rewards():
    """新号前置。按 5069 实际列发契约，开工计次，完成和重试不重复统计。"""
    import achievement_system as ach
    rows = {int(r[0]): r for r in ach._table()}
    for rid, expected in ((48, "4-1"), (55, "1-1"), (69, "3-1,4-1")):
        eq(ach._new_mail(rows[rid], "42", 1, rid)["item_ids"], expected)
    eq(ach._new_mail(rows[97], "42", 1, 97)["gun_id"], "25")
    cases = [
        ("Gun/developGun", {"gun_id": 5}, 1),
        ('Gun/developGun', {'gun_id': 0}, None),
        ('Gun/quickDevelop', {'gun_id': 5}, None),
        ("Gun/finishDevelop", {"gun_with_user_add": {"gun_id": "5"}}, 0),
        ("Gun/developMulti", {"gun_ids": [5, 9]}, 2),
        ("Gun/developMultiGun", {"gun_ids": [{"id": 5}, {"id": 0}]}, 1),
        ("Gun/developMultiGun", [{"gun_with_user_add": {"gun_id": "5"}},
                                 {"gun_with_user_add": {"gun_id": "0"}}], 1),
        ("Gun/wishGunDevelop", {"develop_result": [{"gun_id": 5}]}, 1),
    ]
    for route, response in (("Gun/wishGunDevelop", {"_wish_error": "busy"}),
                            ("Mission/teamMove", {"result": False, "error": "failed"}),
                            ("Dorm/giftToGun", {"status": 0})):
        with patch.object(ach, "_sync") as sync:
            ach.after_request(route, "42", {}, response)
            sync.assert_not_called()
    for route, response, expected in cases:
        with patch.object(ach, "_sync") as sync:
            ach.after_request(route, "42", {}, response)
            if expected is None:
                sync.assert_not_called()
            else:
                sync.assert_called_once()
                eq(sync.call_args.args[2].get('develop_gun', 0), expected, route)


def t_achievement_side_effect_boundaries():
    import achievement_system as ach
    from handlers_impl import common, shop
    for bad in (None, 1, 'broken', {'rewarded_ids': [None, []]}):
        d = {'user_info': {'id': '42'}, '_achievement_meta': bad,
             'achievement_progress': {'accomplish_achievement_ids': '1', 'develop_gun': '3'}}
        with _isolated_player(d) as state, _no_factory_writes(state):
            p, added = ach.on_home('42')
            eq((p['accomplish_achievement_ids'], p['develop_gun'], added), ('1', '3', []))
            eq(handlers.dispatch('Index/achievement', '42', {}), p)
            eq(common.mails_content(), [])
    d = {'user_info': {'id': '42', 'gem': '500', 'maxgun': '100'}}
    with _isolated_player(d) as state:
        with patch.object(state, 'save', wraps=state.save) as saves:
            _gateway_request(state, 'Mall/quickBuyResource', {'resource': {'mp': 0}}, ack=True)
            ach.after_request('Other/read', '42', {}, {'status': 1})
            ach.after_request('Battlepass/getAllBonus', '42', {}, {'free_bonus': {}, 'paid_bonus': {}})
            ach.after_request('Index/getResourceInMail', '42', {}, {'user_info': {'id': '42'}})
            ach.after_request('Mall/gemToMax', '42', {}, {'status': 0})
            saves.assert_not_called()
            eq(state.load(), d)
            eq(common.mails_content(), [])
        with patch.object(shop, 'max_cost_list', return_value=[{'max_type': '1', 'step': '10', 'cost': '10'}]):
            _gateway_request(state, 'Mall/gemToMax', {'type': 1, 'num': 1}, ack=True)
        saved = state.load()
        eq(saved['user_info']['maxgun'], '110')
        eq(saved['user_info']['gem'], '490')
        eq(saved['achievement_progress']['user_id'], '42')


def t_gift_achievement_commit():
    """两条正常送礼回包无 status；领取库存后置只认已提交响应，重试不发信。"""
    import achievement_system as ach
    from handlers_impl import common

    rejection = '赠送失败，请检查目标的好感、经验上限和礼物数量。'
    for route, entity, id_key, gift_id, favor, delta in (
            ('Dorm/giftToGun', 'gun', 'gun_id', 1, '950000', 50000),
            ('Dorm/giftToSangvis', 'sangvis', 'sangvis_id', 400001, '500000', 0)):
        rows_key = entity + '_with_user_info'
        row = {'id': '1001', id_key: '20', 'favor': favor,
               entity + '_level': '1', entity + '_exp': '0'}
        d = {'user_info': {'id': '42'}, rows_key: [row],
             'gift_with_user_info': [{'item_id': str(gift_id), 'number': '1'}]}
        req = {entity + '_with_user_id': '1001', 'item_id': gift_id, 'num': 1}
        with _isolated_player(d) as state:
            ach.on_home('42')
            before_mail = list(common.mails_content())
            mail_path = common._MAIL_PATH
            with _no_factory_writes(state), patch.object(ach, '_sync', wraps=ach._sync) as sync:
                for response in ({'status': 1}, {'add_favor': 1, 'all_favorup_' + entity: [row]}):
                    ach.after_request(route, '42', req, response)
                _gateway_request(state, route, dict(req, num=2), rejection)
                sync.assert_not_called()
            eq(common.mails_content(), before_mail)
            with patch.object(ach, '_sync', wraps=ach._sync) as sync:
                response = _gateway_request(state, route, req)
                sync.assert_called_once_with('42', route, {})
            eq('status' in response or 'achievement_inventory_changed' in response, False)
            eq(response['add_favor'], delta)
            eq(response['all_favorup_' + entity], [{entity + '_with_user_id': 1001,
                                                   'favor_afteradd': int(favor) + delta}])
            saved = state.load()
            eq(saved[rows_key][0]['favor'], str(int(favor) + delta))
            eq([g for g in saved['gift_with_user_info'] if int(g['number']) > 0], [])
            if entity == 'gun':
                eq(saved['achievement_progress']['favor100_gun'], '1')
                eq(saved['achievement_progress']['different_skin'], '1')
                eq('1' in saved['skin_with_user_info'], True)
                prior_ids = {m['id'] for m in before_mail}
                new_mails = [m for m in common.mails_content() if m['id'] not in prior_ids]
                eq(sorted((m['type'], m['sub_id']) for m in new_mails), [('2', '303'), ('2', '377')])
            else:
                eq((response['sangvis_exp'], saved[rows_key][0]['sangvis_exp']), (3000, '3000'))
            mail_bytes = mail_path.read_bytes()
            with _no_factory_writes(state), patch.object(ach, '_sync', wraps=ach._sync) as sync:
                _gateway_request(state, route, req, rejection)
                sync.assert_not_called()
            eq(mail_path.read_bytes(), mail_bytes, '拒单重试不重写邮件表')


def t_achievement_engine_official_flow():
    """官方成就协议：存量不回退、阈值完成一次、type2发奖邮件、幂等。"""
    import json as _json
    import tempfile
    from pathlib import Path
    import state as _state
    import achievement_system as ach
    from handlers_impl import common as _common
    uid = "990099"
    with tempfile.TemporaryDirectory(prefix="gf_ach_reg_") as td:
        t = Path(td)
        l1p, mailp = t / "l1.json", t / "mail.json"
        d = {"user_info": {"id": uid, "lv": "1", "experience": "0",
                           "mp": "2000", "ammo": "2000", "mre": "2000",
                           "part": "2000", "gem": "0", "core": "0"},
             "gun_with_user_info": [], "mission_with_user_info": [],
             "explore_info": {}}
        l1p.write_text(_json.dumps(d, ensure_ascii=False), encoding="utf-8")
        mailp.write_text("[]", encoding="utf-8")
        with patch.object(_state, "L1_FILE", l1p), \
                patch.object(_state, "L1_TMP", t / "l1.tmp"), \
                patch.object(_state, "L1_LOG", t / "l1.changes.log"), \
                patch.object(_common, "MAIL_FILE", str(mailp)), \
                patch.object(_common, "_MAIL_PATH", mailp), \
                patch.object(_common, "_MAIL_TMP", t / "mail.tmp"), \
                patch.dict(_common._cache, {}, clear=True):
            p, new, _ = ach._sync(uid, "reg-init")
            eq(p["accomplish_achievement_ids"], "", "初始无成就不凭空白发")
            eq(len(p), 182, "响应对象182键=官方进度行同形")
            eq(p["c_mission_win_all_kill"], "")
            eq(p["squad_train_time"], "0")
            imported = {"achievement_progress": {"accomplish_achievement_ids": "1",
                                                 "squad_train_time": "7"}}
            prior, changed = ach._ensure_progress(imported, uid)
            eq((changed, len(prior), prior["squad_train_time"]), (True, 182, "7"))
            eq(imported["_achievement_meta"]["rewarded_ids"], ["1"])
            eq(new, [], "初始不应完成高阈值成就")
            # 十个不同真实人形 -> 跨过 different_gun target10（官方定义1）。
            gids = sorted(ach._guns().keys(), key=int)[:10]
            d["gun_with_user_info"] = [
                {"id": str(7000000 + i), "gun_id": gid, "team_id": "0",
                 "favor": "500000", "skill2": "0", "soul_bond": "0"}
                for i, gid in enumerate(gids)]
            l1p.write_text(_json.dumps(d, ensure_ascii=False), encoding="utf-8")
            # 手机存档合同允许缺 mail.json。首次发奖仍需持久化邮件再登记已发。
            mailp.unlink()
            _common._cache.clear()
            p, new, saved = ach._sync(uid, "reg-threshold")
            eq("1" in [str(r[0]) for r in new], True,
               "different_gun到10必须完成官方定义id=1")
            order = p["accomplish_achievement_ids"].split(",")
            eq(len(order), len(new), "完成列表只增加新达到阈值的定义")
            mails = _json.loads(mailp.read_text(encoding="utf-8"))
            am = [m for m in mails if m.get("type") == "2"]
            eq(sorted(m["sub_id"] for m in am),
               sorted(str(r[0]) for r in new), "每个新成就有且一封type2奖励邮件")
            r1 = next(r for r in new if str(r[0]) == "1")
            m1 = next(m for m in am if m["sub_id"] == "1")
            eq(m1["user_exp"], str(r1[3]), "user_exp与官方5069行3列一致")
            eq((m1["core"], m1["gem"]), (str(r1[8]), str(r1[9])),
               "core/gem来自表8/9列（不是gem_pay）")
            # 再同步：不得重复完成、重复发邮件。
            n_before = len(mails)
            p2, new2, _ = ach._sync(uid, "reg-idempotent")
            eq(new2, [], "相同状态不重复完成")
            eq(len(_json.loads(mailp.read_text(encoding="utf-8"))), n_before,
               "相同状态不重复造邮件")
            # 全部已领 -> 邮件被删后再同步也不能补发第二份。
            mailp.write_text("[]", encoding="utf-8")
            _common._cache.clear()
            _, new3, _ = ach._sync(uid, "reg-afterclaim")
            eq(new3, [], "领完删除奖励邮件后不能再次完成")
            eq(_json.loads(mailp.read_text(encoding="utf-8")), [],
               "领完删除后同步不得补发已发过的奖")
            got = handlers.HANDLERS["Index/achievement"](uid, {"uid": uid})
            eq(got["user_id"], uid, "Index/achievement回真实进度对象")
            eq(len(got), 182, "Index/achievement响应仍为182键")


def t_intelligence_point_group():
    """按 5016 的情报点关卡组扣一次。无效、余额不足、重试都不得额外扣费。"""
    from handlers_impl import battle_settle as bs, common
    def mission(mid, group, price):
        return dict(id=mid, campaign=-32, mapped_mission_id=group, open_mission_items=price)
    rows = [mission(11, 1, "8002:100"), mission(12, 1, "8002:100"),
            mission(13, 2, ""), mission(14, 0, "8002:50,bad"),
            mission(15, 0, "8002:60,8002:50"), mission(16, 0, "8002:1,8003:1")]
    d = {"item_with_user_info": [{"item_id": "8002", "number": "99"}]}
    def unlock(mid):
        return handlers.mission_intelligence_point("42", {"mission_id": mid})
    with _memory_player(d), patch.object(bs, "_mission_index", return_value={str(r["id"]): r for r in rows}):
        for mid in ("--1", 0, 999, 11, 13, 14, 15, 16):
            unlock(mid)
            eq(common._item_num(d, 8002), 99, "余额不变")
            eq(d.get("mission_with_user_info", []), [], "不可解锁 %r" % mid)
        d["item_with_user_info"][0]["number"] = "200"
        eq(unlock(11), {})
        eq(common._item_num(d, 8002), 100)
        eq(unlock(12), {})
        eq(common._item_num(d, 8002), 100, "同组重试")
        eq(sorted(r["mission_id"] for r in d["mission_with_user_info"]), ["11", "12"])


def t_va11_tips_rewards():
    """调酒奖励限活动期间每档八次，重复步骤仍回文本 1，不覆盖普通 tips。"""
    import event_control
    from handlers_impl import common
    campaigns = {}
    def tips(value):
        return handlers.index_tips("42", {"tips": value})
    with patch.object(event_control, "load_state", return_value={"campaigns": campaigns}):
        for d in ({}, {}):
            with _memory_player(d):
                campaigns.clear()
                tips(" item_change:1")
                eq(common._item_num(d, 8002), 0)
                campaigns["c_-32"] = "limited"
                eq(tips(["normal"]), [])
                for raw in ("item_change:0", "item_change:9", "xitem_change:1", "item_change:1x"):
                    tips(raw)
                eq(common._item_num(d, 8002), 0)
                for step in range(1, 9):
                    for _ in range(2):
                        eq(tips(" item_change:%d" % step), {"__raw_text__": "1"})
                    eq(common._item_num(d, 8002), step * 100)
                campaigns.clear()
                tips("item_change:1")
                campaigns["c_-32"] = "limited"
                tips("item_change:1")
                eq(common._item_num(d, 8002), 800)
                eq(d["tips_info"], ["normal"])


def t_admin_event_post_guard():
    """管理写请求先验来源、请求头和长度，再读 JSON。拒绝路径不得调用任何写操作。"""
    import io
    import gfserver
    import login_bg
    import event_control
    from handlers_impl import battle_settle as bs
    from unittest.mock import Mock

    h = gfserver.Handler.__new__(gfserver.Handler)
    h.client_address = ("127.0.0.1", 0)
    h.connection = Mock()
    h.connection.getsockname.return_value = ("127.0.0.1", 8080)
    h._admin_json = lambda code, obj: code
    headers = {"Host": "localhost", "Content-Type": "application/json; charset=utf-8",
               "X-GF-Admin": "1"}

    def post(data=b"{}", **overrides):
        h.rfile = io.BytesIO(data)
        h.headers = {**headers, "Content-Length": str(len(data)), **overrides}
        return h._do_route("POST")

    with patch.object(gfserver, "logline"), patch.object(gfserver, "refresh_cdn_index"), \
            patch.object(login_bg, "set_selected", return_value={}) as bg, \
            patch.object(event_control, "save_state", return_value={}) as save, \
            patch.object(event_control, "grant_shop_currency", return_value={}) as grant, \
            patch.object(bs, "_settle_mission_win", return_value={}) as win, \
            patch.object(bs, "_mission_row", return_value={}), \
            patch.object(event_control, "stage_clear_tokens", return_value=[]), _memory_player({}):
        for name, action, data in (("login-bg", bg, b'{"id":"default"}'),
                                   ("events/", save, b'{"state":{}}'),
                                   ("events/grant-token", grant, b'{"item_id":123}'),
                                   ("events/win-stage/", win, b'{"mission_id":5}')):
            h.path = "/admin/api/" + name
            for override, status in (({"Origin": "https://example.invalid"}, 403),
                                     ({"X-GF-Admin": ""}, 403),
                                     ({"Content-Type": "text/plain"}, 415),
                                     ({"Content-Length": "-1"}, 400),
                                     ({"Content-Length": "999999"}, 413)):
                eq(post(data, **override), status, name)
                eq(h.rfile.tell(), 0, "拒绝前不得读取 body")
            for malformed in (b"[]", b"{", b""):
                eq(post(malformed), 400)
            eq(action.call_count, 0)
            eq(post(data), 200)
            eq(action.call_count, 1)
        h.path = "/admin/api/events"
        eq(post(b'{"state":{}}' + b' ' * 2048), 200, "活动设置允许大于 128 字节")
        h.path = "/admin/api/login-bg"
        eq(post(b'{}' + b' ' * 2048), 413)
        eq(h._do_route("GET"), 200, "管理页原有只读访问仍可用")


def t_wish_local_rates():
    """固定样本只约束本地近似值和保底，不将拟合值当成官方百分比。"""
    from handlers_impl import sangvis
    row = {"wish_gun": "423"}
    known = dict(row, wish_gun_probability="20")
    d = {"wish_gun_with_user_info": [known, row]}
    event = {"condition": "gun_pool:423;rank_weight_add_num:1200"}
    for misses, extra in ((6, 49), (22, 182), (28, 232), (99, 9980)):
        eq(sangvis._wish_rates(d, row, (event, {}, 100, 1), misses), 20 + extra)
        eq(row["wish_gun_probability_add"], str(extra))


def t_audio_dat_bytes_real_payload():
    """Android 播放读取 .bytes：两个条目都必须是真实音频，不能再用零占位。"""
    import tempfile
    import zipfile
    from pathlib import Path
    import audio_dat
    payload = b"CRI@sample-real-audio-payload-not-zero" * 40
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src, out = root / "src", root / "out"
        src.mkdir(); out.mkdir()
        (src / "bare").write_bytes(payload)
        size, sha = audio_dat.generate(str(src), "bare", "voice.acb", len(payload),
                                       str(out), "voice.dat")
        dat = out / "voice.dat"
        eq(size, dat.stat().st_size)
        eq(sha, audio_dat.sha1_dashed_file(str(dat)))
        with zipfile.ZipFile(dat) as z:
            eq(z.namelist(), ["voice.acb", "voice.acb.bytes"])
            for name in ("voice.acb", "voice.acb.bytes"):
                eq(z.getinfo(name).compress_type, zipfile.ZIP_STORED)
                eq(z.read(name), payload, name)


def t_base_resource_recovery_caps():
    """154级四项软上限均为(154+10)*600=98400；人力未满时应继续恢复。"""
    from handlers_impl import index
    eq(index._base_resource_caps({"lv": "154"}), (98400, 98400, 98400, 98400))
    now = 1797617195
    u = {"lv": "154", "mp": "98390", "ammo": "98400", "mre": "100", "part": "98400",
         "last_recover_time": str(now - 3 * index.BASE_RESOURCE_PERIOD)}
    d = {"user_info": u}
    eq(tuple(index._settle_base_resources(d, now=now)), (9, 0, 9, 0))
    eq(u["mp"], "98399"); eq(u["ammo"], "98400"); eq(u["mre"], "109"); eq(u["part"], "98400")


def t_admin_slot_backup_any_account():
    """切档前自动备份适用于任意账号，不再只备份默认号/历史测试号。"""
    import io
    import json
    import os
    import tempfile
    import zipfile
    import gfserver
    old_uid = "2876543"                 # 既不是1000001也不是1000002
    new_uid = "3901457"
    with tempfile.TemporaryDirectory() as td:
        saves = os.path.join(td, "saves")
        os.makedirs(saves)
        with zipfile.ZipFile(os.path.join(saves, "target.gfsave.zip"), "w") as z:
            z.writestr("content/player/l1.json",
                       json.dumps({"user_info": {"id": new_uid, "name": "B"}}))
        old_buf = io.BytesIO()
        with zipfile.ZipFile(old_buf, "w") as z:
            z.writestr("content/player/l1.json",
                       json.dumps({"user_info": {"id": old_uid, "name": "A"}}))
        old_payload = old_buf.getvalue()
        swapped = []
        with patch.object(gfserver, "_ADMIN_SLOT_ROOT", saves), \
                patch.object(gfserver, "BASE", td), \
                patch.object(gfserver, "account_uid", return_value=old_uid), \
                patch.object(gfserver, "_admin_export_zip",
                             return_value=("old.gfsave.zip", old_payload, ["content/player/l1.json"])), \
                patch.object(gfserver, "_admin_swap_save",
                             side_effect=lambda items: swapped.append(items) or {"backup_stamp": "test"}), \
                patch.object(gfserver, "logline"):
            result = gfserver._admin_apply_slot("target")
        auto = os.path.join(saves, "Auto_" + old_uid + ".gfsave.zip")
        if not os.path.isfile(auto):
            raise AssertionError("非默认UID切档前没有写入 Auto_%s 备份" % old_uid)
        with zipfile.ZipFile(auto) as z:
            eq(json.loads(z.read("content/player/l1.json"))["user_info"]["id"],
               old_uid, "自动备份应保存切档前的账号")
        eq(len(swapped), 1, "备份后应只切档一次")
        eq(result["uid"], new_uid, "切档结果应返回新账号")


def t_equip_change_lock_plain_ack():
    """Equip/changeLock：请求键 lock/unlock 数组，显式置位，明文 ack []。

    反汇编证据：CommonEquipmentListController::RequestLockHandle（meta 56098 /
    VA 0x2e7c454）在 0x2e7c51c 调 CheckONE(0x27ab950)，只认 WWW.text == "1" /
    AuthCode::Decode(...) == "[]" / null，不读整表响应；旧实现读请求里不存在
    的 equip_with_user_id / equip_id 并回整表，必弹「程序运行错误！请重新登录」。
    """
    import state
    from handlers_impl import index
    import gfserver

    eq(index._equip_id_list([102, "103", 102]), ["102", "103"],
       "id 列表去重且兼容数字/字符串")
    eq(index._equip_id_list("a,b"), ["a", "b"], "逗号串兼容")
    eq(index._equip_id_list(None), [], "空值")

    data = {"user_info": {"id": "42"},
            "equip_with_user_info": {
                "101": {"id": "101", "equip_id": "1", "is_locked": "1"},
                "102": {"id": "102", "equip_id": "2", "is_locked": "0"},
                "103": {"id": "103", "equip_id": "3"},
            }}
    logs, mutates = [], []

    def mutate(fn, note=""):
        mutates.append(note)
        return fn(data)

    with patch.multiple(state, mutate=mutate, load=lambda: data,
                        log_note=lambda msg: logs.append(msg),
                        ui=lambda d: d.setdefault("user_info", {})):
        eq(index.equip_change_lock("42", {"lock": [102, "103", 9999],
                                          "unlock": ["101", "missing"]}),
           [], "成功响应必须是明文 ack []")
        rows = data["equip_with_user_info"]
        eq(rows["102"]["is_locked"], "1", "lock 显式置 1")
        eq(rows["103"]["is_locked"], "1", "缺省 is_locked 也显式置 1")
        eq(rows["101"]["is_locked"], "0", "unlock 显式置 0")
        eq("9999" in rows, False, "不存在的 id 忽略")

        eq(index.equip_change_lock("42", {"lock": ["102"]}), [],
           "重复 lock 仍返回 []")
        eq(rows["102"]["is_locked"], "1", "重复 lock 保持锁定，不得取反")
        eq(index.equip_change_lock("42", {"unlock": ["102"]}), [],
           "unlock 返回 []")
        eq(rows["102"]["is_locked"], "0", "unlock 显式置 0")
        eq(index.equip_change_lock("42", {"unlock": ["102"]}), [],
           "重复 unlock 仍返回 []")
        eq(rows["102"]["is_locked"], "0", "重复 unlock 保持 0")

        before = len(mutates)
        eq(index.equip_change_lock("42", {"lock": [], "unlock": []}), [],
           "空请求也返回 []")
        eq(len(mutates), before, "空请求不得 mutate")
        if not any("空请求" in msg for msg in logs):
            raise AssertionError("空请求必须记 state.log_note")

    src = inspect.getsource(index.equip_change_lock)
    for token in ('req.get("lock")', 'req.get("unlock")', "CheckONE",
                  "0x2e7c454", "0x2e7c51c"):
        if token not in src:
            raise AssertionError("equip_change_lock 源码缺少 %s" % token)
    if "_equip_result" in src or "回整表最稳" in src:
        raise AssertionError("equip_change_lock 不得再依赖/声称回整表")
    if "Equip/changeLock" not in gfserver.PLAIN_ACK_ROUTES:
        raise AssertionError("Equip/changeLock 未登记进 PLAIN_ACK_ROUTES")


def t_chip_change_lock_plain_ack():
    """Chip/changeLock：RequestSquadChipLock 同构（lock_chips/unlock_chips + []）。

    反汇编证据（磁盘明文）：RequestSquadChipLock::Request（meta 95456 /
    VA 0x2633be0）在 0x2633f20 取 RequestUrls+#0xa00（Chip/changeLock），
    写 user_id + lock_chips/unlock_chips 数组；SuccessHandleData（meta 95457 /
    VA 0x2633f9c）走 WWW::get_text → CheckONE(0x2634064)，成功只改本地标志。
    """
    import state
    from handlers_impl import shop
    import gfserver

    eq(shop._chip_lock_id_list([2002, "2003", 2002]), ["2002", "2003"],
       "芯片 id 去重且兼容数字/字符串")
    eq(shop._chip_lock_id_list([{"chip_id": 7}]), ["7"], "兼容对象元素")
    eq(shop._chip_lock_id_list(None), [], "空值")

    data = {"user_info": {"id": "42"},
            "chip_with_user_info": {
                "2001": {"chip_id": "2001", "is_locked": "1"},
                "2002": {"chip_id": "2002", "is_locked": "0"},
                "2003": {"chip_id": "2003"},
            }}
    logs, mutates = [], []

    def mutate(fn, note=""):
        mutates.append(note)
        return fn(data)

    with patch.multiple(state, mutate=mutate, load=lambda: data,
                        log_note=lambda msg: logs.append(msg),
                        ui=lambda d: d.setdefault("user_info", {})):
        eq(shop.chip_change_lock("42", {"user_id": "42",
                                        "lock_chips": [2002, "2003", 9999],
                                        "unlock_chips": ["2001", "missing"]}),
           [], "成功响应必须是明文 ack []")
        rows = data["chip_with_user_info"]
        eq(rows["2002"]["is_locked"], "1", "lock_chips 显式置 1")
        eq(rows["2003"]["is_locked"], "1", "缺省 is_locked 置 1")
        eq(rows["2001"]["is_locked"], "0", "unlock_chips 显式置 0")
        eq("9999" in rows, False, "不存在的 chip 忽略")

        eq(shop.chip_change_lock("42", {"lock_chips": ["2002"]}), [],
           "重复 lock 仍返回 []")
        eq(rows["2002"]["is_locked"], "1", "重复 lock 保持锁定，不得取反")
        eq(shop.chip_change_lock("42", {"unlock_chips": ["2001"]}), [], "")
        eq(rows["2001"]["is_locked"], "0", "重复 unlock 保持 0")

        before = len(mutates)
        eq(shop.chip_change_lock("42", {"user_id": "42", "lock_chips": [],
                                        "unlock_chips": []}),
           [], "空请求也返回 []")
        eq(len(mutates), before, "空请求不得 mutate")
        if not any("空请求" in msg for msg in logs):
            raise AssertionError("空请求必须记 state.log_note")

    src = inspect.getsource(shop.chip_change_lock)
    for token in ('req.get("lock_chips")', 'req.get("unlock_chips")',
                  "CheckONE", "0x2633be0", "0x2633f9c"):
        if token not in src:
            raise AssertionError("chip_change_lock 源码缺少 %s" % token)
    if "_chip_payload" in src:
        raise AssertionError("chip_change_lock 不得再回整表 _chip_payload")
    if "Chip/changeLock" not in gfserver.PLAIN_ACK_ROUTES:
        raise AssertionError("Chip/changeLock 未登记进 PLAIN_ACK_ROUTES")


def t_chess_gateway_local_and_thread():
    """兵棋网关本地化：explore 默认 127.0.0.1:19711，gfserver 起 daemon 线程。"""
    import gfserver
    from handlers_impl import explore

    names = ("GF_CHESS_GATEWAY", "GF_CHESS_GATEWAY_HOST",
             "GF_CHESS_GATEWAY_PORT", "GF_CHESS_GATEWAY_DISABLE")
    saved = {k: os.environ.pop(k, None) for k in names}
    try:
        if explore.CHESS_GATEWAY != "127.0.0.1:19711":
            raise AssertionError(
                "explore.CHESS_GATEWAY 默认值应为 127.0.0.1:19711，实际 %r"
                % explore.CHESS_GATEWAY)
        resp = explore.guild_get_game_sign("42", {})
        eq(resp.get("gateway_url"), "127.0.0.1:19711", "gateway_url 同机回环")
        eq(resp.get("sessionKey"), "gfserver-chess-42", "sessionKey 字段仍在")
        eq(resp.get("guid"), 42, "guid 字段仍在")

        eq(gfserver._chess_gateway_target(), ("127.0.0.1", 19711),
           "默认监听目标")
        os.environ["GF_CHESS_GATEWAY_HOST"] = "127.0.0.2"
        os.environ["GF_CHESS_GATEWAY_PORT"] = "19811"
        eq(gfserver._chess_gateway_target(), ("127.0.0.2", 19811),
           "环境变量覆盖")
        os.environ["GF_CHESS_GATEWAY_DISABLE"] = "1"
        eq(gfserver._chess_gateway_target(), None, "DISABLE=1 跳过")
        with patch.object(gfserver, "logline"):
            eq(gfserver.start_chess_gateway(), None, "禁用时不创建线程")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    esrc = inspect.getsource(explore)
    for token in ('127.0.0.1:19711', 'os.environ.get("GF_CHESS_GATEWAY")'):
        if token not in esrc:
            raise AssertionError("explore 源码缺少 %s" % token)
    eq(gfserver.CHESS_GATEWAY_HOST, "127.0.0.1", "默认网关 host")
    eq(gfserver.CHESS_GATEWAY_PORT, 19711, "默认网关 port")
    tsrc = inspect.getsource(gfserver._chess_gateway_target)
    for token in ("GF_CHESS_GATEWAY_DISABLE", "GF_CHESS_GATEWAY_HOST",
                  "GF_CHESS_GATEWAY_PORT", "CHESS_GATEWAY_HOST",
                  "CHESS_GATEWAY_PORT"):
        if token not in tsrc:
            raise AssertionError("_chess_gateway_target 源码缺少 %s" % token)
    rsrc = inspect.getsource(gfserver._run_chess_gateway)
    for token in ("import chess_gateway", "Gateway(", "asyncio.run(",
                  "chess_gateway.serve", "logline"):
        if token not in rsrc:
            raise AssertionError("_run_chess_gateway 源码缺少 %s" % token)
    if "sys.exit" in rsrc:
        raise AssertionError("chess_gateway 线程不得 sys.exit")
    if "except OSError" not in rsrc or "except Exception" not in rsrc:
        raise AssertionError("chess_gateway 启动失败必须捕获并记日志")
    ssrc = inspect.getsource(gfserver.start_chess_gateway)
    for token in ("threading.Thread", 'name="chess-gateway"', "daemon=True"):
        if token not in ssrc:
            raise AssertionError("start_chess_gateway 源码缺少 %s" % token)
    main_src = inspect.getsource(gfserver.main)
    if "start_chess_gateway()" not in main_src:
        raise AssertionError("main() 未启动 chess_gateway 线程")

    # --selftest 只读：模拟局 finish() 不得把 quest_progress 写进真实 L1
    # （否则门禁每次跑完 selftest，刚构建的 APK 与仓库 l1.json 立即不一致）。
    import chess_gateway
    with patch.multiple(chess_gateway, _SELFTEST_MODE=True), \
            patch.object(chess_gateway.state, "mutate",
                         side_effect=AssertionError("selftest 不得写 L1")):
        eq(chess_gateway._quest_tick_local("chess"), [],
           "selftest 模式 _quest_tick_local 应跳过写盘")
    with patch.multiple(chess_gateway, _SELFTEST_MODE=False), \
            patch.object(chess_gateway.state, "mutate",
                         return_value=["chess"]) as mut:
        eq(chess_gateway._quest_tick_local("chess"), ["chess"],
           "生产模式 _quest_tick_local 仍写 quest_progress")
        mut.assert_called_once()


def t_concurrency_backlog_tls_and_keepalive():
    """服务端并发：队列 256 / 12×0.4s 重试 / TLS 握手移出 accept / keep-alive。"""
    import io
    import ssl
    import gfserver

    eq(gfserver.GfServer.request_queue_size, 256, "request_queue_size 应为 256")
    eq(gfserver.BIND_ATTEMPTS, 12, "BIND_ATTEMPTS 应为 12")
    eq(gfserver.BIND_RETRY_DELAY, 0.4, "BIND_RETRY_DELAY 应为 0.4")
    eq(gfserver.GfServer.allow_reuse_port, False, "SO_REUSEPORT 必须关闭")
    eq(gfserver.GfServer.allow_reuse_address, os.name != "nt",
       "reuse_address 平台策略不变")
    eq(gfserver.Handler.timeout, 30, "Handler 空闲超时 30s")

    gsrc = inspect.getsource(gfserver)
    if "httpsd.socket = make_tls_context().wrap_socket" in gsrc:
        raise AssertionError("监听 socket 不得在 accept 线程 wrap_socket")
    if "httpsd.tls_ctx = make_tls_context()" not in gsrc:
        raise AssertionError("httpsd 应挂 tls_ctx 而不是 wrap 监听 socket")
    prt = inspect.getsource(gfserver.GfServer.process_request_thread)
    for token in ("request.settimeout(30)",
                  "wrap_socket(request, server_side=True)", "ssl.SSLError",
                  "finish_request(request, client_address)",
                  "shutdown_request(request)", "handle_error(request, client_address)"):
        if token not in prt:
            raise AssertionError("process_request_thread 源码缺少 %s" % token)

    class _Req:
        def __init__(self):
            self.timeout = None

        def settimeout(self, sec):
            self.timeout = sec

    class _Ctx:
        def __init__(self, fail=False):
            self.fail = fail
            self.calls = []

        def wrap_socket(self, sock, server_side=False):
            if self.fail:
                raise ssl.SSLError("handshake failed")
            self.calls.append((sock, server_side))
            return "wrapped-ssl"

    class _Srv:
        def __init__(self, ctx, fail_finish=False):
            self.tls_ctx = ctx
            self.fail_finish = fail_finish
            self.closed = []
            self.finished = []
            self.errors = []

        def shutdown_request(self, req):
            self.closed.append(req)

        def finish_request(self, req, addr):
            if self.fail_finish:
                raise RuntimeError("boom")
            self.finished.append((req, addr))

        def handle_error(self, req, addr):
            self.errors.append((req, addr))

    req = _Req()
    srv = _Srv(_Ctx(fail=True))
    gfserver.GfServer.process_request_thread(srv, req, ("127.0.0.1", 1))
    eq(req.timeout, 30, "握手前 settimeout(30)")
    eq(srv.closed, [req], "握手失败应关闭原 socket")
    eq(srv.finished, [], "握手失败不得 finish_request")
    eq(srv.errors, [], "握手失败静默处理，不抛到主线程")

    req2 = _Req()
    ctx2 = _Ctx()
    srv2 = _Srv(ctx2)
    gfserver.GfServer.process_request_thread(srv2, req2, ("127.0.0.1", 2))
    eq(ctx2.calls, [(req2, True)], "工作线程里 wrap_socket(server_side=True)")
    eq(srv2.finished, [("wrapped-ssl", ("127.0.0.1", 2))],
       "wrap 后交 finish_request")
    eq(srv2.closed, ["wrapped-ssl"], "finally 统一 shutdown_request")

    req3 = _Req()
    ctx3 = _Ctx()
    srv3 = _Srv(ctx3, fail_finish=True)
    gfserver.GfServer.process_request_thread(srv3, req3, ("127.0.0.1", 3))
    eq(len(srv3.errors), 1, "finish_request 异常走 handle_error")
    eq(srv3.closed, ["wrapped-ssl"], "异常后仍关闭连接")

    ka = gfserver._should_keep_alive
    eq(ka("HTTP/1.1", None), True, "HTTP/1.1 默认 keep-alive")
    eq(ka("HTTP/1.1", "keep-alive"), True, "HTTP/1.1 显式 keep-alive")
    eq(ka("HTTP/1.1", "close"), False, "Connection: close 关闭")
    eq(ka("HTTP/1.0", None), False, "HTTP/1.0 默认 close")
    eq(ka("HTTP/1.0", "keep-alive"), True, "HTTP/1.0 显式 keep-alive")
    eq(ka("HTTP/1.0", "close"), False, "HTTP/1.0 close")
    eq(ka("HTTP/1.1", None, served=199), True, "未到 200 上限仍复用")
    eq(ka("HTTP/1.1", None, served=200), False, "served 达 200 上限后关闭")
    eq(ka("HTTP/1.1", None, body_consumed=False), False, "请求体未读完关闭")
    eq(ka("HTTP/1.1", None, must_close=True), False, "标记必须关")

    def fake_handler(version="HTTP/1.1", conn=None):
        h = gfserver.Handler.__new__(gfserver.Handler)
        h.request_version = version
        h.command = "GET"
        h.headers = {"Connection": conn} if conn else {}
        h._served = 0
        h._must_close = False
        h._body_consumed = True
        h.close_connection = False
        h.sent = []
        h.wfile = io.BytesIO()
        h.send_response = lambda code: h.sent.append((":status", code))
        h.send_header = lambda k, v: h.sent.append((k, v))
        h.end_headers = lambda: None
        return h

    h = fake_handler()
    h._send(200, "ok")
    d = dict(h.sent)
    eq(d.get("Connection"), "keep-alive", "HTTP/1.1 默认发 keep-alive")
    eq(d.get("Keep-Alive"), "timeout=15, max=200", "Keep-Alive 头正确")
    eq(d.get("Content-Length"), "2", "Content-Length 正确")
    eq(h.close_connection, False, "keep-alive 不关闭连接")
    eq(h._served, 1, "每个响应计数")

    hc = fake_handler("HTTP/1.1", "close")
    hc._send(200, "ok")
    d = dict(hc.sent)
    eq(d.get("Connection"), "close", "请求 close 时响应 close")
    eq("Keep-Alive" in d, False, "close 响应不带 Keep-Alive")
    eq(hc.close_connection, True)

    h10 = fake_handler("HTTP/1.0")
    h10._send(200, "ok")
    eq(dict(h10.sent).get("Connection"), "close", "HTTP/1.0 默认 close")

    hmax = fake_handler()
    hmax._served = 199
    hmax._send(200, "ok")
    eq(dict(hmax.sent).get("Connection"), "close", "第 200 个响应关闭连接")
    eq(hmax.close_connection, True)


def _test_tmp_path(td, name):
    """测试用临时文件安全路径：仅允许单段 basename，规范化后必须直接位于 td 内。"""
    from pathlib import Path
    if (not name or os.path.basename(name) != name or name in (".", "..")
            or "/" in name or "\\" in name):
        raise AssertionError("非法临时文件名：%r" % (name,))
    root = Path(td).resolve()
    full = (root / name).resolve()
    if root != full.parent:
        raise AssertionError("临时文件越界：%r" % (name,))
    return str(full)


def t_local_file_single_range():
    """_serve_local_file 支持单段 Range（206）且保留分块流式/keep-alive。"""
    import io
    import tempfile
    import gfserver
    from pathlib import Path

    pr = gfserver._parse_single_range
    eq(pr("bytes=0-99", 1000), (0, 99), "bytes=0-99")
    eq(pr("bytes=100-", 1000), (100, 999), "bytes=100-")
    eq(pr("bytes=-100", 1000), (900, 999), "bytes=-100")
    eq(pr("bytes=-2000", 1000), (0, 999), "后缀大于文件")
    eq(pr("bytes=0-1,3-4", 1000), None, "多段忽略")
    eq(pr("bytes=abc", 1000), None, "非法忽略")
    eq(pr("items=0-1", 1000), None, "非 bytes 单位忽略")
    eq(pr("bytes=1000-", 1000), None, "起点越界忽略")
    eq(pr("bytes=5-2", 1000), None, "end<start 忽略")
    eq(pr("bytes=-0", 1000), None, "后缀 0 忽略")
    eq(pr("bytes=0-", 0), None, "空文件忽略")
    eq(pr(None, 1000), None)

    def fake_handler(rng=None):
        h = gfserver.Handler.__new__(gfserver.Handler)
        h.request_version = "HTTP/1.1"
        h.command = "GET"
        h.headers = {"Range": rng} if rng is not None else {}
        h._served = 0
        h._must_close = False
        h._body_consumed = True
        h.close_connection = False
        h.sent = []
        h.wfile = io.BytesIO()
        h.send_response = lambda code: h.sent.append((":status", code))
        h.send_header = lambda k, v: h.sent.append((k.lower(), v))
        h.end_headers = lambda: None
        return h

    payload = bytes(range(256)) * 4       # 1024B
    with tempfile.TemporaryDirectory() as td:
        path = _test_tmp_path(td, "sample.bin")
        Path(path).write_bytes(payload)

        h = fake_handler()
        eq(h._serve_local_file(path, len(payload), "test"), (True, None))
        d = dict(h.sent)
        eq(d.get(":status"), 200, "无 Range 回 200")
        eq(d.get("content-length"), "1024", "200 Content-Length")
        eq(d.get("accept-ranges"), "bytes", "200 Accept-Ranges")
        eq("content-range" in d, False, "200 无 Content-Range")
        eq(d.get("connection"), "keep-alive", "本地文件复用连接")
        eq(h.wfile.getvalue(), payload, "200 全量体")

        h = fake_handler("bytes=0-99")
        eq(h._serve_local_file(path, len(payload), "test"), (True, None))
        d = dict(h.sent)
        eq(d.get(":status"), 206, "Range 命中回 206")
        eq(d.get("content-range"), "bytes 0-99/1024", "Content-Range")
        eq(d.get("content-length"), "100", "206 Content-Length")
        eq(d.get("accept-ranges"), "bytes", "206 Accept-Ranges")
        eq(h.wfile.getvalue(), payload[:100], "206 只发区间")

        h = fake_handler("bytes=100-")
        h._serve_local_file(path, len(payload), "test")
        d = dict(h.sent)
        eq(d.get(":status"), 206)
        eq(d.get("content-range"), "bytes 100-1023/1024")
        eq(d.get("content-length"), "924")
        eq(h.wfile.getvalue(), payload[100:])

        h = fake_handler("bytes=-100")
        h._serve_local_file(path, len(payload), "test")
        d = dict(h.sent)
        eq(d.get(":status"), 206)
        eq(d.get("content-range"), "bytes 924-1023/1024")
        eq(d.get("content-length"), "100")
        eq(h.wfile.getvalue(), payload[-100:])

        for bad in ("bytes=0-1,3-4", "bytes=abc", "bytes=9999-"):
            h = fake_handler(bad)
            h._serve_local_file(path, len(payload), "test")
            d = dict(h.sent)
            eq(d.get(":status"), 200, "非法/多段 Range 回 200: %s" % bad)
            eq(d.get("content-length"), "1024")
            eq(h.wfile.getvalue(), payload)

    for fn in (gfserver.Handler._send, gfserver.Handler._admin_send_file,
               gfserver.Handler._serve_local_file):
        fsrc = inspect.getsource(fn)
        if 'self.send_header("Connection", "close")' in fsrc:
            raise AssertionError("%s 仍无条件发 Connection: close" % fn.__name__)
        if "_keep_alive_now" not in fsrc or "_send_connection_headers" not in fsrc:
            raise AssertionError("%s 未走统一复用连接头" % fn.__name__)
    local_src = inspect.getsource(gfserver.Handler._serve_local_file)
    for token in ("_parse_single_range", "Accept-Ranges", "Content-Range"):
        if token not in local_src:
            raise AssertionError("_serve_local_file 缺少 %s" % token)


def t_android_file_single_range():
    """直接走热更入口，模拟已有 .temp 时客户端从非零偏移续传。"""
    import io
    import tempfile
    from pathlib import Path
    import gfserver

    def request(rng):
        h = gfserver.Handler.__new__(gfserver.Handler)
        h.request_version, h.command = "HTTP/1.1", "GET"
        h.headers = {"Range": rng} if rng else {}
        h._served, h._must_close, h._body_consumed = 0, False, True
        h.close_connection = False
        h.wfile = io.BytesIO()
        sent = {}
        h.send_response = lambda code: sent.update(status=code)
        h.send_header = lambda k, v: sent.update({k.lower(): v})
        h.end_headers = lambda: None
        h.serve_android_file("/android3060/sample.ab")
        return sent, h.wfile.getvalue()

    payload = bytes(range(256)) * 4
    with tempfile.TemporaryDirectory() as td:
        path = Path(_test_tmp_path(td, "sample.ab"))
        path.write_bytes(payload)
        with patch.object(gfserver, "refresh_android_index"), \
                patch.object(gfserver, "lookup_android", return_value=(str(path), False)), \
                patch.object(gfserver, "logline"):
            for rng, status, interval, expected in (
                    (None, 200, None, payload),
                    ("bytes=0-", 200, None, payload),
                    ("bytes=" + "9" * 4301 + "-", 200, None, payload),
                    ("bytes=317-", 206, "bytes 317-1023/1024", payload[317:]),
                    ("bytes=0-99", 206, "bytes 0-99/1024", payload[:100]),
                    ("bytes=-100", 206, "bytes 924-1023/1024", payload[-100:]),
                    ("bytes=abc", 200, None, payload),
                    ("bytes=0-1,3-4", 200, None, payload),
                    ("bytes=1024-", 200, None, payload)):
                headers, body = request(rng)
                eq(headers["status"], status, rng)
                eq(headers["accept-ranges"], "bytes", rng)
                eq(headers.get("content-range"), interval, rng)
                eq(headers["content-length"], str(len(expected)), rng)
                eq(body, expected, rng)
            path.unlink()  # 索引仍命中，磁盘文件已消失
            headers, body = request("bytes=317-")
            eq(headers["status"], 404)
            eq(body, b"missing\n")


def t_android_lookup_bucket_cache():
    """Android 索引分桶缓存：与旧线性查找一致，缓存有界且刷新清空。"""
    import collections
    import tempfile
    import gfserver
    from pathlib import Path

    names = ("ANDROID_DIR", "_ANDROID_FILES", "_ANDROID_KEYS", "_ANDROID_BUCKETS",
             "_ANDROID_SNAPSHOT", "_ANDROID_STAMP", "_ANDROID_LOOKUP_CACHE",
             "_CONTENT_KEYS", "_DEDUP_ALIAS")
    saved = {n: getattr(gfserver, n) for n in names}
    try:
        buckets = gfserver._build_android_buckets(
            [("zzbigomegaone", "f.ab")], ["omegaone", "bigomegaone"])
        eq(buckets.get("bigomegaone"), ["f.ab"], "后缀枚举含长内容名")
        eq(buckets.get("omegaone"), ["f.ab"], "嵌套短内容名也在桶内")

        with tempfile.TemporaryDirectory() as td:
            entries = {
                "11111111111111111111111111111111alpha_one.ab": b"A" * 64,
                "22222222222222222222222222222222alpha_one.ab": b"A" * 64,
                "33333333333333333333333333333333beta_two.ab": b"B" * 32,
                "44444444444444444444444444444444beta_two.ab": b"B" * 31,
                "55555555555555555555555555555555gamma_one.ab": b"G" * 10,
                "66666666666666666666666666666666retained_name.ab": b"R" * 20,
                "77777777777777777777777777777777alpha_one.dat": b"D" * 9,
            }
            for name, blob in entries.items():
                Path(_test_tmp_path(td, name)).write_bytes(blob)
            ckeys = sorted(["alphaone", "betatwo", "gammaone", "retainedname"],
                           key=len, reverse=True)
            gfserver.ANDROID_DIR = td
            gfserver._CONTENT_KEYS = ckeys
            gfserver._DEDUP_ALIAS = {
                "alias_name.ab":
                    "66666666666666666666666666666666retained_name.ab",
                "dangling.ab": "missing_target.ab",
            }
            gfserver._ANDROID_STAMP = None
            gfserver._ANDROID_LOOKUP_CACHE = collections.OrderedDict()
            gfserver.refresh_android_index()
            files = gfserver._ANDROID_FILES
            keys = gfserver._ANDROID_KEYS
            bk = gfserver._ANDROID_BUCKETS
            eq(sorted(bk.keys()), sorted(ckeys), "桶键 = 内容名表")
            for bname in ("alphaone", "betatwo"):
                eq(len(bk[bname]), 2, "%s 两份同名" % bname)
            all_hits = {fn for hits in bk.values() for fn in hits}
            if any(fn.endswith(".dat") for fn in all_hits):
                raise AssertionError(".dat 不得进入内容名桶")

            def legacy(name):
                full = files.get(name)
                if full is not None:
                    return full, False
                keep = gfserver._DEDUP_ALIAS.get(name)
                if keep is not None:
                    path = files.get(keep)
                    if path is not None:
                        return path, True
                req = gfserver._norm_key(
                    name[:-3] if name.endswith(".ab") else name)
                for key in ckeys:
                    if len(key) >= 6 and req.endswith(key):
                        hits = [fn for k, fn in keys if k.endswith(key)]
                        if len(hits) == 1:
                            return files[hits[0]], True
                        if len(hits) > 1:
                            try:
                                sizes = {os.path.getsize(files[fn])
                                         for fn in hits}
                            except OSError:
                                sizes = None
                            if sizes is not None and len(sizes) == 1:
                                return files[hits[0]], True
                        return None, False
                return None, False

            cases = [
                "33333333333333333333333333333333beta_two.ab",
                "alias_name.ab",
                "dangling.ab",
                "0123456789abcdef0123456789abcdefgammaone.ab",
                "0123456789abcdef0123456789abcdefalphaone.ab",
                "0123456789abcdef0123456789abcdefbetatwo.ab",
                "77777777777777777777777777777777alpha_one.dat",
                "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzoops.ab",
            ]
            for name in cases:
                eq(gfserver.lookup_android(name), legacy(name),
                   "lookup 与旧线性一致: %s" % name)
            eq(gfserver.lookup_android(cases[0])[1], False, "精确命中非间接")
            eq(gfserver.lookup_android(cases[1])[1], True, "别名命中间接")
            eq(gfserver.lookup_android(cases[3])[1], True, "内容名兜底间接")
            eq(gfserver.lookup_android(cases[5]), (None, False),
               "同名不同大小回 404")

            cache = gfserver._ANDROID_LOOKUP_CACHE
            if cache.get(cases[0]) is None:
                raise AssertionError("lookup 结果应写入缓存")
            snap1 = gfserver._ANDROID_SNAPSHOT
            gfserver._ANDROID_STAMP = None
            gfserver.refresh_android_index()
            eq(len(gfserver._ANDROID_LOOKUP_CACHE), 0, "索引刷新清空缓存")
            if gfserver._ANDROID_SNAPSHOT is snap1:
                raise AssertionError("索引刷新应发布新快照引用")

            with patch.object(gfserver, "_ANDROID_LOOKUP_CACHE_MAX", 4):
                for i in range(12):
                    gfserver.lookup_android("miss_%02d.ab" % i)
                if len(gfserver._ANDROID_LOOKUP_CACHE) > 4:
                    raise AssertionError("缓存必须受上限约束")
            for name in cases:
                eq(gfserver.lookup_android(name), legacy(name),
                   "刷新后缓存/分桶结果仍与旧线性一致: %s" % name)
    finally:
        for n, v in saved.items():
            setattr(gfserver, n, v)

    lsrc = inspect.getsource(gfserver.lookup_android)
    if "buckets.get(" not in lsrc:
        raise AssertionError("lookup_android 必须走分桶 buckets.get")
    if "_ANDROID_KEYS" in lsrc:
        raise AssertionError("lookup_android 不得再线扫 _ANDROID_KEYS")
    rsrc = inspect.getsource(gfserver.refresh_android_index)
    for token in ("_build_android_buckets", "_ANDROID_BUCKETS",
                  "_ANDROID_SNAPSHOT", "_ANDROID_LOOKUP_CACHE"):
        if token not in rsrc:
            raise AssertionError("refresh_android_index 缺少 %s" % token)


# ------------------------------------------------------------------ v0.2.2 补充修复

def t_v023_attendance_next_day_and_prize():
    """月签累计领取，L1 存 N，回包 P/T 独立投影，同日不写；
    第三次实领的 2702 两列各入账一次，独立七日补给字段不随月签推进。"""
    import calendar
    import copy
    import json
    import state
    from handlers_impl import index as index_mod

    def assert_wire_ints(response):
        wire = json.loads(json.dumps(response))
        for key in ('seven_type', 'seven_start_time'):
            eq(type(wire[key]), int, '顶层 %s 必须序列化为 JSON 整数' % key)
            eq(type(wire['user_record_up'][key]), int,
               'user_record_up.%s 必须序列化为 JSON 整数' % key)
        for key in ('attendance_type1_day', 'attendance_type1_time'):
            eq(type(wire['attendant1'][key]), int, 'attendant1.%s 必须为 JSON 整数' % key)

    def local_noon(day):
        # 固定按北京时间 2026-12-<day> 12:00 构造，不能依赖宿主机本地时区
        # （负时区宿主机上 mktime 会落到北京次日，正确实现也会失败）。
        return calendar.timegm((2026, 12, day, 12, 0, 0)) - 8 * 3600

    for claim, keep, progress in ((1798041600, True, '25'), (1795449600, False, '25'),
                                  (None, False, '25'), (1798041601, False, '25'),
                                  (1798128000, False, '25'), (1795449600, False, '1'),
                                  (1798041600, True, '1')):
        rec = {'seven_period_start': '1793462400', 'attendance_type1_day': progress,
               'seven_attendance_days': '1,2,24'}
        if claim is not None:
            rec['attendance_claim_day'] = str(claim)
        with _TempL1({'user_record': rec}) as t, patch.object(state, 'now', return_value=1798115794):
            for key in ('seven_attendant', 'seven_attendance_days'):
                eq(handlers.index_seven_attendance('42', {})[key], '1,2,24' if keep else '')
            eq(t.read()['user_record'], rec, '签到查询不写盘')
            eq(handlers.settle_attendance_month_now(), 1, '旧月锚点需归一')
            want = dict(rec, seven_period_start='1796054400')
            if not keep:
                want.update(attendance_type1_day='1', seven_attendance_days='')
                want.pop('attendance_claim_day', None)
            eq(t.read()['user_record'], want, '仅北京时间本月可信领取日保留进度')
            with patch.object(state, 'mutate', side_effect=AssertionError('重复写盘')):
                eq(handlers.settle_attendance_month_now(), 0, '锚点归一幂等')

    day2 = 1796140800
    third_claim_seed = {'attendance_type1_day': '2', 'attendance_claim_day': str(day2),
                        'attendance_claim_ym': '2026-12', 'attendance_type1_time': '1796227200'}
    gap_seed = {'user_info': {'id': '42'}, 'item_with_user_info': [],
                'user_record': {'attendance_type1_day': '2', 'attendance_claim_day': '1798041600',
                                'attendance_type1_time': '1798128000', 'seven_period_start': '1796054400'}}
    with _TempL1(gap_seed) as t, patch.object(state, 'now', return_value=local_noon(27)):
        gap = handlers.attendance('42', {})
        eq(gap['gf_signed_day'], 2, '12/24 旧 C+1=2，断签到 12/27 只应领取第 2 格')
        eq(gap['attendant1'], {'attendance_type1_day': 3, 'attendance_type1_time': 1798387200})
        eq(t.read()['user_record']['attendance_type1_day'], '2', '旧 C+1 转为新累计 N')
        eq(t.read()['user_record']['attendance_claim_ym'], '2026-12')
        eq(index_mod._item_num(t.read(), 45), 200)
        eq(index_mod._item_num(t.read(), 10603), 0)
    with _TempL1({'user_info': {'id': '42'}}) as t, patch.object(state, 'now', return_value=local_noon(3)):
        eq(handlers.attendance('42', {})['gf_signed_day'], 1, '空档在日历第 3 天领首格')
        eq(index_mod._item_num(t.read(), 10603), 0)

    for raw, expected in (('2147483647', 2147483647), ('2147483648', 3),
                          ('-' + '9' * 120, 3), ('1_0', 3), ('-2147483648', -2147483648)):
        clock_at = local_noon(3)
        seed = {'user_info': {'id': '42'}, 'item_with_user_info': [],
                'user_record': dict(third_claim_seed, seven_type=raw)}
        with _TempL1(seed) as t, patch.object(state, 'now', return_value=clock_at):
            wire = json.loads(json.dumps(handlers.attendance('42', {})))
            assert_wire_ints(wire)
            eq(wire['gf_signed_day'], 3)
            eq(wire['attendant1'], {'attendance_type1_day': 4, 'attendance_type1_time': 1796313600})
            eq(t.read()['user_record']['attendance_type1_day'], '3')
            eq(wire['seven_type'], expected)
            eq(wire['user_record_up']['seven_type'], expected)
            for _ in range(2):
                persisted = t.read()
                eq(index_mod._item_num(persisted, 10603), 24, '2702 落盘物品数')
                eq(str(persisted['user_info']['bp_pay']), '24', '2702 落盘玩家 bp_pay')
                handlers.attendance('42', {})

    clock = {"now": local_noon(1)}
    month_start = index_mod._bj_day_start(clock["now"])
    # 锁死北京时间日界 helper 本身：避免期望值与 helper 同源、helper 被一致
    # 改错成 UTC/宿主日界后期望值也一起错值通过（2026-12-22 复核）。
    eq(month_start, 1796054400,
       "_bj_day_start(2026-12-01 12:00 北京) 必须为 2026-12-01 00:00 北京"
       " 1796054400")
    eq(index_mod._bj_day_start(1798734600), 1798732800,
       "_bj_day_start(1798734600=2027-01-01 00:30 北京) 必须为 "
       "2027-01-01 00:00 北京 1798732800")
    d = {
        "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                      "part": "0", "gem": "0", "core": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        # 种入与默认值（3 / 1641484800 / "0"）不同的真实 seven_* 值，
        # 避免顶层与 user_record_up 同时写死默认值也能蒙混过关。
        "user_record": {"seven_type": "4", "seven_spend_point": "777",
                        "seven_period_start": str(month_start)},
        "item_with_user_info": [],
        "gun_with_user_info": [],
    }

    def mutate(fn, note=""):
        return fn(d)

    with patch.multiple(state, load=lambda: d, mutate=mutate,
                        log_note=lambda msg: None,
                        now=lambda: clock["now"]), \
            patch.object(index_mod, "l1", lambda: d):
        r1 = handlers.attendance("42", {})
        assert_wire_ints(r1)
        rec = d["user_record"]
        eq(rec.get("attendance_type1_day"), "1", "首格累计 N=1")
        eq(r1["attendant1"], {"attendance_type1_day": 2, "attendance_type1_time": 1796140800},
           "首格响应 P=2、T 为次日北京零点")
        eq(rec.get("attendance_type1_time"),
           str(index_mod._bj_day_start(clock["now"]) + 86400),
           "下一可签时间仍是次日 00:00")
        eq(rec.get("attendance_type1_time"), "1796140800",
           "2026-12-01 次日 00:00 北京须为字面量 1796140800")
        up = r1.get("user_record_up")
        if not isinstance(up, dict) or not up:
            raise AssertionError("user_record_up 必须是非空 dict，实际 %r" % (up,))
        for k in ("seven_type", "seven_start_time", "seven_spend_point",
                  "seven_attendance_days"):
            if k not in up:
                raise AssertionError("user_record_up 缺 %s：%r" % (k, up))
            eq(up[k], r1[k], "user_record_up.%s 与顶层 seven_* 一致" % k)
        eq(r1.get("seven_type"), 4, "顶层 seven_type 取 user_record 真实值 4")
        eq(up.get("seven_type"), 4, "user_record_up.seven_type 真实值 4")
        eq(r1.get("seven_start_time"), month_start,
           "顶层 seven_start_time 按 seven_period_start 口径")
        eq(up.get("seven_start_time"), month_start,
           "user_record_up.seven_start_time 按 seven_period_start 口径")
        eq(r1.get("seven_spend_point"), "777",
           "顶层 seven_spend_point 取 user_record 真实值 '777'")
        eq(up.get("seven_spend_point"), "777",
           "user_record_up.seven_spend_point 真实值 '777'")
        eq(r1.get("seven_attendance_days"), "", "月签不生成七日补给签到串")
        eq(up.get("seven_attendance_days"), "", "非空 user_record_up 中仍有空的补给签到串")
        eq(r1["attendance_type1"][0].get("attendance_type"), "1",
           "月表行 attendance_type 应为 1")
        eq(d["user_info"].get("core"), "100", "day1 发 100 核心")

        # 同日重试只投影，不得保存或改累计进度。
        day1_saved = copy.deepcopy(d)
        with patch.object(state, 'save', side_effect=AssertionError('同日不得写盘')):
            r_rep = handlers.attendance("42", {})
        eq(d, day1_saved, '同日不改档')
        eq(d["user_info"].get("core"), "100", "同日重复请求不得重复发奖")
        eq(d["user_record"].get("attendance_type1_day"), "1", "同日累计仍是 1")
        eq(r_rep.get("attendant1", {}).get("attendance_type1_day"), 2,
           "重复请求响应 attendant1=2")
        eq(rec.get("attendance_type1_time"),
           str(index_mod._bj_day_start(clock["now"]) + 86400),
           "重复请求不改变下一可签时间")
        rec['attendance_claim_day'] = int(rec['attendance_claim_day'])
        handlers.attendance('42', {})
        eq(d['user_info']['core'], '100', '数字同日标记不得重复发奖')
        eq(index_mod._item_num(d, 45), 0, "day1 不应发 day2 道具")

        clock["now"] = local_noon(2)
        r2 = handlers.attendance("42", {})
        eq(d["user_record"]["attendance_type1_day"], "2", "第二格累计 N=2")
        eq(r2["attendant1"], {"attendance_type1_day": 3, "attendance_type1_time": 1796227200})
        eq(r2["seven_attendance_days"], "", "第二格不更改独立补给签到串")
        eq(index_mod._item_num(d, 45), 200, "day2 发 item 45 ×200")
        handlers.attendance("42", {})
        eq(index_mod._item_num(d, 45), 200, "day2 重复请求不重复发奖")

        clock["now"] = local_noon(3)
        r3 = handlers.attendance("42", {})
        eq(d["user_record"]["attendance_type1_day"], "3", "第三格累计 N=3")
        eq(r3["attendant1"], {"attendance_type1_day": 4, "attendance_type1_time": 1796313600})
        eq(r3["seven_attendance_days"], "", "第三格不更改独立补给签到串")
        eq(r3["user_record_up"]["seven_attendance_days"], "", "补给字段仍显式存在")
        eq(index_mod._item_num(d, 10603), 24,
           "day3 prize 2702 应发 item 10603 ×24")
        # 2702 的 5079 全列行同时带 item_ids='10603-24' 与 bp_pay=24，
        # _grant_prize→_grant_package 按全列口径同时落 user_info.bp_pay=24
        # （2026-12-22 复核确认保留并锁死该口径）。
        eq(str(d["user_info"].get("bp_pay") or "0"), "24",
           "day3 prize 2702 全列包同时发 bp_pay=24")
        handlers.attendance("42", {})
        eq(index_mod._item_num(d, 10603), 24, "day3 重复请求不重复发奖")
        eq(str(d['user_info'].get('bp_pay')), '24', 'day3 重试不重复发 bp_pay')

        d['user_record']['seven_attendance_days'] = '1,2,3'  # 七日补给已有独立历史
        r7 = handlers.index_seven_attendance("42", {})
        eq(r7.get("seven_attendant"), "1,2,3", "sevenAttendance 保留独立已签串")
        eq(r7.get("seven_attendance_days"), "1,2,3", "旧键保留")
        eq(r7.get("seven_attendance_info"), [], "旧键 seven_attendance_info 保留")

        before_guns = len(d["gun_with_user_info"])
        index_mod._grant_attendance(d, {"gun_id": "20"})
        eq(len(d["gun_with_user_info"]), before_guns + 1, "gun_id 发一份人形")
        grown = d["gun_with_user_info"][-1]
        eq(grown.get("gun_id"), "20", "新人形 gun_id=20")
        eq(grown.get("favor"), "500000", "新人形 favor=500000")
        if "20" not in str(d["user_info"].get("gun_collect") or "").split(","):
            raise AssertionError("gun_id 签到奖励未并入 gun_collect")

        # fix-2（2026-12-26）：_grant_attendance 奖励字段非数字/非有限浮点/
        # 非 dict 行必须安全回 0（不抛 OverflowError/ValueError/AttributeError），
        # 其余字段照常发放。inf/'1e999'/nan 归零后不得误发发奖、不得改档失败。
        d_bad = {
            "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                          "part": "0", "gem": "0", "core": "0",
                          "bp_pay": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "item_with_user_info": [],
            "gun_with_user_info": [],
            "prize_with_user_info": [],
        }
        before_bad = copy.deepcopy(d_bad)
        for bad_row in (
                {"mp": float("inf"), "ammo": -float("inf"),
                 "mre": float("nan"), "part": "1e999", "gem": "inf",
                 "core": "nan", "prize_id": float("inf"),
                 "gun_id": float("-inf")},
                {"mp": "abc", "ammo": "1e999", "mre": None, "part": object(),
                 "gem": "x", "core": float("inf"), "prize_id": "1e999",
                 "gun_id": "abc"},
                {"prize_id": "bad", "gun_id": "bad", "item_ids": "1-x,3-bad"},
                None, 17, "bad"):
            index_mod._grant_attendance(d_bad, bad_row)
            eq(d_bad, before_bad,
               "_grant_attendance 坏行 %r 不得抛异常/不得改档" % (bad_row,))
        # 非 dict 行按空处理；正常 int/数字串仍按旧口径发放
        index_mod._grant_attendance(d_bad, {"mp": "10", "core": "5"})
        eq(str(d_bad["user_info"].get("mp")), "10", "坏行后正常 mp=10 发放")
        eq(str(d_bad["user_info"].get("core")), "5", "坏行后正常 core=5 发放")

        # 复核 5：31 日 → 次月 1 日边界 + 北京时间口径。

        def bj_noon(y, m, day):
            return calendar.timegm((y, m, day, 12, 0, 0)) - 8 * 3600

        clock["now"] = bj_noon(2026, 12, 31)
        # 先验证断签不跳格，再用连续已领 30 格的独立种子锁死满签 P/T。
        gap = handlers.attendance("42", {})
        eq(gap['gf_signed_day'], 4)
        eq(gap['attendant1'], {'attendance_type1_day': 5, 'attendance_type1_time': 1798732800})
        eq(d['user_record']['attendance_type1_day'], '4')
        d['user_record'].update(attendance_type1_day='30', attendance_claim_day='1798560000',
                                attendance_type1_time='1798646400')
        r31 = handlers.attendance("42", {})
        eq(d["user_record"]["attendance_type1_day"], "31", "L1 存满签累计 31")
        eq(r31["attendant1"], {"attendance_type1_day": 1, "attendance_type1_time": 1798732800},
           "当月满签时客户端以 P=1 且 T 超过月末全勾")
        eq(r31["seven_attendance_days"], "1,2,3", "月签不修改独立补给串")
        eq(handlers.settle_attendance_month_now(), 0, "新账不做旧锚点归一")
        eq(d["user_record"]["attendance_type1_day"], "31", "归一不得清掉新账累计")
        # 北京时间 1 月 1 日 00:30（UTC 仍是 12/31 16:30）也必须按北京月/日。
        clock["now"] = calendar.timegm((2026, 12, 31, 16, 30, 0))
        jan_rows = index_mod._attendance_period()
        eq(len(jan_rows), 31, "北京 1 月表 31 天")
        eq(jan_rows[0].get("start_time"), "2027-01-01 00:00:00",
           "北京 1 月表首行 start_time（2026-12 也是 31 天，必须锚定年月）")
        eq(jan_rows[-1].get("end_time"), "2027-01-31 23:59:59",
           "北京 1 月表末行 end_time 必须落在 2027-01")
        eq(int(jan_rows[0]["day"]), 1, "_attendance_period 按北京时间取 1 月")
        eq(jan_rows[-1].get("day"), "31", "1 月表共 31 格")
        # 非 UTC+8 宿主机（TZ=UTC 子进程）不仅验证 1 月表，还要在真实北京
        # 日/月边界（1798734600 = 2026-12-31 16:30 UTC = 2027-01-01 00:30 BJ）
        # 实调 settle_attendance_month_now 与 handlers.attendance：否则把
        # datetime.fromtimestamp(now).day 写回实现，在 UTC 宿主上也能蒙混通过。
        import json as _json
        import tempfile
        from pathlib import Path as _Path
        probe_init = {
            "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                          "part": "0", "gem": "0", "core": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "user_record": {"attendance_type1_day": "32",
                            "seven_attendance_days": "1,2,3",
                            'seven_period_start': '1796054400',
                            'attendance_claim_day': '1798646400',
                            'attendance_type1_time': '1798732800'},
            "item_with_user_info": [], "gun_with_user_info": [],
        }
        with tempfile.TemporaryDirectory(prefix="gf_tzprobe_") as _td:
            _probe_l1 = _Path(_td) / "l1.json"
            _probe_l1.write_text(
                _json.dumps(probe_init, ensure_ascii=False), encoding="utf-8")
            cp = active_scope().python("attendance", l1=_probe_l1,
                                       env=dict(os.environ, TZ="UTC"),
                                       capture_output=True, text=True,
                                       encoding="utf-8", timeout=120)
        if cp.returncode != 0:
            raise AssertionError(
                "TZ=UTC 子进程 handler 边界失败 rc=%s out=%r err=%r"
                % (cp.returncode, cp.stdout[-400:], cp.stderr[-800:]))
        line = next((ln for ln in cp.stdout.splitlines()
                     if ln.startswith("TZPROBE:")), None)
        if line is None:
            raise AssertionError("TZ=UTC 子进程未输出 TZPROBE：%r"
                                 % (cp.stdout[-400:],))
        tzdata = _json.loads(line[len("TZPROBE:"):])
        eq(tzdata.get("len"), 31, "TZ=UTC 下北京 1 月表仍 31 天")
        eq((tzdata.get("first") or {}).get("start_time"),
           "2027-01-01 00:00:00", "TZ=UTC 下首行 start_time 仍是北京时间 2027-01")
        eq((tzdata.get("last") or {}).get("end_time"),
           "2027-01-31 23:59:59", "TZ=UTC 下末行 end_time 仍是北京时间 2027-01")
        eq(tzdata.get("settled"), 1,
           "TZ=UTC 北京 1/1 00:30 跨月 settle_attendance_month_now 应返回 1")
        eq(tzdata.get("day"), 2,
           "TZ=UTC 北京 1/1 00:30 handlers.attendance 回 attendant1=2")
        eq(tzdata.get("day_persisted"), "1", "TZ=UTC 边界累计 N=1")
        eq(tzdata.get("days"), "", "TZ=UTC 边界不生成七日签到串")
        eq(tzdata.get("core"), "100",
           "TZ=UTC 边界 attendance 应发 1 月 day1 100 核心")
        eq(str(tzdata.get("period")), "1798732800",
           "TZ=UTC 边界 settle 后锚点应为 2027-01-01 00:00 北京（字面量"
           " 1798732800）")
        clock["now"] = bj_noon(2027, 1, 1)
        prior = copy.deepcopy(d['user_record'])
        eq(handlers.settle_attendance_month_now(), 0, "新账跨月登录只投影，不写 L1")
        login = json.loads(index_mod.prepare_attendance_login(json.dumps(d)))['user_record']
        eq((login['attendance_type1_day'], login['attendance_type1_time']), ('0', '1798732800'))
        eq(d['user_record'], prior, '登录及重复归一不改旧月领取记录')
        eq(handlers.settle_attendance_month_now(), 0, "跨月归一二次调用幂等")
        core_before = int(d["user_info"].get("core") or 0)
        r1 = handlers.attendance("42", {})
        eq(d["user_record"]["attendance_type1_day"], "1", "1 月首格累计 N=1")
        eq(r1['attendant1'], {'attendance_type1_day': 2, 'attendance_type1_time': 1798819200})
        eq(d['user_record']['attendance_claim_ym'], '2027-01')
        eq(r1["seven_attendance_days"], "1,2,3", "月签跨月不改独立补给签到串")
        eq(int(d["user_info"].get("core") or 0), core_before + 100,
           "1 月 1 日发 day1 100 核心")
        jan_after = index_mod._attendance_period()
        eq(jan_after[0]["day"], "1", "1 月表第 1 行 day=1")
        eq(jan_after[0].get("start_time"), "2027-01-01 00:00:00",
           "1 月表首行 start_time 固定 2027-01-01")
        eq(jan_after[-1].get("end_time"), "2027-01-31 23:59:59",
           "1 月表末行 end_time 固定 2027-01-31")

    # 坏档健壮性：user_record=None / seven_period_start 非数字时不得 500。
    for _label, _bad_rec in (
            ("None", None),
            ("bad_period", {"seven_period_start": "abc",
                            "attendance_type1_day": "1",
                            "attendance_claim_day": "0"})):
        _bad_now = local_noon(1)
        db = {
            "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                          "part": "0", "gem": "0", "core": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "user_record": _bad_rec,
            "item_with_user_info": [], "gun_with_user_info": [],
        }

        def _mut(fn, note=""):
            return fn(db)

        with patch.multiple(state, load=lambda: db, mutate=_mut,
                            log_note=lambda msg: None,
                            now=lambda: _bad_now), \
                patch.object(index_mod, "l1", lambda: db):
            rb = handlers.attendance("42", {})
        eq(isinstance(db.get("user_record"), dict), True,
           "user_record=%s 应被归一为 dict" % _label)
        eq(db["user_record"]["attendance_type1_day"], "1", "坏档仍写首格累计")
        eq('seven_attendance_days' in db['user_record'], False, "月签不生成七日字段")
        eq(db["user_info"].get("core"), "100",
           "user_record=%s 时仍发 day1 100 核心" % _label)
        eq(rb['attendant1'], {'attendance_type1_day': 2, 'attendance_type1_time': 1796140800})
        eq(rb['seven_attendance_days'], '')

    # 复核（2026-12-22）：user_record_up 恒非空后客户端会解析
    # seven_spend_point（JsonData::get_Double）：null/""/"abc"/对象/数组/bool
    # 必须在服务端归一为 "0" 并留痕，不得把坏值原样下发导致客户端解析异常。
    # 复核（2026-12-23）：Python float() 比 C# Convert.ToDouble 宽（接受
    # "1_0"=10.0、NaN/Infinity、Unicode 数字、0x 十六进制），这些客户端
    # 必然抛 FormatException；一律按坏值回退 "0"。
    for _label, _bad_spend in (
            ("null", None), ("empty", ""), ("abc", "abc"),
            ("object", {"x": 1}), ("array", [1]), ("bool", True),
            ("underscore", "1_0"), ("underscore_edge", "_1"),
            ("nan", "NaN"), ("inf", "Infinity"), ("neginf", "-Infinity"),
            ("hex", "0x10"), ("unicode_digit", "\uff11\uff12\uff13"),
            ("fullwidth_dot", "1\uff0e5"), ("comma", "1,5"),
            ("space_inside", "1 0"), ("plus_only", "+")):
        _bad_now = local_noon(1)
        dsp = {
            "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                          "part": "0", "gem": "0", "core": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "user_record": {"seven_spend_point": _bad_spend},
            "item_with_user_info": [], "gun_with_user_info": [],
        }
        notes_sp = []

        def _mut_sp(fn, note="", _d=dsp):
            return fn(_d)

        with patch.multiple(state, load=lambda _d=dsp: _d, mutate=_mut_sp,
                            log_note=notes_sp.append,
                            now=lambda _n=_bad_now: _n), \
                patch.object(index_mod, "l1", lambda _d=dsp: _d):
            rsp = handlers.attendance("42", {})
        eq(rsp.get("seven_spend_point"), "0",
           "seven_spend_point=%s 顶层响应应回退 '0'" % _label)
        eq((rsp.get("user_record_up") or {}).get("seven_spend_point"), "0",
           "seven_spend_point=%s user_record_up 应回退 '0'" % _label)
        if not any("seven_spend_point" in str(x) and "回退" in str(x)
                   for x in notes_sp):
            raise AssertionError(
                "seven_spend_point=%s 回退未留痕：%r" % (_label, notes_sp))

    # 可转 float 的字符串/数值保持原值（"222" 与 222 不下发成 0）。
    # C# NumberStyles.Float 允许前后空白、符号、小数点与指数。
    for _label, _good_spend, _want_spend in (
            ("str222", "222", "222"), ("num222", 222, 222),
            ("float222.5", 222.5, 222.5),
            ("exp1e3", "1e3", "1e3"),
            ("dot5", ".5", ".5"),
            ("neg3.5", "-3.5", "-3.5"),
            ("spaced222", " 222 ", " 222 ")):
        _bad_now = local_noon(1)
        dsp_ok = {
            "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                          "part": "0", "gem": "0", "core": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "user_record": {"seven_spend_point": _good_spend, "seven_type": 1.0},
            "item_with_user_info": [], "gun_with_user_info": [],
        }

        def _mut_sp_ok(fn, note="", _d=dsp_ok):
            return fn(_d)

        with patch.multiple(state, load=lambda _d=dsp_ok: _d,
                            mutate=_mut_sp_ok,
                            log_note=lambda msg: None,
                            now=lambda _n=_bad_now: _n), \
                patch.object(index_mod, "l1", lambda _d=dsp_ok: _d):
            rsp_ok = handlers.attendance("42", {})
        assert_wire_ints(rsp_ok)
        eq(rsp_ok['seven_type'], 1, '旧档数值 1.0 仍接受，但下发 JSON Int')
        eq(rsp_ok.get("seven_spend_point"), _want_spend,
           "seven_spend_point=%s 应保持原值" % _label)
        eq((rsp_ok.get("user_record_up") or {}).get("seven_spend_point"),
           _want_spend,
           "seven_spend_point=%s user_record_up 应保持原值" % _label)

    # 复核：Index/sevenAttendance 对坏 user_record（str/int/bool/float/
    # list）也不得 AttributeError → 500；非 dict 按空记录回空已签串，
    # 与 attendance 的 user_record 归一保护同口径。
    for _bad_rec in ("x", 5, True, 3.5, ["a"]):
        _db_sa = {"user_record": _bad_rec, "user_info": {"id": "42"}}
        with patch.object(index_mod, "l1", lambda: _db_sa):
            r_sa = handlers.index_seven_attendance("42", {})
        eq(r_sa, {"seven_attendance_info": [],
                  "seven_attendance_days": "", "seven_attendant": ""},
           "sevenAttendance user_record=%r 应回空已签而非抛异常"
           % (_bad_rec,))

    # _grant_attendance gun_id：gun_with_user_info 坏容器（None/str/dict）归一，
    # 不得 AttributeError；dict 容器里的既有 dict 行保留。
    with patch.object(state, "log_note", lambda msg: None):
        for _bad_guns in (None, "bad",
                          {"legacy": {"id": "77", "gun_id": "20"}}):
            dg = {"user_info": {"id": "42", "gun_collect": ""},
                  "gun_with_user_info": _bad_guns}
            index_mod._grant_attendance(dg, {"gun_id": "20"})
            rows_g = dg.get("gun_with_user_info")
            if not isinstance(rows_g, list):
                raise AssertionError(
                    "gun_with_user_info=%r 应归一为 list：%r"
                    % (type(_bad_guns).__name__, rows_g))
            eq(len(rows_g), (1 if isinstance(_bad_guns, dict) else 0) + 1,
               "gun_with_user_info=%r 归一后应追加 1 行"
               % (type(_bad_guns).__name__,))
            eq(str(rows_g[-1].get("gun_id")), "20", "追加行 gun_id=20")
            if isinstance(_bad_guns, dict):
                eq(rows_g[0].get("id"), "77",
                   "dict 坏容器既有 dict 行保留")

    # 复核（2026-12-22）：user_info 坏容器（None/str/int/bool/list）时
    # _grant_attendance gun_id 分支不得 AttributeError；_new_gun_row uid 空串。
    from handlers_impl import common as _common_att
    for _bad_ui in (None, "x", 5, True, [1]):
        dg_ui = {"user_info": _bad_ui, "gun_with_user_info": [],
                 "item_with_user_info": [], "explore_info": {}}
        notes_ui = []
        with patch.object(state, "log_note", side_effect=notes_ui.append):
            index_mod._grant_attendance(dg_ui, {"gun_id": "20"})
        eq(isinstance(dg_ui.get("user_info"), dict), True,
           "user_info=%r 应归一为 dict" % (_bad_ui,))
        eq(len(dg_ui["gun_with_user_info"]), 1,
           "user_info=%r 时 gun_id 仍发 1 行人形" % (_bad_ui,))
        eq(str(dg_ui["gun_with_user_info"][0].get("user_id")), "",
           "user_info=%r 新人形 user_id 空串" % (_bad_ui,))
        if not any("user_info" in str(x) for x in notes_ui):
            raise AssertionError("user_info=%r 归一未留痕：%r"
                                 % (_bad_ui, notes_ui))
        row_direct = _common_att._new_gun_row(
            {"user_info": _bad_ui, "gun_with_user_info": []}, 20)
        eq(str(row_direct.get("user_id")), "",
           "_new_gun_row user_info=%r 回 uid 空串" % (_bad_ui,))

    # 复核（2026-12-22）：已有 item 10603 行 number 非数字（'abc'）时，
    # day3 的 prize 2702 经 _grant_package→state.add_item 不得 ValueError
    # → 500；坏 number 按 0 处理后再发 24，并留痕。
    db_badnum = {
        "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                      "part": "0", "gem": "0", "core": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "user_record": dict(third_claim_seed),
        "item_with_user_info": [
            {"id": "1", "item_id": "10603", "number": "abc",
             "last_recover_time": "0"}],
        "gun_with_user_info": [],
    }
    notes_badnum = []

    def _mut_badnum(fn, note=""):
        return fn(db_badnum)

    with patch.multiple(state, load=lambda: db_badnum, mutate=_mut_badnum,
                        log_note=notes_badnum.append,
                        now=lambda: local_noon(3)), \
            patch.object(index_mod, "l1", lambda: db_badnum):
        r_badnum = handlers.attendance("42", {})
    eq(r_badnum['gf_signed_day'], 3, '坏 number 不阻断第 3 个实领格')
    eq(r_badnum['attendant1'], {'attendance_type1_day': 4, 'attendance_type1_time': 1796313600})
    eq(db_badnum['user_record']['attendance_type1_day'], '3')
    eq(r_badnum['seven_attendance_days'], '')
    eq(index_mod._item_num(db_badnum, 10603), 24,
       "10603 number='abc' 应按 0 处理后再发 24")
    eq(str(db_badnum["user_info"].get("bp_pay") or "0"), "24",
       "坏 number 档 prize 2702 仍发 bp_pay=24")
    if not any("非数字" in str(x) for x in notes_badnum):
        raise AssertionError("10603 number='abc' 按 0 处理未留痕：%r"
                             % (notes_badnum,))

    # 复核 2026-12-25：月表必须在事务锁内按传入的同一个 now 生成和发奖，
    # 跨月（12/31 23:59:59 → 1/1 00:00:00 北京）与跨年不能被锁外时序替换。
    month_probe = {
        "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                      "part": "0", "gem": "0", "core": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "user_record": {"attendance_type1_day": "32",
                        "attendance_claim_day": "1798646400",
                        "seven_period_start": "1796054400",
                        "seven_attendance_days": "1,2,3"},
        "item_with_user_info": [], "gun_with_user_info": [],
    }

    # 跨年：锁内唯一一次 state.now() = 2027-01-01 00:00 北京（1798732800）。
    with patch.multiple(state, load=lambda: month_probe,
                        mutate=lambda fn, note="": fn(month_probe),
                        log_note=lambda msg: None,
                        now=lambda: 1798732800):
        r_month = handlers.attendance("42", {})
    eq(len(r_month["attendance_type1"]), 31, "跨年 1 月表 31 格")
    eq(str(r_month["attendance_type1"][0].get("start_time")),
       "2027-01-01 00:00:00", "跨年响应首行锚定 2027-01-01")
    eq(str(r_month["attendance_type1"][-1].get("end_time")),
       "2027-01-31 23:59:59", "跨年响应末行锚定 2027-01-31")
    eq(r_month.get("attendant1", {}).get("attendance_type1_day"), 2,
       "跨年响应 attendant1 次日=2")
    eq(str(month_probe["user_record"].get("attendance_claim_day")),
       "1798732800", "跨年写入 1/1 claim_day 与同一 now 一致")
    eq(month_probe['user_record']['attendance_claim_ym'], '2027-01', '跨年新账归属 1 月')
    eq(month_probe['user_record']['attendance_type1_day'], '1')
    eq(month_probe['user_record']['seven_period_start'], '1796054400', '不重写旧七日字段')
    eq(month_probe['user_record']['seven_attendance_days'], '1,2,3', '不重写旧七日签到串')
    eq(r_month['seven_attendance_days'], '1,2,3')
    eq(r_month.get("attendant1", {}).get("attendance_type1_time"),
       1798819200, "跨年下一可签时间 = 1/2 00:00 北京")
    eq(r_month['user_record_up']['seven_attendance_days'], '1,2,3',
       "跨年 user_record_up 仍回独立补给记录")
    eq(str(month_probe["user_info"].get("core")), "100",
       "跨年 1/1 发首格 100 核心（非 12 月错格）")

    # 时钟在锁外/锁内交错跨年（先 12/31 23:59:59，再 1/1 00:00:00）：
    # 返回月表与写入记录必须来自同一月份、同一 now。
    seq_race = iter([1798732799, 1798732800])
    month_race = copy.deepcopy(month_probe)
    month_race["user_record"].update(
        attendance_type1_day='31', attendance_claim_day='1798646400',
        attendance_claim_ym='2026-12', attendance_type1_time='1798732800',
        seven_period_start='1796054400', seven_attendance_days='1,2,3')
    with patch.multiple(
            state, load=lambda: month_race,
            mutate=lambda fn, note="": fn(month_race),
            log_note=lambda msg: None,
            now=lambda: next(seq_race, 1798732800)):
        r_race_att = handlers.attendance("42", {})
    rows_race = r_race_att["attendance_type1"]
    if str(rows_race[0].get("start_time")) == "2026-12-01 00:00:00":
        eq(str(month_race["user_record"].get("attendance_claim_day")),
           "1798646400", "12 月表必须配 12/31 claim_day")
        eq(str(month_race["user_record"].get("seven_period_start")),
           "1796054400", "12 月表必须配 12 月锚点")
        eq(r_race_att['attendant1'], {'attendance_type1_day': 1, 'attendance_type1_time': 1798732800},
           "12/31 满签投影且同日不写")
    else:
        eq(str(rows_race[0].get("start_time")), "2027-01-01 00:00:00",
           "月表月份只能为 12 或 1")
        eq(str(month_race["user_record"].get("attendance_claim_day")),
           "1798732800", "1 月表必须配 1/1 claim_day")
        eq(month_race['user_record']['attendance_claim_ym'], '2027-01', '1 月表配 1 月新账')
        eq(month_race['user_record']['seven_period_start'], '1796054400', '不改七日字段')
        eq(r_race_att.get("attendant1", {}).get("attendance_type1_day"), 2,
           "1/1 响应 attendant1=2")

    # 北京时间跨月（11/30 → 12/1，非 UTC 日界）。
    month_probe2 = copy.deepcopy(month_probe)
    month_probe2['user_record'] = {
        'attendance_type1_day': '31', 'attendance_claim_day': '1795968000',
        'attendance_type1_time': '1796054400', 'seven_period_start': '1793462400',
        'seven_attendance_days': '1,2',
    }
    with patch.multiple(
            state, load=lambda: month_probe2,
            mutate=lambda fn, note="": fn(month_probe2),
            log_note=lambda msg: None, now=lambda: 1796054400):
        r_m2 = handlers.attendance("42", {})
    eq(len(r_m2["attendance_type1"]), 31,
       "11→12 跨月响应为 12 月表（31 格）")
    eq(str(r_m2["attendance_type1"][0].get("start_time")),
       "2026-12-01 00:00:00", "12 月表首行锚定 2026-12-01")
    eq(r_m2.get("attendant1", {}).get("attendance_type1_day"), 2,
       "12/1 当日响应次日=2")
    eq(str(month_probe2["user_record"].get("attendance_claim_day")),
       "1796054400", "12/1 写入 claim_day=1796054400")
    eq(month_probe2['user_record']['attendance_claim_ym'], '2026-12')
    eq(month_probe2['user_record']['attendance_type1_day'], '1', '跨月首格累计 1')
    eq(month_probe2['user_record']['seven_period_start'], '1793462400', '不重写七日锚点')
    eq(month_probe2['user_record']['seven_attendance_days'], '1,2', '不重写七日补给串')
    # 12/2 次日再次签到：时间与已签进度递增。
    with patch.multiple(
            state, load=lambda: month_probe2,
            mutate=lambda fn, note="": fn(month_probe2),
            log_note=lambda msg: None, now=lambda: 1796140800):
        r_m2b = handlers.attendance("42", {})
    eq(r_m2b.get("attendant1", {}).get("attendance_type1_day"), 3,
       "12/2 次日响应为 3")
    eq(r_m2b.get("attendant1", {}).get("attendance_type1_time"), 1796227200,
       "12/2 下一次可签时间为 12/3 00:00 北京")
    eq(month_probe2['user_record']['attendance_type1_day'], '2', '12/2 累计 2')
    eq(month_probe2['user_record']['seven_attendance_days'], '1,2', '七日补给串未变')
    # 同日 12/2 重试：不重复发奖、已签进度与下一可签时间不变。
    core_before_retry = month_probe2["user_info"].get("core")
    item45_before = index_mod._item_num(month_probe2, 45)
    stamp_snap = copy.deepcopy(month_probe2["user_record"])
    with patch.multiple(
            state, load=lambda: month_probe2,
            mutate=lambda fn, note="": fn(month_probe2),
            log_note=lambda msg: None, now=lambda: 1796140800):
        r_m2c = handlers.attendance("42", {})
    eq(r_m2c.get("attendant1", {}).get("attendance_type1_day"), 3,
       "同日重试仍返回 3")
    eq(month_probe2["user_info"].get("core"), core_before_retry,
       "同日重试不发 core")
    eq(index_mod._item_num(month_probe2, 45), item45_before,
       "同日重试不发 day2 道具")
    eq(str(month_probe2["user_record"].get("attendance_claim_day")),
       "1796140800", "同日重试 claim_day 不变")
    eq(month_probe2['user_record'], stamp_snap, '同日重试整条记录不变')
    eq(month_probe2["user_record"].get("attendance_type1_time"),
       stamp_snap.get("attendance_type1_time"), "同日重试下一可签时间不变")

    # 复核（2026-12-24）：attendance 的 seven_type / seven_start_time 也用
    # ASCII 数字白名单（与 seven_spend_point 一致）——Python float 会接受
    # "1_0"、Unicode 数字、NaN 等 C# Convert 必然抛异常的写法；统一回默认值。
    eq(index_mod._attendance_whitelist_int('+1', -1), 1, '允许正号整数')
    eq(index_mod._attendance_whitelist_int('1e3', -1), -1, '整数拒绝指数')
    for _bad_num, _want_type, _want_start in (
            ('1e3', 3, 1641484800),
            ("1_0", 3, 1641484800), ("\uff11", 3, 1641484800),
            ("NaN", 3, 1641484800), ("inf", 3, 1641484800),
            ("1 0", 3, 1641484800), ("abc", 3, 1641484800)):
        d_bn = {
            "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                          "part": "0", "gem": "0", "core": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "user_record": {"seven_type": _bad_num,
                            "seven_period_start": _bad_num,
                            "seven_spend_point": "777"},
            "item_with_user_info": [], "gun_with_user_info": [],
        }

        def _mut_bn(fn, note="", _d=d_bn):
            return fn(_d)

        with patch.multiple(state, load=lambda _d=d_bn: _d, mutate=_mut_bn,
                            log_note=lambda msg: None,
                            now=lambda: local_noon(1)), \
                patch.object(index_mod, "l1", lambda _d=d_bn: _d):
            r_bn = handlers.attendance("42", {})
        eq(r_bn.get("seven_type"), _want_type,
           "seven_type=%r 应按 ASCII 白名单回退默认 3" % (_bad_num,))
        eq(r_bn.get("seven_start_time"), _want_start,
           "seven_period_start=%r 应按 ASCII 白名单回退协议默认值" % (_bad_num,))
        eq(r_bn["user_record_up"].get("seven_type"), _want_type,
           "user_record_up.seven_type=%r 一致回退" % (_bad_num,))
        eq(r_bn["user_record_up"].get("seven_start_time"), _want_start,
           "user_record_up.seven_start_time=%r 一致回退" % (_bad_num,))
        eq(d_bn['user_record']['seven_period_start'], _bad_num, '月签不写七日字段')
        eq(d_bn['user_record']['attendance_claim_ym'], '2026-12', '新月签锚点独立')
        eq(index_mod._attendance_safe_int(_bad_num, 9), 9,
           "attendance_safe_int(%r) 白名单回退 9" % (_bad_num,))


def _wish_rejection(reason):
    return {'_wish_error': reason, 'develop_result': None, 'wish_gun_with_user': None}


def t_v023_wish_quick_cost_and_invalid():
    """锚定构筑：quick 按 槽数×special_develop_quickInput 扣 item3；多槽
    develop_result 完整；非 quick 不扣 item3 且 develop_act_info.develop_type
    取事件 condition（1/2）；缺 wish_gun_num 或无效目标走拒单，构筑拒绝显式两键 null；
    1850/4916/4928 三类事件正常。"""
    import copy
    import json
    import state
    from handlers_impl import index as index_mod
    from handlers_impl import sangvis, common

    now = 1797000000  # 三个事件都处于活动窗口内
    events = {
        "1850": {
            "id": "1850", "code": "wishGunDevelop",
            "condition": "develop_type:1;gun_pool:20,46;"
                         "rank_weight_add_num:500,500;wish_griffin_num:30,30;"
                         "wish_gun_num:2",
            "start_time": 1619798400, "end_time": 2142208800,
        },
        "4916": {
            "id": "4916", "code": "wishGunDevelop",
            "condition": "develop_type:1;gun_pool:148,245;"
                         "rank_weight_add_num:1200,1200;wish_griffin_num:50,50;"
                         "wish_gun_num:1",
            "start_time": 1796054400, "end_time": 1798732799,
        },
        "4928": {
            "id": "4928", "code": "wishGunDevelop",
            "condition": "develop_type:2;gun_pool:351,353;"
                         "rank_weight_add_num:350,100;wish_griffin_num:25,15;"
                         "wish_gun_num:1",
            "start_time": 1796054400, "end_time": 1798732799,
        },
    }

    def fake_roll_gun(mp=0, ammo=0, mre=0, part=0, input_level=0,
                      build_heavy=0, costs=None, rate_target=None, tier_notes=None):
        if rate_target:
            return 0.02
        return 46

    def fixture(eid, target, item3=50, evs=None):
        return {
            "user_info": {"id": "42", "max_build_slot": "6", "maxgun": "470",
                          "mp": "100000", "ammo": "100000", "mre": "100000",
                          "part": "100000"},
            "explore_info": {"mp": "100000", "ammo": "100000",
                             "mre": "100000", "part": "100000"},
            "event_info": evs if evs is not None else events,
            "wish_gun_with_user_info": [
                {"id": "1132", "user_id": "42", "event_id": eid,
                 "wish_gun": target, "wish_gun_probability": "0",
                 "wish_gun_probability_add": "0", "wish_gun_count": "",
                 "wish_gun_num": "", "start_time": "0", "end_time": "0"}],
            "item_with_user_info": [
                {"id": "100", "item_id": "1", "number": "100",
                 "last_recover_time": "0"},
                {"item_id": "3", "number": str(item3),
                 "last_recover_time": "0"},
            ],
            "gun_with_user_info": [],
            "develop_act_info": [],
            "_build_pending": {},
        }

    qi = max(1, common._game_config_int("special_develop_quickInput", 10))
    eq(qi, 10, "special_develop_quickInput 配置应读到 10")

    event_id, target = '1850', '20'
    req = {'event_id': event_id, 'build_slots': [1]}
    d_bad = fixture(event_id, target)
    bad_formula = {'id': 'synthetic-5068', 'develop_type': '1', 'type': '1',
                   'mp': 'abc', 'ammo': '400', 'mre': '400', 'part': '400'}
    with _TempL1(d_bad) as t, patch.object(state, 'now', return_value=now), \
            patch.object(sangvis, '_stc_rows', return_value=[['20'] + [''] * 8 + ['1']]), \
            patch.object(common, '_stc_zip_rows', return_value=[bad_formula]):
        before = t.path.read_bytes()
        view = json.loads(sangvis.prepare_wish_login(before.decode('utf-8'), now))
        row = view['wish_gun_with_user_info'][0]
        eq((row['wish_gun'], row['wish_gun_probability'], row['wish_gun_probability_add']), ('20', '0', '0'))
        eq(handlers.gun_set_wish_gun('42', {'event_id': event_id, 'gun_id': target}),
           {'_wish_error': 'event or selection'})
        eq(handlers.gun_wish_gun_develop('42', dict(req, if_quick=1)), _wish_rejection('event or selection'))
        eq(t.path.read_bytes(), before, '坏配方不能扣资源/契约或写档')
        notes = state.L1_LOG.read_text(encoding='utf-8')
        eq('1850 的 5068 配方 id=synthetic-5068' in notes and '资源 mp' in notes, True)

    for rand, previous in ((0, 4), (9999, 29)):
        dh = fixture(event_id, target)
        dh['wish_gun_with_user_info'][0]['wish_gun_count'] = f'20:{previous}'
        with _memory_player(dh), patch.object(state, 'now', return_value=now), \
                patch.object(index_mod, 'roll_gun', side_effect=fake_roll_gun), \
                patch('random.randrange', return_value=rand) as draw:
            rh = handlers.gun_wish_gun_develop('42', dict(req, if_quick=1))
        draw.assert_called_once_with(10000)
        eq([(x['gun_id'], x['wish_gun']) for x in rh['develop_result']], [(20, 20)])
        eq([str(x['gun_id']) for x in dh['gun_with_user_info']], ['20'])
        eq(dh['wish_gun_with_user_info'][0]['wish_gun_num'], '20:1')
        eq(dh['wish_gun_with_user_info'][0]['wish_gun_count'], '20:0')
        eq(dh['wish_gun_with_user_info'][0]['wish_gun_probability_add'], '0')
        eq(common._item_num(dh, 3), 50 - qi)

    def only_target(*args, rate_target=None, **kwargs):
        return 0.02 if rate_target is not None else 20

    dp = fixture(event_id, target)
    snap = copy.deepcopy(dp)
    with _memory_player(dp), patch.object(state, 'now', return_value=now), \
            patch.object(index_mod, 'roll_gun', side_effect=only_target) as roll, \
            patch('random.randrange', side_effect=[0, 9999]):
        eq(handlers.gun_wish_gun_develop('42', dict(req, build_slots=[1, 2], if_quick=1)),
           _wish_rejection('pool'), '首槽命中、次槽普通池始终滚到目标则整单拒绝')
        eq(sum('rate_target' not in c.kwargs for c in roll.call_args_list), 64)
        # 概率计算可更新内存提示字段；失败不提交余额、次数或产物。
        for key in ('user_info', 'explore_info', 'item_with_user_info', 'gun_with_user_info', 'develop_act_info', '_build_pending'):
            eq(dp[key], snap[key], key)
        for key in ('wish_gun_count', 'wish_gun_num'):
            eq(dp['wish_gun_with_user_info'][0][key], snap['wish_gun_with_user_info'][0][key], key)
        fallback = {'wish_gun': '20'}
        eq(sangvis._wish_rates({}, fallback, ({'condition': 'gun_pool:46'},
                            dict.fromkeys(state.WALLET_KEYS, 400), 1, 1), 50), 200)
        eq(fallback['wish_gun_probability_add'], '0')

    for extra in ({}, {'if_quick': None}, {'if_quick': True}, {'if_quick': 1.0}):
        df = fixture(event_id, target)
        before = copy.deepcopy(df)
        with _memory_player(df), patch.object(state, 'now', return_value=now), \
                patch.object(index_mod, 'roll_gun', side_effect=fake_roll_gun), \
                patch('random.randrange', return_value=9999):
            rf = handlers.gun_wish_gun_develop('42', {**req, **extra})
        eq(common._item_num(df, 3), 50, '缺键和非法显式值均不扣快建契约')
        if extra:
            eq(rf, _wish_rejection('slots'))
            eq(df, before, '非法显式值整档不变')
        else:
            eq([r['gun_id'] for r in rf['develop_result']], [46])
            eq(common._item_num(df, 1), 99, '缺键是合法普通构筑，仍扣制造契约')

    # quick=1：两槽，扣 2×qi 张 item3，产物直接落枪行
    d = fixture("1850", "20")
    with _memory_player(d), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
            patch("random.randrange", return_value=9999):
        resp = handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1, 2], "if_quick": "1"})
        eq(set(resp), {'develop_result', 'wish_gun_with_user'}, '快造必须返回两键')
        res = resp.get("develop_result")
        if not isinstance(res, list):
            raise AssertionError("develop_result 应为数组：%r" % (resp,))
        eq(len(res), 2, "develop_result 长度=槽数")
        eq([r.get("slot") for r in res], [1, 2], "槽位回显")
        for r in res:
            if not int(r.get("gun_id") or 0) > 0:
                raise AssertionError("quick 每槽 gun_id 必须 > 0：%r" % (r,))
            if not int(r.get("gun_with_user_id") or 0) > 0:
                raise AssertionError("quick 产物未落 gun_with_user_info：%r" % (r,))
        eq(common._item_num(d, 3), 50 - 2 * qi,
           "item3 扣减 = 槽数×qi")
        eq(common._item_num(d, 1), 100 - 2, "制造契约 item1 扣 N")
        eq(d["explore_info"]["mp"], str(100000 - 400 * 2), "四资源按槽数扣")
        eq(len(d["gun_with_user_info"]), 2, "quick 落 2 行人形")
        row = next(r for r in d["wish_gun_with_user_info"]
                   if str(r.get("event_id")) == "1850")
        eq(resp['wish_gun_with_user'], {k: row[k] for k in (
            'event_id', 'wish_gun', 'wish_gun_probability', 'wish_gun_probability_add',
            'wish_gun_count', 'wish_gun_num')}, '快造回显实际提交的活动进度对象')
        eq(row.get("wish_gun_count"), "20:2", "quick 更新 wish 计数")
        eq(row.get("wish_gun_probability"), "200", "quick 更新概率")
        eq(d.get("develop_act_info"), [], "quick 不写 develop_act_info")

    # 边界（复核 1）：槽数 2、qi=10、item3=10 → 10 < n*qi=20。旧检查若退回
    # `_item_num(d,3) < n` 仍会通过并被扣成负数；这里断言拒绝且资源零改动。
    d_edge = fixture("1850", "20", item3=10)
    edge_wallet = {k: d_edge["explore_info"][k]
                   for k in ("mp", "ammo", "mre", "part")}
    with _memory_player(d_edge), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
            patch("random.randrange", return_value=9999):
        resp = handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1, 2], "if_quick": "1"})
        eq(resp, _wish_rejection('funds'), 'item3 小于槽数×quickInput 时拒绝')
        eq(common._item_num(d_edge, 3), 10, "拒绝时 item3 不得扣成负数")
        eq(common._item_num(d_edge, 1), 100, "拒绝时不扣 item1")
        eq({k: d_edge["explore_info"][k] for k in edge_wallet}, edge_wallet,
           "拒绝时不扣四资源")
        eq(len(d_edge.get("gun_with_user_info") or []), 0, "拒绝时不落枪行")

    # quick=0：非 quick 路径不扣 item3，develop_act_info.develop_type=事件值
    d_nq = fixture("4928", "351")
    with _memory_player(d_nq), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
            patch("random.randrange", return_value=9999):
        resp = handlers.gun_wish_gun_develop("42", {
            "event_id": "4928", "build_slots": [1, 2], "if_quick": "0"})
        eq(set(resp), {'develop_result', 'wish_gun_with_user'}, '非快造必须返回两键')
        res = resp.get("develop_result") or []
        eq(len(res), 2, "非 quick develop_result 长度=槽数")
        for r in res:
            if not int(r.get("gun_id") or 0) > 0:
                raise AssertionError("非 quick 每槽 gun_id 必须 > 0：%r" % (r,))
            eq(r.get("gun_with_user_id"), 0, "非 quick 不落枪行")
        eq(common._item_num(d_nq, 3), 50, "非 quick 不得扣 item3")
        eq(len(d_nq["gun_with_user_info"]), 0, "非 quick 产物留在计时槽")
        acts = d_nq.get("develop_act_info") or []
        eq(len(acts), 2, "非 quick 写 2 条 develop_act_info")
        eq([str(a.get("build_slot")) for a in acts], ["1", "2"], "act 槽位")
        for a, r in zip(acts, res):
            eq(str(a.get("develop_type")), "2",
               "develop_type 取自事件 condition（4928=2）")
            eq(str(a.get("gun_id")), str(r.get("gun_id")), "act gun_id 对账")
            eq(str(a.get("start_time")), str(now), "act start_time")
            for k in ("id", "wish_gun", "item_type", "is_produce"):
                if k not in a:
                    raise AssertionError("develop_act_info 缺键 %s：%r" % (k, a))
        eq(sorted((d_nq.get("_build_pending") or {}).keys()), ["1", "2"],
           "非 quick 写 _build_pending")
        for k in ("wish_gun_probability", "wish_gun_probability_add"):
            if not isinstance(resp.get("wish_gun_with_user"), dict) \
                    or k not in resp["wish_gun_with_user"]:
                raise AssertionError("非 quick 响应缺 %s：%r" % (k, resp))
        row = next(r for r in d_nq["wish_gun_with_user_info"]
                   if str(r.get("event_id")) == "4928")
        eq(row.get("wish_gun_count"), "351:2", "非 quick 更新 wish 计数")

    for inactive in ({}, {'4928': dict(events['4928'], end_time=now-1)}):
        for raw in ({}, {'wish_gun_with_user_info': None}):
            raw['event_info'] = inactive
            login = json.loads(sangvis.prepare_wish_login(json.dumps(raw), now))
            eq(login['wish_gun_with_user_info'], [], '无活动仍归一空愿望表')
    duplicate = copy.deepcopy(events)
    duplicate['4928']['condition'] = 'develop_type:1;' + events['4928']['condition']
    player = fixture('4928', '351', evs=duplicate)
    with _memory_player(player), patch.object(state, 'now', return_value=now), \
            patch.object(index_mod, 'roll_gun', side_effect=fake_roll_gun), \
            patch('random.randrange', return_value=9999):
        handlers.gun_wish_gun_develop('42', {'event_id': '4928', 'build_slots': [1, 2], 'if_quick': '0'})
        eq([a['develop_type'] for a in player['develop_act_info']], ['2', '2'], '重复配置按末项建行')
        eq(player['explore_info'], d_nq['explore_info'], '重复配置与类型2配方扣费相同')

    # 三类 develop_type 事件（1850/4916/4928）配置均能解析
    d_ev = fixture("1850", "20")
    with _memory_player(d_ev), patch.object(state, "now", return_value=now):
        for eid, target in (("1850", "20"), ("4916", "148"),
                            ("4928", "351")):
            cfg = sangvis._wish_config(d_ev, eid, target)
            if not cfg:
                raise AssertionError("事件 %s 目标 %s 配置解析失败" % (eid, target))
            eq(sangvis._wish_develop_type(cfg[0]),
               "2" if eid == "4928" else "1", "develop_type 解析")

    # setWishGun：无效目标/活动回结构化错误交网关 202；合法目标回两个概率键。
    d_sw = fixture("1850", "0", evs=events)
    with _memory_player(d_sw), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
        denied = {'_wish_error': 'event or selection'}
        eq(handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                            "gun_id": "9999"}),
           denied, 'setWishGun 无效目标不得成功')
        eq(handlers.gun_set_wish_gun("42", {"event_id": "nope",
                                            "gun_id": "20"}),
           denied, 'setWishGun 无效事件不得成功')
        ok = handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                              "gun_id": "20"})
        eq(set(ok), {"wish_gun_probability", "wish_gun_probability_add"},
           "合法目标响应两键")
        if not ok.get("wish_gun_probability"):
            raise AssertionError("合法目标概率应为真实非零值：%r" % (ok,))
        eq(d_sw.get("wish_gun_with_user_info")[0].get("wish_gun"), "20",
           "合法目标写入 wish_gun")

    # 复核（2026-12-23）：无效目标/事件只读预检——不进入 state.mutate（不重写
    # l1.json、不追加通用 note），仅留具体原因日志；响应仍固定两键 0。
    d_sw0 = fixture("1850", "0", evs=events)
    notes_sw0 = []
    with _TempL1(d_sw0) as t_sw0, \
            patch.object(state, "log_note", side_effect=notes_sw0.append), \
            patch.object(state, 'mutate', wraps=state.mutate) as muts_sw0, \
            patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
        before_sw0 = t_sw0.path.read_bytes()
        mtime_sw0 = t_sw0.path.stat().st_mtime_ns
        eq(handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                            "gun_id": "9999"}),
           {'_wish_error': 'event or selection'},
           "只读预检：setWishGun 无效目标仍回两键 0")
        eq(handlers.gun_set_wish_gun("42", {"event_id": "nope",
                                            "gun_id": "20"}),
           {'_wish_error': 'event or selection'},
           "只读预检：setWishGun 无效事件仍回两键 0")
        eq(muts_sw0.call_count, 2, '两次锁内校验均应中止事务')
        eq(t_sw0.path.read_bytes(), before_sw0,
           "invalid setWishGun 不得重写 l1.json")
        eq(t_sw0.path.stat().st_mtime_ns, mtime_sw0,
           "invalid setWishGun l1.json mtime 不变")
        if any("Gun/setWishGun event=" in str(x) for x in notes_sw0):
            raise AssertionError(
                "invalid setWishGun 不得写通用 mutate note：%r" % (notes_sw0,))
        # 拒单在真实事务内抛出，不执行保存；网关会记录明确的拒绝原因。
        _gateway_request(state, 'Gun/setWishGun', {'event_id': 'nope', 'gun_id': '20'},
                         '请重新选择有效的定向目标。')
    # 无效事件 develop：同样不 mutate/不重写 l1.json，仍回 _wish_error
    d_dv0 = fixture("1850", "20", evs=events)
    notes_dv0 = []
    with _TempL1(d_dv0) as t_dv0, \
            patch.object(state, "log_note", side_effect=notes_dv0.append), \
            patch.object(state, 'mutate', wraps=state.mutate) as muts_dv0, \
            patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
        before_dv0 = t_dv0.path.read_bytes()
        resp_dv0 = handlers.gun_wish_gun_develop("42", {
            "event_id": "nope", "build_slots": [1], "if_quick": "0"})
        eq(resp_dv0, _wish_rejection('event or selection'), '无效活动不得造枪')
        eq(muts_dv0.call_count, 1, '有效槽形的坏活动经锁内校验并中止事务')
        eq(t_dv0.path.read_bytes(), before_dv0, '无效活动不得重写 l1.json')
        _gateway_request(state, 'Gun/wishGunDevelop', {'event_id': 'nope', 'build_slots': [1], 'if_quick': 0},
                         '请重新选择有效的定向目标。')

    for field in ('start_time', 'end_time'):
        for bad in (float('inf'), -float('inf')):
            ev = {'1850': dict(events['1850'], **{field: bad})}
            player = fixture('1850', '20', evs=ev)
            before = copy.deepcopy(player)
            with _memory_player(player), patch.object(state, 'now', return_value=now):
                txt = json.dumps(dict(player, wish_gun_with_user_info=[]))
                eq(sangvis.prepare_wish_login(txt, now), txt, '坏时间不开放活动')
                eq(handlers.gun_set_wish_gun('42', {'event_id': '1850', 'gun_id': '20'}),
                   {'_wish_error': 'event or selection'}, '坏时间不选择')
                resp = handlers.gun_wish_gun_develop('42', {
                    'event_id': '1850', 'build_slots': [1], 'if_quick': '1'})
                eq(resp, _wish_rejection('event or selection'), '坏时间不开发')
                eq(player, before, '坏时间不落账')

    # 事件缺 wish_gun_num：不抛异常；登录预处理/选择/开发均安全拒绝
    bad_event = {
        "4900": {
            "id": "4900", "code": "wishGunDevelop",
            "condition": "develop_type:1;gun_pool:20,46;"
                         "rank_weight_add_num:500,500;wish_griffin_num:30,30",
            "start_time": 1619798400, "end_time": 2142208800,
        }
    }
    d_bad = fixture("4900", "20", evs=bad_event)
    d_bad['wish_gun_with_user_info'][0].update(
        wish_gun_probability='200', wish_gun_probability_add='50')  # 旧快照残留
    notes = []
    with _TempL1(d_bad) as bad_disk, \
            patch.object(state, "log_note", side_effect=notes.append), \
            patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
        before = bad_disk.path.read_bytes()
        eq(sangvis._wish_config(d_bad, "4900", "20"), None,
           "缺 wish_gun_num 的配置返回 None 而非 KeyError")
        # 复核 2：缺 wish_gun_num 必须留日志（事件 id + 原因），不能静默。
        if not any("wish_gun_num" in n and "4900" in n for n in notes):
            raise AssertionError("缺 wish_gun_num 未记录事件 id/原因：%r" % (notes,))
        eq(handlers.gun_set_wish_gun("42", {"event_id": "4900",
                                            "gun_id": "20"}),
           {'_wish_error': 'event or selection'},
           "缺 wish_gun_num 时 setWishGun 回两键 0")
        bad_resp = handlers.gun_wish_gun_develop("42", {
            "event_id": "4900", "build_slots": [1], "if_quick": "0"})
        eq(bad_resp, _wish_rejection('event or selection'), '缺 wish_gun_num 不造枪')
        # 缺 wish_gun_num 拒绝时钱包/item1/item3/枪行均零改动
        saved = bad_disk.read()
        eq(common._item_num(saved, 1), 100, "缺 wish_gun_num 不扣 item1")
        eq(common._item_num(saved, 3), 50, "缺 wish_gun_num 不扣 item3")
        eq({k: saved["explore_info"][k]
            for k in ("mp", "ammo", "mre", "part")},
           {k: "100000" for k in ("mp", "ammo", "mre", "part")},
           "缺 wish_gun_num 不扣四资源")
        eq(saved.get("gun_with_user_info"), [], "缺 wish_gun_num 不落枪行")
        login = json.loads(sangvis.prepare_wish_login(before.decode('utf-8'), now))
        row = next(r for r in login['wish_gun_with_user_info'] if r['event_id'] == '4900')
        eq(row['wish_gun'], '20', '登录保留配置池中的既有目标')
        for key in ('wish_gun_probability', 'wish_gun_probability_add'):
            eq(str(row[key]), '0', '无可用配置不显示概率')
        eq(bad_disk.path.read_bytes(), before, '拒单及登录投影均不重写临时档')

    # v0.2.0 目标 gun_id=0 / 无效目标：Gun/wishGunDevelop 直接拒绝且零扣费
    for quick in ("0", "1"):
        d_inv = fixture("1850", "0")
        before_inv = json.loads(json.dumps(d_inv, ensure_ascii=False))
        with _memory_player(d_inv), \
                patch.object(state, "now", return_value=now), \
                patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
                patch("random.randrange", return_value=9999):
            resp_inv = handlers.gun_wish_gun_develop("42", {
                "event_id": "1850", "build_slots": [1],
                "if_quick": quick})
            eq(resp_inv, _wish_rejection('event or selection'),
               '目标 gun_id=0 拒绝且显式两键为 null')
            eq(d_inv, before_inv,
               "目标 gun_id=0 拒绝时钱包/item1/item3/枪行零改动 quick=%s"
               % quick)
            eq(common._item_num(d_inv, 1), 100,
               "无效目标不扣 item1 quick=%s" % quick)
            eq(common._item_num(d_inv, 3), 50,
               "无效目标不扣 item3 quick=%s" % quick)
            eq(len(d_inv.get("gun_with_user_info") or []), 0,
               "无效目标不落枪行 quick=%s" % quick)

    # 坏档健壮性（复核 4）：event_info 值非 dict / wish 行非 dict / 带空格
    # develop_type 均安全处理，不抛异常。
    bad_events = {"1850": "not-a-dict", "4916": 17}
    d_badcfg = fixture("1850", "20", evs=bad_events)
    with _memory_player(d_badcfg), patch.object(state, "now", return_value=now):
        eq(sangvis._wish_config(d_badcfg, "1850", "20"), None,
           "event_info 值非 dict 时 _wish_config 安全回 None")
        eq(handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1], "if_quick": "1"}),
           _wish_rejection('event or selection'),
           "event_info 值非 dict 时 develop 安全拒绝")
        eq(handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                            "gun_id": "20"}),
           {'_wish_error': 'event or selection'},
           "event_info 值非 dict 时 setWishGun 回两键 0")
    d_badrow = fixture("1850", "20")
    d_badrow["wish_gun_with_user_info"] = ["bad-row", 12, None]
    with _memory_player(d_badrow), patch.object(state, "now", return_value=now):
        eq(sangvis._wish_row(d_badrow, "1850"), None,
           "wish_gun_with_user_info 含非 dict 行时 _wish_row 安全回 None")
        eq(handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1], "if_quick": "1"}),
           _wish_rejection('event or selection'),
           "wish 行非 dict 时 develop 安全拒绝")

    # 复核：超长十进制目标（5000 位）不得触发 Python 4.3k 位 int 限制的
    # ValueError → 500；_wish_config / _wish_rates / setWishGun / develop
    # 全部统一走 _wish_int 的安全判定。
    huge_target = "9" * 5000
    huge_events = {
        "1850": {
            "id": "1850", "code": "wishGunDevelop",
            "condition": "develop_type:1;gun_pool:" + huge_target + ",20;"
                         "rank_weight_add_num:500,500;wish_griffin_num:30,30;"
                         "wish_gun_num:2",
            "start_time": 1619798400, "end_time": 2142208800,
        }
    }
    d_huge = fixture("1850", huge_target, evs=huge_events)
    with _memory_player(d_huge), patch.object(state, "now", return_value=now):
        eq(sangvis._wish_config(d_huge, "1850", huge_target), None,
           "5000 位目标 gun_id 应被 _wish_int<=0 安全拒绝")
        eq(handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                            "gun_id": huge_target}),
           {'_wish_error': 'event or selection'},
           "5000 位目标 setWishGun 必须回两键 0 不抛 ValueError")
        eq(handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1], "if_quick": "1"}),
           _wish_rejection('event or selection'),
           "5000 位目标 develop 必须安全拒绝")
    huge_row = {"wish_gun": huge_target}
    huge_event = {"condition": "gun_pool:" + huge_target + ",20;"
                                 "rank_weight_add_num:500,500"}
    eq(sangvis._wish_rates(
        {"wish_gun_with_user_info": [huge_row]}, huge_row,
        (huge_event, {}, 100, 1), 0), 0,
       "_wish_rates 收到 5000 位 wish_gun 行应回 0 而非 ValueError")

    # 复核：_item_num 遇到非 dict item 行（'bad'/数字/None）跳过而非
    # AttributeError → 500；dict 坏容器保留其中 dict 行。
    d_baditems = fixture("1850", "20")
    d_baditems["item_with_user_info"] = [
        "bad", None, 17,
        {"item_id": "1", "number": "100", "last_recover_time": "0"},
        {"item_id": "3", "number": "50", "last_recover_time": "0"},
    ]
    eq(common._item_num(d_baditems, 1), 100,
       "_item_num 跳过非 dict 行后仍读到 item1=100")
    eq(common._item_num(d_baditems, 3), 50,
       "_item_num 跳过非 dict 行后仍读到 item3=50")
    eq(common._item_num({"item_with_user_info": {
        "legacy": {"item_id": "1", "number": "7"}}}, 1), 7,
       "_item_num 兼容 dict 坏容器读取有效行")
    eq(common._item_num({"item_with_user_info": 17}, 1), 0,
       "_item_num 对非 list/dict 容器安全回 0")
    with _memory_player(d_baditems), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
            patch("random.randrange", return_value=9999):
        resp_bi = handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1], "if_quick": "1"})
    if "_wish_error" in resp_bi or not (resp_bi.get("develop_result") or []):
        raise AssertionError("非 dict item 行不应导致 wish develop 抛异常：%r"
                             % (resp_bi,))
    eq(common._item_num(d_baditems, 3), 40,
       "含坏 item 行时 quick 仍按 10 扣 item3：50-10=40")
    eq(common._item_num(d_baditems, 1), 99, "含坏 item 行时扣 item1=1")

    # 复核：同目标其它 wish 行的 wish_gun_probability 为脏值（非数字/Unicode
    # 数字）时跳过坏行，继续取前一条有效概率，不得抛 ValueError → 500。
    row_rate = {"wish_gun": "423"}
    event_rate = {"condition": "gun_pool:423;rank_weight_add_num:1200"}
    d_rate = {"wish_gun_with_user_info": [
        {"wish_gun": "423", "wish_gun_probability": "20"},
        {"wish_gun": "423", "wish_gun_probability": "abc"},
        row_rate]}
    eq(sangvis._wish_rates(d_rate, row_rate, (event_rate, {}, 100, 1), 6),
       20 + 49, "坏概率行应跳过并沿用前一条有效概率 20 + 6 次未命中附加值")
    eq(row_rate.get("wish_gun_probability"), "20", "写回有效基础概率 20")
    eq(row_rate.get("wish_gun_probability_add"), "49", "未命中附加值 49")
    d_rate["wish_gun_with_user_info"][1]["wish_gun_probability"] = "²"
    row_rate2 = {"wish_gun": "423"}
    d_rate["wish_gun_with_user_info"][-1] = row_rate2
    eq(sangvis._wish_rates(d_rate, row_rate2, (event_rate, {}, 100, 1), 6),
       20 + 49, "Unicode 上标数字坏值也按坏行跳过")
    eq(sangvis._wish_counts("20:²,46:3,50:²"), {"46": 3},
       "_wish_counts 跳过非 ASCII 数字值不抛异常")

    d_badprob = fixture("1850", "20")
    d_badprob["wish_gun_with_user_info"].insert(
        0, {"id": "1", "event_id": "other", "wish_gun": "20",
            "wish_gun_probability": "abc", "wish_gun_probability_add": "x"})
    with _memory_player(d_badprob), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
        okp = handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                               "gun_id": "20"})
        eq(set(okp), {"wish_gun_probability", "wish_gun_probability_add"},
           "同行坏概率行时 setWishGun 仍回两键")
        eq(okp.get("wish_gun_probability"), 200,
           "坏概率行被跳过后按 roll_gun 0.02 → 200")
        eq(okp.get("wish_gun_probability_add"), 0, "无未命中附加值")
    d_dirty = fixture("1850", "20")
    dr = d_dirty["wish_gun_with_user_info"][0]
    dr.update({"wish_gun_num": "20:30", "wish_gun_probability": "abc",
               "wish_gun_probability_add": "x"})
    with _memory_player(d_dirty), patch.object(state, "now", return_value=now):
        eq(handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                            "gun_id": "20"}),
           {'_wish_error': 'limit'}, '已到上限且概率字段脏时安全拒绝（不抛 ValueError）')

    # 复核：wish_gun_with_user_info 为 null / 非 list / dict 坏档时，新建行
    # 前校验并归一容器为 list（dict 保留下属 dict 行），不得 AttributeError。
    for bad_rows, kept in (
            (None, 0),
            ("bad", 0),
            ({"legacy": {"id": "77", "event_id": "other", "wish_gun": "46",
                         "wish_gun_probability": "5"}}, 1)):
        d_w = fixture("1850", "0")
        d_w["wish_gun_with_user_info"] = copy.deepcopy(bad_rows)
        with _memory_player(d_w), patch.object(state, "now", return_value=now), \
                patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
            got = handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                                   "gun_id": "20"})
        eq(set(got), {"wish_gun_probability", "wish_gun_probability_add"},
           "坏容器 %r 时 setWishGun 仍回两键" % (type(bad_rows).__name__,))
        if not got.get("wish_gun_probability"):
            raise AssertionError("坏容器归一后应能算出概率：%r" % (got,))
        rows = d_w.get("wish_gun_with_user_info")
        if not isinstance(rows, list):
            raise AssertionError("setWishGun 必须把容器归一为 list：%r"
                                 % (rows,))
        eq(len(rows), kept + 1,
           "坏容器 %r 归一后保留 %d 行并新建 1 行"
           % (type(bad_rows).__name__, kept))
        newrow = next((r for r in rows if isinstance(r, dict)
                       and str(r.get("event_id")) == "1850"), None)
        if not newrow or str(newrow.get("wish_gun")) != "20":
            raise AssertionError("坏容器归一后新行未写入 wish_gun=20：%r"
                                 % (newrow,))
        if isinstance(bad_rows, dict):
            legacy = next((r for r in rows if isinstance(r, dict)
                           and str(r.get("event_id")) == "other"), None)
            if legacy is None:
                raise AssertionError("dict 坏容器里的 dict 行不应被丢弃：%r"
                                     % (rows,))

    # dict 坏容器里已有同 event_id 行：必须复用，不得再追加同 event_id 重复行。
    d_dup = fixture("1850", "0")
    d_dup["wish_gun_with_user_info"] = {
        "legacy": {"id": "77", "event_id": "1850", "wish_gun": "0",
                   "wish_gun_probability": "0",
                   "wish_gun_probability_add": "0",
                   "wish_gun_count": "", "wish_gun_num": ""}}
    with _memory_player(d_dup), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
        got_dup = handlers.gun_set_wish_gun("42", {"event_id": "1850",
                                                   "gun_id": "20"})
    eq(set(got_dup), {"wish_gun_probability", "wish_gun_probability_add"},
       "dict 坏容器同 event_id 行时 setWishGun 仍回两键")
    rows_dup = d_dup.get("wish_gun_with_user_info")
    if not isinstance(rows_dup, list):
        raise AssertionError("dict 坏容器应归一为 list：%r" % (rows_dup,))
    dup_rows = [r for r in rows_dup if isinstance(r, dict)
                and str(r.get("event_id")) == "1850"]
    eq(len(dup_rows), 1,
       "dict 坏容器已有同 event_id 行时必须复用，不得重复追加")
    eq(str(dup_rows[0].get("wish_gun")), "20",
       "复用行写入 wish_gun=20")

    # 坏档健壮性：develop_act_info / _build_pending / gun_with_user_info
    # （None/字符串/dict 坏容器、非 dict 行）在 quick 与非 quick 路径不抛异常。
    for bad_dai in ("bad", [None], [42], 17):
        d_bd = fixture("1850", "20")
        d_bd["develop_act_info"] = copy.deepcopy(bad_dai)
        with _memory_player(d_bd), patch.object(state, "now", return_value=now), \
                patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
                patch("random.randrange", return_value=9999):
            resp_bd = handlers.gun_wish_gun_develop("42", {
                "event_id": "1850", "build_slots": [1, 2], "if_quick": "1"})
        if "_wish_error" in resp_bd:
            raise AssertionError("develop_act_info=%r 坏档 quick 应成功：%r"
                                 % (bad_dai, resp_bd))
        eq(len(d_bd.get("gun_with_user_info") or []), 2,
           "develop_act_info 坏档 quick 落 2 行人形")
    for bad_pend in (17, "x", [None]):
        d_bp = fixture("1850", "20")
        d_bp["_build_pending"] = copy.deepcopy(bad_pend)
        with _memory_player(d_bp), patch.object(state, "now", return_value=now), \
                patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
                patch("random.randrange", return_value=9999):
            resp_bp = handlers.gun_wish_gun_develop("42", {
                "event_id": "1850", "build_slots": [1], "if_quick": "1"})
        if "_wish_error" in resp_bp:
            raise AssertionError("_build_pending=%r 坏档 quick 应成功：%r"
                                 % (bad_pend, resp_bp))
        eq(len(d_bp.get("gun_with_user_info") or []), 1,
           "_build_pending 坏档 quick 落 1 行人形")
    d_bpn = fixture("1850", "20")
    d_bpn["_build_pending"] = 17
    d_bpn["develop_act_info"] = "bad"
    with _memory_player(d_bpn), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
            patch("random.randrange", return_value=9999):
        resp_bpn = handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1], "if_quick": "0"})
    if "_wish_error" in resp_bpn:
        raise AssertionError("非 quick 坏档 _build_pending/develop_act_info "
                             "应成功：%r" % (resp_bpn,))
    if not isinstance(d_bpn.get("_build_pending"), dict):
        raise AssertionError("非 quick 应把 _build_pending 归一为 dict：%r"
                             % (d_bpn.get("_build_pending"),))
    eq(sorted(d_bpn["_build_pending"].keys()), ["1"],
       "非 quick 坏档 _build_pending 归一后写入槽位 1")
    eq(str(d_bpn["_build_pending"]["1"]), "46", "槽位 1 pending gun_id=46")
    if not isinstance(d_bpn.get("develop_act_info"), list):
        raise AssertionError("非 quick 应把 develop_act_info 归一为 list：%r"
                             % (d_bpn.get("develop_act_info"),))
    eq(len(d_bpn["develop_act_info"]), 1, "非 quick 坏档 develop_act_info 追加 1 行")
    for bad_guns in (None, "bad",
                     {"legacy": {"id": "77", "gun_id": "20"}}):
        d_bg = fixture("1850", "20")
        d_bg["gun_with_user_info"] = copy.deepcopy(bad_guns)
        with _memory_player(d_bg), patch.object(state, "now", return_value=now), \
                patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
                patch("random.randrange", return_value=9999):
            resp_bg = handlers.gun_wish_gun_develop("42", {
                "event_id": "1850", "build_slots": [1], "if_quick": "1"})
        if "_wish_error" in resp_bg:
            raise AssertionError("gun_with_user_info=%r 坏档 quick 应成功：%r"
                                 % (type(bad_guns).__name__, resp_bg))
        rows_bg = d_bg.get("gun_with_user_info")
        if not isinstance(rows_bg, list):
            raise AssertionError("gun_with_user_info=%r 应归一为 list：%r"
                                 % (type(bad_guns).__name__, rows_bg))
        kept_bg = 1 if isinstance(bad_guns, dict) else 0
        eq(len(rows_bg), kept_bg + 1,
           "gun_with_user_info 坏容器归一后应新增 1 行")
        if kept_bg:
            eq(rows_bg[0].get("id"), "77", "dict 坏容器既有行保留")
        if not int(rows_bg[-1].get("gun_id") or 0) > 0:
            raise AssertionError("坏容器归一后新增行 gun_id 应 > 0：%r"
                                 % (rows_bg[-1],))

    spaced = copy.deepcopy(events)
    spaced["1850"]["condition"] = spaced["1850"]["condition"].replace(
        "develop_type:1", "develop_type: 1 ")
    d_sp = fixture("1850", "20", evs=spaced)
    with _memory_player(d_sp), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
            patch("random.randrange", return_value=9999):
        resp_sp = handlers.gun_wish_gun_develop("42", {
            "event_id": "1850", "build_slots": [1], "if_quick": "0"})
        if "_wish_error" in resp_sp:
            raise AssertionError("带空格 develop_type 配置应能解析：%r"
                                 % (resp_sp,))
        eq(str((d_sp.get("develop_act_info") or [{}])[0].get("develop_type")),
           "1", "带空格 develop_type 解析为 '1'")

    # 复核（2026-12-22）：condition 写成 "gun_pool: 20,46"（冒号后带空格）时
    # _wish_rates 必须与 _wish_config 同用 strip 解析 helper，probability_add
    # 与保底分支必须生效（旧实现键名成 ' gun_pool' → pool=[] → add 恒 0）。
    spaced_pool = copy.deepcopy(events)
    spaced_pool["1850"]["condition"] = (
        "develop_type: 1 ; gun_pool: 20,46;"
        "rank_weight_add_num: 500,500 ; wish_griffin_num: 30,30;"
        "wish_gun_num: 2")
    d_sp2 = fixture("1850", "20", evs=spaced_pool)
    row_sp2 = d_sp2["wish_gun_with_user_info"][0]
    with _memory_player(d_sp2), patch.object(state, "now", return_value=now), \
            patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun):
        cfg_sp2 = sangvis._wish_config(d_sp2, "1850", "20")
        if not cfg_sp2:
            raise AssertionError("带空格 gun_pool 配置应能解析")
        eq(sangvis._wish_rates(d_sp2, row_sp2, cfg_sp2, 6), 200 + 20,
           "带空格 gun_pool：misses=6 时 probability_add=20（非 0）")
        eq(row_sp2.get("wish_gun_probability"), "200", "基础概率 200 写回")
        eq(row_sp2.get("wish_gun_probability_add"), "20",
           "带空格 gun_pool 附加值 20 写回")
        eq(sangvis._wish_rates(d_sp2, row_sp2, cfg_sp2, 29), 10000,
           "带空格 gun_pool：misses+1>=pity(30) 触发保底到 10000")
        eq(row_sp2.get("wish_gun_probability_add"), "9800",
           "保底附加值 = 10000-200 = 9800")

    # 旧槽按真实事务校验；坏 dict 先在工作副本归一，只有合法构筑才持久化。
    d_dai = fixture('1850', '20')
    legacy_act = {'id': '1', 'develop_type': '0', 'item_type': '0',
                  'build_slot': '1', 'start_time': str(now),
                  'gun_id': '20', 'wish_gun': '0', 'is_produce': False}
    d_dai['develop_act_info'] = {'legacy': legacy_act}
    d_dai['_build_pending'] = {}
    busy_req = {'event_id': '1850', 'build_slots': [1], 'if_quick': '1'}
    for pending_only in (True, False):
        old = fixture('1850', '20')
        old['develop_act_info'] = [] if pending_only else [dict(legacy_act, build_slot='01')]
        old['_build_pending'] = {'01': '20'} if pending_only else {}
        with _TempL1(old) as disk, patch.object(state, 'now', return_value=now), \
                _no_factory_writes(state):
            before = disk.path.read_bytes()
            eq(handlers.gun_wish_gun_develop('42', busy_req), _wish_rejection('busy'),
               '前导零旧槽不能再次锚定，拒绝回包两键显式为 null')
            eq(disk.path.read_bytes(), before, '前导零占槽拒绝不得重写 L1')
            saved = disk.read()
            eq(common._item_num(saved, 3), 50)
            eq(common._item_num(saved, 1), 100)
            eq(saved['gun_with_user_info'], [], '前导零占槽不得双发')
    with _TempL1(d_dai) as disk, patch.object(state, 'now', return_value=now), \
            patch.object(index_mod, 'roll_gun', side_effect=fake_roll_gun) as roll, \
            patch('random.randrange', return_value=9999):
        with patch.object(state, 'save', wraps=state.save) as save, \
                patch.object(state, 'log_note', wraps=state.log_note) as note:
            before = disk.path.read_bytes()
            eq(handlers.gun_wish_gun_develop('42', busy_req), _wish_rejection('busy'),
               'dict 槽 1 已占，拒绝回包两键显式为 null')
            save.assert_not_called()
            roll.assert_not_called()
            eq(state.L1_TMP.exists(), False)
            eq(disk.path.read_bytes(), before, '拒绝不得提交工作副本的归一')
            saved = disk.read()
            eq(saved['develop_act_info'], {'legacy': legacy_act}, '原槽和坏容器不变')
            eq(saved['gun_with_user_info'], [], 'busy 拒绝不得落枪行（无双产物）')
            eq(common._item_num(saved, 3), 50, 'busy 拒绝不扣 item3')
            eq(common._item_num(saved, 1), 100, 'busy 拒绝不扣 item1')
            eq(any('develop_act_info' in c.args[0] and '坏档已归一' in c.args[0]
                   for c in note.call_args_list), True, '工作副本归一须留痕')

        ok = handlers.gun_wish_gun_develop('42', dict(busy_req, build_slots=[2]))
        eq([(r['slot'], r['gun_id']) for r in ok['develop_result']], [(2, 46)])
        saved = disk.read()
        eq(saved['develop_act_info'], [legacy_act], '合法构筑才提交 list，完整保留唯一旧槽行')
        eq([r['gun_id'] for r in saved['gun_with_user_info']], ['46'], '空槽只发一把')
        eq(common._item_num(saved, 3), 50 - qi)
        eq(common._item_num(saved, 1), 99)

    # 复核（2026-12-22）：dict wish_gun_with_user_info 在 develop quick/非
    # quick 成功路径与 prepare_wish_login 均归一为 list 保留既有行；user_info
    # 坏容器（None/str/int/bool/list）在 develop/setWishGun 不得 AttributeError。
    for quick in ("1", "0"):
        d_wd = fixture("1850", "20")
        d_wd["wish_gun_with_user_info"] = {
            "legacy": copy.deepcopy(d_wd["wish_gun_with_user_info"][0])}
        notes_wd = []
        with _memory_player(d_wd), patch.object(state, "now", return_value=now), \
                patch.object(state, "log_note", side_effect=notes_wd.append), \
                patch.object(index_mod, "roll_gun", side_effect=fake_roll_gun), \
                patch("random.randrange", return_value=9999):
            resp_wd = handlers.gun_wish_gun_develop("42", {
                "event_id": "1850", "build_slots": [1], "if_quick": quick})
        if "_wish_error" in resp_wd:
            raise AssertionError(
                "dict wish 坏容器 quick=%s 开发应成功：%r" % (quick, resp_wd))
        rows_wd = d_wd.get("wish_gun_with_user_info")
        if not isinstance(rows_wd, list):
            raise AssertionError(
                "dict wish 坏容器 quick=%s 应归一为 list：%r" % (quick, rows_wd))
        row_wd = next((r for r in rows_wd if isinstance(r, dict)
                       and str(r.get("event_id")) == "1850"), None)
        if not row_wd:
            raise AssertionError("dict 坏容器既有 wish 行应保留")
        eq(str(row_wd.get("wish_gun_count")), "20:1",
           "dict wish 坏容器 quick=%s 计数写入既有行" % quick)
        eq(common._item_num(d_wd, 3), 50 - (qi if quick == "1" else 0),
           "dict wish 坏容器 quick=%s item3 扣减口径" % quick)
        eq(len(rows_wd), 1, "dict 坏容器保留 1 行不重复追加")
        if not any("wish_gun_with_user_info" in str(x) and "坏档已归一"
                   in str(x) for x in notes_wd):
            raise AssertionError("dict wish 坏容器归一未留痕：%r" % (notes_wd,))

    d_pre = fixture("1850", "20", evs={"1850": events["1850"]})
    d_pre["wish_gun_with_user_info"] = {
        "legacy": copy.deepcopy(d_pre["wish_gun_with_user_info"][0])}
    notes_pre = []
    with patch.object(state, "log_note", side_effect=notes_pre.append), \
            patch.object(state, "now", return_value=now):
        out_pre = sangvis.prepare_wish_login(
            json.dumps(d_pre, ensure_ascii=False), now)
    obj_pre = json.loads(out_pre)
    rows_pre = obj_pre.get("wish_gun_with_user_info")
    if not isinstance(rows_pre, list):
        raise AssertionError(
            "prepare_wish_login 必须把 dict 坏容器输出为 list：%r" % (rows_pre,))
    eq(len(rows_pre), 1,
       "prepare_wish_login dict 坏容器保留既有 1 行并输出 list")
    eq(str(rows_pre[0].get("id")), "1132",
       "prepare_wish_login 保留既有行内容")
    if not any("wish_gun_with_user_info" in str(x) and "坏档已归一"
               in str(x) for x in notes_pre):
        raise AssertionError("prepare_wish_login dict 归一未留痕：%r"
                             % (notes_pre,))

    for bad_ui in (None, "x", 5, True, [1]):
        d_bu = fixture("1850", "20")
        d_bu["user_info"] = copy.deepcopy(bad_ui)
        with _TempL1(d_bu) as disk, patch.object(state, 'now', return_value=now), \
                patch.object(state, 'save', wraps=state.save) as save, \
                patch.object(index_mod, 'roll_gun') as roll:
            before = disk.path.read_bytes()
            eq(handlers.gun_wish_gun_develop('42', {
                'event_id': '1850', 'build_slots': [1], 'if_quick': '1'}),
               _wish_rejection('config'), '无可信槽位，拒绝且不提交临时归一')
            roll.assert_not_called()
            save.assert_not_called()
            eq(disk.path.read_bytes(), before)
        d_bu2 = fixture("1850", "0")
        d_bu2["user_info"] = copy.deepcopy(bad_ui)
        d_bu2["wish_gun_with_user_info"] = []
        with _TempL1(d_bu2) as disk, patch.object(state, 'now', return_value=now), \
                patch.object(index_mod, 'roll_gun', side_effect=fake_roll_gun):
            got_bu = handlers.gun_set_wish_gun('42', {'event_id': '1850', 'gun_id': '20'})
            eq(set(got_bu), {'wish_gun_probability', 'wish_gun_probability_add'})
            saved = disk.read()
            eq(isinstance(saved['user_info'], dict), True, '合法选择才持久化修复')
            eq(saved['wish_gun_with_user_info'][0]['wish_gun'], '20')
            eq(common._item_num(saved, 3), 50, '选择不扣快券')

    # 复核（2026-12-22）：扣费必须真正读取 special_develop_quickInput，
    # 不能因为真实配置值恰好是 10 而让硬编码 10 蒙混过关；同时覆盖配置
    # 缺失时回退默认 10 的分支。
    cfg_key = 'special_develop_quickInput'
    class QuickRow(dict):
        def get(self, key, default=None):
            if key == 'parameter_value':
                raise AssertionError('普通构筑不得读取快券配置值')
            return super().get(key, default)

    actual_stc = common.stc
    for quick, present, cfg_value, cost_per_slot in (
            (True, True, '7', 7), (True, False, None, 10), (True, True, None, 10),
            (True, True, True, 10), (True, True, float('inf'), 10),
            (True, True, -float('inf'), 10), (True, True, float('nan'), 10),
            (True, True, 'malformed', 10), (True, True, 0, 10),
            (True, True, '0', 1), (True, True, '-1', 1), (False, True, '7', 0)):
        rows = [None, ['malformed'], 1, {'parameter_name': 'wish_gun_unique', 'parameter_value': '1'}]
        if present:
            cfg_row = {'parameter_name': cfg_key, 'parameter_value': cfg_value}
            if not quick:
                rows.insert(0, QuickRow(cfg_row))
            else:
                rows.append(cfg_row)
        with _TempL1(fixture('1850', '20')) as disk, \
                patch.object(common, 'stc', side_effect=lambda name: rows if name == 'game_config_info' else actual_stc(name)), \
                patch.object(state, 'now', return_value=now), \
                patch.object(index_mod, 'roll_gun', side_effect=fake_roll_gun), \
                patch('random.randrange', return_value=9999):
            response = handlers.gun_wish_gun_develop('42', {
                'event_id': '1850', 'build_slots': [1, 2], 'if_quick': int(quick)})
            eq([r['gun_id'] for r in response['develop_result']], [46, 46])
            eq(response['wish_gun_with_user']['wish_gun'], '20')
            saved = disk.read()
            eq(common._item_num(saved, 1), 98, '合法两槽扣两张制造契约')
            eq(common._item_num(saved, 3), 50 - 2 * cost_per_slot,
               '真实配置读取器按槽扣除快券：%r' % (cfg_value,))

    # 复核（2026-12-22）：explore_info 为真值非 dict（'x'/5/True/3.5/[1]）
    # 或 None 时，_wallet_num 的 fallback 与 add_wallet 都不得 AttributeError
    # → 500；坏容器归一为 {} 后按 user_info 余额扣费并写回。
    for bad_ex in (None, "x", 5, True, 3.5, [1]):
        for quick in ("0", "1"):
            d_ex = fixture("1850", "20")
            d_ex["explore_info"] = copy.deepcopy(bad_ex)
            with _memory_player(d_ex), \
                    patch.object(state, "now", return_value=now), \
                    patch.object(index_mod, "roll_gun",
                                 side_effect=fake_roll_gun), \
                    patch("random.randrange", return_value=9999):
                resp_ex = handlers.gun_wish_gun_develop("42", {
                    "event_id": "1850", "build_slots": [1],
                    "if_quick": quick})
            if "_wish_error" in resp_ex:
                raise AssertionError(
                    "explore_info=%r quick=%s 不应被拒绝：%r"
                    % (bad_ex, quick, resp_ex))
            eq(isinstance(d_ex.get("explore_info"), dict), True,
               "explore_info=%r quick=%s 应归一为 dict：%r"
               % (bad_ex, quick, d_ex.get("explore_info")))
            eq(str(d_ex["explore_info"].get("mp")), str(100000 - 400),
               "explore_info=%r quick=%s 四资源按 user_info 余额扣 400"
               % (bad_ex, quick))
            eq(common._item_num(d_ex, 3), 40 if quick == "1" else 50,
               "explore_info=%r quick=%s item3 扣费正确"
               % (bad_ex, quick))
    for bad_ex in (None, "x", 5, True, 3.5, [1]):
        d_sync = {"user_info": {"mp": "5"},
                  "explore_info": copy.deepcopy(bad_ex)}
        with patch.object(state, "log_note", lambda msg: None):
            state.sync_wallet(d_sync)
        eq(isinstance(d_sync.get("explore_info"), dict), True,
           "sync_wallet explore_info=%r 应归一为 dict" % (bad_ex,))
        eq(d_sync["explore_info"], {"mp": "5"},
           "sync_wallet explore_info=%r 应从 user_info 反向补种" % (bad_ex,))

    # 复核（2026-12-24）：gun_set_wish_gun / gun_wish_gun_develop 传入非 dict
    # 请求（None/list/str/int）不得 AttributeError → HTTP 500；按协议回固定
    # 两键 0 / {"_wish_error": ...}，且不落盘。
    for _bad_req in (None, [], ["x"], "x", 7, True):
        _wish_notes = []
        with patch.object(state, "log_note", side_effect=_wish_notes.append):
            eq(handlers.gun_set_wish_gun("42", _bad_req),
               {'_wish_error': 'event or selection'},
               "setWishGun 非 dict req=%r 应回固定两键 0" % (_bad_req,))
            bad_dev = handlers.gun_wish_gun_develop("42", _bad_req)
        eq(bad_dev, _wish_rejection('request'), '非对象构筑不得落档')
        eq(_wish_notes, [], '锁外非对象拒单由网关诊断，不写玩家日志')

    # fix-1（2026-12-26）：公开 helper 对非 dict event 按空事件处理（不抛
    # AttributeError），与注释「坏配置安全」口径一致。
    eq(sangvis._wish_develop_type(17), "0",
       "_wish_develop_type(17) 非 dict event 应缺省 '0' 不抛 AttributeError")
    eq(sangvis._wish_cond_params(17), {},
       "_wish_cond_params(17) 非 dict event 应返回空表")
    eq(sangvis._wish_cond_params([1]), {},
       "_wish_cond_params([1]) 非 dict event 应返回空表")


def t_v023_item_id_repair_quick_develop():
    """item_with_user_info 缺失/0 id 登录补齐（幂等、唯一数字、保留数量），
    item3 修复后按 item_id 索引可读（不证明客户端 getter 来源）；Gun/getAllDevelopGun 响应
    带 item_with_user_info 且 cost_item3_num 与实际扣 item3 数一致。"""
    import copy
    import state
    from handlers_impl import common

    now = 1797000000
    d = {
        "user_info": {"id": "42", "max_build_slot": "6",
                      "mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "item_with_user_info": [
            {"id": "100", "item_id": "1", "number": "9",
             "last_recover_time": "0"},
            {"item_id": "3", "number": "55", "last_recover_time": "0"},
            {"item_id": "9", "number": "7", "last_recover_time": "123"},
            {"id": "0", "item_id": "14", "number": "0",
             "last_recover_time": "0"},
        ],
        "develop_act_info": [{
            "id": "1", "develop_type": "0", "item_type": "0",
            "build_slot": "1", "start_time": str(now),
            "gun_id": "20", "wish_gun": "0", "is_produce": False,
        }],
        "_build_pending": {"1": "20"},
        "gun_with_user_info": [],
        # 复核 4：id 修复只遍历 gun/item，铁血等其它行必须原样不动。
        "sangvis_with_user_info": [
            {"id": "77", "sangvis_id": "3004", "sangvis_level": "1"}],
        "outhouse_establish_info": [],
    }
    with _memory_player(d), patch.object(state, "now", return_value=now):
        sv_snap = [dict(r) for r in d["sangvis_with_user_info"]]
        n = handlers.settle_item_ids_now()
        eq(n, 3, "应补齐 3 行（item3/item9/原 id=0 行）")
        items = d["item_with_user_info"]
        ids = [str(it.get("id") or "").strip() for it in items]
        if any(not x.isdigit() for x in ids):
            raise AssertionError("修复后每行 id 必须是非空数字串：%r" % (ids,))
        eq(len(set(ids)), len(ids), "修复后 id 必须唯一")
        eq(items[0].get("id"), "100", "已有 id 保留")
        item3_row = next(it for it in items if str(it.get("item_id")) == "3")
        item3_id = item3_row.get("id")
        eq(item3_row.get("id") != "100", True, "item3 id 不与现有 id 冲突")
        eq(item3_row.get("number"), "55", "item3 number 不变")
        eq(item3_row.get("last_recover_time"), "0", "last_recover_time 保留")
        item9 = next(it for it in items if str(it.get("item_id")) == "9")
        eq(item9.get("number"), "7", "item9 number 不变")
        eq(item9.get("last_recover_time"), "123", "item9 last_recover_time 保留")
        item14 = next(it for it in items if str(it.get("item_id")) == "14")
        eq(item14.get("number"), "0", "原 id=0 行 number 不变")
        snap = [dict(it) for it in items]
        eq(handlers.settle_item_ids_now(), 0, "二次调用返回 0")
        eq(items, snap, "二次调用不改任何字段")
        eq(state.repair_missing_item_ids(d), 0, "helper 直接二次调用也幂等")
        eq(d["sangvis_with_user_info"], sv_snap,
           "铁血 sangvis_with_user_info 行不被 item id 修复改动")

        # 模拟客户端 GameData.ReadUserInfo：按 item_id 收集 id → number
        # 口径说明（2026-12-23 复核）：这是**按规格/文档口径的模拟客户端
        # 读取**，不是驱动真实客户端；本仓库现有 tools/_dis_ur.txt
        # （ReadUserInfo 反汇编）与二进制字面量扫描未找到 get_quickDevelop
        # 直接引用 item3 的明文证据，user_info.quickDevelop 也只是客户端
        # 本地扣减镜像（真实 l1.json 的 user_info 无该键，服务端不写它）。
        loaded = {}
        for it in items:
            iid = str(it.get("item_id") or "")
            rid = str(it.get("id") or "")
            if iid and rid and rid != "0":
                loaded[iid] = int(it.get("number") or 0)
        if "3" not in loaded:
            raise AssertionError("登录修复后模拟读取不到 item3：%r" % (loaded,))
        eq(loaded["3"], 55, "模拟 quickDevelop = item3 number（文档口径模拟）")

        # Gun/getAllDevelopGun：未完成槽 + quick 领取扣 1 张 item3
        resp = handlers.get_all_develop_gun("42", {"if_quick": 1})
        eq(resp.get("cost_item3_num"), 1,
           "cost_item3_num 应为实扣 item3 数")
        eq(common._item_num(d, 3), 54, "item3 实际扣 1")
        eq(resp.get("cost_item3_num"),
           55 - common._item_num(d, 3), "cost_item3_num 与扣减一致")
        rows = resp.get("item_with_user_info")
        if not isinstance(rows, list):
            raise AssertionError("响应必须带 item_with_user_info")
        r3 = next((r for r in rows if str(r.get("item_id")) == "3"), None)
        if not r3:
            raise AssertionError("响应 item_with_user_info 缺 item3")
        eq(str(r3.get("id")), str(item3_id), "响应 item3 带已修复 id")
        eq(int(r3.get("number") or 0), 54, "响应 item3 number=实扣后值")
        add = resp.get("gun_with_user_add_list") or []
        eq(len(add), 1, "领取 1 件产物")
        eq(str(add[0].get("gun_id")), "20", "领取产物 gun_id=20")
        eq(len(d.get("gun_with_user_info") or []), 1, "产物落 gun 行")

    # 复核（2026-12-23）：state.add_item 新建行 id 不得与既有 9000xxx 行撞 id。
    # 旧 str(9000000 + len(items)) 只看行数：3 行且已有 9000003 时会撞 id，
    # 与 repair_missing_item_ids 的唯一 id 目标相抵。新实现从 9000000 起找
    # 第一个未占用数字 id。
    d_col = {"item_with_user_info": [
        {"id": "9000000", "item_id": "1", "number": "1",
         "last_recover_time": "0"},
        {"id": "9000001", "item_id": "2", "number": "1",
         "last_recover_time": "0"},
        {"id": "9000003", "item_id": "4", "number": "1",
         "last_recover_time": "0"},
    ]}
    state.add_item(d_col, 77, 5)
    rows_col = d_col["item_with_user_info"]
    eq([it.get("id") for it in rows_col[:3]],
       ["9000000", "9000001", "9000003"], "既有 9000xxx 行 id 不变")
    new_id = str(rows_col[-1].get("id"))
    if new_id in ("9000000", "9000001", "9000003"):
        raise AssertionError(
            "add_item 新建行 id 与既有 9000xxx 撞 id：%s" % new_id)
    eq(len(set(it.get("id") for it in rows_col)), 4,
       "add_item 新建行 id 全局唯一")
    eq(str(rows_col[-1].get("number")), "5", "新建行 number=5")
    # 连续占用 9000000..9000009：旧公式 len=10 → 9000010（无损）；
    # 再加一行 9000010 后 len=11 → 旧公式仍 9000011，但若已有 9000011 会撞。
    d_col2 = {"item_with_user_info":
              [{"id": str(9000000 + i), "item_id": str(i + 1),
                "number": "1", "last_recover_time": "0"}
               for i in range(11)]}
    d_col2["item_with_user_info"].insert(
        0, {"id": "5000000", "item_id": "50", "number": "1",
            "last_recover_time": "0"})
    # len=12 → 旧公式 9000012（9000000..9000010 被占 + 5000000）；改为
    # 先在 9000000.. 范围里留一个空位 9000005 被移除 → 新 id 应补 9000005。
    d_col2["item_with_user_info"] = [
        it for it in d_col2["item_with_user_info"]
        if it.get("id") != "9000005"]
    state.add_item(d_col2, 99, 1)
    ids_col2 = [it.get("id") for it in d_col2["item_with_user_info"]]
    eq(len(set(ids_col2)), len(ids_col2), "有空位时新建 id 仍唯一")
    eq(ids_col2[-1], "9000005", "从 9000000 起找第一个未占用 id 补空位")

    # 复核（2026-12-22）：Gun/getAllDevelopGun 快建领取链对
    # _build_pending / develop_act_info / gun_with_user_info /
    # outhouse_establish_info 的坏容器必须归一/跳过，不得
    # AttributeError/TypeError → 500，也不得把 develop_act_info='bad'
    # 拆成 ['b','a','d'] 写回。
    def factory_fixture(**over):
        d_ff = {
            "user_info": {"id": "42", "max_build_slot": "6",
                          "mp": "100000", "ammo": "100000",
                          "mre": "100000", "part": "100000",
                          "maxgun": "470"},
            "explore_info": {"mp": "100000", "ammo": "100000",
                             "mre": "100000", "part": "100000"},
            "item_with_user_info": [
                {"id": "1", "item_id": "1", "number": "100",
                 "last_recover_time": "0"},
                {"id": "2", "item_id": "3", "number": "60",
                 "last_recover_time": "0"}],
            "develop_act_info": [{
                "id": "9", "develop_type": "0", "item_type": "0",
                "build_slot": "1", "start_time": str(now), "gun_id": "20",
                "wish_gun": "0", "is_produce": False}],
            "_build_pending": {"1": "20"},
            "gun_with_user_info": [],
            "outhouse_establish_info": [],
        }
        d_ff.update(over)
        return d_ff

    for bad in ('1e999', float('inf'), True):
        player = factory_fixture(outhouse_establish_info=[{'establish_type': '101'}])
        player['develop_act_info'][0]['start_time'] = bad
        player['_build_pending']['1'] = float('inf')
        player['item_with_user_info'][1].pop('id')
        with _TempL1(player) as t:
            handlers.settle_develop_reconcile_now()
            handlers.settle_item_ids_now()
            handlers.settle_gun_favor_now()
            eq(t.read()['_build_pending']['1'], '20')
            eq(bool(t.read()['item_with_user_info'][1]['id']), True)
            eq(handlers.settle_develop_reconcile_now(), 0)
    with _TempL1(factory_fixture(develop_act_info=17)):
        handlers.settle_develop_reconcile_now()
    player = factory_fixture()
    player['item_with_user_info'][1]['number'] = '0'
    with _memory_player(player), patch.object(state, 'now', return_value=now):
        for call in (handlers.gun_quick_develop, handlers.gun_finish_develop):
            rejected = call('42', {'build_slot': 1})
            eq(rejected['__raw_text__'].startswith('error:1|'), True)
            eq('gun_with_user_add' in rejected, False)
        eq(player['gun_with_user_info'], [])
        eq(player['develop_act_info'][0]['start_time'], str(now))

    def collect_ff(d_ff):
        with _memory_player(d_ff), patch.object(state, "now",
                                                 return_value=now):
            return handlers.get_all_develop_gun("42", {"if_quick": 1})

    from handlers_impl import index as build_index
    player = factory_fixture()
    player['user_info']['max_build_slot'] = '2'
    with _memory_player(player), patch.object(state, 'now', return_value=now), \
            patch.object(build_index, 'roll_gun', return_value=20):
        req = dict(mp=30, ammo=30, mre=30, part=30)
        before = copy.deepcopy(player)
        for locked in (3, '003'):
            eq(build_index.develop_gun('42', dict(req, build_slot=locked))['gun_id'], 0)
            eq(player, before, '未开放槽不得扣资源、契约或写入任务')
        eq(build_index.develop_gun('42', dict(req, build_slot=2))['gun_id'], 20)
        player['user_info']['max_build_slot'] = '1'
        eq(handlers.gun_quick_develop('42', {'build_slot': 2}), [], '旧档越界在建仍可完成')
        eq(handlers.gun_finish_develop('42', {'build_slot': 2})['gun_with_user_add']['build_slot'], 2)
        eq(common._item_num(player, 3), 59)
        eq(player['_build_pending'], {'1': '20'})
    for dup_act, dup_pending in ((True, False), (False, True), (True, True), (False, False)):
        player = factory_fixture(_build_pending={'01': '20'})
        act = player['develop_act_info'][0]
        act['build_slot'] = '001'
        if dup_act:
            player['develop_act_info'].append(dict(act, build_slot='1', id='10'))
        if dup_pending:
            player['_build_pending']['1'] = '20'
        with _memory_player(player), patch.object(state, 'now', return_value=now):
            eq(build_index._multi_gun_slots(player, 1), [2])
            before = copy.deepcopy(player)
            eq(build_index.develop_gun('42', dict(build_slot=1, mp=30, ammo=30, mre=30, part=30))['gun_id'], 0)
            eq(player, before, '单建不能覆盖前导零旧槽')
            eq(build_index._develop_reconcile_due(player), False)
            eq(build_index.settle_develop_reconcile(player), 0)
            eq(player['_build_pending'], before['_build_pending'])
            before = copy.deepcopy(player)
            quick_result = handlers.gun_quick_develop('42', {'build_slot': 1})
            if dup_act or dup_pending:
                eq(quick_result['__raw_text__'].startswith('error:1|'), True)
                eq(handlers.gun_finish_develop('42', {'build_slot': '01', 'if_quick': 1})['gun_with_user_add_list'], [])
                eq(collect_ff(player)['gun_with_user_add_list'], [])
                eq(player, before, '冲突槽整槽保留，不扣券不发枪')
            else:
                eq(quick_result, [])
                eq(common._item_num(player, 3), 59)
                eq(handlers.gun_finish_develop('42', {'build_slot': 1})['gun_with_user_add']['build_slot'], 1)
                eq(player['_build_pending'], {})
                eq(player['develop_act_info'], [])
                eq(collect_ff(player)['gun_with_user_add_list'], [])
    for bad in (None, [], 'bad', 1):
        player = factory_fixture()
        before = copy.deepcopy(player)
        with _memory_player(player), patch.object(state, 'mutate', side_effect=AssertionError('坏请求写盘')):
            rejected = handlers.gun_quick_develop('42', bad)
            eq(rejected['__raw_text__'].startswith('error:1|'), True, '坏请求不得成功 ack')
            eq(rejected['cost_item3_num'], 0)
            for collect in (handlers.gun_finish_develop, handlers.get_all_develop_gun):
                eq(collect('42', bad)['gun_with_user_add_list'], [], '坏请求不领取')
            eq(handlers.gun_develop_multi('42', bad)['gun_ids'], [], '坏请求不批量建造')
            eq(player, before, '坏请求保持在造槽和契约')

    for bad in ({}, *({'build_slot': x} for x in (0, -1, 'bad', {}, True, 1.5, float('inf')))):
        player = factory_fixture()
        with _memory_player(player), patch.object(state, 'mutate', side_effect=AssertionError('非法槽写盘')):
            before = copy.deepcopy(player)
            rejected = handlers.gun_quick_develop('42', bad)
            eq(rejected['__raw_text__'].startswith('error:1|'), True, '非法槽不得成功 ack')
            eq(rejected['cost_item3_num'], 0)
            eq(player, before, '非法槽不改库存或计时')
            refused = handlers.gun_finish_develop('42', dict(bad, if_quick=1))
            eq(refused['gun_with_user_add_list'], [], '非法槽不领取')
            eq(refused['__raw_text__'].startswith('error:1|'), True)
    request = {'build_slot': 1, 'if_quick': 1}
    for key in ('_build_pending', 'develop_act_info'):
        player = factory_fixture(**{key: 17})
        before = copy.deepcopy(player)
        with _memory_player(player):
            handlers.gun_quick_develop('42', request)
            refused = handlers.gun_finish_develop('42', request)
            eq(refused['gun_with_user_add_list'], [], '坏容器不领取')
            eq(refused['__raw_text__'].startswith('error:1|'), True)
            eq(player, before, '坏容器不扣费')
    for finished in (True, False):
        player = factory_fixture()
        if finished:
            player['develop_act_info'][0]['start_time'] = str(now - 86400)
        with _memory_player(player), patch.object(state, 'now', return_value=now):
            for repeat in range(2):
                handlers.gun_quick_develop('42', request)
                eq(common._item_num(player, 3), 60 if finished else 59, '自然完成与重复加速不再扣费')
            claimed = handlers.gun_finish_develop('42', request)
            eq(len(claimed['gun_with_user_add_list']), 1, '完成可领一次')
            eq(claimed['gun_with_user_add'], claimed['gun_with_user_add_list'][0])
            eq(handlers.gun_finish_develop('42', request)['__raw_text__'].startswith('error:1|'), True)
            eq(common._item_num(player, 3), 60 if finished else 59, '领取不重复扣费')

    for _bad_pend in (17, "bad", [1], True, 3.5):
        d_ff = factory_fixture(_build_pending=copy.deepcopy(_bad_pend))
        resp_ff = collect_ff(d_ff)
        eq(len(resp_ff.get("gun_with_user_add_list") or []), 1,
           "_build_pending=%r 坏档仍应领 1 件" % (_bad_pend,))
        eq(isinstance(d_ff.get("_build_pending"), dict), True,
           "_build_pending=%r 应归一为 dict：%r"
           % (_bad_pend, d_ff.get("_build_pending")))
        eq(d_ff["_build_pending"], {},
           "_build_pending=%r 归一后为空（产物由 act 行回退）" % (_bad_pend,))
        eq(common._item_num(d_ff, 3), 59,
           "_build_pending=%r 坏档仍只扣 1 张 item3" % (_bad_pend,))

    for _bad_acts in (17, "bad", True, 3.5, None):
        d_ff = factory_fixture(develop_act_info=copy.deepcopy(_bad_acts))
        resp_ff = collect_ff(d_ff)
        eq(len(resp_ff.get("gun_with_user_add_list") or []), 1,
           "develop_act_info=%r 坏档仍应领 1 件" % (_bad_acts,))
        eq(isinstance(d_ff.get("develop_act_info"), list), True,
           "develop_act_info=%r 应归一为 list：%r"
           % (_bad_acts, d_ff.get("develop_act_info")))
        eq([x for x in d_ff["develop_act_info"]
            if not isinstance(x, dict)], [],
           "develop_act_info=%r 不得保留非 dict 残行" % (_bad_acts,))
        if _bad_acts == "bad":
            eq(d_ff["develop_act_info"], [],
               "develop_act_info='bad' 不得被拆成字符列表")
        eq(common._item_num(d_ff, 3), 60,
           "develop_act_info=%r 坏档归一为空 act 后按 pending 视为已完成，"
           "不扣快速契约" % (_bad_acts,))

    for _bad_guns in (None, 17, "bad", True, 3.5):
        d_ff = factory_fixture(gun_with_user_info=copy.deepcopy(_bad_guns))
        resp_ff = collect_ff(d_ff)
        eq(len(resp_ff.get("gun_with_user_add_list") or []), 1,
           "gun_with_user_info=%r 坏档仍应领 1 件" % (_bad_guns,))
        rows_ff = d_ff.get("gun_with_user_info")
        eq(isinstance(rows_ff, list), True,
           "gun_with_user_info=%r 应归一为 list：%r"
           % (_bad_guns, rows_ff))
        eq(len(rows_ff), 1, "gun_with_user_info=%r 应落 1 行人形" % (_bad_guns,))
        eq(str(rows_ff[0].get("gun_id")), "20", "落库产物 gun_id=20")
        eq(common._item_num(d_ff, 3), 59,
           "gun_with_user_info=%r 坏档仍只扣 1 张 item3" % (_bad_guns,))
    d_gdict = factory_fixture(
        gun_with_user_info={"legacy": {"id": "77", "gun_id": "19"}})
    resp_gdict = collect_ff(d_gdict)
    eq(len(resp_gdict.get("gun_with_user_add_list") or []), 1,
       "dict gun_with_user_info 仍应领 1 件")
    rows_gdict = d_gdict.get("gun_with_user_info")
    eq(isinstance(rows_gdict, list), True, "dict gun_with_user_info 归一为 list")
    eq(len(rows_gdict), 2, "dict 既有行保留并新增 1 行")
    eq(rows_gdict[0].get("id"), "77", "dict 既有行 id 保留")
    eq(str(rows_gdict[1].get("gun_id")), "20", "新增行 gun_id=20")

    for _bad_out in (17, True, 3.5, "bad", [None]):
        d_ff = factory_fixture(
            outhouse_establish_info=copy.deepcopy(_bad_out))
        resp_ff = collect_ff(d_ff)
        eq(len(resp_ff.get("gun_with_user_add_list") or []), 1,
           "outhouse_establish_info=%r 坏档仍应领 1 件" % (_bad_out,))
        eq(common._item_num(d_ff, 3), 59,
           "outhouse_establish_info=%r 坏档仍只扣 1 张 item3" % (_bad_out,))
    eq(state.find_slot({"outhouse_establish_info": 17},
                       "outhouse_establish_info", room_id="1"), None,
       "find_slot 对标量 outhouse 容器回 None")
    eq(state.find_slot({"outhouse_establish_info": [
        None, "bad", 17, {"room_id": "1", "establish_type": "101"}]},
        "outhouse_establish_info", room_id="1", establish_type="101"),
       {"room_id": "1", "establish_type": "101"},
       "find_slot 跳过非 dict 行并命中 dict 行")
    eq(state.find_slot({"outhouse_establish_info": {
        "legacy": {"room_id": "1", "establish_type": "101"}}},
        "outhouse_establish_info", room_id="1", establish_type="101"),
       {"room_id": "1", "establish_type": "101"},
       "find_slot 兼容 dict 坏容器")
    d_odict = factory_fixture(outhouse_establish_info={
        "legacy": {"id": "55", "room_id": "1", "establish_type": "101"}})
    resp_odict = collect_ff(d_odict)
    eq(len(resp_odict.get("gun_with_user_add_list") or []), 1,
       "dict outhouse 坏容器仍应领 1 件")
    eq(d_odict["outhouse_establish_info"]["legacy"].get("build_tmp_data"),
       None, "dict outhouse 行仍被 find_slot 命中并清 build_tmp_data")

    # 复核：item_with_user_info 坏容器（17/True/3.5/str/dict）不得 TypeError
    # / AttributeError → 登录链 500；标量归一为 [] 并留痕返回 0，dict 坏容器
    # 保留其中 dict 行并继续补齐缺失 id。
    for _bad_items in (17, True, 3.5, "bad"):
        db_i = {"user_info": {"id": "42"},
                "item_with_user_info": _bad_items,
                "gun_with_user_info": []}
        notes_i = []
        with _memory_player(db_i), patch.object(
                state, "log_note", side_effect=notes_i.append):
            n_i = handlers.settle_item_ids_now()
        eq(n_i, 0, "坏 item_with_user_info=%r 应返回 0" % (_bad_items,))
        eq(db_i["item_with_user_info"], [],
           "坏 item_with_user_info=%r 应归一为 []" % (_bad_items,))
        if not any("坏档已归一" in str(x) for x in notes_i):
            raise AssertionError("坏 item_with_user_info=%r 归一未留痕：%r"
                                 % (_bad_items, notes_i))
    db_idict = {"user_info": {"id": "42"},
                "item_with_user_info": {
                    "legacy": {"item_id": "3", "number": "55",
                               "last_recover_time": "0"}},
                "gun_with_user_info": []}
    with _memory_player(db_idict):
        n_idict = handlers.settle_item_ids_now()
    eq(n_idict, 1, "dict 坏容器应保留 dict 行并补齐缺失 id")
    rows_idict = db_idict["item_with_user_info"]
    eq(isinstance(rows_idict, list), True, "dict 坏容器应归一为 list")
    eq(len(rows_idict), 1, "dict 坏容器保留 1 条有效行")
    if not str(rows_idict[0].get("id") or "").isdigit():
        raise AssertionError("dict 坏容器归一后行 id 应补齐：%r"
                             % (rows_idict,))
    eq(rows_idict[0].get("number"), "55", "dict 坏容器行 number 保留")

    # 复核（2026-12-22）：登录链 settle_effects_now/settle_effects 与
    # _impulse_due/settle_impulse_now 对坏 item_with_user_info（None/17/True/
    # 3.5/str/dict/混合行）不得 TypeError/AttributeError → HTTP 500；dict 坏
    # 容器保留 dict 行并归一为 list 留痕，标量归一为 [] 留痕，非 dict 行跳过。
    from handlers_impl import explore
    from handlers_impl import common as _common_imp
    for _bad_items in (None, 17, True, 3.5, "bad"):
        db_ef = {"user_info": {"id": "42"},
                 "item_with_user_info": _bad_items}
        notes_ef = []
        with _memory_player(db_ef), \
                patch.object(explore, "l1", lambda: db_ef), \
                patch.object(explore, "_effect_item_ids",
                             return_value=[7001, 7002]), \
                patch.object(state, "log_note",
                             side_effect=notes_ef.append), \
                patch.object(state, "now", return_value=now):
            n_ef = explore.settle_effects_now()
        eq(n_ef, 2, "settle_effects_now 坏 item_with_user_info=%r 应补 2 件"
           % (_bad_items,))
        eq(isinstance(db_ef.get("item_with_user_info"), list), True,
           "settle_effects_now 坏容器=%r 应归一为 list" % (_bad_items,))
        eq(len(db_ef["item_with_user_info"]), 2, "归一后补 2 条特效道具")
        if _bad_items is not None and not any(
                "坏档已归一" in str(x) for x in notes_ef):
            raise AssertionError(
                "标量坏 item_with_user_info=%r 归一未留痕：%r"
                % (_bad_items, notes_ef))
    db_ef_mixed = {"user_info": {"id": "42"},
                   "item_with_user_info": [
                       "bad", None, 17,
                       {"id": "100", "item_id": "7001", "number": "1",
                        "last_recover_time": "0"}]}
    with _memory_player(db_ef_mixed), \
            patch.object(explore, "l1", lambda: db_ef_mixed), \
            patch.object(explore, "_effect_item_ids",
                         return_value=[7001, 7002]):
        n_efm = explore.settle_effects_now()
    eq(n_efm, 1, "混合行已有 7001 只缺 7002 → 补 1 条")
    eq(len([r for r in db_ef_mixed["item_with_user_info"]
            if isinstance(r, dict)]), 2, "混合行保留原 dict 行并补 1 行")
    eq(db_ef_mixed["item_with_user_info"][0], "bad",
       "非 dict 行原样跳过")
    db_ef_dict = {"user_info": {"id": "42"},
                  "item_with_user_info": {
                      "legacy": {"id": "100", "item_id": "7001",
                                 "number": "1",
                                 "last_recover_time": "0"}}}
    notes_efd = []
    with _memory_player(db_ef_dict), \
            patch.object(explore, "l1", lambda: db_ef_dict), \
            patch.object(explore, "_effect_item_ids",
                         return_value=[7001, 7002]), \
            patch.object(state, "log_note", side_effect=notes_efd.append):
        n_efd = explore.settle_effects_now()
    eq(n_efd, 1, "dict 坏容器保留 7001 行只补 7002 1 条")
    eq(isinstance(db_ef_dict["item_with_user_info"], list), True,
       "dict 坏容器应归一为 list")
    eq(len(db_ef_dict["item_with_user_info"]), 2, "dict 保留行 + 补行")
    if not any("坏档已归一" in str(x) for x in notes_efd):
        raise AssertionError("dict 坏 item_with_user_info 归一未留痕：%r"
                             % (notes_efd,))
    with patch.object(explore, "_effect_item_ids", return_value=[7001, 7002]):
        eq(explore.settle_effects(db_ef_dict), 0,
           "补齐后二次 settle_effects 幂等")
    for _bad_items in (None, 17, True, 3.5, "bad"):
        db_direct = {"user_info": {"id": "42"},
                     "item_with_user_info": _bad_items}
        with patch.object(explore, "_effect_item_ids",
                          return_value=[7001, 7002]), \
                patch.object(state, "log_note", lambda msg: None):
            n_dir = explore.settle_effects(db_direct)
        eq(n_dir, 2, "settle_effects 坏容器=%r 直接调用应补 2 件"
           % (_bad_items,))
        eq(isinstance(db_direct.get("item_with_user_info"), list), True,
           "settle_effects 坏容器=%r 应归一为 list" % (_bad_items,))

    for _bad_items in (17, True, 3.5, "bad"):
        db_im = {"user_info": {"id": "42"},
                 "item_with_user_info": _bad_items}
        notes_im = []
        with _memory_player(db_im), \
                patch.object(state, "log_note", side_effect=notes_im.append):
            n_im = handlers.settle_impulse_now()
        eq(n_im, 0, "settle_impulse_now 坏容器=%r 应返回 0" % (_bad_items,))
        eq(db_im["item_with_user_info"], [],
           "settle_impulse_now 坏容器=%r 应归一为 []" % (_bad_items,))
        if not any("坏档已归一" in str(x) for x in notes_im):
            raise AssertionError("坏 item_with_user_info=%r 脉冲归一未留痕：%r"
                                 % (_bad_items, notes_im))
    db_im_dict = {"user_info": {"id": "42"},
                  "item_with_user_info": {
                      "legacy": {"id": "100", "item_id": "604",
                                 "number": "3",
                                 "last_recover_time": "0"}}}
    with _memory_player(db_im_dict):
        n_imd = handlers.settle_impulse_now()
    eq(n_imd, 0, "dict 坏容器无到点/无异常回 0")
    eq(isinstance(db_im_dict["item_with_user_info"], list), True,
       "dict 坏容器应归一为 list")
    eq(db_im_dict["item_with_user_info"][0].get("item_id"), "604",
       "dict 坏容器保留 604 行")
    db_im_mixed = {"user_info": {"id": "42"},
                   "item_with_user_info": [
                       "bad", None, 17,
                       {"id": "100", "item_id": "1", "number": "5",
                        "last_recover_time": "0"}]}
    with _memory_player(db_im_mixed):
        eq(handlers.settle_impulse_now(), 0,
           "混合行无 604 时 settle_impulse_now 回 0 不抛异常")
    db_im_none = {"user_info": {"id": "42"}, "item_with_user_info": None}
    with _memory_player(db_im_none):
        eq(handlers.settle_impulse_now(), 0, "item_with_user_info=None 回 0")
    eq(db_im_none["item_with_user_info"], None,
       "None 容器按不写盘口径保持 None")
    with patch.object(state, "now", return_value=now):
        for _bad_imp in (17, True, 3.5, "bad"):
            eq(_common_imp._impulse_due({"item_with_user_info": _bad_imp}),
               True, "坏标量容器=%r 应触发 mutate 归一" % (_bad_imp,))
        eq(_common_imp._impulse_due({"item_with_user_info": {
            "legacy": {"item_id": "1", "number": "5"}}}), True,
           "dict 坏容器应触发 mutate 归一")
        eq(_common_imp._impulse_due({"item_with_user_info": None}), False,
           "None 容器不触发写盘")
        eq(_common_imp._impulse_due({"item_with_user_info": [
            "bad", None, {"item_id": "1", "number": "5"}]}), False,
           "混合行无 604 不回 True 也不抛异常")
        eq(_common_imp._impulse_due({
            "outhouse_establish_info": 17,
            "item_with_user_info": []}), False,
           "坏 outhouse_establish_info 容器不得抛异常")

    # 复核（2026-12-24）：repair_missing_item_ids 对非规范脏 id（"abc"/"+1"/
    # " 7 "、非有限浮点/非正数）统一归一为唯一数字 id，已规范 id 原样保留。
    import state as _st
    d_dirty = {"item_with_user_info": [
        {"id": "abc", "item_id": "1", "number": "1"},
        {"id": "+1", "item_id": "2", "number": "2"},
        {"id": " 7 ", "item_id": "3", "number": "3"},
        {"id": "100", "item_id": "4", "number": "4"},
        {"id": "0", "item_id": "5", "number": "5"},
        {"id": float("inf"), "item_id": "6", "number": "6"},
        {"id": -3, "item_id": "7", "number": "7"},
        {"id": "007", "item_id": "8", "number": "8"},
        {"item_id": "9", "number": "9"},
    ]}
    notes_dirty = []
    with patch.object(state, "log_note", side_effect=notes_dirty.append):
        n_dirty = _st.repair_missing_item_ids(d_dirty)
    eq(n_dirty, 7, "7 行非规范/缺失 id 应全部补齐归一")
    ids_dirty = [str(it.get("id")) for it in d_dirty["item_with_user_info"]]
    if any(not x.isascii() or not x.isdigit() or int(x) <= 0
           for x in ids_dirty):
        raise AssertionError("归一后 id 必须全部为正 ASCII 数字串：%r"
                             % (ids_dirty,))
    eq(len(set(ids_dirty)), len(ids_dirty), "归一后 id 必须全局唯一")
    row100 = next(it for it in d_dirty["item_with_user_info"]
                  if str(it.get("item_id")) == "4")
    eq(row100.get("id"), "100", "规范 id 原样保留")
    eq([it.get("number") for it in d_dirty["item_with_user_info"]],
       [str(i) for i in range(1, 10)], "number 全部原样保留")
    eq(_st.repair_missing_item_ids(d_dirty), 0, "脏 id 归一后二次调用幂等")
    eq(ids_dirty, [str(it.get("id")) for it in d_dirty["item_with_user_info"]],
       "二次调用不改 id")
    if not any("补齐" in str(x) or "归一" in str(x) for x in notes_dirty):
        raise AssertionError("脏 id 归一无留痕：%r" % (notes_dirty,))


    for raw_ids, count in [(["abc", " 7 "], 2), (["007", "7"], 1),
                           (["9" * 5000, 10**5000, "100"], 2)]:
        rows = [{"id": raw, "number": str(i + 1), "item_id": str(i + 1)}
                for i, raw in enumerate(raw_ids)]
        with _memory_player({"item_with_user_info": rows}):
            eq(handlers.settle_item_ids_now(), count, "仅脏值/同值冲突也触发登录修复")
            eq(len({int(r['id']) for r in rows if int(r['id']) > 0}), len(rows), "正整数唯一")
            eq([r['number'] for r in rows], [str(i+1) for i in range(len(rows))], "数量保留")
            with patch.object(state, 'mutate', side_effect=AssertionError('重复写盘')):
                eq(handlers.settle_item_ids_now(), 0, "二次登录不写盘")
    for raw, want in [('000', None), ('7.0', None), (7.0, '7'), (True, None),
                      (False, None), (float('inf'), None), ('9' * 5000, None)]:
        eq(_st._normalize_item_id(raw), want, '验证正整数 ID 输入边界')
    preferred = [{'id': '007', 'item_id': '3'}, {'id': '7', 'item_id': '4'}]
    with _memory_player({'item_with_user_info': preferred}):
        eq(handlers.settle_item_ids_now(), 1)
        eq([r['id'] for r in preferred], ['8', '7'], '同值优先保留规范无前导零串')

    valid = {'id': '71', 'item_id': '3', 'number': '9', 'last_recover_time': '12345'}
    missing = {'item_id': '4', 'number': '2', 'last_recover_time': '67890'}
    for rows, want, bad_count, repaired in (
        (['bad', 17, None], [], 3, 0),
        (['bad', valid, None, missing], [valid, dict(missing, id='72')], 2, 1),
    ):
        with _TempL1({'item_with_user_info': rows}) as t:
            eq(handlers.settle_item_ids_now(), repaired)
            eq(t.read()['item_with_user_info'], want, '坏行清掉但有效行、数量和恢复时间保留')
            log = t._state.L1_LOG.read_text(encoding='utf-8')
            eq(f'含 {bad_count} 个非 dict 坏行' in log, True)
            with patch.object(state, 'mutate', side_effect=AssertionError('重复写盘')):
                eq(handlers.settle_item_ids_now(), 0)
            eq(t._state.L1_LOG.read_text(encoding='utf-8'), log)
    eq(_st._normalize_item_id(10**5000), None, "超大整数不转字符串")
    eq(_st.add_item({'item_with_user_info': [{'id': '09000000'}]}, 3, 1)['id'],
       '9000001', '新行避开同数值前导零 id')


def t_v023_favor_migration():
    """旧档人形好感迁移：favor 缺失/None/空串/数值 0 → 500000；已有
    500000/1000000/2000000 不变，max_favor/favor_toplimit/soul_bond 保留；
    铁血 sangvis_with_user_info 好感（0/1000000/2000000）原样不动；
    重复调用幂等；_new_gun_row 默认仍 500000；日志含明确迁移行数文本。"""
    import state

    rows = [
        {"id": "1", "gun_id": "20", "favor": "0", "max_favor": "1000000",
         "favor_toplimit": "1000000", "soul_bond": "3"},
        {"id": "2", "gun_id": "20"},
        {"id": "3", "gun_id": "20", "favor": ""},
        {"id": "4", "gun_id": "20", "favor": None},
        {"id": "5", "gun_id": "20", "favor": "500000", "max_favor": "1000000",
         "favor_toplimit": "1000000", "soul_bond": "1"},
        {"id": "6", "gun_id": "20", "favor": "1000000"},
        {"id": "7", "gun_id": "20", "favor": "2000000", "max_favor": "2000000",
         "favor_toplimit": "2000000"},
    ]
    sv_rows = [
        {"id": "71", "sangvis_id": "3004", "favor": "0",
         "favor_toplimit": "1000000", "max_favor": "0"},
        {"id": "72", "sangvis_id": "3005", "favor": "1000000",
         "favor_toplimit": "1000000"},
        {"id": "73", "sangvis_id": "3006", "favor": "2000000",
         "favor_toplimit": "2000000"},
    ]
    d = {"user_info": {"id": "42"}, "gun_with_user_info": rows,
         "sangvis_with_user_info": sv_rows}
    sv_snap = [dict(r) for r in sv_rows]
    notes, mutates = [], []

    def mutate(fn, note=""):
        mutates.append(note)
        return fn(d)

    with patch.multiple(state, load=lambda: d, mutate=mutate,
                        log_note=lambda msg: notes.append(msg)):
        n = handlers.settle_gun_favor_now()
        eq(n, 4, "应迁移 4 行（0/缺键/空串/None）")
        for r in rows[:4]:
            eq(r.get("favor"), "500000", "row %s favor 应迁到 500000" % r.get("id"))
        eq(rows[0].get("max_favor"), "1000000", "max_favor 保留")
        eq(rows[0].get("favor_toplimit"), "1000000", "favor_toplimit 保留")
        eq(rows[0].get("soul_bond"), "3", "soul_bond 保留")
        eq(rows[4].get("favor"), "500000", "已有 500000 不变")
        eq(rows[5].get("favor"), "1000000", "已有 1000000 不变")
        eq(rows[6].get("favor"), "2000000", "已有 2000000 不变")
        eq(d["sangvis_with_user_info"], sv_snap,
           "铁血 sangvis_with_user_info favor 原值一律不动（0/1000000/2000000）")
        eq(len(mutates), 1, "有差异时写盘一次")
        want_log = "settleGunFavor: 迁移 4 行人形 favor -> 500000"
        if want_log not in notes:
            raise AssertionError("日志应记录本次迁移明确行数：%r（需 %r）"
                                 % (notes, want_log))
        snap = [dict(r) for r in rows]
        eq(handlers.settle_gun_favor_now(), 0, "二次调用返回 0")
        eq(rows, snap, "二次调用不再改动")
        eq(d["sangvis_with_user_info"], sv_snap,
           "二次调用铁血行仍不动")
        eq(len(mutates), 1, "无差异不写盘")

    gun = handlers._new_gun_row({"user_info": {"id": "42"},
                                 "gun_with_user_info": []}, 20)
    eq(gun.get("favor"), "500000", "_new_gun_row 默认 favor 仍为 500000")

    # 复核：gun_with_user_info 坏容器（17/True/3.5/str/dict）不得 TypeError
    # → 登录链 500；标量归一为 [] 并留痕返回 0，dict 坏容器保留其中 dict 行
    # 并迁移 favor 0 → 500000。
    for _bad_guns in (17, True, 3.5, "bad"):
        db_f = {"user_info": {"id": "42"},
                "gun_with_user_info": _bad_guns}
        notes_f = []
        with _memory_player(db_f), patch.object(
                state, "log_note", side_effect=notes_f.append):
            n_f = handlers.settle_gun_favor_now()
        eq(n_f, 0, "坏 gun_with_user_info=%r 应返回 0" % (_bad_guns,))
        eq(db_f["gun_with_user_info"], [],
           "坏 gun_with_user_info=%r 应归一为 []" % (_bad_guns,))
        if not any("坏档已归一" in str(x) for x in notes_f):
            raise AssertionError("坏 gun_with_user_info=%r 归一未留痕：%r"
                                 % (_bad_guns, notes_f))
    db_fdict = {"user_info": {"id": "42"},
                "gun_with_user_info": {
                    "legacy": {"id": "5", "gun_id": "20", "favor": "0"}}}
    with _memory_player(db_fdict):
        n_fdict = handlers.settle_gun_favor_now()
    eq(n_fdict, 1, "dict 坏容器应保留 dict 行并迁移 favor")
    rows_fdict = db_fdict["gun_with_user_info"]
    eq(isinstance(rows_fdict, list), True,
       "gun_with_user_info dict 坏容器应归一为 list")
    eq(len(rows_fdict), 1, "dict 坏容器保留 1 条有效 gun 行")
    eq(rows_fdict[0].get("favor"), "500000",
       "dict 坏容器有效 gun 行 favor 迁到 500000")
    from handlers_impl import common as _common
    migrate = ('0.0', '-0', '0e10', 0.0)
    retain = (False, 'nan', 'inf', '0x0', '1e-400', '-1e-400', 'invalid')
    for raw in migrate:
        eq(_common._gun_favor_needs_migration(raw), True, repr(raw))
    for raw in retain:
        eq(_common._gun_favor_needs_migration(raw), False, repr(raw))
    mixed = ['bad', *({'favor': raw} for raw in migrate + retain), 17, None]
    with _memory_player({'gun_with_user_info': mixed}):
        eq(handlers.settle_gun_favor_now(), len(migrate))
        eq([r['favor'] for r in mixed if isinstance(r, dict)],
           ['500000'] * len(migrate) + list(retain))
        eq((mixed[0], mixed[-2], mixed[-1]), ('bad', 17, None))
        eq(handlers.settle_gun_favor_now(), 0)
    keep = {'id': '6', 'favor': 'nan'}
    with _TempL1({'gun_with_user_info': {'legacy': keep, 'bad': 17}}) as t:
        eq(handlers.settle_gun_favor_now(), 0, '只归一容器，没有迁移好感')
        eq(t.read()['gun_with_user_info'], [keep])
        note = state.L1_LOG.read_text(encoding='utf-8')
        eq('坏档已归一' in note, True)
        eq('迁移' in note, False, '只归一容器不得声称迁移好感')
    for _bad_guns in (17, True, 3.5):
        db_direct = {"gun_with_user_info": _bad_guns}
        with patch.object(state, "log_note", lambda msg: None):
            n_direct = _common.settle_gun_favor(db_direct)
        eq(n_direct, 0, "settle_gun_favor 标量坏容器返回 0")
        eq(db_direct["gun_with_user_info"], [],
           "settle_gun_favor 标量坏容器归一为 []")


# ---------------------------------------------------------- v0.2.2 补充修复 第二批

# 整个入口由 isolated_test 保护；夹具同时保留逐用例的拒绝检查。
class _TempL1:
    """临时 L1 文件（不动真实 content/player/l1.json 与其 changes.log）。

    把 state.L1_FILE/L1_TMP/L1_LOG 与 common.L1_FILE 都指到临时目录，
    state.mutate 真落盘、common.l1 按 mtime 热加载；read() 直接读临时文件。
    """

    def __init__(self, d):
        self._d = d
        self._td = None
        self._old = None
        self._state = None
        self._common = None

    def __enter__(self):
        import json
        import tempfile
        from pathlib import Path
        import state
        from handlers_impl import common
        scope = active_scope()
        self._denials_before = len(scope.denials)
        self._td = tempfile.TemporaryDirectory(prefix="gf_v023_l1_", dir=scope.work)
        root = Path(self._td.name)
        self.path = root / "l1.json"
        self.path.write_text(json.dumps(self._d, ensure_ascii=False),
                             encoding="utf-8")
        self._state = state
        self._common = common
        self._old = (state.L1_FILE, state.L1_TMP, state.L1_LOG,
                     common.L1_FILE)
        state.L1_FILE = self.path
        state.L1_TMP = root / "l1.json.tmp"
        state.L1_LOG = root / "l1.changes.log"
        common.L1_FILE = str(self.path)
        common._cache.pop("l1", None)
        return self

    def read(self):
        import json
        return json.loads(self.path.read_text(encoding="utf-8"))

    def __exit__(self, *exc):
        state, common = self._state, self._common
        state.L1_FILE, state.L1_TMP, state.L1_LOG, common.L1_FILE = self._old
        common._cache.pop("l1", None)
        attempted = active_scope().denials[self._denials_before:]
        self._td.cleanup()
        if attempted:
            # 生产层可能吞掉原异常；本项和整个门禁都须判失败。
            raise AssertionError("隔离夹具拒绝: " + "; ".join(attempted))
        return False


class _TempHomeEnv(_TempL1):
    """临时 L1 + 临时 mail.json / battle_state.json，供真实 Index/home 调用。

    除 _TempL1 的 L1 隔离外，把 common/explore 的邮件路径与 battle 的
    _BATTLE_STATE_PATH 指到临时目录，避免 home 的日常结算写真实 mail.json
    或落盘真实战斗态；退出恢复原值并清 l1/mails 缓存。
    """

    def __enter__(self):
        t = super().__enter__()
        import state
        from handlers_impl import common, explore
        root = t.path.parent
        mail = root / "mail.json"
        mail.write_text("[]", encoding="utf-8")
        bmod = sys.modules[handlers._battle_spot_act.__module__]
        self._home_common = common
        self._home_explore = explore
        self._home_bmod = bmod
        self._home_old = (
            common.MAIL_FILE, common._MAIL_PATH, common._MAIL_TMP,
            explore.MAIL_FILE, bmod._BATTLE_STATE_PATH)
        common.MAIL_FILE = str(mail)
        common._MAIL_PATH = mail
        common._MAIL_TMP = root / "mail.json.tmp"
        explore.MAIL_FILE = str(mail)
        bmod._BATTLE_STATE_PATH = root / "battle_state.json"
        common._cache.pop("mails", None)
        return t

    def __exit__(self, *exc):
        common, explore = self._home_common, self._home_explore
        (common.MAIL_FILE, common._MAIL_PATH, common._MAIL_TMP,
         explore.MAIL_FILE, self._home_bmod._BATTLE_STATE_PATH) = self._home_old
        common._cache.pop("mails", None)
        return super().__exit__(*exc)


def t_v023_quickbuy_resource_float32():
    """Mall/quickBuyResource：resource 值是宝石成本；单精度操作数，双精度乘积
    floor(float32(cost)*float32(8.33/2.77))（cost=100→832）；
    原子扣钻/发资源并同步 explore_info；成功回明文 [] 且登记 PLAIN_ACK_ROUTES；
    空/缺/全 0/非法/余额不足均不扣不发不改 L1。"""
    import state
    import gfserver
    from handlers_impl import shop

    eq("Mall/quickBuyResource" in gfserver.PLAIN_ACK_ROUTES, True,
       "Mall/quickBuyResource 必须登记 PLAIN_ACK_ROUTES（明文 ack）")
    # 单精度口径直接校验：8.33f=8.3299999237 → 100×8.33f floor=832（非 833）
    eq(shop._quick_buy_resource_amount(100, 8.33), 832,
       "cost=100 单精度操作数、双精度乘积向下取整应为 832")
    eq(shop._quick_buy_resource_amount(2, 2.77), 5, "part 2 → 5")

    d = {
        "user_info": {"id": "42", "gem": "1000", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "item_with_user_info": [],
    }
    with _TempL1(d) as t:
        eq(handlers.mall_quick_buy_resource("42", {"resource": {"mp": 1}}),
           [], "成功响应必须是明文 ack []")
        f = t.read()
        eq(f["user_info"]["gem"], "999", "mp cost=1 扣 1 钻")
        eq(f["user_info"]["mp"], "8", "mp cost=1 发 8（floor 8.33）")
        eq(f["explore_info"]["mp"], "8", "add_wallet 同步 explore_info")

        eq(handlers.mall_quick_buy_resource("42", {"resource": {"mp": 3}}),
           [], "mp cost=3 成功回 []")
        f = t.read()
        eq(f["user_info"]["gem"], "996", "累计扣 1+3")
        eq(f["user_info"]["mp"], "32", "mp cost=3 → +24（8+24=32）")
        eq(f["explore_info"]["mp"], "32", "explore_info 同步 32")

        eq(handlers.mall_quick_buy_resource("42", {"resource": {"part": 2}}),
           [], "part cost=2 成功回 []")
        f = t.read()
        eq(f["user_info"]["gem"], "994", "累计扣 4")
        eq(f["user_info"]["part"], "5", "part cost=2 → 5（floor 5.54）")
        eq(f["explore_info"]["part"], "5", "explore_info part=5")

        # 单精度关键：cost=100 → 832，不是 833
        eq(handlers.mall_quick_buy_resource("42", {"resource": {"mp": 100}}),
           [], "mp cost=100 成功回 []")
        f = t.read()
        eq(f["user_info"]["gem"], "894", "累计扣 104")
        eq(f["user_info"]["mp"], "864", "mp cost=100 必须 +832（32+832=864）")
        eq(f["explore_info"]["mp"], "864", "explore_info mp=864")

        # 字符串成本可转（"2" → int 2）
        eq(handlers.mall_quick_buy_resource("42", {"resource": {"ammo": "2"}}),
           [], "字符串成本 '2' 可转 int 并成功回 []")
        f = t.read()
        eq(f["user_info"]["gem"], "892", "累计扣 106")
        eq(f["user_info"]["ammo"], "16", "ammo cost=2 → 16")
        eq(f["explore_info"]["ammo"], "16", "explore_info ammo=16")
        eq(f["user_info"]["mre"], "0", "未请求资源不变")

        # 缺 resource/非空全零兼容；显式空、非对象和非法成本拒绝。
        before = t.read()
        before_bytes = t.path.read_bytes()
        with patch.object(state, 'save', side_effect=AssertionError('快购空操作不得写档')):
            for noop in ({}, {'resource': {'mp': 0}}, {'resource': {'mp': '0', 'part': 0}}):
                eq(handlers.mall_quick_buy_resource('42', noop), [])
                eq(t.read(), before)
                eq(t.path.read_bytes(), before_bytes)

        for bad in ({'resource': {}}, {'resource': 'x'}, {"resource": {"mp": -1}},
                    {"resource": {"mp": 1.5}},
                    {"resource": {"mp": "1.5"}},
                    {"resource": {"mp": "abc"}},
                    {"resource": {"foo": 2}}):
            with patch.object(state, 'save', side_effect=AssertionError('拒单不得写档')):
                eq(handlers.mall_quick_buy_resource('42', bad), {'_quick_buy_error': 'invalid-gems'})
            eq(t.read(), before, '非法成本不得改 L1：%r' % (bad,))
            eq(t.path.read_bytes(), before_bytes)

    # 宝石不足：不扣不发不改 L1（返回明文错误，不出现负 gem）
    ins = {
        "user_info": {"id": "42", "gem": "3", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
    }
    with _TempL1(ins) as t:
        before = t.read()
        with patch.object(state, 'save', side_effect=AssertionError('余额不足不得写档')):
            r = handlers.mall_quick_buy_resource('42', {'resource': {'mp': 4}})
        eq(r, {'_quick_buy_error': 'no-gems'})
        eq(t.read(), before, "钻石不足不得扣钻/发资源/改 L1")
        _ins_log = t.path.parent / "l1.changes.log"
        eq(_ins_log.exists(), False,
           "钻石不足前置拒绝不得写 l1.changes.log 副作用")

    # 复核（2026-12-22）：explore_info 为真值非 dict（'x'/5/[1]/True/3.5）
    # 或 None 时，quickBuy 的 add_wallet 不得 AttributeError → 500；坏容器
    # 归一为 {} 后正常扣钻/发资源并写回 explore_info，且留痕。
    for bad_ex in (None, "x", 5, [1], True, 3.5):
        db_ex = {
            "user_info": {"id": "42", "gem": "100", "mp": "0", "ammo": "0",
                          "mre": "0", "part": "0"},
            "explore_info": bad_ex,
            "item_with_user_info": [],
        }
        with _TempL1(db_ex) as t:
            eq(handlers.mall_quick_buy_resource(
                "42", {"resource": {"mp": 1}}), [],
               "explore_info=%r quickBuy 成功应回明文 []" % (bad_ex,))
            f_ex = t.read()
            eq(isinstance(f_ex.get("explore_info"), dict), True,
               "explore_info=%r 归一为 dict：%r"
               % (bad_ex, f_ex.get("explore_info")))
            eq(f_ex["user_info"]["gem"], "99",
               "explore_info=%r 仍按成本扣 1 钻" % (bad_ex,))
            eq(f_ex["explore_info"]["mp"], "8",
               "explore_info=%r 仍发 mp=8 并写回" % (bad_ex,))
            _ex_log = t.path.parent / "l1.changes.log"
            if (not _ex_log.exists()
                    or "explore_info" not in _ex_log.read_text(encoding="utf-8")):
                raise AssertionError(
                    "explore_info=%r 坏档归一未留痕：%r"
                    % (bad_ex, _ex_log.read_text(encoding="utf-8")
                       if _ex_log.exists() else None))


def t_v023_mall_prize_package():
    """商城 status 购买成功带 prize=[Package]：gemToGiftbag（prize_id 含道具/
    核心、含人形）与 gemToItem/gemToResource 的 prize 是 dict 且字段=实际发放；
    L1 扣钻/入账正确；gemToMax 仍回明文 [] 且无 prize；状态 0 不白扣。"""
    import state
    from handlers_impl import common

    d = {
        "user_info": {"id": "42", "gem": "2000", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0", "core": "0", "coin1": "0",
                      "coin2": "0", "coin3": "0", "maxgun": "100",
                      "maxequip": "100", "max_fairy": "10",
                      "max_sangvis": "10", "maxdorm": "7", "maxteam": "10",
                      "max_fix_slot": "4", "max_build_slot": "6",
                      "max_equip_build_slot": "4", "max_gun_preset": "2",
                      "max_upgrade_slot": "2"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "item_with_user_info": [], "gun_with_user_info": [],
        "equip_with_user_info": {}, "gift_with_user_info": [],
        "furniture_with_user_info": [], "furniture_id_seq": 0,
        "skin_with_user_info": {}, "commander_uniform_info": [],
        "battlepass_pt_item": {},
    }
    import copy
    from handlers_impl import shop
    for inf in (float('inf'), -float('inf')):
        damaged = copy.deepcopy(d)
        damaged['user_info']['maxgun'] = inf
        with _TempL1(damaged) as t:
            eq(shop._mall_effective_num({}, inf), 1, '非有限数量按一份')
            for bad in (None, []):
                for fn in (handlers.mall_gem_to_item, handlers.mall_gem_to_resource,
                           handlers.mall_gem_to_giftbag, handlers.mall_gem_to_max):
                    eq(fn('42', bad)['status'], 0, '非对象购买拒绝')
            eq(handlers.mall_gem_to_max('42', {'type': inf})['status'], 0, '无效扩容类型')
            eq(t.read(), damaged, '拒绝无变动')
            eq(handlers.mall_gem_to_max('42', {'type': 1, 'num': inf}), [], '非有限上限扩容')
            eq(t.read()['user_info']['maxgun'], '10', '坏上限从零扩一档')
            for fn, mid in ((handlers.mall_gem_to_item, 35), (handlers.mall_gem_to_resource, 1)):
                eq(fn('42', {'mall_id': mid, 'num': inf})['status'], 1, '既有直购非有限数量买一份')
            before_giftbag = t.path.read_bytes()
            with _no_factory_writes(state):
                eq(handlers.mall_gem_to_giftbag('42', {'mall_id': 205, 'num': inf}),
                   {'status': 0}, '礼包数量必须为有限正整数，不可降为一份收费')
            eq(t.path.read_bytes(), before_giftbag, '礼包拒单不扣钻、不发任何奖品')
            eq(int(t.read()['user_info']['gem']), 2000-280-20-180, '只扣既有直购与扩容')
    with _TempL1(d) as t:
        # 205：580 钻 → prize_id 83 = 核心 4 + 道具 2-20,3-10
        r = handlers.mall_gem_to_giftbag("42", {"mall_id": 205, "num": 1})
        eq(r.get("status"), 1, "gemToGiftbag 205 应成功: %r" % (r,))
        prize = r.get("prize")
        if (not isinstance(prize, list) or len(prize) != 1
                or not isinstance(prize[0], dict)):
            raise AssertionError("prize 必须是长度 1 的 Package(dict) 数组：%r"
                                 % (r,))
        eq(prize[0].get("item_ids"), "2-20,3-10", "Package item_ids 实际发放")
        eq(prize[0].get("core"), 4, "Package core=4（全列 prize）")
        f = t.read()
        eq(f["user_info"]["gem"], "1420", "205 扣 580 钻")
        eq(f["user_info"]["core"], "4", "core 入账")
        eq(common._item_num(f, 2), 20, "道具 2 入账 20")
        eq(common._item_num(f, 3), 10, "道具 3 入账 10")

        # 341：100010-1 活动代币价转钻石价 1 钻 → prize_id 161 人形 20
        r = handlers.mall_gem_to_giftbag("42", {"mall_id": 341, "num": 1})
        eq(r.get("status"), 1, "gemToGiftbag 341 应成功: %r" % (r,))
        prize = r.get("prize")
        if not isinstance(prize, list) or len(prize) != 1 \
                or not isinstance(prize[0], dict):
            raise AssertionError("341 prize 应为 Package 数组：%r" % (r,))
        eq(prize[0].get("gun_id"), [20], "Package gun_id=[20]")
        f = t.read()
        eq(f["user_info"]["gem"], "1419", "341 扣 1 钻")
        eq(len(f["gun_with_user_info"]), 1, "人形落 1 行")
        eq(f["gun_with_user_info"][0].get("gun_id"), "20", "人形 gun_id=20")
        if "20" not in str(f["user_info"].get("gun_collect") or "").split(","):
            raise AssertionError("人形 20 未并入 gun_collect")

        # 35：20 钻 → item_ids 10606-5；battlepass_pt_item 同步 item 10606
        r = handlers.mall_gem_to_item("42", {"mall_id": 35, "num": 1,
                                             "is_special": 1})
        eq(r.get("status"), 1, "gemToItem 35 应成功: %r" % (r,))
        prize = r.get("prize")
        if not isinstance(prize, list) or len(prize) != 1 \
                or not isinstance(prize[0], dict):
            raise AssertionError("gemToItem prize 应为 Package 数组：%r" % (r,))
        eq(prize[0].get("item_ids"), "10606-5", "gemToItem Package item_ids")
        f = t.read()
        eq(f["user_info"]["gem"], "1399", "gemToItem 扣 20 钻")
        eq(common._item_num(f, 10606), 5, "item 10606 入账 5")
        eq(str((f.get("battlepass_pt_item") or {}).get("10606")), "5",
           "battlepass_pt_item[10606] 同步为 item 总量")

        # 重复购买仍正常成交带 prize（按价扣钻，不重复扣双倍/不吞奖）
        r = handlers.mall_gem_to_item("42", {"mall_id": 35, "num": 1})
        eq(r.get("status"), 1, "gemToItem 重复购买成功")
        if not isinstance(r.get("prize"), list) or not isinstance(
                r["prize"][0], dict):
            raise AssertionError("重复购买 prize 仍为 Package 数组：%r" % (r,))
        f = t.read()
        eq(f["user_info"]["gem"], "1379", "第二次只扣 20")
        eq(common._item_num(f, 10606), 10, "10606 累计 10")
        eq(str((f.get("battlepass_pt_item") or {}).get("10606")), "10",
           "pt 镜像累计 10")

        # gemToMax：仍明文 [] 且无 prize（type=1 单行 280 钻/+10 maxgun）
        r = handlers.mall_gem_to_max("42", {"type": 1, "num": 1})
        eq(r, [], "gemToMax 成功响应仍必须是明文 []")
        f = t.read()
        eq(f["user_info"]["gem"], "1099", "gemToMax 扣 280 钻")
        eq(f["user_info"]["maxgun"], "110", "gemToMax maxgun +10")

        # gemToResource：type=2 id=1，180 钻 → mp 1500，成功也带 prize
        r = handlers.mall_gem_to_resource("42", {"mall_id": 1, "num": 1,
                                                 "is_special": 1})
        eq(r.get("status"), 1, "gemToResource 应成功: %r" % (r,))
        prize = r.get("prize")
        if not isinstance(prize, list) or len(prize) != 1 \
                or not isinstance(prize[0], dict):
            raise AssertionError("gemToResource prize 应为 Package 数组：%r"
                                 % (r,))
        eq(prize[0].get("mp"), 1500, "gemToResource Package mp=1500")
        f = t.read()
        eq(f["user_info"]["gem"], "919", "gemToResource 扣 180 钻")
        eq(f["user_info"]["mp"], "1500", "mp 入账 1500")
        eq(f["explore_info"]["mp"], "1500", "explore_info mp=1500")

    # 状态 0 / 余额不足：三条 status 购买回 {"status":0}，不扣不发不改 L1
    d0 = {
        "user_info": {"id": "42", "gem": "5", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0", "core": "0", "coin1": "0",
                      "coin2": "0", "coin3": "0", "maxgun": "100",
                      "maxequip": "100", "max_fairy": "10",
                      "max_sangvis": "10", "maxdorm": "7", "maxteam": "10",
                      "max_fix_slot": "4", "max_build_slot": "6",
                      "max_equip_build_slot": "4", "max_gun_preset": "2",
                      "max_upgrade_slot": "2"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "item_with_user_info": [], "gun_with_user_info": [],
        "equip_with_user_info": {}, "gift_with_user_info": [],
        "furniture_with_user_info": [], "furniture_id_seq": 0,
        "skin_with_user_info": {}, "commander_uniform_info": [],
        "battlepass_pt_item": {},
    }
    with _TempL1(d0) as t:
        before = t.read()
        for fn, req in (
                (handlers.mall_gem_to_giftbag,
                 {"mall_id": 205, "num": 1}),
                (handlers.mall_gem_to_item,
                 {"mall_id": 35, "num": 1}),
                (handlers.mall_gem_to_resource,
                 {"mall_id": 1, "num": 1})):
            r = fn("42", req)
            eq(r, {"status": 0},
               "余额不足分支必须仍为 {'status':0}: %r" % (r,))
        eq(t.read(), before, "余额不足不得改 L1（不白扣不发）")
        _d0_log = t.path.parent / "l1.changes.log"
        eq(_d0_log.exists(), False,
           "商城余额不足前置拒绝不得写 l1.changes.log 副作用")
        r = handlers.mall_gem_to_max("42", {"type": 1, "num": 1})
        eq(r.get("status"), 0, "gemToMax 余额不足拒绝")
        eq("prize" in r, False, "gemToMax 拒绝不得带 prize")
        eq(t.read(), before, "gemToMax 余额不足不得改 L1")


def t_v023_mall_package_special_columns():
    """复核：gemToGiftbag 经真实 mall_info/prize_all 的 Package 形状与落账：
    254 家具 / 256 装备 / 230 妖精 / 1211 指挥官制服 / 206 coins+item /
    253 皮肤 / 98039 bp_pay+item+gift 全部进入 prize 并实际落 L1。"""
    import state
    from handlers_impl import common

    d = {
        "user_info": {"id": "42", "gem": "100000", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0", "core": "0", "coin1": "0",
                      "coin2": "0", "coin3": "0", "bp_pay": "0",
                      "user_exp": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "item_with_user_info": [], "gun_with_user_info": [],
        "equip_with_user_info": {}, "gift_with_user_info": [],
        "furniture_with_user_info": [], "furniture_id_seq": 0,
        "skin_with_user_info": {}, "commander_uniform_info": [],
        "fairy_with_user_info": {}, "battlepass_pt_item": {},
        "quest_progress": {}, "dorm_score_info": {},
    }
    with _TempL1(d) as t:
        def buy(mid):
            r = handlers.mall_gem_to_giftbag(
                "42", {"mall_id": mid, "num": 1})
            eq(r.get("status"), 1, "mall %s 应成功：%r" % (mid, r))
            prize = r.get("prize")
            if (not isinstance(prize, list) or len(prize) != 1
                    or not isinstance(prize[0], dict)):
                raise AssertionError(
                    "mall %s prize 应为单元素 Package(dict)：%r" % (mid, r))
            return prize[0]

        # 254：100 钻 → prize 122 furniture 2002
        p = buy(254)
        fur_p = p.get("furniture")
        if (not isinstance(fur_p, list) or len(fur_p) != 1
                or fur_p[0].get("furniture_id") != 2002
                or not isinstance(fur_p[0].get("dorm_with_user_id"), int)):
            raise AssertionError("254 prize.furniture 形状错误：%r" % (p,))
        f = t.read()
        eq(f["user_info"]["gem"], "99900", "254 扣 100 钻")
        eq(len(f["furniture_with_user_info"]), 1, "254 建 1 行家具")
        fr = f["furniture_with_user_info"][0]
        eq(str(fr.get("furniture_id")), "2002", "254 家具 furniture_id=2002")
        eq(int(fr.get("id")), fur_p[0]["dorm_with_user_id"],
           "254 prize.dorm_with_user_id = 实际家具实例 id")

        # 256：100 钻 → prize 124 equip 94
        p = buy(256)
        eq(p.get("equip_ids"), [94], "256 prize.equip_ids=[94]")
        eq(len(p.get("equips") or []), 1, "256 prize.equips 含整行装备")
        eq(str((p.get("equips") or [{}])[0].get("equip_id")), "94",
           "256 prize.equips[0].equip_id='94'")
        f = t.read()
        eq(f["user_info"]["gem"], "99800", "256 扣 100 钻")
        eqs = list((f.get("equip_with_user_info") or {}).values())
        eq(len(eqs), 1, "256 建 1 行装备")
        eq(str(eqs[0].get("equip_id")), "94", "256 装备落库 equip_id=94")
        eq(str(eqs[0].get("id")), str((p.get("equips") or [{}])[0].get("id")),
           "256 prize.equips 行 id 与实际装备行一致")

        # 230：80 钻 → prize 116 fairy 1002-0
        p = buy(230)
        eq(p.get("fairy_ids"), ["1002-0"], "230 prize.fairy_ids=['1002-0']")
        f = t.read()
        eq(f["user_info"]["gem"], "99720", "230 扣 80 钻")
        fairies = list((f.get("fairy_with_user_info") or {}).values())
        eq(len(fairies), 1, "230 建 1 只妖精")
        eq(str(fairies[0].get("fairy_id")), "1002", "230 妖精落库 1002")

        # 1211：400 钻 → prize 91211 commander_uniform 1211
        p = buy(1211)
        eq(p.get("commander_uniform"), [{"commander_uniform_id": 1211}],
           "1211 prize.commander_uniform 对象数组")
        f = t.read()
        eq(f["user_info"]["gem"], "99320", "1211 扣 400 钻")
        cu = f.get("commander_uniform_info") or []
        eq(len(cu), 1, "1211 建 1 行指挥官制服")
        eq(str(cu[0].get("commander_uniform_id")), "1211",
           "1211 制服落库 1211")
        eq(str(cu[0].get("user_id")), "42", "1211 制服 user_id=42")

        # 206：168 钻 → prize 84 coins 3-200 + item_ids 2-4
        p = buy(206)
        eq(p.get("coins"), "3-200", "206 prize.coins='3-200'")
        eq(p.get("item_ids"), "2-4", "206 prize.item_ids='2-4'")
        f = t.read()
        eq(f["user_info"]["gem"], "99152", "206 扣 168 钻")
        eq(str(f["user_info"].get("coin3")), "200", "206 coin3 落库 200")
        eq(common._item_num(f, 2), 4, "206 道具 2 入账 4")

        # 253：150 钻 → prize 128 skin 206
        p = buy(253)
        eq(str(p.get("skin")), "206", "253 prize.skin='206'")
        f = t.read()
        eq(f["user_info"]["gem"], "99002", "253 扣 150 钻")
        if "206" not in (f.get("skin_with_user_info") or {}):
            raise AssertionError("253 皮肤 206 未落库：%r"
                                 % (f.get("skin_with_user_info"),))

        # 98039：1 钻 → prize 7547 bp_pay=60 + item 506/10603 + gift 100003
        p = buy(98039)
        eq(p.get("bp_pay"), 60, "98039 prize.bp_pay=60")
        eq(p.get("item_ids"), "506-1000,10603-60",
           "98039 prize.item_ids 全列")
        eq(p.get("gift"), "100003-10", "98039 prize.gift='100003-10'")
        f = t.read()
        eq(f["user_info"]["gem"], "99001", "98039 扣 1 钻（累计 99001）")
        eq(str(f["user_info"].get("bp_pay")), "60", "98039 bp_pay 落库 60")
        eq(common._item_num(f, 506), 1000, "98039 item 506 入账 1000")
        eq(common._item_num(f, 10603), 60, "98039 item 10603 入账 60")
        gift = next((g for g in f["gift_with_user_info"]
                     if str(g.get("item_id")) == "100003"), None)
        if not gift or str(gift.get("number")) != "10":
            raise AssertionError("98039 gift 100003 未入账 10：%r" % (gift,))

        # 复核（2026-12-22 前瞻闭合）：Sangvis/exchangeMall 回包只使用本次
        # 实际落账 Package；缺 package_obj 的 package 条目不再用
        # _prize_package 占位重建（家具实例 id / equips 必须来自实际发放）。
        from handlers_impl import shop as shop_mod
        d_sv = {"user_info": {"id": "42", "mp": "0", "ammo": "0",
                              "mre": "0", "part": "0", "gem": "0",
                              "core": "0"},
                "explore_info": {"mp": "0", "ammo": "0", "mre": "0",
                                 "part": "0"},
                "item_with_user_info": [], "gun_with_user_info": [],
                "equip_with_user_info": {}, "furniture_with_user_info": [],
                "furniture_id_seq": 0, "skin_with_user_info": {},
                "commander_uniform_info": []}
        notes_sv = []
        with patch.object(state, "log_note", side_effect=notes_sv.append):
            pkg_missing = shop_mod._sangvis_mall_got_package(
                [{"package": 122}])
        eq(pkg_missing.get("furniture"), [],
           "缺 package_obj 的 package 条目不重建家具占位")
        if not any("不重建占位" in str(x) for x in notes_sv):
            raise AssertionError("缺实际 Package 未留痕：%r" % (notes_sv,))
        cap_f = []
        got_f = common._grant_prize(d_sv, 122, capture=cap_f)
        eq(got_f, [{"package": "122"}], "122 实发")
        pkg_f = shop_mod._sangvis_mall_got_package(
            [{"package": "122", "package_obj": cap_f[-1]}])
        fur_list = pkg_f.get("furniture") or []
        if (len(fur_list) != 1
                or fur_list[0].get("furniture_id") != 2002
                or int(fur_list[0].get("dorm_with_user_id") or 0) <= 0):
            raise AssertionError("实际 Package 家具实例 id 未回显：%r"
                                 % (pkg_f,))
        cap_e = []
        got_e = common._grant_prize(d_sv, 124, capture=cap_e)
        eq(got_e, [{"package": "124"}], "124 实发")
        pkg_e = shop_mod._sangvis_mall_got_package(
            [{"package": "124", "package_obj": cap_e[-1]}])
        eq(pkg_e.get("equip_ids"), [94], "实际 Package equip_ids=[94]")
        if (not isinstance(pkg_e.get("equips"), list)
                or len(pkg_e["equips"]) != 1):
            raise AssertionError("实际 Package equips 未回显：%r" % (pkg_e,))


def t_v023_month_card_settle_and_autotime():
    """月卡：card1 每日 30 钻（跨日再发、同日重复不发）；card2 每日
    500/500/500/300（user_info + explore_info）；过期不发；card3 有效时自律
    number 上限 5、过期/无卡 3；start + settle 都 clamp；购买 card1 扣一次价
    且当日权益立刻到账/续费顺延/同日不重复发；card2/3 购买当日权益生效。"""
    import state
    from handlers_impl import common, train as train_mod

    # 复核：北京日界必须用独立字面量锁死，不能拿 _bj_day_start 自身当期望
    # （否则把公式改成宿主本地或 UTC 日界时所有月卡断言仍可能通过）。
    # 1798734600 = 2026-12-31 16:30 UTC = 2027-01-01 00:30 北京时间；
    # 1798732800 = 2027-01-01 00:00 北京（2026-12-31 16:00 UTC）；
    # 1798732799 = 北京 2026-12-31 23:59:59；
    # 1798646400 = 北京 2026-12-31 00:00（2026-12-30 16:00 UTC）。
    eq(common._bj_day_start(1798734600), 1798732800,
       "_bj_day_start(北京 2027-01-01 00:30) 必须为 1798732800")
    eq(common._bj_day_start(1798732800), 1798732800,
       "_bj_day_start(北京 2027-01-01 00:00 整点) 必须为 1798732800")
    eq(common._bj_day_start(1798732799), 1798646400,
       "_bj_day_start(北京 2026-12-31 23:59:59) 必须为 1798646400")
    eq(common._bj_day_start(1798675200), 1798646400,
       "_bj_day_start(UTC 2026-12-31 00:00 = 北京 08:00) 必须为 1798646400")
    eq(common._bj_day_start(1798675199), 1798646400,
       "_bj_day_start(UTC 2026-12-31 00:00 前 1 秒 = 北京 12/31 07:59:59) "
       "必须仍属 1798646400")
    eq(common._bj_day_start(1798646399), 1798560000,
       "_bj_day_start 北京 12/30 23:59:59 必须为 1798560000")

    day0 = common._bj_day_start(1797000000)
    now = day0 + 12 * 3600
    clock = {"now": now}

    def mk(**ui):
        u = {"id": "42", "gem": "0", "mp": "0", "ammo": "0", "mre": "0",
             "part": "0", "monthlycard1_end_time": "0",
             "monthlycard2_end_time": "0", "monthlycard3_end_time": "0",
             "last_monthlycard1_recover_time": "0",
             "last_monthlycard2_recover_time": "0",
             "last_monthlycard3_recover_time": "0"}
        u.update(ui)
        return {"user_info": u,
                "explore_info": {"mp": "0", "ammo": "0", "mre": "0",
                                 "part": "0"},
                "item_with_user_info": [], "gun_with_user_info": [],
                "auto_mission_act_info": [], "quest_progress": {}}

    # card1：有效期内每天只发一次 30 钻，跨日再发
    clk = {"now": now}
    with _TempL1(mk(monthlycard1_end_time=str(now + 10 * 86400))) as t, \
            patch.object(state, "now", lambda: clk["now"]):
        eq(handlers.settle_monthly_cards_now(), 1, "card1 首日应结算")
        f = t.read()
        eq(f["user_info"]["gem"], "30", "card1 每日 30 钻")
        eq(f["user_info"]["last_monthlycard1_recover_time"], str(day0),
           "推进到今日日界")
        eq(handlers.settle_monthly_cards_now(), 0, "同日重复调用不结算")
        eq(t.read()["user_info"]["gem"], "30", "同日不再发 30 钻")
        clk["now"] = now + 86400
        eq(handlers.settle_monthly_cards_now(), 1, "跨日应再结算")
        f = t.read()
        eq(f["user_info"]["gem"], "60", "跨日再发 30 → 60")
        eq(f["user_info"]["last_monthlycard1_recover_time"],
           str(common._bj_day_start(now + 86400)), "跨日推进到新日界")
        eq(handlers.settle_monthly_cards_now(), 0, "新日重复调用不结算")

    # card2：每日 500/500/500/300，钱包两块同步
    clk["now"] = now
    with _TempL1(mk(monthlycard2_end_time=str(now + 10 * 86400))) as t, \
            patch.object(state, "now", lambda: clk["now"]):
        eq(handlers.settle_monthly_cards_now(), 1, "card2 首日应结算")
        f = t.read()
        for k in ("mp", "ammo", "mre"):
            eq(f["user_info"][k], "500", "card2 每日 %s=500" % k)
            eq(f["explore_info"][k], "500", "card2 explore_info %s=500" % k)
        eq(f["user_info"]["part"], "300", "card2 每日 part=300")
        eq(f["explore_info"]["part"], "300", "card2 explore_info part=300")
        eq(f["user_info"]["last_monthlycard2_recover_time"], str(day0),
           "card2 推进日界")
        eq(handlers.settle_monthly_cards_now(), 0, "card2 同日不重复发")
        eq(t.read()["user_info"]["mp"], "500", "card2 同日不重复加资源")

    # 过期不发
    with _TempL1(mk(monthlycard1_end_time=str(now - 1),
                     monthlycard2_end_time=str(now - 1),
                     monthlycard3_end_time=str(now - 1))) as t, \
            patch.object(state, "now", lambda: clk["now"]):
        eq(handlers.settle_monthly_cards_now(), 0, "过期月卡不结算")
        f = t.read()
        eq(f["user_info"]["gem"], "0", "过期 card1 不发钻")
        eq(f["user_info"]["mp"], "0", "过期 card2 不发资源")
        eq(f["user_info"]["last_monthlycard1_recover_time"], "0",
           "过期不推进 recover")
        eq(handlers.settle_monthly_cards(f, now), [], "helper 过期返回空")

    # card3：有效 → 自律上限 5；过期/无卡 → 3；结算只推进 recover 不发资源
    clk["now"] = now
    with _TempL1(mk(monthlycard3_end_time=str(now + 10 * 86400))) as t, \
            patch.object(state, "now", lambda: clk["now"]):
        eq(handlers._auto_mission_max_number(), 5, "有效 card3 上限=5")
        eq(handlers.settle_monthly_cards_now(), 1, "card3 也推进 recover")
        f = t.read()
        eq(f["user_info"]["last_monthlycard3_recover_time"], str(day0),
           "card3 recover 推进日界")
        eq(f["user_info"]["gem"], "0", "card3 无资源权益")
        eq(f["user_info"]["mp"], "0", "card3 不发四资源")
        clk["now"] = now + 10 * 86400 + 1
        eq(handlers._auto_mission_max_number(), 3, "card3 过期后上限=3")
    clk["now"] = now
    with _TempL1(mk()) as t, patch.object(state, "now",
                                         lambda: clk["now"]):
        eq(handlers._auto_mission_max_number(), 3, "无月卡上限=3")

    # start_auto_mission / _automission_settle 都按 card3 状态 clamp
    row = {"duration": 3600, "mp": 100, "ammo": 0, "mre": 0, "part": 0,
           "experience": 50, "gun_n_pool": "", "gun_1_pool": "",
           "limit_guns": "", "equip_n_pool": "", "equip_1_pool": "",
           "limit_equips": "", "component_n_pool": "",
           "component_1_pool": "", "limit_component": "",
           "draw_event_id": 0, "team_effect": 0, "expect_gun_level": 0}
    for mc3, want in ((str(now + 10 * 86400), 5), ("0", 3)):
        with _TempL1(mk(monthlycard3_end_time=mc3)) as t, \
                patch.object(state, "now", lambda: clk["now"]), \
                patch.object(train_mod, "_auto_mission_row",
                             lambda mid: row):
            resp = handlers.start_auto_mission("42", {"auto_mission_id": 1,
                                                      "number": 5,
                                                      "team_ids": [1]})
            f = t.read()
            act = f["auto_mission_act_info"][0]
            eq(act["number"], str(want), "start clamp number=%d" % want)
            eq(act["end_time"], str(now + 3600 * want),
               "end_time 按 clamp 后批次")
            eq(resp.get("user_info", {}).get("monthlycard3_end_time"), mc3,
               "startAutoMission 响应 user_info 必须携带 monthlycard3_end_time")
            out = train_mod._automission_settle(f, 1, 5, [])
            eq(out["success_number"], want,
               "_automission_settle 也要 clamp=%d" % want)
            eq(out["add_user_exp"], 50 * want, "user_exp 按 clamp 批次数")

    def funded_auto():
        d = mk(monthlycard3_end_time=str(now + 5))
        state.add_item(d, 525, 20)
        return d

    for finish, elapsed in ((handlers.automission_finish, 18001), (handlers.quick_auto_mission, 10)):
        clk['now'] = now
        with _TempL1(funded_auto()) as t, \
                patch.object(state, 'now', lambda: clk['now']), \
                patch.object(train_mod, '_auto_mission_row', lambda mid: row):
            handlers.start_auto_mission('42', {'auto_mission_id': 1, 'number': 5, 'team_ids': [1]})
            eq(t.read()['auto_mission_act_info'][0]['number'], '5', '到期前授权五批')
            clk['now'] += elapsed
            result = finish('42', {'auto_mission_id': 1, 'number': 1})
            eq(result['success_number'], 5, '到期后保留已授权批次')
            eq(result['add_user_exp'], 250, '到期后五批收益')
            eq(t.read()['auto_mission_act_info'], [], '领取后清 act')

    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    with _TempL1(mk(monthlycard3_end_time=str(now + 5))) as t, \
            patch.object(state, 'now', lambda: clk['now']), \
            patch.object(train_mod, '_auto_mission_row', lambda mid: row):
        clk['now'] = now
        req = {'auto_mission_id': 1, 'number': 5, 'team_ids': [1]}
        handlers.start_auto_mission('42', req)
        clk['now'] += 18001
        ready = Barrier(2)
        def claim(_):
            ready.wait(timeout=5)
            return handlers.automission_finish('42', req)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, range(2)))
        eq(sorted(x['success_number'] for x in results), [0, 5])
        eq(sum(x['add_user_exp'] for x in results), 250)
        before = t.read()
        repeat = handlers.automission_finish('42', req)
        eq(repeat['success_number'], 0)
        eq(repeat['add_prize'], [])
        eq(t.read(), before, '重复 finish 不发奖')

    with patch.object(state, 'now', lambda: clk['now']), patch.object(train_mod, '_auto_mission_row', lambda mid: row):
        clk['now'] = now
        with _TempL1(mk()) as t:
            for bad in (dict(is_quick='1'), dict(number=float('inf')), dict(is_quick='bad')):
                handlers.start_auto_mission('42', dict(req, **bad))
                eq(t.read()['auto_mission_act_info'], [], '缺券或非法参数不创建任务')
            handlers.start_auto_mission('42', dict(req, is_quick='0'))
            before = t.read()
            eq(int(before['auto_mission_act_info'][0]['end_time']) > now, True)
            eq(handlers.quick_auto_mission('42', req)['success_number'], 0)
            eq(t.read(), before, '零库存保留原任务')
        act = dict(auto_mission_id='1', number='3', end_time='1', team_ids='1')
        for acts in ([act, act], [act, dict(act, auto_mission_id='01')],
                     [dict(auto_mission_id='1')], [dict(auto_mission_id='1', number='3')],
                     [dict(auto_mission_id='1', end_time='1')], [dict(act, number=True)],
                     [dict(act, number='0')], [dict(act, end_time='bad')],
                     *([dict(act, number=n, end_time=end)] for n in ('6', '99999999')
                       for end in ('1', str(now + 3600)))):
            with _TempL1(dict(funded_auto(), auto_mission_act_info=acts)) as t:
                before = t.read()
                for call in (handlers.quick_auto_mission, handlers.automission_finish,
                             handlers.automission_finish, handlers.quick_auto_mission):
                    eq(call('42', req)['success_number'], 0, '重复或残缺凭据拒绝交叉结算')
                    eq(t.read(), before, '坏凭据保留原行，不扣券不发奖')
        cost = train_mod._quick_auto_cost(3600)
        for concurrent in (False, True):
            clk['now'] = now + 6  # funded_auto 的月卡已过期，五批请求只授权三批
            with _TempL1(funded_auto()) as t:
                ready = Barrier(2)
                def start(_):
                    if concurrent:
                        ready.wait(timeout=5)
                    return handlers.start_auto_mission('42', dict(req, is_quick=1))['auto_mission_act_info']
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first, second = list(pool.map(start, range(2))) if concurrent else (start(0), start(1))
                eq(first, second)
                eq(len(first), 1)
                before = t.read()
                eq(train_mod._item_number(before, 525), 20 - cost, '快速开始只支付一次')
                handlers.start_auto_mission('42', dict(req, number=1, team_ids=[2]))
                eq(t.read(), before, '普通开始不能覆盖已付款任务')
                eq(handlers.automission_finish('42', req)['success_number'], 3)
        for other, elapsed in ((handlers.quick_auto_mission, 0),
                               (handlers.automission_finish, 0),
                               (handlers.automission_finish, 18001)):
            clk['now'] = now
            with _TempL1(funded_auto()) as t:
                handlers.start_auto_mission('42', req)
                clk['now'] += elapsed
                ready = Barrier(2)
                def race(fn):
                    ready.wait(timeout=5)
                    return fn('42', req)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(race, (handlers.quick_auto_mission, other)))
                eq(sorted(x['success_number'] for x in results), [0, 5])
                eq(sum(x['add_user_exp'] for x in results), 250)
                before = t.read()
                eq(train_mod._item_number(before, 525), 20 - (0 if elapsed else cost))
                eq(handlers.quick_auto_mission('42', req)['success_number'], 0)
                eq(t.read(), before, '快速重放不扣费不发奖')
        with _TempL1(funded_auto()) as t:
            handlers.start_auto_mission('42', dict(req, is_quick='1'))
            eq(train_mod._item_number(t.read(), 525), 20 - cost)
            eq(handlers.quick_auto_mission('42', req)['success_number'], 3)
            eq(train_mod._item_number(t.read(), 525), 20 - cost, '已付费立即完成不重扣')

    # fix-3（2026-12-26）：真实 L1 的 auto_mission_act_info 为 null。start
    # 的 apply 必须先把 null 归一为 list 再判重/追加并写回（响应也回 list，
    # 不得回 None）；quick/finish 的 _auto_settlement_act 也必须能读到该 list
    # 正常结算（head 曾归一为 []）。
    import json as _json_fix3
    clk['now'] = now + 6  # 月卡已过期 → 单次上限 3 批（同前文 funded_auto 口径）
    with _TempL1(dict(funded_auto(), auto_mission_act_info=None)) as t, \
            patch.object(state, 'now', lambda: clk['now']), \
            patch.object(train_mod, '_auto_mission_row', lambda mid: row):
        sr = handlers.start_auto_mission('42', req)
        eq(isinstance(sr.get('auto_mission_act_info'), list), True,
           'auto_mission_act_info=None 时 start 响应必须回 list（不得 None）：%r'
           % (sr.get('auto_mission_act_info'),))
        eq(len(sr['auto_mission_act_info']), 1, 'null 归一后 start 响应含 1 行')
        eq(sr['auto_mission_act_info'][0].get('auto_mission_id'), '1',
           'null 归一后行 auto_mission_id=1')
        eq(isinstance(t.read().get('auto_mission_act_info'), list), True,
           'auto_mission_act_info=None 时 start 必须把档内归一写回 list')
        eq(len(t.read()['auto_mission_act_info']), 1, '档内归一后 1 行')
        eq(handlers.automission_finish('42', req)['success_number'], 0,
           '未到点 finish 0 批')
        # quick 结算：同一 null 档转成有效到期行后必须能结算（非 None）
        t.path.write_text(_json_fix3.dumps(dict(
            funded_auto(), auto_mission_act_info=None), ensure_ascii=False),
            encoding='utf-8')
        handlers.start_auto_mission('42', dict(req, is_quick='1'))
        qu = handlers.quick_auto_mission('42', req)
        if 'success_number' not in qu:
            raise AssertionError('null 归一后 quick 必须返回结算字段：%r' % (qu,))
        eq(isinstance(qu.get('auto_mission_act_info'), list), True,
           'quick 响应 auto_mission_act_info 应为 list')
        eq(qu.get('success_number'), 3, 'null 档 quick 立即结算 3 批')
        eq(t.read()['auto_mission_act_info'], [], 'quick 后 act 清空')
    with _TempL1(dict(funded_auto(), auto_mission_act_info=None)) as t, \
            patch.object(state, 'now', lambda: clk['now']), \
            patch.object(train_mod, '_auto_mission_row', lambda mid: row):
        handlers.start_auto_mission('42', dict(req, is_quick='1'))
        clk['now'] += 18001
        fr = handlers.automission_finish('42', req)
        eq(fr.get('success_number'), 3, 'null 档 start 后 finish 到期结算 3 批')
        eq(isinstance(fr.get('auto_mission_act_info'), list), True,
           'null 档 finish 响应 auto_mission_act_info 应为 list')

    # 购买 card1：扣一次价 + 当日权益立刻进 prize/到账；同日不重复发；
    # 已有剩余时间续费按 max(cur, now)+30 天顺延。
    clk["now"] = now
    start_end = now + 5 * 86400
    with _TempL1(mk(gem="100",
                    monthlycard1_end_time=str(start_end))) as t, \
            patch.object(state, "now", lambda: clk["now"]):
        r = handlers.mall_gem_to_giftbag("42", {"mall_id": 98007,
                                               "num": 1})
        eq(r.get("status"), 1, "购买 card1 应成功: %r" % (r,))
        prize = r.get("prize")
        if not isinstance(prize, list) or len(prize) != 1 \
                or not isinstance(prize[0], dict):
            raise AssertionError("购买 card1 的 prize 应含当日权益 Package：%r"
                                 % (r,))
        eq(prize[0].get("gem"), 30, "card1 购买当日 30 钻并入 prize")
        f = t.read()
        u = f["user_info"]
        eq(u["gem"], "129", "100 - 1 + 30 = 129（只扣一次价）")
        eq(u["monthlycard1_end_time"], str(start_end + 30 * 86400),
           "未过期续费从原到期顺延 30 天")
        eq(u["last_monthlycard1_recover_time"], str(day0),
           "购买当日 recover 推进")
        eq(handlers.settle_monthly_cards_now(), 0,
           "购买当日再 settle 不得重复发")
        eq(t.read()["user_info"]["gem"], "129", "购买当日不重复发 30 钻")
        r2 = handlers.mall_gem_to_giftbag("42", {"mall_id": 98007,
                                                "num": 1})
        eq(r2.get("status"), 1, "同日再买 card1 仍成交")
        prize2 = r2.get("prize")
        if not isinstance(prize2, list) or len(prize2) != 1 \
                or not isinstance(prize2[0], dict):
            raise AssertionError("同日续费成功响应仍必须带 prize Package：%r"
                                 % (r2,))
        eq(common._package_has_content(prize2[0]), False,
           "同日续费 prize 为空字段 Package（当日权益不再重复发）")
        f = t.read()
        u = f["user_info"]
        eq(u["gem"], "128", "同日再买只扣价 1（不再发当日 30 钻）")
        eq(u["monthlycard1_end_time"], str(start_end + 60 * 86400),
           "续费继续顺延 30 天")
        eq(u["last_monthlycard1_recover_time"], str(day0),
           "recover 仍为今日")
        eq(handlers.settle_monthly_cards_now(), 0, "仍不重复结算")

    # 购买 card2：当日 500/500/500/300 立刻到账并并入 prize
    clk["now"] = now
    with _TempL1(mk(gem="100")) as t, \
            patch.object(state, "now", lambda: clk["now"]):
        r = handlers.mall_gem_to_giftbag("42", {"mall_id": 98008,
                                               "num": 1})
        eq(r.get("status"), 1, "购买 card2 应成功")
        p = (r.get("prize") or [{}])[0]
        if not isinstance(p, dict):
            raise AssertionError("card2 prize 元素应为 dict：%r" % (r,))
        eq(p.get("mp"), 500, "card2 购买当日 mp 进 prize")
        eq(p.get("part"), 300, "card2 购买当日 part 进 prize")
        f = t.read()
        u = f["user_info"]
        eq(u["gem"], "99", "card2 扣 1 钻且不返钻")
        for k in ("mp", "ammo", "mre"):
            eq(u[k], "500", "card2 当日 %s=500" % k)
            eq(f["explore_info"][k], "500", "card2 explore %s=500" % k)
        eq(u["part"], "300", "card2 当日 part=300")
        eq(u["monthlycard2_end_time"], str(now + 30 * 86400),
           "card2 到期 now+30天")
        eq(handlers.settle_monthly_cards_now(), 0, "card2 同日不重复发")

    # 购买 card3：扣价/写 end_time/recover；自律上限立刻 5
    clk["now"] = now
    with _TempL1(mk(gem="100")) as t, \
            patch.object(state, "now", lambda: clk["now"]):
        r = handlers.mall_gem_to_giftbag("42", {"mall_id": 98009,
                                               "num": 1})
        eq(r.get("status"), 1, "购买 card3 应成功")
        prize3 = r.get("prize")
        if not isinstance(prize3, list) or len(prize3) != 1 \
                or not isinstance(prize3[0], dict):
            raise AssertionError("购买 card3 成功响应必须带 prize Package：%r"
                                 % (r,))
        eq(common._package_has_content(prize3[0]), False,
           "card3 无资源权益时 prize 为全零字段 Package")
        f = t.read()
        u = f["user_info"]
        eq(u["gem"], "99", "card3 扣 1 钻")
        eq(u["monthlycard3_end_time"], str(now + 30 * 86400),
           "card3 到期 now+30天")
        eq(u["last_monthlycard3_recover_time"], str(day0),
           "card3 当日 recover 推进")
        eq(handlers._auto_mission_max_number(), 5,
           "购买 card3 后立即允许 5 批自律")

    # 复核：TZ=UTC 宿主子进程跨北京午夜（12/31 23:59:59 → 1/1 00:00 →
    # 1/1 00:30）实调 settle_monthly_cards_now，日界推进必须是字面量
    # 1798646400 → 1798732800，而非 UTC/宿主本地日界。
    import json as _json
    import tempfile
    from pathlib import Path as _Path
    mc_init = mk(monthlycard1_end_time=str(1798734600 + 10 * 86400))
    with tempfile.TemporaryDirectory(prefix="gf_mctz_") as _td:
        _mc_l1 = _Path(_td) / "l1.json"
        _mc_l1.write_text(
            _json.dumps(mc_init, ensure_ascii=False), encoding="utf-8")
        cp = active_scope().python("monthcard", l1=_mc_l1,
                                   env=dict(os.environ, TZ="UTC"),
                                   capture_output=True, text=True,
                                   encoding="utf-8", timeout=120)
    if cp.returncode != 0:
        raise AssertionError(
            "TZ=UTC 子进程月卡日界失败 rc=%s out=%r err=%r"
            % (cp.returncode, cp.stdout[-400:], cp.stderr[-800:]))
    _mc_line = next((ln for ln in cp.stdout.splitlines()
                     if ln.startswith("MCTZ:")), None)
    if _mc_line is None:
        raise AssertionError("TZ=UTC 子进程未输出 MCTZ：%r"
                             % (cp.stdout[-400:],))
    mctz = _json.loads(_mc_line[len("MCTZ:"):])
    eq(mctz.get("r1"), 1,
       "TZ=UTC 北京 12/31 23:59:59 首次应结算 1 张月卡")
    eq(mctz.get("gem1"), "30", "TZ=UTC 12/31 结算发 30 钻")
    eq(mctz.get("rec1"), "1798646400",
       "TZ=UTC 12/31 recover 必须推进到字面量 1798646400")
    eq(mctz.get("r2"), 0, "TZ=UTC 同一天第二次结算返回 0")
    eq(mctz.get("r3"), 1,
       "TZ=UTC 跨北京午夜到 1/1 00:00 必须再结算一次")
    eq(mctz.get("gem3"), "60", "TZ=UTC 跨午夜后累计 60 钻")
    eq(mctz.get("rec3"), "1798732800",
       "TZ=UTC 1/1 recover 必须推进到字面量 1798732800")
    eq(mctz.get("r4"), 0, "TZ=UTC 1/1 同日再调返回 0")
    eq(mctz.get("r5"), 0, "TZ=UTC 北京 1/1 00:30 同日返回 0")

    # 复核（2026-12-22）：user_info 坏容器（None/str/int/bool/float/list）时
    # 月卡结算/Mall quickBuy/gemTo* 均不得 AttributeError → 500；按空处理并留痕。
    for _bad_ui in (None, "x", 5, True, 3.5, [1]):
        d_badmc = {"user_info": _bad_ui, "explore_info": {},
                   "user_record": {}, "item_with_user_info": [],
                   "gun_with_user_info": []}
        with _TempL1(d_badmc) as t:
            eq(handlers.settle_monthly_cards_now(), 0,
               "user_info=%r 月卡结算按空处理返回 0" % (_bad_ui,))
            log_bad = t.path.parent / "l1.changes.log"
            if (not log_bad.exists()
                    or "user_info" not in log_bad.read_text(encoding="utf-8")):
                raise AssertionError(
                    "user_info=%r 月卡结算坏档未留痕：%r"
                    % (_bad_ui, log_bad.read_text(encoding="utf-8")
                       if log_bad.exists() else None))
            r_qb = handlers.mall_quick_buy_resource(
                "42", {"resource": {"mp": 10}})
            if not (isinstance(r_qb, dict) and "__raw_text__" in r_qb):
                raise AssertionError(
                    "user_info=%r quickBuy 应回明文错误而非 500：%r"
                    % (_bad_ui, r_qb))
            eq(handlers.mall_gem_to_giftbag(
                "42", {"mall_id": "98007", "num": 1}), {"status": 0},
               "user_info=%r gemToGiftbag 余额按 0 拒绝" % (_bad_ui,))
            eq(handlers.mall_gem_to_item(
                "42", {"mall_id": "98007", "num": 1}), {"status": 0},
               "user_info=%r gemToItem 余额按 0 拒绝" % (_bad_ui,))
            eq(handlers.mall_gem_to_resource(
                "42", {"mall_id": "1", "num": 1}), {"status": 0},
               "user_info=%r gemToResource 余额按 0 拒绝" % (_bad_ui,))
            r_max = handlers.mall_gem_to_max("42", {"type": 4, "num": 1})
            if not isinstance(r_max, dict) or r_max.get("status") != 0:
                raise AssertionError(
                    "user_info=%r gemToMax 应按 0 余额拒绝：%r"
                    % (_bad_ui, r_max))

    # 首页/静态表入口：user_info 坏容器同样不得 500（首页会归一落盘）。
    for _bad_ui in ("x", None):
        d_h = {"user_info": _bad_ui,
               "explore_info": {"mp": "0", "ammo": "0", "mre": "0",
                                "part": "0"},
               "user_record": {}, "item_with_user_info": [],
               "gun_with_user_info": [], "battlepass_with_user": [],
               "battlepass_pt_item": {}, "battlepass_pt_base": {},
               "mission_with_user_info": [], "user_friend_info": {},
               "main_quest_mailed": {}}
        with _TempL1(d_h) as t:
            resp_st = handlers.mall_static_tables("42", {})
            if not isinstance(resp_st, dict) or "mall_list" not in resp_st:
                raise AssertionError(
                    "user_info=%r Mall/staticTables 不得 500：%r"
                    % (_bad_ui, type(resp_st)))
        with _TempHomeEnv(d_h) as t:
            resp_h = handlers.home("42", {})
            eq(isinstance(resp_h, dict), True,
               "user_info=%r Index/home 不得 500" % (_bad_ui,))
            eq(isinstance(t.read().get("user_info"), dict), True,
               "user_info=%r Index/home 应归一为 dict 落盘" % (_bad_ui,))

    # 复核（2026-12-22）：月卡 card2 日结走 add_wallet；explore_info 为
    # 真值非 dict（'x'/5/[1]/True/3.5）或 None 时不得 AttributeError → 500，
    # 归一为 {} 后照常发 500/500/500/300 并写回，且留痕。
    for _bad_ex in (None, "x", 5, [1], True, 3.5):
        d_mcex = {
            "user_info": {"id": "42", "gem": "0", "mp": "0", "ammo": "0",
                          "mre": "0", "part": "0",
                          "monthlycard2_end_time": str(now + 86400),
                          "last_monthlycard2_recover_time": "0"},
            "explore_info": _bad_ex,
            "item_with_user_info": [], "gun_with_user_info": [],
        }
        with _TempL1(d_mcex) as t, \
                patch.object(state, "now", return_value=now):
            eq(handlers.settle_monthly_cards_now(), 1,
               "explore_info=%r 时 card2 到期应结算 1 张" % (_bad_ex,))
            f_ex = t.read()
            eq(isinstance(f_ex.get("explore_info"), dict), True,
               "explore_info=%r 月卡结算后应归一为 dict：%r"
               % (_bad_ex, f_ex.get("explore_info")))
            for _k in ("mp", "ammo", "mre"):
                eq(f_ex["explore_info"][_k], "500",
                   "explore_info=%r 月卡 card2 日结 %s=500" % (_bad_ex, _k))
            eq(f_ex["explore_info"]["part"], "300",
               "explore_info=%r 月卡 card2 日结 part=300" % (_bad_ex,))
            _mc_ex_log = t.path.parent / "l1.changes.log"
            if (not _mc_ex_log.exists()
                    or "explore_info" not in _mc_ex_log.read_text(
                        encoding="utf-8")):
                raise AssertionError(
                    "explore_info=%r 月卡坏档归一未留痕：%r"
                    % (_bad_ex, _mc_ex_log.read_text(encoding="utf-8")
                       if _mc_ex_log.exists() else None))

    # 复核（2026-12-24）：月卡到期时间/回执字段为 Infinity/NaN 时不得抛
    # OverflowError → 500；_mc_int 回 0 按过期/未结算处理。
    from handlers_impl import shop as _shop_mod
    eq(_shop_mod._mc_int({"x": float("inf")}, "x"), 0,
       "_mc_int Infinity → 0")
    eq(_shop_mod._mc_int({"x": float("-inf")}, "x"), 0,
       "_mc_int -Infinity → 0")
    eq(_shop_mod._mc_int({"x": float("nan")}, "x"), 0,
       "_mc_int NaN → 0")
    d_mc_inf = {
        "user_info": {"id": "42", "gem": "0", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0",
                      "monthlycard1_end_time": float("inf"),
                      "monthlycard2_end_time": float("inf"),
                      "monthlycard3_end_time": float("inf"),
                      "last_monthlycard1_recover_time": float("inf"),
                      "last_monthlycard2_recover_time": float("inf"),
                      "last_monthlycard3_recover_time": float("inf")},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "item_with_user_info": [], "gun_with_user_info": [],
    }
    with patch.object(state, "now", return_value=now):
        eq(_shop_mod._monthly_cards_due(d_mc_inf, now), False,
           "月卡 end_time=Infinity 不比 now 大，不得视为到期")
        eq(_shop_mod.settle_monthly_cards_now(), 0,
           "Infinity end_time 时登录结算返回 0 不抛 OverflowError")
        eq(handlers._auto_mission_max_number(d_mc_inf), 3,
           "monthlycard3_end_time=Infinity 自律上限安全回 3（非 5）")


def t_v023_monthcard_single_unit_boundary():
    """月卡商品 num>1 边界：强制按 1 份计价/发放。

    月卡列没有批量时长语义，旧实现按 gemprice×num 扣钻却只顺延一次 30 天
    并只结算一次当日权益。gemToGiftbag / gemToItem 对 98007/98008/98009
    的 num=2 均应按 1 份扣价、顺延 30 天、当日权益只发一份。
    """
    import state
    from handlers_impl import common

    day0 = common._bj_day_start(1797000000)
    now = day0 + 12 * 3600
    base_ui = {"id": "42", "gem": "100", "mp": "0", "ammo": "0", "mre": "0",
               "part": "0", "monthlycard1_end_time": "0",
               "monthlycard2_end_time": "0", "monthlycard3_end_time": "0",
               "last_monthlycard1_recover_time": "0",
               "last_monthlycard2_recover_time": "0",
               "last_monthlycard3_recover_time": "0"}

    def fresh():
        import copy
        u = copy.deepcopy(base_ui)
        return {"user_info": u,
                "explore_info": {"mp": "0", "ammo": "0", "mre": "0",
                                 "part": "0"},
                "item_with_user_info": [], "gun_with_user_info": [],
                "auto_mission_act_info": [], "quest_progress": {}}

    with patch.object(state, "now", return_value=now):
        # gemToGiftbag card1 num=2：扣 1 钻 + 当日 30 钻，end_time 仅 +30 天
        with _TempL1(fresh()) as t:
            r = handlers.mall_gem_to_giftbag(
                "42", {"mall_id": 98007, "num": 2})
            eq(r.get("status"), 1, "月卡 card1 num=2 应成功成交：%r" % (r,))
            p = (r.get("prize") or [{}])[0]
            eq(p.get("gem"), 30, "card1 num=2 当日权益只发一份 30 钻")
            f = t.read()
            u = f["user_info"]
            eq(u["gem"], "129", "card1 num=2 只按 1 份扣价：100-1+30=129")
            eq(u["monthlycard1_end_time"], str(now + 30 * 86400),
               "card1 num=2 只顺延 30 天（不是 60 天）")
            eq(u["last_monthlycard1_recover_time"], str(day0),
               "card1 num=2 当日 recover 推进一次")

        # gemToGiftbag card2 num=2：只扣 1 钻、当日 500/500/500/300 一份
        with _TempL1(fresh()) as t:
            r = handlers.mall_gem_to_giftbag(
                "42", {"mall_id": 98008, "num": 2})
            eq(r.get("status"), 1, "月卡 card2 num=2 应成功成交：%r" % (r,))
            p = (r.get("prize") or [{}])[0]
            eq(p.get("mp"), 500, "card2 num=2 当日 mp 只发一份 500")
            f = t.read()
            u = f["user_info"]
            eq(u["gem"], "99", "card2 num=2 只按 1 份扣价：100-1")
            eq(u["mp"], "500", "card2 num=2 实际入账 mp=500（非 1000）")
            eq(u["monthlycard2_end_time"], str(now + 30 * 86400),
               "card2 num=2 只顺延 30 天")

        # gemToGiftbag card3 num=2：只扣 1 钻、只顺延 30 天
        with _TempL1(fresh()) as t:
            r = handlers.mall_gem_to_giftbag(
                "42", {"mall_id": 98009, "num": 2})
            eq(r.get("status"), 1, "月卡 card3 num=2 应成功成交：%r" % (r,))
            f = t.read()
            u = f["user_info"]
            eq(u["gem"], "99", "card3 num=2 只按 1 份扣价：100-1")
            eq(u["monthlycard3_end_time"], str(now + 30 * 86400),
               "card3 num=2 只顺延 30 天")
            eq(handlers._auto_mission_max_number(), 5,
               "card3 num=2 购买后自律上限仍立即为 5")

        # gemToItem 同样把月卡 num=2 归一为 1
        with _TempL1(fresh()) as t:
            r = handlers.mall_gem_to_item(
                "42", {"mall_id": 98009, "num": 2})
            eq(r.get("status"), 1, "gemToItem card3 num=2 应成功：%r" % (r,))
            f = t.read()
            u = f["user_info"]
            eq(u["gem"], "99", "gemToItem card3 num=2 只按 1 份扣价")
            eq(u["monthlycard3_end_time"], str(now + 30 * 86400),
               "gemToItem card3 num=2 只顺延 30 天")


def t_v023_battlepass_pt_and_prize_full_and_unlock_boxes():
    """前线协议：pt 单一真源=item 10606（battlepass_pt_item={} 也不误判，
    登录 sync 对齐）；_grant_prize 用全列包不丢 coins/gift（7 列缺行回退保留
    num 乘法）；45 期 type=99 扣 30 钻发 140089+140090 并回 unlock_items；
    getAllBonus 的 free_bonus/paid_bonus 值是 Package(dict) 而非 1，含实际
    gift/coins；重复领取幂等。"""
    import copy
    import json
    import state
    from handlers_impl import common, shop

    bp_now = handlers._bp_epoch("2026-12-01 12:00:00")
    d = {
        "user_info": {"id": "42", "gem": "1000", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0", "core": "0", "coin1": "0",
                      "coin2": "0", "coin3": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "battlepass_pt_item": {},
        "battlepass_pt_base": {"45": "0"},
        "battlepass_with_user": [
            {"id": "5000002", "user_id": "42", "battlepass_id": "45",
             "free_bonus": "", "paid_bonus": "0", "extra_bonus": "0",
             "is_expired": "0", "start_time": "0"}],
        "item_with_user_info": [
            {"id": "16000112", "item_id": "10606", "number": "1760",
             "last_recover_time": "0"}],
        "gift_with_user_info": [], "gun_with_user_info": [],
        "equip_with_user_info": {}, "furniture_with_user_info": [],
        "furniture_id_seq": 0, "commander_uniform_info": [],
        "skin_with_user_info": {}, "vehicle_component_with_user_info": [],
    }
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), _TempL1(d) as t:
        eq(handlers._bp_current_id(), "45", "GF_BP_NOW 应命中 45 期")
        for func in (shop.battlepass_get_bonus, shop.battlepass_all_bonus):
            with patch.object(state, 'mutate', side_effect=AssertionError('坏请求写盘')):
                for bad in (None, [], 'bad', *({key: x} for key in ('type', 'param', 'battlepass_id')
                                               for x in (True, 1.1, float('inf'), float('nan'), {}))):
                    eq(func('42', bad), {'status': 0}, '拒绝非法协议参数')
        for kind in (1, 2, 99):
            stale = t.read()
            stale['battlepass_with_user'][0]['extra_bonus'] = str(int(kind == 2))
            def swap_period(fn, note):
                late = t.read()
                late['battlepass_with_user'][0].update(stale['battlepass_with_user'][0], is_expired='1')
                before = json.dumps(late, sort_keys=True)
                result = fn(late)
                eq(json.dumps(late, sort_keys=True), before, '锁内过期不改档')
                return result
            with patch.object(state, 'load', return_value=stale), patch.object(state, 'mutate', side_effect=swap_period) as mutate:
                eq(shop.battlepass_get_bonus('42', {'battlepass_id': 45, 'type': kind, 'param': 1}), {'status': 0}, '锁内过期拒绝')
                mutate.assert_called_once()
        # battlepass_pt_item {} 但 item 10606=1760 → 按 item 算等级 45
        eq(shop._bp_level(t.read()), 45,
           "battlepass_pt_item={} 时等级必须按 item 10606 算（45）")

        # 登录同步：battlepass_pt_item["10606"] = item 10606 总量（幂等）
        eq(handlers.settle_battlepass_pt_now(), 1, "登录同步应写一次")
        eq(t.read()["battlepass_pt_item"].get("10606"), "1760",
           "同步后 battlepass_pt_item[10606]=1760")
        eq(handlers.settle_battlepass_pt_now(), 0, "再次同步幂等返回 0")

        idx = handlers.battlepass_index("42", {})
        eq(idx["battlepass_pt_item"].get("10606"), "1760",
           "Battlepass/index 下发的 10606 = 当期 pt（1760）")
        eq(shop._bp_level(t.read()), 45, "index 后等级仍 45")

        # type=1 单级领取：成功返回数组；gift 真实入账；重复不带等级键
        r1 = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 1, "param": 1})
        eq(r1, {"bonus": {"1": ["1:110001"]}}, "type=1 领取响应数组")
        f = t.read()
        gift = next((g for g in f["gift_with_user_info"]
                     if str(g.get("item_id")) == "200001"), None)
        if gift is None:
            raise AssertionError("110001 gift 200001-40 未入账")
        eq(int(gift["number"]), 40, "gift 200001 ×40")
        row45 = next(r for r in f["battlepass_with_user"]
                     if str(r.get("battlepass_id")) == "45")
        if "1" not in str(row45.get("free_bonus") or "").split(","):
            raise AssertionError("free_bonus 未写回 1：%r" % (row45,))
        r1b = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 1, "param": 1})
        eq(r1b, {"bonus": {}}, "重复领取不带等级键（幂等）")
        f = t.read()
        gift = next(g for g in f["gift_with_user_info"]
                    if str(g.get("item_id")) == "200001")
        eq(int(gift["number"]), 40, "重复领取不重复发 gift")
        _bp_log = t.path.parent / "l1.changes.log"
        _bp_before_lines = (_bp_log.read_text(encoding="utf-8").splitlines()
                            if _bp_log.exists() else [])
        r2_locked = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 2, "param": 1})
        eq(r2_locked, {"bonus": {}},
           "未解锁付费轨 type=2 不带等级键")
        _bp_after_lines = (_bp_log.read_text(encoding="utf-8").splitlines()
                           if _bp_log.exists() else [])
        eq(_bp_after_lines, _bp_before_lines,
           "未解锁付费轨 type=2 前置拒绝不得写 l1.changes.log 副作用")
        eq(int(next(g for g in t.read()["gift_with_user_info"]
                    if str(g.get("item_id")) == "200001")["number"]), 40,
           "未解锁付费轨不得发奖")

        # _grant_prize 全列：120006 (mp 6000 + coins 2-180) / 110001 gift
        dd = copy.deepcopy(d)
        got = handlers._grant_prize(dd, 120006)
        eq(got, [{"package": "120006"}], "_grant_prize 返回 package 清单")
        eq(int(dd["user_info"]["mp"]), 6000, "120006 全列资源 mp=6000")
        eq(int(dd["explore_info"]["mp"]), 6000, "add_wallet 同步 explore_info")
        eq(int(dd["user_info"]["coin2"]), 180,
           "120006 coins 2-180 不再被 7 列非空路径丢弃")
        dd1 = copy.deepcopy(d)
        got1 = handlers._grant_prize(dd1, 110001)
        eq(got1, [{"package": "110001"}], "110001 全列发奖")
        g1 = next((g for g in dd1["gift_with_user_info"]
                   if str(g.get("item_id")) == "200001"), None)
        if g1 is None:
            raise AssertionError("110001 的 gift 200001-40 未入账")
        eq(int(g1["number"]), 40, "110001 gift ×40")

        # prize_all 缺行回退 7 列：num 乘法语义保留
        with patch.object(common, "_prize_all_row", return_value=None):
            df = copy.deepcopy(d)
            gotf = handlers._grant_prize(df, 120006, 2)
            eq(gotf, [{"package": "120006"}], "7列回退仍返回 package")
            eq(int(df["user_info"]["mp"]), 12000, "7列回退 mp×2=12000")
            eq(int(df["explore_info"]["mp"]), 12000,
               "7列回退 explore_info mp×2")
            dfi = copy.deepcopy(d)
            gotfi = handlers._grant_prize(dfi, 110014, 2)
            eq(gotfi, [{"package": "110014"}], "7列回退道具奖")
            eq(common._item_num(dfi, 601), 4,
               "7列回退道具 601-2 ×2 份 = 4")

        # type=99：45 期解锁道具 = 当期 boxes（140089/140090），扣 30 钻
        r99 = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 99, "param": 0})
        eq(r99.get("bonus"), {}, "type=99 保留 bonus 字典")
        eq(r99.get("unlock_items"), [140089, 140090],
           "type=99 顶层 unlock_items=当期 boxes 整数列表")
        eq(r99.get("battlepass_id"), 45, "type=99 带 battlepass_id")
        f = t.read()
        eq(f["user_info"]["gem"], "970", "type=99 扣 30 钻")
        eq(common._item_num(f, 140089), 1, "发 140089 ×1")
        eq(common._item_num(f, 140090), 1, "发 140090 ×1")
        eq(common._item_num(f, 140085), 0, "不得再写死发 140085")
        row45 = next(r for r in f["battlepass_with_user"]
                     if str(r.get("battlepass_id")) == "45")
        eq(row45.get("extra_bonus"), "1", "extra_bonus 置 1")
        # 重复购买幂等：不再扣钻/不再发道具；响应仍带 unlock_items
        r99b = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 99, "param": 0})
        eq(r99b.get("unlock_items"), [140089, 140090],
           "重复 type=99 仍回 unlock_items")
        f = t.read()
        eq(f["user_info"]["gem"], "970", "重复购买不重复扣钻")
        eq(common._item_num(f, 140089), 1, "重复购买不重复发 140089")
        eq(common._item_num(f, 140090), 1, "重复购买不重复发 140090")

        # type=2 解锁后的成功数组：已解锁付费轨单级领取返回 ["1:120001"]，
        # 实际只发一次 gift 200001-180 / coins 1-100；重复不带等级键。
        r2_unlocked = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 2, "param": 1})
        eq(r2_unlocked, {"bonus": {"1": ["1:120001"]}},
           "已解锁付费轨 type=2 成功返回数组")
        f = t.read()
        gift_u = next(g for g in f["gift_with_user_info"]
                      if str(g.get("item_id")) == "200001")
        eq(int(gift_u["number"]), 220,
           "付费 1 级 gift 200001 ×180 只发一次（免费 40+付费 180=220）")
        eq(int(f["user_info"]["coin1"]), 100,
           "付费 1 级 coins 1-100 只发一次")
        r2_unlocked2 = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 2, "param": 1})
        eq(r2_unlocked2, {"bonus": {}},
           "已解锁付费轨重复领取不带等级键（幂等）")
        f = t.read()
        eq(int(next(g for g in f["gift_with_user_info"]
                    if str(g.get("item_id")) == "200001")["number"]), 220,
           "type=2 重复领取不重复发 gift")
        eq(int(f["user_info"]["coin1"]), 100,
           "type=2 重复领取不重复发 coin1")

        # getAllBonus：free_bonus/paid_bonus 值是 Package(dict)，含实际字段
        allr = handlers.battlepass_all_bonus("42", {"battlepass_id": 45})
        fb = allr.get("free_bonus")
        pb = allr.get("paid_bonus")
        for label, m in (("free_bonus", fb), ("paid_bonus", pb)):
            if not isinstance(m, dict) or not m:
                raise AssertionError("%s 必须是非空字典：%r" % (label, m))
            for lv, val in m.items():
                if not str(lv).isdigit():
                    raise AssertionError("%s 键应为等级字符串：%r"
                                         % (label, lv))
                if not isinstance(val, dict):
                    raise AssertionError("%s[%s] 值必须是 Package(dict)，"
                                         "不能是 int/字符串：%r"
                                         % (label, lv, val))
        eq(allr.get("extra_bonus"), {}, "extra_bonus 保持 {}")
        eq("1" in fb, False, "已单领的免费 1 级不回为本次奖包")
        eq("1" in pb, False, "已单领的付费 1 级不回为本次奖包")
        eq(pb["6"].get("mp"), 6000, "paid 6 级 mp=6000")
        eq(pb["6"].get("coins"), "2-180", "paid 6 级 coins=2-180")
        if not str(pb.get("25", {}).get("item_ids") or "").strip():
            raise AssertionError("paid 25 级 Package item_ids 为空：%r"
                                 % (pb.get("25"),))
        f = t.read()
        u = f["user_info"]
        eq(int(u["gem"]), 1650, "1000 - 30 + 付费轨 gem 680 = 1650")
        eq(int(u["mp"]), 19999, "四资源 mp 免费4000+付费15999")
        eq(int(u["ammo"]), 19999, "四资源 ammo=19999")
        eq(int(u["mre"]), 19999, "四资源 mre=19999")
        eq(int(u["part"]), 19999, "四资源 part=19999")
        eq(int(u["coin1"]), 600, "paid coins 1 合计 600")
        eq(int(u["coin2"]), 1020, "paid coins 2 合计 1020（含 120006）")
        eq(int(u["coin3"]), 500, "paid coins 3 合计 500")
        giftrow = next(g for g in f["gift_with_user_info"]
                       if str(g.get("item_id")) == "200001")
        eq(int(giftrow["number"]), 1080, "gift 200001 免费240+付费840=1080")
        eq(common._item_num(f, 601), 24,
           "item 601 免费6+付费18=24（全列包 item_ids 入账）")
        row45 = next(r for r in f["battlepass_with_user"]
                     if str(r.get("battlepass_id")) == "45")
        if not str(row45.get("paid_bonus") or "").strip():
            raise AssertionError("paid_bonus 未写回：%r" % (row45,))

        # GetPackage 会处理响应里每个键；重复领取不发奖，也不能回放旧奖包。
        allr2 = handlers.battlepass_all_bonus("42", {"battlepass_id": 45})
        eq(allr2, {"battlepass_id": 45, "free_bonus": {}, "paid_bonus": {},
                   "extra_bonus": {}}, "重复领取不带历史等级键")
        f2 = t.read()
        eq(f2, f, "重复 getAllBonus 不改变落盘账目")
        eq(int(f2["user_info"]["gem"]), 1650, "重复 getAllBonus 不重复发 gem")
        eq(int(f2["user_info"]["coin2"]), 1020, "重复 getAllBonus 不重复 coins")
        gift2 = next(g for g in f2["gift_with_user_info"]
                     if str(g.get("item_id")) == "200001")
        eq(int(gift2["number"]), 1080, "重复 getAllBonus 不重复发 gift")
        eq(common._item_num(f2, 10606), 1760,
           "领奖不改 item 10606（奖励里无 10606）")
        eq(str((f2.get("battlepass_pt_item") or {}).get("10606")),
           str(common._item_num(f2, 10606)),
           "同步后 battlepass_pt_item[10606] 与 item 10606 一致")

    # 复核：type=99 钻石不足前置拒绝（status 0，不改档、不写 changes.log）
    d_ins = copy.deepcopy(d)
    d_ins["user_info"]["gem"] = "10"
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_ins) as t_ins:
        before_ins = t_ins.read()
        r_ins = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 99, "param": 0})
        eq(r_ins, {"status": 0}, "type=99 钻石不足应回 {'status':0}")
        eq(t_ins.read(), before_ins, "type=99 钻石不足不得改 L1")
        _ins_log = t_ins.path.parent / "l1.changes.log"
        eq(_ins_log.exists(), False,
           "type=99 钻石不足前置拒绝不得写 l1.changes.log 副作用")

    # 复核（2026-12-22）：当期行 is_expired='1' 时 getAllBonus / getBonus
    # 所有类型一律拒绝（status 0），不改档、不写 changes.log。
    d_exp = copy.deepcopy(d)
    for r in d_exp["battlepass_with_user"]:
        if str(r.get("battlepass_id")) == "45":
            r["is_expired"] = "1"
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_exp) as t_exp:
        before_exp = t_exp.read()
        eq(handlers.battlepass_all_bonus("42", {"battlepass_id": 45}),
           {"status": 0}, "过期当期行 getAllBonus 拒绝")
        for btype, param in ((1, 1), (2, 1), (99, 0)):
            eq(handlers.battlepass_get_bonus(
                "42", {"battlepass_id": 45, "type": btype, "param": param}),
               {"status": 0}, "过期当期行 getBonus type=%d 拒绝" % btype)
        eq(t_exp.read(), before_exp, "过期期号拒绝不得改 L1")
        eq((t_exp.path.parent / "l1.changes.log").exists(), False,
           "过期期号前缀拒绝不得写 changes.log 副作用")

    # 复核 2026-12-25：协议旧档迁移（HEAD 只写 extra_bonus=1 + 140085）。
    # 当期已解锁行由登录/重复购买共用锁内修复，仅补缺失 boxes，不扣钻、
    # 不重复发；未解锁旧标记（140085）不得跨期解锁，低钻不得修复。
    def _bp_old_case(extra_bonus, items, gem="1000"):
        db = copy.deepcopy(d)
        db["user_info"]["gem"] = gem
        db["battlepass_pt_item"] = {"10606": "0"}
        db["battlepass_with_user"] = [{
            "id": "5000045", "user_id": "42", "battlepass_id": "45",
            "free_bonus": "", "paid_bonus": "0",
            "extra_bonus": str(extra_bonus), "is_expired": "0",
            "start_time": "1795382400"}]
        db["battlepass_pt_base"] = {"45": "0"}
        db["item_with_user_info"] = [dict(x, id=str(700 + n))
                                     for n, x in enumerate(items)]
        return db

    # a) 仅旧标记 + 旧 45 期 boxes 全缺：登录结算补 [140089,140090]，不扣钻。
    d_old = _bp_old_case("1", [
        {"item_id": "140085", "number": "1", "last_recover_time": "0"}])
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_old) as t_oldbp:
        eq(handlers.settle_battlepass_pt_now(), 1,
           "旧档已解锁缺 boxes 登录结算应首次修复")
        f_old = t_oldbp.read()
        eq(common._item_num(f_old, 140085), 1, "旧 140085 原样保留")
        eq(common._item_num(f_old, 140089), 1, "旧档补发 140089 ×1")
        eq(common._item_num(f_old, 140090), 1, "旧档补发 140090 ×1")
        eq(f_old["user_info"]["gem"], "1000", "旧档补发不得扣钻")
        eq(next(r for r in f_old["battlepass_with_user"]
                if str(r.get("battlepass_id")) == "45")
           .get("extra_bonus"), "1", "旧档 extra_bonus 保持 1")
        eq(handlers.settle_battlepass_pt_now(), 0,
           "旧档补发后重复登录幂等返回 0（不再改档/重发）")
        # 登录源码须在 settle_battlepass_pt_now 路径内，非仅首页。
        # 重复购买 type=99 只回 unlock_items，不再扣钻/重复发/写盘。
        before_rep_log = (t_oldbp.path.parent / "l1.changes.log").read_text(
            encoding="utf-8")
        r_old_buy = handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 99, "param": 0})
        eq(r_old_buy, {"bonus": {}, "unlock_items": [140089, 140090],
                       "battlepass_id": 45},
           "旧档已解锁重复购买返回 unlock_items")
        after_rep_log = (t_oldbp.path.parent / "l1.changes.log").read_text(
            encoding="utf-8")
        eq(after_rep_log, before_rep_log,
           "修复完成的重复购买不再触发写盘")
        eq(common._item_num(t_oldbp.read(), 140089), 1,
           "重复购买不重复发 140089")
        eq(common._item_num(t_oldbp.read(), 140090), 1,
           "重复购买不重复发 140090")
        eq(t_oldbp.read()["user_info"]["gem"], "1000",
           "重复购买不得扣钻")

    # b) 部分缺失：已有 140089，只补 140090；低钻也能补（不扣钻）。
    d_part = _bp_old_case("1", [
        {"item_id": "140085", "number": "1", "last_recover_time": "0"},
        {"item_id": "140089", "number": "2", "last_recover_time": "0"}],
        gem="0")
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_part) as t_part:
        eq(handlers.settle_battlepass_pt_now(), 1,
           "部分缺失（含低钻）登录修复应只补缺项")
        f_part = t_part.read()
        eq(common._item_num(f_part, 140089), 2,
           "已有 140089 不得加成 3")
        eq(common._item_num(f_part, 140090), 1,
           "缺的 140090 补 1")
        eq(f_part["user_info"]["gem"], "0", "低钻旧档补发不得扣钻")
        eq(handlers.settle_battlepass_pt_now(), 0, "部分缺失修复后幂等")

    # c) 未解锁但持有旧 140085（或 extra_bonus=0）不得解锁/补发；低钻购买拒绝。
    for marker in ("1", "0"):
        d_un = _bp_old_case(marker, [
            {"item_id": "140085", "number": "1", "last_recover_time": "0"}],
            gem="10")
        if marker == "1":
            d_un["battlepass_with_user"][0]["extra_bonus"] = "0"
        with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
                _TempL1(d_un) as t_un:
            before_un = t_un.read()
            eq(handlers.settle_battlepass_pt_now(), 0,
               "未解锁旧 140085 登录结算不得凭空补 boxes")
            eq(t_un.read(), before_un, "未解锁登录结算不得改档")
            eq(handlers.battlepass_get_bonus(
                "42", {"battlepass_id": 45, "type": 99, "param": 0}),
               {"status": 0}, "未解锁且低钻 type=99 应拒绝")
            eq(t_un.read(), before_un,
               "未解锁低钻拒绝不得扣钻/发旧 boxes")
            eq(common._item_num(t_un.read(), 140089), 0,
               "未解锁低钻不得凭 140085 发 140089")
            eq(common._item_num(t_un.read(), 140090), 0,
               "未解锁低钻不得凭 140085 发 140090")

    # d) 已过期行（尽管 extra_bonus=1）不得修复/补发。
    d_ex = _bp_old_case("1", [
        {"item_id": "140085", "number": "1", "last_recover_time": "0"}])
    d_ex["battlepass_with_user"][0]["is_expired"] = "1"
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_ex) as t_ex:
        before_ex = t_ex.read()
        eq(handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 99, "param": 0}),
           {"status": 0}, "已过期行 type=99 拒绝")
        eq(t_ex.read(), before_ex, "过期旧档不得补发/扣钻")
        eq(common._item_num(t_ex.read(), 140089), 0,
           "过期旧档不发 140089")

    # e) 并发：锁外看到未解锁，锁内另一请求已写 extra_bonus=1 + boxes + 扣钻；
    # 本请求进入锁后不得再扣钻/重复发，响应仍带 unlock_items。
    d_race = _bp_old_case("0", [], gem="1000")
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_race) as t_race:
        real_mutate = state.mutate
        state_calls = {"load": 0}

        def race_load():
            state_calls["load"] += 1
            if state_calls["load"] == 1:
                return copy.deepcopy(d_race)  # 锁外看到的旧盘面：未解锁
            return json.loads(t_race.path.read_text(encoding="utf-8"))

        def race_mutate(fn, note=""):
            # 在进入真实锁前，另一个并发请求先完成解锁落盘。
            cur = json.loads(t_race.path.read_text(encoding="utf-8"))
            cur["user_info"]["gem"] = "970"
            cur["battlepass_with_user"][0]["extra_bonus"] = "1"
            cur["item_with_user_info"].extend([
                {"id": "801", "item_id": "140089", "number": "1",
                 "last_recover_time": "0"},
                {"id": "802", "item_id": "140090", "number": "1",
                 "last_recover_time": "0"}])
            t_race.path.write_text(json.dumps(cur, ensure_ascii=False),
                                   encoding="utf-8")
            return real_mutate(fn, note)

        with patch.object(state, "load", side_effect=race_load), \
                patch.object(state, "mutate", side_effect=race_mutate) as mm:
            r_race = handlers.battlepass_get_bonus(
                "42", {"battlepass_id": 45, "type": 99, "param": 0})
        eq(mm.call_count, 1, "并发重试只进入一次事务（已解锁不再预检拒绝）")
        eq(r_race.get("unlock_items"), [140089, 140090],
           "并发重试仍返回 unlock_items")
        f_race = t_race.read()
        eq(common._item_num(f_race, 140089), 1,
           "并发重试不重复累加 140089")
        eq(common._item_num(f_race, 140090), 1,
           "并发重试不重复累加 140090")
        eq(f_race["user_info"]["gem"], "970",
           "并发已解锁不重复扣 30 钻")
        eq(f_race["battlepass_with_user"][0]["extra_bonus"], "1",
           "并发后 extra_bonus 保持 1")

    # 复核（2026-12-22 前瞻闭合）：5187 奖包含 furniture/equip_ids 时，
    # getAllBonus 仅返回本次真实落账 Package（家具实际实例 id / equips 整行），
    # 持久化字段保留但不向客户端暴露，也不在重试时回放。
    d_fwd = copy.deepcopy(d)
    cfg_fwd = {"45": {"id": "45", "free": "1:122,2:124", "paid": "",
                      "boxes": "140089;140090",
                      "start": "2026-09-14 00:00:00",
                      "end": "2099-01-01 00:00:00"}}
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_fwd) as t_fwd, \
            patch.object(shop, "battlepass_rewards", return_value=cfg_fwd):
        r_f1 = handlers.battlepass_all_bonus("42", {"battlepass_id": 45})
        f_fwd = t_fwd.read()
        p1 = (r_f1.get("free_bonus") or {}).get("1") or {}
        fur = p1.get("furniture") or []
        if (len(fur) != 1 or fur[0].get("furniture_id") != 2002
                or int(fur[0].get("dorm_with_user_id") or 0) <= 0):
            raise AssertionError("含家具奖包等级回显实际实例 id：%r" % (p1,))
        fr_row = next(r for r in f_fwd["furniture_with_user_info"]
                      if str(r.get("furniture_id")) == "2002")
        eq(int(fur[0]["dorm_with_user_id"]), int(fr_row.get("id")),
           "回显 dorm_with_user_id = 实际家具行 id")
        p2 = (r_f1.get("free_bonus") or {}).get("2") or {}
        eq(p2.get("equip_ids"), [94], "含装备奖包 equip_ids=[94]")
        eqs_fwd = p2.get("equips") or []
        if len(eqs_fwd) != 1 or str(eqs_fwd[0].get("equip_id")) != "94":
            raise AssertionError("含装备奖包 equips 回显整行：%r" % (p2,))
        eq_rows = list((f_fwd.get("equip_with_user_info") or {}).values())
        eq(len(eq_rows), 1, "装备实际落库 1 行")
        eq(str(eqs_fwd[0].get("id")), str(eq_rows[0].get("id")),
           "回显 equips.id = 实际装备行 id")
        row_fwd = next(r for r in f_fwd["battlepass_with_user"]
                       if str(r.get("battlepass_id")) == "45")
        saved_fwd = json.loads(str(row_fwd.get("free_bonus_pkg") or "{}"))
        eq(int(((saved_fwd.get("1") or {}).get("furniture")
                or [{}])[0].get("dorm_with_user_id") or 0) > 0, True,
           "free_bonus_pkg 持久化家具实际实例 id")
        r_f2 = handlers.battlepass_all_bonus("42", {"battlepass_id": 45})
        eq(r_f2, {"battlepass_id": 45, "free_bonus": {}, "paid_bonus": {},
                  "extra_bonus": {}}, "再次 getAllBonus 不回放家具和装备奖包")
        eq(t_fwd.read(), f_fwd, "再次 getAllBonus 不重复建家具、装备或改账目")
        # Battlepass/index 和登录只下发已领等级字段，不下发内部 *_pkg。
        idx_fwd = handlers.battlepass_index("42", {})
        rows_idx = idx_fwd.get("battlepass_with_user") or []
        eq(len(rows_idx) >= 1, True, "Battlepass/index 返回历史行")
        for _row in rows_idx:
            if "free_bonus_pkg" in _row or "paid_bonus_pkg" in _row:
                raise AssertionError(
                    "Battlepass/index 不得下发内部 *_pkg 字段：%r" % (_row,))
        row45_idx = next(r for r in rows_idx
                         if str(r.get("battlepass_id")) == "45")
        disk45 = next(r for r in t_fwd.read()["battlepass_with_user"]
                      if str(r.get("battlepass_id")) == "45")
        for key in ("free_bonus", "paid_bonus"):
            eq(row45_idx[key], disk45[key], "Battlepass/index 已领等级与落盘一致")
        eq({lv: {k: v for k, v in pkg.items() if v}
            for lv, pkg in json.loads(disk45["free_bonus_pkg"]).items()},
           r_f1["free_bonus"], "落盘奖包的实际奖励与首次响应一致，不用于重复响应")
        # 登录原文 patch 也剔除 *_pkg（只在响应文本，不动落盘）
        raw_login = json.dumps(t_fwd.read(), ensure_ascii=False)
        patched_login = shop.patch_battlepass_pt_login_text(raw_login)
        pl_obj = json.loads(patched_login)
        for _row in pl_obj.get("battlepass_with_user") or []:
            if "free_bonus_pkg" in _row or "paid_bonus_pkg" in _row:
                raise AssertionError(
                    "登录原文 patch 不得下发 *_pkg 字段：%r" % (_row,))
        login45 = next(r for r in pl_obj["battlepass_with_user"]
                       if str(r.get("battlepass_id")) == "45")
        for key in ("free_bonus", "paid_bonus"):
            eq(login45[key], disk45[key], "登录已领等级与落盘一致")
        for key in ("furniture_with_user_info", "equip_with_user_info"):
            eq(pl_obj[key], f_fwd[key], "登录库存与首次落盘一致")
        eq(t_fwd.read(), f_fwd, "登录和 Index 不改落盘奖包与库存")

    # 复核（2026-12-22）：paid_bonus 新行模板是 '0'，但已领等级解析/写回
    # 必须过滤占位 0；领取后落盘串不得出现 0，否则 Battlepass/index 会
    # 携带虚假等级 0，响应键集也与落盘不一致。
    d_zero = copy.deepcopy(d)
    for _r in d_zero["battlepass_with_user"]:
        if str(_r.get("battlepass_id")) == "45":
            _r["extra_bonus"] = "1"
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_zero) as t_zero:
        eq(handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 2, "param": 1}),
           {"bonus": {"1": ["1:120001"]}},
           "0 占位行上 type=2 param=1 应正常领取")
        row_zero = next(r for r in t_zero.read()["battlepass_with_user"]
                        if str(r.get("battlepass_id")) == "45")
        eq(str(row_zero.get("paid_bonus")), "1",
           "付费 1 级领取后 paid_bonus 应为 '1'，不得保留占位 0")
        eq(handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 1, "param": 1}).get(
                "bonus"), {"1": ["1:110001"]}, "免费 1 级领取成功")
        row_zero = next(r for r in t_zero.read()["battlepass_with_user"]
                        if str(r.get("battlepass_id")) == "45")
        eq(str(row_zero.get("free_bonus")), "1",
           "免费 1 级领取后 free_bonus 应为 '1'")
        handlers.battlepass_all_bonus("42", {"battlepass_id": 45})
        row_zero = next(r for r in t_zero.read()["battlepass_with_user"]
                        if str(r.get("battlepass_id")) == "45")
        for _field in ("free_bonus", "paid_bonus"):
            _toks = [x.strip() for x in
                     str(row_zero.get(_field) or "").split(",") if x.strip()]
            if "0" in _toks:
                raise AssertionError(
                    "领取后 %s 落盘串不得含占位 0：%r"
                    % (_field, row_zero.get(_field)))

    # 老档没有 *_pkg 时也不重建已领 Package，尤其不能编造未落账的
    # coins/core/gem。已有领取标记仍通过登录和 Index 回读。
    d_hist = copy.deepcopy(d)
    for _r in d_hist["battlepass_with_user"]:
        if str(_r.get("battlepass_id")) == "45":
            _r["free_bonus"] = "1,2,3"
            _r["paid_bonus"] = "0"
            _r["extra_bonus"] = "0"
    cfg_hist = {"45": {"id": "45",
                       "free": "1:120006,2:120010,3:120205", "paid": "",
                       "boxes": "140089;140090",
                       "start": "2026-09-14 00:00:00",
                       "end": "2099-01-01 00:00:00"}}
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_hist) as t_hist, \
            patch.object(shop, "battlepass_rewards", return_value=cfg_hist):
        before_hist = t_hist.read()
        r_hist = handlers.battlepass_all_bonus(
            "42", {"battlepass_id": 45})
        after_hist = t_hist.read()
        eq(after_hist, before_hist,
           "历史已领等级不得改档/发奖")
        eq(r_hist, {"battlepass_id": 45, "free_bonus": {}, "paid_bonus": {},
                    "extra_bonus": {}},
           "120006/120010/120205 都不回放，不得编造历史资源、道具或 coins/core/gem")
        idx_hist = handlers.battlepass_index("42", {})
        login_hist = json.loads(shop.patch_battlepass_pt_login_text(json.dumps(after_hist)))
        for source, payload in (("Index", idx_hist), ("登录", login_hist)):
            row = next(r for r in payload["battlepass_with_user"]
                       if str(r.get("battlepass_id")) == "45")
            eq(row["free_bonus"], "1,2,3", source + " 保留历史已领标记")
        eq(t_hist.read(), after_hist, "历史回读不改档")

    # 复核（2026-12-22 前瞻配置）：奖包是多值选择池或 5079 缺行时
    # _grant_prize 不会实际发放；不得把等级写进 free_bonus/paid_bonus，
    # 也不得在响应里回显未落账的池 Package。
    cfg_multi = {"45": {"id": "45", "free": "1:1500154", "paid": "",
                        "boxes": "140089;140090",
                        "start": "2026-09-14 00:00:00",
                        "end": "2099-01-01 00:00:00"}}
    d_multi = copy.deepcopy(d)
    for _r in d_multi["battlepass_with_user"]:
        if str(_r.get("battlepass_id")) == "45":
            _r["free_bonus"] = ""
            _r["paid_bonus"] = "0"
            _r["extra_bonus"] = "0"
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_multi) as t_multi, \
            patch.object(shop, "battlepass_rewards", return_value=cfg_multi):
        r_multi = handlers.battlepass_all_bonus(
            "42", {"battlepass_id": 45})
        eq(r_multi.get("free_bonus"), {},
           "多值选择池未发放不得回显占位 Package")
        f_multi = t_multi.read()
        row_multi = next(r for r in f_multi["battlepass_with_user"]
                         if str(r.get("battlepass_id")) == "45")
        eq(str(row_multi.get("free_bonus")), "",
           "多值选择池未发放不得标记 free_bonus 已领")
        eq(len(f_multi.get("sangvis_with_user_info") or []), 0,
           "多值选择池不得整包发 sangvis")
        eq(handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 1, "param": 1}),
           {"bonus": {}},
           "多值选择池单级未发放不带等级键")
        row_multi = next(r for r in t_multi.read()["battlepass_with_user"]
                         if str(r.get("battlepass_id")) == "45")
        eq(str(row_multi.get("free_bonus")), "",
           "多值选择池单级领取不得标记已领")
        eq(len(t_multi.read().get("sangvis_with_user_info") or []), 0,
           "多值选择池单级领取不得整包发 sangvis")

    cfg_missing = {"45": {"id": "45", "free": "1:99999999", "paid": "",
                          "boxes": "140089;140090",
                          "start": "2026-09-14 00:00:00",
                          "end": "2099-01-01 00:00:00"}}
    d_missing = copy.deepcopy(d)
    for _r in d_missing["battlepass_with_user"]:
        if str(_r.get("battlepass_id")) == "45":
            _r["free_bonus"] = ""
            _r["paid_bonus"] = "0"
            _r["extra_bonus"] = "0"
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}), \
            _TempL1(d_missing) as t_missing, \
            patch.object(shop, "battlepass_rewards",
                         return_value=cfg_missing):
        r_missing = handlers.battlepass_all_bonus(
            "42", {"battlepass_id": 45})
        eq(r_missing.get("free_bonus"), {},
           "5079 缺行未发放不得回显 Package")
        row_missing = next(r for r in t_missing.read()["battlepass_with_user"]
                           if str(r.get("battlepass_id")) == "45")
        eq(str(row_missing.get("free_bonus")), "",
           "5079 缺行未发放不得标记 free_bonus 已领")
        eq(handlers.battlepass_get_bonus(
            "42", {"battlepass_id": 45, "type": 1, "param": 1}),
           {"bonus": {}}, "5079 缺行单级未发放不带等级键")
        row_missing = next(r for r in t_missing.read()["battlepass_with_user"]
                           if str(r.get("battlepass_id")) == "45")
        eq(str(row_missing.get("free_bonus")), "",
           "5079 缺行单级领取不得标记已领")

    # 复核（2026-12-24）：battlepass_pt_base={46: Infinity} 时 _bp_level /
    # _bp_pt_view 不得 OverflowError → 500；基数按 0 回退。
    d_bp_inf = copy.deepcopy(d)
    d_bp_inf["battlepass_pt_base"] = {"45": float("inf")}
    with patch.dict(os.environ, {"GF_BP_NOW": str(bp_now)}):
        eq(shop._bp_level(d_bp_inf), 45,
           "battlepass_pt_base=Infinity 时等级按基数 0 回退并为 45")
        eq(str(shop._bp_pt_view(d_bp_inf).get("10606")), "1760",
           "battlepass_pt_base=Infinity 时 pt 视图按基数 0 回退 1760")


# ---------------------------------------------------------- v0.2.2 补充修复 第三批

def t_v023_friend_plain_ack_and_handlers():
    """大厅名片 6 个 setter：必须在 PLAIN_ACK_ROUTES（CheckONE 只认明文
    []/1）；setTeam 按 team_id/group_id 从 gun_with_user_info 构造 5 行
    strict _gun_row 落 user_friend_info.team_info 且 usercard 呈现；setCard
    四键全落库（0 不丢）；setDorm 只写 dorm_id 不改 homebg_id；setMedal
    按 medal_ids_arr 过滤/生成 medal+medal_with_user 驱动 usercard；
    setMedalIsVisible 的 is_visible=0/False 生效为 '0'；setIntro 落库；
    不合法请求不改档；显式非法展示位走客户端可识别的错误原文，不冒充成功 ACK。"""
    import copy
    import json
    import gfserver
    from handlers_impl import social

    routes = ("Friend/setTeam", "Friend/setCard", "Friend/setDorm",
              "Friend/setIntro", "Friend/setMedal",
              "Friend/setMedalIsVisible")
    for r in routes:
        eq(r in gfserver.PLAIN_ACK_ROUTES, True,
           "%s 必须登记 PLAIN_ACK_ROUTES（明文 ack）" % r)

    def gun(gid, loc, pos, gun_id, team="1"):
        return {"id": str(gid), "user_id": "42", "gun_id": str(gun_id),
                "gun_exp": "1000", "gun_level": "100", "team_id": team,
                "if_modification": "0", "location": str(loc),
                "position": str(pos), "life": "365", "ammo": "5",
                "mre": "10", "pow": "20", "hit": "30", "dodge": "40",
                "rate": "50", "skill1": "10", "skill2": "0",
                "fix_end_time": "0", "is_locked": "1", "number": "5",
                "equip1": "0", "equip2": "0", "equip3": "0",
                "equip4": "0", "favor": "500000", "max_favor": "1000000",
                "favor_toplimit": "1000000", "soul_bond": "0",
                "skin": "0", "can_click": "1", "soul_bond_time": "0",
                "special_effect": "0", "is_collect": "0"}

    team1 = [gun(1001 + i, i + 1, 7 + i, 20 + i) for i in range(5)]
    team2 = [gun(2001, 1, 9, 30, team="2")]
    team3 = [gun(3001, 1, 7, 31, team="3"), gun(3002, 3, 9, 32, team="3")]
    d = {
        "user_info": {"id": "42", "name": "旧名", "maxteam": "14"},
        "user_friend_info": {
            "f_userid": 42, "name": "旧名", "headpic_id": "1",
            "card_id": "1", "homebg_id": "1", "frame_id": "1",
            "dorm_id": "1", "intro": "old", "medal": [],
            "medal_with_user": [], "medal_is_visible": "1",
            "f_zoneid": "1000", "team_info": [],
        },
        "gun_with_user_info": team1 + team2 + team3,
        "medal_with_user_info": [
            {"medal_id": "22", "num": "3", "first_time": "100",
             "last_time": "100,", "update_time": "0"},
            {"medal_id": "32", "num": "7", "first_time": "200",
             "last_time": "200,", "update_time": "0"},
            {"medal_id": "19", "num": "1", "first_time": "300",
             "last_time": "300,", "update_time": "0"},
        ],
    }
    with _TempL1(d) as t:
        # setTeam：team_id=1 + group_id=2 → 5 行 strict _gun_row 形状
        eq(handlers.friend_set_team("42", {"team_id": 1, "group_id": 2}), [],
           "setTeam 回明文 ack []")
        f = t.read()
        ti = f["user_friend_info"]["team_info"]
        eq(len(ti), 5, "setTeam 必须构造 5 行")
        # 官方 PC 好友/名片 team_info 的真实 10 行统一 24 键（真实 L1 实证）。
        official_team_keys = {
            "dodge", "equip1", "equip2", "equip3", "favor", "group_id",
            "gun_exp", "gun_id", "gun_level", "gun_with_user_id", "hit",
            "id", "if_modification", "location", "number", "position",
            "pow", "rate", "skill1", "skill2", "skin", "soul_bond",
            "user_id", "zone_id"}
        # 567 条官方 Friend/teamGuns 原始行的 24 键为 str；这里独立固定
        # 本地 Friend/setTeam 的既定类型，不把原包服务端类型与客户端实际读法混同。
        local_wire_example = {
            'id': 1001, 'gun_with_user_id': 1001, 'user_id': 42, 'group_id': 2,
            'location': 1, 'position': 7, 'gun_id': 20, 'skin': 0,
            'gun_level': 100, 'gun_exp': 1000, 'if_modification': 0,
            'favor': 500000, 'soul_bond': False, 'equip1': 0, 'equip2': 0, 'equip3': 0,
            'pow': '20', 'hit': '30', 'dodge': '40', 'rate': '50', 'number': '5',
            'skill1': '10', 'skill2': '0', 'zone_id': '1000',
        }
        eq(ti[0], local_wire_example, '名片首行与独立本地 fixture 对齐')
        for i, row in enumerate(ti):
            eq({k: type(v) for k, v in row.items()},
               {k: type(v) for k, v in local_wire_example.items()}, '同质 JSON 类型')
            raw_exp = social._gun_row(team1[i], user_id=42, group_id=2,
                                      idx=i, strict=True)
            exp = {k: raw_exp[k] for k in official_team_keys
                   if k in raw_exp}
            # 2026-12-24 复核：gun_with_user_info 无 zone_id，setTeam 从
            # user_friend_info.f_zoneid 补齐，24 键必须完整。
            exp["zone_id"] = "1000"
            exp["location"] = i + 1
            eq(set(row), official_team_keys,
               "team_info[%d] 必须为完整 24 键（含 zone_id）" % i)
            eq(row, exp, "team_info[%d] 必须遵循官方 team_info 键集" % i)
            eq(row.get("zone_id"), "1000",
               "team_info[%d].zone_id 取 f_zoneid" % i)
        for k in ("is_locked", "can_click", "team_id", "life", "ammo",
                  "mre", "is_collect", "special_effect", "soul_bond_time",
                  "equip4"):
            if k in ti[0]:
                raise AssertionError(
                    "setTeam 不得把玩家枪库键 %s 写进名片 team_info：%r"
                    % (k, ti[0]))
        for k in ("gun_id", "skin", "location", "position", "pow", "hit",
                  "dodge", "rate", "number", "skill1", "skill2"):
            if k not in ti[0]:
                raise AssertionError("team_info 行缺必需键 %s" % k)
        for k in ("pow", "hit", "dodge", "rate", "number", "skill1", "skill2"):
            eq(isinstance(ti[0].get(k), str), True, "%s 应为数字字符串" % k)
        card = handlers.friend_usercard("42", {"f_userid": 42})
        ct = card.get("team_info") or []
        eq(len(ct), 5, "usercard 自己名片呈现新 team 5 行")
        eq([r.get("gun_id") for r in ct], [20, 21, 22, 23, 24],
           "usercard team_info gun_id 对应所选梯队")
        eq([r.get("group_id") for r in ct], [2, 2, 2, 2, 2],
           "usercard team_info group_id=请求展示组")
        eq([r.get("location") for r in ct], [1, 2, 3, 4, 5],
           "usercard team_info location=1..5")
        for r in ct:
            if not set(r) <= official_team_keys:
                raise AssertionError(
                    "usercard team_info 含官方 team_info 之外的键：%r"
                    % (sorted(set(r) - official_team_keys),))
            eq(r.get("zone_id"), "1000", "usercard 行必须 zone_id='1000'")
            for k in ("is_locked", "can_click", "team_id", "life", "ammo",
                      "mre", "equip4"):
                if k in r:
                    raise AssertionError(
                        "usercard team_info 不得携带玩家枪库键 %s：%r" % (k, r))
        card2 = handlers.friend_usercard("42", {"f_userid": 42})
        eq(card2.get("team_info"), ct, "重登/二次读取保持同一 team_info")

        # 非法 setTeam 不改档
        before = t.read()
        for bad in ({"team_id": 999, "group_id": 1}, {}):
            eq(handlers.friend_set_team("42", bad), [],
               "兼容旧请求的空梯队/缺字段仍回 []：%r" % (bad,))
            eq(t.read(), before, "非法 setTeam 不改档：%r" % (bad,))
        import state
        with _no_factory_writes(state):
            _gateway_request(state, "Friend/setTeam", {"team_id": 1, "group_id": 3},
                             "请选择有效的梯队和展示位。")
        eq(t.read(), before, "显式非法展示位必须拒单且不改档")

        # 缺省 group_id=1 + 缺员队（2 人，空槽不伪造人形，usercard 隐藏空槽）
        eq(handlers.friend_set_team("42", {"team_id": 3}), [],
           "缺省 group_id 的 setTeam 回 []")
        fi3 = t.read()["user_friend_info"]
        ti3 = fi3.get("team_info") or []
        eq(len(ti3), 10,
           "setTeam 仅替换 group1，必须保留原 group2 5 行 → 共 10 行")
        eq([r.get("group_id") for r in ti3],
           [1, 1, 1, 1, 1, 2, 2, 2, 2, 2],
           "缺省 group_id 应为 1，另一组 group_id=2 保留")
        g1_rows = ti3[:5]
        empty_keys = set(ti[0]) - {'equip1', 'equip2', 'equip3', 'favor', 'gun_exp',
                                    'gun_level', 'if_modification', 'soul_bond'}
        eq(len(empty_keys), 16, '空槽键数')
        for slot in (1, 3, 4):
            eq(set(g1_rows[slot]), empty_keys, '空槽不伪造成员字段')
        eq([r.get("location") for r in g1_rows], [1, 2, 3, 4, 5],
           "缺员队 location=1..5")
        eq([int(r.get("gun_id") or 0) for r in g1_rows], [31, 0, 32, 0, 0],
           "缺员队空槽 gun_id=0")
        eq(str(g1_rows[0].get("position")), "7", "缺员队保留源 position 7")
        eq(str(g1_rows[2].get("position")), "9", "缺员队保留源 position 9")
        eq(ti3[5:], ti, "setTeam 不得丢掉另一展示组原行")
        card3 = handlers.friend_usercard("42", {"f_userid": 42})
        eq([r.get("gun_id") for r in card3.get("team_info") or []],
           [31, 32, 20, 21, 22, 23, 24],
           "usercard 只呈现真实成员且两组并存（空槽 gun_id=0 不下发）")
        eq([r.get("group_id") for r in card3.get("team_info") or []],
           [1, 1, 2, 2, 2, 2, 2],
           "usercard team_info 同时呈现 group1 与保留的 group2")
        # fix-4（2026-12-26）：Friend/visit 的 gun_with_user_list 与 usercard
        # 同口径，必须过滤空槽 gun_id<=0（缺员队 group1 为 31/0/32/0/0）。
        visit3 = handlers.friend_visit("42", {"f_userid": 42})
        v_guns = visit3.get("gun_with_user_list") or []
        eq([int(x.get("gun_id") or 0) for x in v_guns], [31, 32],
           "Friend/visit 缺员队 gun_with_user_list 不含 gun_id=0 空槽")
        if any(int(x.get("gun_id") or 0) <= 0 for x in v_guns):
            raise AssertionError("Friend/visit 不得下发 gun_id<=0 空槽：%r"
                                 % (v_guns,))
        # 再设 group2：只替换 group2，group1 原行保持，仍共 10 行
        g1_before = [dict(r) for r in g1_rows]
        eq(handlers.friend_set_team("42", {"team_id": 1, "group_id": 2}),
           [], "再次设置 group2 回 []")
        ti4 = t.read()["user_friend_info"]["team_info"]
        eq(len(ti4), 10, "group2 替换后仍保留 group1 → 10 行")
        eq([r for r in ti4 if str(r.get("group_id")) == "1"], g1_before,
           "group1 行不被 group2 setTeam 改动")
        eq([r for r in ti4 if str(r.get("group_id")) == "2"], ti,
           "group2 行按新所选梯队替换")

        # setCard：四键全写，0 不因 or 丢失
        eq(handlers.friend_set_card("42", {"headpic_id": 111, "card_id": 0,
                                           "homebg_id": 222,
                                           "frame_id": 333}), [],
           "setCard 回 []")
        fi = t.read()["user_friend_info"]
        eq(str(fi.get("headpic_id")), "111", "headpic_id 落库")
        eq(str(fi.get("card_id")), "0", "card_id=0 必须落库（不能 or 丢 0）")
        eq(str(fi.get("homebg_id")), "222", "homebg_id 落库")
        eq(str(fi.get("frame_id")), "333", "frame_id 落库")
        card = handlers.friend_usercard("42", {"f_userid": 42})
        eq(card.get("headpic_id"), 111, "usercard headpic_id")
        eq(card.get("card_id"), 0, "usercard card_id=0")
        eq(card.get("homebg_id"), 222, "usercard homebg_id")
        eq(card.get("frame_id"), 333, "usercard frame_id")
        before = t.read()
        eq(handlers.friend_set_card("42", {"card_id": "abc",
                                           "headpic_id": 999}), [],
           "非法 setCard 回 []")
        eq(t.read(), before, "非法 setCard 不改档")

        # setDorm：全档差分只允许 dorm_id 变化。
        expected_dorm = t.read()
        expected_dorm['user_friend_info']['dorm_id'] = '3'
        eq(handlers.friend_set_dorm("42", {"dorm_id": 3}), [], "setDorm 回 []")
        eq(t.read(), expected_dorm, 'setDorm 除 dorm_id 外全档不变')
        fi = t.read()["user_friend_info"]
        eq(str(fi.get("dorm_id")), "3", "dorm_id 落库")
        eq(str(fi.get("homebg_id")), "222", "setDorm 不得改 homebg_id")
        before = t.read()
        eq(handlers.friend_set_dorm("42", {"homebg_id": 999}), [],
           "缺 dorm_id 的 setDorm 回 []")
        eq(t.read(), before, "无 dorm_id 不改档")

        # setMedal：medal_ids_arr → medal + medal_with_user，usercard 呈现
        eq(handlers.friend_set_medal("42", {"medal_ids_arr": [32, 22]}), [],
           "setMedal 回 []")
        fi = t.read()["user_friend_info"]
        eq([str(x.get("id")) for x in fi.get("medal")], ["32", "22"],
           "medal 按所选 id 顺序落库")
        eq([str(x.get("medal_id")) for x in fi.get("medal_with_user")],
           ["32", "22"], "medal_with_user 按所选 id 顺序落库")
        mw = {str(x.get("medal_id")): x for x in fi.get("medal_with_user")}
        eq(str(mw["32"].get("num")), "7", "沿用已有 medal_with_user_info num")
        eq(str(mw["32"].get("first_time")), "200", "沿用 first_time")
        eq(str(mw["22"].get("num")), "3", "沿用 medal 22 num")
        eq(str(mw["32"].get("user_id")), "42", "medal_with_user.user_id=自己")
        card = handlers.friend_usercard("42", {"f_userid": 42})
        eq([x.get("id") for x in card.get("medal")], [32, 22],
           "usercard medal 呈现所选勋章")
        eq([x.get("medal_id") for x in card.get("medal_with_user")],
           [32, 22], "usercard medal_with_user 呈现所选勋章")
        eq(card["medal_with_user"][0].get("num"), 7,
           "usercard medal_with_user.num 来自既有行")
        expected_medal = t.read()['user_friend_info']
        for alias in ('medal_id', 'id'):
            eq(handlers.friend_set_medal('42', {'medal_ids_arr': [{alias: 32}, {alias: 22}]}), [])
            eq(t.read()['user_friend_info'], expected_medal, '对象元素别名 %s' % alias)
        # JSON 字符串形式数组也接受；未知 id 生成合法行
        eq(handlers.friend_set_medal("42", {"medal_ids_arr": "[77, 19]"}),
           [], "medal_ids_arr 为 JSON 字符串数组也接受")
        card = handlers.friend_usercard("42", {"f_userid": 42})
        eq([x.get("medal_id") for x in card.get("medal_with_user")], [77, 19],
           "未知勋章 id 生成合法 medal_with_user 行")
        eq(card["medal_with_user"][0].get("num"), 1,
           "未知勋章默认 num=1")
        for alias in ("medal", "medal_list"):
            eq(handlers.friend_set_medal("42", {alias: [1]}), [], "旧勋章请求成功 ACK")
            legacy_card = handlers.friend_usercard("42", {"f_userid": 42})
            eq([x["id"] for x in legacy_card["medal"]], [1], "旧请求别名更新展示")
            eq([str(x["medal_id"]) for x in t.read()["user_friend_info"]["medal_with_user"]],
               ["1"], "旧请求别名更新落盘")
        before = t.read()
        for bad in ({"medal": ["x"]}, {"medal_list": ["x"]}, {},
                    {"medal_ids_arr": "not json"}, {"medal_ids_arr": ["x"]}):
            eq(handlers.friend_set_medal("42", bad), [],
               "非法 setMedal 回 []：%r" % (bad,))
            eq(t.read(), before, "非法 setMedal 不改档：%r" % (bad,))

        # setMedal 去重 + 空数组（清空展示勋章）
        eq(handlers.friend_set_medal(
            "42", {"medal_ids_arr": [32, 32, 22, 32]}), [],
           "重复 id 的 setMedal 回 []")
        card = handlers.friend_usercard("42", {"f_userid": 42})
        eq([x.get("id") for x in card.get("medal")], [32, 22],
           "setMedal 重复 id 按首次出现去重")
        eq([x.get("medal_id") for x in card.get("medal_with_user")],
           [32, 22], "medal_with_user 同样去重")
        eq(handlers.friend_set_medal("42", {"medal_ids_arr": []}), [],
           "空数组 setMedal 回 []")
        fi = t.read()["user_friend_info"]
        eq(fi.get("medal"), [], "空数组清空 medal")
        eq(fi.get("medal_with_user"), [], "空数组清空 medal_with_user")
        card = handlers.friend_usercard("42", {"f_userid": 42})
        eq(card.get("medal"), [], "usercard 空勋章")
        eq(card.get("medal_with_user"), [], "usercard 空 medal_with_user")

        # setMedalIsVisible：is_visible=0/False 生效为 '0'，不被 or 吞成 1
        eq(handlers.friend_set_medal_visible("42", {"is_visible": 0}), [],
           "setMedalIsVisible 回 []")
        eq(t.read()["user_friend_info"].get("medal_is_visible"), "0",
           "is_visible=0 必须写 '0'")
        card = handlers.friend_usercard("42", {"f_userid": 42})
        eq(card.get("medal_is_visible"), 0, "usercard medal_is_visible=0")
        eq(handlers.friend_set_medal_visible("42", {"is_visible": False}), [],
           "is_visible=False 回 []")
        eq(t.read()["user_friend_info"].get("medal_is_visible"), "0",
           "is_visible=False 写 '0'")
        eq(handlers.friend_set_medal_visible("42", {"is_visible": 1}), [],
           "is_visible=1 回 []")
        eq(t.read()["user_friend_info"].get("medal_is_visible"), "1",
           "is_visible=1 写 '1'")
        before = t.read()
        eq(handlers.friend_set_medal_visible("42", {}), [],
           "缺 is_visible 回 []")
        eq(t.read(), before, "缺 is_visible 不改档")
        # 非有限浮点（JSON NaN/Infinity/-Infinity/1e999）与 "NaN"：拒绝回 []
        # 且零改动，不得抛 ValueError/OverflowError → 500。
        snap_nan = t.read()
        bad_vis = [0.5, -0.5, 1.25, float("nan"), float("inf"), float("-inf"),
                   json.loads("NaN"), json.loads("Infinity"),
                   json.loads("-Infinity"), json.loads("1e999"),
                   "NaN", "Infinity", "²", "①", "⁰", "1" * 5000]
        for raw in bad_vis:
            eq(handlers.friend_set_medal_visible(
                "42", {"is_visible": raw}), [],
               "非有限/非法 is_visible=%r 必须回明文 []" % (raw,))
            eq(t.read(), snap_nan,
               "非有限/非法 is_visible=%r 不得改档" % (raw,))

        # setIntro：请求键 intro
        eq(handlers.friend_set_intro("42", {"intro": "new intro"}), [],
           "setIntro 回 []")
        eq(t.read()["user_friend_info"].get("intro"), "new intro",
           "intro 落库")
        before = t.read()
        eq(handlers.friend_set_intro("42", {"intro": 123}), [],
           "非法 setIntro 回 []")
        eq(t.read(), before, "非法 setIntro 不改档")

        # 复核健壮性：ASCII/有限位数数字之外（5000 位、Unicode 上标/带圈/
        # 负号+上标）一律拒绝回 [] 且零改动；非 dict 请求体同样回 [] 不改档；
        # 孤立代理项字符串不得被 json.dumps/write_text 落盘抛 500。
        snap_r = t.read()
        big = "1" * 5000
        sur = json.loads('"\\ud800"')
        for val in (big, "-" + big, "²", "①", "⁰", "-²", 1e999):
            for fn, req in (
                    (handlers.friend_set_card,
                     {"card_id": val, "headpic_id": 999}),
                    (handlers.friend_set_dorm, {"dorm_id": val}),
                    (handlers.friend_set_team,
                     {"team_id": val, "group_id": 1}),
                    (handlers.friend_set_medal,
                     {"medal_ids_arr": [val]}),
                    (handlers.friend_set_medal,
                     {"medal_ids_arr": val})):
                eq(fn("42", req), [],
                   "%s 非法数字 %r 必须回明文 []" % (fn.__name__, val))
                eq(t.read(), snap_r,
                   "%s 非法数字 %r 不得改档" % (fn.__name__, val))
        for fn in (handlers.friend_set_card, handlers.friend_set_dorm,
                   handlers.friend_set_team, handlers.friend_set_intro,
                   handlers.friend_set_medal,
                   handlers.friend_set_medal_visible):
            for bad_req in ([], ["card_id"], "x", 7, None):
                eq(fn("42", bad_req), [],
                   "%s 非 dict 请求 %r 回 []" % (fn.__name__, bad_req))
                eq(t.read(), snap_r,
                   "%s 非 dict 请求 %r 不改档" % (fn.__name__, bad_req))
        eq(handlers.friend_set_intro("42", {"intro": sur}), [],
           "含孤立代理项的 intro 回 []")
        eq(t.read(), snap_r, "含孤立代理项的 intro 不改档")
        eq(handlers.friend_set_medal_visible(
            "42", {"is_visible": sur}), [], "含孤立代理项的可见性回 []")
        eq(t.read(), snap_r, "含孤立代理项的可见性不改档")

        # 复核：超大整数（>4300 位）对象作为 JSON 数字——_profile_int_value /
        # _profile_medal_int 必须拒绝，log_note 的 repr 不得抛 ValueError。
        snap_h = t.read()
        huge = 10 ** 5000
        for fn, req in (
                (handlers.friend_set_card, {"card_id": huge}),
                (handlers.friend_set_dorm, {"dorm_id": huge}),
                (handlers.friend_set_team,
                 {"team_id": huge, "group_id": 1}),
                (handlers.friend_set_intro, {"intro": huge}),
                (handlers.friend_set_medal, {"medal_ids_arr": [huge]}),
                (handlers.friend_set_medal, {"medal_ids_arr": huge})):
            eq(fn("42", req), [],
               "%s 超大整数必须回明文 []" % fn.__name__)
            eq(t.read(), snap_h,
               "%s 超大整数不得改档" % fn.__name__)
        eq(handlers._profile_int_value({"card_id": huge}, "card_id"), None,
           "_profile_int_value 对超大整数应回 None")
        eq(handlers._profile_medal_int(huge), None,
           "_profile_medal_int 对超大整数应回 None")

        # fix-5（2026-12-26）：_profile_int_value 必须拒绝 bool（True 不是 1），
        # 所有用该 helper 的明文 setter 对 bool 入参都不得改档。
        eq(handlers._profile_int_value({"card_id": True}, "card_id"), None,
           "_profile_int_value 对 bool True 应回 None")
        eq(handlers._profile_int_value({"card_id": False}, "card_id"), None,
           "_profile_int_value 对 bool False 应回 None")
        snap_b = t.read()
        for fn, req in (
                (handlers.friend_set_card, {"card_id": True}),
                (handlers.friend_set_card, {"headpic_id": False}),
                (handlers.friend_set_dorm, {"dorm_id": True}),
                (handlers.friend_set_team,
                 {"team_id": True, "group_id": 1})):
            eq(fn("42", req), [],
               "%s bool 入参 %r 必须回明文 []" % (fn.__name__, req))
            eq(t.read(), snap_b,
               "%s bool 入参 %r 不得改档" % (fn.__name__, req))
        with _no_factory_writes(state):
            _gateway_request(state, "Friend/setTeam", {"team_id": 1, "group_id": True},
                             "请选择有效的梯队和展示位。")
        eq(t.read(), snap_b, "bool 展示位必须拒单且不改档")

    # 复核（2026-12-22）：gun_with_user_info 坏容器（17/True/3.5/str/None）
    # 不得 TypeError → Friend/setTeam 明文 [] 500；dict 容器保留有效行并
    # 归一为 list 后正常构造 team_info。
    for _bad_guns in (17, True, 3.5, "x", None):
        db_gb = {"user_info": {"id": "42"},
                 "user_friend_info": {"f_userid": 42, "team_info": []},
                 "gun_with_user_info": _bad_guns}
        with _TempL1(db_gb) as t:
            eq(handlers.friend_set_team("42", {"team_id": 1, "group_id": 1}),
               [], "setTeam 坏 gun_with_user_info=%r 应回明文 []"
               % (_bad_guns,))
            eq((t.read().get("user_friend_info") or {}).get("team_info"), [],
               "setTeam 坏容器不得写 team_info")
    db_gdict = {"user_info": {"id": "42"},
                "user_friend_info": {"f_userid": 42, "team_info": []},
                "gun_with_user_info": {"legacy": dict(team2[0])}}
    with _TempL1(db_gdict) as t:
        eq(handlers.friend_set_team("42", {"team_id": 2, "group_id": 1}), [],
           "dict gun_with_user_info 有效行 setTeam 应成功回 []")
        f_gd = t.read()
        eq(isinstance(f_gd.get("gun_with_user_info"), list), True,
           "dict gun_with_user_info 应归一为 list")
        eq(len(f_gd["gun_with_user_info"]), 1, "dict 有效行保留")
        ti_g = (f_gd.get("user_friend_info") or {}).get("team_info") or []
        eq([r.get("gun_id") for r in ti_g
            if int(r.get("gun_id") or 0) > 0], [30],
           "dict 归一后按有效行构造 team_info")

    # 复核（2026-12-22）：user_info 坏容器（str/list/数字/bool）且 fi 无
    # f_userid 时 Friend/setMedal 不得 AttributeError → 500。
    for _bad_ui in ("x", ["x"], 5, True):
        db_mu = {"user_info": _bad_ui,
                 "user_friend_info": {"medal": [], "medal_with_user": []},
                 "medal_with_user_info": []}
        with _TempL1(db_mu) as t:
            eq(handlers.friend_set_medal("42", {"medal_ids_arr": [22]}), [],
               "user_info=%r 时 setMedal 应回明文 []" % (_bad_ui,))
            fi_mu = t.read().get("user_friend_info") or {}
            eq([x.get("id") for x in fi_mu.get("medal") or []], ["22"],
               "user_info=%r 时 medal 仍按所选 id 落库" % (_bad_ui,))

    # 复核（2026-12-22）：Friend/setTeam 对 user_info / user_friend_info 坏容器
    # （str/list/数字/bool）不得 AttributeError → 500；有效梯队仍落 team_info。
    for _bad_ui in ("x", ["x"], 5, True):
        db_tu = {"user_info": _bad_ui,
                 "user_friend_info": {"team_info": []},
                 "gun_with_user_info": copy.deepcopy(team1)}
        with _TempL1(db_tu) as t:
            eq(handlers.friend_set_team("42", {"team_id": 1, "group_id": 1}),
               [], "user_info=%r 时 setTeam 应回明文 []" % (_bad_ui,))
            f_tu = t.read()
            eq(isinstance(f_tu.get("user_info"), dict), True,
               "user_info=%r 时 setTeam 应归一为 dict" % (_bad_ui,))
            ti_tu = (f_tu.get("user_friend_info") or {}).get("team_info") or []
            eq(len(ti_tu), 5, "user_info=%r 时 setTeam 仍写 5 行" % (_bad_ui,))
            eq([int(r.get("gun_id") or 0) for r in ti_tu],
               [20, 21, 22, 23, 24],
               "user_info=%r 时 setTeam gun_id 对应梯队" % (_bad_ui,))
    for _bad_fi in ("x", ["x"], 5, True):
        db_tf = {"user_info": {"id": "42"},
                 "user_friend_info": _bad_fi,
                 "gun_with_user_info": copy.deepcopy(team1)}
        with _TempL1(db_tf) as t:
            eq(handlers.friend_set_team("42", {"team_id": 1, "group_id": 1}),
               [], "user_friend_info=%r 时 setTeam 应回明文 []" % (_bad_fi,))
            f_tf = t.read()
            eq(isinstance(f_tf.get("user_friend_info"), dict), True,
               "user_friend_info=%r 时应归一为 dict" % (_bad_fi,))
            ti_tf = (f_tf.get("user_friend_info") or {}).get("team_info") or []
            eq(len(ti_tf), 5,
               "user_friend_info=%r 时 setTeam 仍写 5 行" % (_bad_fi,))
            eq(int(ti_tf[0].get("user_id") or 0), 42,
               "user_friend_info=%r 时 user_id 取 user_info.id" % (_bad_fi,))

    # 复核（2026-12-22）：user_info 为真值非 dict（'x'/['x']/5/True）时
    # Friend/usercard 自己的名片与 Friend/visit 的 _self_friend_record /
    # _visitor_self_uid 不得 AttributeError → 500。
    for _bad_ui_uc in ("x", ["x"], 5, True):
        db_uc = {
            "user_info": _bad_ui_uc,
            "user_friend_info": {"f_userid": 42, "name": "名片名",
                                 "team_info": [], "medal": [],
                                 "medal_with_user": []},
            "gun_with_user_info": [], "furniture_with_user_info": [],
            "fairy_with_user_info": {}, "user_adjutant_multi": {},
            "dorm_score_info": {}, "user_record": {},
        }
        with _TempL1(db_uc):
            card_uc = handlers.friend_usercard(
                "42", {"f_userid": 42})
            eq(card_uc.get("f_userid"), 42,
               "user_info=%r usercard 应回自己名片 f_userid=42"
               % (_bad_ui_uc,))
            eq(card_uc.get("name"), "名片名",
               "user_info=%r usercard 仍读 user_friend_info.name"
               % (_bad_ui_uc,))
            visit_uc = handlers.friend_visit(
                "42", {"f_userid": 42})
            if not isinstance(visit_uc, dict):
                raise AssertionError(
                    "user_info=%r Friend/visit 应回 dict：%r"
                    % (_bad_ui_uc, visit_uc))
            eq((visit_uc.get("info") or {}).get("f_userid"), 42,
               "user_info=%r Friend/visit 应回自己 info.f_userid=42"
               % (_bad_ui_uc,))


def t_v023_rename_card_issue_and_deduct():
    """改名卡：完全无 item13 行时登录 settle 补 1 张（唯一 id、幂等）；
    Index/modName 成功扣 1 张再改名并回明文 []；不足回明文错误且不改名、
    不扣负数；已有 item13 number=0 的档案不再补；Index/setUserName 请求
    name 成功明文 '1' 并改名、空/非法回 'error:9'；setUserName 不在
    PLAIN_ACK_ROUTES。"""
    import json
    import gfserver

    def fresh(items):
        return {
            "user_info": {"id": "42", "name": "旧名"},
            "user_friend_info": {"f_userid": 42, "name": "旧名"},
            "item_with_user_info": items,
        }

    import state
    from handlers_impl import index as rename_index
    boundary = fresh([{'id': str(state.ITEM_ROW_ID_MAX), 'item_id': '1'}])
    eq(rename_index.settle_rename_card(boundary), 1, '上界首次补卡')
    # state._next_item_row_id 的本土编号段从 9000000 起。
    eq(boundary['item_with_user_info'][-1]['id'], '9000000', '上界分配首个本土 id')
    eq(state.repair_missing_item_ids(boundary), 0, '首次 id 无需二次修复')
    eq(rename_index.settle_rename_card(boundary), 0, '上界补卡幂等')
    boundary['item_with_user_info'].extend([
        {'id': '1', 'item_id': '10606', 'number': '4', 'last_recover_time': '22'},
        {'id': '2', 'item_id': '10606', 'number': '6', 'last_recover_time': '33'},
        {'id': '9' * 19, 'item_id': '3', 'number': '2', 'last_recover_time': '44'},
    ])
    with _TempL1(boundary) as tmp:
        eq(state.mutate(state.repair_missing_item_ids, 'fixture: bounded id'), 1, '越界只补号')
        eq(tmp.read()['item_with_user_info'][-3:], [
            {'id': '1', 'item_id': '10606', 'number': '4', 'last_recover_time': '22'},
            {'id': '2', 'item_id': '10606', 'number': '6', 'last_recover_time': '33'},
            {'id': '3', 'item_id': '3', 'number': '2', 'last_recover_time': '44'},
        ], '越界回绕避开现存行，协议点数各行和回补时间不被合并')
        eq(state.repair_missing_item_ids(tmp.read()), 0, '读回后不需再补号')

    # 1) 初始无 item13 → settle 补 1 张带唯一 id；改名扣到 0；二次被拒
    d = fresh([{"id": "100", "item_id": "1", "number": "5",
                "last_recover_time": "0"}])
    with _TempL1(d) as t:
        eq(handlers.settle_rename_card_now(), 1, "无 item13 时应补 1 张")
        f = t.read()
        rows13 = [it for it in f["item_with_user_info"]
                  if str(it.get("item_id")) == "13"]
        eq(len(rows13), 1, "补发后正好 1 行 item13")
        r13 = rows13[0]
        rid = str(r13.get("id") or "").strip()
        if not rid or rid == "100" or not rid.isdigit():
            raise AssertionError("改名卡 id 必须是唯一非空数字串：%r" % (rid,))
        eq(r13.get("number"), "1", "改名卡 number=1")
        eq(r13.get("last_recover_time"), "0", "last_recover_time=0")
        ids = [str(it.get("id")) for it in f["item_with_user_info"]]
        eq(len(set(ids)), len(ids), "item 行 id 全部唯一")
        snap = t.read()
        eq(handlers.settle_rename_card_now(), 0, "二次 settle 幂等返回 0")
        eq(t.read(), snap, "二次 settle 不改档")

        eq(handlers.index_mod_name("42", {"new_name": "新名"}), [],
           "有改名卡时 modName 成功回明文 []")
        f = t.read()
        eq(f["user_info"].get("name"), "新名", "user_info.name 改名")
        eq(f["user_friend_info"].get("name"), "新名",
           "user_friend_info.name 改名")
        r13 = next(it for it in f["item_with_user_info"]
                   if str(it.get("item_id")) == "13")
        eq(str(r13.get("number")), "0", "改名成功扣 1 张到 0")
        snap2 = t.read()
        r2 = handlers.index_mod_name("42", {"new_name": "第三名"})
        if (not isinstance(r2, dict) or "__raw_text__" not in r2
                or "改名卡不足" not in str(r2.get("__raw_text__"))):
            raise AssertionError("改名卡不足应回明文错误：%r" % (r2,))
        eq(t.read(), snap2, "卡不足不得改名/扣成负数/改档")
        eq(t.read()["user_info"].get("name"), "新名", "卡不足名字保持")
        eq(handlers.index_mod_name("42", {"new_name": "  "}), [],
           "空名 modName 回 []")
        eq(t.read(), snap2, "空名 modName 不扣卡不改档")

    # 2) 已有 item13 number=0 的档案不会重复补
    d0 = fresh([{"id": "100", "item_id": "13", "number": "0",
                 "last_recover_time": "0"},
                {"id": "101", "item_id": "1", "number": "5",
                 "last_recover_time": "0"}])
    with _TempL1(d0) as t:
        eq(handlers.settle_rename_card_now(), 0,
           "已有 item13 number=0 不得重复补")
        eq(len([it for it in t.read()["item_with_user_info"]
                if str(it.get("item_id")) == "13"]), 1,
           "item13 行数仍为 1")
        snap = t.read()
        r = handlers.index_mod_name("42", {"new_name": "不行"})
        if not isinstance(r, dict) or "__raw_text__" not in r:
            raise AssertionError("number=0 时改名应被拒：%r" % (r,))
        eq(t.read(), snap, "number=0 时改名不改档")
        eq(str(next(it for it in t.read()["item_with_user_info"]
                    if str(it.get("item_id")) == "13").get("number")), "0",
           "number 保持 0 不为负")

    # 3) 已有 item13 number=2：settle 不补；改名扣到 1
    d2 = fresh([{"id": "100", "item_id": "13", "number": "2",
                 "last_recover_time": "0"}])
    with _TempL1(d2) as t:
        eq(handlers.settle_rename_card_now(), 0,
           "已有 item13 行时 settle 不补发")
        eq(handlers.index_mod_name("42", {"new_name": "改名二"}),
           [], "有卡改名回 []")
        f = t.read()
        r13 = next(it for it in f["item_with_user_info"]
                   if str(it.get("item_id")) == "13")
        eq(str(r13.get("number")), "1", "2 张改名卡扣成 1 张")
        eq(f["user_info"].get("name"), "改名二", "名字更新")
        eq(len(f["item_with_user_info"]), 1, "不新增重复 item13 行")

    # 3b) item_with_user_info 整个键缺失：settle 补 1 张并建列表
    d_missing = {"user_info": {"id": "42", "name": "旧名"},
                 "user_friend_info": {"f_userid": 42, "name": "旧名"}}
    with _TempL1(d_missing) as t:
        eq(handlers.settle_rename_card_now(), 1,
           "item_with_user_info 键缺失时应补 1 张改名卡")
        f = t.read()
        rows13 = [it for it in f["item_with_user_info"]
                  if str(it.get("item_id")) == "13"]
        eq(len(rows13), 1, "缺键补齐后 1 行 item13")
        eq(rows13[0].get("number"), "1", "缺键补齐 number=1")
        rid = str(rows13[0].get("id") or "")
        if not rid.isdigit():
            raise AssertionError("缺键补齐的 item13 必须带数字 id：%r" % (rid,))
        eq(handlers.settle_rename_card_now(), 0, "缺键补齐后二次 settle 幂等")

    # 3c) 多行 item13（首行 number=0、后续正数）：settle 不补；改名从
    # number>=1 的后续行扣，不扣成负数且首行保持 0。
    d_multi = fresh([{"id": "100", "item_id": "13", "number": "0",
                      "last_recover_time": "0"},
                     {"id": "101", "item_id": "1", "number": "5",
                      "last_recover_time": "0"},
                     {"id": "102", "item_id": "13", "number": "2",
                      "last_recover_time": "0"}])
    with _TempL1(d_multi) as t:
        eq(handlers.settle_rename_card_now(), 0,
           "多行 item13（含正数）时 settle 不补发")
        eq(handlers.index_mod_name("42", {"new_name": "多行改名"}),
           [], "多行 item13 有正数时可改名并回 []")
        f = t.read()
        rows13 = [it for it in f["item_with_user_info"]
                  if str(it.get("item_id")) == "13"]
        eq([str(it.get("number")) for it in rows13], ["0", "1"],
           "改名从 number=2 行扣到 1，首行 0 不动")
        eq(f["user_info"].get("name"), "多行改名", "多行改名成功")
        eq(f["user_friend_info"].get("name"), "多行改名",
           "多行改名同步名片名")

    # 3d) item_with_user_info 含非 dict 行：next_id 跳过坏行不抛异常
    d_badrows = fresh([None, "bad",
                       {"id": "100", "item_id": "1", "number": "5",
                        "last_recover_time": "0"}])
    with _TempL1(d_badrows) as t:
        eq(handlers.settle_rename_card_now(), 1,
           "item 列表含非 dict 行时 settle 仍补 1 张改名卡")
        rows13 = [it for it in t.read()["item_with_user_info"]
                  if isinstance(it, dict)
                  and str(it.get("item_id")) == "13"]
        eq(len(rows13), 1, "坏行共存时仍只补 1 行 item13")
        eq(rows13[0].get("id"), "5000001",
           "next_id 跳过 None/字符串坏行后给出唯一新 id")
        eq(handlers.settle_rename_card_now(), 0, "补卡后二次幂等")
    # 3e) 坏行 + 改名卡扣减：state.add_item 跳过非 dict 行，
    #     [None,'bad'] settle 后紧接着 modName 不得 AttributeError。
    d_bad13 = fresh([None, "bad",
                     {"id": "100", "item_id": "13", "number": "2",
                      "last_recover_time": "0"}])
    with _TempL1(d_bad13) as t:
        eq(handlers.index_mod_name("42", {"new_name": "坏行改名"}),
           [], "坏行共存时 modName 仍成功回 []")
        f = t.read()
        r13 = next(it for it in f["item_with_user_info"]
                   if isinstance(it, dict) and str(it.get("item_id")) == "13")
        eq(str(r13.get("number")), "1", "坏行共存时改名扣卡 2→1")
        eq(f["user_info"].get("name"), "坏行改名", "坏行共存时名字更新")
        eq(f["user_friend_info"].get("name"), "坏行改名",
           "坏行共存时名片名更新")
    d_bad_settle = fresh([None, "bad"])
    with _TempL1(d_bad_settle) as t:
        eq(handlers.settle_rename_card_now(), 1,
           "[None,'bad'] 档 settle 仍补 1 张改名卡")
        eq(handlers.index_mod_name("42", {"new_name": "补卡后改名"}),
           [], "[None,'bad'] settle 后 modName 应成功回 []")
        f = t.read()
        r13 = next(it for it in f["item_with_user_info"]
                   if isinstance(it, dict) and str(it.get("item_id")) == "13")
        eq(str(r13.get("number")), "0", "settle 补卡改名扣到 0")
        eq(f["user_info"].get("name"), "补卡后改名", "补卡后名字更新")

    import state
    eq(state.next_id({"item_with_user_info":
                      [None, "x", {"id": "5000009"}]},
                     "item_with_user_info"),
       "5000010", "next_id 跳过坏行并沿用最大数字 id")
    eq(state.next_id({"item_with_user_info": None}, "item_with_user_info"),
       "5000001", "next_id 对 None 容器回默认起点")

    # 4) Index/setUserName：明文 '1' / 'error:9'，不进 PLAIN_ACK_ROUTES
    eq("Index/setUserName" in gfserver.PLAIN_ACK_ROUTES, False,
       "Index/setUserName 不能放进 PLAIN_ACK_ROUTES")
    eq("Index/modName" in gfserver.PLAIN_ACK_ROUTES, True,
       "Index/modName 必须在 PLAIN_ACK_ROUTES")
    with _TempL1(fresh([])) as t:
        before = (state.L1_FILE.read_bytes(), state.L1_FILE.stat().st_mtime_ns)
        eq(handlers.index_set_user_name("42", {"name": "新昵称"}),
           {"__raw_text__": "error:9"}, "已有名称不能绕过改名卡")
        eq((state.L1_FILE.read_bytes(), state.L1_FILE.stat().st_mtime_ns), before,
           "已有名拒绝不写盘")
    unnamed = fresh([])
    for key in ("user_info", "user_friend_info"):
        del unnamed[key]["name"]
    with _TempL1(unnamed) as t:
        eq(handlers.index_set_user_name("42", {"name": "新昵称"}),
           {"__raw_text__": "1"}, "setUserName 成功回明文 '1'")
        f = t.read()
        eq(f["user_info"].get("name"), "新昵称", "setUserName 写 user_info.name")
        eq(f["user_friend_info"].get("name"), "新昵称",
           "setUserName 写 user_friend_info.name")
        snap = t.read()
        sur = json.loads('"\\ud800"')
        for bad in ({}, {"name": ""}, {"name": "   "}, {"name": 123},
                    {"name": "a\nb"}, {"name": "长" * 21},
                    {"name": sur}, [], ["name"], "x", 7, None):
            eq(handlers.index_set_user_name("42", bad),
               {"__raw_text__": "error:9"},
               "空/非法 setUserName 回 'error:9'：%r" % (bad,))
            eq(t.read(), snap, "空/非法 setUserName 不改档：%r" % (bad,))

    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    for naming in (True, False):
        seed = unnamed if naming else fresh([{"id": "100", "item_id": "13", "number": "1"}])
        route = handlers.index_set_user_name if naming else handlers.index_mod_name
        key = "name" if naming else "new_name"
        with _TempL1(seed) as t:
            sync = Barrier(2)
            real_mutate_if = state.mutate_if
            def race(validate, apply, note):
                # 两个请求同见旧快照，再经过真正的锁内检查。
                eq(validate(state.load()), True, "两单均能通过初始快照")
                sync.wait(timeout=10)
                return real_mutate_if(validate, apply, note)
            with patch.object(state, "mutate_if", side_effect=race), \
                    patch.object(state, "save", wraps=state.save) as saves, \
                    ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(lambda name: route("42", {key: name}), ("甲", "乙")))
                eq(saves.call_count, 1, "两单争用只允许一次保存及一次成功日志")
            success = {"__raw_text__": "1"} if naming else []
            failure = {"__raw_text__": "error:9" if naming else "error:202|改名卡不足。"}
            eq(responses.count(success), 1)
            eq(responses.count(failure), 1)
            won = ("甲", "乙")[responses.index(success)]
            f = t.read()
            eq(f["user_info"]["name"], won)
            eq(f["user_friend_info"]["name"], won)
            if not naming:
                eq(f["item_with_user_info"][0]["number"], "0")
                eq(state.L1_LOG.read_text(encoding="utf-8").count("扣改名卡 item13×1"), 1)

    # 4b) Index/modName：非 dict 请求、孤立代理项名字均回 [] 且不扣改名卡
    with _TempL1(fresh([{"id": "100", "item_id": "13", "number": "1",
                         "last_recover_time": "0"}])) as t:
        snap = t.read()
        sur = json.loads('"\\ud800"')
        for bad_req in ([], ["new_name"], "x", 7, None):
            eq(handlers.index_mod_name("42", bad_req), [],
               "非 dict modName 请求回 []：%r" % (bad_req,))
            eq(t.read(), snap, "非 dict modName 请求不扣卡不改档")
        eq(handlers.index_mod_name("42", {"new_name": sur}), [],
           "含孤立代理项的 new_name 回 []")
        eq(t.read(), snap, "含孤立代理项的 new_name 不扣卡/不改名")
        # 超大整数（>4300 位）直接作为请求值：日志 repr/str() 不得抛
        # ValueError；应安全拒绝且不改档。
        huge = 10 ** 5000
        eq(handlers.index_mod_name("42", {"new_name": huge}), [],
           "超大整数 new_name 应回 []（不抛 ValueError）")
        eq(t.read(), snap, "超大整数 new_name 不扣卡不改档")
    with _TempL1(fresh([])) as t:
        eq(handlers.index_set_user_name("42", {"name": 10 ** 5000}),
           {"__raw_text__": "error:9"},
           "超大整数 setUserName 应回 error:9（不抛 ValueError）")
        eq(t.read()["user_info"].get("name"), "旧名",
           "超大整数 setUserName 不改档")

    # 复核（2026-12-23）：item_with_user_info 为 dict/标量坏容器时，独立调用
    # settle_rename_card_now() 不再回 0；容器按 state.rows_list 归一为 list
    # 并补卡（dict 保留 dict 行）；已有 item13 的 dict 行则不补。
    db_dc = {"user_info": {"id": "42", "name": "旧名"},
             "user_friend_info": {"f_userid": 42, "name": "旧名"},
             "item_with_user_info": {
                 "legacy": {"item_id": "1", "number": "5"}}}
    with _TempL1(db_dc) as t_dc:
        eq(handlers.settle_rename_card_now(), 1,
           "dict item_with_user_info 独立 settle 应补 1 张改名卡")
        f_dc = t_dc.read()
        if not isinstance(f_dc.get("item_with_user_info"), list):
            raise AssertionError("dict 容器应归一为 list：%r"
                                 % (f_dc.get("item_with_user_info"),))
        rows_dc = f_dc["item_with_user_info"]
        eq(len(rows_dc), 2, "dict 既有 dict 行保留并补 1 行 item13")
        eq(str(rows_dc[0].get("item_id")), "1", "dict 既有行保留原 item_id")
        r13_dc = next((r for r in rows_dc
                       if str(r.get("item_id")) == "13"), None)
        if not r13_dc or str(r13_dc.get("number")) != "1":
            raise AssertionError("dict 归一后补的 item13 number=1：%r"
                                 % (r13_dc,))
        eq(handlers.settle_rename_card_now(), 0, "dict 归一补卡后二次幂等")
    db_dc13 = {"user_info": {"id": "42", "name": "旧名"},
               "item_with_user_info": {
                   "legacy": {"item_id": "13", "number": "0"}}}
    with _TempL1(db_dc13) as t_dc13:
        eq(handlers.settle_rename_card_now(), 0,
           "dict 容器里已有 item13 行时不下发补卡")
        eq(t_dc13.read()["item_with_user_info"],
           {"legacy": {"item_id": "13", "number": "0"}},
           "已有 item13 的 dict 容器保持原样（不归一/不补）")
    for _bad_items in ("bad", 17):
        db_sc = {"user_info": {"id": "42", "name": "旧名"},
                 "item_with_user_info": _bad_items}
        with _TempL1(db_sc) as t_sc:
            eq(handlers.settle_rename_card_now(), 1,
               "标量 item_with_user_info=%r 独立 settle 应补 1 张"
               % (_bad_items,))
            f_sc = t_sc.read()
            if not isinstance(f_sc.get("item_with_user_info"), list):
                raise AssertionError("标量容器应归一为 list：%r"
                                     % (f_sc.get("item_with_user_info"),))
            eq(len(f_sc["item_with_user_info"]), 1,
               "标量容器归一后补 1 行 item13")

    # 复核（2026-12-22）：user_info 坏容器（None/str/数字/list）时
    # Index/modName 与 Index/setUserName 不得 TypeError → 500；归一为 dict
    # 后写入 name。
    for _bad_ui in (None, "x", 5, []):
        db_mn = {"user_info": _bad_ui,
                 "user_friend_info": {"f_userid": 42},
                 "item_with_user_info": [
                     {"id": "100", "item_id": "13", "number": "1",
                      "last_recover_time": "0"}]}
        with _TempL1(db_mn) as t:
            eq(handlers.index_mod_name("42", {"new_name": "新名"}), [],
               "user_info=%r 时 modName 应成功回 []" % (_bad_ui,))
            f_mn = t.read()
            eq(isinstance(f_mn.get("user_info"), dict), True,
               "user_info=%r 应归一为 dict" % (_bad_ui,))
            eq(f_mn["user_info"].get("name"), "新名",
               "user_info=%r 时 modName 写入 name" % (_bad_ui,))
        db_un = {"user_info": _bad_ui,
                 "user_friend_info": {"f_userid": 42}}
        with _TempL1(db_un) as t:
            eq(handlers.index_set_user_name("42", {"name": "新名"}),
               {"__raw_text__": "1"},
               "user_info=%r 时 setUserName 应回 '1'" % (_bad_ui,))
            f_un = t.read()
            eq(isinstance(f_un.get("user_info"), dict), True,
               "user_info=%r 应归一为 dict" % (_bad_ui,))
            eq(f_un["user_info"].get("name"), "新名",
               "user_info=%r 时 setUserName 写入 name" % (_bad_ui,))

    # 复核（2026-12-24）：item_with_user_info 为 dict 坏容器且内含 item13
    # number=2 时，Index/modName 不得误报「改名卡不足」：_rename_card_rows
    # 按 list/dict 同口径读取，扣 1 张并归一容器后成功改名。
    db_dict13 = {"user_info": {"id": "42", "name": "旧名"},
                 "user_friend_info": {"f_userid": 42, "name": "旧名"},
                 "item_with_user_info": {
                     "legacy": {"id": "100", "item_id": "13",
                                "number": "2", "last_recover_time": "0"}}}
    from handlers_impl import index as _index_mod_rn
    eq(_index_mod_rn._rename_card_count(db_dict13), 2,
       "dict 容器内 item13×2 应计入改名卡数量")
    with _TempL1(db_dict13) as t:
        eq(handlers.index_mod_name("42", {"new_name": "容器改名"}), [],
           "dict 容器 item13 有卡时 modName 应成功回明文 []")
        f_d = t.read()
        rows_d = f_d["item_with_user_info"]
        if not isinstance(rows_d, list):
            raise AssertionError("modName 应把 dict 容器归一为 list：%r"
                                 % (rows_d,))
        r_d = next(it for it in rows_d if str(it.get("item_id")) == "13")
        eq(str(r_d.get("number")), "1", "dict 容器改名卡 2→1")
        eq(f_d["user_info"].get("name"), "容器改名", "dict 容器改名成功")
        eq(f_d["user_friend_info"].get("name"), "容器改名",
           "dict 容器名片名同步")

    # 复核（2026-12-24）：item13 number=Infinity/NaN/坏串时不得 OverflowError
    # → 500；_rename_card_count 按 0、modName 回明文错误且不改档。
    for _bad_num13 in (float("inf"), float("-inf"), float("nan"), "abc"):
        db_inf13 = {"user_info": {"id": "42", "name": "旧名"},
                    "user_friend_info": {"f_userid": 42, "name": "旧名"},
                    "item_with_user_info": [
                        {"id": "100", "item_id": "13",
                         "number": _bad_num13, "last_recover_time": "0"}]}
        eq(_index_mod_rn._rename_card_count(db_inf13), 0,
           "item13 number=%r 应安全计为 0" % (_bad_num13,))
        with _TempL1(db_inf13) as t:
            snap_inf = t.read()
            r_inf = handlers.index_mod_name("42", {"new_name": "坏数"})
            if (not isinstance(r_inf, dict) or "__raw_text__" not in r_inf
                    or "改名卡不足" not in str(r_inf.get("__raw_text__"))):
                raise AssertionError(
                    "item13 number=%r 时 modName 应回明文不足：%r"
                    % (_bad_num13, r_inf))
            eq(t.read(), snap_inf,
               "item13 number=%r 时改名不改档" % (_bad_num13,))


def t_v023_mission_unlock_flips_and_precreate():
    """主线解锁：预置全部 196 主线 mission_with_user_info 缺行（默认锁定，
    1-1 开放，已有行不动，幂等）；_unlock_next_missions 对已有锁定目标行
    强制翻转 is_open='1'/is_close='0'（保留 medal/counter/bestrank，不重复
    加行）并返回新增+翻转 id；settle_mission_unlocks_now 识别已有锁定行并
    补跑；unlock_mission_ids 进入 payload 与响应顶层；现有 payload 键类型
    不变。"""
    import json
    import state
    from handlers_impl import battle_settle as bs, common

    idx = bs._main_story_index()
    mids = sorted(int(v) for v in idx.values())
    eq(len(mids), 196, "5016 主线索引应为 196 关")
    m_1_1 = int(idx[(1, 0, 1)])
    m_1_2 = int(idx[(1, 0, 2)])
    m_1_1e = int(idx[(1, 1, 1)])

    d = {"user_info": {"id": "42"}, "mission_with_user_info": [],
         "user_record": {}}
    with _TempL1(d) as t:
        n = handlers.settle_main_missions_precreate_now()
        eq(n, 196, "预置主线缺行应为 196")
        f = t.read()
        rows = f["mission_with_user_info"]
        eq(len(rows), 196, "预置后 mission 行数 = 196（无多余行）")
        by_mid = {str(r.get("mission_id")): r for r in rows}
        eq(sorted(int(k) for k in by_mid), mids,
           "预置后所有 196 主线 mission_id 都有行")
        row_ids = [str(r.get("id")) for r in rows]
        if any(not x for x in row_ids) or len(set(row_ids)) != len(row_ids):
            raise AssertionError("预置行 id 必须唯一非空：%r" % (row_ids[:10],))
        open_ids = sorted(int(k) for k, r in by_mid.items()
                          if str(r.get("is_open")) == "1")
        eq(open_ids, [m_1_1], "新号初始只开放 1-1")
        eq(str(by_mid[str(m_1_1)].get("is_close")), "0", "1-1 is_close=0")
        for k in (m_1_2, m_1_1e):
            eq(str(by_mid[str(k)].get("is_open")), "0", "其余主线默认锁定")
            eq(str(by_mid[str(k)].get("is_close")), "0",
               "锁定行 is_close=0（用 is_open 判锁）")
        for k in ("id", "user_id", "mission_id", "medal1", "medal2",
                  "bestrank", "medal4", "counter", "win_counter",
                  "shortest_in_coinmission", "type5_score", "is_open",
                  "is_drop_draw_event", "is_close", "cycle_win_count",
                  "mapped_win_counter", "drop_item_count", "intensify_item"):
            if k not in rows[0]:
                raise AssertionError("预置行缺官方字段 %s" % k)
        snap = json.loads(json.dumps(rows))
        eq(handlers.settle_main_missions_precreate_now(), 0,
           "二次预置幂等返回 0")
        eq(t.read()["mission_with_user_info"], snap,
           "二次预置不重复加行/不改字段")
        eq(handlers.settle_mission_unlocks_now(), 0,
           "新号无胜场登录补跑返回 0 不改档")

        legacy = t.read()
        old = {int(r['mission_id']): r for r in legacy['mission_with_user_info']}
        old[m_1_1]['win_counter'] = '1'
        old[m_1_2].update(mission_id='0' + str(m_1_2), counter='17', is_close='1')
        with _TempHomeEnv(legacy) as lt, patch.object(bs, "_main_quest_rewards", return_value={}):
            eq(handlers.settle_main_missions_precreate_now(), 0, '前导零旧行不得重复预置')
            eq(handlers.settle_mission_unlocks_now() > 0, True)
            eq(handlers.settle_mission_unlocks_now(), 0)
            updated = lt.read()['mission_with_user_info']
            eq(len(updated), 196)
            eq([r for r in updated if int(r['mission_id']) == m_1_2],
               [dict(old[m_1_2], is_open='1', is_close='0')], '原位翻转并保留旧行进度')

        # 已通关 1-1 的旧档：目标 1-2 与 1-1E 已有但锁定 → settle 补跑翻转
        f = t.read()
        by_mid = {str(r.get("mission_id")): r
                  for r in f["mission_with_user_info"]}
        by_mid[str(m_1_1)]["win_counter"] = "1"
        for k in (m_1_2, m_1_1e):
            r = by_mid[str(k)]
            r["is_open"] = "0"
            r["is_close"] = "1"
            r["medal1"] = "1"
            r["counter"] = "9"
            r["bestrank"] = "5"
            r["medal4"] = "1"
        t.path.write_text(json.dumps(f, ensure_ascii=False),
                          encoding="utf-8")
        common._cache.pop("l1", None)
        with patch.object(bs, "_main_quest_rewards", lambda: {}):
            n = handlers.settle_mission_unlocks_now()
            eq(n, 2, "登录补跑应翻转 1-2 与 1-1E 两个目标")
            f2 = t.read()
            b2 = {str(r.get("mission_id")): r
                  for r in f2["mission_with_user_info"]}
            for k in (m_1_2, m_1_1e):
                r = b2[str(k)]
                eq(str(r.get("is_open")), "1", "目标 %s 翻为 is_open=1" % k)
                eq(str(r.get("is_close")), "0", "目标 %s 翻为 is_close=0" % k)
            eq(str(b2[str(m_1_2)].get("medal1")), "1", "翻转保留 medal1")
            eq(str(b2[str(m_1_2)].get("counter")), "9", "翻转保留 counter")
            eq(str(b2[str(m_1_2)].get("bestrank")), "5",
               "翻转保留 bestrank")
            eq(str(b2[str(m_1_2)].get("medal4")), "1", "翻转保留 medal4")
            eq(len(f2["mission_with_user_info"]), 196,
               "翻转不重复加行")
            eq(sorted(int(r.get("mission_id"))
                      for r in f2["mission_with_user_info"]), mids,
               "翻转后主线行集合不变")
            eq([str(r.get("id")) for r in f2["mission_with_user_info"]],
               [str(r.get("id")) for r in rows], "翻转不改变行 id")
            eq(handlers.settle_mission_unlocks_now(), 0,
               "翻转后再次登录补跑幂等返回 0")

        # 直接调用 _unlock_next_missions：锁定 fixture 翻转 + 保留字段 + 幂等
        mem = {
            "user_info": {"id": "42"}, "user_record": {},
            "mission_with_user_info": [
                {"mission_id": str(m_1_1), "is_open": "1",
                 "is_close": "0", "win_counter": "1", "counter": "1"},
                {"mission_id": str(m_1_2), "is_open": "0",
                 "is_close": "1", "medal1": "1", "counter": "3",
                 "bestrank": "4", "medal4": "1"},
                {"mission_id": str(m_1_1e), "is_open": "0",
                 "is_close": "1", "counter": "2"},
            ],
        }
        eq(sorted(bs._unlock_next_missions(mem, m_1_1)),
           sorted([m_1_2, m_1_1e]),
           "_unlock_next_missions 返回翻转的目标 id")
        rows_m = {str(r.get("mission_id")): r
                  for r in mem["mission_with_user_info"]}
        eq(len(mem["mission_with_user_info"]), 3, "翻转不重复加行")
        for k in (m_1_2, m_1_1e):
            eq(str(rows_m[str(k)].get("is_open")), "1")
            eq(str(rows_m[str(k)].get("is_close")), "0")
        eq(str(rows_m[str(m_1_2)].get("medal1")), "1", "内存翻转保留 medal1")
        eq(str(rows_m[str(m_1_2)].get("counter")), "3", "内存翻转保留 counter")
        eq(str(rows_m[str(m_1_2)].get("bestrank")), "4",
           "内存翻转保留 bestrank")
        eq(bs._unlock_next_missions(mem, m_1_1), [],
           "再次 _unlock_next_missions 无变化返回 []")

        # 缺行创建路径：目标不存在 → 新建 open=1/close=0 行
        mem2 = {
            "user_record": {},
            "mission_with_user_info": [
                {"mission_id": str(m_1_1), "is_open": "1",
                 "is_close": "0", "win_counter": "1"},
            ],
        }
        eq(sorted(bs._unlock_next_missions(mem2, m_1_1)),
           sorted([m_1_2, m_1_1e]),
           "缺行时 _unlock_next_missions 返回新增 id")
        eq(len(mem2["mission_with_user_info"]), 3, "缺行时创建 2 行")
        rows2 = {str(r.get("mission_id")): r
                 for r in mem2["mission_with_user_info"]}
        for k in (m_1_2, m_1_1e):
            eq(str(rows2[str(k)].get("is_open")), "1", "缺行新建默认开放")
            eq(str(rows2[str(k)].get("is_close")), "0")

    # 已有行（任何 open/close/胜场）预置时保持不动
    exist_row = {
        "id": "77", "user_id": "42", "mission_id": str(m_1_1),
        "medal1": "1", "medal2": "0", "bestrank": "4", "medal4": "0",
        "counter": "8", "win_counter": "7",
        "shortest_in_coinmission": "0.00", "type5_score": "0",
        "is_open": "0", "is_drop_draw_event": "0", "is_close": "1",
        "cycle_win_count": "0", "mapped_win_counter": "0",
        "drop_item_count": "", "intensify_item": "",
    }
    with _TempL1({"user_info": {"id": "42"},
                  "mission_with_user_info": [dict(exist_row)],
                  "user_record": {}}) as t:
        eq(handlers.settle_main_missions_precreate_now(), 195,
           "已有 1 行时只补 195 行")
        rows = t.read()["mission_with_user_info"]
        eq(len(rows), 196, "总行数 196")
        r5 = next(r for r in rows
                  if str(r.get("mission_id")) == str(m_1_1))
        eq(r5, exist_row, "已有行（锁定+胜场）预置保持不动")

    # unlock_mission_ids 进入 payload 与响应顶层；现有键/类型不变
    ctx = {"turn": 2, "gundie_num": 0, "mysquad_die_num": 0,
           "sangvisdie_num": 0, "enemydie_num": 1, "type5_score": 0,
           "win_type_ids": [1], "reason": "test"}
    payload = bs._mission_payload(m_1_1, "win", ctx,
                                  exp={"user_exp": 50}, rank=5,
                                  unlock_ids=[m_1_2, m_1_1e])
    eq(payload.get("unlock_mission_ids"), [m_1_2, m_1_1e],
       "mission payload 带 unlock_mission_ids")
    old_win_keys = (
        "mission_id", "turn", "gundie_num", "mysquad_die_num",
        "sangvisdie_num", "enemydie_num", "type5_score", "win_type_ids",
        "mission_info", "getcoin", "guns_in_coinMission", "rank", "medal4",
        "user_exp", "add_user_exp", "free_exp", "add_gun_exp",
        "add_fairy_exp", "every_gun_addExp", "after_duplicate1_gun_exp",
        "team_id", "exp", "gift_item200001_add", "item_squadReport_add",
    )
    for k in old_win_keys:
        if k not in payload:
            raise AssertionError("现有 mission payload 键缺失：%s" % k)
    eq(isinstance(payload.get("turn"), str), True, "turn 仍为字符串")
    eq(isinstance(payload.get("enemydie_num"), str), True,
       "enemydie_num 仍为字符串")
    eq(isinstance(payload.get("user_exp"), str), True, "user_exp 仍为字符串")
    eq(isinstance(payload.get("gundie_num"), int), True, "gundie_num 仍为 int")
    eq(isinstance(payload.get("type5_score"), int), True,
       "type5_score 仍为 int")
    eq(isinstance(payload.get("medal4"), bool), True, "medal4 仍为 bool")
    top = bs._abort_top_level_keys(payload, [])
    eq(top.get("unlock_mission_ids"), [m_1_2, m_1_1e],
       "响应顶层 unlock_mission_ids 与 payload 同值")
    eq(top.get("win_type_ids"), [1], "响应顶层 win_type_ids 保持")
    dirty = dict(payload, unlock_mission_ids=[float('inf'), '6', -float('inf'), 'x', 7])
    eq(bs._normalize_mission_payload(dirty.copy(), m_1_1, 'win')['unlock_mission_ids'],
       [6, 7], '回放跳过非有限解锁 id')
    eq(bs._abort_top_level_keys(dirty, [])['unlock_mission_ids'], [6, 7], '结算跳过坏 id')
    # fix-5（2026-12-26）：_int_id_list 只收正整数 id：拒绝 bool/负数/
    # 非整型浮点/非数字串，整型 float 与纯数字串保留（不宽转把 True→1、
    # 1.9→1 写入 unlock_mission_ids）。
    eq(bs._int_id_list([True, False, -3, 1.9, '007', 'x', 1.0, 5, None]),
       [7, 1, 5],
       '_int_id_list 应拒绝 bool/负数/非整型浮点/坏串并保留 007/1.0/5')
    eq(bs._int_id_list([True, True]), [], '_int_id_list bool 列表回 []')
    eq(bs._int_id_list('6'), [], '_int_id_list 非 list 回 []')
    eq(bs._int_id_list(None), [], '_int_id_list None 回 []')
    norm = bs._normalize_mission_payload(payload, m_1_1, "win")
    eq(norm.get("unlock_mission_ids"), [m_1_2, m_1_1e],
       "_normalize_mission_payload 保留 unlock_mission_ids")
    eq(bs._abort_top_level_keys(norm, []).get("unlock_mission_ids"),
       [m_1_2, m_1_1e], "缓存回放路径顶层保留 unlock_mission_ids")
    lose_payload = bs._mission_payload(m_1_1, "lose", {})
    eq(bs._abort_top_level_keys(lose_payload, []).get("unlock_mission_ids"),
       [], "失败结果顶层 unlock_mission_ids=[]")

    # 坏档边界（复核 2）：mission_with_user_info=None 不得抛 TypeError，
    # 登录预置应把非 list 归一为 [] 并补齐 196 行。
    d_none = {"user_info": {"id": "42"}, "mission_with_user_info": None,
              "user_record": {}}
    with _TempL1(d_none) as t:
        eq(handlers.settle_main_missions_precreate_now(), 196,
           "mission_with_user_info=None 时应补齐 196 行")
        f = t.read()
        if not isinstance(f.get("mission_with_user_info"), list):
            raise AssertionError("预置后 mission_with_user_info 应为 list：%r"
                                 % type(f.get("mission_with_user_info")))
        eq(len(f["mission_with_user_info"]), 196,
           "None 归一后共 196 行")
        eq(sorted(int(r.get("mission_id"))
                  for r in f["mission_with_user_info"]), mids,
           "None 坏档补出的主线集合完整")
    mem_none = {"user_info": {"id": "42"}, "mission_with_user_info": None}
    row_none = bs._mission_user_row(mem_none, m_1_1)
    eq(str(row_none.get("mission_id")), str(m_1_1),
       "_mission_user_row 对 None 键归一后返回行")
    eq(isinstance(mem_none.get("mission_with_user_info"), list), True,
       "None 归一为 list")

    # 复核（2026-12-22）：user_info 坏容器（None/'x'/5）时登录预置
    # settle_main_missions_precreate_now 不得 AttributeError → 500。
    for _bad_ui in (None, "x", 5):
        d_ui = {"user_info": _bad_ui, "mission_with_user_info": [],
                "user_record": {}}
        with _TempL1(d_ui) as t:
            eq(handlers.settle_main_missions_precreate_now(), 196,
               "user_info=%r 时预置主线缺行仍应补 196 行" % (_bad_ui,))
            f_ui = t.read()
            eq(len(f_ui["mission_with_user_info"]), 196,
               "user_info=%r 预置后 196 行" % (_bad_ui,))
            eq(str(f_ui["mission_with_user_info"][0].get("user_id")), "",
               "user_info=%r 时新行 user_id 空串（不伪造）" % (_bad_ui,))

    # 复核（2026-12-22）：user_record 非 dict（"BAD"/None）时
    # settle_mission_unlocks_now 走 pending 路径不得 AttributeError → 500。
    import copy as _copy
    lock_rows = [
        {"id": "1", "mission_id": str(m_1_1), "win_counter": "1",
         "is_open": "1", "is_close": "0"},
        {"id": "2", "mission_id": str(m_1_2), "win_counter": "0",
         "is_open": "0", "is_close": "1"},
        {"id": "3", "mission_id": str(m_1_1e), "win_counter": "0",
         "is_open": "0", "is_close": "1"},
    ]
    for _bad_rec in ("BAD", None, {'mission_campaign': float('inf')},
                     {'mission_campaign': float('-inf')}):
        d_rec = {"user_info": {"id": "42"},
                 "mission_with_user_info": _copy.deepcopy(lock_rows),
                 "user_record": _bad_rec}
        with _TempL1(d_rec) as t, \
                patch.object(bs, "_main_quest_rewards", lambda: {}):
            n_rec = handlers.settle_mission_unlocks_now()
            eq(n_rec, 2,
               "user_record=%r 时 settle_mission_unlocks_now 仍翻转 2 目标"
               % (_bad_rec,))
            f_rec = t.read()
            eq(isinstance(f_rec.get("user_record"), dict), True,
               "user_record=%r 应归一为 dict" % (_bad_rec,))
            rows_rec = {str(r.get("mission_id")): r
                        for r in f_rec["mission_with_user_info"]}
            eq(str(rows_rec[str(m_1_2)].get("is_open")), "1",
               "user_record=%r 时 1-2 翻为 open" % (_bad_rec,))
            eq(str(rows_rec[str(m_1_1e)].get("is_open")), "1",
               "user_record=%r 时 1-1E 翻为 open" % (_bad_rec,))

    # 复核（2026-12-22）：main_quest_mailed 非 dict（"BAD"）且有未领首通奖时
    # settle_mission_unlocks_now / _grant_main_quest_mail 不得 AttributeError。
    d_mq = {"user_info": {"id": "42"},
            "mission_with_user_info": [
                {"id": "1", "mission_id": str(m_1_1), "win_counter": "1",
                 "is_open": "1", "is_close": "0"},
                {"id": "2", "mission_id": str(m_1_2), "win_counter": "0",
                 "is_open": "1", "is_close": "0"},
                {"id": "3", "mission_id": str(m_1_1e), "win_counter": "0",
                 "is_open": "1", "is_close": "0"}],
            "user_record": {},
            "main_quest_mailed": "BAD"}
    reward = ("medal1-0-1-1", "20",
              {"title": "主线通关奖励",
               "content": "通关奖励已发送至邮箱，请查收。", "gun_id": "20"})
    with _TempHomeEnv(_copy.deepcopy(d_mq)) as t, \
            patch.object(bs, "_main_quest_rewards",
                         lambda: {m_1_1: reward}):
        n_mq = handlers.settle_mission_unlocks_now()
        eq(n_mq, 1,
           "main_quest_mailed='BAD' 时仍应发首通赠枪邮件（不 AttributeError）")
        f_mq = t.read()
        eq(isinstance(f_mq.get("main_quest_mailed"), dict), True,
           "main_quest_mailed 坏容器归一为 dict")
        eq(bool(f_mq["main_quest_mailed"].get(reward[0])), True,
           "首通邮件标记落账")
        mail_txt = (t.path.parent / "mail.json").read_text(encoding="utf-8")
        if "local_main_" + reward[0] not in mail_txt:
            raise AssertionError("首通赠枪邮件未写入临时 mail.json：%r"
                                 % (mail_txt[:200],))

    # 复核（2026-12-22）：settle_mission_unlocks_now 起点坏 user_info /
    # 坏 gun_with_user_info 不得 500；坏 user_info 发首通邮件仍成功且归一。
    for _bad_ui in (None, "x", ["x"], 5, True):
        d_su = {"user_info": _bad_ui,
                "mission_with_user_info": [
                    {"id": "1", "mission_id": str(m_1_1),
                     "win_counter": "0", "is_open": "1", "is_close": "0"}],
                "user_record": {}}
        with _TempL1(d_su) as t:
            eq(handlers.settle_mission_unlocks_now(), 0,
               "user_info=%r 无胜场 settle 应返回 0（不 500）" % (_bad_ui,))
        d_su2 = {"user_info": _bad_ui,
                 "mission_with_user_info": [
                     {"id": "1", "mission_id": str(m_1_1),
                      "win_counter": "1", "is_open": "1", "is_close": "0"},
                     {"id": "2", "mission_id": str(m_1_2),
                      "win_counter": "0", "is_open": "1", "is_close": "0"},
                     {"id": "3", "mission_id": str(m_1_1e),
                      "win_counter": "0", "is_open": "1", "is_close": "0"}],
                 "user_record": {}, "main_quest_mailed": {}}
        with _TempHomeEnv(_copy.deepcopy(d_su2)) as t, \
                patch.object(bs, "_main_quest_rewards",
                             lambda: {m_1_1: reward}):
            n_su2 = handlers.settle_mission_unlocks_now()
            eq(n_su2, 1,
               "user_info=%r 发首通邮件仍应成功（不 AttributeError）" % (_bad_ui,))
            f_su2 = t.read()
            eq(isinstance(f_su2.get("user_info"), dict), True,
               "user_info=%r 发首通邮件后应归一为 dict" % (_bad_ui,))
            mail_txt2 = (t.path.parent / "mail.json").read_text(
                encoding="utf-8")
            if "local_main_" + reward[0] not in mail_txt2:
                raise AssertionError("user_info=%r 首通邮件未写入 mail.json"
                                     % (_bad_ui,))

    # gun_with_user_info=17 标量坏容器：pending 迭代不得 TypeError。
    d_gu = {"user_info": {"id": "42"},
            "mission_with_user_info": _copy.deepcopy(lock_rows),
            "user_record": {}, "gun_with_user_info": 17}
    with _TempL1(d_gu) as t, \
            patch.object(bs, "_main_quest_rewards", lambda: {}):
        eq(handlers.settle_mission_unlocks_now(), 2,
           "gun_with_user_info=17 时 settle_mission_unlocks_now 仍翻转 2 目标")

    # dict mission_with_user_info 坏容器：预置/解锁必须按 values 保留已有
    # 进度（不得清空覆盖并抹掉 id/win_counter/medal1）。
    existing_m = {"id": "77", "user_id": "42",
                  "mission_id": str(m_1_1), "medal1": "1",
                  "win_counter": "5", "is_open": "1", "is_close": "0"}
    d_md = {"user_info": {"id": "42"},
            "mission_with_user_info": {"legacy": _copy.deepcopy(existing_m)},
            "user_record": {}}
    notes_md = []
    with _TempL1(d_md) as t, \
            patch.object(state, "log_note", side_effect=notes_md.append):
        eq(handlers.settle_main_missions_precreate_now(), 195,
           "dict mission 坏容器已有 1-1 行时应只补 195 行")
        f_md = t.read()
        rows_md = f_md.get("mission_with_user_info")
        if not isinstance(rows_md, list) or len(rows_md) != 196:
            raise AssertionError("dict mission 归一后应共 196 行 list：%r"
                                 % (type(rows_md).__name__,))
        kept_md = [r for r in rows_md
                   if str(r.get("mission_id")) == str(m_1_1)]
        eq(len(kept_md), 1, "dict 坏容器 1-1 行不得被重复追加")
        eq(str(kept_md[0].get("id")), "77", "dict 坏容器保留既有行 id")
        eq(str(kept_md[0].get("win_counter")), "5",
           "dict 坏容器保留既有 win_counter")
        eq(str(kept_md[0].get("medal1")), "1", "dict 坏容器保留既有 medal1")
        if not any("mission_with_user_info" in str(x)
                   and "坏档已归一" in str(x) for x in notes_md):
            raise AssertionError("dict mission 坏容器归一未留痕：%r" % (notes_md,))
    with _TempHomeEnv(d_md) as t, patch.object(bs, "_main_quest_rewards", return_value={}):
        handlers.settle_simulation_missions_now()
        eq(handlers.settle_main_missions_precreate_now(), 195)
        handlers.settle_mission_unlocks_now()
        login_rows = {int(r['mission_id']): r for r in t.read()['mission_with_user_info']}
        eq(login_rows[int(m_1_1)], existing_m, '模拟关播种后保留旧档胜场和勋章')
        for mid in (m_1_2, m_1_1e):
            eq(login_rows[int(mid)]['is_open'], '1', '登录顺序开放后继关')
    with _TempL1({'user_info': 17, 'mission_with_user_info': 17}) as t:
        handlers.settle_simulation_missions_now()
        eq(isinstance(t.read()['mission_with_user_info'], list), True)
    mem_md = {"user_info": {"id": "42"},
              "mission_with_user_info": {"legacy": {
                  "mission_id": str(m_1_1), "is_open": "1",
                  "is_close": "0", "win_counter": "1"}}}
    with patch.object(state, "log_note", lambda msg: None):
        eq(sorted(bs._unlock_next_missions(mem_md, m_1_1)),
           sorted([m_1_2, m_1_1e]),
           "dict mission 坏容器 _unlock_next_missions 仍返回 2 目标")
    if not isinstance(mem_md.get("mission_with_user_info"), list):
        raise AssertionError("_unlock_next_missions 应把 dict mission 归一为 list")
    eq(len(mem_md["mission_with_user_info"]), 3,
       "dict mission 归一后保留 1 行并新增 2 行")


def t_v023_mission_win_unlock_integration():
    """主线解锁结算集成路径（复核 3）：真实调用 _settle_mission_win 验证
    它收集 _unlock_next_missions 结果并传入 payload/顶层 unlock_mission_ids；
    1-2 / 1-1E 锁定行实际翻为 is_open=1/is_close=0，user_record.mission_campaign
    推进；随后 Mission/abortMission、Mission/startTurn（回放）、
    Mission/accountMission 响应顶层都带 unlock_mission_ids=[6,11]。"""
    import copy
    import json
    from handlers_impl import battle_settle as bs

    idx = bs._main_story_index()
    mid = int(idx[(1, 0, 1)])          # 5
    m12 = int(idx[(1, 0, 2)])          # 6
    m1e = int(idx[(1, 1, 1)])          # 11
    eq((mid, m12, m1e), (5, 6, 11), "主线索引 1-1/1-2/1-1E id")
    want_ids = [m12, m1e]

    def mrow(rid, mid_, is_open, is_close):
        return {"id": rid, "user_id": "42", "mission_id": str(mid_),
                "medal1": "0", "medal2": "0", "bestrank": "0",
                "medal4": "0", "counter": "0", "win_counter": "0",
                "shortest_in_coinmission": "0.00", "type5_score": "0",
                "is_open": is_open, "is_drop_draw_event": "0",
                "is_close": is_close, "cycle_win_count": "0",
                "mapped_win_counter": "0", "drop_item_count": "",
                "intensify_item": ""}

    d = {
        "user_info": {"id": "42", "experience": "0", "lv": "1"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "mission_with_user_info": [
            mrow("1", m12, "0", "1"),
            mrow("2", m1e, "0", "1"),
            mrow("3", mid, "1", "0"),
        ],
        "user_record": {},
        "item_with_user_info": [],
        "quest_progress": {},
        "battle_exp_log": {},
        "event_info": {},
        "main_quest_mailed": {},
    }
    bmod, smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_battle = copy.deepcopy(battle_dict)
    saved_path = bmod._BATTLE_STATE_PATH
    saved_last = {k: copy.deepcopy(v)
                  for k, v in smod._LAST_MISSION_RESULT.items()}
    saved_attrs = []
    logs = []

    def patch_attr(name, value):
        saved_attrs.append((name, getattr(bs, name)))
        setattr(bs, name, value)

    ctx = {"turn": 1, "gundie_num": 0, "mysquad_die_num": 0,
           "sangvisdie_num": 0, "enemydie_num": 2, "type5_score": 0,
           "win_type_ids": [1], "reason": "integration",
           "mvp": 0}
    try:
        with _TempL1(d) as t:
            state_path = t.path.parent / "battle_state.json"
            bmod._BATTLE_STATE_PATH = state_path
            patch_attr("_battle_settle_log", lambda *a, **k: logs.append(a))
            patch_attr("_grant_main_quest_mail", lambda *a, **k: False)
            patch_attr("_grant_mission_rewards", lambda *a, **k: [])
            battle_dict.clear()
            battle_dict.update({
                "mission_id": mid, "seed": 20261221, "turn": 1, "ap": 2,
                "spot_act_info": [], "belong": None, "team_spots": {},
                "ally_instances": [], "mission_ally_spots": [],
                "ally_captured_spots": [], "move_log": [],
                "captured_spots": [], "pending_spot_change": [],
                "turn_ended": 0, "withdrawn_team_ids": [], "lost_team_ids": [],
                "enemy_turn_moves": {}, "enemy_patrol_goals": {},
                "enemy_patrol_progress": {}, "random_events_done": {},
                "enemy_kills": 0, "killed_enemy_teams": [], "hostages": [],
                "hostage_reported": False, "started": True, "had_teams": True,
                "win_settled": False, "win_spot_start_occupied": False,
                "win_spot_left": False, "type5_score": 0,
                "battle_gun_ids": [], "req_win_type_ids": [],
                "night_vision_spots": [], "fairy_cd": {}, "result_sent": False,
                "last_result": None, "uid": "42", "daily_spot_id": 0,
                "daily_mission_id": 0, "daily_state_type": 0,
                "daily_cycle": 0, "support_limit": 0, "support_team_ids": [],
                "support_result": {}, "sangvis_spots": [], "squad_spots": [],
                "simulation_rewarded": False, "simulation_reward_mid": 0,
                "deploy_mission_id": 0, "friend_team_spots": {},
                "ally_ai_overrides": {}, "friend_team_ai": {},
                "gundie_num": 0, "mysquad_die_num": 0,
                "sangvisdie_num": 0,
            })
            payload = bs._settle_mission_win(mid, ctx, "Mission/abortMission")
            eq(payload.get("unlock_mission_ids"), want_ids,
               "_settle_mission_win 应收集 _unlock_next_missions 结果进 payload")
            f = t.read()
            by_mid = {str(r.get("mission_id")): r
                      for r in f["mission_with_user_info"]}
            for k in (m12, m1e):
                eq(str(by_mid[str(k)].get("is_open")), "1",
                   "结算后目标 %s is_open=1" % k)
                eq(str(by_mid[str(k)].get("is_close")), "0",
                   "结算后目标 %s is_close=0" % k)
            eq(str(f["user_record"].get("mission_campaign")), "1",
               "_story_progress 应推进 user_record.mission_campaign=1")
            eq((bmod._BATTLE.get("last_result") or {}).get("payload", {})
               .get("unlock_mission_ids"), want_ids,
               "battleFinish 结算快照 payload 含 unlock_mission_ids")

            # Mission/abortMission：缓存回放路径顶层带 unlock_mission_ids
            abort_resp = handlers.mission_abort("42", {})
            eq(abort_resp.get("unlock_mission_ids"), want_ids,
               "abortMission 响应顶层 unlock_mission_ids=[6,11]")
            eq((abort_resp.get("mission_win_result") or {})
               .get("unlock_mission_ids"), want_ids,
               "abortMission mission_win_result 内含 unlock_mission_ids")

            # Mission/startTurn：_replay_pending_result 顶层带 unlock_mission_ids
            start_resp = handlers.mission_start_turn("42", {})
            eq(start_resp.get("unlock_mission_ids"), want_ids,
               "startTurn 回放响应顶层 unlock_mission_ids=[6,11]")
            eq((start_resp.get("mission_win_result") or {})
               .get("unlock_mission_ids"), want_ids,
               "startTurn mission_win_result 内含 unlock_mission_ids")
            eq(bool((bmod._BATTLE.get("last_result") or {}).get("consumed")),
               True, "回放后 last_result.consumed=True")

            # Mission/accountMission：顶层同样带 unlock_mission_ids
            acc_resp = handlers.mission_account("42", {})
            eq(acc_resp.get("unlock_mission_ids"), want_ids,
               "accountMission 响应顶层 unlock_mission_ids=[6,11]")
            eq((acc_resp.get("mission_win_result") or {})
               .get("unlock_mission_ids"), want_ids,
               "accountMission mission_win_result 内含 unlock_mission_ids")

            # 复核：直接覆盖 _attach_mission_result 的顶层提升分支（Mission/
            # battleFinish 共用；独立探针已确认行为正确，这里补回归锁）。
            battle_dict["mission_id"] = mid
            payload_bf = copy.deepcopy(payload)
            with patch.object(bs, "_mission_result",
                              return_value=("win", ctx)), \
                    patch.object(bs, "_settle_mission_win",
                                 return_value=payload_bf), \
                    patch.object(bs, "_battle_settle_log",
                                 lambda *a, **k: None):
                attached = bs._attach_mission_result(
                    {}, endpoint="Mission/battleFinish")
            eq(attached.get("unlock_mission_ids"), want_ids,
               "_attach_mission_result 顶层 unlock_mission_ids=[6,11]")
            eq((attached.get("mission_win_result") or {})
               .get("unlock_mission_ids"), want_ids,
               "_attach_mission_result mission_win_result 内含 unlock_mission_ids")
            eq(attached.get("win_type_ids"), [1],
               "_attach_mission_result 顶层 win_type_ids 保持")

            # 复核：实际调用 Mission/battleFinish（stubbed 判胜链），响应
            # 顶层同样带 unlock_mission_ids / win_type_ids。
            battle_dict.update({
                "mission_id": mid, "seed": 20261221, "turn": 1, "ap": 2,
                "spot_act_info": [
                    {"spot_id": 90, "team_id": 1, "sangvis_team_id": 0,
                     "vehicle_with_user_id": 0, "enemy_team_id": 0,
                     "enemy_instance_id": 0, "boss_hp": 0,
                     "enemy_hp_percent": 0.0, "enemy_ai": 0,
                     "enemy_ai_para": "", "hostage_id": 0, "hostage_hp": 0,
                     "hostage_max_hp": 0, "belong": 1, "supply_count": 0,
                     "fix_count": 0, "if_random": 0,
                     "ally_instance_ids": [], "squad_instance_ids": [],
                     "seed": 1, "hp_percent": 0.0},
                    {"spot_id": 91, "team_id": 0, "sangvis_team_id": 0,
                     "vehicle_with_user_id": 0, "enemy_team_id": 700,
                     "enemy_instance_id": 10, "boss_hp": 0,
                     "enemy_hp_percent": 1.0, "enemy_ai": 1,
                     "enemy_ai_para": "", "hostage_id": 0, "hostage_hp": 0,
                     "hostage_max_hp": 0, "belong": 2, "supply_count": 0,
                     "fix_count": 0, "if_random": 0,
                     "ally_instance_ids": [], "squad_instance_ids": [],
                     "seed": 1, "hp_percent": 0.0},
                ],
                "belong": {90: 1, 91: 2}, "team_spots": {},
                "win_settled": False, "captured_spots": [],
                "pending_spot_change": [], "killed_enemy_teams": [],
                "enemy_turn_moves": {}, "battle_gun_ids": [],
                "gundie_num": 0, "mysquad_die_num": 0,
                "sangvisdie_num": 0, "type5_score": 0, "daily_spot_id": 0,
                "simulation_rewarded": False, "last_result": None,
                "withdrawn_team_ids": [], "lost_team_ids": [],
            })
            with patch.multiple(
                    bs,
                    _absorb_request_stats=lambda *a, **k: None,
                    _refresh_type5_score=lambda *a, **k: 0,
                    _persist_battle=lambda *a, **k: None,
                    _mission_exp=lambda *a, **k: {},
                    _mission_rank=lambda *a, **k: 5,
                    _battle_ctx=lambda *a, **k: ctx,
                    _mission_win_check3=lambda *a, **k: (True, "integration"),
                    _battle_finish_should_settle_win=lambda *a, **k: True,
                    _note_pending_surround=lambda *a, **k: [],
                    _remember_mission_result=lambda *a, **k: None,
                    _mission_result=lambda *a, **k: ("win", ctx),
                    _settle_mission_win=lambda *a, **k: copy.deepcopy(payload),
                    _finish_battle=lambda *a, **k: None,
                    _battle_spot_act=lambda *a, **k: [],
                    _mission_special_type=lambda *a, **k: 0,
                    _battle_settle_log=lambda *a, **k: None):
                bf_resp = handlers.mission_battle_finish(
                    "42", {"spot_id": 91, "if_enemy_die": True, "guns": []})
            eq(bf_resp.get("unlock_mission_ids"), want_ids,
               "Mission/battleFinish 响应顶层 unlock_mission_ids=[6,11]")
            eq((bf_resp.get("mission_win_result") or {})
               .get("unlock_mission_ids"), want_ids,
               "Mission/battleFinish mission_win_result 内含 unlock_mission_ids")
            eq(bf_resp.get("win_type_ids"), [1],
               "Mission/battleFinish 顶层 win_type_ids 保持")
    finally:
        bmod._BATTLE_STATE_PATH = saved_path
        for name, val in reversed(saved_attrs):
            setattr(bs, name, val)
        battle_dict.clear()
        battle_dict.update(saved_battle)
        smod._LAST_MISSION_RESULT.clear()
        smod._LAST_MISSION_RESULT.update(saved_last)


def t_v023_damage_switch_stc_patch():
    """大破立绘 STC 开关：stc_package.zip 的 catchdata.dat（gzip+xor）里
    naive_damage_switch 与 skin_naive_damage_switch 都为 '1;1'；
    stc_version.json data_version == md5(zip) 且不是旧 hash、zip_size 与
    文件一致、updated_at/updated_at_text 北京时间一致、source 注明；
    server/data/stc/game_config_info.json 590 行与 catchdata 完全一致且两值
    '1;1'；其余 249 个 zip 条目与备份逐字节一致（仅 5099.stc 历史改动与
    catchdata.dat 不同），catchdata 除两处开关外其余内容不变；备份未改。"""
    import datetime
    import gzip
    import hashlib
    import json
    import zipfile
    import event_control

    zip_path = os.path.join(ROOT, "server", "data", "cdn",
                            "stc_package.zip")
    bak_path = os.path.join(ROOT, "server", "data", "cdn",
                            "stc_package.zip.bak_sangvis_20261106114746")
    with open(zip_path, "rb") as fh:
        raw_zip = fh.read()
    zmd5 = hashlib.md5(raw_zip).hexdigest()
    with zipfile.ZipFile(zip_path) as z:
        if z.testzip() is not None:
            raise AssertionError("stc_package.zip 校验失败")
        names = z.namelist()
        eq(len(names), 251, "stc_package.zip 条目数应为 251")
        cd = z.read("catchdata.dat")
        cur_entries = {n: z.read(n) for n in names}
    plain = gzip.decompress(event_control._xor_bytes(cd)).decode("utf-8")
    vals = {}
    cur_objs = []
    for line in plain.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            continue
        cur_objs.append(obj)
        for row in obj.get("game_config_info") or []:
            pname = row.get("parameter_name")
            if pname in ("naive_damage_switch", "skin_naive_damage_switch"):
                vals[pname] = row.get("parameter_value")
    eq(vals, {"naive_damage_switch": "1;1",
              "skin_naive_damage_switch": "1;1"},
       "catchdata.dat 两个大破开关必须都是 1;1")
    eq(len(plain.splitlines()), 52, "catchdata.dat 应 52 行（含末尾空白行）")
    eq(len(cur_objs), 51, "catchdata.dat 应解析出 51 行 JSON 对象")

    # 其余条目与最新备份逐字节一致（只允许 5099.stc 历史改动 + catchdata）
    with zipfile.ZipFile(bak_path) as zb:
        if zb.testzip() is not None:
            raise AssertionError("备份 stc_package.zip.bak_sangvis 校验失败")
        bak_names = zb.namelist()
        eq(sorted(bak_names), sorted(names), "当前 zip 与备份条目集合一致")
        diffs = [n for n in names if cur_entries[n] != zb.read(n)]
        eq(sorted(diffs), ["5099.stc", "catchdata.dat"],
           "除 5099.stc 历史改动与 catchdata.dat 外其余 249 条目不得变")
        bak_cd = zb.read("catchdata.dat")
    bak_plain = gzip.decompress(event_control._xor_bytes(bak_cd)).decode("utf-8")
    bak_objs = [json.loads(s) for s in bak_plain.splitlines()
                if s.strip().startswith("{")]
    eq(len(bak_objs), len(cur_objs), "catchdata 行数 与备份一致")
    changed = []
    for i, (a, b) in enumerate(zip(cur_objs, bak_objs)):
        if a == b:
            continue
        for k in sorted(set(a) | set(b)):
            if a.get(k) == b.get(k):
                continue
            if k != "game_config_info":
                raise AssertionError("catchdata 第 %d 行意外改动键 %s" % (i, k))
            if not isinstance(a.get(k), list) or not isinstance(b.get(k), list) \
                    or len(a[k]) != len(b[k]):
                raise AssertionError("game_config_info 行长度/类型变化")
            for j, (x, y) in enumerate(zip(a[k], b[k])):
                if x != y:
                    if not isinstance(x, dict) or not isinstance(y, dict):
                        raise AssertionError("game_config_info[%d] 非 dict 改动" % j)
                    changed.append((i, j, x.get("parameter_name"),
                                    y.get("parameter_name"),
                                    y.get("parameter_value"),
                                    x.get("parameter_value")))
    eq(sorted(changed),
       sorted([(1, 307, "naive_damage_switch", "naive_damage_switch",
                "0;1", "1;1"),
               (1, 447, "skin_naive_damage_switch",
                "skin_naive_damage_switch", "1;0", "1;1")]),
       "catchdata 仅 game_config_info 第 307/447 元素两个开关变更"
       "（备份旧值 → 当前新值）")

    # 备份文件未被本轮修改：三份备份 md5 固定 + .orig.bak 仍是旧开关值
    backup_md5 = {
        "stc_package.orig.bak":
            "8879ef928df3fc9cee7ab262dd435120",
        "stc_package.zip.bak_20261028_100435":
            "a803ddde4b66b7d35f244867e6fc9cdc",
        "stc_package.zip.bak_sangvis_20261106114746":
            "60707e4e5dfab679009256ae3ca56542",
    }
    cdn = os.path.join(ROOT, "server", "data", "cdn")
    for name, want_md5 in backup_md5.items():
        p = os.path.join(cdn, name)
        if not os.path.isfile(p):
            raise AssertionError("备份缺失：%s" % name)
        got = hashlib.md5(open(p, "rb").read()).hexdigest()
        eq(got, want_md5, "备份 %s 不得被修改" % name)
    with zipfile.ZipFile(os.path.join(cdn, "stc_package.orig.bak")) as zo:
        orig_plain = gzip.decompress(
            event_control._xor_bytes(zo.read("catchdata.dat"))).decode("utf-8")
    orig = None
    for s in orig_plain.splitlines():
        if s.strip().startswith("{"):
            obj_o = json.loads(s)
            if isinstance(obj_o, dict) and "game_config_info" in obj_o:
                orig = obj_o
                break
    orig_cfg = {r.get("parameter_name"): r.get("parameter_value")
                for r in (orig or {}).get("game_config_info") or []
                if isinstance(r, dict)}
    eq(orig_cfg.get("naive_damage_switch"), "0;1",
       "orig 备份开关仍是旧值（未被改）")
    eq(orig_cfg.get("skin_naive_damage_switch"), "1;0",
       "orig 备份皮肤开关仍是旧值（未被改）")

    ver_path = os.path.join(ROOT, "server", "data", "cdn",
                            "stc_version.json")
    with open(ver_path, encoding="utf-8") as fh:
        ver = json.load(fh)
    eq(ver.get("data_version"), zmd5,
       "stc_version.data_version 必须等于新 zip 的 md5")
    if ver.get("data_version") == "a4400be748213a66a1365055c4d2ed3f":
        raise AssertionError("data_version 仍是旧 hash a4400be7...")
    eq(ver.get("zip_size"), len(raw_zip), "zip_size 必须等于新 zip 大小")
    src = str(ver.get("source") or "")
    if "v0.2.2" not in src or "damage switches 1;1" not in src:
        raise AssertionError("stc_version.source 未注明 v0.2.2 damage "
                             "switches 1;1：%r" % (src,))
    if not isinstance(ver.get("updated_at"), int) or ver["updated_at"] <= 0:
        raise AssertionError("updated_at 非法：%r" % (ver.get("updated_at"),))
    bj = datetime.datetime.fromtimestamp(
        ver["updated_at"],
        datetime.timezone(datetime.timedelta(hours=8))).strftime(
            "%Y-%m-%d %H:%M:%S")
    eq(ver.get("updated_at_text"), bj,
       "updated_at_text 必须是 updated_at 的北京时间串")
    cfg_path = os.path.join(ROOT, "server", "data", "stc",
                            "game_config_info.json")
    with open(cfg_path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfgv = {r.get("parameter_name"): r.get("parameter_value")
            for r in cfg
            if isinstance(r, dict) and r.get("parameter_name")
            in ("naive_damage_switch", "skin_naive_damage_switch")}
    eq(cfgv, {"naive_damage_switch": "1;1",
              "skin_naive_damage_switch": "1;1"},
       "game_config_info.json 两个大破开关必须都是 1;1")
    eq(len(cfg), 590, "game_config_info.json 应 590 行")
    cc_obj = next((o for o in cur_objs
                   if isinstance(o, dict) and "game_config_info" in o), None)
    if cc_obj is None:
        raise AssertionError("catchdata 缺 game_config_info 对象")
    eq(cfg, cc_obj.get("game_config_info"),
       "game_config_info.json 与 catchdata 的 game_config_info 逐行一致")


def t_v023_lua_bundle_patch():
    """v0.2.2 第四批：活跃 Lua 热修包（b8cda…asset_textlpatch.ab）里
    PassBuyPassBoxController（3010）含购买后即时刷新 PassOrderController /
    读取 unlock_items 的逻辑且无 PlayerPrefs 跨存档槽权益；CommonCombat
    SettlementController（3020）含通关后按 5016 规则把后续 Mission.open 置
    true 的逻辑（保留原 medal1/medal2）以及 JumpSence/OnClickLastScene 在
    非 daily 时留在 MissionSelection 的逻辑；3060/CommonAudioController
    含欢迎语音对话框（GetCharacterDialog/UpdateDialogText）；PatchList 仍
    挂载 3010/PassBuyPassBoxController 与 3020/CommonCombatSettlementController，
    且 patch3060 表已挂载 CommonCombatSettlement；清单 asset_textlpatch 的
    fileHash/size 与包体实际字节一致且 resVison=190324。"""
    import hashlib
    import importlib.util
    try:
        import UnityPy
    except Exception as exc:
        raise AssertionError("缺少 UnityPy，无法校验活跃 Lua 热修包: %s" % exc)
    spec = importlib.util.spec_from_file_location(
        "_gf_trim_manifest_v023",
        os.path.join(ROOT, "tools", "trim_manifest.py"))
    tm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tm)
    bundle = os.path.join(ROOT, "server", "data", "cdn", "android3060",
                          "b8cda06cd1530368cc826d447442e1f7cd67f4f6"
                          "asset_textlpatch.ab")
    if not os.path.isfile(bundle):
        raise AssertionError("活跃 Lua 热修包不存在: %s" % bundle)
    key = b"lvbb3zfc3faa8mq1rx0r0gl61b4338fa"

    def unxor(b):
        return bytes(v ^ key[i % 32] for i, v in enumerate(b))

    env = UnityPy.load(bundle)
    abs_ = [o for o in env.objects if o.type.name == "AssetBundle"]
    eq(len(abs_), 1, "活跃 Lua 包 AssetBundle 数")
    cont = {str(cp): ci.asset.m_PathID
            for cp, ci in abs_[0].read().m_Container}
    tassets = [o for o in env.objects if o.type.name == "TextAsset"]
    eq(len(tassets), 620, "活跃 Lua 包 TextAsset 数")
    eq(len(cont), 620, "活跃 Lua 包容器数")
    by_pid = {o.path_id: o for o in tassets}

    def text_of(container):
        pid = cont.get(container)
        if pid is None:
            raise AssertionError("容器不存在: %s" % container)
        o = by_pid.get(pid)
        if o is None:
            raise AssertionError("容器 pathID 不是 TextAsset: %s" % pid)
        d = o.read()
        raw = d.m_Script
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "surrogateescape")
        return unxor(bytes(raw)).decode("utf-8")

    p = text_of("assets/resources/dabao/luapatch/3010/"
                "passbuypassboxcontroller.lua.txt")
    for needle in ("RequestGetBonus(bpId, 99, 0, nil)",
                   "unlock_items", "unlocked_items",
                   "xlua.private_accessible(CS.RequestResult)",
                   "FindObjectsOfType(typeof(CS.PassOrderController))",
                   "FindObjectsOfTypeAll(typeof(CS.PassOrderController))",
                   "Resources.FindObjectsOfTypeAll(typeof(CS.PassOrderController))",
                   "pending.request == request", "'transport failed'", "expire_pending()",
                   "GetComponentInParent(typeof(CS.PassOrderController))",
                   "RefreshGetAllBtnStatus(true)", "RefreshListUI()",
                   # fix-6（2026-12-26）：CreateConnection 回调参数是请求对象，
                   # 真实响应由 SuccessHandleData(WWW) 包装捕获 www.text 解码。
                   "read_status(root)", "failed[bpId] = true",
                   "status ~= 1", "root:Contains('bonus')", "items.IsArray",
                   "buy failed status=0", "apply_failed_marker",
                   "if ok_i and ok_b and ok_l then", "partial=", "failed=",
                   "pcall(refresh_pass_order, self, bpId)", "refresh exception bp=",
                   "refresh incomplete bp=", "return refreshed == #controllers",
                   "购买失败，请重试", "buy failed marker",
                   "PASS_ITEM_BP_ID", "tonumber(bpId) == PASS_ITEM_BP_ID",
                   # 复核（2026-12-23）：FindObjectsOfTypeAll 结果按
                   # gameObject.scene.name 过滤非场景 prefab 资产。
                   "local function collect_controllers(res, scene_only)",
                   "o.gameObject.scene.name", "collect_controllers(res_all, true)",
                   "hotfix_ex(CS.PassBuyPassBoxController, 'Start', myStart)",
                   "hotfix_ex(CS.PassOrderUserData, 'UnlockLevel', myUnlockLevel)",
                   # fix-6（2026-12-26）：响应只从 SuccessHandleData(WWW) 捕获
                   # 的 www.text 解码（ConnectionController.DecodeAndMapJson），
                   # read_status/remember_unlock_items 只认真实响应根
                   # （response_root：RequestResult.jsonData 或 JsonData），
                   # 不把 RequestGetBonus 请求对象当响应/不伪造 data.jsonData。
                   "local pending_buys = {}",
                   "local function response_root(data)",
                   "local function decode_response_text(text)",
                   "CS.ConnectionController.DecodeAndMapJson(text, false)",
                   "local function capture_success_response(self, www)",
                   "www.text",
                   "response captured bp=",
                   "response decode failed:",
                   "root = response_root(data)",
                   "util.hotfix_ex(CS.RequestGetBonus, 'SuccessHandleData'",
                   "return self:SuccessHandleData(www)",
                   "buy callback bp=",
                   "pending.handled = true",
                   "take_pending(pending)"):
        if needle not in p:
            raise AssertionError("PassBuy 热修文本缺少 %r" % needle)
    for banned in ("CS.UnityEngine.PlayerPrefs",
                   "Object:FindObjectOfType"):
        if banned in p:
            raise AssertionError("PassBuy 热修文本不应包含 %r" % banned)
    # fix-6 结构断言：可执行代码（去注释/字符串）里不得出现旧回退
    # `root = data`（把请求对象当 JsonData），且 read_status /
    # remember_unlock_items 必须经 response_root 取响应根。
    p_code = re.sub(r"--\[\[.*?\]\]", "", p, flags=re.S)
    p_code = re.sub(r"--[^\n]*", "", p_code)
    if "root = data" in p_code:
        raise AssertionError(
            "PassBuy 热修可执行代码仍含 root = data（请求对象当响应）")
    for fn_name in ("read_status", "remember_unlock_items"):
        fi = p_code.find("local function %s(" % fn_name)
        if fi < 0:
            raise AssertionError("PassBuy 热修缺少 %s 函数" % fn_name)
        fj = p_code.find("\nend", fi)
        fbody = p_code[fi:fj] if fj > fi else p_code[fi:]
        if "response_root(data)" not in fbody:
            raise AssertionError(
                "PassBuy 热修 %s 必须通过 response_root(data) 取真实响应根"
                % fn_name)
    # 捕获必须在原生 SuccessHandleData 调用之前（www.text 抓取后再交回原生）。
    cap_i = p_code.find("pcall(capture_success_response, self, www)")
    nat_i = p_code.find("return self:SuccessHandleData(www)")
    if not (0 <= cap_i < nat_i):
        raise AssertionError(
            "PassBuy 热修 SuccessHandleData 包装必须先捕获再调原生")

    c = text_of("assets/resources/dabao/luapatch/3020/"
                "commoncombatsettlementcontroller.lua.txt")
    for needle in ("listMissionInfo", "m.open = true", "mission.medal1 = true",
                   "mission.medal2 = CS.GameData.missionResult.medal4",
                   "hotfix_ex(CS.CommonCombatSettlementController,'Start',Start)",
                   "JumpSence", "OnClickLastScene", "MissionSelection",
                   "gf_mission_select_stay",
                   "is_main_mission_info", "info.duplicate_type",
                   "info.campaign", "info.if_emergency",
                   "[gf-ui] JumpSence -> MissionSelection",
                   "if self.isAutoMission then return self:JumpSence() end",
                   "if self.isAutoMission then return self:OnClickLastScene() end",
                   "CS.GameData.queuePerformance", "queued_performance",
                   "hotfix_ex(CS.CommonCombatSettlementController, 'JumpSence', JumpSence)",
                   "hotfix_ex(CS.CommonCombatSettlementController, 'OnClickLastScene', OnClickLastScene)",
                   # 复核（2026-12-22）：当前 Mission 缺失时 Start 不得在
                   # mission.medal1 / medal2 处抛错（pcall 取 info + 判空）。
                   "local ok_info, info = pcall(function()",
                   "local ok_get, m = pcall(function()",
                   "current mission missing; skip medal1",
                   "current mission missing; skip medal2"):
        if needle not in c:
            raise AssertionError("CommonCombatSettlement 热修文本缺少 %r" % needle)
    if not (0 <= c.find("CS.GameData.queuePerformance")
            < c.find("local coin = 0")):
        raise AssertionError(
            "OnClickLastScene 队列演出闸门（queuePerformance）必须在 getCoin 检查之前")
    # Start 判空守卫：mission.medal1 / medal2 赋值必须在 `if mission ~= nil then`
    # 内，且 unlock_next_missions 在 pcall 中调用，并保留缺 mission 诊断。
    st_i = c.find("local Start = function(self)")
    st_j = c.find(
        "util.hotfix_ex(CS.CommonCombatSettlementController,'Start',Start)")
    if st_i < 0 or st_j < 0 or st_j <= st_i:
        raise AssertionError("CommonCombatSettlement Start 热修补丁段缺失")
    st_body = c[st_i:st_j]
    if "if mission ~= nil then" not in st_body:
        raise AssertionError("Start 缺少 mission 判空守卫")
    if "mission.medal1 = true" in st_body:
        m1_i = st_body.find("mission.medal1 = true")
        guard_i = st_body.rfind("if mission ~= nil then", 0, m1_i)
        if guard_i < 0:
            raise AssertionError("Start 的 mission.medal1 不在 mission 判空内")
        # 判空块到 medal1 赋值之间不应出现 end（否则已离开 if 块）
        if "end" in st_body[guard_i + len("if mission ~= nil then"):m1_i]:
            raise AssertionError("Start 的 mission.medal1 落在 mission 判空块外")
    if "mission.medal2 = CS.GameData.missionResult.medal4" in st_body:
        m2_i = st_body.find("mission.medal2 = CS.GameData.missionResult.medal4")
        guard2 = st_body.rfind("if mission ~= nil then", 0, m2_i)
        if guard2 < 0 or "end" in st_body[
                guard2 + len("if mission ~= nil then"):m2_i]:
            raise AssertionError("Start 的 mission.medal2 不在 mission 判空块内")
    if "pcall(function() unlock_next_missions(mission) end)" not in st_body:
        raise AssertionError("Start 的 unlock_next_missions 未在 pcall 中调用")

    au = text_of("assets/resources/dabao/luapatch/3060/"
                 "commonaudiocontroller.lua.txt")
    for needle in ("PlayCharacterVoiceHandle", "OnClickButton",
                   "GetCharacterDialog", "UpdateDialogText", "HELLO",
                   "GetAudioEventClass", "[gf-ui] welcome dialog shown",
                   "gf_welcome_first_adjutant", "raw[0]",
                   "raw:get_Item(0)", "GetHomeAdjutantInfo",
                   "GF_WELCOME_PENDING_TIMEOUT", "gf_welcome_pending_at",
                   "activeInHierarchy", "pending timeout/rearm",
                   "welcome dialog deferred",
                   # 复核（2026-12-23）：pending 超时基准改 os.time() 墙钟
                   # （os.clock 是 CPU 时间，空闲时几乎不推进）；并记录
                   # GetAudioEventClass(1) 无 id=1 行 → 退化 'HELLO' 的妥协。
                   "local now = os.time()",
                   "Data.GetAudioEventClass(1) 大概率返回 nil",
                   "gf_dialog_seen[self]", "self.gameObject.activeInHierarchy",
                   "hotfix_ex(CS.HomeController, 'UpdateDialogText'",
                   "hotfix_ex(CS.HomeController, 'InitUIElements'"):
        if needle not in au:
            raise AssertionError("3060/CommonAudioController 欢迎对话框缺少 %r"
                                 % needle)
    with open(os.path.join(ROOT, "tools", "_lua_new",
                           "commonaudio_pcall.lua"), "rb") as fh:
        src_au = fh.read().replace(b"\r\n", b"\n").decode("utf-8")
    for needle in ("-- >>> gf welcome dialog snippet begin",
                   "-- <<< gf welcome dialog snippet end",
                   "GetCharacterDialog", "UpdateDialogText",
                   "gf_welcome_first_adjutant", "raw[0]",
                   "GF_WELCOME_PENDING_TIMEOUT", "gf_welcome_pending_at",
                   "activeInHierarchy", "pending timeout/rearm",
                   "local now = os.time()",
                   "Data.GetAudioEventClass(1) 大概率返回 nil"):
        if needle not in src_au:
            raise AssertionError("commonaudio_pcall.lua 缺少欢迎对话框段 %r"
                                 % needle)
    # os.clock（CPU 时间）不得再用于欢迎框 pending 超时判定
    if "os.clock()" in src_au:
        raise AssertionError(
            "commonaudio_pcall.lua 欢迎框 pending 超时应使用 os.time() 墙钟，"
            "不得用 os.clock()（空闲不推进）")

    pl = text_of("assets/resources/dabao/luapatch/patchlist.lua.txt")
    for needle in ('"3010/PassBuyPassBoxController"',
                   '"3020/CommonCombatSettlementController"',
                   'table.insert(patch3060, '
                   '"3020/CommonCombatSettlementController");'):
        if needle not in pl:
            raise AssertionError("PatchList.lua 缺少条目 %s" % needle)

    # tools 源文件与包内明文一致（不含 BOM 归一 CRLF）
    for rel, want in (
            ("tools/_lua_new/passbuypassbox.lua", p),
            ("tools/_cdn_lua/CommonCombatSettlementController.lua.lua", c)):
        with open(os.path.join(ROOT, rel), "rb") as fh:
            src = fh.read()
        if src.startswith(b"\xef\xbb\xbf"):
            src = src[3:]
        src = src.replace(b"\r\n", b"\n")
        eq(src.decode("utf-8"), want, "%s 与活跃包明文不一致" % rel)

    # 复核（2026-12-22）：防 Lua 热修调用的 C# API 名拼错漂移。meta_mem2.bin
    # 是仓库既有 metadata 符号表（.gitignore 忽略、本地存在时启用）：校验三份
    # 热修脚本引用的 CS 类型/方法/字段名逐个真实存在；缺符号表时跳过（不伪造）。
    meta_bin = os.path.join(ROOT, "tools", "meta_mem2.bin")
    if os.path.isfile(meta_bin):
        with open(meta_bin, "rb") as fh:
            meta_blob = fh.read()

        def _meta_has(tok):
            b = tok.encode("utf-8")
            return (b"\x00" + b + b"\x00" in meta_blob
                    or b"\x00" + b + b"\r" in meta_blob)

        api_tokens = (
            "GetCharacterDialog", "UpdateDialogText", "GetVoiceDialogCode",
            "GetVoiceCode", "GetAudioEventClass", "GetHomeAdjutantInfo",
            "RefreshGetAllBtnStatus", "RefreshListUI",
            "FindObjectsOfTypeAll", "FindObjectOfType", "FindObjectsOfType",
            "GetComponentInParent", "ClearTempTeamPosData",
            "ClearMissionActionData", "GotoScene", "PlayUI",
            "InitUIElements", "UnlockLevel", "GetDataById", "GetDataByIndex",
            "RequestGetBonus", "enumName", "audioName",
            "PassBuyPassBoxController", "PassOrderController",
            "PassOrderUserData", "CommonCombatSettlementController",
            "CommonAudioController", "HomeController",
            "HomeAdjutantController", "AdjutantInfo", "CommonController",
            "DeploymentBackgroundController", "RequestResult",
            "queuePerformance", "currentSelectedMissionInfo", "listMission",
            "listMissionInfo", "missionResult", "medal1", "medal2", "medal4",
            "isAutoMission", "campaign", "duplicate_type", "if_emergency",
        )
        missing_api = [t for t in api_tokens if not _meta_has(t)]
        if missing_api:
            raise AssertionError(
                "Lua 热修引用的 C# API 在 meta_mem2.bin 符号表中不存在（疑似拼错）：%r"
                % (missing_api,))
        # 三份热修脚本文本中出现的 CS.* 末段/关键字段名必须在符号表内
        for label, text in (("PassBuy", p), ("CommonCombatSettlement", c),
                            ("CommonAudio", au)):
            for tok in re.findall(r"\bCS\.(?:[A-Za-z_][A-Za-z0-9_]*\.)*"
                                  r"[A-Za-z_][A-Za-z0-9_]*", text or ""):
                for seg in tok.split(".")[1:]:
                    if len(seg) >= 4 and not _meta_has(seg):
                        raise AssertionError(
                            "%s 热修引用 %r（%s）不在符号表" % (label, seg, tok))

    # 清单条目与包体字节一致
    menv = UnityPy.load(os.path.join(ROOT, "server", "data", "cdn",
                                     "ResConfigLocal"))
    res_raw = None
    for o in menv.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            nm = o.read().m_Name
        except Exception:
            nm = None
        if nm == "ResData":
            res_raw = o.get_raw_data()
            break
    if res_raw is None:
        raise AssertionError("ResConfigLocal 里没有 ResData")
    _head, sc, lists, _enc, tail_offset = tm.parse(res_raw)
    _tail = res_raw[tail_offset:]
    # 固定第 17 轮独立复核的现有尾部快照；不代表已取得修改前原包。
    import hashlib
    eq(len(_tail), 17624, 'ResData 尾部长度')
    eq(hashlib.sha256(_tail).hexdigest(),
       '9cec71c0d36fc04eb9306e76acfb9d907a6901f1ce60a11bacd5b2e5c98aa38e',
       'ResData 尾部不得随 Lua 条目更新而变化')
    eq(str(sc.get("resVison")), "190324", "清单 resVison")
    hits = [(lst, it) for lst in ("Base", "Add") for it in lists[lst]
            if str(it.get("assetBundleName") or "") == "asset_textlpatch"]
    eq(len(hits), 1, "清单 asset_textlpatch 条目数")
    it = hits[0][1]
    eq(it.get("hashString"), "b8cda06cd1530368cc826d447442e1f7cd67f4f6",
       "asset_textlpatch.hashString")
    fh = tm.sha1_dashed(bundle)
    eq(it.get("fileHash"), fh, "asset_textlpatch.fileHash 与包体 SHA-1")
    eq(it.get("fileHashs"), [fh], "asset_textlpatch.fileHashs")
    size = os.path.getsize(bundle)
    eq(int(it.get("sizeOriginal") or -1), size,
       "asset_textlpatch.sizeOriginal 与包体大小")
    eq(int(it.get("sizeCompress") or -1), size,
       "asset_textlpatch.sizeCompress 与包体大小")
    eq(int(it.get("crc") or 0), 0, "asset_textlpatch.crc")
    with open(bundle, "rb") as fh:
        got_sha256 = hashlib.sha256(fh.read()).hexdigest()
    eq(got_sha256,
       "7f4342189619ea89b1b44780d9217d9d7f258356721a74571e2cf7918b987c88",
       "活跃 Lua 热修包 sha256（被意外改动？）")
    # 2026-12-24 复核：PatchList.lua 插入行行尾必须与相邻 table.insert 区
    # 一致（LF），不得混用 CRLF 行尾。
    pl_raw_lines = pl.splitlines(keepends=True)
    ln472 = next((ln for ln in pl_raw_lines if ln.startswith(
        "table.insert(patch3060, "
        '"3020/CommonCombatSettlementController")')), None)
    if ln472 is None:
        raise AssertionError("PatchList.lua 缺 patch3060 挂载行")
    if not ln472.endswith("\n") or ln472.endswith("\r\n"):
        raise AssertionError(
            "PatchList.lua 新增挂载行应按相邻 table.insert 区 LF 行尾：%r"
            % (ln472[-8:],))

    # fix-6 设备日志/清单断言：Lua 级行为用例（success 捕获解码→status=1/
    # bought/unlock_items；status=0→failed 标记可重试；未捕获请求对象→
    # invalid response；非 99 响应不抢 pending）由 tools/test_passbuy_response.lua
    # 覆盖；此处校验该 Lua 级测试存在、用例齐全，并从受约束的 Lua 子进程
    # 执行原夹具。指定运行时不可用时门禁失败，不回退到 standalone。
    lua_test = os.path.join(ROOT, "tools", "test_passbuy_response.lua")
    lua_runner = os.path.join(ROOT, "tools", "test_passbuy_response.py")
    for _p in (lua_test, lua_runner):
        if not os.path.isfile(_p):
            raise AssertionError("缺少 Lua 级 PassBuy 测试文件：%s" % _p)
    with open(lua_test, "rb") as fh:
        lua_src = fh.read().replace(b"\r\n", b"\n")
    for needle in (b"success_capture_and_callback_reads_real_response",
                   b"status0_failure_marks_not_bought_and_allows_retry",
                   b"callback_without_capture_never_treats_request_as_response",
                   b"non99_success_does_not_steal_pending_capture",
                   b"direct_helpers_and_remember_unlock_items",
                   b"unlock_uses_requested_period_and_current_account",
                   b"deferred_refresh_retries_without_crossing_period_or_account",
                   b"LUA_TEST_OK %d cases"):
        if needle not in lua_src:
            raise AssertionError("tools/test_passbuy_response.lua 缺用例/标记 %r"
                                 % (needle,))
    cp = active_scope().python("lua", capture_output=True, text=True,
                               encoding="utf-8", timeout=60)
    if cp.returncode != 0:
        raise AssertionError(
            "Lua 级 PassBuy 行为测试失败 rc=%s out=%r err=%r"
            % (cp.returncode, cp.stdout[-600:], cp.stderr[-600:]))
    elif "LUA_TEST_OK 10 cases" not in cp.stdout.splitlines():
        raise AssertionError("Lua 级 PassBuy 行为测试输出异常：%r"
                             % (cp.stdout[-400:],))


def t_v023_combine_core_user_info():
    """v0.2.2 第 5 批：Gun/combineGun 核心库存唯一真源 = user_info.core
    （L1 无 item 10 行）。旧实现去 item_with_user_info 找 item_id=="10" 恒得
    have=0，need>0 时静默拒绝却按 CheckONE 回明文 []，客户端本地 number+1
    显示成功、重登 Index/index 读回旧 number → 扩编结果不保存。

    断言：3★/2★ need>0 成功扣 user_info.core、number+1、副本移除且不写 item
    10 行；core 不足（0 / 小于 need）零变动且留痕，网关拒单 202；need==0
    （副本抵满）不读不扣核心（缺 core 键也不写 core）就成功扩编；
    锁定/在队副本跳过、副本装备解绑、满编 5 拒绝、_adjust_gun_hp 保持。"""
    import copy
    src = inspect.getsource(handlers.gun_combine)
    if "item_with_user_info" in src:
        raise AssertionError("gun_combine 函数体仍出现 item_with_user_info")
    if "_mindupdate_have" not in src or "_mindupdate_take" not in src:
        raise AssertionError("gun_combine 应走 _mindupdate_have/_mindupdate_take")
    if "Gun/combineGun" not in handlers.HANDLERS:
        raise AssertionError("Gun/combineGun 未注册")

    def build_l1(core, gun_id, dupes, target_number="3", keep_core=True,
                 item10_row=None):
        d = {"user_info": {"id": "42"}, "item_with_user_info": [],
             "gun_with_user_info": []}
        if item10_row is not None:
            # 复核（2026-12-24）：旧档可能已有 item_id=="10" 行，扩编流程
            # 既不读它也不改它（唯一真源是 user_info.core）。
            d["item_with_user_info"] = [copy.deepcopy(item10_row)]
        if keep_core:
            d["user_info"]["core"] = str(core)
        target = handlers._new_gun_row(d, gun_id)
        target.update({"id": "1001", "gun_id": str(gun_id),
                       "number": str(target_number), "gun_level": "90",
                       "life": "100", "is_locked": "0", "team_id": "0"})
        rows = [target]
        for i in range(dupes):
            r = handlers._new_gun_row(d, gun_id)
            r.update({"id": str(1002 + i), "gun_id": str(gun_id),
                      "number": "1", "gun_level": "1", "life": "50",
                      "is_locked": "0", "team_id": "0"})
            rows.append(r)
        d["gun_with_user_info"] = rows
        return d

    def gun_by_id(f, gid):
        for r in f.get("gun_with_user_info") or []:
            if str(r.get("id")) == str(gid):
                return r
        return None

    for bad in (None, {}, '1002', False, 0, 3):
        fixture = build_l1(100, 3, 1)
        with _TempL1(fixture) as t:
            eq(handlers.dispatch('Gun/combineGun', '42', {'gun_with_user_id': '1001', 'combine': bad}),
               {'_combine_error': 'bad-number'})
            eq(t.read(), fixture, '非法 combine 不得按纯核心扩编')

    # 改造调用同一私有扣料 helper；其中任一项不足时，必须在扣任何一项前返回。
    from handlers_impl import factory
    for core, shards in ((2, 10), (5, 3)):
        mod = build_l1(core, 3, 0)
        mod['item_with_user_info'] = [{'id': '77', 'item_id': '45', 'number': str(shards)}]
        with _TempL1(mod) as t, patch.object(factory, '_mindupdate_cost', return_value={10: 3, 45: 4}), \
                patch.object(factory, '_mindupdate_level_req', return_value=(1, 0)), \
                patch.object(factory, '_mindupdate_take', wraps=factory._mindupdate_take) as take:
            response = handlers.gun_mindupdate('42', {'gun_with_user_id': '1001'})
            eq(response['mindupdate'], 0)
            take.assert_not_called()
            eq(t.read(), mod, '任一材料不足时不改核心、碎片或枪行')

    # --- 3★：number=3（mult=2）吃 1 副本 → need=3；core 100→97
    with _TempL1(build_l1(100, 3, 1)) as t:
        resp = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]})
        eq(resp, [], "成功响应必须是明文 ack []")
        f = t.read()
        eq(f["user_info"]["core"], "97", "3★ need=3：core 100→97")
        eq(gun_by_id(f, "1001").get("number"), "4", "目标 number 3→4")
        eq(gun_by_id(f, "1002"), None, "副本 1002 移除")
        eq([it for it in f.get("item_with_user_info") or []
            if str(it.get("item_id")) == "10"], [], "不写/不依赖 item 10 行")
        log = (t.path.parent / "l1.changes.log").read_text(encoding="utf-8")
        if "star=3 cost=3 dupes=1" not in log:
            raise AssertionError("成功日志未记录 star/cost：%r" % log)

    # --- 既有 item 10 旧行存在：不读取、不修改（唯一真源 user_info.core）
    legacy_item10 = {"id": "8880001", "item_id": "10", "number": "7",
                     "last_recover_time": "123"}
    with _TempL1(build_l1(100, 3, 1, item10_row=legacy_item10)) as t:
        resp = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]})
        eq(resp, [], "有旧 item10 行时扩编仍成功回明文 []")
        f = t.read()
        eq(f["user_info"]["core"], "97", "核心扣 3 不依赖 item10 行")
        eq(gun_by_id(f, "1001").get("number"), "4", "目标 number 3→4")
        eq(gun_by_id(f, "1002"), None, "副本 1002 移除")
        rows10 = [it for it in f.get("item_with_user_info") or []
                  if str(it.get("item_id")) == "10"]
        eq(rows10, [legacy_item10],
           "既有 item 10 旧行必须原样保留（不读不改不删）")
    # core 不足且已有 item 10 旧行时，不得从旧行读取核心
    with _TempL1(build_l1(0, 3, 1, item10_row=legacy_item10)) as t:
        before = t.read()
        resp = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]})
        eq(resp, {'_combine_error': 'no-core'}, '旧 item10 行不作为核心来源')
        eq(t.read(), before, "core 不足时含 item10 旧行也零改动")

    # --- core == need 边界：恰好 3 核心，扩编后 core=0（不得误判不足/负值）
    with _TempL1(build_l1(3, 3, 1)) as t:
        resp = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]})
        eq(resp, [], "core==need 成功回明文 []")
        f = t.read()
        eq(f["user_info"]["core"], "0", "core==need 恰好扣到 0")
        eq(gun_by_id(f, "1001").get("number"), "4",
           "core==need number 3→4")
        eq(gun_by_id(f, "1002"), None, "core==need 副本 1002 移除")

    # --- 2★：number=3 吃 1 副本 → need=1；core 100→99
    with _TempL1(build_l1(100, 2, 1)) as t:
        resp = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]})
        eq(resp, [], "2★ 成功回 []")
        f = t.read()
        eq(f["user_info"]["core"], "99", "2★ need=1：core 100→99")
        eq(gun_by_id(f, "1001").get("number"), "4", "2★ number 3→4")
        eq(gun_by_id(f, "1002"), None, "2★ 副本移除")

    # 两个请求争用最后三核心。暂停首个预检后的事务入口，验证其他线程不能插队。
    import state, threading
    from concurrent.futures import ThreadPoolExecutor
    with _TempL1(build_l1(3, 3, 1)) as t:
        entered, resume = threading.Event(), threading.Event()
        mutate = state.mutate
        def paused(fn, note=''):
            entered.set()
            if not resume.wait(5):
                raise AssertionError('扩编事务等待超时')
            return mutate(fn, note)
        req = {'gun_with_user_id': '1001', 'combine': ['1002']}
        with patch.object(state, 'mutate', paused), patch.object(state, 'save', wraps=state.save) as save, \
                ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(handlers.gun_combine, '42', req)
            try:
                eq(entered.wait(5), True, '预检通过')
                if state._lock.acquire(blocking=False):
                    state._lock.release()
                    raise AssertionError('预检后事务前 L1 锁已释放')
                second = pool.submit(handlers.gun_combine, '42', req)
            finally:
                resume.set()
            eq([first.result(), second.result()], [[], {'_combine_error': 'no-core'}])
            eq(save.call_count, 1, '并发核心不足不重写')
        eq(t.read()['user_info']['core'], '0')
        log = (t.path.parent / 'l1.changes.log').read_text(encoding='utf-8')
        eq(log.count('Gun/combineGun gun='), 1)
        eq(log.count('核心不足'), 1)

    # --- core 不足（0 / 小于 need）：数据零变动 + 文件不重写 + 只留具体日志
    for core in (0, 2):
        with _TempL1(build_l1(core, 3, 1)) as t:
            before = t.read()
            before_bytes = t.path.read_bytes()
            before_mtime = t.path.stat().st_mtime_ns
            log_path = t.path.parent / "l1.changes.log"
            resp = handlers.gun_combine(
                "42", {"gun_with_user_id": "1001", "combine": ["1002"]})
            eq(resp, {'_combine_error': 'no-core'}, '核心不足不回成功 ACK')
            eq(t.read(), before, "核心不足不得改 number/副本/core")
            eq(t.path.read_bytes(), before_bytes,
               "核心不足不得重写 l1.json（文件字节零写入）")
            eq(t.path.stat().st_mtime_ns, before_mtime,
               "核心不足不得重写 l1.json（mtime 不变）")
            log = log_path.read_text(encoding="utf-8")
            if "核心不足" not in log:
                raise AssertionError("核心不足未留痕日志：%r" % log)
            want = "need=3 have=%d" % core
            if want not in log:
                raise AssertionError("日志缺 %r：%r" % (want, log))
            if "Gun/combineGun gun=" in log:
                raise AssertionError(
                    "核心不足拒绝不应追加 mutate 通用 note：%r" % log)

    # --- 坏档 core=Infinity：_mindupdate_have 安全回 0（不得 OverflowError），
    #     need>0 按核心不足零改动拒绝。
    from handlers_impl import factory as factory_mod
    eq(factory_mod._mindupdate_have(
        {"user_info": {"core": float("inf")}}, 10), 0,
       "_mindupdate_have 对 core=Infinity 安全回 0")
    d_inf = build_l1(0, 3, 1)
    d_inf["user_info"]["core"] = float("inf")
    with _TempL1(d_inf) as t:
        before_inf = t.read()
        resp_inf = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]})
        eq(resp_inf, {'_combine_error': 'no-core'}, 'core=Infinity 按核心不足拒绝')
        eq(t.read(), before_inf,
           "core=Infinity 拒绝时 number/副本/core 零改动")

    # --- need==0（2 副本抵满 mult=2）：core 不动，成功扩编并移除副本
    with _TempL1(build_l1(100, 3, 2)) as t:
        resp = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001",
                   "combine": ["1002", "1003"]})
        eq(resp, [], "need==0 成功回 []")
        f = t.read()
        eq(f["user_info"]["core"], "100", "need==0 时 core 不动")
        eq(gun_by_id(f, "1001").get("number"), "4", "need==0 number 3→4")
        eq(gun_by_id(f, "1002"), None, "副本 1002 移除")
        eq(gun_by_id(f, "1003"), None, "副本 1003 移除")

    # --- need==0 且 user_info 无 core 键：不读不扣，不在 user_info 写 core
    with _TempL1(build_l1(0, 3, 2, keep_core=False)) as t:
        resp = handlers.gun_combine(
            "42", {"gun_with_user_id": "1001",
                   "combine": ["1002", "1003"]})
        eq(resp, [], "缺 core 键但 need==0 仍成功回 []")
        f = t.read()
        if "core" in f["user_info"]:
            raise AssertionError("need==0 不应读取/写入 core：%r"
                                 % f["user_info"])
        eq(gun_by_id(f, "1001").get("number"), "4", "缺 core need==0 仍扩编")
        eq(gun_by_id(f, "1002"), None, "缺 core need==0 移除副本 1002")
        eq(gun_by_id(f, "1003"), None, "缺 core need==0 移除副本 1003")

    # --- need>0 且 user_info 缺失：拒绝路径不凭空建空 user_info
    d_noui = build_l1(100, 3, 1)
    d_noui.pop("user_info", None)
    with _TempL1(d_noui) as t:
        eq(handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]}), {'_combine_error': 'no-core'},
           "缺 user_info 的 need>0 应拒绝")
        f = t.read()
        if "user_info" in f:
            raise AssertionError("缺 user_info 拒绝路径不得凭空建空 user_info："
                                 "%r" % (f.get("user_info"),))
        eq(gun_by_id(f, "1001").get("number"), "3",
           "缺 user_info 拒绝不改目标 number")
        eq(gun_by_id(f, "1002") is not None, True,
           "缺 user_info 拒绝不移除副本")

    # --- 保持项（复核 4）：need==0 行为级不调用核心读/扣
    from handlers_impl import factory as factory_mod
    calls = []
    with _TempL1(build_l1(0, 3, 2, keep_core=False)) as t, \
            patch.object(factory_mod, "_mindupdate_have",
                         side_effect=lambda *a, **k: calls.append("have")), \
            patch.object(factory_mod, "_mindupdate_take",
                         side_effect=lambda *a, **k: calls.append("take")):
        eq(handlers.gun_combine(
            "42", {"gun_with_user_id": "1001",
                   "combine": ["1002", "1003"]}), [], "need==0 成功")
        eq(calls, [], "need==0 不得调用 _mindupdate_have/_mindupdate_take")

    # --- 锁定/在队副本跳过：仍按有效副本数算核心，锁定/在队行原样保留
    d_skip = build_l1(100, 3, 2)
    d_skip["gun_with_user_info"][1]["is_locked"] = "1"
    d_skip["gun_with_user_info"][2]["team_id"] = "2"
    with _TempL1(d_skip) as t:
        eq(handlers.gun_combine(
            "42", {"gun_with_user_id": "1001",
                   "combine": ["1002", "1003"]}), [],
           "只有锁定/在队副本时仍回 []")
        f = t.read()
        eq(f["user_info"]["core"], "94",
           "有效副本 0 → need=3×2=6，core 100→94")
        eq(gun_by_id(f, "1001").get("number"), "4", "跳过不可用副本仍扩编")
        eq(gun_by_id(f, "1002").get("is_locked"), "1", "锁定副本保留")
        eq(gun_by_id(f, "1003").get("team_id"), "2", "在队副本保留")
        log = (t.path.parent / "l1.changes.log").read_text(encoding="utf-8")
        if "跳过锁定副本 1002" not in log:
            raise AssertionError("未记录跳过锁定副本：%r" % log)
        if "跳过在队副本 1003" not in log:
            raise AssertionError("未记录跳过在队副本：%r" % log)

    # --- 副本装备解绑：消耗副本时 equipN 指向的装备 gun_with_user_id 归 0
    d_eq = build_l1(100, 3, 1)
    d_eq["gun_with_user_info"][1]["equip1"] = "9001"
    d_eq["equip_with_user_info"] = {
        "9001": {"id": "9001", "user_id": "42",
                 "gun_with_user_id": "1002", "equip_id": "1"}}
    with _TempL1(d_eq) as t:
        eq(handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]}), [],
           "带装备副本扩编成功")
        f = t.read()
        eq(str(f["equip_with_user_info"]["9001"].get("gun_with_user_id")),
           "0", "副本装备应解绑 gun_with_user_id=0")
        eq(gun_by_id(f, "1002"), None, "带装备副本仍移除")

    # 编制 4→5 需三份材料：两只不同副本抵两份，重复 ID 不得额外抵扣。
    with _TempL1(build_l1(100, 3, 3, target_number='4')) as t:
        eq(handlers.gun_combine('42', {'gun_with_user_id': '1001',
                                      'combine': ['1002', '1003', '1002']}), [])
        f = t.read()
        eq(gun_by_id(f, '1001')['number'], '5')
        eq(f['user_info']['core'], '97')
        eq([r['id'] for r in f['gun_with_user_info']], ['1001', '1004'])

    # --- 上限 5：number=5 满编拒绝，core/副本/目标零改动
    d_full = build_l1(100, 3, 1, target_number="5")
    with _TempL1(d_full) as t:
        before = t.read()
        eq(handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]}), {'_combine_error': 'full'},
           "满编不得回成功 ACK")
        eq(t.read(), before, "满编不得改 number/core/副本")
        log = (t.path.parent / "l1.changes.log").read_text(encoding="utf-8")
        if "已满编" not in log:
            raise AssertionError("满编未留痕日志：%r" % log)

    # 真网关 → dispatch → 生涯账本：所有拒单分支不得推进，成功仅记一次。
    request = {'gun_with_user_id': '1001', 'combine': ['1002']}
    d_level = build_l1(100, 3, 1)
    d_level['gun_with_user_info'][0]['gun_level'] = '1'
    default_error = '扩编失败，请重新选择人形'
    cases = [
        (build_l1(3, 3, 1), dict(request, combine=False), default_error, False),
        (build_l1(3, 3, 1), dict(request, gun_with_user_id='9999'), default_error, False),
        (build_l1(0, 3, 1), request, '替代核心不足', False),
        (build_l1(0, 3, 1, item10_row=legacy_item10), request, '替代核心不足', False),
        (d_inf, request, '替代核心不足', False),
        (d_noui, request, '替代核心不足', False),
        (d_full, request, '人形已满编', False),
        (d_level, request, '人形等级不足', False),
        (build_l1(100, 3, 3), dict(request, combine=['1002', '1003', '1004']), '扩编材料已变化', False),
        (build_l1(100, 3, 1), request, '扩编消耗配置缺失', True),
    ]
    from contextlib import nullcontext
    from handlers_impl import quest
    for fixture, req, error, missing_cost in cases:
        cost = patch.object(factory, '_combine_core_cost', return_value=0) if missing_cost else nullcontext()
        with (_isolated_player(fixture) as state, cost,
              patch.object(quest, '_career_snapshot', wraps=quest._career_snapshot) as career):
            before = state.L1_FILE.read_bytes()
            _gateway_request(state, 'Gun/combineGun', req, error)
            career.assert_not_called()
            eq(state.L1_FILE.read_bytes(), before, '网关拒单不动生涯、目标、材料或余额')
    with (_isolated_player(build_l1(3, 3, 1)) as state,
          patch.object(quest, '_career_snapshot', wraps=quest._career_snapshot) as career):
        _gateway_request(state, 'Gun/combineGun', request, ack=True)
        saved = state.load()
        eq(gun_by_id(saved, '1001')['number'], '4', '成功恰好 +1')
        eq(saved['_career_quests']['events']['combine_gun'], 1)
        _gateway_request(state, 'Gun/combineGun', request, '替代核心不足')
        eq(state.load(), saved, '竞态败单或重放不推进生涯')
        career.assert_called_once_with('combine_gun')

    # --- _adjust_gun_hp：扩编 number 3→4 后 life 按缺失血量比例调整
    d_hp = build_l1(100, 3, 1)
    old_gun = copy.deepcopy(d_hp["gun_with_user_info"][0])
    old_max = handlers._gun_max_hp(old_gun)
    with _TempL1(d_hp) as t:
        eq(handlers.gun_combine(
            "42", {"gun_with_user_id": "1001", "combine": ["1002"]}), [],
           "血量调整用例扩编成功")
        f = t.read()
        g_after = gun_by_id(f, "1001")
        new_max = handlers._gun_max_hp(g_after)
        expected_life = max(1, new_max - max(0, old_max - 100))
        eq(int(g_after.get("life")), expected_life,
           "扩编后 life 按新上限并保留已损失血量")
        if new_max > old_max:
            eq(expected_life > 100, True,
               "number+1 后 life 应随上限增加（>100）")


def t_v023_reinforce_team_capture():
    """v0.2.2 第 5 批：增援第二梯队不自动占领点位（1-2 反馈）。

    旧 Mission/reinforceTeam 只回当前战场态、不登记 spot_act_info 行 /
    team_spots / belong → 后继 Mission/teamMove 找不到源行 → Mission/endTurn
    占领结算看不到己方单位 → 点位不变蓝。

    断言（临时 L1 + 重置 _BATTLE + 临时 battle_state 路径 + 临时 cwd 收日志）：
      · mission 6 的 94 空行（己方已占机场 team_id=0 belong=1 无守军）调
        reinforceTeam(94, 2) 后 team_spots['2']=94、94 行 team_id=2 belong=1、
        响应行含 team_id=2 belong=1、不伪造 captured；battle_state 落盘；
      · mission_team_move 2 从 94→93：team_spots['2']=93、93 行 team_id=2、
        94 留空行；endTurn 响应 change_belong1 含 '93'（或 new_spot_change
        含 93），93 行/运行时归属=1、记 captured_spots；重复 endTurn 幂等；
      · 同点已有 team 1 行时复制模板行（enemy/ally/squad 等归零）、原行保留；
      · 已撤退梯队仍拒绝；Mission/reinforceSquad（枪队 id 非 team_id）与
        reinforceSangvisTeam/reinforceVehicle 不把 id 写进 team_spots / team 行。
    """
    import copy
    import json

    bmod, _smod = _battle_modules_a2()
    battle_dict = bmod._BATTLE
    saved_contents = copy.deepcopy(battle_dict)
    saved_attrs = []
    saved_smod_attrs = []
    logs = []

    def patch(name, value):
        saved_attrs.append((name, getattr(bmod, name)))
        setattr(bmod, name, value)

    def patch_smod(name, value):
        saved_smod_attrs.append((name, getattr(_smod, name)))
        setattr(_smod, name, value)

    def reset_battle6(spot94_team=0, owned=False):
        battle_dict.clear()
        battle_dict["mission_id"] = 6
        battle_dict["seed"] = 20261221
        rows = bmod._spot_act_rows(6)
        if owned:
            # 模拟「敌方机场已被清敌并占领」后的己方机场（真实 map_spots 初始
            # spot94 是 belong=3 + enemy_team_id=3；owned=False 保留真值）。
            for r in rows:
                if int(r.get("spot_id") or 0) == 94:
                    r.update({
                        "team_id": spot94_team,
                        "sangvis_team_id": 0,
                        "vehicle_with_user_id": 0,
                        "enemy_team_id": 0,
                        "enemy_instance_id": 0,
                        "boss_hp": 0,
                        "enemy_hp_percent": 0.0,
                        "enemy_ai": 0,
                        "enemy_ai_para": "",
                        "belong": 1,
                    })
        elif spot94_team:
            # 仅在真实敌情上叠加一个 team 行（用于敌方字段安全场景）
            for r in rows:
                if int(r.get("spot_id") or 0) == 94:
                    r["team_id"] = spot94_team
        bel = {}
        for sid, b, _typ, _route, _enemy, _pkg in bmod._map_spots(6):
            bel[int(sid)] = int(b)
        if owned:
            bel[94] = 1  # 先清敌并取得权威归属；部署类型由下方 5002 夹具提供。
        battle_dict.update({
            "spot_id": 94, "turn": 1, "ap": 6,
            "spot_act_info": rows, "belong": bel,
            "team_spots": ({"1": 94} if spot94_team == 1 else {}),
            "ally_instances": [], "mission_ally_spots": [],
            "ally_captured_spots": [], "move_log": [], "captured_spots": [],
            "pending_spot_change": [], "turn_ended": 0,
            "withdrawn_team_ids": [], "lost_team_ids": [],
            "enemy_turn_moves": {}, "enemy_patrol_goals": {},
            "enemy_patrol_progress": {}, "random_events_done": {},
            "enemy_kills": 0, "killed_enemy_teams": [], "hostages": [],
            "hostage_reported": False, "started": True, "had_teams": True,
            "win_settled": False, "win_spot_start_occupied": False,
            "win_spot_left": False, "type5_score": 0, "battle_gun_ids": [],
            "req_win_type_ids": [], "night_vision_spots": [], "fairy_cd": {},
            "result_sent": False, "last_result": None, "uid": "42",
            "daily_spot_id": 0, "daily_mission_id": 0, "daily_state_type": 0,
            "daily_cycle": 0, "support_limit": 0, "support_team_ids": [],
            "support_result": {}, "sangvis_spots": [], "squad_spots": [],
            "simulation_rewarded": False, "simulation_reward_mid": 0,
            "deploy_mission_id": 0, "friend_team_spots": {},
            "ally_ai_overrides": {}, "friend_team_ai": {},
            "gundie_num": 0, "mysquad_die_num": 0, "sangvisdie_num": 0,
        })
        return rows, bel

    def spot_rows(sid, team_id=None):
        out = []
        for r in battle_dict.get("spot_act_info") or []:
            if int(r.get("spot_id") or 0) != sid:
                continue
            if team_id is not None and int(r.get("team_id") or 0) != team_id:
                continue
            out.append(r)
        return out

    team1_gun = {"id": "101", "gun_id": "1", "team_id": "1", "ammo": "5", "mre": "10"}
    team2_gun = {"id": "102", "gun_id": "2", "team_id": "2", "ammo": "5", "mre": "10"}
    d = {"user_info": {"id": "42", "maxteam": "4"}, "item_with_user_info": [],
         "gun_with_user_info": [team1_gun, team2_gun], "explore_info": {},
         "mission_act_info": None}
    old_cwd = os.getcwd()
    try:
        with _TempL1(d) as t:
            os.chdir(str(t.path.parent))
            try:
                os.makedirs("logs", exist_ok=True)  # temp cwd 内收 endTurn diag
                state_path = t.path.parent / "battle_state.json"
                patch("_BATTLE_STATE_PATH", state_path)
                patch("_battle_settle_log", lambda *a, **k: logs.append(a))
                # companion 子模块 battle_settle 持有独立引用，需一并打桩。
                patch_smod("_battle_settle_log", lambda *a, **k: logs.append(a))
                real_map_spots = bmod._map_spots

                def deploy_map(mid):
                    if mid == 90021:
                        return [(10, 2, 2, '11', 700, 0), (11, 1, 3, '10,12', 0, 0),
                                (12, 3, 2, '11', 0, 0)]
                    return [(sid, belong, {92: 7, 93: 2, 94: 3}.get(int(sid), kind), route, enemy, pkg)
                            for sid, belong, kind, route, enemy, pkg in real_map_spots(mid)]

                # 两模块各持有引用；只置换部署/移动用的合成 5002 元数据，
                # 保留真实关卡点位、初始敌情及 route。
                patch('_map_spots', deploy_map)
                patch_smod('_map_spots', deploy_map)

                # --- 真实 mission 6 初始数据：spot94 是敌方机场（belong=3、
                # enemy_team_id=3、enemy_instance_id=94），不是己方空行。
                # reinforceTeam(94,2) 必须拒绝：不得复用敌行、不得偷敌字段、
                # 不得把 belong 强行改成 1，敌实例 94 仍在 94。
                reset_battle6(0, owned=False)
                before_bad = copy.deepcopy(battle_dict)
                for bad in (None, [], 'x'):
                    reply = handlers.mission_reinforce_team('42', bad)
                    eq(set(reply), {'spot_act_info', 'ap', 'type5_score'}, '坏请求响应键')
                    eq(battle_dict, before_bad, '坏请求不登记梯队或改归属')
                    eq(t.read(), d, '坏请求不补给')
                real94 = copy.deepcopy(spot_rows(94))
                eq(len(real94), 1, "真实初始 94 行数")
                eq(int(real94[0].get("belong") or 0), 3, "真实 94 belong=3")
                eq(int(real94[0].get("enemy_team_id") or 0), 3,
                   "真实 94 enemy_team_id=3")
                eq(int(real94[0].get("enemy_instance_id") or 0), 94,
                   "真实 94 enemy_instance_id=94")
                enemy_before = copy.deepcopy(spot_rows(94))
                snapshot_rows = copy.deepcopy(battle_dict.get("spot_act_info"))
                ap_before = bmod._battle_ap_max()
                resp_bad = handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2})
                eq(set(resp_bad.keys()) >= {"spot_act_info", "ap",
                                            "type5_score"}, True,
                   "非己方点拒绝仍保持响应形状")
                eq(spot_rows(94, 2), [],
                   "敌方点不得出现 team_id=2 行（不复用敌行）")
                eq(spot_rows(94), enemy_before,
                   "敌方 94 行/敌字段原样不动")
                eq("2" in (battle_dict.get("team_spots") or {}), False,
                   "拒绝登记 team_spots['2']")
                eq((battle_dict.get("belong") or {}).get(94), 3,
                   "拒绝后 _battle_belong()[94] 仍为 3")
                eq(battle_dict.get("spot_act_info"), snapshot_rows,
                   "拒绝时 spot_act_info 零改动")
                eq(bmod._battle_ap_max(), ap_before,
                   "拒绝时不改 AP 上限")
                eq(94 in (battle_dict.get("captured_spots") or []), False,
                   "拒绝时不伪造 captured")
                emap = bmod._enemy_instance_map(6)
                if "94" not in emap:
                    raise AssertionError("敌实例 94 从 enemy_instance_map 消失")
                eq(int(emap["94"].get("spot_id") or 0), 94,
                   "敌实例 94 仍留在点位 94")
                _rej_log = t.path.parent / "l1.changes.log"
                eq(_rej_log.exists(), False,
                   "非己方落点拒绝不得写 l1.changes.log 副作用")
                # 敌方 AI 不被增援逻辑破坏：真实 mission 6 执行一次敌回合移动
                moves6 = handlers._enemy_move_turn(
                    6, "Mission/startEnemyTurn")
                if not isinstance(moves6, list):
                    raise AssertionError("mission 6 enemy_move 应为 list：%r"
                                         % (moves6,))
                for mv in moves6:
                    if not isinstance(mv, dict) or not set(mv.keys()) >= {
                            "enemy_instance_id", "enemy_team_id",
                            "from_spot_id", "to_spot_id", "hp_percent",
                            "hostage_id", "hostage_hp",
                            "squad_instance_id"}:
                        raise AssertionError("enemy_move 元素缺键：%r" % (mv,))

                # 复核（非空跑）：构造敌方 101 确实会移动一格的场景，先增援
                # 登记 team 2 到己方点 11，再跑一次敌回合移动，断言敌方实例
                # 10 从 10 走到 11（撞己方梯队点）且增援行/team_spots 仍在。
                reset_battle6(0, owned=False)
                rows_mv = [
                    _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
                    _enemy_test_row(11, belong=1, hp_percent=0.75),
                    _enemy_test_row(12, belong=3),
                ]
                battle_dict.update({
                    "mission_id": 90021, "seed": 1, "turn": 1, "spot_id": 11,
                    "spot_act_info": rows_mv,
                    "belong": {10: 2, 11: 1, 12: 3},
                    "team_spots": {}, "enemy_turn_moves": {},
                    "enemy_patrol_goals": {}, "enemy_patrol_progress": {},
                    "ally_instances": [], "ally_captured_spots": [],
                    "captured_spots": [], "pending_spot_change": [],
                })
                # 复核（2026-12-23）：以下 4 个 bmod 桩用 unittest.mock.patch.object
                # 的上下文管理器，异常时也会自动还原 bmod 属性；_BATTLE_STATE_PATH /
                # _battle_settle_log 由本测试的 patch() 登记到 saved_attrs，在
                # finally 里恢复。二者合起来保证中途失败不留全局属性。
                _mock_patch = globals()["patch"]
                with _mock_patch.object(bmod, "_map_spot_routes",
                                        lambda m: {10: {11}, 11: {10, 12},
                                                   12: {11}}), \
                        _mock_patch.object(bmod, "_enemy_team_ai",
                                           lambda tid: (101, "10,11")
                                           if int(tid) == 700 else (0, "")), \
                        _mock_patch.object(bmod, "_enemy_team_if_stay",
                                           lambda tid: 0), \
                        _mock_patch.object(bmod, "_mission_enemy_ai_type",
                                           lambda m: 1):
                    resp_mv = handlers.mission_reinforce_team(
                        "42", {"spot_id": 11, "team_id": 2})
                    eq(set(resp_mv.keys()) >= {"spot_act_info", "ap",
                                               "type5_score"}, True,
                       "敌方移动场景增援保持响应形状")
                    eq(battle_dict.get("team_spots"), {"2": 11},
                       "敌方移动场景增援登记 team_spots['2']=11")
                    eq(int(spot_rows(11, 2)[0].get("team_id") or 0), 2,
                       "敌方移动场景增援行 team_id=2")
                    eq(float(spot_rows(11, 2)[0].get("hp_percent") or 0.0),
                       0.0, "复用空行登记增援时应重置残留 hp_percent=0.0")
                    moves_mv = handlers._enemy_move_turn(
                        90021, "Mission/startEnemyTurn")
                    eq([(m.get("enemy_instance_id"),
                         m.get("from_spot_id"), m.get("to_spot_id"))
                        for m in moves_mv if isinstance(m, dict)],
                       [(10, 10, 11)],
                       "敌方 AI 在增援登记后实际走一格（非空跑）")
                    eq(int(spot_rows(11, 2)[0].get("team_id") or 0), 2,
                       "敌方撞点后增援 team 2 行仍在")
                    eq(int(spot_rows(11)[0].get("enemy_team_id") or 0), 700,
                       "敌方实例 10 并入目标点 11")
                    eq(int(spot_rows(11)[0].get("enemy_instance_id") or 0),
                       10, "目标点 11 enemy_instance_id=10")
                    eq((battle_dict.get("belong") or {}).get(11), 1,
                       "敌方撞点不改己方点运行时归属")
                    eq(battle_dict['enemy_turn_moves'], {'10': {'from': 10, 'to': 11}})
                    saved_collision = json.loads(state_path.read_text(encoding='utf-8'))
                    eq(saved_collision['enemy_turn_moves'], battle_dict['enemy_turn_moves'])
                    eq(saved_collision['team_spots'], {'2': 11})
                    contact, = [row for row in saved_collision['spot_act_info'] if int(row['spot_id']) == 11]
                    eq((contact['team_id'], contact['enemy_instance_id']), (2, 10), '触战双方同点落盘')

                # --- 中立未占点 93（静态 belong=3、无敌人）：不得绕过占领规则
                # 把 belong 写成 1 / 记 captured / 抬高 AP。
                reset_battle6(0, owned=False)
                row93_before = copy.deepcopy(spot_rows(93))
                snap93 = copy.deepcopy(battle_dict.get("spot_act_info"))
                ap93 = bmod._battle_ap_max()
                resp93 = handlers.mission_reinforce_team(
                    "42", {"spot_id": 93, "team_id": 2})
                eq(set(resp93.keys()) >= {"spot_act_info", "ap",
                                          "type5_score"}, True,
                   "中立点拒绝仍保持响应形状")
                eq(spot_rows(93, 2), [], "中立点不得被登记 team_id=2")
                eq(spot_rows(93), row93_before, "中立点行原样不动（belong 仍 3）")
                eq(int(spot_rows(93)[0].get("belong") or 0), 3,
                   "中立点 belong 不得被强行置 1")
                eq((battle_dict.get("belong") or {}).get(93), 3,
                   "_battle_belong()[93] 仍为 3")
                eq("2" in (battle_dict.get("team_spots") or {}), False,
                   "中立点不写 team_spots['2']")
                eq(bmod._battle_ap_max(), ap93, "中立点拒绝不改 AP 上限")
                eq(93 in (battle_dict.get("captured_spots") or []), False,
                   "中立点拒绝不伪造 captured")
                eq(battle_dict.get("spot_act_info"), snap93,
                   "中立点拒绝 spot_act_info 零改动")
                resp93_end = handlers.mission_end_turn("42", {})
                cb93 = resp93_end.get("change_belong1") or {}
                eq("93" in cb93, False,
                   "中立点 endTurn 不得出现已在无队伍时变蓝的 93")
                eq(int(spot_rows(93)[0].get("belong") or 0), 3,
                   "endTurn 后中立 93 仍 belong=3")

                # --- 主场景：94 模拟清敌后的己方已占空机场（team_id=0 belong=1）
                reset_battle6(0, owned=True)
                row94 = spot_rows(94)
                eq(len(row94), 1, "初始 94 行数")
                eq(int(row94[0].get("team_id") or 0), 0, "94 初始空行")
                eq(int(row94[0].get("belong") or 0), 1, "94 初始己方归属")
                eq(int(row94[0].get("enemy_team_id") or 0), 0, "94 无守军")
                eq(battle_dict['belong'][94], 1, '正向部署须有权威我方归属')

                before_bad = copy.deepcopy(battle_dict)
                before_supply = t.read()
                persisted_paths = (t.path, t.path.parent / 'l1.changes.log', state_path)

                def persisted_bytes():
                    return [(p.read_bytes(), p.stat().st_mtime_ns) if p.exists() else None
                            for p in persisted_paths]

                before_files = persisted_bytes()
                # 保留旧蓝行/权威 3 冲突，和权威我方但非部署 type2 两个独立反例。
                for denied_spot in (94, 93):
                    reset_battle6(0, owned=True)
                    spot_rows(denied_spot)[0]['belong'] = 1
                    battle_dict['belong'][denied_spot] = 3 if denied_spot == 94 else 1
                    denied = copy.deepcopy(battle_dict)
                    handlers.mission_reinforce_team('42', {'spot_id': denied_spot, 'team_id': 2})
                    eq(battle_dict, denied, '旧蓝行不能覆盖权威归属，普通地格不能部署')
                    eq(persisted_bytes(), before_files, '不合法部署零写入')
                reset_battle6(0, owned=True)
                for field in ('team_id', 'person_id', 'spot_id', 'spot'):
                    for value in (None, '', 0, -1, 'x', True, False, 1e309, 2.9, 94.5, 2**32, 3):
                        req = dict(team_id=2, person_id='2', spot_id=94, spot='94')
                        req[field] = value
                        reply = handlers.mission_reinforce_team('42', req)
                        eq(set(reply), {'spot_act_info', 'ap', 'type5_score'}, '非法增援响应键')
                        eq(battle_dict, before_bad, '非法增援不得登记或改归属 %r' % req)
                        eq(t.read(), before_supply, '非法增援不得补给')
                        eq(persisted_bytes(), before_files, '别名冲突或类型非法不得写 L1、日志或战斗持久态')

                # 可被协议解码不代表该槽已解锁且有真实编成。
                for team in (3, 5, 2147483647):
                    reply = handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': team})
                    eq(reply['spot_act_info'], before_bad['spot_act_info'], '幽灵队不出现点位行')
                    eq(battle_dict, before_bad, '无编成、未解锁或越界的队号不得登记')
                    eq(persisted_bytes(), before_files, '幽灵队拒绝不写文件')

                # 冷态/异常容器下，合法编成请求敌方点也不能初始化归属账本。
                for bad_rows in (None, 17, {'row': {}}, [None]):
                    reset_battle6(0, owned=False)
                    battle_dict.pop('belong')
                    battle_dict['spot_act_info'] = bad_rows
                    cold = copy.deepcopy(battle_dict)
                    handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': 2})
                    eq(battle_dict, cold, '冷态拒绝不初始化归属或点位账本')
                    eq(persisted_bytes(), before_files, '冷态拒绝不写文件')
                reset_battle6(0, owned=True)

                # 非法负 team_id：不得写入 team_id=-1/team_spots['-1']
                snap_neg = copy.deepcopy(battle_dict.get("spot_act_info"))
                resp_neg = handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": -1})
                eq(set(resp_neg.keys()) >= {"spot_act_info", "ap",
                                            "type5_score"}, True,
                   "负 team_id 仍保持响应形状")
                eq("-1" in (battle_dict.get("team_spots") or {}), False,
                   "负 team_id 不得写入 team_spots")
                eq(spot_rows(94, -1), [], "负 team_id 不得写点位行")
                eq(battle_dict.get("spot_act_info"), snap_neg,
                   "负 team_id 不改点位行")

                # 已撤退梯队仍按原口径拒绝、不登记；无效点位也不能绕过撤退表
                # 把合法 tid 清零（HEAD 口径：已撤退一律 {}）。
                battle_dict["withdrawn_team_ids"] = [5]
                snap_withdrawn = copy.deepcopy(battle_dict)
                for req_w in ({"spot_id": 94, "team_id": 5},
                              {"spot_id": 94, "person_id": 5},
                              {"team_id": 5}, {"person_id": 5},
                              {"team_id": 5, "spot_id": 0},
                              {"person_id": 5, "spot": "0"},
                              {"team_id": 5, "spot_id": "bad"},
                              {"person_id": 5, "spot_id": 9999}):
                    eq(handlers.mission_reinforce_team("42", req_w), {},
                       "已撤退梯队必须返回 {}（含无效点位/队号别名）：%r" % (req_w,))
                eq(battle_dict, snap_withdrawn,
                   "已撤退梯队拒绝不得改战场账本")
                eq(t.read(), before_supply, "已撤退梯队拒绝不得补给")
                # 未撤退的非法/缺失点位：回战场态形状，但不登记、不补给。
                for req_bad_spot in ({"team_id": 2},
                                     {"team_id": 2, "spot_id": 0},
                                     {"team_id": 2, "spot_id": 9999},
                                     {"person_id": 2, "spot": "bad"}):
                    reply_bad = handlers.mission_reinforce_team("42", req_bad_spot)
                    eq(set(reply_bad), {'spot_act_info', 'ap', 'type5_score'},
                       "未撤退非法点位保持响应形状：%r" % (req_bad_spot,))
                    eq(battle_dict, snap_withdrawn,
                       "非法点位不得登记或改账本：%r" % (req_bad_spot,))
                eq(t.read(), before_supply, "非法点位不得补给")
                battle_dict["withdrawn_team_ids"] = []
                # 未撤退合法点位两种队号别名均可正常登记（对照）。
                reset_battle6(0, owned=True)
                eq(set(handlers.mission_reinforce_team(
                    "42", {"team_id": 2, "spot_id": 94})
                   ) >= {"spot_act_info", "ap", "type5_score"}, True,
                   "未撤退 team_id+spot_id 合法增援保持响应形状")
                eq(battle_dict.get("team_spots", {}).get("2"), 94,
                   "未撤退 team_id+spot_id 应登记 team_spots['2']=94")
                eq(len(spot_rows(94, 2)), 1, "未撤退 team_id+spot_id 应写一条点位行")
                reset_battle6(0, owned=True)
                eq(set(handlers.mission_reinforce_team(
                    "42", {"person_id": 2, "spot": 94})
                   ) >= {"spot_act_info", "ap", "type5_score"}, True,
                   "未撤退 person_id+spot 合法增援保持响应形状")
                eq(battle_dict.get("team_spots", {}).get("2"), 94,
                   "未撤退 person_id+spot 应登记 team_spots['2']=94")
                eq(len(spot_rows(94, 2)), 1, "未撤退 person_id+spot 应写一条点位行")
                reset_battle6(0, owned=True)

                resp = handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2})
                eq(set(resp.keys()) >= {"spot_act_info", "ap", "type5_score"},
                   True, "reinforceTeam 保持原响应形状")
                eq(battle_dict.get("team_spots", {}).get("2"), 94,
                   "_BATTLE.team_spots['2']==94")
                r94 = spot_rows(94)
                eq(len([r for r in r94 if int(r.get("team_id") or 0) == 2]),
                   1, "spot 94 出现一条 team_id=2 行")
                r94_t2 = spot_rows(94, 2)[0]
                eq(int(r94_t2.get("belong") or 0), 1, "spot 94 行 belong=1")
                resp_r94 = [r for r in resp.get("spot_act_info") or []
                            if int(r.get("spot_id") or 0) == 94
                            and int(r.get("team_id") or 0) == 2]
                eq(len(resp_r94), 1, "响应行含 spot 94 team_id=2")
                eq(int(resp_r94[0].get("belong") or 0), 1, "响应行 belong=1")
                eq((battle_dict.get("belong") or {}).get(94), 1,
                   "_battle_belong()[94]=1")
                eq(94 in (battle_dict.get("captured_spots") or []), False,
                   "不伪造 captured 变更（落点原本 belong 1）")
                # 战斗态持久化（非 L1 玩家字段）：battle_state.json 已写
                eq(state_path.exists(), True,
                   "_persist_battle 应写 battle_state")
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                eq(saved.get("team_spots", {}).get("2"), 94,
                   "持久化 battle_state 含 team_spots['2']=94")
                # L1 玩家字段不被增援登记改动（只有标准 mission_act_info 落盘）
                f = t.read()
                eq(f.get("user_info"), d["user_info"],
                   "reinforceTeam 不改 user_info")
                eq(f.get("gun_with_user_info"), [team1_gun, team2_gun],
                   "满补给梯队增援不改 gun 行")
                eq(f.get("mission_act_info"), None,
                   "非续战持久化模式 mission_act_info=null")
                _log_file = t.path.parent / "l1.changes.log"
                _log_txt = (_log_file.read_text(encoding="utf-8")
                            if _log_file.exists() else "")
                eq("deploy supply" in _log_txt, False,
                   "已满补给时 reinforceTeam 不得触发 deploy supply 写入")

                # --- 分支 2：同 team_id 再次增援（重复请求）复用同一行幂等
                import state as fixture_state
                spent = dict(team2_gun, ammo='4', mre='9')
                fixture_state.mutate(lambda d: d['gun_with_user_info'].__setitem__(1, dict(spent)), 'fixture: spent')
                spot_rows(94, 2)[0]['hp_percent'] = 0.9
                bmod._persist_battle()  # 模拟伤害已在前一条战斗操作落盘
                r94_before_repeat = copy.deepcopy(spot_rows(94))
                before_repeat = persisted_bytes()
                resp_repeat = handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2})
                eq(set(resp_repeat.keys()) >= {"spot_act_info", "ap",
                                               "type5_score"}, True,
                   "重复 reinforceTeam 保持响应形状")
                eq(spot_rows(94, 2), [r for r in r94_before_repeat
                                      if int(r.get("team_id") or 0) == 2],
                   "重复请求复用 team 2 行，不新增/不改行")
                eq(len(spot_rows(94)), len(r94_before_repeat),
                   "重复请求不增加 94 行数")
                eq(battle_dict.get("team_spots", {}).get("2"), 94,
                   "重复请求 team_spots['2'] 仍 94")
                for snapshot in (resp_repeat, json.loads(state_path.read_text(encoding='utf-8'))):
                    eq([r for r in snapshot['spot_act_info'] if int(r['spot_id']) == 94
                        and int(r.get('team_id') or 0) == 2], spot_rows(94, 2),
                       '增援响应与持久化行均保留运行态血量')
                eq(t.read()['gun_with_user_info'], [team1_gun, spent], '重复增援不免费补给')
                eq(persisted_bytes(), before_repeat, '同点重放不写战斗态、L1 或日志')
                reset_battle6(0, owned=True)
                handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': 2})
                eq(t.read()['gun_with_user_info'], [team1_gun, team2_gun], '首次增援正常补给')

                # 真正并发争同一梯队：暂停第一请求的补给，确认事务锁未释放。
                import threading
                for second_spot in (94, 92):
                    reset_battle6(0, owned=True)
                    battle_dict['belong'][92] = 1
                    spot_rows(92)[0]['belong'] = 1
                    fixture_state.mutate(lambda data: data['gun_with_user_info'].__setitem__(1, dict(spent)),
                                         'fixture: spent before concurrent reinforcement')
                    entered, resume, second_started = threading.Event(), threading.Event(), threading.Event()
                    original_supply = _smod._supply_deployed_teams

                    def held_supply(ids):
                        entered.set()
                        if not resume.wait(5):
                            raise AssertionError('并发增援补给同步超时')
                        return original_supply(ids)

                    def second_request():
                        second_started.set()
                        return handlers.mission_reinforce_team('42', {'team_id': 2, 'spot_id': second_spot})

                    with (_mock_patch.object(_smod, '_supply_deployed_teams', side_effect=held_supply) as supply,
                          _mock_patch.object(_smod, '_persist_battle', wraps=_smod._persist_battle) as persist,
                          ThreadPoolExecutor(2) as pool):
                        first = pool.submit(handlers.mission_reinforce_team, '42', {'team_id': 2, 'spot_id': 94})
                        try:
                            eq(entered.wait(5), True, '先行增援已进入补给')
                            if fixture_state._lock.acquire(blocking=False):
                                fixture_state._lock.release()
                                raise AssertionError('增援登记到补给必须持有同一把锁')
                            second = pool.submit(second_request)
                            eq(second_started.wait(5), True, '第二请求进入竞争')
                        finally:
                            resume.set()
                        for future in (first, second):
                            eq(len([r for r in future.result(timeout=5)['spot_act_info'] if r.get('team_id') == 2]), 1)
                        supply.assert_called_once_with([2])
                        persist.assert_called_once()
                    eq(battle_dict['team_spots'], {'2': 94})
                    eq(json.loads(state_path.read_text(encoding='utf-8'))['team_spots'], {'2': 94})
                    eq(t.read()['gun_with_user_info'], [team1_gun, team2_gun])

                # 位置账本已知同点但缺实体：可恢复并参与真实移动和占领，不按新部署补给。
                reset_battle6(0, owned=True)
                battle_dict['team_spots'] = {'2': 94}
                fixture_state.mutate(lambda data: data['gun_with_user_info'].__setitem__(1, dict(spent)),
                                     'fixture: spent before entity repair')
                before_repair = persisted_bytes()
                with _mock_patch.object(_smod, '_supply_deployed_teams', wraps=_smod._supply_deployed_teams) as supply:
                    repaired = handlers.mission_reinforce_team('42', {'team_id': 2, 'spot_id': 94})
                    eq([r for r in repaired['spot_act_info'] if r.get('team_id') == 2], spot_rows(94, 2))
                    eq(len(spot_rows(94, 2)), 1, '账本同点恢复恰好一个实体')
                    eq(t.path.read_bytes(), before_repair[0][0], '恢复允许战斗态持久化及日志，不改玩家档内容')
                    eq(json.loads(state_path.read_text(encoding='utf-8'))['team_spots'], {'2': 94})
                    supply.assert_not_called()
                eq(t.read()['gun_with_user_info'], [team1_gun, spent])
                handlers.mission_team_move('42', {'person_type': 1, 'person_id': 2,
                                                     'from_spot_id': 94, 'to_spot_id': 93, 'move_type': 1})
                eq(battle_dict['team_spots'], {'2': 93})
                eq(battle_dict['belong'][93], 3, '驻守不等于占领')
                handlers.mission_end_turn('42', {})
                eq(battle_dict['belong'][93], 1)
                eq(93 in battle_dict['captured_spots'], True)
                eq(t.read()['gun_with_user_info'], [team1_gun, spent], '恢复及移动占领不重补给')
                fixture_state.mutate(lambda data: data['gun_with_user_info'].__setitem__(1, dict(team2_gun)),
                                     'fixture: reset supply for next independent scenario')

                # --- 复核（2026-12-22）：先有同 tid 行又有同点 team_id==0 空行
                # 时，重复增援不得先占用空行而留下两条 team_id=2 重复队行。
                reset_battle6(0, owned=True)
                for r in battle_dict.get("spot_act_info") or []:
                    if int(r.get("spot_id") or 0) == 94:
                        r["team_id"] = 1
                battle_dict["team_spots"] = {"1": 94}
                eq(handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2}) is not None, True,
                   "同点 team1 + 增援 team2 应返回响应")
                eq(len(spot_rows(94, 2)), 1, "增援后 spot 94 初次 1 条 team2 行")
                eq(len(spot_rows(94)), 2, "spot 94 共 2 行（team1+team2）")
                handlers.mission_team_move("42", {
                    "person_type": 1, "person_id": 1,
                    "from_spot_id": 94, "to_spot_id": 93, "move_type": 1})
                eq(battle_dict.get("team_spots", {}).get("1"), 93,
                   "team1 移动到 93")
                eq(len(spot_rows(94, 0)), 1,
                   "teamMove 后出发点 94 留 1 条 team_id=0 空行")
                eq(len(spot_rows(94, 2)), 1,
                   "teamMove 后 spot 94 仍有既有 team2 行")
                eq(len(spot_rows(94)), 2, "teamMove 后 spot 94 仍 2 行")
                eq(handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2}) is not None, True,
                   "空行+同 tid 行并存时再次增援返回响应")
                eq(len(spot_rows(94, 2)), 1,
                   "再次增援必须复用同 tid 行，不得产生重复 team2 行")
                eq(len(spot_rows(94, 0)), 1,
                   "空行未被误占用仍 1 条 team_id=0")
                eq(len(spot_rows(94)), 2,
                   "再次增援后 spot 94 行数仍 2（无双产物）")
                eq(battle_dict.get("team_spots", {}).get("2"), 94,
                   "再次增援 team_spots['2']=94")
                # 历史坏档同点已有两条 team_id=2 行：增援后收敛为 1 条队伍行
                reset_battle6(0, owned=True)
                base94 = next(r for r in battle_dict.get("spot_act_info") or []
                              if int(r.get("spot_id") or 0) == 94)
                dup94 = copy.deepcopy(base94)
                base94["team_id"] = 2
                dup94["team_id"] = 2
                battle_dict["spot_act_info"].append(dup94)
                eq(len(spot_rows(94, 2)), 2, "构造同点两条重复 team2 行")
                eq(handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2}) is not None, True,
                   "历史重复队行场景增援返回响应")
                eq(len(spot_rows(94, 2)), 1,
                   "历史重复 team_id=2 行增援后收敛为 1 条")
                eq(len(spot_rows(94)), 2,
                   "历史重复队行场景 spot 94 行数仍 2")

                # --- 复核（2026-12-22）：空行复用（team_id==0 且无敌方单位）
                # 必须与模板同口径归零残留敌方字段（旧实现只 setdefault 保留）。
                reset_battle6(0, owned=True)
                for r in battle_dict.get("spot_act_info") or []:
                    if int(r.get("spot_id") or 0) == 94:
                        r.update({"enemy_team_id": 0, "enemy_instance_id": 0,
                                  "enemy_ai": 101, "enemy_ai_para": "10,11",
                                  "boss_hp": 50, "enemy_hp_percent": 0.7,
                                  "supply_count": 2, "fix_count": 3})
                resp_st = handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2})
                eq(set(resp_st.keys()) >= {"spot_act_info", "ap",
                                           "type5_score"}, True,
                   "空行残留敌方字段场景保持响应形状")
                st_rows = spot_rows(94, 2)
                eq(len(st_rows), 1, "空行复用后出现 1 条 team2 行")
                r_st = st_rows[0]
                eq(int(r_st.get("enemy_team_id") or 0), 0,
                   "复用空行 enemy_team_id=0")
                eq(int(r_st.get("enemy_instance_id") or 0), 0,
                   "复用空行 enemy_instance_id=0")
                eq(int(r_st.get("enemy_ai") or 0), 0,
                   "复用空行残留 enemy_ai 归零")
                eq(str(r_st.get("enemy_ai_para") or ""), "",
                   "复用空行残留 enemy_ai_para 归零")
                eq(int(r_st.get("boss_hp") or 0), 0,
                   "复用空行残留 boss_hp 归零")
                eq(float(r_st.get("enemy_hp_percent") or 0.0), 0.0,
                   "复用空行残留 enemy_hp_percent 归零")
                eq(int(r_st.get("supply_count") or 0), 0,
                   "复用空行残留 supply_count 归零")
                eq(int(r_st.get("fix_count") or 0), 0,
                   "复用空行残留 fix_count 归零")

                # --- teamMove 2: 94 → 93（相邻中立点）
                spot_rows(94, 2)[0]["hp_percent"] = 0.9
                rows_before_move = len(battle_dict.get("spot_act_info") or [])
                resp_move = handlers.mission_team_move("42", {
                    "person_type": 1, "person_id": 2,
                    "from_spot_id": 94, "to_spot_id": 93, "move_type": 1})
                eq(isinstance(resp_move, dict), True, "teamMove 返回 dict")
                eq(battle_dict.get("team_spots", {}).get("2"), 93,
                   "移动后 team_spots['2']=93")
                r93_m = spot_rows(93, 2)
                eq(len(r93_m), 1, "移动后 spot 93 出现 team_id=2 行")
                eq(int(r93_m[0].get("team_id") or 0), 2, "spot 93 行 team_id=2")
                eq(int(r93_m[0].get("enemy_team_id") or 0), 0,
                   "spot 93 行无守军")
                eq(spot_rows(94, 0)[0].get("belong"), 1,
                   "出发点 94 留空行且 belong 仍 1")
                eq(float(spot_rows(94, 0)[0].get("hp_percent") or 0.0), 0.0,
                   "移动出发点空行 hp_percent 必须清零")
                eq(len(battle_dict.get("spot_act_info") or []),
                   rows_before_move, "移动后 spot_act_info 行数不丢")

                # --- endTurn：93 非 1→1 占领下发 + 行归属变 1
                resp_end = handlers.mission_end_turn("42", {})
                cb1 = resp_end.get("change_belong1")
                has_cb1 = isinstance(cb1, dict) and "93" in cb1
                nsc = resp_end.get("new_spot_change")
                has_nsc = False
                if isinstance(nsc, str) and nsc:
                    for row in json.loads(nsc):
                        if int((row or {}).get("spot_id") or 0) == 93 and int(row.get('belong') or 0) == 1:
                            has_nsc = True
                if not (has_cb1 or has_nsc):
                    raise AssertionError(
                        "endTurn 未下发 93 的占领变化：change_belong1=%r "
                        "new_spot_change=%r" % (cb1, nsc))
                if has_cb1:
                    eq(int(cb1["93"]), 1, "change_belong1['93']=1")
                r93 = spot_rows(93, 2)[0]
                eq(int(r93.get("belong") or 0), 1,
                   "endTurn 后 spot 93 belong=1")
                eq(int(r93.get("team_id") or 0), 2,
                   "endTurn 后 93 仍 team_id=2")
                eq((battle_dict.get("belong") or {}).get(93), 1,
                   "endTurn 后 _battle_belong()[93]=1")
                eq(93 in (battle_dict.get("captured_spots") or []), True,
                   "endTurn 记 captured_spots 93")
                end_r93 = [r for r in resp_end.get("spot_act_info") or []
                           if int(r.get("spot_id") or 0) == 93]
                eq(len(end_r93) >= 1
                   and int(end_r93[0].get("belong") or 0) == 1, True,
                   "endTurn 响应 spot 93 belong=1")

                # --- 重复 endTurn 幂等
                snap_rows = copy.deepcopy(battle_dict.get("spot_act_info"))
                cap_before = list(battle_dict.get("captured_spots") or [])
                resp_end2 = handlers.mission_end_turn("42", {})
                cb2 = resp_end2.get("change_belong1") or {}
                eq("93" in cb2, False, "重复 endTurn 不再上报 93 占领")
                eq(resp_end2.get("new_spot_change"), None,
                   "重复 endTurn 不带 new_spot_change")
                eq(battle_dict.get("spot_act_info"), snap_rows,
                   "重复 endTurn 不改点位行")
                eq(battle_dict.get("captured_spots"), cap_before,
                   "重复 endTurn captured_spots 不重复追加")

                # --- 同点已有 team 1 行：复制模板行，不覆盖/不丢失原行
                reset_battle6(1, owned=True)
                orig94 = copy.deepcopy(spot_rows(94, 1))
                eq(len(orig94), 1, "同点原 team 1 行")
                handlers.mission_reinforce_team(
                    "42", {"spot_id": 94, "team_id": 2})
                eq(len(spot_rows(94)), 2, "同点复制模板行后共 2 行")
                eq(spot_rows(94, 1), orig94, "原 team 1 行原样保留")
                got2 = spot_rows(94, 2)
                eq(len(got2), 1, "同点新增 team 2 行")
                for k, want in (("belong", 1), ("enemy_team_id", 0),
                                ("enemy_instance_id", 0),
                                ("sangvis_team_id", 0),
                                ("vehicle_with_user_id", 0), ("boss_hp", 0),
                                ("enemy_ai", 0), ("supply_count", 0),
                                ("fix_count", 0)):
                    eq(int(got2[0].get(k) or 0), want,
                       "模板行 %s=%s" % (k, want))
                eq(float(got2[0].get("enemy_hp_percent") or 0.0), 0.0,
                   "模板行 enemy_hp_percent=0.0")
                eq(str(got2[0].get("enemy_ai_para") or ""), "",
                   "模板行 enemy_ai_para=''")
                eq(got2[0].get("ally_instance_ids"), [],
                   "模板行 ally_instance_ids=[]")
                eq(got2[0].get("squad_instance_ids"), [],
                   "模板行 squad_instance_ids=[]")
                eq("if_random" in got2[0] and "seed" in got2[0], True,
                   "模板行含 if_random/seed")
                eq(battle_dict.get("team_spots"),
                   {"1": 94, "2": 94}, "team_spots 保留 1 并记录 2")

                # --- 恢复态与迟到重放不应跨点拉回已有梯队。
                for has_ledger in (False, True):
                    reset_battle6(0, owned=True)
                    spot_rows(92)[0]['team_id'] = 2
                    if has_ledger:
                        battle_dict['team_spots'] = {'2': 92}
                    previous = copy.deepcopy(battle_dict)
                    files = persisted_bytes()
                    result = handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': 2})
                    eq(result['spot_act_info'], previous['spot_act_info'], '跨点重放返回原行')
                    eq(battle_dict, previous, '无论是否恢复了位置账本，已有队不被拉回')
                    eq(persisted_bytes(), files, '跨点重放无写入')

                reset_battle6(0, owned=True)
                handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': 2})
                eq(battle_dict['team_spots'].get('2'), 94, '首次增援 94 成功')
                spot_rows(94, 2)[0]['hp_percent'] = 0.9
                handlers.mission_team_move('42', {
                    'person_type': 1, 'person_id': 2,
                    'from_spot_id': 94, 'to_spot_id': 93, 'move_type': 1})
                files = persisted_bytes()
                reply = handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': 2})
                for snapshot in (battle_dict, reply, json.loads(state_path.read_text(encoding='utf-8'))):
                    eq([(r['spot_id'], r['hp_percent']) for r in snapshot['spot_act_info']
                        if int(r.get('team_id') or 0) == 2], [(93, 0.9)],
                       '迟到包不得拉回已经移走的梯队或改变其血量')
                eq(battle_dict['team_spots'].get('2'), 93, '移动后账本仍在 93')
                eq(persisted_bytes(), files, '迟到包不补给、不改战斗存档')
                handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': 1})
                eq(battle_dict['team_spots'], {'1': 94, '2': 93},
                   '空闲的真实梯队仍可显式增援，已有梯队不重复')

                reset_battle6(0, owned=True)
                source = spot_rows(93)[0]
                source.update(team_id=2, enemy_team_id=3, enemy_instance_id=93,
                              hp_percent=0.6, enemy_hp_percent=0.4)
                battle_dict['team_spots'] = {'2': 93}
                bmod._persist_battle()
                files = persisted_bytes()
                reply = handlers.mission_reinforce_team('42', {'spot_id': 94, 'team_id': 2})
                for snapshot in (battle_dict, reply, json.loads(state_path.read_text(encoding='utf-8'))):
                    eq([(r['team_id'], r['hp_percent'], r['enemy_hp_percent'])
                        for r in snapshot['spot_act_info'] if int(r['spot_id']) == 93], [(2, 0.6, 0.4)])
                    eq(any(int(r.get('team_id') or 0) == 2 and int(r['spot_id']) == 94
                           for r in snapshot['spot_act_info']), False, '碰撞队伍不得被迟到包拉走')
                eq(persisted_bytes(), files, '碰撞迟到包无写入')

                # --- 敌我同点碰撞行（team_id=tid + 敌字段非 0）重复增援：
                #     必须复用该行，不得追加第二条 team_id=tid 行；后续
                #     teamMove 只搬一条，出发点不得残留重复队行。
                reset_battle6(0, owned=True)
                for r in battle_dict.get("spot_act_info") or []:
                    if int(r.get("spot_id") or 0) == 94:
                        r.update({"team_id": 2, "enemy_team_id": 3,
                                  "enemy_instance_id": 94,
                                  "enemy_hp_percent": 0.5, "hp_percent": 0.5})
                _n94_before = len(spot_rows(94))
                eq(len(spot_rows(94, 2)), 1, "碰撞旧行 team_id=2 共 1 行")
                for _rep in range(2):
                    handlers.mission_reinforce_team(
                        "42", {"spot_id": 94, "team_id": 2})
                    hit = spot_rows(94, 2)[0]
                    eq((hit['enemy_hp_percent'], hit['hp_percent']), (0.5, 0.5), '受伤碰撞双血量保留')
                eq(len(spot_rows(94, 2)), 1,
                   "碰撞旧行存在时重复 reinforceTeam 不得追加重复 team_id 行")
                eq(len(spot_rows(94)), _n94_before,
                   "碰撞场景重复 reinforceTeam 不增加 94 行数")
                eq(battle_dict.get("team_spots", {}).get("2"), 94,
                   "碰撞行复用后 team_spots['2']=94")
                resp_cm = handlers.mission_team_move("42", {
                    "person_type": 1, "person_id": 2,
                    "from_spot_id": 94, "to_spot_id": 93, "move_type": 1})
                eq(isinstance(resp_cm, dict), True, "碰撞场景 teamMove 返回 dict")
                eq(spot_rows(94, 2), [],
                   "teamMove 后出发点 94 不得残留 team_id=2 队行")
                eq(len(spot_rows(93, 2)), 1,
                   "碰撞场景移动后 93 恰有 1 条 team_id=2 行")
                eq(len(spot_rows(94, 0)) >= 1, True,
                   "碰撞场景移动后出发 94 留空行")
                # 复核：teamMove 只搬己方字段，敌字段/敌实例留在出发点 94，
                # 不得被 _merge_spot_row_into 的「敌队字段只补空」复制到 93。
                r94_left = spot_rows(94, 0)[0]
                eq(int(r94_left.get("enemy_team_id") or 0), 3,
                   "碰撞 teamMove 后出发点 94 保留 enemy_team_id=3")
                eq(int(r94_left.get("enemy_instance_id") or 0), 94,
                   "碰撞 teamMove 后出发点 94 保留 enemy_instance_id=94")
                eq(abs(float(r94_left.get("enemy_hp_percent") or 0.0) - 0.5)
                   < 1e-9, True,
                   "碰撞 teamMove 后出发点 94 保留 enemy_hp_percent=0.5")
                r93_mv = spot_rows(93, 2)[0]
                for snapshot in (battle_dict, resp_cm, json.loads(state_path.read_text(encoding='utf-8'))):
                    left = next(r for r in snapshot['spot_act_info'] if int(r['spot_id']) == 94)
                    arrived = next(r for r in snapshot['spot_act_info'] if int(r['spot_id']) == 93)
                    eq((left['hp_percent'], left['enemy_hp_percent']), (0.5, 0.5), '敌方双血量留原点')
                    eq((arrived['hp_percent'], arrived['enemy_hp_percent']), (0.0, 0.0), '混合行移动不带敌血量')
                eq(int(r93_mv.get("enemy_team_id") or 0), 0,
                   "碰撞 teamMove 后目标 93 不得带入 enemy_team_id")
                eq(int(r93_mv.get("enemy_instance_id") or 0), 0,
                   "碰撞 teamMove 后目标 93 不得带入 enemy_instance_id")
                eq(float(r93_mv.get("enemy_hp_percent") or 0.0), 0.0,
                   "碰撞 teamMove 后目标 93 enemy_hp_percent=0.0")
                emap_c = bmod._enemy_instance_map(6)
                if "94" not in emap_c:
                    raise AssertionError("碰撞 teamMove 后敌实例 94 消失：%r"
                                         % (emap_c,))
                eq(int(emap_c["94"].get("spot_id") or 0), 94,
                   "碰撞 teamMove 后敌实例 94 仍归属点位 94")
                cand_c = bmod._capture_candidates(6)
                if not any(int(c[0]) == 93 for c in cand_c):
                    raise AssertionError("碰撞 teamMove 后 93 应进入占领候选：%r"
                                         % (cand_c,))
                if any(int(c[0]) == 94 for c in cand_c):
                    raise AssertionError("带敌守军的 94 空行不得进入占领候选：%r"
                                         % (cand_c,))
                # 碰撞场景 endTurn 必须把 93 变蓝（旧缺陷：敌字段随队伍搬到
                # 93 → 93 被当敌点跳过 → change_belong1 无 93）。
                resp_cm_end = handlers.mission_end_turn("42", {})
                cb_cm = resp_cm_end.get("change_belong1")
                has_cm_cb = isinstance(cb_cm, dict) and "93" in cb_cm
                nsc_cm = resp_cm_end.get("new_spot_change")
                has_cm_nsc = False
                if isinstance(nsc_cm, str) and nsc_cm:
                    for row in json.loads(nsc_cm):
                        if int((row or {}).get("spot_id") or 0) == 93 and int(row.get('belong') or 0) == 1:
                            has_cm_nsc = True
                if not (has_cm_cb or has_cm_nsc):
                    raise AssertionError(
                        "碰撞场景 endTurn 未下发 93 占领变化：change_belong1=%r "
                        "new_spot_change=%r" % (cb_cm, nsc_cm))
                if has_cm_cb:
                    eq(int(cb_cm["93"]), 1, "碰撞场景 change_belong1['93']=1")
                eq(int(spot_rows(93)[0].get("belong") or 0), 1,
                   "碰撞场景 endTurn 后 93 行 belong=1")
                eq((battle_dict.get("belong") or {}).get(93), 1,
                   "碰撞场景 endTurn 后运行时 belong[93]=1")
                eq(int(spot_rows(94, 0)[0].get("belong") or 0), 1,
                   "碰撞场景 endTurn 后出发 94 保持 belong=1")
                eq(int(spot_rows(94, 0)[0].get("enemy_team_id") or 0), 3,
                   "碰撞场景 endTurn 后 94 敌守军字段仍保留")

                # --- 同点败场和明确撤退只摘指定队，敌实例与副血量不丢。
                for source in ('moving', 'reported', 'withdraw'):
                    reset_battle6(0, owned=True)
                    handlers.mission_reinforce_team('42', {'team_id': 1, 'spot_id': 94})
                    handlers.mission_reinforce_team('42', {'team_id': 2, 'spot_id': 94})
                    defender = spot_rows(94, 1)[0]
                    defender.update(enemy_team_id=3, enemy_instance_id=94,
                                    hp_percent=0.6, enemy_hp_percent=0.4)
                    if source == 'moving':
                        # 真实移动登记参战者；目标点已有另一个梯队的混合行。
                        idle = spot_rows(94, 2)[0]
                        idle['spot_id'] = 93
                        battle_dict['team_spots']['2'] = 93
                        handlers.mission_team_move('42', {
                            'person_type': 1, 'person_id': 2, 'from_spot_id': 93, 'to_spot_id': 94})
                        eq(json.loads(state_path.read_text(encoding='utf-8'))['encounter_teams'],
                           {'94': 2}, '触敌队号随战斗态保存')
                    if source == 'withdraw':
                        bmod._persist_battle()
                        previous = copy.deepcopy(battle_dict)
                        files = persisted_bytes()
                        handlers.mission_withdraw_team('42', {'spot_id': 94, 'person_type': 1, 'person_id': 4})
                        eq(battle_dict, previous, '错误队号不可撤掉同点的其他队')
                        eq(persisted_bytes(), files, '撤错队请求不写档')
                        finish = handlers.mission_withdraw_team('42', {
                            'spot_id': 94, 'person_type': 1, 'person_id': 2})
                    else:
                        finish = handlers.mission_battle_finish('42', {
                            'spot_id': 94, 'if_enemy_die': False,
                            'guns': [None, {'id': 102, 'life': 2}] if source == 'reported' else 17})
                    for snapshot in (battle_dict, finish, json.loads(state_path.read_text(encoding='utf-8'))):
                        here = [r for r in snapshot['spot_act_info'] if int(r['spot_id']) == 94]
                        eq([r['team_id'] for r in here if r.get('team_id')], [1], source)
                        enemy = next(r for r in here if r.get('enemy_instance_id') == 94)
                        eq((enemy['hp_percent'], enemy['enemy_hp_percent']), (0.6, 0.4), source)

                # --- Mission/reinforceSquad 不得把 squad id 当 team_id 登记
                snap = copy.deepcopy(battle_dict.get("spot_act_info"))
                sq_resp = handlers.mission_reinforce_squad(
                    "42", {"squad": 9, "spot": 94})
                eq(set(sq_resp.keys()) >= {"spot_act_info", "ap",
                                           "type5_score"}, True,
                   "reinforceSquad 保持最小响应形状")
                eq("9" in (battle_dict.get("team_spots") or {}), False,
                   "reinforceSquad 不把 squad id 写入 team_spots")
                eq(spot_rows(94, 9), [], "reinforceSquad 不写 team_id 行")
                eq(battle_dict.get("spot_act_info"), snap,
                   "reinforceSquad 不改点位行")
                # 其它增援族空 dict 调用同样不登记
                sv_resp = handlers.mission_reinforce_sangvis_team(
                    "42", {"SangvisTeamId": 77})
                eq("77" in (battle_dict.get("team_spots") or {}), False,
                   "reinforceSangvisTeam 不登记枪队 team_spots")
                eq(spot_rows(94, 77), [],
                   "reinforceSangvisTeam 不写 team_id 行")
                veh_resp = handlers.mission_reinforce_vehicle(
                    "42", {"vehicle": 88, "spot": 94})
                eq("88" in (battle_dict.get("team_spots") or {}), False,
                   "reinforceVehicle 不登记枪队 team_spots")
                eq(spot_rows(94, 88), [], "reinforceVehicle 不写 team_id 行")
                eq(battle_dict.get("spot_act_info"), snap,
                   "其它增援族不改点位行")
                if (not isinstance(sv_resp, dict)
                        or not isinstance(veh_resp, dict)):
                    raise AssertionError("其它增援族响应应为 dict")
                if not logs:
                    raise AssertionError(
                        "battle/battle_settle 日志桩未收到任何事件")
            finally:
                os.chdir(old_cwd)
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        for name, val in reversed(saved_smod_attrs):
            setattr(_smod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


def t_v023_giftbox_pools_and_exchange_scale():
    """复核 1/2/3/4/5：选择池礼盒（1500154 融合 / 1800011 组件 / 1500021
    人形池）未带选择或池外选择拒绝且不扣箱（不会一次发整池 26/47）；带有效
    选择只发所选单个 id（open_num 份数）；1800031 单组件规格发 1106；
    _grant_prize/_grant_package 遇多值池拒绝整包，_scale_prize_package 与
    _grant_prize num>1 对单值 sangvis/vehicle_component 按份数重复；
    Sangvis/exchangeMall num>1 响应 prize item_ids 与实际入账一致；
    prize_all 带 '-' 后缀的 equip_ids 明确排除不落账。"""
    import copy
    import state
    from handlers_impl import shop, common

    pools = shop.prize_pools()
    for box, kind, gid, pool_n in (
            ("1500154", "sangvis", 2596, 26),
            ("1800011", "vehicle_component", 203001, 47),
            ("1500021", "gun", 30044, 8)):
        entry = pools.get(box) or {}
        eq(entry.get("kind"), kind, "%s 池型" % box)
        eq(entry.get("gift_id"), gid, "%s 池 gift_id" % box)
        eq(len(str(entry.get("pool") or "").split(",")), pool_n,
           "%s 池 id 数" % box)
    eq("1500340" in pools, True, "既有融合池保留")
    # 复核：单独验证 _derive_prize_pools 自动补全回退路径（空 raw → 54 池：
    # sangvis 13 / vehicle_component 8 / gun 33，且 3 个样例池与磁盘一致），
    # 不能只读磁盘 prize_pools.json（磁盘已含这些池，derive 坏了也测不出）。
    derived = shop._derive_prize_pools({})
    eq(len(derived), 54, "derive({}) 应补全 54 个选择池")
    kinds = {}
    for v in derived.values():
        kinds[v.get("kind")] = kinds.get(v.get("kind"), 0) + 1
    eq(kinds.get("sangvis"), 13, "derive sangvis 池 13 个")
    eq(kinds.get("vehicle_component"), 8,
       "derive vehicle_component 池 8 个")
    eq(kinds.get("gun"), 33, "derive gun 池 33 个")
    for box in ("1500154", "1800011", "1500021"):
        eq(derived.get(box), pools.get(box),
           "derive(%s) 与磁盘 prize_pools 一致" % box)
        if not derived.get(box):
            raise AssertionError("derive({}) 缺样例池 %s" % box)

    def box_l1(box_id, num=1):
        return {"user_info": {"id": "42", "gem": "0", "mp": "0", "ammo": "0",
                              "mre": "0", "part": "0", "core": "0",
                              "coin1": "0", "coin2": "0", "coin3": "0"},
                "explore_info": {"mp": "0", "ammo": "0", "mre": "0",
                                 "part": "0"},
                "item_with_user_info": [
                    {"id": "1", "item_id": str(box_id),
                     "number": str(num), "last_recover_time": "0"}],
                "sangvis_with_user_info": [],
                "sangvis_capture_collect_info": [],
                "vehicle_component_with_user_info": {},
                "gun_with_user_info": [],
                "equip_with_user_info": {},
                "skin_with_user_info": {}, "furniture_with_user_info": [],
                "gift_with_user_info": [], "battlepass_pt_item": {}}

    # --- 1500154 融合选择池（26 个可选）：空选拒绝不扣箱；有效选择只发 1 个
    d = box_l1(1500154, 2)
    before = copy.deepcopy(d)
    with _TempL1(d) as t:
        eq(handlers.giftbox_open("42", {"gift_box_id": 1500154,
                                        "open_num": 1}), {"status": 0},
           "1500154 空 select_list 拒绝")
        eq(t.read(), before, "1500154 拒绝开箱不扣箱、不建任何铁血行")
    with _TempL1(d) as t:
        eq(handlers.giftbox_open("42", {"gift_box_id": 1500154,
                                        "open_num": 1,
                                        "select_list": {"sangvis": {"2007": 1}}}),
           {"status": 0}, "1500154 池外选择拒绝")
        eq(t.read(), before, "池外选择不扣箱")
    with _TempL1(d) as t:
        resp = handlers.giftbox_open("42", {
            "gift_box_id": 1500154, "open_num": 2,
            "select_list": {"sangvis": {"1005": 1}}})
        eq(resp.get("sangvis"), "1005,1005",
           "1500154 open_num=2 选 1005 回显两份")
        f = t.read()
        eq(common._item_num(f, 1500154), 0, "箱数 2 → 0")
        eq([str(r.get("sangvis_id")) for r in f["sangvis_with_user_info"]],
           ["1005", "1005"], "只建所选 1005 两行（不是整池 26×2）")
        eq(f.get("sangvis_capture_collect_info"), ["1005"],
           "图鉴记录 1005")

    # --- 1800011 组件选择池（47 个可选）：空选拒绝；有效选择只发所选组件
    d = box_l1(1800011, 1)
    before = copy.deepcopy(d)
    with _TempL1(d) as t:
        eq(handlers.giftbox_open("42", {"gift_box_id": 1800011,
                                        "open_num": 1}), {"status": 0},
           "1800011 空 select_list 拒绝")
        eq(t.read(), before, "1800011 拒绝不扣箱、不建组件行")
    with _TempL1(d) as t:
        resp = handlers.giftbox_open("42", {
            "gift_box_id": 1800011, "open_num": 1,
            "select_list": {"vehicle_component": {"1010": 1}}})
        eq(resp.get("vehicle_component"), "1010",
           "1800011 回显所选组件 1010")
        f = t.read()
        eq(common._item_num(f, 1800011), 0, "组件箱扣 1")
        comps = list((f.get("vehicle_component_with_user_info") or {}).values())
        eq([str(c.get("component_id")) for c in comps], ["1010"],
           "只建所选组件 1010 一行（不是整池 47 行）")

    # --- 1500021 多 gun_id 人形池：无选择拒绝；有效选择发所选人形
    d = box_l1(1500021, 1)
    before = copy.deepcopy(d)
    with _TempL1(d) as t:
        eq(handlers.giftbox_open("42", {"gift_box_id": 1500021,
                                        "open_num": 1}), {"status": 0},
           "1500021 无人形选择拒绝且不扣箱")
        eq(t.read(), before, "1500021 拒绝不改档")
    with _TempL1(d) as t:
        resp = handlers.giftbox_open("42", {
            "gift_box_id": 1500021, "open_num": 1,
            "select_list": {"gun_id": "358"}})
        eq(resp.get("gun_id"), [358], "1500021 选 358 回显")
        f = t.read()
        eq([str(g.get("gun_id")) for g in f["gun_with_user_info"]], ["358"],
           "只落所选人形 358")
        eq(common._item_num(f, 1500021), 0, "人形箱扣 1")

    # --- 1800031 单组件规格串（1106-0-770082,reload,precision）：固定发 1106
    d = box_l1(1800031, 1)
    with _TempL1(d) as t:
        resp = handlers.giftbox_open("42", {"gift_box_id": 1800031,
                                            "open_num": 1})
        if isinstance(resp, dict) and resp.get("status") == 0:
            raise AssertionError("1800031 非自选固定组件箱不应被拒绝：%r"
                                 % (resp,))
        f = t.read()
        comps = list((f.get("vehicle_component_with_user_info") or {}).values())
        eq([str(c.get("component_id")) for c in comps], ["1106"],
           "1800031 发组件 1106（取 '-' 前 id）")
        eq(common._item_num(f, 1800031), 0, "1800031 扣箱")

    # --- _grant_prize/_grant_package 多值池禁止整包全发
    dm = box_l1(1)
    notes = []
    with _memory_player(dm), patch.object(state, "log_note",
                                         side_effect=notes.append):
        eq(handlers._grant_prize(dm, 2596), [],
           "多值 sangvis 池 _grant_prize 拒绝整包")
        eq(dm["sangvis_with_user_info"], [], "不得建任何铁血行")
        got_vc = handlers._grant_prize(dm, 203001)
        eq(got_vc, [], "多值 vehicle_component 池 _grant_prize 拒绝整包")
        eq(list(dm["vehicle_component_with_user_info"].values()), [],
           "不得建任何组件行")
        # _grant_package 直接调用也不整包全发（返回包但不落行）
        handlers._grant_package(dm, {"sangvis": "1001,1002",
                                     "vehicle_component": "1001;1002"})
        eq(dm["sangvis_with_user_info"], [], "多值 sangvis 包不整包全发")
        eq(list(dm["vehicle_component_with_user_info"].values()), [],
           "多值组件包不整包全发")
        if not any("多值" in str(x) for x in notes):
            raise AssertionError("多值池拒绝未留痕：%r" % (notes,))

        # 多值 gun_id 人形选择池（1626）：_prize_package 保留全池 id 供识别，
        # _grant_prize/_grant_good/_mall_good_grantable 均拒绝整包并留痕。
        pkg_1626 = common._prize_package(1626)
        if not isinstance(pkg_1626.get("gun_id"), list) \
                or len(pkg_1626.get("gun_id")) <= 1:
            raise AssertionError("1626 多值 gun_id 池应保留全列表：%r"
                                 % (pkg_1626.get("gun_id"),))
        eq(common._pkg_has_multi_pool(pkg_1626), True,
           "_pkg_has_multi_pool 必须识别多值 gun_id 选择池")
        notes_gun = []
        with patch.object(state, "log_note",
                          side_effect=notes_gun.append):
            eq(handlers._grant_prize(dm, 1626), [],
               "多值 gun_id 池 1626 _grant_prize 拒绝整包")
            eq(dm.get("gun_with_user_info"), [],
               "1626 拒绝后不得落任何人形行")
            handlers._grant_package(dm, {"gun_id": [1, 7, 99]})
            eq(dm.get("gun_with_user_info"), [],
               "_grant_package 多值 gun_id 包不整包全发")
            eq(shop._mall_good_grantable(
                {"id": "777777", "prize_id": "1626"}), False,
               "mall prize_id=1626 多值 gun 池必须拒绝（不扣钻）")
            got_1626 = shop._grant_good(
                dm, {"id": "777777", "prize_id": "1626"}, 1)
            eq(common._package_has_content(got_1626), False,
               "_grant_good 1626 不得把多值 gun 池写入 prize")
            eq(dm.get("gun_with_user_info"), [],
               "_grant_good 1626 不得落任何人形行")
        if not any("多值" in str(x) and "gun_id" in str(x)
                   for x in notes_gun):
            raise AssertionError("多值 gun 池拒绝未留痕：%r" % (notes_gun,))

    # --- num>1 单值 sangvis / vehicle_component 按份数重复
    ds = box_l1(1)
    with _memory_player(ds):
        got = handlers._grant_prize(ds, 640, 2)
        eq(got, [{"package": "640"}],
           "640 num=2 保持既有 got 形状 {'package': pid}")
        eq([str(r.get("sangvis_id")) for r in ds["sangvis_with_user_info"]],
           ["3004", "3004"], "sangvis 3004 ×2 建两行")
    dv = box_l1(1)
    with _memory_player(dv):
        got = handlers._grant_prize(dv, 200001, 2)
        eq(got, [{"package": "200001"}],
           "200001 num=2 保持既有 got 形状")
        comps = list((dv.get("vehicle_component_with_user_info")
                      or {}).values())
        eq([str(c.get("component_id")) for c in comps], ["1001", "1001"],
           "vehicle_component 1001 ×2 建两行")

    # --- Sangvis/exchangeMall 2332 num=2：响应 prize 与实扣/入账一致
    dex = {
        "user_info": {"id": "42", "gem": "0", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0", "core": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "item_with_user_info": [
            {"id": "1", "item_id": "512", "number": "1600",
             "last_recover_time": "0"}],
        "sangvis_exchange_with_user": {},
        "quest_progress": {}, "battlepass_pt_item": {},
    }
    now = shop._gasha_ts("2026-12-01 12:00:00")
    with _TempL1(dex) as t, patch.object(state, "now", return_value=now):
        resp = handlers.sangvis_exchange_mall(
            "42", {"mallData": [{"id": 2332, "num": 2}]})
        eq(resp.get("status"), 1, "exchangeMall 2332 num=2 成功：%r" % (resp,))
        prize = resp.get("prize")
        if (not isinstance(prize, list) or len(prize) != 1
                or not isinstance(prize[0], dict)):
            raise AssertionError("exchangeMall prize 应为 Package 数组：%r"
                                 % (resp,))
        eq(prize[0].get("item_ids"), "1500345-2",
           "exchangeMall num=2 prize item_ids 按 2 份回显")
        f = t.read()
        eq(common._item_num(f, 512), 0, "cost 512×800×2=1600 扣完")
        eq(common._item_num(f, 1500345), 2, "item 1500345 实际入账 2")

    # --- 复核（2026-12-23）：_grant_sangvis_mall_prize 的全列内容闸门。
    # 4216/4219/4222 的 prize_info 7 列全空（gun='0'、items=''）但 prize_all
    # 只有 sangvis（3003/3002/1003）——旧 7 列 has_prize 判 False → 落
    # mall_prize_missing 不发放；新闸门看 _prize_package 全列内容。
    for _pid, _sv in (("4216", "3003"), ("4219", "3002"), ("4222", "1003")):
        d_sv2 = box_l1(1)
        d_sv2["sangvis_with_user_info"] = []
        d_sv2["sangvis_capture_collect_info"] = []
        with _memory_player(d_sv2):
            got_sv2 = shop._grant_sangvis_mall_prize(d_sv2, _pid, 1)
        if not got_sv2 or "mall_prize_missing" in str(got_sv2):
            raise AssertionError(
                "prize_all 仅 sangvis 的内核商店奖包 %s 不得判缺：%r"
                % (_pid, got_sv2))
        sids2 = [str(r.get("sangvis_id"))
                 for r in d_sv2.get("sangvis_with_user_info") or []]
        eq(sids2, [_sv], "%s 全列 sangvis=%s 实际建行" % (_pid, _sv))
    # 4204：prize_all gift 400001-50（不是皮肤/家具表里同名 4204 的占位）
    d_4204 = box_l1(1)
    d_4204["gift_with_user_info"] = []
    with _memory_player(d_4204):
        got_4204 = shop._grant_sangvis_mall_prize(d_4204, "4204", 1)
    if not got_4204 or "mall_prize_missing" in str(got_4204):
        raise AssertionError("4204 全列 gift 奖包不得判缺：%r" % (got_4204,))
    g_4204 = next((g for g in d_4204.get("gift_with_user_info") or []
                   if str(g.get("item_id")) == "400001"), None)
    if not g_4204 or str(g_4204.get("number")) != "50":
        raise AssertionError("4204 gift 400001-50 未入账：%r"
                             % (d_4204.get("gift_with_user_info"),))

    # --- equip_ids '14-10000' 后缀格式明确排除、不误判已发
    eq(common._prize_package(11017).get("equip_ids"), [],
       "11017 equip_ids '14-10000' 排除（非纯数字 CSV）")
    eq(common._prize_package(11041).get("equip_ids"), [],
       "11041 equip_ids '1-10000,...' 排除")
    de = box_l1(1)
    with _memory_player(de):
        got = handlers._grant_prize(de, 11041)
        eq(got, [], "11041 仅不可解析 equip_ids → 空包不算已发")
        eq(de.get("equip_with_user_info"), {}, "11041 不建装备行")
    de2 = box_l1(1)
    with _memory_player(de2):
        got = handlers._grant_prize(de2, 11017)
        eq(got, [{"package": "11017"}],
           "11017 仍有 item/gift → 正常发")
        eq(de2.get("equip_with_user_info"), {},
           "11017 不建装备行（equip 列排除）")
        eq(common._item_num(de2, 4), 2, "11017 item 4-2 入账")
        gift = next((g for g in de2["gift_with_user_info"]
                     if str(g.get("item_id")) == "200001"), None)
        if not gift or int(gift.get("number") or 0) != 25:
            raise AssertionError("11017 gift 200001-25 未入账：%r" % (gift,))


def t_v023_mall_grant_columns_and_reject():
    """复核 1/2/6：mall_info bp_pay/skin ×num 并入奖包并落 user_info/skin；
    prize_all 的 bp_pay/sangvis/vehicle_component 真正落账；无可发内容商品
    在扣钻前拒绝（status=0，零变动）。"""
    import copy
    from handlers_impl import shop, common

    xp = _player()
    xp['user_info']['experience'] = '123'
    captured = []
    with _memory_player(xp):
        handlers._grant_prize(xp, 8317, capture=captured)
    eq(captured[0]['user_exp'], 600, '8317 回显协议 user_exp')
    eq(xp['user_info']['experience'], '723', '8317 累加实际经验')
    eq('user_exp' in xp['user_info'], False, '不写幽灵经验键')

    d = _player()
    d["user_info"].update({"gem": "1000", "bp_pay": "0"})
    d.update({"item_with_user_info": [], "gift_with_user_info": [],
              "skin_with_user_info": {}, "sangvis_with_user_info": [],
              "vehicle_component_with_user_info": {}})
    good = {"id": "23", "type": "1", "pay_type": "0", "gemprice": "20",
            "bp_pay": "3", "skin": "205", "gift": "204-2",
            "item_ids": "10606-5"}
    with _memory_player(d):
        pkg = shop._grant_good(d, good, 2)
        eq(pkg.get("bp_pay"), 6, "mall bp_pay=3 ×2 应进 prize: %r" % (pkg,))
        eq(int(d["user_info"]["bp_pay"]), 6, "mall bp_pay 应落 user_info")
        if "205" not in d["skin_with_user_info"]:
            raise AssertionError("mall skin=205 未入账：%r"
                                 % (d["skin_with_user_info"],))
        eq(common._item_num(d, 10606), 10, "item_ids 10606-5 ×2")
        gift = next((g for g in d["gift_with_user_info"]
                     if str(g.get("item_id")) == "204"), None)
        if not gift or int(gift.get("number") or 0) != 4:
            raise AssertionError("mall gift 204-2 ×2 未入账：%r" % (gift,))

        # prize_all 三列：bp_pay（638=10）/ sangvis（640=3004）/
        # vehicle_component（200001=1001）。
        d1 = copy.deepcopy(d)
        d1["user_info"]["bp_pay"] = "0"
        got = handlers._grant_prize(d1, 638)
        eq(got, [{"package": "638"}], "638 奖包应判已发")
        eq(int(d1["user_info"]["bp_pay"]), 10, "638 bp_pay=10 未落 user_info")
        d2 = copy.deepcopy(d)
        d2["sangvis_with_user_info"] = []
        got = handlers._grant_prize(d2, 640)
        eq(got, [{"package": "640"}], "640 奖包应判已发")
        sids = [str(r.get("sangvis_id"))
                for r in d2["sangvis_with_user_info"]]
        eq("3004" in sids, True, "640 sangvis=3004 未建行：%r" % (sids,))
        d3 = copy.deepcopy(d)
        d3["vehicle_component_with_user_info"] = {}
        got = handlers._grant_prize(d3, 200001)
        eq(got, [{"package": "200001"}],
           "200001 仅 vehicle_component 也应判已发")
        comps = list((d3.get("vehicle_component_with_user_info") or {}).values())
        eq([str(c.get("component_id")) for c in comps], ["1001"],
           "200001 vehicle_component=1001 未建行：%r" % (comps,))

    # 购买端点：bp_pay 商品扣钻发奖；空奖商品拒绝且不扣钻。
    goods = [{"id": "777001", "type": "8", "pay_type": "0",
              "gemprice": "20", "bp_pay": "3"},
             {"id": "777002", "type": "8", "pay_type": "0",
              "gemprice": "10", "prize_id": "0"}]
    d4 = _player()
    d4["user_info"].update({"gem": "100", "bp_pay": "0"})
    with _memory_player(d4), patch.object(shop, "stc", return_value=goods):
        resp = handlers.mall_gem_to_giftbag("42", {"mall_id": 777001})
        eq(bool(resp.get("status") == 1 and resp.get("prize")), True,
           "bp_pay 商品购买响应：%r" % (resp,))
        eq(int(d4["user_info"]["gem"]), 80, "bp_pay 商品应扣 20 钻")
        eq(int(d4["user_info"]["bp_pay"]), 3, "bp_pay 商品应发 3")
        resp = handlers.mall_gem_to_giftbag("42", {"mall_id": 777002})
        eq(resp, {"status": 0}, "空奖商品应拒绝：%r" % (resp,))
        eq(int(d4["user_info"]["gem"]), 80, "空奖商品不得扣钻")

    # 复核：prize_id 指向多值 sangvis / vehicle_component 选择池时，商城整包
    # 路径不得合并/发放整池，更不得扣钻；_grant_good 直接调用同样跳过。
    import state
    pool_goods = [
        {"id": "777003", "type": "8", "pay_type": "0", "gemprice": "20",
         "prize_id": "2596"},
        {"id": "777004", "type": "8", "pay_type": "0", "gemprice": "20",
         "prize_id": "203001"},
    ]
    d5 = _player()
    d5["user_info"].update({"gem": "100", "bp_pay": "0"})
    d5.update({"sangvis_with_user_info": [],
               "vehicle_component_with_user_info": {}})
    with _memory_player(d5), patch.object(shop, "stc",
                                         return_value=pool_goods):
        for mid in ("777003", "777004"):
            before = copy.deepcopy(d5)
            resp = handlers.mall_gem_to_giftbag("42", {"mall_id": mid})
            eq(resp, {"status": 0},
               "多值选择池 prize 商品 %s 必须拒绝（不扣钻）" % mid)
            eq(d5, before, "多值选择池商品 %s 拒绝零改动" % mid)
    d6 = _player()
    d6.update({"sangvis_with_user_info": [],
               "vehicle_component_with_user_info": {}})
    notes = []
    with _memory_player(d6), patch.object(state, "log_note",
                                          side_effect=notes.append):
        got = shop._grant_good(
            d6, {"id": "777003", "prize_id": "2596"}, 1)
        eq(got.get("sangvis") in (None, "", 0), True,
           "_grant_good 不得把多值 sangvis 整池写入 prize：%r" % (got,))
        eq(d6.get("sangvis_with_user_info"), [],
           "_grant_good 不得整池建铁血行")
        got2 = shop._grant_good(
            d6, {"id": "777004", "prize_id": "203001"}, 1)
        eq(str(got2.get("vehicle_component") or "").strip(), "",
           "_grant_good 不得把多值组件整池写入 prize：%r" % (got2,))
        eq(d6.get("vehicle_component_with_user_info"), {},
           "_grant_good 不得整池建组件行")
        if not any("多值" in str(x) for x in notes):
            raise AssertionError("多值池 mall 跳过未留痕：%r" % (notes,))


def t_v022_mall_pure_rejection_and_net_reward():
    """锁外成功预检后发生余额竞态/换期/缺行；拒绝不能改文件、协议基数或日志。"""
    import copy
    import threading
    import state
    from handlers_impl import shop, common

    def fixture(gem='35'):
        return {'user_info': {'id': '42', 'gem': gem},
                'battlepass_with_user': [{'id': '2', 'battlepass_id': '44', 'is_expired': '0'}],
                'battlepass_pt_base': {'44': '600'}, 'battlepass_pt_item': {},
                'item_with_user_info': [{'id': '9', 'item_id': '10606', 'number': '1760'}]}

    def snap(t):
        log = state.L1_LOG
        return (t.path.read_bytes(), t.path.stat().st_mtime_ns,
                (log.read_bytes(), log.stat().st_mtime_ns) if log.exists() else None)

    for route, req, reject in (
        (handlers.mall_quick_buy_resource, {'resource': {'mp': 30}}, {'_quick_buy_error': 'no-gems'}),
        (handlers.battlepass_get_bonus, {'battlepass_id': 45, 'type': 99, 'param': 0}, {'status': 0}),
    ):
        with _TempL1(fixture()) as t, patch.object(shop, '_bp_current_id', return_value='45'), \
                patch.object(shop, 'bp_price', return_value=30):
            reached, resume = threading.Event(), threading.Event()
            failure = []
            mutate_if = state.mutate_if

            def gate(validate, apply, note):
                # 暂停在取得存档锁之前，不把另一笔请求挡在余额读取的锁里。
                if threading.current_thread() is loser and not reached.is_set():
                    eq(shop._mall_gem_balance(state.load()), 35, '后提交单入事务前有旧余额')
                    reached.set()
                    if not resume.wait(10):
                        raise AssertionError('等待先行请求超时')
                return mutate_if(validate, apply, note)

            def try_buy():
                try:
                    failure.append(route('42', req))
                except Exception as exc:
                    failure.append(exc)

            loser = threading.Thread(target=try_buy)
            with patch.object(state, 'mutate_if', side_effect=gate):
                loser.start()
                try:
                    eq(reached.wait(10), True, '后提交请求已读到旧余额')
                    eq(handlers.mall_quick_buy_resource('42', {'resource': {'part': 30}}), [])
                    before = snap(t)
                finally:
                    resume.set()
                    loser.join(10)
                eq(loser.is_alive(), False)
                eq(failure, [reject])
                eq(snap(t), before, '余额拒绝方不保存、不写日志、不新建期号')
                eq(t.read()['battlepass_pt_base'], {'44': '600'})
                eq(t.read()['battlepass_with_user'], fixture()['battlepass_with_user'])

    for req, route, current in (
        ({'battlepass_id': 45}, handlers.battlepass_all_bonus, '46'),
        ({'battlepass_id': 45}, handlers.battlepass_all_bonus, None),
        ({'battlepass_id': 45, 'type': 99, 'param': 0}, handlers.battlepass_get_bonus, '46'),
        ({'battlepass_id': 45, 'type': 99, 'param': 0}, handlers.battlepass_get_bonus, None),
    ):
        with _TempL1(fixture()) as t, patch.object(shop, 'bp_price', return_value=30):
            before = snap(t)
            with patch.object(shop, '_bp_current_id', side_effect=(['45', '45', current] if 'type' in req else [current])):
                eq(route('42', req), {'status': 0})
            eq(snap(t), before, '锁内换期/无行拒绝零改动')

    goods = [dict(id=str(i), gemprice='10', type='8', pay_type='0', **payload)
             for i, payload in ((777951, {'prize_id': '1'}), (777952, {'prize_id': '2'}),
                                (777953, {'skin': 'not-a-number'}), (777954, {'prize_id': '3', 'mp': '9'}),
                                (777955, {'skin': 'bad', 'item_ids': '3-2'}),
                                (98009, {}), (777956, {'item_ids': '10606-5'}),
                                (777957, {'prize_id': '4'}))]
    packages = {'1': common._package(), '2': dict(common._package(), equip_ids='bad,0'),
                '3': dict(common._package(), gun_id=[20, 46]),
                '4': dict(common._package(), equip_ids='150')}
    with _TempL1(fixture('100')) as t, patch.object(shop, 'stc', return_value=goods), \
            patch.object(shop, '_prize_all_row', return_value={}), \
            patch.object(shop, '_prize_package', side_effect=packages.__getitem__), \
            patch.object(shop, '_bp_current_id', return_value='45'), patch.object(state, 'now', return_value=1798115794):
        for i in range(777951, 777955):
            before = t.path.read_bytes()
            eq(handlers.mall_gem_to_giftbag('42', {'mall_id': i}), {'status': 0})
            eq(t.path.read_bytes(), before, '坏奖包/多值池整单不扣钻')
        eq(handlers.mall_gem_to_giftbag('42', {'mall_id': 777955})['status'], 1)
        eq(common._item_num(t.read(), 3), 2)
        equip = handlers.mall_gem_to_giftbag('42', {'mall_id': 777957})
        eq(equip['status'], 1)
        eq(equip['prize'][0]['equip_ids'], [150])
        eq([str(row['equip_id']) for row in equip['prize'][0]['equips']], ['150'])
        eq(t.read()['equip_with_user_info'], {row['id']: row for row in equip['prize'][0]['equips']})
        # 合法普通赠品仍走通用发奖；重置为只反映安装时旧档的镜像。
        card_fixture = fixture('100')
        with _TempL1(card_fixture) as card:
            response = handlers.mall_gem_to_giftbag('42', {'mall_id': 98009})
            eq(response, {'status': 1, 'prize': [common._package()]})
            want = copy.deepcopy(card_fixture)
            want['user_info'].update(gem='90', monthlycard3_end_time=str(1798115794 + 30 * 86400),
                                     last_monthlycard3_recover_time='1798041600')
            eq(card.read(), want, '空月卡只应修改扣费、到期与当日结算字段')
            eq(handlers.mall_gem_to_giftbag('42', {'mall_id': 777956})['status'], 1)
            eq(common._item_num(card.read(), 10606), 1765)
            eq(card.read()['battlepass_pt_item'], {'10606': '1765'})


def t_v023_grant_package_bad_containers():
    """复核（2026-12-22）：商城/发奖路径经 _grant_package/_chess_grant_gift 落账
    时不得因 *_with_user_info 坏容器（None/标量/dict/夹杂非 dict 行）抛
    TypeError/AttributeError → HTTP 500。

    覆盖：gift_with_user_info（mall 306 → prize 147 gift 100003-10）、
    gun_with_user_info（mall 229 → prize 115 gun 1008）、
    furniture_with_user_info（mall 254 → prize 122 furniture 2002）、
    commander_uniform_info（mall 1211 → prize 91211 uniform 1211）、
    sangvis_with_user_info（prize 640）、vehicle_component_with_user_info
    （prize 200001）；坏容器按 state.rows_list 归一为 list 并留痕，dict 容器
    保留其中 dict 行，正常 list 行为不变。"""
    import copy
    import state
    from handlers_impl import common

    bad_containers = (None, "x", 5, {}, ["bad"],
                      {"legacy": {"item_id": "100003", "number": "3"}})

    def make_player(gem="2000"):
        return {
            "user_info": {"id": "42", "gem": gem, "mp": "0", "ammo": "0",
                          "mre": "0", "part": "0", "core": "0", "coin1": "0",
                          "coin2": "0", "coin3": "0", "bp_pay": "0",
                          "user_exp": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "item_with_user_info": [], "gun_with_user_info": [],
            "equip_with_user_info": {}, "fairy_with_user_info": {},
            "skin_with_user_info": {}, "battlepass_pt_item": {},
        }

    cases = (
        # (mall_id, container_key, handler, expect check)
        (306, "gift_with_user_info", handlers.mall_gem_to_giftbag,
         "gift 100003"),
        (229, "gun_with_user_info", handlers.mall_gem_to_giftbag,
         "gun 1008"),
        (254, "furniture_with_user_info", handlers.mall_gem_to_giftbag,
         "furniture 2002"),
        (1211, "commander_uniform_info", handlers.mall_gem_to_giftbag,
         "uniform 1211"),
    )
    for mid, key, fn, label in cases:
        for bad in bad_containers:
            d = make_player()
            d[key] = copy.deepcopy(bad)
            notes = []
            with _memory_player(d), patch.object(state, "log_note",
                                                 side_effect=notes.append):
                try:
                    r = fn("42", {"mall_id": mid, "num": 1})
                except Exception as exc:  # noqa: BLE001
                    raise AssertionError(
                        "mall %s %s=%r 抛 %s: %s"
                        % (mid, key, bad, type(exc).__name__, exc))
            eq(r.get("status"), 1,
               "mall %s %s=%r 应成功：%r" % (mid, key, bad, r))
            if not isinstance(d.get(key), list):
                raise AssertionError(
                    "mall %s %s=%r 归一后应为 list：%r"
                    % (mid, key, bad, d.get(key)))
            if bad is not None and not any(key in str(x) for x in notes):
                raise AssertionError(
                    "mall %s %s=%r 归一未留痕：%r" % (mid, key, bad, notes))
        # 正常 list 行为不变（不误伤）
        d_ok = make_player()
        d_ok[key] = []
        with _memory_player(d_ok):
            r_ok = fn("42", {"mall_id": mid, "num": 1})
        eq(r_ok.get("status"), 1, "mall %s 正常 list 仍成功" % mid)
        eq(len(d_ok[key]) >= 1, True, "mall %s 正常 list 追加 1 行" % mid)

    # dict 坏容器里既有 dict 行保留（gift 100003 既有 3 + 本次 10 = 13）
    d = make_player()
    d["gift_with_user_info"] = {"legacy": {"item_id": "100003", "number": "3"}}
    with _memory_player(d), patch.object(state, "log_note", lambda m: None):
        r = handlers.mall_gem_to_giftbag("42", {"mall_id": 306, "num": 1})
    eq(r.get("status"), 1, "dict gift 容器 mall 306 成功")
    g = next((x for x in d["gift_with_user_info"]
              if str(x.get("item_id")) == "100003"), None)
    if not g or str(g.get("number")) != "13":
        raise AssertionError("dict gift 容器既有行应保留并累加 3+10：%r"
                             % (d["gift_with_user_info"],))

    # _grant_package 直调：sangvis / vehicle_component 坏容器
    for bad in (None, "x", 5, {}, ["bad"],
                {"legacy": {"id": "1", "sangvis_id": "3004"}}):
        d = make_player()
        d["sangvis_with_user_info"] = copy.deepcopy(bad)
        notes = []
        with _memory_player(d), patch.object(state, "log_note",
                                             side_effect=notes.append):
            try:
                pkg = common._grant_package(
                    d, common._prize_package("640"))
            except Exception as exc:  # noqa: BLE001
                raise AssertionError(
                    "_grant_package sangvis_with_user_info=%r 抛 %s: %s"
                    % (bad, type(exc).__name__, exc))
        if not isinstance(d.get("sangvis_with_user_info"), list):
            raise AssertionError(
                "sangvis_with_user_info=%r 应归一为 list：%r"
                % (bad, d.get("sangvis_with_user_info")))
        if not any(str(x.get("sangvis_id")) == "3004"
                   for x in d["sangvis_with_user_info"]):
            raise AssertionError(
                "sangvis_with_user_info=%r 应建 3004 行：%r"
                % (bad, d["sangvis_with_user_info"]))
        if bad is not None and not any("sangvis_with_user_info" in str(x)
                                       for x in notes):
            raise AssertionError("sangvis_with_user_info=%r 归一未留痕：%r"
                                 % (bad, notes))

    for bad in (None, "x", 5, {}, ["bad"],
                {"legacy": {"id": "1", "component_id": "1001"}}):
        d = make_player()
        d["vehicle_component_with_user_info"] = copy.deepcopy(bad)
        notes = []
        with _memory_player(d), patch.object(state, "log_note",
                                             side_effect=notes.append):
            try:
                common._grant_package(d, common._prize_package("200001"))
            except Exception as exc:  # noqa: BLE001
                raise AssertionError(
                    "_grant_package vehicle_component=%r 抛 %s: %s"
                    % (bad, type(exc).__name__, exc))
        vc = d.get("vehicle_component_with_user_info")
        if not isinstance(vc, dict):
            raise AssertionError(
                "vehicle_component_with_user_info=%r 应保持 dict：%r"
                % (bad, vc))
        if not any(isinstance(v, dict)
                   and str(v.get("component_id")) == "1001"
                   for v in vc.values()):
            raise AssertionError(
                "vehicle_component=%r 应建 1001 行：%r" % (bad, vc))

    # _chess_grant_gift 直调坏容器（list 夹杂非 dict 行 / dict / 标量）
    from handlers_impl import explore
    for bad in (None, "x", 5, {}, ["bad", {"item_id": "204", "number": "abc"}]):
        d = make_player()
        d["gift_with_user_info"] = copy.deepcopy(bad)
        notes = []
        with patch.object(state, "log_note", side_effect=notes.append):
            try:
                explore._chess_grant_gift(d, 204, 2)
            except Exception as exc:  # noqa: BLE001
                raise AssertionError(
                    "_chess_grant_gift gift_with_user_info=%r 抛 %s: %s"
                    % (bad, type(exc).__name__, exc))
        gifts = d.get("gift_with_user_info")
        if not isinstance(gifts, list):
            raise AssertionError("gift_with_user_info=%r 应归一为 list：%r"
                                 % (bad, gifts))
        row = next((x for x in gifts
                    if str(x.get("item_id")) == "204"), None)
        if not row or str(row.get("number")) not in ("2", "4"):
            raise AssertionError(
                "gift_with_user_info=%r 应建/累加 204 行：%r" % (bad, gifts))


def t_v023_merge_package_gem_pay_sangvis():
    """复核（2026-12-22）：_merge_package 统一下沉 gem_pay/sangvis 合并，
    避免 5079 全列奖包在任务/生涯/活动等合并点（quest.py/_merge_package 调用）
    的响应 Quest / 后续落账丢失 sangvis（11051/11052）与 gem_pay（1423/1432）。"""
    import copy
    from handlers_impl import common, quest, shop

    # 1) 11051 含 sangvis=3005，_merge_package 后必须保留
    p = common._prize_package("11051")
    eq(str(p.get("sangvis")), "3005", "11051 全列包含 sangvis=3005")
    dst = common._package()
    common._merge_package(dst, p)
    eq(dst.get("sangvis"), "3005",
       "_merge_package 不得丢 sangvis（11051）")
    eq(dst.get("item_ids"), "10604-1", "_merge_package 保留 item_ids")
    eq(dst.get("gift"), "400001-150", "_merge_package 保留 gift")
    dst2 = common._package()
    common._merge_package(dst2, common._prize_package("11051"))
    common._merge_package(dst2, common._prize_package("11052"))
    eq(dst2.get("sangvis"), "3005,3004",
       "两次合并 sangvis 按逗号串接：%r" % (dst2.get("sangvis"),))

    # 2) gem_pay 合并（1423 gem_pay=160）：累加、不丢
    pg = common._prize_package("1423")
    eq(int(pg.get("gem_pay") or 0), 160, "1423 全列包 gem_pay=160")
    dg = common._package()
    common._merge_package(dg, pg)
    common._merge_package(dg, pg)
    eq(int(dg.get("gem_pay") or 0), 320, "gem_pay 两次合并应累加 160+160")
    eq(dg.get("gift"), "100003-2,100003-2",
       "gem_pay 包同时保留 gift（CSV 串接口径）")

    # 3) 商城 _pkg_merge_full 与 _merge_package 同口径（smoke）
    dm = common._package()
    shop._pkg_merge_full(dm, p)
    eq(dm.get("sangvis"), "3005", "_pkg_merge_full 仍保留 sangvis")

    # 4) 生涯一键领取响应 Quest 保留 sangvis（5167 行 242/243 prize 11051/11052）
    import state as _state_mod
    row_242 = {"id": 242, "prize_id": 11051}
    row_243 = {"id": 243, "prize_id": 11052}
    dd = {"user_info": {"id": "42"}, "item_with_user_info": [],
          "gun_with_user_info": [], "sangvis_with_user_info": [],
          "gift_with_user_info": [], "commander_uniform_info": [],
          "furniture_with_user_info": [], "equip_with_user_info": {},
          "fairy_with_user_info": {}, "skin_with_user_info": {},
          "vehicle_component_with_user_info": {}, "battlepass_pt_item": {}}
    ledger = {"claimed": {}}

    def _mut_q(fn, note=""):
        return fn(dd)

    with patch.multiple(_state_mod, load=lambda: dd, mutate=_mut_q,
                        log_note=lambda msg: None,
                        now=lambda: 1797000000), \
            patch.object(quest, "_career_ledger_load",
                         side_effect=lambda: copy.deepcopy(ledger)), \
            patch.object(quest, "_career_ledger_save",
                         side_effect=lambda x: ledger.update(copy.deepcopy(x))), \
            patch.object(quest, "_career_quest_rows",
                         return_value=[row_242, row_243]), \
            patch.object(quest, "_career_progress_index",
                         return_value={}), \
            patch.object(quest, "_career_done_ids",
                         return_value={242, 243}), \
            patch.object(quest, "_career_claim_ids",
                         return_value=[242, 243]):
        resp = handlers.quick_get_quests_resource_in_mails(
            "42", {"type": 21, "param": 1})
    q = resp.get("Quest") if isinstance(resp, dict) else None
    if not isinstance(q, dict):
        raise AssertionError("生涯一键领取响应缺 Quest：%r" % (resp,))
    eq(q.get("sangvis"), "3005,3004",
       "生涯一键领取响应 Quest 必须保留 sangvis（11051/11052）：%r" % (q,))
    eq(q.get("item_ids"), "10604-1,605-2,514-220",
       "生涯一键领取响应 Quest item_ids 保留：%r" % (q.get("item_ids"),))

    # 5) 任务行 _quest_row_package 遇 sangvis 赏包不再丢
    qp = quest._quest_row_package({"prize_id": 11051})
    eq(qp.get("sangvis"), "3005", "_quest_row_package 应保留 sangvis")
    # 6) 活动累计领取 getEventAllPrize 的合并点同样保留
    merged = common._package()
    common._merge_package(merged, common._prize_package("11051"))
    eq(merged.get("sangvis"), "3005", "getEventAllPrize 合并口径保留 sangvis")


def t_v023_month_card_entrypoint_hooks():
    """复核 6：月卡每日结算三个挂接点（登录链/Index/home/Mall/staticTables）
    存在且在 load_l1_text 之前；home 内三处 settle/ensure 在 l1() 快照前；
    到期发一次、过期不发；实际调用 handlers.home / handlers.mall_static_tables
    验证结算落盘、幂等、跨日续发与 common.l1 缓存刷新。"""
    import copy
    import state
    from handlers_impl import common
    gsrc = open(os.path.join(ROOT, "server", "gfserver.py"),
                encoding="utf-8").read()
    i_mc = gsrc.find("handlers.settle_monthly_cards_now()")
    i_load = gsrc.find("text = load_l1_text()")
    if i_mc < 0 or i_load < 0 or i_mc > i_load:
        raise AssertionError("登录链月卡结算未挂在 load_l1_text 之前")
    home = gsrc.find('if key == "Index/home"')
    if home < 0 or "settle_monthly_cards_now()" not in gsrc[home:home + 800]:
        raise AssertionError("Index/home 未挂月卡每日结算")
    shop_src = open(os.path.join(ROOT, "server", "handlers_impl", "shop.py"),
                    encoding="utf-8").read()
    mall = shop_src.find("def mall_static_tables")
    if mall < 0 or "settle_monthly_cards_now()" not in shop_src[mall:mall + 4000]:
        raise AssertionError("Mall/staticTables 未挂月卡每日结算")
    # 复核 7：月卡/前线协议 pt 镜像同步下沉到 handlers_impl/index.py 的
    # Index/home handler，而不是只靠 gfserver 包装层。
    isrc = open(os.path.join(ROOT, "server", "handlers_impl", "index.py"),
                encoding="utf-8").read()
    hdef = isrc.find("def home(uid, req):")
    if hdef < 0:
        raise AssertionError("index.py 缺少 Index/home handler")
    hbody = isrc[hdef:hdef + 2200]
    for needle in ("settle_monthly_cards_now()", "ensure_battlepass_row_now()",
                   "settle_battlepass_pt_now()"):
        if needle not in hbody:
            raise AssertionError("index.home handler 缺少 %r" % needle)
    i_mc_h = hbody.find("settle_monthly_cards_now()")
    i_ens_h = hbody.find("ensure_battlepass_row_now()")
    i_bp_h = hbody.find("settle_battlepass_pt_now()")
    i_snap = hbody.find("d = l1()")
    if not (0 <= i_mc_h < i_snap and 0 <= i_ens_h < i_snap
            and 0 <= i_bp_h < i_snap):
        raise AssertionError(
            "index.home 月卡/协议 settle 必须在 d = l1() 快照前：%r/%r/%r/%r"
            % (i_mc_h, i_ens_h, i_bp_h, i_snap))

    now = state.now()
    d = {"user_info": {"id": "42", "gem": "0",
                       "monthlycard1_end_time": str(now + 86400),
                       "last_monthlycard1_recover_time": "0"},
         "explore_info": {}, "user_record": {}}
    with _TempL1(d) as t:
        eq(handlers.settle_monthly_cards_now(), 1, "到期月卡应结算一次")
        eq(int(t.read()["user_info"]["gem"]), 30, "card1 每日 30 钻")
        eq(handlers.settle_monthly_cards_now(), 0, "同日再次结算应幂等")
    d2 = {"user_info": {"id": "42", "gem": "0",
                        "monthlycard1_end_time": str(now - 1),
                        "last_monthlycard1_recover_time": "0"},
          "explore_info": {}, "user_record": {}}
    with _TempL1(d2) as t:
        eq(handlers.settle_monthly_cards_now(), 0, "过期月卡不再发每日权益")
        eq(int(t.read()["user_info"]["gem"]), 0, "过期月卡不得发钻")

    # 实际调用 Index/home 与 Mall/staticTables（临时 L1 + 临时 mail/battle
    # 路径），不能只靠源码字符串包含断言。
    day0 = common._bj_day_start(now)
    clock = {"now": day0 + 12 * 3600}
    base_d = {
        "user_info": {"id": "42", "gem": "0", "mp": "0", "ammo": "0",
                      "mre": "0", "part": "0",
                      "monthlycard1_end_time": str(clock["now"] + 10 * 86400),
                      "last_monthlycard1_recover_time": "0"},
        "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
        "user_record": {}, "item_with_user_info": [],
        "gun_with_user_info": [], "battlepass_with_user": [],
        "battlepass_pt_item": {}, "battlepass_pt_base": {},
        "mission_with_user_info": [], "kalina_with_user_info": {},
        "user_friend_info": {},
    }
    with patch.object(state, "now", lambda: clock["now"]):
        with _TempHomeEnv(copy.deepcopy(base_d)) as t:
            resp = handlers.home("42", {})
            f = t.read()
            eq(resp.get("gem"), 30,
               "真实 Index/home 结算后响应 gem=30（缓存已刷新）")
            eq(f["user_info"]["gem"], "30", "Index/home 结算 card1 30 钻落盘")
            eq(f["user_info"]["last_monthlycard1_recover_time"], str(day0),
               "Index/home 推进 card1 recover 到今日日界")
            resp2 = handlers.home("42", {})
            eq(resp2.get("gem"), 30,
               "Index/home 同日重复调用响应 gem 仍 30")
            eq(t.read()["user_info"]["gem"], "30",
               "Index/home 同日重复调用不重复发 30 钻")
            eq(t.read()["user_info"]["last_monthlycard1_recover_time"],
               str(day0), "Index/home 重复调用 recover 不变")

        with _TempHomeEnv(copy.deepcopy(base_d)) as t:
            os.utime(str(t.path), (clock["now"] - 3600,
                                   clock["now"] - 3600))
            common._cache.pop("l1", None)
            eq(common.l1()["user_info"].get("gem"), "0",
               "预热 common.l1 缓存为结算前旧档")
            resp = handlers.mall_static_tables("42", {})
            f = t.read()
            eq(f["user_info"]["gem"], "30",
               "真实 Mall/staticTables 结算 card1 30 钻落盘")
            eq(f["user_info"]["last_monthlycard1_recover_time"], str(day0),
               "Mall/staticTables 推进 card1 recover")
            eq(common.l1()["user_info"].get("gem"), "30",
               "Mall/staticTables 结算后 common.l1 缓存已刷新（不再读到旧 0）")
            eq(resp.get("monthlycard1_end_time"),
               base_d["user_info"]["monthlycard1_end_time"],
               "staticTables 响应月卡到期时间读结算后的 L1")
            resp2 = handlers.mall_static_tables("42", {})
            eq(t.read()["user_info"]["gem"], "30",
               "Mall/staticTables 同日重复调用不重复发钻")
            clock["now"] += 86400
            resp3 = handlers.mall_static_tables("42", {})
            f3 = t.read()
            eq(f3["user_info"]["gem"], "60",
               "Mall/staticTables 跨日再结算 → 累计 60 钻")
            eq(f3["user_info"]["last_monthlycard1_recover_time"],
               str(common._bj_day_start(clock["now"])),
               "Mall/staticTables 跨日推进 recover 到新日界")
            clock["now"] = day0 + 12 * 3600


def t_v023_battlepass_entrypoints_and_row_template():
    """复核 3：登录 settle 会 ensure 当期行并快照基数；无当期行时视图按新期
    0 显示（不再旧期满级）；新行 paid_bonus 模板为 '0'；登录/首页挂接。"""
    import copy
    import json as _json
    import state
    from handlers_impl import shop

    bp_now = "2026-12-28 12:00:00"

    def fake():
        return {
            "user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                          "part": "0"},
            "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
            "user_record": {}, "item_with_user_info": [
                {"id": "9000001", "item_id": "10606", "number": "810",
                 "last_recover_time": "0"}],
            "gun_with_user_info": [], "kalina_with_user_info": {},
            "battlepass_pt_item": {"10606": "810"},
            "battlepass_with_user": [
                {"id": "384939", "user_id": "42", "battlepass_id": "43",
                 "free_bonus": "1,3", "paid_bonus": "0",
                 "extra_bonus": "1", "is_expired": "0",
                 "start_time": "1789315200"}],
        }

    with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
            _TempL1(copy.deepcopy(fake())) as t:
        eq(handlers._bp_current_id(), "46", "2026-12-28 应换到 46 期")
        direct = fake()
        direct['user_info']['gem'] = '100'
        with _memory_player(direct):
            eq(handlers.mall_gem_to_item('42', {'mall_id': 35, 'num': 1})['status'], 1, '在线换期直接购买')
            eq(direct['battlepass_pt_base']['46'], '810', '购买前快照')
            eq(shop._bp_current_pt(direct), 5, '首笔点数计入新期')
        eq(handlers._bp_pt_view(t.read()).get("10606"), "0",
           "无当期行时视图必须按新期 0，不得显示旧期满级")
        eq(handlers.ensure_battlepass_row_now(), 1, "首页 ensure 应建当期行")
        rows = [r for r in t.read()["battlepass_with_user"]
                if str(r.get("battlepass_id")) == "46"]
        eq(len(rows), 1, "应恰好建 1 行当期行")
        eq(rows[0].get("paid_bonus"), "0",
           "新行 paid_bonus 模板必须为 '0'（复核 3）")
        eq(str((t.read().get("battlepass_pt_base") or {}).get("46")), "810",
           "建行应快照当期 pt 基数 810")
        eq(handlers._bp_pt_view(t.read()).get("10606"), "0",
           "建行后新期 pt 仍从 0 起")
        eq(handlers.ensure_battlepass_row_now(), 0, "再次 ensure 应幂等")

    with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
            _TempL1(copy.deepcopy(fake())) as t:
        eq(handlers.settle_battlepass_pt_now(), 1,
           "登录 settle 应确保当期行（不再只同步镜像）")
        rows = [r for r in t.read()["battlepass_with_user"]
                if str(r.get("battlepass_id")) == "46"]
        eq(len(rows), 1, "登录 settle 应建当期行")
        eq(rows[0].get("paid_bonus"), "0", "登录 settle 新行模板 paid_bonus=0")
        eq(str((t.read().get("battlepass_pt_base") or {}).get("46")), "810",
           "登录 settle 应快照基数")
        eq(handlers.settle_battlepass_pt_now(), 0, "登录 settle 二次幂等")
        # 登录 Index/index 响应原文也要把 battlepass_pt_item 换成当期视图，
        # 落盘兼容镜像保持全局量 810；已是当期视图/非 JSON 时原样返回。
        raw_text = _json.dumps(t.read(), ensure_ascii=False)
        patched_text = shop.patch_battlepass_pt_login_text(raw_text)
        patched_obj = _json.loads(patched_text)
        eq(str((patched_obj.get("battlepass_pt_item") or {}).get("10606")), "0",
           "登录原文 patch 后 battlepass_pt_item[10606] 应为当期视图 0")
        eq(str((t.read().get("battlepass_pt_item") or {}).get("10606")), "810",
           "登录原文 patch 不修改落盘 L1 镜像 810")
        eq(shop.patch_battlepass_pt_login_text(patched_text), patched_text,
           "登录原文已是当期视图时原样返回（幂等）")
        eq(shop.patch_battlepass_pt_login_text("not json"), "not json",
           "非 JSON 文本原样返回不抛异常")

    # 复核：实际调用 Index/home（不能只查源码字符串）。临时 L1 + 临时
    # mail/battle 路径下，GF_BP_NOW=2026-12-28 应建出 46 期行、快照基数、
    # 同步镜像并让首页视图 10606 按新期从 0 起。
    with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
            patch.object(state, "now",
                         return_value=handlers._bp_epoch(bp_now)), \
            _TempHomeEnv(copy.deepcopy(fake())) as t:
        resp = handlers.home("42", {})
        f = t.read()
        rows_home = [r for r in f["battlepass_with_user"]
                     if str(r.get("battlepass_id")) == "46"]
        eq(len(rows_home), 1, "真实 Index/home 应建出 1 行 46 期行")
        eq(rows_home[0].get("paid_bonus"), "0",
           "Index/home 建出的 46 期行 paid_bonus='0'")
        eq(str((f.get("battlepass_pt_base") or {}).get("46")), "810",
           "Index/home 建行应快照基数 810")
        eq(str((f.get("battlepass_pt_item") or {}).get("10606")), "810",
           "Index/home 应把镜像 battlepass_pt_item[10606] 同步为 810")
        eq((resp.get("battlepass_pt_item") or {}).get("10606"), "0",
           "Index/home 响应视图 10606 按新期从 0 起")
        resp2 = handlers.home("42", {})
        f2 = t.read()
        eq(len([r for r in f2["battlepass_with_user"]
                if str(r.get("battlepass_id")) == "46"]), 1,
           "Index/home 再次调用不重复建 46 期行")
        eq(str((f2.get("battlepass_pt_item") or {}).get("10606")), "810",
           "Index/home 再次调用镜像仍为 810")
        eq((resp2.get("battlepass_pt_item") or {}).get("10606"), "0",
           "Index/home 再次调用视图仍为 0")

    # 复核（2026-12-22）：battlepass_with_user 坏容器（str/数字/bool/float/
    # dict/[None]）不得 AttributeError/TypeError → 登录链/首页/静态表 500；
    # dict 取 values 保留有效行并归一为 list 留痕，标量归一为 [] 留痕。
    from handlers_impl import common
    for _bad_rows in ("broken", 5, True, 3.5,
                      {"legacy": {"id": "384939", "user_id": "42",
                                  "battlepass_id": "45",
                                  "free_bonus": "", "paid_bonus": "0",
                                  "extra_bonus": "0", "is_expired": "1",
                                  "start_time": "0"}},
                      [None]):
        db_bad = copy.deepcopy(fake())
        db_bad["battlepass_with_user"] = copy.deepcopy(_bad_rows)
        notes_bp = []
        with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
                _TempL1(db_bad) as t, \
                patch.object(state, "log_note", side_effect=notes_bp.append):
            n_bad = handlers.settle_battlepass_pt_now()
            eq(n_bad, 1, "坏 battlepass_with_user=%r settle 应成功重建"
               % (type(_bad_rows).__name__,))
            f_bad = t.read()
            if not isinstance(f_bad.get("battlepass_with_user"), list):
                raise AssertionError(
                    "坏 battlepass_with_user=%r 应归一为 list：%r"
                    % (type(_bad_rows).__name__,
                       f_bad.get("battlepass_with_user")))
            rows46_bad = [r for r in f_bad["battlepass_with_user"]
                          if isinstance(r, dict)
                          and str(r.get("battlepass_id")) == "46"]
            eq(len(rows46_bad), 1, "坏档 settle 后建出 1 行 46 期")
            eq(str((f_bad.get("battlepass_pt_base") or {}).get("46")), "810",
               "坏档 settle 后快照基数 810")
        if not isinstance(_bad_rows, list):
            if not any("坏档已归一" in str(x) for x in notes_bp):
                raise AssertionError(
                    "坏 battlepass_with_user=%r 归一未留痕：%r"
                    % (type(_bad_rows).__name__, notes_bp))

    # 首页 ensure 同样不得被坏容器打 500（ensure_battlepass_row_now）
    db_bad_ens = copy.deepcopy(fake())
    db_bad_ens["battlepass_with_user"] = "broken"
    with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
            _TempL1(db_bad_ens) as t:
        eq(handlers.ensure_battlepass_row_now(), 1,
           "ensure_battlepass_row_now 坏 battlepass_with_user 应成功建行")
        rows_e = [r for r in t.read()["battlepass_with_user"]
                  if isinstance(r, dict)
                  and str(r.get("battlepass_id")) == "46"]
        eq(len(rows_e), 1, "首页 ensure 坏档后建出 1 行 46 期")

    # battlepass_pt_base 坏容器（非 dict / 坏数值）：_bp_pt_view/_bp_level
    # 不得 AttributeError；基数按 0 回退（pt=810 → 等级 28）。
    for _bad_base in ("x", 5, True, [None], {"46": "abc"}):
        db_base = copy.deepcopy(fake())
        db_base["battlepass_with_user"] = [
            {"id": "384940", "user_id": "42", "battlepass_id": "46",
             "free_bonus": "", "paid_bonus": "0", "extra_bonus": "0",
             "is_expired": "0", "start_time": "1798732800"}]
        db_base["battlepass_pt_base"] = copy.deepcopy(_bad_base)
        with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
                _TempL1(db_base) as t:
            view_b = handlers._bp_pt_view(t.read())
            eq(str(view_b.get("10606")), "810",
               "坏 battlepass_pt_base=%r 视图按基数 0 回退：pt=810"
               % (_bad_base,))
            eq(handlers._bp_level(t.read()), 28,
               "坏 battlepass_pt_base=%r 当期等级按基数 0 回退为 28"
               % (_bad_base,))
    # dict 行容器含非 dict 行：[dict, None] 也只读 dict 行，不抛异常
    eq(shop._bp_rows_read({"battlepass_with_user": [
        None, {"battlepass_id": "46", "extra_bonus": "1"}]}),
       [{"battlepass_id": "46", "extra_bonus": "1"}],
       "_bp_rows_read 跳过非 dict 行")

    # 复核（2026-12-22 前瞻）：_grant_prize 的 capture 返回实际落账 Package，
    # 且 got 形状保持 [{'package': pid}] 不变；battlepass_all_bonus 响应优先
    # 使用本次实际发放的 Package（当前 5187 奖包无 furniture/equip 不触发）。
    d_cap = {"user_info": {"id": "42", "mp": "0", "ammo": "0", "mre": "0",
                           "part": "0", "gem": "0", "core": "0"},
             "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
             "item_with_user_info": [], "battlepass_pt_item": {}}
    cap_pkgs = []
    got_cap = common._grant_prize(d_cap, "2702", capture=cap_pkgs)
    eq(got_cap, [{"package": "2702"}],
       "_grant_prize capture 不改变 got 形状")
    eq(len(cap_pkgs), 1, "capture 应收到 1 个实际落账 Package")
    eq(cap_pkgs[0].get("bp_pay"), 24, "实际 Package 含 bp_pay=24（2702）")
    eq(common._item_num(d_cap, 10603), 24,
       "capture 同时实际落账 item 10603×24")

    # 复核（2026-12-22）：非当期（43 期）请求 getAllBonus/getBonus 一律
    # status 0 且不改档/不写 changes.log（旧期行存在也不得按当期 pt 领奖）。
    with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
            _TempL1(copy.deepcopy(fake())) as t_old:
        before_old = t_old.read()
        eq(handlers.battlepass_all_bonus("42", {"battlepass_id": 43}),
           {"status": 0}, "非当期 getAllBonus 拒绝")
        for btype, param in ((1, 1), (2, 1), (99, 0)):
            eq(handlers.battlepass_get_bonus(
                "42", {"battlepass_id": 43, "type": btype, "param": param}),
               {"status": 0}, "非当期 getBonus type=%d 拒绝" % btype)
        eq(t_old.read(), before_old, "非当期拒绝不得改 L1")
        eq((t_old.path.parent / "l1.changes.log").exists(), False,
           "非当期拒绝不得写 changes.log")

    # 复核（2026-12-22）：user_info 坏容器 + 换期缺行时 _bp_ensure_row /
    # settle_battlepass_pt_now 不得 AttributeError；建行 user_id 空串并留痕。
    for _bad_ui in (None, "x", 5, True, 3.5, [1]):
        db_ui = copy.deepcopy(fake())
        db_ui["user_info"] = copy.deepcopy(_bad_ui)
        notes_ui_bp = []
        with patch.dict(os.environ, {"GF_BP_NOW": bp_now}), \
                _TempL1(db_ui) as t_ui, \
                patch.object(state, "log_note",
                             side_effect=notes_ui_bp.append):
            eq(handlers.settle_battlepass_pt_now(), 1,
               "user_info=%r 换期缺行 settle 应建当期行" % (_bad_ui,))
            rows_ui = [r for r in t_ui.read()["battlepass_with_user"]
                       if isinstance(r, dict)
                       and str(r.get("battlepass_id")) == "46"]
            eq(len(rows_ui), 1,
               "user_info=%r 换期缺行应建 1 行 46 期" % (_bad_ui,))
            eq(str(rows_ui[0].get("user_id")), "",
               "user_info=%r 建行 user_id 空串" % (_bad_ui,))
        if not any("user_info" in str(x) for x in notes_ui_bp):
            raise AssertionError("user_info=%r 换期建行未留痕：%r"
                                 % (_bad_ui, notes_ui_bp))

    isrc = open(os.path.join(ROOT, "server", "handlers_impl", "index.py"),
                encoding="utf-8").read()
    if "ensure_battlepass_row_now()" not in isrc:
        raise AssertionError("Index/home 未挂 ensure_battlepass_row_now")
    gsrc = open(os.path.join(ROOT, "server", "gfserver.py"),
                encoding="utf-8").read()
    i_s = gsrc.find("handlers.settle_battlepass_pt_now()")
    i_l = gsrc.find("text = load_l1_text()")
    if i_s < 0 or i_l < 0 or i_s > i_l:
        raise AssertionError("登录 settle_battlepass_pt_now 未挂在 load_l1_text 之前")
    i_patch = gsrc.find("patch_battlepass_pt_login_text(text)")
    if i_patch < 0 or i_patch < i_l:
        raise AssertionError(
            "登录响应文本必须在 load_l1_text 之后调用 "
            "patch_battlepass_pt_login_text：i_l=%r i_patch=%r"
            % (i_l, i_patch))


def t_v023_quickbuy_cost_bounds():
    """复核 4：quickBuyResource 超大/非法宝石成本在解析阶段拒绝（不回
    OverflowError、不扣钻不发资源）；int32 上限仍按单精度公式工作。"""
    from handlers_impl import shop

    n_bad_long = ("9" * 5000, "-" + "9" * 5000, "+" + "9" * 5000,
                  "1" + "0" * 5000, "0" * 5000 + "1", "²", "①", "⁰",
                  "-²")
    for bad in ((10 ** 40, 10 ** 400, 2 ** 31, -1, 1.5, "1e9", "abc",
                 True, None) + n_bad_long):
        eq(shop._parse_quick_buy_cost(bad), None,
           "非法/超上限成本应拒绝：%r" % (bad,))
    eq(shop._parse_quick_buy_cost(2 ** 31 - 1), 2 ** 31 - 1,
       "int32 上限是合法成本")
    eq(shop._parse_quick_buy_cost("2147483647"), 2 ** 31 - 1,
       "int32 上限十进制字符串仍合法")
    d = {"user_info": {"id": "42", "gem": "100", "mp": "0", "ammo": "0",
                       "mre": "0", "part": "0"},
         "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"}}
    with _memory_player(d):
        for raw in (10 ** 40, 10 ** 400) + n_bad_long:
            resp = handlers.mall_quick_buy_resource(
                "42", {"resource": {"mp": raw}})
            eq(resp, {'_quick_buy_error': 'invalid-gems'}, '超大/坏成本必须拒绝')
            eq(int(d["user_info"]["gem"]), 100,
               "超大/坏成本不得扣钻：%r" % (raw,))
            eq(int(d["user_info"]["mp"]), 0,
               "超大/坏成本不得发资源：%r" % (raw,))
    limit = 2 ** 31 - 1
    for req, gems, mp, explore_mp, reason in (
            ({'mp': limit}, limit, 0, 0, {'__raw_text__': 'error:1|请求参数错误。\n'}),
            (dict.fromkeys(('mp', 'ammo', 'mre', 'part'), 600_000_000), limit, 0, 0,
             {'__raw_text__': 'error:1|请求参数错误。\n'}),
            ({'mp': 100}, limit + 1, 0, 0, {'_quick_buy_error': 'invalid-gems'}),
            ({'mp': 100}, limit, limit - 831, 0, {'_quick_buy_error': 'invalid-gems'}),
            ({'mp': 100}, limit, 0, limit - 831, {'_quick_buy_error': 'invalid-gems'}),
    ):
        from copy import deepcopy
        import state
        seed = deepcopy(d)
        seed['user_info'].update(gem=str(gems), mp=str(mp))
        seed['explore_info']['mp'] = str(explore_mp)
        with _TempL1(seed) as t, _no_factory_writes(state):
            eq(handlers.mall_quick_buy_resource('42', {'resource': req}), reason)
            eq(t.read(), seed, '成本/发量/余额/双钱包超限整单零变动')

    # 多资源键合计与余额恰好相等：应成功扣到 0 并按单精度发全部资源。
    dm = {"user_info": {"id": "42", "gem": "110", "mp": "0", "ammo": "0",
                        "mre": "0", "part": "0"},
          "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"}}
    with _memory_player(dm):
        resp = handlers.mall_quick_buy_resource(
            "42", {"resource": {"mp": 100, "part": 10}})
        eq(resp, [], "多资源成本合计=余额应成功回 []")
        eq(dm["user_info"]["gem"], "0", "合计 110 钻应恰好扣到 0")
        eq(dm["user_info"]["mp"], "832", "mp cost=100 → 832")
        eq(dm["explore_info"]["mp"], "832", "explore_info mp 同步 832")
        eq(dm["user_info"]["part"], "27", "part cost=10 → 27（floor 27.7）")
        eq(dm["explore_info"]["part"], "27", "explore_info part 同步 27")


def t_v023_login_settle_order_and_item_creation_ids():
    """复核 3：登录链 settle 顺序（item id 修复在改名卡/load_l1_text 之前）；
    运行期新建 item 行（explore 特效、Dorm/get_data_cell）立即带实例 id。"""
    import state
    from handlers_impl import explore

    gsrc = open(os.path.join(ROOT, "server", "gfserver.py"),
                encoding="utf-8").read()
    # 复核（2026-12-22）：顺序断言限定在 Index/index 分支块内，并用按行锚定
    # 的正则匹配「实际调用行」（注释/死代码/日志文本不算），同时断言这些
    # settle 符号确实从 handlers 命名空间导出（与 handlers_impl 同一对象）。
    import handlers_impl as _handlers_impl_pkg
    m_block = re.search(
        r'(?m)^([ \t]*)if\s+key\s*==\s*["\']Index/index["\']\s*:', gsrc)
    if not m_block:
        raise AssertionError('gfserver.py 缺 if key == "Index/index": 分支')
    base_indent = len(m_block.group(1))
    block_lines = []
    for ln in gsrc[m_block.end():].splitlines(keepends=True):
        stripped = ln.strip()
        indent = len(ln) - len(ln.lstrip(" \t"))
        if stripped and indent <= base_indent:
            break
        block_lines.append(ln)
    block = "".join(block_lines)

    def _call_pos(name):
        needle = "handlers.%s()" % name
        mm = re.search(
            r'(?m)^[ \t]*(?:[A-Za-z_]\w*[ \t]*=[ \t]*)?'
            + re.escape(needle) + r'[ \t]*$', block)
        if not mm:
            raise AssertionError(
                "Index/index 分支内缺实际调用行 %s（注释/文本不算）：%r"
                % (needle, block[:600]))
        return mm.start()

    i_item = _call_pos("settle_item_ids_now")
    i_rename = _call_pos("settle_rename_card_now")
    i_favor = _call_pos("settle_gun_favor_now")
    i_att = _call_pos("settle_attendance_month_now")
    i_pre = _call_pos("settle_main_missions_precreate_now")
    i_unlock = _call_pos("settle_mission_unlocks_now")
    ml = re.search(r'(?m)^[ \t]*text = load_l1_text\(\)[ \t]*$', block)
    if not ml:
        raise AssertionError(
            "Index/index 分支内缺实际调用行 text = load_l1_text()")
    i_load = ml.start()
    if not (0 <= i_item < i_rename < i_favor < i_load):
        raise AssertionError(
            "登录顺序应为 settle_item_ids_now < settle_rename_card_now < "
            "settle_gun_favor_now < load_l1_text：%r/%r/%r/%r"
            % (i_item, i_rename, i_favor, i_load))
    if not (i_rename < i_att < i_load):
        raise AssertionError(
            "登录链必须在 load_l1_text 之前调用 settle_attendance_month_now："
            "%r/%r" % (i_att, i_load))
    if not (0 <= i_pre < i_unlock < i_load):
        raise AssertionError(
            "登录顺序应为 settle_main_missions_precreate_now < "
            "settle_mission_unlocks_now < load_l1_text：%r/%r/%r"
            % (i_pre, i_unlock, i_load))
    for _sym in ("settle_item_ids_now", "settle_rename_card_now",
                 "settle_gun_favor_now", "settle_attendance_month_now",
                 "settle_main_missions_precreate_now",
                 "settle_mission_unlocks_now", "settle_battlepass_pt_now",
                 "settle_monthly_cards_now", "settle_effects_now",
                 "settle_impulse_now"):
        _fn = getattr(handlers, _sym, None)
        eq(callable(_fn), True, "handlers 命名空间应导出可调用 %s" % _sym)
        eq(_fn, getattr(_handlers_impl_pkg, _sym, None),
           "handlers.%s 必须与 handlers_impl.%s 同一导出对象" % (_sym, _sym))

    d = {"user_info": {"id": "42"}, "item_with_user_info": []}
    with patch.object(explore, "_effect_item_ids", return_value=[7001, 7002]):
        eq(explore.settle_effects(d), 2, "应补 2 条特效道具")
        ids = [str(r.get("id") or "") for r in d["item_with_user_info"]]
        if any(not x.isdigit() for x in ids):
            raise AssertionError("特效道具新建行必须带数字 id：%r" % (ids,))
        eq(len(set(ids)), 2, "特效道具 id 必须唯一")
        snap = [dict(r) for r in d["item_with_user_info"]]
        eq(explore.settle_effects(d), 0, "二次调用幂等")
        eq(d["item_with_user_info"], snap, "二次调用不改字段")

    # Dorm/get_data_cell：首见行按满缓冲收取并建 item 14/15；新行必须带 id。
    now = state.now()
    dc = {"user_info": {"id": "42"},
          "explore_info": {"mp": "0", "ammo": "0", "mre": "0", "part": "0"},
          "item_with_user_info": [],
          "surplus_datacell_info": {"user_id": "42", "base": 0,
                                    "senior": 0}}
    with _TempL1(dc) as t:
        resp = handlers.dorm_get_data_cell("42", {})
        if not isinstance(resp, dict):
            raise AssertionError("dorm_get_data_cell 响应应为 dict：%r" % (resp,))
        rows = t.read()["item_with_user_info"]
        if len(rows) < 2:
            raise AssertionError("数据枢纽应建 item 14/15 行：%r" % (rows,))
        ids = [str(r.get("id") or "") for r in rows]
        if any(not x.isdigit() for x in ids):
            raise AssertionError("数据枢纽新建行必须带数字 id：%r" % (ids,))
        eq(len(set(ids)), len(ids), "数据枢纽新建 id 必须唯一")


def t_gift_effects_contract():
    """枪械送礼按5087全量生效：所有type3经验书+全部favor档位，并回实时刷新字段。

    旧实现只特判200001；其余23种经验礼物被扣库存却不加经验。普通礼物数值虽写入，
    响应又缺 all_favorup_gun，客户端好感条不即时更新。
    """
    from handlers_impl import factory
    def row(i, typ, favor=0, exp=0, skin=0):
        r = [0] * 14
        r[0], r[2], r[4], r[6], r[13] = i, typ, favor, skin, exp
        return r
    rows = [
        row(200001, 3, exp=3000), row(200023, 3, exp=10000),
        row(299999, 3, exp=7777),                 # 新id也必须按表生效，禁止硬编码白名单
        row(100001, 1, favor=1000), row(100021, 1, favor=30000),
        row(199999, 1, favor=50000),
        row(299998, 3, favor=1000, exp=3000),     # 同时加好感与经验
        row(400001, 4, exp=3000),                 # 铁血磁盘不得喂给枪
    ]
    def fake_stc(name):
        if name == "5087":
            return {"rows": rows}
        raise FileNotFoundError(name)
    def fake_advance(gun, gained, data=None):
        # 预览只算副本，实际发放才将回归任务记在当前事务内。
        eq(data is d if gun is d["gun_with_user_info"][0] else data is None, True, "经验试算与实际升级")
        old = int(gun.get("gun_exp") or 0)
        credited = max(0, min(int(gained), 100000 - old))
        if not credited:
            return 0
        total = old + credited
        gun["gun_exp"] = str(total)
        gun["gun_level"] = str(1 + total // 3000)
        gun["life"] = str(58 + total // 3000)
        return credited
    def player():
        return {"user_info": {"id": "42"}, "skin_with_user_info": {},
                "gun_with_user_info": [{"id": "1", "gun_id": "306", "gun_exp": "0",
                                        "gun_level": "1", "if_modification": "0",
                                        "favor": "500000", "favor_toplimit": "1000000",
                                        "life": "58"}],
                "gift_with_user_info": [{"item_id": str(r[0]), "number": "4"} for r in rows]}
    with patch.object(factory, "stc", side_effect=fake_stc), \
            patch.object(factory, "_advance_gun_exp", side_effect=fake_advance):
        for item, exp, num in ((200001, 3000, 1), (200023, 10000, 2), (299999, 7777, 1)):
            d = player()
            with _memory_player(d):
                resp = handlers.dorm_gift_to_gun("42", {"item_id": item, "gun_with_user_id": "1", "num": num})
            g = d["gun_with_user_info"][0]
            eq(int(g["gun_exp"]), exp * num, "每种经验书都按5087 exp×num加经验 %s" % item)
            eq(int(g["gun_level"]), 1 + exp * num // 3000)
            eq(resp["gun_exp"], resp["gf_gift_after"]["gun_exp"], "原生与热补丁经验应一致")
            eq(resp["gf_gift_after"]["gun_exp"], exp * num)
            eq(resp["gf_gift_after"]["gun_level"], int(g["gun_level"]))
            eq(resp["all_favorup_gun"], [{"gun_with_user_id": 1, "favor_afteradd": 500000}])
            eq(resp["add_favor"], 0)
            eq(int(d["gift_with_user_info"][rows.index(next(r for r in rows if r[0] == item))]["number"]), 4 - num)
        for item, favor, num in ((100001, 1000, 3), (100021, 30000, 4), (199999, 50000, 1)):
            d = player()
            with _memory_player(d):
                resp = handlers.dorm_gift_to_gun("42", {"item_id": item, "gun_with_user_id": "1", "num": num})
            g = d["gun_with_user_info"][0]
            eq(int(g["favor"]), 500000 + favor * num, "每个好感道具按5087 favor×num加好感 %s" % item)
            eq(resp["all_favorup_gun"], [{"gun_with_user_id": 1, "favor_afteradd": 500000 + favor * num}])
            eq(resp["add_favor"], favor * num)
            eq(resp["gf_gift_after"]["favor"], int(g["favor"]))
            eq(g["gun_exp"], "0")
            eq(int(d["gift_with_user_info"][rows.index(next(r for r in rows if r[0] == item))]["number"]), 4 - num)
        # 同一物品两列都有效时两者都生效，响应值与最终存档一致。
        d = player()
        with _memory_player(d):
            resp = handlers.dorm_gift_to_gun("42", {"item_id": 299998, "gun_with_user_id": "1", "num": 2})
        g = d["gun_with_user_info"][0]
        eq((int(g["gun_exp"]), int(g["favor"])), (6000, 502000))
        eq((resp["gf_gift_after"]["gun_exp"], resp["gf_gift_after"]["favor"]), (6000, 502000))
        eq(resp["all_favorup_gun"][0]["favor_afteradd"], 502000)
        # 铁血磁盘不能误喂战术人形：整单拒绝、道具/经验/好感零改动。
        d = player(); before = __import__("copy").deepcopy(d)
        with _memory_player(d):
            resp = handlers.dorm_gift_to_gun("42", {"item_id": 400001, "gun_with_user_id": "1", "num": 1})
        eq(resp, {"status": 0}); eq(d, before)
        # 满级/无经验空间：拒绝且不吞书、不加好感。
        d = player(); d["gun_with_user_info"][0]["gun_exp"] = "100000"
        before = __import__("copy").deepcopy(d)
        with _memory_player(d):
            resp = handlers.dorm_gift_to_gun("42", {"item_id": 200001, "gun_with_user_id": "1", "num": 1})
        eq(resp, {"status": 0}); eq(d, before)


def t_peer_lua_callbacks():
    """用合作者的 Lua 5.3 回调入口验证两套独立热修源，不使用活跃包代替。"""
    import runpy

    runpy.run_path(str(Path(ROOT) / "tools" / "tests" / "lua_callbacks.py"),
                   run_name="__main__")


# ------------------------------------------------------------------ 奖励、邮件与引导

@contextmanager
def _isolated_player(data, mails=()):
    """复用真实的 L1 锁、原子替换与邮件缓存，所有路径都指向本例的合成档。"""
    import tempfile
    from pathlib import Path
    import state
    from handlers_impl import common
    with tempfile.TemporaryDirectory(prefix="gf_player_", dir=active_scope().work) as folder:
        root = Path(folder)
        player, box = root / "l1.json", root / "mail.json"
        player.write_text(json.dumps(data), encoding="utf8")
        box.write_text(json.dumps(mails), encoding="utf8")
        with (patch.multiple(state, L1_FILE=player, L1_LOG=root / "changes.log",
                             L1_TMP=root / "l1.tmp"),
              patch.multiple(common, L1_FILE=str(player), MAIL_FILE=str(box),
                             _MAIL_PATH=box, _MAIL_TMP=root / "mail.tmp"),
              patch.dict(common._cache, {}, clear=True)):
            yield state


def t_battlepass_delta():
    """协议一键领只返回本次发放的奖包，单领重试不携带等级键。"""
    data = dict(user_info={"gem": "100"}, battlepass_pt_item={"10606": "60"},
                item_with_user_info=[dict(id="16000112", item_id="10606", number="60",
                                          last_recover_time="0")],
                battlepass_with_user=[dict(battlepass_id="45", free_bonus="", paid_bonus="",
                                           extra_bonus="0", is_expired="0")])
    with patch.dict(os.environ, GF_BP_NOW="2026-12-24 12:00:00"), _isolated_player(data) as state:
        from achievement_system import on_home

        # 已登录玩家已有成就基线；否则首次走 HTTP 会初始化独立账本，混入领奖差异。
        on_home("42")

        def claim():
            return handlers.dispatch("Battlepass/getAllBonus", "42", {"battlepass_id": 45})
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: claim(), range(2)))
        full, empty = sorted(replies, key=lambda r: len(r["free_bonus"]), reverse=True)
        eq(set(full["free_bonus"]), {"1", "3"}, "只有本次新增等级")
        eq({level: {k: v for k, v in pkg.items() if v}
            for level, pkg in full["free_bonus"].items()},
           {"1": {"gift": "200001-40"}, "3": {"item_ids": "506-40"}},
           "除 schema 的空字段外，奖包不得携带无关奖励")
        eq(full["paid_bonus"], {})
        eq(full["extra_bonus"], {})
        eq(empty, {"battlepass_id": 45, "free_bonus": {}, "paid_bonus": {},
                   "extra_bonus": {}}, "并发的另一请求没有增量")
        saved = state.load()
        eq(saved["gift_with_user_info"], [{"item_id": "200001", "number": "40"}])
        eq(handlers._item_num(saved, 506), 40, "并发实际只发一次道具")
        row = saved["battlepass_with_user"][0]
        eq(row["free_bonus"], "1,3")
        eq({lv: {k: v for k, v in pkg.items() if v}
            for lv, pkg in json.loads(row["free_bonus_pkg"]).items()},
           full["free_bonus"], "响应等于实际落账奖包的非空字段")
        for kind in (1, 2):
            req = dict(type=kind, param=1, battlepass_id=45)
            eq(handlers.dispatch("Battlepass/getBonus", "42", req), {"bonus": {}})
        eq(_gateway_request(state, "Battlepass/getAllBonus", {"battlepass_id": 45}), empty,
           "无增量仍走普通成功信封")
        eq(state.load(), saved)


def t_battlepass_mixed():
    """5079 奖包 120025 同时含道具和礼物，七列投影会丢礼物。"""
    data = dict(user_info={"gem": "100"}, battlepass_pt_item={"10606": "720"},
                item_with_user_info=[dict(id="16000112", item_id="10606", number="720",
                                          last_recover_time="0")],
                battlepass_with_user=[dict(battlepass_id="1", free_bonus="", paid_bonus="",
                                           extra_bonus="1", is_expired="0")])
    with patch.dict(os.environ, GF_BP_NOW="2022-09-04 12:00:00"), _isolated_player(data) as state:
        req = {"battlepass_id": 1}
        reply = handlers.dispatch("Battlepass/getAllBonus", "42", req)
        package = reply["paid_bonus"]["25"]
        eq({k: v for k, v in package.items() if v},
           {"item_ids": "41-30", "gift": "30001-1"}, "混合奖包只含本级实际奖励")
        saved = state.load()
        stored = json.loads(saved["battlepass_with_user"][0]["paid_bonus_pkg"])["25"]
        eq({k: v for k, v in stored.items() if v}, package,
           "混合奖包响应与实际落账 Package 的非空字段一致")
        eq(handlers._item_num(saved, 41), 90)  # 第 5、15、25 级各 30
        eq([r["number"] for r in saved["gift_with_user_info"] if r["item_id"] == "30001"], ["1"])
        eq(handlers.dispatch("Battlepass/getAllBonus", "42", req)["paid_bonus"], {})
        eq(state.load(), saved)


def t_skin_gift_reject():
    """空库坏序号、连续拒单和成功前后交错，客户端实例号都不可复用。"""
    from handlers_impl import factory
    data = dict(user_info={"id": "42"}, furniture_id_seq="bad",
                gun_with_user_info=[dict(id="9", gun_id="20065", favor="1000")],
                gift_with_user_info=[dict(item_id="6505", number="1")])
    def give(item=6505, num=1):
        req = dict(item_id=item, num=num, gun_with_user_id=9)
        return handlers.dispatch("Dorm/skinToGun", "42", req)
    with (patch.object(factory, "_skin_gift_furniture_seq", 0, create=True),
          _isolated_player(data) as state, patch.object(state, "save", wraps=state.save) as save):
        rejected = [give(0), give(0), give(6505.0), give(True), give(num=1.5), give(num=True)]
        eq([r["status"] for r in rejected], [0] * 6)
        eq(state.load(), data)
        save.assert_not_called()
        good = give("6505", "1")
        last = give()
        ids = [r["dorm_with_user_id"] for r in rejected + [good, last]]
        eq(ids, list(range(1, 9)))
        eq(last["status"], 0)
        eq(save.call_count, 1)
        saved = state.load()
        eq(saved["furniture_id_seq"], ids[-2])
        eq(saved["furniture_with_user_info"][0]["id"], str(ids[-2]))
        eq(saved["gift_with_user_info"][0]["number"], "0")


def t_skin_gift_race():
    """十二次并发只成功一笔，临时 ID 避开大于序号的旧实例。"""
    from handlers_impl import factory
    data = dict(user_info={"id": "42"}, furniture_id_seq=2,
                furniture_with_user_info=[dict(id="20", furniture_id="201")],
                gun_with_user_info=[dict(id="9", gun_id="20065", favor="1000")],
                gift_with_user_info=[dict(item_id="6505", number="1")])
    req = dict(item_id=6505, num=1, gun_with_user_id=9)
    with (patch.object(factory, "_skin_gift_furniture_seq", 0, create=True),
          _isolated_player(data) as state, patch.object(state, "save", wraps=state.save) as save,
          ThreadPoolExecutor(12) as pool):
        replies = list(pool.map(lambda _: handlers.dispatch("Dorm/skinToGun", "42", req), range(12)))
        eq(sorted(r["dorm_with_user_id"] for r in replies), list(range(21, 33)))
        eq(sum(r.get("status") != 0 for r in replies), 1)
        eq(save.call_count, 1)
        eq(state.load()["gun_with_user_info"][0]["favor"], "51000")


def t_exact_rank_achievements():
    """按精确星级计数。缺 rank 的新装备从 5038 取值，旧档已完成项不能撤回或补发。"""
    import achievement_system as ach
    from handlers_impl import common
    data = dict(gun_with_user_info=[{"gun_id": "46"}, {"gun_id": "9121"}],
                equip_with_user_info=[{"equip_id": "4"}, {"rank": "4"}, {"equip_id": 4}])
    def counters():
        c = ach.snapshot_counters(data)
        return [c[p % n] for p in ("if_rank%d_gun", "get_equip_rank%d") for n in (3, 4, 5)]
    eq(counters(), [0, 0, 1, 0, 1, 2])
    rows = ach._stc_zip_rows
    with patch.object(ach, "_stc_zip_rows", side_effect=lambda tid:
                      [[], [4], ["4", "", "", "5"]] if tid == 5038 else rows(tid)):
        eq(counters(), [0, 0, 1, 0, 1, 2])
    data["achievement_progress"] = {"accomplish_achievement_ids": "28"}
    with _isolated_player(data) as state:
        ach.on_home("42")
        eq(ach.on_home("42")[1], [])
        saved = state.load()
        done = set(saved["achievement_progress"]["accomplish_achievement_ids"].split(","))
        eq(done & {"27", "28", "29", "184", "185", "186"}, {"28", "29", "185", "186"})
        eq("28" in saved["_achievement_meta"]["rewarded_ids"], True)
        ids = [m["sub_id"] for m in common.mails_content()]
        eq((ids.count("28"), ids.count("29")), (0, 1))


def t_guide_progress():
    """两个引导路由只能按位推进，拒绝整组、超限和合并后全满，旧档保留尾部。"""
    def course(n, bits):
        return [int(i in bits) for i in range(n)]

    def post(route, bits):
        doc = {"course": course(221, bits)}
        raw = doc if route == "Index" else json.dumps(doc)
        return json.loads(handlers.dispatch(route + "/guide", "42", {"guide": raw})["guide"])

    for size in (93, 221, 247):
        initial = dict(course=course(size, {4, 246}), extra=7)
        data = dict(user_info={"id": "42"}, guide_info={"guide": json.dumps(initial)})
        with _isolated_player(data) as state, patch.object(state, "save", wraps=state.save) as save:
            for path in ("Index", "Mission"):
                eq(post(path, range(221)), initial)
                eq(post(path, range(80)), initial)
            save.assert_not_called()
            post("Index", {11, 12})
            replied = post("Mission", {7, 10})
            expected = course(max(size, 221), {4, 7, 10, 11, 12, 246})
            eq(replied, dict(course=expected, extra=7))
            eq(post("Index", {11}), replied)
            eq(save.call_count, 2)
            eq(json.loads(state.load()["guide_info"]["guide"]), replied)
    almost = {"course": [1] * 220 + [0]}
    with (_isolated_player({"guide_info": {"guide": json.dumps(almost)}}) as state,
          patch.object(state, "save") as save):
        eq(post("Mission", {220}), almost)
        save.assert_not_called()


def t_mall_gun_delta():
    """商店两种付款路径均只回本单新增人形，余额不足不写，普通礼包不增加字段。"""
    import event_control
    from handlers_impl import common
    token = next(r for r in common.stc("mall_info") if str(r["id"]) == "342")
    old = dict(id="7000041", gun_id="16", team_id="2")
    for event in (False, True):
        data = dict(user_info=dict(id="42", gem="1", gem_pay="9", gun_collect="16"),
                    gun_with_user_info=[old], item_with_user_info=[dict(item_id="100010", number="1")])
        with (patch.object(event_control, "active_shop_row_by_id", return_value=token if event else None),
              _isolated_player(data) as state, patch.object(state, "save", wraps=state.save) as save):
            def buy():
                return handlers.dispatch("Mall/gemToGiftbag", "42", {"mall_id": 342, "num": 1})
            with ThreadPoolExecutor(2) as pool:
                both = list(pool.map(lambda _: buy(), range(2)))
            eq(sorted(both, key=lambda x: x["status"]),
               [{"status": 0}, {"status": 1, "gf_gun_add_list": [{"id": "7000042", "gun_id": "46"}]}])
            eq(save.call_count, 1)
            saved = state.load()
            eq(saved["gun_with_user_info"][0], old)
            eq(len(saved["gun_with_user_info"]), 2)
            eq((saved["user_info"]["gem"], common._item_num(saved, 100010)),
               ("1", 0) if event else ("0", 1))
    with (patch.object(event_control, "active_shop_row_by_id", return_value=None),
          _isolated_player(data) as state):
        eq(handlers.dispatch("Mall/gemToGiftbag", "42", {"mall_id": 98007}), {"status": 1})
        eq(state.load()["gun_with_user_info"], [old])


def _supply_player(start):
    d = _player()
    d["user_record"] = dict(seven_type=3, seven_start_time=start, seven_attendance_days="")
    d["kalina_with_user_info"] = {"send_mail_time": str(start + 14 * 86400)}
    return d


def t_month_and_seven_supply():
    """五个 2702 日同测：活动从上月或本月中途开始、断登后补给按登录次数推进。"""
    from handlers_impl import common, index
    for day in (3, 10, 17, 24, 31):
        midnight = 1796054400 + (day - 1) * 86400  # 北京 2026-12-01 零点起
        start = midnight - 3 * 86400
        data = _supply_player(start)
        data["user_record"]["seven_period_start"] = "99"  # 旧月签残留，绝不可作为活动起点
        data["user_record"].update(attendance_type1_day=str(day - 1), attendance_claim_ym="2026-12",
                                   attendance_claim_day=str(midnight - 86400), attendance_type1_time=str(midnight))
        with _isolated_player(data) as state, patch.object(state, "now", return_value=start) as clock:
            eq(index.index_seven_attendance("42", {})["seven_attendance_days"], "1")
            clock.return_value = midnight
            with patch.object(index, "l1", return_value=data):
                first = index.attendance("42", {})
                with patch.object(state, "save", wraps=state.save) as save:
                    again = index.attendance("42", {})
                    eq(save.call_count, 0, "同日重发不写 L1")
            eq([first["gf_signed_day"], again["gf_signed_day"]], [day, 0])
            for out in (first, again):
                eq((out["seven_start_time"], out["seven_attendance_days"]), (start, "1,4"))
                eq(out["attendant1"], dict(attendance_type1_day=1 if day == 31 else day + 1,
                                          attendance_type1_time=midnight + 86400))
                eq(len(out["attendance_type1"]), 31)
                eq(out["attendance_type1"][day - 1]["prize_id"], 2702)
                eq((out["attendance_type2"], out["attendant2"]), ([], {}))
            saved = state.load()
            eq((common._item_num(saved, 10603), saved["user_info"]["bp_pay"]), (24, "24"))
            rec = saved["user_record"]
            eq((rec["attendance_type1_day"], rec["attendance_claim_ym"]), (str(day), "2026-12"))
            eq((rec["seven_start_time"], rec["seven_attendance_days"], rec["seven_period_start"]),
               (start, "1,4", "99"))
            eq(saved["seven_login_supply"]["days"], [1, 4])
            eq([(m["type"], m["sub_id"]) for m in common.mails_content()], [("14", "1"), ("14", "2")])


def t_month_parallel_and_legacy():
    """同日并发只记一次，兼容空记录及已领但缺本地标记的旧档，黑卡镜像立即刷新。"""
    from handlers_impl import common, index
    from threading import Barrier
    day3 = 1796054400 + 2 * 86400
    with _isolated_player({"user_record": None}) as state, patch.object(state, "now", return_value=day3) as clock:
        gate = Barrier(8, timeout=10)
        def sign(_):
            gate.wait()
            return index.attendance("42", {})["gf_signed_day"]
        with ThreadPoolExecutor(8) as pool:
            eq(sorted(pool.map(sign, range(8))), [0] * 7 + [1])
        eq(state.load()["user_info"]["core"], "100")
        legacy = state.load()
        for key in ("attendance_claim_day", "attendance_claim_ym"):
            legacy["user_record"].pop(key)
        state.save(legacy)
        eq(index.attendance("42", {})["gf_signed_day"], 0)
        eq(state.load(), legacy)
        clock.return_value = day3 + 4 * 86400
        result = index.attendance("42", {})
        eq((result["gf_signed_day"], result["attendant1"]["attendance_type1_day"]), (2, 3))
        saved = state.load()
        eq((saved["user_record"]["attendance_type1_day"], common._item_num(saved, 45)), ("2", 200))
        eq(common._item_num(saved, 10603), 0)
        clock.return_value += 86400
        eq(index.attendance("42", {})["gf_signed_day"], 3)
        saved = state.load()
        eq((common._item_num(saved, 10603), saved["user_info"]["bp_pay"]), (24, "24"))
        for day in range(4, 8):
            clock.return_value += 86400
            eq(index.attendance("42", {})["gf_signed_day"], day)
        saved = state.load()
        eq((common._item_num(saved, 43), saved["user_info"]["blackCardExchange"]), (3, "3"))
        eq("seven_period_start" in saved["user_record"], False)


def t_month_rollover_and_abort():
    """排队跨月取锁内日期。奖包不全时整笔回滚，重试仍能正常签。"""
    from handlers_impl import battle_settle, common, index
    feb = 1801411200  # 北京 2027-02-01 零点
    with _isolated_player({}) as state, patch.object(state, "now", return_value=feb - 1) as clock:
        load = state.load
        def enter():
            clock.return_value = feb
            return load()
        with patch.object(battle_settle, "_settle_seven_login_now"), patch.object(state, "load", enter):
            result = index.attendance("42", {})
        eq((result["gf_signed_day"], len(result["attendance_type1"])), (1, 28))
        eq(state.load()["user_info"]["core"], "100")
        clock.return_value += 86400
        eq(index.attendance("42", {})["gf_signed_day"], 2)
        clock.return_value += 86400
        before = state.L1_FILE.read_bytes()
        with patch.object(common, "_prize_all_row", return_value={}):
            try:
                index.attendance("42", {})
            except ValueError:
                pass
            else:
                raise AssertionError("奖包缺失仍签入")
        eq(state.L1_FILE.read_bytes(), before)
        eq(index.attendance("42", {})["gf_signed_day"], 3)
        eq(common._item_num(state.load(), 10603), 24)
        eq(state.load()["user_info"]["bp_pay"], "24")


def t_month_int32_wire_and_new_year_order():
    """服务器按北京日界实际发奖；旧端 Int32 只限制回包，队列里旧请求不能回退。"""
    from datetime import datetime, timedelta, timezone
    from threading import Event, current_thread
    from handlers_impl import common, index

    bj = timezone(timedelta(hours=8))
    jan19 = int(datetime(2038, 1, 19, tzinfo=bj).timestamp())
    limit = (1 << 31) - 1
    with _isolated_player({}) as state, patch.object(state, 'now', return_value=jan19) as clock:
        for n, today in enumerate((jan19, jan19 + 86400), 1):
            clock.return_value = today
            first = _gateway_request(state, 'Index/attendance', {})
            with _no_factory_writes(state):
                again = _gateway_request(state, 'Index/attendance', {})
            eq((first['gf_signed_day'], again['gf_signed_day']), (n, 0))
            expected = {'attendance_type1_day': n + 1, 'attendance_type1_time': limit}
            eq(first['attendant1'], expected)
            eq(again['attendant1'], expected)
            saved = state.load()
            rec = saved['user_record']
            eq((rec['attendance_claim_ym'], rec['attendance_claim_day'],
                rec['attendance_type1_day'], rec['attendance_type1_time']),
               ('2038-01', str(today), str(n), str(today + 86400)))
            before = state.L1_FILE.read_bytes()
            projected = json.loads(index.prepare_attendance_login(before.decode('utf-8')))['user_record']
            eq({k: int(projected[k]) for k in expected}, expected)
            eq(state.L1_FILE.read_bytes(), before)
            eq(saved['user_info']['core'], '100')
            eq(common._item_num(saved, 45), 200 if n == 2 else 0)

    jan1 = int(datetime(2027, 1, 1, tzinfo=bj).timestamp())
    dec31 = jan1 - 86400
    initial = {'user_info': {'core': '200'}, 'user_record': {
        'attendance_claim_ym': '2026-12', 'attendance_type1_day': '30',
        'attendance_claim_day': str(dec31 - 86400), 'attendance_type1_time': str(dec31)}}
    waiting, release = Event(), Event()
    with _isolated_player(initial) as state, patch.object(state, 'now', return_value=jan1 - 1) as clock:
        actual = handlers.HANDLERS['Index/attendance']
        new_thread = current_thread()

        def queued_handler(uid, req):
            if current_thread() is not new_thread:
                waiting.set()
                if not release.wait(10):
                    raise AssertionError('旧请求未获准进入签到事务')
            return actual(uid, req)

        # 旧请求已到达实际分发路由，暂停在事务之前；新请求先真实落盘。
        with patch.dict(handlers.HANDLERS, {'Index/attendance': queued_handler}), \
                ThreadPoolExecutor(max_workers=1) as pool:
            old = pool.submit(handlers.dispatch, 'Index/attendance', '42', {})
            try:
                eq(waiting.wait(10), True, '旧请求应在北京午夜前到达路由')
                clock.return_value = jan1
                first = _gateway_request(state, 'Index/attendance', {})
                eq(first['gf_signed_day'], 1)
                eq(first['attendance_type1'][0]['start_time'], '2027-01-01 00:00:00')
                saved = state.load()
                rec = saved['user_record']
                eq((rec['attendance_claim_ym'], rec['attendance_claim_day'],
                    rec['attendance_type1_day'], rec['attendance_type1_time']),
                   ('2027-01', str(jan1), '1', str(jan1 + 86400)))
                eq(saved['user_info']['core'], '300')
                eq(common._item_num(saved, 10603), 0, '旧月第 31 格未误发')
                with _no_factory_writes(state):
                    release.set()
                    late = old.result(timeout=10)
                eq(late['gf_signed_day'], 0)
                eq(late['attendant1'], first['attendant1'])
                eq(late['attendance_type1'], first['attendance_type1'])
                eq(state.load(), saved, '旧请求不得回退锚点、奖励或进度')
            finally:
                release.set()


def t_seven_supply_claim():
    """同日两封只可见一封；一键领、单领重试与冷读都按日期去重。"""
    from handlers_impl import common, battle_settle as bs
    start = 1797696000
    day = dict(type="14", sub_id="1", if_received="0", start_time=str(start),
               end_time=str(start + 14 * 86400 - 1), core="5", item_ids="506-500")
    mails = [dict(day, id=str(i)) for i in (41, 42)]
    with _isolated_player(_supply_player(start), mails) as state, patch.object(state, "now", return_value=start) as clock:
        bounds = [dict(day, sub_id="2", start_time=str(start + 1)),
                  dict(day, sub_id="3", end_time=str(start - 1))]
        eq(common._client_mails(mails + bounds), mails[:1])
        handlers.settle_daily_mail_now()
        r = bs.quick_get_resource_in_mails("42", {})
        eq((r["list"], r["index_getmaillist"], r["mail_list"]), ([], [], {}))
        common._cache.clear()
        eq(bs.get_mail_resource("42", {"mail_id": 42})["list"], [])
        saved = state.load()
        eq((saved["user_info"]["core"], common._item_num(saved, 506)), ("5", 500))
        eq(saved["seven_login_supply"]["paid"], [1])
        eq([m["if_received"] for m in common.mails_content()], ["1", "1"])
        clock.return_value += 86400
        handlers.settle_daily_mail_now()
        eq(state.load()["user_record"]["seven_attendance_days"], "1,2")
        eq([m["sub_id"] for m in common._client_mails(common.mails_content())], ["2"])


def t_seven_supply_interrupted():
    """L1 已提交、邮件落盘中断后，重试仅修复领取标志。"""
    from handlers_impl import common, battle_settle as bs
    start = 1797696000
    with _isolated_player(_supply_player(start)) as state, patch.object(state, "now", return_value=start):
        handlers.settle_daily_mail_now()
        mail, = common.mails_content()
        req = {"mail_with_user_id": mail["id"]}
        with patch.object(bs, "_save_mails", side_effect=OSError("injected")):
            try:
                bs.get_mail_resource("42", req)
            except OSError:
                pass
            else:
                raise AssertionError("邮件写盘中断未触发")
        common._cache.clear()
        eq(common.mails_content()[0]["if_received"], "0")
        eq(state.load()["seven_login_supply"]["paid"], [1])
        eq(bs.get_mail_resource("42", req)["list"], [])
        common._cache.clear()
        eq(common.mails_content()[0]["if_received"], "1")
        saved = state.load()
        eq((saved["user_info"]["core"], common._item_num(saved, 506)), ("5", 500))


# ------------------------------------------------------------------ 工厂强化与锚定构筑

_EAT_FOUR = dict(gun_with_user_id=1, food=[2, 3, 4, 5], item9_num=0)
_WISH_SEVEN = dict(event_id=4916, build_slots=[3, 5, 7, 9, 11, 13, 15], if_quick=1)


def _factory_player(part=3376, contracts=9, quick=8, selected=True):
    """合成 4916 活动、290 配方与已占用的 1 号槽。费用仍查实际 5005/5068。"""
    wallet = dict(mp="14758", ammo="5210", mre="26116", part=str(part))
    event = dict(id="4916", code="wishGunDevelop", start_time=1796054400, end_time=1798732799,
                 condition="develop_type:1;gun_pool:148,245,290,292,365,423,185,212,262,288,336,394,421;"
                           "rank_weight_add_num:1200,1200,1200,1200,1200,1200,250,250,250,250,250,250,250;"
                           "wish_griffin_num:50,50,50,50,50,50,25,25,25,25,25,25,25;wish_gun_num:1")
    target = dict(event_id="4916", wish_gun="290", wish_gun_num="", wish_gun_count="",
                  wish_gun_probability="12", wish_gun_probability_add="0")
    guns = [dict(id="1", gun_id="1", gun_level="50", gun_exp="221000")]
    guns.extend(dict(id=str(i), gun_id=str(gid), gun_exp="100") for i, gid in
                enumerate((423, 423, 423, 5), 2))
    return dict(user_info=dict(wallet, id="42", maxgun="100", max_build_slot="16"),
                explore_info=wallet, gun_with_user_info=guns,
                item_with_user_info=[dict(item_id=str(k), number=str(n))
                                     for k, n in ((1, contracts), (3, quick), (9, 2))],
                develop_act_info=[dict(build_slot="1", gun_id="2")], _build_pending={"1": "2"},
                event_info={"4916": event}, wish_gun_with_user_info=[target] if selected else [])


@contextmanager
def _factory_case(data):
    # 这组夹具的 7 槽用 7 张券；真实配置、缺省与坏配置由 t_v023_wish_quick_cost_and_invalid 覆盖。
    from handlers_impl import sangvis
    with (_isolated_player(data) as state, patch.object(state, "now", return_value=1798134753),
          patch.object(sangvis, '_wish_quick_input', return_value=1),
          patch("random.randrange", return_value=9999), patch("random.random", return_value=0.0)):
        yield state


def _factory_request(state, action, req, error=""):
    return _gateway_request(state, "Gun/" + action, req, error)


def _gateway_request(state, action, req, error="", *, ack=False):
    """用一次性会话走真实网关，拒单必须走 506 的提示分支，不能回成功信封。"""
    from urllib.parse import urlencode
    import gfserver
    session = os.urandom(16).hex()
    form = urlencode({"uid": "42", "outdatacode": gfserver.gfcrypto.encode_bytes(
        json.dumps(req), session)})
    h = gfserver.Handler.__new__(gfserver.Handler)
    h._send = lambda code, body, ctype=None: (code, body, ctype)
    import achievement_system
    with (patch.multiple(gfserver, LOG_DIR=str(state.L1_FILE.parent), sign_of=lambda uid: session),
          patch.object(achievement_system, "after_request", wraps=achievement_system.after_request) as after,
          patch.object(gfserver, "logline") as log):
        code, body, ctype = h.serve_gateway("/index.php/1000" + action, {}, form.encode())
    eq(code, 200)
    eq(any("achievement after_request failed" in str(c) for c in log.call_args_list), False)
    if error:
        eq(body.startswith("#"), False, action + " 拒单误回成功信封")
        eq((ctype, body), ("text/plain", "error:202|" + error), action)
        after.assert_not_called()
        return
    after.assert_called_once()
    if ack:
        eq(body.startswith("#"), False, action)
        eq(gfserver.gfcrypto.decode(body, session), b"[]", action)
        return
    eq(body[:1], "#", action + " " + (body if body.startswith("error:") else ""))
    return json.loads(gfserver.gfcrypto.decode(body[1:], session))


@contextmanager
def _no_factory_writes(state):
    def snapshot(path):
        if path.exists():
            stat = path.stat()
            return stat.st_ino, stat.st_mtime_ns, path.read_bytes()
    files = state.L1_FILE, state.L1_LOG
    before = [snapshot(p) for p in files]
    with patch.object(state, "save", wraps=state.save) as save:
        yield
        eq(save.call_count, 0, "拒单 save 次数")
    for path, old in zip(files, before):
        eq(snapshot(path) == old, True, path.name + " inode/mtime/内容")
    eq(state.L1_TMP.exists(), False)


def t_batch_gateway():
    """补零件、买两种契约、八连。未满足条件时不得回零枪或落盘。"""
    d = _factory_player(part=6, contracts=4, quick=3, selected=False)
    d["user_info"].update(gem="4468", gem_pay="999")
    d.update(gun_with_user_info=[], develop_act_info=[], _build_pending={}, outhouse_establish_info=[])
    req = dict(mp=430, ammo=430, mre=430, part=140, build_quick=1, build_multi=8)
    with _isolated_player(d) as state:
        def wallet():
            saved = state.load()
            u = saved["user_info"]
            return (int(u["gem"]), int(u["part"]), handlers._item_num(saved, 1),
                    handlers._item_num(saved, 3), len(saved["gun_with_user_info"]))
        with _no_factory_writes(state):
            _factory_request(state, "developMultiGun", req, "快速制造契约不足。")
        _gateway_request(state, "Mall/quickBuyResource", {"resource": {"part": 403}}, ack=True)
        eq(wallet(), (4065, 1122, 4, 3, 0))
        _gateway_request(state, "Mall/gemToItem", dict(mall_id=11, num=1))
        eq(wallet(), (3585, 1122, 14, 3, 0))
        _gateway_request(state, "Mall/gemToItem", dict(mall_id=13, num=1))
        eq(wallet(), (3205, 1122, 14, 13, 0))
        reply = _factory_request(state, "developMultiGun", req)
        eq(wallet(), (3205, 2, 6, 5, 8))
        eq(len(reply), 8)
        for row in reply:
            for k in ("gun_with_user_id", "gun_id"):
                v = row["gun_with_user_add"][k]
                eq(isinstance(v, str) and int(v) > 0, True)
        with _no_factory_writes(state):
            _factory_request(state, "developMultiGun", dict(req, build_multi=2), "制造资源不足。")


def t_profile_ack_and_rename():
    """名片六端点返回 CheckONE，改名卡只在成功时扣一次。"""
    d = dict(user_info=dict(id="42", name="Old"), item_with_user_info=[dict(item_id="13", number="1")],
             gun_with_user_info=[dict(id="9", gun_id="2", team_id="2", location="1")])
    with _isolated_player(d) as state:
        for name, req in (("Card", dict(card_id=0)), ("Dorm", dict(dorm_id=1)),
                          ("Team", dict(team_id=2, group_id=1)), ("Intro", dict(intro="demo")),
                          ("Medal", dict(medal=[])), ("MedalIsVisible", dict(medal_is_visible=0))):
            _gateway_request(state, "Friend/set" + name, req, ack=True)
        _gateway_request(state, "Index/modName", dict(new_name="New"), ack=True)
        saved = state.load()
        eq(handlers._item_num(saved, 13), 0)
        eq(saved["user_friend_info"]["team_info"][0]["gun_with_user_id"], 9,
           "名片沿用 strict 本地协议的数字实例 ID")
        eq([saved[k]["name"] for k in ("user_info", "user_friend_info")], ["New", "New"])
        with _no_factory_writes(state):
            _gateway_request(state, "Index/modName", dict(new_name="Again"), "改名卡不足。")
            for req in (dict(team_id=2, group_id=0), dict(team_id=0, group_id=0), dict(group_id=0)):
                _gateway_request(state, 'Friend/setTeam', req, '请选择有效的梯队和展示位。')
        with patch.object(state, 'save', side_effect=AssertionError('空梯队选择不得写档')):
            for req in (dict(team_id=0, group_id=1), dict(group_id=2), dict(team_id=0)):
                _gateway_request(state, 'Friend/setTeam', req, ack=True)
                eq(state.load(), saved)


def t_blackcard_and_draw_reject():
    """空数组首兑后保留旧行号，重发不扣片，拒抽不进回归任务。"""
    from handlers_impl import social
    d = dict(user_info=dict(id="42"), blackcard_granted=1, skin_with_user_info=[],
             item_with_user_info=[dict(item_id="54", number="100")])
    with _isolated_player(d) as state:
        def stock():
            return {p["item_id"]: p["id"] for p in social._gasha_pools()[1]
                    if p["pool"] == "1" and p["item_type"] == 2}
        ids = stock()
        a, b = list(ids)[:2]
        for sid, pieces in ((a, 70), (a, 70), (b, 40)):
            social.dorm_black_exchange("42", {"id": ids[sid]})
            saved = state.load()
            eq(handlers._item_num(saved, 54), pieces)
            eq(saved["skin_with_user_info"][str(sid)]["skin_id"], str(sid))
            if sid == a:
                eq(stock(), {k: v for k, v in ids.items() if k != a})
        with _no_factory_writes(state), patch.object(social, "_rb_tick") as tick:
            _gateway_request(state, "Dorm/gasha_draw", dict(gasha_id=2025, draw_type=10),
                             "采购币不足或采购池已变化，请确认后再试。")
            tick.assert_not_called()
            _gateway_request(state, "Dorm/gasha_exchange", dict(prize_id=-1),
                             "兑换券不足、装扮已拥有或奖品已变化。")


def t_mission_raw_reject():
    """两种开战失败均需在成就后置之前原文返回，不附换行。"""
    from handlers_impl import battle_settle as bs
    with _isolated_player(_player()) as state, _no_factory_writes(state):
        for closed, message in ((True, "活动尚未开启。"), (False, "该关卡尚未开放。")):
            with patch.object(bs, "_event_closed", return_value=closed):
                _gateway_request(state, "Mission/startMission", {"mission_id": 10278}, message)


def _factory_wallet(saved, amounts):
    for name in ("user_info", "explore_info"):
        eq([int(saved[name][k]) for k in ("mp", "ammo", "mre", "part")], amounts, name)


def t_feed_cost():
    """四份素材只增加四维和经验。空钱包也可强化，胶囊按库存扣并逐维封顶。"""
    for amounts in ([14758, 5210, 26116, 3376], [0, 0, 0, 0]):
        data = _factory_player()
        for k, n in zip(("mp", "ammo", "mre", "part"), amounts):
            data["user_info"][k] = data["explore_info"][k] = str(n)
        with _factory_case(data) as state:
            stats = _factory_request(state, "eatGun", _EAT_FOUR)
            eq(stats, dict(pow=1, rate=1, hit=1, dodge=1))
            saved = state.load()
            _factory_wallet(saved, amounts)
            gun, = saved["gun_with_user_info"]
            eq((gun["id"], gun["gun_exp"], gun["gun_level"]), ("1", "221200", "50"))
            eq({k: gun[k] for k in stats}, {k: "1" for k in stats})
            eq(handlers._item_num(saved, 9), 2)
            eq(saved["quest_progress"]["daily"]["eat"], 1)
    data = _factory_player()
    guns = data["gun_with_user_info"]
    guns[0].update(pow="11", rate="8", hit="20", dodge="0")
    guns[1]["is_locked"], guns[2]["team_id"] = "1", "2"
    with _factory_case(data) as state:
        req = dict(_EAT_FOUR, food=[1, 2, 3, 4, 4, 99], item9_num=2)
        eq(_factory_request(state, "eatGun", req), dict(pow=12, rate=8, hit=21, dodge=2))
        saved = state.load()
        eq([g["id"] for g in saved["gun_with_user_info"]], ["1", "2", "3", "5"])
        eq(saved["gun_with_user_info"][0]["gun_exp"], "221050")
        eq(handlers._item_num(saved, 9), 0)
        _factory_wallet(saved, [14758, 5210, 26116, 3376])


def t_feed_reject():
    """负数、库存不足、目标或素材无效、成长表异常均不得写档或推动成就。"""
    from handlers_impl import factory
    with _factory_case(_factory_player()) as state:
        for req in (dict(_EAT_FOUR, item9_num=-1), dict(_EAT_FOUR, item9_num=3),
                    dict(_EAT_FOUR, item9_num=-0.5), dict(_EAT_FOUR, item9_num="bad"),
                    dict(_EAT_FOUR, gun_with_user_id=99), dict(_EAT_FOUR, food=[1, 99])):
            with _no_factory_writes(state):
                handlers.dispatch("Gun/eatGun", "42", req)
        with patch.object(factory, "_gun_growth_cap", return_value=None), _no_factory_writes(state):
            handlers.dispatch("Gun/eatGun", "42", _EAT_FOUR)
        with _no_factory_writes(state):
            _factory_request(state, "eatGun", dict(_EAT_FOUR, item9_num=3), "增幅胶囊不足。")
            _factory_request(state, "eatGun", dict(_EAT_FOUR, item9_num=-1), "增幅胶囊数量无效。")


def t_wish_select():
    """选定成功一次落盘，错误目标、无效活动及已达上限不得改写选择。"""
    req = dict(event_id=4916, gun_id=290)
    data = _factory_player(selected=False)
    with _factory_case(data) as state:
        with patch.object(state, "save", wraps=state.save) as save:
            eq(handlers.dispatch("Gun/setWishGun", "42", req),
               dict(wish_gun_probability=12, wish_gun_probability_add=0))
            eq(save.call_count, 1)
        row, = state.load()["wish_gun_with_user_info"]
        eq((row["event_id"], row["wish_gun"]), ("4916", "290"))
        for bad in (dict(req, event_id=999), dict(req, gun_id=1)):
            with _no_factory_writes(state):
                handlers.dispatch("Gun/setWishGun", "42", bad)
                _factory_request(state, "setWishGun", bad, "请重新选择有效的定向目标。")
    data = _factory_player()
    data["wish_gun_with_user_info"][0]["wish_gun_num"] = "290:1"
    with _factory_case(data) as state, _no_factory_writes(state):
        _factory_request(state, "setWishGun", req, "该目标已获得，请重新选择定向目标。")


def t_wish_protocol():
    """旧的 error:1 加文字会落入成功处理。202 提示后中止，保留完整钱包。"""
    for data in (_factory_player(part=976), _factory_player(part=1399),
                 _factory_player(contracts=6), _factory_player(quick=6)):
        with _factory_case(data) as state, _no_factory_writes(state):
            _factory_request(state, "wishGunDevelop", _WISH_SEVEN, "制造资源或契约不足。")


def t_wish_reject():
    """覆盖锁内、锁外拒单以及已变动的活动、占位、计数与库存。"""
    for reason, change in (
            ("funds", dict(part=1399)), ("funds", dict(contracts=6)),
            ("funds", dict(quick=6)), ("event or selection", dict(selected=False)),
            ("busy", {}), ("capacity", {}), ("limit", {})):
        data = _factory_player(**change)
        if reason == "busy":
            data["_build_pending"]["7"] = "17"
        elif reason == "capacity":
            data["user_info"]["maxgun"] = "11"
        elif reason == "limit":
            data["wish_gun_with_user_info"][0]["wish_gun_num"] = "290:1"
        with _factory_case(data) as state, _no_factory_writes(state):
            eq(handlers.dispatch("Gun/wishGunDevelop", "42", _WISH_SEVEN), _wish_rejection(reason))
    with _factory_case(_factory_player()) as state:
        for slots, reason in (([], "slots"), ([0], "slots"), ([3, 3], "slots"), ([True], "slots"),
                              (["3"], "slots"), ([1], "busy"), ([17], "busy"), ("3", "slots")):
            with _no_factory_writes(state):
                req = dict(_WISH_SEVEN, build_slots=slots)
                eq(handlers.dispatch("Gun/wishGunDevelop", "42", req),
                   _wish_rejection(reason))
        with _no_factory_writes(state):
            _factory_request(state, "wishGunDevelop", dict(_WISH_SEVEN, if_quick=2),
                             "无法制造，请检查活动与栏位。")
    with _factory_case(_factory_player()) as state:
        with patch.object(state, "now", return_value=1798732800), _no_factory_writes(state):
            _factory_request(state, "wishGunDevelop", _WISH_SEVEN, "请重新选择有效的定向目标。")


def t_wish_pool_abort():
    """先实际滚出一槽再让下一槽空池，前一槽的档位日志也必须回滚。"""
    from handlers_impl import index
    roll = index.roll_gun
    drawn = []

    def empty_after_first(*args, **kwargs):
        if kwargs.get("rate_target") or not drawn:
            gid = roll(*args, **kwargs)
            if not kwargs.get("rate_target"):
                drawn.append(gid)
            return gid
        return 0

    with (_factory_case(_factory_player()) as state, _no_factory_writes(state),
          patch.object(index, "roll_gun", empty_after_first)):
        eq(handlers.dispatch("Gun/wishGunDevelop", "42", _WISH_SEVEN), _wish_rejection('pool'))
        eq(len(drawn), 1)
    # 普通池连续 64 次抽中已独立判定过的目标，也必须中止。
    with (_factory_case(_factory_player()) as state, _no_factory_writes(state),
          patch.object(index, "roll_gun", side_effect=lambda **kw: 0.0012 if kw.get("rate_target") else 290)):
        _factory_request(state, "wishGunDevelop", _WISH_SEVEN, "无法制造，请检查活动与栏位。")


def _check_wish_result(reply, saved, quick):
    eq(set(reply), {"develop_result", "wish_gun_with_user"})
    rows = reply["develop_result"]
    eq([r["slot"] for r in rows], _WISH_SEVEN["build_slots"])
    for r in rows:
        eq(set(r), {"gun_id", "gun_with_user_id", "slot", "wish_gun"})
        eq(all(type(x) is int for x in r.values()), True)
        eq((r["gun_id"] > 0, r["wish_gun"]), (True, 0))
    info, = saved["wish_gun_with_user_info"]
    expected = dict(event_id="4916", wish_gun="290", wish_gun_probability="12",
                    wish_gun_probability_add="58", wish_gun_count="290:7", wish_gun_num="")
    eq({k: info[k] for k in expected}, expected)
    eq(reply["wish_gun_with_user"], expected)
    eq(handlers._item_num(saved, 1), 2)
    eq(saved["quest_progress"]["daily"]["develop_gun"], 7)
    if quick:
        new = saved["gun_with_user_info"][-7:]
        eq([(int(g["id"]), int(g["gun_id"])) for g in new],
           [(r["gun_with_user_id"], r["gun_id"]) for r in rows])
        eq(len({g["id"] for g in new}), 7)
        eq(saved["_build_pending"], {"1": "2"})
        eq(len(saved["develop_act_info"]), 1)
        eq(handlers._item_num(saved, 3), 1)
    else:
        eq([r["gun_with_user_id"] for r in rows], [0] * 7)
        eq(len(saved["gun_with_user_info"]), 5)
        eq(saved["_build_pending"], {"1": "2", **{str(r["slot"]): str(r["gun_id"]) for r in rows}})
        eq([(a["build_slot"], a["gun_id"]) for a in saved["develop_act_info"][1:]],
           [(str(r["slot"]), str(r["gun_id"])) for r in rows])
        eq(handlers._item_num(saved, 3), 0)


def t_wish_timed():
    """非快速不需要快速契约，活动对象按 event_id 查找，四个计数与概率字段不可缺失。"""
    with _factory_case(_factory_player(part=1400, quick=0)) as state:
        reply = _factory_request(state, "wishGunDevelop", dict(_WISH_SEVEN, if_quick=0))
        saved = state.load()
        _check_wish_result(reply, saved, False)
        _factory_wallet(saved, [14058, 2410, 23316, 0])
        with _no_factory_writes(state):
            _factory_request(state, "wishGunDevelop", _WISH_SEVEN, "制造栏位已占用。")


def t_wish_quick():
    """恰好 1400 零件可快速七造，立即发货并同步活动进度。"""
    with _factory_case(_factory_player(part=1400)) as state:
        reply = _factory_request(state, "wishGunDevelop", _WISH_SEVEN)
        saved = state.load()
        _check_wish_result(reply, saved, True)
        _factory_wallet(saved, [14058, 2410, 23316, 0])
        eq(state.L1_LOG.read_text("utf8").count("develop tier formula=4 "), 7)


def t_wish_quick_progress():
    """同一活动连续两次快速八造。每次都应拿到可供 506 原地回写的完整进度。"""
    data = _factory_player(part=10000, contracts=16, quick=16, selected=False)
    for name in ("user_info", "explore_info"):
        data[name].update(mp="20000", ammo="20000", mre="20000")
    data.update(develop_act_info=[], _build_pending={})
    event = data["event_info"].pop("4916")
    event.update(id="1850", condition="develop_type:1;gun_pool:122,173;rank_weight_add_num:500,500;"
                 "wish_griffin_num:30,30;wish_gun_num:2;ifnovice:1")
    data["event_info"]["1850"] = event
    req = dict(event_id=1850, build_slots=list(range(1, 16, 2)), if_quick=1)
    with _factory_case(data) as state:
        base = _factory_request(state, "setWishGun", dict(event_id=1850, gun_id=122))
        eq(base["wish_gun_probability_add"], 0)
        for total, extra in ((8, 27), (16, 55)):
            reply = _factory_request(state, "wishGunDevelop", req)
            saved = state.load()
            info, = saved["wish_gun_with_user_info"]
            expected = dict(event_id="1850", wish_gun="122", wish_gun_count=f"122:{total}",
                            wish_gun_num="", wish_gun_probability=str(base["wish_gun_probability"]),
                            wish_gun_probability_add=str(extra))
            eq({k: info[k] for k in expected}, expected)
            rows = reply["develop_result"]
            eq([r["slot"] for r in rows], req["build_slots"])
            eq([r["wish_gun"] for r in rows], [0] * 8)
            eq([(r["gun_with_user_id"], r["gun_id"]) for r in rows],
               [(int(g["id"]), int(g["gun_id"])) for g in saved["gun_with_user_info"][-8:]])
            eq(len(saved["gun_with_user_info"]), 5 + total)
            eq([handlers._item_num(saved, k) for k in (1, 3)], [16 - total] * 2)
            eq(reply["wish_gun_with_user"], expected)


def t_wish_pity_limit():
    """保底命中后换空槽再造也应拒绝，不能二次出货或清除保底记录。"""
    for quick in (0, 1):
        data = _factory_player()
        data["wish_gun_with_user_info"][0]["wish_gun_count"] = "290:49"
        with _factory_case(data) as state:
            req = dict(_WISH_SEVEN, build_slots=[3], if_quick=quick)
            reply = _factory_request(state, "wishGunDevelop", req)
            result, = reply["develop_result"]
            eq((result["gun_id"], result["wish_gun"], result["gun_with_user_id"] > 0), (290, 290, bool(quick)))
            info, = state.load()["wish_gun_with_user_info"]
            eq((info["wish_gun_count"], info["wish_gun_num"]), ("290:0", "290:1"))
            eq(reply["wish_gun_with_user"], info)
            with _no_factory_writes(state):
                _factory_request(state, "wishGunDevelop", dict(req, build_slots=[5]),
                                 "该目标已获得，请重新选择定向目标。")


def t_wish_race():
    """同一笔余量只够一个请求，竞争落败者不保存、不再扣契约。"""
    with (_factory_case(_factory_player(part=1400)) as state, ThreadPoolExecutor(8) as pool,
          patch.object(state, "save", wraps=state.save) as save):
        replies = list(pool.map(lambda _: handlers.dispatch("Gun/wishGunDevelop", "42", _WISH_SEVEN),
                                range(8)))
        eq(replies.count(_wish_rejection('funds')), 7)
        eq(save.call_count, 1)
        saved = state.load()
        eq(len(saved["gun_with_user_info"]), 12)
        _check_wish_result(next(r for r in replies if "develop_result" in r), saved, True)
        _factory_wallet(saved, [14058, 2410, 23316, 0])


def t_feed_then_wish():
    """现场顺序：吃四张后不刷新钱包，直接选择 290 并七槽快速构筑。"""
    data = _factory_player(selected=False)
    data["gun_with_user_info"].extend(dict(id=str(i), gun_id="2") for i in range(6, 73))
    with _factory_case(data) as state:
        _factory_request(state, "eatGunIndex", {"gun_with_user_id": 1})
        eq(_factory_request(state, "eatGun", _EAT_FOUR), dict(pow=1, rate=1, hit=1, dodge=1))
        eq(len(state.load()["gun_with_user_info"]), 68)
        eq(_factory_request(state, "setWishGun", dict(event_id=4916, gun_id=290)),
           dict(wish_gun_probability=12, wish_gun_probability_add=0))
        reply = _factory_request(state, "wishGunDevelop", _WISH_SEVEN)
        saved = state.load()
        eq(len(saved["gun_with_user_info"]), 75)
        _check_wish_result(reply, saved, True)
        _factory_wallet(saved, [14058, 2410, 23316, 1976])


# ------------------------------------------------------------------ 主流程

def t_review_batch_fields():
    from copy import deepcopy
    from handlers_impl import index as i, factory as f, common
    base = _player()
    base['user_info']['max_build_slot'] = '2'
    base['item_with_user_info'].append(dict(item_id='1', number='10'))
    costs = dict(mp=30, ammo=30, mre=30, part=30)
    for fn in (i.develop_multi_gun, f.gun_develop_multi):
        invalid = [dict(costs=[]), dict(costs=None), dict(costs=[costs, 0]),
                   dict(build_multi=1, developNum=2), dict(build_slot=3),
                   dict(input_level=4), dict(build_heavy=2), dict(build_quick=2)]
        for bad in (None, '', 'x', -1, True, False, 2.9, 1e309, -1e309, float('nan'), 2**64):
            invalid.extend([{k: bad} for k in ('mp', 'build_multi', 'developNum', 'develop_num',
                                                'num', 'build_slot', 'build_quick', 'build_heavy', 'input_level')])
            invalid.extend([dict(costs=dict(mp=bad)), dict(costs=[dict(mp=bad)]),
                            dict(costs=[costs, dict(mp=bad)]), dict(mp=bad, costs=costs)])
        for key in ('build_multi', 'developNum', 'build_slot'):
            invalid.extend([{key: 0}, {key: 11}])
        for fields in invalid:
            d = deepcopy(base)
            with _memory_player(d), patch.object(i, 'roll_gun', return_value=126), patch.object(f, 'roll_gun', return_value=126):
                fn('42', dict(costs, **fields))
            eq(d, base, '%s 非法订单 %r' % (fn.__name__, fields))
    eq(common._arg_int(1e309), None)


def t_review_quick_rows():
    from handlers_impl import index as i, common
    # 复核 2026-12-25：镜像同步必须按本次实扣后的 item3 实际余额，不能让
    # quickDevelop=Infinity/坏串走 int()（OverflowError 漏捕）或虚报余额。
    for mirror, expected in (({'quickDevelop': float('inf')}, '3'),
                             ({'quickDevelop': -float('inf')}, '3'),
                             ({'quickDevelop': 1e999}, '3'),
                             ({'quickDevelop': '999'}, '3'),
                             ({'quickDevelop': '5'}, '3'),
                             ({'quickDevelop': None}, None)):
        d = _player()
        if mirror:
            d['user_info'].update(mirror)
        d['user_info']['max_build_slot'] = '2'
        d['item_with_user_info'].append(dict(item_id='1', number='10'))
        costs = dict(mp=30, ammo=30, mre=30, part=30)
        with _memory_player(d), patch.object(i, 'roll_gun', return_value=126):
            reply = i.develop_multi_gun(
                '42', dict(costs=[costs], build_multi=2, build_quick=1))
        guns = d['gun_with_user_info']
        eq(len(guns), 2, '快建应产出双枪 %r' % (mirror,))
        eq(len({g['id'] for g in guns}), 2, '双枪 id 唯一 %r' % (mirror,))
        eq([r['gun_with_user_add'] for r in reply],
           [dict(gun_with_user_id=str(g['id']), gun_id='126') for g in guns],
           '成功回包逐枪对应 %r' % (mirror,))
        eq(common._item_num(d, 3), 3, '仅实扣一次两张快建契约 %r' % (mirror,))
        eq(common._item_num(d, 1), 8, '仅扣两张制造契约 %r' % (mirror,))
        eq([d['user_info'][k] for k in costs], ['4940'] * 4,
           '四资源仅扣一次 %r' % (mirror,))
        eq(d['user_info'].get('quickDevelop'), expected,
           '已有镜像按实扣后 item3 余额同步（不凭失真旧镜像）%r' % (mirror,))
        eq(d['_build_pending'], {}, '快建不留待领取 %r' % (mirror,))
    # 缺 quickDevelop 键：不得凭空造；同一订单重试不再重复扣任何资源。
    for mirror in ({}, {'quickDevelop': 1e999}):
        d = _player()
        d['user_info'].update(mirror)
        d['user_info']['max_build_slot'] = '2'
        d['item_with_user_info'].append(dict(item_id='1', number='10'))
        costs = dict(mp=30, ammo=30, mre=30, part=30)
        with _memory_player(d), patch.object(i, 'roll_gun', return_value=126):
            req = dict(costs=[costs], build_multi=2, build_quick=1)
            r1 = i.develop_multi_gun('42', req)
            item3_1 = common._item_num(d, 3)
            item1_1 = common._item_num(d, 1)
            gem_1 = [d['user_info'][k] for k in costs]
            eq(item3_1, 3, '首枪后 item3=3')
            r2 = i.develop_multi_gun('42', req)
            eq(common._item_num(d, 3), item3_1 - 2, '再次建造仅再扣一次两张')
            eq(common._item_num(d, 1), item1_1 - 2, '再次建造仅再扣两张 item1')
            eq([d['user_info'][k] for k in costs], ['4880'] * 4,
               '再次建造仅再扣一次四资源')
            eq(len(r1), 2)
            eq(len(r2), 2)
        eq('quickDevelop' in d['user_info'], False if not mirror else True,
           '缺快建镜像仍不凭空造')
        if mirror:
            eq(d['user_info']['quickDevelop'], '1', '第二次同步实扣后剩余 1')
    for old in (None, {}, {'old': dict(id='42', gun_id='7'), 'bad': 1}):
        for quick in ('1', 0):
            d = dict(_player(), gun_with_user_info=old)
            d['user_info']['max_build_slot'] = '2'
            d['item_with_user_info'].append(dict(item_id='1', number='10'))
            costs = dict(mp=30, ammo=30, mre=30, part=30)
            with _memory_player(d), patch.object(i, 'roll_gun', return_value=126):
                resp = i.develop_multi_gun('42', dict(costs=[costs], build_multi=2, build_quick=quick))
            for key in costs:
                eq(d['user_info'][key], '4940')
            eq(common._item_num(d, 1), 8)
            eq(common._item_num(d, 3), 3 if quick else 5)
            if quick:
                guns = d['gun_with_user_info']
                eq(guns[:-2], [old['old']] if old else [])
                eq(len({int(g['id']) for g in guns}), len(guns))
                eq([r['gun_with_user_add'] for r in resp],
                   [dict(gun_with_user_id=str(g['id']), gun_id='126') for g in guns[-2:]])
                eq(d['_build_pending'], {})
                eq(d['develop_act_info'], [])
            else:
                eq(d['gun_with_user_info'], old)
                eq(d['_build_pending'], {'1': '126', '2': '126'})
                eq(resp['gun_ids'], [dict(id=126, slot=s) for s in (1, 2)])


def t_review_pt_rows():
    from handlers_impl import common, shop
    for ids in (['010606'], ['10606', '10606'], ['010606', '10606']):
        rows = [dict(id=str(n), item_id=x, number='30') for n, x in enumerate(ids, 7)]
        total = 30 * len(rows)
        d = dict(user_info=dict(id='42'), item_with_user_info=rows,
                 battlepass_pt_item={'10606': str(total)})
        with _memory_player(d), patch.object(shop, 'l1', return_value=d), patch.object(shop, '_bp_current_id', return_value=45):
            eq(shop._bp_global_pt(d), total)
            eq(shop.settle_battlepass_pt_now(), 1)
            eq(shop._bp_current_pt(d), 0)
            eq(shop._bp_pt_base_map(d)['45'], str(total))
            common._grant_package(d, {'item_ids': '10606-5'})
            eq(d['item_with_user_info'], [dict(id='7', item_id='10606', number=str(total + 5))])
            eq(d['battlepass_pt_item']['10606'], str(total + 5))
            eq(shop._bp_current_pt(d), 5)
            eq(shop.settle_battlepass_pt_now(), 0)
            eq(shop._bp_current_pt(d), 5)
            d['item_with_user_info'].append(dict(id='8', item_id='010606', number='30'))
            d['battlepass_pt_item']['10606'] = str(total + 35)
            eq(shop.settle_battlepass_pt_now(), 1, '镜像已正确仍须合并重复行')
            eq(shop.settle_battlepass_pt_now(), 0)
            eq(shop._bp_current_pt(d), 35)
            eq(d['item_with_user_info'], [dict(id='7', item_id='10606', number=str(total + 35))])
            with patch.object(shop, '_bp_current_id', return_value=46):
                d['item_with_user_info'][0]['item_id'] = '010606'
                common._grant_package(d, {'item_ids': '10606-5'})
                eq(shop._bp_pt_base_map(d)['46'], str(total + 35))
                eq(shop._bp_current_pt(d), 5)
                eq(shop.settle_battlepass_pt_now(), 0)
                eq(common._item_num(d, '010606'), total + 40)


def t_review_pending_and_card():
    from handlers_impl import index as i, factory as f
    for count in ('0', '2'):
        card = dict(id='1', item_id='013', number=count)
        d = dict(user_info=dict(name='旧名'), item_with_user_info=[card])
        with _memory_player(d):
            eq(i.settle_rename_card_now(), 0)
            eq(i.index_mod_name('42', {'new_name': '新名'}),
               [] if count == '2' else {'__raw_text__': 'error:202|改名卡不足。'})
            eq(i.settle_rename_card_now(), 0)
        eq(d['item_with_user_info'], [dict(id='1', item_id='013', number='1' if count == '2' else '0')])
        eq(d['user_info']['name'], '新名' if count == '2' else '旧名')
    for bad in (None, 4, 'bad'):
        with _TempL1(dict(_player(), _build_pending=bad)) as t:
            eq(i.settle_develop_reconcile_now() > 0, True)
            eq(t.read()['_build_pending'], {})
            eq(i.settle_develop_reconcile_now(), 0)
        for fn in (i.develop_gun, i.develop_multi_gun, f.gun_develop_multi):
            d = dict(_player(), _build_pending=bad)
            d['user_info']['max_build_slot'] = '2'
            ticket = dict(item_id='1', number='10')
            d['item_with_user_info'].append(ticket)
            costs = dict(mp=30, ammo=30, mre=30, part=30)
            with _memory_player(d), patch.object(i, 'roll_gun', return_value=126), patch.object(f, 'roll_gun', return_value=126):
                fn('42', dict(costs, costs=costs, build_slot=2, build_multi=1, developNum=1))
            eq(d['_build_pending'], {'1' if fn == i.develop_multi_gun else '2': '126'}, fn.__name__)
            eq(ticket['number'], '9')


def t_review_max_race():
    import state
    from handlers_impl import shop
    d = dict(user_info=dict(max_upgrade_slot='3', gem='2000'))
    req = dict(type=10, num=1)
    with _memory_player(d):
        mutate = state.mutate
        def race(fn, *args):
            with patch.object(state, 'mutate', mutate):
                eq(shop.mall_gem_to_max('42', req), [])
            return fn(d)
        with patch.object(state, 'mutate', race):
            eq(shop.mall_gem_to_max('42', req)['status'], 0)
        eq(d['user_info'], dict(max_upgrade_slot='4', gem='1320'))


def t_review_factory_inputs():
    import copy, json
    from handlers_impl import factory as f, sangvis
    for fn in (f.gun_finish_develop, f.get_all_develop_gun, f.gun_quick_develop):
        for bad in (-1, 0.5, '1e999', json.loads('1e999'), True, 999999999):
            for row in ({'_build_pending': {'1': bad}},
                        {'develop_act_info': [dict(build_slot='1', gun_id=bad, start_time='0')]},
                        {'develop_act_info': [dict(build_slot='1', gun_id='20', start_time=bad)]}):
                if bad == 999999999 and 'develop_act_info' in row and row['develop_act_info'][0]['gun_id'] == '20':
                    continue  # 合法时间戳
                d = dict(_player(), **row)
                before = copy.deepcopy(d)
                with _memory_player(d):
                    fn(42, {'build_slot': 1, 'if_quick': 1})
                eq(d, before, '坏槽保留且不扣费 %s %r' % (fn.__name__, row))
        if fn != f.gun_quick_develop:
            for key in ('if_quick', 'isUseQuickBuild'):
                for bad in (None, -1, 2, 0.5, 'x', json.loads('1e999')):
                    d = dict(_player(), _build_pending={'1': '20'})
                    before = copy.deepcopy(d)
                    with _memory_player(d):
                        fn(42, {'build_slot': 1, key: bad})
                    eq(d, before, '非法 quick 不得连已完成槽也领取')
    from handlers_impl import shop, common
    now = 1798115794
    for flags, collected, spent, all_pending in (
            ({'if_quick': 0}, [1], 0, True),
            ({'if_quick': 1}, [1, 2], 1, True),
            ({'isUseQuickBuild': True}, [1, 2], 1, True),
            ({'if_quick': True, 'isUseQuickBuild': True}, [1, 2], 1, True),
            ({'if_quick': False, 'isUseQuickBuild': False}, [1], 0, True),
            ({'isUseQuickBuild': False}, [], 0, False),
            ({'if_quick': None}, [], 0, True),
            ({'isUseQuickBuild': None}, [], 0, True),
            ({'if_quick': False, 'isUseQuickBuild': True}, [], 0, True),
    ):
        slots = (1, 2) if all_pending else (2,)
        d = dict(_player(), _build_pending={str(s): '20' for s in slots},
                 develop_act_info=[dict(build_slot=str(s), gun_id='20', start_time=str(now - 100 if s == 1 else now))
                                   for s in slots])
        d['user_info']['maxgun'] = '100'
        before = copy.deepcopy(d)
        with _memory_player(d), patch.object(f.state, 'now', return_value=now), \
                patch.object(shop, '_develop_duration', return_value=100):
            resp = f.get_all_develop_gun('42', flags)
        eq(resp['cost_item3_num'], spent, flags)
        eq([r['build_slot'] for r in resp['gun_with_user_add_list']], collected, flags)
        eq(common._item_num(d, 3), 5 - spent, flags)
        eq(common._item_num(resp, 3), 5 - spent, flags)
        awaiting = [s for s in slots if s not in collected]
        eq(d['_build_pending'], {str(s): '20' for s in awaiting}, flags)
        eq([int(r['build_slot']) for r in d['develop_act_info']], awaiting, flags)
        if not collected:
            eq(d, before, '无可领槽/非法或冲突标记不改槽与库存')
    for target in (None, -1, 'invalid'):
        d = dict(event_info=[dict(id=1, code='wishGunDevelop', start_time=1, end_time=2142208800)],
                 wish_gun_with_user_info=[None, dict(event_id=1, wish_gun=target)])
        with _memory_player(d):
            rows = json.loads(sangvis.prepare_wish_login(json.dumps(d), 1797000000))['wish_gun_with_user_info']
        eq(len(rows), 1)
        for key in ('wish_gun', 'wish_gun_probability', 'wish_gun_probability_add'):
            eq(rows[0][key], '0')
        for key in ('wish_gun_count', 'wish_gun_num'):
            eq(rows[0][key], '')


def t_review_battlepass_off():
    import copy, event_control, state
    from handlers_impl import shop
    d = dict(user_info=dict(id='42', gem='99999'), battlepass_pt_base={'45': '1760'},
             item_with_user_info=[dict(item_id='10606', number='1760')],
             battlepass_with_user=[dict(battlepass_id='45', is_expired='0', extra_bonus='0')])
    mode = [45]
    with _memory_player(d), patch.object(event_control, 'battlepass_override', lambda: mode[0]):
        eq(shop._bp_level(d), 1)
        mode[0] = 'off'
        eq(shop._bp_request_expired(d, '45'), True)
        eq(shop._bp_current_pt(d), 0)
        def switch(fn, note=''):
            mode[0] = 'off'
            return fn(d)
        with patch.object(state, 'mutate', switch):
            for kind in (99, 1, 2, 0):
                d['battlepass_with_user'][0]['extra_bonus'] = '1' if kind == 2 else '0'
                before = copy.deepcopy(d)
                call = shop.battlepass_get_bonus if kind else shop.battlepass_all_bonus
                req = dict(battlepass_id=45, type=kind, param=1)
                for mode[0] in ('off', 45):
                    eq(call(42, req), {'status': 0}, '关闭拒绝 %s' % kind)
                    eq(mode[0], 'off', '必须实际进入事务并检查关闭')
                    eq(d, before, '不扣钻不发奖')


CHECKS = [
    ('复核：批量人形请求字段', t_review_batch_fields),
    ('复核：快建产物容器', t_review_quick_rows),
    ('复核：协议点数归并', t_review_pt_rows),
    ('复核：旧档制造容器与前导零改名卡', t_review_pending_and_card),
    ('复核：最后一档扩容交错购买', t_review_max_race),
    ('复核：坏槽与锚定登录', t_review_factory_inputs),
    ('复核：前线协议关闭及事务交错', t_review_battlepass_off),
    ("路由唯一且不少于 518 条", t_routes_unique),
    ("关键路由齐全", t_critical_routes_present),
    ("任务进度只用官方 type 键", t_quest_progress_keys_known),
    ("任务表每个 type 都有埋点或白名单", t_quest_tables_have_hooks),
    ("通关记 mission", t_mission_hook_on_win),
    ("拆解记 recycle", t_recycle_hook_on_retire),
    ("送礼记 gift", t_gift_hook_on_gift),
    ("经验礼物送礼回顶层 gun_exp 总经验", t_gift_exp_gift_response),
    ("点赞任务只随宿舍点赞成功记", t_like_hook_only_on_like_true),
    ("start_time=0 视为制造完成", t_develop_start_time_zero_is_finished),
    ("领取全部包 equip_with_user", t_equip_finish_all_wraps_equip_with_user),
    ("批量制造任意空槽", t_multi_slots_falls_back_to_any_free),
    ("空槽不足降级为实有空槽", t_multi_slots_partial_degrades),
    ("装备批量按实造数量扣费并补齐回包", t_equip_partial_accounting),
    ("妖精制造零值配方与拒单", t_fairy_zero_cost_component),
    ("测试黑卡商品不展示且不可购买", t_mall_no_test_offer),
    ("批量建造拒单与快捷购买八连", t_batch_gateway),
    ("名片 ACK 与改名扣卡", t_profile_ack_and_rename),
    ("黑卡空数组与采购拒单", t_blackcard_and_draw_reject),
    ("活动开战拒单原文", t_mission_raw_reject),
    ("工厂快捷购买扣钻、双钱包落盘及成功信封", t_quick_buy_resource),
    ("工厂快捷购买余额不足与非法请求拒单不写档", t_quick_buy_resource_reject),
    ("后勤结算数组、双钱包与 17 次重复请求", t_finish_operation),
    ("后勤多轮、跨梯队隔离及中止", t_finish_operation_batches),
    ("后勤等级加成整数边界", t_finish_operation_rounding),
    ("人形经验缺项和改造档位回退", t_gun_exp_fallback),
    ("强化配置异常不消耗材料", t_gun_feed_invalid_growth),
    ("不同账号登录补关与首通邮件防重", t_login_mission_repair),
    ("情报点按表和余额解锁关卡组", t_intelligence_point_group),
    ("瓦尔哈拉调酒按存档和步骤限领", t_va11_tips_rewards),
    ("活动与登录背景管理写请求校验", t_admin_event_post_guard),
    ("定向建造本地样本附加值和保底", t_wish_local_rates),
    ("音频 .dat 的 .bytes 条目携带真实音频", t_audio_dat_bytes_real_payload),
    ("四项资源自然恢复上限与客户端条一致", t_base_resource_recovery_caps),
    ("任意账号切档前自动备份", t_admin_slot_backup_any_account),
    ("领取全部带 equip_id/build_slot", t_finish_all_equip_carries_slot_fields),
    ("领取全部发两个元素", t_finish_all_equip_sends_two_elements),
    ("build_heavy 是布尔", t_build_heavy_is_boolean),
    ("在造槽位不算完成", t_develop_running_is_not_finished),
    ("空槽不可领取", t_empty_slot_is_not_collectible),
    ("成品槽可领取", t_finished_slot_is_collectible),
    ("已完成领取不扣契约", t_gate_finished_costs_nothing),
    ("未完成必须走快速", t_gate_running_requires_quick),
    ("移动后点位行不丢失", t_move_keeps_all_spot_rows),
    ("踩守军指挥部不判胜", t_hq_with_garrison_is_not_victory),
    ("占领指挥部判胜", t_hq_captured_is_victory),
    ("battleFinish 当场判胜", t_battle_finish_settles_win),
    ("battleFinish 后重算合围", t_surround_runs_after_battle),
    ("battleFinish 下发单场面板经验键", t_battle_finish_has_display_exp_keys),
    ("battleFinish 下发作战评级 battle_rank", t_battle_finish_has_battle_rank),
    ("battleFinish 单场指挥官经验两层账本", t_battle_finish_user_exp_ledger),
    ("战斗三处客户端热修保持撤销", t_battle_hotfix_removals),
    ("胜利面板显示全局经验", t_mission_panel_free_exp_display),
    ("ReadTeamData pre-skip 保持移除", t_battle_team_data_pre_skip_removed),
    ("整关结算只在 startTurn（R2/R3）", t_battle_t4_settlement_timing),
    ("有 win_spot 的胜利等 startTurn", t_battle_finish_win_spot_waits_start_turn),
    ("T0 可观测性契约（客户端事件 + battle_settle.log）",
     t_t0_observability_contract),
    ("合围易手清守军并同回合判胜", t_surround_clears_garrison_and_wins),
    ("领奖返回已处理回执", t_quest_claim_returns_already),
    ("领奖下发 weekly_accumulation", t_weekly_accumulation_ack),
    ("敌方 101/201 路线与 5035 真源", t_enemy_ai_route_and_team_ai),
    ("敌方移动账本：实例身份/清旧写新/日志", t_enemy_move_ledger_identity_and_log),
    ("敌方 101 阻挡与占位冲突", t_enemy_move_101_blocked_and_collision),
    ("敌方 103 BFS 与占位确定性", t_enemy_move_103_bfs_and_occupancy),
    ("敌方回合两端点时序与日志", t_enemy_turn_endpoints_ledger_timing),
    ("敌方 AI 三级优先（真实 5016/5035）", t_enemy_ai_priority_three_tiers),
    ("敌方随机 AI 走一格与我方点碰撞", t_enemy_ai_random_step_and_collision),
    ("敌方 3 进攻指挥部", t_enemy_ai_attack_hq),
    ("敌方 101/201 巡逻与 1 格警戒", t_enemy_ai_patrol_101_201),
    ("敌方 101/201 巡逻多回合续走（真实 10808/11458）",
     t_enemy_ai_patrol_multiturn_real_maps),
    ("敌方 101/201 相邻我方点脱离路线后回到路线（真实 10047 败场）",
     t_enemy_ai_patrol_detour_returns_to_route),
    ("敌方 101/201 重复途经点按进度推进（真实 11804/10669/10292/10392）",
     t_enemy_ai_patrol_duplicate_route_progress),
    ("敌方 102/202 警戒范围与追击", t_enemy_ai_warning_102_202),
    ("敌方警戒同实例逐格归位与区内堵路等待", t_enemy_ai_warning_home_multiturn),
    ("敌方 103 扩张与占位", t_enemy_ai_expand_103),
    ("敌方 106 锁定", t_enemy_ai_lock_106),
    ("敌方回合占领结算镜像", t_enemy_capture_settle_mirror),
    ("敌我同点碰撞 battleFinish/endEnemyTurn",
     t_enemy_collision_battle_finish_and_endturn),
    ("夜战 90001 默认 -1 随机移动", t_enemy_ai_night_90001_random),
    ("白天敌方合围与解除包围", t_enemy_surround_day),
    ("双方合围与迟到占点隔离", t_enemy_surround_mixed),
    ("先踩点后合围的昼夜时序", t_enemy_surround_after_path_capture),
    ("整关结算 per_gun dict 不抛 TypeError", t_settle_mission_win_per_gun_dict),
    ("训练记录类型推断（缺 type 旧行）", t_upgrade_act_type_infer),
    ("缺 type 旧人形行结算与移除", t_settle_gun_upgrade_legacy_row),
    ("缺 type 旧妖精/融合势力行结算", t_settle_legacy_fairy_sangvis_upgrade),
    ("登录到点结算落盘与幂等", t_settle_gun_upgrade_now_behavior),
    ("训练完成入口过滤与写入字段", t_upgrade_entry_filters_legacy_rows),
    ("宿舍收好感记 heart_collect", t_heart_collect_hooks_on_dorm_clicks),
    ("装备/妖精强化校准埋点", t_upgrade_and_adjust_hooks),
    ("借支援梯队与救援埋点", t_borrow_friend_team_and_rescue_hooks),
    ("机动装甲组件埋点", t_vehicle_component_hooks),
    ("模拟作战与融合演习埋点",
     t_simulation_coin_mission_and_sangvis_combat_hooks),
    ("胜利结算按击杀数记普通单位",
     t_settle_mission_win_normal_kills_hook),
    ("胜利结算击杀数行为", t_settle_mission_win_kill_count_behavior),
    ("周活跃度取值规则", t_weekly_accum_value_rules),
    ("周活跃度领奖累加与 item 10605 同步",
     t_weekly_accum_apply_claim_sync_item),
    ("weekly 块/行下发周活跃度字符串",
     t_weekly_blocks_and_row_accumulation),
    ("每日/每周领奖响应周活跃度 int 新总数",
     t_daily_weekly_claim_handlers_response_int),
    ("一键全领响应顶层周活跃度 int 新总数",
     t_all_quests_claim_handler_response_int),
    ("跨周重置周活跃度与 item 10605",
     t_quest_ensure_period_cross_week_reset),
    ("装备锁 lock/unlock 数组与明文 ack", t_equip_change_lock_plain_ack),
    ("芯片锁 lock_chips/unlock_chips 与明文 ack",
     t_chip_change_lock_plain_ack),
    ("兵棋网关本地默认与启动线程", t_chess_gateway_local_and_thread),
    ("并发队列/绑定重试/TLS 握手移出 accept/Keep-Alive",
     t_concurrency_backlog_tls_and_keepalive),
    ("本地文件单段 Range 与 206/200 头", t_local_file_single_range),
    ("安卓热更包 .temp 断点续传与缺失文件", t_android_file_single_range),
    ("Android 索引分桶缓存与旧线性等价", t_android_lookup_bucket_cache),
    ("每日签到次日值/不重发/prize 2702/seven_attendant",
     t_v023_attendance_next_day_and_prize),
    ("锚定构筑 quick 扣费/develop_type/无效目标/缺 wish_gun_num",
     t_v023_wish_quick_cost_and_invalid),
    ("item id 登录修复与 quickDevelop 消费一致",
     t_v023_item_id_repair_quick_develop),
    ("旧档人形好感迁移 0→500000 幂等", t_v023_favor_migration),
    ("普通建造补资源 quickBuyResource 单精度/扣钻/明文 ack",
     t_v023_quickbuy_resource_float32),
    ("商城购买 prize Package 与实际发放（giftbag/item/resource/max）",
     t_v023_mall_prize_package),
    ("商城 Package 特殊列（家具/装备/妖精/制服/币/皮肤/bp_pay）",
     t_v023_mall_package_special_columns),
    ("月卡每日权益结算与自律次数上限/购买当日生效",
     t_v023_month_card_settle_and_autotime),
    ("月卡商品 num>1 强制按 1 份计价发放",
     t_v023_monthcard_single_unit_boundary),
    ("前线协议 pt 真源/全列奖包/当期解锁 boxes/Package 响应",
     t_v023_battlepass_pt_and_prize_full_and_unlock_boxes),
    ("商城 bp_pay/skin 与 prize 三列落账/空奖拒绝",
     t_v023_mall_grant_columns_and_reject),
    ("礼盒选择池整包防护/份数缩放/内核商店 num>1/equip 后缀排除",
     t_v023_giftbox_pools_and_exchange_scale),
    ("月卡登录/首页/静态表挂接点与到期/过期",
     t_v023_month_card_entrypoint_hooks),
    ("前线协议换期登录/首页 ensure 与 paid_bonus 模板",
     t_v023_battlepass_entrypoints_and_row_template),
    ("quickBuy 超大成本拦截与 int32 上限",
     t_v023_quickbuy_cost_bounds),
    ("登录 settle 顺序与运行期 item id 补全",
     t_v023_login_settle_order_and_item_creation_ids),
    ("名片 setter 明文 ack/team/card/dorm/medal/可见性",
     t_v023_friend_plain_ack_and_handlers),
    ("改名卡补发/扣卡改名/setUserName 明文",
     t_v023_rename_card_issue_and_deduct),
    ("主线预置 196/解锁翻转/unlock_mission_ids",
     t_v023_mission_unlock_flips_and_precreate),
    ("主线胜利结算与 abort/startTurn/account 顶层 unlock_mission_ids",
     t_v023_mission_win_unlock_integration),
    ("大破开关 catchdata/stc_version/game_config_info",
     t_v023_damage_switch_stc_patch),
    ("活跃 Lua 热修包 PassBuy 刷新/章节即时解锁/清单一致",
     t_v023_lua_bundle_patch),
    ("合作者 3060/3010 Lua 5.3 回调行为", t_peer_lua_callbacks),
    ("扩编核心 user_info.core 落盘/不足零变动/need=0 不读扣",
     t_v023_combine_core_user_info),
    ("增援梯队落位登记/移动/endTurn 占领幂等/小队不登记",
     t_v023_reinforce_team_capture),
    ("发奖路径坏容器归一（gift/gun/furniture/uniform/sangvis/vehicle）",
     t_v023_grant_package_bad_containers),
    ("商城锁内拒绝零落盘、净奖包与空月卡隔离", t_v022_mall_pure_rejection_and_net_reward),
    ("_merge_package 下沉 gem_pay/sangvis（生涯/任务响应不丢）",
     t_v023_merge_package_gem_pay_sangvis),
    ("新号 mission-key 空表补零值骨架", t_mission_key_schema_for_new_account),
    ('资源卷禁止生成手动标记及按非空保留', t_resource_manual_marker),
    ("安卓 Index/getResourceInMail 邮件领取别名", t_get_resource_in_mail_alias),
    ("已领主线不再下发并且不重复发奖", t_main_mail_claim_once),
    ("已领取 type2 成就邮件必须移除以阻断首页重复弹窗", t_claimed_medal_mail_is_removed),
    ("自律梯队与指挥官经验分离", t_auto_gun_exp),
    ("新号制造契约与开工计次", t_guide_build_rewards),
    ("完整成就引擎：182键进度、5069阈值、奖励邮件幂等", t_achievement_engine_official_flow),
    ('成就坏账降级、空操作与拒单零副作用、基建成功同步', t_achievement_side_effect_boundaries),
    ('两种真实送礼成功同步成就、拒单重试不发信', t_gift_achievement_commit),
    ("枪械送礼全量经验/好感效果与实时刷新字段", t_gift_effects_contract),
    ("BUG-19 一键领取增量与单领重试", t_battlepass_delta),
    ("BUG-19 混合奖包礼物和道具都入账", t_battlepass_mixed),
    ("BUG-03 连续拒单及成功前后家具 ID 唯一", t_skin_gift_reject),
    ("BUG-03 并发争最后一件装扮只写一次", t_skin_gift_race),
    ("BUG-16 精确星级、5038 兼容和旧档不补发", t_exact_rank_achievements),
    ("BUG-18 双入口引导按位推进与整组保护", t_guide_progress),
    ("BUG-11 商店 342 双币种、新增实例及拒单零写盘", t_mall_gun_delta),
    ("BUG-06+07 月签五个 2702 日与七日补给解耦", t_month_and_seven_supply),
    ("BUG-06 并发、旧档补标记和黑卡镜像", t_month_parallel_and_legacy),
    ("月签 2038 旧端投影与跨北京新年请求乱序", t_month_int32_wire_and_new_year_order),
    ("BUG-06 跨月日期与缺奖包回滚", t_month_rollover_and_abort),
    ("BUG-07 同日邮件去重、重试和零点解锁", t_seven_supply_claim),
    ("BUG-07 邮件写盘中断后不重复入账", t_seven_supply_interrupted),
    ("BUG-21 强化四维、经验、胶囊、过滤与双钱包", t_feed_cost),
    ("BUG-21 强化拒单不落盘", t_feed_reject),
    ("BUG-21 锚定选人成功与拒单", t_wish_select),
    ("BUG-21 资源和契约不足的拒单协议", t_wish_protocol),
    ("BUG-21 锚定各项前置拒单不落盘", t_wish_reject),
    ("BUG-21 迟发空池回滚及档位日志", t_wish_pool_abort),
    ("BUG-21 非快速七槽回包、进度及占位", t_wish_timed),
    ("BUG-21 零件恰足快速七槽回包及发放", t_wish_quick),
    ("BUG-08 连续快速构筑回写活动进度", t_wish_quick_progress),
    ("BUG-21 普通和快速保底命中后拒绝超限", t_wish_pity_limit),
    ("BUG-21 并发抢最后七槽费用", t_wish_race),
    ("BUG-21 强化四份后七槽快速构筑", t_feed_then_wish),
]


def main(argv):
    verbose = "-v" in argv or "--verbose" in argv
    selected = CHECKS
    if "--case" in argv:
        names = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "--case"]
        known = dict(CHECKS)
        if not names or argv[-1] == "--case" or any(name not in known for name in names):
            print("未知或缺失的 --case 名称", file=sys.stderr)
            return 2
        selected = [(name, known[name]) for name in names]
    for name, fn in selected:
        check(name, fn)
        if verbose and not FAILED:
            print("  ok   %s" % name)
    if verbose:
        print()
    print("=" * 58)
    print("回归门：%d 通过 / %d 失败 / 共 %d"
          % (len(PASSED), len(FAILED), len(selected)))
    if FAILED:
        print("-" * 58)
        for name, why in FAILED:
            print("  FAIL  %s" % name)
            print("        %s" % why)
        print("-" * 58)
        print("这些是已经定案的行为；红了说明改动把它改回去了，"
              "不要改断言来让它变绿。")
        return 1
    print("全部通过。")
    return 0


def _entry(argv):
    global handlers
    started = False
    try:
        with isolated_test(ROOT):
            import handlers
            started = True
            return main(argv)
    except Exception as exc:
        if started and not isinstance(exc, IsolationError):
            raise
        if not started:
            print("!! import server/handlers.py 失败：")
        traceback.print_exc()
        return 1 if started else 2


if __name__ == "__main__":
    sys.exit(_entry(sys.argv[1:]))
