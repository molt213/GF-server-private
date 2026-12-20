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
import os
import re
import sys
import traceback
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HANDLERS_PY = os.path.join(ROOT, "server", "handlers.py")
sys.path.insert(0, os.path.join(ROOT, "server"))

try:
    import handlers  # noqa: E402  (import 必须在 sys.path 调整之后)
except Exception:  # pragma: no cover - 连 import 都失败时直接报出来
    print("!! import server/handlers.py 失败：")
    traceback.print_exc()
    sys.exit(2)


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
    if 'user["experience"]' not in settle:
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
    """A2.2：101/201 禁止进入己方点、禁止两个敌实例同点（已规划占位）。"""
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
        # 2) 下一跳是己方单位所在点 → 原地不动。
        logs[:] = []
        persists[:] = []
        rows2 = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(13, belong=1, team_id=1),
        ]
        battle_dict["belong"] = {10: 2, 13: 1}
        battle_dict["spot_act_info"] = rows2
        patch("_enemy_team_ai", lambda tid: (101, "10,13"))
        moves2 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq(moves2, [], "禁止移动到有己方单位的点位")
        eq(int(rows2[0].get("enemy_instance_id") or 0), 10, "被己方阻挡原地")
        eq(logs, [], "被阻挡无 enemy_move 日志")
        eq(persists, [], "被阻挡不落盘")
        # 3) 101/201 口径：ai_content 路线本身是权威，下一项不要求 5002 邻接；
        #    下一项不在本图（越界）则原地不动（不跳过继续找）。
        rows3 = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(15, belong=3),
        ]
        battle_dict["belong"] = {10: 2, 15: 3}
        battle_dict["spot_act_info"] = rows3
        patch("_map_spot_routes", lambda mid: {10: set(), 15: set()})
        patch("_enemy_team_ai", lambda tid: (101, "10,15"))
        moves3 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves3],
           [(10, 15)], "101 下一项非邻接仍按路线移动")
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
    """A2.2：103 沿无向邻接 BFS 最近非 2 点、走第一跳、不穿己方/敌方占位、
    多实例确定性不同点、无路原地。"""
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
        # b) 中间点 2 有己方单位 → 不能穿过占位，原地不动。
        rows_b = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=2, team_id=1),
            _enemy_test_row(3, belong=3),
            _enemy_test_row(4, belong=3),
        ]
        moves_b = run_case(rows_b,
                           {1: {2}, 2: {1, 3, 4}, 3: {2}, 4: {2}},
                           {1: 2, 2: 2, 3: 3, 4: 3}, {800: (103, "")})
        eq(moves_b, [], "103 不应穿过己方占位")
        eq(int(rows_b[0].get("enemy_instance_id") or 0), 1, "被己方阻挡原地")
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
        ai_map = {700: (101, "10,11"), 701: (0, "")}
        patch(bmod, "_map_spot_routes",
              lambda mid: {10: {11}, 11: {10, 20}, 20: {11}})
        patch(bmod, "_enemy_team_ai",
              lambda tid: ai_map.get(int(tid), (0, "")))
        patch(bmod, "_battle_settle_log",
              lambda *a, **k: logs.append(a))
        patch(bmod, "_persist_battle", lambda: persists.append(1))
        patch(bmod, "_mission_special_type", lambda mid: 0)
        patch(bmod, "_refresh_type5_score", lambda mid=None: 0)
        patch(bmod, "_SUMMON_ENABLED", False)
        patch(smod, "_refresh_type5_score", lambda mid=None: 0)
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
        # 下一次 startEnemyTurn：无人可动 → enemy_move=[]，night to=from=当前位置。
        logs[:] = []
        persists[:] = []
        resp2 = handlers.mission_start_enemy_turn("u1", {})
        eq(resp2.get("enemy_move"), [], "无移动时 enemy_move 为 []")
        ne2 = {int(x["enemy_instance_id"]): x
               for x in (resp2.get("night_enemy") or [])}
        eq((ne2[10]["from_spot_id"], ne2[10]["to_spot_id"]), (11, 11),
           "无移动回合 night_enemy 应为 to=from=当前点")
        eq(logs, [], "无移动不记 enemy_move")
        eq(persists, [], "无移动不落盘")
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
        import copy
        import json
        snap = os.path.join(ROOT, ".tmp", "dev_l1_20261215.json")
        if not os.path.exists(snap):
            raise AssertionError("缺少快照 .tmp/dev_l1_20261215.json")
        with open(snap, encoding="utf-8") as f:
            data = copy.deepcopy(json.load(f))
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


# ------------------------------------------------------------------ 主流程

CHECKS = [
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
]


def main(argv):
    verbose = "-v" in argv or "--verbose" in argv
    for name, fn in CHECKS:
        check(name, fn)
        if verbose and not FAILED:
            print("  ok   %s" % name)
    if verbose:
        print()
    print("=" * 58)
    print("回归门：%d 通过 / %d 失败 / 共 %d"
          % (len(PASSED), len(FAILED), len(CHECKS)))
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
