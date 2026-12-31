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


def t_multi_slots_all_or_none():
    """槽 1 占用时仍继续搜，只在全部空位不够时拒单。"""
    for card in (True, False):
        eq(handlers._multi_slots({}, 1, 3, 3, {"1"}, card_slots=card), None)
        eq(handlers._multi_slots({}, 1, 2, 3, {"1"}, card_slots=card), [3, 5] if card else [2, 3])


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


def t_commander_exp_boundaries():
    """506 指挥官累计阈值与旧档。缺字段、已入账和来源不明的旧字段分开处理。"""
    from handlers_impl import common as c
    for lv, start, threshold in ((1, 0, 100), (24, 27600, 30000),
                                 (25, 30000, 32500), (26, 32500, 35200),
                                 (99, 1281600, 1320800)):
        for delta in (-1, 0, 1):
            data = {"user_info": dict(lv=str(lv), experience=str(start))}
            gain = threshold - start + delta
            eq(c.add_commander_experience(data, gain), gain)
            eq(data["user_info"], dict(lv=str(lv + (delta >= 0)),
                                       experience=str(threshold + delta)))
    for u in ({"lv": "20"}, {"lv": "20", "experience": "0"}):
        eq(c.add_commander_experience({"user_info": u}, "100"), 100)
        eq(u, {"lv": "20", "experience": "19100"})
    for before, expected in (
        ({"user_exp": "300"}, {"lv": "3", "experience": "300"}),
        ({"lv": "1", "experience": "0", "user_exp": "99"}, {"lv": "1", "experience": "99"}),
        ({"lv": "30"}, {"lv": "30", "experience": "44500"}),
        ({"lv": "20", "experience": "0", "user_exp": "50"},
         {"lv": "20", "experience": "19000", "user_exp": "50"}),
    ):
        data = {"user_info": before}
        eq(c.migrate_buggy_commander_experience(data), True)
        eq(c.migrate_buggy_commander_experience(data), False)
        eq(data["user_info"], expected)
    for u in ({"lv": "20", "experience": "100"}, {"lv": "101", "experience": "0"},
              {"lv": "3", "experience": "300", "user_exp": "300"},
              *({"user_exp": v} for v in (None, 0, 100, -1, True, "bad", "2147483648"))):
        original = dict(u)
        eq(c.migrate_buggy_commander_experience({"user_info": u}), False)
        eq(u, original)
    for lv, start in (("20", "100"), ("101", "1500000")):
        u = dict(lv=lv, experience=start)
        eq(c.add_commander_experience({"user_info": u}, 5), 5)
        eq(u, dict(lv=lv, experience=str(int(start) + 5)))


def t_commander_exp_commit():
    """首页迁移和发奖使用同一笔提交。替换失败保留旧档，重跑和并发不丢增量。"""
    import achievement_system as ach
    from pathlib import Path
    from handlers_impl import common as c
    seed = dict(user_info=dict(id="83", lv="1", user_exp="295"))
    with _isolated_player(seed) as state:
        with patch.object(Path, "replace", side_effect=OSError("replace failed")):
            try:
                ach.on_home("83")
            except OSError:
                pass
            else:
                raise AssertionError("迁移写失败仍成功")
        eq(state.load(), seed)
        ach.on_home("83")
        migrated = state.load()
        eq(migrated["user_info"], dict(id="83", lv="2", experience="295"))
        ach.on_home("83")
        eq(state.load(), migrated)
        with patch.object(state, "save", wraps=state.save) as save:
            for bad in (True, False, -1, 1.5, "1.5", 2**31, 2147483647):
                try:
                    state.mutate(lambda d: c._grant_package(d, dict(gem=2, user_exp=bad)))
                except ValueError:
                    pass
                else:
                    raise AssertionError("非法奖包经验 %r 仍成功" % (bad,))
            eq(save.call_count, 0)
            eq(state.load(), migrated)
        def grant(amount):
            state.mutate(lambda d: c._grant_package(d, dict(user_exp=amount)))
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(grant, ("5", 7)))
        eq(state.load()["user_info"], dict(id="83", lv="3", experience="307"))


def t_commander_exp_mail():
    """一键领取允许跳过坏信，坏经验不能让同封其它资产先落账。"""
    from handlers_impl import common
    for raw in (False, True, -1, 1.5, "bad", "2147483648", "100"):
        seed = dict(user_info=dict(id="83", lv="20", experience="0", gem="1"))
        mails = [dict(id="1", type="10", if_received="0", user_exp=raw, gem="7"),
                 dict(id="2", type="1", if_received="0", gem="3")]
        with _isolated_player(seed, mails) as state:
            for _ in range(2):
                handlers.dispatch("Index/quickGetResourceInMails", "83", {})
                common._cache.clear()
                u = state.load()["user_info"]
                eq((u["gem"], u["experience"], common.mails_content()[0]["if_received"]),
                   ("11", "19100", "1") if raw == "100" else ("4", "0", "0"), raw)


def t_commander_exp_automission():
    """5039 普通 1-1 每批 5，跨 3 级与同量战斗一致，重复结算不叠加。"""
    from handlers_impl import battle_settle as bs, common, quest
    row = next(x for x in quest._career_quest_rows() if x["id"] == 21)
    eq(row["unlock_lv"], "3")
    seed = dict(user_info=dict(id="83", lv="2", experience="295"))
    eq(quest._career_unlocked(seed, row, quest._career_progress_index(seed), set()), False)
    act = dict(id="1", auto_mission_id="5", team_ids="1", number="1", end_time="1")
    with _isolated_player(dict(seed, auto_mission_act_info=[act])) as state:
        def finish():
            return handlers.dispatch("Automission/finishAutomission", "83", {"auto_mission_id": 5})
        first = finish()
        eq((first["success_number"], first["add_user_exp"], first["free_exp"]), (1, 5, 2))
        eq((type(first["add_user_exp"]), type(first["free_exp"])), (int, int))
        saved = state.load()
        eq(saved["auto_mission_act_info"], [])
        eq(common._item_num(saved, 507), 2)
        eq(first["user_info"], saved["user_info"])
        eq((saved["user_info"]["lv"], saved["user_info"]["experience"]), ("3", "300"))
        eq(quest._career_unlocked(saved, row, quest._career_progress_index(saved), set()), True)
        eq(finish()["add_user_exp"], 0)
        eq(state.load(), saved)
    with _isolated_player(seed) as state, patch.dict(bs._BATTLE, seed=83, turn=1, clear=True):
        def win():
            return bs._credit_battle_exp(5, {"user_exp": 5}, [], None, 90, True, "team")
        eq(win()["user"], 5)
        eq(win()["user"], 0)
        eq(state.load()["user_info"], dict(id="83", lv="3", experience="300"))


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


def t_enemy_mission_default():
    """506 队伍策略 0 时另查驻守和关卡默认。1-6 有随机阻挡链，2-1 只向指挥部进攻。"""
    from handlers_impl import common
    b, _ = _battle_modules_a2()
    points = common._stc_zip_rows(5002)
    if points:
        eq(b._initial_boss_hp(27), 500, "1-6 普通稻草人")
        eq(b._initial_boss_hp(49), 2400, "紧急稻草人")
        eq(b._initial_boss_hp(26), 0, "非首领不得带首领血量")
        eq(b._initial_boss_hp(1231501), 10000, "同编组多首领不求和")
        eq(b._initial_boss_hp(27, 0.02), 10)

    def play(mid, seed, *, missing=False, support=None):
        spots = [(r[0], r[9], r[2], r[4], r[7], r[21]) for r in points if r[1] == mid]
        rows = [_enemy_test_row(i, owner, team, i if team else 0)
                for i, owner, _, _, team, _ in spots]
        if support is not None:
            next(r for r in rows if r["spot_id"] == support)["squad_instance_ids"] = [7]
        game = dict(mission_id=mid, spot_act_info=rows, seed=seed, turn=1,
                    belong={r["spot_id"]: r["belong"] for r in rows})
        with (patch.dict(b._BATTLE, game, clear=True), patch.object(b, "_battle_settle_log"),
              patch.object(b, "_map_spots", return_value=spots)):
            if missing:
                with patch.object(b, "_stc_objs", return_value=[]):
                    moves = b._enemy_move_turn(mid, persist=False)
            else:
                moves = b._enemy_move_turn(mid, persist=False)
            occupied = [r["spot_id"] for r in rows if r["enemy_team_id"]]
            eq(len(set(occupied)), sum(bool(x[4]) for x in spots), "敌人重合或丢失")
            return {m["from_spot_id"]: m["to_spot_id"] for m in moves}

    for mid in (5, 6, 7):
        eq(play(mid, 7), {}, "第一章待机图不能套用随机移动")
    eq(play(8, 7, missing=True), {}, "缺失敌队表不能被当作默认策略")
    eq(play(8, 7)[117], 115)
    eq(play(4, 1)[55], 50)
    eq(50 in play(4, 1, support=50).values(), False, "敌方不能与重装小队叠放")
    eq(play(9, 7)[126], 125)
    eq(play(10, 7), play(10, 7), "同局同轮种子回放")
    eq(play(10, 1)[147], 146, "1-6 首领没有驻守标记，出口空闲时可移动")
    choices = set()
    for seed in range(1, 13):
        moves = play(10, seed)
        choices.add(moves[138])
        eq(moves.get(140), None if moves[138] == 137 else 137, "先动的队伍会占用后续路径")
        eq(moves[141], 138, "已腾空的节点可供下一队进入")
    eq(choices, {137, 142}, "随机分岔两路均可达")
    attack = play(15, 7)
    eq([attack[i] for i in (204, 206, 208, 347)], [203, 205, 346, 209])
    eq(attack[209] in (206, 208), True)
    eq(271 in play(20, 7), False, "独立驻守标志优先")
    eq(play(11, 7) != {}, True, "紧急 1-1 的进攻策略")
    with patch.object(b, "_mission_row", return_value={"enemy_ai_type": -1, "special_type": 0}):
        eq(play(90001, 7), {}, "缺夜战标记的未知值不能套白天策略")
    eq(play(90001, 7, missing=True), {}, "夜战也不能对缺表队伍猜测行动")
    eq(play(90001, 1)[1308], 1310, "夜战 -1 对应 5089 的 ai_random")
    eq(play(10001, 1)[1145], 1149, "活动图使用本图默认")
    eq(play(1101, 1)[941], 938, "有图模拟作战使用本图默认")


def t_enemy_patrol_alert_and_lock():
    """巡逻往返、临时接敌后归位，106 按实时友军位置改道。"""
    b, _ = _battle_modules_a2()
    routes = {1: {2}, 2: {1, 3, 4}, 3: {2}, 4: {2, 5}, 5: {4}}
    rows = [_enemy_test_row(1, 2, 700, 10)] + [_enemy_test_row(s) for s in range(2, 6)]
    case = dict(mission_id=105, seed=3, turn=1, spot_act_info=rows, belong={1: 2, 2: 2})

    def step():
        moves = b._enemy_move_turn(105, persist=False)
        b._BATTLE["turn"] += 1
        return [x["to_spot_id"] for x in moves]

    with (patch.dict(b._BATTLE, case, clear=True), patch.object(b, "_battle_settle_log"),
          patch.object(b, "_map_spot_routes", return_value=routes),
          patch.object(b, "_enemy_team_ai", return_value=(201, "1,2,3|750000")) as ai):
        eq([step() for _ in range(5)], [[2], [3], [2], [1], [2]])
        eq(b._guard_wire_rows(rows)[1]["enemy_ai_para"], "750000@1,2,3")
        eq(rows[1]["enemy_ai_para"], "1,2,3|750000")
        rows[3]["team_id"] = 1
        eq(step(), [4], "侧面一格有梯队，应偏离巡逻线接敌")
        eq(b._BATTLE.pop("enemy_contacts")["4:10"]["spot_id"], 4)
        rows[3]["team_id"], rows[4]["team_id"] = 0, 1
        eq(step(), [2], "不可追出两格")
        eq(step(), [3], "归队后沿离开前方向续走")
        ai.return_value = (106, "541400:15")
        eq(step(), [], "目标 NPC 不在场")
        rows[4]["team_id"] = 0
        npc = dict(ally_team_id=541400, spot_id=4)
        b._BATTLE["ally_instances"] = [npc]
        rows[3]["ally_instance_ids"] = [77]
        eq(step(), [2])
        eq(step(), [], "不能用普通梯队协议覆盖指定 NPC")
        rows[3]["ally_instance_ids"], npc["spot_id"] = [], 5
        rows[4]["ally_instance_ids"] = [77]
        eq(step(), [4], "锁定跟随 NPC 移动")
        npc["hp_percent"] = 0
        eq(step(), [])
    eq(b._enemy_team_ai(2648), (101, "11695,11696,11708,11707,11695"), "跨图点号")
    eq(b._enemy_team_ai(6513502), (101, "66597,66572,66578,66588,66597"))
    eq(b._enemy_team_ai(612302)[1].split(",")[10], "79318")


def t_enemy_npc_side():
    """殊死突围的 5338 由 5061 第三段驱动。不得在我方回合先行染蓝。"""
    b, s = _battle_modules_a2()
    cfg = b._ally_team_cfg(9910001)
    eq((cfg["initial_type"], cfg["ai"], cfg["ai_content"]), (2, "101;0;101", "5338,5337;0;5338,5337"))
    npc = dict(spot_id=5338, ally_team_id=9910001, ally_instance_id=5338, hp_percent=1.0)
    rows = [_enemy_test_row(5338, 2, ally_instance_ids=[5338]), _enemy_test_row(5337, 3)]
    case = dict(mission_id=100, turn=1, seed=7, spot_act_info=rows, belong={5338: 2, 5337: 3},
                mission_ally_spots=[dict(npc)], ally_instances=[dict(npc)])
    with (patch.dict(b._BATTLE, case, clear=True),
          patch.object(b, "_map_spot_extra", return_value={"ally_team_id": 9910001}),
          patch.object(b, "_map_spot_routes", return_value={5338: {5337}, 5337: {5338}}),
          patch.object(b, "_battle_settle_log"), patch.object(b, "_persist_battle"),
          patch.object(s, "_persist_battle"), patch.object(s, "_refresh_type5_score", return_value=0)):
        b._attach_ally_spot_rows(rows, 100)
        eq(rows[0]["belong"], 2, "敌方 NPC 出生点不得变蓝")
        with patch.object(b, "_map_spots", return_value=[(5338, 2, 2, "5337", 0, 0)]):
            extra = b._attach_ally_spot_rows([dict(rows[1])], 100)
            eq(extra[-1]["belong"], 2, "补行也须保留出生地原色")
        eq(b._capture_projection(100)[5338], 2)
        eq(s.mission_ally_my_side_move("77", {})["ally_move"], [])
        rows[1]["squad_instance_ids"] = [7]
        eq(b._hostile_npc_turn(100), [], "重装占位不可当成空地")
        rows[1]["squad_instance_ids"] = []
        moves = b._hostile_npc_turn(100)
        eq([(x["ally_instance_id"], x["from_spot_id"], x["to_spot_id"]) for x in moves],
           [(5338, 5338, 5337)])
        eq((rows[0]["ally_instance_ids"], rows[1]["ally_instance_ids"]), ([], [5338]))
        eq([case[key][0]["spot_id"] for key in ("ally_instances", "mission_ally_spots")], [5337, 5337])
        eq((rows[1]["belong"], case["belong"][5337]), (3, 3))
        eq(b._enemy_capture_settle(100), [5337])
        eq((rows[1]["belong"], case["belong"][5337]), (2, 2))
        eq(b._capture_projection(100)[5337], 2)
        eq(b._settle_spot_capture(100), [])
        eq(case["belong"][5337], 2, "我方结束回合不能收走敌对 NPC 的点")
        rows[0]["ally_instance_ids"] = [77]
        eq(b._settle_spot_capture(100), [5338], "我方友军仍应占领")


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
    """101/201 只沿相邻路线接战，两个敌实例仍不能同点。"""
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
        # 2) 10→13 中间隔着 11，不能越点接战。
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
        eq(moves2, [], "禁止跨越 11 直接接战")
        eq(int(rows2[0].get("enemy_instance_id") or 0), 10, "非邻接原地")
        eq(logs, [], "被阻挡无 enemy_move 日志")
        eq(persists, [], "被阻挡不落盘")
        # 3) 路线不能跳过非邻接空点或越界。补齐邻接后正常移动。
        rows3 = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
            _enemy_test_row(15, belong=3),
        ]
        battle_dict["belong"] = {10: 2, 15: 3}
        battle_dict["spot_act_info"] = rows3
        patch("_map_spot_routes", lambda mid: {10: set(), 15: set()})
        patch("_enemy_team_ai", lambda tid: (101, "10,15"))
        moves3 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq((moves3, logs, persists), ([], [], []), "101 不能跳过无路空点")
        patch("_map_spot_routes", lambda mid: {10: {15}, 15: set()})
        moves3 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves3],
           [(10, 15)], "101 邻接下一项按路线移动")
        rows4 = [
            _enemy_test_row(10, belong=2, team=700, iid=10, ai=101),
        ]
        battle_dict["belong"] = {10: 2}
        battle_dict["spot_act_info"] = rows4
        patch("_enemy_team_ai", lambda tid: (101, "10,99"))
        moves4 = handlers._enemy_move_turn(90005, "Mission/startEnemyTurn")
        eq(moves4, [], "101 下一项不在本图应原地不动")
        eq(int(rows4[0].get("enemy_instance_id") or 0), 10, "越界不移动")
        # 4) 两队同时冲向同一驻点，首个合法实例接战。驻点不变色。
        patch("_map_spot_routes", lambda mid: {10: {11}, 11: {10, 20}, 20: {11}})
        patch("_enemy_team_ai", lambda tid: (201, "10,11,20,11|512"))
        battle_dict["belong"] = {10: 2, 11: 1, 20: 2}
        battle_dict["spot_act_info"] = [
            _enemy_test_row(10, 2, 700, 10), _enemy_test_row(11, 1, team_id=1),
            _enemy_test_row(20, 2, 700, 20)]
        battle_dict["enemy_turn_moves"] = {}
        logs.clear()
        persists.clear()
        moves5 = handlers._enemy_move_turn(90005)
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves5], [(10, 11)])
        eq(battle_dict["enemy_contacts"]["11:10"]["team_id"], 1)
        eq(battle_dict["spot_act_info"][2]["enemy_instance_id"], 20)
        eq((battle_dict["belong"][11], len(logs), persists), (1, 1, [1]))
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
    writes = []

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
        writes.clear()
        patch("_battle_settle_log", lambda *a, **k: writes.append(a[0]))
        patch("_persist_battle", lambda: writes.append("save"))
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
        eq(writes, [], "中转被挡不写")
        rows_b[1]["belong"] = 1
        attack = run_case(rows_b, {1: {2}, 2: {1, 3}, 3: {2}},
                          {1: 2, 2: 1, 3: 3}, {800: (103, "")})
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in attack], [(1, 2)])
        eq((battle_dict["enemy_contacts"]["2:1"]["spot_id"], rows_b[1]["team_id"],
            rows_b[1]["belong"], writes), (2, 1, 1, ["enemy_move", "save"]))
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
        # e) 5002.c4 只给出边。同一条链先验反向不可走，再验正向首跳。
        rows_e = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=2),
            _enemy_test_row(3, belong=3),
        ]
        moves_e = run_case(
            rows_e,
            {1: set(), 2: {1}, 3: {2}},
            {1: 2, 2: 2, 3: 3}, {800: (103, "")})
        eq(moves_e, [], "103 不能靠邻点指向自己逆行")
        moves_e = run_case(rows_e, {1: {2}, 2: {3}, 3: set()},
                           {1: 2, 2: 2, 3: 3}, {800: (103, "")})
        eq([(m["enemy_instance_id"], m["to_spot_id"]) for m in moves_e],
           [(1, 2)], "103 可沿正向连通链前进一步")
        # f) 孤立点/无路 → 原地不动。
        rows_f = [
            _enemy_test_row(1, belong=2, team=800, iid=1, ai=103),
            _enemy_test_row(2, belong=3),
        ]
        moves_f = run_case(
            rows_f, {1: set(), 2: set()}, {1: 2, 2: 3}, {800: (103, "")})
        eq(moves_f, [], "无路应原地不动")
        eq(writes, [], "无路不写")
    finally:
        for name, val in reversed(saved_attrs):
            setattr(bmod, name, val)
        battle_dict.clear()
        battle_dict.update(saved_contents)


@contextmanager
def _enemy_contact_case(*, level_two=False):
    """两队防守。敌 1 和 3 争点 2，敌 6 的独立移动不能要求客户端另发续步。"""
    b, s = _battle_modules_a2()
    rows = [_enemy_test_row(1, 2, 3, 1), _enemy_test_row(2, 1, team_id=1),
            _enemy_test_row(3, 2, 4, 3), _enemy_test_row(4, 1, team_id=2),
            _enemy_test_row(5, 3), _enemy_test_row(6, 3, 5, 6)]
    routes = {1: {2}, 2: {1, 3}, 3: {2, 6}, 4: set(), 5: {6}, 6: {3, 5}}
    spots = [(i, row["belong"], 1 if i == 4 else 2, "", row["enemy_team_id"], 0)
             for i, row in enumerate(rows, 1)]
    player = dict(user_info={"id": "77", "experience": "0", "level": "1"}, user_record={},
                  gun_with_user_info=[dict(id=str(gid), team_id=str(tid), gun_id="29", number="1",
                                           gun_level="1", gun_exp="0", ammo="5", mre="10", life="50")
                                      for gid, tid in ((701, 1), (702, 2))])
    if level_two:
        # Lv2 累计 100，本场 MVP 得 156，仍低于 Lv3 的 300。单独核战损写回。
        player["gun_with_user_info"][0].update(gun_level="2", gun_exp="100")
    ai = {3: (102, "1"), 4: (101, "3,2"), 5: (101, "6,5")}
    case = dict(mission_id=6, uid="77", turn=1, turn_ended=1, seed=7, battle_started_ns=7788,
                spot_act_info=rows, ap=1, started=True, had_teams=True, team_spots={"1": 2, "2": 4},
                belong={row["spot_id"]: row["belong"] for row in rows}, guard_home={"1": 1})
    with (_isolated_player(player) as state, patch.dict(b._BATTLE, case, clear=True),
          patch.dict(s._LAST_MISSION_RESULT, {}, clear=True),
          patch.object(b, "_BATTLE_STATE_PATH", state.L1_FILE.parent / "battle_state.json"),
          patch.object(b, "_map_spot_routes", return_value=routes),
          patch.object(b, "_map_spots", return_value=spots),
          patch.object(s, "_map_spots", return_value=spots),
          patch.object(b, "_enemy_team_ai", side_effect=lambda tid: ai.get(tid, (0, ""))),
          patch.object(b, "_battle_settle_log"), patch.object(s, "_battle_settle_log")):
        b._save_battle_state()
        yield b, state


def t_reinforce_ap():
    """普通梯队战中落位、余额、续战与重发走同一个账本。"""
    b, s = _battle_modules_a2()
    data = dict(user_info={"id": "42"}, user_record={},
                gun_with_user_info=[dict(id=str(i), gun_id="29", team_id=str(i))
                                    for i in (1, 2, 3)])
    rows = [_enemy_test_row(i, 1, team_id=1 if i == 9 else 0) for i in (9, 12, 15)]
    spots = [(9, 1, 1, "12", 0, 0), (12, 1, 3, "9", 0, 0), (15, 2, 3, "", 0, 0)]
    board = dict(mission_id=2, turn=1, ap=1, started=True, seed=5, battle_started_ns=90,
                 spot_act_info=rows, team_spots={"1": 9}, belong={9: 1, 12: 1, 15: 1})
    board["uid"] = data["user_info"]["id"]
    action = "Mission/reinforceTeam"
    req = dict(team_id=2, spot_id=12)
    with (_isolated_player(data) as state, patch.dict(b._BATTLE, board, clear=True),
          patch.object(b, "_BATTLE_STATE_PATH", state.L1_FILE.parent / "board.json"),
          patch.object(b, "RESUME_ENABLED", True),
          patch.object(s, "_map_spots", return_value=spots)):
        with _no_factory_writes(state):
            handlers.dispatch("Mission/reinforceSquad", "42", dict(spot=12, squad=2))
            handlers.dispatch("Mission/reinforceFriendTeam", "42", dict(req, friend_team_id=-1))
            eq((b._BATTLE["ap"], b._BATTLE["team_spots"], rows[1]["team_id"]), (1, {"1": 9}, 0))
            for bad in (dict(req, team_id=True), dict(req, team_id=1), dict(req, spot_id=9),
                        dict(req, team_id=4), dict(req, turn=2)):
                _gateway_request(state, action, bad, "当前无法部署该梯队。")
        out = _gateway_request(state, action, req)
        eq(out["ap"], 0)
        eq([x["spot_id"] for x in out["spot_act_info"] if x["team_id"] == 2], [12])
        rec = state.load()["mission_act_info"]
        eq((rec["ap"], json.loads(rec["ally1_add"])), ("0", {"1": 9, "2": 12}))
        b._BATTLE.clear()
        b._load_battle_state()
        eq(_gateway_request(state, action, req), out)
        with _no_factory_writes(state):
            _gateway_request(state, action, dict(team_id=3, spot_id=15), "行动点数不足。")
        eq(b._BATTLE["ap"], 0)
        eq(state.load()["_career_quests"]["events"]["reinforce_team2"], 1)


def t_enemy_contact_round():
    """506 接战可跨重启回放，守军胜负先于占领。不同敌军不能共用一份结算。"""
    from copy import deepcopy

    def call(name, req=None, uid="77"):
        return handlers.dispatch("Mission/" + name, uid, req or {})

    for won in (True, False):
        with _enemy_contact_case(level_two=won) as (b, state), ThreadPoolExecutor(2) as pool:
            board = b._BATTLE
            a, again = list(pool.map(lambda _: call("startEnemyTurn"), range(2)))
            eq(a, again)
            eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
                for m in a["enemy_move"]], [(1, 1, 2), (6, 6, 5)])
            eq(a["enemy_instance_info"]["1"]["spot_id"], 2)
            eq(a["spot_act_info"][1]["team_id"], 1)
            eq("enemy_contact" in json.dumps(a), False)
            board.clear()
            b._load_battle_state()
            eq(call("startEnemyTurn"), a)
            req = dict(spot_id=2, if_enemy_die=won, mvp=701, current_time=123,
                       guns=[dict(id=701, life=41 if won else 0)])
            before = deepcopy(board)
            files = (state.L1_FILE, b._BATTLE_STATE_PATH)
            contents = [p.read_bytes() for p in files]
            with patch.object(state, "save", wraps=state.save) as save:
                for name in ("endEnemyTurn", "startTurn", "endTurn", "teamMove",
                             "withdrawTeam", "accountMission"):
                    eq("__raw_text__" in call(name, {"spot_id": 2}), True, name)
                eq(call("enemyTurnMove")["spot_act_info"], a["spot_act_info"])
                for bad in (dict(spot_id=1), dict(if_enemy_die="0"), dict(team_id=2),
                            dict(battle_started_ns=7), dict(turn=2), dict(enemy_instance_id=3),
                            dict(guns=[]), dict(guns=[dict(id=702, life=10)], mvp=702),
                            dict(guns=req["guns"] * 2), dict(current_time=None)):
                    eq("__raw_text__" in call("battleFinish", dict(req, **bad)), True)
                eq("__raw_text__" in call("battleFinish", req, "78"), True)
                short = dict(req)
                short.pop("current_time")
                eq("__raw_text__" in call("battleFinish", short), True)
                eq(board, before)
                eq([p.read_bytes() for p in files], contents)
                eq(save.call_count, 0)
                first, second = list(pool.map(lambda _: call("battleFinish", req), range(2)))
                eq(first, second)
                eq(save.call_count, 1)
            saved = state.load()
            one, two = saved["gun_with_user_info"]
            eq((one["ammo"], one["mre"], one["life"]), ("4", "9", "41" if won else "0"))
            eq((two["ammo"], two["mre"], two["life"]), ("5", "10", "50"))
            eq((one["gun_level"], one["gun_exp"]), ("2", "256") if won else ("1", "0"))
            eq(len(saved["battle_exp_log"]), 1)
            eq((board["turn"], board["ap"], b._battle_belong()[2]), (1, 1, 1))
            target = board["spot_act_info"][1]
            eq((target["team_id"], target["enemy_instance_id"]), (1, 0) if won else (0, 1))
            eq("1" in board["team_spots"], won)
            eq("change_belong" in first, False)
            eq("__raw_text__" in call("battleFinish", dict(req, if_enemy_die=not won)), True)
            eq("__raw_text__" in call("startTurn"), True)
            board.clear()
            b._load_battle_state()
            eq(call("battleFinish", req), first)
            eq(state.load(), saved)
            end = call("endEnemyTurn")
            eq(end["change_belong"], {"5": 2} if won else {"2": 2, "5": 2})
            eq(call("endEnemyTurn"), end)
            nxt = call("startTurn")
            eq((board["turn"], nxt["ap"]), (2, 3 if won else 2))
            eq(call("startTurn"), nxt)
            eq(board["turn"], 2)
            if won:
                call("endTurn")
                moves = call("startEnemyTurn")["enemy_move"]
                eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"])
                    for m in moves], [(3, 3, 2), (6, 5, 6)], "按本轮优先序，接战无需排到最后")
                eq(board["enemy_contacts"]["2:3"]["enemy_instance_id"], 3)
                board.clear()
                b._load_battle_state()
                eq("__raw_text__" in call("battleFinish", req), True)
                eq(state.load()["gun_with_user_info"][0]["ammo"], "4")
                eq("battle_rank" in call("battleFinish", dict(req, current_time=456)), True)
                eq(state.load()["gun_with_user_info"][0]["ammo"], "3")


def t_enemy_contact_commit():
    """L1 替换前失败零扣费，替换后战局保存中断可按同笔流水恢复。"""
    from pathlib import Path

    for after in (False, True):
        with _enemy_contact_case() as (b, state):
            handlers.mission_start_enemy_turn("77", {})
            req = dict(spot_id=2, if_enemy_die=True, current_time=123, guns=[dict(id=701, life=40)])
            target = b._BATTLE_STATE_PATH if after else state.L1_FILE
            replace = Path.replace

            def fail(path, dest):
                if dest == target:
                    raise OSError("contact commit")
                return replace(path, dest)

            with patch.object(Path, "replace", fail):
                try:
                    handlers.mission_battle_finish("77", req)
                except OSError as exc:
                    eq(str(exc), "contact commit")
                else:
                    raise AssertionError("替换失败不可回成功")
            eq(state.load()["gun_with_user_info"][0]["ammo"], "4" if after else "5")
            b._BATTLE.clear()
            b._load_battle_state()
            eq(bool(b._BATTLE.get("enemy_contacts")), not after)
            eq("battle_rank" in handlers.mission_battle_finish("77", req), True)
            eq(state.load()["gun_with_user_info"][0]["ammo"], "4")
            eq(len(state.load()["battle_exp_log"]), 1)


@contextmanager
def board506(mid, start, **extra):
    from handlers_impl.common import _stc_zip_rows
    b, s = _battle_modules_a2()
    data = dict(user_info={"id": "77", "experience": "0", "level": "1"}, user_record={},
                gun_with_user_info=[dict(id="701", team_id="1", ammo="5", mre="10", life="50",
                                         gun_id="29", number="1", gun_level="1", gun_exp="0")])
    points = {r[0]: r for r in _stc_zip_rows(5002) if r[1] == mid}
    assert start in points, "缺少战术地图表"
    spots = [(r[0], r[9], r[2], r[4], 0, r[21]) for r in points.values()]
    rows = {k: _enemy_test_row(k, v[9], team_id=int(k == start)) for k, v in points.items()}
    case = dict(mission_id=mid, seed=7, battle_started_ns=1234, started=True,
                spot_id=start, turn=1, ap=25, spot_act_info=list(rows.values()),
                team_spots={"1": start}, belong={k: v[9] for k, v in points.items()}, **extra)
    case["uid"] = data["user_info"]["id"]
    with (_isolated_player(data) as state, patch.dict(b._BATTLE, case, clear=True),
          patch.object(b, "_BATTLE_STATE_PATH", state.L1_FILE.parent / "map.json"),
          patch.object(b, "_map_spots", return_value=spots), patch.object(s, "_map_spots", return_value=spots),
          patch.object(b, "_map_spot_extra", side_effect=lambda m, i: {"ally_team_id": points[i][8]}),
          patch.object(b, "_battle_settle_log"), patch.object(s, "_battle_settle_log")):
        yield b, rows, state


def act506(name, **req):
    return handlers.dispatch("Mission/" + name, "77", req)


def control506(src, site, skill, *targets):
    return act506("buildingSkillPerform", trigger_type=99901, trigger_person_info={"team_id": 1},
                  trigger_person_spot=src, building_spot_id=site,
                  active_mission_skills={str(skill): list(targets)})


def marks506(reply, site):
    return sorted(r["special_spot_config_id"] for r in reply["fairy_skill_on_spot"][str(site)].values())


def t_defense_batch():
    with _enemy_contact_case() as (b, state):
        rows = b._BATTLE["spot_act_info"]
        rows[1].update(squad_instance_ids=[11], ally_instance_ids=[12])
        with (patch.object(b, "_map_spot_routes", return_value={1: {2}, 3: {4}, 6: {1}}),
              patch.object(b, "_enemy_team_ai", side_effect=lambda i: (101, {3:"1,2", 4:"3,4", 5:"6,1"}[i]))):
            out = act506("startEnemyTurn")
        eq([(m["from_spot_id"], m["to_spot_id"]) for m in out["enemy_move"]], [(1, 2), (3, 4), (6, 1)])
        eq(out["target_moved_step"], {"1": {"4": {"1": 1, "3": 1, "6": 1}}})
        eq(act506("enemyTurnMove")["target_moved_step"], out["target_moved_step"])
        req = dict(spot_id=4, if_enemy_die=True, current_time=123, guns=[dict(id=702, life=30)])
        first = act506("battleFinish", **req)
        eq("battle_rank" in first, True)
        eq(act506("startEnemyTurn")["enemy_move"], [])
        eq("__raw_text__" in act506("endEnemyTurn"), True)
        b._BATTLE.clear()
        b._load_battle_state()
        eq(act506("battleFinish", **req), first)
        eq("__raw_text__" in act506("battleFinish", **req, boss_hp=17), True)
        second = act506("battleFinish", spot_id=2, if_enemy_die=False, current_time=123,
                        guns=[dict(id=701, life=0)])
        eq("battle_rank" in second, True)
        eq(act506("battleFinish", **req), first)
        eq(len(state.load()["battle_exp_log"]), 2)
        eq([r["ammo"] for r in state.load()["gun_with_user_info"]], ["4", "4"])
        eq("change_belong" in act506("endEnemyTurn"), True)


def t_defense_snapshot():
    with _enemy_contact_case() as (b, state):
        data = state.load()
        gid = 2**53 + 1
        data["gun_with_user_info"][0]["id"] = str(gid)
        state.save(data, "synthetic")
        act506("startEnemyTurn")
        data = state.load()
        data["gun_with_user_info"][1]["team_id"] = "1"
        state.save(data, "synthetic")
        req = dict(spot_id=2, if_enemy_die=True, mvp=723, current_time=123, boss_hp=0)
        eq("__raw_text__" in act506("battleFinish", guns=[dict(id=gid-1, life=42)], **req), True)
        result = act506("battleFinish", guns=[dict(id=gid, life=0)], **req)
        eq("battle_rank" in result, True)
        eq(state.load()["gun_with_user_info"][0]["life"], "0")
        eq("change_belong" in act506("endEnemyTurn"), True)
        eq("ap" in act506("startTurn"), True)


def t_defense_route(kind, won=False):
    with _enemy_contact_case() as (b, state):
        row = b._BATTLE["spot_act_info"][1]
        data = state.load()
        if kind == "sangvis":
            row.update(team_id=0, sangvis_team_id=1)
            data["sangvis_team_with_user_info"] = [{"team_id":"1", "info":{"1":{"sangvis_with_user_id":"901"}}}]
            data["sangvis_with_user_info"] = [dict(id="901", life="56", ammo="5", mre="9")]
            unit = dict(sangvises=[dict(id=901, life=23)])
        else:
            row.update(team_id=0, vehicle_with_user_id=901)
            data["vehicle_with_user_info"] = {"8": dict(id="901", life="56", ammo="5", mre="9")}
            unit = dict(vehicle=dict(id=901, life=23))
        b._BATTLE["team_spots"].pop("1")
        state.save(data, "synthetic")
        out = act506("startEnemyTurn")
        eq(any(r["to_spot_id"] == 2 for r in out["enemy_move"]), True)
        b._BATTLE["battle_gun_ids"] = ["701"]
        req = dict(spot_id=2, if_enemy_die=won, current_time=123, **unit)
        eq("__raw_text__" in act506("battleFinish", **req), True)
        result = act506(kind + "BattleFinish", **req)
        eq("battle_rank" in result, True)
        eq(act506(kind + "BattleFinish", **req), result)
        saved = state.load()
        member = saved[kind + "_with_user_info"][0 if kind == "sangvis" else "8"]
        eq([member[k] for k in ("life", "ammo", "mre")], ["23", "3", "8"])
        eq(saved["gun_with_user_info"], data["gun_with_user_info"])
        eq(result.get("gun_exp", []), [])
        row = b._BATTLE["spot_act_info"][1]
        eq((row["sangvis_team_id"], row["vehicle_with_user_id"], row["enemy_instance_id"]),
           (1, 0, 0) if won and kind == "sangvis" else (0, 901, 0) if won else (0, 0, 1))


def t_defense_modes(mid):
    with _enemy_contact_case() as (b, state):
        b._BATTLE["mission_id"] = mid
        out = act506("startEnemyTurn")
        eq(any(x["to_spot_id"] == 2 for x in out["enemy_move"]), True)


def t_defense_follow():
    with _enemy_contact_case() as (b, state):
        with (patch.object(b, "_map_spot_routes", return_value={1:{3}, 3:{6}, 6:{5}}),
              patch.object(b, "_enemy_team_ai", side_effect=lambda i: (101, {3:"1,3", 4:"3,6", 5:"6,5"}[i]))):
            out = act506("startEnemyTurn")
        eq([(m["from_spot_id"], m["to_spot_id"]) for m in out["enemy_move"]], [(6, 5), (3, 6), (1, 3)])


def t_gate_four():
    with board506(10411, 91043) as (b, rows, state):
        raw = b._map_spot_routes(10411)
        eq(b._guard_routes(10411, raw, set(raw))[91025], set())
        last = 91043
        for skill, site in enumerate((91043, 91039, 91053, 91048), 9362302):
            rows = {r["spot_id"]: r for r in b._BATTLE["spot_act_info"]}
            rows[last]["team_id"] = 0
            rows[site]["team_id"] = 1
            b._BATTLE["team_spots"]["1"] = last = site
            eq("__raw_text__" in control506(site, site, 9362301), True)
            reply = control506(site, site, skill)
            eq(marks506(reply, 91026), [1000001, 1020100, 1020101])
        reply = control506(last, last, 9362301)
        eq(marks506(reply, 91026), [1020100])
        eq(reply["building_info"]["91026"]["building_id"], 362305)
        eq(control506(last, last, 9362301), reply)
        b._BATTLE.clear()
        b._load_battle_state()
        eq(b._guard_routes(10411, raw, set(raw))[91025], {91026})


def t_gate_toggle():
    with board506(10233, 10999) as (b, rows, state):
        control506(10999, 10999, 1010104)
        raw = b._map_spot_routes(10233)
        for skill, ids in ((1020106, [1020100]), (1020107, [1000001, 1000004, 1000005, 1020100, 1020101])):
            result = control506(10999, 11005, skill)
            eq(marks506(result, 11005), ids)
            eq(11005 in b._guard_routes(10233, raw, set(raw))[11003], skill == 1020106)


def t_gate_break():
    with board506(11487, 68858) as (b, rows, state):
        rows[68858].update(team_id=0, vehicle_with_user_id=901)
        data = state.load()
        data["vehicle_with_user_info"] = {"8": dict(id="901", life="56", heavy_damage="105", ammo="4", mre="5")}
        state.save(data, "synthetic")
        raw = b._map_spot_routes(11487)
        eq(b._guard_routes(11487, raw, set(raw))[68860], set())
        req = dict(vehicle_with_user_id=901, vehicle_spot=68858, building_spot_id=68859)
        reply = act506("vehicleAttackBuilding", **req)
        eq(reply["building_defender"], 0)
        eq(marks506(reply, 68859), [])
        eq(b._guard_routes(11487, raw, set(raw))[68860], {68859})
        eq(68859 in b._guard_routes(11487, raw, set(raw))[68858], False)
        eq(act506("teamMove", person_type=3, person_id=901, from_spot_id=68858, to_spot_id=68859)["result"], False)


def t_guard_prefix(ai):
    with _enemy_contact_case() as (b, state):
        row = b._BATTLE["spot_act_info"][0]
        raw, wire = ("1,2|750000", "750000@1,2") if ai == 201 else ("2|780012", "780012@1,2")
        row.update(enemy_ai=ai, enemy_ai_para=raw)
        projected = b._guard_wire_rows([row])
        eq(projected[0]["enemy_ai_para"], wire)
        eq(b._guard_wire_rows(projected), projected)
        eq(row["enemy_ai_para"], raw)


def t_npc_transfer(mid):
    path = {11700: (9700301, 900016, 900015, 900028, 900024, 900025, 900019, 900005, 900001, 900002),
            11706: (9701901, 900049, 900048, 900061, 900057, 900058, 900052, 900038, 900034, 900035)}[mid]
    team, iid, *steps = path
    unit = dict(spot_id=iid, ally_team_id=team, ally_instance_id=iid, hp_percent=1.0)
    with board506(mid, iid, mission_ally_spots=[dict(unit)], ally_instances=[unit]) as (b, rows, state):
        rows[iid].update(team_id=0, ally_instance_ids=[iid])
        b._BATTLE["team_spots"] = {}
        for n, dest in enumerate(steps, 1):
            b._BATTLE["turn"] = n
            src = unit["spot_id"]
            reply = act506("startEnemyTurn")
            eq(unit["spot_id"], dest)
            if n in (2, 5):
                eq(reply.get("spot_teleport_result"), [dict(from_spot_id=src, to_spot_id=dest,
                                                           target_id=iid, target_type=5)])
                eq(reply["ally_move"], [])
            else:
                eq([r["to_spot_id"] for r in reply["ally_move"]], [dest])
            eq(act506("startEnemyTurn"), reply)


def t_defense_interrupted_pair():
    """一场的提交点不能据另一场是否待结来推断。"""
    from pathlib import Path

    for after in (False, True):
        with _enemy_contact_case() as (b, state):
            with (patch.object(b, "_map_spot_routes", return_value={1: {2}, 3: {4}, 6: {1}}),
                  patch.object(b, "_enemy_team_ai", side_effect=lambda i: (101, {3: "1,2", 4: "3,4", 5: "6,1"}[i]))):
                act506("startEnemyTurn")
            target = b._BATTLE_STATE_PATH if after else state.L1_FILE
            replace = Path.replace

            def fail(path, dest):
                if dest == target:
                    raise OSError("interrupted defense")
                return replace(path, dest)

            def finish(site):
                return act506("battleFinish", spot_id=site, current_time=123, if_enemy_die=True,
                              guns=[dict(id=700 + site // 2, life=40)])

            with patch.object(Path, "replace", fail):
                try:
                    finish(2)
                except OSError as exc:
                    eq(str(exc), "interrupted defense")
                else:
                    raise AssertionError("不应正常返回")
            b._BATTLE.clear()
            b._load_battle_state()
            eq(sorted(b._pending_contacts()), ["4:3"] if after else ["2:1", "4:3"])
            with ThreadPoolExecutor(max_workers=4) as pool:
                a, c, d, e = pool.map(finish, (2, 4, 2, 4))
            eq((a, c), (d, e))
            eq(("battle_rank" in a, "battle_rank" in c), (True, True))
            eq(len(state.load()["battle_exp_log"]), 2)
            eq([g["ammo"] for g in state.load()["gun_with_user_info"]], ["4", "4"])
            eq(len(b._BATTLE["enemy_receipts"]), 2)


def t_defense_exit():
    with _enemy_contact_case() as (b, state):
        act506("startEnemyTurn")
        before = state.load()
        for row in ([], [dict(id=True, life=1)], [dict(id=701, life=-1)], [dict(id=701, life=2**31)],
                    [dict(id=701, life=1)] * 2, [dict(id=701.0, life=5)]):
            bad = act506("battleFinish", spot_id=2, if_enemy_die=True, guns=row, current_time=123)
            eq("__raw_text__" in bad, True)
        eq("__raw_text__" in act506("abortMission", turn=99), True)
        eq(len(b._pending_contacts()), 1)
        eq(state.load(), before)
        eq("mission_lose_result" in act506("abortMission"), True)
        eq((b._BATTLE.get("mission_id"), b._pending_contacts()), (0, {}))
        eq(state.load().get("battle_exp_log") or {}, {})
        after = state.load()
        late = act506("battleFinish", spot_id=2, if_enemy_die=True, current_time=123,
                      guns=[dict(id=701, life=30)])
        eq("__raw_text__" in late, True)
        eq(state.load(), after)


def t_defense_awards():
    for mid in (1101, 1201, 1501, 1301, 10056):
        with _enemy_contact_case() as (b, state):
            b._BATTLE.update(mission_id=mid, gf_route=dict(epoch=0, kills={}))
            if mid == 10056:
                b._BATTLE["spot_act_info"][0].update(enemy_team_id=1615, enemy_ai=102, enemy_ai_para="1")
            act506("startEnemyTurn")
            if mid == 1301:
                eq(b._pending_contacts(), {})
                continue
            req = dict(spot_id=2, if_enemy_die=True, current_time=123, guns=[dict(id=701, life=40)])
            with patch.object(state, "save", wraps=state.save) as save:
                result = act506("battleFinish", **req)
                eq("battle_rank" in result, True)
                eq(save.call_count, 1)
            committed = state.load()
            b._BATTLE.clear()
            b._load_battle_state()
            eq(act506("battleFinish", **req), result)
            eq(state.load(), committed)
            if mid == 10056:
                eq(b._BATTLE["gf_route"]["kills"], {"1": "1"})
            else:
                # 敌方接战尚未整关判胜。单场 507 可以入账，模拟通关奖励和进度不能先发。
                eq("mission_win_result" in result, False)
                eq(handlers._item_num(committed, {1101: 511, 1201: 9, 1501: 45}[mid]), 0)
                eq(_sim_books(committed)[0], 0)
                eq(committed.get("quest_progress", {}).get("daily", {}).get("coin_mission", 0), 0)


def t_gate_sources():
    from handlers_impl import battle_field as field

    for mid, site, blocked in ((10952, 60001, True), (10351, 13264, False), (10225, 11213, True),
                               (10325, 80243, True), (10503, 91780, False), (10818, 74309, True)):
        with board506(mid, site) as (b, rows, state):
            eq(site in field.closed_spots(mid, 4), blocked)
            field.current(mid)["buildings"][str(site)]["defender"] = 0
            eq(site in field.closed_spots(mid, 4), blocked and mid != 10818)
    with board506(11480, 68141):
        eq([68141 in field.closed_spots(11480, k) for k in (1, 4, 10)], [True, True, False])


def t_gate_repath():
    with board506(10233, 10999) as (b, rows, state):
        control506(10999, 10999, 1010104)
        rows[11003].update(enemy_instance_id=3, enemy_team_id=3)
        raw = {11003: {11005}, 11005: {11006}, 11006: set()}
        hq = [(11006, 1, 1, "", 0, 0)]
        with (patch.object(b, "_map_spot_routes", return_value=raw), patch.object(b, "_map_spots", return_value=hq),
              patch.object(b, "_mission_enemy_defaults", return_value=(3, {3})),
              patch.object(b, "_enemy_team_ai", return_value=(0, ""))):
            for _ in range(2):
                eq(b._enemy_move_turn(10233, persist=False), [])
                control506(10999, 11005, 1020106)
                eq(b._enemy_hq_steps(10233, b._guard_routes(10233, raw, set(raw)))[11003], 2)
                eq(marks506(control506(10999, 11005, 1020107), 11005),
                   [1000001, 1000004, 1000005, 1020100, 1020101])
            control506(10999, 11005, 1020106)
            eq([m["to_spot_id"] for m in b._enemy_move_turn(10233, persist=False)], [11005])


def t_gate_artillery():
    unit = dict(spot_id=68856, ally_team_id=6000034, ally_instance_id=68856, hp_percent=1.0)
    with board506(11487, 68858, ally_instances=[unit]) as (b, rows, state):
        rows[68856]["ally_instance_ids"] = [68856]
        req = dict(vehicle_with_user_id=0, vehicle_spot=68856, building_spot_id=68859)
        first = act506("vehicleAttackBuilding", **req)
        eq(first["building_defender"], 40)
        eq(first["vehicle_resource"], dict(ammo=38, mre=39))
        eq(act506("vehicleAttackBuilding", **req), first)
        eq(marks506(first, 68859), [6005007])
        b._BATTLE.clear()
        b._load_battle_state()
        b._BATTLE["turn"] = 2
        last = act506("vehicleAttackBuilding", **req)
        eq(last["vehicle_resource"], dict(ammo=36, mre=38))
        eq(last["building_defender"], 0)
        eq(marks506(last, 68859), [])
    for kind in ("squad", "sangvis"):
        with board506(11487, 68858) as (b, rows, state):
            player = state.load()
            item = dict(id="901", ammo="4", mre="4", squad_id="1", sangvis_id="1001", pow="110")
            player[kind + "_with_user_info"] = [item]
            if kind == "squad":
                rows[68858].update(team_id=0, squad_instance_ids=[901])
            else:
                rows[68858].update(team_id=0, sangvis_team_id=2)
                player["sangvis_team_with_user_info"] = [dict(team_id=2, info={"1": dict(sangvis_with_user_id=901)})]
            state.save(player, "synthetic")
            req = {kind + "_with_user_id": 901, kind + "_spot": 68858, "building_spot_id": 68859}
            attack = kind + "AttackBuilding"
            eq("__raw_text__" in act506(attack, **dict(req, **{kind + "_spot": 68860})), True)
            result = act506(attack, **req)
            eq(result["building_defender"], 0)
            eq(act506(attack, **req), result)
            eq(state.load()[kind + "_with_user_info"][0]["ammo"], "2")


def t_gate_death():
    with board506(580001, 78125) as (b, rows, state):
        req = dict(building_missionskills_on_death_k={"78122": [0]})
        eq("__raw_text__" in act506("buildingSkillPerformOnDeath", **req), True)
        row = next(r for r in b._BATTLE["spot_act_info"] if r["spot_id"] == 78125)
        row.update(enemy_instance_id=78125, enemy_team_id=78001)
        act506("battleFinish", spot_id=78125, if_enemy_die=True, current_time=123, guns=[dict(id=701, life=30)])
        eq("__raw_text__" in act506("buildingSkillPerformOnDeath",
                                    building_missionskills_on_death_k={"78122": [1]}), True)
        result = act506("buildingSkillPerformOnDeath", **req)
        eq([r["buff_id"] for r in result["fairy_skill_on_team"]["1"].values()], [78001])
        eq(act506("buildingSkillPerformOnDeath", **req), result)
    ally = dict(ally_instance_id=68350, ally_team_id=6580118, spot_id=68350, hp_percent=1)
    with board506(11385, 68337, ally_instances=[ally]) as (b, rows, state):
        req = dict(building_missionskills_on_death_k={"68337": [8]})
        eq("__raw_text__" in act506("buildingSkillPerformOnDeath", **req), True)
        b._BATTLE["ally_instances"][0]["hp_percent"] = 0
        result = act506("buildingSkillPerformOnDeath", **req)
        eq(6580107 in marks506(result, 68337), True)


def t_guard_hide():
    from handlers_impl import battle_field as field
    for ai in (201, 202):
        with board506(11886, 87403) as (b, rows, state):
            rows[87391].update(enemy_instance_id=87391, enemy_team_id=3)
            rule = "87391,87403|750000" if ai == 201 else "1|750000"
            control506(87403, 87403, 750000)
            with patch.object(b, "_enemy_team_ai", return_value=(ai, rule)):
                eq(b._enemy_move_turn(11886, persist=False), [])
                rows[87403]["team_id"] = 2
                eq(field.hidden_spots(rows, "750000"), set())
                rows[87403]["team_id"] = 1
                eq(field.hidden_spots(rows, "780012"), set())
                b._BATTLE["turn"] = 3
                eq([r["to_spot_id"] for r in b._enemy_move_turn(11886, persist=False)], [87403])


def t_transfer_player():
    from handlers_impl import battle_field as field
    with board506(11700, 900015) as (b, rows, state):
        # 同一入口的 c22 只给阵营 2，控制台则通往另一个点。
        eq("__raw_text__" in control506(900015, 900015, 9700301, 900028), True)
        data = field.current(11700)
        data["marks"]["900020"]["999"] = dict(special_spot_config_id=381902, start_turn=1,
                                             battle_count=0, move_count=0)
        eq(900020 in field.closed_spots(11700, 1), False)
        eq("__raw_text__" in control506(900015, 900015, 9700301, 900020), True)
        del field.current(11700)["marks"]["900020"]["999"]
        result = control506(900015, 900015, 9700301, 900020)
        eq(result["spot_teleport_result"], [dict(from_spot_id=900015, to_spot_id=900020,
                                                 target_type=1, target_id=1)])
        eq(b._BATTLE["team_spots"]["1"], 900020)
        eq(control506(900015, 900015, 9700301, 900020), result)
    with board506(11370, 95624) as (b, rows, state):
        # 主技能本身不是传送，附属技能 95838008 才有 c19=2。
        transfer = control506(95624, 95624, 95838004)["spot_teleport_result"]
        eq([m["to_spot_id"] for m in transfer], [95614])
    with board506(10825, 64339) as (b, rows, state):
        result = act506("teamMove", person_type=1, person_id=1, from_spot_id=64339, to_spot_id=64340)
        eq(result["spot_teleport_result"], [dict(from_spot_id=64340, to_spot_id=64366,
                                                 target_type=1, target_id=1)])
        eq(b._BATTLE["team_spots"]["1"], 64366)
        eq(field._auto(field.current(10825), 64366, 1), set())


def t_defense_followup():
    with _enemy_contact_case() as (b, state):
        act506("startEnemyTurn")
        req = dict(spot_id=2, if_enemy_die=True, current_time=123, guns=[dict(id=701, life=41)])
        act506("battleFinish", **req)
        eq([e["enemy_instance_id"] for e in act506("startEnemyTurn")["night_enemy"]], [3, 6])
        eq(b._pending_contacts(), {})
        step = act506("enemyTurnMove")
        eq([(m["enemy_instance_id"], m["from_spot_id"], m["to_spot_id"]) for m in step["enemy_move"]],
           [(3, 3, 2)])
        eq(step["target_moved_step"], {"1": {"4": {"1": 1, "3": 1, "6": 1}}})
        eq(list(b._pending_contacts()), ["2:3"])
        b._BATTLE.clear()
        b._load_battle_state()
        eq(act506("enemyTurnMove"), step)
        eq("__raw_text__" in act506("battleFinish", **req), True)
        eq("battle_rank" in act506("battleFinish", **dict(req, current_time=124)), True)
        eq(act506("enemyTurnMove")["enemy_move"], [])
        eq(len(state.load()["battle_exp_log"]), 2)
        eq(state.load()["gun_with_user_info"][0]["ammo"], "3")
        eq("change_belong" in act506("endEnemyTurn"), True)


@contextmanager
def _hp_board(mid=10, sid=147, npc=0):
    """合成局只保留一个交战点、援军和远程发起点，角色、编组和 NPC 查真实静态表。"""
    import event_control
    from handlers_impl import battle_settle as bs

    with (_enemy_contact_case() as (b, state),
          patch.object(event_control, "open_campaigns", return_value={"c_-56", "c_-31", "c_-38"}),
          patch.object(bs, "_rotate_battle_evidence_logs"),
          patch.object(bs, "MISSION_REWARD_LEDGER_FILE", str(state.L1_FILE.parent / "reward.json"))):
        board = b._BATTLE
        allies, instances = b._build_ally_state([dict(spot_id=sid, ally_team_id=npc)] if npc else [])
        row = _enemy_test_row(sid, 2, 0 if npc else 27, 0 if npc else sid, team_id=1,
                              boss_hp=0 if npc else 500, hp_percent=0.7, enemy_hp_percent=0.7,
                              ally_instance_ids=[sid] if npc else [])
        rows = [row, _enemy_test_row(4, 1, team_id=2), _enemy_test_row(5, 1, vehicle_with_user_id=901)]
        board.update(mission_id=mid, turn_ended=0, spot_act_info=rows, team_spots={"1": sid, "2": 4},
                     guard_home={}, ally_instances=instances, mission_ally_spots=allies,
                     vehicle_spots=[dict(spot_id=5, vehicle_with_user_id=901)],
                     belong={sid: 2, 4: 1, 5: 1})
        data = state.load()
        data["vehicle_with_user_info"] = {"8": dict(id="901", life="56", ammo="5", mre="9")}
        state.save(data, "synthetic")
        b._save_battle_state()
        yield b, row, state


def _hp_snapshot(b, state):
    from copy import deepcopy
    return deepcopy(b._BATTLE), state.L1_FILE.read_bytes(), b._BATTLE_STATE_PATH.read_bytes()


def t_hp_tables():
    """缺表、损坏、同时间同长度换包均不得套用旧索引或在拒单前扣票。"""
    import struct
    import zipfile
    from handlers_impl import common, event_routes, battle_settle as bs

    with _hp_board() as (b, row, state):
        eq(b._initial_boss_hp(6003410), 0)
        eq(b._initial_boss_hp(0), 0)
        eq(b._initial_boss_hp(27), 500)
        eq(b._ally_team_cfg(750001)["enemy_team_id"], 0)
        with zipfile.ZipFile(common.STC_PACKAGE_FILE) as source:
            tables = {int(os.path.basename(n)[:-4]): source.read(n) for n in source.namelist()
                      if os.path.basename(n) in ("5003.stc", "5025.stc")}
        path = state.L1_FILE.parent / "tables.zip"

        def write(entries):
            with zipfile.ZipFile(path, "w") as z:
                for key, blob in entries.items():
                    z.writestr("%s.stc" % key, blob)
            os.utime(path, (123456, 123456))

        before = _hp_snapshot(b, state)
        with (patch.object(common, "STC_PACKAGE_FILE", path), patch.object(bs.daily_data, "enabled", return_value=True),
              patch.object(bs.daily_data, "start_battle", return_value={"ok": False}) as charge):
            def reject(table):
                response = act506("startMission", mission_id=10, spots=[dict(spot_id=147, team_id=1)],
                                  daily_param={"spot_id": 2})
                reason = response.get("__raw_text__", "")
                eq(reason.startswith("error:202|") and table in reason and str(path) not in reason, True, table)
                charge.assert_not_called()
                eq(_hp_snapshot(b, state), before)

            reject("5003")
            path.write_bytes(b"invalid")
            reject("5025")
            for key, raw in tables.items():
                write({k: v for k, v in tables.items() if k != key})
                reject(str(key))
                for blob in (raw[:-1], b"\x00\x00" + raw[2:], raw[:6] + struct.pack("<I", 2) + raw[10:],
                             raw[:11] + b"\x09" + raw[12:]):
                    write({**tables, key: blob})
                    reject(str(key))
            b._BATTLE.update(mission_id=10087, gf_route={"line": 1}, turn=5)
            unchanged = _hp_snapshot(b, state)
            with patch.object(event_routes, "stale", return_value=False):
                eq("5025" in act506("startTurn").get("__raw_text__", ""), True)
            eq(_hp_snapshot(b, state), unchanged)
            write(tables)
            eq(b._initial_boss_hp(27), 500)
            changed = bytearray(tables[5003])
            offset = struct.unpack_from("<I", changed, 25)[0]
            position = next(i for i in range(offset, len(changed), 40)
                            if struct.unpack_from("<iii", changed, i) == (122, 27, 90002))
            struct.pack_into("<i", changed, position + 8, 90003)
            write({**tables, 5003: changed})
            eq(b._initial_boss_hp(27), 2400)
            with path.open("r+b") as f:
                f.seek(100)
                old = f.read(1)
                f.seek(100)
                f.write(bytes([old[0] ^ 1]))
            os.utime(path, (123456, 123456))
            row.update(enemy_team_id=0, enemy_instance_id=0, team_id=0)
            previous = dict(row)
            try:
                event_routes._place([row], {147: 1716})
            except ValueError:
                pass
            else:
                raise AssertionError("缺表仍刷敌")
            eq(row, previous)


def t_hp_projection():
    """0.0、旧行别名和弱化首发覆盖昼夜、移动与地雷伤害。"""
    from handlers_impl import event_routes, minigame_t2 as t2
    with _hp_board() as (b, row, state):
        row.update(enemy_hp_percent=0.0, hp_percent=0.0)
        eq(b._enemy_row_hp_percent(row), 0.0)
        eq(b._enemy_row_hp_percent(dict(enemy_hp_percent=None, hp_percent=0.0)), 0.0)
        eq(b._enemy_row_hp_percent({}), 1.0)
        b._fairy_hit_enemy([147], 0.7)
        for item in (row, b._enemy_spot_rows(10)[0], b._night_enemy_rows(10)[0], b._enemy_instance_map(10)["147"]):
            eq((item["boss_hp"], item["enemy_hp_percent"], item["hp_percent"]), (500, 0.0, 0.0))
        with (patch.dict(b._BATTLE, dict(mission_id=0, spot_act_info=[])),
              patch.object(b, "_map_spots", return_value=[(147, 2, 2, "", 27, 0)]),
              patch.dict(os.environ, GF_WEAK_ENEMY="1")):
            for item in (b._spot_act_rows(10)[0], b._enemy_spot_rows(10)[0],
                         b._night_enemy_rows(10)[0], b._enemy_instance_rows(10)[0]):
                eq((item["boss_hp"], item["enemy_hp_percent"], item["hp_percent"]), (10, 0.02, 0.02))
        extra = _enemy_test_row(6157)
        event_routes._place([extra], {6157: 1716})
        eq((extra["boss_hp"], extra["enemy_hp_percent"], extra["hp_percent"]), (220000, 1.0, 1.0))
        extra.update(boss_hp=12, enemy_hp_percent=0.0, hp_percent=0.0)
        event_routes._place([extra], {6157: 1716})
        eq(extra["boss_hp"], 12)
        merged = b._merge_spot_rows([dict(row), _enemy_test_row(147, hp_percent=1.0)])
        eq((merged[0]["boss_hp"], merged[0]["enemy_hp_percent"], merged[0]["hp_percent"]), (500, 0.0, 0.0))
        eq(len(b._merge_spot_rows([dict(row), dict(row, enemy_instance_id=99)])), 2)
        row.update(enemy_team_id=0, enemy_instance_id=0)
        t2._spawn_enemy(147, 6431101)
        eq((row["boss_hp"], row["enemy_hp_percent"], row["hp_percent"]), (70, 1.0, 1.0))
        row.update(boss_hp=10, enemy_hp_percent=0.0, hp_percent=0.0)
        t2._spawn_enemy(147, 6431101)
        eq((row["boss_hp"], row["enemy_hp_percent"]), (10, 0.0))
        t2._spawn_ally(147, 750001)
        t2._spawn_ally(147, 750001)
        eq(len(b._BATTLE["ally_instances"]), 1)
        eq(b._ally_instance_rows()["147"]["ally_boss_hp"], 0)
        for a in b._BATTLE["ally_instances"]:
            a.update(hp_percent=0.0, ally_enemy_hp_percent=0.0)
        ally = b._ally_instance_rows()["147"]
        eq((ally["hp_percent"], ally["ally_enemy_hp_percent"]), (0.0, 0.0))
    with _enemy_contact_case() as (b, state):
        b._BATTLE["spot_act_info"][0].update(enemy_hp_percent=0.0, hp_percent=0.0, boss_hp=132)
        active = act506("startEnemyTurn")["spot_act_info"][1]
        eq((active["boss_hp"], active["enemy_hp_percent"], active["hp_percent"]), (132, 0.0, 0.0))


def t_hp_melee():
    """三条近战只撤己方、保 P。没有唯一实例或标量不合法时零变更。"""
    for action, kind in (("battleFinish", "team_id"), ("sangvisBattleFinish", "sangvis_team_id"),
                         ("vehicleBattleFinish", "vehicle_with_user_id")):
        with _hp_board() as (b, row, state):
            row.update(team_id=1, sangvis_team_id=7, vehicle_with_user_id=8, squad_instance_ids=[71])
            first = dict(spot_id=147, if_enemy_die=False, boss_hp=132)
            out = act506(action, **first)
            eq("battle_rank" in out, True)
            eq((row[kind], row["boss_hp"], row["enemy_hp_percent"], row["hp_percent"]), (0, 132, 0.7, 0.7))
            for k, v in (("team_id", 1), ("sangvis_team_id", 7), ("vehicle_with_user_id", 8)):
                if kind != k:
                    eq(row[k], v)
            eq(row["squad_instance_ids"], [71])
            eq(act506(action, **first), out)
            eq("__raw_text__" in act506(action, **dict(first, boss_hp=130)), True)
    with _hp_board() as (b, row, state):
        req = dict(spot_id=147, if_enemy_die=False, boss_hp=132)
        row["enemy_instance_id"] = 2**53 + 1
        other = dict(row, enemy_instance_id=2**53, team_id=0)
        b._BATTLE["spot_act_info"].append(other)
        before = _hp_snapshot(b, state)
        eq("__raw_text__" in act506("battleFinish", **req), True)
        eq(_hp_snapshot(b, state), before)
        result = act506("battleFinish", enemy_instance_id=2**53 + 1, **req)
        eq("battle_rank" in result, True)
        eq((row["boss_hp"], other["boss_hp"]), (132, 500))
    for extra in ({}, dict(boss_hp=0), dict(boss_hp=501)):
        with _hp_board() as (b, row, state):
            row["boss_hp"] = 132
            eq("battle_rank" in act506("battleFinish", spot_id=147, if_enemy_die=0, **extra), True)
            eq((row["boss_hp"], row["enemy_hp_percent"]), (132, 0.7))


def t_hp_invalid():
    with _hp_board() as (b, row, state):
        req = dict(spot_id=147, if_enemy_die=False, boss_hp=132)
        before = _hp_snapshot(b, state)
        for key, bad in (("if_enemy_die", ["0", "1", None, 2, -1, 0.0]),
                         ("boss_hp", [True, -1, 2**31, 1.5]), ("spot_id", [True, 147.0, -1, 2**31]),
                         ("enemy_instance_id", [True, -1, 147.0, 2**63, 148]),
                         ("enemy_hp_percent", [False, -0.01, 1.01, float("nan"), float("inf"), "0.5"]),
                         ("mvp", [True, -1, 2**63]), ("guns", [[dict(id=701.0, life=2)], [dict(id=701, life=-2)]])):
            for value in bad:
                eq("__raw_text__" in act506("battleFinish", **{**req, key: value}), True, key)
                eq(_hp_snapshot(b, state), before)
        row.update(boss_hp=0, enemy_team_id=6003410)
        eq("battle_rank" in act506("battleFinish", **dict(req, boss_hp=0)), True)
        eq((row["boss_hp"], row["enemy_hp_percent"]), (0, 0.7))


def t_hp_npc():
    """敌对和第三方优先看实例阵营。残血、死亡与同点普通敌分别记账。"""
    for side, typ in ((2, 5), (0, 6)):
        with _hp_board(10488, 61267, 6380200) as (b, row, state):
            for a in b._BATTLE["ally_instances"] + b._BATTLE["mission_ally_spots"]:
                a.update(current_type=side, ally_enemy_hp_percent=0.0)
            row.update(enemy_team_id=27, enemy_instance_id=61267, boss_hp=500)
            first = act506("startEnemyTurn")
            npc = first["ally_instance_info"]["61267"]
            eq((npc["ally_type"], npc["ally_boss_hp"], npc["ally_enemy"]), (side, 100000, 6380206))
            req = dict(spot_id=61267, if_enemy_die=False, boss_hp=10000)
            before = _hp_snapshot(b, state)
            eq("__raw_text__" in act506("battleFinish", **req), True)
            eq(_hp_snapshot(b, state), before)
            req.update(target_type=typ, target_id=61267)
            out = act506("battleFinish", **req)
            eq((row["team_id"], row["ally_instance_ids"], row["boss_hp"]), (0, [61267], 500))
            for instance in b._BATTLE["ally_instances"] + b._BATTLE["mission_ally_spots"]:
                eq((instance["ally_boss_hp"], instance["ally_enemy_hp_percent"], instance["hp_percent"]),
                   (10000, 0.0, 1.0))
            b._BATTLE.clear()
            b._load_battle_state()
            eq(act506("battleFinish", **req), out)
            replay = act506("startEnemyTurn")
            eq(replay["ally_instance_info"], out["ally_instance_info"])
            eq(replay["ally_instance_info"]["61267"]["ally_boss_hp"], 10000)
            eq(replay["enemy_instance_info"]["61267"]["boss_hp"], 500)
    with _hp_board(10488, 61267, 6380200) as (b, row, state):
        out = act506("battleFinish", spot_id=61267, if_enemy_die=0, boss_hp=10000)
        eq(out["ally_instance_info"]["61267"]["ally_boss_hp"], 10000)
        eq(row in b._battle_spot_act(), True)
    with _hp_board(10488, 61267, 6380200) as (b, row, state):
        b._BATTLE["ally_instances"][0]["current_type"] = 1
        before = _hp_snapshot(b, state)
        eq("__raw_text__" in act506("battleFinish", spot_id=61267, if_enemy_die=True), True)
        eq(_hp_snapshot(b, state), before)


def t_hp_t2():
    from handlers_impl import minigame_t2 as t2
    with _hp_board(11236, 67832, 6560008) as (b, row, state):
        b._BATTLE["mini"] = {}
        with patch.object(b, "_map_spot_extra", return_value=dict(ally_team_id=6560008)):
            out = act506("battleFinish", spot_id=67832, boss_hp=870, if_enemy_die=False)
            eq(out["ally_instance_info"]["67832"]["ally_boss_hp"], 870)
            eq(row["ally_instance_ids"], [67832])
            row["team_id"] = 2
            b._BATTLE["team_spots"] = {"2": 67832}
            win = act506("battleFinish", spot_id=67832, if_enemy_die=1, boss_hp=0)
            eq(win["ally_instance_info"], {})
            eq(row["ally_instance_ids"], [])
            eq(b._BATTLE["mini"]["challenge"], 6560401)
    with _hp_board(10247, 11470, 2261) as (b, row, state):
        b._BATTLE["mini"] = {}
        b._BATTLE["spot_act_info"].extend([_enemy_test_row(11468), _enemy_test_row(11467)])
        t2._spawn_ally(11467, 2260)
        b._BATTLE["ally_instances"][0].update(ally_boss_hp=132, ally_enemy_hp_percent=0.0)
        t2.switch_side(10247)
        t2.switch_side(10247)
        enemy = b._enemy_instance_map(10247)["11468"]
        eq((enemy["enemy_team_id"], enemy["boss_hp"], enemy["enemy_hp_percent"]), (315501, 132, 0.0))
        eq(row["ally_instance_ids"], [])
        eq(b._ally_instance_rows()["11467"]["ally_type"], 1)


def t_hp_card():
    """卡牌可击破 NPC。和普通敌一样，已消费战果修改 B 或目标必须冲突。"""
    for npc in (True, False):
        with _rogue_battle_case(11659) as (b, state, common, req):
            if npc:
                sid = 601522
                allies, units = b._build_ally_state([dict(spot_id=sid, ally_team_id=690101)])
                b._BATTLE.update(ally_instances=units, mission_ally_spots=allies, team_spots={"1": sid})
                for r in b._battle_spot_act():
                    r["team_id"] = 0
                b._battle_spot_act().append(_enemy_test_row(sid, 2, team_id=1, ally_instance_ids=[sid]))
                req.update(spot_id=sid, target_type=5, target_id=sid)
                eq(b._ally_instance_rows()[str(sid)]["ally_boss_hp"], 8000)
            req.update(boss_hp=0)
            out = act506("battleFinish", **req)
            eq("battle_rank" in out, True)
            eq(act506("battleFinish", **req), out)
            before = _hp_snapshot(b, state)
            for extra in (dict(boss_hp=1), dict(target_type=6), dict(target_id=123)):
                eq("__raw_text__" in act506("battleFinish", **dict(req, **extra)), True)
            eq(_hp_snapshot(b, state), before)
            if npc:
                eq(out["ally_instance_info"], {})
                eq(len(out["enemy_instance_info"]), 2)


def t_hp_withdraw():
    """四路真实注册入口只收到 spot_id 也应精准撤退；多小队须明确实例。"""
    with _hp_board(10488, 61267, 6380200) as (b, row, state):
        row.update(sangvis_team_id=8, vehicle_with_user_id=9, squad_instance_ids=[11, 12],
                   enemy_team_id=27, enemy_instance_id=61267, boss_hp=132)
        b._BATTLE.update(squad_spots=[dict(id=i, spot_id=61267) for i in (11, 12)],
                         sangvis_spots=[dict(team_id=8, spot_id=61267)],
                         vehicle_spots=[dict(vehicle_with_user_id=9, spot_id=61267)])
        for a in b._BATTLE["ally_instances"] + b._BATTLE["mission_ally_spots"]:
            a.update(ally_boss_hp=10000, ally_enemy_hp_percent=0.0)
        before = _hp_snapshot(b, state)
        for action, bad in (("withdrawSquad", {}), ("withdrawTeam", {"team_id": 2}),
                            ("withdrawVehicle", {"person_id": True})):
            eq("__raw_text__" in act506(action, spot_id=61267, **bad), True)
            eq(_hp_snapshot(b, state), before)
        for action, extra, new in (("withdrawSquad", {"squad_instance_id": 11}, (1, 8, 9, [12])),
                                   ("withdrawSquad", {}, (1, 8, 9, [])),
                                   ("withdrawSangvisTeam", {}, (1, 0, 9, [])),
                                   ("withdrawVehicle", {}, (1, 0, 0, [])),
                                   ("withdrawTeam", {}, (0, 0, 0, []))):
            result = act506(action, spot_id=61267, **extra)
            eq((row["team_id"], row["sangvis_team_id"], row["vehicle_with_user_id"], row["squad_instance_ids"]), new)
            eq((row["boss_hp"], row["enemy_hp_percent"], row["ally_instance_ids"]), (132, 0.7, [61267]))
            eq(row in b._battle_spot_act(), True)
            eq(result["ally_instance_info"]["61267"]["ally_boss_hp"], 10000)
        for key in ("squad_spots", "vehicle_spots", "sangvis_spots"):
            eq(b._BATTLE[key], [])
        eq(b._BATTLE["team_spots"], {"2": 4})
        eq(b._BATTLE["withdrawn_team_ids"], [1])


def t_hp_range():
    """载具远程只能结算本次部署和对应实例，两种 NPC 及纯首领 P=0 均存活。"""
    from handlers_impl import battle_settle as bs
    for typ in (4, 5, 6):
        mid, sid, npc = (10, 147, 0) if typ == 4 else (10488, 61267, 6380200)
        with _hp_board(mid, sid, npc) as (b, row, state), patch.object(bs, "_mission_special_type", return_value=1):
            iid = 2**53 + typ
            if npc:
                row["ally_instance_ids"] = [iid]
                for a in b._BATTLE["ally_instances"] + b._BATTLE["mission_ally_spots"]:
                    a.update(ally_instance_id=iid, current_type=2 if typ == 5 else 0)
            else:
                row["enemy_instance_id"] = iid
            row["team_id"] = 0
            act506("startEnemyTurn")
            aim = dict(target_type=typ, target_id=iid)
            start = dict(from_spot_id=5, to_spot_id=sid)
            p = 0.0 if npc else 0.25
            hp = 10000 if npc else 132
            result = dict(spot_id=sid, **aim, boss_hp=hp, enemy_hp_percent=p)
            finish = dict(against_info=result, myforce_info={"if_withdraw": True})
            before = _hp_snapshot(b, state)
            eq("__raw_text__" in act506("vehicleRangeAtkFinish", **finish), True)
            for bad in (dict(seed=6), dict(vehicle_with_user_id=9), dict(from_spot_id=4),
                        dict(to_spot_id=4), dict(target_id=iid+1), dict(target_type=1), dict(enemy_team_id=5)):
                eq("__raw_text__" in act506("vehicleRangeAtk", **dict(start, **bad)), True)
            eq(_hp_snapshot(b, state), before)
            with patch.object(b, "_defense_members", return_value={}):
                eq("__raw_text__" in act506("vehicleRangeAtk", **start), True)
            eq(_hp_snapshot(b, state), before)
            first = act506("vehicleRangeAtk", **start)
            eq(first["seed"], 7)
            eq(act506("vehicleRangeAtk", **start), first)
            b._BATTLE.clear()
            b._load_battle_state()
            pending = _hp_snapshot(b, state)
            for bad in (dict(target_id=iid+1), dict(target_id=float(iid)), dict(target_type=4 if npc else 5),
                        dict(spot_id=4), dict(enemy_team_id=1), dict(boss_hp=True), dict(boss_hp=-1),
                        dict(boss_hp=2**31), dict(enemy_hp_percent=1.1), dict(enemy_hp_percent=float("nan"))):
                eq("__raw_text__" in act506("vehicleRangeAtkFinish", against_info=dict(result, **bad)), True)
            field = "ally_enemy" if npc else "enemy_team_id"
            target = b._BATTLE["ally_instances"][0] if npc else b._battle_spot_act()[0]
            with patch.dict(target, {field: 26}):
                eq("__raw_text__" in act506("vehicleRangeAtkFinish", **finish), True)
            eq("__raw_text__" in act506("startTurn"), True)
            eq(_hp_snapshot(b, state), pending)
            with ThreadPoolExecutor(2) as pool:
                left, right = pool.map(lambda _: act506("vehicleRangeAtkFinish", **finish), range(2))
            eq(left, right)
            eq({"spot_act_info", "enemy_instance_info", "ally_instance_info", "seed", "ap",
                "type5_score", "night_enemy", "night_spots"} <= left.keys(), True)
            eq(left["seed"], 7)
            b._BATTLE.clear()
            b._load_battle_state()
            eq(act506("vehicleRangeAtkFinish", **finish), left)
            after = _hp_snapshot(b, state)
            for bad in (dict(boss_hp=hp-1), dict(enemy_hp_percent=0.4)):
                eq("__raw_text__" in act506("vehicleRangeAtkFinish", against_info=dict(result, **bad)), True)
            eq(_hp_snapshot(b, state), after)
            eq(state.L1_FILE.read_bytes(), before[1])
            eq(b._BATTLE.get("enemy_kills", 0), 0)
            for out in (left, act506("startEnemyTurn")):
                if npc:
                    unit = out["ally_instance_info"][str(iid)]
                    eq((unit["ally_boss_hp"], unit["ally_enemy_hp_percent"], unit["hp_percent"]), (hp, 0.0, 1.0))
                else:
                    for item in (out["enemy_instance_info"][str(iid)], out["night_enemy"][0], out["spot_act_info"][0]):
                        eq((item["boss_hp"], item["enemy_hp_percent"], item["hp_percent"]), (hp, p, p))


def t_hp_night():
    """在 1-6 实际编组上强制夜战分支。使用本轮缓存、磁盘恢复和第二队再战。"""
    from handlers_impl import battle_settle as bs
    with (_hp_board() as (b, row, state), patch.object(bs, "_mission_special_type", return_value=1),
          patch.object(b, "_map_spots", return_value=[(147, 2, 2, "", 27, 0), (4, 1, 1, "", 0, 0)]),
          patch.object(bs, "_map_spots", b._map_spots)):
        start = act506("startMission", mission_id=10, spots=[dict(spot_id=4, team_id=2)])
        eq(start["night_enemy"][0]["boss_hp"], 500)
        row = next(r for r in b._battle_spot_act() if r["spot_id"] == 147)
        row.update(team_id=1, enemy_hp_percent=0.7, hp_percent=0.7)
        b._BATTLE["team_spots"]["1"] = 147

        def verify(out, hp):
            pos = next(r for r in out["spot_act_info"] if r["spot_id"] == 147)
            for item in (pos, out["enemy_instance_info"]["147"], out["night_enemy"][0]):
                eq((item["boss_hp"], item["enemy_hp_percent"], item["hp_percent"]), (hp, 0.7, 0.7))

        verify(act506("startEnemyTurn"), 500)
        lost = dict(spot_id=147, if_enemy_die=False, boss_hp=132, current_time=123,
                    guns=[dict(id=701, life=31)])
        with ThreadPoolExecutor(3) as pool:
            a, c, d = pool.map(lambda _: act506("battleFinish", **lost), range(3))
        eq((a, c), (c, d))
        verify(a, 132)
        verify(act506("startEnemyTurn"), 132)
        b._BATTLE.clear()
        b._load_battle_state()
        verify(act506("startEnemyTurn"), 132)
        eq(act506("battleFinish", **lost), a)
        eq(state.load()["gun_with_user_info"][0]["ammo"], "4")
        for r in b._battle_spot_act():
            r["team_id"] = 2 if r["spot_id"] == 147 else 0
        b._BATTLE["team_spots"] = {"2": 147}
        win = act506("battleFinish", spot_id=147, if_enemy_die=True, boss_hp=0, current_time=124,
                     guns=[dict(id=702, life=20)])
        for result in (win, act506("startEnemyTurn")):
            eq((result["enemy_instance_info"], result["night_enemy"]), ({}, []))
            enemy = next(r for r in result["spot_act_info"] if r["spot_id"] == 147)
            eq((enemy["enemy_team_id"], enemy["boss_hp"], enemy["enemy_hp_percent"]), (0, 0, 0.0))
        b._BATTLE.clear()
        b._load_battle_state()
        eq(act506("startEnemyTurn")["night_enemy"], [])


def t_hp_recovery():
    """故障分别注入 L1 替换前、L1 已提交和远程战局替换前。"""
    from pathlib import Path
    for stage in ("player", "board", "range", "terminal"):
        with _hp_board() as (b, row, state):
            route = "battleFinish"
            req = dict(spot_id=147, if_enemy_die=False, boss_hp=132, guns=[dict(id=701, life=31)])
            if stage == "terminal":
                b._BATTLE.update(spot_act_info=[row], team_spots={"1": 147})
                b._save_battle_state()
            if stage == "range":
                route = "vehicleRangeAtkFinish"
                aim = dict(spot_id=147, target_type=4, target_id=147)
                eq("seed" in act506("vehicleRangeAtk", from_spot_id=5, to_spot_id=147), True)
                req = dict(against_info=dict(aim, boss_hp=132, enemy_hp_percent=0.0))
            before = _hp_snapshot(b, state)
            dest = state.L1_FILE if stage == "player" else b._BATTLE_STATE_PATH
            replace = Path.replace

            def fail(path, target):
                if dest == target:
                    raise OSError("interrupted health commit")
                return replace(path, target)

            with patch.object(Path, "replace", fail):
                try:
                    act506(route, **req)
                except OSError as exc:
                    eq(str(exc), "interrupted health commit")
                else:
                    raise AssertionError("替换被中断仍返回成功")
            eq(b._BATTLE_STATE_PATH.read_bytes(), before[2])
            if stage not in ("board", "terminal"):
                eq(_hp_snapshot(b, state), before)
            b._BATTLE.clear()
            b._load_battle_state()
            if stage == "terminal":
                eq(bool(b._BATTLE.get("mission_id")), False)
            else:
                eq(b._battle_spot_act()[0]["boss_hp"], 132 if stage == "board" else 500)
            out = act506(route, **req)
            eq(act506(route, **req), out)
            eq(out["enemy_instance_info"]["147"]["boss_hp"], 132)
            if stage == "terminal":
                eq("mission_lose_result" in out, True)
            eq(state.load()["gun_with_user_info"][0]["ammo"], "5" if stage == "range" else "4")


def t_hp_contact():
    """敌回合已锁定的是实例 1，即使此时同点另有一行也不能写到实例 8。"""
    with _enemy_contact_case() as (b, state):
        source = b._battle_spot_act()[0]
        source.update(enemy_team_id=27, enemy_ai=102, enemy_ai_para="1",
                      boss_hp=500, enemy_hp_percent=0.7, hp_percent=0.7)
        act506("startEnemyTurn")
        eq(sorted(b._pending_contacts()), ["2:1"])
        other = _enemy_test_row(2, 2, 27, 8, boss_hp=500)
        b._battle_spot_act().append(other)
        req = dict(spot_id=2, if_enemy_die=False, boss_hp=132, current_time=123, guns=[dict(id=701, life=30)])
        before = _hp_snapshot(b, state)
        for bad in (dict(target_id=8), dict(enemy_instance_id=8), dict(target_type=5)):
            eq("__raw_text__" in act506("battleFinish", **dict(req, **bad)), True)
            eq(_hp_snapshot(b, state), before)
        out = act506("battleFinish", **req)
        eq("battle_rank" in out, True)
        eq(other["boss_hp"], 500)
        eq(act506("battleFinish", **req), out)
        eq("__raw_text__" in act506("battleFinish", **dict(req, boss_hp=130)), True)
        b._BATTLE.clear()
        b._load_battle_state()
        cached = act506("startEnemyTurn")
        enemies = cached["enemy_instance_info"]
        eq((enemies["1"]["boss_hp"], enemies["1"]["enemy_hp_percent"], enemies["8"]["boss_hp"]),
           (132, 0.7, 500))
        eq(state.load()["gun_with_user_info"][0]["ammo"], "4")


@contextmanager
def _rogue_battle_case(mid):
    """合成部署。取 5002 的敌点与编队，不依赖开发机的地图缓存。"""
    import event_control
    from handlers_impl import battle as b, battle_settle as bs, common

    enemies = {11321: [(3600157, 590121)], 11322: [(3600165, 590241), (3600197, 590242)],
               11659: [(601525, 690104), (601531, 690104)]}[mid]
    spots = [(sid, 2, 2, "", team, 0) for sid, team in enemies]
    first = enemies[0][0]
    player = dict(user_info=dict(id="77", level="1", experience="0", mp="10"), user_record={},
                  gun_with_user_info=[dict(id="701", team_id="1", gun_id="29", number="1",
                                           gun_level="2", gun_exp="100", ammo="5", mre="10", life="50")],
                  mission_key_with_user_info={"1132100": "1", "1167100": "1"})
    with (_isolated_player(player) as state, patch.dict(b._BATTLE, {}, clear=True),
          patch.dict(bs._LAST_MISSION_RESULT, {}, clear=True),
          patch.object(b, "_BATTLE_STATE_PATH", state.L1_FILE.parent / "battle_state.json"),
          patch.object(bs, "MISSION_REWARD_LEDGER_FILE", str(state.L1_FILE.parent / "rewards.json")),
          patch.object(event_control, "open_campaigns", return_value={"c_-59", "c_-69"}),
          patch.object(b, "_map_spots", return_value=spots), patch.object(bs, "_map_spots", return_value=spots),
          patch.object(b, "_battle_settle_log"), patch.object(bs, "_battle_settle_log"),
          patch.object(bs, "_rotate_battle_evidence_logs")):
        opened = handlers.dispatch("Mission/startMission", "77", dict(
            mission_id=mid, spots=[dict(spot_id=first, team_id=1)]))
        eq(opened.get("mission_id"), mid)
        req = dict(spot_id=first, if_enemy_die=True, current_time=123, guns=[dict(id=701, life=41)])
        yield b, state, common, req


def t_rogue_battle_result():
    """错误胜负与编制拒单均不改存档。每个敌实例只记一次，卡牌同模板的下一队仍可战斗。"""
    from copy import deepcopy
    import achievement_system as ach

    for mid in (11322, 11659):
        with _rogue_battle_case(mid) as (b, state, common, req):
            def finish(data):
                return handlers.dispatch("Mission/battleFinish", "77", data)

            def snapshot():
                return (deepcopy(b._BATTLE), state.L1_FILE.read_bytes(), b._BATTLE_STATE_PATH.read_bytes(),
                        common._MAIL_PATH.read_bytes())

            before = snapshot()
            with patch.object(state, "save", wraps=state.save) as save:
                for bad in ("True", "False", "x", "0", "1", None, 2, 1.0, [], {}):
                    eq("__raw_text__" in finish(dict(req, if_enemy_die=bad)), True)
                eq("__raw_text__" in finish(dict(req, enemy_instance_id=99)), True)
                if mid == 11322:
                    eq("__raw_text__" in finish(dict(req, spot_id=3600197)), True)
                with patch.object(ach, "_enemy_team_unit_count", side_effect=ValueError("5003")):
                    eq(set(finish(req)), {"__raw_text__"})
                eq(snapshot(), before)
                save.assert_not_called()
            with ThreadPoolExecutor(3) as pool, patch.object(state, "save", wraps=state.save) as save:
                replies = list(pool.map(finish, [req, dict(req), dict(req, if_enemy_die=1)]))
                eq(save.call_count, 1)
            eq(replies[1:], [replies[0], replies[0]])
            eq(b._BATTLE["enemy_kills"], 1)
            eq(state.load()["gun_with_user_info"][0]["ammo"], "4")
            eq(int(state.load()["achievement_progress"]["enemy_die"]), 1 if mid == 11322 else 12)
            if mid == 11322:
                run = replies[0]["gf_rogue_card"]
                eq((run["kills"], run["stage"], run["failed"]), (1, 2, False))
            else:
                second = finish(dict(req, spot_id=601531, enemy_instance_id=601531, guns=[]))
                eq(second["mission_win_result"]["enemydie_num"], "2")
        for loss in (False, 0):
            with _rogue_battle_case(mid) as (b, state, common, req):
                out = handlers.dispatch("Mission/battleFinish", "77", dict(req, if_enemy_die=loss))
                eq(out["mission_lose_result"]["enemydie_num"], "0")
                eq(json.loads(common._MAIL_PATH.read_bytes()), [])


def t_rogue_battle_commit():
    """终局战斗、首胜与领信跨文件中断，重启和重发不多扣也不多发。"""
    from pathlib import Path

    with _rogue_battle_case(11321) as (b, state, common, req):
        replace = Path.replace

        def interrupt(path, dest):
            if dest == target:
                raise OSError("interrupted")
            return replace(path, dest)

        claim = {"mail_with_user_id": "1"}
        for target, route, body in ((state.L1_FILE, "Mission/battleFinish", req),
                                    (common._MAIL_PATH, "Mission/battleFinish", req),
                                    (common._MAIL_PATH, "Index/getResourceInMail", claim)):
            with patch.object(Path, "replace", interrupt):
                try:
                    handlers.dispatch(route, "77", body)
                except OSError as exc:
                    eq(str(exc), "interrupted")
                else:
                    raise AssertionError("替换失败不可返回成功")
            if target == state.L1_FILE:
                eq(state.load()["gun_with_user_info"][0]["ammo"], "5")
                eq(json.loads(common._MAIL_PATH.read_bytes()), [])
            elif body is req:
                b._BATTLE.clear()
                b._load_battle_state()
                reply = handlers.dispatch(route, "77", body)
                eq(reply["mission_win_result"]["mission_id"], 11321)
                eq(len(json.loads(common._MAIL_PATH.read_bytes())), 1)
                eq(common._item_num(state.load(), 9026), 1)
                eq(state.load()["gun_with_user_info"][0]["ammo"], "4")
            else:
                eq(state.load()["user_info"]["mp"], "210")
                handlers.dispatch("Index/quickGetResourceInMails", "77", {})
                eq(state.load()["user_info"]["mp"], "210")
                eq(json.loads(common._MAIL_PATH.read_bytes())[0]["if_received"], "1")


def t_rogue_reset_targets():
    """活动重置必须明确指定本关或本组。错误输入不能清局，无局重发只回执。"""
    from copy import deepcopy

    for mid, group, other in ((11322, 26, 34), (11659, 34, 26)):
        for route, field, target, wrong in (
                ("Mission/weakReset", "mission_id", mid, mid + 1),
                ("Mission/missionGroupReset", "mission_group_id", group, other)):
            with _rogue_battle_case(mid) as (b, state, common, _):
                before = deepcopy(b._BATTLE), state.L1_FILE.read_bytes(), b._BATTLE_STATE_PATH.read_bytes()
                body = {field: target}
                with patch.object(state, "save", wraps=state.save) as save:
                    for bad in ({}, {"mission_id": mid, "mission_group_id": group}, {field: wrong},
                                {field: True}, {field: -1}, {field: 0}, {field: target + 0.5}):
                        eq("__raw_text__" in handlers.dispatch(route, "77", bad), True)
                    eq("__raw_text__" in handlers.dispatch(route, "88", body), True)
                    eq((b._BATTLE, state.L1_FILE.read_bytes(), b._BATTLE_STATE_PATH.read_bytes()), before)
                    save.assert_not_called()
                    eq(handlers.dispatch(route, "77", body), {})
                    eq(b._BATTLE["mission_id"], 0)
                    eq(handlers.dispatch(route, "77", {field: str(target)}), {})
                    eq("__raw_text__" in handlers.dispatch(route, "88", body), True)
                    eq(save.call_count, 1)
                    eq(json.loads(common._MAIL_PATH.read_bytes()), [])


_EVENT_RESETS = (("Mission/missionGroupReset", {"mission_group_id": 4}, 10106),
                 ("Mission/weakReset", {"mission_id": 10110}, 10110),
                 ("Mission/weakResetCampaign", {"campaign": -57}, 11262))


@contextmanager
def _event_reset_case(mid, *, locked=False, active=None, deploy=None):
    import event_control
    from handlers_impl import battle as b, battle_settle as bs

    active = mid if active is None else active
    deploy = mid if deploy is None else deploy
    rows = [dict(mission_id=str(m), is_open="1", is_close="0", win_counter="2", cycle_win_count="1")
            for m in (10106, 10108, 10109, 10110, 10111, 10120, 11269, 11286)]
    if locked:
        rows = [r for r in rows if int(r["mission_id"]) not in (mid, 11286)]
    d = dict(user_info={"id": "42"}, mission_act_info={"mission_id": str(active or mid)},
             mission_with_user_info=rows, gf_event_run=71, gf_zlsr={"last_run": 73},
             gf_ct={"4": {"epoch": 2, "won": {"10106": "101061", "10108": "10108",
                                              "10109": "10109", "10110": "1011001"}}},
             mission_key_with_user_info={"10156": "1", "101061": "1", "10108": "1", "10109": "1",
                                         "1011001": "1", "10145": "1", "10150": "1", "1014401": "2",
                                         "1126100": "1", "1126200": "7", "1126700": "1", "1128301": "1"},
             item_with_user_info=[dict(item_id="9020", number="5"), dict(item_id="9021", number="7")])
    result = dict(uid="42", mission_id=mid, kind="win", payload={"mission_id": mid})
    battle = dict(uid="42", mission_id=active, deploy_mission_id=deploy, battle_started_ns=79,
                  last_result=result, support_limit=3, support_team_ids=[2], support_result={"limit": 3})
    with (_isolated_player(d) as state, patch.dict(b._BATTLE, battle, clear=True),
          patch.dict(bs._LAST_MISSION_RESULT, result, clear=True),
          patch.object(b, "_BATTLE_STATE_PATH", state.L1_FILE.parent / "battle_state.json"),
          patch.object(event_control, "open_campaigns", return_value={"c_-24", "c_-57"})):
        b._save_battle_state()
        yield b, bs, state


def t_event_reset_reject():
    """关闭、无权、越界及 11269 只有演出胜场的旧档，不可成功或隐式写回。"""
    import event_control

    for route, req, mid in _EVENT_RESETS:
        with _event_reset_case(mid, locked=True) as (b, bs, state), _no_factory_writes(state):
            raw = b._BATTLE_STATE_PATH.read_bytes()
            error = "活动未开启或进度不符。" if mid == 11262 else "该活动进度或战局已变更。"
            _gateway_request(state, route, req, error)
            eq(b._BATTLE_STATE_PATH.read_bytes(), raw)
        with _event_reset_case(mid) as (b, bs, state), _no_factory_writes(state):
            field = next(iter(req))
            before = b._BATTLE_STATE_PATH.read_bytes()
            for bad in ({}, {field: True}, {field: 0}, {field: -1}, {field: float(req[field])},
                        {field: 99999999999}, {field: 1}, {field: 10157}, dict(req, battle_started_ns=1)):
                eq("__raw_text__" in handlers.dispatch(route, "42", bad), True)
            eq("__raw_text__" in handlers.dispatch(route, "43", req), True)
            with patch.object(event_control, "open_campaigns", return_value=set()):
                eq("__raw_text__" in handlers.dispatch(route, "42", req), True)
            eq(b._BATTLE_STATE_PATH.read_bytes(), before)
            eq(b._BATTLE["mission_id"], mid)
            eq(bs._LAST_MISSION_RESULT["mission_id"], mid)


def t_event_reset_replay():
    """重置一次提交，失效旧局、回执和无关卡号的迟到战斗，重启重发不清新部署。"""
    for route, req, mid in _EVENT_RESETS:
        with _event_reset_case(mid) as (b, bs, state):
            old = b._BATTLE_STATE_PATH.read_bytes()
            with patch.object(state, "save", wraps=state.save) as save, ThreadPoolExecutor(3) as pool:
                replies = list(pool.map(lambda _: handlers.dispatch(route, "42", req), range(3)))
                eq(save.call_count, 1)
            eq(replies[1:], [replies[0], replies[0]])
            data = state.load()
            eq((data["mission_act_info"], data["gf_event_run"], data["gf_zlsr"]["last_run"]), (None, 71, 73))
            eq([r["win_counter"] for r in data["mission_with_user_info"]], ["2"] * 8)
            eq(data["mission_key_with_user_info"]["1014401"], "2")
            eq((b._BATTLE["mission_id"], b._BATTLE["deploy_mission_id"]), (0, 0))
            eq(bs._cached_mission_result(mid, "42"), None)
            if mid == 11262:
                eq(replies[0]["user_all_item"], {str(i): {"item_id": i, "number": 5 if i == 9020 else 0}
                                                 for i in range(9020, 9026)})
                keys = replies[0]["user_all_mission_key"]
                eq([keys[k] for k in ("1126100", "1126200", "1126700", "1128301")], [1, 0, 0, 1])
            else:
                keys = replies[0]["mission_key_with_user_info"]
                eq([keys[k] for k in ("101061", "1011001", "10145", "10150")],
                   ["1" if mid == 10110 else "0", "0", "1", "1"])
                eq(data["mission_key_with_user_info"]["1011001"], "1")
            b._BATTLE_STATE_PATH.write_bytes(old)
            b._BATTLE.clear()
            b._load_battle_state()
            with _no_factory_writes(state):
                eq(bool(b._BATTLE.get("mission_id")), False)
                eq(bs._cached_mission_result(mid, "42"), None)
                eq("__raw_text__" in handlers.dispatch("Mission/battleFinish", "42",
                                                       {"spot_id": 7239, "if_enemy_die": False}), True)
                eq("__raw_text__" in handlers.dispatch("Mission/accountMission", "42", {"mission_id": mid}), True)
                eq(handlers.dispatch("Mission/combinationInfo", "42", {"mission_id": mid})["mission_id"], mid)
                eq(handlers.dispatch(route, "42", req), replies[0])
                eq(b._BATTLE["deploy_mission_id"], mid)
        # 面板可直接重置，此时可能没有任何战场、部署、回执或登录续战记录。
        with _event_reset_case(mid, active=0, deploy=0) as (b, bs, state):
            data = state.load()
            data["mission_act_info"] = None
            state.save(data)
            b._BATTLE.clear()
            bs._LAST_MISSION_RESULT.clear()
            b._save_battle_state()
            eq("__raw_text__" in handlers.dispatch(route, "42", req), False)
            b._BATTLE.clear()
            b._load_battle_state()
            with _no_factory_writes(state):
                eq("__raw_text__" in handlers.dispatch("Mission/battleFinish", "42",
                                                       {"spot_id": 7239, "if_enemy_die": True}), True)


def t_event_reset_prefix():
    """弱回溯只丢弃确实过期的同章前缀，撤销续战须同时匹配关卡和种子。"""
    for epoch, resume, seed, cleared in ((1, 10108, 89, True), (2, 10108, 89, False),
                                         (1, 10108, 97, False), (1, 10120, 89, False)):
        with _event_reset_case(10110, active=10108, deploy=10120) as (b, bs, state):
            info = dict(mission_id=str(resume), seed=str(seed))
            state.save(dict(state.load(), mission_act_info=info))
            last = dict(uid="42", mission_id=10120, kind="win", payload={"mission_id": 10120})
            b._BATTLE.update(gf_route={"epoch": epoch}, seed=89, last_result=last, started=True)
            bs._LAST_MISSION_RESULT.update(last)
            b._save_battle_state()
            with patch.object(state, "save", wraps=state.save) as save:
                for target in (10110, 10109):
                    req = {"mission_id": target}
                    reply = handlers.dispatch("Mission/weakReset", "42", req)
                    eq("__raw_text__" in reply, False)
                    eq(handlers.dispatch("Mission/weakReset", "42", req), reply)
                eq(save.call_count, 2)
            eq(state.load()["mission_act_info"], None if cleared else info)
            eq(state.load()["gf_ct"]["4"]["won"], {"10106": "101061", "10108": "10108"})
            for _ in range(2):
                eq(b._BATTLE.get("mission_id") or 0, 10108 if epoch == 2 else 0)
                eq((b._BATTLE["deploy_mission_id"], b._BATTLE["support_team_ids"]), (10120, [2]))
                eq(bs._cached_mission_result(10120, "42"), ("win", {"mission_id": 10120}))
                b._BATTLE.clear()
                bs._LAST_MISSION_RESULT.clear()
                b._load_battle_state()

    from handlers_impl import event_routes
    for seed, value, match in (("1", 1, True), (2147483646, "2147483646", True),
                               ("0", "0", False), (-1, "-1", False), (True, True, False),
                               (1.0, 1.0, False), ("01", "01", False), (2147483647, "2147483647", False),
                               ("x", "x", False), (None, None, False), (89, [1], False)):
        with _event_reset_case(10110, active=10108) as (b, bs, state):
            info = value if isinstance(value, list) else dict(mission_id="10108", seed=value)
            state.save(dict(state.load(), mission_act_info=info))
            b._BATTLE.update(gf_route={"epoch": 1}, seed=seed)
            view = state.load()
            event_routes.project(view)
            eq(view["mission_act_info"], None if match else info)
            reply = handlers.dispatch("Mission/weakReset", "42", {"mission_id": 10110})
            eq("__raw_text__" in reply, False)
            eq(state.load()["mission_act_info"], None if match else info)


def t_event_reset_failure():
    """替换战场或玩家失败时保留原档，恢复后能从同一局继续；外章部署和支援不能被清。"""
    from pathlib import Path

    for route, req, mid in _EVENT_RESETS:
        with _event_reset_case(mid, deploy=10120) as (b, bs, state):
            replace = Path.replace

            def interrupt(path, dest):
                if dest == target:
                    raise OSError("interrupted")
                return replace(path, dest)

            for target in (b._BATTLE_STATE_PATH, state.L1_FILE):
                before = state.L1_FILE.read_bytes(), b._BATTLE_STATE_PATH.read_bytes()
                with patch.object(Path, "replace", interrupt):
                    try:
                        handlers.dispatch(route, "42", req)
                    except OSError as exc:
                        eq(str(exc), "interrupted")
                    else:
                        raise AssertionError("替换失败不可返回重置成功")
                eq((state.L1_FILE.read_bytes(), b._BATTLE_STATE_PATH.read_bytes()), before)
                eq((b._BATTLE["mission_id"], bs._LAST_MISSION_RESULT["mission_id"]), (mid, mid))
            eq("__raw_text__" in handlers.dispatch(route, "42", req), False)
            eq((b._BATTLE["mission_id"], b._BATTLE["deploy_mission_id"], b._BATTLE["support_team_ids"]),
               (0, 10120, [2]))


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
        # 第二轮必须静止，明确由 20 的待机队挡住下一跳，不能把巡逻终点当永久停靠。
        ai_map = {700: (101, "10,11,20"), 701: (1, "0")}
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
        eq(handlers.mission_start_enemy_turn("u1", {}), resp, "同轮重发回放首次响应")
        eq((battle_dict["turn"], rows[1]["enemy_instance_id"], rows[1]["belong"]), (1, 10, 2))
        eq((logs, persists), ([], []), "同轮不再执行移动或持久化")
        # startTurn 后才是新一轮。无人可动，night to=from=当前位置。
        handlers.mission_start_turn("u1", {})
        eq(battle_dict["turn"], 2)
        logs[:] = []
        persists[:] = []
        resp2 = handlers.mission_start_enemy_turn("u1", {})
        eq(resp2.get("enemy_move"), [], "无移动时 enemy_move 为 []")
        ne2 = {int(x["enemy_instance_id"]): x
               for x in (resp2.get("night_enemy") or [])}
        eq((ne2[10]["from_spot_id"], ne2[10]["to_spot_id"]), (11, 11),
           "无移动回合 night_enemy 应为 to=from=当前点")
        eq(logs, [], "无移动不记 enemy_move")
        eq(persists, [], "静止轮只保存阶段快照，不提交位置变化")
        eq(handlers.mission_start_enemy_turn("u1", {}), resp2, "静止轮重发也回放缓存")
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
        i_enemy = ms_src.find("rows += _enemy_spot_rows(mid, index=index)")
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
    with tempfile.TemporaryDirectory() as tmp:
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
    行移除；新格式行/未到点行不动；幂等。合成场景与历史摘录独立。"""
    fmod = sys.modules[handlers.settle_gun_upgrade.__module__]
    saved_state = fmod.state
    try:
        old_due = {
            "user_id": "u1", "gun_with_user_id": "100",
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
                {"id": "100", "gun_id": "172",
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
        eq(guns["100"]["skill1"], "10", "缺 to_level 旧行按 cur+1")
        eq(guns["200"]["skill1"], "7", "旧行带 to_level 按其值结算")
        eq(guns["300"]["skill1"], "4", "未到点旧行不得提前结算")
        eq(guns["400"]["skill1"], "5", "新格式未到点行不动")
        eq(d["upgrade_act_info"], [old_not_due, new_fmt],
           "已结算旧行移除；未到点/新格式行原样保留")
        # 幂等：第二次不再结算/不再变化。
        eq(handlers.settle_gun_upgrade(d), 0, "第二次 settle 返回 0")
        eq(guns["100"]["skill1"], "10", "重复结算不再加级")
        eq(d["upgrade_act_info"], [old_not_due, new_fmt],
           "重复结算不破坏剩余行")
    finally:
        fmod.state = saved_state


# BATTLE_ENEMY_CAPTURE_AND_TRAIN_ACT_SPEC.md §B1 的七字段旧行。
# 替换账号与实例号，保留原字段类型。关联人形仅按 §B1 的最小上下文构造。
_RFB_LEGACY_ROW = {
    "user_id": "1", "gun_with_user_id": "101", "sangvis_with_user_id": "0",
    "skill": "1", "upgrade_slot": "1", "fairy_with_user_id": "0", "end_time": "1795038699",
}


def t_settle_gun_upgrade_history():
    """§B1 历史摘录。独立验证旧行确实缺 type、到点只结算一次。"""
    row = _RFB_LEGACY_ROW
    fields = ("user_id", "gun_with_user_id", "sangvis_with_user_id",
              "skill", "upgrade_slot", "fairy_with_user_id", "end_time")
    eq(isinstance(row, dict) and set(row) == set(fields), True, "RFB 历史行缺失或字段不符")
    if tuple(row[k] for k in fields) != ("1", "101", "0", "1", "1", "0", "1795038699"):
        raise AssertionError("RFB 历史行内容或类型不符")
    data = {
        "user_info": {"id": "1"},
        "gun_with_user_info": [{"id": "101", "gun_id": "172", "skill1": "9"}],
        "upgrade_act_info": [dict(row)],
    }
    fmod = sys.modules[handlers.settle_gun_upgrade.__module__]
    with patch.object(fmod, "state", _upgrade_fake_state(data, now=1797306059)):
        for count in (1, 0):
            eq(handlers.settle_gun_upgrade(data), count, "RFB 历史行结算次数")
            eq(data["upgrade_act_info"], [], "已到期的旧行必须移除")
            eq(data["gun_with_user_info"], [{"id": "101", "gun_id": "172", "skill1": "10"}],
               "RFB skill1 从 9 升至 10，重放不变")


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
        patch(smod, "_sangvis_skill_plan", lambda sid, skill, cur, to: (36000, 1, {}))
        patch(sys.modules["handlers_impl.common"], "state", smod.state)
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


def t_equip_batch_accounting():
    """3 槽妖精占一个，5 件整单拒绝，2 件照常扣发并按实造数记任务。"""
    from handlers_impl import train, common
    per = dict(mp=10, ammo=20, mre=30, part=0)
    for quick in (0, 1):
        d = _equip_order_seed(5)
        d["_fairy_build_pending"] = {"3": "21"}
        with _isolated_player(d) as state, _no_factory_writes(state):
            _gateway_request(state, "Equip/developMulti", dict(per, build_multi=5, build_quick=quick),
                             "无法制造，请检查栏位、资源与契约。")
        with _memory_player(d), patch.object(train, "roll_equip_id", return_value=1) as roll:
            resp = handlers.equip_develop_multi("42", dict(per, build_multi=2, build_quick=quick))
            eq([c.kwargs["costs"] for c in roll.call_args_list], [per, per])
            for k, v in per.items():
                eq(d["explore_info"][k], str(5000 - 2 * v))
                eq(d["user_info"][k], d["explore_info"][k])
            eq(common._item_num(d, 2), 3)
            eq(common._item_num(d, 3), 5 - 2 * quick)
            eq(d["quest_progress"]["daily"]["develop_equip"], 2)
            if quick:
                eq(len(d["equip_with_user_info"]), 2)
                eq([bool(r.get("equip_with_user")) for r in resp], [True, True])
                eq(d["_equip_build_pending"], {})
            else:
                eq([r["slot"] for r in resp["equip_ids"]], [1, 5])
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
    with patch.object(shop.state, "load", return_value=d), patch.multiple(shop,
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
                _gateway_request(state, "Mall/quickBuyResource", {"resource": resource}, error)
        else:
            _gateway_request(state, "Mall/quickBuyResource", {"resource": resource}, ack=True)
            eq(save.call_count, 1, "扣钻与发放只提交一次")
            amounts = json.loads(resource) if isinstance(resource, str) else resource
            d["user_info"]["gem"] = str(gems - sum(amounts.values()))
            for k, n in grants.items():
                for wallet in ("user_info", "explore_info"):
                    d[wallet][k] = str(int(d[wallet][k]) + n)
        eq(state.load(), d, "重读钻石、付费钻与双钱包")


def t_quick_buy_resource():
    """BUG-17 请求各项为钻石数，整百临界值要按客户端单精度修正。"""
    _quick_buy_case({"part": 403}, 4468, {"part": 1116})
    _quick_buy_case({"ammo": 190, "mre": 190, "part": 344}, 724,
                    {"ammo": 1582, "mre": 1582, "part": 952})
    _quick_buy_case('{"mp":100,"part":100}', 200, {"mp": 832, "part": 276})
    _quick_buy_case(dict(mp=1, ammo=100, mre=190, part=403), 694,
                    dict(mp=8, ammo=832, mre=1582, part=1116))


def t_quick_buy_resource_reject():
    """差一钻即使有 gem_pay 也不能成交。异常请求不能被部分接受。"""
    _quick_buy_case({"part": 403}, 402, error="钻石不足。")
    for bad in (None, {}, [], "bad", "[]", {"mp": 1, "part": 0}, {"ammo": 1, "mp": -1},
                {"part": "1"}, {"mre": 1.0}, {"mp": True}, {"ammo": 1, "gem": 2}):
        _quick_buy_case(bad, 500, error="分配的钻石数量无效。")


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


def t_get_resource_in_mail_alias():
    """安卓 Index/getResourceInMail 与 getMailResource 是同一业务，均需识别。"""
    from handlers_impl import battle_settle as bs
    eq(handlers.HANDLERS.get("Index/getResourceInMail"),
       handlers.HANDLERS.get("Index/getMailResource"), "两个客户端路由名都注册")
    mail = {"id": "7100", "if_received": "0"}
    with patch.object(bs, "mails_content", return_value=[mail]), \
            patch.object(bs, "_grant_mail") as gm, \
            patch.object(bs, "_save_mails"), \
            patch.object(bs, "_mail_result", return_value={"ok": True}), \
            patch.object(bs.state, "save") as save, \
            patch.object(bs.state, "load", return_value={}):
        out = handlers.HANDLERS["Index/getResourceInMail"](
            "7101", {"mail_with_user_id": "7100"})
        eq(out, {"ok": True})
        eq(gm.call_count, 1, "mail_with_user_id 必须真正触发领奖")
        eq(save.call_count, 1)
        eq(str(gm.call_args[0][1].get("id")), "7100")


def t_main_mail_claim_once():
    """主线单领、重试、全领和重新拉取不能再显示已领任务，也不能重复入账。"""
    from handlers_impl import battle_settle as bs, common
    for bulk in (False, True):
        main = {"id": "1", "type": "10", "if_received": "0", "if_read": "1"}
        normal = {"id": "2", "type": "1", "if_received": "1"}
        legacy = {"id": "3", "type": "1", "remark": "local_main_3", "if_received": 1}
        mails = [main, normal, legacy]
        d = {"user_info": {}}
        def grant(data, mail, *, receipt=None):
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
    def grant(d, x, *, receipt=None):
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
        ("Gun/developGun", {"gun_id": 0}, 0),
        ("Gun/quickDevelop", {"gun_id": 5}, 0),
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
    # 旧用例把模拟回包本身当开工。按相同八种口径走真实业务，再回放原包和伪造的旧包。
    from handlers_impl import factory, index
    for route, response, expected in cases:
        req = dict(mp=100, ammo=400, mre=400, part=200, build_slot=3)
        data = _factory_player()
        if route == "Gun/developGun" and not response["gun_id"]:
            data = _factory_player(contracts=0)
        elif route in ("Gun/quickDevelop", "Gun/finishDevelop"):
            req = {"build_slot": 1}
            data["_build_pending"]["1"] = "5"
            data["develop_act_info"][0].update(gun_id="5", start_time=0)
        elif route == "Gun/developMulti":
            req["developNum"] = 2
        elif route == "Gun/developMultiGun":
            req.update(build_multi=1, build_quick=int(isinstance(response, list)))
        elif route == "Gun/wishGunDevelop":
            req = dict(_WISH_SEVEN, build_slots=[3])
        with (_factory_case(data) as state, patch.object(index, "roll_gun", return_value=5),
              patch.object(factory, "roll_gun", side_effect=[5, 9])):
            reply = handlers.dispatch(route, "42", req)
            eq(_achievement_count(state, "develop_gun"), expected, route + " 同次开工")
            if route == "Gun/quickDevelop":
                eq((reply, handlers._item_num(state.load(), 3)), ([], 7))
            elif route == "Gun/finishDevelop":
                eq(state.load()["gun_with_user_info"][-1]["gun_id"], "5")
            elif route == "Gun/developMulti":
                eq(reply["gun_ids"], [5, 9])
            elif route == "Gun/developMultiGun":
                eq((len(reply), reply[0]["gun_with_user_add"]["gun_id"]) if isinstance(reply, list)
                   else (len(reply["gun_ids"]), str(reply["gun_ids"][0]["id"])), (1, "5"))
            elif route == "Gun/wishGunDevelop":
                eq([r["gun_id"] for r in reply["develop_result"]], [5])
            else:
                eq(reply["gun_id"], response["gun_id"])
            for packet in (reply, reply, response):
                ach.after_request(route, "42", req, packet)
                eq(_achievement_count(state, "develop_gun"), expected, route + " 回包不再计次")


def _achievement_count(state, name):
    return int(state.load().get("achievement_progress", {}).get(name, 0))


def t_achievement_factory_reject():
    """拒绝占槽重发、伪快造及会覆盖旧库存的交付，保留数字串和空列表。"""
    from handlers_impl import common, index

    with _factory_case(_factory_player()) as state, patch.object(index, "roll_gun", return_value=5):
        req = dict(mp="30", ammo="30", mre="30", part="30", build_slot="3")
        _factory_request(state, "developGun", req)
        with _no_factory_writes(state):
            _factory_request(state, "developGun", req, "制造栏位不可用。")
            _factory_request(state, "developGun", dict(req, build_slot=True), "制造参数无效。")
            _factory_request(state, "developMulti", dict(req, developNum=1), "无法制造，请检查栏位、资源与契约。")
        eq((_achievement_count(state, "develop_gun"), common._item_num(state.load(), 1)), (1, 8))

    for count_key, costs in (("build_multi", {"mp": "30"}), ("developNum", [{"mp": 30}])):
        with _factory_case(_factory_player()) as state, patch.object(index, "roll_gun", return_value=5):
            req = dict(mp="99", ammo=30, mre=30, part=30, costs=costs, build_quick="0")
            req[count_key] = "2"
            _factory_request(state, "developMultiGun", req)
            eq((_achievement_count(state, "develop_gun"), state.load()["user_info"]["mp"]), (2, "14698"))

    for old in ([], [{"id": "60000089", "equip_id": "77"}]):
        data = dict(_player(), _equip_build_pending={"1": "77"}, equip_with_user_info=old)
        with _isolated_player(data) as state:
            with _no_factory_writes(state):
                for bad in (True, -1, 2, 0.5, "x"):
                    _gateway_request(state, "Equip/finishAllDevelop", {"if_quick": bad}, "制造参数无效。")
                if old:
                    _gateway_request(state, "Equip/finishAllDevelop", {}, "装备库存格式异常，请检查存档。")
            eq(state.load(), data)
            if not old:
                _gateway_request(state, "Equip/finishDevelop", {"build_slot": "1", "if_quick": "0"})
                eq(_achievement_count(state, "develop_equip"), 1)
    with _isolated_player(dict(_player(), _equip_build_pending={"6": "77", "7": "77"})) as state:
        _gateway_request(state, "Equip/finishAllDevelop", {"is_cost_item3": "0"})
        eq((_achievement_count(state, "develop_equip"), state.load()["_equip_build_pending"]), (1, {"7": "77"}))
    with _isolated_player(dict(_player(), _equip_build_pending={"1": True})) as state:
        with _no_factory_writes(state):
            _gateway_request(state, "Equip/finishAllDevelop", {}, "当前没有可领取的装备。")


def t_achievement_equipment_commit():
    """同款的不同实例分别计件。旧档、未完成、快造和并发重发不能按响应行数累计。"""
    import achievement_system as ach
    from handlers_impl import common, train

    def equipment(*times):
        data = _player()
        data["develop_equip_act_info"] = [
            dict(build_slot=i, equip_id="77", start_time=t) for i, t in enumerate(times, 1)]
        return data

    for route in ("Equip/finishDevelop", "Equip/FinishDevelopEquip"):
        with _isolated_player(equipment(0)) as state:
            reply = _gateway_request(state, route, {"build_slot": 1})
            eq(reply["equip_with_user"]["id"], "60000001")
            eq(_achievement_count(state, "develop_equip"), 1)
            _gateway_request(state, route, {"build_slot": 1}, "当前栏位没有可领取的装备。")
            eq(_achievement_count(state, "develop_equip"), 1)

    with (_isolated_player(equipment(0, 0, 1798134753)) as state,
          patch.object(state, "now", return_value=1798134753), ThreadPoolExecutor(2) as pool):
        routes = ["Equip/finishAllDevelop", "Equip/FinishAllDevelopEquip"]
        replies = list(pool.map(lambda name: handlers.dispatch(name, "42", {}), routes))
        rows = [reply["equip_with_user_add_list"] for reply in replies]
        eq(sorted(map(len, rows)), [0, 4])
        full = next(r for r in rows if r)
        eq([r["equip_with_user"]["id"] for r in full[::2]], ["60000001", "60000002"])
        eq(full[1::2], [{"equip_id": 77, "build_slot": 1}, {"equip_id": 77, "build_slot": 2}])
        eq(_achievement_count(state, "develop_equip"), 2)
        eq(list(state.load()["develop_equip_act_info"]), ["3"])
        # 成功后丢响应，空领不能代替首页投递旧待发信。
        with (patch.object(state, "save", wraps=state.save) as save,
              patch.object(common, "_save_mails", wraps=common._save_mails) as mail):
            _gateway_request(state, "Equip/finishDevelop", {"build_slot": 1}, "当前栏位没有可领取的装备。")
            _gateway_request(state, routes[1], {})
            eq((save.call_count, mail.call_count), (0, 0))
        common._cache.clear()
        ach.on_home("42")
        eq([m["sub_id"] for m in common.mails_content()].count("187"), 1)
        _gateway_request(state, "Equip/quickDevelop", {"build_slot": 3}, ack=True)
        eq(_achievement_count(state, "develop_equip"), 2)
        _gateway_request(state, routes[1], {})
        eq((_achievement_count(state, "develop_equip"), handlers._item_num(state.load(), 3)), (3, 4))

    for quick, route in ((0, "Equip/developMulti"), (1, "Equip/developMulti"), (1, "Equip/developEquip")):
        data = _equip_order_seed(5)
        data["_fairy_build_pending"] = {"3": "21"}
        with (_isolated_player(data) as state, patch.object(train, "roll_equip_id", return_value=1)):
            req = dict(mp=10, ammo=20, mre=30, part=0, build_multi=5, build_quick=quick)
            with _no_factory_writes(state):
                _gateway_request(state, route, req, "无法制造，请检查栏位、资源与契约。")
            eq(_achievement_count(state, "develop_equip"), 0)
            reply = _gateway_request(state, route, dict(req, build_multi=2))
            eq(_achievement_count(state, "develop_equip"), 2 * quick)
            if quick:
                eq([bool(row) for row in reply], [True, True])
            else:
                eq([row["slot"] for row in reply["equip_ids"]], [1, 5])
                _gateway_request(state, "Equip/finishAllDevelop", {"if_quick": 1})
            eq(_achievement_count(state, "develop_equip"), 2)
            eq(state.load()["_fairy_build_pending"], {"3": "21"})


def t_achievement_mail_recovery():
    """计数 / 玩家替换 / 邮箱替换 / 已写信未签收 / 领后删除依次中断。"""
    from pathlib import Path
    from handlers_impl import common, battle_settle
    import achievement_system as ach

    def fail(call):
        try:
            call()
        except OSError as exc:
            eq(str(exc), "injected")
        else:
            raise AssertionError("故障没有抵达提交点")

    data = dict(user_info={"id": "42"}, _equip_build_pending={"1": "77"})
    with _isolated_player(data) as state:
        def claim():
            return handlers.dispatch("Equip/finishDevelop", "42", {"build_slot": 1})
        for obj, method in ((ach, "_apply_increments"), (Path, "replace")):
            with patch.object(obj, method, side_effect=OSError("injected")):
                fail(claim)
            eq((state.load(), common.mails_content()), (data, []))
        claim()
        with patch.object(common, "_save_mails", side_effect=OSError("injected")):
            fail(lambda: ach.on_home("42"))
        eq((common.mails_content(), json.loads(common._MAIL_PATH.read_text("utf8"))), ([], []))
        eq(_achievement_count(state, "develop_equip"), 1)
        common._cache.clear()
        ach.on_home("42")
        eq([m["sub_id"] for m in common.mails_content()].count("187"), 1)

    pending = dict(user_info={"id": "42"},
                   achievement_progress={"accomplish_achievement_ids": "", "develop_gun": "1"})
    for bulk in (False, True):
        with _isolated_player(pending) as state:
            original = state.save

            def interrupt(d, note=""):
                if "97" in d["_achievement_meta"]["rewarded_ids"]:
                    raise OSError("injected")
                original(d, note)

            with patch.object(state, "save", side_effect=interrupt):
                fail(lambda: ach.on_home("42"))
            common._cache.clear()
            mail, = common.mails_content()
            eq((mail["type"], mail["sub_id"], mail["gun_id"]), ("2", "97", "25"))
            eq(state.load()["_achievement_meta"]["rewarded_ids"], [])
            route = "Index/quickGetResourceInMails" if bulk else "Index/getResourceInMail"
            req = {"mail_with_user_id": mail["id"]}
            with patch.object(battle_settle, "_save_mails", side_effect=OSError("injected")):
                fail(lambda: handlers.dispatch(route, "42", req))
            common._cache.clear()
            handlers.dispatch("Index/getMailResource", "42", req)
            for _ in range(2):
                ach.on_home("42")
                handlers.dispatch("Index/achievement", "42", {})
            eq([g["gun_id"] for g in state.load()["gun_with_user_info"]], ["25"])
            eq([m["sub_id"] for m in common.mails_content()].count("97"), 0)
            eq(state.load()["_achievement_meta"]["paid_ids"], ["97"])

    old = dict(type="2", id="11", user_id="42", sub_id="97", if_received="1", gun_id="25")
    duplicate = dict(old, id="12", if_received="0")
    with _isolated_player(pending, [old, duplicate]) as state:
        with patch.object(state, "save", side_effect=OSError("injected")):
            fail(lambda: handlers.dispatch("Index/deleteMails", "42", {"mail_ids": ["11"]}))
        eq(common.mails_content(), [old, duplicate])
        handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        common._cache.clear()
        ach.on_home("42")
        eq((state.load().get("gun_with_user_info", []), common.mails_content()), ([], []))

    legacy = dict(user_info={"id": "42"}, achievement_progress={"accomplish_achievement_ids": "97"},
                  _achievement_meta={"rewarded_ids": []})
    with _isolated_player(legacy, [dict(type="2", user_id="84", id="10", sub_id="97")]) as state:
        table = ach._table()
        with patch.object(ach, "_table", return_value=[r for r in table if r[0] != 97]):
            ach.on_home("42")
            eq(state.load()["_achievement_meta"]["rewarded_ids"], [])
        ach.on_home("42")
        eq([(m["user_id"], m["id"]) for m in common.mails_content()], [("84", "10"), ("42", "11")])
        with patch.object(state, "save", wraps=state.save) as save:
            ach.on_home("42")
            handlers.dispatch("Index/achievement", "42", {})
            eq(save.call_count, 0)


def t_achievement_activity_commit():
    """下载、采购、自律、移到随机点及主动接战都在网关回包前留有持久依据。"""
    import achievement_system as ach
    from handlers_impl import battle_settle as bs, social

    with _isolated_player({"user_info": {"id": "42"}}) as state:
        for _ in range(2):
            _gateway_request(state, "Index/downloadSuccess", {})
        eq(_achievement_count(state, "download_success"), 1)

    data = dict(user_info={"id": "42"}, item_with_user_info=[dict(item_id="41", number="200")])
    pool = ([{"id": 2025}], [dict(id=1, item_type=1, item_id=1, pool=2025)], {})
    with (_isolated_player(data) as state, patch.object(social, "_gasha_pools", return_value=pool),
          patch.object(social, "_extra_gasha_skins", return_value=set())):
        req = {"gasha_id": 2025, "draw_type": 10}
        for total in (11, 22):
            reply = handlers.dispatch("Dorm/gasha_draw", "42", req)
            eq((_achievement_count(state, "gasha_count"), len(reply["furniture"])), (total, 11))
            ach.after_request("Dorm/gasha_draw", "42", req, reply)
            ach.after_request("Dorm/gasha_draw", "42", req, reply)
        eq([handlers._item_num(state.load(), i) for i in (41, 42)], [0, 22])

    for route in ("Automission/finishAutomission", "Automission/quickAutoMission", "Automission/quickAutomission"):
        data = dict(user_info={"id": "42"}, item_with_user_info=[dict(item_id="525", number="20")],
                    auto_mission_act_info=[dict(auto_mission_id="5", number="2", team_ids="", end_time="1")])
        with _isolated_player(data) as state:
            result = handlers.dispatch(route, "42", {"auto_mission_id": 5})
            eq((result["success_number"], _achievement_count(state, "auto_mission")), (2, 2))
            ach.after_request(route, "42", {}, result)
            eq(_achievement_count(state, "auto_mission"), 2)

    for event in (None, {"mp": 10}, {"enemy_team_id": 3}):
        with (_enemy_contact_case(level_two=True) as (b, state),
              patch.object(b, "_random_event_for_spot", return_value=event)):
            b._BATTLE.update(turn_ended=0, ap=4)
            req = dict(person_id=1, from_spot_id=2, to_spot_id=1)
            reply = handlers.dispatch("Mission/teamMove", "77", req)
            eq(reply["ap"], 3)
            eq(_achievement_count(state, "teammove_random"), int(bool(event)))
            ach.after_request("Mission/teamMove", "77", req, reply)
            handlers.dispatch("Mission/teamMove", "77", req)
            eq(_achievement_count(state, "teammove_random"), int(bool(event)))
            if event == {"mp": 10}:
                eq(state.load()["explore_info"]["mp"], "10")

    for won in (False, True):
        with _enemy_contact_case(level_two=True) as (b, state):
            handlers.dispatch("Mission/startEnemyTurn", "77", {})
            req = dict(spot_id=2, if_enemy_die=won, mvp=701, current_time=123, guns=[dict(id=701, life=41)])
            if won:
                rows = ach._stc_zip_rows
                before = state.load()
                with patch.object(ach, "_stc_zip_rows", side_effect=lambda k: [] if k == 5003 else rows(k)):
                    eq("__raw_text__" in handlers.dispatch("Mission/battleFinish", "77", req), True)
                eq(state.load(), before)
            first = handlers.dispatch("Mission/battleFinish", "77", req)
            # 5003 编队 3 的起始批是第 5/6/7 行，每行 1 个单位。
            eq(_achievement_count(state, "enemy_die"), 3 if won else 0)
            b._BATTLE.clear()
            b._load_battle_state()
            again = handlers.dispatch("Mission/battleFinish", "77", req)
            eq(again, first)
            ach.after_request("Mission/battleFinish", "77", req, again)
            eq(_achievement_count(state, "enemy_die"), 3 if won else 0)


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
    """调酒仅在活动期间按对应胜场解锁，重复步骤仍回文本 1，不覆盖普通 tips。"""
    import event_control
    from handlers_impl import common
    campaigns = {}
    def tips(value):
        return handlers.index_tips("42", {"tips": value})
    with patch.object(event_control, "load_state", return_value={"campaigns": campaigns}):
        for d in ({}, {}):
            with _memory_player(d), patch("state.save") as save:
                campaigns.clear()
                tips(" item_change:1")
                eq(common._item_num(d, 8002), 0)
                campaigns["c_-32"] = "limited"
                eq(tips(["normal"]), [])
                for raw in ("item_change:0", "item_change:9", "xitem_change:1", "item_change:1x"):
                    tips(raw)
                eq(common._item_num(d, 8002), 0)
                for step in range(1, 9):
                    row = {"mission_id": str(10276 + step), "win_counter": "1" if step == 8 else "0"}
                    d.setdefault("mission_with_user_info", []).append(row)
                    blocked = tips("item_change:%d" % step)
                    eq(blocked["__raw_text__"].startswith("error:202|"), True)
                    eq(common._item_num(d, 8002), (step - 1) * 100)
                    row["win_counter"] = "2" if step == 8 else "1"
                    for _ in range(2):
                        eq(tips(" item_change:%d" % step), {"__raw_text__": "1"})
                    eq(common._item_num(d, 8002), step * 100)
                    eq(save.call_count, step)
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


def t_admin_slot_no_hardlinks():
    """外置存储拒绝硬链接时，捕获完整 ZIP，重复发布不能覆盖已有槽。"""
    import errno
    import tempfile
    import zipfile
    from pathlib import Path
    from unittest import TestCase
    import gfserver

    case = TestCase()
    with tempfile.TemporaryDirectory() as td, patch.object(gfserver, "BASE", td), \
            patch.object(gfserver, "_ADMIN_SLOT_ROOT", os.path.join(td, "saves")):
        main = Path(td, "content/player/l1.json")
        main.parent.mkdir(parents=True)
        main.write_bytes(b'{"user_info":{"id":"42"}}')
        slot = Path(gfserver._admin_slot_path("manual"))
        with patch.object(os, "link", side_effect=PermissionError(errno.EPERM, "FUSE no hardlink")) as link:
            eq(gfserver._admin_capture_slot("manual")["ok"], True)
            eq(list(slot.parent.iterdir()), [slot])
            saved = slot.read_bytes()
            with zipfile.ZipFile(slot) as archive:
                eq(archive.read("content/player/l1.json"), main.read_bytes())
            with gfserver._ADMIN_LOCK, case.assertRaises(FileExistsError):
                gfserver._publish_slot("manual", b"conflict")
            with case.assertRaises(gfserver.AdminError):
                gfserver._admin_capture_slot("manual")
            eq(link.call_count, 2)
            eq(slot.read_bytes(), saved)
        for failure in (FileExistsError("collision"), OSError(errno.EIO, "disk failure")):
            with gfserver._ADMIN_LOCK, patch.object(os, "link", side_effect=failure), \
                    case.assertRaises(type(failure)) as error:
                gfserver._publish_slot("other", b"unpublished")
            case.assertIs(error.exception, failure)
        eq(list(slot.parent.iterdir()), [slot])


def t_account_mail_owners():
    """广播信允许无主，显式档主和任务账本不能借用广播哨兵。"""
    from unittest import TestCase
    import state

    def validate(data, path="content/player/mail.json"):
        return state.validate_account_files({
            "content/player/l1.json": b'{"user_info":{"id":42}}',
            path: json.dumps(data).encode(),
        })

    case = TestCase()
    empty = (None, "", "0", 0)
    for key in ("user_id", "uid"):
        broadcast = {"type": "6", key: "0"}
        eq(validate([{"type": "6", key: v} for v in (*empty, "42", 42)]), 42)
        for bad in ("999999", 999999, True, False, [], {}, 0.0, " "):
            with case.assertRaises(state.AccountFormatError, msg=f"{key}={bad!r}"):
                validate([broadcast, {key: bad}])
        for owner in ("owner_uid", "owner_id"):
            for bad in (*empty, "999999", False):
                with case.assertRaises(state.AccountFormatError):
                    validate([{**broadcast, owner: bad}])
    for path in ("content/player/mission_reward_ledger.json", "data/daily_quest_state.json"):
        for invalid in ({"0": {}}, {"999999": {}}):
            with case.assertRaises(state.AccountFormatError):
                validate(invalid, path)
        for key in ("uid", "user_id", "owner_uid", "owner_id"):
            for bad in (*empty, "999999", False):
                with case.assertRaises(state.AccountFormatError):
                    validate({key: bad}, path)


def t_account_battle_owners():
    """仅空闲战场可保留空身份，接敌前原战局等嵌套记录也要逐项核对。"""
    from unittest import TestCase
    import state
    from handlers_impl import battle

    def validate(record):
        return state.validate_account_files({
            "content/player/l1.json": b'{"user_info":{"id":"42"}}',
            "data/battle_state.json": json.dumps(record).encode(),
        })

    case = TestCase()
    eq(validate(battle._EMPTY_BATTLE), "42")
    eq(validate(dict(battle._EMPTY_BATTLE, reset_empty=True, last_result=None)), "42")
    for path in ((), ("last_result",), ("reset_empty",), ("contact_tx",), ("contact_tx", "origin")):
        idle = dict(battle._EMPTY_BATTLE)
        row = idle
        for part in path:
            row = row.setdefault(part, {})
        for key in ("uid", "user_id", "owner_uid", "owner_id"):
            for value in (None, "", "0", 0):
                row[key] = value
                if key in ("uid", "user_id"):
                    eq(validate(idle), "42")
                else:
                    with case.assertRaises(state.AccountFormatError):
                        validate(idle)
                with case.assertRaises(state.AccountFormatError):
                    validate(dict(idle, mission_id=5))
            for bad in ("999999", 999999, True, False, [], {}, 0.0, " "):
                row[key] = bad
                with case.assertRaises(state.AccountFormatError, msg=f"{path}.{key}={bad!r}"):
                    validate(idle)
            row[key] = 42
            eq(validate(dict(idle, mission_id=5)), "42")


def t_account_official_initial():
    """只读核对外置 OfficialInitial-sanitized.gfsave.zip，直接校验未改写的成员字节。"""
    import hashlib
    import zipfile
    import state

    with open(os.environ["GF_OFFICIAL_INITIAL_ZIP"], "rb") as source:
        eq(hashlib.file_digest(source, "sha256").hexdigest(),
           "82187bbf535300d42233e9a57d516b43680edd7349da163c7f85aecaf3508b0f")
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            files = {name: archive.read(name) for name in state.ACCOUNT_FILES if name in archive.namelist()}
    rows = json.loads(files["content/player/mail.json"])
    eq(sum(row["type"] == "6" and row["user_id"] == "0" for row in rows), 29)
    eq(state.validate_account_files(files), json.loads(files["content/player/l1.json"])["user_info"]["id"])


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


# ------------------------------------------------------------------ 奖励、邮件与引导

@contextmanager
def _isolated_player(data, mails=()):
    """复用真实的 L1 锁、原子替换与邮件缓存，所有路径都指向本例的合成档。"""
    import tempfile
    from pathlib import Path
    import state
    from handlers_impl import common
    with tempfile.TemporaryDirectory(prefix="gf_player_") as folder:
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


def _targettrain_request(elapsed=12.350000381469727, score=12.35, win=1, **fields):
    # 506 演习标靶 170202，敌人是 5118 的行号，不是 5035 的敌队号。
    row = dict(statisticDataType=0, dynamicID=1, infoid=1, level=12, skinId=0, soulbond=False,
               resolutionLevel=0, advance=0, prefixName="", qualityLevel=2, rawDamageTotal=3000,
               shieldDamageTotal=0, takeDamageTotal=1, shieldTakeDamageTotal=0, defBreakTotal=0,
               maxHealth=100)
    log = dict(Timestamp=1798358400, BattleTime=elapsed, RecordType=2, isNight=False, DifficultLevel=2,
               DodgeLevel=1, ArmorLevel=1, ShieldLevel=1, ForcefieldLevel=1, ForcefieldPercent=100,
               IsLifeInfi=False, IsEnemyFullMember=False, IsDamageOn=True, enemyID=20201, fightType=1,
               fightTypeCoef="", environmentCoef="", TotalDamage=3000, TotalTakeDamage=1,
               TotalDefBreak=0, TotalTakeDamagePercent=0.01, UseFairySkill=False, StatisticData=[row])
    log.update(fields)
    return dict(mission_id=170202, score=score, is_win=win, log_data=json.dumps(log, separators=(",", ":")))


def _targettrain_call(action, body):
    return handlers.dispatch("Targettrain/" + action, "42", body)


def _targettrain_roundtrip(packet, best, qualified):
    from handlers_impl import quest
    seed = dict(user_info=dict(id="42", lv="12"))
    with _isolated_player(seed) as state, patch.object(state, "now", return_value=1798358400):
        eq(_targettrain_call("battleLog", {"mission_id": 1702}), [])
        with _no_factory_writes(state):
            eq(_targettrain_call("career", {"career_code": 10002}), [])
            eq(_targettrain_call("log", {"mission_id": 170202}), {"__raw_text__": "0"})
        with patch.object(state, "save", wraps=state.save) as save:
            eq(_targettrain_call("endBattle", packet), {})
            eq(save.call_count, 1)
        with _no_factory_writes(state):
            eq(_targettrain_call("endBattle", packet), {})
            eq(_targettrain_call("log", {"mission_id": 170202}), {"__raw_text__": best})
            row = next(r for r in quest._career_quest_rows() if r["id"] == 255)
            eq(row["type"], "targettrain_paas_2")
            eq(quest._career_actual(row, quest._career_progress_index(state.load())), qualified)


def t_targettrain_clock():
    """506 在 SaveRecordToLocal 前舍入，BattleTime 是百分秒再转 float32 的数值。"""
    for packet, best, qualified in (
            (_targettrain_request(12.34, 12.34), "12.34", 1),
            (_targettrain_request(12.34000015258789, 12.34), "12.34", 1),
            (_targettrain_request(), "12.35", 1),
            (_targettrain_request(12.119999885559082, 12.12), "12.12", 1),
            (_targettrain_request(299.989990234375, 299.99), "299.99", 1),
            (_targettrain_request(300.0, 300.0), "300.0", 1),
            (_targettrain_request(0.0, 0.0, win=0), "0", 0),
            (_targettrain_request(win=0), "0", 0),
            (_targettrain_request(IsLifeInfi=True), "0", 0),
            (_targettrain_request(IsDamageOn=False), "12.35", 0)):
        _targettrain_roundtrip(packet, best, qualified)


def t_targettrain_retry():
    """拒单和替换前故障保留本局。丢回执并发重发只落一次，旧战报不能消耗下一局。"""
    from pathlib import Path
    reject = {"__raw_text__": "error:202|靶机训练数据无效，请重新选择。"}
    valid = _targettrain_request()
    with (_isolated_player(dict(user_info=dict(id="42", lv="12"))) as state,
          patch.object(state, "now", return_value=1798358400) as clock):
        eq(_targettrain_call("battleLog", {"mission_id": 1702}), [])
        with _no_factory_writes(state):
            for packet in (dict(valid, log_data='{"RecordType":2,"DifficultLevel":2}', score=12.5),
                           _targettrain_request(12.344, 12.34), _targettrain_request(12.345, 12.35),
                           _targettrain_request(12.346, 12.35), _targettrain_request(0, 0),
                           _targettrain_request(300.00001, 300), _targettrain_request(300.01, 300.01),
                           _targettrain_request(float("inf")), _targettrain_request(float("nan")),
                           _targettrain_request(True, 1), _targettrain_request("12.35"),
                           _targettrain_request(score=12.34), _targettrain_request(score=12.350001),
                           _targettrain_request(enemyID=950002), _targettrain_request(StatisticData={}),
                           _targettrain_request(Timestamp=1798358398), _targettrain_request(Timestamp=1798358402)):
                eq(_targettrain_call("endBattle", packet), reject)
        before = state.load()
        with patch.object(Path, "replace", side_effect=OSError("target commit failed")):
            try:
                _targettrain_call("endBattle", valid)
            except OSError as exc:
                eq(str(exc), "target commit failed")
            else:
                raise AssertionError("靶机替换失败仍结算")
        eq(state.load(), before)
        with patch.object(state, "save", wraps=state.save) as save, ThreadPoolExecutor(2) as pool:
            eq(list(pool.map(lambda req: _targettrain_call("endBattle", req), [valid, valid])), [{}, {}])
            eq(save.call_count, 1)
        clock.return_value += 1
        eq(_targettrain_call("battleLog", {"mission_id": 1702}), [])
        with _no_factory_writes(state):
            eq(_targettrain_call("endBattle", valid), {})
            eq(_targettrain_call("endBattle", dict(valid, is_win=0)), reject)
        fresh = _targettrain_request(12.34, 12.34, Timestamp=1798358401)
        eq(_targettrain_call("endBattle", fresh), {})
        with _no_factory_writes(state):
            eq(_targettrain_call("endBattle", valid), reject)
            eq(_targettrain_call("log", {"mission_id": 170202}), {"__raw_text__": "12.34"})


@contextmanager
def _battlepass_shop(gem=100, *, expired="0"):
    from handlers_impl import shop
    data = dict(user_info={"gem": str(gem)}, battlepass_pt_item={"10606": "60"},
                battlepass_with_user=[dict(battlepass_id="45", free_bonus="", paid_bonus="",
                                           extra_bonus="0", is_expired=expired)])
    with patch.dict(os.environ, GF_BP_NOW="2026-12-24 12:00:00"), _isolated_player(data) as state:
        path = state.L1_FILE.with_name("battlepass.json")
        # 只在此模拟旧版价格来源，旧实现必须在同一组输入上失败。
        with patch.object(shop, "BP_PRICE_FILE", path, create=True):
            yield state, path


def _pass_request(kind, param, season=45):
    return handlers.dispatch("Battlepass/getBonus", "42",
                             dict(battlepass_id=season, type=kind, param=param))


def t_battlepass_fixed_price():
    """两按钮都标 30。旧版价格文件即使异常，也只能扣一次 30 钻。"""
    for raw in (None, "{", "[]", "null", "{}",
                *(json.dumps({"price_gem": p}) for p in
                  (50, 0, -1, False, True, 1.6, "50", 2**31))):
        with _battlepass_shop() as (state, path), patch.object(state, "save", wraps=state.save) as save:
            if raw is not None:
                path.write_text(raw, encoding="utf8")
            eq(handlers.bp_price(), 30, raw)
            reply = _pass_request(99, 1)
            eq(reply, {"bonus": {}, "battlepass_id": 45, "unlock_items": [140089, 140090],
                  "gf_wallet_revision": 1, "gf_bp": {"battlepass_id": 45, "gem": 70, "purchased": 1}}, raw)
            eq(all(type(v) is int for v in reply["gf_bp"].values()), True)
            saved = state.load()
            eq(saved["user_info"]["gem"], "70")
            eq([handlers._item_num(saved, i) for i in (140085, 140089, 140090)], [0, 1, 1])
            eq(saved["battlepass_with_user"], [dict(battlepass_id="45", free_bonus="", paid_bonus="",
                                                    extra_bonus="1", is_expired="0")])
            eq(saved["battlepass_pt_item"], {"10606": "60"})
            eq(save.call_count, 1)


def t_battlepass_purchase_guard():
    """缺期、过期、关闭、余额不足或误用回执参数时连空写都不允许。"""
    import event_control
    from handlers_impl import shop
    denied = {"status": 0}
    with _battlepass_shop() as (state, path), _no_factory_writes(state):
        for value in (None, True, False, "1", 1.0, -1, 2, 30, 2**31, {}, []):
            eq(_pass_request(99, value), denied)
        for season in (None, True, False, "45", 45.0, 0, -1, 44, 46, 2**31, [], {}):
            eq(_pass_request(99, 1, season), denied)
        for req in (dict(type=99, param=1), dict(type=99, battlepass_id=45),
                    dict(type=True, param=1, battlepass_id=45),
                    dict(type=99.0, param=1, battlepass_id=45),
                    dict(type="99", param=1, battlepass_id=45),
                    dict(type=99.1, param=1, battlepass_id=45)):
            eq(handlers.dispatch("Battlepass/getBonus", "42", req), denied)
        with patch.object(event_control, "battlepass_override", return_value="off"):
            eq(_pass_request(99, 1), denied)
        # 选期允许空档取最近一期；购买必须是真正生效的那一期。
        cfg = {"45": dict(id=45, start="2026-11-23 00:00:00", end="2026-12-27 23:59:59")}
        with patch.object(shop, "battlepass_rewards", return_value=cfg):
            for when in ("2026-11-22 23:59:59", "2026-12-28 00:00:00"):
                with patch.dict(os.environ, GF_BP_NOW=when):
                    eq(_pass_request(99, 1), denied)
        with patch.object(shop, "BP_REWARD_FILE", path.with_name("missing.json")):
            eq(_pass_request(99, 1), denied)
    for gem, expired in ((29, "0"), (100, "1"), ("bad", "0"), (2**31, "0")):
        with _battlepass_shop(gem, expired=expired) as (state, _), _no_factory_writes(state):
            eq(_pass_request(99, 1), denied)
    # 活动管理手动开启会同步重写客户端的 5187 时间窗，保留有效覆盖。
    with (_battlepass_shop() as (state, _), patch.dict(os.environ, GF_BP_NOW="2026-12-28 00:00:00"),
          patch.object(event_control, "battlepass_override", return_value=45)):
        eq(_pass_request(99, 0), {"bonus": {}})
        eq(state.load()["user_info"]["gem"], "70")


def t_battlepass_purchase_replay():
    """两个按钮竞争、丢回包与跨秒重试仅保存一次，付费与免费领取仍各自结算。"""
    from threading import Barrier
    ready = Barrier(4, timeout=10)

    def buy(_):
        ready.wait()
        return _pass_request(99, 1)

    with _battlepass_shop(30) as (state, _), patch.object(state, "save", wraps=state.save) as save:
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(buy, range(4)))
        first = {"bonus": {}, "battlepass_id": 45, "unlock_items": [140089, 140090],
                  "gf_wallet_revision": 1, "gf_bp": {"battlepass_id": 45, "gem": 0, "purchased": 1}}
        replay = {"bonus": {}, "battlepass_id": 45, "unlock_items": [140089, 140090],
                  "gf_wallet_revision": 1, "gf_bp": {"battlepass_id": 45, "gem": 0, "purchased": 0}}
        eq(replies.count(first), 1)
        eq(replies.count(replay), 3)
        eq(save.call_count, 1)
        saved = state.load()
        eq(saved["user_info"]["gem"], "0")
        eq([handlers._item_num(saved, i) for i in (140085, 140089, 140090)], [0, 1, 1])
        eq(saved["battlepass_with_user"][0]["extra_bonus"], "1")
        with patch.dict(os.environ, GF_BP_NOW="2026-12-25 12:00:00"), _no_factory_writes(state):
            eq(_pass_request(99, 1), replay)
            eq(_pass_request(99, 0), {"bonus": {}})
        eq(_pass_request(1, 1), {"bonus": {"1": ["1:110001"]}})
        eq(_pass_request(2, 1), {"bonus": {"1": ["1:120001"]}})
        eq(_pass_request(1, 1), {"bonus": {}})
        eq(_pass_request(2, 1), {"bonus": {}})
        saved = state.load()
        eq(saved["gift_with_user_info"], [{"item_id": "200001", "number": "220"}])
        eq(saved["user_info"]["coin1"], "100")
        eq(saved["battlepass_with_user"][0]["paid_bonus"], "1")
        eq(saved["battlepass_with_user"][0]["free_bonus"], "1")


def t_battlepass_purchase_failure():
    """替换前失败不得扣款。替换后丢回执必须可按已购状态恢复。"""
    from pathlib import Path
    with _battlepass_shop() as (state, _):
        before = state.load()
        with patch.object(Path, "replace", side_effect=OSError("replace failed")) as replace:
            try:
                _pass_request(99, 1)
            except OSError as exc:
                eq(str(exc), "replace failed")
            else:
                raise AssertionError("替换失败却回成功")
        eq(replace.call_count, 1)
        eq(state.load(), before)
        eq(state.L1_LOG.exists(), False)
        eq(_pass_request(99, 0), {"bonus": {}})
        with _no_factory_writes(state):
            eq(_pass_request(99, 1),
               {"bonus": {}, "battlepass_id": 45, "unlock_items": [140089, 140090],
                  "gf_wallet_revision": 1, "gf_bp": {"battlepass_id": 45, "gem": 70, "purchased": 0}})
        saved = state.load()
        eq(saved["user_info"]["gem"], "70")
        eq([handlers._item_num(saved, i) for i in (140085, 140089, 140090)], [0, 1, 1])
        eq(saved["battlepass_with_user"][0]["extra_bonus"], "1")


def t_battlepass_delta():
    """协议一键领只返回本次发放的奖包，单领重试不携带等级键。"""
    data = dict(user_info={"gem": "100"}, battlepass_pt_item={"10606": "60"},
                battlepass_with_user=[dict(battlepass_id="45", free_bonus="", paid_bonus="",
                                           extra_bonus="0", is_expired="0")])
    with patch.dict(os.environ, GF_BP_NOW="2026-12-24 12:00:00"), _isolated_player(data) as state:
        def claim():
            return handlers.dispatch("Battlepass/getAllBonus", "42", {"battlepass_id": 45})
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: claim(), range(2)))
        full, empty = sorted(replies, key=lambda r: len(r["free_bonus"]), reverse=True)
        eq(full["free_bonus"], {"1": {"gift": "200001-40"}, "3": {"item_ids": "506-40"}})
        eq(full["paid_bonus"], {})
        eq(empty, dict(full, free_bonus={}))
        saved = state.load()
        eq(saved["gift_with_user_info"], [{"item_id": "200001", "number": "40"}])
        eq(saved["battlepass_with_user"][0]["free_bonus"], "1,3")
        for kind in (1, 2):
            req = dict(type=kind, param=1, battlepass_id=45)
            eq(handlers.dispatch("Battlepass/getBonus", "42", req), {"bonus": {}})
        eq(claim(), empty)
        eq(state.load(), saved)


def t_battlepass_mixed():
    """5079 奖包 120025 同时含道具和礼物，七列投影会丢礼物。"""
    data = dict(user_info={"gem": "100"}, battlepass_pt_item={"10606": "720"},
                battlepass_with_user=[dict(battlepass_id="1", free_bonus="", paid_bonus="",
                                           extra_bonus="1", is_expired="0")])
    with patch.dict(os.environ, GF_BP_NOW="2022-09-04 12:00:00"), _isolated_player(data) as state:
        req = {"battlepass_id": 1}
        reply = handlers.dispatch("Battlepass/getAllBonus", "42", req)
        eq(reply["paid_bonus"]["25"], {"item_ids": "41-30", "gift": "30001-1"})
        saved = state.load()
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


def t_skin_gift_settlement():
    """506 装扮单件结算，实际增量、指定实例、真实重复与旁路拒单。"""
    data = dict(user_info={"id": "42"}, furniture_id_seq=30, skin_with_user_info={},
                gun_with_user_info=[dict(id="8", gun_id="390", favor="500000"),
                                    dict(id="9", gun_id="390", favor="980000", favor_toplimit="2000000")],
                sangvis_with_user_info=[dict(id="7", favor="500000")],
                gift_with_user_info=[dict(item_id="8502", number="2")])
    req = dict(item_id=8502, gun_with_user_id=9, num=1)
    failed = "装扮赠送失败，请检查赠送对象和礼物库存。"
    ordinary = "赠送失败，请检查目标的好感、经验上限和礼物数量。"
    with _isolated_player(data) as state:
        with _no_factory_writes(state):
            for bad in (dict(req, num=2), dict(req, num=None), dict(req, gun_with_user_id=390)):
                _gateway_request(state, "Dorm/skinToGun", bad, failed)
            _gateway_request(state, "Dorm/skinToNpc", dict(item_id=8502, npc_id=1, num=1), failed)
            _gateway_request(state, "Dorm/giftToGun", req, ordinary)
            _gateway_request(state, "Dorm/giftToSangvis", dict(item_id=8502, sangvis_with_user_id=7, num=1), ordinary)
        ids = []
        for gain, cards in ((20000, 0), (0, 1)):
            resp = _gateway_request(state, "Dorm/skinToGun", req)
            saved = state.load()
            eq((type(resp["skin_add_favor"]), resp["skin_add_favor"], resp["add_favor"]), (int, gain, gain))
            eq(resp["all_favorup_gun"], [dict(gun_with_user_id=9, favor_afteradd=1000000)])
            eq(resp["gf_gift_after"]["favor"], 1000000)
            eq([g["favor"] for g in saved["gun_with_user_info"]], ["500000", "1000000"])
            eq((saved["gift_with_user_info"][0]["number"], handlers._item_num(saved, 43)), (str(1 - cards), cards))
            eq(saved["skin_with_user_info"]["8502"]["skin_id"], "8502")
            eq(resp["furniture_id"], 38502)
            ids.append(resp["dorm_with_user_id"])
            eq(saved["furniture_id_seq"], ids[-1])
            eq(saved["furniture_with_user_info"],
               [dict(id=str(i), furniture_id="38502", dorm="0", x=-1, y=-1) for i in ids])
            eq(saved["furniture_collect_info"], [{"furniture_id": "38502"}])
            eq((_achievement_count(state, "different_skin"), _achievement_count(state, "favor100_gun")), (1, 1))
        eq(ids[1] > ids[0] > 30, True)
        eq(saved["user_info"]["blackCardExchange"], "1")
        with _no_factory_writes(state):
            _gateway_request(state, "Dorm/skinToGun", req, failed)


def t_kalina_skin():
    """格琳娜换装只改穿着，等级解锁不能覆盖玩家的选择。"""
    action = "Dorm/changeSkin"
    name = "kalina_with_user_info"
    data = dict(user_info={"id": "42"}, user_record={},
                kalina_with_user_info=dict(level="5", favor="1050", skin="0"),
                skin_with_user_info={str(i): dict(skin_id=str(i)) for i in (205, 210)},
                gun_with_user_info=[dict(id="9", gun_id="390", skin="8502")])
    req = dict(gun_with_user_id="-1", skin_id=205)
    with _isolated_player(data) as state:
        with _no_factory_writes(state):
            for bad in (201, 206, 210, -1, None, True, 0.0, " 0"):
                _gateway_request(state, action, dict(req, skin_id=bad), "请选择已解锁的格琳娜装扮。")
        _gateway_request(state, action, req, ack=True)
        eq(state.load()[name]["skin"], "205")
        eq(_gateway_request(state, "Dorm/kalinaFavorUpLevel", {}), {"level": 6})
        eq(state.load()[name]["skin"], "205")
        for sid in ("201", 0):
            _gateway_request(state, action, dict(req, skin_id=sid), ack=True)
            eq(state.load()[name]["skin"], str(sid))
        for key in ("gun_with_user_info", "skin_with_user_info"):
            eq(state.load()[key], data[key])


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
    """两个引导路由只能按位推进，拒绝批量填满，仅放行最后一步，旧档保留尾部。"""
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
    # 固定活动时刻、定向未中及普通池轮盘，保留真实保底、抽取、锁与文件替换。
    with (_isolated_player(data) as state, patch.object(state, "now", return_value=1798134753),
          patch("random.randrange", return_value=9999), patch("random.random", return_value=0.0)):
        yield state


def _factory_request(state, action, req, error=""):
    return _gateway_request(state, "Gun/" + action, req, error)


def _gateway_request(state, action, req, error="", *, ack=False, raw=None):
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
        path = "/index.php/1000" + (action if "/" in action else "/" + action)
        code, body, ctype = h.serve_gateway(path, {}, form.encode())
    eq(code, 200)
    eq(any("achievement after_request failed" in str(c) for c in log.call_args_list), False)
    if raw is not None:
        eq((ctype, body), ("text/plain", raw), action)
        return
    if error:
        eq(body.startswith("#"), False, action + " 拒单误回成功信封")
        eq(body.startswith("error:"), True, action + " 拒单误回 ACK")
        expected = "error:1|" + error + "\n" if action == "Gun/combineGun" else "error:202|" + error
        eq((ctype, body), ("text/plain", expected), action)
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


def t_chip_strengthen_cost():
    """负数曾反向加道具。两项投入先整单校验，拒单不写档也不写变更日志。"""
    from handlers_impl import shop
    d = _player()
    d["chip_with_user_info"] = {"11010": dict(chip_id="11010", chip_exp="0", chip_level="1")}
    d["item_with_user_info"] = [dict(item_id="14", number="10"), dict(item_id="15", number="2")]
    route = "Chip/strengthen"
    # 506 单材料强化时，另一项会显式发 0。未用道具无需库存，也不能查扣。
    for n14, n15, item, exp in ((1, 0, 14, 10), (0, 1, 15, 100)):
        seed = dict(d, item_with_user_info=[dict(item_id=str(item), number="1")])
        with (_isolated_player(seed) as state,
              patch.object(shop, "_item_num", wraps=shop._item_num) as balance,
              patch.object(state, "add_item", wraps=state.add_item) as debit):
            req = dict(chip_id=11010, item_14_num=n14, item_15_num=n15)
            out = _gateway_request(state, route, req)
            eq([c.args[1:] for c in balance.call_args_list], [(item,)])
            eq([c.args[1:] for c in debit.call_args_list], [(item, -1)])
            saved = state.load()
            eq(saved["item_with_user_info"], [dict(item_id=str(item), number="0")])
            eq(out["item_with_user_info"], saved["item_with_user_info"])
            eq(out["chip_with_user_info"], saved["chip_with_user_info"])
            eq((out["chip_add_exp"], saved["chip_with_user_info"]["11010"]["chip_exp"]), (exp, str(exp)))
    with _isolated_player(d) as state:
        with _no_factory_writes(state):
            _gateway_request(state, route, {}, "芯片或强化材料无效。")
        for bad in (dict(item_14_num=-1), dict(item_15_num=-2), {}, dict(item_14_num=0),
                    dict(item_15_num=0), dict(item_14_num=0, item_15_num=0), dict(item_15_num=True),
                    dict(item_14_num=1, item_15_num=False), dict(item_14_num=0.0, item_15_num=1),
                    dict(item_14_num="0", item_15_num=1), dict(item_14_num=2147483648),
                    dict(item_14_num=1.5), dict(item_14_num="2"),
                    dict(item_14_num=11), dict(item_14_num=1, item_15_num=3),
                    dict(item_14_num=1, item_15_num=-1), dict(item_15_num=2**40),
                    dict(chip_id=False, item_14_num=1), dict(chip_id=7, item_14_num=1)):
            with _no_factory_writes(state):
                _gateway_request(state, route, dict({"chip_id": 11010}, **bad), "芯片或强化材料无效。")
        out = _gateway_request(state, route, dict(chip_id=11010, item_14_num=10, item_15_num=2))
        saved = state.load()
        eq([handlers._item_num(saved, k) for k in (14, 15)], [0, 0])
        eq(out["item_with_user_info"], saved["item_with_user_info"])
        eq(out["chip_with_user_info"], saved["chip_with_user_info"])
        eq((out["chip_add_exp"], out["chips"][0]["chip_exp"], out["chips"][0]["chip_level"]),
           (300, "300", "4"))
        with _no_factory_writes(state):
            _gateway_request(state, route, dict(chip_id=11010, item_15_num=1), "芯片或强化材料无效。")


def t_squad_chip_materials():
    """锁片、占用、重复、缺片或道具不足时连同合法材料一起保留。"""
    d = _player()
    chips = d["chip_with_user_info"] = {
        str(i): dict(chip_id=str(i), is_locked="0", chip_level="1", chip_exp="0")
        for i in range(1, 9)}
    chips["2"]["is_locked"] = "1"
    chips["4"]["squad_with_user_id"] = "9"
    chips["6"]["squad_id"] = "1"
    d["squad_with_user_info"] = {"9": dict(squad_id="1", chip_ids=[7]),
                                 "10": dict(squad_id="2", chips=[dict(chip_with_user_id="8")])}
    d["item_with_user_info"] = [dict(item_id="16", number="3")]
    route = "Squad/SquadChipStrengthen"
    with _isolated_player(d) as state:
        for bad in ([2], [3, 4], [6], [7], [8], [3, "3"], [1], [3, 1], [99], [3, 99], [3, 2],
                    [], [True], [3.0], [0], [-1]):
            with _no_factory_writes(state):
                _gateway_request(state, route, dict(chip_with_user_id=1, foods=bad), "重装芯片或强化材料无效。")
        req = dict(chip_with_user_id=1, foods=[3, "5"])
        for cost in (4, -1, True, 1.5):
            with _no_factory_writes(state):
                _gateway_request(state, route, dict(req, cost_item16_num=cost), "重装芯片或强化材料无效。")
        with _no_factory_writes(state):
            _gateway_request(state, route, dict(req, is_cost_item16=True), "重装芯片或强化材料无效。")
        out = _gateway_request(state, route, dict(req, is_cost_item16=True, cost_item16_num=2))
        saved = state.load()
        eq((out["foods"], out["is_cost_item16"], out["cost_item16_num"]), (["3", "5"], True, 2))
        eq(handlers._item_num(saved, 16), 1)
        eq(out["item_with_user_info"], saved["item_with_user_info"])
        eq(out["chip_with_user_info"], saved["chip_with_user_info"])
        eq(sorted(out["chip_with_user_info"]), ["1", "2", "4", "6", "7", "8"])
        eq(out["lock_chips"], ["2"])
        target = out["chip_with_user_info"]["1"]
        # 3、5 异色，(100 + 300) × 0.8，目标 1 的倍率为 1。
        eq((target["chip_exp"], target["chip_level"], out["chip_add_exp"]), ("320", "4", 320))
        eq(saved["_career_quests"]["events"]["squad_eat_chip_num"], 2)
        eq(saved["quest_progress"]["daily"]["squad_eat_chip"], 1)
        with _no_factory_writes(state):
            _gateway_request(state, route, req, "重装芯片或强化材料无效。")


def t_save_commit_boundary():
    """仅变更日志故障可以降级。真正写入或替换失败仍抛出，旧档不变。"""
    import io
    from pathlib import Path
    from unittest.mock import mock_open

    with _isolated_player(_player()) as state:
        original = Path.open
        log = mock_open()

        def open_path(path, *args, **kwargs):
            if path == state.L1_LOG:
                return log(*args, **kwargs)
            return original(path, *args, **kwargs)

        def charge(data):
            state.add_res(data, core=-1)
            return data["user_info"]["core"]

        d = state.load()
        d["user_info"]["core"] = "3"
        with patch.object(Path, "open", open_path), patch.object(sys, "stderr", io.StringIO()) as err:
            log.side_effect = PermissionError("append")
            eq(state.save(d, "save"), None)
            eq(state.load(), d)
            log.side_effect = None
            log.return_value.write.side_effect = OSError("write")
            eq(state.mutate(charge, "charge"), "2")
            eq(state.load()["user_info"]["core"], "2")
            eq(len(err.getvalue().splitlines()), 2, "两次日志失败均须警告")
        before = state.L1_FILE.read_bytes()
        for method in ("write_text", "replace"):
            state.L1_TMP.write_bytes(b"partial")
            with patch.object(Path, method, side_effect=PermissionError(method)):
                try:
                    state.mutate(charge, "refused")
                except PermissionError as exc:
                    eq(str(exc), method)
                else:
                    raise AssertionError(method + " 未传播提交失败")
            eq(state.L1_FILE.read_bytes(), before)
            eq(state.L1_TMP.exists(), False)
            eq(state.L1_LOG.exists(), False)


def t_operation_due_by_team():
    """同任务两队不能按首行猜。部分领取保留剩余秒数，重发不多发一轮。"""
    d = _player()
    d["gun_with_user_info"] = [dict(id="1", gun_id="2", team_id="2")]
    d["explore_info"] = {k: "5000" for k in ("mp", "ammo", "mre", "part")}
    start, finish, abort = ("Operation/" + a + "Operation" for a in ("start", "finish", "abort"))
    t0 = 1798044364
    one = [{"item_id": "0", "big_success": 0}]
    team = dict(operation_id=5, team_id=2)
    with _isolated_player(d) as state, patch.object(state, "now", return_value=t0) as now:
        def wallets(delta):
            saved = state.load()
            for name in ("user_info", "explore_info"):
                eq([int(saved[name][k]) for k in state.WALLET_KEYS],
                   [5000 + delta * n for n in (10, 30, 15, 0)], name)

        first = _gateway_request(state, start, dict(operation_id=5, team_id=1, exec_num=3))
        other = first["operation_act_info"][0]
        second = _gateway_request(state, start, dict(team, exec_num=2))
        row = second["operation_act_info"][1]
        with _no_factory_writes(state):
            eq(_gateway_request(state, finish, team), [], "同秒未到期")
            now.return_value += 899
            eq(_gateway_request(state, finish, team), [])
            _gateway_request(state, start, dict(team, exec_num=1), "梯队已在执行后勤。")
        now.return_value = t0 + 937
        with _no_factory_writes(state):
            for route in (finish, abort):
                for req in (dict(operation_id=5), dict(team, team_id=3),
                            dict(team, operation_act_id=other["id"]), dict(team, team_id=False)):
                    eq(_gateway_request(state, route, req), [])
        eq(_gateway_request(state, finish, team), one)
        wallets(1)
        saved = state.load()
        eq(saved["operation_act_info"], [other, dict(row, start_time=str(t0 + 900), exec_num="1")])
        eq(saved["_career_quests"]["events"]["operation_5"], 1)
        with _no_factory_writes(state):
            eq(_gateway_request(state, finish, team), [])
            now.return_value = t0 + 1799
            eq(_gateway_request(state, finish, team), [])
        now.return_value += 1
        eq(_gateway_request(state, finish, dict(operation_id=5, operation_act_id=row["id"])), one)
        wallets(2)
        saved = state.load()
        eq(saved["operation_act_info"], [other])
        eq(saved["_career_quests"]["events"]["operation_5"], 2)
        eq(saved["quest_progress"]["daily"]["operation"], 1)
        with _no_factory_writes(state):
            eq(_gateway_request(state, finish, team), [])
            eq(_gateway_request(state, abort, team), [])
        prev = _gateway_request(state, start, team)["operation_act_info"][-1]
        eq(_gateway_request(state, abort, team), [])
        eq(state.load()["operation_act_info"], [other])
        wallets(2)
        # 同秒中止又派遣：旧实例的迟到请求不能清掉新一轮。
        _gateway_request(state, start, team)
        with _no_factory_writes(state):
            eq(_gateway_request(state, abort, dict(team, operation_act_id=prev["id"])), [])
        eq(_gateway_request(state, abort, team), [])
        eq(_gateway_request(state, abort, dict(operation_id=5)), [])
        wallets(4)
        eq(state.load()["operation_act_info"], [])
        eq(state.load()["quest_progress"]["daily"]["operation"], 1)


def t_establish_gun_due():
    """101 室与普通收枪共用到点判断。混槽不提前收，快造标志不能绕过。"""
    d = _player()
    now = 1798044364
    d["outhouse_establish_info"] = [
        dict(establish_type="101", room_id=k, build_tmp_data="slot" + k) for k in ("1", "2")]
    fresh = dict(build_slot="1", gun_id="1", start_time=str(now))
    d["develop_act_info"] = [fresh, dict(build_slot="2", gun_id="2", start_time=str(now - 1200))]
    d["_build_pending"] = {"1": 1, "2": 2}
    route = "Outhouse/establish_build_finish"
    req = dict(establish_type=101, is_quick=False)
    with _isolated_player(d) as state, patch.object(state, "now", return_value=now) as clock:
        out = _gateway_request(state, route, req)
        eq(out["EstablishBuild"]["gun_id"], [2])
        saved = state.load()
        eq(saved["develop_act_info"], [fresh])
        eq(saved["_build_pending"], {"1": 1})
        eq([g["gun_id"] for g in saved["gun_with_user_info"]], ["2"])
        rooms = saved["outhouse_establish_info"]
        eq([r["build_tmp_data"] for r in rooms], ["slot1", None])
        eq((rooms[0]["build_num"], rooms[0]["build_starttime"]), ("1", str(now)))
        eq(out["outhouse_establish_info"], rooms[:1])
        with _no_factory_writes(state):
            for quick in (False, True):
                _gateway_request(state, route, dict(req, is_quick=quick), "暂无已完成的人形建造。")
        clock.return_value += 3000
        eq(_gateway_request(state, route, req)["EstablishBuild"]["gun_id"], [1])
        eq(state.load()["develop_act_info"], [])
        eq(handlers._item_num(state.load(), 3), 5)
        with _no_factory_writes(state):
            _gateway_request(state, route, req, "暂无已完成的人形建造。")

    # 101 也可能只有一行设施，导入的另一个槽只有 act、没有 pending。
    d["outhouse_establish_info"] = d["outhouse_establish_info"][:1]
    d["develop_act_info"][1]["start_time"] = "0"
    del d["_build_pending"]["2"]
    with _isolated_player(d) as state, patch.object(state, "now", return_value=now):
        with _no_factory_writes(state):
            _gateway_request(state, route, dict(req, build_slot=1), "暂无已完成的人形建造。")
        eq(_gateway_request(state, route, req)["EstablishBuild"]["gun_id"], [2])
        eq(state.load()["develop_act_info"], [fresh])

    # 旧行若只有计时、产物只在 pending，不能以 gun_id=0 查出零时长。
    d["develop_act_info"] = [dict(build_slot="1", start_time=str(now))]
    with _isolated_player(d) as state, patch.object(state, "now", return_value=now) as clock:
        with _no_factory_writes(state):
            _gateway_request(state, route, req, "暂无已完成的人形建造。")
        clock.return_value += 3000
        eq(_gateway_request(state, route, req)["EstablishBuild"]["gun_id"], [1])


def t_combine_and_upgrade_reject():
    """CheckONE 成功会改本地库存。扩编或设施前置拒单必须早于提交和成功回调。"""
    d = _player()
    d["user_info"].update(core="0", coin1="74")
    d["gun_with_user_info"] = [dict(id="1", gun_id="2", number="1", gun_level="10"),
                               dict(id="2", gun_id="2", number="1", gun_level="9")]
    d["outhouse_establish_info"] = [dict(establish_type="101", establish_id="10101", establish_lv="1")]
    upgrade = "Outhouse/establish_upgrade"
    req = dict(establish_type=101)
    with _isolated_player(d) as state:
        with _no_factory_writes(state):
            for gun, msg in ((99, "扩编失败，请重新选择人形"), (1, "替代核心不足"), (2, "人形等级不足")):
                _gateway_request(state, "Gun/combineGun", dict(gun_with_user_id=gun, combine=[]), msg)
        with _no_factory_writes(state):
            _gateway_request(state, upgrade, req, "设施升级前置条件不足。")
        d["outhouse_establish_info"].extend([dict(establish_type=k, establish_lv="1") for k in ("102", "103")])
        state.save(d)
        with _no_factory_writes(state):
            for route in (upgrade, "EstablishUpgradeStart"):
                _gateway_request(state, route, req, "电池不足。")
        d["user_info"].update(core="1", coin1="75")
        state.save(d)
        _gateway_request(state, "Gun/combineGun", dict(gun_with_user_id=1, combine=[]), ack=True)
        _gateway_request(state, upgrade, req, ack=True)
        saved = state.load()
        eq(saved["gun_with_user_info"][0]["number"], "2")
        eq([saved["user_info"][k] for k in ("core", "coin1")], ["0", "0"])
        eq(saved["outhouse_establish_info"][0]["upgrade_establish_id"], "10102")
        with _no_factory_writes(state):
            _gateway_request(state, upgrade, req, "设施当前无法升级。")

    # 同名副本抵扣核心，装备解绑回仓。锁定或在队的材料不能被吃掉。
    material = d["gun_with_user_info"][1]
    material.update(equip1="7", is_locked="1")
    d["equip_with_user_info"] = {"7": dict(gun_with_user_id="2", is_locked="1")}
    combine = dict(gun_with_user_id=1, combine=[2])
    with _isolated_player(d) as state:
        for lock, team in (("1", "0"), ("0", "1")):
            material.update(is_locked=lock, team_id=team)
            state.save(d)
            with _no_factory_writes(state):
                _gateway_request(state, "Gun/combineGun", combine, "扩编材料已变化")
        material["team_id"] = "0"
        state.save(d)
        _gateway_request(state, "Gun/combineGun", combine, ack=True)
        saved = state.load()
        eq(saved["user_info"]["core"], "1")
        eq([g["id"] for g in saved["gun_with_user_info"]], ["1"])
        eq(saved["equip_with_user_info"]["7"], dict(gun_with_user_id="0", is_locked="1"))


def t_card_ownership():
    """5070 外观 ID、种类与对应道具须同时匹配。不能先给合法字段记进度。"""
    from handlers_impl import index
    d = _player()
    d["item_with_user_info"] = [dict(item_id=str(k), number="1") for k in (1001, 1021, 1083, 200001)]
    d["item_with_user_info"].append(dict(item_id="1022", number="0"))
    route = "Friend/setCard"
    owned = dict(headpic_id=1, card_id=21, homebg_id=83, frame_id=100001)
    with _isolated_player(d) as state:
        rows = index._stc_zip_rows(5070)
        eq(len(rows), 1823)
        eq(all(type(r[1]) is int and r[1] > 0 for r in rows), True, "5070 新增非正解锁道具须复核")
        items = {(r[0], r[2]): r[1] for r in rows}
        eq(items.get((999999, 4)), None)
        eq(items[(22, 2)], 1022)
        with _no_factory_writes(state), patch.object(index, "_rb_tick", wraps=index._rb_tick) as tick:
            for bad in (dict(card_id=-1), {}, dict(card_id=None), dict(headpic_id=True),
                        dict(card_id=21.0), dict(card_id="21"), dict(frame_id="1.5"), dict(homebg_id=-1),
                        dict(card_id=2**40), dict(frame_id=999999), dict(headpic_id=2),
                        dict(card_id=22), dict(card_id=1), dict(card=21, id=22),
                        dict(owned, frame_id=100002), dict(owned, frame_id=999999)):
                _gateway_request(state, route, bad, "名片外观无效或未拥有。")
            tick.assert_not_called()
        _gateway_request(state, route, owned, ack=True)
        eq(state.load()["user_friend_info"], {k: str(v) for k, v in owned.items()})
        _gateway_request(state, route, owned, ack=True)
        _gateway_request(state, route, dict.fromkeys(owned, 0), ack=True)
        saved = state.load()
        eq(saved["user_friend_info"], dict.fromkeys(owned, "0"))
        events = saved["_career_quests"]["events"]
        eq([events[k] for k in ("friend_card_change", "friend_headpic_change")], [1, 1])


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


def t_friend_ack_and_guide():
    """506 申请操作须过 CheckONE。首页和列表仍走 JSON，教学 75 只在提交后生效。"""
    from handlers_impl import index
    course = [0] * 221
    course[12] = 1
    data = dict(user_info=dict(id="42"), guide_info=dict(guide=json.dumps(dict(course=course))))
    with _isolated_player(data) as state:
        # 506 用整数 f_userid，收到的申请为 FriendType.BeAppliedStranger。单机只确认收件。
        with _no_factory_writes(state):
            for action, req in (("add", {"f_userid": 810000007, "type": 4}),
                                ("refuse", {"f_userid": 810000008}), ("refuseall", {})):
                _gateway_request(state, "Friend/" + action, req, ack=True)
        for action in ("applylist", "messagelist"):
            eq(_gateway_request(state, "Friend/" + action, {})["list"], [])
        home = _gateway_request(state, "Index/home", {})
        eq((home["friend_messagelist"], home["friend_applylist"]), ([], []))
        eq(json.loads(state.load()["guide_info"]["guide"])["course"], course)
        course[75] = 1
        req = {"guide": json.dumps({"course": course})}
        with patch.object(state, "save", wraps=state.save) as save:
            for _ in range(2):
                reply = handlers.dispatch("Index/guide", "42", req)
                eq(json.loads(reply["guide"])["course"], course)
            eq(save.call_count, 1)
        login = index._login_public_data(state.L1_FILE.read_text("utf8"))
        eq(json.loads(login["guide_info"]["guide"])["course"], course)


def t_profile_ack_and_rename():
    """名片六端点返回 CheckONE，改名卡只在成功时扣一次。"""
    adjutant = {"single": [{"target_id": "390", "skin_id": "11501"}], "combined": []}
    for old in (None, {"uid": "42", "other": 7}):
        with _isolated_player(dict(user_info=dict(id="42"), user_game_setting=old,
                                   user_adjutant_multi=adjutant)) as state:
            for settings in ({"sound": 0}, {"sound": 1}):
                _gateway_request(state, "Index/gameSetting", {"settings": settings}, ack=True)
                saved = state.load()
                eq(saved["user_adjutant_multi"], adjutant)
                eq(saved["user_game_setting"]["uid"], "42")
                eq(json.loads(saved["user_game_setting"]["settings"]), settings)
                if old:
                    eq(saved["user_game_setting"]["other"], 7)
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
        eq(saved["user_friend_info"]["team_info"][0]["gun_with_user_id"], "9")
        eq([saved[k]["name"] for k in ("user_info", "user_friend_info")], ["New", "New"])
        with _no_factory_writes(state):
            _gateway_request(state, "Index/modName", dict(new_name="Again"), "改名卡不足。")
            _gateway_request(state, "Friend/setTeam", dict(team_id=2, group_id=0), "请选择有效的梯队和展示位。")


def t_blackcard_and_draw_reject():
    """黑卡先入礼物，赠送后才解锁。待送及已拥有时重发都不扣片、不挤占其它行号。"""
    from handlers_impl import social
    d = dict(user_info=dict(id="42"), blackcard_granted=1, skin_with_user_info=[],
             gun_with_user_info=[dict(id="8", gun_id="20", favor="500000"),
                                 dict(id="9", gun_id="26", favor="500000")],
             item_with_user_info=[dict(item_id="54", number="100")])
    with _isolated_player(d) as state:
        def stock():
            return {p["item_id"]: p["id"] for p in social._gasha_pools()[1]
                    if p["pool"] == "1" and p["item_type"] == 2}
        ids = stock()
        eq(list(ids)[:2], [2, 3])
        for sid, gun, pieces, poster in ((2, 8, 70, 30002), (3, 9, 40, 30003)):
            request = {"id": ids[sid]}
            _gateway_request(state, "Dorm/black_exchange", request)
            saved = state.load()
            eq(handlers._item_num(saved, 54), pieces)
            eq(str(sid) in saved["skin_with_user_info"], False)
            eq([g["number"] for g in saved["gift_with_user_info"] if str(g["item_id"]) == str(sid)], ["1"])
            expected = {k: v for k, v in ids.items() if k not in (2, sid)}
            eq(stock(), expected)
            with _no_factory_writes(state):
                _gateway_request(state, "Dorm/black_exchange", request, "黑卡不足、装扮已兑换或奖品已变化。")
            gift = _gateway_request(state, "Dorm/skinToGun", dict(item_id=sid, num=1, gun_with_user_id=gun))
            saved = state.load()
            eq((gift["furniture_id"], gift["skin_add_favor"]), (poster, 50000))
            eq(saved["skin_with_user_info"][str(sid)]["skin_id"], str(sid))
            eq([g["number"] for g in saved["gift_with_user_info"] if str(g["item_id"]) == str(sid)], ["0"])
            eq((handlers._item_num(saved, 54), handlers._item_num(saved, 43)), (pieces, 0))
            eq(stock(), expected)
            with _no_factory_writes(state):
                _gateway_request(state, "Dorm/black_exchange", request, "黑卡不足、装扮已兑换或奖品已变化。")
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
            eq(handlers.dispatch("Gun/wishGunDevelop", "42", _WISH_SEVEN), {"_wish_error": reason})
    with _factory_case(_factory_player()) as state:
        for slots, reason in (([], "slots"), ([0], "slots"), ([3, 3], "slots"), ([True], "slots"),
                              (["3"], "slots"), ([1], "busy"), ([17], "busy"), ("3", "slots")):
            with _no_factory_writes(state):
                req = dict(_WISH_SEVEN, build_slots=slots)
                eq(handlers.dispatch("Gun/wishGunDevelop", "42", req),
                   {"_wish_error": reason})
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
        eq(handlers.dispatch("Gun/wishGunDevelop", "42", _WISH_SEVEN), {"_wish_error": "pool"})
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
        eq(replies.count({"_wish_error": "funds"}), 7)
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
    ("新号 mission-key 空表补零值骨架", t_mission_key_schema_for_new_account),
    ("安卓 Index/getResourceInMail 邮件领取别名", t_get_resource_in_mail_alias),
    ("已领主线不再下发并且不重复发奖", t_main_mail_claim_once),
    ("已领取 type2 成就邮件必须移除以阻断首页重复弹窗", t_claimed_medal_mail_is_removed),
    ("自律梯队与指挥官经验分离", t_auto_gun_exp),
    ("新号制造契约与开工计次", t_guide_build_rewards),
    ("完整成就引擎：182键进度、5069阈值、奖励邮件幂等", t_achievement_engine_official_flow),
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
