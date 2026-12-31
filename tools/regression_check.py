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
    almost = {"course": [1] * 219 + [0, 0]}
    with (_isolated_player({"guide_info": {"guide": json.dumps(almost)}}) as state,
          patch.object(state, "save", wraps=state.save) as save):
        eq(post("Mission", {219, 220}), almost)
        save.assert_not_called()
        eq(post("Index", {219}), {"course": [1] * 220 + [0]})
        eq(post("Mission", {220}), {"course": [1] * 221})
        eq(post("Index", {220}), {"course": [1] * 221})
        eq(save.call_count, 2)
        eq(json.loads(state.load()["guide_info"]["guide"]), {"course": [1] * 221})


def t_mall_editor():
    """手填总限不会覆盖唯一解锁项，协议同归解锁前后必须用同一货号判断。"""
    import mall_admin_store as store
    from handlers_impl import shop
    rules = {"253": {"once": [["skin", 206]]}, "1101001": {"features": ["sangvis"]}}
    cfg = [{"function_name": "sangvis", "turn_on": "1", "pre_mission": "70"}]
    with (patch.object(store, "extension", return_value={"rules": rules}),
          patch.object(shop, "stc", return_value=cfg)):
        fixed = store.limit_row({"id": "253", "type": "8", "daily_quota": "5"}, 99)
        eq((fixed["quota"], fixed["daily_quota"]), ("2001", "0"))
        eq(shop._mall_quota({"skin_with_user_info": {"206": {}}}, fixed, 10)[0], 0)
        row = store.limit_row({"id": "1101001", "type": "8"}, 3)
        eq(shop._mall_open(row, shop._mall_access({})), False)
        d = {"mission_with_user_info": [{"mission_id": "70"}],
             "_mall_purchases": {"1101001": {"period": 0, "count": 2}}}
        eq(shop._mall_open(row, shop._mall_access(d)), True)
        eq(shop._mall_quota(d, row, 10)[0], 1)
        for bad in (0, -1, 1000, True, "2", 1.5):
            try:
                store.limit_row(row, bad)
            except ValueError:
                continue
            raise AssertionError("bad limit accepted")


def _reward_ids(pkg):
    """506 顶层单号优先级高于 guns，零值也会屏蔽整个数组。"""
    eq("gun_with_user_id" in pkg, False)
    rows = pkg["guns"]
    eq(type(rows), list)
    for row in rows:
        for key in ("gun_with_user_id", "gun_id", "gun_level", "gun_exp", "number",
                    "skill1", "life", "pow", "hit", "dodge", "rate"):
            eq(type(row[key]), int, key)
    return [(r["gun_with_user_id"], r["gun_id"]) for r in rows]


def t_reward_guns():
    """同包副本、旧档缺图鉴与已拆人形。合并保留发放顺序，不能按模板去重。"""
    from handlers_impl import common
    old = dict(id="7000041", gun_id="97", is_locked="0")
    d = dict(user_info=dict(id="42", gun_collect="20"), gun_with_user_info=[dict(old)],
             user_game_setting=dict(settings={"autoLock": True}))
    # 两笔已确定的直接发奖，区别于未选择的 5079 多值池。
    a = common._grant_package(d, dict(gun_id=[97, 16, 16]), selected=True)
    b = common._grant_package(d, dict(gun_id=[20, 46]), selected=True)
    total = common._merge_package(common._merge_package({}, a), b)
    eq(_reward_ids(total), [(7000042, 97), (7000043, 16), (7000044, 16),
                            (7000045, 20), (7000046, 46)])
    eq(total["gun_id"], [97, 16, 16, 20, 46])
    eq(d["gun_with_user_info"][0], old)
    eq([g["is_locked"] for g in d["gun_with_user_info"]], ["0", "0", "1", "0", "0", "1"])
    eq(d["user_info"]["gun_collect"], "20,97,16,46")
    merged = common._merge_package({"gun_with_user_id": 0, "guns": a["guns"][:1]},
                                   {"guns": a["guns"]})
    eq(_reward_ids(merged), [(7000042, 97), (7000043, 16), (7000044, 16)])
    for settings in (None, "{}", "{", "[]", '{"autoLock":"false"}', '{"autoLock":1}'):
        d = {"user_info": {}}
        if settings is not None:
            d["user_game_setting"] = dict(settings=settings)
        common._grant_package(d, dict(gun_id=[16]))
        eq(d["gun_with_user_info"][0]["is_locked"], "0", settings)


def t_recharge_art():
    """旧 URL 仍可取图。新装和升级都从版本闸门下发的包取名，按 506 规则验 HTTP 原件。"""
    import gzip
    import hashlib
    import http.client
    import io
    from pathlib import Path
    import shutil
    import struct
    import tempfile
    import threading
    import zipfile
    from http.server import HTTPServer
    import event_control as ev
    import gfserver

    expected = {
        "recharge_20180330.png": (
            "a9893ba89b1171e2_recharge_20180330.png", 1004, 440,
            "a9893ba89b1171e23d45b3d400ac5413", "b3a0884153614eb4edad01071e725dc8b1ce94c8e5226dc4309aded644a834ff"),
        "934d99ca5ea269c0_draw_210630001.png": (
            "ee5d0abb45498277_draw_210630001.png", 1488, 917,
            "ee5d0abb454982779aba906396120dce", "aa489a1f693cd127da2ce745a9a5749d43e7ec04526d979447790c8874e29640"),
    }

    def get(path):
        client = http.client.HTTPConnection(*server.server_address, timeout=5)
        try:
            client.request("GET", path)
            res = client.getresponse()
            raw = res.read()
            eq(res.status, 200, path)
            eq(int(res.getheader("Content-Length")), len(raw))
            return res.getheader("Content-Type"), raw
        finally:
            client.close()

    def check_png(path, width, height, md5, sha):
        mime, raw = get(path)
        eq(mime, "image/png")
        eq(raw[:8], b"\x89PNG\r\n\x1a\n")
        eq(struct.unpack(">II", raw[16:24]), (width, height))
        eq(hashlib.sha256(raw).hexdigest(), sha)
        actual = hashlib.md5(raw).hexdigest()
        eq(actual, md5)
        # CommonCDNFileDownloader.ThreadRequest 用本地文件名，不含 URL 的随机查询串。
        stem = Path(path.partition("?")[0]).stem
        if not re.match(r"^[a-f0-9]{16}_", stem):
            return "unprefixed"
        return "match" if stem[:16] == actual[:16] else "mismatch"

    with tempfile.TemporaryDirectory() as folder:
        cdn = Path(folder) / "cdn"
        cdn.mkdir()
        for name in (*expected, "stc_package.zip"):
            shutil.copyfile(Path(ev.CDN_DIR) / name, cdn / name)
        package = cdn / "stc_package.zip"
        version = str(cdn / "stc_version.json")
        with (patch.multiple(ev, DATA_DIR=folder, CDN_DIR=str(cdn), STC_ZIP=str(package),
                             STC_VERSION_FILE=version, STC_ORIG_ZIP=str(cdn / "stc_package.orig.zip"),
                             STC_ORIG_VERSION_FILE=str(cdn / "stc_version.orig.json"),
                             STATE_FILE=str(Path(folder) / "events_state.json"), _state_cache=(None, None)),
              patch.multiple(gfserver, CDN_DIR=str(cdn), STC_VERSION_FILE=version, _CDN_STAMP=None, _CDN_FILES={}),
              HTTPServer(("127.0.0.1", 0), gfserver.Handler) as server, patch.object(gfserver, "logline")):
            old_version = gfserver.data_version()
            ev.ensure_recharge_art()
            eq(Path(ev.STATE_FILE).exists(), False)
            with patch.object(os, "replace", side_effect=AssertionError("冷启动重复发布")):
                ev.ensure_recharge_art()
            thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            try:
                current = json.loads(get("/index.php/1000Index/version")[1])["data_version"]
                eq(current != old_version, True)
                url = "/data/stc_" + current + hashlib.md5(current.encode("ascii")).hexdigest() + ".zip"
                mime, blob = get(url)
                eq(mime, "application/zip")
                eq(hashlib.md5(blob).hexdigest(), current)
                with zipfile.ZipFile(io.BytesIO(blob)) as z:
                    data = gzip.decompress(ev._xor_bytes(z.read("catchdata.dat")))
                pairs = [row["parameter_value"] for line in data.splitlines() if line.lstrip().startswith(b"{")
                         for row in json.loads(line).get("game_config_info", []) if row["parameter_name"] == "recharge_img"]
                expected_pair = ",".join(v[0] for v in expected.values())
                eq(pairs, [expected_pair])
                for old, name in zip(expected, pairs[0].split(","), strict=True):
                    args = expected[old][1:]
                    eq(check_png("/activity/" + old, *args),
                       "unprefixed" if old == "recharge_20180330.png" else "mismatch")
                    eq(check_png("/moltxxxxxx/activity/" + name + "?r=675", *args), "match", name)
                # .orig 仍是旧表，重置活动不能让两个 URL 回退。
                ev.save_state({"bingo": "on"}, now=1798329600)
                ev.reset_all()
                with zipfile.ZipFile(package) as z:
                    reset = gzip.decompress(ev._xor_bytes(z.read("catchdata.dat")))
                eq(reset.count(expected_pair.encode()), 1)
            finally:
                server.shutdown()
                thread.join(5)
                eq(thread.is_alive(), False)


def _recharge_seed():
    return dict(user_info=dict(id="42", gem="0", gem_pay="9", monthlycard1_end_time="1800000000"),
                user_record=dict(spend_point="0", seven_spend_point="12", gem_mall_ids="101"),
                explore_info=dict(mp="11", ammo="22", mre="33", part="44"),
                item_with_user_info=[dict(item_id="1", number="5")],
                user_game_setting={"settings": '{"autoLock":true}'})


def _recharge_order(before=0):
    return dict(mall_id=98001, num=1, spend_before=before)


def _check_recharge(data, gem):
    from handlers_impl import common
    eq((data["user_info"]["gem"], data["user_info"]["gem_pay"]), (str(gem), "9"))
    eq(data["user_info"]["monthlycard1_end_time"], "1800000000")
    eq(data["user_record"]["seven_spend_point"], "12")
    eq(data["user_record"]["gem_mall_ids"], "101")
    for section in ("user_info", "explore_info"):
        eq([int(data[section][k]) for k in ("mp", "ammo", "mre", "part")], [1011, 1022, 1033, 1044])
    eq([common._item_num(data, k) for k in (1, 3)], [15, 10])
    eq([(r["id"], r["gun_id"], r["is_locked"]) for r in data["gun_with_user_info"]],
       [("5000001", "106", "1")])
    eq(data["user_info"]["gun_collect"], "106")


def t_recharge_gateway():
    """零钻新档走真实货架、购买信封、公开缓存和两种重登入口。"""
    import gfserver
    from handlers_impl import common, index
    # 有效月卡尚未结算时，登录单独到账 30 钻，首充与重试都不能重复发放。
    with _login_case(_recharge_seed()) as state:
        eq(_login_request()["user_info"]["gem"], "30")
        for replay in (0, 1):
            reply = _gateway_request(state, "Mall/gemToGiftbag", _recharge_order())
            eq((reply["gem"], reply["replay"], reply["spend_point"]), (90, replay, "6"))
        _check_recharge(state.load(), 90)
    seed = _recharge_seed()
    with _login_case(seed) as state:
        state.mutate(lambda d: d["user_info"].update(last_monthlycard1_recover_time=str(state.now())))
        login = _login_request()
        eq((login["user_info"]["gem"], login["user_record"]["spend_point"]), ("0", "0"))
        shelf = handlers.dispatch("Mall/staticTables", "42", {})["mall_list"].values()
        offer, = [r for r in shelf if str(r["id"]) == "98001"]
        eq((offer["type"], offer["classification_id"], offer["gem"], offer["rest_num"], offer["pointprice"]),
           ("8", "2000", "60", 1, "6"))
        res = _gateway_request(state, "Mall/gemToGiftbag", _recharge_order())
        eq((res["status"], res["first"], res["replay"], res["gem"], res["spend_point"]),
           (1, 1, 0, 60, "6"))
        eq(_reward_ids(res["prize"][0]), [(5000001, 106)])
        eq(res["prize"][0]["item_ids"], "1-10,3-10")
        _check_login_public(res)
        saved = state.load()
        _check_recharge(saved, 60)
        eq(saved["user_record"]["spend_point"], "6")
        eq(saved["_mall_purchases"]["98001"]["total"], 1)
        eq("_gf_first_recharge" in saved, True)
        # 首次五星走既有成就 29。不能把成就邮件当作首充再次发放。
        mail, = json.loads(common._MAIL_PATH.read_bytes())
        eq((mail["title"], mail["gun_id"], mail["if_received"]), ("achievement-10000029", "0", "0"))
        for pc in (False, True):
            common._cache.clear()
            gfserver._L1_CACHE.update(mtime=None, text=None)
            login = _login_request(pc=pc)
            _check_recharge(login, 60)
            eq(login["user_record"]["spend_point"], "6")
            _check_login_public(json.loads(gfserver._L1_CACHE["text"]))
            _check_login_public(index._login_public_data(state.L1_FILE.read_text(encoding="utf8")))
            eq(state.load()["_gf_first_recharge"], saved["_gf_first_recharge"])
        with _no_factory_writes(state):
            again = _gateway_request(state, "Mall/gemToGiftbag", _recharge_order())
            eq((again["status"], again["first"], again["replay"], again["gem"]), (1, 0, 1, 60))
            eq("prize" in again, False)
            eq(again["sync"]["guns"], res["prize"][0]["guns"])
            eq(handlers.dispatch("Mall/gemToGiftbag", "42", _recharge_order(6)), {"status": 0})
        _check_recharge(state.load(), 60)


def t_recharge_replay():
    """同余额并发只成交一次。手动放开两次的货架允许第二笔，旧单跨秒、跨重登不重发。"""
    from handlers_impl import common, shop
    route = "Mall/gemToGiftbag"
    good = next(r for r in shop._shelf() if str(r["id"]) == "98001")
    with (_isolated_player(_recharge_seed()) as state,
          patch.object(shop, "_shelf", return_value=[dict(good, quota="2002", _mall_limit=2)]),
          patch.object(state, "save", wraps=state.save) as save):
        def buy(before):
            return handlers.dispatch(route, "42", _recharge_order(before))
        with ThreadPoolExecutor(4) as pool:
            rows = list(pool.map(buy, [0] * 4))
        eq(sum(r["first"] for r in rows), 1)
        eq(sum(r["replay"] for r in rows), 3)
        eq(sum("prize" in r for r in rows), 1)
        eq(save.call_count, 1)
        _check_recharge(state.load(), 60)
        common._cache.clear()
        with patch.object(state, "now", return_value=1900000000):
            eq(buy(0)["replay"], 1)
            second = buy(6)
            eq((second["status"], second["first"], second["gem"], second["spend_point"]),
               (1, 0, 120, "12"))
            eq("prize" in second, False)
            eq(buy(6)["replay"], 1)
            eq(buy(0), {"status": 0})
        eq(save.call_count, 2)
        _check_recharge(state.load(), 120)
        eq(state.load()["_mall_purchases"]["98001"]["total"], 2)


def t_recharge_legacy():
    """旧兑换记录不能吃掉首充机会。已付费用户、七日、月卡、协议、查单均不补发。"""
    route = "Mall/gemToGiftbag"
    for seed in ({"user_info": {"id": "77"}}, dict(_recharge_seed(), _mall_purchases={"98001": {"count": 1}})):
        with _isolated_player(seed) as state:
            uid = seed["user_info"]["id"]
            if "_mall_purchases" in seed:
                from handlers_impl import shop
                def remaining():
                    rows = handlers.dispatch("Mall/staticTables", uid, {})["mall_list"].values()
                    offer, = (v for v in rows if str(v["id"]) == "98001")
                    eq("_mall_limit" in offer, False)
                    return offer["rest_num"]
                eq(remaining(), 1)
                old = next(r for r in shop._shelf() if str(r["id"]) == "98001")
                with patch.object(shop, "_shelf", return_value=[dict(old, _mall_limit=1)]):
                    eq(remaining(), 0)
                    with _no_factory_writes(state):
                        eq(handlers.dispatch(route, uid, _recharge_order()), {"status": 0})
            eq(handlers.dispatch(route, uid, _recharge_order())["first"], 1)
            eq(state.load()["gun_with_user_info"][0]["user_id"], uid)
    for before in (1, 6.5, 100):
        data = _recharge_seed()
        data["user_record"]["spend_point"] = str(before)
        with _isolated_player(data) as state:
            with _no_factory_writes(state):
                eq(handlers.dispatch(route, "42", _recharge_order()), {"status": 0})
            reply = handlers.dispatch(route, "42", _recharge_order(before))
            eq((reply["status"], reply["first"], reply["gem"]), (1, 0, 60))
            eq("prize" in reply, False)
            data = state.load()
            eq(float(data["user_record"]["spend_point"]), before + 6)
            eq(data.get("gun_with_user_info", []), [])
            eq(data["explore_info"]["mp"], "11")
            eq(data["item_with_user_info"], [dict(item_id="1", number="5")])
    with _battlepass_shop(100) as (state, _):
        state.mutate(lambda d: d.update(user_info=dict(d["user_info"], id="42"),
                                        user_record={"spend_point": "0", "seven_spend_point": "12"}))
        eq(_pass_request(99, 1)["gf_bp"]["gem"], 70)
        card = handlers.dispatch(route, "42", dict(mall_id=98007))
        eq((card["status"], card["prize"][0]["gem"], state.load()["user_info"]["gem"]), (1, 30, "99"))
        end = state.load()["user_info"]["monthlycard1_end_time"]
        eq(handlers.dispatch("Index/checkOrder", "42", {"order_id": "offline-test"}), [])
        eq(handlers.dispatch("Mall/ifAble", "42", {"product_id": "101"}), {})
        eq(state.load()["user_record"]["spend_point"], "0")
        first = handlers.dispatch(route, "42", _recharge_order())
        eq((first["first"], first["gem"]), (1, 159))
        eq(handlers.dispatch(route, "42", dict(mall_id=98002))["status"], 1)
        d = state.load()
        eq((d["user_record"]["seven_spend_point"], d["user_record"]["spend_point"]), ("12", "6"))
        eq(d["user_info"]["monthlycard1_end_time"], end)
        eq(d["battlepass_with_user"][0]["extra_bonus"], "1")
        eq(d["user_info"]["gem"], "458")  # 159 - 1 + 300
        eq(len(d["gun_with_user_info"]), 1)


def t_recharge_reject():
    """伪造、缺表、坏包、关闭商品、存档故障均不落账，私有标记单独防重。"""
    from handlers_impl import shop
    from pathlib import Path
    route = "Mall/gemToGiftbag"
    with _isolated_player(_recharge_seed()) as state:
        def buy(order):
            return handlers.dispatch(route, "42", order)
        valid = _recharge_order()
        with _no_factory_writes(state):
            eq(handlers.dispatch(route, "77", valid), {"status": 0})
            for key in valid:
                eq(buy({k: v for k, v in valid.items() if k != key}), {"status": 0})
                for bad in (None, True, False, "1", [], {}, -1, 2**63, 1.5):
                    eq(buy(dict(valid, **{key: bad})), {"status": 0}, key)
            for bad in (dict(valid, mall_id=98002), dict(valid, num=2), dict(valid, num=0),
                        dict(valid, prize_id=99999), dict(valid, spend_before=float("nan"))):
                eq(buy(bad), {"status": 0})
            eq(handlers.dispatch("Mall/gemToItem", "42", valid), {"status": 0})
            with patch.object(shop, "_shelf", side_effect=OSError("test read failure")):
                eq(buy(valid), {"status": 0})
            with patch("handlers_impl.factory._gun_5005", return_value=None):
                eq(buy(valid), {"status": 0})
            with patch.object(shop, "_shelf", return_value=[]):
                eq(buy(valid), {"status": 0})
            with patch.object(shop, "_mall_open", return_value=False):
                eq(buy(valid), {"status": 0})
            with patch.object(shop, "_prize_for_grant", return_value=None):
                eq(buy(valid), {"status": 0})
            pkg = shop._prize_for_grant(99999)
            for broken in (dict(pkg, gun_id=[105]), dict(pkg, mp=999), dict(pkg, item_ids="1-10"),
                           dict(pkg, gem=60)):
                with patch.object(shop, "_prize_for_grant", return_value=broken):
                    eq(buy(valid), {"status": 0})
        origin = state.L1_FILE.read_bytes()
        for op in ("write_text", "replace"):
            with patch.object(Path, op, side_effect=OSError("test write failure")):
                eq(buy(valid), {"status": 0})
            eq(state.L1_FILE.read_bytes(), origin)
            eq(state.L1_TMP.exists() or state.L1_LOG.exists(), False)
        for bad in (True, -1, "bad", "NaN", None):
            state.mutate(lambda d: d["user_record"].update(spend_point=bad))
            with _no_factory_writes(state):
                eq(buy(valid), {"status": 0})
        state.mutate(lambda d: d["user_record"].update(spend_point=0))
        eq(buy(valid)["first"], 1)
        state.mutate(lambda d: (d["user_record"].update(spend_point="0"), d.pop("_mall_purchases")))
        with _no_factory_writes(state):
            eq(buy(valid), {"status": 0})
        _check_recharge(state.load(), 60)
    rich = _recharge_seed()
    rich["user_info"]["gem"] = "500"
    with _isolated_player(rich) as state, _no_factory_writes(state):
        for target in ("Mall/gemToItem", route):
            eq(handlers.dispatch(target, "42", dict(mall_id=98001, num=1)), {"status": 0})
        eq(handlers.dispatch("Mall/gemToItem", "42", valid), {"status": 0})
        eq(handlers.dispatch(route, "77", valid), {"status": 0})


def t_mall_event_lookup():
    """同号商品仅在活动查询正常未命中时可按常规货架扣钻。"""
    import tempfile
    from pathlib import Path
    import event_control as ev
    from handlers_impl import common, shop
    # 标准货架没有 12443，用同样按一枚面具兑换的 342。
    if os.path.isfile(os.path.join(common.STC_DIR, "mall_extension.json")):
        mid, currency, prize, gun = "12443", "100257", "2219", "390"
    else:
        mid, currency, prize, gun = "342", "100010", "162", "46"
    eq(mid in {str(r["id"]) for r in shop._shelf()}, True)
    opened = ev.validate_state({"auto_shop": False, "shops": {currency: "on"}})
    row = ev.active_shop_row_by_id(mid, opened)
    eq((row["type"], row["itemprice"], row["prize_id"]), ("8", currency + "-1", prize))
    eq(ev.active_shop_row_by_id("35", opened), None)
    req = dict(mall_id=mid, num=1)
    seed = dict(user_info=dict(id="42", level="150", gem="1000"), item_with_user_info=[])

    def reject(route):
        with _isolated_player(seed) as state, _no_factory_writes(state):
            eq(handlers.dispatch(route, "42", req), {"status": 0}, route)
            eq(state.load(), seed)

    for route in ("Mall/gemToGiftbag", "Mall/gemToItem"):
        with patch.object(ev, "load_state", return_value=opened):
            reject(route)
            funded = dict(seed, item_with_user_info=[dict(item_id=currency, number="1")])
            with _isolated_player(funded) as state:
                reply = handlers.dispatch(route, "42", req)
                eq((reply["status"], len(reply["prize"])), (1, 1))
                eq(reply["prize"][0]["gun_id"], [int(gun)])
                saved = state.load()
                eq((saved["user_info"]["gem"], common._item_num(saved, int(currency))), ("1000", 0))
                eq([r["gun_id"] for r in saved["gun_with_user_info"]], [gun])
            with tempfile.TemporaryDirectory() as folder:
                table = Path(folder, "mall_info_full.json")
                with patch.object(ev, "MALL_FULL_FILE", str(table)):
                    reject(route)
                    for broken in ("[", "[]", "[{}]", json.dumps([dict(row, itemprice="bad")]),
                                   json.dumps([row, row])):
                        table.write_text(broken, encoding="utf8")
                        reject(route)
            with patch.object(ev, "active_shop_row_by_id", side_effect=OSError("event shop")):
                reject(route)
            with _isolated_player(seed) as state:
                eq(handlers.dispatch(route, "42", dict(mall_id="35", num=1))["status"], 1)
                saved = state.load()
                eq((saved["user_info"]["gem"], common._item_num(saved, 10606)), ("980", 5))
        with patch.object(ev, "load_state", return_value=dict(opened, shops={})), _isolated_player(seed) as state:
            eq(handlers.dispatch(route, "42", req)["status"], 1)
            eq(state.load()["user_info"]["gem"], "999")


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
            refused, ok = sorted(both, key=lambda x: x["status"])
            eq(refused, {"status": 0})
            eq(set(ok), {"status", "prize"})
            eq(ok["status"], 1)
            eq(len(ok["prize"]), 1)
            eq(ok["prize"][0]["gun_id"], [46])
            eq(_reward_ids(ok["prize"][0]), [(7000042, 46)])
            eq(save.call_count, 1)
            saved = state.load()
            eq(saved["gun_with_user_info"][0], old)
            eq(len(saved["gun_with_user_info"]), 2)
            eq((saved["user_info"]["gem"], common._item_num(saved, 100010)),
               ("1", 0) if event else ("0", 1))
    with (patch.object(event_control, "active_shop_row_by_id", return_value=None),
          _isolated_player(data) as state):
        bought = handlers.dispatch("Mall/gemToGiftbag", "42", {"mall_id": 98007})
        eq(bought["status"], 1)
        eq(bought["prize"][0]["gem"], 30)
        eq(state.load()["gun_with_user_info"], [old])
    with (patch.object(event_control, "active_shop_row_by_id", return_value=None),
          patch.object(event_control, "active_shop_rows", return_value=[]),
          _isolated_player(dict(user_info=dict(id="42", gem="6349"))) as state):
        def remaining():
            goods = handlers.dispatch("Mall/staticTables", "42", {})["mall_list"]
            return next(r["rest_num"] for r in goods.values() if str(r["id"]) == "340")
        eq(remaining(), 1)
        with _no_factory_writes(state):
            eq(handlers.dispatch("Mall/gemToGiftbag", "42", {"mall_id": 340, "num": 2}), {"status": 0})
        eq(handlers.dispatch("Mall/gemToGiftbag", "42", {"mall_id": 340})["status"], 1)
        eq(remaining(), 0)
        with _no_factory_writes(state), patch.object(state, "now", return_value=state.now() + 86401):
            for method in ("gemToGiftbag", "gemToItem"):
                eq(handlers.dispatch("Mall/" + method, "42", {"mall_id": 340}), {"status": 0})
        eq(int(state.ui(state.load())["gem"]), 6348)
        eq(len(state.load()["gun_with_user_info"]), 1)
    with _isolated_player(dict(user_info=dict(id="42"), item_with_user_info=[
            dict(item_id="4001", number="5000")])) as state:
        req = {"mall_id": 3, "num": 2}
        eq(len(handlers.dispatch("Explore/buy", "42", req)["prize"]), 2)
        eq(common._item_num(state.load(), 506), 20)
        eq(common._item_num(state.load(), 4001), 4950)
        with _no_factory_writes(state):
            eq(handlers.dispatch("Explore/buy", "42", dict(req, num=99))["status"], 0)


def t_mall_native_prizes():
    """逐件关联直售和 5079 的真实实例，钻石和代币路径均只扣一次。"""
    import event_control
    from handlers_impl import common, index, shop
    seed = dict(user_info=dict(id="42", gem="1000"),
                item_with_user_info=[dict(item_id="100010", number="6")])
    for method, pay_with_item, enabled in (
            ("gemToGiftbag", False, True), ("gemToGiftbag", False, False),
            ("gemToItem", True, True), ("gemToItem", False, True)):
        good = dict(id="999", type="8", gemprice="10", prize_id="549", item_ids="8-3")
        if pay_with_item:
            good.update(pay_type="1", itemprice="100010-2")
        with (_isolated_player(seed) as state, patch.object(shop, "_shelf", return_value=[good]),
              patch.object(shop.mall_store, "policy", return_value={"gun": 16}),
              patch.object(event_control, "active_shop_row_by_id", return_value=good if pay_with_item else None)):
            eq(handlers.dispatch("Index/gameSetting", "42", {"settings": {"autoLock": enabled}}), [])
            route = "Mall/" + method
            with _no_factory_writes(state):
                for invalid in (0, True, -1, 1.5, 2147483648, 101):
                    eq(handlers.dispatch(route, "42", dict(mall_id=999, num=invalid)), {"status": 0})
                with patch.dict(good, prize_id="99999999"):
                    eq(handlers.dispatch(route, "42", dict(mall_id=999)), {"status": 0})
                with patch.object(shop.mall_store, "policy", return_value={"gun": 99999999}):
                    eq(handlers.dispatch(route, "42", dict(mall_id=999)), {"status": 0})
            out = handlers.dispatch(route, "42", dict(mall_id=999, num=2))
            eq(set(out), {"status", "prize"})
            eq((out["status"], len(out["prize"])), (1, 2))
            for start, pkg in zip((5000001, 5000003), out["prize"], strict=True):
                eq(pkg["gun_id"], [16, 252])
                eq(_reward_ids(pkg), [(start, 16), (start + 1, 252)])
                eq(sorted(pkg["item_ids"].split(",")), ["100038-1", "8-3"])
            common._cache.clear()
            saved = index._login_public_data(state.L1_FILE.read_text(encoding="utf8"))
            eq(saved["user_info"]["gun_collect"], "16,252")
            eq((saved["user_info"]["gem"], common._item_num(saved, 100010)),
               ("1000", 2) if pay_with_item else ("980", 6))
            eq((common._item_num(saved, 100038), common._item_num(saved, 8)), (2, 6))
            eq([(g["id"], g["gun_id"]) for g in saved["gun_with_user_info"]],
               [("5000001", "16"), ("5000002", "252"), ("5000003", "16"), ("5000004", "252")])
            lock = "1" if enabled else "0"
            eq([g["is_locked"] for g in saved["gun_with_user_info"]], [lock, lock, "0", "0"])
            eq(handlers.dispatch("Gun/changeLock", "42", dict(lock=[], unlock=[5000001])), [])
            # 先核对手动解锁不会被再购覆盖，再模拟退役全部 16 后重新购买。
            with patch.dict(good, prize_id="0", item_ids=""):
                again = handlers.dispatch(route, "42", dict(mall_id=999))
            eq(_reward_ids(again["prize"][0]), [(5000005, 16)])
            eq([g["is_locked"] for g in state.load()["gun_with_user_info"]], ["0", lock, "0", "0", "0"])
            if not pay_with_item:
                state.mutate(lambda d: d.update(gun_with_user_info=[
                    g for g in d["gun_with_user_info"] if g["gun_id"] != "16"]))
                with patch.dict(good, prize_id="0", item_ids=""):
                    again = handlers.dispatch(route, "42", dict(mall_id=999))
                eq(again["prize"][0]["gun_id"], [16])
                eq(state.load()["gun_with_user_info"][-1]["is_locked"], "0")


def _check_uniform_prize(reply, rows, expected):
    """按预设的（制服号，获得秒）逐件核对。整包比对也禁止把 L1 的 color_get 带进奖包。"""
    eq(reply, {"status": 1, "prize": [
        {"commander_uniform": [dict(commander_uniform_id=cid, create_time=created)]}
        for cid, created in expected]})
    eq(type(reply["status"]), int)
    for package in reply["prize"]:
        item, = package["commander_uniform"]
        eq((type(item["commander_uniform_id"]), type(item["create_time"])), (int, int))
    eq(rows, [dict(user_id="42", commander_uniform_id=str(cid), color_get=[],
                   get_color_num="0", create_time=str(created)) for cid, created in expected])


def t_uniform_orders():
    """506 有序选购与旧单件共用一次扣发。整单拒绝时不写 L1、日志或任何收据。"""
    import mall_admin_store as store
    from threading import Barrier
    from handlers_impl import common, shop
    seed = dict(user_info=dict(id="42", gem="900"))
    now = 1798675200

    def buy(req):
        return handlers.dispatch("Mall/buyUniform", "42", req)

    for req, ids in ((dict(mall_ids=["1211"]), ["1211"]),
                     (dict(mall_ids=["1211", "1212"]), ["1211", "1212"]),
                     (dict(mall_ids=["1212", "1211"]), ["1212", "1211"]),
                     (dict(mall_list=[{"id": "1211", "num": 1}]), ["1211"]),
                     (dict(mall_id=1212), ["1212"])):
        with _isolated_player(seed) as state:
            # 核限购后两次发放跨秒，不能拿下单时刻覆盖第二件的获得时间。
            with (patch.object(state, "now", side_effect=[now, now, now + 1]),
                  patch.object(state, "save", wraps=state.save) as save):
                reply = buy(req)
                eq(save.call_count, 1)
            common._cache.clear()
            saved = state.load()
            eq(saved["user_info"]["gem"], "100" if len(ids) == 2 else "500")
            _check_uniform_prize(reply, saved["commander_uniform_info"],
                                 [(int(cid), now + i) for i, cid in enumerate(ids)])
            eq({k: v["total"] for k, v in saved["_mall_purchases"].items()}, dict.fromkeys(ids, 1))
            with _no_factory_writes(state):
                eq(buy(req), {"status": 0})
    pair = dict(mall_ids=["1211", "1212"])
    with _isolated_player(seed) as state, _no_factory_writes(state):
        for bad in ([], "1211", [True], [1211, "bad"], [1211, 0], [1211, None],
                    [1211, 1212.0], [1211, "1211"], [1211, 342], [1211, 99999999],
                    ["1211", "1211"], ["1211", "342"], ["1211", "99999999"], ["1211", "bad"],
                    ["1211", "0"], ["1211", "-1"], ["1211", "2147483648"]):
            eq(buy(dict(mall_ids=bad)), {"status": 0}, bad)
        eq(buy(dict(mall_list=["1211", "bad"])), {"status": 0})
        eq(buy(dict(mall_id=1211, num=2)), {"status": 0})
        shelf = [dict(r) for r in shop._shelf() if r["id"] in ("1211", "1212")]
        second = next(r for r in shelf if r["id"] == "1212")
        with patch.object(shop, "_shelf", return_value=shelf):
            for broken in (dict(prize_id="0"), dict(prize_id="91211"), dict(gemprice="-1"),
                           dict(pay_type="1"), dict(type="8")):
                with patch.dict(second, broken):
                    eq(buy(pair), {"status": 0}, broken)
        with patch.dict(common.stc("chess_uniform_prize"), {"91212": "1212,bad"}):
            eq(buy(pair), {"status": 0})
        locked = {"original": [], "aliases": {}, "rules": {"1212": {"features": ["locked"]}}}
        with patch.object(store, "extension", return_value=locked):
            eq(buy(pair), {"status": 0})
    for blocked in (dict(user_info=dict(id="42", gem="0")), dict(user_info=dict(id="42", gem="799")),
                    dict(seed, commander_uniform_info=[None]),
                    dict(seed, commander_uniform_info=[{"commander_uniform_id": "1212"}]),
                    dict(seed, _mall_purchases={"1212": {"total": 1}})):
        with _isolated_player(blocked) as state, _no_factory_writes(state):
            eq(buy(pair), {"status": 0})

    ready = Barrier(2, timeout=10)

    def race(req):
        ready.wait()
        return buy(req)

    with (_isolated_player(seed) as state, patch.object(state, "now", return_value=now),
          patch.object(state, "save", wraps=state.save) as save, ThreadPoolExecutor(2) as pool):
        rejected, paid = sorted(pool.map(race, [pair, pair]), key=lambda r: r["status"])
        eq(rejected, {"status": 0})
        eq(save.call_count, 1)
        saved = state.load()
        eq(saved["user_info"]["gem"], "100")
        eq({k: v["total"] for k, v in saved["_mall_purchases"].items()}, {"1211": 1, "1212": 1})
        _check_uniform_prize(paid, saved["commander_uniform_info"], [(1211, now), (1212, now)])


def t_uniform_prize_login():
    """五槽混购含扩展商品。只回新部件，丢回包后跨日重发不再扣费，重登保留原有配色。"""
    from handlers_impl import common, shop
    data = _login_player()
    data["user_info"]["gem"] = "4000"
    old = dict(user_id="42", commander_uniform_id="1212", color_get=[2],
               get_color_num="1", create_time="1798000000")
    data["commander_uniform_info"] = [old]
    # 模拟扩展商品 1501211 → 奖包 91211 → 制服 1211，基础货架的商品号恰好都等于制服号。
    shelf = shop._shelf()
    extra = dict(next(r for r in shelf if r["id"] == "1211"), id="1501211", gemprice="1")
    ext = dict(original=[], aliases={}, rules={"1501211": {"once": [["commander_uniform", "1211"]]}})
    req = dict(mall_ids=["1251", "1501211", "1231", "1220", "1240"])
    route = "Mall/buyUniform"
    with (_login_case(data) as state, patch.object(shop, "_shelf", return_value=[*shelf, extra]),
          patch.object(shop.mall_store, "extension", return_value=ext)):
        with _no_factory_writes(state):
            eq(_gateway_request(state, route, dict(mall_ids=["1211", "1501211"])), {"status": 0})
        reply = _gateway_request(state, route, req)
        saved = state.load()
        rows = saved["commander_uniform_info"]
        eq(rows[0], old)
        _check_uniform_prize(reply, rows[1:], [(cid, 1798134753) for cid in (1251, 1211, 1231, 1220, 1240)])
        eq(saved["user_info"]["gem"], "2399")
        eq({k: v["total"] for k, v in saved["_mall_purchases"].items()}, dict.fromkeys(req["mall_ids"], 1))
        common._cache.clear()
        with patch.object(state, "now", return_value=1798134753 + 86400):
            with _no_factory_writes(state):
                eq(_gateway_request(state, route, req), {"status": 0})
            login = _login_request()
        eq(login["commander_uniform_info"], rows)
        eq(login["user_info"]["gem"], "2399")
        eq("_mall_purchases" in login, False)


def t_uniform_commit_failure():
    """提交前的写入和替换故障由网关回 error:202，不能把试算的 prize 交给客户端。"""
    from pathlib import Path
    seed = dict(user_info=dict(id="42", gem="900"))
    for method in ("write_text", "replace"):
        with (_isolated_player(seed) as state,
              patch.object(Path, method, side_effect=OSError("injected")) as fail):
            before = state.L1_FILE.read_bytes()
            _gateway_request(state, "Mall/buyUniform", dict(mall_ids=["1212", "1211"]),
                             "结算异常，请重新登录确认库存。")
            eq(fail.call_count, 1, method)
            eq(state.L1_FILE.read_bytes(), before)
            eq((state.L1_TMP.exists(), state.L1_LOG.exists()), (False, False))


def t_uniform_expansion():
    """从 506 表重建。仅以文本键代替本地化名称，货架顺序摘要来自 扩展货架基准。"""
    import hashlib
    import runpy
    import shutil
    import tempfile
    from pathlib import Path
    from handlers_impl import common
    with tempfile.TemporaryDirectory() as folder, patch.object(sys, "path", sys.path.copy()):
        root = Path(folder)
        (root / "stc").mkdir()
        shutil.copyfile(common.STC_PACKAGE_FILE, root / "stc_package.zip")
        for name in ("prize_all", "mall_info_full", "mall_info_custom", "mall_labels",
                     "skin", "function_control_info"):
            shutil.copyfile(Path(common.STC_DIR, name + ".json"), root / "stc" / (name + ".json"))
        for name, table, col in (("gun", 5005, 1), ("item", 5000, 4), ("sangvis", 5094, 1),
                                 ("commander_uniform", 5083, 1), ("skin", None, "name")):
            rows = common._stc_zip_rows(table) if table else common.stc("skin")
            (root / (name + ".txt")).write_text(
                "".join("%s,%s\n" % (r[col], r[col]) for r in rows), encoding="utf8")
        catalog = {r["id"]: r for t in ("mall_info_full", "mall_info_custom") for r in common.stc(t)}
        ids = [r["id"] for r in common.stc("mall_info")]
        if "12443" not in ids:  # 608 行标准表与 扩展货架基准 的 609 行初选相差这一件
            ids.insert(ids.index("99001"), "12443")
        selected = root / "selected.json"
        selected.write_text(json.dumps([catalog[k] for k in ids]), encoding="utf8")
        build = runpy.run_path(str(Path(ROOT, "tools/mall_admin/expand.py")))["build"]
        ext = build(root, root, selected)
        limited = {"1000407", "1000418", "1000424", "1000425"}
        eq(len(ext["initial"]), 604)
        eq(len(set(ext["initial"])), 604)
        eq(limited <= set(ext["initial"]), True)
        original = [mid for mid in ext["initial"] if mid not in limited]
        eq(len(original), 600)
        eq(hashlib.sha256(",".join(original).encode()).hexdigest(),
           "6720a7cd151d63a3a684ee9d580fa8d6c163706b7d78bb213b5a39be7e21e35c")
        extra = [r for r in ext["extra"] if r["type"] == "66"]
        eq(len(extra), 33)
        for r in extra:
            eq((r["classification_id"], r["original_price"], r["gemprice"]), ("4000", "1", "1"), r["id"])


def t_mail_window_and_delta():
    """脱敏初始档同构 30 封。只领 28 封全服信，四资源和钻石取本次增量。"""
    from handlers_impl import battle_settle as bs, common, index
    now = 1798603200
    keys = ("mp", "ammo", "mre", "part", "gem")
    wallet = dict(mp="120", ammo="230", mre="340", part="450")
    seed = dict(user_info=dict(wallet, id="42", gem="50"), explore_info=wallet)
    amounts = {2: 500, 6: 500, 9: 2000, 12: 2000, 14: 1000, 16: 2000,
               19: 1000, 25: 1000, 30: 1000}
    # 金额按历史全服信合计合成，编号、文本和道具不取自玩家档。
    mails = [dict(id="1", type="14", sub_id="1", if_received="0", start_time=str(now - 10),
                  end_time=str(now + 10), **dict.fromkeys(keys[:4], "1000"))]
    for i in range(2, 31):
        mails.append(dict(id=str(i), type="6", if_received="0", if_locked=0, start_time=str(now - 20),
                          end_time=str(now + 60 if i < 30 else 1797782400), item_ids="3-1",
                          gem=str({3: 3000, 4: 500, 5: 50}.get(i, 0)),
                          **dict.fromkeys(keys[:4], str(amounts.get(i, 0)))))
    quick = "Index/quickGetResourceInMails"
    with (_isolated_player(seed, mails) as state, patch.object(state, "now", return_value=now),
          patch.object(bs, "_settle_mail_path")):
        visible = handlers.dispatch("Index/getMailList", "42", {})
        eq([m["id"] for m in visible if m["type"] == "6"], list(map(str, range(2, 30))))
        with _no_factory_writes(state):
            for action in ("getMailResource", "getResourceInMail"):
                out = handlers.dispatch("Index/" + action, "42", {"mail_with_user_id": "30"})
                eq("30" in out["mail_list"], False)
                eq(set(out) & set(keys), set())
        before = state.load()
        out = handlers.dispatch(quick, "42", {})
        common._cache.clear()
        saved = state.load()
        eq([out[k] for k in keys], [10000, 10000, 10000, 10000, 3550])
        for k in keys:
            eq(type(out[k]), int)
            eq(out[k], int(saved["user_info"][k]) - int(before["user_info"][k]))
        for k in keys[:4]:
            eq(saved["explore_info"][k], saved["user_info"][k])
        eq((out["item_ids"], common._item_num(saved, 3)), ("3-28", 28))
        eq([m["id"] for m in common.mails_content() if m["if_received"] == "1"],
           list(map(str, range(2, 30))))
        again = handlers.dispatch(quick, "42", {})
        eq([again.get(k, 0) for k in keys], [0] * 5)
        eq(again.get("item_ids", ""), "")
        eq(state.load(), saved)
    with (_isolated_player(seed, [mails[-1]]) as state, patch.object(state, "now", return_value=now),
          _no_factory_writes(state)):
        eq(index._index_has_unread_mail(), False)
        eq(handlers.dispatch(quick, "42", {})["list"], [])
        eq(state.load(), seed)
        eq(common.mails_content(), [mails[-1]])


def t_mail_mixed_delta():
    """永久、临界、未开始、锁定和坏信。生涯 4 → 704 只合并一份，单领不返标量。"""
    from handlers_impl import common
    now = 1798603200
    seed = dict(user_info=dict(id="42", gem="71", mp="500"), _career_quests={"done": {"4": 1}})
    one = dict(id="1", type="6", if_received="0", start_time=now, end_time=str(now),
               mp="25", gem="3", core="7", gem_pay="4", item_ids="4-2|3-4", coins="1-2")
    two = dict(id="2", type="6", if_received="0", end_time="0", mp="10", coins="1-5", gift="204-2")
    three = dict(id="3", type="1", if_received="0", end_time="", user_exp="12", item_ids="3-1")
    career = dict(id="4", type="21", sub_id="4", if_received="0", mp="999")
    skip = [dict(one, id="5", start_time=now + 1, end_time=0), dict(one, id="6", if_locked="1"),
            dict(one, id="7", user_exp="bad"), dict(one, id="8", if_received="1")]
    for name in ("getMailResource", "getResourceInMail"):
        with _isolated_player(seed, [one, *skip]) as state, patch.object(state, "now", return_value=now):
            for mid in (5, 6, 1, 1):
                out = handlers.dispatch("Index/" + name, "42", {"mail_id": mid})
                eq(set(out) & {"mp", "core", "gem", "gem_pay", "item_ids", "coins"}, set())
                eq("5" in out["mail_list"], False)
            eq(state.load()["user_info"]["gem"], "74")
    with (_isolated_player(seed, [one, two, three, career, *skip]) as state,
          patch.object(state, "now", return_value=now)):
        out = handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        eq(out["career_mail_ids"], [4])
        eq([out[k] for k in ("mp", "ammo", "mre", "part", "gem", "core", "gem_pay", "user_exp")],
           [135, 100, 100, 100, 3, 7, 4, 12])
        eq(sorted(common._item_chunks(out["item_ids"])), [(3, 5), (4, 3)])
        eq((out["coins"], out["gift"]), ("1-7", "204-2"))
        saved = state.load()
        eq([saved["user_info"][k] for k in ("mp", "gem", "gem_pay", "core", "coin1", "experience")],
           ["635", "74", "4", "7", "7", "12"])
        eq((common._item_num(saved, 4), common._item_num(saved, 3)), (3, 5))
        eq(saved["gift_with_user_info"], [{"item_id": "204", "number": "2"}])
        again = handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        eq((again.get("mp", 0), again.get("gem", 0), again.get("career_mail_ids", [])), (0, 0, []))
        eq(state.load(), saved)


def t_mail_instance_delta():
    """实例字段取本次新行，重复解锁不再次投影。生涯单领从邮件本身读取资源。"""
    from handlers_impl import common
    seed = dict(user_info=dict(id="42"), skin_with_user_info={"206": {}},
                commander_uniform_info=[{"commander_uniform_id": "1211"}])
    one = dict(id="1", type="6", if_received="0", skin="206,207", commander_uniform="1211,1212",
               furniture="17", equip_ids="150", fairy_ids="26-0-100-5", gun_id="97", gem="10")
    two = dict(id="2", type="6", if_received="0", skin="207", commander_uniform="1212",
               furniture="17", gem="5")
    with _isolated_player(seed, [one, two]) as state:
        out = handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        saved = state.load()
        eq((out["gem"], out["skin"], out["commander_uniform"]),
           (15, "207", [{"commander_uniform_id": 1212}]))
        eq(_reward_ids(out), [(5000001, 97)])
        eq(out["furniture"], [{"dorm_with_user_id": i, "furniture_id": 17} for i in (1, 2)])
        eq(out["equip_ids"], [150])
        equip, = out["equips"]
        fairy, = out["fairys"]
        eq((equip["equip_id"], fairy["fairy_id"]), (150, 26))
        eq(saved["equip_with_user_info"][str(equip["id"])]["equip_id"], "150")
        eq(saved["fairy_with_user_info"][str(fairy["fairy_with_user_id"])]["fairy_lv"], "100")
        again = handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        eq(set(again) & {"guns", "furniture", "equips", "fairys", "commander_uniform", "skin"}, set())
        eq(state.load(), saved)
    career = dict(id="3", type="21", sub_id="4", if_received="0")
    with _isolated_player(dict(seed, _career_quests={"done": {"4": 1}}), [career]) as state:
        out = handlers.dispatch("Index/getResourceInMail", "42", {"mail_with_user_id": "3"})
        eq(out["career_mail_ids"], [3])
        eq(set(out) & {"mp", "ammo", "mre", "part", "gem", "item_ids"}, set())
        eq((state.load()["user_info"]["mp"], common._item_num(state.load(), 4)), ("100", 1))


def t_mail_delta_recovery():
    """同批普通信和人形信，邮箱替换中断后只能补收据，不能再发资源或实例。"""
    from handlers_impl import battle_settle as bs, common, index
    seed = dict(user_info=dict(id="42", gem="71"))
    mails = [dict(id="1", type="6", gem="3", if_received="0"),
             dict(id="2", type="6", gun_id="97", gem="7", if_received="0")]

    def claim():
        return handlers.dispatch("Index/quickGetResourceInMails", "42", {})

    for committed in (False, True):
        with _isolated_player(seed, mails) as state:
            target = (bs, "_save_mails") if committed else (state, "save")
            with patch.object(*target, side_effect=OSError("injected")):
                try:
                    claim()
                except OSError as exc:
                    eq(str(exc), "injected")
                else:
                    raise AssertionError("未到达邮件提交点")
            common._cache.clear()
            eq(common.mails_content(), mails)
            if committed:
                eq("2" in state.load()["_achievement_meta"]["pending_gun_mails"], True)
            else:
                eq(state.load(), seed)
            out = claim()
            eq(out.get("gem", 0), 0 if committed else 10)
            eq([g["gun_id"] for g in out.get("guns", [])], [] if committed else [97])
            eq(state.load()["user_info"]["gem"], "81")
            eq(len(state.load()["gun_with_user_info"]), 1)
            eq([m["if_received"] for m in common.mails_content()], ["1", "1"])
            eq("_achievement_meta" in index._login_public_data(state.L1_FILE.read_text("utf8")), False)
    with _isolated_player(seed, mails) as state, ThreadPoolExecutor(2) as pool:
        both = list(pool.map(lambda _: claim(), range(2)))
        eq(sorted(r["gem"] for r in both), [0, 10])
        eq(sum(len(r.get("guns", [])) for r in both), 1)
        eq(state.load()["user_info"]["gem"], "81")


def t_native_mail_guns():
    """普通单封、别名、一键和生涯混领。重发不能再把库存当成新增人形。"""
    from handlers_impl import common
    seed = dict(user_info=dict(id="42"), user_game_setting=dict(settings='{"autoLock":true}'),
                _career_quests={"done": {"194": 1}})
    one = dict(id="7", type="1", gun_id="97", if_received="0")
    career = dict(id="8", type="21", sub_id="194", if_received="0")
    other = dict(one, id="9", gun_id="94")
    skip = [dict(one, id="10", if_locked="1"), dict(one, id="11", if_received="1"),
            dict(one, id="12", user_exp="bad"), dict(one, id="13", user_id="810000043"),
            dict(one, id="14", gun_id="46,99999999", gem="2")]
    for name, req, mails, expected in (
            ("getResourceInMail", {"mail_with_user_id": "7"}, [one], [97]),
            ("getMailResource", {"mail_id": 7}, [one], [97]),
            ("getMailResource", {"mail_id": 7}, [dict(one, gun_id="97,16")], [97, 16]),
            ("getResourceInMail", {"mail_with_user_id": "8"}, [career], [94]),
            ("quickGetResourceInMails", {}, [one, other, *skip], [97, 94]),
            ("quickGetResourceInMails", {}, [one, career, other, *skip], [94, 97, 94]),
            ("QuickGetQuestsResourceInMails", {"type": 21, "param": 2}, [career], [94])):
        with _isolated_player(seed, mails) as state:
            def claim():
                return handlers.dispatch("Index/" + name, "42", req)
            out = claim()
            eq(_reward_ids(out), list(enumerate(expected, 5000001)))
            eq(set(out) & {"gun_with_user_add", "gun_with_user_add_list"}, set())
            if career in mails:
                eq(out["career_mail_ids"], [8])
                g = out["guns"][0]
                eq((g["gun_level"], g["number"], g["skill2"]), (10, 2, 1))
            common._cache.clear()
            saved = state.load()
            eq(saved["user_info"].get("gem"), None)
            eq([int(g["gun_id"]) for g in saved["gun_with_user_info"]], expected)
            eq([g["is_locked"] for g in saved["gun_with_user_info"]],
               ["1", "1", "0"] if len(expected) == 3 else ["1"] * len(expected))
            eq([m["id"] for m in common.mails_content() if m.get("if_received") != "1"],
               ["10", "12", "13", "14"] if len(mails) > 2 else [])
            again = claim()
            eq(set(again) & {"guns", "gun_with_user_add", "gun_with_user_add_list"}, set())
            eq(state.load(), saved)


def t_native_mail_recovery():
    """玩家档、邮箱在不同文件，故障或并发重试也只能发一份。"""
    from handlers_impl import battle_settle as bs, common, index
    seed = dict(user_info=dict(id="42"), user_game_setting=dict(settings='{"autoLock":true}'))
    mail = dict(id="7", type="1", gun_id="97", gem="2", if_received="0")
    def claim():
        return handlers.dispatch("Index/getResourceInMail", "42", dict(mail_with_user_id="7"))
    for committed in (False, True):
        with _isolated_player(seed, [mail]) as state:
            where = (bs, "_save_mails") if committed else (state, "save")
            with patch.object(*where, side_effect=OSError("injected")):
                try:
                    claim()
                except OSError:
                    pass
                else:
                    raise AssertionError("missing write failure")
            if committed:
                common._cache.clear()
            else:
                eq(state.load(), seed)
            out = handlers.dispatch("Index/quickGetResourceInMails", "42", {})
            if committed:
                eq("guns" in out, False)
            else:
                eq(_reward_ids(out), [(5000001, 97)])
            common._cache.clear()
            eq(common.mails_content()[0]["if_received"], "1")
            saved = index._login_public_data(state.L1_FILE.read_text(encoding="utf8"))
            eq((len(saved["gun_with_user_info"]), saved["user_info"]["gem"]), (1, "2"))
            eq(saved["gun_with_user_info"][0]["is_locked"], "1")
            eq("_achievement_meta" in saved, False)
    with _isolated_player(seed, [mail]) as state, ThreadPoolExecutor(2) as pool:
        both = list(pool.map(lambda _: claim(), range(2)))
        eq([_reward_ids(out) for out in both if "guns" in out], [[(5000001, 97)]])
        eq(len(state.load()["gun_with_user_info"]), 1)


def t_select_gun_once():
    """自选箱的两种选择格式各开一份，每次仅投影一个新实例。"""
    from handlers_impl import common
    seed = dict(user_info=dict(id="42"), user_game_setting=dict(settings='{"autoLock":true}'),
                item_with_user_info=[dict(item_id="1500021", number="2")])
    with _isolated_player(seed) as state:
        for n, choice in enumerate(([358], {"358": 1})):
            req = dict(gift_box_id=1500021, select_list={"gun_id": choice})
            out = handlers.dispatch("Giftbox/open", "42", req)
            eq(out["gun_id"], [358])
            eq(_reward_ids(out), [(5000001 + n, 358)])
            saved = state.load()
            eq(common._item_num(saved, 1500021), 1 - n)
            eq([g["is_locked"] for g in saved["gun_with_user_info"]], ["1", "0"] if n else ["1"])
        with _no_factory_writes(state):
            eq(handlers.dispatch("Giftbox/open", "42", req), {"status": 0})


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
            eq(handlers.dispatch("Gun/wishGunDevelop", "42", _WISH_SEVEN), {"_wish_error": reason, "develop_result": None, "wish_gun_with_user": None})
    with _factory_case(_factory_player()) as state:
        for slots, reason in (([], "slots"), ([0], "slots"), ([3, 3], "slots"), ([True], "slots"),
                              (["3"], "slots"), ([1], "busy"), ([17], "busy"), ("3", "slots")):
            with _no_factory_writes(state):
                req = dict(_WISH_SEVEN, build_slots=slots)
                eq(handlers.dispatch("Gun/wishGunDevelop", "42", req),
                   {"_wish_error": reason, "develop_result": None, "wish_gun_with_user": None})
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
        eq(handlers.dispatch("Gun/wishGunDevelop", "42", _WISH_SEVEN), {"_wish_error": "pool", "develop_result": None, "wish_gun_with_user": None})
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


def t_wish_quick_price():
    """同一目标可走两种 5068 配方，单价必须取活动类型，不信请求的类型。"""
    for kind, tickets, left in ((1, 4, 2), (2, 10, None), (2, 20, 0)):
        seed = _factory_player(part=10000, quick=tickets)
        for key in ("user_info", "explore_info"):
            seed[key].update(mp="20000", ammo="20000", mre="20000")
        event = seed["event_info"]["4916"]
        event["condition"] = event["condition"].replace("develop_type:1", "develop_type:%d" % kind)
        req = dict(event_id=4916, build_slots=[2, 3], if_quick=1, develop_type=3-kind)
        with _factory_case(seed) as state:
            if left is None:
                with _no_factory_writes(state):
                    _factory_request(state, "wishGunDevelop", req, "制造资源或契约不足。")
                continue
            out = _factory_request(state, "wishGunDevelop", req)
            saved = state.load()
            eq([r["slot"] for r in out["develop_result"]], [2, 3])
            eq([r["gun_with_user_id"] for r in out["develop_result"]],
               [int(r["id"]) for r in saved["gun_with_user_info"][5:]])
            eq((handlers._item_num(saved, 1), handlers._item_num(saved, 3)), (7, left))
            _factory_wallet(saved, [19800, 19200, 19200, 9600] if kind == 1
                            else [18000, 12000, 12000, 6000])


def t_automission_early_finish():
    """5039 任务 5 每轮 60 秒。早结不提交，整轮后可结算，撤销和重放不补奖。"""
    seed = _auto_seed()
    req = {"auto_mission_id": 5}
    start = 1798603200
    for elapsed, rounds in ((180, 3), (60, 1), (10, 0)):
        with _isolated_player(seed) as state, patch.object(state, "now", return_value=start) as clock:
            def finish():
                return handlers.dispatch("Automission/finishAutomission", "42", req)
            out = handlers.dispatch("Automission/startAutomission", "42",
                                    dict(req, number=3, team_ids=[1], is_quick=0))
            acts = out["auto_mission_act_info"]
            eq((len(acts), acts[0]["end_time"], acts[0]["number"]), (1, str(start + 180), "3"))
            clock.return_value = start + 10
            with _no_factory_writes(state):
                early = finish()
                eq((early["success_number"], early["add_user_exp"], early["add_gun"]), (0, 0, []))
                eq(early["auto_mission_act_info"], acts)
                eq(state.load()["auto_mission_act_info"], acts)
            clock.return_value = start + elapsed
            if not rounds:
                eq(handlers.dispatch("Automission/abortAutomission", "42", req)["auto_mission_act_info"], [])
                clock.return_value = start + 180
            out = finish()
            eq((out["success_number"], out["add_user_exp"], out["auto_mission_act_info"]),
               (rounds, 5 * rounds, []))
            saved = state.load()
            eq(saved["user_info"]["experience"], str(5 * rounds))
            eq(saved["auto_mission_act_info"], [])
            with _no_factory_writes(state):
                eq(finish()["success_number"], 0)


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
        eq(replies.count({"_wish_error": "funds", "develop_result": None, "wish_gun_with_user": None}), 7)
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


_LOGIN_HIDDEN = {
    "_career_quests", "_target_train", "_manual_read", "_gf_bingo", "_gf_bikini_vote",
    "_gf_rogue_card", "gf_zlsr", "_gf_breakout", "gf_ct", "gf_event_run", "va11_reward_steps",
    "_achievement_meta", "_build_pending", "_equip_build_pending", "_fairy_build_pending",
    "_equip_rescue_ts", "main_quest_mailed", "quest_progress", "battlepass_pt_base",
    "_squad_guide_paid", "_quick_develop_paid",
    "attendance_claim_day", "attendance_claim_ym", "_mall_purchases", "_explore_mall_month",
    "_gf_first_recharge", "_bp_wallet_revision", "_gf_theater", "theater_vote",
    "_monthlycard2_pending_days", "_monthlycard2_base_pending", "_monthlycard_held_days",
}


def _check_login_public(value):
    if isinstance(value, dict):
        eq(sorted(_LOGIN_HIDDEN.intersection(value)), [], "登录仍含内部键")
        if isinstance(value.get("user_info"), dict):
            eq("user_exp" in value["user_info"], False)
        for item in value.values():
            _check_login_public(item)
    elif isinstance(value, list):
        for item in value:
            _check_login_public(item)


def _login_player():
    d = _factory_player(selected=False)
    d["user_info"].update(lv="20", experience="0", user_exp="100")
    d["item_with_user_info"].append({"item_id": "10606", "number": "90"})
    run = dict(owner="42", mid=11832, team="1-20|", order=2, sort=3, mre=8, part=4,
               shop={"2": 1}, bag=[1, 4], expand=[301], tmp=[2], last=[0, 1, 3], total=[1, 2, 3])
    d.update(_squad_guide_paid="9999", _quick_develop_paid={"gun:1": 1},
             _gf_breakout={"run": run}, gf_ct={"4": {"won": {"10106": "101061"}, "epoch": 3}},
             gf_event_run=11, _gf_rogue_card={}, gf_zlsr={}, _gf_bingo={"periods": {}},
             _gf_bikini_vote={"type1": {"17": 2}}, _manual_read={}, _career_quests={}, _target_train={},
             _achievement_meta={"rewarded_ids": [2], "paid_ids": [2], "battle_events": [1]},
             _equip_build_pending={"2": "21"}, _fairy_build_pending={"3": "7"}, _equip_rescue_ts={"4": 5},
             quest_progress={"daily": {"develop_gun": 2}}, main_quest_mailed={"7": 1}, va11_reward_steps=["1"],
             achievement_progress={"develop_equip": 11, "accomplish_achievement_ids": "2,3"},
             targettrain_collect_user_info=[{"enemy_team_id": "21", "is_lock": "1", "order_id": "2"}],
             develop_equip_act_info={"2": {"build_slot": "2", "equip_id": "21"}},
             develop_fairy_act_info=[{"build_slot": "3", "fairy_id": "7"}],
             org_bounty_with_user=[{"get_time": "0"}, {"get_time": "7"}, None],
             battlepass_pt_item={"10606": "90"}, battlepass_pt_base={"45": "30"},
             battlepass_with_user=[dict(battlepass_id="45", is_expired="0", extra_bonus="0")],
             mission_key_with_user_info={"101061": "1", "101062": "1"},
             mission_with_user_info=[dict(mission_id="10106", id="51", is_open="1"),
                                     dict(mission_id="10107", id="52", is_open="0"),
                                     dict(mission_id="10277", id="53", is_open="1", win_counter="1")],
             trial_with_user_info={"user_id": "42"}, trial_exercise_info={"user_id": "42"},
             user_record=dict(attendance_type1_day="3", attendance_type1_time="0",
                              attendance_claim_day="1798041600", attendance_claim_ym="2026-12"),
             _public=[{"user_exp": "25", "nested": {"gf_ct": {}, "_manual_read": None, "_gf_first_recharge": {},
                                                    "_bp_wallet_revision": 1, "_monthlycard2_pending_days": 2,
                                                    "_monthlycard2_base_pending": 3, "_monthlycard_held_days": 4,
                                                    "_gf_theater": {}, "theater_vote": {}}}])
    return d


@contextmanager
def _login_case(data, mails=()):
    import event_control
    import gfserver
    st = event_control.default_state()
    st.update(campaigns={"c_-73": "permanent", "c_-24": "permanent", "c_-32": "limited"}, auto_shop=False)
    with (_isolated_player(data, mails) as state, patch.object(state, "now", return_value=1798134753),
          patch.dict(os.environ, GF_BP_NOW="2026-12-24 12:00:00"),
          patch.object(event_control, "load_state", return_value=st),
          patch.multiple(gfserver, PLAYER_DIR=str(state.L1_FILE.parent), L1_FILE=str(state.L1_FILE),
                         _L1_CACHE={"mtime": None, "text": None})):
        yield state


def _login_request(*, failed=False, pc=False):
    import gfserver
    h = gfserver.Handler.__new__(gfserver.Handler)
    h._send = lambda code, body, ctype=None: (code, body, ctype)
    session = os.urandom(16).hex()
    path = "/index.php/1000/Index/index" if pc else "/index.php/1000Index/index"
    with patch.object(gfserver, "sign_of", return_value=session), patch.object(gfserver, "logline"):
        status, body, ctype = h.serve_gateway(path, {}, b"uid=42")
    eq(status, 200)
    if failed:
        eq((ctype, body.startswith("error:0|")), ("text/plain", True))
        return
    eq(body[:1], "#")
    out = json.loads(gfserver.gfcrypto.decode(body[1:], session))
    _check_login_public(out)
    return out


def t_login_public_cache():
    """公开缓存和独立投影都不含内部键，旧经验只修副本；同时间戳换档不能沿用前一档。"""
    import gfserver
    from handlers_impl import index
    data = _login_player()
    with _login_case(data) as state:
        raw = state.L1_FILE.read_bytes()
        cold = gfserver.load_l1_text()
        with patch("builtins.open", side_effect=AssertionError("公开缓存未命中")):
            eq(gfserver.load_l1_text(), cold)
        for view in (json.loads(cold), index._login_public_data(raw)):
            _check_login_public(view)
            eq(view["_public"], [{"user_exp": "25", "nested": {}}])
        eq(json.loads(cold)["org_bounty_with_user"], [{"get_time": "7"}])
        eq(state.L1_FILE.read_bytes(), raw)
        stamp = state.L1_FILE.stat().st_mtime_ns
        state.save(dict(user_info={"lv": "1", "user_exp": "300"}))
        os.utime(state.L1_FILE, ns=(stamp, stamp))
        eq(json.loads(gfserver.load_l1_text())["user_info"], {"lv": "3", "experience": "300"})
        eq(state.load()["user_info"], {"lv": "1", "user_exp": "300"})


def t_login_public_gateway():
    """走实际结算和最终信封。突围、CT、签到、协议和工厂先投影，重登不动原账。"""
    import gfserver
    from handlers_impl import common, index
    data = _login_player()
    with _login_case(data) as state:
        for pc in (False, True):
            out = _login_request(pc=pc)
            _check_login_public(json.loads(gfserver._L1_CACHE["text"]))
            eq((out["user_info"]["lv"], out["user_info"]["experience"]), ("20", "19000"))
            eq(out["breakout_phase_with_user_info"]["breakout_phase_order"], 2)
            eq(out["mission_key_with_user_info"]["101061"], "1")
            eq(out["mission_key_with_user_info"]["101062"], "0")
            eq([r["mission_id"] for r in out["mission_with_user_info"]
                if r["mission_id"] in ("10106", "10107")], ["10106"])
            eq((out["battlepass_pt_item"]["10606"], common._item_num(out, 10606)), ("60", 60))
            eq(out["user_record"]["attendance_type1_day"], "4")
            eq(out["user_record"]["attendance_type1_time"], "1798128000")
            eq(out["user_adjutant_multi"]["single"][0]["target_id"], "1")
            eq(out["wish_gun_with_user_info"][0]["event_id"], "4916")
            for k in ("targettrain_collect_user_info", "achievement_progress", "develop_act_info",
                      "develop_equip_act_info", "develop_fairy_act_info"):
                eq(out[k], data[k], k)
            saved = state.load()
            for k in _LOGIN_HIDDEN.intersection(data):
                eq(saved[k], data[k], k)
            eq((saved["user_info"]["user_exp"], saved["user_info"]["experience"]), ("100", "0"))
            eq(saved["user_record"]["attendance_claim_day"], "1798041600")
            eq(saved["battlepass_pt_item"]["10606"], "90")
            with patch.object(state, "save", wraps=state.save) as save:
                eq(index.index_tips("42", {"tips": "item_change:1"}), {"__raw_text__": "1"})
                save.assert_not_called()
    with _login_case({"user_info": {"id": "42"}}):
        eq(_login_request()["targettrain_collect_user_info"], [])


def t_login_public_failure():
    """逐一中断可选投影。最后一步仍须清理，无法解析或过滤时只回错误。"""
    import event_control
    from handlers_impl import battle_settle, common, event_routes, index, sangvis
    with _login_case(_login_player()):
        real = event_control.patch_l1_for_response
        for module, name in ((battle_settle, "_event_graph"), (event_control, "open_campaigns"),
                             (event_routes, "project"), (sangvis, "prepare_wish_login"),
                             (index, "prepare_adjutant_login"), (index, "prepare_attendance_login"),
                             (handlers, "prepare_battlepass_login")):
            if name in ("_event_graph", "open_campaigns", "project"):
                # 故障仅发生在响应投影，前置结算也会调用这些函数。
                def fail_overlay(*args, **kwargs):
                    with patch.object(module, name, side_effect=RuntimeError(name)) as fault:
                        faults.append(fault)
                        return real(*args, **kwargs)

                faults = []
                with patch.object(event_control, "patch_l1_for_response", side_effect=fail_overlay):
                    out = _login_request()
                eq(len(faults), 1, name)
                faults[0].assert_called()
            else:
                with patch.object(module, name, side_effect=RuntimeError(name)) as fault:
                    out = _login_request()
                    fault.assert_called()
            eq(out["battlepass_pt_item"]["10606"], "60", name)
            eq(common._item_num(out, 10606), 60, name)
            eq(out["user_info"]["experience"], "19000", name)
        with patch.object(handlers, "prepare_battlepass_login", return_value='{"row":[{"_gf_bingo":1}]}'):
            eq(_login_request(), {"row": [{}], "targettrain_collect_user_info": []})
        for bad in ("{", "[]", None):
            with patch.object(handlers, "prepare_battlepass_login", return_value=bad):
                _login_request(failed=True)

    # 未建当期行时预览为零，协议投影中断不能把跨期累计数当作当期余额。
    data = _login_player()
    del data["battlepass_pt_base"], data["battlepass_with_user"]
    with _login_case(data) as state:
        for season in (None, 44):
            with (patch.object(event_control, "battlepass_override", return_value=season),
                  patch.object(handlers, "prepare_battlepass_login", side_effect=RuntimeError)):
                out = _login_request()
                eq((out["battlepass_pt_item"]["10606"], common._item_num(out, 10606)), ("0", 0))
                eq(common._item_num(state.load(), 10606), 90)


def t_login_public_business():
    """旧累计与旧增量同时存在时，保留服务器原值和奖包经验，仅隐藏公开玩家字段。"""
    import achievement_system
    from handlers_impl import common

    hook = achievement_system.after_request

    def request(route, req, total, committed):
        observed = []

        def observe(key, uid, body, resp):
            observed.append((resp, getattr(resp, "achievement_pending", False)))
            hook(key, uid, body, resp)

        with patch.object(achievement_system, "after_request", side_effect=observe):
            out = _gateway_request(state, route, req)
        (original, pending), = observed
        eq((pending, getattr(original, "achievement_pending", False)), (committed, False))
        eq(original["user_info"].get("user_exp"), old)
        eq("user_exp" in out["user_info"], False, route)
        eq((out["user_info"]["lv"], out["user_info"]["experience"]), ("20", total))
        saved = state.load()["user_info"]
        eq((saved["experience"], saved.get("user_exp")), (total, old))
        return out

    for old in ("100", None):
        data = dict(user_info=dict(id="42", lv="20", experience="19050", gem="0"),
                    rewards=[{"user_exp": "71"}], auto_mission_act_info=[
                        dict(id="3", auto_mission_id="5", team_ids="1", number="1", end_time="1")])
        if old is not None:
            data["user_info"]["user_exp"] = old
        mails = [dict(id="1", type="10", if_received="0", user_exp="37", gem="3"),
                 dict(id="2", type="10", if_received="0", user_exp="23", gem="1")]
        with _login_case(data, mails) as state:
            first = _login_request()
            eq(first["rewards"], [{"user_exp": "71"}])
            eq(first["user_info"]["experience"], "19050")
            _gateway_request(state, "Index/home", {})
            for done in (True, False):
                reply = request("Automission/finishAutomission", {"auto_mission_id": 5}, "19055", done)
                eq((reply["success_number"], reply["add_user_exp"], reply["free_exp"]),
                   (1, 5, 2) if done else (0, 0, 0))
            eq(common._item_num(state.load(), 507), 2)
            for reply in (request("Index/getResourceInMail", {"mail_with_user_id": "1"}, "19092", True),
                          request("Index/getMailResource", {"mail_id": "1"}, "19092", False)):
                eq(reply["mail_list"]["2"]["user_exp"], "23")
            eq(state.load()["user_info"]["gem"], "3")
            last = _login_request(pc=True)
            eq(last["rewards"], [{"user_exp": "71"}])
            eq(last["user_info"]["experience"], "19092")
            eq(state.load()["user_info"].get("user_exp"), old)


def t_serverlist_normal_portraits():
    """506 的 1 仍受本机 setting.txt 限制，两个节点都必须发强制原版值 2。"""
    from xml.etree import ElementTree
    import gfserver
    handler = gfserver.Handler.__new__(gfserver.Handler)
    with patch.object(handler, "_send") as send, patch.object(gfserver, "logline"):
        handler.serve_serverlist()
    send.assert_called_once()
    code, body, ctype = send.call_args.args
    eq((code, ctype), (200, "text/xml; charset=utf-8"))
    servers = ElementTree.fromstring(body).findall("server")
    eq([(s.findtext("worldId"), s.findtext("naive_switch"), s.findtext("ab_version"))
        for s in servers], [("1000", "2", "190110"), ("1001", "2", "190110")])


# ------------------------------------------------------------------ 主流程

def t_factory_retire_gateway():
    """两个 506 分解入口的批量、重发、穿戴保护和实例号复用。"""
    from handlers_impl import index, train
    data = _factory_player()
    data["equip_with_user_info"] = {str(i): dict(id=str(i), equip_id="1")
                                    for i in range(60000001, 60000051)}
    ids = list(range(60000001, 60000051))
    data["gun_with_user_info"][0]["equip4"] = str(ids[-1])
    with _factory_case(data) as state:
        with _no_factory_writes(state):
            _gateway_request(state, "Equip/retire", dict(equips=ids), "装备不存在、已锁定或正在使用，请重新选择。")
            r = _gateway_request(state, "Equip/eatEquip", dict(equip_with_user_id=ids[0], food=ids[-1:]))
            eq((r["equip_add_exp"], r["cost_item50_num"]), (0, 0))
        data["gun_with_user_info"][0]["equip4"] = "0"
        state.save(data)
        for _ in range(2):
            _gateway_request(state, "Equip/retire", dict(equips=ids), ack=True)
        saved = state.load()
        eq(saved["equip_with_user_info"], {})
        eq(saved["quest_progress"]["daily"]["recycle"], 50)
        eq([int(saved["explore_info"][k]) for k in ("mp", "ammo", "mre", "part")],
           [14808, 5210, 26166, 3376])
        eq("_factory_retired" in index._login_public_data(json.dumps(saved)), False)
        row = train._new_equip_row(saved, 1)
        eq(row["id"], "60000051")
        state.save(saved)
        with _no_factory_writes(state):
            _gateway_request(state, "Equip/retire", dict(equips=ids), ack=True)


def t_factory_locks():
    """批量设值可重放，不能把未命中的一半当成成功。"""
    for kind in ("Equip", "Chip", "Fairy", "Sangvis"):
        route = kind + "/changeLock"
        table = kind.lower() + "_with_user_info"
        data = _factory_player()
        rows = [dict(id="1", is_locked="0"), dict(id="2", is_locked="1")]
        data[table] = rows if kind == "Sangvis" else {r["id"]: r for r in rows}
        lock, unlock = ("lock_chips", "unlock_chips") if kind == "Chip" else ("lock", "unlock")
        with _factory_case(data) as state:
            for _ in range(2):
                _gateway_request(state, route, {lock: [1, 1], unlock: [2]}, ack=True)
            saved = state.load()[table]
            eq([r["is_locked"] for r in (saved if kind == "Sangvis" else saved.values())], ["1", "0"])
            with _no_factory_writes(state):
                _gateway_request(state, route, {lock: [2, 99]}, "锁定对象或参数无效，请重新选择。")


def t_factory_card_and_quick():
    """妖精占槽、越界拒绝不扣费；未完工人形只在指定快速领取时扣一张。"""
    data = _factory_player()
    data["mission_with_user_info"] = [dict(mission_id="20", is_open="1", win_counter="0")]
    data["user_info"]["max_equip_build_slot"] = "2"
    data["develop_fairy_act_info"] = [dict(build_slot="3")]
    data["develop_act_info"][0]["start_time"] = "1798134753"
    data["item_with_user_info"].append(dict(item_id="2", number="1"))
    with _factory_case(data) as state:
        with _no_factory_writes(state):
            for slot, why in [(3, "制造栏位已占用。"), (9, "制造栏位未开放。"), (False, "制造参数无效。")]:
                req = dict(build_slot=slot, mp=10, ammo=10, mre=10, part=10)
                _gateway_request(state, "Equip/develop", req, why)
        for quick, count in ((0, 0), (1, 1), (1, 0)):
            result = _factory_request(state, "finishAllDevelop", dict(is_cost_item3=quick))
            eq((result["cost_item3_num"], len(result["gun_with_user_add_list"])), (count, count))


def t_factory_function_control():
    """客户端按表 id 消费逗号串。既有记录保留，缺的铜章不能由请求补齐。"""
    from handlers_impl import index
    for count, expected in [(29, ""), (30, "3"), (59, "3"), (60, "1,3")]:
        data = _factory_player()
        data["mission_with_user_info"] = [dict(mission_id=str(i + 1), medal1="1") for i in range(count)]
        data["mission_with_user_info"].append(dict(mission_id="1", medal1="1"))
        with _factory_case(data) as state:
            result = _gateway_request(state, "Index/setFunctionControl", dict(function_unlock="13"))
            eq(result, dict(function_unlock=expected))
            saved = state.load()
            eq(saved["user_record"]["function_unlock"], expected)
            saved["mission_with_user_info"] = []
            state.save(saved)
            eq(_gateway_request(state, "Index/setFunctionControl", {}), result)
            eq(index._login_public_data(state.L1_FILE.read_text("utf8"))["user_record"]["function_unlock"],
               expected)


def t_factory_fairy_quality():
    data = _factory_player()
    data["fairy_with_user_info"] = {
        str(i): dict(id=str(i), fairy_id="1", fairy_lv="20", fairy_exp="57000", quality_exp="0",
                     quality_lv="1", passive_skill="900110") for i in (1, 2, 3)}
    with _factory_case(data) as state:
        _gateway_request(state, "Fairy/setCollect", dict(fairy_with_user_id=1, is_collect=True), ack=True)
        result = _gateway_request(state, "Fairy/eatFairy", dict(fairy_with_user_id=1, food=[2]))
        eq(result["add_fairy_exp"], 150)
        saved = state.load()["fairy_with_user_info"]
        eq((saved["1"]["is_collect"], saved["1"]["quality_exp"], saved["1"]["quality_lv"]),
           ("1", "150", "2"))
        eq("2" in saved, False)
        _gateway_request(state, "Fairy/retireFairy", dict(fairies=[3, 3]), ack=True)
        eq(list(state.load()["fairy_with_user_info"]), ["1"])


def t_factory_sangvis_gateway():
    from handlers_impl.common import _item_num
    data = _factory_player()
    data["user_info"]["gem"] = "10"
    data["item_with_user_info"].extend([dict(item_id="506", number="1000"), dict(item_id="515", number="2")])
    data["sangvis_with_user_info"] = [dict(id="1", chip1="0", chip2="22", skill1="1", sangvis_id="1001")]
    data["upgrade_act_info"] = [dict(type="3", skill="1", to_level="2", upgrade_slot="2",
                                     sangvis_with_user_id="1", end_time="1798134752")]
    with _factory_case(data) as state:
        _gateway_request(state, "Sangvis/finishUpgrade", dict(upgrade_slot=2, if_quick=0), ack=True)
        req = dict(chip_id=4001, if_quick=0, select_item={"515": 2})
        _gateway_request(state, "Sangvis/developChip", req, ack=True)
        eq(_item_num(state.load(), 515), 0)
        for cost in (2, 0):
            eq(_gateway_request(state, "Sangvis/finishDevelop", dict(chip_id=4001))["cost_gem"], cost)
        eq(state.load()["user_info"]["gem"], "8")
        for on, chip in [(1, "4001"), (0, "0")]:
            req = dict(sangvis_with_user_id=1, chip_slot=1, chip_id=4001, if_outfit=on)
            _gateway_request(state, "Sangvis/equipChip", req, ack=True)
            row = state.load()["sangvis_with_user_info"][0]
            eq((row["chip1"], row["chip2"], row["skill1"]), (chip, "22", "2"))
        with _no_factory_writes(state):
            _gateway_request(state, "Sangvis/equipChip", dict(req, chip_slot=3),
                             "请选择有效的铁血单位、芯片及槽位。")


def _145_unit(key=11, sid=1001, **fields):
    row = dict(id=str(key), sangvis_id=str(sid), sangvis_level="100", sangvis_advance="3",
               sangvis_resolution="0", sangvis_resolution_level="0", life="123", number="1",
               is_locked="0", skill1="1", skill2="1", skill3="1", skill_advance="1", chip1="0", chip2="0")
    row.update(fields)
    return row


def _145_player(*units, **fields):
    d = _player()
    d["user_info"].update(max_upgrade_slot="2", gem="30")
    d.update(sangvis_with_user_info=list(units) or [_145_unit()], upgrade_act_info=[],
             sangvis_chip_with_user_info=[dict(chip_id=str(i), sangvis_with_user_id="0",
                                               chip_slot="0", dev_time="1") for i in (1001, 1002)])
    d["item_with_user_info"].extend(dict(item_id=str(k), number=str(n))
                                    for k, n in ((514, 1000), (515, 2000), (516, 1000),
                                                 (8, 4), (47, 20), (506, 2000)))
    d.update(fields)
    return d


def _145_reject(state, path, req, msg):
    with _no_factory_writes(state):
        _gateway_request(state, path, req, msg)


def _145_items(d, *ids):
    return tuple(sum(int(v["number"]) for v in d["item_with_user_info"]
                     if str(v["item_id"]) == str(i)) for i in ids)


def t_145_advance():
    """5094→5097 全部 67 种。生命常数按 506 指令和配置独立计算。"""
    from handlers_impl import activity, sangvis
    for star, ids in ((1, range(3001, 3011)), (3, range(1001, 1031)),
                      (2, [*range(2001, 2007), *range(2008, 2019), *range(9001, 9010), 90001])):
        eq([sangvis._sangvis_star(i) for i in ids], [star] * len(ids))
    for sid, life, star in ((3001, "80", "1"), (2001, "64", "2"), (1001, "514", "3")):
        row = activity._new_sangvis_row(_player(), sid)
        eq((row["sangvis_advance"], row["life"], row["sangvis_resolution"], row["number"]),
           (star, life, "0", "1"))
    path, req = "Sangvis/advance", dict(sangvis_with_user_id=11)
    for sid, old, level, pay, hp, new, life in (
            (3001, 1, 10, 50, 85, 2, 89), (3001, 0, 10, 50, 43, 2, 46),
            (2001, 0, 30, 100, 78, 3, 82), (9001, 2, 30, 100, 3228, 3, 3546),
            (90001, 0, 30, 100, 0, 3, 0), (1001, 0, 70, 300, 828, 4, 877),
            (1001, 3, 70, 300, 123, 4, 131), (1001, 4, 90, 450, 0, 5, 0)):
        u = _145_unit(sid=sid, sangvis_advance=str(old), sangvis_level=str(level - 1),
                      life=str(hp), skill_advance="0")
        with _login_case(_145_player(u)) as state, patch.dict(sangvis._SANGVIS_ADVANCE_LAST, {}, clear=True):
            _145_reject(state, path, req, "进阶需要达到%d级。" % level)
            state.mutate(lambda d: d["sangvis_with_user_info"][0].update(sangvis_level=str(level)))
            result = _gateway_request(state, path, req)
            eq(result["status"] is True, True)
            eq(result.get("needBossPerform"), new == 5)
            for data in (state.load(), _login_request()):
                row = data["sangvis_with_user_info"][0]
                eq((row["sangvis_advance"], row["life"], row["number"], _145_items(data, 514)),
                   (str(new), str(life), "1", (1000 - pay,)), str(sid))
                if new == 4:
                    eq(row["skill_advance"], "1")
            _145_reject(state, path, req, "融合势力单位已满星。" if new == 5 else "刚完成进阶，请确认当前星级。")


def t_145_advance_guard():
    from handlers_impl import sangvis, shop
    path, req = "Sangvis/advance", dict(sangvis_with_user_id=11)
    with _factory_case(_145_player()) as state, patch.dict(sangvis._SANGVIS_ADVANCE_LAST, {}, clear=True):
        for invalid in (0, -1, True, 11.0, 2**63, None):
            _145_reject(state, path, dict(sangvis_with_user_id=invalid), "融合势力单位不存在或归属异常。")
        for change, msg in ((dict(is_locked="1"), "融合势力单位已锁定。"),
                            (dict(sangvis_id="9999"), "融合势力星级或类型配置异常。"),
                            (dict(sangvis_advance="5"), "融合势力单位已满星。")):
            state.save(_145_player(_145_unit(**change)))
            _145_reject(state, path, req, msg)
        state.save(_145_player(sangvis_team_with_user_info=[dict(info={"1": req})]))
        _145_reject(state, path, req, "融合势力单位在队或使用中。")
        state.save(_145_player())
        with patch.object(sangvis, "_stc_zip_rows", return_value=[]):
            _145_reject(state, path, req, "融合势力星级或类型配置异常。")
        state.mutate(lambda d: state.add_item(d, 514, -701))
        _145_reject(state, path, req, "融合势力进阶材料不足。")
        state.mutate(lambda d: state.add_item(d, 514, 1))
        _gateway_request(state, path, req)
        eq(_145_items(state.load(), 514), (0,))
        state.save(_145_player(_145_unit(), _145_unit(12, 3001), _145_unit(13, 9001)))
        with patch.object(shop, "sangvis_reward_map", return_value={}):
            _gateway_request(state, "Sangvis/retireSangvis", dict(sangvises=[11, 12, 13]), ack=True)
        eq(_145_items(state.load(), 512, 513), (110, 100))


def t_145_resolution():
    path = "Sangvis/resolution"
    req = dict(sangvis_with_user_id=11, sangvis_list=[12])
    unit = _145_unit(sid=3001, sangvis_advance="1", sangvis_level="10", life="85")
    with _login_case(_145_player(unit, _145_unit(12, 3001))) as state:
        for raw in ([], [11], [12, 12], [True], [-1], [12.0], {"12": 1}, 12):
            _145_reject(state, path, dict(req, sangvis_list=raw), "请选择有效且不重复的解析素材。")
        _145_reject(state, path, dict(req, sangvis_list=[12, 13]), "解析素材数量不符。")
        for material, why in ((_145_unit(12, 1001), "解析素材必须为同一型号。"),
                              (_145_unit(12, 3001, is_locked="1"), "融合势力单位已锁定。"),
                              (_145_unit(12, 3001, chip1="1001"), "请先卸下素材的战术芯片。")):
            state.save(_145_player(unit, material))
            _145_reject(state, path, req, why)
        for n in (11, 12):
            team = dict(info={"1": dict(sangvis_with_user_id=n)})
            state.save(_145_player(unit, _145_unit(12, 3001), sangvis_team_with_user_info=[team]))
            _145_reject(state, path, req, "融合势力单位在队或使用中。")
        for a, b in (("3", "4"), ("4", "4")):
            bad = dict(unit, sangvis_resolution=a, sangvis_resolution_level=b)
            state.save(_145_player(bad, _145_unit(12, 3001)))
            _145_reject(state, path, req, "解析已满级或配置异常。")
        state.save(_145_player(unit, _145_unit(12, 3001)))
        _gateway_request(state, path, req, ack=True)
        rows = _login_request()["sangvis_with_user_info"]
        eq(len(rows), 1)
        eq([rows[0][k] for k in ("sangvis_resolution", "sangvis_resolution_level", "number", "life")],
           ["1", "1", "2", "170"])
        _145_reject(state, path, req, "融合势力单位不存在或归属异常。")
        state.save(_145_player(_145_unit(), _145_unit(12)))
        _gateway_request(state, path, req, ack=True)
        eq(state.load()["sangvis_with_user_info"][0]["number"], "1")


_145_START = "Sangvis/skillUpgrade"
_145_FINISH = "Sangvis/finishUpgrade"
_145_TRAIN = dict(sangvis_with_user_id=11, upgrade_slot=1, skill=1, if_quick=0, to_level=2)
_145_QUICK = dict(user_id=42, upgrade_slot=1, if_quick=1)


def t_145_skills():
    """按技能实际组逐一过 CheckONE，覆盖 5046、5001 和 5006 的二技能来源。"""
    with _login_case(_145_player(_145_unit(sangvis_advance="4"))) as state:
        for skill, field, balance in ((1, "skill1", 1700), (2, "skill2", 1400),
                                      (3, "skill3", 1000), (4, "skill_advance", 600)):
            req = dict(_145_TRAIN, skill=skill)
            _gateway_request(state, _145_START, req, ack=True)
            data = state.load()
            u = data["sangvis_with_user_info"][0]
            eq((u[field], u.get("skill4"), _145_items(data, 515, 516, 8), data["upgrade_act_info"]),
               ("2", None, (balance, 1000, 4), []))
            _145_reject(state, _145_START, req, "技能不存在、已满级或目标等级无效。")
        eq(_login_request()["sangvis_with_user_info"][0]["skill_advance"], "2")
        from handlers_impl import sangvis
        real = sangvis._stc_zip_rows
        with patch.object(sangvis, "_stc_zip_rows", side_effect=lambda name: [] if name == "5001" else real(name)):
            _145_reject(state, _145_START, dict(_145_TRAIN, to_level=3), "技能训练配置缺失。")
        for sid, slot, cur, to, expected in (
                (1003, 2, 5, 6, (1300, 1000, 3)), (1003, 1, 9, 10, (2000, 500, 3)),
                (1005, 2, 5, 6, (1200, 1000, 3)), (2001, 3, 3, 5, (2000, 400, 4)),
                (3001, 4, 0, 3, (1000, 1000, 4)), (1001, 1, 5, 7, (1200, 800, 2))):
            field = "skill_advance" if slot == 4 else "skill%d" % slot
            u = _145_unit(sid=sid, sangvis_advance="4", **{field: str(cur)})
            state.save(_145_player(u))
            _gateway_request(state, _145_START, dict(_145_TRAIN, skill=slot, to_level=to, if_quick=1), ack=True)
            d = state.load()
            eq((_145_items(d, 515, 516, 8), d["sangvis_with_user_info"][0][field]), (expected, str(to)))
            eq(d["sangvis_with_user_info"][0]["skill1"], str(to) if slot == 1 else "1")


def t_145_skill_guard():
    with _factory_case(_145_player()) as state:
        for req in ({}, dict(skill=True), dict(upgrade_slot=0), dict(upgrade_slot=-1), dict(skill=5),
                    dict(if_quick=3), dict(if_quick=False), dict(to_level=2.0), dict(sangvis_with_user_id=2**63)):
            _145_reject(state, _145_START, dict(_145_TRAIN, **req) if req else {}, "融合势力训练参数无效。")
        _145_reject(state, _145_START, dict(_145_TRAIN, upgrade_slot=3), "训练槽尚未解锁。")
        _145_reject(state, _145_START, dict(_145_TRAIN, skill=4), "第四技能尚未解锁。")
        for sid, skill, target in ((3001, 1, 2), (9002, 4, 2), (1001, 3, 6), (1001, 1, 11)):
            state.save(_145_player(_145_unit(sid=sid, sangvis_advance="4")))
            _145_reject(state, _145_START, dict(_145_TRAIN, skill=skill, to_level=target),
                        "技能不存在、已满级或目标等级无效。")
        for item, amount in ((515, 1201), (516, 801), (8, 3)):
            d = _145_player(_145_unit(skill1="5"))
            state.add_item(d, item, -amount)
            state.save(d)
            _145_reject(state, _145_START, dict(_145_TRAIN, to_level=7, if_quick=1),
                        "技能训练资料或快速训练契约不足。")
        for key in ("gun_with_user_id", "fairy_with_user_id", "sangvis_with_user_id"):
            old = dict(upgrade_slot="1", end_time="1798206753", **{key: "12"})
            state.save(_145_player(upgrade_act_info=[old]))
            _145_reject(state, _145_START, _145_TRAIN, "训练槽已占用。")


def t_145_queue():
    req = dict(_145_TRAIN, to_level=7)
    normal = dict(_145_QUICK, if_quick=0)
    error = "请确认训练队列、完成时间及快速训练契约。"
    with _login_case(_145_player(_145_unit(skill1="5"))) as state:
        _gateway_request(state, _145_START, req, ack=True)
        data = state.load()
        eq(_145_items(data, 515, 516, 8), (1200, 800, 4))
        eq(data["upgrade_act_info"], [dict(user_id="42", gun_with_user_id="0", skill="1",
                                          upgrade_slot="1", fairy_with_user_id="0", sangvis_with_user_id="11",
                                          end_time="1798206753", type="3", to_level="7", timed="2",
                                          dur="72000", coins='{"515": 800, "516": 200}')])
        eq(_login_request()["upgrade_act_info"], data["upgrade_act_info"])
        _145_reject(state, _145_START, req, "训练槽已占用。")
        _145_reject(state, _145_START, dict(req, upgrade_slot=2), "融合势力单位在队或使用中。")
        for route, key in (("Gun", "gun_with_user_id"), ("Fairy", "fairy_with_user_id")):
            _145_reject(state, route + "/skillUpgrade", dict(req, **{key: 1}), "该训练槽已有融合势力任务。")
        _145_reject(state, _145_FINISH, normal, error)
        _145_reject(state, _145_FINISH, dict(_145_QUICK, sangvis_with_user_id=12), error)
        _145_reject(state, _145_FINISH, dict(_145_QUICK, upgrade_slot=2), error)
        _145_reject(state, _145_FINISH, dict(normal, user_id=43), "训练归属不符。")
        state.mutate(lambda d: state.add_item(d, 8, -4))
        _145_reject(state, _145_FINISH, _145_QUICK, error)
        state.save(data)
        _gateway_request(state, _145_FINISH, _145_QUICK, ack=True)
        _145_reject(state, _145_FINISH, _145_QUICK, error)
        view = _login_request()
        eq((view["upgrade_act_info"], view["sangvis_with_user_info"][0]["skill1"], _145_items(view, 8)),
           ([], "7", (3,)))
        for quick in (0, 1):
            state.save(data)
            with patch.object(state, "now", return_value=1798206752):
                _145_reject(state, _145_FINISH, normal, error)
            with patch.object(state, "now", return_value=1798206753):
                _gateway_request(state, _145_FINISH, dict(normal, if_quick=quick), ack=True)
                eq(_145_items(state.load(), 8), (4,))
        state.save(data)
        with patch.object(state, "now", return_value=1798206753):
            eq(_login_request()["sangvis_with_user_info"][0]["skill1"], "7")
            eq(state.load()["upgrade_act_info"], [])
            _145_reject(state, _145_FINISH, normal, error)
            for bad in (dict(end_time="bad"), dict(end_time="0"), dict(sangvis_with_user_id="99"),
                        dict(user_id="43"), dict(skill="5"), dict(to_level="15")):
                act = dict(data["upgrade_act_info"][0], **bad)
                state.save(dict(data, upgrade_act_info=[act]))
                _145_reject(state, _145_FINISH, _145_QUICK, error)
                eq(_login_request()["upgrade_act_info"], [act])
                eq(_145_items(state.load(), 8), (4,))
            u = _145_unit(sangvis_advance="4")
            act = dict(data["upgrade_act_info"][0], skill="4", to_level="3")
            state.save(_145_player(u, upgrade_act_info=[act]))
            result = _login_request()["sangvis_with_user_info"][0]
            eq((result["skill1"], result["skill_advance"], "skill4" in result), ("1", "3", False))


_145_CHIP = dict(sangvis_with_user_id=11, chip_id=1001, chip_slot=1, if_outfit=1)


def t_145_chips():
    path = "Sangvis/equipChip"
    unit = _145_unit(sangvis_advance="4")
    with _login_case(_145_player(unit, _145_unit(12))) as state:
        def wear(chip, slot, on, who=11):
            _gateway_request(state, path, dict(sangvis_with_user_id=who, chip_slot=slot,
                                               chip_id=chip, if_outfit=on), ack=True)

        def bindings(data, units, chips):
            eq([(u["chip1"], u["chip2"]) for u in data["sangvis_with_user_info"]], units)
            eq([(v["sangvis_with_user_id"], v["chip_slot"]) for v in data["sangvis_chip_with_user_info"]], chips)

        zero = ("0", "0")
        wear(1001, 1, 1)
        with _no_factory_writes(state):
            wear(1001, 1, 1)
        eq(state.load()["_career_quests"]["events"]["sangvis_wear_chip"], 1)
        wear(1001, 2, 1)
        wear(1002, 2, 1)
        bindings(_login_request(), [("0", "1002"), zero], [zero, ("11", "2")])
        wear(1002, 2, 0)
        with _no_factory_writes(state):
            wear(1002, 2, 0)
        _145_reject(state, path, dict(_145_CHIP, chip_id=4001), "未持有该战术芯片或研发尚未完成。")
        bindings(_login_request(), [zero, zero], [zero, zero])
        wear(1002, 1, 1, who=12)
        wear(1002, 1, 0, who=12)
        wear(1002, 1, 1)
        bindings(state.load(), [("1002", "0"), zero], [zero, ("11", "1")])
        _gateway_request(state, "Sangvis/retireSangvis", dict(sangvises=[11]), ack=True)
        bindings(state.load(), [zero], [zero, zero])
        for side in ("chip", "unit"):
            d = _145_player(unit)
            if side == "chip":
                d["sangvis_chip_with_user_info"][0].update(sangvis_with_user_id="11", chip_slot="1")
            else:
                d["sangvis_with_user_info"][0]["chip1"] = "1001"
            state.save(d)
            bindings(_login_request(), [("1001", "0")], [("11", "1"), zero])
            eq(state.load()["sangvis_chip_with_user_info"], d["sangvis_chip_with_user_info"])
            eq(state.load()["sangvis_with_user_info"], d["sangvis_with_user_info"])
            wear(1001, 1, 0)
            bindings(_login_request(), [zero], [zero, zero])


def t_145_chip_guard():
    path = "Sangvis/equipChip"
    error = "请选择有效的铁血单位、芯片及槽位。"
    conflict = "芯片归属或槽位冲突，请重新同步。"
    missing = "未持有该战术芯片或研发尚未完成。"
    off = dict(_145_CHIP, if_outfit=0)
    with _factory_case(_145_player()) as state:
        for change in (dict(chip_slot=3), dict(chip_slot=1.0), dict(if_outfit=True),
                       dict(chip_id=[]), dict(chip_id=2**63), dict(sangvis_with_user_id=False)):
            _145_reject(state, path, dict(_145_CHIP, **change), error)
        _145_reject(state, path, dict(_145_CHIP, chip_slot=2), "队长槽位未解锁或芯片类别不符。")
        state.save(_145_player(_145_unit(sid=3001)))
        _145_reject(state, path, _145_CHIP, error)
        c = _145_player()["sangvis_chip_with_user_info"][0]
        for rows in ({1001: c}, [c, c], [], [dict(c, user_id="43")]):
            state.save(_145_player(sangvis_chip_with_user_info=rows))
            _145_reject(state, path, _145_CHIP, missing)
        state.save(_145_player(sangvis_chip_with_user_info=[dict(c, chip_id="9999")]))
        _145_reject(state, path, dict(_145_CHIP, chip_id=9999), error)
        for other in (False, True):
            d = _145_player(_145_unit(chip1="1001" if other else "1002"), _145_unit(12, chip2="1001" if other else "0"))
            d["sangvis_chip_with_user_info"][0].update(sangvis_with_user_id="12" if other else "11",
                                                       chip_slot="2" if other else "1")
            state.save(d)
            _145_reject(state, path, off, conflict)
        for quick in (0, 1):
            state.save(_145_player())
            req = dict(_145_CHIP, chip_id=4001)
            _gateway_request(state, "Sangvis/developChip", dict(chip_id=4001, if_quick=quick), ack=True)
            if not quick:
                _145_reject(state, path, req, missing)
                with patch.object(state, "now", return_value=1798135053):
                    _gateway_request(state, "Sangvis/finishDevelop", dict(chip_id=4001, if_quick=0))
            with patch.object(state, "now", return_value=1798135054):
                _gateway_request(state, path, req, ack=True)
                eq(state.load()["sangvis_with_user_info"][0]["chip1"], "4001")


_145_ACCEPT = "Theater/startTheaterExercise"
_145_AREA = dict(theater_area_id=1311)
_145_WITHDRAW = "Theater/withdrawExercise"
_145_BATTLE = "Theater/startTheaterBattle"


def _145_hall(state, eid=13):
    view = _gateway_request(state, "Theater/data", dict(theater_event_id=eid))
    log = view["theater_event_log"]
    eq(type(log), dict)
    eq(set(log), {"theater_event_id", "ap", "last_withdraw_time", "theater_cycle_withdraw_num",
                  "battle_pt", "construction_pt", "incident_pt"})
    eq(all(type(v) is int for v in log.values()), True)
    for key in ("theater_info", "theater_teams_info", "theater_construction_info",
                "theater_incident_info", "theater_area_type2_log"):
        eq(type(view[key]), list)
    _check_login_public(view)
    return view


def t_145_theater():
    with _login_case(_145_player()) as state, patch.object(state, "now", return_value=1725310800) as now:
        hall = _145_hall(state)
        eq(hall["theater_event_log"], dict(theater_event_id=13, battle_pt=0, construction_pt=0, incident_pt=0,
                                           ap=2, last_withdraw_time=0, theater_cycle_withdraw_num=0))
        eq(hall["theater_info"], [dict(theater_id=i, battle_pt=0, is_open=i != 134) for i in range(131, 135)])
        for k in ("theater_teams_info", "theater_incident_info", "theater_construction_info", "theater_area_type2_log"):
            eq(hall[k], [])
        wave = dict(theater_teams=[dict(team_id=1)], squads=[], if_fairy=0)
        no_run = "没有匹配的战区行动。"
        _145_reject(state, _145_BATTLE, wave, no_run)
        _145_reject(state, _145_WITHDRAW, {}, no_run)
        for area in (1341, 1211, True, -1, 0, 99):
            _145_reject(state, _145_ACCEPT, dict(theater_area_id=area), "请选择已开放的战区区域。")
        _gateway_request(state, _145_ACCEPT, _145_AREA, ack=True)
        _145_reject(state, _145_ACCEPT, _145_AREA, "已有进行中的战区行动。")
        _145_reject(state, _145_BATTLE, dict(wave, theater_teams=[]), "战区出战队伍无效。")
        for _ in range(2):
            _gateway_request(state, _145_BATTLE, wave, ack=True)
            eq(_145_hall(state)["theater_event_log"]["ap"], 1)
        login = _login_request()
        eq(login["theater_exercise_info"]["theater_area_id"], 1311)
        eq(login["theater_exercise_info"]["theater_teams"], wave["theater_teams"])
        with _no_factory_writes(state):
            _gateway_request(state, _145_BATTLE, wave, ack=True)
        eq(login["theater_event_log"]["ap"], 1)
        eq(_gateway_request(state, "Theater/balance", {})["ap"], 1)
        _gateway_request(state, "Theater/finishExercise", {}, ack=True)
        _145_reject(state, _145_WITHDRAW, {}, no_run)
        _gateway_request(state, _145_ACCEPT, _145_AREA, ack=True)
        _gateway_request(state, _145_BATTLE, wave, ack=True)
        _gateway_request(state, "Theater/abortExercise", {}, ack=True)
        _145_reject(state, _145_ACCEPT, _145_AREA, "战区行动次数不足。")
        for ts in (1725379200, 1725393599):
            now.return_value = ts
            eq(_145_hall(state)["theater_event_log"]["ap"], 0)
            eq(_login_request()["theater_event_log"]["ap"], 0)
        for ts in (1725393600, 1725397199):
            now.return_value = ts
            eq(_login_request()["theater_event_log"]["ap"], 2)
            eq(_145_hall(state)["theater_event_log"]["ap"], 2)
            _145_reject(state, _145_ACCEPT, _145_AREA, "战区结算期间无法出击。")
        now.return_value = 1725397200
        for count in range(1, 6):
            _gateway_request(state, _145_ACCEPT, _145_AREA, ack=True)
            _gateway_request(state, _145_WITHDRAW, {}, ack=True)
            _145_reject(state, _145_WITHDRAW, {}, no_run)
            log = _145_hall(state)["theater_event_log"]
            eq((log["ap"], log["last_withdraw_time"], log["theater_cycle_withdraw_num"]), (2, 1725397200, count))
        _gateway_request(state, _145_ACCEPT, _145_AREA, ack=True)
        _145_reject(state, _145_WITHDRAW, {}, "战区撤退次数不足或不可退点。")
        now.return_value += 86400
        _145_reject(state, _145_WITHDRAW, {}, no_run)
        log = _145_hall(state)["theater_event_log"]
        eq((log["ap"], log["theater_cycle_withdraw_num"], log["last_withdraw_time"]), (2, 0, 1725397200))
        eq("theater_exercise_info" in _login_request(), False)


def t_145_theater_legacy():
    import event_control
    from handlers_impl import explore
    block = dict(theater_event_id="13", theater_event_log=dict(ap="0", battle_pt="8", construction_pt=4, incident_pt=3),
                 theater_vote={"12": "101"}, theater_info=[dict(theater_id=131, battle_pt="9000000000", is_open=True)],
                 theater_incident_info=[dict(incident_id="12")],
                 theater_construction_info=[dict(theater_id=131, construction_group_id="1311", user_pt=22)],
                 theater_area_type2_log=[dict(theater_area_id=1311, best_pt="90")])
    d = _145_player(theater_exercise_info=block, theater_with_user_info=[dict(theater_id=132, battle_pt=111)])
    with _login_case(d) as state, patch.object(state, "now", return_value=1725310800) as now:
        for bad in (-1, 0, True, 13.0, 2**31):
            _145_reject(state, "Theater/data", dict(theater_event_id=bad), "战区活动编号无效。")
        for control in (-1, 12):
            with patch.object(event_control, "load_state", return_value=dict(theater=control)):
                _145_reject(state, "Theater/data", dict(theater_event_id=13), "战区活动未开放或活动编号无效。")
        with patch.object(explore, "_stc_zip_rows", return_value=[]):
            _145_reject(state, "Theater/data", dict(theater_event_id=13), "战区活动未开放或活动编号无效。")
        view = _145_hall(state)
        eq([v["battle_pt"] for v in view["theater_info"]], [9000000000, 111, 0, 0])
        eq(view["theater_construction_info"], [dict(theater_id=131, construction_group_id=1311,
                                                   user_pt=22, lv=0, init_pt=0, pt=0)])
        eq(view["theater_area_type2_log"], [dict(theater_area_id=1311, best_pt=90)])
        eq(view["theater_incident_info"], [dict(incident_id=12)])
        eq(view["theater_event_log"]["ap"], 0)
        eq(_login_request()["theater_event_log"], view["theater_event_log"])
        vote = dict(incident_id=13, selection_id=101, num=2)
        state.mutate(lambda v: state.add_item(v, 47, -1))
        _145_reject(state, "Theater/vote", vote, "战区侦察材料不足。")
        state.mutate(lambda v: state.add_item(v, 47, 1))
        _gateway_request(state, "Theater/vote", vote, ack=True)
        _145_reject(state, "Theater/vote", vote, "战区侦察参数无效或已投票。")
        eq((_145_items(state.load(), 47), _145_hall(state)["theater_event_log"]["ap"]), ((0,), 0))
        now.return_value = 1717257600  # 第十二期
        eq(_145_hall(state, 12)["theater_event_log"]["ap"], 2)
        now.return_value = 1725310800
        eq(_145_hall(state)["theater_event_log"], view["theater_event_log"])
        now.return_value += 86400
        eq(_145_hall(state)["theater_event_log"], dict(view["theater_event_log"], ap=2))
        state.save(_145_player(theater_exercise_info=dict(theater_event_id="13", theater_area_id=1311, ap=1)))
        eq(_login_request()["theater_exercise_info"]["theater_area_id"], 1311)
        _145_reject(state, _145_WITHDRAW, {}, "战区撤退次数不足或不可退点。")
        _gateway_request(state, "Theater/abortExercise", {}, ack=True)
        eq(_145_hall(state)["theater_event_log"]["ap"], 1)
        now.return_value = 1798134753
        _145_reject(state, "Theater/data", dict(theater_event_id=13), "战区活动未开放或活动编号无效。")


def t_145_races():
    """真实文件双线程争用。两路从同一屏障放行，逐单查余额与归属。"""
    from threading import Barrier
    from handlers_impl import sangvis

    def race(path, req, other=None):
        ready = Barrier(2)

        def run(body):
            ready.wait(timeout=10)
            return handlers.dispatch(path, "42", body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, [req, other or req]))
        ok = (lambda v: isinstance(v, dict) and v.get("status") is True) if path == "Sangvis/advance" else (lambda v: v == [])
        eq(sum(ok(v) for v in results), 1, path)
        eq(sum(isinstance(v, dict) and v.get("__raw_text__", "").startswith("error:202|")
               for v in results), 1, path)

    with (_factory_case(_145_player()) as state, patch.dict(sangvis._SANGVIS_ADVANCE_LAST, {}, clear=True),
          patch.object(state, "now", return_value=1725310800)):
        race("Sangvis/advance", dict(sangvis_with_user_id=11))
        eq(_145_items(state.load(), 514), (700,))
        state.save(_145_player(_145_unit(), _145_unit(12)))
        race("Sangvis/resolution", dict(sangvis_with_user_id=11, sangvis_list=[12]))
        eq([u["sangvis_resolution"] for u in state.load()["sangvis_with_user_info"]], ["1"])
        state.save(_145_player(_145_unit(skill1="5")))
        race(_145_START, dict(_145_TRAIN, to_level=7))
        eq(_145_items(state.load(), 515, 516), (1200, 800))
        eq(len(state.load()["upgrade_act_info"]), 1)
        race(_145_FINISH, _145_QUICK)
        eq((_145_items(state.load(), 8), state.load()["upgrade_act_info"]), ((3,), []))
        state.save(_145_player(_145_unit(), _145_unit(12)))
        race("Sangvis/equipChip", _145_CHIP, dict(_145_CHIP, sangvis_with_user_id=12))
        d = state.load()
        eq([u["id"] for u in d["sangvis_with_user_info"] if u["chip1"] == "1001"],
           [d["sangvis_chip_with_user_info"][0]["sangvis_with_user_id"]])
        _gateway_request(state, _145_ACCEPT, _145_AREA, ack=True)
        _gateway_request(state, "Theater/finishExercise", {}, ack=True)
        race(_145_ACCEPT, _145_AREA, dict(theater_area_id=1321))
        eq(_145_hall(state)["theater_event_log"]["ap"], 0)
        race(_145_WITHDRAW, {})
        eq(_145_hall(state)["theater_event_log"]["ap"], 1)


def t_145_rollback():
    """L1 临时写和替换失败均不可留下扣费、幽灵占槽、去抖或撤退记录。"""
    from pathlib import Path
    from handlers_impl import sangvis

    with (_factory_case(_145_player(_145_unit(skill1="5"), _145_unit(12))) as state,
          patch.dict(sangvis._SANGVIS_ADVANCE_LAST, {}, clear=True),
          patch.object(state, "now", return_value=1725310800)):
        def fault(path, req):
            before = state.L1_FILE.read_bytes()
            for method in ("write_text", "replace"):
                with patch.object(Path, method, side_effect=OSError("synthetic failure")) as fail:
                    _gateway_request(state, path, req, "结算异常，请重新登录确认库存。")
                    eq(fail.called, True)
                eq(state.L1_FILE.read_bytes() == before, True, path)
                eq(state.L1_TMP.exists(), False)

        fault("Sangvis/advance", dict(sangvis_with_user_id=11))
        fault("Sangvis/resolution", dict(sangvis_with_user_id=11, sangvis_list=[12]))
        fault("Sangvis/equipChip", _145_CHIP)
        _gateway_request(state, "Sangvis/equipChip", _145_CHIP, ack=True)
        fault("Sangvis/equipChip", dict(_145_CHIP, chip_id=1002))
        fault(_145_START, dict(_145_TRAIN, to_level=7))
        fault("Theater/data", dict(theater_event_id=13))
        _gateway_request(state, "Sangvis/advance", dict(sangvis_with_user_id=11))
        eq(_145_items(state.load(), 514), (700,))
        _gateway_request(state, _145_START, dict(_145_TRAIN, to_level=7), ack=True)
        fault(_145_FINISH, _145_QUICK)
        _gateway_request(state, _145_FINISH, _145_QUICK, ack=True)
        eq(_145_items(state.load(), 8), (3,))
        fault(_145_ACCEPT, _145_AREA)
        _gateway_request(state, _145_ACCEPT, _145_AREA, ack=True)
        fault(_145_WITHDRAW, {})
        eq(_145_hall(state)["theater_event_log"]["ap"], 1)
        _gateway_request(state, _145_WITHDRAW, {}, ack=True)
        eq(_145_hall(state)["theater_event_log"]["ap"], 2)


def t_factory_repair_envelopes():
    from handlers_impl.common import _item_num
    for quick in (0, 1):
        data = _factory_player()
        data["squad_with_user_info"] = {"31": dict(id="31", squad_id="1", life="1", squad_level="1")}
        data["vehicle_with_user_info"] = {"41": dict(id="41", vehicle_id="1", life="1", hp="450")}
        data["item_with_user_info"].append(dict(item_id="4", number="20"))
        with _factory_case(data) as state:
            for action, targets in [("Squad/fixSquads", dict(fix_squads={"31": 2})),
                                    ("Vehicle/fix", dict(fix_vehicle_list={"1": 1}))]:
                result = _gateway_request(state, action, dict(targets, if_quick=quick), ack=bool(quick))
                if not quick:
                    eq(type(result), list)
                    eq(len(result), 1)
                    eq(result[0]["squad_fix_slot"], 2 if action.startswith("Squad/") else 1)
            if not quick:
                _gateway_request(state, "Squad/quickFix", dict(fix_slot=2), ack=True)
                with _no_factory_writes(state):
                    _gateway_request(state, "Squad/quickFix", dict(fix_slot=2), "未找到正在维修的部队。")
            eq(state.load()["squad_fix_act_info"], [])
            eq(_item_num(state.load(), 4), 0 if quick else 10)


@contextmanager
def _chapter_case(**seed):
    import event_control as ev
    from handlers_impl import battle, battle_settle as bs
    data = dict(user_info=dict(id="42", level="80", lv="80", gem="10", core="0"),
                mission_with_user_info=[], mission_key_with_user_info={}, item_with_user_info=[])
    data.update(seed)
    with (_isolated_player(data) as state, patch.dict(bs._BATTLE, {}, clear=True),
          patch.dict(bs._LAST_MISSION_RESULT, {}, clear=True),
          patch.object(battle, "_BATTLE_STATE_PATH", state.L1_FILE.with_name("battle_state.json")),
          patch.object(bs, "MISSION_REWARD_LEDGER_FILE", str(state.L1_FILE.with_name("ledger.json"))),
          patch.object(ev, "load_state", return_value=ev.default_state()),
          patch.object(state, "now", return_value=1798646400)):
        yield state


def _chapter_boards():
    """--stc 不含 map_spots.json，用同版 5002 的点位、归属、道路、敌队构造初始盘面。"""
    from handlers_impl import common
    maps = {}
    for r in common._stc_zip_rows(5002):
        if 11883 <= r[1] <= 11988:
            maps.setdefault(str(r[1]), []).append((r[0], r[9], r[2], r[4], r[7], r[21]))
    eq(len(maps["11983"]), 50)
    eq(sum(bool(r[4]) for r in maps["11983"]), 28)
    return maps


def _chapter_battle(mid, req):
    """模拟移动和客户端战斗结果，出击、击破、判胜、结算与重送走实际路由。"""
    from handlers_impl import battle_settle as bs
    points = bs._map_spots(mid)
    home = next(sid for sid, side, *_ in points if side == 1)
    req["spots"] = [{"spot_id": home, "team_id": 1}]
    eq(handlers.dispatch("Mission/startMission", "42", req).get("result"), True, str(mid))
    eq(bs._mission_lose_check(mid), (False, ""), str(mid))
    battle = bs._BATTLE
    if mid in (11919, 11926, 11931):
        spot = {11919: 87978, 11926: 88049, 11931: 88120}[mid]
        reply = handlers.dispatch("Mission/saveHostage", "42", dict(spot_id=spot, hostage_id=9109))
    elif mid in (11935, 11950, 11953, 11958, 11963, 11983):
        turns = 4 if mid in (11953, 11958, 11963) else 2
        for turn in range(2, turns + 1):
            reply = handlers.dispatch("Mission/startTurn", "42", {})
            eq("mission_win_result" in reply, turn == turns, str(mid))
    else:
        # 只模拟走到敌点。按 5002 实际驻军逐队发送战斗结果，不写击杀数或胜利标志。
        occupied = [r for r in battle["spot_act_info"] if r.get("enemy_team_id")]
        eq(len(occupied), sum(bool(r[4]) for r in points), str(mid))
        eq(bool(occupied), True, str(mid))
        for i, enemy in enumerate(occupied, 1):
            for row in battle["spot_act_info"]:
                row["team_id"] = int(row is enemy)
            reply = handlers.dispatch("Mission/battleFinish", "42", dict(
                mission_id=mid, spot_id=enemy["spot_id"], team_id=1, if_enemy_die=1,
                enemy_team_id=enemy["enemy_team_id"], enemy_instance_id=enemy["enemy_instance_id"]))
            eq("__raw_text__" in reply, False, "交战 %s-%s" % (mid, i))
            if "mission_win_result" in reply:
                if mid in (11949, 11956, 11961):
                    eq(i, 9, "无静态目标仍须清完九队")
                break
        eq("mission_win_result" in reply, True, "胜利条件 %s" % mid)
    replay = handlers.dispatch("Mission/accountMission", "42", {"mission_id": mid})
    eq(replay.get("mission_win_result", {}).get("mission_id"), mid, "结算重放 %s" % mid)
    return reply


def _chapter_clear(mid, story, stamp=1):
    req = dict(mission_id=mid, spots=[], squad_spots=[], ally_id=1798600000 + stamp)
    reply = handlers.dispatch("Mission/startMission", "42", req) if story else _chapter_battle(mid, req)
    eq(reply.get("mission_win_result", {}).get("mission_id"), mid, str(mid))
    eq(type(reply["win_type_ids"]), list)
    eq(type(reply["mission_win_result"]["rank"]), str)
    return reply["mission_win_result"]


def t_chapter_progress():
    """三章含支线和多难度。门和期望钥匙独立列出，先验解锁再出击。"""
    from handlers_impl import battle_settle as bs, common, index
    chapters = (
        (11883, 11901, 11884, (11899, 11900), 11902, 11903, (11885, 11891, 11895),
         11904, 11905, 11906, 11886, 11907, 11908, 11909, (11887, 11892, 11896),
         11910, 11911, 11912, 11888, 11913, (11889, 11893, 11897), 11914,
         (11890, 11894, 11898), 11915, 11916),
        (11917, 11918, (11936, 11937), 11938, (11919, 11926, 11931), 11939,
         (11920, 11927, 11932), 11940, (11921, 11928, 11933), 11941, 11922, 11942,
         (11923, 11929, 11934), 11943, 11924, 11944, (11925, 11930, 11935), 11945),
        (11947, 11968, 11969, 11970, 11948, (11966, 11967), 11971, 11972,
         (11949, 11956, 11961), 11973, 11950, 11974, (11951, 11957, 11962), 11975,
         11976, 11952, 11977, 11978, 11979, (11953, 11958, 11963), 11980, 11981,
         (11954, 11959, 11964), 11982, (11955, 11960, 11965), 11983, 11984, 11985, 11986))
    stories = {11883, 11917, 11947, *range(11901, 11917), *range(11938, 11946),
               *range(11968, 11983), 11984, 11985, 11986}
    overrides = {11898, 11915, 11935, 11945, 11965, 11984}
    from handlers_impl import battle
    with _chapter_case() as state, patch.object(battle, "_MAP_SPOTS_CACHE", _chapter_boards()):
        earned = set()
        for path, count in zip(chapters, (20, 12, 23), strict=True):
            eq(sum(type(step) is int for step in path), count)
            for step in path:
                group = (step,) if type(step) is int else step
                for mid in group:
                    if mid != path[0]:
                        rows = state.load()["mission_with_user_info"]
                        eq(any(r["mission_id"] == str(mid) and r["is_open"] == "1" and
                               r["is_close"] == "0" for r in rows), True, "解锁 %s" % mid)
                    result = _chapter_clear(mid, mid in stories)
                    key = str(100 * group[0] + int(mid >= 11947))
                    d = state.load()
                    eq(d["mission_key_with_user_info"][key], "1", str(mid))
                    eq(any(r["mission_id"] == str(mid) and r["win_counter"] == "1"
                           for r in result["gf_story_rows"]), True, str(mid))
                    earned.add(str(mid))
                    eq(set(bs._mission_reward_ledger().get("42", {})), earned, str(mid))
            common._cache.clear()
            eq("_achievement_meta" in index._login_public_data(state.L1_FILE.read_text("utf8")), False)
        prizes = {int(m) + (26000 if int(m) in overrides else 6000) for m in earned}
        mails = common.mails_content()
        titles = [m["title"] for m in mails if m["title"].startswith("prize-")]
        eq(len(earned), 103)
        eq(sorted(titles), sorted("prize-1%07d" % pid for pid in prizes))
        for mid in (11883, 11918, 11983, 11984, 11985, 11986):
            _chapter_clear(mid, mid in stories, 2)
        eq(len(common.mails_content()), len(mails))
        for pid in (17983, 37984, 17985, 17986):
            mail = next(m for m in mails if m["title"] == "prize-1%07d" % pid)
            for _ in range(2):
                handlers.dispatch("Index/getResourceInMail", "42", {"mail_with_user_id": mail["id"]})
        d = state.load()
        eq([common._item_num(d, n) for n in (2721, 153)], [1, 1])
        eq([int(d["explore_info"][k]) for k in state.WALLET_KEYS], [500] * 4)
        eq([int(r["commander_uniform_id"]) for r in d["commander_uniform_info"]], [6620])
        eq([int(r["furniture_id"]) for r in d["furniture_with_user_info"]], [20177])
        eq([int(r["medal_id"]) for r in d["medal_with_user_info"]], [54])
        for _ in range(2):
            handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        d = state.load()
        eq(sum(m["if_received"] == "1" for m in common.mails_content() if m["title"] in titles), 103)
        eq([int(d["explore_info"][k]) for k in state.WALLET_KEYS], [14000] * 4)
        eq([int(d["user_info"][k]) for k in ("core", "coin1", "coin2", "coin3")], [50, 950, 950, 950])
        eq([common._item_num(d, i) for i in (9, 51, 45, 46, 44, 506)], [250, 18, 750, 350, 100, 200])
        singles = (2667, 2670, 2672, 2686, 2687, 2727, 2728, 2729, 2723, 2722, 2720, 2721, 153)
        eq([common._item_num(d, i) for i in singles], [1] * 13)
        eq([int(r["fairy_id"]) for r in d["fairy_with_user_info"].values()], [26] * 6)
        eq(sum(int(r["number"]) for r in d["gift_with_user_info"] if int(r["item_id"]) == 200001), 500)


def t_chapter_first_win():
    """失败、损坏、重试、并发、旧档。历史胜场没有投递意图，不能补信。"""
    from handlers_impl import battle_settle as bs, common
    req = dict(mission_id=11883, spots=[], squad_spots=[], ally_id=1798600001)

    def start():
        return handlers.dispatch("Mission/startMission", "42", req)

    with _chapter_case() as state:
        old = state.L1_FILE.read_bytes()
        with patch.object(bs, "MISSION_REWARD_LEDGER_FILE", str(state.L1_FILE.with_name("bad.json"))):
            state.L1_FILE.with_name("bad.json").write_text("[]", encoding="utf8")
            eq("__raw_text__" in start(), True)
        eq("__raw_text__" in handlers.dispatch("Mission/startMission", "84", req), True)
        for bad in (dict(mission_id=11985), dict(mission_id=11883.5), dict(req, spots=[{}])):
            eq("__raw_text__" in handlers.dispatch("Mission/startMission", "42", bad), True)
        eq("__raw_text__" in handlers.dispatch("Mission/accountMission", "42", {"mission_id": 11983}), True)
        eq(state.L1_FILE.read_bytes(), old)
        with patch.object(common, "_prize_for_grant", return_value=None):
            eq("__raw_text__" in start(), True)
        with patch.object(state, "save", side_effect=OSError("full")):
            eq("__raw_text__" in start(), True)
        eq((state.L1_FILE.read_bytes(), common.mails_content(), bs._mission_reward_ledger()), (old, [], {}))
        with ThreadPoolExecutor(2) as pool:
            eq(all("mission_win_result" in r for r in pool.map(lambda _: start(), range(2))), True)
        eq(len(common.mails_content()), 1)
        eq(bs._mission_reward_ledger(), {"42": {"11883": 1}})
        eq(common._item_num(state.load(), 100270), 20)
        common._cache.clear()
        eq("mission_win_result" in start(), True)
        eq(len(common.mails_content()), 1)
        eq(common._item_num(state.load(), 100270), 20)
    for fail in ("_save_mails", "_save_mission_reward_ledger"):
        with _chapter_case() as state:
            with patch.object(bs, fail, side_effect=OSError("replace")):
                eq("__raw_text__" in start(), True)
            common._cache.clear()
            bs.settle_mission_unlocks_now()
            start()
            eq((len(common.mails_content()), bs._mission_reward_ledger()), (1, {"42": {"11883": 1}}))
            eq(common._item_num(state.load(), 100270), 20)
    # 高难首胜可联发低难，但不能为已通关、没有账本的旧进度追发。
    group = ["11885", "11891", "11895"]
    tiers = dict(groups={"75001": group}, by_mission={
        mid: dict(group="75001", tier=n) for n, mid in enumerate(group)})
    for old, expected in (([], 3), ([dict(mission_id="11885", win_counter="1")], 2)):
        with (_chapter_case(mission_with_user_info=old) as state,
              patch.object(bs, "_mission_reward_tiers", return_value=tiers)):
            d = state.load()
            bs._grant_mission_rewards(d, 11895, state.now())
            state.save(d)
            bs._recover_chapter_mail()
            eq(len(common.mails_content()), expected)
            eq(set(bs._mission_reward_ledger()["42"]), set(group[-expected:]))
    with _chapter_case(mission_with_user_info=[dict(mission_id=11883, is_open=1, win_counter=1)]) as state:
        bs.settle_mission_unlocks_now()
        rows = start()["mission_win_result"]["gf_story_rows"]
        eq(all(isinstance(row[k], str) for row in rows for k in
               ("mission_id", "counter", "win_counter", "is_open", "is_close")), True)
        eq((common.mails_content(), bs._mission_reward_ledger()), ([], {}))


def t_chapter_recovery():
    """模拟 L1 与战斗快照之间退出，再用旧战场结算同一局。"""
    from copy import deepcopy
    from handlers_impl import battle, battle_settle as bs, common
    keys = {"1195501": "1"}
    with _chapter_case(mission_key_with_user_info=keys) as state, \
            patch.object(battle, "_MAP_SPOTS_CACHE", _chapter_boards()):
        req = dict(mission_id=11983, spots=[dict(spot_id=89685, team_id=1)])
        eq(handlers.dispatch("Mission/startMission", "42", req)["result"], True)
        account = dict(mission_id=11983)
        eq("__raw_text__" in handlers.dispatch("Mission/accountMission", "42", account), True)
        eq(bs._mission_reward_ledger(), {})
        # 第二回合达到真实 13501 胜利条件。映射损坏不能伪造胜利或留下提前回执。
        with patch.object(bs, "_mission_event_prize_index", return_value={}):
            out = handlers.dispatch("Mission/startTurn", "42", {})
            eq("__raw_text__" in out, True)
        eq(bs._cached_mission_result(11983, "42"), None)
        eq(common._item_num(state.load(), 100291), 0)
        eq(bs._mission_reward_ledger(), {})
        before = deepcopy(bs._BATTLE)
        eq(bs._mission_win_check3(11983)[0], True)
        with patch.object(bs, "_save_mails", side_effect=OSError("replace")):
            eq("__raw_text__" in handlers.dispatch("Mission/accountMission", "42", account), True)
        eq(common._item_num(state.load(), 100291), 20)
        common._cache.clear()
        bs._LAST_MISSION_RESULT.clear()
        bs._BATTLE.clear()
        bs._BATTLE.update(before)
        for _ in range(2):
            out = handlers.dispatch("Mission/accountMission", "42", account)
            eq(out["mission_win_result"]["mission_id"], 11983)
        d = state.load()
        eq(common._item_num(d, 100291), 20)
        eq([r["win_counter"] for r in d["mission_with_user_info"] if r["mission_id"] == "11983"], ["1"])
        eq((len(common.mails_content()), bs._mission_reward_ledger()), (1, {"42": {"11983": 1}}))


def t_chapter_shops():
    """面具只参加兑换。-77 与 -76 共享币，-40405 属于 -79。"""
    import event_control as ev
    for camp, first, cls, offer, fairy in ((-75, 11883, 100268, 12506, 37),
                                           (-76, 11917, 100280, 12690, 38),
                                           (-78, 11947, 100289, 12774, 40)):
        key = "c_%d" % camp
        expected = [(cls, 2), (cls + 1, 2), (cls + 2, 20)]
        for mode in ("default", "limited", "permanent", "off", "closed"):
            st = ev.validate_state({"campaigns": {key: mode}})
            on = mode not in ("off", "closed")
            eq(ev.stage_clear_tokens(camp, st), expected if on else [], key)
            eq(set(ev.active_shop_currencies(st)) & set(range(cls, cls + 4)),
               set(range(cls, cls + 4)) if on else set(), key)
            eq(bool(ev.active_shop_row_by_id(offer, st)), on)
            if not on:
                st["shops"][str(cls + 2)] = "on"
                eq(ev.active_shop_row_by_id(offer, st) is None, True, "不能重开已关闭的活动")
        # FunctionControl 要求 60 铜章，不能绕过妖精系统的原始解锁门。
        medals = [dict(mission_id=str(i), medal1="1", win_counter="1", is_open="1")
                  for i in range(5, 65)]
        with _chapter_case(mission_with_user_info=medals) as state:
            for stamp in range(1, 5):
                _chapter_clear(first, True, stamp)
            from handlers_impl import common
            eq(common._item_num(state.load(), cls + 2), 80)
            shown = handlers.dispatch("Mall/staticTables", "42", {})["mall_list"]
            eq(sum(int(r["id"]) == offer for r in shown.values()), 1)
            req = dict(mall_id=offer, num=1)
            eq(handlers.dispatch("Mall/gemToGiftbag", "42", req)["status"], 1)
            d = state.load()
            eq((common._item_num(d, cls + 2), d["user_info"]["gem"]), (0, "10"))
            eq([int(r["fairy_id"]) for r in d["fairy_with_user_info"].values()], [fairy])
            eq(handlers.dispatch("Mall/gemToGiftbag", "42", req), {"status": 0})
        closed = ev.validate_state({"campaigns": {key: "off"}})
        with _chapter_case(mission_with_user_info=medals, item_with_user_info=[
                dict(item_id=str(cls + 2), number="80")]) as state:
            ev.load_state.return_value = closed
            before = state.L1_FILE.read_bytes()
            shown = handlers.dispatch("Mall/staticTables", "42", {})["mall_list"]
            eq(any(int(r["id"]) == offer for r in shown.values()), False)
            eq(handlers.dispatch("Mall/gemToGiftbag", "42", req), {"status": 0})
            eq("__raw_text__" in handlers.dispatch("Mission/startMission", "42", {"mission_id": first}), True)
            eq(state.L1_FILE.read_bytes(), before)
    st = ev.default_state()
    eq(ev.stage_clear_tokens(-77, st), [(100282, 20)])
    eq(ev.stage_clear_tokens(-79, st) + ev.stage_clear_tokens(-40405, st), [])
    eq("c_-79" in ev.open_campaigns(st), True)
    for key in ("c_-76", "c_-77"):
        closed = ev.validate_state({"campaigns": {key: "off"}})
        eq(ev.stage_clear_tokens(-77, closed), [])
        eq(bool(ev.active_shop_row_by_id(12690, closed)), key == "c_-77")
    eq("c_-79" in ev.open_campaigns(ev.validate_state({"campaigns": {"c_-79": "off"}})), False)
    st["shops"]["100270"] = "off"
    eq(ev.active_shop_row_by_id(12506, st), None)
    eq(100270 in dict(ev.stage_clear_tokens(-75, st)), False)
    eq(ev.active_shop_currencies(dict(st, auto_shop=False)), [])


def t_chapter_credits():
    """506 达到时长才发单字段请求。纯通关、其他关卡或伪造跳过字段都不能算完播。"""
    from handlers_impl import common
    route = "Mission/no_skip_winter_activity"
    req = {"mission_id": 11985}
    keys = {"1191500": "1", "1192500": "1", "1198401": "1"}
    with _chapter_case(mission_key_with_user_info=keys) as state:
        eq("__raw_text__" in handlers.dispatch(route, "42", req), True)
        for mid, aid in ((11916, 1272), (11945, 1273), (11985, 1274)):
            start = dict(mission_id=mid, spots=[], squad_spots=[], ally_id=1798600000)
            out = _gateway_request(state, "Mission/startMission", start)
            eq(out["mission_win_result"]["mission_id"], mid)
            p = handlers.dispatch("Index/achievement", "42", {})
            ids = set(map(int, filter(None, p["accomplish_achievement_ids"].split(","))))
            eq(ids & {1270, 1272, 1273, 1274}, set(range(1272, aid + 1)))
        old = state.L1_FILE.read_bytes()
        for bad in (None, {}, dict(req, skip=1), {"mission_id": 11986}, {"mission_id": True},
                    {"mission_id": "11985"}, {"mission_id": 11985.0}):
            eq("__raw_text__" in handlers.dispatch(route, "42", bad), True)
        eq("__raw_text__" in handlers.dispatch(route, "84", req), True)
        eq(handlers.dispatch(route, "42", {"mission_id": 11868}), {})
        eq(state.L1_FILE.read_bytes(), old)
        with patch.object(state, "save", side_effect=OSError("full")):
            eq("__raw_text__" in handlers.dispatch(route, "42", req), True)
        eq(state.L1_FILE.read_bytes(), old)
        eq(_gateway_request(state, route, req), {})
        eq(_gateway_request(state, route, req), {})
        common._cache.clear()
        eq(_gateway_request(state, "Index/ifNewMail", {}), {"kick": False, "if_new_mail": True})
        inbox = _gateway_request(state, "Index/getMailList", {})
        eq(sum(m.get("type") == "2" and m.get("sub_id") == "1270" for m in inbox), 1)
        p = handlers.dispatch("Index/achievement", "42", {})
        eq(p["accomplish_achievement_ids"].split(",").count("1270"), 1)
        paid = set()
        for aid in ("1272", "1273", "1274", "1270"):
            mail, = [m for m in common.mails_content() if m["type"] == "2" and m["sub_id"] == aid]
            for _ in range(2):
                handlers.dispatch("Index/getResourceInMail", "42", dict(mail_with_user_id=mail["id"]))
            paid.add(aid)
            eq(paid.issubset(set(state.load()["_achievement_meta"]["paid_ids"])), True)
        d = state.load()
        eq((int(d["user_info"]["core"]), int(d["explore_info"]["mp"])), (5, 1000))
    with _chapter_case(mission_with_user_info=[dict(mission_id="11985", win_counter="1")]):
        p = handlers.dispatch("Index/achievement", "42", {})
        eq(set(p["accomplish_achievement_ids"].split(",")) & {"1270", "1274"}, set())


def t_chapter_medals():
    """模拟实际收到六类附件，验证领信、佩戴、展示和重发，不能凭通关伪造排位。"""
    from handlers_impl import battle_settle as bs, common
    with _chapter_case() as state:
        mails = []
        for pid in (17915, 17945, 40830, None, 17986, 40872):
            if pid is None:  # 5079 没有物品 152 的固定奖包，单独验证到信后的状态。
                mails.append(dict(id="4", user_id="42", type="1", item_ids="152-3", if_received="0"))
            else:
                pkg = common._prize_for_grant(pid)
                mails.append(bs._mission_reward_mail_row(str(pid), "42", state.now(), mails, pkg))
        common._MAIL_PATH.write_text(json.dumps(mails), "utf8")
        eq("__raw_text__" in handlers.dispatch("Friend/setMedal", "42", {"medal_ids_arr": [54]}), True)
        for _ in range(2):
            handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        for ids in ([50, 51, 52], [53, 54, 55]):
            eq(handlers.dispatch("Friend/setMedal", "42", {"medal_ids_arr": ids}), [])
            common._cache.clear()
            view = handlers.dispatch("Dorm/Medal", "42", {"uid": 42})
            eq([r["id"] for r in view["user_friend_info"]["medal"]], ids)
            for r in view["medal_with_user_info"]:
                eq([type(r[k]) for k in ("medal_id", "num", "first_time", "last_time", "update_time")],
                   [int, int, str, str, str])
            eq([(r["medal_id"], r["num"]) for r in view["medal_with_user_info"]],
               list(enumerate((1, 1, 2, 3, 1, 4), 50)))


def t_chapter_loss():
    from handlers_impl import battle_settle as bs
    with _chapter_case():
        for mid in (11884, 11886, 11888, 11924, 11925, 11930, 11935, 11948,
                    11952, 11953, 11955, 11958, 11960, 11963, 11965):
            rule = bs._mission_row(mid)["lose_type"]
            eq(bs._win_type_row(rule)["type"], 1407)
            eq(bs._mission_lose_check(mid), (False, ""), str(mid))
        bs._BATTLE.update(started=True, had_teams=True, spot_act_info=[])
        eq(bs._mission_lose_check(11948), (True, "no_team"))
        # 1303 不能凭空地图、客户端上报的大击杀数、少一队或残敌判胜。
        from handlers_impl import battle
        with patch.object(battle, "_MAP_SPOTS_CACHE", _chapter_boards()):
            rows = [dict(spot_id=s, enemy_team_id=0) for s, _, _, _, e, _ in bs._map_spots(11949) if e]
            kills = [r["spot_id"] for r in rows]
            bs._BATTLE.update(spot_act_info=rows, enemy_kills=9999, ach_killed_enemy_iids=kills[:-1])
            eq(bs._mission_win_check3(11949)[0], False)
            bs._BATTLE["ach_killed_enemy_iids"] = kills
            rows[-1]["enemy_team_id"] = 780301
            eq(bs._mission_win_check3(11949)[0], False)
            rows[-1]["enemy_team_id"] = 0
            eq(bs._mission_win_check3(11949)[0], True)
            rows[-1]["enemy_team_id"] = 780303
            bs._BATTLE["killed_enemy_teams"] = [780301]
            eq(bs._mission_win_check3(11949)[0], True)


def t_chapter_limited():
    from handlers_impl import common, index
    import mall_admin_store as store
    ext = store.extension()
    eq(sum(r["type"] == "66" and r["original_price"] == r["gemprice"] == "1"
           for r in ext["extra"]), 33)
    with _chapter_case() as state:
        handlers.dispatch("Index/gameSetting", "42", {"settings": {"autoLock": True}})
        shown = _gateway_request(state, "Mall/staticTables", {})["mall_list"]
        for i, (gid, pid) in enumerate(((407, 2876), (418, 13086), (424, 10105), (425, 13490)), 1):
            mid = 1000000 + gid
            offers = [r for r in shown.values() if int(r["id"]) == mid]
            eq(len(offers), 1, "默认货架人形 %s" % gid)
            offer, = offers
            eq((int(offer["prize_id"]), int(offer["gemprice"]), offer["rest_num"]), (pid, 1, 1))
            req = dict(mall_id=mid, num=1)
            out = _gateway_request(state, "Mall/gemToGiftbag", req)
            eq(out["status"], 1)
            pkg, = out["prize"]
            eq(pkg["gun_id"], [gid])
            eq(_reward_ids(pkg), [(5000000 + i, gid)])
            eq(handlers.dispatch("Mall/gemToGiftbag", "42", req), {"status": 0})
        d = index._login_public_data(state.L1_FILE.read_text("utf8"))
        eq((d["user_info"]["gem"], d["user_info"]["gun_collect"]), ("6", "407,418,424,425"))
        eq([(r["gun_id"], r["is_locked"]) for r in d["gun_with_user_info"]],
           [(str(gid), "1") for gid in (407, 418, 424, 425)])
        eq((len(ext["initial"]), len(set(ext["initial"]))), (604, 604))
        eq(common._item_num(d, 100288), 20)
        eq([(str(r["item_id"]), int(r["number"])) for r in d["gift_with_user_info"]], [("100003", 20)])


def t_chapter_builds():
    """控制随机落点，先核真实轮盘非零权重，再从材料、制造槽走到图鉴。"""
    from handlers_impl import common, index
    targets = (408, 409, 410, 411, 412, 413, 414, 415, 416, 417, 419, 420, 421, 422, 423)
    wallet = dict.fromkeys(("mp", "ammo", "mre", "part"), "9000")
    items = [dict(item_id=i, number="15") for i in ("1", "3")]
    with _chapter_case(user_info=dict(id="42", maxgun="100", **wallet), explore_info=wallet,
                       item_with_user_info=items) as state:
        wheel = index._wheel
        for gid in targets:
            rank = 5 if gid in (409, 411, 413, 417, 419, 423) else 4
            def choose(weights):
                pick = rank if max(weights) <= 5 else gid
                eq(weights.get(pick, 0) > 0, True, "轮盘 %s" % pick)
                total = sum(max(w, 0) for w in weights.values())
                left = sum(max(w, 0) for k, w in weights.items() if k < pick)
                with patch("random.random", return_value=(left + weights[pick] / 2) / total):
                    return wheel(weights)

            req = dict(mp=300, ammo=130, mre=300, part=130, build_slot=1, input_level=0)
            with patch.object(index, "_wheel", choose):
                eq(handlers.dispatch("Gun/developGun", "42", req)["gun_id"], gid)
            eq(handlers.dispatch("Gun/quickDevelop", "42", {"build_slot": 1}), [])
            handlers.dispatch("Gun/finishDevelop", "42", {"build_slot": 1})
            eq(int(state.load()["gun_with_user_info"][-1]["gun_id"]), gid)
        d = state.load()
        eq(sorted(map(int, d["user_info"]["gun_collect"].split(","))), list(targets))
        eq([common._item_num(d, k) for k in (1, 3)], [0, 0])
        eq([int(d["explore_info"][k]) for k in ("mp", "ammo", "mre", "part")],
           [4500, 7050, 4500, 7050])
        eq(handlers.dispatch("Gun/developGun", "42", req)["gun_id"], 0)
        eq(state.load(), d)


def t_chapter_mod_capture():
    from handlers_impl import common
    gun = dict(id="1", gun_id="6", gun_level="120", if_modification="0", user_id="42")
    items = [dict(item_id="45", number="2600"), dict(item_id="605", number="1")]
    with _chapter_case(user_info=dict(id="42", core="90"), item_with_user_info=items,
                       gun_with_user_info=[gun]) as state:
        for n, cost in enumerate(((75, 2400), (45, 1600), (0, 0)), 1):
            out = _gateway_request(state, "Gun/mindupdate", {"gun_with_user_id": 1})
            eq("prize_info" in out, True)
            d = state.load()
            g = d["gun_with_user_info"][0]
            eq((int(g["gun_id"]), int(g["if_modification"])), (20006, n))
            eq((int(d["user_info"]["core"]), common._item_num(d, 45)), cost)
        eq(handlers.dispatch("Gun/mindupdate", "42", {"gun_with_user_id": 1})["mindupdate"], 0)
        eq(state.load(), d)
        pools = _gateway_request(state, "Sangvis/gasha", {})["sangvis_gasha_list"]
        pool, = [r for r in pools if r["gasha_id"] == "154"]
        eq((pool["bossGashaReward"], pool["sangvisBossGunInfoId"]), (1541001, 1030))
        # 火神从整池加权选择。只固定随机分位，不替换捕获与发奖函数。
        import random
        with patch.object(random.Random, "random", return_value=0.0), patch("random.randint", return_value=1):
            out = _gateway_request(state, "Sangvis/gashaDraw", dict(gasha_id=154, draw_type=2, draw_param=1))
        eq([int(r["sangvis_id"]) for r in out["sangvisPrize"]], [1030])
        d = state.load()
        eq((common._item_num(d, 605), d["sangvis_gasha_with_user"]["154"]["content"]["1541001"]), (0, 0))
        eq([int(r["sangvis_id"]) for r in d["sangvis_with_user_info"]], [1030])
        eq(list(map(int, d["sangvis_capture_collect_info"])), [1030])
        retry = handlers.dispatch("Sangvis/gashaDraw", "42", dict(gasha_id=154, draw_type=2, draw_param=1))
        eq(retry["sangvisPrize"], [])
        eq(state.load(), d)


def t_chapter_points():
    from handlers_impl import battle, battle_settle as bs
    maps = _chapter_boards()
    for eid, mid, home, score, gain, pid, fid in ((10015, 11946, 88796, 1000000, 2200, 40852, 39),
                                                 (10016, 11988, 97389, 600000, 1800, 40888, 41)):
        req = dict(event_id=eid, prize_index=pid)
        row = dict(mission_id=str(mid), type5_score=str(score - 1))
        with _chapter_case(mission_with_user_info=[row]) as state:
            _gateway_request(state, "Index/getEventPrize", req)
            eq(state.load().get("fairy_with_user_info", {}), {})
            eq(state.load().get("event_prize_got", {}).get(str(eid), []), [])
        for bulk in (False, True):
            row = dict(mission_id=str(mid), type5_score=str(score - gain))
            with (_chapter_case(mission_with_user_info=[row]) as state,
                  patch.object(battle, "_MAP_SPOTS_CACHE", maps)):
                if mid == 11988:
                    # 模拟占领铁雨礼赞敌方指挥部，要求 1102 判胜并开放后续积分图。
                    start = dict(mission_id=11987, spots=[dict(team_id=1, spot_id=97372)])
                    eq(handlers.dispatch("Mission/startMission", "42", start)["result"], True)
                    bs._BATTLE["belong"][97383] = 1
                    eq(bs._mission_win_check3(11987)[0], True)
                    handlers.dispatch("Mission/accountMission", "42", {"mission_id": 11987})
                    eq(state.load()["mission_key_with_user_info"]["1198701"], "1")
                start = dict(mission_id=mid, spots=[dict(team_id=1, spot_id=home)])
                eq(handlers.dispatch("Mission/startMission", "42", start)["result"], True)
                out = handlers.dispatch("Mission/accountMission", "42", {"mission_id": mid})
                eq(out["mission_win_result"]["type5_score"], gain)
                panel = _gateway_request(state, "Index/getEventInfo", {})
                eq([p["num"] for p in panel if p["event_id"] == eid], [score])
                action = "Index/getEventAllPrize" if bulk else "Index/getEventPrize"
                for attempt in range(2):
                    out = _gateway_request(state, action, {"event_id": eid} if bulk else req)
                    pkg = out if bulk else out["package"]
                    expected = [] if attempt else ([26, fid] if bulk else [fid])
                    eq([r["fairy_id"] for r in pkg.get("fairys", [])], expected)
                    for fairy in pkg.get("fairys", []):
                        saved = state.load()["fairy_with_user_info"][str(fairy["fairy_with_user_id"])]
                        eq(int(saved["fairy_id"]), fairy["fairy_id"])
                d = state.load()
                eq([int(r["fairy_id"]) for r in d["fairy_with_user_info"].values()],
                   [26, fid] if bulk else [fid])
                eq(d["event_prize_got"][str(eid)], list(range(pid - 7, pid + 1)) if bulk else [pid])


def t_chapter_skins():
    """5087 礼物→赠送→衣柜→换装。格琳娜走直接获得装扮的附件。"""
    from handlers_impl import common, factory
    outfits = [*range(11201, 11207), *range(11301, 11309), 11401, 11402, 11403, 11405, 11406,
               11407, *range(11501, 11509), *range(11601, 11607), 11608, 11609, *range(11701, 11706),
               *range(30026, 30041), 50006]
    fits = [366, 4, 334, 153, 354, 14, 402, 97, 311, 127, 213, 187, 227, 154, 179, 62, 109,
            118, 95, 5, 390, 129, 361, 338, 72, 47, 139, 290, 377, 53, 316, 94, 81, 146, 77,
            95, 243, 254, 305, 223, 116, 295, 37, 393, 323, 350, 61, 278, 65, 162, 404,
            234, 138, 315, 39, 80, 55]
    guns = [dict(id=str(i), gun_id=str(g), favor="0") for i, g in enumerate(fits, 1)]
    gifts = [dict(item_id=str(n), number="1") for n in outfits]
    with (_chapter_case(gun_with_user_info=guns, gift_with_user_info=gifts) as state,
          patch.object(factory, "_skin_gift_furniture_seq", 0)):
        before = state.load()
        bad = handlers.dispatch("Dorm/skinToGun", "42", dict(gun_with_user_id="2", item_id=11201, num=1))
        eq(bad["status"], 0)
        eq(state.load(), before)
        for i, sid in enumerate(outfits, 1):
            req = dict(gun_with_user_id=str(i), item_id=sid, num=1)
            out = handlers.dispatch("Dorm/skinToGun", "42", req)
            eq(str(sid) in out.get("skin_with_user_info", {}), True, str(sid))
            eq(handlers.dispatch("Dorm/changeSkin", "42", dict(gun_with_user_id=str(i), skin_id=sid)), [])
        eq([int(r["skin"]) for r in state.load()["gun_with_user_info"]], outfits)
        eq(len(state.load()["furniture_with_user_info"]), 57)
        mails = [dict(id=str(i), user_id="42", type="1", skin=str(i)) for i in range(211, 215)]
        common._MAIL_PATH.write_text(json.dumps(mails), "utf8")
        handlers.dispatch("Index/quickGetResourceInMails", "42", {})
        for sid in range(211, 215):
            _gateway_request(state, "Dorm/changeSkin", dict(gun_with_user_id="-1", skin_id=sid), ack=True)
            eq(state.load()["kalina_with_user_info"]["skin"], str(sid))
        eq(len(state.load()["skin_with_user_info"]), 61)


def t_squad_guide_receipt():
    """教程旧标记没有发过奖。空参、不同写法、并发和重登只认一次实发收据。"""
    from handlers_impl import index
    route = "Dorm/squadGuideFinish"
    for req in ({}, {"drawEventId": "9999"}):
        seed = dict(user_info={"id": "42"}, dorm_guide_finish_info={"draw_event_ids": ["9999"]})
        with _isolated_player(seed) as state:
            _gateway_request(state, route, req, ack=True)
            eq([handlers._item_num(state.load(), i) for i in (301, 15)], [10, 100])
            with _no_factory_writes(state):
                _gateway_request(state, route, {"drawEventId": 9999}, ack=True)
                _gateway_request(state, route, {}, ack=True)
                for bad in (True, 0, -1, 9998):
                    _gateway_request(state, route, {"drawEventId": bad}, "重装引导奖励无效。")
            login = index._login_public_data(json.dumps(state.load()))
            eq("_squad_guide_paid" in login, False)
            eq([handlers._item_num(login, i) for i in (301, 15)], [10, 100])
    with (_isolated_player(dict(user_info={"id": "42"})) as state, ThreadPoolExecutor(2) as pool,
          patch.object(state, "save", wraps=state.save) as save):
        eq(list(pool.map(lambda _: handlers.dispatch(route, "42", {}), range(2))), [[], []])
        eq(save.call_count, 1)
        eq([handlers._item_num(state.load(), i) for i in (301, 15)], [10, 100])


def _squad_seed(pieces=10, data=100):
    return dict(user_info=dict(id="42"), item_with_user_info=[
        dict(item_id="301", number=str(pieces)), dict(item_id="15", number=str(data))])


def t_squad_unlock():
    """506 取根层整数、达标实例。表中 301 折 50，15 直接投入，旧进度计入余量。"""
    route = "Squad/addSquadProgress"
    for old, payments, left in ((0, [(9, 0), (1, 0)], [0, 100]), (0, [(10, 0)], [0, 100]),
                                (50, [(9, 0)], [1, 100]), (50, [(7, 100)], [3, 0])):
        seed = _squad_seed()
        if old:
            seed["squad_unlock_with_user_info"] = [dict(squad_id="1", user_id="42", current_progress="50")]
        with _isolated_player(seed) as state:
            for pieces, data in payments:
                req = dict(squad_id=1, piece_num=pieces, data_num=data)
                out = _gateway_request(state, route, req)
                value = 450 if len(payments) == 2 and pieces == 9 else 500
                eq((type(out.get("current_progress")), out.get("current_progress")), (int, value))
                saved = state.load()
                eq(out["squad_unlock_with_user_info"], saved["squad_unlock_with_user_info"])
                eq(saved["squad_unlock_with_user_info"], [dict(squad_id="1", user_id="42",
                                                               current_progress=str(value))])
                if value == 450:
                    eq(("squad_info" in out, bool(saved.get("squad_with_user_info"))), (False, False))
                    eq(handlers._item_num(saved, 301), 1)
            eq([handlers._item_num(saved, i) for i in (301, 15)], left)
            squad = out["squad_info"]
            eq(out["squad_with_user_info"], {squad["id"]: squad})
            eq(saved["squad_with_user_info"], out["squad_with_user_info"])
            eq([squad[k] for k in ("squad_id", "user_id", "rank", "squad_level", "skill1", "skill2", "skill3")],
               ["1", "42", "1", "1", "500028", "500003", "500005"])
            eq(set(squad), set(("id user_id squad_id squad_exp squad_level rank advanced_level life cur_def "
                                "ammo mre assist_damage assist_reload assist_hit assist_def_break damage "
                                "atk_speed hit def skill1 skill2 skill3 current_rank_progress rank_end_time "
                                "current_adv_progress").split()))
            with _no_factory_writes(state):
                _gateway_request(state, route, dict(squad_id=1, piece_num=1), "重装部队已解锁。")


def t_squad_refuse():
    route = "Squad/addSquadProgress"
    with _isolated_player(_squad_seed(11)) as state, _no_factory_writes(state):
        for bad in ({}, dict(piece_num=0, data_num=0), dict(piece_num=-1), dict(piece_num=True),
                    dict(data_num=False), dict(piece_num=1, num=-50), dict(piece_num=1, data_num=0.1),
                    dict(squad_id=True, piece_num=1), dict(squad_id=999999, piece_num=1)):
            _gateway_request(state, route, {"squad_id": 1, **bad}, "重装解锁参数无效。")
        _gateway_request(state, route, dict(squad_id=1, piece_num=11), "超出重装解锁所需进度。")
        for req in (dict(squad_id=2, piece_num=1), dict(squad_id=1, data_num=101)):
            _gateway_request(state, route, req, "重装解锁材料不足。")
    with _isolated_player(_squad_seed(0)) as state, _no_factory_writes(state):
        _gateway_request(state, route, dict(squad_id=1, piece_num=10, data_num=0), "重装解锁材料不足。")
    for key in ("num", "progress", "add"):
        with _isolated_player(_squad_seed()) as state:
            out = _gateway_request(state, route, {"squad_id": "1", key: "50"})
            eq((out["current_progress"], handlers._item_num(state.load(), 15)), (50, 50))


def t_simulation_bp():
    """5016.c23 按场计价。普通动能耗尽后扣超导，535/510 不替代 bp。"""
    for mid, n, bp, pay, left, items in (
            (1103, 1, 0, 3, ("0", "0"), {"511": 1}),
            (1103, 1, 1, 2, ("0", "0"), {"511": 1}),
            (1105, 1, 3, 1, ("1", "1"), {"46": 32, "511": 1}),
            (1106, 2, 2, 5, ("0", "1"), {"46": 192, "511": 2})):
        seed = dict(user_info=dict(id="42", bp=str(bp), bp_pay=str(pay)))
        with _isolated_player(seed) as state:
            out = _gateway_request(state, "Mission/simulation", dict(m_type=1, m_id=mid, count=n))
            eq(out.get("item"), items, mid)
            if mid == 1103:
                eq(out["gift_item"], {"200001": 96})
            saved = state.load()
            if mid == 1103:
                eq(saved["gift_with_user_info"], [dict(item_id="200001", number="96")])
            eq(tuple(saved["user_info"][k] for k in ("bp", "bp_pay")), left)
            eq({i: handlers._item_num(saved, i) for i in items}, items)
            eq(saved["quest_progress"]["daily"]["coin_mission"], n)


def t_simulation_multi_resources():
    """强化练习的随机地格收入和固定奖都要与扫荡场次一致。"""
    from handlers_impl import defense
    with (_isolated_player(dict(user_info=dict(id="42", bp="2", bp_pay="0"))) as state,
          patch.object(defense, "_map_spots", return_value=[[1375]]),
          patch.object(defense, "_spot_if_random", return_value=True),
          patch.object(defense, "_random_event_for_spot", return_value={"mp": 5})):
        out = _gateway_request(state, "Mission/simulation", dict(m_type=1, m_id=1201, count=2))
        eq((out["item"], out["mp"]), ({"9": 2}, 10))
        saved = state.load()
        eq((saved["user_info"]["mp"], saved["explore_info"]["mp"]), ("10", "10"))


def t_simulation_refuse():
    from handlers_impl import defense
    route = "Mission/simulation"
    req = dict(m_type=1, m_id=1106, count=1)
    seed = dict(user_info=dict(id="42", bp="1", bp_pay="1"),
                item_with_user_info=[dict(item_id=str(i), number="10") for i in (535, 510)])
    with _isolated_player(seed) as state, _no_factory_writes(state):
        _gateway_request(state, route, req, "模拟作战动能不足。")
        for bad in (0, True, -1, 31):
            _gateway_request(state, route, dict(req, count=bad), "模拟作战参数无效。")
        _gateway_request(state, route, dict(req, m_id=5), "模拟作战参数无效。")
    seed["user_info"]["bp"] = "2"
    seed["trial_with_user_info"] = dict(max_trial="2")
    with _isolated_player(seed) as state:
        with _no_factory_writes(state), patch.object(defense, "_simulation_grant", return_value=None):
            _gateway_request(state, route, req, "模拟作战奖励无效。")
        trial = _gateway_request(state, route, dict(m_type=3, m_id=0, count=1))
        eq(trial["item"], {"44": 1})
        saved = state.load()
        eq([saved["user_info"][k] for k in ("bp", "bp_pay")], ["0", "0"])
        eq(saved["trial_with_user_info"]["max_trial"], "3")
        eq([handlers._item_num(saved, i) for i in (535, 510)], [10, 10])


# 实际 5002 道路和敌军，单梯队同回合逐点移动。130x 在唯一点推进回合。
_SIM_PATHS = {
    1101: (938, 941, 942, 943),
    1102: (953, 956, 953, 954, 957, 960, 961, 958, 962),
    1103: (983, 993, 995, 1001, 998, 988, 1002, 987, 1002, 1003, 997, 990),
    1104: (66606, 66607, 66610, 66609),
    1105: (66613, 66612, 66618, 66619, 66614, 66616, 66615, 66621, 66617, 66620),
    1106: (66623, 66622, 66634, 66633, 66627, 66626, 66623, 66624, 66625,
           66630, 66631, 66635, 66636, 66629, 66632, 66628),
    1201: (1374, 1375, 1378), 1202: (1379, 1380, 1381, 1387), 1203: (1388, 1397, 1464, 1465, 1399),
    1301: (1400,), 1302: (1401,), 1303: (1402,),
    1501: (5510, 5511, 5512, 5513), 1502: (5515, 5514, 5518, 5517, 5516),
    1503: (5523, 5521, 5522, 5519, 5524, 5520),
}
_REPORT_KEYS = ("gift_item200001_add", "item_squadReport_add")


def _sim_seed(bp=1, pay=2, free=100000):
    return dict(user_info=dict(id="42", bp=str(bp), bp_pay=str(pay), gem="500", experience="0", lv="1"),
                user_record={}, mission_with_user_info=[],
                gun_with_user_info=[dict(id="701", team_id="1", gun_id="29", number="1", gun_level="1",
                                         gun_exp="0", ammo="5", mre="10", life="40")],
                outhouse_establish_info=[dict(establish_type=str(k), establish_lv="10")
                                         for k in (201, 202, 203, 204, 205, 206)],
                gift_with_user_info=[dict(item_id="200002", number="5")],
                item_with_user_info=[dict(item_id=str(k), number=str(n))
                                     for k, n in ((506, 3000), (507, free), (535, 20), (510, 20),
                                                  (603, 6), (10603, 3), (200001, 7), (200002, 9))])


def _sim_books(d):
    gifts = {int(r["item_id"]): int(r["number"]) for r in d.get("gift_with_user_info", [])}
    return gifts.get(200001, 0), handlers._item_num(d, 46), gifts.get(200002, 0)


def _sim_balance(d):
    return tuple(int(d["user_info"].get(k, 0)) for k in ("bp", "bp_pay"))


def _sim_call(action, **req):
    return handlers.dispatch("Mission/" + action, "42", req)


def _sim_start(mid):
    return dict(mission_id=mid, spots=[dict(team_id=1, spot_id=_SIM_PATHS[mid][0])])


@contextmanager
def _sim_case(mid, **kw):
    from handlers_impl import battle, battle_settle as bs, common
    points = [(r[0], r[9], r[2], r[4], r[7], r[21]) for r in common._stc_zip_rows(5002) if r[1] == mid]
    eq(bool(points), True, "缺少 5002")
    with (_login_case(_sim_seed(**kw)) as state,
          patch.dict(battle._BATTLE, {}, clear=True), patch.dict(bs._LAST_MISSION_RESULT, {}, clear=True),
          patch.object(battle, "_BATTLE_STATE_PATH", state.L1_FILE.with_name("battle_state.json")),
          patch.object(battle, "_MAP_SPOTS_CACHE", {str(mid): points}),
          patch.object(bs, "_rotate_battle_evidence_logs"), patch.object(bs, "_battle_settle_log")):
        yield state, battle


def _sim_reload(battle):
    from handlers_impl import battle_settle
    battle._BATTLE.clear()
    battle_settle._LAST_MISSION_RESULT.clear()
    battle._load_battle_state(strict=True)


def _sim_fights(mid):
    path = _SIM_PATHS[mid]
    for frm, to in zip(path, path[1:]):
        reply = _sim_call("teamMove", from_spot_id=frm, to_spot_id=to, person_type=1, person_id=1)
        eq(reply.get("result", True), True, (mid, frm, to))
        for row in reply["spot_act_info"]:
            if row["spot_id"] == to and row.get("enemy_team_id"):
                yield dict(mission_id=mid, team_id=1, spot_id=to, if_enemy_die=True,
                           enemy_team_id=row["enemy_team_id"], enemy_instance_id=row["enemy_instance_id"],
                           guns=[dict(id=701, life=40)])


def _sim_reject(reply):
    eq(reply.get("__raw_text__", "").startswith("error:202|"), True, "必须明确拒单")


def _sim_reports(body):
    result = {k: body[k] for k in _REPORT_KEYS if k in body}
    for v in result.values():
        eq(type(v) is int and v > 0, True)
    return result

def t_sim_manual_reports():
    """六关真实点位同回合连战，核实入场、发奖节点、单键类型和冷读回放。"""
    for mid, cost, enemies, books in ((1101, 1, 3, 8), (1102, 2, 6, 32), (1103, 3, 10, 96),
                                     (1104, 1, 3, 8), (1105, 2, 6, 32), (1106, 3, 10, 96)):
        with _sim_case(mid) as (state, battle):
            start = _sim_start(mid)
            opened = _sim_call("startMission", **start)
            eq(opened["result"], True)
            eq(_sim_balance(state.load()), (0, 3 - cost))
            _sim_reload(battle)
            with _no_factory_writes(state):
                eq(_sim_call("startMission", **start)["seed"], opened["seed"])
            expected = {_REPORT_KEYS[int(mid >= 1104)]: books}
            stock = (books, 0, 5) if mid <= 1103 else (0, books, 5)
            for i, req in enumerate(_sim_fights(mid), 1):
                out = _sim_call("battleFinish", **req)
                eq(_sim_reports(out), {})
                eq("mission_win_result" in out, i == enemies)
                saved = state.load()
                eq(_sim_books(saved), stock if i == enemies else (0, 0, 5))
                eq(handlers._item_num(saved, 511), int(i == enemies))
                eq(saved.get("quest_progress", {}).get("daily", {}).get("coin_mission", 0), int(i == enemies))
                with _no_factory_writes(state):
                    eq(_sim_call("battleFinish", **req), out)
            win = out["mission_win_result"]
            eq(_sim_reports(win), expected)
            eq((type(win["every_gun_addExp"]), win["after_duplicate1_gun_exp"], win["team_id"]), (str, [], {}))
            # 人形升级会同步增加生命，面板与本战最终落盘必须一致。
            life = int(saved["gun_with_user_info"][0]["life"])
            eq((out["win_type_ids"], out["guns"]), ([3], [{"id": 701, "life": life}]))
            eq(_sim_balance(saved), (0, 3 - cost))
            eq([handlers._item_num(saved, k) for k in (200001, 200002)], [7, 9])
            _sim_reload(battle)
            with _no_factory_writes(state):
                eq(_sim_call("battleFinish", **req)["mission_win_result"], win)
                eq(_sim_call("startTurn")["mission_win_result"], win)
                for action in ("accountMission", "abortMission"):
                    eq(_sim_call(action, mission_id=mid)["mission_win_result"], win)
                eq(_sim_call("accountMission")["mission_win_result"], win)
            if mid in (1101, 1106):
                public = _login_request()
                eq(_sim_books(public), stock)
                eq(handlers._item_num(public, 511), 1)
                eq("simulation_start" in public, False)
                eq(_sim_books(state.load()), stock)


def t_sim_free_exp():
    """逐场和整关 507 等于各自实增。连战同模板敌人、封顶和重放分别核账。"""
    for mid, n, unit, start, total in ((1101, 3, 16, 100000, 64), (1102, 6, 64, 100000, 448),
                                       (1103, 10, 192, 100000, 2112), (1101, 3, 16, 1919997, 3)):
        with _sim_case(mid, free=start) as (state, battle):
            _sim_call("startMission", **_sim_start(mid))
            received = []
            for req in _sim_fights(mid):
                before = handlers._item_num(state.load(), 507)
                out = _sim_call("battleFinish", **req)
                received.append(out["free_exp"])
                win = out.get("mission_win_result", {})
                after = state.load()
                eq(handlers._item_num(after, 507) - before, out["free_exp"] + win.get("free_exp", 0))
                eq(_sim_call("battleFinish", **req), out)
                eq(state.load(), after)
            eq(received, [unit] * n if start == 100000 else [3, 0, 0])
            eq(len(after["battle_exp_log"]), n)
            eq(sum(received) + win["free_exp"], total)
            eq(handlers._item_num(after, 507), start + total)
            eq(int(after["gun_with_user_info"][0]["gun_exp"]), unit * 5 * n)
            eq(int(after["user_info"]["experience"]), unit * 100 // 16 * (n + 1))
            eq(win["add_gun_exp"][0]["exp"], unit * 5 * n)
            if mid == 1101:
                eq(handlers._item_num(_login_request(), 507), start + total)


def t_sim_other_rewards():
    """另外九关不带书键。资料采样只推进回合，无需先击破。"""
    for mid, iid, num, cost in ((1201, 9, 1, 1), (1202, 9, 2, 2), (1203, 9, 6, 3),
                                (1301, 31, 1, 1), (1302, 32, 1, 2), (1303, 33, 1, 3),
                                (1501, 45, 1, 1), (1502, 45, 1, 2), (1503, 45, 1, 3)):
        with _sim_case(mid) as (state, battle):
            eq(_sim_call("startMission", **_sim_start(mid))["result"], True)
            if mid in (1301, 1302, 1303):
                with _no_factory_writes(state):
                    _sim_reject(_sim_call("accountMission", mission_id=mid, turn=2, win_type_ids=[13501]))
                reply = _sim_call("startTurn")
                eq(reply["win_type_ids"], [13501])
                eq(reply["mission_win_result"]["enemydie_num"], "0")
            else:
                reply = _sim_call("battleFinish", **next(_sim_fights(mid)))
            win = reply["mission_win_result"]
            eq(_sim_reports(win), {})
            saved = state.load()
            eq((_sim_balance(saved), handlers._item_num(saved, iid)), ((0, 3 - cost), num))
            eq(saved["quest_progress"]["daily"]["coin_mission"], 1)
            eq(_sim_books(saved), (0, 0, 5))
            _sim_reload(battle)
            eq(_sim_call("accountMission", mission_id=mid)["mission_win_result"], win)
            eq(state.load(), saved)


def t_sim_refuse_early():
    """无局、伪报胜、首杀后撤退、败退和旧局已发标记都不能另发书。"""
    from handlers_impl import battle_settle as bs
    for mid in (1101, 1104):
        for won in (True, False):
            with _sim_case(mid) as (state, battle):
                with _no_factory_writes(state):
                    _sim_reject(_sim_call("accountMission", mission_id=mid))
                _sim_call("startMission", **_sim_start(mid))
                with _no_factory_writes(state):
                    _sim_reject(_sim_call("accountMission", mission_id=mid, win_type_ids=[3], enemydie_num=99))
                    _sim_reject(_sim_call("accountMission", mission_id=1106))
                    _sim_reject(_sim_call("accountMission", mission_id=mid, seed=0))
                req = dict(next(_sim_fights(mid)), if_enemy_die=won)
                reply = _sim_call("battleFinish", **req)
                if won:
                    eq("mission_win_result" in reply, False)
                    reply = _sim_call("abortMission", mission_id=mid)
                eq(_sim_reports(reply["mission_lose_result"]), {})
                saved = state.load()
                eq((_sim_balance(saved), _sim_books(saved), handlers._item_num(saved, 511)), ((0, 2), (0, 0, 5), 0))
                eq(saved.get("quest_progress", {}).get("daily", {}).get("coin_mission", 0), 0)
                _sim_reload(battle)
                eq("mission_lose_result" in _sim_call("abortMission", mission_id=mid), True)
                eq(state.load(), saved)
    with _sim_case(1101) as (state, battle):
        _sim_call("startMission", **_sim_start(1101))
        saved = state.load()
        saved["_achievement_meta"].pop("simulation")
        saved["gift_with_user_info"].append(dict(item_id="200001", number="8"))
        state.save(saved)
        battle._BATTLE.pop("simulation_start", None)
        battle._BATTLE["simulation_rewarded"] = True
        for req in _sim_fights(1101):
            out = _sim_call("battleFinish", **req)
        eq((_sim_reports(out["mission_win_result"]), _sim_books(state.load())), ({}, (8, 0, 5)))
    for mid, old, want in ((1101, (8, 0), {_REPORT_KEYS[0]: 8}), (1106, (0, 96), {_REPORT_KEYS[1]: 96}),
                           (1101, (0, 0), {}), (1104, (8, -1), {}), (1301, (8, 8), {})):
        eq(_sim_reports(bs._normalize_mission_payload(dict(zip(_REPORT_KEYS, old)), mid, "win")), want)


def t_sim_defense_win():
    """敌方最后一队撞我，接战回执先保存，下一回合判胜才提交模拟奖励。"""
    for mid, iid, gifts in ((1101, 511, 8), (1201, 9, 0), (1501, 45, 0)):
        with _enemy_contact_case() as (b, state):
            b._BATTLE.update(mission_id=mid, simulation_reward_mid=mid, simulation_rewarded=False)
            for row in b._BATTLE["spot_act_info"][2:]:
                row.update(enemy_team_id=0, enemy_instance_id=0)
            act506("startEnemyTurn")
            req = dict(spot_id=2, if_enemy_die=True, current_time=123, guns=[dict(id=701, life=40)])
            result = act506("battleFinish", **req)
            eq("battle_rank" in result, True)
            eq(handlers._item_num(state.load(), iid), 0)
            _sim_reload(b)
            eq(act506("battleFinish", **req), result)
            act506("endEnemyTurn")
            out = act506("startTurn")
            eq(_sim_reports(out["mission_win_result"]), {_REPORT_KEYS[0]: 8} if gifts else {})
            saved = state.load()
            eq((handlers._item_num(saved, iid), _sim_books(saved)[0]), (1, gifts))
            eq(saved["quest_progress"]["daily"]["coin_mission"], 1)
            eq(act506("startTurn"), out)
            eq(state.load(), saved)

def t_sim_legacy_exp():
    """旧的单位流水按已保存的动作回执识别原实例，不能吞掉下一战，也不能重领。"""
    from handlers_impl import battle_settle as bs
    with _sim_case(1101) as (state, b):
        saved = state.load()
        saved["fairy_with_user_info"] = [dict(id="301", team_id="1", fairy_exp="0", fairy_lv="1")]
        state.save(saved)
        opened = _sim_call("startMission", **_sim_start(1101))
        fights = _sim_fights(1101)
        first = next(fights)
        old = _sim_call("battleFinish", **first)
        # 5016.exp_parameter=10，妖精取 10×10 的基础经验，不套人形衰减。
        eq(old["fairy_exp"], 100)
        saved = state.load()
        receipt, = saved["battle_exp_log"].values()
        saved["battle_exp_log"] = {"1101:%d:1:t1" % opened["seed"]: receipt}
        state.save(saved)
        _sim_reload(b)
        eq(_sim_call("battleFinish", **first), old)
        for req in fights:
            out = _sim_call("battleFinish", **req)
            eq(out["fairy_exp"], 100)
        saved = state.load()
        eq((handlers._item_num(saved, 507), saved["fairy_with_user_info"][0]["fairy_exp"]), (100064, "300"))
        eq(out["mission_win_result"]["add_fairy_exp"][0]["fairy_exp"], 300)
        # 旧版本落盘的完整战报会绕开 accountMission。
        cached = b._BATTLE["combat_receipts"]["team_id:943"]["reply"]["mission_win_result"]
        cached.update(gift_item200001_add=0, item_squadReport_add=0)
        with _no_factory_writes(state):
            eq(_sim_reports(_sim_call("battleFinish", **req)["mission_win_result"]), {})
    with _isolated_player(_sim_seed()) as state, patch.dict(bs._BATTLE, seed=13, turn=1, clear=True):
        for iid in (71, 72, 72):
            bs._credit_battle_exp(5, {"free_exp": 10}, [], None, 42, True, "t1", target=dict(type=4, iid=iid))
        eq(handlers._item_num(state.load(), 507), 100020)

def t_sim_config():
    """主奖励与 511 都要匹配，缺行/缺数量不得扣动能、生成战场或写入进度。"""
    from handlers_impl import defense, battle_settle as bs
    with _sim_case(1101, bp=6) as (state, battle), _no_factory_writes(state):
        def refuse(mid):
            _sim_reject(_sim_call("startMission", **_sim_start(mid)))
            _sim_reject(_sim_call("simulation", m_type=1, m_id=mid))
            eq(battle._BATTLE_STATE_PATH.exists(), False)
            eq(battle._BATTLE, {})

        with patch.object(defense, "_game_config_str", return_value=""):
            for mid in range(1101, 1107):
                refuse(mid)
        for mid in (1101, 1104):
            for value in ("1102:32", "%d:0" % mid, "%d:-1" % mid, "%d:1.5" % mid, "%d:8;%d:9" % (mid, mid)):
                with patch.object(defense, "_game_config_str", return_value=value):
                    refuse(mid)
            for row in (None, dict(id=mid, item_ids="511", prize_id=""),
                        dict(id=mid, item_ids="46,511", prize_id="200001")):
                with patch.object(defense, "_simulation_reward_row", return_value=row):
                    refuse(mid)
            for field in ("costbp", "duplicate_type", "if_emergency"):
                with patch.object(bs, "_mission_row", return_value=dict(bs._mission_row(mid), **{field: 0})):
                    refuse(mid)
        with patch.object(defense, "_stc_objs", return_value=[[1101, "511", "200001"]] * 2):
            refuse(1101)
        for spots in ([], [dict(team_id=1, spot_id=1)], [dict(team_id=0, spot_id=938)],
                      [dict(team_id=999, spot_id=938)], [dict(team_id=True, spot_id=938)]):
            _sim_reject(_sim_call("startMission", mission_id=1101, spots=spots))
    with _sim_case(1101, bp=0, pay=0) as (state, battle), _no_factory_writes(state):
        for mid in _SIM_PATHS:
            _sim_reject(_sim_call("startMission", **_sim_start(mid)))
        eq(battle._BATTLE_STATE_PATH.exists(), False)
        eq(battle._BATTLE, {})


def t_sim_binding():
    """130x 类型 2 收两次 5016 价格，旧票和融合势能均不动。别名、跨模式和无动能拒绝。"""
    for mid, iid, cost in ((1301, 31, 1), (1302, 32, 2), (1303, 33, 3)):
        with _isolated_player(_sim_seed(pay=5)) as state:
            req = dict(m_type=2, mission_id=mid, count=2)
            out = _gateway_request(state, "Mission/simulation", req)
            eq(out["item"], {str(iid): 2})
            saved = state.load()
            eq((_sim_balance(saved), handlers._item_num(saved, iid)), ((0, 6 - cost * 2), 2))
            eq([handlers._item_num(saved, k) for k in (535, 510, 603, 10603, 507)], [20, 20, 6, 3, 100000])
            eq(saved["quest_progress"]["daily"]["coin_mission"], 2)
    for mid, cost, n in ((1101, 1, 8), (1102, 2, 32), (1103, 3, 96),
                         (1104, 1, 8), (1105, 2, 32), (1106, 3, 96)):
        with _isolated_player(_sim_seed(pay=5)) as state:
            out = _sim_call("simulation", m_type=1, m_id=mid, count=2)
            eq(out["item"], {"511": 2} if mid < 1104 else {"46": n * 2, "511": 2})
            eq(out.get("gift_item"), {"200001": n * 2} if mid < 1104 else None)
            eq(_sim_books(state.load()), (n * 2, 0, 5) if mid < 1104 else (0, n * 2, 5))
            eq(_sim_balance(state.load()), (0, 6 - cost * 2))
    with _isolated_player(_sim_seed(bp=99)) as state, _no_factory_writes(state):
        for mid in _SIM_PATHS:
            for mode in (1, 2, 3, 4, 5):
                if mode != (2 if mid in (1301, 1302, 1303) else 1):
                    _sim_reject(_sim_call("simulation", m_type=mode, m_id=mid))
        _sim_reject(_sim_call("simulation", m_id=1103, mission_id=1301, m_type=2))
        _sim_reject(_sim_call("simulation", mission_id=1103, m_type=4))
        _sim_reject(_sim_call("simulation", m_type=True, m_id=1103))
    with _isolated_player(_sim_seed(bp=0, pay=0)) as state, _no_factory_writes(state):
        _gateway_request(state, "Mission/simulation", dict(m_type=2, m_id=1301), "模拟作战动能不足。")
    with _isolated_player(_sim_seed()) as state, ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: _sim_call("simulation", m_type=1, m_id=1103), range(2)))
        eq(sum("gift_item" in r for r in replies), 1)
        _sim_reject(next(r for r in replies if "gift_item" not in r))
        eq((_sim_balance(state.load()), _sim_books(state.load())), ((0, 0), (96, 0, 5)))


def t_sim_trial():
    """检查点的层记录和奖包在付费前、实际交割时都必须有效。首层合法的 0 券仍可过。"""
    from handlers_impl import defense
    for tid in (1, 10, 149):
        seed = _sim_seed(bp=6, pay=0)
        seed["trial_with_user_info"] = dict(max_trial=str(tid))
        with _isolated_player(seed) as state:
            s = dict(m_type=3, m_id=0)
            req = dict(team_ids="1", start_trial_id=tid)
            with _no_factory_writes(state), patch.object(defense, "_trial_row", return_value=None):
                _sim_reject(_sim_call("simulation", **s))
                _sim_reject(_sim_call("startTrial", **req))
            if tid == 10:
                with _no_factory_writes(state), patch.object(defense, "_prize_for_grant", return_value=None):
                    _sim_reject(_sim_call("simulation", **s))
                    _sim_reject(_sim_call("startTrial", **req))
                eq(_sim_call("startTrial", **req), [])
                with _no_factory_writes(state), patch.object(defense, "_trial_row", return_value=None):
                    _sim_reject(_sim_call("startTrialExercise", team_id=1))
                eq(_sim_call("startTrialExercise", team_id=1), [])
                with _no_factory_writes(state), patch.object(defense, "_trial_row", return_value=None):
                    _sim_reject(_sim_call("endTrialExercise", if_win=1))
                _sim_call("endTrialExercise", if_win=1)
            else:
                _sim_call("simulation", **s)
            saved = state.load()
            eq(_sim_balance(saved), (3, 0))
            eq(saved["trial_with_user_info"]["max_trial"], str(min(tid + 1, 149)))
            if tid == 10:
                eq(saved["user_info"]["gem"], "505")
    seed["trial_with_user_info"] = dict(max_trial="9")
    with (_isolated_player(seed) as state, _no_factory_writes(state),
          patch.object(defense, "_prize_for_grant", return_value=None)):
        _sim_reject(_sim_call("startTrial", team_ids="1,2"))
        _sim_reject(_sim_call("simulation", m_type=3, m_id=0, count=2))


@contextmanager
def _sim_fail_replace(dest):
    from pathlib import Path
    replace = Path.replace

    def fail(path, dst):
        if dst == dest:
            raise OSError("test: interrupted replace")
        return replace(path, dst)

    with patch.object(Path, "replace", fail):
        yield


def t_sim_commit():
    """入场、终战并发重放。L1 替换前失败可重试，替换后战场未发布可恢复。"""
    from handlers_impl import defense
    for after in (False, True):
        with _sim_case(1101) as (state, b), ThreadPoolExecutor(max_workers=2) as pool:
            def start(_):
                return _sim_call("startMission", **_sim_start(1101))

            dst = b._BATTLE_STATE_PATH if after else state.L1_FILE
            initial = state.load()
            with _sim_fail_replace(dst):
                _sim_reject(start(0))
            if not after:
                eq(state.load(), initial)
                eq(b._BATTLE, {})
            _sim_reload(b)
            a, c = pool.map(start, range(2))
            eq(a["seed"], c["seed"])
            eq(_sim_balance(state.load()), (0, 2))
            fights = _sim_fights(1101)
            for _ in range(2):
                _sim_call("battleFinish", **next(fights))
            req = next(fights)
            before = state.load()
            board = b._BATTLE_STATE_PATH.read_bytes()

            def finish(_):
                return _sim_call("battleFinish", **req)

            with patch.object(defense, "_game_config_str", return_value=""):
                _sim_reject(finish(0))
            eq(state.load(), before)
            with _sim_fail_replace(dst):
                _sim_reject(finish(0))
            if not after:
                eq(state.load(), before)
            eq(b._BATTLE_STATE_PATH.read_bytes(), board)
            _sim_reload(b)
            a, c = pool.map(finish, range(2))
            eq(a, c)
            eq(_sim_reports(a["mission_win_result"]), {_REPORT_KEYS[0]: 8})
            saved = state.load()
            eq((_sim_books(saved), handlers._item_num(saved, 507), handlers._item_num(saved, 511)),
               ((8, 0, 5), 100064, 1))
            eq(saved["quest_progress"]["daily"]["coin_mission"], 1)
            # 只恢复落后的战场文件，L1 回执必须仍能阻止整关发第二次。
            b._BATTLE_STATE_PATH.write_bytes(board)
            _sim_reload(b)
            with _no_factory_writes(state):
                eq(_sim_call("accountMission", mission_id=1101)["mission_win_result"], a["mission_win_result"])
            eq(state.load(), saved)
            eq(start(0)["result"], True)
            eq(_sim_balance(state.load()), (0, 1))
    with _sim_case(1301) as (state, b):
        _sim_call("startMission", **_sim_start(1301))
        saved = state.load()
        with _sim_fail_replace(state.L1_FILE):
            _sim_reject(_sim_call("startTurn"))
        eq((state.load(), b._BATTLE["turn"]), (saved, 1))
        eq("mission_win_result" in _sim_call("startTurn"), True)
        eq(handlers._item_num(state.load(), 31), 1)

def _sim_write(state, *, finish=False, **params):
    action = "Outhouse/establish_build" + ("_finish" if finish else "")
    return _gateway_request(state, action, dict(establish_type=201, **params))


def _sim_materials(d):
    return handlers._item_num(d, 507), handlers._item_num(d, 506), int(d["user_info"]["gem"])


def t_sim_writing():
    """201 两种报告书到期登录仍待领取，显式并发领取只清一单，重登不重发。"""
    for special in (0, 1):
        with _login_case(_sim_seed()) as state:
            start = state.now()
            eq(_sim_write(state, num=2, special_report=special, cost_id=506, is_quick=False), {})
            saved = state.load()
            order = saved["outhouse_establish_info"][0]
            eq((order["build_starttime"], order["build_num"], order["build_tmp_data"]),
               (str(start), "2", "46:2" if special else "200001:2"))
            eq(_sim_materials(saved), (94000, 2994, 500))
            with _no_factory_writes(state):
                for action, params in (("establish_build", dict(num=1)), ("establish_build_finish", {})):
                    _sim_reject(handlers.dispatch("Outhouse/" + action, "42", dict(establish_type=201, **params)))
            with patch.object(state, "now", return_value=start + 14400):
                public = _login_request()
                eq(_sim_books(public), (0, 0, 5))
                eq(state.load()["outhouse_establish_info"][0]["build_tmp_data"], order["build_tmp_data"])
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(lambda _: handlers.dispatch(
                        "Outhouse/establish_build_finish", "42", dict(establish_type=201)), range(2)))
                eq(sum("EstablishBuild" in r for r in results), 1)
                _sim_reject(next(r for r in results if "EstablishBuild" not in r))
                valid = next(r for r in results if "EstablishBuild" in r)
                pkg = valid["EstablishBuild"]
                eq((pkg["gift"], pkg["item_ids"]), ("", "46-2") if special else ("200001-2", ""))
                room, = valid["outhouse_establish_info"]
                eq((room["build_starttime"], room["build_num"], room["build_tmp_data"]), ("0", "0", None))
                eq(_sim_books(_login_request()), (0, 2, 5) if special else (2, 0, 5))
                eq(_sim_materials(state.load()), (94000, 2994, 500))


def t_sim_accelerate():
    """205 满级 14400 秒，两种支付方式分别核对开工、半程加速和余额不足。"""
    for special in (0, 1):
        for at_start, cost, balance in ((True, 506, (94000, 1210, 500)), (True, 505, (94000, 2994, 428)),
                                        (False, 506, (94000, 2102, 500)), (False, 505, (94000, 2994, 464))):
            with _isolated_player(_sim_seed()) as state:
                with patch.object(state, "now", return_value=1798134753):
                    result = _sim_write(state, num=2, special_report=special, cost_id=cost, is_quick=at_start)
                if not at_start:
                    with patch.object(state, "now", return_value=1798141953):
                        result = _sim_write(state, finish=True, cost_id=cost, is_quick=True)
                saved = state.load()
                eq(result["EstablishBuild"]["item_ids" if special else "gift"], "46-2" if special else "200001-2")
                eq(_sim_materials(saved), balance)
                eq(_sim_books(saved), (0, 2, 5) if special else (2, 0, 5))
                eq(saved["outhouse_establish_info"][0].get("build_tmp_data"), None)
    seed = _sim_seed(free=6000)
    seed["item_with_user_info"][0]["number"] = "6"
    with _isolated_player(seed) as state, _no_factory_writes(state):
        _gateway_request(state, "Outhouse/establish_build", dict(establish_type=201, num=2, is_quick=True,
                                                               cost_id=506), "报告书加速费用不足。")


def t_sim_bad_orders():
    """坏参数、206 超限、冲突或未知产品拒单；含支付能力也不应覆写或清掉坏单。"""
    action = "Outhouse/establish_build"
    seed = _sim_seed(free=3000000)
    seed["outhouse_establish_info"][-1]["establish_lv"] = "0"
    with _isolated_player(seed) as state:
        req = dict(establish_type=201, num=2)
        with _no_factory_writes(state):
            for value in (True, False, 0, -2, 2.9, "2.0", None, [], 121, 10**30):
                _gateway_request(state, action, dict(req, num=value), "报告书订单无效。")
            for bad in (dict(establish_type=201), dict(num=2), dict(req, special_report=2),
                        dict(req, is_quick="yes"), dict(req, is_quick=True, cost_id=0),
                        dict(req, cost_id=505, payway="build_coin"), dict(req, cost_id=507)):
                _sim_reject(handlers.dispatch(action, "42", bad))
            _gateway_request(state, action + "_finish", dict(establish_type=201), "报告书订单无效。")
        eq(_sim_write(state, num=120), {})
    for change in (dict(build_num="0"), dict(build_num=True), dict(build_starttime="0"),
                   dict(build_starttime="1999999999"), dict(build_num="641", build_tmp_data="46:641"),
                   *(dict(build_tmp_data=v) for v in ("46:3", "200002:2", "0:2", "abc", "", None, "46:2:3"))):
        seed = _sim_seed()
        row = seed["outhouse_establish_info"][0]
        row.update(build_num="2", build_starttime="1798100000", build_tmp_data="200001:2")
        row.update(change)
        with (_isolated_player(seed) as state, _no_factory_writes(state),
              patch.object(state, "now", return_value=1798134753)):
            _gateway_request(state, action + "_finish", dict(establish_type=201), "报告书订单无效。")
            _gateway_request(state, action, req, "报告书订单无效。")
    for seed in (_sim_seed(free=0), dict(_sim_seed(), outhouse_establish_info=[])):
        with _isolated_player(seed) as state, _no_factory_writes(state):
            _sim_reject(handlers.dispatch(action, "42", req))
    with _isolated_player(_sim_seed()) as state:
        for route, order in ((action, req), (action + "_finish", dict(establish_type=201, is_quick=True, cost_id=505))):
            saved = state.load()
            with _sim_fail_replace(state.L1_FILE):
                _gateway_request(state, route, order, "报告书保存失败，请重试。")
            eq(state.load(), saved)
            _gateway_request(state, route, order)
        eq(_sim_books(state.load()), (2, 0, 5))


def _equip_order_seed(tickets=30):
    data = _player()
    data["mission_with_user_info"] = [dict(mission_id="20", is_open="1", is_close="0", win_counter="0")]
    data["user_info"]["quickDevelop"] = str(tickets)
    data["item_with_user_info"][1]["number"] = str(tickets)
    return data


def t_batch_quick_fee():
    from handlers_impl import train
    req = dict(mp=150, ammo=150, mre=150, part=150, build_multi=2, build_quick=1, build_heavy=1)
    route = "Equip/developMulti"
    with (_isolated_player(_equip_order_seed()) as state, patch.object(train, "roll_equip_id", return_value=77)):
        out = _gateway_request(state, route, req)
        saved = state.load()
        eq((handlers._item_num(saved, 3), saved["user_info"]["quickDevelop"]), (10, "10"))
        eq([r["equip_with_user"]["id"] for r in out], ["60000001", "60000002"])
        eq((len(saved["equip_with_user_info"]), handlers._item_num(saved, 2)), (2, 3))
        with _no_factory_writes(state):
            _gateway_request(state, route, req, "无法制造，请检查栏位、资源与契约。")


def t_batch_all_or_none():
    """缺槽时不能让 506 进入按请求数扣费的成功分支。"""
    from handlers_impl import train
    data = _equip_order_seed()
    data["user_info"]["max_equip_build_slot"] = "0"
    with (_isolated_player(data) as state, _no_factory_writes(state),
          patch.object(train, "roll_equip_id", return_value=77) as roll):
        req = dict(mp=150, ammo=150, mre=150, part=150, build_multi=1, build_quick=1)
        _gateway_request(state, "Equip/developMulti", req, "无法制造，请检查栏位、资源与契约。")
        roll.assert_not_called()
    data["user_info"]["max_equip_build_slot"] = "1"
    for route in ("Equip/developMulti", "Equip/developEquip"):
        for quick in (0, 1):
            with (_isolated_player(data) as state, _no_factory_writes(state),
                  patch.object(train, "roll_equip_id", return_value=77) as roll):
                req = dict(mp=150, ammo=150, mre=150, part=150, build_multi=2, build_quick=quick)
                _gateway_request(state, route, req, "无法制造，请检查栏位、资源与契约。")
                roll.assert_not_called()


def _quick_slot(kind, heavy, tickets):
    data = _equip_order_seed(tickets)
    if kind == "Gun":
        data["develop_act_info"] = [dict(build_slot="1", gun_id="5", start_time="1798134753",
                                         develop_type="2" if heavy else "0")]
        data["_build_pending"] = {"1": "5"}
    else:
        data["develop_equip_act_info"] = {"1": dict(build_slot=1, equip_id="77", start_time=1798134753,
                                                     type=3 if heavy else 1)}
        data["_equip_build_pending"] = {"1": "77"}
    return data


def t_quick_refuse():
    for route in ("Gun/quickDevelop", "Equip/quickDevelop", "Equip/QuickEquipDevelop"):
        with _isolated_player(_equip_order_seed()) as state, _no_factory_writes(state):
            _gateway_request(state, route, {"build_slot": 1}, "当前栏位没有可加速的制造。")
            _gateway_request(state, route, {"build_slot": True}, "制造参数无效。")
        for heavy, tickets in ((False, 0), (True, 9)):
            seed = _quick_slot(route.split("/")[0], heavy, tickets)
            with (_isolated_player(seed) as state, _no_factory_writes(state),
                  patch.object(state, "now", return_value=1798134753)):
                _gateway_request(state, route, {"build_slot": 1}, "快速制造契约不足。")


def t_quick_once():
    for kind in ("Gun", "Equip"):
        route = kind + "/quickDevelop"
        for heavy, left in ((False, 29), (True, 20)):
            req = dict(build_slot=1, build_heavy=int(not heavy))
            with (_isolated_player(_quick_slot(kind, heavy, 30)) as state,
                  patch.object(state, "now", return_value=1798134753) as clock):
                _gateway_request(state, route, req, ack=True)
                eq(handlers._item_num(state.load(), 3), left)
                clock.return_value += 2
                with _no_factory_writes(state):
                    _gateway_request(state, route, req, "当前栏位没有可加速的制造。")
                _gateway_request(state, kind + "/finishDevelop", {"build_slot": 1})
                eq(handlers._item_num(state.load(), 3), left)
                with _no_factory_writes(state):
                    _gateway_request(state, route, req, "当前栏位没有可加速的制造。")


def t_fairy_reject():
    from handlers_impl import fairy
    req = dict(mp=10, ammo=20, mre=30, part=0, build_multi=1, build_quick=1)
    finish = dict(build_slot=1, if_quick=1)
    with _isolated_player(_player()) as state, _no_factory_writes(state):
        _gateway_request(state, "Fairy/finishDevelop", finish, "妖精未完成、栏位无效或快速制造契约不足。")
        _gateway_request(state, "Fairy/develop", req, "无法制造，请检查栏位、资源与契约。")
        _gateway_request(state, "Fairy/develop", dict(req, build_multi=0), "制造参数无效。")
    with (_isolated_player(_equip_order_seed()) as state, patch.object(fairy, "roll_fairy_id", return_value=1),
          patch.object(state, "now", return_value=1798134753)):
        with _no_factory_writes(state), patch.object(fairy, "_collect_fairy", return_value=(1, None, 0)):
            _gateway_request(state, "Fairy/develop", req, "无法制造，请检查栏位、资源与契约。")
        out = _gateway_request(state, "Fairy/develop", req)
        eq(out[0]["fairy_with_user"]["fairy_id"], 1)
        eq(handlers._item_num(state.load(), 3), 20)
        _gateway_request(state, "Fairy/develop", dict(req, build_quick=0))
        with _no_factory_writes(state):
            _gateway_request(state, "Fairy/develop", dict(req, build_slot=1),
                             "无法制造，请检查栏位、资源与契约。")
        out = _gateway_request(state, "Fairy/finishDevelop", finish)
        eq(out["fairy_with_user"] > 0, True)
        eq(handlers._item_num(state.load(), 3), 10)


def t_daily_quick_rewards():
    """灰域 51 期积分、进度奖和重放。daily_pt_item 首键只表示 10736。"""
    from handlers_impl import activity
    daily = activity.daily_data
    for kills, tickets in ((0, 22), (5, 25)):
        seed = dict(user_info={"id": "42"}, item_with_user_info=[
            dict(item_id="3", number="7"), dict(item_id="10736", number="790")],
            daily_cycle=dict(cycle_id=51, map_id=1, boss_kills=kills, item_id=10736, difficulty=1),
            daily_status_with_user_info=dict(difficulty=1, point_item_id=10736, completed_spots=[]),
            daily_map_with_user_info=[dict(spot_id=i, spot_type=1, sub_type=2, day_mission_id=0,
                                           night_mission_id=0, daily_pt=10) for i in (1, 2)])
        with (_isolated_player(seed) as state, patch.dict(os.environ, GF_DAILY="1"),
              patch.object(state, "now", return_value=1798592400)):
            for replay in (False, True):
                result = daily.apply_battle_result(True, 1, 0, state.now(), grant_prize=activity._daily_grant_prize)
                eq((result["ok"], result["replay"]), (True, replay))
                eq(handlers._item_num(state.load(), 3), tickets)
                eq(activity._daily_sync_keys()["daily_pt_item"], {"10736": 800})
                eq(sorted(result["drop"]), ["component", "equip", "gun", "v_component"])


def _auto_seed(tickets=4):
    data = _player()
    data["user_info"].update(maxteam="2", lv="1", experience="0")
    data["gun_with_user_info"] = [dict(id=str(i), team_id=str(i), gun_id="5", gun_level="1",
                                       gun_life="100", gun_exp="0") for i in (1, 2)]
    data["item_with_user_info"].append(dict(item_id="525", number=str(tickets)))
    return data


def t_auto_teams():
    route = "Automission/startAutomission"
    req = dict(auto_mission_id=5, number=1, team_ids=[1])
    for teams in ([], [0], [1, 1], [True], [-1], [3], [1, None], "1,,2"):
        with _isolated_player(_auto_seed()) as state, _no_factory_writes(state):
            _gateway_request(state, route, dict(req, team_ids=teams), "自律作战梯队无效或已占用。")
    with _isolated_player(_auto_seed()) as state:
        with _no_factory_writes(state):
            _gateway_request(state, route, dict(req, auto_mission_id=9), "自律作战梯队无效或已占用。")
        _gateway_request(state, route, dict(req, auto_mission_id=9, team_ids=[2, 1]))
        eq(state.load()["auto_mission_act_info"][0]["team_ids"], "2,1")
        with _no_factory_writes(state):
            _gateway_request(state, route, req, "自律作战梯队无效或已占用。")
    with (_isolated_player(_auto_seed()) as state, _no_factory_writes(state),
          patch.dict(handlers._BATTLE, mission_id=5, team_spots={"1": 12})):
        _gateway_request(state, route, req, "自律作战梯队无效或已占用。")
    for key, rows in (("gun_with_user_info", []), ("operation_act_info", [dict(team_id="1")])):
        with _isolated_player(dict(_auto_seed(), **{key: rows})) as state, _no_factory_writes(state):
            _gateway_request(state, route, req, "自律作战梯队无效或已占用。")


def t_auto_start_once():
    req = dict(auto_mission_id=5, number=1, team_ids=[1], is_quick=1)
    start = "Automission/startAutoMission"
    with _isolated_player(_auto_seed()) as state, patch.object(state, "now", return_value=1798603200):
        for i in (1, 2):
            _gateway_request(state, start, req)
            with _no_factory_writes(state):
                for teams in ([1], [2]):
                    _gateway_request(state, "Automission/startAutomission", dict(req, team_ids=teams),
                                     "该关卡已有自律作战。")
            eq(handlers._item_num(state.load(), 525), 4 - i)
            out = _gateway_request(state, "Automission/finishAutomission", dict(auto_mission_id=5))
            eq((out["success_number"], out["auto_mission_act_info"]), (1, []))
            saved = state.load()
            eq([int(saved["user_info"][k]) for k in ("mp", "ammo", "mre", "part")],
               [5000 - 5*i, 5000 - 5*i, 5000 - 5*i, 5000 - i])
        with _no_factory_writes(state):
            _gateway_request(state, "Automission/quickAutoMission", req, "没有可加速的自律作战。")


def t_auto_funds():
    req = dict(auto_mission_id=5, number=2, team_ids=[1], is_quick=1)
    route = "Automission/startAutoMission"
    for key in ("mp", "ammo", "mre", "part", "tickets"):
        seed = _auto_seed(0 if key == "tickets" else 4)
        if key != "tickets":
            seed["user_info"][key] = "1" if key == "part" else "9"
        with _isolated_player(seed) as state, _no_factory_writes(state):
            _gateway_request(state, route, req, "自律作战资源或快速自律券不足。")
    with _isolated_player(_auto_seed()) as state, patch.object(state, "now", return_value=1798603200):
        _gateway_request(state, route, dict(req, is_quick=0))
        with _no_factory_writes(state):
            _gateway_request(state, route, req, "该关卡已有自律作战。")
        out = _gateway_request(state, "Automission/quickAutoMission", dict(auto_mission_id=5))
        eq((out["success_number"], handlers._item_num(state.load(), 525)), (2, 3))
        eq([state.load()["explore_info"][k] for k in ("mp", "ammo", "mre", "part")],
           ["4990", "4990", "4990", "4998"])
    with _isolated_player(_auto_seed(0)) as state:
        _gateway_request(state, route, dict(req, is_quick=0))
        with _no_factory_writes(state):
            _gateway_request(state, "Automission/quickAutomission", req, "自律作战资源或快速自律券不足。")


def t_order_concurrency():
    """两次请求读同一余额、最后一笔材料或同一个槽，只有一次能提交。"""
    cases = [
        ("Squad/addSquadProgress", dict(squad_id=1, piece_num=10, data_num=0),
         _squad_seed(20), 301, 10),
        ("Mission/simulation", dict(m_type=1, m_id=1103, count=1),
         dict(user_info=dict(id="42", bp="0", bp_pay="3")), 511, 1),
        ("Automission/startAutoMission", dict(auto_mission_id=5, team_ids=[1], number=1, is_quick=1),
         _auto_seed(), 525, 3),
    ]
    for kind, key in (("Gun", "_build_pending"), ("Equip", "_equip_build_pending")):
        # 仅有 pending 的旧档，第一次加速仍可成功，不能因缺 act 丢失防重。
        cases.append((kind + "/quickDevelop", dict(build_slot=1),
                      dict(_equip_order_seed(3), **{key: {"1": "5"}}), 3, 2))
    for route, req, seed, item, left in cases:
        with (_isolated_player(seed) as state, ThreadPoolExecutor(2) as pool,
              patch.object(state, "save", wraps=state.save) as save):
            replies = list(pool.map(lambda _: handlers.dispatch(route, "42", req), range(2)))
            failures = [r for r in replies if isinstance(r, dict) and r.get("__raw_text__", "").startswith("error:202|")]
            eq((len(failures), save.call_count, handlers._item_num(state.load(), item)), (1, 1, left), route)


def t_order_replace_failure():
    """L1 原子替换失败时，收据、扣费、发奖均不能提交或进入成功回调。"""
    from pathlib import Path
    from handlers_impl import train
    order = dict(mp=150, ammo=150, mre=150, part=150, build_slot=1)
    for route, req, seed in (
            ("Dorm/squadGuideFinish", {}, dict(user_info=dict(id="42"))),
            ("Squad/addSquadProgress", dict(squad_id=1, piece_num=10, data_num=0), _squad_seed()),
            ("Mission/simulation", dict(m_type=1, m_id=1103, count=1),
             dict(user_info=dict(id="42", bp="1", bp_pay="2"))),
            ("Gun/quickDevelop", dict(build_slot=1), _quick_slot("Gun", True, 12)),
            ("Equip/developMulti", dict(order, build_multi=2, build_quick=1), _equip_order_seed()),
            ("Automission/startAutoMission", dict(auto_mission_id=5, team_ids=[1], number=1, is_quick=1),
             _auto_seed()),
            ("Index/gameSetting", dict(settings={"a": True}), dict(user_info=dict(id="42"), user_game_setting=[])),
            ("Mall/buyUniform", dict(mall_ids=["1211"]), dict(user_info=dict(id="42", gem="3000"))),
            ("Equip/develop", order, _equip_order_seed())):
        with (_isolated_player(seed) as state, patch.object(train, "roll_equip_id", return_value=77),
              patch.object(Path, "replace", side_effect=OSError("injected")) as replace):
            raw = state.L1_FILE.read_bytes()
            _gateway_request(state, route, req, "结算异常，请重新登录确认库存。")
            eq(replace.call_count, 1, route)
            eq((state.L1_FILE.read_bytes() == raw, state.L1_TMP.exists(), state.L1_LOG.exists()),
               (True, False, False), route)


def t_quick_slot_lifecycle():
    """实际开工记录保留费率。加速、领取、同槽再造互不复扣。"""
    from handlers_impl import train, index
    for kind, heavy in (("Gun", 1), ("Equip", 3)):
        seed = _equip_order_seed()
        seed["user_info"]["max_build_slot"] = "3"
        seed["item_with_user_info"].append(dict(item_id="1", number="5"))
        route = "Gun/developGun" if kind == "Gun" else "Equip/develop"
        quick = "Gun/quickDevelop" if kind == "Gun" else "Equip/QuickEquipDevelop"
        order = dict(mp=150, ammo=150, mre=150, part=150, build_slot=1, build_heavy=heavy)
        with (_isolated_player(seed) as state, patch.object(state, "now", return_value=1798134753),
              patch.object(train, "roll_equip_id", return_value=77), patch.object(index, "roll_gun", return_value=5)):
            for flag, left in ((heavy, 20), (0, 19)):
                _gateway_request(state, route, dict(order, build_heavy=flag))
                _gateway_request(state, quick, {"build_slot": 1}, ack=True)
                saved = state.load()
                eq((handlers._item_num(saved, 3), saved["user_info"]["quickDevelop"]), (left, str(left)))
                eq("_quick_develop_paid" in index._login_public_data(json.dumps(saved)), False)
                out = _gateway_request(state, kind + "/finishAllDevelop", {"is_cost_item3": 1})
                eq((out["cost_item3_num"], handlers._item_num(state.load(), 3)), (0, left))
            _gateway_request(state, route, order)
            out = _gateway_request(state, kind + "/finishAllDevelop", {"is_cost_item3": 1})
            eq((out["cost_item3_num"], handlers._item_num(state.load(), 3)), (10, 9))


def t_first_story_login():
    won = dict(id="81", mission_id="5", win_counter="1", medal1="1", medal2="1", medal4="1")
    for old, expected in (([], [5]), ([dict(mission_id="5", win_counter="0")], [5]),
                          ([won], [5, 6, 11]), ({"5": won}, [5, 6, 11]),
                          ({"5": dict(id="81", win_counter="1", medal1="1", medal2="1", medal4="1")},
                           [5, 6, 11])):
        seed = dict(user_info=dict(id="42", gun_collect="1,2,3,4,5,6,7,8,9"), mission_with_user_info=old)
        with _isolated_player(seed) as state:
            handlers.settle_simulation_missions_now()
            handlers.settle_mission_unlocks_now()
            rows = state.load()["mission_with_user_info"]
            eq(len(rows), 15 + len(expected))
            eq(sorted(int(r["mission_id"]) for r in rows if int(r["mission_id"]) < 1101), expected)
            if len(expected) == 3:
                row = next(r for r in rows if str(r["mission_id"]) == "5")
                eq({k: row[k] for k in won}, won)
            with _no_factory_writes(state):
                eq(handlers.settle_simulation_missions_now(), 0)
                eq(handlers.settle_mission_unlocks_now(), 0)

    # 登录网关还有模拟关播种之前的结算，以及之后的活动投影、缓存和信封。
    data = _login_player()
    data["mission_with_user_info"] = {"5": won}
    with _login_case(data) as state:
        for pc in (False, True):
            out = _login_request(pc=pc)
            for saved in (out, state.load()):
                missions = {str(r["mission_id"]): r for r in saved["mission_with_user_info"]}
                eq({k: missions["5"][k] for k in won}, won)
                eq(set(missions) & {"6", "11", "20"}, {"6", "11"})


def t_legacy_settings():
    for old in ([], "legacy", None, 0, dict(keep="ok")):
        seed = dict(user_info=dict(id="42"), user_game_setting=old)
        with _isolated_player(seed) as state:
            _gateway_request(state, "Index/gameSetting", {"settings": {"a": True}}, ack=True)
            eq(state.load()["user_game_setting"],
               dict(old if isinstance(old, dict) else {}, uid="42", settings='{"a":true}'))


def t_uniform_format():
    now = 1798675200
    for req, balance in ((dict(mall_ids=[1211]), "3000"), (dict(mall_ids=[1212, 1211]), "3000"),
                         (dict(mall_ids=["1211"], mall_id="1212", num=2), "3000"),
                         (dict(mall_ids=["1211"], num=1), "3000"), (dict(mall_ids=["1211"], mall_list=[]), "3000"),
                         (dict(mall_ids=["1211", "1212"]), "2200"), (dict(mall_id=1211, num=1), "2600")):
        with (_isolated_player(dict(user_info=dict(id="42", gem="3000"))) as state,
              patch.object(state, "now", return_value=now)):
            if balance == "3000":
                with _no_factory_writes(state):
                    eq(handlers.dispatch("Mall/buyUniform", "42", req), {"status": 0}, req)
            else:
                reply = handlers.dispatch("Mall/buyUniform", "42", req)
                ids = [1211, 1212] if "mall_ids" in req else [1211]
                _check_uniform_prize(reply, state.load()["commander_uniform_info"],
                                     [(cid, now) for cid in ids])
            eq(state.load()["user_info"]["gem"], balance)


def t_equip_story_gate():
    from handlers_impl import train
    req = dict(mp=150, ammo=150, mre=150, part=150, build_slot=1)
    for rows in ([], [dict(mission_id="19", win_counter="0")],
                 [dict(mission_id="20", is_open="0")], [dict(mission_id="20", is_close="1")]):
        with (_isolated_player(dict(_player(), mission_with_user_info=rows)) as state, _no_factory_writes(state),
              patch.object(train, "roll_equip_id", return_value=77) as roll):
            for action in ("develop", "StartEquipDevelop", "startDevelop", "produceDevelop", "spProduceDevelop",
                           "developMulti", "developEquip"):
                _gateway_request(state, "Equip/" + action, req, "请先开放普通 2-6。")
            roll.assert_not_called()
    seed = dict(_player(), mission_with_user_info=[dict(mission_id="19", win_counter="1")])
    with _isolated_player(seed) as state, patch.object(train, "roll_equip_id", return_value=77):
        handlers.settle_simulation_missions_now()
        handlers.settle_mission_unlocks_now()
        row = next(r for r in state.load()["mission_with_user_info"] if r["mission_id"] == "20")
        eq((row["is_open"], row["win_counter"]), ("1", "0"))
        eq(_gateway_request(state, "Equip/develop", req)["equip_id"], 77)
        out = _gateway_request(state, "Equip/developMulti", dict(req, build_slot=3, build_multi=2))
        eq([r["slot"] for r in out["equip_ids"]], [3, 5])
        eq(handlers._item_num(state.load(), 2), 2)
    with _isolated_player(dict(_player(), mission_with_user_info=[], _equip_build_pending={"1": "77"})) as state:
        out = _gateway_request(state, "Equip/finishDevelop", {"build_slot": 1})
        eq(out["equip_with_user"]["equip_id"], "77")


def t_fixcost_bad_rows():
    """修复枪表有空行、截断行或非法系数时，仍能查到前后的有效人形。"""
    import fixcost
    from pathlib import Path
    guns = {"columns": ["id", "type", "ratio_life"],
            "rows": [[1, 3, 100], [], None, [2], [3, 1], [True, 1, 90], [4, 7, 10],
                     [5, 2, False], [6, 1, "bad"], [7, 2, 0], ["8", "2", "90"]]}
    with (patch.object(fixcost, "_cache", {}),
          patch.object(Path, "read_text", side_effect=[json.dumps(guns), "[]", "[]"])):
        eq([fixcost.gun_type_of(i) for i in range(1, 9)], [3, None, None, None, None, None, None, 2])


_ORG_ALL = "Fetter/receiveAllOrgBounty"
_ORG_ONE = "Fetter/receiveOrgBounty"
_ORG_NONE = {"status": 1, "get_org_bounty_ids": []}
_ORG_SECOND = [1010001, 1010002, 1010003, 1010004, 1010102]


def _org_player(level=2, dept=101):
    return dict(user_info=dict(id="42"), org_bounty_with_user=[],
                org_department_info=[dict(department_id=str(dept), level=level)])


def _org_row(bid, stamp="0"):
    return dict(user_id="42", org_bounty_id=str(bid), get_time=stamp)


def t_org_bounty_matrix():
    """506 的 98 个档位分别从空历史领取。独立列出常规行之外的家具档和 101 三级。"""
    from handlers_impl import common
    maxima = (3, 17, 16, 15, 11, 9, 16, 11)
    extras = ((2, 4), (7, 3), (9, 3), (7, 3), (4, 3), (3, 4), (10, 5), (6, 3))
    levels = [(dep, lv) for dep, top in enumerate(maxima, 101) for lv in range(1, top + 1)]
    eq(sorted((r[1], r[2]) for r in common._stc_zip_rows(5184)), levels)
    got = []
    with _isolated_player({}) as state, patch.object(state, "now", return_value=1798134753):
        for dep, lv in levels:
            seed = _org_player(str(lv), dep)
            state.L1_FILE.write_text(json.dumps(seed), encoding="utf8")
            tier, count = extras[dep - 101]
            ids = [dep * 10000 + i for i in range(1, count + 1)] if tier == lv else []
            ids.append(dep * 10000 + 100 + lv)
            if (dep, lv) == (101, 3):
                ids.extend([1010104, 1010105])
            req = dict(department_id=dep, level=lv)
            with patch.object(state, "save", wraps=state.save) as save:
                out = handlers.dispatch(_ORG_ALL, "42", req)
                eq((out["status"], out["get_org_bounty_ids"], "prize" in out, save.call_count),
                   (0, ids, False, 1), str(req))
            eq(all(type(i) is int for i in out["get_org_bounty_ids"]), True)
            got.extend(out["get_org_bounty_ids"])
            eq(state.load()["org_bounty_with_user"], [_org_row(i, "1798134753") for i in ids])
            with _no_factory_writes(state):
                eq(handlers.dispatch(_ORG_ALL, "42", req), _ORG_NONE)
    eq((len(maxima), len(levels), len(got), len(set(got))), (8, 98, 128, 128))
    eq(sorted(got), sorted(r["id"] for r in common._stc_zip_rows(5114)))


def t_org_bounty_package():
    """精确单档、跨档一键、家具实例和 5114 倍率。两个按钮都读根 Package。"""
    for level, ids, amount in ((2, _ORG_SECOND, 1000), (0, [1010101] + _ORG_SECOND, 1100)):
        with _isolated_player(_org_player()) as state:
            req = dict(department_id=101, level=level)
            with patch.object(state, "save", wraps=state.save) as save:
                out = _gateway_request(state, _ORG_ALL, req)
                eq(save.call_count, 1)
            furniture = [dict(dorm_with_user_id=i, furniture_id=60000 + i) for i in range(1, 5)]
            eq(out, dict(status=0, get_org_bounty_ids=ids, user_exp=0, gem=0, core=0, bp_pay=0,
                         mp=amount, ammo=amount, mre=amount, part=amount, item_ids="", gift="", coins="",
                         skin="", gun_id=[], equip_ids=[], fairy_ids=[], chip=[], furniture=furniture,
                         guns=[], equips=[], fairys=[], commander_uniform=[], sangvis_list=[],
                         vehicle_component_list=[], gun_with_user_id=0, fairy_with_user_id=0))
            saved = state.load()
            _factory_wallet(saved, [amount] * 4)
            eq([(r["id"], r["furniture_id"]) for r in saved["furniture_with_user_info"]],
               [("1", "60001"), ("2", "60002"), ("3", "60003"), ("4", "60004")])
            eq(len({r["get_time"] for r in saved["org_bounty_with_user"]}), 1)
            with _no_factory_writes(state):
                eq(_gateway_request(state, _ORG_ALL, req), _ORG_NONE)
            if level:
                eq(handlers.dispatch(_ORG_ALL, "42", {"id": 101, "lev": 0})["get_org_bounty_ids"],
                   [1010101])
                _factory_wallet(state.load(), [1100] * 4)
    with _isolated_player(_org_player(3)) as state:
        out = handlers.dispatch(_ORG_ALL, "42", dict(department_id=101, level=0, id=101, lev=0))
        eq(out["get_org_bounty_ids"], [1010101] + _ORG_SECOND + [1010103, 1010104, 1010105])
        eq((out["mp"], out["core"], out["item_ids"]), (6100, 120, "1-30"))
        _factory_wallet(state.load(), [6100] * 4)
        eq((state.load()["user_info"]["core"], handlers._item_num(state.load(), 1)), ("120", 30))
    with _isolated_player(_org_player(1, 104)) as state:
        out = handlers.dispatch(_ORG_ALL, "42", dict(id=104, lev=1))
        eq((out["get_org_bounty_ids"], out["item_ids"]), ([1040101], "1-1,9-5"))
        eq([handlers._item_num(state.load(), i) for i in (1, 9)], [1, 5])
    with _isolated_player(_org_player(2, 103)) as state:
        out = handlers.dispatch(_ORG_ALL, "42", dict(department_id=103, level=2))
        eq(out["coins"], "1-1000,2-1000,3-1000")
        eq([state.load()["user_info"]["coin%d" % i] for i in (1, 2, 3)], ["1000"] * 3)


def t_org_bounty_reject():
    """即使每行都预置，缺部门、坏等级、越级、坏历史和冲突别名也不能退化为一键。"""
    seed = _org_player(1)
    seed["org_bounty_with_user"] = [_org_row(i) for i in [1010101] + _ORG_SECOND + [1010103, 1010104, 1010105]]
    with _isolated_player(seed) as state, _no_factory_writes(state):
        for req in (None, [], {}, {"level": 0}, {"department_id": 101}, {"department_id": 101, "level": 3},
                    {"department_id": 101, "id": 102, "level": 1}, {"id": 101, "lev": 0, "level": 1}):
            eq(handlers.dispatch(_ORG_ALL, "42", req), _ORG_NONE, str(req))
        for bad in (None, "", False, True, -1, 1.0, 1.5, 101.0, 1010101.0, "1", "101", "1010101",
                    "x", [], {}, 999, 10**30):
            eq(handlers.dispatch(_ORG_ALL, "42", dict(department_id=101, level=bad)), _ORG_NONE)
            eq(handlers.dispatch(_ORG_ALL, "42", dict(department_id=bad, level=0)), _ORG_NONE)
            eq(handlers.dispatch(_ORG_ONE, "42", dict(org_bounty_id=bad)), {"status": 0})
        eq(handlers.dispatch(_ORG_ONE, "42", dict(org_bounty_id=1010102)), {"status": 0})
        eq(handlers.dispatch(_ORG_ONE, "42", dict(org_bounty_id=1010101, id=1010102)), {"status": 0})
        eq(_gateway_request(state, _ORG_ALL, dict(department_id=0, level=1)), _ORG_NONE)
        with patch.object(state, "now", return_value=0):
            eq(handlers.dispatch(_ORG_ALL, "42", dict(department_id=101, level=1)), _ORG_NONE)
    missing = dict(user_info=seed["user_info"], org_bounty_with_user=seed["org_bounty_with_user"])
    cases = [missing, _org_player(1, 102), dict(seed, org_department_info={}),
             dict(seed, org_department_info=[dict(department_id=101, level=2), dict(department_id=101, level=1)]),
             dict(user_info=seed["user_info"], org_department_info=seed["org_department_info"])]
    cases.extend(dict(missing, org_department_info=[dict(department_id="101", level=v)])
                 for v in (None, 0, "0", -1, "bad", True, 1.5, 99))
    cases.extend(dict(seed, org_bounty_with_user=v)
                 for v in (None, {}, "bad", [None], [dict(org_bounty_id="1010101")],
                           [_org_row(1010101, "")], [_org_row(1010101, False)]))
    for data in cases:
        with _isolated_player(data) as state, _no_factory_writes(state):
            for level in (0, 1):
                eq(handlers.dispatch(_ORG_ALL, "42", dict(department_id=101, level=level)), _ORG_NONE)
            eq(handlers.dispatch(_ORG_ONE, "42", dict(org_bounty_id=1010101)), {"status": 0})


def t_org_bounty_history():
    """同 ID 已领优先，未领行保留原字段，旧路由只发指定行，与两个按钮共用已领集。"""
    seed = _org_player(3)
    rows = seed["org_bounty_with_user"]
    rows.extend([dict(_org_row(1010001, 0), old=1), _org_row(1010002), _org_row(1010002, "7"),
                 _org_row(1010103), dict(_org_row(1010003), org_bounty_id=1010003)])
    with _isolated_player(seed) as state, patch.object(state, "now", return_value=1798134753):
        with _no_factory_writes(state):
            eq(handlers.dispatch(_ORG_ONE, "42", dict(org_bounty_id=1010002)), {"status": 0})
        out = handlers.dispatch(_ORG_ALL, "42", dict(department_id=101, level=2))
        eq(out["get_org_bounty_ids"], [1010001, 1010003, 1010004, 1010102])
        eq([r["furniture_id"] for r in out["furniture"]], [60001, 60003, 60004])
        rows[0]["get_time"] = rows[4]["get_time"] = "1798134753"
        rows.extend([_org_row(1010004, "1798134753"), _org_row(1010102, "1798134753")])
        eq(state.load()["org_bounty_with_user"], rows)
        with _no_factory_writes(state):
            eq(handlers.dispatch(_ORG_ALL, "42", dict(id=101, lev=2)), _ORG_NONE)
    with _isolated_player(_org_player()) as state:
        old = _gateway_request(state, _ORG_ONE, dict(org_bounty_id=1010102))
        eq((old["status"], old["id"], old["prize"]["id"], old["prize"]["mp"]), (1, 1010102, 1010102, 1000))
        eq(old["prize"]["chip"], "")
        eq([r["org_bounty_id"] for r in old["org_bounty_with_user"]], ["1010102"])
        with _no_factory_writes(state):
            for key in ("id", "bounty_id", "org_bounty_id"):
                eq(handlers.dispatch(_ORG_ONE, "42", {key: 1010102}), {"status": 0})
        eq(handlers.dispatch(_ORG_ALL, "42", dict(id=101, lev=2))["get_org_bounty_ids"], _ORG_SECOND[:4])
        _factory_wallet(state.load(), [1000] * 4)


def t_org_bounty_config():
    """末行奖包缺失、空包、残行或坏数量必须在第一件家具入账前截停。"""
    from handlers_impl import common, shop
    req = dict(department_id=101, level=2)
    with _isolated_player(_org_player()) as state, _no_factory_writes(state):
        with patch.object(shop, "_grant_package", side_effect=AssertionError("未预检完整就发奖")):
            read = common._prize_all_row
            for bad in (None, {"mp": 1}, dict(read(21011), mp=0, ammo=0, mre=0, part=0),
                        dict(read(21011), item_ids="1-bad")):
                with patch.object(common, "_prize_all_row",
                                  side_effect=lambda pid: bad if int(pid) == 21011 else read(pid)):
                    eq(_gateway_request(state, _ORG_ALL, req), _ORG_NONE)
                    eq(handlers.dispatch(_ORG_ALL, "42", dict(id=101, lev=0)), _ORG_NONE)
                    eq(handlers.dispatch(_ORG_ONE, "42", dict(id=1010102)), {"status": 0})
            tables = common._stc_zip_rows
            no_first = [r for r in tables(5184) if r[1:3] != [101, 1]]
            for tid, broken in ((5114, []), (5184, []), (5184, no_first), (5114, tables(5114) + tables(5114)[:1])):
                with patch.object(shop, "_stc_zip_rows", side_effect=lambda t: broken if int(t) == tid else tables(t)):
                    for lv in (0, 1):
                        eq(handlers.dispatch(_ORG_ALL, "42", dict(department_id=101, level=lv)), _ORG_NONE)
                    eq(handlers.dispatch(_ORG_ONE, "42", dict(id=1010101)), {"status": 0})


def t_org_bounty_race():
    """同档双击与新旧路由争同一 ID，真实账户锁内只能提交一次。"""
    from threading import Barrier
    for other in (_ORG_ALL, _ORG_ONE):
        req = dict(department_id=101, level=1)
        second = req if other == _ORG_ALL else dict(org_bounty_id=1010101)
        start = Barrier(2, timeout=5)

        def claim(route, body):
            start.wait()
            return handlers.dispatch(route, "42", body)

        with (_isolated_player(_org_player(1)) as state, patch.object(state, "save", wraps=state.save) as save,
              ThreadPoolExecutor(max_workers=2) as pool):
            futures = [pool.submit(claim, _ORG_ALL, req), pool.submit(claim, other, second)]
            a, b = [job.result() for job in futures]
            if other == _ORG_ALL:
                winner, refused = sorted((a, b), key=lambda r: r["status"])
                eq((winner["get_org_bounty_ids"], refused), ([1010101], _ORG_NONE))
            elif a == _ORG_NONE:
                eq((b["status"], b["prize"]["id"]), (1, 1010101))
            else:
                eq((a["get_org_bounty_ids"], b), ([1010101], {"status": 0}))
            eq((save.call_count, len(state.load()["org_bounty_with_user"])), (1, 1))
            _factory_wallet(state.load(), [100] * 4)


def t_org_bounty_commit():
    """写临时文件或替换失败没有成功包，原档可原样重试。重登不泄漏零时间行。"""
    from pathlib import Path
    from handlers_impl import common
    req = dict(department_id=101, level=2)
    for route, body, refusal in ((_ORG_ALL, req, _ORG_NONE), (_ORG_ONE, dict(org_bounty_id=1010102), {"status": 0})):
        with _isolated_player(_org_player()) as state:
            before = state.L1_FILE.read_bytes()
            for method in ("write_text", "replace"):
                with patch.object(Path, method, side_effect=OSError("injected")) as fault:
                    eq(_gateway_request(state, route, body), refusal)
                    eq(fault.call_count, 1)
                eq((state.L1_FILE.read_bytes(), state.L1_TMP.exists(), state.L1_LOG.exists()), (before, False, False))
            eq(handlers.dispatch(route, "42", body)["status"], int(route == _ORG_ONE))
            _factory_wallet(state.load(), [1000] * 4)
    seed = _org_player()
    seed["org_bounty_with_user"] = [_org_row(1010101), _org_row(1010103)]
    with _login_case(seed) as state:
        eq(_login_request()["org_bounty_with_user"], [])
        _gateway_request(state, _ORG_ALL, req)  # 模拟提交后丢回包
        expected = [_org_row(i, "1798134753") for i in _ORG_SECOND]
        common._reset_player_cache()
        with patch.object(state, "now", return_value=1798134813), _no_factory_writes(state):
            eq(_gateway_request(state, _ORG_ALL, req), _ORG_NONE)
            eq(handlers.dispatch(_ORG_ONE, "42", dict(org_bounty_id=1010001)), {"status": 0})
        login = _login_request()
        eq(login["org_bounty_with_user"], expected)
        _factory_wallet(login, [1000] * 4)
        for route in ("Fetter/index", "Fetter/orgInfo"):
            eq(_gateway_request(state, route, {})["org_bounty_with_user"], expected)
        saved = state.load()
        eq(saved["org_bounty_with_user"], seed["org_bounty_with_user"] + expected)
        eq(len(saved["furniture_with_user_info"]), 4)


CHECKS = [
    ("修复费用枪表跳过空行和无效行", t_fixcost_bad_rows),
    ("GF-0157 八部门 98 档和 128 个奖励 ID", t_org_bounty_matrix),
    ("GF-0157 单档、一键、倍率和展示包", t_org_bounty_package),
    ("GF-0157 等级、坏历史、参数和拒单零写", t_org_bounty_reject),
    ("GF-0157 补行、重复记录和旧单 ID 互斥", t_org_bounty_history),
    ("GF-0157 缺表和整批奖包预检", t_org_bounty_config),
    ("GF-0157 同档双击和跨路由并发", t_org_bounty_race),
    ("GF-0157 写入、替换、重试和重登投影", t_org_bounty_commit),
    ("GF-0135 1 教程实发收据与重登", t_squad_guide_receipt),
    ("GF-0135 1 重装分次和一次建队", t_squad_unlock),
    ("GF-0135 1 重装拒单与旧键", t_squad_refuse),
    ("GF-0135 2 扫荡动能和多场奖励", t_simulation_bp),
    ("GF-0135 2 扫荡多场地格和固定奖", t_simulation_multi_resources),
    ("GF-0135 2 扫荡拒单回滚与演习", t_simulation_refuse),
    ("GF-0146 手打六关判胜单键与回放", t_sim_manual_reports),
    ("GF-0146 同队多敌逐场经验和封顶", t_sim_free_exp),
    ("GF-0146 强化、资料采样和云图回廊", t_sim_other_rewards),
    ("GF-0146 撤退、提前交账与旧局", t_sim_refuse_early),
    ("GF-0146 敌方接战后整关发奖", t_sim_defense_win),
    ("GF-0146 缺配置和零动能", t_sim_config),
    ("GF-0146 扫荡模式、动能与并发", t_sim_binding),
    ("GF-0146 防御演习逐层预检", t_sim_trial),
    ("GF-0146 并发、持久回执与替换中断", t_sim_commit),
    ("GF-0146 资料室计时、并发领取和重登", t_sim_writing),
    ("GF-0146 资料室钻石和电池加速", t_sim_accelerate),
    ("GF-0146 资料室订单边界与故障回滚", t_sim_bad_orders),
    ("GF-0146 旧流水迁移与同点新实例", t_sim_legacy_exp),
    ("GF-0135 3 装备批量整单拒绝", t_batch_all_or_none),
    ("GF-0135 3 重型批量计价", t_batch_quick_fee),
    ("GF-0135 3 单槽空槽与余券", t_quick_refuse),
    ("GF-0135 3 单槽重发与领取", t_quick_once),
    ("GF-0135 3 妖精开工与领取", t_fairy_reject),
    ("GF-0135 3 开工费率与同槽重用", t_quick_slot_lifecycle),
    ("GF-0135 3 灰域跨档实发和重放", t_daily_quick_rewards),
    ("GF-0135 4 自律队数与占用", t_auto_teams),
    ("GF-0135 4 自律重试和合法第二单", t_auto_start_once),
    ("GF-0135 4 自律四资和券", t_auto_funds),
    ("GF-0135 5 首登及旧字典", t_first_story_login),
    ("GF-0135 5 非字典设置", t_legacy_settings),
    ("GF-0135 5 制服下单格式", t_uniform_format),
    ("GF-0135 6 装备 2-6 开放和旧槽", t_equip_story_gate),
    ("GF-0135 共用 并发订单互斥", t_order_concurrency),
    ("GF-0135 共用 原子替换失败", t_order_replace_failure),
    ("R21 芯片强化严格扣料", t_chip_strengthen_cost),
    ("R01 重装芯片整批预检与扣料", t_squad_chip_materials),
    ("R07 存档原子替换与日志故障", t_save_commit_boundary),
    ("R02 后勤按梯队和到期轮次结算", t_operation_due_by_team),
    ("R04 101 室只收已到点人形", t_establish_gun_due),
    ("R16 扩编和设施升级拒单零写", t_combine_and_upgrade_reject),
    ("R17 名片外观分类与所有权", t_card_ownership),
    ("活动首通 三章 103 关钥匙、分档与终章附件", t_chapter_progress),
    ("活动首通 旧档、并发、坏请求和投递恢复", t_chapter_first_win),
    ("活动首通 坏映射和战场快照重放", t_chapter_recovery),
    ("常驻活动 默认商店、关闭、通关代币和妖精", t_chapter_shops),
    ("零态潮汐 506 片尾通知与按关卡达成", t_chapter_credits),
    ("活动勋章 领取附件、佩戴与展示", t_chapter_medals),
    ("活动 1407 缺特殊点状态不误判", t_chapter_loss),
    ("新人形 15 名常造、快造、领取、图鉴", t_chapter_builds),
    ("TT33 三改和 154 池 Teal 捕获", t_chapter_mod_capture),
    ("积分档 10015 和 10016 领取妖精", t_chapter_points),
    ("新装扮 57 件人形和 4 件格琳娜", t_chapter_skins),
    ("506 装备分解、重发和穿戴保护", t_factory_retire_gateway),
    ("506 四类批锁与拒单", t_factory_locks),
    ("506 装备卡槽与人形一键领取", t_factory_card_and_quick),
    ("506 铜章功能解锁与登录", t_factory_function_control),
    ("506 妖精品质、收藏与退役", t_factory_fairy_quality),
    ("506 铁血技能与战术芯片", t_factory_sangvis_gateway),
    ("GF-0145 初始星、门槛、生命及重登", t_145_advance),
    ("GF-0145 进阶拒单、缺表和退役计价", t_145_advance_guard),
    ("GF-0145 解析副本、编制与占用保护", t_145_resolution),
    ("GF-0145 四技能与实际技能组计价", t_145_skills),
    ("GF-0145 训练资格及共享槽互斥", t_145_skill_guard),
    ("GF-0145 队列快训、到期和重登结算", t_145_queue),
    ("GF-0145 队长装换卸和单边绑定恢复", t_145_chips),
    ("GF-0145 持有、研发和归属冲突", t_145_chip_guard),
    ("GF-0145 战区出击、撤退和结算日", t_145_theater),
    ("GF-0145 战区旧档、跨期和侦察", t_145_theater_legacy),
    ("GF-0145 并发扣费、归属和退点", t_145_races),
    ("GF-0145 写入和替换失败回滚", t_145_rollback),
    ("506 普通维修、快修和槽号", t_factory_repair_envelopes),
    ("REG-06 战中增援扣行动点、拒单和重启重发", t_reinforce_ap),
    ("506 新旧本地设置均直取原版立绘", t_serverlist_normal_portraits),
    ("登录公开缓存与旧档经验", t_login_public_cache),
    ("登录活动、制造与协议投影保留原账", t_login_public_gateway),
    ("登录投影中断与最终出口拒绝原文", t_login_public_failure),
    ("自律和邮件网关仅隐藏玩家的旧经验字段", t_login_public_business),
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
    ("空槽不足整单拒绝", t_multi_slots_all_or_none),
    ("装备批量缺槽拒单与足槽扣费回包", t_equip_batch_accounting),
    ("妖精制造零值配方与拒单", t_fairy_zero_cost_component),
    ("商城总限、唯一解锁和协议同归功能锁", t_mall_editor),
    ("测试黑卡商品不展示且不可购买", t_mall_no_test_offer),
    ("批量建造拒单与快捷购买八连", t_batch_gateway),
    ("好友申请 CheckONE 与引导 75 重登", t_friend_ack_and_guide),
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
    ("外置存储无硬链接时保存槽与冲突保护", t_admin_slot_no_hardlinks),
    ("广播邮件哨兵与任务账本归属", t_account_mail_owners),
    ("空闲战场、活动战场与嵌套记录归属", t_account_battle_owners),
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
    ("指挥官经验阈值和旧档", t_commander_exp_boundaries),
    ("指挥官经验迁移、并发与失败重试", t_commander_exp_commit),
    ("指挥官经验坏信混领与重试", t_commander_exp_mail),
    ("自律与战斗指挥官经验和生涯解锁", t_commander_exp_automission),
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
    ("敌方默认策略、随机分岔、进攻指挥部和驻守", t_enemy_mission_default),
    ("敌方巡逻往返、偏离复位与指定 NPC 锁定", t_enemy_patrol_alert_and_lock),
    ("敌对 NPC 分阵营移动、点位与延后占领", t_enemy_npc_side),
    ("敌方移动账本：实例身份/清旧写新/日志", t_enemy_move_ledger_identity_and_log),
    ("敌方 101 阻挡与占位冲突", t_enemy_move_101_blocked_and_collision),
    ("敌方 103 BFS 与占位确定性", t_enemy_move_103_bfs_and_occupancy),
    ("血量 缺表、坏包与同版本替换拒单", t_hp_tables),
    ("血量 昼夜首发、技能与零比例不复活", t_hp_projection),
    ("血量 三路近战精确定位与独立残血", t_hp_melee),
    ("血量 战果标量拒单零变动", t_hp_invalid),
    ("血量 敌对、第三方与同号实例", t_hp_npc),
    ("血量 沙罗残血与换边", t_hp_t2),
    ("血量 卡牌 NPC 与回执冲突", t_hp_card),
    ("血量 四路地图撤退", t_hp_withdraw),
    ("血量 载具远程 4/5/6 双血量与重放", t_hp_range),
    ("血量 夜战残血重发、恢复、再战与击杀", t_hp_night),
    ("血量 中断回滚与已提交回执恢复", t_hp_recovery),
    ("血量 防守记录锁定同点实例", t_hp_contact),
    ("敌方主动接战、重放与胜负落位", t_enemy_contact_round),
    ("敌方接战写入失败与重启恢复", t_enemy_contact_commit),
    ("异点双接战、源点跟进、逆序重放和步数", t_defense_batch),
    ("接战名单快照、Int64、零血和拒单重试", t_defense_snapshot),
    ("铁血防守绑定与撤场", lambda: t_defense_route("sangvis")),
    ("载具防守绑定与撤场", lambda: t_defense_route("vehicle")),
    ("普通活动防守", lambda: t_defense_modes(10106)),
    ("战术模拟防守", lambda: t_defense_modes(1101)),
    ("前队实际离开后三队跟进", t_defense_follow),
    ("四锁联动、拒绝提前开门和重载", t_gate_four),
    ("控制台和目标门分离、开关复位", t_gate_toggle),
    ("建筑耐久、最后一个禁入和单向边", t_gate_break),
    ("201 巡逻反侦察字段", lambda: t_guard_prefix(201)),
    ("202 警戒反侦察字段", lambda: t_guard_prefix(202)),
    ("普通跨层巡逻与电梯回包", lambda: t_npc_transfer(11700)),
    ("EX 跨层巡逻与电梯回包", lambda: t_npc_transfer(11706)),
    ("两笔防守并发重发与双文件中断恢复", t_defense_interrupted_pair),
    ("拒单零变更与整关安全退出", t_defense_exit),
    ("击杀钩子、模拟战奖励原子提交与金币关隔离", t_defense_awards),
    ("开局递归、禁挂、耐久与角色准入", t_gate_sources),
    ("实时门禁重算指挥部最短路", t_gate_repath),
    ("剧情载具、重装与铁血攻击建筑", t_gate_artillery),
    ("建筑死亡触发序号与重放", t_gate_death),
    ("巡逻警戒隐蔽占位与到期", t_guard_hide),
    ("主动电梯、禁空降与阵营自动传送", t_transfer_player),
    ("铁血防守击破与补给隔离", lambda: t_defense_route("sangvis", True)),
    ("载具防守击破与补给隔离", lambda: t_defense_route("vehicle", True)),
    ("同点争抢只在守住后显式续步，曾移动者不重复", t_defense_followup),
    ("迷笼与卡牌胜负、拒单、同敌并发", t_rogue_battle_result),
    ("迷笼首胜与领奖中断重放", t_rogue_battle_commit),
    ("迷笼与卡牌重置目标、拒单与重放", t_rogue_reset_targets),
    ("CT 与雪浪重置资格和拒单零写", t_event_reset_reject),
    ("CT 与雪浪回溯范围、轮次与重放", t_event_reset_replay),
    ("CT 与雪浪战场和玩家联写回退", t_event_reset_failure),
    ("CT 弱回溯的前缀局与续战归属", t_event_reset_prefix),
    ("敌方回合两端点时序与日志", t_enemy_turn_endpoints_ledger_timing),
    ("白天敌方合围与解除包围", t_enemy_surround_day),
    ("双方合围与迟到占点隔离", t_enemy_surround_mixed),
    ("先踩点后合围的昼夜时序", t_enemy_surround_after_path_capture),
    ("整关结算 per_gun dict 不抛 TypeError", t_settle_mission_win_per_gun_dict),
    ("训练记录类型推断（缺 type 旧行）", t_upgrade_act_type_infer),
    ("缺 type 旧人形行结算与移除（合成）", t_settle_gun_upgrade_legacy_row),
    ("RFB 缺 type 旧训练行 9→10（历史摘录）", t_settle_gun_upgrade_history),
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
    ("成就：开工占槽、非法快造与旧装备库存保护", t_achievement_factory_reject),
    ("成就：装备领取逐实例、快造和妖精混槽", t_achievement_equipment_commit),
    ("成就：玩家与邮件提交中断、重启与防重", t_achievement_mail_recovery),
    ("成就：下载、采购、自律、随机点与击杀", t_achievement_activity_commit),
    ("枪械送礼全量经验/好感效果与实时刷新字段", t_gift_effects_contract),
    ("靶机 506 百分秒、个人成绩与生涯资格", t_targettrain_clock),
    ("靶机拒单、替换故障与跨局重放", t_targettrain_retry),
    ("BUG-09 前线协议固定售价与旧价格文件隔离", t_battlepass_fixed_price),
    ("BUG-09 协议期号与旧客户端拒单不写盘", t_battlepass_purchase_guard),
    ("BUG-09 协议购买并发、重放与单领", t_battlepass_purchase_replay),
    ("BUG-09 协议购买原子替换失败与恢复", t_battlepass_purchase_failure),
    ("BUG-19 一键领取增量与单领重试", t_battlepass_delta),
    ("BUG-19 混合奖包礼物和道具都入账", t_battlepass_mixed),
    ("BUG-03 连续拒单及成功前后家具 ID 唯一", t_skin_gift_reject),
    ("BUG-03 并发争最后一件装扮只写一次", t_skin_gift_race),
    ("装扮首赠、封顶、重复和网关旁路", t_skin_gift_settlement),
    ("BUG-03 格琳娜换装权限、保存与好感升级", t_kalina_skin),
    ("BUG-16 精确星级、5038 兼容和旧档不补发", t_exact_rank_achievements),
    ("BUG-18 双入口引导按位推进与整组保护", t_guide_progress),
    ("首充两图 HTTP 及成品内容", t_recharge_art),
    ("首充 98001 网关、整包、缓存与重登", t_recharge_gateway),
    ("首充并发、丢回执和合法复购", t_recharge_replay),
    ("首充旧档兼容、月卡、七日和前线协议", t_recharge_legacy),
    ("首充拒单、坏表与落盘故障", t_recharge_reject),
    ("活动商店查询故障拒单、同号代币与常规钻石结算", t_mall_event_lookup),
    ("BUG-11 商店 342 双币种、新增实例及拒单零写盘", t_mall_gun_delta),
    ("公共奖包人形、旧档与首获锁定", t_reward_guns),
    ("商城逐件原生奖包和重登锁定", t_mall_native_prizes),
    ("GF-0121 服装选购原子扣发与拒单", t_uniform_orders),
    ("GF-0152 制服即时奖包、跨号五槽与重登", t_uniform_prize_login),
    ("GF-0152 制服合买写入或替换失败无奖包", t_uniform_commit_failure),
    ("GF-0121 重建 600 件货架和 33 件服装标价", t_uniform_expansion),
    ("GF-0121 全服信有效期和一键净增量", t_mail_window_and_delta),
    ("GF-0121 单领与生涯混领附件合并", t_mail_mixed_delta),
    ("GF-0121 领信新增实例与重复解锁", t_mail_instance_delta),
    ("GF-0121 混合附件提交中断不重复发放", t_mail_delta_recovery),
    ("GF-0121 普通和重型锚定快建券单价", t_wish_quick_price),
    ("GF-0121 自律首轮早结与到期、撤销", t_automission_early_finish),
    ("邮件单领、一键和生涯混领人形增量", t_native_mail_guns),
    ("人形邮件并发和写入中断恢复", t_native_mail_recovery),
    ("358 自选箱原生实例与重复模板", t_select_gun_once),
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

# 脱敏初始档独立分发，指定后缺文件、摘要变化或校验失败均使回归门失败。
if "GF_OFFICIAL_INITIAL_ZIP" in os.environ:
    CHECKS.append(("官方脱敏初始档归属", t_account_official_initial))


if os.path.isfile(os.path.join(ROOT, "server", "data", "stc", "mall_extension.json")):
    CHECKS.append(("默认货架 四名限定人形首次获得和限购", t_chapter_limited))


def t_139_points_and_legacy():
    from handlers_impl import index, shop
    with _battlepass_shop() as (state, _):
        d = state.load()
        d["item_with_user_info"] = [dict(item_id="10606", number="30"),
                                    dict(item_id="10606", number="45")]
        state.save(d)
        eq(index.settle_login_inventory_now(), True)
        d = state.load()
        eq([r["number"] for r in d["item_with_user_info"] if r["item_id"] == "10606"], ["75"])
        eq(d["battlepass_pt_item"]["10606"], "75")
        state.add_item(d, 10606, 5)
        eq(d["battlepass_pt_item"]["10606"], "80")
        state.save(d)
        with _no_factory_writes(state):
            eq(index.settle_login_inventory_now(), False)
        _pass_request(99, 1)
        d = state.load()
        d["item_with_user_info"] = [r for r in d["item_with_user_info"] if r["item_id"] != "140089"]
        state.save(d)
        eq(_pass_request(99, 1)["gf_bp"]["purchased"], 0)
        eq(state.load()["user_info"]["gem"], "70")
        eq(handlers._item_num(state.load(), 140089), 1)
        with _no_factory_writes(state):
            eq(_pass_request(99, 1)["gf_bp"]["purchased"], 0)
    day = shop._bj_day_start(1798603200)
    first = day - (index._attendance_date(day).day - 1) * 86400
    rec = dict(attendance_type1_day="4", attendance_type1_time=str(day), seven_period_start=str(first))
    eq(index._attendance_progress(rec, day, "2026-12"), (3, day, True))
    eq(index._attendance_wire_time(2147483648), 2147483647)
    eq(index._attendance_stored_number(dict(k="2147483648"), "k"), 2147483648)


def t_139_month():
    """23:59:59 购买及续费，跨北京零点多个入口只能发一次。"""
    import event_control
    from handlers_impl import shop, train
    d = _player()
    now = shop._bj_day_start(1798603200) + 86399
    u = d["user_info"]
    u.update(gem="100", lv="1", last_recover_time=str(now))
    d["explore_info"] = {k: "5000" for k in ("mp", "ammo", "mre", "part")}
    with (_isolated_player(d) as state, patch.object(state, "now", return_value=now) as clock,
          patch.object(event_control, "active_shop_row_by_id", return_value=None)):
        def check_balances(gem, amount, part):
            saved = state.load()
            eq(int(saved["user_info"]["gem"]), gem)
            for k in ("user_info", "explore_info"):
                eq([int(saved[k][i]) for i in ("mp", "ammo", "mre", "part")],
                   [amount, amount, amount, part])
        for renewal in (1, 2):
            for n in (1, 2, 3):
                out = handlers.dispatch("Mall/gemToGiftbag", "42", {"mall_id": 98006 + n})
                eq(out["status"], 1)
                pkg = out["prize"][0]
                if n == 2:
                    eq((pkg["mp"], pkg["part"]), (500, 300) if renewal == 1 else (0, 0))
                end = now + 30 * 86400 * renewal
                eq(int(state.load()["user_info"]["monthlycard%d_end_time" % n]), end)
            check_balances(130 - 3 * renewal, 5500, 5300)
            with _no_factory_writes(state):
                eq(shop.settle_monthly_cards_now(), 0)
        clock.return_value += 1
        with ThreadPoolExecutor(4) as pool:
            eq(sorted(pool.map(lambda _: shop.settle_monthly_cards_now(), range(4))), [0, 0, 0, 3])
        check_balances(154, 6000, 5600)
        eq(shop.take_monthly_card2_delivery_now(), dict(mp=500, ammo=500, mre=500, part=300))
        with _no_factory_writes(state):
            eq(shop.take_monthly_card2_delivery_now(), {})
            eq(train._auto_mission_max_number(state.load(), end - 1), 5)
            clock.return_value = end
            eq(train._auto_mission_max_number(), 3)
            eq(shop.settle_monthly_cards_now(), 0)


def t_139_month_overflow():
    from handlers_impl import shop
    now = 1798603200
    d = _player()
    d["user_info"].update(gem="2147483647", monthlycard1_end_time=str(now + 60))
    eq(shop.settle_monthly_cards(d, now), [])
    eq(d["user_info"]["gem"], "2147483647")
    d["user_info"]["gem"] = "0"
    eq(len(shop.settle_monthly_cards(d, now + 60)), 1)
    eq(shop.settle_monthly_cards(d, now + 61), [])
    eq(d["user_info"]["gem"], "30")


def t_139_auto():
    """在有效期内发起五轮，过期后已购轮次照常结算。"""
    from handlers_impl import train
    now = 1798603200
    d = _player()
    d.update(auto_mission_act_info=None, gun_with_user_info=[
        dict(id="1", team_id="1", gun_id="5", gun_level="1", gun_life="100", gun_exp="0")])
    d["user_info"].update(maxteam="2", lv="1", experience="0")
    eq(train._auto_mission_max_number(d, now), 3)
    d["user_info"]["monthlycard3_end_time"] = str(now + 1)
    d["item_with_user_info"].append(dict(item_id="525", number="4"))
    req = dict(auto_mission_id=5)
    with _isolated_player(d) as state, patch.object(state, "now", return_value=now) as clock:
        start = handlers.dispatch("Automission/startAutomission", "42",
                                  dict(req, number=5, team_ids=[1], is_quick=0))
        act, = start["auto_mission_act_info"]
        eq((act["number"], int(act["end_time"])), ("5", now + 300))
        clock.return_value = now + 301
        eq(train._auto_mission_max_number(), 3)
        def finish():
            return handlers.dispatch("Automission/finishAutomission", "42", req)["success_number"]
        eq(finish(), 5)
        with _no_factory_writes(state):
            eq(finish(), 0)


def t_139_profile():
    from handlers_impl import index, social
    d = _player()
    d.update(gun_with_user_info={"1": dict(id="1", team_id="1", gun_id="5", location="2"),
                                "2": dict(id="2", favor="0.00"), "3": dict(id="3", favor="910001")},
             sangvis_with_user_info=[dict(id="2", favor="0")],
             item_with_user_info=[None, dict(id="1", item_id="2"), dict(id="1", item_id="9")],
             medal_with_user_info=[dict(medal_id="9", level="2")])
    d["user_info"].update(maxdorm="2")
    with _isolated_player(d) as state:
        eq(index.settle_login_inventory_now(), True)
        saved = state.load()
        eq([g["favor"] for g in saved["gun_with_user_info"]], ["500000", "500000", "910001"])
        eq(saved["sangvis_with_user_info"], d["sangvis_with_user_info"])
        eq(len({int(r["id"]) for r in saved["item_with_user_info"]}), 4)
        eq(index._rename_card_count(saved), 1)
        with _no_factory_writes(state):
            eq(index.settle_login_inventory_now(), False)
            _gateway_request(state, "Index/setUserName", dict(name=""), raw="error:9")
        _gateway_request(state, "Index/setUserName", dict(name="Test"), raw="1")
        with _no_factory_writes(state):
            _gateway_request(state, "Index/setUserName", dict(name="Twice"), raw="error:9")
        _gateway_request(state, "Index/modName", dict(new_name="Profile"), ack=True)
        with _no_factory_writes(state):
            _gateway_request(state, "Index/modName", dict(new_name="Again"), "改名卡不足。")
            eq(index.settle_login_inventory_now(), False)
        for route, req in [
                ("setCard", dict(card_id=0, homebg_id=0)), ("setIntro", dict(intro="Hello")),
                ("setTeam", dict(team_id=1, group_id=1)), ("setDorm", dict(dorm_id="2")),
                ("setMedal", dict(medal_ids_arr=[9, 0, 9])), ("setMedalIsVisible", dict(is_visible=0))]:
            _gateway_request(state, "Friend/" + route, req, ack=True)
        saved = state.load()
        fi = saved["user_friend_info"]
        eq((saved["user_info"]["name"], fi["name"], index._rename_card_count(saved)),
           ("Profile", "Profile", 0))
        eq([fi[k] for k in ("intro", "card_id", "homebg_id", "dorm_id", "medal_is_visible")],
           ["Hello", "0", "0", "2", "0"])
        eq([r["id"] for r in fi["medal"]], [9])
        eq([r["gun_id"] for r in fi["team_info"]], ["0", "5", "0", "0", "0"])
        with (patch.object(social, "_friend_by_uid", return_value=dict(teams=fi["team_info"])),
              patch.object(social, "_friend_state_read", return_value={}),
              patch.object(social, "_friend_dorm_layout", return_value=[])):
            visit = social._friend_visit_payload(saved, 99, {})
            eq([r["gun_id"] for r in visit["gun_with_user_list"]], [5])


def t_139_grants():
    from handlers_impl import common, explore, index
    d = _player()
    d.update(gift_with_user_info={"1": dict(item_id="1", number="1")},
             gun_with_user_info="bad", item_with_user_info=None)
    with _isolated_player(d):
        p = common._package(gun_id=[5], gift="1-2", item_ids="2-7")
        common._merge_package(p, dict(gem_pay=6, sangvis="5"))
        common._merge_package(p, dict(gem_pay=7, sangvis="6"))
        eq((p["gem_pay"], p.pop("sangvis")), (13, "5,6"))
        common._grant_package(d, p)
        eq(common._item_num(d, 2), 7)
        eq(d["user_info"]["gem_pay"], "13")
        eq(d["gun_with_user_info"][0]["favor"], "500000")
        eq(explore._chess_grant_gift(d, 1, 4)["number"], "7")
        d["equip_with_user_info"] = [None, dict(id="18", equip_id="1")]
        d["fairy_with_user_info"] = [dict(id="19", fairy_id="1")]
        common._grant_package(d, common._package(equip_ids=[1], fairy_ids=["1-1"]))
        for key, old in (("equip", "18"), ("fairy", "19")):
            rows = d[key + "_with_user_info"]
            eq((len(rows), old in rows), (2, True))
        index._grant_attendance(d, dict(gun_id="2", gem="1e999", mp="inf", bp_pay="nan"))
        eq([int(g["gun_id"]) for g in d["gun_with_user_info"]], [5, 2])
        eq((d["user_info"]["mp"], int(d["user_info"].get("gem", 0))), ("5000", 0))


def t_139_core_and_locks():
    from handlers_impl import common
    d = _player()
    d["user_info"]["core"] = "0"
    d["item_with_user_info"].append(dict(item_id="10", number="999"))
    d["gun_with_user_info"] = [dict(id="1", gun_id="2", number="1", gun_level="10")]
    for k in ("equip", "chip"):
        d[k + "_with_user_info"] = {"3": dict(id="3", is_locked="0")}
    req = dict(gun_with_user_id=1, combine=[])
    with _isolated_player(d) as state:
        with _no_factory_writes(state):
            _gateway_request(state, "Gun/combineGun", req, "替代核心不足")
        d["user_info"]["core"] = "1"
        state.save(d)
        _gateway_request(state, "Gun/combineGun", req, ack=True)
        for kind, key in (("Equip", "lock"), ("Chip", "lock_chips")):
            route = kind + "/changeLock"
            _gateway_request(state, route, {key: [3]}, ack=True)
            with _no_factory_writes(state):
                _gateway_request(state, route, {key: [3]}, ack=True)
            eq(state.load()[kind.lower() + "_with_user_info"]["3"]["is_locked"], "1")
        saved = state.load()
        eq((saved["user_info"]["core"], common._item_num(saved, 10),
            saved["gun_with_user_info"][0]["number"]), ("0", 999, "2"))


def t_139_quick():
    _quick_buy_case({"mp": 100, "part": 100}, 200, dict(mp=832, part=276))
    d = _player()
    d["user_info"]["gem"] = "1"
    with _isolated_player(d) as state:
        def buy(req):
            return handlers.dispatch("Mall/quickBuyResource", "42", dict(resource=req))
        with _no_factory_writes(state):
            eq(buy({"mp": 0}), [])
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(buy, [{"mp": 1}] * 2))
        eq(results.count([]), 1)
        eq(results.count({"_quick_buy_error": "no-gems"}), 1)
        eq(state.load()["user_info"]["mp"], "5008")
        d["user_info"]["mp"] = "2147483647"
        state.save(d)
        with _no_factory_writes(state):
            eq(buy({"mp": 1}), {"_quick_buy_error": "invalid-gems"})


def t_139_package():
    import event_control
    from handlers_impl import shop, common
    good = dict(id="999", type="2", gemprice="10", mp="11", item_ids="8-3", prize_id="0")
    d = _player()
    d["user_info"]["gem"] = "20"
    d["explore_info"] = {"mp": "5000"}
    with (patch.object(shop, "_shelf", return_value=[good]),
          patch.object(event_control, "active_shop_row_by_id", return_value=None)):
        for route in ("gemToItem", "gemToResource", "gemToGiftbag"):
            with _isolated_player(d) as state:
                out = _gateway_request(state, "Mall/" + route, dict(mall_id=999, num=2))
                eq(out["status"], 1)
                pkg, = out["prize"]
                eq((pkg["item_ids"], pkg["mp"]), ("8-6", 22))
                saved = state.load()
                eq((saved["user_info"]["gem"], common._item_num(saved, 8)), ("0", 6))
                for k in ("user_info", "explore_info"):
                    eq(saved[k]["mp"], "5022")
        good["prize_id"] = "99999888"
        with _isolated_player(d) as state, _no_factory_writes(state):
            eq(handlers.dispatch("Mall/gemToItem", "42", dict(mall_id=999)), {"status": 0})
    for field, pool in (("sangvis", "1,2"), ("gun_id", "1,2"), ("vehicle_component", "1;2")):
        row = dict.fromkeys(common._PKG_KEYS, "")
        row.update(dict.fromkeys(("user_exp", "mp", "ammo", "mre", "part", "core", "gem",
                                  "gem_pay", "bp_pay"), 0))
        row[field] = pool
        seed = dict(user_info=dict(id="42"), item_with_user_info=[dict(item_id="19", number="1")])
        with (patch.object(common, "_prize_all_row", return_value=row),
              patch.object(shop, "_prize_all_row", return_value=row),
              patch.object(shop, "present_rows", return_value={"19": [1, 0, 1, 7, 0]}),
              _isolated_player(seed) as state, _no_factory_writes(state)):
            eq(common._prize_for_grant(7), None)
            for sel in (None, {}, {field: [99]}):
                req = dict(gift_box_id=19, select_list=sel)
                eq(handlers.dispatch("Giftbox/open", "42", req), {"status": 0})
            eq(state.load(), seed)


def t_139_choice_pools():
    """兼容老入口直接传入完整奖包，防止将选择池当作已选奖励。"""
    from handlers_impl import common, shop
    d = _player()
    with _isolated_player(d):
        eq(common._prize_for_grant(1626), None, "5079 的真人形选择池须先指定选择")
        mixed = common._package(gun_id=[5, 2], sangvis="101,102", vehicle_component="1001;1002",
                                item_ids="8-2")
        common._grant_package(d, mixed)
        eq(common._item_num(d, 8), 2)
        for key in ("gun", "sangvis", "vehicle_component"):
            eq(bool(d.get(key + "_with_user_info")), False)
        eq((mixed["gun_id"], mixed["sangvis"], mixed["vehicle_component"]), ([], "", ""))
        d.update(sangvis_with_user_info=None, sangvis_capture_collect_info=None,
                 vehicle_component_with_user_info="bad")
        fixed = common._package(gun_id="5", sangvis="101,101", vehicle_component="1001;1001")
        common._grant_package(d, fixed)
        eq([len(d[k + "_with_user_info"]) for k in ("gun", "sangvis", "vehicle_component")], [1, 2, 2])
        eq(d["sangvis_capture_collect_info"], ["101"])
        chosen = common._package(gun_id=[5, 2], vehicle_component="1001;1002")
        shop._grant_present(d, chosen, selected=True)
        eq(len(chosen["guns"]), 2)
        eq(len(chosen["vehicle_component_list"]), 2)
        eq(len(d["vehicle_component_with_user_info"]), 4)
    mails = [dict(id="1", type="24", gun_id="5"), dict(id="2", type="25", gun_id="2")]
    with _isolated_player(_player(), mails) as state:
        out = handlers.dispatch("Index/getExploreMail", "42", {})
        eq((out["get_list"], out["out"]["gun_id"]), ([1, 2], [5, 2]))
        eq([int(g["gun_id"]) for g in state.load()["gun_with_user_info"]], [5, 2])
        eq(handlers.dispatch("Index/getExploreMail", "42", {})["get_list"], [])


def t_139_sangvis_mall():
    from handlers_impl import shop, common
    unit = dict(fairy_with_user_id=11)
    merged = shop._sangvis_mall_got_package([{"package": {"fairys": [unit]}}])
    eq(merged["fairys"], [unit])
    seed = _player()
    seed["item_with_user_info"].append(dict(item_id="512", number="6"))
    row = dict(id="9", price="3", quota=6, end_text="2030-01-01", cost_item=512,
               cost_num=3, prize_id=2702)
    with (_isolated_player(seed) as state,
          patch.object(shop, "_mall_access", return_value=({"sangvis"}, set())),
          patch.object(shop, "_sangvis_mall_rows", return_value=[row])):
        def buy(*nums):
            req = dict(mallData=[dict(id=9, num=n) for n in nums])
            return handlers.dispatch("Sangvis/exchangeMall", "42", req)
        with _no_factory_writes(state), patch.object(state, "log_note") as note:
            eq(buy(1, 0), {"status": 0})
            eq(buy(1, 2), {"status": 0})
            with patch.object(shop, "_prize_for_grant", return_value=None):
                eq(buy(1), {"status": 0})
            eq(state.load(), seed)
            eq(note.call_count, 2, "余额不足和缺奖包分别记录拒单")
        out = buy(2)
        eq(out["status"], 1)
        pkg, = out["prize"]
        eq((pkg["item_ids"], pkg["bp_pay"]), ("10603-48", 48))
        saved = state.load()
        eq((common._item_num(saved, 512), common._item_num(saved, 10603),
            saved["user_info"]["bp_pay"]), (0, 48, "48"))


def t_139_story():
    from handlers_impl import battle_settle as battle, index, sangvis
    for v in (True, 1.3, "１２", "9" * 5500, float("inf"), {}):
        eq(index._profile_int_value({"id": v}, "id"), None)
    eq(battle._int_id_list([True, 0, "01", 4.5, 2.0, float("inf"), "9" * 5500]), [1, 2])
    eq(sangvis._wish_cond_params(None), {})
    eq(sangvis._wish_cond_params(dict(condition="bad; a:1 ")), {"a": "1"})
    d = _player()
    d["user_info"]["gun_collect"] = "1,2,3,4,5,6,7,8,9"
    d["mission_with_user_info"] = [dict(mission_id="5", win_counter="0", is_open="1"),
                                   dict(mission_id="6", is_close="1", medal="3")]
    with _isolated_player(d) as state:
        battle.settle_mission_unlocks_now()
        eq(state.load()["mission_with_user_info"], d["mission_with_user_info"])
        top = battle._abort_top_level_keys({"unlock_mission_ids": ["6", False, "bad", 11.0]})
        eq(top["unlock_mission_ids"], [6, 11])
        d["mission_with_user_info"][0]["win_counter"] = "1"
        state.save(d)
        battle.settle_mission_unlocks_now()
        rows = {r["mission_id"]: r for r in state.load()["mission_with_user_info"]}
        eq((rows["6"]["is_close"], rows["6"]["is_open"], rows["6"]["medal"]), ("0", "1", "3"))
        with _no_factory_writes(state):
            eq(battle.settle_mission_unlocks_now(), 0)


def t_139_http():
    from http.client import HTTPConnection
    from pathlib import Path
    import gfserver as g
    import tempfile
    import threading
    with (tempfile.TemporaryDirectory() as folder,
          patch.multiple(g, ANDROID_DIR=folder, _ANDROID_STAMP=None, _ANDROID_MISSES=set(),
                         _ANDROID_MISS_UNTIL=0, _ANDROID_SNAPSHOT=({}, {}, {}, {}, {}),
                         _CONTENT_BY_TAIL={"abcdef": ["abcdef"]}, _DEDUP_ALIAS={}),
          patch.object(g, "logline"), g.GfServer(("127.0.0.1", 0), g.Handler) as server):
        content = b"0123456789"
        real = Path(folder) / "aaabcdef.ab"
        real.write_bytes(content)
        thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        c = HTTPConnection(*server.server_address, timeout=3)
        try:
            sock = None
            for value, status, expected, span in (
                    ("bytes=0-", 200, content, None), ("bytes=3-6", 206, b"3456", "bytes 3-6/10"),
                    ("bytes=-2", 206, b"89", "bytes 8-9/10"),
                    ("bytes=8-99", 206, b"89", "bytes 8-9/10"),
                    ("bytes=1-2,4-6", 200, content, None), ("bytes=10-", 200, content, None)):
                c.request("GET", "/android3060/bbabcdef.ab", headers={"Range": value})
                r = c.getresponse()
                eq((r.status, r.read(), r.getheader("Content-Range")), (status, expected, span))
                eq(r.getheader("Keep-Alive"), "timeout=15, max=200")
                eq(int(r.getheader("Content-Length")), len(expected))
                if sock is None:
                    sock = c.sock
                eq(c.sock is sock and sock is not None, True)
            eq(len(g._ANDROID_SNAPSHOT[-1]), 1)
            with patch.object(g, "lookup_android", return_value=(str(real) + ".missing", False)):
                c.request("GET", "/android3060/aaabcdef.ab", headers={"Connection": "close"})
                r = c.getresponse()
                eq(r.status, 404)
                r.read()
                eq(c.sock, None)
            (Path(folder) / "ccabcdef.ab").write_bytes(b"short")
            g.refresh_android_index(force=True)
            eq(g.lookup_android("bbabcdef.ab"), (None, False))
            eq(g.lookup_android(real.name), (str(real), False))
            eq(g._should_keep_alive("HTTP/1.1", "", served=200), False)
            eq(g._should_keep_alive("HTTP/1.1", "", body_consumed=False), False)
        finally:
            c.close()
            server.shutdown()
            thread.join(3)


def t_139_tls_chess():
    import gfserver as g
    import ssl
    import threading
    from unittest.mock import Mock
    addr = ("127.0.0.1", 0)
    req = Mock(spec=ssl.SSLSocket)
    req.gettimeout.return_value = None
    entered, resume, done = threading.Event(), threading.Event(), threading.Event()
    def handshake():
        entered.set()
        resume.wait(3)
    req.do_handshake.side_effect = handshake
    with (g.GfServer(addr, g.Handler) as server, patch.object(server, "finish_request") as finish,
          patch.object(server, "shutdown_request", side_effect=lambda r: done.set())):
        eq((server.request_queue_size, g.BIND_ATTEMPTS, g.BIND_RETRY_DELAY), (256, 12, 0.4))
        server.process_request(req, addr)
        try:
            eq(entered.wait(2), True)
            finish.assert_not_called()
        finally:
            resume.set()
        eq(done.wait(3), True)
        finish.assert_called_once_with(req, addr)
        eq([v.args[0] for v in req.settimeout.call_args_list], [5.0, None])
    with patch.dict(os.environ, GF_CHESS_GATEWAY_HOST="", GF_CHESS_GATEWAY_PORT="",
                    GF_CHESS_GATEWAY_DISABLE=""):
        eq(g._chess_gateway_target(), ("127.0.0.1", 19711))
        os.environ.update(GF_CHESS_GATEWAY_PORT="19888", GF_CHESS_GATEWAY_HOST="localhost")
        eq(g._chess_gateway_target(), ("localhost", 19888))
        os.environ["GF_CHESS_GATEWAY_DISABLE"] = "1"
        eq(g._chess_gateway_target(), None)
    settle = Mock(return_value=7)
    with patch.multiple(g, _ACCOUNT_DRAIN=None, _ACCOUNT_GENERATION="a"):
        saved = g._bind_chess_settlement(g._chess_admission_generation(), settle)
        eq(saved(5), 7)
        g._ACCOUNT_DRAIN = object()
        eq(g._chess_admission_generation(), None)
        g._ACCOUNT_DRAIN, g._ACCOUNT_GENERATION = None, "b"
        try:
            saved(6)
        except g.AccountDrainBusy:
            pass
        else:
            raise AssertionError("旧棋局写入了新档")
        settle.assert_called_once_with(5)


def t_139_event_rollback():
    import event_control as ev
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as folder:
        st, data, version = (Path(folder) / n for n in ("state.json", "stc.zip", "version.json"))
        original = {st: b"{}", data: b"old", version: b"old version"}
        for path, content in original.items():
            path.write_bytes(content)
        with patch.multiple(ev, DATA_DIR=folder, STATE_FILE=str(st), STC_ZIP=str(data),
                            STC_VERSION_FILE=str(version), _state_cache=(None, None)):
            for path in (data, version):
                Path(ev._staged(str(path))).write_bytes(b"next")
            with patch.object(ev, "_publish_state", side_effect=OSError("test interruption")):
                try:
                    ev._commit(dict(new=True), [str(data), str(version)])
                except OSError as exc:
                    eq(str(exc), "test interruption")
                else:
                    raise AssertionError("未走到活动提交回滚点")
            eq({p: p.read_bytes() for p in original}, original)
            eq(os.path.exists(ev._journal()), False)


CHECKS.extend([
    ("GF-0139 10606 唯一来源、补盒不重扣、签到旧游标", t_139_points_and_legacy),
    ("GF-0139 三卡续费、北京日界并发、过期", t_139_month),
    ("GF-0139 月卡溢出暂存和过期补领", t_139_month_overflow),
    ("GF-0139 空自律队列与五轮跨有效期", t_139_auto),
    ("GF-0139 登录补齐、名称明文、六项名片、访问空槽", t_139_profile),
    ("GF-0139 发奖容器、签到异常值、人形与铁血合并", t_139_grants),
    ("GF-0139 扩编不读道具10、装备和芯片重复锁定", t_139_core_and_locks),
    ("GF-0139 快购浮点、并发和溢出", t_139_quick),
    ("GF-0139 三条直购双份即时奖包与损坏奖池回滚", t_139_package),
    ("GF-0139 通用奖包选择池、同模板多份和选定混发", t_139_choice_pools),
    ("GF-0139 铁血商店累计扣费、整单回滚和双份回显", t_139_sangvis_mall),
    ("GF-0139 主线历史胜场、保留勋章和畸形参数", t_139_story),
    ("GF-0139 本机 HTTP 复用、Range、资源消失及缓存失效", t_139_http),
    ("GF-0139 TLS 工作线程与兵棋网关换档失效", t_139_tls_chess),
    ("GF-0139 活动表发布中断时整组回滚", t_139_event_rollback),
])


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
